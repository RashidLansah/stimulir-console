import apiClient from './client';

export interface SendArtifactEmailRequest {
  business_profile_id: string;
  to_email: string;
  subject: string;
  artifact_title: string;
  artifact_type: string;
  artifact_content: string;
  artifact_rendered_html?: string;
  artifact_rendered_text?: string;
}

export interface SendArtifactEmailResponse {
  success: boolean;
  provider: string;
  provider_message_id?: string;
  error_code?: string;
  error?: string;
}

export interface StartMailOAuthRequest {
  provider: 'gmail' | 'outlook';
  business_profile_id: string;
  referrer_url?: string;
}

export interface StartMailOAuthResponse {
  authorization_url?: string;
  auth_url?: string;
}

export const toolMailApi = {
  sendArtifactEmail: async (req: SendArtifactEmailRequest): Promise<SendArtifactEmailResponse> => {
    const res = await apiClient.post('/api/v1/tool-mail/artifacts/send', req);
    return res.data;
  },
  startOAuth: async (req: StartMailOAuthRequest): Promise<StartMailOAuthResponse> => {
    const provider = encodeURIComponent(req.provider);
    const res = await apiClient.post(`/api/v1/tool-mail/oauth/${provider}/authorize-url`, req);
    return res.data;
  },
};
