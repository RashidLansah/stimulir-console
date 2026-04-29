import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('./client', () => ({
  default: {
    get: vi.fn(),
    post: vi.fn(),
  },
}));

import apiClient from './client';
import { googleWorkspaceApi } from './google-workspace';

describe('googleWorkspaceApi', () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  it('bounds Google Workspace status checks so publish popups can fail closed', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: { connected: true, ready: true },
    } as any);

    await googleWorkspaceApi.status('bp-1');

    expect(apiClient.get).toHaveBeenCalledWith('/api/v1/google-workspace/status', {
      params: { business_profile_id: 'bp-1' },
      timeout: 30_000,
    });
  });

  it('bounds Google Sheets publish requests so the placeholder window cannot hang forever', async () => {
    vi.mocked(apiClient.post).mockResolvedValueOnce({
      data: {
        success: true,
        spreadsheet_id: 'sheet-1',
        url: 'https://docs.google.com/spreadsheets/d/sheet-1/edit',
        sheet_count: 2,
      },
    } as any);

    await googleWorkspaceApi.publishSheet({
      business_profile_id: 'bp-1',
      domain: 'finance_ops',
      artifact_title: 'Model',
      artifact_type: 'application/vnd.stimulir.workbook+json',
      artifact_content: '{}',
    });

    expect(apiClient.post).toHaveBeenCalledWith(
      '/api/v1/google-workspace/artifacts/publish-sheet',
      {
        business_profile_id: 'bp-1',
        domain: 'finance_ops',
        artifact_title: 'Model',
        artifact_type: 'application/vnd.stimulir.workbook+json',
        artifact_content: '{}',
      },
      { timeout: 120_000 },
    );
  });
});
