import * as WebBrowser from 'expo-web-browser';
import { Linking } from 'react-native';
import { supabase } from '../supabase';

WebBrowser.maybeCompleteAuthSession();

type ParsedCallback = {
  code?: string;
  access_token?: string;
  refresh_token?: string;
};

function parseAuthCallback(url: string): ParsedCallback {
  try {
    const u = new URL(url);
    const code = u.searchParams.get('code') || undefined;
    if (code) return { code };

    const hash = (u.hash || '').replace(/^#/, '');
    if (hash) {
      const p = new URLSearchParams(hash);
      return {
        access_token: p.get('access_token') || undefined,
        refresh_token: p.get('refresh_token') || undefined,
      };
    }

    return {};
  } catch {
    // Fallback: basic code parsing
    const m = url.match(/[?&]code=([^&#]+)/);
    if (m?.[1]) return { code: decodeURIComponent(m[1]) };
    return {};
  }
}

export function makeAuthRedirectUri(): string {
  // Use a stable custom-scheme redirect for native auth.
  // NOTE: This value must be whitelisted in Supabase Auth -> URL Configuration.
  return 'stimulir://auth/callback';
}

export async function signInWithGoogleNative(): Promise<void> {
  const redirectTo = makeAuthRedirectUri();
  const { data, error } = await supabase.auth.signInWithOAuth({
    provider: 'google',
    options: {
      redirectTo,
      skipBrowserRedirect: true,
    },
  });
  if (error) throw error;
  const url = data?.url;
  if (!url) throw new Error('Missing OAuth URL');

  const res = await WebBrowser.openAuthSessionAsync(url, redirectTo, {
    // Reduce cookie/session bleed across attempts.
    // (Auth still persists in Supabase storage once exchanged.)
    preferEphemeralSession: true,
  });
  if (res.type !== 'success' || !res.url) {
    throw new Error('Sign-in cancelled');
  }

  const parsed = parseAuthCallback(res.url);
  if (parsed.code) {
    const { error: exErr } = await supabase.auth.exchangeCodeForSession(parsed.code);
    if (exErr) throw exErr;
    return;
  }

  if (parsed.access_token && parsed.refresh_token) {
    const { error: setErr } = await supabase.auth.setSession({
      access_token: parsed.access_token,
      refresh_token: parsed.refresh_token,
    });
    if (setErr) throw setErr;
    return;
  }

  throw new Error('Unexpected auth callback');
}

export async function sendMagicLink(email: string): Promise<void> {
  const redirectTo = makeAuthRedirectUri();
  const { error } = await supabase.auth.signInWithOtp({
    email,
    options: { emailRedirectTo: redirectTo },
  });
  if (error) throw error;
}

export async function handleAuthCallbackUrl(url: string): Promise<boolean> {
  if (!url.startsWith('stimulir://auth/callback')) return false;
  const parsed = parseAuthCallback(url);

  if (parsed.code) {
    const { error } = await supabase.auth.exchangeCodeForSession(parsed.code);
    if (error) throw error;
    return true;
  }

  if (parsed.access_token && parsed.refresh_token) {
    const { error } = await supabase.auth.setSession({
      access_token: parsed.access_token,
      refresh_token: parsed.refresh_token,
    });
    if (error) throw error;
    return true;
  }

  return true;
}

export async function openMagicLinkInboxHint(): Promise<void> {
  // Optional helper: open a mail client.
  // Keep best-effort only; not all devices have a mail app configured.
  try {
    await Linking.openURL('message:');
  } catch {
    // ignore
  }
}
