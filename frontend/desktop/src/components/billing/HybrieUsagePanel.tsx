import { useMemo } from 'react';
import {
  AlertCircle,
  BarChart3,
  Cpu,
  ExternalLink,
  Gauge,
  Loader2,
  ReceiptText,
  Workflow,
} from 'lucide-react';
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { DeploymentModesOverview } from '@/components/ext-apps/engineering-compute';
import { cn } from '@/lib/utils';
import { useBusiness } from '@/lib/business-context';
import { useBillingPortal } from '@/lib/hooks/use-billing-portal';
import type {
  HybrieInferenceMode,
  HybrieSnapshot,
  HybrieSnapshotByModeRow,
  HybrieSnapshotByProviderRow,
  HybrieSnapshotDailyPoint,
  HybrieUsageMode,
} from '@/lib/api/billing';

// Format helpers — colocated per spec (small, single-purpose).

export function formatPenceAsGBP(pence: number): string {
  if (!Number.isFinite(pence)) return '£0.00';
  return `£${(pence / 100).toFixed(2)}`;
}

function formatNumber(value: number): string {
  if (!Number.isFinite(value)) return '0';
  return value.toLocaleString();
}

const INFERENCE_MODE_LABEL: Record<HybrieInferenceMode, string> = {
  byo_keys: 'BYOK',
  byo_cloud: 'BYOC',
  hybrie_cloud: 'Hybrie cloud',
};

// Mode labels surface inside KPI tiles (Active mode) AND the "By mode"
// breakdown table. The previous "Managed Inference (MI)" string is fine
// in the table cell but overran the 4-up KPI tile at tablet widths.
// Drop the parenthetical abbreviation — "Managed Inference" alone is
// the recognised product name everywhere else in the codebase.
const USAGE_MODE_LABEL: Record<HybrieUsageMode, string> = {
  mi: 'Managed Inference',
  byok: 'BYOK',
  byoc: 'BYOC',
};

interface HybrieUsagePanelProps {
  snapshot: HybrieSnapshot | null;
  loading: boolean;
  error?: string;
  className?: string;
  showDeploymentModes?: boolean;
}

function ManageBillingButton({ businessProfileId }: { businessProfileId?: string }) {
  const { openPortal, opening } = useBillingPortal(businessProfileId);
  return (
    <button
      type="button"
      onClick={() => void openPortal()}
      disabled={opening}
      aria-label="Manage billing"
      title="Open the Autumn customer billing portal in a new tab"
      className={cn(
        'inline-flex shrink-0 items-center gap-2 rounded-lg border border-border bg-background px-3 py-1.5 text-xs font-medium text-foreground transition-colors',
        'hover:bg-secondary/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1',
        'disabled:cursor-not-allowed disabled:opacity-60',
      )}
    >
      {opening ? (
        <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
      ) : (
        <ExternalLink className="h-4 w-4" aria-hidden="true" />
      )}
      <span>{opening ? 'Opening…' : 'Manage billing'}</span>
    </button>
  );
}

function KpiTile({
  icon: Icon,
  label,
  value,
  hint,
}: {
  icon: typeof Cpu;
  label: string;
  value: string;
  hint?: string;
}) {
  // KPI tiles share a 4-up grid; long values like "Managed Inference"
  // would otherwise overrun the tile on tablet widths. Two safeguards:
  //   1. Adaptive font-size — pick a smaller class when the value is
  //      visibly word-shaped (has spaces) so multi-word labels still
  //      get a confident visual weight without bleeding the box.
  //   2. ``break-words`` lets long single-word values wrap onto two
  //      lines instead of stretching the tile width.
  const isLongValue = value.length > 12 || value.includes(' ');
  const valueClass = isLongValue ? 'text-lg' : 'text-2xl';
  return (
    <div className="rounded-xl border border-border bg-card p-4">
      <div className="flex items-center gap-2 text-[11px] uppercase tracking-wide text-muted-foreground">
        <Icon className="h-3.5 w-3.5" />
        <span>{label}</span>
      </div>
      <div
        className={cn(
          'mt-2 font-semibold leading-tight text-foreground break-words',
          valueClass,
        )}
      >
        {value}
      </div>
      {hint ? <div className="mt-1 text-[11px] text-muted-foreground">{hint}</div> : null}
    </div>
  );
}

function QuotaBar({
  pct,
  used,
  quota,
}: {
  pct: number;
  used: number;
  quota: number;
}) {
  // `pct` is already 0–100 from the backend, do not divide again. Clamp for safety.
  const clamped = Math.max(0, Math.min(100, pct));
  const barClass =
    clamped >= 95
      ? 'bg-destructive'
      : clamped >= 80
        ? 'bg-amber-500'
        : 'bg-primary';

  return (
    <div className="rounded-xl border border-border bg-card p-4">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-sm font-medium text-foreground">
          <Gauge className="h-4 w-4 text-muted-foreground" />
          Monthly request quota
        </div>
        <div className="text-xs text-muted-foreground">
          {formatNumber(used)} / {formatNumber(quota)} requests · {clamped.toFixed(1)}%
        </div>
      </div>
      <div
        className="mt-3 h-2 w-full overflow-hidden rounded-full bg-muted"
        role="progressbar"
        aria-valuenow={Math.round(clamped)}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label="Monthly request quota used"
      >
        <div
          className={cn('h-full rounded-full transition-all', barClass)}
          style={{ width: `${clamped}%` }}
        />
      </div>
    </div>
  );
}

function ByModeTable({ rows }: { rows: HybrieSnapshotByModeRow[] }) {
  return (
    <Card className="border-border">
      <CardHeader className="p-4 pb-2">
        <CardTitle className="text-sm font-semibold">By mode</CardTitle>
        <CardDescription className="text-xs text-muted-foreground">
          Spend and traffic split by inference routing mode.
        </CardDescription>
      </CardHeader>
      <CardContent className="p-0">
        {rows.length === 0 ? (
          <div className="px-4 pb-4 text-xs text-muted-foreground">No inference activity yet this month.</div>
        ) : (
          <div className="overflow-hidden">
            <div className="grid grid-cols-[1.4fr_1fr_1fr] gap-2 border-b border-border bg-secondary/30 px-4 py-2 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
              <div>Mode</div>
              <div className="text-right">Requests</div>
              <div className="text-right">Cost</div>
            </div>
            {rows.map((row) => (
              <div
                key={row.mode}
                className="grid grid-cols-[1.4fr_1fr_1fr] gap-2 border-b border-border/70 px-4 py-2 text-xs last:border-b-0"
              >
                <div className="font-medium text-foreground">{USAGE_MODE_LABEL[row.mode] ?? row.mode}</div>
                <div className="text-right text-foreground">{formatNumber(row.requests)}</div>
                <div className="text-right text-foreground">{formatPenceAsGBP(row.cost_pence)}</div>
              </div>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function ByProviderTable({ rows }: { rows: HybrieSnapshotByProviderRow[] }) {
  return (
    <Card className="border-border">
      <CardHeader className="p-4 pb-2">
        <CardTitle className="text-sm font-semibold">By provider</CardTitle>
        <CardDescription className="text-xs text-muted-foreground">
          Spend and traffic per upstream LLM vendor.
        </CardDescription>
      </CardHeader>
      <CardContent className="p-0">
        {rows.length === 0 ? (
          <div className="px-4 pb-4 text-xs text-muted-foreground">No provider-attributed events yet this month.</div>
        ) : (
          <div className="overflow-hidden">
            <div className="grid grid-cols-[1.4fr_1fr_1fr] gap-2 border-b border-border bg-secondary/30 px-4 py-2 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
              <div>Provider</div>
              <div className="text-right">Requests</div>
              <div className="text-right">Cost</div>
            </div>
            {rows.map((row) => (
              <div
                key={row.provider}
                className="grid grid-cols-[1.4fr_1fr_1fr] gap-2 border-b border-border/70 px-4 py-2 text-xs last:border-b-0"
              >
                <div className="font-medium text-foreground">{row.provider || '—'}</div>
                <div className="text-right text-foreground">{formatNumber(row.requests)}</div>
                <div className="text-right text-foreground">{formatPenceAsGBP(row.cost_pence)}</div>
              </div>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

// "Usage over time" — daily MTD spend area chart.
//
// Data shape: ``daily: [{date: 'YYYY-MM-DD', cost_pence, requests, ...}]``
// from the snapshot. Backend omits zero-usage days; we fill them client-side
// so the area chart shows a continuous timeline (otherwise a single
// non-zero point would draw nothing).
//
// Two stacked y-series: spend (£) primary, requests secondary on a hidden
// axis (rendered as faint outline so the eye picks up volume + cost
// together). When `daily` is empty (no usage yet) we render the same
// empty-state shell as before for layout consistency.
function fillZeroGaps(
  points: HybrieSnapshotDailyPoint[] | undefined | null,
  periodStart: string,
  periodEnd: string,
): HybrieSnapshotDailyPoint[] {
  // Defensive against snapshots that predate the `mtd.daily` field (older
  // backend versions or test fixtures built before P1). Without this guard
  // the for-of below throws ``TypeError: points is not iterable``.
  const safePoints: HybrieSnapshotDailyPoint[] = Array.isArray(points)
    ? points
    : [];

  // Build a lookup keyed by ISO date.
  const byDate = new Map<string, HybrieSnapshotDailyPoint>();
  for (const point of safePoints) byDate.set(point.date, point);

  // Iterate from periodStart up to (but not including) periodEnd.
  // The backend stores period_end as the start of the next month, so
  // `< end` covers the full current month inclusive of its last day.
  const start = new Date(periodStart);
  const end = new Date(periodEnd);
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) {
    return safePoints; // Defensive — fall back to sparse points.
  }

  // Today as a hard cap. Don't render future zero-points (looks weird in
  // an area chart and the customer wonders why a flat line extends past
  // "today").
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const cap = end.getTime() < today.getTime() ? end : today;

  const filled: HybrieSnapshotDailyPoint[] = [];
  const cursor = new Date(start);
  while (cursor <= cap) {
    const iso = cursor.toISOString().slice(0, 10);
    filled.push(
      byDate.get(iso) ?? {
        date: iso,
        requests: 0,
        input_tokens: 0,
        output_tokens: 0,
        cost_pence: 0,
      },
    );
    cursor.setDate(cursor.getDate() + 1);
  }
  return filled;
}

function UsageChartCard({
  daily,
  periodStart,
  periodEnd,
}: {
  daily: HybrieSnapshotDailyPoint[];
  periodStart: string;
  periodEnd: string;
}) {
  const series = useMemo(
    () => fillZeroGaps(daily, periodStart, periodEnd),
    [daily, periodStart, periodEnd],
  );

  const hasUsage = series.some((p) => p.cost_pence > 0 || p.requests > 0);

  // Format the date tick — "May 21" rather than the full ISO so a 30-day
  // axis isn't a wall of numbers.
  const formatTick = (iso: string): string => {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleDateString(undefined, { month: 'short', day: '2-digit' });
  };

  return (
    <Card className="border-border bg-card text-card-foreground">
      <CardHeader className="flex flex-row items-start gap-3 space-y-0 p-4">
        <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <BarChart3 className="h-4 w-4" />
        </div>
        <div className="min-w-0 flex-1">
          <CardTitle className="text-base font-semibold leading-tight">Usage over time</CardTitle>
          <CardDescription className="text-xs text-muted-foreground">
            Daily MTD spend across {series.length} days.
          </CardDescription>
        </div>
      </CardHeader>
      <CardContent className="p-4 pt-0">
        {hasUsage ? (
          <div className="h-56 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={series} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
                <defs>
                  <linearGradient id="hybrie-cost-fill" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="hsl(var(--primary))" stopOpacity={0.35} />
                    <stop offset="100%" stopColor="hsl(var(--primary))" stopOpacity={0.02} />
                  </linearGradient>
                </defs>
                <CartesianGrid stroke="hsl(var(--border))" strokeDasharray="3 3" vertical={false} />
                <XAxis
                  dataKey="date"
                  tickFormatter={formatTick}
                  tick={{ fontSize: 11, fill: 'hsl(var(--muted-foreground))' }}
                  tickLine={false}
                  axisLine={{ stroke: 'hsl(var(--border))' }}
                  // Skip every other tick on long ranges so labels don't overlap.
                  interval={series.length > 14 ? Math.floor(series.length / 8) : 0}
                />
                <YAxis
                  tickFormatter={(pence: number) => `£${(pence / 100).toFixed(2)}`}
                  tick={{ fontSize: 11, fill: 'hsl(var(--muted-foreground))' }}
                  tickLine={false}
                  axisLine={false}
                  width={56}
                />
                <Tooltip
                  // Custom shape mirrors the rest of the billing surface —
                  // dark card on hover, primary color for the headline value.
                  // Recharts v3 typings expect very loose `unknown`-shaped
                  // formatter args; we narrow inline rather than fight the
                  // generic. The runtime values are always {cost_pence: number}
                  // because that's the only dataKey we wire on the Area.
                  cursor={{ stroke: 'hsl(var(--primary))', strokeOpacity: 0.2 }}
                  contentStyle={{
                    backgroundColor: 'hsl(var(--card))',
                    border: '1px solid hsl(var(--border))',
                    borderRadius: 8,
                    fontSize: 12,
                  }}
                  formatter={(value: unknown, name: unknown): [string, string] => {
                    const numeric = typeof value === 'number' ? value : Number(value);
                    const key = typeof name === 'string' ? name : '';
                    if (key === 'cost_pence') {
                      return [
                        `£${Number.isFinite(numeric) ? (numeric / 100).toFixed(2) : '0.00'}`,
                        'Spend',
                      ];
                    }
                    return [Number.isFinite(numeric) ? numeric.toLocaleString() : '0', 'Requests'];
                  }}
                  labelFormatter={(label: unknown) =>
                    formatTick(typeof label === 'string' ? label : String(label ?? ''))
                  }
                />
                <Area
                  type="monotone"
                  dataKey="cost_pence"
                  stroke="hsl(var(--primary))"
                  strokeWidth={2}
                  fill="url(#hybrie-cost-fill)"
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        ) : (
          <div className="flex h-48 w-full items-center justify-center rounded-lg border border-dashed border-border bg-muted/30 text-xs text-muted-foreground">
            No usage recorded yet for this period.
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export function HybrieUsagePanel({
  snapshot,
  loading,
  error,
  className,
  showDeploymentModes = true,
}: HybrieUsagePanelProps) {
  const mtd = snapshot?.mtd ?? null;
  const license = snapshot?.license ?? null;
  const { activeProfile } = useBusiness();
  const activeProfileId = activeProfile?.id;

  // Adapter coverage — dominant MI tier headline + secondary mix sub-line.
  //
  // Backend computes the percentages from `usage_events` filtered to
  // `mode='mi'`. When there's MI traffic, we headline the dominant tier
  // with its share (e.g. "Mid 87%") and show the rest as a hint
  // ("small 8% · large 5%"). When there's no MI traffic, we fall back
  // to "—" with a clear hint about what unlocks the value.
  const adapterCoverage = mtd?.adapter_coverage ?? null;

  const adapterCoverageDisplay = useMemo(() => {
    if (!adapterCoverage || adapterCoverage.total_mi_requests === 0) return '—';
    const dominant = adapterCoverage.dominant_tier;
    if (!dominant) return '—';
    const pct =
      dominant === 'small'
        ? adapterCoverage.small_pct
        : dominant === 'mid'
        ? adapterCoverage.mid_pct
        : dominant === 'large'
        ? adapterCoverage.large_pct
        : adapterCoverage.vision_pct;
    const label = dominant === 'mid' ? 'Mid' : dominant.charAt(0).toUpperCase() + dominant.slice(1);
    return `${label} ${pct.toFixed(0)}%`;
  }, [adapterCoverage]);

  const adapterCoverageHint = useMemo(() => {
    if (!adapterCoverage || adapterCoverage.total_mi_requests === 0) {
      return 'Recorded once the workspace makes MI requests';
    }
    const others: string[] = [];
    if (adapterCoverage.dominant_tier !== 'small' && adapterCoverage.small_pct > 0) {
      others.push(`small ${adapterCoverage.small_pct.toFixed(0)}%`);
    }
    if (adapterCoverage.dominant_tier !== 'mid' && adapterCoverage.mid_pct > 0) {
      others.push(`mid ${adapterCoverage.mid_pct.toFixed(0)}%`);
    }
    if (adapterCoverage.dominant_tier !== 'large' && adapterCoverage.large_pct > 0) {
      others.push(`large ${adapterCoverage.large_pct.toFixed(0)}%`);
    }
    if (adapterCoverage.dominant_tier !== 'vision' && adapterCoverage.vision_pct > 0) {
      others.push(`vision ${adapterCoverage.vision_pct.toFixed(0)}%`);
    }
    if (others.length === 0) {
      // Single-tier coverage — show the total request count instead.
      return `${adapterCoverage.total_mi_requests.toLocaleString()} MI requests`;
    }
    return others.join(' · ');
  }, [adapterCoverage]);

  // Active mode — prefer the License's explicit `inference_mode` when one
  // is provisioned. When the workspace has no License row yet (common in
  // dev before the Autumn webhook has minted one), but DOES have MI usage,
  // surface "Managed Inference (inferred)" so the operator sees the active
  // route the system is billing on. Falls back to "—" only when nothing
  // is configured AND nothing has been used.
  const activeModeDisplay = useMemo(() => {
    if (license) {
      return INFERENCE_MODE_LABEL[license.inference_mode] ?? license.inference_mode;
    }
    if (!mtd) return '—';
    const dominantUsageMode = mtd.by_mode.reduce<HybrieSnapshotByModeRow | null>(
      (acc, row) => (acc === null || row.requests > acc.requests ? row : acc),
      null,
    );
    if (dominantUsageMode && dominantUsageMode.requests > 0) {
      return USAGE_MODE_LABEL[dominantUsageMode.mode] ?? dominantUsageMode.mode;
    }
    return '—';
  }, [license, mtd]);

  const activeModeHint = useMemo(() => {
    if (license) return `Tier: ${license.tier}`;
    if (!mtd) return 'No active license';
    const hasUsage = mtd.by_mode.some((row) => row.requests > 0);
    return hasUsage
      ? 'Inferred from recent traffic. Provision a license to lock the tier.'
      : 'No active license';
  }, [license, mtd]);

  const periodLabel = useMemo(() => {
    if (!snapshot) return '';
    try {
      const start = new Date(snapshot.period_start);
      const end = new Date(snapshot.period_end);
      const startStr = Number.isNaN(start.getTime())
        ? snapshot.period_start
        : start.toLocaleDateString(undefined, { month: 'short', day: '2-digit' });
      const endStr = Number.isNaN(end.getTime())
        ? snapshot.period_end
        : end.toLocaleDateString(undefined, { month: 'short', day: '2-digit', year: 'numeric' });
      return `${startStr} – ${endStr}`;
    } catch {
      return '';
    }
  }, [snapshot]);

  if (loading) {
    return (
      <div className={cn('space-y-4', className)}>
        {showDeploymentModes ? <DeploymentModesOverview /> : null}
        <div className="flex h-48 items-center justify-center rounded-xl border border-border bg-card">
          <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className={cn('space-y-4', className)}>
        {showDeploymentModes ? <DeploymentModesOverview /> : null}
        <div className="flex items-start gap-3 rounded-xl border border-destructive/30 bg-destructive/5 p-4 text-sm text-destructive">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <div>
            <div className="font-medium">Failed to load HybrIE usage snapshot</div>
            <div className="mt-1 text-xs text-destructive/80">{error}</div>
          </div>
        </div>
      </div>
    );
  }

  if (!snapshot || !mtd) {
    return (
      <div className={cn('space-y-4', className)}>
        {showDeploymentModes ? <DeploymentModesOverview /> : null}
        <div className="rounded-xl border border-border bg-card p-6 text-sm text-muted-foreground">
          No HybrIE inference usage available for this business profile yet.
        </div>
      </div>
    );
  }

  const showQuotaBar =
    license !== null &&
    typeof license.monthly_request_quota === 'number' &&
    license.monthly_request_quota !== null &&
    license.quota_used_pct !== null;

  return (
    <div className={cn('space-y-4', className)}>
      {showDeploymentModes ? <DeploymentModesOverview /> : null}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-foreground">HybrIE inference usage</h3>
          <p className="text-xs text-muted-foreground">
            {periodLabel ? `Month to date · ${periodLabel}` : 'Month to date'}
          </p>
        </div>
        <div className="flex flex-wrap items-center justify-end gap-3">
          <div className="text-[11px] text-muted-foreground">
            Customer: <span className="font-mono">{snapshot.customer_id || '—'}</span>
          </div>
          <ManageBillingButton businessProfileId={activeProfileId} />
        </div>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <KpiTile
          icon={ReceiptText}
          label="MTD cost"
          value={formatPenceAsGBP(mtd.cost_pence)}
          hint={`${formatNumber(mtd.input_tokens)} in · ${formatNumber(mtd.output_tokens)} out tokens`}
        />
        <KpiTile
          icon={BarChart3}
          label="MTD requests"
          value={formatNumber(mtd.requests)}
          hint={mtd.voice_minutes > 0 ? `${formatNumber(mtd.voice_minutes)} voice min` : undefined}
        />
        <KpiTile
          icon={Workflow}
          label="Adapter coverage"
          value={adapterCoverageDisplay}
          hint={adapterCoverageHint}
        />
        <KpiTile
          icon={Cpu}
          label="Active mode"
          value={activeModeDisplay}
          hint={activeModeHint}
        />
      </div>

      {showQuotaBar && license ? (
        <QuotaBar
          pct={license.quota_used_pct ?? 0}
          used={license.mtd_request_count}
          quota={license.monthly_request_quota ?? 0}
        />
      ) : null}

      <UsageChartCard
        daily={mtd.daily}
        periodStart={snapshot.period_start}
        periodEnd={snapshot.period_end}
      />

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
        <ByModeTable rows={mtd.by_mode} />
        <ByProviderTable rows={mtd.by_provider} />
      </div>
    </div>
  );
}
