import { useEffect } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { DesktopSplitView } from '@/pages/DesktopSplitView';
import { useIsMobile } from '@/lib/hooks/useIsMobile';
import { MobileOpsShell, type OpsDomain } from './MobileOpsShell';
import { useBusinessAiAccess } from '@/lib/hooks/useBusinessAiAccess';

type RouteRoot = 'ops' | 'mobile';
type ShellMode = 'responsive' | 'mobile';

function extractDomainFromPath(pathname: string): OpsDomain | null {
  const match = pathname.match(/^\/(?:ops|mobile)\/(finance|engineering|growth)(?:\/|$)/);
  const domain = match?.[1];
  if (domain === 'finance' || domain === 'engineering' || domain === 'growth') {
    return domain;
  }
  return null;
}

function replaceDomainInPath(pathname: string, domain: OpsDomain, fallbackRoot: RouteRoot): string {
  if (/^\/(?:ops|mobile)\/(finance|engineering|growth)(?:\/|$)/.test(pathname)) {
    return pathname.replace(/^\/(ops|mobile)\/(finance|engineering|growth)/, (_full, root) => `/${root}/${domain}`);
  }
  return `/${fallbackRoot}/${domain}`;
}

export function ResponsiveOpsRoute({
  opsDomain,
  shellMode = 'responsive',
  routeRoot = 'ops',
}: {
  opsDomain: OpsDomain;
  shellMode?: ShellMode;
  routeRoot?: RouteRoot;
}) {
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
  const shouldRenderMobileShell = shellMode === 'mobile' || isMobile;

  useEffect(() => {
    if (aiAccessLoading) return;

    if (!hasAnyAccessibleWorkspace) {
      return;
    }

    if (!requestedAccessible) {
      const targetPath = replaceDomainInPath(location.pathname, fallbackDomain, routeRoot);
      const next = `${targetPath}${location.search || ''}`;
      if (`${location.pathname}${location.search || ''}` !== next) {
        navigate(next, { replace: true });
      }
      return;
    }

    // Desktop split view expects root-level ops routes.
    if (!shouldRenderMobileShell) {
      const base = `/${routeRoot}/${effectiveDomain}`;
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
    hasAnyAccessibleWorkspace,
    location.pathname,
    location.search,
    navigate,
    requestedAccessible,
    routeRoot,
    shouldRenderMobileShell,
  ]);

  if (aiAccessLoading) {
    return (
      <div
        className="relative h-full w-full bg-background"
        role="status"
        aria-live="polite"
        aria-label="Loading workspace"
      >
        <div className="absolute inset-x-0 top-0 h-0.5 bg-muted/60">
          <div className="h-full w-1/3 bg-emerald-500 motion-safe:animate-pulse" />
        </div>
      </div>
    );
  }

  if (!hasAnyAccessibleWorkspace) {
    return (
      <div className="flex h-full items-center justify-center px-6 text-center text-sm text-muted-foreground">
        All workspaces are disabled for this business profile. Contact your superadmin.
      </div>
    );
  }

  if (shouldRenderMobileShell) {
    return <MobileOpsShell opsDomain={effectiveDomain} basePath={`/${routeRoot}/${effectiveDomain}`} />;
  }
  return <DesktopSplitView opsDomain={effectiveDomain} />;
}
