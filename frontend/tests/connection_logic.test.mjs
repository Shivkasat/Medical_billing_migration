import test from "node:test";
import assert from "node:assert/strict";

// S4b: the connection state machine of a LAN Server session (pure functions, no DOM, no timers).
const C = await import("../src/lib/connection.ts");
const ID = { api_version: 1, app_version: "1.0.0" };
const ok = (c, now = 1000, identity = ID) => C.step(c, { type: "ok", identity, now });
const fail = (c, now) => C.step(c, { type: "fail", now });

test("starts connecting, first answer = connected, no banner, writes allowed", () => {
  assert.equal(C.initialConn.state, "connecting");
  assert.equal(C.blocksWrites(C.initialConn), false);
  const c = ok(C.initialConn);
  assert.equal(c.state, "connected");
  assert.equal(C.bannerFor(c), null);
  assert.equal(C.blocksWrites(c), false);
  assert.equal(C.nextDelayMs(c), C.POLL_MS);
});

test("first failure = reconnecting (warning, writes paused), third failure = unreachable (danger)", () => {
  let c = ok(C.initialConn, 0);
  c = fail(c, 1000);
  assert.equal(c.state, "reconnecting");
  assert.equal(C.bannerFor(c).level, "warning");
  assert.match(C.bannerFor(c).text, /Billing and saving are paused/);
  assert.equal(C.blocksWrites(c), true);
  c = fail(c, 3000);
  assert.equal(c.state, "reconnecting");
  c = fail(c, 7000);
  assert.equal(c.state, "unreachable");
  assert.equal(C.bannerFor(c).level, "danger");
  assert.match(C.bannerFor(c).text, /nothing is stored on this PC/);
  assert.equal(C.blocksWrites(c), true);
});

test("20 seconds of failing is unreachable even with few checks", () => {
  let c = ok(C.initialConn, 0);
  c = fail(c, 1000);
  c = fail(c, 22000);
  assert.equal(c.state, "unreachable");
});

test("backoff 2, 4, 8, 15, 30 seconds and then stays at 30", () => {
  let c = ok(C.initialConn, 0);
  const delays = [];
  for (let i = 1; i <= 8; i++) {
    c = fail(c, i * 1000);
    delays.push(C.nextDelayMs(c));
  }
  assert.deepEqual(delays, [2000, 4000, 8000, 15000, 30000, 30000, 30000, 30000]);
});

test("cable back: connected again, failure counters reset, banner gone, writes allowed", () => {
  let c = ok(C.initialConn, 0);
  for (let i = 1; i <= 5; i++) c = fail(c, i * 10000);
  assert.equal(c.state, "unreachable");
  c = ok(c, 80000);
  assert.equal(c.state, "connected");
  assert.equal(c.failures, 0);
  assert.equal(c.firstFailureAt, null);
  assert.equal(C.bannerFor(c), null);
  assert.equal(C.blocksWrites(c), false);
  assert.equal(C.nextDelayMs(c), C.POLL_MS);
  c = fail(c, 90000);                       // a new outage starts counting from zero
  assert.equal(c.state, "reconnecting");
  assert.equal(c.failures, 1);
});

test("a changed API version is version_mismatch and sticky until reload", () => {
  let c = ok(C.initialConn, 0);
  c = ok(c, 10000, { api_version: 2, app_version: "1.1.0" });
  assert.equal(c.state, "version_mismatch");
  assert.match(C.bannerFor(c).text, /Reload this page/);
  assert.equal(C.blocksWrites(c), true);
  c = ok(c, 20000, ID);                     // even if it answers like the old version again
  assert.equal(c.state, "version_mismatch");
  c = fail(c, 30000);
  assert.equal(c.state, "version_mismatch");
  assert.equal(C.nextDelayMs(c), 30000);
});

test("same API but a new app version = only an info note, writes stay allowed", () => {
  let c = ok(C.initialConn, 0);
  c = ok(c, 10000, { api_version: 1, app_version: "1.0.1" });
  assert.equal(c.state, "connected");
  assert.equal(c.updated, true);
  assert.equal(C.bannerFor(c).level, "info");
  assert.equal(C.blocksWrites(c), false);
});

test("write-blocked messages say nothing was saved and nothing is kept for later", () => {
  for (const state of ["reconnecting", "unreachable", "version_mismatch"]) {
    const m = C.writeBlockedMessage({ ...C.initialConn, state });
    assert.match(m, /^Nothing was saved\./);
  }
  assert.match(C.writeBlockedMessage({ ...C.initialConn, state: "unreachable" }), /Nothing is kept for later/);
});

test("friendly network messages: LAN write = unknown outcome + no second bill; single PC wording differs; no raw browser text", () => {
  assert.match(C.networkErrorMessage(true, true), /may or may not have been saved/);
  assert.match(C.networkErrorMessage(true, true), /will not create a second bill/);
  assert.match(C.networkErrorMessage(false, true), /Reconnecting/);
  assert.match(C.networkErrorMessage(false, false), /starting or restarting/);
  assert.match(C.networkErrorMessage(true, false), /could not be saved/);
  for (const m of [true, false].flatMap((w) => [true, false].map((l) => C.networkErrorMessage(w, l)))) {
    assert.equal(/Failed to fetch|TypeError|NetworkError/i.test(m), false);
  }
});

test("proxy gateway statuses are recognised", () => {
  assert.deepEqual([502, 503, 504, 500, 404, 200].map(C.isGatewayPageStatus), [true, true, true, false, false, false]);
});
