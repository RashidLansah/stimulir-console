import React, { useState } from 'react';
import { cn } from "@/lib/utils"
import { FileText, Receipt, RefreshCw, Clock, TrendingUp, TrendingDown, Minus, Banknote, Trash2, Unplug, Play, Globe, Cpu, Tag, Terminal } from 'lucide-react';
import { LiveSessionModal } from './LiveSessionModal';
import { ExecutorBadge } from './ExecutorBadge';

// Tag badge color mapping
const TAG_STYLES: Record<string, { bg: string; text: string; label: string }> = {
  auto_matched: { bg: 'bg-green-100', text: 'text-green-700', label: 'Auto-matched' },
  invoice_found: { bg: 'bg-blue-100', text: 'text-blue-700', label: 'Invoice Found' },
  context_found: { bg: 'bg-cyan-100', text: 'text-cyan-700', label: 'Context Found' },
  calendar_matched: { bg: 'bg-indigo-100', text: 'text-indigo-700', label: 'Calendar Match' },
  needs_context: { bg: 'bg-amber-100', text: 'text-amber-700', label: 'Needs Context' },
  needs_human: { bg: 'bg-orange-100', text: 'text-orange-700', label: 'Needs Human' },
  failed: { bg: 'bg-rose-100', text: 'text-rose-700', label: 'Failed' },
  high_value: { bg: 'bg-purple-100', text: 'text-purple-700', label: 'High Value' },
  travel: { bg: 'bg-sky-100', text: 'text-sky-700', label: 'Travel' },
  recurring: { bg: 'bg-slate-100', text: 'text-slate-700', label: 'Recurring' },
};

export interface Task {
  id: string;
  type: 'invoice' | 'expense' | 'reconciliation' | 'bank_transaction' | 'bookkeeping';
  summary: string;
  amount?: number;
  currency?: string;
  confidence: number | null;
  status: 'pending' | 'approved' | 'rejected' | 'needs_context' | 'needs_human' | 'leased' | 'failed' | 'completed' | 'booked';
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

const getConfidenceColor = (score: number | null) => {
  if (score === null) return { bg: "bg-gray-100", text: "text-gray-500", border: "border-gray-300" };
  if (score >= 90) return { bg: "bg-green-100", text: "text-green-700", border: "border-green-300" };
  if (score >= 70) return { bg: "bg-yellow-100", text: "text-yellow-700", border: "border-yellow-300" };
  if (score >= 50) return { bg: "bg-orange-100", text: "text-orange-700", border: "border-orange-300" };
  return { bg: "bg-red-100", text: "text-red-700", border: "border-red-300" };
};

const getTypeIcon = (type: Task['type']) => {
  switch (type) {
    case 'invoice': return <FileText className="w-5 h-5" />;
    case 'expense': return <Receipt className="w-5 h-5" />;
    case 'reconciliation': return <RefreshCw className="w-5 h-5" />;
    case 'bank_transaction': return <Banknote className="w-5 h-5" />;
    default: return <FileText className="w-5 h-5" />;
  }
};

const getTypeColor = (type: Task['type']) => {
  switch (type) {
    case 'invoice': return 'bg-blue-100 text-blue-700';
    case 'expense': return 'bg-purple-100 text-purple-700';
    case 'reconciliation': return 'bg-orange-100 text-orange-700';
    case 'bank_transaction': return 'bg-emerald-100 text-emerald-700';
    default: return 'bg-gray-100 text-gray-700';
  }
};

const formatCurrency = (amount: number, currency: string = 'GBP') => {
  const symbols: Record<string, string> = { GBP: '£', USD: '$', EUR: '€' };
  return `${symbols[currency] || currency} ${amount.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
};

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
  const confidenceColors = getConfidenceColor(task.confidence);
  const typeColor = getTypeColor(task.type);
  const isSourceDisconnected = task.sourceStatus === 'disconnected' || task.sourceStatus === 'expired';
  const isBrowserMode = task.executionMode === 'browser';
  const isExecuting = task.isExecuting || task.status === 'leased';
  const extracted = task.extractedData || {};

  const vendor = typeof extracted.vendor === 'string' && extracted.vendor.trim() ? extracted.vendor : null;
  const category = typeof extracted.category === 'string' && extracted.category.trim() ? extracted.category : null;
  const extractedDate = typeof extracted.date === 'string' && extracted.date.trim() ? extracted.date : null;
  const description = typeof extracted.description === 'string' && extracted.description.trim() ? extracted.description : null;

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
          "relative flex h-full w-full max-w-md flex-col overflow-hidden rounded-xl border-2 bg-card shadow-lg",
          confidenceColors.border,
          isSourceDisconnected && "opacity-75",
          isExecuting && "ring-2 ring-blue-400 ring-offset-2",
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
        <div className="px-4 pt-4 pb-3 border-b border-border/50">
          {/* Row 1: Type badge + Time (consistent across all cards) */}
          <div className="flex items-center justify-between gap-2">
            <div className={cn("flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-sm font-medium", typeColor)}>
              {getTypeIcon(task.type)}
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
                <div className="flex items-center gap-1 px-2 py-0.5 bg-blue-100 text-blue-700 rounded-full text-xs font-medium animate-pulse">
                  <div className="w-1.5 h-1.5 bg-blue-500 rounded-full" />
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
                  className="flex items-center gap-1 px-2 py-1 bg-green-100 hover:bg-green-200 text-green-700 rounded-lg text-xs font-medium transition-colors"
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

          <h3 className="mt-4 text-lg font-semibold text-foreground leading-tight">
            {task.summary}
          </h3>

          {/* Tags */}
          {task.tags && task.tags.length > 0 && (
            <div className="mt-3 flex flex-wrap gap-1.5">
              {task.tags.map((tag) => {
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
      <div className="flex-1 px-5 py-4 space-y-4 min-h-[240px]">
        {/* Amount */}
        <div className="flex items-center justify-between gap-2">
          <span className="text-muted-foreground">Amount</span>
          <span className="text-right text-xl font-bold text-foreground sm:text-2xl">
            {typeof task.amount === 'number' ? formatCurrency(task.amount, task.currency) : 'N/A'}
          </span>
        </div>

        {/* Extracted Data */}
        <div className="grid grid-cols-2 gap-3">
          <div className={cn('rounded-lg p-3', vendor ? 'bg-secondary/50' : 'border border-dashed border-border bg-secondary/30')}>
            <p className="text-xs text-muted-foreground">Vendor</p>
            <p className={cn('text-sm', vendor ? 'font-medium text-foreground truncate' : 'text-muted-foreground')}>{vendor || 'Not available'}</p>
          </div>
          <div className={cn('rounded-lg p-3', category ? 'bg-secondary/50' : 'border border-dashed border-border bg-secondary/30')}>
            <p className="text-xs text-muted-foreground">Category</p>
            <p className={cn('text-sm', category ? 'font-medium text-foreground truncate' : 'text-muted-foreground')}>{category || 'Not available'}</p>
          </div>
          <div className={cn('rounded-lg p-3', extractedDate ? 'bg-secondary/50' : 'border border-dashed border-border bg-secondary/30')}>
            <p className="text-xs text-muted-foreground">Date</p>
            <p className={cn('text-sm', extractedDate ? 'font-medium text-foreground' : 'text-muted-foreground')}>{extractedDate || 'Not available'}</p>
          </div>
          <div className={cn('col-span-2 rounded-lg p-3', description ? 'bg-secondary/50' : 'border border-dashed border-border bg-secondary/30')}>
            <p className="text-xs text-muted-foreground">Description</p>
            <p className={cn('text-sm', description ? 'font-medium text-foreground' : 'text-muted-foreground')}>
              {description || 'No extracted context'}
            </p>
          </div>
        </div>
      </div>

      {/* Footer - Confidence */}
      <div className={cn("px-5 py-4 border-t border-border/50", confidenceColors.bg)}>
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            {task.confidence === null ? (
              <Minus className={cn("w-5 h-5", confidenceColors.text)} />
            ) : task.confidence >= 70 ? (
              <TrendingUp className={cn("w-5 h-5", confidenceColors.text)} />
            ) : task.confidence >= 50 ? (
              <Minus className={cn("w-5 h-5", confidenceColors.text)} />
            ) : (
              <TrendingDown className={cn("w-5 h-5", confidenceColors.text)} />
            )}
            <span className={cn("font-semibold", confidenceColors.text)}>
              {task.confidence === null 
                ? "N/A" 
                : `${parseFloat(task.confidence.toFixed(2))}% Confidence`}
            </span>
          </div>
          <div className="text-xs text-muted-foreground">
            ID: {task.id.slice(0, 8)}
          </div>
        </div>
        
        {/* Confidence bar */}
        {task.confidence !== null && (
          <div className="mt-3 h-2 bg-white/50 rounded-full overflow-hidden">
            <div
              className={cn("h-full rounded-full transition-all",
                task.confidence >= 90 ? "bg-green-500" :
                task.confidence >= 70 ? "bg-yellow-500" :
                task.confidence >= 50 ? "bg-orange-500" : "bg-red-500"
              )}
              style={{ width: `${task.confidence}%` }}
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
