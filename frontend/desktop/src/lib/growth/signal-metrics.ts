import type { DemandSignal } from '@/lib/types/growth';

function clampPercent(value: number): number {
  return Math.max(0, Math.min(100, value));
}

export function normalizePercentScore(value: unknown): number | null {
  if (typeof value !== 'number' || !Number.isFinite(value)) return null;
  if (value <= 1) return clampPercent(Math.round(value * 100));
  return clampPercent(Math.round(value));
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

export function resolveSignalTimestamp(signal: DemandSignal): string | undefined {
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

export function computeDemandSignalConfidence(signal: DemandSignal): number | null {
  return getDemandSignalConfidenceProfile(signal).score;
}

export interface DemandSignalConfidenceProfile {
  score: number | null;
  source: 'urgency_score' | 'computed';
  components: {
    engagement: number;
    sentiment: number;
    intent: number;
    base: number;
  };
}

export function getDemandSignalConfidenceProfile(signal: DemandSignal): DemandSignalConfidenceProfile {
  const urgency = normalizePercentScore(signal.urgency_score);
  if (urgency !== null) {
    return {
      score: urgency,
      source: 'urgency_score',
      components: {
        base: 0,
        engagement: 0,
        sentiment: 0,
        intent: 0,
      },
    };
  }

  // Heuristic fallback when backend urgency is missing.
  const score = typeof signal.score === 'number' && Number.isFinite(signal.score) ? signal.score : 0;
  const comments = typeof signal.num_comments === 'number' && Number.isFinite(signal.num_comments) ? signal.num_comments : 0;
  const sentiment = typeof signal.sentiment === 'number' && Number.isFinite(signal.sentiment) ? signal.sentiment : 0;
  const painPoints = Array.isArray(signal.pain_points) ? signal.pain_points.length : 0;
  const triggers = Array.isArray(signal.buying_triggers) ? signal.buying_triggers.length : 0;

  const engagementBoost = Math.min(24, Math.log10(Math.max(score, 0) + 1) * 12 + Math.log10(Math.max(comments, 0) + 1) * 8);
  const sentimentBoost = Math.max(0, Math.min(10, ((sentiment + 1) / 2) * 10));
  const intentBoost = Math.min(18, painPoints * 3 + triggers * 3);

  const base = 40;
  const computed = base + engagementBoost + sentimentBoost + intentBoost;
  return {
    score: clampPercent(Math.round(computed)),
    source: 'computed',
    components: {
      base,
      engagement: Math.round(engagementBoost),
      sentiment: Math.round(sentimentBoost),
      intent: Math.round(intentBoost),
    },
  };
}
