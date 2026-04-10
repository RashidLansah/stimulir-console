import { useState, useRef, useEffect, useMemo } from 'react';
import { useAuth } from '@/lib/auth/auth-context';
import { useLocation, useNavigate } from 'react-router-dom';
import {
  LogOut,
  Settings,
  ChevronDown,
  ShieldAlert,
  CreditCard,
} from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { cn } from '@/lib/utils';
import { readOverlayState, writeOverlayState } from '@/lib/ui/popover-continuity';
import type { DesktopHeaderDensity } from '@/lib/hooks/useDesktopHeaderLayout';
import {
  getActiveImpersonationSession,
  IMPERSONATION_CHANGE_EVENT,
  type ImpersonationSession,
} from '@/lib/auth/impersonation';

export function UserProfile({ density = 'roomy' }: { density?: DesktopHeaderDensity }) {
  const { user, signOut } = useAuth();
  const [isOpen, setIsOpen] = useState(false);
  const [avatarError, setAvatarError] = useState(false);
  const [impersonation, setImpersonation] = useState<ImpersonationSession | null>(() =>
    getActiveImpersonationSession(String((user as any)?.id || '').trim() || null)
  );
  const dropdownRef = useRef<HTMLDivElement>(null);
  const hasRestoredContinuityRef = useRef(false);
  const navigate = useNavigate();
  const location = useLocation();
  const userKey = String((user as any)?.id || user?.email || 'anonymous');
  const continuityKey = useMemo(
    () => `stimulir:popover:user_profile:v1:${userKey}:${location.pathname}`,
    [location.pathname, userKey]
  );
  const avatarUrl = (user as any)?.user_metadata?.avatar_url || (user as any)?.user_metadata?.picture || null;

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

  // Close on click outside
  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target as Node)) {
        setIsOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  useEffect(() => {
    setAvatarError(false);
  }, [avatarUrl]);

  useEffect(() => {
    const syncImpersonation = () => {
      setImpersonation(getActiveImpersonationSession(String((user as any)?.id || '').trim() || null));
    };
    syncImpersonation();
    window.addEventListener('storage', syncImpersonation);
    window.addEventListener(IMPERSONATION_CHANGE_EVENT, syncImpersonation as EventListener);
    return () => {
      window.removeEventListener('storage', syncImpersonation);
      window.removeEventListener(IMPERSONATION_CHANGE_EVENT, syncImpersonation as EventListener);
    };
  }, [user]);

  const handleSignOut = async () => {
    await signOut();
    navigate('/login');
  };

  if (!user) return null;

  const displayedEmail = impersonation?.email || user.email || 'User';
  const displayedAvatarUrl = impersonation ? null : avatarUrl;

  const getInitials = (email: string) => {
    return email.substring(0, 2).toUpperCase();
  };

  return (
    <div className="relative" ref={dropdownRef}>
      <button
        onClick={() => setIsOpen(!isOpen)}
        className={cn(
          'flex items-center transition-colors hover:bg-secondary',
          density === 'dense'
            ? 'gap-1.5 rounded-lg p-1'
            : density === 'compact'
              ? 'gap-1.5 rounded-lg p-1.25'
              : 'gap-2 rounded-lg p-1.5'
        )}
      >
        <div
          className={cn(
            'flex items-center justify-center rounded-full bg-primary/10 text-primary font-medium',
            density === 'dense'
              ? 'h-7 w-7 text-xs'
              : density === 'compact'
                ? 'h-7.5 w-7.5 text-sm'
                : 'h-8 w-8 text-sm'
          )}
        >
          {displayedAvatarUrl && !avatarError ? (
            <img
              src={displayedAvatarUrl}
              alt="Avatar"
              className="w-full h-full rounded-full object-cover"
              onError={() => setAvatarError(true)}
            />
          ) : (
            getInitials(displayedEmail)
          )}
        </div>
        <ChevronDown
          className={cn(
            density === 'dense' ? 'w-3.5 h-3.5' : 'w-4 h-4',
            'text-muted-foreground transition-transform',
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
            className="absolute right-0 mt-2 w-56 bg-card border border-border rounded-xl shadow-lg z-50 overflow-hidden"
          >
            <div className="p-4 border-b border-border bg-secondary/30">
              <div className="flex items-center gap-2">
                <p className="font-medium text-foreground truncate">{displayedEmail}</p>
                {(user as any).is_superadmin && (
                  <span className="px-1.5 py-0.5 bg-primary text-[10px] text-primary-foreground rounded-full font-bold uppercase">
                    Admin
                  </span>
                )}
                {impersonation && (
                  <span className="px-1.5 py-0.5 bg-amber-100 text-[10px] text-amber-700 rounded-full font-bold uppercase">
                    Viewing As
                  </span>
                )}
              </div>
              <p className="text-xs text-muted-foreground mt-0.5">
                {impersonation ? `Signed in as ${user.email}` : 'Plan & Credits'}
              </p>
            </div>

            <div className="p-1">
              {(user as any).is_superadmin && (
                <button
                  onClick={() => { setIsOpen(false); navigate('/admin/businesses'); }}
                  className="w-full flex items-center gap-2 px-3 py-2 text-sm text-primary font-bold hover:bg-primary/5 rounded-lg transition-colors"
                >
                  <ShieldAlert className="w-4 h-4" />
                  Overlord Dashboard
                </button>
              )}
              <button
                onClick={() => { setIsOpen(false); navigate('/profiles'); }}
                className="w-full flex items-center gap-2 px-3 py-2 text-sm text-foreground hover:bg-secondary rounded-lg transition-colors"
              >
                <Settings className="w-4 h-4 text-muted-foreground" />
                Business Settings
              </button>
              <button
                onClick={() => { setIsOpen(false); navigate('/profiles?tab=billing'); }}
                className="w-full flex items-center gap-2 px-3 py-2 text-sm text-foreground hover:bg-secondary rounded-lg transition-colors"
              >
                <CreditCard className="w-4 h-4 text-muted-foreground" />
                Billing & Credits
              </button>
            </div>

            <div className="p-1 border-t border-border mt-1">
              <button
                onClick={handleSignOut}
                className="w-full flex items-center gap-2 px-3 py-2 text-sm text-destructive hover:bg-destructive/10 rounded-lg transition-colors"
              >
                <LogOut className="w-4 h-4" />
                Sign Out
              </button>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
