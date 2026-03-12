import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { TaskValidationChatBar } from './TaskValidationChatBar';
import type { Task } from './TaskCard';
import { ToastProvider } from '@/components/ui/toaster';

vi.mock('@/lib/business-context', () => ({
  useBusiness: () => ({
    activeProfile: null,
    profiles: [],
    loading: false,
    setActiveProfile: vi.fn(),
    refreshProfiles: vi.fn(),
  }),
}));

function makeTask(overrides: Partial<Task> = {}): Task {
  return {
    id: 'task-1',
    type: 'invoice',
    summary: 'Review invoice',
    confidence: 80,
    status: 'pending',
    createdAt: '2026-03-01T10:00:00.000Z',
    ...overrides,
  };
}

function renderChatBar(inputTask?: Task | null) {
  const task = inputTask ?? makeTask();
  const onApprove = vi.fn();
  const onReject = vi.fn();
  const onSkip = vi.fn();
  const onContext = vi.fn();
  const onAsk = vi.fn();
  const onError = vi.fn();

  render(
    <ToastProvider>
      <TaskValidationChatBar
        opsDomain="finance"
        viewMode="swipe"
        currentTask={task}
        selectedTask={task}
        visibleTasks={task ? [task] : []}
        laneCounts={{
          pending: 1,
          needs_context: 0,
          approved: 0,
          rejected: 0,
          leased: 0,
          failed: 0,
        }}
        onApprove={onApprove}
        onReject={onReject}
        onSkip={onSkip}
        onContext={onContext}
        onAsk={onAsk}
        onError={onError}
      />
    </ToastProvider>
  );
}

describe('TaskValidationChatBar tools drawer', () => {
  it('appends selected tool mention when input is empty', () => {
    renderChatBar();

    fireEvent.click(screen.getByRole('button', { name: 'Open tools' }));
    fireEvent.click(screen.getByRole('button', { name: /Developer Worker/i }));

    const input = screen.getByPlaceholderText(
      'Ask about active task, or type approve/reject/skip/context...'
    ) as HTMLTextAreaElement;
    expect(input.value).toBe('@developer ');
  });

  it('appends selected tool mention to existing text', () => {
    renderChatBar();

    const input = screen.getByPlaceholderText(
      'Ask about active task, or type approve/reject/skip/context...'
    ) as HTMLTextAreaElement;
    fireEvent.change(input, { target: { value: 'Please check this task' } });

    fireEvent.click(screen.getByRole('button', { name: 'Open tools' }));
    fireEvent.click(screen.getByRole('button', { name: /Notion/i }));

    expect(input.value).toBe('Please check this task @notion ');
  });

  it('inserts highlighted tool when pressing enter in tools drawer', () => {
    renderChatBar();

    const input = screen.getByPlaceholderText(
      'Ask about active task, or type approve/reject/skip/context...'
    ) as HTMLTextAreaElement;

    fireEvent.click(screen.getByRole('button', { name: 'Open tools' }));
    fireEvent.keyDown(input, { key: 'ArrowDown' });
    fireEvent.keyDown(input, { key: 'Enter' });

    expect(input.value).toBe('@notion ');
  });
});
