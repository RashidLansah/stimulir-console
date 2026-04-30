import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { PrimaryModeSwitcher } from '@/components/layout/ModeSwitchers';
import { type TaskFiltersState } from '@/components/tasks/TaskFilters';
import { WorkerStatusPopover } from '@/components/tasks/WorkerStatusPanel';
import { InboxPopover } from '@/components/inbox/InboxPopover';
import { UserProfile } from '@/components/auth/UserProfile';
import { useScopeStore } from '@/lib/stores/scope-store';
import { publishOpsWorkspaceContext, useBusiness } from '@/lib/business-context';
import { readContextPack, type ContextPack } from '@/lib/agent-chat/context-pack';
import type { ChatAttachment } from '@/lib/types/agent-chat';
import { ContextStudio as WorkspaceContextStudio, type ContextStudioPinnedItem } from '@/components/context-studio/ContextStudio';
import { SetupFlowCards, type SetupFlowState } from '@/components/context-studio/SetupFlowCards';
import { ExtAppCardHost } from '@/components/agent-chat/ExtAppCardHost';
import apiClient from '@/lib/api/client';
import { experimentsApi, growthOpsApi, growthResearchApi, leadsApi, signalsApi } from '@/lib/api/growth';
import { useToast } from '@/components/ui/toaster';
import { useAuth } from '@/lib/auth/auth-context';
import { DeveloperWorker } from '@/components/developer-worker/DeveloperWorker';
import type { TaskHandoffPayload } from '@/lib/types/developer-worker';
import { cn } from '@/lib/utils';
import { X } from 'lucide-react';
import { getToolsIntendedForOpsDomain } from '@/lib/context-studio/intended-tools';
import { useBusinessAiAccess } from '@/lib/hooks/useBusinessAiAccess';
import { useDesktopHeaderLayout } from '@/lib/hooks/useDesktopHeaderLayout';
import { DesktopNavbarActionStrip, DesktopNavbarIdentity } from '@/components/layout/DesktopNavbar';
import { emitLocalChatHistoryChanged } from '@/lib/agent-chat/history';
import { getDefaultOpsWorkspace, getOnboardingGoal, hasCompletedFreeTierBootstrap, type OnboardingOpsWorkspace } from '@/lib/onboarding';
import { readDesktopWorkspaceTasks } from '@/lib/ops/bootstrap-cache';
import type { Task } from '@/components/tasks/TaskCard';
import {
  getDefaultGovernViewMode,
  getOpsChatPath,
  getOpsGovernPath,
  getOpsTaskChatPath,
  readLastGovernViewMode,
  writeLastOpsChatPath,
  writeLastOpsPrimaryMode,
} from '@/lib/ops/routing';
import { buildGrowthBoardCards, mapGrowthBoardCardToTask } from '@/lib/growth/board-mapper';
import { applyMonthScopeToTasks } from '@/lib/tasks/month-filter';
import { mergeRuntimeExtAppCards, type RuntimeExtAppCard } from '@/lib/api/capabilities';
import { isGovernModeEnabled } from '@/lib/govern-mode';
import { reportGovernModeUsed } from '@/lib/tutor/use-tutor-completion';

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

function parseStoredArray<T>(stored: string | null): T[] {
  if (!stored) return [];
  try {
    const parsed = JSON.parse(stored);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function parseStoredContextPack(stored: string | null): ContextPack | null {
  if (!stored) return null;
  try {
    const parsed = JSON.parse(stored) as ContextPack | null;
    return parsed && typeof parsed === 'object' && Array.isArray(parsed.tasks) ? parsed : null;
  } catch {
    return null;
  }
}

function getStoredChatSessions(): any[] {
  return parseStoredArray<any>(localStorage.getItem('stimulir_chat_sessions'));
}

const DEFAULT_HEADER_FILTERS: TaskFiltersState = {
  status: [],
  type: [],
  confidenceRange: [0, 100],
};

const HEADER_STATUS_PILL_STYLES: Record<string, { active: string; idle: string }> = {
  pending: {
    active: 'bg-yellow-200/70 text-yellow-900 border-yellow-300',
    idle: 'bg-yellow-100/60 text-yellow-900 border-yellow-200 hover:bg-yellow-100',
  },
  approved: {
    active: 'bg-green-200/70 text-green-900 border-green-300',
    idle: 'bg-green-100/60 text-green-900 border-green-200 hover:bg-green-100',
  },
  rejected: {
    active: 'bg-red-200/70 text-red-900 border-red-300',
    idle: 'bg-red-100/60 text-red-900 border-red-200 hover:bg-red-100',
  },
};

function countHeaderStatuses(tasks: Array<{ status?: unknown }>): Record<'pending' | 'approved' | 'rejected', number> {
  return tasks.reduce(
    (acc, task) => {
      const status = String(task?.status || '').trim().toLowerCase();
      if (status === 'pending' || status === 'approved' || status === 'rejected') {
        acc[status] += 1;
      }
      return acc;
    },
    {
      pending: 0,
      approved: 0,
      rejected: 0,
    }
  );
}

function mapTaskForHeader(task: Record<string, any>): Task {
  return {
    id: String(task.id || ''),
    type: task.task_type,
    summary: task.summary,
    amount: task.extracted_data?.amount,
    currency: task.extracted_data?.currency,
    confidence: task.confidence_score,
    status: task.status,
    createdAt: task.created_at,
    extractedData: task.extracted_data,
    sourceStatus: task.source_status || 'active',
    executionMode: task.execution_mode,
    sessionRecordingUrl: task.session_recording_url,
    sessionRecordingDuration: task.session_recording_duration,
    sourceTaskId: task.source_task_id,
    tags: Array.isArray(task.tags) ? [...task.tags] : [],
    leaseExpiresAt: task.lease_expires_at,
  };
}

function isEngineeringTaskForHeader(task: Task): boolean {
  const extracted = (task.extractedData || {}) as Record<string, any>;
  const rawDomain = (
    extracted.ops_domain ??
    extracted.operation_domain ??
    extracted.domain ??
    ''
  )
    .toString()
    .toLowerCase()
    .trim();
  const tagSet = new Set((task.tags || []).map((tag) => String(tag).toLowerCase().trim()));
  const taskType = String(task.type || '').toLowerCase().trim();

  if (rawDomain === 'engineering_ops' || rawDomain === 'engineering') return true;
  if (tagSet.has('engineering_ops') || tagSet.has('engineering')) return true;
  if (taskType === 'developer_task' || taskType.startsWith('engineering_')) return true;
  return false;
}

function isGrowthTaskForHeader(task: Task): boolean {
  const extracted = (task.extractedData || {}) as Record<string, any>;
  const rawDomain = (
    extracted.ops_domain ??
    extracted.operation_domain ??
    extracted.domain ??
    ''
  )
    .toString()
    .toLowerCase()
    .trim();
  const tagSet = new Set((task.tags || []).map((tag) => String(tag).toLowerCase().trim()));
  const taskType = String(task.type || '').toLowerCase().trim();

  if (rawDomain === 'growth_ops' || rawDomain === 'growth') return true;
  if (tagSet.has('growth_ops') || tagSet.has('growth')) return true;
  if (taskType === 'growth_task' || taskType.startsWith('growth_')) return true;
  return false;
}

function isLegalTaskForHeader(task: Task): boolean {
  const extracted = (task.extractedData || {}) as Record<string, any>;
  const rawDomain = (
    extracted.ops_domain ??
    extracted.operation_domain ??
    extracted.domain ??
    ''
  )
    .toString()
    .toLowerCase()
    .trim();
  const tagSet = new Set((task.tags || []).map((tag) => String(tag).toLowerCase().trim()));
  const taskType = String(task.type || '').toLowerCase().trim();

  if (rawDomain === 'legal_ops' || rawDomain === 'legal') return true;
  if (tagSet.has('legal_ops') || tagSet.has('legal')) return true;
  if (taskType === 'companies_house_filing' || taskType.startsWith('legal_')) return true;
  return false;
}

function matchesOpsDomainForHeader(task: Task, opsDomain: OnboardingOpsWorkspace): boolean {
  if (opsDomain === 'engineering') {
    return isEngineeringTaskForHeader(task);
  }
  if (opsDomain === 'growth') {
    return isGrowthTaskForHeader(task);
  }
  if (opsDomain === 'legal') {
    return isLegalTaskForHeader(task);
  }
  return !isEngineeringTaskForHeader(task) && !isGrowthTaskForHeader(task) && !isLegalTaskForHeader(task);
}

function dedupeTasksByIdForHeader(tasks: Task[]): Task[] {
  const byId = new Map<string, Task>();
  for (const task of tasks) {
    const id = String(task?.id || '').trim();
    if (!id) continue;
    byId.set(id, task);
  }
  return Array.from(byId.values());
}

function mapRowsToScopedHeaderTasks(
  rows: Array<Record<string, any>>,
  opsDomain: OnboardingOpsWorkspace,
  monthScope: { year: number; month: number }
): Task[] {
  const scopedTasks = dedupeTasksByIdForHeader(
    rows.map(mapTaskForHeader).filter((task) => matchesOpsDomainForHeader(task, opsDomain))
  );
  return applyMonthScopeToTasks(scopedTasks, monthScope, opsDomain);
}

interface ContextStudioProps {
  opsWorkspace?: OnboardingOpsWorkspace;
  opsDomain?: OnboardingOpsWorkspace;
  defaultThreadType?: 'task' | 'workspace' | 'setup';
}

/**
 * ContextStudio (route wrapper)
 *
 * This is intentionally thin: it maps route/query params and Finance/Engineering
 * task-context semantics onto the generalized, workspace-agnostic Context Studio
 * component in `frontend/desktop/src/components/context-studio/ContextStudio.tsx`.
 */
export function ContextStudio({ opsWorkspace, opsDomain: legacyOpsDomain, defaultThreadType = 'task' }: ContextStudioProps) {
  const opsDomain = opsWorkspace || legacyOpsDomain || 'finance';
  const { taskId: routeTaskId = '' } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const requestedThreadType = String(searchParams.get('thread') || '').trim();
  const freshToken = String(searchParams.get('fresh') || '').trim();
  const seed = searchParams.get('seed') || '';
  const prompt = searchParams.get('prompt') || '';
  const autoStartVoice = ['1', 'true', 'yes', 'on'].includes(
    String(searchParams.get('voice') || '').trim().toLowerCase()
  );
  const ctxRef = searchParams.get('ctxRef') || '';
  const sessionRef = searchParams.get('session') || '';
  const isSetupThread = defaultThreadType === 'setup';
  const threadType: 'task' | 'workspace' | 'setup' = isSetupThread
    ? 'setup'
    : defaultThreadType === 'workspace' || requestedThreadType === 'workspace'
      ? 'workspace'
      : 'task';

  const { activeProfile, loading: businessLoading } = useBusiness();
  const { loading: aiAccessLoading, isWorkspaceAccessible, isWorkerActionable } = useBusinessAiAccess();
  const { addToast } = useToast();
  const { session, user } = useAuth();
  const { monthScope, setMonthScope } = useScopeStore();
  const [setupFlowState, setSetupFlowState] = useState<SetupFlowState | null>(null);
  const [setupExtAppCards, setSetupExtAppCards] = useState<RuntimeExtAppCard[]>([]);

  const activeOpsDomain: OnboardingOpsWorkspace = isSetupThread
    ? setupFlowState?.defaultOpsWorkspace || setupFlowState?.defaultOpsDomain || getDefaultOpsWorkspace(user)
    : opsDomain;
  const opsContextDomain =
    activeOpsDomain === 'engineering'
      ? 'engineering_ops'
      : activeOpsDomain === 'growth'
        ? 'growth_ops'
        : activeOpsDomain === 'legal'
          ? 'legal_ops'
        : 'finance_ops';
  const sessionDomainTag = isSetupThread ? 'setup' : opsContextDomain;
  const toolsIntended = useMemo(() => getToolsIntendedForOpsDomain(activeOpsDomain), [activeOpsDomain]);
  const growthAvailableTools = useMemo(() => {
    if (activeOpsDomain !== 'growth') return undefined;
    const tools: Array<'growth_radar' | 'growth_research' | 'growth_experiment' | 'growth_apply_lead'> = [];
    if (isWorkerActionable('growth_radar')) tools.push('growth_radar');
    if (isWorkerActionable('growth_worker')) tools.push('growth_research');
    if (isWorkerActionable('market_simulation')) tools.push('growth_experiment');
    if (isWorkerActionable('growth_worker')) tools.push('growth_apply_lead');
    return tools;
  }, [activeOpsDomain, isWorkerActionable]);

  useEffect(() => {
    if (threadType !== 'setup') {
      setSetupExtAppCards([]);
    }
  }, [threadType, sessionRef]);

  useEffect(() => {
    document.documentElement.classList.add('finance-ops-theme');
    document.body.classList.add('finance-ops-theme');
    return () => {
      document.documentElement.classList.remove('finance-ops-theme');
      document.body.classList.remove('finance-ops-theme');
    };
  }, []);

  useEffect(() => {
    if (threadType === 'setup') return;
    publishOpsWorkspaceContext(opsDomain, {
      basePath: `/ops/${opsDomain}`,
    });
  }, [opsDomain, threadType]);

  useEffect(() => {
    if (isSetupThread) return;
    const paramMonth = searchParams.get('month');
    if (!paramMonth) return;
    const [yy, mm] = paramMonth.split('-').map((v) => Number(v));
    if (yy && mm && mm >= 1 && mm <= 12) {
      setMonthScope({ year: yy, month: mm });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isSetupThread]);

  const monthKey = useMemo(() => toMonthKey(monthScope.year, monthScope.month), [monthScope.year, monthScope.month]);
  const sessionTopicId = useMemo(() => {
    if (threadType === 'setup') {
      return `setup:${session?.user?.id || 'anonymous'}`;
    }
    if (threadType === 'workspace') {
      return `workspace:${opsContextDomain}:${activeProfile?.id || 'global'}:${monthKey}`;
    }
    return routeTaskId || 'unknown-task';
  }, [activeProfile?.id, monthKey, opsContextDomain, routeTaskId, session?.user?.id, threadType]);
  const scopeKey = useMemo(() => {
    if (threadType === 'setup') {
      return `setup:${session?.user?.id || 'anonymous'}:${activeProfile?.id || 'no-profile'}`;
    }
    return threadType === 'workspace' ? sessionTopicId : `${sessionTopicId}:${monthKey}`;
  }, [activeProfile?.id, monthKey, session?.user?.id, sessionTopicId, threadType]);
  const contextPersistKey = useMemo(() => {
    if (threadType === 'setup') return '';
    const profileKey = activeProfile?.id || 'no-profile';
    return `stimulir_context_pins:${opsDomain}:${profileKey}:${scopeKey}`;
  }, [activeProfile?.id, opsDomain, scopeKey, threadType]);

  useEffect(() => {
    if (isSetupThread) return;
    if (searchParams.get('month') === monthKey) return;
    const next = new URLSearchParams(searchParams);
    next.set('month', monthKey);
    setSearchParams(next, { replace: true });
  }, [isSetupThread, monthKey, searchParams, setSearchParams]);

  const handleTaskPickerMonthChange = useCallback((nextMonthKey: string) => {
    if (threadType === 'setup') return;
    const [year, month] = String(nextMonthKey || '')
      .trim()
      .split('-')
      .map((value) => Number(value));
    if (!year || !month || month < 1 || month > 12) return;

    if (monthScope.year !== year || monthScope.month !== month) {
      setMonthScope({ year, month });
    }
    if (searchParams.get('month') === nextMonthKey) return;
    const next = new URLSearchParams(searchParams);
    next.set('month', nextMonthKey);
    setSearchParams(next, { replace: true });
  }, [monthScope.month, monthScope.year, searchParams, setMonthScope, setSearchParams, threadType]);

  const [frozenContext, setFrozenContext] = useState<ContextPack | null>(() => {
    if (threadType === 'setup') return null;
    if (freshToken) return null;
    // When resuming a session via ?session=, restore contextPack from session metadata
    if (sessionRef) {
      try {
        const sessions = getStoredChatSessions();
        const match = sessions.find((s: any) => s.id === sessionRef);
        const pack = match?.metadata?.contextPack as ContextPack | undefined;
        if (pack && Array.isArray(pack.tasks) && pack.tasks.length > 0) {
          return pack;
        }
      } catch {
        // noop
      }
      return null;
    }
    if (!ctxRef) {
      return contextPersistKey ? parseStoredContextPack(localStorage.getItem(contextPersistKey)) : null;
    }
    const pack = readContextPack(ctxRef);
    if (pack) return pack;
    return contextPersistKey ? parseStoredContextPack(localStorage.getItem(contextPersistKey)) : null;
  });

  useEffect(() => {
    if (threadType === 'setup') return;
    if (freshToken) return;
    if (!ctxRef || sessionRef || !contextPersistKey) return;
    const pack = readContextPack(ctxRef);
    if (pack) {
      setFrozenContext(pack);
      return;
    }
    setFrozenContext(parseStoredContextPack(localStorage.getItem(contextPersistKey)));
  }, [contextPersistKey, ctxRef, freshToken, sessionRef, threadType]);

  useEffect(() => {
    if (threadType === 'setup') return;
    if (freshToken) return;
    if (ctxRef || sessionRef || !contextPersistKey) return;
    setFrozenContext(parseStoredContextPack(localStorage.getItem(contextPersistKey)));
  }, [contextPersistKey, ctxRef, freshToken, sessionRef, threadType]);

  // Restore frozenContext from stored session's contextPack when resuming via ?session=
  useEffect(() => {
    if (threadType === 'setup') return;
    if (!sessionRef) return;
    try {
      const sessions = getStoredChatSessions();
      const match = sessions.find((s) => s.id === sessionRef);
      const pack = match?.metadata?.contextPack as ContextPack | undefined;
      if (pack && Array.isArray(pack.tasks) && pack.tasks.length > 0) {
        setFrozenContext(pack);
      }
    } catch {
      // noop
    }
  }, [sessionRef, threadType]);

  useEffect(() => {
    if (threadType === 'setup' || !contextPersistKey) return;
    if (freshToken) return;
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
  }, [contextPersistKey, freshToken, frozenContext, threadType]);

  const pinnedTasks = threadType === 'setup' ? [] : frozenContext?.tasks || [];
  const [devWorkerOpen, setDevWorkerOpen] = useState(false);
  const [devWorkerHandoff, setDevWorkerHandoff] = useState<TaskHandoffPayload | null>(null);
  const [devWorkerNonce, setDevWorkerNonce] = useState(0);

  const devWorkerChatSessionId = useMemo(() => {
    const userId = session?.user?.id || 'anonymous';
    const profileId = activeProfile?.id || 'no-profile';
    return `engineering-dev:${userId}:${profileId}:${sessionTopicId}`;
  }, [activeProfile?.id, session?.user?.id, sessionTopicId]);

  const contextKey = useMemo(() => {
    return computeContextKey({
      domain: frozenContext?.domain || sessionDomainTag,
      taskId: sessionTopicId,
      monthKey,
      pinnedTaskIds: pinnedTasks.map((task) => task.id),
      seed,
    });
  }, [frozenContext?.domain, monthKey, pinnedTasks, seed, sessionDomainTag, sessionTopicId]);

  const autoResumeSessionId = useMemo(() => {
    if (sessionRef || freshToken || prompt) return '';
    try {
      const sessions = getStoredChatSessions();

      const sessionContextKey = (candidate: any): string => {
        if (typeof candidate?.metadata?.contextKey === 'string' && candidate.metadata.contextKey) {
          return candidate.metadata.contextKey;
        }
        const pack = candidate?.metadata?.contextPack;
        if (!pack || !Array.isArray(pack.tasks)) return '';
        return computeContextKey({
          domain: pack.domain || candidate?.metadata?.domain || sessionDomainTag,
          taskId: candidate?.metadata?.topicId || sessionTopicId,
          monthKey: pack.monthKey || candidate?.metadata?.monthKey || monthKey,
          pinnedTaskIds: pack.tasks.map((task: any) => task?.id).filter(Boolean),
          seed: pack.seed,
        });
      };

      const matches = sessions
        .filter((candidate) => candidate?.id && typeof candidate.id === 'string')
        .filter((candidate) => candidate?.metadata?.domain === sessionDomainTag)
        .filter((candidate) => candidate?.metadata?.topicId === sessionTopicId)
        .filter((candidate) => threadType === 'setup' || candidate?.metadata?.monthKey === monthKey)
        .filter((candidate) => (ctxRef ? sessionContextKey(candidate) === contextKey : true))
        .sort((a, b) => new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime());
      return matches[0]?.id || '';
    } catch {
      return '';
    }
  }, [contextKey, ctxRef, freshToken, monthKey, prompt, sessionDomainTag, sessionRef, sessionTopicId, threadType]);

  useEffect(() => {
    if (sessionRef || !autoResumeSessionId) return;
    const next = new URLSearchParams(searchParams);
    next.set('session', autoResumeSessionId);
    setSearchParams(next, { replace: true });
  }, [autoResumeSessionId, searchParams, sessionRef, setSearchParams]);

  const persistContextPackForLocalSession = useCallback((sessionId: string, pack: ContextPack | null) => {
    if (!sessionId || !sessionId.startsWith('local-')) return;
    try {
      const sessions = getStoredChatSessions();
      const index = sessions.findIndex((candidate) => candidate.id === sessionId);
      if (index < 0) return;
      sessions[index] = {
        ...sessions[index],
        metadata: {
          ...(sessions[index].metadata || {}),
          contextKey: pack
            ? computeContextKey({
                domain: pack.domain || sessions[index]?.metadata?.domain || sessionDomainTag,
                taskId: sessions[index]?.metadata?.topicId || sessionTopicId,
                monthKey: pack.monthKey || sessions[index]?.metadata?.monthKey || monthKey,
                pinnedTaskIds: pack.tasks.map((task) => task.id),
                seed: pack.seed,
              })
            : undefined,
          contextPack: pack || undefined,
          taskCount: pack ? pack.tasks.length : 0,
        },
        updatedAt: new Date().toISOString(),
      };
      localStorage.setItem('stimulir_chat_sessions', JSON.stringify(sessions));
      emitLocalChatHistoryChanged();
    } catch {
      // noop
    }
  }, [monthKey, sessionDomainTag, sessionTopicId]);

  const updateLocalSessionMetadata = useCallback(
    (sessionId: string, buildNextMetadata: (currentMetadata: Record<string, any>) => Record<string, any>) => {
      if (!sessionId || !sessionId.startsWith('local-')) return;
      try {
        const sessions = getStoredChatSessions();
        const index = sessions.findIndex((candidate) => candidate.id === sessionId);
        if (index < 0) return;
        const currentMetadata = (sessions[index]?.metadata || {}) as Record<string, any>;
        sessions[index] = {
          ...sessions[index],
          metadata: buildNextMetadata(currentMetadata),
          updatedAt: new Date().toISOString(),
        };
        localStorage.setItem('stimulir_chat_sessions', JSON.stringify(sessions));
        emitLocalChatHistoryChanged();
      } catch {
        // noop
      }
    },
    []
  );

  const pinnedItems: ContextStudioPinnedItem[] = useMemo(() => {
    return pinnedTasks.map((task) => ({
      id: task.id,
      title: task.summary,
      subtitle: `${task.status || 'unknown'}${task.type ? ` · ${task.type}` : ''}`,
      json: task,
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
      const nextTasks = frozenContext.tasks.filter((task) => task.id !== removeId);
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

  const activeChatSessionId = sessionRef || autoResumeSessionId || '';
  const hasActiveConversation = Boolean(activeChatSessionId);
  const headerLayout = useDesktopHeaderLayout('chat');
  const [opsHeaderFilters, setOpsHeaderFilters] = useState<TaskFiltersState>(DEFAULT_HEADER_FILTERS);
  const [opsHeaderFiltersOpen, setOpsHeaderFiltersOpen] = useState(false);
  const [showLivePopover, setShowLivePopover] = useState(false);
  const workerButtonRef = useRef<HTMLButtonElement | null>(null);
  const [opsHeaderRefreshing, setOpsHeaderRefreshing] = useState(false);
  const [opsHeaderCounts, setOpsHeaderCounts] = useState<Record<'pending' | 'approved' | 'rejected', number>>({
    pending: 0,
    approved: 0,
    rejected: 0,
  });
  const preferredGovernMode = useMemo(
    () => readLastGovernViewMode(opsDomain, activeProfile?.id) || getDefaultGovernViewMode(opsDomain),
    [activeProfile?.id, opsDomain]
  );
  const governModeEnabled = isGovernModeEnabled(activeProfile);
  const headerGroupGapClass = headerLayout.density === 'dense' ? 'gap-1' : headerLayout.density === 'compact' ? 'gap-1.5' : 'gap-3';
  const headerCenterGapClass = headerLayout.density === 'dense' ? 'gap-1.5' : headerLayout.density === 'compact' ? 'gap-2' : 'gap-2.5';

  const handleStartNewChatSession = useCallback(() => {
    const next = new URLSearchParams(searchParams);
    next.delete('session');
    next.delete('prompt');
    next.set('fresh', Date.now().toString());
    if (threadType === 'workspace') {
      next.set('thread', 'workspace');
    } else {
      next.delete('thread');
    }
    if (threadType === 'setup') {
      next.delete('month');
    }
    setSearchParams(next, { replace: true });
  }, [searchParams, setSearchParams, threadType]);

  const handleExitStudio = useCallback(() => {
    handleStartNewChatSession();
  }, [handleStartNewChatSession]);

  const handleToggleHeaderQuickFilter = useCallback((status: 'pending' | 'approved' | 'rejected') => {
    setOpsHeaderFilters((current) => ({
      ...current,
      status: current.status.includes(status) ? current.status.filter((value) => value !== status) : [status],
    }));
  }, []);

  const refreshOpsHeaderCounts = useCallback(
    async (isManualRefresh = false) => {
      if (!activeProfile?.id) {
        setOpsHeaderCounts({ pending: 0, approved: 0, rejected: 0 });
        return;
      }

      if (isManualRefresh) {
        setOpsHeaderRefreshing(true);
      }

      try {
        if (activeOpsDomain === 'growth') {
          const limit = 200;
          const allSignals: any[] = [];
          const allLeads: any[] = [];

          for (let offset = 0; ; offset += limit) {
            // eslint-disable-next-line no-await-in-loop
            const page = await signalsApi.list({
              stage: 'signal',
              limit,
              offset,
              business_profile_id: activeProfile.id,
            });
            const rows = Array.isArray(page) ? page : [];
            allSignals.push(...rows);
            if (rows.length < limit) break;
          }

          for (let offset = 0; ; offset += limit) {
            // eslint-disable-next-line no-await-in-loop
            const page = await leadsApi.list({
              limit,
              offset,
              business_profile_id: activeProfile.id,
            });
            const rows = Array.isArray(page) ? page : [];
            allLeads.push(...rows);
            if (rows.length < limit) break;
          }

          const growthTasks = applyMonthScopeToTasks(
            buildGrowthBoardCards(allSignals, allLeads).map(mapGrowthBoardCardToTask),
            monthScope,
            activeOpsDomain
          );
          setOpsHeaderCounts(countHeaderStatuses(growthTasks));
          return;
        }

        const limit = 200;
        const rows: Array<Record<string, any>> = [];
        for (let skip = 0; ; skip += limit) {
          // eslint-disable-next-line no-await-in-loop
          const response = await apiClient.get('/api/v1/tasks/', {
            params: {
              skip,
              limit,
              business_profile_id: activeProfile.id,
            },
          });
          const page = Array.isArray(response.data) ? response.data : [];
          rows.push(...page);
          if (page.length < limit) break;
        }

        const scopedTasks = mapRowsToScopedHeaderTasks(rows, activeOpsDomain, monthScope);
        setOpsHeaderCounts(countHeaderStatuses(scopedTasks));
      } catch {
        const cachedTasks = readDesktopWorkspaceTasks<Task>(activeProfile?.id || '', activeOpsDomain, monthKey) || [];
        setOpsHeaderCounts(countHeaderStatuses(cachedTasks));
      } finally {
        if (isManualRefresh) {
          setOpsHeaderRefreshing(false);
        }
      }
    },
    [activeOpsDomain, activeProfile?.id, monthKey, monthScope]
  );

  useEffect(() => {
    if (!activeProfile?.id) {
      setOpsHeaderCounts({ pending: 0, approved: 0, rejected: 0 });
      return;
    }
    const cachedTasks = readDesktopWorkspaceTasks<Task>(activeProfile.id, activeOpsDomain, monthKey) || [];
    if (cachedTasks.length > 0) {
      setOpsHeaderCounts(countHeaderStatuses(cachedTasks));
    }
    void refreshOpsHeaderCounts(false);
  }, [activeOpsDomain, activeProfile?.id, monthKey, refreshOpsHeaderCounts]);

  const handleOpenTaskFromInbox = useCallback(
    (taskId: string) => {
      if (!taskId) return;
      navigate(
        getOpsTaskChatPath(opsDomain, taskId, {
          monthKey,
        })
      );
    },
    [monthKey, navigate, opsDomain]
  );

  const handleInvokeGrowthTool = useCallback(
    async (
      tool: 'growth_radar' | 'growth_research' | 'growth_experiment' | 'growth_apply_lead',
      payload?: { pinnedItems?: ContextStudioPinnedItem[] }
    ) => {
      if (activeOpsDomain !== 'growth') return;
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
      if (tool === 'growth_research') {
        if (!activeProfile?.id) {
          addToast('Select a business profile before running Research', 'warning');
          return;
        }
        const companies = (payload?.pinnedItems || [])
          .map((item) => String(item.json?.company_name || item.json?.company || item.title || '').trim())
          .filter(Boolean);
        if (companies.length === 0) {
          addToast('Describe the research brief in chat, or pin company/lead context before using @research.', 'info');
          return;
        }
        await growthResearchApi.run(
          {
            companies,
            maxResults: 10,
            artifactName: 'Signal Research',
          },
          { businessProfileId: activeProfile.id }
        );
        addToast('Research triggered', 'success');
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
    [activeOpsDomain, activeProfile?.id, addToast, session?.user?.email, session?.user?.id]
  );

  const handleSelectPrimaryMode = useCallback(
    (mode: 'chat' | 'govern') => {
      if (mode === 'chat' || threadType === 'setup' || !governModeEnabled) return;

      // Report tutor completion when user switches to govern mode
      if (activeProfile?.id) {
        reportGovernModeUsed(activeProfile.id);
      }

      writeLastOpsChatPath(
        opsDomain,
        `${location.pathname}${location.search}${location.hash}`,
        activeProfile?.id,
        monthKey,
      );
      const taskIdForGovern = threadType === 'task' ? routeTaskId : '';
      const governMode = taskIdForGovern ? 'list' : preferredGovernMode;
      navigate(
        getOpsGovernPath(opsDomain, governMode, {
          taskId: taskIdForGovern || undefined,
          monthKey,
        })
      );
    },
    [activeProfile?.id, governModeEnabled, location.hash, location.pathname, location.search, monthKey, navigate, opsDomain, preferredGovernMode, routeTaskId, threadType]
  );

  useEffect(() => {
    if (threadType === 'setup') return;
    writeLastOpsChatPath(
      opsDomain,
      `${location.pathname}${location.search}${location.hash}`,
      activeProfile?.id,
      monthKey,
    );
    writeLastOpsPrimaryMode(opsDomain, 'chat', activeProfile?.id, monthKey);
  }, [activeProfile?.id, location.hash, location.pathname, location.search, monthKey, opsDomain, threadType]);

  const handleEnterWorkspace = useCallback(
    async (domain: OnboardingOpsWorkspace) => {
      const domainTag =
        domain === 'engineering'
          ? 'engineering_ops'
          : domain === 'growth'
            ? 'growth_ops'
            : domain === 'legal'
              ? 'legal_ops'
              : 'finance_ops';
      const promotedTopicId = `workspace:${
        domainTag
      }:${activeProfile?.id || 'global'}:${monthKey}`;
      if (activeChatSessionId) {
        updateLocalSessionMetadata(activeChatSessionId, (currentMetadata) => ({
          ...currentMetadata,
          domain: domainTag,
          opsWorkspace: domainTag,
          opsDomain: domainTag,
          threadType: 'month_workspace',
          operationType:
            domain === 'engineering' ? 'engineering_delivery' : domain === 'growth' ? 'growth_ops' : 'month_end_close',
          modeContext: undefined,
          monthKey,
          topicId: promotedTopicId,
          businessProfileId: activeProfile?.id,
          businessProfileName: activeProfile?.name,
          businessIndustry: activeProfile?.industry,
          defaultOpsWorkspace: domain,
          defaultOpsDomain: domain,
          onboardingGoal: getOnboardingGoal(user) || undefined,
          subscriptionTier: hasCompletedFreeTierBootstrap(user) ? 'free' : undefined,
          setupStatus: 'ready',
          setupChecklist: setupFlowState?.checklist,
        }));
      }
      navigate(
        getOpsChatPath(domain, {
          sessionId: activeChatSessionId || undefined,
          monthKey,
        }),
        { replace: true }
      );
    },
    [activeChatSessionId, activeProfile?.id, activeProfile?.industry, activeProfile?.name, monthKey, navigate, setupFlowState?.checklist, updateLocalSessionMetadata]
  );

  useEffect(() => {
    if (threadType !== 'setup' || !activeChatSessionId) return;
    updateLocalSessionMetadata(activeChatSessionId, (currentMetadata) => ({
      ...currentMetadata,
      domain: 'setup',
      threadType: 'setup_thread',
      operationType: 'setup',
      topicId: sessionTopicId,
      businessProfileId: activeProfile?.id,
      businessProfileName: activeProfile?.name,
      businessIndustry: activeProfile?.industry,
      defaultOpsWorkspace: setupFlowState?.defaultOpsWorkspace || setupFlowState?.defaultOpsDomain || getDefaultOpsWorkspace(user),
      defaultOpsDomain: setupFlowState?.defaultOpsWorkspace || setupFlowState?.defaultOpsDomain || getDefaultOpsWorkspace(user),
      onboardingGoal: getOnboardingGoal(user) || undefined,
      subscriptionTier: hasCompletedFreeTierBootstrap(user) ? 'free' : undefined,
      setupStatus: setupFlowState?.status || 'draft',
      setupChecklist: setupFlowState?.checklist,
    }));
  }, [
    activeChatSessionId,
    activeProfile?.id,
    activeProfile?.industry,
    activeProfile?.name,
    sessionTopicId,
    setupFlowState,
    threadType,
    updateLocalSessionMetadata,
    user,
  ]);

  if (!isSetupThread && !businessLoading && !aiAccessLoading && !isWorkspaceAccessible(opsDomain)) {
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
          subtitle:
            threadType === 'setup'
              ? 'Chat-first onboarding'
              : threadType === 'workspace'
                ? `${monthKey} · Workspace chat`
                : monthKey,
          leftControls: (
            <DesktopNavbarIdentity
              monthKey={monthKey}
              density={headerLayout.density}
              hideSubtitle={headerLayout.hideIdentitySubtitle}
            />
          ),
          centerControls:
            governModeEnabled && threadType !== 'setup' ? (
              <div className={cn('flex shrink-0 items-center', headerCenterGapClass)}>
                <PrimaryModeSwitcher
                  activeMode="chat"
                  onSelectMode={handleSelectPrimaryMode}
                  density={headerLayout.density}
                  iconOnly={headerLayout.iconOnlyPrimaryModes}
                  governIcon="shield"
                  className="shrink-0"
                />
              </div>
            ) : undefined,
          headerDensity: headerLayout.density,
          chromeVariant: 'ops',
          rightControls: (
            <div
              className={cn(
                'flex min-w-0 items-center justify-end overflow-visible',
                headerLayout.density === 'dense' ? 'pl-1' : headerLayout.density === 'compact' ? 'pl-2' : 'pl-3',
                headerLayout.allowWrap ? 'flex-wrap gap-y-2' : 'flex-nowrap',
                headerGroupGapClass
              )}
            >
              <DesktopNavbarActionStrip
                density={headerLayout.density}
                allowWrap={headerLayout.allowWrap}
                showWorkerButton
                showPills={false}
                compactStatusPills={headerLayout.compactStatusPills}
                iconOnlyFilters={headerLayout.iconOnlyFilters}
                showFilters={false}
                showRefresh={false}
                workersOpen={showLivePopover}
                onToggleWorkers={() => setShowLivePopover((current) => !current)}
                workerButtonRef={workerButtonRef}
                pills={
                  (['pending', 'approved', 'rejected'] as const).map((status) => ({
                    id: status,
                    label: status,
                    count: opsHeaderCounts[status],
                    active: opsHeaderFilters.status.includes(status),
                    onClick: () => handleToggleHeaderQuickFilter(status),
                    activeClassName: HEADER_STATUS_PILL_STYLES[status].active,
                    idleClassName: HEADER_STATUS_PILL_STYLES[status].idle,
                  }))
                }
                filters={opsHeaderFilters}
                onChangeFilters={setOpsHeaderFilters}
                filtersOpen={opsHeaderFiltersOpen}
                onToggleFilters={() => setOpsHeaderFiltersOpen((current) => !current)}
                onRefresh={() => void refreshOpsHeaderCounts(true)}
                refreshing={opsHeaderRefreshing}
                showProfile={false}
              />
            </div>
          ),
          trailingControls: (
            <>
              <div className="h-6 w-px bg-border" />
              <InboxPopover
                fallbackTaskId={threadType === 'task' ? routeTaskId || null : null}
                currentMonthKey={monthKey}
                currentOpsDomain={opsDomain}
                onOpenTask={handleOpenTaskFromInbox}
                density={headerLayout.density}
              />
              <UserProfile density={headerLayout.density} />
            </>
          ),
          showPanelToggle: true,
          onStartNewSession: hasActiveConversation ? handleStartNewChatSession : undefined,
          onExit: hasActiveConversation ? handleExitStudio : undefined,
        }}
        chat={{
          transport:
            activeOpsDomain === 'growth'
              ? 'growth'
              : activeOpsDomain === 'engineering'
                ? 'engineering'
                : activeOpsDomain === 'legal'
                  ? 'legal'
                  : 'finance',
          sessionId: sessionRef || undefined,
          onSessionCreated: (sessionId) => {
            const next = new URLSearchParams(searchParams);
            next.set('session', sessionId);
            if (threadType === 'workspace') {
              next.set('thread', 'workspace');
            } else {
              next.delete('thread');
            }
            if (threadType === 'setup') {
              next.delete('month');
            }
            setSearchParams(next, { replace: true });
          },
          sessionTopicId,
          sessionMetadata: {
            domain: frozenContext?.domain || sessionDomainTag,
            threadType:
              frozenContext?.threadType ||
              (threadType === 'setup'
                ? 'setup_thread'
                : threadType === 'workspace'
                  ? 'month_workspace'
                  : 'task_thread'),
            operationType:
              frozenContext?.operationType ||
              (threadType === 'setup'
                ? 'setup'
                : opsDomain === 'engineering'
                  ? 'engineering_delivery'
                  : opsDomain === 'growth'
                    ? 'growth_ops'
                    : 'month_end_close'),
            modeContext:
              frozenContext?.mode ||
              (threadType === 'setup'
                ? undefined
                : threadType === 'workspace'
                  ? undefined
                  : opsDomain === 'engineering'
                    ? 'kanban'
                    : 'swipe'),
            monthKey: threadType === 'setup' ? undefined : monthKey,
            contextKey,
            topicId: sessionTopicId,
            taskCount:
              frozenContext?.taskCount ??
              (threadType === 'workspace'
                ? 0
                : threadType === 'setup'
                  ? 0
                  : routeTaskId && routeTaskId !== 'unknown-task'
                    ? 1
                    : 0),
            businessProfileId: activeProfile?.id,
            businessProfileName: activeProfile?.name,
            businessIndustry: activeProfile?.industry,
	            defaultOpsWorkspace: setupFlowState?.defaultOpsWorkspace || setupFlowState?.defaultOpsDomain || activeOpsDomain,
	            defaultOpsDomain: setupFlowState?.defaultOpsWorkspace || setupFlowState?.defaultOpsDomain || activeOpsDomain,
            onboardingGoal: getOnboardingGoal(user) || undefined,
            subscriptionTier: hasCompletedFreeTierBootstrap(user) ? 'free' : undefined,
            setupStatus: threadType === 'setup' ? setupFlowState?.status || 'draft' : undefined,
            setupChecklist: threadType === 'setup' ? setupFlowState?.checklist : undefined,
            filters:
              threadType === 'setup'
                ? undefined
                : {
                    statuses: opsHeaderFilters.status,
                    taskTypes: opsHeaderFilters.type,
                  },
            toolsIntended,
            contextPack: frozenContext || undefined,
          },
          autoResume: false,
          pinnedAttachments,
          systemPreamble: seed || undefined,
          initialPrompt: prompt || undefined,
          autoSendInitialPrompt: !!prompt,
          autoStartVoiceOnMount: autoStartVoice,
          onTaskPickerMonthChange: handleTaskPickerMonthChange,
          availableTools: activeOpsDomain === 'growth' ? growthAvailableTools || [] : undefined,
          onInvokeTool:
            activeOpsDomain === 'growth'
              ? async (tool, payload) => {
                  await handleInvokeGrowthTool(tool, { pinnedItems: payload.pinnedItems });
                }
              : undefined,
        }}
        pinnedContext={
          threadType === 'setup'
            ? undefined
            : {
                items: pinnedItems,
                onRemoveItem: frozenContext ? handleRemovePinnedTask : undefined,
                onClear: frozenContext ? handleClearPinnedTasks : undefined,
              }
        }
        inlineCards={
          threadType === 'setup' ? (
            <>
              <SetupFlowCards
                sessionId={activeChatSessionId || undefined}
                onStateChange={setSetupFlowState}
                onEnterWorkspace={handleEnterWorkspace}
                onExtAppCards={(cards) => {
                  setSetupExtAppCards((prev) => mergeRuntimeExtAppCards(prev, cards));
                }}
              />
              {setupExtAppCards.length > 0 ? (
                <ExtAppCardHost cards={setupExtAppCards} onCardsChange={setSetupExtAppCards} />
              ) : null}
            </>
          ) : undefined
        }
        layout={{ variant: 'fullpage', defaultMode: 'chat_only' }}
      />

      <WorkerStatusPopover
        isOpen={showLivePopover}
        onClose={() => setShowLivePopover(false)}
        opsDomain={activeOpsDomain}
        triggerRef={workerButtonRef}
      />

      {opsDomain === 'engineering' && devWorkerOpen ? (
        <div className="fixed inset-0 z-[80] bg-black/40 backdrop-blur-sm">
          <div className="absolute inset-y-4 left-4 right-4 flex flex-col overflow-hidden rounded-2xl border border-border bg-background shadow-2xl">
            <div className="flex items-center justify-between border-b border-border bg-card px-4 py-3">
              <div className="min-w-0">
                <p className="text-sm font-semibold text-foreground">Developer Worker</p>
                <p className="truncate text-xs text-muted-foreground">{devWorkerHandoff?.summary || routeTaskId}</p>
              </div>
              <button
                type="button"
                onClick={() => setDevWorkerOpen(false)}
                className={cn(
                  'inline-flex items-center justify-center rounded-lg border border-border bg-card p-2 text-muted-foreground',
                  'transition-colors hover:bg-secondary hover:text-foreground'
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
