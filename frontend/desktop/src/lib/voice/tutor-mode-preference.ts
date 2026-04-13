const TUTOR_MODE_STORAGE_PREFIX = 'stimulir:tutor-mode:v1:';
const tutorModeMemoryFallback = new Map<string, boolean>();

export const TUTOR_MODE_PREFERENCE_EVENT = 'stimulir:tutor-mode-preference-change';

function tutorModeStorageKey(businessProfileId: string): string {
  return `${TUTOR_MODE_STORAGE_PREFIX}${businessProfileId}`;
}

function getTutorModeStorage(): Storage | null {
  if (typeof window === 'undefined') return null;
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

export function readTutorModePreference(businessProfileId?: string | null): boolean {
  const resolvedBusinessProfileId = String(businessProfileId || '').trim();
  const storage = getTutorModeStorage();
  if (!resolvedBusinessProfileId) return true;
  if (storage) {
    try {
      const raw = storage.getItem(tutorModeStorageKey(resolvedBusinessProfileId));
      if (raw === '0' || raw === 'false') return false;
      if (raw === '1' || raw === 'true') return true;
    } catch {
      // Fall through to the in-memory session fallback.
    }
  }
  if (tutorModeMemoryFallback.has(resolvedBusinessProfileId)) {
    return Boolean(tutorModeMemoryFallback.get(resolvedBusinessProfileId));
  }
  return true;
}

export function writeTutorModePreference(businessProfileId: string, enabled: boolean): void {
  const resolvedBusinessProfileId = String(businessProfileId || '').trim();
  const storage = getTutorModeStorage();
  if (!resolvedBusinessProfileId || typeof window === 'undefined') return;
  tutorModeMemoryFallback.set(resolvedBusinessProfileId, enabled);
  if (storage) {
    try {
      storage.setItem(tutorModeStorageKey(resolvedBusinessProfileId), enabled ? '1' : '0');
    } catch {
      // Ignore storage errors; the in-memory fallback still updates this session.
    }
  }
  window.dispatchEvent(
    new CustomEvent(TUTOR_MODE_PREFERENCE_EVENT, {
      detail: {
        businessProfileId: resolvedBusinessProfileId,
        enabled,
      },
    }),
  );
}
