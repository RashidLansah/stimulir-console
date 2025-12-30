# Stimulir Console: Authentication Architecture

## Overview

Stimulir Console and Stimulir Browser share authentication using Supabase Auth. This allows seamless integration between the browser extension and the console application.

## Architecture

### Shared Authentication Flow

```
┌─────────────────────┐         ┌─────────────────────┐
│  Stimulir Browser   │         │  Stimulir Console   │
│  (Chrome Extension) │         │  (Desktop/Mobile)   │
└─────────────────────┘         └─────────────────────┘
         │                                │
         │  Login via Supabase Auth      │
         │────────────────────────────────│
         │                                │
         ▼                                ▼
┌─────────────────────────────────────────────┐
│         Supabase Auth                        │
│  - User Management                           │
│  - JWT Token Issuance                        │
│  - Token Validation                          │
└─────────────────────────────────────────────┘
         │                                │
         │  JWT Tokens                     │
         │────────────────────────────────│
         │                                │
         ▼                                ▼
┌─────────────────────┐         ┌─────────────────────┐
│  Chrome Storage     │         │  localStorage        │
│  (Extension)        │         │  (Console)           │
└─────────────────────┘         └─────────────────────┘
```

## Implementation

### Backend (FastAPI)

**Supabase Client Setup:**
```python
# backend/app/core/auth.py
from supabase import create_client, Client
import os
from typing import Optional

class AuthService:
    def __init__(self):
        self.supabase: Client = create_client(
            os.getenv("SUPABASE_URL"),
            os.getenv("SUPABASE_ANON_KEY")
        )
    
    async def verify_token(self, token: str) -> Optional[dict]:
        """Verify Supabase JWT token"""
        try:
            user = self.supabase.auth.get_user(token)
            return {
                "id": user.user.id,
                "email": user.user.email,
                "metadata": user.user.user_metadata
            }
        except Exception as e:
            return None
    
    async def get_current_user(self, token: str):
        """Get current user from token"""
        return await self.verify_token(token)
```

**FastAPI Dependency:**
```python
# backend/app/api/v1/auth.py
from fastapi import Depends, HTTPException, Header
from app.core.auth import AuthService

async def get_current_user(
    authorization: str = Header(None),
    auth_service: AuthService = Depends()
):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Not authenticated")
    
    token = authorization.split(" ")[1]
    user = await auth_service.get_current_user(token)
    
    if not user:
        raise HTTPException(status_code=401, detail="Invalid token")
    
    return user
```

### Frontend (React)

**Auth Context (Inspired by Precision Analytics):**
```typescript
// frontend/shared/lib/auth/auth-context.tsx
import { createContext, useContext, useState, useEffect } from 'react'
import { createClient } from '@supabase/supabase-js'

const supabase = createClient(
  import.meta.env.VITE_SUPABASE_URL,
  import.meta.env.VITE_SUPABASE_ANON_KEY
)

interface AuthContextType {
  user: any | null
  loading: boolean
  login: (email: string, password: string) => Promise<void>
  logout: () => Promise<void>
  getToken: () => Promise<string | null>
}

export const AuthContext = createContext<AuthContextType | undefined>(undefined)

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<any | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    // Check for existing session
    supabase.auth.getSession().then(({ data: { session } }) => {
      setUser(session?.user ?? null)
      setLoading(false)
    })

    // Listen for auth changes
    const { data: { subscription } } = supabase.auth.onAuthStateChange(
      (_event, session) => {
        setUser(session?.user ?? null)
        // Broadcast to other tabs (like Precision Analytics)
        if (typeof window !== 'undefined') {
          localStorage.setItem('stimulir_auth_sync', JSON.stringify({
            userId: session?.user?.id ?? null,
            timestamp: Date.now()
          }))
        }
      }
    )

    return () => subscription.unsubscribe()
  }, [])

  const login = async (email: string, password: string) => {
    const { data, error } = await supabase.auth.signInWithPassword({
      email,
      password
    })
    if (error) throw error
    setUser(data.user)
  }

  const logout = async () => {
    await supabase.auth.signOut()
    setUser(null)
  }

  const getToken = async () => {
    const { data: { session } } = await supabase.auth.getSession()
    return session?.access_token ?? null
  }

  return (
    <AuthContext.Provider value={{ user, loading, login, logout, getToken }}>
      {children}
    </AuthContext.Provider>
  )
}
```

**Cross-Tab Synchronization:**
```typescript
// Listen for auth changes from other tabs
useEffect(() => {
  const handleStorageChange = (e: StorageEvent) => {
    if (e.key === 'stimulir_auth_sync') {
      // Refresh auth state
      supabase.auth.getSession().then(({ data: { session } }) => {
        setUser(session?.user ?? null)
      })
    }
  }
  
  window.addEventListener('storage', handleStorageChange)
  return () => window.removeEventListener('storage', handleStorageChange)
}, [])
```

### Browser Extension Integration

**Chrome Extension Auth:**
```typescript
// chrome-extension/src/background/auth.ts
import { createClient } from '@supabase/supabase-js'

const supabase = createClient(
  process.env.VITE_SUPABASE_URL!,
  process.env.VITE_SUPABASE_ANON_KEY!
)

export async function login(email: string, password: string) {
  const { data, error } = await supabase.auth.signInWithPassword({
    email,
    password
  })
  
  if (error) throw error
  
  // Store token in Chrome storage
  await chrome.storage.local.set({
    supabase_token: data.session.access_token,
    supabase_refresh_token: data.session.refresh_token,
    user: data.user
  })
  
  return data
}

export async function getToken(): Promise<string | null> {
  const { supabase_token } = await chrome.storage.local.get('supabase_token')
  return supabase_token ?? null
}
```

**Console Reading Browser Token:**
```typescript
// frontend/shared/lib/auth/browser-integration.ts
export async function getBrowserToken(): Promise<string | null> {
  // Try to get token from Chrome extension storage
  // This requires messaging between console and extension
  return new Promise((resolve) => {
    chrome.runtime.sendMessage(
      'stimulir-browser-extension-id',
      { type: 'get_token' },
      (response) => {
        resolve(response?.token ?? null)
      }
    )
  })
}
```

## Token Management

### Token Refresh

**Automatic Refresh:**
```typescript
// Refresh token before expiration
useEffect(() => {
  const refreshInterval = setInterval(async () => {
    const { data: { session } } = await supabase.auth.getSession()
    if (session) {
      // Supabase handles refresh automatically
      // But we can manually refresh if needed
      await supabase.auth.refreshSession()
    }
  }, 15 * 60 * 1000) // Every 15 minutes
  
  return () => clearInterval(refreshInterval)
}, [])
```

### API Client Integration

**Axios Interceptor:**
```typescript
// frontend/shared/lib/api/client.ts
import axios from 'axios'
import { getToken } from './auth'

const apiClient = axios.create({
  baseURL: import.meta.env.VITE_API_URL
})

apiClient.interceptors.request.use(async (config) => {
  const token = await getToken()
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

apiClient.interceptors.response.use(
  (response) => response,
  async (error) => {
    if (error.response?.status === 401) {
      // Token expired, refresh
      await supabase.auth.refreshSession()
      // Retry request
      return apiClient.request(error.config)
    }
    return Promise.reject(error)
  }
)
```

## Impersonation (Optional, for Support)

**Inspired by Precision Analytics Overlord:**

```typescript
// frontend/shared/lib/auth/impersonation.ts
const ORIGINAL_TOKEN_KEY = 'original_token'
const IMPERSONATION_STATE_KEY = 'is_impersonating'
const IMPERSONATED_USER_KEY = 'impersonated_user'

export function startImpersonation(
  impersonationToken: string,
  targetUser: { id: string; email: string; name: string }
) {
  // Store original token
  const originalToken = getToken()
  sessionStorage.setItem(ORIGINAL_TOKEN_KEY, originalToken)
  
  // Set impersonation state
  sessionStorage.setItem(IMPERSONATION_STATE_KEY, 'true')
  sessionStorage.setItem(IMPERSONATED_USER_KEY, JSON.stringify(targetUser))
  
  // Apply impersonation token
  setToken(impersonationToken)
}

export function exitImpersonation() {
  const originalToken = sessionStorage.getItem(ORIGINAL_TOKEN_KEY)
  if (originalToken) {
    setToken(originalToken)
  }
  
  sessionStorage.removeItem(ORIGINAL_TOKEN_KEY)
  sessionStorage.removeItem(IMPERSONATION_STATE_KEY)
  sessionStorage.removeItem(IMPERSONATED_USER_KEY)
}
```

## Security Considerations

1. **Token Storage:**
   - Browser extension: Chrome storage (encrypted)
   - Console: localStorage (consider httpOnly cookies for production)

2. **Token Validation:**
   - Always validate tokens server-side
   - Check token expiration
   - Verify token signature

3. **HTTPS Only:**
   - All auth endpoints must use HTTPS in production
   - Secure cookie flags

4. **Rate Limiting:**
   - Limit login attempts
   - Limit token refresh requests
   - Monitor for suspicious activity

5. **Audit Logging:**
   - Log all authentication events
   - Log impersonation actions (if enabled)
   - Track token usage

## Environment Variables

```bash
# Backend
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_ANON_KEY=your-anon-key
SUPABASE_SERVICE_ROLE_KEY=your-service-role-key

# Frontend
VITE_SUPABASE_URL=https://your-project.supabase.co
VITE_SUPABASE_ANON_KEY=your-anon-key
```

## Testing

```bash
# Test login
curl -X POST https://your-project.supabase.co/auth/v1/token \
  -H "Content-Type: application/json" \
  -d '{"email": "test@example.com", "password": "password"}'

# Test token validation
curl -X GET http://localhost:8000/api/v1/auth/current \
  -H "Authorization: Bearer <token>"
```

