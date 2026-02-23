import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import AsyncStorage from '@react-native-async-storage/async-storage';

const STORAGE_KEY = 'stimulir:selected_month_scope_v1';

export type MonthScope = {
  year: number;
  month: number;
};

type MonthScopeContextValue = {
  monthScope: MonthScope;
  setMonthScope: (next: MonthScope) => Promise<void>;
};

const MonthScopeContext = createContext<MonthScopeContextValue | null>(null);

function normalizeMonthScope(raw: unknown): MonthScope {
  const now = new Date();
  const fallback: MonthScope = { year: now.getFullYear(), month: now.getMonth() + 1 };

  if (!raw || typeof raw !== 'object') return fallback;
  const value = raw as Partial<MonthScope>;
  const year = Number(value.year);
  const month = Number(value.month);

  if (!Number.isFinite(year) || !Number.isFinite(month)) return fallback;
  if (month < 1 || month > 12) return fallback;

  return { year, month };
}

export function MonthScopeProvider({ children }: { children: React.ReactNode }) {
  const [monthScope, setMonthScopeState] = useState<MonthScope>(() => {
    const now = new Date();
    return { year: now.getFullYear(), month: now.getMonth() + 1 };
  });

  useEffect(() => {
    let mounted = true;
    (async () => {
      try {
        const raw = await AsyncStorage.getItem(STORAGE_KEY);
        if (!mounted || !raw) return;
        const parsed = JSON.parse(raw) as unknown;
        setMonthScopeState(normalizeMonthScope(parsed));
      } catch {
        // ignore
      }
    })();
    return () => {
      mounted = false;
    };
  }, []);

  const setMonthScope = useCallback(async (next: MonthScope) => {
    const normalized = normalizeMonthScope(next);
    setMonthScopeState(normalized);
    try {
      await AsyncStorage.setItem(STORAGE_KEY, JSON.stringify(normalized));
    } catch {
      // ignore
    }
  }, []);

  const value = useMemo<MonthScopeContextValue>(() => ({ monthScope, setMonthScope }), [monthScope, setMonthScope]);
  return <MonthScopeContext.Provider value={value}>{children}</MonthScopeContext.Provider>;
}

export function useMonthScope() {
  const ctx = useContext(MonthScopeContext);
  if (!ctx) throw new Error('useMonthScope must be used within <MonthScopeProvider>');
  return ctx;
}

export function monthScopeKey(scope: MonthScope): string {
  return `${scope.year}-${String(scope.month).padStart(2, '0')}`;
}
