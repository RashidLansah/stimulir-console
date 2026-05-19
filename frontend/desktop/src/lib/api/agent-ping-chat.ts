import apiClient from './client';

export interface AgentPingSession {
  session_key: string;
  agent_id: string;
  business_profile_id?: string | null;
  user_id?: string | null;
  last_route?: any;
  updated_at: string;
}

export interface AgentPingMessage {
  id: string;
  session_key: string;
  direction: 'inbound' | 'outbound';
  channel: string;
  content?: string | null;
  attachments?: any[];
  created_at: string;
}

export interface WhatsAppChannelStatus {
  account_id?: string | null;
  auth_dir?: string | null;
  auto_allow_on_inbound?: boolean;
  business_number?: string | null;
  configured?: boolean;
  connected?: boolean;
  dm_policy?: string | null;
  group_policy?: string | null;
  last_disconnect_code?: number | null;
  last_error?: string | null;
  last_linked_at?: string | null;
  message?: string | null;
  needs_pairing?: boolean;
  provider?: string | null;
  qr_data_url?: string | null;
  self_e164?: string | null;
  self_jid?: string | null;
}

export interface ChannelIdentityStatus {
  provider?: string | null;
  label?: string | null;
  value?: string | null;
  linked_label?: string | null;
  linked_value?: string | null;
  configured?: boolean;
  app_id?: string | null;
  tenant_id?: string | null;
  install_url?: string | null;
}

export type ChannelIdentitiesResponse = Record<string, ChannelIdentityStatus>;

export interface SlackInstallation {
  provider: string;
  team_id: string;
  team_name?: string | null;
  status: string;
  connected_identity?: string | null;
  linked_at?: string | null;
  metadata?: Record<string, any>;
  ownership_scope?: 'workspace' | 'user';
  user_id?: string | null;
  connected_by_email?: string | null;
}

export interface SlackInstallStartResponse {
  auth_url: string;
  state: string;
}

export const agentPingChatApi = {
  listSessions: async () => {
    const res = await apiClient.get('/api/v1/agent-ping/sessions');
    return res.data as AgentPingSession[];
  },
  getMessages: async (sessionKey: string) => {
    const res = await apiClient.get(`/api/v1/agent-ping/sessions/${encodeURIComponent(sessionKey)}/messages`);
    return res.data as AgentPingMessage[];
  },
  getChannelIdentities: async () => {
    const res = await apiClient.get('/api/v1/agent-ping/channels/identities');
    return res.data as ChannelIdentitiesResponse;
  },
  startSlackInstall: async (businessProfileId: string, returnTo?: string) => {
    const res = await apiClient.post(
      '/api/v1/agent-ping/channels/slack/install/start',
      { return_to: returnTo || null },
      {
        headers: {
          'X-Business-Profile-Id': businessProfileId,
        },
      }
    );
    return res.data as SlackInstallStartResponse;
  },
  listSlackInstallations: async (businessProfileId: string) => {
    const res = await apiClient.get('/api/v1/agent-ping/channels/slack/installations', {
      headers: {
        'X-Business-Profile-Id': businessProfileId,
      },
    });
    return res.data as SlackInstallation[];
  },
  sendMessage: async (sessionKey: string, text: string) => {
    const res = await apiClient.post('/api/v1/agent-ping/messages/send', {
      session_key: sessionKey,
      text,
    });
    return res.data as { message_id: string; status: string };
  },
  getWhatsAppStatus: async () => {
    const res = await apiClient.get('/api/v1/agent-ping/channels/whatsapp/status');
    return res.data as WhatsAppChannelStatus;
  },
  startWhatsAppLink: async (force = false) => {
    const res = await apiClient.post('/api/v1/agent-ping/channels/whatsapp/link', { force });
    return res.data as WhatsAppChannelStatus;
  },
  logoutWhatsApp: async () => {
    const res = await apiClient.post('/api/v1/agent-ping/channels/whatsapp/logout');
    return res.data as WhatsAppChannelStatus;
  },
  listCommunicationSessions: async (
    businessProfileId: string,
    options?: { domain?: string; limit?: number; offset?: number }
  ) => {
    const params: Record<string, string | number> = {};
    if (options?.domain) params.domain = options.domain;
    if (typeof options?.limit === 'number') params.limit = options.limit;
    if (typeof options?.offset === 'number') params.offset = options.offset;
    const res = await apiClient.get('/api/v1/agent-ping/sessions/communication-history', {
      headers: { 'X-Business-Profile-Id': businessProfileId },
      params: Object.keys(params).length ? params : undefined,
    });
    return res.data as CommunicationSessionHistory;
  },
  deleteCommunicationSession: async (chatId: string, businessProfileId: string) => {
    const res = await apiClient.delete(
      `/api/v1/agent-ping/sessions/communication-history/${encodeURIComponent(chatId)}`,
      { headers: { 'X-Business-Profile-Id': businessProfileId } },
    );
    return res.data as { success: boolean; id: string };
  },
};

export interface CommunicationSessionSummary {
  id: string;
  title: string;
  domain?: string;
  provider?: string;
  communication_session_key?: string;
  status: string;
  context_type?: string;
  has_messages: boolean;
  message_count?: number;
  created_at?: string;
  updated_at?: string;
  completed_at?: string;
  continue_url?: string;
}

export interface CommunicationSessionHistory {
  sessions: CommunicationSessionSummary[];
  count: number;
  limit?: number;
  offset?: number;
  has_more?: boolean;
}
