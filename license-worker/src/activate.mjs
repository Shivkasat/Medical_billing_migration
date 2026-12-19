import { issueLicence, normalizeLicenceKey } from "./contract.mjs";

const encoder = new TextEncoder();

export async function sha256(value) {
  const digest = await crypto.subtle.digest("SHA-256", encoder.encode(value));
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

export function problem(status, code, message, details = {}) {
  return Response.json({ error: { code, message, details } }, {
    status,
    headers: { "Cache-Control": "no-store" },
  });
}

export async function activate(request, env) {
  const body = await request.json().catch(() => null);
  if (!body || typeof body.fingerprint_hash !== "string" || !/^[a-f0-9]{64}$/.test(body.fingerprint_hash)
      || typeof body.nonce !== "string" || !/^[A-Za-z0-9_+/=.-]{16,128}$/.test(body.nonce)
      || typeof body.device_name !== "string" || !body.device_name.trim() || body.device_name.length > 120
      || (body.app_version != null && (typeof body.app_version !== "string" || body.app_version.length > 40))) {
    return problem(422, "invalid_request", "The request is not valid.");
  }

  const key = normalizeLicenceKey(body.license_key);
  const licence = key && await env.DB.prepare("SELECT * FROM licenses WHERE key_hash = ?").bind(await sha256(key)).first();
  if (!licence) return problem(404, "licence_unknown", "This licence key is not known.");
  if (licence.revoked_at) return problem(403, "licence_revoked", "This licence has been revoked.");
  if (body.tenant_id != null && body.tenant_id !== licence.tenant_id) {
    return problem(403, "wrong_tenant", "This licence belongs to a different store.");
  }
  const now = new Date();
  if (now < new Date(licence.starts_at)) return problem(403, "licence_not_started", "This licence is not valid yet.");
  if (now >= new Date(licence.expires_at)) return problem(403, "licence_expired", "This licence has expired.");

  const existing = await env.DB.prepare(
    "SELECT id FROM devices WHERE license_id = ? AND fingerprint = ? ORDER BY deactivated_at IS NULL DESC LIMIT 1",
  ).bind(licence.id, body.fingerprint_hash).first();
  const deviceId = existing?.id ?? crypto.randomUUID();
  const status = existing ? "reactivate" : "activate";
  const secret = btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(32))))
    .replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
  const secretHash = await sha256(secret);
  const privateKey = await crypto.subtle.importKey("jwk", JSON.parse(env.LICENCE_SIGNING_JWK), "Ed25519", false, ["sign"]);
  const signed = await issueLicence(privateKey, env.LICENCE_KEY_ID, licence, deviceId, body.nonce, now);
  const at = now.toISOString();
  const deviceWrite = existing
    ? env.DB.prepare("UPDATE devices SET secret_hash = ?, name = ?, app_version = ?, last_seen_at = ?, deactivated_at = NULL WHERE id = ? AND EXISTS (SELECT 1 FROM licenses l WHERE l.id=devices.license_id AND l.revoked_at IS NULL AND unixepoch(l.starts_at)<=unixepoch(?) AND unixepoch(l.expires_at)>unixepoch(?))")
      .bind(secretHash, body.device_name, body.app_version ?? null, at, deviceId, at, at)
    : env.DB.prepare("INSERT INTO devices (id, license_id, fingerprint, secret_hash, name, app_version, last_seen_at) SELECT ?, ?, ?, ?, ?, ?, ? FROM licenses WHERE id=? AND revoked_at IS NULL AND unixepoch(starts_at)<=unixepoch(?) AND unixepoch(expires_at)>unixepoch(?)")
      .bind(deviceId, licence.id, body.fingerprint_hash, secretHash, body.device_name, body.app_version ?? null, at, licence.id, at, at);
  try {
    const results = await env.DB.batch([
      env.DB.prepare("INSERT INTO request_nonces (hash, created_at) VALUES (?, ?)").bind(await sha256(body.nonce), at),
      deviceWrite,
      env.DB.prepare("INSERT INTO device_audit (device_id, action, occurred_at) SELECT ?, ?, ? WHERE changes()=1").bind(deviceId, status, at),
    ]);
    if (!results[1].meta.changes) return problem(409, "licence_changed", "Licence state changed. Check it and try again.");
  } catch (error) {
    const message = String(error);
    if (message.includes("request_nonces.hash")) return problem(409, "nonce_replayed", "This request nonce was already used.");
    if (message.includes("active_device_fingerprint") || message.includes("devices.license_id, devices.fingerprint")) {
      return problem(409, "activation_in_progress", "Another activation completed for this computer. Try again.");
    }
    if (message.includes("device_limit")) {
      return problem(409, "device_limit_reached", "The device limit of this licence is reached.", { device_limit: licence.device_limit });
    }
    throw error;
  }
  return Response.json({ ...signed, device_id: deviceId, device_secret: secret, status }, {
    headers: { "Cache-Control": "no-store" },
  });
}
