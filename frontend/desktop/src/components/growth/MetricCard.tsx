import React from 'react';
import { cn } from '@/lib/utils';
import { ArrowUpRight, ArrowDownRight, Minus } from 'lucide-react';

interface MetricCardProps {
  label: string;
  value: string | number;
  change?: number;
  changeLabel?: string;
  icon?: React.ReactNode;
  trend?: 'up' | 'down' | 'neutral';
  size?: 'sm' | 'md' | 'lg';
  className?: string;
}

export function MetricCard({
  label,
  value,
  change,
  changeLabel,
  icon,
  trend,
  size = 'md',
  className,
}: MetricCardProps) {
  const determinedTrend = trend || (change && change > 0 ? 'up' : change && change < 0 ? 'down' : 'neutral');

  return (
    <div className={cn(
      "bg-card border border-border rounded-xl p-4 transition-all hover:shadow-md",
      size === 'sm' && "p-2.5",
      size === 'lg' && "p-6",
      className
    )}>
      <div className="flex items-start justify-between mb-2">
        <span className={cn(
          "text-muted-foreground font-medium",
          size === 'sm' && "text-[11px]",
          size === 'md' && "text-sm",
          size === 'lg' && "text-base"
        )}>
          {label}
        </span>
        {icon && (
          <div className={cn(
            "rounded-lg bg-secondary flex items-center justify-center",
            size === 'sm' && "p-1.25",
            size === 'md' && "p-2",
            size === 'lg' && "p-2.5"
          )}>
            {icon}
          </div>
        )}
      </div>

      <div className={cn(
        "font-bold text-foreground",
        size === 'sm' && "text-lg",
        size === 'md' && "text-2xl",
        size === 'lg' && "text-3xl"
      )}>
        {value}
      </div>

      {(change !== undefined || changeLabel) && (
        <div className="flex items-center gap-1 mt-2">
          {change !== undefined && (
            <span className={cn(
              "flex items-center gap-0.5 font-medium",
              size === 'sm' ? 'text-[11px]' : 'text-xs',
              determinedTrend === 'up' && "text-green-600",
              determinedTrend === 'down' && "text-red-600",
              determinedTrend === 'neutral' && "text-muted-foreground"
            )}>
              {determinedTrend === 'up' && <ArrowUpRight className="w-3 h-3" />}
              {determinedTrend === 'down' && <ArrowDownRight className="w-3 h-3" />}
              {determinedTrend === 'neutral' && <Minus className="w-3 h-3" />}
              {change > 0 ? '+' : ''}{change}%
            </span>
          )}
          {changeLabel && (
            <span className="text-xs text-muted-foreground">
              {changeLabel}
            </span>
          )}
        </div>
      )}
    </div>
  );
}
