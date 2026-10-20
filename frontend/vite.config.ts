import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development the browser talks ONLY to this dev server (http://localhost:5173).
// /api and /healthz are proxied to FastAPI, so it is same-origin: cookies just work
// and no CORS setup is needed. In production FastAPI serves the built frontend itself.
const BACKEND = process.env.VITE_BACKEND_URL ?? "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    // Website builder (local testing): shop1.lvh.me / shop2.lvh.me / shop3.lvh.me all resolve to 127.0.0.1 (public wildcard DNS),
    // so Vite must listen on IPv4 loopback and accept those Host headers (Vite blocks unknown hosts by default).
    host: "127.0.0.1",
    allowedHosts: [".lvh.me", "localhost", "127.0.0.1"],
    // changeOrigin MUST stay false: the backend picks the shop from the original Host header (shop1.lvh.me:5173),
    // which `changeOrigin: true` would overwrite with localhost:8000.
    proxy: {
      "/api": { target: BACKEND, changeOrigin: false },
      "/healthz": { target: BACKEND, changeOrigin: false },
    },
  },
});
