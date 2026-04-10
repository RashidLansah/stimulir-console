import { beforeEach, describe, expect, it, vi } from 'vitest';

const removeQueriesSpy = vi.hoisted(() => vi.fn());
const clearPersistedQueryCacheSpy = vi.hoisted(() => vi.fn());

vi.mock('@/lib/query/client', () => ({
  queryClient: {
    removeQueries: removeQueriesSpy,
  },
  clearPersistedQueryCache: clearPersistedQueryCacheSpy,
}));

import {
  ACTIVE_PROFILE_STORAGE_KEY,
  clearImpersonationSession,
  IMPERSONATION_STORAGE_KEY,
  setImpersonationSession,
} from './impersonation';

describe('impersonation storage helpers', () => {
  beforeEach(() => {
    removeQueriesSpy.mockClear();
    clearPersistedQueryCacheSpy.mockClear();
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
        key: (index: number) => Array.from(store.keys())[index] ?? null,
        get length() {
          return store.size;
        },
        clear: () => {
          store.clear();
        },
      },
    });
  });

  it('clears business-context caches and query caches when impersonation starts and stops', () => {
    window.localStorage.setItem('stimulir:business_context:v1:admin-1:finance', '{"profiles":[]}');
    window.localStorage.setItem('stimulir:business_context:v1:admin-1:growth', '{"profiles":[]}');
    window.localStorage.setItem('stimulir:business_context:v1:member-1:finance', '{"profiles":[]}');
    window.localStorage.setItem(ACTIVE_PROFILE_STORAGE_KEY, 'bp-admin');

    setImpersonationSession({
      adminUserId: 'admin-1',
      userId: 'member-1',
      email: 'member@example.com',
      fullName: null,
      startedAt: '2026-04-10T08:00:00Z',
      previousProfileId: 'bp-admin',
    });

    expect(window.localStorage.getItem('stimulir:business_context:v1:admin-1:finance')).toBeNull();
    expect(window.localStorage.getItem('stimulir:business_context:v1:admin-1:growth')).toBeNull();
    expect(window.localStorage.getItem('stimulir:business_context:v1:member-1:finance')).toBeNull();
    expect(window.localStorage.getItem(IMPERSONATION_STORAGE_KEY)).toContain('member@example.com');
    expect(removeQueriesSpy).toHaveBeenCalledWith({ queryKey: ['ops-bootstrap'] });
    expect(clearPersistedQueryCacheSpy).toHaveBeenCalledTimes(1);

    window.localStorage.setItem('stimulir:business_context:v1:admin-1:engineering', '{"profiles":[]}');
    window.localStorage.setItem(ACTIVE_PROFILE_STORAGE_KEY, 'bp-member');

    clearImpersonationSession({ restoreProfile: true });

    expect(window.localStorage.getItem(IMPERSONATION_STORAGE_KEY)).toBeNull();
    expect(window.localStorage.getItem(ACTIVE_PROFILE_STORAGE_KEY)).toBe('bp-admin');
    expect(window.localStorage.getItem('stimulir:business_context:v1:admin-1:engineering')).toBeNull();
    expect(removeQueriesSpy).toHaveBeenCalledTimes(2);
    expect(clearPersistedQueryCacheSpy).toHaveBeenCalledTimes(2);
  });
});
