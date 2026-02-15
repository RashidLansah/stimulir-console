import { Check, MessageSquare, SkipForward, X } from 'lucide-react';
import { cn } from '@/lib/utils';

export function MobileActionBar({
  onReject,
  onSkip,
  onContext,
  onApprove,
  disabled,
}: {
  onReject: () => void;
  onSkip: () => void;
  onContext: () => void;
  onApprove: () => void;
  disabled?: boolean;
}) {
  const baseBtn =
    'flex-1 inline-flex flex-col items-center justify-center gap-1 rounded-2xl border px-3 py-2 text-xs font-semibold transition-colors';
  return (
    <div className="flex-shrink-0 border-t border-border bg-card px-3 py-3">
      <div className="mx-auto flex max-w-[520px] items-stretch gap-2">
        <button
          type="button"
          onClick={onReject}
          disabled={disabled}
          className={cn(baseBtn, 'border-red-200 bg-red-50 text-red-700 disabled:opacity-50')}
        >
          <X className="h-5 w-5" />
          Reject
        </button>
        <button
          type="button"
          onClick={onSkip}
          disabled={disabled}
          className={cn(baseBtn, 'border-border bg-secondary/30 text-foreground disabled:opacity-50')}
        >
          <SkipForward className="h-5 w-5" />
          Skip
        </button>
        <button
          type="button"
          onClick={onContext}
          disabled={disabled}
          className={cn(baseBtn, 'border-primary/20 bg-[hsl(var(--accent,28_30%_95%))] text-primary disabled:opacity-50')}
        >
          <MessageSquare className="h-5 w-5" />
          Context
        </button>
        <button
          type="button"
          onClick={onApprove}
          disabled={disabled}
          className={cn(baseBtn, 'border-emerald-200 bg-emerald-50 text-emerald-700 disabled:opacity-50')}
        >
          <Check className="h-5 w-5" />
          Approve
        </button>
      </div>
    </div>
  );
}
