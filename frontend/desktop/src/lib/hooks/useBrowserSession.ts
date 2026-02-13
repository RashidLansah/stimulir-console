/**
 * useBrowserSession Hook
 * Manages durable browser sessions with persistent context
 */

import { useState, useCallback, useEffect, useRef } from 'react';
import { browserWorkerApi, createBrowserStream } from '../api/browser-worker';
import type {
  BrowserSession,
  BrowserAction,
  BrowserActionType,
  BrowserContext,
  BrowserStreamEvent,
  UseBrowserSessionOptions,
  UseBrowserSessionReturn,
  CreateBrowserSessionRequest,
} from '../types/browser-worker';

export function useBrowserSession(options: UseBrowserSessionOptions): UseBrowserSessionReturn {
  const {
    chatSessionId,
    autoConnect = true,
    onScreenshot,
    onContextChange,
    onActionComplete,
    onError,
  } = options;

  // State
  const [session, setSession] = useState<BrowserSession | null>(null);
  const [isConnected, setIsConnected] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [isExecuting, setIsExecuting] = useState(false);
  const [screenshot, setScreenshot] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Refs
  const streamRef = useRef<ReturnType<typeof createBrowserStream> | null>(null);
  const keepAliveRef = useRef<NodeJS.Timeout | null>(null);

  // Handle stream events
  const handleStreamEvent = useCallback((event: BrowserStreamEvent) => {
    switch (event.type) {
      case 'session_ready':
        setSession(prev => prev ? { ...prev, status: 'ready' } : null);
        break;

      case 'action_start':
        setIsExecuting(true);
        if (event.data.action) {
          setSession(prev => prev ? { ...prev, currentAction: event.data.action } : null);
        }
        break;

      case 'action_complete':
        setIsExecuting(false);
        if (event.data.action) {
          setSession(prev => prev ? { ...prev, currentAction: undefined } : null);
          onActionComplete?.(event.data.action);
        }
        break;

      case 'screenshot_update':
        if (event.data.screenshot) {
          setScreenshot(event.data.screenshot);
          onScreenshot?.(event.data.screenshot);
        }
        break;

      case 'context_update':
        if (event.data.context) {
          setSession(prev => prev ? {
            ...prev,
            context: { ...prev.context, ...event.data.context },
          } : null);
          if (session?.context) {
            onContextChange?.({ ...session.context, ...event.data.context });
          }
        }
        break;

      case 'navigation_complete':
        if (event.data.context) {
          setSession(prev => prev ? {
            ...prev,
            context: { ...prev.context, ...event.data.context },
          } : null);
        }
        break;

      case 'error':
        const errorMsg = event.data.error || 'Unknown error';
        setError(errorMsg);
        setIsExecuting(false);
        onError?.(errorMsg);
        break;

      case 'session_closed':
        setSession(prev => prev ? { ...prev, status: 'closed' } : null);
        streamRef.current?.disconnect();
        break;
    }
  }, [session, onScreenshot, onContextChange, onActionComplete, onError]);

  // Connect to stream
  const connectStream = useCallback((sessionId: string) => {
    if (streamRef.current) {
      streamRef.current.disconnect();
    }

    streamRef.current = createBrowserStream({
      sessionId,
      onEvent: handleStreamEvent,
      onScreenshot: (s) => {
        setScreenshot(s);
        onScreenshot?.(s);
      },
      onConnect: () => setIsConnected(true),
      onDisconnect: () => setIsConnected(false),
      onError: (err) => {
        setError(err);
        onError?.(err);
      },
    });

    streamRef.current.connect();
  }, [handleStreamEvent, onScreenshot, onError]);

  // Start keep-alive interval
  const startKeepAlive = useCallback((sessionId: string) => {
    if (keepAliveRef.current) {
      clearInterval(keepAliveRef.current);
    }

    // Send keepalive every 30 seconds
    keepAliveRef.current = setInterval(() => {
      browserWorkerApi.sessions.keepAlive(sessionId).catch(console.error);
    }, 30000);
  }, []);

  // Create a new browser session
  const createSession = useCallback(async (
    opts?: Partial<CreateBrowserSessionRequest>
  ): Promise<BrowserSession> => {
    setIsLoading(true);
    setError(null);
    
    try {
      const response = await browserWorkerApi.sessions.create({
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
      const errorMsg = err.response?.data?.detail || 'Failed to create browser session';
      setError(errorMsg);
      onError?.(errorMsg);
      throw err;
    } finally {
      setIsLoading(false);
    }
  }, [chatSessionId, autoConnect, connectStream, startKeepAlive, onError]);

  // Execute an action
  const executeAction = useCallback(async (
    type: BrowserActionType,
    params: Record<string, any>
  ): Promise<BrowserAction> => {
    if (!session) {
      throw new Error('No active browser session');
    }

    setError(null);
    
    try {
      const response = await browserWorkerApi.actions.execute({
        sessionId: session.id,
        action: { type, params },
      });

      // Wait for action to complete via stream
      // Return a placeholder action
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

  // Convenience methods
  const navigate = useCallback(async (url: string): Promise<void> => {
    await executeAction('navigate', { url });
  }, [executeAction]);

  const click = useCallback(async (selector: string): Promise<void> => {
    await executeAction('click', { selector });
  }, [executeAction]);

  const type = useCallback(async (selector: string, text: string): Promise<void> => {
    await executeAction('type', { selector, text });
  }, [executeAction]);

  const extract = useCallback(async (
    selector?: string,
    extractType = 'text'
  ): Promise<any> => {
    const action = await executeAction('extract', { selector, extractType });
    return action.result;
  }, [executeAction]);

  const takeScreenshot = useCallback(async (fullPage = false): Promise<string> => {
    await executeAction('screenshot', { fullPage });
    // Screenshot will be received via stream
    return screenshot || '';
  }, [executeAction, screenshot]);

  const saveContext = useCallback(async (name?: string): Promise<string> => {
    if (!session) {
      throw new Error('No active browser session');
    }

    const response = await browserWorkerApi.context.save({
      sessionId: session.id,
      name,
    });
    return response.contextId;
  }, [session]);

  const closeSession = useCallback(async (): Promise<void> => {
    if (!session) return;

    try {
      await browserWorkerApi.sessions.close(session.id);
    } finally {
      streamRef.current?.disconnect();
      if (keepAliveRef.current) {
        clearInterval(keepAliveRef.current);
      }
      setSession(null);
      setScreenshot(null);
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
    screenshot,
    error,
    
    // Actions
    createSession,
    executeAction,
    navigate,
    click,
    type,
    extract,
    takeScreenshot,
    saveContext,
    closeSession,
  };
}

export default useBrowserSession;
