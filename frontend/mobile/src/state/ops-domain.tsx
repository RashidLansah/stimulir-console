import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import AsyncStorage from '@react-native-async-storage/async-storage';

import type { OpsDomain } from '../lib/ops-domain';

const STORAGE_KEY = 'stimulir:selected_ops_domain';

type OpsDomainContextValue = {
  opsDomain: OpsDomain;
  setOpsDomain: (next: OpsDomain) => Promise<void>;
};

const OpsDomainContext = createContext<OpsDomainContextValue | null>(null);

function normalizeDomain(value: unknown): OpsDomain {
  const s = String(value || '').toLowerCase().trim();
  if (s === 'engineering') return 'engineering';
  if (s === 'growth') return 'growth';
  if (s === 'legal') return 'legal';
  return 'finance';
}

export function OpsDomainProvider({ children }: { children: React.ReactNode }) {
  const [opsDomain, setOpsDomainState] = useState<OpsDomain>('finance');
  const runtimeOverrideRef = useRef(false);

  useEffect(() => {
    let mounted = true;
    (async () => {
      try {
        const raw = await AsyncStorage.getItem(STORAGE_KEY);
        if (!mounted || !raw) return;
        if (runtimeOverrideRef.current) return;
        setOpsDomainState(normalizeDomain(raw));
      } catch {
        // ignore
      }
    })();
    return () => {
      mounted = false;
    };
  }, []);

  const setOpsDomain = useCallback(async (next: OpsDomain) => {
    const normalized = normalizeDomain(next);
    runtimeOverrideRef.current = true;
    setOpsDomainState(normalized);
    try {
      await AsyncStorage.setItem(STORAGE_KEY, normalized);
    } catch {
      // ignore
    }
  }, []);

  const value = useMemo<OpsDomainContextValue>(() => ({ opsDomain, setOpsDomain }), [opsDomain, setOpsDomain]);
  return <OpsDomainContext.Provider value={value}>{children}</OpsDomainContext.Provider>;
}

export function useOpsDomain() {
  const ctx = useContext(OpsDomainContext);
  if (!ctx) throw new Error('useOpsDomain must be used within <OpsDomainProvider>');
  return ctx;
}
