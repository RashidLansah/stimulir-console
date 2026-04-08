export const ACTIVE_PROFILE_STORAGE_KEY = 'stimulir_active_profile_id';

export function readStoredActiveProfileId(): string | null {
  if (typeof window === 'undefined') return null;
  try {
    const raw = String(window.localStorage.getItem(ACTIVE_PROFILE_STORAGE_KEY) || '').trim();
    return raw || null;
  } catch {
    return null;
  }
}
