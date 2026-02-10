/**
 * ChatMessage Component
 * Renders a single chat message with support for streaming, tool calls, and attachments
 */

import React, { useState, memo } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { Prism as SyntaxHighlighter } from 'react-syntax-highlighter';
import { oneLight } from 'react-syntax-highlighter/dist/esm/styles/prism';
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
  Eye,
  EyeOff,
  Code,
  FileCode2,
} from 'lucide-react';
import type { ChatMessage as ChatMessageType, ToolCall, ChatAttachment, BrowserExecutionStep } from '@/lib/types/agent-chat';
import { ThinkingBlock } from './ThinkingBlock';
import { parseArtifactsFromText, stripArtifactMarkupFromText } from '@/lib/artifacts/parser';
import type { ParsedArtifactPayload } from '@/lib/types/artifacts';

interface ChatMessageProps {
  message: ChatMessageType;
  isStreaming?: boolean;
  showAvatar?: boolean;
  onRetry?: () => void;
  onCopy?: () => void;
  /** Browser view controls (for browser mode) */
  showBrowserView?: boolean;
  onToggleBrowserView?: () => void;
  /** Whether this is a browser mode message */
  isBrowserMode?: boolean;
  onOpenArtifact?: (artifact: ParsedArtifactPayload) => void;
}

export function ChatMessage({
  message,
  isStreaming = false,
  showAvatar = true,
  onRetry,
  onCopy,
  showBrowserView,
  onToggleBrowserView,
  isBrowserMode = false,
  onOpenArtifact,
}: ChatMessageProps) {
  const [copied, setCopied] = useState(false);
  const [expandedTools, setExpandedTools] = useState<Set<string>>(new Set());

  const isUser = message.role === 'user';
  const isAssistant = message.role === 'assistant';
  const isError = message.status === 'error';
  const inlineArtifacts = isAssistant ? parseArtifactsFromText(message.content || '') : [];
  const visibleContent = isAssistant ? stripArtifactMarkupFromText(message.content || '') : message.content;
  const isArtifactStreaming = isAssistant && isStreaming && /<antArtifact\b/i.test(message.content || '');
  const artifactOnlyNotice =
    isAssistant && !isStreaming && !visibleContent?.trim() && inlineArtifacts.length > 0
      ? `Generated ${inlineArtifacts.length} artifact${inlineArtifacts.length > 1 ? 's' : ''}. Open it from the card below.`
      : '';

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
          {/* Browser View Toggle - shown during browser mode execution */}
          {isBrowserMode && onToggleBrowserView && (
            <button
              onClick={onToggleBrowserView}
              className="flex items-center gap-1 px-2 py-0.5 text-xs text-muted-foreground hover:text-foreground hover:bg-secondary rounded transition-colors"
              title={showBrowserView ? "Hide browser view" : "Show browser view"}
            >
              {showBrowserView ? (
                <>
                  <EyeOff className="w-3 h-3" />
                  <span className="hidden sm:inline">Hide</span>
                </>
              ) : (
                <>
                  <Eye className="w-3 h-3" />
                  <span className="hidden sm:inline">Watch</span>
                </>
              )}
            </button>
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
        <div className="prose prose-neutral max-w-none text-[15px] leading-7 prose-headings:mb-2 prose-headings:mt-5 prose-headings:font-semibold prose-p:my-3 prose-ul:my-3 prose-ol:my-3 prose-li:my-1 prose-li:marker:text-muted-foreground prose-strong:font-semibold prose-code:rounded prose-code:bg-secondary/70 prose-code:px-1.5 prose-code:py-0.5 prose-code:font-medium prose-code:before:content-none prose-code:after:content-none prose-pre:my-3 prose-pre:overflow-x-auto prose-a:text-primary prose-a:no-underline hover:prose-a:underline">
          {visibleContent ? (
            <MarkdownContent content={visibleContent} />
          ) : isArtifactStreaming ? (
            <p className="text-sm text-muted-foreground">Generating visual artifact...</p>
          ) : artifactOnlyNotice ? (
            <p className="text-sm text-muted-foreground">{artifactOnlyNotice}</p>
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

        {/* Browser Thinking/Steps Block (ChatGPT-style collapsible) */}
        {(message.thinking || message.browserSteps) && (
          <ThinkingBlock
            thinking={message.thinking}
            thinkingDurationMs={message.thinkingDurationMs}
            steps={message.browserSteps}
            traceId={message.traceId}
            isExecuting={isStreaming && !message.content}
          />
        )}

        {inlineArtifacts.length > 0 && (
          <div className="space-y-2">
            {inlineArtifacts.map((artifact, index) => (
              <button
                key={`${artifact.identifier || artifact.id || index}`}
                type="button"
                onClick={() => onOpenArtifact?.(artifact)}
                className="flex w-full items-start gap-3 rounded-lg border border-border bg-card px-3 py-2 text-left hover:bg-secondary/40"
              >
                <div className="mt-0.5 rounded-md bg-secondary p-1.5 text-muted-foreground">
                  <FileCode2 className="h-3.5 w-3.5" />
                </div>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium text-foreground">
                    {artifact.title || artifact.identifier || 'Generated artifact'}
                  </p>
                  <p className="truncate text-xs text-muted-foreground">
                    {artifact.type || 'text/markdown'}
                  </p>
                </div>
                <span className="text-xs font-medium text-primary">Open</span>
              </button>
            ))}
          </div>
        )}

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

/**
 * Collapsible code block component for generated code
 */
function CollapsibleCodeBlock({
  code,
  language,
  title = 'Generated Code',
  defaultExpanded = false,
}: {
  code: string;
  language: string;
  title?: string;
  defaultExpanded?: boolean;
}) {
  const [expanded, setExpanded] = useState(defaultExpanded);
  const [copied, setCopied] = useState(false);

  const handleCopy = (e: React.MouseEvent) => {
    e.stopPropagation();
    navigator.clipboard.writeText(code);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <div className="border border-border rounded-lg overflow-hidden my-2">
      {/* Header - clickable to toggle */}
      <button
        onClick={() => setExpanded(!expanded)}
        className="w-full flex items-center gap-2 px-3 py-2 bg-secondary/50 hover:bg-secondary transition-colors text-left"
      >
        {expanded ? (
          <ChevronDown className="w-4 h-4 text-muted-foreground" />
        ) : (
          <ChevronRight className="w-4 h-4 text-muted-foreground" />
        )}
        <Code className="w-4 h-4 text-green-500" />
        <span className="font-medium text-sm flex-1">{title}</span>
        <span className="text-xs text-muted-foreground px-2 py-0.5 bg-secondary rounded">
          {language}
        </span>
        <button
          onClick={handleCopy}
          className="p-1 hover:bg-secondary rounded transition-colors text-muted-foreground hover:text-foreground"
          title="Copy code"
        >
          {copied ? <Check className="w-3.5 h-3.5 text-green-500" /> : <Copy className="w-3.5 h-3.5" />}
        </button>
      </button>

      {/* Code content - collapsible */}
      {expanded && (
        <div className="border-t border-border">
          <SyntaxHighlighter
            style={oneLight as { [key: string]: React.CSSProperties }}
            language={language}
            PreTag="div"
            className="!rounded-none !my-0 text-sm"
            customStyle={{ margin: 0, borderRadius: 0, background: '#f8fafc' }}
          >
            {code}
          </SyntaxHighlighter>
        </div>
      )}
    </div>
  );
}

/**
 * Parses content and extracts generated code blocks for special rendering
 */
function parseGeneratedCode(content: string): {
  beforeCode: string;
  generatedCode: { code: string; language: string } | null;
  afterCode: string;
} {
  // Pattern to match **Generated Code:** followed by a code block
  const generatedCodePattern = /\*\*Generated Code:\*\*\s*```(\w*)\n([\s\S]*?)```/;
  const match = content.match(generatedCodePattern);

  if (!match) {
    return { beforeCode: content, generatedCode: null, afterCode: '' };
  }

  const fullMatch = match[0];
  const language = match[1] || 'python';
  const code = match[2].trim();
  const matchIndex = content.indexOf(fullMatch);

  return {
    beforeCode: content.slice(0, matchIndex).trim(),
    generatedCode: { code, language },
    afterCode: content.slice(matchIndex + fullMatch.length).trim(),
  };
}

/**
 * Renders markdown content with syntax highlighting for code blocks
 * Generated code blocks are rendered as collapsible (default collapsed)
 */
const MarkdownContent = memo(function MarkdownContent({ content }: { content: string }) {
  // Parse out generated code for special rendering
  const { beforeCode, generatedCode, afterCode } = parseGeneratedCode(content);

  const renderMarkdown = (text: string) => (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      components={{
        // Code blocks with syntax highlighting
        code({ node, className, children, ...props }) {
          const match = /language-(\w+)/.exec(className || '');
          const isInline = !match && !className;

          if (isInline) {
            return (
              <code
                className="px-1.5 py-0.5 bg-secondary rounded text-sm font-mono"
                {...props}
              >
                {children}
              </code>
            );
          }

          return (
            <SyntaxHighlighter
              style={oneLight as { [key: string]: React.CSSProperties }}
              language={match ? match[1] : 'text'}
              PreTag="div"
              className="rounded-lg border border-border text-sm !my-2"
              customStyle={{ background: '#f8fafc' }}
            >
              {String(children).replace(/\n$/, '')}
            </SyntaxHighlighter>
          );
        },
        // Links open in new tab
        a({ href, children, ...props }) {
          return (
            <a
              href={href}
              target="_blank"
              rel="noopener noreferrer"
              className="text-primary hover:underline"
              {...props}
            >
              {children}
            </a>
          );
        },
        // Style lists properly
        ul({ children, ...props }) {
          return (
            <ul className="list-disc list-inside space-y-1" {...props}>
              {children}
            </ul>
          );
        },
        ol({ children, ...props }) {
          return (
            <ol className="list-decimal list-inside space-y-1" {...props}>
              {children}
            </ol>
          );
        },
        // Style blockquotes
        blockquote({ children, ...props }) {
          return (
            <blockquote
              className="border-l-4 border-primary/50 pl-4 italic text-muted-foreground"
              {...props}
            >
              {children}
            </blockquote>
          );
        },
        // Style tables
        table({ children, ...props }) {
          return (
            <div className="overflow-x-auto my-2">
              <table className="min-w-full border-collapse border border-border" {...props}>
                {children}
              </table>
            </div>
          );
        },
        th({ children, ...props }) {
          return (
            <th className="border border-border bg-secondary px-3 py-2 text-left font-medium" {...props}>
              {children}
            </th>
          );
        },
        td({ children, ...props }) {
          return (
            <td className="border border-border px-3 py-2" {...props}>
              {children}
            </td>
          );
        },
      }}
    >
      {text}
    </ReactMarkdown>
  );

  // If no generated code, render normally
  if (!generatedCode) {
    return renderMarkdown(content);
  }

  // Render with collapsible generated code block
  return (
    <>
      {beforeCode && renderMarkdown(beforeCode)}
      <CollapsibleCodeBlock
        code={generatedCode.code}
        language={generatedCode.language}
        title="Generated Code"
        defaultExpanded={false}
      />
      {afterCode && renderMarkdown(afterCode)}
    </>
  );
});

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
