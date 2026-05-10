/**
 * Hybrie inference-mode pricing matrix.
 *
 * Frontend-side defaults for the cost-mode explainer surfaced during license
 * issuance. The real values should ultimately flow from a backend endpoint
 * (e.g. `/api/v1/licenses/pricing`) so they stay current — this module is
 * shaped to make that swap a single function-replacement when the endpoint
 * lands.
 */
import apiClient from './client';

export interface HybriePricingRow {
  mode: 'byo_keys' | 'byo_cloud' | 'hybrie_cloud';
  label: string;
  customer_pays_for_inference: string;
  passthrough_markup_pct: number;
  hybrid_routing: 'no' | 'yes' | 'managed';
  best_for: string;
  /** Per-million tokens markup applied for hybrie_cloud (input/output). */
  markup_input_pct?: number;
  markup_output_pct?: number;
}

export const DEFAULT_HYBRIE_PRICING: HybriePricingRow[] = [
  {
    mode: 'byo_keys',
    label: 'BYO provider keys',
    customer_pays_for_inference: 'Provider direct, 0% markup',
    passthrough_markup_pct: 0,
    hybrid_routing: 'no',
    best_for: 'Existing provider contracts',
  },
  {
    mode: 'byo_cloud',
    label: 'BYO private cloud',
    customer_pays_for_inference: 'Provider direct + 5% over 1M req/mo',
    passthrough_markup_pct: 5,
    hybrid_routing: 'yes',
    best_for: 'Existing on-prem infra',
  },
  {
    mode: 'hybrie_cloud',
    label: 'Hybrie managed cloud',
    customer_pays_for_inference: 'Wholesale + 8/12% markup (input/output)',
    passthrough_markup_pct: 10,
    markup_input_pct: 8,
    markup_output_pct: 12,
    hybrid_routing: 'managed',
    best_for: 'Want simplest setup',
  },
];

export async function fetchHybriePricing(): Promise<HybriePricingRow[]> {
  try {
    const { data } = await apiClient.get<{ rows?: HybriePricingRow[] } | HybriePricingRow[]>(
      '/api/v1/licenses/pricing'
    );
    if (Array.isArray(data) && data.length > 0) return data;
    if (data && Array.isArray((data as { rows?: HybriePricingRow[] }).rows)) {
      const rows = (data as { rows?: HybriePricingRow[] }).rows!;
      if (rows.length > 0) return rows;
    }
  } catch {
    // Fall through to defaults — backend endpoint may not exist yet.
  }
  return DEFAULT_HYBRIE_PRICING;
}
