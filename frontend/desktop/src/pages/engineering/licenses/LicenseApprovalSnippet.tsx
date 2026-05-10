import { useState } from 'react';
import { AlertTriangle, Check, Copy } from 'lucide-react';
import { cn } from '@/lib/utils';

interface LicenseApprovalSnippetProps {
  apiKey: string;
  jwt?: string | null;
  /** Called once the user confirms they've saved the secrets. */
  onConfirmed: () => void;
  className?: string;
  title?: string;
}

/**
 * One-time api_key reveal panel. The plaintext is rendered ONLY here.
 * On confirmation, the parent should:
 *   - drop the api_key from React state immediately
 *   - clean any router state via window.history.replaceState({}, '', path)
 *
 * Never persists the secret to localStorage / sessionStorage / cookies.
 */
export function LicenseApprovalSnippet({
  apiKey,
  jwt = null,
  onConfirmed,
  className,
  title = 'License approved',
}: LicenseApprovalSnippetProps) {
  const [acknowledged, setAcknowledged] = useState(false);
  const [copiedKey, setCopiedKey] = useState(false);
  const [copiedJwt, setCopiedJwt] = useState(false);

  const copy = async (value: string, kind: 'api_key' | 'jwt') => {
    try {
      if (typeof navigator !== 'undefined' && navigator.clipboard) {
        await navigator.clipboard.writeText(value);
      }
      if (kind === 'api_key') {
        setCopiedKey(true);
        setTimeout(() => setCopiedKey(false), 1800);
      } else {
        setCopiedJwt(true);
        setTimeout(() => setCopiedJwt(false), 1800);
      }
    } catch {
      // Best-effort copy.
    }
  };

  return (
    <div
      data-testid="license-approval-snippet"
      className={cn(
        'rounded-xl border border-amber-300 bg-amber-50 p-5 shadow-sm dark:border-amber-700 dark:bg-amber-950/40',
        className,
      )}
    >
      <div className="flex items-start gap-3">
        <AlertTriangle className="mt-0.5 h-5 w-5 flex-shrink-0 text-amber-600" aria-hidden="true" />
        <div className="min-w-0 flex-1">
          <h3 className="text-base font-semibold text-amber-900 dark:text-amber-100">{title}</h3>
          <p className="mt-1 text-sm text-amber-800 dark:text-amber-200">
            Your <code className="font-mono">api_key</code> is shown <strong>once</strong>. Copy it now and store it securely;
            we cannot show it again. If you lose it, rotate the key from the license detail page.
          </p>

          <div className="mt-4 space-y-3">
            <div className="rounded-lg border border-amber-300/70 bg-card p-3 dark:border-amber-700/70">
              <div className="mb-1 flex items-center justify-between">
                <span className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">api_key</span>
                <button
                  type="button"
                  onClick={() => copy(apiKey, 'api_key')}
                  data-testid="license-approval-copy-api-key"
                  className={cn(
                    'inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs font-medium transition-colors',
                    copiedKey
                      ? 'bg-primary text-primary-foreground border-primary'
                      : 'bg-card text-foreground border-border hover:bg-secondary',
                  )}
                >
                  {copiedKey ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                  {copiedKey ? 'Copied' : 'Copy'}
                </button>
              </div>
              <code
                data-testid="license-approval-api-key-value"
                className="block break-all font-mono text-sm text-foreground"
              >
                {apiKey}
              </code>
            </div>

            {jwt ? (
              <div className="rounded-lg border border-amber-300/70 bg-card p-3 dark:border-amber-700/70">
                <div className="mb-1 flex items-center justify-between">
                  <span className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">JWT (HYBRIE_LICENSE)</span>
                  <button
                    type="button"
                    onClick={() => copy(jwt, 'jwt')}
                    className={cn(
                      'inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs font-medium transition-colors',
                      copiedJwt
                        ? 'bg-primary text-primary-foreground border-primary'
                        : 'bg-card text-foreground border-border hover:bg-secondary',
                    )}
                  >
                    {copiedJwt ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                    {copiedJwt ? 'Copied' : 'Copy'}
                  </button>
                </div>
                <code className="block break-all font-mono text-xs text-foreground">{jwt}</code>
              </div>
            ) : null}
          </div>

          <label className="mt-4 flex items-center gap-2 text-sm text-amber-900 dark:text-amber-100">
            <input
              type="checkbox"
              checked={acknowledged}
              onChange={(event) => setAcknowledged(event.target.checked)}
              data-testid="license-approval-acknowledge"
              className="h-4 w-4 rounded border-amber-400 text-primary focus:ring-primary"
            />
            I&apos;ve saved this key somewhere secure.
          </label>
          <button
            type="button"
            onClick={onConfirmed}
            disabled={!acknowledged}
            data-testid="license-approval-confirm"
            className={cn(
              'mt-3 inline-flex items-center justify-center rounded-md px-4 py-2 text-sm font-semibold transition-colors',
              acknowledged
                ? 'bg-primary text-primary-foreground hover:bg-primary/90'
                : 'cursor-not-allowed bg-muted text-muted-foreground'
            )}
          >
            Continue
          </button>
        </div>
      </div>
    </div>
  );
}

export default LicenseApprovalSnippet;
