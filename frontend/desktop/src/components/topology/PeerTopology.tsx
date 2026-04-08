import { useMemo } from 'react'
import { ReactFlow, Background, Controls, type Edge, type Node } from '@xyflow/react'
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
    hasD2lBridge: false,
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

function layoutPeers(peers: HybriePeer[]): { nodes: Node[]; edges: Edge[] } {
  const nodes: Node[] = []
  const edges: Edge[] = []

  nodes.push({
    id: 'cloud',
    type: 'peerNode',
    position: { x: 200, y: 0 },
    data: CLOUD_NODE as unknown as Record<string, unknown>,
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

interface PeerTopologyProps {
  peers: HybriePeer[]
  className?: string
}

export function PeerTopology({ peers, className }: PeerTopologyProps) {
  const { nodes, edges } = useMemo(() => layoutPeers(peers), [peers])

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
        <Controls showInteractive={false} className="!rounded-lg !border-border !bg-card !shadow-sm" />
      </ReactFlow>
    </div>
  )
}
