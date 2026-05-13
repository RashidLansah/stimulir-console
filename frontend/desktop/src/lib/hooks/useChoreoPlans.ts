import { useCallback, useEffect, useRef, useState } from 'react';
import choreoApi, { type PlanListItem } from '@/lib/api/choreo-orchestrate';
import { useAuth } from '@/lib/auth/auth-context';
import { useBusiness } from '@/lib/business-context';

const DEFAULT_CHOREO_POLL_MS = 5_000;

export interface UseChoreoPlansResult {
  plans: PlanListItem[];
  activeCount: number;
  totalCount: number;
  limit: number;
  offset: number;
  hasNext: boolean;
  hasActivePlans: boolean;
  loading: boolean;
  error: string | null;
  refresh: () => Promise<void>;
}

export function useChoreoPlans(options: {
  enabled?: boolean;
  activeOnly?: boolean;
  limit?: number;
  offset?: number;
  pollMs?: number;
} = {}): UseChoreoPlansResult {
  const {
    enabled = true,
    activeOnly = false,
    limit = 10,
    offset = 0,
    pollMs = DEFAULT_CHOREO_POLL_MS,
  } = options;
  const { session } = useAuth();
  const { activeProfile } = useBusiness();
  const [plans, setPlans] = useState<PlanListItem[]>([]);
  const [activeCount, setActiveCount] = useState(0);
  const [totalCount, setTotalCount] = useState(0);
  const [serverLimit, setServerLimit] = useState(limit);
  const [serverOffset, setServerOffset] = useState(offset);
  const [hasNext, setHasNext] = useState(false);
  const [loading, setLoading] = useState(enabled);
  const [error, setError] = useState<string | null>(null);
  const inFlightRef = useRef(false);
  const requestSeqRef = useRef(0);

  const fetchPlans = useCallback(async () => {
    if (!enabled || !session?.access_token || !activeProfile?.id) {
      setPlans([]);
      setActiveCount(0);
      setTotalCount(0);
      setServerLimit(limit);
      setServerOffset(offset);
      setHasNext(false);
      setLoading(false);
      setError(null);
      return;
    }
    if (inFlightRef.current) return;

    inFlightRef.current = true;
    const requestSeq = requestSeqRef.current + 1;
    requestSeqRef.current = requestSeq;
    try {
      const data = await choreoApi.list(activeProfile.id, { activeOnly, limit, offset });
      if (requestSeqRef.current !== requestSeq) return;
      setPlans(data.plans);
      setActiveCount(data.active_count);
      setTotalCount(data.total_count ?? data.plans.length);
      setServerLimit(data.limit ?? limit);
      setServerOffset(data.offset ?? offset);
      setHasNext(Boolean(data.has_next));
      setError(null);
    } catch (err: unknown) {
      if (requestSeqRef.current !== requestSeq) return;
      const message = err instanceof Error ? err.message : 'failed to load plans';
      setError(message);
    } finally {
      inFlightRef.current = false;
      if (requestSeqRef.current === requestSeq) setLoading(false);
    }
  }, [activeOnly, activeProfile?.id, enabled, limit, offset, session?.access_token]);

  useEffect(() => {
    setLoading(Boolean(enabled && session?.access_token && activeProfile?.id));
    void fetchPlans();
    if (!enabled || !session?.access_token || !activeProfile?.id) {
      return () => {
        requestSeqRef.current += 1;
      };
    }

    const handle = window.setInterval(() => {
      if (document.visibilityState === 'hidden') return;
      void fetchPlans();
    }, pollMs);

    return () => {
      requestSeqRef.current += 1;
      window.clearInterval(handle);
    };
  }, [activeProfile?.id, enabled, fetchPlans, pollMs, session?.access_token]);

  return {
    plans,
    activeCount,
    totalCount,
    limit: serverLimit,
    offset: serverOffset,
    hasNext,
    hasActivePlans: activeCount > 0,
    loading,
    error,
    refresh: fetchPlans,
  };
}
