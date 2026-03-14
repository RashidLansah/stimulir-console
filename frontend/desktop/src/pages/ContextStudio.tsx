import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { MonthYearSelector } from '@/components/layout/MonthYearSelector';
import { useScopeStore } from '@/lib/stores/scope-store';
import { useBusiness } from '@/lib/business-context';
import { readContextPack, type ContextPack } from '@/lib/agent-chat/context-pack';
import type { ChatAttachment } from '@/lib/types/agent-chat';
import { ContextStudio as WorkspaceContextStudio, type ContextStudioPinnedItem } from '@/components/context-studio/ContextStudio';
import { experimentsApi, growthOpsApi, leadsApi } from '@/lib/api/growth';
import { useToast } from '@/components/ui/toaster';
import { useAuth } from '@/lib/auth/auth-context';
import { DeveloperWorker } from '@/components/developer-worker/DeveloperWorker';
import type { TaskHandoffPayload } from '@/lib/types/developer-worker';
import { cn } from '@/lib/utils';
import { HoverTooltip } from '@/components/ui/hover-tooltip';
import { MessageCircle, Plus, Search, X, Wrench } from 'lucide-react';
import { getToolsIntendedForOpsDomain } from '@/lib/context-studio/intended-tools';
import { useBusinessAiAccess } from '@/lib/hooks/useBusinessAiAccess';
import { Badge } from '@/components/ui/badge';
import {
  getHistoryTags,
  getLocalChatHistorySessions,
  LOCAL_CHAT_HISTORY_CHANGED_EVENT,
  type LocalChatHistorySession,
} from '@/lib/agent-chat/history';
import { readOverlayState, writeOverlayState } from '@/lib/ui/popover-continuity';

function toMonthKey(year: number, month: number): string {
  return `${year}-${String(month).padStart(2, '0')}`;
}

function computeContextKey(input: {
  domain: string;
  taskId: string;
  monthKey: string;
  pinnedTaskIds: string[];
  seed?: string;
}): string {
  const ids = [...(input.pinnedTaskIds || [])]
    .map((id) => String(id))
    .filter(Boolean)
    .sort();
  const seed = (input.seed || '').trim();
  return [input.domain, input.taskId, input.monthKey, ids.join(','), seed].join('|');
}

function formatRelativeTime(dateString: string): string {
  const date = new Date(dateString);
  const now = new Date();
  const diffMs = now.getTime() - date.getTime();
  const diffSecs = Math.floor(diffMs / 1000);
  const diffMins = Math.floor(diffSecs / 60);
  const diffHours = Math.floor(diffMins / 60);
  const diffDays = Math.floor(diffHours / 24);

  if (diffSecs < 60) return 'just now';
  if (diffMins < 60) return `${diffMins}m ago`;
  if (diffHours < 24) return `${diffHours}h ago`;
  if (diffDays < 7) return `${diffDays}d ago`;
  return date.toLocaleDateString();
}

interface ContextStudioHistoryButtonProps {
  domain: string;
  monthKey: string;
  fallbackTaskId?: string | null;
  businessProfileId?: string | null;
  activeSessionId?: string;
  onSelectSession: (sessionItem: LocalChatHistorySession) => void;
}

function ContextStudioHistoryButton({
  domain,
  monthKey,
  fallbackTaskId,
  businessProfileId,
  activeSessionId,
  onSelectSession,
}: ContextStudioHistoryButtonProps) {
  const location = useLocation();
  const [isOpen, setIsOpen] = useState(false);
  const [sessions, setSessions] = useState<LocalChatHistorySession[]>([]);
  const [searchQuery, setSearchQuery] = useState('');
  const dropdownRef = useRef<HTMLDivElement | null>(null);
  const continuityHydratedRef = useRef<string | null>(null);
  const continuityStateKey = useMemo(
    () =>
      `stimulir_overlay:context-studio-history:${domain}:${businessProfileId || 'no-profile'}:${monthKey}:${fallbackTaskId || 'workspace'}:${location.pathname}`,
    [businessProfileId, domain, fallbackTaskId, location.pathname, monthKey]
  );

  const refreshSessions = useCallback(() => {
    const profileKey = String(businessProfileId || '').trim();
    const domainSessions = getLocalChatHistorySessions({
      allowedDomains: domain ? [domain] : undefined,
    }).filter((session) => {
      if (!profileKey) return true;
      const sessionProfileKey = String(session.metadata?.businessProfileId || '').trim();
      if (!sessionProfileKey) return true;
      return sessionProfileKey === profileKey;
    });
    const activeScopeSessions = domainSessions.filter((session) => {
      const metadata = session.metadata || {};
      if (String(metadata.monthKey || '').trim() === String(monthKey || '').trim()) return true;
      if (String(metadata.topicId || '').trim() === String(fallbackTaskId || '').trim()) return true;
      return false;
    });
    const orderedSessions =
      activeScopeSessions.length > 0
        ? [...activeScopeSessions, ...domainSessions.filter((session) => !activeScopeSessions.some((active) => active.id === session.id))]
        : domainSessions;
    setSessions(orderedSessions.slice(0, 100));
  }, [businessProfileId, domain, fallbackTaskId, monthKey]);

  useEffect(() => {
    refreshSessions();
  }, [refreshSessions]);

  useEffect(() => {
    if (continuityHydratedRef.current === continuityStateKey) return;
    const persisted = readOverlayState<{
      is_open?: boolean;
      search_query?: string;
    }>(continuityStateKey);
    if (persisted) {
      setIsOpen(Boolean(persisted.is_open));
      if (typeof persisted.search_query === 'string') {
        setSearchQuery(persisted.search_query);
      }
    }
    continuityHydratedRef.current = continuityStateKey;
  }, [continuityStateKey]);

  useEffect(() => {
    if (continuityHydratedRef.current !== continuityStateKey) return;
    writeOverlayState(continuityStateKey, {
      is_open: isOpen,
      search_query: searchQuery,
    });
  }, [continuityStateKey, isOpen, searchQuery]);

  const filteredSessions = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    if (!query) return sessions;

    return sessions.filter((sessionItem) => {
      const haystack = [
        sessionItem.title,
        sessionItem.metadata?.summary,
        ...getHistoryTags(sessionItem),
      ]
        .filter(Boolean)
        .join(' ')
        .toLowerCase();
      return haystack.includes(query);
    });
  }, [searchQuery, sessions]);

  const visibleSessions = useMemo(
    () => (searchQuery.trim() ? filteredSessions : filteredSessions.slice(0, 12)),
    [filteredSessions, searchQuery]
  );

  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target as Node)) {
        setIsOpen(false);
      }
    };

    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  useEffect(() => {
    const handleRefresh = () => refreshSessions();
    const handleVisibilityChange = () => {
      if (document.visibilityState === 'visible') {
        refreshSessions();
      }
    };

    window.addEventListener(LOCAL_CHAT_HISTORY_CHANGED_EVENT, handleRefresh as EventListener);
    window.addEventListener('storage', handleRefresh);
    document.addEventListener('visibilitychange', handleVisibilityChange);

    return () => {
      window.removeEventListener(LOCAL_CHAT_HISTORY_CHANGED_EVENT, handleRefresh as EventListener);
      window.removeEventListener('storage', handleRefresh);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
    };
  }, [refreshSessions]);

  const badgeLabel = sessions.length > 99 ? '99+' : `${sessions.length}`;

  return (
    <div ref={dropdownRef} className="relative">
      <HoverTooltip
        content={sessions.length > 0 ? 'Recent chats in this domain' : 'No saved chats in this domain yet'}
        side="bottom"
        bubbleClassName="max-w-none whitespace-nowrap"
      >
        <button
          type="button"
          onClick={() => setIsOpen((value) => !value)}
          aria-label="Open recent chat history"
          aria-expanded={isOpen}
          className="relative inline-flex h-10 w-10 items-center justify-center rounded-xl border border-border bg-card text-foreground transition-colors hover:bg-secondary/60"
        >
          <MessageCircle className="h-4 w-4 text-primary" />
          {sessions.length > 0 ? (
            <span className="absolute -right-1 -top-1 inline-flex min-w-5 items-center justify-center rounded-full bg-red-500 px-1 py-0.5 text-[10px] font-semibold leading-none text-white shadow-sm">
              {badgeLabel}
            </span>
          ) : null}
        </button>
      </HoverTooltip>

      {isOpen ? (
        <div className="absolute right-0 top-[calc(100%+8px)] z-50 w-[min(420px,calc(100vw-24px))] overflow-hidden rounded-2xl border border-border bg-card shadow-[var(--chat-shadow-lg)]">
          <div className="border-b border-border px-4 py-3">
            <p className="text-xs font-semibold uppercase tracking-[0.28em] text-[hsl(var(--chat-muted,30_10%_55%))]">
              Recent Chats
            </p>
            <p className="mt-1 text-sm font-medium text-foreground">
              {sessions.length > 0 ? `${sessions.length} saved chat${sessions.length === 1 ? '' : 's'}` : 'No saved chats yet'}
            </p>
          </div>

          {sessions.length === 0 ? (
            <div className="px-4 py-5 text-sm text-muted-foreground">
              Start a chat in this domain and it will appear here.
            </div>
          ) : (
            <>
              <div className="border-b border-border px-4 py-3">
                <label className="relative block">
                  <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                  <input
                    type="search"
                    value={searchQuery}
                    onChange={(event) => setSearchQuery(event.target.value)}
                    placeholder="Search saved chats"
                    aria-label="Search saved chats"
                    className="h-10 w-full rounded-xl border border-border bg-background pl-9 pr-3 text-sm text-foreground outline-none transition-colors placeholder:text-muted-foreground/70 focus:border-primary/40"
                  />
                </label>
              </div>
              <div className="max-h-[420px] overflow-y-auto">
                {visibleSessions.length === 0 ? (
                  <div className="px-4 py-5 text-sm text-muted-foreground">
                    No chats match "{searchQuery.trim()}".
                  </div>
                ) : null}
                {visibleSessions.map((sessionItem) => {
                  const isActive = activeSessionId === sessionItem.id;
                  const tags = getHistoryTags(sessionItem).slice(0, 3);

                  return (
                    <button
                      key={sessionItem.id}
                      type="button"
                      onClick={() => {
                        onSelectSession(sessionItem);
                        setIsOpen(false);
                      }}
                      className={cn(
                        'w-full border-b border-border/70 px-4 py-3 text-left transition-colors last:border-b-0 hover:bg-secondary/40',
                        isActive && 'bg-[hsl(var(--chat-accent-soft,28_30%_95%))]/70'
                      )}
                    >
                      <div className="flex items-start justify-between gap-3">
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-2">
                            <p className="truncate text-[13px] font-semibold text-foreground">
                              {sessionItem.title || 'Untitled chat'}
                            </p>
                            {isActive ? (
                              <span className="rounded-full bg-primary/10 px-1.5 py-0.5 text-[10px] font-semibold text-primary">
                                Open
                              </span>
                            ) : null}
                          </div>
                          {sessionItem.metadata?.summary ? (
                            <p className="mt-1 truncate text-[11px] text-muted-foreground">
                              {sessionItem.metadata.summary}
                            </p>
                          ) : null}
                          <div className="mt-2 flex flex-wrap items-center gap-1.5">
                            <span className="rounded-full bg-secondary/70 px-2 py-0.5 text-[10px] font-medium text-muted-foreground">
                              {sessionItem.messageCount} messages
                            </span>
                            {tags.map((tag) => (
                              <span
                                key={`${sessionItem.id}:${tag}`}
                                className="rounded-full bg-[hsl(var(--chat-accent-soft,27_40%_94%))] px-2 py-0.5 text-[10px] font-medium text-[hsl(var(--chat-muted,30_10%_45%))]"
                              >
                                {tag}
                              </span>
                            ))}
                          </div>
                        </div>
                        <div className="flex-shrink-0 text-right">
                          <p className="text-[11px] font-medium text-muted-foreground">
                            {formatRelativeTime(sessionItem.updatedAt)}
                          </p>
                          <p className="mt-1 text-[10px] text-muted-foreground/80">
                            {new Date(sessionItem.updatedAt).toLocaleDateString([], {
                              day: '2-digit',
                              month: 'short',
                            })}
                          </p>
                        </div>
                      </div>
                    </button>
                  );
                })}
              </div>
              {!searchQuery.trim() && sessions.length > visibleSessions.length ? (
                <div className="border-t border-border px-4 py-2 text-[11px] text-muted-foreground">
                  Showing the latest {visibleSessions.length}. Use search to find older chats in this scope.
                </div>
              ) : null}
            </>
          )}
        </div>
      ) : null}
    </div>
  );
}

interface ContextStudioProps {
  opsDomain?: 'finance' | 'engineering' | 'growth';
  defaultThreadType?: 'task' | 'workspace';
}

/**
 * ContextStudio (route wrapper)
 *
 * This is intentionally thin: it maps route/query params and Finance/Engineering
 * task-context semantics onto the generalized, workspace-agnostic Context Studio
 * component in `frontend/desktop/src/components/context-studio/ContextStudio.tsx`.
 */
export function ContextStudio({ opsDomain = 'finance', defaultThreadType = 'task' }: ContextStudioProps) {
  const { taskId: routeTaskId = '' } = useParams();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();

  const requestedThreadType = String(searchParams.get('thread') || '').trim();
  const threadType: 'task' | 'workspace' =
    defaultThreadType === 'workspace' || requestedThreadType === 'workspace' ? 'workspace' : 'task';
  const freshToken = String(searchParams.get('fresh') || '').trim();
  const seed = searchParams.get('seed') || '';
  const prompt = searchParams.get('prompt') || '';
  const autoStartVoice = ['1', 'true', 'yes', 'on'].includes(
    String(searchParams.get('voice') || '').trim().toLowerCase()
  );
  const ctxRef = searchParams.get('ctxRef') || '';
  const sessionRef = searchParams.get('session') || '';

  const { activeProfile } = useBusiness();
  const { loading: aiAccessLoading, isWorkspaceAccessible, isWorkerActionable, getFeature } = useBusinessAiAccess();
  const { addToast } = useToast();
  const { session } = useAuth();
  const { monthScope, setMonthScope } = useScopeStore();

  const domainTag = opsDomain === 'engineering' ? 'engineering_ops' : opsDomain === 'growth' ? 'growth_ops' : 'finance_ops';
  const opsBasePath = opsDomain === 'engineering' ? '/ops/engineering' : opsDomain === 'growth' ? '/ops/growth' : '/ops/finance';
  const toolsIntended = useMemo(() => getToolsIntendedForOpsDomain(opsDomain), [opsDomain]);
  const growthAvailableTools = useMemo(() => {
    if (opsDomain !== 'growth') return undefined;
    const tools: Array<'growth_radar' | 'growth_experiment' | 'growth_apply_lead'> = [];
    if (isWorkerActionable('growth_radar')) tools.push('growth_radar');
    if (isWorkerActionable('market_simulation')) tools.push('growth_experiment');
    if (isWorkerActionable('growth_worker')) tools.push('growth_apply_lead');
    return tools;
  }, [isWorkerActionable, opsDomain]);
  const contextStudioPreview = Boolean(getFeature('context_studio')?.is_preview);

  // Keep month scope in sync with URL (preserves existing deep links).
  useEffect(() => {
    const paramMonth = searchParams.get('month');
    if (!paramMonth) return;
    const [yy, mm] = paramMonth.split('-').map((v) => Number(v));
    if (yy && mm && mm >= 1 && mm <= 12) {
      setMonthScope({ year: yy, month: mm });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const monthKey = useMemo(() => toMonthKey(monthScope.year, monthScope.month), [monthScope.year, monthScope.month]);
  const sessionTopicId = useMemo(() => {
    if (threadType === 'workspace') {
      return `workspace:${domainTag}:${activeProfile?.id || 'global'}:${monthKey}`;
    }
    return routeTaskId || 'unknown-task';
  }, [activeProfile?.id, domainTag, monthKey, routeTaskId, threadType]);
  const scopeKey = useMemo(
    () => (threadType === 'workspace' ? sessionTopicId : `${sessionTopicId}:${monthKey}`),
    [monthKey, sessionTopicId, threadType]
  );
  const contextPersistKey = useMemo(() => {
    const profileKey = activeProfile?.id || 'no-profile';
    return `stimulir_context_pins:${opsDomain}:${profileKey}:${scopeKey}`;
  }, [activeProfile?.id, opsDomain, scopeKey]);

  // Mirror existing behavior: ensure `month=` is always present.
  useEffect(() => {
    if (searchParams.get('month') === monthKey) return;
    const next = new URLSearchParams(searchParams);
    next.set('month', monthKey);
    setSearchParams(next, { replace: true });
  }, [monthKey, searchParams, setSearchParams]);

  const [frozenContext, setFrozenContext] = useState<ContextPack | null>(() => {
    if (sessionRef) return null; // prefer session-stored context pack when resuming
    if (!ctxRef) {
      try {
        const raw = localStorage.getItem(contextPersistKey);
        return raw ? (JSON.parse(raw) as ContextPack) : null;
      } catch {
        return null;
      }
    }
    const pack = readContextPack(ctxRef);
    if (pack) return pack;
    try {
      const raw = localStorage.getItem(contextPersistKey);
      return raw ? (JSON.parse(raw) as ContextPack) : null;
    } catch {
      return null;
    }
  });

  // Apply ctxRef when present and not resuming an existing session.
  useEffect(() => {
    if (!ctxRef) return;
    if (sessionRef) return;
    const pack = readContextPack(ctxRef);
    if (pack) {
      setFrozenContext(pack);
      return;
    }
    try {
      const raw = localStorage.getItem(contextPersistKey);
      setFrozenContext(raw ? (JSON.parse(raw) as ContextPack) : null);
    } catch {
      setFrozenContext(null);
    }
  }, [contextPersistKey, ctxRef, sessionRef]);

  useEffect(() => {
    if (ctxRef || sessionRef) return;
    try {
      const raw = localStorage.getItem(contextPersistKey);
      setFrozenContext(raw ? (JSON.parse(raw) as ContextPack) : null);
    } catch {
      setFrozenContext(null);
    }
  }, [contextPersistKey, ctxRef, sessionRef]);

  useEffect(() => {
    if (!frozenContext) {
      try {
        localStorage.removeItem(contextPersistKey);
      } catch {
        // noop
      }
      return;
    }
    try {
      localStorage.setItem(contextPersistKey, JSON.stringify(frozenContext));
    } catch {
      // noop
    }
  }, [contextPersistKey, frozenContext]);

  const pinnedTasks = frozenContext?.tasks || [];
  const [devWorkerOpen, setDevWorkerOpen] = useState(false);
  const [devWorkerHandoff, setDevWorkerHandoff] = useState<TaskHandoffPayload | null>(null);
  const [devWorkerNonce, setDevWorkerNonce] = useState(0);

  const devWorkerChatSessionId = useMemo(() => {
    const userId = session?.user?.id || 'anonymous';
    const profileId = activeProfile?.id || 'no-profile';
    return `engineering-dev:${userId}:${profileId}:${sessionTopicId}`;
  }, [activeProfile?.id, session?.user?.id, sessionTopicId]);

  const triggerDevWorkerHandoff = useCallback(() => {
    if (opsDomain !== 'engineering' || threadType !== 'task') return;
    const primary =
      pinnedTasks.find((t) => t.id === routeTaskId) ||
      pinnedTasks[0] ||
      null;
    const summary = primary?.summary || `Engineering task ${routeTaskId}`;
    const status = (primary?.status || 'pending') as any;
    const taskType = (primary?.type || 'engineering_linear_issue') as any;

    setDevWorkerHandoff({
      task_id: routeTaskId,
      summary,
      status,
      lane: 'executing',
      business_profile_id: activeProfile?.id || undefined,
      task_type: taskType,
    });
    setDevWorkerNonce((v) => v + 1);
    setDevWorkerOpen(true);
    addToast('Sent task context to Developer Worker', 'success', 2000);
  }, [activeProfile?.id, addToast, opsDomain, pinnedTasks, routeTaskId, threadType]);

  const contextKey = useMemo(() => {
    return computeContextKey({
      domain: frozenContext?.domain || domainTag,
      taskId: sessionTopicId,
      monthKey,
      pinnedTaskIds: pinnedTasks.map((t) => t.id),
      seed,
    });
  }, [domainTag, frozenContext?.domain, monthKey, pinnedTasks, seed, sessionTopicId]);

  // Auto-resume most recent matching session (same logic as legacy ContextStudio).
  const autoResumeSessionId = useMemo(() => {
    if (sessionRef) return '';
    if (freshToken) return '';
    if (prompt) return ''; // prompt implies "start new run", not resume
    try {
      const raw = localStorage.getItem('stimulir_chat_sessions');
      const sessions = raw ? (JSON.parse(raw) as any[]) : [];

      const sessionContextKey = (s: any): string => {
        if (typeof s?.metadata?.contextKey === 'string' && s.metadata.contextKey) {
          return s.metadata.contextKey;
        }
        const pack = s?.metadata?.contextPack;
        if (!pack || !Array.isArray(pack.tasks)) return '';
        return computeContextKey({
          domain: pack.domain || s?.metadata?.domain || domainTag,
          taskId: s?.metadata?.topicId || sessionTopicId,
          monthKey: pack.monthKey || s?.metadata?.monthKey || monthKey,
          pinnedTaskIds: pack.tasks.map((t: any) => t?.id).filter(Boolean),
          seed: pack.seed,
        });
      };

      const matches = sessions
        .filter((s) => s?.id && typeof s.id === 'string')
        .filter((s) => s?.metadata?.domain === domainTag)
        .filter((s) => s?.metadata?.topicId === sessionTopicId)
        .filter((s) => s?.metadata?.monthKey === monthKey)
        .filter((s) => (ctxRef ? sessionContextKey(s) === contextKey : true))
        .sort((a, b) => new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime());
      return matches[0]?.id || '';
    } catch {
      return '';
    }
  }, [contextKey, ctxRef, domainTag, freshToken, monthKey, prompt, sessionRef, sessionTopicId]);

  useEffect(() => {
    if (sessionRef) return;
    if (!autoResumeSessionId) return;
    const next = new URLSearchParams(searchParams);
    next.set('session', autoResumeSessionId);
    setSearchParams(next, { replace: true });
  }, [autoResumeSessionId, searchParams, sessionRef, setSearchParams]);

  const persistContextPackForLocalSession = useCallback((sessionId: string, pack: ContextPack | null) => {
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
          contextKey: pack
            ? computeContextKey({
                domain: pack.domain || sessions[idx]?.metadata?.domain || domainTag,
                taskId: sessions[idx]?.metadata?.topicId || sessionTopicId,
                monthKey: pack.monthKey || sessions[idx]?.metadata?.monthKey || monthKey,
                pinnedTaskIds: pack.tasks.map((t) => t.id),
                seed: pack.seed,
              })
            : undefined,
          contextPack: pack || undefined,
          taskCount: pack ? pack.tasks.length : 0,
        },
        updatedAt: new Date().toISOString(),
      };
      localStorage.setItem('stimulir_chat_sessions', JSON.stringify(sessions));
    } catch {
      // noop
    }
  }, [domainTag, monthKey, sessionTopicId]);

  const pinnedItems: ContextStudioPinnedItem[] = useMemo(() => {
    return pinnedTasks.map((t) => ({
      id: t.id,
      title: t.summary,
      subtitle: `${t.status || 'unknown'}${t.type ? ` · ${t.type}` : ''}`,
      json: t,
    }));
  }, [pinnedTasks]);

  const pinnedAttachments: ChatAttachment[] = useMemo(() => {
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
      if (sessionRef) persistContextPackForLocalSession(sessionRef, next);
    },
    [frozenContext, persistContextPackForLocalSession, sessionRef]
  );

  const handleClearPinnedTasks = useCallback(() => {
    if (!frozenContext) return;
    const next: ContextPack = { ...frozenContext, tasks: [], taskCount: 0 };
    setFrozenContext(next);
    if (sessionRef) persistContextPackForLocalSession(sessionRef, next);
  }, [frozenContext, persistContextPackForLocalSession, sessionRef]);

  const handleExitStudio = useCallback(() => {
    const origin = window.location.origin && window.location.origin !== 'null' ? window.location.origin : '';
    window.location.assign(`${origin}${opsBasePath}`);
  }, [opsBasePath]);

  const handleStartNewChat = useCallback(() => {
    const next = new URLSearchParams(searchParams);
    next.delete('session');
    next.delete('prompt');
    next.set('fresh', Date.now().toString());
    if (threadType === 'workspace') {
      next.set('thread', 'workspace');
    } else {
      next.delete('thread');
    }
    setSearchParams(next);
  }, [searchParams, setSearchParams, threadType]);

  const handleSelectHistorySession = useCallback(
    (sessionItem: LocalChatHistorySession) => {
      if (!sessionItem?.id) return;
      const sessionMonthKey = sessionItem.metadata?.monthKey || monthKey;
      const isWorkspaceThread =
        sessionItem.metadata?.threadType === 'month_workspace' ||
        String(sessionItem.metadata?.topicId || '').startsWith('workspace:');

      if (isWorkspaceThread) {
        navigate(`${opsBasePath}/chat?thread=workspace&month=${sessionMonthKey}&session=${sessionItem.id}`);
        return;
      }

      const taskIdFromHistory = sessionItem.metadata?.topicId || routeTaskId;
      if (!taskIdFromHistory) {
        addToast('This conversation has no linked task in the current domain.', 'error');
        return;
      }

      navigate(`${opsBasePath}/context/${taskIdFromHistory}?month=${sessionMonthKey}&session=${sessionItem.id}`);
    },
    [addToast, monthKey, navigate, opsBasePath, routeTaskId]
  );

  const handleInvokeGrowthTool = useCallback(
    async (
      tool: 'growth_radar' | 'growth_experiment' | 'growth_apply_lead',
      payload?: { pinnedItems?: ContextStudioPinnedItem[] }
    ) => {
      if (opsDomain !== 'growth') return;
      if (tool === 'growth_apply_lead') {
        const leadFromPins = (payload?.pinnedItems || []).find(
          (item) => item.json?.entityType === 'lead' || item.json?.extractedData?.growth_entity_type === 'lead'
        );
        const leadId =
          leadFromPins?.json?.entityId ||
          leadFromPins?.json?.extractedData?.growth_entity_id ||
          null;
        if (!leadId) {
          addToast('Pin a lead first before using @lead.', 'info');
          return;
        }
        await leadsApi.assign(String(leadId), {
          assigned_to: ['growth_ops_context'],
          assigned_by: session?.user?.email || session?.user?.id || 'console',
        });
        addToast('Applied current context to lead assignment', 'success');
        return;
      }
      if (tool === 'growth_radar') {
        if (!activeProfile?.id) {
          addToast('Select a business profile before running Demand Radar', 'warning');
          return;
        }
        await growthOpsApi.runRadar({ business_profile_id: activeProfile.id });
        addToast('Demand Radar triggered', 'success');
        return;
      }
      const drafts = await experimentsApi.list('draft');
      if (!drafts || drafts.length === 0) {
        addToast('No draft experiment found', 'warning');
        return;
      }
      await experimentsApi.run(drafts[0].id);
      addToast(`Experiment triggered: ${drafts[0].name}`, 'success');
    },
    [activeProfile?.id, addToast, frozenContext?.tasks, opsDomain]
  );

  if (!aiAccessLoading && !isWorkspaceAccessible(opsDomain)) {
    return (
      <div className="finance-ops-theme flex h-full items-center justify-center px-6 text-center text-sm text-muted-foreground">
        This workspace is disabled by platform controls.
      </div>
    );
  }

  return (
    <>
      <WorkspaceContextStudio
        key={freshToken ? `fresh:${freshToken}` : scopeKey}
        workspace={{
          scopeKey,
          title: activeProfile?.name || 'Stimulir',
          subtitle: threadType === 'workspace' ? `${monthKey} · Workspace chat` : monthKey,
          rightControls: (
            <div className="flex items-center gap-2">
              {contextStudioPreview ? (
                <Badge
                  variant="secondary"
                  className="border-border bg-secondary/50 px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground"
                >
                  Preview
                </Badge>
              ) : null}
              <HoverTooltip
                content="Start a fresh chat in this scope"
                side="bottom"
                bubbleClassName="max-w-none whitespace-nowrap"
              >
                <button
                  type="button"
                  onClick={handleStartNewChat}
                  aria-label="Start a fresh chat in this scope"
                  className="inline-flex h-10 w-10 items-center justify-center rounded-xl border border-border bg-card text-foreground transition-colors hover:bg-secondary/60"
                >
                  <Plus className="h-4 w-4 text-primary" />
                </button>
              </HoverTooltip>
              <ContextStudioHistoryButton
                domain={domainTag}
                monthKey={monthKey}
                fallbackTaskId={threadType === 'task' ? routeTaskId || null : null}
                businessProfileId={activeProfile?.id || null}
                activeSessionId={sessionRef || autoResumeSessionId}
                onSelectSession={handleSelectHistorySession}
              />
              <MonthYearSelector />
              {opsDomain === 'engineering' && threadType === 'task' ? (
                <button
                  type="button"
                  onClick={triggerDevWorkerHandoff}
                  className="inline-flex items-center gap-2 rounded-xl border border-border bg-card px-3 py-2 text-xs font-semibold text-foreground transition-colors hover:bg-secondary/60"
                  title="Send this context into the Developer Worker and start execution"
                >
                  <Wrench className="h-4 w-4 text-primary" />
                  <span>Handoff</span>
                </button>
              ) : null}
            </div>
          ),
          onExit: handleExitStudio,
        }}
        chat={{
          transport: opsDomain === 'growth' ? 'growth' : opsDomain === 'engineering' ? 'engineering' : 'finance',
          sessionId: sessionRef || undefined,
          onSessionCreated: (sessionId) => {
            const next = new URLSearchParams(searchParams);
            next.set('session', sessionId);
            if (threadType === 'workspace') {
              next.set('thread', 'workspace');
            }
            setSearchParams(next, { replace: true });
          },
          sessionTopicId,
          sessionMetadata: {
            domain: frozenContext?.domain || domainTag,
            threadType: frozenContext?.threadType || (threadType === 'workspace' ? 'month_workspace' : 'task_thread'),
            operationType:
              frozenContext?.operationType ||
              (opsDomain === 'engineering' ? 'engineering_delivery' : opsDomain === 'growth' ? 'growth_ops' : 'month_end_close'),
            modeContext: frozenContext?.mode || (threadType === 'workspace' ? undefined : (opsDomain === 'engineering' ? 'kanban' : 'swipe')),
            monthKey,
            contextKey,
            taskCount: frozenContext?.taskCount ?? (threadType === 'workspace' ? 0 : (routeTaskId && routeTaskId !== 'unknown-task' ? 1 : 0)),
            businessProfileId: activeProfile?.id,
            businessProfileName: activeProfile?.name,
            businessIndustry: activeProfile?.industry,
            toolsIntended,
            contextPack: frozenContext || undefined,
          },
          autoResume: false, // wrapper manages resume via URL param for stability
          pinnedAttachments,
          systemPreamble: seed || undefined,
          initialPrompt: prompt || undefined,
          autoSendInitialPrompt: !!prompt,
          autoStartVoiceOnMount: autoStartVoice,
          availableTools: opsDomain === 'growth' ? (growthAvailableTools || []) : undefined,
          onInvokeTool:
            opsDomain === 'growth'
              ? async (tool, payload) => {
                  await handleInvokeGrowthTool(tool, { pinnedItems: payload.pinnedItems });
                }
              : undefined,
        }}
        pinnedContext={{
          items: pinnedItems,
          onRemoveItem: frozenContext ? handleRemovePinnedTask : undefined,
          onClear: frozenContext ? handleClearPinnedTasks : undefined,
        }}
        layout={{ variant: 'fullpage', defaultMode: 'chat_only' }}
      />

      {opsDomain === 'engineering' && devWorkerOpen ? (
        <div className="fixed inset-0 z-[80] bg-black/40 backdrop-blur-sm">
          <div className="absolute inset-y-4 right-4 left-4 flex flex-col overflow-hidden rounded-2xl border border-border bg-background shadow-2xl">
            <div className="flex items-center justify-between border-b border-border bg-card px-4 py-3">
              <div className="min-w-0">
                <p className="text-sm font-semibold text-foreground">Developer Worker</p>
                <p className="text-xs text-muted-foreground truncate">{devWorkerHandoff?.summary || routeTaskId}</p>
              </div>
              <button
                type="button"
                onClick={() => setDevWorkerOpen(false)}
                className={cn(
                  "inline-flex items-center justify-center rounded-lg border border-border bg-card p-2 text-muted-foreground",
                  "transition-colors hover:bg-secondary hover:text-foreground"
                )}
                aria-label="Close Developer Worker"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="min-h-0 flex-1 p-3">
              <DeveloperWorker
                chatSessionId={devWorkerChatSessionId}
                embedded
                autoStart
                isOpen
                handoffTask={devWorkerHandoff}
                handoffNonce={devWorkerNonce}
              />
            </div>
          </div>
        </div>
      ) : null}
    </>
  );
}
