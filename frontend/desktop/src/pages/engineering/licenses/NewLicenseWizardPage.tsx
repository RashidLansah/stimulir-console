import { useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { ArrowLeft, Loader2 } from 'lucide-react';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { useToast } from '@/components/ui/toaster';
import { cn } from '@/lib/utils';
import {
  issueLicense,
  type AllowedProvider,
  type Capability,
  type InferenceMode,
  type IssueLicenseRequest,
  type LicenseTier,
} from '@/lib/api/licenses';
import { PricingExplainer } from './PricingExplainer';

const PROVIDERS: AllowedProvider[] = ['openai', 'anthropic', 'gemini'];
const CAPABILITIES: Capability[] = ['llm', 'vision', 'tts', 'p2p'];
const TIERS: LicenseTier[] = ['starter', 'growth', 'scale', 'enterprise'];

type FormState = {
  customer_label: string;
  use_case: string;
  inference_mode: InferenceMode;
  tier: LicenseTier;
  max_qps: string;
  monthly_request_quota: string;
  allowed_providers: AllowedProvider[];
  capabilities: Capability[];
  byo_cloud_base_url: string;
  byo_cloud_api_key: string;
  stripe_customer_id: string;
  notes: string;
};

const DEFAULT_STATE: FormState = {
  customer_label: '',
  use_case: '',
  inference_mode: 'hybrie_cloud',
  tier: 'starter',
  max_qps: '',
  monthly_request_quota: '',
  allowed_providers: [],
  capabilities: ['llm'],
  byo_cloud_base_url: '',
  byo_cloud_api_key: '',
  stripe_customer_id: '',
  notes: '',
};

function readSearchParam(params: URLSearchParams, key: string): string | null {
  const value = params.get(key);
  if (!value) return null;
  return value.trim();
}

function parseList<T extends string>(raw: string | null, allowed: readonly T[]): T[] {
  if (!raw) return [];
  return raw
    .split(',')
    .map((s) => s.trim().toLowerCase() as T)
    .filter((value) => allowed.includes(value));
}

function buildInitialState(params: URLSearchParams): FormState {
  const next = { ...DEFAULT_STATE };
  const label = readSearchParam(params, 'customer_label');
  if (label) next.customer_label = label;
  const useCase = readSearchParam(params, 'use_case');
  if (useCase) next.use_case = useCase;
  const mode = readSearchParam(params, 'inference_mode');
  if (mode === 'byo_keys' || mode === 'byo_cloud' || mode === 'hybrie_cloud') {
    next.inference_mode = mode;
  }
  const tier = readSearchParam(params, 'tier');
  if (tier && TIERS.includes(tier as LicenseTier)) {
    next.tier = tier as LicenseTier;
  }
  const maxQps = readSearchParam(params, 'max_qps');
  if (maxQps) next.max_qps = maxQps;
  const quota = readSearchParam(params, 'monthly_request_quota');
  if (quota) next.monthly_request_quota = quota;
  const providers = parseList(readSearchParam(params, 'allowed_providers'), PROVIDERS);
  if (providers.length) next.allowed_providers = providers;
  const capabilities = parseList(readSearchParam(params, 'capabilities'), CAPABILITIES);
  if (capabilities.length) next.capabilities = capabilities;
  const stripe = readSearchParam(params, 'stripe_customer_id');
  if (stripe) next.stripe_customer_id = stripe;
  const cloudUrl = readSearchParam(params, 'byo_cloud_base_url');
  if (cloudUrl) next.byo_cloud_base_url = cloudUrl;
  return next;
}

export function NewLicenseWizardPage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const { addToast } = useToast();
  const [state, setState] = useState<FormState>(() => buildInitialState(searchParams));
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const isByoKeys = state.inference_mode === 'byo_keys';
  const isByoCloud = state.inference_mode === 'byo_cloud';

  const ready = useMemo(() => {
    if (!state.customer_label.trim()) return false;
    if (!state.use_case.trim()) return false;
    if (isByoKeys && state.allowed_providers.length === 0) return false;
    if (isByoCloud && !state.byo_cloud_base_url.trim()) return false;
    if (state.capabilities.length === 0) return false;
    return true;
  }, [
    isByoCloud,
    isByoKeys,
    state.allowed_providers.length,
    state.byo_cloud_base_url,
    state.capabilities.length,
    state.customer_label,
    state.use_case,
  ]);

  const update = <K extends keyof FormState>(key: K, value: FormState[K]) => {
    setState((prev) => ({ ...prev, [key]: value }));
  };

  const toggleListValue = <T extends string>(key: 'allowed_providers' | 'capabilities', value: T) => {
    setState((prev) => {
      const list = prev[key] as T[];
      const next = list.includes(value) ? list.filter((v) => v !== value) : [...list, value];
      return { ...prev, [key]: next } as FormState;
    });
  };

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!ready || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      const payload: IssueLicenseRequest = {
        customer_label: state.customer_label.trim(),
        inference_mode: state.inference_mode,
        tier: state.tier,
        use_case: state.use_case.trim() || null,
        capabilities: state.capabilities,
        max_qps: state.max_qps.trim() ? Number(state.max_qps) : null,
        monthly_request_quota: state.monthly_request_quota.trim()
          ? Number(state.monthly_request_quota)
          : null,
        stripe_customer_id: state.stripe_customer_id.trim() || null,
        notes: state.notes.trim() || null,
      };
      if (isByoKeys) {
        payload.allowed_providers = state.allowed_providers;
      }
      if (isByoCloud) {
        payload.byo_cloud_base_url = state.byo_cloud_base_url.trim() || null;
        payload.byo_cloud_api_key = state.byo_cloud_api_key.trim() || null;
      }
      const result = await issueLicense(payload);
      addToast(`License approved — ${result.license.customer_label || result.license.id}`, 'success');
      // Hand the api_key to the detail page via router state, then scrub it
      // when the detail page mounts. Never persist it to a query param or
      // any storage.
      navigate(`/ops/engineering/licenses/${encodeURIComponent(result.license.id)}`, {
        replace: true,
        state: {
          freshApiKey: result.api_key,
          freshLicense: result.license,
        },
      });
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Failed to issue license';
      setError(message);
      addToast(`Issue failed: ${message}`, 'error');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="finance-ops-theme h-screen overflow-y-auto bg-background">
      <header className="sticky top-0 z-10 border-b border-border bg-card px-6 py-4">
        <div className="mx-auto flex max-w-4xl items-center gap-3">
          <button
            type="button"
            onClick={() => navigate('/ops/engineering/licenses')}
            className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-border text-muted-foreground hover:bg-secondary"
            aria-label="Back to licenses"
          >
            <ArrowLeft className="h-4 w-4" />
          </button>
          <div>
            <h1 className="text-lg font-semibold text-foreground">Issue Hybrie license</h1>
            <p className="text-xs text-muted-foreground">
              Review what the engineering agent gathered and submit. The api_key will be shown ONCE on approval.
            </p>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-4xl px-6 py-6">
        <form onSubmit={handleSubmit} className="space-y-6">
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">Customer & use case</CardTitle>
            </CardHeader>
            <CardContent className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <Field label="Customer label" required>
                <input
                  type="text"
                  required
                  value={state.customer_label}
                  onChange={(event) => update('customer_label', event.target.value)}
                  data-testid="license-form-customer-label"
                  placeholder="acme-prod"
                  className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
                />
              </Field>
              <Field label="Stripe customer id">
                <input
                  type="text"
                  value={state.stripe_customer_id}
                  onChange={(event) => update('stripe_customer_id', event.target.value)}
                  data-testid="license-form-stripe-customer"
                  placeholder="cus_..."
                  className="w-full rounded-md border border-border bg-background px-3 py-2 font-mono text-sm focus:outline-none focus:ring-1 focus:ring-primary"
                />
              </Field>
              <Field label="Use case" required className="sm:col-span-2">
                <textarea
                  required
                  rows={2}
                  value={state.use_case}
                  onChange={(event) => update('use_case', event.target.value)}
                  data-testid="license-form-use-case"
                  placeholder="What will you use Hybrie for? (chat, VLM, code, TTS, etc.)"
                  className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
                />
              </Field>
            </CardContent>
          </Card>

          <PricingExplainer
            selectedMode={state.inference_mode}
            onSelectMode={(mode) => update('inference_mode', mode)}
          />

          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">Mode-specific config</CardTitle>
            </CardHeader>
            <CardContent className="grid grid-cols-1 gap-4">
              {isByoKeys ? (
                <Field label="Allowed providers" required>
                  <div className="flex flex-wrap gap-2">
                    {PROVIDERS.map((provider) => (
                      <ChipToggle
                        key={provider}
                        active={state.allowed_providers.includes(provider)}
                        onClick={() => toggleListValue('allowed_providers', provider)}
                        testId={`license-form-provider-${provider}`}
                      >
                        {provider}
                      </ChipToggle>
                    ))}
                  </div>
                </Field>
              ) : null}
              {isByoCloud ? (
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <Field label="BYO cloud base URL" required>
                    <input
                      type="url"
                      required
                      value={state.byo_cloud_base_url}
                      onChange={(event) => update('byo_cloud_base_url', event.target.value)}
                      data-testid="license-form-byo-cloud-url"
                      placeholder="https://hybrie.example.com"
                      className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
                    />
                  </Field>
                  <Field label="BYO cloud api key">
                    <input
                      type="password"
                      autoComplete="off"
                      value={state.byo_cloud_api_key}
                      onChange={(event) => update('byo_cloud_api_key', event.target.value)}
                      data-testid="license-form-byo-cloud-key"
                      placeholder="(stored encrypted server-side)"
                      className="w-full rounded-md border border-border bg-background px-3 py-2 font-mono text-sm focus:outline-none focus:ring-1 focus:ring-primary"
                    />
                  </Field>
                </div>
              ) : null}
              {!isByoKeys && !isByoCloud ? (
                <p className="text-xs text-muted-foreground">
                  Hybrie managed cloud — no extra config. Cloud endpoint and routing token are baked into the issued
                  license JWT.
                </p>
              ) : null}
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">Capabilities & scale</CardTitle>
            </CardHeader>
            <CardContent className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <Field label="Capabilities" required className="sm:col-span-2">
                <div className="flex flex-wrap gap-2">
                  {CAPABILITIES.map((cap) => (
                    <ChipToggle
                      key={cap}
                      active={state.capabilities.includes(cap)}
                      onClick={() => toggleListValue('capabilities', cap)}
                      testId={`license-form-capability-${cap}`}
                    >
                      {cap.toUpperCase()}
                    </ChipToggle>
                  ))}
                </div>
              </Field>
              <Field label="Tier">
                <select
                  value={state.tier}
                  onChange={(event) => update('tier', event.target.value as LicenseTier)}
                  data-testid="license-form-tier"
                  className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm capitalize focus:outline-none focus:ring-1 focus:ring-primary"
                >
                  {TIERS.map((tier) => (
                    <option key={tier} value={tier} className="capitalize">
                      {tier}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Max QPS">
                <input
                  type="number"
                  min="0"
                  value={state.max_qps}
                  onChange={(event) => update('max_qps', event.target.value)}
                  data-testid="license-form-max-qps"
                  placeholder="e.g. 50"
                  className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
                />
              </Field>
              <Field label="Monthly request quota" className="sm:col-span-2">
                <input
                  type="number"
                  min="0"
                  value={state.monthly_request_quota}
                  onChange={(event) => update('monthly_request_quota', event.target.value)}
                  data-testid="license-form-monthly-quota"
                  placeholder="e.g. 1000000"
                  className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
                />
              </Field>
              <Field label="Notes" className="sm:col-span-2">
                <textarea
                  rows={2}
                  value={state.notes}
                  onChange={(event) => update('notes', event.target.value)}
                  data-testid="license-form-notes"
                  placeholder="Anything else the platform team should know."
                  className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
                />
              </Field>
            </CardContent>
          </Card>

          {error ? (
            <div className="rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div>
          ) : null}

          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={() => navigate('/ops/engineering/chat')}
              className="rounded-md border border-border bg-card px-4 py-2 text-sm font-medium text-foreground hover:bg-secondary"
            >
              Back to chat
            </button>
            <button
              type="submit"
              disabled={!ready || submitting}
              data-testid="license-form-submit"
              className={cn(
                'inline-flex items-center gap-2 rounded-md px-4 py-2 text-sm font-semibold transition-colors',
                !ready || submitting
                  ? 'cursor-not-allowed bg-muted text-muted-foreground'
                  : 'bg-primary text-primary-foreground hover:bg-primary/90'
              )}
            >
              {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
              {submitting ? 'Submitting...' : 'Submit license request'}
            </button>
          </div>
        </form>
      </main>
    </div>
  );
}

function Field({
  label,
  required,
  className,
  children,
}: {
  label: string;
  required?: boolean;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <label className={cn('block', className)}>
      <span className="mb-1 block text-xs font-medium uppercase tracking-wide text-muted-foreground">
        {label}
        {required ? <span className="ml-1 text-red-500">*</span> : null}
      </span>
      {children}
    </label>
  );
}

function ChipToggle({
  active,
  onClick,
  children,
  testId,
}: {
  active: boolean;
  onClick: () => void;
  children: React.ReactNode;
  testId?: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      data-testid={testId}
      data-active={active ? 'true' : 'false'}
      className={cn(
        'rounded-full border px-3 py-1 text-xs font-semibold transition-colors',
        active
          ? 'border-primary bg-primary text-primary-foreground'
          : 'border-border bg-card text-foreground hover:bg-secondary'
      )}
    >
      {children}
    </button>
  );
}

export default NewLicenseWizardPage;
