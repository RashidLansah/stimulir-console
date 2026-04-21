import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useAuth } from '@/lib/auth/auth-context';
import { useBusiness } from '@/lib/business-context';
import { traceLoad } from '@/lib/debug/load-trace';
import { isBootstrapFreshForProfile } from '@/lib/ops/bootstrap-cache';
import { fetchStartupJson } from '@/lib/api/startup-auth';
import { readStoredActiveProfileId } from '@/lib/active-profile-storage';

export type OpsWorkspace = 'finance' | 'engineering' | 'growth' | 'legal';
export type AiAccessScope = 'workspace' | 'worker' | 'feature';

export interface AiAccessToggle {
  scope: AiAccessScope;
  key: string;
  label: string;
  workspace?: OpsWorkspace | null;
  business_enabled: boolean;
  platform_enabled: boolean;
  effective_enabled: boolean;
  is_preview: boolean;
  superadmin_only: boolean;
  business_admin_toggleable: boolean;
  accessible: boolean;
}

export interface BusinessAiAccess {
  business_profile_id: string;
  is_superadmin: boolean;
  default_workspace: OpsWorkspace | null;
  available_workspaces: OpsWorkspace[];
  workspaces: AiAccessToggle[];
  workers: AiAccessToggle[];
  features: AiAccessToggle[];
}

const WORKSPACE_ORDER: OpsWorkspace[] = ['finance', 'engineering', 'growth', 'legal'];
const AI_ACCESS_REQUEST_TIMEOUT_MS = 8_000;
const FOCUS_REFRESH_MIN_INTERVAL_MS = 5 * 60_000;
const AI_ACCESS_CACHE_TTL_MS = 10 * 60 * 1000;
const AI_ACCESS_CACHE_PREFIX = 'stimulir_ai_access_cache_v1:';

const getAiAccessCacheKey = (businessProfileId: string) =>
  `${AI_ACCESS_CACHE_PREFIX}${businessProfileId}`;

function readCachedAccess(businessProfileId: string): BusinessAiAccess | null {
  try {
    const raw = localStorage.getItem(getAiAccessCacheKey(businessProfileId));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as { ts?: number; data?: unknown } | null;
    if (!parsed || typeof parsed !== 'object') return null;
    if (typeof parsed.ts !== 'number' || Date.now() - parsed.ts > AI_ACCESS_CACHE_TTL_MS) {
      localStorage.removeItem(getAiAccessCacheKey(businessProfileId));
      return null;
    }
    return normalizePayload(parsed.data);
  } catch {
    return null;
  }
}

function writeCachedAccess(businessProfileId: string, data: BusinessAiAccess) {
  try {
    localStorage.setItem(
      getAiAccessCacheKey(businessProfileId),
      JSON.stringify({ ts: Date.now(), data })
    );
  } catch {
    // Ignore storage failures (private mode/quota/etc).
  }
}

function normalizeWorkspace(value: unknown): OpsWorkspace | null {
  const key = String(value || '').trim().toLowerCase();
  if (key === 'finance') return 'finance';
  if (key === 'engineering') return 'engineering';
  if (key === 'growth') return 'growth';
  if (key === 'legal') return 'legal';
  return null;
}

function normalizeToggle(raw: any): AiAccessToggle {
  return {
    scope: (raw?.scope === 'worker' || raw?.scope === 'feature' ? raw.scope : 'workspace') as AiAccessScope,
    key: String(raw?.key || ''),
    label: String(raw?.label || raw?.key || ''),
    workspace: normalizeWorkspace(raw?.workspace),
    business_enabled: Boolean(raw?.business_enabled),
    platform_enabled: Boolean(raw?.platform_enabled),
    effective_enabled: Boolean(raw?.effective_enabled),
    is_preview: Boolean(raw?.is_preview),
    superadmin_only: Boolean(raw?.superadmin_only),
    business_admin_toggleable: Boolean(raw?.business_admin_toggleable),
    accessible: Boolean(raw?.accessible),
  };
}

function normalizePayload(raw: any): BusinessAiAccess {
  const workspaces = Array.isArray(raw?.workspaces) ? raw.workspaces.map(normalizeToggle) : [];
  const workers = Array.isArray(raw?.workers) ? raw.workers.map(normalizeToggle) : [];
  const features = Array.isArray(raw?.features) ? raw.features.map(normalizeToggle) : [];

  const availableWorkspaceSet = new Set<OpsWorkspace>();
  for (const item of Array.isArray(raw?.available_workspaces) ? raw.available_workspaces : []) {
    const key = normalizeWorkspace(item);
    if (key) availableWorkspaceSet.add(key);
  }

  for (const row of workspaces) {
    const key = normalizeWorkspace(row.key);
    if (key && row.accessible) {
      availableWorkspaceSet.add(key);
    }
  }

  const available_workspaces = WORKSPACE_ORDER.filter((key) => availableWorkspaceSet.has(key));
  const default_workspace = normalizeWorkspace(raw?.default_workspace) || available_workspaces[0] || null;

  return {
    business_profile_id: String(raw?.business_profile_id || ''),
    is_superadmin: Boolean(raw?.is_superadmin),
    default_workspace,
    available_workspaces,
    workspaces,
    workers,
    features,
  };
}

export function useBusinessAiAccess(options?: { businessProfileId?: string | null; enabled?: boolean }) {
  const { activeProfile } = useBusiness();
  const { session } = useAuth();
  const businessProfileId =
    options?.businessProfileId ?? activeProfile?.id ?? readStoredActiveProfileId() ?? null;
  const enabled = options?.enabled ?? true;

  const initialCached = useMemo(
    () => (enabled && businessProfileId ? readCachedAccess(businessProfileId) : null),
    [businessProfileId, enabled]
  );

  const [data, setData] = useState<BusinessAiAccess | null>(initialCached);
  const [loading, setLoading] = useState<boolean>(Boolean(enabled && businessProfileId && !initialCached));
  const [error, setError] = useState<string | null>(null);
  const dataRef = useRef<BusinessAiAccess | null>(null);
  const lastProfileIdRef = useRef<string | null>(businessProfileId);
  const lastFetchAtRef = useRef<number>(0);

  useEffect(() => {
    dataRef.current = data;
  }, [data]);

  useEffect(() => {
    if (!enabled || !businessProfileId) {
      traceLoad('ai_access.cache.skip', { enabled, businessProfileId: businessProfileId || null });
      dataRef.current = null;
      setData(null);
      setLoading(false);
      setError(null);
      return;
    }
    const cached = readCachedAccess(businessProfileId);
    if (!cached) {
      traceLoad('ai_access.cache.miss', { businessProfileId });
      if (dataRef.current?.business_profile_id !== businessProfileId) {
        dataRef.current = null;
        setData(null);
      }
      setError(null);
      setLoading(true);
      return;
    }
    dataRef.current = cached;
    setData(cached);
    setLoading(false);
    setError(null);
    lastFetchAtRef.current = Date.now();
    traceLoad('ai_access.cache.hit', {
      businessProfileId,
      defaultWorkspace: cached.default_workspace,
      available: cached.available_workspaces,
    });
  }, [businessProfileId, enabled]);

  const fetchAccess = useCallback(
    async (opts?: { background?: boolean }) => {
      traceLoad('ai_access.fetch.start', {
        businessProfileId: businessProfileId || null,
        enabled,
        backgroundRequested: Boolean(opts?.background),
      });
      if (!enabled || !businessProfileId) {
        dataRef.current = null;
        setData(null);
        setLoading(false);
        setError(null);
        lastProfileIdRef.current = null;
        traceLoad('ai_access.fetch.skip', {
          reason: !enabled ? 'disabled' : 'missing_business_profile_id',
          businessProfileId: businessProfileId || null,
        });
        return;
      }

      if (!session?.access_token) {
        setError('Authentication session unavailable for workspace access.');
        setLoading(false);
        traceLoad('ai_access.fetch.skip', {
          reason: 'missing_access_token',
          businessProfileId,
        });
        return;
      }

      const profileChanged = lastProfileIdRef.current !== businessProfileId;
      if (profileChanged) {
        traceLoad('ai_access.profile.changed', {
          previousBusinessProfileId: lastProfileIdRef.current,
          businessProfileId,
        });
        lastProfileIdRef.current = businessProfileId;
        const cached = readCachedAccess(businessProfileId);
        if (cached) {
          dataRef.current = cached;
          setData(cached);
          setLoading(false);
          setError(null);
          lastFetchAtRef.current = Date.now();
          traceLoad('ai_access.profile.cached', {
            businessProfileId,
            defaultWorkspace: cached.default_workspace,
          });
        } else {
          dataRef.current = null;
          setData(null);
          traceLoad('ai_access.profile.cache_empty', { businessProfileId });
        }
      }

      const hasProfileData =
        !profileChanged &&
        dataRef.current?.business_profile_id === businessProfileId;
      const runInBackground = Boolean(opts?.background && hasProfileData);
      traceLoad('ai_access.fetch.mode', {
        businessProfileId,
        profileChanged,
        hasProfileData,
        runInBackground,
      });
      if (!runInBackground) {
        setLoading(true);
      }

      const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
      const timeoutId = controller
        ? window.setTimeout(() => controller.abort(), AI_ACCESS_REQUEST_TIMEOUT_MS)
        : null;

      try {
        traceLoad('ai_access.request.start', {
          businessProfileId,
          runInBackground,
        });
        const normalized = normalizePayload(
          await fetchStartupJson({
            path: `/api/v1/business-settings/${businessProfileId}/ai-access`,
            accessToken: session.access_token,
            businessProfileId,
            signal: controller?.signal,
          })
        );
        dataRef.current = normalized;
        setData(normalized);
        writeCachedAccess(businessProfileId, normalized);
        setError(null);
        traceLoad('ai_access.request.success', {
          businessProfileId,
          defaultWorkspace: normalized.default_workspace,
          available: normalized.available_workspaces,
        });
      } catch (err: any) {
        if (err?.code === 'ERR_CANCELED') {
          setError('Loading workspace settings timed out. Retrying in background.');
          traceLoad('ai_access.request.error', {
            businessProfileId,
            code: 'ERR_CANCELED',
            message: 'Loading workspace settings timed out. Retrying in background.',
          });
        } else {
          const message = String(err?.response?.data?.detail || err?.message || 'Failed to load AI access');
          setError(message);
          traceLoad('ai_access.request.error', {
            businessProfileId,
            code: String(err?.code || ''),
            message,
          });
        }
      } finally {
        if (timeoutId) {
          window.clearTimeout(timeoutId);
        }
        if (!runInBackground) {
          setLoading(false);
        }
        lastFetchAtRef.current = Date.now();
        traceLoad('ai_access.fetch.end', {
          businessProfileId,
          runInBackground,
        });
      }
    },
    [businessProfileId, enabled, session?.access_token]
  );

  useEffect(() => {
    traceLoad('ai_access.fetch.initial_effect', {
      businessProfileId: businessProfileId || null,
      bootstrapFresh:
        Boolean(businessProfileId) &&
        isBootstrapFreshForProfile(String(businessProfileId)) &&
        Boolean(dataRef.current?.business_profile_id === businessProfileId),
      hasCachedProfileData:
        Boolean(businessProfileId) &&
        Boolean(dataRef.current?.business_profile_id === businessProfileId),
    });
    void fetchAccess({ background: true });
  }, [businessProfileId, fetchAccess]);

  useEffect(() => {
    const handleFocus = () => {
      if (document.visibilityState !== 'visible') {
        traceLoad('ai_access.focus.skip_hidden', {
          businessProfileId: businessProfileId || null,
        });
        return;
      }
      if (Date.now() - lastFetchAtRef.current < FOCUS_REFRESH_MIN_INTERVAL_MS) {
        traceLoad('ai_access.focus.skip_interval', {
          businessProfileId: businessProfileId || null,
        });
        return;
      }
      traceLoad('ai_access.focus.refresh', {
        businessProfileId: businessProfileId || null,
      });
      void fetchAccess({ background: true });
    };
    window.addEventListener('focus', handleFocus);
    return () => {
      window.removeEventListener('focus', handleFocus);
    };
  }, [businessProfileId, fetchAccess]);

  const workspaceMap = useMemo(() => {
    const map = new Map<OpsWorkspace, AiAccessToggle>();
    for (const row of data?.workspaces || []) {
      const key = normalizeWorkspace(row.key);
      if (key) map.set(key, row);
    }
    return map;
  }, [data?.workspaces]);

  const workerMap = useMemo(() => {
    const map = new Map<string, AiAccessToggle>();
    for (const row of data?.workers || []) {
      if (!row.key) continue;
      map.set(row.key, row);
    }
    return map;
  }, [data?.workers]);

  const featureMap = useMemo(() => {
    const map = new Map<string, AiAccessToggle>();
    for (const row of data?.features || []) {
      if (!row.key) continue;
      map.set(row.key, row);
    }
    return map;
  }, [data?.features]);

  const availableWorkspaceDomains = useMemo<OpsWorkspace[]>(() => {
    if (!data) return ['finance'];
    if (data.available_workspaces.length > 0) return data.available_workspaces;
    return [];
  }, [data]);

  const defaultWorkspace = useMemo<OpsWorkspace>(() => {
    if (data?.default_workspace) return data.default_workspace;
    if (availableWorkspaceDomains.length > 0) return availableWorkspaceDomains[0];
    return 'finance';
  }, [availableWorkspaceDomains, data?.default_workspace]);

  const isWorkspaceAccessible = useCallback(
    (workspace: OpsWorkspace) => {
      if (!data) return workspace === 'finance';
      const row = workspaceMap.get(workspace);
      if (!row) return false;
      return Boolean(row.accessible);
    },
    [data, workspaceMap]
  );

  const isWorkspaceActionable = useCallback(
    (workspace: OpsWorkspace) => {
      if (!data) return workspace === 'finance';
      const row = workspaceMap.get(workspace);
      if (!row) return false;
      return Boolean(row.accessible) && !row.is_preview;
    },
    [data, workspaceMap]
  );

  const isWorkerAccessible = useCallback(
    (workerKey: string) => {
      if (!data) return false;
      const row = workerMap.get(workerKey);
      if (!row) return false;
      return Boolean(row.accessible);
    },
    [data, workerMap]
  );

  const isWorkerActionable = useCallback(
    (workerKey: string) => {
      if (!data) return false;
      const row = workerMap.get(workerKey);
      if (!row) return false;
      return Boolean(row.accessible) && !row.is_preview;
    },
    [data, workerMap]
  );

  const isFeatureAccessible = useCallback(
    (featureKey: string) => {
      if (!data) return false;
      const row = featureMap.get(featureKey);
      if (!row) return false;
      return Boolean(row.accessible);
    },
    [data, featureMap]
  );

  const isFeatureActionable = useCallback(
    (featureKey: string) => {
      if (!data) return false;
      const row = featureMap.get(featureKey);
      if (!row) return false;
      return Boolean(row.accessible) && !row.is_preview;
    },
    [data, featureMap]
  );

  const getFeature = useCallback((featureKey: string) => featureMap.get(featureKey) || null, [featureMap]);
  const getWorkspace = useCallback((workspace: OpsWorkspace) => workspaceMap.get(workspace) || null, [workspaceMap]);
  const getWorker = useCallback((workerKey: string) => workerMap.get(workerKey) || null, [workerMap]);
  const refresh = useCallback(() => fetchAccess(), [fetchAccess]);

  return {
    data,
    loading,
    error,
    refresh,
    availableWorkspaceDomains,
    defaultWorkspace,
    isWorkspaceAccessible,
    isWorkspaceActionable,
    isWorkerAccessible,
    isWorkerActionable,
    isFeatureAccessible,
    isFeatureActionable,
    getWorkspace,
    getFeature,
    getWorker,
  };
}
