import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import AsyncStorage from '@react-native-async-storage/async-storage';
import { keepPreviousData, useQuery } from '@tanstack/react-query';

import type { BusinessProfile, OpsWorkspace } from '../types/api';
import { fetchOpsBootstrap } from '../lib/api';
import { fixturesEnabled, getFixtureProfiles } from '../lib/parity-fixtures';
import {
  monthScopeKeyFromStorage,
  readCurrentOpsDomainFromStorage,
  writeOpsBootstrapCaches,
} from '../lib/ops/bootstrap-cache';
import { useAuth } from './auth';

const STORAGE_KEY = 'stimulir:selected_business_profile_id';

type ProfileContextValue = {
  loading: boolean;
  profiles: BusinessProfile[];
  selectedProfileId: string | null;
  setSelectedProfileId: (id: string | null) => Promise<void>;
  refreshProfiles: () => Promise<void>;
};

const ProfileContext = createContext<ProfileContextValue | null>(null);
type BootstrapSeed = {
  opsDomain: OpsWorkspace;
  monthKey: string;
};

export function ProfileProvider({ children }: { children: React.ReactNode }) {
  const { isAuthenticated } = useAuth();
  const [profiles, setProfiles] = useState<BusinessProfile[]>([]);
  const [selectedProfileId, setSelectedProfileIdState] = useState<string | null>(null);
  const [requestedProfileId, setRequestedProfileId] = useState<string | null>(null);
  const [bootstrapSeed, setBootstrapSeed] = useState<BootstrapSeed | null>(null);
  const [selectionReady, setSelectionReady] = useState(false);

  const loadSelected = useCallback(async () => {
    try {
      const raw = await AsyncStorage.getItem(STORAGE_KEY);
      const normalized = String(raw || '').trim();
      setSelectedProfileIdState(normalized || null);
      setRequestedProfileId(normalized || null);
    } catch {
      setSelectedProfileIdState(null);
      setRequestedProfileId(null);
    } finally {
      setSelectionReady(true);
    }
  }, []);

  const loadBootstrapSeed = useCallback(async () => {
    const [opsDomain, monthKey] = await Promise.all([
      readCurrentOpsDomainFromStorage(),
      monthScopeKeyFromStorage(),
    ]);
    setBootstrapSeed({ opsDomain, monthKey });
  }, []);

  const setSelectedProfileId = useCallback(async (id: string | null) => {
    const normalized = String(id || '').trim() || null;
    setSelectedProfileIdState(normalized);
    setRequestedProfileId(normalized);
    try {
      if (!normalized) {
        await AsyncStorage.removeItem(STORAGE_KEY);
      } else {
        await AsyncStorage.setItem(STORAGE_KEY, normalized);
      }
    } catch {
      // ignore
    }
  }, []);

  const bootstrapQuery = useQuery({
    queryKey: [
      'ops-bootstrap-native',
      String(bootstrapSeed?.opsDomain || 'finance'),
      String(bootstrapSeed?.monthKey || ''),
      String(requestedProfileId || 'auto'),
      isAuthenticated ? 'auth' : 'anon',
    ],
    enabled: Boolean(isAuthenticated && selectionReady && bootstrapSeed && !fixturesEnabled),
    placeholderData: keepPreviousData,
    queryFn: async () => {
      if (!bootstrapSeed) {
        throw new Error('Missing bootstrap query seed');
      }
      return fetchOpsBootstrap({
        opsDomain: bootstrapSeed.opsDomain,
        month: bootstrapSeed.monthKey,
        businessProfileId: requestedProfileId,
        skip: 0,
        limit: 200,
      });
    },
  });

  const refreshProfiles = useCallback(async () => {
    if (!isAuthenticated) {
      setProfiles([]);
      await setSelectedProfileId(null);
      return;
    }

    if (fixturesEnabled) {
      const rows = getFixtureProfiles();
      setProfiles(rows);
      if (rows.length === 0) {
        await setSelectedProfileId(null);
      } else if (!selectedProfileId || !rows.some((p) => p.id === selectedProfileId)) {
        await setSelectedProfileId(rows[0].id);
      }
      return;
    }

    await loadBootstrapSeed();
    await bootstrapQuery.refetch();
  }, [bootstrapQuery, isAuthenticated, loadBootstrapSeed, selectedProfileId, setSelectedProfileId]);

  useEffect(() => {
    if (fixturesEnabled || !isAuthenticated) return;
    const payload = bootstrapQuery.data;
    if (!payload) return;

    const rows = Array.isArray(payload.profiles) ? payload.profiles : [];
    setProfiles(rows);
    void writeOpsBootstrapCaches(payload);

    if (rows.length === 0) {
      if (selectedProfileId) {
        void setSelectedProfileId(null);
      }
      return;
    }

    const preferredId = String(payload.active_profile_id || selectedProfileId || rows[0]?.id || '').trim();
    if (preferredId && preferredId !== selectedProfileId) {
      setSelectedProfileIdState(preferredId);
      AsyncStorage.setItem(STORAGE_KEY, preferredId).catch(() => undefined);
    }
  }, [bootstrapQuery.data, isAuthenticated, selectedProfileId]);

  useEffect(() => {
    if (!isAuthenticated) {
      setSelectionReady(false);
      setSelectedProfileIdState(null);
      setRequestedProfileId(null);
      setProfiles([]);
      setBootstrapSeed(null);
      return;
    }
    void loadSelected();
    void loadBootstrapSeed();
  }, [isAuthenticated, loadBootstrapSeed, loadSelected]);

  useEffect(() => {
    if (!isAuthenticated || !fixturesEnabled) return;
    const rows = getFixtureProfiles();
    setProfiles(rows);
    if (rows.length === 0) {
      if (selectedProfileId) {
        void setSelectedProfileId(null);
      }
      return;
    }
    if (!selectedProfileId || !rows.some((p) => p.id === selectedProfileId)) {
      void setSelectedProfileId(rows[0].id);
    }
  }, [isAuthenticated, selectedProfileId, setSelectedProfileId]);

  const loading = useMemo(() => {
    if (!isAuthenticated) return false;
    if (fixturesEnabled) return false;
    if (!selectionReady || !bootstrapSeed) return true;
    return Boolean(bootstrapQuery.isLoading || (bootstrapQuery.isFetching && profiles.length === 0));
  }, [bootstrapQuery.isFetching, bootstrapQuery.isLoading, bootstrapSeed, isAuthenticated, profiles.length, selectionReady]);

  const value = useMemo<ProfileContextValue>(() => {
    return {
      loading,
      profiles,
      selectedProfileId,
      setSelectedProfileId,
      refreshProfiles,
    };
  }, [loading, profiles, selectedProfileId, setSelectedProfileId, refreshProfiles]);

  return <ProfileContext.Provider value={value}>{children}</ProfileContext.Provider>;
}

export function useProfiles() {
  const ctx = useContext(ProfileContext);
  if (!ctx) throw new Error('useProfiles must be used within <ProfileProvider>');
  return ctx;
}
