import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useParams, useSearchParams } from 'react-router-dom';
import { ChevronsDown, ChevronsUp, GripVertical, Send, X } from 'lucide-react';
import { Group, Panel, Separator } from 'react-resizable-panels';
import { cn } from '@/lib/utils';
import { ChatMessage } from '@/components/agent-chat/ChatMessage';
import { ArtifactPane, ArtifactFullscreen } from '@/components/context-studio/ArtifactPane';
import { MonthYearSelector } from '@/components/layout/MonthYearSelector';
import { useAgentChat } from '@/lib/hooks/useAgentChat';
import { useContextStudioStore } from '@/lib/stores/context-studio-store';
import { useScopeStore } from '@/lib/stores/scope-store';
import { parseArtifactsFromText, toArtifactType } from '@/lib/artifacts/parser';
import type { ParsedArtifactPayload, ArtifactRecord } from '@/lib/types/artifacts';
import type { ChatAttachment } from '@/lib/types/agent-chat';
import { useBusiness } from '@/lib/business-context';
import { readContextPack, type ContextPack, type ContextTaskAttachment } from '@/lib/agent-chat/context-pack';
import { useAuth } from '@/lib/auth/auth-context';
import { StimulirLogo } from '@/components/brand/StimulirLogo';
import { TaskCardMini } from '@/components/tasks/TaskCardMini';

function toMonthKey(year: number, month: number): string {
  return `${year}-${String(month).padStart(2, '0')}`;
}

function makeArtifactId(taskId: string, monthKey: string, parsed: ParsedArtifactPayload): string {
  const base = parsed.identifier || parsed.id || `artifact-${Date.now()}`;
  return `${taskId}:${monthKey}:${base}`;
}

function initialsFromUser(user: { email?: string | null; user_metadata?: Record<string, unknown> } | null): string {
  const md = (user?.user_metadata || {}) as Record<string, unknown>;
  const fullName = typeof md.full_name === 'string' ? md.full_name.trim() : '';
  const raw =
    fullName ||
    (typeof user?.email === 'string' ? user.email.split('@')[0] : '') ||
    '';
  const parts = raw
    .replace(/[^a-zA-Z0-9\s]+/g, ' ')
    .trim()
    .split(/\s+/)
    .filter(Boolean);

  if (parts.length === 0) return 'U';
  const a = parts[0]?.[0] || '';
  const b = parts.length > 1 ? parts[1]?.[0] || '' : (parts[0]?.[1] || '');
  const initials = `${a}${b}`.toUpperCase();
  return initials || 'U';
}

/* Shared: attached tasks + input compositor (used in both split and chat-only modes) */
function ChatInputArea({
  pinnedTasks,
  onRemoveTask,
  onClearTasks,
  pinnedTrayCollapsed,
  onTogglePinnedTray,
  input,
  setInput,
  handleSend,
  isLoading,
}: {
  pinnedTasks: ContextTaskAttachment[];
  onRemoveTask: (taskId: string) => void;
  onClearTasks: () => void;
  pinnedTrayCollapsed: boolean;
  onTogglePinnedTray: () => void;
  input: string;
  setInput: (v: string) => void;
  handleSend: () => void;
  isLoading: boolean;
}) {
  const showPinnedTray = pinnedTasks.length > 0;

  return (
    <div className="border-t border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] p-4">
      {showPinnedTray && (
        <div className="mx-auto mb-4 max-w-3xl">
          <div className="mb-2.5 flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 min-w-0">
              <span className="text-[11px] font-semibold text-foreground/80">
                Attached context ({pinnedTasks.length})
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
              <button
                type="button"
                onClick={onClearTasks}
                className="rounded-lg border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-2.5 py-1 text-[11px] font-semibold text-foreground/80 hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] transition-colors"
                title="Clear attached context"
              >
                Clear
              </button>
            </div>
          </div>
          <div
            className={cn(
              '-mx-1 relative px-1 transition-[max-height] duration-200 ease-out',
              pinnedTrayCollapsed ? 'max-h-[32px] overflow-hidden cursor-pointer' : 'max-h-[400px]'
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
              {pinnedTasks.map((task) => (
                <TaskCardMini key={task.id} task={task} onRemove={onRemoveTask} />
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
              "inline-flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-xl transition-all",
              input.trim()
                ? "bg-[hsl(var(--chat-accent,27_55%_63%))] text-white shadow-[var(--chat-shadow-sm)] hover:shadow-[var(--chat-shadow-md)] hover:-translate-y-px active:translate-y-0"
                : "bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))]/40 cursor-not-allowed"
            )}
          >
            {isLoading ? (
              <div className="h-4 w-4 animate-spin rounded-full border-2 border-white/30 border-t-white" />
            ) : (
              <Send className="h-4 w-4" />
            )}
          </button>
        </div>
        <p className="mt-2 text-center text-[11px] text-[hsl(var(--chat-muted,30_10%_55%))]/40">
          Stimulir may make mistakes. Verify important information.
        </p>
      </div>
    </div>
  );
}

interface ContextStudioProps {
  opsDomain?: 'finance' | 'engineering';
}

export function ContextStudio({ opsDomain = 'finance' }: ContextStudioProps) {
  const { taskId = 'unknown-task' } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();

  const seed = searchParams.get('seed') || '';
  const prompt = searchParams.get('prompt') || '';
  const ctxRef = searchParams.get('ctxRef') || '';
  const sessionRef = searchParams.get('session') || '';

  const [input, setInput] = useState('');
  const seededOnceRef = useRef(false);
  const [frozenContext, setFrozenContext] = useState<ContextPack | null>(() => {
    // Important: initialize synchronously to avoid a race where we create a session
    // (and send a seeded prompt) before the ctxRef effect runs. Without this,
    // the user can see an analysis generated from the seed text, but the pinned tray is empty.
    if (!ctxRef) return null;
    if (sessionRef) return null; // prefer session-stored context pack when resuming
    return readContextPack(ctxRef);
  });
  const appliedSessionContextRef = useRef<string | null>(null);
  const [lastParsedMessageIds, setLastParsedMessageIds] = useState<Set<string>>(new Set());
  const [artifactMenuOpen, setArtifactMenuOpen] = useState(false);
  const artifactMenuRef = useRef<HTMLDivElement | null>(null);
  const endRef = useRef<HTMLDivElement | null>(null);
  const { activeProfile } = useBusiness();
  const { user } = useAuth();
  const { monthScope, setMonthScope } = useScopeStore();
  const domainTag = opsDomain === 'engineering' ? 'engineering_ops' : 'finance_ops';
  const opsBasePath = opsDomain === 'engineering' ? '/ops/engineering' : '/ops/finance';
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

  useEffect(() => {
    const paramMonth = searchParams.get('month');
    if (!paramMonth) return;
    const [yy, mm] = paramMonth.split('-').map((v) => Number(v));
    if (yy && mm && mm >= 1 && mm <= 12) {
      setMonthScope({ year: yy, month: mm });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    setMode('chat_only');
    closeArtifact();
  }, [closeArtifact, setMode, taskId]);

  const monthKey = useMemo(() => toMonthKey(monthScope.year, monthScope.month), [monthScope.year, monthScope.month]);
  const scopeKey = useMemo(() => `${taskId}:${monthKey}`, [taskId, monthKey]);
  const fallbackTaskCount = taskId && taskId !== 'unknown-task' ? 1 : 0;
  const artifacts = getArtifactsForScope(scopeKey);
  const userInitials = useMemo(() => initialsFromUser(user), [user]);

  const autoResumeSessionId = useMemo(() => {
    if (sessionRef) return '';
    // If a prompt is explicitly supplied, treat it as "start a new run", not "resume".
    if (prompt) return '';
    try {
      const raw = localStorage.getItem('stimulir_chat_sessions');
      const sessions = raw ? (JSON.parse(raw) as any[]) : [];
      const matches = sessions
        .filter((s) => s?.id && typeof s.id === 'string')
        .filter((s) => s?.metadata?.domain === domainTag)
        .filter((s) => s?.metadata?.topicId === taskId)
        .filter((s) => s?.metadata?.monthKey === monthKey)
        .sort((a, b) => new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime());
      return matches[0]?.id || '';
    } catch {
      return '';
    }
  }, [domainTag, monthKey, prompt, sessionRef, taskId]);

  useEffect(() => {
    if (sessionRef) return;
    if (!autoResumeSessionId) return;
    const next = new URLSearchParams(searchParams);
    next.set('session', autoResumeSessionId);
    setSearchParams(next, { replace: true });
  }, [autoResumeSessionId, searchParams, sessionRef, setSearchParams]);

  useEffect(() => {
    if (!ctxRef) return;
    // If we're resuming an existing session, prefer its stored pinned context over ctxRef.
    if (sessionRef || autoResumeSessionId) return;
    const pack = readContextPack(ctxRef);
    if (pack) setFrozenContext(pack);
  }, [autoResumeSessionId, ctxRef, sessionRef]);

  const handleArtifactComplete = useCallback(
    (payload: ParsedArtifactPayload, sourceMessageId?: string) => {
      const id = makeArtifactId(taskId, monthKey, payload);
      const existing = artifacts.find((a) => a.id === id);
      const artifact: ArtifactRecord = {
        id,
        taskId,
        monthKey,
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
    [artifacts, monthKey, openArtifact, scopeKey, taskId, upsertArtifact]
  );

  useEffect(() => {
    if (searchParams.get('month') === monthKey) return;
    const next = new URLSearchParams(searchParams);
    next.set('month', monthKey);
    setSearchParams(next, { replace: true });
  }, [monthKey, searchParams, setSearchParams]);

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
    autoConnect: true,
    onStreamEvent: (event) => {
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
  });

  const openArtifactRecord = getOpenArtifactForScope(scopeKey);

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
    // Avoid "split mode" with stale openArtifactId when the scope changes.
    if (mode !== 'split_artifact') return;
    if (!openArtifactId) return;
    if (openArtifactRecord) return;
    closeArtifact();
  }, [closeArtifact, mode, openArtifactId, openArtifactRecord, scopeKey]);

  const frozenAttachments: ChatAttachment[] = useMemo(() => {
    if (!frozenContext || frozenContext.tasks.length === 0) return [];
    return frozenContext.tasks.map((task) => ({
      id: task.id,
      type: 'task',
      name: task.summary,
      content: JSON.stringify(task),
      metadata: {
        status: task.status,
        taskType: task.type,
      },
    }));
  }, [frozenContext]);

  const pinnedTasks = frozenContext?.tasks || [];

  const persistContextPackForLocalSession = useCallback(
    (sessionId: string, pack: ContextPack | null) => {
      if (!sessionId || !sessionId.startsWith('local-')) return;
      try {
        const raw = localStorage.getItem('stimulir_chat_sessions');
        const sessions = raw ? (JSON.parse(raw) as any[]) : [];
        const idx = sessions.findIndex((s) => s.id === sessionId);
        if (idx < 0) return;
        sessions[idx] = {
          ...sessions[idx],
          metadata: {
            ...(sessions[idx].metadata || {}),
            contextPack: pack || undefined,
            taskCount: pack ? pack.tasks.length : 0,
          },
          updatedAt: new Date().toISOString(),
        };
        localStorage.setItem('stimulir_chat_sessions', JSON.stringify(sessions));
      } catch {
        // noop
      }
    },
    []
  );

  const handleRemovePinnedTask = useCallback(
    (removeId: string) => {
      if (!frozenContext) return;
      const nextTasks = frozenContext.tasks.filter((t) => t.id !== removeId);
      const next: ContextPack = {
        ...frozenContext,
        tasks: nextTasks,
        taskCount: nextTasks.length,
      };
      setFrozenContext(next);
      if (session?.id) persistContextPackForLocalSession(session.id, next);
    },
    [frozenContext, persistContextPackForLocalSession, session?.id]
  );

  const handleClearPinnedTasks = useCallback(() => {
    if (!frozenContext) return;
    const next: ContextPack = { ...frozenContext, tasks: [], taskCount: 0 };
    setFrozenContext(next);
    if (session?.id) persistContextPackForLocalSession(session.id, next);
  }, [frozenContext, persistContextPackForLocalSession, session?.id]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  useEffect(() => {
    if (!sessionRef) return;
    if (session?.id && session.id === sessionRef) return;
    loadSession(sessionRef).catch(() => {
      const next = new URLSearchParams(searchParams);
      next.delete('session');
      setSearchParams(next, { replace: true });
    });
  }, [session?.id, sessionRef, loadSession, searchParams, setSearchParams]);

  useEffect(() => {
    const storedPack = session?.context?.metadata && (session.context.metadata as any).contextPack;
    if (!storedPack) return;
    if (!session?.id) return;

    // When switching/re-opening sessions, restore pinned context from that session.
    // Avoid repeatedly overwriting user edits (remove/clear) made after load.
    if (appliedSessionContextRef.current === session.id) return;
    setFrozenContext(storedPack as ContextPack);
    appliedSessionContextRef.current = session.id;
  }, [session?.id, session?.context?.metadata]);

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

  const handleSend = async () => {
    if (!input.trim()) return;

    if (!session) {
      const created = await createSession('chat', {
        topicId: taskId,
        metadata: {
          domain: frozenContext?.domain || domainTag,
          threadType: frozenContext?.threadType || 'task_thread',
          operationType: frozenContext?.operationType || (opsDomain === 'engineering' ? 'engineering_delivery' : 'month_end_close'),
          modeContext: frozenContext?.mode || (opsDomain === 'engineering' ? 'kanban' : 'swipe'),
          monthKey,
          taskCount: frozenContext?.taskCount ?? fallbackTaskCount,
          contextPack: frozenContext || undefined,
        },
      });
      const nextParams = new URLSearchParams(searchParams);
      nextParams.set('session', created.id);
      setSearchParams(nextParams, { replace: true });
    }

    const text = input;
    setInput('');
    await sendMessage(text, frozenAttachments, {
      attachmentsMode: 'pinned',
      systemPreamble: messages.length === 0 ? seed : undefined,
    });
  };

  useEffect(() => {
    if (!prompt) return;
    if (messages.length > 0) return;
    setInput(prompt);
  }, [prompt, messages.length]);

  useEffect(() => {
    if (!prompt || seededOnceRef.current) return;
    if (messages.length > 0 || isLoading || isStreaming) return;

    const run = async () => {
      seededOnceRef.current = true;

      if (!session) {
        const created = await createSession('chat', {
          topicId: taskId,
          metadata: {
          domain: frozenContext?.domain || domainTag,
            threadType: frozenContext?.threadType || 'task_thread',
            operationType: frozenContext?.operationType || (opsDomain === 'engineering' ? 'engineering_delivery' : 'month_end_close'),
            modeContext: frozenContext?.mode || (opsDomain === 'engineering' ? 'kanban' : 'swipe'),
            monthKey,
            taskCount: frozenContext?.taskCount ?? fallbackTaskCount,
            contextPack: frozenContext || undefined,
          },
        });
        const nextParams = new URLSearchParams(searchParams);
        nextParams.set('session', created.id);
        setSearchParams(nextParams, { replace: true });
      }
      await sendMessage(prompt, frozenAttachments, { attachmentsMode: 'pinned', systemPreamble: seed });
      setInput('');
    };

    run().catch(() => {
      seededOnceRef.current = false;
    });
  }, [prompt, seed, messages.length, isLoading, isStreaming, session, createSession, sendMessage, taskId, frozenContext, monthKey, frozenAttachments, fallbackTaskCount, domainTag, opsDomain]);

  const handleInlineOpenArtifact = (payload: ParsedArtifactPayload) => {
    handleArtifactComplete(payload);
  };

  const openSplit = mode === 'split_artifact' && !!openArtifactId && !!openArtifactRecord;

  const handleExitStudio = useCallback(() => {
    setMode('chat_only');
    closeArtifact();
    const origin = window.location.origin && window.location.origin !== 'null' ? window.location.origin : '';
    window.location.assign(`${origin}${opsBasePath}`);
  }, [closeArtifact, opsBasePath, setMode]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      const target = event.target as HTMLElement | null;
      if (target && (target.tagName === 'TEXTAREA' || target.tagName === 'INPUT' || target.isContentEditable)) {
        return;
      }
      event.preventDefault();
      handleExitStudio();
    };

    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [handleExitStudio]);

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
    <div className="context-studio h-screen bg-[hsl(var(--chat-bg,30_25%_98%))]">
      <div className="flex h-full flex-col">
        {/* Header */}
        <header className="flex items-center justify-between border-b border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-5 py-3 shadow-[var(--chat-shadow-sm)]">
          <div className="flex min-w-0 items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-[hsl(var(--chat-surface,0_0%_100%))] shadow-[var(--chat-shadow-sm)] ring-1 ring-[hsl(var(--chat-border,0_0%_90%))]">
              <StimulirLogo size={22} />
            </div>
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold tracking-tight text-foreground">
                {activeProfile?.name || 'Stimulir'}
              </p>
              <p className="truncate text-[11px] font-medium text-[hsl(var(--chat-muted,30_10%_55%))]/60">
                {monthKey}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <MonthYearSelector />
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
                        Latest first · {monthKey}
                      </p>
                    </div>
                    <div className="max-h-[360px] overflow-auto">
                      {artifacts.map((artifact) => (
                        <button
                          key={artifact.id}
                          type="button"
                          onClick={() => {
                            openArtifact(artifact.id);
                            setArtifactMenuOpen(false);
                          }}
                          className={cn(
                            'w-full px-4 py-3 text-left transition-colors hover:bg-[hsl(var(--chat-bg,0_0%_98%))]',
                            openArtifactId === artifact.id && 'bg-[hsl(var(--chat-accent-soft,28_30%_95%))]/60'
                          )}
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
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
            <button
              type="button"
              onClick={handleExitStudio}
              className="inline-flex h-8 w-8 items-center justify-center rounded-xl text-[hsl(var(--chat-muted,30_10%_55%))] hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] hover:text-foreground transition-colors"
              aria-label="Close"
              title="Close"
            >
              <X className="h-4 w-4" />
            </button>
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
                const chat = layout.chat;
                if (typeof chat === 'number' && Number.isFinite(chat)) {
                  setSplitRatio(chat / 100);
                }
              }}
            >
              <Panel
                id="chat"
                minSize="22"
                maxSize="78"
                className="min-h-0"
              >
                <div className="flex h-full min-h-0 flex-col">
                  {chatMessages}
                  <ChatInputArea
                    pinnedTasks={pinnedTasks}
                    onRemoveTask={handleRemovePinnedTask}
                    onClearTasks={handleClearPinnedTasks}
                    pinnedTrayCollapsed={pinnedTrayCollapsed}
                    onTogglePinnedTray={() => setPinnedTrayCollapsed(!pinnedTrayCollapsed)}
                    input={input}
                    setInput={setInput}
                    handleSend={handleSend}
                    isLoading={isLoading}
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
                pinnedTasks={pinnedTasks}
                onRemoveTask={handleRemovePinnedTask}
                onClearTasks={handleClearPinnedTasks}
                pinnedTrayCollapsed={pinnedTrayCollapsed}
                onTogglePinnedTray={() => setPinnedTrayCollapsed(!pinnedTrayCollapsed)}
                input={input}
                setInput={setInput}
                handleSend={handleSend}
                isLoading={isLoading}
              />
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
