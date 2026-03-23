import React, { useState, useEffect, useCallback, useRef } from 'react';
import { cn } from '@/lib/utils';
import { useToast } from '@/components/ui/toaster';
import { CapabilityTraceTable } from './CapabilityTraceTable';
import {
  capabilitiesApi,
  type CapabilityInvocationRecord,
} from '@/lib/api/capabilities';
import {
  Activity,
  RefreshCw,
  Search,
  Filter,
  X,
  ToggleLeft,
  ToggleRight,
} from 'lucide-react';

const STATUS_OPTIONS = ['all', 'pending', 'pending_confirmation', 'running', 'completed', 'failed', 'dismissed'] as const;
const PAGE_SIZE_OPTIONS = [25, 50, 100, 200] as const;

export function CapabilityTracesViewer() {
  const [invocations, setInvocations] = useState<CapabilityInvocationRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [keyFilter, setKeyFilter] = useState('');
  const [pageSize, setPageSize] = useState<number>(50);
  const [offset, setOffset] = useState(0);
  const [autoRefresh, setAutoRefresh] = useState(false);
  const refreshTimer = useRef<ReturnType<typeof setInterval> | null>(null);
  const { addToast } = useToast();

  const fetchInvocations = useCallback(async () => {
    try {
      setLoading(true);
      const params: Record<string, any> = {
        limit: pageSize,
        offset,
      };
      if (statusFilter !== 'all') {
        params.status = statusFilter;
      }
      if (keyFilter.trim()) {
        params.capability_key = keyFilter.trim();
      }
      const data = await capabilitiesApi.listInvocations(params);
      setInvocations(data.invocations || []);
      setTotal(data.total || 0);
    } catch (error) {
      console.error('Failed to fetch capability invocations:', error);
      addToast('Failed to load capability invocations', 'error');
    } finally {
      setLoading(false);
    }
  }, [pageSize, offset, statusFilter, keyFilter, addToast]);

  // Reset offset when filters change
  useEffect(() => {
    setOffset(0);
  }, [statusFilter, keyFilter, pageSize]);

  useEffect(() => {
    fetchInvocations();
  }, [fetchInvocations]);

  // Auto-refresh polling
  useEffect(() => {
    if (autoRefresh) {
      refreshTimer.current = setInterval(fetchInvocations, 5000);
    }
    return () => {
      if (refreshTimer.current) {
        clearInterval(refreshTimer.current);
        refreshTimer.current = null;
      }
    };
  }, [autoRefresh, fetchInvocations]);

  // Stats computed from current page
  const stats = {
    total,
    pending: invocations.filter((i) => i.status === 'pending' || i.status === 'pending_confirmation').length,
    running: invocations.filter((i) => i.status === 'running' || i.status === 'in_progress').length,
    completed: invocations.filter((i) => i.status === 'completed').length,
    failed: invocations.filter((i) => i.status === 'failed').length,
    dismissed: invocations.filter((i) => i.status === 'dismissed').length,
    chains: new Set(invocations.filter((i) => i.chain_id).map((i) => i.chain_id)).size,
  };

  const currentPage = Math.floor(offset / pageSize) + 1;
  const totalPages = Math.ceil(total / pageSize);

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-xl font-semibold flex items-center gap-2">
            <Activity className="h-5 w-5 text-primary" />
            Capability Invocations
          </h2>
          <p className="text-sm text-muted-foreground mt-1">
            Browse and inspect capability execution traces, chains, and results
          </p>
        </div>
        <div className="flex items-center gap-3">
          {/* Auto-refresh toggle */}
          <button
            onClick={() => setAutoRefresh(!autoRefresh)}
            className={cn(
              'flex items-center gap-2 px-3 py-2 text-sm rounded-lg transition-colors',
              autoRefresh
                ? 'bg-emerald-500/15 text-emerald-600 border border-emerald-500/25'
                : 'bg-secondary text-muted-foreground hover:bg-secondary/80'
            )}
            title={autoRefresh ? 'Auto-refresh ON (5s)' : 'Auto-refresh OFF'}
          >
            {autoRefresh ? (
              <ToggleRight className="h-4 w-4" />
            ) : (
              <ToggleLeft className="h-4 w-4" />
            )}
            <span>Auto</span>
          </button>

          <button
            onClick={fetchInvocations}
            disabled={loading}
            className={cn(
              'flex items-center gap-2 px-4 py-2 bg-secondary hover:bg-secondary/80 rounded-lg transition-colors',
              loading && 'opacity-50 cursor-not-allowed'
            )}
          >
            <RefreshCw className={cn('h-4 w-4', loading && 'animate-spin')} />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      {/* Stats */}
      <div className="grid grid-cols-7 gap-3">
        <div className="bg-card rounded-lg p-3 border border-border">
          <div className="text-2xl font-bold">{stats.total}</div>
          <div className="text-xs text-muted-foreground">Total</div>
        </div>
        <div className="bg-card rounded-lg p-3 border border-border">
          <div className="text-2xl font-bold text-blue-500">{stats.pending}</div>
          <div className="text-xs text-muted-foreground">Pending</div>
        </div>
        <div className="bg-card rounded-lg p-3 border border-border">
          <div className="text-2xl font-bold text-amber-500">{stats.running}</div>
          <div className="text-xs text-muted-foreground">Running</div>
        </div>
        <div className="bg-card rounded-lg p-3 border border-border">
          <div className="text-2xl font-bold text-emerald-500">{stats.completed}</div>
          <div className="text-xs text-muted-foreground">Completed</div>
        </div>
        <div className="bg-card rounded-lg p-3 border border-border">
          <div className="text-2xl font-bold text-rose-500">{stats.failed}</div>
          <div className="text-xs text-muted-foreground">Failed</div>
        </div>
        <div className="bg-card rounded-lg p-3 border border-border">
          <div className="text-2xl font-bold text-slate-500">{stats.dismissed}</div>
          <div className="text-xs text-muted-foreground">Dismissed</div>
        </div>
        <div className="bg-card rounded-lg p-3 border border-border">
          <div className="text-2xl font-bold">{stats.chains}</div>
          <div className="text-xs text-muted-foreground">Chains</div>
        </div>
      </div>

      {/* Filters */}
      <div className="flex items-center gap-4 flex-wrap">
        {/* Capability key search */}
        <div className="relative flex-1 max-w-md">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
          <input
            type="text"
            placeholder="Filter by capability key..."
            value={keyFilter}
            onChange={(e) => setKeyFilter(e.target.value)}
            className="w-full pl-10 pr-8 py-2 bg-secondary rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary"
          />
          {keyFilter && (
            <button
              onClick={() => setKeyFilter('')}
              className="absolute right-2 top-1/2 -translate-y-1/2 p-1 rounded hover:bg-secondary/80 transition-colors"
            >
              <X className="h-3 w-3 text-muted-foreground" />
            </button>
          )}
        </div>

        {/* Status filter pills */}
        <div className="flex items-center gap-1.5">
          <Filter className="h-4 w-4 text-muted-foreground mr-1" />
          {STATUS_OPTIONS.map((status) => (
            <button
              key={status}
              onClick={() => setStatusFilter(status)}
              className={cn(
                'px-3 py-1.5 text-xs rounded-lg transition-colors capitalize',
                statusFilter === status
                  ? status === 'all'
                    ? 'bg-primary text-primary-foreground'
                    : status === 'completed'
                    ? 'bg-emerald-500/15 text-emerald-600 ring-1 ring-emerald-500/25'
                    : status === 'failed'
                    ? 'bg-rose-500/15 text-rose-600 ring-1 ring-rose-500/25'
                    : status === 'running'
                    ? 'bg-amber-500/15 text-amber-600 ring-1 ring-amber-500/25'
                    : status === 'pending' || status === 'pending_confirmation'
                    ? 'bg-blue-500/15 text-blue-600 ring-1 ring-blue-500/25'
                    : status === 'dismissed'
                    ? 'bg-slate-500/15 text-slate-500 ring-1 ring-slate-500/25'
                    : 'bg-primary text-primary-foreground'
                  : 'bg-secondary hover:bg-secondary/80 text-muted-foreground'
              )}
            >
              {status === 'pending_confirmation' ? 'confirming' : status}
            </button>
          ))}
        </div>

        {/* Page size */}
        <select
          value={pageSize}
          onChange={(e) => setPageSize(Number(e.target.value))}
          className="px-3 py-2 bg-secondary rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary"
        >
          {PAGE_SIZE_OPTIONS.map((size) => (
            <option key={size} value={size}>
              {size} per page
            </option>
          ))}
        </select>
      </div>

      {/* Table */}
      <CapabilityTraceTable
        invocations={invocations}
        loading={loading}
      />

      {/* Pagination */}
      {totalPages > 1 && (
        <div className="flex items-center justify-between pt-2">
          <span className="text-sm text-muted-foreground">
            Showing {offset + 1}-{Math.min(offset + pageSize, total)} of {total} invocations
          </span>
          <div className="flex items-center gap-2">
            <button
              disabled={offset === 0}
              onClick={() => setOffset(Math.max(0, offset - pageSize))}
              className={cn(
                'px-3 py-1.5 text-sm rounded-lg transition-colors',
                offset === 0
                  ? 'bg-secondary/30 text-muted-foreground cursor-not-allowed'
                  : 'bg-secondary hover:bg-secondary/80 text-foreground'
              )}
            >
              Previous
            </button>
            <span className="text-sm text-muted-foreground px-2">
              Page {currentPage} of {totalPages}
            </span>
            <button
              disabled={offset + pageSize >= total}
              onClick={() => setOffset(offset + pageSize)}
              className={cn(
                'px-3 py-1.5 text-sm rounded-lg transition-colors',
                offset + pageSize >= total
                  ? 'bg-secondary/30 text-muted-foreground cursor-not-allowed'
                  : 'bg-secondary hover:bg-secondary/80 text-foreground'
              )}
            >
              Next
            </button>
          </div>
        </div>
      )}

      {/* Backend endpoint note */}
      <div className="text-center py-4">
        <p className="text-xs text-muted-foreground/60">
          Data source: GET /api/v1/admin/capability-invocations (admin list endpoint required)
        </p>
      </div>
    </div>
  );
}
