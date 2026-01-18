/**
 * Centralized Currency Utilities
 * 
 * Provides consistent currency formatting across the application.
 */

export type CurrencyCode = 'GBP' | 'USD' | 'EUR' | 'CAD' | 'AUD' | 'JPY' | 'CHF' | 'INR';

export interface CurrencyConfig {
  code: CurrencyCode;
  symbol: string;
  name: string;
  locale: string;
  decimals: number;
}

export const CURRENCIES: Record<CurrencyCode, CurrencyConfig> = {
  GBP: { code: 'GBP', symbol: '£', name: 'British Pound', locale: 'en-GB', decimals: 2 },
  USD: { code: 'USD', symbol: '$', name: 'US Dollar', locale: 'en-US', decimals: 2 },
  EUR: { code: 'EUR', symbol: '€', name: 'Euro', locale: 'de-DE', decimals: 2 },
  CAD: { code: 'CAD', symbol: 'C$', name: 'Canadian Dollar', locale: 'en-CA', decimals: 2 },
  AUD: { code: 'AUD', symbol: 'A$', name: 'Australian Dollar', locale: 'en-AU', decimals: 2 },
  JPY: { code: 'JPY', symbol: '¥', name: 'Japanese Yen', locale: 'ja-JP', decimals: 0 },
  CHF: { code: 'CHF', symbol: 'CHF', name: 'Swiss Franc', locale: 'de-CH', decimals: 2 },
  INR: { code: 'INR', symbol: '₹', name: 'Indian Rupee', locale: 'en-IN', decimals: 2 },
};

export const DEFAULT_CURRENCY: CurrencyCode = 'GBP';

/**
 * Get currency config by code
 */
export function getCurrencyConfig(code: string): CurrencyConfig {
  return CURRENCIES[code as CurrencyCode] || CURRENCIES[DEFAULT_CURRENCY];
}

/**
 * Format a number as currency
 * 
 * @param amount - The amount to format
 * @param currency - Currency code (defaults to GBP)
 * @param options - Additional formatting options
 */
export function formatCurrency(
  amount: number | undefined | null,
  currency: string = DEFAULT_CURRENCY,
  options: {
    compact?: boolean;  // Use K, M notation
    showCode?: boolean; // Show currency code instead of symbol
    decimals?: number;  // Override decimal places
  } = {}
): string {
  if (amount === undefined || amount === null) {
    return '-';
  }

  const config = getCurrencyConfig(currency);
  const { compact = false, showCode = false, decimals } = options;
  const decimalPlaces = decimals ?? config.decimals;

  // Compact notation (K, M, B)
  if (compact) {
    const absAmount = Math.abs(amount);
    let value: number;
    let suffix: string;

    if (absAmount >= 1_000_000_000) {
      value = amount / 1_000_000_000;
      suffix = 'B';
    } else if (absAmount >= 1_000_000) {
      value = amount / 1_000_000;
      suffix = 'M';
    } else if (absAmount >= 1_000) {
      value = amount / 1_000;
      suffix = 'K';
    } else {
      value = amount;
      suffix = '';
    }

    const formatted = value.toFixed(suffix ? 1 : decimalPlaces).replace(/\.0$/, '');
    const prefix = showCode ? `${config.code} ` : config.symbol;
    return `${prefix}${formatted}${suffix}`;
  }

  // Standard formatting with locale
  try {
    const formatted = new Intl.NumberFormat(config.locale, {
      style: 'currency',
      currency: config.code,
      minimumFractionDigits: decimalPlaces,
      maximumFractionDigits: decimalPlaces,
    }).format(amount);

    // If showCode requested, replace symbol with code
    if (showCode) {
      return formatted.replace(config.symbol, config.code + ' ');
    }

    return formatted;
  } catch {
    // Fallback formatting
    const prefix = showCode ? `${config.code} ` : config.symbol;
    return `${prefix}${amount.toLocaleString(undefined, {
      minimumFractionDigits: decimalPlaces,
      maximumFractionDigits: decimalPlaces,
    })}`;
  }
}

/**
 * Format currency for display in compact spaces (cards, tables)
 */
export function formatCurrencyCompact(
  amount: number | undefined | null,
  currency: string = DEFAULT_CURRENCY
): string {
  return formatCurrency(amount, currency, { compact: true });
}

/**
 * Format currency with full precision
 */
export function formatCurrencyFull(
  amount: number | undefined | null,
  currency: string = DEFAULT_CURRENCY
): string {
  return formatCurrency(amount, currency, { compact: false });
}

/**
 * Parse a currency string back to number
 */
export function parseCurrency(value: string): number | null {
  if (!value) return null;
  
  // Remove currency symbols and spaces
  const cleaned = value
    .replace(/[£$€¥₹]/g, '')
    .replace(/[A-Z]{3}\s*/g, '')
    .replace(/,/g, '')
    .replace(/\s/g, '')
    .trim();

  // Handle K, M, B suffixes
  const match = cleaned.match(/^(-?\d+\.?\d*)(K|M|B)?$/i);
  if (!match) return null;

  let num = parseFloat(match[1]);
  const suffix = match[2]?.toUpperCase();

  if (suffix === 'K') num *= 1_000;
  else if (suffix === 'M') num *= 1_000_000;
  else if (suffix === 'B') num *= 1_000_000_000;

  return isNaN(num) ? null : num;
}

/**
 * Get list of supported currencies for dropdowns
 */
export function getSupportedCurrencies(): Array<{ code: CurrencyCode; label: string }> {
  return Object.values(CURRENCIES).map(c => ({
    code: c.code,
    label: `${c.symbol} ${c.code} - ${c.name}`,
  }));
}
