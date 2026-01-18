/**
 * Currency Selector Component
 * 
 * Dropdown to select the preferred currency for display.
 */

import React from 'react';
import { cn } from '@/lib/utils';
import { useCurrencyStore } from '@/lib/stores/currency-store';
import { CURRENCIES, CurrencyCode } from '@/lib/utils/currency';
import { ChevronDown } from 'lucide-react';

interface CurrencySelectorProps {
  className?: string;
  compact?: boolean;
}

export function CurrencySelector({ className, compact = false }: CurrencySelectorProps) {
  const { currency, setCurrency } = useCurrencyStore();
  const currentConfig = CURRENCIES[currency];

  if (compact) {
    return (
      <select
        value={currency}
        onChange={(e) => setCurrency(e.target.value as CurrencyCode)}
        className={cn(
          "px-2 py-1 bg-secondary border border-border rounded text-sm font-medium",
          "focus:outline-none focus:ring-2 focus:ring-primary/50",
          "cursor-pointer",
          className
        )}
        title="Select currency"
      >
        {Object.values(CURRENCIES).map((c) => (
          <option key={c.code} value={c.code}>
            {c.symbol} {c.code}
          </option>
        ))}
      </select>
    );
  }

  return (
    <div className={cn("relative", className)}>
      <select
        value={currency}
        onChange={(e) => setCurrency(e.target.value as CurrencyCode)}
        className={cn(
          "appearance-none w-full px-3 py-2 pr-8",
          "bg-card border border-border rounded-lg",
          "text-sm font-medium",
          "focus:outline-none focus:ring-2 focus:ring-primary/50",
          "cursor-pointer"
        )}
      >
        {Object.values(CURRENCIES).map((c) => (
          <option key={c.code} value={c.code}>
            {c.symbol} {c.code} - {c.name}
          </option>
        ))}
      </select>
      <ChevronDown className="absolute right-2 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground pointer-events-none" />
    </div>
  );
}

/**
 * Inline currency badge/button for compact displays
 */
export function CurrencyBadge({ className }: { className?: string }) {
  const { currency, setCurrency } = useCurrencyStore();
  const currentConfig = CURRENCIES[currency];
  
  const currencies = Object.values(CURRENCIES);
  const currentIndex = currencies.findIndex(c => c.code === currency);
  
  const cycleCurrency = () => {
    const nextIndex = (currentIndex + 1) % currencies.length;
    setCurrency(currencies[nextIndex].code);
  };

  return (
    <button
      onClick={cycleCurrency}
      className={cn(
        "px-2 py-1 bg-secondary hover:bg-secondary/80 rounded text-xs font-medium",
        "transition-colors cursor-pointer",
        className
      )}
      title={`Currency: ${currentConfig.name}. Click to change.`}
    >
      {currentConfig.symbol} {currentConfig.code}
    </button>
  );
}
