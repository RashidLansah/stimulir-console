import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { ExternalLink } from 'lucide-react';
import type { ParsedArtifactPayload } from '@/lib/types/artifacts';
import { cn } from '@/lib/utils';

interface InlineArtifactWidgetProps {
  artifact: ParsedArtifactPayload;
  onSendPrompt?: (prompt: string) => void;
  className?: string;
}

function readToken(name: string, fallback: string): string {
  if (typeof window === 'undefined') return fallback;
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return value || fallback;
}

function hslToken(name: string, fallback: string): string {
  const value = readToken(name, fallback).replace(/;$/, '').trim();
  if (value.startsWith('hsl(') || value.startsWith('rgb(') || value.startsWith('#')) return value;
  return `hsl(${value || fallback})`;
}

export function buildWidgetSrcDoc(content: string, title: string, widgetId: string): string {
  const surface = hslToken('--chat-surface', '0 0% 100%');
  const muted = hslToken('--chat-muted', '30 10% 55%');
  const border = hslToken('--chat-border', '30 15% 90%');
  const text = hslToken('--chat-foreground', '222 47% 11%');
  const accent = hslToken('--chat-accent', '27 55% 63%');
  const accentSoft = hslToken('--chat-accent-soft', '27 40% 94%');
  const body = String(content || '').trim();

  return `<!DOCTYPE html>
<html>
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>${title}</title>
    <style>
      :root {
        --color-text-primary: ${text};
        --color-text-secondary: ${muted};
        --color-background-primary: ${surface};
        --color-background-secondary: ${accentSoft};
        --color-border-tertiary: ${border};
        --color-accent: ${accent};
        --font-sans: Manrope, ui-sans-serif, sans-serif;
        --font-mono: 'IBM Plex Mono', ui-monospace, monospace;
        --border-radius-md: 8px;
        --border-radius-lg: 12px;
      }
      * { box-sizing: border-box; }
      html, body { margin: 0; padding: 0; background: transparent; color: var(--color-text-primary); font-family: var(--font-sans); }
      body { width: 100%; overflow: hidden; padding: 4px 10px; }
      .widget-root { width: 100%; }
      svg:not([width]) { width: 100%; height: auto; display: block; }
      input[type="checkbox"] { margin: 0; }
      .t { font: 14px var(--font-sans); fill: var(--color-text-primary); }
      .ts { font: 12px var(--font-sans); fill: var(--color-text-secondary); }
      .th { font: 500 14px var(--font-sans); fill: var(--color-text-primary); }
      .box { fill: var(--color-background-secondary); stroke: var(--color-border-tertiary); }
      .arr { stroke: var(--color-text-secondary); stroke-width: 1.5; fill: none; }
      .c-blue { fill: rgba(59, 130, 246, 0.14); stroke: rgba(96, 165, 250, 0.75); }
      .c-teal { fill: rgba(20, 184, 166, 0.14); stroke: rgba(45, 212, 191, 0.75); }
      .c-purple { fill: rgba(139, 92, 246, 0.14); stroke: rgba(167, 139, 250, 0.75); }
      .c-amber { fill: rgba(245, 158, 11, 0.14); stroke: rgba(251, 191, 36, 0.75); }
      .c-coral { fill: rgba(251, 113, 133, 0.14); stroke: rgba(253, 164, 175, 0.75); }
      .c-green { fill: rgba(34, 197, 94, 0.14); stroke: rgba(74, 222, 128, 0.75); }
      .c-red { fill: rgba(239, 68, 68, 0.14); stroke: rgba(248, 113, 113, 0.75); }
      .c-pink { fill: rgba(236, 72, 153, 0.14); stroke: rgba(244, 114, 182, 0.75); }
      .c-gray { fill: rgba(148, 163, 184, 0.14); stroke: rgba(148, 163, 184, 0.75); }
      button, [role="button"], a { cursor: pointer; }
    </style>
  </head>
  <body>
    <div class="widget-root">${body}</div>
    <script>
      window.sendPrompt = function(text) {
        parent.postMessage({ type: 'stimulir.widget.prompt', widgetId: '${widgetId}', text: String(text || '') }, '*');
        // Visual feedback: find the button that triggered this and show confirmed state
        try {
          const btn = document.activeElement;
          if (btn && btn.tagName === 'BUTTON') {
            const original = btn.textContent;
            btn.textContent = 'Sent ✓';
            btn.style.opacity = '0.6';
            btn.style.pointerEvents = 'none';
            btn.style.background = '${accent}';
            btn.style.color = '#fff';
            btn.style.borderColor = '${accent}';
          }
        } catch(e) {}
      };
      const emitHeight = () => {
        const height = Math.max(document.body.scrollHeight, document.documentElement.scrollHeight, 120);
        parent.postMessage({ type: 'stimulir.widget.resize', widgetId: '${widgetId}', height }, '*');
      };
      window.addEventListener('load', emitHeight);
      const observer = new ResizeObserver(emitHeight);
      observer.observe(document.body);
      setTimeout(emitHeight, 50);
      setTimeout(emitHeight, 250);
    </script>
  </body>
</html>`;
}

export function isInlineWidgetArtifact(artifact: ParsedArtifactPayload): boolean {
  const type = String(artifact.type || '').trim().toLowerCase();
  return (
    type === 'text/html' ||
    type === 'image/svg+xml' ||
    type === 'application/vnd.stimulir.widget+html' ||
    type === 'application/vnd.stimulir.widget+svg'
  );
}

export function InlineArtifactWidget({ artifact, onSendPrompt, className }: InlineArtifactWidgetProps) {
  const iframeRef = useRef<HTMLIFrameElement | null>(null);
  const reactId = useId();
  const widgetId = useMemo(
    () => String(artifact.identifier || artifact.id || artifact.title || `widget-${reactId.replace(/[:]/g, '')}`),
    [artifact.id, artifact.identifier, artifact.title, reactId],
  );
  const [height, setHeight] = useState(280);
  const srcDoc = useMemo(
    () => buildWidgetSrcDoc(String(artifact.content || ''), String(artifact.title || 'Interactive visual'), widgetId),
    [artifact.content, artifact.title, widgetId],
  );

  useEffect(() => {
    const handleMessage = (event: MessageEvent) => {
      const data = event.data || {};
      if (data.widgetId !== widgetId) return;
      if (data.type === 'stimulir.widget.resize') {
        const next = Number(data.height || 0);
        if (Number.isFinite(next) && next > 80) setHeight(Math.min(Math.max(next, 180), 2000));
      }
      if (data.type === 'stimulir.widget.prompt' && typeof data.text === 'string' && data.text.trim()) {
        onSendPrompt?.(data.text.trim());
      }
    };
    window.addEventListener('message', handleMessage);
    return () => window.removeEventListener('message', handleMessage);
  }, [onSendPrompt, widgetId]);

  return (
    <div className={cn('mt-4 overflow-hidden rounded-2xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] shadow-[var(--chat-shadow-sm)]', className)}>
      <div className="flex items-center justify-between border-b border-[hsl(var(--chat-border,30_15%_90%))] px-4 py-2.5">
        <div>
          <p className="text-sm font-semibold text-foreground">{artifact.title || 'Interactive visual'}</p>
          <p className="text-xs text-[hsl(var(--chat-muted,30_10%_55%))]">Inline widget</p>
        </div>
        <div className="inline-flex items-center gap-1 text-xs text-[hsl(var(--chat-muted,30_10%_55%))]">
          <ExternalLink className="h-3.5 w-3.5" />
          Clickable
        </div>
      </div>
      <iframe
        ref={iframeRef}
        title={artifact.title || 'Interactive visual'}
        srcDoc={srcDoc}
        sandbox="allow-scripts"
        className="block w-full border-0 bg-transparent"
        style={{ height }}
      />
    </div>
  );
}
