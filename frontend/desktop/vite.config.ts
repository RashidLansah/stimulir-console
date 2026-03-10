import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import path from 'path'

// https://vitejs.dev/config/
export default defineConfig({
  // When the app is packaged, Electron loads the UI via file://...
  // Vite's default base ('/') produces absolute asset URLs ("/assets/..."),
  // which break under file://. Set `VITE_ASSET_BASE=./` for Electron builds.
  base: process.env.VITE_ASSET_BASE || '/',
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
  build: {
    rollupOptions: {
      output: {
        // Keep vendor chunking explicit and let Rollup split app routes naturally.
        // Manual route chunks were causing shared helpers to leak into route bundles,
        // which then made vendor-react depend on a route chunk in production.
        onlyExplicitManualChunks: true,
        manualChunks(id) {
          if (!id.includes('node_modules')) {
            return undefined;
          }
          if (id.includes('html2pdf.js') || id.includes('html-docx-js-typescript')) {
            return 'vendor-export';
          }
          if (id.includes('mermaid')) {
            return 'vendor-mermaid';
          }
          if (id.includes('react-syntax-highlighter')) {
            return 'vendor-syntax';
          }
          if (id.includes('react-markdown') || id.includes('remark-gfm') || id.includes('dompurify') || id.includes('katex')) {
            return 'vendor-markdown';
          }
          return undefined;
        },
      },
    },
  },
})
