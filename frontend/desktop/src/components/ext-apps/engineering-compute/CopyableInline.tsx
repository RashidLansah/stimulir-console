import { useState, useCallback, useMemo, type KeyboardEvent, type MouseEvent } from 'react';
import { Copy, Check, Eye, EyeOff } from 'lucide-react';
import { useToast } from '@/components/ui/toaster';
import { cn } from '@/lib/utils';

export interface CopyableInlineProps {
  /** The plaintext value that gets copied + revealed. */
  value: string;
  /** The masked display label. If omitted, computed from `value`:
   *  "hyb_a1b2c3def4wxyz" -> "hyb_XXXXXXXXwxyz" (last 4 chars visible). */
  maskedDisplay?: string;
  /** When `true`, render the value as plaintext; when `false`, render masked.
   *  If omitted, the component manages its own reveal state (defaults to
   *  masked). Pass an explicit value to keep the parent in control. */
  revealed?: boolean;
  /** Allow toggling reveal? Default `true`. Set `false` to lock to the
   *  current `revealed` state (no eye icon, only copy). */
  toggleable?: boolean;
  /** Optional className override. */
  className?: string;
  /** Optional aria-label override (defaults to "Copy {maskedDisplay}"). */
  ariaLabel?: string;
  /** Toast text shown on successful copy. Defaults to "Copied to clipboard".
   *  Pass a more specific string when the value being copied isn't the
   *  full secret (e.g. "Copied prefix — the full key was only shown
   *  once when issued"). */
  toastMessage?: string;
}

/**
 * Mask a sensitive identifier for visual display while preserving a tail
 * suffix the user can still recognise at-a-glance.
 *
 * Format:
 *   - >= 12 chars: first 4 + 8 'X' + last 4   (e.g. "hyb_XXXXXXXXwxyz")
 *   - <  12 chars: 4 'X' + last 4             (e.g. "XXXXshor")
 *   - falsy input (empty/undefined/null): returns ''
 *
 * Documented in CopyableInline.test.tsx — keep the format in sync.
 */
export function mask(value: string | null | undefined): string {
  if (!value) return '';
  if (value.length >= 12) {
    return `${value.slice(0, 4)}XXXXXXXX${value.slice(-4)}`;
  }
  // For short values we still mask everything but the last 4 chars so the
  // affordance is consistent (no leading prefix to anchor on).
  return `XXXX${value.slice(-4)}`;
}

/**
 * Inline click-to-copy affordance for sensitive identifiers.
 *
 * Rendered as a single keyboard-focusable element that:
 *  - copies the plaintext `value` to the clipboard on click / Enter / Space
 *  - optionally toggles between masked + plaintext via a separate eye button
 *    (the eye button does NOT trigger copy)
 *
 * Used throughout the engineering-compute ext-app cards (AccessKeysTable,
 * AccessKeyRevealOnce, BYOKGrid) to provide a consistent
 * "masked-by-default + click-to-copy" UX.
 */
export function CopyableInline({
  value,
  maskedDisplay,
  revealed,
  toggleable = true,
  className,
  ariaLabel,
  toastMessage,
}: CopyableInlineProps) {
  const { addToast } = useToast();

  // Internal reveal state used when the parent does not pass `revealed`.
  // Default is masked (false) — matches the "masked-by-default" UX goal.
  const [internalRevealed, setInternalRevealed] = useState(false);
  const isControlled = revealed !== undefined;
  const isRevealed = isControlled ? Boolean(revealed) : internalRevealed;

  // Brief "copied" confirmation badge that flashes the check icon next to
  // the value for ~1.5s after a successful copy.
  const [copied, setCopied] = useState(false);

  const masked = useMemo(() => maskedDisplay ?? mask(value), [maskedDisplay, value]);
  const display = isRevealed ? value : masked;

  const handleCopy = useCallback(async () => {
    if (!value) return;
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      addToast(toastMessage ?? 'Copied to clipboard', 'success', 3000);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      addToast('Copy failed -- select the value and copy manually', 'error');
    }
  }, [value, addToast, toastMessage]);

  const handleKeyDown = useCallback(
    (event: KeyboardEvent<HTMLButtonElement>) => {
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        void handleCopy();
      }
    },
    [handleCopy],
  );

  const handleToggleReveal = useCallback(
    (event: MouseEvent<HTMLButtonElement>) => {
      // Eye click must NOT trigger copy — stop propagation up to the
      // parent button before the click handler fires.
      event.stopPropagation();
      if (!toggleable) return;
      if (!isControlled) {
        setInternalRevealed((prev) => !prev);
      }
    },
    [toggleable, isControlled],
  );

  const label = ariaLabel ?? `Copy ${masked || value}`;

  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 rounded-md font-mono text-xs',
        className,
      )}
    >
      <button
        type="button"
        onClick={handleCopy}
        onKeyDown={handleKeyDown}
        aria-label={label}
        className={cn(
          'inline-flex items-center gap-1.5 rounded-md px-1.5 py-0.5 text-xs font-mono',
          'text-foreground hover:bg-secondary/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
          'transition-colors',
        )}
      >
        <span className="select-all">{display}</span>
        {copied ? (
          <Check className="h-3 w-3 text-primary" aria-hidden />
        ) : (
          <Copy className="h-3 w-3 text-muted-foreground" aria-hidden />
        )}
      </button>
      {toggleable ? (
        <button
          type="button"
          onClick={handleToggleReveal}
          aria-label={isRevealed ? 'Hide value' : 'Reveal value'}
          aria-pressed={isRevealed}
          className={cn(
            'inline-flex h-5 w-5 items-center justify-center rounded text-muted-foreground',
            'hover:bg-secondary/60 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
            'transition-colors',
          )}
        >
          {isRevealed ? <EyeOff className="h-3 w-3" /> : <Eye className="h-3 w-3" />}
        </button>
      ) : null}
    </span>
  );
}
