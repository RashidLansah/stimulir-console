import { afterEach, describe, expect, it, vi } from 'vitest';

import { StartupApiError, fetchStartupJson } from '@/lib/api/startup-auth';

describe('fetchStartupJson', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('sends explicit auth and scoped business headers', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ ok: true }),
    });
    vi.stubGlobal('fetch', fetchMock);

    await fetchStartupJson({
      path: '/api/v1/ops/bootstrap',
      accessToken: 'token-123',
      businessProfileId: 'profile-456',
      params: { ops_domain: 'engineering', month: '2026-04' },
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toContain('/api/v1/ops/bootstrap');
    expect(url).toContain('ops_domain=engineering');
    expect(url).toContain('month=2026-04');
    expect(init.headers).toMatchObject({
      Accept: 'application/json',
      Authorization: 'Bearer token-123',
      'X-Business-Profile-Id': 'profile-456',
    });
  });

  it('surfaces backend detail on failure', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: false,
        status: 401,
        statusText: 'Unauthorized',
        json: async () => ({ detail: 'Token missing' }),
      })
    );

    await expect(
      fetchStartupJson({
        path: '/api/v1/business-settings/profile/ai-access',
        accessToken: 'bad-token',
      })
    ).rejects.toEqual(expect.objectContaining<Partial<StartupApiError>>({
      name: 'StartupApiError',
      message: 'Token missing',
      status: 401,
    }));
  });
});
