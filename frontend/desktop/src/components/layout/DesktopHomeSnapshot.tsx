import { useEffect, useMemo } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import {
  BriefcaseBusiness,
  CircleAlert,
  Clock3,
  HandCoins,
  RefreshCw,
  Scale,
  TrendingUp,
  Wrench,
} from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Card, CardContent } from '@/components/ui/card';
import { cn } from '@/lib/utils';
import type { BusinessProfile } from '@/components/profile/BusinessProfileCard';
import { traceLoad } from '@/lib/debug/load-trace';
import { fetchOpsHomeSnapshot } from '@/lib/api/ops-home-snapshot';
import type { OpsDomain } from '@/lib/api/ops-bootstrap';

interface DesktopHomeSnapshotProps {
  opsDomain: OpsDomain;
  activeProfile?: BusinessProfile | null;
  month?: string | null;
  className?: string;
  showTopLoader?: boolean;
  showHydratingState?: boolean;
}

const DOMAIN_COPY: Record<
  OpsDomain,
  { eyebrow: string; title: string; description: string; icon: typeof HandCoins }
> = {
  finance: {
    eyebrow: 'Finance Ops',
    title: 'Queue snapshot first',
    description: 'Keep the shell interactive, then hydrate the full queue behind it.',
    icon: HandCoins,
  },
  engineering: {
    eyebrow: 'Engineering Ops',
    title: 'Workspace snapshot first',
    description: 'Show current work-state immediately and defer the heavier task graph.',
    icon: Wrench,
  },
  growth: {
    eyebrow: 'Growth Ops',
    title: 'Pipeline snapshot first',
    description: 'Render pipeline signal density first, then bring in the full board.',
    icon: TrendingUp,
  },
  legal: {
    eyebrow: 'Legal',
    title: 'Filing snapshot first',
    description: 'Show governance status first, then hydrate filings and legal records.',
    icon: Scale,
  },
};

function formatMonthLabel(month: string | null | undefined): string | null {
  if (!month) return null;
  const match = month.match(/^(\d{4})-(\d{2})$/);
  if (!match) return month;
  const year = Number(match[1]);
  const monthNumber = Number(match[2]);
  if (!Number.isFinite(year) || !Number.isFinite(monthNumber) || monthNumber < 1 || monthNumber > 12) {
    return month;
  }
  return new Intl.DateTimeFormat(undefined, { month: 'long', year: 'numeric' }).format(
    new Date(year, monthNumber - 1, 1)
  );
}

function formatStatusLabel(status: string | null | undefined): string {
  return String(status || 'pending')
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (char) => char.toUpperCase());
}

function progressWidthClass(count: number, total: number): string {
  if (total <= 0 || count <= 0) return 'w-[8%]';
  const ratio = count / total;
  if (ratio >= 0.8) return 'w-full';
  if (ratio >= 0.65) return 'w-5/6';
  if (ratio >= 0.5) return 'w-2/3';
  if (ratio >= 0.35) return 'w-1/2';
  if (ratio >= 0.2) return 'w-1/3';
  return 'w-1/4';
}

export function DesktopHomeSnapshot({
  opsDomain,
  activeProfile,
  month,
  className,
  showTopLoader = false,
  showHydratingState = false,
}: DesktopHomeSnapshotProps) {
  const copy = DOMAIN_COPY[opsDomain];
  const DomainIcon = copy.icon;
  const effectiveMonth = month || null;
  const monthLabel = useMemo(() => formatMonthLabel(effectiveMonth), [effectiveMonth]);

  const snapshotQuery = useQuery({
    queryKey: ['ops-home-snapshot', opsDomain, String(activeProfile?.id || 'none'), String(effectiveMonth || '')],
    enabled: Boolean(activeProfile?.id),
    staleTime: 30_000,
    placeholderData: keepPreviousData,
    queryFn: async () => {
      if (!activeProfile?.id) {
        throw new Error('Missing active business profile');
      }
      return fetchOpsHomeSnapshot({
        ops_domain: opsDomain,
        business_profile_id: activeProfile.id,
        month: effectiveMonth,
      });
    },
  });

  useEffect(() => {
    if (!snapshotQuery.data) return;
    traceLoad('desktop.snapshot.loaded', {
      opsDomain,
      activeProfileId: activeProfile?.id || null,
      bucketCount: snapshotQuery.data.buckets.length,
      headlineValue: snapshotQuery.data.headline_value,
    });
  }, [activeProfile?.id, opsDomain, snapshotQuery.data]);

  useEffect(() => {
    if (!snapshotQuery.error) return;
    traceLoad('desktop.snapshot.error', {
      opsDomain,
      activeProfileId: activeProfile?.id || null,
      message:
        snapshotQuery.error instanceof Error
          ? snapshotQuery.error.message
          : String(snapshotQuery.error),
    });
  }, [activeProfile?.id, opsDomain, snapshotQuery.error]);

  const snapshot = snapshotQuery.data;
  const isBusy = showTopLoader || showHydratingState || snapshotQuery.isFetching;
  const businessName = snapshot?.business_name || activeProfile?.name || 'Loading workspace';
  const buckets =
    snapshot?.buckets ||
    Array.from({ length: opsDomain === 'growth' ? 6 : 4 }, (_, index) => ({
      key: `placeholder-${index}`,
      label: 'Loading',
      count: 0,
    }));

  return (
    <div className={cn('relative h-full min-h-screen w-full overflow-hidden bg-background', className)}>
      <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_top,_hsl(var(--primary)/0.12),_transparent_48%)]" />
      <div className="pointer-events-none absolute inset-x-0 top-0 h-0.5 bg-muted/60">
        {isBusy ? <div className="h-full w-1/3 bg-emerald-500 motion-safe:animate-pulse" /> : null}
      </div>

      <div className="relative mx-auto flex h-full min-h-screen w-full max-w-6xl flex-col justify-center px-6 py-10 lg:px-10">
        <div className="max-w-3xl">
          <div className="mb-4 flex flex-wrap items-center gap-3 text-sm text-muted-foreground">
            <Badge variant="outline" className="border-primary/30 bg-background/80 text-foreground">
              {copy.eyebrow}
            </Badge>
            {monthLabel ? <span>{monthLabel}</span> : null}
            {activeProfile?.id ? (
              <span className="inline-flex items-center gap-2">
                <span className="h-2 w-2 rounded-full bg-emerald-500" />
                {activeProfile.name}
              </span>
            ) : null}
          </div>

          <div className="flex items-start gap-4">
            <div className="rounded-2xl border border-primary/20 bg-background/80 p-3 shadow-sm">
              <DomainIcon className="h-6 w-6 text-primary" />
            </div>
            <div className="space-y-3">
              <div>
                <p className="text-sm font-medium uppercase tracking-[0.2em] text-muted-foreground">
                  {copy.title}
                </p>
                <h1 className="mt-2 text-3xl font-semibold tracking-tight text-foreground sm:text-4xl">
                  {businessName}
                </h1>
              </div>
              <p className="max-w-2xl text-base text-muted-foreground sm:text-lg">{copy.description}</p>
              <div className="flex flex-wrap items-center gap-3 text-sm text-muted-foreground">
                <span className="inline-flex items-center gap-2 rounded-full border border-border/70 bg-background/70 px-3 py-1.5">
                  <BriefcaseBusiness className="h-4 w-4 text-primary" />
                  {snapshot ? `${snapshot.headline_label}: ${snapshot.headline_value}` : 'Preparing shell'}
                </span>
                <span className="inline-flex items-center gap-2 rounded-full border border-border/70 bg-background/70 px-3 py-1.5">
                  {isBusy ? (
                    <RefreshCw className="h-4 w-4 animate-spin text-emerald-500" />
                  ) : (
                    <Clock3 className="h-4 w-4 text-primary" />
                  )}
                  {showHydratingState ? 'Hydrating full workspace' : 'Fast snapshot mode'}
                </span>
              </div>
            </div>
          </div>
        </div>

        <div className="mt-8 grid gap-4 lg:grid-cols-[minmax(0,1.8fr)_minmax(320px,1fr)]">
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            {buckets.map((bucket, index) => (
              <Card
                key={bucket.key}
                className="border-border/70 bg-background/85 shadow-[0_12px_40px_rgba(0,0,0,0.06)] backdrop-blur"
              >
                <CardContent className="p-5">
                  <div className="space-y-3">
                    <p className="text-xs font-medium uppercase tracking-[0.18em] text-muted-foreground">
                      {snapshot ? bucket.label : 'Loading'}
                    </p>
                    {snapshot ? (
                      <div className="text-3xl font-semibold tracking-tight text-foreground">
                        {bucket.count}
                      </div>
                    ) : (
                      <div className="h-9 w-20 animate-pulse rounded-md bg-muted/70" />
                    )}
                    <div className="h-1.5 overflow-hidden rounded-full bg-muted/70">
                      <div
                        className={cn(
                          'h-full rounded-full bg-primary/80 transition-[width] duration-300',
                          snapshot
                            ? progressWidthClass(bucket.count, Math.max(snapshot.headline_value, 1))
                            : 'w-1/2 animate-pulse'
                        )}
                      />
                    </div>
                    <p className="text-sm text-muted-foreground">
                      {snapshot
                        ? index === 0
                          ? 'Available immediately in the shell'
                          : 'Deferred hydration fills in the detail view'
                        : 'Loading compact counters'}
                    </p>
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>

          <Card className="border-border/70 bg-background/90 shadow-[0_12px_40px_rgba(0,0,0,0.06)] backdrop-blur">
            <CardContent className="flex h-full flex-col justify-between gap-4 p-6">
              <div className="space-y-3">
                <div className="flex items-center justify-between gap-3">
                  <p className="text-xs font-medium uppercase tracking-[0.18em] text-muted-foreground">
                    Next useful work
                  </p>
                  {snapshot?.preview ? (
                    <Badge variant="outline" className="border-primary/25 bg-primary/5 text-foreground">
                      {formatStatusLabel(snapshot.preview.status)}
                    </Badge>
                  ) : null}
                </div>
                {snapshot?.preview ? (
                  <div className="space-y-2">
                    <h2 className="text-xl font-semibold tracking-tight text-foreground">
                      {snapshot.preview.title}
                    </h2>
                    {snapshot.preview.subtitle ? (
                      <p className="text-sm text-muted-foreground">{snapshot.preview.subtitle}</p>
                    ) : null}
                    {typeof snapshot.preview.confidence === 'number' ? (
                      <p className="text-sm text-muted-foreground">
                        Confidence {Math.round(snapshot.preview.confidence * 100)}%
                      </p>
                    ) : null}
                  </div>
                ) : (
                  <div className="space-y-3">
                    <div className="h-6 w-3/4 animate-pulse rounded-md bg-muted/70" />
                    <div className="h-4 w-1/2 animate-pulse rounded-md bg-muted/50" />
                    <div className="h-4 w-2/3 animate-pulse rounded-md bg-muted/50" />
                  </div>
                )}
              </div>

              <div className="rounded-xl border border-border/70 bg-muted/35 p-4 text-sm text-muted-foreground">
                <div className="flex items-start gap-3">
                  <CircleAlert className="mt-0.5 h-4 w-4 text-primary" />
                  <div className="space-y-1">
                    <p className="font-medium text-foreground">Startup is now split in two phases</p>
                    <p>
                      Paint the compact workspace shell first. Load the full queue and heavy desktop interactions only
                      after the shell is visible.
                    </p>
                  </div>
                </div>
              </div>
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
