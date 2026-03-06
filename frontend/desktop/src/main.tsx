import React from 'react'
import ReactDOM from 'react-dom/client'
import { createBrowserRouter, createHashRouter, RouterProvider, Navigate, useLocation, useParams } from 'react-router-dom'
import { QueryClientProvider } from '@tanstack/react-query'
import App from './App'
import { TaskFeed } from './pages/TaskFeed'
import { SessionReplay } from './pages/SessionReplay'
import { BusinessProfiles } from './pages/BusinessProfiles'
import { AdminDashboard } from './pages/AdminDashboard'
import { SignupStatus } from './pages/SignupStatus'
import { SignupBusinessDetails } from './pages/SignupBusinessDetails'
import { SignupPlanSelection } from './pages/SignupPlanSelection'
import { ContextStudio } from './pages/ContextStudio'
import { Login } from './pages/Login'
import { AuthCallback } from './pages/AuthCallback'
import { IntegrationsCallback } from './pages/IntegrationsCallback'
import { AuthProvider } from './lib/auth/auth-context'
import { BusinessProvider } from './lib/business-context'
import { ToastProvider } from './components/ui/toaster'
import { RequireAuth } from './components/auth/RequireAuth'
import { RequireOverlord } from './components/auth/RequireOverlord'
import { ErrorBoundary } from './components/errors/ErrorBoundary'
import { installNativeBridge } from './lib/native/native-bridge'
import apiClient from './lib/api/client'
import { readLastRoute, resolveLaunchPath } from './lib/navigation/continuity'
import { queryClient } from '@/lib/query/client'
import './index.css'
import { AppDialogProvider } from './components/ui/app-dialog'
import { ResponsiveOpsRoute } from './pages/mobile/ResponsiveOpsRoute'

function LegacyContextRedirect() {
  const { taskId = '' } = useParams();
  const location = useLocation();
  return <Navigate to={`/ops/finance/context/${taskId}${location.search || ''}`} replace />;
}

function GrowthOpsRoute() {
  return <ResponsiveOpsRoute opsDomain="growth" />;
}

function MobileGrowthOpsRoute() {
  return <MobileOpsRoute opsDomain="growth" />;
}

function GrowthOpsContextRoute() {
  return <ContextStudio opsDomain="growth" />;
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
  return <Navigate to={resolveLaunchPath()} replace />;
}

function MobileOpsRoute({ opsDomain }: { opsDomain: 'finance' | 'engineering' | 'growth' }) {
  // In "app mode" we always render the mobile shell, even on wide screens.
  return <ResponsiveOpsRoute opsDomain={opsDomain} shellMode="mobile" routeRoot="mobile" />;
}

const routes = [
      {
        path: "/login",
        element: <Login />,
      },
      {
        path: "/signup/status",
        element: <RequireAuth><SignupStatus /></RequireAuth>,
      },
      {
        path: "/signup/details",
        element: <RequireAuth><SignupBusinessDetails /></RequireAuth>,
      },
      {
        path: "/signup/plan",
        element: <RequireAuth><SignupPlanSelection /></RequireAuth>,
      },
      {
        path: "/auth/callback",
        element: <AuthCallback />,
  },
  {
    // OAuth callback for Nango integrations (opened in popup)
    path: "/integrations/callback",
    element: <IntegrationsCallback />,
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
        path: "ops/finance/*",
        element: <RequireAuth><ResponsiveOpsRoute opsDomain="finance" /></RequireAuth>,
      },
      {
        path: "mobile",
        element: <MobileAppRedirect />,
      },
      {
        path: "mobile/finance/*",
        element: <RequireAuth><MobileOpsRoute opsDomain="finance" /></RequireAuth>,
      },
      {
        path: "mobile/engineering/*",
        element: (
          <RequireAuth>
            <MobileOpsRoute opsDomain="engineering" />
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
        path: "ops/finance/context/:taskId",
        element: (
          <RequireAuth>
            <ErrorBoundary name="Context Studio">
              <ContextStudio opsDomain="finance" />
            </ErrorBoundary>
          </RequireAuth>
        ),
      },
      {
        path: "ops/engineering/*",
        element: (
          <RequireAuth>
            <ResponsiveOpsRoute opsDomain="engineering" />
          </RequireAuth>
        ),
      },
      {
        path: "ops/engineering/context/:taskId",
        element: (
          <RequireAuth>
            <ErrorBoundary name="Context Studio">
              <ContextStudio opsDomain="engineering" />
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
        path: "ops/growth/context/:taskId",
        element: (
          <RequireAuth>
            <ErrorBoundary name="Context Studio">
              <GrowthOpsContextRoute />
            </ErrorBoundary>
          </RequireAuth>
        ),
      },
      {
        path: "feed",
        element: <RequireAuth><TaskFeed /></RequireAuth>,
      },
      {
        path: "replay/:sessionId",
        element: <RequireAuth><SessionReplay /></RequireAuth>,
      },
      {
        path: "profiles",
        element: <RequireAuth><BusinessProfiles /></RequireAuth>,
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
        element: (
          <RequireAuth>
            <RequireOverlord>
              <AdminDashboard />
            </RequireOverlord>
          </RequireAuth>
        ),
      },
      {
        path: "context/:taskId",
        element: <LegacyContextRedirect />,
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
          const resp = await apiClient.post(`/api/v1/notifications/${encodeURIComponent(notificationId)}/open`);
          const deepLinkPath: string | undefined = resp?.data?.deep_link_path;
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
  </React.StrictMode>,
)
