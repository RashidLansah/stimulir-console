/**
 * Agent Chat API Client
 * Handles communication with the agent chat backend
 */

import apiClient from './client';
import { normalizeApiBaseUrl } from './base-url';
import { supabase } from '../supabase';
import type {
  AgentMode,
  ChatSession,
  ChatSessionSummary,
  ChatMessage,
  ChatAttachment,
  SendMessageRequest,
  SendMessageResponse,
  CreateSessionRequest,
  CreateSessionResponse,
  StreamEvent,
  AgentInfo,
  ActionProposal,
  ActionChatResponse,
} from '../types/agent-chat';

const AGENT_CHAT_BASE = '/api/v1/agent-chat';
const GROWTH_CHAT_BASE = '/api/v1/growth';
const FINANCE_CHAT_BASE = '/api/v1/finance-chat';
const ENGINEERING_CHAT_BASE = '/api/v1/engineering-chat';

// =============================================================================
// SIMPLE CHAT API (uses /api/v1/finance-chat/chat)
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
  error_code?: string | null;
  trace_id?: string | null;
  provider?: string | null;
  quality_failures?: string[] | null;
}

function formatStrictErrorPayload(payload: Record<string, any>): string {
  const message = String(payload?.error || 'Unknown error');
  const code = String(payload?.error_code || '').trim();
  const traceId = String(payload?.trace_id || '').trim();
  const failures = Array.isArray(payload?.quality_failures)
    ? payload.quality_failures.map((v: any) => String(v)).filter(Boolean)
    : [];

  const lines = [message];
  if (code) lines.push(`code: ${code}`);
  if (traceId) lines.push(`trace: ${traceId}`);
  if (failures.length > 0) lines.push(`quality: ${failures.join(', ')}`);
  return lines.join('\n');
}

type SimpleSseHandlers = {
  onChunk: (content: string) => void;
  onDone: () => void;
  onError: (error: string) => void;
  onEvent?: (event: Record<string, any>) => void;
};

function dispatchSimpleSseDataLine(dataStr: string, handlers: SimpleSseHandlers): 'continue' | 'done' | 'error' {
  if (dataStr.trim() === '[DONE]') {
    handlers.onDone();
    return 'done';
  }

  try {
    const data = JSON.parse(dataStr.trim());
    const eventType = String(data?.type || '').trim().toLowerCase();

    if ((eventType === 'content' || eventType === 'text_delta' || eventType === 'text-delta') && (data.content ?? data.text)) {
      if (String(data.content_kind || '').trim().toLowerCase() === 'reasoning') {
        handlers.onEvent?.({ type: 'reasoning_delta', reasoning: data.content ?? data.text });
        return 'continue';
      }
      handlers.onChunk(String(data.content ?? data.text));
      return 'continue';
    }

    if (eventType === 'reasoning_delta' || eventType === 'reasoning-delta') {
      const reasoning = String(data.reasoning ?? data.content ?? data.text ?? '');
      if (reasoning) handlers.onEvent?.({ type: 'reasoning_delta', reasoning });
      return 'continue';
    }

    if (eventType === 'done') {
      handlers.onDone();
      return 'done';
    }

    if (eventType === 'error') {
      handlers.onEvent?.(data);
      handlers.onError(formatStrictErrorPayload(data));
      return 'error';
    }

    handlers.onEvent?.(data);
    return 'continue';
  } catch {
    return 'continue';
  }
}

function consumeSimpleSseChunk(
  chunk: string,
  buffer: string,
  handlers: SimpleSseHandlers,
): { buffer: string; terminal: 'none' | 'done' | 'error' } {
  let nextBuffer = `${buffer}${chunk}`;
  const lines = nextBuffer.split('\n');
  nextBuffer = lines.pop() || '';

  for (const line of lines) {
    const trimmedLine = line.trimStart();
    if (!trimmedLine.startsWith('data:')) continue;
    const dataStr = trimmedLine.slice(5).trimStart();
    const state = dispatchSimpleSseDataLine(dataStr, handlers);
    if (state === 'done') return { buffer: '', terminal: 'done' };
    if (state === 'error') return { buffer: nextBuffer, terminal: 'error' };
  }

  return { buffer: nextBuffer, terminal: 'none' };
}

async function streamSimpleSseViaXhr(params: {
  url: string;
  request: SimpleChatRequest;
  token?: string;
  signal?: AbortSignal;
} & SimpleSseHandlers): Promise<void> {
  const { url, request, token, signal, onChunk, onDone, onError, onEvent } = params;
  const handlers: SimpleSseHandlers = { onChunk, onDone, onError, onEvent };

  await new Promise<void>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    let finished = false;
    let buffer = '';
    let lastOffset = 0;
    let abortHandler: (() => void) | null = null;

    const finalize = (cb: () => void, withReject?: unknown) => {
      if (finished) return;
      finished = true;
      if (signal && abortHandler) {
        signal.removeEventListener('abort', abortHandler);
      }
      try {
        cb();
        if (withReject) {
          reject(withReject);
        } else {
          resolve();
        }
      } catch (callbackErr) {
        reject(callbackErr);
      }
    };

    const processNewText = () => {
      const responseText = String(xhr.responseText || '');
      if (responseText.length <= lastOffset) return;
      const chunk = responseText.slice(lastOffset);
      lastOffset = responseText.length;
      const parsed = consumeSimpleSseChunk(chunk, buffer, handlers);
      buffer = parsed.buffer;
      if (parsed.terminal === 'done' || parsed.terminal === 'error') {
        finalize(() => undefined);
      }
    };

    xhr.onreadystatechange = () => {
      if (finished) return;
      if (xhr.readyState === XMLHttpRequest.HEADERS_RECEIVED) {
        if (xhr.status < 200 || xhr.status >= 300) {
          const errorBody = String(xhr.responseText || '').trim();
          finalize(() => onError(`HTTP ${xhr.status}: ${errorBody || xhr.statusText || 'Streaming request failed'}`));
          return;
        }
      }
      if (xhr.readyState === XMLHttpRequest.LOADING || xhr.readyState === XMLHttpRequest.DONE) {
        processNewText();
      }
      if (xhr.readyState === XMLHttpRequest.DONE && !finished) {
        finalize(() => onDone());
      }
    };

    xhr.onerror = () => {
      finalize(() => onError('Streaming request failed'));
    };
    xhr.ontimeout = () => {
      finalize(() => onError('Streaming request timed out'));
    };
    xhr.onabort = () => {
      const abortError = new Error('Aborted');
      (abortError as any).name = 'AbortError';
      finalize(() => undefined, abortError);
    };

    abortHandler = () => xhr.abort();
    if (signal) {
      if (signal.aborted) {
        xhr.abort();
        return;
      }
      signal.addEventListener('abort', abortHandler);
    }

    xhr.open('POST', url, true);
    xhr.setRequestHeader('Content-Type', 'application/json');
    xhr.setRequestHeader('Accept', 'text/event-stream');
    if (token) xhr.setRequestHeader('Authorization', `Bearer ${token}`);
    xhr.send(JSON.stringify(request));
  });
}

export const simpleChatApi = {
  /**
   * Send a chat message and get a response (non-streaming)
   * @param request - The chat request
   * @param signal - Optional AbortSignal for cancellation
   */
  chat: async (request: SimpleChatRequest, signal?: AbortSignal): Promise<SimpleChatResponse> => {
    const domain = String(request?.context?.domain || request?.context?.metadata?.domain || '').toLowerCase().trim();
    const base = domain === 'engineering_ops' ? ENGINEERING_CHAT_BASE : FINANCE_CHAT_BASE;
    const res = await apiClient.post(`${base}/chat`, request, { signal });
    return res.data;
  },

  /**
   * Send a chat message and stream the response using SSE
   * @param request - The chat request
   * @param onChunk - Callback for each content chunk
   * @param onDone - Callback when streaming completes
   * @param onError - Callback for errors
   * @param signal - Optional AbortSignal for cancellation
   */
  chatStream: async (
    request: SimpleChatRequest,
    onChunk: (content: string) => void,
    onDone: () => void,
    onError: (error: string) => void,
    onEvent?: (event: Record<string, any>) => void,
    signal?: AbortSignal,
  ): Promise<void> => {
    const baseUrl = normalizeApiBaseUrl(import.meta.env.VITE_API_URL || 'http://localhost:8000');
    const domain = String(request?.context?.domain || request?.context?.metadata?.domain || '').toLowerCase().trim();
    const base = domain === 'engineering_ops' ? ENGINEERING_CHAT_BASE : FINANCE_CHAT_BASE;
    const url = `${baseUrl}${base}/chat/stream`;

    // Get auth token from Supabase session (same as apiClient)
    const { data: { session } } = await supabase.auth.getSession();
    const token = session?.access_token;

    try {
      const response = await fetch(url, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Accept': 'text/event-stream',
          ...(token ? { 'Authorization': `Bearer ${token}` } : {}),
        },
        body: JSON.stringify(request),
        signal,
      });

      if (!response.ok) {
        const errorText = await response.text();
        onError(`HTTP ${response.status}: ${errorText}`);
        return;
      }

      const reader = response.body?.getReader();
      if (!reader) {
        await streamSimpleSseViaXhr({
          url,
          request,
          token: token || undefined,
          signal,
          onChunk,
          onDone,
          onError,
          onEvent,
        });
        return;
      }

      const decoder = new TextDecoder();
      let buffer = '';

      while (true) {
        const { done, value } = await reader.read();

        if (done) {
          onDone();
          break;
        }

        buffer += decoder.decode(value, { stream: true });

        // Process complete SSE messages
        const lines = buffer.split('\n');
        buffer = lines.pop() || ''; // Keep incomplete line in buffer

        for (const line of lines) {
          const trimmedLine = line.trimStart();
          if (trimmedLine.startsWith('data:')) {
            const dataStr = trimmedLine.slice(5).trimStart(); // Remove "data:" prefix (space optional)

            if (dataStr.trim() === '[DONE]') {
              onDone();
              return;
            }

            try {
              // Some SSE servers use CRLF line endings; trim to avoid JSON.parse failures.
              const data = JSON.parse(dataStr.trim());

              if (data.type === 'content' && data.content) {
                if (data.content_kind === 'reasoning') {
                  onEvent?.({ type: 'reasoning_delta', reasoning: data.content });
                  continue;
                }
                onChunk(data.content);
              } else if (data.type === 'done') {
                onDone();
                return;
              } else if (data.type === 'error') {
                onEvent?.(data);
                onError(formatStrictErrorPayload(data));
                return;
              } else {
                onEvent?.(data);
              }
            } catch (e) {
              // Skip malformed JSON
              console.warn('Failed to parse SSE data:', dataStr);
            }
          }
        }
      }
    } catch (err: any) {
      if (err.name === 'AbortError') {
        // Let caller differentiate user-cancel vs timeout and set UI state correctly.
        throw err;
      } else {
        onError(err.message || 'Streaming request failed');
      }
    }
  },
};

// =============================================================================
// GROWTH SIMPLE CHAT API (uses /api/v1/growth/chat)
// =============================================================================

export const growthSimpleChatApi = {
  /**
   * Send a chat message and get a response (non-streaming)
   */
  chat: async (request: SimpleChatRequest, signal?: AbortSignal): Promise<SimpleChatResponse> => {
    const res = await apiClient.post(`${GROWTH_CHAT_BASE}/chat`, request, { signal });
    return res.data;
  },

  /**
   * Send a chat message and stream the response using SSE
   */
  chatStream: async (
    request: SimpleChatRequest,
    onChunk: (content: string) => void,
    onDone: () => void,
    onError: (error: string) => void,
    onEvent?: (event: Record<string, any>) => void,
    signal?: AbortSignal,
  ): Promise<void> => {
    const baseUrl = normalizeApiBaseUrl(import.meta.env.VITE_API_URL || 'http://localhost:8000');
    const url = `${baseUrl}${GROWTH_CHAT_BASE}/chat/stream`;

    const { data: { session } } = await supabase.auth.getSession();
    const token = session?.access_token;

    try {
      const response = await fetch(url, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Accept': 'text/event-stream',
          ...(token ? { 'Authorization': `Bearer ${token}` } : {}),
        },
        body: JSON.stringify(request),
        signal,
      });

      if (!response.ok) {
        const errorText = await response.text();
        onError(`HTTP ${response.status}: ${errorText}`);
        return;
      }

      const reader = response.body?.getReader();
      if (!reader) {
        await streamSimpleSseViaXhr({
          url,
          request,
          token: token || undefined,
          signal,
          onChunk,
          onDone,
          onError,
          onEvent,
        });
        return;
      }

      const decoder = new TextDecoder();
      let buffer = '';

      while (true) {
        const { done, value } = await reader.read();

        if (done) {
          onDone();
          break;
        }

        buffer += decoder.decode(value, { stream: true });

        const lines = buffer.split('\n');
        buffer = lines.pop() || '';

        for (const line of lines) {
          const trimmedLine = line.trimStart();
          if (!trimmedLine.startsWith('data:')) continue;
          const dataStr = trimmedLine.slice(5).trimStart();

          if (dataStr.trim() === '[DONE]') {
            onDone();
            return;
          }

          try {
            const data = JSON.parse(dataStr.trim());
            if (data.type === 'content' && data.content) {
              if (data.content_kind === 'reasoning') {
                onEvent?.({ type: 'reasoning_delta', reasoning: data.content });
                continue;
              }
              onChunk(data.content);
            } else if (data.type === 'done') {
              onDone();
              return;
            } else if (data.type === 'error') {
              onEvent?.(data);
              onError(formatStrictErrorPayload(data));
              return;
            } else {
              onEvent?.(data);
            }
          } catch {
            // Skip malformed JSON
          }
        }
      }
    } catch (err: any) {
      if (err.name === 'AbortError') {
        // Let caller differentiate user-cancel vs timeout and set UI state correctly.
        throw err;
      } else {
        onError(err.message || 'Streaming request failed');
      }
    }
  },
};

// =============================================================================
// FINANCE CHAT UTILITIES (non-chat endpoints)
// =============================================================================

export interface FinanceSessionSummaryRequest {
  user_content: string;
  assistant_content: string;
  context?: {
    month_key?: string;
    operation_type?: string;
  };
}

export interface FinanceSessionSummaryResponse {
  success: boolean;
  title: string;
  summary: string;
  model?: string;
  error?: string;
}

export const financeChatApi = {
  sessionSummary: async (request: FinanceSessionSummaryRequest): Promise<FinanceSessionSummaryResponse> => {
    const res = await apiClient.post(`${FINANCE_CHAT_BASE}/session-summary`, request);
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
    const baseUrl = normalizeApiBaseUrl(import.meta.env.VITE_API_URL || 'http://localhost:8000');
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
// ACTION-AWARE CHAT API
// =============================================================================

export interface ActionChatRequest {
  messages: SimpleChatMessage[];
  mode: AgentMode;
  attachments?: Array<{
    id: string;
    type: string;
    name: string;
    content?: string;
  }>;
  context?: Record<string, any>;
}

export interface ExecuteActionRequest {
  action: ActionProposal;
  confirmed: boolean;
}

export interface ExecuteActionResponse {
  success: boolean;
  message?: string;
  result?: Record<string, any>;
  error?: string;
}

export const actionChatApi = {
  /**
   * Send a message with attachments that may result in action proposals
   */
  chat: async (request: ActionChatRequest): Promise<ActionChatResponse> => {
    const res = await apiClient.post(`${GROWTH_CHAT_BASE}/chat/action`, request);
    return res.data;
  },

  /**
   * Execute a confirmed action proposal
   */
  executeAction: async (request: ExecuteActionRequest): Promise<ExecuteActionResponse> => {
    const res = await apiClient.post(`${GROWTH_CHAT_BASE}/chat/action/execute`, request);
    return res.data;
  },
};

// =============================================================================
// AUTO MODE API
// =============================================================================

export interface AutoModeAttachment {
  id: string;
  type: string;
  name: string;
  content?: string;
}

export interface AutoModeRequest {
  chat_session_id: string;
  message: string;
  attachments?: AutoModeAttachment[];
  conversation_history?: SimpleChatMessage[];
}

export interface AutoModeActionProposal {
  id: string;
  action_type: string;
  title: string;
  description: string;
  target_type?: string;
  target_id?: string;
  target_name?: string;
  payload: Record<string, any>;
  confidence: number;
  reasoning: string;
  requires_confirmation: boolean;
  auto_execute_eligible: boolean;
}

export interface AutoModeExecutionStep {
  action: string;
  description: string;
  url?: string;
  element?: string;
  duration_ms?: number;
  success: boolean;
  error?: string;
}

export interface AutoModeResponse {
  success: boolean;
  intent_type: 'question' | 'browser_action' | 'code_action' | 'data_action';
  content?: string;
  action_proposal?: AutoModeActionProposal;
  session_id?: string;
  auto_execute_enabled: boolean;
  error?: string;
  model?: string;
  intent_confidence: number;
  // Direct execution results (for browser_action, code_action)
  execution_id?: string;
  thinking?: string;
  thinking_duration_ms?: number;
  steps?: AutoModeExecutionStep[];
  trace_id?: string;
  extracted_data?: Record<string, any>;
}

export interface ExecuteAutoActionRequest {
  action_id: string;
  auto_executed?: boolean;
}

export interface ExecuteAutoActionResponse {
  success: boolean;
  message?: string;
  result?: Record<string, any>;
  error?: string;
}

export interface ToggleAutoExecuteRequest {
  chat_session_id: string;
  enabled: boolean;
}

export interface ToggleAutoExecuteResponse {
  success: boolean;
  auto_execute: boolean;
  error?: string;
}

export const autoModeApi = {
  /**
   * Process a message in Auto mode with LLM intent routing
   */
  chat: async (request: AutoModeRequest): Promise<AutoModeResponse> => {
    const res = await apiClient.post(`${GROWTH_CHAT_BASE}/chat/auto`, request);
    return res.data;
  },

  /**
   * Execute an approved action
   */
  executeAction: async (request: ExecuteAutoActionRequest): Promise<ExecuteAutoActionResponse> => {
    const res = await apiClient.post(`${GROWTH_CHAT_BASE}/chat/auto/execute`, request);
    return res.data;
  },

  /**
   * Cancel a proposed action
   */
  cancelAction: async (actionId: string): Promise<ExecuteAutoActionResponse> => {
    const res = await apiClient.post(`${GROWTH_CHAT_BASE}/chat/auto/cancel`, { action_id: actionId });
    return res.data;
  },

  /**
   * Toggle auto-execute mode
   */
  toggleAutoExecute: async (request: ToggleAutoExecuteRequest): Promise<ToggleAutoExecuteResponse> => {
    const res = await apiClient.post(`${GROWTH_CHAT_BASE}/chat/auto/toggle-auto-execute`, request);
    return res.data;
  },
};

// =============================================================================
// BROWSER MODE API
// =============================================================================

export interface BrowserExecuteRequest {
  chat_session_id: string;
  message: string;
  platform?: string;
  target_url?: string;
  business_profile_id?: string;
  conversation_history?: SimpleChatMessage[];
}

export interface BrowserExecutionStep {
  action: string;
  description: string;
  url?: string;
  element?: string;
  duration_ms?: number;
  screenshot?: string;
  success: boolean;
  error?: string;
}

export interface BrowserExecuteResponse {
  success: boolean;
  status: 'pending' | 'running' | 'completed' | 'failed';
  execution_id?: string;
  vnc_url?: string;

  // Structured response fields
  content?: string;  // Clean summary for display
  thinking?: string;  // LLM reasoning (collapsible)
  thinking_duration_ms?: number;  // How long thinking took
  steps?: BrowserExecutionStep[];  // Navigation steps (collapsible)

  // Trace integration
  trace_id?: string;  // Link to full trace in Traces tab

  extracted_data?: Record<string, any>;
  error?: string;
  model?: string;
}

export interface BrowserStatusResponse {
  success: boolean;
  status: string;
  execution_id: string;
  vnc_url?: string;
  progress?: Record<string, any>;
  result?: Record<string, any>;
  error?: string;
}

export interface BrowserVncUrlResponse {
  vnc_url?: string;
  browser_service_url?: string;
  browser_service_available: boolean;
  live_view_enabled: boolean;
}

export const browserModeApi = {
  /**
   * Execute a browser automation task
   */
  execute: async (request: BrowserExecuteRequest): Promise<BrowserExecuteResponse> => {
    const res = await apiClient.post(`${GROWTH_CHAT_BASE}/chat/browser/execute`, request);
    return res.data;
  },

  /**
   * Get status of a browser execution
   */
  getStatus: async (executionId: string): Promise<BrowserStatusResponse> => {
    const res = await apiClient.get(`${GROWTH_CHAT_BASE}/chat/browser/status/${executionId}`);
    return res.data;
  },

  /**
   * Get the noVNC URL for live browser view
   */
  getVncUrl: async (): Promise<BrowserVncUrlResponse> => {
    const res = await apiClient.get(`${GROWTH_CHAT_BASE}/chat/browser/vnc-url`);
    return res.data;
  },
};

// =============================================================================
// CODE MODE API
// =============================================================================

export interface CodeExecuteRequest {
  chat_session_id: string;
  code: string;
  language?: string; // python, javascript, shell
  show_in_terminal?: boolean;
  timeout?: number;
  model?: string; // kimi-k2.5, minimax-m2.1, kimi-k2, glm-4.7
}

export interface CodeGenerateRequest {
  chat_session_id: string;
  prompt: string;
  language?: string;
  execute?: boolean;
  show_in_terminal?: boolean;
  timeout?: number;
  model?: string;
  // File content for analysis (from attachments)
  file_content?: string;
  file_name?: string;
}

export interface CodeExecuteResponse {
  success: boolean;
  output?: string;
  error?: string;
  exit_code?: number;
  language?: string;
  duration_ms?: number;
  execution_id?: string;
  generated_code?: string;
  model_used?: string;
}

export interface CodeModelsResponse {
  default: string;
  models: Record<string, {
    id: string;
    name: string;
    description: string;
  }>;
}

export const codeModeApi = {
  /**
   * Execute code directly
   */
  execute: async (request: CodeExecuteRequest): Promise<CodeExecuteResponse> => {
    const res = await apiClient.post(`${GROWTH_CHAT_BASE}/chat/code/execute`, request);
    return res.data;
  },

  /**
   * Generate code from natural language and optionally execute
   */
  generate: async (request: CodeGenerateRequest): Promise<CodeExecuteResponse> => {
    const res = await apiClient.post(`${GROWTH_CHAT_BASE}/chat/code/generate`, request);
    return res.data;
  },

  /**
   * Get available models for code generation
   */
  getModels: async (): Promise<CodeModelsResponse> => {
    const res = await apiClient.get(`${GROWTH_CHAT_BASE}/chat/code/models`);
    return res.data;
  },
};

// =============================================================================
// COMBINED EXPORT
// =============================================================================

export const agentChatApi = {
  sessions: chatSessionsApi,
  messages: chatMessagesApi,
  agents: agentsApi,
  createStream: createChatStream,
  actions: actionChatApi,
  autoMode: autoModeApi,
  browser: browserModeApi,
  code: codeModeApi,
};

export default agentChatApi;
