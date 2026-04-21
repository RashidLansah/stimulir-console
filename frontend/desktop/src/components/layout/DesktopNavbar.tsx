import type { ReactNode, RefObject } from 'react';
import { PanelRightClose, PanelRightOpen, RefreshCw } from 'lucide-react';
import { BusinessSwitcher } from '@/components/profile/BusinessSwitcher';
import { InboxPopover } from '@/components/inbox/InboxPopover';
import { UserProfile } from '@/components/auth/UserProfile';
import { LiveButton } from '@/components/tasks/WorkerStatusPanel';
import { TaskFilters, type TaskFilterStatusOption, type TaskFiltersState } from '@/components/tasks/TaskFilters';
import { StimulirLogo } from '@/components/brand/StimulirLogo';
import type { DesktopHeaderDensity } from '@/lib/hooks/useDesktopHeaderLayout';
import { cn } from '@/lib/utils';

const STATUS_DOT_CLASS: Record<string, string> = {
  pending: 'bg-yellow-500',
  approved: 'bg-green-500',
  rejected: 'bg-red-500',
  needs_context: 'bg-primary',
};

export interface DesktopNavbarStatusPill {
  id: string;
  label: string;
  count: number;
  active: boolean;
  onClick: () => void;
  activeClassName: string;
  idleClassName: string;
}

export function DesktopNavbarIdentity({
  monthKey,
  density,
  hideSubtitle = false,
}: {
  monthKey: string;
  density: DesktopHeaderDensity;
  hideSubtitle?: boolean;
}) {
  return (
    <div className={cn('flex min-w-0 shrink items-center', density === 'dense' ? 'gap-1.5' : density === 'compact' ? 'gap-2' : 'gap-3')}>
      <div
        className={cn(
          'flex items-center justify-center bg-card shadow-sm ring-1 ring-border',
          density === 'dense' ? 'h-8 w-8 rounded-lg' : 'h-9 w-9 rounded-xl'
        )}
      >
        <StimulirLogo to="/" size={density === 'dense' ? 18 : 22} />
      </div>
      <BusinessSwitcher variant="header" subtitle={monthKey} density={density} hideSubtitle={hideSubtitle} />
    </div>
  );
}

export function DesktopNavbarActionStrip({
  density,
  allowWrap = true,
  showWorkerButton = true,
  showPills = true,
  workerButtonPlacement = 'start',
  compactStatusPills = false,
  iconOnlyFilters = false,
  showFilters = true,
  showRefresh = true,
  workersOpen,
  onToggleWorkers,
  workerButtonRef,
  pills,
  filters,
  filterStatusOptions,
  onChangeFilters,
  filtersOpen,
  onToggleFilters,
  onRefresh,
  refreshing,
  inbox,
  showProfile = true,
  panelToggle,
  leadingExtras,
  trailingExtras,
}: {
  density: DesktopHeaderDensity;
  allowWrap?: boolean;
  showWorkerButton?: boolean;
  showPills?: boolean;
  workerButtonPlacement?: 'start' | 'before-panel-toggle';
  compactStatusPills?: boolean;
  iconOnlyFilters?: boolean;
  showFilters?: boolean;
  showRefresh?: boolean;
  workersOpen: boolean;
  onToggleWorkers: () => void;
  workerButtonRef?: RefObject<HTMLButtonElement | null>;
  pills: DesktopNavbarStatusPill[];
  filters: TaskFiltersState;
  filterStatusOptions?: TaskFilterStatusOption[];
  onChangeFilters: (filters: TaskFiltersState) => void;
  filtersOpen: boolean;
  onToggleFilters: () => void;
  onRefresh: () => void;
  refreshing: boolean;
  inbox?: {
    fallbackTaskId: string | null;
    currentMonthKey: string;
    currentOpsDomain: 'finance' | 'engineering' | 'growth' | 'legal';
    onOpenTask: (taskId: string) => void;
  };
  showProfile?: boolean;
  panelToggle?: {
    isOpen: boolean;
    onToggle: () => void;
  };
  leadingExtras?: ReactNode;
  trailingExtras?: ReactNode;
}) {
  const iconButtonClass = cn(
    'inline-flex items-center justify-center border border-border bg-card text-foreground transition-colors hover:bg-secondary/60 disabled:opacity-50',
    density === 'dense'
      ? 'h-7 w-7 rounded-lg'
      : density === 'compact'
        ? 'h-9 w-9 rounded-xl'
        : 'h-10 w-10 rounded-xl'
  );
  const pillClass =
    density === 'dense'
      ? 'rounded-full border px-1 py-0.5 text-[10px] font-medium whitespace-nowrap transition-colors'
      : density === 'compact'
        ? 'rounded-full border px-1.5 py-0.5 text-[10px] font-medium whitespace-nowrap transition-colors'
        : 'rounded-full border px-2.5 py-1 text-[11px] font-medium whitespace-nowrap transition-colors';
  const renderWorkerButton = () =>
    showWorkerButton ? <LiveButton onClick={onToggleWorkers} isActive={workersOpen} density={density} buttonRef={workerButtonRef} /> : null;
  const showLeadingWorkerButton = workerButtonPlacement === 'start';
  const showWorkerBeforePanelToggle = workerButtonPlacement === 'before-panel-toggle' && Boolean(panelToggle);
  const showTrailingWorkerButton = workerButtonPlacement === 'before-panel-toggle' && !panelToggle;
  const showWorkerDivider =
    showLeadingWorkerButton &&
    showWorkerButton &&
    (showPills || showFilters || showRefresh || Boolean(panelToggle) || Boolean(inbox) || showProfile || Boolean(trailingExtras));

  return (
    <div
      className={cn(
        'flex min-w-0 shrink items-center justify-end overflow-visible',
        density === 'dense' ? 'gap-1' : density === 'compact' ? 'gap-1.5' : 'gap-2',
        allowWrap ? 'flex-wrap' : 'flex-nowrap'
      )}
    >
      {leadingExtras}
      {showLeadingWorkerButton ? renderWorkerButton() : null}
      {showWorkerDivider ? <div className={cn('h-6 w-px bg-border', density === 'dense' && 'hidden')} /> : null}
      {showPills ? (
        <div className="flex shrink-0 items-center gap-1">
          {pills.map((pill) => (
            <button
              key={pill.id}
              type="button"
              onClick={pill.onClick}
              className={cn(pillClass, pill.active ? pill.activeClassName : pill.idleClassName)}
              title={compactStatusPills ? pill.label : undefined}
              aria-label={pill.label}
            >
              {compactStatusPills ? (
                <span className="flex items-center gap-1.5">
                  <span className={cn('h-2 w-2 rounded-full', STATUS_DOT_CLASS[pill.id] ?? 'bg-muted-foreground')} />
                  <span>{pill.count}</span>
                </span>
              ) : (
                <>
                  {pill.count} {pill.label}
                </>
              )}
            </button>
          ))}
        </div>
      ) : null}
      {showFilters ? (
        <TaskFilters
          filters={filters}
          onChange={onChangeFilters}
          isOpen={filtersOpen}
          onToggle={onToggleFilters}
          density={density}
          iconOnly={iconOnlyFilters}
          statusOptions={filterStatusOptions}
        />
      ) : null}
      {showRefresh ? (
        <button type="button" onClick={onRefresh} disabled={refreshing} className={iconButtonClass} title="Refresh task counts">
          <RefreshCw
            className={cn(
              density === 'dense' ? 'h-3.5 w-3.5 text-muted-foreground' : 'h-4 w-4 text-muted-foreground',
              refreshing && 'animate-spin'
            )}
          />
        </button>
      ) : null}
      {showWorkerBeforePanelToggle ? renderWorkerButton() : null}
      {panelToggle ? (
        <button
          type="button"
          onClick={panelToggle.onToggle}
          className={cn(
            iconButtonClass,
            panelToggle.isOpen ? 'bg-accent text-foreground ring-1 ring-primary/25' : undefined
          )}
          title="Toggle detail panel"
        >
          {panelToggle.isOpen ? (
            <PanelRightClose className={density === 'dense' ? 'h-3.5 w-3.5' : 'h-4 w-4'} />
          ) : (
            <PanelRightOpen className={cn(density === 'dense' ? 'h-3.5 w-3.5' : 'h-4 w-4', 'text-muted-foreground')} />
          )}
        </button>
      ) : null}
      {showTrailingWorkerButton ? renderWorkerButton() : null}
      {inbox || showProfile ? <div className={cn('h-6 w-px bg-border', density === 'dense' && 'hidden')} /> : null}
      {inbox ? (
        <InboxPopover
          fallbackTaskId={inbox.fallbackTaskId}
          currentMonthKey={inbox.currentMonthKey}
          currentOpsDomain={inbox.currentOpsDomain}
          onOpenTask={inbox.onOpenTask}
          density={density}
        />
      ) : null}
      {showProfile ? <UserProfile density={density} /> : null}
      {trailingExtras}
    </div>
  );
}
