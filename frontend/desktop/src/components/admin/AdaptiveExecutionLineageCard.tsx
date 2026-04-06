import React, { useMemo } from 'react';
import { Activity, GitBranch, Orbit, RefreshCw, ShieldCheck, Sparkles } from 'lucide-react';

import { cn } from '@/lib/utils';

export interface AdaptiveExecutionLineageSummary {
  active_patterns: number;
  internalization_packs: number;
  active_manifests: number;
  active_policies: number;
  runtime_activations: number;
  failed_activations: number;
}

export interface AdaptiveExecutionLineageNode {
  id: string;
  column: string;
  kind: string;
  label: string;
  status?: string | null;
  timestamp?: string | null;
  meta?: Record<string, unknown>;
}

export interface AdaptiveExecutionLineageEdge {
  source: string;
  target: string;
  label?: string | null;
}

export interface AdaptiveExecutionLineageEvent {
  id: string;
  kind: string;
  title: string;
  status?: string | null;
  timestamp?: string | null;
  detail?: string | null;
}

export interface BusinessAdaptiveExecutionLineage {
  business_id: string;
  summary: AdaptiveExecutionLineageSummary;
  nodes: AdaptiveExecutionLineageNode[];
  edges: AdaptiveExecutionLineageEdge[];
  events: AdaptiveExecutionLineageEvent[];
}

interface Props {
  data: BusinessAdaptiveExecutionLineage | null;
  loading?: boolean;
}

type PositionedNode = AdaptiveExecutionLineageNode & { x: number; y: number };

const COLUMN_ORDER = ['sources', 'packs', 'manifests', 'policies', 'activations'] as const;
const COLUMN_LABELS: Record<string, string> = {
  sources: 'Signals',
  packs: 'Packs',
  manifests: 'Adapters',
  policies: 'Policies',
  activations: 'Runtime',
};

const METRIC_CONFIG = [
  { key: 'active_patterns', label: 'Active Patterns', icon: Sparkles },
  { key: 'internalization_packs', label: 'Packs', icon: GitBranch },
  { key: 'active_manifests', label: 'Active Adapters', icon: ShieldCheck },
  { key: 'active_policies', label: 'Policies', icon: Orbit },
  { key: 'runtime_activations', label: 'Activations', icon: Activity },
  { key: 'failed_activations', label: 'Failures', icon: RefreshCw },
] as const;

function formatTimestamp(value?: string | null): string {
  if (!value) return 'n/a';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return 'n/a';
  return date.toLocaleString();
}

function shortText(value: string, max = 26): string {
  if (value.length <= max) return value;
  return `${value.slice(0, max - 1)}…`;
}

function nodeFill(kind: string): string {
  switch (kind) {
    case 'business_pattern':
      return '#FFF7ED';
    case 'skill_execution':
      return '#F8FAFC';
    case 'internalization_pack':
      return '#EFF6FF';
    case 'generation_job':
      return '#F5F3FF';
    case 'adapter_manifest':
      return '#ECFDF5';
    case 'activation_policy':
      return '#FEF3C7';
    case 'runtime_activation':
      return '#FCE7F3';
    default:
      return '#F8FAFC';
  }
}

function nodeStroke(kind: string): string {
  switch (kind) {
    case 'business_pattern':
      return '#FB923C';
    case 'skill_execution':
      return '#94A3B8';
    case 'internalization_pack':
      return '#60A5FA';
    case 'generation_job':
      return '#A78BFA';
    case 'adapter_manifest':
      return '#34D399';
    case 'activation_policy':
      return '#F59E0B';
    case 'runtime_activation':
      return '#F472B6';
    default:
      return '#CBD5E1';
  }
}

function statusTone(status?: string | null): string {
  const normalized = String(status || '').toLowerCase();
  if (['active', 'validated', 'passed', 'executed', 'loaded', 'selected', 'succeeded', 'approved'].includes(normalized)) {
    return 'text-emerald-700';
  }
  if (['failed', 'revoked', 'rejected', 'cancelled'].includes(normalized)) {
    return 'text-red-700';
  }
  if (['queued', 'running', 'draft', 'compiling', 'pending', 'paused', 'deprecated', 'superseded'].includes(normalized)) {
    return 'text-amber-700';
  }
  return 'text-muted-foreground';
}

function wrapSvgText(label: string): string[] {
  const words = label.split(/\s+/).filter(Boolean);
  if (!words.length) return [''];
  const lines: string[] = [];
  let current = '';
  for (const word of words) {
    const candidate = current ? `${current} ${word}` : word;
    if (candidate.length > 24 && current) {
      lines.push(current);
      current = word;
    } else {
      current = candidate;
    }
    if (lines.length === 1 && current.length > 24) {
      lines.push(shortText(current, 24));
      current = '';
      break;
    }
  }
  if (current) lines.push(current);
  return lines.slice(0, 2).map((line, index) => (index === 1 ? shortText(line, 24) : line));
}

export function AdaptiveExecutionLineageCard({ data, loading = false }: Props) {
  const graph = useMemo(() => {
    const allNodes = data?.nodes || [];
    const grouped = COLUMN_ORDER.map((column) => ({
      column,
      nodes: allNodes
        .filter((node) => node.column === column)
        .sort((a, b) => (new Date(b.timestamp || 0).getTime() || 0) - (new Date(a.timestamp || 0).getTime() || 0)),
    }));

    const nodeWidth = 180;
    const nodeHeight = 64;
    const columnGap = 42;
    const rowGap = 18;
    const paddingX = 24;
    const paddingY = 20;

    const positioned: PositionedNode[] = [];
    const positions = new Map<string, PositionedNode>();

    grouped.forEach((group, columnIndex) => {
      group.nodes.forEach((node, rowIndex) => {
        const positionedNode: PositionedNode = {
          ...node,
          x: paddingX + columnIndex * (nodeWidth + columnGap),
          y: paddingY + rowIndex * (nodeHeight + rowGap),
        };
        positioned.push(positionedNode);
        positions.set(node.id, positionedNode);
      });
    });

    const graphHeight = Math.max(
      160,
      paddingY * 2 + Math.max(...grouped.map((group) => group.nodes.length), 1) * (nodeHeight + rowGap),
    );
    const graphWidth = paddingX * 2 + COLUMN_ORDER.length * nodeWidth + (COLUMN_ORDER.length - 1) * columnGap;

    return {
      graphHeight,
      graphWidth,
      nodeWidth,
      nodeHeight,
      positioned,
      positions,
      grouped,
    };
  }, [data]);

  if (loading) {
    return (
      <div className="rounded-xl border border-border bg-secondary/10 p-4 text-center">
        <RefreshCw className="mx-auto h-4 w-4 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (!data) {
    return (
      <div className="rounded-xl border border-dashed border-border p-4 text-xs text-muted-foreground">
        No adaptive lineage available.
      </div>
    );
  }

  const { summary, edges, events } = data;

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-2 xl:grid-cols-3">
        {METRIC_CONFIG.map(({ key, label, icon: Icon }) => (
          <div key={key} className="rounded-xl border border-border bg-secondary/10 px-3 py-2">
            <div className="flex items-center gap-2 text-[11px] uppercase tracking-wide text-muted-foreground">
              <Icon className="h-3.5 w-3.5" />
              <span>{label}</span>
            </div>
            <div className="mt-1 text-lg font-semibold">{summary[key]}</div>
          </div>
        ))}
      </div>

      <div className="rounded-xl border border-border bg-card/60">
        <div className="border-b border-border px-4 py-3">
          <div className="grid gap-2 text-[11px] font-bold uppercase tracking-wider text-muted-foreground md:grid-cols-5">
            {COLUMN_ORDER.map((column) => (
              <span key={column}>{COLUMN_LABELS[column]}</span>
            ))}
          </div>
        </div>
        {graph.positioned.length > 0 ? (
          <div className="overflow-x-auto">
            <svg
              width={graph.graphWidth}
              height={graph.graphHeight}
              viewBox={`0 0 ${graph.graphWidth} ${graph.graphHeight}`}
              className="block min-w-full"
              role="img"
              aria-label="Adaptive execution lineage graph"
            >
              {edges.map((edge) => {
                const source = graph.positions.get(edge.source);
                const target = graph.positions.get(edge.target);
                if (!source || !target) return null;
                const startX = source.x + graph.nodeWidth;
                const startY = source.y + graph.nodeHeight / 2;
                const endX = target.x;
                const endY = target.y + graph.nodeHeight / 2;
                const curveX = (startX + endX) / 2;
                const path = `M ${startX} ${startY} C ${curveX} ${startY}, ${curveX} ${endY}, ${endX} ${endY}`;
                return (
                  <g key={`${edge.source}-${edge.target}-${edge.label || ''}`}>
                    <path d={path} fill="none" stroke="#D6D3D1" strokeWidth="1.5" />
                    {edge.label ? (
                      <text
                        x={curveX}
                        y={(startY + endY) / 2 - 4}
                        textAnchor="middle"
                        fontSize="10"
                        fill="#78716C"
                      >
                        {edge.label}
                      </text>
                    ) : null}
                  </g>
                );
              })}

              {graph.positioned.map((node) => {
                const labelLines = wrapSvgText(node.label);
                const stroke = nodeStroke(node.kind);
                const fill = nodeFill(node.kind);
                return (
                  <g key={node.id}>
                    <rect
                      x={node.x}
                      y={node.y}
                      width={graph.nodeWidth}
                      height={graph.nodeHeight}
                      rx="12"
                      fill={fill}
                      stroke={stroke}
                      strokeWidth="1.5"
                    />
                    <text x={node.x + 12} y={node.y + 22} fontSize="11" fontWeight="700" fill="#111827">
                      {labelLines[0]}
                    </text>
                    {labelLines[1] ? (
                      <text x={node.x + 12} y={node.y + 36} fontSize="11" fontWeight="700" fill="#111827">
                        {labelLines[1]}
                      </text>
                    ) : null}
                    <text x={node.x + 12} y={node.y + 52} fontSize="10" fill="#6B7280">
                      {[node.status, node.meta?.scope_type].filter(Boolean).join(' · ').slice(0, 28)}
                    </text>
                  </g>
                );
              })}
            </svg>
          </div>
        ) : (
          <div className="px-4 py-6 text-sm text-muted-foreground">No lineage nodes recorded yet.</div>
        )}
      </div>

      <div className="rounded-xl border border-border bg-secondary/10 p-3">
        <p className="mb-2 text-[11px] font-bold uppercase tracking-wider text-muted-foreground">Recent Adaptive Events</p>
        {events.length > 0 ? (
          <div className="space-y-2">
            {events.map((event) => (
              <div key={event.id} className="rounded-lg border border-border/60 bg-card/50 px-3 py-2">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <p className="text-sm font-medium">{event.title}</p>
                    <p className="text-[11px] text-muted-foreground">
                      {event.kind.replace(/_/g, ' ')}
                      {event.detail ? ` · ${event.detail}` : ''}
                    </p>
                  </div>
                  <div className="text-right">
                    <p className={cn('text-[11px] font-medium capitalize', statusTone(event.status))}>{event.status || 'recorded'}</p>
                    <p className="text-[10px] text-muted-foreground">{formatTimestamp(event.timestamp)}</p>
                  </div>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="text-xs text-muted-foreground">No adaptive events recorded yet.</div>
        )}
      </div>
    </div>
  );
}

export default AdaptiveExecutionLineageCard;
