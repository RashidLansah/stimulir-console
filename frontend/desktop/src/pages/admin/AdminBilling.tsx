import { useEffect, useMemo, useState } from 'react';
import {
  ArrowLeft,
  ChevronDown,
  ChevronRight,
  Copy,
  DollarSign,
  ExternalLink,
  Loader2,
  RefreshCw,
  Search,
  ServerCog,
  ShieldCheck,
} from 'lucide-react';
import { useNavigate } from 'react-router-dom';

import { UserProfile } from '@/components/auth/UserProfile';
import { Badge } from '@/components/ui/badge';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { useAppDialog } from '@/components/ui/app-dialog';
import { useToast } from '@/components/ui/toaster';
import apiClient from '@/lib/api/client';
import {
  billingApi,
  getConfirmationTexts,
  type BillingAdminCustomerEvents,
  type BillingAdminCustomerSnapshot,
  type BillingAdminUsageTelemetry,
  type BillingUsageMetric,
  type HybrieSnapshot,
} from '@/lib/api/billing';
import {
  approveLicense,
  createLicense,
  listLicenses,
  rotateLicenseKey,
  type License,
  type LicenseSecretResponse,
} from '@/lib/api/licenses';
import { HybrieUsagePanel } from '@/components/billing/HybrieUsagePanel';
import { cn } from '@/lib/utils';

type AdminBusinessRow = {
  id: string;
  name: string;
  owner_user_id?: string | null;
  owner_email?: string | null;
  member_count: number;
  task_count: number;
};

const DEFAULT_FEATURES = ['credits', 'tasks_per_agent'];
const DEFAULT_MANUAL_PLAN_IDS = [
  'free',
  'pro',
  'pro-annual',
  'unlimited',
  'starter-pack',
  'plus-pack',
  'power-pack',
];

type BillingView = 'subscription' | 'hybrie';

const HYBRIE_RELEASE_TAG = '0.1.51';

const HYBRIE_RUNTIME_ROLES = [
  {
    label: 'Planner',
    image: `ghcr.io/tosi-n/hybrie-planner:${HYBRIE_RELEASE_TAG}`,
    detail: 'Routes cost, modality, tenant policy and adaptive local/cloud decisions.',
  },
  {
    label: 'Server',
    image: `ghcr.io/tosi-n/hybrie-server:${HYBRIE_RELEASE_TAG}`,
    detail: 'Runs the tenant runtime edge for OpenAI-compatible, gRPC and P2P inference paths.',
  },
];

const HYBRIE_MODALITY_LABELS = [
  'text/code/tool calls',
  'vision/images',
  'audio/TTS/STT',
  'embeddings',
  'artifacts/widgets',
  'files/video where supported',
];

const HYBRIE_OPERATOR_CHECKLIST = [
  'Copy the agent prompt into an owned Engineering workspace or Hybrie ops runbook to produce the integration plan.',
  'Confirm BYOK, BYOC, Hybrie native cloud and adaptive local/cloud routing assumptions.',
  'Manually issue the license/API key from Hybrie ops/admin; do not expose signing or control-plane internals.',
  'Hand the client only tenant credentials, runtime images, provider keys/cloud endpoints they own, and deployment notes.',
];

interface AdminBillingPageProps {
  embedded?: boolean;
}

type ActiveCustomerProduct = {
  id: string;
  name: string;
  status: string;
  isAddOn: boolean;
  quantity?: number | null;
};

const getEventField = (event: Record<string, unknown>, keys: string[]): string => {
  for (const key of keys) {
    const value = event[key];
    if (value === null || value === undefined) continue;
    if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') {
      return String(value);
    }
  }
  return '—';
};

const formatEventTimestamp = (event: Record<string, unknown>): string => {
  const raw = getEventField(event, ['timestamp', 'created_at', 'occurred_at', 'event_at']);
  if (raw === '—') return raw;
  const epoch = Number(raw);
  if (Number.isFinite(epoch) && epoch > 0) {
    const date = new Date(epoch > 10_000_000_000 ? epoch : epoch * 1000);
    if (!Number.isNaN(date.getTime())) return date.toLocaleString();
  }
  const parsed = new Date(raw);
  if (!Number.isNaN(parsed.getTime())) return parsed.toLocaleString();
  return raw;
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

const formatScenarioLabel = (scenario?: string | null): string => {
  const raw = String(scenario || '').trim();
  if (!raw) return 'Unknown';
  return raw.charAt(0).toUpperCase() + raw.slice(1);
};

const formatMetricPart = (value: unknown): string => {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) return '∞';
    return new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(value);
  }
  const text = String(value).trim();
  if (!text) return '—';
  const lowered = text.toLowerCase();
  if (lowered === 'inf' || lowered === 'infinity' || lowered === 'unlimited' || lowered === '∞') return '∞';
  return text;
};

const formatFeatureLabel = (featureId: string): string => {
  const normalized = String(featureId || '').trim().toLowerCase();
  if (normalized === 'tasks_per_agent') return 'Tasks per agent';
  if (normalized === 'credits') return 'Credits';
  if (!normalized) return 'Usage';
  return normalized.replace(/_/g, ' ');
};

const formatUsageMetricValue = (metric?: BillingUsageMetric): string => {
  if (!metric) return '—';
  const hasUsed = typeof metric.used === 'number' && Number.isFinite(metric.used);
  const hasLimit = metric.limit !== null && metric.limit !== undefined;
  if (hasUsed && (hasLimit || metric.unlimited)) {
    return `${formatMetricPart(metric.used)}/${metric.unlimited ? '∞' : formatMetricPart(metric.limit)}`;
  }
  const raw = metric.value;
  if (raw === null || raw === undefined) return '—';
  return formatMetricPart(raw);
};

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

export function AdminBillingPage({ embedded = false }: AdminBillingPageProps) {
  const navigate = useNavigate();
  const { addToast } = useToast();
  const { confirm, alert } = useAppDialog();

  const [rows, setRows] = useState<AdminBusinessRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [query, setQuery] = useState('');
  const [selectedBusinessId, setSelectedBusinessId] = useState<string | null>(null);
  const [billingView, setBillingView] = useState<BillingView>('subscription');

  const [snapshot, setSnapshot] = useState<BillingAdminCustomerSnapshot | null>(null);
  const [eventsData, setEventsData] = useState<BillingAdminCustomerEvents | null>(null);
  const [usageTelemetry, setUsageTelemetry] = useState<BillingAdminUsageTelemetry | null>(null);
  const [loadingSnapshot, setLoadingSnapshot] = useState(false);
  const [loadingEvents, setLoadingEvents] = useState(false);
  const [loadingUsageTelemetry, setLoadingUsageTelemetry] = useState(false);
  const [openingPortal, setOpeningPortal] = useState(false);
  const [creatingCustomer, setCreatingCustomer] = useState(false);
  const [manualActionLoading, setManualActionLoading] = useState(false);
  const [customerIdOverride, setCustomerIdOverride] = useState('');
  const [manualPlanId, setManualPlanId] = useState('unlimited');
  const [manualCancelMode, setManualCancelMode] = useState<'end_of_cycle' | 'immediately'>('end_of_cycle');
  const [featuresInput, setFeaturesInput] = useState(DEFAULT_FEATURES.join(','));
  const [membersExpanded, setMembersExpanded] = useState(false);
  const [hybrieLicenses, setHybrieLicenses] = useState<License[]>([]);
  const [loadingHybrieLicenses, setLoadingHybrieLicenses] = useState(false);
  const [hybrieActionLoading, setHybrieActionLoading] = useState(false);
  const [issuedHybrieSecret, setIssuedHybrieSecret] = useState<LicenseSecretResponse | null>(null);
  // HybrIE inference usage snapshot (P0.6). Keyed off `selectedBusinessId` —
  // the snapshot endpoint accepts `business_profile_id`, not the Autumn
  // customer id, so we deliberately ignore `customerIdOverride` here and
  // mirror the same effect dependency as `loadHybrieLicenses`/telemetry.
  const [adminHybrieSnapshot, setAdminHybrieSnapshot] = useState<HybrieSnapshot | null>(null);
  const [adminHybrieLoading, setAdminHybrieLoading] = useState(false);
  const [adminHybrieError, setAdminHybrieError] = useState<string | undefined>(undefined);

  useEffect(() => {
    let mounted = true;
    const load = async () => {
      try {
        setLoading(true);
        const res = await apiClient.get('/api/v1/admin/businesses');
        if (!mounted) return;
        const list = Array.isArray(res.data) ? (res.data as AdminBusinessRow[]) : [];
        setRows(list);
        if (list.length > 0) {
          setSelectedBusinessId((prev) => prev || list[0].id);
        }
      } catch (error) {
        console.error('Failed to load businesses for billing:', error);
        if (!mounted) return;
        addToast('Failed to load businesses', 'error');
      } finally {
        if (mounted) setLoading(false);
      }
    };

    void load();
    return () => {
      mounted = false;
    };
  }, [addToast]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return rows;
    return rows.filter((row) => {
      return (
        row.name.toLowerCase().includes(q) ||
        String(row.owner_email || '').toLowerCase().includes(q) ||
        String(row.owner_user_id || '').toLowerCase().includes(q) ||
        String(row.id || '').toLowerCase().includes(q)
      );
    });
  }, [rows, query]);

  const selectedBusiness = useMemo(
    () => rows.find((row) => row.id === selectedBusinessId) || null,
    [rows, selectedBusinessId],
  );

  const businessCustomerId = selectedBusiness?.id?.trim() || '';
  const selectedCustomerId = customerIdOverride.trim() || businessCustomerId;
  const usingOverride = Boolean(customerIdOverride.trim());
  const hybrieAgentPrompt = useMemo(() => {
    const name = selectedBusiness?.name || 'this client';
    const owner = selectedBusiness?.owner_email || 'unknown owner';
    const customerId = businessCustomerId || selectedBusiness?.id || 'unknown';

    return [
      `Plan a Hybrie integration for ${name}.`,
      `Business/customer id: ${customerId}. Owner email: ${owner}.`,
      'Use the Hybrie multimodal integration and Hybrie usage economics skills.',
      'Cover text, code/tool calls, vision/images, audio/TTS/STT, embeddings, artifacts/widgets, files/video where supported, gRPC and P2P routing.',
      'Compare BYOK, BYOC, Hybrie native cloud and adaptive local/cloud compute.',
      'Estimate users, requests, input/output tokens, seconds/runtime, concurrency, monthly spend and margin/risk assumptions.',
      'Do not issue a license in chat. Produce an operator-ready manual license request and deployment checklist.',
    ].join('\n');
  }, [businessCustomerId, selectedBusiness?.id, selectedBusiness?.name, selectedBusiness?.owner_email]);
  const manualPlanOptions = useMemo(() => {
    const merged = new Set<string>(DEFAULT_MANUAL_PLAN_IDS);
    for (const product of snapshot?.products || []) {
      const id = String(product?.id || '').trim();
      if (id) merged.add(id);
    }
    if (manualPlanId.trim()) {
      merged.add(manualPlanId.trim());
    }
    return Array.from(merged);
  }, [snapshot?.products, manualPlanId]);
  const featureIds = useMemo(() => {
    const parsed = featuresInput
      .split(',')
      .map((item) => item.trim())
      .filter(Boolean);
    return parsed.length > 0 ? parsed : DEFAULT_FEATURES;
  }, [featuresInput]);

  const currentProducts = useMemo(() => {
    const fromCustomer = getActiveCustomerProducts(snapshot?.customer || null);
    if (fromCustomer.length > 0) return fromCustomer;

    const list = snapshot?.products || [];
    return list
      .filter((product) => {
        const scenario = String(product?.scenario || '').toLowerCase();
        return scenario === 'active' || scenario === 'scheduled';
      })
      .map((product) => ({
        id: String(product.id || '').trim(),
        name: String(product.name || product.id || 'Unknown').trim(),
        status: String(product.scenario || '').toLowerCase(),
        isAddOn: Boolean(product.is_add_on),
        quantity: null,
      }));
  }, [snapshot?.customer, snapshot?.products]);
  const currentProductById = useMemo(() => {
    const map = new Map<string, ActiveCustomerProduct>();
    for (const product of currentProducts) {
      if (product.id) map.set(product.id, product);
    }
    return map;
  }, [currentProducts]);
  const currentHybrieLicense = useMemo(() => {
    return hybrieLicenses.find((license) => license.status === 'active')
      || hybrieLicenses.find((license) => license.status === 'pending')
      || hybrieLicenses[0]
      || null;
  }, [hybrieLicenses]);
  const businessTelemetry = usageTelemetry?.business ?? null;
  const memberTelemetry = usageTelemetry?.members ?? [];
  const telemetryFeatureIds = useMemo(
    () =>
      Array.isArray(usageTelemetry?.feature_ids) && usageTelemetry.feature_ids.length > 0
        ? usageTelemetry.feature_ids
        : featureIds,
    [usageTelemetry?.feature_ids, featureIds],
  );

  useEffect(() => {
    setCustomerIdOverride('');
    setSnapshot(null);
    setEventsData(null);
    setUsageTelemetry(null);
    setMembersExpanded(false);
    setIssuedHybrieSecret(null);
    setAdminHybrieSnapshot(null);
    setAdminHybrieError(undefined);
  }, [selectedBusinessId]);

  const loadCustomerSnapshot = async () => {
    if (!selectedCustomerId) {
      setSnapshot(null);
      return;
    }
    try {
      setLoadingSnapshot(true);
      const data = await billingApi.adminGetCustomerSnapshot(selectedCustomerId);
      setSnapshot(data);
    } catch (error: any) {
      console.error('Failed to load customer snapshot:', error);
      setSnapshot(null);
      addToast(error?.response?.data?.detail?.message || 'Failed to load customer snapshot', 'error');
    } finally {
      setLoadingSnapshot(false);
    }
  };

  const loadCustomerEvents = async () => {
    if (!selectedCustomerId) {
      setEventsData(null);
      return;
    }
    try {
      setLoadingEvents(true);
      const data = await billingApi.adminGetCustomerEvents(selectedCustomerId, {
        feature_id: featureIds,
        limit: 100,
        offset: 0,
      });
      setEventsData(data);
    } catch (error: any) {
      console.error('Failed to load billing events:', error);
      setEventsData(null);
      addToast(error?.response?.data?.detail?.message || 'Failed to load billing events', 'error');
    } finally {
      setLoadingEvents(false);
    }
  };

  const loadUsageTelemetry = async () => {
    if (!selectedBusinessId) {
      setUsageTelemetry(null);
      return;
    }
    try {
      setLoadingUsageTelemetry(true);
      const data = await billingApi.adminGetBusinessUsageTelemetry(selectedBusinessId, {
        feature_id: featureIds,
        events_limit: 20,
      });
      setUsageTelemetry(data);
    } catch (error: any) {
      console.error('Failed to load usage telemetry:', error);
      setUsageTelemetry(null);
      addToast(error?.response?.data?.detail?.message || 'Failed to load usage telemetry', 'error');
    } finally {
      setLoadingUsageTelemetry(false);
    }
  };

  const loadHybrieLicenses = async () => {
    if (!selectedBusinessId) {
      setHybrieLicenses([]);
      return;
    }
    try {
      setLoadingHybrieLicenses(true);
      const rows = await listLicenses({ business_profile_id: selectedBusinessId });
      setHybrieLicenses(rows);
    } catch (error: any) {
      console.error('Failed to load Hybrie licenses:', error);
      setHybrieLicenses([]);
      addToast(error?.response?.data?.detail || 'Failed to load Hybrie licenses', 'error');
    } finally {
      setLoadingHybrieLicenses(false);
    }
  };

  const loadAdminHybrieSnapshot = async () => {
    if (!selectedBusinessId) {
      setAdminHybrieSnapshot(null);
      setAdminHybrieError(undefined);
      setAdminHybrieLoading(false);
      return;
    }
    try {
      setAdminHybrieLoading(true);
      setAdminHybrieError(undefined);
      const data = await billingApi.getHybrieSnapshot(selectedBusinessId);
      setAdminHybrieSnapshot(data);
    } catch (error: any) {
      console.error('Failed to load HybrIE inference snapshot:', error);
      const detail = error?.response?.data?.detail;
      const msg =
        (typeof detail === 'string' ? detail : detail?.message) ||
        error?.message ||
        'Failed to load HybrIE inference snapshot';
      setAdminHybrieSnapshot(null);
      setAdminHybrieError(msg);
    } finally {
      setAdminHybrieLoading(false);
    }
  };

  useEffect(() => {
    if (!selectedCustomerId) {
      setSnapshot(null);
      setEventsData(null);
      return;
    }
    void loadCustomerSnapshot();
    void loadCustomerEvents();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedCustomerId]);

  useEffect(() => {
    if (!selectedBusinessId) {
      setUsageTelemetry(null);
      return;
    }
    void loadUsageTelemetry();
    void loadHybrieLicenses();
    void loadAdminHybrieSnapshot();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedBusinessId]);

  const refreshSelected = async () => {
    await Promise.all([
      loadCustomerSnapshot(),
      loadCustomerEvents(),
      loadUsageTelemetry(),
      loadHybrieLicenses(),
      loadAdminHybrieSnapshot(),
    ]);
  };

  const openPortal = async () => {
    if (!selectedCustomerId) return;
    try {
      setOpeningPortal(true);
      const data = await billingApi.adminOpenCustomerPortal(selectedCustomerId, {
        return_url: typeof window !== 'undefined' ? window.location.href : undefined,
      });
      window.open(data.url, '_blank', 'noopener,noreferrer');
    } catch (error: any) {
      console.error('Failed to open billing portal:', error);
      addToast(error?.response?.data?.detail?.message || 'Failed to open billing portal', 'error');
    } finally {
      setOpeningPortal(false);
    }
  };

  const createCustomer = async () => {
    if (!selectedCustomerId) return;
    try {
      setCreatingCustomer(true);
      const data = await billingApi.adminCreateCustomer(selectedCustomerId, {
        name: selectedBusiness?.name || undefined,
        email: selectedBusiness?.owner_email || undefined,
      });
      setSnapshot({
        customer_id: data.customer_id,
        has_customer: true,
        customer: data.customer,
        products: data.products,
      });
      addToast(
        data.created ? 'Customer created in billing provider' : 'Customer already exists in billing provider',
        'success',
      );
      await Promise.all([loadCustomerEvents(), loadUsageTelemetry()]);
    } catch (error: any) {
      console.error('Failed to create customer:', error);
      const detail = error?.response?.data?.detail;
      const msg =
        (typeof detail === 'string' ? detail : detail?.message) ||
        error?.message ||
        'Failed to create customer';
      await alert({ title: 'Create Customer Error', message: msg, confirmText: 'Close' });
    } finally {
      setCreatingCustomer(false);
    }
  };

  const runManualPlanAction = async (action: 'attach' | 'checkout' | 'cancel') => {
    if (!selectedCustomerId) return;
    const planId = manualPlanId.trim();
    if (!planId) {
      addToast('Plan ID is required', 'error');
      return;
    }

    try {
      setManualActionLoading(true);
      const successUrl = typeof window !== 'undefined' ? window.location.href : undefined;

      if (action === 'cancel') {
        const normalizedPlanId = planId.toLowerCase();
        const isFreePlan = normalizedPlanId === 'free';
        const cancelImmediately = isFreePlan || manualCancelMode === 'immediately';

        const approved = await confirm({
          title: `Cancel ${planId}`,
          message: isFreePlan
            ? `Cancel plan ${planId} immediately for ${selectedBusiness?.name || 'this customer'}.`
            : `Cancel plan ${planId} for ${selectedBusiness?.name || 'this customer'} (${cancelImmediately ? 'immediately' : 'end of cycle'}).`,
          confirmText: 'Cancel Plan',
          cancelText: 'Keep Plan',
          destructive: true,
        });
        if (!approved) return;

        try {
          await billingApi.adminCancel(selectedCustomerId, {
            product_id: planId,
            cancel_immediately: cancelImmediately,
          });
        } catch (cancelError: any) {
          const detail = cancelError?.response?.data?.detail;
          const message = (
            (typeof detail === 'string' ? detail : detail?.message) ||
            cancelError?.message ||
            ''
          ).toLowerCase();

          // Provider requires immediate cancellation for some plans (notably `free`).
          if (!cancelImmediately && message.includes('immediately')) {
            await billingApi.adminCancel(selectedCustomerId, {
              product_id: planId,
              cancel_immediately: true,
            });
          } else {
            throw cancelError;
          }
        }

        addToast('Plan cancellation updated', 'success');
        await Promise.all([loadCustomerSnapshot(), loadUsageTelemetry()]);
        return;
      }

      if (action === 'attach') {
        const existing = currentProductById.get(planId);
        if (existing?.isAddOn) {
          const currentQty = typeof existing.quantity === 'number' && Number.isFinite(existing.quantity)
            ? existing.quantity
            : 1;
          const approved = await confirm({
            title: `${existing.name} is already active`,
            message: `Attach will increase quantity from ${currentQty} to ${currentQty + 1}. Continue?`,
            confirmText: 'Increase Quantity',
            cancelText: 'Cancel',
          });
          if (!approved) return;
        }
        await billingApi.adminAttach(selectedCustomerId, { product_id: planId });
        addToast('Plan attached successfully', 'success');
        await Promise.all([loadCustomerSnapshot(), loadUsageTelemetry()]);
        return;
      }

      const checkoutResult = await billingApi.adminCheckout(selectedCustomerId, {
        product_id: planId,
        success_url: successUrl,
      });

      if (checkoutResult.url) {
        window.open(checkoutResult.url, '_blank', 'noopener,noreferrer');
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

      await billingApi.adminAttach(selectedCustomerId, { product_id: planId });
      addToast('Plan updated successfully', 'success');
      await Promise.all([loadCustomerSnapshot(), loadUsageTelemetry()]);
    } catch (error: any) {
      console.error('Manual admin billing action failed:', error);
      const detail = error?.response?.data?.detail;
      const msg =
        (typeof detail === 'string' ? detail : detail?.message) ||
        error?.message ||
        'Billing action failed';
      await alert({ title: 'Billing Error', message: msg, confirmText: 'Close' });
    } finally {
      setManualActionLoading(false);
    }
  };

  const copyHybrieAgentPrompt = async () => {
    if (typeof navigator === 'undefined' || !navigator.clipboard) {
      addToast('Clipboard is not available in this environment', 'warning');
      return;
    }

    try {
      await navigator.clipboard.writeText(hybrieAgentPrompt);
      addToast('Hybrie agent prompt copied', 'success');
    } catch (error) {
      console.error('Failed to copy Hybrie agent prompt:', error);
      addToast('Failed to copy Hybrie prompt', 'error');
    }
  };

  const copyIssuedHybrieSecret = async (value: string, label: string) => {
    if (!value) return;
    if (typeof navigator === 'undefined' || !navigator.clipboard) {
      addToast('Clipboard is not available in this environment', 'warning');
      return;
    }
    try {
      await navigator.clipboard.writeText(value);
      addToast(`${label} copied`, 'success');
    } catch (error) {
      console.error(`Failed to copy ${label}:`, error);
      addToast(`Failed to copy ${label}`, 'error');
    }
  };

  const createDefaultHybrieLicense = async (): Promise<License> => {
    if (!selectedBusinessId) throw new Error('No business selected');
    const license = await createLicense({
      business_profile_id: selectedBusinessId,
      tier: 'pro',
      inference_mode: 'byo_keys',
      duration_days: 365,
      allowed_providers: ['openai', 'anthropic', 'gemini'],
      features: ['llm', 'vision', 'tts', 'p2p', 'embeddings', 'artifacts'],
      max_qps: 20,
      monthly_request_quota: null,
      billing_id: selectedCustomerId || null,
    });
    await loadHybrieLicenses();
    return license;
  };

  const issueHybrieApiKey = async () => {
    try {
      setHybrieActionLoading(true);
      setIssuedHybrieSecret(null);
      const license = currentHybrieLicense || await createDefaultHybrieLicense();
      const secret = license.status === 'pending'
        ? await approveLicense(license.id)
        : await rotateLicenseKey(license.id);
      setIssuedHybrieSecret(secret);
      await loadHybrieLicenses();
      addToast('Hybrie API key issued. Copy it now; it will not be shown again.', 'success');
    } catch (error: any) {
      console.error('Failed to issue Hybrie API key:', error);
      const detail = error?.response?.data?.detail || error?.message || 'Failed to issue Hybrie API key';
      await alert({ title: 'Hybrie Key Error', message: String(detail), confirmText: 'Close' });
    } finally {
      setHybrieActionLoading(false);
    }
  };

  const renderBillingViewSwitcher = (className?: string) => (
    <div className={cn('rounded-full border border-border bg-secondary/30 p-1 text-xs', className)}>
      {[
        { key: 'subscription' as BillingView, label: 'Stimulir subscription' },
        { key: 'hybrie' as BillingView, label: 'Hybrie' },
      ].map((view) => (
        <button
          key={view.key}
          type="button"
          onClick={() => setBillingView(view.key)}
          className={cn(
            'rounded-full px-3 py-1.5 transition-colors',
            billingView === view.key
              ? 'bg-background text-foreground shadow-sm'
              : 'text-muted-foreground hover:text-foreground',
          )}
        >
          {view.label}
        </button>
      ))}
    </div>
  );

  const billingContent = (
    <main
      className={cn(
        'grid w-full grid-cols-1 gap-4 lg:grid-cols-[360px_1fr]',
        !embedded && 'mx-auto max-w-7xl px-4 py-5 sm:px-6',
      )}
    >
        <section className="space-y-3">
          <div className="flex items-center gap-2 rounded-xl border border-border bg-card px-3 py-2">
            <Search className="h-4 w-4 text-muted-foreground" />
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Search business, owner email, customer ID..."
              className="w-full border-0 bg-transparent text-sm text-foreground outline-none placeholder:text-muted-foreground"
            />
          </div>

          <div className="overflow-hidden rounded-xl border border-border bg-card">
            <div className="border-b border-border px-3 py-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">
              Businesses
            </div>
            {loading ? (
              <div className="flex h-36 items-center justify-center">
                <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
              </div>
            ) : filtered.length === 0 ? (
              <div className="px-3 py-4 text-sm text-muted-foreground">No businesses found.</div>
            ) : (
              <div className="max-h-[70dvh] overflow-y-auto">
                {filtered.map((row) => {
                  const active = row.id === selectedBusinessId;
                  return (
                    <button
                      key={row.id}
                      type="button"
                      onClick={() => setSelectedBusinessId(row.id)}
                      className={cn(
                        'w-full border-b border-border/70 px-3 py-3 text-left transition-colors last:border-b-0',
                        active ? 'bg-primary/10' : 'hover:bg-secondary/50',
                      )}
                    >
                      <div className="font-medium text-foreground">{row.name}</div>
                      <div className="mt-0.5 text-xs text-muted-foreground">{row.owner_email || 'No owner email'}</div>
                      <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                        <Badge variant="outline" className="text-[10px]">
                          Members {row.member_count}
                        </Badge>
                        <Badge variant="outline" className="text-[10px]">
                          Tasks {row.task_count}
                        </Badge>
                        <Badge variant="outline" className="font-mono text-[10px]">
                          {row.id}
                        </Badge>
                      </div>
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        </section>

        <section className="space-y-4">
          {!selectedBusiness ? (
            <Card className="border-border">
              <CardContent className="py-10 text-sm text-muted-foreground">Select a business to inspect billing.</CardContent>
            </Card>
          ) : (
            <>
              <Card className="relative border-border">
                <CardHeader className="pb-3">
                  <CardTitle className="text-base">{selectedBusiness.name}</CardTitle>
                </CardHeader>
                <CardContent className="relative space-y-3">
                  {renderBillingViewSwitcher('absolute right-6 top-0 hidden sm:inline-flex')}
                  <div className="flex min-h-0 flex-wrap items-center gap-2 pr-0 text-xs text-muted-foreground sm:min-h-9 sm:pr-[240px]">
                    <Badge variant="outline">Owner: {selectedBusiness.owner_email || '—'}</Badge>
                    <Badge variant="outline" className="font-mono">
                      business_customer_id: {businessCustomerId || '—'}
                    </Badge>
                    {snapshot && snapshot.has_customer === false ? (
                      <Badge variant="outline" className="text-[11px] text-muted-foreground">
                        No Autumn customer yet
                      </Badge>
                    ) : null}
                    {usingOverride ? (
                      <Badge variant="outline" className="font-mono">
                        override_customer_id: {selectedCustomerId}
                      </Badge>
                    ) : null}
                  </div>
                  {renderBillingViewSwitcher('inline-flex sm:hidden')}
                  {billingView === 'subscription' ? (
                    <>
                      <div className="space-y-2">
                        <label className="text-xs font-medium text-muted-foreground">Customer ID override (superadmin)</label>
                        <div className="flex flex-wrap items-center gap-2">
                          <input
                            value={customerIdOverride}
                            onChange={(event) => setCustomerIdOverride(event.target.value)}
                            placeholder="Optional override customer ID"
                            className="min-w-[260px] flex-1 rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground outline-none placeholder:text-muted-foreground"
                          />
                          <button
                            type="button"
                            onClick={() => setCustomerIdOverride('')}
                            className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground hover:bg-secondary"
                          >
                            Clear
                          </button>
                        </div>
                      </div>
                      <div className="flex flex-wrap gap-2">
                        <button
                          type="button"
                          onClick={() => void refreshSelected()}
                          disabled={loadingSnapshot || loadingEvents}
                          className="inline-flex items-center gap-2 rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground hover:bg-secondary disabled:cursor-not-allowed disabled:opacity-60"
                        >
                          <RefreshCw className={cn('h-4 w-4', (loadingSnapshot || loadingEvents) && 'animate-spin')} />
                          Refresh
                        </button>
                        <button
                          type="button"
                          onClick={() => void createCustomer()}
                          disabled={!selectedCustomerId || creatingCustomer}
                          className="inline-flex items-center gap-2 rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground hover:bg-secondary disabled:cursor-not-allowed disabled:opacity-60"
                        >
                          {creatingCustomer ? <Loader2 className="h-4 w-4 animate-spin" /> : <DollarSign className="h-4 w-4" />}
                          Create Customer
                        </button>
                        <button
                          type="button"
                          onClick={() => void openPortal()}
                          disabled={openingPortal}
                          className="inline-flex items-center gap-2 rounded-lg bg-primary px-3 py-2 text-sm text-primary-foreground hover:bg-primary/90 disabled:cursor-not-allowed disabled:opacity-60"
                        >
                          {openingPortal ? <Loader2 className="h-4 w-4 animate-spin" /> : <ExternalLink className="h-4 w-4" />}
                          Open Billing Portal
                        </button>
                      </div>
                      <div className="rounded-lg border border-border/70 bg-secondary/20 p-3">
                        <div className="mb-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">Manual Plan Control</div>
                        <div className="mb-2 text-xs text-muted-foreground">
                          Attach applies the selected plan immediately. Checkout opens hosted payment flow when card/charge confirmation is needed. Cancel uses the timing selector (free always cancels immediately).
                        </div>
                        <div className="flex flex-wrap items-center gap-2">
                          <select
                            value={manualPlanId}
                            onChange={(event) => setManualPlanId(event.target.value)}
                            className="min-w-[220px] flex-1 rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground outline-none"
                          >
                            {manualPlanOptions.map((planId) => (
                              <option key={planId} value={planId}>
                                {planId}
                              </option>
                            ))}
                          </select>
                          <select
                            value={manualCancelMode}
                            onChange={(event) =>
                              setManualCancelMode(event.target.value === 'immediately' ? 'immediately' : 'end_of_cycle')
                            }
                            className="min-w-[180px] rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground outline-none"
                            aria-label="Cancel timing"
                          >
                            <option value="end_of_cycle">Cancel: end of cycle</option>
                            <option value="immediately">Cancel: immediately</option>
                          </select>
                          <button
                            type="button"
                            onClick={() => void runManualPlanAction('attach')}
                            disabled={!selectedCustomerId || manualActionLoading}
                            className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground hover:bg-secondary disabled:cursor-not-allowed disabled:opacity-60"
                          >
                            Attach Now
                          </button>
                          <button
                            type="button"
                            onClick={() => void runManualPlanAction('checkout')}
                            disabled={!selectedCustomerId || manualActionLoading}
                            className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground hover:bg-secondary disabled:cursor-not-allowed disabled:opacity-60"
                          >
                            Checkout
                          </button>
                          <button
                            type="button"
                            onClick={() => void runManualPlanAction('cancel')}
                            disabled={!selectedCustomerId || manualActionLoading}
                            className="rounded-lg border border-destructive/40 bg-background px-3 py-2 text-sm text-destructive hover:bg-destructive/10 disabled:cursor-not-allowed disabled:opacity-60"
                          >
                            Cancel
                          </button>
                        </div>
                      </div>
                    </>
                  ) : (
                    <div className="space-y-4">
                      <HybrieUsagePanel
                        snapshot={adminHybrieSnapshot}
                        loading={adminHybrieLoading}
                        error={adminHybrieError}
                      />
                      <div className="rounded-xl border border-primary/20 bg-primary/5 p-4">
                        <div className="flex flex-wrap items-start justify-between gap-3">
                          <div className="max-w-2xl">
                            <div className="flex items-center gap-2 text-sm font-semibold text-foreground">
                              <ShieldCheck className="h-4 w-4 text-primary" />
                              Manual Hybrie license workflow
                            </div>
                            <p className="mt-1 text-xs text-muted-foreground">
                              This client view prepares the agent prompt and ops checklist. Copy the prompt into an owned workspace or Hybrie ops runbook before manual license/API key issuance.
                            </p>
                          </div>
                          <div className="flex flex-wrap gap-2">
                            <button
                              type="button"
                              onClick={() => void copyHybrieAgentPrompt()}
                              className="inline-flex items-center gap-2 rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground hover:bg-secondary"
                            >
                              <Copy className="h-4 w-4" />
                              Copy agent prompt
                            </button>
                          </div>
                        </div>
                      </div>

                      <div className="rounded-lg border border-border bg-card p-3">
                        <div className="flex flex-wrap items-start justify-between gap-3">
                          <div>
                            <div className="text-sm font-semibold text-foreground">Hybrie API Key</div>
                            <p className="mt-1 text-xs text-muted-foreground">
                              Issue or rotate the runtime orchestration key after a license exists. Plaintext is shown once.
                            </p>
                          </div>
                          <button
                            type="button"
                            onClick={() => void issueHybrieApiKey()}
                            disabled={hybrieActionLoading || loadingHybrieLicenses}
                            className="inline-flex items-center gap-2 rounded-lg bg-primary px-3 py-2 text-sm text-primary-foreground hover:bg-primary/90 disabled:cursor-not-allowed disabled:opacity-60"
                          >
                            {hybrieActionLoading ? <Loader2 className="h-4 w-4 animate-spin" /> : <ShieldCheck className="h-4 w-4" />}
                            {currentHybrieLicense ? 'Issue / rotate key' : 'Create license + issue key'}
                          </button>
                        </div>
                        <div className="mt-3 grid gap-2 text-xs sm:grid-cols-3">
                          <div className="rounded-md border border-border bg-secondary/20 p-2">
                            <div className="text-muted-foreground">License</div>
                            <div className="mt-1 font-mono text-foreground">
                              {loadingHybrieLicenses ? 'Loading...' : currentHybrieLicense?.id || 'None'}
                            </div>
                          </div>
                          <div className="rounded-md border border-border bg-secondary/20 p-2">
                            <div className="text-muted-foreground">Status</div>
                            <div className="mt-1 font-medium text-foreground">{currentHybrieLicense?.status || 'Not issued'}</div>
                          </div>
                          <div className="rounded-md border border-border bg-secondary/20 p-2">
                            <div className="text-muted-foreground">Mode</div>
                            <div className="mt-1 font-medium text-foreground">{currentHybrieLicense?.inference_mode || 'byo_keys default'}</div>
                          </div>
                        </div>
                        {issuedHybrieSecret ? (
                          <div className="mt-3 rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-950">
                            <div className="font-semibold">Copy now. This Hybrie key/JWT will not be shown again.</div>
                            <div className="mt-2 grid gap-2">
                              <button
                                type="button"
                                onClick={() => void copyIssuedHybrieSecret(issuedHybrieSecret.api_key, 'Hybrie API key')}
                                className="rounded-md border border-amber-300 bg-white px-2 py-1.5 text-left font-mono text-[11px] text-amber-950 hover:bg-amber-100"
                              >
                                API key: {issuedHybrieSecret.api_key}
                              </button>
                              <button
                                type="button"
                                onClick={() => void copyIssuedHybrieSecret(issuedHybrieSecret.jwt, 'Hybrie license JWT')}
                                className="rounded-md border border-amber-300 bg-white px-2 py-1.5 text-left font-mono text-[11px] text-amber-950 hover:bg-amber-100"
                              >
                                JWT: {issuedHybrieSecret.jwt.slice(0, 96)}...
                              </button>
                            </div>
                          </div>
                        ) : null}
                      </div>

                      <div className="grid gap-3 xl:grid-cols-2">
                        <div className="rounded-lg border border-border bg-secondary/20 p-3">
                          <div className="mb-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">Client Context</div>
                          <div className="space-y-2 text-sm">
                            <div className="flex justify-between gap-3">
                              <span className="text-muted-foreground">Business</span>
                              <span className="font-medium text-foreground">{selectedBusiness.name}</span>
                            </div>
                            <div className="flex justify-between gap-3">
                              <span className="text-muted-foreground">Owner</span>
                              <span className="text-foreground">{selectedBusiness.owner_email || '—'}</span>
                            </div>
                            <div className="flex justify-between gap-3">
                              <span className="text-muted-foreground">Customer ID</span>
                              <span className="font-mono text-xs text-foreground">{businessCustomerId || '—'}</span>
                            </div>
                          </div>
                        </div>

                        <div className="rounded-lg border border-border bg-secondary/20 p-3">
                          <div className="mb-2 flex items-center gap-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">
                            <ServerCog className="h-3.5 w-3.5" />
                            Runtime Edges
                          </div>
                          <div className="space-y-2">
                            {HYBRIE_RUNTIME_ROLES.map((role) => (
                              <div key={role.label} className="rounded-md border border-border bg-background p-2">
                                <div className="flex flex-wrap items-center justify-between gap-2">
                                  <span className="text-sm font-medium text-foreground">{role.label}</span>
                                  <code className="rounded bg-secondary px-1.5 py-0.5 text-[11px] text-muted-foreground">{role.image}</code>
                                </div>
                                <p className="mt-1 text-xs text-muted-foreground">{role.detail}</p>
                              </div>
                            ))}
                          </div>
                        </div>
                      </div>

                      <div className="grid gap-3 xl:grid-cols-2">
                        <div className="rounded-lg border border-border bg-card p-3">
                          <div className="mb-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">Multi-Modality Scope</div>
                          <div className="flex flex-wrap gap-1.5">
                            {HYBRIE_MODALITY_LABELS.map((label) => (
                              <Badge key={label} variant="outline" className="text-[11px]">
                                {label}
                              </Badge>
                            ))}
                          </div>
                        </div>

                        <div className="rounded-lg border border-border bg-card p-3">
                          <div className="mb-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">Operator Checklist</div>
                          <ul className="space-y-1.5 text-xs text-muted-foreground">
                            {HYBRIE_OPERATOR_CHECKLIST.map((item) => (
                              <li key={item} className="flex gap-2">
                                <span className="mt-1 h-1.5 w-1.5 shrink-0 rounded-full bg-primary/70" />
                                <span>{item}</span>
                              </li>
                            ))}
                          </ul>
                        </div>
                      </div>

                      <pre className="max-h-[180px] overflow-auto rounded-lg border border-border bg-secondary/20 p-3 text-[11px] text-foreground">
                        {hybrieAgentPrompt}
                      </pre>
                    </div>
                  )}
                </CardContent>
              </Card>

              {billingView === 'subscription' ? (
                <>
              <Card className="border-border">
                <CardHeader className="pb-3">
                  <CardTitle className="text-base">Current Plan</CardTitle>
                </CardHeader>
                <CardContent>
                  {loadingSnapshot ? (
                    <div className="flex items-center justify-center py-8">
                      <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
                    </div>
                  ) : !snapshot ? (
                    <div className="text-sm text-muted-foreground">Customer snapshot not loaded yet.</div>
                  ) : snapshot.has_customer === false ? (
                    <div className="text-sm text-muted-foreground">
                      No Autumn customer exists for this ID yet. Use <span className="font-medium text-foreground">Create Customer</span> to provision one.
                    </div>
                  ) : currentProducts.length === 0 ? (
                    <div className="text-sm text-muted-foreground">No active/scheduled plan found for this customer.</div>
                  ) : (
                    <div className="space-y-2">
                      {currentProducts.map((product) => (
                        <div key={product.id} className="rounded-lg border border-border bg-secondary/20 p-3">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="font-medium text-foreground">{product.name}</div>
                            <Badge variant="outline" className="text-[11px]">
                              {formatScenarioLabel(product.status)}
                            </Badge>
                          </div>
                          <div className="mt-1 text-xs text-muted-foreground">
                            Plan ID: <span className="font-mono">{product.id}</span>
                          </div>
                          {typeof product.quantity === 'number' && product.quantity > 1 ? (
                            <div className="mt-1 text-xs text-muted-foreground">
                              Quantity: {product.quantity}
                            </div>
                          ) : null}
                        </div>
                      ))}
                    </div>
                  )}
                </CardContent>
              </Card>

              <Card className="border-border">
                <CardHeader className="pb-3">
                  <CardTitle className="text-base">Usage Telemetry</CardTitle>
                </CardHeader>
                <CardContent className="space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="text-xs text-muted-foreground">
                      Billing is org-scoped. Members inherit the same business meter. Usage is shown as used/limit.
                    </div>
                    <button
                      type="button"
                      onClick={() => void loadUsageTelemetry()}
                      disabled={loadingUsageTelemetry}
                      className="inline-flex items-center gap-2 rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground hover:bg-secondary disabled:cursor-not-allowed disabled:opacity-60"
                    >
                      {loadingUsageTelemetry ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Reload Usage'}
                    </button>
                  </div>

                  {loadingUsageTelemetry ? (
                    <div className="flex items-center justify-center py-8">
                      <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
                    </div>
                  ) : !usageTelemetry || !businessTelemetry ? (
                    <div className="text-sm text-muted-foreground">No usage telemetry returned yet.</div>
                  ) : (
                    <div className="overflow-hidden rounded-lg border border-border">
                      <div className="grid grid-cols-[1.3fr_1fr_1fr_1.2fr_0.8fr] gap-2 border-b border-border bg-secondary/30 px-3 py-2 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
                        <div>Subject</div>
                        <div>Customer ID</div>
                        <div>Plans</div>
                        <div>Usage</div>
                        <div>Events</div>
                      </div>
                      <div className="max-h-[360px] overflow-y-auto">
                        <div
                          className={cn(
                            'grid grid-cols-[1.3fr_1fr_1fr_1.2fr_0.8fr] gap-2 border-b border-border/70 px-3 py-2 text-xs',
                            !businessTelemetry.has_customer && 'bg-secondary/10',
                          )}
                        >
                          <div className="space-y-1">
                            <div className="font-medium text-foreground">
                              {businessTelemetry.name || businessTelemetry.email || businessTelemetry.subject_id}
                            </div>
                            <div className="flex flex-wrap items-center gap-1">
                              <Badge variant="outline" className="text-[10px]">
                                business
                              </Badge>
                              {!businessTelemetry.has_customer ? (
                                <Badge variant="outline" className="text-[10px] text-muted-foreground">
                                  No customer
                                </Badge>
                              ) : null}
                              {memberTelemetry.length > 0 ? (
                                <button
                                  type="button"
                                  onClick={() => setMembersExpanded((prev) => !prev)}
                                  className="inline-flex items-center gap-1 rounded-md border border-border bg-background px-2 py-0.5 text-[10px] text-foreground hover:bg-secondary"
                                >
                                  {membersExpanded ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
                                  {membersExpanded ? `Hide members (${memberTelemetry.length})` : `Show members (${memberTelemetry.length})`}
                                </button>
                              ) : null}
                            </div>
                          </div>
                          <div className="font-mono text-[11px] text-muted-foreground">{businessTelemetry.customer_id}</div>
                          <div className="text-muted-foreground">
                            {businessTelemetry.active_products.length > 0 ? businessTelemetry.active_products.join(', ') : '—'}
                          </div>
                          <div className="space-y-1">
                            {telemetryFeatureIds.map((featureId) => (
                              <div key={`biz-${featureId}`} className="flex items-center gap-1">
                                <span className="text-muted-foreground">{formatFeatureLabel(featureId)}:</span>
                                <span className="font-medium text-foreground">
                                  {formatUsageMetricValue(businessTelemetry.features?.[featureId])}
                                </span>
                              </div>
                            ))}
                          </div>
                          <div className="text-muted-foreground">
                            {typeof businessTelemetry.event_total === 'number' ? businessTelemetry.event_total : businessTelemetry.event_count}
                          </div>
                        </div>

                        {membersExpanded
                          ? memberTelemetry.map((row) => (
                              <div
                                key={`${row.scope}-${row.subject_id}`}
                                className="grid grid-cols-[1.3fr_1fr_1fr_1.2fr_0.8fr] gap-2 border-b border-border/70 bg-secondary/10 px-3 py-2 text-xs last:border-b-0"
                              >
                                <div className="space-y-1">
                                  <div className="font-medium text-foreground">{row.name || row.email || row.subject_id}</div>
                                  <div className="flex flex-wrap items-center gap-1">
                                    <Badge variant="outline" className="text-[10px]">
                                      member
                                    </Badge>
                                    {row.role ? (
                                      <Badge variant="outline" className="text-[10px]">
                                        {row.role}
                                      </Badge>
                                    ) : null}
                                    <Badge variant="outline" className="text-[10px] text-muted-foreground">
                                      Shared org meter
                                    </Badge>
                                  </div>
                                </div>
                                <div className="font-mono text-[11px] text-muted-foreground">{row.customer_id}</div>
                                <div className="text-muted-foreground">Shared with org</div>
                                <div className="space-y-1">
                                  {telemetryFeatureIds.map((featureId) => (
                                    <div key={`${row.subject_id}-${featureId}`} className="flex items-center gap-1">
                                      <span className="text-muted-foreground">{formatFeatureLabel(featureId)}:</span>
                                      <span className="font-medium text-foreground">
                                        {formatUsageMetricValue(row.features?.[featureId])}
                                      </span>
                                    </div>
                                  ))}
                                </div>
                                <div className="text-muted-foreground">Shared</div>
                              </div>
                            ))
                          : null}
                      </div>
                    </div>
                  )}
                </CardContent>
              </Card>

              <Card className="border-border">
                <CardHeader className="pb-3">
                  <CardTitle className="text-base">Events</CardTitle>
                </CardHeader>
                <CardContent className="space-y-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <input
                      value={featuresInput}
                      onChange={(event) => setFeaturesInput(event.target.value)}
                      placeholder="credits,tasks_per_agent"
                      className="min-w-[240px] flex-1 rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground outline-none placeholder:text-muted-foreground"
                    />
                    <button
                      type="button"
                      onClick={() => void Promise.all([loadCustomerEvents(), loadUsageTelemetry()])}
                      disabled={loadingEvents}
                      className="inline-flex items-center gap-2 rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground hover:bg-secondary disabled:cursor-not-allowed disabled:opacity-60"
                    >
                      {loadingEvents ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Reload Events'}
                    </button>
                  </div>

                  {loadingEvents ? (
                    <div className="flex items-center justify-center py-8">
                      <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
                    </div>
                  ) : !eventsData || eventsData.events.length === 0 ? (
                    <div className="text-sm text-muted-foreground">No events returned for the selected features.</div>
                  ) : (
                    <div className="space-y-2">
                      <div className="text-xs text-muted-foreground">
                        Showing {eventsData.events.length} event(s){' '}
                        {typeof eventsData.total === 'number' ? `of ${eventsData.total}` : ''}
                      </div>
                      <div className="max-h-[360px] overflow-y-auto rounded-lg border border-border">
                        {eventsData.events.map((event, index) => (
                          <div key={index} className="grid grid-cols-[1.3fr_1fr_1fr] gap-2 border-b border-border/70 px-3 py-2 text-xs last:border-b-0">
                            <div className="text-foreground">{formatEventTimestamp(event)}</div>
                            <div className="text-muted-foreground">
                              {getEventField(event, ['feature_id', 'feature', 'event_name', 'name'])}
                            </div>
                            <div className="text-muted-foreground">
                              {getEventField(event, ['value', 'amount', 'quantity', 'units'])}
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </CardContent>
              </Card>

              <Card className="border-border">
                <CardHeader className="pb-3">
                  <CardTitle className="text-base">Customer Payload</CardTitle>
                </CardHeader>
                <CardContent>
                  <pre className="max-h-[320px] overflow-auto rounded-lg border border-border bg-secondary/20 p-3 text-[11px] text-foreground">
                    {JSON.stringify(snapshot?.customer || {}, null, 2)}
                  </pre>
                </CardContent>
              </Card>
                </>
              ) : null}
            </>
          )}
        </section>
    </main>
  );

  if (embedded) {
    return billingContent;
  }

  return (
    <div className="finance-ops-theme min-h-screen bg-background">
      <header className="sticky top-0 z-20 border-b border-border bg-card/95 px-4 py-3 backdrop-blur sm:px-6">
        <div className="mx-auto flex w-full max-w-7xl items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => navigate('/admin')}
              className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-border bg-background text-foreground hover:bg-secondary"
              aria-label="Go to admin dashboard"
            >
              <ArrowLeft className="h-4 w-4" />
            </button>
            <div>
              <h1 className="text-base font-semibold text-foreground sm:text-lg">Overlord Billing</h1>
              <p className="text-xs text-muted-foreground sm:text-sm">
                Manage customers and inspect Stimulir subscription activity
              </p>
            </div>
          </div>
          <UserProfile />
        </div>
      </header>

      {billingContent}
    </div>
  );
}
