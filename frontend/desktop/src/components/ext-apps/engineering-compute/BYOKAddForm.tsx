import { useState, type FormEvent } from 'react';
import { Eye, EyeOff, KeyRound, Loader2, ShieldCheck } from 'lucide-react';

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { useToast } from '@/components/ui/toaster';
import apiClient from '@/lib/api/client';
import { capabilitiesApi, type CapabilityScope } from '@/lib/api/capabilities';
import { cn } from '@/lib/utils';

/**
 * Provider slugs accepted by the backend allowlist
 * (`workspace_byok_api.ALLOWED_PROVIDERS`). Mirrored here so the form
 * can render a friendly label for whichever provider the LLM pre-fills.
 */
export type BYOKAddFormProvider =
  | 'openai'
  | 'anthropic'
  | 'google_gemini'
  | 'gemini'
  | 'mistral'
  | 'aws_bedrock'
  | 'azure_openai'
  | 'together_ai'
  | 'nebius';

/**
 * Metadata about a stored BYOK credential persisted back to
 * `CapabilityInvocation.ui_state` via `POST /capabilities/ui-events`.
 * **Never contains the plaintext secret** — it was sent straight to
 * `/workspace/byok` and dropped from React state immediately.
 */
export interface BYOKStoredMarker {
  id: string;
  provider: string;
  label: string;
  status: string;
  created_at: string;
}

export interface BYOKAddFormProps {
  /** Provider pre-filled by the LLM. The dropdown is intentionally non-editable. */
  provider: BYOKAddFormProvider;
  /** Default label suggested by the backend handler ("default" if none was extracted). */
  default_label?: string;
  /** Optional scope strings forwarded to the create endpoint. */
  scopes?: string[];
  /** Optional metadata forwarded to the create endpoint. */
  metadata?: Record<string, unknown>;
  /** REST endpoint the form POSTs to. Always `/api/v1/workspace/byok`. */
  endpoint?: string;
  /** Active business profile id (forwarded as `x-business-profile-id` header). */
  business_profile_id?: string;
  /** Capability invocation this card belongs to — required to persist the
   *  stored marker back to `ui_state` via `/capabilities/ui-events`. */
  invocationId?: string;
  /** Card identifier within the invocation — required for the ui-events POST. */
  cardId?: string;
  /** Capability scope — required for the ui-events POST. */
  scope?: CapabilityScope;
  /** When set, the form skips the fill-in view and renders a "credential
   *  stored" summary. Populated by handle_ui_event after submit. */
  stored?: BYOKStoredMarker;
  /** Called when the credential is stored successfully (id, status). */
  onStored?: (result: { id: string; provider: string; label: string; status: string }) => void;
  className?: string;
}

const PROVIDER_LABELS: Record<BYOKAddFormProvider, string> = {
  openai: 'OpenAI',
  anthropic: 'Anthropic',
  google_gemini: 'Google Gemini',
  gemini: 'Google Gemini',
  mistral: 'Mistral',
  aws_bedrock: 'AWS Bedrock',
  azure_openai: 'Azure OpenAI',
  together_ai: 'Together AI',
  nebius: 'Nebius',
};

const SECRET_PLACEHOLDER: Record<BYOKAddFormProvider, string> = {
  openai: 'sk-...',
  anthropic: 'sk-ant-...',
  google_gemini: 'AIza...',
  gemini: 'AIza...',
  mistral: 'API key from console.mistral.ai',
  aws_bedrock: 'access key id (Bedrock IAM)',
  azure_openai: 'subscription key',
  together_ai: 'token from api.together.xyz',
  nebius: 'token from studio.nebius.ai',
};

/**
 * BYOK secret-collection form card.
 *
 * **Security model**: this component is the ONLY place a BYOK plaintext
 * secret exists outside the encrypted store. The secret lives in local
 * React state for the duration of the form, is sent over HTTPS to
 * `/api/v1/workspace/byok`, and is then dropped from state immediately
 * after submit. It is never echoed back to chat, never serialized into
 * a tool_intent, never passed to the LLM, and never reaches the
 * `/capabilities/ui-events` persistence call — only the credential id,
 * provider, label, and status are persisted.
 *
 * The card is opened by `stimulir_console.add_byok_credential` when
 * the LLM calls the capability with only `provider` (+ optional
 * `label`). The capability handler refuses to accept a `secret` field —
 * any LLM attempting to pass one through gets a 400.
 */
export function BYOKAddForm({
  provider,
  default_label = 'default',
  scopes = [],
  metadata = {},
  endpoint = '/api/v1/workspace/byok',
  business_profile_id,
  invocationId,
  cardId,
  scope,
  stored: persistedStored,
  onStored,
  className,
}: BYOKAddFormProps) {
  const { addToast } = useToast();
  const [label, setLabel] = useState(default_label);
  const [secret, setSecret] = useState('');
  const [revealSecret, setRevealSecret] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  // If the parent supplied a persisted `stored` marker, hydrate straight
  // into the post-submit view.
  const [done, setDone] = useState<{ id: string; status: string; label?: string; created_at?: string } | null>(
    persistedStored
      ? {
          id: persistedStored.id,
          status: persistedStored.status,
          label: persistedStored.label,
          created_at: persistedStored.created_at,
        }
      : null,
  );

  const friendlyProvider = PROVIDER_LABELS[provider] ?? provider;
  const placeholder = SECRET_PLACEHOLDER[provider] ?? 'paste your API key';

  const canSubmit = secret.trim().length > 0 && label.trim().length > 0 && !submitting && !done;

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!canSubmit) return;
    setSubmitting(true);
    try {
      const headers: Record<string, string> = {};
      if (business_profile_id) {
        headers['x-business-profile-id'] = business_profile_id;
      }
      const response = await apiClient.post(
        endpoint,
        {
          provider,
          label: label.trim(),
          secret: secret.trim(),
          scopes,
          metadata,
        },
        { headers },
      );
      const data = response?.data ?? {};
      // Drop the secret from state IMMEDIATELY — even React's render
      // cycle should not see it again.
      setSecret('');
      const credentialId = String(data.id ?? '');
      const credentialStatus = String(data.status ?? 'active');
      const credentialLabel = label.trim();
      const created_at = String(data.created_at ?? new Date().toISOString());
      setDone({ id: credentialId, status: credentialStatus, label: credentialLabel, created_at });
      addToast(
        `${friendlyProvider} key stored${data.status === 'invalid' ? ' (validation failed — check the key)' : ''}.`,
        data.status === 'invalid' ? 'error' : 'success',
        5000,
      );
      onStored?.({
        id: credentialId,
        provider,
        label: credentialLabel,
        status: credentialStatus,
      });

      // Fire-and-forget persistence of the stored marker to ui_state so
      // that a refresh / re-navigation hydrates this card directly into
      // the post-submit view. **The plaintext secret is NEVER included.**
      if (invocationId && cardId && scope) {
        const persistedValues: { stored: BYOKStoredMarker } = {
          stored: {
            id: credentialId,
            provider,
            label: credentialLabel,
            status: credentialStatus,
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
          // Persistence is best-effort. The user already sees the stored
          // view; a failed ui-events POST only means a refresh falls
          // back to the form view. Log but do not surface to the user.
          console.warn('[BYOKAddForm] failed to persist stored marker to ui_state', uiEventErr);
        }
      }
    } catch (err) {
      // Drop the secret from state on error too — if we failed to store
      // it, it should not linger in the browser.
      setSecret('');
      const message = extractMessage(err) ?? 'Could not store the credential. Try again.';
      addToast(`Failed to store ${friendlyProvider} key: ${message}`, 'error', 6000);
    } finally {
      setSubmitting(false);
    }
  };

  if (done) {
    return (
      <Card className={cn('border-border', className)}>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <ShieldCheck className="h-4 w-4 text-primary" aria-hidden />
            {friendlyProvider} key stored
          </CardTitle>
          <CardDescription>
            Credential id {' '}
            <code className="rounded bg-secondary/60 px-1 py-0.5 text-xs">{done.id || 'pending'}</code>
            {' · status '}
            <span
              className={cn(
                'inline-block rounded px-1.5 py-0.5 text-[10px] uppercase tracking-wide',
                done.status === 'invalid'
                  ? 'bg-destructive/15 text-destructive'
                  : 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300',
              )}
            >
              {done.status}
            </span>
            . The plaintext was never sent through chat.
          </CardDescription>
        </CardHeader>
        {(done.label || done.created_at) && (
          <CardContent>
            <div className="grid grid-cols-2 gap-2 text-[11px]">
              <div className="rounded-md border border-border bg-secondary/30 p-2">
                <div className="text-muted-foreground">Label</div>
                <div className="font-medium text-foreground">{done.label || '—'}</div>
              </div>
              <div className="rounded-md border border-border bg-secondary/30 p-2">
                <div className="text-muted-foreground">Stored at</div>
                <div className="font-medium text-foreground">
                  {done.created_at ? formatTimestamp(done.created_at) : '—'}
                </div>
              </div>
            </div>
          </CardContent>
        )}
      </Card>
    );
  }

  return (
    <Card className={cn('border-border', className)} aria-label={`Add ${friendlyProvider} BYOK key`}>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <KeyRound className="h-4 w-4 text-primary" aria-hidden />
          Add {friendlyProvider} key
        </CardTitle>
        <CardDescription>
          The key is sent over HTTPS straight to the encrypted store. It never passes through chat,
          model context, or any tool-call telemetry.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={handleSubmit} className="grid gap-4">
          <div className="grid gap-1">
            <label htmlFor="byok-provider" className="text-xs font-medium text-muted-foreground">
              Provider
            </label>
            <input
              id="byok-provider"
              type="text"
              value={friendlyProvider}
              readOnly
              aria-readonly
              className={cn(
                'w-full rounded-md border border-border bg-secondary/40 px-3 py-2 text-sm text-foreground',
                'cursor-not-allowed select-none',
              )}
            />
          </div>

          <div className="grid gap-1">
            <label htmlFor="byok-label" className="text-xs font-medium text-muted-foreground">
              Label
            </label>
            <input
              id="byok-label"
              type="text"
              value={label}
              onChange={(event) => setLabel(event.target.value)}
              maxLength={255}
              autoComplete="off"
              required
              className={cn(
                'w-full rounded-md border border-border bg-background px-3 py-2 text-sm text-foreground',
                'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
              )}
              placeholder="team, production, personal..."
            />
          </div>

          <div className="grid gap-1">
            <label htmlFor="byok-secret" className="text-xs font-medium text-muted-foreground">
              API key
            </label>
            <div className="relative">
              <input
                id="byok-secret"
                type={revealSecret ? 'text' : 'password'}
                value={secret}
                onChange={(event) => setSecret(event.target.value)}
                autoComplete="off"
                spellCheck={false}
                required
                className={cn(
                  'w-full rounded-md border border-border bg-background px-3 py-2 pr-10 text-sm text-foreground',
                  'font-mono',
                  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                )}
                placeholder={placeholder}
                // Hint screen readers that this is sensitive.
                aria-describedby="byok-secret-hint"
              />
              <button
                type="button"
                onClick={() => setRevealSecret((v) => !v)}
                className={cn(
                  'absolute right-2 top-1/2 -translate-y-1/2 inline-flex items-center justify-center',
                  'h-6 w-6 rounded text-muted-foreground hover:text-foreground hover:bg-secondary/60',
                  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                )}
                aria-label={revealSecret ? 'Hide API key' : 'Reveal API key'}
              >
                {revealSecret ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
              </button>
            </div>
            <p id="byok-secret-hint" className="text-[11px] text-muted-foreground">
              We will ping the provider's <code className="rounded bg-secondary/60 px-1">/v1/models</code> endpoint
              to validate the key on submit.
            </p>
          </div>

          <div className="flex items-center justify-end">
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
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> Storing…
                </>
              ) : (
                <>Store key</>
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
