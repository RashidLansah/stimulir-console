import React, { useEffect, useMemo, useState } from 'react';
import { useAuth } from '@/lib/auth/auth-context';
import { useNavigate, useLocation } from 'react-router-dom';
import { Loader2, Mail } from 'lucide-react';
import { publicAssetPath } from '@/lib/public-assets';
import { cn } from '@/lib/utils';
import { clearReturnTo, resolvePostAuthPath } from '@/lib/navigation/continuity';
import { isChatFirstOnboardingEnabled } from '@/lib/flags';

export function Login() {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [isSignUp, setIsSignUp] = useState(false);
  const [isMagicLink, setIsMagicLink] = useState(false);
  const [magicLinkSent, setMagicLinkSent] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [signupEmailSentTo, setSignupEmailSentTo] = useState<string | null>(null);
  const [fullName, setFullName] = useState('');
  const [signupBusinessName, setSignupBusinessName] = useState('');
  const [signupIndustry, setSignupIndustry] = useState('');
  const [signupJobRole, setSignupJobRole] = useState('');

  const industrySuggestions = useMemo(
    () => [
      'SaaS',
      'Agency',
      'E-commerce',
      'Professional Services',
      'Accounting / Bookkeeping',
      'Marketplace',
      'Real Estate',
      'Construction',
    ],
    []
  );

  const roleSuggestions = useMemo(
    () => [
      'Founder / Operator',
      'Founder / Operator (Finance)',
      'Founder / Operator (Growth)',
      'Founder / Operator (Engineering)',
      'Operations Lead',
      'Finance Manager',
      'Bookkeeper / Accountant',
    ],
    []
  );

  const {
    signInWithPassword,
    signUpWithPassword,
    signInWithGoogle,
    signInWithMagicLink,
    user,
    loading,
  } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const preferRootPostAuth = isChatFirstOnboardingEnabled();

  const from = useMemo(
    () => resolvePostAuthPath(location.state, { preferRoot: preferRootPostAuth }),
    [location.state, preferRootPostAuth]
  );

  useEffect(() => {
    const params = new URLSearchParams(location.search);
    const signupParam = (params.get('signup') || '').trim().toLowerCase();
    const modeParam = (params.get('mode') || '').trim().toLowerCase();
    const shouldOpenSignup = signupParam === '1' || signupParam === 'true' || modeParam === 'signup';
    if (shouldOpenSignup) {
      setIsSignUp(true);
      setIsMagicLink(false);
      setMagicLinkSent(false);
    }
  }, [location.search]);

  useEffect(() => {
    if (!loading && user) {
      clearReturnTo();
      navigate(from, { replace: true });
    }
  }, [from, loading, navigate, user]);

  const handlePasswordAuth = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsLoading(true);
    setError(null);
    setSignupEmailSentTo(null);

      try {
        if (isSignUp) {
        const trimmedEmail = email.trim();
        await signUpWithPassword(
          trimmedEmail,
          password,
          fullName.trim(),
          signupBusinessName.trim(),
          signupIndustry.trim(),
          signupJobRole.trim(),
        );
        setSignupEmailSentTo(trimmedEmail);
      } else {
        await signInWithPassword(email.trim(), password);
        clearReturnTo();
        navigate(from, { replace: true });
      }
    } catch (err: any) {
      console.error('Auth failed:', err);
      setError(err.message || `Failed to ${isSignUp ? 'sign up' : 'sign in'}`);
    } finally {
      setIsLoading(false);
    }
  };

  const handleMagicLinkLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsLoading(true);
    setError(null);

    try {
      await signInWithMagicLink(email.trim());
      setMagicLinkSent(true);
    } catch (err: any) {
      console.error('Magic link failed:', err);
      setError(err.message || 'Failed to send magic link');
    } finally {
      setIsLoading(false);
    }
  };

  const handleGoogleLogin = async () => {
    setIsLoading(true);
    setError(null);
    try {
      await signInWithGoogle();
      // OAuth will redirect, so we don't need to navigate here
    } catch (err: any) {
      console.error('Google login failed:', err);
      setError(err.message || 'Failed to continue with Google');
      setIsLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-background flex items-center justify-center p-4">
      <div className="bg-card border border-border rounded-xl shadow-lg w-full max-w-md p-8">
        <div className="flex flex-col items-center mb-8">
            <img
              src={publicAssetPath('icon-48.png')}
              alt="Stimulir"
              className="w-12 h-12 mb-4"
            />
          <h1 className="text-2xl font-bold text-foreground">Stimulir Console</h1>
          <p className="text-muted-foreground text-sm mt-2">
            {isSignUp ? 'Create your account' : 'Sign in to your workspace'}
          </p>
        </div>

        {error && (
          <div className="bg-destructive/10 text-destructive text-sm p-3 rounded-lg mb-6">
            {error}
          </div>
        )}

        {signupEmailSentTo ? (
          <div className="text-center space-y-4">
            <div className="w-12 h-12 bg-[#c9a07a]/15 rounded-full flex items-center justify-center mx-auto">
              <Mail className="w-6 h-6 text-[#8b6841]" />
            </div>
            <h3 className="text-lg font-medium">Verify your email</h3>
            <p className="text-muted-foreground">
              We sent a verification email to <span className="font-medium text-foreground">{signupEmailSentTo}</span>.
              Open that email and verify your account to continue.
            </p>
            <div className="rounded-lg border border-[#c9a07a]/35 bg-[#fff8dd] px-4 py-3 text-left text-xs text-muted-foreground">
              After verification, sign in and your signup request will move to admin approval.
            </div>
            <div className="space-y-2">
              <button
                onClick={() => {
                  setSignupEmailSentTo(null);
                  setIsSignUp(false);
                  setIsMagicLink(false);
                  setError(null);
                  setFullName('');
                }}
                className="text-primary text-sm hover:underline"
              >
                Back to sign in
              </button>
              <button
                onClick={() => {
                  setSignupEmailSentTo(null);
                  setError(null);
                }}
                className="block w-full text-muted-foreground text-sm hover:text-foreground"
              >
                Use a different email
              </button>
            </div>
          </div>
        ) : magicLinkSent ? (
          <div className="text-center space-y-4">
            <div className="w-12 h-12 bg-green-100 rounded-full flex items-center justify-center mx-auto">
              <Mail className="w-6 h-6 text-green-600" />
            </div>
            <h3 className="text-lg font-medium">Check your email</h3>
            <p className="text-muted-foreground">
              We've sent a magic link to <span className="font-medium text-foreground">{email}</span>.
              Click the link to sign in.
            </p>
            <button
              onClick={() => {
                setMagicLinkSent(false);
                setError(null);
              }}
              className="text-primary text-sm hover:underline mt-4"
            >
              Back to login
            </button>
          </div>
        ) : (
          <>
            <button
              onClick={handleGoogleLogin}
              disabled={isLoading}
              className="w-full flex items-center justify-center gap-3 bg-white text-gray-800 border border-gray-300 hover:bg-gray-50 font-medium py-2.5 px-4 rounded-lg transition-all shadow-sm mb-6 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {isLoading ? (
                <Loader2 className="w-5 h-5 animate-spin" />
              ) : (
                <svg className="w-5 h-5" viewBox="0 0 24 24">
                  <path
                    fill="#4285F4"
                    d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"
                  />
                  <path
                    fill="#34A853"
                    d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"
                  />
                  <path
                    fill="#FBBC05"
                    d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.84z"
                  />
                  <path
                    fill="#EA4335"
                    d="M12 4.75c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 1.09 14.97 0 12 0 7.7 0 3.99 2.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z"
                  />
                </svg>
              )}
              Continue with Google
            </button>

            <div className="relative mb-6">
              <div className="absolute inset-0 flex items-center">
                <span className="w-full border-t border-border" />
              </div>
              <div className="relative flex justify-center text-xs uppercase">
                <span className="bg-card px-2 text-muted-foreground">Or continue with email</span>
              </div>
            </div>

            <form onSubmit={isMagicLink ? handleMagicLinkLogin : handlePasswordAuth} className="space-y-4">
              {isSignUp && (
                <div>
                  <label className="block text-sm font-medium text-foreground mb-1.5">
                    Full Name
                  </label>
                  <input
                    type="text"
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    className="w-full px-4 py-2.5 bg-secondary/50 border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/50 transition-all"
                    placeholder="Jane Doe"
                    required={isSignUp}
                  />
                </div>
              )}

              <div>
                <label className="block text-sm font-medium text-foreground mb-1.5">
                  Email
                </label>
                <input
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="w-full px-4 py-2.5 bg-background border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/50 transition-all"
                  placeholder="name@company.com"
                  required
                />
              </div>

	                {!isMagicLink && (
                  <div>
                    <label className="block text-sm font-medium text-foreground mb-1.5">
                      Password
                  </label>
                  <input
                    type="password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className="w-full px-4 py-2.5 bg-background border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/50 transition-all"
                    placeholder="••••••••"
                    required
                    minLength={6}
                  />
                  {isSignUp && (
                    <p className="text-xs text-muted-foreground mt-1.5">
                      Password must be at least 6 characters
                    </p>
                  )}
                </div>
              )}

              {isSignUp && (
                <>
                  <div>
                    <label className="block text-sm font-medium text-foreground mb-1.5">
                      Business Name
                    </label>
                    <input
                      type="text"
                      value={signupBusinessName}
                      onChange={(e) => setSignupBusinessName(e.target.value)}
                      className="w-full px-4 py-2.5 bg-background border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/50 transition-all"
                      placeholder="Acme, Inc."
                      required={isSignUp}
                    />
                  </div>

                  <div>
                    <label className="block text-sm font-medium text-foreground mb-1.5">
                      Industry
                    </label>
                    <input
                      type="text"
                      value={signupIndustry}
                      onChange={(e) => setSignupIndustry(e.target.value)}
                      list="signup-industry-options"
                      className="w-full px-4 py-2.5 bg-background border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/50 transition-all"
                      placeholder="SaaS, Agency, E-commerce"
                      required={isSignUp}
                    />
                    <datalist id="signup-industry-options">
                      {industrySuggestions.map((item) => (
                        <option key={item} value={item} />
                      ))}
                    </datalist>
                  </div>

                  <div>
                    <label className="block text-sm font-medium text-foreground mb-1.5">
                      Role
                    </label>
                    <input
                      type="text"
                      value={signupJobRole}
                      onChange={(e) => setSignupJobRole(e.target.value)}
                      list="signup-role-options"
                      className="w-full px-4 py-2.5 bg-background border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/50 transition-all"
                      placeholder="Founder / Operator"
                      required={isSignUp}
                    />
                    <datalist id="signup-role-options">
                      {roleSuggestions.map((item) => (
                        <option key={item} value={item} />
                      ))}
                    </datalist>
                  </div>
                </>
              )}

              <button
                type="submit"
                disabled={isLoading}
                className={cn(
                  "w-full flex items-center justify-center py-2.5 px-4 rounded-lg text-primary-foreground font-medium transition-all mt-6",
                  isLoading ? "bg-primary/70 cursor-not-allowed" : "bg-primary hover:opacity-90 shadow-md hover:shadow-lg"
                )}
              >
                {isLoading ? (
                  <>
                    <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                    {isMagicLink ? 'Sending Link...' : (isSignUp ? 'Creating Account...' : 'Signing in...')}
                  </>
                ) : (
                  isMagicLink ? 'Send Magic Link' : (isSignUp ? 'Create Account' : 'Sign In')
                )}
              </button>
            </form>

            <div className="mt-4 space-y-2 text-center">
              <button
                type="button"
                onClick={() => {
                  setIsMagicLink(!isMagicLink);
                  setError(null);
                  setSignupEmailSentTo(null);
                  setFullName('');
                  setSignupBusinessName('');
                  setSignupIndustry('');
                  setSignupJobRole('');
                }}
                className="text-sm text-primary hover:underline block"
              >
                {isMagicLink ? 'Sign in with password instead' : 'Sign in with magic link instead'}
              </button>

              {!isMagicLink && (
                <button
                  type="button"
                  onClick={() => {
                    setIsSignUp(!isSignUp);
                    setError(null);
                    setSignupEmailSentTo(null);
                    setFullName('');
                    setSignupBusinessName('');
                    setSignupIndustry('');
                    setSignupJobRole('');
                  }}
                  className="text-sm text-muted-foreground hover:text-foreground block"
                >
                  {isSignUp ? 'Already have an account? Sign in' : "Don't have an account? Sign up"}
                </button>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
