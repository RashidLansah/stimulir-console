import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useParams, useSearchParams } from 'react-router-dom';
import { GripVertical, Send, X } from 'lucide-react';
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
import { readContextPack, type ContextPack } from '@/lib/agent-chat/context-pack';

function attachmentStatusClasses(status: string): string {
  switch (status) {
    case 'approved':
      return 'border-green-200 bg-green-50 text-green-800';
    case 'rejected':
      return 'border-red-200 bg-red-50 text-red-800';
    case 'needs_context':
      return 'border-blue-200 bg-blue-50 text-blue-800';
    default:
      return 'border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] text-foreground';
  }
}

function formatAttachmentAmount(amount?: number, currency?: string): string | null {
  if (typeof amount !== 'number' || Number.isNaN(amount)) return null;
  const code = currency && /^[A-Za-z]{3}$/.test(currency) ? currency.toUpperCase() : 'USD';
  try {
    return new Intl.NumberFormat('en-US', { style: 'currency', currency: code, maximumFractionDigits: 0 }).format(amount);
  } catch {
    return `${code} ${amount}`;
  }
}

function toMonthKey(year: number, month: number): string {
  return `${year}-${String(month).padStart(2, '0')}`;
}

function makeArtifactId(taskId: string, monthKey: string, parsed: ParsedArtifactPayload): string {
  const base = parsed.identifier || parsed.id || `artifact-${Date.now()}`;
  return `${taskId}:${monthKey}:${base}`;
}

/* Shared: attached tasks + input compositor (used in both split and chat-only modes) */
function ChatInputArea({
  frozenContext,
  input,
  setInput,
  handleSend,
  isLoading,
}: {
  frozenContext: ContextPack | null;
  input: string;
  setInput: (v: string) => void;
  handleSend: () => void;
  isLoading: boolean;
}) {
  return (
    <div className="border-t border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] p-4">
      {frozenContext && frozenContext.tasks.length > 0 && (
        <div className="mx-auto mb-4 max-w-3xl">
          <div className="mb-2.5 flex items-center gap-2">
            <div className="h-px flex-1 bg-[hsl(var(--chat-border,30_15%_90%))]" />
            <span className="text-[11px] font-medium text-[hsl(var(--chat-muted,30_10%_55%))]/60">
              {frozenContext.tasks.length} attached {frozenContext.tasks.length === 1 ? 'task' : 'tasks'}
            </span>
            <div className="h-px flex-1 bg-[hsl(var(--chat-border,30_15%_90%))]" />
          </div>
          <div className="-mx-1 flex gap-2 overflow-x-auto px-1 pb-1 scrollbar-hide">
            {frozenContext.tasks.map((task) => (
              <div
                key={task.id}
                className={cn(
                  "min-w-[220px] max-w-[260px] rounded-2xl border p-3 text-xs shadow-[var(--chat-shadow-sm)]",
                  attachmentStatusClasses(task.status)
                )}
              >
                <div className="mb-1.5 flex items-center justify-between gap-2">
                  <span className="rounded-lg bg-background/60 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider">
                    {task.type.replace('_', ' ')}
                  </span>
                  <span className="text-[10px] font-semibold capitalize">{task.status.replace('_', ' ')}</span>
                </div>
                <p className="line-clamp-2 text-[13px] font-medium leading-snug text-foreground">{task.summary}</p>
                {formatAttachmentAmount(task.amount, task.currency) && (
                  <p className="mt-1.5 text-xs font-semibold text-foreground/70">
                    {formatAttachmentAmount(task.amount, task.currency)}
                  </p>
                )}
              </div>
            ))}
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
            style={{ fontFamily: 'var(--font-chat)' }}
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

export function ContextStudio() {
  const { taskId = 'unknown-task' } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const [input, setInput] = useState('');
  const seededOnceRef = useRef(false);
  const [frozenContext, setFrozenContext] = useState<ContextPack | null>(null);
  const [lastParsedMessageIds, setLastParsedMessageIds] = useState<Set<string>>(new Set());
  const endRef = useRef<HTMLDivElement | null>(null);
  const { activeProfile } = useBusiness();

  const { monthScope, setMonthScope } = useScopeStore();
  const {
    mode,
    splitRatio,
    openArtifactId,
    setSplitRatio,
    setMode,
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
  const seed = searchParams.get('seed') || '';
  const prompt = searchParams.get('prompt') || '';
  const ctxRef = searchParams.get('ctxRef') || '';
  const sessionRef = searchParams.get('session') || '';
  const fallbackTaskCount = taskId && taskId !== 'unknown-task' ? 1 : 0;
  const artifacts = getArtifactsForScope(scopeKey);

  useEffect(() => {
    if (!ctxRef) return;
    const pack = readContextPack(ctxRef);
    if (pack) setFrozenContext(pack);
  }, [ctxRef]);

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

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  useEffect(() => {
    if (!sessionRef) return;
    loadSession(sessionRef).catch(() => {
      const next = new URLSearchParams(searchParams);
      next.delete('session');
      setSearchParams(next, { replace: true });
    });
  }, [sessionRef, loadSession, searchParams, setSearchParams]);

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
      await createSession('chat', {
        topicId: taskId,
        metadata: {
          domain: frozenContext?.domain || 'finance_ops',
          threadType: frozenContext?.threadType || 'task_thread',
          operationType: frozenContext?.operationType || 'month_end_close',
          modeContext: frozenContext?.mode || 'swipe',
          monthKey,
          taskCount: frozenContext?.taskCount ?? fallbackTaskCount,
        },
      });
    }

    const text = input;
    setInput('');
    await sendMessage(text, frozenAttachments);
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
      const combined = seed ? `${seed}\n\nUser request: ${prompt}` : prompt;

      if (!session) {
        await createSession('chat', {
          topicId: taskId,
          metadata: {
            domain: frozenContext?.domain || 'finance_ops',
            threadType: frozenContext?.threadType || 'task_thread',
            operationType: frozenContext?.operationType || 'month_end_close',
            modeContext: frozenContext?.mode || 'swipe',
            monthKey,
            taskCount: frozenContext?.taskCount ?? fallbackTaskCount,
          },
        });
      }
      await sendMessage(combined, frozenAttachments);
      setInput('');
    };

    run().catch(() => {
      seededOnceRef.current = false;
    });
  }, [prompt, seed, messages.length, isLoading, isStreaming, session, createSession, sendMessage, taskId, frozenContext, monthKey, frozenAttachments, fallbackTaskCount]);

  const handleInlineOpenArtifact = (payload: ParsedArtifactPayload) => {
    handleArtifactComplete(payload);
  };

  const openSplit = mode === 'split_artifact' && !!openArtifactId && !!openArtifactRecord;

  const handleExitStudio = useCallback(() => {
    setMode('chat_only');
    closeArtifact();
    const origin = window.location.origin && window.location.origin !== 'null' ? window.location.origin : '';
    window.location.assign(`${origin}/`);
  }, [closeArtifact, setMode]);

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
            <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-gradient-to-br from-[hsl(var(--chat-accent,27_55%_63%))] to-[hsl(27,45%,55%)] text-white text-sm font-bold">
              S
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
              <button
                type="button"
                onClick={() => {
                  const latest = artifacts[0];
                  if (latest) openArtifact(latest.id);
                }}
                className="rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-3 py-1.5 text-xs font-medium text-foreground shadow-[var(--chat-shadow-sm)] transition-all hover:shadow-[var(--chat-shadow-md)] hover:border-[hsl(var(--chat-accent,27_55%_63%))]/30"
              >
                Artifacts ({artifacts.length})
              </button>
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
              onClose={handleExitStudio}
            />
          ) : openSplit ? (
            <Group orientation="horizontal" className="h-full">
              <Panel
                defaultSize={splitRatio * 100}
                minSize={22}
                onResize={(size: unknown) => {
                  const raw =
                    typeof size === 'number'
                      ? size
                      : (size as { asPercentage?: number } | null | undefined)?.asPercentage;
                  if (typeof raw === 'number' && Number.isFinite(raw)) {
                    setSplitRatio(raw / 100);
                  }
                }}
                className="min-h-0"
              >
                <div className="flex h-full min-h-0 flex-col">
                  {chatMessages}
                  <ChatInputArea
                    frozenContext={frozenContext}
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
              <Panel defaultSize={(1 - splitRatio) * 100} minSize={22} className="min-h-0">
                <ArtifactPane
                  artifact={openArtifactRecord}
                  onClose={handleExitStudio}
                  onExpand={() => setMode('artifact_fullscreen')}
                />
              </Panel>
            </Group>
          ) : (
            <div className="flex h-full min-h-0 flex-col">
              {chatMessages}
              <ChatInputArea
                frozenContext={frozenContext}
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
