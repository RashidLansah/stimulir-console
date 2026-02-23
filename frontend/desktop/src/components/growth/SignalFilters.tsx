import React from 'react';
import { cn } from '@/lib/utils';
import { Filter, X } from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { useEffect, useRef } from 'react';

export interface SignalFiltersState {
  status: string[];
  platforms: string[];
}

interface SignalFiltersProps {
  filters: SignalFiltersState;
  onChange: (filters: SignalFiltersState) => void;
  isOpen: boolean;
  onToggle: () => void;
}

const STATUS_OPTIONS = [
  { value: 'new', label: 'New', color: 'bg-white text-blue-800 border-blue-300' },
  { value: 'qualified', label: 'Qualified', color: 'bg-white text-green-800 border-green-300' },
  { value: 'dismissed', label: 'Dismissed', color: 'bg-white text-slate-700 border-slate-300' },
];

const PLATFORM_OPTIONS = [
  { value: 'web_search', label: 'Web Search', icon: '🌐', color: 'bg-white text-sky-700 border-sky-300' },
  { value: 'people', label: 'People', icon: '👤', color: 'bg-white text-violet-700 border-violet-300' },
  { value: 'company', label: 'Company', icon: '🏢', color: 'bg-white text-emerald-700 border-emerald-300' },
  { value: 'reddit', label: 'Reddit', icon: '🟠', color: 'bg-white text-orange-700 border-orange-300' },
  { value: 'linkedin', label: 'LinkedIn', icon: '🔵', color: 'bg-white text-blue-700 border-blue-300' },
  { value: 'twitter_x', label: 'Twitter/X', icon: '⚫', color: 'bg-white text-slate-700 border-slate-300' },
  { value: 'hackernews', label: 'Hacker News', icon: '🟡', color: 'bg-white text-amber-700 border-amber-300' },
  { value: 'instagram', label: 'Instagram', icon: '🟣', color: 'bg-white text-pink-700 border-pink-300' },
  { value: 'producthunt', label: 'Product Hunt', icon: '🔶', color: 'bg-white text-orange-700 border-orange-300' },
  { value: 'substack', label: 'Substack', icon: '📰', color: 'bg-white text-amber-700 border-amber-300' },
];

export function SignalFilters({ filters, onChange, isOpen, onToggle }: SignalFiltersProps) {
  const activeFiltersCount = filters.status.length + filters.platforms.length;
  const panelRef = useRef<HTMLDivElement | null>(null);
  const toggleRef = useRef<HTMLButtonElement | null>(null);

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

  const togglePlatform = (platform: string) => {
    const newPlatforms = filters.platforms.includes(platform)
      ? filters.platforms.filter(p => p !== platform)
      : [...filters.platforms, platform];
    onChange({ ...filters, platforms: newPlatforms });
  };

  const clearAll = () => {
    onChange({ status: [], platforms: [] });
  };

  return (
    <div className="relative">
      {/* Filter Toggle Button */}
      <button
        ref={toggleRef}
        onClick={onToggle}
        className={cn(
          "flex items-center gap-2 px-3 py-2 rounded-lg border transition-all",
          isOpen ? "bg-primary text-primary-foreground border-primary" : "bg-card hover:bg-secondary border-border"
        )}
      >
        <Filter className="w-4 h-4" />
        <span className="text-sm font-medium">Filters</span>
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
              <h3 className="font-semibold text-foreground">Filter Signals</h3>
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
                        ? "bg-white text-slate-800 border-slate-400 font-medium"
                        : "bg-secondary text-muted-foreground border-transparent hover:border-border"
                    )}
                  >
                    All
                  </button>
                  {STATUS_OPTIONS.map(option => (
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

              {/* Platform Filter */}
              <div>
                <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider mb-2 block">
                  Platform
                </label>
                <div className="flex flex-wrap gap-2">
                  <button
                    onClick={() => onChange({ ...filters, platforms: [] })}
                    className={cn(
                      "px-3 py-1.5 text-sm rounded-full border transition-all",
                      filters.platforms.length === 0
                        ? "bg-white text-slate-800 border-slate-400 font-medium"
                        : "bg-secondary text-muted-foreground border-transparent hover:border-border"
                    )}
                  >
                    All
                  </button>
                  {PLATFORM_OPTIONS.map(option => (
                    <button
                      key={option.value}
                      onClick={() => togglePlatform(option.value)}
                      className={cn(
                        "flex items-center gap-1.5 px-3 py-1.5 text-sm rounded-full border transition-all",
                        filters.platforms.includes(option.value)
                          ? option.color + " border-current font-medium"
                          : "bg-secondary text-muted-foreground border-transparent hover:border-border"
                      )}
                    >
                      <span>{option.icon}</span>
                      {option.label}
                    </button>
                  ))}
                </div>
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
