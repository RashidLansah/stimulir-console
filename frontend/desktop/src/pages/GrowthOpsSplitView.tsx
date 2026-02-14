import { useEffect, useMemo, useState, type ComponentType } from 'react';
import { Navigate, useNavigate } from 'react-router-dom';
import { cn } from '@/lib/utils';
import { useBusiness } from '@/lib/business-context';
import { useContextStudioStore } from '@/lib/stores/context-studio-store';
import type { ChatAttachment } from '@/lib/types/agent-chat';
import { ContextStudio, type ContextStudioPinnedItem } from '@/components/context-studio/ContextStudio';
import { BusinessSwitcher } from '@/components/profile/BusinessSwitcher';
import { MonthYearSelector } from '@/components/layout/MonthYearSelector';
import { InboxPopover } from '@/components/inbox/InboxPopover';
import { UserProfile } from '@/components/auth/UserProfile';
import { StimulirLogo } from '@/components/brand/StimulirLogo';
import { useScopeStore } from '@/lib/stores/scope-store';
import { workerApi, type WorkerStatusResponse, type GrowthWorkerTask } from '@/lib/api/growth';
import { WorkerStatusBar } from '@/components/growth/WorkerStatusBar';
import { BarChart3, Radar, Users, BookOpen, FlaskConical, KanbanSquare, FileText, RefreshCw, XCircle, CheckCircle2, Loader2 } from 'lucide-react';

type GrowthModuleId = 'overview' | 'radar' | 'leads' | 'playbooks' | 'artifacts' | 'pipeline' | 'lab';

const MODULES: Array<{ id: GrowthModuleId; label: string; icon: ComponentType<{ className?: string }> }> = [
  { id: 'overview', label: 'Overview', icon: BarChart3 },
  { id: 'radar', label: 'Demand Radar', icon: Radar },
  { id: 'leads', label: 'Leads', icon: Users },
  { id: 'playbooks', label: 'Playbooks', icon: BookOpen },
  { id: 'artifacts', label: 'Artifacts', icon: FileText },
  { id: 'pipeline', label: 'Pipeline', icon: KanbanSquare },
  { id: 'lab', label: 'Experimentation Lab', icon: FlaskConical },
];

function buildPinnedAttachment(items: ContextStudioPinnedItem[]): ChatAttachment[] {
  if (!items.length) return [];
  const inferType = (id: string): ChatAttachment['type'] => {
    if (id.startsWith('signal:')) return 'signal';
    if (id.startsWith('lead:')) return 'lead';
    if (id.startsWith('playbook:')) return 'playbook';
    if (id.startsWith('growth_task:')) return 'task';
    return 'task';
  };
  return items.map((item) => ({
    id: item.id,
    type: inferType(item.id),
    name: item.title,
    content: item.json ? JSON.stringify(item.json) : undefined,
    metadata: item.subtitle ? { subtitle: item.subtitle } : undefined,
  }));
}

function normalizeTaskStatus(status: string | undefined): 'pending' | 'running' | 'completed' | 'failed' | 'other' {
  const s = String(status || '').toLowerCase().trim();
  if (s === 'pending' || s === 'queued') return 'pending';
  if (s === 'running' || s === 'leased' || s === 'executing' || s === 'in_progress') return 'running';
  if (s === 'completed' || s === 'done' || s === 'success') return 'completed';
  if (s === 'failed' || s === 'error') return 'failed';
  return 'other';
}

function matchesModule(taskType: string | undefined, module: GrowthModuleId): boolean {
  if (module === 'overview') return true;
  const tt = String(taskType || '').toLowerCase();
  const has = (...needles: string[]) => needles.some((n) => tt.includes(n));
  switch (module) {
    case 'radar':
      return has('radar', 'scan', 'discover');
    case 'leads':
      return has('lead', 'enrich', 'qualif');
    case 'playbooks':
      return has('playbook');
    case 'pipeline':
      return has('pipeline', 'stage', 'move');
    case 'lab':
      return has('experiment', 'ab_test', 'society');
    case 'artifacts':
      return false;
    default:
      return true;
  }
}

export function GrowthOpsSplitView() {
  const enabled = import.meta.env.VITE_ENABLE_GROWTH_OPS === 'true';
  if (!enabled) return <Navigate to="/admin/growth" replace />;

  const { activeProfile } = useBusiness();
  const navigate = useNavigate();
  const monthScope = useScopeStore((s) => s.monthScope);
  const monthKey = `${monthScope.year}-${String(monthScope.month).padStart(2, '0')}`;
  const [module, setModule] = useState<GrowthModuleId>('overview');
  const [pinnedItems, setPinnedItems] = useState<ContextStudioPinnedItem[]>([]);
  const [workerStatus, setWorkerStatus] = useState<WorkerStatusResponse | null>(null);
  const [workerLoading, setWorkerLoading] = useState(false);
  const [tasks, setTasks] = useState<GrowthWorkerTask[]>([]);
  const [tasksLoading, setTasksLoading] = useState(false);
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);

  const scopeKey = useMemo(() => {
    const profileKey = activeProfile?.id || 'no-profile';
    return `growth_ops:${profileKey}`;
  }, [activeProfile?.id]);

  const pinnedAttachments = useMemo(() => buildPinnedAttachment(pinnedItems), [pinnedItems]);

  const artifacts = useContextStudioStore((s) => s.getArtifactsForScope(scopeKey));
  const openArtifact = useContextStudioStore((s) => s.openArtifact);

  const systemPreamble = useMemo(() => {
    return [
      'You are Growth Ops.',
      'When you generate an artifact, ALWAYS output it inside <antArtifact> markup so it can be opened in the Artifact Pane.',
      'Prefer concise, practical outputs.',
      'If the user pinned context, treat it as the source of truth.',
    ].join('\n');
  }, []);

  const refreshWorkerStatus = async () => {
    setWorkerLoading(true);
    try {
      const status = await workerApi.getStatus();
      setWorkerStatus(status);
    } catch {
      setWorkerStatus(null);
    } finally {
      setWorkerLoading(false);
    }
  };

  const refreshWorkerTasks = async () => {
    setTasksLoading(true);
    try {
      const res = await workerApi.listTasks({ limit: 200, offset: 0 });
      setTasks(Array.isArray(res.tasks) ? res.tasks : []);
    } catch {
      setTasks([]);
    } finally {
      setTasksLoading(false);
    }
  };

  useEffect(() => {
    refreshWorkerStatus();
    refreshWorkerTasks();
    const interval = setInterval(refreshWorkerStatus, 5000);
    const tasksInterval = setInterval(refreshWorkerTasks, 7000);
    return () => clearInterval(interval);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeProfile?.id]);

  const queue = workerStatus?.queue;
  const pendingByType = queue?.pending_by_type || {};
  const isRunning = Boolean((queue?.total_pending || 0) > 0 || (queue?.total_running || 0) > 0);

  const selectedTask = useMemo(() => tasks.find((t) => t.id === selectedTaskId) || null, [selectedTaskId, tasks]);
  const visibleTasks = useMemo(() => {
    if (module === 'artifacts') return [];
    return tasks
      .filter((t) => matchesModule(t.task_type, module))
      .sort((a, b) => {
        const aRank = normalizeTaskStatus(a.status) === 'running' ? 0 : normalizeTaskStatus(a.status) === 'pending' ? 1 : 2;
        const bRank = normalizeTaskStatus(b.status) === 'running' ? 0 : normalizeTaskStatus(b.status) === 'pending' ? 1 : 2;
        if (aRank !== bRank) return aRank - bRank;
        return String(b.created_at || '').localeCompare(String(a.created_at || ''));
      });
  }, [module, tasks]);

  const attachTaskToChat = (task: GrowthWorkerTask) => {
    setPinnedItems((prev) => {
      const id = `growth_task:${task.id}`;
      const next: ContextStudioPinnedItem = {
        id,
        title: task.task_type || 'growth_task',
        subtitle: `${task.status || 'unknown'}${task.platform ? ` · ${task.platform}` : ''}`,
        json: task,
      };
      // keep unique by id, newest first
      const rest = prev.filter((p) => p.id !== id);
      return [next, ...rest].slice(0, 6);
    });
  };

  return (
    <div className="finance-ops-theme h-screen flex flex-col bg-background text-foreground overflow-hidden">
      <header className="bg-card border-b border-border px-3 sm:px-4 lg:px-6 py-2 sm:py-3 lg:py-4 flex-shrink-0 relative z-40">
        <div className="flex flex-col gap-2 sm:flex-row sm:justify-between sm:items-center">
          <div className="flex items-center gap-2 lg:gap-3 flex-shrink-0 min-w-0">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-card shadow-sm ring-1 ring-border">
              <StimulirLogo size={22} />
            </div>
            <BusinessSwitcher variant="header" subtitle={monthKey} />
          </div>

          <div className="flex items-center gap-1.5 sm:gap-2 lg:gap-3 min-w-0 w-full sm:w-auto overflow-x-auto sm:overflow-visible pb-1 sm:pb-0 scrollbar-hide">
            <div className="hidden sm:block">
              <MonthYearSelector />
            </div>

            <div className="h-6 w-px bg-border hidden xl:block" />

            <button
              type="button"
              onClick={refreshWorkerStatus}
              disabled={workerLoading}
              className="p-1.5 sm:p-2 rounded-xl border border-border bg-card hover:bg-secondary/60 transition-colors disabled:opacity-50 flex-shrink-0"
              title="Refresh worker status"
            >
              <RefreshCw className={cn("w-4 h-4 sm:w-5 sm:h-5 text-muted-foreground", workerLoading && "animate-spin")} />
            </button>

            <div className="h-6 w-px bg-border hidden xl:block" />

            <InboxPopover
              fallbackTaskId={null}
              currentMonthKey={monthKey}
              onOpenTask={(taskId) => {
                navigate(`/ops/finance/context/${taskId}?month=${encodeURIComponent(monthKey)}`);
              }}
            />

            <UserProfile />
          </div>
        </div>

        <div className="mt-3">
          <WorkerStatusBar isRunning={isRunning} />
        </div>
      </header>

      <div className="flex-1 min-h-0 flex flex-col lg:flex-row overflow-hidden">
        <aside className="w-full lg:w-[340px] shrink-0 border-r border-border bg-card/50 p-3 overflow-y-auto max-h-[40vh] lg:max-h-none">
          <div className="mb-3 rounded-xl border border-border bg-card p-3">
            <div className="flex items-center justify-between gap-2">
              <div className="text-sm font-semibold">Growth Worker</div>
              <div className={cn("text-xs font-medium", isRunning ? "text-primary" : "text-muted-foreground")}>
                {isRunning ? "Active" : "Idle"}
              </div>
            </div>
            {queue ? (
              <div className="mt-2 text-xs text-muted-foreground space-y-1">
                <div className="flex items-center justify-between">
                  <span>Pending</span>
                  <span className="font-medium text-foreground">{queue.total_pending || 0}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span>Running</span>
                  <span className="font-medium text-foreground">{queue.total_running || 0}</span>
                </div>
                <div className="mt-2 border-t border-border pt-2 space-y-1">
                  {Object.keys(pendingByType).length === 0 ? (
                    <div className="text-[11px] text-muted-foreground/80">No queued tasks</div>
                  ) : (
                    Object.entries(pendingByType)
                      .sort((a, b) => Number(b[1] || 0) - Number(a[1] || 0))
                      .slice(0, 6)
                      .map(([type, count]) => (
                        <div key={type} className="flex items-center justify-between gap-2">
                          <span className="truncate">{type}</span>
                          <span className="font-medium text-foreground">{count}</span>
                        </div>
                      ))
                  )}
                </div>
              </div>
            ) : (
              <div className="mt-2 text-xs text-muted-foreground">
                Worker status unavailable.
              </div>
            )}
          </div>

          <div className="space-y-1">
            {MODULES.map((m) => {
              const Icon = m.icon;
              const active = m.id === module;
              return (
                <button
                  key={m.id}
                  type="button"
                  onClick={() => {
                    setModule(m.id);
                    setSelectedTaskId(null);
                  }}
                  className={cn(
                    'w-full flex items-center gap-2 rounded-xl px-3 py-2 text-sm transition-colors',
                    active ? 'bg-accent text-foreground ring-1 ring-primary/25' : 'hover:bg-secondary/60 text-muted-foreground hover:text-foreground'
                  )}
                >
                  <Icon className="w-4 h-4" />
                  <span className="truncate">{m.label}</span>
                </button>
              );
            })}
          </div>

          <div className="mt-4">
            <div className="flex items-center justify-between gap-2 px-1">
              <div className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">Queue</div>
              <div className="flex items-center gap-2 text-xs text-muted-foreground">
                {tasksLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
                <span>{visibleTasks.length}</span>
              </div>
            </div>
            <div className="mt-2 space-y-1">
              {module === 'artifacts' ? (
                <div className="rounded-xl border border-dashed border-border bg-card p-3 text-xs text-muted-foreground">
                  Artifacts are generated via Context Studio on the right.
                </div>
              ) : visibleTasks.length === 0 ? (
                <div className="rounded-xl border border-dashed border-border bg-card p-3 text-xs text-muted-foreground">
                  No worker tasks for this module yet.
                </div>
              ) : (
                visibleTasks.slice(0, 60).map((t) => {
                  const lane = normalizeTaskStatus(t.status);
                  const active = t.id === selectedTaskId;
                  const dot =
                    lane === 'running' ? 'bg-indigo-500' :
                    lane === 'pending' ? 'bg-yellow-500' :
                    lane === 'completed' ? 'bg-emerald-500' :
                    lane === 'failed' ? 'bg-rose-500' :
                    'bg-muted-foreground/40';
                  return (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => setSelectedTaskId(t.id)}
                      className={cn(
                        'w-full rounded-xl border px-3 py-2 text-left transition-colors',
                        active ? 'border-primary/30 bg-primary/5' : 'border-border bg-card hover:bg-secondary/40'
                      )}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <span className={cn('h-2 w-2 rounded-full', dot)} />
                            <span className="text-sm font-semibold truncate">{t.task_type || 'growth_task'}</span>
                          </div>
                          <div className="mt-1 text-[11px] text-muted-foreground truncate">
                            {t.status || 'unknown'}
                            {t.platform ? ` · ${t.platform}` : ''}
                            {t.lead_id ? ` · lead:${t.lead_id}` : ''}
                            {t.topic_id ? ` · topic:${t.topic_id}` : ''}
                          </div>
                        </div>
                        <div className="text-[10px] text-muted-foreground whitespace-nowrap">
                          {t.attempt_count}/{t.max_attempts}
                        </div>
                      </div>
                      {t.last_error ? (
                        <div className="mt-2 text-[11px] text-rose-600 line-clamp-2">
                          {t.last_error}
                        </div>
                      ) : null}
                    </button>
                  );
                })
              )}
            </div>
          </div>
        </aside>

        <main className="flex-1 min-w-0 min-h-0 overflow-y-auto p-4 sm:p-6">
          {module === 'artifacts' ? (
            <div>
              <div className="flex items-center justify-between gap-3 mb-4">
                <div>
                  <h2 className="text-xl font-semibold">Artifacts</h2>
                  <p className="text-sm text-muted-foreground">Generated via Context Studio (right dock) for this Growth Ops scope.</p>
                </div>
              </div>
              {artifacts.length === 0 ? (
                <div className="rounded-2xl border border-dashed border-border bg-card p-8 text-center text-muted-foreground">
                  No artifacts yet. Generate one from the Growth Ops Agent dock.
                </div>
              ) : (
                <div className="grid grid-cols-[repeat(auto-fit,minmax(280px,1fr))] gap-3">
                  {artifacts.map((a) => (
                    <button
                      key={a.id}
                      type="button"
                      onClick={() => openArtifact(a.id)}
                      className="text-left rounded-2xl border border-border bg-card p-4 hover:bg-secondary/40 transition-colors"
                    >
                      <div className="font-semibold truncate">{a.title}</div>
                      <div className="text-xs text-muted-foreground mt-1 truncate">
                        {a.type} · v{a.version}
                      </div>
                      <div className="text-xs text-muted-foreground mt-2 truncate">
                        Updated {new Date(a.updatedAt).toLocaleString()}
                      </div>
                    </button>
                  ))}
                </div>
              )}
            </div>
          ) : selectedTask ? (
            <div className="max-w-4xl">
              <div className="flex items-start justify-between gap-4">
                <div className="min-w-0">
                  <h1 className="text-2xl font-semibold truncate">{selectedTask.task_type || 'growth_task'}</h1>
                  <p className="mt-1 text-sm text-muted-foreground">
                    Status: <span className="font-medium text-foreground">{selectedTask.status || 'unknown'}</span>
                    {selectedTask.platform ? ` · Platform: ${selectedTask.platform}` : ''}
                  </p>
                  <p className="mt-1 text-xs text-muted-foreground">
                    Task ID: <span className="font-mono">{selectedTask.id}</span>
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => attachTaskToChat(selectedTask)}
                    className="rounded-xl border border-border bg-card px-3 py-2 text-sm font-medium hover:bg-secondary/60 transition-colors"
                    title="Attach selected worker task to Context Studio"
                  >
                    Attach to Chat
                  </button>
                  <button
                    type="button"
                    onClick={() => setSelectedTaskId(null)}
                    className="rounded-xl border border-border bg-card p-2 hover:bg-secondary/60 transition-colors"
                    title="Close"
                  >
                    <XCircle className="h-5 w-5 text-muted-foreground" />
                  </button>
                </div>
              </div>

              <div className="mt-6 grid grid-cols-3 gap-3">
                <div className="rounded-2xl border border-border bg-card p-4">
                  <div className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">Attempts</div>
                  <div className="mt-2 text-lg font-semibold">{selectedTask.attempt_count}/{selectedTask.max_attempts}</div>
                </div>
                <div className="rounded-2xl border border-border bg-card p-4">
                  <div className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">Lead</div>
                  <div className="mt-2 text-sm font-mono truncate">{selectedTask.lead_id || '—'}</div>
                </div>
                <div className="rounded-2xl border border-border bg-card p-4">
                  <div className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">Topic</div>
                  <div className="mt-2 text-sm font-mono truncate">{selectedTask.topic_id || '—'}</div>
                </div>
              </div>

              {selectedTask.last_error ? (
                <div className="mt-4 rounded-2xl border border-rose-200 bg-rose-50/60 p-4">
                  <div className="text-sm font-semibold text-rose-700">Last error</div>
                  <div className="mt-2 text-sm text-rose-800 whitespace-pre-wrap">{selectedTask.last_error}</div>
                </div>
              ) : null}

              <div className="mt-6 rounded-2xl border border-border bg-card p-4">
                <div className="flex items-center justify-between gap-2">
                  <div className="text-sm font-semibold">Raw payload</div>
                  <div className="text-xs text-muted-foreground">For debugging + agentic feedback loop</div>
                </div>
                <pre className="mt-3 max-h-[520px] overflow-auto rounded-xl bg-secondary/30 p-3 text-xs">
{JSON.stringify(selectedTask, null, 2)}
                </pre>
              </div>
            </div>
          ) : (
            <div className="max-w-4xl">
              <h1 className="text-2xl font-semibold">Growth Ops Workspace</h1>
              <p className="mt-2 text-sm text-muted-foreground">
                This workspace is intentionally a feedback loop around the Growth worker and Context Studio, not a port of the Overlord Admin Growth UI.
                Pick a module on the left to view worker tasks, then attach a task to chat to drive actions and artifacts.
              </p>
              <div className="mt-6 grid grid-cols-3 gap-3">
                {MODULES.filter((m) => m.id !== 'artifacts').map((m) => {
                  const pending = visibleTasks.filter((t) => normalizeTaskStatus(t.status) === 'pending').length;
                  const running = visibleTasks.filter((t) => normalizeTaskStatus(t.status) === 'running').length;
                  return (
                    <button
                      key={m.id}
                      type="button"
                      onClick={() => setModule(m.id)}
                      className="rounded-2xl border border-border bg-card p-4 text-left hover:bg-secondary/40 transition-colors"
                    >
                      <div className="text-sm font-semibold">{m.label}</div>
                      <div className="mt-2 flex items-center gap-3 text-xs text-muted-foreground">
                        <span className="inline-flex items-center gap-1"><CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" /> running {running}</span>
                        <span className="inline-flex items-center gap-1"><FileText className="h-3.5 w-3.5 text-yellow-600" /> pending {pending}</span>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
          )}
        </main>

        <aside className="w-full lg:w-[520px] lg:max-w-[42vw] shrink-0 border-l border-border bg-background overflow-hidden max-h-[55vh] lg:max-h-none">
          <div className="h-full">
            <ContextStudio
              workspace={{
                scopeKey,
                title: 'Growth Ops Agent',
                subtitle: activeProfile?.name || undefined,
              }}
              chat={{
                transport: 'growth',
                sessionTopicId: 'growth_ops',
                sessionMetadata: { domain: 'growth_ops', scopeKey },
                autoResume: true,
                pinnedAttachments,
                systemPreamble,
              }}
              pinnedContext={{
                items: pinnedItems,
                onClear: pinnedItems.length ? () => setPinnedItems([]) : undefined,
              }}
              layout={{ variant: 'dock', defaultMode: 'chat_only' }}
            />
          </div>
        </aside>
      </div>
    </div>
  );
}
