import { MessageSquareText, ClipboardList, Radio, MoreHorizontal } from 'lucide-react';
import { useEffect, useRef } from 'react';
import { cn } from '@/lib/utils';

type TabId = 'home' | 'inbox' | 'live' | 'more';

export function MobileBottomTabs({
  active,
  onNavigate,
  variant = 'fixed',
}: {
  active: TabId;
  onNavigate: (tab: TabId) => void;
  variant?: 'fixed' | 'inline';
}) {
  const navRef = useRef<HTMLElement | null>(null);
  const items: Array<{ id: TabId; label: string; icon: React.ReactNode }> = [
    { id: 'home', label: 'Task', icon: <ClipboardList className="h-5 w-5" /> },
    { id: 'inbox', label: 'Inbox', icon: <MessageSquareText className="h-5 w-5" /> },
    { id: 'live', label: 'Live', icon: <Radio className="h-5 w-5" /> },
    { id: 'more', label: 'More', icon: <MoreHorizontal className="h-5 w-5" /> },
  ];

  useEffect(() => {
    const el = navRef.current;
    if (!el) return;

    const setVar = () => {
      const h = el.getBoundingClientRect().height;
      document.documentElement.style.setProperty('--mobile-tabs-h', `${Math.round(h)}px`);
    };
    setVar();

    const ro = new ResizeObserver(() => setVar());
    ro.observe(el);
    window.addEventListener('resize', setVar);
    return () => {
      ro.disconnect();
      window.removeEventListener('resize', setVar);
    };
  }, []);

  return (
    <nav
      ref={navRef}
      className={cn(
        variant === 'fixed' ? 'fixed inset-x-0 bottom-0 z-50' : 'flex-shrink-0',
        'border-t border-border bg-card',
        'h-16',
        'pb-[env(safe-area-inset-bottom)]'
      )}
      aria-label="Primary"
    >
      <div className="grid h-full grid-cols-4 px-2 py-2">
        {items.map((item) => {
          const isActive = item.id === active;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => onNavigate(item.id)}
              className={cn(
                'flex flex-col items-center justify-center gap-1 rounded-xl px-2 py-2 text-xs font-semibold transition-colors',
                isActive
                  ? 'bg-[hsl(var(--accent,28_30%_95%))] text-foreground ring-1 ring-primary/20'
                  : 'text-muted-foreground hover:text-foreground hover:bg-secondary/50'
              )}
            >
              <span className={cn(isActive ? 'text-primary' : '')}>{item.icon}</span>
              <span>{item.label}</span>
            </button>
          );
        })}
      </div>
    </nav>
  );
}
