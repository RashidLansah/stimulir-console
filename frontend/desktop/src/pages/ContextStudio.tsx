import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useParams, useSearchParams } from 'react-router-dom';
import { GripVertical, Send, Sparkles, X } from 'lucide-react';
import { Group, Panel, Separator } from 'react-resizable-panels';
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
      return 'border-green-300 bg-green-50 text-green-800';
    case 'rejected':
      return 'border-red-300 bg-red-50 text-red-800';
    case 'needs_context':
      return 'border-blue-300 bg-blue-50 text-blue-800';
    default:
      return 'border-border bg-secondary/40 text-foreground';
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

  return (
    <div className="h-screen bg-background">
      <div className="flex h-full flex-col">
        <header className="flex items-center justify-between border-b border-border px-4 py-3">
          <div className="flex min-w-0 items-center gap-3">
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold text-foreground">Context Studio</p>
              <p className="truncate text-xs text-muted-foreground">
                {activeProfile?.name || 'Business'} · Task {taskId} · {monthKey}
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
                className="rounded-md border border-border px-2.5 py-1.5 text-xs font-medium text-foreground hover:bg-secondary"
              >
                Artifacts ({artifacts.length})
              </button>
            )}
            <button
              type="button"
              onClick={handleExitStudio}
              className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-border text-muted-foreground hover:bg-secondary hover:text-foreground"
              aria-label="Exit chat"
              title="Exit chat"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </header>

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
                  <div className="border-b border-border px-3 py-2 text-xs font-medium text-muted-foreground">Agent chat</div>
                  <div className="min-h-0 flex-1 overflow-y-auto">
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
                  <div className="border-t border-border p-3">
                    {frozenContext && frozenContext.tasks.length > 0 && (
                      <div className="mb-3">
                        <p className="mb-2 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                          Attached Tasks ({frozenContext.tasks.length})
                        </p>
                        <div className="-mx-1 flex gap-2 overflow-x-auto px-1 pb-1">
                        {frozenContext.tasks.map((task) => (
                          <div
                            key={task.id}
                            className={`min-w-[240px] max-w-[280px] rounded-xl border p-2 text-xs shadow-sm ${attachmentStatusClasses(task.status)}`}
                          >
                            <div className="mb-1 flex items-center justify-between gap-2">
                              <span className="rounded-full bg-background/70 px-2 py-0.5 font-semibold uppercase tracking-wide">
                                {task.type.replace('_', ' ')}
                              </span>
                              <span className="text-[11px] font-semibold">{task.status.replace('_', ' ')}</span>
                            </div>
                            <p className="line-clamp-2 text-sm font-medium text-foreground">{task.summary}</p>
                            {formatAttachmentAmount(task.amount, task.currency) && (
                              <p className="mt-1 text-xs font-semibold text-foreground/80">
                                {formatAttachmentAmount(task.amount, task.currency)}
                              </p>
                            )}
                          </div>
                        ))}
                        </div>
                      </div>
                    )}
                    <div className="flex items-end gap-2 rounded-2xl border border-border/80 bg-gradient-to-r from-card via-card to-secondary/20 p-2.5 shadow-sm transition-shadow focus-within:shadow-md focus-within:ring-2 focus-within:ring-primary/20">
                      <div className="mb-1 ml-1 inline-flex h-7 w-7 items-center justify-center rounded-full bg-primary/10 text-primary">
                        <Sparkles className="h-3.5 w-3.5" />
                      </div>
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
                        placeholder="Ask about this task, request context, or generate monthly outcomes..."
                        className="max-h-40 min-h-[38px] flex-1 resize-none bg-transparent px-2 py-1.5 text-[15px] text-foreground outline-none placeholder:text-muted-foreground/90"
                      />
                      <button
                        type="button"
                        onClick={handleSend}
                        disabled={isLoading || !input.trim()}
                        className="inline-flex h-9 w-9 items-center justify-center rounded-xl bg-primary text-primary-foreground shadow-sm transition-transform hover:-translate-y-0.5 disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:translate-y-0"
                      >
                        {isLoading ? <Sparkles className="h-4 w-4 animate-pulse" /> : <Send className="h-4 w-4" />}
                      </button>
                    </div>
                  </div>
                </div>
              </Panel>
              <Separator className="group relative h-full w-6 cursor-col-resize touch-none bg-transparent">
                <div className="pointer-events-none absolute inset-y-0 left-1/2 w-px -translate-x-1/2 bg-border/70 transition-colors group-hover:bg-primary/70" />
                <div className="pointer-events-none absolute left-1/2 top-1/2 flex h-16 w-4 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full border border-border bg-card/95 text-muted-foreground shadow-sm transition-all group-hover:border-primary/40 group-hover:text-primary">
                  <GripVertical className="h-4 w-4" />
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
              <div className="border-b border-border px-3 py-2 text-xs font-medium text-muted-foreground">Agent chat</div>
              <div className="min-h-0 flex-1 overflow-y-auto">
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
              <div className="border-t border-border p-3">
                {frozenContext && frozenContext.tasks.length > 0 && (
                  <div className="mb-3">
                    <p className="mb-2 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                      Attached Tasks ({frozenContext.tasks.length})
                    </p>
                    <div className="-mx-1 flex gap-2 overflow-x-auto px-1 pb-1">
                    {frozenContext.tasks.map((task) => (
                      <div
                        key={task.id}
                        className={`min-w-[240px] max-w-[280px] rounded-xl border p-2 text-xs shadow-sm ${attachmentStatusClasses(task.status)}`}
                      >
                        <div className="mb-1 flex items-center justify-between gap-2">
                          <span className="rounded-full bg-background/70 px-2 py-0.5 font-semibold uppercase tracking-wide">
                            {task.type.replace('_', ' ')}
                          </span>
                          <span className="text-[11px] font-semibold">{task.status.replace('_', ' ')}</span>
                        </div>
                        <p className="line-clamp-2 text-sm font-medium text-foreground">{task.summary}</p>
                        {formatAttachmentAmount(task.amount, task.currency) && (
                          <p className="mt-1 text-xs font-semibold text-foreground/80">
                            {formatAttachmentAmount(task.amount, task.currency)}
                          </p>
                        )}
                      </div>
                    ))}
                    </div>
                  </div>
                )}
                <div className="flex items-end gap-2 rounded-2xl border border-border/80 bg-gradient-to-r from-card via-card to-secondary/20 p-2.5 shadow-sm transition-shadow focus-within:shadow-md focus-within:ring-2 focus-within:ring-primary/20">
                  <div className="mb-1 ml-1 inline-flex h-7 w-7 items-center justify-center rounded-full bg-primary/10 text-primary">
                    <Sparkles className="h-3.5 w-3.5" />
                  </div>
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
                    placeholder="Ask about this task, request context, or generate monthly outcomes..."
                    className="max-h-40 min-h-[38px] flex-1 resize-none bg-transparent px-2 py-1.5 text-[15px] text-foreground outline-none placeholder:text-muted-foreground/90"
                  />
                  <button
                    type="button"
                    onClick={handleSend}
                    disabled={isLoading || !input.trim()}
                    className="inline-flex h-9 w-9 items-center justify-center rounded-xl bg-primary text-primary-foreground shadow-sm transition-transform hover:-translate-y-0.5 disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:translate-y-0"
                  >
                    {isLoading ? <Sparkles className="h-4 w-4 animate-pulse" /> : <Send className="h-4 w-4" />}
                  </button>
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
