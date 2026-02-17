import axios from 'axios'
import { supabase } from '../supabase'
import { normalizeApiBaseUrl } from './base-url'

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
