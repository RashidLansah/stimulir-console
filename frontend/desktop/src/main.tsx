import React from 'react'
import ReactDOM from 'react-dom/client'
import { createBrowserRouter, createHashRouter, RouterProvider, Navigate, useLocation, useParams } from 'react-router-dom'
import App from './App'
import { TaskFeed } from './pages/TaskFeed'
import { DesktopSplitView } from './pages/DesktopSplitView'
import { SessionReplay } from './pages/SessionReplay'
import { BusinessProfiles } from './pages/BusinessProfiles'
import { AdminDashboard } from './pages/AdminDashboard'
import { SignupStatus } from './pages/SignupStatus'
import { SignupBusinessDetails } from './pages/SignupBusinessDetails'
import { ContextStudio } from './pages/ContextStudio'
import { Login } from './pages/Login'
import { AuthCallback } from './pages/AuthCallback'
import { IntegrationsCallback } from './pages/IntegrationsCallback'
import { SignupRequests } from './pages/admin/SignupRequests'
import { ConsoleUsers } from './pages/admin/ConsoleUsers'
import { AuthProvider } from './lib/auth/auth-context'
import { BusinessProvider } from './lib/business-context'
import { ToastProvider } from './components/ui/toaster'
import { RequireAuth } from './components/auth/RequireAuth'
import { RequireOverlord } from './components/auth/RequireOverlord'
import { ErrorBoundary } from './components/errors/ErrorBoundary'
import { installNativeBridge } from './lib/native/native-bridge'
import apiClient from './lib/api/client'
import './index.css'
import { AppDialogProvider } from './components/ui/app-dialog'
import { ResponsiveOpsRoute } from './pages/mobile/ResponsiveOpsRoute'
import { MobileOpsShell } from './pages/mobile/MobileOpsShell'

function LegacyContextRedirect() {
  const { taskId = '' } = useParams();
  const location = useLocation();
  return <Navigate to={`/ops/finance/context/${taskId}${location.search || ''}`} replace />;
}

function GrowthOpsRoute() {
  const enabled = import.meta.env.VITE_ENABLE_GROWTH_OPS === 'true';
  if (!enabled) return <Navigate to="/admin/growth" replace />;
  return <ResponsiveOpsRoute opsDomain="growth" />;
}

function MobileGrowthOpsRoute() {
  const enabled = import.meta.env.VITE_ENABLE_GROWTH_OPS === 'true';
  if (!enabled) return <Navigate to="/admin/growth" replace />;
  return <MobileOpsRoute opsDomain="growth" />;
}

function GrowthOpsContextRoute() {
  const enabled = import.meta.env.VITE_ENABLE_GROWTH_OPS === 'true';
  if (!enabled) return <Navigate to="/admin/growth" replace />;
  return <ContextStudio opsDomain="growth" />;
}

function MobileAppRedirect() {
  const location = useLocation();
  // Preserve any query string (e.g. deep links from native app).
  return <Navigate to={`/mobile/finance${location.search || ''}`} replace />;
}

function MobileOpsRoute({ opsDomain }: { opsDomain: 'finance' | 'engineering' | 'growth' }) {
  // In "app mode" we always render the mobile shell, even on wide screens.
  return <MobileOpsShell opsDomain={opsDomain} basePath={`/mobile/${opsDomain}`} />;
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
        element: <Navigate to="/ops/finance" replace />,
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
            <RequireOverlord>
              <MobileOpsRoute opsDomain="engineering" />
            </RequireOverlord>
          </RequireAuth>
        ),
      },
      {
        path: "mobile/growth/*",
        element: (
          <RequireAuth>
            <RequireOverlord>
              <MobileGrowthOpsRoute />
            </RequireOverlord>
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
            <RequireOverlord>
              <ResponsiveOpsRoute opsDomain="engineering" />
            </RequireOverlord>
          </RequireAuth>
        ),
      },
      {
        path: "ops/engineering/context/:taskId",
        element: (
          <RequireAuth>
            <RequireOverlord>
              <ErrorBoundary name="Context Studio">
                <ContextStudio opsDomain="engineering" />
              </ErrorBoundary>
            </RequireOverlord>
          </RequireAuth>
        ),
      },
      {
        path: "ops/growth/*",
        element: (
          <RequireAuth>
            <RequireOverlord>
              <GrowthOpsRoute />
            </RequireOverlord>
          </RequireAuth>
        ),
      },
      {
        path: "ops/growth/context/:taskId",
        element: (
          <RequireAuth>
            <RequireOverlord>
              <ErrorBoundary name="Context Studio">
                <GrowthOpsContextRoute />
              </ErrorBoundary>
            </RequireOverlord>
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
        path: "admin/signup-requests",
        element: <RequireAuth><RequireOverlord><SignupRequests /></RequireOverlord></RequireAuth>,
      },
      {
        path: "admin/console-users",
        element: <RequireAuth><RequireOverlord><ConsoleUsers /></RequireOverlord></RequireAuth>,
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
        <AuthProvider>
          <BusinessProvider>
            <ToastProvider>
              <AppDialogProvider>
                <RouterProvider router={router} />
              </AppDialogProvider>
            </ToastProvider>
          </BusinessProvider>
        </AuthProvider>
  </React.StrictMode>,
)
