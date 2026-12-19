import test from "node:test";
import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import { readFileSync, readdirSync } from "node:fs";
import { activate, sha256 } from "../src/activate.mjs";
import { handleDevice } from "../src/devices.mjs";
import { adminLogin } from "../src/admin-auth.mjs";
import { hashAdminPassword } from "../src/passwords.mjs";

test("locked admin is rejected before password verification and lookup is normalized", async () => {
  const environment = { DB: { prepare() { return { bind(username) {
    assert.equal(username, "owner");
    return { first: async () => ({ enabled: 1, password_hash: "must-not-be-parsed", locked_until: new Date(Date.now() + 60000).toISOString() }) };
  } }; } } };
  const request = new Request("https://test.example/admin/v1/auth/login", { method: "POST", body: JSON.stringify({ username: " Owner ", password: "test" }) });
  assert.equal((await adminLogin(request, environment)).status, 423);
});

test("expired lockout resets attempts and corrupt MFA data fails closed", async () => {
  const { database, environment, request } = await fixture();
  try {
    const password = "Correct-Test-Password-Only";
    const id = crypto.randomUUID();
    database.prepare("INSERT INTO admin_users (id,username,password_hash,role,failed_attempts,locked_until) VALUES (?,?,?,'owner',5,?)")
      .run(id, "owner", await hashAdminPassword(password), new Date(Date.now() - 60000).toISOString());
    const result = await adminLogin(request({ username: "OWNER", password }), environment);
    assert.equal(result.status, 200);
    assert.equal(database.prepare("SELECT failed_attempts FROM admin_users WHERE id=?").get(id).failed_attempts, 0);
    database.prepare("UPDATE admin_users SET mfa_secret_encrypted='invalid' WHERE id=?").run(id);
    const failed = await adminLogin(request({ username: "owner", password, otp: "123456" }), environment);
    assert.equal(failed.status, 503);
  } finally { database.close(); }
});

async function fixture() {
  const database = new DatabaseSync(":memory:");
  const migrations = new URL("../migrations/", import.meta.url);
  for (const file of readdirSync(migrations).filter((name) => name.endsWith(".sql")).sort()) {
    database.exec(readFileSync(new URL(file, migrations), "utf8"));
  }
  const keys = await crypto.subtle.generateKey("Ed25519", true, ["sign", "verify"]);
  const environment = {
    LICENCE_SIGNING_JWK: JSON.stringify(await crypto.subtle.exportKey("jwk", keys.privateKey)),
    LICENCE_KEY_ID: "test",
    beforeBatch: null,
    DB: {
      prepare(sql) {
        const statement = database.prepare(sql);
        return {
          bind(...arguments_) {
            return {
              first: () => statement.get(...arguments_),
              run: () => ({ meta: statement.run(...arguments_) }),
            };
          },
        };
      },
      batch(statements) {
        environment.beforeBatch?.();
        database.exec("BEGIN");
        try {
          const result = statements.map((statement) => statement.run());
          database.exec("COMMIT");
          return result;
        } catch (error) {
          database.exec("ROLLBACK");
          throw error;
        }
      },
    },
  };
  const key = "MVLK0123456789ABCDEFGHJK";
  database.prepare("INSERT INTO licenses (id,device_limit,key_hash,tenant_id,plan,term,starts_at,expires_at,offline_grace_days) VALUES ('test',1,?,'CL-TEST','starter','monthly','2020-01-01T00:00:00Z','2099-01-01T00:00:00Z',10)")
    .run(await sha256(key));
  const body = { license_key: key, fingerprint_hash: "a".repeat(64), device_name: "Test PC", nonce: crypto.randomUUID() };
  const request = (value) => new Request("https://licence.example/v1", { method: "POST", body: JSON.stringify(value) });
  return { database, environment, body, request };
}

test("activation enforces capacity and refresh tracks the installed version", async () => {
  const { database, environment, body, request } = await fixture();
  try {
    const response = await activate(request(body), environment);
    assert.equal(response.status, 200);
    const device = await response.json();
    const second = await activate(request({ ...body, nonce: crypto.randomUUID(), fingerprint_hash: "b".repeat(64) }), environment);
    assert.equal(second.status, 409);
    const refresh = { device_id: device.device_id, device_secret: device.device_secret, fingerprint_hash: body.fingerprint_hash, app_version: "1.0.8", nonce: crypto.randomUUID() };
    assert.equal((await handleDevice(request(refresh), environment, false)).status, 200);
    assert.equal(database.prepare("SELECT app_version FROM devices WHERE id=?").get(device.device_id).app_version, "1.0.8");
    assert.equal((await handleDevice(request(refresh), environment, false)).status, 409);
  } finally {
    database.close();
  }
});

test("simultaneous activations cannot exceed the one-computer limit", async () => {
  const { database, environment, body, request } = await fixture();
  try {
    const responses = await Promise.all([activate(request(body), environment), activate(request({
      ...body, fingerprint_hash: "b".repeat(64), nonce: crypto.randomUUID(),
    }), environment)]);
    assert.deepEqual(responses.map((response) => response.status).sort(), [200, 409]);
    assert.equal(database.prepare("SELECT count(*) AS total FROM devices WHERE deactivated_at IS NULL").get().total, 1);
  } finally { database.close(); }
});

test("copied credentials reject different hardware, wrong secrets and wrong shops", async () => {
  const { database, environment, body, request } = await fixture();
  try {
    const device = await (await activate(request(body), environment)).json();
    const refresh = { device_id: device.device_id, device_secret: device.device_secret,
      fingerprint_hash: body.fingerprint_hash, nonce: crypto.randomUUID() };
    for (const [change, status, code] of [
      [{ device_secret: "x".repeat(40) }, 401, "device_auth_failed"],
      [{ fingerprint_hash: "b".repeat(64) }, 403, "fingerprint_mismatch"],
      [{ tenant_id: "OTHER-SHOP" }, 403, "wrong_tenant"],
    ]) {
      const response = await handleDevice(request({ ...refresh, ...change, nonce: crypto.randomUUID() }), environment, false);
      assert.equal(response.status, status);
      const result = await response.json();
      assert.equal(result.token, undefined);
      assert.equal(JSON.stringify(result).includes(code), true);
    }
    assert.equal((await handleDevice(request(refresh), environment, false)).status, 200);
    assert.equal((await handleDevice(request(refresh), environment, true)).status, 200);
    assert.equal((await handleDevice(request({ ...refresh, nonce: crypto.randomUUID() }), environment, false)).status, 403);
  } finally { database.close(); }
});

test("expired and not-yet-valid licences cannot refresh", async () => {
  const { database, environment, body, request } = await fixture();
  try {
    const device = await (await activate(request(body), environment)).json();
    const refresh = { device_id: device.device_id, device_secret: device.device_secret, fingerprint_hash: body.fingerprint_hash };
    database.exec("UPDATE licenses SET expires_at='2020-01-02T00:00:00Z'");
    assert.equal((await handleDevice(request({ ...refresh, nonce: crypto.randomUUID() }), environment, false)).status, 403);
    database.exec("UPDATE licenses SET starts_at='2098-01-01T00:00:00Z',expires_at='2099-01-01T00:00:00Z'");
    assert.equal((await handleDevice(request({ ...refresh, nonce: crypto.randomUUID() }), environment, false)).status, 403);
  } finally { database.close(); }
});

test("revocation between the licence read and activation write prevents issuing a token", async () => {
  const { database, environment, body, request } = await fixture();
  try {
    environment.beforeBatch = () => database.prepare("UPDATE licenses SET revoked_at=? WHERE id='test'").run(new Date().toISOString());
    const response = await activate(request(body), environment);
    assert.equal(response.status, 409);
    assert.equal((await response.json()).token, undefined);
    assert.equal(database.prepare("SELECT count(*) AS total FROM devices").get().total, 0);
  } finally {
    database.close();
  }
});

test("revocation between authentication and refresh write prevents issuing a token", async () => {
  const { database, environment, body, request } = await fixture();
  try {
    const device = await (await activate(request(body), environment)).json();
    environment.beforeBatch = () => database.prepare("UPDATE licenses SET revoked_at=? WHERE id='test'").run(new Date().toISOString());
    const response = await handleDevice(request({
      device_id: device.device_id, device_secret: device.device_secret,
      fingerprint_hash: body.fingerprint_hash, nonce: crypto.randomUUID(),
    }), environment, false);
    assert.equal(response.status, 409);
    assert.equal((await response.json()).token, undefined);
  } finally {
    database.close();
  }
});
