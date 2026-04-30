import { createElement } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';

type QueryData = {
  profiles: Array<{ id: string; name: string; industry: string | null }>;
  empty_state_prompts: never[];
  active_profile_id: string;
};

const refetchSpy = vi.hoisted(() => vi.fn(async () => {
  const nextData: QueryData = {
    profiles: [{ id: 'bp-1', name: 'Better Company', industry: 'Salon' }],
    empty_state_prompts: [],
    active_profile_id: 'bp-1',
  };
  queryState.data = nextData;
  return { data: nextData };
}));

const queryState = vi.hoisted(() => ({
  data: {
    profiles: [{ id: 'bp-1', name: 'Pribodunke Hair', industry: null }],
    empty_state_prompts: [],
    active_profile_id: 'bp-1',
  } as QueryData,
  isPending: false,
  isFetching: false,
  error: null,
  refetch: refetchSpy,
}));

const useQueryMock = vi.hoisted(() => vi.fn(() => queryState));

const setRuntimeBusinessProfileIdSpy = vi.hoisted(() => vi.fn());

vi.mock('@tanstack/react-query', () => ({
  useQuery: useQueryMock,
}));

vi.mock('./auth/auth-context', () => ({
  useAuth: () => ({
    user: { id: 'user-1', email: 'user@example.com' },
    session: { access_token: 'token-1' },
  }),
}));

vi.mock('./api/client', () => ({
  setRuntimeBusinessProfileId: setRuntimeBusinessProfileIdSpy,
}));

vi.mock('./debug/load-trace', () => ({
  traceLoad: vi.fn(),
}));

vi.mock('./ops/bootstrap-cache', () => ({
  monthScopeKeyFromStorage: vi.fn(() => '2026-04'),
  writeOpsBootstrapCaches: vi.fn(),
}));

import {
  BusinessProvider,
  CAPABILITY_REFRESH_EVENT,
  OPS_DOMAIN_CONTEXT_EVENT,
  publishOpsDomainContext,
  useBusiness,
} from '@/lib/business-context';

function Probe() {
  const { activeProfile } = useBusiness();
  return createElement('div', null, activeProfile?.name || 'none');
}

describe('business context', () => {
  beforeEach(() => {
    refetchSpy.mockClear();
    useQueryMock.mockClear();
    setRuntimeBusinessProfileIdSpy.mockClear();
    queryState.data = {
      profiles: [{ id: 'bp-1', name: 'Pribodunke Hair', industry: null }],
      empty_state_prompts: [],
      active_profile_id: 'bp-1',
    } as QueryData;
    queryState.isPending = false;
    queryState.isFetching = false;
    queryState.error = null;
    const store = new Map<string, string>();
    Object.defineProperty(window, 'localStorage', {
      configurable: true,
      value: {
        getItem: (key: string) => (store.has(key) ? store.get(key)! : null),
        setItem: (key: string, value: string) => {
          store.set(key, String(value));
        },
        removeItem: (key: string) => {
          store.delete(key);
        },
        clear: () => {
          store.clear();
        },
      },
    });
  });

  it('persists the current ops domain and dispatches a continuity event', () => {
    const listener = vi.fn();
    window.addEventListener(OPS_DOMAIN_CONTEXT_EVENT, listener);

    publishOpsDomainContext('growth', { basePath: '/ops/growth' });

    expect(window.localStorage.getItem('stimulir_last_ops_workspace')).toBe('growth');
    expect(window.localStorage.getItem('stimulir_last_ops_domain')).toBe('growth');
    expect(window.localStorage.getItem('stimulir_last_ops_base')).toBe('/ops/growth');
    expect(listener).toHaveBeenCalledTimes(1);

    window.removeEventListener(OPS_DOMAIN_CONTEXT_EVENT, listener);
  });

  it('prefers the last ops workspace key over the legacy ops domain key', () => {
    window.localStorage.setItem('stimulir_last_ops_workspace', 'growth');
    window.localStorage.setItem('stimulir_last_ops_domain', 'finance');

    render(
      createElement(BusinessProvider, null, createElement(Probe))
    );

    expect(useQueryMock).toHaveBeenCalled();
    const calls = useQueryMock.mock.calls as unknown as Array<[{ queryKey?: unknown[] }]>;
    const latestQueryConfig = calls.at(-1)?.[0];
    expect(latestQueryConfig?.queryKey?.[2]).toBe('growth');
  });

  it('refreshes active profile data when capability refresh targets business_profiles', async () => {
    render(
      createElement(BusinessProvider, null, createElement(Probe))
    );

    await waitFor(() => {
      expect(screen.getByText('Pribodunke Hair')).toBeTruthy();
    });

    window.dispatchEvent(
      new CustomEvent(CAPABILITY_REFRESH_EVENT, {
        detail: { targets: ['business_profiles', 'setup'] },
      })
    );

    await waitFor(() => {
      expect(refetchSpy).toHaveBeenCalledTimes(1);
    });

    await waitFor(() => {
      expect(screen.getByText('Better Company')).toBeTruthy();
    });
  });

  it('does not restore cached profile rows from localStorage before bootstrap returns', async () => {
    (queryState as { data: unknown }).data = null;
    queryState.isPending = true;
    queryState.isFetching = true;

    window.localStorage.setItem(
      'stimulir:business_context:v1:user-1:finance',
      JSON.stringify({
        ts: Date.now(),
        opsDomain: 'finance',
        profiles: [{ id: 'bp-cached', name: 'Cached Company', industry: 'Cached' }],
        activeProfileId: 'bp-cached',
      })
    );

    render(
      createElement(BusinessProvider, null, createElement(Probe))
    );

    expect(screen.getByText('none')).toBeTruthy();
    expect(setRuntimeBusinessProfileIdSpy).not.toHaveBeenCalledWith('bp-cached');
  });
});
