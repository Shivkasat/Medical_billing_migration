import { ApiError } from "./apiError";
import { fingerprint, isCovered, KeyStore } from "./lanWrites.ts";

let scope = "unsigned";
let store: KeyStore | null = null;

export function setWriteScope(value: string | null): void {
  const next = value && /^[A-Za-z0-9:_-]{1,128}$/.test(value) ? value : "unsigned";
  if (next !== scope) { scope = next; store = null; }
}

function newKey(): string {
  if (typeof crypto === "undefined" || !crypto.getRandomValues) throw new Error("Secure request IDs are unavailable.");
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
}

export function getWriteKeys(): KeyStore {
  if (!store) {
    let storage: Storage | undefined;
    try { storage = typeof sessionStorage === "undefined" ? undefined : sessionStorage; } catch { /* browser policy */ }
    store = new KeyStore(newKey, 6 * 86400000, storage, `medverse.pending-writes:${scope}`, () =>
      typeof window !== "undefined" && window.confirm("An earlier save has an uncertain result. Have you checked History and confirmed that you want to start a NEW bill? No bill will be sent until you press Save again."));
  }
  return store;
}

/** Covered cloud/single-PC writes keep the same key after an uncertain response. */
export async function keyedRequest<T>(method: string, path: string, body: string, send: (headers: Record<string, string>) => Promise<T>, branch?: number | "all" | null): Promise<T> {
  if (!isCovered(method, path)) return send({});
  const keys = getWriteKeys();
  const fp = fingerprint(method, path, body, branch);
  const key = keys.begin(fp, Date.now());
  try {
    const result = await send({ "Idempotency-Key": key });
    keys.settle(fp);
    return result;
  } catch (error) {
    if (error instanceof ApiError && error.status >= 400 && error.status < 500
        && ![401, 403, 409].includes(error.status) && error.code !== "key_mismatch") keys.settle(fp);
    throw error;
  }
}
