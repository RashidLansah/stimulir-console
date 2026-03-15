import { useEffect, useMemo, useRef, useState } from 'react';
import { ChevronLeft, ChevronRight, Calendar, ChevronDown } from 'lucide-react';
import type { DesktopHeaderDensity } from '@/lib/hooks/useDesktopHeaderLayout';
import { useScopeStore } from '@/lib/stores/scope-store';
import { cn } from '@/lib/utils';

const MONTHS = [
  'Jan',
  'Feb',
  'Mar',
  'Apr',
  'May',
  'Jun',
  'Jul',
  'Aug',
  'Sep',
  'Oct',
  'Nov',
  'Dec',
];

const MONTH_SELECTOR_DENSITY_STYLES: Record<
  DesktopHeaderDensity,
  {
    container: string;
    navButton: string;
    trigger: string;
    icon: string;
    minWidth: string;
  }
> = {
  roomy: {
    container: 'gap-1 rounded-lg px-1 py-1',
    navButton: 'h-7 w-7 rounded-md',
    trigger: 'gap-2 rounded-md px-3 py-1 text-sm',
    icon: 'h-3.5 w-3.5',
    minWidth: 'min-w-[126px]',
  },
  compact: {
    container: 'gap-0.5 rounded-lg px-0.5 py-0.5',
    navButton: 'h-[26px] w-[26px] rounded-md',
    trigger: 'gap-1.5 rounded-md px-2 py-1 text-[13px]',
    icon: 'h-3.5 w-3.5',
    minWidth: 'min-w-[114px]',
  },
  dense: {
    container: 'gap-0.5 rounded-lg px-0.5 py-0.5',
    navButton: 'h-6 w-6 rounded-md',
    trigger: 'gap-1 rounded-md px-1.5 py-0.5 text-[12px]',
    icon: 'h-3 w-3',
    minWidth: 'min-w-[104px]',
  },
};

export function MonthYearSelector({ density = 'roomy' }: { density?: DesktopHeaderDensity }) {
  const { monthScope, setMonthScope } = useScopeStore();
  const [isPickerOpen, setIsPickerOpen] = useState(false);
  const [draftMonth, setDraftMonth] = useState(monthScope.month);
  const [draftYear, setDraftYear] = useState(monthScope.year);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const styles = MONTH_SELECTOR_DENSITY_STYLES[density];

  const label = useMemo(() => {
    return `${MONTHS[monthScope.month - 1]} ${monthScope.year}`;
  }, [monthScope.month, monthScope.year]);

  const years = useMemo(() => {
    const current = new Date().getFullYear();
    return Array.from({ length: 13 }, (_, i) => current - 6 + i);
  }, []);

  const shift = (delta: number) => {
    const date = new Date(monthScope.year, monthScope.month - 1 + delta, 1);
    setMonthScope({
      year: date.getFullYear(),
      month: date.getMonth() + 1,
    });
    setDraftMonth(date.getMonth() + 1);
    setDraftYear(date.getFullYear());
  };

  const openPicker = () => {
    setDraftMonth(monthScope.month);
    setDraftYear(monthScope.year);
    setIsPickerOpen(true);
  };

  const applyPicker = () => {
    setMonthScope({ year: draftYear, month: draftMonth });
    setIsPickerOpen(false);
  };

  useEffect(() => {
    if (!isPickerOpen) return;

    const handleOutsideClick = (event: MouseEvent) => {
      const target = event.target as Node | null;
      if (!target) return;
      if (containerRef.current && !containerRef.current.contains(target)) {
        setIsPickerOpen(false);
      }
    };

    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setIsPickerOpen(false);
      }
    };

    document.addEventListener('mousedown', handleOutsideClick);
    window.addEventListener('keydown', handleEscape);

    return () => {
      document.removeEventListener('mousedown', handleOutsideClick);
      window.removeEventListener('keydown', handleEscape);
    };
  }, [isPickerOpen]);

  return (
    <div ref={containerRef} className={cn('relative flex shrink-0 items-center border border-border bg-secondary/50', styles.container)}>
      <button
        type="button"
        onClick={() => shift(-1)}
        className={cn('inline-flex items-center justify-center text-muted-foreground hover:bg-card hover:text-foreground', styles.navButton)}
        aria-label="Previous month"
      >
        <ChevronLeft className={styles.icon} />
      </button>
      <button
        type="button"
        onClick={openPicker}
        className={cn('inline-flex items-center justify-center bg-card font-medium text-foreground hover:bg-secondary', styles.trigger, styles.minWidth)}
        aria-label="Open month and year picker"
      >
        <Calendar className={cn('text-muted-foreground', styles.icon)} />
        <span className="whitespace-nowrap">{label}</span>
        <ChevronDown className={cn('text-muted-foreground', styles.icon)} />
      </button>
      <button
        type="button"
        onClick={() => shift(1)}
        className={cn('inline-flex items-center justify-center text-muted-foreground hover:bg-card hover:text-foreground', styles.navButton)}
        aria-label="Next month"
      >
        <ChevronRight className={styles.icon} />
      </button>

      {isPickerOpen && (
        <div className="absolute left-6 top-10 z-50 w-48 rounded-lg border border-border bg-card p-3 shadow-xl">
          <div className="space-y-3">
            <div>
              <label htmlFor="month-picker" className="mb-1 block text-xs font-medium text-muted-foreground">Month</label>
              <select
                id="month-picker"
                value={draftMonth}
                onChange={(e) => setDraftMonth(Number(e.target.value))}
                className="w-full rounded-md border border-border bg-background px-2 py-1.5 text-sm text-foreground"
              >
                {MONTHS.map((month, index) => (
                  <option key={month} value={index + 1}>
                    {month}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="year-picker" className="mb-1 block text-xs font-medium text-muted-foreground">Year</label>
              <select
                id="year-picker"
                value={draftYear}
                onChange={(e) => setDraftYear(Number(e.target.value))}
                className="w-full rounded-md border border-border bg-background px-2 py-1.5 text-sm text-foreground"
              >
                {years.map((year) => (
                  <option key={year} value={year}>
                    {year}
                  </option>
                ))}
              </select>
            </div>

            <div className="flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setIsPickerOpen(false)}
                className="rounded-md px-2 py-1 text-xs text-muted-foreground hover:bg-secondary"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={applyPicker}
                className="rounded-md bg-primary px-2.5 py-1 text-xs font-medium text-primary-foreground"
              >
                Apply
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
