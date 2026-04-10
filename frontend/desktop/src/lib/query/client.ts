import { QueryClient } from '@tanstack/react-query';
import { createSyncStoragePersister } from '@tanstack/query-sync-storage-persister';

export const QUERY_CACHE_KEY = 'stimulir:rq-cache:v2';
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
    shouldDehydrateQuery: (query: { queryKey?: readonly unknown[]; state?: { status?: string } }) => {
      const key = query.queryKey?.[0];
      const status = query.state?.status;
      return key === 'ops-bootstrap' && status === 'success';
    },
  },
};

export function clearPersistedQueryCache(): void {
  if (typeof window === 'undefined') return;
  try {
    window.localStorage.removeItem(QUERY_CACHE_KEY);
  } catch {
    // ignore
  }
}
