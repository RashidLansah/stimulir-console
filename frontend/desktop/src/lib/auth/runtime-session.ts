import type { Session } from '@supabase/supabase-js'

import { supabase } from '../supabase'

const AUTH_SESSION_TIMEOUT_MS = 5_000

let runtimeSession: Session | null = null

export function setRuntimeSession(session: Session | null): void {
  runtimeSession = session
}

export function getRuntimeSession(): Session | null {
  return runtimeSession
}

export async function getSessionSafely(timeoutMs: number = AUTH_SESSION_TIMEOUT_MS): Promise<Session | null> {
  if (runtimeSession?.access_token) {
    return runtimeSession
  }

  let timeoutHandle: ReturnType<typeof setTimeout> | null = null

  try {
    const result = await Promise.race([
      supabase.auth.getSession(),
      new Promise<never>((_, reject) => {
        timeoutHandle = setTimeout(() => {
          reject(new Error(`Supabase session init timed out after ${timeoutMs}ms`))
        }, timeoutMs)
      }),
    ])
    runtimeSession = result.data.session ?? null
    return runtimeSession
  } catch (error) {
    console.error('Failed to resolve Supabase session:', error)
    return runtimeSession
  } finally {
    if (timeoutHandle) clearTimeout(timeoutHandle)
  }
}
