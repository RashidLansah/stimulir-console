// ---------------------------------------------------------------------------
// Tutor Completion Signal Emitters
// ---------------------------------------------------------------------------
// A hook (useTutorCompletion) that watches derived state to auto-detect
// feature completions, plus standalone functions for event-driven completions
// that are called from specific user-action call sites.
//
// Every completion is reported at most once per browser session via a
// module-level dedup set, so call sites don't need to track this themselves.
// ---------------------------------------------------------------------------

import { useEffect, useRef } from 'react';
import { useBusiness } from '@/lib/business-context';
import { isDraftBusinessProfile } from '@/lib/onboarding';
import { getActiveProfileIntegrations } from '@/components/profile/BusinessProfileCard';
import { reportTutorEvent } from '@/lib/tutor/proficiency-events';
import { TUTOR_FEATURE_KEYS } from '@/lib/tutor/feature-registry';

// ---------------------------------------------------------------------------
// Module-level dedup — ensures each (profile, feature) pair is reported at
// most once per page session regardless of how many call sites fire.
// ---------------------------------------------------------------------------

const sessionReported = new Set<string>();

function reportOnce(businessProfileId: string, featureKey: string): void {
  const key = `${businessProfileId}:${featureKey}`;
  if (sessionReported.has(key)) return;
  sessionReported.add(key);
  void reportTutorEvent(businessProfileId, featureKey, 'completed');
}

// ---------------------------------------------------------------------------
// Hook: watches reactive state for automatic completion detection
// ---------------------------------------------------------------------------

/**
 * Watches activeProfile state and reports feature completions that can be
 * derived from the profile object (e.g. no longer draft, has integrations).
 *
 * Call this once near the top of the app — e.g. inside ContextStudio.
 */
export function useTutorCompletion(businessProfileId: string | null): void {
  const reportedRef = useRef<Set<string>>(new Set());
  const { activeProfile } = useBusiness();

  useEffect(() => {
    if (!businessProfileId || !activeProfile) return;
    const reported = reportedRef.current;

    // profile_confirm: profile is no longer a draft
    if (
      !isDraftBusinessProfile(activeProfile) &&
      !reported.has(TUTOR_FEATURE_KEYS.profile_confirm)
    ) {
      reported.add(TUTOR_FEATURE_KEYS.profile_confirm);
      reportOnce(businessProfileId, TUTOR_FEATURE_KEYS.profile_confirm);
    }

    // integration_connect: at least one active integration
    const integrations = getActiveProfileIntegrations(activeProfile);
    if (
      integrations.length > 0 &&
      !reported.has(TUTOR_FEATURE_KEYS.integration_connect)
    ) {
      reported.add(TUTOR_FEATURE_KEYS.integration_connect);
      reportOnce(businessProfileId, TUTOR_FEATURE_KEYS.integration_connect);
    }
  }, [activeProfile, businessProfileId]);
}

// ---------------------------------------------------------------------------
// Standalone emitters — called from specific user-action sites
// ---------------------------------------------------------------------------

/** Call when the user sends a chat message via the composer. */
export function reportChatMessageSent(businessProfileId: string): void {
  reportOnce(businessProfileId, TUTOR_FEATURE_KEYS.composer_chat);
}

/** Call when the user switches to Govern mode. */
export function reportGovernModeUsed(businessProfileId: string): void {
  reportOnce(businessProfileId, TUTOR_FEATURE_KEYS.govern_mode);
}

/** Call when the first artifact is generated in the workspace. */
export function reportFirstArtifactGenerated(businessProfileId: string): void {
  reportOnce(businessProfileId, TUTOR_FEATURE_KEYS.first_artifact);
}

/** Call when the user switches between workspace domains. */
export function reportDomainSwitched(businessProfileId: string): void {
  reportOnce(businessProfileId, TUTOR_FEATURE_KEYS.domain_switch);
}

/** Call when the user's first task is created. */
export function reportFirstTaskCreated(businessProfileId: string): void {
  reportOnce(businessProfileId, TUTOR_FEATURE_KEYS.first_task);
}
