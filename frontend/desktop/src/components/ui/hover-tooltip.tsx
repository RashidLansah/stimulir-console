import type { ReactNode } from 'react';
import { cn } from '@/lib/utils';

interface HoverTooltipProps {
  content?: ReactNode;
  children: ReactNode;
  className?: string;
  bubbleClassName?: string;
  side?: 'top' | 'bottom';
  align?: 'start' | 'center' | 'end';
}

export function HoverTooltip({
  content,
  children,
  className,
  bubbleClassName,
  side = 'top',
  align = 'center',
}: HoverTooltipProps) {
  if (!content) return <>{children}</>;

  const sideClass = side === 'bottom' ? 'top-full mt-2' : 'bottom-full mb-2';
  const alignClass =
    align === 'start'
      ? 'left-0'
      : align === 'end'
        ? 'right-0'
        : 'left-1/2 -translate-x-1/2';

  return (
    <div className={cn('group/tooltip relative inline-flex', className)}>
      {children}
      <div
        role="tooltip"
        className={cn(
          'pointer-events-none absolute z-50 hidden max-w-64 rounded-lg border border-border bg-popover px-3 py-2 text-xs leading-relaxed text-popover-foreground shadow-lg group-hover/tooltip:block group-focus-within/tooltip:block',
          sideClass,
          alignClass,
          bubbleClassName
        )}
      >
        {content}
      </div>
    </div>
  );
}
