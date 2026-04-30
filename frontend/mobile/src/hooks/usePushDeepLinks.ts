import { useEffect } from 'react';
import * as Notifications from 'expo-notifications';
import Constants from 'expo-constants';
import { Linking } from 'react-native';
import { parseServerDeepLinkPath, type ParsedDeepLink } from '../navigation/domain-routing';

type DeepLinkPayload = {
  url?: unknown;
  path?: unknown;
  taskId?: unknown;
  contextId?: unknown;
  notificationId?: unknown;
  stimulir?: unknown;
};

function asString(v: unknown): string | null {
  return typeof v === 'string' && v.trim() ? v : null;
}

function getConsoleHost(): string {
  const extra = (Constants.expoConfig?.extra || {}) as Record<string, unknown>;
  const raw = typeof extra.consoleUrl === 'string' ? extra.consoleUrl : 'https://console.stimulir.com';
  try {
    return new URL(raw.trim() || 'https://console.stimulir.com').host;
  } catch {
    return 'console.stimulir.com';
  }
}

function deepLinkFromParsed(parsed: ParsedDeepLink): string {
  if (parsed.kind === 'ops-home') return `stimulir://ops/${parsed.opsWorkspace}`;
  if (parsed.kind === 'ops-inbox') return `stimulir://ops/${parsed.opsWorkspace}/inbox`;
  if (parsed.kind === 'ops-inbox-new') return `stimulir://ops/${parsed.opsWorkspace}/inbox/new`;
  if (parsed.kind === 'ops-inbox-session') {
    return `stimulir://ops/${parsed.opsWorkspace}/inbox/${encodeURIComponent(parsed.sessionId)}`;
  }
  if (parsed.kind === 'ops-live') return `stimulir://ops/${parsed.opsWorkspace}/live`;
  if (parsed.kind === 'ops-more') return `stimulir://ops/${parsed.opsWorkspace}/more`;
  if (parsed.kind === 'task') return `stimulir://task/${encodeURIComponent(parsed.taskId)}?workspace=${parsed.opsWorkspace}&domain=${parsed.opsWorkspace}`;
  if (parsed.kind === 'managed-auth') {
    const requestQuery = parsed.requestId ? `&request_id=${encodeURIComponent(parsed.requestId)}` : '';
    return `stimulir://managed-auth?url=${encodeURIComponent(parsed.url)}${requestQuery}`;
  }
  if (parsed.kind === 'managed-auth-complete') {
    const requestQuery = parsed.requestId ? `?request_id=${encodeURIComponent(parsed.requestId)}` : '';
    return `stimulir://managed-auth-complete${requestQuery}`;
  }
  if (parsed.kind === 'webapp') return `stimulir://webapp?url=${encodeURIComponent(parsed.url)}`;
  return `stimulir://context/${encodeURIComponent(parsed.taskId)}?workspace=${parsed.opsWorkspace}&domain=${parsed.opsWorkspace}`;
}

function deepLinkFromMobilePath(path: string, search: string): string | null {
  const parts = String(path || '')
    .replace(/^\/+/, '')
    .split('/')
    .filter(Boolean);
  if (parts[0] !== 'mobile') return null;

  const domain = parts[1];
  if (domain !== 'finance' && domain !== 'engineering' && domain !== 'growth' && domain !== 'legal') return null;

  const section = parts[2] || '';
  if (!section) return `stimulir://ops/${domain}${search}`;
  if (section === 'inbox' && !parts[3]) return `stimulir://ops/${domain}/inbox${search}`;
  if (section === 'inbox' && parts[3] === 'new') return `stimulir://ops/${domain}/inbox/new${search}`;
  if (section === 'inbox' && parts[3]) {
    return `stimulir://ops/${domain}/inbox/${encodeURIComponent(parts[3])}${search}`;
  }
  if (section === 'task' && parts[3]) {
    const query = new URLSearchParams(search.replace(/^\?/, ''));
    if (query.get('ask') === '1') {
      return `stimulir://context/${encodeURIComponent(parts[3])}?domain=${domain}`;
    }
    return `stimulir://task/${encodeURIComponent(parts[3])}?domain=${domain}`;
  }
  if (section === 'context' && parts[3]) {
    return `stimulir://context/${encodeURIComponent(parts[3])}?domain=${domain}`;
  }
  if (section === 'live') return `stimulir://ops/${domain}/live${search}`;
  if (section === 'more') return `stimulir://ops/${domain}/more${search}`;
  return `stimulir://ops/${domain}${search}`;
}

function toInternalDeepLink(value: string): string | null {
  const raw = String(value || '').trim();
  if (!raw) return null;
  if (raw.startsWith('stimulir://')) return raw;

  let path = raw;
  let search = '';

  if (raw.startsWith('http://') || raw.startsWith('https://')) {
    try {
      const url = new URL(raw);
      if (url.host !== getConsoleHost()) return null;
      path = url.pathname || '/';
      search = url.search || '';
    } catch {
      return null;
    }
  } else {
    const queryIndex = raw.indexOf('?');
    if (queryIndex >= 0) {
      path = raw.slice(0, queryIndex);
      search = raw.slice(queryIndex);
    }
    if (!path.startsWith('/')) path = `/${path}`;
  }

  const mobile = deepLinkFromMobilePath(path, search);
  if (mobile) return mobile;

  const parsed = parseServerDeepLinkPath(`${path}${search}`);
  if (parsed) return deepLinkFromParsed(parsed);

  const normalized = `${path}${search}`.replace(/^\/+/, '');
  if (!normalized) return null;
  if (normalized.startsWith('ops/') || normalized.startsWith('task/') || normalized.startsWith('context/')) {
    return `stimulir://${normalized}`;
  }
  return null;
}

function buildDeepLink(data: DeepLinkPayload): string | null {
  const url = asString(data.url);
  if (url) {
    const mapped = toInternalDeepLink(url);
    if (mapped) return mapped;
  }

  const path = asString(data.path);
  if (path) {
    const mapped = toInternalDeepLink(path);
    if (mapped) return mapped;
  }

  // Back-compat: some payloads nest under `stimulir`.
  const stimulirObj = (data.stimulir && typeof data.stimulir === 'object') ? (data.stimulir as any) : null;
  const nestedPath = stimulirObj ? asString(stimulirObj.deep_link_path) : null;
  if (nestedPath) {
    const mapped = toInternalDeepLink(nestedPath);
    if (mapped) return mapped;
  }

  const taskId = asString(data.taskId);
  if (taskId) return `stimulir://task/${encodeURIComponent(taskId)}`;

  const contextId = asString(data.contextId);
  if (contextId) return `stimulir://context/${encodeURIComponent(contextId)}`;

  return null;
}

async function handleResponse(response: Notifications.NotificationResponse | null | undefined) {
  if (!response) return;
  const data = (response.notification.request.content.data || {}) as DeepLinkPayload;
  const deepLink = buildDeepLink(data);
  if (!deepLink || !deepLink.startsWith('stimulir://')) return;

  try {
    await Linking.openURL(deepLink);
  } catch {
    // ignore
  }
}

/**
 * Wire push notifications -> deep links.
 *
 * Expected payload formats (any one of these):
 * - data.url: full deep link or first-party console https URL
 * - data.path: "context/<uuid>" or "ops" etc
 * - data.taskId / data.contextId
 */
export function usePushDeepLinks() {
  useEffect(() => {
    let mounted = true;

    Notifications.getLastNotificationResponseAsync().then((resp) => {
      if (!mounted) return;
      void handleResponse(resp);
    });

    const sub = Notifications.addNotificationResponseReceivedListener((resp) => {
      void handleResponse(resp);
    });

    return () => {
      mounted = false;
      sub.remove();
    };
  }, []);
}
