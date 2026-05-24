import { createContext, useContext, useState, useEffect, useRef, type ReactNode } from 'react'
import { User, Session } from '@supabase/supabase-js'
import { supabase } from '../supabase'
import { clearImpersonationSession } from './impersonation'
import { getSessionSafely, setRuntimeSession } from './runtime-session'
import { normalizeApiBaseUrl } from '../api/base-url'
import { clearChatStorageForUser, purgeLegacyChatStorage } from '@/lib/agent-chat/chat-storage'
import {
  clearPendingSignupLegalConsent,
  readPendingSignupLegalConsent,
  type SignupLegalConsentMetadata,
} from '../legal'

// Extension IDs for Stimulir Browser Extension (dev and prod)
const EXTENSION_IDS: string[] = [
  // Add your extension ID here after loading it in Chrome
  // Format: chrome-extension://<id>
];

function buildExtensionSessionPayload(session: Session) {
  return {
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

function dispatchWindowExtensionEvent(type: string, detail: Record<string, unknown>) {
  window.dispatchEvent(new CustomEvent(type, { detail }))
  window.postMessage({ source: 'stimulir-console', type, ...detail }, window.location.origin)
}

/**
 * Broadcast session to Stimulir Browser Extension
 * This enables seamless SSO between Console and Extension
 */
const broadcastSessionToExtension = (session: Session | null) => {
  if (!session) return;

  try {
    const sessionPayload = buildExtensionSessionPayload(session)

    // Method 1: Try chrome.runtime.sendMessage if extension is installed
    // This requires the extension to have externally_connectable in manifest
    const chromeRuntime = typeof chrome !== 'undefined' ? chrome?.runtime : undefined;
    if (chromeRuntime?.sendMessage) {
      EXTENSION_IDS.forEach(extId => {
        try {
          chromeRuntime.sendMessage(extId, {
            type: 'CONSOLE_SESSION_UPDATE',
            session: sessionPayload,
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

    // Method 2: Dispatch page-level events/messages for the content script.
    dispatchWindowExtensionEvent('stimulir-session-update', {
      timestamp: Date.now(),
      session: sessionPayload,
    })

    console.log('Session broadcast to extension via runtime message and page event');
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

    // Method 2: Dispatch logout event/message for the content script.
    dispatchWindowExtensionEvent('stimulir-session-logout', { timestamp: Date.now() })

    console.log('Logout broadcast to extension');
  } catch (error) {
    console.error('Failed to broadcast logout to extension:', error);
  }
};

const CLIENT_ENDPOINT_TOKEN_KEY = 'stimulir_client_endpoint_token';
const ACTIVE_PROFILE_STORAGE_KEY = 'stimulir_active_profile_id';
const AUTH_CACHE_STORAGE_KEY = 'stimulir_auth_cache_v1';
const AUTH_CACHE_TTL_MS = 24 * 60 * 60 * 1000;
const AUTH_SYNC_RETRY_COOLDOWN_MS = 60_000;
const AUTH_SIDE_EFFECT_BASE_URL = normalizeApiBaseUrl(import.meta.env.VITE_API_URL || 'http://localhost:8000')

const syncInFlightByUserId = new Set<string>();
const syncLastAttemptAtByUserId = new Map<string, number>();
const syncCompletedByUserId = new Set<string>();
const notificationInFlightByUserId = new Set<string>();
const notificationLastAttemptAtByUserId = new Map<string, number>();
const notificationCompletedByUserId = new Set<string>();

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

const runInBackground = (task: () => void) => {
  if (typeof window === 'undefined') {
    setTimeout(task, 0)
    return
  }

  const withIdleCallback = window as Window & typeof globalThis & {
    requestIdleCallback?: (callback: IdleRequestCallback, options?: IdleRequestOptions) => number
  }

  if (typeof withIdleCallback.requestIdleCallback === 'function') {
    withIdleCallback.requestIdleCallback(() => task(), { timeout: 1_500 })
    return
  }

  window.setTimeout(task, 0)
}

const postAuthSideEffect = async (
  session: Session,
  path: string,
  body: Record<string, unknown>
): Promise<Response> => {
  return fetch(`${AUTH_SIDE_EFFECT_BASE_URL}${path}`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${session.access_token}`,
    },
    body: JSON.stringify(body),
    credentials: 'omit',
  })
}

const registerClientNotificationEndpoint = async (session: Session) => {
  try {
    const token = getOrCreateClientEndpointToken();
    const isDesktop = typeof navigator !== 'undefined' && navigator.userAgent.toLowerCase().includes('electron');
    const businessProfileId =
      typeof window !== 'undefined'
        ? String(window.localStorage.getItem(ACTIVE_PROFILE_STORAGE_KEY) || '').trim() || undefined
        : undefined;

    const response = await postAuthSideEffect(session, '/api/v1/notification-endpoints/', {
      platform: isDesktop ? 'macos' : 'web',
      channel: 'email',
      token,
      environment: 'production',
      business_profile_id: businessProfileId,
      metadata: {
        app: isDesktop ? 'desktop' : 'web',
        user_agent: typeof navigator !== 'undefined' ? navigator.userAgent : 'unknown',
        user_id: session.user.id,
      }
    });
    if (!response.ok) {
      throw new Error(`notification endpoint registration failed: ${response.status}`)
    }
  } catch (error) {
    console.log('Failed to register client notification endpoint:', error);
  }
};

interface AuthContextType {
  user: SyncedUser | null
  session: Session | null
  loading: boolean
  isSynced: boolean
  signInWithPassword: (email: string, password: string) => Promise<void>
  signUpWithPassword: (
    email: string,
    password: string,
    fullName: string,
    signupBusinessName: string,
    signupIndustry: string,
    signupJobRole: string,
    signupLegalConsent: SignupLegalConsentMetadata,
  ) => Promise<void>
  completeSignupBusinessDetails: (
    signupBusinessName: string,
    signupIndustry: string,
    signupJobRole: string,
  ) => Promise<void>
  completePlanOnboarding: (selectedPlanId?: string | null) => Promise<void>
  updateUserMetadata: (metadata: Record<string, unknown>) => Promise<void>
  signInWithGoogle: () => Promise<void>
  signInWithMagicLink: (email: string) => Promise<void>
  syncUserWithBackend: (sessionOverride?: Session | null) => Promise<void>
  signOut: () => Promise<void>
  getToken: () => Promise<string | null>
}

export interface SyncedUser extends User {
  is_superadmin: boolean
  signup_status: string | null
  signup_business_name: string | null
  signup_industry: string | null
  signup_job_role: string | null
  signup_requested_at: string | null
  approval_requested_at: string | null
  details_reminder_count: number | null
  details_last_reminder_at: string | null
  admin_nudge_count: number | null
  admin_last_nudged_at: string | null
  approved_by: string | null
  approved_at: string | null
  approval_notes: string | null
  last_sign_in_at?: string
  auth_created_at: string | null
}

type CachedAuthSnapshot = {
  ts: number
  user: SyncedUser
}

const readCachedAuthSnapshot = (): CachedAuthSnapshot | null => {
  if (typeof window === 'undefined') return null
  try {
    const raw = localStorage.getItem(AUTH_CACHE_STORAGE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as CachedAuthSnapshot | null
    if (!parsed || typeof parsed !== 'object' || !parsed.user || typeof parsed.ts !== 'number') return null
    if (Date.now() - parsed.ts > AUTH_CACHE_TTL_MS) {
      localStorage.removeItem(AUTH_CACHE_STORAGE_KEY)
      return null
    }
    return parsed
  } catch {
    return null
  }
}

const writeCachedAuthSnapshot = (user: SyncedUser) => {
  if (typeof window === 'undefined') return
  try {
    localStorage.setItem(
      AUTH_CACHE_STORAGE_KEY,
      JSON.stringify({
        ts: Date.now(),
        user,
      } satisfies CachedAuthSnapshot)
    )
  } catch {
    // ignore
  }
}

const clearCachedAuthSnapshot = () => {
  if (typeof window === 'undefined') return
  try {
    localStorage.removeItem(AUTH_CACHE_STORAGE_KEY)
  } catch {
    // ignore
  }
}

type SyncedBackendData = Record<string, unknown>

const normalizeAuthSyncErrorMessage = (error: unknown, fallback: string): string => {
  if (typeof error === 'string') {
    const trimmed = error.trim()
    return trimmed || fallback
  }
  if (error && typeof error === 'object') {
    const record = error as Record<string, any>
    if (typeof record.message === 'string' && record.message.trim()) {
      return record.message.trim()
    }
    const responseData = record.response?.data
    if (responseData && typeof responseData === 'object') {
      const detail = (responseData as Record<string, any>).detail
      if (typeof detail === 'string' && detail.trim()) return detail.trim()
      const message = (responseData as Record<string, any>).message
      if (typeof message === 'string' && message.trim()) return message.trim()
      try {
        const serialized = JSON.stringify(responseData)
        if (serialized && serialized !== '{}') return serialized
      } catch {
        // ignore
      }
    }
    try {
      const serialized = JSON.stringify(error)
      if (serialized && serialized !== '{}') return serialized
    } catch {
      // ignore
    }
  }
  return fallback
}

const _readPlanSelectionMetadata = (authUser: User | SyncedUser | null | undefined): string | null => {
  if (!authUser) return null
  const metadata = authUser.user_metadata as Record<string, unknown> | undefined
  if (!metadata || typeof metadata !== 'object') return null
  const value = metadata.signup_plan_selected_at ?? metadata.billing_plan_selected_at
  if (typeof value !== 'string') return null
  const trimmed = value.trim()
  return trimmed || null
}

export const hasCompletedPlanOnboarding = (authUser: User | SyncedUser | null | undefined): boolean => {
  return Boolean(_readPlanSelectionMetadata(authUser))
}

const toNullableString = (value: unknown): string | null => {
  return typeof value === 'string' && value.length > 0 ? value : null
}

const toOptionalString = (value: unknown): string | undefined => {
  return typeof value === 'string' && value.length > 0 ? value : undefined
}

const buildSyncedUser = (authUser: User, previous: SyncedUser | null = null): SyncedUser => ({
  ...authUser,
  is_superadmin: previous?.is_superadmin ?? false,
  signup_status: previous?.signup_status ?? null,
  signup_business_name: previous?.signup_business_name ?? null,
  signup_industry: previous?.signup_industry ?? null,
  signup_job_role: previous?.signup_job_role ?? null,
  signup_requested_at: previous?.signup_requested_at ?? null,
  approval_requested_at: previous?.approval_requested_at ?? null,
  details_reminder_count: previous?.details_reminder_count ?? null,
  details_last_reminder_at: previous?.details_last_reminder_at ?? null,
  admin_nudge_count: previous?.admin_nudge_count ?? null,
  admin_last_nudged_at: previous?.admin_last_nudged_at ?? null,
  approved_by: previous?.approved_by ?? null,
  approved_at: previous?.approved_at ?? null,
  approval_notes: previous?.approval_notes ?? null,
  last_sign_in_at: previous?.last_sign_in_at ?? authUser.last_sign_in_at ?? undefined,
  auth_created_at: previous?.auth_created_at ?? null,
})

const mergeSyncedFields = (authUser: User, syncedUser: SyncedBackendData): SyncedUser => ({
  ...authUser,
  is_superadmin: typeof syncedUser.is_superadmin === 'boolean' ? syncedUser.is_superadmin : false,
  signup_status: toNullableString(syncedUser.signup_status),
  signup_business_name: toNullableString(syncedUser.signup_business_name),
  signup_industry: toNullableString(syncedUser.signup_industry),
  signup_job_role: toNullableString(syncedUser.signup_job_role),
  signup_requested_at: toNullableString(syncedUser.signup_requested_at),
  approval_requested_at: toNullableString(syncedUser.approval_requested_at),
  details_reminder_count: typeof syncedUser.details_reminder_count === 'number' ? syncedUser.details_reminder_count : null,
  details_last_reminder_at: toNullableString(syncedUser.details_last_reminder_at),
  admin_nudge_count: typeof syncedUser.admin_nudge_count === 'number' ? syncedUser.admin_nudge_count : null,
  admin_last_nudged_at: toNullableString(syncedUser.admin_last_nudged_at),
  approved_by: toNullableString(syncedUser.approved_by),
  approved_at: toNullableString(syncedUser.approved_at),
  approval_notes: toNullableString(syncedUser.approval_notes),
  last_sign_in_at: toOptionalString(syncedUser.last_sign_in_at) ?? authUser.last_sign_in_at ?? undefined,
  auth_created_at: toNullableString(syncedUser.auth_created_at),
})

const AuthContext = createContext<AuthContextType | undefined>(undefined)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<SyncedUser | null>(() => readCachedAuthSnapshot()?.user ?? null)
  const [session, setSession] = useState<Session | null>(null)
  // Keep protected routes gated until Supabase session hydration completes.
  const [loading, setLoading] = useState(true)
  const [isSynced, setIsSynced] = useState(() => Boolean(readCachedAuthSnapshot()?.user))
  const lastSyncUserIdRef = useRef<string | null>(null)
  const lastNotificationRegistrationUserIdRef = useRef<string | null>(null)

  // Function to sync user with backend
  const syncUserWithBackend = async (sessionOverride?: Session | null) => {
    const activeSession = sessionOverride ?? session
    if (!activeSession?.user?.id) return
    const userId = activeSession.user.id
    const now = Date.now()
    const lastAttemptAt = syncLastAttemptAtByUserId.get(userId) ?? 0
    if (syncCompletedByUserId.has(userId)) return
    if (syncInFlightByUserId.has(userId)) return
    if (now - lastAttemptAt < AUTH_SYNC_RETRY_COOLDOWN_MS) return
    if (lastSyncUserIdRef.current === activeSession.user.id) return
    syncInFlightByUserId.add(userId)
    syncLastAttemptAtByUserId.set(userId, now)
    lastSyncUserIdRef.current = userId
    try {
      const response = await postAuthSideEffect(activeSession, '/api/v1/users/sync', {});
      if (!response.ok) {
        throw new Error(`user sync failed with status ${response.status}`)
      }
      const syncedUser = await response.json() as SyncedBackendData;

      setUser(prevUser => {
        if (!prevUser) return null;
        const merged = mergeSyncedFields(prevUser, syncedUser);
        writeCachedAuthSnapshot(merged);
        return merged;
      });
      setIsSynced(true);
      syncCompletedByUserId.add(userId)
    } catch (error) {
      console.error('Failed to sync user with backend:', normalizeAuthSyncErrorMessage(error, 'Unknown auth sync error'));
      lastSyncUserIdRef.current = null
      setIsSynced(true); // Still mark as synced even on error so we don't block forever
    } finally {
      syncInFlightByUserId.delete(userId)
    }
  };

  const registerNotificationEndpointOnce = (nextSession: Session) => {
    const userId = nextSession.user.id
    const now = Date.now()
    const lastAttemptAt = notificationLastAttemptAtByUserId.get(userId) ?? 0
    if (notificationCompletedByUserId.has(userId)) return
    if (notificationInFlightByUserId.has(userId)) return
    if (now - lastAttemptAt < AUTH_SYNC_RETRY_COOLDOWN_MS) return
    if (lastNotificationRegistrationUserIdRef.current === userId) return
    notificationInFlightByUserId.add(userId)
    notificationLastAttemptAtByUserId.set(userId, now)
    lastNotificationRegistrationUserIdRef.current = userId
    void registerClientNotificationEndpoint(nextSession).then(() => {
      notificationCompletedByUserId.add(userId)
    }).catch(() => {
      lastNotificationRegistrationUserIdRef.current = null
    }).finally(() => {
      notificationInFlightByUserId.delete(userId)
    })
  }

  const applyPendingSignupLegalConsent = async (activeSession: Session) => {
    const pendingConsent = readPendingSignupLegalConsent()
    if (!pendingConsent) return

    const metadata = activeSession.user.user_metadata as Record<string, unknown> | undefined
    if (typeof metadata?.legal_terms_accepted_at === 'string') {
      clearPendingSignupLegalConsent()
      return
    }

    try {
      const { data, error } = await supabase.auth.updateUser({ data: pendingConsent })
      if (error) throw error
      clearPendingSignupLegalConsent()

      const refreshed = await supabase.auth.refreshSession()
      const nextSession = refreshed.data.session ?? activeSession
      setRuntimeSession(nextSession)
      setSession(nextSession)
      if (nextSession?.user) {
        setUser(prevUser => buildSyncedUser(nextSession.user, prevUser))
        broadcastSessionToExtension(nextSession)
      } else if (data.user) {
        setUser(prevUser => buildSyncedUser(data.user, prevUser))
      }
    } catch (error) {
      console.error('Failed to persist signup legal consent:', error)
    }
  }

  useEffect(() => {
    let isMounted = true;

    const applySessionState = (nextSession: Session | null, nextUser: SyncedUser | null, nextLoading = false) => {
      setRuntimeSession(nextSession)
      setSession(nextSession)
      setUser(nextUser)
      setLoading(nextLoading)
    }

    // Handle OAuth callback (query-code and hash token flows)
    const handleOAuthCallback = async (): Promise<boolean> => {
      try {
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
            applySessionState(data.session, buildSyncedUser(data.session.user, readCachedAuthSnapshot()?.user ?? null));
            setIsSynced(false);
            runInBackground(() => { void applyPendingSignupLegalConsent(data.session); });
            runInBackground(() => { void syncUserWithBackend(data.session); });
            broadcastSessionToExtension(data.session);
            runInBackground(() => registerNotificationEndpointOnce(data.session));
            window.history.replaceState(null, '', window.location.pathname);
          } else if (isMounted) {
            setLoading(false);
          }
          return true;
        }

        if (hashHasAuthPayload) {
          // OAuth callback detected, let Supabase hydrate session.
          const session = await getSessionSafely();
          if (session) {
            if (!isMounted) return true;
            applySessionState(session, buildSyncedUser(session.user, readCachedAuthSnapshot()?.user ?? null));
            setIsSynced(false);
            runInBackground(() => { void applyPendingSignupLegalConsent(session); });
            runInBackground(() => { void syncUserWithBackend(session); });
            broadcastSessionToExtension(session);
            runInBackground(() => registerNotificationEndpointOnce(session));
            window.history.replaceState(null, '', window.location.pathname);
          } else if (isMounted) {
            setLoading(false);
          }
          return true;
        }

        return false;
      } catch (error) {
        console.error('OAuth callback handling failed:', error)
        if (isMounted) {
          clearCachedAuthSnapshot()
          applySessionState(null, null)
          setIsSynced(false)
        }
        return true
      }
    };


    const initAuthState = async () => {
      try {
        const callbackHandled = await handleOAuthCallback();
        if (callbackHandled || !isMounted) {
          return;
        }

        // Standard boot path (non-callback pages)
        const session = await getSessionSafely();
        if (!isMounted) return;
        const cached = readCachedAuthSnapshot();
        if (session?.user) {
          const previous = cached?.user?.id === session.user.id ? cached.user : null;
          applySessionState(session, buildSyncedUser(session.user, previous));
        } else {
          clearCachedAuthSnapshot();
          applySessionState(null, null);
        }
        if (session?.user) {
          const hasFreshSyncedCache = Boolean(cached?.user?.id === session.user.id);
          setIsSynced(hasFreshSyncedCache);
          runInBackground(() => { void syncUserWithBackend(session); });
          runInBackground(() => registerNotificationEndpointOnce(session));
        } else {
          setIsSynced(false);
        }
      } catch (error) {
        console.error('Initial auth state resolution failed:', error)
        if (!isMounted) return
        clearCachedAuthSnapshot()
        applySessionState(null, null)
        setIsSynced(false)
      }
    };
    void initAuthState();

    // Listen for changes
    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange((event, session) => {
      if (!isMounted) return;
      const cached = readCachedAuthSnapshot();
      setRuntimeSession(session)
      setSession(session)

      // IMPORTANT: Preserve is_superadmin when updating user from auth state changes
      // to prevent the "Initializing Overlord" screen from flashing on token refresh
      setUser(prevUser => {
        if (!session?.user) return null;
        const prior =
          prevUser?.id === session.user.id
            ? prevUser
            : cached?.user?.id === session.user.id
              ? cached.user
              : null;
        return buildSyncedUser(session.user, prior);
      })
      setLoading(false)

      if (session?.user && event === 'SIGNED_IN') {
        // Only sync on initial sign-in, not on token refresh
        setIsSynced(Boolean(cached?.user?.id === session.user.id));
        runInBackground(() => { void syncUserWithBackend(session); });

        // Broadcast session to Stimulir Browser Extension
        broadcastSessionToExtension(session);
        runInBackground(() => registerNotificationEndpointOnce(session));
      } else if (session?.user && event === 'TOKEN_REFRESHED') {
        // Just broadcast to extension on token refresh, don't re-sync
        broadcastSessionToExtension(session);
      } else if (!session?.user) {
        setIsSynced(false);
        lastSyncUserIdRef.current = null
        lastNotificationRegistrationUserIdRef.current = null
        syncInFlightByUserId.clear()
        syncLastAttemptAtByUserId.clear()
        syncCompletedByUserId.clear()
        notificationInFlightByUserId.clear()
        notificationLastAttemptAtByUserId.clear()
        notificationCompletedByUserId.clear()
        clearCachedAuthSnapshot();
        clearImpersonationSession({ restoreProfile: true });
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
                setRuntimeSession(session)
                setSession(session)
                setUser(prevUser => {
                  if (!session?.user) return null;
                  const cached = readCachedAuthSnapshot()
                  const prior =
                    prevUser?.id === session.user.id
                      ? prevUser
                      : cached?.user?.id === session.user.id
                        ? cached.user
                        : null
                  return buildSyncedUser(session.user, prior);
                })
                if (!session?.user) {
                  setIsSynced(false)
                  clearCachedAuthSnapshot()
                }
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
    setRuntimeSession(data.session);
    setSession(data.session);
    setUser(prevUser => buildSyncedUser(data.session.user, prevUser));
    setLoading(false);
    setIsSynced(false);
    runInBackground(() => { void syncUserWithBackend(data.session); });
    broadcastSessionToExtension(data.session);
  }

  const signUpWithPassword = async (
    email: string,
    password: string,
    fullName: string,
    signupBusinessName: string,
    signupIndustry: string,
    signupJobRole: string,
    signupLegalConsent: SignupLegalConsentMetadata,
  ) => {
    const redirectTo = (() => {
      const w = window as any
      return w.__STIMULIR_NATIVE__ ? 'stimulir://auth/callback' : `${window.location.origin}/auth/callback`
    })()

    const { error } = await supabase.auth.signUp({
        email,
        password,
        options: {
            emailRedirectTo: redirectTo,
            data: {
              full_name: fullName.trim(),
              name: fullName.trim(),
              signup_business_name: signupBusinessName.trim(),
              signup_industry: signupIndustry.trim(),
              signup_job_role: signupJobRole.trim(),
              ...signupLegalConsent,
            },
        }
    })
    if (error) throw error;
  }

  const completeSignupBusinessDetails = async (
    signupBusinessName: string,
    signupIndustry: string,
    signupJobRole: string,
  ) => {
    if (!session?.user) {
      throw new Error('No active session. Please sign in again.')
    }

    const cleanedBusinessName = signupBusinessName.trim()
    const cleanedIndustry = signupIndustry.trim()
    const cleanedJobRole = signupJobRole.trim()

    if (!cleanedBusinessName || !cleanedIndustry || !cleanedJobRole) {
      throw new Error('Please provide business name, industry, and role.')
    }

    const { data, error } = await supabase.auth.updateUser({
      data: {
        signup_business_name: cleanedBusinessName,
        signup_industry: cleanedIndustry,
        signup_job_role: cleanedJobRole,
      },
    })
    if (error) throw error

    // Ensure the JWT (used by backend auth) includes the latest metadata.
    const refreshed = await supabase.auth.refreshSession()
    if (refreshed.error) throw refreshed.error

    const nextSession = refreshed.data.session ?? null
    setRuntimeSession(nextSession)
    setSession(nextSession)
    setUser(prevUser => (nextSession?.user ? buildSyncedUser(nextSession.user, prevUser) : null))
    setLoading(false)
    setIsSynced(false)
    await syncUserWithBackend(nextSession)

    // Broadcast updated session to the extension.
    if (nextSession) {
      broadcastSessionToExtension(nextSession)
    }

    // Keep local state consistent even if refresh didn't return a session.
    if (!nextSession && data.user) {
      setUser(prevUser => buildSyncedUser(data.user, prevUser))
    }
  }

  const completePlanOnboarding = async (selectedPlanId?: string | null) => {
    if (!session?.user) {
      throw new Error('No active session. Please sign in again.')
    }

    const normalizedPlanId =
      typeof selectedPlanId === 'string' && selectedPlanId.trim().length > 0
        ? selectedPlanId.trim()
        : null

    const { data, error } = await supabase.auth.updateUser({
      data: {
        signup_plan_selected_at: new Date().toISOString(),
        signup_plan_selected_id: normalizedPlanId,
      },
    })
    if (error) throw error

    // Refresh JWT so route guards immediately see updated metadata.
    const refreshed = await supabase.auth.refreshSession()
    if (refreshed.error) throw refreshed.error

    const nextSession = refreshed.data.session ?? session
    setRuntimeSession(nextSession)
    setSession(nextSession)
    if (nextSession?.user) {
      setUser(prevUser => buildSyncedUser(nextSession.user, prevUser))
      broadcastSessionToExtension(nextSession)
    } else if (data.user) {
      setUser(prevUser => buildSyncedUser(data.user, prevUser))
    }
    setLoading(false)
    setIsSynced(false)
    await syncUserWithBackend(nextSession)
  }

  const updateUserMetadata = async (metadata: Record<string, unknown>) => {
    if (!session?.user) {
      throw new Error('No active session. Please sign in again.')
    }

    const nextMetadata = Object.entries(metadata || {}).reduce<Record<string, unknown>>((acc, [key, value]) => {
      if (!key) return acc
      acc[key] = value
      return acc
    }, {})

    if (Object.keys(nextMetadata).length === 0) {
      return
    }

    const { data, error } = await supabase.auth.updateUser({
      data: nextMetadata,
    })
    if (error) throw error

    const refreshed = await supabase.auth.refreshSession()
    if (refreshed.error) throw refreshed.error

    const nextSession = refreshed.data.session ?? session
    setRuntimeSession(nextSession)
    setSession(nextSession)
    if (nextSession?.user) {
      setUser(prevUser => buildSyncedUser(nextSession.user, prevUser))
      broadcastSessionToExtension(nextSession)
    } else if (data.user) {
      setUser(prevUser => buildSyncedUser(data.user, prevUser))
    }
    setLoading(false)
    setIsSynced(false)
    await syncUserWithBackend(nextSession)
  }

  const signInWithGoogle = async () => {
    const w = window as any
    const redirectTo = w.__STIMULIR_NATIVE__ ? 'stimulir://auth/callback' : `${window.location.origin}/auth/callback`
    const { error } = await supabase.auth.signInWithOAuth({
        provider: 'google',
        options: {
            redirectTo,
        }
    })
    if (error) throw error;
  }

  const signInWithMagicLink = async (email: string) => {
    const w = window as any
    const emailRedirectTo = w.__STIMULIR_NATIVE__ ? 'stimulir://auth/callback' : `${window.location.origin}/auth/callback`
    const { error } = await supabase.auth.signInWithOtp({
        email,
        options: {
            emailRedirectTo,
        }
    })
    if (error) throw error;
  }

  const signOut = async () => {
    // Notify extension BEFORE signing out (while we still have context)
    broadcastLogoutToExtension()

    // Capture the active user id before tearing the session down so we can
    // wipe their chat storage. Once the session is gone, resolveChatStorageNamespace
    // returns "anon" and the cleanup helpers can't target the right keys.
    const signingOutUserId = String(session?.user?.id || '').trim() || null

    await supabase.auth.signOut()
    clearImpersonationSession({ restoreProfile: true })
    setRuntimeSession(null)
    setSession(null)
    setUser(null)
    setIsSynced(false)
    clearCachedAuthSnapshot()
    purgeLegacyChatStorage()
    if (signingOutUserId) {
      clearChatStorageForUser(signingOutUserId)
    }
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
        completeSignupBusinessDetails,
        completePlanOnboarding,
        updateUserMetadata,
        syncUserWithBackend,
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
