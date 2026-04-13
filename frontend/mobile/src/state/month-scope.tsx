import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { AppState } from 'react-native';
import AsyncStorage from '@react-native-async-storage/async-storage';

const STORAGE_KEY = 'stimulir:selected_month_scope_v1';
const AUTO_SYNC_INTERVAL_MS = 15 * 60 * 1000;

export type MonthScope = {
  year: number;
  month: number;
};

export type MonthScopeMode = 'auto' | 'manual';

type PersistedMonthScope = {
  year?: number;
  month?: number;
  mode?: MonthScopeMode;
};

type MonthScopeContextValue = {
  monthScope: MonthScope;
  monthScopeMode: MonthScopeMode;
  setMonthScope: (next: MonthScope) => Promise<void>;
  followCurrentMonth: () => Promise<void>;
};

const MonthScopeContext = createContext<MonthScopeContextValue | null>(null);

export function currentMonthScope(): MonthScope {
  const now = new Date();
  return { year: now.getFullYear(), month: now.getMonth() + 1 };
}

function normalizeMonthScope(raw: unknown, fallback = currentMonthScope()): MonthScope {
  if (!raw || typeof raw !== 'object') return fallback;
  const value = raw as Partial<MonthScope>;
  const year = Number(value.year);
  const month = Number(value.month);

  if (!Number.isFinite(year) || !Number.isFinite(month)) return fallback;
  if (month < 1 || month > 12) return fallback;

  return { year: year, month: month };
}

function parsePersistedMonthScope(raw: unknown): { monthScope: MonthScope; mode: MonthScopeMode } {
  const now = new Date();
  const fallback: MonthScope = { year: now.getFullYear(), month: now.getMonth() + 1 };

  if (!raw || typeof raw !== 'object') {
    return { monthScope: fallback, mode: 'auto' };
  }

  const value = raw as PersistedMonthScope;
  const mode = value.mode === 'manual' ? 'manual' : 'auto';
  if (mode === 'manual') {
    return { monthScope: normalizeMonthScope(value, fallback), mode };
  }

  return { monthScope: fallback, mode: 'auto' };
}

export function MonthScopeProvider({ children }: { children: React.ReactNode }) {
  const [monthScope, setMonthScopeState] = useState<MonthScope>(() => currentMonthScope());
  const [monthScopeMode, setMonthScopeMode] = useState<MonthScopeMode>('auto');

  useEffect(() => {
    let mounted = true;
    (async () => {
      try {
        const raw = await AsyncStorage.getItem(STORAGE_KEY);
        if (!mounted) return;
        const parsed = raw ? (JSON.parse(raw) as unknown) : null;
        const next = parsePersistedMonthScope(parsed);
        setMonthScopeState(next.monthScope);
        setMonthScopeMode(next.mode);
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
    setMonthScopeMode('manual');
    try {
      await AsyncStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({
          year: normalized.year,
          month: normalized.month,
          mode: 'manual' satisfies MonthScopeMode,
        })
      );
    } catch {
      // ignore
    }
  }, []);

  const followCurrentMonth = useCallback(async () => {
    const next = currentMonthScope();
    setMonthScopeState(next);
    setMonthScopeMode('auto');
    try {
      await AsyncStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({
          year: next.year,
          month: next.month,
          mode: 'auto' satisfies MonthScopeMode,
        })
      );
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    if (monthScopeMode !== 'auto') return;

    const syncNow = () => {
      const next = currentMonthScope();
      setMonthScopeState((prev) => (prev.year === next.year && prev.month === next.month ? prev : next));
    };

    syncNow();
    const intervalId = setInterval(syncNow, AUTO_SYNC_INTERVAL_MS);
    const appStateSub = AppState.addEventListener('change', (state) => {
      if (state === 'active') syncNow();
    });

    return () => {
      clearInterval(intervalId);
      appStateSub.remove();
    };
  }, [monthScopeMode]);

  const value = useMemo<MonthScopeContextValue>(
    () => ({ monthScope, monthScopeMode, setMonthScope, followCurrentMonth }),
    [followCurrentMonth, monthScope, monthScopeMode, setMonthScope]
  );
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
