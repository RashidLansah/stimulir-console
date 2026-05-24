/**
 * Adaptive Inference — workspace control surface over the HybrIE-routed
 * inference fleet. Rendered as a tab inside the Business Profiles overview
 * (and reusable wherever a business profile id is available).
 *
 * This component is the page-chrome-free body extracted from the original
 * standalone Settings page. It owns three subtabs:
 *  - Workspace API Keys
 *  - BYOK Credentials
 *  - Usage telemetry
 *
 * Pass `businessProfileId` from the parent. When omitted, the component
 * falls back to the active profile from `useBusiness()` so it can also be
 * used standalone without prop-drilling.
 */

import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  BarChart3,
  KeyRound,
  Layers,
  Plus,
  RefreshCw,
  X,
} from 'lucide-react';

import {
  AccessKeyRevealOnce,
  AccessKeysTable,
  type AccessKeyEnv,
  type AccessKeyRow,
  BYOKAddForm,
  type BYOKAddFormProvider,
  BYOKGrid,
  type BYOKProviderKey,
  type BYOKProviderStatus,
  type BYOKProviderTile,
  UsageChart,
  type UsageChartPoint,
  UsageTable,
  type UsageRow,
  type UsageMode,
  type UsageStatus,
} from '@/components/ext-apps/engineering-compute';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { useToast } from '@/components/ui/toaster';
import { useAppDialog } from '@/components/ui/app-dialog';
import { useBusiness } from '@/lib/business-context';
import apiClient from '@/lib/api/client';
import { cn } from '@/lib/utils';

// -----------------------------------------------------------------------------
// Types
// -----------------------------------------------------------------------------

type InferenceSubtab = 'api-keys' | 'byok' | 'usage';
type UsagePeriod = '7d' | '30d' | 'month';

interface NewKeyDraft {
  name: string;
  env: AccessKeyEnv;
  /** Stored as string so the input can be blank. Empty string = unlimited. */
  credit_limit_pence: string;
  credit_limit_reset_period: 'na' | 'daily' | 'weekly' | 'monthly';
  expiration_choice: 'never' | '7' | '30' | '90' | '365' | 'custom';
  /** Custom number-of-days field; only used when `expiration_choice === 'custom'`. */
  expiration_custom_days: string;
}

interface RevealedKey {
  api_key_id: string;
  name: string;
  env: AccessKeyEnv;
  prefix: string;
  secret: string;
}

// -----------------------------------------------------------------------------
// Helpers — tolerant mappers around backend payload variation
// -----------------------------------------------------------------------------

const INFERENCE_SUBTABS: Array<{ id: InferenceSubtab; label: string; Icon: typeof KeyRound }> = [
  { id: 'api-keys', label: 'API Keys', Icon: KeyRound },
  { id: 'byok', label: 'BYOK Credentials', Icon: Layers },
  { id: 'usage', label: 'Usage', Icon: BarChart3 },
];

const BYOK_FORM_PROVIDERS: Array<{ value: BYOKAddFormProvider; label: string }> = [
  { value: 'openai', label: 'OpenAI' },
  { value: 'anthropic', label: 'Anthropic' },
  { value: 'google_gemini', label: 'Google Gemini' },
  { value: 'mistral', label: 'Mistral' },
  { value: 'aws_bedrock', label: 'AWS Bedrock' },
  { value: 'azure_openai', label: 'Azure OpenAI' },
  { value: 'together_ai', label: 'Together AI' },
  { value: 'nebius', label: 'Nebius' },
];

const ENV_OPTIONS: AccessKeyEnv[] = ['prod', 'staging', 'dev'];
const RESET_PERIOD_OPTIONS: Array<{ value: NewKeyDraft['credit_limit_reset_period']; label: string }> = [
  { value: 'na', label: 'N/A' },
  { value: 'daily', label: 'Daily' },
  { value: 'weekly', label: 'Weekly' },
  { value: 'monthly', label: 'Monthly' },
];
const EXPIRATION_OPTIONS: Array<{ value: NewKeyDraft['expiration_choice']; label: string }> = [
  { value: 'never', label: 'No expiration' },
  { value: '7', label: '7 days' },
  { value: '30', label: '30 days' },
  { value: '90', label: '90 days' },
  { value: '365', label: '365 days' },
  { value: 'custom', label: 'Custom' },
];

const DEFAULT_NEW_KEY_DRAFT: NewKeyDraft = {
  name: '',
  env: 'prod',
  credit_limit_pence: '',
  credit_limit_reset_period: 'na',
  expiration_choice: 'never',
  expiration_custom_days: '',
};

const VALID_BYOK_PROVIDER_KEYS = new Set<BYOKProviderKey>(['openai', 'anthropic', 'gemini', 'mistral']);
const VALID_BYOK_STATUSES = new Set<BYOKProviderStatus>(['active', 'disabled', 'invalid', 'not_configured']);

/** Normalize a backend provider slug ("google_gemini") to the BYOKGrid's enum. */
function normalizeProviderKey(raw: unknown): BYOKProviderKey | null {
  if (typeof raw !== 'string') return null;
  const trimmed = raw.trim().toLowerCase();
  if (trimmed === 'google_gemini' || trimmed === 'gemini') return 'gemini';
  if (VALID_BYOK_PROVIDER_KEYS.has(trimmed as BYOKProviderKey)) return trimmed as BYOKProviderKey;
  return null;
}

function normalizeProviderStatus(raw: unknown): BYOKProviderStatus {
  if (typeof raw === 'string' && VALID_BYOK_STATUSES.has(raw as BYOKProviderStatus)) {
    return raw as BYOKProviderStatus;
  }
  return 'not_configured';
}

function normalizeEnv(raw: unknown): AccessKeyEnv {
  if (raw === 'prod' || raw === 'staging' || raw === 'dev') return raw;
  return 'prod';
}

function normalizeKeyStatus(raw: unknown): AccessKeyRow['status'] {
  if (raw === 'active' || raw === 'revoked' || raw === 'expired') return raw;
  return 'active';
}

function mapApiKeyRow(raw: any): AccessKeyRow | null {
  if (!raw || typeof raw !== 'object') return null;
  const id = String(raw.id ?? '').trim();
  if (!id) return null;
  return {
    id,
    name: String(raw.name ?? '—'),
    env: normalizeEnv(raw.env),
    prefix: String(raw.prefix ?? ''),
    created_by: String(raw.created_by_email ?? raw.created_by ?? '—'),
    last_used_at: raw.last_used_at ? String(raw.last_used_at) : null,
    status: normalizeKeyStatus(raw.status),
  };
}

function mapByokProviderTiles(raw: any): BYOKProviderTile[] {
  const list: any[] = Array.isArray(raw?.by_provider)
    ? raw.by_provider
    : Array.isArray(raw?.credentials)
      ? raw.credentials.map((c: any) => ({ provider: c?.provider, credential: c }))
      : Array.isArray(raw)
        ? raw.map((c: any) => ({ provider: c?.provider, credential: c }))
        : [];

  const tiles: BYOKProviderTile[] = [];
  for (const entry of list) {
    const providerKey = normalizeProviderKey(entry?.provider ?? entry?.credential?.provider);
    if (!providerKey) continue;
    const cred = entry?.credential ?? entry;
    tiles.push({
      provider: providerKey,
      label: typeof cred?.label === 'string' && cred.label.trim() ? cred.label : undefined,
      status: normalizeProviderStatus(cred?.status),
      last_verified_at: cred?.last_verified_at ? String(cred.last_verified_at) : null,
      last_error: cred?.last_error ? String(cred.last_error) : null,
    });
  }

  const present = new Set(tiles.map((t) => t.provider));
  for (const p of VALID_BYOK_PROVIDER_KEYS) {
    if (!present.has(p)) {
      tiles.push({ provider: p, status: 'not_configured', last_verified_at: null });
    }
  }
  return tiles;
}

function mapUsageMode(raw: unknown): UsageMode {
  if (raw === 'mi' || raw === 'byok' || raw === 'byoc') return raw;
  return 'mi';
}

function mapUsageStatus(raw: unknown): UsageStatus {
  if (raw === 'success' || raw === 'failed' || raw === 'rate_limited' || raw === 'timeout' || raw === 'blocked') return raw;
  return 'success';
}

function mapUsagePoints(raw: any): UsageChartPoint[] {
  const points: any[] = Array.isArray(raw?.points) ? raw.points : Array.isArray(raw) ? raw : [];
  return points
    .map((p) => {
      const ts = p?.ts ? String(p.ts) : p?.label ? String(p.label) : '';
      if (!ts) return null;
      return {
        ts,
        tokens_in: typeof p?.input_tokens === 'number' ? p.input_tokens : Number(p?.tokens_in ?? 0),
        tokens_out: typeof p?.output_tokens === 'number' ? p.output_tokens : Number(p?.tokens_out ?? 0),
        cost_gbp: typeof p?.cost_gbp === 'number' ? p.cost_gbp : Number(p?.cost_gbp ?? 0),
      } as UsageChartPoint;
    })
    .filter((p): p is UsageChartPoint => p !== null);
}

function mapUsageRows(raw: any): UsageRow[] {
  const events: any[] = Array.isArray(raw?.events) ? raw.events : Array.isArray(raw) ? raw : [];
  return events
    .map((e) => {
      const ts = e?.ts ? String(e.ts) : '';
      if (!ts) return null;
      return {
        id: e?.id ? String(e.id) : undefined,
        ts,
        provider: String(e?.provider ?? '—'),
        model: String(e?.model ?? '—'),
        mode: mapUsageMode(e?.mode),
        tokens_in: Number(e?.input_tokens ?? e?.tokens_in ?? 0),
        tokens_out: Number(e?.output_tokens ?? e?.tokens_out ?? 0),
        latency_ms: Number(e?.latency_ms ?? 0),
        cost_gbp: Number(e?.cost_gbp ?? 0),
        status: mapUsageStatus(e?.status),
      } as UsageRow;
    })
    .filter((r): r is UsageRow => r !== null);
}

function extractErrorMessage(err: unknown): string {
  if (typeof err === 'object' && err !== null) {
    const e = err as { response?: { data?: { detail?: unknown; message?: unknown } }; message?: unknown };
    const detail = e.response?.data?.detail;
    if (typeof detail === 'string' && detail.trim()) return detail;
    if (Array.isArray(detail)) {
      const first = detail.find((d) => typeof d?.msg === 'string');
      if (first?.msg) return String(first.msg);
    }
    if (typeof e.response?.data?.message === 'string') return e.response.data.message;
    if (typeof e.message === 'string' && e.message.trim()) return e.message;
  }
  return 'Request failed';
}

// -----------------------------------------------------------------------------
// Component
// -----------------------------------------------------------------------------

export interface InferenceSettingsProps {
  /**
   * Business profile id the inference fleet is scoped to. When empty, the
   * component falls back to `useBusiness().activeProfile?.id` so it can be
   * used standalone.
   */
  businessProfileId: string;
  className?: string;
  /** Optional override used by tests — pins the starting subtab. */
  initialSubtab?: InferenceSubtab;
}

export function InferenceSettings({
  businessProfileId,
  className,
  initialSubtab,
}: InferenceSettingsProps) {
  const { activeProfile } = useBusiness();
  const { addToast } = useToast();
  const dialog = useAppDialog();

  // Allow standalone use: prefer the prop, but fall back to the active profile.
  const resolvedProfileId = useMemo(() => {
    const trimmed = (businessProfileId || '').trim();
    return trimmed || activeProfile?.id || '';
  }, [businessProfileId, activeProfile?.id]);
  const hasProfile = Boolean(resolvedProfileId);

  const [subtab, setSubtab] = useState<InferenceSubtab>(initialSubtab ?? 'api-keys');

  // ---- API keys state ----
  const [apiKeyRows, setApiKeyRows] = useState<AccessKeyRow[]>([]);
  const [apiKeysLoading, setApiKeysLoading] = useState(false);
  const [showCreateForm, setShowCreateForm] = useState(false);
  const [draft, setDraft] = useState<NewKeyDraft>(DEFAULT_NEW_KEY_DRAFT);
  const [submitting, setSubmitting] = useState(false);
  const [revealedKey, setRevealedKey] = useState<RevealedKey | null>(null);

  // ---- BYOK state ----
  const [byokTiles, setByokTiles] = useState<BYOKProviderTile[]>(() => mapByokProviderTiles(null));
  const [byokLoading, setByokLoading] = useState(false);
  const [showByokForm, setShowByokForm] = useState(false);
  const [byokProvider, setByokProvider] = useState<BYOKAddFormProvider>('openai');

  // ---- Usage state ----
  const [usagePeriod, setUsagePeriod] = useState<UsagePeriod>('30d');
  const [usagePoints, setUsagePoints] = useState<UsageChartPoint[]>([]);
  const [usageRows, setUsageRows] = useState<UsageRow[]>([]);
  const [usageLoading, setUsageLoading] = useState(false);

  // ---- Fetchers ----
  const refreshApiKeys = useCallback(async () => {
    setApiKeysLoading(true);
    try {
      const resp = await apiClient.get('/api/v1/workspace/api-keys');
      const list = Array.isArray(resp?.data?.api_keys)
        ? resp.data.api_keys
        : Array.isArray(resp?.data)
          ? resp.data
          : [];
      setApiKeyRows(list.map(mapApiKeyRow).filter((r: AccessKeyRow | null): r is AccessKeyRow => r !== null));
    } catch (err) {
      addToast(`Could not load API keys: ${extractErrorMessage(err)}`, 'error', 5000);
    } finally {
      setApiKeysLoading(false);
    }
  }, [addToast]);

  const handleRevokeApiKey = useCallback(
    async (row: AccessKeyRow) => {
      // Confirm first — revoke is permanent (idempotent on the server but
      // the customer's apps using that key will start 401-ing immediately).
      const confirmed = await dialog.confirm({
        title: `Revoke API key "${row.name}"?`,
        message: (
          <div className="space-y-2 text-sm">
            <p>
              Once revoked, any clients still using this key will start receiving
              <code className="ml-1 rounded bg-secondary/60 px-1 py-0.5">401 Unauthorized</code>.
              This action is permanent — you cannot un-revoke; you'll need to mint a new key.
            </p>
            <p className="text-xs text-muted-foreground">
              Key prefix: <code className="rounded bg-secondary/60 px-1">{row.prefix}</code>
              {' · '}env: <code className="rounded bg-secondary/60 px-1 uppercase">{row.env}</code>
            </p>
          </div>
        ),
        confirmText: 'Revoke key',
        cancelText: 'Keep it',
        tone: 'destructive',
      });
      if (!confirmed) return;

      try {
        await apiClient.delete(`/api/v1/workspace/api-keys/${row.id}`);
        addToast(`API key "${row.name}" revoked.`, 'success', 3000);
        await refreshApiKeys();
      } catch (err) {
        addToast(
          `Could not revoke "${row.name}": ${extractErrorMessage(err)}`,
          'error',
          5000,
        );
      }
    },
    [addToast, dialog, refreshApiKeys],
  );

  const refreshByok = useCallback(async () => {
    setByokLoading(true);
    try {
      const resp = await apiClient.get('/api/v1/workspace/byok');
      setByokTiles(mapByokProviderTiles(resp?.data));
    } catch (err) {
      addToast(`Could not load BYOK credentials: ${extractErrorMessage(err)}`, 'error', 5000);
      setByokTiles(mapByokProviderTiles(null));
    } finally {
      setByokLoading(false);
    }
  }, [addToast]);

  const refreshUsage = useCallback(
    async (period: UsagePeriod) => {
      setUsageLoading(true);
      try {
        const [summaryResp, eventsResp] = await Promise.all([
          apiClient.get('/api/v1/usage/summary', { params: { window: period } }),
          apiClient.get('/api/v1/usage/events', { params: { limit: 50 } }),
        ]);
        setUsagePoints(mapUsagePoints(summaryResp?.data));
        setUsageRows(mapUsageRows(eventsResp?.data));
      } catch (err) {
        addToast(`Could not load usage: ${extractErrorMessage(err)}`, 'error', 5000);
      } finally {
        setUsageLoading(false);
      }
    },
    [addToast],
  );

  // Load each subtab's data the first time it becomes visible.
  useEffect(() => {
    if (subtab === 'api-keys') {
      void refreshApiKeys();
    } else if (subtab === 'byok') {
      void refreshByok();
    } else if (subtab === 'usage') {
      void refreshUsage(usagePeriod);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [subtab]);

  // Refetch usage when the period changes (only while the Usage subtab is active).
  useEffect(() => {
    if (subtab !== 'usage') return;
    void refreshUsage(usagePeriod);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [usagePeriod]);

  const handleOpenCreateForm = () => {
    setDraft(DEFAULT_NEW_KEY_DRAFT);
    setShowCreateForm(true);
  };

  const handleCloseCreateForm = () => {
    setShowCreateForm(false);
    setDraft(DEFAULT_NEW_KEY_DRAFT);
  };

  const handleDismissRevealedKey = async () => {
    setRevealedKey(null);
    await refreshApiKeys();
  };

  // NOTE: The backend `ApiKeyCreateIn` schema is being extended in parallel
  // to accept `credit_limit_pence`, `credit_limit_reset_period`, and
  // `expires_in_days`. Until that lands Pydantic silently drops unknown
  // fields, so the form is forward-compatible.
  const buildCreatePayload = (d: NewKeyDraft): Record<string, unknown> => {
    const payload: Record<string, unknown> = {
      name: d.name.trim(),
      env: d.env,
    };

    const creditTrimmed = d.credit_limit_pence.trim();
    if (creditTrimmed) {
      const credit = Number(creditTrimmed);
      if (Number.isFinite(credit) && credit >= 0) {
        payload.credit_limit_pence = Math.trunc(credit);
      }
    }
    if (d.credit_limit_reset_period !== 'na') {
      payload.credit_limit_reset_period = d.credit_limit_reset_period;
    }
    if (d.expiration_choice === 'custom') {
      const customDays = Number(d.expiration_custom_days.trim());
      if (Number.isFinite(customDays) && customDays > 0) {
        payload.expires_in_days = Math.min(Math.trunc(customDays), 3650);
      }
    } else if (d.expiration_choice !== 'never') {
      payload.expires_in_days = Number(d.expiration_choice);
    }

    return payload;
  };

  const handleSubmitCreate = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const name = draft.name.trim();
    if (!name) {
      addToast('Name is required for the new key.', 'error');
      return;
    }
    setSubmitting(true);
    try {
      const resp = await apiClient.post('/api/v1/workspace/api-keys', buildCreatePayload(draft));
      const data = resp?.data ?? {};
      const apiKeyId = String(data.id ?? '');
      const secret = String(data.key ?? data.secret ?? '');
      const prefix = String(data.prefix ?? '');
      if (!secret) {
        addToast('Key created but the secret was not returned by the server.', 'warning', 6000);
      } else {
        setRevealedKey({
          api_key_id: apiKeyId || `pending-${Date.now()}`,
          name,
          env: draft.env,
          prefix,
          secret,
        });
      }
      addToast(`API key "${name}" created.`, 'success');
      setShowCreateForm(false);
      setDraft(DEFAULT_NEW_KEY_DRAFT);
      void refreshApiKeys();
    } catch (err) {
      addToast(`Could not create API key: ${extractErrorMessage(err)}`, 'error', 6000);
    } finally {
      setSubmitting(false);
    }
  };

  const handleOpenByokForm = () => {
    setByokProvider('openai');
    setShowByokForm(true);
  };

  const handleCloseByokForm = () => {
    setShowByokForm(false);
  };

  const handleByokStored = async () => {
    setShowByokForm(false);
    await refreshByok();
  };

  return (
    <div className={cn('min-w-0', className)} data-testid="inference-settings">
      {/* Subtabs */}
      <div className="mb-6 border-b border-border" role="tablist" aria-label="Adaptive Inference subsections">
        <div className="flex flex-wrap gap-1">
          {INFERENCE_SUBTABS.map((tab) => {
            const Icon = tab.Icon;
            const isActive = tab.id === subtab;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={isActive}
                onClick={() => setSubtab(tab.id)}
                data-testid={`inference-subtab-${tab.id}`}
                className={cn(
                  'inline-flex items-center gap-2 border-b-2 px-3 py-2 text-sm transition-colors',
                  isActive
                    ? 'border-primary font-medium text-foreground'
                    : 'border-transparent text-muted-foreground hover:text-foreground',
                )}
              >
                <Icon className="h-4 w-4" />
                {tab.label}
              </button>
            );
          })}
        </div>
      </div>

      {subtab === 'api-keys' ? (
        <InferenceApiKeysPanel
          rows={apiKeyRows}
          loading={apiKeysLoading}
          showCreateForm={showCreateForm}
          onOpenCreateForm={handleOpenCreateForm}
          onCloseCreateForm={handleCloseCreateForm}
          draft={draft}
          onDraftChange={setDraft}
          submitting={submitting}
          onSubmitCreate={handleSubmitCreate}
          revealedKey={revealedKey}
          onDismissRevealedKey={handleDismissRevealedKey}
          onRefresh={refreshApiKeys}
          onRevoke={handleRevokeApiKey}
          hasProfile={hasProfile}
        />
      ) : null}

      {subtab === 'byok' ? (
        <InferenceByokPanel
          tiles={byokTiles}
          loading={byokLoading}
          showForm={showByokForm}
          onOpenForm={handleOpenByokForm}
          onCloseForm={handleCloseByokForm}
          provider={byokProvider}
          onProviderChange={setByokProvider}
          onStored={handleByokStored}
          onRefresh={refreshByok}
          businessProfileId={resolvedProfileId || undefined}
        />
      ) : null}

      {subtab === 'usage' ? (
        <InferenceUsagePanel
          period={usagePeriod}
          onPeriodChange={setUsagePeriod}
          points={usagePoints}
          rows={usageRows}
          loading={usageLoading}
          onRefresh={() => refreshUsage(usagePeriod)}
        />
      ) : null}
    </div>
  );
}

// -----------------------------------------------------------------------------
// API Keys subtab
// -----------------------------------------------------------------------------

interface InferenceApiKeysPanelProps {
  rows: AccessKeyRow[];
  loading: boolean;
  showCreateForm: boolean;
  onOpenCreateForm: () => void;
  onCloseCreateForm: () => void;
  draft: NewKeyDraft;
  onDraftChange: (draft: NewKeyDraft) => void;
  submitting: boolean;
  onSubmitCreate: (event: React.FormEvent<HTMLFormElement>) => void;
  revealedKey: RevealedKey | null;
  onDismissRevealedKey: () => void;
  onRefresh: () => void;
  onRevoke: (row: AccessKeyRow) => void | Promise<void>;
  hasProfile: boolean;
}

function InferenceApiKeysPanel({
  rows,
  loading,
  showCreateForm,
  onOpenCreateForm,
  onCloseCreateForm,
  draft,
  onDraftChange,
  submitting,
  onSubmitCreate,
  revealedKey,
  onDismissRevealedKey,
  onRefresh,
  onRevoke,
  hasProfile,
}: InferenceApiKeysPanelProps) {
  return (
    <div className="space-y-4" data-testid="inference-section-api-keys">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h3 className="text-lg font-semibold">Workspace API keys</h3>
          <p className="text-sm text-muted-foreground">
            Issued keys for the HybrIE SDK and console-side automation. Plaintext is shown once at
            creation.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onRefresh}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-md border border-border bg-background px-3 py-1.5 text-xs font-medium text-foreground transition-colors hover:bg-secondary/60 disabled:cursor-not-allowed disabled:opacity-50"
            aria-label="Refresh API keys"
          >
            <RefreshCw className={cn('h-3.5 w-3.5', loading && 'animate-spin')} />
            Refresh
          </button>
          <button
            type="button"
            onClick={onOpenCreateForm}
            disabled={!hasProfile}
            data-testid="inference-new-key-button"
            className="inline-flex items-center gap-1.5 rounded-md bg-primary px-3 py-1.5 text-xs font-semibold text-primary-foreground transition-colors hover:bg-primary/90 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Plus className="h-3.5 w-3.5" />
            New key
          </button>
        </div>
      </div>

      {!hasProfile ? (
        <Card className="border-dashed">
          <CardContent className="p-6 text-sm text-muted-foreground">
            Select a business profile before creating workspace API keys.
          </CardContent>
        </Card>
      ) : null}

      {showCreateForm ? (
        <Card className="border-border" data-testid="inference-new-key-form">
          <CardHeader className="flex flex-row items-start justify-between gap-3 space-y-0 p-4">
            <div>
              <CardTitle className="text-base">Create workspace API key</CardTitle>
              <CardDescription className="text-xs">
                The secret is shown once after creation. Treat it like a password.
              </CardDescription>
            </div>
            <button
              type="button"
              onClick={onCloseCreateForm}
              className="rounded-md p-1 text-muted-foreground transition-colors hover:bg-secondary/60 hover:text-foreground"
              aria-label="Close form"
            >
              <X className="h-4 w-4" />
            </button>
          </CardHeader>
          <CardContent className="p-4 pt-0">
            <form onSubmit={onSubmitCreate} className="grid gap-4">
              <div className="grid gap-1">
                <label htmlFor="inference-key-name" className="text-xs font-medium text-muted-foreground">
                  Name <span className="text-destructive">*</span>
                </label>
                <input
                  id="inference-key-name"
                  type="text"
                  value={draft.name}
                  onChange={(e) => onDraftChange({ ...draft, name: e.target.value })}
                  required
                  maxLength={255}
                  autoComplete="off"
                  placeholder="prod-default"
                  className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                />
              </div>

              <div className="grid gap-1">
                <label htmlFor="inference-key-env" className="text-xs font-medium text-muted-foreground">
                  Environment
                </label>
                <select
                  id="inference-key-env"
                  value={draft.env}
                  onChange={(e) => onDraftChange({ ...draft, env: normalizeEnv(e.target.value) })}
                  className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  {ENV_OPTIONS.map((env) => (
                    <option key={env} value={env}>
                      {env}
                    </option>
                  ))}
                </select>
              </div>

              <div className="grid gap-1">
                <label htmlFor="inference-key-credit" className="text-xs font-medium text-muted-foreground">
                  Credit limit (pence)
                </label>
                <input
                  id="inference-key-credit"
                  type="number"
                  min={0}
                  step={1}
                  value={draft.credit_limit_pence}
                  onChange={(e) => onDraftChange({ ...draft, credit_limit_pence: e.target.value })}
                  placeholder="Leave blank for unlimited"
                  className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                />
              </div>

              <div className="grid gap-1">
                <label htmlFor="inference-key-reset" className="text-xs font-medium text-muted-foreground">
                  Reset limit every
                </label>
                <select
                  id="inference-key-reset"
                  value={draft.credit_limit_reset_period}
                  onChange={(e) =>
                    onDraftChange({
                      ...draft,
                      credit_limit_reset_period: e.target.value as NewKeyDraft['credit_limit_reset_period'],
                    })
                  }
                  className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  {RESET_PERIOD_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>

              <div className="grid gap-1">
                <label htmlFor="inference-key-expiration" className="text-xs font-medium text-muted-foreground">
                  Expiration
                </label>
                <select
                  id="inference-key-expiration"
                  value={draft.expiration_choice}
                  onChange={(e) =>
                    onDraftChange({
                      ...draft,
                      expiration_choice: e.target.value as NewKeyDraft['expiration_choice'],
                    })
                  }
                  className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  {EXPIRATION_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
                {draft.expiration_choice === 'custom' ? (
                  <input
                    type="number"
                    min={1}
                    max={3650}
                    step={1}
                    value={draft.expiration_custom_days}
                    onChange={(e) => onDraftChange({ ...draft, expiration_custom_days: e.target.value })}
                    placeholder="Number of days (1–3650)"
                    className="mt-2 w-full rounded-md border border-border bg-background px-3 py-2 text-sm text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  />
                ) : null}
              </div>

              <div className="flex items-center justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={onCloseCreateForm}
                  className="inline-flex items-center rounded-md border border-border bg-background px-3 py-1.5 text-xs font-medium text-foreground transition-colors hover:bg-secondary/60"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={submitting || !draft.name.trim()}
                  className="inline-flex items-center gap-1.5 rounded-md bg-primary px-3 py-1.5 text-xs font-semibold text-primary-foreground transition-colors hover:bg-primary/90 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {submitting ? 'Creating…' : 'Create key'}
                </button>
              </div>
            </form>
          </CardContent>
        </Card>
      ) : null}

      {revealedKey ? (
        <div className="space-y-2" data-testid="inference-revealed-key">
          <AccessKeyRevealOnce
            api_key_id={revealedKey.api_key_id}
            secret={revealedKey.secret}
            prefix={revealedKey.prefix}
            name={revealedKey.name}
            env={revealedKey.env}
          />
          <div className="flex justify-end">
            <button
              type="button"
              onClick={onDismissRevealedKey}
              className="inline-flex items-center rounded-md border border-border bg-background px-3 py-1.5 text-xs font-medium text-foreground transition-colors hover:bg-secondary/60"
            >
              Done
            </button>
          </div>
        </div>
      ) : null}

      <AccessKeysTable rows={rows} onRevoke={onRevoke} />
    </div>
  );
}

// -----------------------------------------------------------------------------
// BYOK subtab
// -----------------------------------------------------------------------------

interface InferenceByokPanelProps {
  tiles: BYOKProviderTile[];
  loading: boolean;
  showForm: boolean;
  onOpenForm: () => void;
  onCloseForm: () => void;
  provider: BYOKAddFormProvider;
  onProviderChange: (provider: BYOKAddFormProvider) => void;
  onStored: () => void;
  onRefresh: () => void;
  businessProfileId?: string;
}

function InferenceByokPanel({
  tiles,
  loading,
  showForm,
  onOpenForm,
  onCloseForm,
  provider,
  onProviderChange,
  onStored,
  onRefresh,
  businessProfileId,
}: InferenceByokPanelProps) {
  return (
    <div className="space-y-4" data-testid="inference-section-byok">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h3 className="text-lg font-semibold">Bring-your-own-key credentials</h3>
          <p className="text-sm text-muted-foreground">
            Connect vendor keys you already own. Requests route directly from the HybrIE SDK to the
            provider; we never store plaintext after the encrypted write.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onRefresh}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-md border border-border bg-background px-3 py-1.5 text-xs font-medium text-foreground transition-colors hover:bg-secondary/60 disabled:cursor-not-allowed disabled:opacity-50"
            aria-label="Refresh BYOK credentials"
          >
            <RefreshCw className={cn('h-3.5 w-3.5', loading && 'animate-spin')} />
            Refresh
          </button>
          <button
            type="button"
            onClick={onOpenForm}
            data-testid="inference-add-byok-button"
            className="inline-flex items-center gap-1.5 rounded-md bg-primary px-3 py-1.5 text-xs font-semibold text-primary-foreground transition-colors hover:bg-primary/90"
          >
            <Plus className="h-3.5 w-3.5" />
            Add credential
          </button>
        </div>
      </div>

      {showForm ? (
        <Card className="border-border" data-testid="inference-byok-form">
          <CardHeader className="flex flex-row items-start justify-between gap-3 space-y-0 p-4">
            <div>
              <CardTitle className="text-base">Add a BYOK credential</CardTitle>
              <CardDescription className="text-xs">
                Pick the provider, then paste the API key in the secure form below.
              </CardDescription>
            </div>
            <button
              type="button"
              onClick={onCloseForm}
              className="rounded-md p-1 text-muted-foreground transition-colors hover:bg-secondary/60 hover:text-foreground"
              aria-label="Close form"
            >
              <X className="h-4 w-4" />
            </button>
          </CardHeader>
          <CardContent className="space-y-4 p-4 pt-0">
            <div className="grid gap-1">
              <label htmlFor="inference-byok-provider-select" className="text-xs font-medium text-muted-foreground">
                Provider
              </label>
              <select
                id="inference-byok-provider-select"
                value={provider}
                onChange={(e) => onProviderChange(e.target.value as BYOKAddFormProvider)}
                className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                {BYOK_FORM_PROVIDERS.map((p) => (
                  <option key={p.value} value={p.value}>
                    {p.label}
                  </option>
                ))}
              </select>
            </div>
            <BYOKAddForm
              key={provider}
              provider={provider}
              business_profile_id={businessProfileId}
              onStored={onStored}
            />
          </CardContent>
        </Card>
      ) : null}

      <BYOKGrid
        providers={tiles}
        onConfigure={(providerKey) => {
          // Map the BYOKGrid's narrow provider enum to the form's wider one.
          const formProvider =
            providerKey === 'gemini' ? 'google_gemini' : (providerKey as BYOKAddFormProvider);
          onProviderChange(formProvider);
          onOpenForm();
        }}
      />
    </div>
  );
}

// -----------------------------------------------------------------------------
// Usage subtab
// -----------------------------------------------------------------------------

interface InferenceUsagePanelProps {
  period: UsagePeriod;
  onPeriodChange: (period: UsagePeriod) => void;
  points: UsageChartPoint[];
  rows: UsageRow[];
  loading: boolean;
  onRefresh: () => void;
}

function InferenceUsagePanel({
  period,
  onPeriodChange,
  points,
  rows,
  loading,
  onRefresh,
}: InferenceUsagePanelProps) {
  const periods: Array<{ value: UsagePeriod; label: string }> = [
    { value: '7d', label: '7d' },
    { value: '30d', label: '30d' },
    { value: 'month', label: 'Month' },
  ];

  // Map our local UsagePeriod to the underlying UsageChart `window` prop.
  const chartWindow = period === 'month' ? 'mtd' : period;

  return (
    <div className="space-y-4" data-testid="inference-section-usage">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-lg font-semibold">Usage</h3>
          <p className="text-sm text-muted-foreground">
            Tokens, latency, and cost across MI, BYOK, and BYOC routes.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <div className="inline-flex overflow-hidden rounded-md border border-border bg-background">
            {periods.map((p) => (
              <button
                key={p.value}
                type="button"
                onClick={() => onPeriodChange(p.value)}
                aria-pressed={p.value === period}
                data-testid={`inference-usage-period-${p.value}`}
                className={cn(
                  'px-3 py-1.5 text-xs font-medium transition-colors',
                  p.value === period
                    ? 'bg-secondary text-foreground'
                    : 'text-muted-foreground hover:bg-secondary/60',
                )}
              >
                {p.label}
              </button>
            ))}
          </div>
          <button
            type="button"
            onClick={onRefresh}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-md border border-border bg-background px-3 py-1.5 text-xs font-medium text-foreground transition-colors hover:bg-secondary/60 disabled:cursor-not-allowed disabled:opacity-50"
            aria-label="Refresh usage"
          >
            <RefreshCw className={cn('h-3.5 w-3.5', loading && 'animate-spin')} />
            Refresh
          </button>
        </div>
      </div>

      <UsageChart data={points} window={chartWindow} group_by="none" />
      <UsageTable rows={rows} />
    </div>
  );
}

export default InferenceSettings;
