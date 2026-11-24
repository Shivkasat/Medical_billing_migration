import test from "node:test";
import assert from "node:assert/strict";

// S3c: pure licence helpers used by the desktop-only pages. No React, no flag.
const L = await import("../src/lib/licence.ts");
const NOW = new Date("2026-11-14T10:00:00Z");
const ok = { success: true, state: "valid", writable: true, message: "ok", action: null };

test("no banner for a healthy licence or while status is unknown", () => {
  assert.equal(L.bannerFor(undefined, NOW), null);
  assert.equal(L.bannerFor(null, NOW), null);
  assert.equal(L.bannerFor(ok, NOW), null);
});

test("not writable = red read-only banner with the action hint", () => {
  const b = L.bannerFor({ ...ok, state: "expired", writable: false, message: "Licence expired.", action: "renew" }, NOW);
  assert.equal(b.level, "danger");
  assert.match(b.text, /^Read-only mode: Licence expired\./);
  assert.match(b.text, /Renew the licence/);
});

test("unknown action does not print 'undefined'", () => {
  const b = L.bannerFor({ ...ok, writable: false, message: "x", action: "zzz" }, NOW);
  assert.equal(b.text.includes("undefined"), false);
});

test("overdue check = yellow with days left, 'stops today' at zero", () => {
  const w = L.bannerFor({ ...ok, refresh_overdue: true, grace_deadline: "2026-11-17T10:00:00Z" }, NOW);
  assert.equal(w.level, "warning");
  assert.match(w.text, /3 more days/);
  assert.match(L.bannerFor({ ...ok, refresh_overdue: true, grace_deadline: "2026-11-15T09:00:00Z" }, NOW).text, /Billing stops today/);
  assert.match(L.bannerFor({ ...ok, refresh_overdue: true, grace_deadline: "2026-11-15T11:00:00Z" }, NOW).text, /1 more day\./);
  assert.match(L.bannerFor({ ...ok, refresh_overdue: true, grace_deadline: null }, NOW).text, /could not be checked/);
});

test("dev key set shows an info banner, prod does not", () => {
  assert.equal(L.bannerFor({ ...ok, key_environment: "dev" }, NOW).level, "info");
  assert.equal(L.bannerFor({ ...ok, key_environment: "prod" }, NOW), null);
});

test("daysUntil handles junk", () => {
  assert.equal(L.daysUntil(null, NOW), null);
  assert.equal(L.daysUntil("not a date", NOW), null);
  assert.equal(L.daysUntil("2026-11-16T10:00:00Z", NOW), 2);
});

test("first run only when the service says there is no shop", () => {
  assert.equal(L.needsFirstRun({ ...ok, has_shop: false }), true);
  assert.equal(L.needsFirstRun({ ...ok, has_shop: true }), false);
  assert.equal(L.needsFirstRun({ ...ok }), false);
  assert.equal(L.needsFirstRun(undefined), false);
});

test("key normalising", () => {
  assert.equal(L.normaliseKey("  mvlk-abcde \n fghij "), "MVLK-ABCDEFGHIJ");
});

const good = { licenseKey: "MVLK-AAAAA-BBBBB", shopName: "Shree Medical", ownerName: "Ramesh", mobile: "9876543210", username: "ramesh", password: "longenough", password2: "longenough", email: "" };

test("valid form has no errors and builds the API body", () => {
  assert.deepEqual(L.validateShopForm(good), {});
  const body = L.activationBody({ ...good, licenseKey: " mvlk-aaaaa-bbbbb ", email: " a@b.co " });
  assert.equal(body.license_key, "MVLK-AAAAA-BBBBB");
  assert.deepEqual(body.shop, { shop_name: "Shree Medical", owner_name: "Ramesh", mobile: "9876543210", username: "ramesh", password: "longenough", email: "a@b.co" });
  assert.equal("email" in L.activationBody(good).shop, false);
});

test("each bad field is reported", () => {
  const e = L.validateShopForm(L.EMPTY_SHOP_FORM);
  for (const k of ["licenseKey", "shopName", "ownerName", "mobile", "username", "password"]) assert.ok(e[k], k);
  assert.ok(L.validateShopForm({ ...good, password2: "other" }).password2);
  assert.ok(L.validateShopForm({ ...good, password: "short", password2: "short" }).password);
  assert.ok(L.validateShopForm({ ...good, username: "has space" }).username);
  assert.ok(L.validateShopForm({ ...good, email: "nope" }).email);
  assert.ok(L.validateShopForm({ ...good, shopName: "x".repeat(201) }).shopName);
});

test("every state the backend can send has a label", () => {
  for (const s of ["valid", "unlicensed", "not_started", "expired", "grace_exceeded", "revoked", "deactivated", "reactivation_needed", "wrong_tenant", "clock_rollback", "tampered"]) {
    assert.ok(L.STATE_LABEL[s], s);
  }
});
