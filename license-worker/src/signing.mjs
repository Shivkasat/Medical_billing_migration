const encoder = new TextEncoder();

function base64Url(bytes) {
  return btoa(String.fromCharCode(...bytes))
    .replaceAll("+", "-")
    .replaceAll("/", "_")
    .replace(/=+$/, "");
}

export async function signEnvelope(privateKey, keyId, payload, type, domain) {
  const header = { alg: "EdDSA", kid: keyId, typ: type };
  const encodedHeader = base64Url(encoder.encode(JSON.stringify(header)));
  const encodedPayload = base64Url(encoder.encode(JSON.stringify(payload)));
  const envelope = `${encodedHeader}.${encodedPayload}`;
  const signature = await crypto.subtle.sign(
    "Ed25519",
    privateKey,
    encoder.encode(`${domain}\0${envelope}`),
  );
  return `${envelope}.${base64Url(new Uint8Array(signature))}`;
}

export function signLicence(privateKey, keyId, payload) {
  return signEnvelope(privateKey, keyId, payload, "medverse-licence/1", "medverse-licence-v1");
}

export async function publicKeySet(env) {
  const registry = JSON.parse(env.LICENCE_PUBLIC_KEYS);
  if (registry.keys.find((key) => key.status === "active")?.kid !== env.LICENCE_KEY_ID) {
    throw new Error("Active licence key does not match signing configuration");
  }
  const signingKey = await crypto.subtle.importKey("jwk", JSON.parse(env.LICENCE_SIGNING_JWK), "Ed25519", false, ["sign"]);
  const issuedAt = new Date().toISOString().replace(/\.\d{3}Z$/, "Z");
  const statement = await signEnvelope(signingKey, env.LICENCE_KEY_ID, {
    schema: 1,
    purpose: "licence",
    issued_at: issuedAt,
    keys: registry.keys,
  }, "medverse-keyset/1", "medverse-keyset-v1");
  return {
    schema: 1,
    purpose: "licence",
    environment: registry.environment,
    token_alg: "EdDSA",
    token_typ: "medverse-licence/1",
    keys: registry.keys,
    statement,
  };
}
