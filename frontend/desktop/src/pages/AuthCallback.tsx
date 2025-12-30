import React, { useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '@/lib/auth/auth-context';
import { Loader2, CheckCircle } from 'lucide-react';

export function AuthCallback() {
  const { user, loading } = useAuth();
  const navigate = useNavigate();

  useEffect(() => {
    // Wait for auth state to resolve
    if (!loading) {
      if (user) {
        // Successfully authenticated, redirect to home
        navigate('/', { replace: true });
      } else {
        // Auth failed, redirect to login
        navigate('/login', { replace: true });
      }
    }
  }, [user, loading, navigate]);

  return (
    <div className="min-h-screen bg-secondary/30 flex items-center justify-center">
      <div className="bg-card border border-border rounded-xl shadow-lg p-8 text-center">
        {loading ? (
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
            <p className="text-muted-foreground mt-2">Redirecting to login...</p>
          </>
        )}
      </div>
    </div>
  );
}

