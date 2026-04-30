import { type ReactNode } from 'react';
import { hasCompletedPlanOnboarding, useAuth } from '@/lib/auth/auth-context';
import { Navigate, useLocation } from 'react-router-dom';
import { storeReturnToLocation } from '@/lib/navigation/continuity';
import { useBusiness } from '@/lib/business-context';
import { isChatFirstOnboardingEnabled } from '@/lib/flags';
import { useIsMobile } from '@/lib/hooks/useIsMobile';
import { getDefaultOpsWorkspace, resolveAppAccessPhase } from '@/lib/onboarding';
import { resolveLastOpsLaunchPath } from '@/lib/ops/routing';
import { RequireMFA } from '@/components/auth/RequireMFA';

function AuthGateFallback() {
  return (
    <div className="relative h-screen w-full bg-background" role="status" aria-live="polite" aria-label="Restoring session">
      <div className="absolute inset-x-0 top-0 h-0.5 bg-muted/60">
        <div className="h-full w-1/3 bg-emerald-500 motion-safe:animate-pulse" />
      </div>
    </div>
  );
}

export function RequireAuth({ children }: { children: ReactNode }) {
  const { user, loading, isSynced } = useAuth();
  const { activeProfile, profiles, loading: businessLoading } = useBusiness();
  const location = useLocation();
  const isMobile = useIsMobile();
  const chatFirstOnboarding = isChatFirstOnboardingEnabled();
  const setupSessionId = new URLSearchParams(location.search).get('session');
  const deferApprovedBootstrapGate = Boolean(
    chatFirstOnboarding &&
      user?.signup_status === 'approved' &&
      businessLoading &&
      !activeProfile &&
      profiles.length === 0
  );

  if (loading) {
    return <AuthGateFallback />;
  }

  if (!user) {
    storeReturnToLocation(location);
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  const needsBusinessDetails =
    user.signup_status === 'pending_approval' &&
    (!user.signup_business_name || !user.signup_industry || !user.signup_job_role);

  const pendingOrRejected = user.signup_status === 'rejected';
  const needsPlanSelection =
    user.signup_status === 'approved' &&
    Boolean(user.signup_requested_at) &&
    !hasCompletedPlanOnboarding(user);
  const accessPhase = deferApprovedBootstrapGate
    ? 'ready'
    : resolveAppAccessPhase({
        user,
        profiles,
        featureEnabled: chatFirstOnboarding,
      });

  if (!isSynced && user.signup_status === null && user.signup_status !== 'approved') {
    return <AuthGateFallback />;
  }

  if (needsBusinessDetails && location.pathname !== '/signup/details') {
    return <Navigate to="/signup/details" state={{ from: location }} replace />;
  }

  if (
    pendingOrRejected &&
    location.pathname !== '/signup/status' &&
    location.pathname !== '/signup/details'
  ) {
    return <Navigate to="/signup/status" state={{ from: location }} replace />;
  }

  if (chatFirstOnboarding) {
    if (accessPhase === 'needs_setup' && location.pathname !== '/setup/chat' && location.pathname !== '/signup/plan') {
      return <Navigate to="/setup/chat" state={{ from: location }} replace />;
    }

  if (accessPhase === 'ready' && location.pathname === '/setup/chat') {
    const defaultDomain = getDefaultOpsWorkspace(user);
    return (
        <Navigate
        to={isMobile
          ? `/ops/${defaultDomain}/inbox/new`
          : resolveLastOpsLaunchPath(defaultDomain, {
              businessProfileId: activeProfile?.id ?? profiles?.[0]?.id ?? null,
              chatSessionId: setupSessionId ?? undefined,
              forcePrimaryMode: 'chat',
            })}
        replace
      />
    );
  }
  }

  if (!chatFirstOnboarding && needsPlanSelection && location.pathname !== '/signup/plan') {
    return <Navigate to="/signup/plan" state={{ from: location }} replace />;
  }

  const mfaProfile = activeProfile ?? profiles[0] ?? null;
  const businessRequiresMfa = !deferApprovedBootstrapGate && Boolean(mfaProfile?.approval_workflows?.requires_mfa);

  return <RequireMFA enabled={businessRequiresMfa} requireEnrollment={businessRequiresMfa}>{children}</RequireMFA>;
}
