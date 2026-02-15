import { cn } from '@/lib/utils';
import { useEffect, useMemo, useRef, useState } from 'react';

export function MobileSegmentedControl<T extends string>({
  value,
  onChange,
  items,
}: {
  value: T;
  onChange: (value: T) => void;
  items: Array<{ value: T; label: string; icon?: React.ReactNode }>;
}) {
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const [canScrollLeft, setCanScrollLeft] = useState(false);
  const [canScrollRight, setCanScrollRight] = useState(false);

  const updateScrollState = () => {
    const el = scrollRef.current;
    if (!el) return;
    const max = el.scrollWidth - el.clientWidth;
    setCanScrollLeft(el.scrollLeft > 0);
    setCanScrollRight(max > 1 && el.scrollLeft < max - 1);
  };

  useEffect(() => {
    updateScrollState();
    const el = scrollRef.current;
    if (!el) return;
    el.addEventListener('scroll', updateScrollState, { passive: true });
    window.addEventListener('resize', updateScrollState);
    return () => {
      el.removeEventListener('scroll', updateScrollState);
      window.removeEventListener('resize', updateScrollState);
    };
  }, []);

  const activeIndex = useMemo(() => items.findIndex((i) => i.value === value), [items, value]);
  useEffect(() => {
    // Keep the active tab visible.
    const el = scrollRef.current;
    if (!el) return;
    const btn = el.querySelectorAll<HTMLButtonElement>('button[data-seg-item]')[activeIndex];
    if (!btn) return;
    const btnRect = btn.getBoundingClientRect();
    const elRect = el.getBoundingClientRect();
    if (btnRect.left < elRect.left) {
      el.scrollBy({ left: btnRect.left - elRect.left - 12, behavior: 'smooth' });
    } else if (btnRect.right > elRect.right) {
      el.scrollBy({ left: btnRect.right - elRect.right + 12, behavior: 'smooth' });
    }
  }, [activeIndex]);

  return (
    <div className="relative max-w-full">
      <div ref={scrollRef} className="max-w-full overflow-x-auto scrollbar-hide">
        <div className="inline-flex min-w-max items-center rounded-xl border border-border bg-card p-1">
        {items.map((item) => {
          const active = item.value === value;
          return (
            <button
              key={item.value}
              data-seg-item
              type="button"
              onClick={() => onChange(item.value)}
              className={cn(
                'rounded-lg px-3 py-1.5 text-xs font-semibold whitespace-nowrap transition-colors inline-flex items-center gap-2',
                active
                  ? 'bg-[hsl(var(--accent,28_30%_95%))] text-foreground ring-1 ring-primary/25'
                  : 'text-muted-foreground hover:text-foreground hover:bg-secondary/50'
              )}
              title={item.label}
            >
              {item.icon ? <span className={cn(active ? 'text-primary' : '')}>{item.icon}</span> : null}
              <span className={item.icon ? 'sr-only' : ''}>{item.label}</span>
            </button>
          );
        })}
        </div>
      </div>

      {/* Subtle edge fades to hint scrollable tabs */}
      {canScrollLeft ? (
        <div className="pointer-events-none absolute inset-y-0 left-0 w-8 bg-gradient-to-r from-card to-transparent" />
      ) : null}
      {canScrollRight ? (
        <div className="pointer-events-none absolute inset-y-0 right-0 w-8 bg-gradient-to-l from-card to-transparent" />
      ) : null}
    </div>
  );
}
