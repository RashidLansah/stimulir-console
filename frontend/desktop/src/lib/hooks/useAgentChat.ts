/**
 * useAgentChat Hook
 * Manages agent chat state, streaming, and session management
 */

import { useState, useCallback, useEffect, useRef } from 'react';
import { agentChatApi, createChatStream } from '../api/agent-chat';
import type {
  AgentMode,
  ChatSession,
  ChatSessionSummary,
  ChatMessage,
  ChatAttachment,
  StreamEvent,
  UseAgentChatOptions,
  UseAgentChatReturn,
  MessageStatus,
} from '../types/agent-chat';

export function useAgentChat(options: UseAgentChatOptions = {}): UseAgentChatReturn {
  const {
    sessionId: initialSessionId,
    mode: initialMode = 'browser',
    autoConnect = true,
    onMessage,
    onStreamEvent,
    onError,
    onSessionChange,
  } = options;

  // State
  const [session, setSession] = useState<ChatSession | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [isConnected, setIsConnected] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [isStreaming, setIsStreaming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [streamingMessageId, setStreamingMessageId] = useState<string | null>(null);

  // Refs
  const streamRef = useRef<ReturnType<typeof createChatStream> | null>(null);
  const lastMessageRef = useRef<{ content: string; attachments?: ChatAttachment[] } | null>(null);

  // Handle stream events
  const handleStreamEvent = useCallback((event: StreamEvent) => {
    onStreamEvent?.(event);

    switch (event.type) {
      case 'message_start':
        setIsStreaming(true);
        setStreamingMessageId(event.messageId || null);
        if (event.data.content) {
          // Add initial assistant message
          const newMessage: ChatMessage = {
            id: event.messageId || `msg-${Date.now()}`,
            sessionId: event.sessionId,
            role: 'assistant',
            content: event.data.content,
            status: 'streaming',
            createdAt: event.timestamp,
          };
          setMessages(prev => [...prev, newMessage]);
          onMessage?.(newMessage);
        }
        break;

      case 'message_delta':
        // Append content to streaming message
        if (event.messageId && event.data.content) {
          setMessages(prev => prev.map(msg =>
            msg.id === event.messageId
              ? { ...msg, content: msg.content + event.data.content }
              : msg
          ));
        }
        break;

      case 'message_complete':
        setIsStreaming(false);
        setStreamingMessageId(null);
        if (event.messageId) {
          setMessages(prev => prev.map(msg =>
            msg.id === event.messageId
              ? { ...msg, status: 'complete' as MessageStatus, completedAt: event.timestamp }
              : msg
          ));
        }
        break;

      case 'tool_start':
      case 'tool_progress':
      case 'tool_complete':
        // Update tool calls on the message
        if (event.messageId && event.data.toolCall) {
          setMessages(prev => prev.map(msg => {
            if (msg.id !== event.messageId) return msg;
            const toolCalls = msg.toolCalls || [];
            const existingIdx = toolCalls.findIndex(tc => tc.id === event.data.toolCall!.id);
            if (existingIdx >= 0) {
              toolCalls[existingIdx] = event.data.toolCall!;
            } else {
              toolCalls.push(event.data.toolCall!);
            }
            return { ...msg, toolCalls: [...toolCalls] };
          }));
        }
        break;

      case 'error':
        setIsStreaming(false);
        setStreamingMessageId(null);
        const errorMsg = event.data.error || 'An error occurred';
        setError(errorMsg);
        onError?.(errorMsg);
        if (event.messageId) {
          setMessages(prev => prev.map(msg =>
            msg.id === event.messageId
              ? { ...msg, status: 'error' as MessageStatus }
              : msg
          ));
        }
        break;

      case 'session_update':
        if (event.data.session) {
          setSession(prev => prev ? { ...prev, ...event.data.session } : null);
          if (session) onSessionChange?.(session);
        }
        break;

      case 'browser_screenshot':
        // Screenshot events can be used for live preview
        // Store in session context or emit to parent
        break;
    }
  }, [onMessage, onStreamEvent, onError, onSessionChange, session]);

  // Connect to stream
  const connectStream = useCallback((sid: string) => {
    if (streamRef.current) {
      streamRef.current.disconnect();
    }

    streamRef.current = createChatStream({
      sessionId: sid,
      onEvent: handleStreamEvent,
      onConnect: () => setIsConnected(true),
      onDisconnect: () => setIsConnected(false),
      onError: (err) => {
        setError(err);
        onError?.(err);
      },
    });

    streamRef.current.connect();
  }, [handleStreamEvent, onError]);

  // Create a new session
  const createSession = useCallback(async (
    mode: AgentMode,
    context?: ChatSession['context']
  ): Promise<ChatSession> => {
    setIsLoading(true);
    setError(null);
    try {
      const response = await agentChatApi.sessions.create({ mode, context });
      setSession(response.session);
      setMessages(response.session.messages || []);
      
      if (autoConnect) {
        connectStream(response.session.id);
      }
      
      onSessionChange?.(response.session);
      return response.session;
    } catch (err: any) {
      const errorMsg = err.response?.data?.detail || 'Failed to create session';
      setError(errorMsg);
      onError?.(errorMsg);
      throw err;
    } finally {
      setIsLoading(false);
    }
  }, [autoConnect, connectStream, onSessionChange, onError]);

  // Load an existing session
  const loadSession = useCallback(async (sessionId: string): Promise<void> => {
    setIsLoading(true);
    setError(null);
    try {
      const loadedSession = await agentChatApi.sessions.get(sessionId);
      setSession(loadedSession);
      setMessages(loadedSession.messages || []);
      
      if (autoConnect) {
        connectStream(sessionId);
      }
      
      onSessionChange?.(loadedSession);
    } catch (err: any) {
      const errorMsg = err.response?.data?.detail || 'Failed to load session';
      setError(errorMsg);
      onError?.(errorMsg);
      throw err;
    } finally {
      setIsLoading(false);
    }
  }, [autoConnect, connectStream, onSessionChange, onError]);

  // Send a message
  const sendMessage = useCallback(async (
    content: string,
    attachments?: ChatAttachment[]
  ): Promise<void> => {
    if (!content.trim() && (!attachments || attachments.length === 0)) return;

    setError(null);
    lastMessageRef.current = { content, attachments };

    // Create session if needed
    let currentSession = session;
    if (!currentSession) {
      currentSession = await createSession(initialMode);
    }

    // Add user message to state immediately
    const userMessage: ChatMessage = {
      id: `user-${Date.now()}`,
      sessionId: currentSession.id,
      role: 'user',
      content,
      status: 'complete',
      attachments,
      createdAt: new Date().toISOString(),
    };
    setMessages(prev => [...prev, userMessage]);
    onMessage?.(userMessage);

    try {
      // Send to backend
      await agentChatApi.messages.send({
        sessionId: currentSession.id,
        content,
        attachments,
      });
      // Response will come via WebSocket stream
    } catch (err: any) {
      const errorMsg = err.response?.data?.detail || 'Failed to send message';
      setError(errorMsg);
      onError?.(errorMsg);
      // Mark user message as error
      setMessages(prev => prev.map(msg =>
        msg.id === userMessage.id ? { ...msg, status: 'error' as MessageStatus } : msg
      ));
    }
  }, [session, createSession, initialMode, onMessage, onError]);

  // Switch agent mode
  const switchMode = useCallback(async (mode: AgentMode): Promise<void> => {
    // If we have an active session, create a new one with the new mode
    if (session) {
      await createSession(mode, session.context);
    }
  }, [session, createSession]);

  // Clear messages
  const clearMessages = useCallback(() => {
    if (session) {
      agentChatApi.sessions.clearMessages(session.id).catch(console.error);
    }
    setMessages([]);
  }, [session]);

  // Retry last message
  const retryLastMessage = useCallback(async (): Promise<void> => {
    if (lastMessageRef.current) {
      const { content, attachments } = lastMessageRef.current;
      // Remove the last error message if present
      setMessages(prev => {
        const lastMsg = prev[prev.length - 1];
        if (lastMsg?.status === 'error' && lastMsg.role === 'assistant') {
          return prev.slice(0, -1);
        }
        return prev;
      });
      await sendMessage(content, attachments);
    }
  }, [sendMessage]);

  // Cancel streaming
  const cancelStreaming = useCallback(() => {
    if (streamingMessageId) {
      agentChatApi.messages.cancel(streamingMessageId).catch(console.error);
      setIsStreaming(false);
      setStreamingMessageId(null);
    }
  }, [streamingMessageId]);

  // List sessions
  const listSessions = useCallback(async (): Promise<ChatSessionSummary[]> => {
    try {
      return await agentChatApi.sessions.list();
    } catch (err: any) {
      const errorMsg = err.response?.data?.detail || 'Failed to list sessions';
      onError?.(errorMsg);
      return [];
    }
  }, [onError]);

  // Delete session
  const deleteSession = useCallback(async (sessionId: string): Promise<void> => {
    try {
      await agentChatApi.sessions.delete(sessionId);
      if (session?.id === sessionId) {
        setSession(null);
        setMessages([]);
        streamRef.current?.disconnect();
      }
    } catch (err: any) {
      const errorMsg = err.response?.data?.detail || 'Failed to delete session';
      onError?.(errorMsg);
    }
  }, [session, onError]);

  // Initialize with existing session
  useEffect(() => {
    if (initialSessionId) {
      loadSession(initialSessionId);
    }
  }, [initialSessionId, loadSession]);

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      streamRef.current?.disconnect();
    };
  }, []);

  return {
    // State
    session,
    messages,
    isConnected,
    isLoading,
    isStreaming,
    error,
    
    // Actions
    sendMessage,
    createSession,
    switchMode,
    clearMessages,
    retryLastMessage,
    cancelStreaming,
    
    // Session management
    loadSession,
    listSessions,
    deleteSession,
  };
}

export default useAgentChat;
