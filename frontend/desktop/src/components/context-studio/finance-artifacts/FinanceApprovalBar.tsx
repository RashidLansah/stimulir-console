import { AlertTriangle, CheckCircle2, Clock3, XCircle } from 'lucide-react';
import { cn } from '@/lib/utils';

interface FinanceApprovalBarProps {
  status: 'pending_confirmation' | 'completed' | 'cancelled' | 'failed';
  label: string;
  detail?: string | null;
}

const STATUS_META = {
  pending_confirmation: {
    icon: Clock3,
    badge: 'Awaiting approval',
    tone: 'border-[hsl(var(--chat-accent))]/25 bg-[hsl(var(--chat-accent-soft))] text-foreground',
  },
  completed: {
    icon: CheckCircle2,
    badge: 'Completed',
    tone: 'border-green-200 bg-green-50 text-green-800',
  },
  cancelled: {
    icon: XCircle,
    badge: 'Cancelled',
    tone: 'border-slate-200 bg-slate-50 text-slate-700',
  },
  failed: {
    icon: AlertTriangle,
    badge: 'Failed',
    tone: 'border-red-200 bg-red-50 text-red-700',
  },
} as const;

export function FinanceApprovalBar({ status, label, detail }: FinanceApprovalBarProps) {
  const meta = STATUS_META[status];
  const Icon = meta.icon;

  return (
    <div className={cn('rounded-xl border px-3 py-2.5', meta.tone)}>
      <div className="flex items-start gap-2">
        <Icon className="mt-0.5 h-4 w-4 shrink-0" />
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-semibold">{meta.badge}</span>
            <span className="text-sm">{label}</span>
          </div>
          {detail ? <p className="mt-1 text-xs opacity-80">{detail}</p> : null}
        </div>
      </div>
    </div>
  );
}
