import React, { useEffect, useMemo, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '@/lib/auth/auth-context';
import { Loader2, CheckCircle } from 'lucide-react';
import { clearReturnTo, normalizeMobileChatHomePath, resolvePostAuthPath } from '@/lib/navigation/continuity';
import { isChatFirstOnboardingEnabled } from '@/lib/flags';
import { useIsMobile } from '@/lib/hooks/useIsMobile';

export function AuthCallback() {
  const { user, loading } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const isMobile = useIsMobile();
  const [callbackError, setCallbackError] = useState<string | null>(null);
  const [graceElapsed, setGraceElapsed] = useState(false);
  const preferRootPostAuth = isChatFirstOnboardingEnabled();
  const targetPath = useMemo(
    () => {
      const resolved = resolvePostAuthPath(location.state, { preferRoot: preferRootPostAuth });
      return isMobile ? normalizeMobileChatHomePath(resolved) : resolved;
    },
    [isMobile, location.state, preferRootPostAuth]
  );

  const parsedCallbackError = useMemo(() => {
    const searchParams = new URLSearchParams(window.location.search);
    const hashParams = new URLSearchParams(window.location.hash.substring(1));

    return (
      searchParams.get('error_description') ||
      hashParams.get('error_description') ||
      searchParams.get('error') ||
      hashParams.get('error')
    );
  }, []);

  const hasOAuthPayload = useMemo(() => {
    const searchParams = new URLSearchParams(window.location.search);
    const hashParams = new URLSearchParams(window.location.hash.substring(1));
    return Boolean(
      searchParams.get('code') ||
      searchParams.get('error') ||
      hashParams.get('access_token') ||
      hashParams.get('refresh_token') ||
      hashParams.get('error')
    );
  }, []);

  useEffect(() => {
    if (!parsedCallbackError) {
      setCallbackError(null);
      return;
    }
    // Supabase may encode spaces as + in callback errors.
    setCallbackError(parsedCallbackError.replace(/\+/g, ' '));
  }, [parsedCallbackError]);

  useEffect(() => {
    if (!hasOAuthPayload) {
      setGraceElapsed(true);
      return;
    }
    const timeoutId = setTimeout(() => setGraceElapsed(true), 4000);
    return () => clearTimeout(timeoutId);
  }, [hasOAuthPayload]);

  useEffect(() => {
    // Wait for auth state to resolve
    if (!loading) {
      if (user) {
        // Successfully authenticated, redirect to previous location.
        clearReturnTo();
        navigate(targetPath, { replace: true });
      } else if (!callbackError && (!hasOAuthPayload || graceElapsed)) {
        // Auth failed, redirect to login
        navigate('/login', { replace: true });
      }
    }
  }, [callbackError, graceElapsed, hasOAuthPayload, targetPath, user, loading, navigate]);

  const showLoadingState = !callbackError && (loading || (hasOAuthPayload && !graceElapsed));

  return (
    <div className="min-h-screen bg-secondary/30 flex items-center justify-center">
      <div className="bg-card border border-border rounded-xl shadow-lg p-8 text-center">
        {showLoadingState ? (
          <>
            <Loader2 className="w-12 h-12 animate-spin text-primary mx-auto mb-4" />
            <h2 className="text-xl font-semibold text-foreground">Completing sign in...</h2>
            <p className="text-muted-foreground mt-2">Please wait</p>
          </>
        ) : user ? (
          <>
            <CheckCircle className="w-12 h-12 text-green-500 mx-auto mb-4" />
            <h2 className="text-xl font-semibold text-foreground">Sign in successful!</h2>
            <p className="text-muted-foreground mt-2">Redirecting...</p>
          </>
        ) : (
          <>
            <h2 className="text-xl font-semibold text-foreground">Sign in failed</h2>
            <p className="text-muted-foreground mt-2">
              {callbackError || 'Authentication callback did not return a session.'}
            </p>
            <button
              type="button"
              onClick={() => navigate('/login', { replace: true })}
              className="mt-4 rounded-lg border border-border bg-card px-4 py-2 text-sm font-medium text-foreground hover:bg-secondary/60"
            >
              Back to login
            </button>
          </>
        )}
      </div>
    </div>
  );
}
