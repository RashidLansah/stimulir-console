import React from 'react';
import { Link } from 'react-router-dom';
import { publicAssetPath } from '@/lib/public-assets';
import { cn } from '@/lib/utils';

export function StimulirLogo({
  className,
  linkClassName,
  size,
  alt = 'Stimulir',
  to,
}: {
  className?: string;
  linkClassName?: string;
  size?: number;
  alt?: string;
  to?: string;
}) {
  const image = (
    <img
      src={publicAssetPath('icon-48.png')}
      alt={alt}
      className={cn('inline-block select-none', className)}
      style={typeof size === 'number' ? { width: `${size}px`, height: `${size}px` } : undefined}
      draggable={false}
    />
  );

  if (!to) return image;

  return (
    <Link
      to={to}
      className={cn(
        'inline-flex shrink-0 items-center justify-center rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background',
        linkClassName,
      )}
      aria-label="Go to homepage"
      title="Go to homepage"
    >
      {image}
    </Link>
  );
}
