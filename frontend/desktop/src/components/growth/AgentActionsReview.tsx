/**
 * Agent Actions Review Component
 *
 * Human-in-the-loop interface for reviewing and approving/rejecting
 * AI agent-proposed actions before execution.
 */

import React, { useState, useEffect, useCallback } from 'react';
import { cn } from '@/lib/utils';
import {
  Bot,
  CheckCircle2,
  XCircle,
  Clock,
  AlertTriangle,
  Play,
  Mail,
  MessageSquare,
  Linkedin,
  Twitter,
  UserPlus,
  Edit3,
  FileText,
  Sparkles,
  ChevronDown,
  ChevronUp,
  Loader2,
  RefreshCw,
  Filter,
  Zap,
  ExternalLink,
  ThumbsUp,
  ThumbsDown,
} from 'lucide-react';
import {
  agentActionsApi,
  type AgentAction,
  type ActionType,
  type ActionStatus,
  type ActionPriority,
} from '@/lib/api/growth';

// Action type icons and labels
const ACTION_CONFIG: Record<ActionType, { icon: React.ReactNode; label: string; color: string }> = {
  send_email: { icon: <Mail className="w-4 h-4" />, label: 'Send Email', color: 'text-blue-600 bg-blue-100 dark:bg-blue-900/30' },
  send_linkedin_message: { icon: <Linkedin className="w-4 h-4" />, label: 'LinkedIn DM', color: 'text-blue-700 bg-blue-100 dark:bg-blue-900/30' },
  send_twitter_dm: { icon: <Twitter className="w-4 h-4" />, label: 'Twitter DM', color: 'text-sky-600 bg-sky-100 dark:bg-sky-900/30' },
  schedule_call: { icon: <Clock className="w-4 h-4" />, label: 'Schedule Call', color: 'text-purple-600 bg-purple-100 dark:bg-purple-900/30' },
  post_linkedin: { icon: <Linkedin className="w-4 h-4" />, label: 'LinkedIn Post', color: 'text-blue-700 bg-blue-100 dark:bg-blue-900/30' },
  post_twitter: { icon: <Twitter className="w-4 h-4" />, label: 'Twitter Post', color: 'text-sky-600 bg-sky-100 dark:bg-sky-900/30' },
  post_reddit: { icon: <MessageSquare className="w-4 h-4" />, label: 'Reddit Post', color: 'text-orange-600 bg-orange-100 dark:bg-orange-900/30' },
  reply_to_thread: { icon: <MessageSquare className="w-4 h-4" />, label: 'Reply to Thread', color: 'text-gray-600 bg-gray-100 dark:bg-gray-900/30' },
  update_lead_stage: { icon: <Edit3 className="w-4 h-4" />, label: 'Update Stage', color: 'text-green-600 bg-green-100 dark:bg-green-900/30' },
  assign_lead: { icon: <UserPlus className="w-4 h-4" />, label: 'Assign Lead', color: 'text-indigo-600 bg-indigo-100 dark:bg-indigo-900/30' },
  create_lead: { icon: <UserPlus className="w-4 h-4" />, label: 'Create Lead', color: 'text-emerald-600 bg-emerald-100 dark:bg-emerald-900/30' },
  enrich_lead: { icon: <Sparkles className="w-4 h-4" />, label: 'Enrich Lead', color: 'text-amber-600 bg-amber-100 dark:bg-amber-900/30' },
  qualify_signal: { icon: <CheckCircle2 className="w-4 h-4" />, label: 'Qualify Signal', color: 'text-green-600 bg-green-100 dark:bg-green-900/30' },
  dismiss_signal: { icon: <XCircle className="w-4 h-4" />, label: 'Dismiss Signal', color: 'text-red-600 bg-red-100 dark:bg-red-900/30' },
  generate_artifact: { icon: <FileText className="w-4 h-4" />, label: 'Generate Artifact', color: 'text-violet-600 bg-violet-100 dark:bg-violet-900/30' },
  update_playbook: { icon: <FileText className="w-4 h-4" />, label: 'Update Playbook', color: 'text-fuchsia-600 bg-fuchsia-100 dark:bg-fuchsia-900/30' },
};

const PRIORITY_CONFIG: Record<ActionPriority, { label: string; color: string }> = {
  low: { label: 'Low', color: 'text-gray-600 bg-gray-100 dark:bg-gray-800' },
  medium: { label: 'Medium', color: 'text-blue-600 bg-blue-100 dark:bg-blue-900/30' },
  high: { label: 'High', color: 'text-orange-600 bg-orange-100 dark:bg-orange-900/30' },
  urgent: { label: 'Urgent', color: 'text-red-600 bg-red-100 dark:bg-red-900/30' },
};

const STATUS_CONFIG: Record<ActionStatus, { label: string; color: string; icon: React.ReactNode }> = {
  pending: { label: 'Pending', color: 'text-yellow-600 bg-yellow-100 dark:bg-yellow-900/30', icon: <Clock className="w-3 h-3" /> },
  approved: { label: 'Approved', color: 'text-green-600 bg-green-100 dark:bg-green-900/30', icon: <CheckCircle2 className="w-3 h-3" /> },
  rejected: { label: 'Rejected', color: 'text-red-600 bg-red-100 dark:bg-red-900/30', icon: <XCircle className="w-3 h-3" /> },
  executed: { label: 'Executed', color: 'text-blue-600 bg-blue-100 dark:bg-blue-900/30', icon: <Play className="w-3 h-3" /> },
  failed: { label: 'Failed', color: 'text-red-600 bg-red-100 dark:bg-red-900/30', icon: <AlertTriangle className="w-3 h-3" /> },
  expired: { label: 'Expired', color: 'text-gray-600 bg-gray-100 dark:bg-gray-900/30', icon: <Clock className="w-3 h-3" /> },
};

interface ActionCardProps {
  action: AgentAction;
  onApprove: (id: string, notes?: string) => Promise<void>;
  onReject: (id: string, reason?: string) => Promise<void>;
  isProcessing: boolean;
  isSelected?: boolean;
  onToggleSelect?: (id: string) => void;
}

function ActionCard({ action, onApprove, onReject, isProcessing, isSelected, onToggleSelect }: ActionCardProps) {
  const [expanded, setExpanded] = useState(false);
  const [notes, setNotes] = useState('');
  const [showNotesInput, setShowNotesInput] = useState(false);

  const config = ACTION_CONFIG[action.action_type] || {
    icon: <Bot className="w-4 h-4" />,
    label: action.action_type,
    color: 'text-gray-600 bg-gray-100',
  };
  const priorityConfig = PRIORITY_CONFIG[action.priority];
  const statusConfig = STATUS_CONFIG[action.status];

  const formatTimeAgo = (dateString: string) => {
    const date = new Date(dateString);
    const now = new Date();
    const diffMs = now.getTime() - date.getTime();
    const diffMins = Math.floor(diffMs / (1000 * 60));
    const diffHours = Math.floor(diffMins / 60);

    if (diffMins < 1) return 'Just now';
    if (diffMins < 60) return `${diffMins}m ago`;
    if (diffHours < 24) return `${diffHours}h ago`;
    return date.toLocaleDateString();
  };

  const handleApprove = async () => {
    await onApprove(action.id, notes || undefined);
    setNotes('');
    setShowNotesInput(false);
  };

  const handleReject = async () => {
    await onReject(action.id, notes || undefined);
    setNotes('');
    setShowNotesInput(false);
  };

  return (
    <div className={cn(
      "bg-card border rounded-xl overflow-hidden transition-all",
      action.status === 'pending' ? 'border-yellow-200 dark:border-yellow-900/50' : 'border-border',
      isSelected && 'ring-2 ring-primary'
    )}>
      {/* Header */}
      <div className="p-4 border-b border-border/50">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-start gap-3">
            {onToggleSelect && action.status === 'pending' && (
              <input
                type="checkbox"
                checked={isSelected}
                onChange={() => onToggleSelect(action.id)}
                className="mt-1 h-4 w-4 rounded border-gray-300 text-primary focus:ring-primary"
              />
            )}
            <div className={cn("p-2 rounded-lg", config.color)}>
              {config.icon}
            </div>
            <div className="flex-1 min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="text-xs font-medium text-muted-foreground">{config.label}</span>
                <span className={cn("text-xs px-1.5 py-0.5 rounded-full font-medium", priorityConfig.color)}>
                  {priorityConfig.label}
                </span>
                <span className={cn("text-xs px-1.5 py-0.5 rounded-full font-medium flex items-center gap-1", statusConfig.color)}>
                  {statusConfig.icon}
                  {statusConfig.label}
                </span>
              </div>
              <h4 className="font-semibold text-foreground mt-1">{action.title}</h4>
              {action.description && (
                <p className="text-sm text-muted-foreground mt-1 line-clamp-2">{action.description}</p>
              )}
            </div>
          </div>
          <div className="flex items-center gap-2">
            {action.confidence > 0 && (
              <div className={cn(
                "flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-semibold border bg-white dark:bg-card",
                action.confidence >= 0.8 ? "text-green-700 border-green-300 dark:text-green-300 dark:border-green-700" :
                action.confidence >= 0.5 ? "text-amber-700 border-amber-300 dark:text-amber-300 dark:border-amber-700" :
                "text-slate-700 border-slate-300 dark:text-slate-300 dark:border-slate-700"
              )}>
                <Zap className="w-3 h-3" />
                {Math.round(action.confidence * 100)}%
              </div>
            )}
            <button
              onClick={() => setExpanded(!expanded)}
              className="p-1.5 hover:bg-secondary rounded-lg transition-colors text-muted-foreground"
            >
              {expanded ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
            </button>
          </div>
        </div>
      </div>

      {/* Expanded details */}
      {expanded && (
        <div className="p-4 bg-card border border-border rounded-lg space-y-4">
          {/* Reasoning */}
          {action.reasoning && (
            <div>
              <h5 className="text-xs font-medium text-muted-foreground mb-1 flex items-center gap-1">
                <Bot className="w-3 h-3" />
                Agent Reasoning
              </h5>
              <p className="text-sm text-foreground bg-card p-3 rounded-lg border border-border">
                {action.reasoning}
              </p>
            </div>
          )}

          {/* Payload preview */}
          {action.payload && Object.keys(action.payload).length > 0 && (
            <div>
              <h5 className="text-xs font-medium text-muted-foreground mb-1">Action Details</h5>
              <div className="bg-card p-3 rounded-lg border border-border text-sm font-mono overflow-x-auto">
                <pre className="whitespace-pre-wrap text-xs">
                  {JSON.stringify(action.payload, null, 2)}
                </pre>
              </div>
            </div>
          )}

          {/* Context */}
          {action.context && Object.keys(action.context).length > 0 && (
            <div>
              <h5 className="text-xs font-medium text-muted-foreground mb-1">Context</h5>
              <div className="bg-card p-3 rounded-lg border border-border text-sm">
                {action.context.signal_content !== undefined && (
                  <p className="text-muted-foreground text-xs mb-2">
                    <strong>Signal:</strong> {String(action.context.signal_content).slice(0, 200)}...
                  </p>
                )}
                {action.context.icp_match_score !== undefined && (
                  <p className="text-xs">
                    <strong>ICP Score:</strong> {String(action.context.icp_match_score)}
                  </p>
                )}
              </div>
            </div>
          )}

          {/* Review notes input */}
          {action.status === 'pending' && showNotesInput && (
            <div>
              <h5 className="text-xs font-medium text-muted-foreground mb-1">Review Notes</h5>
              <textarea
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                placeholder="Add notes for approval/rejection (optional)"
                className="w-full px-3 py-2 text-sm bg-card border border-border rounded-lg resize-none focus:outline-none focus:ring-2 focus:ring-primary"
                rows={2}
              />
            </div>
          )}
        </div>
      )}

      {/* Footer with actions */}
      <div className="p-4 border-t border-border/50 flex items-center justify-between">
        <div className="text-xs text-muted-foreground flex items-center gap-1">
          <Clock className="w-3 h-3" />
          {formatTimeAgo(action.created_at)}
          {action.target_type && (
            <>
              <span className="mx-1">·</span>
              <span className="capitalize">{action.target_type}</span>
            </>
          )}
        </div>

        {action.status === 'pending' && (
          <div className="flex items-center gap-2">
            {!showNotesInput && (
              <button
                onClick={() => setShowNotesInput(true)}
                className="text-xs text-muted-foreground hover:text-foreground"
              >
                Add notes
              </button>
            )}
            <button
              onClick={handleReject}
              disabled={isProcessing}
              className="flex items-center gap-1 px-3 py-1.5 text-sm font-medium text-red-600 hover:bg-red-100 dark:hover:bg-red-900/30 rounded-lg transition-colors disabled:opacity-50"
            >
              <ThumbsDown className="w-4 h-4" />
              Reject
            </button>
            <button
              onClick={handleApprove}
              disabled={isProcessing}
              className="flex items-center gap-1 px-3 py-1.5 text-sm font-medium text-white bg-green-600 hover:bg-green-700 rounded-lg transition-colors disabled:opacity-50"
            >
              {isProcessing ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : (
                <ThumbsUp className="w-4 h-4" />
              )}
              Approve
            </button>
          </div>
        )}

        {action.status === 'approved' && (
          <span className="text-xs text-green-600 flex items-center gap-1">
            <CheckCircle2 className="w-3 h-3" />
            Ready to execute
          </span>
        )}

        {action.status === 'executed' && (
          <span className="text-xs text-blue-600 flex items-center gap-1">
            <Play className="w-3 h-3" />
            Executed
          </span>
        )}

        {action.status === 'rejected' && action.review_notes && (
          <span className="text-xs text-muted-foreground">
            Reason: {action.review_notes}
          </span>
        )}
      </div>
    </div>
  );
}

interface AgentActionsReviewProps {
  className?: string;
}

export function AgentActionsReview({ className }: AgentActionsReviewProps) {
  const [actions, setActions] = useState<AgentAction[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [processingIds, setProcessingIds] = useState<Set<string>>(new Set());
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [statusFilter, setStatusFilter] = useState<ActionStatus | 'all'>('pending');
  const [executing, setExecuting] = useState(false);
  const [pendingCount, setPendingCount] = useState(0);
  const [approvedCount, setApprovedCount] = useState(0);

  const fetchActions = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const response = await agentActionsApi.list({
        status: statusFilter === 'all' ? undefined : statusFilter,
        limit: 50,
      });
      // Handle both array response and object response formats
      const actionsList = Array.isArray(response) ? response : (response?.actions || []);
      const pending = Array.isArray(response)
        ? actionsList.filter(a => a.status === 'pending').length
        : (response?.pending_count || 0);

      setActions(actionsList);
      setPendingCount(pending);
      // Count approved actions
      const approved = actionsList.filter(a => a.status === 'approved').length;
      setApprovedCount(approved);
    } catch (err: any) {
      // Don't show error if endpoint just doesn't exist yet (404)
      if (err?.response?.status === 404) {
        setActions([]);
        setPendingCount(0);
        setApprovedCount(0);
      } else {
        setError(err.message || 'Failed to load actions');
      }
    } finally {
      setLoading(false);
    }
  }, [statusFilter]);

  useEffect(() => {
    fetchActions();
  }, [fetchActions]);

  const handleApprove = async (id: string, notes?: string) => {
    setProcessingIds(prev => new Set(prev).add(id));
    try {
      await agentActionsApi.approve(id, notes);
      // Update local state
      setActions(prev => prev.map(a =>
        a.id === id ? { ...a, status: 'approved' as ActionStatus, review_notes: notes } : a
      ));
      setPendingCount(prev => Math.max(0, prev - 1));
      setApprovedCount(prev => prev + 1);
    } catch (err: any) {
      setError(err.message || 'Failed to approve action');
    } finally {
      setProcessingIds(prev => {
        const next = new Set(prev);
        next.delete(id);
        return next;
      });
    }
  };

  const handleReject = async (id: string, reason?: string) => {
    setProcessingIds(prev => new Set(prev).add(id));
    try {
      await agentActionsApi.reject(id, reason);
      // Update local state
      setActions(prev => prev.map(a =>
        a.id === id ? { ...a, status: 'rejected' as ActionStatus, review_notes: reason } : a
      ));
      setPendingCount(prev => Math.max(0, prev - 1));
    } catch (err: any) {
      setError(err.message || 'Failed to reject action');
    } finally {
      setProcessingIds(prev => {
        const next = new Set(prev);
        next.delete(id);
        return next;
      });
    }
  };

  const handleBatchApprove = async () => {
    if (selectedIds.size === 0) return;

    const ids = Array.from(selectedIds);
    setProcessingIds(new Set(ids));
    try {
      await agentActionsApi.batchApprove(ids);
      setActions(prev => prev.map(a =>
        selectedIds.has(a.id) ? { ...a, status: 'approved' as ActionStatus } : a
      ));
      setPendingCount(prev => Math.max(0, prev - selectedIds.size));
      setApprovedCount(prev => prev + selectedIds.size);
      setSelectedIds(new Set());
    } catch (err: any) {
      setError(err.message || 'Failed to batch approve');
    } finally {
      setProcessingIds(new Set());
    }
  };

  const handleBatchReject = async () => {
    if (selectedIds.size === 0) return;

    const ids = Array.from(selectedIds);
    setProcessingIds(new Set(ids));
    try {
      await agentActionsApi.batchReject(ids);
      setActions(prev => prev.map(a =>
        selectedIds.has(a.id) ? { ...a, status: 'rejected' as ActionStatus } : a
      ));
      setPendingCount(prev => Math.max(0, prev - selectedIds.size));
      setSelectedIds(new Set());
    } catch (err: any) {
      setError(err.message || 'Failed to batch reject');
    } finally {
      setProcessingIds(new Set());
    }
  };

  const handleExecuteApproved = async () => {
    setExecuting(true);
    try {
      const result = await agentActionsApi.executeApproved();
      // Refresh to show updated statuses
      await fetchActions();
      if (result.failed > 0) {
        setError(`Executed ${result.executed}, failed ${result.failed}`);
      }
    } catch (err: any) {
      setError(err.message || 'Failed to execute actions');
    } finally {
      setExecuting(false);
    }
  };

  const handleToggleSelect = (id: string) => {
    setSelectedIds(prev => {
      const next = new Set(prev);
      if (next.has(id)) {
        next.delete(id);
      } else {
        next.add(id);
      }
      return next;
    });
  };

  const handleSelectAll = () => {
    const pendingActions = actions.filter(a => a.status === 'pending');
    if (selectedIds.size === pendingActions.length) {
      setSelectedIds(new Set());
    } else {
      setSelectedIds(new Set(pendingActions.map(a => a.id)));
    }
  };

  const pendingActions = actions.filter(a => a.status === 'pending');

  return (
    <div className={cn("space-y-4", className)}>
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="p-2 bg-gradient-to-br from-violet-500 to-purple-600 rounded-lg">
            <Bot className="w-5 h-5 text-white" />
          </div>
          <div>
            <h2 className="text-lg font-semibold text-foreground">Agent Actions</h2>
            <p className="text-sm text-muted-foreground">
              Review and approve AI-proposed actions
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {/* Stats badges */}
          {pendingCount > 0 && (
            <span className="px-2 py-1 rounded-full text-xs font-semibold border bg-white text-amber-700 border-amber-300 dark:bg-card dark:text-amber-300 dark:border-amber-700">
              {pendingCount} pending
            </span>
          )}
          {approvedCount > 0 && (
            <span className="px-2 py-1 rounded-full text-xs font-semibold border bg-white text-green-700 border-green-300 dark:bg-card dark:text-green-300 dark:border-green-700">
              {approvedCount} ready
            </span>
          )}

          <button
            onClick={fetchActions}
            disabled={loading}
            className="p-2 hover:bg-secondary rounded-lg transition-colors text-muted-foreground"
            title="Refresh"
          >
            <RefreshCw className={cn("w-4 h-4", loading && "animate-spin")} />
          </button>
        </div>
      </div>

      {/* Filters and batch actions */}
      <div className="flex items-center justify-between gap-4 flex-wrap">
        <div className="flex items-center gap-2">
          <Filter className="w-4 h-4 text-muted-foreground" />
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as ActionStatus | 'all')}
            className="text-sm bg-secondary border-0 rounded-lg px-3 py-1.5 focus:ring-2 focus:ring-primary"
          >
            <option value="all">All Status</option>
            <option value="pending">Pending</option>
            <option value="approved">Approved</option>
            <option value="rejected">Rejected</option>
            <option value="executed">Executed</option>
            <option value="failed">Failed</option>
          </select>
        </div>

        <div className="flex items-center gap-2">
          {/* Batch actions for pending */}
          {pendingActions.length > 0 && (
            <>
              <button
                onClick={handleSelectAll}
                className="text-xs text-muted-foreground hover:text-foreground"
              >
                {selectedIds.size === pendingActions.length ? 'Deselect all' : 'Select all'}
              </button>
              {selectedIds.size > 0 && (
                <>
                  <button
                    onClick={handleBatchReject}
                    disabled={processingIds.size > 0}
                    className="flex items-center gap-1 px-2 py-1 text-xs font-medium text-red-600 hover:bg-red-100 dark:hover:bg-red-900/30 rounded transition-colors"
                  >
                    <XCircle className="w-3 h-3" />
                    Reject ({selectedIds.size})
                  </button>
                  <button
                    onClick={handleBatchApprove}
                    disabled={processingIds.size > 0}
                    className="flex items-center gap-1 px-2 py-1 text-xs font-medium text-green-600 hover:bg-green-100 dark:hover:bg-green-900/30 rounded transition-colors"
                  >
                    <CheckCircle2 className="w-3 h-3" />
                    Approve ({selectedIds.size})
                  </button>
                </>
              )}
            </>
          )}

          {/* Execute approved */}
          {approvedCount > 0 && (
            <button
              onClick={handleExecuteApproved}
              disabled={executing}
              className="flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium text-white bg-gradient-to-r from-blue-500 to-cyan-500 hover:from-blue-600 hover:to-cyan-600 rounded-lg transition-colors disabled:opacity-50"
            >
              {executing ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : (
                <Play className="w-4 h-4" />
              )}
              Execute Approved ({approvedCount})
            </button>
          )}
        </div>
      </div>

      {/* Error message */}
      {error && (
        <div className="p-3 bg-red-100 dark:bg-red-900/30 border border-red-200 dark:border-red-800 rounded-lg text-sm text-red-700 dark:text-red-400 flex items-center gap-2">
          <AlertTriangle className="w-4 h-4" />
          {error}
          <button onClick={() => setError(null)} className="ml-auto">
            <XCircle className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* Actions list */}
      {loading ? (
        <div className="flex items-center justify-center py-12">
          <Loader2 className="w-6 h-6 animate-spin text-muted-foreground" />
        </div>
      ) : actions.length === 0 ? (
        <div className="text-center py-12">
          <Bot className="w-12 h-12 mx-auto text-muted-foreground/50 mb-3" />
          <p className="text-muted-foreground">No agent actions to review</p>
          <p className="text-sm text-muted-foreground/75 mt-1">
            Actions will appear here when the AI suggests them for signals
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          {actions.map((action) => (
            <ActionCard
              key={action.id}
              action={action}
              onApprove={handleApprove}
              onReject={handleReject}
              isProcessing={processingIds.has(action.id)}
              isSelected={selectedIds.has(action.id)}
              onToggleSelect={action.status === 'pending' ? handleToggleSelect : undefined}
            />
          ))}
        </div>
      )}
    </div>
  );
}
