import React from 'react'
import ReactDOM from 'react-dom/client'
import { createBrowserRouter, RouterProvider, Navigate } from 'react-router-dom'
import App from './App'
import { TaskFeed } from './pages/TaskFeed'
import { DesktopSplitView } from './pages/DesktopSplitView'
import { SessionReplay } from './pages/SessionReplay'
import { BusinessProfiles } from './pages/BusinessProfiles'
import { AdminDashboard } from './pages/AdminDashboard'
import { ContextStudio } from './pages/ContextStudio'
import { Login } from './pages/Login'
import { AuthCallback } from './pages/AuthCallback'
import { IntegrationsCallback } from './pages/IntegrationsCallback'
import { AuthProvider } from './lib/auth/auth-context'
import { BusinessProvider } from './lib/business-context'
import { ToastProvider } from './components/ui/toaster'
import { RequireAuth } from './components/auth/RequireAuth'
import './index.css'

const router = createBrowserRouter([
  {
    path: "/login",
    element: <Login />,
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
        element: <RequireAuth><DesktopSplitView /></RequireAuth>,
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
        path: "admin/:tab?",
        element: <RequireAuth><AdminDashboard /></RequireAuth>,
      },
      {
        path: "context/:taskId",
        element: <RequireAuth><ContextStudio /></RequireAuth>,
      },
      {
        // Redirect old /integrations route to /profiles (integrations are now in profile editor)
        path: "integrations",
        element: <Navigate to="/profiles" replace />,
      },
    ],
  },
]);

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <AuthProvider>
      <BusinessProvider>
        <ToastProvider>
          <RouterProvider router={router} />
        </ToastProvider>
      </BusinessProvider>
    </AuthProvider>
  </React.StrictMode>,
)
