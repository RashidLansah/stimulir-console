import { Suspense, lazy, useEffect } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useIsMobile } from '@/lib/hooks/useIsMobile';
import { MobileOpsShell, type OpsWorkspace } from './MobileOpsShell';
import { useBusinessAiAccess } from '@/lib/hooks/useBusinessAiAccess';
import { useBusiness } from '@/lib/business-context';
import { readStoredActiveProfileId } from '@/lib/active-profile-storage';
import { publishOpsWorkspaceContext } from '@/lib/business-context';
import { traceLoad } from '@/lib/debug/load-trace';
import { ErrorBoundary } from '@/components/errors/ErrorBoundary';

const DESKTOP_SPLIT_RETRY_KEY = 'stimulir:desktop_split_view_retry:v1';

function isDynamicImportFetchError(error: unknown): boolean {
  const message = String((error as { message?: string } | null)?.message || error || '').toLowerCase();
  return (
    message.includes('failed to fetch dynamically imported module') ||
    message.includes('importing a module script failed') ||
    message.includes('chunkloaderror') ||
    message.includes('loading chunk')
  );
}

const DesktopSplitView = lazy(async () => {
  try {
    const module = await import('@/pages/DesktopSplitView');
    if (typeof window !== 'undefined') {
      sessionStorage.removeItem(DESKTOP_SPLIT_RETRY_KEY);
    }
    return { default: module.DesktopSplitView };
  } catch (error) {
    if (typeof window !== 'undefined' && isDynamicImportFetchError(error)) {
      const currentTarget = `${window.location.pathname}${window.location.search}${window.location.hash}`;
      const lastRetryTarget = sessionStorage.getItem(DESKTOP_SPLIT_RETRY_KEY);
      if (lastRetryTarget !== currentTarget) {
        sessionStorage.setItem(DESKTOP_SPLIT_RETRY_KEY, currentTarget);
        window.location.reload();
        return new Promise<never>(() => {});
      }
      sessionStorage.removeItem(DESKTOP_SPLIT_RETRY_KEY);
    }
    throw error;
  }
});

type RouteRoot = 'ops' | 'mobile';
type ShellMode = 'responsive' | 'mobile';

function extractDomainFromPath(pathname: string): OpsWorkspace | null {
  const match = pathname.match(/^\/(?:ops|mobile)\/(finance|engineering|growth|legal)(?:\/|$)/);
  const domain = match?.[1];
  if (domain === 'finance' || domain === 'engineering' || domain === 'growth' || domain === 'legal') {
    return domain;
  }
  return null;
}

function replaceDomainInPath(pathname: string, domain: OpsWorkspace, fallbackRoot: RouteRoot): string {
  if (/^\/(?:ops|mobile)\/(finance|engineering|growth|legal)(?:\/|$)/.test(pathname)) {
    return pathname.replace(/^\/(ops|mobile)\/(finance|engineering|growth|legal)/, (_full, root) => `/${root}/${domain}`);
  }
  return `/${fallbackRoot}/${domain}`;
}

function mapDesktopChatPathToMobilePath(pathname: string, domain: OpsWorkspace, routeRoot: RouteRoot): string | null {
  const mobileBaseMatch = pathname.match(/^\/ops\/(finance|engineering|growth|legal)\/?$/);
  if (mobileBaseMatch) {
    return `/${routeRoot}/${domain}/inbox/new`;
  }

  const governMatch = pathname.match(/^\/ops\/(finance|engineering|growth|legal)\/govern(?:\/[^/?#]+)?$/);
  if (governMatch) {
    return `/${routeRoot}/${domain}/govern`;
  }

  const chatMatch = pathname.match(/^\/ops\/(finance|engineering|growth|legal)\/chat(?:\/)?$/);
  if (chatMatch) {
    return `/${routeRoot}/${domain}/inbox/new`;
  }

  const contextMatch = pathname.match(/^\/ops\/(finance|engineering|growth|legal)\/context\/([^/?#]+)(?:\/)?$/);
  if (contextMatch) {
    return `/${routeRoot}/${domain}/task/${contextMatch[2]}`;
  }

  return null;
}

export function ResponsiveOpsRoute({
  opsWorkspace,
  opsDomain,
  shellMode = 'responsive',
  routeRoot = 'ops',
}: {
  opsWorkspace?: OpsWorkspace;
  opsDomain?: OpsWorkspace;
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
  const routeWorkspace = opsWorkspace || opsDomain || 'finance';
  const requestedDomain = extractDomainFromPath(location.pathname) || routeWorkspace;
  const requestedAccessible = hasAccessData ? isWorkspaceAccessible(requestedDomain) : true;
  const fallbackDomain: OpsWorkspace = hasAccessData ? (defaultWorkspace || 'finance') : requestedDomain;
  const effectiveDomain: OpsWorkspace = requestedAccessible ? requestedDomain : fallbackDomain;
  const shouldRenderMobileShell = shellMode === 'mobile' || isMobile;
  const activeProfileId = String(activeProfile?.id || readStoredActiveProfileId() || '').trim();
  const aiAccessMatchesProfile = Boolean(
    activeProfileId &&
      aiAccessData?.business_profile_id &&
      String(aiAccessData.business_profile_id) === activeProfileId
  );
  const waitingForAiAccessHydration = Boolean(activeProfileId) && !aiAccessMatchesProfile && !aiAccessError;
  const showWorkspaceLoader = shouldRenderMobileShell
    ? businessLoading || aiAccessLoading || waitingForAiAccessHydration
    : !activeProfileId && (businessLoading || aiAccessLoading || waitingForAiAccessHydration);

  useEffect(() => {
    traceLoad('route.guard.state', {
	      pathname: `${location.pathname}${location.search || ''}`,
	      opsWorkspace: routeWorkspace,
	      opsDomain: routeWorkspace,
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
    routeWorkspace,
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
    publishOpsWorkspaceContext(effectiveDomain, {
      basePath: `/${routeRoot}/${effectiveDomain}`,
    });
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

    if (shouldRenderMobileShell) {
      const mobileMappedPath = mapDesktopChatPathToMobilePath(location.pathname, effectiveDomain, routeRoot);
      if (mobileMappedPath) {
        const next = `${mobileMappedPath}${location.search || ''}`;
        if (`${location.pathname}${location.search || ''}` !== next) {
          traceLoad('route.guard.redirect.mobile_chat_continuity', {
            from: `${location.pathname}${location.search || ''}`,
            to: next,
          });
          navigate(next, { replace: true });
        }
        return;
      }
    } else {
      // Desktop split view expects root-level ops routes.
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

  if (hasAccessData && !hasAnyAccessibleWorkspace) {
    return (
      <div className="flex h-full items-center justify-center px-6 text-center text-sm text-muted-foreground">
        All workspaces are disabled for this business profile. Contact your superadmin.
      </div>
    );
  }

  if (shouldRenderMobileShell) {
    return <MobileOpsShell opsWorkspace={effectiveDomain} opsDomain={effectiveDomain} basePath={`/${routeRoot}/${effectiveDomain}`} />;
  }
  return (
    <Suspense
      fallback={
        <div className="relative h-full w-full bg-background" aria-hidden="true">
          <div className="absolute inset-x-0 top-0 h-0.5 bg-muted/60">
            <div className="h-full w-1/3 bg-emerald-500 motion-safe:animate-pulse" />
          </div>
        </div>
      }
    >
      <ErrorBoundary name="Workspace">
        <DesktopSplitView opsWorkspace={effectiveDomain} opsDomain={effectiveDomain} />
      </ErrorBoundary>
    </Suspense>
  );
}
