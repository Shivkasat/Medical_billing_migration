import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'

// The landing site is served by the billing backend for its own host (see ../MARKETING_SITE.md).
// Its bundles go to /site-assets so they never collide with the billing app's /assets.
export default defineConfig(({ mode }) => {
  const download = loadEnv(mode, process.cwd()).VITE_MEDVERSE_WINDOWS_DOWNLOAD_URL?.trim()
  if (download) {
    const url = new URL(download)
    if (url.protocol !== 'https:' || url.username || url.password ||
        !url.pathname.endsWith('/Medverse_Setup.exe') ||
        ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)) {
      throw new Error('VITE_MEDVERSE_WINDOWS_DOWNLOAD_URL must point to the HTTPS Windows installer')
    }
  }
  return {
    plugins: [react()],
    build: { assetsDir: 'site-assets' },
    server: { port: 5174 },
    preview: { port: 5174 },
  }
})
