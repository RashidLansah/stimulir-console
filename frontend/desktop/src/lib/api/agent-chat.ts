/**
 * Agent Chat API Client
 * Handles communication with the agent chat backend
 */

import apiClient from './client';
import type {
  AgentMode,
  ChatSession,
  ChatSessionSummary,
  ChatMessage,
  SendMessageRequest,
  SendMessageResponse,
  CreateSessionRequest,
  CreateSessionResponse,
  StreamEvent,
  AgentInfo,
} from '../types/agent-chat';

const AGENT_CHAT_BASE = '/api/v1/agent-chat';
const GROWTH_CHAT_BASE = '/api/v1/growth';

// =============================================================================
// SIMPLE CHAT API (uses /api/v1/growth/chat)
// =============================================================================

export interface SimpleChatMessage {
  role: 'user' | 'assistant' | 'system';
  content: string;
}

export interface SimpleChatRequest {
  messages: SimpleChatMessage[];
  mode: AgentMode;
  context?: Record<string, any>;
}

export interface SimpleChatResponse {
  success: boolean;
  content?: string;
  error?: string;
  model?: string;
}

export const simpleChatApi = {
  /**
   * Send a chat message and get a response (non-streaming)
   */
  chat: async (request: SimpleChatRequest): Promise<SimpleChatResponse> => {
    const res = await apiClient.post(`${GROWTH_CHAT_BASE}/chat`, request);
    return res.data;
  },
};

// =============================================================================
// SESSIONS API
// =============================================================================

export const chatSessionsApi = {
  /**
   * List all chat sessions for the current user
   */
  list: async (params?: {
    mode?: AgentMode;
    limit?: number;
    offset?: number;
  }): Promise<ChatSessionSummary[]> => {
    const res = await apiClient.get(`${AGENT_CHAT_BASE}/sessions`, { params });
    return res.data;
  },

  /**
   * Get a specific chat session with messages
   */
  get: async (sessionId: string): Promise<ChatSession> => {
    const res = await apiClient.get(`${AGENT_CHAT_BASE}/sessions/${sessionId}`);
    return res.data;
  },

  /**
   * Create a new chat session
   */
  create: async (data: CreateSessionRequest): Promise<CreateSessionResponse> => {
    const res = await apiClient.post(`${AGENT_CHAT_BASE}/sessions`, data);
    return res.data;
  },

  /**
   * Update a chat session (e.g., title)
   */
  update: async (sessionId: string, data: { title?: string }): Promise<ChatSession> => {
    const res = await apiClient.put(`${AGENT_CHAT_BASE}/sessions/${sessionId}`, data);
    return res.data;
  },

  /**
   * Delete a chat session
   */
  delete: async (sessionId: string): Promise<void> => {
    await apiClient.delete(`${AGENT_CHAT_BASE}/sessions/${sessionId}`);
  },

  /**
   * Clear all messages in a session (keep session)
   */
  clearMessages: async (sessionId: string): Promise<void> => {
    await apiClient.post(`${AGENT_CHAT_BASE}/sessions/${sessionId}/clear`);
  },
};

// =============================================================================
// MESSAGES API
// =============================================================================

export const chatMessagesApi = {
  /**
   * Send a message to the agent
   * Returns immediately with message ID, response streams via WebSocket
   */
  send: async (data: SendMessageRequest): Promise<SendMessageResponse> => {
    const res = await apiClient.post(`${AGENT_CHAT_BASE}/messages`, data);
    return res.data;
  },

  /**
   * Get messages for a session
   */
  list: async (sessionId: string, params?: {
    limit?: number;
    before?: string;
  }): Promise<ChatMessage[]> => {
    const res = await apiClient.get(`${AGENT_CHAT_BASE}/sessions/${sessionId}/messages`, { params });
    return res.data;
  },

  /**
   * Retry a failed message
   */
  retry: async (messageId: string): Promise<SendMessageResponse> => {
    const res = await apiClient.post(`${AGENT_CHAT_BASE}/messages/${messageId}/retry`);
    return res.data;
  },

  /**
   * Cancel a streaming message
   */
  cancel: async (messageId: string): Promise<void> => {
    await apiClient.post(`${AGENT_CHAT_BASE}/messages/${messageId}/cancel`);
  },
};

// =============================================================================
// AGENTS API
// =============================================================================

export const agentsApi = {
  /**
   * Get available agents and their status
   */
  list: async (): Promise<AgentInfo[]> => {
    const res = await apiClient.get(`${AGENT_CHAT_BASE}/agents`);
    return res.data;
  },

  /**
   * Get browser agent status (workers, availability)
   */
  getBrowserStatus: async (): Promise<{
    available: boolean;
    workers: number;
    idleWorkers: number;
    message?: string;
  }> => {
    const res = await apiClient.get(`${AGENT_CHAT_BASE}/agents/browser/status`);
    return res.data;
  },

  /**
   * Get code agent status
   */
  getCodeStatus: async (): Promise<{
    available: boolean;
    containerRunning: boolean;
    message?: string;
  }> => {
    const res = await apiClient.get(`${AGENT_CHAT_BASE}/agents/code/status`);
    return res.data;
  },
};

// =============================================================================
// WEBSOCKET STREAMING
// =============================================================================

export interface ChatStreamOptions {
  sessionId: string;
  onEvent: (event: StreamEvent) => void;
  onConnect?: () => void;
  onDisconnect?: () => void;
  onError?: (error: string) => void;
  autoReconnect?: boolean;
  maxReconnectAttempts?: number;
}

/**
 * Create a WebSocket connection for streaming chat events
 */
export function createChatStream(options: ChatStreamOptions): {
  connect: () => void;
  disconnect: () => void;
  isConnected: () => boolean;
} {
  const {
    sessionId,
    onEvent,
    onConnect,
    onDisconnect,
    onError,
    autoReconnect = true,
    maxReconnectAttempts = 5,
  } = options;

  let ws: WebSocket | null = null;
  let reconnectAttempts = 0;
  let reconnectTimeout: NodeJS.Timeout | null = null;
  let intentionalClose = false;

  const getWebSocketUrl = (): string => {
    const baseUrl = import.meta.env.VITE_API_URL || 'http://localhost:8000';
    const wsUrl = baseUrl.replace('http://', 'ws://').replace('https://', 'wss://');
    return `${wsUrl}${AGENT_CHAT_BASE}/sessions/${sessionId}/stream`;
  };

  const connect = () => {
    if (ws?.readyState === WebSocket.OPEN) return;
    
    intentionalClose = false;
    
    try {
      ws = new WebSocket(getWebSocketUrl());

      ws.onopen = () => {
        reconnectAttempts = 0;
        onConnect?.();
      };

      ws.onmessage = (event) => {
        try {
          const streamEvent: StreamEvent = JSON.parse(event.data);
          onEvent(streamEvent);
        } catch (err) {
          console.error('Failed to parse stream event:', err);
        }
      };

      ws.onerror = (error) => {
        console.error('WebSocket error:', error);
        onError?.('Connection error');
      };

      ws.onclose = () => {
        onDisconnect?.();
        
        if (!intentionalClose && autoReconnect && reconnectAttempts < maxReconnectAttempts) {
          reconnectAttempts++;
          const delay = Math.min(1000 * Math.pow(2, reconnectAttempts), 30000);
          reconnectTimeout = setTimeout(connect, delay);
        }
      };
    } catch (err) {
      console.error('Failed to create WebSocket:', err);
      onError?.('Failed to connect');
    }
  };

  const disconnect = () => {
    intentionalClose = true;
    if (reconnectTimeout) {
      clearTimeout(reconnectTimeout);
      reconnectTimeout = null;
    }
    if (ws) {
      ws.close();
      ws = null;
    }
  };

  const isConnected = () => ws?.readyState === WebSocket.OPEN;

  return { connect, disconnect, isConnected };
}

// =============================================================================
// COMBINED EXPORT
// =============================================================================

export const agentChatApi = {
  sessions: chatSessionsApi,
  messages: chatMessagesApi,
  agents: agentsApi,
  createStream: createChatStream,
};

export default agentChatApi;
