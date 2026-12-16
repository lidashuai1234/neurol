import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

const backend = new URL(process.env.VITE_PYTHON_API_URL || 'http://127.0.0.1:8088/api/python')
const backendPath = backend.pathname.replace(/\/$/, '')

export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: {
      '/api/python': {
        target: backend.origin,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api\/python/, backendPath),
      },
      '/api/java': {
        target: process.env.VITE_JAVA_API_URL || 'http://localhost:8080',
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api\/java/, '')
      }
    }
  }
})
