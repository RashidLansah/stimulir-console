/**
 * Live progress page for one choreo_orchestrate plan.
 *
 * Mounted at /choreo-orchestrate/plans/:planId. Subscribes to the SSE
 * stream and renders each task's handoff history as it lands. Used by
 * the chat card's "View progress" action when a legal_ops or
 * finance_ops capability publishes a plan.
 */
import { useParams } from 'react-router-dom';
import { useChoreoPlan } from '@/lib/hooks/useChoreoPlan';
import type {
  FailureMode,
  HandoffRecord,
  TaskRunStatus,
  VerifierVerdict,
} from '@/lib/api/choreo-orchestrate';
import { cn } from '@/lib/utils';

const STATUS_BADGE_CLASS: Record<TaskRunStatus, string> = {
  pending: 'bg-secondary text-muted-foreground',
  running: 'bg-amber-100 text-amber-700',
  success: 'bg-emerald-100 text-emerald-700',
  partial: 'bg-yellow-100 text-yellow-800',
  blocked: 'bg-rose-100 text-rose-700',
  error: 'bg-rose-100 text-rose-700',
};

const FAILURE_MODE_BADGE_CLASS: Record<FailureMode, string> = {
  'cap-hit': 'bg-amber-100 text-amber-700',
  oom: 'bg-rose-100 text-rose-700',
  'network-drop': 'bg-sky-100 text-sky-700',
  'tool-error': 'bg-purple-100 text-purple-700',
  unknown: 'bg-slate-100 text-slate-700',
};

const VERDICT_BADGE_CLASS: Partial<Record<VerifierVerdict, string>> = {
  'live-ui-verified': 'bg-emerald-100 text-emerald-700',
  'live-doc-verified': 'bg-emerald-100 text-emerald-700',
  'unit-test-verified': 'bg-emerald-100 text-emerald-700',
  'evidence-block-verified': 'bg-emerald-100 text-emerald-700',
  'type-check-only': 'bg-amber-100 text-amber-700',
  'format-only': 'bg-amber-100 text-amber-700',
  'verifier-blocked': 'bg-yellow-100 text-yellow-800',
  'verifier-failed': 'bg-rose-100 text-rose-700',
};

function StatusBadge({ status }: { status: TaskRunStatus | undefined }) {
  const klass = status ? STATUS_BADGE_CLASS[status] : 'bg-secondary text-muted-foreground';
  return (
    <span className={cn('inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium', klass)}>
      {status || 'pending'}
    </span>
  );
}

function VerdictBadge({ verdict }: { verdict?: VerifierVerdict | null }) {
  if (!verdict) return null;
  const klass = VERDICT_BADGE_CLASS[verdict] || 'bg-slate-100 text-slate-700';
  return (
    <span className={cn('inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium', klass)}>
      {verdict}
    </span>
  );
}

function FailureBadge({ mode }: { mode?: FailureMode | null }) {
  if (!mode) return null;
  return (
    <span className={cn('inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium', FAILURE_MODE_BADGE_CLASS[mode])}>
      {mode}
    </span>
  );
}

function HandoffRow({ handoff }: { handoff: HandoffRecord }) {
  return (
    <div className="rounded-lg border border-border bg-background p-3">
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        <span className="font-mono">attempt {handoff.attempt}</span>
        <StatusBadge status={handoff.status as TaskRunStatus} />
        <VerdictBadge verdict={handoff.verdict} />
        <FailureBadge mode={handoff.failure_mode} />
      </div>
      {handoff.summary ? (
        <p className="mt-2 whitespace-pre-wrap text-sm text-foreground">{handoff.summary}</p>
      ) : null}
      {handoff.error_text ? (
        <p className="mt-2 whitespace-pre-wrap rounded-md bg-rose-50 px-3 py-2 text-xs text-rose-900">
          {handoff.error_text}
        </p>
      ) : null}
      {Object.keys(handoff.evidence || {}).length > 0 ? (
        <pre className="mt-2 overflow-x-auto rounded-md bg-secondary px-3 py-2 text-xs">
          {JSON.stringify(handoff.evidence, null, 2)}
        </pre>
      ) : null}
      {handoff.notes && handoff.notes.length > 0 ? (
        <ul className="mt-2 list-inside list-disc space-y-0.5 text-xs text-muted-foreground">
          {handoff.notes.map((note, idx) => (
            <li key={idx}>{note}</li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

export function ChoreoPlanProgress() {
  const { planId } = useParams<{ planId: string }>();
  const { plan, handoffsByTask, statuses, quiescent, andon, loading, error, refresh } =
    useChoreoPlan(planId || null);

  if (!planId) {
    return <div className="p-8 text-sm text-muted-foreground">Missing plan id.</div>;
  }
  if (loading && !plan) {
    return <div className="p-8 text-sm text-muted-foreground">Loading plan…</div>;
  }
  if (error && !plan) {
    return (
      <div className="p-8 text-sm text-rose-700">
        Failed to load plan: {error}
        <button
          type="button"
          onClick={refresh}
          className="ml-3 underline hover:no-underline"
        >
          Retry
        </button>
      </div>
    );
  }
  if (!plan) {
    return null;
  }

  return (
    <div className="finance-ops-theme min-h-[100dvh] bg-background">
      <div className="mx-auto max-w-3xl px-4 py-8">
        <div className="mb-6">
          <h1 className="text-2xl font-semibold text-foreground">{plan.summary || plan.goal}</h1>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            <code className="rounded bg-secondary px-1.5 py-0.5">{plan.plan_id}</code>
            <span>•</span>
            <span>{plan.session_id}</span>
            {plan.root_slug ? (
              <>
                <span>•</span>
                <span>{plan.root_slug}</span>
              </>
            ) : null}
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            {quiescent ? (
              <span className="inline-flex items-center rounded-full bg-emerald-100 px-2.5 py-1 text-xs font-medium text-emerald-700">
                quiescent
              </span>
            ) : (
              <span className="inline-flex items-center rounded-full bg-amber-100 px-2.5 py-1 text-xs font-medium text-amber-700">
                running
              </span>
            )}
            {andon ? (
              <span className="inline-flex items-center rounded-full bg-rose-100 px-2.5 py-1 text-xs font-medium text-rose-700">
                andon raised
              </span>
            ) : null}
            <button
              type="button"
              onClick={refresh}
              className="ml-auto inline-flex items-center rounded-md border border-border bg-background px-2.5 py-1 text-xs font-medium hover:bg-secondary"
            >
              Refresh
            </button>
          </div>
        </div>

        <div className="space-y-6">
          {plan.plan.tasks.map((task) => {
            const status = statuses[task.name];
            const attempts = handoffsByTask[task.name] || [];
            return (
              <section
                key={task.name}
                className="rounded-2xl border border-border bg-card p-5 shadow-sm"
              >
                <header className="mb-3 flex flex-wrap items-center gap-3">
                  <span className="rounded-full bg-secondary px-2.5 py-0.5 text-xs uppercase tracking-wide text-muted-foreground">
                    {task.type}
                  </span>
                  <h2 className="text-base font-semibold text-foreground">{task.name}</h2>
                  <StatusBadge status={status} />
                  {task.verifies ? (
                    <span className="text-xs text-muted-foreground">
                      verifies <code className="rounded bg-secondary px-1 py-0.5">{task.verifies}</code>
                    </span>
                  ) : null}
                </header>
                <p className="mb-4 whitespace-pre-wrap text-sm text-muted-foreground">
                  {task.scoped_goal}
                </p>
                {attempts.length === 0 ? (
                  <p className="text-xs text-muted-foreground italic">No handoffs yet.</p>
                ) : (
                  <div className="space-y-3">
                    {attempts.map((handoff) => (
                      <HandoffRow
                        key={`${handoff.task_name}-${handoff.attempt}`}
                        handoff={handoff}
                      />
                    ))}
                  </div>
                )}
              </section>
            );
          })}
        </div>
      </div>
    </div>
  );
}
