import { useEffect, useMemo, useState } from 'react';
import { Copy, Eye, ShieldCheck } from 'lucide-react';
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from '@/components/ui/card';
import { useToast } from '@/components/ui/toaster';
import { cn } from '@/lib/utils';

const REVEAL_STORAGE_PREFIX = 'engineering-compute:revealed-key:';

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
 * Single-key reveal panel. P0 stub:
 *  - On first render with a secret, allows reveal + copy-to-clipboard once.
 *  - Uses sessionStorage keyed by api_key_id so the reveal flag survives component remount.
 *  - Subsequent renders (after copy/reveal) only show the redacted prefix.
 *
 * In real flow the backend should never return `secret` more than once. This component
 * defends in depth by gating on a client-side flag in addition.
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

  const [visible, setVisible] = useState<boolean>(false);

  useEffect(() => {
    setVisible(false);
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
  };

  const handleCopy = async () => {
    if (!secret) return;
    try {
      await navigator.clipboard.writeText(secret);
      addToast('Secret copied to clipboard', 'success');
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
            <div className="text-[10px] uppercase tracking-wide text-primary">Secret</div>
            <div className="mt-0.5 break-all text-foreground">{secret}</div>
          </div>
        ) : (
          <div className="rounded-md border border-dashed border-border p-3 font-mono text-xs text-muted-foreground">
            {alreadyRevealed
              ? 'Secret hidden (already viewed in this session).'
              : 'Secret hidden. Click "Reveal" to display it once.'}
          </div>
        )}
        {import.meta.env.DEV ? (
          <pre className="max-h-40 overflow-auto rounded-md border border-dashed border-border bg-muted/30 p-2 text-[10px] text-muted-foreground">
            {JSON.stringify({ api_key_id, prefix, name, env, hasSecret: Boolean(secret), alreadyRevealed }, null, 2)}
          </pre>
        ) : null}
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
          className="inline-flex items-center gap-1.5 rounded-md bg-primary px-3 py-1.5 text-xs font-semibold text-primary-foreground transition-colors hover:bg-primary/90 disabled:cursor-not-allowed disabled:opacity-50"
        >
          <Copy className="h-3.5 w-3.5" />
          Copy secret
        </button>
      </CardFooter>
    </Card>
  );
}
