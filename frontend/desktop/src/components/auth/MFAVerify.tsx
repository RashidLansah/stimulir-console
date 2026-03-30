import { useState, useCallback, useRef, useEffect } from 'react'
import { supabase } from '@/lib/supabase'
import { cn } from '@/lib/utils'
import { ShieldCheck, Loader2, AlertTriangle } from 'lucide-react'

interface MFAVerifyProps {
  className?: string
  /** Called after the user successfully verifies and the session upgrades to aal2. */
  onVerified?: () => void
}

export function MFAVerify({ className, onVerified }: MFAVerifyProps) {
  const [code, setCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [factorId, setFactorId] = useState<string | null>(null)
  const [resolving, setResolving] = useState(true)
  const inputRef = useRef<HTMLInputElement>(null)

  // Resolve the first verified TOTP factor on mount
  useEffect(() => {
    let cancelled = false
    const resolve = async () => {
      try {
        const { data, error: listError } = await supabase.auth.mfa.listFactors()
        if (listError || !data) {
          if (!cancelled) setResolving(false)
          return
        }
        const verifiedTotp = data.totp.filter((f) => f.status === 'verified')
        if (!cancelled) {
          setFactorId(verifiedTotp[0]?.id ?? null)
          setResolving(false)
        }
      } catch {
        if (!cancelled) setResolving(false)
      }
    }
    void resolve()
    return () => {
      cancelled = true
    }
  }, [])

  // Auto-focus code input once factor is resolved
  useEffect(() => {
    if (!resolving && factorId && inputRef.current) {
      inputRef.current.focus()
    }
  }, [resolving, factorId])

  const handleVerify = useCallback(async () => {
    if (!factorId || code.length !== 6) return
    setLoading(true)
    setError(null)
    try {
      const { data: challengeData, error: challengeError } =
        await supabase.auth.mfa.challenge({ factorId })
      if (challengeError) throw challengeError
      if (!challengeData) throw new Error('No challenge data returned.')

      const { error: verifyError } = await supabase.auth.mfa.verify({
        factorId,
        challengeId: challengeData.id,
        code,
      })
      if (verifyError) throw verifyError

      onVerified?.()
    } catch (err: any) {
      setError(err?.message || 'Invalid code. Please try again.')
      setCode('')
    } finally {
      setLoading(false)
    }
  }, [factorId, code, onVerified])

  const handleCodeChange = (value: string) => {
    const sanitized = value.replace(/\D/g, '').slice(0, 6)
    setCode(sanitized)
  }

  if (resolving) {
    return (
      <div
        className={cn(
          'flex min-h-[280px] items-center justify-center',
          className,
        )}
      >
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" />
          Preparing verification...
        </div>
      </div>
    )
  }

  if (!factorId) {
    return (
      <div
        className={cn(
          'flex min-h-[280px] items-center justify-center',
          className,
        )}
      >
        <div className="text-center">
          <AlertTriangle className="mx-auto h-8 w-8 text-amber-500" />
          <p className="mt-3 text-sm text-muted-foreground">
            No MFA factor found. Please contact support.
          </p>
        </div>
      </div>
    )
  }

  return (
    <div
      className={cn(
        'flex min-h-[280px] flex-col items-center justify-center px-4',
        className,
      )}
    >
      <div className="w-full max-w-sm space-y-6 text-center">
        <div>
          <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-full bg-primary/10">
            <ShieldCheck className="h-7 w-7 text-primary" />
          </div>
          <h2 className="mt-4 text-xl font-semibold text-foreground">
            Two-Factor Verification
          </h2>
          <p className="mt-1 text-sm text-muted-foreground">
            Enter the 6-digit code from your authenticator app to continue.
          </p>
        </div>

        <div className="space-y-3">
          <input
            ref={inputRef}
            type="text"
            inputMode="numeric"
            autoComplete="one-time-code"
            maxLength={6}
            value={code}
            onChange={(e) => handleCodeChange(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && code.length === 6) {
                void handleVerify()
              }
            }}
            placeholder="000000"
            className="w-full rounded-lg border bg-background px-4 py-3 text-center font-mono text-xl tracking-[0.4em] text-foreground placeholder:text-muted-foreground/40 focus:outline-none focus:ring-2 focus:ring-ring"
          />

          <button
            type="button"
            onClick={handleVerify}
            disabled={loading || code.length !== 6}
            className="flex w-full items-center justify-center gap-2 rounded-lg bg-primary px-4 py-2.5 text-sm font-medium text-primary-foreground transition-colors hover:bg-primary/90 disabled:opacity-50"
          >
            {loading ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <ShieldCheck className="h-4 w-4" />
            )}
            Verify
          </button>
        </div>

        {error && (
          <div className="flex items-start gap-2 rounded-lg border border-destructive/20 bg-destructive/5 px-3 py-2 text-left text-sm text-destructive">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            {error}
          </div>
        )}

        <p className="text-xs text-muted-foreground">
          Open your authenticator app (Google Authenticator, Authy, 1Password, etc.)
          and enter the current code for Stimulir.
        </p>
      </div>
    </div>
  )
}
