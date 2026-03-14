import { useState, useEffect, useRef } from 'react';
import { createPortal } from 'react-dom';
import { motion, AnimatePresence } from 'framer-motion';
import {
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
  RefreshCw,
  Zap,
  Monitor,
  Terminal,
  LayoutGrid,
  SplitSquareHorizontal,
  X
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { Task } from './TaskCard';
import { useAuth } from '@/lib/auth/auth-context';
import { ManagedAuthPopover } from './ManagedAuthPopover';
import { BookkeeperFlowDiagram } from './BookkeeperFlowDiagram';
import { ExecutionTimeline } from './ExecutionTimeline';
import { ResearchTimeline } from './ResearchTimeline';
import { ScreenshotViewer } from './ScreenshotViewer';
import {
  completeBrowserContextTakeover,
  pushBrowserContextCookiesDirect,
  startBrowserContextTakeover,
} from '@/lib/api/browser-context';

type ManagedAuthProvider = 'xero' | 'google' | 'unknown';

function normalizeManagedAuthProvider(value: unknown): ManagedAuthProvider {
  const normalized = String(value || '').trim().toLowerCase();
  if (normalized === 'xero' || normalized === 'google') return normalized;
  return 'unknown';
}

function inferManagedAuthProvider(params: {
  explicitProvider?: unknown;
  authProbeFinalUrl?: unknown;
  blockedReason?: unknown;
  taskType?: unknown;
}): ManagedAuthProvider {
  const explicit = normalizeManagedAuthProvider(params.explicitProvider);
  if (explicit !== 'unknown') return explicit;

  const probeUrl = String(params.authProbeFinalUrl || '').trim().toLowerCase();
  if (
    probeUrl.includes('accounts.google.com') ||
    probeUrl.includes('mail.google.com') ||
    probeUrl.includes('calendar.google.com') ||
    probeUrl.includes('myaccount.google.com') ||
    probeUrl.includes('youtube.com/accounts/setsid') ||
    probeUrl.includes('youtube.com/accounts/setosid') ||
    probeUrl.includes('youtube.com/accounts/checkcookie')
  ) {
    return 'google';
  }
  if (probeUrl.includes('xero.com')) {
    return 'xero';
  }

  const blockedReason = String(params.blockedReason || '').trim().toLowerCase();
  if (blockedReason.includes('gmail') || blockedReason.includes('google')) return 'google';
  if (blockedReason.includes('xero')) return 'xero';

  const taskType = String(params.taskType || '').trim().toLowerCase();
  if (taskType === 'bank_transaction') return 'google';
  if (taskType === 'bookkeeping' || taskType === 'reconciliation') return 'xero';

  return 'unknown';
}

function providerDisplayName(provider: ManagedAuthProvider): string {
  if (provider === 'google') return 'Google';
  if (provider === 'xero') return 'Xero';
  return 'Session';
}

function canUseDesktopLocalManagedAuth(provider: ManagedAuthProvider): provider is 'xero' | 'google' {
  if (provider === 'unknown') return false;
  return Boolean(
    window.electron?.managedAuth?.openLocalSession &&
      window.electron?.managedAuth?.snapshotLocalSession
  );
}

type ManagedAuthDesktopEvent = {
  type?: 'window_opened' | 'navigation' | 'window_closed';
  provider?: 'xero' | 'google';
  status?: 'authenticated' | 'navigated';
  currentUrl?: string;
  at?: string;
};

type ManagedAuthLocalStatus = {
  provider: 'xero' | 'google';
  windowOpen: boolean;
  status: 'authenticated' | 'navigated' | 'unknown';
  currentUrl?: string | null;
};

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
    screenshot_url?: string;
  }>;
  browserExecution?: {
    attempts: Array<{
      attempt_number: number;
      research_confidence?: number;
      attempt_confidence?: number;
      attempt_confidence_source?: 'agent_output' | 'aggregated' | string;
      history: Array<{
        type: string;
        description: string;
        step_number: number;
        screenshot_url?: string;
        url?: string;
        is_done?: boolean;
        error?: string;
        extracted_content?: string;
      }>;
    }>;
  };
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
  last_research_at: string | null;
  vnc_url: string | null;
  graduation_confidence?: number | null;
  graduation_threshold?: number | null;
  graduation_reason?: string | null;
  timeline_state?: 'waiting_for_first_step' | 'has_attempt_data' | 'completed' | string;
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
  managed_auth_provider?: 'xero' | 'google' | 'unknown' | string;
  browser_context_request_id?: string | null;
  bookkeeper_evidence?: Record<string, unknown> | null;
  completion_gate?: 'browser_verification' | 'json' | 'evidence' | 'none';
  completion_gate_reason?: string | null;
}

interface LiveSessionModalProps {
  isOpen: boolean;
  onClose: () => void;
  task: Task;
}


export function LiveSessionModal({ isOpen, onClose, task }: LiveSessionModalProps) {
  const { session } = useAuth();
  const [executionDetail, setExecutionDetail] = useState<ExecutionDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [elapsedTime, setElapsedTime] = useState(0);
  const [showVnc, setShowVnc] = useState(false);
  const [viewMode, setViewMode] = useState<'timeline' | 'split' | 'screenshots'>('timeline');
  const [selectedAttempt, setSelectedAttempt] = useState(1);
  const [selectedStep, setSelectedStep] = useState(0);
  const [takeoverLoading, setTakeoverLoading] = useState(false);
  const [takeoverStarted, setTakeoverStarted] = useState(false);
  const [takeoverMessage, setTakeoverMessage] = useState<string | null>(null);
  const [managedAuthOpen, setManagedAuthOpen] = useState(false);
  const [managedAuthUrl, setManagedAuthUrl] = useState<string | null>(null);
  const [managedAuthLocalStatus, setManagedAuthLocalStatus] = useState<ManagedAuthLocalStatus | null>(null);
  const autoResumeInFlightRef = useRef(false);
  const resolvedTaskType = executionDetail?.task_type || task.type;
  const isBookkeeperTask = resolvedTaskType === 'bookkeeping' || resolvedTaskType === 'reconciliation';
  const isTimelineTask = isBookkeeperTask || resolvedTaskType === 'bank_transaction';

  const handleClose = () => {
    setManagedAuthOpen(false);
    onClose();
  };

  // Fetch execution details
  const fetchExecutionDetail = async (): Promise<ExecutionDetail | null> => {
    if (!session?.access_token || !task?.id) return null;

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
      return data;
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unknown error');
    } finally {
      setLoading(false);
    }
    return null;
  };

  // Initial fetch and polling when executing
  useEffect(() => {
    if (!isOpen) {
      setElapsedTime(0);
      setExecutionDetail(null);
      setLoading(true);
      setShowVnc(false);
      setViewMode('timeline');
      setSelectedAttempt(1);
      setSelectedStep(0);
      setTakeoverLoading(false);
      setTakeoverStarted(false);
      autoResumeInFlightRef.current = false;
      setManagedAuthOpen(false);
      setManagedAuthUrl(null);
      setManagedAuthLocalStatus(null);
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

  // Auto-show browser only for non-timeline tasks.
  useEffect(() => {
    if (isTimelineTask) {
      if (showVnc) {
        setShowVnc(false);
      }
      return;
    }
    if (executionDetail?.vnc_url && executionDetail?.is_executing && !showVnc) {
      setShowVnc(true);
    }
  }, [executionDetail?.vnc_url, executionDetail?.is_executing, isTimelineTask, showVnc]);

  // Handle Escape key to close modal
  useEffect(() => {
    if (!isOpen) return;

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        handleClose();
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
        return <ExternalLink className="w-3.5 h-3.5 text-primary" />;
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
  const isExecuting = executionDetail?.is_executing ?? false;
  const hasVnc = !!executionDetail?.vnc_url;
  const hasExecutionTimeline = !!(executionDetail?.execution_timeline && executionDetail.execution_timeline.length > 0);
  const hasScreenshots = !!(executionDetail?.browserExecution?.attempts?.some(attempt =>
    attempt.history?.some(step => step.screenshot_url)
  ));
  const hasBrowserExecution = !!executionDetail?.browserExecution?.attempts?.length;
  const browserAttempts = executionDetail?.browserExecution?.attempts || [];
  const shouldShowViewModes = isTimelineTask || hasBrowserExecution;
  const canUseBrowserViews = hasScreenshots;
  const currentAttempt = browserAttempts.find(a => a.attempt_number === selectedAttempt);
  const totalSteps = currentAttempt?.history?.length || 0;
  const waitingForFirstStep = executionDetail?.timeline_state === 'waiting_for_first_step';
  const customerFlowSteps = executionDetail?.customer_flow_steps || [];
  const authState = executionDetail?.auth_state || 'unknown';
  const reauthRequired = !!executionDetail?.reauth_handoff_required;
  const authProfileState = executionDetail?.auth_profile_state || 'unknown';
  const authPolicy = executionDetail?.auth_policy || 'session_only';
  const managedAuthProvider = inferManagedAuthProvider({
    explicitProvider: executionDetail?.managed_auth_provider,
    authProbeFinalUrl: executionDetail?.auth_probe_final_url,
    blockedReason: executionDetail?.blocked_reason,
    taskType: executionDetail?.task_type || task?.type,
  });
  const managedAuthProviderName = providerDisplayName(managedAuthProvider);
  const useDesktopLocalManagedAuth = canUseDesktopLocalManagedAuth(managedAuthProvider);
  // Even if the request id is temporarily missing, allow the CTA so we can refetch and resolve it.
  const canTakeover = reauthRequired || !!executionDetail?.browser_context_request_id;

  const refreshManagedAuthLocalStatus = async () => {
    if (!useDesktopLocalManagedAuth) return;
    const statusResult = await window.electron?.managedAuth?.getLocalSessionStatus?.({
      provider: managedAuthProvider,
    });
    if (!statusResult?.success) {
      throw new Error(statusResult?.error || 'Unable to refresh managed auth status.');
    }
    setManagedAuthLocalStatus({
      provider: managedAuthProvider,
      windowOpen: Boolean(statusResult.windowOpen),
      status: (statusResult.status || 'unknown') as ManagedAuthLocalStatus['status'],
      currentUrl: statusResult.currentUrl || null,
    });
    if (statusResult.status === 'authenticated' && takeoverStarted && !takeoverLoading && !autoResumeInFlightRef.current) {
      autoResumeInFlightRef.current = true;
      setTakeoverMessage('Login detected. Capturing session and resuming automation…');
      void runTakeoverAction('complete');
    }
    return statusResult;
  };

  const focusConsoleWindow = async () => {
    try {
      await window.electron?.focusMainWindow?.();
    } catch (_error) {
      // Best effort only.
    }
  };

  const bringManagedAuthWindowToFront = async () => {
    if (!useDesktopLocalManagedAuth) return;
    const statusResult = await window.electron?.managedAuth?.getLocalSessionStatus?.({
      provider: managedAuthProvider,
    });
    if (statusResult?.success && statusResult.windowOpen) {
      const focusResult = await window.electron?.managedAuth?.focusLocalSession?.({
        provider: managedAuthProvider,
      });
      if (!focusResult?.success) {
        throw new Error(focusResult?.error || 'Unable to open managed auth window.');
      }
    } else {
      const reopenResult = await window.electron?.managedAuth?.openLocalSession?.({
        provider: managedAuthProvider,
        forceReload: false,
        navigate: true,
        resetSession: false,
      });
      if (!reopenResult?.success) {
        throw new Error(reopenResult?.error || 'Unable to reopen managed auth window.');
      }
      setManagedAuthLocalStatus({
        provider: managedAuthProvider,
        windowOpen: true,
        status: 'navigated',
        currentUrl: reopenResult.currentUrl || reopenResult.targetUrl || null,
      });
      setTakeoverMessage(`Desktop ${managedAuthProviderName} window reopened. Complete login there, then snapshot and resume.`);
    }
    await refreshManagedAuthLocalStatus();
  };

  const runTakeoverAction = async (action: 'start' | 'complete') => {
    const current = executionDetail?.browser_context_request_id ? executionDetail : await fetchExecutionDetail();
    const requestId = current?.browser_context_request_id;
    if (!requestId) {
      setError('No takeover request id available yet. Please retry in a moment.');
      return;
    }
    setTakeoverLoading(true);
    setTakeoverMessage(action === 'start' ? 'Starting takeover…' : 'Resuming automation…');
    try {
      if (action === 'start') {
        autoResumeInFlightRef.current = false;
        const resp = await startBrowserContextTakeover(requestId);
        const viewerUrl: string | undefined =
          (resp as any)?.data?.viewer_url_desktop ||
          (resp as any)?.data?.viewer_url || (resp as any)?.data?.viewerUrl || (resp as any)?.data?.viewer_url;
        if (useDesktopLocalManagedAuth) {
          const localResult = await window.electron!.managedAuth!.openLocalSession({
            provider: managedAuthProvider,
            forceReload: true,
            navigate: true,
            resetSession: managedAuthProvider === 'xero',
          });
          if (!localResult?.success) {
            throw new Error(localResult?.error || 'Unable to open desktop managed auth window.');
          }
          setManagedAuthOpen(false);
          setManagedAuthUrl(null);
          setManagedAuthLocalStatus({
            provider: managedAuthProvider,
            windowOpen: true,
            status: 'navigated',
            currentUrl: localResult.currentUrl || localResult.targetUrl || null,
          });
          setTakeoverMessage(
            `Takeover started in desktop ${managedAuthProviderName}. Complete login there; we auto-run Snapshot + Resume on success.`
          );
        } else if (viewerUrl) {
          setManagedAuthUrl(viewerUrl);
          setManagedAuthOpen(true);
          setTakeoverMessage('Takeover started. Complete login in the embedded session, then press Resume Automation.');
        } else {
          setTakeoverMessage('Takeover started. Open the managed auth session, then press Resume Automation.');
        }
      } else {
        const metadata: Record<string, unknown> = {};
        if (canUseDesktopLocalManagedAuth(managedAuthProvider)) {
          const snapshotResult = await window.electron!.managedAuth!.snapshotLocalSession({
            provider: managedAuthProvider,
            closeWindow: false,
          });
          if (!snapshotResult?.success) {
            throw new Error(snapshotResult?.error || 'Unable to capture desktop managed auth session.');
          }
          const cookies = Array.isArray(snapshotResult.cookies) ? snapshotResult.cookies : [];
          if (cookies.length === 0) {
            throw new Error(
              `No ${managedAuthProviderName} cookies were captured from desktop session. Complete login and retry Resume Automation.`
            );
          }
          await pushBrowserContextCookiesDirect({
            cookies,
            domains: Array.isArray(snapshotResult.domains) ? snapshotResult.domains : [],
            provider: managedAuthProvider,
            user_agent: snapshotResult.userAgent,
          });
          metadata.context_refreshed = true;
          metadata.managed_auth_provider = managedAuthProvider;
          metadata.auth_handoff_source = 'desktop_local_session';
          metadata.desktop_local_snapshot_cookie_count = Number(snapshotResult.cookieCount || cookies.length);
          metadata.desktop_local_snapshot_at = new Date().toISOString();
          if (snapshotResult.currentUrl) {
            metadata.auth_probe_final_url = snapshotResult.currentUrl;
          }
        }
        await completeBrowserContextTakeover(requestId, metadata);
        if (canUseDesktopLocalManagedAuth(managedAuthProvider)) {
          void window.electron?.managedAuth?.closeLocalSession?.({ provider: managedAuthProvider });
          await focusConsoleWindow();
        }
        setTakeoverMessage('Resume requested. Automation will re-queue if fresh session is detected.');
        setManagedAuthOpen(false);
        setTakeoverStarted(false);
        autoResumeInFlightRef.current = false;
        setManagedAuthLocalStatus((prev) =>
          prev
            ? {
                ...prev,
                windowOpen: false,
              }
            : prev
        );
      }
      if (action === 'start') {
        setTakeoverStarted(true);
      }
      if (action === 'complete') {
        setTakeoverStarted(false);
      }
      await fetchExecutionDetail();
    } catch (err) {
      const responseDetail =
        err && typeof err === 'object'
          ? (err as any)?.response?.data?.detail || (err as any)?.response?.data?.message
          : null;
      setError(
        (responseDetail ? String(responseDetail) : null) ||
          (err instanceof Error ? err.message : `Takeover ${action} failed`)
      );
      setTakeoverMessage(null);
    } finally {
      setTakeoverLoading(false);
    }
  };

  useEffect(() => {
    if (!isOpen || !task?.id) return;
    if (!takeoverStarted || takeoverLoading) return;
    if (!useDesktopLocalManagedAuth) return;
    const subscribe = window.electron?.managedAuth?.onEvent;
    if (!subscribe) return;
    const unsubscribe = subscribe((event: ManagedAuthDesktopEvent) => {
      if (!event || typeof event !== 'object') return;
      if (event.provider !== managedAuthProvider) return;
      if (event.type === 'window_closed') {
        setManagedAuthLocalStatus((prev) =>
          prev
            ? { ...prev, windowOpen: false, status: prev.status || 'unknown' }
            : {
                provider: managedAuthProvider,
                windowOpen: false,
                status: 'unknown',
                currentUrl: null,
              }
        );
        return;
      }
      if (event.type === 'window_opened' || event.type === 'navigation') {
        setManagedAuthLocalStatus({
          provider: managedAuthProvider,
          windowOpen: true,
          status: event.status || 'navigated',
          currentUrl: event.currentUrl || null,
        });
      }
      if (event.type !== 'navigation') return;
      if (event.status !== 'authenticated') return;
      if (autoResumeInFlightRef.current) return;
      autoResumeInFlightRef.current = true;
      setTakeoverMessage('Login detected. Capturing session and resuming automation…');
      void runTakeoverAction('complete');
    });
    return () => {
      if (typeof unsubscribe === 'function') unsubscribe();
    };
  }, [isOpen, managedAuthProvider, takeoverLoading, takeoverStarted, task?.id, useDesktopLocalManagedAuth]);

  useEffect(() => {
    if (!isOpen || !task?.id) return;
    if (!takeoverStarted || takeoverLoading) return;
    if (!useDesktopLocalManagedAuth) return;
    let cancelled = false;

    const poll = async () => {
      if (cancelled) return;
      try {
        await refreshManagedAuthLocalStatus();
      } catch {
        // Best-effort poll; explicit actions and event stream still surface hard failures.
      }
    };

    void poll();
    const intervalId = window.setInterval(() => {
      void poll();
    }, 2500);

    return () => {
      cancelled = true;
      window.clearInterval(intervalId);
    };
  }, [isOpen, managedAuthProvider, task?.id, takeoverLoading, takeoverStarted, useDesktopLocalManagedAuth]);

  useEffect(() => {
    if (!canUseBrowserViews && viewMode !== 'timeline') {
      setViewMode('timeline');
    }
  }, [canUseBrowserViews, viewMode]);

  useEffect(() => {
    if (!isOpen) return;
    setTakeoverMessage(null);
  }, [isOpen, task?.id]);

  // Use portal to render modal at document.body level, escaping any stacking context
  const modalContent = (
    <AnimatePresence>
      {isOpen && (
        <div
          className="fixed inset-0 z-[9999]"
          style={{ isolation: 'isolate' }}
        >
          {/* Backdrop */}
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="absolute inset-0 bg-black/80 backdrop-blur-md"
            onPointerDown={handleClose}
            onClick={handleClose}
            data-testid="live-session-backdrop"
            aria-hidden="true"
          />

          {/* Modal */}
          <motion.div
            initial={{ opacity: 0, scale: 0.95, y: 20 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.95, y: 20 }}
            className="absolute inset-0 flex items-center justify-center p-4"
            onPointerDown={handleClose}
            onClick={handleClose}
          >
            <div
              onPointerDown={(e) => e.stopPropagation()}
              onClick={(e) => e.stopPropagation()}
              className="bg-card rounded-2xl shadow-2xl border border-border overflow-hidden flex flex-col w-full max-w-4xl h-[80vh]"
            >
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
                  {typeof executionDetail?.graduation_confidence === 'number' && (
                    <span className="text-xs text-muted-foreground">
                      Graduation score: {(executionDetail.graduation_confidence * 100).toFixed(0)}%
                    </span>
                  )}
                </div>

                <div className="flex items-center gap-2">
                  {/* View Mode Toggle - timeline tasks always show controls. */}
                  {shouldShowViewModes && (
                    <div className="flex items-center gap-0.5 px-1 py-0.5 bg-secondary rounded-lg pointer-events-auto">
                      <button
                        onClick={(e) => { e.stopPropagation(); setShowVnc(false); setViewMode('timeline'); }}
                        type="button"
                        className={cn(
                          "flex items-center gap-1 px-2 py-1 rounded text-xs font-medium transition-colors cursor-pointer",
                          viewMode === 'timeline'
                            ? "bg-primary/10 text-primary"
                            : "text-muted-foreground hover:text-foreground"
                        )}
                      >
                        <Zap className="w-3.5 h-3.5" />
                        Timeline
                      </button>
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          if (!canUseBrowserViews) return;
                          setShowVnc(false);
                          setViewMode('split');
                        }}
                        type="button"
                        disabled={!canUseBrowserViews}
                        title={canUseBrowserViews ? 'Split timeline and screenshots' : 'Available after first browser step screenshot.'}
                        className={cn(
                          "flex items-center gap-1 px-2 py-1 rounded text-xs font-medium transition-colors",
                          canUseBrowserViews ? "cursor-pointer" : "cursor-not-allowed opacity-50",
                          viewMode === 'split'
                            ? "bg-primary/10 text-primary"
                            : "text-muted-foreground hover:text-foreground"
                        )}
                      >
                        <SplitSquareHorizontal className="w-3.5 h-3.5" />
                        Split
                      </button>
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          if (!canUseBrowserViews) return;
                          setShowVnc(false);
                          setViewMode('screenshots');
                        }}
                        type="button"
                        disabled={!canUseBrowserViews}
                        title={canUseBrowserViews ? 'Screenshot grid' : 'Available after first browser step screenshot.'}
                        className={cn(
                          "flex items-center gap-1 px-2 py-1 rounded text-xs font-medium transition-colors",
                          canUseBrowserViews ? "cursor-pointer" : "cursor-not-allowed opacity-50",
                          viewMode === 'screenshots'
                            ? "bg-primary/10 text-primary"
                            : "text-muted-foreground hover:text-foreground"
                        )}
                      >
                        <LayoutGrid className="w-3.5 h-3.5" />
                        Grid
                      </button>
                    </div>
                  )}

                  {/* Toggle VNC view - only for non-timeline tasks with VNC */}
                  {hasVnc && !isTimelineTask && !hasBrowserExecution && (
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

                  {/* Bookkeeper execution type badge */}
                  {isBookkeeperTask && executionDetail?.executor_type && (
                    <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-medium bg-primary/10 text-primary">
                      <Terminal className="w-3.5 h-3.5" />
                      {executionDetail.executor_type === 'lightpanda' ? 'Lightpanda' : executionDetail.executor_type === 'chrome_headless' ? 'Chrome' : 'Browser'}
                    </div>
                  )}

                  {/* Escape hint */}
                  <div className="px-2 py-1 bg-secondary/50 rounded text-[10px] text-muted-foreground font-medium tracking-wide">
                    ESC to close
                  </div>
                  <button
                    type="button"
                    onPointerDown={(e) => {
                      e.stopPropagation();
                      handleClose();
                    }}
                    onClick={(e) => {
                      e.stopPropagation();
                      handleClose();
                    }}
                    className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-border bg-card text-muted-foreground transition-colors hover:text-foreground hover:bg-secondary"
                    aria-label="Close live session modal"
                    title="Close"
                  >
                    <X className="h-3.5 w-3.5" />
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
                    {executionDetail?.graduation_reason && (
                      <span className="text-[10px] px-2 py-0.5 rounded bg-secondary text-muted-foreground capitalize">
                        {executionDetail.graduation_reason.replace('_', ' ')}
                      </span>
                    )}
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
                ) : viewMode === 'split' && hasBrowserExecution ? (
                  /* Split View - Timeline + Screenshot */
                  <div className="flex-1 flex">
                    {/* Left: Timeline */}
                    <div className="w-72 border-r border-border shrink-0">
                      {/* Attempt Tabs */}
                      {browserAttempts.length > 1 && (
                        <div className="flex border-b border-border">
                          {browserAttempts.map((attempt) => (
                            <button
                              key={attempt.attempt_number}
                              onClick={() => {
                                setSelectedAttempt(attempt.attempt_number);
                                setSelectedStep(0);
                              }}
                              className={cn(
                                "flex-1 px-3 py-1.5 text-xs font-medium border-b-2 transition-colors",
                                selectedAttempt === attempt.attempt_number
                                  ? "border-primary text-primary"
                                  : "border-transparent text-muted-foreground hover:text-foreground"
                              )}
                            >
                              Attempt {attempt.attempt_number}
                              {typeof (attempt.attempt_confidence ?? attempt.research_confidence) === 'number' && (
                                <span className="ml-1 text-[10px]">
                                  Attempt score {(((attempt.attempt_confidence ?? attempt.research_confidence) || 0) * 100).toFixed(0)}%
                                </span>
                              )}
                            </button>
                          ))}
                        </div>
                      )}
                      <ResearchTimeline
                        attempts={browserAttempts}
                        selectedAttempt={selectedAttempt}
                        selectedStep={selectedStep}
                        onSelectStep={setSelectedStep}
                        onHoverStep={() => {}}
                        isExecuting={isExecuting}
                      />
                    </div>
                    {/* Right: Screenshot Viewer */}
                    <div className="flex-1 min-w-0">
                      <ScreenshotViewer
                        attempts={browserAttempts}
                        selectedAttempt={selectedAttempt}
                        selectedStep={selectedStep}
                        onSelectStep={setSelectedStep}
                        isExecuting={isExecuting}
                      />
                    </div>
                  </div>
                ) : viewMode === 'screenshots' && hasBrowserExecution ? (
                  /* Screenshot Grid View */
                  <div className="flex-1 overflow-y-auto p-4 bg-secondary/10">
                    <div className="space-y-4">
                      {/* Attempt Tabs */}
                      {browserAttempts.length > 1 && (
                        <div className="flex gap-1">
                          {browserAttempts.map((attempt) => (
                            <button
                              key={attempt.attempt_number}
                              onClick={() => {
                                setSelectedAttempt(attempt.attempt_number);
                                setSelectedStep(0);
                              }}
                              className={cn(
                                "px-3 py-1.5 text-xs font-medium rounded-lg transition-colors",
                                selectedAttempt === attempt.attempt_number
                                  ? "bg-primary text-primary-foreground"
                                  : "bg-secondary text-muted-foreground hover:text-foreground"
                              )}
                            >
                              Attempt {attempt.attempt_number}
                            </button>
                          ))}
                        </div>
                      )}

                      <div className="flex items-center justify-between">
                        <h3 className="text-sm font-semibold text-foreground">Execution Screenshots</h3>
                        <span className="text-xs text-muted-foreground">
                          {browserAttempts.length} attempt(s) • {totalSteps} steps
                        </span>
                      </div>

                      {/* Screenshot Grid */}
                      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-3">
                        {browserAttempts.map((attempt) => (
                          attempt.history?.map((step, stepIdx) => (
                            step.screenshot_url && (
                              <button
                                key={`${attempt.attempt_number}-${stepIdx}`}
                                onClick={() => {
                                  setSelectedAttempt(attempt.attempt_number);
                                  setSelectedStep(stepIdx);
                                  setViewMode('split');
                                }}
                                className="relative group rounded-lg overflow-hidden border border-border bg-card shadow-sm text-left transition-all hover:ring-2 hover:ring-primary"
                              >
                                <img
                                  src={step.screenshot_url}
                                  alt={step.description || `Step ${stepIdx + 1}`}
                                  className="w-full h-32 object-cover"
                                />
                                <div className="absolute inset-0 bg-gradient-to-t from-black/70 via-transparent to-transparent opacity-0 group-hover:opacity-100 transition-opacity">
                                  <div className="absolute bottom-0 left-0 right-0 p-2">
                                    <p className="text-xs text-white line-clamp-2">
                                      {step.description || `Step ${stepIdx + 1}`}
                                    </p>
                                  </div>
                                </div>
                                <div className="absolute top-1 right-1 px-1.5 py-0.5 bg-black/60 rounded text-[10px] text-white">
                                  {attempt.attempt_number}.{stepIdx + 1}
                                </div>
                              </button>
                            )
                          ))
                        ))}
                      </div>

                      {!browserAttempts.some(a => a.history?.some(s => s.screenshot_url)) && (
                        <div className="text-center py-8">
                          <p className="text-sm text-muted-foreground">No screenshots available</p>
                        </div>
                      )}
                    </div>
                  </div>
                ) : showVnc && hasVnc && !isTimelineTask ? (
                  /* noVNC View - iframe in lower stacking context */
                  <div className="flex-1 bg-black relative overflow-hidden" style={{ zIndex: 1 }}>
                    <iframe
                      src={executionDetail?.vnc_url || ''}
                      className="w-full h-full border-0"
                      allow="fullscreen"
                      title="Live Browser Session"
                    />
                  </div>
                ) : isTimelineTask && hasExecutionTimeline ? (
                  /* Timeline Task Flow View */
                  <div className="flex-1 overflow-y-auto p-4">
                    <div className="space-y-4">
                      {/* Phase indicator */}
                      <div className="flex items-center justify-between">
                        <h3 className="text-sm font-semibold text-foreground">Execution Flow</h3>
                        {executionDetail?.executor_type && (
                          <span className="text-xs text-muted-foreground capitalize">
                            via {executionDetail.executor_type.replace('_', ' ')}
                          </span>
                        )}
                      </div>

                      {/* Visual Flow Diagram */}
                      <BookkeeperFlowDiagram
                        phase={
                          executionDetail?.status === 'booked' ? 'complete' :
                          executionDetail?.execution_timeline && executionDetail.execution_timeline.length > 7 ? 'reconciliation' : 'login'
                        }
                        stepResults={executionDetail!.execution_timeline!.reduce((acc, step) => ({
                          ...acc,
                          [step.step_number]: {
                            success: step.success,
                            duration_ms: step.duration_ms,
                            error: step.error
                          }
                        }), {} as Record<number, { success: boolean; duration_ms: number; error?: string }>)}
                      />

                      {/* Detailed Timeline */}
                      <div className="mt-4">
                        <h4 className="text-xs font-medium text-muted-foreground uppercase tracking-wider mb-2">
                          Step Details
                        </h4>
                        <ExecutionTimeline
                          timeline={executionDetail!.execution_timeline!}
                        />
                      </div>

                      {/* Executing indicator */}
	                      {isExecuting && (
	                        <div className="flex gap-3 p-3 rounded-lg border border-dashed border-primary/25 bg-[hsl(var(--accent,28_30%_95%))]">
	                          <div className="flex-shrink-0 w-7 h-7 rounded-full bg-card border border-primary/15 flex items-center justify-center">
	                            <Loader2 className="w-3.5 h-3.5 text-primary animate-spin" />
	                          </div>
	                          <div className="flex-1">
	                            <p className="text-sm font-medium text-primary">
	                              Bookkeeping in progress...
	                            </p>
	                            <p className="text-xs text-primary/70 mt-0.5">
	                              Executing Xero reconciliation steps
	                            </p>
	                          </div>
	                        </div>
	                      )}
                    </div>
                  </div>
                ) : (
                  /* Timeline View */
                  <div className="flex-1 overflow-y-auto p-4">
                    {reauthRequired && (
                      <div className="max-w-2xl mx-auto mb-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2">
                        <p className="text-xs font-medium text-amber-800">
                          Session refresh required ({executionDetail?.blocked_reason || 'auth challenge'}). Automation is paused.
                        </p>
                        <p className="text-[11px] text-amber-700 mt-0.5">
                          Profile: {authProfileState} • Policy: {authPolicy} • Provider: {managedAuthProviderName}
                        </p>
                        {!(useDesktopLocalManagedAuth && takeoverStarted) && (
                          <div className="mt-2 flex flex-wrap items-center gap-2 min-w-0">
                            <button
                              type="button"
                              disabled={!canTakeover || takeoverLoading}
                              onClick={() => runTakeoverAction('start')}
                              className={cn(
                                "px-2.5 py-1 text-xs rounded-md font-medium",
                                canTakeover && !takeoverLoading
                                  ? "bg-amber-100 text-amber-800 hover:bg-amber-200"
                                  : "bg-secondary text-muted-foreground cursor-not-allowed"
                              )}
                              title={canTakeover ? 'Start manual takeover' : 'No context request available for takeover'}
                            >
                              {takeoverLoading ? 'Starting…' : 'Start Takeover'}
                            </button>
                            <button
                              type="button"
                              disabled={!canTakeover || takeoverLoading || (!takeoverStarted && authState !== 'authenticated')}
                              onClick={() => runTakeoverAction('complete')}
                              className={cn(
                                "px-2.5 py-1 text-xs rounded-md font-medium",
                                canTakeover && !takeoverLoading
                                  ? "bg-green-100 text-green-800 hover:bg-green-200"
                                  : "bg-secondary text-muted-foreground cursor-not-allowed"
                              )}
                              title="Capture session and resume automation"
                            >
                              {takeoverLoading ? 'Resuming…' : useDesktopLocalManagedAuth ? 'Snapshot + Resume' : 'Resume Automation'}
                            </button>
                          </div>
                        )}
                        {useDesktopLocalManagedAuth && takeoverStarted && (
                            <div className="relative z-10 w-full rounded-md border border-amber-200 bg-amber-50/60 px-2 py-2 space-y-2 pointer-events-auto">
                              <p className="text-[11px] font-semibold uppercase tracking-wide text-amber-800">
                                Managed Auth Controls
                              </p>
                              <div className="relative z-10 flex flex-wrap items-center gap-2 pointer-events-auto">
                                <button
                                  type="button"
                                  disabled={false}
                                  onClick={() => void refreshManagedAuthLocalStatus()}
                                  className="pointer-events-auto px-2.5 py-1 rounded-md text-xs font-medium bg-card border border-border text-foreground hover:bg-secondary/60 disabled:opacity-60 inline-flex items-center gap-1"
                                >
                                  <RefreshCw className="h-3.5 w-3.5" />
                                  Refresh status
                                </button>
                                <button
                                  type="button"
                                  disabled={takeoverLoading}
                                  onClick={() => runTakeoverAction('complete')}
                                  className="pointer-events-auto px-2.5 py-1 rounded-md text-xs font-medium bg-green-100 text-green-800 hover:bg-green-200 disabled:opacity-60"
                                >
                                  Snapshot + Resume
                                </button>
                                <button
                                  type="button"
                                  disabled={false}
                                  onClick={() => void focusConsoleWindow()}
                                  className="pointer-events-auto px-2.5 py-1 rounded-md text-xs font-medium bg-secondary text-foreground hover:bg-secondary/70 disabled:opacity-60"
                                >
                                  Back to Console
                                </button>
                                <button
                                  type="button"
                                  disabled={false}
                                  onClick={() => void bringManagedAuthWindowToFront()}
                                  className="pointer-events-auto px-2.5 py-1 rounded-md text-xs font-medium bg-secondary text-foreground hover:bg-secondary/70 disabled:opacity-60"
                                >
                                  {managedAuthLocalStatus?.windowOpen ? 'Open Takeover' : 'Re-open Takeover'}
                                </button>
                              </div>
                              <p className="text-[11px] text-muted-foreground">
                                Status: {managedAuthLocalStatus?.status || 'unknown'}
                                {' • '}
                                Window: {managedAuthLocalStatus?.windowOpen ? 'open' : 'closed'}
                              </p>
                              {managedAuthLocalStatus?.currentUrl && (
                                <p className="text-[11px] text-muted-foreground truncate" title={managedAuthLocalStatus.currentUrl}>
                                  URL: {managedAuthLocalStatus.currentUrl}
                                </p>
                              )}
                            </div>
                          )}
                        <div className="mt-2 flex flex-wrap items-center gap-2 min-w-0">
                          {takeoverMessage && (
                            <span className="text-[11px] text-muted-foreground bg-secondary/40 border border-border rounded-md px-2 py-1">
                              {takeoverMessage}
                            </span>
                          )}
                          {typeof executionDetail?.context_quality_score === 'number' && (
                            <span className="text-[11px] text-amber-700">
                              Context quality: {executionDetail.context_quality_score}
                            </span>
                          )}
                          {executionDetail?.auth_probe_final_url && (
                            <span className="text-[11px] text-amber-700 min-w-0 max-w-[260px] truncate" title={executionDetail.auth_probe_final_url}>
                              Probe: {executionDetail.auth_probe_final_url}
                            </span>
                          )}
                        </div>
                      </div>
                    )}
	                    {waitingForFirstStep && (
	                      <div className="max-w-2xl mx-auto mb-3 rounded-lg border border-primary/20 bg-[hsl(var(--accent,28_30%_95%))] px-3 py-2">
	                        <p className="text-xs font-medium text-primary">
	                          Research started; first browser step has not been persisted yet.
	                        </p>
	                      </div>
	                    )}
                    {customerFlowSteps.length > 0 ? (
                      <div className="space-y-3 max-w-2xl mx-auto">
                        {customerFlowSteps.map((step) => (
                          <div
                            key={`customer-flow-${step.step_number}`}
                            className={cn(
                              "flex gap-3 p-3 rounded-lg border transition-all",
                              step.outcome === 'error'
                                ? "bg-red-50 border-red-200 dark:bg-red-950/30 dark:border-red-800"
                                : step.outcome === 'start'
                                  ? "bg-[hsl(var(--accent,28_30%_95%))] border-primary/20"
                                  : "bg-secondary/30 border-border"
                            )}
                          >
                            <div className="flex-shrink-0 w-7 h-7 rounded-full bg-card border border-border flex items-center justify-center text-[11px] font-semibold">
                              {step.step_number}
                            </div>
                            <div className="flex-1 min-w-0">
                              <p className="text-sm font-medium text-foreground">{step.label}</p>
                              {step.details && typeof step.details.summary === 'string' && (
                                <p className="text-xs text-muted-foreground mt-1">{step.details.summary}</p>
                              )}
                            </div>
                            {step.timestamp && (
                              <span className="text-[10px] text-muted-foreground font-mono flex-shrink-0">
                                {formatTimestamp(step.timestamp)}
                              </span>
                            )}
                          </div>
                        ))}

	                        {isExecuting && (
	                          <div className="flex gap-3 p-3 rounded-lg border border-dashed border-primary/25 bg-[hsl(var(--accent,28_30%_95%))]">
	                            <div className="flex-shrink-0 w-7 h-7 rounded-full bg-card border border-primary/15 flex items-center justify-center">
	                              <Loader2 className="w-3.5 h-3.5 text-primary animate-spin" />
	                            </div>
	                            <div className="flex-1">
	                              <p className="text-sm font-medium text-primary">
	                                Research in progress...
	                              </p>
	                              <p className="text-xs text-primary/70 mt-0.5">
	                                Milestones update as more evidence is persisted.
	                              </p>
	                            </div>
	                          </div>
	                        )}
                      </div>
                    ) : executionDetail?.timeline && executionDetail.timeline.length > 0 ? (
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
                                    ? "bg-[hsl(var(--accent,28_30%_95%))] border-primary/20"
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
                                <p className="text-xs text-primary truncate mt-1">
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
	                          <div className="flex gap-3 p-3 rounded-lg border border-dashed border-primary/25 bg-[hsl(var(--accent,28_30%_95%))]">
	                            <div className="flex-shrink-0 w-7 h-7 rounded-full bg-card border border-primary/15 flex items-center justify-center">
	                              <Loader2 className="w-3.5 h-3.5 text-primary animate-spin" />
	                            </div>
	                            <div className="flex-1">
	                              <p className="text-sm font-medium text-primary">
	                                Research in progress...
	                              </p>
	                              <p className="text-xs text-primary/70 mt-0.5">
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
                          <p className="text-sm font-medium text-foreground">
                            {isTimelineTask ? 'No execution timeline yet' : 'No research activity yet'}
                          </p>
                          <p className="text-xs text-muted-foreground mt-1">
                            {waitingForFirstStep
                              ? "Research started; first browser step has not been persisted yet."
                              : isExecuting
                              ? isTimelineTask
                                ? "Execution started. Timeline steps will appear after the first browser action."
                                : "Research is starting..."
                              : isTimelineTask
                                ? "This task hasn't been processed yet"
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
  return createPortal(
    <>
      {modalContent}
      <ManagedAuthPopover
        isOpen={managedAuthOpen}
        viewerUrl={managedAuthUrl}
        onClose={() => setManagedAuthOpen(false)}
        title="Stimulir Managed Auth"
      />
    </>,
    document.body
  );
}
