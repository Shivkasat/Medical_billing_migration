import test from "node:test";
import assert from "node:assert/strict";
import { argon2id, argon2Verify } from "hash-wasm";
import { hashAdminPassword, verifyAdminPassword } from "../src/passwords.mjs";

test("trimmed static WASM interoperates with upstream Argon2id at production parameters", async () => {
  const password = "local-interoperability-fixture-only";
  const encoded = await hashAdminPassword(password);
  assert.match(encoded, /^\$argon2id\$v=19\$m=65536,t=3,p=4\$/);
  assert.equal(await argon2Verify({ hash: encoded, password }), true);
  assert.equal(await verifyAdminPassword(encoded, password + "wrong"), false);

  const upstream = await argon2id({ password, salt: new Uint8Array(16).fill(7),
    memorySize: 65536, iterations: 3, parallelism: 4, hashLength: 32, outputType: "encoded" });
  assert.equal(await verifyAdminPassword(upstream, password), true);
});
