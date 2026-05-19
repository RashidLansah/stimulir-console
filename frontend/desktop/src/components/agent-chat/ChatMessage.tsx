/**
 * ChatMessage Component
 * Renders a single chat message with support for streaming, tool calls, and attachments
 */

import React, { useEffect, useMemo, useState, memo } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { ContentParts } from './ContentParts';
import { cn } from '@/lib/utils';
import {
  Copy,
  Check,
  RefreshCw,
  AlertCircle,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Wrench,
  Paperclip,
  ExternalLink,
  Clock,
  Eye,
  EyeOff,
  Code,
  FileCode2,
  Database,
  Pencil,
  Send,
  Sparkles,
  X,
} from 'lucide-react';
import type { ChatMessage as ChatMessageType, ChatStreamEvent, ToolCall, ChatAttachment } from '@/lib/types/agent-chat';
import { ThinkingBlock } from './ThinkingBlock';
import { ExtAppCardHost } from './ExtAppCardHost';
import {
  isInlineWidgetArtifactPayload,
  normalizeMarkdownForDisplay,
  parseArtifactsFromText,
  parseInlineContentBlocks,
  stripArtifactMarkupFromText,
  stripControlMarkupFromText,
} from '@/lib/artifacts/parser';
import type { ParsedArtifactPayload } from '@/lib/types/artifacts';
import { StimulirLogo } from '@/components/brand/StimulirLogo';
import { coalesceFinanceParsedArtifacts } from '@/lib/types/finance-artifacts';
import { buildWidgetSrcDoc } from './InlineArtifactWidget';
import type { RuntimeExtAppCard } from '@/lib/api/capabilities';
import { normalizeMessageContentParts } from '@/lib/agent-chat/transcript-parts';
import { isChoreoSupervisorToolName, useChoreoSupervisorStatus } from './choreo-supervisor-status';

type SyntaxHighlighterModule = {
  SyntaxHighlighter: typeof import('react-syntax-highlighter/dist/esm/prism-light')['default'];
  style: { [key: string]: React.CSSProperties };
};

let syntaxHighlighterModulePromise: Promise<SyntaxHighlighterModule> | null = null;

const SYNTAX_LANGUAGE_ALIASES: Record<string, string> = {
  bash: 'bash',
  sh: 'bash',
  shell: 'bash',
  zsh: 'bash',
  js: 'javascript',
  javascript: 'javascript',
  jsx: 'jsx',
  ts: 'typescript',
  typescript: 'typescript',
  tsx: 'tsx',
  py: 'python',
  python: 'python',
  json: 'json',
  sql: 'sql',
  md: 'markdown',
  markdown: 'markdown',
  yml: 'yaml',
  yaml: 'yaml',
  html: 'markup',
  xml: 'markup',
  svg: 'markup',
  css: 'css',
  diff: 'diff',
};

function normalizeSyntaxLanguage(language: string): string {
  const normalized = String(language || '').trim().toLowerCase();
  if (!normalized) return 'text';
  return SYNTAX_LANGUAGE_ALIASES[normalized] || normalized;
}

function loadSyntaxHighlighterModule(): Promise<SyntaxHighlighterModule> {
  if (!syntaxHighlighterModulePromise) {
    syntaxHighlighterModulePromise = Promise.all([
      import('react-syntax-highlighter/dist/esm/prism-light'),
      import('react-syntax-highlighter/dist/esm/styles/prism'),
      import('react-syntax-highlighter/dist/esm/languages/prism/bash'),
      import('react-syntax-highlighter/dist/esm/languages/prism/css'),
      import('react-syntax-highlighter/dist/esm/languages/prism/diff'),
      import('react-syntax-highlighter/dist/esm/languages/prism/javascript'),
      import('react-syntax-highlighter/dist/esm/languages/prism/jsx'),
      import('react-syntax-highlighter/dist/esm/languages/prism/json'),
      import('react-syntax-highlighter/dist/esm/languages/prism/markdown'),
      import('react-syntax-highlighter/dist/esm/languages/prism/markup'),
      import('react-syntax-highlighter/dist/esm/languages/prism/python'),
      import('react-syntax-highlighter/dist/esm/languages/prism/sql'),
      import('react-syntax-highlighter/dist/esm/languages/prism/tsx'),
      import('react-syntax-highlighter/dist/esm/languages/prism/typescript'),
      import('react-syntax-highlighter/dist/esm/languages/prism/yaml'),
    ]).then(
      ([
        syntaxModule,
        styleModule,
        bashLanguage,
        cssLanguage,
        diffLanguage,
        javascriptLanguage,
        jsxLanguage,
        jsonLanguage,
        markdownLanguage,
        markupLanguage,
        pythonLanguage,
        sqlLanguage,
        tsxLanguage,
        typescriptLanguage,
        yamlLanguage,
      ]) => {
        const SyntaxHighlighter = syntaxModule.default;
        SyntaxHighlighter.registerLanguage('bash', bashLanguage.default);
        SyntaxHighlighter.registerLanguage('css', cssLanguage.default);
        SyntaxHighlighter.registerLanguage('diff', diffLanguage.default);
        SyntaxHighlighter.registerLanguage('javascript', javascriptLanguage.default);
        SyntaxHighlighter.registerLanguage('jsx', jsxLanguage.default);
        SyntaxHighlighter.registerLanguage('json', jsonLanguage.default);
        SyntaxHighlighter.registerLanguage('markdown', markdownLanguage.default);
        SyntaxHighlighter.registerLanguage('markup', markupLanguage.default);
        SyntaxHighlighter.registerLanguage('python', pythonLanguage.default);
        SyntaxHighlighter.registerLanguage('sql', sqlLanguage.default);
        SyntaxHighlighter.registerLanguage('tsx', tsxLanguage.default);
        SyntaxHighlighter.registerLanguage('typescript', typescriptLanguage.default);
        SyntaxHighlighter.registerLanguage('yaml', yamlLanguage.default);
        return {
          SyntaxHighlighter,
          style: styleModule.oneLight as { [key: string]: React.CSSProperties },
        };
      }
    );
  }
  return syntaxHighlighterModulePromise;
}

function formatSkillPreparationLabel(skillName: string): string {
  const label = String(skillName || '').trim();
  return label ? `Preparing ${label} widget...` : 'Preparing widget...';
}

function isReasoningLikeActivity(label: string): boolean {
  return /\b(reasoning|analysis|analyzing|analysing)\b/i.test(label);
}

function isLiveStreamEvent(event: ChatStreamEvent): boolean {
  const status = String(event.status || 'active').toLowerCase();
  return status !== 'complete';
}

function streamEventPriority(event: ChatStreamEvent): number {
  const status = String(event.status || '').toLowerCase();
  const label = String(event.label || '').toLowerCase();
  const statusBoost = status === 'error' || status === 'blocked' ? 1000 : 0;
  if (event.kind === 'artifact') return statusBoost + 120;
  if (event.kind === 'tool') return statusBoost + 110;
  if (event.kind === 'input') return statusBoost + 105;
  if (event.kind === 'status') return statusBoost + 95;
  if (event.kind === 'runtime') return statusBoost + 85;
  if (event.kind === 'phase') {
    if (label.includes('writing') || label.includes('finalizing') || label.includes('artifact')) {
      return statusBoost + 100;
    }
    return statusBoost + 45;
  }
  if (event.kind === 'skill') return statusBoost + 75;
  return statusBoost + 50;
}

function eventTimestampMs(event: ChatStreamEvent): number {
  const raw = event.updatedAt || event.startedAt || event.completedAt || '';
  const ms = Date.parse(raw);
  return Number.isFinite(ms) ? ms : 0;
}

function pickVisibleStreamEvent(
  events: ChatStreamEvent[] | undefined,
  hasReasoningLane: boolean,
): ChatStreamEvent | null {
  const candidates = (events || [])
    .filter((event) => String(event.label || '').trim().length > 0)
    .filter(isLiveStreamEvent)
    .filter((event) => !(hasReasoningLane && event.kind === 'phase' && isReasoningLikeActivity(event.label)));

  if (candidates.length === 0) return null;

  return [...candidates].sort((a, b) => {
    const priorityDelta = streamEventPriority(b) - streamEventPriority(a);
    if (priorityDelta !== 0) return priorityDelta;
    return eventTimestampMs(b) - eventTimestampMs(a);
  })[0];
}

async function writeTextToClipboard(text: string): Promise<void> {
  if (typeof window !== 'undefined' && window.electron?.writeClipboardText) {
    await window.electron.writeClipboardText(text);
    return;
  }
  if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }
  throw new Error('Clipboard is unavailable in this environment.');
}

interface ChatMessageProps {
  message: ChatMessageType;
  isStreaming?: boolean;
  showAvatar?: boolean;
  userInitials?: string;
  assistantAvatar?: 'logo' | 'S';
  onRetry?: () => void;
  onCopy?: () => void;
  showBrowserView?: boolean;
  /** Ext-app cards to render inline within tool call blocks */
  extAppCards?: import('@/lib/api/capabilities').RuntimeExtAppCard[];
  onToggleBrowserView?: () => void;
  isBrowserMode?: boolean;
  onOpenArtifact?: (artifact: ParsedArtifactPayload) => void;
  onSendPrompt?: (prompt: string) => void;
  onExtAppCardsChange?: (cards: RuntimeExtAppCard[]) => void;
  onEditMessage?: (messageId: string, content: string) => void | Promise<void>;
  onRegenerateMessage?: (messageId: string) => void | Promise<void>;
  onSelectMessageVersion?: (messageId: string) => void | Promise<void>;
}

export function ChatMessage({
  message,
  isStreaming = false,
  showAvatar = true,
  userInitials,
  assistantAvatar = 'logo',
  onRetry,
  onCopy,
  showBrowserView,
  onToggleBrowserView,
  isBrowserMode = false,
  onOpenArtifact,
  onSendPrompt,
  onExtAppCardsChange,
  onEditMessage,
  onRegenerateMessage,
  onSelectMessageVersion,
  extAppCards = [],
}: ChatMessageProps) {
  const [copied, setCopied] = useState(false);
  const [isUserContentExpanded, setIsUserContentExpanded] = useState(false);
  const [isEditing, setIsEditing] = useState(false);
  const [draftContent, setDraftContent] = useState(() => message.content || '');
  const toolHasCards = (tool: ToolCall): boolean => {
    if (!tool.output || typeof tool.output !== 'object') return false;
    const out = tool.output as Record<string, any>;
    return Array.isArray(out._extAppCards) || Array.isArray(out.cards);
  };
  const resolveToolInvocationId = (tool: ToolCall): string => {
    if (tool.output && typeof tool.output === 'object') {
      const out = tool.output as Record<string, any>;
      const directInvocationId = String(out._invocationId || out.invocationId || '').trim();
      if (directInvocationId) return directInvocationId;
    }
    const toolId = String(tool.id || '').trim();
    const separatorIndex = toolId.lastIndexOf(':');
    if (separatorIndex > 0 && separatorIndex < toolId.length - 1) {
      return toolId.slice(separatorIndex + 1).trim();
    }
    return toolId;
  };
  const inlineCardsFromToolOutput = (output: unknown, invocationId: string): RuntimeExtAppCard[] => {
    if (!output || typeof output !== 'object') return [];
    const record = output as Record<string, unknown>;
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
  };
  const getToolCards = (tool: ToolCall): RuntimeExtAppCard[] => {
    const invocationId = resolveToolInvocationId(tool);
    if (!invocationId) return [];
    const externalCards = extAppCards.filter(
      (card) => card.invocationId === invocationId || String(tool.id || '').includes(card.invocationId),
    );
    return externalCards.length > 0 ? externalCards : inlineCardsFromToolOutput(tool.output, invocationId);
  };
  // Auto-expand tool calls that have ext-app cards
  const [expandedTools, setExpandedTools] = useState<Set<string>>(() => {
    const initial = new Set<string>();
    for (const tool of message.toolCalls || []) {
      if (!isChoreoSupervisorToolName(tool.name) && (toolHasCards(tool) || (extAppCards.length > 0))) {
        initial.add(tool.id);
      }
    }
    return initial;
  });
  const [nowMs, setNowMs] = useState<number>(() => Date.now());

  const isUser = message.role === 'user';
  const isAssistant = message.role === 'assistant';
  const isError = message.status === 'error';
  const userAvatarText = (userInitials || 'U').trim().slice(0, 2).toUpperCase() || 'U';
  const activityLabel = String(message.activity || '').trim();
  const skillLabel = String(message.skillName || '').trim();
  const widgetLoadingLabel = formatSkillPreparationLabel(skillLabel);
  const runtimeLabel = String(message.runtimeLabel || '').trim();
  const runtimeBadgeClassName = (() => {
    const lane = String(message.runtimeLane || '').trim().toLowerCase();
    if (lane === 'code-runtime') {
      return 'border-emerald-200 bg-emerald-50 text-emerald-700';
    }
    if (lane === 'sandbox') {
      return 'border-sky-200 bg-sky-50 text-sky-700';
    }
    return 'border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] text-[hsl(var(--chat-muted,30_10%_55%))]';
  })();
  const inlineArtifacts = useMemo(() => {
    if (!isAssistant) return [];
    const parsed = coalesceFinanceParsedArtifacts(parseArtifactsFromText(message.content || ''));
    const nonWidgetArtifacts = parsed.filter((artifact) => !isInlineWidgetArtifactPayload(artifact));
    const artifactStreamingNow = isStreaming && /artifact/i.test(String(message.activity || ''));
    const visible = nonWidgetArtifacts.filter((artifact) => {
      const content = String(artifact.content || '').trim();
      const identifier = String(artifact.identifier || artifact.id || '').trim().toLowerCase();
      const title = String(artifact.title || '').trim().toLowerCase();
      if (content.length > 0) return true;
      if (artifactStreamingNow) return true;
      // Suppress transient/placeholder shells while artifact content is still streaming.
      if (identifier === 'generated-artifact' || title === '' || title === 'generated artifact') return false;
      return false;
    });
    if (visible.length > 0 || !artifactStreamingNow) return visible;
    // Fallback card for artifact streams that start before artifact markup is emitted.
    return [{ identifier: 'generated-artifact', title: 'Generated artifact', type: 'text/markdown', content: '' }];
  }, [isAssistant, isStreaming, message.activity, message.content]);
  const getInlineArtifactTypeLabel = (artifact: ParsedArtifactPayload): string | null => {
    const type = String(artifact.type || '').trim();
    if (!type) return null;
    const content = String(artifact.content || '').trim();
    if (isStreaming && !content) return null;
    return type;
  };
  const rawContent = message.content === 'undefined' || message.content === 'null' ? '' : (message.content || '');
  const visibleContent = isAssistant ? stripControlMarkupFromText(stripArtifactMarkupFromText(rawContent)) : rawContent;
  const userContentLineCount = useMemo(() => String(rawContent || '').split(/\r\n|\r|\n/).length, [rawContent]);
  const shouldCollapseUserContent =
    isUser &&
    !isStreaming &&
    Boolean(String(rawContent || '').trim()) &&
    (String(rawContent || '').length > 520 || userContentLineCount > 8);
  const userContentCollapsed = shouldCollapseUserContent && !isUserContentExpanded;
  const normalizedContentParts = useMemo(() => normalizeMessageContentParts(message), [message]);
  const hasInterleavedToolCalls = Boolean(
    normalizedContentParts.some((part) => part.type === 'tool_call')
  );

  // ── Typed chunks (new StreamChunker path) ──────────────────────────
  // When the backend emits chunk_start/chunk_end events, message.chunks
  // is populated with typed prose/html_widget blocks. Render directly
  // from chunks — no HTML parsing needed.
  const hasTypedChunks = isAssistant && (message.chunks?.length ?? 0) > 0;

  // ── Legacy parser fallback (old messages without chunks) ───────────
  const rawForInlineParse = useMemo(() => {
    if (!isAssistant || hasTypedChunks) return '';
    return (message.content || '')
      .replace(/<\/?antArtifact[^>]*>/gi, '')
      .replace(/(?<![<])antArtifact[^>]*>/gi, '')
      .trim();
  }, [isAssistant, hasTypedChunks, message.content]);
  const inlineBlocks = useMemo(
    () => (isAssistant && rawForInlineParse ? parseInlineContentBlocks(rawForInlineParse, isStreaming) : []),
    [isAssistant, rawForInlineParse, isStreaming],
  );
  const hasInlineWidgets = hasTypedChunks || inlineBlocks.some((b) => b.kind === 'html_widget' || b.kind === 'html_widget_loading');
  const isArtifactStreaming = isAssistant && isStreaming && /<antArtifact\b/i.test(message.content || '');
  const artifactOnlyNotice =
    isAssistant && !isStreaming && !visibleContent?.trim() && inlineArtifacts.length > 0
      ? `Artifact ready. Open from the card below.`
      : '';
  const parseIsoMs = (value?: string): number | null => {
    if (!value) return null;
    const ms = Date.parse(value);
    return Number.isFinite(ms) ? ms : null;
  };

  const activityElapsedSeconds = useMemo(() => {
    const startMs = parseIsoMs(message.activityStartedAt);
    if (startMs === null) return null;
    return Math.max(0, Math.floor((nowMs - startMs) / 1000));
  }, [message.activityStartedAt, nowMs]);

  const thinkingElapsedSeconds = useMemo(() => {
    const startMs = parseIsoMs(message.thinkingStartedAt);
    if (startMs === null) return null;
    return Math.max(0, Math.floor((nowMs - startMs) / 1000));
  }, [message.thinkingStartedAt, nowMs]);

  useEffect(() => {
    setIsUserContentExpanded(false);
    setDraftContent(message.content || '');
    setIsEditing(false);
  }, [message.id, rawContent]);

  const visibleReasoningDurationSeconds = useMemo(() => {
    if (isStreaming) {
      return thinkingElapsedSeconds ?? undefined;
    }
    if (typeof message.thinkingDurationMs === 'number' && Number.isFinite(message.thinkingDurationMs)) {
      return Math.max(0, Math.floor(message.thinkingDurationMs / 1000));
    }
    return undefined;
  }, [isStreaming, message.thinkingDurationMs, thinkingElapsedSeconds]);

  useEffect(() => {
    if (!isStreaming) return;
    const hasLiveStreamEventLatency = Boolean(
      (message.streamEvents || []).some((event) => event.startedAt || event.updatedAt)
    );
    const hasLiveLatency = Boolean(message.activityStartedAt || message.thinkingStartedAt || hasLiveStreamEventLatency);
    if (!hasLiveLatency) return;
    const id = window.setInterval(() => setNowMs(Date.now()), 500);
    return () => window.clearInterval(id);
  }, [isStreaming, message.activityStartedAt, message.thinkingStartedAt, message.streamEvents]);

  const hasBrowserSteps = Boolean(message.browserSteps && message.browserSteps.length > 0);
  const hasVisibleReasoningParts = normalizedContentParts.some(
    (part) =>
      (part.type === 'reasoning' || part.type === 'analysis') &&
      String(part.text || '').trim().length > 0
  );
  const hasThinkingContent = Boolean(message.thinking && message.thinking.trim().length > 0);
  const hasThinkingBlock =
    hasThinkingContent ||
    hasBrowserSteps ||
    typeof message.thinkingDurationMs === 'number' ||
    Boolean(message.thinkingStartedAt);
  const shouldRenderThinkingBlock = hasBrowserSteps || (!hasVisibleReasoningParts && hasThinkingBlock);
  const hasReasoningLane = hasVisibleReasoningParts || shouldRenderThinkingBlock;
  const visibleStreamEvent = pickVisibleStreamEvent(message.streamEvents, hasReasoningLane);
  const structuredActivityLabel = String(visibleStreamEvent?.label || '').trim();
  const isReasoningActivity = isReasoningLikeActivity(activityLabel);
  const shouldSuppressReasoningActivity = hasReasoningLane && isReasoningActivity && !skillLabel && !structuredActivityLabel;
  const visibleActivityLabel =
    structuredActivityLabel ||
    (hasReasoningLane && isReasoningActivity && skillLabel
      ? skillLabel
      : activityLabel);
  const visibleActivityElapsedSeconds = useMemo(() => {
    const startMs = parseIsoMs(visibleStreamEvent?.startedAt || message.activityStartedAt);
    if (startMs === null) return activityElapsedSeconds;
    return Math.max(0, Math.floor((nowMs - startMs) / 1000));
  }, [activityElapsedSeconds, message.activityStartedAt, nowMs, visibleStreamEvent?.startedAt]);
  const activityIcon = (() => {
    const normalized = visibleActivityLabel.toLowerCase();
    if (!normalized) return null;
    if (visibleStreamEvent?.kind === 'artifact' || normalized.includes('artifact')) return FileCode2;
    if (visibleStreamEvent?.kind === 'tool' || normalized.includes('tool')) return Wrench;
    if (normalized.includes('analyz') || normalized.includes('retriev') || normalized.includes('validat')) return Database;
    return Sparkles;
  })();
  // The `isStreaming` prop is a single global flag — it flips to true whenever
  // ANY turn is active, including a newer turn that started after this message
  // finished. Gate on the message's own status so completed messages don't
  // keep showing activity chips (e.g. lingering "finalizing... 4s") when the
  // next queued turn kicks off.
  const shouldRenderActivityRow =
    isAssistant &&
    isStreaming &&
    visibleActivityLabel &&
    activityIcon &&
    !shouldSuppressReasoningActivity;
  const shouldRenderLongRunningHandoffHint =
    shouldRenderActivityRow &&
    typeof visibleActivityElapsedSeconds === 'number' &&
    visibleActivityElapsedSeconds >= 30 &&
    extAppCards.length === 0 &&
    !hasInterleavedToolCalls &&
    inlineArtifacts.length === 0;
  const handleCopy = async () => {
    try {
      await writeTextToClipboard(message.content || '');
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
      onCopy?.();
    } catch (error) {
      console.error('Failed to copy chat message:', error);
    }
  };
  const siblingIds = Array.isArray(message.siblingMessageIds) ? message.siblingMessageIds : [];
  const versionCount = Number(message.versionCount || siblingIds.length || 0);
  const selectedVersionIndex = Math.max(1, Number(message.selectedVersionIndex || message.versionIndex || 1));
  const canShowVersionSwitcher = versionCount > 1 && siblingIds.length === versionCount && Boolean(onSelectMessageVersion);
  const selectSiblingVersion = (direction: -1 | 1) => {
    if (!canShowVersionSwitcher) return;
    const currentIndex = Math.max(0, selectedVersionIndex - 1);
    const nextIndex = Math.min(siblingIds.length - 1, Math.max(0, currentIndex + direction));
    const targetId = siblingIds[nextIndex];
    if (!targetId || targetId === message.id) return;
    void onSelectMessageVersion?.(targetId);
  };
  const submitEdit = () => {
    const next = draftContent.trim();
    if (!next || next === String(message.content || '').trim()) {
      setIsEditing(false);
      return;
    }
    void onEditMessage?.(message.id, next);
    setIsEditing(false);
  };

  const toggleToolExpanded = (toolId: string) => {
    setExpandedTools(prev => {
      const next = new Set(prev);
      if (next.has(toolId)) {
        next.delete(toolId);
      } else {
        next.add(toolId);
      }
      return next;
    });
  };

  return (
    <div
      className={cn(
        "group relative px-6 py-6 transition-colors",
        isUser
          ? "bg-[hsl(var(--chat-bg-user,0_0%_100%))]"
          : "bg-[hsl(var(--chat-bg-assistant,30_20%_96%))]",
        isError && "bg-red-50/50"
      )}
    >
      <div className="mx-auto flex max-w-3xl gap-4">
        {/* Avatar */}
        {showAvatar && (
          <div className="flex-shrink-0 pt-0.5">
            <div
              className={cn(
                "flex h-7 w-7 items-center justify-center rounded-lg text-[11px] font-semibold overflow-hidden",
                isUser
                  ? "bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))]"
                  : isError
                  ? "bg-red-100 text-red-600"
                  : "bg-[hsl(var(--chat-surface,0_0%_100%))] text-foreground ring-1 ring-[hsl(var(--chat-border,0_0%_90%))]"
              )}
            >
              {isUser ? (
                userAvatarText
              ) : assistantAvatar === 'logo' ? (
                <StimulirLogo size={18} />
              ) : (
                'S'
              )}
            </div>
          </div>
        )}

        {/* Content */}
        <div className="flex-1 min-w-0 space-y-2">
          {/* Header */}
          <div className="flex items-baseline gap-2">
            <span className="text-[13px] font-semibold tracking-tight text-foreground">
              {isUser ? 'You' : 'Stimulir'}
            </span>
            <span className="text-[11px] font-medium text-[hsl(var(--chat-muted,30_10%_55%))]/60">
              {new Date(message.createdAt).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
            </span>
            {isAssistant && runtimeLabel && (
              <span className={cn('rounded-full border px-2 py-0.5 text-[10px] font-medium', runtimeBadgeClassName)}>
                {runtimeLabel}
              </span>
            )}
            {/* Browser View Toggle */}
            {isBrowserMode && onToggleBrowserView && (
              <button
                onClick={onToggleBrowserView}
                className="flex items-center gap-1 px-2 py-0.5 text-xs text-[hsl(var(--chat-muted,30_10%_55%))] hover:text-foreground hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] rounded-lg transition-colors"
                title={showBrowserView ? "Hide browser view" : "Show browser view"}
              >
                {showBrowserView ? (
                  <>
                    <EyeOff className="w-3 h-3" />
                    <span className="hidden sm:inline">Hide</span>
                  </>
                ) : (
                  <>
                    <Eye className="w-3 h-3" />
                    <span className="hidden sm:inline">Watch</span>
                  </>
                )}
              </button>
            )}
            {isError && (
              <span className="flex items-center gap-1 text-xs text-red-500">
                <AlertCircle className="w-3 h-3" />
                Error
              </span>
            )}
          </div>

          {/* Attachments */}
          {message.attachments && message.attachments.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {message.attachments.map((attachment) => (
                <AttachmentBadge key={attachment.id} attachment={attachment} />
              ))}
            </div>
          )}

          {shouldRenderThinkingBlock && (
            <ThinkingBlock
              thinking={message.thinking}
              thinkingDurationMs={message.thinkingDurationMs}
              liveDurationSeconds={isStreaming ? (thinkingElapsedSeconds ?? undefined) : undefined}
              steps={message.browserSteps}
              traceId={message.traceId}
              isExecuting={isStreaming}
            />
          )}

          <div
            className={cn(
              'relative',
              userContentCollapsed && 'max-h-32 overflow-hidden rounded-b-lg'
            )}
          >
            {/* Message content — interleaved text + inline HTML widgets */}
            {isUser && isEditing ? (
              <div className="space-y-2 rounded-2xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] p-3 shadow-[var(--chat-shadow-sm)]">
                <textarea
                  value={draftContent}
                  onChange={(event) => setDraftContent(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) {
                      event.preventDefault();
                      submitEdit();
                    }
                    if (event.key === 'Escape') {
                      event.preventDefault();
                      setIsEditing(false);
                      setDraftContent(message.content || '');
                    }
                  }}
                  className="min-h-28 w-full resize-y rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-bg,30_25%_98%))] px-3 py-2 text-sm leading-6 text-foreground outline-none focus:border-[hsl(var(--chat-accent,27_55%_63%))]"
                  autoFocus
                />
                <div className="flex items-center justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      setIsEditing(false);
                      setDraftContent(message.content || '');
                    }}
                    className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium text-[hsl(var(--chat-muted,30_10%_55%))] hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] hover:text-foreground"
                  >
                    <X className="h-3.5 w-3.5" />
                    Cancel
                  </button>
                  <button
                    type="button"
                    onClick={submitEdit}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-[hsl(var(--chat-accent,27_55%_63%))] px-2.5 py-1.5 text-xs font-semibold text-white hover:opacity-90"
                  >
                    <Send className="h-3.5 w-3.5" />
                    Send edit
                  </button>
                </div>
              </div>
            ) : normalizedContentParts.length > 0 ? (
            /* ── Interleaved content parts (DenchClaw-quality rendering) ─── */
            <ContentParts
              parts={normalizedContentParts}
              activeSkillName={skillLabel}
              onSendPrompt={onSendPrompt}
              extAppCards={extAppCards}
              onExtAppCardsChange={onExtAppCardsChange}
              onOpenArtifact={onOpenArtifact}
              reasoningDurationSeconds={visibleReasoningDurationSeconds}
              preserveTextFormatting={isUser}
            />
          ) : hasTypedChunks ? (
            /* ── Primary path: typed chunks from StreamChunker ─────── */
            message.chunks!.map((chunk, idx) =>
              chunk.type === 'prose' ? (
                chunk.content.trim() ? (
                  <div key={chunk.id} className="chat-prose prose prose-neutral min-w-0 max-w-none break-words prose-headings:mb-2 prose-headings:mt-6 prose-headings:font-semibold prose-headings:tracking-tight prose-p:my-3 prose-p:leading-[1.75] prose-ul:my-3 prose-ol:my-3 prose-li:my-1 prose-li:marker:text-[hsl(var(--chat-muted,30_10%_55%))]/40 prose-strong:font-semibold prose-code:rounded-md prose-code:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] prose-code:px-1.5 prose-code:py-0.5 prose-code:text-[0.875em] prose-code:font-medium prose-code:before:content-none prose-code:after:content-none prose-pre:my-4 prose-pre:overflow-x-auto prose-pre:rounded-xl prose-pre:border prose-pre:border-[hsl(var(--chat-border,30_15%_90%))] prose-a:text-[hsl(var(--chat-accent,27_55%_63%))] prose-a:no-underline hover:prose-a:underline prose-blockquote:border-l-[hsl(var(--chat-accent,27_55%_63%))]/30">
                    <MarkdownContent content={chunk.content} />
                  </div>
                ) : null
              ) : chunk.type === 'html_widget' ? (
                chunk.streaming ? (
                  <div key={chunk.id} className="my-3 flex items-center gap-2.5 rounded-2xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-4 py-3.5 shadow-[var(--chat-shadow-sm)]">
                    <div className="h-4 w-4 animate-spin rounded-full border-2 border-[hsl(var(--chat-accent,27_55%_63%))] border-t-transparent" />
                    <span className="text-[13px] text-[hsl(var(--chat-muted,30_10%_55%))]">{widgetLoadingLabel}</span>
                  </div>
                ) : chunk.content.trim() ? (
                  <InlineHtmlWidget key={chunk.id} html={chunk.content} widgetIndex={idx} onSendPrompt={onSendPrompt} />
                ) : null
              ) : null
            )
          ) : hasInlineWidgets ? (
            /* ── Fallback: parser-based detection for old messages ── */
            inlineBlocks.map((block, idx) =>
              block.kind === 'text' ? (
                <div key={`ib-text-${idx}`} className="chat-prose prose prose-neutral min-w-0 max-w-none break-words prose-headings:mb-2 prose-headings:mt-6 prose-headings:font-semibold prose-headings:tracking-tight prose-p:my-3 prose-p:leading-[1.75] prose-ul:my-3 prose-ol:my-3 prose-li:my-1 prose-li:marker:text-[hsl(var(--chat-muted,30_10%_55%))]/40 prose-strong:font-semibold prose-code:rounded-md prose-code:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] prose-code:px-1.5 prose-code:py-0.5 prose-code:text-[0.875em] prose-code:font-medium prose-code:before:content-none prose-code:after:content-none prose-pre:my-4 prose-pre:overflow-x-auto prose-pre:rounded-xl prose-pre:border prose-pre:border-[hsl(var(--chat-border,30_15%_90%))] prose-a:text-[hsl(var(--chat-accent,27_55%_63%))] prose-a:no-underline hover:prose-a:underline prose-blockquote:border-l-[hsl(var(--chat-accent,27_55%_63%))]/30">
                  <MarkdownContent content={block.content} />
                </div>
              ) : block.kind === 'html_widget' ? (
                <InlineHtmlWidget key={`ib-widget-${idx}`} html={block.html} widgetIndex={idx} onSendPrompt={onSendPrompt} />
              ) : (
                <div key={`ib-loading-${idx}`} className="my-3 flex items-center gap-2.5 rounded-2xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-4 py-3.5 shadow-[var(--chat-shadow-sm)]">
                  <div className="h-4 w-4 animate-spin rounded-full border-2 border-[hsl(var(--chat-accent,27_55%_63%))] border-t-transparent" />
                  <span className="text-[13px] text-[hsl(var(--chat-muted,30_10%_55%))]">{widgetLoadingLabel}</span>
                </div>
              )
            )
          ) : (
            <div className="chat-prose prose prose-neutral min-w-0 max-w-none break-words prose-headings:mb-2 prose-headings:mt-6 prose-headings:font-semibold prose-headings:tracking-tight prose-p:my-3 prose-p:leading-[1.75] prose-ul:my-3 prose-ol:my-3 prose-li:my-1 prose-li:marker:text-[hsl(var(--chat-muted,30_10%_55%))]/40 prose-strong:font-semibold prose-code:rounded-md prose-code:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] prose-code:px-1.5 prose-code:py-0.5 prose-code:text-[0.875em] prose-code:font-medium prose-code:before:content-none prose-code:after:content-none prose-pre:my-4 prose-pre:overflow-x-auto prose-pre:rounded-xl prose-pre:border prose-pre:border-[hsl(var(--chat-border,30_15%_90%))] prose-a:text-[hsl(var(--chat-accent,27_55%_63%))] prose-a:no-underline hover:prose-a:underline prose-blockquote:border-l-[hsl(var(--chat-accent,27_55%_63%))]/30">
              {visibleContent ? (
                <MarkdownContent content={visibleContent} />
              ) : isArtifactStreaming ? (
                <p className="text-sm text-[hsl(var(--chat-muted,30_10%_55%))]">Generating visual artifact...</p>
              ) : artifactOnlyNotice ? (
                <p className="text-sm text-[hsl(var(--chat-muted,30_10%_55%))]">{artifactOnlyNotice}</p>
              ) : null}
            </div>
            )}
            {userContentCollapsed && (
              <div className="pointer-events-none absolute inset-x-0 bottom-0 h-12 bg-gradient-to-t from-[hsl(var(--chat-bg-user,0_0%_100%))] to-transparent" />
            )}
          </div>

          {shouldCollapseUserContent && (
            <button
              type="button"
              aria-expanded={isUserContentExpanded}
              onClick={() => setIsUserContentExpanded((expanded) => !expanded)}
              className="text-xs font-medium text-[hsl(var(--chat-muted,30_10%_55%))] transition-colors hover:text-foreground"
            >
              {isUserContentExpanded ? 'Show less' : 'Show more'}
            </button>
          )}

          {/* Transient activity tracks live cursor/progress below response body */}
          {shouldRenderActivityRow && (
            <div className="my-2 space-y-1.5">
              <div className="flex items-center gap-2.5 rounded-xl bg-[hsl(var(--chat-accent-soft,27_40%_94%))] px-3.5 py-2.5 text-[13px] text-[hsl(var(--chat-muted,30_10%_55%))]">
                {React.createElement(activityIcon, {
                  className: 'h-4 w-4 flex-shrink-0 animate-pulse text-[hsl(var(--chat-accent,27_55%_63%))]',
                })}
                <span className="text-[hsl(var(--chat-accent,27_55%_63%))]">{visibleActivityLabel}...</span>
                {typeof visibleActivityElapsedSeconds === 'number' && (
                  <span className="text-xs text-[hsl(var(--chat-muted,30_10%_55%))]">{visibleActivityElapsedSeconds}s</span>
                )}
              </div>
              {shouldRenderLongRunningHandoffHint ? (
                <div className="rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-3.5 py-2 text-xs text-[hsl(var(--chat-muted,30_10%_55%))]">
                  Still preparing the skill handoff. Once a background run is queued, it will continue under Live → Choreo even if this chat view is closed.
                </div>
              ) : null}
            </div>
          )}

          {/* Inline Artifact Cards */}
          {inlineArtifacts.length > 0 && (
            <div className="mt-4 space-y-2">
              {inlineArtifacts.map((artifact, index) => (
                <button
                  key={`${artifact.identifier || artifact.id || index}`}
                  type="button"
                  onClick={() => onOpenArtifact?.(artifact)}
                  className="group/artifact flex w-full items-center gap-3 rounded-2xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-4 py-3 text-left shadow-[var(--chat-shadow-sm)] transition-all hover:shadow-[var(--chat-shadow-md)] hover:border-[hsl(var(--chat-accent,27_55%_63%))]/30"
                >
                  <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))] transition-colors group-hover/artifact:bg-[hsl(var(--chat-accent,27_55%_63%))]/20">
                    <FileCode2 className="h-[18px] w-[18px]" />
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-semibold text-foreground">
                      {artifact.title || artifact.identifier || 'Generated artifact'}
                    </p>
                    {getInlineArtifactTypeLabel(artifact) ? (
                      <p className="truncate text-xs text-[hsl(var(--chat-muted,30_10%_55%))]">
                        {getInlineArtifactTypeLabel(artifact)}
                      </p>
                    ) : null}
                  </div>
                  <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))] opacity-0 transition-all group-hover/artifact:opacity-100">
                    <ExternalLink className="h-3.5 w-3.5" />
                  </div>
                </button>
              ))}
            </div>
          )}

          {/* Tool Calls */}
          {!hasInterleavedToolCalls && message.toolCalls && message.toolCalls.length > 0 && (
            <div className="space-y-2 mt-3">
              {message.toolCalls.map((tool) => {
                const cards = getToolCards(tool);
                const autoExpandTool = !isChoreoSupervisorToolName(tool.name) && (toolHasCards(tool) || cards.length > 0);
                return (
                  <ToolCallDisplay
                    key={tool.id}
                    tool={tool}
                    expanded={expandedTools.has(tool.id) || autoExpandTool}
                    onToggle={() => toggleToolExpanded(tool.id)}
                    inlineCards={cards.length > 0 ? cards : undefined}
                    activeSkillName={skillLabel}
                    onExtAppCardsChange={onExtAppCardsChange}
                    onOpenArtifact={onOpenArtifact}
                  />
                );
              })}
            </div>
          )}

          {/* Actions (hover-reveal) */}
          {(isAssistant || isUser) && !isStreaming && (
            <div className="mt-3 flex items-center gap-1 opacity-0 transition-opacity group-hover:opacity-100">
              <button
                onClick={handleCopy}
                className="flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium text-[hsl(var(--chat-muted,30_10%_55%))] hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] hover:text-foreground transition-colors"
              >
                {copied ? (
                  <>
                    <Check className="h-3.5 w-3.5" />
                    Copied
                  </>
                ) : (
                  <>
                    <Copy className="h-3.5 w-3.5" />
                    Copy
                  </>
                )}
              </button>
              {isUser && onEditMessage && (
                <button
                  type="button"
                  onClick={() => {
                    setDraftContent(message.content || '');
                    setIsEditing(true);
                  }}
                  className="flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium text-[hsl(var(--chat-muted,30_10%_55%))] transition-colors hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] hover:text-foreground"
                >
                  <Pencil className="h-3.5 w-3.5" />
                  Edit
                </button>
              )}
              {isAssistant && onRegenerateMessage && (
                <button
                  type="button"
                  onClick={() => void onRegenerateMessage(message.id)}
                  className="flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium text-[hsl(var(--chat-muted,30_10%_55%))] transition-colors hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] hover:text-foreground"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  Regenerate
                </button>
              )}
              {canShowVersionSwitcher && (
                <div className="ml-1 flex items-center gap-1 rounded-lg border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-1 py-0.5 text-[11px] text-[hsl(var(--chat-muted,30_10%_55%))]">
                  <button
                    type="button"
                    onClick={() => selectSiblingVersion(-1)}
                    disabled={selectedVersionIndex <= 1}
                    className="rounded-md p-1 transition-colors hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] disabled:cursor-not-allowed disabled:opacity-35"
                    aria-label="Previous message version"
                  >
                    <ChevronLeft className="h-3 w-3" />
                  </button>
                  <span className="min-w-8 text-center tabular-nums">
                    {selectedVersionIndex} / {versionCount}
                  </span>
                  <button
                    type="button"
                    onClick={() => selectSiblingVersion(1)}
                    disabled={selectedVersionIndex >= versionCount}
                    className="rounded-md p-1 transition-colors hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] disabled:cursor-not-allowed disabled:opacity-35"
                    aria-label="Next message version"
                  >
                    <ChevronRight className="h-3 w-3" />
                  </button>
                </div>
              )}
              {isError && onRetry && (
                <button
                  onClick={onRetry}
                  className="flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium text-red-500 hover:bg-red-50 transition-colors"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  Retry
                </button>
              )}
              {message.tokens && (
                <span className="ml-auto text-[11px] text-[hsl(var(--chat-muted,30_10%_55%))]/40">
                  {message.tokens.total.toLocaleString()} tokens
                </span>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

// =============================================================================
// SUB-COMPONENTS
// =============================================================================

/** Renders an inline HTML widget block in a sandboxed iframe with sendPrompt bridge. */
function InlineHtmlWidget({ html, widgetIndex, onSendPrompt }: { html: string; widgetIndex: number; onSendPrompt?: (prompt: string) => void }) {
  const iframeRef = React.useRef<HTMLIFrameElement | null>(null);
  const widgetId = `inline-hw-${widgetIndex}`;
  const [height, setHeight] = useState(0);
  const srcDoc = useMemo(() => buildWidgetSrcDoc(html, 'Interactive widget', widgetId), [html, widgetId]);

  useEffect(() => {
    const handleMessage = (event: MessageEvent) => {
      const data = event.data || {};
      if (data.widgetId !== widgetId) return;
      if (data.type === 'stimulir.widget.resize') {
        const next = Number(data.height || 0);
        if (Number.isFinite(next) && next > 20) setHeight(Math.min(next + 4, 2000));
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
        ref={iframeRef}
        title="Interactive widget"
        srcDoc={srcDoc}
        sandbox="allow-scripts"
        className="block w-full border-0 bg-transparent"
        style={{ height }}
      />
    </div>
  );
}

function CollapsibleCodeBlock({
  code,
  language,
  title = 'Generated Code',
  defaultExpanded = false,
}: {
  code: string;
  language: string;
  title?: string;
  defaultExpanded?: boolean;
}) {
  const [expanded, setExpanded] = useState(defaultExpanded);
  const [copied, setCopied] = useState(false);

  const handleCopy = async (e: React.MouseEvent) => {
    e.stopPropagation();
    try {
      await writeTextToClipboard(code);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch (error) {
      console.error('Failed to copy generated code:', error);
    }
  };

  return (
    <div className="border border-[hsl(var(--chat-border,30_15%_90%))] rounded-xl overflow-hidden my-3">
      <button
        onClick={() => setExpanded(!expanded)}
        className="w-full flex items-center gap-2 px-3.5 py-2.5 bg-[hsl(var(--chat-accent-soft,27_40%_94%))]/50 hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] transition-colors text-left"
      >
        {expanded ? (
          <ChevronDown className="w-4 h-4 text-[hsl(var(--chat-muted,30_10%_55%))]" />
        ) : (
          <ChevronRight className="w-4 h-4 text-[hsl(var(--chat-muted,30_10%_55%))]" />
        )}
        <Code className="w-4 h-4 text-[hsl(var(--chat-accent,27_55%_63%))]" />
        <span className="font-medium text-sm flex-1">{title}</span>
        <span className="text-xs text-[hsl(var(--chat-muted,30_10%_55%))] px-2 py-0.5 bg-[hsl(var(--chat-accent-soft,27_40%_94%))] rounded-lg">
          {language}
        </span>
        <button
          onClick={handleCopy}
          className="p-1 hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] rounded-lg transition-colors text-[hsl(var(--chat-muted,30_10%_55%))] hover:text-foreground"
          title="Copy code"
        >
          {copied ? <Check className="w-3.5 h-3.5 text-green-600" /> : <Copy className="w-3.5 h-3.5" />}
        </button>
      </button>

      {expanded && (
        <div className="border-t border-[hsl(var(--chat-border,30_15%_90%))]">
          <AsyncSyntaxBlock
            code={code}
            language={language}
            className="!rounded-none !my-0 text-sm"
            customStyle={{ margin: 0, borderRadius: 0, background: 'hsl(30, 25%, 98%)' }}
            fallbackClassName="m-0 overflow-x-auto rounded-none bg-[hsl(var(--chat-bg,30_25%_98%))] p-3 text-sm"
          />
        </div>
      )}
    </div>
  );
}

function AsyncSyntaxBlock({
  code,
  language,
  className,
  customStyle,
  fallbackClassName,
}: {
  code: string;
  language: string;
  className: string;
  customStyle?: React.CSSProperties;
  fallbackClassName: string;
}) {
  const normalizedLanguage = normalizeSyntaxLanguage(language);
  const [syntaxModule, setSyntaxModule] = useState<SyntaxHighlighterModule | null>(null);

  useEffect(() => {
    if (normalizedLanguage === 'text') return;
    let cancelled = false;
    void loadSyntaxHighlighterModule().then((module) => {
      if (!cancelled) {
        setSyntaxModule(module);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [normalizedLanguage]);

  if (normalizedLanguage === 'text' || !syntaxModule) {
    return (
      <pre className={fallbackClassName} style={customStyle}>
        <code className="whitespace-pre-wrap break-words font-mono">{code}</code>
      </pre>
    );
  }

  const SyntaxHighlighter = syntaxModule.SyntaxHighlighter;
  return (
    <SyntaxHighlighter
      style={syntaxModule.style}
      language={normalizedLanguage}
      PreTag="div"
      className={className}
      customStyle={customStyle}
    >
      {code}
    </SyntaxHighlighter>
  );
}

function parseGeneratedCode(content: string): {
  beforeCode: string;
  generatedCode: { code: string; language: string } | null;
  afterCode: string;
} {
  const generatedCodePattern = /\*\*Generated Code:\*\*\s*```(\w*)\n([\s\S]*?)```/;
  const match = content.match(generatedCodePattern);

  if (!match) {
    return { beforeCode: content, generatedCode: null, afterCode: '' };
  }

  const fullMatch = match[0];
  const language = match[1] || 'python';
  const code = match[2].trim();
  const matchIndex = content.indexOf(fullMatch);

  return {
    beforeCode: content.slice(0, matchIndex).trim(),
    generatedCode: { code, language },
    afterCode: content.slice(matchIndex + fullMatch.length).trim(),
  };
}

const MarkdownContent = memo(function MarkdownContent({ content }: { content: string }) {
  const { beforeCode, generatedCode, afterCode } = parseGeneratedCode(content);

  const renderMarkdown = (text: string) => (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      components={{
        code({ className, children, ...props }) {
          const match = /language-(\w+)/.exec(className || '');
          const isInline = !match && !className;

          if (isInline) {
            return (
              <code
                className="break-words whitespace-pre-wrap px-1.5 py-0.5 bg-[hsl(var(--chat-accent-soft,27_40%_94%))] rounded-md text-sm font-mono"
                {...props}
              >
                {children}
              </code>
            );
          }

          return (
            <AsyncSyntaxBlock
              code={String(children).replace(/\n$/, '')}
              language={match ? match[1] : 'text'}
              className="rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] text-sm !my-3"
              customStyle={{ background: 'hsl(30, 25%, 98%)', borderRadius: '12px' }}
              fallbackClassName="my-3 overflow-x-auto whitespace-pre-wrap break-words rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-bg,30_25%_98%))] p-3 text-sm"
            />
          );
        },
        a({ href, children, ...props }) {
          return (
            <a
              href={href}
              target="_blank"
              rel="noopener noreferrer"
              className="text-[hsl(var(--chat-accent,27_55%_63%))] hover:underline"
              {...props}
            >
              {children}
            </a>
          );
        },
        p({ children, ...props }) {
          return (
            <p className="my-2 break-words leading-relaxed first:mt-0 last:mb-0" {...props}>
              {children}
            </p>
          );
        },
        ul({ children, ...props }) {
          return (
            <ul className="my-2 list-disc list-outside pl-6 space-y-1.5" {...props}>
              {children}
            </ul>
          );
        },
        ol({ children, ...props }) {
          return (
            <ol className="my-2 list-decimal list-outside pl-6 space-y-1.5" {...props}>
              {children}
            </ol>
          );
        },
        li({ children, ...props }) {
          return (
            <li className="break-words leading-relaxed" {...props}>
              {children}
            </li>
          );
        },
        blockquote({ children, ...props }) {
          return (
            <blockquote
              className="border-l-4 border-[hsl(var(--chat-accent,27_55%_63%))]/30 pl-4 italic text-[hsl(var(--chat-muted,30_10%_55%))]"
              {...props}
            >
              {children}
            </blockquote>
          );
        },
        table({ children, ...props }) {
          return (
            <div className="overflow-x-auto my-3">
              <table className="min-w-full border-collapse border border-[hsl(var(--chat-border,30_15%_90%))]" {...props}>
                {children}
              </table>
            </div>
          );
        },
        th({ children, ...props }) {
          return (
            <th className="border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-accent-soft,27_40%_94%))]/50 px-3 py-2 text-left font-medium" {...props}>
              {children}
            </th>
          );
        },
        td({ children, ...props }) {
          return (
            <td className="border border-[hsl(var(--chat-border,30_15%_90%))] break-words px-3 py-2" {...props}>
              {children}
            </td>
          );
        },
      }}
    >
      {normalizeMarkdownForDisplay(text)}
    </ReactMarkdown>
  );

  if (!generatedCode) {
    return renderMarkdown(content);
  }

  return (
    <>
      {beforeCode && renderMarkdown(beforeCode)}
      <CollapsibleCodeBlock
        code={generatedCode.code}
        language={generatedCode.language}
        title="Generated Code"
        defaultExpanded={false}
      />
      {afterCode && renderMarkdown(afterCode)}
    </>
  );
});

function AttachmentBadge({ attachment }: { attachment: ChatAttachment }) {
  const getIcon = () => {
    switch (attachment.type) {
      case 'url':
        return <ExternalLink className="w-3 h-3" />;
      case 'image':
      case 'screenshot':
        return <Paperclip className="w-3 h-3" />;
      default:
        return <Paperclip className="w-3 h-3" />;
    }
  };

  return (
    <div className="flex items-center gap-1.5 px-2.5 py-1 bg-[hsl(var(--chat-accent-soft,27_40%_94%))] rounded-lg text-xs text-[hsl(var(--chat-muted,30_10%_55%))]">
      {getIcon()}
      <span className="truncate max-w-32">{attachment.name}</span>
    </div>
  );
}

function ToolCallDisplay({
  tool,
  expanded,
  onToggle,
  inlineCards,
  activeSkillName,
  onExtAppCardsChange,
  onOpenArtifact,
}: {
  tool: ToolCall;
  expanded: boolean;
  onToggle: () => void;
  inlineCards?: RuntimeExtAppCard[];
  activeSkillName?: string;
  onExtAppCardsChange?: (cards: RuntimeExtAppCard[]) => void;
  onOpenArtifact?: (artifact: ParsedArtifactPayload) => void;
}) {
  const hasInlineCards = Array.isArray(inlineCards) && inlineCards.length > 0;
  const isRunning = tool.status === 'running';
  const runningLabel = String(activeSkillName || tool.name || 'Using tool').trim();
  const displayLabel = isRunning ? `${runningLabel}...` : tool.name;
  const isChoreoSupervisor = isChoreoSupervisorToolName(tool.name);
  const choreoSupervisorStatus = useChoreoSupervisorStatus(
    isChoreoSupervisor ? inlineCards : undefined,
    tool.status,
  );
  const effectiveStatus = isChoreoSupervisor ? choreoSupervisorStatus : tool.status;
  const isEffectiveRunning = effectiveStatus === 'running';
  const isError = effectiveStatus === 'error';
  const isComplete = effectiveStatus === 'completed';
  const statusLabel = isComplete ? 'Complete' : isError ? 'Error' : isEffectiveRunning ? 'Running' : 'Pending';
  const statusDotClass = isComplete
    ? 'bg-emerald-500'
    : isError
      ? 'bg-rose-500'
      : isEffectiveRunning
        ? 'bg-amber-500 animate-pulse'
        : 'bg-muted-foreground/40';

  if (isRunning && !hasInlineCards) {
    return (
      <div className="my-3 rounded-2xl border border-dashed border-border bg-secondary/20 px-4 py-3 text-sm text-muted-foreground">
        <span className="inline-flex items-center gap-2">
          <Wrench className="h-3.5 w-3.5 animate-spin text-primary/60" />
          {displayLabel}
        </span>
      </div>
    );
  }

  return (
    <div className={cn(
      "border rounded-xl overflow-hidden",
      isError ? "border-red-300" : "border-[hsl(var(--chat-border,30_15%_90%))]"
    )}>
      <button
        onClick={onToggle}
        className="w-full flex items-center gap-2 px-3.5 py-2.5 bg-[hsl(var(--chat-accent-soft,27_40%_94%))]/50 hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] transition-colors text-left"
      >
        {expanded ? (
          <ChevronDown className="w-4 h-4 text-[hsl(var(--chat-muted,30_10%_55%))]" />
        ) : (
          <ChevronRight className="w-4 h-4 text-[hsl(var(--chat-muted,30_10%_55%))]" />
        )}
        <Wrench className={cn(
          "w-4 h-4",
          isRunning && "animate-spin",
          isError ? "text-red-500" : isComplete ? "text-green-600" : "text-[hsl(var(--chat-muted,30_10%_55%))]"
        )} />
        {isChoreoSupervisor ? (
          <span className="flex items-center gap-1.5 text-xs text-[hsl(var(--chat-muted,30_10%_55%))]" aria-label={`Choreo status: ${statusLabel}`}>
            <span className={cn('h-2 w-2 rounded-full', statusDotClass)} />
            <span>{statusLabel}</span>
          </span>
        ) : null}
        <span className={cn(isRunning ? 'font-medium' : 'font-mono', 'text-sm flex-1')}>{displayLabel}</span>
        {isRunning && (
          <span className="text-xs text-[hsl(var(--chat-muted,30_10%_55%))]">Running...</span>
        )}
        {tool.durationMs && (
          <span className="flex items-center gap-1 text-xs text-[hsl(var(--chat-muted,30_10%_55%))]">
            <Clock className="w-3 h-3" />
            {tool.durationMs}ms
          </span>
        )}
      </button>

      {expanded && hasInlineCards ? (
        <div className="p-2">
          <ExtAppCardHost cards={inlineCards!} onCardsChange={onExtAppCardsChange} onOpenArtifact={onOpenArtifact} />
        </div>
      ) : expanded ? (
        <div className="p-3.5 space-y-2 text-xs">
          {tool.arguments && Object.keys(tool.arguments).length > 0 && (
            <div>
              <div className="font-medium text-[hsl(var(--chat-muted,30_10%_55%))] mb-1">Arguments</div>
              <pre className="p-3 bg-[hsl(var(--chat-bg,30_25%_98%))] rounded-xl overflow-x-auto">
                {JSON.stringify(tool.arguments, null, 2)}
              </pre>
            </div>
          )}

          {tool.output ? (
            <div>
              <div className="font-medium text-[hsl(var(--chat-muted,30_10%_55%))] mb-1">Output</div>
              <pre className="p-3 bg-[hsl(var(--chat-bg,30_25%_98%))] rounded-xl overflow-x-auto max-h-48">
                {typeof tool.output === 'string' ? tool.output : JSON.stringify(tool.output, null, 2)}
              </pre>
            </div>
          ) : null}

          {tool.error && (
            <div className="p-3 bg-red-50 dark:bg-red-900/30 rounded-xl text-red-600 dark:text-red-400">
              {tool.error}
            </div>
          )}
        </div>
      ) : null}
    </div>
  );
}

export default ChatMessage;
