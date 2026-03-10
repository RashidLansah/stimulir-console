/**
 * Developer Worker API Client
 * Handles containerized code/ops agent sessions
 */

import apiClient from './client';
import { normalizeApiBaseUrl } from './base-url';
import type {
  DevSession,
  DevSessionSummary,
  DevAction,
  DevActionType,
  DevEnvironment,
  DevStreamEvent,
  FileInfo,
  FileContent,
  FileSearchResult,
  CreateDevSessionRequest,
  CreateDevSessionResponse,
  ExecuteDevActionRequest,
  ExecuteDevActionResponse,
  EditFileAction,
  DevCapabilities,
} from '../types/developer-worker';

const DEV_WORKER_BASE = '/api/v1/developer-worker';

// =============================================================================
// DISPATCH API
// =============================================================================

export interface DispatchTaskResponse {
  success: boolean;
  taskId: string;
  status: string;
  sessionId: string;
  sandboxSessionId: string;
  isNewSession: boolean;
  githubRepo: { owner: string; name: string; clone_path: string } | null;
}

export const devDispatchApi = {
  /**
   * Dispatch a pending engineering_linear_issue task to the sandbox agent (opencode).
   * Atomically moves the task from pending → leased and bootstraps the sandbox session.
   */
  dispatchTask: async (taskId: string, businessProfileId: string): Promise<DispatchTaskResponse> => {
    const res = await apiClient.post(`${DEV_WORKER_BASE}/dispatch-task`, {
      taskId,
      businessProfileId,
    });
    return res.data;
  },
};

// =============================================================================
// SESSIONS API
// =============================================================================

export const devSessionsApi = {
  /**
   * List all developer sessions for the current user
   */
  list: async (params?: {
    chatSessionId?: string;
    status?: string;
    limit?: number;
  }): Promise<DevSessionSummary[]> => {
    const res = await apiClient.get(`${DEV_WORKER_BASE}/sessions`, { params });
    return res.data;
  },

  /**
   * Get a specific developer session
   */
  get: async (sessionId: string): Promise<DevSession> => {
    const res = await apiClient.get(`${DEV_WORKER_BASE}/sessions/${sessionId}`);
    return res.data;
  },

  /**
   * Create a new developer session
   */
  create: async (data: CreateDevSessionRequest): Promise<CreateDevSessionResponse> => {
    const res = await apiClient.post(`${DEV_WORKER_BASE}/sessions`, data);
    return res.data;
  },

  /**
   * Terminate a developer session
   */
  terminate: async (sessionId: string): Promise<void> => {
    await apiClient.post(`${DEV_WORKER_BASE}/sessions/${sessionId}/terminate`);
  },

  /**
   * Keep session alive (heartbeat)
   */
  keepAlive: async (sessionId: string): Promise<{ expiresAt: string }> => {
    const res = await apiClient.post(`${DEV_WORKER_BASE}/sessions/${sessionId}/keepalive`);
    return res.data;
  },

  /**
   * Get session environment info
   */
  getEnvironment: async (sessionId: string): Promise<DevEnvironment> => {
    const res = await apiClient.get(`${DEV_WORKER_BASE}/sessions/${sessionId}/environment`);
    return res.data;
  },
};

// =============================================================================
// ACTIONS API
// =============================================================================

export const devActionsApi = {
  /**
   * Execute an action in the developer session
   */
  execute: async (data: ExecuteDevActionRequest): Promise<ExecuteDevActionResponse> => {
    const res = await apiClient.post(`${DEV_WORKER_BASE}/actions`, data);
    return res.data;
  },

  /**
   * Get action status
   */
  getStatus: async (actionId: string): Promise<DevAction> => {
    const res = await apiClient.get(`${DEV_WORKER_BASE}/actions/${actionId}`);
    return res.data;
  },

  /**
   * Cancel a running action
   */
  cancel: async (actionId: string): Promise<void> => {
    await apiClient.post(`${DEV_WORKER_BASE}/actions/${actionId}/cancel`);
  },

  /**
   * Get action output (for long-running commands)
   */
  getOutput: async (actionId: string, offset = 0): Promise<{ output: string; isComplete: boolean }> => {
    const res = await apiClient.get(`${DEV_WORKER_BASE}/actions/${actionId}/output`, {
      params: { offset },
    });
    return res.data;
  },

  // Convenience methods
  runCommand: async (
    sessionId: string,
    command: string,
    options?: { cwd?: string; timeout?: number; env?: Record<string, string> }
  ): Promise<ExecuteDevActionResponse> => {
    return devActionsApi.execute({
      sessionId,
      action: {
        type: 'run_command',
        params: { command, ...options },
      },
    });
  },

  writeFile: async (sessionId: string, path: string, content: string): Promise<ExecuteDevActionResponse> => {
    return devActionsApi.execute({
      sessionId,
      action: {
        type: 'write_file',
        params: { path, content, createDirs: true },
      },
    });
  },

  readFile: async (sessionId: string, path: string): Promise<ExecuteDevActionResponse> => {
    return devActionsApi.execute({
      sessionId,
      action: {
        type: 'read_file',
        params: { path },
      },
    });
  },

  editFile: async (
    sessionId: string,
    path: string,
    edits: EditFileAction['params']['edits']
  ): Promise<ExecuteDevActionResponse> => {
    return devActionsApi.execute({
      sessionId,
      action: {
        type: 'edit_file',
        params: { path, edits },
      },
    });
  },

  deleteFile: async (sessionId: string, path: string): Promise<ExecuteDevActionResponse> => {
    return devActionsApi.execute({
      sessionId,
      action: {
        type: 'delete_file',
        params: { path },
      },
    });
  },

  listFiles: async (
    sessionId: string,
    path: string,
    options?: { recursive?: boolean; pattern?: string; maxDepth?: number }
  ): Promise<ExecuteDevActionResponse> => {
    return devActionsApi.execute({
      sessionId,
      action: {
        type: 'list_files',
        params: { path, ...options },
      },
    });
  },

  searchFiles: async (
    sessionId: string,
    pattern: string,
    options?: { path?: string; include?: string; exclude?: string }
  ): Promise<ExecuteDevActionResponse> => {
    return devActionsApi.execute({
      sessionId,
      action: {
        type: 'search_files',
        params: { pattern, ...options },
      },
    });
  },

  // Git operations
  gitStatus: async (sessionId: string): Promise<ExecuteDevActionResponse> => {
    return devActionsApi.execute({
      sessionId,
      action: {
        type: 'git_status',
        params: {},
      },
    });
  },

  gitCommit: async (sessionId: string, message: string, files?: string[]): Promise<ExecuteDevActionResponse> => {
    return devActionsApi.execute({
      sessionId,
      action: {
        type: 'git_commit',
        params: { message, files },
      },
    });
  },

  // Package manager operations
  npmInstall: async (sessionId: string, packages?: string[]): Promise<ExecuteDevActionResponse> => {
    return devActionsApi.execute({
      sessionId,
      action: {
        type: 'npm_install',
        params: { packages },
      },
    });
  },

  npmRun: async (sessionId: string, script: string): Promise<ExecuteDevActionResponse> => {
    return devActionsApi.execute({
      sessionId,
      action: {
        type: 'npm_run',
        params: { script },
      },
    });
  },

  pythonRun: async (sessionId: string, script: string): Promise<ExecuteDevActionResponse> => {
    return devActionsApi.execute({
      sessionId,
      action: {
        type: 'python_run',
        params: { script },
      },
    });
  },
};

// =============================================================================
// FILES API (Direct file operations without streaming)
// =============================================================================

export const devFilesApi = {
  /**
   * List files in a directory
   */
  list: async (sessionId: string, path: string): Promise<FileInfo[]> => {
    const res = await apiClient.get(`${DEV_WORKER_BASE}/sessions/${sessionId}/files`, {
      params: { path },
    });
    return res.data;
  },

  /**
   * Read a file's content
   */
  read: async (sessionId: string, path: string): Promise<FileContent> => {
    const res = await apiClient.get(`${DEV_WORKER_BASE}/sessions/${sessionId}/files/content`, {
      params: { path },
    });
    return res.data;
  },

  /**
   * Search files by content
   */
  search: async (
    sessionId: string,
    pattern: string,
    options?: { path?: string; include?: string }
  ): Promise<FileSearchResult[]> => {
    const res = await apiClient.get(`${DEV_WORKER_BASE}/sessions/${sessionId}/files/search`, {
      params: { pattern, ...options },
    });
    return res.data;
  },
};

// =============================================================================
// WEBSOCKET STREAMING
// =============================================================================

export interface DevStreamOptions {
  sessionId: string;
  authToken?: string;
  onEvent: (event: DevStreamEvent) => void;
  onOutput?: (output: string) => void;
  onConnect?: () => void;
  onDisconnect?: () => void;
  onError?: (error: string) => void;
  autoReconnect?: boolean;
}

/**
 * Create a WebSocket connection for developer session streaming
 */
export function createDevStream(options: DevStreamOptions): {
  connect: () => void;
  disconnect: () => void;
  isConnected: () => boolean;
  sendInput: (input: string) => void;
} {
  const {
    sessionId,
    authToken,
    onEvent,
    onOutput,
    onConnect,
    onDisconnect,
    onError,
    autoReconnect = true,
  } = options;

  let ws: WebSocket | null = null;
  let reconnectAttempts = 0;
  let reconnectTimeout: NodeJS.Timeout | null = null;
  let intentionalClose = false;
  let sawSocketError = false;

  const getWebSocketUrl = (): string => {
    const baseUrl = normalizeApiBaseUrl(import.meta.env.VITE_API_URL || 'http://localhost:8000');
    const wsUrl = baseUrl.replace('http://', 'ws://').replace('https://', 'wss://');
    const url = new URL(`${wsUrl}${DEV_WORKER_BASE}/sessions/${sessionId}/stream`);
    if (authToken) {
      url.searchParams.set('token', authToken);
    }
    return url.toString();
  };

  const isNonRetryableClose = (code: number, reason: string): boolean => {
    if ([4401, 4403, 4404].includes(code)) {
      return true;
    }
    return /(not found|forbidden|unauthorized|requires superadmin|disabled|engineeringops is disabled)/i.test(reason);
  };

  const connect = () => {
    if (ws?.readyState === WebSocket.OPEN) return;
    
    intentionalClose = false;
    sawSocketError = false;
    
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
          const streamEvent: DevStreamEvent = JSON.parse(event.data);
          onEvent(streamEvent);
          
          // Extract output if present
          if (streamEvent.data.output) {
            onOutput?.(streamEvent.data.output);
          }
        } catch (err) {
          console.error('Failed to parse dev stream event:', err);
        }
      };

      ws.onerror = () => {
        sawSocketError = true;
      };

      ws.onclose = (event) => {
        onDisconnect?.();

        if (intentionalClose) {
          return;
        }

        const reason = (event.reason || '').trim();
        if (isNonRetryableClose(event.code, reason)) {
          onError?.(reason || 'Developer worker stream closed');
          return;
        }

        if (autoReconnect && reconnectAttempts < 5) {
          reconnectAttempts += 1;
          const delay = Math.min(1000 * Math.pow(2, reconnectAttempts), 30000);
          reconnectTimeout = setTimeout(connect, delay);
          return;
        }

        if (reason) {
          onError?.(reason);
          return;
        }
        if (sawSocketError) {
          onError?.('Developer worker stream disconnected');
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

  // Send stdin input to the running process
  const sendInput = (input: string) => {
    if (ws?.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: 'stdin', data: input }));
    }
  };

  return { connect, disconnect, isConnected, sendInput };
}

function hasLocalDevWorkerBridge(): boolean {
  return Boolean(window.electron?.localDevWorker)
}

export const localDeveloperWorkerApi = {
  isAvailable: hasLocalDevWorkerBridge,
  sessions: {
    list: async (params?: {
      chatSessionId?: string
      status?: string
      limit?: number
    }): Promise<DevSessionSummary[]> => {
      const api = window.electron?.localDevWorker
      if (!api) throw new Error('Local developer worker is unavailable')
      return (await api.listSessions(params)) as DevSessionSummary[]
    },
    get: async (sessionId: string): Promise<DevSession> => {
      const api = window.electron?.localDevWorker
      if (!api) throw new Error('Local developer worker is unavailable')
      return (await api.getSession(sessionId)) as DevSession
    },
    create: async (data: CreateDevSessionRequest): Promise<CreateDevSessionResponse> => {
      const api = window.electron?.localDevWorker
      if (!api) throw new Error('Local developer worker is unavailable')
      return (await api.createSession(data)) as CreateDevSessionResponse
    },
    terminate: async (sessionId: string): Promise<void> => {
      const api = window.electron?.localDevWorker
      if (!api) throw new Error('Local developer worker is unavailable')
      await api.terminateSession(sessionId)
    },
    keepAlive: async (sessionId: string): Promise<{ expiresAt: string }> => {
      const api = window.electron?.localDevWorker
      if (!api) throw new Error('Local developer worker is unavailable')
      return await api.keepAlive(sessionId)
    },
    getEnvironment: async (sessionId: string): Promise<DevEnvironment> => {
      const api = window.electron?.localDevWorker
      if (!api) throw new Error('Local developer worker is unavailable')
      return (await api.getEnvironment(sessionId)) as DevEnvironment
    },
  },
  actions: {
    execute: async (data: ExecuteDevActionRequest): Promise<ExecuteDevActionResponse> => {
      const api = window.electron?.localDevWorker
      if (!api) throw new Error('Local developer worker is unavailable')
      return await api.executeAction(data)
    },
    getStatus: async (actionId: string): Promise<DevAction> => {
      const api = window.electron?.localDevWorker
      if (!api) throw new Error('Local developer worker is unavailable')
      return (await api.getAction(actionId)) as DevAction
    },
    cancel: async (actionId: string): Promise<void> => {
      const api = window.electron?.localDevWorker
      if (!api) throw new Error('Local developer worker is unavailable')
      await api.cancelAction(actionId)
    },
    getOutput: async (actionId: string, offset = 0): Promise<{ output: string; isComplete: boolean }> => {
      const api = window.electron?.localDevWorker
      if (!api) throw new Error('Local developer worker is unavailable')
      return await api.getActionOutput(actionId, offset)
    },
  },
  files: {
    list: async (sessionId: string, requestedPath: string, options?: { recursive?: boolean; pattern?: string; maxDepth?: number }): Promise<FileInfo[]> => {
      const api = window.electron?.localDevWorker
      if (!api) throw new Error('Local developer worker is unavailable')
      return (await api.listFiles(sessionId, requestedPath, options)) as FileInfo[]
    },
    read: async (sessionId: string, requestedPath: string): Promise<FileContent> => {
      const api = window.electron?.localDevWorker
      if (!api) throw new Error('Local developer worker is unavailable')
      return (await api.readFile(sessionId, requestedPath)) as FileContent
    },
    search: async (
      sessionId: string,
      pattern: string,
      options?: { path?: string; include?: string; exclude?: string }
    ): Promise<FileSearchResult[]> => {
      const api = window.electron?.localDevWorker
      if (!api) throw new Error('Local developer worker is unavailable')
      return (await api.searchFiles(sessionId, pattern, options)) as FileSearchResult[]
    },
  },
  getCapabilities: async (): Promise<DevCapabilities> => {
    const api = window.electron?.localDevWorker
    if (!api) {
      return {
        enabled: false,
        streaming: false,
        files: false,
        search: false,
        supportedActions: [],
        availabilityState: 'offline',
        errorCode: 'LOCAL_DEVELOPER_WORKER_UNAVAILABLE',
        errorMessage: 'Local developer worker is unavailable',
        retryable: false,
      }
    }
    return await api.getCapabilities()
  },
}

export function createLocalDevStream(options: DevStreamOptions): {
  connect: () => void
  disconnect: () => void
  isConnected: () => boolean
  sendInput: (_input: string) => void
} {
  const { sessionId, onEvent, onConnect, onDisconnect } = options
  let unsubscribe: (() => void) | null = null
  let connected = false

  const connect = () => {
    if (connected) return
    const listener = window.electron?.localDevWorker?.onEvent
    if (!listener) return
    unsubscribe = listener((payload) => {
      const event = payload as DevStreamEvent
      if (event?.sessionId !== sessionId) return
      onEvent(event)
    })
    connected = true
    onConnect?.()
  }

  const disconnect = () => {
    if (unsubscribe) {
      unsubscribe()
      unsubscribe = null
    }
    if (connected) {
      connected = false
      onDisconnect?.()
    }
  }

  return {
    connect,
    disconnect,
    isConnected: () => connected,
    sendInput: (_input: string) => {
      // Interactive stdin is not wired yet for the native local broker.
    },
  }
}

// =============================================================================
// COMBINED EXPORT
// =============================================================================

export const developerWorkerApi = {
  sessions: devSessionsApi,
  actions: devActionsApi,
  files: devFilesApi,
  getCapabilities: async (): Promise<DevCapabilities> => {
    const res = await apiClient.get(`${DEV_WORKER_BASE}/capabilities`);
    return res.data;
  },
  createStream: createDevStream,
};

export default developerWorkerApi;
