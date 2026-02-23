import type { OpsDomain } from '../lib/ops-domain';

export function normalizeOpsDomain(value: unknown): OpsDomain {
  const s = String(value || '').toLowerCase().trim();
  if (s === 'engineering') return 'engineering';
  if (s === 'growth') return 'growth';
  return 'finance';
}

export function toDomainTag(domain: OpsDomain): 'finance_ops' | 'engineering_ops' | 'growth_ops' {
  if (domain === 'engineering') return 'engineering_ops';
  if (domain === 'growth') return 'growth_ops';
  return 'finance_ops';
}

export type ParsedDeepLink =
  | { kind: 'ops-home'; opsDomain: OpsDomain }
  | { kind: 'ops-inbox'; opsDomain: OpsDomain }
  | { kind: 'ops-inbox-new'; opsDomain: OpsDomain }
  | { kind: 'ops-inbox-session'; opsDomain: OpsDomain; sessionId: string }
  | { kind: 'ops-live'; opsDomain: OpsDomain }
  | { kind: 'ops-more'; opsDomain: OpsDomain }
  | { kind: 'task'; taskId: string; opsDomain: OpsDomain }
  | { kind: 'context'; taskId: string; opsDomain: OpsDomain };

function normalizeUrlPathParts(u: URL): string[] {
  const host = (u.host || '').trim();
  const path = String(u.pathname || '').replace(/^\/+/, '');
  return [host, ...path.split('/').filter(Boolean)];
}

export function parseServerDeepLinkPath(path: string): ParsedDeepLink | null {
  const clean = String(path || '').trim();
  if (!clean) return null;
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
      if (!second) return { kind: 'ops-home', opsDomain: domain };
      if (second === 'inbox' && !parts[3]) return { kind: 'ops-inbox', opsDomain: domain };
      if (second === 'inbox' && parts[3] === 'new') return { kind: 'ops-inbox-new', opsDomain: domain };
      if (second === 'inbox' && parts[3]) {
        return { kind: 'ops-inbox-session', opsDomain: domain, sessionId: decodeURIComponent(parts[3]) };
      }
      if (second === 'live') return { kind: 'ops-live', opsDomain: domain };
      if (second === 'more') return { kind: 'ops-more', opsDomain: domain };
      if (second === 'task' && parts[3]) {
        return { kind: 'task', taskId: decodeURIComponent(parts[3]), opsDomain: domain };
      }
      if (second === 'context' && parts[3]) {
        return { kind: 'context', taskId: decodeURIComponent(parts[3]), opsDomain: domain };
      }
      return { kind: 'ops-home', opsDomain: domain };
    }

    if (parts[0] === 'task' && parts[1]) {
      const domain = normalizeOpsDomain(u.searchParams.get('domain') || 'finance');
      return { kind: 'task', taskId: decodeURIComponent(parts[1]), opsDomain: domain };
    }

    if (parts[0] === 'context' && parts[1]) {
      const domain = normalizeOpsDomain(u.searchParams.get('domain') || 'finance');
      return { kind: 'context', taskId: decodeURIComponent(parts[1]), opsDomain: domain };
    }
  } catch {
    // ignore
  }
  return null;
}
