import { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { AlertTriangle, Loader2, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import { rotateLicenseKey, type License } from '@/lib/api/licenses';
import { LicenseApprovalSnippet } from './LicenseApprovalSnippet';

type Phase = 'confirm' | 'rotating' | 'reveal' | 'error';

interface RotateKeyDialogProps {
  license: License;
  open: boolean;
  onClose: () => void;
  /** Called after the user has acknowledged the new api_key. Receives the
   * updated license (without the plaintext key). */
  onCompleted: (updated: License) => void;
}

/**
 * Rotate-key flow:
 *   1. Confirm — explains the destructive impact (old key stops working).
 *   2. Rotating — POST /api/v1/licenses/{id}/rotate-key
 *   3. Reveal — shows api_key ONCE via LicenseApprovalSnippet.
 *   4. Acknowledge — drops plaintext from React state and notifies parent.
 *
 * Plaintext is held only in component state for this single mount; never
 * persisted to localStorage / sessionStorage / cookies / query params.
 */
export function RotateKeyDialog({ license, open, onClose, onCompleted }: RotateKeyDialogProps) {
  const [phase, setPhase] = useState<Phase>('confirm');
  const [error, setError] = useState<string | null>(null);
  const [revealedApiKey, setRevealedApiKey] = useState<string | null>(null);
  const [revealedJwt, setRevealedJwt] = useState<string | null>(null);
  const [updatedLicense, setUpdatedLicense] = useState<License | null>(null);

  // Reset internal state every time the dialog opens — never linger plaintext.
  useEffect(() => {
    if (open) {
      setPhase('confirm');
      setError(null);
      setRevealedApiKey(null);
      setRevealedJwt(null);
      setUpdatedLicense(null);
    } else {
      setRevealedApiKey(null);
      setRevealedJwt(null);
    }
  }, [open]);

  if (!open || typeof document === 'undefined') return null;

  const handleRotate = async () => {
    setPhase('rotating');
    setError(null);
    try {
      const result = await rotateLicenseKey(license.id);
      setRevealedApiKey(result.api_key);
      setRevealedJwt(result.license?.jwt || null);
      setUpdatedLicense(result.license);
      setPhase('reveal');
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Rotate failed';
      setError(message);
      setPhase('error');
    }
  };

  const handleAcknowledged = () => {
    const next = updatedLicense
      ? ({ ...updatedLicense, api_key: null } satisfies License)
      : license;
    // Drop plaintext from state before notifying parent.
    setRevealedApiKey(null);
    setRevealedJwt(null);
    setUpdatedLicense(null);
    onCompleted(next);
  };

  return createPortal(
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="rotate-key-dialog-title"
      data-testid="rotate-key-dialog"
      className="fixed inset-0 z-[100] flex items-center justify-center bg-black/50 px-4"
      onClick={(event) => {
        // Close only when clicking the backdrop, never the dialog body itself.
        if (event.target === event.currentTarget && phase !== 'rotating' && phase !== 'reveal') {
          onClose();
        }
      }}
    >
      <div className={cn('w-full max-w-2xl rounded-xl border border-border bg-background shadow-xl')}>
        <div className="flex items-start justify-between border-b border-border px-5 py-4">
          <div className="flex items-start gap-3">
            <AlertTriangle className="mt-0.5 h-5 w-5 flex-shrink-0 text-amber-600" aria-hidden="true" />
            <div>
              <h2 id="rotate-key-dialog-title" className="text-base font-semibold text-foreground">
                Rotate api_key
              </h2>
              <p className="text-xs text-muted-foreground">
                License: <span className="font-mono">{license.customer_label || license.id}</span>
              </p>
            </div>
          </div>
          {phase !== 'rotating' && phase !== 'reveal' ? (
            <button
              type="button"
              onClick={onClose}
              className="rounded-md p-1 text-muted-foreground hover:bg-secondary"
              aria-label="Close dialog"
            >
              <X className="h-4 w-4" />
            </button>
          ) : null}
        </div>

        <div className="px-5 py-5">
          {phase === 'confirm' ? (
            <div className="space-y-4">
              <div className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:border-amber-700 dark:bg-amber-950/40 dark:text-amber-100">
                <p className="font-semibold">This is a destructive action.</p>
                <ul className="mt-1 list-disc space-y-0.5 pl-5 text-amber-900 dark:text-amber-100">
                  <li>The current <code className="font-mono">api_key</code> stops working immediately.</li>
                  <li>The new key is shown <strong>once</strong> on the next screen — copy it.</li>
                  <li>Update <code className="font-mono">HYBRIE_API_KEY</code> in any deployments using this license.</li>
                </ul>
              </div>
              <div className="flex items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={onClose}
                  className="rounded-md border border-border bg-card px-4 py-2 text-sm font-medium text-foreground hover:bg-secondary"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={handleRotate}
                  data-testid="rotate-key-confirm"
                  className="rounded-md bg-[hsl(var(--destructive))] px-4 py-2 text-sm font-semibold text-[hsl(var(--destructive-foreground))] hover:opacity-90"
                >
                  Rotate now
                </button>
              </div>
            </div>
          ) : null}

          {phase === 'rotating' ? (
            <div className="flex items-center gap-3 py-4 text-sm text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin" /> Rotating key...
            </div>
          ) : null}

          {phase === 'reveal' && revealedApiKey ? (
            <LicenseApprovalSnippet
              apiKey={revealedApiKey}
              jwt={revealedJwt}
              onConfirmed={handleAcknowledged}
              title="New api_key"
            />
          ) : null}

          {phase === 'error' ? (
            <div className="space-y-3">
              <div className="rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-700">
                Rotate failed: {error || 'unknown error'}
              </div>
              <div className="flex items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={onClose}
                  className="rounded-md border border-border bg-card px-4 py-2 text-sm font-medium text-foreground hover:bg-secondary"
                >
                  Close
                </button>
                <button
                  type="button"
                  onClick={handleRotate}
                  className="rounded-md bg-primary px-4 py-2 text-sm font-semibold text-primary-foreground hover:bg-primary/90"
                >
                  Retry
                </button>
              </div>
            </div>
          ) : null}
        </div>
      </div>
    </div>,
    document.body,
  );
}

export default RotateKeyDialog;
