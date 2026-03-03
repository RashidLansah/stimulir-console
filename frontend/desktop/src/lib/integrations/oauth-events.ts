export type OAuthEventType =
  | 'OAUTH_SUCCESS'
  | 'OAUTH_ERROR'
  | 'MCP_OAUTH_SUCCESS'
  | 'MCP_OAUTH_ERROR';

export interface OAuthEventPayload {
  type: OAuthEventType;
  event_id: string;
  emitted_at: string;
  source?: string;
  provider?: string;
  connection_id?: string;
  business_profile_id?: string;
  return_to?: string;
  pending_id?: string;
  error?: string;
}

export const OAUTH_EVENT_KEY = 'stimulir:oauth:event:v1';
export const OAUTH_LAST_HANDLED_EVENT_KEY = 'stimulir:oauth:last_handled_event_id:v1';

function makeId(): string {
  try {
    return crypto.randomUUID();
  } catch {
    return `evt-${Date.now()}-${Math.random().toString(16).slice(2)}`;
  }
}

export function publishOAuthEvent(payload: Omit<OAuthEventPayload, 'event_id' | 'emitted_at'>): OAuthEventPayload {
  const next: OAuthEventPayload = {
    ...payload,
    event_id: makeId(),
    emitted_at: new Date().toISOString(),
  };
  try {
    localStorage.setItem(OAUTH_EVENT_KEY, JSON.stringify(next));
  } catch {
    // ignore
  }
  return next;
}

export function readOAuthEvent(raw?: string | null): OAuthEventPayload | null {
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as OAuthEventPayload;
    if (!parsed || typeof parsed !== 'object') return null;
    if (!parsed.type || !parsed.event_id || !parsed.emitted_at) return null;
    return parsed;
  } catch {
    return null;
  }
}

export function readLatestOAuthEvent(): OAuthEventPayload | null {
  try {
    return readOAuthEvent(localStorage.getItem(OAUTH_EVENT_KEY));
  } catch {
    return null;
  }
}

export function readLastHandledOAuthEventId(): string | null {
  try {
    const value = sessionStorage.getItem(OAUTH_LAST_HANDLED_EVENT_KEY);
    return value ? String(value) : null;
  } catch {
    return null;
  }
}

export function markOAuthEventHandled(eventId: string): void {
  const next = String(eventId || '').trim();
  if (!next) return;
  try {
    sessionStorage.setItem(OAUTH_LAST_HANDLED_EVENT_KEY, next);
  } catch {
    // ignore
  }
}

export function isFreshOAuthEvent(event: OAuthEventPayload | null, maxAgeMs = 10 * 60 * 1000): boolean {
  if (!event) return false;
  const ts = Date.parse(event.emitted_at);
  if (!Number.isFinite(ts)) return false;
  return Date.now() - ts <= maxAgeMs;
}
