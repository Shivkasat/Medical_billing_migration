import { useCallback, useEffect, useState, type ReactNode } from "react";
import { get } from "./lib/api";
import type { Tone } from "./lib/format";

export function Badge({ tone, children }: { tone: Tone; children: ReactNode }) {
  return <span className={`badge ${tone}`}>{children}</span>;
}

export function Msg({ kind, children }: { kind: "error" | "ok"; children: ReactNode }) {
  return <div className={`msg ${kind}`} role={kind === "error" ? "alert" : "status"}>{children}</div>;
}

// Loads a GET path; `reload` fetches again (after an action). Errors are sentences, never raw bodies.
export function useLoad<T>(path: string | null) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [n, setN] = useState(0);
  useEffect(() => {
    if (path === null) return;
    let live = true;
    setLoading(true);
    get<T>(path).then((d) => { if (live) { setData(d); setError(null); } }).catch((e: Error) => { if (live) setError(e.message); }).finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, [path, n]);
  const reload = useCallback(() => setN((x) => x + 1), []);
  return { data, error, loading, reload };
}

export function Loaded<T>({ state, children }: { state: { data: T | null; error: string | null; loading: boolean }; children: (d: T) => ReactNode }) {
  if (state.error) return <Msg kind="error">{state.error}</Msg>;
  if (!state.data) return <p className="muted">{state.loading ? "Loading..." : ""}</p>;
  return <>{children(state.data)}</>;
}

// A run-an-action button with its own result line. `confirmText` makes it a two-step button (first click asks, second click does it).
export function Action({ label, run, confirmText, danger, disabled, onDone }: { label: string; run: () => Promise<unknown>; confirmText?: string; danger?: boolean; disabled?: boolean; onDone?: () => void }) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  async function go() {
    setBusy(true); setErr(null);
    try { await run(); setAsking(false); onDone?.(); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }
  if (asking) return (
    <span className="row" style={{ display: "inline-flex", margin: 0 }}>
      <span>{confirmText}</span>
      <button className={danger ? "danger" : ""} disabled={busy} onClick={go}>{busy ? "Working..." : `Yes, ${label.toLowerCase()}`}</button>
      <button className="secondary" disabled={busy} onClick={() => setAsking(false)}>Cancel</button>
      {err && <span className="bad small">{err}</span>}
    </span>
  );
  return <span><button className={danger ? "danger" : "secondary"} disabled={disabled || busy} onClick={() => (confirmText ? setAsking(true) : go())}>{label}</button>{err && <span className="bad small"> {err}</span>}</span>;
}
