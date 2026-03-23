/**
 * StatusDot — tiny colored status indicator
 * Used across ext-app cards, task cards, and integration lists.
 */
import { cn } from '@/lib/utils';
import { CONNECTION_STATUS_STYLES, type ConnectionStatus } from '@/lib/providers/registry';

interface StatusDotProps {
  status: ConnectionStatus | string;
  showLabel?: boolean;
  size?: 'sm' | 'md';
  className?: string;
}

export function StatusDot({ status, showLabel = false, size = 'sm', className }: StatusDotProps) {
  const style = CONNECTION_STATUS_STYLES[status as ConnectionStatus] ?? CONNECTION_STATUS_STYLES.disconnected;
  const dotSize = size === 'sm' ? 'h-1.5 w-1.5' : 'h-2 w-2';

  return (
    <span className={cn('inline-flex items-center gap-1.5', className)}>
      <span className={cn(dotSize, 'rounded-full', style.dot)} />
      {showLabel && (
        <span className={cn('text-xs', style.text)}>{style.label}</span>
      )}
    </span>
  );
}
