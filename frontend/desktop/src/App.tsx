import { useEffect, useState } from 'react'
import { Outlet, useLocation, useNavigate } from 'react-router-dom'
import { ComputeStatusDot } from '@/components/settings/DesktopComputeToggle'
import { useAuth } from '@/lib/auth/auth-context'
import { useIsMobile } from '@/lib/hooks/useIsMobile'
import {
  clearImpersonationSession,
  getActiveImpersonationSession,
  IMPERSONATION_CHANGE_EVENT,
  IMPERSONATION_HEADER_NAME,
  shouldAttachImpersonationToPath,
  type ImpersonationSession,
} from '@/lib/auth/impersonation'
import { normalizeApiBaseUrl } from '@/lib/api/base-url'
import { storeLastRoute, toPathWithSearchAndHash } from '@/lib/navigation/continuity'
import { traceLoad } from '@/lib/debug/load-trace'
import { EngineeringLicensesPill } from '@/pages/engineering/licenses/EngineeringLicensesPill'

function App() {
  const { user } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const isMobile = useIsMobile();
  const isMobileWebviewRoute = location.pathname.startsWith('/mobile/') || isMobile;
  const [impersonation, setImpersonation] = useState<ImpersonationSession | null>(() =>
    getActiveImpersonationSession(String(user?.id || '').trim() || null)
  );

  useEffect(() => {
    const route = toPathWithSearchAndHash(location);
    traceLoad('app.route.change', { route });
    storeLastRoute(route);
  }, [location]);

  useEffect(() => {
    const syncImpersonation = () => {
      setImpersonation(getActiveImpersonationSession(String(user?.id || '').trim() || null));
    };

    syncImpersonation();

    const handleStorage = () => syncImpersonation();
    window.addEventListener('storage', handleStorage);
    window.addEventListener(IMPERSONATION_CHANGE_EVENT, handleStorage as EventListener);

    return () => {
      window.removeEventListener('storage', handleStorage);
      window.removeEventListener(IMPERSONATION_CHANGE_EVENT, handleStorage as EventListener);
    };
  }, [user?.id]);

  useEffect(() => {
    const originalFetch = window.fetch.bind(window);
    const apiBaseUrl = normalizeApiBaseUrl(import.meta.env.VITE_API_URL || 'http://localhost:8000');
    const apiOrigin = new URL(apiBaseUrl).origin;

    window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
      const activeImpersonation = getActiveImpersonationSession(String(user?.id || '').trim() || null);
      if (!activeImpersonation) {
        return originalFetch(input, init);
      }

      const rawUrl =
        typeof input === 'string'
          ? input
          : input instanceof URL
            ? input.toString()
            : input.url;

      let resolvedUrl: URL;
      try {
        resolvedUrl = new URL(rawUrl, window.location.origin);
      } catch {
        return originalFetch(input, init);
      }

      if (resolvedUrl.origin !== apiOrigin || !shouldAttachImpersonationToPath(resolvedUrl.pathname)) {
        return originalFetch(input, init);
      }

      const nextHeaders = new Headers(input instanceof Request ? input.headers : undefined);
      if (init?.headers) {
        new Headers(init.headers).forEach((value, key) => nextHeaders.set(key, value));
      }
      nextHeaders.set(IMPERSONATION_HEADER_NAME, activeImpersonation.userId);

      if (input instanceof Request) {
        return originalFetch(new Request(input, { ...init, headers: nextHeaders }));
      }

      return originalFetch(input, { ...init, headers: nextHeaders });
    };

    return () => {
      window.fetch = originalFetch;
    };
  }, [user?.id]);

  const handleStopImpersonating = () => {
    clearImpersonationSession({ restoreProfile: true });
    navigate('/admin/console-users', { replace: true });
    window.setTimeout(() => window.location.reload(), 0);
  };

  return (
    <div className="min-h-screen bg-background font-sans antialiased overflow-x-hidden">
      {impersonation ? (
        <div className="border-b border-primary/20 bg-primary/10 px-4 py-2 text-sm text-foreground">
          <div className="mx-auto flex max-w-7xl items-center justify-between gap-3">
            <p className="min-w-0 truncate">
              Viewing the app as <span className="font-semibold">{impersonation.email}</span>
            </p>
            <button
              type="button"
              onClick={handleStopImpersonating}
              className="shrink-0 rounded-md bg-background px-3 py-1.5 text-xs font-medium text-foreground transition hover:bg-card"
            >
              Stop impersonating
            </button>
          </div>
        </div>
      ) : null}
      <Outlet />
      <EngineeringLicensesPill />
      {!location.pathname.startsWith('/admin') && (
        <ComputeStatusDot placement={isMobileWebviewRoute ? 'mobile-top-center' : 'desktop-bottom-left'} />
      )}
    </div>
  )
}

export default App
