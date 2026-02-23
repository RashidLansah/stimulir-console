import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import AsyncStorage from '@react-native-async-storage/async-storage';

import type { BusinessProfile } from '../types/api';
import { fetchBusinessProfiles } from '../lib/api';
import { fixturesEnabled, getFixtureProfiles } from '../lib/parity-fixtures';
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

export function ProfileProvider({ children }: { children: React.ReactNode }) {
  const { isAuthenticated } = useAuth();
  const [loading, setLoading] = useState(false);
  const [profiles, setProfiles] = useState<BusinessProfile[]>([]);
  const [selectedProfileId, setSelectedProfileIdState] = useState<string | null>(null);

  const loadSelected = useCallback(async () => {
    try {
      const raw = await AsyncStorage.getItem(STORAGE_KEY);
      setSelectedProfileIdState(raw || null);
    } catch {
      setSelectedProfileIdState(null);
    }
  }, []);

  const setSelectedProfileId = useCallback(async (id: string | null) => {
    setSelectedProfileIdState(id);
    try {
      if (!id) {
        await AsyncStorage.removeItem(STORAGE_KEY);
      } else {
        await AsyncStorage.setItem(STORAGE_KEY, id);
      }
    } catch {
      // ignore
    }
  }, []);

  const refreshProfiles = useCallback(async () => {
    if (!isAuthenticated) {
      setProfiles([]);
      return;
    }

    setLoading(true);
    try {
      const rows = fixturesEnabled ? getFixtureProfiles() : await fetchBusinessProfiles();
      setProfiles(rows);

      if (rows.length === 0) {
        // No profiles available — clear any stale selection.
        if (selectedProfileId) {
          await setSelectedProfileId(null);
        }
        return;
      }

      // If no selection, default to first profile.
      if (!selectedProfileId) {
        await setSelectedProfileId(rows[0].id);
      }

      // If selected profile no longer exists, reset to first.
      if (selectedProfileId && !rows.some((p) => p.id === selectedProfileId)) {
        await setSelectedProfileId(rows[0].id);
      }
    } finally {
      setLoading(false);
    }
  }, [isAuthenticated, selectedProfileId, setSelectedProfileId]);

  useEffect(() => {
    if (isAuthenticated) {
      loadSelected();
    } else {
      setSelectedProfileIdState(null);
      setProfiles([]);
    }
  }, [isAuthenticated, loadSelected]);

  useEffect(() => {
    if (isAuthenticated) {
      void refreshProfiles();
    }
  }, [isAuthenticated, refreshProfiles]);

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
