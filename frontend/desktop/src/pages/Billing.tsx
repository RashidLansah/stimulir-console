import { useCallback, useEffect, useMemo, useState } from 'react';
import { Loader2 } from 'lucide-react';

import { Badge } from '@/components/ui/badge';
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from '@/components/ui/card';
import { useAppDialog } from '@/components/ui/app-dialog';
import { useToast } from '@/components/ui/toaster';
import { useBusiness } from '@/lib/business-context';
import {
  billingApi,
  getConfirmationTexts,
  getPricingButtonText,
  type BillingCustomerResponse,
  type BillingOption,
  type BillingProduct,
  type HybrieSnapshot,
} from '@/lib/api/billing';
import { HybrieUsagePanel } from '@/components/billing/HybrieUsagePanel';
import { cn } from '@/lib/utils';

const PRODUCT_ORDER = ['free', 'pro', 'pro-annual', 'unlimited', 'starter-pack', 'plus-pack', 'power-pack'];
const PRO_MONTHLY_PRODUCT_ID = 'pro';
const PRO_ANNUAL_PRODUCT_ID = 'pro-annual';
const CASH_ADDON_PRODUCT_ID = 'unlimited';

const sortProducts = (products: BillingProduct[]): BillingProduct[] => {
  return [...products].sort((a, b) => {
    const aIdx = PRODUCT_ORDER.indexOf(a.id);
    const bIdx = PRODUCT_ORDER.indexOf(b.id);
    const aRank = aIdx >= 0 ? aIdx : Number.MAX_SAFE_INTEGER;
    const bRank = bIdx >= 0 ? bIdx : Number.MAX_SAFE_INTEGER;
    if (aRank !== bRank) return aRank - bRank;
    return a.name.localeCompare(b.name);
  });
};

const isCreditPack = (product: BillingProduct): boolean => {
  return Boolean((product.items || []).some((item) => String(item?.usage_model || '').toLowerCase() === 'prepaid'));
};

const buildPrepaidOptions = (product: BillingProduct): BillingOption[] => {
  const prepaidItem = (product.items || []).find((item) => {
    return String(item?.usage_model || '').toLowerCase() === 'prepaid' && typeof item?.feature_id === 'string';
  });
  if (!prepaidItem || !prepaidItem.feature_id) return [];
  const quantity = Number(prepaidItem.billing_units || 0);
  if (!Number.isFinite(quantity) || quantity <= 0) return [];
  return [{ feature_id: prepaidItem.feature_id, quantity }];
};

const formatPreviewTotal = (total?: number, currency?: string): string | null => {
  if (typeof total !== 'number' || Number.isNaN(total)) return null;
  const safeCurrency = String(currency || 'GBP').trim().toUpperCase() || 'GBP';
  try {
    return new Intl.NumberFormat(safeCurrency === 'GBP' ? 'en-GB' : undefined, {
      style: 'currency',
      currency: safeCurrency,
    }).format(total);
  } catch {
    return `${safeCurrency} ${total.toFixed(2)}`;
  }
};

const formatUsageBalance = (value: unknown): string => {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) return '∞';
    return new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(value);
  }
  if (typeof value === 'string') {
    const trimmed = value.trim();
    if (!trimmed) return '—';
    const lowered = trimmed.toLowerCase();
    if (lowered === 'inf' || lowered === 'infinity' || lowered === 'unlimited' || lowered === '∞') return '∞';
    const numeric = Number(trimmed);
    if (Number.isFinite(numeric)) return new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(numeric);
    return trimmed;
  }
  return '—';
};

const isCurrentPlanScenario = (scenario?: string | null): boolean => {
  const value = String(scenario || '').toLowerCase();
  return value === 'active' || value === 'scheduled';
};

const formatScenarioLabel = (scenario?: string | null): string => {
  const value = String(scenario || '').trim();
  if (!value) return 'New';
  return value.charAt(0).toUpperCase() + value.slice(1);
};

const getPrepaidPackUnits = (product: BillingProduct): number | null => {
  const prepaidItem = (product.items || []).find((item) => String(item?.usage_model || '').toLowerCase() === 'prepaid');
  const units = Number(prepaidItem?.billing_units || 0);
  if (!Number.isFinite(units) || units <= 0) return null;
  return units;
};

const getPrepaidPackPriceLabel = (product: BillingProduct): string | null => {
  const prepaidItem = (product.items || []).find((item) => String(item?.usage_model || '').toLowerCase() === 'prepaid');
  if (!prepaidItem) return null;

  const display = prepaidItem.display;
  if (display && typeof display === 'object' && !Array.isArray(display)) {
    const primaryText = (display as Record<string, unknown>).primary_text;
    if (typeof primaryText === 'string' && primaryText.trim()) {
      const normalized = primaryText.trim();
      const perIdx = normalized.toLowerCase().indexOf(' per ');
      return (perIdx > 0 ? normalized.slice(0, perIdx) : normalized).trim();
    }
  }

  const amount = Number(prepaidItem.price || 0);
  if (!Number.isFinite(amount) || amount <= 0) return null;
  return new Intl.NumberFormat('en-GB', { style: 'currency', currency: 'GBP' }).format(amount);
};

const getRecurringPriceLabel = (product: BillingProduct | null): string | null => {
  if (!product) return null;
  const priceItem = (product.items || []).find((item) => {
    const amount = Number(item?.price);
    return Number.isFinite(amount) && amount > 0;
  });
  if (!priceItem) return null;

  const display = priceItem.display;
  if (display && typeof display === 'object' && !Array.isArray(display)) {
    const primaryText = (display as Record<string, unknown>).primary_text;
    const secondaryText = (display as Record<string, unknown>).secondary_text;
    const primary = typeof primaryText === 'string' ? primaryText.trim() : '';
    const secondary = typeof secondaryText === 'string' ? secondaryText.trim() : '';
    if (primary && secondary) return `${primary} ${secondary}`;
    if (primary) return primary;
  }

  const amount = Number(priceItem.price);
  const interval = String(priceItem.interval || '').toLowerCase();
  const cycle = interval === 'year' ? 'year' : interval === 'month' ? 'month' : interval;
  const formatted = new Intl.NumberFormat('en-GB', { style: 'currency', currency: 'GBP' }).format(amount);
  if (!cycle) return formatted;
  return `${formatted} / ${cycle}`;
};

const getDisplayProductName = (product: BillingProduct | ActiveCustomerProduct): string => {
  const id = String(product.id || '').trim().toLowerCase();
  if (id === CASH_ADDON_PRODUCT_ID) return 'Cash';
  if (id === PRO_ANNUAL_PRODUCT_ID) return 'Pro (Annual)';
  return String(product.name || product.id || 'Unknown').trim();
};

const getFeatureBalance = (customer: Record<string, unknown> | null, featureId: string): string => {
  if (!customer) return '—';
  const features = customer.features;
  if (!features || typeof features !== 'object' || Array.isArray(features)) return '—';
  const feature = (features as Record<string, unknown>)[featureId];
  if (feature === null || feature === undefined) return '—';

  if (typeof feature === 'object' && !Array.isArray(feature)) {
    const featureObj = feature as Record<string, unknown>;
    if (featureObj.unlimited === true) {
      return '∞';
    }
    const candidate =
      featureObj.balance ??
      featureObj.remaining ??
      featureObj.value ??
      featureObj.included_usage ??
      null;
    return formatUsageBalance(candidate);
  }
  return formatUsageBalance(feature);
};

interface BillingPlansPanelProps {
  businessProfileId?: string | null;
  businessProfileName?: string | null;
  embedded?: boolean;
}

type ActiveCustomerProduct = {
  id: string;
  name: string;
  status: string;
  isAddOn: boolean;
  quantity?: number | null;
};

type BillingTabView = 'subscription' | 'inference';

const getActiveCustomerProducts = (customer: Record<string, unknown> | null): ActiveCustomerProduct[] => {
  if (!customer) return [];
  const products = customer.products;
  if (!Array.isArray(products)) return [];

  const activeStatuses = new Set(['active', 'scheduled']);
  return products
    .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === 'object'))
    .map((item) => {
      const quantityRaw = Number(item.quantity);
      return {
        id: String(item.id || '').trim(),
        name: String(item.name || item.id || 'Unknown').trim(),
        status: String(item.status || '').toLowerCase(),
        isAddOn: Boolean(item.is_add_on),
        quantity: Number.isFinite(quantityRaw) ? quantityRaw : null,
      };
    })
    .filter((item) => item.id && activeStatuses.has(item.status));
};

export function BillingPlansPanel({
  businessProfileId,
  businessProfileName,
  embedded = false,
}: BillingPlansPanelProps) {
  const { addToast } = useToast();
  const { confirm, alert } = useAppDialog();

  const [products, setProducts] = useState<BillingProduct[]>([]);
  const [customerSnapshot, setCustomerSnapshot] = useState<BillingCustomerResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [actingProductId, setActingProductId] = useState<string | null>(null);
  const [openingPortal, setOpeningPortal] = useState(false);
  const [billingTab, setBillingTab] = useState<BillingTabView>('subscription');
  const [hybrieSnapshot, setHybrieSnapshot] = useState<HybrieSnapshot | null>(null);
  const [hybrieLoading, setHybrieLoading] = useState(false);
  const [hybrieError, setHybrieError] = useState<string | undefined>(undefined);

  const billingParams = useMemo(
    () => (businessProfileId ? { business_profile_id: businessProfileId } : undefined),
    [businessProfileId],
  );

  useEffect(() => {
    let mounted = true;
    const load = async () => {
      if (!businessProfileId) {
        if (!mounted) return;
        setProducts([]);
        setCustomerSnapshot(null);
        setLoading(false);
        return;
      }
      setLoading(true);
      const [productsResult, customerResult] = await Promise.allSettled([
        billingApi.listProducts(billingParams),
        billingApi.getCustomer(billingParams),
      ]);
      if (!mounted) return;

      if (productsResult.status === 'fulfilled') {
        setProducts(sortProducts(productsResult.value));
      } else {
        console.error('Failed to load billing plans:', productsResult.reason);
        const error: any = productsResult.reason;
        const detail = error?.response?.data?.detail;
        const msg =
          (typeof detail === 'string' ? detail : detail?.message) ||
          error?.message ||
          'Failed to load billing plans';
        addToast(msg, 'error');
      }

      if (customerResult.status === 'fulfilled') {
        setCustomerSnapshot(customerResult.value);
      } else {
        console.error('Failed to load billing customer snapshot:', customerResult.reason);
        setCustomerSnapshot(null);
      }

      setLoading(false);
    };

    void load();
    return () => {
      mounted = false;
    };
  }, [billingParams, addToast]);

  const loadHybrieSnapshot = useCallback(async () => {
    if (!businessProfileId) {
      setHybrieSnapshot(null);
      setHybrieError(undefined);
      setHybrieLoading(false);
      return;
    }
    setHybrieLoading(true);
    setHybrieError(undefined);
    try {
      const data = await billingApi.getHybrieSnapshot(businessProfileId);
      setHybrieSnapshot(data);
    } catch (error: any) {
      console.error('Failed to load HybrIE inference snapshot:', error);
      const detail = error?.response?.data?.detail;
      const msg =
        (typeof detail === 'string' ? detail : detail?.message) ||
        error?.message ||
        'Failed to load HybrIE inference snapshot';
      setHybrieSnapshot(null);
      setHybrieError(msg);
    } finally {
      setHybrieLoading(false);
    }
  }, [businessProfileId]);

  // Fetch the snapshot whenever the user switches to the Inference tab and a
  // business profile is selected. Also re-fetches when the active business
  // changes while already on the Inference tab.
  useEffect(() => {
    if (billingTab !== 'inference') return;
    void loadHybrieSnapshot();
  }, [billingTab, loadHybrieSnapshot]);

  // Clear any previously loaded snapshot when the active profile changes so
  // we don't briefly render stale data for a different business.
  useEffect(() => {
    setHybrieSnapshot(null);
    setHybrieError(undefined);
  }, [businessProfileId]);

  const hasProducts = products.length > 0;
  const activeCustomerProducts = useMemo(
    () => getActiveCustomerProducts(customerSnapshot?.customer || null),
    [customerSnapshot?.customer],
  );
  const activeCustomerProductIds = useMemo(
    () => new Set(activeCustomerProducts.map((product) => product.id)),
    [activeCustomerProducts],
  );
  const subscriptionProducts = useMemo(
    () => products.filter((product) => !isCreditPack(product)),
    [products],
  );
  const creditPackProducts = useMemo(
    () => products.filter((product) => isCreditPack(product)),
    [products],
  );
  const coreSubscriptionProducts = useMemo(
    () => subscriptionProducts.filter((product) => !product.is_add_on),
    [subscriptionProducts],
  );
  const freeProduct = useMemo(
    () => coreSubscriptionProducts.find((product) => product.id === 'free') || null,
    [coreSubscriptionProducts],
  );
  const proMonthlyProduct = useMemo(
    () => coreSubscriptionProducts.find((product) => product.id === PRO_MONTHLY_PRODUCT_ID) || null,
    [coreSubscriptionProducts],
  );
  const proAnnualProduct = useMemo(
    () => coreSubscriptionProducts.find((product) => product.id === PRO_ANNUAL_PRODUCT_ID) || null,
    [coreSubscriptionProducts],
  );
  const [proBillingCycle, setProBillingCycle] = useState<'monthly' | 'annual'>('monthly');
  const selectedProProduct = useMemo(() => {
    if (proBillingCycle === 'annual') return proAnnualProduct || proMonthlyProduct;
    return proMonthlyProduct || proAnnualProduct;
  }, [proBillingCycle, proMonthlyProduct, proAnnualProduct]);
  const otherCoreProducts = useMemo(
    () =>
      coreSubscriptionProducts.filter((product) => {
        return !['free', PRO_MONTHLY_PRODUCT_ID, PRO_ANNUAL_PRODUCT_ID].includes(product.id);
      }),
    [coreSubscriptionProducts],
  );
  const currentPlanProducts = useMemo(() => {
    const byCustomerStatus = activeCustomerProducts.filter((product) => !product.isAddOn);
    if (byCustomerStatus.length > 0) return byCustomerStatus;
    return coreSubscriptionProducts
      .filter((product) => isCurrentPlanScenario(product.scenario))
      .map((product) => ({
        id: product.id,
        name: product.name,
        status: String(product.scenario || ''),
        isAddOn: Boolean(product.is_add_on),
        quantity: null,
      }));
  }, [activeCustomerProducts, coreSubscriptionProducts]);
  const activeAddOnProducts = useMemo(
    () => activeCustomerProducts.filter((product) => product.isAddOn),
    [activeCustomerProducts],
  );
  const hasCashAddOn = useMemo(
    () => activeCustomerProducts.some((product) => product.id === CASH_ADDON_PRODUCT_ID),
    [activeCustomerProducts],
  );

  useEffect(() => {
    if (activeCustomerProductIds.has(PRO_ANNUAL_PRODUCT_ID)) {
      setProBillingCycle('annual');
      return;
    }
    if (activeCustomerProductIds.has(PRO_MONTHLY_PRODUCT_ID)) {
      setProBillingCycle('monthly');
    }
  }, [activeCustomerProductIds]);

  const refreshBillingData = async () => {
    if (!businessProfileId) {
      setProducts([]);
      setCustomerSnapshot(null);
      return;
    }
    const [refreshedProducts, refreshedCustomer] = await Promise.all([
      billingApi.listProducts(billingParams),
      billingApi.getCustomer(billingParams),
    ]);
    setProducts(sortProducts(refreshedProducts));
    setCustomerSnapshot(refreshedCustomer);
  };

  const handleProductAction = async (product: BillingProduct) => {
    if (!businessProfileId) {
      await alert({
        title: 'Billing Error',
        message: 'Select a business profile before updating billing.',
        confirmText: 'Close',
      });
      return;
    }
    const productId = String(product.id || '').trim();
    if (!productId) return;

    const options = buildPrepaidOptions(product);
    const successUrl = typeof window !== 'undefined' ? window.location.href : undefined;

    try {
      setActingProductId(productId);

      if ((product.scenario || '').toLowerCase() === 'cancel') {
        const approved = await confirm({
          title: `Cancel ${product.name}`,
          message: `End billing for ${product.name}.`,
          confirmText: 'Cancel Plan',
          cancelText: 'Keep Plan',
          destructive: true,
        });
        if (!approved) return;
        await billingApi.cancel({
          product_id: productId,
          business_profile_id: businessProfileId || undefined,
        });
        addToast('Plan cancellation updated', 'success');
        await refreshBillingData();
        return;
      }

      const checkoutResult = await billingApi.checkout({
        product_id: productId,
        success_url: successUrl,
        options: options.length > 0 ? options : undefined,
        business_profile_id: businessProfileId || undefined,
      });

      if (checkoutResult.url) {
        window.location.href = checkoutResult.url;
        return;
      }

      const texts = getConfirmationTexts(checkoutResult.data);
      const amountText = formatPreviewTotal(checkoutResult.data.total, checkoutResult.data.currency);
      const approved = await confirm({
        title: texts.title,
        message: amountText ? `${texts.message}\n\nTotal: ${amountText}` : texts.message,
        confirmText: 'Confirm',
      });
      if (!approved) return;

      await billingApi.attach({
        product_id: productId,
        options: options.length > 0 ? options : undefined,
        business_profile_id: businessProfileId || undefined,
      });
      addToast('Billing updated successfully', 'success');
      await refreshBillingData();
    } catch (error: any) {
      console.error('Billing action failed:', error);
      const detail = error?.response?.data?.detail;
      const msg =
        (typeof detail === 'string' ? detail : detail?.message) ||
        error?.message ||
        'Billing action failed';
      await alert({ title: 'Billing Error', message: msg, confirmText: 'Close' });
    } finally {
      setActingProductId(null);
    }
  };

  const handleOpenBillingPortal = async () => {
    if (!businessProfileId) {
      await alert({
        title: 'Billing Error',
        message: 'Select a business profile before opening billing portal.',
        confirmText: 'Close',
      });
      return;
    }
    try {
      setOpeningPortal(true);
      const result = await billingApi.openPortal({
        business_profile_id: businessProfileId || undefined,
        return_url: typeof window !== 'undefined' ? window.location.href : undefined,
      });
      if (!result?.url) {
        await alert({
          title: 'Billing Error',
          message: 'Billing portal URL not returned by provider.',
          confirmText: 'Close',
        });
        return;
      }
      window.location.href = result.url;
    } catch (error: any) {
      const detail = error?.response?.data?.detail;
      const msg =
        (typeof detail === 'string' ? detail : detail?.message) ||
        error?.message ||
        'Failed to open billing portal';
      await alert({ title: 'Billing Error', message: msg, confirmText: 'Close' });
    } finally {
      setOpeningPortal(false);
    }
  };

  const renderBillingTabs = () => (
    <div className="mt-3 inline-flex rounded-full border border-border bg-secondary/30 p-1 text-xs">
      {[
        { key: 'subscription' as BillingTabView, label: 'Console subscription' },
        { key: 'inference' as BillingTabView, label: 'Inference usage' },
      ].map((tab) => (
        <button
          key={tab.key}
          type="button"
          onClick={() => setBillingTab(tab.key)}
          className={cn(
            'rounded-full px-3 py-1.5 transition-colors',
            billingTab === tab.key
              ? 'bg-background text-foreground shadow-sm'
              : 'text-muted-foreground hover:text-foreground',
          )}
        >
          {tab.label}
        </button>
      ))}
    </div>
  );

  return (
    <div className={cn('w-full', embedded ? 'space-y-4' : 'mx-auto max-w-6xl px-4 py-5 sm:px-6 sm:py-6')}>
      <div className="rounded-xl border border-border bg-card p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-foreground">Business Billing</h3>
            <p className="text-xs text-muted-foreground">{businessProfileName || 'No business selected'}</p>
          </div>
          {currentPlanProducts.length > 0 ? (
            <div className="flex flex-wrap items-center justify-end gap-1.5">
              {currentPlanProducts.map((plan) => (
                <Badge key={plan.id} variant="outline" className="text-xs">
                  Plan: {getDisplayProductName(plan)}
                </Badge>
              ))}
            </div>
          ) : null}
        </div>
        {renderBillingTabs()}
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <button
            type="button"
            className={cn(
              'inline-flex items-center justify-center rounded-lg px-3 py-2 text-sm font-medium transition-colors',
              openingPortal || !businessProfileId
                ? 'cursor-not-allowed bg-muted text-muted-foreground'
                : 'border border-border bg-background text-foreground hover:bg-secondary',
            )}
            onClick={() => void handleOpenBillingPortal()}
            disabled={openingPortal || !businessProfileId}
          >
            {openingPortal ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Manage Payment Methods'}
          </button>
          <p className="text-xs text-muted-foreground">
            Remove or update saved cards in secure billing portal. If a paid plan is active, downgrade/cancel first.
          </p>
        </div>
      </div>

      {billingTab === 'inference' ? (
        !businessProfileId ? (
          <div className="rounded-xl border border-border bg-card p-6 text-sm text-muted-foreground">
            Select a business profile to load HybrIE inference usage.
          </div>
        ) : (
          <HybrieUsagePanel snapshot={hybrieSnapshot} loading={hybrieLoading} error={hybrieError} />
        )
      ) : (
        <>
          <div className="rounded-xl border border-border bg-card p-4">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-foreground">Usage & Balances</h3>
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="rounded-lg border border-border/70 bg-secondary/20 px-3 py-2">
                <div className="text-[11px] uppercase tracking-wide text-muted-foreground">Credits Remaining</div>
                <div className="mt-1 text-lg font-semibold text-foreground">
                  {getFeatureBalance(customerSnapshot?.customer || null, 'credits')}
                </div>
              </div>
              <div className="rounded-lg border border-border/70 bg-secondary/20 px-3 py-2">
                <div className="text-[11px] uppercase tracking-wide text-muted-foreground">Tasks Per Agent Remaining</div>
                <div className="mt-1 text-lg font-semibold text-foreground">
                  {hasCashAddOn ? '∞' : getFeatureBalance(customerSnapshot?.customer || null, 'tasks_per_agent')}
                </div>
              </div>
            </div>
            {activeAddOnProducts.length > 0 ? (
              <div className="mt-3 rounded-lg border border-border/70 bg-secondary/20 px-3 py-2">
                <div className="text-[11px] uppercase tracking-wide text-muted-foreground">Active Add-on Impact</div>
                <div className="mt-1 flex flex-wrap items-center gap-1.5">
                  {activeAddOnProducts.map((plan) => (
                    <Badge key={`usage-addon-${plan.id}`} variant="outline" className="text-xs">
                      {getDisplayProductName(plan)}
                      {typeof plan.quantity === 'number' && plan.quantity > 1 ? ` x${plan.quantity}` : ''}
                      {plan.id === CASH_ADDON_PRODUCT_ID ? ' - Unlimited tasks per agent' : ' - Enabled'}
                    </Badge>
                  ))}
                </div>
              </div>
            ) : null}
          </div>

          {!businessProfileId ? (
            <div className="rounded-xl border border-border bg-card p-6 text-sm text-muted-foreground">
              Select a business profile to load billing plans.
            </div>
          ) : loading ? (
            <div className="flex h-40 items-center justify-center rounded-xl border border-border bg-card">
              <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
            </div>
          ) : !hasProducts ? (
            <div className="rounded-xl border border-border bg-card p-6 text-sm text-muted-foreground">
              No Stimulir plans returned. Ensure billing plans are configured for this environment and this customer is provisioned in Autumn.
            </div>
          ) : (
            <div className="space-y-4">
              <div className="rounded-xl border border-border bg-card p-4">
                <div className="mb-3 flex items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold text-foreground">Subscription Plans</h3>
                  <p className="text-xs text-muted-foreground">Choose one core plan for this business.</p>
                </div>
                <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
                  {freeProduct ? (
                    <Card key={freeProduct.id} className="border-border">
                      <CardHeader className="pb-3">
                        <CardTitle className="flex items-center justify-between gap-2 text-base">
                          <span>{freeProduct.name}</span>
                          <Badge variant="outline" className="text-[11px]">
                            {activeCustomerProductIds.has(freeProduct.id) ? 'Active' : formatScenarioLabel(freeProduct.scenario)}
                          </Badge>
                        </CardTitle>
                      </CardHeader>
                      <CardFooter>
                        <button
                          type="button"
                          className={cn(
                            'inline-flex w-full items-center justify-center rounded-lg px-3 py-2 text-sm font-medium transition-colors',
                            actingProductId === freeProduct.id || activeCustomerProductIds.has(freeProduct.id)
                              ? 'cursor-not-allowed bg-muted text-muted-foreground'
                              : 'bg-primary text-primary-foreground hover:bg-primary/90'
                          )}
                          disabled={actingProductId === freeProduct.id || activeCustomerProductIds.has(freeProduct.id)}
                          onClick={() => void handleProductAction(freeProduct)}
                        >
                          {actingProductId === freeProduct.id ? (
                            <Loader2 className="h-4 w-4 animate-spin" />
                          ) : activeCustomerProductIds.has(freeProduct.id) ? (
                            'Current Plan'
                          ) : (
                            getPricingButtonText(freeProduct)
                          )}
                        </button>
                      </CardFooter>
                    </Card>
                  ) : null}

                  {selectedProProduct ? (
                    <Card key={`pro-card-${selectedProProduct.id}`} className="border-border">
                      <CardHeader className="pb-3">
                        <CardTitle className="flex items-center justify-between gap-2 text-base">
                          <span>Pro</span>
                          <Badge variant="outline" className="text-[11px]">
                            {activeCustomerProductIds.has(PRO_MONTHLY_PRODUCT_ID) || activeCustomerProductIds.has(PRO_ANNUAL_PRODUCT_ID)
                              ? 'Active'
                              : formatScenarioLabel(selectedProProduct.scenario)}
                          </Badge>
                        </CardTitle>
                      </CardHeader>
                      <CardContent className="space-y-2 text-xs text-muted-foreground">
                        <div>
                          <label
                            htmlFor="pro-billing-cycle"
                            className="mb-1 block text-[11px] uppercase tracking-wide text-muted-foreground"
                          >
                            Billing Cycle
                          </label>
                          <select
                            id="pro-billing-cycle"
                            value={proBillingCycle}
                            onChange={(event) => setProBillingCycle(event.target.value === 'annual' ? 'annual' : 'monthly')}
                            className="w-full rounded-md border border-border bg-background px-2 py-1.5 text-sm text-foreground outline-none"
                          >
                            {proMonthlyProduct ? (
                              <option value="monthly">
                                Monthly{getRecurringPriceLabel(proMonthlyProduct) ? ` (${getRecurringPriceLabel(proMonthlyProduct)})` : ''}
                              </option>
                            ) : null}
                            {proAnnualProduct ? (
                              <option value="annual">
                                Annual{getRecurringPriceLabel(proAnnualProduct) ? ` (${getRecurringPriceLabel(proAnnualProduct)})` : ''}
                              </option>
                            ) : null}
                          </select>
                        </div>
                      </CardContent>
                      <CardFooter>
                        <button
                          type="button"
                          className={cn(
                            'inline-flex w-full items-center justify-center rounded-lg px-3 py-2 text-sm font-medium transition-colors',
                            actingProductId === selectedProProduct.id || activeCustomerProductIds.has(selectedProProduct.id)
                              ? 'cursor-not-allowed bg-muted text-muted-foreground'
                              : 'bg-primary text-primary-foreground hover:bg-primary/90'
                          )}
                          disabled={actingProductId === selectedProProduct.id || activeCustomerProductIds.has(selectedProProduct.id)}
                          onClick={() => void handleProductAction(selectedProProduct)}
                        >
                          {actingProductId === selectedProProduct.id ? (
                            <Loader2 className="h-4 w-4 animate-spin" />
                          ) : activeCustomerProductIds.has(selectedProProduct.id) ? (
                            'Current Plan'
                          ) : (
                            getPricingButtonText(selectedProProduct)
                          )}
                        </button>
                      </CardFooter>
                    </Card>
                  ) : null}

                  {otherCoreProducts.map((product) => {
                    const isBusy = actingProductId === product.id;
                    const isActiveForCustomer = activeCustomerProductIds.has(product.id);
                    const disabled = isBusy || isActiveForCustomer;
                    const buttonLabel = isActiveForCustomer ? 'Current Plan' : getPricingButtonText(product);

                    return (
                      <Card key={product.id} className="border-border">
                        <CardHeader className="pb-3">
                          <CardTitle className="flex items-center justify-between gap-2 text-base">
                            <span>{getDisplayProductName(product)}</span>
                            <Badge variant="outline" className="text-[11px]">
                              {isActiveForCustomer ? 'Active' : formatScenarioLabel(product.scenario)}
                            </Badge>
                          </CardTitle>
                        </CardHeader>
                        <CardFooter>
                          <button
                            type="button"
                            className={cn(
                              'inline-flex w-full items-center justify-center rounded-lg px-3 py-2 text-sm font-medium transition-colors',
                              disabled
                                ? 'cursor-not-allowed bg-muted text-muted-foreground'
                                : 'bg-primary text-primary-foreground hover:bg-primary/90'
                            )}
                            disabled={disabled}
                            onClick={() => void handleProductAction(product)}
                          >
                            {isBusy ? <Loader2 className="h-4 w-4 animate-spin" /> : buttonLabel}
                          </button>
                        </CardFooter>
                      </Card>
                    );
                  })}
                </div>
              </div>

              {creditPackProducts.length > 0 ? (
                <div className="rounded-xl border border-border bg-card p-4">
                  <div className="mb-3 flex items-center justify-between gap-2">
                    <h3 className="text-sm font-semibold text-foreground">Credit Packs</h3>
                    <p className="text-xs text-muted-foreground">One-off prepaid top-ups.</p>
                  </div>
                  <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
                    {creditPackProducts.map((product) => {
                      const isBusy = actingProductId === product.id;
                      const isActiveForCustomer = activeCustomerProductIds.has(product.id);
                      const buttonLabel = getPricingButtonText(product);
                      const packUnits = getPrepaidPackUnits(product);
                      const packPrice = getPrepaidPackPriceLabel(product);

                      return (
                        <Card key={product.id} className="border-border">
                          <CardHeader className="pb-3">
                            <CardTitle className="flex items-center justify-between gap-2 text-base">
                              <span>{product.name}</span>
                              <Badge variant="outline" className="text-[11px]">
                                {isActiveForCustomer ? 'Active' : formatScenarioLabel(product.scenario)}
                              </Badge>
                            </CardTitle>
                          </CardHeader>
                          <CardContent className="space-y-1 text-xs text-muted-foreground">
                            {packPrice ? (
                              <div>
                                One-off price: <span className="font-medium text-foreground">{packPrice}</span>
                              </div>
                            ) : null}
                            {packUnits ? <div>{packUnits.toLocaleString()} credits</div> : null}
                          </CardContent>
                          <CardFooter>
                            <button
                              type="button"
                              className={cn(
                                'inline-flex w-full items-center justify-center rounded-lg px-3 py-2 text-sm font-medium transition-colors',
                                isBusy
                                  ? 'cursor-not-allowed bg-muted text-muted-foreground'
                                  : 'bg-primary text-primary-foreground hover:bg-primary/90'
                              )}
                              disabled={isBusy}
                              onClick={() => void handleProductAction(product)}
                            >
                              {isBusy ? <Loader2 className="h-4 w-4 animate-spin" /> : buttonLabel}
                            </button>
                          </CardFooter>
                        </Card>
                      );
                    })}
                  </div>
                </div>
              ) : null}
            </div>
          )}
        </>
      )}
    </div>
  );
}

export function BillingPage() {
  const { activeProfile } = useBusiness();

  return (
    <div className="finance-ops-theme min-h-screen bg-background">
      <BillingPlansPanel
        businessProfileId={activeProfile?.id ?? null}
        businessProfileName={activeProfile?.name ?? null}
      />
    </div>
  );
}
