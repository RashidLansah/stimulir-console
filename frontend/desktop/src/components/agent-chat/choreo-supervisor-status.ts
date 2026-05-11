import type { RuntimeExtAppCard } from '@/lib/api/capabilities';
import type { PlanResponse, TaskRunStatus } from '@/lib/api/choreo-orchestrate';
import { useChoreoPlan } from '@/lib/hooks/useChoreoPlan';

export type ChoreoSupervisorToolStatus = 'pending' | 'running' | 'completed' | 'error';

const CHOREO_PLAN_CARD_TYPE = 'choreo_orchestrate_plan';
const TERMINAL_SUCCESS_CARD_STATUSES = new Set(['complete', 'completed', 'success']);
const TERMINAL_ERROR_STATUSES = new Set(['failed', 'failure', 'error', 'blocked']);
const ACTIVE_CARD_STATUSES = new Set(['in_progress', 'active', 'running', 'pending']);
const SUCCESS_TASK_STATUSES = new Set<TaskRunStatus>(['success', 'partial']);
const ACTIVE_TASK_STATUSES = new Set<TaskRunStatus>(['pending', 'running']);
const ERROR_TASK_STATUSES = new Set<TaskRunStatus>(['blocked', 'error']);

export function isChoreoSupervisorToolName(name: string | undefined): boolean {
  const normalized = String(name || '').trim().toLowerCase();
  return normalized === 'choreo_supervisor' || normalized.includes('choreo_supervisor');
}

function choreoPlanCardFromCards(cards: RuntimeExtAppCard[] | undefined): RuntimeExtAppCard | null {
  return (cards || []).find((card) => card.type === CHOREO_PLAN_CARD_TYPE) || null;
}

function choreoPlanIdFromCards(cards: RuntimeExtAppCard[] | undefined): string | null {
  const card = choreoPlanCardFromCards(cards);
  if (!card) return null;
  return String(card.payload?.planId || card.payload?.plan_id || '').trim() || null;
}

export function choreoSupervisorStatusFromCards(
  cards: RuntimeExtAppCard[] | undefined,
): ChoreoSupervisorToolStatus | null {
  const choreoCard = choreoPlanCardFromCards(cards);
  if (!choreoCard) return null;
  const status = String(choreoCard.status || '').trim().toLowerCase();
  if (TERMINAL_SUCCESS_CARD_STATUSES.has(status)) return 'completed';
  if (TERMINAL_ERROR_STATUSES.has(status)) return 'error';
  if (ACTIVE_CARD_STATUSES.has(status)) return 'running';
  return null;
}

function choreoSupervisorStatusFromPlan(
  plan: PlanResponse | null,
  statuses: Record<string, TaskRunStatus>,
  quiescent: boolean,
  andon: boolean,
): ChoreoSupervisorToolStatus | null {
  if (andon) return 'error';

  const taskStatuses = (plan?.plan.tasks || []).map((task) => statuses[task.name] || 'pending');
  const observedStatuses = taskStatuses.length > 0 ? taskStatuses : Object.values(statuses || {});
  if (observedStatuses.length === 0) return null;
  if (observedStatuses.some((status) => ERROR_TASK_STATUSES.has(status))) return 'error';
  if (quiescent && observedStatuses.every((status) => !ACTIVE_TASK_STATUSES.has(status))) return 'completed';
  if (observedStatuses.every((status) => SUCCESS_TASK_STATUSES.has(status))) return 'completed';
  if (observedStatuses.some((status) => ACTIVE_TASK_STATUSES.has(status))) return 'running';
  return null;
}

export function useChoreoSupervisorStatus(
  cards: RuntimeExtAppCard[] | undefined,
  fallbackStatus: ChoreoSupervisorToolStatus,
): ChoreoSupervisorToolStatus {
  const cardStatus = choreoSupervisorStatusFromCards(cards);
  const planId = choreoPlanIdFromCards(cards);
  const shouldObserveLivePlan = Boolean(
    planId && (!cardStatus || cardStatus === 'pending' || cardStatus === 'running'),
  );
  const { plan, statuses, quiescent, andon } = useChoreoPlan(shouldObserveLivePlan ? planId : null);
  const liveStatus = shouldObserveLivePlan
    ? choreoSupervisorStatusFromPlan(plan, statuses, quiescent, andon)
    : null;
  return liveStatus || cardStatus || fallbackStatus;
}
