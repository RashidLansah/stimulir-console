import { useEffect } from 'react';
import { Navigate } from 'react-router-dom';
import { CheckCircle2, Mail, RefreshCw, ShieldCheck } from 'lucide-react';
import { hasCompletedPlanOnboarding, useAuth } from '@/lib/auth/auth-context';

export function SignupStatus() {
  const {
    user,
    loading,
    isSynced,
    syncUserWithBackend,
  } = useAuth();

  useEffect(() => {
    if (!isSynced) {
      void syncUserWithBackend();
    }
  }, [isSynced, syncUserWithBackend]);

  if (loading) {
    return (
      <div className="min-h-screen bg-gradient-to-br from-secondary/20 via-background to-secondary/10 flex items-center justify-center">
        <div className="w-12 h-12 border-4 border-primary border-t-transparent rounded-full animate-spin" />
      </div>
    );
  }

  if (!user) {
    return <Navigate to="/login" replace />;
  }

  if (user.signup_status === 'approved') {
    return <Navigate to={hasCompletedPlanOnboarding(user) ? "/ops/finance" : "/signup/plan"} replace />;
  }

  const status = user.signup_status ?? 'pending_approval';
  const isRejected = status === 'rejected';

  return (
    <div className="min-h-screen bg-gradient-to-b from-[#fffaf0] via-background to-[#fff5da] flex items-center justify-center p-4">
      <div className="w-full max-w-lg">
        <div className="bg-card border border-[#c9a07a]/30 rounded-2xl shadow-lg shadow-[#c9a07a]/10 p-8 text-center">
          <div className="mx-auto mb-6 h-16 w-16 rounded-full bg-[#c9a07a]/15 flex items-center justify-center">
            {isRejected ? (
              <Mail className="w-7 h-7 text-destructive" />
            ) : (
              <ShieldCheck className="w-7 h-7 text-[#b38755]" />
            )}
          </div>

          <h1 className="text-2xl font-semibold text-foreground mb-2">
            {isRejected ? 'Signup blocked' : 'Account under review'}
          </h1>

          <p className="text-muted-foreground mb-6">
            {isRejected
              ? 'Your signup request was not approved yet by admin.'
              : 'We received your signup request and it has been sent to an admin for approval.'}
          </p>

          <div className="rounded-xl border border-[#c9a07a]/30 bg-[#fff8dd] p-4 text-left text-sm text-muted-foreground space-y-3">
            <p><span className="font-semibold text-foreground">Email:</span> {user.email}</p>
            <p><span className="font-semibold text-foreground">Business:</span> {user.signup_business_name || 'Not provided'}</p>
            <p><span className="font-semibold text-foreground">Industry:</span> {user.signup_industry || 'Not provided'}</p>
            <p><span className="font-semibold text-foreground">Role:</span> {user.signup_job_role || 'Not provided'}</p>
            {isRejected && user.approval_notes ? (
              <p><span className="font-semibold text-foreground">Admin notes:</span> {user.approval_notes}</p>
            ) : (
              <p><span className="font-semibold text-foreground">Status:</span> {status.replace('_', ' ')}</p>
            )}
          </div>

          <div className="mt-7">
            <button
              onClick={() => {
                void syncUserWithBackend();
              }}
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-[#FFC800] text-[#4a3600] font-medium shadow hover:brightness-95"
            >
              <RefreshCw className="w-4 h-4" />
              Refresh status
            </button>
          </div>

          {!isRejected && (
            <div className="mt-6 flex items-center justify-center gap-2 text-sm text-muted-foreground">
              <Mail className="w-4 h-4" />
              <span>Email confirmation is required and admin has been notified.</span>
            </div>
          )}

          <div className="mt-4 text-sm text-muted-foreground">
            <CheckCircle2 className="inline-block w-4 h-4 mr-1.5 text-[#b38755]" />
            You can close this tab and come back once approved.
          </div>
        </div>
      </div>
    </div>
  );
}
