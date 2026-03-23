import apiClient from './client';
import { normalizeApiBaseUrl } from './base-url';
import { supabase } from '../supabase';
import type {
  ExtAppConversation,
  ExtAppConversationCreateRequest,
  ExtAppConversationMessageRequest,
  ExtAppSendMessageResponse,
  ExtAppStreamEvent,
} from '../types/ext-app';

const EXT_APP_BASE = '/api/v1/ext-app';

async function buildAuthHeaders(): Promise<Record<string, string>> {
  const {
    data: { session },
  } = await supabase.auth.getSession();

  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
  };

  if (session?.access_token) {
    headers.Authorization = `Bearer ${session.access_token}`;
  }

  return headers;
}

function parseSseChunk(buffer: string): { events: ExtAppStreamEvent[]; rest: string } {
  const parts = buffer.split('\n\n');
  const rest = parts.pop() ?? '';
  const events: ExtAppStreamEvent[] = [];

  for (const part of parts) {
    const dataLines = part
      .split('\n')
      .filter((line) => line.startsWith('data:'))
      .map((line) => line.slice(5).trim());
    if (!dataLines.length) {
      continue;
    }
    const raw = dataLines.join('\n');
    try {
      events.push(JSON.parse(raw) as ExtAppStreamEvent);
    } catch {
      continue;
    }
  }

  return { events, rest };
}

export const extAppApi = {
  createConversation: async (payload: ExtAppConversationCreateRequest): Promise<ExtAppConversation> => {
    const res = await apiClient.post(`${EXT_APP_BASE}/conversations`, payload);
    return res.data;
  },

  getConversation: async (conversationId: string, ensureSession = true): Promise<ExtAppConversation> => {
    const res = await apiClient.get(`${EXT_APP_BASE}/conversations/${conversationId}`, {
      params: { ensureSession },
    });
    return res.data;
  },

  sendMessage: async (
    conversationId: string,
    payload: ExtAppConversationMessageRequest,
  ): Promise<ExtAppSendMessageResponse> => {
    const res = await apiClient.post(`${EXT_APP_BASE}/conversations/${conversationId}/messages`, payload);
    return res.data;
  },

  streamMessage: async function* (
    conversationId: string,
    payload: ExtAppConversationMessageRequest,
  ): AsyncGenerator<ExtAppStreamEvent, void, void> {
    const baseUrl = normalizeApiBaseUrl(import.meta.env.VITE_API_URL || 'http://localhost:8000');
    const headers = await buildAuthHeaders();
    const response = await fetch(`${baseUrl}${EXT_APP_BASE}/conversations/${conversationId}/messages/stream`, {
      method: 'POST',
      headers,
      body: JSON.stringify(payload),
    });

    if (!response.ok || !response.body) {
      throw new Error(`Failed to stream ext-app message (${response.status})`);
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) {
          break;
        }
        buffer += decoder.decode(value, { stream: true });
        const parsed = parseSseChunk(buffer);
        buffer = parsed.rest;
        for (const event of parsed.events) {
          yield event;
        }
      }
      buffer += decoder.decode();
      const parsed = parseSseChunk(buffer);
      for (const event of parsed.events) {
        yield event;
      }
    } finally {
      reader.releaseLock();
    }
  },

  replyPermission: async (conversationId: string, permissionId: string, decision: string): Promise<void> => {
    await apiClient.post(`${EXT_APP_BASE}/conversations/${conversationId}/permissions/${permissionId}/reply`, {
      decision,
    });
  },

  replyQuestion: async (conversationId: string, questionId: string, response: string): Promise<void> => {
    await apiClient.post(`${EXT_APP_BASE}/conversations/${conversationId}/questions/${questionId}/reply`, {
      response,
    });
  },
};
