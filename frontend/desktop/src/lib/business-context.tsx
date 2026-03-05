import React, { createContext, useContext, useState, useEffect } from 'react';
import { BusinessProfile } from '@/components/profile/BusinessProfileCard';
import apiClient from './api/client';
import { useAuth } from './auth/auth-context';
import { traceLoad } from '@/lib/debug/load-trace';

interface BusinessContextType {
  activeProfile: BusinessProfile | null;
  profiles: BusinessProfile[];
  loading: boolean;
  setActiveProfile: (profile: BusinessProfile | null) => void;
  refreshProfiles: () => Promise<void>;
}

const BusinessContext = createContext<BusinessContextType | undefined>(undefined);

export function BusinessProvider({ children }: { children: React.ReactNode }) {
  const [activeProfile, setActiveProfileState] = useState<BusinessProfile | null>(null);
  const [profiles, setProfiles] = useState<BusinessProfile[]>([]);
  const [loading, setLoading] = useState(true);
  const { user } = useAuth();

  const refreshProfiles = async () => {
    const userId = String(user?.id || '').trim() || null;
    traceLoad('business.refresh.start', { hasUser: Boolean(userId), userId });
    if (!user) {
      setProfiles([]);
      setActiveProfileState(null);
      setLoading(false);
      traceLoad('business.refresh.no_user', {});
      return;
    }

    try {
      setLoading(true);
      const response = await apiClient.get('/api/v1/business-profiles/');
      const fetchedProfiles = response.data;
      setProfiles(fetchedProfiles);
      traceLoad('business.refresh.loaded', { profileCount: Array.isArray(fetchedProfiles) ? fetchedProfiles.length : 0 });

      // Restore active profile from localStorage or pick the first one
      const savedProfileId = localStorage.getItem('stimulir_active_profile_id');
      const savedProfile = fetchedProfiles.find((p: BusinessProfile) => p.id === savedProfileId);
      
      if (savedProfile) {
        setActiveProfileState(savedProfile);
        traceLoad('business.refresh.active_profile.restored', {
          activeProfileId: savedProfile.id,
          source: 'saved',
        });
      } else if (fetchedProfiles.length > 0) {
        setActiveProfileState(fetchedProfiles[0]);
        localStorage.setItem('stimulir_active_profile_id', fetchedProfiles[0].id);
        traceLoad('business.refresh.active_profile.selected', {
          activeProfileId: fetchedProfiles[0].id,
          source: 'first_profile',
        });
      } else {
        traceLoad('business.refresh.active_profile.none', {});
      }
    } catch (error) {
      console.error('Failed to fetch business profiles:', error);
      traceLoad('business.refresh.error', {
        message: error instanceof Error ? error.message : String(error),
      });
    } finally {
      setLoading(false);
      traceLoad('business.refresh.end', {});
    }
  };

  const setActiveProfile = (profile: BusinessProfile | null) => {
    setActiveProfileState(profile);
    if (profile) {
      localStorage.setItem('stimulir_active_profile_id', profile.id);
      traceLoad('business.active_profile.set', { activeProfileId: profile.id });
    } else {
      localStorage.removeItem('stimulir_active_profile_id');
      traceLoad('business.active_profile.cleared', {});
    }
  };

  useEffect(() => {
    refreshProfiles();
  }, [user]);

  return (
    <BusinessContext.Provider value={{ 
      activeProfile, 
      profiles, 
      loading, 
      setActiveProfile, 
      refreshProfiles 
    }}>
      {children}
    </BusinessContext.Provider>
  );
}

export const useBusiness = () => {
  const context = useContext(BusinessContext);
  if (context === undefined) {
    throw new Error('useBusiness must be used within a BusinessProvider');
  }
  return context;
}
