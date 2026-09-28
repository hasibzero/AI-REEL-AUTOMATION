import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 3000,
    host: true,
    proxy: {
      '/api': {
        target: 'http://web-api:8000',
        changeOrigin: true,
      },
      '/ws': {
        target: 'ws://web-api:8000',
        ws: true,
      },
    },
  },
})