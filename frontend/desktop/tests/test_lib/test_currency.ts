import { describe, it, expect } from 'vitest';
import {
  formatCurrency,
  formatCurrencyCompact,
  formatCurrencyFull,
  parseCurrency,
  getCurrencyConfig,
  getSupportedCurrencies,
  CURRENCIES,
  DEFAULT_CURRENCY,
} from '@/lib/utils/currency';

describe('Currency Utilities', () => {
  describe('formatCurrency', () => {
    it('formats null/undefined as dash', () => {
      expect(formatCurrency(null)).toBe('-');
      expect(formatCurrency(undefined)).toBe('-');
    });

    it('formats GBP correctly', () => {
      expect(formatCurrency(100, 'GBP')).toBe('£100.00');
      expect(formatCurrency(1234.56, 'GBP')).toBe('£1,234.56');
    });

    it('formats USD correctly', () => {
      expect(formatCurrency(100, 'USD')).toBe('$100.00');
    });

    it('formats EUR correctly', () => {
      expect(formatCurrency(100, 'EUR')).toBe('100.00 €');
    });

    it('handles JPY without decimals', () => {
      expect(formatCurrency(1000, 'JPY')).toBe('¥1,000');
    });

    it('supports compact notation', () => {
      expect(formatCurrency(1500, 'GBP', { compact: true })).toBe('£1.5K');
      expect(formatCurrency(1500000, 'USD', { compact: true })).toBe('$1.5M');
      expect(formatCurrency(1500000000, 'EUR', { compact: true })).toBe('1.5B');
    });

    it('supports showCode option', () => {
      expect(formatCurrency(100, 'GBP', { showCode: true })).toBe('GBP 100.00');
    });

    it('overrides decimals when specified', () => {
      expect(formatCurrency(100.123, 'GBP', { decimals: 0 })).toBe('£100');
    });
  });

  describe('formatCurrencyCompact', () => {
    it('uses compact notation', () => {
      expect(formatCurrencyCompact(1500, 'GBP')).toBe('£1.5K');
      expect(formatCurrencyCompact(2500000, 'USD')).toBe('$2.5M');
    });

    it('handles null/undefined', () => {
      expect(formatCurrencyCompact(null)).toBe('-');
    });
  });

  describe('formatCurrencyFull', () => {
    it('does not use compact notation', () => {
      expect(formatCurrencyFull(1500, 'GBP')).toBe('£1,500.00');
    });
  });

  describe('parseCurrency', () => {
    it('parses simple numbers', () => {
      expect(parseCurrency('100')).toBe(100);
      expect(parseCurrency('£100')).toBe(100);
      expect(parseCurrency('$100')).toBe(100);
    });

    it('parses with K suffix', () => {
      expect(parseCurrency('1.5K')).toBe(1500);
      expect(parseCurrency('2K')).toBe(2000);
    });

    it('parses with M suffix', () => {
      expect(parseCurrency('2.5M')).toBe(2500000);
    });

    it('parses with B suffix', () => {
      expect(parseCurrency('1B')).toBe(1000000000);
    });

    it('parses negative numbers', () => {
      expect(parseCurrency('-100')).toBe(-100);
    });

    it('returns null for invalid input', () => {
      expect(parseCurrency('abc')).toBeNull();
      expect(parseCurrency('')).toBeNull();
      expect(parseCurrency('invalid')).toBeNull();
    });
  });

  describe('getCurrencyConfig', () => {
    it('returns correct config for valid code', () => {
      const gbp = getCurrencyConfig('GBP');
      expect(gbp.code).toBe('GBP');
      expect(gbp.symbol).toBe('£');
      expect(gbp.decimals).toBe(2);
      expect(gbp.locale).toBe('en-GB');
    });

    it('returns correct config for USD', () => {
      const usd = getCurrencyConfig('USD');
      expect(usd.code).toBe('USD');
      expect(usd.symbol).toBe('$');
      expect(usd.locale).toBe('en-US');
    });

    it('returns correct config for EUR', () => {
      const eur = getCurrencyConfig('EUR');
      expect(eur.code).toBe('EUR');
      expect(eur.symbol).toBe('€');
      expect(eur.locale).toBe('de-DE');
    });

    it('defaults to GBP for invalid code', () => {
      const config = getCurrencyConfig('INVALID');
      expect(config.code).toBe('GBP');
    });

    it('defaults to GBP for empty string', () => {
      const config = getCurrencyConfig('');
      expect(config.code).toBe('GBP');
    });
  });

  describe('getSupportedCurrencies', () => {
    it('returns all supported currencies', () => {
      const currencies = getSupportedCurrencies();
      expect(currencies).toHaveLength(8);
      expect(currencies.map(c => c.code)).toEqual([
        'GBP', 'USD', 'EUR', 'CAD', 'AUD', 'JPY', 'CHF', 'INR'
      ]);
    });

    it('each currency has code and label', () => {
      const currencies = getSupportedCurrencies();
      currencies.forEach(c => {
        expect(c.code).toBeDefined();
        expect(c.label).toContain(c.code);
        expect(c.label).toContain(c.code);
      });
    });
  });

  describe('CURRENCIES constant', () => {
    it('contains all major currencies', () => {
      expect(Object.keys(CURRENCIES)).toEqual([
        'GBP', 'USD', 'EUR', 'CAD', 'AUD', 'JPY', 'CHF', 'INR'
      ]);
    });

    it('each currency has required properties', () => {
      Object.values(CURRENCIES).forEach(currency => {
        expect(currency.code).toBeDefined();
        expect(currency.symbol).toBeDefined();
        expect(currency.name).toBeDefined();
        expect(currency.locale).toBeDefined();
        expect(currency.decimals).toBeGreaterThanOrEqual(0);
      });
    });
  });

  describe('DEFAULT_CURRENCY', () => {
    it('is GBP', () => {
      expect(DEFAULT_CURRENCY).toBe('GBP');
    });
  });

  describe('Edge cases', () => {
    it('handles zero amount', () => {
      expect(formatCurrency(0, 'GBP')).toBe('£0.00');
    });

    it('handles negative amounts', () => {
      expect(formatCurrency(-100, 'GBP')).toBe('£-100.00');
    });

    it('handles very large numbers', () => {
      expect(formatCurrency(9999999999, 'USD')).toBe('$9,999,999,999.00');
    });

    it('handles very small decimals', () => {
      expect(formatCurrency(0.001, 'USD')).toBe('$0.00');
    });
  });
});