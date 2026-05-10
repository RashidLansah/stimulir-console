import { useEffect, useState } from 'react';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { cn } from '@/lib/utils';
import {
  DEFAULT_HYBRIE_PRICING,
  fetchHybriePricing,
  type HybriePricingRow,
} from '@/lib/api/hybrie-pricing';
import type { InferenceMode } from '@/lib/api/licenses';

interface PricingExplainerProps {
  selectedMode?: InferenceMode | null;
  onSelectMode?: (mode: InferenceMode) => void;
  className?: string;
  /** When true, renders a compact horizontal card suitable for inline chat embedding. */
  compact?: boolean;
}

const ROUTING_LABEL: Record<HybriePricingRow['hybrid_routing'], string> = {
  no: 'No',
  yes: 'Yes',
  managed: 'Yes (managed)',
};

export function PricingExplainer({
  selectedMode = null,
  onSelectMode,
  className,
  compact = false,
}: PricingExplainerProps) {
  const [rows, setRows] = useState<HybriePricingRow[]>(DEFAULT_HYBRIE_PRICING);

  useEffect(() => {
    let cancelled = false;
    fetchHybriePricing()
      .then((next) => {
        if (!cancelled && Array.isArray(next) && next.length > 0) {
          setRows(next);
        }
      })
      .catch(() => {
        // Defaults already in state.
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const interactive = typeof onSelectMode === 'function';

  return (
    <Card className={cn('w-full', className)}>
      <CardHeader className={cn(compact ? 'pb-3 pt-4' : 'pb-4')}>
        <CardTitle className={cn('text-base', !compact && 'text-lg')}>Inference mode pricing</CardTitle>
        <p className="text-xs text-muted-foreground">
          Pick the mode that matches how you want to pay providers and route hybrid traffic.
        </p>
      </CardHeader>
      <CardContent className="px-2 pb-4 sm:px-4">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[640px] text-sm" data-testid="pricing-explainer-table">
            <thead>
              <tr className="border-b border-border text-left text-xs uppercase tracking-wide text-muted-foreground">
                <th className="px-3 py-2 font-medium">&nbsp;</th>
                {rows.map((row) => (
                  <th
                    key={row.mode}
                    className={cn(
                      'px-3 py-2 font-semibold text-foreground',
                      selectedMode === row.mode && 'text-primary'
                    )}
                  >
                    {row.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="text-foreground">
              <tr className="border-b border-border/60">
                <th className="px-3 py-2 text-left text-xs font-medium text-muted-foreground">
                  Customer pays for inference
                </th>
                {rows.map((row) => (
                  <td key={row.mode} className="px-3 py-2 align-top">
                    {row.customer_pays_for_inference}
                  </td>
                ))}
              </tr>
              <tr className="border-b border-border/60">
                <th className="px-3 py-2 text-left text-xs font-medium text-muted-foreground">
                  Local-cloud hybrid?
                </th>
                {rows.map((row) => (
                  <td key={row.mode} className="px-3 py-2 align-top">
                    {ROUTING_LABEL[row.hybrid_routing]}
                  </td>
                ))}
              </tr>
              <tr>
                <th className="px-3 py-2 text-left text-xs font-medium text-muted-foreground">
                  Best for
                </th>
                {rows.map((row) => (
                  <td key={row.mode} className="px-3 py-2 align-top">
                    {row.best_for}
                  </td>
                ))}
              </tr>
              {interactive ? (
                <tr>
                  <td className="px-3 pt-3" />
                  {rows.map((row) => (
                    <td key={row.mode} className="px-3 pt-3">
                      <button
                        type="button"
                        data-testid={`pricing-explainer-pick-${row.mode}`}
                        onClick={() => onSelectMode?.(row.mode)}
                        className={cn(
                          'w-full rounded-lg border px-3 py-1.5 text-xs font-semibold transition-colors',
                          selectedMode === row.mode
                            ? 'border-primary bg-primary text-primary-foreground'
                            : 'border-border bg-card text-foreground hover:bg-secondary'
                        )}
                      >
                        {selectedMode === row.mode ? 'Selected' : 'Pick'}
                      </button>
                    </td>
                  ))}
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
      </CardContent>
    </Card>
  );
}

export default PricingExplainer;
