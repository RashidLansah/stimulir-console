import React, { useState } from 'react';
import { cn } from '@/lib/utils';
import { Badge } from '@/components/ui/badge';
import { InvocationDetail } from './InvocationDetail';
import type { CapabilityInvocationRecord } from '@/lib/api/capabilities';
import { motion, AnimatePresence } from 'framer-motion';
import {
  ChevronDown,
  ChevronRight,
  Clock,
  Loader2,
  Zap,
} from 'lucide-react';

interface CapabilityTraceTableProps {
  invocations: CapabilityInvocationRecord[];
  loading: boolean;
  className?: string;
}

/** Group invocations by chain_id, preserving non-chained items individually. */
function groupByChain(
  invocations: CapabilityInvocationRecord[],
): { chainId: string | null; items: CapabilityInvocationRecord[] }[] {
  const chainMap = new Map<string, CapabilityInvocationRecord[]>();
  const singles: CapabilityInvocationRecord[] = [];

  for (const inv of invocations) {
    if (inv.chain_id) {
      const existing = chainMap.get(inv.chain_id) || [];
      existing.push(inv);
      chainMap.set(inv.chain_id, existing);
    } else {
      singles.push(inv);
    }
  }

  // Sort chain items by step_number
  for (const items of chainMap.values()) {
    items.sort((a, b) => a.step_number - b.step_number);
  }

  const groups: { chainId: string | null; items: CapabilityInvocationRecord[] }[] = [];

  // Interleave chains and singles based on newest created_at
  const chainEntries = Array.from(chainMap.entries()).map(([chainId, items]) => ({
    chainId,
    items,
    sortKey: new Date(items[0].created_at).getTime(),
  }));
  const singleEntries = singles.map((inv) => ({
    chainId: null as string | null,
    items: [inv],
    sortKey: new Date(inv.created_at).getTime(),
  }));

  const all = [...chainEntries, ...singleEntries];
  all.sort((a, b) => b.sortKey - a.sortKey);

  for (const entry of all) {
    groups.push({ chainId: entry.chainId, items: entry.items });
  }

  return groups;
}

function getStatusBadgeClasses(status: string): string {
  switch (status) {
    case 'completed':
      return 'bg-emerald-500/15 text-emerald-600 border-emerald-500/25';
    case 'failed':
      return 'bg-rose-500/15 text-rose-600 border-rose-500/25';
    case 'running':
    case 'in_progress':
      return 'bg-amber-500/15 text-amber-600 border-amber-500/25';
    case 'pending':
    case 'pending_confirmation':
      return 'bg-blue-500/15 text-blue-600 border-blue-500/25';
    case 'dismissed':
      return 'bg-slate-500/15 text-slate-500 border-slate-500/25';
    default:
      return 'bg-secondary text-muted-foreground border-border';
  }
}

function getKindBadgeClasses(capabilityKey: string): { label: string; classes: string } {
  // Infer kind from the key pattern
  if (capabilityKey.startsWith('list_') || capabilityKey.startsWith('get_') || capabilityKey.startsWith('search_')) {
    return { label: 'query', classes: 'bg-blue-500/15 text-blue-600 border-blue-500/25' };
  }
  if (
    capabilityKey.startsWith('show_') ||
    capabilityKey.startsWith('navigate_') ||
    capabilityKey.startsWith('open_') ||
    capabilityKey.startsWith('display_')
  ) {
    return { label: 'ui', classes: 'bg-violet-500/15 text-violet-600 border-violet-500/25' };
  }
  return { label: 'action', classes: 'bg-amber-500/15 text-amber-600 border-amber-500/25' };
}

function formatRelativeTime(dateStr: string): string {
  const now = Date.now();
  const then = new Date(dateStr).getTime();
  const diff = now - then;

  if (diff < 0) return 'just now';
  if (diff < 60_000) return `${Math.floor(diff / 1000)}s ago`;
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)}m ago`;
  if (diff < 86_400_000) return `${Math.floor(diff / 3_600_000)}h ago`;
  if (diff < 604_800_000) return `${Math.floor(diff / 86_400_000)}d ago`;
  return new Date(dateStr).toLocaleDateString();
}

function formatDuration(startStr: string, endStr: string | null): string {
  if (!endStr) return '-';
  const ms = new Date(endStr).getTime() - new Date(startStr).getTime();
  if (ms < 0) return '-';
  if (ms < 1000) return `${ms}ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)}s`;
  return `${(ms / 60_000).toFixed(1)}m`;
}

function InvocationRow({
  invocation,
  isChainChild,
  isExpanded,
  onToggle,
  chainSiblings,
  onNavigateToStep,
}: {
  invocation: CapabilityInvocationRecord;
  isChainChild: boolean;
  isExpanded: boolean;
  onToggle: () => void;
  chainSiblings: CapabilityInvocationRecord[];
  onNavigateToStep: (id: string) => void;
}) {
  const kindInfo = getKindBadgeClasses(invocation.capability_key);

  return (
    <div className={cn(isChainChild && 'ml-6 border-l-2 border-border')}>
      {/* Row header */}
      <div
        className={cn(
          'flex items-center gap-3 px-4 py-3 cursor-pointer transition-colors',
          'hover:bg-secondary/50',
          isExpanded && 'bg-secondary/30'
        )}
        onClick={onToggle}
      >
        {/* Expand toggle */}
        <div className="shrink-0">
          {isExpanded ? (
            <ChevronDown className="h-4 w-4 text-muted-foreground" />
          ) : (
            <ChevronRight className="h-4 w-4 text-muted-foreground" />
          )}
        </div>

        {/* Capability key + kind badge */}
        <div className="flex items-center gap-2 min-w-0 flex-1">
          <span className="font-medium text-sm truncate">
            {invocation.capability_key}
          </span>
          <Badge
            variant="outline"
            className={cn('text-[10px] px-1.5 py-0 capitalize shrink-0', kindInfo.classes)}
          >
            {kindInfo.label}
          </Badge>
        </div>

        {/* Status */}
        <Badge
          variant="outline"
          className={cn(
            'text-[10px] px-2 py-0.5 capitalize shrink-0',
            getStatusBadgeClasses(invocation.status)
          )}
        >
          {invocation.status === 'in_progress' ? 'running' : invocation.status}
        </Badge>

        {/* Chain ID (truncated) */}
        {invocation.chain_id && !isChainChild && (
          <span className="text-xs font-mono text-muted-foreground shrink-0">
            {invocation.chain_id.slice(0, 8)}
          </span>
        )}

        {/* Step number */}
        {isChainChild && (
          <span className="text-xs text-muted-foreground shrink-0">
            Step {invocation.step_number}
          </span>
        )}

        {/* Created at (relative) */}
        <div className="flex items-center gap-1 text-xs text-muted-foreground shrink-0">
          <Clock className="h-3 w-3" />
          <span>{formatRelativeTime(invocation.created_at)}</span>
        </div>

        {/* Duration */}
        <span className="text-xs text-muted-foreground shrink-0 w-14 text-right">
          {formatDuration(invocation.created_at, invocation.completed_at)}
        </span>
      </div>

      {/* Expanded detail */}
      <AnimatePresence>
        {isExpanded && (
          <motion.div
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.2 }}
            className="overflow-hidden"
          >
            <InvocationDetail
              invocation={invocation}
              chainSiblings={chainSiblings}
              onNavigateToStep={onNavigateToStep}
            />
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

export function CapabilityTraceTable({
  invocations,
  loading,
  className,
}: CapabilityTraceTableProps) {
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [expandedChains, setExpandedChains] = useState<Set<string>>(new Set());

  const groups = groupByChain(invocations);

  const handleToggle = (id: string) => {
    setExpandedId((prev) => (prev === id ? null : id));
  };

  const handleToggleChain = (chainId: string) => {
    setExpandedChains((prev) => {
      const next = new Set(prev);
      if (next.has(chainId)) {
        next.delete(chainId);
      } else {
        next.add(chainId);
      }
      return next;
    });
  };

  const handleNavigateToStep = (invocationId: string) => {
    setExpandedId(invocationId);
  };

  if (loading && invocations.length === 0) {
    return (
      <div className={cn('flex items-center justify-center py-20', className)}>
        <Loader2 className="h-8 w-8 animate-spin text-primary" />
      </div>
    );
  }

  if (invocations.length === 0) {
    return (
      <div className={cn('text-center py-12 text-muted-foreground', className)}>
        <Zap className="h-12 w-12 mx-auto mb-4 opacity-50" />
        <p>No capability invocations found</p>
      </div>
    );
  }

  return (
    <div className={cn('space-y-2', className)}>
      {/* Column headers */}
      <div className="flex items-center gap-3 px-4 py-2 text-xs text-muted-foreground font-medium border-b border-border">
        <div className="w-4" /> {/* toggle spacer */}
        <div className="flex-1">Capability</div>
        <div className="w-20 text-center">Status</div>
        <div className="w-16 text-center">Chain</div>
        <div className="w-20">Created</div>
        <div className="w-14 text-right">Duration</div>
      </div>

      {groups.map((group) => {
        const isChain = group.chainId !== null && group.items.length > 1;
        const chainExpanded = group.chainId ? expandedChains.has(group.chainId) : false;

        if (!isChain) {
          // Single invocation row
          const inv = group.items[0];
          return (
            <div
              key={inv.id}
              className="bg-card rounded-lg border border-border overflow-hidden"
            >
              <InvocationRow
                invocation={inv}
                isChainChild={false}
                isExpanded={expandedId === inv.id}
                onToggle={() => handleToggle(inv.id)}
                chainSiblings={[]}
                onNavigateToStep={handleNavigateToStep}
              />
            </div>
          );
        }

        // Chain group
        const firstStep = group.items[0];
        const lastStep = group.items[group.items.length - 1];
        const chainStatus = lastStep.status;

        return (
          <div
            key={group.chainId!}
            className="bg-card rounded-lg border border-border overflow-hidden"
          >
            {/* Chain header */}
            <div
              className="flex items-center gap-3 px-4 py-3 cursor-pointer hover:bg-secondary/50 transition-colors"
              onClick={() => handleToggleChain(group.chainId!)}
            >
              <div className="shrink-0">
                {chainExpanded ? (
                  <ChevronDown className="h-4 w-4 text-muted-foreground" />
                ) : (
                  <ChevronRight className="h-4 w-4 text-muted-foreground" />
                )}
              </div>

              <div className="flex items-center gap-2 flex-1 min-w-0">
                <span className="text-xs font-mono text-muted-foreground">
                  Chain {group.chainId!.slice(0, 8)}
                </span>
                <Badge
                  variant="outline"
                  className="text-[10px] px-1.5 py-0 bg-secondary text-muted-foreground border-border"
                >
                  {group.items.length} steps
                </Badge>
                <span className="text-sm font-medium truncate">
                  {firstStep.capability_key}
                  {group.items.length > 1 &&
                    firstStep.capability_key !== lastStep.capability_key &&
                    ` ... ${lastStep.capability_key}`}
                </span>
              </div>

              <Badge
                variant="outline"
                className={cn(
                  'text-[10px] px-2 py-0.5 capitalize shrink-0',
                  getStatusBadgeClasses(chainStatus)
                )}
              >
                {chainStatus}
              </Badge>

              <div className="flex items-center gap-1 text-xs text-muted-foreground shrink-0">
                <Clock className="h-3 w-3" />
                <span>{formatRelativeTime(firstStep.created_at)}</span>
              </div>

              <span className="text-xs text-muted-foreground shrink-0 w-14 text-right">
                {formatDuration(firstStep.created_at, lastStep.completed_at)}
              </span>
            </div>

            {/* Chain steps */}
            <AnimatePresence>
              {chainExpanded && (
                <motion.div
                  initial={{ height: 0, opacity: 0 }}
                  animate={{ height: 'auto', opacity: 1 }}
                  exit={{ height: 0, opacity: 0 }}
                  transition={{ duration: 0.2 }}
                  className="overflow-hidden border-t border-border"
                >
                  {group.items.map((inv) => (
                    <InvocationRow
                      key={inv.id}
                      invocation={inv}
                      isChainChild
                      isExpanded={expandedId === inv.id}
                      onToggle={() => handleToggle(inv.id)}
                      chainSiblings={group.items}
                      onNavigateToStep={handleNavigateToStep}
                    />
                  ))}
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        );
      })}
    </div>
  );
}
