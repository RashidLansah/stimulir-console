import type { Task } from '@/components/tasks/TaskCard';
import type { DemandSignal, GrowthLead } from '@/lib/types/growth';
import {
  getDemandSignalConfidenceProfile,
  normalizePercentScore,
  resolveSignalTimestamp,
} from '@/lib/growth/signal-metrics';

export type GrowthPipelineLane =
  | 'signals'
  | 'qualified'
  | 'contacted'
  | 'engaged'
  | 'demo'
  | 'converted'
  | 'lost';

export interface GrowthBoardCardVM {
  id: string;
  entityType: 'signal' | 'lead' | 'experiment' | 'monitor_event';
  entityId: string;
  title: string;
  subtitle?: string;
  stage: GrowthPipelineLane;
  confidence?: number;
  confidenceSource?: string;
  confidenceComponents?: Record<string, number>;
  value?: number;
  tags: string[];
  createdAt?: string;
  raw: DemandSignal | GrowthLead | Record<string, any>;
}

export const growthLaneOrder: GrowthPipelineLane[] = [
  'signals',
  'qualified',
  'contacted',
  'engaged',
  'demo',
  'converted',
  'lost',
];

export function normalizeLeadStageToGrowthLane(raw: unknown): GrowthPipelineLane {
  const stage = String(raw || '')
    .trim()
    .toLowerCase();
  if (!stage) return 'qualified';
  if (['signal', 'signals', 'discovery', 'new'].includes(stage)) return 'signals';
  if (stage === 'qualified') return 'qualified';
  if (stage === 'contacted') return 'contacted';
  if (stage === 'engaged') return 'engaged';
  if (['demo', 'proposal', 'negotiation'].includes(stage)) return 'demo';
  if (['converted', 'closed_won', 'won', 'approved', 'completed'].includes(stage)) return 'converted';
  if (['lost', 'closed_lost', 'failed', 'rejected', 'cancelled', 'canceled'].includes(stage)) return 'lost';
  return 'qualified';
}

export function mapSignalToGrowthBoardCard(signal: DemandSignal): GrowthBoardCardVM {
  const confidenceProfile = getDemandSignalConfidenceProfile(signal);
  const createdAt = resolveSignalTimestamp(signal);
  return {
    id: `growth-signal:${signal.id}`,
    entityType: 'signal',
    entityId: signal.id,
    title: signal.title || signal.content || 'Signal',
    subtitle: signal.author || signal.source || 'Demand signal',
    stage: 'signals',
    confidence: confidenceProfile.score ?? undefined,
    confidenceSource: confidenceProfile.source,
    confidenceComponents: confidenceProfile.components,
    tags: ['growth_ops', 'growth_stage:signals'],
    createdAt,
    raw: signal,
  };
}

export function mapLeadToGrowthBoardCard(lead: GrowthLead): GrowthBoardCardVM {
  const stage = normalizeLeadStageToGrowthLane(lead.stage);
  const normalizedIcpScore = normalizePercentScore(lead.icp_score);
  return {
    id: `growth-lead:${lead.id}`,
    entityType: 'lead',
    entityId: lead.id,
    title: lead.company_name ? `${lead.name} · ${lead.company_name}` : lead.name || 'Lead',
    subtitle: lead.title || lead.email || undefined,
    stage,
    confidence: normalizedIcpScore ?? undefined,
    confidenceSource: normalizedIcpScore !== null ? 'icp_score' : undefined,
    value: lead.deal_value,
    tags: ['growth_ops', `growth_stage:${stage}`],
    createdAt: lead.created_at,
    raw: lead,
  };
}

export function buildGrowthBoardCards(signals: DemandSignal[], leads: GrowthLead[]): GrowthBoardCardVM[] {
  const signalCards = (signals || [])
    .filter((signal) => !signal.dismissed && !signal.lead_id)
    .map(mapSignalToGrowthBoardCard);
  const leadCards = (leads || []).map(mapLeadToGrowthBoardCard);
  return [...signalCards, ...leadCards].sort((a, b) => {
    const aTime = new Date(a.createdAt || 0).getTime();
    const bTime = new Date(b.createdAt || 0).getTime();
    return bTime - aTime;
  });
}

export function computeGrowthPipelineCounts(cards: GrowthBoardCardVM[]): Record<GrowthPipelineLane, number> {
  const counts = growthLaneOrder.reduce(
    (acc, lane) => ({ ...acc, [lane]: 0 }),
    {} as Record<GrowthPipelineLane, number>,
  );
  for (const card of cards) {
    counts[card.stage] += 1;
  }
  return counts;
}

export function mapGrowthBoardCardToTask(card: GrowthBoardCardVM): Task {
  const confidence = typeof card.confidence === 'number' && Number.isFinite(card.confidence)
    ? card.confidence
    : null;
  const rawSignal = card.entityType === 'signal' ? (card.raw as DemandSignal) : null;
  const rawLead = card.entityType === 'lead' ? (card.raw as GrowthLead) : null;
  const extractedVendor = rawSignal
    ? (rawSignal.source ? String(rawSignal.source).toUpperCase() : 'Demand Radar')
    : rawLead?.company_name || 'Lead Pipeline';
  const extractedCategory = rawSignal
    ? `Signal/${card.stage}`
    : `Lead/${card.stage}`;
  const extractedDate = card.createdAt || rawLead?.updated_at || rawLead?.created_at || rawSignal?.created_at || null;
  const extractedDescription = rawSignal
    ? rawSignal.content || rawSignal.title || 'Demand signal captured from radar'
    : rawLead
    ? [rawLead.title, rawLead.email, rawLead.notes].filter(Boolean).join(' · ') || 'Growth lead record'
    : card.subtitle || 'Growth workflow record';

  const safeCreatedAt =
    card.createdAt ||
    (typeof extractedDate === 'string' ? extractedDate : undefined) ||
    new Date().toISOString();

  const originalPostUrl = rawSignal?.source_url || null;
  const commentsCount = rawSignal?.num_comments ?? (Array.isArray(rawSignal?.comments) ? rawSignal.comments.length : null);
  const reactionsCount =
    rawSignal?.engagement?.likes ??
    rawSignal?.score ??
    null;
  const impressionsCount =
    (rawSignal as any)?.engagement?.impressions ??
    (rawSignal as any)?.impressions ??
    (rawSignal as any)?.views ??
    null;

  return {
    id: card.id,
    type: card.entityType === 'signal' ? 'growth_signal' : card.entityType === 'lead' ? 'growth_lead' : 'growth_task',
    summary: card.title,
    amount: card.value,
    confidence,
    status: 'pending',
    createdAt: safeCreatedAt,
    extractedData: {
      domain: 'growth_ops',
      growth_entity_type: card.entityType,
      growth_entity_id: card.entityId,
      growth_stage: card.stage,
      confidence_source: card.confidenceSource || null,
      confidence_components: card.confidenceComponents || null,
      vendor: extractedVendor,
      category: extractedCategory,
      date: extractedDate,
      description: extractedDescription,
      original_post_url: originalPostUrl,
      post_content: rawSignal?.content || rawSignal?.title || null,
      post_comments: rawSignal?.comments || null,
      comments_count: commentsCount,
      reactions: reactionsCount,
      impressions: impressionsCount,
      source: rawSignal?.source || null,
      source_id: rawSignal?.source_id || null,
      author: rawSignal?.author || null,
      posted_ago: rawSignal?.posted_ago || null,
      raw: card.raw,
    },
    tags: card.tags,
  };
}
