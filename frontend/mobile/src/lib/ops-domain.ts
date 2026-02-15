import type { Task } from '../types/api';

export type OpsDomain = 'finance' | 'engineering' | 'growth';

function toTagSet(tags: unknown): Set<string> {
  const list = Array.isArray(tags) ? tags : [];
  return new Set(list.map((t) => String(t).toLowerCase().trim()));
}

function getRawDomain(task: Task): string {
  const extracted = (task.extracted_data || {}) as Record<string, any>;
  return String(extracted.ops_domain ?? extracted.operation_domain ?? extracted.domain ?? '')
    .toLowerCase()
    .trim();
}

export function isEngineeringTask(task: Task): boolean {
  const rawDomain = getRawDomain(task);
  const tagSet = toTagSet(task.tags);
  const taskType = String(task.task_type || '').toLowerCase().trim();

  if (rawDomain === 'engineering_ops' || rawDomain === 'engineering') return true;
  if (tagSet.has('engineering_ops') || tagSet.has('engineering')) return true;
  if (taskType === 'developer_task' || taskType.startsWith('engineering_')) return true;
  return false;
}

export function isGrowthTask(task: Task): boolean {
  const rawDomain = getRawDomain(task);
  const tagSet = toTagSet(task.tags);
  const taskType = String(task.task_type || '').toLowerCase().trim();

  if (rawDomain === 'growth_ops' || rawDomain === 'growth') return true;
  if (tagSet.has('growth_ops') || tagSet.has('growth')) return true;
  if (taskType === 'growth_task' || taskType.startsWith('growth_')) return true;
  return false;
}

export function matchesOpsDomain(task: Task, opsDomain: OpsDomain): boolean {
  if (opsDomain === 'engineering') return isEngineeringTask(task);
  if (opsDomain === 'growth') return isGrowthTask(task);
  return !isEngineeringTask(task) && !isGrowthTask(task);
}
