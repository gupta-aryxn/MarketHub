import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

const backendProxyTarget = process.env.VITE_BACKEND_PROXY_URL || 'http://127.0.0.1:8000'
const isHttpsProxy = backendProxyTarget.startsWith('https://')

export default defineConfig({
  // Root .env provides VITE_GOOGLE_CLIENT_ID and VITE_API_* shared with Docker Compose
  envDir: '..',
  plugins: [react()],
  server: {
    host: '0.0.0.0',
    port: 5173,
    proxy: {
      '/api': {
        target: backendProxyTarget,
        changeOrigin: true,
        secure: isHttpsProxy,
      },
      '/uploads': {
        target: backendProxyTarget,
        changeOrigin: true,
        secure: isHttpsProxy,
      },
    },
  },
  preview: {
    host: '0.0.0.0',
    port: 5173,
    proxy: {
      '/api': {
        target: backendProxyTarget,
        changeOrigin: true,
        secure: isHttpsProxy,
      },
      '/uploads': {
        target: backendProxyTarget,
        changeOrigin: true,
        secure: isHttpsProxy,
      },
    },
  },
})