import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ChoreoOrchestrateLane } from '@/components/tasks/ChoreoOrchestrateLane';

const refreshSpy = vi.hoisted(() => vi.fn());
const purgeSpy = vi.hoisted(() => vi.fn());
const mockUseChoreoPlans = vi.hoisted(() => vi.fn());
const mockUseChoreoPlan = vi.hoisted(() => vi.fn());

vi.mock('@/lib/api/choreo-orchestrate', () => ({
  default: {
    purge: purgeSpy,
  },
}));

vi.mock('@/lib/hooks/useChoreoPlans', () => ({
  useChoreoPlans: (options: unknown) => mockUseChoreoPlans(options),
}));

vi.mock('@/lib/hooks/useChoreoPlan', () => ({
  useChoreoPlan: (planId: string | null | undefined) => mockUseChoreoPlan(planId),
}));

const planListItem = {
  plan_id: 'plan-1',
  session_id: 'chat-1',
  root_slug: 'engineering-code-runtime',
  summary: 'Engineering code-runtime task for Use the coding agent',
  statuses: {
    'prepare-runtime': 'success',
    'implement-with-pi': 'error',
    'collect-implementation': 'blocked',
    'verify-work': 'blocked',
    'sync-back': 'blocked',
  },
  andon: false,
  created_at: '2026-05-11T12:00:00Z',
  updated_at: '2026-05-11T12:05:00Z',
  is_active: true,
};

const planResponse = {
  plan_id: 'plan-1',
  session_id: 'chat-1',
  root_slug: 'engineering-code-runtime',
  goal: 'Use the coding agent',
  summary: 'Engineering code-runtime task for Use the coding agent',
  andon: false,
  statuses: planListItem.statuses,
  handoffs: [],
  plan: {
    session_id: 'chat-1',
    business_profile_id: 'bp-1',
    root_slug: 'engineering-code-runtime',
    goal: 'Use the coding agent',
    summary: 'Engineering code-runtime task for Use the coding agent',
    tasks: [
      {
        name: 'prepare-runtime',
        type: 'worker',
        scoped_goal: 'Prepare runtime',
        depends_on: [],
        acceptance: [],
        args: {},
        max_attempts: 1,
        timeout_seconds: 60,
      },
      {
        name: 'implement-with-pi',
        type: 'worker',
        scoped_goal: 'Implement with Pi',
        depends_on: ['prepare-runtime'],
        acceptance: [],
        args: {},
        max_attempts: 1,
        timeout_seconds: 60,
      },
      {
        name: 'collect-implementation',
        type: 'verifier',
        scoped_goal: 'Collect implementation',
        depends_on: ['implement-with-pi'],
        acceptance: [],
        verifies: 'implement-with-pi',
        args: {},
        max_attempts: 1,
        timeout_seconds: 60,
      },
      {
        name: 'verify-work',
        type: 'verifier',
        scoped_goal: 'Verify work',
        depends_on: ['collect-implementation'],
        acceptance: [],
        verifies: 'collect-implementation',
        args: {},
        max_attempts: 1,
        timeout_seconds: 60,
      },
      {
        name: 'sync-back',
        type: 'verifier',
        scoped_goal: 'Sync back',
        depends_on: ['verify-work'],
        acceptance: [],
        verifies: 'verify-work',
        args: {},
        max_attempts: 1,
        timeout_seconds: 60,
      },
    ],
  },
};

describe('ChoreoOrchestrateLane', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  beforeEach(() => {
    refreshSpy.mockReset();
    refreshSpy.mockResolvedValue(undefined);
    purgeSpy.mockReset();
    purgeSpy.mockResolvedValue({ plan_id: 'plan-1', purged: true, stopped: true });
    mockUseChoreoPlans.mockReset();
    mockUseChoreoPlans.mockReturnValue({
      plans: [planListItem],
      activeCount: 1,
      totalCount: 1,
      limit: 8,
      offset: 0,
      hasNext: false,
      hasActivePlans: true,
      loading: false,
      error: null,
      refresh: refreshSpy,
    });
    mockUseChoreoPlan.mockReset();
    mockUseChoreoPlan.mockReturnValue({
      plan: planResponse,
      handoffsByTask: {},
      statuses: planListItem.statuses,
      quiescent: false,
      andon: false,
      lastEvent: null,
      loading: false,
      error: null,
      refresh: vi.fn(),
    });
  });

  it('purges an expanded Choreo run directly and refreshes the lane', async () => {
    const confirmSpy = vi.spyOn(window, 'confirm');
    render(<ChoreoOrchestrateLane />);

    fireEvent.click(screen.getByText('Engineering code-runtime task for Use the coding agent'));
    fireEvent.click(screen.getByText('Stop & purge'));

    await waitFor(() => {
      expect(purgeSpy).toHaveBeenCalledWith('plan-1');
    });
    expect(confirmSpy).not.toHaveBeenCalled();
    expect(refreshSpy).toHaveBeenCalledOnce();
  });

  it('requests the next Choreo page when pagination advances', async () => {
    mockUseChoreoPlans.mockReturnValue({
      plans: [planListItem],
      activeCount: 2,
      totalCount: 9,
      limit: 8,
      offset: 0,
      hasNext: true,
      hasActivePlans: true,
      loading: false,
      error: null,
      refresh: refreshSpy,
    });

    render(<ChoreoOrchestrateLane />);

    expect(screen.getByText('1-1 of 9')).toBeTruthy();
    fireEvent.click(screen.getByText('Next'));

    await waitFor(() => {
      expect(mockUseChoreoPlans).toHaveBeenLastCalledWith({
        limit: 8,
        offset: 8,
        pollMs: 5000,
      });
    });
  });
});
