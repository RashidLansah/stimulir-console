import type { Task } from '@/components/tasks/TaskCard';
import { deriveTaskPriority } from '@/components/tasks/task-card-utils';

const CONTEXT_PACK_PREFIX = 'stimulir_context_pack_';
const CONTEXT_PACK_FALLBACK_PREFIX = 'stimulir_context_pack_fallback_';
const CONTEXT_PACK_TTL_MS = 24 * 60 * 60 * 1000;

interface ContextPackEnvelope {
  created_at: string;
  pack: ContextPack;
}

export type ThreadTypeTag = 'task_thread' | 'month_workspace';

export interface ContextTaskAttachment {
  id: string;
  summary: string;
  status: Task['status'];
  type: Task['type'];
  createdAt?: string;
  extractedData?: Record<string, any>;
  sourceStatus?: Task['sourceStatus'];
  executionMode?: Task['executionMode'];
  sourceTaskId?: string;
  leaseExpiresAt?: string | null;
  leasedBy?: string | null;
  vendor?: string | null;
  company_name?: string | null;
  company_domain?: string | null;
  description?: string | null;
  reference?: string | null;
  amount?: number;
  currency?: string;
  confidence?: number | null;
  tags?: string[];
  priority_level?: 'urgent' | 'high' | 'medium' | 'low' | 'none';
  priority_label?: string;
  priority_score?: number | null;
  priority_source?: string;
  growth_intent_score?: number | null;
  growth_recommended_action?: 'respond' | 'qualify' | 'monitor' | 'ignore' | null;
  growth_pain_points_count?: number | null;
  growth_playbook_used?: boolean;
}

export interface ContextPack {
  domain: 'finance_ops' | 'engineering_ops' | 'growth_ops' | 'legal_ops';
  threadType: ThreadTypeTag;
  operationType: 'month_end_close' | 'reporting' | 'forecasting' | 'board_updates' | string;
  mode: 'swipe' | 'list' | 'kanban';
  monthKey: string;
  taskId?: string;
  taskCount: number;
  tasks: ContextTaskAttachment[];
  seed?: string;
}

export function buildContextPack(params: {
  mode: 'swipe' | 'list' | 'kanban';
  monthKey: string;
  taskId?: string;
  tasks: Task[];
  seed?: string;
  domain?: 'finance_ops' | 'engineering_ops' | 'growth_ops' | 'legal_ops';
}): ContextPack {
  const pickString = (value: unknown): string | null => {
    if (typeof value !== 'string') return null;
    const trimmed = value.trim();
    return trimmed ? trimmed : null;
  };

  const tasks = params.tasks.map((task) => ({
    ...(function () {
      const p = deriveTaskPriority({
        type: task.type,
        extractedData: task.extractedData,
        tags: task.tags,
        amount: task.amount,
        confidence: typeof task.confidence === 'number' ? task.confidence : null,
      });
      const extracted = task.extractedData || {};
      const insight = (typeof extracted.insight === 'object' && extracted.insight) ? extracted.insight : null;
      const src = (insight && typeof insight === 'object') ? (insight as any) : extracted;
      const painPoints = src.pain_points;
      const painPointsCount = Array.isArray(painPoints) ? painPoints.length : (typeof src.pain_points_count === 'number' ? src.pain_points_count : null);
      return {
        priority_level: p.level,
        priority_label: p.label,
        priority_score: p.score ?? null,
        priority_source: p.source,
        growth_intent_score: typeof src.intent_score === 'number' ? src.intent_score : null,
        growth_recommended_action: typeof src.recommended_action === 'string' ? src.recommended_action : null,
        growth_pain_points_count: painPointsCount,
        growth_playbook_used: typeof src.playbook_used === 'boolean' ? src.playbook_used : undefined,
      };
    })(),
    ...(function () {
      const extracted = (task.extractedData || {}) as Record<string, any>;
      const vendor =
        pickString(extracted.vendor) ||
        pickString(extracted.vendor_name) ||
        pickString(extracted.contact_name) ||
        pickString(extracted.payee);
      const companyName =
        pickString(extracted.company_name) ||
        pickString(extracted.companyName) ||
        vendor;
      const companyDomain =
        pickString(extracted.company_domain) ||
        pickString(extracted.companyDomain) ||
        pickString(extracted.domain) ||
        pickString(extracted.vendor_domain) ||
        pickString(extracted.website);
      return {
        vendor,
        company_name: companyName,
        company_domain: companyDomain,
        description: pickString(extracted.description),
        reference:
          pickString(extracted.reference) ||
          pickString(extracted.invoice_number) ||
          pickString(extracted.invoiceNumber),
      };
    })(),
    id: task.id,
    summary: task.summary,
    status: task.status,
    type: task.type,
    createdAt: task.createdAt,
    extractedData: task.extractedData ? { ...task.extractedData } : undefined,
    sourceStatus: task.sourceStatus,
    executionMode: task.executionMode,
    sourceTaskId: task.sourceTaskId,
    leaseExpiresAt: task.leaseExpiresAt,
    leasedBy: task.leasedBy,
    amount: task.amount,
    currency: task.currency,
    confidence: task.confidence,
    tags: task.tags,
  }));

  const threadType: ThreadTypeTag = params.mode === 'swipe' && params.taskId
    ? 'task_thread'
    : 'month_workspace';

  const operationType =
    params.domain === 'engineering_ops'
      ? (params.mode === 'kanban' ? 'engineering_delivery' : 'engineering_review')
      : params.domain === 'growth_ops'
      ? (params.mode === 'kanban' ? 'growth_ops' : 'growth_ops')
      : (params.mode === 'kanban' ? 'month_end_close' : 'reporting');

  return {
    domain: params.domain || 'finance_ops',
    threadType,
    operationType,
    mode: params.mode,
    monthKey: params.monthKey,
    taskId: params.taskId,
    taskCount: tasks.length > 0 ? tasks.length : (params.taskId ? 1 : 0),
    tasks,
    seed: params.seed,
  };
}

export function saveContextPack(pack: ContextPack): string {
  const id = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  const payload = JSON.stringify(pack);
  const envelope: ContextPackEnvelope = {
    created_at: new Date().toISOString(),
    pack,
  };

  try {
    sessionStorage.setItem(`${CONTEXT_PACK_PREFIX}${id}`, payload);
  } catch {
    // ignore
  }

  try {
    localStorage.setItem(`${CONTEXT_PACK_FALLBACK_PREFIX}${id}`, JSON.stringify(envelope));
  } catch {
    // ignore
  }

  return id;
}

export function readContextPack(ref: string): ContextPack | null {
  const sessionKey = `${CONTEXT_PACK_PREFIX}${ref}`;
  const fallbackKey = `${CONTEXT_PACK_FALLBACK_PREFIX}${ref}`;

  const fromSession = (() => {
    try {
      const raw = sessionStorage.getItem(sessionKey);
      if (!raw) return null;
      return JSON.parse(raw) as ContextPack;
    } catch {
      return null;
    }
  })();
  if (fromSession) return fromSession;

  try {
    const rawFallback = localStorage.getItem(fallbackKey);
    if (!rawFallback) return null;
    const parsed = JSON.parse(rawFallback) as ContextPackEnvelope | ContextPack;
    const envelope = (parsed as ContextPackEnvelope).pack
      ? (parsed as ContextPackEnvelope)
      : null;

    if (envelope) {
      const ts = Date.parse(String(envelope.created_at || ''));
      if (!Number.isFinite(ts) || Date.now() - ts > CONTEXT_PACK_TTL_MS) {
        localStorage.removeItem(fallbackKey);
        return null;
      }
      return envelope.pack;
    }

    return parsed as ContextPack;
  } catch {
    return null;
  }
}
