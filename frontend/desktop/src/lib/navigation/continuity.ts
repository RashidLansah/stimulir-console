import type { Location } from 'react-router-dom';

const LAST_ROUTE_KEY = 'stimulir:last_route:v1';
const RETURN_TO_KEY = 'stimulir:return_to:v1';

function hasBrowserStorage(): boolean {
  return typeof window !== 'undefined' && typeof window.localStorage !== 'undefined';
}

function isAuthRoute(path: string): boolean {
  return (
    path === '/login' ||
    path.startsWith('/auth/callback') ||
    path.startsWith('/integrations/callback')
  );
}

function isAdminRoute(path: string): boolean {
  return path === '/admin' || path.startsWith('/admin/');
}

function isOpsOrMobileRoute(path: string): boolean {
  return path.startsWith('/ops/') || path.startsWith('/mobile/');
}

export function toPathWithSearchAndHash(input: {
  pathname?: string;
  search?: string;
  hash?: string;
}): string {
  const pathname = String(input.pathname || '/');
  const search = String(input.search || '');
  const hash = String(input.hash || '');
  return `${pathname}${search}${hash}`;
}

export function sanitizeInternalPath(path: unknown): string | null {
  const value = String(path || '').trim();
  if (!value.startsWith('/')) return null;
  if (value.startsWith('//')) return null;
  if (value.includes('://')) return null;
  if (isAuthRoute(value)) return null;
  return value;
}

export function storeLastRoute(path: string): void {
  if (!hasBrowserStorage()) return;
  const safe = sanitizeInternalPath(path);
  if (!safe || safe === '/' || isAdminRoute(safe)) return;
  try {
    localStorage.setItem(LAST_ROUTE_KEY, safe);
  } catch {
    // ignore
  }
}

export function readLastRoute(): string | null {
  if (!hasBrowserStorage()) return null;
  try {
    const safe = sanitizeInternalPath(localStorage.getItem(LAST_ROUTE_KEY));
    if (!safe || isAdminRoute(safe)) {
      localStorage.removeItem(LAST_ROUTE_KEY);
      return null;
    }
    return safe;
  } catch {
    return null;
  }
}

export function storeReturnTo(path: string): void {
  if (!hasBrowserStorage()) return;
  const safe = sanitizeInternalPath(path);
  if (!safe) return;
  try {
    localStorage.setItem(RETURN_TO_KEY, safe);
  } catch {
    // ignore
  }
}

export function storeReturnToLocation(location: Pick<Location, 'pathname' | 'search' | 'hash'>): void {
  storeReturnTo(toPathWithSearchAndHash(location));
}

export function readReturnTo(): string | null {
  if (!hasBrowserStorage()) return null;
  try {
    return sanitizeInternalPath(localStorage.getItem(RETURN_TO_KEY));
  } catch {
    return null;
  }
}

export function clearReturnTo(): void {
  if (!hasBrowserStorage()) return;
  try {
    localStorage.removeItem(RETURN_TO_KEY);
  } catch {
    // ignore
  }
}

export function resolvePathFromRouterState(state: unknown): string | null {
  const from = (state as any)?.from;
  if (!from || typeof from !== 'object') return null;
  return sanitizeInternalPath(toPathWithSearchAndHash(from));
}

function resolveDomainFallbackPath(): string {
  if (!hasBrowserStorage()) return '/ops/finance/chat';
  try {
    const lastBase = String(localStorage.getItem('stimulir_last_ops_base') || '').trim();
    if (lastBase.startsWith('/mobile/')) return lastBase;

    const domain = String(
      localStorage.getItem('stimulir_last_ops_workspace') || localStorage.getItem('stimulir_last_ops_domain') || ''
    ).trim();
    if (domain === 'engineering' || domain === 'growth' || domain === 'legal') return `/ops/${domain}/chat`;
  } catch {
    // ignore
  }
  return '/ops/finance/chat';
}

/** Strip ?session=… and add a ?fresh=… token so the workspace opens a new chat. */
function stripSessionFromPath(path: string): string {
  const qIndex = path.indexOf('?');
  if (qIndex < 0) return `${path}?fresh=${Date.now()}`;
  const base = path.slice(0, qIndex);
  const params = new URLSearchParams(path.slice(qIndex));
  params.delete('session');
  params.delete('thread');
  if (!params.has('fresh')) params.set('fresh', String(Date.now()));
  const search = params.toString();
  return search ? `${base}?${search}` : base;
}

/** If the path is a govern route or bare ops base, return the chat route for that domain instead. */
function preferChatOverGovern(path: string): string {
  // Bare /ops/{domain} would render DesktopSplitView → govern redirect
  const bareMatch = path.match(/^\/ops\/(finance|engineering|growth|legal)\/?$/);
  if (bareMatch) {
    return `/ops/${bareMatch[1]}/chat`;
  }
  const governMatch = path.match(/^\/ops\/(finance|engineering|growth|legal)\/govern(?:\/|$)/);
  if (governMatch) {
    return `/ops/${governMatch[1]}/chat`;
  }
  return path;
}

function readLastAppRoute(): string | null {
  const lastRoute = readLastRoute();
  if (lastRoute && isOpsOrMobileRoute(lastRoute)) {
    return lastRoute;
  }
  return null;
}

export function resolveLaunchPath(): string {
  const lastRoute = readLastAppRoute();
  if (lastRoute) return preferChatOverGovern(lastRoute);
  return resolveDomainFallbackPath();
}

export function resolvePostAuthPath(state: unknown, options?: { preferRoot?: boolean }): string {
  const fromState = resolvePathFromRouterState(state);
  if (fromState) return preferChatOverGovern(fromState);
  const returnTo = readReturnTo();
  if (returnTo) return preferChatOverGovern(returnTo);
  if (options?.preferRoot) return '/';
  const lastRoute = readLastRoute();
  if (lastRoute) return preferChatOverGovern(lastRoute);
  return resolveDomainFallbackPath();
}

export function resolveBackToAppPath(): string {
  // Always land on a fresh chat — never resume a stale session.
  const lastRoute = readLastAppRoute();
  const base = lastRoute ? preferChatOverGovern(lastRoute) : resolveDomainFallbackPath();
  return stripSessionFromPath(base);
}

export function normalizeMobileChatHomePath(path: string): string {
  const value = String(path || '').trim();
  const chatMatch = value.match(/^\/ops\/(finance|engineering|growth|legal)\/chat(?:\?([^#]+))?$/);
  if (chatMatch) {
    const domain = chatMatch[1];
    const params = new URLSearchParams(chatMatch[2] || '');
    params.delete('thread');
    params.delete('session');
    params.delete('fresh');
    const query = params.toString();
    return `/ops/${domain}/inbox/new${query ? `?${query}` : ''}`;
  }

  const baseMatch = value.match(/^\/ops\/(finance|engineering|growth|legal)\/?(?:\?([^#]+))?$/);
  if (baseMatch) {
    const domain = baseMatch[1];
    const query = String(baseMatch[2] || '').trim();
    return `/ops/${domain}/inbox/new${query ? `?${query}` : ''}`;
  }

  return value;
}
