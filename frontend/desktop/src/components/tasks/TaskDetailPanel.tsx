import React, { useState, useEffect } from 'react';
import { Task } from './TaskCard';
import { cn } from '@/lib/utils';
import { ManagedAuthPopover } from './ManagedAuthPopover';
import {
  ArrowLeft,
  X,
  FileText,
  Receipt,
  RefreshCw,
  Clock,
  TrendingUp,
  TrendingDown,
  Minus,
  Calendar,
  Link2,
  User,
  Building2,
  Tag,
  ChevronRight,
  ChevronDown,
  Check,
  RotateCcw,
  Trash2,
  Unplug,
  Video,
  AlertCircle,
  Layers,
} from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { useAuth } from '@/lib/auth/auth-context';
import { VideoReplayViewer } from '../replay/VideoReplayViewer';
import { BookkeeperFlowDiagram } from './BookkeeperFlowDiagram';
import { ExecutionTimeline } from './ExecutionTimeline';
import { completeBrowserContextTakeover, startBrowserContextTakeover } from '@/lib/api/browser-context';

const formatExtractedValue = (value: any) => {
  if (value === null || value === undefined) return '';
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  try {
    const json = JSON.stringify(value);
    if (!json) return String(value);
    return json.length > 160 ? `${json.slice(0, 157)}…` : json;
  } catch {
    return String(value);
  }
};

interface TaskDetailPanelProps {
  task: Task | null;
  onClose: () => void;
  onStatusChange?: (taskId: string, newStatus: string) => void;
  onRequestContext?: (task: Task) => void;
  onDelete?: (taskId: string) => void;
  onCancelContextRequest?: (taskId: string) => void;
  variant?: 'panel' | 'screen';
  headerActions?: React.ReactNode;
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
    default: return <FileText className="w-5 h-5" />;
  }
};

const formatCurrency = (amount: number, currency: string = 'GBP') => {
  const symbols: Record<string, string> = { GBP: '£', USD: '$', EUR: '€' };
  return `${symbols[currency] || currency} ${amount.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
};

interface ExecutionDetailResponse {
  leased_by?: string | null;
  timeline: Array<{
    type: string;
    timestamp?: string;
    description: string;
    url?: string;
    element?: string;
    result?: string;
    worker_id?: string;
  }>;
  execution_timeline?: Array<{
    step_number: number;
    action: string;
    success: boolean;
    duration_ms: number;
    url?: string;
    error?: string;
    data?: Record<string, unknown>;
  }> | null;
  executor_type?: string | null;
  graduation_confidence?: number | null;
  graduation_threshold?: number | null;
  graduation_reason?: string | null;
  timeline_state?: string;
  timeline_source?: 'browser_execution' | 'execution_timeline' | 'durable_events' | 'none';
  timeline_event_count?: number;
  timeline_missing_reason?: string | null;
  flow_steps?: Array<{
    step_number: number;
    task: string;
    label: string;
    outcome: string;
    source: string;
    timestamp?: string | null;
    details?: Record<string, unknown>;
  }>;
  customer_flow_steps?: Array<{
    step_number: number;
    label: string;
    outcome: string;
    timestamp?: string | null;
    details?: Record<string, unknown>;
  }>;
  customer_flow_source?: 'browser_execution' | 'execution_timeline' | 'durable_events' | 'none';
  auth_state?: 'authenticated' | 'unauthenticated' | 'unknown';
  reauth_handoff_required?: boolean;
  blocked_reason?: string | null;
  context_freshness_seconds?: number | null;
  context_quality_score?: number | null;
  auth_policy?: string;
  auth_probe_final_url?: string | null;
  auth_probe_at?: string | null;
  auth_profile_state?: 'healthy' | 'stale' | 'blocked' | 'unknown' | string;
  reauth_requested_at?: string | null;
  browser_context_request_id?: string | null;
  bookkeeper_evidence?: Record<string, unknown> | null;
  completion_gate?: 'browser_verification' | 'json' | 'evidence' | 'none';
  completion_gate_reason?: string | null;
  fork_created_by?: string | null;
}

export function TaskDetailPanel({
  task,
  onClose,
  onStatusChange,
  onDelete,
  variant = 'panel',
  headerActions,
}: TaskDetailPanelProps) {
  const { session } = useAuth();
  const [showVideoReplay, setShowVideoReplay] = useState(false);
  const [executionDetail, setExecutionDetail] = useState<ExecutionDetailResponse | null>(null);
  const [loadingExecution, setLoadingExecution] = useState(false);
  const [executionFlowCollapsed, setExecutionFlowCollapsed] = useState(false);
  const [takeoverLoading, setTakeoverLoading] = useState(false);
  const [takeoverMessage, setTakeoverMessage] = useState<string | null>(null);
  const [takeoverError, setTakeoverError] = useState<string | null>(null);
  const [managedAuthOpen, setManagedAuthOpen] = useState(false);
  const [managedAuthUrl, setManagedAuthUrl] = useState<string | null>(null);

  useEffect(() => {
    // Reset managed-auth UI when switching tasks.
    setManagedAuthOpen(false);
    setManagedAuthUrl(null);
  }, [task?.id]);
  const confidenceValue = typeof task?.confidence === 'number' && Number.isFinite(task.confidence)
    ? task.confidence
    : null;
  const confidenceColor = getConfidenceColor(confidenceValue);
  const extracted = (task?.extractedData || {}) as Record<string, any>;
  const isGrowthTask =
    String(extracted.domain || '').toLowerCase() === 'growth_ops' ||
    String(task?.type || '').startsWith('growth_');
  const isEngineeringTask =
    String(extracted.ops_domain || extracted.domain || '').toLowerCase().trim() === 'engineering_ops' ||
    String(task?.type || '').toLowerCase().startsWith('engineering_') ||
    String(task?.type || '').toLowerCase() === 'developer_task';
  const growthPostUrl = extracted.original_post_url || extracted.raw?.source_url || null;
  const growthPostContent = extracted.post_content || extracted.raw?.content || null;
  const growthComments: Array<{ author?: string; text?: string; score?: number; posted_ago?: string }> = Array.isArray(extracted.post_comments)
    ? extracted.post_comments
    : Array.isArray(extracted.raw?.comments)
    ? extracted.raw.comments
    : [];
  const growthImpressions =
    extracted.impressions ??
    extracted.raw?.engagement?.impressions ??
    extracted.raw?.impressions ??
    extracted.raw?.views ??
    null;
  const growthReactions =
    extracted.reactions ??
    extracted.raw?.engagement?.likes ??
    extracted.raw?.score ??
    null;
  const growthCommentsCount =
    extracted.comments_count ??
    extracted.raw?.num_comments ??
    (growthComments.length > 0 ? growthComments.length : null);

  // Fetch execution details when task changes
  useEffect(() => {
    if (task) {
      fetchExecutionDetail();
      setExecutionFlowCollapsed(false);
      setTakeoverMessage(null);
      setTakeoverError(null);
    }
  }, [task?.id]);

  const fetchExecutionDetail = async (): Promise<ExecutionDetailResponse | null> => {
    if (!task || !session?.access_token) return null;
    setLoadingExecution(true);
    try {
      const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';
      const response = await fetch(
        `${API_URL}/api/v1/worker/execution/${task.id}`,
        {
          headers: {
            'Authorization': `Bearer ${session.access_token}`,
            'Content-Type': 'application/json',
          },
        }
      );
      if (response.ok) {
        const data = await response.json();
        setExecutionDetail(data);
        return data;
      }
    } catch (error) {
      console.log('No execution detail found or error fetching:', error);
    } finally {
      setLoadingExecution(false);
    }
    return null;
  };

  const hasExecutionTimeline =
    !!(executionDetail?.timeline && executionDetail.timeline.length > 0) ||
    !!(executionDetail?.execution_timeline && executionDetail.execution_timeline.length > 0) ||
    !!(executionDetail?.customer_flow_steps && executionDetail.customer_flow_steps.length > 0) ||
    !!(executionDetail?.flow_steps && executionDetail.flow_steps.length > 0) ||
    !!((executionDetail?.timeline_event_count || 0) > 0);
  const isWaitingForFirstStep = executionDetail?.timeline_state === 'waiting_for_first_step';
  const showExecutionFlowSection =
    loadingExecution ||
    hasExecutionTimeline ||
    isWaitingForFirstStep ||
    executionDetail?.timeline_source === 'durable_events';
  const executionFlowWorkerLabel =
    task?.type === 'bookkeeping' ||
    (executionDetail?.leased_by || '').toLowerCase().includes('bookkeeper') ||
    (executionDetail?.fork_created_by || '').toLowerCase().includes('bookkeeper')
      ? 'Bookkeeper Worker'
      : 'Research Worker';
  const timelineSourceLabel =
    executionDetail?.timeline_source === 'durable_events'
      ? `Source: ${executionFlowWorkerLabel} (durable trace)`
      : executionDetail?.timeline_source === 'execution_timeline'
        ? `Source: ${executionFlowWorkerLabel} (execution timeline)`
        : executionDetail?.timeline_source === 'browser_execution'
          ? `Source: ${executionFlowWorkerLabel} (browser execution)`
          : null;
  const authState = executionDetail?.auth_state || 'unknown';
  const reauthRequired = !!executionDetail?.reauth_handoff_required;
  const authPolicy = executionDetail?.auth_policy || 'session_only';
  const authProfileState = executionDetail?.auth_profile_state || 'unknown';
  const authProbeFinalUrl = executionDetail?.auth_probe_final_url;
  const reauthRequestedAt = executionDetail?.reauth_requested_at;
  const isBookkeeperFinalized =
    task?.status === 'approved' &&
    Boolean((task?.extractedData as Record<string, unknown> | undefined)?.bookkeeper_success);
  const bookkeeperGate =
    (executionDetail?.completion_gate as any) ||
    String((task?.extractedData as any)?.bookkeeper_completion_gate || '');

  const runTakeoverAction = async (action: 'start' | 'complete') => {
    // The worker may set reauth flags before the BrowserContextRequest row is created.
    // Retry a couple times to avoid "no request id" dead-ends in the UI.
    let current = executionDetail;
    for (let i = 0; i < 3; i++) {
      if (current?.browser_context_request_id) break;
      current = await fetchExecutionDetail();
      if (current?.browser_context_request_id) break;
      await new Promise((r) => setTimeout(r, 400));
    }
    const requestId = current?.browser_context_request_id;
    if (!requestId) {
      setTakeoverError('No takeover request id available yet. Please wait a moment and retry.');
      return;
    }
    setTakeoverLoading(true);
    setTakeoverError(null);
    setTakeoverMessage(action === 'start' ? 'Starting takeover…' : 'Resuming automation…');
    try {
      if (action === 'start') {
        const resp = await startBrowserContextTakeover(requestId);
        const viewerUrl: string | undefined =
          (resp as any)?.data?.viewer_url || (resp as any)?.data?.viewerUrl || (resp as any)?.data?.viewer_url;
        if (viewerUrl) {
          // Prefer keeping the user in-app; open the managed auth popover.
          setManagedAuthUrl(viewerUrl);
          setManagedAuthOpen(true);
          setTakeoverMessage('Takeover started. Complete login in the embedded session, then click Resume Automation.');
        } else {
          setTakeoverMessage('Takeover started. Open the managed auth session from the task timeline, then click Resume Automation.');
        }
      } else {
        await completeBrowserContextTakeover(requestId, {});
        setTakeoverMessage('Resume requested. If session is refreshed, automation will re-queue shortly.');
        setManagedAuthOpen(false);
      }
      await fetchExecutionDetail();
    } catch (error) {
      console.error(error);
      const message =
        error && typeof error === 'object' && 'message' in error
          ? String((error as any).message)
          : 'Takeover request failed';
      setTakeoverError(message);
      setTakeoverMessage(null);
    } finally {
      setTakeoverLoading(false);
    }
  };

  return (
    <AnimatePresence>
      {task && (
        <motion.div
          initial={{ opacity: 0, x: 20 }}
          animate={{ opacity: 1, x: 0 }}
          exit={{ opacity: 0, x: 20 }}
          transition={{ type: 'spring', stiffness: 300, damping: 30 }}
          className={cn(
            'bg-card h-full flex flex-col overflow-hidden',
            variant === 'panel' ? 'border-l border-border' : 'border-0'
          )}
        >
          {/* Header */}
          <div className={cn('border-b border-border flex items-center justify-between', variant === 'panel' ? 'px-6 py-4' : 'px-3 py-3')}>
            {variant === 'screen' ? (
              <button
                type="button"
                onClick={onClose}
                className="inline-flex items-center gap-2 rounded-xl border border-border bg-card px-3 py-2 text-sm font-semibold hover:bg-secondary/60"
              >
                <ArrowLeft className="w-4 h-4" />
                Back
              </button>
            ) : (
              <div className="flex items-center gap-3">
                <div className={cn('p-2 rounded-lg', getTypeColor(task.type))}>{getTypeIcon(task.type)}</div>
                <div>
                  <h2 className="text-lg font-semibold text-foreground">Task Details</h2>
                  <p className="text-xs text-muted-foreground">ID: {task.id.slice(0, 8)}</p>
                </div>
              </div>
            )}

            {variant === 'screen' ? (
              <div className="min-w-0 flex-1 text-center">
                <div className="text-sm font-bold text-foreground">Task Detail</div>
                <div className="truncate text-xs text-muted-foreground">{task.summary}</div>
              </div>
            ) : null}

            <div className="flex items-center gap-2">
              {/* Source Disconnected Indicator */}
              {(task.sourceStatus === 'disconnected' || task.sourceStatus === 'expired') && (
                <div className="flex items-center gap-1 px-2 py-1 bg-amber-100 text-amber-700 rounded-full text-xs font-medium">
                  <Unplug className="w-3 h-3" />
                  <span>Source {task.sourceStatus}</span>
                </div>
              )}
              {/* Delete Button */}
              {onDelete && (
                <button
                  onClick={() => onDelete(task.id)}
                  className="p-2 hover:bg-red-50 hover:text-red-600 rounded-lg transition-colors text-muted-foreground"
                  title="Delete task"
                >
                  <Trash2 className="w-5 h-5" />
                </button>
              )}
              {headerActions}

              {variant === 'panel' ? (
                <button onClick={onClose} className="p-2 hover:bg-secondary rounded-lg transition-colors">
                  <X className="w-5 h-5 text-muted-foreground" />
                </button>
              ) : null}
            </div>
          </div>

          {/* Content */}
          <div
            className={cn(
              'flex-1 overflow-y-auto space-y-6',
              variant === 'panel' ? 'p-6' : 'px-3 py-3',
              // In mobile "screen" mode, reserve room for fixed bottom chrome.
              variant === 'screen' &&
                'pb-[calc(var(--mobile-tabs-h,4rem)+env(safe-area-inset-bottom)+var(--mobile-action-h,88px)+var(--mobile-ask-h,0px)+24px)]'
            )}
          >
            {/* Summary */}
            <div>
              <h3 className="text-xl font-semibold text-foreground mb-2">{task.summary}</h3>
              <div className="flex items-center gap-3 text-sm text-muted-foreground">
                <span className={cn("px-2 py-1 rounded-full text-xs font-medium capitalize", getStatusColor(task.status))}>
                  {task.status.replace('_', ' ')}
                </span>
                {isBookkeeperFinalized && (
                  <span className="px-2 py-1 rounded-full text-xs font-medium bg-emerald-100 text-emerald-700">
                    {String(bookkeeperGate).toLowerCase() === 'evidence'
                      ? 'Finalized (Evidence)'
                      : String(bookkeeperGate).toLowerCase() === 'browser_verification'
                        ? 'Finalized (Browser)'
                        : 'Finalized (JSON)'}
                  </span>
                )}
                <span className="flex items-center gap-1">
                  <Clock className="w-4 h-4" />
                  {formatDate(task.createdAt)}
                </span>
              </div>
            </div>

            {/* Amount */}
            {task.amount && (
              <div className="bg-secondary/50 rounded-xl p-4">
                <p className="text-sm text-muted-foreground mb-1">Amount</p>
                <p className="text-3xl font-bold text-foreground">
                  {formatCurrency(task.amount, task.currency)}
                </p>
              </div>
            )}

            {/* Confidence Score */}
            <div className={cn("rounded-xl p-4", confidenceColor.bg)}>
              <div className="flex items-center justify-between mb-2">
                <p className="text-sm font-medium">AI Confidence</p>
                <div className="flex items-center gap-2">
                  {confidenceValue === null ? (
                    <Minus className={cn("w-5 h-5", confidenceColor.text)} />
                  ) : confidenceValue >= 70 ? (
                    <TrendingUp className={cn("w-5 h-5", confidenceColor.text)} />
                  ) : confidenceValue >= 50 ? (
                    <Minus className={cn("w-5 h-5", confidenceColor.text)} />
                  ) : (
                    <TrendingDown className={cn("w-5 h-5", confidenceColor.text)} />
                  )}
                  <span className={cn("text-2xl font-bold", confidenceColor.text)}>
                    {confidenceValue === null ? 'N/A' : `${parseFloat(confidenceValue.toFixed(2))}%`}
                  </span>
                </div>
              </div>
              {confidenceValue !== null && (
                <div className="h-3 bg-white/50 rounded-full overflow-hidden">
                  <div
                    className={cn(
                      "h-full rounded-full transition-all",
                      confidenceValue >= 90 ? "bg-green-500" :
                      confidenceValue >= 70 ? "bg-yellow-500" :
                      confidenceValue >= 50 ? "bg-orange-500" : "bg-red-500"
                    )}
                    style={{ width: `${confidenceValue}%` }}
                  />
                </div>
              )}
            </div>

            {task.status === 'needs_context' && (
              <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3">
                <p className="text-xs font-semibold uppercase tracking-wide text-amber-800">
                  Needs Context Reason
                </p>
                <p className="mt-1 text-sm text-amber-900">
                  {reauthRequired
                    ? 'Session refresh is required to continue automation. Start takeover to refresh your Xero session.'
                    : executionDetail?.graduation_reason === 'below_threshold'
                      ? 'Graduation score is below the configured threshold.'
                      : executionDetail?.graduation_reason === 'invoice_found'
                        ? 'Invoice evidence found but additional review is still required.'
                        : executionDetail?.graduation_reason
                          ? 'Graduation score policy requested human context.'
                          : (String((task.extractedData as any)?.needs_context_reason || '') || 'Additional context is required to proceed.')}
                </p>
                {!reauthRequired && executionDetail?.graduation_reason && (
                  <p className="mt-1 text-xs text-amber-800/90">
                    Graduation score: {typeof executionDetail.graduation_confidence === 'number'
                      ? `${(executionDetail.graduation_confidence * 100).toFixed(0)}%`
                      : 'N/A'}
                    {typeof executionDetail.graduation_threshold === 'number'
                      ? `, threshold: ${(executionDetail.graduation_threshold * 100).toFixed(0)}%`
                      : ''}
                  </p>
                )}
              </div>
            )}

            {executionDetail && (
              <div className="rounded-xl border border-border bg-secondary/20 px-4 py-3 space-y-2">
                <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  Auth State
                </p>
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
                  <span className={cn(
                    "px-2 py-0.5 rounded-full text-xs font-medium capitalize",
                    authState === 'authenticated'
                      ? 'bg-green-100 text-green-700'
                      : authState === 'unauthenticated'
                        ? 'bg-amber-100 text-amber-800'
                        : 'bg-gray-100 text-gray-700'
                  )}>
                    {authState}
                  </span>
                  {executionDetail.blocked_reason && (
                    <span className="text-xs text-muted-foreground">
                      blocked: {executionDetail.blocked_reason}
                    </span>
                  )}
                  <span className="text-xs text-muted-foreground">
                    profile: {authProfileState}
                  </span>
                  <span className="text-xs text-muted-foreground">
                    policy: {authPolicy}
                  </span>
                  {typeof executionDetail.context_quality_score === 'number' && (
                    <span className="text-xs text-muted-foreground">
                      quality: {executionDetail.context_quality_score}
                    </span>
                  )}
                </div>
                {reauthRequired && (
                  <div className="space-y-2">
                    <p className="text-xs text-amber-800 bg-amber-50 border border-amber-200 rounded-md px-2 py-1.5">
                      Session refresh required. Automation is paused until takeover is completed.
                    </p>
                    <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      disabled={takeoverLoading}
                      onClick={() => runTakeoverAction('start')}
                      title={executionDetail.browser_context_request_id ? 'Start manual takeover' : 'Will refresh execution details to resolve takeover request id'}
                      className="px-2.5 py-1 rounded-md text-xs font-medium bg-amber-100 text-amber-800 hover:bg-amber-200 disabled:opacity-60"
                    >
                      Start Takeover
                    </button>
                    <button
                      type="button"
                      disabled={takeoverLoading}
                      onClick={() => runTakeoverAction('complete')}
                      title={executionDetail.browser_context_request_id ? 'Resume automation after takeover' : 'Will refresh execution details to resolve takeover request id'}
                      className="px-2.5 py-1 rounded-md text-xs font-medium bg-green-100 text-green-800 hover:bg-green-200 disabled:opacity-60"
                    >
                      Resume Automation
                    </button>
                    </div>
                    {(takeoverMessage || takeoverError) && (
                      <p className={cn(
                        "text-[11px] rounded-md px-2 py-1",
                        takeoverError ? "bg-red-50 text-red-700 border border-red-200" : "bg-secondary/50 text-muted-foreground border border-border"
                      )}>
                        {takeoverError || takeoverMessage}
                      </p>
                    )}
                    {(reauthRequestedAt || authProbeFinalUrl) && (
                      <p className="text-[11px] text-muted-foreground flex min-w-0 flex-col gap-y-0.5 sm:flex-row sm:items-center sm:gap-1">
                        <span className="shrink-0">
                          {reauthRequestedAt ? `Requested: ${formatDate(reauthRequestedAt)}` : 'Requested: -'}
                        </span>
                        {authProbeFinalUrl && (
                          <span className="flex min-w-0 items-center gap-1">
                            <span className="shrink-0">• Probe URL:</span>
                            <a
                              href={authProbeFinalUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              title={authProbeFinalUrl}
                              className="min-w-0 flex-1 truncate underline underline-offset-2 hover:text-foreground"
                            >
                              {authProbeFinalUrl}
                            </a>
                          </span>
                        )}
                      </p>
                    )}
                  </div>
                )}
              </div>
            )}

            {isGrowthTask && (
              <div className="space-y-3 rounded-xl border border-border bg-secondary/20 p-4">
                <h4 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground">
                  Growth Signal Context
                </h4>
                {growthPostUrl && (
                  <a
                    href={String(growthPostUrl)}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-sm font-medium text-primary hover:underline"
                  >
                    <Link2 className="h-4 w-4" />
                    Open Original Post
                  </a>
                )}
                {growthPostContent && (
                  <div className="rounded-lg border border-border bg-card p-3">
                    <p className="text-xs font-medium text-muted-foreground">Post</p>
                    <p className="mt-1 text-sm text-foreground whitespace-pre-wrap">
                      {String(growthPostContent)}
                    </p>
                  </div>
                )}
                <div className="grid grid-cols-3 gap-2">
                  <div className="rounded-lg border border-border bg-card p-2">
                    <p className="text-[11px] text-muted-foreground">Impressions</p>
                    <p className="text-lg font-semibold">{growthImpressions ?? 'N/A'}</p>
                  </div>
                  <div className="rounded-lg border border-border bg-card p-2">
                    <p className="text-[11px] text-muted-foreground">Reactions</p>
                    <p className="text-lg font-semibold">{growthReactions ?? 'N/A'}</p>
                  </div>
                  <div className="rounded-lg border border-border bg-card p-2">
                    <p className="text-[11px] text-muted-foreground">Comments</p>
                    <p className="text-lg font-semibold">{growthCommentsCount ?? 'N/A'}</p>
                  </div>
                </div>
                {growthComments.length > 0 && (
                  <div className="space-y-2">
                    <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">Top Comments</p>
                    <div className="max-h-56 space-y-2 overflow-y-auto pr-1">
                      {growthComments.slice(0, 6).map((comment, index) => (
                        <div key={`growth-comment-${index}`} className="rounded-lg border border-border bg-card p-2">
                          <div className="flex items-center justify-between text-xs text-muted-foreground">
                            <span>{comment.author || 'Unknown author'}</span>
                            <span>{comment.posted_ago || ''}</span>
                          </div>
                          <p className="mt-1 text-sm text-foreground whitespace-pre-wrap">{comment.text || ''}</p>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* Engineering Ops — structured Linear issue details */}
            {isEngineeringTask && (() => {
              const linear = (typeof extracted.linear === 'object' && extracted.linear
                ? extracted.linear
                : {}) as Record<string, any>;
              const identifier = linear.identifier || extracted.vendor || null;
              const state = linear.state || extracted.category || null;
              const priority: number | null = typeof linear.priority === 'number' ? linear.priority : null;
              const priorityLabel =
                priority === 1 ? 'Urgent' :
                priority === 2 ? 'High' :
                priority === 3 ? 'Normal' :
                priority === 4 ? 'Low' :
                priority === 0 ? 'None' : null;
              const priorityColor =
                priority === 1 ? 'text-red-600' :
                priority === 2 ? 'text-orange-500' :
                priority === 3 ? 'text-blue-500' : 'text-muted-foreground';
              const team = (linear.team as any)?.name || null;
              const project = (linear.project as any)?.name || null;
              const assignee = (linear.assignee as any)?.name || null;
              const pm = (linear.pm as any)?.name || null;
              const labels: Array<{ id?: string; name: string }> =
                Array.isArray(linear.labels) ? linear.labels : [];
              const updatedAt = linear.updated_at || extracted.date || null;
              const createdAt = linear.created_at || null;
              const description = extracted.description || null;
              const externalUrl = extracted.external_url || linear.url || null;

              const fmtDate = (iso: string | null) => {
                if (!iso) return null;
                try {
                  return new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
                } catch { return iso; }
              };

              type Row = { icon: React.ReactNode; label: string; value: React.ReactNode };
              const rows: Row[] = [];
              if (identifier) rows.push({ icon: <Tag className="w-4 h-4" />, label: 'Identifier', value: identifier });
              if (state) rows.push({ icon: <Tag className="w-4 h-4" />, label: 'State', value: state });
              if (priorityLabel) rows.push({
                icon: <AlertCircle className={cn('w-4 h-4', priorityColor)} />,
                label: 'Priority',
                value: <span className={cn('font-medium', priorityColor)}>{priorityLabel}</span>,
              });
              if (team) rows.push({ icon: <Building2 className="w-4 h-4" />, label: 'Team', value: team });
              if (project) rows.push({ icon: <Layers className="w-4 h-4" />, label: 'Project', value: project });
              if (assignee) rows.push({ icon: <User className="w-4 h-4" />, label: 'Assignee', value: assignee });
              if (pm && pm !== assignee) rows.push({ icon: <User className="w-4 h-4" />, label: 'PM / Lead', value: pm });
              if (updatedAt) rows.push({ icon: <Calendar className="w-4 h-4" />, label: 'Updated', value: fmtDate(updatedAt) });
              if (createdAt) rows.push({ icon: <Calendar className="w-4 h-4" />, label: 'Created', value: fmtDate(createdAt) });

              return (
                <div className="space-y-4">
                  <h4 className="text-sm font-medium text-muted-foreground uppercase tracking-wider">
                    Linear Issue
                  </h4>
                  <div className="bg-secondary/30 rounded-xl overflow-hidden">
                    {rows.map((row, i) => (
                      <div
                        key={row.label}
                        className={cn('flex items-center justify-between px-4 py-3', i > 0 && 'border-t border-border/50')}
                      >
                        <div className="flex items-center gap-3 text-muted-foreground">
                          {row.icon}
                          <span className="text-sm">{row.label}</span>
                        </div>
                        <span className="text-sm font-medium text-foreground text-right max-w-[55%] truncate">
                          {row.value}
                        </span>
                      </div>
                    ))}
                    {labels.length > 0 && (
                      <div className={cn('flex items-start justify-between px-4 py-3', rows.length > 0 && 'border-t border-border/50')}>
                        <div className="flex items-center gap-3 text-muted-foreground">
                          <Tag className="w-4 h-4" />
                          <span className="text-sm">Labels</span>
                        </div>
                        <div className="flex flex-wrap justify-end gap-1 max-w-[55%]">
                          {labels.map((l) => (
                            <span
                              key={l.id || l.name}
                              className="px-2 py-0.5 rounded-full bg-secondary text-xs font-medium"
                            >
                              {l.name}
                            </span>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                  {description && (
                    <div className="rounded-xl border border-border bg-secondary/20 p-4">
                      <p className="text-xs font-medium text-muted-foreground uppercase tracking-wider mb-2">Description</p>
                      <p className="text-sm text-foreground whitespace-pre-wrap line-clamp-8">{description}</p>
                    </div>
                  )}
                  {externalUrl && (
                    <a
                      href={String(externalUrl)}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-2 text-sm font-medium text-primary hover:underline"
                    >
                      <Link2 className="w-4 h-4" />
                      Open in Linear
                    </a>
                  )}
                </div>
              );
            })()}

            {/* Extracted Data — generic flat list for non-engineering tasks */}
            {!isEngineeringTask && task.extractedData && Object.keys(task.extractedData).length > 0 && (
              <div>
                <h4 className="text-sm font-medium text-muted-foreground uppercase tracking-wider mb-3">
                  Extracted Data
                </h4>
                <div className="bg-secondary/30 rounded-xl overflow-hidden">
                  {Object.entries(task.extractedData).map(([key, value], index) => (
                    <div
                      key={key}
                      className={cn(
                        "flex items-center justify-between px-4 py-3",
                        index > 0 && "border-t border-border/50"
                      )}
                    >
                      <div className="flex items-center gap-3">
                        {getFieldIcon(key)}
                        <span className="text-sm text-muted-foreground capitalize">{key.replace('_', ' ')}</span>
                      </div>
                      <span
                        className={cn(
                          "text-sm font-medium text-foreground text-right max-w-[60%] truncate",
                          typeof value === 'object' && value !== null && "font-mono text-xs"
                        )}
                        title={(() => {
                          try {
                            return typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value);
                          } catch {
                            return String(value);
                          }
                        })()}
                      >
                        {formatExtractedValue(value)}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Execution Timeline - For research and bookkeeping workers */}
            {showExecutionFlowSection ? (
              <div className="space-y-3">
                <button
                  type="button"
                  onClick={() => setExecutionFlowCollapsed(prev => !prev)}
                  className="w-full flex items-center justify-between"
                >
                  <div className="flex items-center gap-2">
                    <h4 className="text-sm font-medium text-muted-foreground uppercase tracking-wider">
                      Execution Flow
                    </h4>
                    <span className="px-2 py-0.5 rounded-md bg-indigo-100 text-indigo-700 text-[11px] font-semibold">
                      {executionFlowWorkerLabel}
                    </span>
                  </div>
                  {executionFlowCollapsed ? (
                    <ChevronRight className="w-4 h-4 text-muted-foreground" />
                  ) : (
                    <ChevronDown className="w-4 h-4 text-muted-foreground" />
                  )}
                </button>
                {timelineSourceLabel && (
                  <div className="text-[11px] text-muted-foreground -mt-2">
                    {timelineSourceLabel}
                  </div>
                )}

                {!executionFlowCollapsed && (
                  <>
                    {loadingExecution ? (
                      <div className="flex items-center justify-center py-8">
                        <div className="animate-spin rounded-full h-6 w-6 border-b-2 border-primary"></div>
                      </div>
                    ) : (
                      <>
                        {isWaitingForFirstStep && (
                          <div className="rounded-lg border border-blue-200 bg-blue-50 px-3 py-2 text-xs text-blue-700">
                            Research started. First execution step will appear once browser actions are persisted.
                          </div>
                        )}

                        {/* Concise normalized flow steps (preferred UI abstraction) */}
                        {executionDetail?.customer_flow_steps && executionDetail.customer_flow_steps.length > 0 && (
                          <div className="space-y-2 max-h-80 overflow-y-auto">
                            {executionDetail.customer_flow_steps.map((step, index) => (
                              <div
                                key={`${step.step_number}-${index}-customer`}
                                className={cn(
                                  "flex gap-3 p-2 rounded-lg text-xs border",
                                  step.outcome === 'error'
                                    ? "bg-red-50 border-red-200"
                                    : step.outcome === 'start'
                                      ? "bg-blue-50 border-blue-200"
                                      : "bg-secondary/30 border-border"
                                )}
                              >
                                <div className="flex-shrink-0 w-5 h-5 rounded-full bg-card border border-border flex items-center justify-center text-[10px]">
                                  {step.step_number}
                                </div>
                                <div className="flex-1 min-w-0">
                                  <p className="font-medium text-foreground truncate">{step.label}</p>
                                  {step.details && typeof step.details.summary === 'string' && (
                                    <p className="text-[10px] text-muted-foreground truncate">{step.details.summary}</p>
                                  )}
                                </div>
                                {step.timestamp && (
                                  <span className="text-[10px] text-muted-foreground flex-shrink-0">
                                    {new Date(step.timestamp).toLocaleTimeString()}
                                  </span>
                                )}
                              </div>
                            ))}
                          </div>
                        )}

                        {/* Legacy normalized flow steps fallback */}
                        {executionDetail?.flow_steps && executionDetail.flow_steps.length > 0 && !(executionDetail?.customer_flow_steps && executionDetail.customer_flow_steps.length > 0) && (
                          <div className="space-y-2 max-h-80 overflow-y-auto">
                            {executionDetail.flow_steps.map((step, index) => (
                              <div
                                key={`${step.step_number}-${index}`}
                                className={cn(
                                  "flex gap-3 p-2 rounded-lg text-xs border",
                                  step.outcome === 'error'
                                    ? "bg-red-50 border-red-200"
                                    : step.outcome === 'start'
                                      ? "bg-blue-50 border-blue-200"
                                      : "bg-secondary/30 border-border"
                                )}
                              >
                                <div className="flex-shrink-0 w-5 h-5 rounded-full bg-card border border-border flex items-center justify-center text-[10px]">
                                  {step.step_number}
                                </div>
                                <div className="flex-1 min-w-0">
                                  <p className="font-medium text-foreground truncate">{step.label}</p>
                                  <p className="text-[10px] text-muted-foreground">{step.task}</p>
                                </div>
                                {step.timestamp && (
                                  <span className="text-[10px] text-muted-foreground flex-shrink-0">
                                    {new Date(step.timestamp).toLocaleTimeString()}
                                  </span>
                                )}
                              </div>
                            ))}
                          </div>
                        )}

                        {/* Visual Flow Diagram for Bookkeeping - uses execution_timeline (bookkeeper steps) */}
                        {task.type === 'bookkeeping' && executionDetail?.execution_timeline && executionDetail.execution_timeline.length > 0 && (
                          <BookkeeperFlowDiagram
                            phase={task.status === 'booked' || isBookkeeperFinalized ? 'complete' : executionDetail.execution_timeline.length > 7 ? 'reconciliation' : 'login'}
                            stepResults={executionDetail.execution_timeline.reduce((acc: any, step: any) => ({
                              ...acc,
                              [step.step_number]: { success: step.success, duration_ms: step.duration_ms, error: step.error }
                            }), {})}
                          />
                        )}

                        {/* Detailed Timeline List - uses execution_timeline (bookkeeper steps) */}
                        {executionDetail?.execution_timeline && executionDetail.execution_timeline.length > 0 && (
                          <ExecutionTimeline
                            timeline={executionDetail.execution_timeline as any}
                            className="mt-4"
                          />
                        )}

                        {/* Browser Events Timeline - for browser execution history */}
                        {executionDetail?.timeline && executionDetail.timeline.length > 0 && !executionDetail?.execution_timeline?.length && !(executionDetail?.customer_flow_steps && executionDetail.customer_flow_steps.length > 0) && !(executionDetail?.flow_steps && executionDetail.flow_steps.length > 0) && (
                          <div className="space-y-2 max-h-80 overflow-y-auto">
                            {executionDetail.timeline.map((event, index) => (
                              <div
                                key={index}
                                className={cn(
                                  "flex gap-3 p-2 rounded-lg text-xs",
                                  event.type === 'complete'
                                    ? "bg-green-50 border border-green-200"
                                    : event.type === 'error'
                                      ? "bg-red-50 border border-red-200"
                                      : event.type === 'start'
                                        ? "bg-blue-50 border border-blue-200"
                                        : "bg-secondary/30 border border-border"
                                )}
                              >
                                <div className="flex-shrink-0 w-5 h-5 rounded-full bg-card border border-border flex items-center justify-center text-[10px]">
                                  {event.type === 'navigate' ? '🧭' : event.type === 'click' ? '👆' : event.type === 'fill' ? '⌨️' : event.type === 'get_dom' ? '📄' : event.type === 'done' ? '✅' : '•'}
                                </div>
                                <div className="flex-1 min-w-0">
                                  <p className="font-medium text-foreground truncate">{event.description}</p>
                                  {event.url && (
                                    <p className="text-[10px] text-blue-500 truncate">{event.url}</p>
                                  )}
                                </div>
                                {event.timestamp && (
                                  <span className="text-[10px] text-muted-foreground flex-shrink-0">
                                    {new Date(event.timestamp).toLocaleTimeString()}
                                  </span>
                                )}
                              </div>
                            ))}
                          </div>
                        )}
                      </>
                    )}
                  </>
                )}
              </div>
            ) : null}

            {/* Session Replay Button - Legacy video recording */}
            {task.sessionRecordingUrl && (
              <button
                onClick={() => setShowVideoReplay(true)}
                className="w-full flex items-center justify-between px-4 py-3 bg-gradient-to-r from-primary/10 to-accent/10 rounded-xl border border-primary/20 hover:border-primary/40 transition-colors group"
              >
                <div className="flex items-center gap-3">
                  <div className="p-2 bg-primary/10 rounded-lg">
                    <Video className="w-5 h-5 text-primary" />
                  </div>
                  <div className="text-left">
                    <p className="font-medium text-foreground">View Session Recording</p>
                    <p className="text-xs text-muted-foreground">
                      {task.sessionRecordingDuration
                        ? `${Math.floor(task.sessionRecordingDuration / 60)}:${Math.floor(task.sessionRecordingDuration % 60).toString().padStart(2, '0')} recording`
                        : 'Watch the browser agent in action'}
                    </p>
                  </div>
                </div>
                <ChevronRight className="w-5 h-5 text-muted-foreground group-hover:text-foreground transition-colors" />
              </button>
            )}

            {/* Video Replay Modal - Legacy */}
            {showVideoReplay && task.sessionRecordingUrl && (
              <VideoReplayViewer
                videoUrl={task.sessionRecordingUrl}
                duration={task.sessionRecordingDuration}
                taskSummary={task.summary}
                onClose={() => setShowVideoReplay(false)}
              />
            )}

            {/* Action Buttons - for changing task status */}
            {variant !== 'screen' && onStatusChange && !isBookkeeperFinalized && task.status !== 'pending' && task.status !== 'leased' && task.status !== 'failed' && (
              <div className="space-y-3">
                <h4 className="text-sm font-medium text-muted-foreground uppercase tracking-wider">
                  Actions
                </h4>
                <div className="flex gap-2">
                  {task.status !== 'approved' && (
                    <button
                      onClick={() => onStatusChange(task.id, 'approved')}
                      className="flex-1 flex items-center justify-center gap-2 px-4 py-3 bg-green-100 hover:bg-green-200 text-green-700 rounded-xl font-medium transition-colors"
                    >
                      <Check className="w-5 h-5" />
                      Approve
                    </button>
                  )}
                  {task.status !== 'rejected' && (
                    <button
                      onClick={() => onStatusChange(task.id, 'rejected')}
                      className="flex-1 flex items-center justify-center gap-2 px-4 py-3 bg-red-100 hover:bg-red-200 text-red-700 rounded-xl font-medium transition-colors"
                    >
                      <X className="w-5 h-5" />
                      Reject
                    </button>
                  )}
                </div>
                <button
                  onClick={() => onStatusChange(task.id, 'pending')}
                  className="w-full flex items-center justify-center gap-2 px-4 py-2 bg-secondary hover:bg-secondary/80 text-foreground rounded-lg text-sm font-medium transition-colors"
                >
                  <RotateCcw className="w-4 h-4" />
                  Re-queue for Review
                </button>
              </div>
            )}

            {/* Pending task actions */}
            {variant !== 'screen' && onStatusChange && !isBookkeeperFinalized && task.status === 'pending' && (
              <div className="space-y-3">
                <h4 className="text-sm font-medium text-muted-foreground uppercase tracking-wider">
                  Quick Actions
                </h4>
                <div className="flex gap-2">
                  <button
                    onClick={() => onStatusChange(task.id, 'approved')}
                    className="flex-1 flex items-center justify-center gap-2 px-4 py-3 bg-green-500 hover:bg-green-600 text-white rounded-xl font-medium transition-colors"
                  >
                    <Check className="w-5 h-5" />
                    Approve
                  </button>
                  <button
                    onClick={() => onStatusChange(task.id, 'rejected')}
                    className="flex-1 flex items-center justify-center gap-2 px-4 py-3 bg-red-500 hover:bg-red-600 text-white rounded-xl font-medium transition-colors"
                  >
                    <X className="w-5 h-5" />
                    Reject
                  </button>
                </div>
              </div>
            )}
          </div>

          <ManagedAuthPopover
            isOpen={managedAuthOpen}
            viewerUrl={managedAuthUrl}
            onClose={() => setManagedAuthOpen(false)}
            title="Stimulir Managed Auth"
          />
        </motion.div>
      )}
    </AnimatePresence>
  );
}

function getTypeColor(type: Task['type']) {
  switch (type) {
    case 'invoice': return 'bg-blue-100 text-blue-700';
    case 'expense': return 'bg-purple-100 text-purple-700';
    case 'reconciliation': return 'bg-orange-100 text-orange-700';
    default: return 'bg-gray-100 text-gray-700';
  }
}

function getStatusColor(status: string) {
  switch (status) {
    case 'pending': return 'bg-yellow-100 text-yellow-800';
    case 'approved': return 'bg-green-100 text-green-800';
    case 'rejected': return 'bg-red-100 text-red-800';
    case 'needs_context': return 'bg-blue-100 text-blue-800';
    case 'leased': return 'bg-indigo-100 text-indigo-700';
    case 'failed': return 'bg-rose-100 text-rose-700';
    case 'completed': return 'bg-emerald-100 text-emerald-700';
    default: return 'bg-gray-100 text-gray-800';
  }
}

function formatDate(dateString: string) {
  return new Date(dateString).toLocaleDateString('en-GB', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit'
  });
}

function getFieldIcon(key: string) {
  const iconMap: Record<string, React.ReactNode> = {
    vendor: <Building2 className="w-4 h-4 text-muted-foreground" />,
    category: <Tag className="w-4 h-4 text-muted-foreground" />,
    date: <Calendar className="w-4 h-4 text-muted-foreground" />,
    description: <FileText className="w-4 h-4 text-muted-foreground" />,
    user: <User className="w-4 h-4 text-muted-foreground" />,
    link: <Link2 className="w-4 h-4 text-muted-foreground" />,
  };
  return iconMap[key.toLowerCase()] || <FileText className="w-4 h-4 text-muted-foreground" />;
}
