import { useEffect, useMemo, useState } from 'react';
import { Check, Copy, Eye, EyeOff, ShieldCheck } from 'lucide-react';
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from '@/components/ui/card';
import { useToast } from '@/components/ui/toaster';
import { cn } from '@/lib/utils';
import { mask } from './CopyableInline';

const REVEAL_STORAGE_PREFIX = 'engineering-compute:revealed-key:';
const COPIED_FLASH_MS = 1500;

export interface AccessKeyRevealOnceProps {
  /** Server-issued id used to scope reveal tracking. Required so reveal-once survives remount. */
  api_key_id: string;
  /** Plaintext secret. Server returns once on create; subsequent fetches MUST omit this. */
  secret?: string;
  /** Always-safe prefix shown when redacted. */
  prefix: string;
  /** Human-readable label for the key (e.g. "prod-default"). */
  name?: string;
  /** Optional env tag. */
  env?: 'prod' | 'staging' | 'dev';
  className?: string;
}

/**
 * Single-key reveal panel — shown exactly once when a key is minted.
 *
 *  - On first render with a `secret`, allows reveal + copy-to-clipboard once.
 *  - Uses sessionStorage keyed by api_key_id so the reveal flag survives
 *    a component remount within the same session.
 *  - Subsequent renders (after copy/reveal) only show the redacted prefix.
 *  - Copy button is visually primary; a "Hide" toggle flips between plaintext
 *    and a masked view (`hyb_<prefix>············`) so the user can hide it
 *    again before copying.
 *
 * The backend never returns `secret` more than once. This component defends
 * in depth by also gating on a client-side flag.
 */
export function AccessKeyRevealOnce({
  api_key_id,
  secret,
  prefix,
  name,
  env,
  className,
}: AccessKeyRevealOnceProps) {
  const { addToast } = useToast();
  const storageKey = useMemo(() => `${REVEAL_STORAGE_PREFIX}${api_key_id}`, [api_key_id]);

  // alreadyRevealed: this id has been viewed before in this session.
  const [alreadyRevealed, setAlreadyRevealed] = useState<boolean>(() => {
    if (typeof window === 'undefined') return false;
    try {
      return Boolean(window.sessionStorage.getItem(storageKey));
    } catch {
      return false;
    }
  });

  // visible: secret panel is rendered. The user clicks "Reveal once" once
  // they're ready to copy. Default is `false` until the first reveal.
  const [visible, setVisible] = useState<boolean>(false);
  // masked: even when `visible`, the user can flip the rendering between
  // plaintext and the masked variant (hyb_XXXXXXXXwxyz) via the Hide toggle.
  // Default is `false` because this is the only time the user will see it.
  const [masked, setMasked] = useState<boolean>(false);
  // copied: briefly flashes the check icon next to the Copy button.
  const [copied, setCopied] = useState<boolean>(false);

  useEffect(() => {
    setVisible(false);
    setMasked(false);
    setCopied(false);
  }, [api_key_id]);

  const markRevealed = () => {
    if (typeof window === 'undefined') return;
    try {
      window.sessionStorage.setItem(storageKey, '1');
    } catch {
      // Storage may be unavailable (private mode); fall back to in-memory state only.
    }
    setAlreadyRevealed(true);
  };

  const handleReveal = () => {
    if (!secret) return;
    setVisible(true);
    setMasked(false);
  };

  const handleToggleMask = () => {
    // Only meaningful while the secret panel is visible. We do NOT mark the
    // key revealed when the user merely flips the mask — only an explicit
    // Copy locks future renders out.
    setMasked((prev) => !prev);
  };

  const handleCopy = async () => {
    if (!secret) return;
    try {
      await navigator.clipboard.writeText(secret);
      addToast('Secret copied to clipboard', 'success');
      setCopied(true);
      window.setTimeout(() => setCopied(false), COPIED_FLASH_MS);
      markRevealed();
    } catch {
      addToast('Copy failed -- select the secret and copy manually', 'error');
    }
  };

  // canReveal: this mount is allowed to expose the secret -- secret is in props
  // AND it has not been viewed in a prior session render. Once a user reveals it
  // here, we keep it visible until they navigate away; we only mark the key as
  // revealed (cross-mount) on Copy.
  const canReveal = Boolean(secret) && !alreadyRevealed;
  const showSecret = visible && Boolean(secret);
  // Anchor the masked display on the prefix that'll persist in
  // listings — `hyb_bvlj2lu3············` instead of the generic
  // `hyb_XXXXXXXXwxyz`. Keeps the user's mental model coherent across
  // the reveal-once card and the AccessKeysTable.
  const prefixMasked = secret && prefix
    ? `${prefix}${'·'.repeat(Math.max(0, secret.length - prefix.length))}`
    : mask(secret);
  const renderedSecret = masked ? prefixMasked : secret;

  return (
    <Card className={cn('border-border bg-card text-card-foreground', className)}>
      <CardHeader className="flex flex-row items-start gap-3 space-y-0 p-4">
        <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <ShieldCheck className="h-4 w-4" />
        </div>
        <div className="min-w-0 flex-1">
          <CardTitle className="text-base font-semibold leading-tight">
            {name ? `New key issued: ${name}` : 'New API key issued'}
          </CardTitle>
          <CardDescription className="text-xs text-muted-foreground">
            {alreadyRevealed
              ? 'Secret has been viewed. Only the prefix is shown from now on.'
              : 'This secret is shown once. Copy it now -- it cannot be retrieved later.'}
          </CardDescription>
        </div>
        {env ? (
          <span className="rounded-full bg-secondary px-2 py-0.5 text-[10px] font-semibold uppercase text-secondary-foreground">
            {env}
          </span>
        ) : null}
      </CardHeader>
      <CardContent className="space-y-3 p-4 pt-0">
        <div className="rounded-md border border-border bg-muted/40 p-3 font-mono text-xs">
          <div className="text-[10px] uppercase tracking-wide text-muted-foreground">Prefix</div>
          <div className="mt-0.5 text-foreground">{prefix}</div>
        </div>
        {showSecret ? (
          <div className="rounded-md border border-primary/40 bg-primary/5 p-3 font-mono text-xs">
            <div className="flex items-center justify-between gap-2">
              <div className="text-[10px] uppercase tracking-wide text-primary">Secret</div>
              <button
                type="button"
                onClick={handleToggleMask}
                aria-label={masked ? 'Show secret' : 'Hide secret'}
                aria-pressed={masked}
                className={cn(
                  'inline-flex h-6 items-center gap-1 rounded px-1.5 text-[10px] font-medium uppercase tracking-wide',
                  'text-muted-foreground hover:bg-secondary/60 hover:text-foreground',
                  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                  'transition-colors',
                )}
              >
                {masked ? (
                  <>
                    <Eye className="h-3 w-3" aria-hidden />
                    Show
                  </>
                ) : (
                  <>
                    <EyeOff className="h-3 w-3" aria-hidden />
                    Hide
                  </>
                )}
              </button>
            </div>
            <div className="mt-0.5 break-all text-foreground">{renderedSecret}</div>
          </div>
        ) : (
          <div className="rounded-md border border-dashed border-border p-3 font-mono text-xs text-muted-foreground">
            {alreadyRevealed
              ? 'Secret hidden (already viewed in this session).'
              : 'Secret hidden. Click "Reveal" to display it once.'}
          </div>
        )}
      </CardContent>
      <CardFooter className="flex items-center gap-2 p-4 pt-0">
        <button
          type="button"
          onClick={handleReveal}
          disabled={!canReveal || visible}
          className="inline-flex items-center gap-1.5 rounded-md border border-border bg-background px-3 py-1.5 text-xs font-medium text-foreground transition-colors hover:bg-secondary disabled:cursor-not-allowed disabled:opacity-50"
        >
          <Eye className="h-3.5 w-3.5" />
          {visible ? 'Revealed' : 'Reveal once'}
        </button>
        <button
          type="button"
          onClick={handleCopy}
          disabled={!secret || alreadyRevealed}
          className={cn(
            'inline-flex items-center gap-1.5 rounded-md px-4 py-1.5 text-xs font-semibold shadow-sm',
            'bg-primary text-primary-foreground hover:bg-primary/90',
            'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
            'disabled:cursor-not-allowed disabled:opacity-50',
            'transition-colors',
          )}
          aria-label="Copy secret to clipboard"
        >
          {copied ? (
            <>
              <Check className="h-3.5 w-3.5" aria-hidden />
              Copied
            </>
          ) : (
            <>
              <Copy className="h-3.5 w-3.5" aria-hidden />
              Copy secret
            </>
          )}
        </button>
      </CardFooter>
    </Card>
  );
}
