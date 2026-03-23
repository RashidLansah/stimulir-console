export type ExtAppEntryKind =
  | 'message'
  | 'tool_call'
  | 'tool_result'
  | 'status'
  | 'permission'
  | 'question'
  | 'error'
  | 'system'
  | 'unknown';

export interface ExtAppTranscriptMessage {
  id: string;
  role: string;
  content: string;
  sequenceNumber: number;
  createdAt: string;
}

export interface ExtAppConversation {
  id: string;
  title: string;
  businessProfileId: string;
  sandboxSessionId?: string | null;
  contextType: string;
  createdAt: string;
  updatedAt: string;
  messages: ExtAppTranscriptMessage[];
  pendingRequests: Record<string, unknown>[];
}

export interface ExtAppConversationCreateRequest {
  businessProfileId: string;
  title?: string;
  workingDirectory?: string;
  workspaceDomain?: string;
  taskId?: string;
  context?: Record<string, unknown>;
}

export interface ExtAppConversationMessageRequest {
  content: string;
  workingDirectory?: string;
  context?: Record<string, unknown>;
}

export interface ExtAppEntry {
  id: string;
  kind?: ExtAppEntryKind;
  role?: string;
  status?: string;
  text?: string;
  delta?: string;
  content?: Array<Record<string, unknown>>;
  parentId?: string | null;
  nativeItemId?: string | null;
  action?: string;
  metadata?: Record<string, unknown> | null;
  prompt?: string;
  options?: string[];
  response?: unknown;
  message?: string;
  code?: string | null;
  details?: unknown;
  location?: string | null;
}

export interface ExtAppStreamEvent {
  type: string;
  conversationId: string;
  eventId?: string | null;
  sequence?: number;
  time?: string;
  source?: string;
  synthetic?: boolean;
  entry?: ExtAppEntry;
  data?: Record<string, unknown>;
  sandboxSessionId?: string;
  content?: string;
  assistantMessage?: string;
}

export interface ExtAppSendMessageResponse {
  success: boolean;
  conversationId: string;
  sandboxSessionId: string;
  assistantMessage: string;
  eventCount: number;
}
