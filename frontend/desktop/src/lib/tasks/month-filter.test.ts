import { describe, expect, it } from 'vitest';
import { applyMonthScopeToTasks, filterTasksByMonth } from './month-filter';
import type { Task } from '@/components/tasks/TaskCard';

describe('filterTasksByMonth', () => {
  it('keeps only tasks in selected month/year', () => {
    const tasks: Task[] = [
      { id: '1', type: 'invoice', summary: 'A', confidence: 80, status: 'pending', createdAt: '2026-02-10T12:00:00Z' },
      { id: '2', type: 'invoice', summary: 'B', confidence: 80, status: 'pending', createdAt: '2026-01-10T12:00:00Z' },
      { id: '3', type: 'invoice', summary: 'C', confidence: 80, status: 'pending', createdAt: '2025-02-10T12:00:00Z' },
    ];

    const result = filterTasksByMonth(tasks, { year: 2026, month: 2 });
    expect(result).toHaveLength(1);
    expect(result[0].id).toBe('1');
  });

  it('drops invalid dates', () => {
    const tasks: Task[] = [
      { id: '1', type: 'invoice', summary: 'A', confidence: 80, status: 'pending', createdAt: 'invalid-date' },
    ];
    const result = filterTasksByMonth(tasks, { year: 2026, month: 2 });
    expect(result).toHaveLength(0);
  });

  it('returns empty list when selected month has no matches', () => {
    const tasks: Task[] = [
      { id: '1', type: 'invoice', summary: 'A', confidence: 80, status: 'pending', createdAt: '2024-01-10T12:00:00Z' },
      { id: '2', type: 'invoice', summary: 'B', confidence: 80, status: 'pending', createdAt: '2024-01-11T12:00:00Z' },
    ];
    const result = filterTasksByMonth(tasks, { year: 2026, month: 2 });
    expect(result).toHaveLength(0);
  });

  it('applies month scope to growth tasks', () => {
    const tasks: Task[] = [
      { id: '1', type: 'growth_lead', summary: 'March lead', confidence: 80, status: 'pending', createdAt: '2026-03-10T12:00:00Z' },
      { id: '2', type: 'growth_signal', summary: 'January signal', confidence: 80, status: 'pending', createdAt: '2026-01-10T12:00:00Z' },
    ];

    const result = applyMonthScopeToTasks(tasks, { year: 2026, month: 3 }, 'growth');
    expect(result).toHaveLength(1);
    expect(result[0].id).toBe('1');
  });

  it('applies month scope to engineering tasks', () => {
    const tasks: Task[] = [
      { id: '1', type: 'developer_task', summary: 'Current sprint', confidence: 80, status: 'pending', createdAt: '2026-03-10T12:00:00Z' },
      { id: '2', type: 'developer_task', summary: 'Old sprint', confidence: 80, status: 'pending', createdAt: '2026-01-10T12:00:00Z' },
    ];

    const result = applyMonthScopeToTasks(tasks, { year: 2026, month: 3 }, 'engineering');
    expect(result).toHaveLength(1);
    expect(result[0].id).toBe('1');
  });
});
