// ---------------------------------------------------------------------------
// Tutor Proficiency Events
// ---------------------------------------------------------------------------
// Lightweight event reporting and proficiency fetching for the tutor system.
// All network calls are fire-and-forget — failures are silently swallowed so
// tutor telemetry never blocks the user experience.
// ---------------------------------------------------------------------------

import apiClient from '@/lib/api/client';

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export type TutorEventType = 'shown' | 'followed' | 'dismissed' | 'completed';

export interface ProficiencyRecord {
  completions: number;
  last_completed_at: string | null;
  tutor_shown_count: number;
  tutor_followed_count: number;
  tutor_dismissed_count: number;
  registry_version: number;
}

// ---------------------------------------------------------------------------
// Event reporting
// ---------------------------------------------------------------------------

/**
 * Report a single tutor interaction event to the backend.
 *
 * This is deliberately fire-and-forget — tutor events are non-critical
 * telemetry and must never surface errors to the caller.
 */
export async function reportTutorEvent(
  businessProfileId: string,
  featureKey: string,
  event: TutorEventType,
): Promise<void> {
  try {
    await apiClient.post('/api/v1/tutor/event', {
      business_profile_id: businessProfileId,
      feature_key: featureKey,
      event,
    });
  } catch {
    // Silent fail — tutor events are non-critical
  }
}

// ---------------------------------------------------------------------------
// Proficiency map
// ---------------------------------------------------------------------------

/**
 * Fetch the full proficiency map for a business profile.
 *
 * Returns a record keyed by feature key. On any failure the caller gets an
 * empty map — this keeps the tutor functional even when the backend is
 * unreachable.
 */
export async function fetchProficiencyMap(
  businessProfileId: string,
): Promise<Record<string, ProficiencyRecord>> {
  try {
    const res = await apiClient.get('/api/v1/tutor/proficiency', {
      params: { business_profile_id: businessProfileId },
    });
    return res.data?.proficiency ?? {};
  } catch {
    return {};
  }
}
