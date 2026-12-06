import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

// In development the browser talks ONLY to this dev server (http://localhost:5173).
// /api and /healthz are proxied to FastAPI, so it is same-origin: cookies just work
// and no CORS setup is needed. In production FastAPI serves the built frontend itself.
const BACKEND = process.env.VITE_BACKEND_URL ?? "http://localhost:8000";

// Two bundles come out of this one source tree:
//   vite build                  -> dist/          the cloud (SaaS) bundle, exactly as before (all three portals, storefront)
//   vite build --mode desktop   -> dist-desktop/  the Windows desktop bundle (S2e, owner rule D6): no Super Admin, no Sales Executive,
//                                                 no storefront / website builder; sourcemaps off, minified, marked with a <meta>.
// The desktop bundle is checked by `python -m scripts.desktop_build check --frontend dist-desktop` (backend/), which build_desktop.ps1 runs.
const DESKTOP_MODE = "desktop";

// Source folders and files that must never be part of the desktop bundle. The `define` below already removes every reference to
// them; this guard is the second wall: if a new import sneaks one in, the BUILD fails (it does not just ship it).
const DESKTOP_FORBIDDEN_SOURCES = [
  /[\\/]src[\\/]superadmin[\\/]/,
  /[\\/]src[\\/]sales[\\/]/,
  /[\\/]src[\\/]storefront[\\/]/,
  /[\\/]src[\\/]pages[\\/]Website[A-Za-z]*\.tsx?$/,
];

function medverseDesktopGuard(): Plugin {
  return {
    name: "medverse-desktop-guard",
    apply: "build",
    // 1. mark the page, so the release check can tell a desktop bundle from a cloud bundle copied by mistake
    transformIndexHtml: () => [{ tag: "meta", attrs: { name: "medverse-edition", content: "desktop" }, injectTo: "head" }],
    // 2. refuse a bundle that contains a panel source file
    generateBundle(_options, bundle) {
      const bad: string[] = [];
      for (const item of Object.values(bundle)) {
        if (item.type !== "chunk") continue;
        for (const id of Object.keys(item.modules)) {
          if (DESKTOP_FORBIDDEN_SOURCES.some((rx) => rx.test(id))) bad.push(`${id}  (in ${item.fileName})`);
        }
      }
      if (bad.length > 0) {
        this.error(`Desktop bundle contains Super Admin / Sales Executive / storefront source files (owner rule D6):\n  ${bad.join("\n  ")}`);
      }
    },
  };
}

export default defineConfig(({ mode }) => {
  const desktop = mode === DESKTOP_MODE;
  return {
    plugins: [react(), ...(desktop ? [medverseDesktopGuard()] : [])],
    // true / false is substituted into the source text (see src/medverse-env.d.ts); `x ? null : lazy(() => import(...))` then loses the import.
    define: { __MEDVERSE_DESKTOP__: JSON.stringify(desktop) },
    build: {
      outDir: desktop ? "dist-desktop" : "dist",
      emptyOutDir: true,
      sourcemap: false,        // never ship source maps (X-8): they hold the full readable source
      minify: "esbuild",
      cssMinify: true,
    },
    server: {
      port: 5173,
      // Website builder (local testing): shop1.lvh.me / shop2.lvh.me / shop3.lvh.me all resolve to 127.0.0.1 (public wildcard DNS),
      // so Vite must listen on IPv4 loopback and accept those Host headers (Vite blocks unknown hosts by default).
      host: "127.0.0.1",
      allowedHosts: [".lvh.me", ".trycloudflare.com", "localhost", "127.0.0.1"],
      // changeOrigin MUST stay false: the backend picks the shop from the original Host header (shop1.lvh.me:5173),
      // which `changeOrigin: true` would overwrite with localhost:8000.
      proxy: {
        "/api": { target: BACKEND, changeOrigin: false },
        "/ws": { target: BACKEND, ws: true, changeOrigin: false },
        "/healthz": { target: BACKEND, changeOrigin: false },
      },
    },
  };
});
