import test from "node:test";
import assert from "node:assert/strict";

// S6b: pure helpers of the desktop Updates page. No React, no flag.
const U = await import("../src/lib/update.ts");

test("every state the updater can write has a title, and only real successes are green", () => {
  for (const s of ["none", "up_to_date", "update_available", "success", "deferred", "failed_no_change", "rolled_back", "rollback_failed", "needs_manual"]) {
    assert.ok(U.describeResult({ state: s }).title.length > 5, s);
  }
  assert.deepEqual(["success", "up_to_date"].map((s) => U.describeResult({ state: s }).tone), ["success", "success"]);
  for (const s of ["rolled_back", "rollback_failed", "failed_no_change", "needs_manual", "deferred"]) assert.notEqual(U.describeResult({ state: s }).tone, "success", s);
});

test("an unknown or missing state is a warning, never success", () => {
  assert.equal(U.describeResult({ state: "mystery" }).tone, "warning");
  assert.match(U.describeResult({ state: "mystery" }).title, /mystery/);
  assert.equal(U.describeResult(null).tone, "secondary");
  assert.equal(U.describeResult(undefined).title, U.describeResult({ state: "none" }).title);
});

test("a failed roll back is the only danger and tells the owner not to reinstall", () => {
  const d = U.describeResult({ state: "rollback_failed" });
  assert.equal(d.tone, "danger");
  assert.match(d.hint, /Do not reinstall/);
  assert.equal(U.describeResult({ state: "rolled_back" }).tone, "warning");
});

test("needsAttention: roll back and manual update yes; postponed, no-change failure and success no", () => {
  assert.equal(U.needsAttention({ state: "rollback_failed" }), true);
  assert.equal(U.needsAttention({ state: "rolled_back" }), true);
  assert.equal(U.needsAttention({ state: "needs_manual" }), true);
  for (const s of ["success", "up_to_date", "deferred", "failed_no_change", "none"]) assert.equal(U.needsAttention({ state: s }), false, s);
});

test("versionLine", () => {
  assert.equal(U.versionLine({ state: "success", from_version: "1.0", to_version: "1.1" }), "1.0 → 1.1");
  assert.equal(U.versionLine({ state: "rolled_back", from_version: "1.0", to_version: "1.1" }), "installed 1.0, offered 1.1");
  assert.equal(U.versionLine({ state: "none" }), "");
  assert.equal(U.versionLine(null), "");
});
