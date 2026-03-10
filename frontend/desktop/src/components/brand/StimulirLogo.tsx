import React from 'react';
import { publicAssetPath } from '@/lib/public-assets';
import { cn } from '@/lib/utils';

export function StimulirLogo({
  className,
  size,
  alt = 'Stimulir',
}: {
  className?: string;
  size?: number;
  alt?: string;
}) {
  return (
    <img
      src={publicAssetPath('icon-48.png')}
      alt={alt}
      className={cn('inline-block select-none', className)}
      style={typeof size === 'number' ? { width: `${size}px`, height: `${size}px` } : undefined}
      draggable={false}
    />
  );
}
