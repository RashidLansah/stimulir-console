import { createContext, useContext, useState, useEffect, type ReactNode } from 'react'
import { User, Session } from '@supabase/supabase-js'
import { supabase } from '../supabase'
import apiClient from '../api/client'

// Extension IDs for Stimulir Browser Extension (dev and prod)
const EXTENSION_IDS: string[] = [
  // Add your extension ID here after loading it in Chrome
  // Format: chrome-extension://<id>
];

/**
 * Broadcast session to Stimulir Browser Extension
 * This enables seamless SSO between Console and Extension
 */
const broadcastSessionToExtension = (session: Session | null) => {
  if (!session) return;
  
  try {
    // Method 1: Try chrome.runtime.sendMessage if extension is installed
    // This requires the extension to have externally_connectable in manifest
    const chromeRuntime = typeof chrome !== 'undefined' ? chrome?.runtime : undefined;
    if (chromeRuntime?.sendMessage) {
      EXTENSION_IDS.forEach(extId => {
        try {
          chromeRuntime.sendMessage(extId, {
            type: 'CONSOLE_SESSION_UPDATE',
            session: {
              access_token: session.access_token,
              refresh_token: session.refresh_token,
              expires_at: session.expires_at,
              expires_in: session.expires_in,
              token_type: session.token_type,
              user: {
                id: session.user.id,
                email: session.user.email,
                user_metadata: session.user.user_metadata,
              }
            }
          }, (response) => {
            if (chromeRuntime.lastError) {
              console.log('Extension not responding (may not be installed):', chromeRuntime.lastError);
            } else if (response?.success) {
              console.log('Session broadcast to extension successful');
            }
          });
        } catch (e) {
          // Extension not installed or not connectable
        }
      });
    }
    
    // Method 2: Store in localStorage for extension content script to read
    localStorage.setItem('stimulir_extension_session', JSON.stringify({
      type: 'CONSOLE_SESSION_UPDATE',
      timestamp: Date.now(),
      session: {
        access_token: session.access_token,
        refresh_token: session.refresh_token,
        expires_at: session.expires_at,
        expires_in: session.expires_in,
        token_type: session.token_type,
        user: {
          id: session.user.id,
          email: session.user.email,
          user_metadata: session.user.user_metadata,
        }
      }
    }));
    
    // Method 3: Dispatch custom event for content script
    window.dispatchEvent(new CustomEvent('stimulir-session-update', {
      detail: {
        session: {
          access_token: session.access_token,
          refresh_token: session.refresh_token,
          expires_at: session.expires_at,
          expires_in: session.expires_in,
          token_type: session.token_type,
          user: {
            id: session.user.id,
            email: session.user.email,
            user_metadata: session.user.user_metadata,
          }
        }
      }
    }));
    
    console.log('Session broadcast to extension via localStorage and event');
  } catch (error) {
    console.error('Failed to broadcast session to extension:', error);
  }
}

/**
 * Broadcast logout to Stimulir Browser Extension
 * This logs out the extension when user logs out of Console
 */
const broadcastLogoutToExtension = () => {
  try {
    // Method 1: Try chrome.runtime.sendMessage
    const chromeRuntime = typeof chrome !== 'undefined' ? chrome?.runtime : undefined;
    if (chromeRuntime?.sendMessage) {
      EXTENSION_IDS.forEach(extId => {
        try {
          chromeRuntime.sendMessage(extId, {
            type: 'CONSOLE_SIGN_OUT',
          }, (response) => {
            if (chromeRuntime.lastError) {
              console.log('Extension not responding for logout:', chromeRuntime.lastError);
            } else if (response?.success) {
              console.log('Logout broadcast to extension successful');
            }
          });
        } catch (e) {
          // Extension not installed
        }
      });
    }
    
    // Method 2: Clear localStorage
    localStorage.removeItem('stimulir_extension_session');
    
    // Method 3: Dispatch logout event for content script
    window.dispatchEvent(new CustomEvent('stimulir-session-logout', {
      detail: { timestamp: Date.now() }
    }));
    
    console.log('Logout broadcast to extension');
  } catch (error) {
    console.error('Failed to broadcast logout to extension:', error);
  }
};

const CLIENT_ENDPOINT_TOKEN_KEY = 'stimulir_client_endpoint_token';

const getOrCreateClientEndpointToken = (): string => {
  try {
    const existing = localStorage.getItem(CLIENT_ENDPOINT_TOKEN_KEY);
    if (existing) return existing;
    const token = `web-${crypto.randomUUID()}`;
    localStorage.setItem(CLIENT_ENDPOINT_TOKEN_KEY, token);
    return token;
  } catch {
    return `web-${Date.now()}`;
  }
};

const registerClientNotificationEndpoint = async (session: Session) => {
  try {
    const token = getOrCreateClientEndpointToken();
    const isDesktop = typeof navigator !== 'undefined' && navigator.userAgent.toLowerCase().includes('electron');

    await apiClient.post('/api/v1/notification-endpoints/', {
      platform: isDesktop ? 'macos' : 'web',
      channel: 'email',
      token,
      environment: 'production',
      metadata: {
        app: isDesktop ? 'desktop' : 'web',
        user_agent: typeof navigator !== 'undefined' ? navigator.userAgent : 'unknown',
        user_id: session.user.id,
      }
    });
  } catch (error) {
    console.log('Failed to register client notification endpoint:', error);
  }
};

interface AuthContextType {
  user: User | null
  session: Session | null
  loading: boolean
  isSynced: boolean
  signInWithPassword: (email: string, password: string) => Promise<void>
  signUpWithPassword: (email: string, password: string) => Promise<void>
  signInWithGoogle: () => Promise<void>
  signInWithMagicLink: (email: string) => Promise<void>
  signOut: () => Promise<void>
  getToken: () => Promise<string | null>
}

const AuthContext = createContext<AuthContextType | undefined>(undefined)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [session, setSession] = useState<Session | null>(null)
  const [loading, setLoading] = useState(true)
  const [isSynced, setIsSynced] = useState(false)

  // Function to sync user with backend
  const syncUserWithBackend = async () => {
    try {
      const response = await apiClient.post('/api/v1/users/sync', {});
      const syncedUser = response.data;
      console.log('User synced with backend');
      
      // Merge local DB user data (like is_superadmin) into auth user state
      setUser(prev => {
        if (!prev) return null;
        return {
          ...prev,
          is_superadmin: syncedUser.is_superadmin
        } as any;
      });
      setIsSynced(true);
    } catch (error) {
      console.error('Failed to sync user with backend:', error);
      setIsSynced(true); // Still mark as synced even on error so we don't block forever
    }
  };

  useEffect(() => {
    let isMounted = true;

    // Handle OAuth callback (query-code and hash token flows)
    const handleOAuthCallback = async (): Promise<boolean> => {
      const searchParams = new URLSearchParams(window.location.search);
      const hashParams = new URLSearchParams(window.location.hash.substring(1));

      const authCode = searchParams.get('code');
      const hashHasAuthPayload = Boolean(
        hashParams.get('access_token') ||
        hashParams.get('refresh_token') ||
        hashParams.get('error')
      );
      const hasOAuthCallbackPayload = Boolean(authCode || hashHasAuthPayload);

      if (!hasOAuthCallbackPayload) {
        return false;
      }

      if (authCode) {
        const { data, error } = await supabase.auth.exchangeCodeForSession(authCode);
        if (error) {
          console.error('OAuth code exchange failed:', error);
          if (isMounted) setLoading(false);
          return true;
        }
        if (data.session) {
          if (!isMounted) return true;
          setSession(data.session);
          setUser(data.session.user);
          setLoading(false);
          setIsSynced(false);
          syncUserWithBackend();
          broadcastSessionToExtension(data.session);
          registerClientNotificationEndpoint(data.session);
          window.history.replaceState(null, '', window.location.pathname);
        } else if (isMounted) {
          setLoading(false);
        }
        return true;
      }

      if (hashHasAuthPayload) {
        // OAuth callback detected, let Supabase hydrate session
        const { data: { session } } = await supabase.auth.getSession();
        if (session) {
          if (!isMounted) return true;
          setSession(session);
          setUser(session.user);
          setLoading(false);
          setIsSynced(false);
          syncUserWithBackend();
          broadcastSessionToExtension(session);
          registerClientNotificationEndpoint(session);
          // Clear hash from URL
          window.history.replaceState(null, '', window.location.pathname);
        } else if (isMounted) {
          setLoading(false);
        }
        return true;
      }

      return false;
    };

    
    const initAuthState = async () => {
      const callbackHandled = await handleOAuthCallback();
      if (callbackHandled || !isMounted) {
        return;
      }

      // Standard boot path (non-callback pages)
      const { data: { session } } = await supabase.auth.getSession();
      if (!isMounted) return;
      setSession(session);
      setUser(session?.user ?? null);
      setLoading(false);
      if (session?.user) {
        setIsSynced(false);
        syncUserWithBackend();
        registerClientNotificationEndpoint(session);
      }
    };
    void initAuthState();

    // Listen for changes
    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange((event, session) => {
      if (!isMounted) return;
      setSession(session)
      
      // IMPORTANT: Preserve is_superadmin when updating user from auth state changes
      // to prevent the "Initializing Overlord" screen from flashing on token refresh
      setUser(prevUser => {
        if (!session?.user) return null;
        // Preserve is_superadmin from previous user state if it exists
        const isSuperadmin = (prevUser as any)?.is_superadmin;
        if (isSuperadmin !== undefined) {
          return { ...session.user, is_superadmin: isSuperadmin } as any;
        }
        return session.user;
      })
      setLoading(false)
      
      if (session?.user && event === 'SIGNED_IN') {
        // Only sync on initial sign-in, not on token refresh
        setIsSynced(false);
        syncUserWithBackend();
        
        // Broadcast session to Stimulir Browser Extension
        broadcastSessionToExtension(session);
        registerClientNotificationEndpoint(session);
      } else if (session?.user && event === 'TOKEN_REFRESHED') {
        // Just broadcast to extension on token refresh, don't re-sync
        broadcastSessionToExtension(session);
      }

      if (typeof window !== 'undefined') {
        localStorage.setItem('stimulir_auth_sync', JSON.stringify({
          userId: session?.user?.id ?? null,
          timestamp: Date.now()
        }))
      }
    })

    const handleStorageChange = (e: StorageEvent) => {
        if (e.key === 'stimulir_auth_sync') {
            supabase.auth.getSession().then(({ data: { session } }) => {
                if (!isMounted) return;
                setSession(session)
                setUser(prevUser => {
                  if (!session?.user) return null;
                  const isSuperadmin = (prevUser as any)?.is_superadmin;
                  if (isSuperadmin !== undefined) {
                    return { ...session.user, is_superadmin: isSuperadmin } as any;
                  }
                  return session.user;
                })
            })
        }
    }
    window.addEventListener('storage', handleStorageChange)

    return () => {
      isMounted = false;
      subscription.unsubscribe()
      window.removeEventListener('storage', handleStorageChange)
    }
  }, [])

  const signInWithPassword = async (email: string, password: string) => {
    const { data, error } = await supabase.auth.signInWithPassword({
        email,
        password
    })
    if (error) throw error;
    if (!data.session) {
      throw new Error('Sign-in did not return an active session. Verify your email or complete any pending auth step, then try again.');
    }

    // Hydrate auth state immediately to avoid navigation races in route guards.
    setSession(data.session);
    setUser(prevUser => {
      const isSuperadmin = (prevUser as any)?.is_superadmin;
      if (isSuperadmin !== undefined) {
        return { ...data.session.user, is_superadmin: isSuperadmin } as any;
      }
      return data.session.user;
    });
    setLoading(false);
    setIsSynced(false);
    void syncUserWithBackend();
    broadcastSessionToExtension(data.session);
  }

  const signUpWithPassword = async (email: string, password: string) => {
    const { error } = await supabase.auth.signUp({
        email,
        password,
        options: {
            emailRedirectTo: `${window.location.origin}/auth/callback`,
        }
    })
    if (error) throw error;
  }

  const signInWithGoogle = async () => {
    const { error } = await supabase.auth.signInWithOAuth({ 
        provider: 'google',
        options: {
            redirectTo: `${window.location.origin}/auth/callback`,
        }
    })
    if (error) throw error;
  }

  const signInWithMagicLink = async (email: string) => {
    const { error } = await supabase.auth.signInWithOtp({
        email,
        options: {
            emailRedirectTo: `${window.location.origin}/auth/callback`,
        }
    })
    if (error) throw error;
  }

  const signOut = async () => {
    // Notify extension BEFORE signing out (while we still have context)
    broadcastLogoutToExtension()
    
    await supabase.auth.signOut()
    setSession(null)
    setUser(null)
    setIsSynced(false)
  }

  const getToken = async () => {
    return session?.access_token ?? null
  }

  return (
    <AuthContext.Provider value={{ 
        user, 
        session, 
        loading, 
        isSynced,
        signInWithPassword,
        signUpWithPassword, 
        signInWithGoogle, 
        signInWithMagicLink,
        signOut, 
        getToken 
    }}>
      {children}
    </AuthContext.Provider>
  )
}

export const useAuth = () => {
  const context = useContext(AuthContext)
  if (context === undefined) {
    throw new Error('useAuth must be used within an AuthProvider')
  }
  return context
}
