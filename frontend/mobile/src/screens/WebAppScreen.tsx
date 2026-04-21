import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator,
  AppState,
  Linking,
  Modal,
  Platform,
  Pressable,
  SafeAreaView,
  Share,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { useRoute } from '@react-navigation/native';
import type { RouteProp } from '@react-navigation/native';
import Constants from 'expo-constants';
import { WebView, type WebViewMessageEvent } from 'react-native-webview';
import AsyncStorage from '@react-native-async-storage/async-storage';
import * as LocalAuthentication from 'expo-local-authentication';
import { useAuth } from '../state/auth';
import type { RootStackParamList } from '../navigation/types';
import { colors, radii } from '../lib/theme';

type WebInboundMessage =
  | { type: 'open-url'; url: string }
  | { type: 'log'; level?: 'debug' | 'info' | 'warn' | 'error'; message: string };

function getConsoleUrl(): string {
  const extra = (Constants.expoConfig?.extra || {}) as Record<string, unknown>;
  const url = typeof extra.consoleUrl === 'string' ? extra.consoleUrl : '';
  return url.trim() || 'https://console.stimulir.com';
}

function safeJoinUrl(baseUrl: string, path: string): string {
  const trimmedBase = baseUrl.replace(/\/+$/, '');
  const trimmedPath = path.replace(/^\/+/, '');
  return `${trimmedBase}/${trimmedPath}`;
}

function mapDeepLinkToConsolePath(url: string): string | null {
  try {
    const u = new URL(url);
    const host = (u.host || '').replace(/^\/+/, '').trim();
    const pathParts = String(u.pathname || '')
      .replace(/^\/+/, '')
      .split('/')
      .filter(Boolean);
    const parts = [host, ...pathParts];
    const domainFromQuery = String(u.searchParams.get('domain') || '').toLowerCase().trim();
    const normalizedDomain =
      domainFromQuery === 'engineering' || domainFromQuery === 'growth' || domainFromQuery === 'legal'
        ? domainFromQuery
        : 'finance';

    // Contract: stimulir://ops/{domain}/...
    if (parts[0] === 'ops') {
      const domain = parts[1] === 'engineering' || parts[1] === 'growth' || parts[1] === 'legal' ? parts[1] : 'finance';
      const route = parts[2] || '';
      const targetId = parts[3] || '';
      const q = new URLSearchParams(u.searchParams);

      if (!route) return `mobile/${domain}${u.search || ''}${u.hash || ''}`;
      if (route === 'context' && targetId) {
        const qs = q.toString();
        return `mobile/${domain}/context/${encodeURIComponent(targetId)}${qs ? `?${qs}` : ''}${u.hash || ''}`;
      }
      if (route === 'task' && targetId) {
        const qs = q.toString();
        return `mobile/${domain}/task/${encodeURIComponent(targetId)}${qs ? `?${qs}` : ''}${u.hash || ''}`;
      }
      if (route === 'inbox' && targetId) {
        if (targetId === 'new') return `mobile/${domain}/inbox/new${u.search || ''}${u.hash || ''}`;
        return `mobile/${domain}/inbox/${encodeURIComponent(targetId)}${u.search || ''}${u.hash || ''}`;
      }
      if (route === 'live') return `mobile/${domain}/live${u.search || ''}${u.hash || ''}`;
      if (route === 'more') return `mobile/${domain}/more${u.search || ''}${u.hash || ''}`;
      return `mobile/${domain}/${route}${u.search || ''}${u.hash || ''}`;
    }

    // Contract: stimulir://context/{id}
    if (parts[0] === 'context') {
      const taskId = parts[1] || '';
      if (!taskId) return null;
      const q = new URLSearchParams(u.searchParams);
      const qs = q.toString();
      return `mobile/${normalizedDomain}/context/${encodeURIComponent(taskId)}${qs ? `?${qs}` : ''}${u.hash || ''}`;
    }

    // Contract: stimulir://task/{id}
    if (parts[0] === 'task') {
      const taskId = parts[1] || '';
      if (!taskId) return null;
      const qs = u.search ? u.search : '';
      return `mobile/${normalizedDomain}/task/${encodeURIComponent(taskId)}${qs}${u.hash || ''}`;
    }

    const joined = parts.filter(Boolean).join('/');
    if (!joined) return null;
    const suffix = `${joined}${u.search || ''}${u.hash || ''}`;

    // If the deep link already points at a full route, keep it.
    const first = joined.split(/[/?#]/)[0] || '';
    const passthrough = new Set(['mobile', 'ops', 'context', 'login', 'profiles', 'admin', 'auth']);
    if (passthrough.has(first)) return suffix;

    // Default: route into app-mode finance shell.
    return `mobile/finance/${suffix}`;
  } catch {
    return null;
  }
}

function isConsoleHost(url: string): boolean {
  try {
    const u = new URL(url);
    const consoleUrl = new URL(getConsoleUrl());
    return u.host === consoleUrl.host;
  } catch {
    return false;
  }
}

function isSafeWebViewUrl(url: string, baseUrl: string): boolean {
  if (!url) return false;
  if (url.startsWith('about:')) return true;
  if (url.startsWith('data:')) return true;
  if (url.startsWith('blob:')) return true;
  if (url.startsWith('file:')) return false;

  // Route native deep links through the OS.
  if (url.startsWith('stimulir://')) return false;

  try {
    const u = new URL(url);
    const base = new URL(baseUrl);
    return u.host === base.host;
  } catch {
    return false;
  }
}

function resolveInAppNavigationUrl(url: string, baseUrl: string): string | null {
  const next = String(url || '').trim();
  if (!next) return null;

  if (next.startsWith('stimulir://')) {
    const mapped = mapDeepLinkToConsolePath(next);
    return mapped ? safeJoinUrl(baseUrl, mapped) : null;
  }

  const lower = next.toLowerCase();
  if (lower.startsWith('http://') || lower.startsWith('https://')) return next;
  if (lower.startsWith('about:') || lower.startsWith('data:') || lower.startsWith('blob:')) return next;
  return null;
}

type WebAppRoute = RouteProp<RootStackParamList, 'WebApp'>;

export function WebAppScreen() {
  const route = useRoute<WebAppRoute>();
  const { session, signOut } = useAuth();
  const webRef = useRef<WebView>(null);
  const baseUrl = useMemo(() => getConsoleUrl(), []);
  const requestedUrl = String(route.params?.url || '').trim();
  const [ready, setReady] = useState(false);

  const [currentUrl, setCurrentUrl] = useState<string>(() => {
    const inApp = resolveInAppNavigationUrl(requestedUrl, baseUrl);
    return inApp || safeJoinUrl(baseUrl, 'mobile/finance');
  });

  const pendingMessagesRef = useRef<string[]>([]);

  const flushMessages = useCallback(() => {
    const msgs = pendingMessagesRef.current;
    if (!msgs.length) return;
    pendingMessagesRef.current = [];
    for (const m of msgs) {
      webRef.current?.postMessage(m);
    }
  }, []);

  const [menuOpen, setMenuOpen] = useState(false);
  const [lockEnabled, setLockEnabled] = useState(false);
  const [locked, setLocked] = useState(false);
  const tapCountRef = useRef(0);
  const tapTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    AsyncStorage.getItem('stimulir:app_lock_enabled')
      .then((v) => setLockEnabled(v === '1'))
      .catch(() => undefined);
  }, []);

  const setLockEnabledPersisted = useCallback(async (next: boolean) => {
    setLockEnabled(next);
    try {
      await AsyncStorage.setItem('stimulir:app_lock_enabled', next ? '1' : '0');
    } catch {
      // ignore
    }
  }, []);

  const unlock = useCallback(async () => {
    const hasHardware = await LocalAuthentication.hasHardwareAsync();
    const enrolled = await LocalAuthentication.isEnrolledAsync();
    if (!hasHardware || !enrolled) {
      // If biometrics aren't available, don't block the user.
      setLocked(false);
      return;
    }

    const res = await LocalAuthentication.authenticateAsync({
      promptMessage: 'Unlock Stimulir Console',
      cancelLabel: 'Cancel',
      fallbackLabel: 'Use Passcode',
    });
    if (res.success) setLocked(false);
  }, []);

  useEffect(() => {
    if (!lockEnabled) return;

    const sub = AppState.addEventListener('change', (state) => {
      if (state === 'active') {
        setLocked(true);
      }
    });
    return () => sub.remove();
  }, [lockEnabled]);

  useEffect(() => {
    if (!lockEnabled) return;
    if (!locked) return;
    void unlock();
  }, [lockEnabled, locked, unlock]);

  useEffect(() => {
    // Deep links: stimulir://...
    const apply = (incoming: string | null | undefined) => {
      if (!incoming) return;
      // Auth callbacks are handled by AuthProvider (native) and should not
      // trigger WebView navigation.
      if (incoming.startsWith('stimulir://auth/callback')) return;
      const mapped = mapDeepLinkToConsolePath(incoming);
      if (!mapped) return;
      setCurrentUrl(safeJoinUrl(baseUrl, mapped));
    };

    void Linking.getInitialURL().then(apply);

    const sub = Linking.addEventListener('url', ({ url }) => apply(url));
    return () => sub.remove();
  }, [baseUrl]);

  useEffect(() => {
    if (!requestedUrl) return;
    const inApp = resolveInAppNavigationUrl(requestedUrl, baseUrl);
    if (inApp) setCurrentUrl(inApp);
  }, [requestedUrl, baseUrl]);

  const injectedJavaScriptBeforeContentLoaded = useMemo(() => {
    // Keep this tiny: just a flag the web app can use to adjust behavior.
    // (e.g. disable links to latest-mac.yml, enforce mobile-only layout, etc.)
    return `(() => {
      try {
        window.__STIMULIR_NATIVE__ = true;
        window.__STIMULIR_PLATFORM__ = ${JSON.stringify(Platform.OS)};

        // Ensure consistent viewport sizing + prevent iOS text autoscaling.
        // This avoids "zoomed" layouts in WKWebView on some devices.
        var meta = document.querySelector('meta[name=viewport]');
        // Disable pinch/double-tap zoom for the hybrid app shell.
        // (We still keep inputs at >=16px to avoid iOS focus-zoom.)
        var content = 'width=device-width, initial-scale=1, minimum-scale=1, maximum-scale=1, user-scalable=no, viewport-fit=cover';
        if (!meta) {
          meta = document.createElement('meta');
          meta.setAttribute('name', 'viewport');
          document.head.appendChild(meta);
        }
        meta.setAttribute('content', content);

        var style = document.createElement('style');
        style.innerHTML = [
          'html{-webkit-text-size-adjust:100%}',
          // Reduce double-tap zoom likelihood; iOS still needs JS handlers below.
          'html,body{touch-action:manipulation}',
        ].join('');
        document.head.appendChild(style);

        // WKWebView/Safari: prevent gesture-based zoom.
        // These events are non-standard but present on iOS.
        var prevent = function (e) {
          try { e.preventDefault(); } catch (_) {}
        };
        document.addEventListener('gesturestart', prevent, { passive: false });
        document.addEventListener('gesturechange', prevent, { passive: false });
        document.addEventListener('gestureend', prevent, { passive: false });

        // Prevent double-tap to zoom.
        var lastTouchEnd = 0;
        document.addEventListener('touchend', function (e) {
          var now = Date.now();
          if (now - lastTouchEnd <= 300) {
            prevent(e);
          }
          lastTouchEnd = now;
        }, { passive: false });

        // Best-effort: if something mutated the viewport after load, re-apply.
        window.addEventListener('load', function () {
          try {
            var m = document.querySelector('meta[name=viewport]');
            if (m) m.setAttribute('content', content);
          } catch (_) {}
        });
      } catch (e) {}
    })(); true;`;
  }, []);

  // Inject native session into the web app (so the responsive UI is logged in).
  useEffect(() => {
    const access = session?.access_token || '';
    const refresh = session?.refresh_token || '';
    if (!access || !refresh) return;

    const msg = JSON.stringify({
      type: 'native:set-session',
      access_token: access,
      refresh_token: refresh,
    });

    if (!ready) {
      pendingMessagesRef.current.push(msg);
      return;
    }

    webRef.current?.postMessage(msg);
  }, [ready, session?.access_token, session?.refresh_token]);

  const openHiddenMenuTap = useCallback(() => {
    tapCountRef.current += 1;
    if (tapTimerRef.current) clearTimeout(tapTimerRef.current);
    tapTimerRef.current = setTimeout(() => {
      tapCountRef.current = 0;
    }, 800);

    if (tapCountRef.current >= 5) {
      tapCountRef.current = 0;
      setMenuOpen(true);
    }
  }, []);

  const handleMessage = useCallback((evt: WebViewMessageEvent) => {
    const raw = evt.nativeEvent.data;
    let msg: WebInboundMessage | null = null;
    try {
      msg = JSON.parse(raw);
    } catch {
      return;
    }
    if (!msg || typeof (msg as any).type !== 'string') return;

    if (msg.type === 'open-url' && typeof msg.url === 'string') {
      const next = String(msg.url || '');
      if (!next) return;
      const inApp = resolveInAppNavigationUrl(next, baseUrl);
      if (!inApp) return;
      setCurrentUrl(inApp);
      return;
    }
    if (msg.type === 'log' && typeof msg.message === 'string') {
      // eslint-disable-next-line no-console
      console.log(`[web] ${msg.level || 'info'}: ${msg.message}`);
    }
  }, [baseUrl]);

  return (
    <SafeAreaView style={styles.safe}>
      <View style={styles.container}>
        <WebView
          ref={webRef}
          source={{ uri: currentUrl }}
          automaticallyAdjustContentInsets={false}
          contentInsetAdjustmentBehavior="never"
          onNavigationStateChange={(nav) => {
            const next = String((nav as any)?.url || '');
            // Track current page for the native menu/share sheet.
            if (next && (next.startsWith('http://') || next.startsWith('https://') || isConsoleHost(next))) {
              setCurrentUrl(next);
            }
          }}
          onShouldStartLoadWithRequest={(req) => {
            const nextUrl = String(req?.url || '');

            // Keep first-party console URLs in-app.
            if (isSafeWebViewUrl(nextUrl, baseUrl)) return true;

            if (nextUrl.startsWith('stimulir://')) {
              const mapped = mapDeepLinkToConsolePath(nextUrl);
              if (mapped) {
                setCurrentUrl(safeJoinUrl(baseUrl, mapped));
              }
              return false;
            }

            const lower = nextUrl.toLowerCase();
            if (lower.startsWith('http://') || lower.startsWith('https://')) {
              return true;
            }
            return false;
          }}
          onLoadEnd={() => {
            setReady(true);
            flushMessages();
          }}
          onMessage={handleMessage}
          injectedJavaScriptBeforeContentLoaded={injectedJavaScriptBeforeContentLoaded}
          sharedCookiesEnabled
          thirdPartyCookiesEnabled
          javaScriptEnabled
          domStorageEnabled
          allowsBackForwardNavigationGestures
          scalesPageToFit={false}
          setSupportMultipleWindows={false}
        />

        {!ready ? (
          <View pointerEvents="none" style={styles.loadingOverlay}>
            <ActivityIndicator color={colors.primary} />
          </View>
        ) : null}

        {/* Hidden hot-corner: tap 5x quickly to open native menu */}
        <Pressable
          onPress={openHiddenMenuTap}
          style={styles.hotCorner}
          accessibilityLabel="Open native menu"
          accessibilityHint="Tap five times to open"
        />

        <Modal visible={menuOpen} transparent animationType="fade" onRequestClose={() => setMenuOpen(false)}>
          <Pressable style={styles.modalBackdrop} onPress={() => setMenuOpen(false)}>
            <View style={styles.menuCard}>
              <Text style={styles.menuTitle}>Stimulir Console</Text>
              <Text style={styles.menuUrl} selectable>
                {currentUrl}
              </Text>

              <Pressable
                onPress={async () => {
                  await Share.share({ message: currentUrl, url: currentUrl });
                }}
                style={styles.menuItem}
              >
                <Text style={styles.menuItemText}>Share current page</Text>
              </Pressable>

              <Pressable
                onPress={async () => {
                  const next = !lockEnabled;
                  await setLockEnabledPersisted(next);
                  if (next) setLocked(true);
                }}
                style={styles.menuItem}
              >
                <Text style={styles.menuItemText}>{lockEnabled ? 'Disable' : 'Enable'} FaceID/TouchID lock</Text>
              </Pressable>

              <Pressable
                onPress={() => {
                  // Logout natively, then clear web session best-effort.
                  void (async () => {
                    await signOut();
                    webRef.current?.injectJavaScript(
                      "(() => { try { localStorage.clear(); sessionStorage.clear(); } catch (e) {} window.location.href = '/login'; })(); true;"
                    );
                    setMenuOpen(false);
                  })();
                }}
                style={styles.menuItem}
              >
                <Text style={styles.menuItemText}>Log out (clear web session)</Text>
              </Pressable>

              <Pressable onPress={() => setMenuOpen(false)} style={[styles.menuItem, styles.menuCloseItem]}>
                <Text style={[styles.menuItemText, styles.menuCloseText]}>Close</Text>
              </Pressable>
            </View>
          </Pressable>
        </Modal>

        {locked ? (
          <View style={styles.lockOverlay}>
            <View style={styles.lockCard}>
              <Text style={styles.lockTitle}>Locked</Text>
              <Text style={styles.lockBody}>Authenticate to continue.</Text>
              <Pressable onPress={() => void unlock()} style={styles.lockButton}>
                <Text style={styles.lockButtonText}>Unlock</Text>
              </Pressable>
            </View>
          </View>
        ) : null}
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: {
    flex: 1,
    backgroundColor: colors.background,
  },
  container: {
    flex: 1,
  },
  loadingOverlay: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: 'rgba(251, 250, 248, 0.75)',
  },
  hotCorner: {
    position: 'absolute',
    top: 0,
    left: 0,
    width: 36,
    height: 36,
    opacity: 0.01,
  },
  modalBackdrop: {
    flex: 1,
    backgroundColor: 'rgba(0,0,0,0.35)',
    padding: 16,
    justifyContent: 'flex-end',
  },
  menuCard: {
    backgroundColor: colors.card,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    overflow: 'hidden',
  },
  menuTitle: {
    paddingHorizontal: 14,
    paddingTop: 12,
    paddingBottom: 10,
    fontSize: 14,
    fontWeight: '700',
    color: colors.foreground,
  },
  menuUrl: {
    paddingHorizontal: 14,
    paddingBottom: 10,
    fontSize: 12,
    color: 'rgba(15, 23, 42, 0.60)',
  },
  menuItem: {
    paddingHorizontal: 14,
    paddingVertical: 12,
    borderTopWidth: 1,
    borderTopColor: 'rgba(15, 23, 42, 0.06)',
  },
  menuItemText: {
    fontSize: 14,
    color: colors.foreground,
  },
  menuCloseItem: {
    backgroundColor: colors.secondary,
  },
  menuCloseText: {
    fontWeight: '700',
  },
  lockOverlay: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: 'rgba(251, 250, 248, 0.94)',
    alignItems: 'center',
    justifyContent: 'center',
    padding: 20,
  },
  lockCard: {
    width: '100%',
    maxWidth: 420,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    padding: 16,
  },
  lockTitle: {
    fontSize: 16,
    fontWeight: '800',
    color: colors.foreground,
  },
  lockBody: {
    marginTop: 6,
    fontSize: 13,
    color: colors.mutedForeground,
  },
  lockButton: {
    marginTop: 12,
    borderRadius: radii.md,
    paddingVertical: 12,
    alignItems: 'center',
    backgroundColor: colors.primary,
  },
  lockButtonText: {
    fontSize: 14,
    fontWeight: '800',
    color: colors.primaryForeground,
  },
});
