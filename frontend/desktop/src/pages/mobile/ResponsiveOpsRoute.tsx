import { useEffect } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { DesktopSplitView } from '@/pages/DesktopSplitView';
import { useIsMobile } from '@/lib/hooks/useIsMobile';
import { MobileOpsShell, type OpsDomain } from './MobileOpsShell';

export function ResponsiveOpsRoute({ opsDomain }: { opsDomain: OpsDomain }) {
  const isMobile = useIsMobile();
  const location = useLocation();
  const navigate = useNavigate();

  // Desktop: keep existing behavior, but normalize unexpected mobile subroutes.
  useEffect(() => {
    if (isMobile) return;
    const base = `/ops/${opsDomain}`;
    if (location.pathname === base) return;
    if (location.pathname.startsWith(`${base}/context/`)) return;
    // If someone lands on a mobile-only path on desktop, bounce to base.
    if (location.pathname.startsWith(`${base}/inbox`) || location.pathname.startsWith(`${base}/live`) || location.pathname.startsWith(`${base}/more`) || location.pathname.startsWith(`${base}/task/`)) {
      navigate(base, { replace: true });
    }
  }, [isMobile, location.pathname, navigate, opsDomain]);

  if (isMobile) {
    return <MobileOpsShell opsDomain={opsDomain} />;
  }
  return <DesktopSplitView opsDomain={opsDomain} />;
}
