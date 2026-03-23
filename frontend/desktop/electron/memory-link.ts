/**
 * Stimulir Link — manages local hybrie-memory subprocess and WS tunnel to cloud.
 *
 * Architecture:
 *   1. On app ready, spawn hybrie-memory binary at ~/.stimulir/memory/
 *   2. Open a WebSocket tunnel to the backend /api/v1/link/memory
 *   3. Backend proxies memory queries through the tunnel
 *   4. Desktop renders link status in the UI
 *
 * Future: same pattern for local hybrie inference via /api/v1/link/inference
 */

import { spawn, ChildProcess } from 'child_process'
import path from 'path'
import os from 'os'
import fs from 'fs'

// Use Node 20+ native WebSocket (available in Electron main process)

const STIMULIR_HOME = path.join(os.homedir(), '.stimulir')
const MEMORY_DATA_DIR = path.join(STIMULIR_HOME, 'memory')
const MEMORY_PORT = 3100
const MEMORY_HEALTH_URL = `http://127.0.0.1:${MEMORY_PORT}/health`
const WS_HEARTBEAT_INTERVAL_MS = 30_000
const WS_RECONNECT_DELAY_MS = 5_000

export interface MemoryLinkState {
  processRunning: boolean
  tunnelConnected: boolean
  businessProfileId: string | null
  port: number
}

let memoryProcess: ChildProcess | null = null
let tunnelWs: WebSocket | null = null
let heartbeatTimer: ReturnType<typeof setInterval> | null = null
let reconnectTimer: ReturnType<typeof setTimeout> | null = null
const currentState: MemoryLinkState = {
  processRunning: false,
  tunnelConnected: false,
  businessProfileId: null,
  port: MEMORY_PORT,
}

/**
 * Resolve the hybrie-memory binary path.
 * Checks: bundled in app resources, then ~/.stimulir/bin/, then PATH.
 */
function resolveMemoryBinary(): string | null {
  const candidates = [
    // Bundled with Electron app (via extraResources)
    path.join(process.resourcesPath || '', 'memory-runtime', 'hybrie-memory'),
    // Auto-updated / user-installed
    path.join(STIMULIR_HOME, 'bin', 'hybrie-memory'),
    // Dev mode: cargo-built binary in the hybrie-memory workspace
    path.join(os.homedir(), 'Documents', 'Dev', 'ai-engineer', 'workspace', 'hybrie-memory', 'target', 'release', 'hybrie-memory'),
    path.join(os.homedir(), 'Documents', 'Dev', 'ai-engineer', 'workspace', 'hybrie-memory', 'target', 'debug', 'hybrie-memory'),
  ]
  for (const p of candidates) {
    if (fs.existsSync(p)) return p
  }
  return null
}

/**
 * Start the local hybrie-memory subprocess.
 */
export async function startMemoryProcess(): Promise<boolean> {
  if (memoryProcess) return true

  // Ensure data directory exists
  fs.mkdirSync(MEMORY_DATA_DIR, { recursive: true })

  const binary = resolveMemoryBinary()
  if (!binary) {
    console.warn('[memory-link] hybrie-memory binary not found')
    return false
  }

  try {
    memoryProcess = spawn(binary, ['serve', '--port', String(MEMORY_PORT)], {
      env: {
        ...process.env,
        HYBRIE_MEMORY_DATA_DIR: MEMORY_DATA_DIR,
        RUST_LOG: 'info',
      },
      stdio: ['ignore', 'pipe', 'pipe'],
    })

    memoryProcess.stdout?.on('data', (data: Buffer) => {
      console.log(`[hybrie-memory] ${data.toString().trim()}`)
    })
    memoryProcess.stderr?.on('data', (data: Buffer) => {
      console.error(`[hybrie-memory] ${data.toString().trim()}`)
    })

    memoryProcess.on('exit', (code) => {
      console.log(`[memory-link] hybrie-memory exited with code ${code}`)
      memoryProcess = null
      currentState.processRunning = false
    })

    // Wait for health check
    const healthy = await waitForHealth(10_000)
    currentState.processRunning = healthy
    return healthy
  } catch (err) {
    console.error('[memory-link] Failed to start hybrie-memory:', err)
    return false
  }
}

async function waitForHealth(timeoutMs: number): Promise<boolean> {
  const start = Date.now()
  while (Date.now() - start < timeoutMs) {
    try {
      const res = await fetch(MEMORY_HEALTH_URL)
      if (res.ok) return true
    } catch {
      // not ready yet
    }
    await new Promise((r) => setTimeout(r, 500))
  }
  return false
}

/**
 * Open WS tunnel to the backend for this business profile.
 */
export function openTunnel(opts: {
  apiBaseUrl: string
  token: string
  businessProfileId: string
}): void {
  closeTunnel()

  const wsUrl = opts.apiBaseUrl
    .replace(/^http/, 'ws')
    .replace(/\/$/, '')
  const url = `${wsUrl}/api/v1/link/memory?token=${encodeURIComponent(opts.token)}`

  tunnelWs = new WebSocket(url)
  currentState.businessProfileId = opts.businessProfileId

  tunnelWs.onopen = () => {
    console.log('[memory-link] Tunnel connected')
    tunnelWs?.send(JSON.stringify({
      type: 'init',
      business_profile_id: opts.businessProfileId,
    }))

    heartbeatTimer = setInterval(() => {
      if (tunnelWs?.readyState === WebSocket.OPEN) {
        tunnelWs.send(JSON.stringify({ type: 'heartbeat' }))
      }
    }, WS_HEARTBEAT_INTERVAL_MS)
  }

  tunnelWs.onmessage = async (event: MessageEvent) => {
    try {
      const msg = JSON.parse(String(event.data))

      if (msg.type === 'linked') {
        currentState.tunnelConnected = true
        console.log('[memory-link] Tunnel linked for profile:', opts.businessProfileId)
        return
      }

      if (msg.type === 'proxy_request') {
        const { request_id, method, path: reqPath, body } = msg
        try {
          const localUrl = `http://127.0.0.1:${MEMORY_PORT}${reqPath}`
          const fetchOpts: RequestInit = {
            method: method || 'POST',
            headers: { 'Content-Type': 'application/json' },
          }
          if (body && method !== 'GET') {
            fetchOpts.body = JSON.stringify(body)
          }
          const res = await fetch(localUrl, fetchOpts)
          const responseBody = await res.json()
          tunnelWs?.send(JSON.stringify({
            type: 'proxy_response',
            request_id,
            response: responseBody,
          }))
        } catch (err) {
          tunnelWs?.send(JSON.stringify({
            type: 'proxy_response',
            request_id,
            response: { success: false, error: String(err) },
          }))
        }
        return
      }
    } catch {
      // ignore parse errors
    }
  }

  tunnelWs.onclose = () => {
    console.log('[memory-link] Tunnel disconnected')
    currentState.tunnelConnected = false
    clearHeartbeat()
    scheduleReconnect(opts)
  }

  tunnelWs.onerror = (event) => {
    console.error('[memory-link] Tunnel error:', event)
  }
}

function scheduleReconnect(opts: Parameters<typeof openTunnel>[0]): void {
  if (reconnectTimer) clearTimeout(reconnectTimer)
  reconnectTimer = setTimeout(() => {
    if (!tunnelWs || tunnelWs.readyState !== WebSocket.OPEN) {
      console.log('[memory-link] Reconnecting tunnel...')
      openTunnel(opts)
    }
  }, WS_RECONNECT_DELAY_MS)
}

export function closeTunnel(): void {
  clearHeartbeat()
  if (reconnectTimer) {
    clearTimeout(reconnectTimer)
    reconnectTimer = null
  }
  if (tunnelWs) {
    tunnelWs.onopen = null
    tunnelWs.onmessage = null
    tunnelWs.onclose = null
    tunnelWs.onerror = null
    if (tunnelWs.readyState === WebSocket.OPEN) {
      tunnelWs.close()
    }
    tunnelWs = null
  }
  currentState.tunnelConnected = false
}

function clearHeartbeat(): void {
  if (heartbeatTimer) {
    clearInterval(heartbeatTimer)
    heartbeatTimer = null
  }
}

/**
 * Stop the local hybrie-memory subprocess.
 */
export function stopMemoryProcess(): void {
  closeTunnel()
  if (memoryProcess) {
    memoryProcess.kill('SIGTERM')
    memoryProcess = null
    currentState.processRunning = false
  }
}

export function getState(): MemoryLinkState {
  return { ...currentState }
}
