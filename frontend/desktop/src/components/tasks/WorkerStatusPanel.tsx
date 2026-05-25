import { useState, useEffect, useMemo, useRef, useCallback, type CSSProperties, type ReactNode, type RefObject } from 'react';
import { createPortal } from 'react-dom';
import { Clock, Globe, Cpu, RefreshCw, X, ChevronRight, Zap, Search, ArrowLeft, FileText, Brain, CheckCircle, XCircle, AlertTriangle, Eye, Play, Terminal, Bot, Activity } from 'lucide-react';
import { cn } from '@/lib/utils';
import apiClient from '@/lib/api/client';
import { useAuth } from '@/lib/auth/auth-context';
import { useBusiness } from '@/lib/business-context';
import { useLocation } from 'react-router-dom';
import { DemandRadar } from '@/components/growth/DemandRadar';
import { ExperimentLab } from '@/components/growth/ExperimentLab';
import { LeadDiscovery } from '@/components/growth/LeadDiscovery';
import { PlaybookBuilder } from '@/components/growth/PlaybookBuilder';
import { contentChainApi, growthOpsApi, growthResearchApi, workerApi, type GrowthOpsStatusResponse, type GrowthWorkerActivityResponse } from '@/lib/api/growth';
import { ChoreoOrchestrateLane } from '@/components/tasks/ChoreoOrchestrateLane';
import { useAppDialog } from '@/components/ui/app-dialog';
import { useBusinessAiAccess } from '@/lib/hooks/useBusinessAiAccess';
import { useChoreoPlans } from '@/lib/hooks/useChoreoPlans';
import { readOverlayState, writeOverlayState } from '@/lib/ui/popover-continuity';
import type { DesktopHeaderDensity } from '@/lib/hooks/useDesktopHeaderLayout';

// View modes for the popover
type ViewMode = 'overview' | 'researched' | 'failed' | 'task-detail';
const VISIBILITY_RESUME_REFRESH_MS = 60_000;
const GROWTH_STATUS_POLL_MS = 15_000;
const CHOREO_STATUS_POLL_MS = 5_000;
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

interface AdaptiveReflectionStatus {
  status: 'blocked' | 'running' | 'queued' | 'reflecting' | 'ready' | 'observing' | 'error' | string;
  blocker?: string | null;
  dispatcher_enabled?: boolean;
  adaptive_execution_flag?: boolean;
  adaptive_compute_ready?: boolean;
  platform_model_mode?: string | null;
  base_model_id?: string | null;
  peer?: {
    peer_id?: string;
    hostname?: string | null;
    compute_profile?: string;
    available_memory_gb?: number;
    available_gpu_memory_gb?: number;
  } | null;
  pending_reflections?: number;
  pending_skill_executions?: number;
  total_signals?: number;
  degraded_skills?: Array<{
    skill_id: string;
    total: number;
    score: number;
    success_rate?: number;
    correction_rate?: number;
    failure_rate?: number;
    no_intent_rate?: number;
    reasons?: string[];
  }>;
  adapter_jobs?: Record<string, any> & {
    queued?: number;
    running?: number;
    succeeded?: number;
    failed?: number;
    cancelled?: number;
    latest_failed?: {
      id: string;
      scope_type?: string;
      scope_key?: string;
      base_skill_id?: string | null;
      status?: string;
      trigger_kind?: string;
      created_at?: string | null;
      started_at?: string | null;
      completed_at?: string | null;
      error_message?: string | null;
    } | null;
    failure_retry?: {
      ttl_hours?: number;
      retryable_count?: number;
      expired_count?: number;
      retry_expires_at?: string | null;
      retry_expired?: boolean;
      hours_remaining?: number;
      latest_failed?: {
        id: string;
        scope_type?: string;
        scope_key?: string;
        base_skill_id?: string | null;
        status?: string;
        trigger_kind?: string;
        created_at?: string | null;
        started_at?: string | null;
        completed_at?: string | null;
        error_message?: string | null;
      } | null;
    } | null;
    active?: {
      id: string;
      scope_type?: string;
      scope_key?: string;
      base_skill_id?: string | null;
      status?: string;
      trigger_kind?: string;
      created_at?: string | null;
      started_at?: string | null;
      completed_at?: string | null;
      error_message?: string | null;
    } | null;
    latest?: {
      id: string;
      scope_type?: string;
      scope_key?: string;
      base_skill_id?: string | null;
      status?: string;
      trigger_kind?: string;
      created_at?: string | null;
      started_at?: string | null;
      completed_at?: string | null;
      error_message?: string | null;
    } | null;
  };
  recent_signals?: Array<{
    id: string;
    skill_id: string;
    outcome: string;
    reflection_status: string;
    ops_domain?: string | null;
    created_at?: string | null;
    reflected_at?: string | null;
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
  adaptive_reflection?: AdaptiveReflectionStatus | null;
}

interface WorkerStatusPopoverProps {
  isOpen: boolean;
  onClose: () => void;
  opsDomain?: 'finance' | 'engineering' | 'growth' | 'legal' | 'lab';
  variant?: 'popover' | 'screen';
  triggerRef?: RefObject<HTMLElement | null>;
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
      linearIdentifier?: string;
      leasedBy?: string;
      leaseExpiresAt?: string;
      attemptCount?: number;
      source?: string;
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

const CONTENT_CHAIN_PLATFORM_OPTIONS = [
  { id: 'x', label: 'X' },
  { id: 'linkedin', label: 'LinkedIn' },
  { id: 'newsletter', label: 'Substack' },
  { id: 'youtube', label: 'YouTube' },
  { id: 'instagram', label: 'Instagram' },
  { id: 'tiktok', label: 'TikTok' },
  { id: 'threads', label: 'Threads' },
  { id: 'facebook', label: 'Facebook' },
];

type WorkerTab = 'ingestion' | 'research' | 'adapter' | 'bookkeeper' | 'choreo';
type GrowthWorkerTab = 'overview' | 'radar' | 'simulation' | 'leads' | 'playbook' | 'choreo';
type SignalWorkerMode = 'radar' | 'research';
type PlaybookWorkerMode = 'builder' | 'content';
type EngineeringWorkerSnapshot = NonNullable<WorkerStatusPopoverProps['engineeringSnapshot']>;
const WORKER_TABS: WorkerTab[] = ['ingestion', 'research', 'adapter', 'bookkeeper', 'choreo'];
const VIEW_MODES: ViewMode[] = ['overview', 'researched', 'failed', 'task-detail'];

function renderWorkerOverlay(variant: 'popover' | 'screen', content: ReactNode): ReactNode {
  if (variant === 'screen' || typeof document === 'undefined') return content;
  return createPortal(content, document.body);
}

function WorkerActivePill({ active, label }: { active: boolean; label: string }) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold',
        active
          ? 'border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-700/70 dark:bg-emerald-950/30 dark:text-emerald-300'
          : 'border-border bg-secondary/40 text-muted-foreground',
      )}
    >
      <span className={cn('h-1.5 w-1.5 rounded-full', active ? 'bg-emerald-500' : 'bg-muted-foreground/50')} />
      {label}
    </span>
  );
}

function WorkerTabActivityDot({ active }: { active: boolean }) {
  if (!active) return null;
  return <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />;
}

function parseMonthKey(monthKey: string | null): { year: number; month: number } | null {
  if (!monthKey || !/^\d{4}-\d{2}$/.test(monthKey)) return null;
  const [year, month] = monthKey.split('-').map((value) => Number.parseInt(value, 10));
  if (!Number.isFinite(year) || !Number.isFinite(month) || month < 1 || month > 12) return null;
  return { year, month };
}

function isEngineeringTaskRow(task: Record<string, any>): boolean {
  const extracted = (task.extracted_data || {}) as Record<string, any>;
  const rawDomain = String(
    extracted.ops_domain ??
    extracted.operation_domain ??
    extracted.domain ??
    ''
  )
    .toLowerCase()
    .trim();
  const tagSet = new Set((Array.isArray(task.tags) ? task.tags : []).map((tag: unknown) => String(tag).toLowerCase().trim()));
  const taskType = String(task.task_type || task.type || '').toLowerCase().trim();

  if (rawDomain === 'engineering_ops' || rawDomain === 'engineering') return true;
  if (tagSet.has('engineering_ops') || tagSet.has('engineering')) return true;
  if (taskType === 'developer_task' || taskType.startsWith('engineering_')) return true;
  return false;
}

function taskMatchesMonth(task: Record<string, any>, monthScope: { year: number; month: number } | null): boolean {
  if (!monthScope) return true;
  const createdAt = new Date(String(task.created_at || ''));
  if (Number.isNaN(createdAt.getTime())) return false;
  return createdAt.getFullYear() === monthScope.year && createdAt.getMonth() + 1 === monthScope.month;
}

function buildEngineeringSnapshotFromRows(
  rows: Array<Record<string, any>>,
  monthKey: string | null,
): EngineeringWorkerSnapshot {
  const monthScope = parseMonthKey(monthKey);
  const engineeringRows = rows.filter((task) => isEngineeringTaskRow(task) && taskMatchesMonth(task, monthScope));
  const activeTask =
    engineeringRows.find((task) => String(task.status || '').trim().toLowerCase() === 'leased') || null;
  const extracted = (activeTask?.extracted_data || {}) as Record<string, any>;
  const linear = (extracted.linear || {}) as Record<string, any>;

  const counts = {
    backlog: 0,
    executing: 0,
    blocked: 0,
    completed: 0,
    failed: 0,
  };

  for (const task of engineeringRows) {
    const status = String(task.status || '').trim().toLowerCase();
    if (status === 'pending') counts.backlog += 1;
    else if (status === 'leased') counts.executing += 1;
    else if (status === 'needs_context') counts.blocked += 1;
    else if (status === 'approved' || status === 'completed' || status === 'booked') counts.completed += 1;
    else if (status === 'failed') counts.failed += 1;
  }

  return {
    ...counts,
    currentTask: activeTask
      ? {
          id: String(activeTask.id || ''),
          summary: String(activeTask.summary || ''),
          status: String(activeTask.status || ''),
          taskType: String(activeTask.task_type || activeTask.type || 'engineering_task'),
          linearIdentifier: String(
            linear.identifier ||
            linear.issue_identifier ||
            extracted.identifier ||
            ''
          ).trim() || undefined,
          leasedBy: String(activeTask.leased_by || '').trim() || undefined,
          leaseExpiresAt: String(activeTask.lease_expires_at || '').trim() || undefined,
          attemptCount:
            typeof activeTask.attempt_count === 'number' && Number.isFinite(activeTask.attempt_count)
              ? activeTask.attempt_count
              : undefined,
          source:
            String(extracted.source || extracted.source_kind || '').trim() ||
            (linear.identifier ? 'linear' : ''),
        }
      : null,
  };
}

function formatReflectionStatus(status: string): string {
  return status
    .split(/[_-]/)
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ') || 'Unknown';
}

function formatPlatformModelMode(mode?: string | null): string {
  const normalized = String(mode || '').trim().toLowerCase();
  if (normalized === 'd2l_chain' || normalized === 'd2l_only') return 'Adapter';
  if (normalized === 'llm_direct') return 'Direct';
  return mode ? formatReflectionStatus(mode) : 'Adapter';
}

function reflectionTone(status?: string | null): string {
  const normalized = String(status || '').toLowerCase();
  if (normalized === 'running' || normalized === 'ready') return 'border-emerald-200 bg-emerald-50 text-emerald-700';
  if (normalized === 'queued' || normalized === 'reflecting' || normalized === 'observing') return 'border-amber-200 bg-amber-50 text-amber-700';
  if (normalized === 'blocked' || normalized === 'error') return 'border-red-200 bg-red-50 text-red-700';
  return 'border-border bg-secondary/30 text-muted-foreground';
}

type FailedJobBannerTone = 'retrying' | 'pending' | 'blocked';

export function getAdaptiveReflectionFailedJobBanner(
  reflection: AdaptiveReflectionStatus | null,
  _formatTimeAgo: (dateString: string) => string,
): { tone: FailedJobBannerTone; message: string } | null {
  const failedJobs = Number(reflection?.adapter_jobs?.failed || 0);
  if (failedJobs <= 0) return null;

  const retrySummary = reflection?.adapter_jobs?.failure_retry;
  const retryableCount = Number(retrySummary?.retryable_count || 0);
  const expiredCount = Number(retrySummary?.expired_count || 0);
  const status = String(reflection?.status || '').toLowerCase();
  const retryInFlight = ['running', 'queued'].includes(status);
  const adaptiveComputeReady = Boolean(reflection?.adaptive_compute_ready);

  if (retryableCount > 0) {
    if (retryInFlight) {
      return {
        tone: 'retrying',
        message: `${retryableCount} previous adapter job${retryableCount === 1 ? '' : 's'} failed; retry is automatic.`,
      };
    }

    if (status === 'reflecting') {
      return {
        tone: 'pending',
        message: `${retryableCount} adapter job${retryableCount === 1 ? '' : 's'} failed; automatic retry will resume after reflection drains.`,
      };
    }

    if (status === 'ready') {
      return {
        tone: 'pending',
        message: `${retryableCount} adapter job${retryableCount === 1 ? '' : 's'} failed; automatic retry is waiting for the next adapter sweep.`,
      };
    }

    return {
      tone: 'blocked',
      message: adaptiveComputeReady
        ? `${retryableCount} adapter job${retryableCount === 1 ? '' : 's'} failed; retry will resume on the next adapter generation tick.`
        : `${retryableCount} adapter job${retryableCount === 1 ? '' : 's'} failed; retry will resume when adapter compute is ready.`,
    };
  }

  if (expiredCount > 0) return null;

  return {
    tone: retryInFlight ? 'retrying' : 'blocked',
    message: retryInFlight
      ? `${failedJobs} previous adapter job${failedJobs === 1 ? '' : 's'} failed; retry is automatic.`
      : `${failedJobs} adapter job${failedJobs === 1 ? '' : 's'} failed; retry will resume when adapter compute is ready.`,
  };
}

function AdaptiveReflectionPanel({
  reflection,
  loading,
  error,
  formatTimeAgo,
}: {
  reflection: AdaptiveReflectionStatus | null;
  loading: boolean;
  error: string | null;
  formatTimeAgo: (dateString: string) => string;
}) {
  if (!reflection && !loading && !error) return null;

  const queuedJobs = Number(reflection?.adapter_jobs?.queued || 0);
  const runningJobs = Number(reflection?.adapter_jobs?.running || 0);
  const latestJob = reflection?.adapter_jobs?.active || reflection?.adapter_jobs?.latest || null;
  const latestJobLabel = reflection?.adapter_jobs?.active ? 'Active adapter job' : 'Latest adapter job';
  const latestSignal = reflection?.recent_signals?.[0] || null;
  const jobTotal = queuedJobs + runningJobs;
  const status = reflection?.status || (loading ? 'loading' : 'unknown');
  const statusIsProblem = status === 'blocked' || status === 'error';
  const statusIsActive = status === 'running' || status === 'reflecting';
  const errorIsTransient = Boolean(error && /timed out|abort/i.test(error));
  const failedJobBanner = getAdaptiveReflectionFailedJobBanner(reflection, formatTimeAgo);
  const peerLabel = reflection?.adaptive_compute_ready
    ? (reflection.peer?.hostname || reflection.peer?.peer_id || 'Adapter peer')
    : 'No adapter peer';

  return (
    <div className="rounded-xl border border-border bg-card p-3 shadow-sm">
      <div className="mb-3 flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
            <Brain className="h-3.5 w-3.5" />
            Adaptive Reflection
          </div>
          <p className="mt-1 text-xs text-muted-foreground">
            Converts chat skill feedback into skill and business-pattern adapters.
          </p>
        </div>
        <span className={cn('shrink-0 rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide', reflectionTone(status))}>
          {loading && !reflection ? 'Loading' : formatReflectionStatus(status)}
        </span>
      </div>

      {error && !errorIsTransient ? (
        <div className="mb-3 rounded-lg border border-red-200 bg-red-50/70 px-3 py-2 text-xs text-red-700">
          {error}
        </div>
      ) : null}

      {errorIsTransient && !reflection ? (
        <div className="mb-3 rounded-lg border border-border bg-secondary/20 px-3 py-2 text-xs text-muted-foreground">
          Adapter status refresh is delayed; retrying automatically.
        </div>
      ) : null}

      <div className="grid grid-cols-4 gap-2">
        <div className="rounded-lg border border-border bg-secondary/20 p-2">
          <div className="text-sm font-semibold text-foreground">{reflection?.pending_reflections ?? 0}</div>
          <div className="text-[10px] uppercase text-muted-foreground">Reflect</div>
        </div>
        <div className="rounded-lg border border-border bg-secondary/20 p-2">
          <div className="text-sm font-semibold text-foreground">{reflection?.degraded_skills?.length ?? 0}</div>
          <div className="text-[10px] uppercase text-muted-foreground">Adapt</div>
        </div>
        <div className="rounded-lg border border-border bg-secondary/20 p-2">
          <div className="text-sm font-semibold text-foreground">{jobTotal}</div>
          <div className="text-[10px] uppercase text-muted-foreground">Jobs</div>
        </div>
        <div className="rounded-lg border border-border bg-secondary/20 p-2">
          <div className={cn('text-sm font-semibold', reflection?.adaptive_compute_ready ? 'text-emerald-700' : 'text-red-700')}>
            {reflection?.adaptive_compute_ready ? 'On' : 'Off'}
          </div>
          <div className="text-[10px] uppercase text-muted-foreground">Peer</div>
        </div>
      </div>

      {reflection?.blocker ? (
        <div className={cn(
          'mt-3 flex items-start gap-2 rounded-lg border px-3 py-2 text-xs',
          statusIsProblem
            ? 'border-red-200 bg-red-50/70 text-red-700'
            : statusIsActive
              ? 'border-emerald-200 bg-emerald-50/70 text-emerald-700'
              : 'border-amber-200 bg-amber-50/70 text-amber-700'
        )}>
          {statusIsProblem ? (
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          ) : statusIsActive ? (
            <RefreshCw className="mt-0.5 h-3.5 w-3.5 shrink-0 animate-spin" />
          ) : (
            <Clock className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          )}
          <span>{reflection.blocker}</span>
        </div>
      ) : (
        <div className="mt-3 flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50/70 px-3 py-2 text-xs text-emerald-700">
          <CheckCircle className="h-3.5 w-3.5 shrink-0" />
          <span>Reflection loop is observing live skill feedback.</span>
        </div>
      )}

      <div className="mt-3 space-y-2">
        <div className="flex items-center justify-between gap-3 rounded-lg bg-secondary/20 px-3 py-2">
          <div className="min-w-0">
            <div className="text-[10px] uppercase text-muted-foreground">Adapter compute</div>
            <div className="truncate text-xs font-medium text-foreground">{peerLabel}</div>
          </div>
          <div className="text-right text-[10px] text-muted-foreground">
            {formatPlatformModelMode(reflection?.platform_model_mode)}
          </div>
        </div>

        {latestJob ? (
          <div className="flex items-center justify-between gap-3 rounded-lg bg-secondary/20 px-3 py-2">
            <div className="min-w-0">
              <div className="text-[10px] uppercase text-muted-foreground">{latestJobLabel}</div>
              <div className="truncate text-xs font-medium text-foreground">
                {latestJob.base_skill_id || latestJob.scope_key || latestJob.scope_type || latestJob.id}
              </div>
            </div>
            <div className="text-right">
              <div className="text-xs font-semibold text-foreground">{formatReflectionStatus(latestJob.status || 'unknown')}</div>
              {latestJob.created_at ? (
                <div className="text-[10px] text-muted-foreground">{formatTimeAgo(latestJob.created_at)}</div>
              ) : null}
            </div>
          </div>
        ) : latestSignal ? (
          <div className="flex items-center justify-between gap-3 rounded-lg bg-secondary/20 px-3 py-2">
            <div className="min-w-0">
              <div className="text-[10px] uppercase text-muted-foreground">Latest skill signal</div>
              <div className="truncate text-xs font-medium text-foreground">{latestSignal.skill_id}</div>
            </div>
            <div className="text-right">
              <div className="text-xs font-semibold text-foreground">{formatReflectionStatus(latestSignal.outcome)}</div>
              {latestSignal.created_at ? (
                <div className="text-[10px] text-muted-foreground">{formatTimeAgo(latestSignal.created_at)}</div>
              ) : null}
            </div>
          </div>
        ) : null}

        {(reflection?.degraded_skills || []).slice(0, 2).map((skill) => (
          <div key={skill.skill_id} className="flex items-center justify-between gap-3 rounded-lg bg-secondary/20 px-3 py-2">
            <div className="min-w-0">
              <div className="text-[10px] uppercase text-muted-foreground">Needs adaptation</div>
              <div className="truncate text-xs font-medium text-foreground">{skill.skill_id}</div>
            </div>
            <div className="text-right text-[10px] text-muted-foreground">
              {(skill.reasons || []).join(', ') || `${Math.round(skill.score * 100)}%`}
            </div>
          </div>
        ))}

        {failedJobBanner ? (
          <div className={cn(
            'flex items-start gap-2 rounded-lg border px-3 py-2 text-xs',
            failedJobBanner.tone === 'retrying'
              ? 'border-amber-200 bg-amber-50/70 text-amber-700'
              : failedJobBanner.tone === 'pending'
                ? 'border-amber-200 bg-amber-50/50 text-amber-700'
              : 'border-red-200 bg-red-50/70 text-red-700'
          )}>
            {failedJobBanner.tone === 'retrying' ? (
              <RefreshCw className="mt-0.5 h-3.5 w-3.5 shrink-0 animate-spin" />
            ) : failedJobBanner.tone === 'pending' ? (
              <Clock className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            ) : (
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            )}
            <span>{failedJobBanner.message}</span>
          </div>
        ) : null}
      </div>
    </div>
  );
}

export function WorkerStatusPopover({
  isOpen,
  onClose,
  opsDomain = 'finance',
  variant = 'popover',
  triggerRef,
  onGrowthItemSelect: _onGrowthItemSelect,
  engineeringSnapshot,
}: WorkerStatusPopoverProps) {
  const { session } = useAuth();
  const { activeProfile } = useBusiness();
  const location = useLocation();
  const isEngineeringOps = opsDomain === 'engineering';
  const isGrowthOps = opsDomain === 'growth';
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
  const [adaptiveReflection, setAdaptiveReflection] = useState<AdaptiveReflectionStatus | null>(null);
  const [adaptiveReflectionLoading, setAdaptiveReflectionLoading] = useState(false);
  const [adaptiveReflectionError, setAdaptiveReflectionError] = useState<string | null>(null);
  const [engineeringRuntimeSnapshot, setEngineeringRuntimeSnapshot] = useState<EngineeringWorkerSnapshot | null>(
    engineeringSnapshot ?? null
  );
  const [engineeringLoading, setEngineeringLoading] = useState(false);
  const [engineeringError, setEngineeringError] = useState<string | null>(null);
  const [growthStatus, setGrowthStatus] = useState<GrowthOpsStatusResponse | null>(null);
  const [growthActivity, setGrowthActivity] = useState<GrowthWorkerActivityResponse | null>(null);
  const growthStatusInFlightRef = useRef(false);
  const [growthWorkerTab, setGrowthWorkerTab] = useState<GrowthWorkerTab>('radar');
  const [engineeringWorkerTab, setEngineeringWorkerTab] = useState<'developer' | 'choreo'>('developer');
  const [signalWorkerMode, setSignalWorkerMode] = useState<SignalWorkerMode>('radar');
  const [playbookWorkerMode, setPlaybookWorkerMode] = useState<PlaybookWorkerMode>('builder');
  const [contentTopic, setContentTopic] = useState('');
  const [contentPlatforms, setContentPlatforms] = useState<string[]>(
    CONTENT_CHAIN_PLATFORM_OPTIONS.map((platform) => platform.id)
  );
  const [contentGenerating, setContentGenerating] = useState(false);
  const [researchQuery, setResearchQuery] = useState('');
  const [researchIcpContext, setResearchIcpContext] = useState('');
  const [researchMaxResults, setResearchMaxResults] = useState(50);
  const [researchGenerating, setResearchGenerating] = useState(false);
  const panelRef = useRef<HTMLDivElement | null>(null);
  const continuityHydratedRef = useRef<string | null>(null);
  const { alert } = useAppDialog();
  const { isWorkerActionable, getWorker, refresh: refreshAiAccess } = useBusinessAiAccess();
  const continuityStateKey = useMemo(
    () => `stimulir_overlay:worker-status:${variant}:${opsDomain}:${activeProfile?.id || 'no-profile'}:${location.pathname}`,
    [activeProfile?.id, location.pathname, opsDomain, variant]
  );
  const currentMonthKey = useMemo(() => {
    const month = new URLSearchParams(location.search).get('month');
    return month && /^\d{4}-\d{2}$/.test(month) ? month : null;
  }, [location.search]);

  const growthWorkerRow = getWorker('growth_worker');
  const growthWorkerEnabled = isWorkerActionable('growth_worker');
  const growthWorkerPreview = Boolean(growthWorkerRow?.is_preview);
  const {
    activeCount: choreoActiveCount,
    hasActivePlans: hasActiveChoreoPlans,
    refresh: refreshChoreoPlans,
  } = useChoreoPlans({
    enabled: isOpen,
    activeOnly: true,
    limit: 3,
    pollMs: CHOREO_STATUS_POLL_MS,
  });
  const growthTabs = useMemo(
    () =>
      ([
        // Overview tab hidden — growth scorecard is now an ext-app
        // card rendered in chat via the run_growth_overview capability.
        { id: 'radar', label: 'Signal' },
        { id: 'simulation', label: 'Market Sim', workerKey: 'market_simulation' },
        { id: 'leads', label: 'Leads' },
        { id: 'playbook', label: 'Playbook' },
        { id: 'choreo', label: 'Choreo' },
      ] as Array<{ id: GrowthWorkerTab; label: string; workerKey?: string }>).filter((tab) => {
        // Choreo is always available to any workspace member — the
        // lane shows their own plans regardless of growth_worker
        // platform feature gating.
        if (tab.id === 'choreo') return true;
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
      setGrowthWorkerTab('radar');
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

  const fetchAdaptiveReflectionStatus = async () => {
    if (!session?.access_token || !activeProfile?.id) {
      setAdaptiveReflection(null);
      setAdaptiveReflectionError(null);
      setAdaptiveReflectionLoading(false);
      return;
    }

    setAdaptiveReflectionLoading(true);
    try {
      const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';
      const response = await fetchWithTimeout(
        `${API_URL}/api/v1/worker/adaptive-reflection/status?business_profile_id=${activeProfile.id}`,
        session.access_token
      );

      if (!response.ok) {
        throw new Error(await parseErrorResponse(response, 'Failed to fetch adaptive reflection status'));
      }

      const data = await response.json();
      setAdaptiveReflection(data);
      setAdaptiveReflectionError(null);
    } catch (err: any) {
      setAdaptiveReflection(null);
      if (err?.name === 'AbortError') {
        setAdaptiveReflectionError('Adaptive reflection status request timed out');
      } else {
        setAdaptiveReflectionError(err instanceof Error ? err.message : 'Unknown error');
      }
    } finally {
      setAdaptiveReflectionLoading(false);
    }
  };

  useEffect(() => {
    if (isEngineeringOps || isGrowthOps) return;
    if (!isOpen || !session?.access_token || !activeProfile?.id) {
      return;
    }

    fetchAdaptiveReflectionStatus();
    const interval = setInterval(fetchAdaptiveReflectionStatus, 30000);
    return () => clearInterval(interval);
  }, [activeProfile?.id, isEngineeringOps, isGrowthOps, isOpen, session?.access_token]);

  useEffect(() => {
    if (!isEngineeringOps) return;
    setEngineeringRuntimeSnapshot(engineeringSnapshot ?? null);
    if (engineeringSnapshot) {
      setEngineeringError(null);
      setEngineeringLoading(false);
    }
  }, [engineeringSnapshot, isEngineeringOps]);

  const fetchEngineeringSnapshot = useCallback(
    async (isManualRefresh = false) => {
      if (!activeProfile?.id) {
        setEngineeringRuntimeSnapshot(null);
        setEngineeringLoading(false);
        setEngineeringError(null);
        return;
      }

      if (isManualRefresh) setRefreshing(true);
      setEngineeringLoading(true);
      try {
        const limit = 200;
        const rows: Array<Record<string, any>> = [];
        for (let skip = 0; ; skip += limit) {
          // eslint-disable-next-line no-await-in-loop
          const response = await apiClient.get('/api/v1/tasks/', {
            params: {
              skip,
              limit,
              business_profile_id: activeProfile.id,
            },
          });
          const page = Array.isArray(response.data) ? response.data : [];
          rows.push(...page);
          if (page.length < limit) break;
        }
        setEngineeringRuntimeSnapshot(buildEngineeringSnapshotFromRows(rows, currentMonthKey));
        setEngineeringError(null);
      } catch (err) {
        setEngineeringError(err instanceof Error ? err.message : 'Failed to load engineering worker status');
      } finally {
        setEngineeringLoading(false);
        if (isManualRefresh) setRefreshing(false);
      }
    },
    [activeProfile?.id, currentMonthKey]
  );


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
      if (data?.adaptive_reflection) {
        setAdaptiveReflection(data.adaptive_reflection);
        setAdaptiveReflectionError(null);
      }
      setError(null);
    } catch (err: any) {
      setAdaptiveReflection(null);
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

  const refreshGrowthWorkerPanel = async () => {
    if (refreshing) return;
    setRefreshing(true);
    try {
      await Promise.all([
        fetchGrowthStatus(false),
        refreshChoreoPlans(),
      ]);
    } finally {
      setRefreshing(false);
    }
  };

  const toggleContentPlatform = (platformId: string) => {
    setContentPlatforms((current) => (
      current.includes(platformId)
        ? current.filter((platform) => platform !== platformId)
        : [...current, platformId]
    ));
  };

  const generateContentChain = async () => {
    const topic = contentTopic.trim();
    if (!activeProfile?.id) {
      void alert({
        title: 'Content chain unavailable',
        message: 'Select a business profile before dispatching the Growth Worker.',
      });
      return;
    }
    if (!topic || contentPlatforms.length === 0) {
      void alert({
        title: 'Content chain needs a brief',
        message: 'Add a topic and choose at least one platform.',
      });
      return;
    }

    setContentGenerating(true);
    try {
      await contentChainApi.generate(
        {
          topic,
          platforms: contentPlatforms,
          artifactName: `${topic} - Content Chain`,
          simulate: true,
        },
        { businessProfileId: activeProfile.id }
      );
      await fetchGrowthStatus(true);
    } catch (err) {
      void alert({
        title: 'Content chain dispatch failed',
        message: err instanceof Error ? err.message : 'Failed to queue the Content Skill Graph worker.',
      });
    } finally {
      setContentGenerating(false);
    }
  };

  const generateGrowthResearch = async () => {
    const query = researchQuery.trim();
    if (!activeProfile?.id) {
      void alert({
        title: 'Research unavailable',
        message: 'Select a business profile before dispatching the Growth Worker.',
      });
      return;
    }
    if (!query) {
      void alert({
        title: 'Research needs a brief',
        message: 'Add a company research brief or target market.',
      });
      return;
    }

    setResearchGenerating(true);
    try {
      await growthResearchApi.run(
        {
          query,
          icpContext: researchIcpContext.trim() || undefined,
          maxResults: researchMaxResults,
          artifactName: `${query} - Research`,
          useBrowser: true,
        },
        { businessProfileId: activeProfile.id }
      );
      await fetchGrowthStatus(true);
    } catch (err) {
      void alert({
        title: 'Research dispatch failed',
        message: err instanceof Error ? err.message : 'Failed to queue the Research worker.',
      });
    } finally {
      setResearchGenerating(false);
    }
  };

  useEffect(() => {
    if (!isEngineeringOps || !isOpen || engineeringSnapshot) return;
    void fetchEngineeringSnapshot();
    const interval = setInterval(() => {
      void fetchEngineeringSnapshot();
    }, GROWTH_STATUS_POLL_MS);
    return () => clearInterval(interval);
  }, [engineeringSnapshot, fetchEngineeringSnapshot, isEngineeringOps, isOpen]);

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
    // Diagnostics poll: 30s while SSE is healthy (counts drift correction only).
    let diagnosticsInterval: ReturnType<typeof setInterval> | null = setInterval(fetchStatus, 30000);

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
        // SSE fallback poll: 15s is plenty for queue/executing status.
        fallbackInterval = setInterval(fetchStatus, 15000);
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
      // Ingestion runs in long cycles; 15s is plenty.
      const interval = setInterval(fetchIngestionStatus, 15000);
      return () => clearInterval(interval);
    }

    if (activeTab === 'bookkeeper') {
      setBookkeeperLoading(true);
      fetchBookkeeperStatus();
      // Bookkeeper tasks are minute-scale; 15s is plenty.
      const interval = setInterval(fetchBookkeeperStatus, 15000);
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
      if (triggerRef?.current?.contains(target)) {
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
  }, [isOpen, isScreen, variant, onClose, triggerRef]);

  if (!isOpen) return null;

  const unifiedPanelClassName = isScreen
    ? 'relative z-10 h-full w-full overflow-hidden bg-card'
    : 'overflow-hidden rounded-xl border border-border bg-card shadow-2xl';
  const developerPanelClassName = isScreen
    ? 'relative z-10 flex h-full w-full flex-col overflow-hidden bg-card'
    : 'flex flex-col overflow-hidden rounded-xl border border-border bg-card shadow-2xl';
  const growthPanelClassName = isScreen
    ? 'relative z-10 flex h-full w-full min-h-0 flex-col overflow-hidden bg-white dark:bg-card'
    : 'flex min-h-0 flex-col overflow-hidden rounded-xl border border-border bg-card shadow-2xl';
  const unifiedPanelStyle = isScreen
    ? undefined
    : ({
        position: 'fixed',
        top: '64px',
        right: '16px',
        width: '420px',
        maxWidth: 'calc(100vw - 32px)',
        height: '720px',
        maxHeight: 'calc(100vh - 80px)',
        zIndex: 11000,
      } satisfies CSSProperties);
  const developerPanelStyle = isScreen
    ? undefined
    : ({
        position: 'fixed',
        top: '64px',
        right: '16px',
        width: '420px',
        maxWidth: 'calc(100vw - 32px)',
        height: '640px',
        maxHeight: 'calc(100vh - 80px)',
        zIndex: 11000,
      } satisfies CSSProperties);
  const growthPanelStyle = isScreen
    ? undefined
    : ({
        position: 'fixed',
        top: '64px',
        right: '16px',
        width: '420px',
        maxWidth: 'calc(100vw - 32px)',
        height: '640px',
        maxHeight: 'calc(100vh - 80px)',
        zIndex: 11000,
      } satisfies CSSProperties);

  if (isEngineeringOps) {
    const effectiveEngineeringSnapshot = engineeringSnapshot ?? engineeringRuntimeSnapshot;
    const backlogCount = effectiveEngineeringSnapshot?.backlog ?? 0;
    const reviewCount = (effectiveEngineeringSnapshot?.blocked ?? 0) + (effectiveEngineeringSnapshot?.completed ?? 0);
    const currentTask = effectiveEngineeringSnapshot?.currentTask ?? null;
    const engineeringExecutingCount = Math.max(effectiveEngineeringSnapshot?.executing ?? 0, currentTask ? 1 : 0);
    const engineeringDeveloperActive = engineeringExecutingCount > 0;
    const engineeringHeaderHasActivity = engineeringDeveloperActive || hasActiveChoreoPlans;
    const leaseRemaining = formatTimeRemaining(currentTask?.leaseExpiresAt);
    const workerDiagnosticLabel = currentTask
      ? 'Developer run active'
      : backlogCount > 0
        ? `${backlogCount} queued for dispatch`
        : reviewCount > 0
          ? `${reviewCount} waiting on review`
          : 'No active lease';
    const executionDiagnosticLabel = currentTask
      ? currentTask.summary
      : 'No active run';
    const executionSecondaryLabel = currentTask
      ? `${currentTask.linearIdentifier || currentTask.id.slice(0, 8)}${leaseRemaining ? ` · lease ${leaseRemaining}` : ''}`
      : `${backlogCount} queued`;
    return renderWorkerOverlay(
      variant,
      <>
        <div
          ref={panelRef}
          data-testid="worker-status-popover"
          className={developerPanelClassName}
          style={developerPanelStyle}
        >
          <div className="flex shrink-0 items-center justify-between border-b border-border bg-white px-4 py-3 dark:bg-card">
            <div className="flex min-w-0 flex-wrap items-center gap-2">
              <div className={cn(
                'h-2 w-2 rounded-full',
                engineeringHeaderHasActivity ? 'bg-emerald-500 animate-pulse' : 'bg-gray-400',
              )} />
              <span className="text-sm font-semibold text-foreground">Engineering Worker</span>
              {engineeringDeveloperActive ? (
                <WorkerActivePill active label={`${engineeringExecutingCount} Developer active`} />
              ) : null}
              {hasActiveChoreoPlans ? (
                <WorkerActivePill active label={`${choreoActiveCount} Choreo active`} />
              ) : null}
            </div>
            <div className="flex shrink-0 items-center gap-2">
              <button
                onClick={() => {
                  if (engineeringWorkerTab === 'developer') {
                    void fetchEngineeringSnapshot(true);
                  }
                  if (engineeringWorkerTab === 'choreo') {
                    void refreshChoreoPlans();
                  }
                }}
                disabled={
                  engineeringWorkerTab === 'developer'
                    ? (refreshing || Boolean(engineeringSnapshot))
                    : false
                }
                className="p-1.5 rounded-xl border border-border bg-card hover:bg-secondary/60 transition-colors disabled:opacity-50"
                title={engineeringWorkerTab === 'developer' ? (engineeringSnapshot ? 'Status follows the active engineering board' : 'Refresh developer worker') : 'Choreo lane refreshes itself every 1s'}
              >
                <RefreshCw className={cn('w-4 h-4 text-muted-foreground', refreshing && engineeringWorkerTab === 'developer' && !engineeringSnapshot && 'animate-spin')} />
              </button>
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
          </div>
          <div className="shrink-0 px-3 pt-3">
            <div className="flex shrink-0 justify-center">
              <div className="max-w-full overflow-x-auto [-webkit-overflow-scrolling:touch] [touch-action:pan-x]">
                <div className="inline-flex min-w-max items-center gap-1 rounded-xl border border-border bg-white p-1 dark:bg-card">
                  {([
                    { id: 'developer', label: 'Developer' },
                    { id: 'choreo', label: 'Choreo' },
                  ] as const).map(({ id, label }) => (
                    <button
                      key={id}
                      type="button"
                      onClick={() => setEngineeringWorkerTab(id)}
                      className={cn(
                        'inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[11px] font-medium whitespace-nowrap transition-colors',
                        engineeringWorkerTab === id
                          ? 'bg-white text-foreground shadow-sm border border-border dark:bg-card'
                          : 'text-muted-foreground hover:text-foreground hover:bg-secondary/20',
                      )}
                    >
                      {label}
                      <WorkerTabActivityDot active={id === 'developer' ? engineeringDeveloperActive : hasActiveChoreoPlans} />
                    </button>
                  ))}
                </div>
              </div>
            </div>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto p-3 scrollbar-hide">
            {engineeringWorkerTab === 'choreo' ? (
              <ChoreoOrchestrateLane />
            ) : (
            <>
            <div className="mb-3 grid grid-cols-2 gap-2">
              <div className="rounded-lg border border-yellow-200 bg-yellow-100/40 p-2 text-center">
                <div className="text-lg font-semibold text-yellow-700">{effectiveEngineeringSnapshot?.backlog ?? 0}</div>
                <div className="text-[10px] uppercase text-yellow-800/80">Backlog</div>
              </div>
              <div className="rounded-lg border border-indigo-200 bg-indigo-100/40 p-2 text-center">
                <div className="text-lg font-semibold text-indigo-700">{effectiveEngineeringSnapshot?.executing ?? 0}</div>
                <div className="text-[10px] uppercase text-indigo-800/80">Executing</div>
              </div>
              <div className="rounded-lg border border-amber-200 bg-amber-100/40 p-2 text-center">
                <div className="text-lg font-semibold text-amber-700">{effectiveEngineeringSnapshot?.blocked ?? 0}</div>
                <div className="text-[10px] uppercase text-amber-800/80">Blocked</div>
              </div>
              <div className="rounded-lg border border-emerald-200 bg-emerald-100/35 p-2 text-center">
                <div className="text-lg font-semibold text-emerald-700">{effectiveEngineeringSnapshot?.completed ?? 0}</div>
                <div className="text-[10px] uppercase text-emerald-800/80">Completed</div>
              </div>
              <div className="col-span-2 rounded-lg border border-red-200 bg-red-100/35 p-2 text-center">
                <div className="text-lg font-semibold text-red-700">{effectiveEngineeringSnapshot?.failed ?? 0}</div>
                <div className="text-[10px] uppercase text-red-800/80">Failed</div>
              </div>
            </div>
            <div className="mb-3">
              <div className="mb-2 text-[10px] font-medium uppercase text-muted-foreground">Diagnostics</div>
              <div className="space-y-2">
                <div className="flex items-center justify-between gap-3 rounded-lg bg-secondary/20 p-2">
                  <div className="flex min-w-0 items-center gap-2">
                    <RefreshCw className={cn('h-3.5 w-3.5', currentTask ? 'text-green-600' : backlogCount > 0 ? 'text-amber-600' : 'text-muted-foreground')} />
                    <div className="min-w-0">
                      <div className="text-[10px] uppercase text-muted-foreground">Choreo Worker</div>
                      <div className="truncate text-xs font-medium text-foreground">{workerDiagnosticLabel}</div>
                    </div>
                  </div>
                  <span className={cn('text-xs font-semibold', currentTask ? 'text-green-600' : backlogCount > 0 ? 'text-amber-600' : 'text-muted-foreground')}>
                    {currentTask ? 'Running' : backlogCount > 0 ? 'Queued' : 'Idle'}
                  </span>
                </div>
                <div className="flex items-center justify-between gap-3 rounded-lg bg-secondary/20 p-2">
                  <div className="flex min-w-0 items-center gap-2">
                    <Play className={cn('h-3.5 w-3.5', currentTask ? 'text-primary' : 'text-muted-foreground')} />
                    <div className="min-w-0">
                      <div className="text-[10px] uppercase text-muted-foreground">Execution</div>
                      <div className="truncate text-xs font-medium text-foreground">{executionDiagnosticLabel}</div>
                    </div>
                  </div>
                  <div className="text-right">
                    <div className={cn('text-xs font-semibold', currentTask ? 'text-primary' : 'text-muted-foreground')}>
                      {currentTask ? 'Executing' : 'Idle'}
                    </div>
                    <div className="text-[10px] text-muted-foreground">{executionSecondaryLabel}</div>
                  </div>
                </div>
              </div>
            </div>

            {currentTask ? (
              <div className="rounded-lg border border-border bg-card p-3 shadow-sm">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Active Task</p>
                    <p className="mt-1 text-sm font-semibold text-foreground">{currentTask.summary}</p>
                  </div>
                  <span className="rounded-full border border-indigo-200 bg-indigo-100 px-2 py-0.5 text-[10px] font-semibold uppercase text-indigo-700">
                    Executing
                  </span>
                </div>
                <div className="mt-3 grid grid-cols-2 gap-2 text-[11px]">
                  <div className="rounded-md border border-border bg-secondary/20 px-2.5 py-2">
                    <p className="text-muted-foreground">Issue</p>
                    <p className="mt-0.5 font-medium text-foreground">{currentTask.linearIdentifier || currentTask.taskType || 'engineering task'}</p>
                  </div>
                  <div className="rounded-md border border-border bg-secondary/20 px-2.5 py-2">
                    <p className="text-muted-foreground">Worker</p>
                    <p className="mt-0.5 font-medium text-foreground">{currentTask.leasedBy || 'engineering-choreo-worker'}</p>
                  </div>
                  <div className="rounded-md border border-border bg-secondary/20 px-2.5 py-2">
                    <p className="text-muted-foreground">Task</p>
                    <p className="mt-0.5 font-medium text-foreground">{currentTask.id.slice(0, 8)}...</p>
                  </div>
                  <div className="rounded-md border border-border bg-secondary/20 px-2.5 py-2">
                    <p className="text-muted-foreground">Lease</p>
                    <p className="mt-0.5 font-medium text-foreground">{leaseRemaining || 'active'}</p>
                  </div>
                </div>
                <div className="mt-3 flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
                  <span className="inline-flex items-center gap-1">
                    <Activity className="h-3.5 w-3.5" />
                    Choreo orchestration
                  </span>
                  {currentTask.source ? (
                    <span className="inline-flex items-center gap-1">
                      <Bot className="h-3.5 w-3.5" />
                      Source {currentTask.source}
                    </span>
                  ) : null}
                  {typeof currentTask.attemptCount === 'number' ? (
                    <span className="inline-flex items-center gap-1">
                      <RefreshCw className="h-3.5 w-3.5" />
                      Attempt {currentTask.attemptCount}
                    </span>
                  ) : null}
                </div>
              </div>
            ) : (
              <div className="rounded-lg border border-border bg-secondary/20 px-3 py-3">
                <p className="text-xs font-medium text-foreground">
                  No task is currently executing.
                </p>
                <p className="mt-1 text-[11px] text-muted-foreground">
                  Pending engineering issues are auto-claimed by choreo and moved into developer execution without opening the full code-runtime UI here.
                </p>
              </div>
            )}

            <div className="mt-3 border-t border-border px-1 pt-3 text-center text-[11px] text-muted-foreground">
              Developer worker runs asynchronously and hands completed execution back for review.
            </div>

            {engineeringLoading && !effectiveEngineeringSnapshot ? (
              <div className="mt-3 rounded-lg border border-border bg-secondary/10 px-3 py-2 text-[11px] text-muted-foreground">
                Loading engineering worker status…
              </div>
            ) : null}
            {engineeringError ? (
              <div className="mt-3 rounded-lg border border-red-200 bg-red-50/60 px-3 py-2 text-[11px] text-red-700">
                {engineeringError}
              </div>
            ) : null}
            </>
            )}
          </div>
        </div>
      </>
    );
  }

  if (isGrowthOps) {
    const growthWorkerActive = Boolean(growthActivity?.has_activity);
    const growthWorkerActivityCount = Math.max(
      growthActivity?.tasks_running ?? 0,
      growthActivity?.currently_executing ? 1 : 0,
      growthActivity?.tasks_pending ?? 0,
    );
    const growthHeaderHasActivity = growthWorkerActive || hasActiveChoreoPlans;

    return renderWorkerOverlay(
      variant,
      <>
        <div
          ref={panelRef}
          data-testid="worker-status-popover"
          className={growthPanelClassName}
          style={growthPanelStyle}
        >
          <div className="flex shrink-0 items-center justify-between border-b border-border bg-card px-4 py-3">
            <div className="flex min-w-0 flex-wrap items-center gap-2">
              <div className={cn('h-2 w-2 rounded-full', growthHeaderHasActivity ? 'bg-emerald-500 animate-pulse' : 'bg-gray-400')} />
              <span className="text-sm font-semibold text-foreground">Growth Worker</span>
              {growthWorkerActive ? (
                <WorkerActivePill active label={`${growthWorkerActivityCount || 1} Growth active`} />
              ) : null}
              {hasActiveChoreoPlans ? (
                <WorkerActivePill active label={`${choreoActiveCount} Choreo active`} />
              ) : null}
            </div>
            <div className="flex shrink-0 items-center gap-2">
              <button
                onClick={() => void refreshGrowthWorkerPanel()}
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
          <div className="flex min-h-0 flex-1 flex-col p-3">
            <div className="mb-3 flex shrink-0 justify-center">
              <div className="max-w-full overflow-x-auto [-webkit-overflow-scrolling:touch] [touch-action:pan-x]">
                <div className="inline-flex min-w-max items-center rounded-xl border border-border bg-white p-1 dark:bg-card">
                {growthTabs.map(({ id: tabId, label, workerKey }) => {
                  const tabActionable = tabId === 'choreo'
                    ? true
                    : workerKey
                      ? isWorkerActionable(workerKey)
                      : growthWorkerEnabled;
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
                      'rounded-lg px-2 py-1 text-[11px] font-medium whitespace-nowrap transition-colors inline-flex items-center gap-1 disabled:cursor-not-allowed disabled:opacity-55',
                      growthWorkerTab === tabId
                        ? 'bg-white text-foreground shadow-sm border border-border dark:bg-card'
                        : 'text-muted-foreground hover:text-foreground hover:bg-secondary/20'
                    )}
                  >
                    {label}
                    <WorkerTabActivityDot active={tabId === 'choreo' && hasActiveChoreoPlans} />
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
              {!growthWorkerEnabled && growthWorkerTab !== 'choreo' ? (
                <div className="flex h-full items-center justify-center px-4 text-center text-sm text-muted-foreground">
                  {growthWorkerPreview
                    ? 'Growth Worker is in preview mode for this workspace.'
                    : 'Growth Worker is disabled by platform controls.'}
                </div>
              ) : null}
              {/* 'overview' tab removed — growth scorecard now lives in
                  chat as the run_growth_overview ext-app card. */}

              {growthWorkerEnabled && growthWorkerTab === 'radar' ? (
                <div
                  data-testid="growth-worker-scroll-area"
                  className="h-full min-h-0 overflow-y-auto overflow-x-hidden bg-white p-3 [touch-action:pan-y] [overscroll-behavior:contain] [-webkit-overflow-scrolling:touch] dark:bg-card"
                >
                  <div className="mb-3 rounded-lg border border-border bg-card p-3">
                    <label className="block">
                      <span className="mb-1 block text-xs font-medium text-muted-foreground">Signal worker</span>
                      <select
                        value={signalWorkerMode}
                        onChange={(event) => setSignalWorkerMode(event.target.value as SignalWorkerMode)}
                        className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground outline-none transition-colors focus:border-primary"
                      >
                        <option value="radar">Demand Radar</option>
                        <option value="research">Research</option>
                      </select>
                    </label>
                  </div>

                  {signalWorkerMode === 'radar' ? <DemandRadar compact /> : null}

                  {signalWorkerMode === 'research' ? (
                    <div className="space-y-3 rounded-lg border border-border bg-card p-3">
                      <div className="flex items-center justify-between gap-3">
                        <div className="min-w-0">
                          <div className="flex items-center gap-2 text-sm font-semibold text-foreground">
                            <Search className="h-4 w-4 text-primary" />
                            <span>Research</span>
                          </div>
                          <div className="mt-1 text-xs text-muted-foreground">
                            Company research, ICP scoring, grid, and HTML report
                          </div>
                        </div>
                        <span className="rounded-full bg-secondary px-2 py-1 text-[11px] font-medium text-muted-foreground">
                          signal
                        </span>
                      </div>

                      <label className="block">
                        <span className="mb-1 block text-xs font-medium text-muted-foreground">Research brief</span>
                        <textarea
                          value={researchQuery}
                          onChange={(event) => setResearchQuery(event.target.value)}
                          placeholder="Describe the target market or companies to research"
                          rows={3}
                          className="w-full resize-none rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground outline-none transition-colors focus:border-primary"
                        />
                      </label>

                      <label className="block">
                        <span className="mb-1 block text-xs font-medium text-muted-foreground">ICP context</span>
                        <textarea
                          value={researchIcpContext}
                          onChange={(event) => setResearchIcpContext(event.target.value)}
                          placeholder="Add ICP criteria for scoring fit"
                          rows={3}
                          className="w-full resize-none rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground outline-none transition-colors focus:border-primary"
                        />
                      </label>

                      <label className="block">
                        <span className="mb-1 block text-xs font-medium text-muted-foreground">Max results</span>
                        <input
                          type="number"
                          min={1}
                          max={50}
                          value={researchMaxResults}
                          onChange={(event) => {
                            const next = Number.parseInt(event.target.value, 10);
                            setResearchMaxResults(Number.isFinite(next) ? Math.max(1, Math.min(50, next)) : 10);
                          }}
                          className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground outline-none transition-colors focus:border-primary"
                        />
                      </label>

                      <button
                        type="button"
                        onClick={generateGrowthResearch}
                        disabled={researchGenerating || researchQuery.trim().length === 0}
                        className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-primary px-3 py-2 text-sm font-semibold text-primary-foreground transition-colors hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-60"
                      >
                        {researchGenerating ? <RefreshCw className="h-4 w-4 animate-spin" /> : <Search className="h-4 w-4" />}
                        Run Research
                      </button>
                    </div>
                  ) : null}
                </div>
              ) : null}

              {growthWorkerEnabled && growthWorkerTab === 'simulation' ? (
                <div
                  data-testid="growth-worker-scroll-area"
                  className="h-full min-h-0 overflow-y-auto overflow-x-hidden bg-white p-3 [touch-action:pan-y] [overscroll-behavior:contain] [-webkit-overflow-scrolling:touch] dark:bg-card"
                >
                  <ExperimentLab compact />
                </div>
              ) : null}

              {growthWorkerEnabled && growthWorkerTab === 'leads' ? (
                <div
                  data-testid="growth-worker-scroll-area"
                  className="h-full min-h-0 overflow-y-auto overflow-x-hidden bg-white p-3 [touch-action:pan-y] [overscroll-behavior:contain] [-webkit-overflow-scrolling:touch] dark:bg-card"
                >
                  <LeadDiscovery compact />
                </div>
              ) : null}

              {growthWorkerEnabled && growthWorkerTab === 'playbook' ? (
                <div
                  data-testid="growth-worker-scroll-area"
                  className="h-full min-h-0 overflow-y-auto overflow-x-hidden bg-white p-3 [touch-action:pan-y] [overscroll-behavior:contain] [-webkit-overflow-scrolling:touch] dark:bg-card"
                >
                  <div className="mb-3 rounded-lg border border-border bg-card p-3">
                    <label className="block">
                      <span className="mb-1 block text-xs font-medium text-muted-foreground">Playbook worker</span>
                      <select
                        value={playbookWorkerMode}
                        onChange={(event) => setPlaybookWorkerMode(event.target.value as PlaybookWorkerMode)}
                        className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground outline-none transition-colors focus:border-primary"
                      >
                        <option value="builder">Playbook Builder</option>
                        <option value="content">Content Engine Generator</option>
                      </select>
                    </label>
                  </div>

                  {playbookWorkerMode === 'builder' ? <PlaybookBuilder compact inlineGenerate /> : null}

                  {playbookWorkerMode === 'content' ? (
                    <div className="space-y-3 rounded-lg border border-border bg-card p-3">
                      <div className="flex items-center justify-between gap-3">
                        <div className="min-w-0">
                          <div className="flex items-center gap-2 text-sm font-semibold text-foreground">
                            <FileText className="h-4 w-4 text-primary" />
                            <span>Content Engine Generator</span>
                          </div>
                          <div className="mt-1 text-xs text-muted-foreground">Content Skill Graph artifact worker</div>
                        </div>
                        <span className="rounded-full bg-secondary px-2 py-1 text-[11px] font-medium text-muted-foreground">
                          playbook
                        </span>
                      </div>

                      <label className="block">
                        <span className="mb-1 block text-xs font-medium text-muted-foreground">Topic</span>
                        <textarea
                          value={contentTopic}
                          onChange={(event) => setContentTopic(event.target.value)}
                          placeholder="Describe the content thesis or source idea"
                          rows={3}
                          className="w-full resize-none rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground outline-none transition-colors focus:border-primary"
                        />
                      </label>

                      <div className="space-y-2">
                        <div className="text-xs font-medium text-muted-foreground">Platforms</div>
                        <div className="grid grid-cols-2 gap-2">
                          {CONTENT_CHAIN_PLATFORM_OPTIONS.map((platform) => {
                            const checked = contentPlatforms.includes(platform.id);
                            return (
                              <button
                                key={platform.id}
                                type="button"
                                onClick={() => toggleContentPlatform(platform.id)}
                                className={cn(
                                  'flex items-center justify-between rounded-lg border px-3 py-2 text-left text-xs transition-colors',
                                  checked
                                    ? 'border-primary/40 bg-primary/10 text-foreground'
                                    : 'border-border bg-background text-muted-foreground hover:bg-secondary/50 hover:text-foreground'
                                )}
                              >
                                <span>{platform.label}</span>
                                {checked ? <CheckCircle className="h-3.5 w-3.5 text-primary" /> : null}
                              </button>
                            );
                          })}
                        </div>
                      </div>

                      <button
                        type="button"
                        onClick={generateContentChain}
                        disabled={contentGenerating || contentTopic.trim().length === 0 || contentPlatforms.length === 0}
                        className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-primary px-3 py-2 text-sm font-semibold text-primary-foreground transition-colors hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-60"
                      >
                        {contentGenerating ? <RefreshCw className="h-4 w-4 animate-spin" /> : <Zap className="h-4 w-4" />}
                        Generate chain
                      </button>
                    </div>
                  ) : null}
                </div>
              ) : null}

              {growthWorkerTab === 'choreo' ? (
                <div
                  data-testid="growth-worker-scroll-area"
                  className="h-full min-h-0 overflow-y-auto overflow-x-hidden bg-white p-3 [touch-action:pan-y] [overscroll-behavior:contain] [-webkit-overflow-scrolling:touch] dark:bg-card"
                >
                  <ChoreoOrchestrateLane />
                </div>
              ) : null}
            </div>
          </div>
        </div>
      </>
    );
  }

  if (opsDomain === 'legal') {
    // Legal currently has no domain workers — Choreo is the only lane.
    // Same fixed-position + z-index as the engineering / growth panels
    // (z-50 was being covered by other UI; the other panels use 11000).
    const legalPanelStyle: CSSProperties | undefined = isScreen
      ? undefined
      : {
          position: 'fixed',
          top: '64px',
          right: '16px',
          width: '420px',
          maxWidth: 'calc(100vw - 32px)',
          height: '640px',
          maxHeight: 'calc(100vh - 80px)',
          zIndex: 11000,
        };
    const legalPanelClassName = isScreen
      ? 'relative z-10 flex h-full w-full min-h-0 flex-col overflow-hidden bg-white dark:bg-card'
      : 'flex flex-col overflow-hidden rounded-2xl border border-border bg-white shadow-2xl dark:bg-card';
    const legalHeaderHasActivity = hasActiveChoreoPlans;
    return renderWorkerOverlay(
      variant,
      <>
        <div
          ref={panelRef}
          data-testid="worker-status-popover"
          className={legalPanelClassName}
          style={legalPanelStyle}
        >
          <div className="flex shrink-0 items-center justify-between border-b border-border bg-card px-4 py-3">
            <div className="flex min-w-0 flex-wrap items-center gap-2">
              <div className={cn('h-2 w-2 rounded-full', legalHeaderHasActivity ? 'bg-emerald-500 animate-pulse' : 'bg-gray-400')} />
              <span className="text-sm font-semibold text-foreground">Legal Worker</span>
              {hasActiveChoreoPlans ? (
                <WorkerActivePill active label={`${choreoActiveCount} Choreo active`} />
              ) : (
                <WorkerActivePill active={false} label="Choreo only" />
              )}
            </div>
            <div className="flex shrink-0 items-center gap-2">
              <button
                onClick={() => {
                  void refreshChoreoPlans();
                }}
                className="p-1.5 rounded-xl border border-border bg-card hover:bg-secondary/60 transition-colors"
                title="Refresh Choreo worker"
              >
                <RefreshCw className="w-4 h-4 text-muted-foreground" />
              </button>
              {!isScreen ? (
                <button
                  onClick={onClose}
                  className="p-1.5 rounded-xl border border-border bg-card hover:bg-secondary/60 transition-colors"
                  title="Close"
                >
                  <X className="w-4 h-4 text-muted-foreground" />
                </button>
              ) : null}
            </div>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto p-4">
            <ChoreoOrchestrateLane />
          </div>
          <div className="px-4 py-2 border-t border-border bg-secondary/20 text-center">
            <span className="text-[10px] text-muted-foreground">
              Choreo orchestrates planner / worker / verifier plans across the workspace
            </span>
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
  const adapterRunState = String(adaptiveReflection?.status || '').toLowerCase();
  const adapterActive = adapterRunState === 'running' || adapterRunState === 'queued' || adapterRunState === 'reflecting';
  const adapterBlocked = adapterRunState === 'blocked' || adapterRunState === 'error';
  const ingestionActive = Boolean(
    effectiveIngestionStatus.tasks_executing > 0 ||
    effectiveIngestionStatus.currently_executing
  );
  const researchActive = isExecuting;
  const bookkeeperActive = Boolean(
    (bookkeeperStatus?.tasks_executing ?? 0) > 0 ||
    bookkeeperStatus?.currently_executing
  );
  const financeTabActivity: Record<WorkerTab, boolean> = {
    ingestion: ingestionActive,
    research: researchActive,
    adapter: adapterActive,
    bookkeeper: bookkeeperActive,
    choreo: hasActiveChoreoPlans,
  };
  const financeHeaderHasActivity = Object.values(financeTabActivity).some(Boolean);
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

	  return renderWorkerOverlay(
      variant,
      <>
	      {/* Popover */}
      <div
        ref={panelRef}
        data-testid="worker-status-popover"
        className={unifiedPanelClassName}
        style={unifiedPanelStyle}
      >
	        {/* Header with Tabs */}
	        <div className="px-4 py-3 border-b border-border bg-card">
	          <div className="flex items-center justify-between mb-2">
	            <div className="flex min-w-0 flex-wrap items-center gap-2">
	              <div className={cn(
	                "w-2 h-2 rounded-full",
                  financeHeaderHasActivity
                    ? "bg-green-500 animate-pulse"
                    : activeTab === 'ingestion'
                    ? (
                      effectiveIngestionStatus.tasks_executing
                        ? "bg-green-500 animate-pulse"
                        : effectiveIngestionStatus.tasks_queued > 0
                          ? "bg-yellow-500"
                          : "bg-gray-400"
                    )
	                  : activeTab === 'research'
	                    ? (isExecuting ? "bg-green-500 animate-pulse" : hasQueued ? "bg-yellow-500" : "bg-gray-400")
                      : activeTab === 'adapter'
                        ? (adapterActive ? "bg-green-500 animate-pulse" : adapterBlocked ? "bg-red-500" : "bg-gray-400")
                      : activeTab === 'choreo'
                        ? (hasActiveChoreoPlans ? "bg-green-500 animate-pulse" : "bg-gray-400")
	                    : (bookkeeperStatus?.worker_running ? "bg-green-500 animate-pulse" : "bg-gray-400")
	              )} />
		              <span className="text-sm font-semibold text-foreground">Finance Worker</span>
                  {ingestionActive ? (
                    <WorkerActivePill active label="Ingestion active" />
                  ) : null}
                  {researchActive ? (
                    <WorkerActivePill active label="Research active" />
                  ) : null}
                  {adapterActive ? (
                    <WorkerActivePill active label="Adapter active" />
                  ) : null}
                  {bookkeeperActive ? (
                    <WorkerActivePill active label="Bookkeeper active" />
                  ) : null}
                  {hasActiveChoreoPlans ? (
                    <WorkerActivePill active label={`${choreoActiveCount} Choreo active`} />
                  ) : null}
	            </div>
	            <div className="flex shrink-0 items-center gap-1">
	              <button
	                onClick={() => {
                    if (activeTab === 'ingestion') {
                      setIngestionLoading(true);
                      fetchIngestionStatus(true);
                    } else if (activeTab === 'research') {
                      setLoading(true);
                      fetchStatus(true);
                    } else if (activeTab === 'adapter') {
                      fetchAdaptiveReflectionStatus();
                    } else if (activeTab === 'choreo') {
                      void refreshChoreoPlans();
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
          <div className="flex shrink-0 justify-center">
            <div className="max-w-full overflow-x-auto [-webkit-overflow-scrolling:touch] [touch-action:pan-x]">
              <div className="inline-flex min-w-max items-center gap-1 rounded-xl border border-border bg-white p-1 dark:bg-card">
                {([
                  { id: 'ingestion', label: 'Ingestion' },
                  { id: 'research', label: 'Research' },
                  { id: 'adapter', label: 'Adapter' },
                  { id: 'bookkeeper', label: 'Bookkeeper' },
                  { id: 'choreo', label: 'Choreo' },
                ] as const).map(({ id, label }) => (
                  <button
                    key={id}
                    type="button"
                    onClick={() => setActiveTab(id)}
                    className={cn(
                      'inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[11px] font-medium whitespace-nowrap transition-colors',
                      activeTab === id
                        ? 'bg-white text-foreground shadow-sm border border-border dark:bg-card'
                        : 'text-muted-foreground hover:text-foreground hover:bg-secondary/20',
                    )}
                  >
                    {label}
                    <WorkerTabActivityDot active={financeTabActivity[id]} />
                  </button>
                ))}
              </div>
            </div>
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

        {/* Adapter Tab Content */}
        {activeTab === 'adapter' && (
          <div className="max-h-[70vh] overflow-y-auto p-4">
            <AdaptiveReflectionPanel
              reflection={adaptiveReflection}
              loading={adaptiveReflectionLoading}
              error={adaptiveReflectionError}
              formatTimeAgo={formatTimeAgo}
            />
            <div className="mt-3 border-t border-border px-1 pt-3 text-center text-[11px] text-muted-foreground">
              Adapter turns live chat feedback, corrections, and failed skill outcomes into adapter generation work.
            </div>
          </div>
        )}

        {/* Choreo Tab Content */}
        {activeTab === 'choreo' && (
          <div className="max-h-[70vh] overflow-y-auto p-4">
            <ChoreoOrchestrateLane />
          </div>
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

        {/* Footer */}
        <div className="px-4 py-2 border-t border-border bg-secondary/20 text-center">
          <span className="text-[10px] text-muted-foreground">
            {activeTab === 'ingestion'
              ? 'Ingestion prepares finance inputs before research'
              : activeTab === 'research'
              ? 'Research improves confidence | Human review required for approval'
              : activeTab === 'adapter'
              ? 'Adapter learns from skill feedback and generates local adapter work'
              : activeTab === 'choreo'
              ? 'Choreo orchestrates planner / worker / verifier plans across the workspace'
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
  buttonRef,
}: {
  onClick: () => void;
  isActive: boolean;
  density?: DesktopHeaderDensity;
  buttonRef?: RefObject<HTMLButtonElement | null>;
}) {
  const { session } = useAuth();
  const { activeProfile } = useBusiness();
  const [hasWorkerActivity, setHasWorkerActivity] = useState(false);
  const lastVisibleCheckAtRef = useRef(0);
  const checkInFlightRef = useRef(false);
  const styles = LIVE_BUTTON_DENSITY_STYLES[density];
  const { hasActivePlans: hasActiveChoreoPlans } = useChoreoPlans({
    enabled: Boolean(session?.access_token && activeProfile?.id),
    activeOnly: true,
    limit: 1,
    pollMs: CHOREO_STATUS_POLL_MS,
  });
  const hasActivity = hasWorkerActivity || hasActiveChoreoPlans;

  useEffect(() => {
    if (!session?.access_token || !activeProfile?.id) return;

    const checkActivity = async () => {
      if (checkInFlightRef.current) return;
      checkInFlightRef.current = true;
      try {
        const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';
        const pathname = String(window.location?.pathname || '');
        const isGrowthRoute = pathname.includes('/growth');
        const isEngineeringRoute = pathname.includes('/engineering');
        const searchParams = new URLSearchParams(String(window.location?.search || ''));
        const monthKey = searchParams.get('month');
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
        let adapterActive = false;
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
          const adapterStatus = String(data?.adaptive_reflection?.status || '').toLowerCase();
          adapterActive = adapterStatus === 'running' || adapterStatus === 'queued' || adapterStatus === 'reflecting';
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

        let engineeringActive = false;
        if (isEngineeringRoute) {
          const tasksRes = await fetch(`${API_URL}/api/v1/tasks/?skip=0&limit=200&business_profile_id=${activeProfile.id}`, { headers });
          if (tasksRes.ok) {
            const rows = await tasksRes.json();
            if (Array.isArray(rows)) {
              const snapshot = buildEngineeringSnapshotFromRows(rows, monthKey);
              engineeringActive = Boolean((snapshot.executing ?? 0) > 0 || snapshot.currentTask);
            }
          }
        }

        setHasWorkerActivity(ingestionActive || researchActive || adapterActive || bookkeeperActive || growthActive || engineeringActive);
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
      ref={buttonRef}
      data-worker-trigger="true"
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
    // Fullscreen live modal: 15s is enough for live session status.
    const interval = setInterval(fetchStatus, 15000);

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
