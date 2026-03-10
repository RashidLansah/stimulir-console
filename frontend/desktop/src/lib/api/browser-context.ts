import apiClient from './client';

const desktopTakeoverHeaders = { 'X-Stimulir-Client-Platform': 'desktop' };

export interface BrowserContextCookiePayload {
  name: string;
  value: string;
  domain: string;
  path?: string;
  secure?: boolean;
  httpOnly?: boolean;
  expires?: number;
  sameSite?: string;
  url?: string;
}

export async function pushBrowserContextCookiesDirect(payload: {
  cookies: BrowserContextCookiePayload[];
  domains?: string[];
  provider?: 'xero' | 'google' | string;
  user_agent?: string;
}) {
  return apiClient.post(
    '/api/v1/browser-context/push',
    {
      cookies: payload.cookies || [],
      domains: payload.domains || [],
      provider: payload.provider,
      user_agent: payload.user_agent,
    },
    { headers: desktopTakeoverHeaders }
  );
}

export async function startBrowserContextTakeover(requestId: string) {
  const id = String(requestId || '').trim();
  if (!id) throw new Error('Missing browser context request id');
  return apiClient.post(`/api/v1/browser-context/${id}/takeover/start`, {}, { headers: desktopTakeoverHeaders });
}

export async function completeBrowserContextTakeover(
  requestId: string,
  contextMetadata: Record<string, unknown> = {}
) {
  const id = String(requestId || '').trim();
  if (!id) throw new Error('Missing browser context request id');
  return apiClient.post(`/api/v1/browser-context/${id}/takeover/complete`, {
    context_metadata: contextMetadata,
  }, { headers: desktopTakeoverHeaders });
}
