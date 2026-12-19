import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api, errorMessage } from "../lib/api";
import { classifyScannedCode, generateEventId } from "../lib/barcodeIntel";
import { playConfirmedFeedback, playErrorFeedback } from "../lib/scannerFeedback";
import type { ScanResolveResult, ScannerConfig } from "../lib/scannerTypes";
import BarcodeCameraScanner, { type DetectedBarcode } from "../ui/BarcodeCameraScanner";

interface PairedSession {
  session_id: string;
  device_id: string;
  device_name: string;
  scanner_token: string;
  shop_name: string;
  counter: { id: number; name: string; code: string } | null;
  branch: { id: number; name: string } | null;
  module: string;
  connection_mode: string;
  draft_token?: string | null;
  config: ScannerConfig;
}

interface HistoryEntry {
  id: string;
  rawCode: string;
  productName: string;
  batchNo?: string | null;
  status: string;
  message: string;
  ts: string;
}

const STORAGE_KEY = "mediverse_mobile_scanner_session";

function defaultDeviceLabel(): string {
  const ua = navigator.userAgent || "";
  if (/iPhone|iPad/i.test(ua)) return "iPhone / iPad Scanner";
  if (/Android/i.test(ua)) return "Android Mobile Scanner";
  return "Mobile Web Scanner";
}

export default function MobileScannerPage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();

  const [paired, setPaired] = useState<PairedSession | null>(() => {
    try {
      const raw = sessionStorage.getItem(STORAGE_KEY);
      return raw ? (JSON.parse(raw) as PairedSession) : null;
    } catch {
      return null;
    }
  });

  const [manualCode, setManualCode] = useState(() => params.get("code") || "");
  const [deviceName, setDeviceName] = useState(defaultDeviceLabel);
  const [connecting, setConnecting] = useState(false);
  const [connectError, setConnectError] = useState<string | null>(null);

  const [continuous, setContinuous] = useState(true);
  const [paused, setPaused] = useState(false);
  const [soundOn, setSoundOn] = useState(true);
  const [vibrateOn, setVibrateOn] = useState(true);
  const [wsConnected, setWsConnected] = useState(false);
  const [online, setOnline] = useState(() => (typeof navigator !== "undefined" ? navigator.onLine : true));
  const [confirmedCount, setConfirmedCount] = useState(0);
  const [lastScan, setLastScan] = useState<HistoryEntry | null>(null);
  const [history, setHistory] = useState<HistoryEntry[]>([]);
  const [bannerError, setBannerError] = useState<string | null>(null);

  const wsRef = useRef<WebSocket | null>(null);
  const reconnectRef = useRef<number | null>(null);
  const heartbeatRef = useRef<number | null>(null);
  const autoPairedRef = useRef(false);

  useEffect(() => {
    const onOnline = () => setOnline(true);
    const onOffline = () => setOnline(false);
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);
    return () => {
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
    };
  }, []);

  const clearSession = useCallback(() => {
    sessionStorage.removeItem(STORAGE_KEY);
    setPaired(null);
    setWsConnected(false);
  }, []);

  const connectWithCredentials = useCallback(
    async (opts: { sessionId?: string; pairingToken?: string; pairingCode?: string }) => {
      setConnecting(true);
      setConnectError(null);
      try {
        const res = await api.post<{ success: boolean } & PairedSession>("/api/scanner/pairing/connect", {
          session_id: opts.sessionId,
          pairing_token: opts.pairingToken,
          pairing_code: opts.pairingCode,
          device_name: deviceName.trim() || defaultDeviceLabel(),
          device_type: "mobile_web",
        });
        sessionStorage.setItem(STORAGE_KEY, JSON.stringify(res));
        setPaired(res);
        setContinuous(res.config?.continuous_mode_default ?? true);
        setSoundOn(res.config?.sound_feedback_default ?? true);
        setVibrateOn(res.config?.vibration_feedback_default ?? true);
      } catch (err) {
        setConnectError(errorMessage(err));
      } finally {
        setConnecting(false);
      }
    },
    [deviceName],
  );

  // Auto-pair when opened via QR code URL (?session=...&token=...)
  useEffect(() => {
    if (autoPairedRef.current || paired) return;
    const s = params.get("session");
    const t = params.get("token");
    const c = params.get("code");
    if ((s && t) || c) {
      autoPairedRef.current = true;
      void connectWithCredentials({
        sessionId: s || undefined,
        pairingToken: t || undefined,
        pairingCode: c || undefined,
      });
    }
  }, [params, paired, connectWithCredentials]);

  // WebSocket listener for desktop ACKs, revocations, and disconnects
  useEffect(() => {
    if (!paired) return;
    let cancelled = false;
    const { session_id, scanner_token } = paired;

    function connectWs() {
      if (cancelled) return;
      const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
      const url = `${proto}//${window.location.host}/ws/scanner/${encodeURIComponent(session_id)}?role=mobile`;
      const ws = new WebSocket(url);
      wsRef.current = ws;

      ws.onopen = () => {
        if (cancelled) return;
        ws.send(JSON.stringify({ type: "authenticate", token: scanner_token }));
      };

      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data as string) as Record<string, unknown>;
          const type = msg.type as string;
          if (type === "ws.ready") {
            setWsConnected(true);
            setBannerError(null);
            heartbeatRef.current = window.setInterval(() => {
              if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "ping", ts: Date.now() }));
            }, 25000);
          } else if (type === "session.disconnected" || type === "device.revoked") {
            setBannerError(
              type === "device.revoked"
                ? "This scanner was revoked by the billing counter."
                : "Disconnected from billing counter.",
            );
            clearSession();
          } else if (type === "scan.ack") {
            const accepted = Boolean(msg.accepted);
            const message = (msg.message as string) || (accepted ? "Added to bill" : "Rejected by counter");
            if (accepted) {
              playConfirmedFeedback(soundOn, vibrateOn);
              setConfirmedCount((n) => n + 1);
            } else {
              playErrorFeedback(soundOn, vibrateOn);
              setBannerError(message);
            }
            const evtId = msg.event_id as string;
            setHistory((prev) =>
              prev.map((h) => (h.id === evtId ? { ...h, status: accepted ? "accepted" : "rejected", message } : h)),
            );
            setLastScan((cur) =>
              cur && cur.id === evtId ? { ...cur, status: accepted ? "accepted" : "rejected", message } : cur,
            );
          }
        } catch {
          // ignore
        }
      };

      ws.onclose = (ev) => {
        if (heartbeatRef.current !== null) {
          window.clearInterval(heartbeatRef.current);
          heartbeatRef.current = null;
        }
        setWsConnected(false);
        if (ev.code === 4401 || ev.code === 4403) {
          setBannerError("Scanner session expired or revoked. Please pair again.");
          clearSession();
          return;
        }
        if (!cancelled) {
          reconnectRef.current = window.setTimeout(connectWs, 2500);
        }
      };
    }

    connectWs();
    return () => {
      cancelled = true;
      if (reconnectRef.current !== null) window.clearTimeout(reconnectRef.current);
      if (heartbeatRef.current !== null) window.clearInterval(heartbeatRef.current);
      wsRef.current?.close();
    };
  }, [paired, clearSession, soundOn, vibrateOn]);

  const handleBarcodeDetected = useCallback(
    async ({ rawValue, format }: DetectedBarcode) => {
      if (!paired) return;
      setBannerError(null);

      // Local intelligence: reject UPI / URLs / pairing QRs immediately without hitting billing
      const parsed = classifyScannedCode(rawValue, format);
      if (parsed.classification === "upi_payment" || parsed.classification === "url" || parsed.classification === "rejected") {
        playErrorFeedback(soundOn, vibrateOn);
        setBannerError(parsed.reason || "Unsupported QR/barcode.");
        return;
      }
      if (parsed.classification === "pairing_qr" && parsed.pairingParams?.sessionId && parsed.pairingParams?.token) {
        void connectWithCredentials({
          sessionId: parsed.pairingParams.sessionId,
          pairingToken: parsed.pairingParams.token,
        });
        return;
      }

      const eventId = generateEventId();
      const sendScan = async (attempt = 1): Promise<void> => {
        try {
          const resp = await fetch("/api/scanner/scan", {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              Authorization: `Bearer ${paired.scanner_token}`,
            },
            body: JSON.stringify({
              session_id: paired.session_id,
              event_id: eventId,
              raw_code: rawValue,
              barcode_format: format,
              draft_token: paired.draft_token || undefined,
            }),
          });
          const data = (await resp.json()) as { success?: boolean; error?: string } & ScanResolveResult;
          if (!resp.ok || data.success === false) {
            if (resp.status === 403 || resp.status === 401) {
              clearSession();
            }
            throw new Error(data.error || "Scan failed.");
          }

          const entry: HistoryEntry = {
            id: eventId,
            rawCode: rawValue,
            productName: data.product?.name || (data.found ? "Product" : "Not Found"),
            batchNo: data.selected_batch?.batch_no,
            status: data.status,
            message: data.detail || data.status,
            ts: new Date().toLocaleTimeString(),
          };
          setLastScan(entry);
          setHistory((prev) => [entry, ...prev].slice(0, 15));

          if (data.status === "accepted") {
            // If desktop WS is not connected, play feedback from backend acceptance directly;
            // if WS IS connected, desktop sends scan.ack upon adding to bill.
            if (!wsConnected) {
              playConfirmedFeedback(soundOn, vibrateOn);
              setConfirmedCount((n) => n + 1);
            }
          } else {
            playErrorFeedback(soundOn, vibrateOn);
            setBannerError(data.detail || "Item could not be added.");
          }
        } catch (err) {
          if (attempt < 2 && online) {
            window.setTimeout(() => void sendScan(attempt + 1), 600);
            return;
          }
          playErrorFeedback(soundOn, vibrateOn);
          setBannerError(errorMessage(err));
        }
      };

      await sendScan();
      if (!continuous) setPaused(true);
    },
    [paired, soundOn, vibrateOn, continuous, wsConnected, online, clearSession, connectWithCredentials],
  );

  async function handleDisconnect() {
    if (!paired) return;
    try {
      await fetch("/api/scanner/disconnect", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${paired.scanner_token}`,
        },
        body: JSON.stringify({ session_id: paired.session_id }),
      });
    } catch {
      // ignore
    } finally {
      clearSession();
    }
  }

  // ── Unpaired Screen ──────────────────────────────────────────────
  if (!paired) {
    return (
      <div className="container py-4" style={{ maxWidth: 460 }}>
        <div className="card card-s p-4">
          <div className="d-flex justify-content-between align-items-center mb-2">
            <h5 className="mb-0 fw-bold">Mediverse Mobile Scanner</h5>
            <button type="button" className="btn btn-sm btn-outline-primary" onClick={() => navigate("/billing")}>
              Direct Mobile Billing
            </button>
          </div>
          <p className="text-muted small mb-3">
            Scan the pairing QR code on your billing computer, or enter the 6-character pairing code below.
          </p>

          {connectError && <div className="alert alert-danger py-2 small">{connectError}</div>}
          {bannerError && <div className="alert alert-warning py-2 small">{bannerError}</div>}

          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (!manualCode.trim()) return;
              void connectWithCredentials({ pairingCode: manualCode.trim().toUpperCase() });
            }}
          >
            <div className="mb-2">
              <label className="form-label small fw-semibold">Device Name</label>
              <input
                type="text"
                className="form-control"
                value={deviceName}
                onChange={(e) => setDeviceName(e.target.value)}
                placeholder="e.g. Front Desk Phone"
              />
            </div>
            <div className="mb-3">
              <label className="form-label small fw-semibold">Manual Pairing Code</label>
              <input
                type="text"
                className="form-control form-control-lg text-center font-monospace text-uppercase"
                maxLength={12}
                value={manualCode}
                onChange={(e) => setManualCode(e.target.value.toUpperCase())}
                placeholder="e.g. A7K9P2"
              />
            </div>
            <button type="submit" className="btn btn-brand w-100" disabled={connecting || !manualCode.trim()}>
              {connecting ? "Connecting…" : "Connect to Counter"}
            </button>
          </form>
        </div>
      </div>
    );
  }

  // ── Paired Full-Screen Mobile Scanner ───────────────────────────
  return (
    <div className="container-fluid px-2 py-2" style={{ maxWidth: 540 }}>
      {/* Top Status Bar */}
      <div className="card card-s p-2 mb-2">
        <div className="d-flex justify-content-between align-items-center gap-2">
          <div className="min-w-0">
            <div className="fw-bold small text-truncate">
              {paired.counter?.name || "Counter"} · {paired.branch?.name || paired.shop_name}
            </div>
            <div className="d-flex align-items-center gap-2 small">
              <span className={`badge ${wsConnected ? "bg-success" : online ? "bg-warning text-dark" : "bg-danger"}`}>
                {wsConnected ? "Live Sync" : online ? "Reconnecting…" : "Offline"}
              </span>
              <span className="text-muted">Confirmed: <strong>{confirmedCount}</strong></span>
            </div>
          </div>
          <div className="d-flex gap-1 flex-shrink-0">
            <button
              type="button"
              className={`btn btn-sm ${paused ? "btn-success" : "btn-outline-warning"}`}
              onClick={() => setPaused((p) => !p)}
            >
              {paused ? "Resume" : "Pause"}
            </button>
            <button type="button" className="btn btn-sm btn-outline-danger" onClick={() => void handleDisconnect()}>
              Disconnect
            </button>
          </div>
        </div>
      </div>

      {bannerError && (
        <div className="alert alert-danger py-2 px-3 small mb-2 d-flex justify-content-between align-items-center">
          <span>{bannerError}</span>
          <button type="button" className="btn-close btn-sm" onClick={() => setBannerError(null)} />
        </div>
      )}

      {/* Camera Scanner */}
      <div className="card card-s p-2 mb-2">
        <BarcodeCameraScanner
          onDetect={(d) => void handleBarcodeDetected(d)}
          continuous={continuous}
          debounceMs={paired.config?.duplicate_debounce_ms || 1500}
          paused={paused}
        />

        <div className="d-flex justify-content-between align-items-center flex-wrap gap-2 mt-2 pt-2 border-top small">
          <div className="btn-group btn-group-sm" role="group">
            <button
              type="button"
              className={`btn ${continuous ? "btn-brand" : "btn-outline-secondary"}`}
              onClick={() => {
                setContinuous(true);
                setPaused(false);
              }}
            >
              Continuous
            </button>
            <button
              type="button"
              className={`btn ${!continuous ? "btn-brand" : "btn-outline-secondary"}`}
              onClick={() => setContinuous(false)}
            >
              Single
            </button>
          </div>
          <div className="d-flex gap-2">
            <label className="form-check-label d-flex align-items-center gap-1">
              <input
                type="checkbox"
                className="form-check-input"
                checked={soundOn}
                onChange={(e) => setSoundOn(e.target.checked)}
              />
              Sound
            </label>
            <label className="form-check-label d-flex align-items-center gap-1">
              <input
                type="checkbox"
                className="form-check-input"
                checked={vibrateOn}
                onChange={(e) => setVibrateOn(e.target.checked)}
              />
              Vibrate
            </label>
          </div>
        </div>
      </div>

      {/* Last Scanned Item */}
      {lastScan && (
        <div className={`card card-s p-2 mb-2 border-start border-4 ${lastScan.status === "accepted" ? "border-success" : "border-danger"}`}>
          <div className="d-flex justify-content-between align-items-center">
            <div>
              <div className="fw-semibold small">{lastScan.productName}</div>
              <div className="text-muted" style={{ fontSize: "0.75rem" }}>
                {lastScan.batchNo ? `Batch: ${lastScan.batchNo} · ` : ""}
                {lastScan.message}
              </div>
            </div>
            <span className={`badge ${lastScan.status === "accepted" ? "bg-success" : "bg-danger"}`}>
              {lastScan.status}
            </span>
          </div>
        </div>
      )}

      {/* Recent Scan History */}
      {history.length > 0 && (
        <div className="card card-s p-2">
          <div className="small fw-semibold text-muted mb-1">Recent Scans</div>
          <div className="list-group list-group-flush">
            {history.map((h) => (
              <div key={h.id} className="list-group-item px-1 py-1 d-flex justify-content-between align-items-center small">
                <div className="text-truncate me-2">
                  <span className="fw-medium">{h.productName}</span>{" "}
                  <span className="text-muted font-monospace" style={{ fontSize: "0.72rem" }}>{h.rawCode}</span>
                </div>
                <span className="text-muted text-nowrap" style={{ fontSize: "0.72rem" }}>{h.ts}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
