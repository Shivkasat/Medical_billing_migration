import test from "node:test";
import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import { readFileSync, readdirSync } from "node:fs";
import { activate, sha256 } from "../src/activate.mjs";
import { handleDevice } from "../src/devices.mjs";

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
