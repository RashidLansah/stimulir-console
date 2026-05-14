/**
 * Agent Chat Type Definitions
 * Types for the unified chat interface with browser and code agents
 */

// =============================================================================
// ENUMS
// =============================================================================

export type AgentMode = 'chat' | 'browser' | 'code' | 'auto' | 'channels';

export type PlatformModelMode = 'llm_direct' | 'd2l_only' | 'd2l_chain';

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
  | 'task'
  | 'artifact'
  | 'screenshot'
  | 'developer_worker'
  | 'tool';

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

// =============================================================================
// ACTION PROPOSAL TYPES
// =============================================================================

export type ActionType =
  | 'send_email'
  | 'send_linkedin_message'
  | 'send_twitter_dm'
  | 'schedule_call'
  | 'post_linkedin'
  | 'post_twitter'
  | 'post_reddit'
  | 'reply_to_thread'
  | 'update_lead_stage'
  | 'assign_lead'
  | 'create_lead'
  | 'enrich_lead'
  | 'qualify_signal'
  | 'dismiss_signal'
  | 'generate_artifact'
  | 'update_playbook'
  | 'attio_create_task'
  // Notion (chat-driven, confirm-before-write)
  | 'notion_create_page'
  | 'notion_append_blocks'
  | 'notion_update_page'
  | 'notion_add_database_item';

export interface ActionProposal {
  action_type: ActionType;
  title: string;
  description: string;
  target_type?: string;
  target_id?: string;
  payload: Record<string, any>;
  confidence: number;
  reasoning: string;
}

export interface ActionChatResponse {
  success: boolean;
  content?: string;
  proposed_actions?: ActionProposal[];
  error?: string;
  model?: string;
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

/** A typed chunk in an interleaved prose/widget response stream. */
export interface MessageChunk {
  id: string;
  type: 'prose' | 'html_widget';
  content: string;
  /** True while this chunk is still receiving deltas. */
  streaming: boolean;
}

export interface TextPart {
  type: 'text';
  text: string;
  streaming?: boolean;
}

export interface ReasoningPart {
  type: 'reasoning';
  text: string;
  streaming?: boolean;
}

export interface AnalysisPart {
  type: 'analysis';
  text: string;
  streaming?: boolean;
}

export interface ToolCallPart {
  type: 'tool_call';
  toolCallId: string;
  name: string;
  args: Record<string, unknown>;
  status: 'pending' | 'running' | 'completed' | 'error';
  result?: unknown;
  error?: string;
  durationMs?: number;
}

export interface FileRefPart {
  type: 'file_ref';
  path: string;
  action: 'create' | 'modify' | 'delete' | string;
  diff?: string;
}

export interface StatusPart {
  type: 'status';
  label: string;
  detail?: string;
  phase?: string;
  statusFamily?: string;
  workerType?: string;
  taskId?: string;
}

export interface WidgetPart {
  type: 'widget';
  html: string;
  streaming?: boolean;
  widgetId?: string;
}

export type ChatStreamEventKind =
  | 'skill'
  | 'phase'
  | 'runtime'
  | 'tool'
  | 'artifact'
  | 'status'
  | 'input';

export type ChatStreamEventStatus =
  | 'pending'
  | 'active'
  | 'running'
  | 'complete'
  | 'error'
  | 'blocked';

/**
 * Structured live stream event used by the UI to render status lanes without
 * collapsing skill, phase, tool, and artifact state into one mutable string.
 */
export interface ChatStreamEvent {
  id: string;
  kind: ChatStreamEventKind;
  label: string;
  detail?: string;
  status?: ChatStreamEventStatus;
  startedAt?: string;
  updatedAt?: string;
  completedAt?: string;
  seq?: number;
}

export type ContentPart =
  | TextPart
  | ReasoningPart
  | AnalysisPart
  | ToolCallPart
  | FileRefPart
  | StatusPart
  | WidgetPart;

export interface ChatMessage {
  id: string;
  sessionId: string;
  role: MessageRole;
  content: string;
  status: MessageStatus;
  metadata?: Record<string, any>;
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

  // Browser execution fields (for browser mode)
  thinking?: string;
  thinkingDurationMs?: number;
  thinkingStartedAt?: string;
  browserSteps?: BrowserExecutionStep[];
  traceId?: string;
  activity?: string;
  activityStartedAt?: string;
  streamEvents?: ChatStreamEvent[];
  skillName?: string;
  runtimeLane?: 'code-runtime' | 'direct' | 'sandbox' | string;
  runtimeLabel?: string;
  parentMessageId?: string | null;
  branchId?: string | null;
  sourceMessageId?: string | null;
  versionIndex?: number | null;
  turnIndex?: number | null;
  versionCount?: number | null;
  selectedVersionIndex?: number | null;
  siblingMessageIds?: string[] | null;

  /** Typed content chunks from the StreamChunker (prose/html_widget interleaving). */
  chunks?: MessageChunk[];

  /** Interleaved content parts — ordered by arrival time for DenchClaw-quality rendering.
   * When present, the ContentParts renderer is used instead of flat text + appended tools. */
  contentParts?: ContentPart[];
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
    metadata?: Record<string, any>;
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
    metadata?: Record<string, any>;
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
    metadata?: Record<string, any>;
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
  | 'runtime_selected'
  | 'runtime_checkpoint'
  | 'skill_matched'
  | 'skill_activated'
  | 'tool_start'
  | 'tool_progress'
  | 'tool_complete'
  | 'tool_call_start'
  | 'tool_call_result'
  | 'tool_call_error'
  | 'artifact_start'
  | 'artifact_delta'
  | 'artifact_complete'
  | 'artifact_error'
  | 'widget_block'
  | 'reasoning_start'
  | 'reasoning_delta'
  | 'reasoning_done'
  | 'phase'
  | 'agent_input_request'
  | 'agent_input_resolved'
  | 'error'
  | 'session_update'
  | 'browser_screenshot'
  | 'file_change'
  | 'status_update'
  | 'stream_reset';

export interface StreamEvent {
  type: StreamEventType;
  sessionId: string;
  messageId?: string;
  skill_id?: string;
  skill_name?: string;
  output_format?: string;
  format?: string;
  inline?: boolean;
  widget_type?: string;
  runtime_lane?: string;
  runtime_label?: string;
  content?: string;
  delta?: string;
  content_kind?: string;
  reasoning?: string;
  phase?: string;
  label?: string;
  detail?: string;
  status_family?: string;
  worker_type?: string;
  error?: string;
  error_code?: string;
  trace_id?: string;
  provider?: string;
  model?: string;
  quality_failures?: string[];
  request_id?: string;
  chat_session_id?: string;
  task_id?: string;
  workspace_domain?: string;
  business_profile_id?: string;
  title?: string;
  artifact?: {
    id?: string;
    identifier?: string;
    title?: string;
    type?: string;
    content?: string;
  };
  tool_call_id?: string;
  tool_name?: string;
  arguments?: Record<string, any>;
  result?: any;
  output?: any;
  invocationId?: string;
  cards?: any[];
  data: {
    content?: string;
    toolCall?: ToolCall;
    error?: string;
    error_code?: string;
    trace_id?: string;
    provider?: string;
    model?: string;
    quality_failures?: string[];
    reasoning?: string;
    request_id?: string;
    chat_session_id?: string;
    task_id?: string;
    workspace_domain?: string;
    business_profile_id?: string;
    input_schema?: Record<string, any>;
    title?: string;
    message?: string;
    phase?: string;
    runtime_lane?: string;
    runtime_label?: string;
    session?: Partial<ChatSession>;
    screenshot?: string; // base64
    // Interleaved content events
    path?: string;
    action?: string;
    diff?: string;
    label?: string;
    detail?: string;
    status_family?: string;
    worker_type?: string;
    artifact?: {
      id?: string;
      identifier?: string;
      title?: string;
      type?: string;
      content?: string;
    };
  };
  timestamp: string;
}

// =============================================================================
// HOOK TYPES
// =============================================================================

export interface UseAgentChatOptions {
  sessionId?: string;
  mode?: AgentMode;
  platformModelMode?: PlatformModelMode;
  /**
   * Which SSE "simple chat" transport to use for mode='chat'.
   * Defaults to 'finance' to preserve existing behavior.
   */
  transport?: 'finance' | 'engineering' | 'growth' | 'legal';
  autoConnect?: boolean;
  onMessage?: (message: ChatMessage) => void;
  onStreamEvent?: (event: StreamEvent) => void;
  onError?: (error: string) => void;
  onSessionChange?: (session: ChatSession) => void;
}

// Import Auto mode types from API
import type { AutoModeActionProposal, BrowserVncUrlResponse, ChatRun } from '../api/agent-chat';
import type { RuntimeExtAppCard } from '../api/capabilities';

export interface UseAgentChatReturn {
  // State
  session: ChatSession | null;
  messages: ChatMessage[];
  isConnected: boolean;
  isLoading: boolean;
  isStreaming: boolean;
  error: string | null;
  pendingActions: ActionProposal[]; // Proposed actions awaiting confirmation
  extAppCards: RuntimeExtAppCard[];
  queuedChatRuns: ChatRun[];

  // Auto mode state
  autoModeAction: AutoModeActionProposal | null;
  autoExecuteEnabled: boolean;
  lastIntentType: string | null;
  isAutoExecuting: boolean;
  autoExecutionId: string | null;

  // Browser mode state
  isBrowserExecuting: boolean;
  browserExecutionId: string | null;
  browserVncUrl: string | null;
  browserVncInfo: BrowserVncUrlResponse | null;

  // Code mode state
  isCodeExecuting: boolean;
  codeExecutionId: string | null;
  lastGeneratedCode: string | null;
  selectedModel: string;
  setSelectedModel: (model: string) => void;

  // Actions
  sendMessage: (
    content: string,
    attachments?: ChatAttachment[],
    opts?: {
      attachmentsMode?: 'per_message' | 'pinned';
      systemPreamble?: string;
      reasoningEffort?: 'minimal' | 'low' | 'high' | 'xhigh';
    }
  ) => Promise<void>;
  createSession: (mode: AgentMode, context?: SendMessageRequest['context']) => Promise<ChatSession>;
  switchMode: (mode: AgentMode) => Promise<void>;
  clearMessages: () => void;
  retryLastMessage: () => Promise<void>;
  cancelStreaming: () => void;
  editQueuedChatRun: (runId: string, nextPrompt: string) => Promise<void>;
  deleteQueuedChatRun: (runId: string) => Promise<void>;
  advanceQueuedChatRun: (runId: string) => Promise<void>;

  // Action execution
  executeAction: (action: ActionProposal) => Promise<{ success: boolean; message?: string; error?: string }>;
  dismissAction: (action: ActionProposal) => void;
  clearPendingActions: () => void;
  clearExtAppCards: () => void;
  setExtAppCards: (
    value: RuntimeExtAppCard[] | ((prev: RuntimeExtAppCard[]) => RuntimeExtAppCard[])
  ) => void;
  persistArtifact: (payload: {
    messageId: string;
    artifactId: string;
    title: string;
    type: string;
    content: string;
  }) => Promise<ChatMessage | null>;
  editMessageAndBranch: (messageId: string, content: string) => Promise<void>;
  regenerateMessageBranch: (messageId: string) => Promise<void>;
  selectMessageVersion: (messageId: string) => Promise<void>;

  // Auto mode actions
  executeAutoModeAction: (action: AutoModeActionProposal, autoExecuted?: boolean) => Promise<{ success: boolean; message?: string; error?: string }>;
  cancelAutoModeAction: (action: AutoModeActionProposal) => Promise<void>;
  toggleAutoExecute: (enabled: boolean) => Promise<void>;
  clearAutoModeAction: () => void;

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
