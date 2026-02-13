import type { Task } from '@/components/tasks/TaskCard';

const CONTEXT_PACK_PREFIX = 'stimulir_context_pack_';

export type ThreadTypeTag = 'task_thread' | 'month_workspace';

export interface ContextTaskAttachment {
  id: string;
  summary: string;
  status: Task['status'];
  type: Task['type'];
  amount?: number;
  currency?: string;
  confidence?: number | null;
  tags?: string[];
}

export interface ContextPack {
  domain: 'finance_ops' | 'engineering_ops' | 'growth_ops';
  threadType: ThreadTypeTag;
  operationType: 'month_end_close' | 'reporting' | 'forecasting' | 'board_updates' | string;
  mode: 'swipe' | 'list' | 'kanban';
  monthKey: string;
  taskId?: string;
  taskCount: number;
  tasks: ContextTaskAttachment[];
  seed?: string;
}

export function buildContextPack(params: {
  mode: 'swipe' | 'list' | 'kanban';
  monthKey: string;
  taskId?: string;
  tasks: Task[];
  seed?: string;
  domain?: 'finance_ops' | 'engineering_ops' | 'growth_ops';
}): ContextPack {
  const tasks = params.tasks.map((task) => ({
    id: task.id,
    summary: task.summary,
    status: task.status,
    type: task.type,
    amount: task.amount,
    currency: task.currency,
    confidence: task.confidence,
    tags: task.tags,
  }));

  const threadType: ThreadTypeTag = params.mode === 'swipe' && params.taskId
    ? 'task_thread'
    : 'month_workspace';

  const operationType =
    params.domain === 'engineering_ops'
      ? (params.mode === 'kanban' ? 'engineering_delivery' : 'engineering_review')
      : params.domain === 'growth_ops'
      ? (params.mode === 'kanban' ? 'growth_ops' : 'growth_ops')
      : (params.mode === 'kanban' ? 'month_end_close' : 'reporting');

  return {
    domain: params.domain || 'finance_ops',
    threadType,
    operationType,
    mode: params.mode,
    monthKey: params.monthKey,
    taskId: params.taskId,
    taskCount: tasks.length > 0 ? tasks.length : (params.taskId ? 1 : 0),
    tasks,
    seed: params.seed,
  };
}

export function saveContextPack(pack: ContextPack): string {
  const id = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  sessionStorage.setItem(`${CONTEXT_PACK_PREFIX}${id}`, JSON.stringify(pack));
  return id;
}

export function readContextPack(ref: string): ContextPack | null {
  const raw = sessionStorage.getItem(`${CONTEXT_PACK_PREFIX}${ref}`);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as ContextPack;
  } catch {
    return null;
  }
}
