import React, { useEffect, useState, useCallback, useRef, useMemo } from 'react';
import { SwipeArea } from '@/components/tasks/SwipeArea';
import { Task, TaskCard } from '@/components/tasks/TaskCard';
import { TaskDetailPanel, type TaskEditCapabilities, type TaskEditableDraft } from '@/components/tasks/TaskDetailPanel';
import { LeadSidePanel } from '@/components/growth/LeadSidePanel';
import { TaskValidationChatBar } from '@/components/tasks/TaskValidationChatBar';
import { type TaskFilterStatusOption, type TaskFiltersState } from '@/components/tasks/TaskFilters';
import { SessionReplayViewer, BrowserSession } from '@/components/replay/SessionReplayViewer';
import { WorkerStatusPopover, type GrowthContextSelection } from '@/components/tasks/WorkerStatusPanel';
import { UserProfile } from '@/components/auth/UserProfile';
import { MonthYearSelector } from '@/components/layout/MonthYearSelector';
import { GovernSubmodeSwitcher, PrimaryModeSwitcher } from '@/components/layout/ModeSwitchers';
import { InboxPopover } from '@/components/inbox/InboxPopover';
import { DesktopNavbarActionStrip, DesktopNavbarIdentity } from '@/components/layout/DesktopNavbar';
import { StimulirLogo } from '@/components/brand/StimulirLogo';
import { useToast } from '@/components/ui/toaster';
import apiClient from '@/lib/api/client';
import { capabilitiesApi } from '@/lib/api/capabilities';
import { useAuth } from '@/lib/auth/auth-context';
import { useBusiness } from '@/lib/business-context';
import { buildGovernCapabilityScope } from '@/lib/capabilities/scope';
import { useScopeStore, type MonthScope } from '@/lib/stores/scope-store';
import { cn } from '@/lib/utils';
import { traceLoad } from '@/lib/debug/load-trace';
import { useBusinessAiAccess } from '@/lib/hooks/useBusinessAiAccess';
import { useDesktopHeaderLayout } from '@/lib/hooks/useDesktopHeaderLayout';
import {
  readBootstrapTaskPage,
  readDesktopWorkspaceTasks,
  writeDesktopWorkspaceTasks,
} from '@/lib/ops/bootstrap-cache';
import {
  Check,
  X,
  MessageSquare,
  SkipForward,
  RefreshCw,
  Zap,
  Building2,
  Filter,
} from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom';
import { applyMonthScopeToTasks } from '@/lib/tasks/month-filter';
import { computeNextSelection } from '@/lib/tasks/selection';
import { isSelectAllShortcut } from '@/lib/tasks/keyboard-shortcuts';
import { buildContextPack, saveContextPack } from '@/lib/agent-chat/context-pack';
import { leadsApi, signalsApi } from '@/lib/api/growth';
import { isGovernModeEnabled } from '@/lib/govern-mode';
import { resyncIntegrationViaCapability } from '@/lib/api/integrations';
import {
  buildGrowthBoardCards,
  mapGrowthBoardCardToTask,
  normalizeLeadStageToGrowthLane,
  type GrowthPipelineLane,
} from '@/lib/growth/board-mapper';
import {
  createBankStatementJob,
  ingestBankStatementJob,
  pollUntilTerminal,
  uploadBankStatement,
} from '@/lib/api/bank-statements';
import {
  getDefaultGovernViewMode,
  getGovernViewModeFromPathname,
  getOpsBasePath,
  getOpsChatPath,
  getOpsGovernPath,
  readLastGovernViewMode,
  writeLastOpsPrimaryMode,
  writeLastGovernViewMode,
  type GovernViewMode,
} from '@/lib/ops/routing';


// Mock session data for demo
const MOCK_SESSION: BrowserSession = {
  id: 'session-1',
  taskId: 'task-1',
  startTime: '2024-01-15T10:00:00Z',
  endTime: '2024-01-15T10:02:30Z',
  duration: 150,
  url: 'https://app.booking.com/invoice/12345',
  title: 'Booking.com Invoice Processing',
  actions: [
    { id: 'a1', type: 'navigate', timestamp: 0, description: 'Navigated to Booking.com', url: 'https://booking.com' },
    { id: 'a2', type: 'click', timestamp: 5, description: 'Clicked Login button', element: '#login-btn', coordinates: { x: 80, y: 10 } },
    { id: 'a3', type: 'type', timestamp: 12, description: 'Entered email address', element: '#email-input', value: 'user@company.com' },
    { id: 'a4', type: 'click', timestamp: 18, description: 'Clicked password field', element: '#password-input', coordinates: { x: 50, y: 40 } },
    { id: 'a5', type: 'type', timestamp: 22, description: 'Entered password', element: '#password-input' },
    { id: 'a6', type: 'click', timestamp: 28, description: 'Submitted login form', element: '#submit-btn', coordinates: { x: 50, y: 60 } },
    { id: 'a7', type: 'navigate', timestamp: 35, description: 'Navigated to invoices page', url: 'https://booking.com/invoices' },
    { id: 'a8', type: 'click', timestamp: 45, description: 'Clicked invoice #12345', element: '.invoice-row', coordinates: { x: 30, y: 45 } },
    { id: 'a9', type: 'click', timestamp: 55, description: 'Downloaded PDF invoice', element: '#download-pdf', coordinates: { x: 70, y: 20 } },
    { id: 'a10', type: 'screenshot', timestamp: 60, description: 'Captured invoice screenshot' },
  ],
  screenshots: [
    { timestamp: 0, url: 'https://images.unsplash.com/photo-1460925895917-afdab827c52f?w=800&q=80' },
    { timestamp: 35, url: 'https://images.unsplash.com/photo-1551288049-bebda4e38f71?w=800&q=80' },
    { timestamp: 55, url: 'https://images.unsplash.com/photo-1554224155-6726b3ff858f?w=800&q=80' },
    { timestamp: 60, url: 'https://images.unsplash.com/photo-1586281380349-632531db7ed4?w=800&q=80' },
  ],
  networkRequests: [
    { id: 'n1', timestamp: 0, method: 'GET', url: 'https://booking.com/', status: 200, duration: 245, size: 52400 },
    { id: 'n2', timestamp: 28, method: 'POST', url: 'https://booking.com/api/auth/login', status: 200, duration: 890, size: 1024 },
    { id: 'n3', timestamp: 35, method: 'GET', url: 'https://booking.com/api/invoices', status: 200, duration: 340, size: 8500 },
    { id: 'n4', timestamp: 55, method: 'GET', url: 'https://booking.com/api/invoices/12345/pdf', status: 200, duration: 1200, size: 254000 },
  ],
};

type ViewMode = GovernViewMode;
type KanbanStatus = 'pending' | 'needs_context' | 'approved' | 'rejected' | 'leased' | 'failed';
type BoardLane = KanbanStatus | GrowthPipelineLane;
type OpsDomain = 'finance' | 'engineering' | 'growth' | 'legal';
type ContextDomain = 'finance_ops' | 'engineering_ops' | 'growth_ops' | 'legal_ops';
type GrowthLeadPanelTab = 'details' | 'activity' | 'notes' | 'artifacts';
const FINANCE_DEFAULT_LIST_STATUSES = new Set(['pending', 'approved', 'rejected', 'needs_context']);

interface KanbanLaneConfig {
  id: BoardLane;
  label: string;
  description: string;
  empty: string;
  dot: string;
  dropHint: string;
}

interface QuickFilterConfig {
  id: BoardLane;
  label: string;
  hideWhenZero?: boolean;
}

interface IntegrationConnectionSummary {
  id: string;
  provider?: string | null;
  source?: string | null;
  status?: string | null;
}

const FINANCE_KANBAN_LANES: KanbanLaneConfig[] = [
  {
    id: 'leased',
    label: 'Leased',
    description: 'Agent executing (manual add only)',
    empty: 'No agents running tasks',
    dot: 'bg-indigo-500',
    dropHint: 'Drop to assign an agent',
  },
  {
    id: 'pending',
    label: 'Pending',
    description: 'Human review needed',
    empty: 'No tasks waiting for review',
    dot: 'bg-yellow-500',
    dropHint: 'Drop to queue for review',
  },
  {
    id: 'needs_context',
    label: 'Needs Context',
    description: 'Waiting on missing info',
    empty: 'No context requests right now',
    dot: 'bg-primary',
    dropHint: 'Drop to flag missing context',
  },
  {
    id: 'failed',
    label: 'Failed',
    description: 'Agent failed or gave up',
    empty: 'No failed tasks',
    dot: 'bg-rose-500',
    dropHint: 'Agent-only status',
  },
  {
    id: 'approved',
    label: 'Approved',
    description: 'Ready to be filed',
    empty: 'No approvals yet',
    dot: 'bg-green-500',
    dropHint: 'Drop to approve',
  },
  {
    id: 'rejected',
    label: 'Rejected',
    description: 'Marked as not valid',
    empty: 'No rejections yet',
    dot: 'bg-red-500',
    dropHint: 'Drop to reject',
  },
];

const GROWTH_KANBAN_LANES: KanbanLaneConfig[] = [
  {
    id: 'signals',
    label: 'Signals',
    description: 'Drag to Qualified to convert',
    empty: 'No signals captured',
    dot: 'bg-blue-500',
    dropHint: 'Drop to qualify',
  },
  {
    id: 'qualified',
    label: 'Qualified',
    description: 'Ready for outreach',
    empty: 'No leads in qualified',
    dot: 'bg-cyan-500',
    dropHint: 'Drop to move to qualified',
  },
  {
    id: 'contacted',
    label: 'Contacted',
    description: 'Outreach sent',
    empty: 'No leads in contacted',
    dot: 'bg-indigo-500',
    dropHint: 'Drop to move to contacted',
  },
  {
    id: 'engaged',
    label: 'Engaged',
    description: 'Two-way conversation started',
    empty: 'No leads in engaged',
    dot: 'bg-green-500',
    dropHint: 'Drop to move to engaged',
  },
  {
    id: 'demo',
    label: 'Demo',
    description: 'Demo in progress',
    empty: 'No leads in demo',
    dot: 'bg-yellow-500',
    dropHint: 'Drop to move to demo',
  },
  {
    id: 'converted',
    label: 'Converted',
    description: 'Won opportunities',
    empty: 'No leads in converted',
    dot: 'bg-emerald-500',
    dropHint: 'Drop to mark converted',
  },
  {
    id: 'lost',
    label: 'Lost',
    description: 'Closed lost',
    empty: 'No leads in lost',
    dot: 'bg-red-500',
    dropHint: 'Drop to mark lost',
  },
];

const ENGINEERING_KANBAN_LANES: KanbanLaneConfig[] = [
  {
    id: 'pending',
    label: 'Backlog',
    description: 'Queued tasks awaiting execution',
    empty: 'No tasks queued in backlog',
    dot: 'bg-yellow-500',
    dropHint: 'Drop to queue task',
  },
  {
    id: 'leased',
    label: 'Executing',
    description: 'Developer worker is actively running',
    empty: 'No tasks currently executing',
    dot: 'bg-indigo-500',
    dropHint: 'Drop to assign to developer worker',
  },
  {
    id: 'needs_context',
    label: 'Blocked',
    description: 'Waiting on missing technical context',
    empty: 'No blocked tasks',
    dot: 'bg-primary',
    dropHint: 'Drop to mark blocked',
  },
  {
    id: 'approved',
    label: 'Completed',
    description: 'Work finished and validated',
    empty: 'No completed tasks yet',
    dot: 'bg-green-500',
    dropHint: 'Drop to mark complete',
  },
  {
    id: 'failed',
    label: 'Failed',
    description: 'Execution failed or errored',
    empty: 'No failed tasks',
    dot: 'bg-rose-500',
    dropHint: 'Execution-only status',
  },
  {
    id: 'rejected',
    label: 'Cancelled',
    description: 'Stopped or rejected by reviewer',
    empty: 'No cancelled tasks',
    dot: 'bg-red-500',
    dropHint: 'Drop to cancel task',
  },
];

const FINANCE_QUICK_FILTERS: QuickFilterConfig[] = [
  { id: 'pending', label: 'pending' },
  { id: 'needs_context', label: 'context' },
];

const GROWTH_QUICK_FILTERS: QuickFilterConfig[] = [
  { id: 'signals', label: 'signals' },
  { id: 'qualified', label: 'qualified' },
];

const ENGINEERING_QUICK_FILTERS: QuickFilterConfig[] = [
  { id: 'pending', label: 'backlog' },
  { id: 'needs_context', label: 'blocked' },
];

const FINANCE_FILTER_STATUS_OPTIONS: TaskFilterStatusOption[] = [
  { value: 'pending', label: 'Pending', color: 'bg-yellow-100 text-yellow-800 border-yellow-200' },
  { value: 'approved', label: 'Approved', color: 'bg-green-100 text-green-800 border-green-200' },
  { value: 'needs_context', label: 'Context', color: 'bg-[hsl(var(--accent,28_30%_95%))] text-primary border-primary/30' },
  { value: 'rejected', label: 'Rejected', color: 'bg-red-100 text-red-800 border-red-200' },
];

const ENGINEERING_FILTER_STATUS_OPTIONS: TaskFilterStatusOption[] = [
  { value: 'pending', label: 'Backlog', color: 'bg-yellow-100 text-yellow-800 border-yellow-200' },
  { value: 'leased', label: 'Executing', color: 'bg-indigo-100 text-indigo-800 border-indigo-200' },
  { value: 'needs_context', label: 'Blocked', color: 'bg-[hsl(var(--accent,28_30%_95%))] text-primary border-primary/30' },
  { value: 'approved', label: 'Completed', color: 'bg-green-100 text-green-800 border-green-200' },
  { value: 'failed', label: 'Failed', color: 'bg-rose-100 text-rose-800 border-rose-200' },
];

const GROWTH_FILTER_STATUS_OPTIONS: TaskFilterStatusOption[] = [
  { value: 'signals', label: 'Signals', color: 'bg-blue-100 text-blue-800 border-blue-200' },
  { value: 'qualified', label: 'Qualified', color: 'bg-cyan-100 text-cyan-800 border-cyan-200' },
  { value: 'contacted', label: 'Contacted', color: 'bg-indigo-100 text-indigo-800 border-indigo-200' },
  { value: 'engaged', label: 'Engaged', color: 'bg-green-100 text-green-800 border-green-200' },
  { value: 'demo', label: 'Demo', color: 'bg-yellow-100 text-yellow-800 border-yellow-200' },
  { value: 'converted', label: 'Converted', color: 'bg-emerald-100 text-emerald-800 border-emerald-200' },
  { value: 'lost', label: 'Lost', color: 'bg-red-100 text-red-800 border-red-200' },
];

const mapTask = (task: any): Task => {
  const tags = Array.isArray(task.tags) ? [...task.tags] : [];
  return ({
  id: task.id,
  type: task.task_type,
  summary: task.summary,
  amount: task.extracted_data?.amount,
  currency: task.extracted_data?.currency,
  confidence: task.confidence_score,
  status: task.status,
  createdAt: task.created_at,
  extractedData: task.extracted_data,
  sourceStatus: task.source_status || 'active',
  executionMode: task.execution_mode,
  sessionRecordingUrl: task.session_recording_url,
  sessionRecordingDuration: task.session_recording_duration,
  sourceTaskId: task.source_task_id,
  tags,
  leaseExpiresAt: task.lease_expires_at,
  leasedBy: task.leased_by,
  });
};

function isEngineeringTask(task: Task): boolean {
  const extracted = (task.extractedData || {}) as Record<string, any>;
  const rawDomain = (
    extracted.ops_domain ??
    extracted.operation_domain ??
    extracted.domain ??
    ''
  )
    .toString()
    .toLowerCase()
    .trim();

  const tagSet = new Set((task.tags || []).map((tag) => String(tag).toLowerCase().trim()));
  const taskType = String(task.type || '').toLowerCase().trim();

  if (rawDomain === 'engineering_ops' || rawDomain === 'engineering') return true;
  if (tagSet.has('engineering_ops') || tagSet.has('engineering')) return true;
  if (taskType === 'developer_task' || taskType.startsWith('engineering_')) return true;
  return false;
}

function isGrowthTask(task: Task): boolean {
  const extracted = (task.extractedData || {}) as Record<string, any>;
  const rawDomain = (
    extracted.ops_domain ??
    extracted.operation_domain ??
    extracted.domain ??
    ''
  )
    .toString()
    .toLowerCase()
    .trim();

  const tagSet = new Set((task.tags || []).map((tag) => String(tag).toLowerCase().trim()));
  const taskType = String(task.type || '').toLowerCase().trim();

  if (rawDomain === 'growth_ops' || rawDomain === 'growth') return true;
  if (tagSet.has('growth_ops') || tagSet.has('growth')) return true;
  if (taskType === 'growth_task' || taskType.startsWith('growth_')) return true;
  return false;
}

function isLegalTask(task: Task): boolean {
  const extracted = (task.extractedData || {}) as Record<string, any>;
  const rawDomain = (
    extracted.ops_domain ??
    extracted.operation_domain ??
    extracted.domain ??
    ''
  )
    .toString()
    .toLowerCase()
    .trim();

  const tagSet = new Set((task.tags || []).map((tag) => String(tag).toLowerCase().trim()));
  const taskType = String(task.type || '').toLowerCase().trim();

  if (rawDomain === 'legal_ops' || rawDomain === 'legal') return true;
  if (tagSet.has('legal_ops') || tagSet.has('legal')) return true;
  if (taskType === 'companies_house_filing' || taskType.startsWith('legal_')) return true;
  return false;
}

function matchesOpsDomain(task: Task, opsDomain: OpsDomain): boolean {
  if (opsDomain === 'engineering') {
    return isEngineeringTask(task);
  }
  if (opsDomain === 'growth') {
    return isGrowthTask(task);
  }
  if (opsDomain === 'legal') {
    return isLegalTask(task);
  }
  return !isEngineeringTask(task) && !isGrowthTask(task) && !isLegalTask(task);
}

function dedupeTasksById(tasks: Task[]): Task[] {
  const byId = new Map<string, Task>();
  for (const task of tasks) {
    const id = String(task?.id || '').trim();
    if (!id) continue;
    byId.set(id, task);
  }
  return Array.from(byId.values());
}

function mapRowsToScopedTasks(rows: any[], opsDomain: OpsDomain, monthScope: MonthScope): Task[] {
  const scopedTasks = dedupeTasksById(
    (Array.isArray(rows) ? rows : []).map(mapTask).filter((task) => matchesOpsDomain(task, opsDomain))
  ).sort((a, b) => (b.confidence ?? 0) - (a.confidence ?? 0));
  return applyMonthScopeToTasks(scopedTasks, monthScope, opsDomain);
}

function readCachedScopedTasks(
  profileId: string | null | undefined,
  opsDomain: OpsDomain,
  monthKey: string,
  monthScope: MonthScope
): { tasks: Task[]; source: 'workspace' | 'bootstrap' | null } {
  const normalizedProfileId = String(profileId || '').trim();
  if (!normalizedProfileId) {
    return { tasks: [], source: null };
  }

  const workspaceTasks = readDesktopWorkspaceTasks<Task>(normalizedProfileId, opsDomain, monthKey);
  if (Array.isArray(workspaceTasks) && workspaceTasks.length > 0) {
    return {
      tasks: applyMonthScopeToTasks(
        dedupeTasksById(workspaceTasks).filter((task) => matchesOpsDomain(task, opsDomain)),
        monthScope,
        opsDomain
      ),
      source: 'workspace',
    };
  }

  const bootstrapPage = readBootstrapTaskPage(normalizedProfileId, opsDomain, monthKey);
  if (bootstrapPage?.items?.length) {
    return {
      tasks: mapRowsToScopedTasks(bootstrapPage.items, opsDomain, monthScope),
      source: 'bootstrap',
    };
  }

  return { tasks: [], source: null };
}

function normalizeGrowthEntityType(value: unknown): '' | 'lead' | 'signal' {
  const raw = String(value || '').trim().toLowerCase();
  if (!raw) return '';
  if (raw === 'lead' || raw === 'growth_lead' || raw.endsWith('_lead')) return 'lead';
  if (raw === 'signal' || raw === 'growth_signal' || raw.endsWith('_signal')) return 'signal';
  if (raw.includes('lead')) return 'lead';
  if (raw.includes('signal')) return 'signal';
  return '';
}

function getGrowthEntityMetadata(task: Task): { entityType: string; entityId: string } {
  const extracted = (task.extractedData || {}) as Record<string, any>;
  const taskType = String(task.type || '').trim().toLowerCase();
  const rawTaskId = String(task.id || '').trim();
  const colonIndex = rawTaskId.indexOf(':');
  const prefixedKind = colonIndex > -1 ? rawTaskId.slice(0, colonIndex).trim().toLowerCase() : '';
  const prefixedId = colonIndex > -1 ? rawTaskId.slice(colonIndex + 1).trim() : '';
  let fallbackType = '';
  if (taskType === 'growth_lead' || prefixedKind === 'growth-lead' || prefixedKind === 'growth_lead') {
    fallbackType = 'lead';
  } else if (taskType === 'growth_signal' || prefixedKind === 'growth-signal' || prefixedKind === 'growth_signal') {
    fallbackType = 'signal';
  }

  const extractedEntityType = normalizeGrowthEntityType(extracted.growth_entity_type);
  const extractedEntityId = String(extracted.growth_entity_id || '').trim();
  const rawEntityId =
    extracted.raw && typeof extracted.raw === 'object'
      ? String((extracted.raw as Record<string, any>).id || '').trim()
      : '';
  return {
    entityType: extractedEntityType || fallbackType,
    entityId: extractedEntityId || prefixedId || rawEntityId,
  };
}

function buildTaskEditCapabilities(task: Task): TaskEditCapabilities {
  if (!isGrowthTask(task)) {
    if (isEngineeringTask(task)) {
      const engineeringReason = 'Amount and currency are not editable for engineering tasks.';
      return {
        amount: { editable: false, reason: engineeringReason },
        currency: { editable: false, reason: engineeringReason },
      };
    }
    return {};
  }

  const { entityType } = getGrowthEntityMetadata(task);
  if (entityType === 'lead') {
    const leadSpecificReason = 'Growth lead edits use lead-specific fields.';
    const financeFieldReason = 'This field is not used for growth leads.';
    return {
      summary: { editable: false, reason: leadSpecificReason },
      vendor: { editable: false, reason: leadSpecificReason },
      description: { editable: false, reason: leadSpecificReason },
      amount: { editable: false, reason: financeFieldReason },
      currency: { editable: false, reason: financeFieldReason },
      category: { editable: false, reason: financeFieldReason },
      date: { editable: false, reason: financeFieldReason },
      invoiceNumber: { editable: false, reason: financeFieldReason },
      dueOn: { editable: false, reason: financeFieldReason },
      tax: { editable: false, reason: financeFieldReason },
      taxCode: { editable: false, reason: financeFieldReason },
      vatNumber: { editable: false, reason: financeFieldReason },
      leadName: { editable: true },
      leadCompany: { editable: true },
      leadTitle: { editable: true },
      leadEmail: { editable: true },
      leadLinkedinUrl: { editable: true },
      leadStage: { editable: true },
      leadNotes: { editable: true },
      reason: leadSpecificReason,
    };
  }

  if (entityType !== 'signal' && !String(task.id).includes(':')) {
    // Task-backed growth records can use the shared task details patch endpoint.
    return {};
  }

  if (entityType === 'signal') {
    const signalEditReason = 'Growth signal edits support summary, source, and post context.';
    const readOnlyReason = 'This field is not editable for growth signals.';
    return {
      summary: { editable: true },
      vendor: { editable: true },
      description: { editable: true },
      amount: { editable: false, reason: readOnlyReason },
      currency: { editable: false, reason: readOnlyReason },
      category: { editable: false, reason: readOnlyReason },
      date: { editable: false, reason: readOnlyReason },
      invoiceNumber: { editable: false, reason: readOnlyReason },
      dueOn: { editable: false, reason: readOnlyReason },
      tax: { editable: false, reason: readOnlyReason },
      taxCode: { editable: false, reason: readOnlyReason },
      vatNumber: { editable: false, reason: readOnlyReason },
      leadName: { editable: false, reason: readOnlyReason },
      leadCompany: { editable: false, reason: readOnlyReason },
      leadTitle: { editable: false, reason: readOnlyReason },
      leadEmail: { editable: false, reason: readOnlyReason },
      leadLinkedinUrl: { editable: false, reason: readOnlyReason },
      leadStage: { editable: false, reason: readOnlyReason },
      leadNotes: { editable: false, reason: readOnlyReason },
      reason: signalEditReason,
    };
  }

  const readOnlyReason = 'This growth card is read-only in task details.';
  return {
    summary: { editable: false, reason: readOnlyReason },
    amount: { editable: false, reason: readOnlyReason },
    currency: { editable: false, reason: readOnlyReason },
    vendor: { editable: false, reason: readOnlyReason },
    category: { editable: false, reason: readOnlyReason },
    date: { editable: false, reason: readOnlyReason },
    description: { editable: false, reason: readOnlyReason },
    invoiceNumber: { editable: false, reason: readOnlyReason },
    dueOn: { editable: false, reason: readOnlyReason },
    tax: { editable: false, reason: readOnlyReason },
    taxCode: { editable: false, reason: readOnlyReason },
    vatNumber: { editable: false, reason: readOnlyReason },
    leadName: { editable: false, reason: readOnlyReason },
    leadCompany: { editable: false, reason: readOnlyReason },
    leadTitle: { editable: false, reason: readOnlyReason },
    leadEmail: { editable: false, reason: readOnlyReason },
    leadLinkedinUrl: { editable: false, reason: readOnlyReason },
    leadStage: { editable: false, reason: readOnlyReason },
    leadNotes: { editable: false, reason: readOnlyReason },
    reason: readOnlyReason,
  };
}

// Check if a leased task's lease has expired
function isLeaseExpired(task: Task): boolean {
  if (task.status !== 'leased' || !task.leaseExpiresAt) return false;
  return new Date(task.leaseExpiresAt) < new Date();
}

// Fetch a single task by ID (for stale lease detection)
async function fetchTaskById(taskId: string, accessToken: string, activeProfileId?: string): Promise<Task | null> {
  try {
    const url = activeProfileId
      ? `/api/v1/tasks/${taskId}?business_profile_id=${activeProfileId}`
      : `/api/v1/tasks/${taskId}`;
    const response = await apiClient.get(url, {
      headers: { Authorization: `Bearer ${accessToken}` },
    });
    return mapTask(response.data);
  } catch (error) {
    console.error(`Failed to refetch task ${taskId}:`, error);
    return null;
  }
}

const getKanbanStatus = (task: Task): KanbanStatus | null => {
  if (task.status === 'failed') return 'failed';
  if (task.status === 'leased') return 'leased';
  if (task.status === 'completed' || task.status === 'booked') return null;

  const needsContextTag = task.tags?.includes('needs_context');
  const needsReauthTag = task.tags?.includes('needs_reauth');
  // For board semantics and notifications, keep all human intervention under Needs Context.
  if (task.status === 'needs_context' || needsContextTag || needsReauthTag) {
    return 'needs_context';
  }

  if (task.status === 'approved') return 'approved';
  if (task.status === 'rejected') return 'rejected';

  if (task.status === 'pending') {
    return 'pending';
  }

  return null;
};

const GROWTH_STAGE_TAG_PREFIX = 'growth_stage:';

const getGrowthPipelineLane = (task: Task): GrowthPipelineLane => {
  const extracted = (task.extractedData || {}) as Record<string, any>;
  const tagMatch = (task.tags || []).find((tag) => String(tag).toLowerCase().startsWith(GROWTH_STAGE_TAG_PREFIX));
  if (tagMatch) {
    const tagStage = String(tagMatch).slice(GROWTH_STAGE_TAG_PREFIX.length).trim();
    if (tagStage) return normalizeLeadStageToGrowthLane(tagStage);
  }

  const rawExtractedStage =
    extracted.growth_stage ??
      extracted.pipeline_stage ??
      extracted.stage ??
      extracted.funnel_stage ??
      extracted.lead_stage;
  if (rawExtractedStage) return normalizeLeadStageToGrowthLane(rawExtractedStage);

  const taskType = String(task.type || '').toLowerCase();
  if (taskType.includes('radar') || taskType.includes('signal')) return 'signals';
  if (taskType.includes('lead')) return 'qualified';
  if (taskType.includes('playbook')) return 'engaged';
  if (taskType.includes('experiment')) return 'demo';
  if (task.status === 'approved') return 'converted';
  if (task.status === 'failed' || task.status === 'rejected') return 'lost';
  if (task.status === 'leased') return 'contacted';
  return 'signals';
};

const getBoardLane = (task: Task, opsDomain: OpsDomain): BoardLane | null => {
  if (opsDomain === 'growth') return getGrowthPipelineLane(task);
  return getKanbanStatus(task);
};

const isGrowthSwipeCandidate = (task: Task): boolean => {
  const lane = getGrowthPipelineLane(task);
  return lane !== 'converted' && lane !== 'lost';
};

const getFilterStatus = (task: Task, opsDomain: OpsDomain): string => {
  if (opsDomain === 'growth') {
    return getGrowthPipelineLane(task);
  }
  const lane = getKanbanStatus(task);
  if (lane === 'pending' || lane === 'needs_context' || lane === 'approved' || lane === 'rejected') {
    return lane;
  }
  return task.status;
};

interface DesktopSplitViewProps {
  opsWorkspace?: OpsDomain;
  opsDomain?: OpsDomain;
}

const DEFAULT_TASK_FILTERS = (): TaskFiltersState => ({
  status: [],
  type: [],
  confidenceRange: [0, 100],
});

const VISIBILITY_RESUME_REFRESH_MS = 5 * 60_000;
const INITIAL_TASK_PAGE_SIZE = 50;
const REFRESH_TASK_PAGE_SIZE = 200;

function scheduleAfterFirstPaint(callback: () => void): () => void {
  if (typeof window === 'undefined') {
    callback();
    return () => {};
  }

  const requestIdle = typeof window.requestIdleCallback === 'function'
    ? window.requestIdleCallback.bind(window)
    : null;
  const cancelIdle = typeof window.cancelIdleCallback === 'function'
    ? window.cancelIdleCallback.bind(window)
    : null;

  if (requestIdle && cancelIdle) {
    const idleId = requestIdle(callback, { timeout: 350 });
    return () => cancelIdle(idleId);
  }

  const timeoutId = globalThis.setTimeout(callback, 80);
  return () => globalThis.clearTimeout(timeoutId);
}

function defaultViewModeForDomain(opsDomain: OpsDomain): ViewMode {
  return opsDomain === 'engineering' || opsDomain === 'growth' ? 'kanban' : 'swipe';
}

function sanitizeViewModeForDomain(mode: unknown, opsDomain: OpsDomain): ViewMode {
  const value = String(mode || '').trim().toLowerCase();
  if (value === 'list') return 'list';
  if (value === 'kanban') return 'kanban';
  if (value === 'swipe' && opsDomain === 'finance') return 'swipe';
  return defaultViewModeForDomain(opsDomain);
}

type PersistedDesktopUiState = {
  viewMode?: ViewMode;
  filters?: TaskFiltersState;
  focusedTaskId?: string | null;
  showLivePopover?: boolean;
  filtersOpen?: boolean;
};

function desktopUiStateKey(opsDomain: OpsDomain, activeProfileId?: string): string {
  return `stimulir:desktop_ui_state:v1:${opsDomain}:${activeProfileId || 'none'}`;
}

function sanitizeFilters(value: unknown): TaskFiltersState {
  const fallback = DEFAULT_TASK_FILTERS();
  if (!value || typeof value !== 'object') return fallback;
  const raw = value as Partial<TaskFiltersState>;
  const status = Array.isArray(raw.status)
    ? raw.status.map((item) => String(item || '').trim()).filter(Boolean)
    : fallback.status;
  const type = Array.isArray(raw.type)
    ? raw.type.map((item) => String(item || '').trim()).filter(Boolean)
    : fallback.type;
  const min = Number(Array.isArray(raw.confidenceRange) ? raw.confidenceRange[0] : fallback.confidenceRange[0]);
  const max = Number(Array.isArray(raw.confidenceRange) ? raw.confidenceRange[1] : fallback.confidenceRange[1]);
  return {
    status,
    type,
    confidenceRange: [
      Number.isFinite(min) ? Math.max(0, Math.min(100, min)) : fallback.confidenceRange[0],
      Number.isFinite(max) ? Math.max(0, Math.min(100, max)) : fallback.confidenceRange[1],
    ],
  };
}

function readDesktopUiState(key: string, opsDomain: OpsDomain): PersistedDesktopUiState | null {
  try {
    const raw = localStorage.getItem(key);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as PersistedDesktopUiState;
    return {
      viewMode: sanitizeViewModeForDomain(parsed.viewMode, opsDomain),
      filters: sanitizeFilters(parsed.filters),
      focusedTaskId: parsed.focusedTaskId ? String(parsed.focusedTaskId) : null,
      showLivePopover: Boolean(parsed.showLivePopover),
      filtersOpen: Boolean(parsed.filtersOpen),
    };
  } catch {
    return null;
  }
}

function writeDesktopUiState(key: string, value: PersistedDesktopUiState): void {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // ignore
  }
}

export function DesktopSplitView({ opsWorkspace, opsDomain: legacyOpsDomain }: DesktopSplitViewProps) {
  const opsDomain = opsWorkspace || legacyOpsDomain || 'finance';
  const location = useLocation();
  const navigate = useNavigate();
  const [tasks, setTasks] = useState<Task[]>([]);
  const [allTasks, setAllTasks] = useState<Task[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedTask, setSelectedTask] = useState<Task | null>(null);
  const [isPanelOpen, setIsPanelOpen] = useState(false);
  const [isNarrowViewport, setIsNarrowViewport] = useState(false);
  const [selectedGrowthLeadId, setSelectedGrowthLeadId] = useState<string | null>(null);
  const [selectedGrowthLeadTab, setSelectedGrowthLeadTab] = useState<GrowthLeadPanelTab>('details');
  const [isFiltersOpen, setIsFiltersOpen] = useState(false);
  const [showReplay, setShowReplay] = useState(false);
  const [isValidationChatOpen, setIsValidationChatOpen] = useState(false);
  const [selectedTaskIds, setSelectedTaskIds] = useState<Set<string>>(new Set());
  const [lastSelectedTaskId, setLastSelectedTaskId] = useState<string | null>(null);
  const [viewMode, setViewMode] = useState<ViewMode>(defaultViewModeForDomain(opsDomain));
  const [showLivePopover, setShowLivePopover] = useState(false);
  const [focusedTaskId, setFocusedTaskId] = useState<string | null>(null);
  const [draggedTaskId, setDraggedTaskId] = useState<string | null>(null);
  const [dragOverLane, setDragOverLane] = useState<BoardLane | null>(null);
  const [isKanbanPanning, setIsKanbanPanning] = useState(false);
  const [filters, setFilters] = useState<TaskFiltersState>(DEFAULT_TASK_FILTERS);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [bankStatementUploadBusy, setBankStatementUploadBusy] = useState(false);
  const [leasedLaneSyncing, setLeasedLaneSyncing] = useState(false);
  const [engineeringLinearSyncing, setEngineeringLinearSyncing] = useState(false);
  const [keyboardHintPhase, setKeyboardHintPhase] = useState<'show' | 'fade' | 'hidden'>('show');
  const lastVisibleFetchAtRef = useRef(0);
  const didKickoffInitialFetchRef = useRef(false);
  const activeTaskFetchIdRef = useRef(0);
  const activeTaskFetchScopeRef = useRef('');
  const sseRefreshTimerRef = useRef<number | null>(null);
  const kanbanScrollRef = useRef<HTMLDivElement | null>(null);
  const kanbanPanRef = useRef({ startX: 0, startScrollLeft: 0 });
  const workerButtonRef = useRef<HTMLButtonElement | null>(null);

  const { session } = useAuth();
  const { activeProfile, loading: businessLoading } = useBusiness();
  const { data: aiAccessData, loading: aiAccessLoading, getFeature } = useBusinessAiAccess({ businessProfileId: activeProfile?.id ?? null });
  const continuityStateKey = useMemo(
    () => desktopUiStateKey(opsDomain, activeProfile?.id),
    [opsDomain, activeProfile?.id]
  );
  const skipNextUiPersistRef = useRef(true);
  const { addToast } = useToast();
  const monthScope = useScopeStore((state) => state.monthScope);
  const scopeHydrated = useScopeStore((state) => state.hasHydrated);
  const monthKey = `${monthScope.year}-${String(monthScope.month).padStart(2, '0')}`;
  const headerLayout = useDesktopHeaderLayout('govern');
  const governModeEnabled = isGovernModeEnabled(activeProfile);
  const basePath = getOpsBasePath(opsDomain);
  const requestedTaskId = useMemo(
    () => String(new URLSearchParams(location.search).get('taskId') || '').trim(),
    [location.search]
  );
  const routeViewMode = useMemo(
    () => getGovernViewModeFromPathname(location.pathname, opsDomain),
    [location.pathname, opsDomain]
  );
  const preferredGovernMode = useMemo(
    () =>
      routeViewMode ||
      readLastGovernViewMode(opsDomain, activeProfile?.id) ||
      getDefaultGovernViewMode(opsDomain),
    [activeProfile?.id, opsDomain, routeViewMode]
  );
  const taskFetchScopeKey = useMemo(
    () => `${opsDomain}:${activeProfile?.id || 'none'}:${monthKey}`,
    [activeProfile?.id, monthKey, opsDomain]
  );
  const contextDomain: ContextDomain =
    opsDomain === 'engineering'
      ? 'engineering_ops'
      : opsDomain === 'growth'
        ? 'growth_ops'
        : opsDomain === 'legal'
          ? 'legal_ops'
          : 'finance_ops';
  const contextPathBase =
    opsDomain === 'engineering'
      ? '/ops/engineering/context'
      : opsDomain === 'growth'
        ? '/ops/growth/context'
        : opsDomain === 'legal'
          ? '/ops/legal/context'
          : '/ops/finance/context';
  const kanbanLanes =
    opsDomain === 'engineering'
      ? ENGINEERING_KANBAN_LANES
      : opsDomain === 'growth'
      ? GROWTH_KANBAN_LANES
      : FINANCE_KANBAN_LANES;
  const quickFilters =
    opsDomain === 'engineering'
      ? ENGINEERING_QUICK_FILTERS
      : opsDomain === 'growth'
      ? GROWTH_QUICK_FILTERS
      : FINANCE_QUICK_FILTERS;
  const filterStatusOptions =
    opsDomain === 'engineering'
      ? ENGINEERING_FILTER_STATUS_OPTIONS
      : opsDomain === 'growth'
        ? GROWTH_FILTER_STATUS_OPTIONS
        : FINANCE_FILTER_STATUS_OPTIONS;
  const quickValidationFeature = getFeature('quick_validation');
  const quickValidationEnabled = Boolean(quickValidationFeature?.accessible);
  const headerGroupGapClass = headerLayout.density === 'dense' ? 'gap-1' : headerLayout.density === 'compact' ? 'gap-1.5' : 'gap-3';

  useEffect(() => {
    // Ensure portals (e.g. LiveSessionModal) inherit the Finance Ops theme variables.
    document.documentElement.classList.add('finance-ops-theme');
    document.body.classList.add('finance-ops-theme');
    return () => {
      document.documentElement.classList.remove('finance-ops-theme');
      document.body.classList.remove('finance-ops-theme');
    };
  }, []);

  useEffect(() => {
    // Show keyboard shortcuts briefly on load, then fully remove so it can't overlap the action bar.
    const fadeT = window.setTimeout(() => setKeyboardHintPhase('fade'), 2200);
    const hideT = window.setTimeout(() => setKeyboardHintPhase('hidden'), 3200);
    return () => {
      window.clearTimeout(fadeT);
      window.clearTimeout(hideT);
    };
  }, []);

  useEffect(() => {
    const persisted = readDesktopUiState(continuityStateKey, opsDomain);
    setViewMode(routeViewMode || persisted?.viewMode || defaultViewModeForDomain(opsDomain));
    setFilters(persisted?.filters || DEFAULT_TASK_FILTERS());
    setFocusedTaskId(persisted?.focusedTaskId || null);
    setShowLivePopover(Boolean(persisted?.showLivePopover));
    setIsFiltersOpen(Boolean(persisted?.filtersOpen));
    skipNextUiPersistRef.current = true;
  }, [continuityStateKey, opsDomain, routeViewMode]);

  useEffect(() => {
    if (skipNextUiPersistRef.current) {
      skipNextUiPersistRef.current = false;
      return;
    }
    writeDesktopUiState(continuityStateKey, {
      viewMode: sanitizeViewModeForDomain(viewMode, opsDomain),
      filters,
      focusedTaskId,
      showLivePopover,
      filtersOpen: isFiltersOpen,
    });
  }, [continuityStateKey, filters, focusedTaskId, isFiltersOpen, opsDomain, showLivePopover, viewMode]);

  useEffect(() => {
    writeLastGovernViewMode(opsDomain, viewMode, activeProfile?.id);
    writeLastOpsPrimaryMode(opsDomain, 'govern', activeProfile?.id, monthKey);
  }, [activeProfile?.id, monthKey, opsDomain, viewMode]);

  useEffect(() => {
    if (location.pathname !== basePath && location.pathname !== `${basePath}/`) return;
    navigate(
      getOpsGovernPath(opsDomain, preferredGovernMode, {
        taskId: requestedTaskId || undefined,
        monthKey,
      }),
      { replace: true }
    );
  }, [basePath, location.pathname, monthKey, navigate, opsDomain, preferredGovernMode, requestedTaskId]);

  useEffect(() => {
    const update = () => {
      try {
        setIsNarrowViewport(window.matchMedia('(max-width: 1023px)').matches);
      } catch {
        setIsNarrowViewport(false);
      }
    };
    update();
    window.addEventListener('resize', update);
    return () => window.removeEventListener('resize', update);
  }, []);

  useEffect(() => {
    // Prevent cross-ops visual bleed while the next scoped fetch is loading.
    traceLoad('desktop.state.reset', {
      opsDomain,
      activeProfileId: activeProfile?.id || null,
    });
    activeTaskFetchIdRef.current += 1;
    activeTaskFetchScopeRef.current = taskFetchScopeKey;
    const restored = readCachedScopedTasks(activeProfile?.id, opsDomain, monthKey, monthScope);
    if (restored.tasks.length > 0) {
      setAllTasks(restored.tasks);
      setTasks(restored.tasks);
      setLoading(false);
      traceLoad('desktop.state.restore.cached', {
        opsDomain,
        activeProfileId: activeProfile?.id || null,
        source: restored.source,
        count: restored.tasks.length,
      });
    } else {
      setLoading(true);
      setTasks([]);
      setAllTasks([]);
      traceLoad('desktop.state.restore.miss', {
        opsDomain,
        activeProfileId: activeProfile?.id || null,
      });
    }
    setSelectedTask(null);
    setSelectedTaskIds(new Set());
    setLastSelectedTaskId(null);
    setFocusedTaskId(null);
    setSelectedGrowthLeadId(null);
    setSelectedGrowthLeadTab('details');
    didKickoffInitialFetchRef.current = false;
  }, [activeProfile?.id, monthKey, monthScope, opsDomain, taskFetchScopeKey]);

  useEffect(() => {
    traceLoad(loading ? 'ui.loader.tasks.show' : 'ui.loader.tasks.hide', {
      opsDomain,
      activeProfileId: activeProfile?.id || null,
      allTaskCount: allTasks.length,
      visibleTaskCount: tasks.length,
    });
  }, [activeProfile?.id, allTasks.length, loading, opsDomain, tasks.length]);

  const laneCounts = useMemo(() => {
    const counts: Record<KanbanStatus, number> = {
      pending: 0,
      needs_context: 0,
      approved: 0,
      rejected: 0,
      leased: 0,
      failed: 0,
    };
    for (const task of allTasks) {
      const lane = getKanbanStatus(task);
      if (lane) counts[lane] += 1;
    }
    return counts;
  }, [allTasks]);

  const boardLaneCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const lane of kanbanLanes) counts[lane.id] = 0;
    for (const task of allTasks) {
      const lane = getBoardLane(task, opsDomain);
      if (lane && lane in counts) counts[lane] += 1;
    }
    return counts;
  }, [allTasks, kanbanLanes, opsDomain]);

  const engineeringSnapshot = useMemo(() => {
    if (opsDomain !== 'engineering') {
      return undefined;
    }
    const activeTask = allTasks.find((task) => getKanbanStatus(task) === 'leased') || null;
    return {
      backlog: laneCounts.pending,
      executing: laneCounts.leased,
      blocked: laneCounts.needs_context,
      completed: laneCounts.approved,
      failed: laneCounts.failed,
      currentTask: activeTask
        ? {
            id: activeTask.id,
            summary: activeTask.summary,
            status: activeTask.status,
            taskType: activeTask.type,
            linearIdentifier: String(
              (activeTask.extractedData || {}).linear?.identifier ||
              (activeTask.extractedData || {}).identifier ||
              ''
            ).trim() || undefined,
            leasedBy: activeTask.leasedBy || undefined,
            leaseExpiresAt: activeTask.leaseExpiresAt || undefined,
            source:
              String(
                (activeTask.extractedData || {}).source ||
                (activeTask.extractedData || {}).source_kind ||
                ((activeTask.extractedData || {}).linear ? 'linear' : '')
              ).trim() || undefined,
          }
        : null,
    };
  }, [allTasks, laneCounts, opsDomain]);

  const toggleTaskSelection = useCallback((taskId: string) => {
    setSelectedTaskIds((prev) => {
      const next = new Set(prev);
      if (next.has(taskId)) next.delete(taskId);
      else next.add(taskId);
      return next;
    });
    setLastSelectedTaskId(taskId);
  }, []);

  const handleListTaskSelect = useCallback(
    (task: Task, modifiers: { shiftKey: boolean; ctrlOrMetaKey: boolean }) => {
      const result = computeNextSelection({
        orderedIds: tasks.map((t) => t.id),
        selectedIds: selectedTaskIds,
        lastSelectedId: lastSelectedTaskId,
        clickedId: task.id,
        shiftKey: modifiers.shiftKey,
        ctrlOrMetaKey: modifiers.ctrlOrMetaKey,
      });

      setSelectedTaskIds(result.selectedIds);
      setLastSelectedTaskId(result.lastSelectedId);
      setSelectedTask(result.selectedIds.size === 0 ? null : task);
    },
    [tasks, selectedTaskIds, lastSelectedTaskId]
  );

  useEffect(() => {
    setSelectedTaskIds((prev) => {
      if (prev.size === 0) return prev;
      const idSet = new Set(allTasks.map((t) => t.id));
      const next = new Set(Array.from(prev).filter((id) => idSet.has(id)));
      return next;
    });
  }, [allTasks]);

  useEffect(() => {
    if (viewMode !== 'list') return;
    setSelectedTaskIds((prev) => {
      if (prev.size === 0) return prev;
      const visibleSet = new Set(tasks.map((task) => task.id));
      const next = new Set(Array.from(prev).filter((id) => visibleSet.has(id)));
      if (next.size === prev.size) return prev;
      return next;
    });
  }, [tasks, viewMode]);

  useEffect(() => {
    if (viewMode !== 'list' && selectedTaskIds.size > 0) {
      setSelectedTaskIds(new Set());
      setLastSelectedTaskId(null);
    }
  }, [viewMode, selectedTaskIds.size]);

  const openContextStudio = useCallback(
    (
      taskId: string,
      seed?: string,
      prompt?: string,
      contextTasks: Task[] = [],
      autoStartVoice: boolean = false
    ) => {
      const monthKey = `${monthScope.year}-${String(monthScope.month).padStart(2, '0')}`;
      const params = new URLSearchParams();
      params.set('month', monthKey);
      if (seed) params.set('seed', seed);
      if (prompt) params.set('prompt', prompt);
      if (autoStartVoice) params.set('voice', '1');
      const contextPack = buildContextPack({
        mode: viewMode,
        monthKey,
        taskId,
        tasks: contextTasks,
        seed,
        domain: contextDomain,
      });
      const ctxRef = saveContextPack(contextPack);
      params.set('ctxRef', ctxRef);
      navigate(`${contextPathBase}/${taskId}?${params.toString()}`);
    },
    [monthScope.month, monthScope.year, navigate, viewMode, contextDomain, contextPathBase]
  );

  const handleSelectPrimaryMode = useCallback(
    (mode: 'chat' | 'govern') => {
      if (mode === 'govern') return;
      // Always open a fresh chat when switching from govern → chat.
      // Resuming a stale session is confusing when the user explicitly clicks "Chat".
      navigate(
        getOpsChatPath(opsDomain, {
          monthKey,
          freshToken: String(Date.now()),
        })
      );
    },
    [monthKey, navigate, opsDomain]
  );

  const handleSelectGovernSubmode = useCallback(
    (mode: ViewMode) => {
      const taskIdForRoute = selectedTask?.id || requestedTaskId || '';
      navigate(
        getOpsGovernPath(opsDomain, mode, {
          taskId: taskIdForRoute || undefined,
          monthKey,
        })
      );
    },
    [monthKey, navigate, opsDomain, requestedTaskId, selectedTask?.id]
  );

  const handleGrowthWorkerSelect = useCallback(
    (selection: GrowthContextSelection) => {
      // No right dock in GrowthOps. Select the matching card and open the bottom Context bar.
      if (opsDomain !== 'growth') return;
      const entityId = String(selection.entityId || selection.id || '');
      const entityType = normalizeGrowthEntityType(selection.entityType);
      const match =
        allTasks.find((t) => {
          const extracted = (t.extractedData || {}) as Record<string, any>;
          return normalizeGrowthEntityType(extracted.growth_entity_type) === entityType && String(extracted.growth_entity_id || '') === entityId;
        }) || null;
      if (match) {
        setSelectedTask(match);
        setIsPanelOpen(true);
      }
      setIsValidationChatOpen(true);
      addToast(match ? `Focused: ${selection.title}` : 'Open Context to discuss worker item', 'info', 2000);
    },
    [addToast, allTasks, opsDomain]
  );

  const handleAttachBankStatement = useCallback(
    async (file: File) => {
      if (opsDomain !== 'finance') {
        addToast('Bank statement intake is only available in Finance workspace.', 'info');
        return;
      }
      if (!activeProfile?.id) {
        addToast('Select a business profile before uploading a bank statement.', 'warning');
        return;
      }

      setBankStatementUploadBusy(true);
      try {
        addToast(`Uploading ${file.name}...`, 'info', 1800);
        const upload = await uploadBankStatement(file, activeProfile.id);
        const job = await createBankStatementJob({
          business_profile_id: activeProfile.id,
          input_file_url: upload.input_file_url,
        });
        const finished = await pollUntilTerminal(job.job_id, {
          timeoutMs: 300_000,
          intervalMs: 2_000,
        });
        if (finished.status !== 'completed') {
          throw new Error(finished.error || 'Bank statement extraction failed');
        }
        const ingest = await ingestBankStatementJob(job.job_id, activeProfile.id);
        if (ingest.tasks_created > 0) {
          addToast(
            `Created ${ingest.tasks_created} bank transaction task${ingest.tasks_created === 1 ? '' : 's'}.`,
            'success',
            3200
          );
        } else {
          addToast(`No new tasks created (${ingest.tasks_deduped} duplicates skipped).`, 'info', 3200);
        }
      } catch (err: any) {
        addToast(err?.message || 'Bank statement ingestion failed', 'error');
      } finally {
        setBankStatementUploadBusy(false);
      }
    },
    [activeProfile?.id, addToast, opsDomain]
  );

  const fetchTasks = useCallback(async (isManualRefresh = false, reason = 'unknown'): Promise<Task[]> => {
    const fetchId = activeTaskFetchIdRef.current + 1;
    activeTaskFetchIdRef.current = fetchId;
    const fetchScopeKey = taskFetchScopeKey;
    activeTaskFetchScopeRef.current = fetchScopeKey;
    const isStaleFetch = () =>
      activeTaskFetchIdRef.current !== fetchId || activeTaskFetchScopeRef.current !== fetchScopeKey;

    traceLoad('desktop.tasks.fetch.start', {
      reason,
      isManualRefresh,
      opsDomain,
      businessLoading,
      activeProfileId: activeProfile?.id || null,
    });
    if (businessLoading) {
      traceLoad('desktop.tasks.fetch.skip', { reason, cause: 'business_loading' });
      if (isManualRefresh) setIsRefreshing(false);
      return [];
    }
    if (!activeProfile?.id) {
      traceLoad('desktop.tasks.fetch.skip', { reason, cause: 'missing_active_profile' });
      setAllTasks([]);
      setTasks([]);
      setLoading(false);
      if (isManualRefresh) setIsRefreshing(false);
      return [];
    }

    if (isManualRefresh) setIsRefreshing(true);
    try {
      const shouldLazyHydrateRemaining =
        reason === 'initial-load' ||
        reason === 'scope.month-change' ||
        reason === 'ui.header-refresh' ||
        reason === 'ui.empty-refresh';

      if (opsDomain === 'growth') {
        // Growth API enforces limit <= 200; fetch in pages to avoid 422.
        const pageSize = shouldLazyHydrateRemaining ? INITIAL_TASK_PAGE_SIZE : REFRESH_TASK_PAGE_SIZE;
        const fetchSignalsPage = async (offset: number) => {
          return (
            await signalsApi.list({
              stage: 'signal',
              limit: pageSize,
              offset,
              business_profile_id: activeProfile.id,
            })
          ) || [];
        };
        const fetchLeadsPage = async (offset: number) => {
          return (
            await leadsApi.list({
              limit: pageSize,
              offset,
              business_profile_id: activeProfile.id,
            })
          ) || [];
        };

        const mapGrowthRows = (signalsRows: any[], leadsRows: any[]) => {
          return applyMonthScopeToTasks(
            buildGrowthBoardCards(signalsRows || [], leadsRows || []).map(mapGrowthBoardCardToTask),
            monthScope,
            opsDomain
          );
        };

        const [firstSignals, firstLeads] = await Promise.all([fetchSignalsPage(0), fetchLeadsPage(0)]);
        const mappedGrowthTasks = mapGrowthRows(firstSignals, firstLeads);
        if (isStaleFetch()) {
          traceLoad('desktop.tasks.fetch.stale', {
            reason,
            source: 'growth',
            count: mappedGrowthTasks.length,
            fetchScopeKey,
          });
          return [];
        }
        setAllTasks(mappedGrowthTasks);
        writeDesktopWorkspaceTasks(activeProfile.id, opsDomain, monthKey, mappedGrowthTasks);
        if (shouldLazyHydrateRemaining && (firstSignals.length >= pageSize || firstLeads.length >= pageSize)) {
          void (async () => {
            const allSignals = [...firstSignals];
            const allLeads = [...firstLeads];
            let signalOffset = pageSize;
            let leadOffset = pageSize;
            let hasMoreSignals = firstSignals.length >= pageSize;
            let hasMoreLeads = firstLeads.length >= pageSize;

            while (hasMoreSignals || hasMoreLeads) {
              if (isStaleFetch()) return;
              const [nextSignals, nextLeads] = await Promise.all([
                hasMoreSignals ? fetchSignalsPage(signalOffset) : Promise.resolve([]),
                hasMoreLeads ? fetchLeadsPage(leadOffset) : Promise.resolve([]),
              ]);
              if (hasMoreSignals) {
                allSignals.push(...nextSignals);
                hasMoreSignals = nextSignals.length >= pageSize;
                signalOffset += pageSize;
              }
              if (hasMoreLeads) {
                allLeads.push(...nextLeads);
                hasMoreLeads = nextLeads.length >= pageSize;
                leadOffset += pageSize;
              }
              const merged = mapGrowthRows(allSignals, allLeads);
              if (isStaleFetch()) return;
              setAllTasks(merged);
              writeDesktopWorkspaceTasks(activeProfile.id, opsDomain, monthKey, merged);
              traceLoad('desktop.tasks.fetch.lazy_page', {
                reason,
                source: 'growth',
                signalOffset,
                leadOffset,
                count: merged.length,
              });
            }
          })().catch((lazyError) => {
            traceLoad('desktop.tasks.fetch.lazy_error', {
              reason,
              source: 'growth',
              message: lazyError instanceof Error ? lazyError.message : String(lazyError),
            });
          });
        }
        traceLoad('desktop.tasks.fetch.success', {
          reason,
          source: 'growth',
          count: mappedGrowthTasks.length,
        });
        return mappedGrowthTasks;
      }

      // First paint uses bootstrap cache/first page, then lazily hydrates remaining pages.
      const pageSize = shouldLazyHydrateRemaining ? INITIAL_TASK_PAGE_SIZE : REFRESH_TASK_PAGE_SIZE;
      const fetchTaskPage = async (offset: number): Promise<any[]> => {
        const params: Record<string, any> = {
          skip: offset,
          limit: pageSize,
          business_profile_id: activeProfile.id,
        };
        const response = await apiClient.get('/api/v1/tasks/', { params });
        return response.data || [];
      };

      const bootstrapPage =
        reason === 'initial-load'
          ? readBootstrapTaskPage(activeProfile.id, opsDomain, monthKey)
          : null;
      const firstPageRows = bootstrapPage?.items?.length
        ? bootstrapPage.items
        : await fetchTaskPage(0);
      if (bootstrapPage?.items?.length) {
        traceLoad('desktop.tasks.fetch.bootstrap.hit', {
          reason,
          count: bootstrapPage.items.length,
          hasMore: bootstrapPage.has_more,
        });
      } else if (reason === 'initial-load') {
        traceLoad('desktop.tasks.fetch.bootstrap.miss', { reason });
      }

      const mappedTasks = mapRowsToScopedTasks(firstPageRows, opsDomain, monthScope);
      if (isStaleFetch()) {
        traceLoad('desktop.tasks.fetch.stale', {
          reason,
          source: 'tasks',
          count: mappedTasks.length,
          fetchScopeKey,
        });
        return [];
      }
      setAllTasks(mappedTasks);
      writeDesktopWorkspaceTasks(activeProfile.id, opsDomain, monthKey, mappedTasks);
      const firstPageHasMore = bootstrapPage ? Boolean(bootstrapPage.has_more) : firstPageRows.length >= pageSize;
      if (shouldLazyHydrateRemaining && firstPageHasMore) {
        const bootstrapNext = Number(bootstrapPage?.next_skip);
        let nextOffset = Number.isFinite(bootstrapNext) && bootstrapNext > 0 ? bootstrapNext : firstPageRows.length;
        if (nextOffset < pageSize) nextOffset = pageSize;
        void (async () => {
          const allRows = [...firstPageRows];
          while (true) {
            if (isStaleFetch()) return;
            const pageRows = await fetchTaskPage(nextOffset);
            if (!Array.isArray(pageRows) || pageRows.length === 0) break;
            allRows.push(...pageRows);
            const mergedTasks = mapRowsToScopedTasks(allRows, opsDomain, monthScope);
            if (isStaleFetch()) return;
            setAllTasks(mergedTasks);
            writeDesktopWorkspaceTasks(activeProfile.id, opsDomain, monthKey, mergedTasks);
            traceLoad('desktop.tasks.fetch.lazy_page', {
              reason,
              offset: nextOffset,
              count: mergedTasks.length,
            });
            if (pageRows.length < pageSize) break;
            nextOffset += pageSize;
          }
        })().catch((lazyError) => {
          traceLoad('desktop.tasks.fetch.lazy_error', {
            reason,
            message: lazyError instanceof Error ? lazyError.message : String(lazyError),
          });
        });
      }
      traceLoad('desktop.tasks.fetch.success', {
        reason,
        source: 'tasks',
        count: mappedTasks.length,
      });
      return mappedTasks;
    } catch (error) {
      if (isStaleFetch()) {
        traceLoad('desktop.tasks.fetch.stale_error', {
          reason,
          message: error instanceof Error ? error.message : String(error),
          fetchScopeKey,
        });
        return [];
      }
      console.error("Failed to fetch tasks:", error);
      addToast("Failed to fetch tasks", "error");
      traceLoad('desktop.tasks.fetch.error', {
        reason,
        message: error instanceof Error ? error.message : String(error),
      });
      return [];
    } finally {
      if (!isStaleFetch()) {
        setLoading(false);
        setIsRefreshing(false);
        traceLoad('desktop.tasks.fetch.end', { reason });
      }
    }
  }, [activeProfile?.id, addToast, monthScope, opsDomain, businessLoading, taskFetchScopeKey]);

  const handleLeasedLaneSync = useCallback(async () => {
    if (opsDomain !== 'finance') return;
    if (!activeProfile?.id) {
      addToast('Select a business profile before syncing bank feeds.', 'warning');
      return;
    }
    if (leasedLaneSyncing) return;

    setLeasedLaneSyncing(true);
    try {
      const integrationsRes = await (async () => {
        try {
          return await apiClient.get<IntegrationConnectionSummary[]>('/api/v1/integrations', {
            params: { business_profile_id: activeProfile.id, scope: 'business' },
          });
        } catch (error: any) {
          if (Number(error?.response?.status || 0) !== 403) {
            throw error;
          }
          return apiClient.get<IntegrationConnectionSummary[]>('/api/v1/integrations', {
            params: { business_profile_id: activeProfile.id, scope: 'mine' },
          });
        }
      })();

      const integrations = Array.isArray(integrationsRes.data) ? integrationsRes.data : [];
      const bankFeedIntegrations = integrations.filter((row) => {
        const provider = String(row?.provider || '').toLowerCase();
        const source = String(row?.source || '').toLowerCase();
        const status = String(row?.status || '').toLowerCase();
        const isBanking = provider === 'truelayer' || source === 'truelayer' || provider === 'plaid' || source === 'plaid';
        const isDisconnected = status === 'disconnected';
        return isBanking && !isDisconnected;
      });

      if (bankFeedIntegrations.length === 0) {
        addToast('Connect a bank feed in Business Profile integrations first.', 'info');
        return;
      }

      const activeBankFeedIntegrations = bankFeedIntegrations.filter(
        (row) => String(row?.status || '').toLowerCase() === 'active'
      );

      if (activeBankFeedIntegrations.length === 0) {
        addToast('An active bank feed is required before syncing.', 'warning');
        return;
      }

      const results = await Promise.allSettled(
        activeBankFeedIntegrations.map((row) =>
          resyncIntegrationViaCapability({
            businessProfileId: activeProfile.id,
            integrationId: row.id,
            month: monthKey,
            opsDomain,
          })
        )
      );
      const successCount = results.filter((result) => result.status === 'fulfilled').length;
      if (successCount === 0) {
        const firstFailure = results.find((result) => result.status === 'rejected') as PromiseRejectedResult | undefined;
        const detail =
          (firstFailure?.reason as any)?.response?.data?.detail ||
          (firstFailure?.reason as any)?.message ||
          'Failed to start bank feed sync';
        throw new Error(String(detail));
      }

      if (successCount === activeBankFeedIntegrations.length) {
        addToast(`Bank feed sync started for ${monthKey}.`, 'success');
      } else {
        addToast(
          `Started ${successCount}/${activeBankFeedIntegrations.length} bank feed sync jobs for ${monthKey}.`,
          'warning'
        );
      }

      await fetchTasks(true, 'ui.leased-lane-sync');
    } catch (error: any) {
      const detail = error?.response?.data?.detail || error?.message || 'Failed to start bank feed sync';
      addToast(String(detail), 'error');
    } finally {
      setLeasedLaneSyncing(false);
    }
  }, [activeProfile?.id, addToast, fetchTasks, leasedLaneSyncing, monthKey, opsDomain]);

  const handleEngineeringLinearSync = useCallback(async () => {
    if (opsDomain !== 'engineering') return;
    if (!activeProfile?.id) {
      addToast('Select a business profile before syncing Linear.', 'warning');
      return;
    }
    if (engineeringLinearSyncing) return;

    setEngineeringLinearSyncing(true);
    try {
      const response = await apiClient.post(`/api/v1/engineering-integrations/${activeProfile.id}/linear_mcp/sync`);
      const synced = Number(response.data?.synced || 0);
      addToast(
        synced === 1 ? 'Linear sync completed. Pulled 1 issue.' : `Linear sync completed. Pulled ${synced} issues.`,
        'success',
      );
      await fetchTasks(true, 'ui.engineering-linear-sync');
    } catch (error: any) {
      const detail = error?.response?.data?.detail || error?.message || 'Failed to sync Linear issues';
      addToast(String(detail), 'error');
    } finally {
      setEngineeringLinearSyncing(false);
    }
  }, [activeProfile?.id, addToast, engineeringLinearSyncing, fetchTasks, opsDomain]);



  // Apply filters
  useEffect(() => {
    let filtered = [...allTasks];

    if (filters.status.length > 0) {
      filtered = filtered.filter(t => filters.status.includes(getFilterStatus(t, opsDomain)));
    } else if (viewMode === 'swipe') {
      filtered =
        opsDomain === 'growth'
          ? filtered.filter((task) => isGrowthSwipeCandidate(task))
          : filtered.filter((task) => task.status === 'pending' || task.status === 'needs_context');
    } else if (viewMode === 'list' && opsDomain === 'finance') {
      // Default Finance list to actionable statuses to avoid mixing completed history into active review queues.
      filtered = filtered.filter((task) => FINANCE_DEFAULT_LIST_STATUSES.has(getFilterStatus(task, opsDomain)));
    }

    if (filters.type.length > 0) {
      filtered = filtered.filter(t => filters.type.includes(t.type));
    }

    filtered = filtered.filter(t => {
      const confidence = t.confidence ?? 0;
      return confidence >= filters.confidenceRange[0] &&
             confidence <= filters.confidenceRange[1];
    });

    setTasks(filtered);
  }, [filters, allTasks, viewMode, opsDomain]);

  useEffect(() => {
    if (!selectedTask) return;
    const match = allTasks.find((task) => task.id === selectedTask.id);
    if (match && match !== selectedTask) {
      setSelectedTask(match);
    }
  }, [allTasks, selectedTask]);

  useEffect(() => {
    if (!requestedTaskId) return;
    const match = allTasks.find((task) => task.id === requestedTaskId);
    if (!match) return;
    setSelectedTask((current) => (current?.id === match.id ? current : match));
    setIsPanelOpen(true);
    if (viewMode === 'swipe') {
      setFocusedTaskId(match.id);
    }
  }, [allTasks, requestedTaskId, viewMode]);

  const kanbanTasks = useMemo(() => {
    let filtered = [...allTasks];

    if (filters.status.length > 0) {
      filtered = filtered.filter(t => filters.status.includes(getFilterStatus(t, opsDomain)));
    }

    if (filters.type.length > 0) {
      filtered = filtered.filter(t => filters.type.includes(t.type));
    }

    filtered = filtered.filter(t => {
      const confidence = t.confidence ?? 0;
      return confidence >= filters.confidenceRange[0] &&
             confidence <= filters.confidenceRange[1];
    });

    return filtered;
  }, [allTasks, filters, opsDomain]);

  const kanbanGroups = useMemo(() => {
    const groups: Record<string, Task[]> = {};
    for (const lane of kanbanLanes) groups[lane.id] = [];

    for (const task of kanbanTasks) {
      const lane = getBoardLane(task, opsDomain);
      if (lane && groups[lane]) groups[lane].push(task);
    }

    return groups;
  }, [kanbanLanes, kanbanTasks, opsDomain]);

  // Quick filter function for clicking stat badges
  const setQuickFilter = (status: string) => {
    if (filters.status.includes(status)) {
      // Remove filter if already active
      setFilters(prev => ({ ...prev, status: prev.status.filter(s => s !== status) }));
    } else {
      // Set as only filter
      setFilters(prev => ({ ...prev, status: [status] }));
    }
  };

  const quickFilterStyles: Record<string, { active: string; idle: string }> = {
    pending: {
      active: 'bg-yellow-200/70 text-yellow-900 border-yellow-300',
      idle: 'bg-yellow-100/60 text-yellow-900 border-yellow-200 hover:bg-yellow-100',
    },
    approved: {
      active: 'bg-green-200/70 text-green-900 border-green-300',
      idle: 'bg-green-100/60 text-green-900 border-green-200 hover:bg-green-100',
    },
    rejected: {
      active: 'bg-red-200/70 text-red-900 border-red-300',
      idle: 'bg-red-100/60 text-red-900 border-red-200 hover:bg-red-100',
    },
    needs_context: {
      active: 'bg-[hsl(var(--accent,28_30%_95%))] text-primary border-primary/30',
      idle: 'bg-[hsl(var(--accent,28_30%_95%)/0.70)] text-primary border-primary/20 hover:bg-[hsl(var(--accent,28_30%_95%))]',
    },
    leased: {
      active: 'bg-indigo-200/70 text-indigo-900 border-indigo-300',
      idle: 'bg-indigo-100/60 text-indigo-900 border-indigo-200 hover:bg-indigo-100',
    },
    failed: {
      active: 'bg-rose-200/70 text-rose-900 border-rose-300',
      idle: 'bg-rose-100/60 text-rose-900 border-rose-200 hover:bg-rose-100',
    },
    signals: {
      active: 'bg-blue-200/70 text-blue-900 border-blue-300',
      idle: 'bg-blue-100/60 text-blue-900 border-blue-200 hover:bg-blue-100',
    },
    qualified: {
      active: 'bg-cyan-200/70 text-cyan-900 border-cyan-300',
      idle: 'bg-cyan-100/60 text-cyan-900 border-cyan-200 hover:bg-cyan-100',
    },
    contacted: {
      active: 'bg-indigo-200/70 text-indigo-900 border-indigo-300',
      idle: 'bg-indigo-100/60 text-indigo-900 border-indigo-200 hover:bg-indigo-100',
    },
    engaged: {
      active: 'bg-green-200/70 text-green-900 border-green-300',
      idle: 'bg-green-100/60 text-green-900 border-green-200 hover:bg-green-100',
    },
    demo: {
      active: 'bg-yellow-200/70 text-yellow-900 border-yellow-300',
      idle: 'bg-yellow-100/60 text-yellow-900 border-yellow-200 hover:bg-yellow-100',
    },
    converted: {
      active: 'bg-emerald-200/70 text-emerald-900 border-emerald-300',
      idle: 'bg-emerald-100/60 text-emerald-900 border-emerald-200 hover:bg-emerald-100',
    },
    lost: {
      active: 'bg-red-200/70 text-red-900 border-red-300',
      idle: 'bg-red-100/60 text-red-900 border-red-200 hover:bg-red-100',
    },
  };

  // Keyboard shortcuts
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const isTypingTarget = !!target && (
        target.tagName === 'INPUT' ||
        target.tagName === 'TEXTAREA' ||
        target.tagName === 'SELECT' ||
        target.isContentEditable
      );

      const isEscape = e.key === 'Escape' || e.key === 'Esc';

      if (isValidationChatOpen && isEscape) {
        e.preventDefault();
        setIsValidationChatOpen(false);
        return;
      }

      // If we're typing in an input/textarea, do not trigger global shortcuts.
      // Escape is handled above so users can always exit the chat bar.
      if (isTypingTarget) return;

      if (viewMode === 'list' && isSelectAllShortcut({ key: e.key, ctrlKey: e.ctrlKey, metaKey: e.metaKey })) {
        e.preventDefault();
        const allIds = tasks.map((task) => task.id);
        setSelectedTaskIds(new Set(allIds));
        setLastSelectedTaskId(allIds[allIds.length - 1] || null);
        setSelectedTask(tasks[0] || null);
        return;
      }

      if ((e.key === 'c' || e.key === 'C') && allTasks.length > 0) {
        e.preventDefault();
        if (!selectedTask && tasks[0]) {
          setSelectedTask(tasks[0]);
        }
        // "Context" should behave consistently across ops domains:
        // open the bottom validation chat bar, and only transition to full Context Studio on send.
        setIsValidationChatOpen(true);
        return;
      }

      if (viewMode !== 'swipe' || tasks.length === 0) return;
      const currentTask = tasks[0];

      switch (e.key) {
        case 'ArrowRight':
        case ' ':
          e.preventDefault();
          handleSwipe(currentTask.id, 'right');
          break;
        case 'ArrowLeft':
        case 'x':
        case 'X':
          e.preventDefault();
          handleSwipe(currentTask.id, 'left');
          break;
        case 'ArrowUp':
          e.preventDefault();
          handleSwipe(currentTask.id, 'up');
          break;
        case 'ArrowDown':
          e.preventDefault();
          handleSwipe(currentTask.id, 'down');
          break;
        case 'd':
        case 'D':
          e.preventDefault();
          setSelectedTask(currentTask);
          setIsPanelOpen(true);
          break;
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [tasks, allTasks.length, viewMode, isValidationChatOpen, selectedTask, opsDomain]);

  useEffect(() => {
    if (!scopeHydrated || !session || businessLoading || !activeProfile?.id) return;

    const shouldPollContinuously = opsDomain === 'growth' || typeof EventSource === 'undefined';
    let interval: ReturnType<typeof setInterval> | null = null;

    const startPolling = () => {
      if (!shouldPollContinuously) return;
      if (interval) return;
      interval = setInterval(() => {
        void fetchTasks(false, 'poll.interval');
      }, 30000);
    };

    const stopPolling = () => {
      if (interval) {
        clearInterval(interval);
        interval = null;
      }
    };

    const handleVisibility = () => {
      if (document.visibilityState === 'visible') {
        if (shouldPollContinuously) {
          // Avoid "reload" feeling when window focus toggles rapidly (Electron/browser).
          const now = Date.now();
          if (now - lastVisibleFetchAtRef.current > VISIBILITY_RESUME_REFRESH_MS) {
            lastVisibleFetchAtRef.current = now;
            void fetchTasks(false, 'visibility.resume');
          }
        }
        startPolling();
      } else {
        stopPolling();
      }
    };

    if (lastVisibleFetchAtRef.current === 0) {
      lastVisibleFetchAtRef.current = Date.now();
    }
    handleVisibility();
    document.addEventListener('visibilitychange', handleVisibility);
    return () => {
      stopPolling();
      document.removeEventListener('visibilitychange', handleVisibility);
    };
  }, [session, activeProfile?.id, fetchTasks, businessLoading, opsDomain, scopeHydrated]);

  useEffect(() => {
    if (!scopeHydrated || !session?.access_token || !activeProfile?.id) return;
    if (opsDomain === 'growth') return;

    const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';
    const params = new URLSearchParams({
      business_profile_id: activeProfile.id,
      token: session.access_token,
      poll_interval_ms: '3000',
    });
    const streamUrl = `${API_URL}/api/v1/tasks/events?${params.toString()}`;
    const stream = new EventSource(streamUrl);

    const scheduleRefresh = () => {
      if (sseRefreshTimerRef.current !== null) return;
      sseRefreshTimerRef.current = window.setTimeout(() => {
        sseRefreshTimerRef.current = null;
        void fetchTasks(false, 'sse.task_event');
      }, 250);
    };

    stream.addEventListener('task_event', () => {
      scheduleRefresh();
    });
    stream.addEventListener('error', () => {
      traceLoad('desktop.tasks.sse.error', {
        opsDomain,
        activeProfileId: activeProfile.id,
      });
    });

    traceLoad('desktop.tasks.sse.connected', {
      opsDomain,
      activeProfileId: activeProfile.id,
    });

    return () => {
      if (sseRefreshTimerRef.current !== null) {
        window.clearTimeout(sseRefreshTimerRef.current);
        sseRefreshTimerRef.current = null;
      }
      stream.close();
      traceLoad('desktop.tasks.sse.closed', {
        opsDomain,
        activeProfileId: activeProfile.id,
      });
    };
  }, [activeProfile?.id, fetchTasks, opsDomain, scopeHydrated, session?.access_token]);

  useEffect(() => {
    if (!scopeHydrated || businessLoading || !activeProfile?.id) return;
    const reason = didKickoffInitialFetchRef.current ? 'scope.month-change' : 'initial-load';
    didKickoffInitialFetchRef.current = true;
    if (reason !== 'initial-load') {
      void fetchTasks(true, reason);
      return;
    }
    traceLoad('desktop.tasks.fetch.deferred', {
      reason,
      opsDomain,
      activeProfileId: activeProfile.id,
    });
    const cancel = scheduleAfterFirstPaint(() => {
      traceLoad('desktop.tasks.fetch.deferred.run', {
        reason,
        opsDomain,
        activeProfileId: activeProfile.id,
      });
      void fetchTasks(true, reason);
    });
    return cancel;
  }, [monthScope.month, monthScope.year, fetchTasks, activeProfile?.id, businessLoading, scopeHydrated]);

  useEffect(() => {
    if (!scopeHydrated) return;
    setSelectedTaskIds(new Set());
    setLastSelectedTaskId(null);
  }, [monthScope.month, monthScope.year, scopeHydrated]);

  // Stale lease detection: check for expired leases and refetch individually
  useEffect(() => {
    if (!session?.access_token) return;

    const checkStaleLeases = async () => {
      const staleTaskIds: string[] = [];

      // Identify stale leased tasks
      for (const task of allTasks) {
        if (isLeaseExpired(task)) {
          staleTaskIds.push(task.id);
        }
      }

      if (staleTaskIds.length === 0) return;

      // Refetch each stale task
      const updates: Task[] = [];
      for (const taskId of staleTaskIds) {
        const refetched = await fetchTaskById(taskId, session.access_token, activeProfile?.id);
        if (refetched) {
          updates.push(refetched);
        }
      }

      // Batch update state if any tasks changed
      if (updates.length > 0) {
        setAllTasks(prev => {
          const next = [...prev];
          for (const updated of updates) {
            const idx = next.findIndex(t => t.id === updated.id);
            if (idx >= 0) {
              next[idx] = updated;
            } else {
              next.push(updated);
            }
          }
          return next.sort((a, b) => (b.confidence ?? 0) - (a.confidence ?? 0));
        });
      }
    };

    // Check for stale leases every 2 seconds (faster than full poll)
    const staleCheckInterval = setInterval(checkStaleLeases, 2000);

    return () => clearInterval(staleCheckInterval);
  }, [session?.access_token, allTasks, activeProfile?.id]);

  const focusTaskInFeed = useCallback((task: Task) => {
    const lane = getKanbanStatus(task);
    if (lane === 'pending') {
      setFocusedTaskId(task.id);
      setFilters({ status: ['pending'], type: [], confidenceRange: [0, 100] });
      return;
    }
    setFocusedTaskId(null);
    if (lane) {
      setFilters({ status: [lane], type: [], confidenceRange: [0, 100] });
    } else {
      setFilters({ status: [], type: [], confidenceRange: [0, 100] });
    }
    navigate(
      getOpsGovernPath(opsDomain, 'list', {
        taskId: task.id,
        monthKey,
      }),
      { replace: true }
    );
  }, [monthKey, navigate, opsDomain]);

  const openTaskFromNotification = useCallback(async (taskId: string) => {
    const existingTask = allTasks.find((task) => task.id === taskId);
    if (existingTask) {
      setSelectedTask(existingTask);
      setIsPanelOpen(true);
      focusTaskInFeed(existingTask);
      return;
    }

    try {
      const response = await apiClient.get(`/api/v1/tasks/${taskId}`);
      const fetchedTask = mapTask(response.data);
      setAllTasks(prev => {
        const next = [...prev.filter(t => t.id !== fetchedTask.id), fetchedTask];
        return next.sort((a, b) => (b.confidence ?? 0) - (a.confidence ?? 0));
      });
      setSelectedTask(fetchedTask);
      setIsPanelOpen(true);
      focusTaskInFeed(fetchedTask);
    } catch (error) {
      console.error("Failed to open task from notification:", error);
      addToast("Failed to open task from notification", "error");
    }
  }, [allTasks, addToast, focusTaskInFeed]);

  const handleSwipe = useCallback(async (taskId: string, direction: "left" | "right" | "up" | "down") => {
    const task = tasks.find(t => t.id === taskId);
    if (!task) return;

    // For "down" (Context):
    // - If the task is already blocked (needs_context), jump straight into Context Studio and pin the task.
    // - Otherwise, open the inline validation chat bar.
    if (direction === "down") {
      if (task.status === 'needs_context' || (task.tags || []).includes('needs_context')) {
        openContextStudio(task.id, undefined, undefined, [task]);
        return;
      }
      setSelectedTask(task);
      setIsValidationChatOpen(true);
      return;
    }

    if (opsDomain === 'growth' && (direction === 'right' || direction === 'left')) {
      const { entityType, entityId } = getGrowthEntityMetadata(task);
      if (!entityType || !entityId) {
        addToast('This growth card cannot be swiped yet.', 'info', 2000);
        return;
      }

      try {
        if (entityType === 'signal') {
          if (direction === 'right') {
            await signalsApi.qualify(entityId);
            addToast('Signal qualified and lead created', 'success', 2000);
          } else {
            await signalsApi.dismiss(entityId);
            addToast('Signal dismissed', 'success', 2000);
          }
        } else {
          const nextStage = direction === 'right' ? 'converted' : 'lost';
          await leadsApi.updateStage(entityId, { stage: nextStage as any });
          addToast(`Moved to ${nextStage}`, 'success', 2000);
        }
        await fetchTasks(true, `growth.swipe.${direction}`);
      } catch (error) {
        console.error('Failed to update growth swipe state:', error);
        addToast('Failed to update growth task', 'error');
      }
      return;
    }

    // For "up" (Skip), just move task to end of queue - no status change, no API call
    if (direction === "up") {
      const remainingTasks = tasks.filter((t) => t.id !== taskId);
      const nextTask = remainingTasks[0] ?? null;

      // In swipe mode the active card may be pinned by focusedTaskId.
      // Clear that pin before rotating the queue so the next task can surface.
      setFocusedTaskId((currentFocusedId) => (currentFocusedId === taskId ? null : currentFocusedId));

      if (selectedTask?.id === taskId || requestedTaskId === taskId) {
        setSelectedTask(nextTask);
        navigate(
          getOpsGovernPath(opsDomain, viewMode, {
            taskId: nextTask?.id || undefined,
            monthKey,
          }),
          { replace: true }
        );
      }

      setTasks(prev => {
        const withoutCurrent = prev.filter(t => t.id !== taskId);
        return [...withoutCurrent, task]; // Move to end
      });
      addToast(`Skipped: ${task.summary.slice(0, 40)}...`, "skip", 2000);
      return;
    }

    // For approve/reject - update status
    const originalStatus = task.status;
    const newStatus = direction === "right" ? 'approved' : 'rejected';
    const capabilityScope = buildGovernCapabilityScope({
      businessProfileId: activeProfile?.id,
      opsDomain,
      monthKey,
      taskId,
      modeContext: viewMode,
      filters,
    });

    // Undo function to revert the action
    const handleUndo = async () => {
      // Revert UI state - put task back at beginning of queue
      setTasks(prev => [{ ...task, status: originalStatus }, ...prev]);
      setAllTasks(prev => prev.map(t =>
        t.id === taskId ? { ...t, status: originalStatus } : t
      ));

      // Revert in database
      try {
        if (originalStatus === 'pending') {
          await capabilitiesApi.execute({
            key: 'requeue_task',
            scope: capabilityScope,
            args: { taskId },
            confirmed: true,
          });
        } else if (originalStatus === 'needs_context') {
          await capabilitiesApi.execute({
            key: 'request_context',
            scope: capabilityScope,
            args: {
              taskId,
              message:
                opsDomain === 'engineering'
                  ? 'Human review or missing implementation context is required before the agent can continue.'
                  : 'Additional context is required before the agent can continue.',
            },
            confirmed: true,
          });
        } else {
          await apiClient.put(`/api/v1/tasks/${taskId}`, { status: originalStatus, verified_at: null });
        }
        addToast("Action undone", "info", 2000);
      } catch (error) {
        console.error("Failed to undo:", error);
        addToast("Failed to undo action", "error");
      }
    };

    // Optimistic UI update - remove from swipe queue
    setTasks(prev => prev.filter(t => t.id !== taskId));

    // Update status in allTasks
    setAllTasks(prev => prev.map(t =>
      t.id === taskId ? { ...t, status: newStatus } : t
    ));

    // Show toast with undo option
    if (direction === "right") {
      addToast(`Approved: ${task.summary.slice(0, 40)}...`, "approve", 5000, handleUndo);
    } else if (direction === "left") {
      addToast(`Rejected: ${task.summary.slice(0, 40)}...`, "reject", 5000, handleUndo);
    }

    // API call to persist status change
    try {
      await capabilitiesApi.execute({
        key: newStatus === 'approved' ? 'approve_task' : 'reject_task',
        scope: capabilityScope,
        args: { taskId },
        confirmed: true,
      });
    } catch (error) {
      console.error("Failed to update task:", error);
      addToast("Failed to update task", "error");
      // Revert on error
      setTasks(prev => [task, ...prev]);
      setAllTasks(prev => prev.map(t =>
        t.id === taskId ? { ...t, status: originalStatus } : t
      ));
    }
  }, [addToast, fetchTasks, monthKey, navigate, openContextStudio, opsDomain, requestedTaskId, selectedTask?.id, tasks, viewMode]);

  const handleTaskSelect = (task: Task) => {
    setSelectedTask(task);
    setIsPanelOpen(true);
  };

  // Handle status change from detail panel
  const handleStatusChange = useCallback(async (taskId: string, newStatus: string) => {
    if (opsDomain === 'growth') {
      addToast('Use board drag-and-drop to move Growth pipeline stages', 'info', 2000);
      return;
    }
    const task = allTasks.find(t => t.id === taskId);
    if (!task) return;

    const oldStatus = task.status;
    const capabilityScope = buildGovernCapabilityScope({
      businessProfileId: activeProfile?.id,
      opsDomain,
      monthKey,
      taskId,
      modeContext: viewMode,
      filters,
    });

    // Optimistic UI update
    setAllTasks(prev => prev.map(t =>
      t.id === taskId ? { ...t, status: newStatus as Task['status'] } : t
    ));
    setTasks(prev => prev.map(t =>
      t.id === taskId ? { ...t, status: newStatus as Task['status'] } : t
    ));

    // Update selected task if it's the one being changed
    if (selectedTask?.id === taskId) {
      setSelectedTask(prev => prev ? { ...prev, status: newStatus as Task['status'] } : null);
    }

    // Show toast
    const statusLabels: Record<string, string> = {
      approved: opsDomain === 'engineering' ? 'Completed' : 'Approved',
      rejected: opsDomain === 'engineering' ? 'Failed' : 'Rejected',
      pending: 'Re-queued',
      needs_context: opsDomain === 'engineering' ? 'Marked blocked' : 'Marked for context',
      leased: opsDomain === 'engineering' ? 'Assigned to worker' : 'Assigned to agent',
      failed: 'Marked failed'
    };
    addToast(`${statusLabels[newStatus]}: ${task.summary.slice(0, 40)}...`,
      newStatus === 'approved' ? 'approve' :
      newStatus === 'rejected' ? 'reject' :
      newStatus === 'needs_context' ? 'context' :
      newStatus === 'failed' ? 'error' : 'info',
      3000
    );

    // API call
    try {
      let updatedTask: Task | null = null;
      if (newStatus === 'approved' || newStatus === 'rejected') {
        const response = await capabilitiesApi.execute({
          key: newStatus === 'approved' ? 'approve_task' : 'reject_task',
          scope: capabilityScope,
          args: { taskId },
          confirmed: true,
        });
        updatedTask = (response.result.data?.task as Task | undefined) || null;
      } else if (newStatus === 'needs_context') {
        const response = await capabilitiesApi.execute({
          key: 'request_context',
          scope: capabilityScope,
          args: {
            taskId,
            message:
              opsDomain === 'engineering'
                ? 'Human review or missing implementation context is required before the agent can continue.'
                : 'Additional context is required before the agent can continue.',
          },
          confirmed: true,
        });
        updatedTask = (response.result.data?.task as Task | undefined) || null;
      } else if (newStatus === 'leased' && opsDomain === 'engineering') {
        await capabilitiesApi.execute({
          key: 'dispatch_developer_worker',
          scope: capabilityScope,
          args: { taskId },
          confirmed: true,
        });
      } else if (newStatus === 'leased') {
        const response = await capabilitiesApi.execute({
          key: 'lease_task',
          scope: capabilityScope,
          args: { taskId },
          confirmed: true,
        });
        updatedTask = (response.result.data?.task as Task | undefined) || null;
      } else if (newStatus === 'pending') {
        const response = await capabilitiesApi.execute({
          key: 'requeue_task',
          scope: capabilityScope,
          args: { taskId },
          confirmed: true,
        });
        updatedTask = (response.result.data?.task as Task | undefined) || null;
      } else {
        const payload: any = { status: newStatus };
        if (newStatus === 'pending') {
          payload.verified_at = null;
        }
        await apiClient.put(`/api/v1/tasks/${taskId}`, payload);
      }
      if (updatedTask?.id === taskId) {
        setAllTasks(prev => prev.map(t => (t.id === taskId ? updatedTask! : t)));
        setTasks(prev => prev.map(t => (t.id === taskId ? updatedTask! : t)));
        if (selectedTask?.id === taskId) {
          setSelectedTask(updatedTask);
        }
      }
    } catch (error) {
      console.error("Failed to update task status:", error);
      addToast("Failed to update task", "error");
      // Revert on error
      setAllTasks(prev => prev.map(t =>
        t.id === taskId ? { ...t, status: oldStatus as Task['status'] } : t
      ));
      setTasks(prev => prev.map(t =>
        t.id === taskId ? { ...t, status: oldStatus as Task['status'] } : t
      ));
      if (selectedTask?.id === taskId) {
        setSelectedTask(prev => prev ? { ...prev, status: oldStatus as Task['status'] } : null);
      }
    }
  }, [activeProfile?.id, allTasks, selectedTask, addToast, filters, monthKey, opsDomain, viewMode]);

  const handleReturnTaskToLease = useCallback(async (task: Task, options?: { cancelPendingContextRequests?: boolean }) => {
    const taskId = task.id;
    const capabilityScope = buildGovernCapabilityScope({
      businessProfileId: activeProfile?.id,
      opsDomain,
      monthKey,
      taskId,
      modeContext: viewMode,
      filters,
    });
    const previousTask = task;
    const optimisticTask: Task = {
      ...task,
      status: 'leased',
      tags: (task.tags || []).filter(tag => tag !== 'needs_context'),
    };

    setAllTasks(prev => prev.map(t => (t.id === taskId ? optimisticTask : t)));
    setTasks(prev => prev.map(t => (t.id === taskId ? optimisticTask : t)));
    if (selectedTask?.id === taskId) {
      setSelectedTask(optimisticTask);
    }

    try {
      let updatedTask: Task | null = null;
      if (opsDomain === 'engineering') {
        await capabilitiesApi.execute({
          key: 'dispatch_developer_worker',
          scope: capabilityScope,
          args: { taskId, cancelPendingContextRequests: Boolean(options?.cancelPendingContextRequests) },
          confirmed: true,
        });
      } else {
        const response = await capabilitiesApi.execute({
          key: 'lease_task',
          scope: capabilityScope,
          args: { taskId, cancelPendingContextRequests: Boolean(options?.cancelPendingContextRequests) },
          confirmed: true,
        });
        updatedTask = (response.result.data?.task as Task | undefined) || null;
      }

      if (updatedTask?.id === taskId) {
        setAllTasks(prev => prev.map(t => (t.id === taskId ? updatedTask! : t)));
        setTasks(prev => prev.map(t => (t.id === taskId ? updatedTask! : t)));
        if (selectedTask?.id === taskId) {
          setSelectedTask(updatedTask);
        }
      }
    } catch (error) {
      console.error('Failed to return task to lease:', error);
      addToast('Failed to update task status', 'error');
      setAllTasks(prev => prev.map(t => (t.id === taskId ? previousTask : t)));
      setTasks(prev => prev.map(t => (t.id === taskId ? previousTask : t)));
      if (selectedTask?.id === taskId) {
        setSelectedTask(previousTask);
      }
      throw error;
    }
  }, [activeProfile?.id, addToast, filters, monthKey, opsDomain, selectedTask?.id, viewMode]);

  const handleSaveDetails = useCallback(async (task: Task, draft: TaskEditableDraft): Promise<Task | void> => {
    const asNullable = (value: string): string | null => {
      const trimmed = value.trim();
      return trimmed ? trimmed : null;
    };
    const normalizeSignalSource = (value: string): string | null => {
      const trimmed = value.trim().toLowerCase();
      if (!trimmed) return null;
      const normalized = trimmed.replace(/[\s-]+/g, '_');
      const aliases: Record<string, string> = {
        x: 'twitter_x',
        twitter: 'twitter_x',
        hn: 'hackernews',
        product_hunt: 'producthunt',
      };
      const resolved = aliases[normalized] || normalized;
      const allowed = new Set([
        'reddit',
        'hackernews',
        'twitter_x',
        'linkedin',
        'web_search',
        'people',
        'company',
        'instagram',
        'producthunt',
        'substack',
        'g2',
        'manual',
      ]);
      return allowed.has(resolved) ? resolved : null;
    };

    if (isGrowthTask(task)) {
      const { entityType, entityId } = getGrowthEntityMetadata(task);
      if (entityType === 'signal') {
        if (!entityId) {
          throw new Error('Unsupported growth signal for detail editing.');
        }
        const normalizedSource = normalizeSignalSource(draft.vendor || '');
        if ((draft.vendor || '').trim() && !normalizedSource) {
          throw new Error('Unsupported signal source. Use values like reddit, linkedin, web_search, or manual.');
        }
        const updatePayload: Record<string, unknown> = {
          title: asNullable(draft.summary),
          content: asNullable(draft.description),
        };
        if (normalizedSource) {
          updatePayload.source = normalizedSource;
        }
        await signalsApi.update(entityId, updatePayload as any);

        const refreshed = await fetchTasks(true, 'growth.save-signal');
        const refreshedSelection = refreshed.find((item) => item.id === task.id);
        if (refreshedSelection) {
          setSelectedTask(refreshedSelection);
        }
        addToast('Signal details saved', 'success', 2000);
        return refreshedSelection;
      }
      if (entityType === 'lead' && entityId) {
        const updatePayload: Record<string, unknown> = {
          name: asNullable(draft.leadName || draft.summary),
          company_name: asNullable(draft.leadCompany || draft.vendor),
          job_title: asNullable(draft.leadTitle),
          email: asNullable(draft.leadEmail),
          linkedin_url: asNullable(draft.leadLinkedinUrl),
          notes: asNullable(draft.leadNotes || draft.description),
        };
        await leadsApi.update(entityId, updatePayload as any);

        const nextStage = String(draft.leadStage || '').trim().toLowerCase();
        const currentStage = String(
          ((task.extractedData || {}) as Record<string, any>).raw?.stage ||
            ((task.extractedData || {}) as Record<string, any>).growth_stage ||
            ''
        )
          .trim()
          .toLowerCase();
        const allowedStages = new Set(['qualified', 'contacted', 'engaged', 'demo', 'converted', 'lost']);
        if (nextStage && allowedStages.has(nextStage) && nextStage !== currentStage) {
          await leadsApi.updateStage(entityId, { stage: nextStage as any });
        }

        const refreshed = await fetchTasks(true, 'growth.save-lead');
        const refreshedSelection = refreshed.find((item) => item.id === task.id);
        if (refreshedSelection) {
          setSelectedTask(refreshedSelection);
        }
        addToast('Lead details saved', 'success', 2000);
        return refreshedSelection;
      }

      // Fallback for task-backed growth cards that do not map to lead/signal entity ids.
      const hasExternalGrowthPrefix = String(task.id).includes(':');
      if (hasExternalGrowthPrefix) {
        throw new Error('This growth card is read-only in task details.');
      }
    }

    const payload: Record<string, unknown> = {
      summary: draft.summary,
      vendor: draft.vendor,
      category: draft.category,
      date: draft.date,
      description: draft.description,
    };
    if (!isEngineeringTask(task)) {
      payload.amount = draft.amount;
      payload.currency = draft.currency;
      payload.invoice_number = draft.invoiceNumber;
      payload.due_on = draft.dueOn;
      payload.tax = draft.tax;
      payload.tax_code = draft.taxCode;
      payload.vat_number = draft.vatNumber;
    }
    const response = await capabilitiesApi.execute({
      key: 'update_task_details',
      scope: buildGovernCapabilityScope({
        businessProfileId: activeProfile?.id,
        opsDomain,
        monthKey,
        taskId: task.id,
        modeContext: selectedTask?.id === task.id ? 'task' : viewMode,
        filters,
      }),
      args: {
        taskId: task.id,
        details: payload,
      },
      confirmed: true,
    });

    const updatedTask = mapTask(response.result.data?.task);
    setAllTasks((prev) => prev.map((item) => (item.id === updatedTask.id ? updatedTask : item)));
    setTasks((prev) => prev.map((item) => (item.id === updatedTask.id ? updatedTask : item)));
    setSelectedTask((prev) => (prev?.id === updatedTask.id ? updatedTask : prev));
    addToast('Task details saved', 'success', 2000);
    return updatedTask;
  }, [activeProfile?.id, addToast, fetchTasks, filters, monthKey, opsDomain, selectedTask?.id, viewMode]);

  const canDropInLane = useCallback((task: Task, targetLane: BoardLane) => {
    if (opsDomain === 'growth') {
      const currentLane = getGrowthPipelineLane(task);
      if (currentLane === targetLane) return false;
      const extracted = (task.extractedData || {}) as Record<string, any>;
      const entityType = normalizeGrowthEntityType(extracted.growth_entity_type);
      if (entityType === 'signal') {
        // Signal cards are only draggable to Qualified (conversion path).
        return targetLane === 'qualified';
      }
      if (entityType === 'lead') {
        return ['signals', 'qualified', 'contacted', 'engaged', 'demo', 'converted', 'lost'].includes(String(targetLane));
      }
      return false;
    }

    const currentLane = getKanbanStatus(task);
    if (!currentLane || currentLane === targetLane) return false;
    if (currentLane === 'failed') return false;
    if (targetLane === 'failed' || targetLane === 'pending') return false;

    if (targetLane === 'leased') return currentLane === 'pending' || currentLane === 'needs_context';
    if (targetLane === 'needs_context') return currentLane === 'pending';
    if (targetLane === 'approved' || targetLane === 'rejected') {
      return currentLane === 'pending' || currentLane === 'needs_context';
    }
    return false;
  }, [opsDomain]);

  const handleLaneDrop = useCallback(async (task: Task, targetLane: BoardLane) => {
    if (!canDropInLane(task, targetLane)) return;

    if (opsDomain === 'growth') {
      const nextLane = targetLane as GrowthPipelineLane;
      const extracted = (task.extractedData || {}) as Record<string, any>;
      const entityType = normalizeGrowthEntityType(extracted.growth_entity_type);
      const entityId = String(extracted.growth_entity_id || '');

      try {
        if (entityType === 'signal') {
          if (nextLane !== 'qualified') {
            addToast('Signals can only be moved to Qualified', 'info', 2000);
            return;
          }
          await signalsApi.qualify(entityId);
          addToast('Signal qualified and lead created', 'success', 2000);
        } else if (entityType === 'lead') {
          if (nextLane === 'signals') {
            await leadsApi.unqualify(entityId);
            addToast('Lead unqualified and moved back to Signals', 'success', 2000);
          } else {
            await leadsApi.updateStage(entityId, { stage: nextLane as any });
            addToast(`Moved to ${nextLane}`, 'success', 2000);
          }
        }
        await fetchTasks(true, 'growth.lane-drop');
      } catch (error) {
        console.error('Failed to move growth pipeline lane:', error);
        addToast('Failed to update lane', 'error');
      }
      return;
    }

    const currentLane = getKanbanStatus(task);

    // If moving from needs_context to leased, cancel context requests first
    if (currentLane === 'needs_context' && targetLane === 'leased') {
      try {
        await handleReturnTaskToLease(task, { cancelPendingContextRequests: true });
        return;
      } catch (error) {
        console.error('Failed to cancel context request:', error);
        addToast('Failed to cancel context request', 'error');
        return;
      }
    }

    handleStatusChange(task.id, targetLane as KanbanStatus);
  }, [addToast, canDropInLane, fetchTasks, handleReturnTaskToLease, handleStatusChange, opsDomain]);

  const handleKanbanWheel = useCallback((event: WheelEvent) => {
    const container = kanbanScrollRef.current;
    if (!container) return;

    const target = event.target as HTMLElement;
    const isVerticalScrollArea = Boolean(target.closest('[data-kanban-scroll]'));

    if (isVerticalScrollArea && !event.shiftKey) {
      return;
    }

    if (event.deltaX !== 0) {
      return;
    }

    if (event.deltaY === 0) {
      return;
    }

    if (event.cancelable) {
      event.preventDefault();
    }
    container.scrollLeft += event.deltaY;
  }, []);

  useEffect(() => {
    if (viewMode !== 'kanban') {
      return;
    }
    const container = kanbanScrollRef.current;
    if (!container) return;

    container.addEventListener('wheel', handleKanbanWheel, { passive: false });
    return () => {
      container.removeEventListener('wheel', handleKanbanWheel);
    };
  }, [handleKanbanWheel, viewMode]);

  const handleKanbanPointerDown = useCallback((event: React.PointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    const target = event.target as HTMLElement;
    if (
      target.closest(
        '[data-kanban-card], [data-kanban-interactive], button, a, input, select, textarea, [role="button"]'
      )
    ) {
      return;
    }
    const container = kanbanScrollRef.current;
    if (!container) return;

    kanbanPanRef.current = {
      startX: event.clientX,
      startScrollLeft: container.scrollLeft,
    };
    setIsKanbanPanning(true);
    container.setPointerCapture(event.pointerId);
  }, []);

  const handleKanbanPointerMove = useCallback((event: React.PointerEvent<HTMLDivElement>) => {
    if (!isKanbanPanning) return;
    const container = kanbanScrollRef.current;
    if (!container) return;
    const deltaX = event.clientX - kanbanPanRef.current.startX;
    container.scrollLeft = kanbanPanRef.current.startScrollLeft - deltaX;
  }, [isKanbanPanning]);

  const handleKanbanPointerUp = useCallback((event: React.PointerEvent<HTMLDivElement>) => {
    if (!isKanbanPanning) return;
    setIsKanbanPanning(false);
    kanbanScrollRef.current?.releasePointerCapture(event.pointerId);
  }, [isKanbanPanning]);

  // Handle task deletion
  const handleDeleteTask = useCallback(async (taskId: string) => {
    const task = allTasks.find(t => t.id === taskId);
    if (!task) return;

    const extracted = (task.extractedData || {}) as Record<string, any>;
    const entityType = normalizeGrowthEntityType(extracted.growth_entity_type);
    const entityId = String(extracted.growth_entity_id || '');

    // Optimistic UI update - remove from lists
    setAllTasks(prev => prev.filter(t => t.id !== taskId));
    setTasks(prev => prev.filter(t => t.id !== taskId));

    // Clear selection if deleted task was selected
    if (selectedTask?.id === taskId) {
      setSelectedTask(null);
    }

    addToast(`Deleted: ${task.summary.slice(0, 40)}...`, "info", 3000);

    // API call
    try {
      if (opsDomain === 'growth' && entityType && entityId) {
        if (entityType === 'lead') {
          await leadsApi.delete(entityId);
        } else if (entityType === 'signal') {
          await signalsApi.delete(entityId);
        }
      } else {
        await capabilitiesApi.execute({
          key: 'delete_task_record',
          scope: buildGovernCapabilityScope({
            businessProfileId: activeProfile?.id,
            opsDomain,
            monthKey,
            taskId,
            modeContext: selectedTask?.id === taskId ? 'task' : viewMode,
            filters,
          }),
          args: { taskId, cascade: true },
          confirmed: true,
        });
      }
    } catch (error) {
      console.error("Failed to delete task:", error);
      addToast("Failed to delete task", "error");
      // Revert on error
      setAllTasks(prev => [...prev, task]);
      setTasks(prev => [...prev, task]);
    }
  }, [activeProfile?.id, addToast, allTasks, filters, monthKey, opsDomain, selectedTask?.id, viewMode]);

  if (loading) {
    return (
      <div
        className="relative h-full min-h-screen w-full bg-background"
        role="status"
        aria-live="polite"
        aria-label="Loading workspace"
      >
        <div className="absolute inset-x-0 top-0 h-0.5 bg-muted/60">
          <div className="h-full w-1/3 bg-emerald-500 motion-safe:animate-pulse" />
        </div>
      </div>
    );
  }

  // In swipe mode, `tasks` already reflects the active deck after header filters are applied.
  const swipeTasks = tasks;
  const orderedSwipeTasks = focusedTaskId
    ? [
        ...swipeTasks.filter(task => task.id === focusedTaskId),
        ...swipeTasks.filter(task => task.id !== focusedTaskId),
      ]
    : swipeTasks;
  const currentTask = orderedSwipeTasks[0];
  const selectedTasksForBulk = allTasks.filter((task) => selectedTaskIds.has(task.id));
  const actionTasks =
    viewMode === 'swipe'
      ? currentTask
        ? [currentTask]
        : []
      : selectedTasksForBulk.length > 0
      ? selectedTasksForBulk
      : selectedTask
      ? [selectedTask]
      : tasks[0]
      ? [tasks[0]]
      : [];
  const actionTaskCount = actionTasks.length;
  const canAct = actionTaskCount > 0;
  const canModerate = canAct;
  const resolveActionContextTasks = (taskId?: string): Task[] => {
    if (!taskId) return actionTasks;
    const match = [currentTask, selectedTask, ...actionTasks, ...tasks, ...allTasks].find(
      (candidate): candidate is Task => Boolean(candidate && candidate.id === taskId)
    );
    return match ? [match] : actionTasks.filter((task) => task.id === taskId);
  };

  const handleApproveFromBar = async () => {
    if (!canAct) return;
    if (viewMode === 'swipe' && currentTask) {
      await handleSwipe(currentTask.id, 'right');
      return;
    }
    if (opsDomain === 'growth') {
      for (const task of actionTasks) {
        const extracted = (task.extractedData || {}) as Record<string, any>;
        const entityType = normalizeGrowthEntityType(extracted.growth_entity_type);
        if (entityType === 'signal') {
          await handleLaneDrop(task, 'qualified');
        } else if (entityType === 'lead') {
          await handleLaneDrop(task, 'converted');
        }
      }
      if (selectedTaskIds.size > 0) setSelectedTaskIds(new Set());
      return;
    }
    for (const task of actionTasks) {
      await handleStatusChange(task.id, 'approved');
    }
    if (selectedTaskIds.size > 0) {
      setSelectedTaskIds(new Set());
    }
  };

  const handleRejectFromBar = async () => {
    if (!canAct) return;
    if (viewMode === 'swipe' && currentTask) {
      await handleSwipe(currentTask.id, 'left');
      return;
    }
    if (opsDomain === 'growth') {
      for (const task of actionTasks) {
        const extracted = (task.extractedData || {}) as Record<string, any>;
        const entityType = normalizeGrowthEntityType(extracted.growth_entity_type);
        const entityId = String(extracted.growth_entity_id || '');
        if (entityType === 'signal') {
          try {
            await signalsApi.dismiss(entityId);
            addToast('Signal dismissed', 'success', 2000);
          } catch (error) {
            console.error('Failed to dismiss signal:', error);
            addToast('Failed to dismiss signal', 'error');
          }
        } else if (entityType === 'lead') {
          await handleLaneDrop(task, 'lost');
        }
      }
      await fetchTasks(true, 'growth.bulk-reject');
      if (selectedTaskIds.size > 0) setSelectedTaskIds(new Set());
      return;
    }
    for (const task of actionTasks) {
      await handleStatusChange(task.id, 'rejected');
    }
    if (selectedTaskIds.size > 0) {
      setSelectedTaskIds(new Set());
    }
  };

  const handleSkipFromBar = async () => {
    if (!canAct) return;
    if (viewMode === 'swipe' && currentTask) {
      await handleSwipe(currentTask.id, 'up');
      return;
    }
    const cleared = selectedTaskIds.size;
    setSelectedTaskIds(new Set());
    if (cleared > 0) {
      addToast(`Skipped ${cleared} selected tasks`, 'skip', 2000);
    }
  };

  const handleContextFromBar = () => {
    if (!canAct) return;
    if (!selectedTask && actionTasks[0]) {
      setSelectedTask(actionTasks[0]);
    }
    setIsValidationChatOpen(true);
  };

  const shouldShowSwipe = viewMode === 'swipe';
  const [defaultMinConfidence, defaultMaxConfidence] = DEFAULT_TASK_FILTERS().confidenceRange;
  const hasActiveSwipeFilters =
    filters.status.length > 0 ||
    filters.type.length > 0 ||
    filters.confidenceRange[0] > defaultMinConfidence ||
    filters.confidenceRange[1] < defaultMaxConfidence;
  const swipeEmptyTitle = hasActiveSwipeFilters ? 'No matching cards' : 'All caught up!';
  const swipeEmptyMessage =
    hasActiveSwipeFilters
      ? 'No cards match the current filters.'
      : opsDomain === 'engineering' || opsDomain === 'growth'
        ? 'No queued tasks to execute.'
        : 'No pending/context tasks to verify.';

  if (!activeProfile && !loading) {
    return (
      <div className="finance-ops-theme h-screen flex flex-col bg-background">
        <header className="bg-card border-b border-border px-3 sm:px-6 py-3 sm:py-4 flex-shrink-0">
          <div className="flex justify-between items-center">
            <div className="flex items-center gap-2 sm:gap-3">
              <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-card shadow-sm ring-1 ring-border">
                <StimulirLogo to="/" size={22} />
              </div>
              <h1 className="text-lg sm:text-xl font-bold text-foreground whitespace-nowrap">Stimulir Console</h1>
            </div>
            <div className="flex items-center gap-1.5 sm:gap-2">
              <InboxPopover
                fallbackTaskId={null}
                currentMonthKey={monthKey}
                currentOpsDomain={opsDomain}
                onOpenTask={openTaskFromNotification}
              />
              <UserProfile />
            </div>
          </div>
        </header>
        <div className="flex-1 flex flex-col items-center justify-center p-6 text-center">
          <Building2 className="w-24 h-24 text-muted-foreground/20 mb-6" />
          <h2 className="text-2xl font-bold text-foreground mb-2">Welcome to Stimulir</h2>
          <p className="text-muted-foreground max-w-md mb-8">
            To get started, create a business profile to manage your tasks,
            or ask an owner to invite you to an existing business.
          </p>
          <Link
            to="/profiles"
            className="px-8 py-3 bg-primary text-primary-foreground rounded-xl font-bold hover:opacity-90 transition-opacity"
          >
            Create Business Profile
          </Link>
        </div>
      </div>
    );
  }

  if (activeProfile && !governModeEnabled) {
    return (
      <Navigate
        to={getOpsChatPath(opsDomain, {
          monthKey,
          freshToken: String(Date.now()),
        })}
        replace
      />
    );
  }

  return (
    <div className="finance-ops-theme h-screen flex flex-col bg-background overflow-hidden">
      {/* Header */}
      <header
        className={cn(
          'relative z-40 flex-shrink-0 border-b border-border bg-card',
          headerLayout.density === 'dense'
            ? 'px-3 py-2'
            : headerLayout.density === 'compact'
              ? 'px-3 py-2.5 sm:px-4'
              : 'px-3 py-2 sm:px-4 sm:py-3 lg:px-6 lg:py-4'
        )}
      >
        <div className={cn('relative flex items-center', headerGroupGapClass)}>
          <div className="min-w-0">
            <DesktopNavbarIdentity monthKey={monthKey} density={headerLayout.density} hideSubtitle={headerLayout.hideIdentitySubtitle} />
          </div>

          <div className="pointer-events-none absolute inset-y-0 left-1/2 flex -translate-x-1/2 items-center justify-center">
            <div className="pointer-events-auto relative flex items-center">
              <div className={cn('absolute right-full mr-3 flex items-center', headerGroupGapClass)}>
                <MonthYearSelector density={headerLayout.density} labelMode={headerLayout.monthLabelMode} />
                {headerLayout.showSeparators ? <div className="h-6 w-px bg-border" /> : null}
              </div>
              <PrimaryModeSwitcher
                activeMode="govern"
                onSelectMode={handleSelectPrimaryMode}
                density={headerLayout.density}
                iconOnly={headerLayout.iconOnlyPrimaryModes}
                className="shrink-0"
              />
            </div>
          </div>

          <div className="ml-auto min-w-0 overflow-visible">
            <div
              className={cn(
                'flex min-w-0 items-center justify-end overflow-visible',
                headerLayout.density === 'dense' ? 'pl-1' : headerLayout.density === 'compact' ? 'pl-2' : 'pl-3',
                headerLayout.allowWrap ? 'flex-wrap gap-y-2' : 'flex-nowrap',
                headerGroupGapClass
              )}
            >
              <GovernSubmodeSwitcher
                activeMode={viewMode}
                onSelectMode={handleSelectGovernSubmode}
                allowSwipe
                density={headerLayout.density}
                iconOnly={headerLayout.iconOnlyGovernModes}
                className="shrink-0"
              />
              <DesktopNavbarActionStrip
                density={headerLayout.density}
                allowWrap={headerLayout.allowWrap}
                workerButtonPlacement="before-panel-toggle"
                compactStatusPills={headerLayout.compactStatusPills}
                iconOnlyFilters={headerLayout.iconOnlyFilters}
                workersOpen={showLivePopover}
                onToggleWorkers={() => setShowLivePopover((current) => !current)}
                workerButtonRef={workerButtonRef}
                pills={quickFilters
                  .filter((item) => !item.hideWhenZero || (boardLaneCounts[item.id] || 0) > 0)
                  .map((item) => ({
                    id: item.id,
                    label: item.label,
                    count: boardLaneCounts[item.id] || 0,
                    active: filters.status.includes(item.id),
                    onClick: () => setQuickFilter(item.id),
                    activeClassName: quickFilterStyles[item.id]?.active || quickFilterStyles.pending.active,
                    idleClassName: quickFilterStyles[item.id]?.idle || quickFilterStyles.pending.idle,
                  }))}
                filters={filters}
                filterStatusOptions={filterStatusOptions}
                onChangeFilters={setFilters}
                filtersOpen={isFiltersOpen}
                onToggleFilters={() => setIsFiltersOpen(!isFiltersOpen)}
                onRefresh={() => void fetchTasks(true, 'ui.header-refresh')}
                refreshing={isRefreshing}
                panelToggle={{ isOpen: isPanelOpen, onToggle: () => setIsPanelOpen(!isPanelOpen) }}
                inbox={{
                  fallbackTaskId: selectedTask?.id || tasks[0]?.id || null,
                  currentMonthKey: monthKey,
                  currentOpsDomain: opsDomain,
                  onOpenTask: openTaskFromNotification,
                }}
              />
            </div>
          </div>
        </div>
      </header>

      {/* Main Content */}
      <div className="flex-1 flex overflow-hidden">
        {/* Left Panel - Task Feed */}
        <div className={cn(
          "flex-1 min-w-0 flex flex-col transition-all duration-300",
          isPanelOpen ? "mr-0" : "mr-0"
        )}>
          {shouldShowSwipe ? (
            // Swipe View
            <div className="flex-1 flex items-center justify-center relative px-4 py-6">
              {orderedSwipeTasks.length === 0 ? (
                <div className="flex flex-col items-center justify-center text-muted-foreground">
                  <div className="w-24 h-24 rounded-full bg-green-100 flex items-center justify-center mb-6">
                    <Check className="w-12 h-12 text-green-600" />
                  </div>
                  <p className="text-2xl font-semibold text-foreground">{swipeEmptyTitle}</p>
                  <p className="text-sm mt-2">{swipeEmptyMessage}</p>
                  <button
                    onClick={() => void fetchTasks(true, 'ui.empty-refresh')}
                    disabled={isRefreshing}
                    className="mt-6 px-6 py-2 bg-primary text-primary-foreground rounded-lg hover:opacity-90 transition-opacity disabled:opacity-50 flex items-center gap-2"
                  >
                    {isRefreshing && <RefreshCw className="w-4 h-4 animate-spin" />}
                    Refresh Tasks
                  </button>
                </div>
              ) : (
                <>
                  {/* Stack effect - background cards */}
                  {orderedSwipeTasks.length > 2 && (
                    <div className="absolute w-full max-w-md bg-card rounded-xl shadow-sm border border-border h-[420px] scale-90 translate-y-8 opacity-40" />
                  )}
                  {orderedSwipeTasks.length > 1 && (
                    <div className="absolute w-full max-w-md bg-card rounded-xl shadow-md border border-border h-[420px] scale-95 translate-y-4 opacity-70" />
                  )}

                  <SwipeArea
                    key={currentTask.id}
                    task={currentTask}
                    onSwipe={(dir) => handleSwipe(currentTask.id, dir)}
                    onClick={() => handleTaskSelect(currentTask)}
                    allowHorizontalSwipe={quickValidationEnabled}
                  />
                </>
              )}
            </div>
          ) : viewMode === 'kanban' ? (
            // Kanban View
            <div className="flex-1 overflow-hidden">
              <div
                ref={kanbanScrollRef}
                onPointerDown={handleKanbanPointerDown}
                onPointerMove={handleKanbanPointerMove}
                onPointerUp={handleKanbanPointerUp}
                onPointerLeave={handleKanbanPointerUp}
                className={cn(
                  "h-full overflow-x-auto overflow-y-hidden",
                  isKanbanPanning ? "cursor-grabbing" : "cursor-grab"
                )}
              >
                <div className="inline-flex h-full w-max gap-4 px-4 py-6">
                  {kanbanLanes.map((lane) => {
                    const laneTasks = kanbanGroups[lane.id] || [];
                    const isDragTarget = dragOverLane === lane.id;
                    const showLaneSyncAction =
                      (opsDomain === 'finance' && lane.id === 'leased') ||
                      (opsDomain === 'engineering' && lane.id === 'pending');
                    const laneSyncing = opsDomain === 'engineering' ? engineeringLinearSyncing : leasedLaneSyncing;
                    const laneSyncTitle =
                      opsDomain === 'engineering'
                        ? 'Sync Linear issues'
                        : `Sync bank feed tasks for ${monthKey}`;
                    const draggedTask = draggedTaskId
                      ? allTasks.find(task => task.id === draggedTaskId) || null
                      : null;
                    const canDrop =
                      draggedTask && canDropInLane(draggedTask, lane.id);

                    return (
                      <div
                        key={lane.id}
                        onDragOver={(event) => {
                          if (!draggedTask) return;
                          if (!canDropInLane(draggedTask, lane.id)) return;
                          event.preventDefault();
                          event.dataTransfer.dropEffect = 'move';
                          setDragOverLane(lane.id);
                        }}
                        onDragLeave={() => {
                          if (dragOverLane === lane.id) setDragOverLane(null);
                        }}
                        onDrop={(event) => {
                          event.preventDefault();
                          setDragOverLane(null);
                          const droppedTaskId = event.dataTransfer.getData('text/plain');
                          if (!droppedTaskId) return;
                          const task = allTasks.find(t => t.id === droppedTaskId);
                          if (!task) return;
                          if (!canDropInLane(task, lane.id)) return;
                          handleLaneDrop(task, lane.id);
                        }}
                        className={cn(
                          "flex h-full w-72 min-w-[18rem] shrink-0 flex-col rounded-xl border border-border/70 bg-secondary/30 p-3",
                          isDragTarget && canDrop && "ring-2 ring-primary/40 bg-primary/5"
                        )}
                      >
                        <div className="flex items-center justify-between">
                          <div className="flex items-center gap-2">
                            <span className={cn("h-2 w-2 rounded-full", lane.dot)} />
                            <h3 className="text-sm font-semibold text-foreground">{lane.label}</h3>
                            <span className="rounded-full bg-secondary px-2 py-0.5 text-xs text-muted-foreground">
                              {laneTasks.length}
                            </span>
                          </div>
                          {showLaneSyncAction ? (
                            <button
                              type="button"
                              data-kanban-interactive
                              onPointerDown={(event) => event.stopPropagation()}
                              onClick={() => void (opsDomain === 'engineering' ? handleEngineeringLinearSync() : handleLeasedLaneSync())}
                              disabled={laneSyncing}
                              title={laneSyncTitle}
                              aria-label={laneSyncTitle}
                              className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-border bg-card text-muted-foreground transition-colors hover:bg-secondary/60 disabled:cursor-not-allowed disabled:opacity-60"
                            >
                              <span className="relative inline-flex h-4 w-4 items-center justify-center">
                                <RefreshCw className={cn('h-4 w-4', laneSyncing && 'animate-spin')} />
                                <Zap className="absolute h-2.5 w-2.5" />
                              </span>
                            </button>
                          ) : null}
                        </div>
                        <p className="mt-1 text-xs text-muted-foreground">{lane.description}</p>
                        {isDragTarget && canDrop && (
                          <div className="mt-2 rounded-lg border border-dashed border-primary/40 bg-primary/10 px-2 py-1 text-xs text-primary">
                            {lane.dropHint}
                          </div>
                        )}
                        <div
                          className="mt-3 flex-1 space-y-3 overflow-y-auto pb-2 pr-1"
                          data-kanban-scroll
                        >
                          {laneTasks.length === 0 ? (
                            <div className="rounded-lg border border-dashed border-border/80 bg-background/60 px-3 py-4 text-center text-xs text-muted-foreground">
                              {lane.empty}
                            </div>
                          ) : (
                            laneTasks.map((task) => {
                              const taskLane = getBoardLane(task, opsDomain);
                              const isLocked = opsDomain === 'growth'
                                ? false
                                : taskLane === 'leased' || taskLane === 'failed';
                              return (
                                <div
                                  key={task.id}
                                  draggable={!isLocked}
                                  onDragStart={(event) => {
                                    if (isLocked) return;
                                    event.dataTransfer.setData('text/plain', task.id);
                                    event.dataTransfer.effectAllowed = 'move';
                                    setDraggedTaskId(task.id);
                                  }}
                                  onDragEnd={() => {
                                    setDraggedTaskId(null);
                                    setDragOverLane(null);
                                  }}
                                  onClick={() => handleTaskSelect(task)}
                                  data-kanban-card
                                  className={cn(
                                    "cursor-pointer transition-all",
                                    selectedTask?.id === task.id && "ring-2 ring-primary ring-offset-2",
                                    isLocked && "cursor-not-allowed opacity-80"
                                  )}
                                >
                                  <TaskCard task={task} showDeleteButton={false} className="max-w-none" />
                                </div>
                              );
                            })
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
          ) : (
            // List View (or when filtering non-pending tasks)
            <div className="flex-1 overflow-y-auto p-6">
              {tasks.length === 0 ? (
                <div className="flex flex-col items-center justify-center h-full text-muted-foreground">
                  <Filter className="w-16 h-16 mb-4 opacity-30" />
                  <p className="text-xl font-semibold text-foreground">No tasks match filters</p>
                  <p className="text-sm mt-2">Try adjusting your filter settings</p>
                  <button
                    onClick={() => setFilters({ status: [], type: [], confidenceRange: [0, 100] })}
                    className="mt-4 px-4 py-2 text-sm bg-secondary hover:bg-secondary/80 rounded-lg transition-colors"
                  >
                    Clear Filters
                  </button>
                </div>
              ) : (
              <div
                className={cn(
                  "mx-auto grid w-full max-w-[1600px] gap-4 justify-start",
                  "grid-cols-1 sm:grid-cols-[repeat(auto-fill,minmax(320px,360px))]"
                )}
              >
                <AnimatePresence mode="popLayout">
                  {tasks.map((task, index) => (
                    <motion.div
                      key={task.id}
                      layout
                      initial={{ opacity: 0, scale: 0.9 }}
                      animate={{ opacity: 1, scale: 1 }}
                      exit={{ opacity: 0, scale: 0.9 }}
                      transition={{ delay: index * 0.05 }}
                    >
                      <div
                        onClick={(event) =>
                          (() => {
                            handleListTaskSelect(task, {
                            shiftKey: event.shiftKey,
                            ctrlOrMetaKey: event.ctrlKey || event.metaKey,
                            });
                            // On narrow viewports we treat list taps as "open details" because
                            // the split panel toggle is hidden and there is no keyboard.
                            if (isNarrowViewport) {
                              handleTaskSelect(task);
                            }
                          })()
                        }
                        className={cn(
                          "relative cursor-pointer transition-all hover:scale-[1.02]",
                          selectedTask?.id === task.id && "ring-2 ring-primary ring-offset-2",
                          selectedTaskIds.has(task.id) && "ring-2 ring-primary ring-offset-2"
                        )}
                      >
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            handleListTaskSelect(task, {
                              shiftKey: e.shiftKey,
                              ctrlOrMetaKey: e.ctrlKey || e.metaKey,
                            });
                          }}
                          className={cn(
                            "absolute -right-2 -top-2 z-10 inline-flex h-6 w-6 items-center justify-center rounded-full border text-xs shadow-sm",
                            selectedTaskIds.has(task.id)
                              ? "border-primary bg-primary text-primary-foreground"
                              : "border-border bg-card text-muted-foreground"
                          )}
                          aria-label={selectedTaskIds.has(task.id) ? 'Deselect task' : 'Select task'}
                        >
                          {selectedTaskIds.has(task.id) ? '✓' : ''}
                        </button>
                        <TaskCard task={task} showDeleteButton={false} className="max-w-none h-full" />
                      </div>
                    </motion.div>
                  ))}
                </AnimatePresence>
              </div>
              )}
            </div>
          )}

          {/* Global Action Bar (all modes) */}
          {!isValidationChatOpen && (
            <div className="bg-card border-t border-border px-6 py-4 flex-shrink-0">
              <div className="mb-2 text-center text-xs text-muted-foreground">
                {viewMode === 'swipe'
                  ? (currentTask ? `Active task: ${currentTask.summary}` : 'No active task')
                  : selectedTaskIds.size > 0
                  ? `${selectedTaskIds.size} selected`
                  : selectedTask
                  ? `Focused: ${selectedTask.summary}`
                  : tasks[0]
                  ? 'No selection, using first visible task'
                  : 'No tasks in current scope'}
              </div>
              <div className="flex justify-center gap-4 max-w-md mx-auto">
                <ActionButton
                  icon={<X className="w-6 h-6" />}
                  label={opsDomain === 'engineering' ? 'Fail' : 'Reject'}
                  color="red"
                  onClick={handleRejectFromBar}
                  shortcut="← or X"
                  disabled={!canModerate}
                />
                <ActionButton
                  icon={<SkipForward className="w-6 h-6" />}
                  label="Skip"
                  color="gray"
                  onClick={handleSkipFromBar}
                  shortcut="↑"
                  disabled={!canModerate}
                />
                <ActionButton
                  icon={<MessageSquare className="w-6 h-6" />}
                  label="Context"
                  color="blue"
                  onClick={handleContextFromBar}
                  shortcut="C"
                  disabled={!canAct}
                />
                <ActionButton
                  icon={<Check className="w-6 h-6" />}
                  label={opsDomain === 'engineering' ? 'Complete' : 'Approve'}
                  color="green"
                  onClick={handleApproveFromBar}
                  shortcut="→ or Space"
                  disabled={!canModerate}
                />
              </div>
            </div>
          )}

          {/* Validation Chat Bar (replaces swipe actions after Context click) */}
          {isValidationChatOpen && (
            <TaskValidationChatBar
              opsDomain={opsDomain}
              viewMode={viewMode}
              currentTask={currentTask || null}
              selectedTask={selectedTask}
              visibleTasks={tasks}
              laneCounts={laneCounts}
              onApprove={async (taskId) => {
                await handleSwipe(taskId, 'right');
              }}
              onReject={async (taskId) => {
                await handleSwipe(taskId, 'left');
              }}
              onSkip={async (taskId) => {
                await handleSwipe(taskId, 'up');
              }}
              onContext={async (taskId) => {
                const contextTasks = resolveActionContextTasks(taskId);
                if (opsDomain === 'growth') {
                  openContextStudio(taskId, undefined, undefined, contextTasks);
                  setIsValidationChatOpen(false);
                  return;
                }
                openContextStudio(taskId, undefined, undefined, contextTasks);
              }}
              onAsk={async (seed, query, taskId) => {
                if (!taskId) {
                  addToast('Select a task first to start agent conversation', 'info');
                  return;
                }
                const contextTasks = resolveActionContextTasks(taskId);
                if (opsDomain === 'growth') {
                  openContextStudio(taskId, seed, query, contextTasks);
                  setIsValidationChatOpen(false);
                  return;
                }
                openContextStudio(taskId, seed, query, contextTasks);
              }}
              onError={(message) => addToast(message, 'error')}
              onAttachBankStatement={opsDomain === 'finance' ? handleAttachBankStatement : undefined}
              bankStatementUploadBusy={bankStatementUploadBusy}
            />
          )}
        </div>

        {/* Right Panel - Details */}
        <AnimatePresence>
          {isPanelOpen && !isNarrowViewport && (
            <motion.div
              initial={{ width: 0, opacity: 0 }}
              animate={{ width: 400, opacity: 1 }}
              exit={{ width: 0, opacity: 0 }}
              transition={{ type: 'spring', stiffness: 300, damping: 30 }}
              className="overflow-hidden flex-shrink-0"
            >
              <TaskDetailPanel
                task={selectedTask || currentTask || null}
                onClose={() => setIsPanelOpen(false)}
                onStatusChange={handleStatusChange}
                onSaveDetails={handleSaveDetails}
                editCapabilities={(selectedTask || currentTask) ? buildTaskEditCapabilities((selectedTask || currentTask) as Task) : undefined}
                onRequestContext={(task) => {
                  setSelectedTask(task);
                  setIsValidationChatOpen(true);
                }}
                onOpenGrowthLeadPanel={(leadId, initialTab = 'details') => {
                  setSelectedGrowthLeadId(leadId);
                  setSelectedGrowthLeadTab(initialTab);
                  setIsPanelOpen(false);
                }}
                onDelete={handleDeleteTask}
                onCancelContextRequest={async (taskId) => {
                  const task = allTasks.find(t => t.id === taskId);
                  if (task) {
                    try {
                      await handleReturnTaskToLease(task, { cancelPendingContextRequests: true });
                      addToast('Context request cancelled, task returned to agent', 'info', 3000);
                    } catch (error) {
                      console.error('Failed to update task status:', error);
                      addToast('Failed to update task status', 'error');
                    }
                  }
                }}
              />
            </motion.div>
          )}
        </AnimatePresence>

        {/* Mobile Drawer - Details */}
        <AnimatePresence>
          {isPanelOpen && isNarrowViewport && (
            <>
              <motion.div
                key="task-detail-backdrop"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                className="fixed inset-0 z-40 bg-transparent"
                onClick={() => setIsPanelOpen(false)}
              />
              <motion.div
                key="task-detail-drawer"
                initial={{ x: '100%', opacity: 0 }}
                animate={{ x: 0, opacity: 1 }}
                exit={{ x: '100%', opacity: 0 }}
                transition={{ type: 'spring', stiffness: 340, damping: 34 }}
                className="fixed inset-y-0 right-0 z-50 w-full max-w-[520px] overflow-hidden shadow-2xl"
              >
                <TaskDetailPanel
                  task={selectedTask || currentTask || null}
                  onClose={() => setIsPanelOpen(false)}
                  onStatusChange={handleStatusChange}
                  onSaveDetails={handleSaveDetails}
                  editCapabilities={(selectedTask || currentTask) ? buildTaskEditCapabilities((selectedTask || currentTask) as Task) : undefined}
                  onRequestContext={(task) => {
                    setSelectedTask(task);
                    setIsValidationChatOpen(true);
                    setIsPanelOpen(false);
                  }}
                  onOpenGrowthLeadPanel={(leadId, initialTab = 'details') => {
                    setSelectedGrowthLeadId(leadId);
                    setSelectedGrowthLeadTab(initialTab);
                    setIsPanelOpen(false);
                  }}
                  onDelete={handleDeleteTask}
                  onCancelContextRequest={async (taskId) => {
                    const task = allTasks.find(t => t.id === taskId);
                    if (task) {
                      try {
                        await handleReturnTaskToLease(task, { cancelPendingContextRequests: true });
                        addToast('Context request cancelled, task returned to agent', 'info', 3000);
                      } catch (error) {
                        console.error('Failed to update task status:', error);
                        addToast('Failed to update task status', 'error');
                      }
                    }
                  }}
                />
              </motion.div>
            </>
          )}
        </AnimatePresence>

      </div>

      {keyboardHintPhase !== 'hidden' ? (
        <div className="bg-secondary/50 px-6 py-2 text-center text-sm text-muted-foreground border-t border-border flex-shrink-0">
          <span
            className={cn(
              'select-none pointer-events-none transition-opacity duration-500',
              keyboardHintPhase === 'fade' && 'opacity-0'
            )}
          >
            Keyboard: ← → ↑ ↓ Space X C D(etails) Esc(exit chat)
          </span>
        </div>
      ) : null}

      {/* Session Replay Modal */}
      <AnimatePresence>
        {showReplay && (
          <SessionReplayViewer
            session={MOCK_SESSION}
            onClose={() => setShowReplay(false)}
          />
        )}
      </AnimatePresence>

      <LeadSidePanel
        leadId={selectedGrowthLeadId}
        isOpen={Boolean(selectedGrowthLeadId)}
        initialTab={selectedGrowthLeadTab}
        onClose={() => setSelectedGrowthLeadId(null)}
      />

      {/* Worker Status Popover */}
      <WorkerStatusPopover
        isOpen={showLivePopover}
        onClose={() => setShowLivePopover(false)}
        opsDomain={opsDomain}
        triggerRef={workerButtonRef}
        onGrowthItemSelect={handleGrowthWorkerSelect}
        engineeringSnapshot={engineeringSnapshot}
      />


    </div>
  );
}

function ActionButton({
  icon,
  label,
  color,
  onClick,
  shortcut,
  disabled = false,
}: {
  icon: React.ReactNode;
  label: string;
  color: 'red' | 'green' | 'blue' | 'gray';
  onClick: () => void | Promise<void>;
  shortcut: string;
  disabled?: boolean;
}) {
  const colors = {
    red: 'bg-red-100 text-red-600 hover:bg-red-200 border-red-200',
    green: 'bg-green-100 text-green-600 hover:bg-green-200 border-green-200',
    blue: 'bg-[hsl(var(--accent,28_30%_95%))] text-primary hover:bg-[hsl(var(--accent,28_30%_95%)/0.80)] border-primary/25',
    gray: 'bg-secondary/60 text-muted-foreground hover:bg-secondary border-border',
  };

  return (
    <button
      onClick={onClick}
      disabled={disabled}
      className={`flex flex-col items-center justify-center gap-1 w-16 h-16 p-2 rounded-xl border transition-all ${disabled ? 'opacity-40 cursor-not-allowed' : 'hover:scale-105'} ${colors[color]}`}
      title={`${label} (${shortcut})`}
    >
      {icon}
      <span className="text-xs font-medium">{label}</span>
    </button>
  );
}
