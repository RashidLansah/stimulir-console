import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  ActivityIndicator,
  Image,
  KeyboardAvoidingView,
  Linking,
  Modal,
  Platform,
  Pressable,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
  useWindowDimensions,
} from 'react-native';
import { useNavigation, useRoute } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import type { RouteProp } from '@react-navigation/native';

import type { OpsDomain } from '../lib/ops-domain';
import type { RootStackParamList } from '../navigation/types';
import type { AuditVideoEntry, Task, TaskExecutionDetail, TaskExecutionFlowStep, WorkerFlowSection } from '../types/api';
import {
  completeBrowserContextTakeover,
  createDocumentAccessUrl,
  startBrowserContextTakeover,
  dismissGrowthSignal,
  fetchTaskExecutionDetail,
  fetchTaskById,
  getGrowthLead,
  getGrowthSignal,
  qualifyGrowthSignal,
  unqualifyGrowthLead,
  updateGrowthLead,
  updateGrowthLeadStage,
  updateGrowthSignal,
  updateTaskDetails,
  updateTaskStatus,
  type DocumentAccessUrlResponse,
} from '../lib/api';
import { fixturesEnabled, getFixtureTaskById } from '../lib/parity-fixtures';
import { mapGrowthBoardCardToTask, mapLeadToGrowthBoardCard, mapSignalToGrowthBoardCard } from '../lib/growth-board-mapper';
import { useOpsDomain } from '../state/ops-domain';
import { MobileActionBar } from '../components/mobile/MobileActionBar';
import { MobileBottomTabs, type BottomTabKey } from '../components/mobile/MobileBottomTabs';
import { Icon, type IconName } from '../components/mobile/Icon';
import { colors, radii, spacing, typography } from '../lib/theme';

type Nav = NativeStackNavigationProp<RootStackParamList>;
type R = RouteProp<RootStackParamList, 'TaskDetail'>;

type MobileEntityRef =
  | { kind: 'task'; id: string }
  | { kind: 'growth-signal'; id: string }
  | { kind: 'growth-lead'; id: string };

type DetailFieldRow = {
  key: string;
  label: string;
  value: string;
};

type ToolItem = {
  id: string;
  name: string;
  handle: string;
  desc: string;
  icon: IconName;
};

type ExecutionStepRow = {
  key: string;
  stepNumber: number;
  label: string;
  summary: string;
  outcome: string;
  timestamp?: string | null;
};

type ExecutionWorkerSectionRow = {
  key: string;
  workerLabel: string;
  sourceLabel: string | null;
  rows: ExecutionStepRow[];
  videos: AuditVideoEntry[];
};

type TaskDetailsWorkspace = 'finance' | 'engineering' | 'growth-lead' | 'growth-signal' | 'growth-other';

type TaskEditFormState = {
  summary: string;
  amount: string;
  currency: string;
  vendor: string;
  category: string;
  date: string;
  description: string;
  leadName: string;
  leadCompany: string;
  leadTitle: string;
  leadEmail: string;
  leadLinkedinUrl: string;
  leadStage: string;
  leadNotes: string;
};

const GROWTH_LEAD_STAGE_OPTIONS = ['qualified', 'contacted', 'engaged', 'demo', 'converted', 'lost'] as const;

function parseMobileEntityId(raw: string): MobileEntityRef {
  const value = String(raw || '').trim();
  if (!value) return { kind: 'task', id: '' };

  const idx = value.indexOf(':');
  if (idx === -1) return { kind: 'task', id: value };

  const prefix = value.slice(0, idx);
  const id = value.slice(idx + 1);
  if (prefix === 'growth-signal') return { kind: 'growth-signal', id };
  if (prefix === 'growth-lead') return { kind: 'growth-lead', id };
  return { kind: 'task', id: value };
}

function clamp(score: number | null | undefined) {
  const v = typeof score === 'number' ? Math.round(score) : 0;
  return Math.max(0, Math.min(100, v));
}

function amountLabel(task: Task): string {
  const ed = (task.extracted_data || {}) as Record<string, unknown>;
  const raw = ed.amount ?? ed.total_amount ?? ed.transaction_amount ?? ed.deal_value;
  const curRaw = ed.currency ?? ed.currency_code ?? 'GBP';
  const amount = typeof raw === 'number' ? raw : Number(raw || 0);
  const currency = typeof curRaw === 'string' ? curRaw.toUpperCase() : 'GBP';
  const sym = currency === 'USD' ? '$' : currency === 'EUR' ? 'EUR ' : '£';
  if (!Number.isFinite(amount) || amount === 0) return '';
  return `${sym} ${amount.toFixed(2)}`;
}

function formatDateTime(value?: string | null): string {
  if (!value) return '';
  const dt = new Date(value);
  if (!Number.isFinite(+dt)) return String(value);
  const date = dt.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
  const time = dt.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit', hour12: false });
  return `${date}, ${time}`;
}

function statusLabel(status: string): string {
  const s = String(status || '').toLowerCase();
  if (s === 'needs_context') return 'Needs Context';
  if (s === 'needs_human') return 'Needs Human';
  return s.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

function statusPillColors(status: string): { bg: string; text: string } {
  const s = String(status || '').toLowerCase();
  if (s === 'approved' || s === 'completed') return { bg: '#d9fbe8', text: '#008236' };
  if (s === 'rejected' || s === 'failed') return { bg: '#fee2e2', text: '#c10007' };
  if (s === 'needs_context' || s === 'needs_human') return { bg: '#fef9c2', text: '#92400e' };
  return { bg: '#fef3c7', text: '#8a4b10' };
}

function titleCaseFromSnake(value: string) {
  return value
    .replace(/_/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

function formatFieldValue(value: unknown): string {
  if (value == null) return '';
  if (typeof value === 'string') return value;
  if (typeof value === 'number') return Number.isFinite(value) ? String(value) : '';
  if (typeof value === 'boolean') return String(value);
  try {
    const json = JSON.stringify(value);
    return json.length > 120 ? `${json.slice(0, 117)}...` : json;
  } catch {
    return String(value);
  }
}

function buildExtractedRows(task: Task): DetailFieldRow[] {
  const ed = (task.extracted_data || {}) as Record<string, unknown>;
  const labels: Record<string, string> = {
    xero_transaction_id: 'Xero Transaction_id',
    transaction_type: 'Transaction Type',
    contact_name: 'Contact Name',
    contact_id: 'Contact Id',
    vendor: 'Vendor',
    vendor_name: 'Vendor',
    category: 'Category',
    date: 'Date',
    description: 'Description',
    source: 'Source',
    stage: 'Stage',
    updated: 'Updated',
    created: 'Created',
    amount: 'Amount',
    currency: 'Currency',
  };
  const order = [
    'xero_transaction_id',
    'transaction_type',
    'contact_name',
    'contact_id',
    'vendor',
    'vendor_name',
    'category',
    'date',
    'source',
    'stage',
    'updated',
    'created',
    'description',
  ];

  const rows: DetailFieldRow[] = [];
  const seen = new Set<string>();

  for (const key of order) {
    const value = formatFieldValue(ed[key]);
    if (!value) continue;
    rows.push({ key, label: labels[key] || titleCaseFromSnake(key), value });
    seen.add(key);
  }

  const extras = Object.keys(ed)
    .filter((key) => !seen.has(key))
    .sort((a, b) => a.localeCompare(b));

  for (const key of extras) {
    const value = formatFieldValue(ed[key]);
    if (!value) continue;
    rows.push({ key, label: labels[key] || titleCaseFromSnake(key), value });
  }

  if (rows.length > 0) return rows;

  const fallback = [
    { key: 'summary', label: 'Summary', value: String(task.summary || '') },
    { key: 'task_type', label: 'Task Type', value: titleCaseFromSnake(String(task.task_type || 'task')) },
  ].filter((row) => row.value);
  return fallback;
}

function collectEvidenceDocumentIds(extracted: Record<string, unknown>): string[] {
  const ids: string[] = [];
  const pushIfPresent = (value: unknown) => {
    const id = String(value || '').trim();
    if (id) ids.push(id);
  };

  for (const key of ['input_document_id', 'output_csv_document_id', 'output_json_document_id']) {
    pushIfPresent(extracted?.[key]);
  }

  const evidence = extracted?.evidence_doc_ids;
  if (Array.isArray(evidence)) {
    evidence.forEach((value) => pushIfPresent(value));
  }

  for (const key of ['matched_invoice', 'invoice_details']) {
    const value = extracted?.[key];
    if (value && typeof value === 'object') {
      const maybeDoc = value as Record<string, unknown>;
      pushIfPresent(maybeDoc.document_id);
      pushIfPresent(maybeDoc.doc_id);
      pushIfPresent(maybeDoc.id);
    }
  }

  return Array.from(new Set(ids));
}

function attachmentDisplayName(doc: DocumentAccessUrlResponse): string {
  const key = String(doc.storage_key || '').trim();
  if (!key) return `Document ${String(doc.document_id || '').slice(0, 8)}`;
  const base = key.split('/').pop() || key;
  try {
    return decodeURIComponent(base);
  } catch {
    return base;
  }
}

function isImageAttachment(doc: DocumentAccessUrlResponse): boolean {
  return String(doc.content_type || '').toLowerCase().startsWith('image/');
}

function isPdfAttachment(doc: DocumentAccessUrlResponse): boolean {
  const contentType = String(doc.content_type || '').toLowerCase();
  const key = String(doc.storage_key || '').toLowerCase();
  return contentType.includes('pdf') || key.endsWith('.pdf');
}

function getTaskDetailsWorkspace(task: Task): TaskDetailsWorkspace {
  const extracted = (task.extracted_data || {}) as Record<string, any>;
  const rawDomain = String(extracted.ops_domain || extracted.domain || '').toLowerCase().trim();
  const taskType = String(task.task_type || '').toLowerCase().trim();
  const taskId = String(task.id || '').trim().toLowerCase();
  const idPrefix = taskId.includes(':') ? taskId.slice(0, taskId.indexOf(':')) : '';
  const growthEntityType = String(extracted.growth_entity_type || '').toLowerCase().trim();

  if (
    growthEntityType === 'lead' ||
    taskType === 'growth_lead' ||
    idPrefix === 'growth-lead' ||
    idPrefix === 'growth_lead'
  ) return 'growth-lead';
  if (
    growthEntityType === 'signal' ||
    taskType === 'growth_signal' ||
    idPrefix === 'growth-signal' ||
    idPrefix === 'growth_signal'
  ) return 'growth-signal';
  if (rawDomain === 'growth_ops' || taskType.startsWith('growth_')) return 'growth-other';
  if (rawDomain === 'engineering_ops' || taskType.startsWith('engineering_') || taskType === 'developer_task') {
    return 'engineering';
  }
  return 'finance';
}

function getGrowthLeadRaw(task: Task): Record<string, any> | null {
  const extracted = (task.extracted_data || {}) as Record<string, any>;
  const entityType = String(extracted.growth_entity_type || '').toLowerCase().trim();
  const taskType = String(task.task_type || '').toLowerCase().trim();
  const taskId = String(task.id || '').trim().toLowerCase();
  const idPrefix = taskId.includes(':') ? taskId.slice(0, taskId.indexOf(':')) : '';
  if (entityType !== 'lead' && taskType !== 'growth_lead' && idPrefix !== 'growth-lead' && idPrefix !== 'growth_lead') {
    return null;
  }
  const raw = extracted.raw;
  if (!raw || typeof raw !== 'object') return null;
  return raw as Record<string, any>;
}

function buildEditFormFromTask(task: Task): TaskEditFormState {
  const extracted = (task.extracted_data || {}) as Record<string, any>;
  const workspace = getTaskDetailsWorkspace(task);
  const rawLead = workspace === 'growth-lead' ? getGrowthLeadRaw(task) : null;
  const leadName = typeof rawLead?.name === 'string' ? rawLead.name : '';
  const leadCompany = typeof rawLead?.company_name === 'string' ? rawLead.company_name : '';
  const leadTitle = typeof rawLead?.title === 'string'
    ? rawLead.title
    : typeof rawLead?.job_title === 'string'
      ? rawLead.job_title
      : '';
  const leadEmail = typeof rawLead?.email === 'string' ? rawLead.email : '';
  const leadLinkedinUrl = typeof rawLead?.linkedin_url === 'string' ? rawLead.linkedin_url : '';
  const leadStage = typeof rawLead?.stage === 'string'
    ? rawLead.stage
    : (typeof extracted.growth_stage === 'string' ? extracted.growth_stage : '');
  const leadNotes = typeof rawLead?.notes === 'string' ? rawLead.notes : '';

  const summary = workspace === 'growth-lead'
    ? (leadName || task.summary || '')
    : (task.summary || '');
  const vendor = workspace === 'growth-lead'
    ? (leadCompany || (typeof extracted.vendor === 'string' ? extracted.vendor : ''))
    : (typeof extracted.vendor === 'string' ? extracted.vendor : '');
  const description = workspace === 'growth-lead'
    ? (leadNotes || (typeof extracted.description === 'string' ? extracted.description : ''))
    : (typeof extracted.description === 'string' ? extracted.description : '');
  const category = workspace === 'growth-lead'
    ? (leadStage || (typeof extracted.category === 'string' ? extracted.category : ''))
    : (typeof extracted.category === 'string' ? extracted.category : '');

  const amountRaw = extracted.amount ?? extracted.total_amount ?? extracted.transaction_amount ?? null;
  const amount = typeof amountRaw === 'number' ? amountRaw : Number(amountRaw);
  const amountString = Number.isFinite(amount) ? String(amount) : '';

  const currency = typeof extracted.currency === 'string'
    ? extracted.currency
    : typeof extracted.currency_code === 'string'
      ? extracted.currency_code
      : '';

  return {
    summary,
    amount: amountString,
    currency,
    vendor,
    category,
    date: typeof extracted.date === 'string' ? extracted.date : '',
    description,
    leadName,
    leadCompany,
    leadTitle,
    leadEmail,
    leadLinkedinUrl,
    leadStage,
    leadNotes,
  };
}

function normalizeOptionalText(value: string): string | null {
  const trimmed = String(value || '').trim();
  return trimmed ? trimmed : null;
}

function normalizeSignalSource(value: string): string | null {
  const trimmed = String(value || '').trim().toLowerCase();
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
}

function buildToolItems(domain: OpsDomain, query: string): ToolItem[] {
  const tools: ToolItem[] = [
    {
      id: 'developer',
      name: 'Developer Worker',
      handle: '@developer',
      desc: 'Attach terminal/files runtime tools',
      icon: 'terminal',
    },
    {
      id: 'notion',
      name: 'Notion',
      handle: '@notion',
      desc: 'Docs and databases',
      icon: 'link',
    },
  ];

  if (domain === 'finance') {
    tools.push({
      id: 'xero',
      name: 'Xero',
      handle: '@xero',
      desc: 'Accounting and invoices',
      icon: 'file-text',
    });
  }

  if (domain === 'engineering') {
    tools.push(
      {
        id: 'github',
        name: 'GitHub',
        handle: '@github',
        desc: 'Repositories and pull requests',
        icon: 'link',
      },
      {
        id: 'linear',
        name: 'Linear',
        handle: '@linear',
        desc: 'Issues and project workflows',
        icon: 'link',
      }
    );
  }

  if (domain === 'growth') {
    tools.push(
      {
        id: 'radar',
        name: 'Demand Radar',
        handle: '@radar',
        desc: 'Scan for fresh demand signals',
        icon: 'zap',
      },
      {
        id: 'lead',
        name: 'Lead',
        handle: '@lead',
        desc: 'Apply context to a qualified lead',
        icon: 'tag',
      }
    );
  }

  const needle = query.trim().toLowerCase();
  if (!needle) return tools;
  return tools.filter((tool) => `${tool.name} ${tool.handle} ${tool.desc}`.toLowerCase().includes(needle));
}

function formatStepTime(value?: string | null): string {
  if (!value) return '';
  const dt = new Date(value);
  if (!Number.isFinite(+dt)) return '';
  return dt.toLocaleTimeString('en-GB', {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  });
}

function formatVideoDuration(seconds?: number | null): string {
  if (typeof seconds !== 'number' || !Number.isFinite(seconds) || seconds < 0) return '';
  const total = Math.round(seconds);
  const mins = Math.floor(total / 60);
  const secs = total % 60;
  return `${mins}:${String(secs).padStart(2, '0')}`;
}

function executionWorkerLabel(task: Task | null, execution: TaskExecutionDetail | null): string {
  if (String(execution?.audit_domain || '').toLowerCase() === 'growth') {
    return 'Growth Worker';
  }
  const leasedBy = String(execution?.leased_by || '').toLowerCase();
  const forkCreatedBy = String(execution?.fork_created_by || '').toLowerCase();
  const taskType = String(task?.task_type || '').toLowerCase();
  if (taskType === 'bookkeeping' || leasedBy.includes('bookkeeper') || forkCreatedBy.includes('bookkeeper')) {
    return 'Bookkeeper Worker';
  }
  return 'Research Worker';
}

function executionSourceLabel(workerLabel: string, source?: string | null): string | null {
  const s = String(source || '').toLowerCase();
  if (s === 'durable_events') return `Source: ${workerLabel} (durable trace)`;
  if (s === 'execution_timeline') return `Source: ${workerLabel} (execution timeline)`;
  if (s === 'browser_execution') return `Source: ${workerLabel} (browser execution)`;
  if (s === 'ingestion') return `Source: ${workerLabel} (ingestion pipeline)`;
  return null;
}

function flowStepsToRows(flowSteps: TaskExecutionFlowStep[], keyPrefix: string): ExecutionStepRow[] {
  if (!Array.isArray(flowSteps) || flowSteps.length === 0) return [];
  if (flowSteps.length > 0) {
    return [...flowSteps]
      .sort((a, b) => Number(a.step_number || 0) - Number(b.step_number || 0))
      .map((step, idx) => ({
        key: `${keyPrefix}-${step.step_number}-${idx}`,
        stepNumber: Number(step.step_number || idx + 1),
        label: String(step.label || `Step ${idx + 1}`),
        summary: String(step.task || ''),
        outcome: String(step.outcome || ''),
        timestamp: step.timestamp || null,
      }));
  }
  return [];
}

function executionRows(execution: TaskExecutionDetail | null): ExecutionStepRow[] {
  if (!execution) return [];

  const flowSteps = Array.isArray(execution.flow_steps) ? execution.flow_steps : [];
  if (flowSteps.length > 0) {
    return flowStepsToRows(flowSteps, 'flow');
  }

  const timelineSteps = Array.isArray(execution.execution_timeline) ? execution.execution_timeline : [];
  if (timelineSteps.length > 0) {
    return [...timelineSteps]
      .sort((a, b) => Number(a.step_number || 0) - Number(b.step_number || 0))
      .map((step, idx) => {
        const duration = typeof step.duration_ms === 'number' ? `${Math.round(step.duration_ms)}ms` : '';
        const summary = step.error ? String(step.error) : duration;
        return {
          key: `timeline-${step.step_number}-${idx}`,
          stepNumber: Number(step.step_number || idx + 1),
          label: String(step.action || `Step ${idx + 1}`),
          summary,
          outcome: step.success === false ? 'error' : step.success === true ? 'success' : '',
          timestamp: step.timestamp || null,
        };
      });
  }

  const customerSteps = Array.isArray(execution.customer_flow_steps) ? execution.customer_flow_steps : [];
  if (customerSteps.length > 0) {
    return [...customerSteps]
      .sort((a, b) => Number(a.step_number || 0) - Number(b.step_number || 0))
      .map((step, idx) => {
        const details = step.details && typeof step.details === 'object' ? (step.details as Record<string, unknown>) : null;
        const summary = typeof details?.summary === 'string' ? details.summary : '';
        return {
          key: `customer-${step.step_number}-${idx}`,
          stepNumber: Number(step.step_number || idx + 1),
          label: String(step.label || `Step ${idx + 1}`),
          summary,
          outcome: String(step.outcome || ''),
          timestamp: step.timestamp || null,
        };
      });
  }

  return [];
}

function executionWorkerSections(task: Task | null, execution: TaskExecutionDetail | null): ExecutionWorkerSectionRow[] {
  if (!execution) return [];

  const configuredSections = Array.isArray(execution.worker_flows)
    ? execution.worker_flows.filter((section) => {
        const sectionSteps = Array.isArray(section?.flow_steps) ? section.flow_steps : [];
        const sectionVideos = Array.isArray(section?.videos) ? section.videos : [];
        return sectionSteps.length > 0 || sectionVideos.length > 0;
      })
    : [];

  if (configuredSections.length > 0) {
    return configuredSections.map((section: WorkerFlowSection, sectionIndex: number) => {
      const workerLabel = String(section.worker_label || section.worker || 'Worker');
      const sectionSteps = Array.isArray(section.flow_steps) ? section.flow_steps : [];
      const rows = flowStepsToRows(sectionSteps, `worker-${section.worker}-${sectionIndex}`);
      const videos = Array.isArray(section.videos)
        ? section.videos.filter(
            (video) => Boolean(video?.available && typeof video.url === 'string' && video.url.trim().length > 0)
          )
        : [];
      return {
        key: `${section.worker}-${sectionIndex}`,
        workerLabel,
        sourceLabel: executionSourceLabel(workerLabel, section.source || null),
        rows,
        videos,
      };
    });
  }

  const fallbackWorkerLabel = executionWorkerLabel(task, execution);
  const fallbackVideos = Array.isArray(execution.audit_videos)
    ? execution.audit_videos.filter(
        (video) => Boolean(video?.available && typeof video.url === 'string' && video.url.trim().length > 0)
      )
    : [];
  const fallbackRows = executionRows(execution);
  return [
    {
      key: 'fallback',
      workerLabel: fallbackWorkerLabel,
      sourceLabel: executionSourceLabel(fallbackWorkerLabel, execution.timeline_source),
      rows: fallbackRows,
      videos: fallbackVideos,
    },
  ];
}

export function TaskDetailScreen() {
  const route = useRoute<R>();
  const navigation = useNavigation<Nav>();
  const { opsDomain: selectedOpsDomain } = useOpsDomain();
  const { width, height } = useWindowDimensions();

  const compactUi = width <= 440 || height <= 760;

  const { taskId, opsDomain: routeOpsDomain, focusAsk } = route.params;
  const entity = useMemo(() => parseMobileEntityId(taskId), [taskId]);
  const activeDomain: OpsDomain = routeOpsDomain || selectedOpsDomain;

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [task, setTask] = useState<Task | null>(null);
  const [executionDetail, setExecutionDetail] = useState<TaskExecutionDetail | null>(null);
  const [loadingExecution, setLoadingExecution] = useState(false);
  const [executionFlowCollapsed, setExecutionFlowCollapsed] = useState(false);
  const [mutating, setMutating] = useState(false);

  const [askText, setAskText] = useState('');
  const [toolsOpen, setToolsOpen] = useState(false);
  const [toolQuery, setToolQuery] = useState('');
  const [editOpen, setEditOpen] = useState(false);
  const [editSaving, setEditSaving] = useState(false);
  const [editError, setEditError] = useState<string | null>(null);
  const [editForm, setEditForm] = useState<TaskEditFormState | null>(null);
  const [takeoverLoading, setTakeoverLoading] = useState(false);
  const [takeoverMessage, setTakeoverMessage] = useState<string | null>(null);
  const [takeoverError, setTakeoverError] = useState<string | null>(null);
  const [attachmentsLoading, setAttachmentsLoading] = useState(false);
  const [attachmentsError, setAttachmentsError] = useState<string | null>(null);
  const [attachments, setAttachments] = useState<DocumentAccessUrlResponse[]>([]);
  const askInputRef = useRef<TextInput | null>(null);

  const toolItems = useMemo(() => buildToolItems(activeDomain, toolQuery), [activeDomain, toolQuery]);

  const load = useCallback(async () => {
    setError(null);
    try {
      if (fixturesEnabled) {
        const seeded = getFixtureTaskById(taskId, activeDomain);
        setTask(seeded);
        setExecutionDetail(null);
        setLoadingExecution(false);
        if (!seeded) setError('Task not found');
        return;
      }

      if (!entity.id) {
        setTask(null);
        setExecutionDetail(null);
        setLoadingExecution(false);
        setError('Task not found');
        return;
      }

      if (entity.kind === 'growth-signal') {
        const signal = await getGrowthSignal(entity.id);
        setTask(mapGrowthBoardCardToTask(mapSignalToGrowthBoardCard(signal)));
        setExecutionDetail(null);
        setLoadingExecution(false);
        return;
      }

      if (entity.kind === 'growth-lead') {
        const lead = await getGrowthLead(entity.id);
        setTask(mapGrowthBoardCardToTask(mapLeadToGrowthBoardCard(lead)));
        setExecutionDetail(null);
        setLoadingExecution(false);
        return;
      }

      const found = await fetchTaskById(entity.id);
      setTask(found);
      setExecutionFlowCollapsed(false);
      setLoadingExecution(true);
      try {
        const detail = await fetchTaskExecutionDetail(entity.id);
        setExecutionDetail(detail);
      } catch {
        setExecutionDetail(null);
      } finally {
        setLoadingExecution(false);
      }
    } catch (err: any) {
      setError(err?.message || 'Failed to load task');
      setTask(null);
      setExecutionDetail(null);
      setLoadingExecution(false);
    }
  }, [activeDomain, entity.id, entity.kind, taskId]);

  useEffect(() => {
    (async () => {
      setLoading(true);
      await load();
      setLoading(false);
    })();
  }, [load]);

  useEffect(() => {
    if (!focusAsk || loading || !task) return;
    const t = setTimeout(() => askInputRef.current?.focus(), 150);
    return () => clearTimeout(t);
  }, [focusAsk, loading, task]);

  useEffect(() => {
    setTakeoverLoading(false);
    setTakeoverMessage(null);
    setTakeoverError(null);
  }, [entity.id]);

  const taskWorkspace: TaskDetailsWorkspace = task ? getTaskDetailsWorkspace(task) : 'finance';

  const handleEditFieldChange = useCallback((field: keyof TaskEditFormState, value: string) => {
    setEditForm((prev) => (prev ? { ...prev, [field]: value } : prev));
  }, []);

  const openEditDetails = useCallback(() => {
    if (!task) return;
    setEditForm(buildEditFormFromTask(task));
    setEditError(null);
    setEditOpen(true);
  }, [task]);

  const closeEditDetails = useCallback(() => {
    if (editSaving) return;
    setEditOpen(false);
    setEditError(null);
  }, [editSaving]);

  const saveEditDetails = useCallback(async () => {
    if (!task || !editForm || editSaving || !entity.id) return;

    setEditSaving(true);
    setEditError(null);
    try {
      if (fixturesEnabled) {
        const patchedExtracted: Record<string, any> = {
          ...(task.extracted_data || {}),
          vendor: editForm.vendor,
          category: editForm.category,
          date: editForm.date,
          description: editForm.description,
          currency: editForm.currency,
        };
        if (editForm.amount.trim()) {
          const amountNum = Number(editForm.amount);
          if (Number.isFinite(amountNum)) patchedExtracted.amount = amountNum;
        }
        setTask({ ...task, summary: editForm.summary, extracted_data: patchedExtracted });
        setEditOpen(false);
        return;
      }

      if (entity.kind === 'task') {
        const payload: Parameters<typeof updateTaskDetails>[0] = {
          taskId: entity.id,
          summary: normalizeOptionalText(editForm.summary),
          vendor: normalizeOptionalText(editForm.vendor),
          category: normalizeOptionalText(editForm.category),
          date: normalizeOptionalText(editForm.date),
          description: normalizeOptionalText(editForm.description),
        };
        if (taskWorkspace !== 'engineering') {
          const rawAmount = editForm.amount.trim();
          if (rawAmount === '') {
            payload.amount = null;
          } else {
            const parsed = Number(rawAmount);
            if (!Number.isFinite(parsed)) {
              throw new Error('Amount must be a valid number.');
            }
            payload.amount = parsed;
          }
          payload.currency = normalizeOptionalText(editForm.currency)?.toUpperCase() || null;
        }

        const updated = await updateTaskDetails(payload);
        setTask(updated);
        setEditOpen(false);
        return;
      }

      if (entity.kind === 'growth-signal') {
        const source = normalizeSignalSource(editForm.vendor);
        const signalPayload: Parameters<typeof updateGrowthSignal>[0] = {
          id: entity.id,
          title: normalizeOptionalText(editForm.summary),
          content: normalizeOptionalText(editForm.description),
        };
        if (source) signalPayload.source = source;
        const updatedSignal = await updateGrowthSignal(signalPayload);
        setTask(mapGrowthBoardCardToTask(mapSignalToGrowthBoardCard(updatedSignal)));
        setEditOpen(false);
        return;
      }

      if (entity.kind === 'growth-lead') {
        await updateGrowthLead({
          id: entity.id,
          name: normalizeOptionalText(editForm.leadName || editForm.summary),
          company_name: normalizeOptionalText(editForm.leadCompany || editForm.vendor),
          job_title: normalizeOptionalText(editForm.leadTitle),
          email: normalizeOptionalText(editForm.leadEmail),
          linkedin_url: normalizeOptionalText(editForm.leadLinkedinUrl),
          notes: normalizeOptionalText(editForm.leadNotes || editForm.description),
        });

        const nextStage = String(editForm.leadStage || '').trim().toLowerCase();
        const currentStage = String(((task.extracted_data || {}) as Record<string, any>).growth_stage || '')
          .trim()
          .toLowerCase();
        if (nextStage && GROWTH_LEAD_STAGE_OPTIONS.includes(nextStage as (typeof GROWTH_LEAD_STAGE_OPTIONS)[number]) && nextStage !== currentStage) {
          await updateGrowthLeadStage({ id: entity.id, stage: nextStage });
        }

        const updatedLead = await getGrowthLead(entity.id);
        setTask(mapGrowthBoardCardToTask(mapLeadToGrowthBoardCard(updatedLead)));
        setEditOpen(false);
        return;
      }

      await load();
      setEditOpen(false);
    } catch (err: any) {
      setEditError(err?.message || 'Failed to save task details');
    } finally {
      setEditSaving(false);
    }
  }, [editForm, editSaving, entity.id, entity.kind, load, task, taskWorkspace]);

  const mutateStatus = useCallback(
    async (status: string) => {
      if (!task || mutating) return;
      setMutating(true);
      const prev = task;
      setTask({ ...task, status });
      try {
        if (!fixturesEnabled) {
          if (entity.kind === 'growth-signal') {
            if (status === 'approved') {
              await qualifyGrowthSignal(entity.id);
              navigation.goBack();
              return;
            }
            if (status === 'rejected') {
              await dismissGrowthSignal(entity.id);
              navigation.goBack();
              return;
            }
            await load();
            return;
          }

          if (entity.kind === 'growth-lead') {
            if (status === 'approved') {
              await updateGrowthLeadStage({ id: entity.id, stage: 'converted' });
              navigation.goBack();
              return;
            }
            if (status === 'rejected') {
              await unqualifyGrowthLead(entity.id);
              navigation.goBack();
              return;
            }
            if (status === 'needs_context') {
              await updateGrowthLeadStage({ id: entity.id, stage: 'engaged' });
              await load();
              return;
            }
            await load();
            return;
          }

          const verifiedAt = ['approved', 'rejected'].includes(status) ? new Date().toISOString() : undefined;
          const updated = await updateTaskStatus({ taskId: entity.id, status, verifiedAt });
          setTask(updated);
        }
      } catch {
        setTask(prev);
      } finally {
        setMutating(false);
      }
    },
    [entity.id, entity.kind, load, mutating, navigation, task]
  );

  const openAskThread = useCallback(() => {
    if (!task) return;
    const prompt = askText.trim();
    setAskText('');
    navigation.navigate('ChatThreadNew', {
      opsDomain: activeDomain,
      taskId: task.id,
      prompt: prompt || undefined,
      title: task.summary || 'Task chat',
    });
  }, [activeDomain, askText, navigation, task]);

  const handleNavigateTab = useCallback(
    (next: BottomTabKey) => {
      if (next === 'home') {
        navigation.navigate('Main', { screen: 'Home', params: { opsDomain: activeDomain } });
        return;
      }
      if (next === 'inbox') {
        navigation.navigate('Main', { screen: 'Inbox', params: { opsDomain: activeDomain } });
        return;
      }
      if (next === 'live') {
        navigation.navigate('Main', { screen: 'Live', params: { opsDomain: activeDomain } });
        return;
      }
      navigation.navigate('Main', {
        screen: 'More',
        params: { screen: 'MoreHome', params: { opsDomain: activeDomain } },
      });
    },
    [activeDomain, navigation]
  );

  const bottomReserved = compactUi ? 248 : 270;
  const confidence = clamp(task?.confidence_score);
  const isHighConf = confidence >= 70;
  const amount = task ? amountLabel(task) : '';
  const statusColors = statusPillColors(task?.status || 'pending');
  const eventTime = formatDateTime(task?.created_at || task?.verified_at || null);
  const extractedRows = task ? buildExtractedRows(task) : [];
  const extracted = (task?.extracted_data || {}) as Record<string, unknown>;
  const attachmentDocIds = collectEvidenceDocumentIds(extracted);
  const attachmentSignature = attachmentDocIds.join('|');
  const authState = String(executionDetail?.auth_state || extracted.auth_state || 'unknown')
    .trim()
    .toLowerCase();
  const authStateLabel = authState.replace(/_/g, ' ');
  const authProfileState = String(
    executionDetail?.auth_profile_state ||
      extracted.auth_profile_state ||
      extracted.auth_profile ||
      extracted.profile ||
      'unknown'
  )
    .trim()
    .toLowerCase();
  const authPolicy = String(executionDetail?.auth_policy || extracted.auth_policy || extracted.policy || 'session_only')
    .trim()
    .toLowerCase();
  const blockedReason = String(executionDetail?.blocked_reason || extracted.blocked_reason || '').trim();
  const reauthRequired = Boolean(executionDetail?.reauth_handoff_required || extracted.reauth_handoff_required);
  const graduationReason = String(executionDetail?.graduation_reason || extracted.graduation_reason || '').trim();
  const graduationConfidenceRaw = executionDetail?.graduation_confidence ?? extracted.graduation_confidence;
  const graduationThresholdRaw = executionDetail?.graduation_threshold ?? extracted.graduation_threshold;
  const graduationConfidence =
    typeof graduationConfidenceRaw === 'number'
      ? graduationConfidenceRaw
      : Number.isFinite(Number(graduationConfidenceRaw))
        ? Number(graduationConfidenceRaw)
        : null;
  const graduationThreshold =
    typeof graduationThresholdRaw === 'number'
      ? graduationThresholdRaw
      : Number.isFinite(Number(graduationThresholdRaw))
        ? Number(graduationThresholdRaw)
        : null;
  const contextQualityRaw = executionDetail?.context_quality_score ?? extracted.context_quality_score;
  const contextQualityScore =
    typeof contextQualityRaw === 'number'
      ? contextQualityRaw
      : Number.isFinite(Number(contextQualityRaw))
        ? Number(contextQualityRaw)
        : null;
  const reauthRequestedAt = String(executionDetail?.reauth_requested_at || extracted.reauth_requested_at || '').trim();
  const authProbeFinalUrl = String(executionDetail?.auth_probe_final_url || extracted.auth_probe_final_url || '').trim();
  const needsContextReasonText = reauthRequired
    ? 'Session refresh is required to continue automation. Start takeover to refresh your Xero session.'
    : graduationReason === 'below_threshold'
      ? 'Graduation score is below the configured threshold.'
      : graduationReason === 'invoice_found'
        ? 'Invoice evidence found but additional review is still required.'
        : graduationReason
          ? 'Graduation score policy requested human context.'
          : String(extracted.needs_context_reason || '').trim() || 'Additional context is required to proceed.';
  const workerSections = executionWorkerSections(task, executionDetail);
  const flowRows = workerSections.flatMap((section) => section.rows);
  const auditModePreference = executionDetail?.audit_mode_preference || 'timeline';
  const auditModeEffective = executionDetail?.audit_mode_effective || 'timeline';
  const auditVideos = workerSections.flatMap((section) => section.videos);
  const hasRetroAuditVideo = auditVideos.length > 0;
  const showVideoFirstAudit = auditModeEffective === 'retro_video' && hasRetroAuditVideo;
  const showAuditFallbackBadge = Boolean(executionDetail?.audit_fallback_applied);
  const hasExecutionTimeline =
    workerSections.some((section) => section.rows.length > 0 || section.videos.length > 0) ||
    (executionDetail?.timeline_event_count || 0) > 0 ||
    (Array.isArray(executionDetail?.execution_timeline) && (executionDetail?.execution_timeline?.length || 0) > 0);
  const isWaitingForFirstStep = String(executionDetail?.timeline_state || '') === 'waiting_for_first_step';
  const workerLabel =
    workerSections.length > 1
      ? 'Multi Worker'
      : workerSections.length === 1
        ? workerSections[0].workerLabel
        : executionWorkerLabel(task, executionDetail);
  const timelineSource = workerSections.length > 1 ? null : workerSections[0]?.sourceLabel || null;
  const openExternalUrl = useCallback(async (url: string, title: string) => {
    const target = String(url || '').trim();
    if (!target) return;
    try {
      const supported = await Linking.canOpenURL(target);
      if (!supported) {
        Alert.alert(title, target);
        return;
      }
      await Linking.openURL(target);
    } catch {
      Alert.alert(title, 'Please try again.');
    }
  }, []);
  const openInAppWebViewViaDeepLink = useCallback(
    async (url: string): Promise<boolean> => {
      const target = String(url || '').trim();
      if (!target) return false;
      try {
        navigation.navigate('ManagedAuth', { url: target, title: 'Managed Auth' });
        return true;
      } catch {
        return false;
      }
    },
    [navigation]
  );
  const fetchExecutionDetail = useCallback(async (): Promise<TaskExecutionDetail | null> => {
    if (fixturesEnabled || entity.kind !== 'task' || !entity.id) return null;
    try {
      const detail = await fetchTaskExecutionDetail(entity.id);
      setExecutionDetail(detail);
      return detail;
    } catch {
      return null;
    }
  }, [entity.id, entity.kind]);

  const runTakeoverAction = useCallback(
    async (action: 'start' | 'complete') => {
      if (fixturesEnabled || entity.kind !== 'task' || !entity.id) return;

      let current = executionDetail;
      for (let i = 0; i < 3; i += 1) {
        const reqId = String(current?.browser_context_request_id || '').trim();
        if (reqId) break;
        // Worker may set reauth flags before creating BrowserContextRequest row.
        // Retry a couple times so mobile does not dead-end on missing request id.
        // eslint-disable-next-line no-await-in-loop
        current = await fetchExecutionDetail();
        if (String(current?.browser_context_request_id || '').trim()) break;
        // eslint-disable-next-line no-await-in-loop
        await new Promise((resolve) => setTimeout(resolve, 400));
      }

      const requestId = String(current?.browser_context_request_id || '').trim();
      if (!requestId) {
        setTakeoverError('No takeover request id available yet. Please wait a moment and retry.');
        setTakeoverMessage(null);
        return;
      }

      setTakeoverLoading(true);
      setTakeoverError(null);
      setTakeoverMessage(action === 'start' ? 'Starting takeover...' : 'Resuming automation...');

      try {
        if (action === 'start') {
          const response = await startBrowserContextTakeover(requestId);
          const viewerUrl = String(response?.viewer_url || '').trim();
          if (viewerUrl) {
            const openedInApp = await openInAppWebViewViaDeepLink(viewerUrl);
            if (openedInApp) {
              setTakeoverMessage('Takeover started in-app. Complete login, then tap Resume Automation.');
            } else {
              setTakeoverMessage('Takeover started. Unable to open managed auth view automatically; complete login, then tap Resume Automation.');
            }
          } else {
            setTakeoverMessage('Takeover started. Open the managed auth session, then tap Resume Automation.');
          }
        } else {
          await completeBrowserContextTakeover(requestId, {});
          setTakeoverMessage('Resume requested. If session is refreshed, automation will re-queue shortly.');
        }
        await fetchExecutionDetail();
      } catch (error) {
        const message =
          error && typeof error === 'object' && 'message' in error
            ? String((error as any).message)
            : 'Takeover request failed';
        setTakeoverError(message);
        setTakeoverMessage(null);
      } finally {
        setTakeoverLoading(false);
      }
    },
    [entity.id, entity.kind, executionDetail, fetchExecutionDetail, openInAppWebViewViaDeepLink]
  );

  useEffect(() => {
    let cancelled = false;
    const docIds = attachmentSignature ? attachmentSignature.split('|').filter(Boolean) : [];

    const run = async () => {
      if (!task || docIds.length === 0) {
        setAttachments([]);
        setAttachmentsError(null);
        setAttachmentsLoading(false);
        return;
      }

      setAttachmentsLoading(true);
      setAttachmentsError(null);
      try {
        const resolved = await Promise.all(
          docIds.map(async (documentId) => {
            try {
              return await createDocumentAccessUrl(documentId);
            } catch {
              return null;
            }
          })
        );

        if (cancelled) return;
        const available = resolved.filter(
          (item): item is DocumentAccessUrlResponse => Boolean(item && item.access_url)
        );
        setAttachments(available);
        if (available.length === 0) {
          setAttachmentsError('Attachment references were found, but no accessible files could be loaded.');
        }
      } catch {
        if (cancelled) return;
        setAttachments([]);
        setAttachmentsError('Failed to load attachments.');
      } finally {
        if (!cancelled) setAttachmentsLoading(false);
      }
    };

    void run();
    return () => {
      cancelled = true;
    };
  }, [attachmentSignature, task?.id]);

  const showExecutionFlowSection =
    entity.kind === 'task' &&
    (loadingExecution ||
      hasExecutionTimeline ||
      isWaitingForFirstStep ||
      String(executionDetail?.timeline_source || '') === 'durable_events' ||
      showVideoFirstAudit ||
      showAuditFallbackBadge);

  return (
    <SafeAreaView style={styles.safe}>
      <View style={styles.navBar}>
        <TouchableOpacity style={styles.backBtn} onPress={() => navigation.goBack()}>
          <Icon name="arrow-left" size={16} color={colors.foreground} />
          <Text style={styles.backText}>Back</Text>
        </TouchableOpacity>

        <View style={styles.navCenter}>
          <Text style={styles.navTitle}>Task Detail</Text>
          <Text style={styles.navSubtitle} numberOfLines={1}>
            {task?.summary || String(taskId || '')}
          </Text>
        </View>

        <TouchableOpacity
          style={[styles.editBtn, (!task || mutating) && styles.editBtnDisabled]}
          onPress={openEditDetails}
          disabled={!task || mutating}
        >
          <Text style={styles.editBtnText}>Edit Details</Text>
        </TouchableOpacity>
      </View>

      {loading ? (
        <View style={styles.center}>
          <ActivityIndicator size="large" color={colors.primary} />
        </View>
      ) : !task ? (
        <View style={styles.center}>
          <Text style={styles.errorText}>{error || 'Task not found'}</Text>
        </View>
      ) : (
        <ScrollView style={styles.scroll} contentContainerStyle={[styles.scrollContent, { paddingBottom: bottomReserved }]}>
          <Text style={styles.taskTitle}>{task.summary || task.task_type}</Text>

          <View style={styles.taskMetaRow}>
            <View style={[styles.statusChip, { backgroundColor: statusColors.bg }]}>
              <Text style={[styles.statusChipText, { color: statusColors.text }]}>{statusLabel(task.status)}</Text>
            </View>
            {eventTime ? (
              <View style={styles.timeRow}>
                <Icon name="clock" size={17} color={colors.mutedForeground} />
                <Text style={styles.timeText}>{eventTime}</Text>
              </View>
            ) : null}
          </View>

          <View style={styles.amountCard}>
            <Text style={styles.amountLabel}>Amount</Text>
            <Text style={styles.amountValue}>{amount || '—'}</Text>
          </View>

          <View style={styles.confCard}>
            <View style={styles.confHeader}>
              <Text style={styles.confTitle}>AI Confidence</Text>
              <View style={styles.confRight}>
                <Icon name={isHighConf ? 'trending-up' : 'trending-down'} size={22} color={isHighConf ? colors.success : colors.reject} />
                <Text style={[styles.confPercent, { color: isHighConf ? colors.success : colors.reject }]}>{confidence}%</Text>
              </View>
            </View>
            <View style={styles.confTrack}>
              <View style={[styles.confFill, { width: `${confidence}%`, backgroundColor: isHighConf ? colors.successStrong : colors.reject }]} />
            </View>
          </View>

          {task.status === 'needs_context' ? (
            <View style={styles.needsContextCard}>
              <Text style={styles.needsContextTitle}>NEEDS CONTEXT REASON</Text>
              <Text style={styles.needsContextBody}>{needsContextReasonText}</Text>
              {!reauthRequired && graduationReason ? (
                <Text style={styles.needsContextMeta}>
                  Graduation score:{' '}
                  {typeof graduationConfidence === 'number' ? `${(graduationConfidence * 100).toFixed(0)}%` : 'N/A'}
                  {typeof graduationThreshold === 'number' ? `, threshold: ${(graduationThreshold * 100).toFixed(0)}%` : ''}
                </Text>
              ) : null}
            </View>
          ) : null}

          <View style={styles.authCard}>
            <Text style={styles.sectionLabel}>AUTH STATE</Text>
            <View style={styles.authStateRow}>
              <View
                style={[
                  styles.authPill,
                  authState === 'authenticated'
                    ? styles.authPillSuccess
                    : authState === 'unauthenticated'
                      ? styles.authPillWarning
                      : styles.authPillNeutral,
                ]}
              >
                <Text
                  style={[
                    styles.authPillText,
                    authState === 'authenticated'
                      ? styles.authPillTextSuccess
                      : authState === 'unauthenticated'
                        ? styles.authPillTextWarning
                        : styles.authPillTextNeutral,
                  ]}
                >
                  {authStateLabel}
                </Text>
              </View>
              {blockedReason ? <Text style={styles.authMetaInline}>blocked: {blockedReason}</Text> : null}
            </View>
            <View style={styles.authMetaWrap}>
              <Text style={styles.authMetaInline}>profile: {authProfileState}</Text>
              <Text style={styles.authMetaInline}>policy: {authPolicy}</Text>
              {typeof contextQualityScore === 'number' ? (
                <Text style={styles.authMetaInline}>quality: {contextQualityScore}</Text>
              ) : null}
            </View>

            {reauthRequired ? (
              <View style={styles.takeoverWrap}>
                <Text style={styles.takeoverNotice}>
                  Session refresh required. Automation is paused until takeover is completed.
                </Text>

                <View style={styles.takeoverButtonRow}>
                  <TouchableOpacity
                    style={[styles.takeoverButton, styles.takeoverStartButton, takeoverLoading && styles.takeoverButtonDisabled]}
                    disabled={takeoverLoading}
                    onPress={() => void runTakeoverAction('start')}
                  >
                    <Text style={[styles.takeoverButtonText, styles.takeoverStartButtonText]}>Start Takeover</Text>
                  </TouchableOpacity>
                  <TouchableOpacity
                    style={[styles.takeoverButton, styles.takeoverResumeButton, takeoverLoading && styles.takeoverButtonDisabled]}
                    disabled={takeoverLoading}
                    onPress={() => void runTakeoverAction('complete')}
                  >
                    <Text style={[styles.takeoverButtonText, styles.takeoverResumeButtonText]}>Resume Automation</Text>
                  </TouchableOpacity>
                </View>

                {takeoverMessage || takeoverError ? (
                  <Text
                    style={[
                      styles.takeoverFeedback,
                      takeoverError ? styles.takeoverFeedbackError : styles.takeoverFeedbackInfo,
                    ]}
                  >
                    {takeoverError || takeoverMessage}
                  </Text>
                ) : null}

                {reauthRequestedAt || authProbeFinalUrl ? (
                  <View style={styles.takeoverMetaWrap}>
                    <Text style={styles.takeoverMetaText}>
                      {reauthRequestedAt ? `Requested: ${formatDateTime(reauthRequestedAt)}` : 'Requested: -'}
                    </Text>
                    {authProbeFinalUrl ? (
                      <TouchableOpacity
                        style={styles.takeoverProbeLink}
                        onPress={() => void openExternalUrl(authProbeFinalUrl, 'Cannot open probe URL')}
                      >
                        <Icon name="link" size={12} color={colors.mutedForeground} />
                        <Text style={styles.takeoverProbeLinkText} numberOfLines={1}>
                          Probe URL: {authProbeFinalUrl}
                        </Text>
                      </TouchableOpacity>
                    ) : null}
                  </View>
                ) : null}
              </View>
            ) : null}
          </View>

          <Text style={styles.sectionLabel}>EXTRACTED DATA</Text>
          <View style={styles.dataCard}>
            {extractedRows.map((row, index) => (
              <View key={`${row.key}-${index}`} style={[styles.dataRow, index === extractedRows.length - 1 && styles.dataRowLast]}>
                <View style={styles.dataRowLeft}>
                  <Icon name="file-text" size={16} color={colors.mutedForeground} />
                  <Text style={styles.dataRowLabel}>{row.label}</Text>
                </View>
                <Text style={styles.dataRowValue} numberOfLines={2}>{row.value}</Text>
              </View>
            ))}
          </View>

          {attachmentDocIds.length > 0 ? (
            <>
              <Text style={styles.sectionLabel}>ATTACHMENTS</Text>
              <View style={styles.attachmentsCard}>
                {attachmentsLoading ? (
                  <View style={styles.attachmentsLoadingRow}>
                    <ActivityIndicator size="small" color={colors.primary} />
                    <Text style={styles.attachmentsLoadingText}>Loading attachments...</Text>
                  </View>
                ) : null}

                {!attachmentsLoading && attachmentsError ? (
                  <View style={styles.attachmentsWarningCard}>
                    <Text style={styles.attachmentsWarningText}>{attachmentsError}</Text>
                  </View>
                ) : null}

                {!attachmentsLoading &&
                  !attachmentsError &&
                  attachments.map((doc) => {
                    const image = isImageAttachment(doc);
                    const pdf = isPdfAttachment(doc);
                    const name = attachmentDisplayName(doc);
                    return (
                      <View key={doc.document_id} style={styles.attachmentItem}>
                        <View style={styles.attachmentHeader}>
                          <View style={styles.attachmentMeta}>
                            <Icon
                              name={image ? 'image' : 'file-text'}
                              size={16}
                              color={colors.mutedForeground}
                            />
                            <View style={styles.attachmentTextWrap}>
                              <Text style={styles.attachmentName} numberOfLines={1}>
                                {name}
                              </Text>
                              <Text style={styles.attachmentType} numberOfLines={1}>
                                {doc.content_type || doc.document_kind || 'document'}
                              </Text>
                            </View>
                          </View>
                          <TouchableOpacity
                            style={styles.attachmentOpenBtn}
                            onPress={() => void openExternalUrl(doc.access_url, 'Cannot open attachment')}
                          >
                            <Text style={styles.attachmentOpenBtnText}>{pdf ? 'Open PDF' : 'Open'}</Text>
                          </TouchableOpacity>
                        </View>

                        {image ? (
                          <Image
                            source={{ uri: doc.access_url }}
                            style={styles.attachmentImage}
                            resizeMode="contain"
                          />
                        ) : null}
                      </View>
                    );
                  })}
              </View>
            </>
          ) : null}

          {showExecutionFlowSection ? (
            <View style={styles.executionSection}>
              <TouchableOpacity
                style={styles.executionHeader}
                activeOpacity={0.85}
                onPress={() => setExecutionFlowCollapsed((prev) => !prev)}
              >
                <View style={styles.executionHeaderLeft}>
                  <Text style={styles.sectionLabel}>EXECUTION FLOW</Text>
                  <View style={styles.executionWorkerBadge}>
                    <Text style={styles.executionWorkerBadgeText}>{workerLabel}</Text>
                  </View>
                </View>
                <Icon
                  name={executionFlowCollapsed ? 'chevron-right' : 'chevron-down'}
                  size={16}
                  color={colors.mutedForeground}
                />
              </TouchableOpacity>

              {timelineSource ? <Text style={styles.executionSourceText}>{timelineSource}</Text> : null}

              {!executionFlowCollapsed ? (
                loadingExecution ? (
                  <View style={styles.executionLoadingRow}>
                    <ActivityIndicator size="small" color={colors.primary} />
                  </View>
                ) : (
                  <View style={styles.executionRowsWrap}>
                    {showAuditFallbackBadge ? (
                      <View style={styles.executionFallbackCard}>
                        <Text style={styles.executionFallbackText}>
                          Retro video unavailable, showing timeline.
                          {executionDetail?.audit_fallback_reason ? ` ${executionDetail.audit_fallback_reason}` : ''}
                        </Text>
                      </View>
                    ) : null}

                    {isWaitingForFirstStep ? (
                      <View style={styles.executionWaitingCard}>
                        <Text style={styles.executionWaitingText}>
                          Research started. First execution step will appear once browser actions are persisted.
                        </Text>
                      </View>
                    ) : null}

                    {workerSections.map((section) => (
                      <View key={section.key} style={styles.executionWorkerSectionCard}>
                        <View style={styles.executionWorkerSectionHeader}>
                          <Text style={styles.executionWorkerSectionTitle}>{section.workerLabel}</Text>
                          {section.sourceLabel ? (
                            <Text style={styles.executionWorkerSectionSource} numberOfLines={1}>
                              {section.sourceLabel}
                            </Text>
                          ) : null}
                        </View>

                        {showVideoFirstAudit && section.videos.length > 0 ? (
                          <View style={styles.executionVideoCard}>
                            <View style={styles.executionVideoHeader}>
                              <Text style={styles.executionVideoTitle}>RETRO AUDIT VIDEOS</Text>
                              <Text style={styles.executionVideoMeta}>
                                Preferred: {auditModePreference === 'retro_video' ? 'retro video' : 'timeline'}
                              </Text>
                            </View>
                            <View style={styles.executionVideoList}>
                              {section.videos.map((video, index) => (
                                <TouchableOpacity
                                  key={`${section.key}-${video.worker}-${video.stage}-${index}`}
                                  style={styles.executionVideoRow}
                                  onPress={() => void openExternalUrl(String(video.url || ''), 'Cannot open video link')}
                                >
                                  <View style={styles.executionVideoRowBody}>
                                    <Text style={styles.executionVideoRowTitle} numberOfLines={1}>
                                      {`${String(video.worker || 'worker').replace(/_/g, ' ')} · ${String(video.stage || 'session').replace(/_/g, ' ')}`}
                                    </Text>
                                    {typeof video.duration_seconds === 'number' ? (
                                      <Text style={styles.executionVideoRowMeta}>
                                        {formatVideoDuration(video.duration_seconds)}
                                      </Text>
                                    ) : null}
                                  </View>
                                  <Icon name="chevron-right" size={14} color={colors.mutedForeground} />
                                </TouchableOpacity>
                              ))}
                            </View>
                          </View>
                        ) : null}

                        {section.rows.map((step) => {
                          const isError = step.outcome === 'error';
                          const isStart = step.outcome === 'start';
                          return (
                            <View
                              key={step.key}
                              style={[
                                styles.executionRow,
                                isError ? styles.executionRowError : isStart ? styles.executionRowStart : styles.executionRowNeutral,
                              ]}
                            >
                              <View style={styles.executionStepCircle}>
                                <Text style={styles.executionStepCircleText}>{step.stepNumber}</Text>
                              </View>
                              <View style={styles.executionStepBody}>
                                <Text style={styles.executionStepLabel} numberOfLines={1}>
                                  {step.label}
                                </Text>
                                {step.summary ? (
                                  <Text style={styles.executionStepSummary} numberOfLines={1}>
                                    {step.summary}
                                  </Text>
                                ) : null}
                              </View>
                              {step.timestamp ? (
                                <Text style={styles.executionStepTime}>{formatStepTime(step.timestamp)}</Text>
                              ) : null}
                            </View>
                          );
                        })}
                      </View>
                    ))}

                    {!isWaitingForFirstStep && flowRows.length === 0 ? (
                      <View style={styles.executionEmptyCard}>
                        <Text style={styles.executionEmptyText}>Execution details are not available for this task yet.</Text>
                      </View>
                    ) : null}
                  </View>
                )
              ) : null}
            </View>
          ) : null}
        </ScrollView>
      )}

      <KeyboardAvoidingView
        style={styles.bottomDock}
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
        keyboardVerticalOffset={0}
      >
        {task ? (
          <>
            <View style={styles.askDock}>
              <View style={styles.askInputShell}>
                <TouchableOpacity style={styles.askPlus} onPress={() => setToolsOpen(true)}>
                  <Icon name="plus" size={20} color={colors.foreground} />
                </TouchableOpacity>
                <TextInput
                  ref={askInputRef}
                  style={styles.askInput}
                  value={askText}
                  onChangeText={setAskText}
                  placeholder="Ask AI about this task"
                  placeholderTextColor={colors.mutedForeground}
                  returnKeyType="send"
                  onSubmitEditing={openAskThread}
                />
                <TouchableOpacity
                  style={[styles.askButton, !askText.trim() && styles.askButtonDisabled]}
                  onPress={openAskThread}
                >
                  <Text style={[styles.askButtonText, !askText.trim() && styles.askButtonTextDisabled]}>Ask</Text>
                </TouchableOpacity>
              </View>
            </View>

            <MobileActionBar
              compact={compactUi}
              disabled={mutating}
              onReject={() => void mutateStatus('rejected')}
              onSkip={() => navigation.goBack()}
              onContext={() => askInputRef.current?.focus()}
              onApprove={() => void mutateStatus('approved')}
            />
          </>
        ) : null}
        <MobileBottomTabs active="home" onNavigate={handleNavigateTab} />
      </KeyboardAvoidingView>

      <Modal visible={editOpen} transparent animationType="fade" onRequestClose={closeEditDetails}>
        <Pressable style={styles.editBackdrop} onPress={closeEditDetails}>
          <Pressable style={styles.editSheet} onPress={() => undefined}>
            <View style={styles.editHeader}>
              <View style={styles.editHeaderTextWrap}>
                <Text style={styles.editTitle}>Edit Details</Text>
                <Text style={styles.editSubtitle}>
                  {taskWorkspace === 'growth-lead'
                    ? 'Update lead details'
                    : taskWorkspace === 'growth-signal'
                      ? 'Update signal details'
                      : 'Update task details'}
                </Text>
              </View>
              <TouchableOpacity style={styles.editClose} onPress={closeEditDetails} disabled={editSaving}>
                <Icon name="x" size={16} color={colors.foreground} />
              </TouchableOpacity>
            </View>

            <ScrollView style={styles.editBody} contentContainerStyle={styles.editBodyContent}>
              {editError ? <Text style={styles.editError}>{editError}</Text> : null}

              {taskWorkspace === 'growth-lead' ? (
                <>
                  <EditField
                    label="Lead Name"
                    value={editForm?.leadName || ''}
                    onChangeText={(value) => handleEditFieldChange('leadName', value)}
                    placeholder="Lead name"
                  />
                  <EditField
                    label="Company"
                    value={editForm?.leadCompany || ''}
                    onChangeText={(value) => handleEditFieldChange('leadCompany', value)}
                    placeholder="Company"
                  />
                  <EditField
                    label="Title"
                    value={editForm?.leadTitle || ''}
                    onChangeText={(value) => handleEditFieldChange('leadTitle', value)}
                    placeholder="Role/title"
                  />
                  <EditField
                    label="Email"
                    value={editForm?.leadEmail || ''}
                    onChangeText={(value) => handleEditFieldChange('leadEmail', value)}
                    placeholder="name@company.com"
                    keyboardType="email-address"
                    autoCapitalize="none"
                  />
                  <EditField
                    label="LinkedIn URL"
                    value={editForm?.leadLinkedinUrl || ''}
                    onChangeText={(value) => handleEditFieldChange('leadLinkedinUrl', value)}
                    placeholder="https://linkedin.com/in/..."
                    autoCapitalize="none"
                  />

                  <View style={styles.editField}>
                    <Text style={styles.editFieldLabel}>Stage</Text>
                    <View style={styles.stageChips}>
                      {GROWTH_LEAD_STAGE_OPTIONS.map((stage) => {
                        const active = String(editForm?.leadStage || '').toLowerCase() === stage;
                        return (
                          <TouchableOpacity
                            key={stage}
                            style={[styles.stageChip, active && styles.stageChipActive]}
                            onPress={() => handleEditFieldChange('leadStage', stage)}
                          >
                            <Text style={[styles.stageChipText, active && styles.stageChipTextActive]}>
                              {stage.replace('_', ' ')}
                            </Text>
                          </TouchableOpacity>
                        );
                      })}
                    </View>
                  </View>

                  <EditField
                    label="Notes"
                    value={editForm?.leadNotes || ''}
                    onChangeText={(value) => handleEditFieldChange('leadNotes', value)}
                    placeholder="Notes"
                    multiline
                  />
                </>
              ) : (
                <>
                  <EditField
                    label={taskWorkspace === 'growth-signal' ? 'Title' : 'Summary'}
                    value={editForm?.summary || ''}
                    onChangeText={(value) => handleEditFieldChange('summary', value)}
                    placeholder="Summary"
                  />
                  <EditField
                    label={taskWorkspace === 'growth-signal' ? 'Source' : 'Vendor'}
                    value={editForm?.vendor || ''}
                    onChangeText={(value) => handleEditFieldChange('vendor', value)}
                    placeholder={taskWorkspace === 'growth-signal' ? 'manual / reddit / linkedin' : 'Vendor'}
                    autoCapitalize={taskWorkspace === 'growth-signal' ? 'none' : 'sentences'}
                  />
                  {taskWorkspace !== 'growth-signal' ? (
                    <>
                      <EditField
                        label="Category"
                        value={editForm?.category || ''}
                        onChangeText={(value) => handleEditFieldChange('category', value)}
                        placeholder="Category"
                      />
                      <EditField
                        label="Date"
                        value={editForm?.date || ''}
                        onChangeText={(value) => handleEditFieldChange('date', value)}
                        placeholder="YYYY-MM-DD or ISO timestamp"
                        autoCapitalize="none"
                      />
                      {taskWorkspace !== 'engineering' ? (
                        <View style={styles.editRow}>
                          <View style={styles.editCol}>
                            <EditField
                              label="Amount"
                              value={editForm?.amount || ''}
                              onChangeText={(value) => handleEditFieldChange('amount', value)}
                              placeholder="0.00"
                              keyboardType="decimal-pad"
                            />
                          </View>
                          <View style={styles.editCol}>
                            <EditField
                              label="Currency"
                              value={editForm?.currency || ''}
                              onChangeText={(value) => handleEditFieldChange('currency', value.toUpperCase())}
                              placeholder="GBP"
                              autoCapitalize="characters"
                            />
                          </View>
                        </View>
                      ) : null}
                    </>
                  ) : null}
                  <EditField
                    label={taskWorkspace === 'growth-signal' ? 'Content' : 'Description'}
                    value={editForm?.description || ''}
                    onChangeText={(value) => handleEditFieldChange('description', value)}
                    placeholder="Description"
                    multiline
                  />
                </>
              )}
            </ScrollView>

            <View style={styles.editFooter}>
              <TouchableOpacity style={styles.editCancelBtn} onPress={closeEditDetails} disabled={editSaving}>
                <Text style={styles.editCancelText}>Cancel</Text>
              </TouchableOpacity>
              <TouchableOpacity
                style={[styles.editSaveBtn, editSaving && styles.editSaveBtnDisabled]}
                onPress={saveEditDetails}
                disabled={editSaving}
              >
                <Text style={styles.editSaveText}>{editSaving ? 'Saving...' : 'Save Changes'}</Text>
              </TouchableOpacity>
            </View>
          </Pressable>
        </Pressable>
      </Modal>

      <Modal visible={toolsOpen} transparent animationType="slide" onRequestClose={() => setToolsOpen(false)}>
        <Pressable style={styles.sheetBackdrop} onPress={() => setToolsOpen(false)}>
          <Pressable style={styles.sheet} onPress={() => undefined}>
            <View style={styles.sheetHeader}>
              <View>
                <Text style={styles.sheetTitle}>Tools</Text>
                <Text style={styles.sheetSubTitle}>Tap to add into your message</Text>
              </View>
              <TouchableOpacity style={styles.sheetClose} onPress={() => setToolsOpen(false)}>
                <Icon name="x" size={16} color={colors.foreground} />
              </TouchableOpacity>
            </View>

            <TextInput
              style={styles.sheetSearch}
              value={toolQuery}
              onChangeText={setToolQuery}
              placeholder="Search tools"
              placeholderTextColor={colors.mutedForeground}
            />

            <View style={styles.quickRow}>
              <QuickAttachButton icon="camera" label="Camera" disabled />
              <QuickAttachButton icon="image" label="Photos" />
              <QuickAttachButton icon="file-text" label="Files" />
            </View>

            <ScrollView contentContainerStyle={styles.toolList}>
              {toolItems.map((tool) => (
                <TouchableOpacity
                  key={tool.id}
                  style={styles.toolRow}
                  onPress={() => {
                    setAskText((prev) => {
                      if (!prev.trim()) return `${tool.handle} `;
                      return prev.endsWith(' ') ? `${prev}${tool.handle} ` : `${prev} ${tool.handle} `;
                    });
                    setToolsOpen(false);
                    setTimeout(() => askInputRef.current?.focus(), 60);
                  }}
                >
                  <View style={styles.toolIconWrap}>
                    <Icon name={tool.icon} size={16} color={colors.mutedForeground} />
                  </View>
                  <View style={styles.toolTextWrap}>
                    <View style={styles.toolTitleRow}>
                      <Text style={styles.toolName}>{tool.name}</Text>
                      <Text style={styles.toolHandle}>{tool.handle}</Text>
                    </View>
                    <Text style={styles.toolDesc}>{tool.desc}</Text>
                  </View>
                </TouchableOpacity>
              ))}
            </ScrollView>
          </Pressable>
        </Pressable>
      </Modal>
    </SafeAreaView>
  );
}

function QuickAttachButton({ icon, label, disabled }: { icon: IconName; label: string; disabled?: boolean }) {
  return (
    <TouchableOpacity style={[styles.quickBtn, disabled && styles.quickBtnDisabled]} disabled={disabled}>
      <Icon name={icon} size={14} color={disabled ? colors.mutedForeground : colors.foreground} />
      <Text style={[styles.quickBtnText, disabled && styles.quickBtnTextDisabled]}>{label}</Text>
    </TouchableOpacity>
  );
}

function EditField({
  label,
  value,
  onChangeText,
  placeholder,
  multiline = false,
  keyboardType = 'default',
  autoCapitalize = 'sentences',
}: {
  label: string;
  value: string;
  onChangeText: (value: string) => void;
  placeholder: string;
  multiline?: boolean;
  keyboardType?: 'default' | 'decimal-pad' | 'email-address';
  autoCapitalize?: 'none' | 'sentences' | 'words' | 'characters';
}) {
  return (
    <View style={styles.editField}>
      <Text style={styles.editFieldLabel}>{label}</Text>
      <TextInput
        value={value}
        onChangeText={onChangeText}
        placeholder={placeholder}
        placeholderTextColor={colors.mutedForeground}
        multiline={multiline}
        keyboardType={keyboardType}
        autoCapitalize={autoCapitalize}
        autoCorrect={false}
        textAlignVertical={multiline ? 'top' : 'center'}
        style={[styles.editInput, multiline && styles.editInputMultiline]}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  errorText: { ...typography.bodyStrong, color: colors.destructive },

  navBar: {
    minHeight: 58,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.xs,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  backBtn: {
    minWidth: 88,
    height: 36,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.xs,
  },
  backText: { ...typography.bodyStrong, color: colors.foreground, fontWeight: '600' },
  navCenter: { flex: 1, minWidth: 0, alignItems: 'center' },
  navTitle: { ...typography.h3, color: colors.foreground, fontWeight: '700', lineHeight: 30 },
  navSubtitle: { ...typography.caption, color: colors.mutedForeground, width: '100%', textAlign: 'center' },
  editBtn: {
    minWidth: 88,
    height: 36,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  editBtnDisabled: { opacity: 0.6 },
  editBtnText: { ...typography.caption, color: colors.foreground, fontWeight: '700' },

  editBackdrop: { flex: 1, backgroundColor: colors.overlaySoft, justifyContent: 'center', paddingHorizontal: spacing.md },
  editSheet: {
    maxHeight: '84%',
    borderRadius: radii.xl,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    overflow: 'hidden',
  },
  editHeader: {
    minHeight: 72,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    paddingHorizontal: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  editHeaderTextWrap: { flex: 1, minWidth: 0 },
  editTitle: { ...typography.h3, color: colors.foreground, fontWeight: '700' },
  editSubtitle: { ...typography.body, color: colors.mutedForeground, marginTop: 2 },
  editClose: {
    width: 38,
    height: 38,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    alignItems: 'center',
    justifyContent: 'center',
  },
  editBody: { maxHeight: 520 },
  editBodyContent: {
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.md,
    gap: spacing.sm,
  },
  editError: { ...typography.caption, color: colors.destructive, marginBottom: spacing.xs },
  editField: { gap: spacing.xs },
  editFieldLabel: { ...typography.caption, color: colors.foreground, fontWeight: '600' },
  editInput: {
    minHeight: 44,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    paddingHorizontal: spacing.sm,
    color: colors.foreground,
    ...typography.body,
  },
  editInputMultiline: {
    minHeight: 88,
    paddingTop: spacing.sm,
    paddingBottom: spacing.sm,
  },
  editRow: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: spacing.sm,
  },
  editCol: { flex: 1 },
  stageChips: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.xs,
  },
  stageChip: {
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    minHeight: 30,
    paddingHorizontal: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  stageChipActive: {
    borderColor: colors.primary,
    backgroundColor: colors.warningSoft,
  },
  stageChipText: { ...typography.caption, color: colors.mutedForeground, fontWeight: '700', textTransform: 'capitalize' },
  stageChipTextActive: { color: colors.foreground },
  editFooter: {
    borderTopWidth: 1,
    borderTopColor: colors.border,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'flex-end',
    gap: spacing.sm,
  },
  editCancelBtn: {
    minWidth: 88,
    height: 38,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
  },
  editCancelText: { ...typography.body, color: colors.mutedForeground, fontWeight: '600' },
  editSaveBtn: {
    minWidth: 132,
    height: 38,
    borderRadius: radii.sm,
    backgroundColor: colors.primary,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
  },
  editSaveBtnDisabled: { opacity: 0.7 },
  editSaveText: { ...typography.bodyStrong, color: colors.primaryForeground, fontWeight: '700' },

  scroll: { flex: 1 },
  scrollContent: {
    paddingHorizontal: spacing.md,
    paddingTop: spacing.md,
    gap: spacing.md,
  },

  taskTitle: { ...typography.h2, color: colors.foreground, lineHeight: 46 },
  taskMetaRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.md, marginTop: spacing.xs },
  statusChip: { borderRadius: radii.pill, paddingHorizontal: spacing.sm, minHeight: 34, alignItems: 'center', justifyContent: 'center' },
  statusChipText: { ...typography.bodyStrong, fontWeight: '600' },
  timeRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  timeText: { ...typography.body, color: colors.mutedForeground, fontSize: 15, lineHeight: 22 },

  amountCard: {
    borderRadius: radii.lg,
    backgroundColor: colors.secondary,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.md,
    minHeight: 108,
    justifyContent: 'space-between',
  },
  amountLabel: { ...typography.body, color: colors.mutedForeground, fontSize: 18, lineHeight: 26 },
  amountValue: { ...typography.h1, color: colors.foreground, fontSize: 52, lineHeight: 60, fontWeight: '700' },

  confCard: {
    borderRadius: radii.lg,
    backgroundColor: colors.successHighlight,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.md,
    gap: spacing.sm,
  },
  confHeader: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  confTitle: { ...typography.h3, color: colors.foreground, fontSize: 20, lineHeight: 28, fontWeight: '500' },
  confRight: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  confPercent: { ...typography.h1, fontSize: 50, lineHeight: 58, fontWeight: '700' },
  confTrack: {
    height: 12,
    borderRadius: radii.pill,
    overflow: 'hidden',
    backgroundColor: 'rgba(255,255,255,0.65)',
  },
  confFill: { height: '100%', borderRadius: radii.pill },

  authCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.md,
    gap: spacing.sm,
  },
  needsContextCard: {
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.warningBorder,
    backgroundColor: colors.warningSoft,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    gap: spacing.xs,
  },
  needsContextTitle: {
    ...typography.caption,
    color: colors.warning,
    fontWeight: '700',
    letterSpacing: 0.6,
  },
  needsContextBody: {
    ...typography.body,
    color: colors.warning,
    fontWeight: '500',
  },
  needsContextMeta: {
    ...typography.caption,
    color: colors.warning,
  },
  sectionLabel: {
    ...typography.caption,
    color: colors.mutedForeground,
    letterSpacing: 0.6,
    fontWeight: '700',
  },
  authStateRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, flexWrap: 'wrap' },
  authPill: {
    borderRadius: radii.pill,
    borderWidth: 1,
    paddingHorizontal: spacing.sm,
    minHeight: 30,
    alignItems: 'center',
    justifyContent: 'center',
  },
  authPillSuccess: { borderColor: colors.successBorder, backgroundColor: colors.successSoft },
  authPillWarning: { borderColor: colors.warningBorder, backgroundColor: colors.warningSoft },
  authPillNeutral: { borderColor: colors.border, backgroundColor: colors.secondary },
  authPillText: { ...typography.caption, fontWeight: '700', textTransform: 'capitalize' },
  authPillTextSuccess: { color: colors.success },
  authPillTextWarning: { color: colors.warning },
  authPillTextNeutral: { color: colors.mutedForeground },
  authMetaWrap: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, flexWrap: 'wrap' },
  authMetaInline: { ...typography.caption, color: colors.mutedForeground, fontSize: 12, lineHeight: 16 },
  takeoverWrap: { gap: spacing.xs },
  takeoverNotice: {
    ...typography.caption,
    color: colors.warning,
    borderRadius: radii.xs,
    borderWidth: 1,
    borderColor: colors.warningBorder,
    backgroundColor: colors.warningSoft,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
  },
  takeoverButtonRow: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  takeoverButton: {
    minHeight: 28,
    borderRadius: radii.xs,
    paddingHorizontal: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  takeoverButtonDisabled: { opacity: 0.6 },
  takeoverStartButton: {
    backgroundColor: colors.warningSoft,
    borderWidth: 1,
    borderColor: colors.warningBorder,
  },
  takeoverResumeButton: {
    backgroundColor: colors.successSoft,
    borderWidth: 1,
    borderColor: colors.successBorder,
  },
  takeoverButtonText: { ...typography.caption, fontWeight: '700' },
  takeoverStartButtonText: { color: colors.warning },
  takeoverResumeButtonText: { color: colors.success },
  takeoverFeedback: {
    ...typography.caption,
    borderRadius: radii.xs,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
    borderWidth: 1,
  },
  takeoverFeedbackInfo: { color: colors.mutedForeground, backgroundColor: colors.secondary, borderColor: colors.border },
  takeoverFeedbackError: { color: colors.reject, backgroundColor: colors.rejectSoft, borderColor: colors.rejectBorder },
  takeoverMetaWrap: { gap: 2 },
  takeoverMetaText: { ...typography.caption, color: colors.mutedForeground, fontSize: 11, lineHeight: 14 },
  takeoverProbeLink: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs, minWidth: 0 },
  takeoverProbeLinkText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 11,
    lineHeight: 14,
    textDecorationLine: 'underline',
    flex: 1,
  },

  dataCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    overflow: 'hidden',
  },
  dataRow: {
    minHeight: 58,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  dataRowLast: { borderBottomWidth: 0 },
  dataRowLeft: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, flex: 1, minWidth: 0 },
  dataRowLabel: { ...typography.body, color: colors.mutedForeground, fontSize: 17, lineHeight: 24, flexShrink: 1 },
  dataRowValue: { ...typography.bodyStrong, color: colors.foreground, fontSize: 17, lineHeight: 24, textAlign: 'right', maxWidth: '55%' },

  attachmentsCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.sm,
    gap: spacing.sm,
  },
  attachmentsLoadingRow: {
    minHeight: 44,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    paddingHorizontal: spacing.xs,
  },
  attachmentsLoadingText: { ...typography.caption, color: colors.mutedForeground },
  attachmentsWarningCard: {
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.warningBorder,
    backgroundColor: colors.warningSoft,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.sm,
  },
  attachmentsWarningText: { ...typography.caption, color: colors.warning },
  attachmentItem: {
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    overflow: 'hidden',
  },
  attachmentHeader: {
    minHeight: 44,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
  },
  attachmentMeta: {
    flex: 1,
    minWidth: 0,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  attachmentTextWrap: { flex: 1, minWidth: 0 },
  attachmentName: {
    ...typography.caption,
    color: colors.foreground,
    fontWeight: '700',
    fontSize: 12,
    lineHeight: 16,
  },
  attachmentType: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 11,
    lineHeight: 14,
  },
  attachmentOpenBtn: {
    minHeight: 28,
    borderRadius: radii.xs,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  attachmentOpenBtnText: { ...typography.caption, color: colors.foreground, fontWeight: '700' },
  attachmentImage: {
    width: '100%',
    height: 220,
    borderTopWidth: 1,
    borderTopColor: colors.border,
    backgroundColor: colors.card,
  },

  executionSection: { gap: spacing.xs },
  executionHeader: {
    minHeight: 28,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  executionHeaderLeft: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  executionWorkerBadge: {
    borderRadius: radii.xs,
    backgroundColor: '#e0e7ff',
    paddingHorizontal: spacing.xs,
    minHeight: 18,
    alignItems: 'center',
    justifyContent: 'center',
  },
  executionWorkerBadgeText: { ...typography.caption, color: '#4338ca', fontWeight: '700', fontSize: 11, lineHeight: 14 },
  executionSourceText: {
    ...typography.caption,
    color: colors.mutedForeground,
    marginTop: -2,
    marginBottom: spacing.xs,
  },
  executionLoadingRow: {
    minHeight: 52,
    alignItems: 'center',
    justifyContent: 'center',
  },
  executionRowsWrap: {
    gap: spacing.xs,
  },
  executionWorkerSectionCard: {
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.cardSoft,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.sm,
    gap: spacing.xs,
  },
  executionWorkerSectionHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  executionWorkerSectionTitle: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '700',
    letterSpacing: 0.6,
  },
  executionWorkerSectionSource: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 10,
    lineHeight: 14,
    flex: 1,
    textAlign: 'right',
  },
  executionFallbackCard: {
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.warningBorder,
    backgroundColor: colors.warningSoft,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.sm,
  },
  executionFallbackText: {
    ...typography.caption,
    color: colors.warning,
  },
  executionVideoCard: {
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.cardSoft,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.sm,
    gap: spacing.xs,
  },
  executionVideoHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  executionVideoTitle: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '700',
    letterSpacing: 0.6,
  },
  executionVideoMeta: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 11,
    lineHeight: 14,
  },
  executionVideoList: {
    gap: spacing.xs,
  },
  executionVideoRow: {
    minHeight: 42,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  executionVideoRowBody: {
    flex: 1,
    minWidth: 0,
    gap: 2,
  },
  executionVideoRowTitle: {
    ...typography.caption,
    color: colors.foreground,
    fontWeight: '700',
    fontSize: 12,
    lineHeight: 16,
  },
  executionVideoRowMeta: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 11,
    lineHeight: 14,
  },
  executionWaitingCard: {
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: '#bfdbfe',
    backgroundColor: '#eff6ff',
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.sm,
  },
  executionWaitingText: { ...typography.caption, color: '#1d4ed8' },
  executionRow: {
    borderRadius: radii.sm,
    borderWidth: 1,
    minHeight: 52,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  executionRowNeutral: {
    borderColor: colors.border,
    backgroundColor: colors.secondary,
  },
  executionRowStart: {
    borderColor: '#bfdbfe',
    backgroundColor: '#eff6ff',
  },
  executionRowError: {
    borderColor: '#fecaca',
    backgroundColor: '#fef2f2',
  },
  executionStepCircle: {
    width: 22,
    height: 22,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
    flexShrink: 0,
  },
  executionStepCircleText: { ...typography.caption, color: colors.foreground, fontSize: 10, lineHeight: 12, fontWeight: '600' },
  executionStepBody: { flex: 1, minWidth: 0, gap: 2 },
  executionStepLabel: { ...typography.caption, color: colors.foreground, fontWeight: '700', fontSize: 13, lineHeight: 16 },
  executionStepSummary: { ...typography.caption, color: colors.mutedForeground, fontSize: 11, lineHeight: 14 },
  executionStepTime: { ...typography.caption, color: colors.mutedForeground, fontSize: 10, lineHeight: 14, flexShrink: 0 },
  executionEmptyCard: {
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.sm,
  },
  executionEmptyText: { ...typography.caption, color: colors.mutedForeground },

  bottomDock: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: 'transparent',
  },
  askDock: {
    borderTopWidth: 1,
    borderTopColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
  },
  askInputShell: {
    borderRadius: 22,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    minHeight: 58,
    paddingHorizontal: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  askPlus: {
    width: 40,
    height: 40,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
  },
  askInput: {
    flex: 1,
    color: colors.foreground,
    ...typography.bodyStrong,
    fontSize: 17,
    lineHeight: 24,
    paddingVertical: 0,
  },
  askButton: {
    minWidth: 58,
    height: 40,
    borderRadius: radii.lg,
    backgroundColor: colors.foreground,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
  },
  askButtonDisabled: {
    backgroundColor: '#dbe1ea',
  },
  askButtonText: { ...typography.bodyStrong, color: colors.primaryForeground, fontWeight: '700' },
  askButtonTextDisabled: { color: colors.mutedForeground },

  sheetBackdrop: { flex: 1, backgroundColor: colors.overlaySoft, justifyContent: 'flex-end' },
  sheet: {
    maxHeight: '72%',
    borderTopLeftRadius: radii.xl,
    borderTopRightRadius: radii.xl,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    overflow: 'hidden',
  },
  sheetHeader: {
    minHeight: 74,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    paddingHorizontal: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  sheetTitle: { ...typography.h3, color: colors.foreground, fontWeight: '700' },
  sheetSubTitle: { ...typography.body, color: colors.mutedForeground, marginTop: 2 },
  sheetClose: {
    width: 40,
    height: 40,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    alignItems: 'center',
    justifyContent: 'center',
  },
  sheetSearch: {
    margin: spacing.md,
    height: 44,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    paddingHorizontal: spacing.md,
    color: colors.foreground,
    ...typography.body,
  },
  quickRow: {
    flexDirection: 'row',
    gap: spacing.sm,
    paddingHorizontal: spacing.md,
    paddingBottom: spacing.sm,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
  },
  quickBtn: {
    flex: 1,
    minHeight: 40,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.xs,
  },
  quickBtnDisabled: { opacity: 0.6 },
  quickBtnText: { ...typography.caption, color: colors.foreground, fontWeight: '600' },
  quickBtnTextDisabled: { color: colors.mutedForeground },

  toolList: { paddingVertical: spacing.xs },
  toolRow: {
    minHeight: 64,
    paddingHorizontal: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  toolIconWrap: {
    width: 38,
    height: 38,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    alignItems: 'center',
    justifyContent: 'center',
  },
  toolTextWrap: { flex: 1 },
  toolTitleRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  toolName: { ...typography.bodyStrong, color: colors.foreground },
  toolHandle: { ...typography.caption, color: colors.mutedForeground },
  toolDesc: { ...typography.caption, color: colors.mutedForeground, marginTop: 2 },
});
