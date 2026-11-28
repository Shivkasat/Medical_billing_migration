import test from "node:test";
import assert from "node:assert/strict";

// S5e: pure sync helpers used by the desktop-only Sync page. No React, no flag.
const S = await import("../src/lib/sync.ts");
const NOW = new Date("2026-11-25T10:00:00Z");
const live = { mode: "sync", agent_running: true, device_code: "A", registered: true, blocked: null, pending_events: 0, parked_events: 0, last_push_at: null, last_pull_at: null,
  inbox_waiting: 0, inbox_waiting_upgrade: 0, inbox_failed: 0, conflicts_open: 0, onboarding_state: "live", onboarding_role: "first", merge: null, recovery: { needed: null, server_own_events: null },
  last_error: null, last_integrity_check: null, maintenance_last_at: null };

test("summarize: the owner sees the most urgent thing first", () => {
  assert.equal(S.summarize(live).level, "success");
  assert.equal(S.summarize({ ...live, conflicts_open: 2, parked_events: 1 }).headline, "Some changes are stuck");
  assert.equal(S.summarize({ ...live, conflicts_open: 2 }).headline, "Edits to look at");
  assert.equal(S.summarize({ ...live, pending_events: 3 }).level, "info");
  assert.equal(S.summarize({ ...live, recovery: { needed: "behind_server", server_own_events: "5" }, conflicts_open: 2 }).headline, "Recovery needed");
  const blocked = S.summarize({ ...live, blocked: "device_revoked", recovery: { needed: "x", server_own_events: null } });
  assert.equal(blocked.level, "danger");
  assert.equal(blocked.detail, "This computer was removed from the shop's sync by the owner.");
  assert.equal(S.summarize({ ...live, blocked: "something_new" }).detail, "Reason: something_new.");
  assert.equal(S.summarize({ ...live, onboarding_state: "registered" }).headline, "Setting up");
  assert.equal(S.summarize({ ...live, registered: false, last_error: { event: "x", detail: "no internet", at: "" } }).detail, "no internet");
  assert.equal(S.summarize({ ...live, agent_running: false }).headline, "Sync is not running");
  assert.match(S.summarize({ ...live, conflicts_open: 2 }).detail, /^2 changes were made on two computers at once/);
  assert.match(S.summarize({ ...live, conflicts_open: 1 }).detail, /^1 change was made on two computers at once/);
});

test("ago: honest wording and never negative", () => {
  assert.equal(S.ago(null, NOW), "never");
  assert.equal(S.ago("2026-11-25T09:59:40Z", NOW), "just now");
  assert.equal(S.ago("2026-11-25T09:30:00Z", NOW), "30 min ago");
  assert.equal(S.ago("2026-11-25T07:00:00Z", NOW), "3 h ago");
  assert.equal(S.ago("2026-11-22T10:00:00Z", NOW), "3 d ago");
  assert.equal(S.ago("2026-11-25T11:00:00Z", NOW), "just now", "a clock ahead of this one is not shown as negative");
  assert.equal(S.ago("not a date", NOW), "not a date");
});

test("devices: this computer first, lag in plain words", () => {
  const list = [{ device_code: "C", health: "silent" }, { device_code: "B", health: "ok" }, { device_code: "A", health: "behind", this_device: true }];
  assert.deepEqual(S.orderDevices(list).map((d) => d.device_code), ["A", "B", "C"]);
  assert.equal(S.lagText({ lag_events: 0 }), "none");
  assert.equal(S.lagText({ lag_events: 1 }), "1 change behind");
  assert.equal(S.lagText({ lag_events: 7 }), "7 changes behind");
  assert.equal(S.lagText({ lag_events: null }), "—");
  assert.equal(S.HEALTH_LABEL.revoked.level, "danger");
});

const rep = (over = {}) => ({ state: "match", entities: { product: { local: 2, cloud: 2, match: true }, customer: { local: 1, cloud: 1, match: true } },
  ledger: { local_movements: 3, cloud_movements: 3, local_qty_total: 9, cloud_qty_total: 9, movements_match: true, products_match: true, difference_count: 0, differences: [] },
  counters: { mismatch_count: 0, mismatches: [] }, transport: {}, notes: [], checked_at: "", ...over });

test("integritySummary: says what differs and that nothing was changed", () => {
  assert.equal(S.integritySummary(rep()).level, "success");
  const bad = rep({ state: "mismatch", entities: { product: { local: 2, cloud: 3, match: false }, customer: { local: 1, cloud: 1, match: true } },
    ledger: { ...rep().ledger, movements_match: false, products_match: false, difference_count: 1 }, counters: { mismatch_count: 2, mismatches: [] } });
  const r = S.integritySummary(bad);
  assert.equal(r.level, "danger");
  assert.match(r.detail, /Medicines differ from the cloud/);
  assert.match(r.detail, /stock history differs for 1 medicine;/);
  assert.match(r.detail, /2 stock counts do not match/);
  assert.match(r.detail, /Nothing was changed\.$/);
  const inc = S.integritySummary({ ...bad, state: "inconclusive" });
  assert.equal(inc.level, "warning");
  assert.match(inc.detail, /sync, then check again/);
});

test("merge: only a waiting report can be approved; counts for the screen", () => {
  assert.equal(S.canApproveMerge({ state: "reported" }), true);
  for (const st of ["approved", "publishing", "cancelled", "done", null, undefined]) assert.equal(S.canApproveMerge({ state: st }), false, String(st));
  assert.deepEqual(S.mergeCounts({ report: { risky: [1, 2], conflicts: [1] } }), { risky: 2, conflicts: 1 });
  assert.deepEqual(S.mergeCounts({}), { risky: 0, conflicts: 0 });
});

test("recovery steps keep their order; device ids are cleaned and checked", () => {
  assert.deepEqual(S.RECOVERY_STEPS.map((x) => x.key), ["assess", "verify", "confirm"]);
  const u = "3f2504e0-4f89-41d3-9a0c-0305e82c3301";
  assert.equal(S.cleanDeviceId(`  ${u.toUpperCase()}\n`), u);
  assert.equal(S.looksLikeUuid(u), true);
  assert.equal(S.looksLikeUuid("3f2504e0"), false);
  assert.equal(S.looksLikeUuid(S.cleanDeviceId("device: " + u + "!")), false, "stray words are not stripped to a valid id: the shape check fails and the button stays off");
});

test("resultRows: numbers and texts as they are, lists counted, nested skipped", () => {
  assert.deepEqual(S.resultRows({ own_events_on_server: 12, missing_locally: 0, sample: [1, 2], nested: { a: 1 }, none: null, note: "ok" }),
    [["own events on server", "12"], ["missing locally", "0"], ["sample", "2 items"], ["note", "ok"]]);
  assert.deepEqual(S.resultRows(null), []);
  assert.deepEqual(S.resultRows({ x: [1] }), [["x", "1 item"]]);
});
