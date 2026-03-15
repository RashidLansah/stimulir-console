import type { OnboardingOpsDomain } from '@/lib/onboarding';

export type GovernViewMode = 'swipe' | 'list' | 'kanban';
const LAST_GOVERN_VIEW_KEY_PREFIX = 'stimulir_last_govern_view:v1:';
const LAST_CHAT_ROUTE_KEY_PREFIX = 'stimulir_last_chat_route:v1:';

function getLastGovernViewStorageKey(domain: OnboardingOpsDomain, businessProfileId?: string | null): string {
  return `${LAST_GOVERN_VIEW_KEY_PREFIX}${domain}:${String(businessProfileId || 'none').trim() || 'none'}`;
}

function getLastChatRouteStorageKey(
  domain: OnboardingOpsDomain,
  businessProfileId?: string | null,
  monthKey?: string | null,
): string {
  return `${LAST_CHAT_ROUTE_KEY_PREFIX}${domain}:${String(businessProfileId || 'none').trim() || 'none'}:${String(monthKey || 'none').trim() || 'none'}`;
}

function sanitizeOpsChatPath(domain: OnboardingOpsDomain, path: unknown): string | null {
  const value = String(path || '').trim();
  if (!value.startsWith('/')) return null;
  if (value.startsWith('//')) return null;
  if (value.includes('://')) return null;
  if (value.startsWith(`/ops/${domain}/chat`) || value.startsWith(`/ops/${domain}/context/`)) {
    return value;
  }
  return null;
}

export function getOpsBasePath(domain: OnboardingOpsDomain): string {
  return `/ops/${domain}`;
}

export function getOpsChatPath(domain: OnboardingOpsDomain, options?: { sessionId?: string | null; monthKey?: string | null }): string {
  const params = new URLSearchParams();
  if (options?.sessionId) params.set('session', options.sessionId);
  if (options?.monthKey) params.set('month', options.monthKey);
  const search = params.toString();
  return `${getOpsBasePath(domain)}/chat${search ? `?${search}` : ''}`;
}

export function getOpsTaskChatPath(
  domain: OnboardingOpsDomain,
  taskId: string,
  options?: { sessionId?: string | null; monthKey?: string | null },
): string {
  const params = new URLSearchParams();
  if (options?.sessionId) params.set('session', options.sessionId);
  if (options?.monthKey) params.set('month', options.monthKey);
  const search = params.toString();
  return `${getOpsBasePath(domain)}/context/${encodeURIComponent(taskId)}${search ? `?${search}` : ''}`;
}

export function getGovernRouteSegment(mode: GovernViewMode): 'swipe' | 'list' | 'board' {
  return mode === 'kanban' ? 'board' : mode;
}

export function getGovernViewModeFromSegment(segment: string | null | undefined): GovernViewMode | null {
  const value = String(segment || '').trim().toLowerCase();
  if (value === 'swipe') return 'swipe';
  if (value === 'list') return 'list';
  if (value === 'board' || value === 'kanban') return 'kanban';
  return null;
}

export function getOpsGovernPath(
  domain: OnboardingOpsDomain,
  mode: GovernViewMode,
  options?: { taskId?: string | null; monthKey?: string | null },
): string {
  const params = new URLSearchParams();
  if (options?.taskId) params.set('taskId', options.taskId);
  if (options?.monthKey) params.set('month', options.monthKey);
  const search = params.toString();
  return `${getOpsBasePath(domain)}/govern/${getGovernRouteSegment(mode)}${search ? `?${search}` : ''}`;
}

export function getGovernViewModeFromPathname(
  pathname: string,
  domain: OnboardingOpsDomain,
): GovernViewMode | null {
  const match = pathname.match(new RegExp(`^/ops/${domain}/govern/([^/?#]+)`));
  return getGovernViewModeFromSegment(match?.[1]);
}

export function getDefaultGovernViewMode(domain: OnboardingOpsDomain): GovernViewMode {
  return domain === 'finance' ? 'swipe' : 'kanban';
}

export function readLastGovernViewMode(
  domain: OnboardingOpsDomain,
  businessProfileId?: string | null,
): GovernViewMode | null {
  if (typeof globalThis.localStorage === 'undefined') return null;
  try {
    return getGovernViewModeFromSegment(
      localStorage.getItem(getLastGovernViewStorageKey(domain, businessProfileId)),
    );
  } catch {
    return null;
  }
}

export function writeLastGovernViewMode(
  domain: OnboardingOpsDomain,
  mode: GovernViewMode,
  businessProfileId?: string | null,
): void {
  if (typeof globalThis.localStorage === 'undefined') return;
  try {
    localStorage.setItem(
      getLastGovernViewStorageKey(domain, businessProfileId),
      getGovernRouteSegment(mode),
    );
  } catch {
    // ignore
  }
}

export function writeLastOpsChatPath(
  domain: OnboardingOpsDomain,
  path: string,
  businessProfileId?: string | null,
  monthKey?: string | null,
): void {
  if (typeof globalThis.localStorage === 'undefined') return;
  const safe = sanitizeOpsChatPath(domain, path);
  if (!safe) return;
  try {
    localStorage.setItem(getLastChatRouteStorageKey(domain, businessProfileId, monthKey), safe);
  } catch {
    // ignore
  }
}

export function readLastOpsChatPath(
  domain: OnboardingOpsDomain,
  businessProfileId?: string | null,
  monthKey?: string | null,
): string | null {
  if (typeof globalThis.localStorage === 'undefined') return null;

  const keysToTry = [
    getLastChatRouteStorageKey(domain, businessProfileId, monthKey),
    businessProfileId ? getLastChatRouteStorageKey(domain, null, monthKey) : null,
    monthKey ? getLastChatRouteStorageKey(domain, businessProfileId, null) : null,
    businessProfileId || monthKey ? getLastChatRouteStorageKey(domain, null, null) : null,
  ].filter((value, index, values): value is string => Boolean(value) && values.indexOf(value) === index);

  for (const storageKey of keysToTry) {
    try {
      const safe = sanitizeOpsChatPath(domain, localStorage.getItem(storageKey));
      if (!safe) {
        localStorage.removeItem(storageKey);
        continue;
      }
      return safe;
    } catch {
      continue;
    }
  }

  return null;
}
