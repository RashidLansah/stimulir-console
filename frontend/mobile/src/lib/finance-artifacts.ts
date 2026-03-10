export const FINANCE_ARTIFACT_MIME = 'application/vnd.stimulir.finance+json' as const;

export type FinanceArtifactTrend = 'up' | 'down' | 'flat';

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

function isObject(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

function isUiArtifact(value: unknown): value is FinanceUiArtifact {
  if (!isObject(value)) return false;
  const kind = String(value.kind || '').trim();
  return (
    kind === 'kpi' ||
    kind === 'chart' ||
    kind === 'timeline' ||
    kind === 'action_result' ||
    kind === 'pending_confirmation'
  );
}

export function parseFinanceArtifactContent(content: string): FinanceArtifactPayload | null {
  try {
    const parsed = JSON.parse(String(content || '').trim());
    if (!isObject(parsed)) return null;

    if (String(parsed.kind || '').trim() === 'dashboard') {
      const artifacts = Array.isArray(parsed.artifacts) ? parsed.artifacts.filter(isUiArtifact) : [];
      if (artifacts.length === 0) return null;
      return {
        kind: 'dashboard',
        intent: typeof parsed.intent === 'string' ? parsed.intent : null,
        artifacts,
      };
    }

    if (!isUiArtifact(parsed)) return null;
    return parsed;
  } catch {
    return null;
  }
}
