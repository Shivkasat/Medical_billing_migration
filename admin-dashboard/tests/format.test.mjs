import test from "node:test";
import assert from "node:assert/strict";

const F = await import("../src/lib/format.ts");

test("dates are shown in UTC, empty is a dash, odd text is shown as it is", () => {
  assert.equal(F.fmtDate("2026-12-01T09:05:33Z"), "2026-12-01 09:05 UTC");
  assert.equal(F.fmtDate(null), "-");
  assert.equal(F.fmtDate("yesterday"), "yesterday");
});

test("ago", () => {
  assert.equal(F.ago(0), "today");
  assert.equal(F.ago(1), "1 day ago");
  assert.equal(F.ago(30), "30 days ago");
  assert.equal(F.ago(null), "-");
});

test("tones: only 'current' is green; unknown versions are grey, never red", () => {
  assert.equal(F.standingTone("current"), "ok");
  assert.equal(F.standingTone("behind"), "warn");
  assert.equal(F.standingTone("unsupported"), "bad");
  assert.equal(F.standingTone("unknown"), "muted");
  assert.equal(F.standingTone(undefined), "muted");
  assert.equal(F.standingLabel("unsupported"), "too old");
  assert.equal(F.licenceTone("active"), "ok");
  assert.equal(F.licenceTone("revoked"), "bad");
  assert.equal(F.licenceTone("not_started"), "warn");
  assert.equal(F.syncTone("ok"), "ok");
  assert.equal(F.syncTone("silent"), "warn");
  assert.equal(F.syncTone("revoked"), "bad");
  assert.equal(F.syncTone("???"), "muted");
});

test("error sentences never echo a stack trace or raw body", () => {
  assert.match(F.errorMessage(401, { error: { code: "mfa_required" } }), /6-digit/);
  assert.match(F.errorMessage(401, { error: { code: "login_failed" } }), /Wrong username, password or code/);
  assert.match(F.errorMessage(423, { error: { code: "account_locked" } }), /Too many/);
  assert.match(F.errorMessage(403, { error: { code: "mfa_setup_required" } }), /Account/);
  assert.equal(F.errorMessage(409, { error: { code: "conflict", message: "Version 1.1 is already registered." } }), "Version 1.1 is already registered.");
  assert.match(F.errorMessage(422, { error: { message: "The request is not valid.", details: { fields: [{ field: "reason", problem: "x" }] } } }), /reason/);
  assert.match(F.errorMessage(500, null), /server had a problem/);
  assert.match(F.errorMessage(401, null), /Sign in again/);
  assert.match(F.errorMessage(418, undefined), /418/);
});

test("hash routing: unknown or hostile hashes fall back to the overview", () => {
  assert.deepEqual(F.parseHash("#/licences/abc-123"), { page: "licences", id: "abc-123" });
  assert.deepEqual(F.parseHash("#/devices"), { page: "devices", id: null });
  assert.deepEqual(F.parseHash(""), { page: "overview", id: null });
  assert.deepEqual(F.parseHash("#/nope/1"), { page: "overview", id: null });
  assert.deepEqual(F.parseHash("#/licences/<script>"), { page: "licences", id: null });
  assert.deepEqual(F.parseHash("#/licences/" + "a".repeat(80)), { page: "licences", id: null });
});

test("roles: viewers and support never see the admin users page; write rights follow the server", () => {
  assert.ok(F.visiblePages("owner").includes("users"));
  assert.ok(!F.visiblePages("support").includes("users"));
  assert.ok(!F.visiblePages("viewer").includes("users"));
  assert.ok(!F.visiblePages("viewer").includes("audit"));
  assert.ok(F.visiblePages("support").includes("audit"));
  assert.deepEqual(F.visiblePages("stranger"), []);
  assert.equal(F.canWrite("owner", "owner"), true);
  assert.equal(F.canWrite("support", "owner"), false);
  assert.equal(F.canWrite("support", "support"), true);
  assert.equal(F.canWrite("viewer", "support"), false);
  assert.equal(F.canWrite(null, "support"), false);
});

test("pasted manifest: shape problems are named, a signed manifest passes (the server checks the signature)", () => {
  assert.match(F.manifestProblem(""), /Paste/);
  assert.match(F.manifestProblem("{nope"), /not JSON/);
  assert.match(F.manifestProblem('{"channel":"stable"}'), /payload/);
  assert.match(F.manifestProblem('{"payload":1,"signature":{}}'), /payload/);
  assert.match(F.manifestProblem("x".repeat(70000)), /too large/);
  assert.equal(F.manifestProblem('{"payload":{"version":"1.1"},"signature":{"alg":"Ed25519"}}'), null);
});

test("sizes and hashes", () => {
  assert.equal(F.bytes(512), "512 B");
  assert.equal(F.bytes(2048), "2.0 KB");
  assert.equal(F.bytes(5 * 1024 * 1024), "5.0 MB");
  assert.equal(F.bytes(null), "-");
  assert.equal(F.shortHash("ab".repeat(32)), "abababababab...");
});
