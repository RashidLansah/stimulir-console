import React, { useState, useRef, useEffect, useMemo } from 'react';
import { useBusiness } from '@/lib/business-context';
import {
  Building2,
  ChevronDown,
  Plus,
  Check,
  LayoutDashboard,
  BriefcaseBusiness,
  Wrench
} from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { cn } from '@/lib/utils';
import { useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '@/lib/auth/auth-context';
import { useIsMobile } from '@/lib/hooks/useIsMobile';
import { readOverlayState, writeOverlayState } from '@/lib/ui/popover-continuity';

type BusinessSwitcherVariant = 'default' | 'header';

export function BusinessSwitcher({
  variant = 'default',
  subtitle,
  mobileMode = 'dropdown',
}: {
  variant?: BusinessSwitcherVariant;
  subtitle?: string;
  mobileMode?: 'dropdown' | 'navigate';
}) {
  const { activeProfile, profiles, setActiveProfile, loading } = useBusiness();
  const { user } = useAuth();
  const [isOpen, setIsOpen] = useState(false);
  const dropdownRef = useRef<HTMLDivElement>(null);
  const hasRestoredContinuityRef = useRef(false);
  const navigate = useNavigate();
  const location = useLocation();
  const isMobile = useIsMobile();
  const continuityKey = useMemo(
    () => `stimulir:popover:business_switcher:v1:${variant}:${location.pathname}`,
    [location.pathname, variant]
  );

  useEffect(() => {
    const persisted = readOverlayState<{ is_open?: boolean }>(continuityKey);
    if (persisted) {
      setIsOpen(Boolean(persisted.is_open));
    }
    hasRestoredContinuityRef.current = true;
  }, [continuityKey]);

  useEffect(() => {
    if (!hasRestoredContinuityRef.current) return;
    writeOverlayState(continuityKey, {
      is_open: isOpen,
    });
  }, [continuityKey, isOpen]);

  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target as Node)) {
        setIsOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  if (loading && !activeProfile) {
    return (
      <div
        className={cn(
          'animate-pulse bg-secondary/50',
          variant === 'header' ? 'h-11 w-56 rounded-xl' : 'h-10 w-48 rounded-lg'
        )}
      />
    );
  }

  const isHeader = variant === 'header';
   const resolvedSubtitle = subtitle ?? activeProfile?.industry ?? 'Accounting';
  const isOverlord = Boolean((user as any)?.is_superadmin);
  const growthEnabled = import.meta.env.VITE_ENABLE_GROWTH_OPS === 'true';
  const activeOp = (() => {
    if (location.pathname.startsWith('/ops/growth')) return 'growth';
    if (location.pathname.startsWith('/ops/engineering')) return 'engineering';
    if (location.pathname.startsWith('/ops/finance')) return 'finance';
    try {
      const last = localStorage.getItem('stimulir_last_ops_domain');
      if (last === 'finance') return 'finance';
      if (!isOverlord) return 'finance';
      if (last === 'engineering') return 'engineering';
      if (last === 'growth') return growthEnabled ? 'growth' : 'finance';
    } catch {
      // ignore
    }
    return 'finance';
  })();

  const openMobileBusinessSettings = () => {
    const base = `/ops/${activeOp}`;
    setIsOpen(false);
    navigate(`${base}/more?section=business`);
  };

  const openFinanceOps = () => {
    const month = new URLSearchParams(location.search).get('month');
    const target = month ? `/ops/finance?month=${month}` : '/ops/finance';
    setIsOpen(false);
    navigate(target);
  };

  const openEngineeringOps = () => {
    const month = new URLSearchParams(location.search).get('month');
    const target = month ? `/ops/engineering?month=${month}` : '/ops/engineering';
    setIsOpen(false);
    navigate(target);
  };

  const openGrowthOps = () => {
    const enabled = import.meta.env.VITE_ENABLE_GROWTH_OPS === 'true';
    const month = new URLSearchParams(location.search).get('month');
    const target = enabled
      ? (month ? `/ops/growth?month=${month}` : '/ops/growth')
      : '/admin/growth';
    setIsOpen(false);
    navigate(target);
  };

  return (
    <div className="relative" ref={dropdownRef}>
      <button
        onClick={() => {
          if (isMobile && isHeader && mobileMode === 'navigate') {
            openMobileBusinessSettings();
            return;
          }
          setIsOpen(!isOpen);
        }}
        className={cn(
          'group flex items-center transition-colors',
          isHeader
            ? 'gap-3 rounded-xl border border-border bg-card px-3 py-2 hover:bg-secondary/60'
            : 'gap-2 rounded-lg border border-transparent px-2 py-1.5 hover:border-border hover:bg-secondary sm:gap-3 sm:px-3 sm:py-2'
        )}
      >
        {!isHeader ? (
          <div className="flex h-7 w-7 flex-shrink-0 items-center justify-center rounded bg-primary/10 text-primary sm:h-8 sm:w-8">
            <Building2 className="h-4 w-4 sm:h-5 sm:w-5" />
          </div>
        ) : null}

         <div className={cn('min-w-0 text-left', isHeader ? 'block' : 'hidden sm:block')}>
           <p
            className={cn(
              'truncate font-semibold text-foreground',
              isHeader ? 'text-sm leading-tight' : 'max-w-[100px] text-sm leading-none lg:max-w-[120px]'
            )}
           >
             {activeProfile?.name || 'Select Business'}
           </p>
           {resolvedSubtitle ? (
             <p
               className={cn(
                 'mt-1 truncate text-muted-foreground',
                 isHeader ? 'text-[11px] leading-none' : 'text-[10px] font-bold uppercase tracking-wider'
               )}
             >
               {resolvedSubtitle}
             </p>
           ) : null}
         </div>

        <ChevronDown
          className={cn(
            'h-4 w-4 flex-shrink-0 transition-transform',
            isHeader ? 'text-muted-foreground/80 group-hover:text-foreground' : 'text-muted-foreground',
            isOpen && 'rotate-180'
          )}
        />
      </button>

      <AnimatePresence>
        {isOpen && (
          <motion.div
            initial={{ opacity: 0, y: 10, scale: 0.95 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 10, scale: 0.95 }}
            transition={{ duration: 0.1 }}
            className="absolute left-0 mt-2 w-[min(16rem,calc(100vw-24px))] bg-card border border-border rounded-xl shadow-lg z-50 overflow-hidden"
          >
            <div className="p-2 border-b border-border bg-secondary/30">
              <p className="text-[10px] font-bold text-muted-foreground px-2 py-1 uppercase tracking-wider">
                Your Businesses
              </p>
            </div>

            <div className="p-1 max-h-[300px] overflow-y-auto">
              {profiles.map((profile) => (
                <button
                  key={profile.id}
                  onClick={() => {
                    setActiveProfile(profile);
                    setIsOpen(false);
                  }}
                  className={cn(
                    "w-full flex items-center gap-3 px-3 py-2 text-sm rounded-lg transition-colors",
                    activeProfile?.id === profile.id
                      ? "bg-primary/5 text-primary"
                      : "text-foreground hover:bg-secondary"
                  )}
                >
                  <div className={cn(
                    "w-8 h-8 rounded flex items-center justify-center",
                    activeProfile?.id === profile.id ? "bg-primary/20" : "bg-secondary"
                  )}>
                    <Building2 className="w-4 h-4" />
                  </div>
                  <span className="flex-1 text-left font-medium truncate">{profile.name}</span>
                  {activeProfile?.id === profile.id && <Check className="w-4 h-4" />}
                </button>
              ))}

              {profiles.length === 0 && (
                <p className="text-sm text-muted-foreground p-4 text-center">
                  No businesses found.
                </p>
              )}
            </div>

            <div className="p-2 border-t border-border bg-secondary/20">
              <p className="px-2 py-1 text-[10px] font-bold uppercase tracking-wider text-muted-foreground">
                Operations
              </p>
              <div className="space-y-1">
                <button
                  onClick={openFinanceOps}
                  className={cn(
                    'flex w-full items-center gap-2 rounded-lg px-3 py-2 text-sm transition-colors',
                    activeOp === 'finance'
                      ? 'bg-primary/10 text-foreground'
                      : 'text-foreground hover:bg-secondary'
                  )}
                >
                  <BriefcaseBusiness className="h-4 w-4 text-primary" />
                  <span className="flex-1 text-left">Finance</span>
                  {activeOp === 'finance' ? <Check className="h-4 w-4" /> : null}
                </button>
                {isOverlord ? (
                  <button
                    onClick={openEngineeringOps}
                    className={cn(
                      'flex w-full items-center gap-2 rounded-lg px-3 py-2 text-sm transition-colors',
                      activeOp === 'engineering'
                        ? 'bg-primary/10 text-foreground'
                        : 'text-foreground hover:bg-secondary'
                    )}
                  >
                    <Wrench className="h-4 w-4 text-primary" />
                    <span className="flex-1 text-left">Engineering</span>
                    {activeOp === 'engineering' ? <Check className="h-4 w-4" /> : null}
                  </button>
                ) : null}
                {isOverlord ? (
                  <button
                    onClick={openGrowthOps}
                    className={cn(
                      'flex w-full items-center gap-2 rounded-lg px-3 py-2 text-sm transition-colors',
                      activeOp === 'growth'
                        ? 'bg-primary/10 text-foreground'
                        : 'text-foreground hover:bg-secondary'
                    )}
                  >
                    <LayoutDashboard className="h-4 w-4 text-primary" />
                    <span className="flex-1 text-left">Growth</span>
                    {activeOp === 'growth' ? <Check className="h-4 w-4" /> : null}
                  </button>
                ) : null}
              </div>
            </div>

            <div className="p-1 border-t border-border mt-1">
              <button
                onClick={() => {
                  setIsOpen(false);
                  navigate('/profiles');
                }}
                className="w-full flex items-center gap-2 px-3 py-2 text-sm text-foreground hover:bg-secondary rounded-lg transition-colors"
              >
                <LayoutDashboard className="w-4 h-4 text-muted-foreground" />
                Manage All Profiles
              </button>
              <button
                onClick={() => {
                  setIsOpen(false);
                  navigate('/profiles'); // Open creation flow
                }}
                className="w-full flex items-center gap-2 px-3 py-2 text-sm text-primary hover:bg-primary/5 rounded-lg transition-colors"
              >
                <Plus className="w-4 h-4" />
                Add New Business
              </button>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
