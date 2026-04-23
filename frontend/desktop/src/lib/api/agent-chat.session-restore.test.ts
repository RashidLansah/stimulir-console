import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/auth/runtime-session', () => ({
  getRuntimeSession: vi.fn(),
  getSessionSafely: vi.fn(),
}));

import { chatSessionsApi } from '@/lib/api/agent-chat';
import { getRuntimeSession, getSessionSafely } from '@/lib/auth/runtime-session';

describe('chatSessionsApi.getByKey', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('uses direct authenticated fetch for session restore', async () => {
    vi.mocked(getRuntimeSession).mockReturnValue({ access_token: 'token-123' } as any);
    vi.mocked(getSessionSafely).mockResolvedValue(null as any);

    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ id: 'session-1', messages: [] }),
    });
    vi.stubGlobal('fetch', fetchMock);

    const result = await chatSessionsApi.getByKey('session-1');

    expect(result).toMatchObject({ id: 'session-1', messages: [] });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toContain('/api/v1/chat-sessions/by-key/session-1');
    expect(init.headers).toMatchObject({
      Accept: 'application/json',
      Authorization: 'Bearer token-123',
    });
  });

  it('restores persisted backend chat UUID sessions by id', async () => {
    vi.mocked(getRuntimeSession).mockReturnValue({ access_token: 'token-123' } as any);
    vi.mocked(getSessionSafely).mockResolvedValue(null as any);

    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ id: '33333333-3333-4333-8333-333333333333', messages: [] }),
    });
    vi.stubGlobal('fetch', fetchMock);

    await chatSessionsApi.getByKey('33333333-3333-4333-8333-333333333333');

    const [url] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toContain('/api/v1/chat-sessions/frontend/33333333-3333-4333-8333-333333333333');
    expect(url).not.toContain('/by-key/');
  });

  it('fails fast when there is no auth session', async () => {
    vi.mocked(getRuntimeSession).mockReturnValue(null as any);
    vi.mocked(getSessionSafely).mockResolvedValue(null as any);

    await expect(chatSessionsApi.getByKey('session-2')).rejects.toThrow(
      'Missing auth session for chat session restore'
    );
  });
});
