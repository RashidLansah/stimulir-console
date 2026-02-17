import { useEffect } from 'react';
import * as Notifications from 'expo-notifications';
import { Linking } from 'react-native';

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

function buildDeepLink(data: DeepLinkPayload): string | null {
  const url = asString(data.url);
  if (url) return url;

  const path = asString(data.path);
  if (path) {
    const trimmed = path.replace(/^\/+/, '');
    return `stimulir://${trimmed}`;
  }

  // Back-compat: some payloads nest under `stimulir`.
  const stimulirObj = (data.stimulir && typeof data.stimulir === 'object') ? (data.stimulir as any) : null;
  const nestedPath = stimulirObj ? asString(stimulirObj.deep_link_path) : null;
  if (nestedPath) {
    const trimmed = nestedPath.replace(/^\/+/, '');
    return `stimulir://${trimmed}`;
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
  if (!deepLink) return;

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
 * - data.url: full deep link or https url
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
