import { MessageSquareText, ClipboardList, Bot, MoreHorizontal } from 'lucide-react';
import { useEffect, useRef } from 'react';
import { cn } from '@/lib/utils';

type TabId = 'home' | 'inbox' | 'live' | 'more';
type TabItem = { id: TabId; label: string; icon: React.ReactNode };

export function MobileBottomTabs({
  active,
  onNavigate,
  liveActive = false,
  showHome = true,
  variant = 'fixed',
}: {
  active: TabId;
  onNavigate: (tab: TabId) => void;
  liveActive?: boolean;
  showHome?: boolean;
  variant?: 'fixed' | 'inline';
}) {
  const navRef = useRef<HTMLElement | null>(null);
  const allItems: TabItem[] = [
    { id: 'inbox', label: 'Inbox', icon: <MessageSquareText className="h-5 w-5" /> },
    { id: 'home', label: 'Task', icon: <ClipboardList className="h-5 w-5" /> },
    { id: 'live', label: 'Workers', icon: <Bot className="h-5 w-5" /> },
    { id: 'more', label: 'More', icon: <MoreHorizontal className="h-5 w-5" /> },
  ];
  const items = showHome ? allItems : allItems.filter((item) => item.id !== 'home');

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
      <div className={cn('grid h-full px-2 py-2', showHome ? 'grid-cols-4' : 'grid-cols-3')}>
        {items.map((item) => {
          const isActive = item.id === active;
          const isLiveHighlighted = item.id === 'live' && liveActive;
          const showActiveStyle = isActive || isLiveHighlighted;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => onNavigate(item.id)}
              className={cn(
                'flex flex-col items-center justify-center gap-1 rounded-xl px-2 py-2 text-xs font-semibold transition-colors',
                showActiveStyle
                  ? 'bg-[hsl(var(--accent,28_30%_95%))] text-foreground ring-1 ring-primary/20'
                  : 'text-muted-foreground hover:text-foreground hover:bg-secondary/50',
                isLiveHighlighted && !isActive && 'bg-emerald-100 text-emerald-700 ring-1 ring-emerald-300 dark:bg-emerald-900/25 dark:text-emerald-300 dark:ring-emerald-700'
              )}
            >
              <span
                className={cn(
                  showActiveStyle ? 'text-primary' : '',
                  isLiveHighlighted && !isActive && 'text-emerald-600 dark:text-emerald-400',
                  item.id === 'live' && liveActive && 'relative'
                )}
              >
                {item.icon}
                {item.id === 'live' && liveActive && !isActive ? (
                  <span className="absolute -right-1 -top-1 h-2 w-2 rounded-full bg-emerald-500 animate-pulse" />
                ) : null}
              </span>
              <span>{item.label}</span>
            </button>
          );
        })}
      </div>
    </nav>
  );
}
