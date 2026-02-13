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

export const agentPingChatApi = {
  listSessions: async () => {
    const res = await apiClient.get('/api/v1/agent-ping/sessions');
    return res.data as AgentPingSession[];
  },
  getMessages: async (sessionKey: string) => {
    const res = await apiClient.get(`/api/v1/agent-ping/sessions/${encodeURIComponent(sessionKey)}/messages`);
    return res.data as AgentPingMessage[];
  },
  sendMessage: async (sessionKey: string, text: string) => {
    const res = await apiClient.post('/api/v1/agent-ping/messages/send', {
      session_key: sessionKey,
      text,
    });
    return res.data as { message_id: string; status: string };
  },
};
