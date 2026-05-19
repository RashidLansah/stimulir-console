/**
 * Agent Chat API Client
 * Handles communication with the agent chat backend
 */

import apiClient from './client';
import { normalizeApiBaseUrl } from './base-url';
import { fetchStartupJson } from './startup-auth';
import { supabase } from '../supabase';
import { getRuntimeSession, getSessionSafely } from '../auth/runtime-session';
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
  ActionProposal,
  ActionChatResponse,
} from '../types/agent-chat';

const AGENT_CHAT_BASE = '/api/v1/agent-chat';
const GROWTH_CHAT_BASE = '/api/v1/growth';
const FINANCE_CHAT_BASE = '/api/v1/finance-chat';
const ENGINEERING_CHAT_BASE = '/api/v1/engineering-chat';
const CHAT_SESSIONS_BASE = '/api/v1/chat-sessions';
const CHAT_RUNS_BASE = '/api/v1/chat-runs';
const CHAT_SESSION_RESTORE_TIMEOUT_MS = 4_000;
const UUID_SESSION_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

function isPersistedChatUuid(value: string): boolean {
  return UUID_SESSION_RE.test(String(value || '').trim());
}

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

export type ChatRunStatus =
  | 'queued'
  | 'running'
  | 'stopping'
  | 'stopped'
  | 'cancelled'
  | 'completed'
  | 'failed';

export interface ChatRun {
  id: string;
  session_key: string;
  domain: 'finance' | 'growth' | 'engineering' | string;
  mode: AgentMode;
  status: ChatRunStatus;
  queue_position: number;
  business_profile_id?: string | null;
  parent_run_id?: string | null;
  branch_id?: string | null;
  reply_to_message_id?: string | null;
  edited_from_message_id?: string | null;
  stop_requested: boolean;
  error_message?: string | null;
  latest_user_message?: string | null;
  metadata?: Record<string, any> | null;
  created_at?: string | null;
  started_at?: string | null;
  updated_at?: string | null;
  completed_at?: string | null;
}

export interface ChatRunEvent {
  id: string;
  run_id: string;
  seq: number;
  event_type: string;
  payload: Record<string, any>;
  created_at?: string | null;
}

export function formatStrictErrorPayload(payload: Record<string, any>): string {
  const nested = payload?.data && typeof payload.data === 'object' ? payload.data : {};
  const message = String(payload?.error || nested?.error || 'Unknown error');
  const code = String(payload?.error_code || nested?.error_code || '').trim();
  const traceId = String(payload?.trace_id || nested?.trace_id || '').trim();
  const failuresSource = Array.isArray(payload?.quality_failures)
    ? payload.quality_failures
    : Array.isArray(nested?.quality_failures)
    ? nested.quality_failures
    : [];
  const failures = failuresSource.map((v: any) => String(v)).filter(Boolean);

  const lines = [message];
  if (code) lines.push(`code: ${code}`);
  if (traceId) lines.push(`trace: ${traceId}`);
  if (failures.length > 0) lines.push(`quality: ${failures.join(', ')}`);
  return lines.join('\n');
}

function extractStreamText(data: Record<string, any>): string {
  const nested = data?.data && typeof data.data === 'object' ? data.data : {};
  const topLevel = typeof data.content === 'string' ? data.content : typeof data.delta === 'string' ? data.delta : '';
  if (topLevel) return topLevel;
  if (typeof nested.content === 'string') return nested.content;
  if (typeof nested.delta === 'string') return nested.delta;
  return '';
}

function extractStreamContentKind(data: Record<string, any>): string {
  const nested = data?.data && typeof data.data === 'object' ? data.data : {};
  const explicitKind = String(
    data.content_kind ||
    data.content_type ||
    nested.content_kind ||
    nested.content_type ||
    ''
  ).trim().toLowerCase();
  if (explicitKind === 'analysis') return 'reasoning';
  if (explicitKind) return explicitKind;

  if (typeof data.reasoning === 'string' || typeof nested.reasoning === 'string') {
    return 'reasoning';
  }

  const nestedType = String(nested.type || '').trim().toLowerCase();
  if (nestedType === 'reasoning' || nestedType === 'analysis') return 'reasoning';
  return '';
}

type SseDispatchResult = 'continue' | 'done' | 'error';

interface SseParseState {
  lineBuffer: string;
  eventName: string;
  dataLines: string[];
}

function createSseParseState(): SseParseState {
  return {
    lineBuffer: '',
    eventName: '',
    dataLines: [],
  };
}

function consumeSseChunk(
  chunk: string,
  state: SseParseState,
  dispatchData: (dataStr: string, eventName?: string) => SseDispatchResult
): SseDispatchResult {
  state.lineBuffer += chunk;
  let cursor = 0;

  const flushFrame = (): SseDispatchResult => {
    if (!state.dataLines.length) {
      state.eventName = '';
      return 'continue';
    }
    const payload = state.dataLines.join('\n');
    const eventName = state.eventName || undefined;
    state.dataLines = [];
    state.eventName = '';
    return dispatchData(payload, eventName);
  };

  while (true) {
    const newlineIndex = state.lineBuffer.indexOf('\n', cursor);
    if (newlineIndex < 0) break;
    let line = state.lineBuffer.slice(cursor, newlineIndex);
    cursor = newlineIndex + 1;
    if (line.endsWith('\r')) line = line.slice(0, -1);

    if (line === '') {
      const result = flushFrame();
      if (result !== 'continue') {
        state.lineBuffer = state.lineBuffer.slice(cursor);
        return result;
      }
      continue;
    }

    if (line.startsWith(':')) {
      continue;
    }

    const colonIdx = line.indexOf(':');
    const field = colonIdx >= 0 ? line.slice(0, colonIdx) : line;
    let value = colonIdx >= 0 ? line.slice(colonIdx + 1) : '';
    if (value.startsWith(' ')) value = value.slice(1);

    if (field === 'event') {
      state.eventName = value;
      continue;
    }
    if (field === 'data') {
      state.dataLines.push(value);
      continue;
    }
  }

  state.lineBuffer = state.lineBuffer.slice(cursor);
  return 'continue';
}

function flushSseState(
  state: SseParseState,
  dispatchData: (dataStr: string, eventName?: string) => SseDispatchResult
): SseDispatchResult {
  return consumeSseChunk('\n\n', state, dispatchData);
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
        onError('Streaming unavailable: response body reader not available on this platform.');
        return;
      }

      const decoder = new TextDecoder();
      const sseState = createSseParseState();

      const extractCompletedText = (data: Record<string, any>): string => {
        const direct = typeof data.content === 'string' ? data.content : '';
        if (direct.trim()) return direct;

        const item = data?.data?.item || data?.item;
        const contentItems = Array.isArray(item?.content) ? item.content : [];
        const textParts = contentItems
          .map((part: Record<string, any>) => {
            if (typeof part?.text === 'string') return part.text;
            if (typeof part?.content === 'string') return part.content;
            return '';
          })
          .filter((part: string) => part.length > 0);

        return textParts.join('');
      };

      const dispatchDataLine = (dataStr: string, eventName?: string): SseDispatchResult => {
        if (dataStr.trim() === '[DONE]') {
          onDone();
          return 'done';
        }

        try {
          const parsed = JSON.parse(dataStr.trim());
          const data =
            eventName && (!parsed || typeof parsed !== 'object' || !String((parsed as Record<string, any>).type || '').trim())
              ? { ...(parsed as Record<string, any>), type: eventName }
              : parsed;

          if (data.type === 'content' || data.type === 'message_delta' || data.type === 'item.delta') {
            const text = extractStreamText(data);
            if (!text) return 'continue';
            if (extractStreamContentKind(data) === 'reasoning') {
              onEvent?.({ type: 'reasoning_delta', reasoning: text });
              return 'continue';
            }
            if (text) onChunk(text);
            onEvent?.(data);
            return 'continue';
          }
          if (data.type === 'done') {
            onDone();
            return 'done';
          }
          if (data.type === 'item.completed' || data.type === 'message_complete') {
            const completedContent = extractCompletedText(data);
            onEvent?.({
              ...data,
              content: completedContent,
            });
            return 'continue';
          }
          if (data.type === 'error') {
            onEvent?.(data);
            onError(formatStrictErrorPayload(data));
            return 'error';
          }

          onEvent?.(data);
          return 'continue';
        } catch {
          return 'continue';
        }
      };

      while (true) {
        const { done, value } = await reader.read();

        if (done) {
          const terminal = flushSseState(sseState, dispatchDataLine);
          if (terminal === 'done' || terminal === 'error') return;
          onDone();
          break;
        }

        const terminal = consumeSseChunk(
          decoder.decode(value, { stream: true }),
          sseState,
          dispatchDataLine
        );
        if (terminal === 'done' || terminal === 'error') return;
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
        onError('Streaming unavailable: response body reader not available on this platform.');
        return;
      }

      const decoder = new TextDecoder();
      const sseState = createSseParseState();

      const extractCompletedText = (data: Record<string, any>): string => {
        const direct = typeof data.content === 'string' ? data.content : '';
        if (direct.trim()) return direct;

        const item = data?.data?.item || data?.item;
        const contentItems = Array.isArray(item?.content) ? item.content : [];
        const textParts = contentItems
          .map((part: Record<string, any>) => {
            if (typeof part?.text === 'string') return part.text;
            if (typeof part?.content === 'string') return part.content;
            return '';
          })
          .filter((part: string) => part.length > 0);

        return textParts.join('');
      };

      const dispatchDataLine = (dataStr: string, eventName?: string): SseDispatchResult => {
        if (dataStr.trim() === '[DONE]') {
          onDone();
          return 'done';
        }

        try {
          const parsed = JSON.parse(dataStr.trim());
          const data =
            eventName && (!parsed || typeof parsed !== 'object' || !String((parsed as Record<string, any>).type || '').trim())
              ? { ...(parsed as Record<string, any>), type: eventName }
              : parsed;
          if (data.type === 'content' || data.type === 'message_delta' || data.type === 'item.delta') {
            const text = extractStreamText(data);
            if (!text) return 'continue';
            if (extractStreamContentKind(data) === 'reasoning') {
              onEvent?.({ type: 'reasoning_delta', reasoning: text });
              return 'continue';
            }
            if (text) onChunk(text);
            onEvent?.(data);
            return 'continue';
          }
          if (data.type === 'done') {
            onDone();
            return 'done';
          }
          if (data.type === 'item.completed' || data.type === 'message_complete') {
            const completedContent = extractCompletedText(data);
            onEvent?.({
              ...data,
              content: completedContent,
            });
            return 'continue';
          }
          if (data.type === 'error') {
            onEvent?.(data);
            onError(formatStrictErrorPayload(data));
            return 'error';
          }
          onEvent?.(data);
          return 'continue';
        } catch {
          return 'continue';
        }
      };

      while (true) {
        const { done, value } = await reader.read();

        if (done) {
          const terminal = flushSseState(sseState, dispatchDataLine);
          if (terminal === 'done' || terminal === 'error') return;
          onDone();
          break;
        }

        const terminal = consumeSseChunk(
          decoder.decode(value, { stream: true }),
          sseState,
          dispatchDataLine
        );
        if (terminal === 'done' || terminal === 'error') return;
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
// DURABLE CHAT RUNS API
// =============================================================================

export const chatRunsApi = {
  create: async (request: {
    session_key: string;
    domain: 'finance' | 'growth' | 'engineering' | string;
    mode: AgentMode;
    messages: SimpleChatMessage[];
    context?: Record<string, any>;
    metadata?: Record<string, any>;
  }): Promise<ChatRun> => {
    const res = await apiClient.post(CHAT_RUNS_BASE, request);
    return res.data;
  },

  list: async (params?: {
    session_key?: string;
    status?: string;
    limit?: number;
  }): Promise<ChatRun[]> => {
    const res = await apiClient.get(CHAT_RUNS_BASE, { params });
    return res.data || [];
  },

  get: async (runId: string): Promise<ChatRun> => {
    const res = await apiClient.get(`${CHAT_RUNS_BASE}/${encodeURIComponent(runId)}`);
    return res.data;
  },

  stop: async (runId: string): Promise<ChatRun> => {
    const res = await apiClient.post(`${CHAT_RUNS_BASE}/${encodeURIComponent(runId)}/stop`);
    return res.data;
  },

  updateQueued: async (
    runId: string,
    request: {
      messages?: SimpleChatMessage[];
      context?: Record<string, any>;
      metadata?: Record<string, any>;
    },
  ): Promise<ChatRun> => {
    const res = await apiClient.patch(`${CHAT_RUNS_BASE}/${encodeURIComponent(runId)}`, request);
    return res.data;
  },

  advance: async (runId: string): Promise<ChatRun> => {
    const res = await apiClient.post(`${CHAT_RUNS_BASE}/${encodeURIComponent(runId)}/advance`);
    return res.data;
  },

  deleteQueued: async (runId: string): Promise<ChatRun> => {
    const res = await apiClient.delete(`${CHAT_RUNS_BASE}/${encodeURIComponent(runId)}`);
    return res.data;
  },

  events: async (runId: string, afterSeq = 0): Promise<ChatRunEvent[]> => {
    const res = await apiClient.get(`${CHAT_RUNS_BASE}/${encodeURIComponent(runId)}/events`, {
      params: { after_seq: afterSeq },
    });
    return res.data || [];
  },

  streamEvents: async (
    runId: string,
    options: {
      afterSeq?: number;
      signal?: AbortSignal;
      onEvent: (event: ChatRunEvent) => void;
      onDone?: () => void;
      onError?: (error: string) => void;
    },
  ): Promise<void> => {
    const cleanRunId = encodeURIComponent(String(runId || '').trim());
    if (!cleanRunId) return;
    const baseUrl = normalizeApiBaseUrl(import.meta.env.VITE_API_URL || 'http://localhost:8000');
    const afterSeq = Math.max(0, Number(options.afterSeq || 0));
    const session = getRuntimeSession() ?? await getSessionSafely(1_500);
    const token = String(session?.access_token || '').trim();
    const response = await fetch(
      `${baseUrl}${CHAT_RUNS_BASE}/${cleanRunId}/events/stream?after_seq=${afterSeq}`,
      {
        method: 'GET',
        headers: {
          Accept: 'text/event-stream',
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        signal: options.signal,
      },
    );
    if (!response.ok) {
      const errorText = await response.text().catch(() => '');
      const message = `HTTP ${response.status}${errorText ? `: ${errorText}` : ''}`;
      options.onError?.(message);
      return;
    }
    const reader = response.body?.getReader();
    if (!reader) {
      options.onError?.('Streaming unavailable: response body reader not available on this platform.');
      return;
    }

    const decoder = new TextDecoder();
    const sseState = createSseParseState();
    const dispatchDataLine = (dataStr: string): SseDispatchResult => {
      if (dataStr.trim() === '[DONE]') {
        options.onDone?.();
        return 'done';
      }
      try {
        const parsed = JSON.parse(dataStr.trim()) as ChatRunEvent;
        if (parsed && typeof parsed === 'object' && parsed.run_id) {
          options.onEvent(parsed);
        }
      } catch {
        return 'continue';
      }
      return 'continue';
    };

    while (true) {
      const { done, value } = await reader.read();
      if (done) {
        flushSseState(sseState, dispatchDataLine);
        options.onDone?.();
        return;
      }
      const terminal = consumeSseChunk(
        decoder.decode(value, { stream: true }),
        sseState,
        dispatchDataLine,
      );
      if (terminal === 'done' || terminal === 'error') return;
    }
  },
};

// =============================================================================
// SESSIONS API
// =============================================================================

export const chatSessionsApi = {
  /**
   * Load a persisted Context Studio session by the external chat session key.
   * This is the durable trace-backed restore path for simple-mode local sessions.
   */
  getByKey: async (sessionKey: string): Promise<ChatSession> => {
    const encoded = encodeURIComponent(sessionKey);
    const restorePath = isPersistedChatUuid(sessionKey)
      ? `/api/v1/chat-sessions/frontend/${encoded}`
      : `/api/v1/chat-sessions/by-key/${encoded}`;
    const session = getRuntimeSession() ?? await getSessionSafely(1_500);
    const accessToken = String(session?.access_token || '').trim();
    if (!accessToken) {
      throw new Error('Missing auth session for chat session restore');
    }

    const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
    const timeoutId = controller
      ? window.setTimeout(() => controller.abort(), CHAT_SESSION_RESTORE_TIMEOUT_MS)
      : null;

    try {
      return await fetchStartupJson<ChatSession>({
        path: restorePath,
        accessToken,
        signal: controller?.signal,
      });
    } finally {
      if (timeoutId) {
        window.clearTimeout(timeoutId);
      }
    }
  },

  /**
   * List all chat sessions for the current user
   */
  list: async (params?: {
    domain?: string;
    business_profile_id?: string;
    month_key?: string;
    limit?: number;
    offset?: number;
  }): Promise<ChatSessionSummary[]> => {
    const res = await apiClient.get(CHAT_SESSIONS_BASE, { params });
    return (res.data || []).map((row: any) => ({
      id: String(row.id || ''),
      mode: 'chat' as AgentMode,
      title: String(row.title || 'AI Chat'),
      status: 'active',
      messageCount: Number(row.message_count || row.messageCount || 0),
      lastMessage: String(row.summary || '').trim() || undefined,
      createdAt: String(row.created_at || row.createdAt || new Date().toISOString()),
      updatedAt: String(row.updated_at || row.updatedAt || row.created_at || new Date().toISOString()),
    }));
  },

  /**
   * Get a specific chat session with messages
   */
  get: async (sessionId: string): Promise<ChatSession> => {
    const encoded = encodeURIComponent(sessionId);
    const path = isPersistedChatUuid(sessionId)
      ? `${CHAT_SESSIONS_BASE}/frontend/${encoded}`
      : `${CHAT_SESSIONS_BASE}/by-key/${encoded}`;
    const res = await apiClient.get(path);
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
    const encoded = encodeURIComponent(sessionId);
    await apiClient.delete(`${CHAT_SESSIONS_BASE}/by-key/${encoded}`);
  },

  persistArtifact: async (
    sessionId: string,
    payload: {
      messageId: string;
      artifactId: string;
      title: string;
      type: string;
      content: string;
    }
  ): Promise<ChatMessage> => {
    const encoded = encodeURIComponent(sessionId);
    const path = isPersistedChatUuid(sessionId)
      ? `${CHAT_SESSIONS_BASE}/frontend/${encoded}/artifacts`
      : `${CHAT_SESSIONS_BASE}/by-key/${encoded}/artifacts`;
    const res = await apiClient.post(path, payload);
    return res.data?.message;
  },

  editMessage: async (
    sessionId: string,
    messageId: string,
    payload: { content: string }
  ): Promise<{
    session: ChatSession;
    message?: ChatMessage | null;
    branchId: string;
    replyToMessageId?: string | null;
    editedFromMessageId?: string | null;
  }> => {
    const encodedSession = encodeURIComponent(sessionId);
    const encodedMessage = encodeURIComponent(messageId);
    const path = isPersistedChatUuid(sessionId)
      ? `${CHAT_SESSIONS_BASE}/frontend/${encodedSession}/messages/${encodedMessage}/edit`
      : `${CHAT_SESSIONS_BASE}/by-key/${encodedSession}/messages/${encodedMessage}/edit`;
    const res = await apiClient.post(path, payload);
    return res.data;
  },

  regenerateMessage: async (
    sessionId: string,
    messageId: string,
  ): Promise<{
    session: ChatSession;
    branchId: string;
    replyToMessageId?: string | null;
    regeneratedFromMessageId?: string | null;
  }> => {
    const encodedSession = encodeURIComponent(sessionId);
    const encodedMessage = encodeURIComponent(messageId);
    const path = isPersistedChatUuid(sessionId)
      ? `${CHAT_SESSIONS_BASE}/frontend/${encodedSession}/messages/${encodedMessage}/regenerate`
      : `${CHAT_SESSIONS_BASE}/by-key/${encodedSession}/messages/${encodedMessage}/regenerate`;
    const res = await apiClient.post(path, {});
    return res.data;
  },

  selectMessageVersion: async (sessionId: string, messageId: string): Promise<ChatSession> => {
    const encodedSession = encodeURIComponent(sessionId);
    const encodedMessage = encodeURIComponent(messageId);
    const path = isPersistedChatUuid(sessionId)
      ? `${CHAT_SESSIONS_BASE}/frontend/${encodedSession}/messages/${encodedMessage}/select-version`
      : `${CHAT_SESSIONS_BASE}/by-key/${encodedSession}/messages/${encodedMessage}/select-version`;
    const res = await apiClient.post(path);
    return res.data;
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

export const financeActionChatApi = {
  chat: async (request: ActionChatRequest): Promise<ActionChatResponse> => {
    const res = await apiClient.post(`${FINANCE_CHAT_BASE}/chat/action`, request);
    return res.data;
  },

  executeAction: async (request: ExecuteActionRequest): Promise<ExecuteActionResponse> => {
    const res = await apiClient.post(`${FINANCE_CHAT_BASE}/chat/action/execute`, request);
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
  model?: string; // MiniMaxAI/MiniMax-M2.5, minimax-m2.1, kimi-k2.5(alias), kimi-k2(alias), glm-4.7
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
