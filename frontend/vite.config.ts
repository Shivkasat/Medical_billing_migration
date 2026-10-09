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
    proxy: {
      "/api": { target: BACKEND, changeOrigin: true },
      "/healthz": { target: BACKEND, changeOrigin: true },
    },
  },
});
