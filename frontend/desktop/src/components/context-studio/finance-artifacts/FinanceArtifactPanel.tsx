import type { ArtifactRecord } from '@/lib/types/artifacts';
import type { FinanceUiArtifact } from '@/lib/types/finance-artifacts';
import { parseFinanceArtifactContent } from '@/lib/types/finance-artifacts';
import { cn } from '@/lib/utils';
import { FinanceActionCard } from './FinanceActionCard';
import { FinanceChartCard } from './FinanceChartCard';
import { FinanceKpiCard } from './FinanceKpiCard';
import { FinanceTimelineCard } from './FinanceTimelineCard';

interface FinanceArtifactPanelProps {
  artifact: ArtifactRecord;
  className?: string;
}

function FinanceArtifactCard({ artifact }: { artifact: FinanceUiArtifact }) {
  if (artifact.kind === 'kpi') {
    return <FinanceKpiCard artifact={artifact} />;
  }

  if (artifact.kind === 'chart') {
    return <FinanceChartCard artifact={artifact} />;
  }

  if (artifact.kind === 'timeline') {
    return <FinanceTimelineCard artifact={artifact} />;
  }

  return <FinanceActionCard artifact={artifact} />;
}

export function FinanceArtifactPanel({ artifact, className }: FinanceArtifactPanelProps) {
  const parsed = parseFinanceArtifactContent(artifact.content || '');

  if (!parsed) {
    return (
      <div className={cn('space-y-3 p-4', className)}>
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          Finance artifact payload is invalid JSON.
        </div>
        <pre className="overflow-x-auto rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] p-4 text-xs text-foreground">
          {artifact.content}
        </pre>
      </div>
    );
  }

  if (parsed.kind === 'dashboard') {
    const kpis = parsed.artifacts.filter((item) => item.kind === 'kpi');
    const secondary = parsed.artifacts.filter((item) => item.kind !== 'kpi');

    return (
      <div className={cn('space-y-4 p-4', className)}>
        {kpis.length > 0 && (
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {kpis.map((item) => (
              <FinanceArtifactCard key={item.id} artifact={item} />
            ))}
          </div>
        )}

        {secondary.map((item) => (
          <FinanceArtifactCard key={item.id} artifact={item} />
        ))}
      </div>
    );
  }

  return (
    <div className={cn('p-4', className)}>
      <FinanceArtifactCard artifact={parsed} />
    </div>
  );
}
