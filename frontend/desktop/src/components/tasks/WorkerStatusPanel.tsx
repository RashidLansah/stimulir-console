import { useState, useEffect, useMemo, useRef, useCallback } from 'react';
import { Clock, Globe, Cpu, RefreshCw, X, ChevronRight, Zap, Search, ArrowLeft, FileText, Brain, CheckCircle, XCircle, AlertTriangle, Eye, Play, Terminal, Bot, Activity } from 'lucide-react';
import { cn } from '@/lib/utils';
import apiClient from '@/lib/api/client';
import { useAuth } from '@/lib/auth/auth-context';
import { useBusiness } from '@/lib/business-context';
import { financeMemoryApi, type KnowledgeSummaryResponse, type ProfilePattern } from '@/lib/api/finance-memory';
import { useLocation } from 'react-router-dom';
import { DeveloperWorker } from '@/components/developer-worker/DeveloperWorker';
import { DemandRadar } from '@/components/growth/DemandRadar';
import { ExperimentLab } from '@/components/growth/ExperimentLab';
import { GrowthOverview } from '@/components/growth/GrowthOverview';
import { LeadDiscovery } from '@/components/growth/LeadDiscovery';
import { PlaybookBuilder } from '@/components/growth/PlaybookBuilder';
import { growthOpsApi, workerApi, type GrowthOpsStatusResponse, type GrowthWorkerActivityResponse } from '@/lib/api/growth';
import { useAppDialog } from '@/components/ui/app-dialog';
import { useBusinessAiAccess } from '@/lib/hooks/useBusinessAiAccess';
import { readOverlayState, writeOverlayState } from '@/lib/ui/popover-continuity';
import type { DesktopHeaderDensity } from '@/lib/hooks/useDesktopHeaderLayout';

// View modes for the popover
type ViewMode = 'overview' | 'researched' | 'failed' | 'task-detail';
const VISIBILITY_RESUME_REFRESH_MS = 60_000;
const GROWTH_STATUS_POLL_MS = 15_000;
const WORKER_FETCH_TIMEOUT_MS = 12_000;

// Extended research task with more details
interface ResearchedTask {
  id: string;
  task_type: string;
  summary: string;
  confidence_score: number | null;
  previous_confidence?: number | null;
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
  tasks_runnable?: number;
  orchestrator?: 'choreo' | 'legacy';
  worker_running?: boolean;
  worker_last_tick?: string | null;
  worker_last_error?: string | null;
  browser_service_url?: string | null;
  browser_service_ok?: boolean | null;
  live_view_enabled?: boolean;
  novnc_url?: string | null;
  currently_executing: {
    id: string;
    task_type: string;
    summary: string;
    execution_mode: string;
    confidence_score: number | null;
    leased_at: string;
    lease_expires_at: string;
    leased_by: string;
    attempt_count: number;
  } | null;
  queued_tasks: Array<{
    id: string;
    task_type: string;
    summary: string;
    confidence_score: number | null;
    created_at: string;
  }>;
  recent_research: Array<ResearchedTask>;
  all_researched?: Array<ResearchedTask>;
  failed_tasks?: Array<ResearchedTask>;
}

interface WorkerStatusPopoverProps {
  isOpen: boolean;
  onClose: () => void;
  opsDomain?: 'finance' | 'engineering' | 'growth';
  variant?: 'popover' | 'screen';
  onGrowthItemSelect?: (selection: GrowthContextSelection) => void;
  engineeringSnapshot?: {
    backlog: number;
    executing: number;
    blocked: number;
    completed: number;
    failed: number;
    currentTask?: {
      id: string;
      summary: string;
      status: string;
      taskType?: string;
    } | null;
  };
}

export interface GrowthContextSelection {
  id: string;
  entityType: 'signal' | 'lead' | 'experiment' | 'monitor_event' | string;
  entityId?: string;
  sourceWorker: string;
  stage?: string;
  title: string;
  timestamp?: string;
  metadata?: Record<string, any>;
}

interface BookkeeperStatus {
  orchestrator?: 'choreo' | 'legacy';
  worker_running?: boolean;
  worker_last_heartbeat?: string | null;
  worker_last_error?: string | null;
  tasks_pending: number;
  tasks_executing: number;
  tasks_booked: number;
  tasks_failed: number;
  currently_executing: {
    id: string;
    leased_at: string;
    attempt_count: number;
  } | null;
  queued_tasks: Array<{
    id: string;
    created_at: string;
    extracted_data?: Record<string, unknown>;
  }>;
  recent_bookings: Array<{
    id: string;
    completed_at: string | null;
  }>;
}

interface IngestionStatus {
  orchestrator?: 'choreo' | 'legacy';
  tasks_queued: number;
  tasks_executing: number;
  tasks_ingested: number;
  tasks_failed: number;
  worker_running?: boolean;
  worker_last_heartbeat?: string | null;
  worker_last_error?: string | null;
  currently_executing?: {
    id: string;
    task_id: string;
    started_at?: string | null;
    attempt?: number | null;
  } | null;
  finance_memory?: {
    daily_brief?: {
      id?: string | null;
      title?: string;
      summary?: string | null;
      freshness_status?: string;
      updated_at?: string | null;
    };
    finance_pulse?: {
      id?: string | null;
      status?: string;
      summary?: string | null;
      started_at?: string | null;
      completed_at?: string | null;
      checks?: Array<{
        check_type: string;
        status: string;
        detail: string;
        recommended_action?: string;
      }>;
    };
    projection_queue?: {
      pending?: number;
      sent?: number;
      dead?: number;
    };
    choreo?: {
      enabled?: boolean;
      worker_running?: boolean;
      last_heartbeat?: string | null;
      last_error?: string | null;
    };
    daily_brief_worker?: {
      name?: string;
      worker_running?: boolean;
      last_heartbeat?: string | null;
      status?: string;
      summary?: string | null;
    };
    finance_pulse_worker?: {
      name?: string;
      worker_running?: boolean;
      last_heartbeat?: string | null;
      status?: string;
      summary?: string | null;
    };
    memory_projection_worker?: {
      name?: string;
      worker_running?: boolean;
      last_heartbeat?: string | null;
      status?: string;
      summary?: string | null;
    };
  } | null;
}

const EMPTY_INGESTION_STATUS: IngestionStatus = {
  orchestrator: 'choreo',
  tasks_queued: 0,
  tasks_executing: 0,
  tasks_ingested: 0,
  tasks_failed: 0,
  worker_running: false,
  worker_last_heartbeat: null,
  worker_last_error: null,
  currently_executing: null,
};

type WorkerTab = 'daily_brief' | 'ingestion' | 'research' | 'bookkeeper' | 'finance_pulse';
type GrowthWorkerTab = 'overview' | 'radar' | 'simulation' | 'leads' | 'playbook';
const WORKER_TABS: WorkerTab[] = ['daily_brief', 'ingestion', 'research', 'bookkeeper', 'finance_pulse'];
const VIEW_MODES: ViewMode[] = ['overview', 'researched', 'failed', 'task-detail'];

export function WorkerStatusPopover({
  isOpen,
  onClose,
  opsDomain = 'finance',
  variant = 'popover',
  onGrowthItemSelect: _onGrowthItemSelect,
  engineeringSnapshot,
}: WorkerStatusPopoverProps) {
  const { session, user } = useAuth();
  const { activeProfile } = useBusiness();
  const location = useLocation();
  const isEngineeringOps = opsDomain === 'engineering';
  const isGrowthOps = opsDomain === 'growth';
  const developerChatSessionId = `engineering-ops:${(user as any)?.id || 'anonymous'}:${activeProfile?.id || 'global'}`;
  const [status, setStatus] = useState<WorkerStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showLiveView, setShowLiveView] = useState(false);
  const [viewMode, setViewMode] = useState<ViewMode>('overview');
  const [selectedTask, setSelectedTask] = useState<ResearchedTask | null>(null);
  const [resettingTask, setResettingTask] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<WorkerTab>('ingestion');
  const [ingestionStatus, setIngestionStatus] = useState<IngestionStatus | null>(null);
  const [ingestionLoading, setIngestionLoading] = useState(true);
  const [ingestionError, setIngestionError] = useState<string | null>(null);
  const [bookkeeperStatus, setBookkeeperStatus] = useState<BookkeeperStatus | null>(null);
  const [bookkeeperLoading, setBookkeeperLoading] = useState(true);
  const [bookkeeperError, setBookkeeperError] = useState<string | null>(null);
  const [briefRefreshing, setBriefRefreshing] = useState(false);
  const [pulseRunning, setPulseRunning] = useState(false);
  const [knowledgeSummary, setKnowledgeSummary] = useState<KnowledgeSummaryResponse | null>(null);
  const [profilePatterns, setProfilePatterns] = useState<ProfilePattern[]>([]);
  const [handoffNonce, setHandoffNonce] = useState(0);
  const [selectedAgent, setSelectedAgent] = useState<'opencode' | 'claude' | 'codex'>('opencode');
  const [agentSaving, setAgentSaving] = useState(false);
  const [growthStatus, setGrowthStatus] = useState<GrowthOpsStatusResponse | null>(null);
  const [growthActivity, setGrowthActivity] = useState<GrowthWorkerActivityResponse | null>(null);
  const growthStatusInFlightRef = useRef(false);
  const [growthWorkerTab, setGrowthWorkerTab] = useState<GrowthWorkerTab>('overview');
  const panelRef = useRef<HTMLDivElement | null>(null);
  const continuityHydratedRef = useRef<string | null>(null);
  const { alert } = useAppDialog();
  const { isWorkerActionable, getWorker, refresh: refreshAiAccess } = useBusinessAiAccess();
  const continuityStateKey = useMemo(
    () => `stimulir_overlay:worker-status:${variant}:${opsDomain}:${activeProfile?.id || 'no-profile'}:${location.pathname}`,
    [activeProfile?.id, location.pathname, opsDomain, variant]
  );

  const [agentCredentials, setAgentCredentials] = useState<Record<string, boolean>>({});

  // Load saved agent preference and credential status
  useEffect(() => {
    if (!isEngineeringOps || !activeProfile?.id) return;
    apiClient
      .get(`/api/v1/business-settings/${activeProfile.id}`)
      .then((res) => {
        const overrides = res.data?.ai_workspace_overrides;
        const saved = typeof overrides === 'object' ? overrides?.engineering_agent : null;
        if (saved === 'opencode' || saved === 'claude' || saved === 'codex') {
          setSelectedAgent(saved);
        }
      })
      .catch(() => {});
    // Fetch credential status from code-runtime
    apiClient
      .get('/api/v1/developer-worker/agents')
      .then((res) => {
        const agents = Array.isArray(res.data) ? res.data : [];
        const creds: Record<string, boolean> = {};
        for (const agent of agents) {
          if (agent?.id) creds[agent.id] = Boolean(agent.credentialsAvailable);
        }
        setAgentCredentials(creds);
      })
      .catch(() => {});
  }, [activeProfile?.id, isEngineeringOps]);

  const handleAgentChange = useCallback(
    async (agent: 'opencode' | 'claude' | 'codex') => {
      setSelectedAgent(agent);
      if (!activeProfile?.id) return;
      setAgentSaving(true);
      try {
        // Read current overrides, merge in new agent, save back
        const res = await apiClient.get(`/api/v1/business-settings/${activeProfile.id}`);
        const currentOverrides =
          typeof res.data?.ai_workspace_overrides === 'object' ? res.data.ai_workspace_overrides : {};
        await apiClient.put(`/api/v1/business-settings/${activeProfile.id}`, {
          ai_workspace_overrides: { ...currentOverrides, engineering_agent: agent },
        });
      } catch {
        // Best-effort — selection is still applied locally
      } finally {
        setAgentSaving(false);
      }
    },
    [activeProfile?.id]
  );

  const growthWorkerRow = getWorker('growth_worker');
  const growthWorkerEnabled = isWorkerActionable('growth_worker');
  const growthWorkerPreview = Boolean(growthWorkerRow?.is_preview);
  const growthTabs = useMemo(
    () =>
      ([
        { id: 'overview', label: 'Overview' },
        { id: 'radar', label: 'Signal', workerKey: 'growth_radar' },
        { id: 'simulation', label: 'Market Sim', workerKey: 'market_simulation' },
        { id: 'leads', label: 'Leads' },
        { id: 'playbook', label: 'Playbook' },
      ] as Array<{ id: GrowthWorkerTab; label: string; workerKey?: string }>).filter((tab) => {
        if (!growthWorkerEnabled && !growthWorkerPreview) return false;
        if (!tab.workerKey) return true;
        const worker = getWorker(tab.workerKey);
        return Boolean(worker?.accessible || worker?.is_preview);
      }),
    [getWorker, growthWorkerEnabled, growthWorkerPreview]
  );

  useEffect(() => {
    if (!isGrowthOps) return;
    if (growthTabs.length === 0) {
      setGrowthWorkerTab('overview');
      return;
    }
    if (!growthTabs.some((tab) => tab.id === growthWorkerTab)) {
      setGrowthWorkerTab(growthTabs[0].id);
    }
  }, [growthTabs, growthWorkerTab, isGrowthOps]);

  useEffect(() => {
    if (!isOpen) return;
    void refreshAiAccess();
  }, [isOpen, refreshAiAccess]);

  useEffect(() => {
    if (continuityHydratedRef.current === continuityStateKey) return;
    const persisted = readOverlayState<{
      active_tab?: string;
      growth_tab?: string;
      view_mode?: string;
      show_live_view?: boolean;
    }>(continuityStateKey);
    if (persisted) {
      if (persisted.active_tab && WORKER_TABS.includes(persisted.active_tab as WorkerTab)) {
        setActiveTab(persisted.active_tab as WorkerTab);
      }
      if (persisted.view_mode && VIEW_MODES.includes(persisted.view_mode as ViewMode)) {
        setViewMode(persisted.view_mode as ViewMode);
      }
      if (typeof persisted.show_live_view === 'boolean') {
        setShowLiveView(persisted.show_live_view);
      }
      if (persisted.growth_tab) {
        setGrowthWorkerTab(persisted.growth_tab as GrowthWorkerTab);
      }
    }
    continuityHydratedRef.current = continuityStateKey;
  }, [continuityStateKey]);

  useEffect(() => {
    if (continuityHydratedRef.current !== continuityStateKey) return;
    writeOverlayState(continuityStateKey, {
      active_tab: activeTab,
      growth_tab: growthWorkerTab,
      view_mode: viewMode,
      show_live_view: showLiveView,
    });
  }, [activeTab, continuityStateKey, growthWorkerTab, showLiveView, viewMode]);

  const fetchWithTimeout = async (url: string, token: string): Promise<Response> => {
    const attempts = 2;
    let lastError: unknown = null;

    for (let i = 0; i < attempts; i += 1) {
      const controller = new AbortController();
      const timeout = window.setTimeout(() => controller.abort(), WORKER_FETCH_TIMEOUT_MS);
      try {
        return await fetch(url, {
          headers: {
            Authorization: `Bearer ${token}`,
            'Content-Type': 'application/json',
          },
          signal: controller.signal,
        });
      } catch (error) {
        lastError = error;
        if (i === attempts - 1) break;
        await new Promise((resolve) => window.setTimeout(resolve, 300));
      } finally {
        window.clearTimeout(timeout);
      }
    }

    throw lastError instanceof Error ? lastError : new Error('Failed to fetch');
  };

  const parseErrorResponse = async (response: Response, fallback: string): Promise<string> => {
    try {
      const body = await response.json();
      const detail = body?.detail || body?.message || body?.error;
      if (typeof detail === 'string' && detail.trim()) {
        return detail;
      }
    } catch {
      // Ignore parse failures and fall through to status text.
    }
    return `${fallback} (${response.status})`;
  };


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
      void alert({
        title: 'Reset task failed',
        message: err instanceof Error ? err.message : 'Failed to reset task',
      });
    } finally {
      setResettingTask(null);
    }
  };

  const fetchStatus = async (isManualRefresh = false) => {
    if (!session?.access_token || !activeProfile?.id) {
      setLoading(false);
      return;
    }

    if (isManualRefresh) setRefreshing(true);
    try {
      const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';
      const response = await fetchWithTimeout(
        `${API_URL}/api/v1/worker/status?business_profile_id=${activeProfile.id}`,
        session.access_token
      );

      if (!response.ok) {
        throw new Error(await parseErrorResponse(response, 'Failed to fetch worker status'));
      }

      const data = await response.json();
      setStatus(data);
      setError(null);
    } catch (err: any) {
      if (err?.name === 'AbortError') {
        setError('Worker status request timed out');
      } else {
        setError(err instanceof Error ? err.message : 'Unknown error');
      }
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  };

  const fetchBookkeeperStatus = async (isManualRefresh = false) => {
    if (!session?.access_token || !activeProfile?.id) {
      setBookkeeperStatus(null);
      setBookkeeperError(null);
      setBookkeeperLoading(false);
      return;
    }

    if (isManualRefresh) setRefreshing(true);
    try {
      const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';
      const response = await fetchWithTimeout(
        `${API_URL}/api/v1/worker/bookkeeper/status?business_profile_id=${activeProfile.id}`,
        session.access_token
      );

      if (!response.ok) {
        if (response.status === 404) {
          setBookkeeperStatus(null);
          return;
        }
        throw new Error(await parseErrorResponse(response, 'Failed to fetch bookkeeper status'));
      }

      const data = await response.json();
      setBookkeeperStatus(data);
      setBookkeeperError(null);
    } catch (err: any) {
      if (err?.name === 'AbortError') {
        setBookkeeperError('Bookkeeper status request timed out');
      } else {
        setBookkeeperError(err instanceof Error ? err.message : 'Unknown error');
      }
    } finally {
      setBookkeeperLoading(false);
      if (isManualRefresh) setRefreshing(false);
    }
  };

  const fetchIngestionStatus = async (isManualRefresh = false) => {
    if (!session?.access_token || !activeProfile?.id) {
      setIngestionStatus(EMPTY_INGESTION_STATUS);
      setIngestionError(null);
      setIngestionLoading(false);
      return;
    }

    if (isManualRefresh) setRefreshing(true);
    try {
      const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';
      const response = await fetchWithTimeout(
        `${API_URL}/api/v1/worker/ingestion/status?business_profile_id=${activeProfile.id}`,
        session.access_token
      );

      if (!response.ok) {
        if (response.status === 404) {
          setIngestionStatus(EMPTY_INGESTION_STATUS);
          setIngestionError('Ingestion endpoint unavailable on current backend build');
          return;
        }
        throw new Error(await parseErrorResponse(response, 'Failed to fetch ingestion status'));
      }

      const data = await response.json();
      setIngestionStatus(data);
      setIngestionError(null);
    } catch (err: any) {
      setIngestionStatus(EMPTY_INGESTION_STATUS);
      if (err?.name === 'AbortError') {
        setIngestionError('Ingestion status request timed out');
      } else {
        setIngestionError(err instanceof Error ? err.message : 'Unknown error');
      }
    } finally {
      setIngestionLoading(false);
      if (isManualRefresh) setRefreshing(false);
    }
  };

  const fetchNamedFinanceWorkerStatus = async (workerName: string, isManualRefresh = false) => {
    if (!session?.access_token || !activeProfile?.id) return;
    if (isManualRefresh) setRefreshing(true);
    try {
      const response = await fetchWithTimeout(
        `${import.meta.env.VITE_API_URL || 'http://localhost:8000'}/api/v1/worker/finance/${workerName}/status?business_profile_id=${activeProfile.id}`,
        session.access_token,
      );
      if (response.ok) {
        const data = await response.json();
        setIngestionStatus((prev) => {
          const base = prev ?? EMPTY_INGESTION_STATUS;
          const fm = base.finance_memory ?? {};
          if (workerName === 'daily-brief') {
            return { ...base, finance_memory: { ...fm, daily_brief_worker: data.worker } };
          }
          if (workerName === 'pulse') {
            return { ...base, finance_memory: { ...fm, finance_pulse_worker: data.worker } };
          }
          if (workerName === 'memory-projection') {
            return { ...base, finance_memory: { ...fm, memory_projection_worker: data.worker } };
          }
          return base;
        });
      }
    } catch {
      // silently fail
    } finally {
      if (isManualRefresh) setRefreshing(false);
    }
  };

  const fetchGrowthStatus = async (isManualRefresh = false) => {
    if (growthStatusInFlightRef.current) return;
    growthStatusInFlightRef.current = true;
    if (isManualRefresh) setRefreshing(true);
    try {
      const businessProfileId = activeProfile?.id;
      if (!businessProfileId) return;
      const [opsStatus, activityStatus] = await Promise.all([
        growthOpsApi.getOpsStatus({ businessProfileId }),
        workerApi.getActivity({ businessProfileId }),
      ]);
      setGrowthStatus(opsStatus);
      setGrowthActivity(activityStatus);
    } catch (_err) {
      // Keep panel resilient; embedded modules have their own data/error surfaces.
    } finally {
      growthStatusInFlightRef.current = false;
      if (isManualRefresh) setRefreshing(false);
    }
  };

  // Use SSE for real-time streaming when popover is open
  useEffect(() => {
    if (isEngineeringOps || isGrowthOps) return;
    if (!isOpen || !session?.access_token || !activeProfile?.id) {
      return;
    }

    // Initial fetch to get full data including queued_tasks and recent_research
    fetchStatus();

    // Set up SSE for real-time count updates
    const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';
    const eventSource = new EventSource(
      `${API_URL}/api/v1/worker/status/stream?business_profile_id=${activeProfile.id}&token=${session.access_token}`
    );
    let fallbackInterval: ReturnType<typeof setInterval> | null = null;
    let diagnosticsInterval: ReturnType<typeof setInterval> | null = setInterval(fetchStatus, 10000);

    eventSource.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);
        if (!data.error) {
          // Update counts and currently_executing from stream
          setStatus(prev => {
            // Always apply SSE updates, even if prev is null
            const base = prev ?? {
              tasks_queued: 0,
              tasks_executing: 0,
              tasks_researched: 0,
              tasks_failed: 0,
              currently_executing: null,
              queued_tasks: [],
              recent_research: [],
            };

            // FIX: Don't merge with prev.currently_executing when new data is null
            // This prevents stale executing task from persisting after completion
            const newExecuting = data.currently_executing ?? null;

            return {
              ...base,
              tasks_queued: data.tasks_queued,
              tasks_executing: data.tasks_executing,
              tasks_researched: data.tasks_researched,
              tasks_failed: data.tasks_failed,
              currently_executing: newExecuting,
            };
          });
          setLoading(false);
          setError(null);
        }
      } catch (e) {
        console.error('SSE parse error:', e);
      }
    };

    eventSource.onerror = () => {
      console.warn('SSE connection error, falling back to polling');
      eventSource.close();
      // Fall back to polling on SSE error
      if (diagnosticsInterval) {
        clearInterval(diagnosticsInterval);
        diagnosticsInterval = null;
      }
      if (!fallbackInterval) {
        fallbackInterval = setInterval(fetchStatus, 5000);
      }
    };

    return () => {
      eventSource.close();
      if (fallbackInterval) {
        clearInterval(fallbackInterval);
      }
      if (diagnosticsInterval) {
        clearInterval(diagnosticsInterval);
      }
    };
  }, [activeProfile?.id, isEngineeringOps, isGrowthOps, isOpen, session?.access_token]);

  // Fetch bookkeeper status when tab changes or popover opens
  useEffect(() => {
    if (isEngineeringOps || isGrowthOps) return;
    if (!isOpen) {
      return;
    }

    if (!session?.access_token || !activeProfile?.id) {
      setIngestionStatus(EMPTY_INGESTION_STATUS);
      setIngestionError(null);
      setIngestionLoading(false);
      setBookkeeperStatus(null);
      setBookkeeperError(null);
      setBookkeeperLoading(false);
      return;
    }

    if (activeTab === 'ingestion') {
      setIngestionLoading(true);
      fetchIngestionStatus();
      const interval = setInterval(fetchIngestionStatus, 5000);
      return () => clearInterval(interval);
    }

    if (activeTab === 'bookkeeper') {
      setBookkeeperLoading(true);
      fetchBookkeeperStatus();
      const interval = setInterval(fetchBookkeeperStatus, 5000);
      return () => clearInterval(interval);
    }

    if (activeTab === 'daily_brief') {
      void fetchNamedFinanceWorkerStatus('daily-brief');
      if (activeProfile?.id) {
        financeMemoryApi.getKnowledgeSummary(activeProfile.id).then(setKnowledgeSummary).catch(() => {});
        financeMemoryApi.getProfilePatterns(activeProfile.id, { limit: 5 }).then(r => setProfilePatterns(r.patterns || [])).catch(() => {});
      }
      const interval = setInterval(() => void fetchNamedFinanceWorkerStatus('daily-brief'), 5000);
      return () => clearInterval(interval);
    }

    if (activeTab === 'finance_pulse') {
      void Promise.all([
        fetchNamedFinanceWorkerStatus('pulse'),
        fetchNamedFinanceWorkerStatus('memory-projection'),
      ]);
      const interval = setInterval(() => {
        void Promise.all([
          fetchNamedFinanceWorkerStatus('pulse'),
          fetchNamedFinanceWorkerStatus('memory-projection'),
        ]);
      }, 5000);
      return () => clearInterval(interval);
    }
  }, [activeProfile?.id, activeTab, isEngineeringOps, isGrowthOps, isOpen, session?.access_token]);


  useEffect(() => {
    if (isEngineeringOps || isGrowthOps) return;
    if (!isOpen) {
      setShowLiveView(false);
    }
  }, [isEngineeringOps, isGrowthOps, isOpen]);

  // If execution ends, always hide any previously-open live view so we don't keep a stale iframe around.
  useEffect(() => {
    if (isEngineeringOps || isGrowthOps) return;
    if (!status?.currently_executing && showLiveView) {
      setShowLiveView(false);
    }
  }, [isEngineeringOps, isGrowthOps, showLiveView, status?.currently_executing]);

  // Auto-show noVNC when a non-timeline browser task starts executing.
  // Timeline-first tasks (research/bookkeeper flows) should use timeline/milestones instead.
  useEffect(() => {
    if (isEngineeringOps || isGrowthOps) return;
    const currentTaskType = status?.currently_executing?.task_type;
    const timelineFirst =
      currentTaskType === 'bank_transaction' ||
      currentTaskType === 'bookkeeping' ||
      currentTaskType === 'reconciliation';

    if (timelineFirst) {
      if (showLiveView) setShowLiveView(false);
      return;
    }

    if (status?.currently_executing?.execution_mode === 'browser' && status?.novnc_url) {
      setShowLiveView(true);
    }
  }, [isEngineeringOps, isGrowthOps, showLiveView, status?.currently_executing?.execution_mode, status?.currently_executing?.task_type, status?.novnc_url]);

  useEffect(() => {
    if (!isGrowthOps || !isOpen || !growthWorkerEnabled) return;
    let interval: ReturnType<typeof setInterval> | null = null;

    const startPolling = () => {
      if (interval) return;
      interval = setInterval(() => {
        void fetchGrowthStatus();
      }, GROWTH_STATUS_POLL_MS);
    };

    const stopPolling = () => {
      if (interval) {
        clearInterval(interval);
        interval = null;
      }
    };

    const handleVisibility = () => {
      if (document.visibilityState === 'visible') {
        void fetchGrowthStatus();
        startPolling();
      } else {
        stopPolling();
      }
    };

    handleVisibility();
    document.addEventListener('visibilitychange', handleVisibility);
    return () => {
      stopPolling();
      document.removeEventListener('visibilitychange', handleVisibility);
    };
  }, [activeProfile?.id, growthWorkerEnabled, isGrowthOps, isOpen, session?.access_token]);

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

  const formatTimeRemaining = (dateString?: string | null) => {
    if (!dateString) return null;
    const target = new Date(dateString).getTime();
    if (Number.isNaN(target)) return null;
    const diffMs = target - Date.now();
    if (diffMs <= 0) return 'expired';
    const totalSeconds = Math.floor(diffMs / 1000);
    const mins = Math.floor(totalSeconds / 60);
    const secs = totalSeconds % 60;
    if (mins <= 0) return `${secs}s`;
    return `${mins}m ${secs}s`;
  };

  const isScreen = variant === 'screen';

  useEffect(() => {
    if (!isOpen || isScreen || variant !== 'popover') return;

    const handlePointerDown = (event: MouseEvent | TouchEvent) => {
      const target = event.target as Node | null;
      if (!target) return;
      if (target instanceof Element && target.closest('[data-sim-results-overlay="true"]')) {
        return;
      }
      if (panelRef.current && !panelRef.current.contains(target)) {
        onClose();
      }
    };

    document.addEventListener('mousedown', handlePointerDown);
    document.addEventListener('touchstart', handlePointerDown, { passive: true });
    return () => {
      document.removeEventListener('mousedown', handlePointerDown);
      document.removeEventListener('touchstart', handlePointerDown);
    };
  }, [isOpen, isScreen, variant, onClose]);

  if (!isOpen) return null;

  const unifiedPanelClassName = isScreen
    ? 'relative z-10 h-full w-full overflow-hidden bg-card'
    : 'fixed top-16 left-4 right-4 md:left-auto md:right-4 md:w-[420px] z-50 h-[min(82vh,720px)] overflow-hidden rounded-xl border border-border bg-card shadow-2xl';
  const developerPanelClassName = isScreen
    ? 'relative z-10 flex h-full w-full flex-col overflow-hidden bg-card'
    : 'fixed inset-2 z-50 flex flex-col overflow-hidden rounded-xl border border-border bg-card shadow-2xl md:inset-auto md:top-16 md:right-4 md:left-auto md:w-[min(96vw,1100px)] md:h-[min(86vh,820px)]';
  const growthPanelClassName = isScreen
    ? 'relative z-10 h-full w-full overflow-hidden bg-white dark:bg-card'
    : 'fixed top-16 left-4 right-4 md:left-auto md:right-4 md:w-[420px] z-50 h-[min(82vh,720px)] overflow-hidden rounded-xl border border-border bg-card shadow-2xl';

  if (isEngineeringOps) {
    const runStateLabel =
      engineeringSnapshot?.executing && engineeringSnapshot.executing > 0
        ? 'Running'
        : 'Idle';
    const handoffTask = engineeringSnapshot?.currentTask
      ? {
          task_id: engineeringSnapshot.currentTask.id,
          task_type: engineeringSnapshot.currentTask.taskType || 'engineering_task',
          summary: engineeringSnapshot.currentTask.summary,
          status: engineeringSnapshot.currentTask.status,
          lane: 'executing',
          business_profile_id: activeProfile?.id,
        }
      : null;
    return (
      <>
        <div ref={panelRef} className={developerPanelClassName}>
          <div className="flex shrink-0 items-center justify-between border-b border-border bg-white px-4 py-3 dark:bg-card">
            <div className="flex items-center gap-2">
              <div className="h-2 w-2 rounded-full bg-indigo-500" />
              <span className="text-sm font-semibold text-foreground">Developer Worker</span>
            </div>
            <div className="rounded-full border border-border bg-secondary/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
              Worker {runStateLabel}
            </div>
            {!isScreen ? (
              <button
                onClick={onClose}
                className="p-1.5 rounded-xl border border-border bg-card hover:bg-secondary/60 transition-colors"
                title="Close"
              >
                <X className="w-4 h-4 text-muted-foreground" />
              </button>
            ) : (
              <div className="w-8" />
            )}
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto p-3 scrollbar-hide">
            <div className="mb-3 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
              <div className="rounded-lg border border-yellow-200 bg-yellow-100/40 p-2 text-center">
                <div className="text-lg font-semibold text-yellow-700">{engineeringSnapshot?.backlog ?? 0}</div>
                <div className="text-[10px] uppercase text-yellow-800/80">Backlog</div>
              </div>
              <div className="rounded-lg border border-indigo-200 bg-indigo-100/40 p-2 text-center">
                <div className="text-lg font-semibold text-indigo-700">{engineeringSnapshot?.executing ?? 0}</div>
                <div className="text-[10px] uppercase text-indigo-800/80">Executing</div>
              </div>
              <div className="rounded-lg border border-amber-200 bg-amber-100/40 p-2 text-center">
                <div className="text-lg font-semibold text-amber-700">{engineeringSnapshot?.blocked ?? 0}</div>
                <div className="text-[10px] uppercase text-amber-800/80">Blocked</div>
              </div>
              <div className="rounded-lg border border-emerald-200 bg-emerald-100/35 p-2 text-center">
                <div className="text-lg font-semibold text-emerald-700">{engineeringSnapshot?.completed ?? 0}</div>
                <div className="text-[10px] uppercase text-emerald-800/80">Completed</div>
              </div>
              <div className="rounded-lg border border-red-200 bg-red-100/35 p-2 text-center">
                <div className="text-lg font-semibold text-red-700">{engineeringSnapshot?.failed ?? 0}</div>
                <div className="text-[10px] uppercase text-red-800/80">Failed</div>
              </div>
            </div>

            {/* Agent selector */}
            <div className="mb-3 flex items-center gap-2 rounded-lg border border-border bg-secondary/20 px-3 py-2">
              <span className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">Agent</span>
              <select
                value={selectedAgent}
                onChange={(e) => handleAgentChange(e.target.value as typeof selectedAgent)}
                disabled={agentSaving}
                className="flex-1 rounded-md border border-border bg-card px-2 py-1 text-xs font-medium text-foreground focus:outline-none focus:ring-1 focus:ring-primary/40 disabled:opacity-50"
              >
                <option value="opencode">
                  OpenCode{agentCredentials.opencode === false ? ' (no creds)' : ''}
                </option>
                <option value="claude">
                  Claude Code{agentCredentials.claude === false ? ' (no creds)' : ''}
                </option>
                <option value="codex">
                  Codex{agentCredentials.codex === false ? ' (no creds)' : ''}
                </option>
              </select>
              <div className="flex items-center gap-1.5">
                {agentSaving ? (
                  <span className="text-[9px] text-muted-foreground">saving...</span>
                ) : agentCredentials[selectedAgent] === true ? (
                  <span className="h-2 w-2 rounded-full bg-green-500" title="Credentials available on code-runtime" />
                ) : agentCredentials[selectedAgent] === false ? (
                  <span className="h-2 w-2 rounded-full bg-amber-500" title="No credentials — run CLI auth on the code-runtime host" />
                ) : (
                  <span className="h-2 w-2 rounded-full bg-gray-300" title="Credential status unknown — click refresh" />
                )}
                <button
                  type="button"
                  onClick={async () => {
                    try {
                      const res = await apiClient.post('/api/v1/developer-worker/agents/refresh-credentials');
                      const agents = Array.isArray(res.data?.agents) ? res.data.agents : [];
                      const creds: Record<string, boolean> = {};
                      for (const a of agents) {
                        if (a?.id) creds[a.id] = Boolean(a.credentialsAvailable);
                      }
                      setAgentCredentials(creds);
                    } catch { /* best-effort */ }
                  }}
                  className="rounded-md border border-border bg-card px-1.5 py-0.5 text-[9px] font-medium text-muted-foreground hover:bg-secondary/60 transition-colors"
                  title="Re-scan credentials on code-runtime (after CLI login)"
                >
                  <RefreshCw className="inline h-2.5 w-2.5" />
                </button>
              </div>
            </div>

            {/* Agent credential auth prompt */}
            {agentCredentials[selectedAgent] === false && (
              <div className="mb-3 rounded-lg border border-amber-200 bg-amber-50/60 px-3 py-2.5">
                <p className="text-xs font-medium text-amber-900 mb-1.5">
                  {selectedAgent === 'claude' ? 'Claude Code' : selectedAgent === 'codex' ? 'Codex' : 'OpenCode'} needs authentication
                </p>
                <p className="text-[11px] text-amber-800/80 mb-2">
                  Run this on the code-runtime host, then click refresh:
                </p>
                <div className="flex items-center gap-1.5">
                  <code className="flex-1 rounded-md bg-amber-100/80 px-2 py-1 text-[11px] font-mono text-amber-900 select-all">
                    {selectedAgent === 'claude'
                      ? 'claude auth login'
                      : selectedAgent === 'codex'
                        ? 'codex auth login'
                        : 'opencode auth login'}
                  </code>
                  <button
                    type="button"
                    onClick={() => {
                      const cmd = selectedAgent === 'claude'
                        ? 'claude auth login'
                        : selectedAgent === 'codex'
                          ? 'codex auth login'
                          : 'opencode auth login';
                      navigator.clipboard?.writeText(cmd).catch(() => {});
                    }}
                    className="shrink-0 rounded-md border border-amber-300 bg-amber-100 px-2 py-1 text-[10px] font-medium text-amber-800 hover:bg-amber-200 transition-colors"
                    title="Copy command"
                  >
                    Copy
                  </button>
                  <button
                    type="button"
                    onClick={async () => {
                      try {
                        const res = await apiClient.post('/api/v1/developer-worker/agents/refresh-credentials');
                        const agents = Array.isArray(res.data?.agents) ? res.data.agents : [];
                        const creds: Record<string, boolean> = {};
                        for (const a of agents) {
                          if (a?.id) creds[a.id] = Boolean(a.credentialsAvailable);
                        }
                        setAgentCredentials(creds);
                      } catch { /* best-effort */ }
                    }}
                    className="shrink-0 rounded-md border border-amber-300 bg-amber-100 px-2 py-1 text-[10px] font-medium text-amber-800 hover:bg-amber-200 transition-colors"
                    title="Check if credentials are now available"
                  >
                    <RefreshCw className="inline h-2.5 w-2.5 mr-0.5" />
                    Refresh
                  </button>
                </div>
                <p className="mt-1.5 text-[10px] text-amber-700/70">
                  Or extract existing tokens: <code className="bg-amber-100/80 px-1 rounded text-[10px]">code-runtime credentials extract-env --export</code>
                </p>
              </div>
            )}

            {/* Choreo pipeline step indicator */}
            {handoffTask ? (
              <div className="mb-3 rounded-lg border border-indigo-200 bg-indigo-50/50 px-3 py-2">
                <div className="mb-1.5 flex items-center justify-between">
                  <p className="text-xs font-medium text-foreground truncate max-w-[70%]">
                    {handoffTask.summary}
                  </p>
                  <span className="rounded-full bg-indigo-100 px-1.5 py-0.5 text-[9px] font-semibold text-indigo-700 uppercase">executing</span>
                </div>
                <p className="text-[10px] text-muted-foreground mb-2">Task {handoffTask.task_id?.slice(0, 8)}...</p>
                {/* Pipeline steps */}
                <div className="flex items-center gap-1">
                  {['load', 'agent', 'session', 'bootstrap', 'execute', 'finalize'].map((step, i) => (
                    <div key={step} className="flex items-center gap-1">
                      {i > 0 && <div className="h-px w-2 bg-indigo-200" />}
                      <div className={cn(
                        "rounded-full px-1.5 py-0.5 text-[8px] font-medium uppercase",
                        i < 4 ? "bg-indigo-200 text-indigo-800" : "bg-indigo-100 text-indigo-400"
                      )}>
                        {step}
                      </div>
                    </div>
                  ))}
                </div>
                <button
                  onClick={() => setHandoffNonce((value) => value + 1)}
                  className="mt-2 w-full rounded-lg border border-border bg-card px-2.5 py-1 text-xs font-medium text-foreground hover:bg-secondary/60 transition-colors"
                >
                  Send to Worker
                </button>
              </div>
            ) : (
              <div className="mb-3 flex flex-col gap-1 rounded-lg border border-border bg-secondary/20 px-3 py-2">
                <p className="text-xs text-muted-foreground">
                  No task in executing lane. Choreo auto-dispatches pending tasks.
                </p>
                <p className="text-[10px] text-muted-foreground/70">
                  Agent: <span className="font-medium text-foreground">{selectedAgent}</span> — tasks from Linear and communication channels are auto-executed.
                </p>
              </div>
            )}

            <div className="h-[min(50vh,480px)]">
              <DeveloperWorker
                chatSessionId={developerChatSessionId}
                embedded
                autoStart={Boolean(handoffTask)}
                handoffTask={handoffTask}
                handoffNonce={handoffNonce}
              />
            </div>
          </div>
        </div>
      </>
    );
  }

  if (isGrowthOps) {
    const runStateLabel = !growthWorkerEnabled ? 'Disabled' : growthActivity?.has_activity ? 'Running' : 'Idle';
    const queueByStatus = growthActivity?.queue?.by_status || {};

    return (
      <>
        <div ref={panelRef} className={growthPanelClassName}>
          <div className="flex items-center justify-between border-b border-border bg-card px-4 py-3">
            <div className="flex items-center gap-2">
              <div className={cn('h-2 w-2 rounded-full', growthActivity?.has_activity ? 'bg-emerald-500 animate-pulse' : 'bg-indigo-500')} />
              <span className="text-sm font-semibold text-foreground">Growth Worker</span>
            </div>
            <div
              className={cn(
                'rounded-full border px-2 py-0.5 text-[11px] font-medium',
                growthActivity?.has_activity
                  ? 'border-emerald-300 bg-white text-emerald-700 dark:border-emerald-700 dark:bg-card dark:text-emerald-300'
                  : 'border-border bg-white text-muted-foreground dark:bg-card'
              )}
            >
              Worker {runStateLabel}
            </div>
            <div className="flex items-center gap-2">
              <button
                onClick={() => fetchGrowthStatus(true)}
                disabled={refreshing}
                className="p-1.5 rounded-xl border border-border bg-white hover:bg-secondary/30 transition-colors disabled:opacity-50 dark:bg-card"
                title="Refresh growth worker"
              >
                <RefreshCw className={cn('w-4 h-4 text-muted-foreground', refreshing && 'animate-spin')} />
              </button>
              {!isScreen ? (
                <button
                  onClick={onClose}
                  className="p-1.5 rounded-xl border border-border bg-white hover:bg-secondary/30 transition-colors dark:bg-card"
                  title="Close"
                >
                  <X className="w-4 h-4 text-muted-foreground" />
                </button>
              ) : null}
            </div>
          </div>
          <div className="flex h-[calc(100%-49px)] min-h-0 flex-col p-3">
            <div className="mb-3 flex justify-center">
              <div className="max-w-full overflow-x-auto [-webkit-overflow-scrolling:touch] [touch-action:pan-x]">
                <div className="inline-flex min-w-max items-center rounded-xl border border-border bg-white p-1 dark:bg-card">
                {growthTabs.map(({ id: tabId, label, workerKey }) => {
                  const tabActionable = workerKey ? isWorkerActionable(workerKey) : growthWorkerEnabled;
                  return (
                  <button
                    key={tabId}
                    type="button"
                    onClick={() => {
                      if (!tabActionable) return;
                      setGrowthWorkerTab(tabId);
                    }}
                    disabled={!tabActionable}
                    className={cn(
                      'rounded-lg px-3 py-1.5 text-xs font-medium whitespace-nowrap transition-colors inline-flex items-center gap-1.5 disabled:cursor-not-allowed disabled:opacity-55',
                      growthWorkerTab === tabId
                        ? 'bg-white text-foreground shadow-sm border border-border dark:bg-card'
                        : 'text-muted-foreground hover:text-foreground hover:bg-secondary/20'
                    )}
                  >
                    {label}
                    {workerKey && getWorker(workerKey)?.is_preview ? (
                      <span className="rounded-full border border-amber-300 bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-amber-700">
                        Preview
                      </span>
                    ) : null}
                  </button>
                )})}
                </div>
              </div>
            </div>

            <div className="min-h-0 flex-1 overflow-hidden rounded-lg border border-border bg-white dark:bg-card">
              {!growthWorkerEnabled ? (
                <div className="flex h-full items-center justify-center px-4 text-center text-sm text-muted-foreground">
                  {growthWorkerPreview
                    ? 'Growth Worker is in preview mode for this workspace.'
                    : 'Growth Worker is disabled by platform controls.'}
                </div>
              ) : null}
              {growthWorkerEnabled && growthWorkerTab === 'overview' ? (
                <div className="flex h-full min-h-0 flex-col">
                  <div className="min-h-0 flex-1 overflow-auto p-3 [touch-action:pan-y] [overscroll-behavior:contain] [-webkit-overflow-scrolling:touch]">
                    <GrowthOverview compact />
                  </div>
                  <details className="border-t border-border bg-white dark:bg-card">
                    <summary className="cursor-pointer list-none px-3 py-2 text-xs font-semibold text-foreground">
                      Diagnostics (raw queue states)
                    </summary>
                    <div className="grid grid-cols-2 gap-2 px-3 pb-3 text-[11px] text-muted-foreground sm:grid-cols-3">
                      <div>pending: {queueByStatus.pending || 0}</div>
                      <div>leased: {queueByStatus.leased || 0}</div>
                      <div>running: {queueByStatus.running || 0}</div>
                      <div>completed: {queueByStatus.completed || 0}</div>
                      <div>failed: {queueByStatus.failed || 0}</div>
                      <div>cancelled: {(queueByStatus.cancelled || queueByStatus.canceled || 0)}</div>
                    </div>
                  </details>
                </div>
              ) : null}

              {growthWorkerEnabled && growthWorkerTab === 'radar' ? (
                <div className="h-full overflow-auto bg-white p-3 [touch-action:pan-y] [overscroll-behavior:contain] [-webkit-overflow-scrolling:touch] dark:bg-card">
                  <DemandRadar compact />
                </div>
              ) : null}

              {growthWorkerEnabled && growthWorkerTab === 'simulation' ? (
                <div className="h-full overflow-auto bg-white p-3 [touch-action:pan-y] [overscroll-behavior:contain] [-webkit-overflow-scrolling:touch] dark:bg-card">
                  <ExperimentLab compact />
                </div>
              ) : null}

              {growthWorkerEnabled && growthWorkerTab === 'leads' ? (
                <div className="h-full overflow-auto bg-white p-3 [touch-action:pan-y] [overscroll-behavior:contain] [-webkit-overflow-scrolling:touch] dark:bg-card">
                  <LeadDiscovery compact />
                </div>
              ) : null}

              {growthWorkerEnabled && growthWorkerTab === 'playbook' ? (
                <div className="h-full overflow-auto bg-white p-3 [touch-action:pan-y] [overscroll-behavior:contain] [-webkit-overflow-scrolling:touch] dark:bg-card">
                  <PlaybookBuilder compact />
                </div>
              ) : null}
            </div>
          </div>
        </div>
      </>
    );
  }

  const effectiveIngestionStatus = ingestionStatus ?? EMPTY_INGESTION_STATUS;
  const isExecuting = !!status?.currently_executing;
  const hasQueued = (status?.tasks_queued ?? 0) > 0;
  const leaseCountdown = formatTimeRemaining(status?.currently_executing?.lease_expires_at);
  const runnableCount = status?.tasks_runnable ?? 0;
  const executionStatus = isExecuting
    ? 'Executing'
    : runnableCount > 0
      ? 'Idle (work pending)'
      : 'Idle';
  const executionTone = isExecuting
    ? 'text-green-600'
    : runnableCount > 0
      ? 'text-amber-600'
      : 'text-muted-foreground';
  const workerRunning = status?.worker_running ?? false;
  const workerTone = workerRunning ? 'text-green-600' : 'text-red-600';
  const workerLastTick = status?.worker_last_tick ? formatTimeAgo(status.worker_last_tick) : 'unknown';
  const orchestratorLabel =
    status?.orchestrator === 'choreo'
      ? 'Choreo Worker'
      : status?.orchestrator === 'legacy'
        ? 'Legacy Worker'
        : 'Worker';
  const hasLiveView = Boolean(
    status?.live_view_enabled &&
    status?.novnc_url &&
    status?.currently_executing &&
    status?.currently_executing?.execution_mode === 'browser'
  );

  // Check if current task supports timeline view (timeline-first task types)
  const currentTaskType = status?.currently_executing?.task_type;
  const supportsTimeline =
    currentTaskType === 'bank_transaction' ||
    currentTaskType === 'bookkeeping' ||
    currentTaskType === 'reconciliation';

	  return (
	    <>
	      {/* Popover */}
	      <div ref={panelRef} className={unifiedPanelClassName}>
	        {/* Header with Tabs */}
	        <div className="px-4 py-3 border-b border-border bg-card">
	          <div className="flex items-center justify-between mb-2">
	            <div className="flex items-center gap-2">
	              <div className={cn(
	                "w-2 h-2 rounded-full",
	                activeTab === 'ingestion'
                    ? (
                      effectiveIngestionStatus.tasks_executing
                        ? "bg-green-500 animate-pulse"
                        : effectiveIngestionStatus.tasks_queued > 0
                          ? "bg-yellow-500"
                          : "bg-gray-400"
                    )
	                  : activeTab === 'research'
	                    ? (isExecuting ? "bg-green-500 animate-pulse" : hasQueued ? "bg-yellow-500" : "bg-gray-400")
	                    : activeTab === 'bookkeeper'
	                      ? (bookkeeperStatus?.worker_running ? "bg-green-500 animate-pulse" : "bg-gray-400")
	                      : activeTab === 'daily_brief'
	                        ? (effectiveIngestionStatus.finance_memory?.daily_brief_worker?.worker_running ? 'bg-green-500 animate-pulse' : 'bg-gray-400')
	                        : (effectiveIngestionStatus.finance_memory?.finance_pulse_worker?.worker_running ? 'bg-green-500 animate-pulse' : 'bg-gray-400')
	              )} />
		              <span className="text-sm font-semibold text-foreground">Finance Worker</span>
	            </div>
	            <div className="flex items-center gap-1">
	              <button
	                onClick={() => {
                    if (activeTab === 'ingestion') {
                      setIngestionLoading(true);
                      fetchIngestionStatus(true);
                    } else if (activeTab === 'research') {
                      setLoading(true);
                      fetchStatus(true);
                    } else if (activeTab === 'daily_brief') {
                      void fetchNamedFinanceWorkerStatus('daily-brief', true);
                    } else if (activeTab === 'finance_pulse') {
                      void Promise.all([
                        fetchNamedFinanceWorkerStatus('pulse', true),
                        fetchNamedFinanceWorkerStatus('memory-projection', false),
                      ]);
                    } else {
                      setBookkeeperLoading(true);
                      fetchBookkeeperStatus(true);
                    }
	                }}
	                disabled={refreshing}
	                className="p-1.5 rounded-xl border border-border bg-card hover:bg-secondary/60 transition-colors disabled:opacity-50"
	                title="Refresh status"
	              >
	                <RefreshCw className={cn("w-4 h-4 text-muted-foreground", refreshing && "animate-spin")} />
	              </button>
	              {!isScreen ? (
	                <button
	                  onClick={onClose}
	                  className="p-1.5 rounded-xl border border-border bg-card hover:bg-secondary/60 transition-colors"
	                >
	                  <X className="w-4 h-4 text-muted-foreground" />
	                </button>
	              ) : null}
	            </div>
	          </div>
	          <div className="flex gap-1 rounded-xl border border-border bg-card p-1">
	            <button
	              onClick={() => setActiveTab('daily_brief')}
	              className={cn(
	                "flex-1 px-3 py-1.5 text-xs font-medium rounded-lg transition-colors",
	                activeTab === 'daily_brief'
	                  ? "bg-[hsl(var(--accent,28_30%_95%))] text-foreground ring-1 ring-[hsl(var(--primary,28_41%_63%)/0.25)]"
	                  : "text-muted-foreground hover:text-foreground hover:bg-secondary/50"
	              )}
	            >
	              Brief
	            </button>
	            <button
	              onClick={() => setActiveTab('ingestion')}
	              className={cn(
	                "flex-1 px-3 py-1.5 text-xs font-medium rounded-lg transition-colors",
	                activeTab === 'ingestion'
	                  ? "bg-[hsl(var(--accent,28_30%_95%))] text-foreground ring-1 ring-[hsl(var(--primary,28_41%_63%)/0.25)]"
	                  : "text-muted-foreground hover:text-foreground hover:bg-secondary/50"
	              )}
	            >
	              Ingestion
	            </button>
	            <button
	              onClick={() => setActiveTab('research')}
	              className={cn(
	                "flex-1 px-3 py-1.5 text-xs font-medium rounded-lg transition-colors",
	                activeTab === 'research'
	                  ? "bg-[hsl(var(--accent,28_30%_95%))] text-foreground ring-1 ring-[hsl(var(--primary,28_41%_63%)/0.25)]"
	                  : "text-muted-foreground hover:text-foreground hover:bg-secondary/50"
	              )}
	            >
	              Research
	            </button>
	            <button
	              onClick={() => setActiveTab('bookkeeper')}
	              className={cn(
	                "flex-1 px-3 py-1.5 text-xs font-medium rounded-lg transition-colors",
	                activeTab === 'bookkeeper'
	                  ? "bg-[hsl(var(--accent,28_30%_95%))] text-foreground ring-1 ring-[hsl(var(--primary,28_41%_63%)/0.25)]"
	                  : "text-muted-foreground hover:text-foreground hover:bg-secondary/50"
	              )}
	            >
	              Bookkeeper
	            </button>
	            <button
	              onClick={() => setActiveTab('finance_pulse')}
	              className={cn(
	                "flex-1 px-3 py-1.5 text-xs font-medium rounded-lg transition-colors",
	                activeTab === 'finance_pulse'
	                  ? "bg-[hsl(var(--accent,28_30%_95%))] text-foreground ring-1 ring-[hsl(var(--primary,28_41%_63%)/0.25)]"
	                  : "text-muted-foreground hover:text-foreground hover:bg-secondary/50"
	              )}
	            >
	              Pulse
	            </button>
	          </div>
	        </div>

        {/* Ingestion Tab Content */}
        {activeTab === 'ingestion' && (
          <>
            {ingestionLoading && !ingestionStatus ? (
              <div className="p-8 text-center text-muted-foreground">
                <RefreshCw className="w-6 h-6 animate-spin mx-auto mb-2" />
                <span className="text-sm">Loading ingestion status...</span>
              </div>
            ) : (
              <div className="max-h-[70vh] overflow-y-auto">
                {ingestionError && (
                  <div className="px-4 pt-3">
                    <div className="rounded-lg border border-red-200 bg-red-50/60 px-3 py-2 text-xs text-red-700">
                      {ingestionError}
                    </div>
                  </div>
                )}
                <div className="p-4 grid grid-cols-4 gap-2">
                  <div className="text-center p-2 rounded-lg border border-yellow-200 bg-yellow-100/40">
                    <div className="text-xl font-bold text-yellow-700">{effectiveIngestionStatus.tasks_queued}</div>
                    <div className="text-[10px] text-yellow-800/70 uppercase font-medium">Queued</div>
                  </div>
                  <div className="text-center p-2 rounded-lg border border-primary/25 bg-[hsl(var(--accent,28_30%_95%))]">
                    <div className="text-xl font-bold text-primary">{effectiveIngestionStatus.tasks_executing}</div>
                    <div className="text-[10px] text-primary/70 uppercase font-medium">Executing</div>
                  </div>
                  <div className="text-center p-2 rounded-lg border border-emerald-200 bg-emerald-100/35">
                    <div className="text-xl font-bold text-emerald-700">{effectiveIngestionStatus.tasks_ingested}</div>
                    <div className="text-[10px] text-emerald-800/70 uppercase font-medium">Ingested</div>
                  </div>
                  <div className="text-center p-2 rounded-lg border border-red-200 bg-red-100/35">
                    <div className="text-xl font-bold text-red-700">{effectiveIngestionStatus.tasks_failed}</div>
                    <div className="text-[10px] text-red-800/70 uppercase font-medium">Failed</div>
                  </div>
                </div>

                <div className="px-4 pb-3">
                  <div className="text-[10px] font-medium text-muted-foreground uppercase mb-2">Diagnostics</div>
                  <div className="space-y-2">
                    <div className="flex items-center justify-between gap-3 p-2 bg-secondary/20 rounded-lg">
                      <div className="flex items-center gap-2 min-w-0">
                        <RefreshCw className={cn("w-3.5 h-3.5", effectiveIngestionStatus.worker_running ? 'text-green-600' : 'text-red-600')} />
                        <div className="min-w-0">
                          <div className="text-[10px] text-muted-foreground uppercase">
                            {effectiveIngestionStatus.orchestrator === 'choreo'
                              ? 'Choreo Worker'
                              : effectiveIngestionStatus.orchestrator === 'legacy'
                                ? 'Legacy Worker'
                                : 'Worker'}
                          </div>
                          <div className="text-xs font-medium text-foreground truncate">
                            Last heartbeat {effectiveIngestionStatus.worker_last_heartbeat ? formatTimeAgo(effectiveIngestionStatus.worker_last_heartbeat) : 'unknown'}
                          </div>
                        </div>
                      </div>
                      <span className={cn("text-xs font-semibold", effectiveIngestionStatus.worker_running ? 'text-green-600' : 'text-red-600')}>
                        {effectiveIngestionStatus.worker_running ? 'Running' : 'Stopped'}
                      </span>
                    </div>

                    {effectiveIngestionStatus.worker_last_error && (
                      <div className="flex items-center justify-between gap-3 p-2 bg-red-50/60 dark:bg-red-950/20 rounded-lg">
                        <div className="flex items-center gap-2 min-w-0">
                          <AlertTriangle className="w-3.5 h-3.5 text-red-600" />
                          <div className="min-w-0">
                            <div className="text-[10px] text-red-500 uppercase">Last Worker Error</div>
                            <div className="text-xs font-medium text-red-700 truncate">
                              {effectiveIngestionStatus.worker_last_error}
                            </div>
                          </div>
                        </div>
                        <span className="text-[10px] text-red-500">Check logs</span>
                      </div>
                    )}

                    <div className="flex items-center justify-between gap-3 p-2 bg-secondary/20 rounded-lg">
                      <div className="flex items-center gap-2 min-w-0">
                        <Play className={cn("w-3.5 h-3.5", effectiveIngestionStatus.currently_executing ? 'text-primary' : 'text-muted-foreground')} />
                        <div className="min-w-0">
                          <div className="text-[10px] text-muted-foreground uppercase">Execution</div>
                          <div className="text-xs font-medium text-foreground truncate">
                            {effectiveIngestionStatus.currently_executing
                              ? `Task ${String(effectiveIngestionStatus.currently_executing.task_id || '').slice(0, 8)}...`
                              : 'No active run'}
                          </div>
                        </div>
                      </div>
                      <div className="text-right">
                        <div className={cn("text-xs font-semibold", effectiveIngestionStatus.currently_executing ? 'text-primary' : 'text-muted-foreground')}>
                          {effectiveIngestionStatus.currently_executing ? 'Executing' : 'Idle'}
                        </div>
                        <div className="text-[10px] text-muted-foreground">
                          {effectiveIngestionStatus.currently_executing
                            ? `Attempt #${effectiveIngestionStatus.currently_executing.attempt || 0}`
                            : `${effectiveIngestionStatus.tasks_queued} queued`}
                        </div>
                      </div>
                    </div>
                  </div>
                </div>

                {!effectiveIngestionStatus.currently_executing && effectiveIngestionStatus.tasks_queued === 0 && effectiveIngestionStatus.tasks_ingested === 0 && effectiveIngestionStatus.tasks_failed === 0 && (
                  <div className="px-4 pb-4 text-center text-muted-foreground">
                    <div className="w-12 h-12 mx-auto mb-2 rounded-full bg-gray-100 flex items-center justify-center">
                      <Search className="w-6 h-6 text-gray-400" />
                    </div>
                    <p className="text-sm font-medium">No tasks in ingestion queue</p>
                    <p className="text-xs mt-1">Ingestion starts when reconciliation begins</p>
                  </div>
                )}
              </div>
            )}
          </>
        )}

        {/* Research Tab Content */}
        {activeTab === 'research' && (
          <>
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
	              <div className="text-center p-2 rounded-lg border border-yellow-200 bg-yellow-100/40">
	                <div className="text-xl font-bold text-yellow-700">{status.tasks_queued}</div>
	                <div className="text-[10px] text-yellow-800/70 uppercase font-medium">Queued</div>
	              </div>
	              <div className="text-center p-2 rounded-lg border border-primary/25 bg-[hsl(var(--accent,28_30%_95%))]">
	                <div className="text-xl font-bold text-primary">{status.tasks_executing}</div>
	                <div className="text-[10px] text-primary/70 uppercase font-medium">Executing</div>
	              </div>
	              <button
	                onClick={() => status.tasks_researched > 0 && setViewMode('researched')}
	                disabled={status.tasks_researched === 0}
	                className={cn(
	                  "text-center p-2 rounded-lg border border-emerald-200 bg-emerald-100/35 transition-colors",
	                  status.tasks_researched > 0 && "hover:bg-emerald-100/55 hover:border-emerald-300 cursor-pointer"
	                )}
	              >
	                <div className="text-xl font-bold text-emerald-700">{status.tasks_researched}</div>
	                <div className="text-[10px] text-emerald-800/70 uppercase font-medium">Researched</div>
	              </button>
	              <button
	                onClick={() => status.tasks_failed > 0 && setViewMode('failed')}
	                disabled={status.tasks_failed === 0}
	                className={cn(
	                  "text-center p-2 rounded-lg border border-red-200 bg-red-100/35 transition-colors",
	                  status.tasks_failed > 0 && "hover:bg-red-100/55 hover:border-red-300 cursor-pointer"
	                )}
	              >
	                <div className="text-xl font-bold text-red-700">{status.tasks_failed}</div>
	                <div className="text-[10px] text-red-800/70 uppercase font-medium">Failed</div>
	              </button>
	            </div>

            {/* Diagnostics */}
            <div className="px-4 pb-3">
              <div className="text-[10px] font-medium text-muted-foreground uppercase mb-2">Diagnostics</div>
              <div className="space-y-2">
                <div className="flex items-center justify-between gap-3 p-2 bg-secondary/20 rounded-lg">
                  <div className="flex items-center gap-2 min-w-0">
                    <RefreshCw className={cn("w-3.5 h-3.5", workerTone)} />
                    <div className="min-w-0">
	                      <div className="text-[10px] text-muted-foreground uppercase">{orchestratorLabel}</div>
                      <div className="text-xs font-medium text-foreground truncate">
                        Last tick {workerLastTick}
                      </div>
                    </div>
                  </div>
                  <span className={cn("text-xs font-semibold", workerTone)}>
                    {workerRunning ? 'Running' : 'Stopped'}
                  </span>
                </div>

                {status?.worker_last_error && (
                  <div className="flex items-center justify-between gap-3 p-2 bg-red-50/60 dark:bg-red-950/20 rounded-lg">
                    <div className="flex items-center gap-2 min-w-0">
                      <AlertTriangle className="w-3.5 h-3.5 text-red-600" />
                      <div className="min-w-0">
                        <div className="text-[10px] text-red-500 uppercase">Last Worker Error</div>
                        <div className="text-xs font-medium text-red-700 truncate">
                          {status.worker_last_error}
                        </div>
                      </div>
                    </div>
                    <span className="text-[10px] text-red-500">Check logs</span>
                  </div>
                )}

                <div className="flex items-center justify-between gap-3 p-2 bg-secondary/20 rounded-lg">
                  <div className="flex items-center gap-2 min-w-0">
                    <Play className={cn("w-3.5 h-3.5", executionTone)} />
                    <div className="min-w-0">
                      <div className="text-[10px] text-muted-foreground uppercase">Execution</div>
                      <div className="text-xs font-medium text-foreground truncate">
                        {isExecuting ? status?.currently_executing?.summary : 'No active lease'}
                      </div>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      onClick={() => setShowLiveView((prev) => !prev)}
                      disabled={!hasLiveView}
                      className={cn(
                        "p-1 rounded-md transition-colors",
                        hasLiveView
                          ? "text-muted-foreground hover:text-foreground hover:bg-secondary/60"
                          : "text-muted-foreground/40 cursor-not-allowed"
                      )}
                      title={!isExecuting
                        ? 'No active lease'
                        : hasLiveView
                        ? (showLiveView
                          ? (supportsTimeline ? 'Hide timeline' : 'Hide live view')
                          : (supportsTimeline ? 'Show timeline' : 'Show live view'))
                        : (supportsTimeline ? 'Timeline unavailable' : 'Live view unavailable')}
                    >
                      {supportsTimeline ? (
                        <Terminal className="w-4 h-4" />
                      ) : (
                        <Eye className="w-4 h-4" />
                      )}
                    </button>
                    <div className="text-right">
                      <div className={cn("text-xs font-semibold", executionTone)}>{executionStatus}</div>
                      <div className="text-[10px] text-muted-foreground">
                        {isExecuting
                          ? (leaseCountdown ? `Lease ${leaseCountdown}` : 'Lease active')
                          : runnableCount > 0
                            ? `${runnableCount} runnable`
                            : 'Idle'}
                      </div>
                    </div>
                  </div>
                </div>

                {/* Never show a stale noVNC iframe when there's no active lease. */}
                {isExecuting && showLiveView && hasLiveView && status?.novnc_url && !supportsTimeline && (
                  <div className="rounded-xl border border-border overflow-hidden bg-black">
                    <iframe
                      title="Live browser view"
                      src={status.novnc_url}
                      className="w-full h-64"
                      loading="lazy"
                      allow="fullscreen"
                    />
                  </div>
                )}
              </div>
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
	                    className="text-xs text-primary hover:underline flex items-center gap-1"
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
                          {selectedTask.confidence_score !== null ? `${(selectedTask.confidence_score * 100).toFixed(0)}%` : 'N/A'}
                        </span>
                      </div>

	                    {/* Context Gathered */}
	                      {selectedTask.context_gathered && (
	                        <div className="p-2 rounded border border-primary/15 bg-[hsl(var(--accent,28_30%_95%))]">
	                          <div className="text-xs font-medium text-primary mb-1 flex items-center gap-1">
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
                      {['pending', 'leased', 'failed'].includes(selectedTask.status) ? (
                        <div className="pt-2 border-t border-border/50 space-y-2">
                          <button
                            onClick={() => resetTask(selectedTask.id, { resetAttempts: true, resetConfidence: true })}
                            disabled={resettingTask === selectedTask.id}
                            className="w-full flex items-center justify-center gap-2 px-3 py-2 bg-amber-100 hover:bg-amber-200 text-amber-700 rounded-lg text-xs font-medium transition-colors disabled:opacity-50"
                          >
                            <RefreshCw className={cn("w-3 h-3", resettingTask === selectedTask.id && "animate-spin")} />
                            {resettingTask === selectedTask.id ? 'Resetting...' : 'Reset & Re-queue for Research'}
                          </button>
                          <p className="text-[10px] text-muted-foreground text-center">
                            Resets attempt count and re-queues task for research.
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
                              {task.confidence_score !== null ? `${(task.confidence_score * 100).toFixed(0)}%` : 'N/A'}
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
                        <button
                          onClick={() => resetTask(task.id, { resetAttempts: true, resetConfidence: true })}
                          disabled={resettingTask === task.id}
                          className="w-full flex items-center justify-center gap-1 px-2 py-1.5 mt-2 bg-amber-100 hover:bg-amber-200 text-amber-700 rounded text-[10px] font-medium transition-colors disabled:opacity-50"
                        >
                          <RefreshCw className={cn("w-3 h-3", resettingTask === task.id && "animate-spin")} />
                          {resettingTask === task.id ? 'Resetting...' : 'Reset & Re-queue'}
                        </button>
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
                        {task.confidence_score !== null ? `${(task.confidence_score * 100).toFixed(0)}%` : 'N/A'}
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
                          {task.confidence_score !== null ? `${(task.confidence_score * 100).toFixed(0)}%` : 'N/A'}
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
          </>
        )}

            {/* Bookkeeper Tab Content */}
	        {activeTab === 'bookkeeper' && (
	          <>
            {bookkeeperLoading && !bookkeeperStatus ? (
              <div className="p-8 text-center text-muted-foreground">
                <RefreshCw className="w-6 h-6 animate-spin mx-auto mb-2" />
                <span className="text-sm">Loading bookkeeper status...</span>
              </div>
            ) : bookkeeperError ? (
              <div className="p-8 text-center text-red-500">
                <span className="text-sm">{bookkeeperError}</span>
              </div>
            ) : bookkeeperStatus ? (
	              <div className="max-h-[70vh] overflow-y-auto">
	                {/* Stats Grid */}
	                <div className="p-4 grid grid-cols-4 gap-2">
	                  <div className="text-center p-2 rounded-lg border border-yellow-200 bg-yellow-100/40">
	                    <div className="text-xl font-bold text-yellow-700">{bookkeeperStatus.tasks_pending}</div>
	                    <div className="text-[10px] text-yellow-800/70 uppercase font-medium">Pending</div>
	                  </div>
	                  <div className="text-center p-2 rounded-lg border border-primary/25 bg-[hsl(var(--accent,28_30%_95%))]">
	                    <div className="text-xl font-bold text-primary">{bookkeeperStatus.tasks_executing}</div>
	                    <div className="text-[10px] text-primary/70 uppercase font-medium">Executing</div>
	                  </div>
	                  <div className="text-center p-2 rounded-lg border border-emerald-200 bg-emerald-100/35">
	                    <div className="text-xl font-bold text-emerald-700">{bookkeeperStatus.tasks_booked}</div>
	                    <div className="text-[10px] text-emerald-800/70 uppercase font-medium">Booked</div>
	                  </div>
	                  <div className="text-center p-2 rounded-lg border border-red-200 bg-red-100/35">
	                    <div className="text-xl font-bold text-red-700">{bookkeeperStatus.tasks_failed}</div>
	                    <div className="text-[10px] text-red-800/70 uppercase font-medium">Failed</div>
	                  </div>
	                </div>

                {/* Diagnostics */}
                <div className="px-4 pb-3">
                  <div className="text-[10px] font-medium text-muted-foreground uppercase mb-2">Diagnostics</div>
                  <div className="space-y-2">
                    <div className="flex items-center justify-between gap-3 p-2 bg-secondary/20 rounded-lg">
                      <div className="flex items-center gap-2 min-w-0">
                        <RefreshCw className={cn("w-3.5 h-3.5", bookkeeperStatus.worker_running ? 'text-green-600' : 'text-red-600')} />
                        <div className="min-w-0">
                          <div className="text-[10px] text-muted-foreground uppercase">
                            {bookkeeperStatus.orchestrator === 'choreo'
                              ? 'Choreo Worker'
                              : bookkeeperStatus.orchestrator === 'legacy'
                                ? 'Legacy Worker'
                                : 'Worker'}
                          </div>
                          <div className="text-xs font-medium text-foreground truncate">
                            Last heartbeat {bookkeeperStatus.worker_last_heartbeat ? formatTimeAgo(bookkeeperStatus.worker_last_heartbeat) : 'unknown'}
                          </div>
                        </div>
                      </div>
                      <span className={cn("text-xs font-semibold", bookkeeperStatus.worker_running ? 'text-green-600' : 'text-red-600')}>
                        {bookkeeperStatus.worker_running ? 'Running' : 'Stopped'}
                      </span>
                    </div>

                    {bookkeeperStatus.worker_last_error && (
                      <div className="flex items-center justify-between gap-3 p-2 bg-red-50/60 dark:bg-red-950/20 rounded-lg">
                        <div className="flex items-center gap-2 min-w-0">
                          <AlertTriangle className="w-3.5 h-3.5 text-red-600" />
                          <div className="min-w-0">
                            <div className="text-[10px] text-red-500 uppercase">Last Worker Error</div>
                            <div className="text-xs font-medium text-red-700 truncate">
                              {bookkeeperStatus.worker_last_error}
                            </div>
                          </div>
                        </div>
                        <span className="text-[10px] text-red-500">Check logs</span>
                      </div>
                    )}

	                    {bookkeeperStatus.currently_executing && (
	                      <div className="flex items-center justify-between gap-3 p-2 rounded-lg border border-primary/15 bg-[hsl(var(--accent,28_30%_95%))]">
	                        <div className="flex items-center gap-2 min-w-0">
	                          <Play className="w-3.5 h-3.5 text-primary" />
	                          <div className="min-w-0">
	                            <div className="text-[10px] text-primary/70 uppercase">Currently Executing</div>
	                            <div className="text-xs font-medium text-foreground truncate">
	                              Task {bookkeeperStatus.currently_executing.id.slice(0, 8)}...
	                            </div>
	                          </div>
	                        </div>
	                        <span className="text-xs text-primary">
	                          Attempt #{bookkeeperStatus.currently_executing.attempt_count}
	                        </span>
	                      </div>
	                    )}
                  </div>
                </div>

                {/* Queued Tasks */}
                {bookkeeperStatus.queued_tasks.length > 0 && (
                  <div className="px-4 pb-3">
                    <div className="flex items-center justify-between mb-2">
                      <div className="text-xs font-medium text-muted-foreground uppercase flex items-center gap-1">
                        <Clock className="w-3 h-3" />
                        Booking Queue
                      </div>
                      <span className="text-xs text-muted-foreground">{bookkeeperStatus.queued_tasks.length} tasks</span>
                    </div>
                    <div className="space-y-1">
                      {bookkeeperStatus.queued_tasks.slice(0, 5).map((task, index) => (
                        <div
                          key={task.id}
                          className="flex items-center gap-2 p-2 bg-secondary/30 rounded-lg"
                        >
                          <div className="flex items-center justify-center w-5 h-5 bg-yellow-100 text-yellow-600 rounded text-xs font-medium">
                            {index + 1}
                          </div>
                          <div className="flex-1 min-w-0">
                            <p className="text-xs font-medium text-foreground truncate">
                              Task {task.id.slice(0, 8)}...
                            </p>
                            <p className="text-[10px] text-muted-foreground">
                              {formatTimeAgo(task.created_at)}
                            </p>
                          </div>
                        </div>
                      ))}
                      {bookkeeperStatus.queued_tasks.length > 5 && (
                        <div className="text-center py-1">
                          <span className="text-[10px] text-muted-foreground">
                            +{bookkeeperStatus.queued_tasks.length - 5} more tasks
                          </span>
                        </div>
                      )}
                    </div>
                  </div>
                )}

                {/* Recent Bookings */}
                {bookkeeperStatus.recent_bookings.length > 0 && (
                  <div className="px-4 pb-4">
                    <div className="text-xs font-medium text-muted-foreground uppercase mb-2 flex items-center gap-1">
                      <CheckCircle className="w-3 h-3" />
                      Recent Bookings
                    </div>
                    <div className="space-y-1">
                      {bookkeeperStatus.recent_bookings.slice(0, 5).map((booking) => (
                        <div
                          key={booking.id}
                          className="flex items-center gap-2 p-2 bg-secondary/20 rounded-lg"
                        >
                          <CheckCircle className={cn("w-4 h-4 flex-shrink-0", booking.completed_at ? "text-green-500" : "text-yellow-500")} />
                          <div className="flex-1 min-w-0">
                            <p className="text-xs font-medium text-foreground truncate">
                              Task {booking.id.slice(0, 8)}...
                            </p>
                          </div>
                          <span className="text-[10px] text-muted-foreground">
                            {booking.completed_at ? formatTimeAgo(booking.completed_at) : 'In Progress'}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Empty State */}
                {!bookkeeperStatus.currently_executing && bookkeeperStatus.queued_tasks.length === 0 && bookkeeperStatus.recent_bookings.length === 0 && (
                  <div className="px-4 pb-4 text-center text-muted-foreground">
                    <div className="w-12 h-12 mx-auto mb-2 rounded-full bg-gray-100 flex items-center justify-center">
                      <CheckCircle className="w-6 h-6 text-gray-400" />
                    </div>
                    <p className="text-sm font-medium">No bookkeeper activity</p>
                    <p className="text-xs mt-1">Verified tasks will appear here for booking</p>
                  </div>
                )}
              </div>
            ) : (
              <div className="px-4 pb-4 text-center text-muted-foreground">
                <div className="w-12 h-12 mx-auto mb-2 rounded-full bg-gray-100 flex items-center justify-center">
                  <AlertTriangle className="w-6 h-6 text-gray-400" />
                </div>
                <p className="text-sm font-medium">Bookkeeper not available</p>
                <p className="text-xs mt-1">Bookkeeper worker may not be running</p>
              </div>
            )}
          </>
        )}

        {activeTab === 'daily_brief' && (
          <div className="max-h-[70vh] overflow-y-auto">
            <div className="p-4 grid grid-cols-2 gap-2">
              <div className="text-center p-3 rounded-lg border border-primary/25 bg-[hsl(var(--accent,28_30%_95%))]">
                <div className="text-lg font-bold text-primary capitalize">
                  {effectiveIngestionStatus.finance_memory?.daily_brief_worker?.status || 'idle'}
                </div>
                <div className="text-[10px] text-primary/70 uppercase font-medium">Status</div>
              </div>
              <div className="text-center p-3 rounded-lg border border-emerald-200 bg-emerald-100/35">
                <div className="text-lg font-bold text-emerald-700">
                  {effectiveIngestionStatus.finance_memory?.daily_brief_worker?.last_heartbeat
                    ? formatTimeAgo(effectiveIngestionStatus.finance_memory.daily_brief_worker.last_heartbeat)
                    : 'never'}
                </div>
                <div className="text-[10px] text-emerald-800/70 uppercase font-medium">Last refresh</div>
              </div>
            </div>
            <div className="px-4 pb-4 space-y-3">
              {activeProfile?.id && (
                <button
                  onClick={async () => {
                    if (!activeProfile?.id || briefRefreshing) return;
                    setBriefRefreshing(true);
                    try {
                      await financeMemoryApi.refreshDailyBrief(activeProfile.id);
                      void fetchNamedFinanceWorkerStatus('daily-brief', true);
                      financeMemoryApi.getKnowledgeSummary(activeProfile.id).then(setKnowledgeSummary).catch(() => {});
                      financeMemoryApi.getProfilePatterns(activeProfile.id, { limit: 5 }).then(r => setProfilePatterns(r.patterns || [])).catch(() => {});
                    } catch { /* silently fail */ }
                    setBriefRefreshing(false);
                  }}
                  disabled={briefRefreshing}
                  className="w-full py-2 px-3 rounded-lg border border-primary/30 bg-primary/5 hover:bg-primary/10 transition-colors text-sm font-medium text-primary flex items-center justify-center gap-2 disabled:opacity-50"
                >
                  <RefreshCw className={cn('w-3.5 h-3.5', briefRefreshing && 'animate-spin')} />
                  {briefRefreshing ? 'Refreshing...' : 'Refresh Daily Brief'}
                </button>
              )}
              <div className="rounded-lg bg-secondary/20 p-3">
                <div className="text-[10px] font-medium text-muted-foreground uppercase mb-2">Daily Brief Worker</div>
                <div className="flex items-center justify-between gap-3">
                  <div className="flex items-center gap-2 min-w-0">
                    <FileText className="w-3.5 h-3.5 text-primary" />
                    <div className="min-w-0">
                      <div className="text-sm font-medium text-foreground">{effectiveIngestionStatus.finance_memory?.daily_brief_worker?.name || 'Daily Brief'}</div>
                      <div className="text-xs text-muted-foreground truncate">
                        {effectiveIngestionStatus.finance_memory?.daily_brief_worker?.last_heartbeat
                          ? `Last heartbeat ${formatTimeAgo(effectiveIngestionStatus.finance_memory.daily_brief_worker.last_heartbeat)}`
                          : 'No heartbeat yet'}
                      </div>
                    </div>
                  </div>
                  <span className={cn('text-xs font-semibold capitalize', effectiveIngestionStatus.finance_memory?.daily_brief_worker?.worker_running ? 'text-green-600' : 'text-muted-foreground')}>
                    {effectiveIngestionStatus.finance_memory?.daily_brief_worker?.worker_running ? 'Running' : 'Idle'}
                  </span>
                </div>
              </div>
              <div className="rounded-lg bg-secondary/20 p-3">
                <div className="text-[10px] font-medium text-muted-foreground uppercase mb-2">Summary</div>
                <div className="text-sm text-foreground leading-relaxed">
                  {effectiveIngestionStatus.finance_memory?.daily_brief_worker?.summary || 'No Daily Brief generated yet.'}
                </div>
              </div>
              {knowledgeSummary && knowledgeSummary.total_nodes > 0 && (
                <div className="rounded-lg bg-secondary/20 p-3">
                  <div className="text-[10px] font-medium text-muted-foreground uppercase mb-2">Knowledge Graph</div>
                  <div className="grid grid-cols-2 gap-2 mb-2">
                    <div className="text-center p-2 rounded bg-background/60">
                      <div className="text-base font-bold text-foreground">{knowledgeSummary.total_nodes}</div>
                      <div className="text-[9px] text-muted-foreground uppercase">Nodes</div>
                    </div>
                    <div className="text-center p-2 rounded bg-background/60">
                      <div className="text-base font-bold text-foreground">{knowledgeSummary.total_edges}</div>
                      <div className="text-[9px] text-muted-foreground uppercase">Edges</div>
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {Object.entries(knowledgeSummary.node_types || {}).filter(([k]) => k !== 'BusinessProfile').map(([type, count]) => (
                      <span key={type} className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] bg-primary/10 text-primary/80 font-medium">
                        {type} <span className="opacity-60">{count}</span>
                      </span>
                    ))}
                  </div>
                </div>
              )}
              {profilePatterns.length > 0 && (
                <div className="rounded-lg bg-secondary/20 p-3">
                  <div className="text-[10px] font-medium text-muted-foreground uppercase mb-2">Learned Patterns</div>
                  <div className="space-y-2">
                    {profilePatterns.map((pattern) => (
                      <div key={pattern.id} className="flex items-start gap-2 p-2 rounded bg-background/60">
                        <Brain className="w-3.5 h-3.5 text-primary mt-0.5 shrink-0" />
                        <div className="min-w-0 flex-1">
                          <div className="text-xs font-medium text-foreground leading-tight">{pattern.summary}</div>
                          <div className="flex items-center gap-2 mt-1">
                            <span className="text-[10px] text-muted-foreground">{pattern.pattern_type}/{pattern.pattern_key}</span>
                            <span className="text-[10px] text-emerald-600 font-medium">{Math.round((pattern.confidence || 0) * 100)}%</span>
                            <span className="text-[10px] text-muted-foreground">{pattern.evidence_count} obs</span>
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </div>
        )}

        {activeTab === 'finance_pulse' && (
          <div className="max-h-[70vh] overflow-y-auto">
            <div className="p-4 grid grid-cols-3 gap-2">
              <div className="text-center p-3 rounded-lg border border-primary/25 bg-[hsl(var(--accent,28_30%_95%))]">
                <div className="text-lg font-bold text-primary capitalize">
                  {effectiveIngestionStatus.finance_memory?.finance_pulse_worker?.status || 'idle'}
                </div>
                <div className="text-[10px] text-primary/70 uppercase font-medium">Status</div>
              </div>
              <div className="text-center p-3 rounded-lg border border-yellow-200 bg-yellow-100/40">
                <div className="text-lg font-bold text-yellow-700">
                  {effectiveIngestionStatus.finance_memory?.projection_queue?.pending || 0}
                </div>
                <div className="text-[10px] text-yellow-800/70 uppercase font-medium">Pending</div>
              </div>
              {(effectiveIngestionStatus.finance_memory?.projection_queue?.dead || 0) > 0 ? (
                <div className="text-center p-3 rounded-lg border border-red-200 bg-red-100/40">
                  <div className="text-lg font-bold text-red-700">
                    {effectiveIngestionStatus.finance_memory?.projection_queue?.dead || 0}
                  </div>
                  <div className="text-[10px] text-red-800/70 uppercase font-medium">Dead</div>
                </div>
              ) : (
              <div className="text-center p-3 rounded-lg border border-emerald-200 bg-emerald-100/35">
                <div className="text-lg font-bold text-emerald-700">
                  {effectiveIngestionStatus.finance_memory?.finance_pulse_worker?.last_heartbeat
                    ? formatTimeAgo(effectiveIngestionStatus.finance_memory.finance_pulse_worker.last_heartbeat)
                    : 'never'}
                </div>
                <div className="text-[10px] text-emerald-800/70 uppercase font-medium">Last run</div>
              </div>
              )}
            </div>
            <div className="px-4 pb-4 space-y-3">
              {activeProfile?.id && (
                <button
                  onClick={async () => {
                    if (!activeProfile?.id || pulseRunning) return;
                    setPulseRunning(true);
                    try {
                      await financeMemoryApi.runFinancePulse(activeProfile.id);
                      void Promise.all([
                        fetchNamedFinanceWorkerStatus('pulse', true),
                        fetchNamedFinanceWorkerStatus('memory-projection', false),
                      ]);
                    } catch { /* silently fail */ }
                    setPulseRunning(false);
                  }}
                  disabled={pulseRunning}
                  className="w-full py-2 px-3 rounded-lg border border-emerald-300/50 bg-emerald-50/50 hover:bg-emerald-50 transition-colors text-sm font-medium text-emerald-700 flex items-center justify-center gap-2 disabled:opacity-50"
                >
                  <Zap className={cn('w-3.5 h-3.5', pulseRunning && 'animate-pulse')} />
                  {pulseRunning ? 'Running...' : 'Run Finance Pulse'}
                </button>
              )}
              <div className="rounded-lg bg-secondary/20 p-3">
                <div className="text-[10px] font-medium text-muted-foreground uppercase mb-2">Finance Pulse Worker</div>
                <div className="flex items-center justify-between gap-3">
                  <div className="flex items-center gap-2 min-w-0">
                    <Activity className="w-3.5 h-3.5 text-emerald-600" />
                    <div className="min-w-0">
                      <div className="text-sm font-medium text-foreground">{effectiveIngestionStatus.finance_memory?.finance_pulse_worker?.name || 'Finance Pulse'}</div>
                      <div className="text-xs text-muted-foreground truncate">
                        {effectiveIngestionStatus.finance_memory?.finance_pulse_worker?.last_heartbeat
                          ? `Last heartbeat ${formatTimeAgo(effectiveIngestionStatus.finance_memory.finance_pulse_worker.last_heartbeat)}`
                          : 'No heartbeat yet'}
                      </div>
                    </div>
                  </div>
                  <span className={cn('text-xs font-semibold capitalize', effectiveIngestionStatus.finance_memory?.finance_pulse_worker?.worker_running ? 'text-green-600' : 'text-muted-foreground')}>
                    {effectiveIngestionStatus.finance_memory?.finance_pulse_worker?.worker_running ? 'Running' : 'Idle'}
                  </span>
                </div>
              </div>
              <div className="rounded-lg bg-secondary/20 p-3">
                <div className="text-[10px] font-medium text-muted-foreground uppercase mb-2">Pulse Summary</div>
                <div className="text-sm text-foreground leading-relaxed">
                  {effectiveIngestionStatus.finance_memory?.finance_pulse_worker?.summary || 'No Finance Pulse run recorded yet.'}
                </div>
              </div>
              {effectiveIngestionStatus.finance_memory?.finance_pulse?.checks && effectiveIngestionStatus.finance_memory.finance_pulse.checks.length > 0 && (
                <div className="rounded-lg bg-secondary/20 p-3">
                  <div className="text-[10px] font-medium text-muted-foreground uppercase mb-2">Health Checks</div>
                  <div className="space-y-1.5">
                    {effectiveIngestionStatus.finance_memory.finance_pulse.checks.map((check, i) => (
                      <div key={i} className="flex items-start gap-2 p-1.5 rounded bg-background/60">
                        {check.status === 'ok' ? (
                          <CheckCircle className="w-3.5 h-3.5 text-emerald-500 mt-0.5 shrink-0" />
                        ) : check.status === 'action_needed' ? (
                          <AlertTriangle className="w-3.5 h-3.5 text-red-500 mt-0.5 shrink-0" />
                        ) : (
                          <AlertTriangle className="w-3.5 h-3.5 text-yellow-500 mt-0.5 shrink-0" />
                        )}
                        <div className="min-w-0 flex-1">
                          <div className="text-xs text-foreground leading-tight">{check.detail}</div>
                          {check.recommended_action && check.status !== 'ok' && (
                            <div className="text-[10px] text-primary mt-0.5">{check.recommended_action}</div>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </div>
        )}

        {/* Footer */}
        <div className="px-4 py-2 border-t border-border bg-secondary/20 text-center">
          <span className="text-[10px] text-muted-foreground">
            {activeTab === 'daily_brief'
              ? 'Daily Brief keeps the finance operator aligned on active context and blockers'
              : activeTab === 'ingestion'
              ? 'Ingestion prepares finance inputs before research'
              : activeTab === 'research'
              ? 'Research improves confidence | Human review required for approval'
              : activeTab === 'finance_pulse'
              ? 'Finance Pulse monitors finance health, schedules checks, and raises follow-up actions'
              : 'Bookkeeper syncs verified tasks to your systems automatically'}
          </span>
        </div>
      </div>
    </>
  );
}

// Export the Live button component for use in header
const LIVE_BUTTON_DENSITY_STYLES: Record<
  DesktopHeaderDensity,
  {
    shell: string;
    icon: string;
    indicator: string;
  }
> = {
  roomy: {
    shell: 'h-10 w-10 rounded-xl',
    icon: 'h-4 w-4',
    indicator: 'right-2 top-2 h-2.5 w-2.5',
  },
  compact: {
    shell: 'h-9 w-9 rounded-xl',
    icon: 'h-4 w-4',
    indicator: 'right-1.5 top-1.5 h-2.5 w-2.5',
  },
  dense: {
    shell: 'h-8 w-8 rounded-lg',
    icon: 'h-3.5 w-3.5',
    indicator: 'right-1.5 top-1.5 h-2 w-2',
  },
};

export function LiveButton({
  onClick,
  isActive,
  density = 'roomy',
}: {
  onClick: () => void;
  isActive: boolean;
  density?: DesktopHeaderDensity;
}) {
  const { session } = useAuth();
  const { activeProfile } = useBusiness();
  const [hasActivity, setHasActivity] = useState(false);
  const lastVisibleCheckAtRef = useRef(0);
  const checkInFlightRef = useRef(false);
  const styles = LIVE_BUTTON_DENSITY_STYLES[density];

  useEffect(() => {
    if (!session?.access_token || !activeProfile?.id) return;

    const checkActivity = async () => {
      if (checkInFlightRef.current) return;
      checkInFlightRef.current = true;
      try {
        const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';
        const pathname = String(window.location?.pathname || '');
        const isGrowthRoute = pathname.includes('/growth');
        const headers = {
          'Authorization': `Bearer ${session.access_token}`,
          'Content-Type': 'application/json',
          'X-Business-Profile-Id': activeProfile.id,
        };

        const [ingestionRes, researchRes, bookkeeperRes] = await Promise.allSettled([
          fetch(`${API_URL}/api/v1/worker/ingestion/status?business_profile_id=${activeProfile.id}`, { headers }),
          fetch(`${API_URL}/api/v1/worker/status?business_profile_id=${activeProfile.id}`, { headers }),
          fetch(`${API_URL}/api/v1/worker/bookkeeper/status?business_profile_id=${activeProfile.id}`, { headers }),
        ]);

        let ingestionActive = false;
        if (ingestionRes.status === 'fulfilled' && ingestionRes.value.ok) {
          const data = await ingestionRes.value.json();
          ingestionActive = Boolean(
            (data?.tasks_executing ?? 0) > 0 ||
            (data?.tasks_queued ?? 0) > 0 ||
            Boolean(data?.currently_executing)
          );
        }

        let researchActive = false;
        if (researchRes.status === 'fulfilled' && researchRes.value.ok) {
          const data = await researchRes.value.json();
          // Be conservative: counts are primary, but fall back to presence signals so
          // the Live indicator stays correct even if backend counters drift.
          researchActive = Boolean(
            (data?.tasks_executing ?? 0) > 0 ||
            (data?.tasks_queued ?? 0) > 0 ||
            Boolean(data?.currently_executing) ||
            (data?.queued_tasks?.length ?? 0) > 0
          );
        }

        let bookkeeperActive = false;
        if (bookkeeperRes.status === 'fulfilled' && bookkeeperRes.value.ok) {
          const data = await bookkeeperRes.value.json();
          // "pending" means queued for booking; "executing" means actively leased.
          bookkeeperActive = Boolean(
            (data?.tasks_executing ?? 0) > 0 ||
            (data?.tasks_pending ?? 0) > 0 ||
            Boolean(data?.currently_executing) ||
            (data?.queued_tasks?.length ?? 0) > 0
          );
        }

        let growthActive = false;
        if (isGrowthRoute) {
          const growthRes = await fetch(`${API_URL}/api/v1/growth/worker/activity?business_profile_id=${activeProfile.id}`, { headers });
          if (growthRes.ok) {
            const data = await growthRes.json();
            growthActive = Boolean(data?.has_activity);
          }
        }

        setHasActivity(ingestionActive || researchActive || bookkeeperActive || growthActive);
      } catch (e) {
        // Ignore errors
      } finally {
        checkInFlightRef.current = false;
      }
    };

    let interval: ReturnType<typeof setInterval> | null = null;

    const startPolling = () => {
      if (interval) return;
      // Bookkeeper tasks can complete quickly; use a slightly tighter poll so the Live
      // indicator catches short-lived "pending/executing" windows.
      interval = setInterval(checkActivity, 15000);
    };

    const stopPolling = () => {
      if (interval) {
        clearInterval(interval);
        interval = null;
      }
    };

    const handleVisibility = () => {
      if (document.visibilityState === 'visible') {
        const now = Date.now();
        if (now - lastVisibleCheckAtRef.current > VISIBILITY_RESUME_REFRESH_MS) {
          lastVisibleCheckAtRef.current = now;
          checkActivity();
        }
        startPolling();
      } else {
        stopPolling();
      }
    };

    if (lastVisibleCheckAtRef.current === 0) {
      lastVisibleCheckAtRef.current = Date.now();
    }
    handleVisibility();
    document.addEventListener('visibilitychange', handleVisibility);
    return () => {
      stopPolling();
      document.removeEventListener('visibilitychange', handleVisibility);
    };
  }, [session?.access_token, activeProfile?.id]);

  return (
    <button
      onClick={onClick}
      aria-label="Open worker status"
      title={hasActivity ? 'Worker activity is live' : 'Open worker status'}
      className={cn(
        'relative inline-flex items-center justify-center border border-border bg-white text-sm font-medium transition-colors hover:bg-secondary/20 dark:bg-card',
        styles.shell,
        isActive && "bg-white ring-1 ring-primary/25 dark:bg-card",
        hasActivity && !isActive && "border-emerald-300 bg-white text-emerald-800 hover:bg-emerald-50 dark:border-emerald-700 dark:bg-card dark:text-emerald-300 dark:hover:bg-emerald-900/10",
        isActive ? "text-foreground" : hasActivity ? "text-emerald-800 dark:text-emerald-300" : "text-muted-foreground"
      )}
    >
      <Bot className={styles.icon} />
      <span
        className={cn(
          'absolute rounded-full border border-white dark:border-card',
          styles.indicator,
          hasActivity ? "bg-emerald-500 animate-pulse" : "bg-muted-foreground/50"
        )}
      />
    </button>
  );
}

// Legacy panel export for backwards compatibility
export function WorkerStatusPanel() {
  return null; // No longer used inline, use popover instead
}

// Fullscreen Live Session Modal for Kanban mode
interface FullscreenLiveModalProps {
  isOpen: boolean;
  onClose: () => void;
}

export function FullscreenLiveModal({ isOpen, onClose }: FullscreenLiveModalProps) {
  const { session } = useAuth();
  const { activeProfile } = useBusiness();
  const [status, setStatus] = useState<WorkerStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const modalRef = useRef<HTMLDivElement>(null);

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

      if (response.ok) {
        const data = await response.json();
        setStatus(data);
      }
    } catch (err) {
      console.error('Failed to fetch worker status:', err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!isOpen) {
      setStatus(null);
      setLoading(true);
      return;
    }

    fetchStatus();
    const interval = setInterval(fetchStatus, 5000);

    return () => clearInterval(interval);
  }, [isOpen, session?.access_token, activeProfile?.id]);

  // Handle escape key and click outside
  useEffect(() => {
    if (!isOpen) return;

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
      }
    };

    const handleClickOutside = (e: MouseEvent) => {
      if (modalRef.current && !modalRef.current.contains(e.target as Node)) {
        onClose();
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    document.addEventListener('mousedown', handleClickOutside);

    return () => {
      document.removeEventListener('keydown', handleKeyDown);
      document.removeEventListener('mousedown', handleClickOutside);
    };
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  const currentTask = status?.currently_executing;
  const hasLiveView = Boolean(
    status?.novnc_url &&
    status?.live_view_enabled &&
    currentTask &&
    currentTask.execution_mode === 'browser'
  );

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-transparent">
      <div
        ref={modalRef}
        className="relative w-full max-w-5xl mx-4 bg-card rounded-2xl shadow-2xl border border-border overflow-hidden"
      >
        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-border bg-gradient-to-r from-green-500/10 to-transparent">
          <div className="flex items-center gap-3">
            <div className="flex items-center gap-2">
              <div className="w-3 h-3 rounded-full bg-red-500 animate-pulse" />
              <span className="text-sm font-semibold text-red-500 uppercase tracking-wide">Live</span>
            </div>
            <span className="text-sm font-medium px-2 py-0.5 rounded-full bg-violet-100 text-violet-700">
              <Globe className="w-3 h-3 inline mr-1" />
              Browser Research
            </span>
            {currentTask && (
              <span className="text-xs text-muted-foreground">
                Attempt #{currentTask.attempt_count}
              </span>
            )}
          </div>
          <div className="flex items-center gap-3">
            <button
              onClick={fetchStatus}
              className="p-2 rounded-lg hover:bg-secondary/60 text-muted-foreground hover:text-foreground transition-colors"
              title="Refresh"
            >
              <RefreshCw className={cn("w-4 h-4", loading && "animate-spin")} />
            </button>
            <button
              onClick={onClose}
              className="p-2 rounded-lg hover:bg-secondary/60 text-muted-foreground hover:text-foreground transition-colors"
              title="Close (Esc)"
            >
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {/* Task Info */}
        {currentTask && (
          <div className="px-6 py-3 bg-secondary/30 border-b border-border">
            <p className="text-sm font-medium text-foreground">
              <span className="text-muted-foreground">Task:</span> {currentTask.summary}
            </p>
            <div className="flex items-center gap-4 mt-1 text-xs text-muted-foreground">
              <span className="flex items-center gap-1">
                <Clock className="w-3 h-3" />
                Started {new Date(currentTask.leased_at).toLocaleTimeString()}
              </span>
              <span>Confidence: {currentTask.confidence_score}%</span>
            </div>
          </div>
        )}

        {/* Live View */}
        <div className="p-6">
          {loading ? (
            <div className="flex flex-col items-center justify-center h-96 text-muted-foreground">
              <RefreshCw className="w-8 h-8 animate-spin mb-3" />
              <p className="text-sm">Connecting to live session...</p>
            </div>
          ) : hasLiveView && status?.novnc_url ? (
            <div className="rounded-xl border border-border overflow-hidden bg-black">
              <iframe
                title="Live browser view"
                src={status.novnc_url}
                className="w-full h-[500px]"
                loading="lazy"
                allow="fullscreen"
              />
            </div>
          ) : (
            <div className="flex flex-col items-center justify-center h-96 text-muted-foreground bg-secondary/20 rounded-xl">
              <Eye className="w-12 h-12 mb-4 opacity-40" />
              <p className="text-lg font-medium">No live session available</p>
              <p className="text-sm mt-1">
                {status?.tasks_executing === 0
                  ? 'No research is currently running'
                  : 'Live view is not enabled for this session'}
              </p>
              {status?.currently_executing && (
                <div className="mt-4 p-3 bg-secondary/40 rounded-lg text-center">
                  <p className="text-sm text-foreground">{status.currently_executing.summary}</p>
                  <p className="text-xs text-muted-foreground mt-1">Research in progress...</p>
                </div>
              )}
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="px-6 py-3 border-t border-border bg-secondary/20 flex items-center justify-between">
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <span>Status: {currentTask ? 'Executing' : 'Idle'}</span>
          </div>
          <div className="text-xs text-muted-foreground">
            Press <kbd className="px-1.5 py-0.5 bg-secondary rounded text-foreground font-mono">Esc</kbd> or click outside to close
          </div>
        </div>
      </div>
    </div>
  );
}
