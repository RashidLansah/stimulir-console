import { useCallback, useEffect, useMemo, useState } from 'react';

import { fetchBusinessAiAccess } from '../lib/api';
import {
  isBootstrapFreshForProfile,
  readBootstrapAiAccess,
  writeBusinessAiAccessCache,
} from '../lib/ops/bootstrap-cache';
import { useProfiles } from '../state/profile';
import type { BusinessAiAccess, OpsWorkspace } from '../types/api';

const WORKSPACE_ORDER: OpsWorkspace[] = ['finance', 'engineering', 'growth', 'legal'];

function normalizeWorkspace(value: unknown): OpsWorkspace | null {
  const key = String(value || '').trim().toLowerCase();
  if (key === 'finance') return 'finance';
  if (key === 'engineering') return 'engineering';
  if (key === 'growth') return 'growth';
  if (key === 'legal') return 'legal';
  return null;
}

function normalizeAiAccess(raw: BusinessAiAccess): BusinessAiAccess {
  const workspaceSet = new Set<OpsWorkspace>();
  for (const item of Array.isArray(raw.available_workspaces) ? raw.available_workspaces : []) {
    const key = normalizeWorkspace(item);
    if (key) workspaceSet.add(key);
  }
  for (const row of Array.isArray(raw.workspaces) ? raw.workspaces : []) {
    const key = normalizeWorkspace(row.key);
    if (key && row.accessible) workspaceSet.add(key);
  }
  const available_workspaces = WORKSPACE_ORDER.filter((key) => workspaceSet.has(key));

  return {
    ...raw,
    default_workspace: normalizeWorkspace(raw.default_workspace) || available_workspaces[0] || null,
    available_workspaces,
  };
}

export function useBusinessAiAccess(profileIdOverride?: string | null) {
  const { selectedProfileId } = useProfiles();
  const businessProfileId = profileIdOverride ?? selectedProfileId;

  const [data, setData] = useState<BusinessAiAccess | null>(null);
  const [loading, setLoading] = useState<boolean>(Boolean(businessProfileId));
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async (force = false) => {
    if (!businessProfileId) {
      setData(null);
      setLoading(false);
      setError(null);
      return;
    }

    setLoading(true);
    try {
      if (!force) {
        const [fresh, cached] = await Promise.all([
          isBootstrapFreshForProfile(businessProfileId),
          readBootstrapAiAccess(businessProfileId),
        ]);
        if (fresh && cached) {
          setData(normalizeAiAccess(cached));
          setError(null);
          return;
        }
      }

      const payload = await fetchBusinessAiAccess(businessProfileId);
      const normalized = normalizeAiAccess(payload);
      setData(normalized);
      await writeBusinessAiAccessCache(businessProfileId, normalized);
      setError(null);
    } catch (err: any) {
      setError(String(err?.message || 'Failed to load AI access'));
    } finally {
      setLoading(false);
    }
  }, [businessProfileId]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const availableWorkspaces = useMemo<OpsWorkspace[]>(() => {
    if (!data) return ['finance'];
    if (data.available_workspaces.length > 0) return data.available_workspaces;
    return [];
  }, [data]);

  const defaultWorkspace = useMemo<OpsWorkspace>(() => {
    if (data?.default_workspace) return data.default_workspace;
    if (availableWorkspaces.length > 0) return availableWorkspaces[0];
    return 'finance';
  }, [availableWorkspaces, data?.default_workspace]);

  const workspaceMap = useMemo(() => {
    const map = new Map<OpsWorkspace, BusinessAiAccess['workspaces'][number]>();
    for (const row of data?.workspaces || []) {
      const key = normalizeWorkspace(row.key);
      if (key) map.set(key, row);
    }
    return map;
  }, [data?.workspaces]);

  const isWorkspaceAccessible = useCallback(
    (workspace: OpsWorkspace) => {
      if (!data) return workspace === 'finance';
      return data.workspaces.some((row) => row.key === workspace && row.accessible);
    },
    [data]
  );

  const isWorkerAccessible = useCallback(
    (workerKey: string) => {
      if (!data) return false;
      return data.workers.some((row) => row.key === workerKey && row.accessible);
    },
    [data]
  );

  const isFeatureAccessible = useCallback(
    (featureKey: string) => {
      if (!data) return false;
      return data.features.some((row) => row.key === featureKey && row.accessible);
    },
    [data]
  );

  const getFeature = useCallback(
    (featureKey: string) => {
      if (!data) return null;
      return data.features.find((row) => row.key === featureKey) || null;
    },
    [data]
  );

  const getWorkspace = useCallback(
    (workspace: OpsWorkspace) => workspaceMap.get(workspace) || null,
    [workspaceMap]
  );

  const getWorker = useCallback(
    (workerKey: string) => {
      if (!data) return null;
      return data.workers.find((row) => row.key === workerKey) || null;
    },
    [data]
  );

  return {
    data,
    loading,
    error,
    refresh,
    availableWorkspaces,
    defaultWorkspace,
    isWorkspaceAccessible,
    isWorkerAccessible,
    isFeatureAccessible,
    getWorkspace,
    getFeature,
    getWorker,
  };
}
