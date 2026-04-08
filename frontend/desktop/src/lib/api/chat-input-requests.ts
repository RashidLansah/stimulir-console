import { normalizeApiBaseUrl } from './base-url';

const API_BASE_URL = normalizeApiBaseUrl(import.meta.env.VITE_API_URL || 'http://localhost:8000');
const CHAT_INPUT_REQUEST_TIMEOUT_MS = 4_000;

type QueryValue = string | number | null | undefined;

export interface ChatInputRequestRecord {
  id: string;
  status?: string | null;
  [key: string]: unknown;
}

function buildUrl(path: string, params?: Record<string, QueryValue>): string {
  const url = new URL(path, API_BASE_URL);
  for (const [key, value] of Object.entries(params || {})) {
    if (value === undefined || value === null || value === '') continue;
    url.searchParams.set(key, String(value));
  }
  return url.toString();
}

export async function fetchChatInputRequests(options: {
  sessionId: string;
  accessToken: string;
  businessProfileId?: string | null;
  includeResolved?: boolean;
  timeoutMs?: number;
}): Promise<ChatInputRequestRecord[]> {
  const sessionId = String(options.sessionId || '').trim();
  if (!sessionId) return [];

  const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
  const timeoutId = controller
    ? window.setTimeout(() => controller.abort(), options.timeoutMs ?? CHAT_INPUT_REQUEST_TIMEOUT_MS)
    : null;

  try {
    const headers: Record<string, string> = {
      Accept: 'application/json',
      Authorization: `Bearer ${options.accessToken}`,
    };
    const businessProfileId = String(options.businessProfileId || '').trim();
    if (businessProfileId) {
      headers['X-Business-Profile-Id'] = businessProfileId;
    }

    const response = await fetch(
      buildUrl(`/api/v1/context/requests/chat/${encodeURIComponent(sessionId)}`, {
        include_resolved: options.includeResolved ? 'true' : undefined,
      }),
      {
        method: 'GET',
        headers,
        credentials: 'omit',
        signal: controller?.signal,
      }
    );

    if (!response.ok) {
      throw new Error(`Failed to load chat input requests (${response.status})`);
    }

    const payload = await response.json();
    return Array.isArray(payload) ? (payload as ChatInputRequestRecord[]) : [];
  } finally {
    if (timeoutId) {
      window.clearTimeout(timeoutId);
    }
  }
}
