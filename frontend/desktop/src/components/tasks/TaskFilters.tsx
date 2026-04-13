import React from 'react';
import { cn } from '@/lib/utils';
import { Filter, X, TrendingUp, TrendingDown, Minus, FileText, Receipt, RefreshCw, Banknote } from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { useEffect, useRef } from 'react';
import type { DesktopHeaderDensity } from '@/lib/hooks/useDesktopHeaderLayout';

export interface TaskFiltersState {
  status: string[];
  type: string[];
  confidenceRange: [number, number];
}

export interface TaskFilterStatusOption {
  value: string;
  label: string;
  color: string;
}

interface TaskFiltersProps {
  filters: TaskFiltersState;
  onChange: (filters: TaskFiltersState) => void;
  isOpen: boolean;
  onToggle: () => void;
  density?: DesktopHeaderDensity;
  iconOnly?: boolean;
  statusOptions?: TaskFilterStatusOption[];
}

const FILTER_BUTTON_DENSITY_STYLES: Record<
  DesktopHeaderDensity,
  {
    button: string;
    icon: string;
    text: string;
  }
> = {
  roomy: {
    button: 'gap-2 px-3 py-2 rounded-xl',
    icon: 'w-4 h-4',
    text: 'text-sm',
  },
  compact: {
    button: 'gap-1.5 px-2.5 py-1.5 rounded-xl',
    icon: 'w-4 h-4',
    text: 'text-[13px]',
  },
  dense: {
    button: 'gap-1.5 px-2 py-1.5 rounded-lg',
    icon: 'w-3.5 h-3.5',
    text: 'text-[12px]',
  },
};

const STATUS_OPTIONS: TaskFilterStatusOption[] = [
  { value: 'pending', label: 'Pending', color: 'bg-yellow-100 text-yellow-800 border-yellow-200' },
  { value: 'approved', label: 'Approved', color: 'bg-green-100 text-green-800 border-green-200' },
  { value: 'rejected', label: 'Rejected', color: 'bg-red-100 text-red-800 border-red-200' },
  {
    value: 'needs_context',
    label: 'Needs Context',
    color: 'bg-[hsl(var(--accent,28_30%_95%))] text-primary border-primary/30',
  },
];

const TYPE_OPTIONS = [
  { value: 'invoice', label: 'Invoice', icon: FileText, color: 'bg-blue-100 text-blue-700' },
  { value: 'expense', label: 'Expense', icon: Receipt, color: 'bg-purple-100 text-purple-700' },
  { value: 'reconciliation', label: 'Reconciliation', icon: RefreshCw, color: 'bg-orange-100 text-orange-700' },
  { value: 'bank_transaction', label: 'Bank Transaction', icon: Banknote, color: 'bg-emerald-100 text-emerald-700' },
];

const CONFIDENCE_RANGES = [
  { label: 'High (90-100%)', min: 90, max: 100, icon: TrendingUp, color: 'text-green-600' },
  { label: 'Medium (70-89%)', min: 70, max: 89, icon: Minus, color: 'text-yellow-600' },
  { label: 'Low (50-69%)', min: 50, max: 69, icon: TrendingDown, color: 'text-orange-600' },
  { label: 'Very Low (<50%)', min: 0, max: 49, icon: TrendingDown, color: 'text-red-600' },
];

export function TaskFilters({
  filters,
  onChange,
  isOpen,
  onToggle,
  density = 'roomy',
  iconOnly = false,
  statusOptions,
}: TaskFiltersProps) {
  const activeFiltersCount =
    filters.status.length +
    filters.type.length +
    (filters.confidenceRange[0] > 0 || filters.confidenceRange[1] < 100 ? 1 : 0);
  const panelRef = useRef<HTMLDivElement | null>(null);
  const toggleRef = useRef<HTMLButtonElement | null>(null);
  const buttonStyles = FILTER_BUTTON_DENSITY_STYLES[density];
  const resolvedStatusOptions = statusOptions ?? STATUS_OPTIONS;

  useEffect(() => {
    if (!isOpen) return;

    const handlePointerDown = (event: PointerEvent) => {
      const target = event.target as Node | null;
      if (!target) return;
      const panel = panelRef.current;
      const toggle = toggleRef.current;
      if (panel?.contains(target) || toggle?.contains(target)) return;
      onToggle();
    };

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        onToggle();
      }
    };

    document.addEventListener('pointerdown', handlePointerDown);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [isOpen, onToggle]);

  const toggleStatus = (status: string) => {
    const newStatus = filters.status.includes(status)
      ? filters.status.filter(s => s !== status)
      : [...filters.status, status];
    onChange({ ...filters, status: newStatus });
  };

  const toggleType = (type: string) => {
    const newType = filters.type.includes(type)
      ? filters.type.filter(t => t !== type)
      : [...filters.type, type];
    onChange({ ...filters, type: newType });
  };

  const setConfidenceRange = (min: number, max: number) => {
    const currentMatch = filters.confidenceRange[0] === min && filters.confidenceRange[1] === max;
    if (currentMatch) {
      onChange({ ...filters, confidenceRange: [0, 100] });
    } else {
      onChange({ ...filters, confidenceRange: [min, max] });
    }
  };

  const clearAll = () => {
    onChange({ status: [], type: [], confidenceRange: [0, 100] });
  };

  return (
    <div className="relative shrink-0">
      {/* Filter Toggle Button */}
      <button
        ref={toggleRef}
        onClick={onToggle}
        type="button"
        title="Filters"
        aria-label="Filters"
        className={cn(
          'flex shrink-0 items-center whitespace-nowrap border border-border bg-card transition-colors',
          buttonStyles.button,
          isOpen ? "bg-accent text-foreground border-primary/25" : "text-foreground hover:bg-secondary/60"
        )}
      >
        <Filter className={cn(buttonStyles.icon, isOpen && "text-primary")} />
        {!iconOnly ? <span className={cn('font-medium', buttonStyles.text)}>Filters</span> : null}
        {activeFiltersCount > 0 && (
          <span className="px-2 py-0.5 text-xs font-bold rounded-full bg-accent text-accent-foreground">
            {activeFiltersCount}
          </span>
        )}
      </button>

      {/* Filter Panel */}
      <AnimatePresence>
        {isOpen && (
            <motion.div
              ref={panelRef}
              initial={{ opacity: 0, y: -10, scale: 0.95 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: -10, scale: 0.95 }}
              transition={{ duration: 0.15 }}
              className="absolute right-0 top-12 w-80 bg-card border border-border rounded-xl shadow-xl z-50 overflow-hidden"
            >

            <div className="p-4 border-b border-border flex items-center justify-between">
              <h3 className="font-semibold text-foreground">Filter Tasks</h3>
              {activeFiltersCount > 0 && (
                <button
                  onClick={clearAll}
                  className="text-sm text-muted-foreground hover:text-foreground flex items-center gap-1"
                >
                  <X className="w-3 h-3" />
                  Clear all
                </button>
              )}
            </div>

            <div className="p-4 space-y-5">
              {/* Status Filter */}
              <div>
                <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider mb-2 block">
                  Status
                </label>
                <div className="flex flex-wrap gap-2">
                  <button
                    onClick={() => onChange({ ...filters, status: [] })}
                    className={cn(
                      "px-3 py-1.5 text-sm rounded-full border transition-all",
                      filters.status.length === 0
                        ? "bg-gray-100 text-gray-800 border-gray-300 font-medium"
                        : "bg-secondary text-muted-foreground border-transparent hover:border-border"
                    )}
                  >
                    All
                  </button>
                  {resolvedStatusOptions.map(option => (
                    <button
                      key={option.value}
                      onClick={() => toggleStatus(option.value)}
                      className={cn(
                        "px-3 py-1.5 text-sm rounded-full border transition-all",
                        filters.status.includes(option.value)
                          ? option.color + " border-current font-medium"
                          : "bg-secondary text-muted-foreground border-transparent hover:border-border"
                      )}
                    >
                      {option.label}
                    </button>
                  ))}
                </div>
              </div>

              {/* Type Filter */}
              <div>
                <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider mb-2 block">
                  Type
                </label>
                <div className="flex flex-wrap gap-2">
                  {TYPE_OPTIONS.map(option => {
                    const Icon = option.icon;
                    return (
                      <button
                        key={option.value}
                        onClick={() => toggleType(option.value)}
                        className={cn(
                          "flex items-center gap-2 px-3 py-1.5 text-sm rounded-full border transition-all",
                          filters.type.includes(option.value)
                            ? option.color + " border-current font-medium"
                            : "bg-secondary text-muted-foreground border-transparent hover:border-border"
                        )}
                      >
                        <Icon className="w-3.5 h-3.5" />
                        {option.label}
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Confidence Filter */}
              <div>
                <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider mb-2 block">
                  Confidence Level
                </label>
                <div className="space-y-2">
                  {CONFIDENCE_RANGES.map(range => {
                    const Icon = range.icon;
                    const isActive = filters.confidenceRange[0] === range.min && filters.confidenceRange[1] === range.max;
                    return (
                      <button
                        key={range.label}
                        onClick={() => setConfidenceRange(range.min, range.max)}
                        className={cn(
                          "w-full flex items-center gap-3 px-3 py-2 rounded-lg border transition-all text-left",
                          isActive
                            ? "bg-primary/10 border-primary text-primary"
                            : "bg-secondary/50 border-transparent hover:border-border"
                        )}
                      >
                        <Icon className={cn("w-4 h-4", isActive ? "text-primary" : range.color)} />
                        <span className="text-sm">{range.label}</span>
                      </button>
                    );
                  })}
                </div>
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
