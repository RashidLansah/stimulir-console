import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import { ExternalLink, RefreshCw, X } from 'lucide-react';
import { cn } from '@/lib/utils';

type Props = {
  isOpen: boolean;
  viewerUrl: string | null;
  onClose: () => void;
  title?: string;
};

export function ManagedAuthPopover({ isOpen, viewerUrl, onClose, title }: Props) {
  const [reloadNonce, setReloadNonce] = useState(0);

  const effectiveTitle = title || 'Managed Auth';

  const normalizedViewerUrl = useMemo(() => {
    const raw = (viewerUrl || '').trim();
    if (!raw) return '';
    try {
      const parsed = new URL(raw);
      const isLocalHost = parsed.hostname === 'localhost' || parsed.hostname === '127.0.0.1';
      if (
        typeof window !== 'undefined' &&
        window.location.protocol === 'https:' &&
        parsed.protocol === 'http:' &&
        !isLocalHost
      ) {
        parsed.protocol = 'https:';
      }
      return parsed.toString();
    } catch {
      return raw;
    }
  }, [viewerUrl]);

  useEffect(() => {
    if (!isOpen) return;
    const handler = (event: MessageEvent) => {
      const data = event?.data as any;
      if (!data || typeof data !== 'object') return;
      if (data.type === 'stimulir_managed_auth' && data.action === 'snapshot_complete') {
        onClose();
      }
    };
    window.addEventListener('message', handler);
    return () => window.removeEventListener('message', handler);
  }, [isOpen, onClose]);

  const onKeyDown = useCallback((event: KeyboardEvent) => {
    if (event.key === 'Escape') {
      event.preventDefault();
      onClose();
    }
  }, [onClose]);

  useEffect(() => {
    if (!isOpen) return;
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isOpen, onKeyDown]);

  const iframeSrc = useMemo(() => {
    const url = normalizedViewerUrl;
    if (!url) return '';
    const sep = url.includes('?') ? '&' : '?';
    return `${url}${sep}embed=1&ts=${reloadNonce}`;
  }, [normalizedViewerUrl, reloadNonce]);

  if (!isOpen || !normalizedViewerUrl) return null;

  return createPortal(
    <div className="fixed inset-0 z-[1185] grid place-items-center p-1 sm:p-3" role="dialog" aria-modal="true">
      <button
        type="button"
        aria-label="Dismiss managed auth popover"
        className="absolute inset-0 bg-black/35 backdrop-blur-sm"
        onClick={onClose}
      />
      <div className="relative z-10 flex h-[calc(100dvh-0.5rem)] w-full max-w-[90rem] flex-col overflow-hidden rounded-xl border border-[hsl(var(--chat-border,30_10%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] shadow-[var(--chat-shadow-lg)] sm:h-[min(95dvh,56rem)] sm:w-[min(98vw,90rem)] sm:rounded-2xl">
        <div className="flex flex-col gap-2 border-b border-[hsl(var(--chat-border,30_10%_90%))] px-3 py-3 sm:flex-row sm:items-center sm:justify-between sm:px-4">
          <div className="flex items-center gap-2 min-w-0">
            <div className="h-2.5 w-2.5 rounded-full bg-[hsl(var(--chat-accent,28_41%_63%))] shadow-[0_0_0_4px_hsl(var(--chat-accent-soft,28_30%_95%))]" />
            <div className="min-w-0">
              <div className="truncate text-sm font-semibold text-foreground">{effectiveTitle}</div>
              <div className="text-[11px] text-muted-foreground">Credentials are entered by you.</div>
            </div>
          </div>

          <div className="grid grid-cols-3 gap-2 sm:flex sm:items-center sm:gap-2">
            <button
              type="button"
              className={cn(
                "inline-flex min-h-9 items-center justify-center gap-1.5 rounded-lg border border-[hsl(var(--chat-border,30_10%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-2.5 py-1.5 text-xs font-medium text-muted-foreground hover:bg-[hsl(var(--chat-accent-soft,28_30%_95%))] hover:text-foreground"
              )}
              onClick={() => setReloadNonce((v) => v + 1)}
              title="Reload embedded takeover"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Reload</span>
            </button>
            <button
              type="button"
              className={cn(
                "inline-flex min-h-9 items-center justify-center gap-1.5 rounded-lg border border-[hsl(var(--chat-border,30_10%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-2.5 py-1.5 text-xs font-medium text-muted-foreground hover:bg-[hsl(var(--chat-accent-soft,28_30%_95%))] hover:text-foreground"
              )}
              onClick={() => window.open(normalizedViewerUrl, '_blank', 'noopener,noreferrer')}
              title="Open takeover in a new tab"
            >
              <ExternalLink className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Open</span>
            </button>
            <button
              type="button"
              className="inline-flex min-h-9 items-center justify-center rounded-lg border border-[hsl(var(--chat-border,30_10%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] p-2 text-muted-foreground hover:bg-[hsl(var(--chat-accent-soft,28_30%_95%))] hover:text-foreground"
              onClick={onClose}
              title="Close"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="flex-1 bg-[hsl(var(--chat-surface,0_0%_100%))]">
          <iframe
            src={iframeSrc}
            className="h-full w-full"
            referrerPolicy="no-referrer"
          />
        </div>
      </div>
    </div>,
    document.body
  );
}
