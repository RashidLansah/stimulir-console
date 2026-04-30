import AsyncStorage from '@react-native-async-storage/async-storage';

import { currentMonthScope } from '../../state/month-scope';
import type { BusinessAiAccess, OpsBootstrapResponse, OpsBootstrapTaskPage, OpsWorkspace } from '../../types/api';

const AI_ACCESS_CACHE_PREFIX = 'stimulir_ai_access_cache_v1:';
const TASK_BOOTSTRAP_CACHE_PREFIX = 'stimulir:ops_tasks_bootstrap:v1:';
const BOOTSTRAP_PROFILE_META_PREFIX = 'stimulir:ops_bootstrap_profile_meta:v1:';
const BOOTSTRAP_FRESH_WINDOW_MS = 60_000;
const MONTH_SCOPE_STORAGE_KEY = 'stimulir:selected_month_scope_v1';
const OPS_WORKSPACE_STORAGE_KEY = 'stimulir:selected_ops_workspace';
const OPS_DOMAIN_STORAGE_KEY = 'stimulir:selected_ops_domain';

const taskCacheKey = (profileId: string, opsWorkspace: OpsWorkspace, monthKey: string) =>
  `${TASK_BOOTSTRAP_CACHE_PREFIX}${profileId}:${opsWorkspace}:${monthKey}`;

const profileMetaKey = (profileId: string) => `${BOOTSTRAP_PROFILE_META_PREFIX}${profileId}`;

export async function readCurrentOpsWorkspaceFromStorage(): Promise<OpsWorkspace> {
  try {
    const raw = String(
      (await AsyncStorage.getItem(OPS_WORKSPACE_STORAGE_KEY)) ||
      (await AsyncStorage.getItem(OPS_DOMAIN_STORAGE_KEY)) ||
      ''
    ).toLowerCase().trim();
    if (raw === 'engineering' || raw === 'growth' || raw === 'legal') return raw;
  } catch {
    // ignore
  }
  return 'finance';
}

export const readCurrentOpsDomainFromStorage = readCurrentOpsWorkspaceFromStorage;

export async function monthScopeKeyFromStorage(): Promise<string> {
  const current = currentMonthScope();
  const fallback = `${current.year}-${String(current.month).padStart(2, '0')}`;
  try {
    const raw = await AsyncStorage.getItem(MONTH_SCOPE_STORAGE_KEY);
    if (!raw) return fallback;
    const parsed = JSON.parse(raw) as { year?: number; month?: number; mode?: 'auto' | 'manual' };
    if (parsed?.mode !== 'manual') return fallback;
    const year = Number(parsed?.year);
    const month = Number(parsed?.month);
    if (!Number.isFinite(year) || !Number.isFinite(month) || month < 1 || month > 12) return fallback;
    return `${Math.trunc(year)}-${String(Math.trunc(month)).padStart(2, '0')}`;
  } catch {
    return fallback;
  }
}

export async function writeOpsBootstrapCaches(payload: OpsBootstrapResponse): Promise<void> {
  const activeProfileId = String(payload.active_profile_id || '').trim();
  if (!activeProfileId) return;

  const now = Date.now();
  const writes: Promise<void>[] = [
    AsyncStorage.setItem(profileMetaKey(activeProfileId), String(now)),
  ];

  if (payload.ai_access) {
    writes.push(
      AsyncStorage.setItem(
        `${AI_ACCESS_CACHE_PREFIX}${activeProfileId}`,
        JSON.stringify({ ts: now, data: payload.ai_access })
      )
    );
  }

  if (payload.task_page) {
    const monthKey = String(payload.month || (await monthScopeKeyFromStorage()));
    const opsWorkspace = payload.ops_workspace || payload.ops_domain;
    writes.push(
      AsyncStorage.setItem(
        taskCacheKey(activeProfileId, opsWorkspace, monthKey),
        JSON.stringify({ ts: now, data: payload.task_page })
      )
    );
  }

  await Promise.all(writes).catch(() => undefined);
}

export async function writeBusinessAiAccessCache(profileId: string, aiAccess: BusinessAiAccess): Promise<void> {
  const normalizedProfileId = String(profileId || '').trim();
  if (!normalizedProfileId) return;
  const now = Date.now();
  await Promise.all([
    AsyncStorage.setItem(profileMetaKey(normalizedProfileId), String(now)),
    AsyncStorage.setItem(
      `${AI_ACCESS_CACHE_PREFIX}${normalizedProfileId}`,
      JSON.stringify({ ts: now, data: aiAccess })
    ),
  ]).catch(() => undefined);
}

export async function readBootstrapAiAccess(profileId: string): Promise<BusinessAiAccess | null> {
  const normalizedProfileId = String(profileId || '').trim();
  if (!normalizedProfileId) return null;

  try {
    const raw = await AsyncStorage.getItem(`${AI_ACCESS_CACHE_PREFIX}${normalizedProfileId}`);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as { ts?: number; data?: BusinessAiAccess };
    if (!parsed?.ts || !parsed.data) return null;
    if (Date.now() - parsed.ts > BOOTSTRAP_FRESH_WINDOW_MS) return null;
    return parsed.data;
  } catch {
    return null;
  }
}

export async function readBootstrapTaskPage(
  profileId: string,
  opsDomain: OpsWorkspace,
  monthKey: string
): Promise<OpsBootstrapTaskPage | null> {
  const normalizedProfileId = String(profileId || '').trim();
  if (!normalizedProfileId) return null;

  try {
    const raw = await AsyncStorage.getItem(taskCacheKey(normalizedProfileId, opsDomain, monthKey));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as { ts?: number; data?: OpsBootstrapTaskPage };
    if (!parsed?.ts || !parsed.data) return null;
    if (Date.now() - parsed.ts > BOOTSTRAP_FRESH_WINDOW_MS) return null;
    return parsed.data;
  } catch {
    return null;
  }
}

export async function isBootstrapFreshForProfile(profileId: string): Promise<boolean> {
  const normalizedProfileId = String(profileId || '').trim();
  if (!normalizedProfileId) return false;
  try {
    const raw = await AsyncStorage.getItem(profileMetaKey(normalizedProfileId));
    if (!raw) return false;
    const ts = Number(raw);
    if (!Number.isFinite(ts)) return false;
    return Date.now() - ts <= BOOTSTRAP_FRESH_WINDOW_MS;
  } catch {
    return false;
  }
}
