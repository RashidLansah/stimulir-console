import { QueryClient } from '@tanstack/react-query';
import { persistQueryClient } from '@tanstack/react-query-persist-client';
import { createSyncStoragePersister } from '@tanstack/query-sync-storage-persister';

const QUERY_CACHE_KEY = 'stimulir:rq-cache:v1';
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

if (typeof window !== 'undefined') {
  try {
    const persister = createSyncStoragePersister({
      key: QUERY_CACHE_KEY,
      storage: window.localStorage,
      throttleTime: 1_000,
    });

    persistQueryClient({
      queryClient,
      persister,
      maxAge: QUERY_CACHE_MAX_AGE_MS,
      dehydrateOptions: {
        shouldDehydrateQuery: (query) => {
          const key = query.queryKey?.[0];
          return key === 'ops-bootstrap';
        },
      },
    });
  } catch {
    // Ignore storage failures in private mode/restricted environments.
  }
}
