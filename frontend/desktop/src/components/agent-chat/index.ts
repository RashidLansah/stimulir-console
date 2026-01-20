/**
 * Agent Chat Components
 * Unified chat interface for browser and code agents
 */

export { AgentChat } from './AgentChat';
export { ChatMessage } from './ChatMessage';
export { ChatInput } from './ChatInput';
export { FloatingChatButton } from './FloatingChatButton';

// Re-export types for convenience
export type {
  AgentMode,
  ChatSession,
  ChatMessage as ChatMessageType,
  ChatAttachment,
  StreamEvent,
  UseAgentChatOptions,
  UseAgentChatReturn,
} from '@/lib/types/agent-chat';
