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
import { useEffect, useMemo, useRef, useState } from 'react';
import { ChevronDown, ChevronRight, Loader2, Workflow } from 'lucide-react';
import { useAuth } from '@/lib/auth/auth-context';
import { useBusiness } from '@/lib/business-context';
import choreoApi, {
  type FailureMode,
  type PlanListItem,
  type TaskRunStatus,
  type VerifierVerdict,
} from '@/lib/api/choreo-orchestrate';
import { useChoreoPlan } from '@/lib/hooks/useChoreoPlan';
import { cn } from '@/lib/utils';

const POLL_INTERVAL_MS = 5_000;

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

function PlanRowExpanded({ planId }: { planId: string }) {
  const { plan, statuses, handoffsByTask, quiescent } = useChoreoPlan(planId);
  if (!plan) {
    return (
      <div className="flex items-center gap-1.5 px-3 py-2 text-[11px] text-muted-foreground">
        <Loader2 className="h-3 w-3 animate-spin" />
        <span>Loading task graph…</span>
      </div>
    );
  }
  return (
    <ul className="space-y-1 px-3 py-2">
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
  );
}

function PlanRow({ plan }: { plan: PlanListItem }) {
  const [open, setOpen] = useState(false);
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
      {open ? <PlanRowExpanded planId={plan.plan_id} /> : null}
    </li>
  );
}

export function ChoreoOrchestrateLane() {
  const { session } = useAuth();
  const { activeProfile } = useBusiness();
  const [plans, setPlans] = useState<PlanListItem[]>([]);
  const [activeCount, setActiveCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const inFlightRef = useRef(false);

  useEffect(() => {
    if (!session?.access_token || !activeProfile?.id) return;
    let cancelled = false;

    const fetchPlans = async () => {
      if (inFlightRef.current) return;
      inFlightRef.current = true;
      try {
        const data = await choreoApi.list(activeProfile.id, { limit: 10 });
        if (cancelled) return;
        setPlans(data.plans);
        setActiveCount(data.active_count);
        setError(null);
      } catch (err: unknown) {
        if (cancelled) return;
        const message = err instanceof Error ? err.message : 'failed to load plans';
        setError(message);
      } finally {
        inFlightRef.current = false;
        if (!cancelled) setLoading(false);
      }
    };

    fetchPlans();
    const handle = setInterval(fetchPlans, POLL_INTERVAL_MS);
    return () => {
      cancelled = true;
      clearInterval(handle);
    };
  }, [session?.access_token, activeProfile?.id]);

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
        <ul className="space-y-1.5">
          {plans.map((plan) => (
            <PlanRow key={plan.plan_id} plan={plan} />
          ))}
        </ul>
      )}
    </section>
  );
}
