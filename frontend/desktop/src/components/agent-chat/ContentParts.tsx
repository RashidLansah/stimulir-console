/**
 * ContentParts — Interleaved content part renderer
 *
 * Renders an ordered list of content parts (text, reasoning, tool calls,
 * file changes, status) in the order they arrived during streaming.
 *
 * This is the DenchClaw-quality interleaved rendering pattern:
 * reasoning → text → tool call → text → file change → text.
 * Reasoning and analysis parts are hoisted to the top lane so the assistant's
 * thinking affordance stays consistent across workspaces.
 */

import React from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { cn } from '@/lib/utils';
import type { RuntimeExtAppCard } from '@/lib/api/capabilities';
import type { AnalysisPart, ContentPart, FileRefPart, ReasoningPart, StatusPart, TextPart, ToolCallPart, WidgetPart } from '@/lib/types/agent-chat';
import {
  Wrench,
  FileCode2,
  CheckCircle,
  XCircle,
  Loader2,
  ChevronDown,
  ChevronRight,
  Info,
  Sparkles,
} from 'lucide-react';
import ReactMarkdown from 'react-markdown';
import type { Components } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { normalizeMarkdownForDisplay, parseInlineContentBlocks, stripArtifactMarkupFromText, stripControlMarkupFromText } from '@/lib/artifacts/parser';
import { buildWidgetSrcDoc } from './InlineArtifactWidget';
import { ExtAppCardHost } from './ExtAppCardHost';
import type { ParsedArtifactPayload } from '@/lib/types/artifacts';
import { isChoreoSupervisorToolName, useChoreoSupervisorStatus } from './choreo-supervisor-status';

// ─── Sub-components ──────────────────────────────────────────────────

const markdownComponents: Components = {
  a({ href, children, ...props }) {
    return (
      <a
        href={href}
        target="_blank"
        rel="noopener noreferrer"
        className="text-[hsl(var(--chat-accent,27_55%_63%))] underline-offset-2 hover:underline"
        {...props}
      >
        {children}
      </a>
    );
  },
  p({ children, ...props }) {
    return (
      <p className="my-2 leading-relaxed first:mt-0 last:mb-0" {...props}>
        {children}
      </p>
    );
  },
  ul({ children, ...props }) {
    return (
      <ul className="my-2 list-disc list-outside space-y-1.5 pl-6" {...props}>
        {children}
      </ul>
    );
  },
  ol({ children, ...props }) {
    return (
      <ol className="my-2 list-decimal list-outside space-y-1.5 pl-6" {...props}>
        {children}
      </ol>
    );
  },
  li({ children, ...props }) {
    return (
      <li className="leading-relaxed" {...props}>
        {children}
      </li>
    );
  },
  table({ children, ...props }) {
    return (
      <div className="my-3 max-w-full overflow-x-auto rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))]">
        <table className="min-w-full w-max border-collapse text-sm" {...props}>
          {children}
        </table>
      </div>
    );
  },
  th({ children, ...props }) {
    return (
      <th
        className="whitespace-normal border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-accent-soft,27_40%_94%))]/60 px-3 py-2 text-left align-top font-semibold"
        {...props}
      >
        {children}
      </th>
    );
  },
  td({ children, ...props }) {
    return (
      <td
        className="whitespace-normal border border-[hsl(var(--chat-border,30_15%_90%))] px-3 py-2 align-top"
        {...props}
      >
        {children}
      </td>
    );
  },
  pre({ children, ...props }) {
    return (
      <pre
        className="my-3 max-w-full overflow-x-auto rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-bg,30_25%_98%))] p-3 text-sm"
        {...props}
      >
        {children}
      </pre>
    );
  },
  code({ className, children, ...props }) {
    const codeText = String(children ?? '');
    const isBlock = Boolean(className) || codeText.includes('\n');
    return (
      <code
        className={cn(
          'font-mono',
          isBlock
            ? 'block whitespace-pre text-[0.875em]'
            : 'rounded-md bg-[hsl(var(--chat-accent-soft,27_40%_94%))] px-1.5 py-0.5 text-[0.875em]',
          className,
        )}
        {...props}
      >
        {children}
      </code>
    );
  },
};

// Pull the most recent non-trivial line out of the streaming reasoning text,
// stripped of common markdown markers (#, **, _, > etc.) so the ticker chip
// reads as plain prose. Truncates to ~80 chars with an ellipsis.
function extractLatestReasoningLine(text: string): string {
  if (!text) return '';
  const lines = String(text).split(/\r?\n/);
  for (let i = lines.length - 1; i >= 0; i -= 1) {
    const trimmed = lines[i]?.trim();
    if (!trimmed) continue;
    const cleaned = trimmed
      .replace(/^#{1,6}\s+/, '')
      .replace(/^[-*+]\s+/, '')
      .replace(/^>\s+/, '')
      .replace(/\*\*(.*?)\*\*/g, '$1')
      .replace(/(^|\s)\*([^*\n]+?)\*(?=\s|$)/g, '$1$2')
      .replace(/(^|\s)_([^_\n]+?)_(?=\s|$)/g, '$1$2')
      .replace(/`([^`]+)`/g, '$1')
      .trim();
    if (!cleaned) continue;
    return cleaned.length > 80 ? `${cleaned.slice(0, 77)}…` : cleaned;
  }
  return '';
}

function ThoughtBlock({
  part,
  label,
  durationSeconds,
}: {
  part: ReasoningPart | AnalysisPart;
  label: 'Reasoning';
  durationSeconds?: number;
}) {
  const [expanded, setExpanded] = React.useState(false);

  if (!part.text) return null;

  // Live "reasoning ticker": while streaming, surface the most recent line
  // next to the duration so the user can see *what* is being reasoned about
  // without expanding the lane. Hidden after streaming completes so the
  // collapsed row stays clean.
  const tickerLine = part.streaming ? extractLatestReasoningLine(part.text) : '';

  return (
    <div className="my-2 rounded-lg border border-primary/15 bg-[hsl(var(--chat-accent-soft,27_40%_94%))]">
      <button
        type="button"
        onClick={() => setExpanded(!expanded)}
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-xs font-medium text-muted-foreground hover:text-foreground transition-colors"
      >
        {expanded ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
        <Sparkles className="h-3 w-3 flex-shrink-0 text-[hsl(var(--chat-accent,27_55%_63%))]" />
        <span className="flex-shrink-0">{label}</span>
        {typeof durationSeconds === 'number' && (
          <span className="flex-shrink-0 text-[11px] text-muted-foreground/70">&middot; {durationSeconds}s</span>
        )}
        {tickerLine ? (
          <span className="ml-1 flex min-w-0 flex-1 items-center gap-1 overflow-hidden text-[11px] font-normal text-muted-foreground/80">
            <span className="flex-shrink-0">&middot;</span>
            <AnimatePresence mode="wait">
              <motion.span
                key={tickerLine}
                initial={{ opacity: 0, y: 3 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -3 }}
                transition={{ duration: 0.18, ease: 'easeOut' }}
                className="truncate"
              >
                {tickerLine}
              </motion.span>
            </AnimatePresence>
          </span>
        ) : null}
        {part.streaming && <Loader2 className="h-3 w-3 flex-shrink-0 animate-spin text-primary/60" />}
      </button>
      {expanded && (
        <div className="border-t border-primary/10 px-3 py-2">
          <pre className="whitespace-pre-wrap text-xs text-muted-foreground font-mono leading-relaxed">
            {part.text}
          </pre>
        </div>
      )}
    </div>
  );
}

function ToolCallBlock({
  part,
  inlineCards,
  activeSkillName,
  onSendPrompt,
  onExtAppCardsChange,
  onOpenArtifact,
}: {
  part: ToolCallPart;
  inlineCards?: RuntimeExtAppCard[];
  activeSkillName?: string;
  onSendPrompt?: (prompt: string) => void;
  onExtAppCardsChange?: (cards: RuntimeExtAppCard[]) => void;
  onOpenArtifact?: (artifact: ParsedArtifactPayload) => void;
}) {
  const hasInlineCards = Array.isArray(inlineCards) && inlineCards.length > 0;
  const isChoreoSupervisor = isChoreoSupervisorToolName(part.name || part.toolCallId);
  const shouldAutoExpand = hasInlineCards && !isChoreoSupervisor;
  const [expanded, setExpanded] = React.useState(shouldAutoExpand);
  const runningLabel = String(activeSkillName || part.name || 'Using tool').trim();
  const displayLabel = part.status === 'running' ? `${runningLabel}...` : part.name;
  const choreoSupervisorStatus = useChoreoSupervisorStatus(
    isChoreoSupervisor ? inlineCards : undefined,
    part.status,
  );
  const effectiveStatus = isChoreoSupervisor ? choreoSupervisorStatus : part.status;
  const statusLabel =
    effectiveStatus === 'completed'
      ? 'Complete'
      : effectiveStatus === 'error'
        ? 'Error'
        : effectiveStatus === 'running'
          ? 'Running'
          : 'Pending';
  const statusDotClass =
    effectiveStatus === 'completed'
      ? 'bg-emerald-500'
      : effectiveStatus === 'error'
        ? 'bg-rose-500'
        : effectiveStatus === 'running'
          ? 'bg-amber-500 animate-pulse'
          : 'bg-muted-foreground/40';

  React.useEffect(() => {
    if (shouldAutoExpand) {
      setExpanded(true);
    }
  }, [shouldAutoExpand]);

  const statusIcon =
    effectiveStatus === 'completed' ? (
      <CheckCircle className="h-3.5 w-3.5 text-emerald-600" />
    ) : effectiveStatus === 'error' ? (
      <XCircle className="h-3.5 w-3.5 text-red-600" />
    ) : effectiveStatus === 'running' ? (
      <Loader2 className="h-3.5 w-3.5 animate-spin text-primary/60" />
    ) : (
      <Wrench className="h-3.5 w-3.5 text-muted-foreground" />
    );

  if (part.status === 'running' && !hasInlineCards) {
    return (
      <div className="my-3 rounded-2xl border border-dashed border-border bg-secondary/20 px-4 py-3 text-sm text-muted-foreground">
        <span className="inline-flex items-center gap-2">
          <Loader2 className="h-3.5 w-3.5 animate-spin text-primary/60" />
          {displayLabel}
        </span>
      </div>
    );
  }

  return (
    <div
      className={cn(
        'my-2 rounded-lg border',
        part.status === 'error' ? 'border-red-200 bg-red-50/50' : 'border-border bg-secondary/20',
      )}
    >
      <button
        type="button"
        onClick={() => setExpanded(!expanded)}
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-xs hover:bg-secondary/30 transition-colors"
      >
        {statusIcon}
        {isChoreoSupervisor ? (
          <span className="flex items-center gap-1.5 text-muted-foreground" aria-label={`Choreo status: ${statusLabel}`}>
            <span className={cn('h-2 w-2 rounded-full', statusDotClass)} />
            <span className="text-[11px]">{statusLabel}</span>
          </span>
        ) : null}
        {part.status === 'running' ? (
          <span className="font-medium text-foreground">{displayLabel}</span>
        ) : (
          <code className="font-mono font-medium text-foreground">{displayLabel}</code>
        )}
        {part.durationMs != null && (
          <span className="text-muted-foreground">({Math.round(part.durationMs)}ms)</span>
        )}
        <span className="ml-auto">
          {expanded ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
        </span>
      </button>
      {expanded && hasInlineCards ? (
        <div className="border-t border-border/60 p-2">
          <ExtAppCardHost
            cards={inlineCards!}
            onSendPrompt={onSendPrompt}
            onCardsChange={onExtAppCardsChange}
            onOpenArtifact={onOpenArtifact}
          />
        </div>
      ) : expanded ? (
        <div className="border-t border-border/60 px-3 py-2 space-y-2">
          {Object.keys(part.args || {}).length > 0 && (
            <div>
              <p className="text-[10px] uppercase text-muted-foreground font-medium mb-1">Arguments</p>
              <pre className="rounded-md bg-background px-2 py-1.5 text-[11px] font-mono text-muted-foreground overflow-x-auto">
                {JSON.stringify(part.args, null, 2)}
              </pre>
            </div>
          )}
          {part.result != null && (
            <div>
              <p className="text-[10px] uppercase text-muted-foreground font-medium mb-1">Result</p>
              <pre className="rounded-md bg-background px-2 py-1.5 text-[11px] font-mono text-muted-foreground overflow-x-auto max-h-48 overflow-y-auto">
                {typeof part.result === 'string' ? part.result : JSON.stringify(part.result, null, 2)}
              </pre>
            </div>
          )}
          {part.error && (
            <div>
              <p className="text-[10px] uppercase text-red-600 font-medium mb-1">Error</p>
              <pre className="rounded-md bg-red-50 px-2 py-1.5 text-[11px] font-mono text-red-700 overflow-x-auto">
                {part.error}
              </pre>
            </div>
          )}
        </div>
      ) : null}
    </div>
  );
}

function FileRefBlock({ part }: { part: FileRefPart }) {
  const [expanded, setExpanded] = React.useState(false);
  const actionLabel =
    part.action === 'create' ? 'Created' : part.action === 'delete' ? 'Deleted' : 'Modified';
  const actionColor =
    part.action === 'create'
      ? 'text-emerald-700 bg-emerald-50'
      : part.action === 'delete'
        ? 'text-red-700 bg-red-50'
        : 'text-blue-700 bg-blue-50';

  return (
    <div className="my-2 rounded-lg border border-border bg-secondary/20">
      <button
        type="button"
        onClick={() => setExpanded(!expanded)}
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-xs hover:bg-secondary/30 transition-colors"
      >
        <FileCode2 className="h-3.5 w-3.5 text-muted-foreground" />
        <code className="font-mono font-medium text-foreground">{part.path}</code>
        <span className={cn('rounded-md px-1.5 py-0.5 text-[10px] font-medium', actionColor)}>
          {actionLabel}
        </span>
        {part.diff && (
          <span className="ml-auto">
            {expanded ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
          </span>
        )}
      </button>
      {expanded && part.diff && (
        <div className="border-t border-border/60 px-3 py-2">
          <pre className="rounded-md bg-background px-2 py-1.5 text-[11px] font-mono text-muted-foreground overflow-x-auto max-h-64 overflow-y-auto">
            {part.diff}
          </pre>
        </div>
      )}
    </div>
  );
}

function StatusBlock({ part }: { part: StatusPart }) {
  const phaseLabel = String(part.phase || '').trim();
  const phaseTone =
    phaseLabel === 'completed'
      ? 'bg-emerald-100 text-emerald-700'
      : phaseLabel === 'failed'
        ? 'bg-rose-100 text-rose-700'
        : phaseLabel === 'queued'
          ? 'bg-sky-100 text-sky-700'
          : phaseLabel === 'leased'
            ? 'bg-indigo-100 text-indigo-700'
            : phaseLabel === 'partial_result'
              ? 'bg-violet-100 text-violet-700'
              : phaseLabel === 'synthesizing'
                ? 'bg-amber-100 text-amber-700'
                : 'bg-secondary text-muted-foreground';
  return (
    <div className="my-1.5 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
      <Info className="h-3 w-3" />
      <span className="font-medium">{part.label}</span>
      {phaseLabel ? (
        <span className={cn('rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide', phaseTone)}>
          {phaseLabel.replace(/_/g, ' ')}
        </span>
      ) : null}
      {part.workerType ? <span>· {part.workerType}</span> : null}
      {part.detail && <span>— {part.detail}</span>}
    </div>
  );
}

function InlineHtmlWidgetFrame({
  html,
  widgetKey,
  onSendPrompt,
}: {
  html: string;
  widgetKey: string;
  onSendPrompt?: (prompt: string) => void;
}) {
  const widgetId = `content-parts-widget-${widgetKey}`;
  const [height, setHeight] = React.useState(0);
  const srcDoc = React.useMemo(
    () => buildWidgetSrcDoc(html, 'Interactive widget', widgetId),
    [html, widgetId]
  );

  React.useEffect(() => {
    const handleMessage = (event: MessageEvent) => {
      const data = event.data || {};
      if (data.widgetId !== widgetId) return;
      if (data.type === 'stimulir.widget.resize') {
        const nextHeight = Number(data.height || 0);
        if (Number.isFinite(nextHeight) && nextHeight > 20) {
          setHeight(Math.min(nextHeight + 4, 2000));
        }
      }
      if (data.type === 'stimulir.widget.prompt' && typeof data.text === 'string' && data.text.trim()) {
        onSendPrompt?.(data.text.trim());
      }
    };

    window.addEventListener('message', handleMessage);
    return () => window.removeEventListener('message', handleMessage);
  }, [onSendPrompt, widgetId]);

  return (
    <div className="my-3 overflow-hidden rounded-2xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] shadow-[var(--chat-shadow-sm)]">
      <iframe
        title="Interactive widget"
        srcDoc={srcDoc}
        sandbox="allow-scripts"
        className="block w-full border-0 bg-transparent"
        style={{ height }}
      />
    </div>
  );
}

function TextBlock({
  part,
  partIndex,
  widgetLoadingLabel,
  onSendPrompt,
  preserveTextFormatting,
}: {
  part: TextPart;
  partIndex: number;
  widgetLoadingLabel: string;
  onSendPrompt?: (prompt: string) => void;
  preserveTextFormatting?: boolean;
}) {
  const sanitizedText = React.useMemo(
    () => stripControlMarkupFromText(stripArtifactMarkupFromText(part.text)),
    [part.text],
  );
  const blocks = React.useMemo(
    () => parseInlineContentBlocks(sanitizedText, Boolean(part.streaming)),
    [part.streaming, sanitizedText]
  );

  if (!blocks.length) {
    return null;
  }

  return (
    <div className="space-y-2">
      {blocks.map((block, blockIndex) => {
        const key = `text-part-${partIndex}-${blockIndex}`;
        if (block.kind === 'html_widget') {
          return (
            <InlineHtmlWidgetFrame
              key={key}
              html={block.html}
              widgetKey={key}
              onSendPrompt={onSendPrompt}
            />
          );
        }
        if (block.kind === 'html_widget_loading') {
          return (
            <div
              key={key}
              className="my-3 rounded-2xl border border-dashed border-border bg-secondary/20 px-4 py-3 text-sm text-muted-foreground"
            >
              {widgetLoadingLabel}
            </div>
          );
        }
        if (preserveTextFormatting) {
          return (
            <div key={key} className="min-w-0 whitespace-pre-wrap break-words text-sm leading-relaxed text-foreground">
              {block.content}
            </div>
          );
        }
        return (
          <div key={key} className="chat-prose prose-sm min-w-0 max-w-none break-words">
            <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>
              {normalizeMarkdownForDisplay(block.content)}
            </ReactMarkdown>
          </div>
        );
      })}
    </div>
  );
}

function WidgetBlock({
  part,
  partIndex,
  widgetLoadingLabel,
  onSendPrompt,
}: {
  part: WidgetPart;
  partIndex: number;
  widgetLoadingLabel: string;
  onSendPrompt?: (prompt: string) => void;
}) {
  if (!part.html.trim()) {
    if (!part.streaming) return null;
    return (
      <div className="my-3 rounded-2xl border border-dashed border-border bg-secondary/20 px-4 py-3 text-sm text-muted-foreground">
        {widgetLoadingLabel}
      </div>
    );
  }

  return (
    <InlineHtmlWidgetFrame
      html={part.html}
      widgetKey={part.widgetId || `widget-part-${partIndex}`}
      onSendPrompt={onSendPrompt}
    />
  );
}

// ─── Main Component ──────────────────────────────────────────────────

interface ContentPartsProps {
  parts: ContentPart[];
  className?: string;
  activeSkillName?: string;
  onSendPrompt?: (prompt: string) => void;
  extAppCards?: RuntimeExtAppCard[];
  onExtAppCardsChange?: (cards: RuntimeExtAppCard[]) => void;
  onOpenArtifact?: (artifact: ParsedArtifactPayload) => void;
  reasoningDurationSeconds?: number;
  preserveTextFormatting?: boolean;
}

function resolveToolInvocationId(part: ToolCallPart): string {
  if (part.result && typeof part.result === 'object') {
    const resultRecord = part.result as Record<string, unknown>;
    const directInvocationId = String(
      resultRecord._invocationId || resultRecord.invocationId || '',
    ).trim();
    if (directInvocationId) return directInvocationId;
  }
  const toolCallId = String(part.toolCallId || '').trim();
  const separatorIndex = toolCallId.lastIndexOf(':');
  if (separatorIndex > 0 && separatorIndex < toolCallId.length - 1) {
    return toolCallId.slice(separatorIndex + 1).trim();
  }
  return toolCallId;
}

function inlineCardsFromToolResult(result: unknown, invocationId: string): RuntimeExtAppCard[] {
  if (!result || typeof result !== 'object') return [];
  const record = result as Record<string, unknown>;
  const rawCards = Array.isArray(record._extAppCards)
    ? record._extAppCards
    : Array.isArray(record.cards)
      ? record.cards
      : [];
  return rawCards
    .filter((card): card is Record<string, unknown> => Boolean(card && typeof card === 'object'))
    .map((card) => ({
      ...card,
      invocationId: String(card.invocationId || invocationId).trim() || invocationId,
    } as RuntimeExtAppCard));
}

export function ContentParts({
  parts,
  className,
  activeSkillName,
  onSendPrompt,
  extAppCards = [],
  onExtAppCardsChange,
  onOpenArtifact,
  reasoningDurationSeconds,
  preserveTextFormatting,
}: ContentPartsProps) {
  const orderedParts = React.useMemo(
    () => {
      const indexedParts = (parts || []).map((part, index) => ({ part, index }));
      const reasoningParts = indexedParts.filter(
        ({ part }) => part.type === 'reasoning' || part.type === 'analysis',
      );
      const nonReasoningParts = indexedParts.filter(
        ({ part }) => part.type !== 'reasoning' && part.type !== 'analysis',
      );
      return [...reasoningParts, ...nonReasoningParts];
    },
    [parts],
  );
  if (orderedParts.length === 0) return null;
  const skillName = String(activeSkillName || '').trim();
  const widgetLoadingLabel = skillName ? `Preparing ${skillName} widget...` : 'Preparing widget...';

  return (
    <div className={cn('space-y-0', className)}>
      {orderedParts.map(({ part, index }) => {
        const key = `part-${index}-${part.type}`;
        switch (part.type) {
          case 'text':
            return (
              <TextBlock
                key={key}
                part={part}
                partIndex={index}
                widgetLoadingLabel={widgetLoadingLabel}
                onSendPrompt={onSendPrompt}
                preserveTextFormatting={preserveTextFormatting}
              />
            );
          case 'widget':
            return (
              <WidgetBlock
                key={key}
                part={part}
                partIndex={index}
                widgetLoadingLabel={widgetLoadingLabel}
                onSendPrompt={onSendPrompt}
              />
            );
          case 'reasoning':
            return (
              <ThoughtBlock
                key={key}
                part={part}
                label="Reasoning"
                durationSeconds={reasoningDurationSeconds}
              />
            );
          case 'analysis':
            return (
              <ThoughtBlock
                key={key}
                part={part}
                label="Reasoning"
                durationSeconds={reasoningDurationSeconds}
              />
            );
          case 'tool_call': {
            const invocationId = resolveToolInvocationId(part);
            const externalCards = invocationId
              ? extAppCards.filter(
                  (card) =>
                    card.invocationId === invocationId ||
                    String(part.toolCallId || '').includes(card.invocationId),
                )
              : [];
            const inlineCards = externalCards.length > 0
              ? externalCards
              : inlineCardsFromToolResult(part.result, invocationId);
            return (
              <ToolCallBlock
                key={key}
                part={part}
                inlineCards={inlineCards.length > 0 ? inlineCards : undefined}
                activeSkillName={skillName}
                onSendPrompt={onSendPrompt}
                onExtAppCardsChange={onExtAppCardsChange}
                onOpenArtifact={onOpenArtifact}
              />
            );
          }
          case 'file_ref':
            return <FileRefBlock key={key} part={part} />;
          case 'status':
            return <StatusBlock key={key} part={part} />;
          default:
            return null;
        }
      })}
    </div>
  );
}
