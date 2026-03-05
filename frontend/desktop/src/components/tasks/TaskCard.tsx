import React, { useState } from 'react';
import { cn } from "@/lib/utils"
import { Clock, TrendingUp, TrendingDown, Minus, Trash2, Unplug, Play, Globe, Cpu, Tag, Terminal, ExternalLink } from 'lucide-react';
import { LiveSessionModal } from './LiveSessionModal';
import { ExecutorBadge } from './ExecutorBadge';
import { deriveGrowthInsightSummary, deriveTaskPriority, formatCurrency, getConfidenceColor, getTypeColor, getTypeIcon, growthActionPillClasses, priorityPillClasses, type GrowthRecommendedAction, type TaskType } from './task-card-utils';

// Tag badge color mapping
const TAG_STYLES: Record<string, { bg: string; text: string; label: string }> = {
  auto_matched: { bg: 'bg-green-100', text: 'text-green-700', label: 'Auto-matched' },
  invoice_found: { bg: 'bg-blue-100', text: 'text-blue-700', label: 'Invoice Found' },
  context_found: { bg: 'bg-cyan-100', text: 'text-cyan-700', label: 'Context Found' },
  calendar_matched: { bg: 'bg-indigo-100', text: 'text-indigo-700', label: 'Calendar Match' },
  needs_context: { bg: 'bg-amber-100', text: 'text-amber-700', label: 'Needs Context' },
  failed: { bg: 'bg-rose-100', text: 'text-rose-700', label: 'Failed' },
  high_value: { bg: 'bg-purple-100', text: 'text-purple-700', label: 'High Value' },
  travel: { bg: 'bg-sky-100', text: 'text-sky-700', label: 'Travel' },
  recurring: { bg: 'bg-slate-100', text: 'text-slate-700', label: 'Recurring' },
};

export interface Task {
  id: string;
  type: TaskType;
  summary: string;
  amount?: number;
  currency?: string;
  confidence: number | null | undefined;
  status: 'pending' | 'approved' | 'rejected' | 'needs_context' | 'leased' | 'failed' | 'completed' | 'booked';
  createdAt: string;
  extractedData?: Record<string, any>;
  sourceStatus?: 'active' | 'disconnected' | 'expired';
  executionMode?: 'api' | 'browser';
  isExecuting?: boolean;
  // Task lineage and classification
  sourceTaskId?: string;  // Links reconciliation to source bank_transaction
  tags?: string[];  // Classification tags (needs_context, high_value, auto_matched, etc.)
  // Session recording for audit/replay
  sessionRecordingUrl?: string;  // Supabase storage URL for recorded browser session
  sessionRecordingDuration?: number;  // Duration in seconds
  // Step Executor (Lightpanda/Chrome) - new fields
  executionTimeline?: Array<{
    step_number: number;
    action: string;
    success: boolean;
    duration_ms: number;
    url?: string;
    error?: string;
    data?: Record<string, any>;
  }>;  // Timeline of execution steps
  executorType?: 'lightpanda' | 'chrome_headless' | 'browser_use';  // Which executor was used
  screenshotUrls?: string[];  // Array of Supabase screenshot URLs
  // Lease tracking for stale detection
  leaseExpiresAt?: string | null;  // ISO timestamp when lease expires
  // Worker assignment
  leasedBy?: string | null;  // Which worker has the lease (e.g., 'bookkeeper-worker', 'research-worker', 'choreo-worker')
}

interface TaskCardProps {
  task: Task;
  className?: string;
  style?: React.CSSProperties;
  onDelete?: (taskId: string) => void;
  showDeleteButton?: boolean;
}

const formatTimeAgo = (dateString: string) => {
  const date = new Date(dateString);
  const now = new Date();
  const diffMs = now.getTime() - date.getTime();
  const diffMins = Math.floor(diffMs / 60000);
  const diffHours = Math.floor(diffMins / 60);
  const diffDays = Math.floor(diffHours / 24);

  if (diffMins < 1) return 'Just now';
  if (diffMins < 60) return `${diffMins}m ago`;
  if (diffHours < 24) return `${diffHours}h ago`;
  return `${diffDays}d ago`;
};

export function TaskCard({ task, className, style, onDelete, showDeleteButton = true }: TaskCardProps) {
  const [showLiveSession, setShowLiveSession] = useState(false);
  const confidenceValue = typeof task.confidence === 'number' && Number.isFinite(task.confidence)
    ? task.confidence
    : null;
  const confidenceColors = getConfidenceColor(confidenceValue);
  const typeColor = getTypeColor(task.type);
  const isSourceDisconnected = task.sourceStatus === 'disconnected' || task.sourceStatus === 'expired';
  const isBrowserMode = task.executionMode === 'browser';
  const isExecuting = task.isExecuting || task.status === 'leased';
  const extracted = task.extractedData || {};
  const priority = deriveTaskPriority({
    type: task.type,
    extractedData: extracted,
    tags: task.tags,
    amount: task.amount,
    confidence: confidenceValue,
  });

  const vendor = (() => {
    const primary = typeof extracted.vendor === 'string' ? extracted.vendor.trim() : '';
    if (primary) return primary;
    const aliases = [
      typeof extracted.vendor_name === 'string' ? extracted.vendor_name.trim() : '',
      typeof extracted.contact_name === 'string' ? extracted.contact_name.trim() : '',
      typeof extracted.payee === 'string' ? extracted.payee.trim() : '',
    ];
    return aliases.find(Boolean) || null;
  })();
  const category = typeof extracted.category === 'string' && extracted.category.trim() ? extracted.category : null;
  const extractedDate = typeof extracted.date === 'string' && extracted.date.trim() ? extracted.date : null;
  const description = typeof extracted.description === 'string' && extracted.description.trim() ? extracted.description : null;
  const originalPostUrl = typeof extracted.original_post_url === 'string' && extracted.original_post_url.trim()
    ? extracted.original_post_url
    : null;
  const externalUrl = typeof extracted.external_url === 'string' && extracted.external_url.trim()
    ? extracted.external_url
    : null;
  const externalUrlLabel = typeof extracted.external_url_label === 'string' && extracted.external_url_label.trim()
    ? extracted.external_url_label
    : null;
  const isGrowthTask = task.type === 'growth_signal' || task.type === 'growth_lead' || task.type === 'growth_task';
  const isEngineeringTask =
    String(extracted.ops_domain || extracted.domain || '').toLowerCase().trim() === 'engineering_ops' ||
    String(task.type || '').toLowerCase().startsWith('engineering_') ||
    String(task.type || '').toLowerCase() === 'developer_task';
  const labelVendor = isGrowthTask ? 'Source' : 'Vendor';
  const labelCategory = isGrowthTask ? 'Stage' : 'Category';
  const labelDate = isGrowthTask ? 'Captured' : 'Date';
  const labelDescription = isGrowthTask ? 'Post Context' : 'Description';
  const displayVendorLabel = isEngineeringTask ? 'Issue' : labelVendor;
  const displayCategoryLabel = isEngineeringTask ? 'State' : labelCategory;
  const displayDateLabel = isEngineeringTask ? 'Updated' : labelDate;
  const displayDescriptionLabel = labelDescription;
  const growthInsight = isGrowthTask ? deriveGrowthInsightSummary(extracted) : null;
  const visibleTags = (task.tags || []).filter((tag) => {
    const lower = String(tag).toLowerCase();
    return lower !== 'growth_ops' && !lower.startsWith('growth_stage:');
  });

  const handleDelete = (e: React.MouseEvent) => {
    e.stopPropagation();
    if (onDelete) {
      onDelete(task.id);
    }
  };

  const handleWatchLive = (e: React.MouseEvent) => {
    e.stopPropagation();
    setShowLiveSession(true);
  };

  return (
    <>
      <div
        className={cn(
          "relative flex h-full max-h-full w-full max-w-md flex-col overflow-hidden rounded-xl border-2 bg-card shadow-lg",
          confidenceColors.border,
          isSourceDisconnected && "opacity-75",
          isExecuting && "ring-2 ring-primary/35 ring-offset-2",
          className
        )}
        style={style}
      >
        {/* Source Disconnected Indicator */}
        {isSourceDisconnected && (
          <div className="absolute top-2 right-2 z-10">
            <div className="flex items-center gap-1 px-2 py-1 bg-amber-100 text-amber-700 rounded-full text-xs font-medium">
              <Unplug className="w-3 h-3" />
              <span>Source {task.sourceStatus}</span>
            </div>
          </div>
        )}

        {/* Header */}
        <div className="px-4 pt-4 pb-3 border-b border-border/50 [@media(max-height:700px)]:px-3 [@media(max-height:700px)]:pt-3 [@media(max-height:700px)]:pb-2">
          {/* Row 1: Type badge + Time (consistent across all cards) */}
          <div className="flex items-center justify-between gap-2">
            <div className={cn("flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-sm font-medium", typeColor)}>
              {getTypeIcon(task.type, "w-5 h-5")}
              <span className="capitalize">{task.type.replace('_', ' ')}</span>
            </div>
            <div className="flex items-center gap-1 text-muted-foreground text-xs">
              <Clock className="w-3.5 h-3.5 shrink-0" />
              <span className="whitespace-nowrap">{formatTimeAgo(task.createdAt)}</span>
            </div>
          </div>
          
          {/* Row 2: Executing status + Live/Timeline button (only when executing) */}
          {isExecuting && !isSourceDisconnected && (
            <div className="flex items-center justify-between gap-2 mt-2">
              <div className="flex items-center gap-1.5">
                <div className="flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium animate-pulse bg-accent text-foreground border border-primary/20">
                  <div className="w-1.5 h-1.5 bg-primary rounded-full" />
                  <span>Executing</span>
                </div>
                {/* Worker component badge */}
                {task.leasedBy && (
                  <div className="flex items-center gap-1 px-2 py-0.5 bg-indigo-100 text-indigo-700 rounded-full text-xs font-medium">
                    <Cpu className="w-3 h-3" />
                    <span className="capitalize">{task.leasedBy.replace('-worker', '').replace('-', ' ')}</span>
                  </div>
                )}
              </div>
              {isBrowserMode && (
                <button
                  onClick={handleWatchLive}
                  className="flex items-center gap-1 px-2 py-1 rounded-lg text-xs font-medium transition-colors bg-accent text-foreground border border-primary/20 hover:bg-accent/80"
                  title="Watch live execution"
                >
                  {/* Show Timeline button for tasks with timeline support (bookkeeping, bank_transaction) */}
                  {task.type === 'bookkeeping' || task.type === 'bank_transaction' ? (
                    <>
                      <Terminal className="w-3 h-3" />
                      <span>Timeline</span>
                    </>
                  ) : (
                    <>
                      <Play className="w-3 h-3 fill-current" />
                      <span>Live</span>
                    </>
                  )}
                </button>
              )}
            </div>
          )}
          
          {/* Delete button (when not executing but delete is available) */}
          {showDeleteButton && onDelete && !isExecuting && (
            <div className="flex items-center justify-end mt-2">
              <button
                onClick={handleDelete}
                className="p-1.5 rounded-lg text-muted-foreground hover:text-red-600 hover:bg-red-50 transition-colors"
                title="Delete task"
              >
                <Trash2 className="w-3.5 h-3.5" />
              </button>
            </div>
          )}

          {/* Execution Mode Badges - On separate row for better layout */}
          {(task.executionMode || task.executorType) && (
            <div className="flex items-center gap-1.5 mt-2 flex-wrap">
              {/* API badge */}
              {task.executionMode === 'api' && (
                <div className="flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-medium bg-slate-100 text-slate-600">
                  <Cpu className="w-3 h-3" />
                  <span>API</span>
                </div>
              )}
              {/* Browser badge */}
              {isBrowserMode && !task.executorType && (
                <div className="flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-medium bg-violet-100 text-violet-700">
                  <Globe className="w-3 h-3" />
                  <span>Browser</span>
                </div>
              )}
              {/* Executor badge (Lightpanda/Chrome) */}
              {task.executorType && (
                <ExecutorBadge type={task.executorType} showLabel={true} />
              )}
            </div>
          )}

          <h3 className="mt-3 min-h-[2.5rem] sm:min-h-[3.25rem] line-clamp-2 text-base sm:text-lg font-semibold text-foreground leading-tight [@media(max-height:700px)]:mt-2">
            {task.summary}
          </h3>

          {/* Tags */}
          {visibleTags.length > 0 && (
            <div className="mt-3 flex flex-wrap gap-1.5">
              {visibleTags.map((tag) => {
                const style = TAG_STYLES[tag] || { bg: 'bg-gray-100', text: 'text-gray-600', label: tag };
                return (
                  <span
                    key={tag}
                    className={cn(
                      "inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium",
                      style.bg,
                      style.text
                    )}
                  >
                    <Tag className="w-3 h-3" />
                    {style.label}
                  </span>
                );
              })}
            </div>
          )}
        </div>

      {/* Body */}
      <div className="flex-1 min-h-0 overflow-auto px-4 sm:px-5 py-3 sm:py-4 space-y-3 sm:space-y-4 [@media(max-height:700px)]:px-3 [@media(max-height:700px)]:py-2.5">
        {/* Primary metric row */}
        {!isGrowthTask && !isEngineeringTask ? (
          <div className="flex items-center justify-between gap-2">
            <span className="text-muted-foreground">Amount</span>
            <span className="text-right text-lg font-bold text-foreground sm:text-2xl">
              {typeof task.amount === 'number' ? formatCurrency(task.amount, task.currency) : 'N/A'}
            </span>
          </div>
        ) : isGrowthTask ? (
          <div className="flex items-center justify-between gap-2">
            <span className="text-muted-foreground">Recommendation</span>
            <div className="flex items-center justify-end gap-2 text-right">
              {typeof growthInsight?.intentScore === 'number' ? (
                <span className="text-xs font-semibold tabular-nums text-foreground">{growthInsight.intentScore}</span>
              ) : null}
              {(() => {
                const action = growthInsight?.recommendedAction || 'monitor';
                const cfg = growthActionPillClasses(action as GrowthRecommendedAction);
                const label = action.charAt(0).toUpperCase() + action.slice(1);
                return (
                  <span className={cn('px-2 py-0.5 rounded text-xs font-semibold', cfg.bg, cfg.text)}>
                    {label}
                  </span>
                );
              })()}
              {typeof growthInsight?.painPointsCount === 'number' && growthInsight.painPointsCount > 0 && (
                <span className="text-xs text-muted-foreground">
                  {growthInsight.painPointsCount} pain point{growthInsight.painPointsCount !== 1 ? 's' : ''}
                </span>
              )}
              {growthInsight?.playbookUsed ? (
                <span className="text-xs text-muted-foreground">Playbook-enhanced</span>
              ) : null}
            </div>
          </div>
        ) : (
          <div className="flex items-center justify-between gap-2">
            <span className="text-muted-foreground">Priority</span>
            <div className="text-right">
              <span
                className={cn(
                  'inline-flex items-center rounded-full border px-2.5 py-1 text-xs font-semibold',
                  priorityPillClasses(priority.level)
                )}
              >
                {priority.label}
              </span>
              {typeof priority.score === 'number' && priority.source && (
                <div className="mt-1 text-[11px] text-muted-foreground">
                  {priority.source}: {priority.score}
                </div>
              )}
            </div>
          </div>
        )}

        {/* Extracted Data */}
        <div className="grid grid-cols-2 gap-3 [@media(max-height:700px)]:gap-2">
          <div className={cn('rounded-lg p-3', vendor ? 'bg-secondary/50' : 'border border-dashed border-border bg-secondary/30')}>
            <p className="text-xs text-muted-foreground">{displayVendorLabel}</p>
            <p className={cn('text-sm', vendor ? 'font-medium text-foreground truncate' : 'text-muted-foreground')}>{vendor || 'Not available'}</p>
          </div>
          <div className={cn('rounded-lg p-3', category ? 'bg-secondary/50' : 'border border-dashed border-border bg-secondary/30')}>
            <p className="text-xs text-muted-foreground">{displayCategoryLabel}</p>
            <p className={cn('text-sm', category ? 'font-medium text-foreground truncate' : 'text-muted-foreground')}>{category || 'Not available'}</p>
          </div>
          <div className={cn('rounded-lg p-3', extractedDate ? 'bg-secondary/50' : 'border border-dashed border-border bg-secondary/30')}>
            <p className="text-xs text-muted-foreground">{displayDateLabel}</p>
            <p className={cn('text-sm', extractedDate ? 'font-medium text-foreground' : 'text-muted-foreground')}>{extractedDate || 'Not available'}</p>
          </div>
          <div className={cn('col-span-2 rounded-lg p-3', description ? 'bg-secondary/50' : 'border border-dashed border-border bg-secondary/30')}>
            <p className="text-xs text-muted-foreground">{displayDescriptionLabel}</p>
            <p className={cn('text-sm line-clamp-2', description ? 'font-medium text-foreground' : 'text-muted-foreground')}>
              {description || 'No extracted context'}
            </p>
            {(() => {
              const linkHref = externalUrl ?? originalPostUrl ?? undefined;
              if (!linkHref) return null;
              return (
              <a
                href={linkHref}
                target="_blank"
                rel="noreferrer"
                className="mt-1 inline-flex max-w-full items-center gap-1 text-xs font-medium text-primary hover:underline"
                onClick={(e) => e.stopPropagation()}
              >
                <span className="truncate">{externalUrlLabel || (isGrowthTask ? 'Open source post' : 'Open link')}</span>
                <ExternalLink className="h-3.5 w-3.5 shrink-0" />
              </a>
              );
            })()}
          </div>
        </div>
      </div>

      {/* Footer - Confidence */}
      <div className={cn("px-5 py-4 border-t border-border/50", confidenceColors.bg)}>
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            {confidenceValue === null ? (
              <Minus className={cn("w-5 h-5", confidenceColors.text)} />
            ) : confidenceValue >= 70 ? (
              <TrendingUp className={cn("w-5 h-5", confidenceColors.text)} />
            ) : confidenceValue >= 50 ? (
              <Minus className={cn("w-5 h-5", confidenceColors.text)} />
            ) : (
              <TrendingDown className={cn("w-5 h-5", confidenceColors.text)} />
            )}
            <span className={cn("font-semibold", confidenceColors.text)}>
              {confidenceValue === null 
                ? "N/A" 
                : `${parseFloat(confidenceValue.toFixed(2))}% Confidence`}
            </span>
          </div>
          <div className="text-xs text-muted-foreground">
            ID: {task.id.slice(0, 8)}
          </div>
        </div>
        
        {/* Confidence bar */}
        {confidenceValue !== null && (
          <div className="mt-3 h-2 bg-white/50 rounded-full overflow-hidden">
            <div
              className={cn("h-full rounded-full transition-all",
                confidenceValue >= 90 ? "bg-green-500" :
                confidenceValue >= 70 ? "bg-yellow-500" :
                confidenceValue >= 50 ? "bg-orange-500" : "bg-red-500"
              )}
              style={{ width: `${confidenceValue}%` }}
            />
          </div>
        )}
      </div>
      </div>

      {/* Live Session Modal */}
      <LiveSessionModal
        isOpen={showLiveSession}
        onClose={() => setShowLiveSession(false)}
        task={task}
      />
    </>
  );
}
