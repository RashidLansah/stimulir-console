import React, { useState, useEffect, useMemo, useRef } from 'react';
import apiClient from '@/lib/api/client';
import { useAuth } from '@/lib/auth/auth-context';
import {
  ShieldAlert,
  Users,
  Building2,
  Activity,
  ArrowUpRight,
  ArrowDownRight,
  ChevronDown,
  Search,
  Eye,
  Info,
  Copy,
  ExternalLink,
  Pause,
  Play,
  Settings,
  RefreshCw,
  Cpu,
  Link2,
  Link2Off,
  CheckCircle2,
  AlertCircle,
  XCircle,
  X,
  Trash2,
  Clock,
  Mail,
  Calendar,
  FileText,
  FlaskConical,
  MessageSquare,
  Radar,
  Target,
  BookOpen,
  Package,
  KanbanSquare,
  BarChart3,
  Bot,
  Banknote,
  Zap,
} from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { cn } from '@/lib/utils';
import { StimulirLogo } from '@/components/brand/StimulirLogo';
import {
  ConnectedIntegrationStack,
  getProfileIntegrationDisplayName,
  type ProfileIntegration,
} from '@/components/profile/BusinessProfileCard';
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { useToast } from '@/components/ui/toaster';
import { useAppDialog } from '@/components/ui/app-dialog';
import { PROVIDER_ICONS } from '@/lib/types/integration';
import {
  COMMUNICATION_PROVIDER_ORDER,
  CommunicationProviderLogo,
  formatCommunicationProviderLabel,
  isCommunicationProvider,
} from '@/lib/integrations/communication';
import { resolveBackToAppPath } from '@/lib/navigation/continuity';
import { PromptsManager, SkillsManager, TracesViewer } from '@/components/admin';
import {
  AdaptiveExecutionLineageCard,
  type BusinessAdaptiveExecutionLineage,
} from '@/components/admin/AdaptiveExecutionLineageCard';
import { SignupRequests } from '@/pages/admin/SignupRequests';
import { ConsoleUsers } from '@/pages/admin/ConsoleUsers';
import { AdminBillingPage } from '@/pages/admin/AdminBilling';
import {
  GrowthOverview,
  DemandRadar,
  LeadDiscovery,
  PlaybookBuilder,
  ArtifactFactory,
  PipelineKanban,
  ExperimentLab,
} from '@/components/growth';
import { AgentChat, FloatingChatButton } from '@/components/agent-chat';
import { clearOverlayState, readOverlayState, writeOverlayState } from '@/lib/ui/popover-continuity';
import { useContextStudioStore } from '@/lib/stores/context-studio-store';
import type { PlatformModelMode } from '@/lib/types/agent-chat';

interface AdminStats {
  total_users: number;
  total_businesses: number;
  total_tasks: number;
  active_users_24h: number;
  task_growth_7d: number;
}

interface BusinessIntegration {
  provider: string;
  status: 'active' | 'expired' | 'error' | 'disconnected' | 'pending';
  enabled: boolean;
  tenant_name: string | null;
  last_sync_at: string | null;
}
const ACCOUNTING_PROVIDER_SET = new Set(['xero', 'quickbooks', 'free_agent', 'truelayer', 'plaid']);
const COMMUNICATION_PROVIDER_SET = new Set(['slack', 'teams', 'telegram', 'whatsapp', 'discord']);

interface BusinessSummary {
  id: string;
  name: string;
  owner_email: string | null;
  member_count: number;
  task_count: number;
  created_at: string;
  integrations_enabled: boolean;
  integration: BusinessIntegration | null;
  integrations?: BusinessIntegration[] | null;
  active_workspace_count: number;
  active_worker_count: number;
  active_feature_count: number;
}

interface AdminIntegrationConnection {
  id: string;
  business_profile_id: string;
  business_name: string | null;
  provider: string;
  source: string;
  connection_id: string;
  tenant_name: string | null;
  status: string;
  enabled: boolean;
  business_integrations_enabled: boolean;
  business_provider_enabled: boolean;
  platform_provider_enabled: boolean;
  platform_provider_superadmin_only: boolean;
  effective_enabled: boolean;
  error_message: string | null;
  connected_at: string | null;
  last_sync_at: string | null;
  connected_by_email: string | null;
}

interface PlatformProviderToggle {
  provider: string;
  enabled: boolean;
  is_preview: boolean;
  superadmin_only: boolean;
}

interface BusinessProviderToggle {
  provider: string;
  business_enabled: boolean;
  platform_enabled: boolean;
  effective_enabled: boolean;
  is_preview: boolean;
  superadmin_only: boolean;
}

interface PlatformAiToggle {
  scope: 'workspace' | 'worker' | 'feature';
  key: string;
  label: string;
  workspace?: string | null;
  enabled: boolean;
  is_preview: boolean;
  superadmin_only: boolean;
  business_admin_toggleable: boolean;
  enabled_business_count: number;
  total_business_count: number;
}

interface BusinessAiToggle {
  scope: 'workspace' | 'worker' | 'feature';
  key: string;
  label: string;
  workspace?: string | null;
  business_enabled: boolean;
  platform_enabled: boolean;
  effective_enabled: boolean;
  is_preview: boolean;
  superadmin_only: boolean;
  business_admin_toggleable: boolean;
}

interface BusinessAiSummary {
  business_id: string;
  workspaces: BusinessAiToggle[];
  workers: BusinessAiToggle[];
  features: BusinessAiToggle[];
  active_workspace_count: number;
  active_worker_count: number;
  active_feature_count: number;
}

interface AiWorkspaceOverview {
  workspaces: PlatformAiToggle[];
  workers: PlatformAiToggle[];
  features: PlatformAiToggle[];
  business_count: number;
  platform_enabled_workspaces: number;
  platform_enabled_workers: number;
  platform_enabled_features: number;
}

function normalizeBusinessSummary(raw: any): BusinessSummary {
  const integration = raw?.integration
    ? {
        ...raw.integration,
        enabled: raw.integration.enabled !== false,
      }
    : null;
  const integrations = Array.isArray(raw?.integrations)
    ? raw.integrations.map((item: any) => ({
        ...item,
        enabled: item?.enabled !== false,
      }))
    : [];
  return {
    ...raw,
    integrations_enabled: raw?.integrations_enabled !== false,
    integration,
    integrations,
    active_workspace_count: Number(raw?.active_workspace_count || 0),
    active_worker_count: Number(raw?.active_worker_count || 0),
    active_feature_count: Number(raw?.active_feature_count || 0),
  };
}

function getAdminActiveIntegrations(business: BusinessSummary | null | undefined): ProfileIntegration[] {
  if (!business) return [];
  const rows = Array.isArray(business.integrations) ? business.integrations : [];
  const activeRows = rows
    .filter((row) => row && row.status === 'active' && !COMMUNICATION_PROVIDER_SET.has(row.provider))
    .map((row) => ({
      provider: row.provider,
      status: row.status,
      tenant_name: row.tenant_name ?? undefined,
      last_sync_at: row.last_sync_at ?? undefined,
    }));
  if (activeRows.length > 0) return activeRows;
  return business.integration &&
    business.integration.status === 'active' &&
    !COMMUNICATION_PROVIDER_SET.has(business.integration.provider)
    ? [
        {
          provider: business.integration.provider,
          status: business.integration.status,
          tenant_name: business.integration.tenant_name ?? undefined,
          last_sync_at: business.integration.last_sync_at ?? undefined,
        },
      ]
    : [];
}

interface IntegrationHealth {
  total: number;
  by_status: Record<string, number>;
  by_provider: Record<string, number>;
  recent_failures: number;
  stale_connections: number;
}

interface SyncTelemetry {
  total_syncs: number;
  success_rate: number;
  avg_duration_ms: number;
  records_synced: number;
  by_provider: Record<string, number>;
  by_status: Record<string, number>;
}

interface AdminAlert {
  id: string;
  business_profile_id: string;
  business_name: string;
  provider: string | null;
  alert_type: string;
  severity: 'info' | 'warning' | 'critical';
  title: string;
  message: string;
  status: string;
  created_at: string;
}

interface RecentFailure {
  id: string;
  business_name: string;
  provider: string;
  sync_type: string;
  error_message: string;
  started_at: string;
}

interface TaskStats {
  business_id: string;
  business_name: string;
  total_tasks: number;
  by_status: Record<string, number>;
  by_type: Record<string, number>;
  researched_count: number;
  soft_deleted_count: number;
}

interface AdminTask {
  id: string;
  task_type: string;
  summary: string;
  status: string;
  confidence_score: number | null;
  attempt_count: number;
  created_at: string;
  source_status: string | null;
  last_error?: string | null;
  last_error_trace?: string | null;
  last_error_at?: string | null;
  last_error_step?: string | null;
}

interface WorkerBusinessStatus {
  business_id: string;
  business_name: string;
  owner_email: string | null;
  queue_paused: boolean;
  tasks_runnable: number;
  tasks_queued: number;
  tasks_executing: number;
  tasks_failed: number;
  tasks_researched: number;
  context_pending: number;
  context_needs_reauth: number;
  last_context_request_at: string | null;
}

interface WorkerServiceStatus {
  name: string;
  running: boolean;
  last_tick: string | null;
  last_error: string | null;
}

const PROVIDER_LABELS: Record<string, string> = {
  xero: 'Xero',
  quickbooks: 'QuickBooks',
  free_agent: 'FreeAgent',
  truelayer: 'TrueLayer',
  plaid: 'Plaid',
  attio: 'Attio',
  stripe: 'Stripe',
  gmail: 'Gmail',
  outlook: 'Outlook',
  slack: 'Slack',
  teams: 'Teams',
  telegram: 'Telegram',
  whatsapp: 'WhatsApp',
  github_mcp: 'GitHub',
  linear_mcp: 'Linear',
  notion_mcp: 'Notion',
  anthropic: 'Anthropic',
  openai: 'OpenAI',
};
const PROVIDER_ORDER = [
  'xero',
  'quickbooks',
  'free_agent',
  'truelayer',
  'plaid',
  'attio',
  'stripe',
  'gmail',
  'outlook',
  ...COMMUNICATION_PROVIDER_ORDER,
  'github_mcp',
  'linear_mcp',
  'notion_mcp',
] as const;
const PLATFORM_PROVIDER_DEFAULTS: Record<string, { enabled: boolean; is_preview: boolean; superadmin_only: boolean }> = {
  xero: { enabled: true, is_preview: false, superadmin_only: false },
  quickbooks: { enabled: true, is_preview: true, superadmin_only: false },
  free_agent: { enabled: true, is_preview: true, superadmin_only: false },
  truelayer: { enabled: true, is_preview: false, superadmin_only: false },
  plaid: { enabled: true, is_preview: false, superadmin_only: false },
  attio: { enabled: true, is_preview: false, superadmin_only: false },
  stripe: { enabled: true, is_preview: true, superadmin_only: false },
  gmail: { enabled: true, is_preview: false, superadmin_only: false },
  outlook: { enabled: false, is_preview: true, superadmin_only: false },
  slack: { enabled: true, is_preview: true, superadmin_only: false },
  teams: { enabled: true, is_preview: true, superadmin_only: false },
  telegram: { enabled: true, is_preview: true, superadmin_only: false },
  whatsapp: { enabled: true, is_preview: true, superadmin_only: false },
  github_mcp: { enabled: true, is_preview: false, superadmin_only: true },
  linear_mcp: { enabled: true, is_preview: false, superadmin_only: true },
  notion_mcp: { enabled: true, is_preview: false, superadmin_only: true },
};

function getProviderDefaults(provider: string): { enabled: boolean; is_preview: boolean; superadmin_only: boolean } {
  return PLATFORM_PROVIDER_DEFAULTS[provider] || { enabled: false, is_preview: false, superadmin_only: false };
}

function formatProviderLabel(provider: string): string {
  if (isCommunicationProvider(provider)) return formatCommunicationProviderLabel(provider);
  if (PROVIDER_LABELS[provider]) return PROVIDER_LABELS[provider];
  return provider
    .split('_')
    .map((segment) => segment.charAt(0).toUpperCase() + segment.slice(1))
    .join(' ');
}

function McpProviderLogo({ provider }: { provider: 'github_mcp' | 'linear_mcp' | 'notion_mcp' }) {
  if (provider === 'github_mcp') {
    return (
      <svg viewBox="0 0 24 24" className="h-6 w-6 text-[#181717]" aria-hidden="true">
        <path
          fill="currentColor"
          d="M12 .297c-6.63 0-12 5.373-12 12 0 5.303 3.438 9.8 8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04-.015-2.04-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729.084-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776.417-1.305.76-1.605-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135-.303-.54-1.523.105-3.176 0 0 1.005-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.645 1.653.24 2.873.12 3.176.765.84 1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81 2.22 0 1.606-.015 2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5.373-12-12-12"
        />
      </svg>
    );
  }
  if (provider === 'linear_mcp') {
    return (
      <svg viewBox="0 0 24 24" className="h-6 w-6 text-[#5E6AD2]" aria-hidden="true">
        <path
          fill="currentColor"
          d="M2.886 4.18A11.982 11.982 0 0 1 11.99 0C18.624 0 24 5.376 24 12.009c0 3.64-1.62 6.903-4.18 9.105L2.887 4.18ZM1.817 5.626l16.556 16.556c-.524.33-1.075.62-1.65.866L.951 7.277c.247-.575.537-1.126.866-1.65ZM.322 9.163l14.515 14.515c-.71.172-1.443.282-2.195.322L0 11.358a12 12 0 0 1 .322-2.195Zm-.17 4.862 9.823 9.824a12.02 12.02 0 0 1-9.824-9.824Z"
        />
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 24 24" className="h-6 w-6 text-black" aria-hidden="true">
      <path
        fill="currentColor"
        d="M4.459 4.208c.746.606 1.026.56 2.428.466l13.215-.793c.28 0 .047-.28-.046-.326L17.86 1.968c-.42-.326-.981-.7-2.055-.607L3.01 2.295c-.466.046-.56.28-.374.466zm.793 3.08v13.904c0 .747.373 1.027 1.214.98l14.523-.84c.841-.046.935-.56.935-1.167V6.354c0-.606-.233-.933-.748-.887l-15.177.887c-.56.047-.747.327-.747.933zm14.337.745c.093.42 0 .84-.42.888l-.7.14v10.264c-.608.327-1.168.514-1.635.514-.748 0-.935-.234-1.495-.933l-4.577-7.186v6.952L12.21 19s0 .84-1.168.84l-3.222.186c-.093-.186 0-.653.327-.746l.84-.233V9.854L7.822 9.76c-.094-.42.14-1.026.793-1.073l3.456-.233 4.764 7.279v-6.44l-1.215-.139c-.093-.514.28-.887.747-.933zM1.936 1.035l13.31-.98c1.634-.14 2.055-.047 3.082.7l4.249 2.986c.7.513.934.653.934 1.213v16.378c0 1.026-.373 1.634-1.68 1.726l-15.458.934c-.98.047-1.448-.093-1.962-.747l-3.129-4.06c-.56-.747-.793-1.306-.793-1.96V2.667c0-.839.374-1.54 1.447-1.632z"
      />
    </svg>
  );
}

function ProviderLogo({ provider, className = 'h-5 w-5 object-contain' }: { provider: string; className?: string }) {
  if (provider === 'github_mcp' || provider === 'linear_mcp' || provider === 'notion_mcp') {
    return <McpProviderLogo provider={provider} />;
  }
  if (isCommunicationProvider(provider)) {
    return <CommunicationProviderLogo provider={provider} className={className.replace('object-contain', '').trim() || 'h-5 w-5'} />;
  }
  if (provider === 'anthropic') {
    return (
      <div className="flex h-5 w-5 items-center justify-center rounded bg-[#181818] text-white" aria-hidden="true">
        <svg viewBox="0 0 24 24" className="h-3.5 w-3.5">
          <path fill="currentColor" d="M13.827 3.52h3.603L24 20.48h-3.603l-6.57-16.96zm-7.258 0h3.767L16.906 20.48h-3.674l-1.47-4.004H5.686l-1.46 4.004H.623L6.569 3.52zM9.856 13.56l-2.441-6.64-2.466 6.64h4.907z"/>
        </svg>
      </div>
    );
  }
  if (provider === 'openai') {
    return (
      <div className="flex h-5 w-5 items-center justify-center rounded bg-[#000000] text-white" aria-hidden="true">
        <svg viewBox="0 0 24 24" className="h-3.5 w-3.5">
          <path fill="currentColor" d="M22.282 9.821a5.985 5.985 0 0 0-.516-4.91 6.046 6.046 0 0 0-6.51-2.9A6.065 6.065 0 0 0 4.981 4.18a5.985 5.985 0 0 0-3.998 2.9 6.046 6.046 0 0 0 .743 7.097 5.98 5.98 0 0 0 .51 4.911 6.051 6.051 0 0 0 6.515 2.9A5.985 5.985 0 0 0 13.26 24a6.056 6.056 0 0 0 5.772-4.206 5.99 5.99 0 0 0 3.997-2.9 6.056 6.056 0 0 0-.747-7.073zM13.26 22.43a4.476 4.476 0 0 1-2.876-1.04l.141-.081 4.779-2.758a.795.795 0 0 0 .392-.681v-6.737l2.02 1.168a.071.071 0 0 1 .038.052v5.583a4.504 4.504 0 0 1-4.494 4.494zM3.6 18.304a4.47 4.47 0 0 1-.535-3.014l.142.085 4.783 2.759a.771.771 0 0 0 .78 0l5.843-3.369v2.332a.08.08 0 0 1-.033.062L9.74 19.95a4.5 4.5 0 0 1-6.14-1.646zM2.34 7.896a4.485 4.485 0 0 1 2.366-1.973V11.6a.766.766 0 0 0 .388.676l5.815 3.355-2.02 1.168a.076.076 0 0 1-.071 0l-4.83-2.786A4.504 4.504 0 0 1 2.34 7.872zm16.597 3.855l-5.833-3.387L15.119 7.2a.076.076 0 0 1 .071 0l4.83 2.791a4.494 4.494 0 0 1-.676 8.105v-5.678a.79.79 0 0 0-.407-.667zm2.01-3.023l-.141-.085-4.774-2.782a.776.776 0 0 0-.785 0L9.409 9.23V6.897a.066.066 0 0 1 .028-.061l4.83-2.787a4.5 4.5 0 0 1 6.68 4.66zm-12.64 4.135l-2.02-1.164a.08.08 0 0 1-.038-.057V6.075a4.5 4.5 0 0 1 7.375-3.453l-.142.08L8.704 5.46a.795.795 0 0 0-.393.681zm1.097-2.365l2.602-1.5 2.607 1.5v2.999l-2.597 1.5-2.607-1.5z"/>
        </svg>
      </div>
    );
  }
  if (PROVIDER_ICONS[provider]) {
    return <img src={PROVIDER_ICONS[provider]} alt={provider} className={className} />;
  }
  return <Link2 className="h-4 w-4 text-muted-foreground" />;
}

interface WorkerOverview {
  worker_running: boolean;
  worker_last_tick: string | null;
  worker_last_error: string | null;
  worker_services?: WorkerServiceStatus[];
  browser_service_url: string | null;
  browser_service_ok: boolean | null;
  live_view_enabled: boolean;
  novnc_url: string | null;
  businesses: WorkerBusinessStatus[];
}

const PLATFORM_AI_SCOPE_DEFAULTS: Record<
  'workspace' | 'worker' | 'feature',
  Array<{
    key: string;
    label: string;
    workspace?: string;
    enabled: boolean;
    is_preview: boolean;
    superadmin_only: boolean;
    business_admin_toggleable?: boolean;
  }>
> = {
  workspace: [
    { key: 'finance', label: 'Finance Ops', enabled: true, is_preview: false, superadmin_only: false, business_admin_toggleable: false },
    { key: 'engineering', label: 'Engineering Ops', enabled: true, is_preview: false, superadmin_only: false, business_admin_toggleable: true },
    { key: 'growth', label: 'Growth Ops', enabled: true, is_preview: false, superadmin_only: false, business_admin_toggleable: false },
  ],
  worker: [
    { key: 'research_worker', label: 'Research Worker', workspace: 'finance', enabled: true, is_preview: false, superadmin_only: false },
    { key: 'bookkeeper_worker', label: 'Bookkeeper Worker', workspace: 'finance', enabled: true, is_preview: false, superadmin_only: false },
    { key: 'developer_worker', label: 'Developer Worker', workspace: 'engineering', enabled: true, is_preview: false, superadmin_only: false },
    { key: 'anthropic_claude', label: 'Anthropic (Claude Code)', workspace: 'engineering', enabled: true, is_preview: false, superadmin_only: false, business_admin_toggleable: true },
    { key: 'openai_codex', label: 'OpenAI (Codex)', workspace: 'engineering', enabled: true, is_preview: false, superadmin_only: false, business_admin_toggleable: true },
    { key: 'growth_worker', label: 'Growth Worker', workspace: 'growth', enabled: true, is_preview: false, superadmin_only: false },
    { key: 'growth_radar', label: 'Growth Radar', workspace: 'growth', enabled: true, is_preview: false, superadmin_only: false },
    { key: 'market_simulation', label: 'Market Simulation', workspace: 'growth', enabled: false, is_preview: true, superadmin_only: false },
  ],
  feature: [
    { key: 'quick_validation', label: 'Quick Validation', enabled: false, is_preview: false, superadmin_only: false, business_admin_toggleable: true },
    { key: 'voice_mode', label: 'Voice Mode', workspace: 'finance', enabled: false, is_preview: true, superadmin_only: false, business_admin_toggleable: true },
    { key: 'context_studio', label: 'Context Studio', workspace: 'finance', enabled: true, is_preview: false, superadmin_only: false },
    { key: 'artifact_generation', label: 'Artifact Generation', workspace: 'finance', enabled: true, is_preview: false, superadmin_only: false },
    { key: 'artifact_download_csv', label: 'Artifact Download .csv', workspace: 'finance', enabled: true, is_preview: false, superadmin_only: false, business_admin_toggleable: true },
    { key: 'artifact_download_xlsx', label: 'Artifact Download .xlsx', workspace: 'finance', enabled: true, is_preview: false, superadmin_only: false, business_admin_toggleable: true },
    { key: 'artifact_download_json', label: 'Artifact Download .json', workspace: 'finance', enabled: true, is_preview: false, superadmin_only: false, business_admin_toggleable: true },
    { key: 'artifact_download_docx', label: 'Artifact Download .docx', workspace: 'finance', enabled: true, is_preview: true, superadmin_only: false, business_admin_toggleable: true },
    { key: 'artifact_download_pdf', label: 'Artifact Download .pdf', workspace: 'finance', enabled: true, is_preview: true, superadmin_only: false, business_admin_toggleable: true },
    { key: 'artifact_publish_enabled', label: 'Artifact Publish', workspace: 'finance', enabled: true, is_preview: false, superadmin_only: false, business_admin_toggleable: true },
    { key: 'artifact_publish_notion', label: 'Artifact Publish Notion', workspace: 'finance', enabled: true, is_preview: true, superadmin_only: false, business_admin_toggleable: true },
    { key: 'artifact_publish_email', label: 'Artifact Publish Email', workspace: 'finance', enabled: true, is_preview: true, superadmin_only: false, business_admin_toggleable: true },
    { key: 'agent_chat', label: 'Agent Chat', workspace: 'engineering', enabled: true, is_preview: false, superadmin_only: false },
    // auto_chase_slack and receipt_ingestion_slack are defined in backend
    // AI_FEATURE_DEFAULTS and returned by the API — no frontend hardcode needed.
  ],
};

function withPlatformAiScopeFallback(
  scope: 'workspace' | 'worker' | 'feature',
  rows: PlatformAiToggle[],
  businessCount: number,
): PlatformAiToggle[] {
  const defaults = PLATFORM_AI_SCOPE_DEFAULTS[scope] || [];
  const rowMap = new Map<string, PlatformAiToggle>();
  for (const row of rows || []) {
    if (!row?.key) continue;
    rowMap.set(row.key, row);
  }

  for (const def of defaults) {
    if (rowMap.has(def.key)) continue;
    rowMap.set(def.key, {
      scope,
      key: def.key,
      label: def.label,
      workspace: def.workspace ?? null,
      enabled: def.enabled,
      is_preview: def.is_preview,
      superadmin_only: def.superadmin_only,
      business_admin_toggleable: Boolean(def.business_admin_toggleable),
      enabled_business_count: def.enabled ? businessCount : 0,
      total_business_count: businessCount,
    });
  }

  const orderIndex = new Map<string, number>();
  defaults.forEach((def, idx) => orderIndex.set(def.key, idx));

  return Array.from(rowMap.values()).sort((a, b) => {
    const ai = orderIndex.has(a.key) ? Number(orderIndex.get(a.key)) : Number.MAX_SAFE_INTEGER;
    const bi = orderIndex.has(b.key) ? Number(orderIndex.get(b.key)) : Number.MAX_SAFE_INTEGER;
    if (ai !== bi) return ai - bi;
    return String(a.label || a.key).localeCompare(String(b.label || b.key));
  });
}

// Cache keys for sessionStorage
const CACHE_KEY_STATS = 'overlord_stats_cache';
const CACHE_KEY_BUSINESSES = 'overlord_businesses_cache';
const ADMIN_TABS = ['businesses', 'users', 'ai-workspaces', 'integrations', 'workers', 'billing', 'prompts', 'skills', 'traces', 'growth'] as const;
type AdminTab = typeof ADMIN_TABS[number];

const PLATFORM_MODEL_MODE_OPTIONS: Array<{ value: PlatformModelMode; label: string; description: string }> = [
  { value: 'llm_direct', label: 'LLM direct', description: 'Use the final model directly without D2L adapters.' },
  { value: 'd2l_only', label: 'D2L direct', description: 'Use the local D2L adapter path directly and fail closed if no active adapter is available.' },
  { value: 'd2l_chain', label: 'D2L+LLM chain', description: 'Use local D2L internalization first, then pass the result into the final LLM.' },
];

function PlatformModelTogglesCard({
  title = 'Platform Model Toggles',
  description,
  platformModelMode,
  onChange,
  compact = false,
}: {
  title?: string;
  description?: string;
  platformModelMode: PlatformModelMode;
  onChange: (mode: PlatformModelMode) => void;
  compact?: boolean;
}) {
  return (
    <div className="rounded-2xl border border-border bg-card">
      <div className={cn('border-b border-border', compact ? 'px-4 py-4' : 'px-6 py-4')}>
        <div className={cn(description ? 'space-y-1' : 'space-y-0')}>
          <h3 className="text-sm font-bold uppercase tracking-wider text-muted-foreground">{title}</h3>
          {description ? <p className="text-sm text-muted-foreground">{description}</p> : null}
        </div>
      </div>
      <div className={cn(compact ? 'px-4 py-4' : 'px-6 py-4')}>
        <div
          className={cn(
            'inline-flex items-stretch self-start rounded-full border border-border bg-secondary/20 p-0.5 shadow-sm',
            compact ? 'max-w-full' : ''
          )}
          role="group"
          aria-label={title}
        >
          {PLATFORM_MODEL_MODE_OPTIONS.map((option) => {
            const active = platformModelMode === option.value;
            return (
              <button
                key={option.value}
                type="button"
                aria-pressed={active}
                title={option.description}
                onClick={() => onChange(option.value)}
                className={cn(
                  'min-w-[120px] rounded-full px-3 py-1.5 text-[11px] font-semibold transition-colors',
                  active
                    ? 'bg-secondary text-foreground shadow-sm'
                    : 'text-muted-foreground hover:bg-secondary/70 hover:text-foreground'
                )}
              >
                {option.label}
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}

export function AdminDashboard() {
  const enableAdminGrowthChat = import.meta.env.VITE_ENABLE_ADMIN_GROWTH_CHAT === 'true';
  // Initialize from cache for instant display
  const [stats, setStats] = useState<AdminStats | null>(() => {
    try {
      const cached = sessionStorage.getItem(CACHE_KEY_STATS);
      return cached ? JSON.parse(cached) : null;
    } catch { return null; }
  });
  const [businesses, setBusinesses] = useState<BusinessSummary[]>(() => {
    try {
      const cached = sessionStorage.getItem(CACHE_KEY_BUSINESSES);
      return cached ? (JSON.parse(cached) as any[]).map(normalizeBusinessSummary) : [];
    } catch { return []; }
  });
  const [loading, setLoading] = useState(!sessionStorage.getItem(CACHE_KEY_STATS));
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedBusiness, setSelectedBusiness] = useState<BusinessSummary | null>(null);
  const [syncing, setSyncing] = useState(false);
  const { tab } = useParams();
  const activeTab = ADMIN_TABS.includes(tab as AdminTab) ? (tab as AdminTab) : 'businesses';

  // Integration monitoring state
  const [integrationHealth, setIntegrationHealth] = useState<IntegrationHealth | null>(null);
  const [telemetry, setTelemetry] = useState<SyncTelemetry | null>(null);
  const [alerts, setAlerts] = useState<AdminAlert[]>([]);
  const [recentFailures, setRecentFailures] = useState<RecentFailure[]>([]);
  const [integrationConnections, setIntegrationConnections] = useState<AdminIntegrationConnection[]>([]);
  const [platformProviderToggles, setPlatformProviderToggles] = useState<PlatformProviderToggle[]>([]);
  const [togglingPlatformProvider, setTogglingPlatformProvider] = useState<string | null>(null);
  const [togglingPlatformProviderPreview, setTogglingPlatformProviderPreview] = useState<string | null>(null);
  const [togglingBusinessId, setTogglingBusinessId] = useState<string | null>(null);
  const [businessProviderToggles, setBusinessProviderToggles] = useState<BusinessProviderToggle[]>([]);
  const [loadingBusinessProviderToggles, setLoadingBusinessProviderToggles] = useState(false);
  const [togglingBusinessProvider, setTogglingBusinessProvider] = useState<string | null>(null);
  const [loadingIntegrations, setLoadingIntegrations] = useState(false);
  const [aiWorkspaceOverview, setAiWorkspaceOverview] = useState<AiWorkspaceOverview | null>(null);
  const [loadingAiWorkspaces, setLoadingAiWorkspaces] = useState(false);
  const [togglingPlatformAi, setTogglingPlatformAi] = useState<string | null>(null);
  const [togglingPlatformAiPreview, setTogglingPlatformAiPreview] = useState<string | null>(null);
  const [togglingPlatformAiSuperadmin, setTogglingPlatformAiSuperadmin] = useState<string | null>(null);
  const [togglingPlatformAiBusinessAdmin, setTogglingPlatformAiBusinessAdmin] = useState<string | null>(null);
  const [businessAiSummary, setBusinessAiSummary] = useState<BusinessAiSummary | null>(null);
  const [loadingBusinessAiSummary, setLoadingBusinessAiSummary] = useState(false);
  const [businessAdaptiveLineage, setBusinessAdaptiveLineage] = useState<BusinessAdaptiveExecutionLineage | null>(null);
  const [loadingBusinessAdaptiveLineage, setLoadingBusinessAdaptiveLineage] = useState(false);
  const [togglingBusinessAi, setTogglingBusinessAi] = useState<string | null>(null);
  const [aiProviderTokenInputs, setAiProviderTokenInputs] = useState<Record<string, string>>({});
  const [savingAiProviderToken, setSavingAiProviderToken] = useState<string | null>(null);
  const [aiProviderTokenStatus, setAiProviderTokenStatus] = useState<Record<string, { has_token: boolean; enabled: boolean }>>({});

  // Worker oversight state
  const [workerOverview, setWorkerOverview] = useState<WorkerOverview | null>(null);
  const [loadingWorkers, setLoadingWorkers] = useState(false);
  const [workerSearchQuery, setWorkerSearchQuery] = useState('');
  const [selectedWorkerBusiness, setSelectedWorkerBusiness] = useState<WorkerBusinessStatus | null>(null);
  const [queuePauseLoading, setQueuePauseLoading] = useState(false);
  const [injectingTestTasks, setInjectingTestTasks] = useState(false);
  const [injectTestCount, setInjectTestCount] = useState<number>(3);

  // Business task management state
  const [taskStats, setTaskStats] = useState<TaskStats | null>(null);
  const [loadingTaskStats, setLoadingTaskStats] = useState(false);
  const [deletingTasks, setDeletingTasks] = useState(false);

  // Growth Engine state
  const [searchParams, setSearchParams] = useSearchParams();
  const rawGrowthView = searchParams.get('view') || 'overview';
  const growthView = !enableAdminGrowthChat && rawGrowthView === 'chat' ? 'overview' : rawGrowthView;
  const [showGrowthDropdown, setShowGrowthDropdown] = useState(false);
  const [growthRefreshKey, setGrowthRefreshKey] = useState(0);

  const GROWTH_VIEWS = [
    { id: 'overview', label: 'Overview', icon: BarChart3, description: 'Growth Scorecard' },
    { id: 'radar', label: 'Demand Radar', icon: Radar, description: 'Signal Capture' },
    { id: 'leads', label: 'Leads', icon: Users, description: 'ICP & Discovery' },
    { id: 'playbooks', label: 'Playbooks', icon: BookOpen, description: 'Messaging' },
    { id: 'artifacts', label: 'Artifacts', icon: Package, description: 'Content Factory' },
    { id: 'pipeline', label: 'Pipeline', icon: KanbanSquare, description: 'Deal Flow' },
    { id: 'lab', label: 'Experiment Lab', icon: FlaskConical, description: 'Market Simulation' },
    { id: 'chat', label: 'Agent Chat', icon: Bot, description: 'Collaborate' },
  ] as const;

  const growthViews = useMemo(
    () => (enableAdminGrowthChat ? GROWTH_VIEWS : GROWTH_VIEWS.filter((view) => view.id !== 'chat')),
    [enableAdminGrowthChat]
  );

  const currentGrowthView = growthViews.find(v => v.id === growthView) || growthViews[0];

  const setGrowthView = (viewId: string) => {
    if (!enableAdminGrowthChat && viewId === 'chat') return;
    setSearchParams({ view: viewId });
    setShowGrowthDropdown(false);
  };
  const [purgingSoftDeleted, setPurgingSoftDeleted] = useState(false);
  const [tasksList, setTasksList] = useState<AdminTask[]>([]);
  const [loadingTasks, setLoadingTasks] = useState(false);
  const [showTasksList, setShowTasksList] = useState(false);
  const [taskStatusFilter, setTaskStatusFilter] = useState<string>('');
  const [deletingTaskId, setDeletingTaskId] = useState<string | null>(null);
  const [selectedTaskIds, setSelectedTaskIds] = useState<Set<string>>(new Set());
  const [deletingSelected, setDeletingSelected] = useState(false);
  const platformModelMode = useContextStudioStore((s) => s.platformModelMode);
  const setPlatformModelMode = useContextStudioStore((s) => s.setPlatformModelMode);

  const { user, loading: authLoading, isSynced } = useAuth();
  const { addToast } = useToast();
  const { confirm } = useAppDialog();
  const location = useLocation();
  const navigate = useNavigate();
  const hasFetchedData = useRef(false);
  const businessOverlayHydratedRef = useRef<string | null>(null);
  const workerOverlayHydratedRef = useRef<string | null>(null);
  const pendingBusinessOverlayIdRef = useRef<string | null>(null);
  const pendingWorkerOverlayIdRef = useRef<string | null>(null);
  const businessOverlayStateKey = useMemo(
    () => `stimulir_overlay:admin-business:${activeTab}:${location.pathname}`,
    [activeTab, location.pathname]
  );
  const workerOverlayStateKey = useMemo(
    () => `stimulir_overlay:admin-worker:${activeTab}:${location.pathname}`,
    [activeTab, location.pathname]
  );

  // Cache superadmin verification in localStorage to prevent loading flash
  const SUPERADMIN_CACHE_KEY = 'stimulir_superadmin_verified';
  const getCachedSuperadmin = (): boolean | null => {
    try {
      const cached = localStorage.getItem(SUPERADMIN_CACHE_KEY);
      if (cached) {
        const { verified, timestamp } = JSON.parse(cached);
        // Cache valid for 24 hours
        if (verified && Date.now() - timestamp < 24 * 60 * 60 * 1000) {
          return true;
        }
      }
    } catch {}
    return null;
  };
  const cachedSuperadmin = useRef<boolean | null>(getCachedSuperadmin());

  useEffect(() => {
    if (activeTab === 'growth' && !enableAdminGrowthChat && rawGrowthView === 'chat') {
      setSearchParams({ view: 'overview' }, { replace: true });
      return;
    }
  }, [activeTab, enableAdminGrowthChat, rawGrowthView, setSearchParams]);

  useEffect(() => {
    if (tab !== activeTab) {
      navigate(`/admin/${activeTab}`, { replace: true });
    }
  }, [tab, activeTab, navigate]);

  useEffect(() => {
    if (businessOverlayHydratedRef.current === businessOverlayStateKey) return;
    const persisted = readOverlayState<{ business_id?: string }>(businessOverlayStateKey);
    pendingBusinessOverlayIdRef.current =
      typeof persisted?.business_id === 'string' && persisted.business_id.trim()
        ? persisted.business_id.trim()
        : null;
    businessOverlayHydratedRef.current = businessOverlayStateKey;
  }, [businessOverlayStateKey]);

  useEffect(() => {
    if (workerOverlayHydratedRef.current === workerOverlayStateKey) return;
    const persisted = readOverlayState<{ business_id?: string }>(workerOverlayStateKey);
    pendingWorkerOverlayIdRef.current =
      typeof persisted?.business_id === 'string' && persisted.business_id.trim()
        ? persisted.business_id.trim()
        : null;
    workerOverlayHydratedRef.current = workerOverlayStateKey;
  }, [workerOverlayStateKey]);

  useEffect(() => {
    // Don't do anything while auth is still loading or syncing
    if (authLoading || !isSynced) return;

    // Only redirect if we're certain the user is not a superadmin
    // (i.e., user exists but is_superadmin is explicitly false)
    if (!user) {
      // Clear cache on logout
      localStorage.removeItem(SUPERADMIN_CACHE_KEY);
      navigate('/');
      return;
    }

    // Check superadmin status - only redirect if explicitly not superadmin
    const isSuperadmin = (user as any).is_superadmin;
    if (isSuperadmin === false) {
      // Clear cache if not superadmin
      localStorage.removeItem(SUPERADMIN_CACHE_KEY);
      navigate('/');
      return;
    }

    // If is_superadmin is true, cache it and fetch data only once
    // This prevents duplicate fetches during auth state changes
    if (isSuperadmin === true && !hasFetchedData.current) {
      hasFetchedData.current = true;
      cachedSuperadmin.current = true;
      // Cache superadmin verification
      try {
        localStorage.setItem(SUPERADMIN_CACHE_KEY, JSON.stringify({
          verified: true,
          userId: user.id,
          timestamp: Date.now(),
        }));
      } catch {}
      fetchAdminData();
    }
  }, [user, authLoading, isSynced]);

  const fetchAdminData = async (showLoading = false) => {
    // Only show loading spinner if no cached data or explicitly requested
    if (showLoading || !stats) {
      setLoading(true);
    }
    try {
      const [statsRes, bizRes] = await Promise.all([
        apiClient.get('/api/v1/admin/stats'),
        apiClient.get('/api/v1/admin/businesses')
      ]);
      const normalizedBusinesses = (bizRes.data || []).map(normalizeBusinessSummary);
      setStats(statsRes.data);
      setBusinesses(normalizedBusinesses);
      // Cache for instant display on next visit
      try {
        sessionStorage.setItem(CACHE_KEY_STATS, JSON.stringify(statsRes.data));
        sessionStorage.setItem(CACHE_KEY_BUSINESSES, JSON.stringify(normalizedBusinesses));
      } catch { /* Ignore storage errors */ }
    } catch (error) {
      console.error('Failed to fetch admin data:', error);
      addToast('Failed to load Overlord data', 'error');
    } finally {
      setLoading(false);
    }
  };

  const fetchIntegrationData = async () => {
    setLoadingIntegrations(true);
    try {
      const [
        healthRes,
        telemetryRes,
        alertsRes,
        failuresRes,
        connectionsRes,
        platformProvidersRes,
      ] = await Promise.allSettled([
        apiClient.get('/api/v1/admin/integrations/health'),
        apiClient.get('/api/v1/admin/telemetry'),
        apiClient.get('/api/v1/admin/alerts', { params: { status: 'active' } }),
        apiClient.get('/api/v1/admin/telemetry/failures', { params: { limit: 10 } }),
        apiClient.get('/api/v1/admin/integrations'),
        apiClient.get('/api/v1/admin/integrations/providers'),
      ]);

      if (healthRes.status === 'fulfilled') {
        setIntegrationHealth(healthRes.value.data);
      } else {
        console.error('Failed to fetch integration health:', healthRes.reason);
      }
      if (telemetryRes.status === 'fulfilled') {
        setTelemetry(telemetryRes.value.data);
      } else {
        console.error('Failed to fetch integration telemetry:', telemetryRes.reason);
      }
      if (alertsRes.status === 'fulfilled') {
        setAlerts(alertsRes.value.data || []);
      } else {
        console.error('Failed to fetch integration alerts:', alertsRes.reason);
      }
      if (failuresRes.status === 'fulfilled') {
        setRecentFailures(failuresRes.value.data || []);
      } else {
        console.error('Failed to fetch integration failures:', failuresRes.reason);
      }
      if (connectionsRes.status === 'fulfilled') {
        setIntegrationConnections(connectionsRes.value.data || []);
      } else {
        console.error('Failed to fetch integration connections:', connectionsRes.reason);
      }
      if (platformProvidersRes.status === 'fulfilled') {
        setPlatformProviderToggles(platformProvidersRes.value.data || []);
      } else {
        console.error('Failed to fetch platform provider toggles:', platformProvidersRes.reason);
      }
    } catch (error) {
      console.error('Failed to fetch integration data:', error);
    } finally {
      setLoadingIntegrations(false);
    }
  };

  const fetchAiWorkspaceData = async () => {
    setLoadingAiWorkspaces(true);
    try {
      const res = await apiClient.get('/api/v1/admin/ai-workspaces/overview');
      setAiWorkspaceOverview(res.data);
    } catch (error) {
      console.error('Failed to fetch AI workspace overview:', error);
      addToast('Failed to load AI workspace controls', 'error');
    } finally {
      setLoadingAiWorkspaces(false);
    }
  };

  const fetchBusinessAiSummary = async (businessId: string) => {
    setLoadingBusinessAiSummary(true);
    try {
      const res = await apiClient.get(`/api/v1/admin/businesses/${businessId}/ai-controls/summary`);
      setBusinessAiSummary(res.data);
    } catch (error) {
      console.error('Failed to fetch business AI controls:', error);
      addToast('Failed to load business AI controls', 'error');
    } finally {
      setLoadingBusinessAiSummary(false);
    }
  };

  const fetchBusinessAdaptiveLineage = async (businessId: string) => {
    setLoadingBusinessAdaptiveLineage(true);
    try {
      const res = await apiClient.get(`/api/v1/admin/businesses/${businessId}/adaptive-execution/lineage`);
      setBusinessAdaptiveLineage(res.data);
    } catch (error) {
      console.error('Failed to fetch adaptive execution lineage:', error);
      addToast('Failed to load adaptive execution lineage', 'error');
    } finally {
      setLoadingBusinessAdaptiveLineage(false);
    }
  };

  const fetchWorkerOverview = async () => {
    setLoadingWorkers(true);
    try {
      const res = await apiClient.get('/api/v1/admin/workers/overview');
      setWorkerOverview(res.data);
      setSelectedWorkerBusiness((prev) => {
        if (!prev) return prev;
        return res.data.businesses.find((biz: WorkerBusinessStatus) => biz.business_id === prev.business_id) || prev;
      });
    } catch (error) {
      console.error('Failed to fetch worker overview:', error);
      addToast('Failed to load worker oversight', 'error');
    } finally {
      setLoadingWorkers(false);
    }
  };

  useEffect(() => {
    if (activeTab === 'integrations' && !integrationHealth) {
      fetchIntegrationData();
    }
    if (activeTab === 'ai-workspaces' && !aiWorkspaceOverview) {
      fetchAiWorkspaceData();
    }
    if (activeTab === 'workers' && !workerOverview) {
      fetchWorkerOverview();
    }
  }, [activeTab]);

  const handleAdminResync = async (biz: BusinessSummary) => {
    if (!getAdminActiveIntegrations(biz).some((item) => ACCOUNTING_PROVIDER_SET.has(item.provider))) return;
    setSyncing(true);
    try {
      // Need to get the integration ID first
      const integrationsRes = await apiClient.get('/api/v1/admin/integrations', {
        params: { business_id: biz.id }
      });
      const connection = integrationsRes.data.find(
        (i: any) => ACCOUNTING_PROVIDER_SET.has(i.provider) && i.status !== 'disconnected'
      );

      if (connection) {
        await apiClient.post(`/api/v1/admin/integrations/${connection.id}/resync`, {
          reason: 'Admin-triggered resync from Overlord dashboard'
        });
        addToast(`Sync triggered for ${biz.name}`, 'success');
        await fetchAdminData();
      }
    } catch (error: any) {
      addToast(error.response?.data?.detail || 'Failed to trigger sync', 'error');
    } finally {
      setSyncing(false);
    }
  };

  const handleAdminDisconnect = async (biz: BusinessSummary) => {
    if (!getAdminActiveIntegrations(biz).some((item) => ACCOUNTING_PROVIDER_SET.has(item.provider))) return;
    const confirmed = await confirm({
      title: 'Disconnect Integration',
      message: `Are you sure you want to disconnect ${biz.name}'s integration? This will stop all data syncing.`,
      confirmText: 'Disconnect',
      destructive: true,
    });
    if (!confirmed) return;

    try {
      const integrationsRes = await apiClient.get('/api/v1/admin/integrations', {
        params: { business_id: biz.id }
      });
      const connection = integrationsRes.data.find(
        (i: any) => ACCOUNTING_PROVIDER_SET.has(i.provider) && i.status !== 'disconnected'
      );

      if (connection) {
        await apiClient.post(`/api/v1/admin/integrations/${connection.id}/disconnect`, null, {
          params: { reason: 'Admin disconnected from Overlord dashboard' }
        });
        addToast(`Disconnected integration for ${biz.name}`, 'success');
        setSelectedBusiness(null);
        await fetchAdminData();
      }
    } catch (error: any) {
      addToast(error.response?.data?.detail || 'Failed to disconnect', 'error');
    }
  };

  const fetchBusinessProviderToggles = async (businessId: string) => {
    setLoadingBusinessProviderToggles(true);
    try {
      const res = await apiClient.get(`/api/v1/admin/businesses/${businessId}/integrations/providers`);
      setBusinessProviderToggles(res.data || []);
    } catch (error) {
      console.error('Failed to fetch business provider toggles:', error);
      addToast('Failed to load business provider toggles', 'error');
    } finally {
      setLoadingBusinessProviderToggles(false);
    }
  };

  const handleTogglePlatformProvider = async (provider: string, enabled: boolean) => {
    setTogglingPlatformProvider(provider);
    try {
      await apiClient.put(`/api/v1/admin/integrations/providers/${provider}/enabled`, { enabled });
      setPlatformProviderToggles((prev) => {
        if (prev.some((item) => item.provider === provider)) {
          return prev.map((item) => (item.provider === provider ? { ...item, enabled } : item));
        }
        return [
          ...prev,
          {
            provider,
            enabled,
            is_preview: getProviderDefaults(provider).is_preview,
            superadmin_only: getProviderDefaults(provider).superadmin_only,
          },
        ];
      });
      addToast(
        `Platform provider ${formatProviderLabel(provider)} ${enabled ? 'enabled' : 'disabled'}`,
        'success'
      );
      if (selectedBusiness) {
        await fetchBusinessProviderToggles(selectedBusiness.id);
      }
      await fetchIntegrationData();
    } catch (error: any) {
      addToast(error.response?.data?.detail || 'Failed to update platform provider toggle', 'error');
    } finally {
      setTogglingPlatformProvider(null);
    }
  };

  const handleTogglePlatformProviderPreview = async (provider: string, isPreview: boolean) => {
    setTogglingPlatformProviderPreview(provider);
    try {
      await apiClient.put(`/api/v1/admin/integrations/providers/${provider}/preview`, { is_preview: isPreview });
      setPlatformProviderToggles((prev) => {
        if (prev.some((item) => item.provider === provider)) {
          return prev.map((item) => (item.provider === provider ? { ...item, is_preview: isPreview } : item));
        }
        return [
          ...prev,
          {
            provider,
            enabled: getProviderDefaults(provider).enabled,
            is_preview: isPreview,
            superadmin_only: getProviderDefaults(provider).superadmin_only,
          },
        ];
      });
      addToast(
        `${formatProviderLabel(provider)} preview ${isPreview ? 'enabled' : 'disabled'}`,
        'success'
      );
    } catch (error: any) {
      addToast(error.response?.data?.detail || 'Failed to update provider preview state', 'error');
    } finally {
      setTogglingPlatformProviderPreview(null);
    }
  };

  const handleTogglePlatformProviderSuperadmin = async (provider: string, superadminOnly: boolean) => {
    setTogglingPlatformProvider(provider);
    try {
      await apiClient.put(`/api/v1/admin/integrations/providers/${provider}/superadmin-only`, {
        superadmin_only: superadminOnly,
      });
      setPlatformProviderToggles((prev) => {
        if (prev.some((item) => item.provider === provider)) {
          return prev.map((item) => (
            item.provider === provider ? { ...item, superadmin_only: superadminOnly } : item
          ));
        }
        return [
          ...prev,
          {
            provider,
            enabled: getProviderDefaults(provider).enabled,
            is_preview: getProviderDefaults(provider).is_preview,
            superadmin_only: superadminOnly,
          },
        ];
      });
      addToast(
        `${formatProviderLabel(provider)} ${superadminOnly ? 'restricted to superadmin' : 'available to all roles'}`,
        'success'
      );
      await fetchIntegrationData();
    } catch (error: any) {
      addToast(error.response?.data?.detail || 'Failed to update superadmin access', 'error');
    } finally {
      setTogglingPlatformProvider(null);
    }
  };

  const handleTogglePlatformAiEnabled = async (
    scope: 'workspace' | 'worker' | 'feature',
    key: string,
    enabled: boolean
  ) => {
    const toggleId = `${scope}:${key}`;
    setTogglingPlatformAi(toggleId);
    try {
      await apiClient.put(`/api/v1/admin/ai-controls/platform/${scope}/${key}/enabled`, { enabled });
      await fetchAiWorkspaceData();
      if (selectedBusiness) {
        await fetchBusinessAiSummary(selectedBusiness.id);
      }
      addToast(`${scope} ${enabled ? 'enabled' : 'disabled'}`, 'success');
    } catch (error: any) {
      addToast(error.response?.data?.detail || 'Failed to update platform AI toggle', 'error');
    } finally {
      setTogglingPlatformAi(null);
    }
  };

  const handleTogglePlatformAiPreview = async (
    scope: 'workspace' | 'worker' | 'feature',
    key: string,
    isPreview: boolean
  ) => {
    const toggleId = `${scope}:${key}`;
    setTogglingPlatformAiPreview(toggleId);
    try {
      await apiClient.put(`/api/v1/admin/ai-controls/platform/${scope}/${key}/preview`, {
        is_preview: isPreview,
      });
      await fetchAiWorkspaceData();
      if (selectedBusiness) {
        await fetchBusinessAiSummary(selectedBusiness.id);
      }
      addToast(`${scope} preview ${isPreview ? 'enabled' : 'disabled'}`, 'success');
    } catch (error: any) {
      addToast(error.response?.data?.detail || 'Failed to update preview flag', 'error');
    } finally {
      setTogglingPlatformAiPreview(null);
    }
  };

  const handleTogglePlatformAiSuperadmin = async (
    scope: 'workspace' | 'worker' | 'feature',
    key: string,
    superadminOnly: boolean
  ) => {
    const toggleId = `${scope}:${key}`;
    setTogglingPlatformAiSuperadmin(toggleId);
    try {
      await apiClient.put(`/api/v1/admin/ai-controls/platform/${scope}/${key}/superadmin-only`, {
        superadmin_only: superadminOnly,
      });
      await fetchAiWorkspaceData();
      if (selectedBusiness) {
        await fetchBusinessAiSummary(selectedBusiness.id);
      }
      addToast(
        `${scope} ${superadminOnly ? 'restricted to superadmin' : 'available to all roles'}`,
        'success'
      );
    } catch (error: any) {
      addToast(error.response?.data?.detail || 'Failed to update superadmin restriction', 'error');
    } finally {
      setTogglingPlatformAiSuperadmin(null);
    }
  };

  const handleTogglePlatformAiBusinessAdmin = async (
    scope: 'workspace' | 'worker' | 'feature',
    key: string,
    businessAdminToggleable: boolean
  ) => {
    const toggleId = `${scope}:${key}`;
    setTogglingPlatformAiBusinessAdmin(toggleId);
    try {
      await apiClient.put(`/api/v1/admin/ai-controls/platform/${scope}/${key}/business-admin-toggleable`, {
        business_admin_toggleable: businessAdminToggleable,
      });
      await fetchAiWorkspaceData();
      if (selectedBusiness) {
        await fetchBusinessAiSummary(selectedBusiness.id);
      }
      addToast(
        `Business owner control ${businessAdminToggleable ? 'enabled' : 'disabled'} for ${scope}`,
        'success'
      );
    } catch (error: any) {
      addToast(error.response?.data?.detail || 'Failed to update business owner control', 'error');
    } finally {
      setTogglingPlatformAiBusinessAdmin(null);
    }
  };

  const handleToggleBusinessAi = async (
    businessId: string,
    scope: 'workspace' | 'worker' | 'feature',
    key: string,
    enabled: boolean
  ) => {
    const toggleId = `${scope}:${key}`;
    setTogglingBusinessAi(toggleId);
    try {
      await apiClient.put(`/api/v1/admin/businesses/${businessId}/ai-controls/${scope}/${key}/enabled`, { enabled });
      await fetchBusinessAiSummary(businessId);
      await fetchAiWorkspaceData();
      await fetchAdminData();
      addToast(`${scope} updated for business`, 'success');
    } catch (error: any) {
      addToast(error.response?.data?.detail || 'Failed to update business AI access', 'error');
    } finally {
      setTogglingBusinessAi(null);
    }
  };

  const fetchAiProviderTokenStatus = async (businessId: string) => {
    try {
      const res = await apiClient.get(`/api/v1/engineering-integrations/${businessId}`);
      const rows = Array.isArray(res.data) ? res.data : [];
      const status: Record<string, { has_token: boolean; enabled: boolean }> = {};
      for (const row of rows) {
        if (row?.provider === 'anthropic' || row?.provider === 'openai_codex') {
          status[row.provider] = { has_token: Boolean(row.has_token), enabled: Boolean(row.enabled) };
        }
      }
      setAiProviderTokenStatus(status);
    } catch { /* best-effort */ }
  };

  const handleSaveAiProviderToken = async (businessId: string, provider: 'anthropic' | 'openai_codex') => {
    const token = (aiProviderTokenInputs[provider] || '').trim();
    if (!token) return;
    setSavingAiProviderToken(provider);
    try {
      await apiClient.put(`/api/v1/engineering-integrations/${businessId}/${provider}`, {
        token,
        enabled: true,
      });
      setAiProviderTokenInputs((prev) => ({ ...prev, [provider]: '' }));
      await fetchAiProviderTokenStatus(businessId);
      addToast(`${provider === 'anthropic' ? 'Anthropic' : 'OpenAI'} token saved and encrypted`, 'success');
    } catch (error: any) {
      addToast(error.response?.data?.detail || 'Failed to save token', 'error');
    } finally {
      setSavingAiProviderToken(null);
    }
  };

  const handleDisconnectAiProvider = async (businessId: string, provider: 'anthropic' | 'openai_codex') => {
    setSavingAiProviderToken(provider);
    try {
      await apiClient.put(`/api/v1/engineering-integrations/${businessId}/${provider}`, {
        token: null,
        enabled: false,
      });
      await fetchAiProviderTokenStatus(businessId);
      addToast(`${provider === 'anthropic' ? 'Anthropic' : 'OpenAI'} disconnected`, 'success');
    } catch (error: any) {
      addToast(error.response?.data?.detail || 'Failed to disconnect', 'error');
    } finally {
      setSavingAiProviderToken(null);
    }
  };

  const handleToggleBusinessIntegrationsEnabled = async (businessId: string, enabled: boolean) => {
    setTogglingBusinessId(businessId);
    try {
      await apiClient.put(`/api/v1/admin/businesses/${businessId}/integrations-enabled`, { enabled });
      setBusinesses((prev) =>
        prev.map((biz) => (biz.id === businessId ? { ...biz, integrations_enabled: enabled } : biz))
      );
      if (selectedBusiness?.id === businessId) {
        setSelectedBusiness({ ...selectedBusiness, integrations_enabled: enabled });
      }
      addToast(`Business integrations ${enabled ? 'enabled' : 'disabled'}`, 'success');
      if (selectedBusiness?.id === businessId) {
        await fetchBusinessProviderToggles(businessId);
      }
      await fetchIntegrationData();
    } catch (error: any) {
      addToast(error.response?.data?.detail || 'Failed to update business integration state', 'error');
    } finally {
      setTogglingBusinessId(null);
    }
  };

  const handleToggleBusinessProvider = async (businessId: string, provider: string, enabled: boolean) => {
    setTogglingBusinessProvider(provider);
    try {
      await apiClient.put(`/api/v1/admin/businesses/${businessId}/integrations/providers/${provider}/enabled`, { enabled });
      setBusinessProviderToggles((prev) => {
        if (prev.some((item) => item.provider === provider)) {
          return prev.map((item) => (
            item.provider === provider
              ? { ...item, business_enabled: enabled, effective_enabled: enabled && item.platform_enabled }
              : item
          ));
        }
        const platformEnabled =
          platformProviderToggleMap.get(provider)?.enabled ?? getProviderDefaults(provider).enabled;
        return [
          ...prev,
          {
            provider,
            business_enabled: enabled,
            platform_enabled: platformEnabled,
            effective_enabled: enabled && platformEnabled,
            is_preview: platformProviderToggleMap.get(provider)?.is_preview ?? getProviderDefaults(provider).is_preview,
            superadmin_only:
              platformProviderToggleMap.get(provider)?.superadmin_only ??
              getProviderDefaults(provider).superadmin_only,
          },
        ];
      });
      addToast(
        `${formatProviderLabel(provider)} ${enabled ? 'enabled' : 'disabled'} for business`,
        'success'
      );
      await fetchIntegrationData();
    } catch (error: any) {
      addToast(error.response?.data?.detail || 'Failed to update business provider toggle', 'error');
    } finally {
      setTogglingBusinessProvider(null);
    }
  };

  const handleQueuePauseToggle = async (businessId: string, pause: boolean) => {
    setQueuePauseLoading(true);
    try {
      const res = await apiClient.put(`/api/v1/admin/workers/${businessId}/queue-pause`, {
        paused: pause
      });
      addToast(pause ? 'Queue paused' : 'Queue resumed', 'success');

      setWorkerOverview((prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          businesses: prev.businesses.map((biz) =>
            biz.business_id === businessId
              ? { ...biz, queue_paused: res.data.queue_paused }
              : biz
          )
        };
      });
      setSelectedWorkerBusiness((prev) => {
        if (!prev || prev.business_id !== businessId) return prev;
        return { ...prev, queue_paused: res.data.queue_paused };
      });
      await fetchWorkerOverview();
    } catch (error: any) {
      addToast(error.response?.data?.detail || 'Failed to update queue state', 'error');
    } finally {
      setQueuePauseLoading(false);
    }
  };

  const handleInjectTestTasks = async (businessId: string, count: number = injectTestCount) => {
    setInjectingTestTasks(true);
    try {
      const res = await apiClient.post(`/api/v1/admin/workers/${businessId}/inject-test-tasks`, {
        count
      });
      addToast(`Injected ${res.data.tasks_created} test transactions`, 'success');
      // Refresh task stats and worker overview
      await fetchTaskStats(businessId);
      await fetchWorkerOverview();
    } catch (error: any) {
      addToast(error.response?.data?.detail || 'Failed to inject test tasks', 'error');
    } finally {
      setInjectingTestTasks(false);
    }
  };

  const closeWorkerPopover = () => {
    setSelectedWorkerBusiness(null);
  };

  // Fetch task stats for a business
  const fetchTaskStats = async (businessId: string) => {
    setLoadingTaskStats(true);
    try {
      const res = await apiClient.get(`/api/v1/admin/businesses/${businessId}/tasks/stats`);
      setTaskStats(res.data);
    } catch (error: any) {
      console.error('Failed to fetch task stats:', error);
      addToast('Failed to load task statistics', 'error');
    } finally {
      setLoadingTaskStats(false);
    }
  };

  const toggleBusinessTasks = async () => {
    if (!selectedBusiness) return;
    if (!showTasksList) {
      await fetchTasksList(selectedBusiness.id, taskStatusFilter || undefined);
    }
    setShowTasksList(!showTasksList);
  };

  // Bulk delete tasks for a business
  const handleBulkDeleteTasks = async (
    businessId: string,
    options: {
      taskType?: string;
      statusFilter?: string[];
      hardDelete?: boolean;
      includeResearched?: boolean;
    } = {}
  ) => {
    const confirmMsg = options.hardDelete
      ? `PERMANENTLY DELETE all tasks for this business? This cannot be undone!`
      : `Delete all tasks for this business? (Can be restored)`;

    const confirmed = await confirm({
      title: 'Delete Tasks',
      message: confirmMsg,
      destructive: true,
    });
    if (!confirmed) return;

    setDeletingTasks(true);
    try {
      const res = await apiClient.delete(`/api/v1/admin/businesses/${businessId}/tasks`, {
        data: {
          task_type: options.taskType || null,
          status_filter: options.statusFilter || null,
          hard_delete: options.hardDelete || false,
          include_researched: options.includeResearched !== false
        }
      });

      addToast(res.data.message, 'success');

      // Refresh task stats and business list
      await fetchTaskStats(businessId);
      await fetchAdminData();
      await fetchWorkerOverview();

      // Update selected business task count
      if (selectedBusiness) {
        setSelectedBusiness({
          ...selectedBusiness,
          task_count: selectedBusiness.task_count - res.data.deleted_count
        });
      }
    } catch (error: any) {
      addToast(error.response?.data?.detail || 'Failed to delete tasks', 'error');
    } finally {
      setDeletingTasks(false);
    }
  };

  const handlePurgeSoftDeletedTasks = async (businessId: string) => {
    const softDeletedCount = taskStats?.soft_deleted_count || 0;
    if (softDeletedCount === 0) return;

    const confirmMsg = `PERMANENTLY purge ${softDeletedCount} soft-deleted tasks? This cannot be undone!`;
    const confirmed = await confirm({
      title: 'Purge Soft-Deleted Tasks',
      message: confirmMsg,
      confirmText: 'Purge',
      destructive: true,
    });
    if (!confirmed) return;

    setPurgingSoftDeleted(true);
    try {
      const res = await apiClient.delete(`/api/v1/admin/businesses/${businessId}/tasks/purge-soft-deleted`);
      addToast(res.data.message || 'Soft-deleted tasks purged', 'success');
      await fetchTaskStats(businessId);
      await fetchAdminData();
      await fetchWorkerOverview();
    } catch (error: any) {
      addToast(error.response?.data?.detail || 'Failed to purge soft-deleted tasks', 'error');
    } finally {
      setPurgingSoftDeleted(false);
    }
  };

  // Fetch tasks list for a business
  const fetchTasksList = async (businessId: string, status?: string) => {
    setLoadingTasks(true);
    try {
      const params: any = { limit: 50 };
      if (status) params.status = status;
      const res = await apiClient.get(`/api/v1/admin/businesses/${businessId}/tasks`, { params });
      setTasksList(res.data);
    } catch (error: any) {
      console.error('Failed to fetch tasks:', error);
      addToast('Failed to load tasks list', 'error');
    } finally {
      setLoadingTasks(false);
    }
  };

  const openBusinessTasks = async (businessId: string) => {
    if (!showTasksList) {
      await fetchTasksList(businessId, taskStatusFilter || undefined);
    }
    setShowTasksList(true);
  };

  const closeBusinessTasks = () => {
    setShowTasksList(false);
  };

  // Delete a single task
  const handleDeleteTask = async (businessId: string, taskId: string, hardDelete: boolean = false) => {
    const confirmMsg = hardDelete
      ? 'PERMANENTLY delete this task? This cannot be undone!'
      : 'Delete this task? (Can be restored)';

    const confirmed = await confirm({
      title: hardDelete ? 'Permanently Delete Task' : 'Delete Task',
      message: confirmMsg,
      destructive: true,
    });
    if (!confirmed) return;

    setDeletingTaskId(taskId);
    try {
      await apiClient.delete(`/api/v1/admin/businesses/${businessId}/tasks/${taskId}`, {
        params: { hard_delete: hardDelete }
      });
      addToast('Task deleted successfully', 'success');

      // Refresh tasks list and stats
      await fetchTasksList(businessId, taskStatusFilter || undefined);
      await fetchTaskStats(businessId);
      await fetchAdminData();
      await fetchWorkerOverview();

      // Update selected business task count
      if (selectedBusiness) {
        setSelectedBusiness({
          ...selectedBusiness,
          task_count: selectedBusiness.task_count - 1
        });
      }
    } catch (error: any) {
      addToast(error.response?.data?.detail || 'Failed to delete task', 'error');
    } finally {
      setDeletingTaskId(null);
    }
  };

  // Delete selected tasks
  const handleDeleteSelectedTasks = async (businessId: string, hardDelete: boolean = false) => {
    if (selectedTaskIds.size === 0) return;

    const confirmMsg = hardDelete
      ? `PERMANENTLY delete ${selectedTaskIds.size} selected tasks? This cannot be undone!`
      : `Delete ${selectedTaskIds.size} selected tasks? (Can be restored)`;

    const confirmed = await confirm({
      title: hardDelete ? 'Delete Selected Tasks' : 'Delete Selected Tasks',
      message: confirmMsg,
      destructive: true,
    });
    if (!confirmed) return;

    setDeletingSelected(true);
    try {
      const selectedIds = Array.from(selectedTaskIds);
      const res = await apiClient.post(`/api/v1/admin/businesses/${businessId}/tasks/delete-selected`, {
        task_ids: selectedIds,
        hard_delete: hardDelete,
        cascade: true,
      });

      const deletedCount = Number(res.data?.deleted_count || 0);
      const skippedCount = Array.isArray(res.data?.skipped_task_ids) ? res.data.skipped_task_ids.length : 0;

      if (deletedCount > 0) {
        addToast(`Deleted ${deletedCount} tasks successfully`, 'success');
      } else {
        addToast('No eligible tasks were deleted', 'info');
      }
      if (skippedCount > 0) {
        addToast(`Skipped ${skippedCount} tasks that were no longer eligible`, 'info');
      }

      setSelectedTaskIds(new Set());
      await fetchTasksList(businessId, taskStatusFilter || undefined);
      await fetchTaskStats(businessId);
      await fetchAdminData();
      await fetchWorkerOverview();

      if (selectedBusiness && deletedCount > 0) {
        setSelectedBusiness({
          ...selectedBusiness,
          task_count: Math.max(0, selectedBusiness.task_count - deletedCount)
        });
      }
    } catch (error: any) {
      const status = Number(error?.response?.status || 0);
      const selectedIds = Array.from(selectedTaskIds);

      // Backward-compatibility fallback for older backends without delete-selected endpoint.
      if ((status === 404 || status === 405) && selectedIds.length > 0) {
        try {
          let deletedCount = 0;
          const chunkSize = 10;
          for (let i = 0; i < selectedIds.length; i += chunkSize) {
            const chunk = selectedIds.slice(i, i + chunkSize);
            const results = await Promise.allSettled(
              chunk.map((taskId) =>
                apiClient.delete(`/api/v1/admin/businesses/${businessId}/tasks/${taskId}`, {
                  params: { hard_delete: hardDelete },
                })
              )
            );
            deletedCount += results.filter((result) => result.status === 'fulfilled').length;
          }

          if (deletedCount > 0) {
            addToast(`Deleted ${deletedCount} tasks successfully`, 'success');
          } else {
            addToast('No selected tasks were deleted', 'info');
          }

          setSelectedTaskIds(new Set());
          await fetchTasksList(businessId, taskStatusFilter || undefined);
          await fetchTaskStats(businessId);
          await fetchAdminData();
          await fetchWorkerOverview();

          if (selectedBusiness && deletedCount > 0) {
            setSelectedBusiness({
              ...selectedBusiness,
              task_count: Math.max(0, selectedBusiness.task_count - deletedCount)
            });
          }
        } catch (fallbackError: any) {
          addToast(fallbackError.response?.data?.detail || 'Failed to delete selected tasks', 'error');
        }
      } else {
        addToast(error.response?.data?.detail || 'Failed to delete selected tasks', 'error');
      }
    } finally {
      setDeletingSelected(false);
    }
  };

  // Toggle task selection
  const toggleTaskSelection = (taskId: string) => {
    setSelectedTaskIds(prev => {
      const newSet = new Set(prev);
      if (newSet.has(taskId)) {
        newSet.delete(taskId);
      } else {
        newSet.add(taskId);
      }
      return newSet;
    });
  };

  // Select/deselect all tasks
  const toggleSelectAll = () => {
    if (selectedTaskIds.size === tasksList.length) {
      setSelectedTaskIds(new Set());
    } else {
      setSelectedTaskIds(new Set(tasksList.map(t => t.id)));
    }
  };

  // Fetch task stats when business detail opens
  useEffect(() => {
    if (selectedBusiness) {
      fetchTaskStats(selectedBusiness.id);
      fetchBusinessProviderToggles(selectedBusiness.id);
      fetchBusinessAiSummary(selectedBusiness.id);
      fetchBusinessAdaptiveLineage(selectedBusiness.id);
      fetchAiProviderTokenStatus(selectedBusiness.id);
      setShowTasksList(false);
      setTasksList([]);
      setTaskStatusFilter('');
      setSelectedTaskIds(new Set());
    } else {
      setTaskStats(null);
      setShowTasksList(false);
      setTasksList([]);
      setSelectedTaskIds(new Set());
      setBusinessProviderToggles([]);
      setBusinessAiSummary(null);
      setBusinessAdaptiveLineage(null);
    }
  }, [selectedBusiness?.id]);

  useEffect(() => {
    if (!selectedBusiness) return;
    const updatedBusiness = businesses.find((biz) => biz.id === selectedBusiness.id);
    if (updatedBusiness) {
      setSelectedBusiness(updatedBusiness);
    }
  }, [businesses, selectedBusiness]);

  useEffect(() => {
    const pendingId = pendingBusinessOverlayIdRef.current;
    if (!pendingId || selectedBusiness || businesses.length === 0) return;
    const match = businesses.find((biz) => biz.id === pendingId);
    if (match) {
      setSelectedBusiness(match);
      pendingBusinessOverlayIdRef.current = null;
    }
  }, [businesses, selectedBusiness]);

  useEffect(() => {
    const pendingId = pendingWorkerOverlayIdRef.current;
    const workerBusinesses = workerOverview?.businesses || [];
    if (!pendingId || selectedWorkerBusiness || workerBusinesses.length === 0) return;
    const match = workerBusinesses.find((business) => business.business_id === pendingId);
    if (match) {
      setSelectedWorkerBusiness(match);
      pendingWorkerOverlayIdRef.current = null;
    }
  }, [selectedWorkerBusiness, workerOverview?.businesses]);

  useEffect(() => {
    if (selectedBusiness) {
      writeOverlayState(businessOverlayStateKey, { business_id: selectedBusiness.id });
      return;
    }
    clearOverlayState(businessOverlayStateKey);
  }, [businessOverlayStateKey, selectedBusiness]);

  useEffect(() => {
    if (selectedWorkerBusiness) {
      writeOverlayState(workerOverlayStateKey, { business_id: selectedWorkerBusiness.business_id });
      return;
    }
    clearOverlayState(workerOverlayStateKey);
  }, [selectedWorkerBusiness, workerOverlayStateKey]);

  // Close growth dropdown when clicking outside or switching tabs
  useEffect(() => {
    if (activeTab !== 'growth') {
      setShowGrowthDropdown(false);
    }
  }, [activeTab]);

  useEffect(() => {
    const handleClickOutside = () => setShowGrowthDropdown(false);
    if (showGrowthDropdown) {
      document.addEventListener('click', handleClickOutside);
      return () => document.removeEventListener('click', handleClickOutside);
    }
  }, [showGrowthDropdown]);

  useEffect(() => {
    if (activeTab !== 'workers') {
      closeWorkerPopover();
    }
  }, [activeTab]);

  const formatTimeAgo = (dateString?: string | null) => {
    if (!dateString) return 'unknown';
    const date = new Date(dateString);
    if (Number.isNaN(date.getTime())) return 'unknown';
    const now = new Date();
    const diffMs = now.getTime() - date.getTime();
    const diffSecs = Math.floor(diffMs / 1000);
    const diffMins = Math.floor(diffSecs / 60);

    if (diffSecs < 60) return `${diffSecs}s ago`;
    if (diffMins < 60) return `${diffMins}m ago`;
    return `${Math.floor(diffMins / 60)}h ago`;
  };

  const copyToClipboard = async (value: string, label: string) => {
    try {
      await navigator.clipboard.writeText(value);
      addToast(`${label} copied`, 'success');
    } catch (error) {
      addToast(`Failed to copy ${label}`, 'error');
    }
  };

  const workerServices = workerOverview?.worker_services?.length
    ? workerOverview.worker_services
    : workerOverview
      ? [{
          name: 'research',
          running: workerOverview.worker_running,
          last_tick: workerOverview.worker_last_tick,
          last_error: workerOverview.worker_last_error
        }]
      : [];

  const runningWorkerCount = workerServices.filter((service) => service.running).length;
  const allWorkersRunning = workerServices.length > 0 && runningWorkerCount === workerServices.length;
  const someWorkersRunning = runningWorkerCount > 0 && runningWorkerCount < workerServices.length;
  const mostRecentWorkerTick = workerServices.reduce<string | null>((latest, service) => {
    if (!service.last_tick) return latest;
    if (!latest) return service.last_tick;
    return new Date(service.last_tick) > new Date(latest) ? service.last_tick : latest;
  }, null);
  const workerErrors = workerServices.filter((service) => service.last_error);

  const filteredBusinesses = businesses.filter(b =>
    b.name.toLowerCase().includes(searchQuery.toLowerCase()) ||
    b.owner_email?.toLowerCase().includes(searchQuery.toLowerCase())
  );

  const displayedPlatformProviderToggles = useMemo<PlatformProviderToggle[]>(() => {
    const byProvider = new Map(platformProviderToggles.map((item) => [item.provider, item]));
    const providers = [
      ...new Set([
        ...PROVIDER_ORDER,
        ...integrationConnections.map((connection) => connection.provider),
        ...platformProviderToggles.map((toggle) => toggle.provider),
      ]),
    ];

    return providers.map((provider) => byProvider.get(provider) || { provider, ...getProviderDefaults(provider) });
  }, [platformProviderToggles, integrationConnections]);

  const platformProviderToggleMap = useMemo(
    () => new Map(displayedPlatformProviderToggles.map((item) => [item.provider, item])),
    [displayedPlatformProviderToggles]
  );

  const selectedBusinessActiveIntegrations = useMemo(
    () => getAdminActiveIntegrations(selectedBusiness),
    [selectedBusiness]
  );
  const selectedBusinessPrimaryIntegration = selectedBusinessActiveIntegrations[0] || selectedBusiness?.integration || null;
  const selectedBusinessPrimaryAccountingIntegration =
    selectedBusinessActiveIntegrations.find((item) => ACCOUNTING_PROVIDER_SET.has(item.provider)) || null;

  const displayedBusinessProviderToggles = useMemo<BusinessProviderToggle[]>(() => {
    const byProvider = new Map(businessProviderToggles.map((item) => [item.provider, item]));
    const providers = [
      ...new Set([
        ...PROVIDER_ORDER,
        ...businessProviderToggles.map((toggle) => toggle.provider),
        ...selectedBusinessActiveIntegrations.map((integration) => integration.provider),
        ...(selectedBusinessPrimaryIntegration?.provider ? [selectedBusinessPrimaryIntegration.provider] : []),
      ]),
    ];

    return providers.map((provider) => {
      const existing = byProvider.get(provider);
      if (existing) return existing;
      const defaults = getProviderDefaults(provider);
      const platformEnabled =
        platformProviderToggleMap.get(provider)?.enabled ?? defaults.enabled;
      const platformPreview =
        platformProviderToggleMap.get(provider)?.is_preview ?? defaults.is_preview;
      const platformSuperadminOnly =
        platformProviderToggleMap.get(provider)?.superadmin_only ?? defaults.superadmin_only;
      return {
        provider,
        business_enabled: defaults.enabled,
        platform_enabled: platformEnabled,
        effective_enabled: defaults.enabled && platformEnabled,
        is_preview: platformPreview,
        superadmin_only: platformSuperadminOnly,
      };
    });
  }, [
    businessProviderToggles,
    platformProviderToggleMap,
    selectedBusinessActiveIntegrations,
    selectedBusinessPrimaryIntegration?.provider,
  ]);

  const selectedBusinessProviderGate = useMemo<BusinessProviderToggle | null>(() => {
    const provider = selectedBusinessPrimaryIntegration?.provider;
    if (!provider) return null;
    return (
      displayedBusinessProviderToggles.find((item) => item.provider === provider) || null
    );
  }, [displayedBusinessProviderToggles, selectedBusinessPrimaryIntegration?.provider]);

  const selectedBusinessIntegrationEnabled =
    !!selectedBusinessPrimaryIntegration &&
    !!selectedBusiness?.integrations_enabled &&
    (selectedBusiness?.integration?.enabled ?? true) &&
    (selectedBusinessProviderGate?.effective_enabled ?? true);

  const aiScopeGroups = useMemo(
    () => [
      {
        scope: 'workspace' as const,
        title: 'Workspaces',
        rows: withPlatformAiScopeFallback(
          'workspace',
          aiWorkspaceOverview?.workspaces || [],
          aiWorkspaceOverview?.business_count || 0,
        ),
      },
      {
        scope: 'worker' as const,
        title: 'Workers',
        rows: withPlatformAiScopeFallback(
          'worker',
          aiWorkspaceOverview?.workers || [],
          aiWorkspaceOverview?.business_count || 0,
        ),
      },
      {
        scope: 'feature' as const,
        title: 'Features',
        rows: withPlatformAiScopeFallback(
          'feature',
          aiWorkspaceOverview?.features || [],
          aiWorkspaceOverview?.business_count || 0,
        ),
      },
    ],
    [aiWorkspaceOverview]
  );

  const aiTelemetry = useMemo(() => {
    const allRows = aiScopeGroups.flatMap((group) => group.rows);
    return {
      previewControls: allRows.filter((row) => row.is_preview).length,
      superadminControls: allRows.filter((row) => row.superadmin_only).length,
    };
  }, [aiScopeGroups]);

  // Show loading state ONLY on first ever visit (no cached verification)
  // If we have cached superadmin status OR stats, skip the loading screen entirely
  const isSuperadmin = user ? (user as any).is_superadmin : undefined;
  const hasCachedVerification = cachedSuperadmin.current === true || stats !== null;

  // Only show loading if:
  // 1. No cached verification AND auth is still loading
  // 2. No cached verification AND sync not complete AND no stats
  const shouldShowLoading = !hasCachedVerification && (
    authLoading ||
    (!isSynced && !stats) ||
    (!stats && user && isSuperadmin === undefined)
  );

  const filteredWorkerBusinesses = (workerOverview?.businesses || []).filter((biz) => {
    if (!workerSearchQuery) return true;
    const query = workerSearchQuery.toLowerCase();
    return (
      biz.business_name.toLowerCase().includes(query)
      || (biz.owner_email || '').toLowerCase().includes(query)
      || biz.business_id.toLowerCase().includes(query)
    );
  });
  const totalContextPending = (workerOverview?.businesses || []).reduce((sum, biz) => sum + biz.context_pending, 0);
  const totalContextNeedsReauth = (workerOverview?.businesses || []).reduce((sum, biz) => sum + biz.context_needs_reauth, 0);

  useEffect(() => {
    // Use the same warm/tan theme tokens as Finance Ops so the Overlord header matches the app.
    document.documentElement.classList.add('finance-ops-theme');
    document.body.classList.add('finance-ops-theme');
    return () => {
      document.documentElement.classList.remove('finance-ops-theme');
      document.body.classList.remove('finance-ops-theme');
    };
  }, []);
  // Only show loading screen on FIRST EVER visit (no cached verification)
  // If user was previously verified as superadmin, skip loading entirely
  if ((loading && !stats && !hasCachedVerification) || shouldShowLoading) {
    return (
      <div className="flex items-center justify-center h-screen bg-background">
        <div className="flex flex-col items-center gap-4">
          <ShieldAlert className="w-12 h-12 text-primary animate-pulse" />
          <p className="text-muted-foreground font-mono uppercase tracking-widest text-xs">
            Initializing Overlord Access...
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="finance-ops-theme min-h-screen bg-background text-foreground">
      {/* Header */}
      <header className="sticky top-0 z-10 border-b border-border bg-card/80 px-8 py-4 backdrop-blur-xl">
        <div className="max-w-7xl mx-auto">
          <div className="flex items-center justify-between mb-4">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-accent shadow-sm ring-1 ring-primary/20">
                <StimulirLogo size={22} />
              </div>
              <h1 className="flex items-center gap-2 text-xl font-bold text-foreground">
                <span>Stimulir</span>
                <span className="rounded-lg bg-accent px-2.5 py-1 text-[13px] font-semibold text-primary ring-1 ring-primary/15">
                  Overlord
                </span>
              </h1>
            </div>

            <div className="flex items-center gap-4">
              <Link
                to={resolveBackToAppPath()}
                className="rounded-xl border border-border bg-card px-3 py-2 text-xs font-semibold text-muted-foreground transition-colors hover:bg-secondary/60 hover:text-foreground"
              >
                Back to App
              </Link>
            </div>
          </div>

          {/* Tabs */}
          <div className="-mb-px flex gap-1 border-b border-border">
            <button
              onClick={() => navigate('/admin/businesses')}
              className={cn(
                "rounded-t-lg px-4 py-2 text-sm font-medium transition-colors",
                activeTab === 'businesses'
                  ? "bg-accent text-foreground ring-1 ring-primary/25"
                  : "text-muted-foreground hover:bg-secondary/50 hover:text-foreground"
              )}
            >
              <Building2 className="w-4 h-4 inline-block mr-2" />
              Businesses
            </button>
            <button
              onClick={() => navigate('/admin/users')}
              className={cn(
                "rounded-t-lg px-4 py-2 text-sm font-medium transition-colors",
                activeTab === 'users'
                  ? "bg-accent text-foreground ring-1 ring-primary/25"
                  : "text-muted-foreground hover:bg-secondary/50 hover:text-foreground"
              )}
            >
              <Users className="w-4 h-4 inline-block mr-2" />
              Users
            </button>
            <button
              onClick={() => navigate('/admin/ai-workspaces')}
              className={cn(
                "rounded-t-lg px-4 py-2 text-sm font-medium transition-colors",
                activeTab === 'ai-workspaces'
                  ? "bg-accent text-foreground ring-1 ring-primary/25"
                  : "text-muted-foreground hover:bg-secondary/50 hover:text-foreground"
              )}
            >
              <Bot className="w-4 h-4 inline-block mr-2" />
              AI Workspaces
            </button>
            <button
              onClick={() => navigate('/admin/integrations')}
              className={cn(
                "rounded-t-lg px-4 py-2 text-sm font-medium transition-colors",
                activeTab === 'integrations'
                  ? "bg-accent text-foreground ring-1 ring-primary/25"
                  : "text-muted-foreground hover:bg-secondary/50 hover:text-foreground"
              )}
            >
              <Link2 className="w-4 h-4 inline-block mr-2" />
              Integrations
              {alerts.length > 0 && (
                <span className="ml-2 px-1.5 py-0.5 bg-red-500 text-white text-[10px] font-bold rounded-full">
                  {alerts.length}
                </span>
              )}
            </button>
            <button
              onClick={() => navigate('/admin/workers')}
              className={cn(
                "rounded-t-lg px-4 py-2 text-sm font-medium transition-colors",
                activeTab === 'workers'
                  ? "bg-accent text-foreground ring-1 ring-primary/25"
                  : "text-muted-foreground hover:bg-secondary/50 hover:text-foreground"
              )}
            >
              <Cpu className="w-4 h-4 inline-block mr-2" />
              Workers
            </button>
            <button
              onClick={() => navigate('/admin/billing')}
              className={cn(
                'rounded-t-lg px-4 py-2 text-sm font-medium transition-colors',
                activeTab === 'billing'
                  ? 'bg-accent text-foreground ring-1 ring-primary/25'
                  : 'text-muted-foreground hover:bg-secondary/50 hover:text-foreground',
              )}
            >
              <Banknote className="w-4 h-4 inline-block mr-2" />
              Billing
            </button>
            <button
              onClick={() => navigate('/admin/prompts')}
              className={cn(
                "px-4 py-2 text-sm font-medium border-b-2 transition-colors",
                activeTab === 'prompts'
                  ? "border-primary text-primary"
                  : "border-transparent text-muted-foreground hover:text-foreground"
              )}
            >
              <FileText className="w-4 h-4 inline-block mr-2" />
              Prompts
            </button>
            <button
              onClick={() => navigate('/admin/skills')}
              className={cn(
                "px-4 py-2 text-sm font-medium border-b-2 transition-colors",
                activeTab === 'skills'
                  ? "border-primary text-primary"
                  : "border-transparent text-muted-foreground hover:text-foreground"
              )}
            >
              <Zap className="w-4 h-4 inline-block mr-2" />
              Skills
            </button>
            <button
              onClick={() => navigate('/admin/traces')}
              className={cn(
                "px-4 py-2 text-sm font-medium border-b-2 transition-colors",
                activeTab === 'traces'
                  ? "border-primary text-primary"
                  : "border-transparent text-muted-foreground hover:text-foreground"
              )}
            >
              <MessageSquare className="w-4 h-4 inline-block mr-2" />
              Traces
            </button>
          </div>
        </div>
      </header>

      <main className={cn(
        "mx-auto w-full px-4 py-6 sm:px-6 lg:px-8",
        activeTab === 'growth' ? "max-w-[92rem]" : "max-w-7xl",
        activeTab === 'growth' && growthView === 'chat' ? "pb-4" : "pb-20"
      )}>
        {activeTab === 'users' && (
          <div className="space-y-8">
            <SignupRequests embedded />
            <ConsoleUsers embedded />
          </div>
        )}

        {activeTab === 'ai-workspaces' && (
          <div className="space-y-8">
            {loadingAiWorkspaces ? (
              <div className="flex items-center justify-center rounded-2xl border border-border bg-card py-14">
                <RefreshCw className="h-6 w-6 animate-spin text-muted-foreground" />
              </div>
            ) : aiWorkspaceOverview ? (
              <>
                <div className="grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-6">
                  <AdminStatCard
                    label="Businesses Anchored"
                    value={aiWorkspaceOverview.business_count}
                    icon={<Building2 className="w-5 h-5" />}
                    trend={`${aiWorkspaceOverview.business_count}`}
                    trendUp={true}
                  />
                  <AdminStatCard
                    label="Platform Workspaces On"
                    value={aiWorkspaceOverview.platform_enabled_workspaces}
                    icon={<Bot className="w-5 h-5" />}
                    trend={`${aiWorkspaceOverview.workspaces.length}`}
                    trendUp={true}
                  />
                  <AdminStatCard
                    label="Platform Workers On"
                    value={aiWorkspaceOverview.platform_enabled_workers}
                    icon={<Cpu className="w-5 h-5" />}
                    trend={`${aiWorkspaceOverview.workers.length}`}
                    trendUp={true}
                  />
                  <AdminStatCard
                    label="Platform Features On"
                    value={aiWorkspaceOverview.platform_enabled_features}
                    icon={<FlaskConical className="w-5 h-5" />}
                    trend={`${aiWorkspaceOverview.features.length}`}
                    trendUp={true}
                  />
                  <AdminStatCard
                    label="Preview Controls"
                    value={aiTelemetry.previewControls}
                    icon={<Eye className="w-5 h-5" />}
                    trend={`${aiTelemetry.previewControls}`}
                    trendUp={aiTelemetry.previewControls > 0}
                  />
                  <AdminStatCard
                    label="Superadmin Restricted"
                    value={aiTelemetry.superadminControls}
                    icon={<ShieldAlert className="w-5 h-5" />}
                    trend={`${aiTelemetry.superadminControls}`}
                    trendUp={aiTelemetry.superadminControls > 0}
                  />
                </div>

                <PlatformModelTogglesCard
                  platformModelMode={platformModelMode}
                  onChange={setPlatformModelMode}
                />

                {aiScopeGroups.map((group) => (
                  <div key={group.scope} className="bg-card border border-border rounded-2xl overflow-hidden">
                    <div className="px-6 py-4 border-b border-border">
                      <h3 className="text-sm font-bold text-muted-foreground uppercase tracking-wider">
                        Platform {group.title} Toggles
                      </h3>
                    </div>
                    <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3 p-4">
                      {group.rows.map((row) => {
                        const toggleId = `${group.scope}:${row.key}`;
                        return (
                          <div key={row.key} className="rounded-xl border border-border bg-secondary/20 px-3 py-3">
                            <div className="mb-2 flex items-center gap-2">
                              <span className="text-sm font-semibold">{row.label}</span>
                              {row.workspace ? (
                                <span className="rounded-md border border-border bg-secondary/50 px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground uppercase">
                                  {row.workspace}
                                </span>
                              ) : null}
                              {row.is_preview ? (
                                <span className="rounded-md border border-border bg-secondary/50 px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                                  Preview
                                </span>
                              ) : null}
                              {row.superadmin_only ? (
                                <span className="rounded-md border border-border bg-secondary/50 px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                                  Superadmin only
                                </span>
                              ) : null}
                              {(group.scope === 'workspace' || group.scope === 'feature') && row.business_admin_toggleable ? (
                                <span className="rounded-md border border-border bg-secondary/50 px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                                  Owner toggle
                                </span>
                              ) : null}
                            </div>
                            <p className="mb-2 text-[11px] text-muted-foreground">
                              {row.enabled_business_count}/{row.total_business_count} businesses enabled
                            </p>
                            <div className="space-y-2">
                              <div className="flex items-center justify-between">
                                <span className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
                                  Enabled
                                </span>
                                <ToggleSwitch
                                  checked={row.enabled}
                                  disabled={togglingPlatformAi === toggleId}
                                  onChange={(checked) => handleTogglePlatformAiEnabled(group.scope, row.key, checked)}
                                  ariaLabel={`Toggle ${row.label}`}
                                />
                              </div>
                              <div className="flex items-center justify-between">
                                <span className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
                                  Preview
                                </span>
                                <ToggleSwitch
                                  checked={row.is_preview}
                                  disabled={togglingPlatformAiPreview === toggleId}
                                  onChange={(checked) => handleTogglePlatformAiPreview(group.scope, row.key, checked)}
                                  ariaLabel={`Toggle preview for ${row.label}`}
                                />
                              </div>
                              <div className="flex items-center justify-between">
                                <span className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
                                  Superadmin Only
                                </span>
                                <ToggleSwitch
                                  checked={row.superadmin_only}
                                  disabled={togglingPlatformAiSuperadmin === toggleId}
                                  onChange={(checked) => handleTogglePlatformAiSuperadmin(group.scope, row.key, checked)}
                                  ariaLabel={`Toggle superadmin access for ${row.label}`}
                                />
                              </div>
                              {group.scope !== 'worker' ? (
                                <div className="flex items-center justify-between">
                                  <span className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
                                    Business Owner Toggle
                                  </span>
                                  <ToggleSwitch
                                    checked={row.business_admin_toggleable}
                                    disabled={togglingPlatformAiBusinessAdmin === toggleId}
                                    onChange={(checked) =>
                                      handleTogglePlatformAiBusinessAdmin(group.scope, row.key, checked)
                                    }
                                    ariaLabel={`Toggle business owner control for ${row.label}`}
                                  />
                                </div>
                              ) : null}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                ))}

                <div className="bg-card border border-border rounded-2xl overflow-hidden">
                  <div className="px-6 py-4 border-b border-border">
                    <h3 className="text-sm font-bold text-muted-foreground uppercase tracking-wider">
                      Per Business Access Snapshot
                    </h3>
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full">
                      <thead>
                        <tr className="bg-secondary/30 text-left text-xs font-bold text-muted-foreground uppercase tracking-wider">
                          <th className="px-6 py-3">Business</th>
                          <th className="px-6 py-3">Workspaces</th>
                          <th className="px-6 py-3">Workers</th>
                          <th className="px-6 py-3">Features</th>
                          <th className="px-6 py-3 text-right">Open</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border">
                        {businesses.map((biz) => (
                          <tr key={biz.id} className="hover:bg-secondary/10">
                            <td className="px-6 py-3">
                              <div className="font-medium">{biz.name}</div>
                              <div className="text-[10px] text-muted-foreground font-mono">{biz.id}</div>
                            </td>
                            <td className="px-6 py-3">
                              <span className="rounded-full bg-secondary px-2 py-1 text-xs font-medium">
                                {biz.active_workspace_count}
                              </span>
                            </td>
                            <td className="px-6 py-3">
                              <span className="rounded-full bg-secondary px-2 py-1 text-xs font-medium">
                                {biz.active_worker_count}
                              </span>
                            </td>
                            <td className="px-6 py-3">
                              <span className="rounded-full bg-secondary px-2 py-1 text-xs font-medium">
                                {biz.active_feature_count}
                              </span>
                            </td>
                            <td className="px-6 py-3 text-right">
                              <button
                                onClick={() => setSelectedBusiness(biz)}
                                className="inline-flex items-center gap-1 rounded-lg border border-border bg-secondary/60 px-3 py-1.5 text-xs font-medium text-muted-foreground hover:text-foreground"
                              >
                                <Settings className="h-3.5 w-3.5" />
                                Settings
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              </>
            ) : (
              <div className="rounded-2xl border border-border bg-card p-10 text-center text-muted-foreground">
                No AI workspace data available.
              </div>
            )}
          </div>
        )}

        {activeTab === 'businesses' && (
          <>
            {/* Stats Grid */}
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6 mb-10">
              <AdminStatCard
                label="Total Users"
                value={stats?.total_users || 0}
                icon={<Users className="w-5 h-5" />}
                trend="+4.2%"
                trendUp={true}
              />
              <AdminStatCard
                label="Active Businesses"
                value={stats?.total_businesses || 0}
                icon={<Building2 className="w-5 h-5" />}
                trend="+2"
                trendUp={true}
              />
              <AdminStatCard
                label="Verification Volume"
                value={stats?.total_tasks || 0}
                icon={<Activity className="w-5 h-5" />}
                trend="+18%"
                trendUp={true}
              />
              <AdminStatCard
                label="Active Today"
                value={stats?.active_users_24h || 0}
                icon={<RefreshCw className="w-5 h-5" />}
                trend="-2%"
                trendUp={false}
              />
            </div>

            {/* Business Management Table */}
            <div className="bg-card border border-border rounded-2xl overflow-hidden shadow-sm">
              <div className="px-6 py-5 border-b border-border flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                <div>
                  <h2 className="text-lg font-bold">Platform Businesses</h2>
                  <p className="mt-1 text-xs text-muted-foreground">
                    User impersonation is managed from Console Users. Business-level impersonation is disabled.
                  </p>
                </div>
                <div className="relative w-full sm:w-80">
                  <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
                  <input
                    type="text"
                    placeholder="Search by name or owner..."
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    className="w-full pl-10 pr-4 py-2 bg-secondary/50 border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                  />
                </div>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full">
                  <thead>
                    <tr className="bg-secondary/30 text-left text-xs font-bold text-muted-foreground uppercase tracking-wider">
                      <th className="px-6 py-4">Business Name</th>
                      <th className="px-6 py-4">Owner</th>
                      <th className="px-6 py-4">Integration</th>
                      <th className="px-6 py-4">Members</th>
                      <th className="px-6 py-4">Tasks</th>
                      <th className="px-6 py-4">Joined</th>
                      <th className="px-6 py-4 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {filteredBusinesses.map((biz) => (
                      <tr key={biz.id} className="hover:bg-secondary/10 transition-colors group">
                        <td className="px-6 py-4">
                          <div className="font-semibold text-foreground">{biz.name}</div>
                          <div className="text-[10px] text-muted-foreground font-mono">{biz.id}</div>
                        </td>
                        <td className="px-6 py-4">
                          <div className="text-sm">{biz.owner_email || 'N/A'}</div>
                        </td>
                        <td className="px-6 py-4">
                          {getAdminActiveIntegrations(biz).length > 0 ? (
                            <div className="flex items-center gap-3">
                              <ConnectedIntegrationStack integrations={getAdminActiveIntegrations(biz)} size="sm" />
                              <div className="flex flex-col">
                                <span className="text-xs font-medium">
                                  {getAdminActiveIntegrations(biz).length === 1
                                    ? getProfileIntegrationDisplayName(getAdminActiveIntegrations(biz)[0])
                                    : `${getAdminActiveIntegrations(biz).length} connected integrations`}
                                </span>
                                <span className="text-[10px] text-green-600 flex items-center gap-1">
                                  <CheckCircle2 className="w-3 h-3" />
                                  Connected
                                </span>
                              </div>
                            </div>
                          ) : biz.integration ? (
                            <div className="flex items-center gap-2">
                              <ProviderLogo provider={biz.integration.provider} className="h-5 w-5 object-contain" />
                              <div className="flex flex-col">
                                <span className="text-xs font-medium capitalize">
                                  {biz.integration.tenant_name || biz.integration.provider}
                                </span>
                                <span className={cn(
                                  "text-[10px] capitalize flex items-center gap-1",
                                  biz.integration.status === 'active' && "text-green-600",
                                  biz.integration.status === 'expired' && "text-yellow-600",
                                  biz.integration.status === 'error' && "text-red-600"
                                )}>
                                  {biz.integration.status === 'active' && <CheckCircle2 className="w-3 h-3" />}
                                  {biz.integration.status === 'expired' && <AlertCircle className="w-3 h-3" />}
                                  {biz.integration.status === 'error' && <XCircle className="w-3 h-3" />}
                                  {biz.integration.status}
                                </span>
                              </div>
                            </div>
                          ) : (
                            <div className="flex items-center gap-1.5 text-muted-foreground">
                              <Link2Off className="w-4 h-4" />
                              <span className="text-xs">None</span>
                            </div>
                          )}
                        </td>
                        <td className="px-6 py-4 text-sm text-center">
                          <span className="px-2 py-1 bg-secondary rounded-md font-medium">{biz.member_count}</span>
                        </td>
                        <td className="px-6 py-4 text-sm text-center">
                          <span className="px-2 py-1 bg-secondary rounded-md font-medium">{biz.task_count}</span>
                        </td>
                        <td className="px-6 py-4 text-sm text-muted-foreground">
                          {new Date(biz.created_at).toLocaleDateString()}
                        </td>
                        <td className="px-6 py-4 text-right">
                          <div className="flex justify-end gap-2">
                            <button
                              onClick={() => setSelectedBusiness(biz)}
                              className={cn(
                                "p-1.5 rounded-lg transition-colors",
                                selectedBusiness?.id === biz.id
                                  ? "bg-primary text-primary-foreground"
                                  : "text-muted-foreground hover:text-foreground hover:bg-secondary"
                              )}
                            >
                              <Settings className="w-4 h-4" />
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {filteredBusinesses.length === 0 && (
                <div className="py-20 text-center text-muted-foreground">
                  <Building2 className="w-12 h-12 mx-auto mb-4 opacity-20" />
                  <p>No businesses matching your search criteria.</p>
                </div>
              )}
            </div>
          </>
        )}

        {/* Integrations Tab Content */}
        {activeTab === 'integrations' && (
          <>
            {loadingIntegrations ? (
              <div className="flex items-center justify-center py-20">
                <div className="w-8 h-8 border-2 border-primary border-t-transparent rounded-full animate-spin" />
              </div>
            ) : (
              <>
                {/* Integration Health Stats */}
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-6 gap-4 mb-8">
                  <div className="bg-card border border-border p-5 rounded-2xl">
                    <div className="flex items-center gap-3 mb-3">
                      <div className="p-2 bg-blue-100 dark:bg-blue-900/30 rounded-lg">
                        <Link2 className="w-5 h-5 text-blue-600 dark:text-blue-400" />
                      </div>
                      <span className="text-sm font-medium text-muted-foreground">Total</span>
                    </div>
                    <p className="text-3xl font-bold">{integrationHealth?.total || 0}</p>
                  </div>

                  <div className="bg-card border border-border p-5 rounded-2xl">
                    <div className="flex items-center gap-3 mb-3">
                      <div className="p-2 bg-green-100 dark:bg-green-900/30 rounded-lg">
                        <CheckCircle2 className="w-5 h-5 text-green-600 dark:text-green-400" />
                      </div>
                      <span className="text-sm font-medium text-muted-foreground">Active</span>
                    </div>
                    <p className="text-3xl font-bold text-green-600">{integrationHealth?.by_status?.active || 0}</p>
                  </div>

                  <div className="bg-card border border-border p-5 rounded-2xl">
                    <div className="flex items-center gap-3 mb-3">
                      <div className="p-2 bg-yellow-100 dark:bg-yellow-900/30 rounded-lg">
                        <AlertCircle className="w-5 h-5 text-yellow-600 dark:text-yellow-400" />
                      </div>
                      <span className="text-sm font-medium text-muted-foreground">Expired</span>
                    </div>
                    <p className="text-3xl font-bold text-yellow-600">{integrationHealth?.by_status?.expired || 0}</p>
                  </div>

                  <div className="bg-card border border-border p-5 rounded-2xl">
                    <div className="flex items-center gap-3 mb-3">
                      <div className="p-2 bg-red-100 dark:bg-red-900/30 rounded-lg">
                        <XCircle className="w-5 h-5 text-red-600 dark:text-red-400" />
                      </div>
                      <span className="text-sm font-medium text-muted-foreground">Errors</span>
                    </div>
                    <p className="text-3xl font-bold text-red-600">{integrationHealth?.by_status?.error || 0}</p>
                  </div>

                  <div className="bg-card border border-border p-5 rounded-2xl">
                    <div className="flex items-center gap-3 mb-3">
                      <div className="p-2 bg-amber-100 dark:bg-amber-900/30 rounded-lg">
                        <Pause className="w-5 h-5 text-amber-600 dark:text-amber-400" />
                      </div>
                      <span className="text-sm font-medium text-muted-foreground">Disabled</span>
                    </div>
                    <p className="text-3xl font-bold text-amber-600">{integrationHealth?.by_status?.disabled || 0}</p>
                  </div>

                  <div className="bg-card border border-border p-5 rounded-2xl">
                    <div className="flex items-center gap-3 mb-3">
                      <div className="p-2 bg-purple-100 dark:bg-purple-900/30 rounded-lg">
                        <Activity className="w-5 h-5 text-purple-600 dark:text-purple-400" />
                      </div>
                      <span className="text-sm font-medium text-muted-foreground">Success Rate</span>
                    </div>
                    <p className="text-3xl font-bold">{telemetry?.success_rate?.toFixed(1) || 0}%</p>
                  </div>
                </div>

                {/* Provider Distribution */}
                <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 mb-8">
                  <div className="bg-card border border-border rounded-2xl p-6">
                    <h3 className="text-sm font-bold text-muted-foreground uppercase tracking-wider mb-4">
                      By Provider
                    </h3>
                    <div className="space-y-3">
                      {[
                        ...PROVIDER_ORDER.map((provider) => [provider, integrationHealth?.by_provider?.[provider] ?? 0] as const),
                        ...Object.entries(integrationHealth?.by_provider || {}).filter(
                          ([provider]) =>
                            !PROVIDER_ORDER.includes(provider as (typeof PROVIDER_ORDER)[number])
                        ),
                      ].map(([provider, count]) => {
                        const isPreviewProvider = platformProviderToggleMap.get(provider)?.is_preview ?? false;
                        const isSuperadminOnly = platformProviderToggleMap.get(provider)?.superadmin_only ?? false;
                        return (
                        <div key={provider} className="flex items-center justify-between">
                          <div className="flex items-center gap-3">
                            <ProviderLogo provider={provider} className="h-6 w-6 object-contain" />
                            <div className="flex items-center gap-2">
                              <span className={cn("font-medium", isPreviewProvider && "opacity-70 blur-[0.4px]")}>
                                {formatProviderLabel(provider)}
                              </span>
                              {isPreviewProvider ? (
                                <span className="rounded-md border border-border bg-secondary/50 px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                                  Preview
                                </span>
                              ) : null}
                              {isSuperadminOnly ? (
                                <span className="rounded-md border border-border bg-secondary/50 px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                                  Superadmin only
                                </span>
                              ) : null}
                            </div>
                          </div>
                          <span className={cn("text-lg font-bold", isPreviewProvider && "opacity-70")}>{count}</span>
                        </div>
                      )})}
                    </div>
                  </div>

                  {/* Sync Metrics */}
                  <div className="bg-card border border-border rounded-2xl p-6">
                    <h3 className="text-sm font-bold text-muted-foreground uppercase tracking-wider mb-4">
                      Sync Metrics
                    </h3>
                    <div className="space-y-4">
                      <div className="flex items-center justify-between p-3 bg-secondary/30 rounded-lg">
                        <span className="text-sm text-muted-foreground">Total Syncs</span>
                        <span className="font-bold">{telemetry?.total_syncs || 0}</span>
                      </div>
                      <div className="flex items-center justify-between p-3 bg-secondary/30 rounded-lg">
                        <span className="text-sm text-muted-foreground">Avg Duration</span>
                        <span className="font-bold">{((telemetry?.avg_duration_ms || 0) / 1000).toFixed(1)}s</span>
                      </div>
                      <div className="flex items-center justify-between p-3 bg-secondary/30 rounded-lg">
                        <span className="text-sm text-muted-foreground">Records Synced</span>
                        <span className="font-bold">{(telemetry?.records_synced || 0).toLocaleString()}</span>
                      </div>
                    </div>
                  </div>

                  {/* Active Alerts */}
                  <div className="bg-card border border-border rounded-2xl p-6">
                    <h3 className="text-sm font-bold text-muted-foreground uppercase tracking-wider mb-4 flex items-center gap-2">
                      Active Alerts
                      {alerts.length > 0 && (
                        <span className="px-2 py-0.5 bg-red-500 text-white text-xs font-bold rounded-full">
                          {alerts.length}
                        </span>
                      )}
                    </h3>
                    <div className="space-y-3 max-h-64 overflow-y-auto">
                      {alerts.slice(0, 5).map((alert) => (
                        <div
                          key={alert.id}
                          className={cn(
                            "p-3 rounded-lg border-l-4",
                            alert.severity === 'critical' && "bg-red-50 dark:bg-red-950/30 border-red-500",
                            alert.severity === 'warning' && "bg-yellow-50 dark:bg-yellow-950/30 border-yellow-500",
                            alert.severity === 'info' && "bg-blue-50 dark:bg-blue-950/30 border-blue-500"
                          )}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <div>
                              <p className="text-sm font-semibold">{alert.title}</p>
                              <p className="text-xs text-muted-foreground">{alert.business_name}</p>
                            </div>
                            <span className={cn(
                              "text-[10px] font-bold uppercase px-1.5 py-0.5 rounded",
                              alert.severity === 'critical' && "bg-red-200 text-red-800",
                              alert.severity === 'warning' && "bg-yellow-200 text-yellow-800",
                              alert.severity === 'info' && "bg-blue-200 text-blue-800"
                            )}>
                              {alert.severity}
                            </span>
                          </div>
                        </div>
                      ))}
                      {alerts.length === 0 && (
                        <div className="text-center py-8 text-muted-foreground">
                          <CheckCircle2 className="w-8 h-8 mx-auto mb-2 opacity-30" />
                          <p className="text-sm">No active alerts</p>
                        </div>
                      )}
                    </div>
                  </div>
                </div>

                {/* Platform Provider Toggles */}
                <div className="mb-8 bg-card border border-border rounded-2xl overflow-hidden">
                  <div className="px-6 py-4 border-b border-border">
                    <h3 className="text-sm font-bold text-muted-foreground uppercase tracking-wider">
                      Platform Provider Toggles
                    </h3>
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3 p-4">
                    {displayedPlatformProviderToggles.map((providerToggle) => (
                      <div
                        key={providerToggle.provider}
                        className="rounded-xl border border-border bg-secondary/20 px-3 py-3"
                      >
                        <div className="mb-2 flex items-center gap-2">
                          <ProviderLogo provider={providerToggle.provider} className="h-5 w-5 object-contain" />
                          <span className="text-sm font-semibold">{formatProviderLabel(providerToggle.provider)}</span>
                          {providerToggle.is_preview ? (
                            <span className="rounded-md border border-border bg-secondary/50 px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                              Preview
                            </span>
                          ) : null}
                          {providerToggle.superadmin_only ? (
                            <span className="rounded-md border border-border bg-secondary/50 px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                              Superadmin only
                            </span>
                          ) : null}
                        </div>
                        <div className="flex items-center justify-between mb-2">
                          <span
                            className={cn(
                              "text-[10px] font-semibold uppercase tracking-wide",
                              providerToggle.enabled ? "text-green-700" : "text-red-700"
                            )}
                          >
                            {providerToggle.enabled ? 'Enabled' : 'Disabled'}
                          </span>
                          <ToggleSwitch
                            checked={providerToggle.enabled}
                            disabled={togglingPlatformProvider === providerToggle.provider}
                            onChange={(checked) => handleTogglePlatformProvider(providerToggle.provider, checked)}
                            ariaLabel={`Toggle ${formatProviderLabel(providerToggle.provider)} at platform level`}
                          />
                        </div>
                        <div className="flex items-center justify-between">
                          <span className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
                            Preview Label
                          </span>
                          <ToggleSwitch
                            checked={providerToggle.is_preview}
                            disabled={togglingPlatformProviderPreview === providerToggle.provider}
                            onChange={(checked) => handleTogglePlatformProviderPreview(providerToggle.provider, checked)}
                            ariaLabel={`Toggle preview label for ${formatProviderLabel(providerToggle.provider)}`}
                          />
                        </div>
                        <div className="mt-2 flex items-center justify-between">
                          <span className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
                            Superadmin Only
                          </span>
                          <ToggleSwitch
                            checked={providerToggle.superadmin_only}
                            disabled={togglingPlatformProvider === providerToggle.provider}
                            onChange={(checked) => handleTogglePlatformProviderSuperadmin(providerToggle.provider, checked)}
                            ariaLabel={`Toggle superadmin-only access for ${formatProviderLabel(providerToggle.provider)}`}
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                </div>

                {/* Recent Sync Failures */}
                <div className="bg-card border border-border rounded-2xl overflow-hidden">
                  <div className="px-6 py-4 border-b border-border">
                    <h3 className="text-sm font-bold text-muted-foreground uppercase tracking-wider">
                      Recent Sync Failures
                    </h3>
                  </div>
                  <div className="divide-y divide-border">
                    {recentFailures.length > 0 ? (
                      recentFailures.map((failure) => (
                        <div key={failure.id} className="px-6 py-4 flex items-center justify-between hover:bg-secondary/10">
                          <div className="flex items-center gap-4">
                            <div className="p-2 bg-red-100 dark:bg-red-900/30 rounded-lg">
                              <XCircle className="w-4 h-4 text-red-600" />
                            </div>
                            <div>
                              <p className="font-medium">{failure.business_name}</p>
                              <p className="text-xs text-muted-foreground">
                                {failure.provider} • {failure.sync_type}
                              </p>
                            </div>
                          </div>
                          <div className="text-right">
                            <p className="text-sm text-red-600 max-w-xs truncate">{failure.error_message}</p>
                            <p className="text-xs text-muted-foreground">
                              {new Date(failure.started_at).toLocaleString()}
                            </p>
                          </div>
                        </div>
                      ))
                    ) : (
                      <div className="py-12 text-center text-muted-foreground">
                        <CheckCircle2 className="w-10 h-10 mx-auto mb-3 opacity-20" />
                        <p>No recent sync failures</p>
                      </div>
                    )}
                  </div>
                </div>

                {/* Integration Connections */}
                <div className="mt-8 bg-card border border-border rounded-2xl overflow-hidden">
                  <div className="px-6 py-4 border-b border-border flex items-center justify-between">
                    <h3 className="text-sm font-bold text-muted-foreground uppercase tracking-wider">
                      Integration Connections
                    </h3>
                    <span className="text-xs text-muted-foreground">
                      {integrationConnections.length} total
                    </span>
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full">
                      <thead>
                        <tr className="bg-secondary/30 text-left text-xs font-bold text-muted-foreground uppercase tracking-wider">
                          <th className="px-6 py-3">Business</th>
                          <th className="px-6 py-3">Provider</th>
                          <th className="px-6 py-3">Source</th>
                          <th className="px-6 py-3">Status</th>
                          <th className="px-6 py-3">Last Sync</th>
                          <th className="px-6 py-3">Scope Gates</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border">
                        {integrationConnections.map((connection) => {
                          const effectiveDisabled = !connection.effective_enabled;
                          return (
                            <tr key={connection.id} className="hover:bg-secondary/10 transition-colors">
                              <td className="px-6 py-3">
                                <div className="font-medium">{connection.business_name || 'Unknown business'}</div>
                                <div className="text-[10px] text-muted-foreground font-mono">
                                  {connection.business_profile_id}
                                </div>
                              </td>
                              <td className="px-6 py-3">
                                <div className="flex items-center gap-2">
                                  <ProviderLogo provider={connection.provider} className="h-5 w-5 object-contain" />
                                  <span className="text-sm font-medium">
                                    {connection.tenant_name || formatProviderLabel(connection.provider)}
                                  </span>
                                </div>
                              </td>
                              <td className="px-6 py-3 text-xs uppercase tracking-wide text-muted-foreground">
                                {connection.source}
                              </td>
                              <td className="px-6 py-3">
                                <span
                                  className={cn(
                                    "inline-flex items-center rounded-full px-2 py-1 text-[10px] font-semibold uppercase tracking-wide",
                                    effectiveDisabled && "bg-amber-100 text-amber-700",
                                    !effectiveDisabled && connection.status === 'active' && "bg-green-100 text-green-700",
                                    !effectiveDisabled && connection.status === 'error' && "bg-red-100 text-red-700",
                                    !effectiveDisabled && connection.status === 'expired' && "bg-yellow-100 text-yellow-700",
                                    !effectiveDisabled && !['active', 'error', 'expired'].includes(connection.status) && "bg-secondary text-muted-foreground"
                                  )}
                                >
                                  {effectiveDisabled ? 'disabled' : connection.status}
                                </span>
                              </td>
                              <td className="px-6 py-3 text-xs text-muted-foreground">
                                {connection.last_sync_at ? new Date(connection.last_sync_at).toLocaleString() : '—'}
                              </td>
                              <td className="px-6 py-3">
                                <div className="flex flex-wrap gap-1">
                                  <span className={cn(
                                    "rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide",
                                    connection.platform_provider_enabled ? "bg-green-100 text-green-700" : "bg-red-100 text-red-700"
                                  )}>
                                    Platform {connection.platform_provider_enabled ? 'On' : 'Off'}
                                  </span>
                                  <span className={cn(
                                    "rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide",
                                    connection.business_integrations_enabled ? "bg-green-100 text-green-700" : "bg-red-100 text-red-700"
                                  )}>
                                    Business {connection.business_integrations_enabled ? 'On' : 'Off'}
                                  </span>
                                  <span className={cn(
                                    "rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide",
                                    connection.business_provider_enabled ? "bg-green-100 text-green-700" : "bg-red-100 text-red-700"
                                  )}>
                                    Provider {connection.business_provider_enabled ? 'On' : 'Off'}
                                  </span>
                                  <span className={cn(
                                    "rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide",
                                    connection.enabled ? "bg-green-100 text-green-700" : "bg-red-100 text-red-700"
                                  )}>
                                    Connection {connection.enabled ? 'On' : 'Off'}
                                  </span>
                                  {connection.platform_provider_superadmin_only ? (
                                    <span className="rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide bg-secondary text-muted-foreground">
                                      Superadmin only
                                    </span>
                                  ) : null}
                                </div>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                  {integrationConnections.length === 0 && (
                    <div className="py-10 text-center text-muted-foreground">
                      <Link2Off className="w-8 h-8 mx-auto mb-2 opacity-30" />
                      <p className="text-sm">No integrations found.</p>
                    </div>
                  )}
                </div>
              </>
            )}
          </>
        )}

        {/* Workers Tab Content */}
        {activeTab === 'workers' && (
          <>
            {loadingWorkers ? (
              <div className="flex items-center justify-center py-20">
                <div className="w-8 h-8 border-2 border-primary border-t-transparent rounded-full animate-spin" />
              </div>
            ) : workerOverview ? (
              <>
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6 mb-8">
                  <div className="bg-card border border-border p-5 rounded-2xl">
                    <div className="flex items-center gap-3 mb-3">
                      <div className={cn(
                        "p-2 rounded-lg",
                        allWorkersRunning ? "bg-green-100 dark:bg-green-900/30" :
                        someWorkersRunning ? "bg-amber-100 dark:bg-amber-900/30" :
                        "bg-red-100 dark:bg-red-900/30"
                      )}>
                        <RefreshCw className={cn(
                          "w-5 h-5",
                          allWorkersRunning ? "text-green-600 dark:text-green-400" :
                          someWorkersRunning ? "text-amber-600 dark:text-amber-400" :
                          "text-red-600 dark:text-red-400"
                        )} />
                      </div>
                      <span className="text-sm font-medium text-muted-foreground">Worker Services</span>
                    </div>
                    <p className={cn(
                      "text-lg font-bold",
                      allWorkersRunning ? "text-green-600" :
                      someWorkersRunning ? "text-amber-600" :
                      "text-red-600"
                    )}>
                      {workerServices.length > 1
                        ? `${runningWorkerCount}/${workerServices.length} running`
                        : (workerServices[0]?.running ? 'Running' : 'Stopped')}
                    </p>
                    <p className="text-xs text-muted-foreground mt-1">
                      Last tick {formatTimeAgo(mostRecentWorkerTick)}
                    </p>
                  </div>

                  <div className="bg-card border border-border p-5 rounded-2xl">
                    <div className="flex items-center gap-3 mb-3">
                      <div className={cn(
                        "p-2 rounded-lg",
                        workerOverview.browser_service_ok === true ? "bg-green-100 dark:bg-green-900/30" :
                        workerOverview.browser_service_ok === false ? "bg-red-100 dark:bg-red-900/30" :
                        "bg-secondary"
                      )}>
                        <Cpu className={cn(
                          "w-5 h-5",
                          workerOverview.browser_service_ok === true ? "text-green-600 dark:text-green-400" :
                          workerOverview.browser_service_ok === false ? "text-red-600 dark:text-red-400" :
                          "text-muted-foreground"
                        )} />
                      </div>
                      <span className="text-sm font-medium text-muted-foreground">Browser Service</span>
                    </div>
                    <p className={cn(
                      "text-lg font-bold",
                      workerOverview.browser_service_ok === true ? "text-green-600" :
                      workerOverview.browser_service_ok === false ? "text-red-600" :
                      "text-muted-foreground"
                    )}>
                      {workerOverview.browser_service_url
                        ? (workerOverview.browser_service_ok ? 'Online' : 'Down')
                        : 'Local'}
                    </p>
                    <p className="text-xs text-muted-foreground mt-1 truncate">
                      {workerOverview.browser_service_url || 'Local execution'}
                    </p>
                  </div>

                  <div className="bg-card border border-border p-5 rounded-2xl">
                    <div className="flex items-center gap-3 mb-3">
                      <div className={cn(
                        "p-2 rounded-lg",
                        workerOverview.live_view_enabled ? "bg-green-100 dark:bg-green-900/30" : "bg-secondary"
                      )}>
                        <Eye className={cn(
                          "w-5 h-5",
                          workerOverview.live_view_enabled ? "text-green-600 dark:text-green-400" : "text-muted-foreground"
                        )} />
                      </div>
                      <span className="text-sm font-medium text-muted-foreground">Live View</span>
                    </div>
                    <p className={cn(
                      "text-lg font-bold",
                      workerOverview.live_view_enabled ? "text-green-600" : "text-muted-foreground"
                    )}>
                      {workerOverview.live_view_enabled ? 'Enabled' : 'Disabled'}
                    </p>
                    <p className="text-xs text-muted-foreground mt-1 truncate">
                      {workerOverview.novnc_url || 'noVNC URL not set'}
                    </p>
                  </div>

                  <div className="bg-card border border-border p-5 rounded-2xl">
                    <div className="flex items-center gap-3 mb-3">
                      <div className="p-2 bg-blue-100 dark:bg-blue-900/30 rounded-lg">
                        <Activity className="w-5 h-5 text-blue-600 dark:text-blue-400" />
                      </div>
                      <span className="text-sm font-medium text-muted-foreground">Context Requests</span>
                    </div>
                    <p className="text-lg font-bold text-blue-600">{totalContextPending}</p>
                    <p className="text-xs text-muted-foreground mt-1">
                      Needs reauth {totalContextNeedsReauth}
                    </p>
                  </div>
                </div>

                {workerErrors.length > 0 && (
                  <div className="mb-6 bg-red-50 dark:bg-red-950/30 border border-red-200 dark:border-red-900 rounded-2xl px-5 py-4">
                    <div className="flex items-start gap-3">
                      <AlertCircle className="w-5 h-5 text-red-600 mt-0.5" />
                      <div>
                        <p className="text-sm font-semibold text-red-700 dark:text-red-300">Worker Errors</p>
                        <div className="space-y-2 mt-2">
                          {workerErrors.map((service) => (
                            <div key={service.name} className="text-xs text-red-600 dark:text-red-400">
                              <span className="font-semibold uppercase text-[10px] tracking-wider">{service.name}</span>
                              <span className="mx-2 text-red-300">•</span>
                              <span>{service.last_error}</span>
                            </div>
                          ))}
                        </div>
                      </div>
                    </div>
                  </div>
                )}

                <div className="bg-card border border-border rounded-2xl overflow-hidden shadow-sm">
                  <div className="px-6 py-5 border-b border-border flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                    <h2 className="text-lg font-bold">Worker Oversight</h2>
                    <div className="relative w-full sm:w-80">
                      <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
                      <input
                        type="text"
                        placeholder="Search by name, owner, or ID..."
                        value={workerSearchQuery}
                        onChange={(e) => setWorkerSearchQuery(e.target.value)}
                        className="w-full pl-10 pr-4 py-2 bg-secondary/50 border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                      />
                    </div>
                  </div>

                  <div className="overflow-x-auto">
                    <table className="w-full">
                      <thead>
                        <tr className="bg-secondary/30 text-left text-xs font-bold text-muted-foreground uppercase tracking-wider">
                          <th className="px-6 py-4">Business</th>
                          <th className="px-6 py-4 text-center">Runnable</th>
                          <th className="px-6 py-4 text-center">Queued</th>
                          <th className="px-6 py-4 text-center">Executing</th>
                          <th className="px-6 py-4 text-center">Failed</th>
                          <th className="px-6 py-4 text-center">Researched</th>
                          <th className="px-6 py-4 text-center">Context</th>
                          <th className="px-6 py-4">Last Request</th>
                          <th className="px-6 py-4 text-right">Oversight</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border">
                        {filteredWorkerBusinesses.map((biz) => (
                            <tr key={biz.business_id} className="hover:bg-secondary/10 transition-colors group">
                              <td className="px-6 py-4">
                                <div className="flex items-center gap-2">
                                  <div className="font-semibold text-foreground">{biz.business_name}</div>
                                  {biz.queue_paused && (
                                    <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-amber-100 text-amber-700 uppercase tracking-wide">
                                      Paused
                                    </span>
                                  )}
                                </div>
                                <div className="text-[10px] text-muted-foreground">{biz.owner_email || 'No owner'}</div>
                                <div className="text-[10px] text-muted-foreground font-mono">{biz.business_id}</div>
                              </td>
                              <td className="px-6 py-4 text-center">
                                <span className={cn(
                                  "px-2 py-1 rounded-md text-xs font-medium",
                                  biz.tasks_runnable > 0 ? "bg-blue-100 text-blue-700" : "bg-secondary text-muted-foreground"
                                )}>
                                  {biz.tasks_runnable}
                                </span>
                              </td>
                              <td className="px-6 py-4 text-center">
                                <span className={cn(
                                  "px-2 py-1 rounded-md text-xs font-medium",
                                  biz.tasks_queued > 0 ? "bg-yellow-100 text-yellow-700" : "bg-secondary text-muted-foreground"
                                )}>
                                  {biz.tasks_queued}
                                </span>
                              </td>
                              <td className="px-6 py-4 text-center">
                                <span className={cn(
                                  "px-2 py-1 rounded-md text-xs font-medium",
                                  biz.tasks_executing > 0 ? "bg-green-100 text-green-700" : "bg-secondary text-muted-foreground"
                                )}>
                                  {biz.tasks_executing}
                                </span>
                              </td>
                              <td className="px-6 py-4 text-center">
                                <span className={cn(
                                  "px-2 py-1 rounded-md text-xs font-medium",
                                  biz.tasks_failed > 0 ? "bg-red-100 text-red-700" : "bg-secondary text-muted-foreground"
                                )}>
                                  {biz.tasks_failed}
                                </span>
                              </td>
                              <td className="px-6 py-4 text-center">
                                <span className={cn(
                                  "px-2 py-1 rounded-md text-xs font-medium",
                                  biz.tasks_researched > 0 ? "bg-purple-100 text-purple-700" : "bg-secondary text-muted-foreground"
                                )}>
                                  {biz.tasks_researched}
                                </span>
                              </td>
                              <td className="px-6 py-4 text-center">
                                <div className="flex items-center justify-center gap-2 text-xs">
                                  <span className={cn(
                                    "px-2 py-1 rounded-md font-medium",
                                    biz.context_pending > 0 ? "bg-blue-100 text-blue-700" : "bg-secondary text-muted-foreground"
                                  )}>
                                    {biz.context_pending} pending
                                  </span>
                                  <span className={cn(
                                    "px-2 py-1 rounded-md font-medium",
                                    biz.context_needs_reauth > 0 ? "bg-amber-100 text-amber-700" : "bg-secondary text-muted-foreground"
                                  )}>
                                    {biz.context_needs_reauth} reauth
                                  </span>
                                </div>
                              </td>
                              <td className="px-6 py-4 text-xs text-muted-foreground">
                                {biz.last_context_request_at
                                  ? new Date(biz.last_context_request_at).toLocaleString()
                                  : '—'}
                              </td>
                              <td className="px-6 py-4 text-right">
                                <div className="flex items-center justify-end gap-2">
                                  <button
                                    onClick={() => {
                                      setSelectedBusiness(null);
                                      setSelectedWorkerBusiness(biz);
                                    }}
                                    className="flex items-center gap-1.5 px-3 py-1.5 bg-secondary text-muted-foreground hover:text-foreground rounded-lg text-xs font-medium transition-all"
                                  >
                                    <Info className="w-3.5 h-3.5" />
                                    Inspect
                                  </button>
                                </div>
                              </td>
                            </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>

                  {filteredWorkerBusinesses.length === 0 && (
                    <div className="py-16 text-center text-muted-foreground">
                      <Cpu className="w-12 h-12 mx-auto mb-4 opacity-20" />
                      <p>No worker data matches your search.</p>
                    </div>
                  )}
                </div>
              </>
            ) : (
              <div className="py-20 text-center text-muted-foreground">
                <Cpu className="w-12 h-12 mx-auto mb-4 opacity-20" />
                <p>No worker overview available.</p>
              </div>
            )}
          </>
        )}

        {activeTab === 'billing' && (
          <AdminBillingPage embedded />
        )}

        {activeTab === 'prompts' && (
          <PromptsManager />
        )}

        {activeTab === 'skills' && (
          <SkillsManager />
        )}

        {activeTab === 'traces' && (
          <TracesViewer />
        )}

        {/* shared-by-growthops: keep this admin growth module render path available for fallback while GrowthOps rollout is active */}
        {activeTab === 'growth' && (
          <div className="space-y-6">
            {/* Growth Header with Dropdown */}
            <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex items-center gap-4">
                <div className="relative">
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      setShowGrowthDropdown(!showGrowthDropdown);
                    }}
                    className="flex w-full items-center gap-3 rounded-xl border border-border bg-card px-4 py-2.5 transition-colors hover:bg-secondary/50 sm:min-w-[220px]"
                  >
                    <div className="p-1.5 bg-primary/10 rounded-lg">
                      <currentGrowthView.icon className="w-4 h-4 text-primary" />
                    </div>
                    <div className="flex-1 text-left">
                      <div className="font-semibold text-sm">{currentGrowthView.label}</div>
                      <div className="text-xs text-muted-foreground">{currentGrowthView.description}</div>
                    </div>
                    <ChevronDown className={cn(
                      "w-4 h-4 text-muted-foreground transition-transform",
                      showGrowthDropdown && "rotate-180"
                    )} />
                  </button>

                  <AnimatePresence>
                    {showGrowthDropdown && (
                      <motion.div
                        initial={{ opacity: 0, y: -10 }}
                        animate={{ opacity: 1, y: 0 }}
                        exit={{ opacity: 0, y: -10 }}
                        className="absolute top-full left-0 mt-2 w-64 bg-card border border-border rounded-xl shadow-lg z-50 overflow-hidden"
                      >
                        {growthViews.map((view) => {
                          const Icon = view.icon;
                          const isActive = growthView === view.id;
                          return (
                            <button
                              key={view.id}
                              onClick={() => setGrowthView(view.id)}
                              className={cn(
                                "w-full flex items-center gap-3 px-4 py-3 text-left transition-colors",
                                isActive
                                  ? "bg-primary/10 text-primary"
                                  : "hover:bg-secondary"
                              )}
                            >
                              <Icon className="w-4 h-4" />
                              <div>
                                <div className="font-medium text-sm">{view.label}</div>
                                <div className="text-xs text-muted-foreground">{view.description}</div>
                              </div>
                              {isActive && <CheckCircle2 className="w-4 h-4 ml-auto" />}
                            </button>
                          );
                        })}
                      </motion.div>
                    )}
                  </AnimatePresence>
                </div>
              </div>
            </div>

            {/* Growth Content */}
            <AnimatePresence mode="wait">
              <motion.div
                key={growthView}
                initial={{ opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -10 }}
                transition={{ duration: 0.2 }}
              >
                {growthView === 'overview' && <GrowthOverview />}
                {growthView === 'radar' && <DemandRadar key={growthRefreshKey} />}
                {growthView === 'leads' && <LeadDiscovery />}
                {growthView === 'playbooks' && <PlaybookBuilder />}
                {growthView === 'artifacts' && <ArtifactFactory />}
                {growthView === 'pipeline' && <PipelineKanban />}
                {growthView === 'lab' && <ExperimentLab />}
                {growthView === 'chat' && <AgentChat embedded />}
              </motion.div>
            </AnimatePresence>

            {/* Floating AI Chat Button - only show when not on chat view */}
            {growthView !== 'chat' && <FloatingChatButton />}
          </div>
        )}
      </main>

      {/* Worker Oversight Popover */}
      <AnimatePresence>
        {selectedWorkerBusiness && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="fixed inset-0 z-50 bg-black/50 backdrop-blur-sm flex items-center justify-center px-4"
            onClick={closeWorkerPopover}
          >
            <motion.div
              initial={{ y: 20, opacity: 0 }}
              animate={{ y: 0, opacity: 1 }}
              exit={{ y: 20, opacity: 0 }}
              transition={{ type: 'spring', damping: 24, stiffness: 260 }}
              onClick={(e) => e.stopPropagation()}
              className="w-full max-w-xl bg-card border border-border rounded-2xl shadow-2xl overflow-hidden max-h-[85vh] flex flex-col"
            >
              <div className="px-6 py-4 border-b border-border flex items-start justify-between gap-4">
                <div>
                  <h2 className="text-lg font-bold">{selectedWorkerBusiness.business_name}</h2>
                  <div className="flex items-center gap-1 mt-0.5">
                    <p className="text-xs text-muted-foreground font-mono">{selectedWorkerBusiness.business_id}</p>
                    <button
                      onClick={() => copyToClipboard(selectedWorkerBusiness.business_id, 'Business ID')}
                      className="p-0.5 hover:bg-secondary rounded transition-colors"
                      title="Copy Business ID"
                    >
                      <Copy className="w-3 h-3 text-muted-foreground hover:text-foreground" />
                    </button>
                  </div>
                  <div className="flex items-center gap-1 mt-0.5">
                    <p className="text-xs text-muted-foreground">{selectedWorkerBusiness.owner_email || 'No owner email'}</p>
                    {selectedWorkerBusiness.owner_email && (
                      <button
                        onClick={() => copyToClipboard(selectedWorkerBusiness.owner_email!, 'Owner email')}
                        className="p-0.5 hover:bg-secondary rounded transition-colors"
                        title="Copy Owner Email"
                      >
                        <Copy className="w-3 h-3 text-muted-foreground hover:text-foreground" />
                      </button>
                    )}
                  </div>
                </div>
                <button
                  onClick={closeWorkerPopover}
                  className="p-2 hover:bg-secondary rounded-lg transition-colors"
                >
                  <X className="w-5 h-5 text-muted-foreground" />
                </button>
              </div>

              <div className="flex-1 overflow-y-auto p-6 space-y-6">
                <div>
                  <h3 className="text-xs font-bold text-muted-foreground uppercase tracking-wider mb-3">
                    Live View
                  </h3>
                  <div className="p-3 bg-secondary/30 rounded-xl text-xs text-muted-foreground">
                    Live view is disabled in Overlord.
                  </div>
                </div>

                <div>
                  <h3 className="text-xs font-bold text-muted-foreground uppercase tracking-wider mb-3">
                    Worker Actions
                  </h3>
                  <div className="flex items-center gap-2">
                    <button
                      onClick={() => handleQueuePauseToggle(
                        selectedWorkerBusiness.business_id,
                        !selectedWorkerBusiness.queue_paused
                      )}
                      disabled={queuePauseLoading}
                      className={cn(
                        "flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg text-xs font-semibold transition-colors disabled:opacity-50",
                        selectedWorkerBusiness.queue_paused
                          ? "bg-emerald-100 text-emerald-700 hover:bg-emerald-200"
                          : "bg-amber-100 text-amber-700 hover:bg-amber-200"
                      )}
                    >
                      {queuePauseLoading ? (
                        <RefreshCw className="w-4 h-4 animate-spin" />
                      ) : selectedWorkerBusiness.queue_paused ? (
                        <Play className="w-4 h-4" />
                      ) : (
                        <Pause className="w-4 h-4" />
                      )}
                      {selectedWorkerBusiness.queue_paused ? 'Resume' : 'Pause'}
                    </button>
                    <div className="flex items-center gap-1">
                      <button
                        onClick={() => handleInjectTestTasks(selectedWorkerBusiness.business_id)}
                        disabled={injectingTestTasks}
                        title={`Inject ${injectTestCount} test task${injectTestCount === 1 ? '' : 's'}`}
                        className="flex items-center justify-center gap-1.5 px-3 py-2 bg-violet-100 text-violet-700 hover:bg-violet-200 rounded-lg text-xs font-semibold transition-colors disabled:opacity-50"
                      >
                        {injectingTestTasks ? (
                          <RefreshCw className="w-4 h-4 animate-spin" />
                        ) : (
                          <FlaskConical className="w-4 h-4" />
                        )}
                        {injectingTestTasks ? 'Injecting...' : 'Inject'}
                      </button>
                      <select
                        value={injectTestCount}
                        onChange={(e) => setInjectTestCount(Number(e.target.value))}
                        disabled={injectingTestTasks}
                        className="h-8 px-2 bg-violet-100 text-violet-700 rounded-lg text-xs font-semibold border-0 focus:ring-2 focus:ring-violet-300 disabled:opacity-50 cursor-pointer"
                      >
                        {[1, 2, 3, 5, 10].map((n) => (
                          <option key={n} value={n}>
                            {n}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>
                </div>
              </div>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Business Settings Popover */}
      <AnimatePresence>
        {selectedBusiness && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="fixed inset-0 z-50 bg-black/50 backdrop-blur-sm flex items-center justify-center px-4"
            onClick={() => setSelectedBusiness(null)}
          >
            <motion.div
              initial={{ y: 20, opacity: 0 }}
              animate={{ y: 0, opacity: 1 }}
              exit={{ y: 20, opacity: 0 }}
              transition={{ type: 'spring', damping: 24, stiffness: 260 }}
              onClick={(e) => e.stopPropagation()}
              className="w-full max-w-3xl bg-card border border-border rounded-2xl shadow-2xl overflow-hidden max-h-[90vh] flex flex-col"
            >
              {/* Panel Header */}
              <div className="sticky top-0 bg-card border-b border-border px-6 py-4 flex items-center justify-between z-10">
                <div>
                  <h2 className="text-lg font-bold">{selectedBusiness.name}</h2>
                  <p className="text-xs text-muted-foreground font-mono">{selectedBusiness.id}</p>
                </div>
                <button
                  onClick={() => setSelectedBusiness(null)}
                  className="p-2 hover:bg-secondary rounded-lg transition-colors"
                >
                  <X className="w-5 h-5 text-muted-foreground" />
                </button>
              </div>

              <div className="flex-1 overflow-y-auto p-6 space-y-6">
                {/* Business Info */}
                <div className="space-y-3">
                  <h3 className="text-xs font-bold text-muted-foreground uppercase tracking-wider">
                    Business Details
                  </h3>
                  <div className="space-y-2">
                    <div className="flex items-center gap-3 p-3 bg-secondary/30 rounded-lg">
                      <Mail className="w-4 h-4 text-muted-foreground" />
                      <div>
                        <p className="text-xs text-muted-foreground">Owner</p>
                        <p className="text-sm font-medium">{selectedBusiness.owner_email || 'N/A'}</p>
                      </div>
                    </div>
                    <div className="flex items-center gap-3 p-3 bg-secondary/30 rounded-lg">
                      <Users className="w-4 h-4 text-muted-foreground" />
                      <div>
                        <p className="text-xs text-muted-foreground">Team Members</p>
                        <p className="text-sm font-medium">{selectedBusiness.member_count}</p>
                      </div>
                    </div>
                    <div className="flex items-center gap-3 p-3 bg-secondary/30 rounded-lg">
                      <FileText className="w-4 h-4 text-muted-foreground" />
                      <div>
                        <p className="text-xs text-muted-foreground">Total Tasks</p>
                        <p className="text-sm font-medium">{selectedBusiness.task_count}</p>
                      </div>
                    </div>

                    <div className="flex items-center gap-3 p-3 bg-secondary/30 rounded-lg">
                      <Calendar className="w-4 h-4 text-muted-foreground" />
                      <div>
                        <p className="text-xs text-muted-foreground">Joined</p>
                        <p className="text-sm font-medium">{new Date(selectedBusiness.created_at).toLocaleDateString()}</p>
                      </div>
                    </div>
                    <div className="grid grid-cols-3 gap-2">
                      <div className="rounded-lg border border-border bg-secondary/20 p-2 text-center">
                        <p className="text-[10px] uppercase tracking-wide text-muted-foreground">Workspaces</p>
                        <p className="text-sm font-semibold">
                          {businessAiSummary?.active_workspace_count ?? selectedBusiness.active_workspace_count}
                        </p>
                      </div>
                      <div className="rounded-lg border border-border bg-secondary/20 p-2 text-center">
                        <p className="text-[10px] uppercase tracking-wide text-muted-foreground">Workers</p>
                        <p className="text-sm font-semibold">
                          {businessAiSummary?.active_worker_count ?? selectedBusiness.active_worker_count}
                        </p>
                      </div>
                      <div className="rounded-lg border border-border bg-secondary/20 p-2 text-center">
                        <p className="text-[10px] uppercase tracking-wide text-muted-foreground">Features</p>
                        <p className="text-sm font-semibold">
                          {businessAiSummary?.active_feature_count ?? selectedBusiness.active_feature_count}
                        </p>
                      </div>
                    </div>
                  </div>
                </div>

                {/* Integration Controls */}
                <div className="space-y-3">
                  <h3 className="text-xs font-bold text-muted-foreground uppercase tracking-wider">
                    Integration Controls
                  </h3>
                  <div className="flex items-center justify-between gap-3 p-3 bg-secondary/30 rounded-lg border border-border">
                    <div>
                      <p className="text-xs text-muted-foreground uppercase tracking-wide">Business Master Switch</p>
                      <p className="text-sm font-medium">Gate all providers for this business</p>
                    </div>
                    <div className="flex items-center gap-2">
                      <span
                        className={cn(
                          "text-[10px] font-semibold uppercase tracking-wide",
                          selectedBusiness.integrations_enabled ? "text-green-700" : "text-red-700"
                        )}
                      >
                        {selectedBusiness.integrations_enabled ? 'On' : 'Off'}
                      </span>
                      <ToggleSwitch
                        checked={selectedBusiness.integrations_enabled}
                        disabled={togglingBusinessId === selectedBusiness.id}
                        onChange={(checked) => handleToggleBusinessIntegrationsEnabled(selectedBusiness.id, checked)}
                        ariaLabel={`Toggle integrations for ${selectedBusiness.name}`}
                      />
                    </div>
                  </div>

                  {selectedBusinessPrimaryIntegration ? (
                    <div className={cn(
                      "p-4 rounded-xl border-2",
                      !selectedBusinessIntegrationEnabled
                        ? "bg-amber-50 border-amber-200 dark:bg-amber-950/30 dark:border-amber-800"
                        : selectedBusinessPrimaryIntegration.status === 'active'
                        ? "bg-green-50 border-green-200 dark:bg-green-950/30 dark:border-green-800"
                        : selectedBusinessPrimaryIntegration.status === 'expired'
                          ? "bg-yellow-50 border-yellow-200 dark:bg-yellow-950/30 dark:border-yellow-800"
                          : "bg-red-50 border-red-200 dark:bg-red-950/30 dark:border-red-800"
                    )}>
                      <div className="flex items-center gap-3 mb-3">
                        {selectedBusinessActiveIntegrations.length > 0 ? (
                          <ConnectedIntegrationStack integrations={selectedBusinessActiveIntegrations} />
                        ) : (
                          <div className="w-12 h-12 rounded-xl border border-border bg-secondary/20 flex items-center justify-center">
                            <ProviderLogo provider={selectedBusinessPrimaryIntegration.provider} className="h-8 w-8 object-contain" />
                          </div>
                        )}
                        <div>
                          <p className="font-bold">
                            {selectedBusinessActiveIntegrations.length > 1
                              ? `${selectedBusinessActiveIntegrations.length} connected integrations`
                              : getProfileIntegrationDisplayName(selectedBusinessPrimaryIntegration)}
                          </p>
                          <p className={cn(
                            "text-sm flex items-center gap-1",
                            !selectedBusinessIntegrationEnabled && "text-amber-700",
                            selectedBusinessIntegrationEnabled && selectedBusinessPrimaryIntegration.status === 'active' && "text-green-700",
                            selectedBusinessIntegrationEnabled && selectedBusinessPrimaryIntegration.status === 'expired' && "text-yellow-700",
                            selectedBusinessIntegrationEnabled && selectedBusinessPrimaryIntegration.status === 'error' && "text-red-700"
                          )}>
                            {!selectedBusinessIntegrationEnabled ? (
                              <Pause className="w-4 h-4" />
                            ) : null}
                            {selectedBusinessIntegrationEnabled && selectedBusinessPrimaryIntegration.status === 'active' && <CheckCircle2 className="w-4 h-4" />}
                            {selectedBusinessIntegrationEnabled && selectedBusinessPrimaryIntegration.status === 'expired' && <AlertCircle className="w-4 h-4" />}
                            {selectedBusinessIntegrationEnabled && selectedBusinessPrimaryIntegration.status === 'error' && <XCircle className="w-4 h-4" />}
                            <span className={cn(selectedBusinessActiveIntegrations.length > 1 ? '' : 'capitalize')}>
                              {!selectedBusinessIntegrationEnabled
                                ? 'disabled'
                                : selectedBusinessActiveIntegrations.length > 1
                                  ? 'Connected'
                                  : selectedBusinessPrimaryIntegration.status}
                            </span>
                          </p>
                        </div>
                      </div>

                      {selectedBusinessPrimaryIntegration.last_sync_at && (
                        <p className="text-xs text-muted-foreground flex items-center gap-1 mb-4">
                          <Clock className="w-3 h-3" />
                          Last sync: {new Date(selectedBusinessPrimaryIntegration.last_sync_at).toLocaleString()}
                        </p>
                      )}

                      {/* Admin Actions */}
                      <div className="space-y-2">
                        <button
                          onClick={() => handleAdminResync(selectedBusiness)}
                          disabled={
                            syncing ||
                            !selectedBusinessPrimaryAccountingIntegration ||
                            !selectedBusinessIntegrationEnabled
                          }
                          className="w-full flex items-center justify-center gap-2 px-4 py-2.5 bg-primary text-primary-foreground rounded-lg font-medium hover:opacity-90 disabled:opacity-50"
                        >
                          <RefreshCw className={cn("w-4 h-4", syncing && "animate-spin")} />
                          {syncing ? 'Syncing...' : 'Force Resync'}
                        </button>
                        <button
                          onClick={() => handleAdminDisconnect(selectedBusiness)}
                          disabled={!selectedBusinessPrimaryAccountingIntegration}
                          className="w-full flex items-center justify-center gap-2 px-4 py-2.5 bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400 rounded-lg font-medium hover:bg-red-200 dark:hover:bg-red-900/50"
                        >
                          <Trash2 className="w-4 h-4" />
                          Force Disconnect
                        </button>
                      </div>
                    </div>
                  ) : (
                    <div className="p-4 bg-secondary/30 rounded-xl border border-dashed border-border text-center">
                      <Link2Off className="w-8 h-8 mx-auto mb-2 text-muted-foreground/40" />
                      <p className="text-sm text-muted-foreground">No integration connected</p>
                    </div>
                  )}

                  <div className="rounded-xl border border-border bg-secondary/10 p-3">
                    <p className="mb-3 text-xs font-bold uppercase tracking-wider text-muted-foreground">
                      Per-Provider Toggles
                    </p>
                    {loadingBusinessProviderToggles ? (
                      <div className="py-4 text-center">
                        <RefreshCw className="mx-auto h-4 w-4 animate-spin text-muted-foreground" />
                      </div>
                    ) : (
                      <div className="space-y-2">
                        {displayedBusinessProviderToggles.map((providerToggle) => {
                          const isAiProvider = providerToggle.provider === 'anthropic' || providerToggle.provider === 'openai';
                          const aiKey = providerToggle.provider === 'anthropic' ? 'anthropic' : providerToggle.provider === 'openai' ? 'openai_codex' : null;
                          const aiStatus = aiKey ? aiProviderTokenStatus[aiKey] : null;
                          const aiConnected = Boolean(aiStatus?.has_token && aiStatus?.enabled);
                          const aiSaving = aiKey ? savingAiProviderToken === aiKey : false;
                          return (
                          <div
                            key={providerToggle.provider}
                            className="rounded-lg border border-border/60 bg-card/50 px-3 py-2"
                          >
                            <div className="flex items-center justify-between">
                            <div className="flex items-center gap-2">
                              <ProviderLogo provider={providerToggle.provider} className="h-5 w-5 object-contain" />
                              <div>
                                <p className="text-sm font-medium flex items-center gap-2">
                                  <span>{formatProviderLabel(providerToggle.provider)}</span>
                                  {providerToggle.is_preview ? (
                                    <span className="rounded-md border border-border bg-secondary/50 px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                                      Preview
                                    </span>
                                  ) : null}
                                  {providerToggle.superadmin_only ? (
                                    <span className="rounded-md border border-border bg-secondary/50 px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                                      Superadmin only
                                    </span>
                                  ) : null}
                                  {isAiProvider && aiConnected ? (
                                    <span className="rounded-md border border-emerald-200 bg-emerald-100/60 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700">
                                      Token
                                    </span>
                                  ) : null}
                                </p>
                                <p className={cn(
                                  "text-[10px] uppercase tracking-wide",
                                  providerToggle.effective_enabled ? "text-green-700" : "text-amber-700"
                                )}>
                                  {providerToggle.superadmin_only
                                    ? 'superadmin only'
                                    : providerToggle.platform_enabled
                                      ? (providerToggle.business_enabled ? 'enabled' : 'disabled by business')
                                      : 'disabled by platform'}
                                </p>
                              </div>
                            </div>
                            <ToggleSwitch
                              checked={providerToggle.effective_enabled}
                              disabled={
                                togglingBusinessProvider === providerToggle.provider ||
                                !providerToggle.platform_enabled ||
                                !selectedBusiness.integrations_enabled
                              }
                              onChange={(checked) =>
                                handleToggleBusinessProvider(selectedBusiness.id, providerToggle.provider, checked)
                              }
                              ariaLabel={`Toggle ${formatProviderLabel(providerToggle.provider)} for ${selectedBusiness.name}`}
                            />
                            </div>
                            {isAiProvider && aiKey && (
                              <div className="mt-2 border-t border-border/40 pt-2">
                                {aiConnected ? (
                                  <div className="flex items-center justify-between">
                                    <p className="text-[11px] text-emerald-700">
                                      Encrypted token stored for cloud execution
                                    </p>
                                    <button
                                      type="button"
                                      onClick={() => selectedBusiness && handleDisconnectAiProvider(selectedBusiness.id, aiKey as 'anthropic' | 'openai_codex')}
                                      disabled={aiSaving}
                                      className="text-[10px] text-red-600 hover:underline disabled:opacity-50"
                                    >
                                      Remove token
                                    </button>
                                  </div>
                                ) : (
                                  <div className="flex items-center gap-2">
                                    <input
                                      type="password"
                                      value={aiProviderTokenInputs[aiKey] || ''}
                                      onChange={(e) => setAiProviderTokenInputs((prev) => ({ ...prev, [aiKey]: e.target.value }))}
                                      placeholder={aiKey === 'anthropic' ? 'sk-ant-... or OAuth token' : 'sk-... or OAuth token'}
                                      className="flex-1 rounded-md border border-border bg-background px-2 py-1 text-[11px] font-mono placeholder:text-muted-foreground/50 focus:outline-none focus:ring-1 focus:ring-primary/40"
                                    />
                                    <button
                                      type="button"
                                      onClick={() => selectedBusiness && handleSaveAiProviderToken(selectedBusiness.id, aiKey as 'anthropic' | 'openai_codex')}
                                      disabled={aiSaving || !(aiProviderTokenInputs[aiKey] || '').trim()}
                                      className="shrink-0 rounded-md bg-primary px-2.5 py-1 text-[11px] font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50"
                                    >
                                      {aiSaving ? '...' : 'Save'}
                                    </button>
                                  </div>
                                )}
                              </div>
                            )}
                          </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                </div>

                <div className="space-y-3">
                  <h3 className="text-xs font-bold text-muted-foreground uppercase tracking-wider">
                    Platform Model Toggles
                  </h3>
                  <PlatformModelTogglesCard
                    compact
                    title="Platform Model Toggles"
                    platformModelMode={platformModelMode}
                    onChange={setPlatformModelMode}
                  />
                </div>

                {/* AI Access Controls */}
                <div className="space-y-3">
                  <h3 className="text-xs font-bold text-muted-foreground uppercase tracking-wider">
                    AI Access Controls
                  </h3>
                  {loadingBusinessAiSummary ? (
                    <div className="py-6 text-center rounded-xl border border-border bg-secondary/10">
                      <RefreshCw className="mx-auto h-4 w-4 animate-spin text-muted-foreground" />
                    </div>
                  ) : businessAiSummary ? (
                    <div className="space-y-3">
                      {[
                        { scope: 'workspace' as const, title: 'Workspaces', rows: businessAiSummary.workspaces },
                        { scope: 'worker' as const, title: 'Workers', rows: businessAiSummary.workers },
                        { scope: 'feature' as const, title: 'Features', rows: businessAiSummary.features },
                      ].map((group) => (
                        <div key={group.scope} className="rounded-xl border border-border bg-secondary/10 p-3">
                          <p className="mb-2 text-[11px] font-bold uppercase tracking-wider text-muted-foreground">
                            {group.title}
                          </p>
                          <div className="space-y-2">
                            {group.rows.map((row) => {
                              const toggleId = `${group.scope}:${row.key}`;
                              return (
                                <div
                                  key={row.key}
                                  className="flex items-center justify-between rounded-lg border border-border/60 bg-card/50 px-3 py-2"
                                >
                                  <div>
                                    <p className="text-sm font-medium flex items-center gap-2">
                                      <span>{row.label}</span>
                                      {row.workspace ? (
                                        <span className="rounded-md border border-border bg-secondary/50 px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground uppercase">
                                          {row.workspace}
                                        </span>
                                      ) : null}
                                      {row.is_preview ? (
                                        <span className="rounded-md border border-border bg-secondary/50 px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                                          Preview
                                        </span>
                                      ) : null}
                                      {row.superadmin_only ? (
                                        <span className="rounded-md border border-border bg-secondary/50 px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                                          Superadmin only
                                        </span>
                                      ) : null}
                                      {(group.scope === 'workspace' || group.scope === 'feature') && row.business_admin_toggleable ? (
                                        <span className="rounded-md border border-border bg-secondary/50 px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                                          Owner toggle
                                        </span>
                                      ) : null}
                                    </p>
                                    <p
                                      className={cn(
                                        "text-[10px] uppercase tracking-wide",
                                        row.effective_enabled ? "text-green-700" : "text-amber-700"
                                      )}
                                    >
                                      {row.effective_enabled
                                        ? 'enabled'
                                        : row.business_admin_toggleable
                                          ? row.business_enabled
                                            ? 'enabled'
                                            : 'not enabled for business'
                                          : row.platform_enabled
                                            ? 'disabled by business'
                                            : 'disabled by platform'}
                                    </p>
                                  </div>
                                  <ToggleSwitch
                                    checked={row.effective_enabled}
                                    disabled={togglingBusinessAi === toggleId}
                                    onChange={(checked) =>
                                      handleToggleBusinessAi(selectedBusiness.id, group.scope, row.key, checked)
                                    }
                                    ariaLabel={`Toggle ${row.label} for ${selectedBusiness.name}`}
                                  />
                                </div>
                              );
                            })}
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="rounded-xl border border-dashed border-border p-3 text-xs text-muted-foreground">
                      No AI control summary available
                    </div>
                  )}
                </div>

                <div className="space-y-3">
                  <h3 className="text-xs font-bold text-muted-foreground uppercase tracking-wider">
                    Adaptive Execution Lineage
                  </h3>
                  <AdaptiveExecutionLineageCard
                    data={businessAdaptiveLineage}
                    loading={loadingBusinessAdaptiveLineage}
                  />
                </div>

                {/* Task Management */}
                <div className="space-y-3">
                  <h3 className="text-xs font-bold text-muted-foreground uppercase tracking-wider">
                    Task Management
                  </h3>
                  {loadingTaskStats ? (
                    <div className="p-4 bg-secondary/30 rounded-xl text-center">
                      <RefreshCw className="w-5 h-5 mx-auto animate-spin text-muted-foreground" />
                      <p className="text-xs text-muted-foreground mt-2">Loading task stats...</p>
                    </div>
                  ) : taskStats ? (
                    <div className="space-y-3">
                      <div className="p-4 bg-secondary/30 rounded-xl space-y-3">
                        <div className="flex items-center justify-between">
                          <span className="text-sm text-muted-foreground">Total Tasks</span>
                          <span className="font-bold text-lg">{taskStats.total_tasks}</span>
                        </div>

                        {Object.keys(taskStats.by_status).length > 0 && (
                          <div className="pt-2 border-t border-border/50">
                            <p className="text-xs text-muted-foreground mb-2">By Status:</p>
                            <div className="flex flex-wrap gap-2">
                              {Object.entries(taskStats.by_status).map(([status, count]) => (
                                <span
                                  key={status}
                                  className={cn(
                                    "px-2 py-1 text-xs rounded-full font-medium",
                                    status === 'pending' && "bg-yellow-100 text-yellow-700",
                                    status === 'approved' && "bg-green-100 text-green-700",
                                    status === 'rejected' && "bg-red-100 text-red-700",
                                    status === 'needs_context' && "bg-blue-100 text-blue-700",
                                    status === 'leased' && "bg-purple-100 text-purple-700",
                                    status === 'failed' && "bg-rose-100 text-rose-700",
                                    !['pending', 'approved', 'rejected', 'needs_context', 'leased', 'failed'].includes(status) && "bg-gray-100 text-gray-700"
                                  )}
                                >
                                  {status}: {count}
                                </span>
                              ))}
                            </div>
                          </div>
                        )}

                        <div className="pt-2 border-t border-border/50 flex items-center justify-between">
                          <span className="text-xs text-muted-foreground">Researched</span>
                          <span className="text-sm font-medium text-purple-600">{taskStats.researched_count}</span>
                        </div>

                        {taskStats.soft_deleted_count > 0 && (
                          <div className="pt-2 border-t border-border/50 space-y-2">
                            <div className="flex items-center justify-between">
                              <span className="text-xs text-muted-foreground">Soft Deleted</span>
                              <span className="text-sm font-medium text-gray-500">{taskStats.soft_deleted_count}</span>
                            </div>
                            <button
                              onClick={() => handlePurgeSoftDeletedTasks(selectedBusiness.id)}
                              disabled={purgingSoftDeleted}
                              className="w-full flex items-center justify-center gap-2 px-3 py-2 bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400 rounded-lg text-xs font-medium hover:bg-red-200 dark:hover:bg-red-900/50 disabled:opacity-50"
                            >
                              <XCircle className={cn("w-3.5 h-3.5", purgingSoftDeleted && "animate-spin")} />
                              {purgingSoftDeleted ? 'Purging...' : `Purge Soft Deleted (${taskStats.soft_deleted_count})`}
                            </button>
                            <p className="text-[10px] text-muted-foreground text-center">
                              Purge permanently removes soft-deleted tasks and related logs.
                            </p>
                          </div>
                        )}
                      </div>

                      {taskStats.total_tasks > 0 && (
                        <div className="space-y-2">
                          <button
                            onClick={toggleBusinessTasks}
                            className="w-full flex items-center justify-center gap-2 px-4 py-2.5 bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400 rounded-lg font-medium hover:bg-blue-200 dark:hover:bg-blue-900/50"
                          >
                            <Eye className="w-4 h-4" />
                            {showTasksList ? 'Hide Tasks' : 'View Individual Tasks'}
                          </button>

                          {showTasksList && (
                            <div className="border border-border rounded-lg overflow-hidden">
                              <div className="p-2 bg-secondary/30 border-b border-border space-y-2">
                                <select
                                  value={taskStatusFilter}
                                  onChange={(e) => {
                                    setTaskStatusFilter(e.target.value);
                                    setSelectedTaskIds(new Set());
                                    fetchTasksList(selectedBusiness.id, e.target.value || undefined);
                                  }}
                                  className="w-full px-2 py-1 text-xs bg-background border border-border rounded"
                                >
                                  <option value="">All statuses</option>
                                  <option value="pending">Pending</option>
                                  <option value="approved">Approved</option>
                                  <option value="rejected">Rejected</option>
                                  <option value="leased">Leased</option>
                                  <option value="needs_context">Needs Context</option>
                                  <option value="bookkeeping">Bookkeeping</option>
                                  <option value="completed">Completed</option>
                                  <option value="booked">Booked</option>
                                  <option value="failed">Failed</option>
                                </select>

                                {tasksList.length > 0 && (
                                  <div className="flex items-center justify-between">
                                    <label className="flex items-center gap-2 cursor-pointer">
                                      <input
                                        type="checkbox"
                                        checked={selectedTaskIds.size === tasksList.length && tasksList.length > 0}
                                        onChange={toggleSelectAll}
                                        className="w-3.5 h-3.5 rounded border-border text-primary focus:ring-primary"
                                      />
                                      <span className="text-xs text-muted-foreground">Select all</span>
                                    </label>
                                    {selectedTaskIds.size > 0 && (
                                      <span className="text-xs font-medium text-primary">
                                        {selectedTaskIds.size} selected
                                      </span>
                                    )}
                                  </div>
                                )}
                              </div>

                              {selectedTaskIds.size > 0 && selectedBusiness && (
                                <div className="p-2 bg-primary/5 border-b border-primary/20 flex items-center gap-2">
                                  <button
                                    onClick={() => handleDeleteSelectedTasks(selectedBusiness.id, false)}
                                    disabled={deletingSelected}
                                    className="flex-1 flex items-center justify-center gap-1 px-2 py-1.5 bg-amber-100 text-amber-700 rounded text-xs font-medium hover:bg-amber-200 disabled:opacity-50"
                                  >
                                    <Trash2 className={cn("w-3 h-3", deletingSelected && "animate-spin")} />
                                    Soft Delete
                                  </button>
                                  <button
                                    onClick={() => handleDeleteSelectedTasks(selectedBusiness.id, true)}
                                    disabled={deletingSelected}
                                    className="flex-1 flex items-center justify-center gap-1 px-2 py-1.5 bg-red-100 text-red-700 rounded text-xs font-medium hover:bg-red-200 disabled:opacity-50"
                                  >
                                    <XCircle className={cn("w-3 h-3", deletingSelected && "animate-spin")} />
                                    Delete Forever
                                  </button>
                                </div>
                              )}

                              <div className="max-h-64 overflow-y-auto">
                                {loadingTasks ? (
                                  <div className="p-4 text-center">
                                    <RefreshCw className="w-4 h-4 mx-auto animate-spin text-muted-foreground" />
                                  </div>
                                ) : tasksList.length > 0 ? (
                                  <div className="divide-y divide-border">
                                    {tasksList.map((task) => (
                                      <div
                                        key={task.id}
                                        className={cn(
                                          "p-2 hover:bg-secondary/20 flex items-start gap-2",
                                          selectedTaskIds.has(task.id) && "bg-primary/5"
                                        )}
                                      >
                                        <input
                                          type="checkbox"
                                          checked={selectedTaskIds.has(task.id)}
                                          onChange={() => toggleTaskSelection(task.id)}
                                          className="mt-1 w-3.5 h-3.5 rounded border-border text-primary focus:ring-primary cursor-pointer"
                                        />
                                        <div className="flex-1 min-w-0">
                                          <p className="text-xs font-medium truncate" title={task.summary}>
                                            {task.summary}
                                          </p>
                                          <div className="flex items-center gap-2 mt-1">
                                            <span className={cn(
                                              "px-1.5 py-0.5 text-[10px] rounded font-medium",
                                              task.status === 'pending' && "bg-yellow-100 text-yellow-700",
                                              task.status === 'approved' && "bg-green-100 text-green-700",
                                              task.status === 'rejected' && "bg-red-100 text-red-700",
                                              task.status === 'leased' && "bg-purple-100 text-purple-700",
                                              task.status === 'needs_context' && "bg-blue-100 text-blue-700",
                                              task.status === 'failed' && "bg-rose-100 text-rose-700",
                                              !['pending', 'approved', 'rejected', 'leased', 'needs_context', 'failed'].includes(task.status) && "bg-gray-100 text-gray-700"
                                            )}>
                                              {task.status}
                                            </span>
                                            <span className="text-[10px] text-muted-foreground">
                                              {task.confidence_score !== null ? `${Math.round(task.confidence_score * 100)}%` : 'N/A'}
                                            </span>
                                            {task.attempt_count > 0 && (
                                              <span className="text-[10px] text-purple-600">
                                                R×{task.attempt_count}
                                              </span>
                                            )}
                                          </div>
                                          {task.last_error && (
                                            <details className="mt-1">
                                              <summary className="text-[10px] text-red-600 cursor-pointer">
                                                Last error
                                              </summary>
                                              <div className="text-[10px] text-red-700 whitespace-pre-wrap break-words">
                                                {task.last_error}
                                              </div>
                                              {task.last_error_step && (
                                                <div className="text-[10px] text-red-500">
                                                  Step: {task.last_error_step}
                                                </div>
                                              )}
                                              {task.last_error_at && (
                                                <div className="text-[10px] text-red-500">
                                                  At: {new Date(task.last_error_at).toLocaleString()}
                                                </div>
                                              )}
                                              {task.last_error_trace && (
                                                <pre className="mt-1 max-h-32 overflow-y-auto text-[10px] text-red-700 whitespace-pre-wrap break-words bg-red-50 dark:bg-red-900/20 p-1 rounded">
                                                  {task.last_error_trace}
                                                </pre>
                                              )}
                                            </details>
                                          )}
                                        </div>
                                        <div className="flex items-center gap-1">
                                          <button
                                            onClick={() => handleDeleteTask(selectedBusiness.id, task.id, false)}
                                            disabled={deletingTaskId === task.id}
                                            className="p-1 hover:bg-amber-100 rounded text-amber-600 disabled:opacity-50"
                                            title="Soft delete"
                                          >
                                            <Trash2 className={cn("w-3 h-3", deletingTaskId === task.id && "animate-spin")} />
                                          </button>
                                          <button
                                            onClick={() => handleDeleteTask(selectedBusiness.id, task.id, true)}
                                            disabled={deletingTaskId === task.id}
                                            className="p-1 hover:bg-red-100 rounded text-red-600 disabled:opacity-50"
                                            title="Permanent delete"
                                          >
                                            <XCircle className={cn("w-3 h-3", deletingTaskId === task.id && "animate-spin")} />
                                          </button>
                                        </div>
                                      </div>
                                    ))}
                                  </div>
                                ) : (
                                  <div className="p-4 text-center text-xs text-muted-foreground">
                                    No tasks found
                                  </div>
                                )}
                              </div>
                            </div>
                          )}

                          <div className="pt-2 border-t border-border/50">
                            <p className="text-[10px] text-muted-foreground mb-2 text-center font-medium">Bulk Actions</p>
                            <button
                              onClick={() => handleBulkDeleteTasks(selectedBusiness.id, { hardDelete: false })}
                              disabled={deletingTasks}
                              className="w-full flex items-center justify-center gap-2 px-4 py-2.5 bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400 rounded-lg font-medium hover:bg-amber-200 dark:hover:bg-amber-900/50 disabled:opacity-50"
                            >
                              <Trash2 className={cn("w-4 h-4", deletingTasks && "animate-spin")} />
                              {deletingTasks ? 'Deleting...' : `Soft Delete All (${taskStats.total_tasks})`}
                            </button>

                            <button
                              onClick={() => handleBulkDeleteTasks(selectedBusiness.id, { hardDelete: true })}
                              disabled={deletingTasks}
                              className="w-full flex items-center justify-center gap-2 px-4 py-2.5 mt-2 bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400 rounded-lg font-medium hover:bg-red-200 dark:hover:bg-red-900/50 disabled:opacity-50"
                            >
                              <XCircle className={cn("w-4 h-4", deletingTasks && "animate-spin")} />
                              {deletingTasks ? 'Deleting...' : 'PERMANENTLY Delete All'}
                            </button>

                            <p className="text-[10px] text-muted-foreground text-center mt-2">
                              Soft delete can be restored. Permanent delete cannot be undone.
                            </p>
                          </div>
                        </div>
                      )}
                    </div>
                  ) : (
                    <div className="p-4 bg-secondary/30 rounded-xl text-center">
                      <FileText className="w-6 h-6 mx-auto mb-2 text-muted-foreground/40" />
                      <p className="text-xs text-muted-foreground">No task data available</p>
                    </div>
                  )}
                </div>
              </div>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

function AdminStatCard({ label, value, icon, trend, trendUp }: {
  label: string;
  value: string | number;
  icon: React.ReactNode;
  trend: string;
  trendUp: boolean;
}) {
  return (
    <div className="bg-card border border-border p-6 rounded-2xl">
      <div className="flex items-center justify-between mb-4">
        <div className="p-2 bg-secondary rounded-lg text-muted-foreground">
          {icon}
        </div>
        <div className={cn(
          "flex items-center gap-0.5 text-xs font-bold px-2 py-1 rounded-full",
          trendUp ? "bg-green-100 text-green-700" : "bg-red-100 text-red-700"
        )}>
          {trendUp ? <ArrowUpRight className="w-3 h-3" /> : <ArrowDownRight className="w-3 h-3" />}
          {trend}
        </div>
      </div>
      <div className="text-3xl font-bold mb-1">{value}</div>
      <p className="text-sm text-muted-foreground font-medium">{label}</p>
    </div>
  );
}

function ToggleSwitch({
  checked,
  onChange,
  disabled = false,
  ariaLabel,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  disabled?: boolean;
  ariaLabel: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={ariaLabel}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        "inline-flex h-5 w-9 items-center rounded-full border transition-colors disabled:cursor-not-allowed disabled:opacity-50",
        checked ? "border-primary bg-primary/80" : "border-border bg-muted"
      )}
    >
      <span
        className={cn(
          "h-4 w-4 rounded-full bg-background shadow-sm transition-transform",
          checked ? "translate-x-4" : "translate-x-0.5"
        )}
      />
    </button>
  );
}
