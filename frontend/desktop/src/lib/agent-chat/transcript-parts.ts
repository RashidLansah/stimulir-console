import { stripArtifactMarkupFromText, stripControlMarkupFromText } from '@/lib/artifacts/parser';
import type {
  ChatMessage,
  ContentPart,
  MessageChunk,
  ToolCall,
  ToolCallPart,
} from '@/lib/types/agent-chat';

function stripProviderToolCallMarkup(value: string): string {
  return String(value || '')
    .replace(/&lt;minimax:tool_call\b[\s\S]*?&lt;\/minimax:tool_call&gt;/gi, '')
    .replace(/&lt;tool_call\b[\s\S]*?&lt;\/tool_call&gt;/gi, '')
    .replace(/(?:\s*&lt;invoke\b[\s\S]*?&lt;\/invoke&gt;\s*)+/gi, '')
    .replace(/<minimax:tool_call\b[^>]*>[\s\S]*?<\/minimax:tool_call>/gi, '')
    .replace(/<tool_call\b[^>]*>[\s\S]*?<\/tool_call>/gi, '')
    .replace(/(?:\s*<invoke\b[^>]*>[\s\S]*?<\/invoke>\s*)+/gi, '')
    .replace(/\bminimax:tool_call\b\s*(?:<invoke\b[^>]*>[\s\S]*?<\/invoke>\s*)+(?:<\/minimax:tool_call>)?/gi, '')
    .replace(/\btool_call\b\s*(?:<invoke\b[^>]*>[\s\S]*?<\/invoke>\s*)+(?:<\/tool_call>)?/gi, '')
    .replace(/&lt;\/?(?:minimax:tool_call|tool_call|invoke|parameter)[\s\S]*?&gt;/gi, '')
    .replace(/<\/?minimax:tool_call[^>]*>/gi, '')
    .replace(/<\/?tool_call[^>]*>/gi, '')
    .replace(/<\/?invoke[^>]*>/gi, '')
    .replace(/<\/?parameter[^>]*>/gi, '')
    .replace(/\bminimax:tool_call\b/gi, '')
    .replace(/\n{3,}/g, '\n\n');
}

function sanitizeContentText(value: string | undefined): string {
  return stripControlMarkupFromText(stripProviderToolCallMarkup(stripArtifactMarkupFromText(String(value || ''))));
}

function sanitizePlanningText(value: string | undefined): string {
  return stripControlMarkupFromText(stripProviderToolCallMarkup(String(value || '')));
}

function escapeArtifactAttribute(value: string): string {
  return String(value || '')
    .replace(/&/g, '&amp;')
    .replace(/"/g, '&quot;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

function serializeArtifactBlock(artifact: Record<string, unknown>): string | null {
  const identifier = String(artifact.identifier || artifact.id || '').trim() || 'generated-artifact';
  const title = String(artifact.title || '').trim() || 'Generated artifact';
  const type = String(artifact.type || '').trim() || 'text/markdown';
  const content = String(artifact.content || '');
  if (!content.trim() && !title.trim()) return null;
  return `<antArtifact identifier="${escapeArtifactAttribute(identifier)}" type="${escapeArtifactAttribute(type)}" title="${escapeArtifactAttribute(title)}">\n${content}\n</antArtifact>`;
}

function restoreArtifactMarkupFromMetadata(message: ChatMessage): string {
  const rawContent = String(message.content || '');
  if (/<antArtifact\b/i.test(rawContent)) {
    return rawContent;
  }

  const metadata = message.metadata;
  const rawArtifacts = Array.isArray(metadata?.artifacts) ? metadata.artifacts : [];
  if (rawArtifacts.length === 0) {
    return rawContent;
  }

  const blocks = rawArtifacts
    .filter((artifact): artifact is Record<string, unknown> => Boolean(artifact && typeof artifact === 'object'))
    .map((artifact) => serializeArtifactBlock(artifact))
    .filter((block): block is string => Boolean(block && block.trim()));

  if (blocks.length === 0) {
    return rawContent;
  }

  const trimmedContent = rawContent.trim();
  return trimmedContent ? `${trimmedContent}\n\n${blocks.join('\n\n')}` : blocks.join('\n\n');
}

function cloneContentPart(part: ContentPart): ContentPart | null {
  switch (part.type) {
    case 'text': {
      const text = sanitizeContentText(part.text);
      if (!text.trim() && !part.streaming) return null;
      return { ...part, text };
    }
    case 'reasoning':
    case 'analysis': {
      const text = sanitizePlanningText(part.text);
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
    (part) =>
      (part.type === 'reasoning' || part.type === 'analysis') &&
      (String(part.text || '').trim().length > 0 || Boolean(part.streaming)),
  );
  if (!hasReasoningPart) {
    const reasoningText = String(message.reasoning || message.thinking || '');
    const hasReasoningTiming =
      Boolean(message.thinkingStartedAt) ||
      (typeof message.thinkingDurationMs === 'number' && Number.isFinite(message.thinkingDurationMs));
    if (reasoningText.trim() || hasReasoningTiming) {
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
  const restoredContent = restoreArtifactMarkupFromMetadata(message);
  const sanitizedContent = String(restoredContent || '') === 'undefined' || String(restoredContent || '') === 'null'
    ? ''
    : String(restoredContent || '');
  const sanitizedMessage: ChatMessage = {
    ...message,
    content: sanitizedContent,
  };
  return {
    ...sanitizedMessage,
    contentParts: normalizeMessageContentParts(sanitizedMessage),
  };
}
