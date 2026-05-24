import { useState, type FormEvent } from 'react';
import { Eye, EyeOff, KeyRound, Loader2, ShieldCheck, Copy, Check } from 'lucide-react';

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { useToast } from '@/components/ui/toaster';
import apiClient from '@/lib/api/client';
import { capabilitiesApi, type CapabilityScope } from '@/lib/api/capabilities';
import { cn } from '@/lib/utils';

import { mask } from './CopyableInline';

export type ApiKeyEnv = 'prod' | 'staging' | 'dev';
export type ApiKeyResetPeriod = 'daily' | 'weekly' | 'monthly';

/**
 * Metadata about a minted key persisted back to `CapabilityInvocation.ui_state`
 * via `POST /capabilities/ui-events`. **Never contains the plaintext** — the
 * secret is shown exactly once in the same-session reveal view and is gone
 * after that. On refresh, only this metadata remains and the post-submit
 * view renders a "key issued" summary without Copy / Reveal controls.
 */
export interface ApiKeyMintedMarker {
  id: string;
  name: string;
  env: ApiKeyEnv;
  prefix: string;
  created_at: string;
}

export interface ApiKeyCreateFormProps {
  /** LLM-extracted defaults — every field is editable in the form. */
  name?: string;
  env?: ApiKeyEnv;
  ip_allowlist?: string[];
  credit_limit_pence?: number | null;
  credit_limit_reset_period?: ApiKeyResetPeriod | null;
  expires_in_days?: number | null;
  /** REST endpoint the form POSTs to. Always `/api/v1/workspace/api-keys`. */
  endpoint?: string;
  /** Active business profile id (forwarded as `x-business-profile-id` header). */
  business_profile_id?: string;
  /** Capability invocation this card belongs to — required to persist the
   *  mint marker back to `ui_state` via `/capabilities/ui-events`. */
  invocationId?: string;
  /** Card identifier within the invocation — required for the ui-events POST. */
  cardId?: string;
  /** Capability scope — required for the ui-events POST. */
  scope?: CapabilityScope;
  /** When set, the form skips the fill-in view and renders a "key was
   *  issued" summary (no plaintext — the reveal-once happened in the
   *  original session). Populated by handle_ui_event after submit. */
  minted?: ApiKeyMintedMarker;
  /** Called when the key is minted successfully. */
  onMinted?: (result: {
    id: string;
    name: string;
    env: ApiKeyEnv;
    prefix: string;
    secret: string;
  }) => void;
  className?: string;
}

const ENV_LABELS: Record<ApiKeyEnv, string> = {
  prod: 'Production',
  staging: 'Staging',
  dev: 'Development',
};

const RESET_LABELS: Record<ApiKeyResetPeriod, string> = {
  daily: 'Daily',
  weekly: 'Weekly',
  monthly: 'Monthly',
};

const EXPIRY_PRESETS: { label: string; days: number | null }[] = [
  { label: 'No expiration', days: null },
  { label: '7 days', days: 7 },
  { label: '30 days', days: 30 },
  { label: '90 days', days: 90 },
  { label: '365 days', days: 365 },
];

/**
 * Internal minted state — distinguishes the same-session reveal-once view
 * (has `secret`) from the rehydrated-after-refresh view (no `secret`).
 */
interface MintedState {
  id: string;
  name: string;
  env: ApiKeyEnv;
  prefix: string;
  /** Plaintext exists only in the SAME session immediately after submit.
   *  Once the user refreshes the page, this is undefined and the post-submit
   *  view hides the Copy / Reveal controls. */
  secret?: string;
  created_at?: string;
}

/**
 * API key minting form card.
 *
 * Opened by the `stimulir_console.create_api_key` capability when the
 * LLM extracts intent from the user's prompt. Mirrors the BYOK form
 * pattern:
 *
 * 1. LLM emits the tool_intent with the args it could extract.
 * 2. Backend opens this form pre-filled with those args.
 * 3. User reviews / edits every field. Submit POSTs to
 *    `/api/v1/workspace/api-keys` directly.
 * 4. Response includes the plaintext — rendered inline via the
 *    "minted" view with prominent Copy + Hide toggle (revealed once).
 * 5. A fire-and-forget follow-up POSTs the minted metadata (NO secret)
 *    to `/capabilities/ui-events` so the post-submit state survives
 *    a page refresh.
 *
 * The plaintext exists in exactly two places: the user's clipboard
 * and the encrypted store. It never enters chat history, never enters
 * the LLM context, never appears in tool-call telemetry, and never
 * reaches the ui-events endpoint.
 */
export function ApiKeyCreateForm({
  name: initialName,
  env: initialEnv,
  credit_limit_pence: initialCreditPence,
  credit_limit_reset_period: initialResetPeriod,
  expires_in_days: initialExpiresInDays,
  ip_allowlist = [],
  endpoint = '/api/v1/workspace/api-keys',
  business_profile_id,
  invocationId,
  cardId,
  scope,
  minted: persistedMinted,
  onMinted,
  className,
}: ApiKeyCreateFormProps) {
  const { addToast } = useToast();

  const [name, setName] = useState(initialName?.trim() || 'production-default');
  const [env, setEnv] = useState<ApiKeyEnv>(initialEnv ?? 'prod');
  const [creditPence, setCreditPence] = useState<string>(
    initialCreditPence != null ? String(initialCreditPence) : '',
  );
  const [resetPeriod, setResetPeriod] = useState<ApiKeyResetPeriod | ''>(
    initialResetPeriod ?? '',
  );
  const [expiresInDays, setExpiresInDays] = useState<string>(
    initialExpiresInDays != null ? String(initialExpiresInDays) : '',
  );

  const [submitting, setSubmitting] = useState(false);
  // If the parent supplied a persisted `minted` marker, hydrate straight
  // into the post-submit view with the secret absent.
  const [minted, setMinted] = useState<MintedState | null>(
    persistedMinted
      ? {
          id: persistedMinted.id,
          name: persistedMinted.name,
          env: persistedMinted.env,
          prefix: persistedMinted.prefix,
          created_at: persistedMinted.created_at,
        }
      : null,
  );
  // Hidden by default after mint. The user clicks "Reveal" to show
  // the plaintext — protects the value from shoulder-surfers and from
  // screen recordings that capture the post-submit state.
  const [revealSecret, setRevealSecret] = useState(false);
  const [justCopied, setJustCopied] = useState(false);

  const canSubmit = name.trim().length > 0 && !submitting && !minted;

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!canSubmit) return;
    setSubmitting(true);
    try {
      const body: Record<string, unknown> = {
        name: name.trim(),
        env,
        ip_allowlist,
      };
      const creditNum = creditPence.trim() ? Number(creditPence) : null;
      if (Number.isFinite(creditNum) && creditNum != null && creditNum >= 0) {
        body.credit_limit_pence = creditNum;
      }
      if (resetPeriod) {
        body.credit_limit_reset_period = resetPeriod;
      }
      const expiresNum = expiresInDays.trim() ? Number(expiresInDays) : null;
      if (Number.isFinite(expiresNum) && expiresNum != null && expiresNum >= 1 && expiresNum <= 3650) {
        body.expires_in_days = expiresNum;
      }

      const headers: Record<string, string> = {};
      if (business_profile_id) {
        headers['x-business-profile-id'] = business_profile_id;
      }
      const response = await apiClient.post(endpoint, body, { headers });
      const data = response?.data ?? {};
      const result = {
        id: String(data.id ?? ''),
        name: String(data.name ?? name),
        env: (data.env as ApiKeyEnv) ?? env,
        prefix: String(data.prefix ?? ''),
        secret: String(data.key ?? data.secret ?? ''),
      };
      const created_at = String(data.created_at ?? new Date().toISOString());
      setMinted({ ...result, created_at });
      addToast(`API key "${result.name}" issued.`, 'success', 5000);
      onMinted?.(result);

      // Fire-and-forget persistence of the mint marker to ui_state so
      // that a refresh / re-navigation hydrates this card directly into
      // the post-submit view. The plaintext secret is DELIBERATELY NOT
      // INCLUDED — only metadata that already lives in the listing.
      if (invocationId && cardId && scope) {
        const persistedValues: { minted: ApiKeyMintedMarker } = {
          minted: {
            id: result.id,
            name: result.name,
            env: result.env,
            prefix: result.prefix,
            created_at,
          },
        };
        try {
          await capabilitiesApi.uiEvent({
            invocationId,
            scope,
            eventType: 'submit',
            cardId,
            payload: { values: persistedValues },
          });
        } catch (uiEventErr) {
          // Persistence is best-effort. The user already sees the minted
          // view; a failed ui-events POST only means a refresh will fall
          // back to the form view. Log but do not surface to the user.
          console.warn('[ApiKeyCreateForm] failed to persist minted marker to ui_state', uiEventErr);
        }
      }
    } catch (err) {
      const message = extractMessage(err) ?? 'Could not mint the API key. Try again.';
      addToast(`Failed to mint API key: ${message}`, 'error', 6000);
    } finally {
      setSubmitting(false);
    }
  };

  const handleCopyPlaintext = async () => {
    if (!minted?.secret) return;
    try {
      await navigator.clipboard.writeText(minted.secret);
      setJustCopied(true);
      setTimeout(() => setJustCopied(false), 1500);
    } catch {
      addToast('Could not copy to clipboard.', 'error');
    }
  };

  if (minted) {
    const hasSecret = Boolean(minted.secret);
    // When masked, anchor the display on the PREFIX that'll stay visible
    // in the AccessKeysTable listing. This way the user connects what
    // they see here ("hyb_bvlj2lu3············") with the prefix that'll
    // appear in listings ("hyb_bvlj2lu3"). The generic `mask()` format
    // (first 4 + 8 X + last 4) is decoupled from the actual prefix and
    // confuses customers — they think the masked view is showing them
    // something that'll persist, but the last-4 chars never appear again.
    const prefixMasked = hasSecret
      ? minted.prefix
        ? `${minted.prefix}${'·'.repeat(Math.max(0, (minted.secret as string).length - minted.prefix.length))}`
        : mask(minted.secret as string)
      : '';
    const displayed = hasSecret ? (revealSecret ? (minted.secret as string) : prefixMasked) : '';
    return (
      <Card className={cn('border-primary/30 bg-card text-card-foreground', className)}>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <ShieldCheck className="h-4 w-4 text-primary" aria-hidden />
            API key "{minted.name}" issued
          </CardTitle>
          <CardDescription>
            {hasSecret
              ? 'This is the only time you can see the plaintext. Copy it now and store it in your secret manager. Losing it means revoking + minting a new one.'
              : 'The plaintext was revealed once when this key was created and is no longer accessible. The metadata below confirms the key was issued.'}
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="grid grid-cols-2 gap-2 text-[11px]">
            <div className="rounded-md border border-border bg-secondary/30 p-2">
              <div className="text-muted-foreground">Name</div>
              <div className="font-medium text-foreground">{minted.name}</div>
            </div>
            <div className="rounded-md border border-border bg-secondary/30 p-2">
              <div className="text-muted-foreground">Env</div>
              <div className="font-medium uppercase text-foreground">{minted.env}</div>
            </div>
            <div className="rounded-md border border-border bg-secondary/30 p-2">
              <div className="text-muted-foreground">Prefix</div>
              <div className="font-mono text-[11px] text-foreground">{minted.prefix || '—'}</div>
            </div>
            <div className="rounded-md border border-border bg-secondary/30 p-2">
              <div className="text-muted-foreground">Issued at</div>
              <div className="font-medium text-foreground">
                {minted.created_at ? formatTimestamp(minted.created_at) : '—'}
              </div>
            </div>
          </div>
          {hasSecret ? (
            <>
              <div className="grid gap-1">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-medium text-muted-foreground">Secret (revealed once)</span>
                  <button
                    type="button"
                    onClick={() => setRevealSecret((v) => !v)}
                    className={cn(
                      'inline-flex items-center gap-1 rounded text-xs text-muted-foreground hover:text-foreground',
                    )}
                    aria-label={revealSecret ? 'Hide secret' : 'Reveal secret'}
                  >
                    {revealSecret ? (
                      <>
                        <EyeOff className="h-3 w-3" aria-hidden /> Hide
                      </>
                    ) : (
                      <>
                        <Eye className="h-3 w-3" aria-hidden /> Reveal
                      </>
                    )}
                  </button>
                </div>
                <div className="flex items-center gap-2">
                  <code
                    className={cn(
                      'min-w-0 flex-1 select-all rounded-md border border-border bg-background px-3 py-2 font-mono text-xs',
                      revealSecret ? 'text-foreground' : 'text-muted-foreground',
                    )}
                  >
                    {displayed}
                  </code>
                  <button
                    type="button"
                    onClick={handleCopyPlaintext}
                    className={cn(
                      'inline-flex shrink-0 items-center gap-1.5 rounded-md bg-primary px-3 py-2 text-xs font-medium text-primary-foreground',
                      'hover:bg-primary/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                    )}
                    aria-label="Copy API key to clipboard"
                  >
                    {justCopied ? (
                      <>
                        <Check className="h-3 w-3" aria-hidden /> Copied
                      </>
                    ) : (
                      <>
                        <Copy className="h-3 w-3" aria-hidden /> Copy
                      </>
                    )}
                  </button>
                </div>
              </div>
              <p className="text-[11px] text-muted-foreground">
                Prefix <code className="rounded bg-secondary/60 px-1">{minted.prefix}</code> stays
                visible in listings; the rest is gone forever after dismissal.
              </p>
            </>
          ) : (
            <p className="text-[11px] text-muted-foreground">
              Manage this key from the Access Keys table. To rotate it, revoke this one and mint a
              replacement — the plaintext cannot be re-revealed.
            </p>
          )}
        </CardContent>
      </Card>
    );
  }

  return (
    <Card className={cn('border-border', className)} aria-label="Create workspace API key">
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <KeyRound className="h-4 w-4 text-primary" aria-hidden />
          Mint workspace API key
        </CardTitle>
        <CardDescription>
          Review or edit any field below — the values pre-filled here are what the assistant
          inferred from your prompt. Submitting opens the encrypted store and reveals the
          plaintext exactly once.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={handleSubmit} className="grid gap-4">
          <div className="grid gap-1">
            <label htmlFor="apikey-name" className="text-xs font-medium text-muted-foreground">
              Name <span className="text-destructive">*</span>
            </label>
            <input
              id="apikey-name"
              type="text"
              value={name}
              onChange={(event) => setName(event.target.value)}
              maxLength={255}
              required
              autoComplete="off"
              className={cn(
                'w-full rounded-md border border-border bg-background px-3 py-2 text-sm text-foreground',
                'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
              )}
              placeholder='e.g. "chatbot-team", "production-default"'
            />
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div className="grid gap-1">
              <label htmlFor="apikey-env" className="text-xs font-medium text-muted-foreground">
                Environment
              </label>
              <select
                id="apikey-env"
                value={env}
                onChange={(event) => setEnv(event.target.value as ApiKeyEnv)}
                className={cn(
                  'w-full rounded-md border border-border bg-background px-3 py-2 text-sm text-foreground',
                  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                )}
              >
                {(['prod', 'staging', 'dev'] as const).map((value) => (
                  <option key={value} value={value}>
                    {ENV_LABELS[value]}
                  </option>
                ))}
              </select>
            </div>
            <div className="grid gap-1">
              <label
                htmlFor="apikey-expires"
                className="text-xs font-medium text-muted-foreground"
              >
                Expires after
              </label>
              <select
                id="apikey-expires"
                value={expiresInDays || ''}
                onChange={(event) => setExpiresInDays(event.target.value)}
                className={cn(
                  'w-full rounded-md border border-border bg-background px-3 py-2 text-sm text-foreground',
                  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                )}
              >
                {EXPIRY_PRESETS.map((preset) => (
                  <option key={preset.label} value={preset.days == null ? '' : String(preset.days)}>
                    {preset.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div className="grid gap-1">
              <label
                htmlFor="apikey-credit"
                className="text-xs font-medium text-muted-foreground"
              >
                Credit limit (pence)
              </label>
              <input
                id="apikey-credit"
                type="number"
                min={0}
                step={1}
                value={creditPence}
                onChange={(event) => setCreditPence(event.target.value)}
                className={cn(
                  'w-full rounded-md border border-border bg-background px-3 py-2 text-sm text-foreground',
                  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                )}
                placeholder="Blank = unlimited"
              />
            </div>
            <div className="grid gap-1">
              <label
                htmlFor="apikey-reset"
                className="text-xs font-medium text-muted-foreground"
              >
                Reset limit every…
              </label>
              <select
                id="apikey-reset"
                value={resetPeriod}
                onChange={(event) => setResetPeriod(event.target.value as ApiKeyResetPeriod | '')}
                className={cn(
                  'w-full rounded-md border border-border bg-background px-3 py-2 text-sm text-foreground',
                  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                )}
              >
                <option value="">N/A (lifetime budget)</option>
                {(['daily', 'weekly', 'monthly'] as const).map((value) => (
                  <option key={value} value={value}>
                    {RESET_LABELS[value]}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="flex items-center justify-end gap-2 pt-2">
            <button
              type="submit"
              disabled={!canSubmit}
              className={cn(
                'inline-flex items-center gap-2 rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground',
                'hover:bg-primary/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                'disabled:cursor-not-allowed disabled:opacity-50',
              )}
            >
              {submitting ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> Minting…
                </>
              ) : (
                <>Mint key</>
              )}
            </button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

function extractMessage(err: unknown): string | null {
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

function formatTimestamp(value: string): string {
  try {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return value;
    return date.toLocaleString();
  } catch {
    return value;
  }
}
