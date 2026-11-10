import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The landing site is served by the billing backend for its own host (see ../MARKETING_SITE.md).
// Its bundles go to /site-assets so they never collide with the billing app's /assets.
export default defineConfig({
  plugins: [react()],
  build: { assetsDir: 'site-assets' },
  server: { port: 5174 },
  preview: { port: 5174 },
})
