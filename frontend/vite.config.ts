import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    // Allow access through Microsoft Dev Tunnels (https://*.devtunnels.ms).
    allowedHosts: ['.devtunnels.ms'],
    proxy: {
      '/api': 'http://127.0.0.1:8000',
    },
  },
})
