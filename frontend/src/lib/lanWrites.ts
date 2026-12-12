// S4b: safe retries of money writes on a LAN client. PURE except for what is injected (send, sleep, clock, key generator).
// The server (S4a) stores the first answer of a POST sent with `Idempotency-Key` and replays it for a retry, so a dropped connection
// can never create a second bill. This module decides WHEN to reuse a key: only while the outcome of the earlier try is unknown.
import { networkErrorMessage, writeBlockedMessage, blocksWrites, type Conn } from "./connection.ts";

// Mirrors backend/app/core/idempotency.py COVERED (a test compares the two lists).
export const COVERED_PATTERNS: RegExp[] = [
  /^\/api\/sales$/, /^\/api\/sales\/\d+\/refund$/, /^\/api\/sales\/\d+\/payments$/,
  /^\/api\/purchases$/, /^\/api\/purchases\/bulk$/, /^\/api\/purchase-returns$/, /^\/api\/expenses$/,
];

export function isCovered(method: string, path: string): boolean {
  return method === "POST" && COVERED_PATTERNS.some((p) => p.test(path.split("?")[0]));
}

/** 53-bit string hash (cyrb53): a stable name for "this exact request", not a security feature. */
export function fingerprint(method: string, path: string, body: string, branchId?: number | "all" | null): string {
  const s = `${method}\0${path}\0${body}\0${branchId ?? ""}`;
  let h1 = 0xdeadbeef, h2 = 0x41c6ce57;
  for (let i = 0; i < s.length; i++) {
    const ch = s.charCodeAt(i);
    h1 = Math.imul(h1 ^ ch, 2654435761);
    h2 = Math.imul(h2 ^ ch, 1597334677);
  }
  h1 = Math.imul(h1 ^ (h1 >>> 16), 2246822507) ^ Math.imul(h2 ^ (h2 >>> 13), 3266489909);
  h2 = Math.imul(h2 ^ (h2 >>> 16), 2246822507) ^ Math.imul(h1 ^ (h1 >>> 13), 3266489909);
  return (4294967296 * (2097151 & h2) + (h1 >>> 0)).toString(16);
}

export class KeyStore {
  private pending = new Map<string, { key: string; at: number }>();
  private gen: () => string;
  private ttlMs: number;
  constructor(gen: () => string, ttlMs = 10 * 60 * 1000) {
    this.gen = gen;
    this.ttlMs = ttlMs;
  }

  /** The key for this request: the key of an earlier try whose outcome is still unknown, else a fresh one. */
  begin(fp: string, now: number): string {
    const p = this.pending.get(fp);
    if (p && now - p.at < this.ttlMs) return p.key;
    const key = this.gen();
    this.pending.set(fp, { key, at: now });
    return key;
  }

  /** A definitive answer arrived (success or a normal refusal): the key is spent. */
  settle(fp: string): void {
    this.pending.delete(fp);
  }

  has(fp: string): boolean {
    return this.pending.has(fp);
  }
}

const BUSY_WAITS_MS = [700, 1500, 3000];

export class LanWriteError extends Error {
  kind: "blocked" | "unknown_outcome";
  constructor(kind: "blocked" | "unknown_outcome", message: string) {
    super(message);
    this.name = "LanWriteError";
    this.kind = kind;
  }
}

export interface WriteDeps<T> {
  method: string;
  path: string;
  bodyText: string;
  branchId?: number | "all" | null;
  send: (extraHeaders: Record<string, string>) => Promise<T>;
  isNetworkError: (e: unknown) => boolean;
  /** HTTP status of an error that came from an answer of the server, else null */
  statusOf: (e: unknown) => number | null;
  /** `code` the server put next to its error ("busy", "unknown_outcome"), else null */
  codeOf?: (e: unknown) => string | null;
  conn: () => Conn;
  reportFailure: () => void;
  store: KeyStore;
  now: () => number;
  sleep: (ms: number) => Promise<void>;
  autoRetryDelaysMs?: number[];
}

/** One write on a LAN session. Blocks while the server is not confirmed; retries a covered POST once or twice with the SAME key after a drop. */
export async function runWrite<T>(d: WriteDeps<T>): Promise<T> {
  if (blocksWrites(d.conn())) throw new LanWriteError("blocked", writeBlockedMessage(d.conn()));
  const covered = isCovered(d.method, d.path);
  const fp = covered ? fingerprint(d.method, d.path, d.bodyText, d.branchId) : "";
  const key = covered ? d.store.begin(fp, d.now()) : null;
  const delays = covered ? d.autoRetryDelaysMs ?? [1500, 4000] : [];
  let busy = 0;
  for (let attempt = 0; ; attempt++) {
    try {
      const out = await d.send(key ? { "Idempotency-Key": key } : {});
      if (covered) d.store.settle(fp);
      return out;
    } catch (e) {
      if (!d.isNetworkError(e)) {
        const status = d.statusOf(e);
        // 409 = the server is still working on this very request (a double click, or a retry that overtook the first try): wait a moment and ask
        // again with the SAME key, which turns into the stored answer. Only after the last wait the 409 reaches the owner and the key is kept.
        const code = d.codeOf ? d.codeOf(e) : null;
        // 409 "unknown_outcome" = an earlier try with this key died in a server error and may have been saved: the owner must look at the bill list. The key is
        // spent here, so if the bill is NOT there the next Save is a new bill (never a silent second one).
        if (covered && status === 409 && code === "unknown_outcome") {
          d.store.settle(fp);
          throw e;
        }
        if (covered && status === 409 && busy < BUSY_WAITS_MS.length) {
          await d.sleep(BUSY_WAITS_MS[busy++]);
          attempt--; // waiting for a busy server is not a lost connection: it does not use up the drop retries
          continue;
        }
        if (covered && status !== 409) d.store.settle(fp);
        throw e;
      }
      d.reportFailure();
      if (attempt >= delays.length) {
        throw new LanWriteError("unknown_outcome", networkErrorMessage(true, true));
      }
      await d.sleep(delays[attempt]); // the same key is sent again: the server runs the request once, or replays its stored answer
    }
  }
}
