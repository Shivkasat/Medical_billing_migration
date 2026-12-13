import { signLicence } from "./signing.mjs";

export function normalizeLicenceKey(raw) {
  if (typeof raw !== "string" || raw.length > 64) return null;
  const compact = raw.replace(/[\s-]/g, "").toUpperCase();
  if (!compact.startsWith("MVLK")) return null;
  const body = compact.slice(4).replaceAll("O", "0").replace(/[IL]/g, "1");
  return /^[0-9A-HJKMNP-TV-Z]{20}$/.test(body) ? `MVLK${body}` : null;
}

export async function issueLicence(privateKey, keyId, licence, deviceId, nonce, now) {
  const payload = {
    schema: 1,
    licence_id: licence.id,
    tenant_id: licence.tenant_id,
    device_id: deviceId,
    plan: licence.plan,
    term: licence.term,
    limits: { ...JSON.parse(licence.limits_json), device_limit: licence.device_limit },
    starts_at: licence.starts_at,
    expires_at: licence.expires_at,
    issued_at: now.toISOString().replace(/\.\d{3}Z$/, "Z"),
    offline_grace_days: licence.offline_grace_days,
    nonce,
    response_id: crypto.randomUUID(),
  };
  return { token: await signLicence(privateKey, keyId, payload), kid: keyId };
}
