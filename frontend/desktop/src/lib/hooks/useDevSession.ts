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
  DevEnvironment,
  DevStreamEvent,
  FileInfo,
  FileSearchResult,
  UseDevSessionOptions,
  UseDevSessionReturn,
  CreateDevSessionRequest,
  EditFileAction,
} from '../types/developer-worker';

export function useDevSession(options: UseDevSessionOptions): UseDevSessionReturn {
  const {
    chatSessionId,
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
      onEvent: handleStreamEvent,
      onOutput: (output) => {
        outputBufferRef.current += output;
        setCurrentOutput(outputBufferRef.current);
      },
      onConnect: () => setIsConnected(true),
      onDisconnect: () => setIsConnected(false),
      onError: (err) => {
        setError(err);
        onError?.(err);
      },
    });

    streamRef.current.connect();
  }, [handleStreamEvent, onError]);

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
    setIsLoading(true);
    setError(null);
    
    try {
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
      const errorMsg = err.response?.data?.detail || 'Failed to create developer session';
      setError(errorMsg);
      onError?.(errorMsg);
      throw err;
    } finally {
      setIsLoading(false);
    }
  }, [chatSessionId, autoConnect, connectStream, startKeepAlive, onError]);

  // Execute a generic action
  const executeAction = useCallback(async (
    type: DevActionType,
    params: Record<string, any>
  ): Promise<DevAction> => {
    if (!session) {
      throw new Error('No active developer session');
    }

    setError(null);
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
      const errorMsg = err.response?.data?.detail || 'Failed to execute action';
      setError(errorMsg);
      onError?.(errorMsg);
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
    if (!session) throw new Error('No active developer session');
    
    return developerWorkerApi.files.list(session.id, path);
  }, [session]);

  const searchFiles = useCallback(async (
    pattern: string,
    options?: { path?: string }
  ): Promise<FileSearchResult[]> => {
    if (!session) throw new Error('No active developer session');
    
    return developerWorkerApi.files.search(session.id, pattern, options);
  }, [session]);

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
    
    // Actions
    createSession,
    runCommand,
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
