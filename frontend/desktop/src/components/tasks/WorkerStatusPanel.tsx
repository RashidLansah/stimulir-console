import { useState, useEffect } from 'react';
import { Clock, Play, Globe, Cpu, RefreshCw, X, ChevronRight, Zap, Search, ArrowLeft, FileText, Brain, CheckCircle, XCircle, AlertTriangle, RotateCcw } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useAuth } from '@/lib/auth/auth-context';
import { useBusiness } from '@/lib/business-context';
import { LiveSessionModal } from './LiveSessionModal';
import { Task } from './TaskCard';

// View modes for the popover
type ViewMode = 'overview' | 'researched' | 'failed' | 'task-detail';

// Extended research task with more details
interface ResearchedTask {
  id: string;
  task_type: string;
  summary: string;
  confidence_score: number;
  previous_confidence?: number;
  researched_at: string;
  status: string;
  execution_mode?: string;
  context_gathered?: {
    cookies_count?: number;
    localStorage_count?: number;
    tabs_count?: number;
    history_count?: number;
  };
  timeline?: Array<{
    type: string;
    timestamp?: string;
    description: string;
  }>;
}

interface WorkerStatus {
  tasks_queued: number;
  tasks_executing: number;
  tasks_researched: number;
  tasks_failed: number;
  currently_executing: {
    id: string;
    task_type: string;
    summary: string;
    execution_mode: string;
    confidence_score: number;
    leased_at: string;
    lease_expires_at: string;
    leased_by: string;
    attempt_count: number;
  } | null;
  queued_tasks: Array<{
    id: string;
    task_type: string;
    summary: string;
    confidence_score: number;
    created_at: string;
  }>;
  recent_research: Array<ResearchedTask>;
  all_researched?: Array<ResearchedTask>;
  failed_tasks?: Array<ResearchedTask>;
}

interface WorkerStatusPopoverProps {
  isOpen: boolean;
  onClose: () => void;
}

export function WorkerStatusPopover({ isOpen, onClose }: WorkerStatusPopoverProps) {
  const { session } = useAuth();
  const { activeProfile } = useBusiness();
  const [status, setStatus] = useState<WorkerStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [watchingTask, setWatchingTask] = useState<Task | null>(null);
  const [viewMode, setViewMode] = useState<ViewMode>('overview');
  const [selectedTask, setSelectedTask] = useState<ResearchedTask | null>(null);
  const [resettingTask, setResettingTask] = useState<string | null>(null);

  const resetTask = async (taskId: string, options: { resetAttempts?: boolean; resetConfidence?: boolean } = {}) => {
    if (!session?.access_token) return;

    setResettingTask(taskId);
    try {
      const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';
      const response = await fetch(
        `${API_URL}/api/v1/worker/reset-task/${taskId}`,
        {
          method: 'POST',
          headers: {
            'Authorization': `Bearer ${session.access_token}`,
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({
            reset_attempts: options.resetAttempts || false,
            reset_confidence: options.resetConfidence || false,
          }),
        }
      );

      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to reset task');
      }

      // Refresh status after reset
      await fetchStatus();
      setSelectedTask(null);
    } catch (err) {
      console.error('Failed to reset task:', err);
      alert(err instanceof Error ? err.message : 'Failed to reset task');
    } finally {
      setResettingTask(null);
    }
  };

  const fetchStatus = async () => {
    if (!session?.access_token || !activeProfile?.id) {
      setLoading(false);
      return;
    }

    try {
      const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';
      const response = await fetch(
        `${API_URL}/api/v1/worker/status?business_profile_id=${activeProfile.id}`,
        {
          headers: {
            'Authorization': `Bearer ${session.access_token}`,
            'Content-Type': 'application/json',
          },
        }
      );

      if (!response.ok) {
        throw new Error('Failed to fetch worker status');
      }

      const data = await response.json();
      setStatus(data);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unknown error');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (isOpen) {
      fetchStatus();
      const interval = setInterval(fetchStatus, 5000); // Poll every 5s when open
      return () => clearInterval(interval);
    }
  }, [isOpen, session?.access_token, activeProfile?.id]);

  const formatTimeAgo = (dateString: string) => {
    const date = new Date(dateString);
    const now = new Date();
    const diffMs = now.getTime() - date.getTime();
    const diffSecs = Math.floor(diffMs / 1000);
    const diffMins = Math.floor(diffSecs / 60);

    if (diffSecs < 60) return `${diffSecs}s ago`;
    if (diffMins < 60) return `${diffMins}m ago`;
    return `${Math.floor(diffMins / 60)}h ago`;
  };

  if (!isOpen) return null;

  const isExecuting = !!status?.currently_executing;
  const hasQueued = (status?.tasks_queued ?? 0) > 0;

  return (
    <>
      {/* Backdrop */}
      <div
        className="fixed inset-0 bg-black/20 z-40"
        onClick={onClose}
      />

      {/* Popover */}
      <div className="fixed top-16 right-4 w-[420px] bg-card rounded-xl border border-border shadow-2xl z-50 overflow-hidden">
        {/* Header */}
        <div className="px-4 py-3 border-b border-border bg-secondary/30 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <div className={cn(
              "w-2 h-2 rounded-full",
              isExecuting ? "bg-green-500 animate-pulse" : hasQueued ? "bg-yellow-500" : "bg-gray-400"
            )} />
            <span className="text-sm font-semibold text-foreground">Research Worker</span>
            {isExecuting && (
              <span className="text-xs px-2 py-0.5 bg-green-100 text-green-700 rounded-full">
                Executing
              </span>
            )}
            {!isExecuting && hasQueued && (
              <span className="text-xs px-2 py-0.5 bg-yellow-100 text-yellow-700 rounded-full">
                {status?.tasks_queued} Queued
              </span>
            )}
          </div>
          <div className="flex items-center gap-1">
            <button
              onClick={fetchStatus}
              className="p-1.5 hover:bg-secondary rounded-lg transition-colors"
              title="Refresh status"
            >
              <RefreshCw className="w-4 h-4 text-muted-foreground" />
            </button>
            <button
              onClick={onClose}
              className="p-1.5 hover:bg-secondary rounded-lg transition-colors"
            >
              <X className="w-4 h-4 text-muted-foreground" />
            </button>
          </div>
        </div>

        {loading && !status ? (
          <div className="p-8 text-center text-muted-foreground">
            <RefreshCw className="w-6 h-6 animate-spin mx-auto mb-2" />
            <span className="text-sm">Loading worker status...</span>
          </div>
        ) : error ? (
          <div className="p-8 text-center text-red-500">
            <span className="text-sm">{error}</span>
          </div>
        ) : status ? (
          <div className="max-h-[70vh] overflow-y-auto">
            {/* Stats Grid */}
            <div className="p-4 grid grid-cols-4 gap-2">
              <div className="text-center p-2 bg-yellow-50 dark:bg-yellow-950/30 rounded-lg border border-yellow-200 dark:border-yellow-800">
                <div className="text-xl font-bold text-yellow-600">{status.tasks_queued}</div>
                <div className="text-[10px] text-yellow-600/80 uppercase font-medium">Queued</div>
              </div>
              <div className="text-center p-2 bg-blue-50 dark:bg-blue-950/30 rounded-lg border border-blue-200 dark:border-blue-800">
                <div className="text-xl font-bold text-blue-600">{status.tasks_executing}</div>
                <div className="text-[10px] text-blue-600/80 uppercase font-medium">Executing</div>
              </div>
              <button
                onClick={() => status.tasks_researched > 0 && setViewMode('researched')}
                disabled={status.tasks_researched === 0}
                className={cn(
                  "text-center p-2 bg-green-50 dark:bg-green-950/30 rounded-lg border border-green-200 dark:border-green-800 transition-all",
                  status.tasks_researched > 0 && "hover:bg-green-100 dark:hover:bg-green-900/40 hover:border-green-300 cursor-pointer"
                )}
              >
                <div className="text-xl font-bold text-green-600">{status.tasks_researched}</div>
                <div className="text-[10px] text-green-600/80 uppercase font-medium">Researched</div>
              </button>
              <button
                onClick={() => status.tasks_failed > 0 && setViewMode('failed')}
                disabled={status.tasks_failed === 0}
                className={cn(
                  "text-center p-2 bg-red-50 dark:bg-red-950/30 rounded-lg border border-red-200 dark:border-red-800 transition-all",
                  status.tasks_failed > 0 && "hover:bg-red-100 dark:hover:bg-red-900/40 hover:border-red-300 cursor-pointer"
                )}
              >
                <div className="text-xl font-bold text-red-600">{status.tasks_failed}</div>
                <div className="text-[10px] text-red-600/80 uppercase font-medium">Failed</div>
              </button>
            </div>

            {/* View Mode: Researched Tasks List */}
            {viewMode === 'researched' && (
              <div className="px-4 pb-4">
                <div className="flex items-center gap-2 mb-3">
                  <button
                    onClick={() => { setViewMode('overview'); setSelectedTask(null); }}
                    className="p-1 hover:bg-secondary rounded-lg transition-colors"
                  >
                    <ArrowLeft className="w-4 h-4 text-muted-foreground" />
                  </button>
                  <h3 className="text-sm font-semibold text-foreground flex items-center gap-2">
                    <CheckCircle className="w-4 h-4 text-green-500" />
                    Researched ({status.tasks_researched})
                  </h3>
                </div>

                {selectedTask ? (
                  /* Task Detail View */
                  <div className="space-y-3">
                    <button
                      onClick={() => setSelectedTask(null)}
                      className="text-xs text-blue-500 hover:underline flex items-center gap-1"
                    >
                      <ArrowLeft className="w-3 h-3" /> Back to list
                    </button>
                    <div className="bg-secondary/30 rounded-lg p-3 space-y-3">
                      <div>
                        <p className="text-sm font-medium text-foreground">{selectedTask.summary}</p>
                        <div className="flex items-center gap-2 mt-1">
                          <span className={cn(
                            "text-xs px-2 py-0.5 rounded font-medium",
                            selectedTask.execution_mode === 'browser' ? "bg-violet-100 text-violet-700" : "bg-slate-100 text-slate-600"
                          )}>
                            {selectedTask.execution_mode === 'browser' ? <Globe className="w-3 h-3 inline mr-1" /> : <Cpu className="w-3 h-3 inline mr-1" />}
                            {selectedTask.execution_mode || 'api'}
                          </span>
                          <span className="text-xs text-muted-foreground">
                            {formatTimeAgo(selectedTask.researched_at)}
                          </span>
                        </div>
                      </div>

                      {/* Confidence Change */}
                      <div className="flex items-center gap-2 p-2 bg-green-50 dark:bg-green-950/30 rounded">
                        <Brain className="w-4 h-4 text-green-500" />
                        <span className="text-xs text-foreground">Confidence:</span>
                        {selectedTask.previous_confidence && (
                          <>
                            <span className="text-xs text-muted-foreground line-through">
                              {(selectedTask.previous_confidence * 100).toFixed(0)}%
                            </span>
                            <ChevronRight className="w-3 h-3 text-muted-foreground" />
                          </>
                        )}
                        <span className="text-xs font-bold text-green-600">
                          {(selectedTask.confidence_score * 100).toFixed(0)}%
                        </span>
                      </div>

                      {/* Context Gathered */}
                      {selectedTask.context_gathered && (
                        <div className="p-2 bg-blue-50 dark:bg-blue-950/30 rounded">
                          <div className="text-xs font-medium text-blue-700 dark:text-blue-400 mb-1 flex items-center gap-1">
                            <FileText className="w-3 h-3" /> Context Gathered
                          </div>
                          <div className="grid grid-cols-2 gap-1 text-xs text-muted-foreground">
                            {selectedTask.context_gathered.cookies_count !== undefined && (
                              <div>Cookies: {selectedTask.context_gathered.cookies_count}</div>
                            )}
                            {selectedTask.context_gathered.localStorage_count !== undefined && (
                              <div>LocalStorage: {selectedTask.context_gathered.localStorage_count}</div>
                            )}
                            {selectedTask.context_gathered.tabs_count !== undefined && (
                              <div>Tabs: {selectedTask.context_gathered.tabs_count}</div>
                            )}
                            {selectedTask.context_gathered.history_count !== undefined && (
                              <div>History: {selectedTask.context_gathered.history_count}</div>
                            )}
                          </div>
                        </div>
                      )}

                      {/* Timeline */}
                      {selectedTask.timeline && selectedTask.timeline.length > 0 && (
                        <div>
                          <div className="text-xs font-medium text-muted-foreground mb-2">Timeline</div>
                          <div className="space-y-1 max-h-40 overflow-y-auto">
                            {selectedTask.timeline.map((event, idx) => (
                              <div key={idx} className="flex items-start gap-2 text-xs p-1.5 bg-secondary/30 rounded">
                                <Zap className="w-3 h-3 text-yellow-500 flex-shrink-0 mt-0.5" />
                                <span className="text-foreground">{event.description}</span>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}

                      {/* Reset & Retry Actions - only show for resettable statuses */}
                      {['pending', 'leased', 'needs_human'].includes(selectedTask.status) ? (
                        <div className="pt-2 border-t border-border/50 space-y-2">
                          <button
                            onClick={() => resetTask(selectedTask.id, { resetConfidence: true })}
                            disabled={resettingTask === selectedTask.id}
                            className="w-full flex items-center justify-center gap-2 px-3 py-2 bg-amber-100 hover:bg-amber-200 text-amber-700 rounded-lg text-xs font-medium transition-colors disabled:opacity-50"
                          >
                            <RotateCcw className={cn("w-3 h-3", resettingTask === selectedTask.id && "animate-spin")} />
                            {resettingTask === selectedTask.id ? 'Resetting...' : 'Re-queue for Research'}
                          </button>
                          <button
                            onClick={() => resetTask(selectedTask.id, { resetAttempts: true, resetConfidence: true })}
                            disabled={resettingTask === selectedTask.id}
                            className="w-full flex items-center justify-center gap-2 px-3 py-2 bg-red-100 hover:bg-red-200 text-red-700 rounded-lg text-xs font-medium transition-colors disabled:opacity-50"
                          >
                            <RefreshCw className={cn("w-3 h-3", resettingTask === selectedTask.id && "animate-spin")} />
                            {resettingTask === selectedTask.id ? 'Resetting...' : 'Reset & Start Fresh'}
                          </button>
                          <p className="text-[10px] text-muted-foreground text-center">
                            Both options re-queue for research. "Start Fresh" also resets attempt count.
                          </p>
                        </div>
                      ) : (
                        <div className="pt-2 border-t border-border/50">
                          <div className="p-2 bg-green-50 dark:bg-green-950/30 rounded-lg text-center">
                            <CheckCircle className="w-4 h-4 text-green-500 mx-auto mb-1" />
                            <p className="text-xs font-medium text-green-700 dark:text-green-400">
                              Task {selectedTask.status === 'approved' || selectedTask.status === 'completed' ? 'Approved' : selectedTask.status}
                            </p>
                            <p className="text-[10px] text-muted-foreground">
                              Cannot reset {selectedTask.status} tasks
                            </p>
                          </div>
                        </div>
                      )}
                    </div>
                  </div>
                ) : (
                  /* Research Tasks List */
                  <div className="space-y-1 max-h-[50vh] overflow-y-auto">
                    {(status.all_researched || status.recent_research).map((task: ResearchedTask) => {
                      const isApproved = task.status === 'approved' || task.status === 'completed';
                      return (
                        <button
                          key={task.id}
                          onClick={() => setSelectedTask(task)}
                          className={cn(
                            "w-full flex items-center gap-2 p-2 rounded-lg text-left transition-colors",
                            isApproved
                              ? "bg-green-50/50 dark:bg-green-950/20 hover:bg-green-50 dark:hover:bg-green-950/30"
                              : "bg-secondary/20 hover:bg-secondary/40"
                          )}
                        >
                          {isApproved ? (
                            <CheckCircle className="w-4 h-4 text-green-500 flex-shrink-0" />
                          ) : (
                            <Zap className="w-4 h-4 text-amber-500 flex-shrink-0" />
                          )}
                          <div className="flex-1 min-w-0">
                            <p className="text-xs font-medium text-foreground truncate">{task.summary}</p>
                            <p className="text-[10px] text-muted-foreground">{formatTimeAgo(task.researched_at)}</p>
                          </div>
                          <div className="flex items-center gap-1">
                            {isApproved ? (
                              <span className="text-[10px] px-1.5 py-0.5 bg-green-100 text-green-700 rounded font-medium">
                                Approved
                              </span>
                            ) : (
                              <span className="text-[10px] px-1.5 py-0.5 bg-amber-100 text-amber-700 rounded font-medium">
                                {task.status === 'pending' ? 'Pending' : task.status}
                              </span>
                            )}
                            <span className="text-xs text-green-600 font-medium">
                              {(task.confidence_score * 100).toFixed(0)}%
                            </span>
                            <ChevronRight className="w-3 h-3 text-muted-foreground" />
                          </div>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            )}

            {/* View Mode: Failed Tasks List */}
            {viewMode === 'failed' && (
              <div className="px-4 pb-4">
                <div className="flex items-center gap-2 mb-3">
                  <button
                    onClick={() => { setViewMode('overview'); setSelectedTask(null); }}
                    className="p-1 hover:bg-secondary rounded-lg transition-colors"
                  >
                    <ArrowLeft className="w-4 h-4 text-muted-foreground" />
                  </button>
                  <h3 className="text-sm font-semibold text-foreground flex items-center gap-2">
                    <XCircle className="w-4 h-4 text-red-500" />
                    Failed ({status.tasks_failed})
                  </h3>
                </div>

                <div className="space-y-2 max-h-[50vh] overflow-y-auto">
                  {(status.failed_tasks || []).length > 0 ? (
                    status.failed_tasks?.map((task: ResearchedTask) => (
                      <div
                        key={task.id}
                        className="p-2 bg-red-50 dark:bg-red-950/20 rounded-lg"
                      >
                        <div className="flex items-center gap-2">
                          <AlertTriangle className="w-4 h-4 text-red-500 flex-shrink-0" />
                          <div className="flex-1 min-w-0">
                            <p className="text-xs font-medium text-foreground truncate">{task.summary}</p>
                            <p className="text-[10px] text-red-500">{formatTimeAgo(task.researched_at)}</p>
                          </div>
                        </div>
                        <div className="flex gap-2 mt-2">
                          <button
                            onClick={() => resetTask(task.id, { resetConfidence: true })}
                            disabled={resettingTask === task.id}
                            className="flex-1 flex items-center justify-center gap-1 px-2 py-1.5 bg-amber-100 hover:bg-amber-200 text-amber-700 rounded text-[10px] font-medium transition-colors disabled:opacity-50"
                          >
                            <RotateCcw className={cn("w-3 h-3", resettingTask === task.id && "animate-spin")} />
                            Retry
                          </button>
                          <button
                            onClick={() => resetTask(task.id, { resetAttempts: true, resetConfidence: true })}
                            disabled={resettingTask === task.id}
                            className="flex-1 flex items-center justify-center gap-1 px-2 py-1.5 bg-red-100 hover:bg-red-200 text-red-700 rounded text-[10px] font-medium transition-colors disabled:opacity-50"
                          >
                            <RefreshCw className={cn("w-3 h-3", resettingTask === task.id && "animate-spin")} />
                            Fresh Start
                          </button>
                        </div>
                      </div>
                    ))
                  ) : (
                    <div className="text-center py-4 text-muted-foreground">
                      <AlertTriangle className="w-8 h-8 mx-auto mb-2 text-gray-300" />
                      <p className="text-xs">Failed task details not available yet</p>
                    </div>
                  )}
                </div>
              </div>
            )}

            {/* View Mode: Overview (default) */}
            {viewMode === 'overview' && (
              <>
            {/* Currently Executing */}
            {status.currently_executing && (
              <div className="px-4 pb-3">
                <div className="bg-blue-50 dark:bg-blue-950/30 border border-blue-200 dark:border-blue-800 rounded-lg p-3">
                  <div className="flex items-center gap-2 mb-2">
                    <div className="w-2 h-2 bg-blue-500 rounded-full animate-pulse" />
                    <span className="text-xs font-medium text-blue-700 dark:text-blue-400 uppercase">
                      Currently Researching
                    </span>
                  </div>
                  <div className="flex items-start justify-between">
                    <div className="flex-1 min-w-0">
                      <p className="text-sm font-medium text-foreground truncate">
                        {status.currently_executing.summary}
                      </p>
                      <div className="flex items-center gap-2 mt-1">
                        <span className={cn(
                          "flex items-center gap-1 px-2 py-0.5 rounded text-xs font-medium",
                          status.currently_executing.execution_mode === 'browser'
                            ? "bg-violet-100 text-violet-700"
                            : "bg-slate-100 text-slate-600"
                        )}>
                          {status.currently_executing.execution_mode === 'browser' ? (
                            <Globe className="w-3 h-3" />
                          ) : (
                            <Cpu className="w-3 h-3" />
                          )}
                          {status.currently_executing.execution_mode === 'browser' ? 'Browser' : 'API'}
                        </span>
                        <span className="text-xs text-muted-foreground">
                          Started {formatTimeAgo(status.currently_executing.leased_at)}
                        </span>
                        <span className="text-xs text-muted-foreground">
                          Conf: {(status.currently_executing.confidence_score * 100).toFixed(0)}%
                        </span>
                      </div>
                    </div>
                    {status.currently_executing.execution_mode === 'browser' && (
                      <button
                        onClick={() => {
                          // Convert currently_executing to Task format
                          const taskToWatch: Task = {
                            id: status.currently_executing!.id,
                            type: status.currently_executing!.task_type as Task['type'],
                            summary: status.currently_executing!.summary,
                            confidence: status.currently_executing!.confidence_score,
                            status: 'leased',
                            createdAt: status.currently_executing!.leased_at,
                            executionMode: status.currently_executing!.execution_mode as Task['executionMode'],
                            isExecuting: true,
                          };
                          setWatchingTask(taskToWatch);
                        }}
                        className="flex items-center gap-1 px-2 py-1 bg-green-100 hover:bg-green-200 text-green-700 rounded-lg text-xs font-medium transition-colors"
                      >
                        <Play className="w-3 h-3 fill-current" />
                        <span>Watch</span>
                      </button>
                    )}
                  </div>
                </div>
              </div>
            )}

            {/* Queued Tasks */}
            {status.queued_tasks.length > 0 && (
              <div className="px-4 pb-3">
                <div className="flex items-center justify-between mb-2">
                  <div className="text-xs font-medium text-muted-foreground uppercase flex items-center gap-1">
                    <Clock className="w-3 h-3" />
                    Research Queue
                  </div>
                  <span className="text-xs text-muted-foreground">{status.tasks_queued} total</span>
                </div>
                <div className="space-y-1">
                  {status.queued_tasks.map((task, index) => (
                    <div
                      key={task.id}
                      className="flex items-center gap-2 p-2 bg-secondary/30 rounded-lg"
                    >
                      <div className="flex items-center justify-center w-5 h-5 bg-yellow-100 text-yellow-600 rounded text-xs font-medium">
                        {index + 1}
                      </div>
                      <div className="flex-1 min-w-0">
                        <p className="text-xs font-medium text-foreground truncate">
                          {task.summary}
                        </p>
                      </div>
                      <span className="text-xs text-yellow-600 font-medium">
                        {(task.confidence_score * 100).toFixed(0)}%
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Recent Research */}
            {status.recent_research.length > 0 && (
              <div className="px-4 pb-4">
                <div className="text-xs font-medium text-muted-foreground uppercase mb-2 flex items-center gap-1">
                  <Search className="w-3 h-3" />
                  Recently Researched
                </div>
                <div className="space-y-1">
                  {status.recent_research.slice(0, 3).map((task) => (
                    <div
                      key={task.id}
                      className="flex items-center gap-2 p-2 bg-secondary/20 rounded-lg"
                    >
                      <Zap className="w-4 h-4 text-green-500 flex-shrink-0" />
                      <div className="flex-1 min-w-0">
                        <p className="text-xs font-medium text-foreground truncate">
                          {task.summary}
                        </p>
                      </div>
                      <div className="flex items-center gap-1">
                        <span className="text-xs text-green-600 font-medium">
                          {(task.confidence_score * 100).toFixed(0)}%
                        </span>
                        <ChevronRight className="w-3 h-3 text-muted-foreground" />
                        <span className={cn(
                          "text-[10px] px-1.5 py-0.5 rounded font-medium",
                          task.status === 'pending' ? "bg-yellow-100 text-yellow-700" :
                          task.status === 'approved' ? "bg-green-100 text-green-700" :
                          "bg-gray-100 text-gray-600"
                        )}>
                          {task.status === 'pending' ? 'For Review' : task.status}
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Empty State */}
            {!status.currently_executing && status.queued_tasks.length === 0 && (
              <div className="px-4 pb-4 text-center text-muted-foreground">
                <div className="w-12 h-12 mx-auto mb-2 rounded-full bg-gray-100 flex items-center justify-center">
                  <Search className="w-6 h-6 text-gray-400" />
                </div>
                <p className="text-sm font-medium">No tasks in research queue</p>
                <p className="text-xs mt-1">Low confidence tasks will appear here</p>
              </div>
            )}
              </>
            )}
          </div>
        ) : null}

        {/* Footer */}
        <div className="px-4 py-2 border-t border-border bg-secondary/20 text-center">
          <span className="text-[10px] text-muted-foreground">
            Research improves confidence | Human review required for approval
          </span>
        </div>
      </div>

      {/* Live Session Modal - renders above popover with z-60 */}
      {watchingTask && (
        <LiveSessionModal
          isOpen={!!watchingTask}
          onClose={() => setWatchingTask(null)}
          task={watchingTask}
        />
      )}
    </>
  );
}

// Export the Live button component for use in header
export function LiveButton({ onClick, isActive }: { onClick: () => void; isActive: boolean }) {
  const { session } = useAuth();
  const { activeProfile } = useBusiness();
  const [hasActivity, setHasActivity] = useState(false);

  useEffect(() => {
    if (!session?.access_token || !activeProfile?.id) return;

    const checkActivity = async () => {
      try {
        const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';
        const response = await fetch(
          `${API_URL}/api/v1/worker/status?business_profile_id=${activeProfile.id}`,
          {
            headers: {
              'Authorization': `Bearer ${session.access_token}`,
              'Content-Type': 'application/json',
            },
          }
        );
        if (response.ok) {
          const data = await response.json();
          setHasActivity(data.tasks_executing > 0 || data.tasks_queued > 0);
        }
      } catch (e) {
        // Ignore errors
      }
    };

    checkActivity();
    const interval = setInterval(checkActivity, 10000);
    return () => clearInterval(interval);
  }, [session?.access_token, activeProfile?.id]);

  return (
    <button
      onClick={onClick}
      className={cn(
        "flex items-center gap-2 px-3 py-1.5 rounded-lg text-sm font-medium transition-all",
        isActive
          ? "bg-green-500 text-white"
          : hasActivity
            ? "bg-green-100 text-green-700 hover:bg-green-200"
            : "bg-secondary text-muted-foreground hover:bg-secondary/80"
      )}
    >
      <div className={cn(
        "w-2 h-2 rounded-full",
        hasActivity ? "bg-green-500 animate-pulse" : "bg-gray-400"
      )} />
      Live
    </button>
  );
}

// Legacy panel export for backwards compatibility
export function WorkerStatusPanel() {
  return null; // No longer used inline, use popover instead
}
