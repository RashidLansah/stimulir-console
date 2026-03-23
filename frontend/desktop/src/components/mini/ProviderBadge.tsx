/**
 * ProviderBadge — compact provider identity chip
 * Shows logo + name with brand colors. Used in ext-app cards, task cards, pinned context.
 */
import { cn } from '@/lib/utils';
import { getProvider } from '@/lib/providers/registry';

interface ProviderBadgeProps {
  providerId: string;
  size?: 'sm' | 'md';
  showName?: boolean;
  className?: string;
}

export function ProviderBadge({ providerId, size = 'sm', showName = true, className }: ProviderBadgeProps) {
  const provider = getProvider(providerId);
  const logoSize = size === 'sm' ? 'h-4 w-4' : 'h-5 w-5';

  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5',
        provider.brandBgSoft,
        provider.brandBorder,
        provider.brandText,
        size === 'sm' ? 'text-xs' : 'text-sm',
        className
      )}
    >
      <img src={provider.logo} alt={provider.name} className={cn(logoSize, 'rounded-sm object-contain')} />
      {showName && <span className="font-medium">{provider.shortName}</span>}
    </span>
  );
}
