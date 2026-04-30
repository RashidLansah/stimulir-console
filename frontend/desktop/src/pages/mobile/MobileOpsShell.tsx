import { useEffect, useMemo, useRef, useState } from 'react';
import { Navigate, useLocation, useNavigate, useRoutes } from 'react-router-dom';
import { MobileBottomTabs } from './components/MobileBottomTabs';
import { MobileHome } from './screens/MobileHome';
import { MobileInbox } from './screens/MobileInbox';
import { MobileChatThread } from './screens/MobileChatThread';
import { MobileLive } from './screens/MobileLive';
import { MobileMore } from './screens/MobileMore';
import { MobileTaskDetail } from './screens/MobileTaskDetail';
import { MobileNavProvider } from './MobileNavContext';
import { workerApi } from '@/lib/api/growth';
import { useAuth } from '@/lib/auth/auth-context';
import { publishOpsWorkspaceContext, useBusiness } from '@/lib/business-context';
import { isGovernModeEnabled } from '@/lib/govern-mode';
import { ComputeStatusDot } from '@/components/settings/DesktopComputeToggle';

export type OpsWorkspace = 'finance' | 'engineering' | 'growth' | 'legal';
export type OpsDomain = OpsWorkspace;
const VISIBILITY_RESUME_REFRESH_MS = 60_000;
const LIVE_STATUS_POLL_MS = 15_000;

export function MobileOpsShell({
  opsWorkspace,
  opsDomain: legacyOpsDomain,
  basePath,
}: {
  opsWorkspace?: OpsWorkspace;
  opsDomain?: OpsWorkspace;
  basePath?: string;
}) {
  const opsDomain = opsWorkspace || legacyOpsDomain || 'finance';
  const location = useLocation();
  const navigate = useNavigate();
  const [liveActive, setLiveActive] = useState(false);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const lastVisibleCheckAtRef = useRef(0);
  const refreshInFlightRef = useRef(false);
  const { session } = useAuth();
  const { activeProfile } = useBusiness();
  const governModeEnabled = isGovernModeEnabled(activeProfile);

  const base = basePath || `/ops/${opsDomain}`;

  useEffect(() => {
    publishOpsWorkspaceContext(opsDomain, { basePath: base });
  }, [base, opsDomain]);

  useEffect(() => {
    // Mobile app shell should not trigger browser pull-to-refresh.
    // Lock the document scroller and prevent overscroll chaining.
    document.documentElement.classList.add('mobile-shell');
    document.body.classList.add('mobile-shell');
    return () => {
      document.documentElement.classList.remove('mobile-shell');
      document.body.classList.remove('mobile-shell');
    };
  }, []);

  const routes = useMemo(
    () => [
      { path: '', element: <Navigate to="inbox/new" replace /> },
      { path: 'govern', element: governModeEnabled ? <MobileHome opsDomain={opsDomain} /> : <Navigate to="inbox/new" replace /> },
      { path: 'task/:taskId', element: <MobileTaskDetail opsDomain={opsDomain} /> },
      { path: 'inbox', element: <MobileInbox opsDomain={opsDomain} /> },
      { path: 'inbox/new', element: <MobileChatThread opsDomain={opsDomain} mode="new" /> },
      { path: 'inbox/:sessionId', element: <MobileChatThread opsDomain={opsDomain} mode="session" /> },
      { path: 'live', element: <MobileLive opsDomain={opsDomain} /> },
      { path: 'more', element: <MobileMore opsDomain={opsDomain} /> },
      // Fallback
      { path: '*', element: governModeEnabled ? <MobileHome opsDomain={opsDomain} /> : <Navigate to="inbox/new" replace /> },
    ],
    [governModeEnabled, opsDomain]
  );

  const element = useRoutes(routes);

  // Normalize base path (avoid double slashes)
  const pathname = location.pathname;
  const activeTab = (() => {
    const rel = pathname.startsWith(base) ? pathname.slice(base.length) : pathname;
    if (rel.startsWith('/inbox')) return 'inbox';
    if (rel.startsWith('/live')) return 'live';
    if (rel.startsWith('/more')) return 'more';
    if (rel === '/govern' || rel.startsWith('/task/')) return governModeEnabled ? 'home' : 'inbox';
    return governModeEnabled ? 'home' : 'inbox';
  })();

  useEffect(() => {
    if (!session?.access_token || !activeProfile?.id) {
      setLiveActive(false);
      if (pollRef.current) {
        clearInterval(pollRef.current);
        pollRef.current = null;
      }
      return;
    }

    const refresh = async () => {
      if (refreshInFlightRef.current) return;
      refreshInFlightRef.current = true;
      try {
        const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';
        const headers = {
          Authorization: `Bearer ${session.access_token}`,
          'Content-Type': 'application/json',
        };

        const [researchRes, bookkeeperRes, growthActivityRes] = await Promise.allSettled([
          fetch(`${API_URL}/api/v1/worker/status?business_profile_id=${activeProfile.id}`, { headers }),
          fetch(`${API_URL}/api/v1/worker/bookkeeper/status?business_profile_id=${activeProfile.id}`, { headers }),
          opsDomain === 'growth'
            ? workerApi.getActivity({ businessProfileId: activeProfile.id })
            : Promise.resolve(null),
        ]);

        let researchActive = false;
        if (researchRes.status === 'fulfilled' && researchRes.value.ok) {
          const data = await researchRes.value.json();
          researchActive = Boolean(
            (data?.tasks_executing ?? 0) > 0 ||
            (data?.tasks_queued ?? 0) > 0 ||
            Boolean(data?.currently_executing) ||
            (data?.queued_tasks?.length ?? 0) > 0
          );
        }

        let bookkeeperActive = false;
        if (bookkeeperRes.status === 'fulfilled' && bookkeeperRes.value.ok) {
          const data = await bookkeeperRes.value.json();
          bookkeeperActive = Boolean(
            (data?.tasks_executing ?? 0) > 0 ||
            (data?.tasks_pending ?? 0) > 0 ||
            Boolean(data?.currently_executing) ||
            (data?.queued_tasks?.length ?? 0) > 0
          );
        }

        let growthQueueActive = false;
        if (growthActivityRes.status === 'fulfilled' && growthActivityRes.value) {
          growthQueueActive = Boolean(growthActivityRes.value.has_activity);
        }

        setLiveActive(researchActive || bookkeeperActive || growthQueueActive);
      } catch {
        setLiveActive(false);
      } finally {
        refreshInFlightRef.current = false;
      }
    };

    const startPolling = () => {
      if (pollRef.current) return;
      pollRef.current = setInterval(refresh, LIVE_STATUS_POLL_MS);
    };

    const stopPolling = () => {
      if (pollRef.current) {
        clearInterval(pollRef.current);
        pollRef.current = null;
      }
    };

    const handleVisibility = () => {
      if (document.visibilityState === 'visible') {
        const now = Date.now();
        if (now - lastVisibleCheckAtRef.current > VISIBILITY_RESUME_REFRESH_MS) {
          lastVisibleCheckAtRef.current = now;
          refresh();
        }
        startPolling();
      } else {
        stopPolling();
      }
    };

    if (lastVisibleCheckAtRef.current === 0) {
      lastVisibleCheckAtRef.current = Date.now();
    }
    handleVisibility();
    document.addEventListener('visibilitychange', handleVisibility);

    return () => {
      stopPolling();
      document.removeEventListener('visibilitychange', handleVisibility);
    };
  }, [activeProfile?.id, opsDomain, session?.access_token]);

  return (
    <div className="finance-ops-theme h-[100dvh] flex flex-col bg-background text-foreground overflow-hidden">
      <div className="flex-1 min-h-0 overflow-hidden">
        <MobileNavProvider basePath={base}>{element}</MobileNavProvider>
      </div>
      <ComputeStatusDot placement="mobile-top-center" />
      <MobileBottomTabs
        active={activeTab}
        liveActive={liveActive}
        showHome={governModeEnabled}
        onNavigate={(tab) => {
          const next =
            tab === 'home'
              ? governModeEnabled
                ? `${base}/govern`
                : `${base}/inbox/new`
              : tab === 'inbox'
                ? `${base}/inbox`
                : tab === 'live'
                  ? `${base}/live`
                  : `${base}/more`;
          navigate(next);
        }}
        variant="fixed"
      />
    </div>
  );
}
