import { KanbanSquare, Layers, LayoutGrid, MessageSquareText, ShieldCheck, SlidersHorizontal } from 'lucide-react';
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
    button: 'gap-1 rounded-lg px-1.5 py-1 text-[12px]',
    icon: 'h-3.5 w-3.5',
  },
  dense: {
    frame: 'rounded-lg p-0.5',
    button: 'gap-0.5 rounded-md px-1 py-0.75 text-[11px]',
    icon: 'h-3 w-3',
  },
};

export function PrimaryModeSwitcher({
  activeMode,
  onSelectMode,
  governDisabled = false,
  density = 'roomy',
  iconOnly = false,
  governIcon = 'sliders',
  className,
}: {
  activeMode: 'chat' | 'govern';
  onSelectMode: (mode: 'chat' | 'govern') => void;
  governDisabled?: boolean;
  density?: DesktopHeaderDensity;
  iconOnly?: boolean;
  governIcon?: 'sliders' | 'shield';
  className?: string;
}) {
  const styles = SWITCHER_DENSITY_STYLES[density];
  const GovernIcon = governIcon === 'shield' ? ShieldCheck : SlidersHorizontal;

  return (
    <div className={cn('flex shrink-0 items-center border border-border bg-card', styles.frame, className)}>
      <button
        type="button"
        onClick={() => onSelectMode('chat')}
        data-tutor-target-id="desktop.header.chat_tab"
        className={cn(
          'inline-flex items-center whitespace-nowrap font-medium transition-colors',
          iconOnly && 'justify-center px-2',
          styles.button,
          activeMode === 'chat'
            ? 'bg-accent text-foreground ring-1 ring-primary/25'
            : 'text-muted-foreground hover:bg-secondary/60 hover:text-foreground',
        )}
        aria-label="Chat mode"
        title="Chat mode"
      >
        <MessageSquareText className={styles.icon} />
        {!iconOnly ? <span>Chat</span> : null}
      </button>
      <button
        type="button"
        disabled={governDisabled}
        onClick={() => onSelectMode('govern')}
        data-tutor-target-id="desktop.header.govern_tab"
        className={cn(
          'inline-flex items-center whitespace-nowrap font-medium transition-colors',
          iconOnly && 'justify-center px-2',
          styles.button,
          activeMode === 'govern'
            ? 'bg-accent text-foreground ring-1 ring-primary/25'
            : 'text-muted-foreground hover:bg-secondary/60 hover:text-foreground',
          governDisabled && 'cursor-not-allowed opacity-45 hover:bg-transparent hover:text-muted-foreground',
        )}
        aria-label={governDisabled ? 'Finish setup to unlock Govern mode' : 'Govern mode'}
        title={governDisabled ? 'Finish setup to unlock Govern mode' : 'Govern mode'}
      >
        <GovernIcon className={styles.icon} />
        {!iconOnly ? <span>Govern</span> : null}
      </button>
    </div>
  );
}

export function GovernSubmodeSwitcher({
  activeMode,
  onSelectMode,
  allowSwipe = true,
  density = 'roomy',
  iconOnly = false,
  className,
}: {
  activeMode: GovernViewMode;
  onSelectMode: (mode: GovernViewMode) => void;
  allowSwipe?: boolean;
  density?: DesktopHeaderDensity;
  iconOnly?: boolean;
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
            iconOnly && 'justify-center px-2',
            styles.button,
            activeMode === 'swipe'
              ? 'bg-accent text-foreground ring-1 ring-primary/25'
              : 'text-muted-foreground hover:bg-secondary/60 hover:text-foreground',
          )}
          aria-label="Swipe view"
          title="Swipe view"
        >
          <Layers className={styles.icon} />
          {!iconOnly ? <span>Swipe</span> : null}
        </button>
      ) : null}
      <button
        type="button"
        onClick={() => onSelectMode('list')}
        className={cn(
          'inline-flex items-center whitespace-nowrap font-medium transition-colors',
          iconOnly && 'justify-center px-2',
          styles.button,
          activeMode === 'list'
            ? 'bg-accent text-foreground ring-1 ring-primary/25'
            : 'text-muted-foreground hover:bg-secondary/60 hover:text-foreground',
        )}
        aria-label="List view"
        title="List view"
      >
        <LayoutGrid className={styles.icon} />
        {!iconOnly ? <span>List</span> : null}
      </button>
      <button
        type="button"
        onClick={() => onSelectMode('kanban')}
        className={cn(
          'inline-flex items-center whitespace-nowrap font-medium transition-colors',
          iconOnly && 'justify-center px-2',
          styles.button,
          activeMode === 'kanban'
            ? 'bg-accent text-foreground ring-1 ring-primary/25'
            : 'text-muted-foreground hover:bg-secondary/60 hover:text-foreground',
        )}
        aria-label="Board view"
        title="Board view"
      >
        <KanbanSquare className={styles.icon} />
        {!iconOnly ? <span>Board</span> : null}
      </button>
    </div>
  );
}
