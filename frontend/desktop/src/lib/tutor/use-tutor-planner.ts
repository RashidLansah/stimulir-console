// ---------------------------------------------------------------------------
// useTutorPlanner
// ---------------------------------------------------------------------------
// React hook that calls the LLM planner endpoint to decide which tutor
// directive to show, falling back to the client-side resolver when the
// planner is unavailable or still loading.
//
// Design principles:
//   - Never throw — all API failures are silently swallowed.
//   - Safe to call with null businessProfileId (returns null directive).
//   - Uses a staleRef pattern instead of AbortController chains.
//   - Debounces "shown" events (1 s) and emits "dismissed" after 30 s of
//     inactivity to avoid rapid-fire telemetry.
// ---------------------------------------------------------------------------

import { useState, useEffect, useCallback, useRef } from 'react';
import apiClient from '@/lib/api/client';
import type { VoiceTutorState } from '@/lib/agent-session/agui-state';
import { reportTutorEvent } from '@/lib/tutor/proficiency-events';
import { TUTOR_FEATURE_REGISTRY } from '@/lib/tutor/feature-registry';

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export interface TutorPlannerInput {
  enabled: boolean;
  businessProfileId: string | null;
  route: string;
  availableTargetIds: string[];
  clientDirective: VoiceTutorState | null;
  voiceTutor?: VoiceTutorState | null;
}

export interface TutorPlannerResult {
  directive: VoiceTutorState | null;
  featureKey: string | null;
  loading: boolean;
  reportCompletion: (featureKey: string) => void;
}

// ---------------------------------------------------------------------------
// Planner API response shape
// ---------------------------------------------------------------------------

interface PlannerResponse {
  targetId: string | null;
  instruction: string | null;
  featureKey: string | null;
}

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

const SHOWN_DEBOUNCE_MS = 1_000;
const DISMISSED_TIMEOUT_MS = 30_000;

// ---------------------------------------------------------------------------
// Hook
// ---------------------------------------------------------------------------

export function useTutorPlanner(input: TutorPlannerInput): TutorPlannerResult {
  const {
    enabled,
    businessProfileId,
    route,
    availableTargetIds,
    clientDirective,
    voiceTutor,
  } = input;

  // -----------------------------------------------------------------------
  // State
  // -----------------------------------------------------------------------
  const [plannerDirective, setPlannerDirective] = useState<VoiceTutorState | null>(null);
  const [plannerFeatureKey, setPlannerFeatureKey] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  // -----------------------------------------------------------------------
  // Refs — timers, counters, stale tracking
  // -----------------------------------------------------------------------
  const sessionDirectiveCountRef = useRef(0);
  const shownTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const dismissedTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const lastReportedTargetRef = useRef<string | null>(null);

  // Serialize the target IDs array so we can use it as a stable dependency.
  const targetIdsSerialized = JSON.stringify(availableTargetIds);

  // -----------------------------------------------------------------------
  // Call the planner endpoint
  // -----------------------------------------------------------------------
  useEffect(() => {
    if (!enabled || !businessProfileId) {
      setPlannerDirective(null);
      setPlannerFeatureKey(null);
      setLoading(false);
      return;
    }

    let stale = false;
    setLoading(true);

    const callPlanner = async () => {
      try {
        let parsedTargetIds: string[];
        try {
          parsedTargetIds = JSON.parse(targetIdsSerialized) as string[];
        } catch {
          parsedTargetIds = [];
        }

        const res = await apiClient.post('/api/v1/tutor/plan', {
          business_profile_id: businessProfileId,
          route,
          available_target_ids: parsedTargetIds,
          registry_version: TUTOR_FEATURE_REGISTRY.length,
        });

        if (stale) return;

        const result = res.data as PlannerResponse | null;

        if (result?.targetId && result?.instruction) {
          const directive: VoiceTutorState = {
            visible: true,
            targetId: result.targetId,
            instruction: result.instruction,
            action: 'click',
            offsetX: 0,
            offsetY: 0,
            spotlightPadding: 14,
          };
          setPlannerDirective(directive);
          setPlannerFeatureKey(result.featureKey ?? null);
        } else {
          setPlannerDirective(null);
          setPlannerFeatureKey(null);
        }
      } catch {
        // Planner failed — fall back to client directive (no state change needed)
        if (!stale) {
          setPlannerDirective(null);
          setPlannerFeatureKey(null);
        }
      } finally {
        if (!stale) {
          setLoading(false);
        }
      }
    };

    callPlanner();

    return () => {
      stale = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, businessProfileId, route, targetIdsSerialized]);

  // -----------------------------------------------------------------------
  // Resolve the final directive with priority:
  //   1. voiceTutor (voice agent override)
  //   2. plannerDirective (LLM planner result)
  //   3. clientDirective (local resolver fallback — used while loading,
  //      after null planner response, and after planner errors)
  // -----------------------------------------------------------------------
  // Check if the planner directive's target is still available (not skipped).
  const plannerStillValid =
    plannerDirective?.targetId &&
    availableTargetIds.includes(plannerDirective.targetId);

  const resolvedDirective = (() => {
    if (voiceTutor?.visible && voiceTutor.targetId) return voiceTutor;
    if (plannerStillValid && plannerDirective) return plannerDirective;
    return clientDirective;
  })();

  const resolvedFeatureKey = (() => {
    if (voiceTutor?.visible && voiceTutor.targetId) return null;
    if (plannerStillValid && plannerDirective) return plannerFeatureKey;
    return null;
  })();

  // -----------------------------------------------------------------------
  // Telemetry: "shown" event (debounced 1 s)
  // -----------------------------------------------------------------------
  useEffect(() => {
    // Clear any pending shown timer on every directive change.
    if (shownTimerRef.current !== null) {
      clearTimeout(shownTimerRef.current);
      shownTimerRef.current = null;
    }

    const targetId = resolvedDirective?.targetId ?? null;
    const isVisible = Boolean(resolvedDirective?.visible && targetId);

    if (!isVisible || !businessProfileId || !resolvedFeatureKey) return;

    // Only report if the target changed from what we last reported.
    if (targetId === lastReportedTargetRef.current) return;

    shownTimerRef.current = setTimeout(() => {
      shownTimerRef.current = null;
      sessionDirectiveCountRef.current += 1;
      lastReportedTargetRef.current = targetId;
      reportTutorEvent(businessProfileId, resolvedFeatureKey, 'shown');
    }, SHOWN_DEBOUNCE_MS);

    return () => {
      if (shownTimerRef.current !== null) {
        clearTimeout(shownTimerRef.current);
        shownTimerRef.current = null;
      }
    };
  }, [resolvedDirective?.visible, resolvedDirective?.targetId, businessProfileId, resolvedFeatureKey]);

  // -----------------------------------------------------------------------
  // Telemetry: "dismissed" event (30 s timeout without user action)
  // -----------------------------------------------------------------------
  useEffect(() => {
    // Clear any pending dismissed timer on every directive change.
    if (dismissedTimerRef.current !== null) {
      clearTimeout(dismissedTimerRef.current);
      dismissedTimerRef.current = null;
    }

    const targetId = resolvedDirective?.targetId ?? null;
    const isVisible = Boolean(resolvedDirective?.visible && targetId);

    if (!isVisible || !businessProfileId || !resolvedFeatureKey) return;

    const capturedFeatureKey = resolvedFeatureKey;

    dismissedTimerRef.current = setTimeout(() => {
      dismissedTimerRef.current = null;
      reportTutorEvent(businessProfileId, capturedFeatureKey, 'dismissed');
    }, DISMISSED_TIMEOUT_MS);

    return () => {
      if (dismissedTimerRef.current !== null) {
        clearTimeout(dismissedTimerRef.current);
        dismissedTimerRef.current = null;
      }
    };
  }, [resolvedDirective?.visible, resolvedDirective?.targetId, businessProfileId, resolvedFeatureKey]);

  // -----------------------------------------------------------------------
  // Cleanup all timers on unmount
  // -----------------------------------------------------------------------
  useEffect(() => {
    return () => {
      if (shownTimerRef.current !== null) clearTimeout(shownTimerRef.current);
      if (dismissedTimerRef.current !== null) clearTimeout(dismissedTimerRef.current);
    };
  }, []);

  // -----------------------------------------------------------------------
  // reportCompletion callback
  // -----------------------------------------------------------------------
  const reportCompletion = useCallback(
    (featureKey: string) => {
      if (!businessProfileId) return;
      reportTutorEvent(businessProfileId, featureKey, 'completed');
    },
    [businessProfileId],
  );

  return {
    directive: resolvedDirective,
    featureKey: resolvedFeatureKey,
    loading,
    reportCompletion,
  };
}
