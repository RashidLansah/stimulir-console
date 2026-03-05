import { type ReactNode } from 'react';
import { hasCompletedPlanOnboarding, useAuth } from '@/lib/auth/auth-context';
import { Navigate, useLocation } from 'react-router-dom';
import { storeReturnToLocation } from '@/lib/navigation/continuity';

export function RequireAuth({ children }: { children: ReactNode }) {
  const { user, loading, isSynced } = useAuth();
  const location = useLocation();

  if (loading) {
    return (
      <div className="flex items-center justify-center h-screen bg-background">
        <div className="w-12 h-12 border-4 border-primary border-t-transparent rounded-full animate-spin" />
      </div>
    );
  }

  if (!user) {
    storeReturnToLocation(location);
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  const needsBusinessDetails =
    user.signup_status === 'pending_approval' &&
    (!user.signup_business_name || !user.signup_industry || !user.signup_job_role);

  const pendingOrRejected =
    user.signup_status === 'pending_approval' || user.signup_status === 'rejected';
  const needsPlanSelection =
    user.signup_status === 'approved' &&
    Boolean(user.signup_requested_at) &&
    !hasCompletedPlanOnboarding(user);

  if (!isSynced && user.signup_status === null && user.signup_status !== 'approved') {
    return (
      <div className="flex items-center justify-center h-screen bg-background">
        <div className="w-12 h-12 border-4 border-primary border-t-transparent rounded-full animate-spin" />
      </div>
    );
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

  if (needsPlanSelection && location.pathname !== '/signup/plan') {
    return <Navigate to="/signup/plan" state={{ from: location }} replace />;
  }

  return children;
}
