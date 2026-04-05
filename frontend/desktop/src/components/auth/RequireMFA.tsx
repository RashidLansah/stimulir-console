import { useState, useEffect, useCallback, type ReactNode } from 'react'
import { supabase } from '@/lib/supabase'
import { MFAVerify } from '@/components/auth/MFAVerify'
import { cn } from '@/lib/utils'
import { Loader2 } from 'lucide-react'

interface RequireMFAProps {
  children: ReactNode
  className?: string
  /**
   * When false, bypass MFA enforcement entirely for the current surface.
   * Defaults to true.
   */
  enabled?: boolean
  /**
   * When true, users without MFA enrolled will be blocked and shown a message
   * instead of being let through. Defaults to false (MFA optional if not enrolled).
   */
  requireEnrollment?: boolean
}

/**
 * Gate component that enforces MFA verification when the user has TOTP enrolled.
 *
 * Behaviour:
 * - If the user has no MFA factors enrolled and `requireEnrollment` is false,
 *   children are rendered immediately (MFA is optional).
 * - If the user has a verified TOTP factor but the session is aal1 (not yet
 *   verified this session), the MFAVerify challenge screen is shown.
 * - Once the session reaches aal2, children are rendered.
 */
export function RequireMFA({
  children,
  className,
  enabled = true,
  requireEnrollment = false,
}: RequireMFAProps) {
  const [status, setStatus] = useState<
    'loading' | 'needs_verify' | 'needs_enroll' | 'ok'
  >('loading')

  const checkMFA = useCallback(async () => {
    try {
      const { data: factorsData } = await supabase.auth.mfa.listFactors()
      if (!factorsData) {
        // Could not retrieve factors -- treat as ok to avoid blocking on error
        setStatus('ok')
        return
      }

      const verifiedTotp = factorsData.totp.filter((f) => f.status === 'verified')

      if (verifiedTotp.length === 0) {
        // No MFA enrolled
        setStatus(requireEnrollment ? 'needs_enroll' : 'ok')
        return
      }

      // Has verified factor -- check current assurance level
      const { data: aalData } =
        await supabase.auth.mfa.getAuthenticatorAssuranceLevel()

      if (!aalData) {
        // Fallback: cannot determine AAL, let through to avoid blocking
        setStatus('ok')
        return
      }

      if (aalData.currentLevel === 'aal2') {
        setStatus('ok')
      } else {
        setStatus('needs_verify')
      }
    } catch {
      // On error, default to ok to avoid locking the user out
      setStatus('ok')
    }
  }, [requireEnrollment])

  useEffect(() => {
    void checkMFA()
  }, [checkMFA])

  if (!enabled) {
    return <>{children}</>
  }

  if (status === 'loading') {
    return (
      <div
        className={cn(
          'flex h-screen items-center justify-center bg-background',
          className,
        )}
      >
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" />
          Checking security status...
        </div>
      </div>
    )
  }

  if (status === 'needs_verify') {
    return (
      <div
        className={cn(
          'flex h-screen items-center justify-center bg-background',
          className,
        )}
      >
        <MFAVerify
          onVerified={() => setStatus('ok')}
        />
      </div>
    )
  }

  if (status === 'needs_enroll') {
    return (
      <div
        className={cn(
          'flex h-screen items-center justify-center bg-background',
          className,
        )}
      >
        <div className="max-w-sm text-center">
          <p className="text-lg font-semibold text-foreground">
            MFA Required
          </p>
          <p className="mt-2 text-sm text-muted-foreground">
            Two-factor authentication must be enabled before you can access this
            area. Please go to your account settings to set up MFA.
          </p>
        </div>
      </div>
    )
  }

  return <>{children}</>
}
