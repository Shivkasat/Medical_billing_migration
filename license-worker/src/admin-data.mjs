import { problem, sha256 } from "./activate.mjs";
import { signEnvelope } from "./signing.mjs";
import { hashAdminPassword, verifyAdminPassword } from "./passwords.mjs";
import { addLicenceTerm } from "./calendar.mjs";

const json = (body) => Response.json(body, { headers: { "Cache-Control": "no-store" } });
const items = async (statement) => json({ items: (await statement.all()).results });

export async function adminData(request, env, principal) {
  const url = new URL(request.url);
  const path = url.pathname.slice("/admin/v1".length);
  const read = request.method === "GET";
  if (!read && !["owner", "support"].includes(principal.role)) return problem(403, "forbidden", "Your role may not do this.");
  const body = read ? null : await request.json().catch(() => null);
  const at = new Date().toISOString();
  if (path === "/fleet/denied" && read) {
    return items(env.DB.prepare("SELECT occurred_at AS at,action,error_code,NULL AS app_version,NULL AS store_id,NULL AS ip FROM request_denials WHERE occurred_at >= ? ORDER BY id DESC LIMIT 50").bind(new Date(Date.now() - 86400000).toISOString()));
  }
  if (path === "/admin-users") {
    if (principal.role !== "owner") return problem(403, "forbidden", "Owner access required.");
    if (read) return items(env.DB.prepare("SELECT id,username,role,enabled AS is_active,mfa_secret_encrypted IS NOT NULL AS mfa_enabled,NULL AS last_login_at FROM admin_users ORDER BY username"));
    if (request.method === "POST") {
      if (!body || typeof body.username !== "string" || !/^[A-Za-z0-9_.-]{1,80}$/.test(body.username)
          || typeof body.password !== "string" || body.password.length < 12 || body.password.length > 200
          || body.username.toLowerCase() === body.password.toLowerCase() || !["owner", "support", "viewer"].includes(body.role)) return problem(422, "invalid_request", "Enter a username, role and password of at least 12 characters.");
      const id = crypto.randomUUID();
      const existing = await env.DB.prepare("SELECT id FROM admin_users WHERE username=?").bind(body.username.toLowerCase()).first();
      if (existing) return problem(409, "conflict", "Username already exists.");
      await env.DB.batch([
        env.DB.prepare("INSERT INTO admin_users (id,username,password_hash,role) VALUES (?,?,?,?)").bind(id, body.username.toLowerCase(), await hashAdminPassword(body.password), body.role),
        env.DB.prepare("INSERT INTO admin_audit (user_id,action,entity_id,occurred_at) VALUES (?,'admin.created',?,?)").bind(principal.id, id, at),
      ]);
      return json({ id });
    }
  }
  const adminUser = path.match(/^\/admin-users\/([a-f0-9-]{36})(\/reset-mfa)?$/i);
  if (adminUser && !read) {
    if (principal.role !== "owner" || principal.id === adminUser[1]) return problem(403, "forbidden", "An owner may manage another administrator.");
    const target = await env.DB.prepare("SELECT id FROM admin_users WHERE id=?").bind(adminUser[1]).first();
    if (!target) return problem(404, "not_found", "Administrator not found.");
    let statement;
    if (adminUser[2] && request.method === "POST") {
      statement = env.DB.prepare("UPDATE admin_users SET mfa_secret_encrypted=NULL,last_totp_step=NULL WHERE id=?").bind(target.id);
    } else if (!adminUser[2] && request.method === "PATCH" && typeof body?.is_active === "boolean") {
      statement = env.DB.prepare("UPDATE admin_users SET enabled=? WHERE id=?").bind(body.is_active ? 1 : 0, target.id);
    } else return problem(422, "invalid_request", "The request is not valid.");
    await env.DB.batch([
      statement,
      env.DB.prepare("DELETE FROM admin_sessions WHERE user_id=?").bind(target.id),
      env.DB.prepare("INSERT INTO admin_audit (user_id,action,entity_id,occurred_at) VALUES (?,'admin.updated',?,?)").bind(principal.id, target.id, at),
    ]);
    return json({ status: "updated" });
  }
  if (path === "/auth/change-password" && request.method === "POST") {
    if (typeof body?.current_password !== "string" || typeof body?.new_password !== "string"
        || body.new_password.length < 12 || body.new_password.length > 200
        || body.new_password.toLowerCase() === principal.username.toLowerCase()) {
      return problem(422, "invalid_request", "Choose a password of 12 to 200 characters.");
    }
    const account = await env.DB.prepare("SELECT password_hash FROM admin_users WHERE id=?").bind(principal.id).first();
    if (!await verifyAdminPassword(account.password_hash, body.current_password)) return problem(401, "login_failed", "Current password is incorrect.");
    const sessionHash = await sha256(request.headers.get("Authorization").slice(7));
    await env.DB.batch([
      env.DB.prepare("UPDATE admin_users SET password_hash=? WHERE id=?").bind(await hashAdminPassword(body.new_password), principal.id),
      env.DB.prepare("DELETE FROM admin_sessions WHERE user_id=? AND token_hash!=?").bind(principal.id, sessionHash),
      env.DB.prepare("INSERT INTO admin_audit (user_id,action,entity_id,occurred_at) VALUES (?,'password.changed',?,?)").bind(principal.id, principal.id, at),
    ]);
    return json({ status: "changed" });
  }
  if (path === "/fleet/devices" && read) {
    const search = url.searchParams.get("q") ?? "";
    const pattern = "%" + search.slice(0, 100) + "%";
    const version = url.searchParams.get("version") ?? "";
    const status = url.searchParams.get("status") ?? "";
    const staleDays = url.searchParams.get("stale_days");
    if (staleDays && !["7", "14", "30"].includes(staleDays)) return problem(422, "invalid_request", "Select a valid stale interval.");
    const cutoff = staleDays ? new Date(Date.now() - Number(staleDays) * 86400000).toISOString() : null;
    const devices = await env.DB.prepare("SELECT * FROM (SELECT d.id AS device_id,d.name,d.app_version,d.last_seen_at,l.id AS licence_id,l.tenant_id AS store_id,t.name AS tenant_name,c.name AS customer_name,CASE WHEN d.deactivated_at IS NULL THEN 'active' ELSE 'deactivated' END AS status,CASE WHEN l.revoked_at IS NOT NULL THEN 'revoked' WHEN l.expires_at<=? THEN 'expired' ELSE 'active' END AS licence_state FROM devices d JOIN licenses l ON d.license_id=l.id JOIN tenants t ON t.id=l.tenant_record_id JOIN customers c ON c.id=t.customer_id) WHERE (?='' OR app_version=?) AND (?='' OR status=?) AND (?='' OR name LIKE ? OR tenant_name LIKE ? OR customer_name LIKE ?) AND (? IS NULL OR last_seen_at<?) ORDER BY last_seen_at DESC LIMIT 200")
      .bind(at, version, version, status, status, search, pattern, pattern, pattern, cutoff, cutoff).all();
    return json({ items: devices.results.map((device) => ({ ...device, standing: "unknown", days_since_seen: Math.max(0, Math.floor((Date.now() - Date.parse(device.last_seen_at)) / 86400000)) })), latest_stable: null });
  }
  const deactivate = path.match(/^\/devices\/([a-f0-9-]{36})\/deactivate$/i);
  if (deactivate && request.method === "POST") {
    await env.DB.batch([
      env.DB.prepare("UPDATE devices SET deactivated_at=? WHERE id=? AND deactivated_at IS NULL").bind(at, deactivate[1]),
      env.DB.prepare("INSERT INTO admin_audit (user_id,action,entity_id,occurred_at) VALUES (?,'device.deactivate',?,?)").bind(principal.id, deactivate[1], at),
    ]);
    return json({ status: "deactivated" });
  }
  if (path === "/audit-log" && read) {
    if (principal.role === "viewer") return problem(403, "forbidden", "Support access required.");
    return items(env.DB.prepare("SELECT a.*,a.occurred_at AS at,'admin' AS actor_type,u.username AS actor_id,'licence' AS entity_type,NULL AS detail,NULL AS ip FROM admin_audit a JOIN admin_users u ON u.id=a.user_id WHERE (?='' OR a.action=?) AND (? IS NULL OR a.id < ?) ORDER BY a.id DESC LIMIT 50")
      .bind(url.searchParams.get("action") ?? "", url.searchParams.get("action") ?? "", url.searchParams.get("before_id"), url.searchParams.get("before_id")));
  }
  const recovery = path.match(/^\/devices\/([a-f0-9-]{36})\/owner-recovery$/i);
  if (recovery && request.method === "POST") {
    if (principal.role !== "owner") return problem(403, "forbidden", "Owner access required.");
    const device = await env.DB.prepare("SELECT d.id,l.tenant_id,l.expires_at FROM devices d JOIN licenses l ON l.id=d.license_id WHERE d.id=? AND d.deactivated_at IS NULL AND l.revoked_at IS NULL AND l.starts_at<=? AND l.expires_at>?").bind(recovery[1], at, at).first();
    if (!device) return problem(403, "forbidden", "Select a computer with an active licence.");
    const expiresAt = new Date(Math.min(Date.parse(at) + 10 * 60000, Date.parse(device.expires_at))).toISOString().replace(/\.\d{3}Z$/, "Z");
    const signingKey = await crypto.subtle.importKey("jwk", JSON.parse(env.LICENCE_SIGNING_JWK), "Ed25519", false, ["sign"]);
    const code = await signEnvelope(signingKey, env.LICENCE_KEY_ID, {
      device_id: device.id, tenant_id: device.tenant_id, issued_at: at.replace(/\.\d{3}Z$/, "Z"), expires_at: expiresAt, id: crypto.randomUUID(),
    }, "medverse-owner-recovery/1", "medverse-owner-recovery/1");
    await env.DB.prepare("INSERT INTO admin_audit (user_id,action,entity_id,occurred_at) VALUES (?,'owner_recovery.issued',?,?)").bind(principal.id, device.id, at).run();
    return json({ code, expires_at: expiresAt });
  }
  if (path === "/summary" && read) {
    return json(await env.DB.prepare(
      "SELECT (SELECT count(*) FROM customers) AS customers,(SELECT count(*) FROM tenants) AS tenants,(SELECT count(*) FROM licenses WHERE revoked_at IS NULL AND starts_at <= ? AND expires_at > ?) AS licences_active,(SELECT count(*) FROM licenses WHERE revoked_at IS NULL AND expires_at <= ?) AS licences_expired,(SELECT count(*) FROM licenses WHERE revoked_at IS NOT NULL) AS licences_revoked,(SELECT count(*) FROM devices WHERE deactivated_at IS NULL) AS devices_active",
    ).bind(at, at, at).first());
  }
  if (path === "/auth/logout" && request.method === "POST") {
    const token = request.headers.get("Authorization").slice(7);
    await env.DB.prepare("DELETE FROM admin_sessions WHERE token_hash=?").bind(await sha256(token)).run();
    return json({ status: "signed_out" });
  }
  if (path === "/fleet/versions" && read) {
    const rows = await env.DB.prepare("SELECT app_version AS version,count(*) AS devices,'unknown' AS standing FROM devices WHERE deactivated_at IS NULL GROUP BY app_version").all();
    return json({ items: rows.results, latest_stable: null, min_supported: null, note: "Pilot releases" });
  }
  if (path === "/fleet/overview" && read) {
    const stale = new Date(Date.now() - 7 * 86400000).toISOString();
    const end = new Date(Date.now() + 30 * 86400000).toISOString();
    const row = await env.DB.prepare("SELECT (SELECT count(*) FROM devices WHERE deactivated_at IS NULL AND last_seen_at < ?) AS devices_stale,(SELECT count(*) FROM licenses WHERE revoked_at IS NULL AND expires_at > ? AND expires_at <= ?) AS licences_expiring_30d")
      .bind(stale, at, end).first();
    const denials = await env.DB.prepare("SELECT count(*) AS total FROM request_denials WHERE occurred_at >= ?").bind(new Date(Date.now() - 86400000).toISOString()).first();
    return json({ ...row, stale_days: 7, denied_24h: denials.total, sync_pushes_pending: 0, sync_pushes_failing: 0 });
  }
  const detail = path.match(/^\/licences\/([a-f0-9-]{36})$/i);
  if (detail && read) {
    const licence = await env.DB.prepare("SELECT * FROM licenses WHERE id=?").bind(detail[1]).first();
    if (!licence) return problem(404, "not_found", "Licence not found.");
    const tenant = await env.DB.prepare("SELECT * FROM tenants WHERE id=?").bind(licence.tenant_record_id).first();
    const devices = await env.DB.prepare("SELECT *,CASE WHEN deactivated_at IS NULL THEN 'active' ELSE 'deactivated' END AS status FROM devices WHERE license_id=?").bind(licence.id).all();
    const active = devices.results.filter((device) => !device.deactivated_at).length;
    const state = licence.revoked_at ? "revoked" : licence.expires_at <= at ? "expired" : licence.starts_at > at ? "not_started" : "active";
    const activity = await env.DB.prepare("SELECT a.occurred_at AS at,a.action,'ok' AS result,d.app_version FROM device_audit a JOIN devices d ON d.id=a.device_id WHERE d.license_id=? ORDER BY a.id DESC LIMIT 100").bind(licence.id).all();
    return json({ licence: { ...licence, state, status: licence.revoked_at ? "revoked" : "active", active_devices: active }, tenant, devices: devices.results, activations: activity.results });
  }
  const action = path.match(/^\/licences\/([a-f0-9-]{36})\/(renew|revoke|reinstate)$/i);
  if (action && request.method === "POST") {
    if (principal.role !== "owner") return problem(403, "forbidden", "Owner access required.");
    const licence = await env.DB.prepare("SELECT * FROM licenses WHERE id=?").bind(action[1]).first();
    if (!licence) return problem(404, "not_found", "Licence not found.");
    let statement;
    if (action[2] === "renew") {
      const expires = addLicenceTerm(new Date(Math.max(Date.now(), Date.parse(licence.expires_at))), licence.term);
      statement = env.DB.prepare("UPDATE licenses SET expires_at=? WHERE id=?").bind(expires.toISOString().replace(/\.\d{3}Z$/, "Z"), licence.id);
    } else if (action[2] === "revoke") {
      if (typeof body?.reason !== "string" || !body.reason.trim() || body.reason.length > 1000) return problem(422, "invalid_request", "Enter a reason.");
      statement = env.DB.prepare("UPDATE licenses SET revoked_at=?,revoked_reason=? WHERE id=?").bind(at, body.reason.trim(), licence.id);
    } else {
      statement = env.DB.prepare("UPDATE licenses SET revoked_at=NULL,revoked_reason=NULL WHERE id=?").bind(licence.id);
    }
    await env.DB.batch([statement, env.DB.prepare("INSERT INTO admin_audit (user_id,action,entity_id,occurred_at) VALUES (?,?,?,?)").bind(principal.id, "licence." + action[2], licence.id, at)]);
    return json({ status: "updated" });
  }

  if (path === "/customers" && read) {
    const search = "%" + (url.searchParams.get("q") ?? "").slice(0, 100) + "%";
    return items(env.DB.prepare("SELECT * FROM customers WHERE name LIKE ? OR email LIKE ? OR phone LIKE ? ORDER BY created_at DESC LIMIT 200").bind(search, search, search));
  }
  if (path === "/customers" && request.method === "POST") {
    if (typeof body?.name !== "string" || !body.name.trim() || body.name.length > 200) return problem(422, "invalid_request", "Enter a customer name.");
    const id = crypto.randomUUID();
    await env.DB.batch([
      env.DB.prepare("INSERT INTO customers (id,name,email,phone,created_at) VALUES (?,?,?,?,?)")
        .bind(id, body.name.trim(), body.email ?? null, body.phone ?? null, at),
      env.DB.prepare("INSERT INTO admin_audit (user_id,action,entity_id,occurred_at) VALUES (?,'customer.created',?,?)").bind(principal.id, id, at),
    ]);
    return json({ id });
  }
  const customer = path.match(/^\/customers\/([a-f0-9-]{36})$/i);
  if (customer && read) {
    const row = await env.DB.prepare("SELECT * FROM customers WHERE id=?").bind(customer[1]).first();
    if (!row) return problem(404, "not_found", "Not found.");
    const shops = await env.DB.prepare("SELECT * FROM tenants WHERE customer_id=?").bind(row.id).all();
    return json({ ...row, tenants: shops.results });
  }
  if (path === "/tenants" && read) {
    return items(env.DB.prepare("SELECT * FROM tenants WHERE customer_id=? LIMIT 200").bind(url.searchParams.get("customer_id")));
  }
  if (path === "/tenants" && request.method === "POST") {
    if (typeof body?.name !== "string" || !body.name.trim() || body.name.length > 200) return problem(422, "invalid_request", "Enter a shop name.");
    const customer = await env.DB.prepare("SELECT id FROM customers WHERE id=?").bind(body.customer_id ?? "").first();
    if (!customer) return problem(404, "not_found", "Customer not found.");
    const id = crypto.randomUUID();
    const storeId = "CL-" + crypto.randomUUID().replaceAll("-", "").slice(0, 8).toUpperCase();
    await env.DB.batch([
      env.DB.prepare("INSERT INTO tenants (id,customer_id,store_id,name,created_at) VALUES (?,?,?,?,?)")
        .bind(id, customer.id, storeId, body.name.trim(), at),
      env.DB.prepare("INSERT INTO admin_audit (user_id,action,entity_id,occurred_at) VALUES (?,'tenant.created',?,?)").bind(principal.id, id, at),
    ]);
    return json({ id, store_id: storeId });
  }
  if (path === "/licences" && read) {
    const store = url.searchParams.get("store_id") ?? "";
    const state = url.searchParams.get("state") ?? "";
    return items(env.DB.prepare(
      "SELECT * FROM (SELECT l.id,l.tenant_id AS store_id,l.key_hint,l.plan,l.term,l.device_limit,l.starts_at,l.expires_at,l.offline_grace_days,l.revoked_at,l.revoked_reason,CASE WHEN l.revoked_at IS NOT NULL THEN 'revoked' ELSE 'active' END AS status,CASE WHEN l.revoked_at IS NOT NULL THEN 'revoked' WHEN l.expires_at <= ? THEN 'expired' WHEN l.starts_at > ? THEN 'not_started' ELSE 'active' END AS state,(SELECT count(*) FROM devices d WHERE d.license_id=l.id AND d.deactivated_at IS NULL) AS active_devices FROM licenses l) WHERE (?='' OR store_id=?) AND (?='' OR state=?) LIMIT 100",
    ).bind(at, at, store, store, state, state));
  }
  if (path === "/licences" && request.method === "POST") {
    if (principal.role !== "owner") return problem(403, "forbidden", "Owner access required.");
    const plans = {
      starter: { device_limit: 1, max_users: 3, max_branches: 1 },
      standard: { device_limit: 2, max_users: 10, max_branches: 2 },
      pro: { device_limit: 5, max_users: 50, max_branches: 5 },
    };
    const plan = plans[body?.plan];
    if (!plan || !["monthly", "annual"].includes(body?.term)) return problem(422, "invalid_request", "Select a plan and term.");
    const tenant = await env.DB.prepare("SELECT * FROM tenants WHERE id=?").bind(body.tenant_id ?? "").first();
    if (!tenant) return problem(404, "not_found", "Shop not found.");
    const alphabet = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";
    const random = crypto.getRandomValues(new Uint8Array(20));
    const raw = Array.from(random, (byte) => alphabet[byte & 31]).join("");
    const licenceKey = "MVLK-" + raw.match(/.{5}/g).join("-");
    const id = crypto.randomUUID();
    const expires = addLicenceTerm(new Date(at), body.term);
    await env.DB.batch([
      env.DB.prepare("INSERT INTO licenses (id,device_limit,key_hash,tenant_id,plan,term,starts_at,expires_at,offline_grace_days,limits_json,tenant_record_id,key_hint) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)")
        .bind(id, plan.device_limit, await sha256("MVLK" + raw), tenant.store_id, body.plan, body.term,
          at.replace(/\.\d{3}Z$/, "Z"), expires.toISOString().replace(/\.\d{3}Z$/, "Z"),
          10, JSON.stringify({ max_users: plan.max_users, max_branches: plan.max_branches }), tenant.id, raw.slice(-4)),
      env.DB.prepare("INSERT INTO admin_audit (user_id,action,entity_id,occurred_at) VALUES (?,'licence.create',?,?)").bind(principal.id, id, at),
    ]);
    return json({ id, license_key: licenceKey });
  }
  return problem(404, "not_found", "Not found.");
}
