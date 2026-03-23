/**
 * ReconciliationMini — compact reconciliation match card.
 * Shows bank side vs ledger side with match confidence.
 */
import { cn } from '@/lib/utils';
import { GitCompare, Check, AlertTriangle } from 'lucide-react';

interface ReconciliationMiniProps {
  vendor: string;
  bankAmount?: string;
  ledgerAmount?: string;
  currency?: string;
  confidence?: number;
  matched?: boolean;
  date?: string;
  className?: string;
}

export function ReconciliationMini({
  vendor,
  bankAmount,
  ledgerAmount,
  currency = 'GBP',
  confidence,
  matched,
  date,
  className,
}: ReconciliationMiniProps) {
  const isMatched = matched ?? (confidence != null && confidence >= 0.8);
  const confidenceLabel = confidence != null ? `${Math.round(confidence * 100)}%` : null;

  return (
    <div className={cn(
      'flex items-center gap-3 rounded-xl border p-3',
      isMatched ? 'border-emerald-200 bg-emerald-50/50' : 'border-amber-200 bg-amber-50/50',
      className
    )}>
      <div className={cn(
        'flex h-8 w-8 shrink-0 items-center justify-center rounded-lg',
        isMatched ? 'bg-emerald-100 text-emerald-600' : 'bg-amber-100 text-amber-600'
      )}>
        {isMatched ? <Check className="h-4 w-4" /> : <AlertTriangle className="h-4 w-4" />}
      </div>
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2">
          <span className="text-sm font-medium text-foreground truncate">{vendor}</span>
          {confidenceLabel && (
            <span className={cn(
              'rounded-full px-1.5 py-0.5 text-[10px] font-medium border',
              isMatched ? 'bg-emerald-50 text-emerald-700 border-emerald-200' : 'bg-amber-50 text-amber-700 border-amber-200'
            )}>
              {confidenceLabel}
            </span>
          )}
        </div>
        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          {bankAmount && <span>Bank: {currency} {bankAmount}</span>}
          {bankAmount && ledgerAmount && <GitCompare className="h-3 w-3" />}
          {ledgerAmount && <span>Ledger: {currency} {ledgerAmount}</span>}
          {date && <span className="ml-auto">{date}</span>}
        </div>
      </div>
    </div>
  );
}
