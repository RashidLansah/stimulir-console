// ---------------------------------------------------------------------------
// HybrIE Runtime IPC Bridge
// ---------------------------------------------------------------------------
// Renderer-side helpers for communicating with the HybrIE inference sidecar
// managed by the Electron main process.  Every function returns safe defaults
// when called outside Electron (web, mobile WebView) so consuming components
// never need to guard against `undefined`.
// ---------------------------------------------------------------------------

export type HybrieInstallState =
  | 'ready'
  | 'approval_required'
  | 'approval_declined'
  | 'not_installed'
  | 'installer_unavailable'
  | 'install_failed'
  | 'unsupported'

export interface HybrieRuntimeStatus {
  supported: boolean
  approved: boolean
  installed: boolean
  running: boolean
  installerAvailable: boolean
  installState: HybrieInstallState
  installPath: string | null
  runtimePath: string
  tailscaleConnected: boolean
  peerId: string | null
  version: string | null
  approvedAt: string | null
  installedAt: string | null
  lastError: string | null
  error: string | null
}

export interface HybrieRuntimeHealth {
  status: 'ok' | 'degraded' | 'unavailable'
  backends: Record<string, { status: string; healthy: boolean }>
}

export interface HybriePeerInfo {
  id: string
  hostname: string
  online: boolean
  addresses: string[]
}

export const HYBRIE_IPC = {
  GET_STATUS: 'desktop:hybrie-status',
  APPROVE_INSTALL: 'desktop:hybrie-approve-install',
  PREPARE: 'desktop:hybrie-prepare',
  START: 'desktop:hybrie-start',
  STOP: 'desktop:hybrie-stop',
  GET_HEALTH: 'desktop:hybrie-health',
  GET_PEERS: 'desktop:hybrie-peers',
} as const

function unsupportedStatus(): HybrieRuntimeStatus {
  return {
    supported: false,
    approved: false,
    installed: false,
    running: false,
    installerAvailable: false,
    installState: 'unsupported',
    installPath: null,
    runtimePath: '',
    tailscaleConnected: false,
    peerId: null,
    version: null,
    approvedAt: null,
    installedAt: null,
    lastError: null,
    error: null,
  }
}

export async function getHybrieStatus(): Promise<HybrieRuntimeStatus> {
  const getter = (window as any).electron?.getHybrieStatus
  if (!getter) return unsupportedStatus()
  return getter()
}

export async function approveHybrieInstall(): Promise<HybrieRuntimeStatus> {
  const fn = (window as any).electron?.approveHybrieInstall
  if (!fn) return unsupportedStatus()
  return fn()
}

export async function prepareHybrieDependencies(): Promise<HybrieRuntimeStatus> {
  const fn = (window as any).electron?.prepareHybrieDependencies
  if (!fn) return unsupportedStatus()
  return fn()
}

export async function startHybrie(): Promise<HybrieRuntimeStatus> {
  const fn = (window as any).electron?.startHybrie
  if (!fn) return unsupportedStatus()
  return fn()
}

export async function stopHybrie(): Promise<HybrieRuntimeStatus> {
  const fn = (window as any).electron?.stopHybrie
  if (!fn) return unsupportedStatus()
  return fn()
}

export async function getHybrieHealth(): Promise<HybrieRuntimeHealth> {
  const fn = (window as any).electron?.getHybrieHealth
  if (!fn) return { status: 'unavailable', backends: {} }
  return fn()
}

export async function getHybriePeers(): Promise<HybriePeerInfo[]> {
  const fn = (window as any).electron?.getHybriePeers
  if (!fn) return []
  return fn()
}

export function hybrieRuntimeSupported(): boolean {
  return typeof window !== 'undefined' && Boolean((window as any).electron?.getHybrieStatus)
}
