import apiClient from './client';

export interface YapperSession {
  session_key: string;
  agent_id: string;
  business_profile_id?: string | null;
  user_id?: string | null;
  last_route?: any;
  updated_at: string;
}

export interface YapperMessage {
  id: string;
  session_key: string;
  direction: 'inbound' | 'outbound';
  channel: string;
  content?: string | null;
  attachments?: any[];
  created_at: string;
}

export const yapperChatApi = {
  listSessions: async () => {
    const res = await apiClient.get('/api/v1/yapper/sessions');
    return res.data as YapperSession[];
  },
  getMessages: async (sessionKey: string) => {
    const res = await apiClient.get(`/api/v1/yapper/sessions/${encodeURIComponent(sessionKey)}/messages`);
    return res.data as YapperMessage[];
  },
  sendMessage: async (sessionKey: string, text: string) => {
    const res = await apiClient.post('/api/v1/yapper/messages/send', {
      session_key: sessionKey,
      text,
    });
    return res.data as { message_id: string; status: string };
  },
};
