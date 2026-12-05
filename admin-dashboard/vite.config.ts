import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The dashboard is served by the licence server itself under /admin-ui/ (same origin: no CORS, no second host).
// In development: `LICENSE_ADMIN_URL=http://127.0.0.1:8480 npm run dev` proxies /admin/v1 to a locally running licence server.
const SERVER = process.env.LICENSE_ADMIN_URL ?? "http://127.0.0.1:8480";

export default defineConfig({
  base: "/admin-ui/",
  plugins: [react()],
  build: { sourcemap: false, outDir: "dist" },
  server: { proxy: { "/admin/v1": SERVER, "/healthz": SERVER } },
});
