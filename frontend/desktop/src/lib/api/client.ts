import axios from 'axios'
import { supabase } from '../supabase'
import { normalizeApiBaseUrl } from './base-url'
import { getRuntimeSession, getSessionSafely, setRuntimeSession } from '../auth/runtime-session'
import {
  getActiveImpersonationSession,
  IMPERSONATION_HEADER_NAME,
  shouldAttachImpersonationToPath,
} from '../auth/impersonation'

const ACTIVE_PROFILE_STORAGE_KEY = 'stimulir_active_profile_id'
let runtimeBusinessProfileId: string | null = null
const API_BASE_URL = normalizeApiBaseUrl(import.meta.env.VITE_API_URL || 'http://localhost:8000')

export function setRuntimeBusinessProfileId(profileId: string | null | undefined): void {
  const normalized = String(profileId || '').trim()
  runtimeBusinessProfileId = normalized.length > 0 ? normalized : null
}

export function getRuntimeBusinessProfileId(): string | undefined {
  return runtimeBusinessProfileId || undefined
}

/**
 * Custom error class for 403 responses where the backend indicates that
 * MFA verification is required (via the `X-MFA-Required` response header).
 * Consuming code can use `instanceof MFARequiredError` to gate UI flows.
 */
export class MFARequiredError extends Error {
  constructor(message?: string) {
    super(message || 'MFA verification required.')
    this.name = 'MFARequiredError'
  }
}

const apiClient = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json',
  },
})

apiClient.interceptors.request.use(async (config) => {
  const session = getRuntimeSession() ?? await getSessionSafely(1_500)

  if (session?.access_token) {
    config.headers.Authorization = `Bearer ${session.access_token}`
  }

  const explicitProfileId =
    config.params && typeof config.params === 'object'
      ? String((config.params as Record<string, unknown>).business_profile_id || '').trim()
      : ''

  const activeProfileId =
    getRuntimeBusinessProfileId() ||
    (typeof window !== 'undefined'
      ? String(window.localStorage.getItem(ACTIVE_PROFILE_STORAGE_KEY) || '').trim()
      : '')

  const resolvedProfileId = explicitProfileId || activeProfileId

  if (resolvedProfileId) {
    ;(config.headers as any)['X-Business-Profile-Id'] = resolvedProfileId
  }

  const impersonation = getActiveImpersonationSession(session?.user?.id ?? null)
  if (impersonation) {
    const pathname = (() => {
      try {
        return new URL(String(config.url || ''), API_BASE_URL).pathname
      } catch {
        return String(config.url || '')
      }
    })()
    if (shouldAttachImpersonationToPath(pathname)) {
      ;(config.headers as any)[IMPERSONATION_HEADER_NAME] = impersonation.userId
    }
  }

  return config
})

apiClient.interceptors.response.use(
  (response) => response,
  async (error) => {
    const originalRequest = error.config

    // Detect MFA-required 403 responses from the backend.
    // The `require_mfa` dependency sets the `X-MFA-Required: true` header
    // so we can distinguish it from regular 403s (e.g. RBAC denials).
    if (
      error.response?.status === 403 &&
      error.response?.headers?.['x-mfa-required'] === 'true'
    ) {
      return Promise.reject(new MFARequiredError(
        error.response?.data?.detail || 'MFA verification required.',
      ))
    }

    if (error.response?.status === 401 && !originalRequest._retry) {
      originalRequest._retry = true

      const { data: { session }, error: refreshError } = await supabase.auth.refreshSession()

      if (refreshError || !session) {
        // Redirect to login or handle logout
        return Promise.reject(error)
      }

      setRuntimeSession(session)
      originalRequest.headers.Authorization = `Bearer ${session.access_token}`
      return apiClient(originalRequest)
    }

    return Promise.reject(error)
  }
)

export default apiClient
