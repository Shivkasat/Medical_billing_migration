import { useCallback, useEffect, useRef, useState } from "react";
import { api, errorMessage } from "./api";
import type { PairingSessionInfo, ScanResolveResult, ScannerConnectionMode, ScannerModule } from "./scannerTypes";
import { useToast } from "../ui/Toast";

export interface UseDesktopScannerBridgeOptions {
  module: ScannerModule;
  draftToken?: string;
  onScanReceived: (result: ScanResolveResult) => { accepted: boolean; message: string; qtyInBill?: number };
}

export function useDesktopScannerBridge({ module, draftToken, onScanReceived }: UseDesktopScannerBridgeOptions) {
  const toast = useToast();
  const [session, setSession] = useState<PairingSessionInfo | null>(null);
  const [wsConnected, setWsConnected] = useState(false);
  const [deviceConnected, setDeviceConnected] = useState(false);
  const [deviceName, setDeviceName] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimerRef = useRef<number | null>(null);
  const heartbeatRef = useRef<number | null>(null);
  const onScanRef = useRef(onScanReceived);
  onScanRef.current = onScanReceived;

  const clearTimers = useCallback(() => {
    if (reconnectTimerRef.current !== null) {
      window.clearTimeout(reconnectTimerRef.current);
      reconnectTimerRef.current = null;
    }
    if (heartbeatRef.current !== null) {
      window.clearInterval(heartbeatRef.current);
      heartbeatRef.current = null;
    }
  }, []);

  const closeSocket = useCallback(() => {
    clearTimers();
    if (wsRef.current) {
      try {
        wsRef.current.close();
      } catch {
        // ignore
      }
      wsRef.current = null;
    }
    setWsConnected(false);
  }, [clearTimers]);

  // Connect WebSocket whenever we have an active session
  useEffect(() => {
    if (!session?.session_id) {
      closeSocket();
      return;
    }
    let cancelled = false;
    const sessionId = session.session_id;

    function connect() {
      if (cancelled) return;
      const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
      const url = `${proto}//${window.location.host}/ws/scanner/${encodeURIComponent(sessionId)}?role=desktop`;
      const ws = new WebSocket(url);
      wsRef.current = ws;

      ws.onopen = () => {
        if (cancelled) return;
        setWsConnected(true);
        heartbeatRef.current = window.setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: "ping", ts: Date.now() }));
          }
        }, 25000);
      };

      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data as string) as Record<string, unknown>;
          const type = msg.type as string;
          if (type === "pairing.connected") {
            setDeviceConnected(true);
            setDeviceName((msg.device_name as string) || "Smartphone Scanner");
            toast(`Mobile scanner connected: ${(msg.device_name as string) || "Smartphone"}`, "info");
          } else if (type === "session.disconnected" || type === "device.revoked") {
            setDeviceConnected(false);
            setDeviceName(null);
            setSession(null);
            toast(type === "device.revoked" ? "Scanner device revoked." : "Mobile scanner disconnected.", "warning");
          } else if (type === "scan.result") {
            const res = msg as unknown as ScanResolveResult;
            const ack = onScanRef.current(res);
            if (ws.readyState === WebSocket.OPEN && res.event_id) {
              ws.send(
                JSON.stringify({
                  type: "scan.ack",
                  event_id: res.event_id,
                  accepted: ack.accepted,
                  message: ack.message,
                  product_name: res.product?.name || "",
                  qty_in_bill: ack.qtyInBill,
                }),
              );
            }
          }
        } catch {
          // ignore malformed frames
        }
      };

      ws.onclose = () => {
        clearTimers();
        setWsConnected(false);
        if (!cancelled) {
          reconnectTimerRef.current = window.setTimeout(connect, 2500);
        }
      };
    }

    connect();
    return () => {
      cancelled = true;
      closeSocket();
    };
  }, [session?.session_id, closeSocket, clearTimers, toast]);

  // Keep backend updated when draftToken or module changes
  useEffect(() => {
    if (!session?.session_id) return;
    api
      .post("/api/scanner/draft-sync", {
        session_id: session.session_id,
        draft_token: draftToken || "",
        module,
      })
      .catch(() => undefined);
  }, [session?.session_id, draftToken, module]);

  const createPairing = useCallback(
    async (opts: { counterId?: number; connectionMode: ScannerConnectionMode }) => {
      setBusy(true);
      try {
        const res = await api.post<{ success: boolean } & PairingSessionInfo>("/api/scanner/pairing/create", {
          counter_id: opts.counterId,
          connection_mode: opts.connectionMode,
          module,
          draft_token: draftToken,
          client_origin: window.location.origin,
        });
        setSession(res);
        setDeviceConnected(false);
        setDeviceName(null);
        return res;
      } catch (err) {
        toast(errorMessage(err), "error");
        return null;
      } finally {
        setBusy(false);
      }
    },
    [module, draftToken, toast],
  );

  const disconnect = useCallback(async () => {
    if (!session?.session_id) return;
    setBusy(true);
    try {
      await api.post("/api/scanner/disconnect", { session_id: session.session_id });
    } catch {
      // ignore
    } finally {
      closeSocket();
      setSession(null);
      setDeviceConnected(false);
      setDeviceName(null);
      setBusy(false);
    }
  }, [session?.session_id, closeSocket]);

  return {
    session,
    wsConnected,
    deviceConnected,
    deviceName,
    busy,
    createPairing,
    disconnect,
  };
}
