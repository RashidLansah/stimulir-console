import apiClient from './client';
import { capabilitiesApi } from './capabilities';

export type BillingScenario =
  | 'scheduled'
  | 'active'
  | 'new'
  | 'renew'
  | 'upgrade'
  | 'downgrade'
  | 'cancel';

export interface BillingProductProperties {
  is_one_off?: boolean;
  updateable?: boolean;
  has_trial?: boolean;
  [key: string]: unknown;
}

export interface BillingProductItem {
  feature_id?: string | null;
  usage_model?: string | null;
  billing_units?: number | null;
  included_usage?: number | string | null;
  interval?: string | null;
  [key: string]: unknown;
}

export interface BillingProduct {
  id: string;
  name: string;
  scenario?: BillingScenario;
  properties?: BillingProductProperties;
  items?: BillingProductItem[];
  [key: string]: unknown;
}

export interface BillingOption {
  feature_id: string;
  quantity: number;
}

export interface BillingCheckoutLine {
  [key: string]: unknown;
}

export interface BillingCheckoutResult {
  url?: string | null;
  scenario?: BillingScenario;
  product?: BillingProduct;
  current_product?: BillingProduct;
  lines?: BillingCheckoutLine[];
  total?: number;
  currency?: string;
  next_cycle?: {
    starts_at?: string;
    [key: string]: unknown;
  } | null;
  [key: string]: unknown;
}

export interface BillingProductsResponse {
  products: BillingProduct[];
}

export interface BillingCustomerResponse {
  customer_id: string;
  customer: Record<string, unknown>;
}

export interface BillingActionResponse {
  url: string | null;
  data: BillingCheckoutResult;
}

export interface BillingCheckoutRequest {
  product_id: string;
  product_ids?: string[];
  success_url?: string;
  options?: BillingOption[];
  business_profile_id?: string;
}

export interface BillingAttachRequest {
  product_id: string;
  product_ids?: string[];
  options?: BillingOption[];
  business_profile_id?: string;
}

export interface BillingCancelRequest {
  product_id: string;
  cancel_immediately?: boolean;
  business_profile_id?: string;
}

export interface BillingPortalRequest {
  return_url?: string;
  business_profile_id?: string;
}

export interface BillingPortalResponse {
  customer_id: string;
  url: string;
}

export interface BillingAdminCustomerSnapshot {
  customer_id: string;
  has_customer?: boolean;
  customer: Record<string, unknown>;
  products: BillingProduct[];
}

export interface BillingAdminCustomerEvents {
  customer_id: string;
  feature_ids: string[];
  events: Record<string, unknown>[];
  total?: number | null;
  limit: number;
  offset: number;
}

export interface BillingUsageMetric {
  value: number | string | null;
  unlimited: boolean;
  used?: number | null;
  limit?: number | string | null;
  remaining?: number | string | null;
}

export interface BillingAdminUsageTelemetryEntry {
  scope: string;
  subject_id: string;
  customer_id: string;
  name?: string | null;
  email?: string | null;
  role?: string | null;
  has_customer: boolean;
  active_products: string[];
  features: Record<string, BillingUsageMetric>;
  event_count: number;
  event_total?: number | null;
}

export interface BillingAdminUsageTelemetry {
  business_profile_id: string;
  business_name: string;
  feature_ids: string[];
  business: BillingAdminUsageTelemetryEntry;
  members: BillingAdminUsageTelemetryEntry[];
}

export interface BillingAdminPortalResponse {
  customer_id: string;
  url: string;
}

export interface BillingAdminCreateCustomerRequest {
  name?: string;
  email?: string;
  fingerprint?: string;
}

export interface BillingAdminCreateCustomerResponse extends BillingAdminCustomerSnapshot {
  created: boolean;
}

// ---------- HybrIE inference billing snapshot (P0.6) ----------
//
// Backend: GET /api/v1/billing/hybrie/snapshot?business_profile_id=<UUID>
// Returns MTD aggregated inference usage + active HybrIE license context.

export type HybrieInferenceMode = 'byo_keys' | 'byo_cloud' | 'hybrie_cloud';
export type HybrieLicenseTier = 'starter' | 'pro' | 'enterprise';
export type HybrieUsageMode = 'mi' | 'byok' | 'byoc';

export interface HybrieSnapshotByModeRow {
  mode: HybrieUsageMode;
  requests: number;
  input_tokens: number;
  output_tokens: number;
  cost_pence: number;
}

export interface HybrieSnapshotByProviderRow {
  provider: string;
  requests: number;
  input_tokens: number;
  output_tokens: number;
  cost_pence: number;
}

/** One day of MTD usage. The chart fills in zero gaps between sparse points
 *  using `period_start`/`period_end` on the parent snapshot. */
export interface HybrieSnapshotDailyPoint {
  /** ISO-8601 `YYYY-MM-DD`. Days with zero usage are omitted by the backend. */
  date: string;
  requests: number;
  input_tokens: number;
  output_tokens: number;
  cost_pence: number;
}

/** MI adapter coverage — distribution of MI requests across the public
 *  size buckets (`hybrie-small` / `-mid` / `-large` / `-vision`). Computed
 *  from `usage_events.model` filtered to MI rows only, so BYOK traffic
 *  doesn't dilute the percentage. */
export interface HybrieSnapshotAdapterCoverage {
  total_mi_requests: number;
  small_pct: number;
  mid_pct: number;
  large_pct: number;
  vision_pct: number;
  /** Highest-share tier, or `null` if there's no MI traffic this period. */
  dominant_tier: 'small' | 'mid' | 'large' | 'vision' | null;
}

export interface HybrieSnapshotMTD {
  input_tokens: number;
  output_tokens: number;
  cached_tokens: number;
  voice_minutes: number;
  cost_pence: number;
  cost_gbp: number;
  requests: number;
  by_mode: HybrieSnapshotByModeRow[];
  by_provider: HybrieSnapshotByProviderRow[];
  /** Daily breakdown for the "Usage over time" chart. */
  daily: HybrieSnapshotDailyPoint[];
  /** MI tier mix. Headline tile shows the dominant tier; sub-line shows the rest. */
  adapter_coverage: HybrieSnapshotAdapterCoverage;
}

export interface HybrieSnapshotLicense {
  id: string;
  tier: HybrieLicenseTier;
  inference_mode: HybrieInferenceMode;
  monthly_request_quota: number | null;
  byok_overage_pct: number;
  free_tier_daily_requests: number;
  mtd_request_count: number;
  quota_used_pct: number | null;
}

export interface HybrieSnapshot {
  customer_id: string;
  period_start: string;
  period_end: string;
  mtd: HybrieSnapshotMTD;
  license: HybrieSnapshotLicense | null;
  autumn_events: Array<Record<string, unknown>>;
  unmetered_event_count: number;
}

export const billingApi = {
  listProducts: async (params?: { business_profile_id?: string }): Promise<BillingProduct[]> => {
    const res = await apiClient.get('/api/v1/billing/products', { params });
    const payload = res.data as BillingProductsResponse;
    return Array.isArray(payload.products) ? payload.products : [];
  },

  getCustomer: async (params?: { business_profile_id?: string }): Promise<BillingCustomerResponse> => {
    const res = await apiClient.get('/api/v1/billing/customer', { params });
    return res.data as BillingCustomerResponse;
  },

  getHybrieSnapshot: async (businessProfileId: string): Promise<HybrieSnapshot> => {
    const res = await apiClient.get('/api/v1/billing/hybrie/snapshot', {
      params: { business_profile_id: businessProfileId },
    });
    return res.data as HybrieSnapshot;
  },

  checkout: async (request: BillingCheckoutRequest): Promise<BillingActionResponse> => {
    if (request.business_profile_id) {
      const response = await capabilitiesApi.execute({
        key: 'select_plan',
        scope: {
          businessProfileId: request.business_profile_id,
          opsDomain: 'finance_ops',
          mode: 'govern',
          modeContext: 'workspace',
        },
        args: {
          productId: request.product_id,
          productIds: request.product_ids,
          checkout: true,
          successUrl: request.success_url,
          options: request.options,
        },
        confirmed: true,
      });
      return (response.result.data || { url: null, data: {} }) as BillingActionResponse;
    }
    const res = await apiClient.post('/api/v1/billing/checkout', request);
    return res.data as BillingActionResponse;
  },

  attach: async (request: BillingAttachRequest): Promise<BillingActionResponse> => {
    if (request.business_profile_id) {
      const response = await capabilitiesApi.execute({
        key: 'select_plan',
        scope: {
          businessProfileId: request.business_profile_id,
          opsDomain: 'finance_ops',
          mode: 'govern',
          modeContext: 'workspace',
        },
        args: {
          productId: request.product_id,
          productIds: request.product_ids,
          checkout: false,
          options: request.options,
        },
        confirmed: true,
      });
      return (response.result.data || { url: null, data: {} }) as BillingActionResponse;
    }
    const res = await apiClient.post('/api/v1/billing/attach', request);
    return res.data as BillingActionResponse;
  },

  cancel: async (request: BillingCancelRequest): Promise<BillingActionResponse> => {
    if (request.business_profile_id) {
      const response = await capabilitiesApi.execute({
        key: 'cancel_plan',
        scope: {
          businessProfileId: request.business_profile_id,
          opsDomain: 'finance_ops',
          mode: 'govern',
          modeContext: 'workspace',
        },
        args: {
          productId: request.product_id,
          cancelImmediately: request.cancel_immediately,
        },
        confirmed: true,
      });
      return (response.result.data || { url: null, data: {} }) as BillingActionResponse;
    }
    const res = await apiClient.post('/api/v1/billing/cancel', request);
    return res.data as BillingActionResponse;
  },

  openPortal: async (request?: BillingPortalRequest): Promise<BillingPortalResponse> => {
    if (request?.business_profile_id) {
      const response = await capabilitiesApi.execute({
        key: 'open_billing_portal',
        scope: {
          businessProfileId: request.business_profile_id,
          opsDomain: 'finance_ops',
          mode: 'govern',
          modeContext: 'workspace',
        },
        args: {
          returnUrl: request.return_url,
        },
        confirmed: true,
      });
      return {
        customer_id: String(response.result.data?.customerId || ''),
        url: String(response.result.data?.url || ''),
      };
    }
    const res = await apiClient.post('/api/v1/billing/portal', request || {});
    return res.data as BillingPortalResponse;
  },

  adminGetCustomerSnapshot: async (customerId: string): Promise<BillingAdminCustomerSnapshot> => {
    const res = await apiClient.get(`/api/v1/billing/admin/customer/${encodeURIComponent(customerId)}`);
    return res.data as BillingAdminCustomerSnapshot;
  },

  adminGetCustomerEvents: async (
    customerId: string,
    params?: { feature_id?: string[]; limit?: number; offset?: number },
  ): Promise<BillingAdminCustomerEvents> => {
    const res = await apiClient.get(`/api/v1/billing/admin/customer/${encodeURIComponent(customerId)}/events`, {
      params,
    });
    return res.data as BillingAdminCustomerEvents;
  },

  adminGetBusinessUsageTelemetry: async (
    businessProfileId: string,
    params?: { feature_id?: string[]; events_limit?: number },
  ): Promise<BillingAdminUsageTelemetry> => {
    const res = await apiClient.get(
      `/api/v1/billing/admin/business/${encodeURIComponent(businessProfileId)}/usage`,
      { params },
    );
    return res.data as BillingAdminUsageTelemetry;
  },

  adminOpenCustomerPortal: async (
    customerId: string,
    payload?: { return_url?: string },
  ): Promise<BillingAdminPortalResponse> => {
    const res = await apiClient.post(
      `/api/v1/billing/admin/customer/${encodeURIComponent(customerId)}/portal`,
      payload || {},
    );
    return res.data as BillingAdminPortalResponse;
  },

  adminCreateCustomer: async (
    customerId: string,
    payload?: BillingAdminCreateCustomerRequest,
  ): Promise<BillingAdminCreateCustomerResponse> => {
    const res = await apiClient.post(
      `/api/v1/billing/admin/customer/${encodeURIComponent(customerId)}/create`,
      payload || {},
    );
    return res.data as BillingAdminCreateCustomerResponse;
  },

  adminCheckout: async (customerId: string, request: BillingCheckoutRequest): Promise<BillingActionResponse> => {
    const res = await apiClient.post(
      `/api/v1/billing/admin/customer/${encodeURIComponent(customerId)}/checkout`,
      request,
    );
    return res.data as BillingActionResponse;
  },

  adminAttach: async (customerId: string, request: BillingAttachRequest): Promise<BillingActionResponse> => {
    const res = await apiClient.post(
      `/api/v1/billing/admin/customer/${encodeURIComponent(customerId)}/attach`,
      request,
    );
    return res.data as BillingActionResponse;
  },

  adminCancel: async (customerId: string, request: BillingCancelRequest): Promise<BillingActionResponse> => {
    const res = await apiClient.post(
      `/api/v1/billing/admin/customer/${encodeURIComponent(customerId)}/cancel`,
      request,
    );
    return res.data as BillingActionResponse;
  },
};

const SCENARIO_TEXT: Record<string, string> = {
  scheduled: 'Plan Scheduled',
  active: 'Current Plan',
  renew: 'Renew',
  upgrade: 'Upgrade',
  new: 'Enable Plan',
  downgrade: 'Downgrade',
  cancel: 'Cancel Plan',
};

export const getPricingButtonText = (product: BillingProduct): string => {
  const { scenario, properties } = product;
  const { is_one_off, updateable, has_trial } = properties ?? {};
  const productId = String(product.id || '').trim().toLowerCase();
  const scenarioValue = String(scenario || '').trim().toLowerCase();

  if (productId === 'free') {
    if (scenarioValue === 'active' || scenarioValue === 'scheduled') return 'Current Plan';
    if (scenarioValue === 'new' || !scenarioValue) return 'Start Free';
  }
  if (has_trial) return 'Start Trial';
  if (scenario === 'active' && updateable) return 'Update';
  if (scenario === 'new' && is_one_off) return 'Purchase';

  return SCENARIO_TEXT[scenario ?? ''] ?? 'Enable Plan';
};

export const getConfirmationTexts = (
  result: BillingCheckoutResult,
): { title: string; message: string } => {
  const product = result.product;
  const currentProduct = result.current_product;
  const scenario = product?.scenario;
  const productName = product?.name || 'this plan';
  const currentProductName = currentProduct?.name || 'your current plan';
  const nextCycleDate = result.next_cycle?.starts_at
    ? new Date(result.next_cycle.starts_at).toLocaleDateString()
    : undefined;

  const isRecurring = !product?.properties?.is_one_off;

  if (scenario === 'new') {
    return isRecurring
      ? {
          title: `Subscribe to ${productName}`,
          message: `Subscribe to ${productName}. Charged immediately.`,
        }
      : {
          title: `Purchase ${productName}`,
          message: `Purchase ${productName}. Charged immediately.`,
        };
  }

  const confirmationText: Record<string, { title: string; message: string }> = {
    scheduled: {
      title: 'Already Scheduled',
      message: 'You already have this product scheduled.',
    },
    active: {
      title: 'Already Active',
      message: 'You are already subscribed to this product.',
    },
    renew: {
      title: 'Renew',
      message: `Renew your subscription to ${productName}.`,
    },
    upgrade: {
      title: `Upgrade to ${productName}`,
      message: `Upgrade to ${productName}. Your card will be charged immediately.`,
    },
    downgrade: {
      title: `Downgrade to ${productName}`,
      message: `${currentProductName} will be cancelled. ${productName} begins ${nextCycleDate ?? 'next cycle'}.`,
    },
    cancel: {
      title: 'Cancel',
      message: `Your subscription to ${currentProductName} will end ${nextCycleDate ?? 'at the end of cycle'}.`,
    },
  };

  return (
    confirmationText[scenario ?? ''] ?? {
      title: 'Change Subscription',
      message: 'You are about to change your subscription.',
    }
  );
};
