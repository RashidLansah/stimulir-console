/**
 * TaskTypeBadge — compact task type indicator
 * Shows task type with domain-appropriate colors.
 */
import { cn } from '@/lib/utils';
import { getTaskTypeStyle } from '@/lib/providers/registry';

interface TaskTypeBadgeProps {
  taskType: string;
  size?: 'sm' | 'md';
  className?: string;
}

export function TaskTypeBadge({ taskType, size = 'sm', className }: TaskTypeBadgeProps) {
  const style = getTaskTypeStyle(taskType);

  return (
    <span
      className={cn(
        'inline-flex items-center rounded-full border px-2 py-0.5 font-medium',
        style.bg,
        style.text,
        style.border,
        size === 'sm' ? 'text-xs' : 'text-sm',
        className
      )}
    >
      {style.label}
    </span>
  );
}
