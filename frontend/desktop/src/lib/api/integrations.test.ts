import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('./client', () => ({
  default: {
    post: vi.fn(),
    get: vi.fn(),
    put: vi.fn(),
    delete: vi.fn(),
  },
}));

vi.mock('@/lib/api/capabilities', () => ({
  capabilitiesApi: {
    execute: vi.fn(),
  },
}));

import apiClient from './client';
import { capabilitiesApi } from '@/lib/api/capabilities';
import { resyncIntegrationViaCapability } from './integrations';

describe('resyncIntegrationViaCapability', () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  it('uses the direct integrations resync endpoint first', async () => {
    vi.mocked(apiClient.post).mockResolvedValueOnce({
      data: { message: 'Sync triggered successfully', tasks_created: 12 },
    } as any);

    const result = await resyncIntegrationViaCapability({
      businessProfileId: 'bp-1',
      integrationId: 'conn-1',
      opsDomain: 'finance',
      month: '2026-04',
    });

    expect(apiClient.post).toHaveBeenCalledWith('/api/v1/integrations/conn-1/resync', {
      month: '2026-04',
      sync_types: undefined,
    });
    expect(capabilitiesApi.execute).not.toHaveBeenCalled();
    expect(result).toEqual({ message: 'Sync triggered successfully', tasks_created: 12 });
  });

  it('falls back to the capability route when the direct endpoint is unavailable', async () => {
    vi.mocked(apiClient.post).mockRejectedValueOnce({
      response: { status: 404, data: { detail: 'Not found' } },
    });
    vi.mocked(capabilitiesApi.execute).mockResolvedValueOnce({
      invocationId: 'inv-1',
      result: {
        success: true,
        data: {
          result: { message: 'Sync triggered successfully', tasks_created: 4 },
        },
      },
    } as any);

    const result = await resyncIntegrationViaCapability({
      businessProfileId: 'bp-1',
      integrationId: 'conn-1',
      opsDomain: 'finance',
      syncTypes: ['bank-transactions'],
    });

    expect(capabilitiesApi.execute).toHaveBeenCalledWith({
      key: 'resync_integration',
      scope: {
        businessProfileId: 'bp-1',
        opsDomain: 'finance_ops',
        mode: 'govern',
        modeContext: 'workspace',
      },
      args: {
        integrationId: 'conn-1',
        month: undefined,
        syncTypes: ['bank-transactions'],
      },
      confirmed: true,
    });
    expect(result).toEqual({ message: 'Sync triggered successfully', tasks_created: 4 });
  });

  it('rethrows direct endpoint errors when the endpoint exists but the sync itself fails', async () => {
    const error = {
      response: { status: 500, data: { detail: 'Sync failed: provider timeout' } },
    };
    vi.mocked(apiClient.post).mockRejectedValueOnce(error);

    await expect(
      resyncIntegrationViaCapability({
        businessProfileId: 'bp-1',
        integrationId: 'conn-1',
        opsDomain: 'finance',
      }),
    ).rejects.toBe(error);

    expect(capabilitiesApi.execute).not.toHaveBeenCalled();
  });
});
