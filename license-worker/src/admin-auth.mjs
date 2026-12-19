import { problem, sha256 } from "./activate.mjs";
import { verifyAdminPassword } from "./passwords.mjs";
import { verifyTotp } from "./totp.mjs";

export async function adminPrincipal(request, env, allowSetup = false) {
  const authorization = request.headers.get("Authorization") ?? "";
  if (!/^Bearer mvadm_[A-Za-z0-9_-]{40,64}$/.test(authorization)) return null;
  const hash = await sha256(authorization.slice(7));
  return env.DB.prepare(
    "SELECT u.id, u.username, u.role,s.mfa_verified FROM admin_sessions s JOIN admin_users u ON u.id = s.user_id WHERE s.token_hash = ? AND s.expires_at > ? AND (s.mfa_verified = 1 OR ? = 1) AND u.enabled = 1",
  ).bind(hash, new Date().toISOString(), allowSetup ? 1 : 0).first();
}

export async function adminLogin(request, env) {
  const body = await request.json().catch(() => null);
  if (!body || typeof body.username !== "string" || body.username.length > 80
      || typeof body.password !== "string" || body.password.length > 200) {
    return problem(422, "invalid_request", "The request is not valid.");
  }
  const user = await env.DB.prepare("SELECT * FROM admin_users WHERE username = ?").bind(body.username.trim().toLowerCase()).first();
  const now = new Date();
  if (user?.locked_until && new Date(user.locked_until) > now) {
    return problem(423, "account_locked", "Too many failed sign-ins. Try again later.");
  }
  if (user?.locked_until && new Date(user.locked_until) <= now) {
    await env.DB.prepare("UPDATE admin_users SET failed_attempts=0,locked_until=NULL WHERE id=?").bind(user.id).run();
    user.failed_attempts = 0;
    user.locked_until = null;
  }
  const valid = await verifyAdminPassword(user?.password_hash ?? env.ADMIN_DUMMY_HASH, body.password);
  if (!valid || !user?.enabled) {
    if (user?.enabled) await env.DB.prepare("UPDATE admin_users SET failed_attempts=failed_attempts+1,locked_until=CASE WHEN failed_attempts>=4 THEN ? ELSE locked_until END WHERE id=?")
      .bind(new Date(Date.now() + 15 * 60000).toISOString(), user.id).run();
    return problem(401, "login_failed", "Wrong username or password.");
  }
  if (user.locked_until && new Date(user.locked_until) > new Date()) {
    return problem(423, "account_locked", "Too many failed sign-ins. Try again later.");
  }
  if (!user.mfa_secret_encrypted) {
    const token = "mvadm_" + btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(32))))
      .replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
    const expiresAt = new Date(Date.now() + 10 * 60000).toISOString();
    await env.DB.prepare("INSERT INTO admin_sessions (token_hash,user_id,expires_at,mfa_verified) VALUES (?,?,?,0)")
      .bind(await sha256(token), user.id, expiresAt).run();
    return Response.json({ token, username: user.username, role: user.role, expires_at: expiresAt, mfa_enabled: false, mfa_setup_required: true }, { headers: { "Cache-Control": "no-store" } });
  }
  if (!body.otp) return problem(401, "mfa_required", "Enter the 6-digit code of your authenticator app.");
  let secret;
  try {
    const rawKey = Uint8Array.from(atob(env.ADMIN_MFA_KEY), (value) => value.charCodeAt(0));
    const key = await crypto.subtle.importKey("raw", rawKey, "AES-GCM", false, ["decrypt"]);
    const sealed = Uint8Array.from(atob(user.mfa_secret_encrypted), (value) => value.charCodeAt(0));
    secret = new TextDecoder().decode(await crypto.subtle.decrypt(
      { name: "AES-GCM", iv: sealed.slice(0, 12), additionalData: new TextEncoder().encode(user.id) },
      key, sealed.slice(12),
    ));
  } catch {
    return problem(503, "mfa_unavailable", "Authenticator verification is temporarily unavailable.");
  }
  const step = await verifyTotp(secret, body.otp, user.last_totp_step);
  if (step == null) {
    await env.DB.prepare("UPDATE admin_users SET failed_attempts=failed_attempts+1,locked_until=CASE WHEN failed_attempts>=4 THEN ? ELSE locked_until END WHERE id=?")
      .bind(new Date(Date.now() + 15 * 60000).toISOString(), user.id).run();
    return problem(401, "login_failed", "Wrong username, password or code.");
  }
  const token = "mvadm_" + btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(32))))
    .replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
  const expiresAt = new Date(Date.now() + 8 * 3600000).toISOString();
  const results = await env.DB.batch([
    env.DB.prepare("UPDATE admin_users SET last_totp_step = ?,failed_attempts=0,locked_until=NULL WHERE id = ? AND enabled = 1 AND (last_totp_step IS NULL OR last_totp_step < ?)").bind(step, user.id, step),
    env.DB.prepare("INSERT INTO admin_sessions (token_hash,user_id,expires_at,mfa_verified) SELECT ?,?,?,1 WHERE changes() = 1")
      .bind(await sha256(token), user.id, expiresAt),
    env.DB.prepare("INSERT INTO admin_audit (user_id,action,entity_id,occurred_at) SELECT ?,'login.succeeded',?,? WHERE changes()=1").bind(user.id, user.id, new Date().toISOString()),
  ]);
  if (!results[0].meta.changes || !results[1].meta.changes) return problem(401, "login_failed", "Use a fresh authenticator code.");
  return Response.json({
    token, username: user.username, role: user.role, expires_at: expiresAt,
    mfa_enabled: true, mfa_setup_required: false,
  }, { headers: { "Cache-Control": "no-store" } });
}
