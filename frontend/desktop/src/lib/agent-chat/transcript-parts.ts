import { stripArtifactMarkupFromText } from '@/lib/artifacts/parser';
import type {
  ChatMessage,
  ContentPart,
  MessageChunk,
  ToolCall,
  ToolCallPart,
} from '@/lib/types/agent-chat';

function sanitizeContentText(value: string | undefined): string {
  return stripArtifactMarkupFromText(String(value || ''));
}

function cloneContentPart(part: ContentPart): ContentPart | null {
  switch (part.type) {
    case 'text': {
      const text = String(part.text || '');
      if (!text.trim() && !part.streaming) return null;
      return { ...part, text };
    }
    case 'reasoning':
    case 'analysis': {
      const text = String(part.text || '');
      if (!text.trim()) return null;
      return { ...part, text };
    }
    case 'widget': {
      const html = String(part.html || '');
      if (!html.trim() && !part.streaming) return null;
      return { ...part, html };
    }
    default:
      return { ...part };
  }
}

function partFromToolCall(tool: ToolCall): ToolCallPart {
  return {
    type: 'tool_call',
    toolCallId: tool.id,
    name: tool.name,
    args: tool.arguments || {},
    status: tool.status,
    result: tool.output,
    error: tool.error,
    durationMs: tool.durationMs,
  };
}

function partFromChunk(chunk: MessageChunk): ContentPart | null {
  if (chunk.type === 'html_widget') {
    if (!String(chunk.content || '').trim() && !chunk.streaming) return null;
    return {
      type: 'widget',
      html: String(chunk.content || ''),
      streaming: chunk.streaming,
      widgetId: chunk.id,
    };
  }

  const text = sanitizeContentText(chunk.content);
  if (!text.trim() && !chunk.streaming) return null;
  return {
    type: 'text',
    text,
    streaming: chunk.streaming,
  };
}

function insertPrimaryTextPart(parts: ContentPart[], part: ContentPart): void {
  const insertionIndex = parts.findIndex(
    (existing) =>
      existing.type === 'tool_call' ||
      existing.type === 'file_ref' ||
      existing.type === 'status' ||
      existing.type === 'widget' ||
      existing.type === 'text',
  );
  if (insertionIndex < 0) {
    parts.push(part);
    return;
  }
  parts.splice(insertionIndex, 0, part);
}

export function normalizeMessageContentParts(message: ChatMessage): ContentPart[] {
  const normalized: ContentPart[] = [];

  for (const part of message.contentParts || []) {
    const cloned = cloneContentPart(part);
    if (cloned) normalized.push(cloned);
  }

  if (normalized.length === 0) {
    for (const chunk of message.chunks || []) {
      const chunkPart = partFromChunk(chunk);
      if (chunkPart) normalized.push(chunkPart);
    }
  }

  const hasReasoningPart = normalized.some(
    (part) => part.type === 'reasoning' && String(part.text || '').trim().length > 0,
  );
  if (!hasReasoningPart) {
    const reasoningText = String(message.reasoning || message.thinking || '');
    if (reasoningText.trim()) {
      normalized.unshift({
        type: 'reasoning',
        text: reasoningText,
        streaming: message.status === 'streaming' && !message.completedAt,
      });
    }
  }

  const hasRenderableBodyPart = normalized.some((part) => {
    if (part.type === 'text') return String(part.text || '').trim().length > 0;
    if (part.type === 'widget') return Boolean(String(part.html || '').trim()) || Boolean(part.streaming);
    return false;
  });
  const visibleContent = sanitizeContentText(message.content);
  if (!hasRenderableBodyPart && visibleContent.trim()) {
    insertPrimaryTextPart(normalized, {
      type: 'text',
      text: visibleContent,
      streaming: message.status === 'streaming' && !message.completedAt,
    });
  }

  const hasToolCallPart = normalized.some((part) => part.type === 'tool_call');
  if (!hasToolCallPart) {
    for (const tool of message.toolCalls || []) {
      normalized.push(partFromToolCall(tool));
    }
  }

  return normalized;
}

export function hydrateMessageTranscript(message: ChatMessage): ChatMessage {
  const sanitizedContent = String(message.content || '') === 'undefined' || String(message.content || '') === 'null'
    ? ''
    : String(message.content || '');
  const sanitizedMessage: ChatMessage = {
    ...message,
    content: sanitizedContent,
  };
  return {
    ...sanitizedMessage,
    contentParts: normalizeMessageContentParts(sanitizedMessage),
  };
}
