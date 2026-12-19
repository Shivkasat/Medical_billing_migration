import { activate, problem } from "./activate.mjs";
import { handleDevice } from "./devices.mjs";
import { publicKeySet } from "./signing.mjs";
import { adminLogin, adminPrincipal } from "./admin-auth.mjs";
import { adminData } from "./admin-data.mjs";
import { adminMfa } from "./admin-mfa.mjs";
import { adminReleases } from "./admin-releases.mjs";

const headers = { "Cache-Control": "no-store" };
async function adminAsset(request, env) {
  const asset = await env.ASSETS.fetch(request);
  const response = new Response(asset.body, asset);
  response.headers.set("X-Frame-Options", "DENY");
  response.headers.set("X-Content-Type-Options", "nosniff");
  response.headers.set("Referrer-Policy", "no-referrer");
  response.headers.set("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'");
  return response;
}


async function recordDenial(response, env, action, ctx) {
  if (response.status >= 400 && response.status < 500 && response.status !== 429) {
    const body = await response.clone().json().catch(() => null);
    const write = env.DB.prepare("INSERT INTO request_denials (occurred_at,action,error_code) VALUES (?,?,?)")
      .bind(new Date().toISOString(), action, body?.error?.code ?? "invalid_request").run().catch(() => {});
    if (ctx) ctx.waitUntil(write);
    else await write;
  }
  return response;
}

export default {
  async scheduled(event, env) {
    const now = Date.now();
    await env.DB.batch([
      env.DB.prepare("DELETE FROM request_nonces WHERE hash IN (SELECT hash FROM request_nonces WHERE created_at < ? LIMIT 5000)").bind(new Date(now - 3 * 86400000).toISOString()),
      env.DB.prepare("DELETE FROM admin_sessions WHERE expires_at < ?").bind(new Date(now).toISOString()),
      env.DB.prepare("DELETE FROM request_denials WHERE id IN (SELECT id FROM request_denials WHERE occurred_at < ? LIMIT 5000)").bind(new Date(now - 30 * 86400000).toISOString()),
    ]);
  },
  async fetch(request, env, ctx) {
    const { pathname } = new URL(request.url);
    if (pathname.startsWith("/admin/v1/")) {
      try {
        const limiter = pathname === "/admin/v1/auth/login" ? env.LOGIN_RATE_LIMIT : env.ADMIN_RATE_LIMIT;
        const { success } = await limiter.limit({
          key: request.headers.get("CF-Connecting-IP") ?? "local",
        });
        if (!success) return problem(429, "rate_limited", "Too many requests. Try again later.");
        if (pathname === "/admin/v1/auth/login" && request.method === "POST") {
          return await recordDenial(await adminLogin(request, env), env, "admin_login", ctx);
        }
        const setupRoute = ["/admin/v1/auth/me", "/admin/v1/auth/mfa/setup", "/admin/v1/auth/mfa/enable"].includes(pathname);
        const principal = await adminPrincipal(request, env, setupRoute);
        if (!principal) return problem(401, "auth_required", "Sign in first.");
        if (setupRoute) return await adminMfa(request, env, principal);
        if (pathname === "/admin/v1/releases") return await adminReleases(request, env, principal);
        return await adminData(request, env, principal);
      } catch {
        return problem(503, "service_unavailable", "Administrator service temporarily unavailable.");
      }
    }
    if (pathname.startsWith("/v1/")) {
      try {
        const address = request.headers.get("CF-Connecting-IP") ?? "local";
        const { success } = await env.PUBLIC_RATE_LIMIT.limit({ key: address });
        if (!success) return problem(429, "rate_limited", "Too many requests. Try again later.");
      } catch {
        return problem(503, "service_unavailable", "Licence service temporarily unavailable.");
      }
    }
    if (request.method === "GET" && pathname === "/v1/keys") {
      try {
        return Response.json(await publicKeySet(env), { headers });
      } catch {
        return problem(503, "service_unavailable", "Licence keys temporarily unavailable.");
      }
    }
    if (request.method === "POST" && pathname === "/v1/licences/activate") {
      try {
        return await recordDenial(await activate(request, env), env, "activate", ctx);
      } catch {
        return problem(503, "service_unavailable", "Activation temporarily unavailable. Try again later.");
      }
    }
    if (request.method === "POST" && ["/v1/licences/refresh", "/v1/devices/deactivate"].includes(pathname)) {
      try {
        return await recordDenial(await handleDevice(request, env, pathname === "/v1/devices/deactivate"), env, pathname.endsWith("refresh") ? "refresh" : "deactivate", ctx);
      } catch {
        return problem(503, "service_unavailable", "Licence service temporarily unavailable. Try again later.");
      }
    }
    if (request.method === "GET" && pathname === "/healthz") {
      try {
        await env.DB.prepare("SELECT id FROM licenses LIMIT 1").first();
        return Response.json({ status: "ok" }, { headers });
      } catch {
        return Response.json({ status: "unavailable" }, { status: 503, headers });
      }
    }
    if (pathname === "/" || pathname === "/admin-ui" || pathname === "/admin-ui/") {
      const assetUrl = new URL("/", request.url);
      return adminAsset(new Request(assetUrl, request), env);
    }
    if (pathname.startsWith("/admin-ui/assets/")) {
      const assetUrl = new URL(request.url);
      assetUrl.pathname = pathname.slice("/admin-ui".length);
      return adminAsset(new Request(assetUrl, request), env);
    }
    return Response.json({ detail: "Not found" }, { status: 404, headers });
  },
};
