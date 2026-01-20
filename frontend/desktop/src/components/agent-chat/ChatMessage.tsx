/**
 * ChatMessage Component
 * Renders a single chat message with support for streaming, tool calls, and attachments
 */

import React, { useState } from 'react';
import { cn } from '@/lib/utils';
import {
  User,
  Bot,
  Copy,
  Check,
  RefreshCw,
  AlertCircle,
  ChevronDown,
  ChevronRight,
  Wrench,
  Paperclip,
  ExternalLink,
  Clock,
} from 'lucide-react';
import type { ChatMessage as ChatMessageType, ToolCall, ChatAttachment } from '@/lib/types/agent-chat';

interface ChatMessageProps {
  message: ChatMessageType;
  isStreaming?: boolean;
  showAvatar?: boolean;
  onRetry?: () => void;
  onCopy?: () => void;
}

export function ChatMessage({
  message,
  isStreaming = false,
  showAvatar = true,
  onRetry,
  onCopy,
}: ChatMessageProps) {
  const [copied, setCopied] = useState(false);
  const [expandedTools, setExpandedTools] = useState<Set<string>>(new Set());

  const isUser = message.role === 'user';
  const isAssistant = message.role === 'assistant';
  const isError = message.status === 'error';

  const handleCopy = () => {
    navigator.clipboard.writeText(message.content);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
    onCopy?.();
  };

  const toggleToolExpanded = (toolId: string) => {
    setExpandedTools(prev => {
      const next = new Set(prev);
      if (next.has(toolId)) {
        next.delete(toolId);
      } else {
        next.add(toolId);
      }
      return next;
    });
  };

  return (
    <div
      className={cn(
        "flex gap-3 px-4 py-3",
        isUser ? "bg-secondary/30" : "bg-transparent"
      )}
    >
      {/* Avatar */}
      {showAvatar && (
        <div
          className={cn(
            "flex-shrink-0 w-8 h-8 rounded-full flex items-center justify-center",
            isUser
              ? "bg-primary text-primary-foreground"
              : isError
              ? "bg-red-500 text-white"
              : "bg-gradient-to-br from-purple-500 to-pink-500 text-white"
          )}
        >
          {isUser ? (
            <User className="w-4 h-4" />
          ) : (
            <Bot className="w-4 h-4" />
          )}
        </div>
      )}

      {/* Content */}
      <div className="flex-1 min-w-0 space-y-2">
        {/* Header */}
        <div className="flex items-center gap-2">
          <span className="font-medium text-sm">
            {isUser ? 'You' : 'Agent'}
          </span>
          <span className="text-xs text-muted-foreground">
            {new Date(message.createdAt).toLocaleTimeString()}
          </span>
          {isStreaming && (
            <span className="flex items-center gap-1 text-xs text-primary">
              <RefreshCw className="w-3 h-3 animate-spin" />
              Thinking...
            </span>
          )}
          {isError && (
            <span className="flex items-center gap-1 text-xs text-red-500">
              <AlertCircle className="w-3 h-3" />
              Error
            </span>
          )}
        </div>

        {/* Attachments */}
        {message.attachments && message.attachments.length > 0 && (
          <div className="flex flex-wrap gap-2">
            {message.attachments.map((attachment) => (
              <AttachmentBadge key={attachment.id} attachment={attachment} />
            ))}
          </div>
        )}

        {/* Message content */}
        <div className="prose prose-sm dark:prose-invert max-w-none">
          {message.content ? (
            <div className="whitespace-pre-wrap">{message.content}</div>
          ) : isStreaming ? (
            <div className="flex items-center gap-1 text-muted-foreground">
              <span className="animate-pulse">...</span>
            </div>
          ) : null}
          
          {/* Streaming cursor */}
          {isStreaming && message.content && (
            <span className="inline-block w-2 h-4 bg-primary animate-pulse ml-0.5" />
          )}
        </div>

        {/* Tool Calls */}
        {message.toolCalls && message.toolCalls.length > 0 && (
          <div className="space-y-2 mt-3">
            {message.toolCalls.map((tool) => (
              <ToolCallDisplay
                key={tool.id}
                tool={tool}
                expanded={expandedTools.has(tool.id)}
                onToggle={() => toggleToolExpanded(tool.id)}
              />
            ))}
          </div>
        )}

        {/* Actions */}
        {isAssistant && !isStreaming && (
          <div className="flex items-center gap-2 mt-2">
            <button
              onClick={handleCopy}
              className="flex items-center gap-1 px-2 py-1 text-xs text-muted-foreground hover:text-foreground hover:bg-secondary rounded transition-colors"
            >
              {copied ? (
                <>
                  <Check className="w-3 h-3" />
                  Copied
                </>
              ) : (
                <>
                  <Copy className="w-3 h-3" />
                  Copy
                </>
              )}
            </button>
            {isError && onRetry && (
              <button
                onClick={onRetry}
                className="flex items-center gap-1 px-2 py-1 text-xs text-red-500 hover:text-red-600 hover:bg-red-100 dark:hover:bg-red-900/30 rounded transition-colors"
              >
                <RefreshCw className="w-3 h-3" />
                Retry
              </button>
            )}
          </div>
        )}

        {/* Token usage */}
        {message.tokens && !isStreaming && (
          <div className="text-xs text-muted-foreground">
            {message.tokens.total} tokens
            {message.model && ` | ${message.model}`}
          </div>
        )}
      </div>
    </div>
  );
}

// =============================================================================
// SUB-COMPONENTS
// =============================================================================

function AttachmentBadge({ attachment }: { attachment: ChatAttachment }) {
  const getIcon = () => {
    switch (attachment.type) {
      case 'url':
        return <ExternalLink className="w-3 h-3" />;
      case 'image':
      case 'screenshot':
        return <Paperclip className="w-3 h-3" />;
      default:
        return <Paperclip className="w-3 h-3" />;
    }
  };

  return (
    <div className="flex items-center gap-1.5 px-2 py-1 bg-secondary rounded text-xs">
      {getIcon()}
      <span className="truncate max-w-32">{attachment.name}</span>
    </div>
  );
}

function ToolCallDisplay({
  tool,
  expanded,
  onToggle,
}: {
  tool: ToolCall;
  expanded: boolean;
  onToggle: () => void;
}) {
  const isRunning = tool.status === 'running';
  const isError = tool.status === 'error';
  const isComplete = tool.status === 'completed';

  return (
    <div className={cn(
      "border rounded-lg overflow-hidden",
      isError ? "border-red-500/50" : "border-border"
    )}>
      {/* Header */}
      <button
        onClick={onToggle}
        className="w-full flex items-center gap-2 px-3 py-2 bg-secondary/50 hover:bg-secondary transition-colors text-left"
      >
        {expanded ? (
          <ChevronDown className="w-4 h-4 text-muted-foreground" />
        ) : (
          <ChevronRight className="w-4 h-4 text-muted-foreground" />
        )}
        <Wrench className={cn(
          "w-4 h-4",
          isRunning && "animate-spin",
          isError ? "text-red-500" : isComplete ? "text-green-500" : "text-muted-foreground"
        )} />
        <span className="font-mono text-sm flex-1">{tool.name}</span>
        {isRunning && (
          <span className="text-xs text-muted-foreground">Running...</span>
        )}
        {tool.durationMs && (
          <span className="flex items-center gap-1 text-xs text-muted-foreground">
            <Clock className="w-3 h-3" />
            {tool.durationMs}ms
          </span>
        )}
      </button>

      {/* Expanded content */}
      {expanded && (
        <div className="p-3 space-y-2 text-xs">
          {/* Arguments */}
          {tool.arguments && Object.keys(tool.arguments).length > 0 && (
            <div>
              <div className="font-medium text-muted-foreground mb-1">Arguments:</div>
              <pre className="p-2 bg-secondary rounded overflow-x-auto">
                {JSON.stringify(tool.arguments, null, 2)}
              </pre>
            </div>
          )}

          {/* Output */}
          {tool.output && (
            <div>
              <div className="font-medium text-muted-foreground mb-1">Output:</div>
              <pre className="p-2 bg-secondary rounded overflow-x-auto max-h-48">
                {typeof tool.output === 'string' ? tool.output : JSON.stringify(tool.output, null, 2)}
              </pre>
            </div>
          )}

          {/* Error */}
          {tool.error && (
            <div className="p-2 bg-red-100 dark:bg-red-900/30 rounded text-red-600 dark:text-red-400">
              {tool.error}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export default ChatMessage;
