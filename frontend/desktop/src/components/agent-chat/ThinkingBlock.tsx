/**
 * ThinkingBlock Component
 *
 * Collapsible block for displaying LLM thinking and browser execution steps.
 * Styled like ChatGPT's "Thought for X seconds" expandable section.
 *
 * Features:
 * - Collapsed: Shows "Navigated in X seconds" with sparkle icon
 * - Expanded: Shows thinking process and execution steps
 * - Link to full trace in Traces tab
 */

import React, { useState } from 'react';
import { cn } from '@/lib/utils';
import {
  ChevronDown,
  ChevronRight,
  Sparkles,
  Globe,
  MousePointer,
  Type,
  Eye,
  Download,
  CheckCircle,
  XCircle,
  ExternalLink,
  Clock,
} from 'lucide-react';
import type { BrowserExecutionStep } from '@/lib/api/agent-chat';

interface ThinkingBlockProps {
  /** LLM thinking/reasoning text */
  thinking?: string;
  /** Duration of thinking in milliseconds */
  thinkingDurationMs?: number;
  /** Browser execution steps */
  steps?: BrowserExecutionStep[];
  /** Trace ID for linking to full trace */
  traceId?: string;
  /** Whether this is currently executing */
  isExecuting?: boolean;
}

const ACTION_ICONS: Record<string, React.ElementType> = {
  navigate: Globe,
  click: MousePointer,
  type: Type,
  extract: Download,
  screenshot: Eye,
  default: Sparkles,
};

function getActionIcon(action: string): React.ElementType {
  const normalizedAction = action.toLowerCase();
  for (const [key, Icon] of Object.entries(ACTION_ICONS)) {
    if (normalizedAction.includes(key)) {
      return Icon;
    }
  }
  return ACTION_ICONS.default;
}

function formatDuration(ms: number): string {
  if (ms < 1000) return `${ms}ms`;
  const seconds = Math.round(ms / 1000);
  if (seconds === 1) return '1 second';
  return `${seconds} seconds`;
}

export function ThinkingBlock({
  thinking,
  thinkingDurationMs,
  steps,
  traceId,
  isExecuting = false,
}: ThinkingBlockProps) {
  const [isExpanded, setIsExpanded] = useState(false);

  const hasContent = thinking || (steps && steps.length > 0);
  if (!hasContent && !isExecuting) return null;

  const stepCount = steps?.length || 0;
  const successCount = steps?.filter((s) => s.success).length || 0;
  const hasErrors = steps?.some((s) => !s.success);

  return (
    <div className="my-2">
      {/* Collapsed Header - Click to expand */}
      <button
        onClick={() => setIsExpanded(!isExpanded)}
        className={cn(
          "w-full flex items-center gap-2 px-3 py-2 rounded-lg text-left transition-colors",
          "bg-secondary/30 hover:bg-secondary/50",
          "text-sm text-muted-foreground"
        )}
      >
        {/* Expand/Collapse Icon */}
        {isExpanded ? (
          <ChevronDown className="w-4 h-4 flex-shrink-0" />
        ) : (
          <ChevronRight className="w-4 h-4 flex-shrink-0" />
        )}

        {/* Sparkle Icon */}
        <Sparkles
          className={cn(
            "w-4 h-4 flex-shrink-0",
            isExecuting && "animate-pulse text-primary"
          )}
        />

        {/* Status Text */}
        <span className="flex-1">
          {isExecuting ? (
            <span className="text-primary">Navigating...</span>
          ) : (
            <>
              Navigated
              {thinkingDurationMs && (
                <span className="text-muted-foreground/70">
                  {' '}in {formatDuration(thinkingDurationMs)}
                </span>
              )}
              {stepCount > 0 && (
                <span className="text-muted-foreground/70">
                  {' '}• {stepCount} step{stepCount !== 1 ? 's' : ''}
                </span>
              )}
            </>
          )}
        </span>

        {/* Status Badge */}
        {!isExecuting && stepCount > 0 && (
          <span
            className={cn(
              "px-1.5 py-0.5 rounded text-xs",
              hasErrors
                ? "bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400"
                : "bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400"
            )}
          >
            {hasErrors ? `${successCount}/${stepCount}` : 'Complete'}
          </span>
        )}
      </button>

      {/* Expanded Content */}
      {isExpanded && (
        <div className="mt-2 pl-4 border-l-2 border-secondary/50 space-y-3">
          {/* Thinking Section */}
          {thinking && (
            <div className="space-y-1">
              <div className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
                Thinking
              </div>
              <div className="text-sm text-muted-foreground bg-secondary/20 rounded-lg p-3 whitespace-pre-wrap">
                {thinking}
              </div>
            </div>
          )}

          {/* Steps Section */}
          {steps && steps.length > 0 && (
            <div className="space-y-1">
              <div className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
                Steps
              </div>
              <div className="space-y-1">
                {steps.map((step, index) => {
                  const Icon = getActionIcon(step.action);
                  return (
                    <div
                      key={index}
                      className={cn(
                        "flex items-start gap-2 px-3 py-2 rounded-lg text-sm",
                        "bg-secondary/20",
                        !step.success && "bg-red-50 dark:bg-red-900/10"
                      )}
                    >
                      {/* Step Icon */}
                      <div
                        className={cn(
                          "flex-shrink-0 w-5 h-5 rounded-full flex items-center justify-center mt-0.5",
                          step.success
                            ? "bg-green-100 text-green-600 dark:bg-green-900/30 dark:text-green-400"
                            : "bg-red-100 text-red-600 dark:bg-red-900/30 dark:text-red-400"
                        )}
                      >
                        {step.success ? (
                          <Icon className="w-3 h-3" />
                        ) : (
                          <XCircle className="w-3 h-3" />
                        )}
                      </div>

                      {/* Step Content */}
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="font-medium capitalize">
                            {step.action}
                          </span>
                          {step.duration_ms && (
                            <span className="text-xs text-muted-foreground flex items-center gap-1">
                              <Clock className="w-3 h-3" />
                              {step.duration_ms}ms
                            </span>
                          )}
                        </div>
                        <div className="text-muted-foreground truncate">
                          {step.description}
                        </div>
                        {step.url && (
                          <div className="text-xs text-primary truncate">
                            {step.url}
                          </div>
                        )}
                        {step.error && (
                          <div className="text-xs text-red-500 mt-1">
                            {step.error}
                          </div>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* Trace Link */}
          {traceId && (
            <a
              href={`/admin/traces?id=${traceId}`}
              className="inline-flex items-center gap-1 text-xs text-primary hover:underline"
            >
              <ExternalLink className="w-3 h-3" />
              View full trace
            </a>
          )}
        </div>
      )}
    </div>
  );
}

export default ThinkingBlock;
