import { Table2 } from 'lucide-react';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { cn } from '@/lib/utils';

export type UsageMode = 'mi' | 'byok' | 'byoc';
export type UsageStatus = 'success' | 'failed' | 'rate_limited' | 'timeout' | 'blocked';

export interface UsageRow {
  id?: string;
  ts: string;
  provider: string;
  model: string;
  mode: UsageMode;
  tokens_in: number;
  tokens_out: number;
  latency_ms: number;
  cost_gbp: number;
  status: UsageStatus;
}

export interface UsageTableProps {
  title?: string;
  description?: string;
  rows: UsageRow[];
  className?: string;
}

function modeBadgeClass(mode: UsageMode): string {
  if (mode === 'mi') return 'bg-primary/10 text-primary';
  if (mode === 'byok') return 'bg-secondary text-secondary-foreground';
  return 'bg-muted text-muted-foreground';
}

function statusBadgeClass(status: UsageStatus): string {
  if (status === 'success') return 'bg-primary/10 text-primary';
  if (status === 'failed' || status === 'blocked') return 'bg-destructive/10 text-destructive';
  if (status === 'rate_limited' || status === 'timeout') return 'bg-secondary text-secondary-foreground';
  return 'bg-muted text-muted-foreground';
}

function formatTimestamp(value: string): string {
  if (!value) return '--';
  const dt = new Date(value);
  if (Number.isNaN(dt.getTime())) return value;
  return dt.toLocaleString();
}

function formatNumber(n: number): string {
  if (!Number.isFinite(n)) return '--';
  return n.toLocaleString();
}

function formatLatency(ms: number): string {
  if (!Number.isFinite(ms)) return '--';
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(2)} s`;
}

function formatCost(n: number): string {
  if (!Number.isFinite(n)) return '--';
  return `£${n.toFixed(4)}`;
}

export function UsageTable({
  title = 'Usage events',
  description = 'Per-request telemetry posted by the HybrIE SDK callback.',
  rows,
  className,
}: UsageTableProps) {
  return (
    <Card className={cn('border-border bg-card text-card-foreground', className)}>
      <CardHeader className="flex flex-row items-start gap-3 space-y-0 p-4">
        <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <Table2 className="h-4 w-4" />
        </div>
        <div className="min-w-0 flex-1">
          <CardTitle className="text-base font-semibold leading-tight">{title}</CardTitle>
          {description ? (
            <CardDescription className="text-xs text-muted-foreground">{description}</CardDescription>
          ) : null}
        </div>
      </CardHeader>
      <CardContent className="p-0">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-border bg-muted/40 text-[11px] uppercase tracking-wide text-muted-foreground">
              <tr>
                <th className="px-4 py-2 font-medium">Time</th>
                <th className="px-4 py-2 font-medium">Provider</th>
                <th className="px-4 py-2 font-medium">Model</th>
                <th className="px-4 py-2 font-medium">Mode</th>
                <th className="px-4 py-2 text-right font-medium">Tokens in</th>
                <th className="px-4 py-2 text-right font-medium">Tokens out</th>
                <th className="px-4 py-2 text-right font-medium">Latency</th>
                <th className="px-4 py-2 text-right font-medium">Cost</th>
                <th className="px-4 py-2 font-medium">Status</th>
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 ? (
                <tr>
                  <td colSpan={9} className="px-4 py-6 text-center text-xs text-muted-foreground">
                    No usage events in this window.
                  </td>
                </tr>
              ) : null}
              {rows.map((row, idx) => (
                <tr key={row.id || `${row.ts}:${idx}`} className="border-b border-border last:border-0">
                  <td className="px-4 py-2 text-xs text-muted-foreground">{formatTimestamp(row.ts)}</td>
                  <td className="px-4 py-2 text-xs text-foreground">{row.provider}</td>
                  <td className="px-4 py-2 font-mono text-xs text-foreground">{row.model}</td>
                  <td className="px-4 py-2">
                    <span className={cn('rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase', modeBadgeClass(row.mode))}>
                      {row.mode}
                    </span>
                  </td>
                  <td className="px-4 py-2 text-right font-mono text-xs">{formatNumber(row.tokens_in)}</td>
                  <td className="px-4 py-2 text-right font-mono text-xs">{formatNumber(row.tokens_out)}</td>
                  <td className="px-4 py-2 text-right font-mono text-xs">{formatLatency(row.latency_ms)}</td>
                  <td className="px-4 py-2 text-right font-mono text-xs">{formatCost(row.cost_gbp)}</td>
                  <td className="px-4 py-2">
                    <span className={cn('rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase', statusBadgeClass(row.status))}>
                      {row.status.replace('_', ' ')}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {import.meta.env.DEV ? (
          <pre className="m-4 max-h-48 overflow-auto rounded-md border border-dashed border-border bg-muted/30 p-2 text-[10px] text-muted-foreground">
            {JSON.stringify({ title, description, rows }, null, 2)}
          </pre>
        ) : null}
      </CardContent>
    </Card>
  );
}
