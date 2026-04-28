import { useState, useEffect, useRef, useCallback } from 'react';
import { capabilitiesApi, type RuntimeExtAppCard } from '@/lib/api/capabilities';

const TERMINAL_STATUSES = new Set(['completed', 'failed', 'dismissed', 'superseded', 'abandoned']);
const MAX_POLL_DURATION_MS = 30_000;
const DEFAULT_INTERVAL_MS = 3_000;

interface UseCapabilityPollingOptions {
  invocationIds: string[];
  enabled?: boolean;
  intervalMs?: number;
  onCardUpdate?: (cards: RuntimeExtAppCard[]) => void;
  onComplete?: (invocationId: string) => void;
}

export function useCapabilityPolling({
  invocationIds,
  enabled = true,
  intervalMs = DEFAULT_INTERVAL_MS,
  onCardUpdate,
  onComplete,
}: UseCapabilityPollingOptions) {
  const [activeCount, setActiveCount] = useState(0);
  const [isPolling, setIsPolling] = useState(false);
  const terminalRef = useRef(new Set<string>());
  const startTimeRef = useRef<number>(0);
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const poll = useCallback(async () => {
    const activeIds = invocationIds.filter((id) => !terminalRef.current.has(id));
    if (activeIds.length === 0) {
      setIsPolling(false);
      setActiveCount(0);
      return;
    }

    // Check max duration
    if (Date.now() - startTimeRef.current > MAX_POLL_DURATION_MS) {
      setIsPolling(false);
      setActiveCount(0);
      return;
    }

    try {
      const { invocations } = await capabilitiesApi.batchInvocationStatus(activeIds);
      for (const inv of invocations) {
        if (TERMINAL_STATUSES.has(inv.status)) {
          terminalRef.current.add(inv.invocationId);
          onComplete?.(inv.invocationId);
        }
      }
      setActiveCount(activeIds.length - [...activeIds].filter((id) => terminalRef.current.has(id)).length);
    } catch {
      // Silently ignore polling errors
    }
  }, [invocationIds, onCardUpdate, onComplete]);

  useEffect(() => {
    if (!enabled || invocationIds.length === 0) {
      setIsPolling(false);
      setActiveCount(0);
      return;
    }

    startTimeRef.current = Date.now();
    setIsPolling(true);
    poll();

    intervalRef.current = setInterval(poll, intervalMs);

    return () => {
      if (intervalRef.current) {
        clearInterval(intervalRef.current);
        intervalRef.current = null;
      }
    };
  }, [enabled, invocationIds.join(','), intervalMs, poll]);

  return { activeCount, isPolling };
}
