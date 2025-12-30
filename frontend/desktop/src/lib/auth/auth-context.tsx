import { createContext, useContext, useState, useEffect, type ReactNode } from 'react'
import { User, Session } from '@supabase/supabase-js'
import { supabase } from '../supabase'
import apiClient from '../api/client'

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
    // Handle OAuth callback (check for hash fragments)
    const handleOAuthCallback = async () => {
      const hashParams = new URLSearchParams(window.location.hash.substring(1));
      if (hashParams.get('access_token') || hashParams.get('error')) {
        // OAuth callback detected, let Supabase handle it
        const { data: { session } } = await supabase.auth.getSession();
        if (session) {
          // Clear hash from URL
          window.history.replaceState(null, '', window.location.pathname);
        }
      }
    };
    
    handleOAuthCallback();

    // Check active session
    supabase.auth.getSession().then(({ data: { session } }) => {
      setSession(session)
      setUser(session?.user ?? null)
      setLoading(false)
      if (session?.user) {
        syncUserWithBackend();
      }
    })

    // Listen for changes
    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange((event, session) => {
      setSession(session)
      setUser(session?.user ?? null)
      setLoading(false)
      
      if (session?.user && (event === 'SIGNED_IN' || event === 'TOKEN_REFRESHED')) {
        syncUserWithBackend();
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
                setSession(session)
                setUser(session?.user ?? null)
            })
        }
    }
    window.addEventListener('storage', handleStorageChange)

    return () => {
      subscription.unsubscribe()
      window.removeEventListener('storage', handleStorageChange)
    }
  }, [])

  const signInWithPassword = async (email: string, password: string) => {
    const { error } = await supabase.auth.signInWithPassword({
        email,
        password
    })
    if (error) throw error;
  }

  const signUpWithPassword = async (email: string, password: string) => {
    const { error } = await supabase.auth.signUp({
        email,
        password,
        options: {
            emailRedirectTo: `${window.location.origin}/`,
        }
    })
    if (error) throw error;
  }

  const signInWithGoogle = async () => {
    const { error } = await supabase.auth.signInWithOAuth({ 
        provider: 'google',
        options: {
            redirectTo: `${window.location.origin}/`,
        }
    })
    if (error) throw error;
  }

  const signInWithMagicLink = async (email: string) => {
    const { error } = await supabase.auth.signInWithOtp({
        email,
        options: {
            emailRedirectTo: `${window.location.origin}/`,
        }
    })
    if (error) throw error;
  }

  const signOut = async () => {
    await supabase.auth.signOut()
    setSession(null)
    setUser(null)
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
