import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import path from 'path'

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
  server: {
    // Prefer 5174 to avoid conflicts with other local Vite apps using the default 5173.
    port: 5174,
    strictPort: true,
    host: '127.0.0.1',
    // HMR configuration - explicitly set port to match dev server
    hmr: {
      overlay: true,
      host: '127.0.0.1',
      port: 5174,
      clientPort: 5174,
    },
    // Only watch frontend files, ignore backend changes
    watch: {
      ignored: [
        '**/backend/**',
        '**/node_modules/**',
        '**/.git/**',
        '**/venv/**',
        '**/__pycache__/**',
        '**/dist/**',
      ],
    },
  },
  optimizeDeps: {
    include: ['react', 'react-dom', 'react/jsx-runtime', 'react/jsx-dev-runtime', 'framer-motion'],
  },
})
