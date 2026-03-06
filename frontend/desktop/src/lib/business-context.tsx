import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { BusinessProfile } from '@/components/profile/BusinessProfileCard';
import { fetchOpsBootstrap, type OpsDomain } from '@/lib/api/ops-bootstrap';
import { useAuth } from './auth/auth-context';
import { traceLoad } from '@/lib/debug/load-trace';
import { monthScopeKeyFromStorage, writeOpsBootstrapCaches } from '@/lib/ops/bootstrap-cache';

interface BusinessContextType {
  activeProfile: BusinessProfile | null;
  profiles: BusinessProfile[];
  loading: boolean;
  setActiveProfile: (profile: BusinessProfile | null) => void;
  refreshProfiles: () => Promise<void>;
}

const BusinessContext = createContext<BusinessContextType | undefined>(undefined);
const ACTIVE_PROFILE_STORAGE_KEY = 'stimulir_active_profile_id';

function resolveCurrentOpsDomain(): OpsDomain {
  try {
    const pathname = String(window.location?.pathname || '');
    const fromPath = pathname.match(/^\/(?:ops|mobile)\/(finance|engineering|growth)(?:\/|$)/)?.[1];
    if (fromPath === 'finance' || fromPath === 'engineering' || fromPath === 'growth') {
      return fromPath;
    }
    const fromStorage = String(localStorage.getItem('stimulir_last_ops_domain') || '').trim();
    if (fromStorage === 'finance' || fromStorage === 'engineering' || fromStorage === 'growth') {
      return fromStorage;
    }
  } catch {
    // ignore
  }
  return 'finance';
}

export function BusinessProvider({ children }: { children: React.ReactNode }) {
  const [activeProfile, setActiveProfileState] = useState<BusinessProfile | null>(null);
  const [profiles, setProfiles] = useState<BusinessProfile[]>([]);
  const [loading, setLoading] = useState(false);
  const [requestedProfileId, setRequestedProfileId] = useState<string | null>(() => {
    try {
      return String(localStorage.getItem(ACTIVE_PROFILE_STORAGE_KEY) || '').trim() || null;
    } catch {
      return null;
    }
  });
  const { user } = useAuth();

  const bootstrapParams = useMemo(() => {
    if (!user) return null;
    return {
      ops_domain: resolveCurrentOpsDomain(),
      month: monthScopeKeyFromStorage(),
      business_profile_id: requestedProfileId,
      skip: 0,
      limit: 200,
    } as const;
  }, [requestedProfileId, user]);

  const bootstrapQuery = useQuery({
    queryKey: [
      'ops-bootstrap',
      String(user?.id || 'anon'),
      String(bootstrapParams?.ops_domain || 'finance'),
      String(bootstrapParams?.month || ''),
      String(bootstrapParams?.business_profile_id || 'auto'),
    ],
    enabled: Boolean(user && bootstrapParams),
    placeholderData: keepPreviousData,
    queryFn: async () => {
      if (!bootstrapParams) {
        throw new Error('Missing bootstrap parameters');
      }
      return fetchOpsBootstrap(bootstrapParams);
    },
  });

  const refreshProfiles = useCallback(async () => {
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
      const response = await bootstrapQuery.refetch();
      const fetchedProfiles = response.data?.profiles || [];
      setProfiles(fetchedProfiles);
      traceLoad('business.refresh.loaded', { profileCount: Array.isArray(fetchedProfiles) ? fetchedProfiles.length : 0 });

      // Restore active profile from localStorage or pick the first one
      const savedProfileId = String(localStorage.getItem(ACTIVE_PROFILE_STORAGE_KEY) || '').trim();
      const preferredId = String(response.data?.active_profile_id || savedProfileId || '').trim();
      const preferredProfile = fetchedProfiles.find((p: BusinessProfile) => p.id === preferredId);
      if (response.data) {
        writeOpsBootstrapCaches(response.data);
      }
      if (preferredId && preferredId !== requestedProfileId) {
        setRequestedProfileId(preferredId);
      }

      if (preferredProfile) {
        setActiveProfileState(preferredProfile);
        localStorage.setItem(ACTIVE_PROFILE_STORAGE_KEY, preferredProfile.id);
        traceLoad('business.refresh.active_profile.restored', {
          activeProfileId: preferredProfile.id,
          source: 'bootstrap',
        });
      } else if (fetchedProfiles.length > 0) {
        setActiveProfileState(fetchedProfiles[0]);
        localStorage.setItem(ACTIVE_PROFILE_STORAGE_KEY, fetchedProfiles[0].id);
        if (fetchedProfiles[0].id !== requestedProfileId) {
          setRequestedProfileId(fetchedProfiles[0].id);
        }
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
  }, [bootstrapQuery, requestedProfileId, user]);

  const setActiveProfile = (profile: BusinessProfile | null) => {
    setActiveProfileState(profile);
    if (profile) {
      localStorage.setItem(ACTIVE_PROFILE_STORAGE_KEY, profile.id);
      setRequestedProfileId(profile.id);
      traceLoad('business.active_profile.set', { activeProfileId: profile.id });
    } else {
      localStorage.removeItem(ACTIVE_PROFILE_STORAGE_KEY);
      setRequestedProfileId(null);
      traceLoad('business.active_profile.cleared', {});
    }
  };

  useEffect(() => {
    const userId = String(user?.id || '').trim() || null;
    traceLoad('business.refresh.start', { hasUser: Boolean(userId), userId });
    if (!user) {
      setProfiles([]);
      setActiveProfileState(null);
      setLoading(false);
      traceLoad('business.refresh.no_user', {});
      return;
    }
    if (!bootstrapQuery.data) {
      setLoading(Boolean(bootstrapQuery.isPending || bootstrapQuery.isFetching));
      return;
    }

    const fetchedProfiles = bootstrapQuery.data.profiles || [];
    setProfiles(fetchedProfiles);
    traceLoad('business.refresh.loaded', { profileCount: fetchedProfiles.length });
    writeOpsBootstrapCaches(bootstrapQuery.data);

    const preferredId = String(
      bootstrapQuery.data.active_profile_id ||
      requestedProfileId ||
      localStorage.getItem(ACTIVE_PROFILE_STORAGE_KEY) ||
      ''
    ).trim();
    const preferredProfile = fetchedProfiles.find((p) => p.id === preferredId) || null;

    if (preferredProfile) {
      setActiveProfileState(preferredProfile);
      localStorage.setItem(ACTIVE_PROFILE_STORAGE_KEY, preferredProfile.id);
      if (preferredProfile.id !== requestedProfileId) {
        setRequestedProfileId(preferredProfile.id);
      }
      traceLoad('business.refresh.active_profile.restored', {
        activeProfileId: preferredProfile.id,
        source: 'bootstrap',
      });
    } else if (fetchedProfiles.length > 0) {
      const firstProfile = fetchedProfiles[0];
      setActiveProfileState(firstProfile);
      localStorage.setItem(ACTIVE_PROFILE_STORAGE_KEY, firstProfile.id);
      if (firstProfile.id !== requestedProfileId) {
        setRequestedProfileId(firstProfile.id);
      }
      traceLoad('business.refresh.active_profile.selected', {
        activeProfileId: firstProfile.id,
        source: 'first_profile',
      });
    } else {
      setActiveProfileState(null);
      traceLoad('business.refresh.active_profile.none', {});
    }

    setLoading(Boolean(bootstrapQuery.isFetching && fetchedProfiles.length === 0));
    traceLoad('business.refresh.end', {});
  }, [bootstrapQuery.data, bootstrapQuery.isFetching, bootstrapQuery.isPending, requestedProfileId, user]);

  useEffect(() => {
    if (!bootstrapQuery.error) return;
    traceLoad('business.refresh.error', {
      message:
        bootstrapQuery.error instanceof Error
          ? bootstrapQuery.error.message
          : String(bootstrapQuery.error),
    });
    setLoading(false);
  }, [bootstrapQuery.error]);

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
