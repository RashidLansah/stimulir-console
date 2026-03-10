import { Badge } from '@/components/ui/badge';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import type {
  FinanceActionResultArtifact,
  FinancePendingConfirmationArtifact,
} from '@/lib/types/finance-artifacts';
import { cn } from '@/lib/utils';
import { FinanceApprovalBar } from './FinanceApprovalBar';

interface FinanceActionCardProps {
  artifact: FinanceActionResultArtifact | FinancePendingConfirmationArtifact;
  className?: string;
}

export function FinanceActionCard({ artifact, className }: FinanceActionCardProps) {
  if (artifact.kind === 'pending_confirmation') {
    return (
      <Card
        className={cn(
          'border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] shadow-none',
          className,
        )}
      >
        <CardHeader className="space-y-3 pb-2">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="outline" className="border-[hsl(var(--chat-accent))]/30 bg-[hsl(var(--chat-accent-soft))]">
              Approval
            </Badge>
            <Badge variant="outline">{artifact.toolName}</Badge>
          </div>
          <CardTitle className="text-lg leading-tight">{artifact.actionLabel}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3 pt-0">
          <FinanceApprovalBar status="pending_confirmation" label={artifact.summary} />
          {artifact.expiresAt ? (
            <p className="text-xs text-[hsl(var(--chat-muted,30_10%_55%))]">Expires {artifact.expiresAt}</p>
          ) : null}
        </CardContent>
      </Card>
    );
  }

  return (
    <Card
      className={cn(
        'border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] shadow-none',
        className,
      )}
    >
      <CardHeader className="space-y-2 pb-2">
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant="outline">Action</Badge>
          <Badge variant="outline">{artifact.target}</Badge>
        </div>
        <CardTitle className="text-lg leading-tight">{artifact.label}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3 pt-0">
        <FinanceApprovalBar status={artifact.status} label={artifact.label} detail={artifact.detail} />
        {artifact.externalUrl ? (
          <a
            href={artifact.externalUrl}
            target="_blank"
            rel="noreferrer"
            className="text-sm font-medium text-[hsl(var(--chat-accent))] underline underline-offset-4"
          >
            Open external record
          </a>
        ) : null}
      </CardContent>
    </Card>
  );
}
