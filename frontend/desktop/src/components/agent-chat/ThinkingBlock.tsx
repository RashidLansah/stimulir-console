/**
 * ThinkingBlock Component
 *
 * Status block for reasoning activity and browser execution steps.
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
  XCircle,
  ExternalLink,
  Clock,
} from 'lucide-react';
import type { BrowserExecutionStep } from '@/lib/api/agent-chat';

interface ThinkingBlockProps {
  thinking?: string;
  thinkingDurationMs?: number;
  liveDurationSeconds?: number;
  steps?: BrowserExecutionStep[];
  traceId?: string;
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
  liveDurationSeconds,
  steps,
  traceId,
  isExecuting = false,
}: ThinkingBlockProps) {
  const [isExpanded, setIsExpanded] = useState(false);

  const hasReasoning = Boolean(thinking && thinking.trim().length > 0);
  const stepCount = steps?.length || 0;
  const hasSteps = stepCount > 0;
  const hasTrace = Boolean(traceId);
  const hasContent = hasReasoning || hasSteps || hasTrace;
  const hasLatency = typeof thinkingDurationMs === 'number' || (isExecuting && typeof liveDurationSeconds === 'number');
  if (!hasContent && !hasLatency && !isExecuting) return null;

  const successCount = steps?.filter((s) => s.success).length || 0;
  const hasErrors = steps?.some((s) => !s.success);
  const collapsedLabel = hasSteps && !hasReasoning
    ? (isExecuting ? 'Navigating...' : 'Navigated')
    : (isExecuting ? 'Reasoning...' : 'Reasoning');
  const showReasoningStatus = hasReasoning || hasLatency || isExecuting;
  const showExpandedBody = showReasoningStatus || hasSteps || hasTrace;

  return (
    <div className="my-2">
      {/* Collapsed Header */}
      <button
        type="button"
        onClick={() => {
          if (showExpandedBody) {
            setIsExpanded(!isExpanded);
          }
        }}
        aria-expanded={showExpandedBody ? isExpanded : undefined}
        className={cn(
          "w-full flex items-center gap-2.5 px-3.5 py-2.5 rounded-xl text-left transition-all",
          "bg-[hsl(var(--chat-accent-soft,27_40%_94%))]",
          showExpandedBody && "hover:bg-[hsl(var(--chat-accent,27_55%_63%))]/10",
          "focus:outline-none focus-visible:ring-2 focus-visible:ring-[hsl(var(--chat-accent,27_55%_63%))]/50 focus-visible:ring-offset-1",
          "text-[13px] text-[hsl(var(--chat-muted,30_10%_55%))]"
        )}
      >
        {showExpandedBody ? (
          isExpanded ? (
            <ChevronDown className="w-4 h-4 flex-shrink-0" />
          ) : (
            <ChevronRight className="w-4 h-4 flex-shrink-0" />
          )
        ) : (
          <span className="w-4 h-4 flex-shrink-0" aria-hidden="true" />
        )}

        <Sparkles
          className={cn(
            "w-4 h-4 flex-shrink-0",
            isExecuting && "animate-pulse text-[hsl(var(--chat-accent,27_55%_63%))]"
          )}
        />

        <span className="flex-1">
          <span className={cn(isExecuting && "text-[hsl(var(--chat-accent,27_55%_63%))]")}>
            {collapsedLabel}
          </span>
          {!isExecuting && thinkingDurationMs && (
            <span className="opacity-60">
              {' '}in {formatDuration(thinkingDurationMs)}
            </span>
          )}
          {isExecuting && typeof liveDurationSeconds === 'number' && (
            <span className="opacity-60">
              {' '}&middot; {liveDurationSeconds}s
            </span>
          )}
          {stepCount > 0 && (
            <span className="opacity-60">
              {' '}&middot; {stepCount} step{stepCount !== 1 ? 's' : ''}
            </span>
          )}
        </span>

        {!isExecuting && stepCount > 0 && (
          <span
            className={cn(
              "px-2 py-0.5 rounded-lg text-xs font-medium",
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
      {isExpanded && showExpandedBody && (
        <div className="mt-2 pl-4 border-l-2 border-[hsl(var(--chat-accent,27_55%_63%))]/20 space-y-3">
          {showReasoningStatus && (
            <div className="rounded-xl bg-[hsl(var(--chat-accent-soft,27_40%_94%))]/50 p-3 text-sm text-[hsl(var(--chat-muted,30_10%_55%))]">
              {isExecuting ? 'Reasoning stream is active.' : 'Reasoning stream captured.'}
              {' '}Details are hidden by design.
            </div>
          )}

          {/* Steps Section */}
          {steps && steps.length > 0 && (
            <div className="space-y-1.5">
              <div className="text-[11px] font-semibold text-[hsl(var(--chat-muted,30_10%_55%))]/70">
                Steps
              </div>
              <div className="space-y-1">
                {steps.map((step, index) => {
                  const Icon = getActionIcon(step.action);
                  return (
                    <div
                      key={index}
                      className={cn(
                        "flex items-start gap-2 px-3 py-2 rounded-xl text-sm",
                        "bg-[hsl(var(--chat-accent-soft,27_40%_94%))]/50",
                        !step.success && "bg-red-50 dark:bg-red-900/10"
                      )}
                    >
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

                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="font-medium capitalize">
                            {step.action}
                          </span>
                          {step.duration_ms && (
                            <span className="text-xs text-[hsl(var(--chat-muted,30_10%_55%))]/60 flex items-center gap-1">
                              <Clock className="w-3 h-3" />
                              {step.duration_ms}ms
                            </span>
                          )}
                        </div>
                        <div className="text-[hsl(var(--chat-muted,30_10%_55%))] truncate">
                          {step.description}
                        </div>
                        {step.url && (
                          <div className="text-xs text-[hsl(var(--chat-accent,27_55%_63%))] truncate">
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
              className="inline-flex items-center gap-1 text-xs text-[hsl(var(--chat-accent,27_55%_63%))] hover:underline"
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
