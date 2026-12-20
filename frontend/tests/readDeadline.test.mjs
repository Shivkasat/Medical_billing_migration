import test from "node:test";
import assert from "node:assert/strict";
import { readWithDeadline } from "../src/lib/readDeadline.ts";

test("desktop reads return a complete response", async () => {
  const result = await readWithDeadline("/healthz", {}, 1000, async () => new Response('{"status":"ok"}'));
  assert.equal(result.response.status, 200);
  assert.equal(JSON.parse(result.text).status, "ok");
});

test("a read with no headers times out and aborts the underlying fetch", async () => {
  let signal;
  await assert.rejects(readWithDeadline("/api/sales/1", {}, 5, async (_, init) => {
    signal = init.signal;
    return new Promise(() => {});
  }), TypeError);
  assert.equal(signal.aborted, true);
});

test("the deadline also covers a stalled response body", async () => {
  await assert.rejects(readWithDeadline("/api/sales/1", {}, 5, async () => ({ text: () => new Promise(() => {}) })), TypeError);
});
