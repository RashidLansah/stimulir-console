import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { TaskDetailPanel } from '@/components/tasks/TaskDetailPanel';
import { LiveSessionModal } from '@/components/tasks/LiveSessionModal';
import type { Task } from '@/components/tasks/TaskCard';

vi.mock('@/lib/auth/auth-context', () => ({
  useAuth: () => ({ session: { access_token: 'token' } }),
}));

function makeTask(overrides: Partial<Task> = {}): Task {
  return {
    id: 'task-1',
    type: 'bookkeeping',
    summary: 'Reconcile transaction',
    confidence: 40,
    status: 'needs_human',
    createdAt: '2026-02-10T00:00:00Z',
    extractedData: {},
    ...overrides,
  };
}

describe('Auth state takeover UI', () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    vi.stubGlobal('fetch', fetchMock as any);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.clearAllMocks();
  });

  it('TaskDetailPanel renders auth state and blocked reason', async () => {
    fetchMock.mockResolvedValueOnce({
      ok: true,
      json: async () => ({
        timeline: [],
        auth_state: 'unauthenticated',
        reauth_handoff_required: true,
        blocked_reason: 'login_wall',
        context_quality_score: 55,
        browser_context_request_id: 'req-1',
      }),
    });

    render(<TaskDetailPanel task={makeTask()} onClose={() => {}} />);

    await waitFor(() => {
      expect(screen.getByText(/Auth State/i)).toBeTruthy();
      expect(screen.getByText(/unauthenticated/i)).toBeTruthy();
      expect(screen.getByText(/blocked: login_wall/i)).toBeTruthy();
    });
  });

  it('LiveSessionModal shows takeover CTA when reauth is required', async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => ({
        task_id: 'task-1',
        task_type: 'bookkeeping',
        summary: 'Reconcile transaction',
        status: 'needs_human',
        confidence_score: 0.4,
        is_executing: false,
        attempt_count: 1,
        timeline: [],
        reauth_handoff_required: true,
        blocked_reason: 'login_wall',
        auth_state: 'unauthenticated',
        browser_context_request_id: 'req-1',
      }),
    });

    render(
      <LiveSessionModal
        isOpen
        onClose={() => {}}
        task={makeTask({ status: 'leased' })}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/Re-authentication required/i)).toBeTruthy();
      expect(screen.getByRole('button', { name: /Start Takeover/i })).toBeTruthy();
      expect(screen.getByRole('button', { name: /Resume Automation/i })).toBeTruthy();
    });
  });
});
