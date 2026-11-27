import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: { '/api': 'http://127.0.0.1:8000' },
    // set by start.* --listen-all so Tailscale/LAN hostnames are accepted
    allowedHosts: process.env.IMAGINE_LISTEN_ALL ? true : undefined,
  },
})
