import test from "node:test";
import assert from "node:assert/strict";

// S4b: the monitor with fake timers and a fake server: banners over time, reconnect with back-off, switch-off on a single PC.
const M = await import("../src/lib/lanMonitor.ts");
const C = await import("../src/lib/connection.ts");

function rig(script) {
  let t = 0;
  const timers = [];
  const probes = [];
  const queue = [...script];
  const m = new M.LanMonitor({
    probe: async () => { probes.push(t); const r = queue.length > 1 ? queue.shift() : queue[0]; if (r instanceof Error) throw r; return r; },
    now: () => t,
    setTimer: (fn, ms) => { const h = { fn, at: t + ms, off: false }; timers.push(h); return h; },
    clearTimer: (h) => { if (h) h.off = true; },
  });
  const flush = () => new Promise((r) => setImmediate(r));
  const advance = async (ms) => {
    t += ms;
    for (const h of timers.filter((x) => !x.off && x.at <= t)) { h.off = true; h.fn(); await flush(); }
  };
  return { m, advance, flush, probes, now: () => t };
}
const ID = { api_version: 1, app_version: "1.0.0" };

test("a single PC / cloud (404) switches the monitor off: no banner, no blocking, no more probes", async () => {
  const { m, flush, advance, probes } = rig(["absent"]);
  m.start(); await flush();
  assert.equal(m.isActive(), false);
  assert.equal(m.getConn().state, "connecting");
  m.reportFailure();
  assert.equal(m.getConn().state, "connecting");
  await advance(60000);
  assert.equal(probes.length, 1);
});

test("unplug and replug: connected, reconnecting, unreachable, connected again, polling calmly", async () => {
  const { m, flush, advance, probes } = rig([ID, null, null, null, null, ID]);
  const seen = [];
  m.subscribe(() => seen.push(m.getConn().state));
  m.start(); await flush();
  assert.equal(m.getConn().state, "connected");
  await advance(10000); assert.equal(m.getConn().state, "reconnecting");
  await advance(2000);  assert.equal(m.getConn().state, "reconnecting");
  await advance(4000);  assert.equal(m.getConn().state, "unreachable");
  await advance(8000);  assert.equal(m.getConn().state, "unreachable");
  await advance(15000); assert.equal(m.getConn().state, "connected");
  assert.equal(C.blocksWrites(m.getConn()), false);
  assert.deepEqual(seen, ["connected", "reconnecting", "reconnecting", "unreachable", "unreachable", "connected"]);
  assert.equal(probes.length, 6);
});

test("a failed request is counted at once and triggers a quick re-check", async () => {
  const { m, flush, advance, probes } = rig([ID, ID]);
  m.start(); await flush();
  m.reportFailure();
  assert.equal(m.getConn().state, "reconnecting");
  assert.equal(C.blocksWrites(m.getConn()), true);
  await advance(0); await flush();
  assert.equal(probes.length, 2);
  assert.equal(m.getConn().state, "connected");              // the server answered: the blip is over
});

test("the server is updated while the page is open: version_mismatch banner", async () => {
  const { m, flush, advance } = rig([ID, { api_version: 2, app_version: "2.0.0" }]);
  m.start(); await flush();
  await advance(10000);
  assert.equal(m.getConn().state, "version_mismatch");
  assert.match(C.bannerFor(m.getConn()).text, /Reload this page/);
});

test("no answer before the first success shows nothing (the page was just loaded from this server)", async () => {
  const { m, flush, advance } = rig([null, null, ID]);
  m.start(); await flush();
  assert.equal(m.isActive(), false);
  assert.equal(m.getConn().state, "connecting");
  await advance(3000); await advance(3000);
  assert.equal(m.getConn().state, "connected");
  assert.equal(m.isActive(), true);
});

test("a probe that throws is a failure, never a crash; stop() ends the polling; nudge() checks now", async () => {
  const { m, flush, advance, probes } = rig([ID, new Error("boom"), ID]);
  m.start(); await flush();
  await advance(10000);
  assert.equal(m.getConn().state, "reconnecting");
  m.nudge(); await advance(0); await flush();
  assert.equal(m.getConn().state, "connected");
  m.stop();
  const before = probes.length;
  await advance(120000);
  assert.equal(probes.length, before);
});
