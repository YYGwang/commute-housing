import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 3000,
    allowedHosts: true, // ngrok 등 외부 도메인으로 접속할 때 Vite의 Host 헤더 차단 방지 (임시 데모 공유용)
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ''), // /api/search → /search
      },
    },
  },
})
