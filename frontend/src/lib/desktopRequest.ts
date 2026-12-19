// Desktop bundle only (S4b). Every API call of a desktop build passes through here: friendly messages when the backend / LAN server does not
// answer, and on a LAN Server session writes are paused while the server is not confirmed and retried safely with an Idempotency-Key.
import { ApiError } from "./apiError";
import { isGatewayPageStatus, networkErrorMessage } from "./connection.ts";
import { KeyStore, LanWriteError, runWrite } from "./lanWrites.ts";
import { getLanMonitor } from "./lanMonitor.ts";

const keys = new KeyStore(() => {
  if (typeof crypto === "undefined" || !crypto.getRandomValues) throw new Error("Secure request IDs are unavailable.");
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
});

export async function desktopRequest<T>(method: string, path: string, bodyText: string, send: (extra: Record<string, string>) => Promise<T>, branchId: number | "all" | null = null): Promise<T> {
  const monitor = getLanMonitor();
  const lan = monitor.isActive();
  const isWrite = method !== "GET" && method !== "HEAD";
  try {
    if (isWrite && lan) {
      return await runWrite<T>({
        method, path, bodyText, send, branchId,
        isNetworkError: (e) => e instanceof TypeError,
        statusOf: (e) => (e instanceof ApiError ? e.status : null),
        codeOf: (e) => (e instanceof ApiError ? e.code ?? null : null),
        conn: monitor.getConn,
        reportFailure: () => monitor.reportFailure(),
        store: keys,
        now: () => Date.now(),
        sleep: (ms) => new Promise((r) => setTimeout(r, ms)),
      });
    }
    return await send({});
  } catch (e) {
    if (e instanceof LanWriteError) throw new ApiError(e.message, 0);
    if (e instanceof TypeError) {
      if (lan) monitor.reportFailure();
      throw new ApiError(networkErrorMessage(isWrite, lan), 0); // fetch() throws a TypeError when nothing answers
    }
    if (e instanceof ApiError && isGatewayPageStatus(e.status)) {
      if (lan) monitor.reportFailure();
      throw new ApiError(networkErrorMessage(isWrite, lan), e.status);
    }
    throw e;
  }
}
