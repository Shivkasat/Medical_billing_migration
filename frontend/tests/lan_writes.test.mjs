import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

// S4b: money writes on a LAN client: blocked while the server is not confirmed, retried with the SAME Idempotency-Key after a drop.
const W = await import("../src/lib/lanWrites.ts");
const C = await import("../src/lib/connection.ts");

const connected = { ...C.initialConn, state: "connected" };
const reconnecting = { ...C.initialConn, state: "reconnecting", failures: 1 };
let n = 0;
const newStore = () => new W.KeyStore(() => `key-${++n}`);
const netErr = () => new TypeError("Failed to fetch");
class HttpErr extends Error { constructor(status, code) { super("http " + status); this.status = status; this.code = code ?? null; } }

function deps(over = {}) {
  const calls = [];
  const d = {
    method: "POST", path: "/api/sales", bodyText: '{"items":[1]}',
    send: async (h) => { calls.push(h); return { success: true, sale_id: 7 }; },
    isNetworkError: (e) => e instanceof TypeError,
    statusOf: (e) => (e instanceof HttpErr ? e.status : null),
    codeOf: (e) => (e instanceof HttpErr ? e.code : null),
    conn: () => connected, reportFailure: () => { d.reports++; }, reports: 0,
    store: newStore(), now: () => 1000, sleep: async () => {},
    ...over,
  };
  return { d, calls };
}

test("covered paths match the backend list exactly (drift test)", () => {
  const py = readFileSync(new URL("../../backend/app/core/idempotency.py", import.meta.url), "utf8");
  const block = py.slice(py.indexOf("COVERED = tuple("), py.indexOf("PUT_COVERED"));
  const backend = [...block.matchAll(/r"(\^[^"]+\$)"/g)].map((m) => m[1]);
  const frontend = W.COVERED_PATTERNS.map((r) => r.source.replace(/\\\//g, "/"));
  assert.deepEqual(frontend, backend);
  assert.equal(backend.length, 8);
  const puts = py.slice(py.indexOf("PUT_COVERED"), py.indexOf("KEY_RE"));
  assert.deepEqual(W.COVERED_PUT_PATTERNS.map((r) => r.source.replace(/\\\//g, "/")), [...puts.matchAll(/r"(\^[^"]+\$)"/g)].map((m) => m[1]));
});

test("money writes and edits are covered", () => {
  assert.equal(W.isCovered("POST", "/api/sales"), true);
  assert.equal(W.isCovered("POST", "/api/sales/12/refund"), true);
  assert.equal(W.isCovered("POST", "/api/sales?x=1"), true);
  assert.equal(W.isCovered("GET", "/api/sales"), false);
  assert.equal(W.isCovered("PUT", "/api/sales"), false);
  assert.equal(W.isCovered("PUT", "/api/sales/12"), true);
  assert.equal(W.isCovered("POST", "/api/stock-transfers"), true);
  assert.equal(W.isCovered("POST", "/api/products"), false);
  assert.equal(W.isCovered("POST", "/api/sales/abc/refund"), false);
});

test("fingerprint is stable and sensitive to method, path and body", () => {
  const a = W.fingerprint("POST", "/api/sales", "{}");
  assert.equal(a, W.fingerprint("POST", "/api/sales", "{}"));
  assert.notEqual(a, W.fingerprint("POST", "/api/sales", "{ }"));
  assert.notEqual(a, W.fingerprint("POST", "/api/purchases", "{}"));
  assert.notEqual(a, W.fingerprint("PUT", "/api/sales", "{}"));
  assert.notEqual(W.fingerprint("POST", "/api/sales", "{}", 1), W.fingerprint("POST", "/api/sales", "{}", 2));
  assert.match(a, /^[0-9a-f]+$/);
});

test("a normal covered write sends a key, succeeds once, and the key is spent", async () => {
  const { d, calls } = deps();
  const out = await W.runWrite(d);
  assert.equal(out.sale_id, 7);
  assert.equal(calls.length, 1);
  assert.match(calls[0]["Idempotency-Key"], /^key-\d+$/);
  assert.equal(d.store.has(W.fingerprint("POST", "/api/sales", d.bodyText)), false);
});

test("blocked while the server is not confirmed: send is never called, message says nothing was saved", async () => {
  const { d, calls } = deps({ conn: () => reconnecting });
  await assert.rejects(W.runWrite(d), (e) => e.kind === "blocked" && /^Nothing was saved/.test(e.message));
  assert.equal(calls.length, 0);
  assert.equal(d.store.has(W.fingerprint("POST", "/api/sales", d.bodyText)), false);   // blocked requests do not even reserve a key
});

test("a drop is retried with the SAME key and succeeds: one logical bill", async () => {
  let count = 0;
  const keys = [];
  const { d } = deps({ send: async (h) => { keys.push(h["Idempotency-Key"]); if (++count === 1) throw netErr(); return { success: true, sale_id: 9 }; } });
  const out = await W.runWrite(d);
  assert.equal(out.sale_id, 9);
  assert.equal(keys.length, 2);
  assert.equal(keys[0], keys[1]);
  assert.equal(d.reports, 1);
});

test("the cable stays out: after the retries the user gets the unknown-outcome message and the key is KEPT", async () => {
  const keys = [];
  const { d } = deps({ send: async (h) => { keys.push(h["Idempotency-Key"]); throw netErr(); } });
  await assert.rejects(W.runWrite(d), (e) => e.kind === "unknown_outcome" && /may or may not have been saved/.test(e.message));
  assert.equal(keys.length, 3);                                      // first try + 2 automatic retries
  assert.equal(new Set(keys).size, 1);
  assert.equal(d.store.has(W.fingerprint("POST", "/api/sales", d.bodyText)), true);
  // later the owner presses Save again with the same bill: the SAME key goes out, the server replays or runs once
  let second;
  const { d: d2 } = deps({ store: d.store, send: async (h) => { second = h["Idempotency-Key"]; return { success: true }; } });
  await W.runWrite(d2);
  assert.equal(second, keys[0]);
  assert.equal(d2.store.has(W.fingerprint("POST", "/api/sales", d.bodyText)), false);
});

test("a different bill (other body) never reuses the unknown key", async () => {
  const store = newStore();
  const { d } = deps({ store, send: async () => { throw netErr(); } });
  await assert.rejects(W.runWrite(d));
  const sent = [];
  const { d: other } = deps({ store, bodyText: '{"items":[2]}', send: async (h) => { sent.push(h["Idempotency-Key"]); return {}; } });
  await W.runWrite(other);
  assert.notEqual(sent[0], [...store["pending"].values()][0]?.key);
});

test("an expired unknown key blocks a fresh write instead of silently duplicating it", () => {
  const s = new W.KeyStore(() => `k${++n}`, 600000);
  const k1 = s.begin("fp", 0);
  assert.equal(s.begin("fp", 599999), k1);
  assert.throws(() => s.begin("fp", 600001), /too old to retry safely/);
});

test("pending keys survive reload without persisting bill data", () => {
  const values = new Map();
  const storage = { getItem: (k) => values.get(k) ?? null, setItem: (k, v) => values.set(k, v) };
  const fp = W.fingerprint("POST", "/api/sales", '{"customer_name":"Private Name"}', 1);
  const first = new W.KeyStore(() => "random-key-0001", 600000, storage, "shop1-user1");
  assert.equal(first.begin(fp, 1), "random-key-0001");
  assert.ok(!values.get("shop1-user1").includes("Private Name"));
  const reload = new W.KeyStore(() => "different-key-0002", 600000, storage, "shop1-user1");
  assert.equal(reload.begin(fp, 2), "random-key-0001");
  reload.settle(fp);
  assert.equal(new W.KeyStore(() => "new-key-00003", 600000, storage, "shop1-user1").begin(fp, 3), "new-key-00003");
  assert.equal(new W.KeyStore(() => "other-user-key", 600000, storage, "shop1-user2").begin(fp, 3), "other-user-key");
});

test("a normal refusal (HTTP 4xx) spends the key; the corrected retry gets a new one", async () => {
  const store = newStore();
  const { d } = deps({ store, send: async () => { throw new HttpErr(422); } });
  await assert.rejects(W.runWrite(d), (e) => e instanceof HttpErr);
  assert.equal(store.has(W.fingerprint("POST", "/api/sales", d.bodyText)), false);
});

test("409 'still being processed': waits and asks again with the SAME key, which then returns the stored answer", async () => {
  let n409 = 0;
  const keys = [];
  const waits = [];
  const { d } = deps({ sleep: async (ms) => { waits.push(ms); }, send: async (h) => { keys.push(h["Idempotency-Key"]); if (++n409 <= 2) throw new HttpErr(409); return { success: true, sale_id: 5 }; } });
  const out = await W.runWrite(d);
  assert.equal(out.sale_id, 5);
  assert.equal(new Set(keys).size, 1);
  assert.deepEqual(waits, [700, 1500]);
  assert.equal(d.store.has(W.fingerprint("POST", "/api/sales", d.bodyText)), false);
});

test("a 409 that never clears reaches the owner after the waits and the key is KEPT for the next press", async () => {
  const store = newStore();
  let calls = 0;
  const { d } = deps({ store, send: async () => { calls++; throw new HttpErr(409); } });
  await assert.rejects(W.runWrite(d), (e) => e instanceof HttpErr);
  assert.equal(calls, 4);                                            // first try + 3 waits
  assert.equal(store.has(W.fingerprint("POST", "/api/sales", d.bodyText)), true);
});

test("waiting for a busy server does not use up the retries for a dropped connection", async () => {
  let n = 0;
  const keys = [];
  const { d } = deps({ send: async (h) => { keys.push(h["Idempotency-Key"]); n++; if (n === 1) throw new HttpErr(409); if (n === 2 || n === 3) throw netErr(); return { success: true }; } });
  await W.runWrite(d);
  assert.equal(n, 4);
  assert.equal(new Set(keys).size, 1);
});

test("non-money writes: no key, no automatic retry, still blocked while disconnected", async () => {
  const keys = [];
  let tries = 0;
  const { d } = deps({ method: "PUT", path: "/api/products/3", send: async (h) => { keys.push(h); tries++; throw netErr(); } });
  await assert.rejects(W.runWrite(d), (e) => e.kind === "unknown_outcome");
  assert.equal(tries, 1);
  assert.deepEqual(keys, [{}]);
  const { d: b } = deps({ method: "PUT", path: "/api/products/3", conn: () => reconnecting });
  await assert.rejects(W.runWrite(b), (e) => e.kind === "blocked");
});

test("no background bill delivery or localStorage: only pending-key metadata may persist", () => {
  const src = readFileSync(new URL("../src/lib/lanWrites.ts", import.meta.url), "utf8");
  assert.equal(/localStorage|sessionStorage|indexedDB|setTimeout|setInterval/.test(src), false);
});

test("409 unknown_outcome: no waiting, the key is spent so the next Save is a NEW bill after the owner checked the list", async () => {
  const store = newStore();
  const waits = [];
  let calls = 0;
  const { d } = deps({ store, sleep: async (ms) => { waits.push(ms); }, send: async () => { calls++; throw new HttpErr(409, "unknown_outcome"); } });
  await assert.rejects(W.runWrite(d), (e) => e instanceof HttpErr && e.code === "unknown_outcome");
  assert.equal(calls, 1);
  assert.deepEqual(waits, []);
  assert.equal(store.has(W.fingerprint("POST", "/api/sales", d.bodyText)), false);
  const sent = [];
  const { d: d2 } = deps({ store, send: async (h) => { sent.push(h["Idempotency-Key"]); return { success: true }; } });
  await W.runWrite(d2);
  assert.equal(sent.length, 1);
});
