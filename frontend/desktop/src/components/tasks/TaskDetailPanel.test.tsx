import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';

import { TaskDetailPanel } from './TaskDetailPanel';
import type { Task } from './TaskCard';

vi.mock('@/lib/auth/auth-context', () => ({
  useAuth: () => ({ session: null }),
}));

function makeTask(overrides: Partial<Task> = {}): Task {
  return {
    id: 'task-1234-5678',
    type: 'reconciliation',
    summary: 'Review: Supabase - GBP 18.56',
    confidence: 82,
    status: 'approved',
    createdAt: '2026-02-11T01:20:00Z',
    extractedData: {},
    ...overrides,
  };
}

describe('TaskDetailPanel bookkeeper finalized actions', () => {
  it('hides review actions for approved tasks auto-finalized by bookkeeper', () => {
    render(
      <TaskDetailPanel
        task={makeTask({
          status: 'approved',
          extractedData: { bookkeeper_success: true },
        })}
        onClose={() => {}}
        onStatusChange={vi.fn()}
      />
    );

    expect(screen.getByText('Finalized (JSON)')).toBeTruthy();
    expect(screen.queryByText('Actions')).toBeNull();
    expect(screen.queryByText('Re-queue for Review')).toBeNull();
  });

  it('keeps review actions for approved tasks not finalized by bookkeeper', () => {
    render(
      <TaskDetailPanel
        task={makeTask({
          status: 'approved',
          extractedData: {},
        })}
        onClose={() => {}}
        onStatusChange={vi.fn()}
      />
    );

    expect(screen.queryByText('Finalized (JSON)')).toBeNull();
    expect(screen.queryByText('Finalized (Evidence)')).toBeNull();
    expect(screen.getByText('Actions')).toBeTruthy();
    expect(screen.getByText('Re-queue for Review')).toBeTruthy();
  });
});
