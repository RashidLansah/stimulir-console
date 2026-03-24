import { useState, useEffect, useRef, useCallback, useMemo } from 'react';
import { cn } from '@/lib/utils';

interface GraphNode {
  id: string;
  label: string;
  x: number;
  y: number;
  vx: number;
  vy: number;
  count: number;
  pinned?: boolean;
}

interface GraphEdge {
  source: string;
  target: string;
  label: string;
  count: number;
}

interface MemoryGraphVisualizationProps {
  nodeTypes: Record<string, number>;
  edgeTypes: Record<string, number>;
  className?: string;
}

const NODE_COLORS: Record<string, string> = {
  LedgerAccount: '#c9a07a',
  TaxCode: '#f59e0b',
  SourceObject: '#3b82f6',
  JournalProposal: '#8b5cf6',
  JournalEntry: '#22c55e',
  JournalLine: '#10b981',
  EconomicEvent: '#06b6d4',
  MatchProposal: '#f97316',
  EvidenceDoc: '#6366f1',
  Pattern: '#ec4899',
  PatternObservation: '#f472b6',
  DailyNote: '#14b8a6',
  HeartbeatCheck: '#ef4444',
  AutonomyIntent: '#a855f7',
  BusinessProfile: '#78716c',
};

const KNOWN_EDGES: [string, string, string][] = [
  ['JournalProposal', 'SourceObject', 'DERIVED_FROM'],
  ['JournalEntry', 'JournalProposal', 'POSTED_AS'],
  ['JournalLine', 'JournalEntry', 'LINE_OF'],
  ['JournalLine', 'LedgerAccount', 'SUGGESTS_ACCOUNT'],
  ['JournalLine', 'TaxCode', 'SUGGESTS_TAX_CODE'],
  ['MatchProposal', 'SourceObject', 'MATCHED_WITH'],
  ['EconomicEvent', 'SourceObject', 'CONTAINS_MEMBER'],
  ['Pattern', 'BusinessProfile', 'COMMON_FOR_PROFILE'],
  ['EvidenceDoc', 'SourceObject', 'SUPPORTED_BY'],
];

function buildInitialLayout(
  nodeTypes: Record<string, number>,
  edgeTypes: Record<string, number>,
): { nodes: GraphNode[]; edges: GraphEdge[] } {
  const cx = 200, cy = 200;
  const nodes: GraphNode[] = [
    { id: 'BusinessProfile', label: 'BusinessProfile', x: cx, y: cy, vx: 0, vy: 0, count: 1, pinned: true },
  ];

  const types = Object.entries(nodeTypes).filter(([k]) => k !== 'BusinessProfile');
  types.forEach(([type, count], i) => {
    const angle = (i / Math.max(types.length, 1)) * Math.PI * 2 - Math.PI / 2;
    const radius = 100 + Math.random() * 40;
    nodes.push({
      id: type, label: type,
      x: cx + Math.cos(angle) * radius + (Math.random() - 0.5) * 20,
      y: cy + Math.sin(angle) * radius + (Math.random() - 0.5) * 20,
      vx: (Math.random() - 0.5) * 2, vy: (Math.random() - 0.5) * 2,
      count,
    });
  });

  const edges: GraphEdge[] = [];
  for (const [type] of types) {
    edges.push({ source: type, target: 'BusinessProfile', label: 'BELONGS_TO', count: nodeTypes[type] || 0 });
  }
  for (const [src, tgt, label] of KNOWN_EDGES) {
    if (nodeTypes[src] && nodeTypes[tgt] && edgeTypes[label]) {
      edges.push({ source: src, target: tgt, label, count: edgeTypes[label] || 0 });
    }
  }

  return { nodes, edges };
}

export function MemoryGraphVisualization({ nodeTypes, edgeTypes, className }: MemoryGraphVisualizationProps) {
  const [hoveredNode, setHoveredNode] = useState<string | null>(null);
  const [draggedNode, setDraggedNode] = useState<string | null>(null);
  const [viewBox, setViewBox] = useState({ x: 50, y: 50, w: 300, h: 300 });
  const [isPanning, setIsPanning] = useState(false);
  const panStart = useRef({ x: 0, y: 0 });
  const svgRef = useRef<SVGSVGElement | null>(null);
  const nodesRef = useRef<GraphNode[]>([]);
  const edgesRef = useRef<GraphEdge[]>([]);
  const animFrameRef = useRef<number>(0);
  const [tick, setTick] = useState(0);

  // Initialize layout
  useEffect(() => {
    const layout = buildInitialLayout(nodeTypes, edgeTypes);
    nodesRef.current = layout.nodes;
    edgesRef.current = layout.edges;
    setTick((t) => t + 1);
  }, [nodeTypes, edgeTypes]);

  // Animation loop
  useEffect(() => {
    let running = true;
    let frame = 0;

    const step = () => {
      if (!running) return;
      const nodes = nodesRef.current;
      const edges = edgesRef.current;
      if (nodes.length === 0) { animFrameRef.current = requestAnimationFrame(step); return; }

      // Repulsion
      for (let i = 0; i < nodes.length; i++) {
        for (let j = i + 1; j < nodes.length; j++) {
          const dx = nodes[j].x - nodes[i].x;
          const dy = nodes[j].y - nodes[i].y;
          const dist = Math.max(Math.sqrt(dx * dx + dy * dy), 5);
          const force = 600 / (dist * dist);
          const fx = (dx / dist) * force;
          const fy = (dy / dist) * force;
          if (!nodes[i].pinned) { nodes[i].vx -= fx; nodes[i].vy -= fy; }
          if (!nodes[j].pinned) { nodes[j].vx += fx; nodes[j].vy += fy; }
        }
      }

      // Attraction along edges
      for (const edge of edges) {
        const src = nodes.find((n) => n.id === edge.source);
        const tgt = nodes.find((n) => n.id === edge.target);
        if (!src || !tgt) continue;
        const dx = tgt.x - src.x;
        const dy = tgt.y - src.y;
        const dist = Math.max(Math.sqrt(dx * dx + dy * dy), 5);
        const idealDist = edge.label === 'BELONGS_TO' ? 110 : 80;
        const force = (dist - idealDist) * 0.005;
        const fx = (dx / dist) * force;
        const fy = (dy / dist) * force;
        if (!src.pinned) { src.vx += fx; src.vy += fy; }
        if (!tgt.pinned) { tgt.vx -= fx; tgt.vy -= fy; }
      }

      // Gentle center gravity
      const cx = 200, cy = 200;
      for (const node of nodes) {
        if (node.pinned) continue;
        node.vx += (cx - node.x) * 0.0005;
        node.vy += (cy - node.y) * 0.0005;
      }

      // Apply velocities with damping
      for (const node of nodes) {
        if (node.pinned) continue;
        node.x += node.vx;
        node.y += node.vy;
        node.vx *= 0.92;
        node.vy *= 0.92;
      }

      frame++;
      if (frame % 2 === 0) setTick((t) => t + 1); // Re-render every 2 frames
      animFrameRef.current = requestAnimationFrame(step);
    };

    animFrameRef.current = requestAnimationFrame(step);
    return () => { running = false; cancelAnimationFrame(animFrameRef.current); };
  }, []);

  // Fit viewBox
  useEffect(() => {
    const nodes = nodesRef.current;
    if (nodes.length === 0) return;
    const padding = 50;
    const minX = Math.min(...nodes.map((n) => n.x)) - padding;
    const minY = Math.min(...nodes.map((n) => n.y)) - padding;
    const maxX = Math.max(...nodes.map((n) => n.x)) + padding;
    const maxY = Math.max(...nodes.map((n) => n.y)) + padding;
    setViewBox({ x: minX, y: minY, w: maxX - minX, h: maxY - minY });
  }, [tick]);

  const handleZoom = useCallback((e: React.WheelEvent) => {
    e.preventDefault();
    const scale = e.deltaY > 0 ? 1.1 : 0.9;
    setViewBox((vb) => ({
      x: vb.x + (vb.w * (1 - scale)) / 2,
      y: vb.y + (vb.h * (1 - scale)) / 2,
      w: vb.w * scale,
      h: vb.h * scale,
    }));
  }, []);

  const handlePanStart = useCallback((e: React.MouseEvent) => {
    setIsPanning(true);
    panStart.current = { x: e.clientX, y: e.clientY };
  }, []);

  const handlePanEnd = useCallback(() => setIsPanning(false), []);

  // Convert screen mouse position to SVG coordinates
  const screenToSvg = useCallback((clientX: number, clientY: number) => {
    const svg = svgRef.current;
    if (!svg) return { x: clientX, y: clientY };
    const rect = svg.getBoundingClientRect();
    return {
      x: viewBox.x + ((clientX - rect.left) / rect.width) * viewBox.w,
      y: viewBox.y + ((clientY - rect.top) / rect.height) * viewBox.h,
    };
  }, [viewBox]);

  const handleNodeDragStart = useCallback((e: React.MouseEvent, nodeId: string) => {
    e.stopPropagation();
    setDraggedNode(nodeId);
    const node = nodesRef.current.find((n) => n.id === nodeId);
    if (node) { node.pinned = true; node.vx = 0; node.vy = 0; }
  }, []);

  const handleMouseMove = useCallback((e: React.MouseEvent) => {
    if (draggedNode) {
      const pos = screenToSvg(e.clientX, e.clientY);
      const node = nodesRef.current.find((n) => n.id === draggedNode);
      if (node) { node.x = pos.x; node.y = pos.y; node.vx = 0; node.vy = 0; }
    } else if (isPanning) {
      const dx = e.clientX - panStart.current.x;
      const dy = e.clientY - panStart.current.y;
      panStart.current = { x: e.clientX, y: e.clientY };
      setViewBox((vb) => ({ ...vb, x: vb.x - dx * (vb.w / 400), y: vb.y - dy * (vb.h / 400) }));
    }
    if (hoveredNode && !draggedNode) {
      // Update hover during move
    }
  }, [draggedNode, isPanning, screenToSvg, hoveredNode]);

  const handleMouseUp = useCallback(() => {
    if (draggedNode) {
      const node = nodesRef.current.find((n) => n.id === draggedNode);
      // Unpin non-BusinessProfile nodes after drag so they settle
      if (node && node.id !== 'BusinessProfile') { node.pinned = false; }
      setDraggedNode(null);
    }
    setIsPanning(false);
  }, [draggedNode]);

  const nodes = nodesRef.current;
  const edges = edgesRef.current;

  if (Object.keys(nodeTypes).length === 0) return null;

  return (
    <div className={cn('rounded-xl border border-border bg-card overflow-hidden', className)}>
      <div className="flex items-center justify-between px-4 pt-3 pb-1">
        <div>
          <div className="text-sm font-semibold text-foreground">Knowledge Graph</div>
          <div className="text-xs text-muted-foreground">
            {nodes.length} types • {edges.length} relationships • scroll to zoom
          </div>
        </div>
      </div>
      <div
        className={cn("relative w-full aspect-[16/10]", draggedNode ? "cursor-grabbing" : "cursor-grab")}
        onWheel={handleZoom}
        onMouseDown={(e) => { if (!draggedNode) handlePanStart(e); }}
        onMouseMove={handleMouseMove}
        onMouseUp={handleMouseUp}
        onMouseLeave={() => { handleMouseUp(); setHoveredNode(null); }}
      >
        <svg ref={svgRef} viewBox={`${viewBox.x} ${viewBox.y} ${viewBox.w} ${viewBox.h}`} className="absolute inset-0 w-full h-full">
          {/* Edges */}
          <g>
            {edges.map((edge, idx) => {
              const src = nodes.find((n) => n.id === edge.source);
              const tgt = nodes.find((n) => n.id === edge.target);
              if (!src || !tgt) return null;
              const highlighted = hoveredNode === edge.source || hoveredNode === edge.target;
              return (
                <line
                  key={`e-${idx}`}
                  x1={src.x} y1={src.y} x2={tgt.x} y2={tgt.y}
                  stroke={highlighted ? '#c9a07a' : '#94a3b8'}
                  strokeWidth={highlighted ? 1.5 : 0.4}
                  strokeOpacity={highlighted ? 0.7 : 0.2}
                />
              );
            })}
          </g>
          {/* Nodes */}
          <g>
            {nodes.map((node) => {
              const color = NODE_COLORS[node.label] || '#94a3b8';
              const r = node.pinned ? 10 : Math.max(5, Math.min(16, Math.sqrt(node.count) * 3.5));
              const hovered = hoveredNode === node.id;
              return (
                <g key={node.id}
                  onMouseEnter={() => { if (!draggedNode) setHoveredNode(node.id); }}
                  onMouseLeave={() => { if (!draggedNode) setHoveredNode(null); }}
                  onMouseDown={(e) => handleNodeDragStart(e, node.id)}
                  style={{ cursor: draggedNode === node.id ? 'grabbing' : 'pointer' }}
                >
                  {hovered && <circle cx={node.x} cy={node.y} r={r + 4} fill={color} fillOpacity={0.15} />}
                  <circle cx={node.x} cy={node.y} r={r} fill={color} fillOpacity={hovered ? 1 : 0.8} />
                  {(hovered || r > 8) && (
                    <text x={node.x} y={node.y + r + 9} textAnchor="middle" fontSize="6" fill="currentColor" className="text-muted-foreground" fontWeight={hovered ? 600 : 400}>
                      {node.label === 'BusinessProfile' ? 'Profile' : node.label}
                    </text>
                  )}
                </g>
              );
            })}
          </g>
        </svg>

        {hoveredNode && !draggedNode && (() => {
          const node = nodes.find((n) => n.id === hoveredNode);
          const connEdges = edges.filter((e) => e.source === hoveredNode || e.target === hoveredNode);
          const outgoing = connEdges.filter((e) => e.source === hoveredNode);
          const incoming = connEdges.filter((e) => e.target === hoveredNode);
          const color = NODE_COLORS[hoveredNode] || '#94a3b8';
          return (
            <div className="absolute top-2 left-2 bg-card/95 backdrop-blur-sm border border-border rounded-lg px-3 py-2.5 shadow-lg pointer-events-none z-10 min-w-[160px]">
              <div className="flex items-center gap-2 mb-1">
                <div className="w-3 h-3 rounded-full" style={{ backgroundColor: color }} />
                <div className="text-xs font-semibold text-foreground">{hoveredNode}</div>
              </div>
              <div className="text-[10px] text-muted-foreground mb-1.5">
                {node?.count || 0} {(node?.count || 0) === 1 ? 'entity' : 'entities'} in graph
              </div>
              {outgoing.length > 0 && (
                <div className="border-t border-border/50 pt-1 mt-1">
                  <div className="text-[9px] text-muted-foreground/70 uppercase mb-0.5">Connects to</div>
                  {outgoing.map((e, i) => (
                    <div key={i} className="text-[10px] text-foreground flex items-center gap-1">
                      <span className="text-muted-foreground">→</span>
                      <span className="font-medium">{e.target}</span>
                      <span className="text-muted-foreground/60">via {e.label}</span>
                    </div>
                  ))}
                </div>
              )}
              {incoming.length > 0 && (
                <div className="border-t border-border/50 pt-1 mt-1">
                  <div className="text-[9px] text-muted-foreground/70 uppercase mb-0.5">Connected from</div>
                  {incoming.map((e, i) => (
                    <div key={i} className="text-[10px] text-foreground flex items-center gap-1">
                      <span className="text-muted-foreground">←</span>
                      <span className="font-medium">{e.source}</span>
                      <span className="text-muted-foreground/60">via {e.label}</span>
                    </div>
                  ))}
                </div>
              )}
              <div className="text-[9px] text-muted-foreground/50 mt-1.5">Drag to reposition</div>
            </div>
          );
        })()}
      </div>

      {/* Legend */}
      <div className="px-4 py-2 border-t border-border flex flex-wrap gap-x-3 gap-y-1">
        {nodes.filter((n) => !n.pinned).map((node) => (
          <div key={node.id} className="flex items-center gap-1 cursor-pointer"
            onMouseEnter={() => setHoveredNode(node.id)}
            onMouseLeave={() => setHoveredNode(null)}
          >
            <div className="w-2 h-2 rounded-full" style={{ backgroundColor: NODE_COLORS[node.label] || '#94a3b8' }} />
            <span className="text-[10px] text-muted-foreground">{node.label} ({node.count})</span>
          </div>
        ))}
      </div>
    </div>
  );
}
