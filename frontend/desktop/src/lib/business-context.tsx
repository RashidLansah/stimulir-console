import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { BusinessProfile } from '@/components/profile/BusinessProfileCard';
import { fetchOpsBootstrap, type OpsDomain, type OpsEmptyStatePrompt } from '@/lib/api/ops-bootstrap';
import { setRuntimeBusinessProfileId } from '@/lib/api/client';
import { useAuth } from './auth/auth-context';
import { traceLoad } from '@/lib/debug/load-trace';
import { monthScopeKeyFromStorage, writeOpsBootstrapCaches } from '@/lib/ops/bootstrap-cache';

interface BusinessContextType {
  activeProfile: BusinessProfile | null;
  profiles: BusinessProfile[];
  emptyStatePrompts: OpsEmptyStatePrompt[];
  loading: boolean;
  setActiveProfile: (profile: BusinessProfile | null) => void;
  refreshProfiles: () => Promise<void>;
}

const BusinessContext = createContext<BusinessContextType | undefined>(undefined);
const ACTIVE_PROFILE_STORAGE_KEY = 'stimulir_active_profile_id';
const BUSINESS_CONTEXT_CACHE_PREFIX = 'stimulir:business_context:v1:';
const BOOTSTRAP_QUERY_STALE_MS = 5 * 60_000;
export const OPS_DOMAIN_CONTEXT_EVENT = 'stimulir:ops-domain-context-change';
export const CAPABILITY_REFRESH_EVENT = 'stimulir:capability-refresh';

type CachedBusinessContext = {
  ts: number;
  opsDomain: OpsDomain;
  profiles: BusinessProfile[];
  activeProfileId: string | null;
  emptyStatePrompts?: OpsEmptyStatePrompt[];
};

function businessContextCacheKey(userId: string, opsDomain: OpsDomain): string {
  return `${BUSINESS_CONTEXT_CACHE_PREFIX}${userId}:${opsDomain}`;
}

function readCachedBusinessContext(userId: string, opsDomain: OpsDomain): CachedBusinessContext | null {
  if (!userId) return null;
  try {
    const raw = localStorage.getItem(businessContextCacheKey(userId, opsDomain));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as CachedBusinessContext | null;
    if (!parsed || typeof parsed !== 'object' || !Array.isArray(parsed.profiles)) return null;
    return parsed;
  } catch {
    return null;
  }
}

function writeCachedBusinessContext(
  userId: string,
  opsDomain: OpsDomain,
  profiles: BusinessProfile[],
  activeProfileId: string | null,
  emptyStatePrompts: OpsEmptyStatePrompt[]
): void {
  if (!userId) return;
  try {
    localStorage.setItem(
      businessContextCacheKey(userId, opsDomain),
      JSON.stringify({
        ts: Date.now(),
        opsDomain,
        profiles,
        activeProfileId,
        emptyStatePrompts,
      } satisfies CachedBusinessContext)
    );
  } catch {
    // ignore
  }
}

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

export function publishOpsDomainContext(domain: OpsDomain, options?: { basePath?: string | null }) {
  if (typeof window === 'undefined') return;
  try {
    localStorage.setItem('stimulir_last_ops_domain', domain);
    if (options?.basePath) {
      localStorage.setItem('stimulir_last_ops_base', options.basePath);
    }
  } catch {
    // ignore
  }
  window.dispatchEvent(
    new CustomEvent(OPS_DOMAIN_CONTEXT_EVENT, {
      detail: {
        domain,
        basePath: options?.basePath || null,
      },
    })
  );
}

export function BusinessProvider({ children }: { children: React.ReactNode }) {
  const [activeProfile, setActiveProfileState] = useState<BusinessProfile | null>(null);
  const [profiles, setProfiles] = useState<BusinessProfile[]>([]);
  const [emptyStatePrompts, setEmptyStatePrompts] = useState<OpsEmptyStatePrompt[]>([]);
  const [loading, setLoading] = useState(false);
  const [currentOpsDomain, setCurrentOpsDomain] = useState<OpsDomain>(() => resolveCurrentOpsDomain());
  const [requestedProfileId, setRequestedProfileId] = useState<string | null>(() => {
    try {
      return String(localStorage.getItem(ACTIVE_PROFILE_STORAGE_KEY) || '').trim() || null;
    } catch {
      return null;
    }
  });
  const { user, session } = useAuth();
  const userId = String(user?.id || '').trim();
  const profilesRef = useRef<BusinessProfile[]>([]);
  const emptyStatePromptsRef = useRef<OpsEmptyStatePrompt[]>([]);

  useEffect(() => {
    profilesRef.current = profiles;
  }, [profiles]);

  useEffect(() => {
    emptyStatePromptsRef.current = emptyStatePrompts;
  }, [emptyStatePrompts]);

  const applyResolvedActiveProfile = useCallback(
    (
      profile: BusinessProfile | null,
      nextProfiles?: BusinessProfile[],
      nextEmptyStatePrompts?: OpsEmptyStatePrompt[]
    ) => {
      const resolvedProfiles = nextProfiles ?? profilesRef.current;
      const resolvedEmptyStatePrompts = nextEmptyStatePrompts ?? emptyStatePromptsRef.current;
      setActiveProfileState(profile);
      const nextProfileId = profile?.id || null;
      setRuntimeBusinessProfileId(nextProfileId);
      if (typeof window !== 'undefined') {
        if (nextProfileId) {
          localStorage.setItem(ACTIVE_PROFILE_STORAGE_KEY, nextProfileId);
        } else {
          localStorage.removeItem(ACTIVE_PROFILE_STORAGE_KEY);
        }
      }
      writeCachedBusinessContext(
        userId,
        currentOpsDomain,
        resolvedProfiles,
        nextProfileId,
        resolvedEmptyStatePrompts
      );
    },
    [currentOpsDomain, userId]
  );

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const syncDomain = () => {
      const nextDomain = resolveCurrentOpsDomain();
      setCurrentOpsDomain((current) => (current === nextDomain ? current : nextDomain));
    };
    window.addEventListener(OPS_DOMAIN_CONTEXT_EVENT, syncDomain);
    window.addEventListener('popstate', syncDomain);
    window.addEventListener('hashchange', syncDomain);
    return () => {
      window.removeEventListener(OPS_DOMAIN_CONTEXT_EVENT, syncDomain);
      window.removeEventListener('popstate', syncDomain);
      window.removeEventListener('hashchange', syncDomain);
    };
  }, []);

  const bootstrapParams = useMemo(() => {
    if (!user) return null;
    return {
      ops_domain: currentOpsDomain,
      month: monthScopeKeyFromStorage(),
      business_profile_id: requestedProfileId,
      skip: 0,
      limit: 50,
    } as const;
  }, [currentOpsDomain, requestedProfileId, user]);

  const bootstrapQuery = useQuery({
    queryKey: [
      'ops-bootstrap',
      String(user?.id || 'anon'),
      String(bootstrapParams?.ops_domain || 'finance'),
      String(bootstrapParams?.month || ''),
      String(bootstrapParams?.business_profile_id || 'auto'),
    ],
    enabled: Boolean(user && session?.access_token && bootstrapParams),
    staleTime: BOOTSTRAP_QUERY_STALE_MS,
    queryFn: async () => {
      if (!bootstrapParams) {
        throw new Error('Missing bootstrap parameters');
      }
      if (!session?.access_token) {
        throw new Error('Missing auth session for ops bootstrap');
      }
      return fetchOpsBootstrap(bootstrapParams, { accessToken: session.access_token });
    },
  });

  const refreshProfiles = useCallback(async () => {
    const traceUserId = String(user?.id || '').trim() || null;
    traceLoad('business.refresh.start', { hasUser: Boolean(traceUserId), userId: traceUserId });
    if (!user || !session?.access_token) {
      setProfiles([]);
      applyResolvedActiveProfile(null, []);
      setLoading(false);
      traceLoad('business.refresh.no_user', {});
      return;
    }
    try {
      setLoading(true);
      const response = await bootstrapQuery.refetch();
      const fetchedProfiles = response.data?.profiles || [];
      const fetchedEmptyStatePrompts = response.data?.empty_state_prompts || [];
      setProfiles(fetchedProfiles);
      setEmptyStatePrompts(fetchedEmptyStatePrompts);
      traceLoad('business.refresh.loaded', { profileCount: Array.isArray(fetchedProfiles) ? fetchedProfiles.length : 0 });

      // Restore active profile from localStorage or pick the first one
      const savedProfileId = String(localStorage.getItem(ACTIVE_PROFILE_STORAGE_KEY) || '').trim();
      const preferredId = String(requestedProfileId || response.data?.active_profile_id || savedProfileId || '').trim();
      const preferredProfile = fetchedProfiles.find((p: BusinessProfile) => p.id === preferredId);
      if (response.data) {
        writeOpsBootstrapCaches(response.data);
      }
      if (preferredId && preferredId !== requestedProfileId) {
        setRequestedProfileId(preferredId);
      }

      if (preferredProfile) {
        applyResolvedActiveProfile(preferredProfile, fetchedProfiles, fetchedEmptyStatePrompts);
        traceLoad('business.refresh.active_profile.restored', {
          activeProfileId: preferredProfile.id,
          source: 'bootstrap',
        });
      } else if (fetchedProfiles.length > 0) {
        applyResolvedActiveProfile(fetchedProfiles[0], fetchedProfiles, fetchedEmptyStatePrompts);
        if (fetchedProfiles[0].id !== requestedProfileId) {
          setRequestedProfileId(fetchedProfiles[0].id);
        }
        traceLoad('business.refresh.active_profile.selected', {
          activeProfileId: fetchedProfiles[0].id,
          source: 'first_profile',
        });
      } else {
        applyResolvedActiveProfile(null, fetchedProfiles, fetchedEmptyStatePrompts);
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
  }, [applyResolvedActiveProfile, bootstrapQuery, requestedProfileId, session?.access_token, user]);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const onCapabilityRefresh = (event: Event) => {
      const detail = event instanceof CustomEvent ? event.detail : null;
      const targets = Array.isArray(detail?.targets) ? detail.targets.map((item: unknown) => String(item || '').trim()) : [];
      if (!targets.includes('business_profiles')) return;
      void refreshProfiles();
    };
    window.addEventListener(CAPABILITY_REFRESH_EVENT, onCapabilityRefresh);
    return () => {
      window.removeEventListener(CAPABILITY_REFRESH_EVENT, onCapabilityRefresh);
    };
  }, [refreshProfiles]);

  useEffect(() => {
    if (!userId || !session?.access_token) return;
    const cached = readCachedBusinessContext(userId, currentOpsDomain);
    if (!cached || cached.profiles.length === 0) return;
    setProfiles(cached.profiles);
    setEmptyStatePrompts(cached.emptyStatePrompts || []);
    const preferredId =
      String(requestedProfileId || cached.activeProfileId || localStorage.getItem(ACTIVE_PROFILE_STORAGE_KEY) || '').trim();
    const preferredProfile =
      cached.profiles.find((profile) => profile.id === preferredId) || cached.profiles[0] || null;
    applyResolvedActiveProfile(preferredProfile, cached.profiles, cached.emptyStatePrompts || []);
    setLoading(false);
    traceLoad('business.cache.restore', {
      userId,
      opsDomain: currentOpsDomain,
      profileCount: cached.profiles.length,
      activeProfileId: preferredProfile?.id || null,
    });
  }, [applyResolvedActiveProfile, currentOpsDomain, requestedProfileId, session?.access_token, userId]);

  useEffect(() => {
    setEmptyStatePrompts([]);
  }, [currentOpsDomain]);

  const setActiveProfile = (profile: BusinessProfile | null) => {
    applyResolvedActiveProfile(profile, profiles);
    if (profile) {
      setRequestedProfileId(profile.id);
      traceLoad('business.active_profile.set', { activeProfileId: profile.id });
    } else {
      setRequestedProfileId(null);
      traceLoad('business.active_profile.cleared', {});
    }
  };

  useEffect(() => {
    setRuntimeBusinessProfileId(activeProfile?.id || null);
  }, [activeProfile?.id]);

  useEffect(() => {
    const userId = String(user?.id || '').trim() || null;
    traceLoad('business.refresh.start', { hasUser: Boolean(userId), userId });
    if (!user || !session?.access_token) {
      setProfiles([]);
      applyResolvedActiveProfile(null, []);
      setLoading(false);
      traceLoad('business.refresh.no_user', {});
      return;
    }
    if (!bootstrapQuery.data) {
      setLoading(Boolean(bootstrapQuery.isPending || bootstrapQuery.isFetching));
      return;
    }

    const fetchedProfiles = bootstrapQuery.data.profiles || [];
    const fetchedEmptyStatePrompts = bootstrapQuery.data.empty_state_prompts || [];
    setProfiles(fetchedProfiles);
    setEmptyStatePrompts(fetchedEmptyStatePrompts);
    traceLoad('business.refresh.loaded', { profileCount: fetchedProfiles.length });
    writeOpsBootstrapCaches(bootstrapQuery.data);

    const preferredId = String(
      requestedProfileId ||
      bootstrapQuery.data.active_profile_id ||
      localStorage.getItem(ACTIVE_PROFILE_STORAGE_KEY) ||
      ''
    ).trim();
    const preferredProfile = fetchedProfiles.find((p) => p.id === preferredId) || null;

    if (preferredProfile) {
      applyResolvedActiveProfile(preferredProfile, fetchedProfiles, fetchedEmptyStatePrompts);
      if (preferredProfile.id !== requestedProfileId) {
        setRequestedProfileId(preferredProfile.id);
      }
      traceLoad('business.refresh.active_profile.restored', {
        activeProfileId: preferredProfile.id,
        source: 'bootstrap',
      });
    } else if (fetchedProfiles.length > 0) {
      const firstProfile = fetchedProfiles[0];
      applyResolvedActiveProfile(firstProfile, fetchedProfiles, fetchedEmptyStatePrompts);
      if (firstProfile.id !== requestedProfileId) {
        setRequestedProfileId(firstProfile.id);
      }
      traceLoad('business.refresh.active_profile.selected', {
        activeProfileId: firstProfile.id,
        source: 'first_profile',
      });
    } else {
      applyResolvedActiveProfile(null, [], fetchedEmptyStatePrompts);
      traceLoad('business.refresh.active_profile.none', {});
    }

    setLoading(Boolean(bootstrapQuery.isFetching && fetchedProfiles.length === 0));
    traceLoad('business.refresh.end', {});
  }, [applyResolvedActiveProfile, bootstrapQuery.data, bootstrapQuery.isFetching, bootstrapQuery.isPending, requestedProfileId, session?.access_token, user, userId]);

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
      emptyStatePrompts,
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
