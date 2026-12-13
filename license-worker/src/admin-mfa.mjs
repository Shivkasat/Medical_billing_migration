import { problem, sha256 } from "./activate.mjs";
import { verifyTotp } from "./totp.mjs";

async function seal(secret, userId, env) {
  const key = await crypto.subtle.importKey("raw", Uint8Array.from(atob(env.ADMIN_MFA_KEY), (c) => c.charCodeAt(0)), "AES-GCM", false, ["encrypt"]);
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const data = await crypto.subtle.encrypt({ name: "AES-GCM", iv, additionalData: new TextEncoder().encode(userId) }, key, new TextEncoder().encode(secret));
  const result = new Uint8Array(iv.length + data.byteLength);
  result.set(iv);
  result.set(new Uint8Array(data), iv.length);
  return btoa(String.fromCharCode(...result));
}

export async function adminMfa(request, env, principal) {
  const path = new URL(request.url).pathname;
  const user = await env.DB.prepare("SELECT mfa_secret_encrypted FROM admin_users WHERE id=?").bind(principal.id).first();
  if (path.endsWith("/me") && request.method === "GET") {
    return Response.json({ ...principal, mfa_enabled: !!user.mfa_secret_encrypted, mfa_available: true, mfa_required: true }, { headers: { "Cache-Control": "no-store" } });
  }
  if (request.method !== "POST" || user.mfa_secret_encrypted) return problem(409, "mfa_state", "Two-step sign-in is already enabled.");
  const sessionHash = await sha256(request.headers.get("Authorization").slice(7));
  if (path.endsWith("/setup")) {
    const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
    const secret = Array.from(crypto.getRandomValues(new Uint8Array(32)), (byte) => alphabet[byte & 31]).join("");
    await env.DB.prepare("UPDATE admin_sessions SET pending_mfa_secret=? WHERE token_hash=? AND mfa_verified=0").bind(await seal(secret, principal.id, env), sessionHash).run();
    return Response.json({ secret, otpauth_uri: "otpauth://totp/Mediverese:" + encodeURIComponent(principal.username) + "?issuer=Mediverese&secret=" + secret }, { headers: { "Cache-Control": "no-store" } });
  }
  const session = await env.DB.prepare("SELECT pending_mfa_secret FROM admin_sessions WHERE token_hash=?").bind(sessionHash).first();
  if (!session?.pending_mfa_secret) return problem(409, "mfa_state", "Start authenticator setup first.");
  const bytes = Uint8Array.from(atob(session.pending_mfa_secret), (c) => c.charCodeAt(0));
  const key = await crypto.subtle.importKey("raw", Uint8Array.from(atob(env.ADMIN_MFA_KEY), (c) => c.charCodeAt(0)), "AES-GCM", false, ["decrypt"]);
  const secret = new TextDecoder().decode(await crypto.subtle.decrypt({ name: "AES-GCM", iv: bytes.slice(0, 12), additionalData: new TextEncoder().encode(principal.id) }, key, bytes.slice(12)));
  const body = await request.json().catch(() => null);
  const step = await verifyTotp(secret, body?.code, null);
  if (step == null) return problem(401, "login_failed", "Enter a valid authenticator code.");
  const result = await env.DB.batch([
    env.DB.prepare("UPDATE admin_users SET mfa_secret_encrypted=?,last_totp_step=? WHERE id=? AND mfa_secret_encrypted IS NULL").bind(session.pending_mfa_secret, step, principal.id),
    env.DB.prepare("UPDATE admin_sessions SET mfa_verified=1,pending_mfa_secret=NULL WHERE token_hash=? AND changes()=1").bind(sessionHash),
    env.DB.prepare("DELETE FROM admin_sessions WHERE user_id=? AND token_hash!=? AND EXISTS (SELECT 1 FROM admin_sessions current_session WHERE current_session.token_hash=? AND current_session.mfa_verified=1)")
      .bind(principal.id, sessionHash, sessionHash),
    env.DB.prepare("INSERT INTO admin_audit (user_id,action,entity_id,occurred_at) SELECT ?,'mfa.enabled',?,? WHERE EXISTS (SELECT 1 FROM admin_sessions WHERE token_hash=? AND mfa_verified=1)")
      .bind(principal.id, principal.id, new Date().toISOString(), sessionHash),
  ]);
  if (!result[0].meta.changes) return problem(409, "mfa_state", "Authenticator state changed. Sign in again.");
  return Response.json({ status: "enabled" }, { headers: { "Cache-Control": "no-store" } });
}
