// S4b: the connection state machine of a LAN Server session. PURE: no DOM, no timers, no fetch (so it is tested with plain node).
// The page is served BY the LAN server, so "connected" means "the server answers /api/lan/identity and still speaks the API this page was built for".
export type ConnState = "connecting" | "connected" | "reconnecting" | "unreachable" | "version_mismatch";

export interface Identity {
  api_version: number;
  app_version?: string | null;
}

export interface Conn {
  state: ConnState;
  failures: number;
  firstFailureAt: number | null;
  baseline: { api: number; app: string | null } | null;
  updated: boolean; // the server's app version changed while this page stayed open (API still the same)
  lastOkAt: number | null;
}

export type ConnEvent = { type: "ok"; identity: Identity; now: number } | { type: "fail"; now: number };

export const initialConn: Conn = { state: "connecting", failures: 0, firstFailureAt: null, baseline: null, updated: false, lastOkAt: null };

export const POLL_MS = 10_000;
export const BACKOFF_MS = [2_000, 4_000, 8_000, 15_000, 30_000];
export const UNREACHABLE_AFTER_FAILURES = 3;
export const UNREACHABLE_AFTER_MS = 20_000;

export function step(c: Conn, ev: ConnEvent): Conn {
  if (ev.type === "ok") {
    const baseline = c.baseline ?? { api: ev.identity.api_version, app: ev.identity.app_version ?? null };
    const base = { ...c, baseline, failures: 0, firstFailureAt: null, lastOkAt: ev.now };
    // a changed API version is sticky: only a page reload (which loads the new screens) clears it
    if (c.state === "version_mismatch" || ev.identity.api_version !== baseline.api) return { ...base, state: "version_mismatch" };
    return { ...base, state: "connected", updated: (ev.identity.app_version ?? null) !== baseline.app };
  }
  if (c.state === "version_mismatch") return { ...c, failures: c.failures + 1 };
  const failures = c.failures + 1;
  const first = c.firstFailureAt ?? ev.now;
  const state: ConnState = failures >= UNREACHABLE_AFTER_FAILURES || ev.now - first >= UNREACHABLE_AFTER_MS ? "unreachable" : "reconnecting";
  return { ...c, state, failures, firstFailureAt: first };
}

/** Milliseconds until the next check. Connected = a calm poll; failing = 2, 4, 8, 15, then every 30 seconds, for as long as it takes. */
export function nextDelayMs(c: Conn): number {
  if (c.state === "connected" || c.state === "connecting") return POLL_MS;
  if (c.state === "version_mismatch") return 30_000;
  return BACKOFF_MS[Math.min(Math.max(c.failures, 1) - 1, BACKOFF_MS.length - 1)];
}

/** Writes (billing, purchases, any POST / PUT / DELETE) are refused while the server is not confirmed. Nothing is queued, nothing is faked. */
export function blocksWrites(c: Conn): boolean {
  return c.state === "reconnecting" || c.state === "unreachable" || c.state === "version_mismatch";
}

export interface Banner {
  level: "info" | "warning" | "danger";
  text: string;
}

export function bannerFor(c: Conn): Banner | null {
  switch (c.state) {
    case "reconnecting":
      return { level: "warning", text: "The connection to the server was lost. Reconnecting... Billing and saving are paused until it is back." };
    case "unreachable":
      return {
        level: "danger",
        text: "The server cannot be reached. Check that the server PC is on and this PC is on the shop network. Billing and saving are paused; nothing is stored on this PC.",
      };
    case "version_mismatch":
      return { level: "danger", text: "The server was updated and this screen no longer matches it. Reload this page (F5) or restart Medverse. Saving is paused until then." };
    case "connected":
      return c.updated ? { level: "info", text: "The server was updated. Reload this page (F5) when it suits you." } : null;
    default:
      return null;
  }
}

export function writeBlockedMessage(c: Conn): string {
  if (c.state === "version_mismatch") return "Nothing was saved. The server was updated: reload this page (F5) first.";
  if (c.state === "unreachable") return "Nothing was saved. The server cannot be reached; check the server PC and the network. Nothing is kept for later.";
  return "Nothing was saved. The connection to the server is being restored; try again in a moment. Nothing is kept for later.";
}

export function networkErrorMessage(isWrite: boolean, lan: boolean): string {
  if (isWrite) {
    return lan
      ? "The connection dropped while saving. This may or may not have been saved: when the connection is back, press Save once more. It will not create a second bill."
      : "Medverse is not answering, so this could not be saved. Wait a moment and try again.";
  }
  return lan ? "Cannot reach the Medverse server right now. Reconnecting..." : "Medverse is not answering. It may be starting or restarting; wait a minute and try again. Your saved data is safe.";
}

export function isGatewayPageStatus(status: number): boolean {
  return status === 502 || status === 503 || status === 504;
}
