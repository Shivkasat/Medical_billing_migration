import { argon2Verify, argon2id } from "../vendor/static-hash.mjs";

export function hashAdminPassword(password) {
  return argon2id({
    password, salt: crypto.getRandomValues(new Uint8Array(16)), parallelism: 4,
    iterations: 3, memorySize: 65536, hashLength: 32, outputType: "encoded",
  });
}

// Preserve the existing Argon2id parameters. Never lower these to meet a
// hosting quota. Deployment must benchmark this operation in the Worker.
export async function verifyAdminPassword(encodedHash, password) {
  if (typeof encodedHash !== "string" || !encodedHash.startsWith("$argon2id$")
      || typeof password !== "string" || password.length > 200) {
    return false;
  }
  return argon2Verify({ hash: encodedHash, password });
}
