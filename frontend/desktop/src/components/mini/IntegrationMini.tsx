/**
 * IntegrationMini — compact integration card for ext-app cards and pinned context.
 * Shows provider logo, name, status, and optional action.
 */
import { cn } from '@/lib/utils';
import { getProvider, CONNECTION_STATUS_STYLES, type ConnectionStatus } from '@/lib/providers/registry';
import { StatusDot } from './StatusDot';

interface IntegrationMiniProps {
  providerId: string;
  status?: ConnectionStatus | string;
  label?: string;
  lastSync?: string;
  onAction?: () => void;
  actionLabel?: string;
  className?: string;
}

export function IntegrationMini({
  providerId,
  status = 'not_connected',
  label,
  lastSync,
  onAction,
  actionLabel,
  className,
}: IntegrationMiniProps) {
  const provider = getProvider(providerId);
  const statusStyle = CONNECTION_STATUS_STYLES[status as ConnectionStatus] ?? CONNECTION_STATUS_STYLES.not_connected;

  return (
    <div className={cn('flex items-center gap-3 rounded-xl border p-3', statusStyle.border, className)}>
      <img
        src={provider.logo}
        alt={provider.name}
        className="h-8 w-8 rounded-lg object-contain"
      />
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2">
          <span className="text-sm font-medium text-foreground">{provider.name}</span>
          <StatusDot status={status} showLabel size="sm" />
        </div>
        <div className="text-xs text-muted-foreground truncate">
          {label || provider.description}
          {lastSync && <span className="ml-2">· Last sync: {lastSync}</span>}
        </div>
      </div>
      {onAction && actionLabel && (
        <button
          onClick={onAction}
          className={cn(
            'shrink-0 rounded-lg px-3 py-1.5 text-xs font-medium transition-colors',
            provider.brandBgSoft, provider.brandText, provider.brandBorder,
            'border hover:opacity-80'
          )}
        >
          {actionLabel}
        </button>
      )}
    </div>
  );
}
