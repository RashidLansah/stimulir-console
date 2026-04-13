import React, { useState, useRef, useEffect, useMemo } from 'react';
import { publishOpsDomainContext, useBusiness } from '@/lib/business-context';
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
import type { DesktopHeaderDensity } from '@/lib/hooks/useDesktopHeaderLayout';
import { useLocation, useNavigate } from 'react-router-dom';
import { useIsMobile } from '@/lib/hooks/useIsMobile';
import { readOverlayState, writeOverlayState } from '@/lib/ui/popover-continuity';
import { type OpsWorkspace, useBusinessAiAccess } from '@/lib/hooks/useBusinessAiAccess';
import { Badge } from '@/components/ui/badge';
import { getOpsChatPath, writeLastOpsPrimaryMode } from '@/lib/ops/routing';
import { reportDomainSwitched } from '@/lib/tutor/use-tutor-completion';

type BusinessSwitcherVariant = 'default' | 'header';

const HEADER_DENSITY_STYLES: Record<
  DesktopHeaderDensity,
  {
    shell: string;
    title: string;
    subtitle: string;
    controlWidth: string;
    chevron: string;
  }
> = {
  roomy: {
    shell: 'gap-3 rounded-xl px-3 py-2',
    title: 'text-sm leading-tight',
    subtitle: 'text-[11px] leading-none',
    controlWidth: 'w-[clamp(7rem,11vw,11rem)]',
    chevron: 'h-4 w-4',
  },
  compact: {
    shell: 'gap-2 rounded-xl px-2.5 py-1.5',
    title: 'text-[13px] leading-tight',
    subtitle: 'text-[10px] leading-none',
    controlWidth: 'w-[clamp(5.75rem,9vw,8rem)]',
    chevron: 'h-3.5 w-3.5',
  },
  dense: {
    shell: 'gap-1 rounded-lg px-1.5 py-1',
    title: 'text-[12px] leading-tight',
    subtitle: 'text-[10px] leading-none',
    controlWidth: 'w-[clamp(4.5rem,7vw,6.25rem)]',
    chevron: 'h-3 w-3',
  },
};

export function BusinessSwitcher({
  variant = 'default',
  subtitle,
  mobileMode = 'dropdown',
  density = 'roomy',
  hideSubtitle = false,
}: {
  variant?: BusinessSwitcherVariant;
  subtitle?: string;
  mobileMode?: 'dropdown' | 'navigate';
  density?: DesktopHeaderDensity;
  hideSubtitle?: boolean;
}) {
  const { activeProfile, profiles, setActiveProfile, loading } = useBusiness();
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

  const isHeader = variant === 'header';
  const headerStyles = HEADER_DENSITY_STYLES[density];
  const resolvedSubtitle = subtitle ?? activeProfile?.industry ?? 'Accounting';
  const { availableWorkspaceDomains, defaultWorkspace, getWorkspace } = useBusinessAiAccess();

  const operationOptions = useMemo(() => {
    const ordered: OpsWorkspace[] = ['finance', 'engineering', 'growth'];
    const allowed = new Set(availableWorkspaceDomains);
    return ordered
      .filter((key) => allowed.has(key))
      .map((key) => {
        const workspaceRow = getWorkspace(key);
        if (key === 'engineering') {
          return {
            key,
            label: 'Engineering',
            icon: Wrench,
            preview: Boolean(workspaceRow?.is_preview),
          };
        }
        if (key === 'growth') {
          return {
            key,
            label: 'Growth',
            icon: LayoutDashboard,
            preview: Boolean(workspaceRow?.is_preview),
          };
        }
        return {
          key,
          label: 'Finance',
          icon: BriefcaseBusiness,
          preview: Boolean(workspaceRow?.is_preview),
        };
      });
  }, [availableWorkspaceDomains, getWorkspace]);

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

  const activeOp = (() => {
    const fromPath = location.pathname.match(/^\/(?:ops|mobile)\/(finance|engineering|growth)(?:\/|$)/)?.[1];
    if (fromPath === 'finance' || fromPath === 'engineering' || fromPath === 'growth') {
      if (operationOptions.some((entry) => entry.key === fromPath)) {
        return fromPath;
      }
    }
    try {
      const last = localStorage.getItem('stimulir_last_ops_domain');
      if (
        (last === 'finance' || last === 'engineering' || last === 'growth') &&
        operationOptions.some((entry) => entry.key === last)
      ) {
        return last;
      }
    } catch {
      // ignore
    }
    return defaultWorkspace;
  })();

  const openMobileBusinessSettings = () => {
    const rootPrefix = location.pathname.startsWith('/mobile/') ? '/mobile' : '/ops';
    const base = `${rootPrefix}/${activeOp}`;
    setIsOpen(false);
    navigate(`${base}/more?section=business`);
  };

  const buildFreshChatToken = (domain: OpsWorkspace, profileId: string | null | undefined, month: string | null) =>
    [domain, profileId || 'none', month || 'none'].join(':');

  const openOps = (domain: OpsWorkspace) => {
    const rootPrefix = location.pathname.startsWith('/mobile/') ? '/mobile' : '/ops';
    const month = new URLSearchParams(location.search).get('month');
    const basePath = `${rootPrefix}/${domain}`;
    publishOpsDomainContext(domain, { basePath });
    const target =
      rootPrefix === '/mobile'
        ? month
          ? `${basePath}/inbox/new?month=${month}`
          : `${basePath}/inbox/new`
        : getOpsChatPath(domain, {
            monthKey: month || undefined,
            freshToken: buildFreshChatToken(domain, activeProfile?.id, month),
          });
    writeLastOpsPrimaryMode(domain, 'chat', activeProfile?.id, month || undefined);

    // Report tutor completion when user switches between domains
    if (activeProfile?.id) {
      reportDomainSwitched(activeProfile.id);
    }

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
            ? cn('border border-border bg-card hover:bg-secondary/60', headerStyles.shell, headerStyles.controlWidth)
            : 'gap-2 rounded-lg border border-transparent px-2 py-1.5 hover:border-border hover:bg-secondary sm:gap-3 sm:px-3 sm:py-2'
        )}
      >
        {!isHeader ? (
          <div className="flex h-7 w-7 flex-shrink-0 items-center justify-center rounded bg-primary/10 text-primary sm:h-8 sm:w-8">
            <Building2 className="h-4 w-4 sm:h-5 sm:w-5" />
          </div>
        ) : null}

         <div className={cn('min-w-0 flex-1 text-left', isHeader ? 'block' : 'hidden sm:block')}>
           <p
            className={cn(
              'truncate font-semibold text-foreground',
              isHeader ? headerStyles.title : 'max-w-[100px] text-sm leading-none lg:max-w-[120px]'
            )}
           >
             {activeProfile?.name || 'Select Business'}
           </p>
           {!hideSubtitle && resolvedSubtitle ? (
             <p
               className={cn(
                 'mt-1 truncate text-muted-foreground',
                 isHeader ? headerStyles.subtitle : 'text-[10px] font-bold uppercase tracking-wider'
               )}
             >
               {resolvedSubtitle}
             </p>
           ) : null}
         </div>

        <ChevronDown
          className={cn(
            'flex-shrink-0 transition-transform',
            isHeader ? headerStyles.chevron : 'h-4 w-4',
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
                    // Navigate to a fresh chat so the user doesn't land on
                    // a stale session from the previous profile.
                    if (profile.id !== activeProfile?.id) {
                      const rootPrefix = location.pathname.startsWith('/mobile/') ? '/mobile' : '/ops';
                      const month = new URLSearchParams(location.search).get('month');
                      const target =
                        rootPrefix === '/mobile'
                          ? `${rootPrefix}/${activeOp}/inbox/new${month ? `?month=${month}` : ''}`
                          : getOpsChatPath(activeOp as any, {
                              monthKey: month || undefined,
                              freshToken: buildFreshChatToken(activeOp as any, profile.id, month),
                            });
                      navigate(target);
                    }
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

            <div className="p-2 border-t border-border bg-secondary/20" data-tutor-target-id="business.switcher.domain">
              <p className="px-2 py-1 text-[10px] font-bold uppercase tracking-wider text-muted-foreground">
                Operations
              </p>
              <div className="space-y-1">
                {operationOptions.map((option) => {
                  const Icon = option.icon;
                  return (
                    <button
                      key={option.key}
                      onClick={() => openOps(option.key)}
                      className={cn(
                        'flex w-full items-center gap-2 rounded-lg px-3 py-2 text-sm transition-colors',
                        activeOp === option.key
                          ? 'bg-primary/10 text-foreground'
                          : 'text-foreground hover:bg-secondary'
                      )}
                    >
                      <Icon className="h-4 w-4 text-primary" />
                      <span className="flex flex-1 items-center gap-2 text-left">
                        <span>{option.label}</span>
                        {option.preview ? (
                          <Badge
                            variant="secondary"
                            className="border-border bg-secondary/50 px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground"
                          >
                            Preview
                          </Badge>
                        ) : null}
                      </span>
                      {activeOp === option.key ? <Check className="h-4 w-4" /> : null}
                    </button>
                  );
                })}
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
