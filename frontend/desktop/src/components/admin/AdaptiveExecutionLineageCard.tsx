import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  GitBranch,
  Minus,
  Network,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  Sparkles,
  Workflow,
  X,
} from 'lucide-react';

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
  health?: string | null;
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
  severity?: string | null;
  timestamp?: string | null;
  related_node_id?: string | null;
  duration_ms?: number | null;
  detail?: string | null;
}

export interface BusinessAdaptiveExecutionLineage {
  business_id: string;
  summary: AdaptiveExecutionLineageSummary;
  nodes: AdaptiveExecutionLineageNode[];
  edges: AdaptiveExecutionLineageEdge[];
  events: AdaptiveExecutionLineageEvent[];
}

export interface AdaptiveExecutionLineageContext {
  name?: string;
  slug?: string;
  industry?: string | null;
  location?: string | null;
  updated_at?: string | null;
  integration_labels?: string[];
  task_count?: number | null;
  description?: string | null;
}

interface Props {
  data: BusinessAdaptiveExecutionLineage | null;
  loading?: boolean;
  context?: AdaptiveExecutionLineageContext | null;
  presentation?: 'profile' | 'embedded';
}

type PositionedNode = AdaptiveExecutionLineageNode & { x: number; y: number };
type LayoutMode = 'columns' | 'grouped';
type EventFilter = 'all' | 'failed' | 'running' | 'queued' | 'succeeded';
const DEFAULT_TOPOLOGY_ZOOM = 1;

const COLUMN_ORDER = ['sources', 'packs', 'manifests', 'policies', 'activations'] as const;
const COLUMN_LABELS: Record<string, string> = {
  sources: 'Adaptations',
  packs: 'Packs',
  manifests: 'Adapters',
  policies: 'Policies',
  activations: 'Runtime',
};

const STATUS_FILTERS: Array<{ key: EventFilter; label: string }> = [
  { key: 'all', label: 'all' },
  { key: 'failed', label: 'failed' },
  { key: 'running', label: 'in-progress' },
  { key: 'queued', label: 'queued' },
  { key: 'succeeded', label: 'succeeded' },
];

const FULL_TIMESTAMP_FORMATTER = new Intl.DateTimeFormat('en-GB', {
  day: '2-digit',
  month: 'short',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hour12: false,
});

const COMPACT_TIMESTAMP_FORMATTER = new Intl.DateTimeFormat('en-GB', {
  day: '2-digit',
  month: 'short',
  hour: '2-digit',
  minute: '2-digit',
  hour12: false,
});

function formatTimestamp(value?: string | null): string {
  if (!value) return 'n/a';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return 'n/a';
  return FULL_TIMESTAMP_FORMATTER.format(date);
}

function formatCompactTimestamp(value?: string | null): string {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '—';
  return COMPACT_TIMESTAMP_FORMATTER.format(date).replace(',', ' ·');
}

function formatTimeOfDay(value?: string | null): string {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '—';
  return FULL_TIMESTAMP_FORMATTER.format(date).slice(-8, -3);
}

function formatDuration(durationMs?: number | null): string {
  if (durationMs == null) return '—';
  if (durationMs < 1000) return `${durationMs}ms`;
  if (durationMs < 60_000) return `${(durationMs / 1000).toFixed(durationMs >= 10_000 ? 0 : 1)}s`;
  return `${(durationMs / 60_000).toFixed(1)}m`;
}

function shortText(value: string, max = 30): string {
  if (value.length <= max) return value;
  return `${value.slice(0, max - 1)}…`;
}

function statusBucket(status?: string | null): 'succeeded' | 'failed' | 'running' | 'queued' | 'neutral' {
  const normalized = String(status || '').trim().toLowerCase();
  if (['active', 'validated', 'passed', 'executed', 'loaded', 'selected', 'succeeded', 'approved', 'completed'].includes(normalized)) {
    return 'succeeded';
  }
  if (['failed', 'revoked', 'rejected', 'cancelled', 'dismissed'].includes(normalized)) {
    return 'failed';
  }
  if (['running', 'compiling', 'pending', 'paused'].includes(normalized)) {
    return 'running';
  }
  if (['queued', 'draft', 'deprecated', 'superseded'].includes(normalized)) {
    return 'queued';
  }
  return 'neutral';
}

function statusBadgeClass(status?: string | null): string {
  switch (statusBucket(status)) {
    case 'succeeded':
      return 'border-emerald-200 bg-emerald-50 text-emerald-700';
    case 'failed':
      return 'border-destructive/20 bg-destructive/10 text-destructive';
    case 'running':
      return 'border-amber-200 bg-amber-50 text-amber-700';
    case 'queued':
      return 'border-primary/20 bg-primary/10 text-primary';
    default:
      return 'border-border bg-secondary/60 text-muted-foreground';
  }
}

function healthBadgeClass(health?: string | null): string {
  switch (health) {
    case 'ok':
      return 'border-emerald-200 bg-emerald-50 text-emerald-700';
    case 'fail':
      return 'border-destructive/20 bg-destructive/10 text-destructive';
    case 'warn':
      return 'border-amber-200 bg-amber-50 text-amber-700';
    default:
      return 'border-border bg-secondary/60 text-muted-foreground';
  }
}

function kindLabel(kind: string): string {
  switch (kind) {
    case 'business_pattern':
      return 'Business pattern adapted';
    case 'skill_execution':
      return 'Skill adapted';
    case 'internalization_pack':
      return 'Adapter pack';
    case 'generation_job':
      return 'Adapter build';
    case 'adapter_manifest':
      return 'Adapter';
    case 'activation_policy':
      return 'Policy';
    case 'runtime_activation':
      return 'Runtime';
    default:
      return kind.replace(/_/g, ' ');
  }
}

function normalizedScopeLabel(value?: unknown): string | null {
  const scope = String(value || '').trim().toLowerCase();
  if (!scope) return null;
  if (scope.includes('business_pattern')) return 'Business pattern adapted';
  if (scope.includes('skill')) return 'Skill adapted';
  return scope.replace(/_/g, ' ');
}

function nodeDisplayLabel(node: AdaptiveExecutionLineageNode): string {
  const scopeLabel = normalizedScopeLabel(node.meta?.scope_type);
  switch (node.kind) {
    case 'business_pattern':
      return 'Business pattern adapted';
    case 'skill_execution':
      return 'Skill adapted';
    case 'internalization_pack':
      return scopeLabel ? `${scopeLabel} pack` : 'Adapter pack';
    case 'generation_job':
      return scopeLabel ? `${scopeLabel} build` : 'Adapter build';
    case 'adapter_manifest':
      return scopeLabel ? `${scopeLabel} adapter` : 'Adapter';
    case 'activation_policy':
      return scopeLabel ? `${scopeLabel} policy` : 'Adapter policy';
    case 'runtime_activation':
      return 'Runtime activation';
    default:
      return node.label;
  }
}

function nodeDisplaySubtitle(node: AdaptiveExecutionLineageNode): string | null {
  const scopeLabel = normalizedScopeLabel(node.meta?.scope_type);
  if (node.kind === 'business_pattern' || node.kind === 'skill_execution') return null;
  if (node.kind === 'adapter_manifest' || node.kind === 'activation_policy') return null;
  if (scopeLabel) return scopeLabel;
  if (node.meta?.base_model_id) return shortText(String(node.meta.base_model_id), 24);
  return null;
}

function nodeSurfaceClass(kind: string, selected: boolean): string {
  const base = selected
    ? 'shadow-[0_0_0_1px_hsl(var(--primary)/0.26),0_10px_24px_hsl(var(--foreground)/0.06)]'
    : 'shadow-sm hover:shadow-sm';
  switch (kind) {
    case 'business_pattern':
      return cn('border-primary/20 bg-primary/5', base);
    case 'skill_execution':
      return cn('border-violet-200/80 bg-violet-50/35', base);
    case 'internalization_pack':
      return cn('border-sky-200/80 bg-sky-50/35', base);
    case 'generation_job':
      return cn('border-indigo-200/80 bg-indigo-50/35', base);
    case 'adapter_manifest':
      return cn('border-orange-200/80 bg-orange-50/45', base);
    case 'activation_policy':
      return cn('border-amber-200/80 bg-amber-50/45', base);
    case 'runtime_activation':
      return cn('border-emerald-200/80 bg-emerald-50/45', base);
    default:
      return cn('border-border bg-card', base);
  }
}

function nodeAccentClass(kind: string): string {
  switch (kind) {
    case 'business_pattern':
      return 'bg-primary';
    case 'skill_execution':
      return 'bg-violet-500';
    case 'internalization_pack':
      return 'bg-sky-500';
    case 'generation_job':
      return 'bg-indigo-500';
    case 'adapter_manifest':
      return 'bg-orange-500';
    case 'activation_policy':
      return 'bg-amber-500';
    case 'runtime_activation':
      return 'bg-emerald-500';
    default:
      return 'bg-border';
  }
}

function sortByRecency<T extends { timestamp?: string | null; created_at?: string | null }>(a: T, b: T): number {
  const left = new Date(a.timestamp || (a as { created_at?: string | null }).created_at || 0).getTime() || 0;
  const right = new Date(b.timestamp || (b as { created_at?: string | null }).created_at || 0).getTime() || 0;
  return right - left;
}

function formatMetaValue(value: unknown): string {
  if (value == null) return '—';
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  if (Array.isArray(value)) return value.length ? shortText(value.map((entry) => formatMetaValue(entry)).join(', '), 56) : '—';
  if (typeof value === 'object') return shortText(JSON.stringify(value), 56);
  return shortText(String(value), 56);
}

function matchesNodeQuery(node: AdaptiveExecutionLineageNode, query: string): boolean {
  const normalized = query.trim().toLowerCase();
  if (!normalized) return true;
  const haystack = [
    node.label,
    node.kind,
    node.column,
    node.status,
    ...(Object.entries(node.meta || {}).map(([key, value]) => `${key} ${formatMetaValue(value)}`)),
  ]
    .filter(Boolean)
    .join(' ')
    .toLowerCase();
  return haystack.includes(normalized);
}

function matchesEventQuery(
  event: AdaptiveExecutionLineageEvent,
  query: string,
  nodeMap: Map<string, AdaptiveExecutionLineageNode>,
): boolean {
  const normalized = query.trim().toLowerCase();
  if (!normalized) return true;
  const relatedNode = event.related_node_id ? nodeMap.get(event.related_node_id) : null;
  const haystack = [event.title, event.kind, event.status, event.detail, relatedNode?.label].filter(Boolean).join(' ').toLowerCase();
  return haystack.includes(normalized);
}

function deriveSlug(name?: string): string | null {
  const normalized = String(name || '')
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '');
  return normalized || null;
}

function compactLocation(location?: string | null): string | null {
  const value = String(location || '').trim();
  return value || null;
}

export function AdaptiveExecutionLineageCard({
  data,
  loading = false,
  context,
  presentation = 'embedded',
}: Props) {
  const graphViewportRef = useRef<HTMLDivElement | null>(null);
  const [layoutMode, setLayoutMode] = useState<LayoutMode>('columns');
  const [nodeQuery, setNodeQuery] = useState('');
  const [eventQuery, setEventQuery] = useState('');
  const [eventFilter, setEventFilter] = useState<EventFilter>('all');
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [expandedEventId, setExpandedEventId] = useState<string | null>(null);
  const [zoomLevel, setZoomLevel] = useState(DEFAULT_TOPOLOGY_ZOOM);
  const [graphViewportWidth, setGraphViewportWidth] = useState(0);

  const allNodes = data?.nodes || [];
  const allEdges = data?.edges || [];
  const allEvents = data?.events || [];

  const nodeMap = useMemo(() => new Map(allNodes.map((node) => [node.id, node])), [allNodes]);

  useEffect(() => {
    setSelectedNodeId(null);
  }, [data?.business_id]);

  useEffect(() => {
    if (selectedNodeId && !nodeMap.has(selectedNodeId)) {
      setSelectedNodeId(null);
    }
  }, [nodeMap, selectedNodeId]);

  useEffect(() => {
    const viewport = graphViewportRef.current;
    if (!viewport) return;

    const updateWidth = () => {
      setGraphViewportWidth(viewport.clientWidth);
    };

    updateWidth();
    const observer = new ResizeObserver(updateWidth);
    observer.observe(viewport);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!selectedNodeId) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setSelectedNodeId(null);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [selectedNodeId]);

  useEffect(() => {
    const viewport = graphViewportRef.current;
    if (!viewport) return;
    viewport.scrollTop = 0;
    viewport.scrollLeft = 0;
  }, [data?.business_id, layoutMode]);

  const selectedNode = selectedNodeId ? nodeMap.get(selectedNodeId) || null : null;

  const filteredNodes = useMemo(() => {
    const visible = allNodes.filter((node) => matchesNodeQuery(node, nodeQuery));
    return visible.length > 0 ? visible : allNodes;
  }, [allNodes, nodeQuery]);

  const graph = useMemo(() => {
    const visibleNodeIds = new Set(filteredNodes.map((node) => node.id));
    const visibleEdges = allEdges.filter((edge) => visibleNodeIds.has(edge.source) && visibleNodeIds.has(edge.target));

    const grouped = COLUMN_ORDER.map((column) => {
      const nodes = filteredNodes
        .filter((node) => node.column === column)
        .sort((left, right) => {
          if (layoutMode === 'grouped') {
            const bucketOrder = ['failed', 'running', 'queued', 'succeeded', 'neutral'];
            const delta =
              bucketOrder.indexOf(statusBucket(left.status)) - bucketOrder.indexOf(statusBucket(right.status));
            if (delta !== 0) return delta;
          }
          return sortByRecency(left, right);
        });
      return { column, nodes };
    });

    const nodeWidth = 232;
    const nodeHeight = 96;
    const columnGap = 56;
    const rowGap = 18;
    const paddingX = 44;
    const paddingY = 64;

    const maxRows = Math.max(...grouped.map((group) => group.nodes.length), 1);
    const baseGraphWidth = paddingX * 2 + COLUMN_ORDER.length * nodeWidth + (COLUMN_ORDER.length - 1) * columnGap;
    const graphWidth = Math.max(baseGraphWidth, graphViewportWidth > 0 ? graphViewportWidth - 24 : 0);
    const graphHeight = paddingY * 2 + maxRows * nodeHeight + Math.max(0, maxRows - 1) * rowGap;
    const distributableWidth = Math.max(graphWidth - paddingX * 2 - nodeWidth, 0);
    const columnStep = COLUMN_ORDER.length > 1 ? distributableWidth / (COLUMN_ORDER.length - 1) : 0;

    const positions = new Map<string, PositionedNode>();
    const positioned: PositionedNode[] = [];

    grouped.forEach((group, columnIndex) => {
      group.nodes.forEach((node, rowIndex) => {
        const positionedNode: PositionedNode = {
          ...node,
          x: paddingX + nodeWidth / 2 + columnIndex * columnStep,
          y: paddingY + nodeHeight / 2 + rowIndex * (nodeHeight + rowGap),
        };
        positions.set(node.id, positionedNode);
        positioned.push(positionedNode);
      });
    });

    return {
      positioned,
      positions,
      visibleEdges,
      grouped,
      nodeWidth,
      nodeHeight,
      graphWidth,
      graphHeight,
    };
  }, [allEdges, filteredNodes, graphViewportWidth, layoutMode]);

  const selectedNodeRelatedEvents = useMemo(() => {
    if (!selectedNode) return [];
    return allEvents.filter((event) => event.related_node_id === selectedNode.id).sort(sortByRecency);
  }, [allEvents, selectedNode]);

  const filteredEvents = useMemo(() => {
    return allEvents
      .filter((event) => {
        if (eventFilter === 'all') return true;
        return statusBucket(event.status) === eventFilter;
      })
      .filter((event) => matchesEventQuery(event, eventQuery, nodeMap))
      .sort(sortByRecency);
  }, [allEvents, eventFilter, eventQuery, nodeMap]);

  const upstreamNodes = useMemo(() => {
    if (!selectedNode) return [];
    return allEdges
      .filter((edge) => edge.target === selectedNode.id)
      .map((edge) => nodeMap.get(edge.source))
      .filter((node): node is AdaptiveExecutionLineageNode => Boolean(node));
  }, [allEdges, nodeMap, selectedNode]);

  const downstreamNodes = useMemo(() => {
    if (!selectedNode) return [];
    return allEdges
      .filter((edge) => edge.source === selectedNode.id)
      .map((edge) => nodeMap.get(edge.target))
      .filter((node): node is AdaptiveExecutionLineageNode => Boolean(node));
  }, [allEdges, nodeMap, selectedNode]);

  const activeJobCount = useMemo(
    () =>
      allNodes.filter(
        (node) => node.kind === 'generation_job' && ['running', 'queued'].includes(statusBucket(node.status)),
      ).length,
    [allNodes],
  );

  const failureCount = useMemo(
    () => allEvents.filter((event) => statusBucket(event.status) === 'failed').length,
    [allEvents],
  );

  const eventStatusCounts = useMemo(
    () => ({
      all: allEvents.length,
      failed: allEvents.filter((event) => statusBucket(event.status) === 'failed').length,
      running: allEvents.filter((event) => statusBucket(event.status) === 'running').length,
      queued: allEvents.filter((event) => statusBucket(event.status) === 'queued').length,
      succeeded: allEvents.filter((event) => statusBucket(event.status) === 'succeeded').length,
    }),
    [allEvents],
  );

  const selectedNodeTelemetry = useMemo(() => {
    const durations = selectedNodeRelatedEvents
      .map((event) => event.duration_ms)
      .filter((duration): duration is number => typeof duration === 'number');
    const averageDuration = durations.length
      ? Math.round(durations.reduce((total, value) => total + value, 0) / durations.length)
      : null;
    return {
      calls: selectedNodeRelatedEvents.length,
      averageDuration,
      failures: selectedNodeRelatedEvents.filter((event) => statusBucket(event.status) === 'failed').length,
      latestTimestamp: selectedNodeRelatedEvents[0]?.timestamp || null,
    };
  }, [selectedNodeRelatedEvents]);

  const nodeCount = allNodes.length;
  const adapterCount = data?.summary.active_manifests ?? 0;
  const policyCount = data?.summary.active_policies ?? 0;
  const adaptationCount = data?.summary.active_patterns ?? 0;
  const graphModeButtons: Array<{ key: LayoutMode | 'flow'; label: string; disabled?: boolean }> = [
    { key: 'columns', label: 'Columns' },
    { key: 'flow', label: 'Flow', disabled: true },
    { key: 'grouped', label: 'Grouped' },
  ];
  const zoomPercentage = Math.round(zoomLevel * 100);
  const scaledGraphWidth = graph.graphWidth * zoomLevel;
  const scaledGraphHeight = graph.graphHeight * zoomLevel;
  const columnHeaderHeight = Math.max(40, Math.round(42 * zoomLevel));

  if (loading) {
    return (
      <div className="rounded-2xl border border-border bg-card/90 p-6 text-center shadow-sm">
        <RefreshCw className="mx-auto h-5 w-5 animate-spin text-muted-foreground" />
        <p className="mt-3 text-sm text-muted-foreground">Loading adaptive memory…</p>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="rounded-2xl border border-dashed border-border bg-card/70 p-6 text-sm text-muted-foreground">
        No adaptive memory available yet.
      </div>
    );
  }

  return (
    <div className="relative overflow-hidden rounded-2xl border border-border bg-background shadow-sm">
      <section className="grid border-b border-border/80 sm:grid-cols-2 xl:grid-cols-6">
        {[
          {
            label: 'Adaptations',
            value: adaptationCount,
            hint: `${data.summary.internalization_packs} packs`,
            icon: Sparkles,
          },
          {
            label: 'Nodes',
            value: nodeCount,
            hint: `${failureCount} failing`,
            icon: Network,
          },
          {
            label: 'Adapters',
            value: adapterCount,
            hint: `${data.summary.internalization_packs} compiled`,
            icon: ShieldCheck,
          },
          {
            label: 'Policies',
            value: policyCount,
            hint: `${data.summary.runtime_activations} active routes`,
            icon: GitBranch,
          },
          {
            label: 'Active jobs',
            value: activeJobCount,
            hint: 'queued + running',
            icon: Workflow,
          },
          {
            label: 'Failures (24h)',
            value: failureCount,
            hint: 'generation + runtime',
            icon: AlertTriangle,
          },
        ].map(({ label, value, hint, icon: Icon }) => (
          <div
            key={label}
            className="min-h-[84px] border-b border-border/70 px-4 py-3 last:border-b-0 sm:last:border-b-0 sm:border-r sm:last:border-r-0 xl:border-b-0"
          >
            <div className="flex items-center gap-2 font-mono text-[10px] font-semibold uppercase tracking-[0.18em] text-muted-foreground">
              <Icon className="h-3.5 w-3.5" />
              <span>{label}</span>
            </div>
            <div className="mt-2 flex items-end gap-2">
              <span className="text-[30px] font-semibold leading-none tracking-tight text-foreground">{value}</span>
            </div>
            <div className="mt-1 text-[11px] text-muted-foreground">{hint}</div>
          </div>
        ))}
      </section>

      <section className="border-b border-border/80">
        <div className="flex flex-col gap-3 border-b border-border/70 px-4 py-3 sm:px-5">
          <div className="flex flex-wrap items-start gap-3">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span className="font-mono text-[10px] font-semibold uppercase tracking-[0.18em] text-muted-foreground">
                Topology
              </span>
              <span className="text-[11px] text-muted-foreground">{filteredNodes.length} nodes</span>
              <span className="text-[11px] text-muted-foreground">{graph.visibleEdges.length} edges</span>
            </div>
            <div className="ml-auto flex max-w-full flex-wrap items-center justify-end gap-2">
              <label className="flex min-w-[220px] items-center gap-2 rounded-lg border border-border bg-background px-3 py-1.5 text-[11px] text-muted-foreground">
                <Search className="h-3.5 w-3.5" />
                <input
                  value={nodeQuery}
                  onChange={(event) => setNodeQuery(event.target.value)}
                  placeholder="Filter nodes or metadata"
                  className="w-full bg-transparent text-[11px] text-foreground outline-none placeholder:text-muted-foreground"
                />
              </label>
              <div className="inline-flex rounded-lg border border-border bg-background p-0.5">
                {graphModeButtons.map((button) => {
                  const active = button.key === layoutMode;
                  return (
                    <button
                      key={button.key}
                      type="button"
                      disabled={button.disabled}
                      onClick={() => {
                        if (button.disabled || button.key === 'flow') return;
                        setLayoutMode(button.key);
                      }}
                      className={cn(
                        'rounded-md px-2 py-1 font-mono text-[10px] font-semibold uppercase tracking-[0.16em] transition-colors',
                        button.disabled
                          ? 'cursor-not-allowed text-muted-foreground/55'
                          : active
                            ? 'bg-primary/10 text-primary'
                            : 'text-muted-foreground hover:text-foreground',
                      )}
                    >
                      {button.label}
                    </button>
                  );
                })}
              </div>
              <div className="inline-flex items-center gap-2 rounded-lg border border-border bg-background px-2.5 py-1.5 text-[10px] uppercase tracking-[0.16em] text-muted-foreground">
                <span className="font-mono">color</span>
                <span className="font-medium text-foreground">by category</span>
              </div>
              <div className="inline-flex items-center gap-1 rounded-lg border border-border bg-background p-0.5">
                <button
                  type="button"
                  onClick={() => setZoomLevel((current) => Math.max(0.6, Number((current - 0.1).toFixed(2))))}
                  className="rounded-md px-2 py-1 text-muted-foreground transition-colors hover:bg-secondary/60 hover:text-foreground"
                  aria-label="Zoom out"
                >
                  <Minus className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setZoomLevel(DEFAULT_TOPOLOGY_ZOOM);
                    graphViewportRef.current?.scrollTo({ top: 0, left: 0, behavior: 'smooth' });
                  }}
                  className="min-w-[52px] rounded-md px-2 py-1 font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-foreground transition-colors hover:bg-secondary/60"
                >
                  {zoomPercentage}%
                </button>
                <button
                  type="button"
                  onClick={() => setZoomLevel((current) => Math.min(1.8, Number((current + 0.1).toFixed(2))))}
                  className="rounded-md px-2 py-1 text-muted-foreground transition-colors hover:bg-secondary/60 hover:text-foreground"
                  aria-label="Zoom in"
                >
                  <Plus className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          </div>
          {selectedNode ? (
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => setSelectedNodeId(null)}
                className="inline-flex items-center gap-2 rounded-lg border border-border bg-background px-2.5 py-1.5 text-[10px] uppercase tracking-[0.16em] text-muted-foreground transition-colors hover:bg-secondary/60 hover:text-foreground"
              >
                <span className="font-mono">selected {shortText(nodeDisplayLabel(selectedNode), 42)}</span>
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          ) : null}
        </div>

        <div className="relative overflow-hidden">
          <div
            ref={graphViewportRef}
            className="relative h-[min(68vh,760px)] min-h-[540px] overflow-auto bg-card/20 bg-[radial-gradient(circle_at_1px_1px,hsl(var(--border))_1px,transparent_0)] [background-size:18px_18px]"
          >
            <div className="pointer-events-none sticky top-0 z-10 border-b border-border/60 bg-background/92 backdrop-blur-sm">
              <div
                className="relative ml-4"
                style={{
                  width: scaledGraphWidth,
                  height: columnHeaderHeight,
                }}
              >
                <div
                  className="absolute left-0 top-0 origin-top-left flex w-full justify-between px-8"
                  style={{
                    width: graph.graphWidth,
                    transform: `scale(${zoomLevel})`,
                    transformOrigin: 'top left',
                  }}
                >
                  {COLUMN_ORDER.map((column) => {
                    const count = graph.grouped.find((group) => group.column === column)?.nodes.length || 0;
                    return (
                      <div key={`sticky-${column}`} className="text-center" style={{ width: graph.nodeWidth }}>
                        <div className="font-mono text-[10px] font-semibold uppercase tracking-[0.18em] text-muted-foreground">
                          {COLUMN_LABELS[column]}
                        </div>
                        <div className="mt-1 text-[10px] text-muted-foreground">{count}</div>
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
            <div
              className="relative"
              style={{
                width: scaledGraphWidth + 32,
                height: scaledGraphHeight + 40,
              }}
            >
              <div
                className="absolute left-4 top-4 origin-top-left"
                style={{
                  width: graph.graphWidth,
                  height: graph.graphHeight,
                  transform: `scale(${zoomLevel})`,
                }}
              >
                <svg
                  width={graph.graphWidth}
                  height={graph.graphHeight}
                  viewBox={`0 0 ${graph.graphWidth} ${graph.graphHeight}`}
                  className="pointer-events-none absolute inset-0"
                  aria-hidden="true"
                >
                  {graph.visibleEdges.map((edge) => {
                    const source = graph.positions.get(edge.source);
                    const target = graph.positions.get(edge.target);
                    if (!source || !target) return null;

                    const isSelectedConnection =
                      selectedNodeId != null && (edge.source === selectedNodeId || edge.target === selectedNodeId);
                    const startX = source.x + graph.nodeWidth / 2 - 8;
                    const startY = source.y;
                    const endX = target.x - graph.nodeWidth / 2 + 8;
                    const endY = target.y;
                    const controlOffset = Math.max(44, Math.abs(endX - startX) * 0.42);
                    const path = `M ${startX} ${startY} C ${startX + controlOffset} ${startY}, ${endX - controlOffset} ${endY}, ${endX} ${endY}`;

                    return (
                      <g key={`${edge.source}-${edge.target}-${edge.label || ''}`}>
                        <path
                          d={path}
                          fill="none"
                          stroke="currentColor"
                          strokeWidth={isSelectedConnection ? 1.85 : 1.1}
                          className={cn(isSelectedConnection ? 'text-primary/60' : 'text-border/90')}
                        />
                        {edge.label ? (
                          <text
                            x={(startX + endX) / 2}
                            y={(startY + endY) / 2 - 6}
                            textAnchor="middle"
                            fontSize="10"
                            className="fill-muted-foreground"
                          >
                            {edge.label}
                          </text>
                        ) : null}
                      </g>
                    );
                  })}
                </svg>

                {graph.positioned.map((node) => {
                  const isSelected = node.id === selectedNodeId;
                  const bucket = statusBucket(node.status);
                  const nodeSubtitle = nodeDisplaySubtitle(node);
                  const displayLabel = nodeDisplayLabel(node);
                  return (
                    <button
                      key={node.id}
                      type="button"
                      onClick={() => setSelectedNodeId(node.id)}
                      className={cn(
                        'absolute min-h-[96px] -translate-x-1/2 -translate-y-1/2 rounded-lg border px-3 py-3 text-left transition-all',
                        nodeSurfaceClass(node.kind, isSelected),
                      )}
                      style={{ left: node.x, top: node.y, width: graph.nodeWidth }}
                    >
                      <div className="flex min-h-[72px] items-start gap-2.5">
                        <span className={cn('mt-1 h-2.5 w-2.5 shrink-0 rounded-full', nodeAccentClass(node.kind))} />
                        <div className="flex min-h-[72px] min-w-0 flex-1 flex-col">
                          <div className="flex items-start justify-between gap-2 text-[10px]">
                            <div className="min-w-0">
                              <div className="font-mono font-semibold uppercase tracking-[0.16em] text-muted-foreground">
                                {kindLabel(node.kind)}
                              </div>
                              {nodeSubtitle ? (
                                <div className="mt-1 truncate font-mono text-[10px] uppercase tracking-[0.14em] text-muted-foreground/80">
                                  {nodeSubtitle}
                                </div>
                              ) : null}
                            </div>
                            <span
                              className={cn(
                                'shrink-0 rounded-full border px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-[0.14em]',
                                statusBadgeClass(node.status),
                              )}
                            >
                              {bucket === 'neutral' ? node.status || 'recorded' : bucket}
                            </span>
                          </div>
                          <div className="mt-2 font-mono text-[12.5px] font-medium leading-[1.4] text-foreground [overflow-wrap:anywhere]">
                            {shortText(displayLabel, 44)}
                          </div>
                          <div className="mt-auto pt-2 text-[10px] text-muted-foreground">
                            {node.timestamp ? <span title={formatTimestamp(node.timestamp)}>{formatCompactTimestamp(node.timestamp)}</span> : null}
                          </div>
                        </div>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
          </div>

          <div className="pointer-events-none absolute bottom-3 right-3 z-20 flex max-w-[calc(100%-1.5rem)] flex-wrap items-center justify-end gap-x-3 gap-y-1 rounded-md border border-border bg-background/95 px-3 py-1.5 font-mono text-[10px] uppercase tracking-[0.14em] text-muted-foreground shadow-sm backdrop-blur-sm">
            <span>legend:</span>
            {[
              ['Adaptation', 'bg-primary'],
              ['Adapter pack', 'bg-sky-500'],
              ['Adapter', 'bg-orange-500'],
              ['Policy', 'bg-amber-500'],
              ['Runtime', 'bg-emerald-500'],
            ].map(([label, dotClass]) => (
              <span key={label} className="inline-flex items-center gap-1.5">
                <span className={cn('h-2 w-2 rounded-full', dotClass)} />
                <span>{label.toLowerCase()}</span>
              </span>
            ))}
          </div>

          {selectedNode ? (
            <div className="pointer-events-none absolute inset-y-0 right-0 z-30 flex w-full justify-end p-3 sm:p-4">
              <div className="pointer-events-auto flex max-h-full w-full max-w-[320px] min-h-0 flex-col overflow-hidden rounded-2xl border border-border bg-background/98 shadow-[0_24px_80px_hsl(var(--foreground)/0.18)] backdrop-blur-sm sm:max-w-[340px]">
                <div className="sticky top-0 z-10 border-b border-border/70 bg-background/98 px-4 py-3">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-[10px] font-semibold uppercase tracking-[0.18em] text-muted-foreground">
                          {kindLabel(selectedNode.kind)}
                        </span>
                        <span
                          className={cn(
                            'rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-[0.14em]',
                            healthBadgeClass(selectedNode.health),
                          )}
                        >
                          {selectedNode.health || 'neutral'}
                        </span>
                      </div>
                      <h3 className="mt-2 break-words font-mono text-[14px] font-semibold leading-5 text-foreground">
                        {nodeDisplayLabel(selectedNode)}
                      </h3>
                      <p className="mt-1 break-all font-mono text-[11px] leading-5 text-muted-foreground">
                        {selectedNode.id}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => setSelectedNodeId(null)}
                      className="rounded-lg border border-border bg-background p-2 text-muted-foreground transition-colors hover:bg-secondary/60 hover:text-foreground"
                      aria-label="Close details"
                    >
                      <X className="h-4 w-4" />
                    </button>
                  </div>
                </div>

                <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-4 py-4">
                  <div className="grid grid-cols-3 gap-2">
                    {[
                      ['Calls', selectedNodeTelemetry.calls],
                      ['Avg dur', selectedNodeTelemetry.averageDuration != null ? formatDuration(selectedNodeTelemetry.averageDuration) : '—'],
                      ['Errors', selectedNodeTelemetry.failures],
                    ].map(([label, value]) => (
                      <div key={label} className="rounded-lg border border-border bg-background px-3 py-2.5">
                        <div className="font-mono text-[10px] font-semibold uppercase tracking-[0.16em] text-muted-foreground">
                          {label}
                        </div>
                        <div className="mt-1.5 text-base font-semibold text-foreground">{value}</div>
                      </div>
                    ))}
                  </div>

                  <div className="space-y-2">
                    <div className="font-mono text-[10px] font-semibold uppercase tracking-[0.16em] text-muted-foreground">
                      Identity
                    </div>
                    <dl className="space-y-2 rounded-lg border border-border bg-background px-3 py-3 text-[12px]">
                      {[
                        ['column', COLUMN_LABELS[selectedNode.column] || selectedNode.column],
                        ['kind', kindLabel(selectedNode.kind)],
                        ['status', selectedNode.status || 'recorded'],
                        ['latest', selectedNodeTelemetry.latestTimestamp ? formatTimestamp(selectedNodeTelemetry.latestTimestamp) : '—'],
                      ].map(([key, value]) => (
                        <div key={key} className="grid grid-cols-[88px_minmax(0,1fr)] items-start gap-4">
                          <dt className="font-mono text-[10px] uppercase tracking-[0.16em] text-muted-foreground">{key}</dt>
                          <dd className="break-words leading-5 text-foreground">{value}</dd>
                        </div>
                      ))}
                    </dl>
                  </div>

                  <div className="space-y-2">
                    <div className="font-mono text-[10px] font-semibold uppercase tracking-[0.16em] text-muted-foreground">
                      Connections
                    </div>
                    <div className="space-y-3">
                      <div>
                        <div className="mb-1.5 text-[11px] text-muted-foreground">Upstream ({upstreamNodes.length})</div>
                        <div className="space-y-1.5">
                          {upstreamNodes.length > 0 ? (
                            upstreamNodes.map((node) => (
                              <button
                                key={node.id}
                                type="button"
                                onClick={() => setSelectedNodeId(node.id)}
                                className="grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-3 rounded-lg border border-border bg-background px-3 py-2 text-left transition-colors hover:bg-secondary/50"
                              >
                                <span className="min-w-0 truncate font-mono text-[12px] leading-5 text-foreground">{nodeDisplayLabel(node)}</span>
                                <span className="shrink-0 font-mono text-[10px] uppercase tracking-[0.14em] text-muted-foreground">
                                  {kindLabel(node.kind)}
                                </span>
                              </button>
                            ))
                          ) : (
                            <div className="rounded-lg border border-dashed border-border px-3 py-2 text-[11px] text-muted-foreground">
                              No upstream connections.
                            </div>
                          )}
                        </div>
                      </div>
                      <div>
                        <div className="mb-1.5 text-[11px] text-muted-foreground">Downstream ({downstreamNodes.length})</div>
                        <div className="space-y-1.5">
                          {downstreamNodes.length > 0 ? (
                            downstreamNodes.map((node) => (
                              <button
                                key={node.id}
                                type="button"
                                onClick={() => setSelectedNodeId(node.id)}
                                className="grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-3 rounded-lg border border-border bg-background px-3 py-2 text-left transition-colors hover:bg-secondary/50"
                              >
                                <span className="min-w-0 truncate font-mono text-[12px] leading-5 text-foreground">{nodeDisplayLabel(node)}</span>
                                <span className="shrink-0 font-mono text-[10px] uppercase tracking-[0.14em] text-muted-foreground">
                                  {kindLabel(node.kind)}
                                </span>
                              </button>
                            ))
                          ) : (
                            <div className="rounded-lg border border-dashed border-border px-3 py-2 text-[11px] text-muted-foreground">
                              No downstream connections.
                            </div>
                          )}
                        </div>
                      </div>
                    </div>
                  </div>

                  <div className="space-y-2">
                    <div className="font-mono text-[10px] font-semibold uppercase tracking-[0.16em] text-muted-foreground">
                      Metadata
                    </div>
                    <div className="space-y-2 rounded-lg border border-border bg-background px-3 py-3">
                      {Object.entries(selectedNode.meta || {})
                        .filter(([, value]) => value != null && value !== '')
                        .slice(0, 8)
                        .map(([key, value]) => (
                          <div key={key} className="grid grid-cols-[108px_minmax(0,1fr)] items-start gap-4 text-[12px]">
                            <div className="font-mono text-[10px] uppercase tracking-[0.16em] text-muted-foreground">{key}</div>
                            <div className="leading-5 text-foreground [overflow-wrap:anywhere]">{formatMetaValue(value)}</div>
                          </div>
                        ))}
                    </div>
                  </div>
                </div>
              </div>
            </div>
          ) : null}
        </div>
      </section>

      <section>
        <div className="flex flex-col gap-3 border-b border-border/70 px-4 py-3 sm:px-5">
          <div className="flex flex-wrap items-start gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-[10px] font-semibold uppercase tracking-[0.18em] text-muted-foreground">
                Recent adaptive events
              </span>
              <span className="text-[11px] text-muted-foreground">{filteredEvents.length} shown</span>
              <span className="text-[11px] text-destructive">{failureCount} failing</span>
            </div>
            <div className="ml-auto flex max-w-full flex-wrap items-center justify-end gap-2">
              <label className="flex min-w-[260px] items-center gap-2 rounded-lg border border-border bg-background px-3 py-1.5 text-[11px] text-muted-foreground">
                <Search className="h-3.5 w-3.5" />
                <input
                  value={eventQuery}
                  onChange={(event) => setEventQuery(event.target.value)}
                  placeholder="Filter by label or node"
                  className="w-full bg-transparent text-[11px] text-foreground outline-none placeholder:text-muted-foreground"
                />
              </label>
              <div className="flex flex-wrap gap-1.5">
                {STATUS_FILTERS.map((filter) => {
                  const count = eventStatusCounts[filter.key];
                  return (
                    <button
                      key={filter.key}
                      onClick={() => setEventFilter(filter.key)}
                      className={cn(
                        'rounded-lg border px-2 py-1 font-mono text-[10px] font-semibold uppercase tracking-[0.14em] transition-colors',
                        eventFilter === filter.key
                          ? 'border-primary/20 bg-primary/10 text-primary'
                          : 'border-border bg-background text-muted-foreground hover:text-foreground',
                      )}
                    >
                      {filter.label}
                      {filter.key === 'all' || count === 0 ? '' : ` ${count}`}
                    </button>
                  );
                })}
              </div>
            </div>
          </div>
        </div>

        {filteredEvents.length > 0 ? (
          <div className="overflow-x-auto">
            <div className="min-w-[860px]">
              <div className="grid grid-cols-[24px_minmax(0,1.9fr)_120px_96px_140px] gap-3 border-b border-border/70 px-4 py-2.5 sm:px-5">
                {['', 'event · node', 'status', 'duration', 'timestamp'].map((label) => (
                  <span
                    key={label || 'dot'}
                    className="font-mono text-[10px] font-semibold uppercase tracking-[0.18em] text-muted-foreground"
                  >
                    {label}
                  </span>
                ))}
              </div>
              <div className="divide-y divide-border/70">
                {filteredEvents.map((event) => {
                  const expanded = expandedEventId === event.id;
                  const relatedNode = event.related_node_id ? nodeMap.get(event.related_node_id) : null;
                  const failure = statusBucket(event.status) === 'failed';
                  const running = statusBucket(event.status) === 'running';
                  const queued = statusBucket(event.status) === 'queued';
                  return (
                    <div key={event.id}>
                      <button
                        type="button"
                        onClick={() => {
                          if (event.related_node_id && nodeMap.has(event.related_node_id)) {
                            setSelectedNodeId(event.related_node_id);
                          }
                          setExpandedEventId((current) => (current === event.id ? null : event.id));
                        }}
                        className="grid w-full grid-cols-[24px_minmax(0,1.9fr)_120px_96px_140px] items-start gap-3 px-4 py-3 text-left transition-colors hover:bg-secondary/20 sm:px-5"
                      >
                        <span
                          className={cn(
                            'mt-1.5 inline-flex h-2.5 w-2.5 rounded-full',
                            failure ? 'bg-destructive' : running ? 'bg-amber-500' : queued ? 'bg-primary' : 'bg-emerald-500',
                          )}
                        />
                        <div>
                          <span className="font-mono text-[12px] text-foreground">{event.title}</span>
                          <div className="mt-1 text-[10px] text-muted-foreground">
                            {event.kind.replace(/_/g, ' ')}
                            {relatedNode ? (
                              <>
                                {' · '}
                                <span className="font-mono text-foreground">{shortText(nodeDisplayLabel(relatedNode), 48)}</span>
                              </>
                            ) : null}
                            {event.severity ? <> · {event.severity}</> : null}
                          </div>
                        </div>
                        <span
                          className={cn(
                            'inline-flex rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-[0.14em]',
                            statusBadgeClass(event.status),
                          )}
                        >
                          {event.status || 'recorded'}
                        </span>
                        <span className="font-mono text-[11px] text-muted-foreground">{formatDuration(event.duration_ms)}</span>
                        <span className="font-mono text-[11px] text-muted-foreground" title={formatTimestamp(event.timestamp)}>
                          {formatCompactTimestamp(event.timestamp)}
                        </span>
                      </button>
                      {expanded && event.detail ? (
                        <div className="border-t border-border/60 bg-secondary/15 px-4 py-3 sm:px-5">
                          <div className="rounded-lg border border-border bg-background px-3 py-2.5 text-xs leading-5 text-muted-foreground">
                            {event.detail}
                          </div>
                        </div>
                      ) : null}
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        ) : (
          <div className="px-4 py-5 text-sm text-muted-foreground sm:px-5">
            No adaptive events match the current filter.
          </div>
        )}
      </section>
    </div>
  );
}
