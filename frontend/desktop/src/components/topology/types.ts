export type PeerRole = 'cloud' | 'desktop' | 'mobile'
export type ConnectionStatus = 'online' | 'connecting' | 'offline'

export interface PeerCapabilities {
  hasGpu: boolean
  hasAdapterRuntime: boolean
  hasD2lBridge?: boolean
  hasEmbeddedLlm: boolean
  hasConditioning: boolean
  totalMemoryGb: number
  availableMemoryGb: number
  gpuCount?: number
  gpuTotalVramGb?: number
  gpuAvailableVramGb?: number
  gpuReservedVramGb?: number | null
  unifiedMemory?: boolean
  cpuLogicalCores?: number
  accessChannel?: 'web' | 'mobile' | null
}

export interface HybriePeer {
  peerId: string
  hostname: string
  role: PeerRole
  status: ConnectionStatus
  capabilities: PeerCapabilities
  adapterCount: number
  latencyMs: number | null
  lastSeen: string
}

export interface HybriePeerNode {
  id: string
  type: 'peerNode'
  position: { x: number; y: number }
  data: HybriePeer
}
