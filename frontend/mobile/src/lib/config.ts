import Constants from 'expo-constants';

function normalizeEnv(value: unknown): string {
  const s = String(value ?? '').trim();
  if (!s) return '';
  // Defensively strip wrapping quotes (common in copied env values).
  const unwrapped = s.replace(/^['"]/, '').replace(/['"]$/, '').trim();
  // Avoid accidental newlines in long JWT-ish keys.
  // Do NOT collapse spaces for URLs; just strip control whitespace.
  return unwrapped.replace(/[\r\n\t]/g, '');
}

export const API_URL = normalizeEnv(process.env.EXPO_PUBLIC_API_URL)
  || normalizeEnv((Constants.expoConfig?.extra as any)?.apiUrl)
  || 'https://api.stimulir.com';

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
