/**
 * Browser Worker API Client
 * Handles durable browser sessions with persistent context
 */

import apiClient from './client';
import type {
  BrowserSession,
  BrowserSessionSummary,
  BrowserAction,
  BrowserActionType,
  BrowserContext,
  BrowserStreamEvent,
  CreateBrowserSessionRequest,
  CreateBrowserSessionResponse,
  ExecuteBrowserActionRequest,
  ExecuteBrowserActionResponse,
  SaveBrowserContextRequest,
  SaveBrowserContextResponse,
} from '../types/browser-worker';

const BROWSER_WORKER_BASE = '/api/v1/browser-worker';

// =============================================================================
// SESSIONS API
// =============================================================================

export const browserSessionsApi = {
  /**
   * List all browser sessions for the current user
   */
  list: async (params?: {
    chatSessionId?: string;
    status?: string;
    limit?: number;
  }): Promise<BrowserSessionSummary[]> => {
    const res = await apiClient.get(`${BROWSER_WORKER_BASE}/sessions`, { params });
    return res.data;
  },

  /**
   * Get a specific browser session
   */
  get: async (sessionId: string): Promise<BrowserSession> => {
    const res = await apiClient.get(`${BROWSER_WORKER_BASE}/sessions/${sessionId}`);
    return res.data;
  },

  /**
   * Create a new browser session
   */
  create: async (data: CreateBrowserSessionRequest): Promise<CreateBrowserSessionResponse> => {
    const res = await apiClient.post(`${BROWSER_WORKER_BASE}/sessions`, data);
    return res.data;
  },

  /**
   * Close a browser session
   */
  close: async (sessionId: string, saveContext = true): Promise<void> => {
    await apiClient.post(`${BROWSER_WORKER_BASE}/sessions/${sessionId}/close`, { save_context: saveContext });
  },

  /**
   * Keep session alive (heartbeat)
   */
  keepAlive: async (sessionId: string): Promise<{ expiresAt: string }> => {
    const res = await apiClient.post(`${BROWSER_WORKER_BASE}/sessions/${sessionId}/keepalive`);
    return res.data;
  },

  /**
   * Get current screenshot
   */
  getScreenshot: async (sessionId: string): Promise<{ screenshot: string; timestamp: string }> => {
    const res = await apiClient.get(`${BROWSER_WORKER_BASE}/sessions/${sessionId}/screenshot`);
    return res.data;
  },
};

// =============================================================================
// ACTIONS API
// =============================================================================

export const browserActionsApi = {
  /**
   * Execute an action in the browser session
   */
  execute: async (data: ExecuteBrowserActionRequest): Promise<ExecuteBrowserActionResponse> => {
    const res = await apiClient.post(`${BROWSER_WORKER_BASE}/actions`, data);
    return res.data;
  },

  /**
   * Get action status
   */
  getStatus: async (actionId: string): Promise<BrowserAction> => {
    const res = await apiClient.get(`${BROWSER_WORKER_BASE}/actions/${actionId}`);
    return res.data;
  },

  /**
   * Cancel a running action
   */
  cancel: async (actionId: string): Promise<void> => {
    await apiClient.post(`${BROWSER_WORKER_BASE}/actions/${actionId}/cancel`);
  },

  // Convenience methods
  navigate: async (sessionId: string, url: string): Promise<ExecuteBrowserActionResponse> => {
    return browserActionsApi.execute({
      sessionId,
      action: { type: 'navigate', params: { url } },
    });
  },

  click: async (sessionId: string, selector: string): Promise<ExecuteBrowserActionResponse> => {
    return browserActionsApi.execute({
      sessionId,
      action: { type: 'click', params: { selector } },
    });
  },

  type: async (sessionId: string, selector: string, text: string): Promise<ExecuteBrowserActionResponse> => {
    return browserActionsApi.execute({
      sessionId,
      action: { type: 'type', params: { selector, text } },
    });
  },

  extract: async (
    sessionId: string,
    extractType: string,
    selector?: string
  ): Promise<ExecuteBrowserActionResponse> => {
    return browserActionsApi.execute({
      sessionId,
      action: { type: 'extract', params: { extractType, selector } },
    });
  },

  screenshot: async (sessionId: string, fullPage = false): Promise<ExecuteBrowserActionResponse> => {
    return browserActionsApi.execute({
      sessionId,
      action: { type: 'screenshot', params: { fullPage } },
    });
  },
};

// =============================================================================
// CONTEXT API
// =============================================================================

export const browserContextApi = {
  /**
   * Save browser context for later restoration
   */
  save: async (data: SaveBrowserContextRequest): Promise<SaveBrowserContextResponse> => {
    const res = await apiClient.post(`${BROWSER_WORKER_BASE}/context/save`, data);
    return res.data;
  },

  /**
   * List saved contexts
   */
  list: async (): Promise<Array<{
    id: string;
    name?: string;
    domains: string[];
    savedAt: string;
  }>> => {
    const res = await apiClient.get(`${BROWSER_WORKER_BASE}/context`);
    return res.data;
  },

  /**
   * Delete a saved context
   */
  delete: async (contextId: string): Promise<void> => {
    await apiClient.delete(`${BROWSER_WORKER_BASE}/context/${contextId}`);
  },

  /**
   * Get authenticated domains from storage
   */
  getAuthenticatedDomains: async (): Promise<string[]> => {
    const res = await apiClient.get(`${BROWSER_WORKER_BASE}/context/authenticated-domains`);
    return res.data;
  },
};

// =============================================================================
// WEBSOCKET STREAMING
// =============================================================================

export interface BrowserStreamOptions {
  sessionId: string;
  onEvent: (event: BrowserStreamEvent) => void;
  onScreenshot?: (screenshot: string) => void;
  onConnect?: () => void;
  onDisconnect?: () => void;
  onError?: (error: string) => void;
  autoReconnect?: boolean;
}

/**
 * Create a WebSocket connection for browser session streaming
 */
export function createBrowserStream(options: BrowserStreamOptions): {
  connect: () => void;
  disconnect: () => void;
  isConnected: () => boolean;
} {
  const {
    sessionId,
    onEvent,
    onScreenshot,
    onConnect,
    onDisconnect,
    onError,
    autoReconnect = true,
  } = options;

  let ws: WebSocket | null = null;
  let reconnectAttempts = 0;
  let reconnectTimeout: NodeJS.Timeout | null = null;
  let intentionalClose = false;

  const getWebSocketUrl = (): string => {
    const browserServiceUrl = import.meta.env.VITE_GROWTH_BROWSER_SERVICE_URL || 'http://localhost:8889';
    const wsUrl = browserServiceUrl.replace('http://', 'ws://').replace('https://', 'wss://');
    return `${wsUrl}/ws/browser-session/${sessionId}`;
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
        if (event.data === 'ping') {
          ws?.send('pong');
          return;
        }
        
        try {
          const streamEvent: BrowserStreamEvent = JSON.parse(event.data);
          onEvent(streamEvent);
          
          // Extract screenshot if present
          if (streamEvent.data.screenshot) {
            onScreenshot?.(streamEvent.data.screenshot);
          }
        } catch (err) {
          console.error('Failed to parse browser stream event:', err);
        }
      };

      ws.onerror = () => {
        onError?.('Connection error');
      };

      ws.onclose = () => {
        onDisconnect?.();
        
        if (!intentionalClose && autoReconnect && reconnectAttempts < 5) {
          reconnectAttempts++;
          const delay = Math.min(1000 * Math.pow(2, reconnectAttempts), 30000);
          reconnectTimeout = setTimeout(connect, delay);
        }
      };
    } catch (err) {
      onError?.('Failed to connect');
    }
  };

  const disconnect = () => {
    intentionalClose = true;
    if (reconnectTimeout) {
      clearTimeout(reconnectTimeout);
    }
    ws?.close();
    ws = null;
  };

  const isConnected = () => ws?.readyState === WebSocket.OPEN;

  return { connect, disconnect, isConnected };
}

// =============================================================================
// COMBINED EXPORT
// =============================================================================

export const browserWorkerApi = {
  sessions: browserSessionsApi,
  actions: browserActionsApi,
  context: browserContextApi,
  createStream: createBrowserStream,
};

export default browserWorkerApi;
