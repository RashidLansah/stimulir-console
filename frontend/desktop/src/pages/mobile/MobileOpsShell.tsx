import { useEffect, useMemo } from 'react';
import { useLocation, useNavigate, useRoutes } from 'react-router-dom';
import { MobileBottomTabs } from './components/MobileBottomTabs';
import { MobileHome } from './screens/MobileHome';
import { MobileInbox } from './screens/MobileInbox';
import { MobileChatThread } from './screens/MobileChatThread';
import { MobileLive } from './screens/MobileLive';
import { MobileMore } from './screens/MobileMore';
import { MobileTaskDetail } from './screens/MobileTaskDetail';
import { MobileNavProvider } from './MobileNavContext';

export type OpsDomain = 'finance' | 'engineering' | 'growth';

export function MobileOpsShell({ opsDomain, basePath }: { opsDomain: OpsDomain; basePath?: string }) {
  const location = useLocation();
  const navigate = useNavigate();

  const base = basePath || `/ops/${opsDomain}`;

  useEffect(() => {
    try {
      localStorage.setItem('stimulir_last_ops_domain', opsDomain);
    } catch {
      // ignore
    }
  }, [opsDomain]);

  useEffect(() => {
    try {
      localStorage.setItem('stimulir_last_ops_base', base);
    } catch {
      // ignore
    }
  }, [base]);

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
      { path: '', element: <MobileHome opsDomain={opsDomain} /> },
      { path: 'task/:taskId', element: <MobileTaskDetail opsDomain={opsDomain} /> },
      { path: 'inbox', element: <MobileInbox opsDomain={opsDomain} /> },
      { path: 'inbox/new', element: <MobileChatThread opsDomain={opsDomain} mode="new" /> },
      { path: 'inbox/:sessionId', element: <MobileChatThread opsDomain={opsDomain} mode="session" /> },
      { path: 'live', element: <MobileLive opsDomain={opsDomain} /> },
      { path: 'more', element: <MobileMore opsDomain={opsDomain} /> },
      // Fallback
      { path: '*', element: <MobileHome opsDomain={opsDomain} /> },
    ],
    [opsDomain]
  );

  const element = useRoutes(routes);

  // Normalize base path (avoid double slashes)
  const pathname = location.pathname;
  const activeTab = (() => {
    const rel = pathname.startsWith(base) ? pathname.slice(base.length) : pathname;
    if (rel.startsWith('/inbox')) return 'inbox';
    if (rel.startsWith('/live')) return 'live';
    if (rel.startsWith('/more')) return 'more';
    return 'home';
  })();

  return (
    <div className="finance-ops-theme h-[100dvh] flex flex-col bg-background text-foreground overflow-hidden">
      <div className="flex-1 min-h-0 overflow-hidden">
        <MobileNavProvider basePath={base}>{element}</MobileNavProvider>
      </div>
      <MobileBottomTabs
        active={activeTab}
        onNavigate={(tab) => {
          const next =
            tab === 'home'
              ? base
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
