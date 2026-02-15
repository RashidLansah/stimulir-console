import { AnimatePresence, motion } from 'framer-motion';
import { X, TrendingUp, TrendingDown, Minus, FileText, Receipt, RefreshCw, Banknote } from 'lucide-react';
import { cn } from '@/lib/utils';
import type { MobileTaskFiltersState } from '../hooks/useMobileTasks';

const STATUS_OPTIONS = [
  { value: 'pending', label: 'Pending' },
  { value: 'needs_context', label: 'Context' },
];

const TYPE_OPTIONS = [
  { value: 'invoice', label: 'Invoice', icon: FileText },
  { value: 'expense', label: 'Expense', icon: Receipt },
  { value: 'reconciliation', label: 'Reconciliation', icon: RefreshCw },
  { value: 'bank_transaction', label: 'Bank Transaction', icon: Banknote },
];

const CONFIDENCE_RANGES = [
  { label: 'High (90-100%)', min: 90, max: 100, icon: TrendingUp, tone: 'text-green-700' },
  { label: 'Medium (70-89%)', min: 70, max: 89, icon: Minus, tone: 'text-yellow-700' },
  { label: 'Low (50-69%)', min: 50, max: 69, icon: TrendingDown, tone: 'text-orange-700' },
  { label: 'Very Low (<50%)', min: 0, max: 49, icon: TrendingDown, tone: 'text-red-700' },
];

export function MobileFilterSheet({
  open,
  onClose,
  value,
  onChange,
}: {
  open: boolean;
  onClose: () => void;
  value: MobileTaskFiltersState;
  onChange: (next: MobileTaskFiltersState) => void;
}) {
  const toggleStatus = (status: string) => {
    const next = value.status.includes(status)
      ? value.status.filter((s) => s !== status)
      : [...value.status, status];
    onChange({ ...value, status: next });
  };

  const toggleType = (type: string) => {
    const next = value.type.includes(type) ? value.type.filter((t) => t !== type) : [...value.type, type];
    onChange({ ...value, type: next });
  };

  const setConfidenceRange = (min: number, max: number) => {
    const match = value.confidenceRange[0] === min && value.confidenceRange[1] === max;
    onChange({ ...value, confidenceRange: match ? [0, 100] : [min, max] });
  };

  const reset = () => onChange({ status: [], type: [], confidenceRange: [0, 100] });

  return (
    <AnimatePresence>
      {open ? (
        <>
          <motion.div
            key="filter-backdrop"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="fixed inset-0 z-40 bg-black/20"
            onClick={onClose}
          />
          <motion.div
            key="filter-sheet"
            initial={{ y: 40, opacity: 0 }}
            animate={{ y: 0, opacity: 1 }}
            exit={{ y: 40, opacity: 0 }}
            transition={{ type: 'spring', stiffness: 320, damping: 32 }}
            className={cn(
              'fixed inset-x-0 bottom-0 z-50 rounded-t-3xl border border-border bg-card shadow-2xl',
              'pb-[calc(env(safe-area-inset-bottom)+12px)]'
            )}
          >
            <div className="flex items-center justify-between px-4 py-4 border-b border-border">
              <div>
                <div className="text-sm font-semibold">Filter Tasks</div>
                <div className="text-xs text-muted-foreground">Refine what you see on Home</div>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={reset}
                  className="text-xs font-semibold text-primary hover:opacity-80"
                >
                  Reset
                </button>
                <button
                  type="button"
                  onClick={onClose}
                  className="rounded-xl border border-border bg-card p-2 hover:bg-secondary/60"
                  aria-label="Close"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            </div>

            <div className="max-h-[70dvh] overflow-y-auto px-4 py-4">
              <div className="space-y-5">
                <section>
                  <div className="text-[11px] font-bold uppercase tracking-wider text-muted-foreground mb-2">Status</div>
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      onClick={() => onChange({ ...value, status: [] })}
                      className={cn(
                        'rounded-full border px-3 py-1.5 text-sm font-semibold transition-colors',
                        value.status.length === 0
                          ? 'bg-[hsl(var(--accent,28_30%_95%))] border-primary/20 text-foreground'
                          : 'bg-secondary/40 border-transparent text-muted-foreground'
                      )}
                    >
                      All
                    </button>
                    {STATUS_OPTIONS.map((opt) => (
                      <button
                        key={opt.value}
                        type="button"
                        onClick={() => toggleStatus(opt.value)}
                        className={cn(
                          'rounded-full border px-3 py-1.5 text-sm font-semibold transition-colors',
                          value.status.includes(opt.value)
                            ? 'bg-[hsl(var(--accent,28_30%_95%))] border-primary/20 text-foreground'
                            : 'bg-secondary/40 border-transparent text-muted-foreground'
                        )}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>
                </section>

                <section>
                  <div className="text-[11px] font-bold uppercase tracking-wider text-muted-foreground mb-2">Type</div>
                  <div className="flex flex-wrap gap-2">
                    {TYPE_OPTIONS.map((opt) => {
                      const Icon = opt.icon;
                      const active = value.type.includes(opt.value);
                      return (
                        <button
                          key={opt.value}
                          type="button"
                          onClick={() => toggleType(opt.value)}
                          className={cn(
                            'inline-flex items-center gap-2 rounded-full border px-3 py-1.5 text-sm font-semibold transition-colors',
                            active
                              ? 'bg-[hsl(var(--accent,28_30%_95%))] border-primary/20 text-foreground'
                              : 'bg-secondary/40 border-transparent text-muted-foreground'
                          )}
                        >
                          <Icon className="h-4 w-4" />
                          {opt.label}
                        </button>
                      );
                    })}
                  </div>
                </section>

                <section>
                  <div className="text-[11px] font-bold uppercase tracking-wider text-muted-foreground mb-2">Confidence</div>
                  <div className="space-y-2">
                    {CONFIDENCE_RANGES.map((range) => {
                      const Icon = range.icon;
                      const active = value.confidenceRange[0] === range.min && value.confidenceRange[1] === range.max;
                      return (
                        <button
                          key={range.label}
                          type="button"
                          onClick={() => setConfidenceRange(range.min, range.max)}
                          className={cn(
                            'w-full rounded-2xl border px-3 py-3 text-left transition-colors',
                            active
                              ? 'bg-[hsl(var(--accent,28_30%_95%))] border-primary/20'
                              : 'bg-secondary/30 border-transparent'
                          )}
                        >
                          <div className="flex items-center gap-3">
                            <span className={cn('inline-flex h-9 w-9 items-center justify-center rounded-xl bg-card border border-border', active ? 'text-primary' : range.tone)}>
                              <Icon className="h-4 w-4" />
                            </span>
                            <div>
                              <div className="text-sm font-semibold text-foreground">{range.label}</div>
                              <div className="text-xs text-muted-foreground">Tap to toggle</div>
                            </div>
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </section>
              </div>
            </div>

            <div className="px-4 pt-2">
              <button
                type="button"
                onClick={onClose}
                className="w-full rounded-2xl bg-primary px-4 py-3 text-sm font-bold text-primary-foreground shadow-sm hover:opacity-95"
              >
                Apply Filters
              </button>
            </div>
          </motion.div>
        </>
      ) : null}
    </AnimatePresence>
  );
}
