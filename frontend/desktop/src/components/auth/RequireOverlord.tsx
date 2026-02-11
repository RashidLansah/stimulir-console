import { type ReactNode } from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { useAuth } from '@/lib/auth/auth-context';

export function RequireOverlord({ children }: { children: ReactNode }) {
  const { user, loading, isSynced } = useAuth();
  const location = useLocation();

  if (loading || (!!user && !isSynced && typeof (user as any).is_superadmin === 'undefined')) {
    return (
      <div className="flex h-screen items-center justify-center bg-background">
        <div className="h-12 w-12 animate-spin rounded-full border-4 border-primary border-t-transparent" />
      </div>
    );
  }

  if (!user) {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  if (!(user as any).is_superadmin) {
    return <Navigate to="/ops/finance" replace />;
  }

  return children;
}

