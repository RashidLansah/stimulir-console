import { useMemo } from 'react'
import { Maximize2, Minus, Plus } from 'lucide-react'
import { ReactFlow, Background, ControlButton, Controls, type Edge, type Node, useReactFlow } from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { PeerNode } from './PeerNode'
import type { HybriePeer, ConnectionStatus } from './types'

const nodeTypes = { peerNode: PeerNode }

const CLOUD_NODE: HybriePeer = {
  peerId: 'cloud',
  hostname: 'Cloud',
  role: 'cloud',
  status: 'online',
  capabilities: {
    hasGpu: false,
    hasAdapterRuntime: false,
    hasEmbeddedLlm: false,
    hasConditioning: false,
    totalMemoryGb: 0,
    availableMemoryGb: 0,
  },
  adapterCount: 0,
  latencyMs: null,
  lastSeen: new Date().toISOString(),
}

function edgeStyle(status: ConnectionStatus) {
  switch (status) {
    case 'online':
      return { stroke: 'hsl(var(--primary))', strokeWidth: 2 }
    case 'connecting':
      return { stroke: 'hsl(var(--primary))', strokeWidth: 2, strokeDasharray: '6 3' }
    case 'offline':
      return { stroke: 'hsl(var(--muted-foreground))', strokeWidth: 1, strokeDasharray: '4 4', opacity: 0.4 }
  }
}

function layoutPeers(peers: HybriePeer[], cloudNode: HybriePeer): { nodes: Node[]; edges: Edge[] } {
  const nodes: Node[] = []
  const edges: Edge[] = []

  nodes.push({
    id: 'cloud',
    type: 'peerNode',
    position: { x: 200, y: 0 },
    data: cloudNode as unknown as Record<string, unknown>,
    draggable: false,
  })

  const desktops = peers.filter((p) => p.role === 'desktop')
  const mobiles = peers.filter((p) => p.role === 'mobile')
  const others = peers.filter((p) => p.role !== 'desktop' && p.role !== 'mobile')

  const allPeers = [...desktops, ...others, ...mobiles]
  const spacing = 240
  const startX = 200 - ((allPeers.length - 1) * spacing) / 2

  allPeers.forEach((peer, i) => {
    nodes.push({
      id: peer.peerId,
      type: 'peerNode',
      position: { x: startX + i * spacing, y: 160 },
      data: peer as unknown as Record<string, unknown>,
      draggable: true,
    })
    edges.push({
      id: `cloud-${peer.peerId}`,
      source: 'cloud',
      target: peer.peerId,
      animated: peer.status === 'connecting',
      style: edgeStyle(peer.status),
    })
  })

  return { nodes, edges }
}

function PeerTopologyControls() {
  const reactFlow = useReactFlow()

  return (
    <Controls
      showZoom={false}
      showFitView={false}
      showInteractive={false}
      className="!rounded-lg !border-border !bg-card !shadow-sm"
    >
      <ControlButton
        onClick={() => reactFlow.zoomIn({ duration: 150 })}
        title="Zoom in"
        aria-label="Zoom in"
      >
        <Plus className="h-4 w-4" />
      </ControlButton>
      <ControlButton
        onClick={() => reactFlow.zoomOut({ duration: 150 })}
        title="Zoom out"
        aria-label="Zoom out"
      >
        <Minus className="h-4 w-4" />
      </ControlButton>
      <ControlButton
        onClick={() => reactFlow.fitView({ duration: 150, padding: 0.3 })}
        title="Fit view"
        aria-label="Fit view"
      >
        <Maximize2 className="h-4 w-4" />
      </ControlButton>
    </Controls>
  )
}

interface PeerTopologyProps {
  peers: HybriePeer[]
  className?: string
}

export function PeerTopology({ peers, className }: PeerTopologyProps) {
  const isMobile = typeof window !== 'undefined' && /mobile|android|iphone/i.test(navigator.userAgent)

  const { nodes, edges } = useMemo(() => {
    const cloudNode: HybriePeer = {
      ...CLOUD_NODE,
      capabilities: { ...CLOUD_NODE.capabilities, accessChannel: isMobile ? 'mobile' : 'web' },
    }
    return layoutPeers(peers, cloudNode)
  }, [peers, isMobile])

  return (
    <div className={className ?? 'h-[300px] w-full rounded-xl border border-border bg-background'}>
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.3 }}
        proOptions={{ hideAttribution: true }}
        nodesDraggable
        nodesConnectable={false}
        elementsSelectable={false}
        panOnDrag
        zoomOnScroll={false}
      >
        <Background gap={20} size={1} className="opacity-30" />
        <PeerTopologyControls />
      </ReactFlow>
    </div>
  )
}
