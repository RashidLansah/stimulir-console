import { create } from 'zustand';

export interface MonthScope {
  year: number;
  month: number; // 1-12
}

interface ScopeStore {
  monthScope: MonthScope;
  setMonthScope: (scope: MonthScope) => void;
  setMonth: (month: number) => void;
  setYear: (year: number) => void;
  toKey: () => string;
}

const now = new Date();

export const useScopeStore = create<ScopeStore>((set, get) => ({
  monthScope: {
    year: now.getFullYear(),
    month: now.getMonth() + 1,
  },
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
  toKey: () => {
    const { year, month } = get().monthScope;
    return `${year}-${String(month).padStart(2, '0')}`;
  },
}));
