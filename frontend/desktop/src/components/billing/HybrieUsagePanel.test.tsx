import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { HybrieUsagePanel } from './HybrieUsagePanel';
import apiClient from '@/lib/api/client';
import type { HybrieSnapshot } from '@/lib/api/billing';

vi.mock('@/lib/api/client', () => ({
  default: {
    get: vi.fn(),
    put: vi.fn(),
    post: vi.fn(),
    delete: vi.fn(),
  },
  getRuntimeBusinessProfileId: vi.fn(() => null),
}));

vi.mock('@/components/ext-apps/engineering-compute', () => ({
  DeploymentModesOverview: () => <div data-testid="deployment-modes-overview" />,
}));

const mockAddToast = vi.fn();
vi.mock('@/components/ui/toaster', () => ({
  useToast: () => ({
    addToast: mockAddToast,
    toasts: [],
    removeToast: vi.fn(),
  }),
}));

let mockActiveProfile: { id: string; name: string } | null = null;
vi.mock('@/lib/business-context', () => ({
  useBusiness: () => ({ activeProfile: mockActiveProfile }),
}));

const mockApiPost = vi.mocked(apiClient.post);

function buildSnapshot(overrides: Partial<HybrieSnapshot> = {}): HybrieSnapshot {
  return {
    customer_id: 'cust_abc123',
    period_start: '2026-05-01',
    period_end: '2026-05-31',
    mtd: {
      input_tokens: 1000,
      output_tokens: 500,
      cached_tokens: 0,
      voice_minutes: 0,
      cost_pence: 1234,
      cost_gbp: 12.34,
      requests: 42,
      by_mode: [],
      by_provider: [],
      // P1 fields — added once the snapshot endpoint started emitting
      // daily breakdown + adapter coverage. Default to empty / zeroed so
      // the existing tests don't have to opt in.
      daily: [],
      adapter_coverage: {
        total_mi_requests: 0,
        small_pct: 0,
        mid_pct: 0,
        large_pct: 0,
        vision_pct: 0,
        dominant_tier: null,
      },
    },
    license: null,
    autumn_events: [],
    unmetered_event_count: 0,
    ...overrides,
  };
}

describe('HybrieUsagePanel — Manage billing button', () => {
  beforeEach(() => {
    mockApiPost.mockReset();
    mockAddToast.mockClear();
    mockActiveProfile = { id: 'profile-active-1', name: 'Acme Co' };
    Object.defineProperty(window, 'location', {
      configurable: true,
      value: { href: 'https://console.stimulir.test/billing' },
    });
  });

  it('opens the Autumn portal URL in a new tab when clicked', async () => {
    mockApiPost.mockResolvedValue({
      data: { customer_id: 'cust_abc123', url: 'https://portal.example/cust_abc123' },
    });
    const openSpy = vi.fn();
    vi.stubGlobal('open', openSpy);

    render(<HybrieUsagePanel snapshot={buildSnapshot()} loading={false} />);

    const button = screen.getByRole('button', { name: 'Manage billing' });
    expect(button).toBeTruthy();

    fireEvent.click(button);

    await waitFor(() => {
      expect(mockApiPost).toHaveBeenCalledTimes(1);
    });

    expect(mockApiPost).toHaveBeenCalledWith('/api/v1/billing/portal', {
      business_profile_id: 'profile-active-1',
      return_url: 'https://console.stimulir.test/billing',
    });

    await waitFor(() => {
      expect(openSpy).toHaveBeenCalledWith(
        'https://portal.example/cust_abc123',
        '_blank',
        'noopener,noreferrer',
      );
    });

    vi.unstubAllGlobals();
  });

  it('shows a loading state while the portal request is in-flight', async () => {
    let resolveRequest: (value: { data: { customer_id: string; url: string } }) => void = () => {
      throw new Error('portal request resolver was not initialized');
    };
    mockApiPost.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveRequest = resolve;
        }),
    );
    vi.stubGlobal('open', vi.fn());

    render(<HybrieUsagePanel snapshot={buildSnapshot()} loading={false} />);

    const button = screen.getByRole('button', { name: 'Manage billing' });
    fireEvent.click(button);

    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Manage billing' })).toHaveProperty('disabled', true);
    });
    expect(screen.getByText('Opening…')).toBeTruthy();

    resolveRequest({ data: { customer_id: 'cust_x', url: 'https://portal.example/cust_x' } });

    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Manage billing' })).toHaveProperty('disabled', false);
    });
    expect(screen.queryByText('Opening…')).toBeNull();

    vi.unstubAllGlobals();
  });

  it('surfaces a toast error and does not navigate when the portal request fails', async () => {
    mockApiPost.mockRejectedValue({
      isAxiosError: true,
      message: 'Network Error',
      response: {
        status: 502,
        data: { detail: 'Billing portal unavailable.' },
      },
    });
    const openSpy = vi.fn();
    vi.stubGlobal('open', openSpy);

    render(<HybrieUsagePanel snapshot={buildSnapshot()} loading={false} />);

    fireEvent.click(screen.getByRole('button', { name: 'Manage billing' }));

    await waitFor(() => {
      expect(mockAddToast).toHaveBeenCalledTimes(1);
    });
    const [message, type] = mockAddToast.mock.calls[0];
    expect(String(message)).toContain('Could not open billing portal');
    expect(String(message)).toContain('Billing portal unavailable.');
    expect(type).toBe('error');
    expect(openSpy).not.toHaveBeenCalled();

    vi.unstubAllGlobals();
  });

  it('omits business_profile_id from the portal payload when no profile is active', async () => {
    mockActiveProfile = null;
    mockApiPost.mockResolvedValue({
      data: { customer_id: 'cust_abc123', url: 'https://portal.example/anon' },
    });
    vi.stubGlobal('open', vi.fn());

    render(<HybrieUsagePanel snapshot={buildSnapshot()} loading={false} />);

    fireEvent.click(screen.getByRole('button', { name: 'Manage billing' }));

    await waitFor(() => {
      expect(mockApiPost).toHaveBeenCalledTimes(1);
    });
    expect(mockApiPost).toHaveBeenCalledWith('/api/v1/billing/portal', {
      business_profile_id: undefined,
      return_url: 'https://console.stimulir.test/billing',
    });

    vi.unstubAllGlobals();
  });
});
