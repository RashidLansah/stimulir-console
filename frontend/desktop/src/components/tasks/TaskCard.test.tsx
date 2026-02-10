import { describe, expect, it, vi } from 'vitest';
import { render } from '@testing-library/react';
import { TaskCard, type Task } from './TaskCard';

vi.mock('./LiveSessionModal', () => ({
  LiveSessionModal: () => null,
}));

vi.mock('./ExecutorBadge', () => ({
  ExecutorBadge: () => null,
}));

function makeTask(overrides: Partial<Task> = {}): Task {
  return {
    id: 'task-1',
    type: 'reconciliation',
    summary: 'Bank statement mismatch',
    confidence: 45,
    status: 'pending',
    createdAt: '2026-02-10T00:00:00Z',
    ...overrides,
  };
}

describe('TaskCard responsiveness data fallbacks', () => {
  it('renders placeholder fields when extractedData is empty object', () => {
    const view = render(<TaskCard task={makeTask({ extractedData: {} })} showDeleteButton={false} />);
    expect(view.getByText('Vendor')).toBeTruthy();
    expect(view.getAllByText('Not available').length).toBeGreaterThanOrEqual(2);
    expect(view.getByText('No extracted context')).toBeTruthy();
  });

  it('renders amount as N/A when amount is missing', () => {
    const view = render(<TaskCard task={makeTask({ amount: undefined })} showDeleteButton={false} />);
    expect(view.getByText('Amount')).toBeTruthy();
    expect(view.getByText('N/A')).toBeTruthy();
  });

  it('keeps provided extracted values and falls back for missing ones', () => {
    const view = render(
      <TaskCard
        task={
          makeTask({
            extractedData: {
              vendor: 'Acme Ltd',
              description: 'Manual reconciliation needed',
            },
          })
        }
        showDeleteButton={false}
      />
    );

    expect(view.getByText('Acme Ltd')).toBeTruthy();
    expect(view.getByText('Manual reconciliation needed')).toBeTruthy();
    expect(view.getByText('Category')).toBeTruthy();
    expect(view.getAllByText('Not available').length).toBeGreaterThanOrEqual(1);
  });
});
