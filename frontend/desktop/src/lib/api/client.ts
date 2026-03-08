import axios from 'axios'
import { supabase } from '../supabase'
import { normalizeApiBaseUrl } from './base-url'

const ACTIVE_PROFILE_STORAGE_KEY = 'stimulir_active_profile_id'
let runtimeBusinessProfileId: string | null = null

export function setRuntimeBusinessProfileId(profileId: string | null | undefined): void {
  const normalized = String(profileId || '').trim()
  runtimeBusinessProfileId = normalized.length > 0 ? normalized : null
}

export function getRuntimeBusinessProfileId(): string | undefined {
  return runtimeBusinessProfileId || undefined
}

const apiClient = axios.create({
  baseURL: normalizeApiBaseUrl(import.meta.env.VITE_API_URL || 'http://localhost:8000'),
  headers: {
    'Content-Type': 'application/json',
  },
})

apiClient.interceptors.request.use(async (config) => {
  const { data: { session } } = await supabase.auth.getSession()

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

  return config
})

apiClient.interceptors.response.use(
  (response) => response,
  async (error) => {
    const originalRequest = error.config

    if (error.response?.status === 401 && !originalRequest._retry) {
      originalRequest._retry = true

      const { data: { session }, error: refreshError } = await supabase.auth.refreshSession()

      if (refreshError || !session) {
        // Redirect to login or handle logout
        return Promise.reject(error)
      }

      originalRequest.headers.Authorization = `Bearer ${session.access_token}`
      return apiClient(originalRequest)
    }

    return Promise.reject(error)
  }
)

export default apiClient
