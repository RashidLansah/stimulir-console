import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import path from 'path'

// https://vitejs.dev/config/
export default defineConfig(({ mode }) => {
  // NOTE: Vite does not automatically populate `process.env` from `.env.*` files
  // at config-evaluation time. Use `loadEnv` so `.env.local` can drive dev server
  // settings like `server.allowedHosts`.
  const env = loadEnv(mode, process.cwd(), '')
  const allowTunnel = env.VITE_ALLOW_TUNNEL === 'true'
  const hmrHost = env.VITE_HMR_HOST

  return {
  // When the app is packaged, Electron loads the UI via file://...
  // Vite's default base ('/') produces absolute asset URLs ("/assets/..."),
  // which break under file://. Set `VITE_ASSET_BASE=./` for Electron builds.
  base: env.VITE_ASSET_BASE || '/',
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
    // Vite blocks unknown Host headers by default. When using a tunnel (ngrok),
    // allow the dynamic domain + listen on all interfaces.
    host: allowTunnel ? true : '127.0.0.1',
    // Vite supports host patterns; keep this scoped to ngrok domains by default.
    allowedHosts: allowTunnel ? ['.ngrok-free.app', '.ngrok.app'] : undefined,
    // HMR configuration - explicitly set port to match dev server
    hmr: {
      overlay: true,
      host: allowTunnel ? (hmrHost || undefined) : '127.0.0.1',
      protocol: allowTunnel ? 'wss' : 'ws',
      // When going through https tunnels, the browser typically connects over 443.
      port: allowTunnel ? 443 : 5174,
      clientPort: allowTunnel ? 443 : 5174,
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
  }
})
