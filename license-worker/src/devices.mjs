import { problem, sha256 } from "./activate.mjs";
import { issueLicence } from "./contract.mjs";

export async function handleDevice(request, env, deactivating) {
  const body = await request.json().catch(() => null);
  if (!body || typeof body.device_id !== "string" || !/^[a-f0-9-]{36}$/i.test(body.device_id)
      || typeof body.device_secret !== "string" || body.device_secret.length < 20 || body.device_secret.length > 128
      || (body.app_version != null && (typeof body.app_version !== "string" || body.app_version.length > 40))
      || (!deactivating && (typeof body.nonce !== "string" || !/^[A-Za-z0-9_+/=.-]{16,128}$/.test(body.nonce)
        || typeof body.fingerprint_hash !== "string" || !/^[a-f0-9]{64}$/.test(body.fingerprint_hash)))) {
    return problem(422, "invalid_request", "The request is not valid.");
  }

  const secretHash = await sha256(body.device_secret);
  const device = await env.DB.prepare("SELECT * FROM devices WHERE id = ?").bind(body.device_id).first();
  if (!device) return problem(404, "device_unknown", "This device is not registered.");
  if (device.secret_hash !== secretHash) return problem(401, "device_auth_failed", "Device credentials are not valid.");
  const now = new Date();
  const at = now.toISOString();
  if (deactivating) {
    await env.DB.batch([
      env.DB.prepare("UPDATE devices SET deactivated_at = ? WHERE id = ? AND secret_hash = ? AND deactivated_at IS NULL")
        .bind(at, device.id, secretHash),
      env.DB.prepare("INSERT INTO device_audit (device_id,action,occurred_at) SELECT ?,'deactivate',? WHERE changes()=1").bind(device.id, at),
    ]);
    return Response.json({ status: "deactivated", device_id: device.id }, { headers: { "Cache-Control": "no-store" } });
  }

  const licence = await env.DB.prepare("SELECT * FROM licenses WHERE id = ?").bind(device.license_id).first();
  if (device.deactivated_at) return problem(403, "device_deactivated", "This device has been deactivated.");
  if (licence.revoked_at) return problem(403, "licence_revoked", "This licence has been revoked.");
  if (body.tenant_id != null && body.tenant_id !== licence.tenant_id) return problem(403, "wrong_tenant", "This licence belongs to a different store.");
  if (now < new Date(licence.starts_at)) return problem(403, "licence_not_started", "This licence is not valid yet.");
  if (now >= new Date(licence.expires_at)) return problem(403, "licence_expired", "This licence has expired.");
  if (device.fingerprint !== body.fingerprint_hash) return problem(403, "fingerprint_mismatch", "This installation does not match the registered computer.");

  const signingKey = await crypto.subtle.importKey("jwk", JSON.parse(env.LICENCE_SIGNING_JWK), "Ed25519", false, ["sign"]);
  const token = await issueLicence(signingKey, env.LICENCE_KEY_ID, licence, device.id, body.nonce, now);
  const nonceHash = await sha256(body.nonce);
  const results = await env.DB.batch([
    env.DB.prepare("INSERT OR IGNORE INTO request_nonces (hash, created_at) VALUES (?, ?)").bind(nonceHash, at),
    env.DB.prepare(
      "UPDATE devices SET last_seen_at = ?, app_version = COALESCE(?, app_version) WHERE changes() = 1 AND id = ? AND secret_hash = ? AND deactivated_at IS NULL AND EXISTS (SELECT 1 FROM licenses l WHERE l.id=devices.license_id AND l.revoked_at IS NULL AND unixepoch(l.starts_at)<=unixepoch(?) AND unixepoch(l.expires_at)>unixepoch(?))",
    ).bind(at, body.app_version ?? null, device.id, secretHash, at, at),
    env.DB.prepare(
      "INSERT INTO device_audit (device_id, action, occurred_at) SELECT ?, 'refresh', ? WHERE changes() = 1",
    ).bind(device.id, at),
  ]);
  if (!results[0].meta.changes) return problem(409, "nonce_replayed", "This request nonce was already used.");
  if (!results[1].meta.changes) return problem(409, "device_changed", "Device registration changed. Try again.");
  return Response.json(token, { headers: { "Cache-Control": "no-store" } });
}
