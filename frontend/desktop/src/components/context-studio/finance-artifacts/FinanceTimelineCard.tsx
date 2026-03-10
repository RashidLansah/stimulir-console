import { Clock3 } from 'lucide-react';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import type { FinanceTimelineArtifact } from '@/lib/types/finance-artifacts';
import { cn } from '@/lib/utils';

interface FinanceTimelineCardProps {
  artifact: FinanceTimelineArtifact;
  className?: string;
}

export function FinanceTimelineCard({ artifact, className }: FinanceTimelineCardProps) {
  return (
    <Card
      className={cn(
        'border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] shadow-none',
        className,
      )}
    >
      <CardHeader className="pb-2">
        <CardTitle className="text-lg leading-tight">{artifact.title}</CardTitle>
      </CardHeader>
      <CardContent className="pt-0">
        <div className="space-y-4">
          {artifact.items.map((item, index) => (
            <div key={`${artifact.id}-${index}`} className="grid grid-cols-[20px_1fr] gap-3">
              <div className="flex flex-col items-center">
                <span className="mt-0.5 h-2.5 w-2.5 rounded-full bg-[hsl(var(--chat-accent))]" />
                {index < artifact.items.length - 1 ? (
                  <span className="mt-1 h-full min-h-6 w-px bg-[hsl(var(--chat-border,30_15%_90%))]" />
                ) : null}
              </div>
              <div className="rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-bg,30_25%_98%))] px-3 py-2.5">
                <div className="flex flex-wrap items-center gap-2">
                  <div className="text-sm font-semibold text-foreground">{item.label}</div>
                  {item.timestamp ? (
                    <div className="inline-flex items-center gap-1 text-xs text-[hsl(var(--chat-muted,30_10%_55%))]">
                      <Clock3 className="h-3.5 w-3.5" />
                      <span>{item.timestamp}</span>
                    </div>
                  ) : null}
                </div>
                {item.detail ? (
                  <p className="mt-1.5 text-sm text-[hsl(var(--chat-muted,30_10%_40%))]">{item.detail}</p>
                ) : null}
              </div>
            </div>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}
