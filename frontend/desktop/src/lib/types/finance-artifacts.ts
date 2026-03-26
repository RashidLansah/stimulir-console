import type { ArtifactRecord, ParsedArtifactPayload } from '@/lib/types/artifacts';

export type FinanceArtifactTrend = 'up' | 'down' | 'flat';
export const FINANCE_ARTIFACT_MIME = 'application/vnd.stimulir.finance+json' as const;

export interface FinanceChartSeries {
  key: string;
  label: string;
  color?: string | null;
}

export interface FinanceKpiArtifact {
  kind: 'kpi';
  id: string;
  label: string;
  value: string;
  trend?: FinanceArtifactTrend | null;
  delta?: string | null;
  footnote?: string | null;
}

export interface FinanceChartArtifact {
  kind: 'chart';
  id: string;
  title: string;
  subtitle?: string | null;
  chartType: 'line' | 'bar';
  xKey: string;
  series: FinanceChartSeries[];
  data: Array<Record<string, string | number | null>>;
}

export interface FinanceTimelineItem {
  label: string;
  detail?: string | null;
  timestamp?: string | null;
}

export interface FinanceTimelineArtifact {
  kind: 'timeline';
  id: string;
  title: string;
  items: FinanceTimelineItem[];
}

export interface FinanceActionResultArtifact {
  kind: 'action_result';
  id: string;
  status: 'pending_confirmation' | 'completed' | 'cancelled' | 'failed';
  label: string;
  target: string;
  detail?: string | null;
  externalUrl?: string | null;
}

export interface FinancePendingConfirmationArtifact {
  kind: 'pending_confirmation';
  id: string;
  actionLabel: string;
  summary: string;
  toolName: string;
  expiresAt?: string | null;
}

export interface FinanceDashboardArtifact {
  kind: 'dashboard';
  intent?: string | null;
  artifacts: FinanceUiArtifact[];
}

export type FinanceUiArtifact =
  | FinanceKpiArtifact
  | FinanceChartArtifact
  | FinanceTimelineArtifact
  | FinanceActionResultArtifact
  | FinancePendingConfirmationArtifact;

export type FinanceArtifactPayload = FinanceUiArtifact | FinanceDashboardArtifact;

export function isSingleFinanceArtifact(value: unknown): value is FinanceUiArtifact {
  if (!value || typeof value !== 'object') return false;
  const kind = String((value as any).kind || '').trim();
  return (
    kind === 'kpi' ||
    kind === 'chart' ||
    kind === 'timeline' ||
    kind === 'action_result' ||
    kind === 'pending_confirmation'
  );
}

function isVisualFinanceArtifact(value: FinanceUiArtifact): value is FinanceKpiArtifact | FinanceChartArtifact | FinanceTimelineArtifact {
  return value.kind === 'kpi' || value.kind === 'chart' || value.kind === 'timeline';
}

function toDashboardParts(content: string): { intent: string | null; artifacts: FinanceUiArtifact[] } | null {
  const parsed = parseFinanceArtifactContent(content);
  if (!parsed) return null;
  if (parsed.kind === 'dashboard') {
    const visualArtifacts = parsed.artifacts.filter(isVisualFinanceArtifact);
    if (!visualArtifacts.length) return null;
    return {
      intent: parsed.intent ?? null,
      artifacts: visualArtifacts,
    };
  }
  if (!isVisualFinanceArtifact(parsed)) return null;
  return {
    intent: null,
    artifacts: [parsed],
  };
}

function pickDashboardTitle(titles: string[]): string {
  const cleaned = titles.map((title) => String(title || '').trim()).filter(Boolean);
  if (!cleaned.length) return 'Finance Dashboard';
  const dashboardTitle = cleaned.find((title) => /dashboard/i.test(title));
  if (dashboardTitle) return dashboardTitle;
  const revenueTitle = cleaned.find((title) => /revenue|cash|billing|collection/i.test(title));
  if (revenueTitle) return revenueTitle;
  return cleaned[0];
}

function buildBundledFinanceContent(parts: Array<{ intent: string | null; artifacts: FinanceUiArtifact[] }>): string {
  const intent = parts.find((part) => part.intent)?.intent ?? null;
  const artifacts = parts.flatMap((part) => part.artifacts);
  return JSON.stringify(
    {
      intent,
      artifacts,
    },
    null,
    2
  );
}

export function coalesceFinanceParsedArtifacts(payloads: ParsedArtifactPayload[]): ParsedArtifactPayload[] {
  if (payloads.length < 2) return payloads;

  const financeCandidates = payloads
    .map((payload, index) => ({
      payload,
      index,
      parts:
        String(payload.type || '').trim().toLowerCase() === FINANCE_ARTIFACT_MIME
          ? toDashboardParts(String(payload.content || ''))
          : null,
    }))
    .filter((entry) => entry.parts && entry.parts.artifacts.length > 0);

  if (financeCandidates.length < 2) return payloads;

  const titles = financeCandidates.map((entry) => String(entry.payload.title || entry.payload.identifier || '').trim());
  const firstIndex = financeCandidates[0].index;
  const bundled: ParsedArtifactPayload = {
    id: financeCandidates[0].payload.id || financeCandidates[0].payload.identifier || 'finance-dashboard',
    identifier: financeCandidates[0].payload.identifier || financeCandidates[0].payload.id || 'finance-dashboard',
    title: pickDashboardTitle(titles),
    type: FINANCE_ARTIFACT_MIME,
    content: buildBundledFinanceContent(financeCandidates.map((entry) => entry.parts!)),
  };

  return payloads.flatMap((payload, index) => {
    if (index === firstIndex) return [bundled];
    const isBundledMember = financeCandidates.some((entry) => entry.index === index);
    return isBundledMember ? [] : [payload];
  });
}

export function coalesceFinanceArtifactRecords(records: ArtifactRecord[]): ArtifactRecord[] {
  if (records.length < 2) return records;

  const grouped = new Map<string, ArtifactRecord[]>();
  for (const record of records) {
    const sourceMessageId = String(record.sourceMessageId || '').trim();
    if (!sourceMessageId) continue;
    if (String(record.type || '').trim().toLowerCase() !== FINANCE_ARTIFACT_MIME) continue;
    const parts = toDashboardParts(String(record.content || ''));
    if (!parts || parts.artifacts.length === 0) continue;
    const list = grouped.get(sourceMessageId) || [];
    list.push(record);
    grouped.set(sourceMessageId, list);
  }

  const bundleable = new Map(
    Array.from(grouped.entries()).filter(([, items]) => items.length > 1)
  );
  if (!bundleable.size) return records;

  const usedGroups = new Set<string>();
  const bundledRecords: ArtifactRecord[] = [];

  for (const record of records) {
    const sourceMessageId = String(record.sourceMessageId || '').trim();
    const group = bundleable.get(sourceMessageId);
    if (!group) {
      bundledRecords.push(record);
      continue;
    }
    if (usedGroups.has(sourceMessageId)) {
      continue;
    }
    usedGroups.add(sourceMessageId);

    const groupParts = group
      .map((item) => toDashboardParts(String(item.content || '')))
      .filter((item): item is { intent: string | null; artifacts: FinanceUiArtifact[] } => Boolean(item && item.artifacts.length > 0));
    const titles = group.map((item) => String(item.title || '').trim());
    const latest = group.reduce((best, item) => (Date.parse(String(item.updatedAt || '')) >= Date.parse(String(best.updatedAt || '')) ? item : best));
    const earliest = group.reduce((best, item) => (Date.parse(String(item.createdAt || '')) <= Date.parse(String(best.createdAt || '')) ? item : best));

    bundledRecords.push({
      ...latest,
      id: `${group[0].id}:dashboard`,
      title: pickDashboardTitle(titles),
      type: FINANCE_ARTIFACT_MIME,
      content: buildBundledFinanceContent(groupParts),
      version: Math.max(...group.map((item) => Number(item.version || 1))),
      createdAt: earliest.createdAt,
      updatedAt: latest.updatedAt,
      sourceMessageId,
    });
  }

  return bundledRecords;
}

/** Attempt to repair common LLM JSON corruption before parsing. */
function repairJson(raw: string): string {
  const json = raw.trim();
  // Remove trailing incomplete items in arrays: },{<truncated> → }]
  // Handles: ...,"timestamp":"15 Mar"}abel":"Prosperia... → truncate at last valid }
  // Strategy: try parsing; if it fails, progressively trim from the end
  try { JSON.parse(json); return json; } catch { /* needs repair */ }

  // Close unclosed strings, arrays, and objects
  // Step 1: find the last valid closing brace/bracket
  for (let cut = json.length; cut > 10; cut--) {
    const candidate = json.slice(0, cut);
    // Count open/close braces and brackets
    let braces = 0;
    let brackets = 0;
    for (const ch of candidate) {
      if (ch === '{') braces++;
      else if (ch === '}') braces--;
      else if (ch === '[') brackets++;
      else if (ch === ']') brackets--;
    }
    // Try adding the missing closers
    const suffix = ']'.repeat(Math.max(0, brackets)) + '}'.repeat(Math.max(0, braces));
    try {
      JSON.parse(candidate + suffix);
      return candidate + suffix;
    } catch { /* keep trimming */ }
  }
  return json;
}

export function parseFinanceArtifactContent(content: string): FinanceArtifactPayload | null {
  if (!content.trim()) return null;
  try {
    // Only attempt JSON repair on substantial content (LLM-generated artifacts).
    // Short fragments from manual edits should fail cleanly to show validation errors.
    const repaired = content.length > 100 ? repairJson(content) : content;
    const parsed = JSON.parse(repaired);
    if (!parsed || typeof parsed !== 'object') {
      return null;
    }

    if (isSingleFinanceArtifact(parsed)) {
      return parsed;
    }

    const artifacts = Array.isArray((parsed as any).artifacts)
      ? (parsed as any).artifacts.filter(isSingleFinanceArtifact)
      : [];

    if (artifacts.length > 0) {
      return {
        kind: 'dashboard',
        intent: typeof (parsed as any).intent === 'string' ? (parsed as any).intent : null,
        artifacts,
      };
    }

    return null;
  } catch {
    return null;
  }
}
