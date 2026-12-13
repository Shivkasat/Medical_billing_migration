import registry from "../update-public.json";
import { problem } from "./activate.mjs";

function sorted(value) {
  if (Array.isArray(value)) return value.map(sorted);
  if (value && typeof value === "object") return Object.fromEntries(Object.keys(value).sort().map((key) => [key, sorted(value[key])]));
  return value;
}

function decode(value) {
  const base64 = value.replaceAll("-", "+").replaceAll("_", "/");
  return Uint8Array.from(atob(base64 + "=".repeat((4 - base64.length % 4) % 4)), (c) => c.charCodeAt(0));
}

export async function adminReleases(request, env, principal) {
  if (request.method === "GET") {
    const rows = await env.DB.prepare("SELECT * FROM releases ORDER BY rowid DESC LIMIT 100").all();
    return Response.json({ items: rows.results.map((row) => {
      const { payload, signature } = JSON.parse(row.manifest);
      return { id: row.id, ...payload, signed_by_kid: signature.kid, registered_by: row.registered_by, installer_sha256: payload.installer.sha256, installer_size: payload.installer.size };
    }), note: "Registered signed releases." }, { headers: { "Cache-Control": "no-store" } });
  }
  if (request.method !== "POST" || principal.role !== "owner") return problem(403, "forbidden", "Owner access required.");
  const body = await request.json().catch(() => null);
  if (typeof body?.manifest !== "string" || body.manifest.length > 65536) return problem(422, "invalid_request", "Paste a signed manifest.");
  try {
    const document = JSON.parse(body.manifest);
    const { payload, signature } = document;
    const entry = registry.keys.find((key) => key.kid === signature.kid && key.status !== "revoked");
    if (!entry || signature.alg !== "Ed25519" || payload.typ !== "medverse-update/1" || payload.fake
        || !["beta", "stable"].includes(payload.channel) || !/^\d+\.\d+(\.\d+)?$/.test(payload.version)
        || payload.authenticode !== "signed" || !/^[a-f0-9]{64}$/.test(payload.installer.sha256)
        || !Number.isSafeInteger(payload.installer.size) || payload.installer.size <= 0) throw new Error("Invalid manifest");
    const canonical = JSON.stringify(sorted(payload)).replace(/[\u007f-\uffff]/g, (c) => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0"));
    const key = await crypto.subtle.importKey("raw", decode(entry.public_key_b64), "Ed25519", false, ["verify"]);
    if (!await crypto.subtle.verify("Ed25519", key, decode(signature.sig), new TextEncoder().encode("medverse-update-v1\0" + canonical))) throw new Error("Invalid signature");
    const existing = await env.DB.prepare("SELECT id FROM releases WHERE version=? AND channel=?").bind(payload.version, payload.channel).first();
    if (existing) return problem(409, "conflict", "This version and channel are already registered.");
    const id = crypto.randomUUID();
    await env.DB.batch([
      env.DB.prepare("INSERT INTO releases (id,version,channel,manifest,registered_by) VALUES (?,?,?,?,?)").bind(id, payload.version, payload.channel, JSON.stringify(document), principal.id),
      env.DB.prepare("INSERT INTO admin_audit (user_id,action,entity_id,occurred_at) VALUES (?,'release.registered',?,?)").bind(principal.id, id, new Date().toISOString()),
    ]);
    return Response.json({ id, version: payload.version, channel: payload.channel }, { headers: { "Cache-Control": "no-store" } });
  } catch {
    return problem(422, "invalid_manifest", "The signed release manifest could not be verified.");
  }
}
