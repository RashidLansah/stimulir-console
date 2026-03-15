import { KanbanSquare, Layers, LayoutGrid, MessageSquareText, SlidersHorizontal } from 'lucide-react';
import type { DesktopHeaderDensity } from '@/lib/hooks/useDesktopHeaderLayout';
import { cn } from '@/lib/utils';
import type { GovernViewMode } from '@/lib/ops/routing';

const SWITCHER_DENSITY_STYLES: Record<
  DesktopHeaderDensity,
  {
    frame: string;
    button: string;
    icon: string;
  }
> = {
  roomy: {
    frame: 'rounded-xl p-1',
    button: 'gap-2 rounded-lg px-3 py-1.5 text-sm',
    icon: 'h-4 w-4',
  },
  compact: {
    frame: 'rounded-xl p-0.5',
    button: 'gap-1.5 rounded-lg px-2 py-1.25 text-[13px]',
    icon: 'h-4 w-4',
  },
  dense: {
    frame: 'rounded-lg p-0.5',
    button: 'gap-1 rounded-md px-1.5 py-1 text-[12px]',
    icon: 'h-3.5 w-3.5',
  },
};

export function PrimaryModeSwitcher({
  activeMode,
  onSelectMode,
  governDisabled = false,
  density = 'roomy',
  className,
}: {
  activeMode: 'chat' | 'govern';
  onSelectMode: (mode: 'chat' | 'govern') => void;
  governDisabled?: boolean;
  density?: DesktopHeaderDensity;
  className?: string;
}) {
  const styles = SWITCHER_DENSITY_STYLES[density];

  return (
    <div className={cn('flex shrink-0 items-center border border-border bg-card', styles.frame, className)}>
      <button
        type="button"
        onClick={() => onSelectMode('chat')}
        className={cn(
          'inline-flex items-center whitespace-nowrap font-medium transition-colors',
          styles.button,
          activeMode === 'chat'
            ? 'bg-accent text-foreground ring-1 ring-primary/25'
            : 'text-muted-foreground hover:bg-secondary/60 hover:text-foreground',
        )}
      >
        <MessageSquareText className={styles.icon} />
        <span>Chat</span>
      </button>
      <button
        type="button"
        disabled={governDisabled}
        onClick={() => onSelectMode('govern')}
        className={cn(
          'inline-flex items-center whitespace-nowrap font-medium transition-colors',
          styles.button,
          activeMode === 'govern'
            ? 'bg-accent text-foreground ring-1 ring-primary/25'
            : 'text-muted-foreground hover:bg-secondary/60 hover:text-foreground',
          governDisabled && 'cursor-not-allowed opacity-45 hover:bg-transparent hover:text-muted-foreground',
        )}
        title={governDisabled ? 'Finish setup to unlock Govern mode' : 'Open Govern mode'}
      >
        <SlidersHorizontal className={styles.icon} />
        <span>Govern</span>
      </button>
    </div>
  );
}

export function GovernSubmodeSwitcher({
  activeMode,
  onSelectMode,
  allowSwipe = true,
  density = 'roomy',
  className,
}: {
  activeMode: GovernViewMode;
  onSelectMode: (mode: GovernViewMode) => void;
  allowSwipe?: boolean;
  density?: DesktopHeaderDensity;
  className?: string;
}) {
  const styles = SWITCHER_DENSITY_STYLES[density];

  return (
    <div className={cn('flex shrink-0 items-center border border-border bg-card', styles.frame, className)}>
      {allowSwipe ? (
        <button
          type="button"
          onClick={() => onSelectMode('swipe')}
          className={cn(
            'inline-flex items-center whitespace-nowrap font-medium transition-colors',
            styles.button,
            activeMode === 'swipe'
              ? 'bg-accent text-foreground ring-1 ring-primary/25'
              : 'text-muted-foreground hover:bg-secondary/60 hover:text-foreground',
          )}
        >
          <Layers className={styles.icon} />
          <span>Swipe</span>
        </button>
      ) : null}
      <button
        type="button"
        onClick={() => onSelectMode('list')}
        className={cn(
          'inline-flex items-center whitespace-nowrap font-medium transition-colors',
          styles.button,
          activeMode === 'list'
            ? 'bg-accent text-foreground ring-1 ring-primary/25'
            : 'text-muted-foreground hover:bg-secondary/60 hover:text-foreground',
        )}
      >
        <LayoutGrid className={styles.icon} />
        <span>List</span>
      </button>
      <button
        type="button"
        onClick={() => onSelectMode('kanban')}
        className={cn(
          'inline-flex items-center whitespace-nowrap font-medium transition-colors',
          styles.button,
          activeMode === 'kanban'
            ? 'bg-accent text-foreground ring-1 ring-primary/25'
            : 'text-muted-foreground hover:bg-secondary/60 hover:text-foreground',
        )}
      >
        <KanbanSquare className={styles.icon} />
        <span>Board</span>
      </button>
    </div>
  );
}
