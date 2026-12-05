import test from "node:test";
import assert from "node:assert/strict";

// S6c: pure helpers of the 'update available' strip and page line. No React, no flag.
const U = await import("../src/lib/update.ts");

test("no available update: no banner, no notes", () => {
  for (const r of [null, undefined, { state: "none" }, { state: "success" }, { state: "none", available: null }]) {
    assert.equal(U.availableBanner(r), null);
    assert.equal(U.releaseNotes(r), "");
  }
});

test("an available update gives one line with the version and points to the Start menu; it never says install now", () => {
  const b = U.availableBanner({ state: "none", available: { version: "1.2" } });
  assert.match(b.text, /1\.2/);
  assert.match(b.text, /Start menu/);
  assert.doesNotMatch(b.text, /install now|updating now/i);
});

test("it comes next to a failed last result too (the Updates page shows both)", () => {
  assert.ok(U.availableBanner({ state: "rolled_back", available: { version: "1.2" } }));
});

test("a failed roll back is the only case where the banner stays quiet: the danger message matters more", () => {
  assert.equal(U.availableBanner({ state: "rollback_failed", available: { version: "1.2" } }), null);
});

test("a broken 'available' object is ignored, not shown", () => {
  for (const a of [{}, { version: "" }, { version: "   " }, { version: 5 }, "x"]) {
    assert.equal(U.availableBanner({ state: "none", available: a }), null, JSON.stringify(a));
  }
});

test("release notes are trimmed", () => {
  assert.equal(U.releaseNotes({ state: "none", available: { version: "1.2", notes: "  Faster billing.\n" } }), "Faster billing.");
});

test("the S6b helpers are unchanged: update_available still has an info tone and a title", () => {
  assert.equal(U.describeResult({ state: "update_available" }).tone, "info");
});
