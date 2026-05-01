// Integration Types

import { publicAssetPath } from '@/lib/public-assets';

export interface Provider {
  key: string;
  display_name: string;
  logo: string;
  available: boolean;
  unavailable_reason?: string | null;
  platform_enabled?: boolean;
  is_preview?: boolean;
  superadmin_only?: boolean;
  scopes: string[];
  source?: 'accountingcli' | 'truelayer' | 'plaid' | 'finance_oauth' | 'agent_ping' | string;
  ownership_scope?: 'user' | 'business';
}

export interface Integration {
  id: string;
  business_profile_id: string;
  provider: string;
  connection_id: string;
  owner_user_id: string;
  owner_email?: string | null;
  ownership_scope?: 'user' | 'business';
  tenant_id?: string;
  tenant_name?: string;
  status: 'active' | 'expired' | 'error' | 'disconnected';
  error_message?: string;
  connected_at?: string;
  last_sync_at?: string;
  consent_expires_at?: string | null;
  credentials_status?: string | null;
  connected_account_count?: number | null;
  sync_frequency: string;
  enabled_syncs: string[];
  source?: 'accountingcli' | 'truelayer' | 'plaid' | 'finance_oauth' | 'agent_ping' | string;
}

export interface FinanceOAuthConnection {
  id: string;
  business_profile_id: string;
  provider: 'attio' | 'stripe' | string;
  status: 'active' | 'expired' | 'error' | 'disconnected' | string;
  enabled: boolean;
  scopes: string[];
  owner_user_id?: string | null;
  external_account_id?: string | null;
  external_account_name?: string | null;
  external_workspace_id?: string | null;
  external_workspace_name?: string | null;
  is_livemode?: boolean | null;
  access_token_expires_at?: string | null;
  refresh_token_expires_at?: string | null;
  last_validated_at?: string | null;
  last_error?: string | null;
  connected_at?: string | null;
  disconnected_at?: string | null;
  updated_at?: string | null;
  metadata?: Record<string, unknown>;
}

export interface LedgerConnection {
  business_profile_id: string;
  enabled: boolean;
  status: 'connected' | 'disconnected' | string;
  connected_at?: string | null;
  disconnected_at?: string | null;
}

export interface LedgerOverviewSummary {
  accounts_count: number;
  tax_codes_count: number;
  source_objects_count: number;
  liquidity_sources_count: number;
  journal_proposals_count: number;
  pending_journal_proposals_count: number;
  journal_entries_count: number;
  vat_periods_count: number;
  draft_vat_returns_count: number;
  last_posted_at?: string | null;
}

export interface LedgerOverview {
  connection: LedgerConnection;
  summary: LedgerOverviewSummary;
}

export interface LedgerAccountRecord {
  id: string;
  business_profile_id: string;
  code: string;
  name: string;
  account_type: string;
  default_tax_code?: string | null;
  normal_balance?: string | null;
  reporting_group?: string | null;
  conversation_tags?: string[];
  external_mappings?: Record<string, unknown>;
  currency?: string | null;
  active: boolean;
  metadata?: Record<string, unknown>;
}

export interface LedgerTaxCodeRecord {
  id: string;
  business_profile_id: string;
  code: string;
  name: string;
  label?: string;
  regime: string;
  direction: string;
  rate: number;
  price_basis?: string;
  treatment_kind: string;
  box_mapping?: Record<string, unknown>;
  allowed_account_types?: string[];
  posting_components?: Array<Record<string, unknown>>;
  recoverability: number;
  review_required?: boolean;
  active: boolean;
  metadata?: Record<string, unknown>;
}

export interface LedgerJournalProposalRecord {
  id: string;
  business_profile_id: string;
  source_object_id?: string | null;
  provider?: string | null;
  summary: string;
  status: string;
  confidence_score: number;
  currency?: string | null;
  gross_amount?: number | null;
  net_amount?: number | null;
  tax_amount?: number | null;
  explanation?: Record<string, unknown>;
  proposed_entry?: Record<string, unknown>;
  task_id?: string | null;
  approved_by?: string | null;
  approved_at?: string | null;
  rejected_by?: string | null;
  rejected_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface LedgerJournalEntryRecord {
  id: string;
  business_profile_id: string;
  posting_batch_id?: string | null;
  proposal_id?: string | null;
  reversal_of_id?: string | null;
  status: string;
  entry_date: string;
  memo?: string | null;
  currency?: string | null;
  posted_at?: string | null;
  created_at?: string | null;
  line_count?: number;
  debit_total?: number;
  credit_total?: number;
}

export interface LedgerSourceObjectRecord {
  id: string;
  business_profile_id: string;
  source_stream_id?: string | null;
  provider: string;
  object_type: string;
  external_id: string;
  provider_updated_at?: string | null;
  observed_at?: string | null;
  description?: string | null;
  currency?: string | null;
  amount?: number | null;
  tax_amount?: number | null;
  tax_code_hint?: string | null;
}

export interface LedgerLiquiditySourceRecord {
  id: string;
  provider: string;
  source_kind: string;
  external_account_id: string;
  external_code?: string | null;
  display_name: string;
  provider_label?: string | null;
  currency?: string | null;
  connection_status?: string | null;
  mapped_account_id?: string | null;
  mapped_account_code?: string | null;
  mapped_account_name?: string | null;
  suggested_account_id?: string | null;
  suggested_account_code?: string | null;
  suggested_account_name?: string | null;
  metadata?: Record<string, unknown>;
}

export interface LedgerVatPeriodRecord {
  id: string;
  business_profile_id: string;
  regime: string;
  start_date: string;
  end_date: string;
  due_date?: string | null;
  status: string;
}

export interface LedgerVatReturnRecord {
  id: string;
  business_profile_id: string;
  tax_period_id: string;
  status: string;
  summary?: Record<string, unknown>;
  variance?: Record<string, unknown>;
  task_id?: string | null;
  approved_by?: string | null;
  approved_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface SyncTelemetry {
  id: string;
  sync_type: string;
  status: 'running' | 'success' | 'failed' | 'partial';
  started_at: string;
  completed_at?: string;
  duration_ms?: number;
  records_added: number;
  records_updated: number;
  records_deleted: number;
  triggered_by: string;
  error_message?: string;
}

export interface IntegrationAlert {
  id: string;
  alert_type: 'sync_failed' | 'connection_expired' | 'data_stale' | 'rate_limit' | 'anomaly';
  severity: 'info' | 'warning' | 'critical';
  title: string;
  message: string;
  status: 'active' | 'acknowledged' | 'resolved';
  created_at: string;
  acknowledged_at?: string;
  resolved_at?: string;
}

export interface ConnectResponse {
  auth_url: string;
  connection_id: string;
}

function integrationAssetPath(filename: string): string {
  return publicAssetPath(`assets/integrations/${filename}`);
}

// Provider icon mapping (using local SVG files)
export const PROVIDER_ICONS: Record<string, string> = {
  stimulir_ledger: publicAssetPath('icon-48.png'),
  xero: integrationAssetPath('xero.svg'),
  quickbooks: integrationAssetPath('quickbooks.svg'),
  free_agent: integrationAssetPath('free-agent.svg'),
  truelayer: integrationAssetPath('truelayer.png'),
  plaid: integrationAssetPath('plaid.svg'),
  attio: integrationAssetPath('attio.svg'),
  stripe: integrationAssetPath('stripe.svg'),
  gmail: integrationAssetPath('gmail.svg'),
  outlook: integrationAssetPath('outlook.svg'),
  google_workspace: integrationAssetPath('google.svg'),
  github_mcp: integrationAssetPath('github.svg'),
  linear_mcp: integrationAssetPath('linear.svg'),
  notion_mcp: integrationAssetPath('notion.svg'),
};

const PROVIDER_ICON_ALIASES: Record<string, string> = {
  freeagent: 'free_agent',
  free_agent: 'free_agent',
  google: 'google_workspace',
  google_workspace: 'google_workspace',
  google_workspaces: 'google_workspace',
  googleworkspace: 'google_workspace',
  github: 'github_mcp',
  github_mcp: 'github_mcp',
  linear: 'linear_mcp',
  linear_mcp: 'linear_mcp',
  notion: 'notion_mcp',
  notion_mcp: 'notion_mcp',
  quick_books: 'quickbooks',
  quickbooks: 'quickbooks',
  stimulir: 'stimulir_ledger',
  stimulir_ledger: 'stimulir_ledger',
  stimulirledger: 'stimulir_ledger',
};

export function normalizeIntegrationProviderKey(provider: string | null | undefined): string {
  const normalized = String(provider || '')
    .trim()
    .toLowerCase()
    .replace(/[\s-]+/g, '_')
    .replace(/_+/g, '_');
  return PROVIDER_ICON_ALIASES[normalized] || normalized;
}

export function getProviderIcon(provider: string | null | undefined): string | undefined {
  const providerKey = normalizeIntegrationProviderKey(provider);
  return providerKey ? PROVIDER_ICONS[providerKey] : undefined;
}

// Status display helpers
export const STATUS_COLORS: Record<string, string> = {
  active: 'bg-green-100 text-green-800 border-green-200',
  expired: 'bg-yellow-100 text-yellow-800 border-yellow-200',
  error: 'bg-red-100 text-red-800 border-red-200',
  disconnected: 'bg-gray-100 text-gray-600 border-gray-200',
};

export const STATUS_LABELS: Record<string, string> = {
  active: 'Connected',
  expired: 'Needs Re-auth',
  error: 'Error',
  disconnected: 'Disconnected',
};

export const ALERT_SEVERITY_COLORS: Record<string, string> = {
  info: 'bg-blue-100 text-blue-800',
  warning: 'bg-yellow-100 text-yellow-800',
  critical: 'bg-red-100 text-red-800',
};
