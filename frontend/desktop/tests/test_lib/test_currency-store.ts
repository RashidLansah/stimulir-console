import { describe, it, expect, beforeEach, vi } from 'vitest';
import { renderHook, act } from '@testing-library/react';
import { useCurrencyStore, useCurrency, useSetCurrency } from '@/lib/stores/currency-store';
import { DEFAULT_CURRENCY } from '@/lib/utils/currency';

describe('Currency Store', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  describe('useCurrencyStore', () => {
    it('initializes with default currency', () => {
      const { result } = renderHook(() => useCurrencyStore());
      expect(result.current.currency).toBe(DEFAULT_CURRENCY);
    });

    it('setCurrency updates state', () => {
      const { result } = renderHook(() => useCurrencyStore());
      
      act(() => {
        result.current.setCurrency('USD');
      });
      
      expect(result.current.currency).toBe('USD');
    });
  });

  describe('useCurrency hook', () => {
    it('returns current currency', () => {
      const { result } = renderHook(() => useCurrency());
      expect(result.current).toBe(DEFAULT_CURRENCY);
    });

    it('updates when store changes', () => {
      const { result, rerender } = renderHook(() => useCurrency());
      expect(result.current).toBe(DEFAULT_CURRENCY);
      
      act(() => {
        useCurrencyStore.getState().setCurrency('USD');
      });
      
      rerender();
      expect(result.current).toBe('USD');
    });
  });

  describe('useSetCurrency hook', () => {
    it('returns setter function', () => {
      const { result } = renderHook(() => useSetCurrency());
      expect(typeof result.current).toBe('function');
    });

    it('setter updates store', () => {
      const { result } = renderHook(() => useCurrency());
      
      act(() => {
        result.current('EUR');
      });
      
      expect(useCurrencyStore.getState().currency).toBe('EUR');
    });
  });

  describe('persistence', () => {
    it('persists to localStorage', () => {
      act(() => {
        useCurrencyStore.getState().setCurrency('JPY');
      });
      
      expect(localStorage.setItem).toHaveBeenCalled();
    });

    it('loads from localStorage', () => {
      vi.spyOn(localStorage, 'getItem').mockReturnValue('EUR');
      
      const store = useCurrencyStore.getInitialState();
      expect(store.currency).toBe('EUR');
    });
  });
});