import { create } from 'zustand';
import { persist } from 'zustand/middleware';

export interface MonthScope {
  year: number;
  month: number; // 1-12
}

interface ScopeStore {
  monthScope: MonthScope;
  hasHydrated: boolean;
  setMonthScope: (scope: MonthScope) => void;
  setMonth: (month: number) => void;
  setYear: (year: number) => void;
  setHasHydrated: (value: boolean) => void;
  toKey: () => string;
}

const now = new Date();

export const useScopeStore = create<ScopeStore>()(
  persist(
    (set, get) => ({
      monthScope: {
        year: now.getFullYear(),
        month: now.getMonth() + 1,
      },
      hasHydrated: false,
      setMonthScope: (monthScope) => set({ monthScope }),
      setMonth: (month) =>
        set((state) => ({
          monthScope: {
            ...state.monthScope,
            month: Math.max(1, Math.min(12, month)),
          },
        })),
      setYear: (year) =>
        set((state) => ({
          monthScope: {
            ...state.monthScope,
            year,
          },
        })),
      setHasHydrated: (value) => set({ hasHydrated: value }),
      toKey: () => {
        const { year, month } = get().monthScope;
        return `${year}-${String(month).padStart(2, '0')}`;
      },
    }),
    {
      name: 'stimulir-month-scope:v1',
      onRehydrateStorage: () => (state) => {
        state?.setHasHydrated(true);
      },
    }
  )
);
