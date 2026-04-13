import { QueryClient } from '@tanstack/react-query';
import { createSyncStoragePersister } from '@tanstack/query-sync-storage-persister';

const LEGACY_QUERY_CACHE_KEYS = ['stimulir:rq-cache:v2'];
export const QUERY_CACHE_KEY = 'stimulir:rq-cache:v3';
const QUERY_CACHE_MAX_AGE_MS = 15 * 60 * 1000;

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      gcTime: 20 * 60 * 1000,
      retry: 1,
      refetchOnWindowFocus: false,
      refetchOnReconnect: true,
    },
  },
});

export const queryPersister = typeof window !== 'undefined'
  ? (() => {
      try {
        for (const key of LEGACY_QUERY_CACHE_KEYS) {
          window.localStorage.removeItem(key);
        }
        return createSyncStoragePersister({
          key: QUERY_CACHE_KEY,
          storage: window.localStorage,
          throttleTime: 1_000,
        });
      } catch {
        return undefined;
      }
    })()
  : undefined;

export const queryPersistOptions = {
  maxAge: QUERY_CACHE_MAX_AGE_MS,
  dehydrateOptions: {
    // Business profile/workflow flags must come from the live backend response, not persisted local cache.
    shouldDehydrateQuery: () => false,
  },
};

export function clearPersistedQueryCache(): void {
  if (typeof window === 'undefined') return;
  try {
    window.localStorage.removeItem(QUERY_CACHE_KEY);
    for (const key of LEGACY_QUERY_CACHE_KEYS) {
      window.localStorage.removeItem(key);
    }
  } catch {
    // ignore
  }
}
