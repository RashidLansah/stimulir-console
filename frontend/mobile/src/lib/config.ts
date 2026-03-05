import Constants from 'expo-constants';
import * as Device from 'expo-device';

function normalizeEnv(value: unknown): string {
  const s = String(value ?? '').trim();
  if (!s) return '';
  // Defensively strip wrapping quotes (common in copied env values).
  const unwrapped = s.replace(/^['"]/, '').replace(/['"]$/, '').trim();
  // Avoid accidental newlines in long JWT-ish keys.
  // Do NOT collapse spaces for URLs; just strip control whitespace.
  return unwrapped.replace(/[\r\n\t]/g, '');
}

const CONFIGURED_API_URL = normalizeEnv(process.env.EXPO_PUBLIC_API_URL)
  || normalizeEnv((Constants.expoConfig?.extra as any)?.apiUrl)
  || 'https://api.stimulir.com';

function isLoopbackApiUrl(url: string): boolean {
  const lower = url.trim().toLowerCase();
  return (
    lower.includes('://localhost') ||
    lower.includes('://127.0.0.1') ||
    lower.includes('://0.0.0.0')
  );
}

const LIVE_API_URL = normalizeEnv((Constants.expoConfig?.extra as any)?.apiUrl) || 'https://api.stimulir.com';
const isDevRuntime = typeof __DEV__ !== 'undefined' && __DEV__;

export const RESOLVED_API_URL = (() => {
  // Localhost URLs are fine on simulator in dev, but never valid on physical devices.
  if (Device.isDevice && isLoopbackApiUrl(CONFIGURED_API_URL)) {
    console.warn(
      `EXPO_PUBLIC_API_URL points to loopback (${CONFIGURED_API_URL}) on a physical device; falling back to ${LIVE_API_URL}.`
    );
    return LIVE_API_URL;
  }

  // Guard production/release runtime from accidentally shipping a localhost API target.
  if (!isDevRuntime && isLoopbackApiUrl(CONFIGURED_API_URL)) {
    console.warn(
      `Loopback API_URL (${CONFIGURED_API_URL}) detected in non-dev runtime; falling back to ${LIVE_API_URL}.`
    );
    return LIVE_API_URL;
  }

  return CONFIGURED_API_URL;
})();

export const API_URL = RESOLVED_API_URL;

export const SUPABASE_URL = normalizeEnv(process.env.EXPO_PUBLIC_SUPABASE_URL)
  || normalizeEnv((Constants.expoConfig?.extra as any)?.supabaseUrl)
  || '';

export const SUPABASE_ANON_KEY = normalizeEnv(process.env.EXPO_PUBLIC_SUPABASE_ANON_KEY)
  || normalizeEnv((Constants.expoConfig?.extra as any)?.supabaseAnonKey)
  || '';

export const ENABLE_PARITY_FIXTURES = (() => {
  const v = normalizeEnv(process.env.EXPO_PUBLIC_PARITY_FIXTURES)
    || normalizeEnv((Constants.expoConfig?.extra as any)?.parityFixtures);
  return v === '1' || v.toLowerCase() === 'true';
})();
