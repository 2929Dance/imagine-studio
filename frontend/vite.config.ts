import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: { '/api': 'http://127.0.0.1:8000' },
    // Set by the launcher when website access is enabled for a trusted network.
    allowedHosts: process.env.IMAGINE_LISTEN_ALL === '1' ? true : undefined,
  },
})
