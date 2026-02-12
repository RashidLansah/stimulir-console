import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ChevronsDown, ChevronsUp, GripVertical, Send, X } from 'lucide-react';
import { Group, Panel, Separator } from 'react-resizable-panels';
import { cn } from '@/lib/utils';
import { ChatMessage } from '@/components/agent-chat/ChatMessage';
import { ArtifactPane, ArtifactFullscreen } from '@/components/context-studio/ArtifactPane';
import { useAgentChat } from '@/lib/hooks/useAgentChat';
import { useContextStudioStore } from '@/lib/stores/context-studio-store';
import { parseArtifactsFromText, toArtifactType } from '@/lib/artifacts/parser';
import type { ParsedArtifactPayload, ArtifactRecord, StudioMode } from '@/lib/types/artifacts';
import type { ChatAttachment, StreamEvent } from '@/lib/types/agent-chat';
import { useAuth } from '@/lib/auth/auth-context';
import { StimulirLogo } from '@/components/brand/StimulirLogo';

function makeArtifactId(scopeKey: string, parsed: ParsedArtifactPayload): string {
  const base = parsed.identifier || parsed.id || `artifact-${Date.now()}`;
  return `${scopeKey}:${base}`;
}

function initialsFromUser(user: { email?: string | null; user_metadata?: Record<string, unknown> } | null): string {
  const md = (user?.user_metadata || {}) as Record<string, unknown>;
  const fullName = typeof md.full_name === 'string' ? md.full_name.trim() : '';
  const raw =
    fullName ||
    (typeof user?.email === 'string' ? user.email.split('@')[0] : '') ||
    '';
  const parts = raw
    .replace(/[^a-zA-Z0-9\\s]+/g, ' ')
    .trim()
    .split(/\\s+/)
    .filter(Boolean);

  if (parts.length === 0) return 'U';
  const a = parts[0]?.[0] || '';
  const b = parts.length > 1 ? parts[1]?.[0] || '' : (parts[0]?.[1] || '');
  const initials = `${a}${b}`.toUpperCase();
  return initials || 'U';
}

export interface ContextStudioPinnedItem {
  id: string;
  title: string;
  subtitle?: string;
  json?: any;
}

export type ContextStudioTool = 'growth_radar' | 'growth_experiment' | 'growth_apply_lead';

const TOOL_DESCRIPTORS: Array<{
  tool: ContextStudioTool;
  command: string;
  label: string;
  aliases?: string[];
}> = [
  { tool: 'growth_radar', command: '@radar', label: 'Run Demand Radar', aliases: ['@demand-radar', '@growth_radar'] },
  { tool: 'growth_experiment', command: '@experiment', label: 'Run Experiment', aliases: ['@market-sim', '@market-simulation', '@growth_experiment'] },
  { tool: 'growth_apply_lead', command: '@apply-lead', label: 'Apply To Lead', aliases: ['@lead-apply', '@apply_lead'] },
];

function PinnedItemMini({
  item,
  onRemove,
}: {
  item: ContextStudioPinnedItem;
  onRemove?: (id: string) => void;
}) {
  return (
    <div className="group relative min-w-[220px] max-w-[260px] rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-3 py-2 shadow-[var(--chat-shadow-sm)]">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="truncate text-[12px] font-semibold text-foreground">{item.title}</p>
          {item.subtitle && (
            <p className="truncate text-[11px] font-medium text-[hsl(var(--chat-muted,30_10%_55%))]/60">
              {item.subtitle}
            </p>
          )}
        </div>
        {onRemove && (
          <button
            type="button"
            onClick={() => onRemove(item.id)}
            className="opacity-0 group-hover:opacity-100 transition-opacity rounded-lg p-1 text-[hsl(var(--chat-muted,30_10%_55%))] hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] hover:text-foreground"
            aria-label="Remove pinned context"
            title="Remove"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        )}
      </div>
    </div>
  );
}

/* Shared: pinned context + input compositor (used in both split and chat-only modes) */
function ChatInputArea({
  pinnedItems,
  onRemovePinnedItem,
  onClearPinnedItems,
  pinnedTrayCollapsed,
  onTogglePinnedTray,
  input,
  setInput,
  handleSend,
  isLoading,
  availableTools,
  onInvokeTool,
  activeTool,
}: {
  pinnedItems: ContextStudioPinnedItem[];
  onRemovePinnedItem?: (id: string) => void;
  onClearPinnedItems?: () => void;
  pinnedTrayCollapsed: boolean;
  onTogglePinnedTray: () => void;
  input: string;
  setInput: (v: string) => void;
  handleSend: () => void;
  isLoading: boolean;
  availableTools?: ContextStudioTool[];
  onInvokeTool?: (tool: ContextStudioTool) => void;
  activeTool?: ContextStudioTool | null;
}) {
  const showPinnedTray = pinnedItems.length > 0;
  const currentMention = useMemo(() => {
    const match = input.match(/(^|\\s)(@\\S*)$/);
    return match ? match[2] : '';
  }, [input]);
  const toolSuggestions = useMemo(() => {
    if (!availableTools || availableTools.length === 0) return [];
    if (!currentMention.startsWith('@')) return [];
    const needle = currentMention.toLowerCase();
    return TOOL_DESCRIPTORS.filter((descriptor) => availableTools.includes(descriptor.tool)).filter((descriptor) => {
      const candidates = [descriptor.command, ...(descriptor.aliases || [])];
      return candidates.some((candidate) => candidate.toLowerCase().startsWith(needle));
    });
  }, [availableTools, currentMention]);

  const insertSuggestion = (command: string) => {
    const next = input.replace(/(^|\\s)@\\S*$/, `$1${command} `);
    setInput(next);
  };

  return (
    <div className="border-t border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] p-4">
      {showPinnedTray && (
        <div className="mx-auto mb-4 max-w-3xl">
          <div className="mb-2.5 flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 min-w-0">
              <span className="text-[11px] font-semibold text-foreground/80">
                Attached context ({pinnedItems.length})
              </span>
              <span className="text-[11px] font-medium text-[hsl(var(--chat-muted,30_10%_55%))]/60 truncate">
                Pinned to this conversation
              </span>
            </div>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={onTogglePinnedTray}
                className="inline-flex h-7 w-7 items-center justify-center rounded-lg text-[hsl(var(--chat-accent,27_55%_63%))] hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] transition-colors"
                title={pinnedTrayCollapsed ? 'Expand attached context' : 'Collapse attached context'}
                aria-label={pinnedTrayCollapsed ? 'Expand attached context' : 'Collapse attached context'}
              >
                {pinnedTrayCollapsed ? <ChevronsUp className="h-4 w-4" /> : <ChevronsDown className="h-4 w-4" />}
              </button>
              {onClearPinnedItems && (
                <button
                  type="button"
                  onClick={onClearPinnedItems}
                  className="rounded-lg border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-2.5 py-1 text-[11px] font-semibold text-foreground/80 hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] transition-colors"
                  title="Clear attached context"
                >
                  Clear
                </button>
              )}
            </div>
          </div>
          <div
            className={cn(
              '-mx-1 relative px-1 transition-[max-height] duration-200 ease-out',
              pinnedTrayCollapsed ? 'max-h-[44px] overflow-hidden cursor-pointer' : 'max-h-[420px]'
            )}
            onClick={() => {
              if (pinnedTrayCollapsed) onTogglePinnedTray();
            }}
            role={pinnedTrayCollapsed ? 'button' : undefined}
            tabIndex={pinnedTrayCollapsed ? 0 : -1}
            onKeyDown={(e) => {
              if (!pinnedTrayCollapsed) return;
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                onTogglePinnedTray();
              }
            }}
            aria-label={pinnedTrayCollapsed ? 'Expand attached context' : undefined}
          >
            <div className={cn('flex gap-2 pb-1 scrollbar-hide', pinnedTrayCollapsed ? 'overflow-hidden' : 'overflow-x-auto')}>
              {pinnedItems.map((item) => (
                <PinnedItemMini key={item.id} item={item} onRemove={onRemovePinnedItem} />
              ))}
            </div>
            {pinnedTrayCollapsed && (
              <div className="pointer-events-none absolute inset-x-0 bottom-0 h-8 bg-gradient-to-b from-transparent to-[hsl(var(--chat-surface,0_0%_100%))]" />
            )}
          </div>
        </div>
      )}

      <div className="mx-auto max-w-3xl">
        <div className="flex items-end gap-3 rounded-2xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-4 py-3 shadow-[var(--chat-shadow-lg)] transition-shadow focus-within:border-[hsl(var(--chat-accent,27_55%_63%))]/40 focus-within:shadow-[0_0_0_3px_hsl(27_55%_63%/0.08)]">
          <textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                handleSend();
              }
            }}
            rows={1}
            placeholder="Message Stimulir..."
            className="max-h-40 min-h-[40px] flex-1 resize-none bg-transparent py-1 text-[15px] leading-relaxed text-foreground outline-none placeholder:text-[hsl(var(--chat-muted,30_10%_55%))]/50"
            style={{ fontFamily: 'var(--font-sans)' }}
          />
          <button
            type="button"
            onClick={handleSend}
            disabled={isLoading || !input.trim()}
            className={cn(
              'inline-flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-xl transition-all',
              input.trim()
                ? 'bg-[hsl(var(--chat-accent,27_55%_63%))] text-white shadow-[var(--chat-shadow-sm)] hover:shadow-[var(--chat-shadow-md)] hover:-translate-y-px active:translate-y-0'
                : 'bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))]/40 cursor-not-allowed'
            )}
          >
            {isLoading ? (
              <div className="h-4 w-4 animate-spin rounded-full border-2 border-white/30 border-t-white" />
            ) : (
              <Send className="h-4 w-4" />
            )}
          </button>
        </div>
        {toolSuggestions.length > 0 ? (
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            {toolSuggestions.map((suggestion) => (
              <button
                key={suggestion.command}
                type="button"
                onClick={() => insertSuggestion(suggestion.command)}
                className="rounded-md border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-2 py-1 text-[11px] font-medium text-foreground hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]"
              >
                {suggestion.command} <span className="text-[hsl(var(--chat-muted,30_10%_55%))]">· {suggestion.label}</span>
              </button>
            ))}
          </div>
        ) : null}
        {availableTools && availableTools.length > 0 ? (
          <p className="mt-2 text-[11px] text-[hsl(var(--chat-muted,30_10%_55%))]/70">
            Tip: use <code>@radar</code>, <code>@experiment</code>, or <code>@apply-lead</code>.
          </p>
        ) : null}
        <p className="mt-2 text-center text-[11px] text-[hsl(var(--chat-muted,30_10%_55%))]/40">
          Stimulir may make mistakes. Verify important information.
        </p>
      </div>
    </div>
  );
}

export interface ContextStudioProps {
  workspace: {
    scopeKey: string;
    title: string;
    subtitle?: string;
    rightControls?: React.ReactNode;
    onExit?: () => void;
  };
  chat: {
    transport: 'finance' | 'growth';
    sessionTopicId: string;
    sessionMetadata: Record<string, any>;
    autoResume?: boolean;
    sessionId?: string; // explicit load
    onSessionCreated?: (sessionId: string) => void;
    pinnedAttachments?: ChatAttachment[];
    systemPreamble?: string; // injected on first message when starting a session
    initialPrompt?: string; // prefill input (optionally auto-send)
    autoSendInitialPrompt?: boolean;
    availableTools?: ContextStudioTool[];
    onInvokeTool?: (tool: ContextStudioTool, payload: { scopeKey: string; sessionId?: string; pinnedItems: ContextStudioPinnedItem[] }) => Promise<void>;
  };
  pinnedContext?: {
    items: ContextStudioPinnedItem[];
    onRemoveItem?: (id: string) => void;
    onClear?: () => void;
  };
  onPinArtifactToContext?: (artifact: ArtifactRecord) => void;
  layout?: {
    variant: 'fullpage' | 'dock';
    defaultMode?: StudioMode;
  };
}

export function ContextStudio({
  workspace,
  chat,
  pinnedContext,
  onPinArtifactToContext,
  layout = { variant: 'fullpage', defaultMode: 'chat_only' },
}: ContextStudioProps) {
  const { user } = useAuth();
  const [input, setInput] = useState(chat.initialPrompt || '');
  const seededOnceRef = useRef(false);
  const [lastParsedMessageIds, setLastParsedMessageIds] = useState<Set<string>>(new Set());
  const [artifactMenuOpen, setArtifactMenuOpen] = useState(false);
  const [activeTool, setActiveTool] = useState<ContextStudioTool | null>(null);
  const artifactMenuRef = useRef<HTMLDivElement | null>(null);
  const endRef = useRef<HTMLDivElement | null>(null);

  const {
    mode,
    splitRatio,
    openArtifactId,
    pinnedTrayCollapsed,
    setSplitRatio,
    setMode,
    setPinnedTrayCollapsed,
    upsertArtifact,
    openArtifact,
    closeArtifact,
    getArtifactsForScope,
    getOpenArtifactForScope,
  } = useContextStudioStore();

  const scopeKey = workspace.scopeKey;
  const artifacts = getArtifactsForScope(scopeKey);
  const openArtifactRecord = getOpenArtifactForScope(scopeKey);
  const userInitials = useMemo(() => initialsFromUser(user), [user]);

  useEffect(() => {
    if (!artifactMenuOpen) return;
    const onPointerDown = (event: MouseEvent) => {
      const target = event.target as Node | null;
      if (target && artifactMenuRef.current && artifactMenuRef.current.contains(target)) return;
      setArtifactMenuOpen(false);
    };
    window.addEventListener('mousedown', onPointerDown);
    return () => window.removeEventListener('mousedown', onPointerDown);
  }, [artifactMenuOpen]);

  useEffect(() => {
    if (layout.defaultMode) {
      setMode(layout.defaultMode);
      if (layout.defaultMode !== 'split_artifact') {
        closeArtifact();
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scopeKey]);

  useEffect(() => {
    if (mode !== 'split_artifact') return;
    if (openArtifactId && openArtifactRecord) return;
    if (!artifacts.length) return;
    openArtifact(artifacts[0].id);
  }, [artifacts, mode, openArtifact, openArtifactId, openArtifactRecord]);

  const handleArtifactComplete = useCallback(
    (payload: ParsedArtifactPayload, sourceMessageId?: string) => {
      const id = makeArtifactId(scopeKey, payload);
      // IMPORTANT: Don't depend on `artifacts` array identity here. If this callback
      // changes on every artifact upsert, it can cascade into useAgentChat callback
      // churn -> auto-resume effects -> infinite update loops.
      const existing = getArtifactsForScope(scopeKey).find((a) => a.id === id);
      const artifact: ArtifactRecord = {
        id,
        taskId: scopeKey,
        monthKey: scopeKey,
        title: payload.title || payload.identifier || 'Generated artifact',
        type: toArtifactType(payload.type),
        version: (existing?.version || 0) + 1,
        content: payload.content,
        status: 'complete',
        createdAt: existing?.createdAt || new Date().toISOString(),
        updatedAt: new Date().toISOString(),
        sourceMessageId,
      };
      upsertArtifact(scopeKey, artifact);
      openArtifact(artifact.id);
    },
    [getArtifactsForScope, openArtifact, scopeKey, upsertArtifact]
  );

  const handleStreamEvent = useCallback(
    (event: StreamEvent) => {
      if (event.type !== 'artifact_complete' || !event.data.artifact?.content) return;
      handleArtifactComplete(
        {
          id: event.data.artifact.id,
          identifier: event.data.artifact.identifier,
          title: event.data.artifact.title,
          type: event.data.artifact.type,
          content: event.data.artifact.content,
        },
        event.messageId
      );
    },
    [handleArtifactComplete]
  );

  const {
    session,
    messages,
    isLoading,
    isStreaming,
    sendMessage,
    createSession,
    loadSession,
  } = useAgentChat({
    mode: 'chat',
    transport: chat.transport,
    autoConnect: true,
    onStreamEvent: handleStreamEvent,
  });

  const autoResumeSessionId = useMemo(() => {
    if (chat.sessionId) return '';
    if (chat.autoResume === false) return '';
    // If an initial prompt is explicitly supplied, treat it as "start a new run", not "resume".
    if (chat.initialPrompt) return '';
    try {
      const raw = localStorage.getItem('stimulir_chat_sessions');
      const sessions = raw ? (JSON.parse(raw) as any[]) : [];
      const matches = sessions
        .filter((s) => s?.id && typeof s.id === 'string')
        .filter((s) => s?.metadata?.domain === chat.sessionMetadata?.domain)
        .filter((s) => s?.metadata?.topicId === chat.sessionTopicId)
        .filter((s) => (chat.sessionMetadata?.monthKey ? s?.metadata?.monthKey === chat.sessionMetadata.monthKey : true))
        .filter((s) => (chat.sessionMetadata?.scopeKey ? s?.metadata?.scopeKey === chat.sessionMetadata.scopeKey : true))
        .sort((a, b) => new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime());
      return matches[0]?.id || '';
    } catch {
      return '';
    }
  }, [chat.autoResume, chat.initialPrompt, chat.sessionId, chat.sessionMetadata, chat.sessionTopicId]);

  useEffect(() => {
    if (chat.sessionId) return;
    if (!autoResumeSessionId) return;
    loadSession(autoResumeSessionId).catch(() => {
      // ignore; user can start a new session
    });
  }, [autoResumeSessionId, chat.sessionId, loadSession]);

  useEffect(() => {
    if (!chat.sessionId) return;
    if (session?.id && session.id === chat.sessionId) return;
    loadSession(chat.sessionId).catch(() => {
      // ignore; user can start a new session
    });
  }, [chat.sessionId, loadSession, session?.id]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  useEffect(() => {
    const nextSeen = new Set(lastParsedMessageIds);
    let changed = false;

    for (const msg of messages) {
      if (msg.role !== 'assistant' || msg.status !== 'complete' || nextSeen.has(msg.id)) continue;
      const parsed = parseArtifactsFromText(msg.content || '');
      if (!parsed.length) {
        nextSeen.add(msg.id);
        changed = true;
        continue;
      }

      for (const payload of parsed) {
        handleArtifactComplete(payload, msg.id);
      }

      nextSeen.add(msg.id);
      changed = true;
    }

    if (changed) {
      setLastParsedMessageIds(nextSeen);
    }
  }, [messages, handleArtifactComplete, lastParsedMessageIds]);

  const openSplit = mode === 'split_artifact' && !!openArtifactId && !!openArtifactRecord;

  useEffect(() => {
    // Avoid "split mode" with stale openArtifactId when the scope changes.
    if (mode !== 'split_artifact') return;
    if (!openArtifactId) return;
    if (openArtifactRecord) return;
    closeArtifact();
  }, [closeArtifact, mode, openArtifactId, openArtifactRecord, scopeKey]);

  const handleSend = async () => {
    if (!input.trim()) return;

    const tryRunToolsFromInput = async (text: string): Promise<string> => {
      const allowed = new Set(chat.availableTools || []);
      if (allowed.size === 0) return text;

      const tokens = text.match(/@\S+/g) || [];
      const requested: ContextStudioTool[] = [];
      for (const token of tokens) {
        const t = token.toLowerCase();
        if (['@radar', '@demand-radar', '@growth_radar'].includes(t) && allowed.has('growth_radar')) {
          requested.push('growth_radar');
        } else if (['@experiment', '@market-sim', '@market-simulation', '@growth_experiment'].includes(t) && allowed.has('growth_experiment')) {
          requested.push('growth_experiment');
        } else if (['@apply-lead', '@lead-apply', '@apply_lead'].includes(t) && allowed.has('growth_apply_lead')) {
          requested.push('growth_apply_lead');
        }
      }
      const uniqueRequested = Array.from(new Set(requested));
      for (const tool of uniqueRequested) {
        await handleInvokeTool(tool);
      }

      return text
        .replace(/@radar|@demand-radar|@growth_radar|@experiment|@market-sim|@market-simulation|@growth_experiment|@apply-lead|@lead-apply|@apply_lead/gi, '')
        .replace(/\s{2,}/g, ' ')
        .trim();
    };

    if (!session) {
      const created = await createSession('chat', {
        topicId: chat.sessionTopicId,
        metadata: {
          ...chat.sessionMetadata,
          topicId: chat.sessionTopicId,
          scopeKey,
        },
      });
      chat.onSessionCreated?.(created.id);
    }

    const text = await tryRunToolsFromInput(input);
    if (!text) {
      setInput('');
      return;
    }
    setInput('');
    await sendMessage(text, chat.pinnedAttachments, {
      attachmentsMode: 'pinned',
      systemPreamble: messages.length === 0 ? chat.systemPreamble : undefined,
    });
  };

  useEffect(() => {
    if (!chat.initialPrompt) return;
    if (!chat.autoSendInitialPrompt) return;
    if (seededOnceRef.current) return;
    if (messages.length > 0 || isLoading || isStreaming) return;

    const run = async () => {
      seededOnceRef.current = true;
      if (!session) {
        const created = await createSession('chat', {
          topicId: chat.sessionTopicId,
          metadata: {
            ...chat.sessionMetadata,
            topicId: chat.sessionTopicId,
            scopeKey,
          },
        });
        chat.onSessionCreated?.(created.id);
      }
      await sendMessage(chat.initialPrompt!, chat.pinnedAttachments, { attachmentsMode: 'pinned', systemPreamble: chat.systemPreamble });
      setInput('');
    };

    run().catch(() => {
      seededOnceRef.current = false;
    });
  }, [
    chat.autoSendInitialPrompt,
    chat.initialPrompt,
    chat.pinnedAttachments,
    chat.sessionMetadata,
    chat.sessionTopicId,
    chat.systemPreamble,
    createSession,
    isLoading,
    isStreaming,
    messages.length,
    scopeKey,
    sendMessage,
    session,
  ]);

  const handleInlineOpenArtifact = (payload: ParsedArtifactPayload) => {
    handleArtifactComplete(payload);
  };

  const handleInvokeTool = useCallback(
    async (tool: ContextStudioTool) => {
      if (!chat.onInvokeTool) return;
      if (activeTool) return;
      setActiveTool(tool);
      try {
        await chat.onInvokeTool(tool, {
          scopeKey,
          sessionId: session?.id,
          pinnedItems: pinnedContext?.items || [],
        });
      } finally {
        setActiveTool(null);
      }
    },
    [activeTool, chat, pinnedContext?.items, scopeKey, session?.id]
  );

  /* Chat messages list (shared between split and chat-only) */
  const chatMessages = (
    <div className="min-h-0 flex-1 overflow-y-auto bg-[hsl(var(--chat-bg,30_25%_98%))]">
      {messages.map((msg, index) => (
        <ChatMessage
          key={msg.id}
          message={msg}
          isStreaming={isStreaming && index === messages.length - 1 && msg.role === 'assistant'}
          userInitials={userInitials}
          assistantAvatar="logo"
          onOpenArtifact={handleInlineOpenArtifact}
        />
      ))}
      <div ref={endRef} />
    </div>
  );

  return (
    <div className={cn('context-studio bg-[hsl(var(--chat-bg,30_25%_98%))]', layout.variant === 'fullpage' ? 'h-screen' : 'h-full')}>
      <div className="flex h-full flex-col">
        {/* Header */}
        <header className="flex items-center justify-between border-b border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-5 py-3 shadow-[var(--chat-shadow-sm)]">
          <div className="flex min-w-0 items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-[hsl(var(--chat-surface,0_0%_100%))] shadow-[var(--chat-shadow-sm)] ring-1 ring-[hsl(var(--chat-border,0_0%_90%))]">
              <StimulirLogo size={22} />
            </div>
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold tracking-tight text-foreground">
                {workspace.title}
              </p>
              {workspace.subtitle && (
                <p className="truncate text-[11px] font-medium text-[hsl(var(--chat-muted,30_10%_55%))]/60">
                  {workspace.subtitle}
                </p>
              )}
            </div>
          </div>
          <div className="flex items-center gap-2">
            {workspace.rightControls}
            {artifacts.length > 0 && (
              <div ref={artifactMenuRef} className="relative">
                <button
                  type="button"
                  onClick={() => setArtifactMenuOpen((v) => !v)}
                  className="rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-3 py-1.5 text-xs font-medium text-foreground shadow-[var(--chat-shadow-sm)] transition-all hover:shadow-[var(--chat-shadow-md)] hover:border-[hsl(var(--chat-accent,27_55%_63%))]/30"
                >
                  Artifacts ({artifacts.length})
                </button>
                {artifactMenuOpen && (
                  <div className="absolute right-0 top-[calc(100%+8px)] z-50 w-[320px] overflow-hidden rounded-2xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] shadow-[var(--chat-shadow-lg)]">
                    <div className="border-b border-[hsl(var(--chat-border,30_15%_90%))] px-4 py-2.5">
                      <p className="text-xs font-semibold text-foreground">Artifacts</p>
                      <p className="text-[11px] font-medium text-[hsl(var(--chat-muted,30_10%_55%))]/70">
                        Latest first
                      </p>
                    </div>
                    <div className="max-h-[360px] overflow-auto">
                      {artifacts.map((artifact) => (
                        <div
                          key={artifact.id}
                          className={cn(
                            'px-4 py-3 transition-colors hover:bg-[hsl(var(--chat-bg,0_0%_98%))]',
                            openArtifactId === artifact.id && 'bg-[hsl(var(--chat-accent-soft,28_30%_95%))]/60'
                          )}
                        >
                          <button
                            type="button"
                            onClick={() => {
                              openArtifact(artifact.id);
                              setArtifactMenuOpen(false);
                            }}
                            className="w-full text-left"
                          >
                            <div className="flex items-start justify-between gap-3">
                              <div className="min-w-0 flex-1">
                                <p className="truncate text-[13px] font-semibold text-foreground">
                                  {artifact.title}
                                </p>
                                <p className="truncate text-[11px] font-medium text-[hsl(var(--chat-muted,30_10%_55%))]/70">
                                  {artifact.type} · v{artifact.version}
                                </p>
                              </div>
                              <p className="flex-shrink-0 text-[11px] font-medium text-[hsl(var(--chat-muted,30_10%_55%))]/55">
                                {new Date(artifact.updatedAt).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                              </p>
                            </div>
                          </button>
                          {onPinArtifactToContext ? (
                            <div className="mt-2 flex justify-end">
                              <button
                                type="button"
                                onClick={() => onPinArtifactToContext(artifact)}
                                className="rounded-lg border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-2 py-1 text-[11px] font-semibold text-foreground hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]"
                              >
                                Pin To Context
                              </button>
                            </div>
                          ) : null}
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
            {workspace.onExit && (
              <button
                type="button"
                onClick={workspace.onExit}
                className="inline-flex h-8 w-8 items-center justify-center rounded-xl text-[hsl(var(--chat-muted,30_10%_55%))] hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] hover:text-foreground transition-colors"
                aria-label="Close"
                title="Close"
              >
                <X className="h-4 w-4" />
              </button>
            )}
          </div>
        </header>

        {/* Main content */}
        <div className="min-h-0 flex-1">
          {mode === 'artifact_fullscreen' && openArtifactRecord ? (
            <ArtifactFullscreen
              artifact={openArtifactRecord}
              onExit={() => setMode('split_artifact')}
              onClose={closeArtifact}
            />
          ) : openSplit ? (
            <Group
              id="context-studio-split"
              orientation="horizontal"
              className="h-full"
              defaultLayout={{
                chat: splitRatio * 100,
                artifact: (1 - splitRatio) * 100,
              }}
              onLayoutChanged={(layout) => {
                const chat = (layout as any).chat;
                if (typeof chat === 'number' && Number.isFinite(chat)) {
                  setSplitRatio(chat / 100);
                }
              }}
            >
              <Panel id="chat" minSize="22" maxSize="78" className="min-h-0">
                <div className="flex h-full min-h-0 flex-col">
                  {chatMessages}
                  <ChatInputArea
                    pinnedItems={pinnedContext?.items || []}
                    onRemovePinnedItem={pinnedContext?.onRemoveItem}
                    onClearPinnedItems={pinnedContext?.onClear}
                    pinnedTrayCollapsed={pinnedTrayCollapsed}
                    onTogglePinnedTray={() => setPinnedTrayCollapsed(!pinnedTrayCollapsed)}
                    input={input}
                    setInput={setInput}
                    handleSend={handleSend}
                    isLoading={isLoading}
                    availableTools={chat.availableTools}
                    onInvokeTool={handleInvokeTool}
                    activeTool={activeTool}
                  />
                </div>
              </Panel>
              <Separator className="group relative h-full w-5 cursor-col-resize touch-none bg-transparent">
                <div className="pointer-events-none absolute inset-y-0 left-1/2 w-px -translate-x-1/2 bg-[hsl(var(--chat-border,30_15%_90%))] transition-colors group-hover:bg-[hsl(var(--chat-accent,27_55%_63%))]/50" />
                <div className="pointer-events-none absolute left-1/2 top-1/2 flex h-12 w-3 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] text-[hsl(var(--chat-muted,30_10%_55%))] shadow-[var(--chat-shadow-sm)] transition-all group-hover:border-[hsl(var(--chat-accent,27_55%_63%))]/40 group-hover:text-[hsl(var(--chat-accent,27_55%_63%))]">
                  <GripVertical className="h-3 w-3" />
                </div>
              </Separator>
              <Panel id="artifact" minSize="22" maxSize="78" className="min-h-0">
                <ArtifactPane
                  artifact={openArtifactRecord}
                  onClose={closeArtifact}
                  onExpand={() => setMode('artifact_fullscreen')}
                />
              </Panel>
            </Group>
          ) : (
            <div className="flex h-full min-h-0 flex-col">
              {chatMessages}
              <ChatInputArea
                pinnedItems={pinnedContext?.items || []}
                onRemovePinnedItem={pinnedContext?.onRemoveItem}
                onClearPinnedItems={pinnedContext?.onClear}
                pinnedTrayCollapsed={pinnedTrayCollapsed}
                onTogglePinnedTray={() => setPinnedTrayCollapsed(!pinnedTrayCollapsed)}
                input={input}
                setInput={setInput}
                handleSend={handleSend}
                isLoading={isLoading}
                availableTools={chat.availableTools}
                onInvokeTool={handleInvokeTool}
                activeTool={activeTool}
              />
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
