import React from 'react';
import { Banknote, FileText, Receipt, RefreshCw, Radar, UserRound, Wrench } from 'lucide-react';

export type TaskType =
  | 'invoice'
  | 'expense'
  | 'reconciliation'
  | 'bank_transaction'
  | 'bookkeeping'
  | 'growth_signal'
  | 'growth_lead'
  | 'growth_task'
  | 'engineering_linear_issue'
  | 'developer_task';

export type ConfidenceColor = { bg: string; text: string; border: string };

export type PriorityLevel = 'urgent' | 'high' | 'medium' | 'low' | 'none';

export type TaskPriority = {
  level: PriorityLevel;
  label: string;
  score?: number | null;
  source?: string;
};

export type GrowthRecommendedAction = 'respond' | 'qualify' | 'monitor' | 'ignore';

export type GrowthInsightSummary = {
  intentScore: number | null;
  recommendedAction: GrowthRecommendedAction | null;
  painPointsCount: number;
  playbookUsed: boolean;
};

export function getConfidenceColor(score: number | null): ConfidenceColor {
  if (score === null) return { bg: 'bg-gray-100', text: 'text-gray-500', border: 'border-gray-300' };
  if (score >= 90) return { bg: 'bg-green-100', text: 'text-green-700', border: 'border-green-300' };
  if (score >= 70) return { bg: 'bg-yellow-100', text: 'text-yellow-700', border: 'border-yellow-300' };
  if (score >= 50) return { bg: 'bg-orange-100', text: 'text-orange-700', border: 'border-orange-300' };
  return { bg: 'bg-red-100', text: 'text-red-700', border: 'border-red-300' };
}

export function getTypeIcon(type: TaskType, className: string = 'w-5 h-5') {
  switch (type) {
    case 'invoice':
      return <FileText className={className} />;
    case 'expense':
      return <Receipt className={className} />;
    case 'reconciliation':
      return <RefreshCw className={className} />;
    case 'bank_transaction':
      return <Banknote className={className} />;
    case 'growth_signal':
      return <Radar className={className} />;
    case 'growth_lead':
      return <UserRound className={className} />;
    case 'growth_task':
      return <RefreshCw className={className} />;
    case 'engineering_linear_issue':
    case 'developer_task':
      return <Wrench className={className} />;
    default:
      return <FileText className={className} />;
  }
}

export function getTypeColor(type: TaskType): string {
  switch (type) {
    case 'invoice':
      return 'bg-blue-100 text-blue-700';
    case 'expense':
      return 'bg-purple-100 text-purple-700';
    case 'reconciliation':
      return 'bg-orange-100 text-orange-700';
    case 'bank_transaction':
      return 'bg-emerald-100 text-emerald-700';
    case 'growth_signal':
      return 'bg-blue-100 text-blue-700';
    case 'growth_lead':
      return 'bg-cyan-100 text-cyan-700';
    case 'growth_task':
      return 'bg-indigo-100 text-indigo-700';
    case 'engineering_linear_issue':
    case 'developer_task':
      return 'bg-slate-100 text-slate-700';
    default:
      return 'bg-gray-100 text-gray-700';
  }
}

export function formatCurrency(amount: number, currency: string = 'GBP'): string {
  const symbols: Record<string, string> = { GBP: '£', USD: '$', EUR: '€' };
  return `${symbols[currency] || currency} ${amount.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function clampPercent(value: unknown): number | null {
  if (typeof value !== 'number' || !Number.isFinite(value)) return null;
  const v = Math.round(value);
  if (v < 0) return 0;
  if (v > 100) return 100;
  return v;
}

function normalizePriorityLevel(level: unknown): PriorityLevel | null {
  const raw = String(level || '').trim().toLowerCase();
  if (!raw) return null;
  if (raw === 'urgent' || raw === 'high' || raw === 'medium' || raw === 'low' || raw === 'none') return raw;
  if (raw === 'normal') return 'medium';
  return null;
}

function fromLinearPriority(value: unknown): TaskPriority | null {
  if (typeof value !== 'number' || !Number.isFinite(value)) return null;
  const p = Math.round(value);
  const mapping: Record<number, TaskPriority> = {
    1: { level: 'urgent', label: 'Urgent', source: 'Linear' },
    2: { level: 'high', label: 'High', source: 'Linear' },
    3: { level: 'medium', label: 'Normal', source: 'Linear' },
    4: { level: 'low', label: 'Low', source: 'Linear' },
    0: { level: 'none', label: 'None', source: 'Linear' },
  };
  return mapping[p] || null;
}

function fromScore(score: number | null, source: string): TaskPriority | null {
  if (score === null) return null;
  if (score >= 80) return { level: 'urgent', label: 'Urgent', score, source };
  if (score >= 60) return { level: 'high', label: 'High', score, source };
  if (score >= 40) return { level: 'medium', label: 'Medium', score, source };
  return { level: 'low', label: 'Low', score, source };
}

function fromTags(tags: unknown): TaskPriority | null {
  if (!Array.isArray(tags)) return null;
  for (const t of tags) {
    const tag = String(t || '').trim().toLowerCase();
    const m = tag.match(/^priority[:_](urgent|high|medium|low|none)$/i);
    if (m) {
      const level = normalizePriorityLevel(m[1]);
      if (level) return { level, label: level === 'none' ? 'None' : level[0].toUpperCase() + level.slice(1), source: 'Tag' };
    }
    if (tag === 'high_value') return { level: 'high', label: 'High', source: 'Tag' };
  }
  return null;
}

export function priorityPillClasses(level: PriorityLevel): string {
  switch (level) {
    case 'urgent':
      return 'bg-red-50 text-red-700 border-red-200';
    case 'high':
      return 'bg-orange-50 text-orange-700 border-orange-200';
    case 'medium':
      return 'bg-amber-50 text-amber-800 border-amber-200';
    case 'low':
      return 'bg-emerald-50 text-emerald-700 border-emerald-200';
    case 'none':
    default:
      return 'bg-secondary/40 text-muted-foreground border-border';
  }
}

export function growthActionPillClasses(action: GrowthRecommendedAction): { bg: string; text: string } {
  switch (action) {
    case 'respond':
      return { bg: 'bg-green-100', text: 'text-green-700' };
    case 'qualify':
      return { bg: 'bg-blue-100', text: 'text-blue-700' };
    case 'monitor':
      return { bg: 'bg-yellow-100', text: 'text-yellow-700' };
    case 'ignore':
    default:
      return { bg: 'bg-gray-100', text: 'text-gray-700' };
  }
}

function normalizeGrowthAction(value: unknown): GrowthRecommendedAction | null {
  const raw = String(value || '').trim().toLowerCase();
  if (raw === 'respond' || raw === 'qualify' || raw === 'monitor' || raw === 'ignore') return raw;
  return null;
}

export function deriveGrowthInsightSummary(extractedData?: Record<string, any>): GrowthInsightSummary | null {
  const extracted = extractedData || {};
  const insight = (typeof extracted.insight === 'object' && extracted.insight) ? extracted.insight : null;
  const src = (insight && typeof insight === 'object') ? (insight as Record<string, any>) : extracted;

  const intentRaw = src.intent_score ?? src.intentScore;
  const intentScore = clampPercent(intentRaw);
  const recommendedAction = normalizeGrowthAction(src.recommended_action ?? src.recommendedAction);
  const painPoints = src.pain_points ?? src.painPoints;
  const painPointsCount = Array.isArray(painPoints) ? painPoints.length : (typeof src.pain_points_count === 'number' ? src.pain_points_count : 0);
  const playbookUsed = Boolean(src.playbook_used ?? src.playbookUsed);

  if (intentScore === null && !recommendedAction && painPointsCount === 0 && !playbookUsed) return null;
  return {
    intentScore,
    recommendedAction,
    painPointsCount,
    playbookUsed,
  };
}

export function deriveTaskPriority(params: {
  type: TaskType;
  extractedData?: Record<string, any>;
  tags?: string[];
  amount?: number;
  confidence?: number | null | undefined;
}): TaskPriority {
  const extracted = params.extractedData || {};

  // 1) Engineering Linear priority
  const linear = (typeof extracted.linear === 'object' && extracted.linear ? extracted.linear : null) as Record<string, any> | null;
  const linearPriority = fromLinearPriority(linear?.priority);
  if (linearPriority) return linearPriority;

  // 2) Explicit priority fields (common in Growth + misc)
  const explicitLevel = normalizePriorityLevel(extracted.priority ?? extracted.action_priority ?? extracted.priority_level);
  if (explicitLevel) {
    return {
      level: explicitLevel,
      label: explicitLevel === 'none' ? 'None' : explicitLevel[0].toUpperCase() + explicitLevel.slice(1),
      source: 'Task',
    };
  }

  // 3) Growth: map urgency / ICP / relevance scores to priority buckets
  if (params.type === 'growth_signal' || params.type === 'growth_lead' || params.type === 'growth_task') {
    const entityType = String(extracted.growth_entity_type || '').trim().toLowerCase();

    if (params.type === 'growth_signal' || entityType === 'signal') {
      const score = clampPercent(extracted.urgency_score ?? extracted.score ?? extracted.relevance_score);
      const from = fromScore(score, score !== null && extracted.urgency_score != null ? 'Urgency' : 'Score');
      if (from) return from;
    }

    if (params.type === 'growth_lead' || entityType === 'lead') {
      const score = clampPercent(extracted.icp_score ?? extracted.relevance_score ?? extracted.score);
      const from = fromScore(score, score !== null && extracted.icp_score != null ? 'ICP' : 'Score');
      if (from) return from;
    }

    const score = clampPercent(extracted.priority_score ?? extracted.score ?? extracted.relevance_score);
    const from = fromScore(score, 'Score');
    if (from) return from;
  }

  // 4) Tags
  const tagPriority = fromTags(params.tags);
  if (tagPriority) return tagPriority;

  // 5) Finance-ish heuristic: amount implies urgency/value
  if (typeof params.amount === 'number' && Number.isFinite(params.amount)) {
    if (params.amount >= 1000) return { level: 'high', label: 'High', source: 'Amount' };
    if (params.amount >= 200) return { level: 'medium', label: 'Medium', source: 'Amount' };
    return { level: 'low', label: 'Low', source: 'Amount' };
  }

  // 6) Review heuristic: low confidence should bubble up
  if (typeof params.confidence === 'number' && Number.isFinite(params.confidence)) {
    if (params.confidence < 50) return { level: 'high', label: 'High', source: 'Confidence' };
    if (params.confidence < 70) return { level: 'medium', label: 'Medium', source: 'Confidence' };
    return { level: 'low', label: 'Low', source: 'Confidence' };
  }

  return { level: 'medium', label: 'Medium' };
}
