/**
 * useChoreoPlan — load a choreo_orchestrate plan + subscribe to its
 * SSE handoff stream. Returns plan, handoffs grouped by task, the most
 * recent failure (if any), quiescence state, and a refresh handle.
 *
 * Uses fetch() + a manual SSE parser instead of the native EventSource
 * because EventSource can't set Authorization headers; the existing
 * Supabase JWT is attached via Authorization on the fetch.
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import choreoApi, {
  parseSseFrame,
  type ChoreoStreamEvent,
  type HandoffRecord,
  type PlanResponse,
  type TaskRunStatus,
} from '../api/choreo-orchestrate';

export interface UseChoreoPlanResult {
  plan: PlanResponse | null;
  handoffsByTask: Record<string, HandoffRecord[]>;
  statuses: Record<string, TaskRunStatus>;
  quiescent: boolean;
  andon: boolean;
  lastEvent: ChoreoStreamEvent | null;
  loading: boolean;
  error: string | null;
  refresh: () => void;
}

function mergeHandoff(
  acc: Record<string, HandoffRecord[]>,
  payload: HandoffRecord,
): Record<string, HandoffRecord[]> {
  const list = acc[payload.task_name] ? [...acc[payload.task_name]] : [];
  const existingIdx = list.findIndex((h) => h.attempt === payload.attempt);
  if (existingIdx >= 0) list[existingIdx] = payload;
  else list.push(payload);
  list.sort((a, b) => a.attempt - b.attempt);
  return { ...acc, [payload.task_name]: list };
}

export function useChoreoPlan(planId: string | null | undefined): UseChoreoPlanResult {
  const [plan, setPlan] = useState<PlanResponse | null>(null);
  const [handoffsByTask, setHandoffsByTask] = useState<Record<string, HandoffRecord[]>>({});
  const [statuses, setStatuses] = useState<Record<string, TaskRunStatus>>({});
  const [quiescent, setQuiescent] = useState(false);
  const [andon, setAndon] = useState(false);
  const [lastEvent, setLastEvent] = useState<ChoreoStreamEvent | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [refreshTick, setRefreshTick] = useState(0);

  const abortRef = useRef<AbortController | null>(null);

  const refresh = () => setRefreshTick((n) => n + 1);

  useEffect(() => {
    if (!planId) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    setQuiescent(false);

    (async () => {
      try {
        const initial = await choreoApi.get(planId);
        if (cancelled) return;
        setPlan(initial);
        setStatuses(initial.statuses || {});
        setAndon(!!initial.andon);
        const grouped: Record<string, HandoffRecord[]> = {};
        for (const h of initial.handoffs || []) {
          const list = grouped[h.task_name] || [];
          list.push(h);
          list.sort((a, b) => a.attempt - b.attempt);
          grouped[h.task_name] = list;
        }
        setHandoffsByTask(grouped);
      } catch (err: unknown) {
        if (cancelled) return;
        const message = err instanceof Error ? err.message : 'failed to load plan';
        setError(message);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [planId, refreshTick]);

  useEffect(() => {
    if (!planId) return;
    const controller = new AbortController();
    abortRef.current = controller;

    (async () => {
      try {
        const response = await choreoApi.openEventStream(planId, controller.signal);
        if (!response.body) return;
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';

        while (!controller.signal.aborted) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          let separatorIdx;
          while ((separatorIdx = buffer.indexOf('\n\n')) !== -1) {
            const frame = buffer.slice(0, separatorIdx);
            buffer = buffer.slice(separatorIdx + 2);
            const evt = parseSseFrame(frame);
            if (!evt) continue;
            setLastEvent(evt);
            if (evt.kind === 'handoff.written') {
              setHandoffsByTask((prev) => mergeHandoff(prev, evt.data as HandoffRecord));
              setStatuses((prev) => ({ ...prev, [evt.data.task_name]: evt.data.status as TaskRunStatus }));
            } else if (evt.kind === 'plan.quiescent') {
              setQuiescent(true);
              if (evt.data.statuses) setStatuses(evt.data.statuses);
            } else if (evt.kind === 'plan.andon_raised') {
              setAndon(true);
            }
          }
        }
      } catch (err: unknown) {
        if (controller.signal.aborted) return;
        const message = err instanceof Error ? err.message : 'event stream failed';
        setError(message);
      }
    })();

    return () => {
      controller.abort();
    };
  }, [planId, refreshTick]);

  const result = useMemo<UseChoreoPlanResult>(
    () => ({
      plan,
      handoffsByTask,
      statuses,
      quiescent,
      andon,
      lastEvent,
      loading,
      error,
      refresh,
    }),
    [plan, handoffsByTask, statuses, quiescent, andon, lastEvent, loading, error],
  );

  return result;
}
