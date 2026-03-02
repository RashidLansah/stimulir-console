import { useEffect } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { DesktopSplitView } from '@/pages/DesktopSplitView';
import { useIsMobile } from '@/lib/hooks/useIsMobile';
import { MobileOpsShell, type OpsDomain } from './MobileOpsShell';
import { useBusinessAiAccess } from '@/lib/hooks/useBusinessAiAccess';

function extractDomainFromPath(pathname: string): OpsDomain | null {
  const match = pathname.match(/^\/(?:ops|mobile)\/(finance|engineering|growth)(?:\/|$)/);
  const domain = match?.[1];
  if (domain === 'finance' || domain === 'engineering' || domain === 'growth') {
    return domain;
  }
  return null;
}

function replaceDomainInPath(pathname: string, domain: OpsDomain): string {
  if (/^\/(?:ops|mobile)\/(finance|engineering|growth)(?:\/|$)/.test(pathname)) {
    return pathname.replace(/^\/(ops|mobile)\/(finance|engineering|growth)/, (_full, root) => `/${root}/${domain}`);
  }
  return `/ops/${domain}`;
}

export function ResponsiveOpsRoute({ opsDomain }: { opsDomain: OpsDomain }) {
  const isMobile = useIsMobile();
  const location = useLocation();
  const navigate = useNavigate();
  const {
    loading: aiAccessLoading,
    isWorkspaceAccessible,
    defaultWorkspace,
    availableWorkspaceDomains,
  } = useBusinessAiAccess();
  const hasAnyAccessibleWorkspace = availableWorkspaceDomains.length > 0;
  const requestedDomain = extractDomainFromPath(location.pathname) || opsDomain;
  const requestedAccessible = isWorkspaceAccessible(requestedDomain);
  const fallbackDomain: OpsDomain = defaultWorkspace || 'finance';
  const effectiveDomain: OpsDomain = requestedAccessible ? requestedDomain : fallbackDomain;

  useEffect(() => {
    if (aiAccessLoading) return;

    if (!hasAnyAccessibleWorkspace) {
      return;
    }

    if (!requestedAccessible) {
      const targetPath = replaceDomainInPath(location.pathname, fallbackDomain);
      const next = `${targetPath}${location.search || ''}`;
      if (`${location.pathname}${location.search || ''}` !== next) {
        navigate(next, { replace: true });
      }
      return;
    }

    // Desktop: keep existing behavior, but normalize unexpected mobile subroutes.
    if (!isMobile) {
      const base = `/ops/${effectiveDomain}`;
      if (location.pathname === base) return;
      if (location.pathname.startsWith(`${base}/context/`)) return;
      if (
        location.pathname.startsWith(`${base}/inbox`) ||
        location.pathname.startsWith(`${base}/live`) ||
        location.pathname.startsWith(`${base}/more`) ||
        location.pathname.startsWith(`${base}/task/`)
      ) {
        navigate(base, { replace: true });
      }
    }
  }, [
    aiAccessLoading,
    effectiveDomain,
    fallbackDomain,
    isMobile,
    location.pathname,
    location.search,
    navigate,
    requestedAccessible,
    hasAnyAccessibleWorkspace,
  ]);

  if (aiAccessLoading) {
    return <div className="flex h-full items-center justify-center text-sm text-muted-foreground">Loading workspace…</div>;
  }

  if (!hasAnyAccessibleWorkspace) {
    return (
      <div className="flex h-full items-center justify-center px-6 text-center text-sm text-muted-foreground">
        All workspaces are disabled for this business profile. Contact your superadmin.
      </div>
    );
  }

  if (isMobile) {
    return <MobileOpsShell opsDomain={effectiveDomain} />;
  }
  return <DesktopSplitView opsDomain={effectiveDomain} />;
}
