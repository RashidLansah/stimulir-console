import { normalizeApiBaseUrl } from './base-url';

const API_BASE_URL = normalizeApiBaseUrl(import.meta.env.VITE_API_URL || 'http://localhost:8000');

type QueryValue = string | number | null | undefined;

export class StartupApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = 'StartupApiError';
    this.status = status;
  }
}

function buildUrl(path: string, params?: Record<string, QueryValue>): string {
  const url = new URL(path, API_BASE_URL);
  for (const [key, value] of Object.entries(params || {})) {
    if (value === undefined || value === null || value === '') continue;
    url.searchParams.set(key, String(value));
  }
  return url.toString();
}

async function parseErrorMessage(response: Response): Promise<string> {
  try {
    const payload = await response.json();
    const detail = String(payload?.detail || payload?.message || payload?.error || '').trim();
    if (detail) return detail;
  } catch {
    // ignore json parse errors
  }
  return response.statusText || `Request failed with status ${response.status}`;
}

export async function fetchStartupJson<T>(options: {
  path: string;
  accessToken: string;
  businessProfileId?: string | null;
  params?: Record<string, QueryValue>;
  signal?: AbortSignal;
}): Promise<T> {
  const headers: Record<string, string> = {
    Accept: 'application/json',
    Authorization: `Bearer ${options.accessToken}`,
  };

  const scopedBusinessProfileId = String(options.businessProfileId || '').trim();
  if (scopedBusinessProfileId) {
    headers['X-Business-Profile-Id'] = scopedBusinessProfileId;
  }

  const response = await fetch(buildUrl(options.path, options.params), {
    method: 'GET',
    headers,
    credentials: 'omit',
    signal: options.signal,
  });

  if (!response.ok) {
    throw new StartupApiError(await parseErrorMessage(response), response.status);
  }

  return (await response.json()) as T;
}
