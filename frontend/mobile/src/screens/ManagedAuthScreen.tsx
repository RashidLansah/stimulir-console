import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator,
  SafeAreaView,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';
import { useNavigation, useRoute } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import type { RouteProp } from '@react-navigation/native';
import Constants from 'expo-constants';
import { WebView, type WebViewMessageEvent } from 'react-native-webview';

import { Icon } from '../components/mobile/Icon';
import { completeBrowserContextTakeover } from '../lib/api';
import { useAuth } from '../state/auth';
import { colors, radii, spacing, typography } from '../lib/theme';
import type { RootStackParamList } from '../navigation/types';

type Nav = NativeStackNavigationProp<RootStackParamList>;
type R = RouteProp<RootStackParamList, 'ManagedAuth'>;
type WebInboundMessage =
  | { type: 'managed-auth:iframe-src'; src?: string }
  | { type: 'open-url'; url: string }
  | { type: 'stimulir_managed_auth'; action?: string };

function getConsoleUrl(): string {
  const extra = (Constants.expoConfig?.extra || {}) as Record<string, unknown>;
  const raw = typeof extra.consoleUrl === 'string' ? extra.consoleUrl : '';
  return raw.trim() || 'https://console.stimulir.com';
}

function isRelativeUrl(value: string): boolean {
  const next = String(value || '').trim();
  if (!next) return false;
  return next.startsWith('/') || next.startsWith('./') || next.startsWith('../');
}

function isAllowedUrl(value: string): boolean {
  const next = String(value || '').trim().toLowerCase();
  if (!next) return false;
  return (
    next.startsWith('http://') ||
    next.startsWith('https://') ||
    next.startsWith('about:') ||
    next.startsWith('data:') ||
    next.startsWith('blob:')
  );
}

function extractUrlParam(url: URL): string {
  const keys = ['viewer_url', 'viewerUrl', 'url', 'target', 'src'];
  for (const key of keys) {
    const value = String(url.searchParams.get(key) || '').trim();
    if (value) return value;
  }
  return '';
}

function tryParseManagedAuthDeepLink(raw: string): string | null {
  try {
    const parsed = new URL(raw);
    if (parsed.protocol !== 'stimulir:') return null;
    const host = String(parsed.host || '').trim();
    if (host !== 'managed-auth' && host !== 'webapp') return null;
    const target = String(parsed.searchParams.get('url') || '').trim();
    return target || null;
  } catch {
    return null;
  }
}

function resolveUrl(baseUrl: string, rawUrl: string): string {
  const raw = String(rawUrl || '').trim();
  if (!raw) return '';
  if (isAllowedUrl(raw)) return raw;
  if (isRelativeUrl(raw)) {
    try {
      return new URL(raw, baseUrl).toString();
    } catch {
      return '';
    }
  }
  return '';
}

function unwrapManagedAuthUrl(rawUrl: string): string {
  const consoleBase = getConsoleUrl();
  const seen = new Set<string>();
  let current = String(rawUrl || '').trim();

  for (let i = 0; i < 4; i += 1) {
    if (!current) return '';
    if (seen.has(current)) break;
    seen.add(current);

    const deepLinkTarget = tryParseManagedAuthDeepLink(current);
    if (deepLinkTarget) {
      current = deepLinkTarget;
      continue;
    }

    // Some server deep links pass route paths rather than full URLs.
    if (isRelativeUrl(current)) {
      const resolved = resolveUrl(consoleBase, current);
      current = resolved || current;
    }

    if (!isAllowedUrl(current)) break;

    try {
      const parsed = new URL(current);
      const nested = extractUrlParam(parsed);
      if (!nested) break;

      // If nested is relative, resolve against current URL.
      const resolvedNested = resolveUrl(parsed.toString(), nested);
      if (resolvedNested) {
        current = resolvedNested;
        continue;
      }
      if (isAllowedUrl(nested)) {
        current = nested;
        continue;
      }
      break;
    } catch {
      break;
    }
  }

  return resolveUrl(consoleBase, current);
}

function withManagedAuthEmbed(rawUrl: string): string {
  const next = String(rawUrl || '').trim();
  if (!next) return '';
  try {
    const parsed = new URL(next);
    const path = String(parsed.pathname || '');
    if (!path.startsWith('/sessions/')) return next;
    if (!parsed.searchParams.has('embed')) {
      parsed.searchParams.set('embed', '1');
    }
    if (!parsed.searchParams.has('mobile')) {
      parsed.searchParams.set('mobile', '1');
    }
    return parsed.toString();
  } catch {
    return next;
  }
}

export function ManagedAuthScreen() {
  const navigation = useNavigation<Nav>();
  const route = useRoute<R>();
  const { session } = useAuth();
  const webRef = useRef<WebView>(null);
  const pendingMessagesRef = useRef<string[]>([]);
  const currentUrlRef = useRef('');
  const iframeUnwrappedRef = useRef(false);
  const resumeInFlightRef = useRef(false);
  const [ready, setReady] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [resumeLoading, setResumeLoading] = useState(false);
  const [resumeError, setResumeError] = useState<string | null>(null);

  const requestedUrl = useMemo(() => String(route.params?.url || '').trim(), [route.params?.url]);
  const requestId = useMemo(() => String(route.params?.requestId || '').trim(), [route.params?.requestId]);
  const pageTitle = useMemo(() => String(route.params?.title || 'Managed Auth').trim(), [route.params?.title]);
  const resolvedRequestedUrl = useMemo(() => {
    const unwrapped = unwrapManagedAuthUrl(requestedUrl);
    return withManagedAuthEmbed(unwrapped);
  }, [requestedUrl]);
  const [targetUrl, setTargetUrl] = useState<string>(resolvedRequestedUrl);
  const usesHostedManagedAuthPage = useMemo(() => {
    try {
      return new URL(targetUrl).pathname.startsWith('/sessions/');
    } catch {
      return false;
    }
  }, [targetUrl]);

  useEffect(() => {
    setReady(false);
    setLoadError(null);
    iframeUnwrappedRef.current = false;
    setTargetUrl(resolvedRequestedUrl);
  }, [resolvedRequestedUrl]);

  useEffect(() => {
    currentUrlRef.current = targetUrl;
  }, [targetUrl]);

  const flushMessages = useCallback(() => {
    const queued = pendingMessagesRef.current;
    if (!queued.length) return;
    pendingMessagesRef.current = [];
    for (const payload of queued) {
      webRef.current?.postMessage(payload);
    }
  }, []);

  useEffect(() => {
    const accessToken = String(session?.access_token || '').trim();
    const refreshToken = String(session?.refresh_token || '').trim();
    if (!accessToken || !refreshToken) return;

    const msg = JSON.stringify({
      type: 'native:set-session',
      access_token: accessToken,
      refresh_token: refreshToken,
    });

    if (!ready) {
      pendingMessagesRef.current.push(msg);
      return;
    }
    webRef.current?.postMessage(msg);
  }, [ready, session?.access_token, session?.refresh_token]);

  const resumeAutomationAndClose = useCallback(
    async (source: 'manual' | 'snapshot_event') => {
      if (!requestId) {
        navigation.goBack();
        return;
      }
      if (resumeInFlightRef.current) return;
      resumeInFlightRef.current = true;
      setResumeLoading(true);
      setResumeError(null);
      try {
        await completeBrowserContextTakeover(requestId, {});
        navigation.goBack();
      } catch (error) {
        const message =
          error && typeof error === 'object' && 'message' in error
            ? String((error as any).message)
            : 'Unable to resume automation from managed auth.';
        setResumeError(
          source === 'snapshot_event'
            ? `Snapshot captured, but resume failed: ${message}`
            : message
        );
      } finally {
        resumeInFlightRef.current = false;
        setResumeLoading(false);
      }
    },
    [navigation, requestId]
  );

  const handleWebMessage = useCallback((event: WebViewMessageEvent) => {
    const raw = event.nativeEvent.data;
    if (!raw) return;

    let msg: WebInboundMessage | null = null;
    try {
      msg = JSON.parse(raw) as WebInboundMessage;
    } catch {
      return;
    }
    if (!msg || typeof (msg as any).type !== 'string') return;

    if (msg.type === 'managed-auth:iframe-src') {
      if (usesHostedManagedAuthPage) return;
      const innerSrc = String(msg.src || '').trim();
      if (!innerSrc) return;
      const next = withManagedAuthEmbed(unwrapManagedAuthUrl(innerSrc));
      const current = currentUrlRef.current;
      if (!next || next === current || iframeUnwrappedRef.current) return;

      // If the wrapper resolved an inner viewer iframe, open it directly.
      iframeUnwrappedRef.current = true;
      setReady(false);
      setLoadError(null);
      setTargetUrl(next);
      return;
    }

    if (msg.type === 'open-url' && typeof msg.url === 'string') {
      const next = withManagedAuthEmbed(unwrapManagedAuthUrl(msg.url));
      if (!next) return;
      if (next === currentUrlRef.current) return;
      setReady(false);
      setLoadError(null);
      setTargetUrl(next);
      return;
    }

    if (msg.type === 'stimulir_managed_auth' && msg.action === 'snapshot_complete') {
      void resumeAutomationAndClose('snapshot_event');
    }
  }, [resumeAutomationAndClose, usesHostedManagedAuthPage]);

  const showNativeResumeButton = Boolean(requestId && !usesHostedManagedAuthPage);

  const injectedJavaScriptBeforeContentLoaded = useMemo(() => {
    return `(() => {
      try {
        window.__STIMULIR_NATIVE__ = true;
        var meta = document.querySelector('meta[name=viewport]');
        var content = 'width=device-width, initial-scale=1, minimum-scale=1, maximum-scale=1, user-scalable=no, viewport-fit=cover';
        if (!meta) {
          meta = document.createElement('meta');
          meta.setAttribute('name', 'viewport');
          document.head.appendChild(meta);
        }
        meta.setAttribute('content', content);

        function post(payload) {
          try {
            if (window.ReactNativeWebView && window.ReactNativeWebView.postMessage) {
              window.ReactNativeWebView.postMessage(JSON.stringify(payload));
            }
          } catch (_e) {}
        }

        // Bridge page-level postMessage events (e.g. snapshot_complete) to React Native.
        window.addEventListener('message', function (event) {
          try {
            if (!event || typeof event.data === 'undefined') return;
            post(event.data);
          } catch (_e) {}
        });

        function sendIframeSrc() {
          try {
            var iframe = document.querySelector('iframe[src]');
            if (!iframe) return;
            var src = iframe.getAttribute('src') || '';
            if (!src) return;
            try { src = new URL(src, window.location.href).toString(); } catch (_e) {}
            post({ type: 'managed-auth:iframe-src', src: src });
          } catch (_e) {}
        }

        sendIframeSrc();
        window.setTimeout(sendIframeSrc, 400);
        window.setTimeout(sendIframeSrc, 1200);
        window.setTimeout(sendIframeSrc, 2200);

        var obs = new MutationObserver(function () { sendIframeSrc(); });
        var root = document.documentElement || document.body;
        if (root) {
          obs.observe(root, { childList: true, subtree: true });
        }
        window.addEventListener('load', sendIframeSrc);
      } catch (_e) {}
    })(); true;`;
  }, []);

  return (
    <SafeAreaView style={styles.safe}>
      <View style={styles.header}>
        <TouchableOpacity style={styles.backBtn} onPress={() => navigation.goBack()}>
          <Icon name="arrow-left" size={16} color={colors.foreground} />
          <Text style={styles.backText}>Back</Text>
        </TouchableOpacity>
        <Text style={styles.title} numberOfLines={1}>
          {pageTitle}
        </Text>
        <View style={styles.headerActions}>
          <TouchableOpacity style={styles.headerActionBtn} onPress={() => webRef.current?.reload()}>
            <Text style={styles.headerActionText}>Reload</Text>
          </TouchableOpacity>
          {showNativeResumeButton ? (
            <TouchableOpacity
              style={[styles.headerActionBtn, styles.headerActionPrimary, resumeLoading && styles.headerActionDisabled]}
              onPress={() => void resumeAutomationAndClose('manual')}
              disabled={resumeLoading}
            >
              <Text style={[styles.headerActionText, styles.headerActionPrimaryText]}>
                {resumeLoading ? 'Resuming…' : 'Snapshot + Resume'}
              </Text>
            </TouchableOpacity>
          ) : null}
        </View>
      </View>

      {usesHostedManagedAuthPage ? null : (
        <View style={styles.noticeBar}>
          <Text style={styles.noticeText}>
            Complete login in the embedded browser, then tap Snapshot + Resume above.
          </Text>
        </View>
      )}

      {!targetUrl ? (
        <View style={styles.center}>
          <Text style={styles.errorText}>Managed auth URL is missing.</Text>
        </View>
      ) : (
        <View style={styles.webWrap}>
          <WebView
            ref={webRef}
            source={{ uri: targetUrl }}
            automaticallyAdjustContentInsets={false}
            contentInsetAdjustmentBehavior="never"
            sharedCookiesEnabled
            thirdPartyCookiesEnabled
            javaScriptEnabled
            domStorageEnabled
            allowsBackForwardNavigationGestures
            onMessage={handleWebMessage}
            onLoadEnd={() => {
              setReady(true);
              flushMessages();
            }}
            onShouldStartLoadWithRequest={(req) => {
              const next = String(req?.url || '').trim();
              if (!next) return false;
              if (!isAllowedUrl(next)) return false;
              return true;
            }}
            injectedJavaScriptBeforeContentLoaded={injectedJavaScriptBeforeContentLoaded}
            scalesPageToFit={false}
            setSupportMultipleWindows={false}
            onError={(event) => {
              setLoadError(event.nativeEvent.description || 'Failed to load managed auth page.');
            }}
          />

          {!ready && !loadError ? (
            <View style={styles.loadingOverlay}>
              <ActivityIndicator color={colors.primary} />
            </View>
          ) : null}

          {resumeLoading ? (
            <View style={styles.loadingOverlay}>
              <ActivityIndicator color={colors.primary} />
              <Text style={styles.loadingText}>Resuming automation…</Text>
            </View>
          ) : null}

          {loadError ? (
            <View style={styles.errorOverlay}>
              <Text style={styles.errorText}>{loadError}</Text>
            </View>
          ) : null}

          {resumeError ? (
            <View style={styles.errorOverlay}>
              <Text style={styles.errorText}>{resumeError}</Text>
            </View>
          ) : null}
        </View>
      )}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  header: {
    minHeight: 56,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    backgroundColor: colors.card,
    flexDirection: 'row',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: spacing.sm,
  },
  backBtn: {
    minWidth: 82,
    height: 36,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.xs,
  },
  backText: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontWeight: '600',
  },
  title: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontWeight: '700',
    flex: 1,
    minWidth: 140,
    textAlign: 'center',
  },
  headerActions: {
    flexDirection: 'row',
    justifyContent: 'flex-end',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: spacing.xs,
  },
  headerActionBtn: {
    height: 32,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  headerActionPrimary: {
    backgroundColor: colors.successSoft,
    borderColor: colors.successBorder,
  },
  headerActionDisabled: {
    opacity: 0.6,
  },
  headerActionText: {
    ...typography.body,
    color: colors.foreground,
    fontWeight: '600',
    fontSize: 12,
  },
  headerActionPrimaryText: {
    color: colors.success,
  },
  noticeBar: {
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    backgroundColor: colors.secondary,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.xs,
  },
  noticeText: {
    ...typography.caption,
    color: colors.mutedForeground,
  },
  webWrap: { flex: 1, backgroundColor: colors.card },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center', paddingHorizontal: spacing.md },
  loadingOverlay: {
    position: 'absolute',
    left: 0,
    right: 0,
    top: 0,
    bottom: 0,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: 'rgba(250,250,250,0.65)',
  },
  loadingText: {
    ...typography.caption,
    color: colors.foreground,
    marginTop: spacing.xs,
    fontWeight: '600',
  },
  errorOverlay: {
    position: 'absolute',
    left: spacing.md,
    right: spacing.md,
    bottom: spacing.md,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.rejectBorder,
    backgroundColor: colors.rejectSoft,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.sm,
  },
  errorText: {
    ...typography.body,
    color: colors.destructive,
    textAlign: 'center',
  },
});
