/**
 * Currency Store
 * 
 * Manages the selected currency preference across the application.
 * Persists to localStorage for user convenience.
 */

import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import { CurrencyCode, DEFAULT_CURRENCY } from '@/lib/utils/currency';

interface CurrencyState {
  currency: CurrencyCode;
  setCurrency: (currency: CurrencyCode) => void;
}

export const useCurrencyStore = create<CurrencyState>()(
  persist(
    (set) => ({
      currency: DEFAULT_CURRENCY,
      setCurrency: (currency) => set({ currency }),
    }),
    {
      name: 'stimulir-currency',
    }
  )
);

/**
 * Hook to get current currency
 */
export function useCurrency(): CurrencyCode {
  return useCurrencyStore((state) => state.currency);
}

/**
 * Hook to get currency setter
 */
export function useSetCurrency(): (currency: CurrencyCode) => void {
  return useCurrencyStore((state) => state.setCurrency);
}
