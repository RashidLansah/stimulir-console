import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useParams, useSearchParams } from 'react-router-dom';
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
import { Plus, X, Wrench } from 'lucide-react';
import { getToolsIntendedForOpsDomain } from '@/lib/context-studio/intended-tools';
import { useBusinessAiAccess } from '@/lib/hooks/useBusinessAiAccess';
import { Badge } from '@/components/ui/badge';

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
  const [searchParams, setSearchParams] = useSearchParams();

  const requestedThreadType = String(searchParams.get('thread') || '').trim();
  const threadType: 'task' | 'workspace' =
    defaultThreadType === 'workspace' || requestedThreadType === 'workspace' ? 'workspace' : 'task';
  const freshToken = String(searchParams.get('fresh') || '').trim();
  const seed = searchParams.get('seed') || '';
  const prompt = searchParams.get('prompt') || '';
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
