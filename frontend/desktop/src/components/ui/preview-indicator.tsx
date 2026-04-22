import { Eye } from 'lucide-react';

import { cn } from '@/lib/utils';

interface PreviewIndicatorProps {
  className?: string;
  iconClassName?: string;
  textClassName?: string;
  label?: string;
  iconOnly?: boolean;
  responsive?: boolean;
}

export function PreviewIndicator({
  className,
  iconClassName,
  textClassName,
  label = 'Preview',
  iconOnly = false,
  responsive = false,
}: PreviewIndicatorProps) {
  return (
    <span
      title={label}
      aria-label={label}
      className={cn(
        'inline-flex shrink-0 items-center justify-center gap-1 rounded-md border border-border bg-secondary/60 px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground',
        iconOnly && 'h-4 w-4 gap-0 px-0 py-0',
        className
      )}
    >
      <Eye className={cn(iconOnly ? 'h-2.5 w-2.5' : 'h-3 w-3', iconClassName)} aria-hidden="true" />
      <span className={cn(iconOnly ? 'sr-only' : responsive ? 'hidden sm:inline' : '', textClassName)}>
        {label}
      </span>
    </span>
  );
}
