import apiClient from './client';
import type { OpsDomainTag } from './notion-tools';

export interface GoogleWorkspaceStatusResponse {
  connected: boolean;
  enabled: boolean;
  has_refresh_token: boolean;
  connected_email?: string | null;
  scopes: string[];
  missing_scopes: string[];
  connected_at?: string | null;
  provider: string;
}

export interface PublishGoogleWorkspaceArtifactRequest {
  business_profile_id: string;
  domain: OpsDomainTag;
  artifact_title: string;
  artifact_type: string;
  artifact_content: string;
  artifact_rendered_html?: string;
  artifact_rendered_text?: string;
}

export interface PublishGoogleDocResponse {
  success: boolean;
  document_id?: string;
  url?: string;
  error?: string;
}

export interface PublishGoogleSheetResponse {
  success: boolean;
  spreadsheet_id?: string;
  url?: string;
  sheet_count: number;
  error?: string;
}

export const googleWorkspaceApi = {
  status: async (businessProfileId: string): Promise<GoogleWorkspaceStatusResponse> => {
    const res = await apiClient.get('/api/v1/google-workspace/status', {
      params: { business_profile_id: businessProfileId },
    });
    return res.data;
  },

  publishDoc: async (
    req: PublishGoogleWorkspaceArtifactRequest
  ): Promise<PublishGoogleDocResponse> => {
    const res = await apiClient.post('/api/v1/google-workspace/artifacts/publish-doc', req);
    return res.data;
  },

  publishSheet: async (
    req: PublishGoogleWorkspaceArtifactRequest
  ): Promise<PublishGoogleSheetResponse> => {
    const res = await apiClient.post('/api/v1/google-workspace/artifacts/publish-sheet', req);
    return res.data;
  },
};
