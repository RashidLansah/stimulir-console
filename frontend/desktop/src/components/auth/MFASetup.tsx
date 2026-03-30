import { useState, useCallback, useRef, useEffect } from 'react'
import { supabase } from '@/lib/supabase'
import { cn } from '@/lib/utils'
import {
  Shield,
  ShieldCheck,
  Copy,
  Check,
  Loader2,
  AlertTriangle,
  X,
  ChevronDown,
  ChevronUp,
} from 'lucide-react'

type MFASetupStep = 'idle' | 'enrolling' | 'verify' | 'success' | 'error'

interface EnrollmentData {
  factorId: string
  qrCodeUri: string
  secret: string
  uri: string
}

interface MFASetupProps {
  className?: string
  /** Called after MFA is successfully verified and the session upgraded to aal2. */
  onSuccess?: () => void
}

export function MFASetup({ className, onSuccess }: MFASetupProps) {
  const [step, setStep] = useState<MFASetupStep>('idle')
  const [enrollment, setEnrollment] = useState<EnrollmentData | null>(null)
  const [code, setCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [copiedSecret, setCopiedSecret] = useState(false)
  const [hasExistingFactor, setHasExistingFactor] = useState(false)
  const [checkingFactors, setCheckingFactors] = useState(true)
  const [expanded, setExpanded] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)

  // Check whether the user already has a verified TOTP factor
  useEffect(() => {
    let cancelled = false
    const checkFactors = async () => {
      try {
        const { data, error: listError } = await supabase.auth.mfa.listFactors()
        if (listError || !data) {
          if (!cancelled) setCheckingFactors(false)
          return
        }
        const verifiedTotp = data.totp.filter((f) => f.status === 'verified')
        if (!cancelled) {
          setHasExistingFactor(verifiedTotp.length > 0)
          setCheckingFactors(false)
        }
      } catch {
        if (!cancelled) setCheckingFactors(false)
      }
    }
    void checkFactors()
    return () => {
      cancelled = true
    }
  }, [step])

  const handleEnroll = useCallback(async () => {
    setStep('enrolling')
    setError(null)
    setLoading(true)
    try {
      const { data, error: enrollError } = await supabase.auth.mfa.enroll({
        factorType: 'totp',
        friendlyName: 'Stimulir Authenticator',
      })
      if (enrollError) throw enrollError
      if (!data) throw new Error('No enrollment data returned.')
      setEnrollment({
        factorId: data.id,
        qrCodeUri: data.totp.qr_code,
        secret: data.totp.secret,
        uri: data.totp.uri,
      })
      setStep('verify')
    } catch (err: any) {
      setError(err?.message || 'Failed to start MFA enrollment.')
      setStep('error')
    } finally {
      setLoading(false)
    }
  }, [])

  const handleVerify = useCallback(async () => {
    if (!enrollment || code.length !== 6) return
    setLoading(true)
    setError(null)
    try {
      const { data: challengeData, error: challengeError } =
        await supabase.auth.mfa.challenge({ factorId: enrollment.factorId })
      if (challengeError) throw challengeError
      if (!challengeData) throw new Error('No challenge data returned.')

      const { error: verifyError } = await supabase.auth.mfa.verify({
        factorId: enrollment.factorId,
        challengeId: challengeData.id,
        code,
      })
      if (verifyError) throw verifyError

      setStep('success')
      setExpanded(false)
      onSuccess?.()
    } catch (err: any) {
      setError(err?.message || 'Verification failed. Check your code and try again.')
    } finally {
      setLoading(false)
    }
  }, [enrollment, code, onSuccess])

  const handleDisable = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const { data } = await supabase.auth.mfa.listFactors()
      if (!data) throw new Error('Could not retrieve MFA factors.')
      const verifiedTotp = data.totp.filter((f) => f.status === 'verified')
      for (const factor of verifiedTotp) {
        const { error: unenrollError } = await supabase.auth.mfa.unenroll({
          factorId: factor.id,
        })
        if (unenrollError) throw unenrollError
      }
      setHasExistingFactor(false)
      setStep('idle')
      setExpanded(false)
    } catch (err: any) {
      setError(err?.message || 'Failed to disable MFA.')
    } finally {
      setLoading(false)
    }
  }, [])

  const handleCopySecret = useCallback(() => {
    if (!enrollment?.secret) return
    navigator.clipboard.writeText(enrollment.secret).then(() => {
      setCopiedSecret(true)
      setTimeout(() => setCopiedSecret(false), 2000)
    })
  }, [enrollment?.secret])

  const handleCodeChange = (value: string) => {
    const sanitized = value.replace(/\D/g, '').slice(0, 6)
    setCode(sanitized)
  }

  // Focus the code input when stepping to verify
  useEffect(() => {
    if (step === 'verify' && inputRef.current) {
      inputRef.current.focus()
    }
  }, [step])

  if (checkingFactors) {
    return (
      <div className={cn('flex items-center gap-2 text-sm text-muted-foreground py-3', className)}>
        <Loader2 className="h-4 w-4 animate-spin" />
        Checking MFA status...
      </div>
    )
  }

  // Already enrolled — collapsed summary with expand option
  if (hasExistingFactor && step !== 'success') {
    return (
      <div className={cn('rounded-lg border border-border bg-secondary/30', className)}>
        <button
          type="button"
          onClick={() => setExpanded(!expanded)}
          className="flex w-full items-center justify-between px-4 py-3"
        >
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-emerald-600" />
            <span className="text-sm font-medium text-emerald-700">MFA Enabled</span>
            <span className="text-xs text-muted-foreground">Authenticator app connected</span>
          </div>
          {expanded ? (
            <ChevronUp className="h-4 w-4 text-muted-foreground" />
          ) : (
            <ChevronDown className="h-4 w-4 text-muted-foreground" />
          )}
        </button>
        {expanded && (
          <div className="border-t border-border px-4 py-3 space-y-3">
            <p className="text-xs text-muted-foreground">
              Your account is protected with TOTP-based two-factor authentication.
              You will be prompted for a code after signing in.
            </p>
            {error && (
              <div className="flex items-start gap-2 rounded-lg border border-destructive/20 bg-destructive/5 px-3 py-2 text-sm text-destructive">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                {error}
              </div>
            )}
            <button
              type="button"
              onClick={handleDisable}
              disabled={loading}
              className="flex items-center gap-2 rounded-lg border border-destructive/30 px-3 py-1.5 text-xs font-medium text-destructive transition-colors hover:bg-destructive/5 disabled:opacity-50"
            >
              {loading ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <X className="h-3.5 w-3.5" />
              )}
              Disable MFA
            </button>
          </div>
        )}
      </div>
    )
  }

  // Success state — collapsed with expand
  if (step === 'success') {
    return (
      <div className={cn('rounded-lg border border-border bg-secondary/30', className)}>
        <button
          type="button"
          onClick={() => setExpanded(!expanded)}
          className="flex w-full items-center justify-between px-4 py-3"
        >
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-emerald-600" />
            <span className="text-sm font-medium text-emerald-700">MFA Enabled</span>
            <span className="text-xs text-muted-foreground">Just configured</span>
          </div>
          {expanded ? (
            <ChevronUp className="h-4 w-4 text-muted-foreground" />
          ) : (
            <ChevronDown className="h-4 w-4 text-muted-foreground" />
          )}
        </button>
        {expanded && (
          <div className="border-t border-border px-4 py-3 space-y-3">
            <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2">
              <p className="text-xs font-medium text-amber-800">Important</p>
              <p className="mt-0.5 text-xs text-amber-700">
                Make sure your authenticator app is backed up. If you lose access,
                contact support to regain account access.
              </p>
            </div>
          </div>
        )}
      </div>
    )
  }

  // Idle / enrolling / verify / error states
  return (
    <div className={cn('space-y-3', className)}>
      {/* Step: idle -- show enable button */}
      {step === 'idle' && (
        <button
          type="button"
          onClick={handleEnroll}
          disabled={loading}
          className="flex items-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground transition-colors hover:bg-primary/90 disabled:opacity-50"
        >
          {loading ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <Shield className="h-4 w-4" />
          )}
          Enable Two-Factor Authentication
        </button>
      )}

      {/* Step: enrolling */}
      {step === 'enrolling' && (
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" />
          Setting up authenticator...
        </div>
      )}

      {/* Step: verify -- QR code + code input */}
      {step === 'verify' && enrollment && (
        <div className="rounded-lg border border-border bg-secondary/20 p-4 space-y-4">
          <div className="space-y-2">
            <p className="text-sm font-medium text-foreground">
              1. Scan this QR code with your authenticator app
            </p>
            <div className="flex justify-center rounded-lg border bg-white p-3">
              <img
                src={enrollment.qrCodeUri}
                alt="MFA QR Code"
                className="h-40 w-40"
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <p className="text-xs font-medium text-foreground">
              Or enter this key manually
            </p>
            <div className="flex items-center gap-2">
              <code className="flex-1 rounded-md border bg-muted px-2.5 py-1.5 font-mono text-xs tracking-wider text-foreground select-all">
                {enrollment.secret}
              </code>
              <button
                type="button"
                onClick={handleCopySecret}
                className="shrink-0 rounded-md border px-2 py-1.5 text-muted-foreground transition-colors hover:bg-secondary"
                title="Copy secret key"
              >
                {copiedSecret ? (
                  <Check className="h-3.5 w-3.5 text-emerald-600" />
                ) : (
                  <Copy className="h-3.5 w-3.5" />
                )}
              </button>
            </div>
          </div>

          <div className="space-y-2">
            <p className="text-sm font-medium text-foreground">
              2. Enter the 6-digit code
            </p>
            <div className="flex items-center gap-3">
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
                className="w-32 rounded-lg border bg-background px-3 py-2 text-center font-mono text-lg tracking-[0.3em] text-foreground placeholder:text-muted-foreground/50 focus:outline-none focus:ring-2 focus:ring-ring"
              />
              <button
                type="button"
                onClick={handleVerify}
                disabled={loading || code.length !== 6}
                className="flex items-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground transition-colors hover:bg-primary/90 disabled:opacity-50"
              >
                {loading ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <ShieldCheck className="h-4 w-4" />
                )}
                Verify
              </button>
            </div>
          </div>

          {error && (
            <div className="flex items-start gap-2 rounded-lg border border-destructive/20 bg-destructive/5 px-3 py-2 text-sm text-destructive">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              {error}
            </div>
          )}

          <button
            type="button"
            onClick={() => {
              setStep('idle')
              setEnrollment(null)
              setCode('')
              setError(null)
            }}
            className="text-xs text-muted-foreground transition-colors hover:text-foreground"
          >
            Cancel setup
          </button>
        </div>
      )}

      {/* Step: error */}
      {step === 'error' && (
        <div className="space-y-2">
          <div className="flex items-start gap-2 rounded-lg border border-destructive/20 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            {error || 'An unexpected error occurred.'}
          </div>
          <button
            type="button"
            onClick={() => {
              setStep('idle')
              setError(null)
            }}
            className="text-xs font-medium text-primary transition-colors hover:text-primary/80"
          >
            Try again
          </button>
        </div>
      )}
    </div>
  )
}
