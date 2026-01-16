import { useState, useRef, useEffect } from 'react';
import { useAuth } from '@/lib/auth/auth-context';
import { useNavigate } from 'react-router-dom';
import { 
  LogOut, 
  User as UserIcon, 
  Settings, 
  ChevronDown,
  ShieldAlert
} from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { cn } from '@/lib/utils';

export function UserProfile() {
  const { user, signOut } = useAuth();
  const [isOpen, setIsOpen] = useState(false);
  const [avatarError, setAvatarError] = useState(false);
  const dropdownRef = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();
  const avatarUrl = (user as any)?.user_metadata?.avatar_url || (user as any)?.user_metadata?.picture || null;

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

  const handleSignOut = async () => {
    await signOut();
    navigate('/login');
  };

  if (!user) return null;

  const getInitials = (email: string) => {
    return email.substring(0, 2).toUpperCase();
  };

  return (
    <div className="relative" ref={dropdownRef}>
      <button
        onClick={() => setIsOpen(!isOpen)}
        className="flex items-center gap-2 p-1.5 hover:bg-secondary rounded-lg transition-colors"
      >
        <div className="w-8 h-8 rounded-full bg-primary/10 flex items-center justify-center text-primary font-medium text-sm">
          {avatarUrl && !avatarError ? (
            <img
              src={avatarUrl}
              alt="Avatar"
              className="w-full h-full rounded-full object-cover"
              onError={() => setAvatarError(true)}
            />
          ) : (
            getInitials(user.email || 'User')
          )}
        </div>
        <ChevronDown className={cn("w-4 h-4 text-muted-foreground transition-transform", isOpen && "rotate-180")} />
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
                <p className="font-medium text-foreground truncate">{user.email}</p>
                {(user as any).is_superadmin && (
                  <span className="px-1.5 py-0.5 bg-primary text-[10px] text-primary-foreground rounded-full font-bold uppercase">
                    Admin
                  </span>
                )}
              </div>
              <p className="text-xs text-muted-foreground mt-0.5">Free Plan</p>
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
                onClick={() => { setIsOpen(false); /* TODO: Navigate to user profile */ }}
                className="w-full flex items-center gap-2 px-3 py-2 text-sm text-muted-foreground hover:bg-secondary rounded-lg transition-colors cursor-not-allowed opacity-50"
                disabled
              >
                <UserIcon className="w-4 h-4" />
                Profile (Coming Soon)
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
