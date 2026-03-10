// Integration Types

export interface Provider {
  key: string;
  display_name: string;
  logo: string;
  available: boolean;
  platform_enabled?: boolean;
  is_preview?: boolean;
  superadmin_only?: boolean;
  scopes: string[];
  source?: 'nango' | 'tool_accounting' | 'truelayer' | 'finance_oauth';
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
  source?: 'nango' | 'tool_accounting' | 'truelayer' | 'finance_oauth';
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

// Provider icon mapping (using local SVG files)
export const PROVIDER_ICONS: Record<string, string> = {
  xero: '/assets/integrations/xero.svg',
  quickbooks: '/assets/integrations/quickbooks.svg',
  free_agent: '/assets/integrations/free-agent.svg',
  truelayer: '/assets/integrations/truelayer.png',
  attio: '/assets/integrations/attio.svg',
  stripe: '/assets/integrations/stripe.svg',
  gmail: '/assets/integrations/gmail.svg',
  outlook: '/assets/integrations/outlook.svg',
};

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
