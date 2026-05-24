import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import {
  Activity,
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  CircleDashed,
  Cpu,
  Eye,
  EyeOff,
  Key,
  Loader2,
  Plus,
  Power,
  PowerOff,
  RefreshCw,
  Trash2,
  XCircle,
} from 'lucide-react';

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { useToast } from '@/components/ui/toaster';
import { useAppDialog } from '@/components/ui/app-dialog';
import apiClient from '@/lib/api/client';
import { cn } from '@/lib/utils';

// ---------------------------------------------------------------------------
// Types — mirror the backend response shape documented in the task spec.
// ---------------------------------------------------------------------------

export type ManagedInferenceProvider =
  | 'nebius'
  | 'aws_bedrock'
  | 'together_ai'
  | 'azure_openai';

export type ManagedInferenceStatus = 'active' | 'disabled' | 'invalid';

export interface ManagedInferenceRow {
  id: string;
  provider: ManagedInferenceProvider | string;
  display_name: string | null;
  status: ManagedInferenceStatus | string;
  masked_secret: string | null;
  upstream_base_url: string | null;
  last_verified_at: string | null;
  last_error: string | null;
  updated_at: string | null;
  updated_by_email: string | null;
}

export interface ManagedInferenceWorkspaceRollup {
  business_profile_id: string;
  name: string;
  requests: number;
  cost_pence: number;
}

export interface ManagedInferenceProviderRollup {
  provider: string;
  requests: number;
  cost_pence: number;
}

export interface ManagedInferenceUsageRollup {
  period_start: string;
  period_end: string;
  total_cost_pence: number;
  total_cost_gbp: number;
  requests: number;
  by_workspace: ManagedInferenceWorkspaceRollup[];
  by_provider: ManagedInferenceProviderRollup[];
}

type StatusFilter = 'all' | ManagedInferenceStatus;
type PeriodSelection = 'this_month' | 'last_month' | 'last_3_months';

const PROVIDER_LABELS: Record<string, string> = {
  nebius: 'Nebius',
  aws_bedrock: 'AWS Bedrock',
  together_ai: 'Together AI',
  azure_openai: 'Azure OpenAI',
};

const PROVIDER_OPTIONS: { value: ManagedInferenceProvider; label: string; disabled?: boolean }[] = [
  { value: 'nebius', label: 'Nebius' },
  { value: 'aws_bedrock', label: 'AWS Bedrock (coming soon)', disabled: true },
  { value: 'together_ai', label: 'Together AI (coming soon)', disabled: true },
  { value: 'azure_openai', label: 'Azure OpenAI (coming soon)', disabled: true },
];

const PERIOD_OPTIONS: { value: PeriodSelection; label: string }[] = [
  { value: 'this_month', label: 'This month' },
  { value: 'last_month', label: 'Last month' },
  { value: 'last_3_months', label: 'Last 3 months' },
];

const STATUS_FILTERS: { value: StatusFilter; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'active', label: 'Active' },
  { value: 'disabled', label: 'Disabled' },
  { value: 'invalid', label: 'Invalid' },
];

const DEFAULT_UPSTREAM_PLACEHOLDER = 'https://api.studio.nebius.ai (default)';

function providerLabel(provider: string | null | undefined): string {
  if (!provider) return 'unknown';
  return PROVIDER_LABELS[provider] ?? provider;
}

function statusBadgeClass(status: string | null | undefined): string {
  if (status === 'active') return 'bg-primary/10 text-primary';
  if (status === 'disabled') return 'bg-muted text-muted-foreground';
  if (status === 'invalid') return 'bg-destructive/10 text-destructive';
  return 'bg-secondary text-muted-foreground';
}

function statusIcon(status: string | null | undefined) {
  if (status === 'active') return CheckCircle2;
  if (status === 'disabled') return CircleDashed;
  if (status === 'invalid') return XCircle;
  return AlertTriangle;
}

function formatRelativeTime(value: string | null | undefined): string {
  if (!value) return 'Never';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const diffMs = Date.now() - date.getTime();
  const diffSec = Math.round(diffMs / 1000);
  if (diffSec < 60) return diffSec <= 1 ? 'just now' : `${diffSec}s ago`;
  const diffMin = Math.round(diffSec / 60);
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHour = Math.round(diffMin / 60);
  if (diffHour < 24) return `${diffHour}h ago`;
  const diffDay = Math.round(diffHour / 24);
  if (diffDay < 30) return `${diffDay}d ago`;
  return date.toLocaleDateString();
}

function formatAbsolute(value: string | null | undefined): string {
  if (!value) return 'Never';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString();
}

function formatGbp(pence: number | null | undefined): string {
  const safe = typeof pence === 'number' && Number.isFinite(pence) ? pence : 0;
  const gbp = safe / 100;
  return `£${gbp.toFixed(2)}`;
}

function extractErrorMessage(err: unknown): string | null {
  if (typeof err === 'object' && err !== null) {
    const e = err as { response?: { data?: { detail?: unknown; message?: unknown } }; message?: unknown };
    const detail = e.response?.data?.detail;
    if (typeof detail === 'string' && detail.trim()) return detail;
    if (typeof e.response?.data?.message === 'string' && e.response.data.message.trim()) {
      return e.response.data.message;
    }
    if (typeof e.message === 'string' && e.message.trim()) return e.message;
  }
  return null;
}

// ---------------------------------------------------------------------------
// Page component
// ---------------------------------------------------------------------------

export interface AdminManagedInferenceProps {
  className?: string;
}

export function AdminManagedInference({ className }: AdminManagedInferenceProps) {
  const { addToast } = useToast();
  const { confirm } = useAppDialog();

  const [rows, setRows] = useState<ManagedInferenceRow[]>([]);
  const [rowsLoading, setRowsLoading] = useState(true);
  const [rowsError, setRowsError] = useState<string | null>(null);

  const [usage, setUsage] = useState<ManagedInferenceUsageRollup | null>(null);
  const [usageLoading, setUsageLoading] = useState(true);
  const [usageError, setUsageError] = useState<string | null>(null);
  const [period, setPeriod] = useState<PeriodSelection>('this_month');

  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all');

  const [showRotate, setShowRotate] = useState(false);
  const [rotateProvider, setRotateProvider] = useState<ManagedInferenceProvider>('nebius');
  const [rotateDisplayName, setRotateDisplayName] = useState('');
  const [rotateBaseUrl, setRotateBaseUrl] = useState('');
  const [rotateSecret, setRotateSecret] = useState('');
  const [revealSecret, setRevealSecret] = useState(false);
  const [submittingRotate, setSubmittingRotate] = useState(false);

  const [verifyingId, setVerifyingId] = useState<string | null>(null);
  const [activatingId, setActivatingId] = useState<string | null>(null);
  const [disablingId, setDisablingId] = useState<string | null>(null);
  const [removingId, setRemovingId] = useState<string | null>(null);

  // -------------------------------------------------------------------------
  // Fetchers
  // -------------------------------------------------------------------------

  const fetchRows = useCallback(async () => {
    setRowsLoading(true);
    setRowsError(null);
    try {
      const response = await apiClient.get<
        | { configs?: ManagedInferenceRow[]; items?: ManagedInferenceRow[] }
        | ManagedInferenceRow[]
      >('/api/v1/admin/managed-inference');
      const data = response?.data;
      // Backend ships `{configs: [...]}`; also accept `{items: [...]}` and a
      // bare array for forward/backward compatibility.
      const items: ManagedInferenceRow[] = Array.isArray(data)
        ? data
        : Array.isArray((data as { configs?: ManagedInferenceRow[] })?.configs)
          ? (data as { configs: ManagedInferenceRow[] }).configs
          : Array.isArray((data as { items?: ManagedInferenceRow[] })?.items)
            ? (data as { items: ManagedInferenceRow[] }).items
            : [];
      setRows(items);
    } catch (err) {
      const message = extractErrorMessage(err) ?? 'Failed to load managed inference credentials.';
      setRowsError(message);
      setRows([]);
    } finally {
      setRowsLoading(false);
    }
  }, []);

  const fetchUsage = useCallback(
    async (selection: PeriodSelection) => {
      setUsageLoading(true);
      setUsageError(null);
      try {
        const response = await apiClient.get<ManagedInferenceUsageRollup>(
          '/api/v1/admin/managed-inference/usage-rollup',
          { params: { period: selection } },
        );
        setUsage(response?.data ?? null);
      } catch (err) {
        const message = extractErrorMessage(err) ?? 'Failed to load usage rollup.';
        setUsageError(message);
        setUsage(null);
      } finally {
        setUsageLoading(false);
      }
    },
    [],
  );

  useEffect(() => {
    void fetchRows();
  }, [fetchRows]);

  useEffect(() => {
    void fetchUsage(period);
  }, [fetchUsage, period]);

  // -------------------------------------------------------------------------
  // Derived state
  // -------------------------------------------------------------------------

  // Strict check: is there a real `status='active'` row right now?
  // Drives the "Set" vs "Rotate" copy — rotating means replacing something
  // that exists; if there's nothing to replace, the action is "Set credential".
  const hasActiveProvider = useMemo(() => rows.some((r) => r.status === 'active'), [rows]);
  const actionVerb = hasActiveProvider ? 'Rotate' : 'Set';
  const actionVerbLower = hasActiveProvider ? 'rotated' : 'saved';

  const activeRow = useMemo<ManagedInferenceRow | null>(() => {
    const active = rows.find((r) => r.status === 'active');
    if (active) return active;
    // Fall back to the most recently updated row so the hero card still
    // surfaces SOMETHING when no row is active (e.g. all invalid).
    if (rows.length === 0) return null;
    return [...rows].sort((a, b) => {
      const at = a.updated_at ? new Date(a.updated_at).getTime() : 0;
      const bt = b.updated_at ? new Date(b.updated_at).getTime() : 0;
      return bt - at;
    })[0];
  }, [rows]);

  const filteredRows = useMemo(() => {
    if (statusFilter === 'all') return rows;
    return rows.filter((row) => row.status === statusFilter);
  }, [rows, statusFilter]);

  const activeWorkspaceCount = useMemo(() => {
    if (!usage?.by_workspace) return 0;
    const ids = new Set<string>();
    for (const workspace of usage.by_workspace) {
      if (workspace.business_profile_id) ids.add(workspace.business_profile_id);
    }
    return ids.size;
  }, [usage]);

  const topWorkspaces = useMemo(() => {
    if (!usage?.by_workspace) return [];
    return [...usage.by_workspace]
      .sort((a, b) => (b.cost_pence ?? 0) - (a.cost_pence ?? 0))
      .slice(0, 10);
  }, [usage]);

  const showByProvider = (usage?.by_provider?.length ?? 0) > 1;

  // -------------------------------------------------------------------------
  // Actions
  // -------------------------------------------------------------------------

  const handleOpenRotate = useCallback(
    (provider?: ManagedInferenceProvider, displayName?: string | null, baseUrl?: string | null) => {
      setRotateProvider(provider ?? 'nebius');
      setRotateDisplayName(displayName ?? '');
      setRotateBaseUrl(baseUrl ?? '');
      setRotateSecret('');
      setRevealSecret(false);
      setShowRotate(true);
    },
    [],
  );

  const handleCloseRotate = useCallback(() => {
    setShowRotate(false);
    setRotateSecret('');
    setRevealSecret(false);
  }, []);

  const handleSubmitRotate = useCallback(
    async (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      if (!rotateSecret.trim() || submittingRotate) return;
      setSubmittingRotate(true);
      try {
        const body: Record<string, unknown> = {
          provider: rotateProvider,
          secret: rotateSecret.trim(),
        };
        const trimmedDisplay = rotateDisplayName.trim();
        if (trimmedDisplay) body.display_name = trimmedDisplay;
        const trimmedBaseUrl = rotateBaseUrl.trim();
        if (trimmedBaseUrl) body.upstream_base_url = trimmedBaseUrl;
        await apiClient.post('/api/v1/admin/managed-inference', body);
        // Drop the secret from React state immediately so it can't linger.
        setRotateSecret('');
        addToast(`Credential ${actionVerbLower} for ${providerLabel(rotateProvider)}`, 'success', 5000);
        setShowRotate(false);
        setRevealSecret(false);
        await fetchRows();
      } catch (err) {
        setRotateSecret('');
        const actionGerund = hasActiveProvider ? 'rotate' : 'save';
        const message = extractErrorMessage(err) ?? `Could not ${actionGerund} credential. Try again.`;
        const label = hasActiveProvider ? 'Rotation' : 'Save';
        addToast(`${label} failed: ${message}`, 'error', 6000);
      } finally {
        setSubmittingRotate(false);
      }
    },
    [rotateProvider, rotateSecret, rotateDisplayName, rotateBaseUrl, submittingRotate, addToast, fetchRows, hasActiveProvider, actionVerbLower],
  );

  const handleVerify = useCallback(
    async (row: ManagedInferenceRow) => {
      if (verifyingId) return;
      setVerifyingId(row.id);
      try {
        const response = await apiClient.post<{ ok?: boolean; success?: boolean; message?: string }>(
          `/api/v1/admin/managed-inference/${row.id}/verify`,
        );
        const ok = response?.data?.ok ?? response?.data?.success ?? true;
        const messageText = response?.data?.message;
        addToast(
          ok
            ? `Verified ${providerLabel(row.provider)} upstream`
            : `Verification failed${messageText ? `: ${messageText}` : ''}`,
          ok ? 'success' : 'error',
          5000,
        );
        await fetchRows();
      } catch (err) {
        const message = extractErrorMessage(err) ?? 'Verification request failed.';
        addToast(`Verification failed: ${message}`, 'error', 6000);
      } finally {
        setVerifyingId(null);
      }
    },
    [addToast, fetchRows, verifyingId],
  );

  const handleActivate = useCallback(
    async (row: ManagedInferenceRow) => {
      if (activatingId) return;
      setActivatingId(row.id);
      try {
        await apiClient.patch(`/api/v1/admin/managed-inference/${row.id}/activate`);
        addToast(`Activated ${providerLabel(row.provider)} credential`, 'success', 4000);
        await fetchRows();
      } catch (err) {
        const message = extractErrorMessage(err) ?? 'Failed to activate credential.';
        addToast(`Activate failed: ${message}`, 'error', 6000);
      } finally {
        setActivatingId(null);
      }
    },
    [activatingId, addToast, fetchRows],
  );

  const handleRemove = useCallback(
    async (row: ManagedInferenceRow) => {
      if (removingId) return;
      // Safety belt: the backend will refuse with 400 if the row is active,
      // but we don't even let the user reach the confirm dialog in that case.
      if (row.status === 'active') {
        addToast(
          'Cannot remove an active credential. Disable it first (or activate a different row).',
          'error',
          5000,
        );
        return;
      }
      const ok = await confirm({
        title: `Permanently remove this ${providerLabel(row.provider)} credential?`,
        message:
          'This DROPS the row from the database. The masked secret, last-verified timestamp, ' +
          'and audit fields are all destroyed. This is irreversible — use it only to clean up ' +
          'stale or bootstrapped rows. To re-add the credential later you would have to paste it again.',
        confirmText: 'Remove permanently',
        cancelText: 'Cancel',
        destructive: true,
      });
      if (!ok) return;
      setRemovingId(row.id);
      try {
        await apiClient.delete(`/api/v1/admin/managed-inference/${row.id}?hard=true`);
        addToast(`Removed ${providerLabel(row.provider)} credential`, 'success', 4000);
        await fetchRows();
      } catch (err) {
        const message = extractErrorMessage(err) ?? 'Failed to remove credential.';
        addToast(`Remove failed: ${message}`, 'error', 6000);
      } finally {
        setRemovingId(null);
      }
    },
    [addToast, confirm, removingId, fetchRows],
  );

  const handleDisable = useCallback(
    async (row: ManagedInferenceRow) => {
      if (disablingId) return;
      const ok = await confirm({
        title: `Disable ${providerLabel(row.provider)} credential?`,
        message:
          'Disabling this credential will stop routing Managed Inference traffic through it. ' +
          'Rotate or activate another credential first to avoid downtime.',
        confirmText: 'Disable',
        cancelText: 'Cancel',
        destructive: true,
      });
      if (!ok) return;
      setDisablingId(row.id);
      try {
        await apiClient.delete(`/api/v1/admin/managed-inference/${row.id}`);
        addToast(`Disabled ${providerLabel(row.provider)} credential`, 'success', 4000);
        await fetchRows();
      } catch (err) {
        const message = extractErrorMessage(err) ?? 'Failed to disable credential.';
        addToast(`Disable failed: ${message}`, 'error', 6000);
      } finally {
        setDisablingId(null);
      }
    },
    [addToast, confirm, disablingId, fetchRows],
  );

  // -------------------------------------------------------------------------
  // Render helpers
  // -------------------------------------------------------------------------

  const ActiveStatusIcon = statusIcon(activeRow?.status);

  const heroCard = (
    <Card className="border-border bg-card text-card-foreground">
      <CardHeader className="flex flex-col gap-4 p-6 sm:flex-row sm:items-start sm:justify-between">
        <div className="flex items-start gap-4">
          <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-primary/10 text-primary">
            <Cpu className="h-6 w-6" aria-hidden />
          </div>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <CardTitle className="text-base font-semibold leading-tight">
                {activeRow ? providerLabel(activeRow.provider) : 'No active provider'}
              </CardTitle>
              <span
                className={cn(
                  'inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide',
                  statusBadgeClass(activeRow?.status ?? 'disabled'),
                )}
                data-testid="active-provider-status"
              >
                <ActiveStatusIcon className="h-3 w-3" aria-hidden />
                {activeRow?.status ?? 'none'}
              </span>
            </div>
            <CardDescription className="mt-1 text-xs text-muted-foreground">
              {activeRow?.display_name
                ? activeRow.display_name
                : 'Upstream credential that all Managed Inference customers route through.'}
            </CardDescription>
            <div className="mt-3 grid gap-3 text-xs text-muted-foreground sm:grid-cols-2">
              <div>
                <div className="text-[11px] uppercase tracking-wide text-muted-foreground/80">
                  Last verified
                </div>
                <div
                  className="mt-0.5 text-foreground"
                  title={formatAbsolute(activeRow?.last_verified_at)}
                >
                  {formatRelativeTime(activeRow?.last_verified_at)}
                </div>
              </div>
              <div>
                <div className="text-[11px] uppercase tracking-wide text-muted-foreground/80">
                  Masked secret
                </div>
                <div className="mt-0.5 font-mono text-foreground">
                  {activeRow?.masked_secret ?? '—'}
                </div>
              </div>
              <div>
                <div className="text-[11px] uppercase tracking-wide text-muted-foreground/80">
                  Upstream base URL
                </div>
                <div className="mt-0.5 break-all text-foreground">
                  {activeRow?.upstream_base_url ?? 'default'}
                </div>
              </div>
              <div>
                <div className="text-[11px] uppercase tracking-wide text-muted-foreground/80">
                  Updated by
                </div>
                <div className="mt-0.5 text-foreground">{activeRow?.updated_by_email ?? '—'}</div>
              </div>
            </div>
            {activeRow?.status === 'invalid' && activeRow.last_error ? (
              <div className="mt-3 rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive">
                {activeRow.last_error}
              </div>
            ) : null}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => activeRow && handleVerify(activeRow)}
            disabled={!activeRow || verifyingId === activeRow?.id}
            className={cn(
              'inline-flex items-center gap-2 rounded-md border border-border bg-background px-3 py-2 text-xs font-medium text-foreground transition-colors',
              'hover:bg-secondary/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
              'disabled:cursor-not-allowed disabled:opacity-50',
            )}
            aria-label="Verify upstream credential"
          >
            {verifyingId === activeRow?.id ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden />
            ) : (
              <Activity className="h-3.5 w-3.5" aria-hidden />
            )}
            Verify now
          </button>
          <button
            type="button"
            onClick={() =>
              handleOpenRotate(
                (activeRow?.provider as ManagedInferenceProvider | undefined) ?? 'nebius',
                activeRow?.display_name,
                activeRow?.upstream_base_url,
              )
            }
            className={cn(
              'inline-flex items-center gap-2 rounded-md bg-primary px-3 py-2 text-xs font-medium text-primary-foreground transition-colors',
              'hover:bg-primary/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
            )}
          >
            <Key className="h-3.5 w-3.5" aria-hidden />
            {actionVerb} credential
          </button>
        </div>
      </CardHeader>
    </Card>
  );

  const rotateForm = showRotate ? (
    <Card className="border-border bg-card text-card-foreground">
      <CardHeader className="p-6">
        <CardTitle className="flex items-center gap-2 text-base">
          <Key className="h-4 w-4 text-primary" aria-hidden />
          {actionVerb} Managed Inference credential
        </CardTitle>
        <CardDescription>
          The secret is sent over HTTPS straight to the encrypted store. It is never echoed back —
          the table only ever shows the masked tail returned by the server.
        </CardDescription>
      </CardHeader>
      <CardContent className="p-6 pt-0">
        <form onSubmit={handleSubmitRotate} className="grid gap-4">
          <div className="grid gap-1">
            <label
              htmlFor="mi-provider"
              className="text-xs font-medium text-muted-foreground"
            >
              Provider
            </label>
            <select
              id="mi-provider"
              value={rotateProvider}
              onChange={(event) =>
                setRotateProvider(event.target.value as ManagedInferenceProvider)
              }
              className={cn(
                'w-full rounded-md border border-border bg-background px-3 py-2 text-sm text-foreground',
                'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
              )}
            >
              {PROVIDER_OPTIONS.map((option) => (
                <option key={option.value} value={option.value} disabled={option.disabled}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>

          <div className="grid gap-1">
            <label
              htmlFor="mi-display-name"
              className="text-xs font-medium text-muted-foreground"
            >
              Display name (optional)
            </label>
            <input
              id="mi-display-name"
              type="text"
              value={rotateDisplayName}
              onChange={(event) => setRotateDisplayName(event.target.value)}
              maxLength={255}
              autoComplete="off"
              className={cn(
                'w-full rounded-md border border-border bg-background px-3 py-2 text-sm text-foreground',
                'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
              )}
              placeholder="e.g. nebius-prod-eu"
            />
          </div>

          <div className="grid gap-1">
            <label
              htmlFor="mi-base-url"
              className="text-xs font-medium text-muted-foreground"
            >
              Upstream base URL (optional)
            </label>
            <input
              id="mi-base-url"
              type="text"
              value={rotateBaseUrl}
              onChange={(event) => setRotateBaseUrl(event.target.value)}
              maxLength={500}
              autoComplete="off"
              className={cn(
                'w-full rounded-md border border-border bg-background px-3 py-2 text-sm text-foreground',
                'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
              )}
              placeholder={DEFAULT_UPSTREAM_PLACEHOLDER}
            />
          </div>

          <div className="grid gap-1">
            <label
              htmlFor="mi-secret"
              className="text-xs font-medium text-muted-foreground"
            >
              Secret
            </label>
            <div className="relative">
              <input
                id="mi-secret"
                type={revealSecret ? 'text' : 'password'}
                value={rotateSecret}
                onChange={(event) => setRotateSecret(event.target.value)}
                autoComplete="off"
                spellCheck={false}
                required
                className={cn(
                  'w-full rounded-md border border-border bg-background px-3 py-2 pr-10 font-mono text-sm text-foreground',
                  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                )}
                placeholder="paste the Nebius API key"
              />
              <button
                type="button"
                onClick={() => setRevealSecret((v) => !v)}
                className={cn(
                  'absolute right-2 top-1/2 -translate-y-1/2 inline-flex h-6 w-6 items-center justify-center rounded',
                  'text-muted-foreground hover:bg-secondary/60 hover:text-foreground',
                  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                )}
                aria-label={revealSecret ? 'Hide secret' : 'Reveal secret'}
              >
                {revealSecret ? (
                  <EyeOff className="h-3.5 w-3.5" aria-hidden />
                ) : (
                  <Eye className="h-3.5 w-3.5" aria-hidden />
                )}
              </button>
            </div>
            <p className="text-[11px] text-muted-foreground">
              The server stores the encrypted secret and returns only the masked tail (e.g.
              <code className="mx-1 rounded bg-secondary/60 px-1">nebius_••••••••wxyz</code>) for
              display.
            </p>
          </div>

          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={handleCloseRotate}
              disabled={submittingRotate}
              className={cn(
                'inline-flex items-center gap-2 rounded-md border border-border bg-background px-3 py-2 text-xs font-medium text-muted-foreground',
                'hover:bg-secondary/60 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                'disabled:cursor-not-allowed disabled:opacity-50',
              )}
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={!rotateSecret.trim() || submittingRotate}
              className={cn(
                'inline-flex items-center gap-2 rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground',
                'hover:bg-primary/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                'disabled:cursor-not-allowed disabled:opacity-50',
              )}
            >
              {submittingRotate ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
                  {hasActiveProvider ? 'Rotating…' : 'Saving…'}
                </>
              ) : (
                <>{actionVerb} credential</>
              )}
            </button>
          </div>
        </form>
      </CardContent>
    </Card>
  ) : null;

  const providersTable = (
    <Card className="border-border bg-card text-card-foreground">
      <CardHeader className="flex flex-col gap-3 p-6 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <CardTitle className="text-base font-semibold leading-tight">
            All configured providers
          </CardTitle>
          <CardDescription>
            Every credential ever stored. Activate one to switch upstream routing.
          </CardDescription>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {STATUS_FILTERS.map((filter) => {
            const isActive = statusFilter === filter.value;
            return (
              <button
                key={filter.value}
                type="button"
                onClick={() => setStatusFilter(filter.value)}
                aria-pressed={isActive}
                className={cn(
                  'rounded-full border px-3 py-1 text-xs font-medium transition-colors',
                  isActive
                    ? 'border-primary bg-primary/10 text-primary'
                    : 'border-border bg-background text-muted-foreground hover:bg-secondary/60 hover:text-foreground',
                )}
              >
                {filter.label}
              </button>
            );
          })}
          <button
            type="button"
            onClick={() => handleOpenRotate('nebius')}
            className={cn(
              'inline-flex items-center gap-1.5 rounded-md border border-border bg-background px-3 py-1.5 text-xs font-medium text-foreground',
              'hover:bg-secondary/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
            )}
          >
            <Plus className="h-3.5 w-3.5" aria-hidden />
            Add provider
          </button>
          <button
            type="button"
            onClick={() => void fetchRows()}
            disabled={rowsLoading}
            className={cn(
              'inline-flex items-center gap-1.5 rounded-md border border-border bg-background px-3 py-1.5 text-xs font-medium text-foreground',
              'hover:bg-secondary/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
              'disabled:cursor-not-allowed disabled:opacity-50',
            )}
            aria-label="Refresh providers"
          >
            <RefreshCw className={cn('h-3.5 w-3.5', rowsLoading && 'animate-spin')} aria-hidden />
            Refresh
          </button>
        </div>
      </CardHeader>
      <CardContent className="p-0">
        {rowsError ? (
          <div className="px-6 py-6 text-sm text-destructive">{rowsError}</div>
        ) : null}
        <div className="overflow-x-auto">
          <table className="w-full min-w-[720px] text-left text-sm">
            <thead className="border-y border-border bg-secondary/30 text-xs uppercase tracking-wide text-muted-foreground">
              <tr>
                <th className="px-6 py-2 font-medium">Provider</th>
                <th className="px-4 py-2 font-medium">Display name</th>
                <th className="px-4 py-2 font-medium">Status</th>
                <th className="px-4 py-2 font-medium">Masked secret</th>
                <th className="px-4 py-2 font-medium">Last verified</th>
                <th className="px-4 py-2 font-medium">Updated by</th>
                <th className="px-4 py-2 font-medium">Updated at</th>
                <th className="px-4 py-2 text-right font-medium">Actions</th>
              </tr>
            </thead>
            <tbody>
              {rowsLoading && rows.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-6 py-10 text-center text-muted-foreground">
                    <Loader2 className="mx-auto mb-2 h-5 w-5 animate-spin" aria-hidden />
                    Loading credentials…
                  </td>
                </tr>
              ) : filteredRows.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-6 py-10 text-center text-muted-foreground">
                    No credentials match this filter.
                  </td>
                </tr>
              ) : (
                filteredRows.map((row) => {
                  const RowStatusIcon = statusIcon(row.status);
                  const isActive = row.status === 'active';
                  return (
                    <tr key={row.id} className="border-b border-border last:border-b-0">
                      <td className="px-6 py-3 font-medium text-foreground">
                        {providerLabel(row.provider)}
                      </td>
                      <td className="px-4 py-3 text-muted-foreground">
                        {row.display_name ?? '—'}
                      </td>
                      <td className="px-4 py-3">
                        <span
                          className={cn(
                            'inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide',
                            statusBadgeClass(row.status),
                          )}
                        >
                          <RowStatusIcon className="h-3 w-3" aria-hidden />
                          {row.status}
                        </span>
                      </td>
                      <td className="px-4 py-3 font-mono text-xs text-muted-foreground">
                        {row.masked_secret ?? '—'}
                      </td>
                      <td
                        className="px-4 py-3 text-xs text-muted-foreground"
                        title={formatAbsolute(row.last_verified_at)}
                      >
                        {formatRelativeTime(row.last_verified_at)}
                      </td>
                      <td className="px-4 py-3 text-xs text-muted-foreground">
                        {row.updated_by_email ?? '—'}
                      </td>
                      <td
                        className="px-4 py-3 text-xs text-muted-foreground"
                        title={formatAbsolute(row.updated_at)}
                      >
                        {formatRelativeTime(row.updated_at)}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <div className="flex items-center justify-end gap-1">
                          {!isActive ? (
                            <button
                              type="button"
                              onClick={() => handleActivate(row)}
                              disabled={activatingId === row.id}
                              className={cn(
                                'inline-flex items-center gap-1 rounded-md border border-border bg-background px-2 py-1 text-xs font-medium text-foreground transition-colors',
                                'hover:bg-secondary/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                                'disabled:cursor-not-allowed disabled:opacity-50',
                              )}
                            >
                              {activatingId === row.id ? (
                                <Loader2 className="h-3 w-3 animate-spin" aria-hidden />
                              ) : (
                                <Power className="h-3 w-3" aria-hidden />
                              )}
                              Activate
                            </button>
                          ) : null}
                          <button
                            type="button"
                            onClick={() => handleVerify(row)}
                            disabled={verifyingId === row.id}
                            className={cn(
                              'inline-flex items-center gap-1 rounded-md border border-border bg-background px-2 py-1 text-xs font-medium text-foreground transition-colors',
                              'hover:bg-secondary/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                              'disabled:cursor-not-allowed disabled:opacity-50',
                            )}
                          >
                            {verifyingId === row.id ? (
                              <Loader2 className="h-3 w-3 animate-spin" aria-hidden />
                            ) : (
                              <Activity className="h-3 w-3" aria-hidden />
                            )}
                            Verify
                          </button>
                          {isActive ? (
                            <button
                              type="button"
                              onClick={() => handleDisable(row)}
                              disabled={disablingId === row.id}
                              className={cn(
                                'inline-flex items-center gap-1 rounded-md border border-destructive/30 bg-destructive/10 px-2 py-1 text-xs font-medium text-destructive transition-colors',
                                'hover:bg-destructive/20 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                                'disabled:cursor-not-allowed disabled:opacity-50',
                              )}
                            >
                              {disablingId === row.id ? (
                                <Loader2 className="h-3 w-3 animate-spin" aria-hidden />
                              ) : (
                                <PowerOff className="h-3 w-3" aria-hidden />
                              )}
                              Disable
                            </button>
                          ) : null}
                          {!isActive ? (
                            <button
                              type="button"
                              onClick={() => handleRemove(row)}
                              disabled={removingId === row.id}
                              title="Permanently delete this row (irreversible)"
                              className={cn(
                                'inline-flex items-center gap-1 rounded-md border border-destructive/30 bg-background px-2 py-1 text-xs font-medium text-destructive transition-colors',
                                'hover:bg-destructive/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                                'disabled:cursor-not-allowed disabled:opacity-50',
                              )}
                            >
                              {removingId === row.id ? (
                                <Loader2 className="h-3 w-3 animate-spin" aria-hidden />
                              ) : (
                                <Trash2 className="h-3 w-3" aria-hidden />
                              )}
                              Remove
                            </button>
                          ) : null}
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </CardContent>
    </Card>
  );

  const usageCard = (
    <Card className="border-border bg-card text-card-foreground">
      <CardHeader className="flex flex-col gap-3 p-6 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-start gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-primary/10 text-primary">
            <BarChart3 className="h-4 w-4" aria-hidden />
          </div>
          <div>
            <CardTitle className="text-base font-semibold leading-tight">
              Managed Inference usage
            </CardTitle>
            <CardDescription>
              Aggregate cost across every workspace that routes through MI.
            </CardDescription>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {PERIOD_OPTIONS.map((option) => {
            const isActive = period === option.value;
            return (
              <button
                key={option.value}
                type="button"
                onClick={() => setPeriod(option.value)}
                aria-pressed={isActive}
                className={cn(
                  'rounded-full border px-3 py-1 text-xs font-medium transition-colors',
                  isActive
                    ? 'border-primary bg-primary/10 text-primary'
                    : 'border-border bg-background text-muted-foreground hover:bg-secondary/60 hover:text-foreground',
                )}
              >
                {option.label}
              </button>
            );
          })}
          <button
            type="button"
            onClick={() => void fetchUsage(period)}
            disabled={usageLoading}
            className={cn(
              'inline-flex items-center gap-1.5 rounded-md border border-border bg-background px-3 py-1.5 text-xs font-medium text-foreground',
              'hover:bg-secondary/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
              'disabled:cursor-not-allowed disabled:opacity-50',
            )}
            aria-label="Refresh usage rollup"
          >
            <RefreshCw className={cn('h-3.5 w-3.5', usageLoading && 'animate-spin')} aria-hidden />
            Refresh
          </button>
        </div>
      </CardHeader>
      <CardContent className="p-6 pt-0">
        {usageError ? (
          <div className="mb-4 rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive">
            {usageError}
          </div>
        ) : null}
        <div className="grid gap-3 sm:grid-cols-3">
          <div className="rounded-lg border border-border bg-background p-4">
            <div className="text-[11px] uppercase tracking-wide text-muted-foreground">
              Total requests
            </div>
            <div className="mt-1 text-2xl font-semibold text-foreground" data-testid="kpi-requests">
              {(usage?.requests ?? 0).toLocaleString()}
            </div>
          </div>
          <div className="rounded-lg border border-border bg-background p-4">
            <div className="text-[11px] uppercase tracking-wide text-muted-foreground">
              Total cost
            </div>
            <div className="mt-1 text-2xl font-semibold text-foreground" data-testid="kpi-cost">
              {formatGbp(usage?.total_cost_pence)}
            </div>
          </div>
          <div className="rounded-lg border border-border bg-background p-4">
            <div className="text-[11px] uppercase tracking-wide text-muted-foreground">
              Active workspaces
            </div>
            <div
              className="mt-1 text-2xl font-semibold text-foreground"
              data-testid="kpi-workspaces"
            >
              {activeWorkspaceCount.toLocaleString()}
            </div>
          </div>
        </div>

        <div className="mt-6 grid gap-4 lg:grid-cols-2">
          <div className="rounded-lg border border-border bg-background">
            <div className="border-b border-border px-4 py-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">
              By workspace (top 10)
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="text-xs uppercase tracking-wide text-muted-foreground">
                  <tr>
                    <th className="px-4 py-2 font-medium">Workspace</th>
                    <th className="px-4 py-2 font-medium">Requests</th>
                    <th className="px-4 py-2 text-right font-medium">Cost</th>
                  </tr>
                </thead>
                <tbody>
                  {usageLoading && topWorkspaces.length === 0 ? (
                    <tr>
                      <td
                        colSpan={3}
                        className="px-4 py-6 text-center text-xs text-muted-foreground"
                      >
                        Loading…
                      </td>
                    </tr>
                  ) : topWorkspaces.length === 0 ? (
                    <tr>
                      <td
                        colSpan={3}
                        className="px-4 py-6 text-center text-xs text-muted-foreground"
                      >
                        No workspace traffic in this period.
                      </td>
                    </tr>
                  ) : (
                    topWorkspaces.map((workspace) => (
                      <tr key={workspace.business_profile_id} className="border-t border-border">
                        <td className="px-4 py-2 text-foreground">{workspace.name}</td>
                        <td className="px-4 py-2 text-muted-foreground">
                          {(workspace.requests ?? 0).toLocaleString()}
                        </td>
                        <td className="px-4 py-2 text-right font-mono text-xs text-foreground">
                          {formatGbp(workspace.cost_pence)}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
          {showByProvider ? (
            <div className="rounded-lg border border-border bg-background">
              <div className="border-b border-border px-4 py-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">
                By provider
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="text-xs uppercase tracking-wide text-muted-foreground">
                    <tr>
                      <th className="px-4 py-2 font-medium">Provider</th>
                      <th className="px-4 py-2 font-medium">Requests</th>
                      <th className="px-4 py-2 text-right font-medium">Cost</th>
                    </tr>
                  </thead>
                  <tbody>
                    {usage?.by_provider.map((entry) => (
                      <tr key={entry.provider} className="border-t border-border">
                        <td className="px-4 py-2 text-foreground">
                          {providerLabel(entry.provider)}
                        </td>
                        <td className="px-4 py-2 text-muted-foreground">
                          {(entry.requests ?? 0).toLocaleString()}
                        </td>
                        <td className="px-4 py-2 text-right font-mono text-xs text-foreground">
                          {formatGbp(entry.cost_pence)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : null}
        </div>
      </CardContent>
    </Card>
  );

  return (
    <div className={cn('finance-ops-theme space-y-6', className)}>
      {heroCard}
      {rotateForm}
      {providersTable}
      {usageCard}
    </div>
  );
}

export default AdminManagedInference;
