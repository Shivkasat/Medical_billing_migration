import { useEffect, useMemo, useState } from "react";
import { useBranch } from "../branch/BranchContext";
import { api, errorMessage } from "../lib/api";
import type { PairingSessionInfo, ScannerConnectionMode, ScannerCounter } from "../lib/scannerTypes";
import { generateQr } from "../marketing/qr";
import Modal from "./Modal";
import { useToast } from "./Toast";

interface NetworkInfoResponse {
  deploy_mode: string;
  is_https: boolean;
  recommended_url: string;
  lan_ips: string[];
}

interface ConnectScannerModalProps {
  session: PairingSessionInfo | null;
  wsConnected: boolean;
  deviceConnected: boolean;
  deviceName: string | null;
  busy: boolean;
  onCreatePairing: (opts: { counterId?: number; connectionMode: ScannerConnectionMode }) => Promise<PairingSessionInfo | null>;
  onDisconnect: () => Promise<void>;
  onClose: () => void;
}

export default function ConnectScannerModal({
  session,
  wsConnected,
  deviceConnected,
  deviceName,
  busy,
  onCreatePairing,
  onDisconnect,
  onClose,
}: ConnectScannerModalProps) {
  const { active: activeBranch } = useBranch();
  const toast = useToast();
  const [counters, setCounters] = useState<ScannerCounter[]>([]);
  const [counterId, setCounterId] = useState<number | undefined>(session?.counter?.id);
  const [mode, setMode] = useState<ScannerConnectionMode>(session?.connection_mode || "wifi_lan");
  const [netInfo, setNetInfo] = useState<NetworkInfoResponse | null>(null);
  const [newCounterName, setNewCounterName] = useState("");
  const [addingCounter, setAddingCounter] = useState(false);
  const [showUsbGuide, setShowUsbGuide] = useState(false);
  const [secondsLeft, setSecondsLeft] = useState<number>(0);

  useEffect(() => {
    let alive = true;
    api
      .get<{ counters: ScannerCounter[] }>("/api/scanner/counters")
      .then((res) => {
        if (!alive) return;
        setCounters(res.counters);
        if (!counterId && res.counters.length > 0) setCounterId(res.counters[0].id);
      })
      .catch(() => undefined);
    api
      .get<NetworkInfoResponse>("/api/scanner/network-info")
      .then((res) => {
        if (!alive) return;
        setNetInfo(res);
        if (!session && res.deploy_mode === "cloud") setMode("cloud");
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [counterId, session]);

  // Auto-generate pairing session when modal opens if none exists
  useEffect(() => {
    if (!session && counterId !== undefined && !busy) {
      void onCreatePairing({ counterId, connectionMode: mode });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [counterId]);

  // Countdown timer for pairing expiry
  useEffect(() => {
    if (!session?.expires_at || deviceConnected) {
      setSecondsLeft(0);
      return;
    }
    const update = () => {
      const diff = Math.max(0, Math.floor((new Date(session.expires_at).getTime() - Date.now()) / 1000));
      setSecondsLeft(diff);
    };
    update();
    const id = window.setInterval(update, 1000);
    return () => window.clearInterval(id);
  }, [session?.expires_at, deviceConnected]);

  const qrMatrix = useMemo(() => {
    if (!session?.pair_url) return null;
    return generateQr(session.pair_url);
  }, [session?.pair_url]);

  async function handleAddCounter(e: React.FormEvent) {
    e.preventDefault();
    const name = newCounterName.trim();
    if (!name) return;
    try {
      const res = await api.post<{ counter: ScannerCounter }>("/api/scanner/counters", { name });
      setCounters((prev) => [...prev, res.counter]);
      setCounterId(res.counter.id);
      setNewCounterName("");
      setAddingCounter(false);
      toast(`Counter "${res.counter.name}" created.`, "info");
    } catch (err) {
      toast(errorMessage(err), "error");
    }
  }

  function copyText(txt: string, label: string) {
    navigator.clipboard?.writeText(txt).then(() => toast(`${label} copied.`, "info")).catch(() => undefined);
  }

  return (
    <Modal
      title="Connect Mobile Scanner"
      size="lg"
      onClose={onClose}
      footer={
        <div className="d-flex w-100 justify-content-between align-items-center flex-wrap gap-2">
          <button
            type="button"
            className="btn btn-sm btn-outline-secondary"
            onClick={() => setShowUsbGuide((v) => !v)}
          >
            {showUsbGuide ? "Hide Setup Guide" : "USB Type-C & Wi-Fi Setup Guide"}
          </button>
          <div className="d-flex gap-2">
            {session && (
              <button
                type="button"
                className="btn btn-sm btn-outline-danger"
                disabled={busy}
                onClick={() => void onDisconnect()}
              >
                Disconnect
              </button>
            )}
            <button
              type="button"
              className="btn btn-sm btn-outline-primary"
              disabled={busy}
              onClick={() => void onCreatePairing({ counterId, connectionMode: mode })}
            >
              Regenerate Pairing Code
            </button>
            <button type="button" className="btn btn-sm btn-secondary" onClick={onClose}>
              Close
            </button>
          </div>
        </div>
      }
    >
      <div className="modal-body">
        <div className="row g-3">
          {/* Left: Counter, Branch, Mode, Status */}
          <div className="col-md-6">
            <div className="p-3 bg-light rounded-3 border h-100">
              <div className="mb-2">
                <label className="form-label small fw-semibold mb-1">Billing Counter</label>
                <div className="d-flex gap-2">
                  <select
                    className="form-select form-select-sm"
                    value={counterId ?? ""}
                    onChange={(e) => setCounterId(Number(e.target.value))}
                  >
                    {counters.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name} ({c.code})
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    className="btn btn-sm btn-outline-secondary text-nowrap"
                    onClick={() => setAddingCounter((v) => !v)}
                  >
                    + Counter
                  </button>
                </div>
                {addingCounter && (
                  <form onSubmit={handleAddCounter} className="d-flex gap-1 mt-2">
                    <input
                      type="text"
                      className="form-control form-control-sm"
                      placeholder="e.g. Counter 2"
                      value={newCounterName}
                      onChange={(e) => setNewCounterName(e.target.value)}
                    />
                    <button type="submit" className="btn btn-sm btn-brand">Save</button>
                  </form>
                )}
              </div>

              <div className="mb-2">
                <label className="form-label small fw-semibold mb-1">Connection Mode</label>
                <select
                  className="form-select form-select-sm"
                  value={mode}
                  onChange={(e) => {
                    const next = e.target.value as ScannerConnectionMode;
                    setMode(next);
                    void onCreatePairing({ counterId, connectionMode: next });
                  }}
                >
                  <option value="wifi_lan">Wireless – Wi-Fi / LAN (No Internet Needed)</option>
                  <option value="usb_tether">USB Type-C Tethering (Direct Cable)</option>
                  <option value="cloud">Cloud Remote (Mobile Data / Any Network)</option>
                </select>
              </div>

              <hr className="my-2" />
              <div className="small">
                <div className="d-flex justify-content-between py-1">
                  <span className="text-muted">Branch</span>
                  <span className="fw-semibold">{session?.branch?.name || activeBranch?.name || "Main Branch"}</span>
                </div>
                <div className="d-flex justify-content-between py-1">
                  <span className="text-muted">Counter</span>
                  <span className="fw-semibold">{session?.counter?.name || "Counter 1"}</span>
                </div>
                <div className="d-flex justify-content-between py-1">
                  <span className="text-muted">Connection Status</span>
                  {deviceConnected ? (
                    <span className="badge bg-success">Connected</span>
                  ) : wsConnected ? (
                    <span className="badge bg-warning text-dark">Waiting for Phone…</span>
                  ) : (
                    <span className="badge bg-secondary">Initializing…</span>
                  )}
                </div>
                <div className="d-flex justify-content-between py-1">
                  <span className="text-muted">Connected Device</span>
                  <span className="fw-semibold">{deviceName || "None"}</span>
                </div>
                {netInfo && (
                  <div className="d-flex justify-content-between py-1">
                    <span className="text-muted">Server URL</span>
                    <span className="text-truncate" style={{ maxWidth: 180 }} title={netInfo.recommended_url}>
                      {netInfo.recommended_url}
                    </span>
                  </div>
                )}
              </div>
            </div>
          </div>

          {/* Right: QR Code & Manual Code */}
          <div className="col-md-6 text-center d-flex flex-column align-items-center justify-content-center">
            {deviceConnected ? (
              <div className="p-4 border rounded-3 bg-success bg-opacity-10 w-100">
                <div className="fs-4 text-success fw-bold mb-1">Scanner Paired</div>
                <div className="small text-muted mb-2">{deviceName} is actively streaming scans to this counter.</div>
                <span className="badge bg-success">Real-time WebSocket Active</span>
              </div>
            ) : session && qrMatrix ? (
              <>
                <div className="p-3 bg-white border rounded-3 shadow-sm d-inline-block mb-2">
                  <svg
                    width={184}
                    height={184}
                    viewBox={`0 0 ${qrMatrix.size} ${qrMatrix.size}`}
                    shapeRendering="crispEdges"
                    aria-label="Mobile Scanner Pairing QR Code"
                  >
                    <rect width={qrMatrix.size} height={qrMatrix.size} fill="#ffffff" />
                    <path d={qrMatrix.path} fill="#111827" />
                  </svg>
                </div>
                <div className="small text-muted mb-1">
                  Scan with your phone camera, or open <code>/mobile-scanner</code> and enter:
                </div>
                <div className="d-flex align-items-center justify-content-center gap-2 mb-1">
                  <span className="fs-5 fw-bold font-monospace px-3 py-1 bg-light border rounded">
                    {session.pairing_code}
                  </span>
                  <button
                    type="button"
                    className="btn btn-sm btn-outline-secondary"
                    onClick={() => copyText(session.pairing_code, "Pairing code")}
                  >
                    Copy
                  </button>
                </div>
                <div className="d-flex align-items-center gap-2 small text-muted">
                  <span>Expires in {Math.floor(secondsLeft / 60)}:{String(secondsLeft % 60).padStart(2, "0")}</span>
                  <button
                    type="button"
                    className="btn btn-link btn-sm p-0"
                    onClick={() => copyText(session.pair_url, "Pairing link")}
                  >
                    Copy Link
                  </button>
                </div>
              </>
            ) : (
              <div className="text-muted small py-5">Generating pairing QR code…</div>
            )}
          </div>
        </div>

        {showUsbGuide && (
          <div className="mt-3 p-3 border rounded-3 bg-light small">
            <div className="fw-semibold mb-2">USB Type-C & Wi-Fi/LAN Setup Instructions (No Developer Mode / ADB Needed)</div>
            <ul className="mb-1 ps-3">
              <li>
                <strong>USB Type-C (Android):</strong> Connect phone with a USB data cable (not charging-only). Open{" "}
                <em>Settings → Network &amp; internet → Hotspot &amp; tethering → Enable USB tethering</em>. The laptop receives a local USB network IP (no internet required).
              </li>
              <li>
                <strong>USB Type-C / Lightning (iOS):</strong> Connect cable, open <em>Settings → Personal Hotspot → Allow Others to Join</em>, and trust the computer when prompted.
              </li>
              <li>
                <strong>Camera Permission (HTTPS):</strong> Mobile browsers require HTTPS for live camera access. Use LAN HTTPS (<code>lan_server</code> local CA), Cloudflare Tunnel for dev testing, or the built-in <strong>Photo / Manual Entry</strong> fallback on plain HTTP.
              </li>
            </ul>
          </div>
        )}
      </div>
    </Modal>
  );
}
