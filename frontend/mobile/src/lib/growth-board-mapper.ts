import type { GrowthLead, GrowthSignal, Task } from '../types/api';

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
  entityType: 'signal' | 'lead';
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
  raw: GrowthSignal | GrowthLead;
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

function asObject(value: unknown): Record<string, unknown> | null {
  if (!value || typeof value !== 'object') return null;
  return value as Record<string, unknown>;
}

function asId(value: unknown): string | null {
  if (typeof value !== 'string') return null;
  const trimmed = value.trim();
  return trimmed.length > 0 ? trimmed : null;
}

function resolveGrowthBusinessProfileId(signal: GrowthSignal | null, lead: GrowthLead | null): string | null {
  const signalFetched = asObject(signal?.fetched_data);
  const leadEnrichment = asObject(lead?.enrichment_data);

  const candidates: unknown[] = [
    signal?.business_profile_id,
    signalFetched?.business_profile_id,
    lead?.business_profile_id,
    leadEnrichment?.business_profile_id,
  ];

  for (const candidate of candidates) {
    const id = asId(candidate);
    if (id) return id;
  }

  return null;
}

function normalizePercentScore(raw: unknown): number | null {
  if (typeof raw !== 'number' || !Number.isFinite(raw)) return null;
  if (raw <= 1 && raw >= 0) return Math.round(raw * 100);
  return Math.max(0, Math.min(100, Math.round(raw)));
}

function parseRelativePostedAgo(postedAgo: string): string | null {
  const normalized = postedAgo.trim().toLowerCase();
  const match = normalized.match(/^(\d+)\s*([mhdw])(?:in)?\s*ago$/);
  if (!match) return null;
  const amount = Number.parseInt(match[1], 10);
  const unit = match[2];
  if (!Number.isFinite(amount)) return null;

  const date = new Date();
  if (unit === 'm') date.setMinutes(date.getMinutes() - amount);
  if (unit === 'h') date.setHours(date.getHours() - amount);
  if (unit === 'd') date.setDate(date.getDate() - amount);
  if (unit === 'w') date.setDate(date.getDate() - amount * 7);
  return date.toISOString();
}

function resolveSignalTimestamp(signal: GrowthSignal): string | undefined {
  const candidates = [signal.captured_at, signal.created_at];
  for (const candidate of candidates) {
    if (!candidate) continue;
    const timestamp = new Date(candidate).getTime();
    if (!Number.isNaN(timestamp)) return new Date(timestamp).toISOString();
  }
  if (signal.posted_ago) {
    return parseRelativePostedAgo(signal.posted_ago) || undefined;
  }
  return undefined;
}

function getSignalConfidence(signal: GrowthSignal): {
  score: number | null;
  source: string;
  components: Record<string, number>;
} {
  const candidates: Array<[string, unknown]> = [
    ['confidence_score', signal.confidence_score],
    ['urgency_score', signal.urgency_score],
    ['icp_match_score', signal.icp_match_score],
    ['relevance_score', signal.relevance_score],
    ['fit_score', signal.fit_score],
    ['score', signal.score],
  ];

  for (const [source, raw] of candidates) {
    const v = normalizePercentScore(raw);
    if (v !== null) {
      return {
        score: v,
        source,
        components: { [source]: v },
      };
    }
  }

  return {
    score: null,
    source: 'none',
    components: {},
  };
}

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

export function mapSignalToGrowthBoardCard(signal: GrowthSignal): GrowthBoardCardVM {
  const confidenceProfile = getSignalConfidence(signal);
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
    title: lead.company_name ? `${lead.name || 'Lead'} · ${lead.company_name}` : lead.name || 'Lead',
    subtitle: lead.title || lead.email || undefined,
    stage,
    confidence: normalizedIcpScore ?? undefined,
    confidenceSource: normalizedIcpScore !== null ? 'icp_score' : undefined,
    value: lead.deal_value || undefined,
    tags: ['growth_ops', `growth_stage:${stage}`],
    createdAt: lead.created_at || undefined,
    raw: lead,
  };
}

export function buildGrowthBoardCards(signals: GrowthSignal[], leads: GrowthLead[]): GrowthBoardCardVM[] {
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
    {} as Record<GrowthPipelineLane, number>
  );

  for (const card of cards) {
    counts[card.stage] += 1;
  }

  return counts;
}

export function mapGrowthBoardCardToTask(card: GrowthBoardCardVM): Task {
  const confidence = typeof card.confidence === 'number' && Number.isFinite(card.confidence) ? card.confidence : null;
  const rawSignal = card.entityType === 'signal' ? (card.raw as GrowthSignal) : null;
  const rawLead = card.entityType === 'lead' ? (card.raw as GrowthLead) : null;
  const businessProfileId = resolveGrowthBusinessProfileId(rawSignal, rawLead);

  const extractedVendor = rawSignal
    ? (rawSignal.source ? String(rawSignal.source).toUpperCase() : 'Demand Radar')
    : rawLead?.company_name || 'Lead Pipeline';

  const extractedCategory = rawSignal ? `Signal/${card.stage}` : `Lead/${card.stage}`;

  const extractedDate =
    card.createdAt ||
    rawLead?.updated_at ||
    rawLead?.created_at ||
    rawSignal?.created_at ||
    null;

  const extractedDescription = rawSignal
    ? rawSignal.content || rawSignal.title || 'Demand signal captured from radar'
    : [rawLead?.title, rawLead?.email, rawLead?.notes].filter(Boolean).join(' · ') || 'Growth lead record';

  const safeCreatedAt =
    card.createdAt ||
    (typeof extractedDate === 'string' ? extractedDate : undefined) ||
    new Date().toISOString();

  const commentsCount = rawSignal?.num_comments ?? (Array.isArray(rawSignal?.comments) ? rawSignal.comments.length : null);
  const reactionsCount = rawSignal?.score ?? null;
  const impressionsCount = (rawSignal?.engagement as any)?.impressions ?? null;

  return {
    id: card.id,
    business_profile_id: businessProfileId,
    task_type: card.entityType === 'signal' ? 'growth_signal' : 'growth_lead',
    summary: card.title,
    confidence_score: confidence,
    status: card.stage === 'lost' ? 'rejected' : card.stage === 'converted' ? 'approved' : 'pending',
    created_at: safeCreatedAt,
    extracted_data: {
      domain: 'growth_ops',
      ops_domain: 'growth_ops',
      growth_entity_type: card.entityType,
      growth_entity_id: card.entityId,
      business_profile_id: businessProfileId,
      growth_stage: card.stage,
      confidence_source: card.confidenceSource || null,
      confidence_components: card.confidenceComponents || null,
      vendor: extractedVendor,
      category: extractedCategory,
      date: extractedDate,
      description: extractedDescription,
      original_post_url: rawSignal?.source_url || null,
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
    deep_link_path: card.id,
  };
}
