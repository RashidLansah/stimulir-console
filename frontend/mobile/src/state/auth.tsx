import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import type { Session } from '@supabase/supabase-js';

import { supabase } from '../lib/supabase';
import { fetchMe, login, logout, syncUser } from '../lib/api';
import { usePushRegistration } from '../hooks/usePushRegistration';

export type AuthUser = {
  id: string;
  email: string;
  full_name: string | null;
  avatar_url: string | null;
  is_superadmin: boolean;
};

type AuthContextValue = {
  ready: boolean;
  session: Session | null;
  isAuthenticated: boolean;
  user: AuthUser | null;
  isOverlord: boolean;
  signIn: (email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
  refreshUser: () => Promise<void>;
  push: {
    registered: boolean;
    error: string | null;
  };
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [ready, setReady] = useState(false);
  const [session, setSession] = useState<Session | null>(null);
  const [user, setUser] = useState<AuthUser | null>(null);
  const [isAuthenticated, setIsAuthenticated] = useState(false);

  const { registered: pushRegistered, error: pushError } = usePushRegistration(isAuthenticated);

  const refreshUser = useCallback(async () => {
    if (!isAuthenticated) {
      setUser(null);
      return;
    }

    // Ensure the local user row exists/updates (also caches avatar).
    // If sync fails for any reason, still attempt /me.
    try {
      await syncUser();
    } catch {
      // ignore
    }

    try {
      const me = await fetchMe();
      setUser(me);
    } catch {
      // If /me fails, keep user null; app will still function for basic lists.
      setUser(null);
    }
  }, [isAuthenticated]);

  useEffect(() => {
    let mounted = true;

    supabase.auth.getSession().then(({ data }: { data: { session: Session | null } }) => {
      if (!mounted) return;
      setSession(data.session);
      setIsAuthenticated(Boolean(data.session));
      setReady(true);
    });

    const { data: sub } = supabase.auth.onAuthStateChange((
      _event: unknown,
      nextSession: Session | null,
    ) => {
      setSession(nextSession);
      setIsAuthenticated(Boolean(nextSession));
    });

    return () => {
      mounted = false;
      sub.subscription.unsubscribe();
    };
  }, []);

  useEffect(() => {
    if (!ready) return;
    if (isAuthenticated) {
      refreshUser();
    } else {
      setUser(null);
    }
  }, [isAuthenticated, ready, refreshUser]);

  const signIn = useCallback(async (email: string, password: string) => {
    await login(email, password);
    // onAuthStateChange will update the state.
  }, []);

  const signOut = useCallback(async () => {
    await logout();
    // onAuthStateChange will update the state.
  }, []);

  const value = useMemo<AuthContextValue>(() => {
    const isOverlord = Boolean(user?.is_superadmin);
    return {
      ready,
      session,
      isAuthenticated,
      user,
      isOverlord,
      signIn,
      signOut,
      refreshUser,
      push: {
        registered: pushRegistered,
        error: pushError,
      },
    };
  }, [ready, session, isAuthenticated, user, signIn, signOut, refreshUser, pushRegistered, pushError]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used within <AuthProvider>');
  return ctx;
}
