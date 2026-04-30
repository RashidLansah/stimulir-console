import type { OpsDomain, OpsWorkspace } from '../lib/ops-domain';

export function normalizeOpsWorkspace(value: unknown): OpsWorkspace {
  const s = String(value || '').toLowerCase().trim();
  if (s === 'engineering') return 'engineering';
  if (s === 'growth') return 'growth';
  if (s === 'legal') return 'legal';
  return 'finance';
}

export const normalizeOpsDomain = normalizeOpsWorkspace;

export function toWorkspaceTag(opsWorkspace: OpsWorkspace): 'finance_ops' | 'engineering_ops' | 'growth_ops' | 'legal_ops' {
  if (opsWorkspace === 'engineering') return 'engineering_ops';
  if (opsWorkspace === 'growth') return 'growth_ops';
  if (opsWorkspace === 'legal') return 'legal_ops';
  return 'finance_ops';
}

export const toDomainTag = toWorkspaceTag;

export type ParsedDeepLink =
  | { kind: 'ops-home'; opsWorkspace: OpsWorkspace; opsDomain: OpsDomain }
  | { kind: 'ops-inbox'; opsWorkspace: OpsWorkspace; opsDomain: OpsDomain }
  | { kind: 'ops-inbox-new'; opsWorkspace: OpsWorkspace; opsDomain: OpsDomain }
  | { kind: 'ops-inbox-session'; opsWorkspace: OpsWorkspace; opsDomain: OpsDomain; sessionId: string }
  | { kind: 'ops-live'; opsWorkspace: OpsWorkspace; opsDomain: OpsDomain }
  | { kind: 'ops-more'; opsWorkspace: OpsWorkspace; opsDomain: OpsDomain }
  | { kind: 'task'; taskId: string; opsWorkspace: OpsWorkspace; opsDomain: OpsDomain }
  | { kind: 'context'; taskId: string; opsWorkspace: OpsWorkspace; opsDomain: OpsDomain }
  | { kind: 'managed-auth'; url: string; requestId?: string }
  | { kind: 'managed-auth-complete'; requestId?: string }
  | { kind: 'webapp'; url: string };

function normalizeUrlPathParts(u: URL): string[] {
  const host = (u.host || '').trim();
  const path = String(u.pathname || '').replace(/^\/+/, '');
  return [host, ...path.split('/').filter(Boolean)];
}

function parseMobilePathToDeepLink(path: string, search: string): ParsedDeepLink | null {
  const parts = String(path || '')
    .replace(/^\/+/, '')
    .split('/')
    .filter(Boolean);
  if (parts[0] !== 'mobile') return null;

  const domain = normalizeOpsDomain(parts[1] || 'finance');
  const section = parts[2] || '';
  if (!section) return { kind: 'ops-home', opsWorkspace: domain, opsDomain: domain };
  if (section === 'inbox' && !parts[3]) return { kind: 'ops-inbox', opsWorkspace: domain, opsDomain: domain };
  if (section === 'inbox' && parts[3] === 'new') return { kind: 'ops-inbox-new', opsWorkspace: domain, opsDomain: domain };
  if (section === 'inbox' && parts[3]) {
    return { kind: 'ops-inbox-session', opsWorkspace: domain, opsDomain: domain, sessionId: decodeURIComponent(parts[3]) };
  }
  if (section === 'live') return { kind: 'ops-live', opsWorkspace: domain, opsDomain: domain };
  if (section === 'more') return { kind: 'ops-more', opsWorkspace: domain, opsDomain: domain };
  if (section === 'task' && parts[3]) {
    const q = new URLSearchParams(search.replace(/^\?/, ''));
    const taskId = decodeURIComponent(parts[3]);
    if (q.get('ask') === '1') return { kind: 'context', taskId, opsWorkspace: domain, opsDomain: domain };
    return { kind: 'task', taskId, opsWorkspace: domain, opsDomain: domain };
  }
  if (section === 'context' && parts[3]) {
    return { kind: 'context', taskId: decodeURIComponent(parts[3]), opsWorkspace: domain, opsDomain: domain };
  }
  return { kind: 'ops-home', opsWorkspace: domain, opsDomain: domain };
}

export function parseServerDeepLinkPath(path: string): ParsedDeepLink | null {
  const clean = String(path || '').trim();
  if (!clean) return null;

  if (clean.startsWith('stimulir://')) return parseDeepLink(clean);

  if (clean.startsWith('http://') || clean.startsWith('https://')) {
    try {
      const u = new URL(clean);
      const mobile = parseMobilePathToDeepLink(u.pathname || '/', u.search || '');
      if (mobile) return mobile;
      return parseServerDeepLinkPath(`${u.pathname || '/'}${u.search || ''}`);
    } catch {
      return null;
    }
  }

  const queryIndex = clean.indexOf('?');
  const rawPath = queryIndex >= 0 ? clean.slice(0, queryIndex) : clean;
  const search = queryIndex >= 0 ? clean.slice(queryIndex) : '';
  const mobile = parseMobilePathToDeepLink(rawPath, search);
  if (mobile) return mobile;

  const normalized = clean.startsWith('/') ? clean : `/${clean}`;
  return parseDeepLink(`stimulir://${normalized.replace(/^\/+/, '')}`);
}

export function parseDeepLink(url: string): ParsedDeepLink | null {
  try {
    const u = new URL(url);
    if (u.protocol !== 'stimulir:') return null;
    const parts = normalizeUrlPathParts(u);

    if (parts[0] === 'ops') {
      const domain = normalizeOpsDomain(parts[1] || 'finance');
      const second = parts[2] || '';
      if (!second) return { kind: 'ops-home', opsWorkspace: domain, opsDomain: domain };
      if (second === 'inbox' && !parts[3]) return { kind: 'ops-inbox', opsWorkspace: domain, opsDomain: domain };
      if (second === 'inbox' && parts[3] === 'new') return { kind: 'ops-inbox-new', opsWorkspace: domain, opsDomain: domain };
      if (second === 'inbox' && parts[3]) {
        return { kind: 'ops-inbox-session', opsWorkspace: domain, opsDomain: domain, sessionId: decodeURIComponent(parts[3]) };
      }
      if (second === 'live') return { kind: 'ops-live', opsWorkspace: domain, opsDomain: domain };
      if (second === 'more') return { kind: 'ops-more', opsWorkspace: domain, opsDomain: domain };
      if (second === 'task' && parts[3]) {
        return { kind: 'task', taskId: decodeURIComponent(parts[3]), opsWorkspace: domain, opsDomain: domain };
      }
      if (second === 'context' && parts[3]) {
        return { kind: 'context', taskId: decodeURIComponent(parts[3]), opsWorkspace: domain, opsDomain: domain };
      }
      return { kind: 'ops-home', opsWorkspace: domain, opsDomain: domain };
    }

    const searchWorkspace = () =>
      u.searchParams.get('workspace') ||
      u.searchParams.get('ops_workspace') ||
      u.searchParams.get('opsWorkspace') ||
      u.searchParams.get('domain') ||
      'finance';

    if (parts[0] === 'task' && parts[1]) {
      const workspace = normalizeOpsWorkspace(searchWorkspace());
      return { kind: 'task', taskId: decodeURIComponent(parts[1]), opsWorkspace: workspace, opsDomain: workspace };
    }

    if (parts[0] === 'context' && parts[1]) {
      const workspace = normalizeOpsWorkspace(searchWorkspace());
      return { kind: 'context', taskId: decodeURIComponent(parts[1]), opsWorkspace: workspace, opsDomain: workspace };
    }

    if (parts[0] === 'webapp') {
      const target = String(u.searchParams.get('url') || '').trim();
      if (target) return { kind: 'webapp', url: target };
      return null;
    }

    if (parts[0] === 'managed-auth') {
      const target = String(u.searchParams.get('url') || '').trim();
      const requestId = String(
        u.searchParams.get('request_id') || u.searchParams.get('requestId') || ''
      ).trim();
      if (target) {
        return {
          kind: 'managed-auth',
          url: target,
          ...(requestId ? { requestId } : {}),
        };
      }
      return null;
    }

    if (parts[0] === 'managed-auth-complete') {
      const requestId = String(
        u.searchParams.get('request_id') || u.searchParams.get('requestId') || ''
      ).trim();
      return {
        kind: 'managed-auth-complete',
        ...(requestId ? { requestId } : {}),
      };
    }
  } catch {
    // ignore
  }
  return null;
}
