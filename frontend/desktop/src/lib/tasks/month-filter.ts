import type { Task } from '@/components/tasks/TaskCard';

export interface MonthScope {
  year: number;
  month: number;
}

export type TaskMonthScopedDomain = 'finance' | 'engineering' | 'growth';

export function filterTasksByMonth(tasks: Task[], scope: MonthScope): Task[] {
  return tasks.filter((task) => {
    const date = new Date(task.createdAt);
    if (Number.isNaN(date.getTime())) return false;
    return date.getFullYear() === scope.year && date.getMonth() + 1 === scope.month;
  });
}

export function applyMonthScopeToTasks(
  tasks: Task[],
  scope: MonthScope,
  opsDomain: TaskMonthScopedDomain
): Task[] {
  return opsDomain === 'finance' || opsDomain === 'growth'
    ? filterTasksByMonth(tasks, scope)
    : tasks;
}
