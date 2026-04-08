import type { OnboardingOpsDomain } from '@/lib/onboarding';

export type GovernViewMode = 'swipe' | 'list' | 'kanban';
export type OpsPrimaryMode = 'chat' | 'govern';
const LAST_GOVERN_VIEW_KEY_PREFIX = 'stimulir_last_govern_view:v1:';
const LAST_CHAT_ROUTE_KEY_PREFIX = 'stimulir_last_chat_route:v1:';
const LAST_PRIMARY_MODE_KEY_PREFIX = 'stimulir_last_primary_mode:v1:';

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

function getLastPrimaryModeStorageKey(
  domain: OnboardingOpsDomain,
  businessProfileId?: string | null,
  monthKey?: string | null,
): string {
  return `${LAST_PRIMARY_MODE_KEY_PREFIX}${domain}:${String(businessProfileId || 'none').trim() || 'none'}:${String(monthKey || 'none').trim() || 'none'}`;
}

function stripSessionParam(path: string): string {
  const qIndex = path.indexOf('?');
  if (qIndex < 0) return path;
  const base = path.slice(0, qIndex);
  const params = new URLSearchParams(path.slice(qIndex));
  params.delete('session');
  if (!params.has('fresh')) params.set('fresh', String(Date.now()));
  const search = params.toString();
  return search ? `${base}?${search}` : base;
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

export function getOpsChatPath(
  domain: OnboardingOpsDomain,
  options?: { sessionId?: string | null; monthKey?: string | null; freshToken?: string | null },
): string {
  const params = new URLSearchParams();
  if (options?.sessionId) params.set('session', options.sessionId);
  if (options?.monthKey) params.set('month', options.monthKey);
  if (options?.freshToken) params.set('fresh', options.freshToken);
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

export function writeLastOpsPrimaryMode(
  domain: OnboardingOpsDomain,
  mode: OpsPrimaryMode,
  businessProfileId?: string | null,
  monthKey?: string | null,
): void {
  if (typeof window === 'undefined') return;
  window.localStorage.setItem(
    getLastPrimaryModeStorageKey(domain, businessProfileId, monthKey),
    mode,
  );
}

export function readLastOpsPrimaryMode(
  domain: OnboardingOpsDomain,
  businessProfileId?: string | null,
  monthKey?: string | null,
): OpsPrimaryMode | null {
  if (typeof window === 'undefined') return null;

  const normalizedProfileId = businessProfileId?.trim() || null;
  const normalizedMonthKey = monthKey?.trim() || null;
  const keysToTry = [
    getLastPrimaryModeStorageKey(domain, normalizedProfileId, normalizedMonthKey),
  ];

  if (normalizedProfileId) {
    keysToTry.push(getLastPrimaryModeStorageKey(domain, null, normalizedMonthKey));
  }
  if (normalizedMonthKey) {
    keysToTry.push(getLastPrimaryModeStorageKey(domain, normalizedProfileId, null));
  }
  if (normalizedProfileId || normalizedMonthKey) {
    keysToTry.push(getLastPrimaryModeStorageKey(domain, null, null));
  }

  for (const key of keysToTry) {
    const value = window.localStorage.getItem(key);
    if (value === 'chat' || value === 'govern') return value;
  }

  return null;
}

export function resolveLastOpsLaunchPath(
  domain: OnboardingOpsDomain,
  options?: {
    businessProfileId?: string | null;
    monthKey?: string | null;
    chatSessionId?: string | null;
    forcePrimaryMode?: OpsPrimaryMode;
    /** When true, strip any persisted session ID so the user lands on a fresh chat. */
    freshSession?: boolean;
  },
): string {
  const businessProfileId = options?.businessProfileId ?? null;
  const monthKey = options?.monthKey ?? null;
  const lastPrimaryMode = options?.forcePrimaryMode ?? readLastOpsPrimaryMode(domain, businessProfileId, monthKey);

  if (lastPrimaryMode === 'govern') {
    const governMode =
      readLastGovernViewMode(domain, businessProfileId) || getDefaultGovernViewMode(domain);
    return getOpsGovernPath(domain, governMode, { monthKey: monthKey || undefined });
  }

  if (lastPrimaryMode === 'chat') {
    const lastChatPath = readLastOpsChatPath(domain, businessProfileId, monthKey);
    if (lastChatPath) {
      if (options?.freshSession) {
        return stripSessionParam(lastChatPath);
      }
      return lastChatPath;
    }
  }

  return getOpsChatPath(domain, {
    sessionId: options?.freshSession ? undefined : (options?.chatSessionId || undefined),
    monthKey: monthKey || undefined,
    freshToken: options?.freshSession ? String(Date.now()) : undefined,
  });
}
