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

function escapeHtml(value: string): string {
  return String(value || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function escapeAttribute(value: string): string {
  return escapeHtml(value).replace(/`/g, '&#96;');
}

function decodeJsStringLiteral(value: string): string {
  try {
    return JSON.parse(`"${value.replace(/"/g, '\\"')}"`);
  } catch {
    return value.replace(/\\'/g, "'").replace(/\\"/g, '"').replace(/\\\\/g, '\\');
  }
}

function parseSendPromptCall(value: string | null | undefined): string {
  const source = String(value || '');
  const match = /sendPrompt\(\s*(['"])([\s\S]*?)\1\s*\)/i.exec(source);
  return match ? decodeJsStringLiteral(match[2]).trim() : '';
}

function extractPromptForChoice(html: string, label: 'use existing baseline' | 'start fresh'): string {
  if (typeof DOMParser !== 'undefined') {
    try {
      const doc = new DOMParser().parseFromString(html, 'text/html');
      const candidates = Array.from(doc.querySelectorAll('button,[role="button"],a'));
      const match = candidates.find((candidate) =>
        String(candidate.textContent || '').toLowerCase().includes(label)
      );
      const prompt = parseSendPromptCall(match?.getAttribute('onclick'));
      if (prompt) return prompt;
    } catch {
      // Fall through to regex-based extraction below.
    }
  }

  const labelPattern =
    label === 'use existing baseline'
      ? /<button\b[^>]*onclick=(["'])([\s\S]*?)\1[^>]*>[\s\S]*?use\s+existing\s+baseline[\s\S]*?<\/button>/i
      : /<button\b[^>]*onclick=(["'])([\s\S]*?)\1[^>]*>[\s\S]*?start\s+fresh[\s\S]*?<\/button>/i;
  const match = labelPattern.exec(html);
  return parseSendPromptCall(match?.[2]);
}

function normalizeFinancialModelBaselineChoiceWidget(content: string): string | null {
  const source = String(content || '').trim();
  const normalized = source.toLowerCase();
  const looksLikeFinancialBaselineChoice =
    normalized.includes('use existing baseline') &&
    normalized.includes('start fresh') &&
    (
      normalized.includes('financial model') ||
      normalized.includes('stripe') ||
      normalized.includes('accounting') ||
      normalized.includes('baseline')
    );

  if (!looksLikeFinancialBaselineChoice) return null;

  const existingPrompt =
    extractPromptForChoice(source, 'use existing baseline') ||
    'Use existing baseline - pull connected revenue and accounting data, ask for missing assumptions, then generate the editable workbook with sheets.';
  const freshPrompt =
    extractPromptForChoice(source, 'start fresh') ||
    'Start fresh financial model. Do not use existing revenue or accounting transactions as the baseline. Ask me for the core assumptions first, then generate the editable workbook with sheets from those inputs.';

  return `
    <section class="stimulir-choice-widget" data-stimulir-widget="financial-model-baseline-choice" aria-label="Financial model setup">
      <div class="stimulir-choice-panel">
        <div class="stimulir-choice-kicker">Financial model setup</div>
        <h2>How should I seed the model?</h2>
        <p class="stimulir-choice-copy">Use actual revenue and accounting activity as the starting point, or begin with clean assumptions that you can fill in.</p>
        <div class="stimulir-choice-grid">
          <button class="stimulir-choice-card stimulir-choice-card-primary" type="button" onclick="sendPrompt(${escapeAttribute(JSON.stringify(existingPrompt))})">
            <span class="stimulir-choice-title">Use existing baseline</span>
            <span class="stimulir-choice-detail">Pull connected revenue and transaction history first, then extrapolate.</span>
          </button>
          <button class="stimulir-choice-card" type="button" onclick="sendPrompt(${escapeAttribute(JSON.stringify(freshPrompt))})">
            <span class="stimulir-choice-title">Start fresh</span>
            <span class="stimulir-choice-detail">Skip existing data and ask for model assumptions from scratch.</span>
          </button>
        </div>
      </div>
    </section>
  `;
}

function normalizeWidgetContent(content: string): string {
  return normalizeFinancialModelBaselineChoiceWidget(content) || String(content || '').trim();
}

export function buildWidgetSrcDoc(content: string, title: string, widgetId: string): string {
  const surface = hslToken('--chat-surface', '0 0% 100%');
  const muted = hslToken('--chat-muted', '30 10% 55%');
  const border = hslToken('--chat-border', '30 15% 90%');
  const text = hslToken('--chat-foreground', '222 47% 11%');
  const accent = hslToken('--chat-accent', '27 55% 63%');
  const accentSoft = hslToken('--chat-accent-soft', '27 40% 94%');
  const body = normalizeWidgetContent(content);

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
      .stimulir-choice-widget { width: 100%; padding: 8px 14px; }
      .stimulir-choice-panel {
        border: 1px solid var(--color-border-tertiary);
        border-radius: 16px;
        background:
          linear-gradient(180deg, rgba(255,255,255,0.62), rgba(255,255,255,0.18)),
          var(--color-background-secondary);
        padding: 16px;
      }
      .stimulir-choice-kicker {
        margin-bottom: 4px;
        color: var(--color-accent);
        font-size: 10px;
        font-weight: 800;
        letter-spacing: 0.11em;
        text-transform: uppercase;
      }
      .stimulir-choice-panel h2 {
        margin: 0;
        color: var(--color-text-primary);
        font-size: 17px;
        font-weight: 800;
        letter-spacing: 0;
        line-height: 1.25;
      }
      .stimulir-choice-copy {
        margin: 6px 0 14px;
        color: var(--color-text-secondary);
        font-size: 12px;
        line-height: 1.45;
      }
      .stimulir-choice-grid {
        display: grid;
        grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
        gap: 12px;
      }
      .stimulir-choice-card {
        display: flex;
        min-height: 76px;
        width: 100%;
        flex-direction: column;
        align-items: flex-start;
        justify-content: center;
        gap: 5px;
        border: 1px solid var(--color-border-tertiary);
        border-radius: 9px;
        background: var(--color-background-primary);
        color: var(--color-text-primary);
        padding: 13px 14px;
        text-align: left;
        box-shadow: 0 1px 1px rgba(15, 23, 42, 0.03);
        transition: transform 140ms ease, border-color 140ms ease, box-shadow 140ms ease, background 140ms ease;
      }
      .stimulir-choice-card:hover {
        transform: translateY(-1px);
        border-color: var(--color-accent);
        box-shadow: 0 10px 24px rgba(15, 23, 42, 0.10);
      }
      .stimulir-choice-card-primary {
        border-color: transparent;
        background: var(--color-accent);
        color: white;
        box-shadow: 0 8px 18px rgba(15, 23, 42, 0.08);
      }
      .stimulir-choice-card-primary .stimulir-choice-detail {
        color: rgba(255,255,255,0.86);
      }
      .stimulir-choice-title {
        font-size: 13px;
        font-weight: 800;
        line-height: 1.2;
      }
      .stimulir-choice-detail {
        color: var(--color-text-secondary);
        font-size: 11px;
        font-weight: 600;
        line-height: 1.35;
      }
      @media (max-width: 520px) {
        body { padding: 4px 6px; }
        .stimulir-choice-widget { padding: 6px; }
        .stimulir-choice-grid { grid-template-columns: 1fr; }
      }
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
