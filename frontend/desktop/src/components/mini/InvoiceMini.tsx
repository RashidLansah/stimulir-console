/**
 * InvoiceMini — compact invoice/expense card.
 * Used in ext-app cards (task_detail_edit, pending_confirmation) and pinned context.
 */
import { cn } from '@/lib/utils';
import { FileText, Receipt } from 'lucide-react';

interface InvoiceMiniProps {
  type?: 'invoice' | 'expense';
  vendor: string;
  amount?: string;
  currency?: string;
  date?: string;
  status?: string;
  className?: string;
}

const STATUS_COLORS: Record<string, string> = {
  pending: 'bg-amber-50 text-amber-700 border-amber-200',
  approved: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  rejected: 'bg-rose-50 text-rose-700 border-rose-200',
  completed: 'bg-blue-50 text-blue-700 border-blue-200',
};

export function InvoiceMini({ type = 'invoice', vendor, amount, currency, date, status, className }: InvoiceMiniProps) {
  const Icon = type === 'expense' ? Receipt : FileText;
  const statusStyle = STATUS_COLORS[status || ''] || STATUS_COLORS.pending;

  return (
    <div className={cn('flex items-center gap-3 rounded-xl border border-border p-3', className)}>
      <div className={cn(
        'flex h-8 w-8 shrink-0 items-center justify-center rounded-lg',
        type === 'expense' ? 'bg-orange-50 text-orange-600' : 'bg-blue-50 text-blue-600'
      )}>
        <Icon className="h-4 w-4" />
      </div>
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2">
          <span className="text-sm font-medium text-foreground truncate">{vendor}</span>
          {status && (
            <span className={cn('rounded-full border px-1.5 py-0.5 text-[10px] font-medium', statusStyle)}>
              {status}
            </span>
          )}
        </div>
        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          {amount && <span className="font-medium">{currency ? `${currency} ${amount}` : amount}</span>}
          {date && <span>· {date}</span>}
        </div>
      </div>
    </div>
  );
}
