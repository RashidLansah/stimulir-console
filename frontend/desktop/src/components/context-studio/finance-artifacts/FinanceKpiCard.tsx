import { ArrowDownRight, ArrowRight, ArrowUpRight } from 'lucide-react';
import { Card, CardContent } from '@/components/ui/card';
import type { FinanceKpiArtifact } from '@/lib/types/finance-artifacts';
import { cn } from '@/lib/utils';

interface FinanceKpiCardProps {
  artifact: FinanceKpiArtifact;
  className?: string;
}

const TREND_META = {
  up: {
    icon: ArrowUpRight,
    tone: 'text-emerald-700',
  },
  down: {
    icon: ArrowDownRight,
    tone: 'text-red-700',
  },
  flat: {
    icon: ArrowRight,
    tone: 'text-[hsl(var(--chat-muted,30_10%_45%))]',
  },
} as const;

export function FinanceKpiCard({ artifact, className }: FinanceKpiCardProps) {
  const trendMeta = artifact.trend ? TREND_META[artifact.trend] : null;
  const TrendIcon = trendMeta?.icon;

  return (
    <Card
      className={cn(
        'border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] shadow-none',
        className,
      )}
    >
      <CardContent className="space-y-3 p-4">
        <div className="text-[11px] font-semibold uppercase tracking-[0.18em] text-[hsl(var(--chat-muted,30_10%_55%))]">
          {artifact.label}
        </div>
        <div className="text-3xl font-semibold tracking-tight text-foreground">{artifact.value}</div>
        {(artifact.delta || artifact.footnote) ? (
          <div className="flex flex-wrap items-center gap-2 text-sm">
            {artifact.delta ? (
              <div className={cn('inline-flex items-center gap-1 font-medium', trendMeta?.tone)}>
                {TrendIcon ? <TrendIcon className="h-4 w-4" /> : null}
                <span>{artifact.delta}</span>
              </div>
            ) : null}
            {artifact.footnote ? (
              <span className="text-[hsl(var(--chat-muted,30_10%_55%))]">{artifact.footnote}</span>
            ) : null}
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}
