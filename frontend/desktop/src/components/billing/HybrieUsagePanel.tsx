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

const USAGE_MODE_LABEL: Record<HybrieUsageMode, string> = {
  mi: 'Managed Inference (MI)',
  byok: 'BYOK',
  byoc: 'BYOC',
};

interface HybrieUsagePanelProps {
  snapshot: HybrieSnapshot | null;
  loading: boolean;
  error?: string;
  className?: string;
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
  return (
    <div className="rounded-xl border border-border bg-card p-4">
      <div className="flex items-center gap-2 text-[11px] uppercase tracking-wide text-muted-foreground">
        <Icon className="h-3.5 w-3.5" />
        <span>{label}</span>
      </div>
      <div className="mt-2 text-2xl font-semibold leading-tight text-foreground">{value}</div>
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

// UsageChart placeholder. We deliberately do NOT synthesize a daily time-series
// from `by_provider` rows because:
//   - `UsageChartPoint.ts` carries real temporal meaning (formatted as a date
//     tick on the X axis). Inventing one timestamp per provider would render a
//     misleading line chart that does not reflect intra-month variation.
//   - The P0.6 snapshot endpoint is MTD aggregate-only; a real daily breakdown
//     requires a follow-up query (planned in P1 per
//     docs/ENGINEERING_COMPUTE_PLATFORM_PLAN.md §7).
// So we render an empty-state card here matching UsageChart's visual rhythm.
function UsageChartEmptyState({ description }: { description: string }) {
  return (
    <Card className="border-border bg-card text-card-foreground">
      <CardHeader className="flex flex-row items-start gap-3 space-y-0 p-4">
        <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <BarChart3 className="h-4 w-4" />
        </div>
        <div className="min-w-0 flex-1">
          <CardTitle className="text-base font-semibold leading-tight">Usage over time</CardTitle>
          <CardDescription className="text-xs text-muted-foreground">{description}</CardDescription>
        </div>
      </CardHeader>
      <CardContent className="p-4 pt-0">
        <div className="flex h-48 w-full items-center justify-center rounded-lg border border-dashed border-border bg-muted/30 text-xs text-muted-foreground">
          Detailed time-series chart coming in P1.
        </div>
      </CardContent>
    </Card>
  );
}

export function HybrieUsagePanel({ snapshot, loading, error, className }: HybrieUsagePanelProps) {
  const mtd = snapshot?.mtd ?? null;
  const license = snapshot?.license ?? null;
  const { activeProfile } = useBusiness();
  const activeProfileId = activeProfile?.id;

  const adapterCoverageDisplay = useMemo(() => {
    if (!mtd) return '—';
    // P0.6 placeholder: adapter coverage % requires MI usage signal that lands
    // in P1 (see plan §2 "Adapter Fit mini-card"). Show '—' if there are no MI
    // rows, otherwise still '—' with the P1 hint elsewhere — we intentionally
    // do not compute a fake percentage.
    const hasMi = mtd.by_mode.some((row) => row.mode === 'mi' && row.requests > 0);
    if (!hasMi) return '—';
    return '—';
  }, [mtd]);

  const activeModeDisplay = useMemo(() => {
    if (!license) return '—';
    return INFERENCE_MODE_LABEL[license.inference_mode] ?? license.inference_mode;
  }, [license]);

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
        <DeploymentModesOverview />
        <div className="flex h-48 items-center justify-center rounded-xl border border-border bg-card">
          <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className={cn('space-y-4', className)}>
        <DeploymentModesOverview />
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
        <DeploymentModesOverview />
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
      <DeploymentModesOverview />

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
          hint="Lands in P1 once MI adapter telemetry is wired"
        />
        <KpiTile
          icon={Cpu}
          label="Active mode"
          value={activeModeDisplay}
          hint={license ? `Tier: ${license.tier}` : 'No active license'}
        />
      </div>

      {showQuotaBar && license ? (
        <QuotaBar
          pct={license.quota_used_pct ?? 0}
          used={license.mtd_request_count}
          quota={license.monthly_request_quota ?? 0}
        />
      ) : null}

      <UsageChartEmptyState
        description={
          periodLabel
            ? `Aggregate spend for ${periodLabel}. Daily breakdown not yet available.`
            : 'Aggregate spend for the current month. Daily breakdown not yet available.'
        }
      />

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
        <ByModeTable rows={mtd.by_mode} />
        <ByProviderTable rows={mtd.by_provider} />
      </div>

      <div className="rounded-lg border border-border/70 bg-secondary/20 px-3 py-2 text-[11px] text-muted-foreground">
        Autumn-recorded events: {snapshot.autumn_events.length} · Unmetered events:{' '}
        {snapshot.unmetered_event_count}
      </div>
    </div>
  );
}
