/**
 * Workspace-level lane for the Choreo Orchestrator inside the
 * WorkerStatusPopover. Polls the choreo_orchestrate plans list every
 * few seconds, surfaces the active count + each plan as a collapsible
 * row. Click a row to expand task-by-task progress (which itself
 * subscribes to that plan's SSE stream via useChoreoPlan).
 *
 * Lives in its own file so the 3.3k-line WorkerStatusPanel.tsx only
 * needs a single-line render integration.
 */
import { useMemo, useState } from 'react';
import { ChevronDown, ChevronRight, Loader2, Trash2, Workflow } from 'lucide-react';
import choreoApi, {
  type FailureMode,
  type PlanListItem,
  type TaskRunStatus,
  type VerifierVerdict,
} from '@/lib/api/choreo-orchestrate';
import { useChoreoPlan } from '@/lib/hooks/useChoreoPlan';
import { useChoreoPlans } from '@/lib/hooks/useChoreoPlans';
import { cn } from '@/lib/utils';

const POLL_INTERVAL_MS = 5_000;
const PAGE_SIZE = 8;

const STATUS_BADGE: Record<TaskRunStatus, string> = {
  pending: 'bg-secondary text-muted-foreground',
  running: 'bg-amber-100 text-amber-700',
  success: 'bg-emerald-100 text-emerald-700',
  partial: 'bg-yellow-100 text-yellow-800',
  blocked: 'bg-rose-100 text-rose-700',
  error: 'bg-rose-100 text-rose-700',
};

const FAILURE_BADGE: Record<FailureMode, string> = {
  'cap-hit': 'bg-amber-100 text-amber-700',
  oom: 'bg-rose-100 text-rose-700',
  'network-drop': 'bg-sky-100 text-sky-700',
  'tool-error': 'bg-purple-100 text-purple-700',
  unknown: 'bg-slate-100 text-slate-700',
};

const VERDICT_BADGE: Partial<Record<VerifierVerdict, string>> = {
  'live-ui-verified': 'bg-emerald-50 text-emerald-700',
  'live-doc-verified': 'bg-emerald-50 text-emerald-700',
  'unit-test-verified': 'bg-emerald-50 text-emerald-700',
  'evidence-block-verified': 'bg-emerald-50 text-emerald-700',
  'type-check-only': 'bg-amber-50 text-amber-700',
  'format-only': 'bg-amber-50 text-amber-700',
  'verifier-blocked': 'bg-yellow-50 text-yellow-800',
  'verifier-failed': 'bg-rose-50 text-rose-700',
};

function PurgeRunButton({ onPurge, purging }: { onPurge: () => void; purging: boolean }) {
  return (
    <button
      type="button"
      onClick={onPurge}
      disabled={purging}
      className="inline-flex items-center gap-1 rounded-full border border-rose-200 px-2 py-1 text-[10px] font-medium text-rose-700 hover:bg-rose-50 disabled:cursor-not-allowed disabled:opacity-60"
    >
      {purging ? <Loader2 className="h-3 w-3 animate-spin" /> : <Trash2 className="h-3 w-3" />}
      {purging ? 'Purging…' : 'Stop & purge'}
    </button>
  );
}

function PlanRowExpanded({
  planId,
  onPurge,
  purging,
  purgeError,
}: {
  planId: string;
  onPurge: () => void;
  purging: boolean;
  purgeError: string | null;
}) {
  const { plan, statuses, handoffsByTask, quiescent } = useChoreoPlan(planId);
  if (!plan) {
    return (
      <div className="space-y-2 px-3 py-2">
        <div className="flex items-center justify-between gap-2">
          <span className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
            <Loader2 className="h-3 w-3 animate-spin" />
            <span>Loading task graph…</span>
          </span>
          <PurgeRunButton onPurge={onPurge} purging={purging} />
        </div>
        {purgeError ? (
          <p className="text-[10px] text-rose-700">{purgeError}</p>
        ) : null}
      </div>
    );
  }
  return (
    <div className="space-y-2 px-3 py-2">
      <ul className="space-y-1">
        {plan.plan.tasks.map((task) => {
          const taskStatus = (statuses[task.name] || 'pending') as TaskRunStatus;
          const attempts = handoffsByTask[task.name] || [];
          const last = attempts.length ? attempts[attempts.length - 1] : null;
          return (
            <li key={task.name} className="flex flex-wrap items-center gap-1.5 text-[11px]">
              <span className="font-mono text-[10px] text-muted-foreground">{task.type}</span>
              <span className="font-medium text-foreground">{task.name}</span>
              <span className={cn('rounded-full px-1.5 py-0.5 text-[10px] font-medium', STATUS_BADGE[taskStatus])}>
                {taskStatus}
              </span>
              {last?.verdict ? (
                <span className={cn('rounded-full px-1.5 py-0.5 text-[10px] font-medium', VERDICT_BADGE[last.verdict] || 'bg-slate-100 text-slate-700')}>
                  {last.verdict}
                </span>
              ) : null}
              {last?.failure_mode ? (
                <span className={cn('rounded-full px-1.5 py-0.5 text-[10px] font-medium', FAILURE_BADGE[last.failure_mode])}>
                  {last.failure_mode}
                </span>
              ) : null}
            </li>
          );
        })}
        {quiescent ? (
          <li className="pt-1 text-[10px] text-emerald-600">plan quiescent</li>
        ) : null}
      </ul>
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border/70 pt-2">
        <span className="text-[10px] text-muted-foreground">
          Stop signal is best-effort; purge removes this run from the worker lane.
        </span>
        <PurgeRunButton onPurge={onPurge} purging={purging} />
      </div>
      {purgeError ? (
        <p className="text-[10px] text-rose-700">{purgeError}</p>
      ) : null}
    </div>
  );
}

function PlanRow({ plan, onPurged }: { plan: PlanListItem; onPurged: () => Promise<void> }) {
  const [open, setOpen] = useState(false);
  const [purging, setPurging] = useState(false);
  const [purgeError, setPurgeError] = useState<string | null>(null);
  const taskNames = Object.keys(plan.statuses || {});
  const total = taskNames.length;
  const terminal = taskNames.filter((n) => {
    const s = plan.statuses[n];
    return s && s !== 'pending' && s !== 'running';
  }).length;
  const succeeded = taskNames.filter((n) => plan.statuses[n] === 'success').length;
  const failing = taskNames.filter((n) => plan.statuses[n] === 'error' || plan.statuses[n] === 'blocked').length;
  const pct = total > 0 ? Math.round((terminal / total) * 100) : 0;
  const phaseColor = !plan.is_active
    ? failing > 0 ? 'bg-rose-500' : 'bg-emerald-500'
    : 'bg-amber-500';
  const updated = useMemo(() => {
    if (!plan.updated_at) return '';
    const d = new Date(plan.updated_at);
    return Number.isNaN(d.getTime()) ? '' : d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  }, [plan.updated_at]);

  const handlePurge = async () => {
    if (purging) return;
    setPurgeError(null);
    setPurging(true);
    try {
      await choreoApi.purge(plan.plan_id);
      await onPurged();
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : 'Failed to purge Choreo run.';
      setPurgeError(message);
    } finally {
      setPurging(false);
    }
  };

  return (
    <li className="rounded-lg border border-border bg-background">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-start gap-2 px-2.5 py-2 text-left hover:bg-secondary/40 transition-colors"
      >
        <span className="mt-0.5 text-muted-foreground">
          {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
        </span>
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex items-center gap-2">
            <span className="truncate text-xs font-medium text-foreground">
              {plan.summary || plan.root_slug || plan.plan_id}
            </span>
            {plan.andon ? (
              <span className="rounded-full bg-rose-100 px-1.5 py-0.5 text-[10px] font-medium text-rose-700">
                andon
              </span>
            ) : null}
            {!plan.is_active ? (
              <span className={cn('rounded-full px-1.5 py-0.5 text-[10px] font-medium', failing > 0 ? 'bg-rose-100 text-rose-700' : 'bg-emerald-100 text-emerald-700')}>
                {failing > 0 ? 'errors' : 'done'}
              </span>
            ) : (
              <span className="rounded-full bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium text-amber-700">
                running
              </span>
            )}
          </div>
          <div className="space-y-1">
            <div className="h-1 w-full overflow-hidden rounded-full bg-secondary">
              <div className={cn('h-full rounded-full transition-all', phaseColor)} style={{ width: `${pct}%` }} />
            </div>
            <div className="flex items-center justify-between text-[10px] text-muted-foreground">
              <span>{succeeded}/{total} ok{failing > 0 ? ` · ${failing} failing` : ''}</span>
              {updated ? <span>{updated}</span> : null}
            </div>
          </div>
        </div>
      </button>
      {open ? (
        <PlanRowExpanded
          planId={plan.plan_id}
          onPurge={handlePurge}
          purging={purging}
          purgeError={purgeError}
        />
      ) : null}
    </li>
  );
}

export function ChoreoOrchestrateLane() {
  const [page, setPage] = useState(0);
  const offset = page * PAGE_SIZE;
  const { plans, activeCount, totalCount, hasNext, loading, error, refresh } = useChoreoPlans({
    limit: PAGE_SIZE,
    offset,
    pollMs: POLL_INTERVAL_MS,
  });
  const hasPrevious = page > 0;
  const pageStart = totalCount > 0 ? offset + 1 : 0;
  const pageEnd = Math.min(offset + plans.length, totalCount);
  const handlePurged = async () => {
    if (plans.length <= 1 && page > 0) {
      setPage((value) => Math.max(0, value - 1));
      return;
    }
    await refresh();
  };

  return (
    <section className="space-y-2">
      <header className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Workflow className="h-3.5 w-3.5 text-muted-foreground" />
          <h3 className="text-xs font-semibold text-foreground">Choreo Orchestrator</h3>
        </div>
        <span className="text-[11px] text-muted-foreground">
          {activeCount > 0 ? `${activeCount} active` : 'idle'}
        </span>
      </header>
      {loading ? (
        <p className="px-2 py-1 text-[11px] text-muted-foreground">Loading plans…</p>
      ) : error ? (
        <p className="px-2 py-1 text-[11px] text-rose-700">{error}</p>
      ) : plans.length === 0 ? (
        <p className="px-2 py-1 text-[11px] text-muted-foreground">No plans yet for this profile.</p>
      ) : (
        <div className="space-y-2">
          <ul className="space-y-1.5">
            {plans.map((plan) => (
              <PlanRow key={plan.plan_id} plan={plan} onPurged={handlePurged} />
            ))}
          </ul>
          {(totalCount > PAGE_SIZE || page > 0) ? (
            <div className="flex items-center justify-between gap-2 px-1 text-[10px] text-muted-foreground">
              <span>
                {pageStart}-{pageEnd} of {totalCount}
              </span>
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  onClick={() => setPage((value) => Math.max(0, value - 1))}
                  disabled={!hasPrevious}
                  className="rounded-full border border-border px-2 py-1 font-medium text-foreground hover:bg-secondary/60 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  Prev
                </button>
                <button
                  type="button"
                  onClick={() => setPage((value) => value + 1)}
                  disabled={!hasNext}
                  className="rounded-full border border-border px-2 py-1 font-medium text-foreground hover:bg-secondary/60 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  Next
                </button>
              </div>
            </div>
          ) : null}
        </div>
      )}
    </section>
  );
}
