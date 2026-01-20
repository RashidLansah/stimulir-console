/**
 * Agent Chat Type Definitions
 * Types for the unified chat interface with browser and code agents
 */

// =============================================================================
// ENUMS
// =============================================================================

export type AgentMode = 'chat' | 'browser' | 'code' | 'auto';

export type MessageRole = 'user' | 'assistant' | 'system' | 'tool';

export type MessageStatus = 'pending' | 'streaming' | 'complete' | 'error';

export type SessionStatus = 'idle' | 'connecting' | 'active' | 'error' | 'closed';

export type AttachmentType = 
  | 'file' 
  | 'image' 
  | 'url' 
  | 'lead' 
  | 'signal' 
  | 'playbook' 
  | 'artifact'
  | 'screenshot';

// =============================================================================
// MESSAGE TYPES
// =============================================================================

export interface ChatAttachment {
  id: string;
  type: AttachmentType;
  name: string;
  url?: string;
  content?: string;
  metadata?: Record<string, any>;
  size?: number;
  mimeType?: string;
}

export interface ToolCall {
  id: string;
  name: string;
  arguments: Record<string, any>;
  status: 'pending' | 'running' | 'completed' | 'error';
  output?: any;
  error?: string;
  durationMs?: number;
}

export interface ChatMessage {
  id: string;
  sessionId: string;
  role: MessageRole;
  content: string;
  status: MessageStatus;
  attachments?: ChatAttachment[];
  toolCalls?: ToolCall[];
  reasoning?: string;
  model?: string;
  tokens?: {
    input: number;
    output: number;
    total: number;
  };
  createdAt: string;
  completedAt?: string;
}

// =============================================================================
// SESSION TYPES
// =============================================================================

export interface AgentCapability {
  name: string;
  description: string;
  icon?: string;
}

export interface AgentInfo {
  mode: AgentMode;
  name: string;
  description: string;
  capabilities: AgentCapability[];
  isAvailable: boolean;
  statusMessage?: string;
}

export interface ChatSession {
  id: string;
  title?: string;
  mode: AgentMode;
  status: SessionStatus;
  messages: ChatMessage[];
  context?: {
    leadId?: string;
    signalId?: string;
    playbookId?: string;
    topicId?: string;
    url?: string;
  };
  browserWorkerId?: string;
  createdAt: string;
  updatedAt: string;
  lastMessageAt?: string;
}

export interface ChatSessionSummary {
  id: string;
  title?: string;
  mode: AgentMode;
  status: SessionStatus;
  messageCount: number;
  lastMessage?: string;
  createdAt: string;
  updatedAt: string;
}

// =============================================================================
// API REQUEST/RESPONSE TYPES
// =============================================================================

export interface SendMessageRequest {
  sessionId?: string;
  content: string;
  mode?: AgentMode;
  attachments?: ChatAttachment[];
  context?: {
    leadId?: string;
    signalId?: string;
    playbookId?: string;
    topicId?: string;
    url?: string;
  };
}

export interface SendMessageResponse {
  sessionId: string;
  messageId: string;
  status: 'accepted' | 'queued' | 'error';
  error?: string;
}

export interface CreateSessionRequest {
  mode: AgentMode;
  title?: string;
  context?: {
    leadId?: string;
    signalId?: string;
    playbookId?: string;
    topicId?: string;
    url?: string;
  };
}

export interface CreateSessionResponse {
  session: ChatSession;
}

// =============================================================================
// STREAMING TYPES
// =============================================================================

export type StreamEventType = 
  | 'message_start'
  | 'message_delta'
  | 'message_complete'
  | 'tool_start'
  | 'tool_progress'
  | 'tool_complete'
  | 'error'
  | 'session_update'
  | 'browser_screenshot';

export interface StreamEvent {
  type: StreamEventType;
  sessionId: string;
  messageId?: string;
  data: {
    content?: string;
    toolCall?: ToolCall;
    error?: string;
    session?: Partial<ChatSession>;
    screenshot?: string; // base64
  };
  timestamp: string;
}

// =============================================================================
// HOOK TYPES
// =============================================================================

export interface UseAgentChatOptions {
  sessionId?: string;
  mode?: AgentMode;
  autoConnect?: boolean;
  onMessage?: (message: ChatMessage) => void;
  onStreamEvent?: (event: StreamEvent) => void;
  onError?: (error: string) => void;
  onSessionChange?: (session: ChatSession) => void;
}

export interface UseAgentChatReturn {
  // State
  session: ChatSession | null;
  messages: ChatMessage[];
  isConnected: boolean;
  isLoading: boolean;
  isStreaming: boolean;
  error: string | null;
  
  // Actions
  sendMessage: (content: string, attachments?: ChatAttachment[]) => Promise<void>;
  createSession: (mode: AgentMode, context?: SendMessageRequest['context']) => Promise<ChatSession>;
  switchMode: (mode: AgentMode) => Promise<void>;
  clearMessages: () => void;
  retryLastMessage: () => Promise<void>;
  cancelStreaming: () => void;
  
  // Session management
  loadSession: (sessionId: string) => Promise<void>;
  listSessions: () => Promise<ChatSessionSummary[]>;
  deleteSession: (sessionId: string) => Promise<void>;
}

// =============================================================================
// CONTEXT TYPES
// =============================================================================

export interface AgentChatContextType {
  // Current session
  currentSession: ChatSession | null;
  setCurrentSession: (session: ChatSession | null) => void;
  
  // Mode
  agentMode: AgentMode;
  setAgentMode: (mode: AgentMode) => void;
  
  // Available agents
  agents: AgentInfo[];
  
  // UI state
  isChatOpen: boolean;
  setIsChatOpen: (open: boolean) => void;
  isSidebarExpanded: boolean;
  setIsSidebarExpanded: (expanded: boolean) => void;
}

// =============================================================================
// COMPONENT PROP TYPES
// =============================================================================

export interface ChatInputProps {
  onSend: (content: string, attachments?: ChatAttachment[]) => void;
  disabled?: boolean;
  placeholder?: string;
  mode: AgentMode;
  onModeChange?: (mode: AgentMode) => void;
  showModeSelector?: boolean;
  allowAttachments?: boolean;
}

export interface ChatMessageProps {
  message: ChatMessage;
  isStreaming?: boolean;
  showAvatar?: boolean;
  onRetry?: () => void;
  onCopy?: () => void;
}

export interface ChatMessageListProps {
  messages: ChatMessage[];
  isLoading?: boolean;
  streamingMessageId?: string;
  onLoadMore?: () => void;
  hasMore?: boolean;
}

export interface AgentModeSelectorProps {
  mode: AgentMode;
  onChange: (mode: AgentMode) => void;
  agents: AgentInfo[];
  disabled?: boolean;
  compact?: boolean;
}

export interface ChatSessionListProps {
  sessions: ChatSessionSummary[];
  currentSessionId?: string;
  onSelectSession: (sessionId: string) => void;
  onDeleteSession: (sessionId: string) => void;
  onNewSession: () => void;
}
