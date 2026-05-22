import React, { Suspense, lazy } from 'react'
import ReactDOM from 'react-dom/client'
import { createBrowserRouter, createHashRouter, RouterProvider, Navigate, useLocation, useParams } from 'react-router-dom'
import { QueryClientProvider } from '@tanstack/react-query'
import { PersistQueryClientProvider } from '@tanstack/react-query-persist-client'
import App from './App'
import { AuthProvider, useAuth } from './lib/auth/auth-context'
import { BusinessProvider } from './lib/business-context'
import { ToastProvider } from './components/ui/toaster'
import { RequireAuth } from './components/auth/RequireAuth'
import { RequireOverlord } from './components/auth/RequireOverlord'
import { ErrorBoundary } from './components/errors/ErrorBoundary'
import { installNativeBridge } from './lib/native/native-bridge'
import { openNotificationViaCapability } from './lib/api/notifications'
import { readLastRoute, resolveLaunchPath } from './lib/navigation/continuity'
import { queryClient, queryPersister, queryPersistOptions } from '@/lib/query/client'
import './index.css'
import { AppDialogProvider } from './components/ui/app-dialog'
import { ResponsiveOpsRoute } from './pages/mobile/ResponsiveOpsRoute'
import { useBusiness } from './lib/business-context'
import { readStoredActiveProfileId } from './lib/active-profile-storage'
import { isChatFirstOnboardingEnabled } from './lib/flags'
import { getDefaultOpsWorkspace, resolveAppAccessPhase } from './lib/onboarding'
import { resolveLastOpsLaunchPath } from './lib/ops/routing'
import { useIsMobile } from './lib/hooks/useIsMobile'

function resolveMobileWorkspaceLaunchPath(domain: 'finance' | 'engineering' | 'growth' | 'legal', options?: {
  monthKey?: string | null;
}) {
  const params = new URLSearchParams();
  if (options?.monthKey) params.set('month', options.monthKey);
  const query = params.toString();
  return `/ops/${domain}/inbox/new${query ? `?${query}` : ''}`;
}

const TaskFeedPage = lazy(async () => {
  const module = await import('./pages/TaskFeed');
  return { default: module.TaskFeed };
});
const SessionReplayPage = lazy(async () => {
  const module = await import('./pages/SessionReplay');
  return { default: module.SessionReplay };
});
const BusinessProfilesPage = lazy(async () => {
  const module = await import('./pages/BusinessProfiles');
  return { default: module.BusinessProfiles };
});
const AdminDashboardPage = lazy(async () => {
  const module = await import('./pages/AdminDashboard');
  return { default: module.AdminDashboard };
});
const SignupStatusPage = lazy(async () => {
  const module = await import('./pages/SignupStatus');
  return { default: module.SignupStatus };
});
const SignupBusinessDetailsPage = lazy(async () => {
  const module = await import('./pages/SignupBusinessDetails');
  return { default: module.SignupBusinessDetails };
});
const SignupPlanSelectionPage = lazy(async () => {
  const module = await import('./pages/SignupPlanSelection');
  return { default: module.SignupPlanSelection };
});
const ContextStudioPage = lazy(async () => {
  const module = await import('./pages/ContextStudio');
  return { default: module.ContextStudio };
});
const OnboardingSetupPage = lazy(async () => {
  const module = await import('./pages/OnboardingSetupPage');
  return { default: module.OnboardingSetupPage };
});
const ChoreoPlanProgressPage = lazy(async () => {
  const module = await import('./pages/ChoreoPlanProgress');
  return { default: module.ChoreoPlanProgress };
});
const LoginPage = lazy(async () => {
  const module = await import('./pages/Login');
  return { default: module.Login };
});
const AuthCallbackPage = lazy(async () => {
  const module = await import('./pages/AuthCallback');
  return { default: module.AuthCallback };
});
const IntegrationsCallbackPage = lazy(async () => {
  const module = await import('./pages/IntegrationsCallback');
  return { default: module.IntegrationsCallback };
});
const LicensesListPage = lazy(async () => {
  const module = await import('./pages/engineering/licenses/LicensesListPage');
  return { default: module.LicensesListPage };
});
const LicenseDetailPage = lazy(async () => {
  const module = await import('./pages/engineering/licenses/LicenseDetailPage');
  return { default: module.LicenseDetailPage };
});
const NewLicenseWizardPage = lazy(async () => {
  const module = await import('./pages/engineering/licenses/NewLicenseWizardPage');
  return { default: module.NewLicenseWizardPage };
});

function RouteFallback() {
  return (
    <div className="relative min-h-screen w-full bg-background" aria-hidden="true">
      <div className="absolute inset-x-0 top-0 h-0.5 bg-muted/60">
        <div className="h-full w-1/3 bg-emerald-500 motion-safe:animate-pulse" />
      </div>
    </div>
  );
}

function withSuspense(element: React.ReactElement) {
  return <Suspense fallback={<RouteFallback />}>{element}</Suspense>;
}

function LegacyContextRedirect() {
  const { taskId = '' } = useParams();
  const location = useLocation();
  return <Navigate to={`/ops/finance/context/${taskId}${location.search || ''}`} replace />;
}

function GrowthOpsRoute() {
  return <ResponsiveOpsRoute opsWorkspace="growth" />;
}

function MobileGrowthOpsRoute() {
  return <MobileOpsRoute opsWorkspace="growth" />;
}

function MobileAppRedirect() {
  const location = useLocation();
  const lastRoute = readLastRoute();
  if (lastRoute && lastRoute.startsWith('/mobile/')) {
    if (location.search && !lastRoute.includes('?')) {
      return <Navigate to={`${lastRoute}${location.search}`} replace />;
    }
    return <Navigate to={lastRoute} replace />;
  }
  return <Navigate to={`/mobile/finance${location.search || ''}`} replace />;
}

function IndexRouteRedirect() {
  const { user, loading } = useAuth();
  const { activeProfile, profiles, loading: businessLoading } = useBusiness();
  const isMobile = useIsMobile();
  const chatFirstOnboarding = isChatFirstOnboardingEnabled();
  const startupProfileId = activeProfile?.id || profiles?.[0]?.id || readStoredActiveProfileId();
  const deferApprovedBootstrapGate = Boolean(
    chatFirstOnboarding &&
      user?.signup_status === 'approved' &&
      businessLoading &&
      !activeProfile &&
      profiles.length === 0
  );

  if (loading) {
    return <RouteFallback />;
  }

  if (!user) {
    return <Navigate to="/login" replace />;
  }

  if (deferApprovedBootstrapGate) {
    const defaultDomain = getDefaultOpsWorkspace(user);
    return (
      <Navigate
        to={isMobile
          ? resolveMobileWorkspaceLaunchPath(defaultDomain)
          : resolveLastOpsLaunchPath(defaultDomain, {
              businessProfileId: startupProfileId ?? null,
              forcePrimaryMode: 'chat',
              freshSession: true,
            })}
        replace
      />
    );
  }

  const accessPhase = resolveAppAccessPhase({
    user,
    profiles,
    featureEnabled: chatFirstOnboarding,
  });

  if (chatFirstOnboarding && accessPhase === 'needs_setup') {
    return <Navigate to="/setup/chat" replace />;
  }

  if (accessPhase === 'ready') {
    const defaultDomain = getDefaultOpsWorkspace(user);
    return (
      <Navigate
        to={isMobile
          ? resolveMobileWorkspaceLaunchPath(defaultDomain)
          : resolveLastOpsLaunchPath(defaultDomain, {
              businessProfileId: activeProfile?.id ?? profiles?.[0]?.id ?? null,
              forcePrimaryMode: 'chat',
              freshSession: true,
            })}
        replace
      />
    );
  }

  // Chat is always home — resolveLaunchPath prefers chat over govern
  return <Navigate to={resolveLaunchPath()} replace />;
}

function MobileOpsRoute({ opsWorkspace }: { opsWorkspace: 'finance' | 'engineering' | 'growth' | 'legal' }) {
  // In "app mode" we always render the mobile shell, even on wide screens.
  return <ResponsiveOpsRoute opsWorkspace={opsWorkspace} shellMode="mobile" routeRoot="mobile" />;
}

const routes = [
      {
        path: "/login",
        element: withSuspense(<LoginPage />),
      },
      // Dev-only preview route — no auth required
      ...(import.meta.env.DEV ? [{
        path: "/dev/onboarding",
        element: withSuspense(<OnboardingSetupPage />),
      }] : []),
      {
        path: "/signup/status",
        element: withSuspense(<RequireAuth><SignupStatusPage /></RequireAuth>),
      },
      {
        path: "/signup/details",
        element: withSuspense(<RequireAuth><SignupBusinessDetailsPage /></RequireAuth>),
      },
      {
        path: "/signup/plan",
        element: withSuspense(<RequireAuth><SignupPlanSelectionPage /></RequireAuth>),
      },
      {
        path: "/auth/callback",
        element: withSuspense(<AuthCallbackPage />),
  },
  {
    // OAuth callback for popup-based integrations.
    path: "/integrations/callback",
    element: withSuspense(<IntegrationsCallbackPage />),
  },
  {
    path: "/",
    element: <App />,
    children: [
      {
        index: true,
        element: <IndexRouteRedirect />,
      },
      {
        path: "setup/chat",
        element: withSuspense(
          <RequireAuth>
            <ErrorBoundary name="Setup Chat">
              <OnboardingSetupPage />
            </ErrorBoundary>
          </RequireAuth>
        ),
      },
      {
        path: "ops/finance/*",
        element: <RequireAuth><ResponsiveOpsRoute opsWorkspace="finance" /></RequireAuth>,
      },
      {
        path: "ops/finance/chat",
        element: withSuspense(
          <RequireAuth>
            <ErrorBoundary name="Context Studio">
              <ContextStudioPage opsWorkspace="finance" defaultThreadType="workspace" />
            </ErrorBoundary>
          </RequireAuth>
        ),
      },
      {
        path: "mobile",
        element: <MobileAppRedirect />,
      },
      {
        path: "mobile/finance/*",
        element: <RequireAuth><MobileOpsRoute opsWorkspace="finance" /></RequireAuth>,
      },
      {
        path: "mobile/engineering/*",
        element: (
          <RequireAuth>
            <MobileOpsRoute opsWorkspace="engineering" />
          </RequireAuth>
        ),
      },
      {
        path: "mobile/growth/*",
        element: (
          <RequireAuth>
            <MobileGrowthOpsRoute />
          </RequireAuth>
        ),
      },
      {
        path: "mobile/legal/*",
        element: (
          <RequireAuth>
            <MobileOpsRoute opsWorkspace="legal" />
          </RequireAuth>
        ),
      },
      {
        path: "ops/finance/context/:taskId",
        element: withSuspense(
          <RequireAuth>
            <ErrorBoundary name="Context Studio">
              <ContextStudioPage opsWorkspace="finance" />
            </ErrorBoundary>
          </RequireAuth>
        ),
      },
      {
        path: "ops/engineering/licenses",
        element: withSuspense(
          <RequireAuth>
            <ErrorBoundary name="Hybrie Licenses">
              <LicensesListPage />
            </ErrorBoundary>
          </RequireAuth>
        ),
      },
      {
        path: "ops/engineering/licenses/new",
        element: withSuspense(
          <RequireAuth>
            <ErrorBoundary name="Hybrie License Wizard">
              <NewLicenseWizardPage />
            </ErrorBoundary>
          </RequireAuth>
        ),
      },
      {
        path: "ops/engineering/licenses/:id",
        element: withSuspense(
          <RequireAuth>
            <ErrorBoundary name="Hybrie License Detail">
              <LicenseDetailPage />
            </ErrorBoundary>
          </RequireAuth>
        ),
      },
      {
        path: "ops/engineering/*",
        element: (
          <RequireAuth>
            <ResponsiveOpsRoute opsWorkspace="engineering" />
          </RequireAuth>
        ),
      },
      {
        path: "ops/engineering/chat",
        element: withSuspense(
          <RequireAuth>
            <ErrorBoundary name="Context Studio">
              <ContextStudioPage opsWorkspace="engineering" defaultThreadType="workspace" />
            </ErrorBoundary>
          </RequireAuth>
        ),
      },
      {
        path: "ops/engineering/context/:taskId",
        element: withSuspense(
          <RequireAuth>
            <ErrorBoundary name="Context Studio">
              <ContextStudioPage opsWorkspace="engineering" />
            </ErrorBoundary>
          </RequireAuth>
        ),
      },
      {
        path: "ops/growth/*",
        element: (
          <RequireAuth>
            <GrowthOpsRoute />
          </RequireAuth>
        ),
      },
      {
        path: "ops/growth/chat",
        element: withSuspense(
          <RequireAuth>
            <ErrorBoundary name="Context Studio">
              <ContextStudioPage opsWorkspace="growth" defaultThreadType="workspace" />
            </ErrorBoundary>
          </RequireAuth>
        ),
      },
      {
        path: "ops/growth/context/:taskId",
        element: withSuspense(
          <RequireAuth>
            <ErrorBoundary name="Context Studio">
              <ContextStudioPage opsWorkspace="growth" />
            </ErrorBoundary>
          </RequireAuth>
        ),
      },
      {
        path: "ops/legal/*",
        element: (
          <RequireAuth>
            <ResponsiveOpsRoute opsWorkspace="legal" />
          </RequireAuth>
        ),
      },
      {
        path: "ops/legal/chat",
        element: withSuspense(
          <RequireAuth>
            <ErrorBoundary name="Context Studio">
              <ContextStudioPage opsWorkspace="legal" defaultThreadType="workspace" />
            </ErrorBoundary>
          </RequireAuth>
        ),
      },
      {
        path: "ops/legal/context/:taskId",
        element: withSuspense(
          <RequireAuth>
            <ErrorBoundary name="Context Studio">
              <ContextStudioPage opsWorkspace="legal" />
            </ErrorBoundary>
          </RequireAuth>
        ),
      },
      {
        path: "feed",
        element: withSuspense(<RequireAuth><TaskFeedPage /></RequireAuth>),
      },
      {
        path: "replay/:sessionId",
        element: withSuspense(<RequireAuth><SessionReplayPage /></RequireAuth>),
      },
      {
        path: "profiles",
        element: withSuspense(<RequireAuth><BusinessProfilesPage /></RequireAuth>),
      },
      {
        // Inference settings now live as a tab inside the Business Profiles overview.
        path: "settings",
        element: <Navigate to="/profiles?tab=adaptive-inference" replace />,
      },
      {
        path: "settings/inference",
        element: <Navigate to="/profiles?tab=adaptive-inference" replace />,
      },
      {
        path: "billing",
        element: <Navigate to="/profiles?tab=billing" replace />,
      },
      {
        path: "admin/signup-requests",
        element: <Navigate to="/admin/users" replace />,
      },
      {
        path: "admin/console-users",
        element: <Navigate to="/admin/users" replace />,
      },
      {
        path: "admin/:tab?",
        element: withSuspense(
          <RequireAuth>
            <RequireOverlord>
              <AdminDashboardPage />
            </RequireOverlord>
          </RequireAuth>
        ),
      },
      {
        path: "context/:taskId",
        element: <LegacyContextRedirect />,
      },
      {
        path: "choreo-orchestrate/plans/:planId",
        element: withSuspense(<RequireAuth><ChoreoPlanProgressPage /></RequireAuth>),
      },
      {
        // Redirect old /integrations route to /profiles (integrations are now in profile editor)
        path: "integrations",
        element: <Navigate to="/profiles" replace />,
      },
    ],
  },
];

// Packaged Electron builds load the UI via file://...
// A BrowserRouter will see a pathname like /Users/.../dist/index.html which won't match app routes.
// Hash routing works reliably for file:// while preserving BrowserRouter behavior on the hosted webapp.
const isFileProtocol = typeof window !== 'undefined' && window.location?.protocol === 'file:';
installNativeBridge();
const router = isFileProtocol ? createHashRouter(routes) : createBrowserRouter(routes);

// Electron: OS notification click -> route navigation.
try {
  const electron = (window as any)?.electron;
  if (electron?.ipcRenderer?.on) {
    electron.ipcRenderer.on('stimulir:navigate', (path: string) => {
      if (typeof path === 'string' && path.trim()) {
        router.navigate(path);
      }
    });

    electron.ipcRenderer.on('stimulir:open-notification', async (payload: { notificationId?: string; deepLinkPath?: string }) => {
      const notificationId = String(payload?.notificationId || '').trim();
      const fallbackPath = String(payload?.deepLinkPath || '').trim();
      try {
        if (notificationId) {
          const result = await openNotificationViaCapability({
            notificationId,
            opsDomain: 'finance',
          });
          const deepLinkPath: string | undefined = result?.deep_link_path;
          const path = (deepLinkPath || fallbackPath || '').trim();
          if (path) router.navigate(path);
          return;
        }
      } catch {
        // ignore
      }

      if (fallbackPath) {
        router.navigate(fallbackPath);
      }
    });
  }
} catch {
  // ignore
}

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    {queryPersister ? (
      <PersistQueryClientProvider client={queryClient} persistOptions={{ persister: queryPersister, ...queryPersistOptions }}>
        <AuthProvider>
          <BusinessProvider>
            <ToastProvider>
              <AppDialogProvider>
                <RouterProvider router={router} />
              </AppDialogProvider>
            </ToastProvider>
          </BusinessProvider>
        </AuthProvider>
      </PersistQueryClientProvider>
    ) : (
      <QueryClientProvider client={queryClient}>
        <AuthProvider>
          <BusinessProvider>
            <ToastProvider>
              <AppDialogProvider>
                <RouterProvider router={router} />
              </AppDialogProvider>
            </ToastProvider>
          </BusinessProvider>
        </AuthProvider>
      </QueryClientProvider>
    )}
  </React.StrictMode>,
)
