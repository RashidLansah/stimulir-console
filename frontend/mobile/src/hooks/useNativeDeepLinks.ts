import { useCallback, useEffect, useRef } from 'react';
import { Linking } from 'react-native';
import type { NavigationContainerRefWithCurrent } from '@react-navigation/native';
import * as WebBrowser from 'expo-web-browser';

import type { RootStackParamList } from '../navigation/types';
import { parseDeepLink } from '../navigation/domain-routing';
import type { OpsWorkspace } from '../lib/ops-domain';

type SetOpsWorkspace = (next: OpsWorkspace) => Promise<void>;

function isLikelyFileUrl(urlValue: string): boolean {
  const value = String(urlValue || '').trim();
  if (!value) return false;
  try {
    const parsed = new URL(value);
    const path = String(parsed.pathname || '').toLowerCase();
    if (path.includes('/storage/v1/object/')) return true;
    return /\.(pdf|png|jpe?g|webp|heic|csv|json|zip|txt)$/i.test(path);
  } catch {
    return false;
  }
}

export function useNativeDeepLinks(params: {
  navigationRef: NavigationContainerRefWithCurrent<RootStackParamList>;
  isAuthenticated: boolean;
  navReady: boolean;
  setOpsWorkspace: SetOpsWorkspace;
}) {
  const { navigationRef, isAuthenticated, navReady, setOpsWorkspace } = params;
  const pendingUrlRef = useRef<string | null>(null);

  const routeUrl = useCallback(
    async (url: string) => {
      if (!url || url.startsWith('stimulir://auth/callback') || url.startsWith('stimulir://integrations/callback')) return;
      const parsed = parseDeepLink(url);
      if (!parsed) return;

      if (!navReady || !navigationRef.isReady() || !isAuthenticated) {
        pendingUrlRef.current = url;
        return;
      }

      const toMain = async (screen: 'Home' | 'Inbox' | 'Live' | 'More', workspace: OpsWorkspace) => {
        await setOpsWorkspace(workspace);
        if (screen === 'More') {
          navigationRef.navigate('Main', {
            screen: 'More',
            params: { screen: 'MoreHome', params: { opsWorkspace: workspace, opsDomain: workspace } },
          });
          return;
        }
        navigationRef.navigate('Main', { screen, params: { opsWorkspace: workspace, opsDomain: workspace } });
      };

      const toFreshInboxChat = async (workspace: OpsWorkspace) => {
        await toMain('Inbox', workspace);
        navigationRef.navigate('ChatThreadNew', { opsWorkspace: workspace, opsDomain: workspace, source: 'inbox' });
      };

      if (parsed.kind === 'ops-home') {
        await toFreshInboxChat(parsed.opsWorkspace);
        return;
      }
      if (parsed.kind === 'ops-inbox') {
        await toMain('Inbox', parsed.opsWorkspace);
        return;
      }
      if (parsed.kind === 'ops-inbox-new') {
        await toFreshInboxChat(parsed.opsWorkspace);
        return;
      }
      if (parsed.kind === 'ops-inbox-session') {
        await toMain('Inbox', parsed.opsWorkspace);
        navigationRef.navigate('ChatThreadSession', {
          opsWorkspace: parsed.opsWorkspace,
          opsDomain: parsed.opsWorkspace,
          sessionId: parsed.sessionId,
        });
        return;
      }
      if (parsed.kind === 'ops-live') {
        await toMain('Live', parsed.opsWorkspace);
        return;
      }
      if (parsed.kind === 'ops-more') {
        await toMain('More', parsed.opsWorkspace);
        return;
      }
      if (parsed.kind === 'task') {
        await setOpsWorkspace(parsed.opsWorkspace);
        navigationRef.navigate('TaskDetail', {
          taskId: parsed.taskId,
          opsWorkspace: parsed.opsWorkspace,
          opsDomain: parsed.opsWorkspace,
        });
        return;
      }
      if (parsed.kind === 'context') {
        await setOpsWorkspace(parsed.opsWorkspace);
        navigationRef.navigate('TaskDetail', {
          taskId: parsed.taskId,
          opsWorkspace: parsed.opsWorkspace,
          opsDomain: parsed.opsWorkspace,
          focusAsk: true,
        });
        return;
      }
      if (parsed.kind === 'managed-auth') {
        navigationRef.navigate('ManagedAuth', {
          url: parsed.url,
          ...(parsed.requestId ? { requestId: parsed.requestId } : {}),
        });
        return;
      }
      if (parsed.kind === 'managed-auth-complete') {
        // openAuthSessionAsync resolves this callback in-place; if it also reaches Linking,
        // treat it as handled and avoid unexpected navigation churn.
        return;
      }
      if (parsed.kind === 'webapp') {
        if (isLikelyFileUrl(parsed.url)) {
          await WebBrowser.openBrowserAsync(parsed.url, { showTitle: true });
          return;
        }
        navigationRef.navigate('WebApp', { url: parsed.url });
      }
    },
    [isAuthenticated, navReady, navigationRef, setOpsWorkspace]
  );

  useEffect(() => {
    if (!isAuthenticated || !navReady || !navigationRef.isReady()) return;
    const pending = pendingUrlRef.current;
    if (!pending) return;
    pendingUrlRef.current = null;
    void routeUrl(pending);
  }, [isAuthenticated, navReady, navigationRef, routeUrl]);

  useEffect(() => {
    const onUrl = ({ url }: { url: string }) => {
      void routeUrl(url);
    };

    void Linking.getInitialURL().then((url) => {
      if (url) void routeUrl(url);
    });

    const sub = Linking.addEventListener('url', onUrl);
    return () => sub.remove();
  }, [routeUrl]);
}
