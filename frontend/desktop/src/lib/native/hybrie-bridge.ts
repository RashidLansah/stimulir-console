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

export interface DesktopCapacityGpuDevice {
  index: number
  name: string
  vendor: string | null
  coreCount: number | null
  totalVramBytes: number
  availableVramBytes: number
  reservedVramBytes: number | null
  unifiedMemory: boolean
}

export interface DesktopCapacityProfile {
  collectedAt: string
  host: {
    hostname: string
    platform: string
    arch: string
  }
  cpu: {
    model: string | null
    logicalCores: number
    loadAvg1m: number
    loadAvg5m: number
    loadAvg15m: number
  }
  memory: {
    totalBytes: number
    freeBytes: number
    usedBytes: number
    reserveBytes: number | null
  }
  gpu: {
    count: number
    totalVramBytes: number
    availableVramBytes: number
    reservedVramBytes: number | null
    unifiedMemory: boolean
    devices: DesktopCapacityGpuDevice[]
  }
}

export interface HybrieRuntimeReadiness {
  mountRoot: string | null
  mountReady: boolean
  mountScriptAvailable: boolean
  nativeCheckpointDir: string | null
  nativeCheckpointReady: boolean
  d2lReady: boolean
}

export interface HybrieRuntimeStatus {
  supported: boolean
  approved: boolean
  installed: boolean
  running: boolean
  desiredEnabled: boolean
  installerAvailable: boolean
  installState: HybrieInstallState
  installPath: string | null
  runtimePath: string
  irohConnected: boolean
  endpointId: string | null
  hostname: string | null
  version: string | null
  requiredVersion: string | null
  needsUpdate: boolean
  businessProfileId: string | null
  readiness: HybrieRuntimeReadiness
  approvedAt: string | null
  installedAt: string | null
  lastError: string | null
  error: string | null
  capacityProfile: DesktopCapacityProfile | null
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

function defaultReadiness(): HybrieRuntimeReadiness {
  return {
    mountRoot: null,
    mountReady: false,
    mountScriptAvailable: false,
    nativeCheckpointDir: null,
    nativeCheckpointReady: false,
    d2lReady: false,
  }
}

function unsupportedStatus(): HybrieRuntimeStatus {
  return {
    supported: false,
    approved: false,
    installed: false,
    running: false,
    desiredEnabled: false,
    installerAvailable: false,
    installState: 'unsupported',
    installPath: null,
    runtimePath: '',
    irohConnected: false,
    endpointId: null,
    hostname: null,
    version: null,
    requiredVersion: null,
    needsUpdate: false,
    businessProfileId: null,
    readiness: defaultReadiness(),
    approvedAt: null,
    installedAt: null,
    lastError: null,
    error: null,
    capacityProfile: null,
  }
}

function normalizeHybrieStatus(raw: unknown): HybrieRuntimeStatus {
  const base = unsupportedStatus()
  if (!raw || typeof raw !== 'object') {
    return base
  }

  const candidate = raw as Partial<HybrieRuntimeStatus> & {
    readiness?: Partial<HybrieRuntimeReadiness>
  }

  return {
    ...base,
    ...candidate,
    readiness: {
      ...defaultReadiness(),
      ...(candidate.readiness || {}),
    },
  }
}

export async function getHybrieStatus(): Promise<HybrieRuntimeStatus> {
  const getter = (window as any).electron?.getHybrieStatus
  if (!getter) return unsupportedStatus()
  return normalizeHybrieStatus(await getter())
}

export async function approveHybrieInstall(): Promise<HybrieRuntimeStatus> {
  const fn = (window as any).electron?.approveHybrieInstall
  if (!fn) return unsupportedStatus()
  return normalizeHybrieStatus(await fn())
}

export async function prepareHybrieDependencies(): Promise<HybrieRuntimeStatus> {
  const fn = (window as any).electron?.prepareHybrieDependencies
  if (!fn) return unsupportedStatus()
  return normalizeHybrieStatus(await fn())
}

export async function startHybrie(options?: { businessProfileId?: string | null }): Promise<HybrieRuntimeStatus> {
  const fn = (window as any).electron?.startHybrie
  if (!fn) return unsupportedStatus()
  return normalizeHybrieStatus(await fn(options ?? {}))
}

export async function stopHybrie(): Promise<HybrieRuntimeStatus> {
  const fn = (window as any).electron?.stopHybrie
  if (!fn) return unsupportedStatus()
  return normalizeHybrieStatus(await fn())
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
