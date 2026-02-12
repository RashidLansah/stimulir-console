/**
 * useDevSession Hook
 * Manages containerized developer worker sessions
 */

import { useState, useCallback, useEffect, useRef } from 'react';
import { developerWorkerApi, createDevStream } from '../api/developer-worker';
import type {
  DevSession,
  DevAction,
  DevActionType,
  DevStreamEvent,
  FileInfo,
  FileSearchResult,
  DevCapabilities,
  DevWorkerErrorDetail,
  TaskHandoffPayload,
  UseDevSessionOptions,
  UseDevSessionReturn,
  CreateDevSessionRequest,
  EditFileAction,
} from '../types/developer-worker';

function parseDevWorkerError(error: any, fallback: string): DevWorkerErrorDetail {
  const statusCode = error?.response?.status;
  const detail = error?.response?.data?.detail;
  if (typeof detail === 'string' && detail.trim()) {
    const rawMessage = detail.trim();
    if (statusCode === 404 && /^not found$/i.test(rawMessage)) {
      return {
        message: 'Developer worker API is unavailable. Restart backend and sandbox-agent services.',
        errorCode: 'DEVELOPER_WORKER_ROUTE_MISSING',
        retryable: false,
        availabilityState: 'offline',
      };
    }
    return { message: rawMessage };
  }
  if (detail && typeof detail === 'object') {
    const message = String(
      detail.message ||
      detail.error ||
      detail.errorMessage ||
      fallback
    ).trim();
    return {
      message,
      errorCode: typeof detail.errorCode === 'string' ? detail.errorCode : undefined,
      retryable: typeof detail.retryable === 'boolean' ? detail.retryable : undefined,
      availabilityState:
        detail.availabilityState === 'ready' || detail.availabilityState === 'degraded' || detail.availabilityState === 'offline'
          ? detail.availabilityState
          : undefined,
      upstreamStatus: typeof detail.upstreamStatus === 'number' ? detail.upstreamStatus : undefined,
      upstreamDetail: typeof detail.upstreamDetail === 'string' ? detail.upstreamDetail : undefined,
    };
  }
  const message = String(error?.message || fallback).trim();
  if (statusCode === 404) {
    return {
      message: 'Developer worker API is unavailable. Restart backend and sandbox-agent services.',
      errorCode: 'DEVELOPER_WORKER_ROUTE_MISSING',
      retryable: false,
      availabilityState: 'offline',
    };
  }
  if (statusCode === 403) {
    return {
      message: 'Developer worker requires Overlord permission for EngineeringOps.',
      errorCode: 'DEVELOPER_WORKER_FORBIDDEN',
      retryable: false,
      availabilityState: 'offline',
    };
  }
  if (statusCode === 401) {
    return {
      message: 'Session expired. Please sign in again to use Developer Worker.',
      errorCode: 'DEVELOPER_WORKER_UNAUTHORIZED',
      retryable: true,
      availabilityState: 'degraded',
    };
  }
  return { message: message || fallback };
}

export function useDevSession(options: UseDevSessionOptions): UseDevSessionReturn {
  const {
    chatSessionId,
    authToken,
    autoConnect = true,
    onOutput,
    onActionComplete,
    onFileChanged,
    onError,
  } = options;

  // State
  const [session, setSession] = useState<DevSession | null>(null);
  const [isConnected, setIsConnected] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [isExecuting, setIsExecuting] = useState(false);
  const [currentOutput, setCurrentOutput] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [errorDetail, setErrorDetail] = useState<DevWorkerErrorDetail | null>(null);
  const [capabilities, setCapabilities] = useState<DevCapabilities | null>(null);

  // Refs
  const streamRef = useRef<ReturnType<typeof createDevStream> | null>(null);
  const keepAliveRef = useRef<NodeJS.Timeout | null>(null);
  const outputBufferRef = useRef('');

  // Handle stream events
  const handleStreamEvent = useCallback((event: DevStreamEvent) => {
    switch (event.type) {
      case 'session_ready':
        setSession(prev => prev ? { ...prev, status: 'ready' } : null);
        break;

      case 'action_start':
        setIsExecuting(true);
        setCurrentOutput('');
        outputBufferRef.current = '';
        if (event.data.action) {
          setSession(prev => prev ? { ...prev, currentAction: event.data.action } : null);
        }
        break;

      case 'action_output':
        if (event.data.output) {
          outputBufferRef.current += event.data.output;
          setCurrentOutput(outputBufferRef.current);
          onOutput?.(event.data.output, event.data.action?.id || '');
        }
        break;

      case 'action_error':
        if (event.data.error) {
          outputBufferRef.current += `\n[ERROR] ${event.data.error}`;
          setCurrentOutput(outputBufferRef.current);
        }
        break;

      case 'action_complete':
        setIsExecuting(false);
        if (event.data.action) {
          setSession(prev => {
            if (!prev) return null;
            const actionHistory = [...prev.actionHistory, event.data.action!].slice(-50);
            return { ...prev, currentAction: undefined, actionHistory };
          });
          onActionComplete?.(event.data.action);
        }
        break;

      case 'file_changed':
        if (event.data.file) {
          onFileChanged?.(event.data.file);
        }
        break;

      case 'environment_update':
        if (event.data.environment) {
          setSession(prev => prev ? {
            ...prev,
            environment: { ...prev.environment, ...event.data.environment },
          } : null);
        }
        break;

      case 'error':
        const errorMsg = event.data.error || 'Unknown error';
        setError(errorMsg);
        setErrorDetail({ message: errorMsg });
        setIsExecuting(false);
        onError?.(errorMsg);
        break;

      case 'session_terminated':
        setSession(prev => prev ? { ...prev, status: 'terminated' } : null);
        streamRef.current?.disconnect();
        break;
    }
  }, [onOutput, onActionComplete, onFileChanged, onError]);

  // Connect to stream
  const connectStream = useCallback((sessionId: string) => {
    if (streamRef.current) {
      streamRef.current.disconnect();
    }

    streamRef.current = createDevStream({
      sessionId,
      authToken,
      onEvent: handleStreamEvent,
      onOutput: (output) => {
        outputBufferRef.current += output;
        setCurrentOutput(outputBufferRef.current);
      },
      onConnect: () => setIsConnected(true),
      onDisconnect: () => setIsConnected(false),
      onError: (err) => {
        setError(err);
        setErrorDetail({ message: err });
        onError?.(err);
      },
    });

    streamRef.current.connect();
  }, [authToken, handleStreamEvent, onError]);

  // Start keep-alive interval
  const startKeepAlive = useCallback((sessionId: string) => {
    if (keepAliveRef.current) {
      clearInterval(keepAliveRef.current);
    }

    // Send keepalive every 30 seconds
    keepAliveRef.current = setInterval(() => {
      developerWorkerApi.sessions.keepAlive(sessionId).catch(console.error);
    }, 30000);
  }, []);

  // Create a new developer session
  const createSession = useCallback(async (
    opts?: Partial<CreateDevSessionRequest>
  ): Promise<DevSession> => {
    if (capabilities && !capabilities.enabled) {
      const detail: DevWorkerErrorDetail = {
        message:
          capabilities.errorMessage ||
          capabilities.reason ||
          'Developer worker is currently unavailable',
        errorCode: capabilities.errorCode,
        retryable: capabilities.retryable,
        availabilityState: capabilities.availabilityState,
      };
      setError(detail.message);
      setErrorDetail(detail);
      onError?.(detail.message);
      throw new Error(detail.message);
    }

    setIsLoading(true);
    setError(null);
    setErrorDetail(null);
    
    try {
      const existingSessions = await developerWorkerApi.sessions.list({
        chatSessionId,
        limit: 20,
      });

      const requestedExecutionTarget = opts?.executionTarget;
      const requestedPermissionProfile = opts?.permissionProfile;

      for (const candidate of existingSessions) {
        if (candidate.status === 'terminated') continue;
        const existing = await developerWorkerApi.sessions.get(candidate.id);
        const existingTarget = existing.environment?.executionTarget;
        const existingPermission = existing.environment?.permissionProfile;
        const targetMatches = !requestedExecutionTarget || existingTarget === requestedExecutionTarget;
        const permissionMatches = !requestedPermissionProfile || existingPermission === requestedPermissionProfile;
        if (!targetMatches || !permissionMatches) continue;

        setSession(existing);
        if (autoConnect) {
          connectStream(existing.id);
          startKeepAlive(existing.id);
        }
        return existing;
      }

      const response = await developerWorkerApi.sessions.create({
        chatSessionId,
        ...opts,
      });
      
      setSession(response.session);
      
      if (autoConnect) {
        connectStream(response.session.id);
        startKeepAlive(response.session.id);
      }
      
      return response.session;
    } catch (err: any) {
      const parsed = parseDevWorkerError(err, 'Failed to create developer session');
      setError(parsed.message);
      setErrorDetail(parsed);
      onError?.(parsed.message);
      const wrapped = new Error(parsed.message) as Error & { __devWorkerDetail?: DevWorkerErrorDetail };
      wrapped.__devWorkerDetail = parsed;
      throw wrapped;
    } finally {
      setIsLoading(false);
    }
  }, [chatSessionId, autoConnect, connectStream, startKeepAlive, onError, capabilities?.enabled, capabilities?.errorMessage, capabilities?.reason, capabilities?.errorCode, capabilities?.retryable, capabilities?.availabilityState]);

  const refreshCapabilities = useCallback(async (): Promise<DevCapabilities | null> => {
    try {
      const next = await developerWorkerApi.getCapabilities();
      setCapabilities(next);
      return next;
    } catch (err: any) {
      const parsed = parseDevWorkerError(err, 'Failed to load developer worker capabilities');
      const statusCode = err?.response?.status;
      const fallbackCapabilities: DevCapabilities = {
        enabled: false,
        streaming: true,
        files: false,
        search: false,
        supportedActions: [],
        availabilityState: statusCode === 404 ? 'offline' : (parsed.availabilityState || 'degraded'),
        errorCode:
          statusCode === 404
            ? 'DEVELOPER_WORKER_ROUTE_MISSING'
            : (parsed.errorCode || 'DEVELOPER_WORKER_CAPABILITIES_ERROR'),
        errorMessage: parsed.message,
        reason: parsed.message,
        retryable: statusCode === 404 ? false : (parsed.retryable ?? true),
        lastCheckedAt: new Date().toISOString(),
      };
      setCapabilities(fallbackCapabilities);
      setError(parsed.message);
      setErrorDetail(parsed);
      return fallbackCapabilities;
    }
  }, []);

  useEffect(() => {
    void refreshCapabilities();
  }, [refreshCapabilities]);

  // Execute a generic action
  const executeAction = useCallback(async (
    type: DevActionType,
    params: Record<string, any>
  ): Promise<DevAction> => {
    if (!session) {
      throw new Error('No active developer session');
    }

    setError(null);
    setErrorDetail(null);
    setCurrentOutput('');
    outputBufferRef.current = '';
    
    try {
      const response = await developerWorkerApi.actions.execute({
        sessionId: session.id,
        action: { type, params },
      });

      return {
        id: response.actionId,
        type,
        params,
        status: 'executing',
      };
    } catch (err: any) {
      const parsed = parseDevWorkerError(err, 'Failed to execute action');
      setError(parsed.message);
      setErrorDetail(parsed);
      onError?.(parsed.message);
      throw err;
    }
  }, [session, onError]);

  // Run a command
  const runCommand = useCallback(async (
    command: string,
    options?: { cwd?: string; timeout?: number }
  ): Promise<DevAction> => {
    return executeAction('run_command', { command, ...options });
  }, [executeAction]);

  const sendTaskHandoff = useCallback(async (payload: TaskHandoffPayload): Promise<DevAction> => {
    return executeAction('task_handoff', payload);
  }, [executeAction]);

  // File operations
  const writeFile = useCallback(async (path: string, content: string): Promise<void> => {
    await executeAction('write_file', { path, content, createDirs: true });
  }, [executeAction]);

  const readFile = useCallback(async (path: string): Promise<string> => {
    if (!session) throw new Error('No active developer session');
    
    const content = await developerWorkerApi.files.read(session.id, path);
    return content.content;
  }, [session]);

  const editFile = useCallback(async (
    path: string,
    edits: EditFileAction['params']['edits']
  ): Promise<void> => {
    await executeAction('edit_file', { path, edits });
  }, [executeAction]);

  const deleteFile = useCallback(async (path: string): Promise<void> => {
    await executeAction('delete_file', { path });
  }, [executeAction]);

  const listFiles = useCallback(async (
    path: string,
    options?: { recursive?: boolean }
  ): Promise<FileInfo[]> => {
    if (capabilities && !capabilities.files) {
      return [];
    }
    if (!session) throw new Error('No active developer session');
    
    return developerWorkerApi.files.list(session.id, path);
  }, [capabilities, session]);

  const searchFiles = useCallback(async (
    pattern: string,
    options?: { path?: string }
  ): Promise<FileSearchResult[]> => {
    if (capabilities && !capabilities.search) {
      return [];
    }
    if (!session) throw new Error('No active developer session');
    
    return developerWorkerApi.files.search(session.id, pattern, options);
  }, [capabilities, session]);

  // Cancel current action
  const cancelAction = useCallback(async (actionId: string): Promise<void> => {
    await developerWorkerApi.actions.cancel(actionId);
    setIsExecuting(false);
  }, []);

  // Terminate session
  const terminateSession = useCallback(async (): Promise<void> => {
    if (!session) return;

    try {
      await developerWorkerApi.sessions.terminate(session.id);
    } finally {
      streamRef.current?.disconnect();
      if (keepAliveRef.current) {
        clearInterval(keepAliveRef.current);
      }
      setSession(null);
      setCurrentOutput('');
      setIsConnected(false);
    }
  }, [session]);

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      streamRef.current?.disconnect();
      if (keepAliveRef.current) {
        clearInterval(keepAliveRef.current);
      }
    };
  }, []);

  return {
    // State
    session,
    isConnected,
    isLoading,
    isExecuting,
    currentOutput,
    error,
    errorDetail,
    capabilities,
    
    // Actions
    createSession,
    refreshCapabilities,
    runCommand,
    sendTaskHandoff,
    writeFile,
    readFile,
    editFile,
    deleteFile,
    listFiles,
    searchFiles,
    cancelAction,
    terminateSession,
  };
}

export default useDevSession;
