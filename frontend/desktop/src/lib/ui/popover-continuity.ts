type PersistedOverlayState = {
  updated_at?: string;
  [key: string]: unknown;
};

function hasStorage(): boolean {
  return typeof window !== 'undefined' && typeof window.localStorage !== 'undefined';
}

export function readOverlayState<T extends PersistedOverlayState>(
  key: string,
  maxAgeMs = 15 * 60 * 1000
): T | null {
  if (!hasStorage()) return null;
  try {
    const raw = localStorage.getItem(key);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as T;
    const ts = Date.parse(String(parsed?.updated_at || ''));
    if (!Number.isFinite(ts) || Date.now() - ts > maxAgeMs) {
      localStorage.removeItem(key);
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

export function writeOverlayState<T extends Record<string, unknown>>(key: string, state: T): void {
  if (!hasStorage()) return;
  try {
    localStorage.setItem(
      key,
      JSON.stringify({
        ...state,
        updated_at: new Date().toISOString(),
      })
    );
  } catch {
    // ignore
  }
}

export function clearOverlayState(key: string): void {
  if (!hasStorage()) return;
  try {
    localStorage.removeItem(key);
  } catch {
    // ignore
  }
}
