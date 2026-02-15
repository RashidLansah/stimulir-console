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
import Constants from 'expo-constants';
import { WebView, type WebViewMessageEvent } from 'react-native-webview';
import AsyncStorage from '@react-native-async-storage/async-storage';
import * as LocalAuthentication from 'expo-local-authentication';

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
    // Example: stimulir://context/123 -> host=context, pathname=/123
    const host = (u.host || '').replace(/^\/+/, '');
    const path = (u.pathname || '').replace(/^\/+/, '');
    const joined = [host, path].filter(Boolean).join('/');
    const suffix = `${joined}${u.search || ''}${u.hash || ''}`;

    if (!suffix) return null;

    // If the deep link already points at a full route, keep it.
    const first = suffix.split(/[/?#]/)[0] || '';
    const passthrough = new Set(['mobile', 'ops', 'context', 'login', 'profiles', 'admin', 'auth']);
    if (passthrough.has(first)) return suffix;

    // Default: route into app-mode finance shell.
    // You can expand this to remember last-used opsDomain later.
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

export function WebAppScreen() {
  const webRef = useRef<WebView>(null);
  const baseUrl = useMemo(() => getConsoleUrl(), []);
  const [ready, setReady] = useState(false);

  const [currentUrl, setCurrentUrl] = useState<string>(() => safeJoinUrl(baseUrl, 'mobile/finance'));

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
      const mapped = mapDeepLinkToConsolePath(incoming);
      if (!mapped) return;
      setCurrentUrl(safeJoinUrl(baseUrl, mapped));
    };

    void Linking.getInitialURL().then(apply);

    const sub = Linking.addEventListener('url', ({ url }) => apply(url));
    return () => sub.remove();
  }, [baseUrl]);

  const injectedJavaScriptBeforeContentLoaded = useMemo(() => {
    // Keep this tiny: just a flag the web app can use to adjust behavior.
    // (e.g. disable links to latest-mac.yml, enforce mobile-only layout, etc.)
    return `(() => {
      try {
        window.__STIMULIR_NATIVE__ = true;
        window.__STIMULIR_PLATFORM__ = ${JSON.stringify(Platform.OS)};
      } catch (e) {}
    })(); true;`;
  }, []);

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
      Linking.openURL(msg.url).catch(() => undefined);
      return;
    }
    if (msg.type === 'log' && typeof msg.message === 'string') {
      // eslint-disable-next-line no-console
      console.log(`[web] ${msg.level || 'info'}: ${msg.message}`);
    }
  }, []);

  return (
    <SafeAreaView style={styles.safe}>
      <View style={styles.container}>
        <WebView
          ref={webRef}
          source={{ uri: currentUrl }}
          onLoadEnd={() => setReady(true)}
          onMessage={handleMessage}
          injectedJavaScriptBeforeContentLoaded={injectedJavaScriptBeforeContentLoaded}
          sharedCookiesEnabled
          thirdPartyCookiesEnabled
          javaScriptEnabled
          domStorageEnabled
          allowsBackForwardNavigationGestures
          setSupportMultipleWindows={false}
          onShouldStartLoadWithRequest={(req) => {
            // Keep navigation inside the console, kick everything else to Safari.
            // This prevents WebView from becoming a full browser.
            if (!req?.url) return true;
            if (isConsoleHost(req.url)) return true;
            Linking.openURL(req.url).catch(() => undefined);
            return false;
          }}
        />

        {!ready ? (
          <View pointerEvents="none" style={styles.loadingOverlay}>
            <ActivityIndicator />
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
                  await Linking.openURL(currentUrl);
                }}
                style={styles.menuItem}
              >
                <Text style={styles.menuItemText}>Open in Safari</Text>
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
                  // Best-effort web logout: clear storage and send to login.
                  webRef.current?.injectJavaScript(
                    "(() => { try { localStorage.clear(); sessionStorage.clear(); } catch (e) {} window.location.href = '/login'; })(); true;"
                  );
                  setMenuOpen(false);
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
    backgroundColor: '#ffffff',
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
    backgroundColor: 'rgba(255,255,255,0.6)',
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
    backgroundColor: '#ffffff',
    borderRadius: 16,
    borderWidth: 1,
    borderColor: 'rgba(15,23,42,0.10)',
    overflow: 'hidden',
  },
  menuTitle: {
    paddingHorizontal: 14,
    paddingTop: 12,
    paddingBottom: 10,
    fontSize: 14,
    fontWeight: '700',
    color: '#0f172a',
  },
  menuItem: {
    paddingHorizontal: 14,
    paddingVertical: 12,
    borderTopWidth: 1,
    borderTopColor: 'rgba(15,23,42,0.06)',
  },
  menuItemText: {
    fontSize: 14,
    color: '#0f172a',
  },
  menuCloseItem: {
    backgroundColor: 'rgba(15,23,42,0.04)',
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
    backgroundColor: 'rgba(255,255,255,0.92)',
    alignItems: 'center',
    justifyContent: 'center',
    padding: 20,
  },
  lockCard: {
    width: '100%',
    maxWidth: 420,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: 'rgba(15,23,42,0.10)',
    backgroundColor: '#ffffff',
    padding: 16,
  },
  lockTitle: {
    fontSize: 16,
    fontWeight: '800',
    color: '#0f172a',
  },
  lockBody: {
    marginTop: 6,
    fontSize: 13,
    color: '#475569',
  },
  lockButton: {
    marginTop: 12,
    borderRadius: 12,
    paddingVertical: 12,
    alignItems: 'center',
    backgroundColor: '#0f172a',
  },
  lockButtonText: {
    fontSize: 14,
    fontWeight: '800',
    color: '#ffffff',
  },
});
