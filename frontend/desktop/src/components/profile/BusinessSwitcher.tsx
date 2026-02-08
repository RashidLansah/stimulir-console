import React, { useState, useRef, useEffect } from 'react';
import { useBusiness } from '@/lib/business-context';
import { 
  Building2, 
  ChevronDown, 
  Plus, 
  Check,
  LayoutDashboard
} from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { cn } from '@/lib/utils';
import { useNavigate } from 'react-router-dom';

export function BusinessSwitcher() {
  const { activeProfile, profiles, setActiveProfile, loading } = useBusiness();
  const [isOpen, setIsOpen] = useState(false);
  const dropdownRef = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();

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
      <div className="w-48 h-10 bg-secondary/50 animate-pulse rounded-lg" />
    );
  }

  return (
    <div className="relative" ref={dropdownRef}>
      <button
        onClick={() => setIsOpen(!isOpen)}
        className="flex items-center gap-2 sm:gap-3 px-2 sm:px-3 py-1.5 sm:py-2 hover:bg-secondary rounded-lg transition-colors border border-transparent hover:border-border"
      >
        <div className="w-7 h-7 sm:w-8 sm:h-8 rounded bg-primary/10 flex items-center justify-center text-primary flex-shrink-0">
          <Building2 className="w-4 h-4 sm:w-5 sm:h-5" />
        </div>
        <div className="text-left hidden sm:block min-w-0">
          <p className="text-sm font-semibold text-foreground leading-none truncate max-w-[100px] lg:max-w-[120px]">
            {activeProfile?.name || 'Select Business'}
          </p>
          <p className="text-[10px] text-muted-foreground mt-1 uppercase tracking-wider font-bold">
            {activeProfile?.industry || 'Accounting'}
          </p>
        </div>
        <ChevronDown className={cn("w-4 h-4 text-muted-foreground transition-transform flex-shrink-0", isOpen && "rotate-180")} />
      </button>

      <AnimatePresence>
        {isOpen && (
          <motion.div
            initial={{ opacity: 0, y: 10, scale: 0.95 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 10, scale: 0.95 }}
            transition={{ duration: 0.1 }}
            className="absolute left-0 mt-2 w-64 bg-card border border-border rounded-xl shadow-lg z-50 overflow-hidden"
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

