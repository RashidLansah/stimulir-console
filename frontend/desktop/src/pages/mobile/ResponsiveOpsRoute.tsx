import { Suspense, lazy, useEffect } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useIsMobile } from '@/lib/hooks/useIsMobile';
import { MobileOpsShell, type OpsDomain } from './MobileOpsShell';
import { useBusinessAiAccess } from '@/lib/hooks/useBusinessAiAccess';
import { useBusiness } from '@/lib/business-context';
import { traceLoad } from '@/lib/debug/load-trace';
import { DesktopHomeSnapshot } from '@/components/layout/DesktopHomeSnapshot';

const DesktopSplitView = lazy(async () => {
  const module = await import('@/pages/DesktopSplitView');
  return { default: module.DesktopSplitView };
});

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
  const { activeProfile, loading: businessLoading } = useBusiness();
  const {
    data: aiAccessData,
    error: aiAccessError,
    loading: aiAccessLoading,
    isWorkspaceAccessible,
    defaultWorkspace,
    availableWorkspaceDomains,
  } = useBusinessAiAccess();

  const hasAccessData = Boolean(aiAccessData);
  const hasAnyAccessibleWorkspace = hasAccessData ? availableWorkspaceDomains.length > 0 : true;
  const requestedDomain = extractDomainFromPath(location.pathname) || opsDomain;
  const requestedAccessible = hasAccessData ? isWorkspaceAccessible(requestedDomain) : true;
  const fallbackDomain: OpsDomain = hasAccessData ? (defaultWorkspace || 'finance') : requestedDomain;
  const effectiveDomain: OpsDomain = requestedAccessible ? requestedDomain : fallbackDomain;
  const shouldRenderMobileShell = shellMode === 'mobile' || isMobile;
  const activeProfileId = String(activeProfile?.id || '').trim();
  const aiAccessMatchesProfile = Boolean(
    activeProfileId &&
      aiAccessData?.business_profile_id &&
      String(aiAccessData.business_profile_id) === activeProfileId
  );
  const waitingForAiAccessHydration = Boolean(activeProfileId) && !aiAccessMatchesProfile && !aiAccessError;
  const showWorkspaceLoader = businessLoading || aiAccessLoading || waitingForAiAccessHydration;

  useEffect(() => {
    traceLoad('route.guard.state', {
      pathname: `${location.pathname}${location.search || ''}`,
      opsDomain,
      requestedDomain,
      effectiveDomain,
      businessLoading,
      aiAccessLoading,
      hasAccessData,
      waitingForAiAccessHydration,
      activeProfileId: activeProfileId || null,
      aiAccessBusinessProfileId: aiAccessData?.business_profile_id || null,
    });
  }, [
    activeProfileId,
    aiAccessData?.business_profile_id,
    aiAccessLoading,
    businessLoading,
    effectiveDomain,
    hasAccessData,
    location.pathname,
    location.search,
    opsDomain,
    requestedDomain,
    waitingForAiAccessHydration,
  ]);

  useEffect(() => {
    traceLoad(showWorkspaceLoader ? 'ui.loader.workspace.show' : 'ui.loader.workspace.hide', {
      pathname: `${location.pathname}${location.search || ''}`,
      businessLoading,
      aiAccessLoading,
      waitingForAiAccessHydration,
    });
  }, [aiAccessLoading, businessLoading, location.pathname, location.search, showWorkspaceLoader, waitingForAiAccessHydration]);

  useEffect(() => {
    if (showWorkspaceLoader) return;
    try {
      localStorage.setItem('stimulir_last_ops_domain', effectiveDomain);
      localStorage.setItem('stimulir_last_ops_base', `/${routeRoot}/${effectiveDomain}`);
    } catch {
      // ignore
    }
  }, [effectiveDomain, routeRoot, showWorkspaceLoader]);

  useEffect(() => {
    if (aiAccessLoading) return;
    if (waitingForAiAccessHydration) return;
    if (!hasAccessData) return;

    if (!hasAnyAccessibleWorkspace) {
      return;
    }

    if (!requestedAccessible) {
      const targetPath = replaceDomainInPath(location.pathname, fallbackDomain, routeRoot);
      const next = `${targetPath}${location.search || ''}`;
      if (`${location.pathname}${location.search || ''}` !== next) {
        traceLoad('route.guard.redirect.domain_fallback', {
          from: `${location.pathname}${location.search || ''}`,
          to: next,
          fallbackDomain,
        });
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
        traceLoad('route.guard.redirect.desktop_base', {
          from: location.pathname,
          to: base,
        });
        navigate(base, { replace: true });
      }
    }
  }, [
    aiAccessLoading,
    effectiveDomain,
    fallbackDomain,
    hasAccessData,
    hasAnyAccessibleWorkspace,
    location.pathname,
    location.search,
    navigate,
    requestedAccessible,
    routeRoot,
    shouldRenderMobileShell,
    waitingForAiAccessHydration,
  ]);

  if (showWorkspaceLoader) {
    return (
      <DesktopHomeSnapshot
        opsDomain={requestedDomain}
        activeProfile={activeProfile}
        showTopLoader
        showHydratingState
        className="h-full min-h-full"
      />
    );
  }

  if (hasAccessData && !hasAnyAccessibleWorkspace) {
    return (
      <div className="flex h-full items-center justify-center px-6 text-center text-sm text-muted-foreground">
        All workspaces are disabled for this business profile. Contact your superadmin.
      </div>
    );
  }

  if (shouldRenderMobileShell) {
    return <MobileOpsShell opsDomain={effectiveDomain} basePath={`/${routeRoot}/${effectiveDomain}`} />;
  }
  return (
    <Suspense
      fallback={
        <DesktopHomeSnapshot
          opsDomain={effectiveDomain}
          activeProfile={activeProfile}
          showTopLoader
          showHydratingState
          className="h-full min-h-full"
        />
      }
    >
      <DesktopSplitView opsDomain={effectiveDomain} />
    </Suspense>
  );
}
