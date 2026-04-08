import { afterEach, describe, expect, it, vi } from 'vitest';

import { fetchChatInputRequests } from '@/lib/api/chat-input-requests';

describe('fetchChatInputRequests', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('sends auth and business scope headers', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ([{ id: 'req-1', status: 'pending' }]),
    });
    vi.stubGlobal('fetch', fetchMock);

    const rows = await fetchChatInputRequests({
      sessionId: 'session-123',
      accessToken: 'token-123',
      businessProfileId: 'profile-456',
    });

    expect(rows).toHaveLength(1);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toContain('/api/v1/context/requests/chat/session-123');
    expect(init.headers).toMatchObject({
      Accept: 'application/json',
      Authorization: 'Bearer token-123',
      'X-Business-Profile-Id': 'profile-456',
    });
    expect(init.credentials).toBe('omit');
  });

  it('returns empty rows when session id is blank', async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);

    const rows = await fetchChatInputRequests({
      sessionId: '   ',
      accessToken: 'token-123',
    });

    expect(rows).toEqual([]);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
