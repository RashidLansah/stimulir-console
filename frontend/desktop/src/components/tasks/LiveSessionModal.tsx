import { useState, useEffect } from 'react';
import { createPortal } from 'react-dom';
import { motion, AnimatePresence } from 'framer-motion';
import {
  X,
  Maximize2,
  Minimize2,
  RefreshCw,
  Clock,
  Globe,
  Cpu,
  CheckCircle,
  AlertCircle,
  Loader2,
  Play,
  Search,
  MousePointer,
  Type,
  ExternalLink,
  Zap,
  Monitor
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { Task } from './TaskCard';
import { useAuth } from '@/lib/auth/auth-context';

interface ExecutionDetail {
  task_id: string;
  task_type: string;
  summary: string;
  status: string;
  execution_mode: string | null;
  confidence_score: number;
  is_executing: boolean;
  leased_at: string | null;
  leased_by: string | null;
  attempt_count: number;
  timeline: Array<{
    type: string;
    timestamp?: string;
    description: string;
    url?: string;
    element?: string;
    result?: string;
    worker_id?: string;
  }>;
  last_research_at: string | null;
  vnc_url: string | null;
}

interface LiveSessionModalProps {
  isOpen: boolean;
  onClose: () => void;
  task: Task;
}


export function LiveSessionModal({ isOpen, onClose, task }: LiveSessionModalProps) {
  const { session } = useAuth();
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [executionDetail, setExecutionDetail] = useState<ExecutionDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [elapsedTime, setElapsedTime] = useState(0);
  const [showVnc, setShowVnc] = useState(false);

  // Fetch execution details
  const fetchExecutionDetail = async () => {
    if (!session?.access_token || !task?.id) return;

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

      if (!response.ok) {
        throw new Error('Failed to fetch execution details');
      }

      const data = await response.json();
      setExecutionDetail(data);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unknown error');
    } finally {
      setLoading(false);
    }
  };

  // Initial fetch and polling when executing
  useEffect(() => {
    if (!isOpen) {
      setElapsedTime(0);
      setExecutionDetail(null);
      setLoading(true);
      setShowVnc(false);
      return;
    }

    fetchExecutionDetail();

    // Poll every 2 seconds while executing
    const interval = setInterval(() => {
      fetchExecutionDetail();
      setElapsedTime(prev => prev + 2);
    }, 2000);

    return () => clearInterval(interval);
  }, [isOpen, task?.id, session?.access_token]);

  // Auto-show browser when VNC is available and task is executing
  useEffect(() => {
    if (executionDetail?.vnc_url && executionDetail?.is_executing && !showVnc) {
      setShowVnc(true);
    }
  }, [executionDetail?.vnc_url, executionDetail?.is_executing]);

  // Handle Escape key to close modal
  useEffect(() => {
    if (!isOpen) return;

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, onClose]);

  // Format elapsed time
  const formatTime = (seconds: number) => {
    const mins = Math.floor(seconds / 60);
    const secs = seconds % 60;
    return `${mins}:${secs.toString().padStart(2, '0')}`;
  };

  // Format timestamp
  const formatTimestamp = (timestamp: string | undefined) => {
    if (!timestamp) return '';
    const date = new Date(timestamp);
    return date.toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  };

  // Get icon for timeline event
  const getEventIcon = (type: string) => {
    switch (type) {
      case 'start':
        return <Play className="w-3.5 h-3.5 text-green-500" />;
      case 'navigate':
        return <ExternalLink className="w-3.5 h-3.5 text-blue-500" />;
      case 'click':
        return <MousePointer className="w-3.5 h-3.5 text-violet-500" />;
      case 'type':
        return <Type className="w-3.5 h-3.5 text-orange-500" />;
      case 'extraction':
        return <Search className="w-3.5 h-3.5 text-cyan-500" />;
      case 'complete':
        return <CheckCircle className="w-3.5 h-3.5 text-green-500" />;
      case 'error':
        return <AlertCircle className="w-3.5 h-3.5 text-red-500" />;
      default:
        return <Zap className="w-3.5 h-3.5 text-yellow-500" />;
    }
  };

  // Toggle fullscreen
  const toggleFullscreen = () => setIsFullscreen(!isFullscreen);

  const isExecuting = executionDetail?.is_executing ?? false;
  const hasVnc = !!executionDetail?.vnc_url;

  // Use portal to render modal at document.body level, escaping any stacking context
  const modalContent = (
    <AnimatePresence>
      {isOpen && (
        <div 
          className="fixed inset-0 z-[9999]" 
          style={{ isolation: 'isolate' }}
          onClick={onClose}
        >
          {/* Backdrop */}
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="absolute inset-0 bg-black/80 backdrop-blur-md"
          />

          {/* Modal */}
          <motion.div
            initial={{ opacity: 0, scale: 0.95, y: 20 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.95, y: 20 }}
            className={cn(
              "absolute inset-0 flex items-center justify-center",
              isFullscreen ? "p-0" : "p-4"
            )}
          >
            <div 
              onClick={(e) => e.stopPropagation()}
              className={cn(
                "bg-card rounded-2xl shadow-2xl border border-border overflow-hidden flex flex-col",
                isFullscreen ? "w-full h-full rounded-none" : "w-full max-w-4xl h-[80vh]"
              )}>
              {/* Header - isolated stacking context above iframe */}
              <div 
                className="px-4 py-3 border-b border-border flex items-center justify-between bg-secondary/30 shrink-0"
                style={{ position: 'relative', zIndex: 9999, isolation: 'isolate' }}
              >
                <div className="flex items-center gap-3">
                  {/* Live/Status indicator */}
                  <div className="flex items-center gap-2">
                    {isExecuting ? (
                      <>
                        <div className="relative">
                          <div className="w-3 h-3 bg-red-500 rounded-full animate-pulse" />
                          <div className="absolute inset-0 w-3 h-3 bg-red-500 rounded-full animate-ping opacity-75" />
                        </div>
                        <span className="text-sm font-semibold text-red-500 uppercase tracking-wider">Live</span>
                      </>
                    ) : (
                      <>
                        <div className="w-3 h-3 bg-gray-400 rounded-full" />
                        <span className="text-sm font-semibold text-gray-500 uppercase tracking-wider">Replay</span>
                      </>
                    )}
                  </div>

                  <div className="w-px h-5 bg-border" />

                  {/* Execution mode */}
                  <div className={cn(
                    "flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-medium",
                    executionDetail?.execution_mode === 'browser'
                      ? "bg-violet-100 text-violet-700"
                      : "bg-slate-100 text-slate-600"
                  )}>
                    {executionDetail?.execution_mode === 'browser' ? (
                      <Globe className="w-3.5 h-3.5" />
                    ) : (
                      <Cpu className="w-3.5 h-3.5" />
                    )}
                    {executionDetail?.execution_mode === 'browser' ? 'Browser' : 'API'} Research
                  </div>

                  {/* Elapsed time */}
                  {isExecuting && (
                    <div className="flex items-center gap-1.5 px-2.5 py-1 bg-secondary rounded-lg">
                      <Clock className="w-3.5 h-3.5 text-muted-foreground" />
                      <span className="text-xs font-mono text-muted-foreground">{formatTime(elapsedTime)}</span>
                    </div>
                  )}

                  {/* Attempt count */}
                  <span className="text-xs text-muted-foreground">
                    Attempt #{executionDetail?.attempt_count || 1}
                  </span>
                </div>

                <div className="flex items-center gap-2">
                  {/* Toggle VNC view */}
                  {hasVnc && (
                    <button
                      onClick={(e) => { e.stopPropagation(); setShowVnc(!showVnc); }}
                      type="button"
                      className={cn(
                        "flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium transition-colors cursor-pointer",
                        showVnc ? "bg-green-100 text-green-700" : "bg-secondary text-muted-foreground hover:text-foreground"
                      )}
                    >
                      <Monitor className="w-3.5 h-3.5" />
                      {showVnc ? 'Show Timeline' : 'Show Browser'}
                    </button>
                  )}

                  {/* Refresh button */}
                  <button
                    onClick={(e) => { e.stopPropagation(); fetchExecutionDetail(); }}
                    type="button"
                    className="p-2 hover:bg-secondary rounded-lg transition-colors cursor-pointer"
                    title="Refresh"
                  >
                    <RefreshCw className={cn("w-4 h-4 text-muted-foreground", loading && "animate-spin")} />
                  </button>

                  {/* Fullscreen toggle */}
                  <button
                    onClick={(e) => { e.stopPropagation(); toggleFullscreen(); }}
                    type="button"
                    className="p-2 hover:bg-secondary rounded-lg transition-colors cursor-pointer"
                  >
                    {isFullscreen ? (
                      <Minimize2 className="w-4 h-4 text-muted-foreground" />
                    ) : (
                      <Maximize2 className="w-4 h-4 text-muted-foreground" />
                    )}
                  </button>

                  {/* Close button */}
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      e.preventDefault();
                      onClose();
                    }}
                    className="p-2 hover:bg-secondary hover:bg-red-100 rounded-lg transition-colors cursor-pointer"
                    type="button"
                  >
                    <X className="w-4 h-4 text-muted-foreground hover:text-red-600" />
                  </button>
                </div>
              </div>

              {/* Task Summary Bar */}
              <div className="px-4 py-2 bg-secondary/20 border-b border-border shrink-0" style={{ position: 'relative', zIndex: 9999 }}>
                <div className="flex items-center gap-3">
                  <span className="text-xs text-muted-foreground uppercase tracking-wider">Task:</span>
                  <span className="text-sm font-medium text-foreground truncate flex-1">
                    {executionDetail?.summary || task.summary}
                  </span>
                  <div className="flex items-center gap-2">
                    <span className={cn(
                      "text-xs px-2 py-0.5 rounded font-medium",
                      (executionDetail?.confidence_score || 0) >= 0.7
                        ? "bg-green-100 text-green-700"
                        : (executionDetail?.confidence_score || 0) >= 0.5
                          ? "bg-yellow-100 text-yellow-700"
                          : "bg-red-100 text-red-700"
                    )}>
                      {((executionDetail?.confidence_score || task.confidence || 0) * 100).toFixed(0)}% conf
                    </span>
                  </div>
                </div>
              </div>

              {/* Main Content */}
              <div className="flex-1 overflow-hidden flex">
                {loading && !executionDetail ? (
                  <div className="flex-1 flex items-center justify-center">
                    <div className="text-center">
                      <Loader2 className="w-8 h-8 animate-spin text-primary mx-auto mb-3" />
                      <p className="text-sm text-muted-foreground">Loading execution details...</p>
                    </div>
                  </div>
                ) : error ? (
                  <div className="flex-1 flex items-center justify-center">
                    <div className="text-center">
                      <AlertCircle className="w-8 h-8 text-red-500 mx-auto mb-3" />
                      <p className="text-sm text-red-400 mb-4">{error}</p>
                      <button
                        onClick={fetchExecutionDetail}
                        className="px-4 py-2 bg-primary hover:bg-primary/90 text-primary-foreground rounded-lg text-sm font-medium"
                      >
                        Retry
                      </button>
                    </div>
                  </div>
                ) : showVnc && hasVnc ? (
                  /* noVNC View - iframe in lower stacking context */
                  <div className="flex-1 bg-black relative overflow-hidden" style={{ zIndex: 1 }}>
                    <iframe
                      src={executionDetail?.vnc_url || ''}
                      className="w-full h-full border-0"
                      allow="fullscreen"
                      title="Live Browser Session"
                    />
                  </div>
                ) : (
                  /* Timeline View */
                  <div className="flex-1 overflow-y-auto p-4">
                    {executionDetail?.timeline && executionDetail.timeline.length > 0 ? (
                      <div className="space-y-3 max-w-2xl mx-auto">
                        {executionDetail.timeline.map((event, index) => (
                          <div
                            key={index}
                            className={cn(
                              "flex gap-3 p-3 rounded-lg border transition-all",
                              event.type === 'complete'
                                ? "bg-green-50 border-green-200 dark:bg-green-950/30 dark:border-green-800"
                                : event.type === 'error'
                                  ? "bg-red-50 border-red-200 dark:bg-red-950/30 dark:border-red-800"
                                  : event.type === 'start'
                                    ? "bg-blue-50 border-blue-200 dark:bg-blue-950/30 dark:border-blue-800"
                                    : "bg-secondary/30 border-border"
                            )}
                          >
                            <div className="flex-shrink-0 w-7 h-7 rounded-full bg-card border border-border flex items-center justify-center">
                              {getEventIcon(event.type)}
                            </div>
                            <div className="flex-1 min-w-0">
                              <p className="text-sm font-medium text-foreground">
                                {event.description}
                              </p>
                              {event.url && (
                                <p className="text-xs text-blue-500 truncate mt-1">
                                  {event.url}
                                </p>
                              )}
                              {event.element && (
                                <p className="text-xs text-muted-foreground font-mono mt-1">
                                  {event.element}
                                </p>
                              )}
                            </div>
                            {event.timestamp && (
                              <span className="text-[10px] text-muted-foreground font-mono flex-shrink-0">
                                {formatTimestamp(event.timestamp)}
                              </span>
                            )}
                          </div>
                        ))}

                        {/* Executing indicator at bottom */}
                        {isExecuting && (
                          <div className="flex gap-3 p-3 rounded-lg border border-dashed border-blue-300 bg-blue-50/50 dark:bg-blue-950/20">
                            <div className="flex-shrink-0 w-7 h-7 rounded-full bg-blue-100 flex items-center justify-center">
                              <Loader2 className="w-3.5 h-3.5 text-blue-500 animate-spin" />
                            </div>
                            <div className="flex-1">
                              <p className="text-sm font-medium text-blue-700 dark:text-blue-400">
                                Research in progress...
                              </p>
                              <p className="text-xs text-blue-600/70 dark:text-blue-400/70 mt-0.5">
                                Gathering context to improve categorization confidence
                              </p>
                            </div>
                          </div>
                        )}
                      </div>
                    ) : (
                      <div className="flex-1 flex items-center justify-center h-full">
                        <div className="text-center">
                          <Search className="w-12 h-12 text-gray-300 mx-auto mb-3" />
                          <p className="text-sm font-medium text-foreground">No research activity yet</p>
                          <p className="text-xs text-muted-foreground mt-1">
                            {isExecuting
                              ? "Research is starting..."
                              : "This task hasn't been researched yet"}
                          </p>
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Footer */}
              <div className="px-4 py-2 border-t border-border bg-secondary/30 flex items-center justify-between shrink-0" style={{ position: 'relative', zIndex: 9999 }}>
                <div className="flex items-center gap-4 text-xs text-muted-foreground">
                  <span>Status: {executionDetail?.status || task.status}</span>
                  {executionDetail?.last_research_at && (
                    <>
                      <span>•</span>
                      <span>Last researched: {formatTimestamp(executionDetail.last_research_at)}</span>
                    </>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <span className="text-xs text-muted-foreground">
                    {isExecuting ? 'Watching research in real-time' : 'Viewing research history'}
                  </span>
                </div>
              </div>
            </div>
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );

  // Render via portal to escape any stacking context from parent components
  return createPortal(modalContent, document.body);
}
