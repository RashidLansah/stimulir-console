/**
 * useAgentChat Hook
 * Manages agent chat state, streaming, and session management
 */

import { useState, useCallback, useEffect, useRef } from 'react';
import { agentChatApi, createChatStream, simpleChatApi, SimpleChatMessage } from '../api/agent-chat';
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
  const [useSimpleMode, setUseSimpleMode] = useState(true); // Use simple API by default

  // Refs
  const streamRef = useRef<ReturnType<typeof createChatStream> | null>(null);
  const lastMessageRef = useRef<{ content: string; attachments?: ChatAttachment[] } | null>(null);
  const conversationRef = useRef<SimpleChatMessage[]>([]);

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
    
    // In simple mode, create a local session
    if (useSimpleMode) {
      const localSession: ChatSession = {
        id: `local-${Date.now()}`,
        mode,
        status: 'active',
        messages: [],
        context,
        createdAt: new Date().toISOString(),
        updatedAt: new Date().toISOString(),
      };
      setSession(localSession);
      setMessages([]);
      conversationRef.current = [];
      setIsConnected(true);
      setIsLoading(false);
      onSessionChange?.(localSession);
      return localSession;
    }
    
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
  }, [autoConnect, connectStream, onSessionChange, onError, useSimpleMode]);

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
    setIsLoading(true);
    lastMessageRef.current = { content, attachments };

    // Add user message to state immediately
    const userMessage: ChatMessage = {
      id: `user-${Date.now()}`,
      sessionId: session?.id || 'local',
      role: 'user',
      content,
      status: 'complete',
      attachments,
      createdAt: new Date().toISOString(),
    };
    setMessages(prev => [...prev, userMessage]);
    onMessage?.(userMessage);

    // Add to conversation history
    conversationRef.current.push({ role: 'user', content });

    // Use simple chat API (synchronous, non-streaming)
    if (useSimpleMode) {
      try {
        // Create a placeholder assistant message
        const assistantMsgId = `assistant-${Date.now()}`;
        const assistantMessage: ChatMessage = {
          id: assistantMsgId,
          sessionId: session?.id || 'local',
          role: 'assistant',
          content: '',
          status: 'streaming',
          createdAt: new Date().toISOString(),
        };
        setMessages(prev => [...prev, assistantMessage]);
        setIsStreaming(true);

        const response = await simpleChatApi.chat({
          messages: conversationRef.current,
          mode: initialMode,
        });

        if (response.success && response.content) {
          // Update assistant message with response
          setMessages(prev => prev.map(msg =>
            msg.id === assistantMsgId
              ? { ...msg, content: response.content!, status: 'complete' as MessageStatus }
              : msg
          ));
          // Add to conversation history
          conversationRef.current.push({ role: 'assistant', content: response.content });
        } else {
          // Error response
          const errorMsg = response.error || 'Failed to get response';
          setError(errorMsg);
          onError?.(errorMsg);
          setMessages(prev => prev.map(msg =>
            msg.id === assistantMsgId
              ? { ...msg, content: errorMsg, status: 'error' as MessageStatus }
              : msg
          ));
        }
      } catch (err: any) {
        const errorMsg = err.response?.data?.detail || err.message || 'Failed to send message';
        setError(errorMsg);
        onError?.(errorMsg);
      } finally {
        setIsLoading(false);
        setIsStreaming(false);
      }
      return;
    }

    // Fallback to WebSocket-based API (for future use)
    try {
      let currentSession = session;
      if (!currentSession) {
        currentSession = await createSession(initialMode);
      }
      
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
      setMessages(prev => prev.map(msg =>
        msg.id === userMessage.id ? { ...msg, status: 'error' as MessageStatus } : msg
      ));
    } finally {
      setIsLoading(false);
    }
  }, [session, createSession, initialMode, onMessage, onError, useSimpleMode]);

  // Switch agent mode
  const switchMode = useCallback(async (mode: AgentMode): Promise<void> => {
    // If we have an active session, create a new one with the new mode
    if (session) {
      await createSession(mode, session.context);
    }
  }, [session, createSession]);

  // Clear messages
  const clearMessages = useCallback(() => {
    if (session && !useSimpleMode) {
      agentChatApi.sessions.clearMessages(session.id).catch(console.error);
    }
    setMessages([]);
    conversationRef.current = [];
  }, [session, useSimpleMode]);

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
    // In simple mode, we don't have server-side sessions
    if (useSimpleMode) {
      return [];
    }
    try {
      return await agentChatApi.sessions.list();
    } catch (err: any) {
      // Don't show error if endpoint doesn't exist
      console.warn('Sessions API not available:', err.message);
      return [];
    }
  }, [onError, useSimpleMode]);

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
    } else if (useSimpleMode) {
      // In simple mode, we're always "connected"
      setIsConnected(true);
    }
  }, [initialSessionId, loadSession, useSimpleMode]);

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
