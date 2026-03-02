import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

import { LiveSessionModal } from './LiveSessionModal';
import type { Task } from './TaskCard';

vi.mock('@/lib/auth/auth-context', () => ({
  useAuth: () => ({ session: { access_token: 'test-token' } }),
}));

function makeTask(overrides: Partial<Task> = {}): Task {
  return {
    id: 'task-live-1234',
    type: 'reconciliation',
    summary: '[Auto-matched] Review: Supabase - GBP 18.56',
    confidence: 75,
    status: 'needs_context',
    createdAt: '2026-02-12T00:00:00Z',
    executionMode: 'browser',
    extractedData: {},
    ...overrides,
  };
}

describe('LiveSessionModal takeover state', () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    vi.stubGlobal('fetch', fetchMock);
    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => ({
        task_id: 'task-live-1234',
        task_type: 'reconciliation',
        summary: '[Auto-matched] Review: Supabase - GBP 18.56',
        status: 'needs_context',
        execution_mode: 'browser',
        confidence_score: 75,
        is_executing: false,
        leased_at: null,
        leased_by: null,
        attempt_count: 1,
        timeline: [],
        customer_flow_steps: [
          {
            step_number: 1,
            label: 'Research started',
            outcome: 'complete',
            timestamp: '2026-02-12T00:00:00Z',
            details: {},
          },
        ],
        auth_state: 'unauthenticated',
        reauth_handoff_required: true,
        blocked_reason: 'login_wall',
        auth_policy: 'session_only',
        auth_profile_state: 'blocked',
        browser_context_request_id: 'ctx-request-1',
      }),
    } as any);
  });

  afterEach(() => {
    fetchMock.mockReset();
    vi.unstubAllGlobals();
  });

  it('shows takeover CTA when reauth handoff is required', async () => {
    render(
      <LiveSessionModal
        isOpen
        onClose={() => {}}
        task={makeTask()}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/Session refresh required/i)).toBeTruthy();
    });

    expect(screen.getByRole('button', { name: 'Start Takeover' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Resume Automation' })).toBeTruthy();
  });

  it('closes from close button and backdrop', async () => {
    const onClose = vi.fn();
    render(
      <LiveSessionModal
        isOpen
        onClose={onClose}
        task={makeTask()}
      />
    );

    const closeButton = await screen.findByRole('button', { name: /close live session modal/i });
    fireEvent.pointerDown(closeButton);
    expect(onClose).toHaveBeenCalled();

    const backdrop = screen.getByTestId('live-session-backdrop');
    fireEvent.click(backdrop);
    expect(onClose).toHaveBeenCalledTimes(2);

    fireEvent.pointerDown(backdrop);
    expect(onClose).toHaveBeenCalledTimes(3);
  });
});
