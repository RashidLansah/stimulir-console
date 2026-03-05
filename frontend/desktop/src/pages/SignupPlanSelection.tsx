import { useEffect, useMemo, useState } from 'react';
import { Navigate, useNavigate } from 'react-router-dom';
import { CheckCircle2, Loader2 } from 'lucide-react';

import { useAppDialog } from '@/components/ui/app-dialog';
import { useToast } from '@/components/ui/toaster';
import {
  billingApi,
  getConfirmationTexts,
  type BillingCustomerResponse,
  type BillingProduct,
} from '@/lib/api/billing';
import { hasCompletedPlanOnboarding, useAuth } from '@/lib/auth/auth-context';
import { useBusiness } from '@/lib/business-context';
import { cn } from '@/lib/utils';

const PRO_MONTHLY_PRODUCT_ID = 'pro';
const PRO_ANNUAL_PRODUCT_ID = 'pro-annual';

const isPrepaidProduct = (product: BillingProduct): boolean => {
  return Boolean((product.items || []).some((item) => String(item?.usage_model || '').toLowerCase() === 'prepaid'));
};

const isCoreSubscription = (product: BillingProduct): boolean => {
  return !product.is_add_on && !isPrepaidProduct(product);
};

const getActiveCorePlanId = (customer: Record<string, unknown> | null): string | null => {
  if (!customer) return null;
  const products = customer.products;
  if (!Array.isArray(products)) return null;
  const active = products
    .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === 'object'))
    .find((item) => {
      const status = String(item.status || '').toLowerCase();
      const isAddOn = Boolean(item.is_add_on);
      return (status === 'active' || status === 'scheduled') && !isAddOn;
    });
  if (!active) return null;
  const id = String(active.id || '').trim();
  return id || null;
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

export function SignupPlanSelection() {
  const navigate = useNavigate();
  const { alert, confirm } = useAppDialog();
  const { addToast } = useToast();
  const { user, loading, completePlanOnboarding } = useAuth();
  const { activeProfile, profiles, loading: loadingProfiles, setActiveProfile, refreshProfiles } = useBusiness();

  const [products, setProducts] = useState<BillingProduct[]>([]);
  const [customerSnapshot, setCustomerSnapshot] = useState<BillingCustomerResponse | null>(null);
  const [loadingBilling, setLoadingBilling] = useState(true);
  const [actingPlanId, setActingPlanId] = useState<string | null>(null);
  const [proBillingCycle, setProBillingCycle] = useState<'monthly' | 'annual'>('monthly');
  const [autoFinishing, setAutoFinishing] = useState(false);

  const selectedProfile = activeProfile || profiles[0] || null;
  const businessProfileId = selectedProfile?.id || null;

  useEffect(() => {
    if (!activeProfile && profiles.length > 0) {
      setActiveProfile(profiles[0]);
    }
  }, [activeProfile, profiles, setActiveProfile]);

  const coreProducts = useMemo(() => products.filter(isCoreSubscription), [products]);
  const freeProduct = useMemo(
    () => coreProducts.find((product) => String(product.id || '').toLowerCase() === 'free') || null,
    [coreProducts],
  );
  const proMonthlyProduct = useMemo(
    () => coreProducts.find((product) => String(product.id || '').toLowerCase() === PRO_MONTHLY_PRODUCT_ID) || null,
    [coreProducts],
  );
  const proAnnualProduct = useMemo(
    () => coreProducts.find((product) => String(product.id || '').toLowerCase() === PRO_ANNUAL_PRODUCT_ID) || null,
    [coreProducts],
  );
  const selectedProProduct = useMemo(() => {
    if (proBillingCycle === 'annual') return proAnnualProduct || proMonthlyProduct;
    return proMonthlyProduct || proAnnualProduct;
  }, [proBillingCycle, proAnnualProduct, proMonthlyProduct]);
  const activeCorePlanId = useMemo(
    () => getActiveCorePlanId(customerSnapshot?.customer || null),
    [customerSnapshot?.customer],
  );

  useEffect(() => {
    if (activeCorePlanId === PRO_ANNUAL_PRODUCT_ID) {
      setProBillingCycle('annual');
      return;
    }
    if (activeCorePlanId === PRO_MONTHLY_PRODUCT_ID) {
      setProBillingCycle('monthly');
    }
  }, [activeCorePlanId]);

  useEffect(() => {
    let mounted = true;
    const load = async () => {
      if (!businessProfileId) {
        if (!mounted) return;
        setProducts([]);
        setCustomerSnapshot(null);
        setLoadingBilling(false);
        return;
      }
      try {
        setLoadingBilling(true);
        const params = { business_profile_id: businessProfileId };
        const [plans, customer] = await Promise.all([billingApi.listProducts(params), billingApi.getCustomer(params)]);
        if (!mounted) return;
        setProducts(plans);
        setCustomerSnapshot(customer);
      } catch (error: any) {
        console.error('Failed to load onboarding plans:', error);
        if (!mounted) return;
        setProducts([]);
        setCustomerSnapshot(null);
        const detail = error?.response?.data?.detail;
        const msg =
          (typeof detail === 'string' ? detail : detail?.message) ||
          error?.message ||
          'Failed to load onboarding plans';
        addToast(msg, 'error');
      } finally {
        if (mounted) setLoadingBilling(false);
      }
    };

    void load();
    return () => {
      mounted = false;
    };
  }, [addToast, businessProfileId]);

  useEffect(() => {
    if (!user || hasCompletedPlanOnboarding(user) || autoFinishing) return;
    if (activeCorePlanId !== PRO_MONTHLY_PRODUCT_ID && activeCorePlanId !== PRO_ANNUAL_PRODUCT_ID) return;

    setAutoFinishing(true);
    void (async () => {
      try {
        await completePlanOnboarding(activeCorePlanId);
        navigate('/ops/finance', { replace: true });
      } catch (error) {
        console.error('Failed to complete plan onboarding after checkout return:', error);
        setAutoFinishing(false);
      }
    })();
  }, [activeCorePlanId, autoFinishing, completePlanOnboarding, navigate, user]);

  const finalizeSelection = async (planId: string) => {
    await completePlanOnboarding(planId);
    navigate('/ops/finance', { replace: true });
  };

  const handleSelectFree = async () => {
    if (!businessProfileId || !freeProduct) return;
    try {
      setActingPlanId('free');
      if (activeCorePlanId !== 'free') {
        await billingApi.attach({
          product_id: 'free',
          business_profile_id: businessProfileId,
        });
      }
      await finalizeSelection('free');
    } catch (error: any) {
      console.error('Failed to continue with free plan:', error);
      const detail = error?.response?.data?.detail;
      const msg =
        (typeof detail === 'string' ? detail : detail?.message) ||
        error?.message ||
        'Failed to select free plan';
      await alert({ title: 'Plan Selection Error', message: msg, confirmText: 'Close' });
    } finally {
      setActingPlanId(null);
    }
  };

  const handleSelectPro = async () => {
    if (!businessProfileId || !selectedProProduct) return;
    const selectedProductId = selectedProProduct.id;
    try {
      setActingPlanId(selectedProductId);
      const successUrl =
        typeof window !== 'undefined' ? `${window.location.origin}/signup/plan?source=checkout` : undefined;
      const checkoutResult = await billingApi.checkout({
        product_id: selectedProductId,
        business_profile_id: businessProfileId,
        success_url: successUrl,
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
        product_id: selectedProductId,
        business_profile_id: businessProfileId,
      });
      await finalizeSelection(selectedProductId);
    } catch (error: any) {
      console.error('Failed to select pro plan:', error);
      const detail = error?.response?.data?.detail;
      const msg =
        (typeof detail === 'string' ? detail : detail?.message) ||
        error?.message ||
        'Failed to start Pro';
      await alert({ title: 'Plan Selection Error', message: msg, confirmText: 'Close' });
    } finally {
      setActingPlanId(null);
    }
  };

  if (loading || loadingProfiles) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background">
        <div className="h-12 w-12 animate-spin rounded-full border-4 border-primary border-t-transparent" />
      </div>
    );
  }

  if (!user) return <Navigate to="/login" replace />;
  if (user.signup_status !== 'approved') return <Navigate to="/signup/status" replace />;
  if (hasCompletedPlanOnboarding(user)) return <Navigate to="/ops/finance" replace />;

  return (
    <div className="min-h-screen bg-gradient-to-b from-[#fffaf0] via-background to-[#fff5da] px-4 py-8">
      <div className="mx-auto w-full max-w-3xl space-y-5">
        <div className="rounded-2xl border border-[#c9a07a]/30 bg-card p-6 shadow-lg shadow-[#c9a07a]/10">
          <h1 className="text-2xl font-semibold text-foreground">Choose your plan</h1>
          <p className="mt-2 text-sm text-muted-foreground">
            Pick how you want to start. You can change this later from Business Billing.
          </p>
          {selectedProfile ? (
            <div className="mt-4 inline-flex items-center gap-2 rounded-full border border-border px-3 py-1 text-xs text-muted-foreground">
              <CheckCircle2 className="h-3.5 w-3.5 text-primary" />
              Business: <span className="font-medium text-foreground">{selectedProfile.name}</span>
            </div>
          ) : null}
        </div>

        {!businessProfileId ? (
          <div className="rounded-2xl border border-border bg-card p-6">
            <p className="text-sm text-muted-foreground">
              We could not find a business profile yet. Refresh your profiles, then continue.
            </p>
            <button
              type="button"
              className="mt-3 rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground hover:bg-secondary"
              onClick={() => void refreshProfiles()}
            >
              Reload Profiles
            </button>
          </div>
        ) : loadingBilling ? (
          <div className="flex h-40 items-center justify-center rounded-2xl border border-border bg-card">
            <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <div className="rounded-2xl border border-border bg-card p-5">
              <div className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Free</div>
              <div className="mt-2 text-2xl font-semibold text-foreground">£0</div>
              <ul className="mt-4 space-y-1.5 text-sm text-muted-foreground">
                <li>100 credits / month</li>
                <li>10 tasks per agent / day</li>
                <li>Priority support</li>
              </ul>
              <button
                type="button"
                className={cn(
                  'mt-5 inline-flex w-full items-center justify-center rounded-lg px-3 py-2 text-sm font-medium transition-colors',
                  actingPlanId === 'free'
                    ? 'cursor-not-allowed bg-muted text-muted-foreground'
                    : 'bg-secondary text-foreground hover:bg-secondary/80',
                )}
                disabled={actingPlanId === 'free'}
                onClick={() => void handleSelectFree()}
              >
                {actingPlanId === 'free' ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Continue with Free'}
              </button>
            </div>

            <div className="rounded-2xl border border-primary/30 bg-card p-5 shadow-sm shadow-primary/10">
              <div className="flex items-center justify-between gap-2">
                <div className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Pro</div>
                <span className="rounded-full bg-primary/10 px-2 py-0.5 text-[11px] font-medium text-primary">
                  Recommended
                </span>
              </div>
              <div className="mt-2 text-2xl font-semibold text-foreground">
                {selectedProProduct ? getRecurringPriceLabel(selectedProProduct) || 'Paid plan' : 'Paid plan'}
              </div>
              <ul className="mt-4 space-y-1.5 text-sm text-muted-foreground">
                <li>1,000 credits / month</li>
                <li>Unlimited tasks per agent</li>
                <li>Agent memory and priority support</li>
              </ul>
              <div className="mt-4">
                <label htmlFor="signup-pro-billing-cycle" className="mb-1 block text-[11px] uppercase tracking-wide text-muted-foreground">
                  Billing cycle
                </label>
                <select
                  id="signup-pro-billing-cycle"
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
              <button
                type="button"
                className={cn(
                  'mt-5 inline-flex w-full items-center justify-center rounded-lg px-3 py-2 text-sm font-medium transition-colors',
                  !selectedProProduct || actingPlanId === (selectedProProduct?.id || '')
                    ? 'cursor-not-allowed bg-muted text-muted-foreground'
                    : 'bg-primary text-primary-foreground hover:bg-primary/90',
                )}
                disabled={!selectedProProduct || actingPlanId === (selectedProProduct?.id || '')}
                onClick={() => void handleSelectPro()}
              >
                {selectedProProduct && actingPlanId === selectedProProduct.id ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  'Start Pro Trial'
                )}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
