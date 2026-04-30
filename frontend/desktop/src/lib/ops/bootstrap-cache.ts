import type { OpsBootstrapResponse, OpsWorkspace, OpsBootstrapTaskPage } from '@/lib/api/ops-bootstrap';

const AI_ACCESS_CACHE_PREFIX = 'stimulir_ai_access_cache_v1:';
const TASK_BOOTSTRAP_CACHE_PREFIX = 'stimulir:ops_tasks_bootstrap:v1:';
const BOOTSTRAP_PROFILE_META_PREFIX = 'stimulir:ops_bootstrap_profile_meta:v1:';
const DESKTOP_WORKSPACE_CACHE_PREFIX = 'stimulir:desktop_workspace_cache:v1:';
const BOOTSTRAP_FRESH_WINDOW_MS = 60_000;
const WORKSPACE_FRESH_WINDOW_MS = 10 * 60_000;

const safeStorageGet = (key: string): string | null => {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
};

const safeStorageSet = (key: string, value: string): void => {
  try {
    localStorage.setItem(key, value);
  } catch {
    // ignore quota/private mode failures
  }
};

const taskCacheKey = (profileId: string, opsWorkspace: OpsWorkspace, monthKey: string) =>
  `${TASK_BOOTSTRAP_CACHE_PREFIX}${profileId}:${opsWorkspace}:${monthKey}`;

const profileMetaKey = (profileId: string) => `${BOOTSTRAP_PROFILE_META_PREFIX}${profileId}`;
const workspaceCacheKey = (profileId: string, opsWorkspace: OpsWorkspace, monthKey: string) =>
  `${DESKTOP_WORKSPACE_CACHE_PREFIX}${profileId}:${opsWorkspace}:${monthKey}`;

export function monthScopeKeyFromStorage(): string {
  const now = new Date();
  const fallback = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`;
  const raw = safeStorageGet('stimulir-month-scope:v1');
  if (!raw) return fallback;
  try {
    const parsed = JSON.parse(raw) as { state?: { monthScope?: { year?: number; month?: number } } };
    const year = Number(parsed?.state?.monthScope?.year);
    const month = Number(parsed?.state?.monthScope?.month);
    if (!Number.isFinite(year) || !Number.isFinite(month) || month < 1 || month > 12) return fallback;
    return `${Math.trunc(year)}-${String(Math.trunc(month)).padStart(2, '0')}`;
  } catch {
    return fallback;
  }
}

export function writeOpsBootstrapCaches(payload: OpsBootstrapResponse): void {
  const activeProfileId = String(payload.active_profile_id || '').trim();
  if (!activeProfileId) return;

  const now = Date.now();
  safeStorageSet(profileMetaKey(activeProfileId), String(now));

  if (payload.ai_access) {
    safeStorageSet(
      `${AI_ACCESS_CACHE_PREFIX}${activeProfileId}`,
      JSON.stringify({ ts: now, data: payload.ai_access })
    );
  }

  if (payload.task_page) {
    const monthKey = String(payload.month || monthScopeKeyFromStorage());
    const opsWorkspace = payload.ops_workspace || payload.ops_domain;
    safeStorageSet(
      taskCacheKey(activeProfileId, opsWorkspace, monthKey),
      JSON.stringify({ ts: now, data: payload.task_page })
    );
  }
}

export function readBootstrapTaskPage(
  profileId: string,
  opsWorkspace: OpsWorkspace,
  monthKey: string
): OpsBootstrapTaskPage | null {
  const raw = safeStorageGet(taskCacheKey(profileId, opsWorkspace, monthKey));
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as { ts?: number; data?: OpsBootstrapTaskPage };
    if (!parsed?.ts || !parsed.data) return null;
    if (Date.now() - parsed.ts > BOOTSTRAP_FRESH_WINDOW_MS) return null;
    return parsed.data;
  } catch {
    return null;
  }
}

export function isBootstrapFreshForProfile(profileId: string): boolean {
  const raw = safeStorageGet(profileMetaKey(profileId));
  if (!raw) return false;
  const ts = Number(raw);
  if (!Number.isFinite(ts)) return false;
  return Date.now() - ts <= BOOTSTRAP_FRESH_WINDOW_MS;
}

export function writeDesktopWorkspaceTasks(
  profileId: string,
  opsWorkspace: OpsWorkspace,
  monthKey: string,
  tasks: unknown[]
): void {
  if (!profileId) return;
  safeStorageSet(
    workspaceCacheKey(profileId, opsWorkspace, monthKey),
    JSON.stringify({
      ts: Date.now(),
      data: Array.isArray(tasks) ? tasks.slice(0, 120) : [],
    })
  );
}

export function readDesktopWorkspaceTasks<T = unknown>(
  profileId: string,
  opsWorkspace: OpsWorkspace,
  monthKey: string
): T[] | null {
  const raw = safeStorageGet(workspaceCacheKey(profileId, opsWorkspace, monthKey));
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as { ts?: number; data?: T[] };
    if (!parsed?.ts || !Array.isArray(parsed.data)) return null;
    if (Date.now() - parsed.ts > WORKSPACE_FRESH_WINDOW_MS) return null;
    return parsed.data;
  } catch {
    return null;
  }
}
