import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import AsyncStorage from '@react-native-async-storage/async-storage';

import type { OpsWorkspace } from '../lib/ops-domain';

const STORAGE_KEY = 'stimulir:selected_ops_workspace';
const LEGACY_STORAGE_KEY = 'stimulir:selected_ops_domain';

type OpsWorkspaceContextValue = {
  opsWorkspace: OpsWorkspace;
  opsDomain: OpsWorkspace;
  setOpsWorkspace: (next: OpsWorkspace) => Promise<void>;
  setOpsDomain: (next: OpsWorkspace) => Promise<void>;
};

const OpsWorkspaceContext = createContext<OpsWorkspaceContextValue | null>(null);

function normalizeWorkspace(value: unknown): OpsWorkspace {
  const s = String(value || '').toLowerCase().trim();
  if (s === 'engineering') return 'engineering';
  if (s === 'growth') return 'growth';
  if (s === 'legal') return 'legal';
  return 'finance';
}

export function OpsDomainProvider({ children }: { children: React.ReactNode }) {
  return <OpsWorkspaceProvider>{children}</OpsWorkspaceProvider>;
}

export function OpsWorkspaceProvider({ children }: { children: React.ReactNode }) {
  const [opsWorkspace, setOpsWorkspaceState] = useState<OpsWorkspace>('finance');
  const runtimeOverrideRef = useRef(false);

  useEffect(() => {
    let mounted = true;
    (async () => {
      try {
        const raw = (await AsyncStorage.getItem(STORAGE_KEY)) || (await AsyncStorage.getItem(LEGACY_STORAGE_KEY));
        if (!mounted || !raw) return;
        if (runtimeOverrideRef.current) return;
        setOpsWorkspaceState(normalizeWorkspace(raw));
      } catch {
        // ignore
      }
    })();
    return () => {
      mounted = false;
    };
  }, []);

  const setOpsWorkspace = useCallback(async (next: OpsWorkspace) => {
    const normalized = normalizeWorkspace(next);
    runtimeOverrideRef.current = true;
    setOpsWorkspaceState(normalized);
    try {
      await AsyncStorage.setItem(STORAGE_KEY, normalized);
      await AsyncStorage.setItem(LEGACY_STORAGE_KEY, normalized);
    } catch {
      // ignore
    }
  }, []);

  const value = useMemo<OpsWorkspaceContextValue>(
    () => ({
      opsWorkspace,
      opsDomain: opsWorkspace,
      setOpsWorkspace,
      setOpsDomain: setOpsWorkspace,
    }),
    [opsWorkspace, setOpsWorkspace]
  );
  return <OpsWorkspaceContext.Provider value={value}>{children}</OpsWorkspaceContext.Provider>;
}

export function useOpsDomain() {
  return useOpsWorkspace();
}

export function useOpsWorkspace() {
  const ctx = useContext(OpsWorkspaceContext);
  if (!ctx) throw new Error('useOpsWorkspace must be used within <OpsWorkspaceProvider>');
  return ctx;
}
