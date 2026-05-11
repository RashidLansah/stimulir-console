import React, { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import { cn } from '@/lib/utils';
import { BusinessProfile } from './BusinessProfileCard';
import apiClient from '@/lib/api/client';
import { useToast } from '@/components/ui/toaster';
import { useAppDialog } from '@/components/ui/app-dialog';
import { Badge } from '@/components/ui/badge';
import { PreviewIndicator } from '@/components/ui/preview-indicator';
import { useAuth } from '@/lib/auth/auth-context';
import {
  agentPingChatApi,
  type AgentPingMessage,
  type AgentPingSession,
  type ChannelIdentitiesResponse,
  type SlackInstallStartResponse,
  type SlackInstallation,
  type WhatsAppChannelStatus,
} from '@/lib/api/agent-ping-chat';
import {
  CommunicationProviderLogo,
  getCommunicationConnectLink,
  getCommunicationProviderIdentity,
  getCommunicationProviderMeta,
  getOrderedCommunicationProviders,
  type CommunicationProvider,
} from '@/lib/integrations/communication';
import { StimulirLogo } from '@/components/brand/StimulirLogo';
import { usePlaidConnect } from '@/hooks/usePlaidConnect';
import {
  resolveBusinessProfileIntegrationVisibility,
  resolveBusinessProfileVisibility,
} from './integration-visibility';
import { MFASetup } from '@/components/auth/MFASetup';
import {
  X,
  Save,
  Building2,
  Settings2,
  Users,
  Trash2,
  ChevronRight,
  ChevronDown,
  AlertCircle,
  Mail,
  UserPlus,
  Link2,
  Link2Off,
  Copy,
  RefreshCw,
  Zap,
  Clock,
  KeyRound,
  MessageSquare,
  SendHorizontal,
  ShieldCheck,
} from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import QRCode from 'qrcode';
import {
  FinanceOAuthConnection,
  LedgerAccountRecord,
  LedgerLiquiditySourceRecord,
  LedgerOverview,
  LedgerJournalEntryRecord,
  LedgerJournalProposalRecord,
  LedgerSourceObjectRecord,
  LedgerTaxCodeRecord,
  LedgerVatPeriodRecord,
  LedgerVatReturnRecord,
  PROVIDER_ICONS,
  getProviderIcon,
  Integration,
  Provider,
} from '@/lib/types/integration';
import { getToolsIntendedForOpsDomain, type IntendedToolTag, type OpsDomain } from '@/lib/context-studio/intended-tools';
import { googleWorkspaceApi } from '@/lib/api/google-workspace';
import {
  describeGoogleWorkspaceConnection,
  extractApiErrorDetail,
  googleWorkspaceMissingCapabilityLabels,
} from '@/lib/integrations/google-workspace-ui';
import { storeReturnTo } from '@/lib/navigation/continuity';
import { useScopeStore } from '@/lib/stores/scope-store';
import { useIsMobile } from '@/lib/hooks/useIsMobile';
import {
  OAUTH_EVENT_KEY,
  isFreshOAuthEvent,
  markOAuthEventHandled,
  readLastHandledOAuthEventId,
  readOAuthEvent,
  readLatestOAuthEvent,
  type OAuthEventPayload,
} from '@/lib/integrations/oauth-events';
import {
  connectIntegrationViaCapability,
  connectMailOAuthViaCapability,
  disconnectIntegrationViaCapability,
  disconnectMailOAuthViaCapability,
  renewIntegrationConsentViaCapability,
  resyncIntegrationViaCapability,
  updateIntegrationSettingsViaCapability,
} from '@/lib/api/integrations';
import {
  deleteByokProviderKey,
  getByokKeys,
  listLicenses,
  rotateLicenseKey,
  storeByokKeys,
  type AllowedProvider,
  type ByokMetadata,
  type License,
  type LicenseSecretResponse,
} from '@/lib/api/licenses';
import { readTutorModePreference, writeTutorModePreference } from '@/lib/voice/tutor-mode-preference';
import { buildBusinessProfileIndustryOptions, normalizeBusinessProfileIndustry } from './business-profile-industry';

type McpProvider = 'github_mcp' | 'linear_mcp' | 'notion_mcp' | 'google_workspace';
type MailProvider = 'gmail' | 'outlook';
type BusinessOpsProvider = 'attio' | 'stripe';
type AuditMode = 'timeline' | 'retro_video';
type BusinessProfileEditorTab = 'general' | 'vendors' | 'workflows' | 'team' | 'integrations' | 'api-keys';
type LegacyBusinessProfileEditorTab = BusinessProfileEditorTab | 'patterns' | 'memory';
const WORKSPACE_AUDIT_FEATURE_KEY = 'workspace_audit';

function normalizeBusinessProfileEditorTab(tab?: LegacyBusinessProfileEditorTab | null): BusinessProfileEditorTab {
  if (tab === 'patterns' || tab === 'memory') return 'general';
  return tab ?? 'general';
}

interface AuditSettingsPayload {
  finance_mode: AuditMode;
  growth_mode: AuditMode;
}

interface MailOAuthStatus {
  status: string;
  connected_email?: string | null;
  owner_user_id?: string | null;
  owner_email?: string | null;
  ownership_scope?: 'user' | 'business' | string;
}

interface CommunicationInboxState {
  provider: CommunicationProvider;
  sessionKey: string | null;
}

interface PreparedSlackInstallLink {
  url: string;
  createdAt: number;
}

interface McpConfig {
  provider: string;
  enabled: boolean;
  has_token: boolean;
  connected?: boolean;
  ready?: boolean;
  connection_scope?: string | null;
  connected_email?: string | null;
  scope_metadata_available?: boolean;
  missing_scopes?: string[];
  auth_type: string;
  config: Record<string, any>;
  last_validated_at?: string | null;
  last_error?: string | null;
  updated_at?: string | null;
}

type LedgerDrilldownKey =
  | 'accounts'
  | 'liquiditySources'
  | 'taxCodes'
  | 'journals'
  | 'pendingProposals'
  | 'vatPeriods'
  | 'draftVatReturns'
  | 'sourceObjects'
  | 'proposals';

type LedgerDrilldownItemsMap = {
  accounts: LedgerAccountRecord[];
  liquiditySources: LedgerLiquiditySourceRecord[];
  taxCodes: LedgerTaxCodeRecord[];
  journals: LedgerJournalEntryRecord[];
  pendingProposals: LedgerJournalProposalRecord[];
  vatPeriods: LedgerVatPeriodRecord[];
  draftVatReturns: LedgerVatReturnRecord[];
  sourceObjects: LedgerSourceObjectRecord[];
  proposals: LedgerJournalProposalRecord[];
};

interface PlatformProviderToggleState {
  provider: string;
  enabled: boolean;
  is_preview: boolean;
  superadmin_only: boolean;
}

interface BusinessAiWorkspaceToggleState {
  scope: 'workspace' | 'worker' | 'feature';
  key: string;
  label: string;
  workspace?: 'finance' | 'engineering' | 'growth' | 'legal' | null;
  business_enabled: boolean;
  platform_enabled: boolean;
  effective_enabled: boolean;
  is_preview: boolean;
  superadmin_only: boolean;
  business_admin_toggleable: boolean;
  accessible: boolean;
}

interface BusinessAiAccessState {
  business_profile_id: string;
  is_superadmin: boolean;
  default_workspace: 'finance' | 'engineering' | 'growth' | 'legal' | null;
  available_workspaces: Array<'finance' | 'engineering' | 'growth' | 'legal'>;
  workspaces: BusinessAiWorkspaceToggleState[];
  workers: BusinessAiWorkspaceToggleState[];
  features: BusinessAiWorkspaceToggleState[];
}

interface ProfileFormState {
  name: string;
  industry: string;
  metadata: {
    size?: string;
    location?: string;
    [key: string]: any;
  };
  vendor_patterns: Record<string, string | object>;
  approval_workflows: {
    threshold?: number;
    requires_mfa?: boolean;
    requires_approval?: boolean;
    govern_mode_enabled?: boolean;
    approvers?: string[];
    auto_approve_categories?: string[];
    [key: string]: any;
  };
}

function sortJsonValue(value: any): any {
  if (Array.isArray(value)) {
    return value.map(sortJsonValue);
  }
  if (value && typeof value === 'object') {
    return Object.keys(value)
      .sort()
      .reduce<Record<string, any>>((acc, key) => {
        acc[key] = sortJsonValue(value[key]);
        return acc;
      }, {});
  }
  return value;
}

function buildProfileFormState(profile?: BusinessProfile | null): ProfileFormState {
  return {
    name: profile?.name || '',
    industry: normalizeBusinessProfileIndustry(profile?.industry),
    metadata: sortJsonValue(profile?.metadata || { size: '', location: '' }),
    vendor_patterns: sortJsonValue(profile?.vendor_patterns || {}),
    approval_workflows: sortJsonValue({
      threshold: 1000,
      requires_mfa: false,
      requires_approval: true,
      govern_mode_enabled: false,
      ...(profile?.approval_workflows || {}),
    }),
  };
}

async function writeTextToClipboard(text: string): Promise<void> {
  if (typeof window !== 'undefined' && window.electron?.writeClipboardText) {
    await window.electron.writeClipboardText(text);
    return;
  }
  if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }
  throw new Error('Clipboard is unavailable in this environment.');
}

function openExternalChatLink(url: string): void {
  if (typeof window === 'undefined') return;
  try {
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.target = '_blank';
    anchor.rel = 'noopener noreferrer';
    anchor.click();
  } catch (error) {
    console.warn('Failed to open communication connect link:', error);
  }
}

function CommunicationLinkQr({
  url,
  alt,
  caption,
}: {
  url: string;
  alt: string;
  caption: string;
}) {
  const [dataUrl, setDataUrl] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    QRCode.toDataURL(url, { margin: 1, width: 220 })
      .then((nextUrl: string) => {
        if (!cancelled) setDataUrl(nextUrl);
      })
      .catch((error: unknown) => {
        console.error('Failed to generate communication link QR:', error);
        if (!cancelled) setDataUrl(null);
      });
    return () => {
      cancelled = true;
    };
  }, [url]);

  return (
    <div className="flex flex-col items-center rounded-xl border border-border bg-background p-3">
      {dataUrl ? (
        <img
          src={dataUrl}
          alt={alt}
          className="h-44 w-44 rounded-lg border border-border bg-white object-contain"
        />
      ) : (
        <div className="flex h-44 w-44 items-center justify-center rounded-lg border border-dashed border-border bg-card text-xs text-muted-foreground">
          Generating QR...
        </div>
      )}
      <p className="mt-2 max-w-[14rem] text-center text-[11px] text-muted-foreground">{caption}</p>
    </div>
  );
}

function SettingToggle({
  checked,
  onClick,
  disabled = false,
  ariaLabel,
}: {
  checked: boolean;
  onClick: () => void;
  disabled?: boolean;
  ariaLabel: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className={cn(
        'relative inline-flex h-7 w-12 shrink-0 rounded-full transition-colors',
        checked ? 'bg-primary' : 'bg-secondary',
        disabled ? 'cursor-not-allowed opacity-60' : 'cursor-pointer'
      )}
      aria-pressed={checked}
      aria-label={ariaLabel}
    >
      <span
        className={cn(
          'absolute top-1 h-5 w-5 rounded-full bg-white shadow transition-transform',
          checked ? 'translate-x-6' : 'translate-x-1'
        )}
      />
    </button>
  );
}

const ACCOUNTING_PROVIDER_META: Record<string, { blurb: string }> = {
  xero: { blurb: 'Bank feeds, bills and invoices' },
  quickbooks: { blurb: 'Banking, bills and invoices' },
  free_agent: { blurb: 'Transactions, bills and expenses' },
  truelayer: { blurb: 'Open banking bank feeds and consented account access' },
  plaid: { blurb: 'Open banking via Plaid Link' },
};

const BANK_SYNC_OPTIONS = [
  { value: 'manual', label: 'Manual only' },
  { value: 'weekly', label: 'Weekly' },
  { value: 'twice_weekly', label: 'Twice weekly' },
] as const;
const TRUELAYER_RENEWAL_PROMPT_DAYS = 14;

const MAIL_PROVIDER_META: Record<MailProvider, { label: string; blurb: string; preview: boolean }> = {
  gmail: { label: 'Gmail', blurb: 'Mailbox sync, attachment capture and ingestion triggers', preview: false },
  outlook: { label: 'Outlook', blurb: 'Mailbox sync, attachment capture and ingestion triggers', preview: true },
};
const MAIL_OAUTH_RECENT_OUTCOME_MS = 15_000;
const HYBRIE_PROVIDER_ORDER: AllowedProvider[] = ['openai', 'anthropic', 'gemini'];
const HYBRIE_PROVIDER_META: Record<AllowedProvider, { label: string; placeholder: string }> = {
  openai: { label: 'OpenAI', placeholder: 'sk-...' },
  anthropic: { label: 'Anthropic', placeholder: 'sk-ant-...' },
  gemini: { label: 'Google Gemini', placeholder: 'AIza...' },
};
const EMPTY_HYBRIE_PROVIDER_KEYS: Record<AllowedProvider, string> = {
  openai: '',
  anthropic: '',
  gemini: '',
};

function isMailProvider(value: string): value is MailProvider {
  return value === 'gmail' || value === 'outlook';
}

function isMcpProvider(value: string): value is McpProvider {
  return value === 'github_mcp' || value === 'linear_mcp' || value === 'notion_mcp' || value === 'google_workspace';
}

function mcpProviderToToolTag(provider: McpProvider): IntendedToolTag {
  if (provider === 'github_mcp') return 'github';
  if (provider === 'linear_mcp') return 'linear';
  if (provider === 'google_workspace') return 'google_workspace';
  return 'notion';
}

function closePopupSafely(popup: Window | null | undefined) {
  if (!popup) return;
  try {
    popup.close();
  } catch {
    // ignore
  }
}

function isPopupClosed(popup: Window | null | undefined): boolean {
  if (!popup) return true;
  try {
    return popup.closed;
  } catch {
    // Cross-origin popup state can be unavailable under COOP/COEP.
    return false;
  }
}

const BUSINESS_OPS_PROVIDER_META: Record<
  BusinessOpsProvider,
  { label: string; blurb: string; preview: boolean; enabled: boolean; slot: 'crm' | 'revenue'; slotLabel: string }
> = {
  attio: {
    label: 'Attio',
    blurb: 'Business CRM workspace sync for customer context and operating signals',
    preview: false,
    enabled: true,
    slot: 'crm',
    slotLabel: 'CRM',
  },
  stripe: {
    label: 'Stripe',
    blurb: 'Business billing and payments context via Stripe Connect OAuth',
    preview: true,
    enabled: true,
    slot: 'revenue',
    slotLabel: 'Revenue',
  },
};

const LEDGER_SECTION_META: Record<
  LedgerDrilldownKey,
  {
    label: string;
    title: string;
    emptyText: string;
    endpoint: string;
    params?: Record<string, string | number>;
  }
> = {
  accounts: {
    label: 'Accounts',
    title: 'Ledger Accounts',
    emptyText: 'No ledger accounts available yet.',
    endpoint: '/api/v1/ledger/accounts',
  },
  liquiditySources: {
    label: 'Liquidity Sources',
    title: 'Linked Bank and Clearing Sources',
    emptyText: 'No linked bank or clearing sources are available yet.',
    endpoint: '/api/v1/ledger/liquidity-sources',
  },
  taxCodes: {
    label: 'Tax Codes',
    title: 'Tax Codes',
    emptyText: 'No tax codes available yet.',
    endpoint: '/api/v1/ledger/tax-codes',
  },
  journals: {
    label: 'Journals',
    title: 'Journal Entries',
    emptyText: 'No journal entries have been posted yet.',
    endpoint: '/api/v1/ledger/journal-entries',
    params: { limit: 50 },
  },
  pendingProposals: {
    label: 'Pending Review',
    title: 'Pending Journal Proposals',
    emptyText: 'No journal proposals are waiting for review.',
    endpoint: '/api/v1/ledger/journal-proposals',
    params: { status: 'pending' },
  },
  vatPeriods: {
    label: 'VAT Periods',
    title: 'VAT Periods',
    emptyText: 'No VAT periods available yet.',
    endpoint: '/api/v1/ledger/vat-periods',
  },
  draftVatReturns: {
    label: 'Draft VAT Returns',
    title: 'Draft VAT Returns',
    emptyText: 'No draft VAT returns available yet.',
    endpoint: '/api/v1/ledger/vat-returns',
    params: { status: 'draft', limit: 50 },
  },
  sourceObjects: {
    label: 'Source Objects',
    title: 'Source Objects',
    emptyText: 'No source objects have been ingested yet.',
    endpoint: '/api/v1/ledger/source-objects',
    params: { limit: 50 },
  },
  proposals: {
    label: 'Proposals',
    title: 'Journal Proposals',
    emptyText: 'No journal proposals available yet.',
    endpoint: '/api/v1/ledger/journal-proposals',
    params: { limit: 50 },
  },
};

function formatLedgerDate(value?: string | null): string {
  if (!value) return 'No date';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return 'No date';
  return parsed.toLocaleDateString();
}

function formatLedgerAmount(value?: number | null, currency?: string | null): string {
  if (value === null || value === undefined) return '-';
  const amount = Number(value ?? 0);
  if (!Number.isFinite(amount)) return '-';
  if (currency) {
    try {
      return new Intl.NumberFormat(undefined, {
        style: 'currency',
        currency,
        maximumFractionDigits: 2,
      }).format(amount);
    } catch {
      return `${currency} ${amount.toFixed(2)}`;
    }
  }
  return amount.toFixed(2);
}

function MailProviderLogo({ provider }: { provider: MailProvider }) {
  if (provider === 'outlook') {
    return (
      <svg viewBox="0 0 24 24" className="h-7 w-7" aria-hidden="true">
        <rect x="2" y="4" width="20" height="16" rx="2.8" fill="#0A64AD" />
        <rect x="2" y="4" width="7.5" height="16" rx="2.8" fill="#064A8C" />
        <rect x="10" y="8" width="10" height="8" rx="1.4" fill="#1B75D0" />
        <path d="M10.8 9.1L15 12.1l4.2-3" fill="none" stroke="#FFFFFF" strokeWidth="1.2" strokeLinecap="round" strokeLinejoin="round" />
        <path d="M10.8 15.1l2.7-2 1.5 1.1 1.5-1.1 2.7 2" fill="none" stroke="#FFFFFF" strokeWidth="1.2" strokeLinecap="round" strokeLinejoin="round" />
        <path
          d="M6.1 8.2c1.5 0 2.7 1.2 2.7 3s-1.2 3-2.7 3-2.7-1.2-2.7-3 1.2-3 2.7-3Zm0 1.3c-.8 0-1.4.7-1.4 1.7s.6 1.7 1.4 1.7 1.4-.7 1.4-1.7-.6-1.7-1.4-1.7Z"
          fill="#FFFFFF"
        />
      </svg>
    );
  }
  return <img src={PROVIDER_ICONS.gmail} alt="Gmail" className="h-7 w-7" />;
}

function BusinessOpsProviderLogo({ provider }: { provider: BusinessOpsProvider }) {
  return (
    <img
      src={PROVIDER_ICONS[provider]}
      alt={provider === 'attio' ? 'Attio' : 'Stripe'}
      className="h-7 w-7 object-contain"
    />
  );
}

function formatCommunicationPeerLabel(session: AgentPingSession | null | undefined): string {
  const route = (session?.last_route as Record<string, unknown> | null | undefined) || {};
  const peerId = String(route.peer_id || '').trim();
  const accountId = String(route.account_id || '').trim();
  if (peerId && accountId) return `${peerId} • ${accountId}`;
  if (peerId) return peerId;
  return session?.session_key || 'Unknown route';
}

interface BusinessProfileEditorProps {
  profile: BusinessProfile | null;
  onSave: (profile: Partial<BusinessProfile>) => Promise<void>;
  onIntegrationChange?: (profileId: string) => Promise<void> | void;
  onClose: () => void;
  isCreating?: boolean;
  initialTab?: LegacyBusinessProfileEditorTab;
  onTabChange?: (tab: BusinessProfileEditorTab) => void;
}

function isTrueLayerConsentExpiringSoon(consentExpiresAt?: string | null): boolean {
  if (!consentExpiresAt) return false;
  const expiryMs = new Date(consentExpiresAt).getTime();
  if (!Number.isFinite(expiryMs)) return false;
  return expiryMs <= Date.now() + (TRUELAYER_RENEWAL_PROMPT_DAYS * 24 * 60 * 60 * 1000);
}

interface Member {
  id: string;
  email: string;
  full_name: string | null;
  avatar_url: string | null;
  role: string;
  joined_at: string;
}

function resolveCurrentUserMembership(
  members: Member[],
  user: { id?: string | null; email?: string | null } | null | undefined,
): Member | null {
  const authUserId = String(user?.id || '').trim();
  const authUserEmail = String(user?.email || '').trim().toLowerCase();
  return (
    members.find((member) => String(member.id || '').trim() === authUserId) ||
    members.find((member) => String(member.email || '').trim().toLowerCase() === authUserEmail) ||
    null
  );
}

function McpProviderLogo({ provider }: { provider: McpProvider }) {
  if (provider === 'github_mcp') {
    return (
      <svg viewBox="0 0 24 24" className="h-[18px] w-[18px] text-[#181717]" aria-hidden="true">
        <path
          fill="currentColor"
          d="M12 .297c-6.63 0-12 5.373-12 12 0 5.303 3.438 9.8 8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04-.015-2.04-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729.084-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776.417-1.305.76-1.605-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135-.303-.54-1.523.105-3.176 0 0 1.005-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.645 1.653.24 2.873.12 3.176.765.84 1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81 2.22 0 1.606-.015 2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5.373-12-12-12"
        />
      </svg>
    );
  }

  if (provider === 'linear_mcp') {
    return (
      <svg viewBox="0 0 24 24" className="h-[18px] w-[18px] text-[#5E6AD2]" aria-hidden="true">
        <path
          fill="currentColor"
          d="M2.886 4.18A11.982 11.982 0 0 1 11.99 0C18.624 0 24 5.376 24 12.009c0 3.64-1.62 6.903-4.18 9.105L2.887 4.18ZM1.817 5.626l16.556 16.556c-.524.33-1.075.62-1.65.866L.951 7.277c.247-.575.537-1.126.866-1.65ZM.322 9.163l14.515 14.515c-.71.172-1.443.282-2.195.322L0 11.358a12 12 0 0 1 .322-2.195Zm-.17 4.862 9.823 9.824a12.02 12.02 0 0 1-9.824-9.824Z"
        />
      </svg>
    );
  }

  if (provider === 'google_workspace') {
    return <img src={PROVIDER_ICONS.google_workspace} alt="Google Workspace" className="h-[18px] w-[18px] object-contain" />;
  }

  // Notion (default)
  return (
    <svg viewBox="0 0 24 24" className="h-[18px] w-[18px] text-black" aria-hidden="true">
      <path
        fill="currentColor"
        d="M4.459 4.208c.746.606 1.026.56 2.428.466l13.215-.793c.28 0 .047-.28-.046-.326L17.86 1.968c-.42-.326-.981-.7-2.055-.607L3.01 2.295c-.466.046-.56.28-.374.466zm.793 3.08v13.904c0 .747.373 1.027 1.214.98l14.523-.84c.841-.046.935-.56.935-1.167V6.354c0-.606-.233-.933-.748-.887l-15.177.887c-.56.047-.747.327-.747.933zm14.337.745c.093.42 0 .84-.42.888l-.7.14v10.264c-.608.327-1.168.514-1.635.514-.748 0-.935-.234-1.495-.933l-4.577-7.186v6.952L12.21 19s0 .84-1.168.84l-3.222.186c-.093-.186 0-.653.327-.746l.84-.233V9.854L7.822 9.76c-.094-.42.14-1.026.793-1.073l3.456-.233 4.764 7.279v-6.44l-1.215-.139c-.093-.514.28-.887.747-.933zM1.936 1.035l13.31-.98c1.634-.14 2.055-.047 3.082.7l4.249 2.986c.7.513.934.653.934 1.213v16.378c0 1.026-.373 1.634-1.68 1.726l-15.458.934c-.98.047-1.448-.093-1.962-.747l-3.129-4.06c-.56-.747-.793-1.306-.793-1.96V2.667c0-.839.374-1.54 1.447-1.632z"
      />
    </svg>
  );
}

export function BusinessProfileEditor({
  profile,
  onSave,
  onIntegrationChange,
  onClose,
  isCreating,
  initialTab,
  onTabChange,
}: BusinessProfileEditorProps) {
  const [activeTab, setActiveTab] = useState<BusinessProfileEditorTab>(normalizeBusinessProfileEditorTab(initialTab));
  const isMobile = useIsMobile();
  const [saving, setSaving] = useState(false);
  const [loadingMembers, setLoadingMembers] = useState(false);
  const [members, setMembers] = useState<Member[]>([]);
  const [currentMemberRole, setCurrentMemberRole] = useState<string | null>(null);
  const [inviteEmail, setInviteEmail] = useState('');
  const [inviteRole, setInviteRole] = useState('staff');
  const { addToast } = useToast();
  const { confirm } = useAppDialog();
  const { user } = useAuth();
  const currentUserId = String(user?.id || '').trim();
  const currentUserEmail = String(user?.email || '').trim().toLowerCase();
  const monthScope = useScopeStore((state) => state.monthScope);
  const workspaceMonthKey = `${monthScope.year}-${String(monthScope.month).padStart(2, '0')}`;
  const isOverlord = Boolean((user as any)?.is_superadmin);
  const profileId = profile?.id ?? null;
  const [tutorModeEnabled, setTutorModeEnabled] = useState<boolean>(() => readTutorModePreference(profileId));

  // Integration state
  const [providers, setProviders] = useState<Provider[]>([]);
  const [accountingIntegrations, setAccountingIntegrations] = useState<Integration[]>([]);
  const [myAccountingIntegrations, setMyAccountingIntegrations] = useState<Integration[]>([]);
  const [ledgerOverview, setLedgerOverview] = useState<LedgerOverview | null>(null);
  const [ledgerExpanded, setLedgerExpanded] = useState(false);
  const [loadingLedgerOverview, setLoadingLedgerOverview] = useState(false);
  const [togglingLedgerConnection, setTogglingLedgerConnection] = useState(false);
  const [activeLedgerSection, setActiveLedgerSection] = useState<LedgerDrilldownKey | null>(null);
  const [loadingLedgerSection, setLoadingLedgerSection] = useState(false);
  const [ledgerSectionData, setLedgerSectionData] = useState<Partial<LedgerDrilldownItemsMap>>({});
  const [importingLiquiditySources, setImportingLiquiditySources] = useState(false);
  const [savingLiquiditySourceId, setSavingLiquiditySourceId] = useState<string | null>(null);
  const [businessOpsIntegrations, setBusinessOpsIntegrations] = useState<FinanceOAuthConnection[]>([]);
  const [loadingIntegration, setLoadingIntegration] = useState(false);
  const [platformProviderToggles, setPlatformProviderToggles] = useState<Record<string, PlatformProviderToggleState>>({});
  const [syncing, setSyncing] = useState(false);
  const [updatingSyncIntegrationId, setUpdatingSyncIntegrationId] = useState<string | null>(null);
  const [syncingLinear, setSyncingLinear] = useState(false);
  const [connecting, setConnecting] = useState(false);
  const plaidConnect = usePlaidConnect({
    onSuccess: () => {
      fetchIntegrationData();
      addToast('Plaid bank account connected', 'success');
    },
  });
  const [connectingBusinessOpsProvider, setConnectingBusinessOpsProvider] = useState<BusinessOpsProvider | null>(null);
  const [connectingMailProvider, setConnectingMailProvider] = useState<MailProvider | null>(null);
  const [mailStatuses, setMailStatuses] = useState<Record<MailProvider, MailOAuthStatus>>({
    gmail: { status: 'not_connected', connected_email: null },
    outlook: { status: 'not_connected', connected_email: null },
  });
  const [communicationSessions, setCommunicationSessions] = useState<AgentPingSession[]>([]);
  const [communicationInbox, setCommunicationInbox] = useState<CommunicationInboxState | null>(null);
  const [communicationMessages, setCommunicationMessages] = useState<AgentPingMessage[]>([]);
  const [communicationDraft, setCommunicationDraft] = useState('');
  const [loadingCommunicationMessages, setLoadingCommunicationMessages] = useState(false);
  const [sendingCommunication, setSendingCommunication] = useState(false);
  const [communicationIdentities, setCommunicationIdentities] = useState<ChannelIdentitiesResponse>({});
  const [slackInstallations, setSlackInstallations] = useState<SlackInstallation[]>([]);
  const [slackInstallLink, setSlackInstallLink] = useState<PreparedSlackInstallLink | null>(null);
  const [expandedCommunicationProviders, setExpandedCommunicationProviders] = useState<Record<string, boolean>>({});
  const [whatsAppStatus, setWhatsAppStatus] = useState<WhatsAppChannelStatus | null>(null);
  const [loadingWhatsAppStatus, setLoadingWhatsAppStatus] = useState(false);
  const [linkingWhatsApp, setLinkingWhatsApp] = useState(false);
  const [connectingSlackInstall, setConnectingSlackInstall] = useState(false);

  // MCP integrations (business-scoped, secure tokens stored server-side)
  const [mcpIntegrations, setMcpIntegrations] = useState<Record<McpProvider, McpConfig> | null>(null);
  const [loadingMcpIntegrations, setLoadingMcpIntegrations] = useState(false);
  const [hybrieLicenses, setHybrieLicenses] = useState<License[]>([]);
  const [loadingHybrieLicenses, setLoadingHybrieLicenses] = useState(false);
  const [hybrieByokMetadata, setHybrieByokMetadata] = useState<ByokMetadata | null>(null);
  const [loadingHybrieByok, setLoadingHybrieByok] = useState(false);
  const [savingHybrieByok, setSavingHybrieByok] = useState(false);
  const [rotatingHybrieKey, setRotatingHybrieKey] = useState(false);
  const [hybrieSecret, setHybrieSecret] = useState<LicenseSecretResponse | null>(null);
  const [hybrieProviderKeys, setHybrieProviderKeys] = useState<Record<AllowedProvider, string>>(EMPTY_HYBRIE_PROVIDER_KEYS);
  const [connectingMcpProvider, setConnectingMcpProvider] = useState<McpProvider | null>(null);
  const [loadingAuditSettings, setLoadingAuditSettings] = useState(false);
  const [auditSettings, setAuditSettings] = useState<AuditSettingsPayload>({
    finance_mode: 'timeline',
    growth_mode: 'timeline',
  });
  const [auditSettingsDirty, setAuditSettingsDirty] = useState(false);
  const [loadingAiWorkspaceAccess, setLoadingAiWorkspaceAccess] = useState(false);
  const [aiWorkspaceAccess, setAiWorkspaceAccess] = useState<BusinessAiAccessState | null>(null);
  const [togglingAiWorkspace, setTogglingAiWorkspace] = useState<string | null>(null);
  const [togglingAiFeature, setTogglingAiFeature] = useState<string | null>(null);
  const processedOauthEventIdsRef = useRef<Set<string>>(new Set());
  const mailPopupRef = useRef<Window | null>(null);
  const mailStatusPollIntervalRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const mailStatusPollTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const businessOpsPopupRef = useRef<Window | null>(null);
  const businessOpsPollIntervalRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const businessOpsPollTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const mcpPopupRef = useRef<Window | null>(null);
  const slackInstallPopupRef = useRef<Window | null>(null);
  const mcpStatusPollIntervalRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const mcpStatusPollTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const recentMailOAuthOutcomeRef = useRef<{ provider: MailProvider | null; connected: boolean; at: number }>({
    provider: null,
    connected: false,
    at: 0,
  });
  const aiWorkspaceRequestSeqRef = useRef(0);
  const lastTeamFetchProfileRef = useRef<string | null>(null);
  const lastIntegrationsFetchProfileRef = useRef<string | null>(null);
  const lastWorkflowsFetchProfileRef = useRef<string | null>(null);
  const accountingFlowKey = profile?.id
    ? `stimulir:profile_editor_accounting_oauth:v1:${profile.id}`
    : null;
  const ACCOUNTING_FLOW_STALE_MS = 2 * 60 * 1000;
  const enabledWorkspaceKeys = useMemo(() => {
    const keys = new Set<OpsDomain>();
    for (const row of aiWorkspaceAccess?.workspaces || []) {
      const workspaceKey = String(row.workspace || row.key || '').trim().toLowerCase();
      if (!row.effective_enabled || !row.accessible) continue;
      if (workspaceKey === 'finance' || workspaceKey === 'engineering' || workspaceKey === 'growth' || workspaceKey === 'legal') {
        keys.add(workspaceKey);
      }
    }
    return keys;
  }, [aiWorkspaceAccess]);

  useEffect(() => {
    setTutorModeEnabled(readTutorModePreference(profileId));
  }, [profileId]);
  const providerInfoByKey = useMemo(
    () => new Map(providers.map((provider) => [provider.key, provider])),
    [providers]
  );
  const resolvePlatformProviderVisibility = useCallback(
    (
      providerKey: string,
      options?: {
        providerInfo?: Pick<Provider, 'platform_enabled' | 'is_preview' | 'superadmin_only'> | null;
        fallbackEnabled?: boolean;
        fallbackPreview?: boolean;
        fallbackSuperadminOnly?: boolean;
        toggleKey?: string;
      },
    ) => {
      const providerToggle = platformProviderToggles[options?.toggleKey ?? providerKey];
      return resolveBusinessProfileIntegrationVisibility({
        enabled:
          providerToggle?.enabled ??
          options?.providerInfo?.platform_enabled ??
          options?.fallbackEnabled ??
          true,
        isPreview:
          providerToggle?.is_preview ??
          options?.providerInfo?.is_preview ??
          options?.fallbackPreview ??
          false,
        superadminOnly:
          providerToggle?.superadmin_only ??
          options?.providerInfo?.superadmin_only ??
          options?.fallbackSuperadminOnly ??
          false,
        isOverlord,
      });
    },
    [isOverlord, platformProviderToggles],
  );
  const resolveAiToggleVisibility = useCallback(
    (row: Pick<BusinessAiWorkspaceToggleState, 'platform_enabled' | 'is_preview' | 'superadmin_only'>) => {
      const state = resolveBusinessProfileVisibility({
        enabled: row.platform_enabled,
        isPreview: row.is_preview,
        superadminOnly: row.superadmin_only,
        isOverlord,
      });
      return {
        isPreview: state.isPreview,
        superadminOnly: state.superadminOnly,
        platformEnabled: state.enabled,
        accessible: state.accessible,
        visible: state.visible,
      };
    },
    [isOverlord],
  );
  const communicationProviderKeys = useMemo(() => {
    const configuredProviders = providers
      .filter((provider) => (provider.source ?? 'accountingcli') === 'agent_ping')
      .map((provider) => provider.key);
    const sessionProviders = communicationSessions
      .map((session) =>
        String(((session.last_route as Record<string, unknown> | null | undefined) || {}).channel || '')
          .trim()
          .toLowerCase()
      )
      .filter(Boolean);
    return getOrderedCommunicationProviders([...configuredProviders, ...sessionProviders]);
  }, [communicationSessions, providers]);
  const visibleCommunicationProviders = useMemo(() => {
    return communicationProviderKeys.filter((provider) => {
      const providerInfo = providerInfoByKey.get(provider);
      return resolvePlatformProviderVisibility(provider, { providerInfo }).visible;
    });
  }, [communicationProviderKeys, providerInfoByKey, resolvePlatformProviderVisibility]);
  const communicationSessionsByProvider = useMemo(() => {
    const grouped: Record<string, AgentPingSession[]> = Object.fromEntries(
      communicationProviderKeys.map((provider) => [provider, [] as AgentPingSession[]])
    );
    for (const session of communicationSessions) {
      const route = (session.last_route as Record<string, unknown> | null | undefined) || {};
      const channel = String(route.channel || '').trim().toLowerCase();
      if (!channel) continue;
      (grouped[channel] ||= []).push(session);
    }
    for (const provider of Object.keys(grouped)) {
      grouped[provider].sort((a, b) => {
        const aTime = new Date(a.updated_at).getTime();
        const bTime = new Date(b.updated_at).getTime();
        return bTime - aTime;
      });
    }
    return grouped;
  }, [communicationProviderKeys, communicationSessions]);

  const clearMailOAuthPolling = useCallback(() => {
    if (mailStatusPollIntervalRef.current) {
      clearInterval(mailStatusPollIntervalRef.current);
      mailStatusPollIntervalRef.current = null;
    }
    if (mailStatusPollTimeoutRef.current) {
      clearTimeout(mailStatusPollTimeoutRef.current);
      mailStatusPollTimeoutRef.current = null;
    }
  }, []);

  const closeMailPopup = useCallback(() => {
    closePopupSafely(mailPopupRef.current);
    mailPopupRef.current = null;
  }, []);

  const clearBusinessOpsOAuthPolling = useCallback(() => {
    if (businessOpsPollIntervalRef.current) {
      clearInterval(businessOpsPollIntervalRef.current);
      businessOpsPollIntervalRef.current = null;
    }
    if (businessOpsPollTimeoutRef.current) {
      clearTimeout(businessOpsPollTimeoutRef.current);
      businessOpsPollTimeoutRef.current = null;
    }
  }, []);

  const closeBusinessOpsPopup = useCallback(() => {
    closePopupSafely(businessOpsPopupRef.current);
    businessOpsPopupRef.current = null;
  }, []);

  const clearMcpOAuthPolling = useCallback(() => {
    if (mcpStatusPollIntervalRef.current) {
      clearInterval(mcpStatusPollIntervalRef.current);
      mcpStatusPollIntervalRef.current = null;
    }
    if (mcpStatusPollTimeoutRef.current) {
      clearTimeout(mcpStatusPollTimeoutRef.current);
      mcpStatusPollTimeoutRef.current = null;
    }
  }, []);

  const closeMcpPopup = useCallback(() => {
    closePopupSafely(mcpPopupRef.current);
    mcpPopupRef.current = null;
  }, []);

  const closeSlackInstallPopup = useCallback(() => {
    closePopupSafely(slackInstallPopupRef.current);
    slackInstallPopupRef.current = null;
  }, []);

  useEffect(() => {
    if (!initialTab) return;
    setActiveTab(normalizeBusinessProfileEditorTab(initialTab));
  }, [initialTab, profile?.id, isCreating]);

  const handleTabSelect = useCallback(
    (tab: BusinessProfileEditorTab) => {
      setActiveTab(tab);
      onTabChange?.(tab);
    },
    [onTabChange]
  );

  useEffect(() => {
    return () => {
      clearMailOAuthPolling();
      closeMailPopup();
      clearBusinessOpsOAuthPolling();
      closeBusinessOpsPopup();
      clearMcpOAuthPolling();
      closeMcpPopup();
    };
  }, [
    clearMailOAuthPolling,
    closeMailPopup,
    clearBusinessOpsOAuthPolling,
    closeBusinessOpsPopup,
    clearMcpOAuthPolling,
    closeMcpPopup,
  ]);

  useEffect(() => {
    if (!accountingFlowKey) return;
    try {
      const raw = localStorage.getItem(accountingFlowKey);
      if (!raw) return;
      const parsed = JSON.parse(raw) as { started_at?: string };
      const ts = Date.parse(String(parsed.started_at || ''));
      if (!Number.isFinite(ts) || Date.now() - ts > ACCOUNTING_FLOW_STALE_MS) {
        localStorage.removeItem(accountingFlowKey);
        return;
      }
      if (!isCreating) {
        setActiveTab('integrations');
        onTabChange?.('integrations');
      }
    } catch {
      // ignore
    }
  }, [ACCOUNTING_FLOW_STALE_MS, accountingFlowKey, isCreating, onTabChange]);

  const initialFormData = useMemo(() => buildProfileFormState(profile), [profile]);
  const [formData, setFormData] = useState<ProfileFormState>(initialFormData);

  // New vendor form

  useEffect(() => {
    setFormData(initialFormData);
    setLedgerExpanded(false);
    setActiveLedgerSection(null);
    setLedgerSectionData({});
  }, [initialFormData]);

  const profileSettingsDirty =
    JSON.stringify(sortJsonValue(formData)) !== JSON.stringify(sortJsonValue(initialFormData));
  const currentHybrieLicense = useMemo(() => (
    hybrieLicenses.find((license) => license.status === 'active')
    || hybrieLicenses.find((license) => license.status === 'pending')
    || hybrieLicenses[0]
    || null
  ), [hybrieLicenses]);

  const fetchHybrieLicenses = useCallback(async (): Promise<License[]> => {
    if (!profileId || isCreating) {
      setHybrieLicenses([]);
      return [];
    }
    setLoadingHybrieLicenses(true);
    try {
      const rows = await listLicenses({ business_profile_id: profileId });
      setHybrieLicenses(rows);
      return rows;
    } catch (error) {
      console.warn('Failed to fetch Hybrie licenses:', error);
      setHybrieLicenses([]);
      return [];
    } finally {
      setLoadingHybrieLicenses(false);
    }
  }, [isCreating, profileId]);

  const fetchHybrieByokMetadata = useCallback(async (licenseId?: string | null) => {
    const targetLicenseId = licenseId || currentHybrieLicense?.id;
    if (!targetLicenseId || currentHybrieLicense?.inference_mode !== 'byo_keys') {
      setHybrieByokMetadata(null);
      return;
    }
    setLoadingHybrieByok(true);
    try {
      const metadata = await getByokKeys(targetLicenseId);
      setHybrieByokMetadata(metadata);
    } catch (error: any) {
      if (error?.response?.status !== 404) {
        console.warn('Failed to fetch Hybrie BYOK metadata:', error);
      }
      setHybrieByokMetadata(null);
    } finally {
      setLoadingHybrieByok(false);
    }
  }, [currentHybrieLicense?.id, currentHybrieLicense?.inference_mode]);

  const handleRotateHybrieKey = useCallback(async () => {
    if (!currentHybrieLicense) return;
    setRotatingHybrieKey(true);
    try {
      const secret = await rotateLicenseKey(currentHybrieLicense.id);
      setHybrieSecret(secret);
      setHybrieLicenses((current) => {
        const next = current.map((license) => (
          license.id === secret.license.id ? secret.license : license
        ));
        return next.some((license) => license.id === secret.license.id)
          ? next
          : [secret.license, ...next];
      });
      addToast('Hybrie API key issued. Copy it now; it will not be shown again.', 'success');
    } catch (error: any) {
      const detail = error?.response?.data?.detail || 'Failed to issue Hybrie API key';
      addToast(String(detail), 'error');
    } finally {
      setRotatingHybrieKey(false);
    }
  }, [addToast, currentHybrieLicense]);

  const handleCopyHybrieSecret = useCallback(
    async (field: 'api_key' | 'jwt') => {
      const value = field === 'api_key' ? hybrieSecret?.api_key : hybrieSecret?.jwt;
      if (!value) {
        addToast('No Hybrie credential to copy', 'warning');
        return;
      }
      try {
        await writeTextToClipboard(value);
        addToast(field === 'api_key' ? 'Hybrie API key copied' : 'Hybrie runtime JWT copied', 'success');
      } catch (error) {
        console.error('Failed to copy Hybrie credential:', error);
        addToast('Failed to copy Hybrie credential', 'error');
      }
    },
    [addToast, hybrieSecret]
  );

  const handleStoreHybrieByok = useCallback(async () => {
    if (!currentHybrieLicense) return;
    if (currentHybrieLicense.inference_mode !== 'byo_keys') {
      addToast('This Hybrie license is not configured for BYOK.', 'warning');
      return;
    }

    const providerKeys: Partial<Record<AllowedProvider, string>> = {};
    for (const provider of HYBRIE_PROVIDER_ORDER) {
      const value = hybrieProviderKeys[provider].trim();
      if (value) providerKeys[provider] = value;
    }
    if (Object.keys(providerKeys).length === 0) {
      addToast('Add at least one provider key before saving.', 'warning');
      return;
    }

    setSavingHybrieByok(true);
    try {
      await storeByokKeys(currentHybrieLicense.id, providerKeys);
      setHybrieProviderKeys({ ...EMPTY_HYBRIE_PROVIDER_KEYS });
      await fetchHybrieByokMetadata(currentHybrieLicense.id);
      addToast('Provider keys stored for Hybrie orchestration', 'success');
    } catch (error: any) {
      const detail = error?.response?.data?.detail || 'Failed to store provider keys';
      addToast(String(detail), 'error');
    } finally {
      setSavingHybrieByok(false);
    }
  }, [addToast, currentHybrieLicense, fetchHybrieByokMetadata, hybrieProviderKeys]);

  const handleDeleteHybrieByokProvider = useCallback(
    async (provider: AllowedProvider) => {
      if (!currentHybrieLicense) return;
      const shouldRemove = await confirm({
        title: 'Remove Provider Key',
        message: `Remove the stored ${HYBRIE_PROVIDER_META[provider].label} key for this Hybrie license?`,
        confirmText: 'Remove',
        cancelText: 'Cancel',
        destructive: true,
      });
      if (!shouldRemove) return;

      setSavingHybrieByok(true);
      try {
        const metadata = await deleteByokProviderKey(currentHybrieLicense.id, provider);
        setHybrieByokMetadata(metadata);
        addToast(`${HYBRIE_PROVIDER_META[provider].label} key removed`, 'success');
      } catch (error: any) {
        const detail = error?.response?.data?.detail || 'Failed to remove provider key';
        addToast(String(detail), 'error');
      } finally {
        setSavingHybrieByok(false);
      }
    },
    [addToast, confirm, currentHybrieLicense]
  );

  // Note: this must be defined before any hook dependency arrays reference it.
  const fetchMcpIntegrations = useCallback(async (): Promise<Record<McpProvider, McpConfig> | null> => {
    const profileId = profile?.id;
    if (!profileId) return null;
    setLoadingMcpIntegrations(true);
    try {
      const res = await apiClient.get(`/api/v1/engineering-integrations/${profileId}`);
      const rows = (res.data || []) as McpConfig[];
      let googleStatus: Awaited<ReturnType<typeof googleWorkspaceApi.status>> | null = null;
      try {
        googleStatus = await googleWorkspaceApi.status(profileId);
      } catch (error) {
        console.warn('Failed to fetch Google Workspace status:', error);
      }
      const defaultConfig = (provider: string): McpConfig => ({
        provider,
        enabled: false,
        has_token: false,
        auth_type: 'token',
        config: {},
      });
      const withGoogleStatus = (row: McpConfig): McpConfig => {
        if (row.provider !== 'google_workspace' || !googleStatus) return row;
        return {
          ...row,
          connected: googleStatus.connected,
          ready: googleStatus.ready,
          connection_scope: googleStatus.connection_scope,
          connected_email: googleStatus.connected_email,
          scope_metadata_available: googleStatus.scope_metadata_available,
          missing_scopes: googleStatus.missing_scopes,
        };
      };
      const next: Record<McpProvider, McpConfig> = {
        github_mcp: rows.find((r) => r.provider === 'github_mcp') || defaultConfig('github_mcp'),
        linear_mcp: rows.find((r) => r.provider === 'linear_mcp') || defaultConfig('linear_mcp'),
        notion_mcp: rows.find((r) => r.provider === 'notion_mcp') || defaultConfig('notion_mcp'),
        google_workspace: withGoogleStatus(
          rows.find((r) => r.provider === 'google_workspace') || defaultConfig('google_workspace')
        ),
      };
      setMcpIntegrations(next);
      return next;
    } catch (error) {
      console.error('Failed to fetch MCP configs:', error);
      return null;
    } finally {
      setLoadingMcpIntegrations(false);
    }
  }, [profile?.id]);

  const fetchBusinessOpsIntegrations = useCallback(async (): Promise<FinanceOAuthConnection[]> => {
    const profileId = profile?.id;
    if (!profileId) return [];
    try {
      const response = await apiClient.get(`/api/v1/finance-oauth/${profileId}/connections`);
      const rows = Array.isArray(response.data) ? (response.data as FinanceOAuthConnection[]) : [];
      setBusinessOpsIntegrations(rows);
      return rows;
    } catch (error) {
      console.error('Failed to fetch business ops integrations:', error);
      setBusinessOpsIntegrations([]);
      return [];
    }
  }, [profile?.id]);

  const fetchLedgerOverview = useCallback(async (): Promise<LedgerOverview | null> => {
    const nextProfileId = profile?.id;
    if (!nextProfileId) {
      setLedgerOverview(null);
      return null;
    }
    setLoadingLedgerOverview(true);
    try {
      const response = await apiClient.get('/api/v1/ledger/overview', {
        params: { business_profile_id: nextProfileId },
      });
      const next = response.data as LedgerOverview;
      setLedgerOverview(next);
      return next;
    } catch (error) {
      console.error('Failed to fetch ledger overview:', error);
      setLedgerOverview(null);
      return null;
    } finally {
      setLoadingLedgerOverview(false);
    }
  }, [profile?.id]);

  const ledgerLiquidityAccountOptions = useMemo(() => {
    const accounts = ledgerSectionData.accounts || [];
    return accounts.filter((row) => row.account_type === 'asset' || row.account_type === 'liability');
  }, [ledgerSectionData.accounts]);

  const rememberMailOAuthOutcome = useCallback((provider: MailProvider, connected: boolean) => {
    recentMailOAuthOutcomeRef.current = {
      provider,
      connected,
      at: Date.now(),
    };
  }, []);

  const wasMailOAuthRecentlyHandled = useCallback((provider: MailProvider) => {
    const last = recentMailOAuthOutcomeRef.current;
    return last.provider === provider && Date.now() - last.at < MAIL_OAUTH_RECENT_OUTCOME_MS;
  }, []);

  const isMailStatusConnectedForCurrentUser = useCallback((statusData: Partial<MailOAuthStatus> | null | undefined) => {
    const nextStatus = String(statusData?.status || 'not_connected');
    const ownerUserId = statusData?.owner_user_id ? String(statusData.owner_user_id) : null;
    const ownerEmail = statusData?.owner_email ? String(statusData.owner_email).trim().toLowerCase() : null;
    const connectedEmail = statusData?.connected_email ? String(statusData.connected_email).trim().toLowerCase() : null;
    const ownershipScope = String(statusData?.ownership_scope || 'user').toLowerCase();
    const currentUserId = String(user?.id || '').trim();
    const currentUserEmail = String(user?.email || '').trim().toLowerCase();
    const idMatches = Boolean(ownerUserId && currentUserId && ownerUserId === currentUserId);
    const emailMatches = Boolean(
      currentUserEmail &&
      ((ownerEmail && ownerEmail === currentUserEmail) ||
        (connectedEmail && connectedEmail === currentUserEmail))
    );
    const isOwnedByCurrentUser = ownerUserId ? (idMatches || emailMatches) : true;
    return nextStatus === 'connected' && ownershipScope === 'user' && isOwnedByCurrentUser;
  }, [user?.email, user?.id]);

  const fetchLedgerSection = useCallback(async (
    key: LedgerDrilldownKey,
    force = false,
  ): Promise<void> => {
    const nextProfileId = profile?.id;
    if (!nextProfileId) return;
    if (!force && ledgerSectionData[key]) return;
    const meta = LEDGER_SECTION_META[key];
    setLoadingLedgerSection(true);
    try {
      const response = await apiClient.get(meta.endpoint, {
        params: {
          business_profile_id: nextProfileId,
          ...(meta.params || {}),
        },
      });
      const rows = Array.isArray(response.data) ? response.data : [];
      setLedgerSectionData((prev) => ({
        ...prev,
        [key]: rows as LedgerDrilldownItemsMap[typeof key],
      }));
    } catch (error) {
      console.error(`Failed to fetch ledger section ${key}:`, error);
      addToast(`Failed to load ${meta.label.toLowerCase()}`, 'error');
    } finally {
      setLoadingLedgerSection(false);
    }
  }, [addToast, ledgerSectionData, profile?.id]);

  const handleOpenLedgerSection = useCallback(async (key: LedgerDrilldownKey) => {
    if (activeLedgerSection === key) {
      setActiveLedgerSection(null);
      return;
    }
    setActiveLedgerSection(key);
    if (key === 'liquiditySources') {
      await fetchLedgerSection('accounts');
    }
    await fetchLedgerSection(key);
  }, [activeLedgerSection, fetchLedgerSection]);

  const handleImportLiquiditySources = useCallback(async () => {
    if (!profile?.id) return;
    setImportingLiquiditySources(true);
    try {
      await apiClient.post('/api/v1/ledger/liquidity-sources/import', {
        business_profile_id: profile.id,
        providers: ['truelayer', 'stripe'],
      });
      await fetchLedgerOverview();
      await fetchLedgerSection('accounts', true);
      await fetchLedgerSection('liquiditySources', true);
      addToast('Bank and Stripe sources imported into the ledger', 'success');
    } catch (error: any) {
      const detail = error?.response?.data?.detail || 'Failed to import liquidity sources';
      addToast(String(detail), 'error');
    } finally {
      setImportingLiquiditySources(false);
    }
  }, [addToast, fetchLedgerOverview, fetchLedgerSection, profile?.id]);

  const handleSaveLiquidityMapping = useCallback(async (
    source: LedgerLiquiditySourceRecord,
    accountId: string,
  ) => {
    if (!profile?.id || !accountId) return;
    setSavingLiquiditySourceId(source.id);
    try {
      await apiClient.post('/api/v1/ledger/account-mappings', {
        business_profile_id: profile.id,
        provider: source.provider,
        account_id: accountId,
        external_account_id: source.external_account_id,
        external_code: source.external_code,
        external_name: source.display_name,
        metadata: {
          source_kind: source.source_kind,
          provider_label: source.provider_label,
        },
      });
      await fetchLedgerOverview();
      await fetchLedgerSection('liquiditySources', true);
      addToast(`Linked ${source.display_name} to the ledger`, 'success');
    } catch (error: any) {
      const detail = error?.response?.data?.detail || 'Failed to save liquidity mapping';
      addToast(String(detail), 'error');
    } finally {
      setSavingLiquiditySourceId(null);
    }
  }, [addToast, fetchLedgerOverview, fetchLedgerSection, profile?.id]);

  const fetchAuditSettings = useCallback(async () => {
    if (!profile?.id || isCreating) return;
    const workspaceAuditAccess = aiWorkspaceAccess?.features?.find(
      (feature) => feature.key === WORKSPACE_AUDIT_FEATURE_KEY,
    );
    if (workspaceAuditAccess && (!workspaceAuditAccess.accessible || !workspaceAuditAccess.effective_enabled)) {
      setAuditSettingsDirty(false);
      return;
    }
    setLoadingAuditSettings(true);
    try {
      const response = await apiClient.get(`/api/v1/business-settings/${profile.id}/audit`);
      const incoming = response.data as Partial<AuditSettingsPayload>;
      setAuditSettings({
        finance_mode: incoming.finance_mode === 'retro_video' ? 'retro_video' : 'timeline',
        growth_mode: incoming.growth_mode === 'retro_video' ? 'retro_video' : 'timeline',
      });
      setAuditSettingsDirty(false);
    } catch (error: any) {
      const statusCode = Number(error?.response?.status || 0);
      const detail = String(error?.response?.data?.detail || '');
      if (statusCode === 403 && detail.toLowerCase().includes('workspace audit')) {
        setAuditSettingsDirty(false);
        return;
      }
      console.error('Failed to fetch audit settings:', error);
      addToast('Failed to load audit settings', 'error');
    } finally {
      setLoadingAuditSettings(false);
    }
  }, [addToast, aiWorkspaceAccess?.features, isCreating, profile?.id]);

  const fetchCurrentMemberRole = useCallback(async () => {
    if (!profile?.id || !user?.id || isCreating) return;
    try {
      const response = await apiClient.get(`/api/v1/business-profiles/${profile.id}/members`);
      const rows = Array.isArray(response.data) ? (response.data as Member[]) : [];
      const me = resolveCurrentUserMembership(rows, user);
      setCurrentMemberRole(me?.role ?? null);
    } catch (error) {
      console.error('Failed to fetch current member role:', error);
      setCurrentMemberRole(null);
    }
  }, [isCreating, profile?.id, user?.id]);

  const fetchAiWorkspaceAccess = useCallback(async () => {
    if (!profileId || isCreating) return;
    const requestSeq = ++aiWorkspaceRequestSeqRef.current;
    setLoadingAiWorkspaceAccess(true);
    try {
      const response = await apiClient.get(`/api/v1/business-settings/${profileId}/ai-access`);
      if (requestSeq === aiWorkspaceRequestSeqRef.current) {
        setAiWorkspaceAccess(response.data as BusinessAiAccessState);
      }
    } catch (error) {
      console.error('Failed to fetch business AI access:', error);
      if (requestSeq === aiWorkspaceRequestSeqRef.current) {
        setAiWorkspaceAccess(null);
        addToast('Failed to load AI workspace controls', 'error');
      }
    } finally {
      if (requestSeq === aiWorkspaceRequestSeqRef.current) {
        setLoadingAiWorkspaceAccess(false);
      }
    }
  }, [addToast, isCreating, profileId]);

  const handleToggleAiWorkspace = useCallback(async (workspaceKey: string, enabled: boolean) => {
    if (!profile?.id) return;
    setTogglingAiWorkspace(workspaceKey);
    try {
      await apiClient.put(`/api/v1/business-settings/${profile.id}/ai-access/workspaces/${workspaceKey}/enabled`, {
        enabled,
      });
      await fetchAiWorkspaceAccess();
      addToast(`Workspace ${enabled ? 'enabled' : 'disabled'}`, 'success');
    } catch (error: any) {
      const detail = error.response?.data?.detail || 'Failed to update AI workspace';
      addToast(String(detail), 'error');
    } finally {
      setTogglingAiWorkspace(null);
    }
  }, [addToast, fetchAiWorkspaceAccess, profile?.id]);

  const handleToggleAiFeature = useCallback(async (featureKey: string, enabled: boolean) => {
    if (!profile?.id) return;
    setTogglingAiFeature(featureKey);
    try {
      await apiClient.put(`/api/v1/business-settings/${profile.id}/ai-access/features/${featureKey}/enabled`, {
        enabled,
      });
      await fetchAiWorkspaceAccess();
      addToast(`Feature ${enabled ? 'enabled' : 'disabled'}`, 'success');
    } catch (error: any) {
      const detail = error.response?.data?.detail || 'Failed to update AI feature';
      addToast(String(detail), 'error');
    } finally {
      setTogglingAiFeature(null);
    }
  }, [addToast, fetchAiWorkspaceAccess, profile?.id]);

  const handleToggleTutorMode = useCallback(() => {
    if (!profileId) return;
    const nextEnabled = !tutorModeEnabled;
    setTutorModeEnabled(nextEnabled);
    writeTutorModePreference(profileId, nextEnabled);
  }, [profileId, tutorModeEnabled]);

  const setMcpEnabled = async (provider: McpProvider, enabled: boolean) => {
    if (!profile) return;
    try {
      const res = await apiClient.put(`/api/v1/engineering-integrations/${profile.id}/${provider}`, { enabled });
      const row = res.data as McpConfig;
      setMcpIntegrations((prev) => (prev ? { ...prev, [provider]: row } : prev));
    } catch (error: any) {
      const detail = error.response?.data?.detail || 'Failed to update integration';
      addToast(String(detail), 'error');
    }
  };

  const validateMcp = async (provider: McpProvider) => {
    if (!profile) return;
    try {
      await apiClient.post(`/api/v1/engineering-integrations/${profile.id}/${provider}/validate`);
      await fetchMcpIntegrations();
      addToast('Validation complete', 'success');
    } catch (error: any) {
      const detail = error.response?.data?.detail || 'Validation failed';
      addToast(String(detail), 'error');
      await fetchMcpIntegrations();
    }
  };

  const disconnectMcp = async (provider: McpProvider) => {
    if (!profile) return;
    try {
      const res = await apiClient.delete(`/api/v1/engineering-integrations/${profile.id}/${provider}`);
      const row = res.data as McpConfig;
      setMcpIntegrations((prev) => (prev ? { ...prev, [provider]: row } : prev));
      addToast('Disconnected', 'success');
    } catch (error: any) {
      const detail = error.response?.data?.detail || 'Failed to disconnect integration';
      addToast(String(detail), 'error');
    }
  };

  const syncLinearIssues = async () => {
    if (!profile) return;
    setSyncingLinear(true);
    try {
      const res = await apiClient.post(`/api/v1/engineering-integrations/${profile.id}/linear_mcp/sync`);
      const synced = res.data?.synced ?? 0;
      addToast(`Synced ${synced} Linear issue${synced !== 1 ? 's' : ''}`, 'success');
    } catch (error: any) {
      addToast(error.response?.data?.detail || 'Linear sync failed', 'error');
    } finally {
      setSyncingLinear(false);
    }
  };

  const connectMcpOAuth = async (provider: McpProvider) => {
    if (!profile) return;
    setConnectingMcpProvider(provider);
    try {
      const returnTo = `${window.location.pathname}${window.location.search}${window.location.hash}`;
      storeReturnTo(returnTo);
      const res = await apiClient.post(`/api/v1/engineering-oauth/${profile.id}/${provider}/start`);
      const auth_url = res.data?.auth_url as string | undefined;
      if (!auth_url) {
        addToast('No auth URL returned', 'error');
        setConnectingMcpProvider(null);
        return;
      }
      const oauthWindow = window.open(auth_url, '_blank', 'popup=yes,width=600,height=800');
      if (!oauthWindow) {
        window.location.assign(auth_url);
        return;
      }
      clearMcpOAuthPolling();
      mcpPopupRef.current = oauthWindow;

      let settled = false;
      const isConnectedRow = (row: McpConfig | undefined | null) => {
        if (!row) return false;
        if (!row.has_token) return false;
        if (row.provider === 'google_workspace' && Array.isArray(row.missing_scopes) && row.missing_scopes.length > 0) {
          return false;
        }
        return !row.last_error;
      };

      const settleMcpFlow = async (opts?: { connected?: boolean }) => {
        if (settled) return;
        settled = true;
        clearMcpOAuthPolling();
        if (opts?.connected) {
          closeMcpPopup();
          addToast('Connected integration', 'success');
        }
        setConnectingMcpProvider((current) => (current === provider ? null : current));
      };

      const pollMcpStatus = async () => {
        if (settled) return;
        const current = await fetchMcpIntegrations();
        const row = current?.[provider];
        if (isConnectedRow(row)) {
          await settleMcpFlow({ connected: true });
        }
      };

      mcpStatusPollIntervalRef.current = setInterval(() => {
        void pollMcpStatus();
      }, 2000);
      mcpStatusPollTimeoutRef.current = setTimeout(() => {
        if (!settled) {
          clearMcpOAuthPolling();
          setConnectingMcpProvider((current) => (current === provider ? null : current));
          addToast('OAuth status refresh timed out. If OAuth completed, reopen the integration card to refresh status.', 'warning');
        }
      }, 120000);

      void pollMcpStatus();

      addToast('Continue OAuth in the popup. We will refresh integration status automatically.', 'info');
    } catch (error: any) {
      const detail = extractApiErrorDetail(error, 'Failed to start OAuth');
      addToast(String(detail), 'error');
      setConnectingMcpProvider(null);
    }
  };

  const fetchCommunicationSessions = useCallback(
    async ({ silent = false }: { silent?: boolean } = {}) => {
      if (!profile?.id) {
        setCommunicationSessions([]);
        return [];
      }
      try {
        const sessions = await agentPingChatApi.listSessions();
        const rows = sessions.filter((session) => {
          const businessProfileId = String(session.business_profile_id || '').trim();
          return businessProfileId === profile.id;
        });
        rows.sort((a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime());
        setCommunicationSessions(rows);
        setCommunicationInbox((current) => {
          if (!current) return current;
          const exists = rows.some((session) => session.session_key === current.sessionKey);
          if (exists) return current;
          const fallback = rows.find((session) => {
            const channel = String((session.last_route as Record<string, unknown> | null | undefined)?.channel || '').trim().toLowerCase();
            return channel === current.provider;
          });
          return fallback ? { provider: current.provider, sessionKey: fallback.session_key } : null;
        });
        return rows;
      } catch (error) {
        console.error('Failed to fetch communication sessions:', error);
        if (!silent) {
          addToast('Failed to load communication activity', 'error');
        }
        setCommunicationSessions([]);
        return [];
      }
    },
    [addToast, profile?.id]
  );

  const loadCommunicationMessages = useCallback(
    async (sessionKey: string) => {
      setLoadingCommunicationMessages(true);
      try {
        const messages = await agentPingChatApi.getMessages(sessionKey);
        setCommunicationMessages(messages);
      } catch (error) {
        console.error('Failed to fetch communication messages:', error);
        addToast('Failed to load communication log', 'error');
        setCommunicationMessages([]);
      } finally {
        setLoadingCommunicationMessages(false);
      }
    },
    [addToast]
  );

  const loadCommunicationIdentities = useCallback(
    async ({ silent = false }: { silent?: boolean } = {}) => {
      try {
        const identities = await agentPingChatApi.getChannelIdentities();
        setCommunicationIdentities(identities || {});
        return identities || {};
      } catch (error) {
        console.error('Failed to fetch communication runtime identities:', error);
        if (!silent) {
          addToast('Failed to load communication runtime status', 'error');
        }
        setCommunicationIdentities({});
        return {};
      }
    },
    [addToast]
  );

  const fetchSlackInstallations = useCallback(
    async ({ silent = false }: { silent?: boolean } = {}) => {
      if (!profile?.id) {
        setSlackInstallations([]);
        return [];
      }
      try {
        const rows = await agentPingChatApi.listSlackInstallations(profile.id);
        setSlackInstallations(rows || []);
        return rows || [];
      } catch (error) {
        console.error('Failed to fetch Slack installations:', error);
        if (!silent) {
          addToast('Failed to load Slack installs', 'error');
        }
        setSlackInstallations([]);
        return [];
      }
    },
    [addToast, profile?.id]
  );

  const prepareSlackInstallLink = useCallback(
    async ({
      force = false,
      silent = false,
    }: {
      force?: boolean;
      silent?: boolean;
    } = {}): Promise<PreparedSlackInstallLink | null> => {
      if (!profile?.id) return null;
      const existing = slackInstallLink;
      if (!force && existing && Date.now() - existing.createdAt < 8 * 60 * 1000) {
        return existing;
      }
      setConnectingSlackInstall(true);
      try {
        const returnTo = `${window.location.pathname}${window.location.search}${window.location.hash}`;
        storeReturnTo(returnTo);
        const res: SlackInstallStartResponse = await agentPingChatApi.startSlackInstall(profile.id, returnTo);
        const authUrl = String(res?.auth_url || '').trim();
        if (!authUrl) {
          throw new Error('No Slack authorization URL was returned');
        }
        const nextLink = { url: authUrl, createdAt: Date.now() };
        setSlackInstallLink(nextLink);
        return nextLink;
      } catch (error: any) {
        console.error('Failed to prepare Slack install link:', error);
        if (!silent) {
          const detail =
            typeof error?.response?.data?.detail === 'string'
              ? error.response.data.detail
              : typeof error?.message === 'string'
                ? error.message
                : 'Failed to prepare Slack install link';
          addToast(detail, 'error');
        }
        return null;
      } finally {
        setConnectingSlackInstall(false);
      }
    },
    [addToast, profile?.id, slackInstallLink]
  );

  const loadWhatsAppStatus = useCallback(
    async ({ silent = false }: { silent?: boolean } = {}) => {
      setLoadingWhatsAppStatus(true);
      try {
        const status = await agentPingChatApi.getWhatsAppStatus();
        setWhatsAppStatus(status);
        return status;
      } catch (error) {
        console.error('Failed to fetch WhatsApp status:', error);
        if (!silent) {
          addToast('Failed to load WhatsApp link status', 'error');
        }
        setWhatsAppStatus(null);
        return null;
      } finally {
        setLoadingWhatsAppStatus(false);
      }
    },
    [addToast]
  );

  const handleStartWhatsAppLink = useCallback(
    async (force = false) => {
      setLinkingWhatsApp(true);
      try {
        const status = await agentPingChatApi.startWhatsAppLink(force);
        setWhatsAppStatus(status);
        if (status.connected) {
          addToast('WhatsApp is already linked', 'success');
        } else if (status.qr_data_url) {
          addToast('Scan the WhatsApp QR with the Stimulir phone in Linked Devices', 'info');
        } else if (status.last_error) {
          addToast(String(status.last_error), 'error');
        } else if (status.message) {
          addToast(String(status.message), 'info');
        }
      } catch (error: any) {
        console.error('Failed to start WhatsApp link:', error);
        const detail =
          typeof error?.response?.data?.detail === 'string'
            ? error.response.data.detail
            : typeof error?.response?.data?.error === 'string'
              ? error.response.data.error
              : typeof error?.message === 'string'
                ? error.message
                : 'Failed to start WhatsApp link';
        addToast(detail, 'error');
      } finally {
        setLinkingWhatsApp(false);
      }
    },
    [addToast]
  );

  const handleStartSlackInstall = useCallback(async () => {
    if (!profile?.id) return;
    try {
      const prepared = await prepareSlackInstallLink({ force: true });
      const authUrl = String(prepared?.url || '').trim();
      if (!authUrl) {
        throw new Error('No Slack authorization URL was returned');
      }
      const popup = window.open(authUrl, '_blank', 'popup=yes,width=720,height=900');
      if (!popup) {
        window.location.assign(authUrl);
        return;
      }
      slackInstallPopupRef.current = popup;
      addToast('Continue connecting Slack in the popup. We will refresh once Slack redirects back.', 'info');
    } catch (error: any) {
      console.error('Failed to start Slack install:', error);
      const detail =
        typeof error?.response?.data?.detail === 'string'
          ? error.response.data.detail
          : typeof error?.message === 'string'
            ? error.message
            : 'Failed to start Slack install';
      addToast(detail, 'error');
    }
  }, [addToast, prepareSlackInstallLink, profile?.id]);

  const handleLogoutWhatsApp = useCallback(async () => {
    setLinkingWhatsApp(true);
    try {
      const status = await agentPingChatApi.logoutWhatsApp();
      setWhatsAppStatus(status);
      addToast('WhatsApp link cleared', 'success');
    } catch (error) {
      console.error('Failed to clear WhatsApp link:', error);
      addToast('Failed to disconnect WhatsApp', 'error');
    } finally {
      setLinkingWhatsApp(false);
    }
  }, [addToast]);

  const toggleCommunicationProviderExpanded = useCallback((provider: string) => {
    setExpandedCommunicationProviders((current) => ({
      ...current,
      [provider]: !current[provider],
    }));
  }, []);

  const handleCopyCommunicationConnectLink = useCallback(
    async (provider: string, url: string) => {
      try {
        await writeTextToClipboard(url);
        addToast(`${getCommunicationProviderMeta(provider).label} connect link copied`, 'success');
      } catch (error) {
        console.error('Failed to copy communication connect link:', error);
        addToast('Failed to copy connect link', 'error');
      }
    },
    [addToast]
  );

  const handleOpenCommunicationConnectLink = useCallback(
    async (provider: string, url: string) => {
      try {
        await writeTextToClipboard(url);
        openExternalChatLink(url);
        addToast(`${getCommunicationProviderMeta(provider).label} chat link copied`, 'success');
      } catch (error) {
        console.error('Failed to open communication connect link:', error);
        addToast('Failed to prepare chat app link', 'error');
      }
    },
    [addToast]
  );

  const fetchIntegrationData = useCallback(async () => {
    if (!profile) return;
    setLoadingIntegration(true);
    setLoadingAiWorkspaceAccess(true);
    try {
      const integrationsBusinessPromise = (async () => {
        try {
          return await apiClient.get('/api/v1/integrations', {
            params: { business_profile_id: profile.id, scope: 'business' },
          });
        } catch (error: any) {
          if (Number(error?.response?.status || 0) !== 403) {
            throw error;
          }
          return null;
        }
      })();
      const integrationsMinePromise = apiClient.get('/api/v1/integrations', {
        params: { business_profile_id: profile.id, scope: 'mine' },
      });
      const [providersRes, integrationsBusinessRes, integrationsMineRes, platformProviderRes, aiAccessRes] = await Promise.allSettled([
        apiClient.get('/api/v1/integrations/providers'),
        integrationsBusinessPromise,
        integrationsMinePromise,
        isOverlord
          ? apiClient.get('/api/v1/admin/integrations/providers')
          : Promise.resolve({ data: [] }),
        apiClient.get(`/api/v1/business-settings/${profile.id}/ai-access`),
      ]);

      if (providersRes.status === 'fulfilled') {
        setProviders(providersRes.value.data || []);
      } else {
        console.error('Failed to fetch integration providers:', providersRes.reason);
      }

      const businessRows =
        integrationsBusinessRes.status === 'fulfilled' && integrationsBusinessRes.value
          ? ((integrationsBusinessRes.value.data || []) as Integration[])
          : [];
      if (integrationsBusinessRes.status === 'rejected') {
        console.error('Failed to fetch integrations list:', integrationsBusinessRes.reason);
      }

      let mineRows: Integration[] = [];
      if (integrationsMineRes.status === 'fulfilled') {
        mineRows = (integrationsMineRes.value.data || []) as Integration[];
      } else {
        console.error('Failed to fetch my integrations list:', integrationsMineRes.reason);
        mineRows = businessRows.filter((row) => {
          const scope = String(row.ownership_scope || 'user').trim().toLowerCase();
          if (scope === 'business') return true;
          const ownerUserId = String(row.owner_user_id || '').trim();
          if (ownerUserId && currentUserId) return ownerUserId === currentUserId;
          const ownerEmail = String(row.owner_email || '').trim().toLowerCase();
          return Boolean(ownerEmail && currentUserEmail && ownerEmail === currentUserEmail);
        });
      }

      const accountingMineRows = mineRows.filter((row) => (row.source ?? 'accountingcli') !== 'agent_ping');
      const accountingBusinessRows = businessRows.filter((row) => (row.source ?? 'accountingcli') !== 'agent_ping');

      setMyAccountingIntegrations(accountingMineRows);
      setAccountingIntegrations(accountingBusinessRows.length > 0 ? accountingBusinessRows : accountingMineRows);

      if (isOverlord) {
        if (platformProviderRes.status === 'fulfilled') {
          const next: Record<string, PlatformProviderToggleState> = {};
          for (const row of platformProviderRes.value.data || []) {
            const provider = String(row?.provider || '').trim();
            if (!provider) continue;
            next[provider] = {
              provider,
              enabled: Boolean(row?.enabled),
              is_preview: Boolean(row?.is_preview),
              superadmin_only: Boolean(row?.superadmin_only),
            };
          }
          setPlatformProviderToggles(next);
        } else {
          console.error('Failed to fetch platform provider toggles:', platformProviderRes.reason);
          setPlatformProviderToggles({});
        }
      } else {
        setPlatformProviderToggles({});
      }
      if (aiAccessRes.status === 'fulfilled') {
        setAiWorkspaceAccess(aiAccessRes.value.data as BusinessAiAccessState);
      } else {
        console.error('Failed to fetch AI workspace access for integrations:', aiAccessRes.reason);
      }
    } catch (error) {
      console.error('Failed to fetch integration data:', error);
    } finally {
      setLoadingAiWorkspaceAccess(false);
    }

    try {
      const [gmailRes, outlookRes] = await Promise.allSettled([
        apiClient.get('/api/v1/tool-mail/oauth/gmail/status', { params: { business_profile_id: profile.id } }),
        apiClient.get('/api/v1/tool-mail/oauth/outlook/status', { params: { business_profile_id: profile.id } }),
      ]);

      const toMailStatus = (result: PromiseSettledResult<any>): MailOAuthStatus => {
        if (result.status === 'fulfilled') {
          return {
            status: String(result.value?.data?.status || 'not_connected'),
            connected_email: result.value?.data?.connected_email ?? null,
            owner_user_id: result.value?.data?.owner_user_id ?? null,
            owner_email: result.value?.data?.owner_email ?? null,
            ownership_scope: result.value?.data?.ownership_scope ?? 'user',
          };
        }
        const code = Number(result.reason?.response?.status || 0);
        if (code === 403) {
          // Preview/disabled providers return 403 in some environments.
          return { status: 'disabled', connected_email: null, owner_user_id: null, owner_email: null, ownership_scope: 'user' };
        }
        return { status: 'not_connected', connected_email: null, owner_user_id: null, owner_email: null, ownership_scope: 'user' };
      };

      if (gmailRes.status === 'rejected' && Number(gmailRes.reason?.response?.status || 0) !== 403) {
        console.error('Failed to fetch Gmail status:', gmailRes.reason);
      }
      if (outlookRes.status === 'rejected' && Number(outlookRes.reason?.response?.status || 0) !== 403) {
        console.error('Failed to fetch Outlook status:', outlookRes.reason);
      }

      setMailStatuses({
        gmail: toMailStatus(gmailRes),
        outlook: toMailStatus(outlookRes),
      });
    } catch (error) {
      console.error('Failed to fetch mail OAuth statuses:', error);
      setMailStatuses({
        gmail: { status: 'not_connected', connected_email: null, owner_user_id: null, owner_email: null, ownership_scope: 'user' },
        outlook: { status: 'not_connected', connected_email: null, owner_user_id: null, owner_email: null, ownership_scope: 'user' },
      });
    } finally {
      setLoadingIntegration(false);
    }
  }, [currentUserEmail, currentUserId, isOverlord, profile]);

  useEffect(() => {
    if (communicationInbox?.sessionKey) return;
    setCommunicationMessages([]);
    setCommunicationDraft('');
  }, [communicationInbox?.sessionKey]);

  useEffect(() => {
    setSlackInstallLink(null);
  }, [profile?.id]);

  useEffect(() => {
    if (activeTab !== 'integrations' || !profileId || isCreating || loadingIntegration) return;
    void fetchCommunicationSessions({ silent: true });
    void loadCommunicationIdentities({ silent: true });
    void fetchSlackInstallations({ silent: true });
    void loadWhatsAppStatus({ silent: true });
  }, [
    activeTab,
    fetchSlackInstallations,
    fetchCommunicationSessions,
    isCreating,
    loadCommunicationIdentities,
    loadWhatsAppStatus,
    loadingIntegration,
    profileId,
  ]);

  useEffect(() => {
    if (activeTab !== 'integrations' || !profileId || isCreating) return;
    if (!expandedCommunicationProviders.slack) return;
    void prepareSlackInstallLink({ silent: true });
  }, [activeTab, expandedCommunicationProviders.slack, isCreating, prepareSlackInstallLink, profileId]);

  useEffect(() => {
    if (!profileId || isCreating) return;
    void fetchAiWorkspaceAccess();
  }, [fetchAiWorkspaceAccess, isCreating, profileId]);

  useEffect(() => {
    setHybrieSecret(null);
    setHybrieByokMetadata(null);
    setHybrieProviderKeys({ ...EMPTY_HYBRIE_PROVIDER_KEYS });
    if (!profileId || isCreating) {
      setHybrieLicenses([]);
      return;
    }
    void fetchHybrieLicenses();
  }, [fetchHybrieLicenses, isCreating, profileId]);

  useEffect(() => {
    if (activeTab !== 'api-keys' || !currentHybrieLicense) return;
    void fetchHybrieByokMetadata(currentHybrieLicense.id);
  }, [activeTab, currentHybrieLicense, fetchHybrieByokMetadata]);

  useEffect(() => {
    if (activeTab === 'team' && profileId && !isCreating) {
      if (lastTeamFetchProfileRef.current !== profileId) {
        lastTeamFetchProfileRef.current = profileId;
        fetchMembers();
      }
    } else {
      lastTeamFetchProfileRef.current = null;
    }
    if (activeTab === 'integrations' && profileId && !isCreating) {
      if (lastIntegrationsFetchProfileRef.current !== profileId) {
        lastIntegrationsFetchProfileRef.current = profileId;
        fetchCurrentMemberRole();
        fetchIntegrationData();
        fetchLedgerOverview();
        fetchBusinessOpsIntegrations();
        if (isOverlord) {
          fetchMcpIntegrations();
        }
      }
    } else {
      lastIntegrationsFetchProfileRef.current = null;
    }
    if (activeTab === 'workflows' && profileId && !isCreating) {
      if (lastWorkflowsFetchProfileRef.current !== profileId) {
        lastWorkflowsFetchProfileRef.current = profileId;
        fetchCurrentMemberRole();
        fetchAiWorkspaceAccess();
      }
    } else {
      lastWorkflowsFetchProfileRef.current = null;
    }
  }, [
    activeTab,
    isCreating,
    isOverlord,
    fetchAiWorkspaceAccess,
    fetchAuditSettings,
    fetchBusinessOpsIntegrations,
    fetchCurrentMemberRole,
    fetchIntegrationData,
    fetchLedgerOverview,
    fetchMcpIntegrations,
    profileId,
  ]);

  useEffect(() => {
    if (activeTab !== 'workflows' || !profileId || isCreating) return;
    if (!aiWorkspaceAccess) return;
    void fetchAuditSettings();
  }, [activeTab, aiWorkspaceAccess, fetchAuditSettings, isCreating, profileId]);

  const handleConnect = async (provider: Provider) => {
    if (!profile) return;

    const isTrueLayer = provider.key === 'truelayer' || (provider.source ?? 'accountingcli') === 'truelayer';
    const isPlaid = provider.key === 'plaid' || (provider.source ?? 'accountingcli') === 'plaid';
    const isBanking = isTrueLayer || isPlaid;

    // Plaid uses embedded Link widget, not OAuth redirect
    if (isPlaid) {
      plaidConnect.initiate();
      return;
    }

    if (
      !isBanking &&
      activeExternalAccountingProvider &&
      activeExternalAccountingProvider.key !== provider.key
    ) {
      addToast(
        `Disconnect ${activeExternalAccountingProvider.display_name} before connecting another accounting provider.`,
        'warning'
      );
      return;
    }

    setConnecting(true);

    const existingProviderConnectionIds = new Set(
      accountingIntegrations
        .filter((row) => row.provider === provider.key && row.status !== 'disconnected')
        .map((row) => row.id)
    );

    let pollInterval: NodeJS.Timeout | null = null;
    let windowCheck: NodeJS.Timeout | null = null;
    let timeoutId: NodeJS.Timeout | null = null;
    let hasCompleted = false;

    const cleanup = () => {
      if (pollInterval) clearInterval(pollInterval);
      if (windowCheck) clearInterval(windowCheck);
      if (timeoutId) clearTimeout(timeoutId);
    };

    const persistAccountingFlow = (connectionId: string) => {
      if (!accountingFlowKey) return;
      try {
        localStorage.setItem(
          accountingFlowKey,
          JSON.stringify({
            provider: provider.key,
            business_profile_id: profile.id,
            connection_id: connectionId,
            started_at: new Date().toISOString(),
          })
        );
      } catch {
        // ignore
      }
    };

    const clearAccountingFlow = () => {
      if (!accountingFlowKey) return;
      try {
        localStorage.removeItem(accountingFlowKey);
      } catch {
        // ignore
      }
    };

    const isAccountingFlowPending = () => {
      if (!accountingFlowKey) return true;
      try {
        return Boolean(localStorage.getItem(accountingFlowKey));
      } catch {
        return true;
      }
    };

    const finalizeConnection = async (connectionId: string) => {
      if (hasCompleted) return;
      // OAuth callback event handler may have already finished and cleared the flow.
      if (!isAccountingFlowPending()) {
        hasCompleted = true;
        cleanup();
        setConnecting(false);
        return;
      }
      hasCompleted = true;
      cleanup();

      try {
        // Finalize the accountingcli-backed OAuth callback and persist the integration row
        await apiClient.post('/api/v1/integrations/callback', null, {
          params: {
            provider: provider.key,
            connection_id: connectionId,
            business_profile_id: profile.id
          }
        });

        // Fetch the newly created connection
        const checkRes = await apiClient.get('/api/v1/integrations', {
          params: { business_profile_id: profile.id, scope: 'mine' }
        });
        const nextRows = (checkRes.data || []) as Integration[];
        const connected = provider.key === 'truelayer'
          ? nextRows.some(
              (i) =>
                i.provider === provider.key &&
                i.status !== 'disconnected' &&
                !existingProviderConnectionIds.has(i.id)
            )
          : nextRows.some((i) => i.provider === provider.key && i.status !== 'disconnected');

        if (connected) {
          setMyAccountingIntegrations(nextRows);
          await fetchIntegrationData();
          addToast(`Connected to ${provider.display_name}!`, 'success');
          clearAccountingFlow();
        } else {
          clearAccountingFlow();
          addToast(`Connected! Refresh to see integration.`, 'success');
        }
      } catch (error: any) {
        console.error('Callback error:', error);
        // Connection might still have worked - check integrations
        try {
          const checkRes = await apiClient.get('/api/v1/integrations', {
            params: { business_profile_id: profile.id, scope: 'mine' }
          });
          const nextRows = (checkRes.data || []) as Integration[];
          const connected = provider.key === 'truelayer'
            ? nextRows.some(
                (i) =>
                  i.provider === provider.key &&
                  i.status !== 'disconnected' &&
                  !existingProviderConnectionIds.has(i.id)
              )
              : nextRows.some((i) => i.provider === provider.key && i.status !== 'disconnected');
          if (connected) {
            setMyAccountingIntegrations(nextRows);
            await fetchIntegrationData();
            addToast(`Connected to ${provider.display_name}!`, 'success');
            clearAccountingFlow();
          } else {
            clearAccountingFlow();
            addToast(error.response?.data?.detail || 'Connection may have failed. Please try again.', 'error');
          }
        } catch (e) {
          clearAccountingFlow();
          addToast('Failed to verify connection', 'error');
        }
      }
      setConnecting(false);
    };

    try {
      const returnTo = `${window.location.pathname}${window.location.search}${window.location.hash}`;
      storeReturnTo(returnTo);
      const callbackParams = new URLSearchParams({
        source: 'business_profile_editor',
        business_profile_id: profile.id,
        provider: provider.key,
        return_to: returnTo,
      });
      const redirectUri = `${window.location.origin}/integrations/callback?${callbackParams.toString()}`;
      const response = await connectIntegrationViaCapability({
        businessProfileId: profile.id,
        provider: provider.key,
        redirectUri,
        opsDomain: 'finance',
      });

      const auth_url = String(response.authUrl || '').trim();
      const connection_id = String(response.connectionId || '').trim();
      persistAccountingFlow(connection_id);

      // Open OAuth window
      const oauthWindow = window.open(auth_url, '_blank', 'width=600,height=700');
      if (!oauthWindow) {
        window.location.assign(auth_url);
        return;
      }

      // Poll for connection completion (in case webhook creates it)
      pollInterval = setInterval(async () => {
        if (hasCompleted) return;
        if (!isAccountingFlowPending()) {
          hasCompleted = true;
          cleanup();
          setConnecting(false);
          return;
        }
        try {
          const checkRes = await apiClient.get('/api/v1/integrations', {
            params: { business_profile_id: profile.id, scope: 'mine' }
          });
          const nextRows = (checkRes.data || []) as Integration[];
          const connected = provider.key === 'truelayer'
            ? nextRows.some(
                (i) =>
                  i.provider === provider.key &&
                  i.status !== 'disconnected' &&
                  !existingProviderConnectionIds.has(i.id)
              )
            : nextRows.some((i) => i.provider === provider.key && i.status !== 'disconnected');
          if (connected) {
            hasCompleted = true;
            cleanup();
            oauthWindow.close();
            setMyAccountingIntegrations(nextRows);
            await fetchIntegrationData();
            addToast(`Connected to ${provider.display_name}!`, 'success');
            clearAccountingFlow();
            setConnecting(false);
          }
        } catch (e) {
          // Keep polling
        }
      }, 2000);

      // Stop polling after 2 minutes
      timeoutId = setTimeout(() => {
        if (!hasCompleted) {
          if (!isAccountingFlowPending()) {
            hasCompleted = true;
            cleanup();
            setConnecting(false);
            return;
          }
          cleanup();
          clearAccountingFlow();
          setConnecting(false);
          addToast('Connection timeout. If you completed OAuth, please refresh.', 'warning');
        }
      }, 120000);

      // When window closes, try to finalize the connection
      windowCheck = setInterval(() => {
        if (!isAccountingFlowPending()) {
          hasCompleted = true;
          cleanup();
          setConnecting(false);
          return;
        }
        if (isPopupClosed(oauthWindow) && !hasCompleted) {
          // Give OAuth callback handlers a moment to process.
          setTimeout(() => {
            if (!hasCompleted) {
              if (provider.key === 'truelayer') {
                return;
              }
              finalizeConnection(connection_id);
            }
          }, 1500);
        }
      }, 1000);

    } catch (error: any) {
      cleanup();
      clearAccountingFlow();
      addToast(error.response?.data?.detail || 'Failed to connect', 'error');
      setConnecting(false);
    }
  };

  const handleDisconnect = async (targetIntegration: Integration) => {
    if (!profile?.id) return;
    const shouldDisconnect = await confirm({
      title: 'Disconnect Integration',
      message: 'Are you sure you want to disconnect? This will stop syncing data.',
      confirmText: 'Disconnect',
      destructive: true,
    });
    if (!shouldDisconnect) return;

    try {
      await disconnectIntegrationViaCapability({
        businessProfileId: profile.id,
        integrationId: targetIntegration.id,
        opsDomain: 'finance',
      });
      await fetchIntegrationData();
      addToast('Integration disconnected', 'success');
    } catch (error: any) {
      const detail = String(error?.response?.data?.detail || '').trim();
      addToast(detail || 'Failed to disconnect', 'error');
    }
  };

  const handleConnectLedger = async () => {
    if (!profile?.id) return;
    setTogglingLedgerConnection(true);
    try {
      await apiClient.post('/api/v1/ledger/connect', {
        business_profile_id: profile.id,
      });
      setLedgerSectionData({});
      await fetchLedgerOverview();
      await onIntegrationChange?.(profile.id);
      setLedgerExpanded(true);
      addToast('Stimulir Ledger connected', 'success');
    } catch (error: any) {
      const detail = error?.response?.data?.detail || 'Failed to connect Stimulir Ledger';
      addToast(String(detail), 'error');
    } finally {
      setTogglingLedgerConnection(false);
    }
  };

  const handleDisconnectLedger = async () => {
    if (!profile?.id) return;
    const shouldDisconnect = await confirm({
      title: 'Disconnect Stimulir Ledger',
      message: 'Disconnecting Stimulir Ledger turns off the business-scoped ledger connection but keeps historical ledger data intact.',
      confirmText: 'Disconnect',
      destructive: true,
    });
    if (!shouldDisconnect) return;

    setTogglingLedgerConnection(true);
    try {
      await apiClient.post('/api/v1/ledger/disconnect', {
        business_profile_id: profile.id,
      });
      setActiveLedgerSection(null);
      await fetchLedgerOverview();
      await onIntegrationChange?.(profile.id);
      setLedgerExpanded(false);
      addToast('Stimulir Ledger disconnected', 'success');
    } catch (error: any) {
      const detail = error?.response?.data?.detail || 'Failed to disconnect Stimulir Ledger';
      addToast(String(detail), 'error');
    } finally {
      setTogglingLedgerConnection(false);
    }
  };

  const handleSync = async (targetIntegration: Integration) => {
    if (!profile?.id) return;
    setSyncing(true);
    try {
      const payload =
        targetIntegration.provider === 'truelayer' ||
        targetIntegration.source === 'truelayer' ||
        targetIntegration.provider === 'plaid' ||
        targetIntegration.source === 'plaid'
          ? { month: workspaceMonthKey }
          : undefined;
      await resyncIntegrationViaCapability({
        businessProfileId: profile.id,
        integrationId: targetIntegration.id,
        opsDomain: 'finance',
        month: payload?.month as string | undefined,
      });
      addToast('Sync triggered', 'success');
      await fetchIntegrationData();
    } catch (error) {
      addToast('Failed to sync', 'error');
    } finally {
      setSyncing(false);
    }
  };

  const handleRenewTrueLayer = async (provider: Provider, targetIntegration: Integration) => {
    if (!profile) return;
    const shouldRenew = await confirm({
      title: 'Renew bank consent',
      message: 'You are about to extend this TrueLayer bank connection. Continue only if you are authorised by the business to renew bank-feed consent.',
      confirmText: 'Renew consent',
    });
    if (!shouldRenew) return;

    setConnecting(true);
    let timeoutId: ReturnType<typeof setTimeout> | undefined;
    let windowCheck: ReturnType<typeof setInterval> | undefined;
    let settled = false;

    const persistRenewalFlow = (connectionId: string) => {
      if (!accountingFlowKey) return;
      try {
        localStorage.setItem(
          accountingFlowKey,
          JSON.stringify({
            provider: provider.key,
            business_profile_id: profile.id,
            connection_id: connectionId,
            started_at: new Date().toISOString(),
          })
        );
      } catch {
        // ignore
      }
    };

    const clearRenewalFlow = () => {
      if (!accountingFlowKey) return;
      try {
        localStorage.removeItem(accountingFlowKey);
      } catch {
        // ignore
      }
    };

    const cleanup = () => {
      if (timeoutId) clearTimeout(timeoutId);
      if (windowCheck) clearInterval(windowCheck);
    };

    try {
      const returnTo = `${window.location.pathname}${window.location.search}${window.location.hash}`;
      storeReturnTo(returnTo);
      const callbackParams = new URLSearchParams({
        source: 'business_profile_editor',
        business_profile_id: profile.id,
        provider: provider.key,
        return_to: returnTo,
      });
      const redirectUri = `${window.location.origin}/integrations/callback?${callbackParams.toString()}`;
      const response = await renewIntegrationConsentViaCapability({
        businessProfileId: profile.id,
        integrationId: targetIntegration.id,
        redirectUri,
        consentConfirmed: true,
        opsDomain: 'finance',
      });

      if (response.status === 'completed') {
        await fetchIntegrationData();
        addToast('Bank consent renewed', 'success');
        setConnecting(false);
        return;
      }

      const authUrl = String(response.authUrl || '').trim();
      if (!authUrl) {
        throw new Error('No renewal authorization URL returned');
      }

      persistRenewalFlow(targetIntegration.id);
      const oauthWindow = window.open(authUrl, '_blank', 'width=600,height=700');
      if (!oauthWindow) {
        window.location.assign(authUrl);
        return;
      }

      timeoutId = setTimeout(() => {
        if (settled) return;
        cleanup();
        clearRenewalFlow();
        setConnecting(false);
        addToast('Consent renewal timed out. Please try again.', 'warning');
      }, 120000);

      windowCheck = setInterval(() => {
        if (settled) {
          cleanup();
          return;
        }
        if (isPopupClosed(oauthWindow)) {
          settled = true;
          cleanup();
          clearRenewalFlow();
          setConnecting(false);
        }
      }, 1000);
    } catch (error: any) {
      cleanup();
      clearRenewalFlow();
      addToast(error?.response?.data?.detail || error?.message || 'Failed to renew bank consent', 'error');
      setConnecting(false);
    }
  };

  const handleSyncFrequencyChange = async (targetIntegration: Integration, syncFrequency: string) => {
    if (!profile?.id) return;
    setUpdatingSyncIntegrationId(targetIntegration.id);
    try {
      await updateIntegrationSettingsViaCapability({
        businessProfileId: profile.id,
        integrationId: targetIntegration.id,
        syncFrequency,
        opsDomain: 'finance',
      });
      await fetchIntegrationData();
      addToast('Sync schedule updated', 'success');
    } catch (error: any) {
      const detail = error?.response?.data?.detail || 'Failed to update sync schedule';
      addToast(String(detail), 'error');
    } finally {
      setUpdatingSyncIntegrationId((current) => (current === targetIntegration.id ? null : current));
    }
  };

  const handleConnectBusinessOps = async (provider: BusinessOpsProvider) => {
    if (!profile) return;
    const { providerEnabled, superadminOnly, providerAccessible } = getBusinessOpsProviderAvailability(provider);
    const conflictingConnection = getConflictingBusinessOpsIntegration(provider);
    if (!providerEnabled) {
      addToast(`${BUSINESS_OPS_PROVIDER_META[provider].label} is disabled by platform controls`, 'warning');
      return;
    }
    if (superadminOnly && !isOverlord) {
      addToast(`${BUSINESS_OPS_PROVIDER_META[provider].label} is restricted to superadmins`, 'warning');
      return;
    }
    if (!providerAccessible) {
      addToast(`${BUSINESS_OPS_PROVIDER_META[provider].label} is not available in this workspace`, 'warning');
      return;
    }
    if (conflictingConnection) {
      const conflictingLabel =
        BUSINESS_OPS_PROVIDER_META[conflictingConnection.provider as BusinessOpsProvider]?.label ||
        conflictingConnection.provider;
      addToast(
        `${conflictingLabel} already occupies the ${BUSINESS_OPS_PROVIDER_META[provider].slotLabel.toLowerCase()} slot for this business`,
        'warning',
      );
      return;
    }
    setConnectingBusinessOpsProvider(provider);
    try {
      const returnTo = `${window.location.pathname}${window.location.search}${window.location.hash}`;
      storeReturnTo(returnTo);
      const response = await connectIntegrationViaCapability({
        businessProfileId: profile.id,
        provider,
        redirectUri: undefined,
        opsDomain: 'finance',
      });
      const authUrl = String(response.authUrl || '').trim();
      if (!authUrl) {
        addToast('No auth URL returned', 'error');
        setConnectingBusinessOpsProvider(null);
        return;
      }

      const oauthWindow = window.open(authUrl, '_blank', 'popup=yes,width=600,height=800');
      if (!oauthWindow) {
        window.location.assign(authUrl);
        return;
      }

      clearBusinessOpsOAuthPolling();
      businessOpsPopupRef.current = oauthWindow;
      let settled = false;

      const settleFlow = async (opts?: { connected?: boolean }) => {
        if (settled) return;
        settled = true;
        clearBusinessOpsOAuthPolling();
        if (opts?.connected) {
          closeBusinessOpsPopup();
          addToast(`${BUSINESS_OPS_PROVIDER_META[provider].label} connected. Status refreshed.`, 'success');
        }
        setConnectingBusinessOpsProvider((current) => (current === provider ? null : current));
      };

      const pollStatus = async () => {
        if (settled) return;
        const rows = await fetchBusinessOpsIntegrations();
        const connected = rows.some((row) => row.provider === provider && row.status !== 'disconnected');
        if (connected) {
          await settleFlow({ connected: true });
        }
      };

      businessOpsPollIntervalRef.current = setInterval(() => {
        void pollStatus();
      }, 2000);
      businessOpsPollTimeoutRef.current = setTimeout(() => {
        if (!settled) {
          clearBusinessOpsOAuthPolling();
          setConnectingBusinessOpsProvider((current) => (current === provider ? null : current));
        }
      }, 120000);

      void pollStatus();
      addToast(`Continue ${BUSINESS_OPS_PROVIDER_META[provider].label} OAuth in the new window.`, 'info');
    } catch (error: any) {
      const detail = error.response?.data?.detail || `Failed to start ${BUSINESS_OPS_PROVIDER_META[provider].label} OAuth`;
      addToast(String(detail), 'error');
      setConnectingBusinessOpsProvider(null);
    }
  };

  const handleDisconnectBusinessOps = async (
    provider: BusinessOpsProvider,
    connection: FinanceOAuthConnection,
  ) => {
    if (!profile) return;
    const shouldDisconnect = await confirm({
      title: 'Disconnect Business Integration',
      message: `Disconnect ${BUSINESS_OPS_PROVIDER_META[provider].label} for this business?`,
      confirmText: 'Disconnect',
      cancelText: 'Cancel',
      destructive: true,
    });
    if (!shouldDisconnect) return;

    setConnectingBusinessOpsProvider(provider);
    try {
      await disconnectIntegrationViaCapability({
        businessProfileId: profile.id,
        provider,
        opsDomain: 'finance',
      });
      await fetchBusinessOpsIntegrations();
      addToast('Disconnected', 'success');
    } catch (error: any) {
      const detail = error.response?.data?.detail || `Failed to disconnect ${BUSINESS_OPS_PROVIDER_META[provider].label}`;
      addToast(String(detail), 'error');
    } finally {
      setConnectingBusinessOpsProvider((current) => (current === provider ? null : current));
    }
  };

  const handleConnectMail = async (provider: MailProvider) => {
    if (!profile) return;
    recentMailOAuthOutcomeRef.current = { provider: null, connected: false, at: 0 };
    setConnectingMailProvider(provider);
    try {
      const returnTo = `${window.location.pathname}${window.location.search}${window.location.hash}`;
      storeReturnTo(returnTo);
      const res = await connectMailOAuthViaCapability({
        provider,
        businessProfileId: profile.id,
        referrerUrl: window.location.href,
        opsDomain: 'finance',
      });
      const authUrl = res.authUrl;
      if (!authUrl || typeof authUrl !== 'string') {
        addToast(`No auth URL returned for ${MAIL_PROVIDER_META[provider].label}`, 'error');
        setConnectingMailProvider(null);
        return;
      }
      const oauthWindow = window.open(authUrl, '_blank', 'popup=yes,width=600,height=800');
      if (!oauthWindow) {
        window.location.assign(authUrl);
        return;
      }
      clearMailOAuthPolling();
      mailPopupRef.current = oauthWindow;

      let settled = false;
      const settleMailFlow = async (opts?: { connected?: boolean }) => {
        if (settled || wasMailOAuthRecentlyHandled(provider)) {
          clearMailOAuthPolling();
          closeMailPopup();
          setConnectingMailProvider((current) => (current === provider ? null : current));
          return;
        }
        settled = true;
        rememberMailOAuthOutcome(provider, Boolean(opts?.connected));
        clearMailOAuthPolling();
        if (opts?.connected) {
          closeMailPopup();
          await fetchIntegrationData();
          addToast(`${MAIL_PROVIDER_META[provider].label} connected. Status refreshed.`, 'success');
        }
        setConnectingMailProvider((current) => (current === provider ? null : current));
      };

      const pollStatus = async () => {
        if (settled || !profile) return;
        try {
          const statusRes = await apiClient.get(`/api/v1/tool-mail/oauth/${provider}/status`, {
            params: { business_profile_id: profile.id },
          });
          if (isMailStatusConnectedForCurrentUser(statusRes.data)) {
            await settleMailFlow({ connected: true });
          }
        } catch (statusError: any) {
          const code = Number(statusError?.response?.status || 0);
          if (code !== 403) {
            console.error(`Failed polling ${provider} status:`, statusError);
          }
        }
      };

      mailStatusPollIntervalRef.current = setInterval(() => {
        void pollStatus();
      }, 2000);
      mailStatusPollTimeoutRef.current = setTimeout(() => {
        if (!settled) {
          clearMailOAuthPolling();
          setConnectingMailProvider((current) => (current === provider ? null : current));
        }
      }, 120000);

      void pollStatus();
      addToast(`Continue ${MAIL_PROVIDER_META[provider].label} OAuth in the new window.`, 'info');
    } catch (error: any) {
      const detail = error.response?.data?.detail || `Failed to start ${MAIL_PROVIDER_META[provider].label} OAuth`;
      addToast(String(detail), 'error');
      setConnectingMailProvider(null);
    }
  };

  const handleDisconnectMail = async (provider: MailProvider) => {
    if (!profile) return;
    const shouldDisconnect = await confirm({
      title: 'Disconnect Mail Integration',
      message: `Disconnect ${MAIL_PROVIDER_META[provider].label} for this business?`,
      confirmText: 'Disconnect',
      cancelText: 'Cancel',
      destructive: true,
    });
    if (!shouldDisconnect) return;

    setConnectingMailProvider(provider);
    try {
      await disconnectMailOAuthViaCapability({
        provider,
        businessProfileId: profile.id,
        opsDomain: 'finance',
      });
      addToast('Disconnected', 'success');
      await fetchIntegrationData();
    } catch (error: any) {
      const detail = error.response?.data?.detail || `Failed to disconnect ${MAIL_PROVIDER_META[provider].label}`;
      addToast(String(detail), 'error');
    } finally {
      setConnectingMailProvider(null);
    }
  };

  const handleOpenCommunicationInbox = useCallback(
    async (provider: CommunicationProvider) => {
      const sessions = communicationSessionsByProvider[provider] || [];
      const firstSession = sessions[0];
      if (!firstSession) {
        addToast(`No ${getCommunicationProviderMeta(provider).label} conversations have reached this business yet.`, 'info');
        return;
      }
      setCommunicationInbox({ provider, sessionKey: firstSession.session_key });
      setCommunicationDraft('');
      await loadCommunicationMessages(firstSession.session_key);
    },
    [addToast, communicationSessionsByProvider, loadCommunicationMessages]
  );

  const handleSelectCommunicationSession = useCallback(
    async (provider: CommunicationProvider, sessionKey: string) => {
      setCommunicationInbox({ provider, sessionKey });
      setCommunicationDraft('');
      await loadCommunicationMessages(sessionKey);
    },
    [loadCommunicationMessages]
  );

  const handleSendCommunicationReply = useCallback(async () => {
    const sessionKey = String(communicationInbox?.sessionKey || '').trim();
    const content = communicationDraft.trim();
    if (!sessionKey || !content) return;
    setSendingCommunication(true);
    try {
      await agentPingChatApi.sendMessage(sessionKey, content);
      setCommunicationDraft('');
      await Promise.all([
        loadCommunicationMessages(sessionKey),
        fetchCommunicationSessions({ silent: true }),
      ]);
      addToast('Communication reply sent', 'success');
    } catch (error) {
      console.error('Failed to send communication reply:', error);
      addToast('Failed to send communication reply', 'error');
    } finally {
      setSendingCommunication(false);
    }
  }, [
    addToast,
    communicationDraft,
    communicationInbox?.sessionKey,
    fetchCommunicationSessions,
    loadCommunicationMessages,
  ]);

  useEffect(() => {
    if (!profile || isCreating) return;

    const processOAuthEvent = async (payload: OAuthEventPayload | null) => {
      if (!payload || !isFreshOAuthEvent(payload)) return;
      if (payload.event_id && readLastHandledOAuthEventId() === payload.event_id) return;
      if (processedOauthEventIdsRef.current.has(payload.event_id)) return;
      processedOauthEventIdsRef.current.add(payload.event_id);

      const source = String(payload.source || '').trim();
      const profileId = String(payload.business_profile_id || '').trim();
      if (profileId && profileId !== profile.id) return;
      markOAuthEventHandled(payload.event_id);

      const parseAccountingFlow = () => {
        if (!accountingFlowKey) return null;
        try {
          const raw = localStorage.getItem(accountingFlowKey);
          if (!raw) return null;
          return JSON.parse(raw) as {
            provider?: string;
            connection_id?: string;
            business_profile_id?: string;
          };
        } catch {
          return null;
        }
      };

      const flow = parseAccountingFlow();
      const providerKey = String(payload.provider || flow?.provider || '').trim();
      const connId = String(payload.connection_id || flow?.connection_id || '').trim();

      if (payload.type === 'OAUTH_SUCCESS') {
        if (source === 'agent_ping' && providerKey === 'slack') {
          closeSlackInstallPopup();
          setConnectingSlackInstall(false);
          await Promise.all([
            fetchSlackInstallations({ silent: true }),
            loadCommunicationIdentities({ silent: true }),
            fetchCommunicationSessions({ silent: true }),
          ]);
          setExpandedCommunicationProviders((current) => ({ ...current, slack: true }));
          addToast('Slack installed. Status refreshed.', 'success');
          return;
        }
        if (source === 'finance_oauth') {
          clearBusinessOpsOAuthPolling();
          closeBusinessOpsPopup();
          const rows = await fetchBusinessOpsIntegrations();
          const connected = providerKey
            ? rows.some((row) => row.provider === providerKey && row.status !== 'disconnected')
            : false;
          setConnectingBusinessOpsProvider(null);
          if (connected) {
            addToast('Business integration connected. Status refreshed.', 'success');
          } else {
            addToast('Connection may have failed. Please try again.', 'error');
          }
          return;
        }
        if (source && source !== 'business_profile_editor') return;
        if (isMailProvider(providerKey)) {
          closeMailPopup();
          if (wasMailOAuthRecentlyHandled(providerKey)) {
            clearMailOAuthPolling();
            setConnectingMailProvider((current) => (current === providerKey ? null : current));
            return;
          }
          let connected = false;
          try {
            const statusRes = await apiClient.get(`/api/v1/tool-mail/oauth/${providerKey}/status`, {
              params: { business_profile_id: profile.id },
            });
            connected = isMailStatusConnectedForCurrentUser(statusRes.data);
          } catch (error) {
            console.error(`Failed verifying ${providerKey} after OAuth callback:`, error);
          }
          if (connected) {
            rememberMailOAuthOutcome(providerKey, true);
            clearMailOAuthPolling();
            await fetchIntegrationData();
            setConnecting(false);
            setConnectingMailProvider((current) => (current === providerKey ? null : current));
            addToast(`${MAIL_PROVIDER_META[providerKey].label} connected. Status refreshed.`, 'success');
          }
          return;
        }
        if (isMcpProvider(providerKey)) {
          return;
        }
        const shouldHandleAsAccountingIntegration = Boolean(
          connId || (providerKey && providerInfoByKey.has(providerKey))
        );
        if (!shouldHandleAsAccountingIntegration) {
          return;
        }
        clearMailOAuthPolling();
        closeMailPopup();
        let callbackErrorMessage: string | null = null;
        if (providerKey && connId && providerKey !== 'truelayer') {
          try {
            await apiClient.post('/api/v1/integrations/callback', null, {
              params: {
                provider: providerKey,
                connection_id: connId,
                business_profile_id: profile.id,
              },
            });
          } catch (error: any) {
            callbackErrorMessage = error?.response?.data?.detail || error?.message || null;
          }
        }
        const checkRes = await apiClient.get('/api/v1/integrations', {
          params: { business_profile_id: profile.id, scope: 'mine' },
        });
        const nextRows = (checkRes.data || []) as Integration[];
        setMyAccountingIntegrations(nextRows);
        await fetchIntegrationData();
        const connected = providerKey
          ? (
            providerKey === 'truelayer' && connId
              ? nextRows.some((i) => i.id === connId && i.status !== 'disconnected')
              : nextRows.some((i) => i.provider === providerKey && i.status !== 'disconnected')
          )
          : false;
        setConnecting(false);
        setConnectingMailProvider(null);
        if (connected) {
          addToast('Integration connected. Status refreshed.', 'success');
        } else {
          addToast(callbackErrorMessage || 'Connection may have failed. Please try again.', 'error');
        }
        if (accountingFlowKey) {
          try {
            localStorage.removeItem(accountingFlowKey);
          } catch {
            // ignore
          }
        }
        return;
      }

      if (payload.type === 'OAUTH_ERROR') {
        if (source === 'agent_ping' && providerKey === 'slack') {
          closeSlackInstallPopup();
          setConnectingSlackInstall(false);
          addToast(String(payload.error || 'Slack install failed.'), 'error');
          return;
        }
        if (source === 'finance_oauth') {
          clearBusinessOpsOAuthPolling();
          closeBusinessOpsPopup();
          setConnectingBusinessOpsProvider(null);
          addToast(String(payload.error || 'OAuth authorization failed.'), 'error');
          return;
        }
        if (source && source !== 'business_profile_editor') return;
        clearMailOAuthPolling();
        closeMailPopup();
        if (isMailProvider(providerKey)) {
          rememberMailOAuthOutcome(providerKey, false);
        }
        setConnectingMailProvider(null);
        setConnecting(false);
        if (accountingFlowKey) {
          try {
            localStorage.removeItem(accountingFlowKey);
          } catch {
            // ignore
          }
        }
        addToast(String(payload.error || 'OAuth authorization failed.'), 'error');
        return;
      }

      if (payload.type === 'MCP_OAUTH_SUCCESS') {
        if (!isMcpProvider(providerKey)) {
          return;
        }
        clearMcpOAuthPolling();
        closeMcpPopup();
        setConnectingMcpProvider(null);
        if (isOverlord) {
          await fetchMcpIntegrations();
        }
        addToast(`Connected ${providerKey || 'integration'}`, 'success');
        return;
      }

      if (payload.type === 'MCP_OAUTH_ERROR') {
        if (!isMcpProvider(providerKey)) {
          return;
        }
        clearMcpOAuthPolling();
        setConnectingMcpProvider(null);
        addToast(String(payload.error || 'OAuth failed'), 'error');
      }
    };

    void processOAuthEvent(readLatestOAuthEvent());

    const onStorage = (event: StorageEvent) => {
      if (event.key !== OAUTH_EVENT_KEY) return;
      const payload = readOAuthEvent(event.newValue);
      void processOAuthEvent(payload);
    };

    const onMessage = (event: MessageEvent) => {
      if (event.origin !== window.location.origin) return;
      const data = event.data || {};
      const type = String(data.type || '').trim();
      if (
        type !== 'OAUTH_SUCCESS' &&
        type !== 'OAUTH_ERROR' &&
        type !== 'MCP_OAUTH_SUCCESS' &&
        type !== 'MCP_OAUTH_ERROR' &&
        type !== 'ENGINEERING_OAUTH_SUCCESS' &&
        type !== 'ENGINEERING_OAUTH_ERROR'
      ) {
        return;
      }

      const normalizedType: OAuthEventPayload['type'] =
        type === 'ENGINEERING_OAUTH_SUCCESS'
          ? 'MCP_OAUTH_SUCCESS'
          : type === 'ENGINEERING_OAUTH_ERROR'
            ? 'MCP_OAUTH_ERROR'
            : (type as OAuthEventPayload['type']);

      const payload: OAuthEventPayload = {
        type: normalizedType,
        event_id: String(data.event_id || `msg-${Date.now()}-${Math.random()}`),
        emitted_at: new Date().toISOString(),
        source: data.source,
        provider: data.provider,
        connection_id: data.connectionId || data.connection_id,
        business_profile_id: data.businessProfileId || data.business_profile_id,
        return_to: data.returnTo || data.return_to,
        pending_id: data.pendingId || data.pending_id,
        error: data.error,
      };
      void processOAuthEvent(payload);
    };

    window.addEventListener('storage', onStorage);
    window.addEventListener('message', onMessage);
    return () => {
      window.removeEventListener('storage', onStorage);
      window.removeEventListener('message', onMessage);
    };
  }, [
    accountingFlowKey,
    addToast,
    clearBusinessOpsOAuthPolling,
    clearMcpOAuthPolling,
    clearMailOAuthPolling,
    closeBusinessOpsPopup,
    closeMcpPopup,
    closeSlackInstallPopup,
    closeMailPopup,
    fetchCommunicationSessions,
    fetchBusinessOpsIntegrations,
    fetchIntegrationData,
    fetchSlackInstallations,
    fetchMcpIntegrations,
    isMailStatusConnectedForCurrentUser,
    isCreating,
    isOverlord,
    loadCommunicationIdentities,
    profile,
    rememberMailOAuthOutcome,
    wasMailOAuthRecentlyHandled,
  ]);

  const fetchMembers = async () => {
    if (!profile) return;
    setLoadingMembers(true);
    try {
      const response = await apiClient.get(`/api/v1/business-profiles/${profile.id}/members`);
      const rows = Array.isArray(response.data) ? (response.data as Member[]) : [];
      setMembers(rows);
      const me = resolveCurrentUserMembership(rows, user);
      setCurrentMemberRole(me?.role ?? null);
    } catch (error) {
      console.error('Failed to fetch members:', error);
      addToast('Failed to load team members', 'error');
    } finally {
      setLoadingMembers(false);
    }
  };

  const handleInvite = async () => {
    if (!profile || !inviteEmail) return;
    try {
      const response = await apiClient.post(`/api/v1/business-profiles/${profile.id}/members`, {
        email: inviteEmail,
        role: inviteRole
      });
      const message = response.data?.message || `Invitation sent to ${inviteEmail}`;
      addToast(message, 'success');
      setInviteEmail('');
      fetchMembers();
    } catch (error: any) {
      const detail = error.response?.data?.detail || 'Failed to invite member';
      addToast(detail, 'error');
    }
  };

  const handleRemoveMember = async (userId: string) => {
    if (!profile) return;
    const shouldRemove = await confirm({
      title: 'Remove Team Member',
      message: 'Are you sure you want to remove this member?',
      confirmText: 'Remove',
      destructive: true,
    });
    if (!shouldRemove) return;

    try {
      await apiClient.delete(`/api/v1/business-profiles/${profile.id}/members/${userId}`);
      addToast('Member removed', 'success');
      fetchMembers();
    } catch (error) {
      addToast('Failed to remove member', 'error');
    }
  };

  const canEditAuditSettings = currentMemberRole === 'owner' || currentMemberRole === 'accountant';
  const canManageAiWorkspaces = currentMemberRole === 'owner';
  const ownerManagedAiWorkspaces = (aiWorkspaceAccess?.workspaces || []).filter(
    (row) => Boolean(row.business_admin_toggleable) && resolveAiToggleVisibility(row).visible
  );
  const ownerManagedAiFeatures = (aiWorkspaceAccess?.features || []).filter(
    (row) => Boolean(row.business_admin_toggleable) && resolveAiToggleVisibility(row).visible
  );
  const visibleOwnerManagedAiFeatures = ownerManagedAiFeatures;
  const showOwnerManagedAiWorkspaces = loadingAiWorkspaceAccess || ownerManagedAiWorkspaces.length > 0;
  const showOwnerManagedAiFeatures = loadingAiWorkspaceAccess || visibleOwnerManagedAiFeatures.length > 0;
  const showOwnerManagedAiControls = showOwnerManagedAiWorkspaces || showOwnerManagedAiFeatures;
  const workspaceAuditFeature = (aiWorkspaceAccess?.features || []).find(
    (row) => row.key === WORKSPACE_AUDIT_FEATURE_KEY
  ) || null;
  const isWorkspaceAuditAccessible = workspaceAuditFeature ? workspaceAuditFeature.accessible : true;
  const auditControlsDisabled =
    isCreating || loadingAuditSettings || loadingAiWorkspaceAccess || !canEditAuditSettings || !isWorkspaceAuditAccessible;
  const workspaceAuditHint = !workspaceAuditFeature || isWorkspaceAuditAccessible
    ? null
    : !workspaceAuditFeature.platform_enabled
      ? 'Workspace audit is disabled by Overlord.'
      : !workspaceAuditFeature.business_enabled
        ? 'Workspace audit is disabled for this business.'
        : workspaceAuditFeature.superadmin_only
          ? 'Workspace audit is currently restricted to superadmin.'
          : 'Workspace audit is not available for this business.';
  const industryOptions = useMemo(
    () => buildBusinessProfileIndustryOptions(formData.industry),
    [formData.industry]
  );

  const handleSave = async () => {
    setSaving(true);
    try {
      if (isCreating || profileSettingsDirty) {
        await onSave(formData);
      }
      if (profile && !isCreating && auditSettingsDirty && canEditAuditSettings) {
        await apiClient.put(`/api/v1/business-settings/${profile.id}/audit`, auditSettings);
      }
      onClose();
    } catch (error: any) {
      console.error('Failed to save profile:', error);
      const detail =
        error?.response?.data?.detail ||
        error?.response?.data?.message ||
        'Failed to save business profile changes';
      addToast(String(detail), 'error');
    } finally {
      setSaving(false);
    }
  };

  const mcpStatusLabel = (row: McpConfig | undefined | null) => {
    if (!row) return 'Not connected';
    if (row.provider === 'google_workspace') {
      return describeGoogleWorkspaceConnection(row).label;
    }
    if (!row.has_token) return 'Not connected';
    if (row.last_error) return 'Error';
    return 'Connected';
  };

  const getVisibleProviderIntegrations = useCallback((providerKey: string) => {
    return accountingIntegrations.filter(
      (row) => row.provider === providerKey && row.status !== 'disconnected'
    );
  }, [accountingIntegrations]);

  const getCurrentUserProviderIntegrations = useCallback((
    providerKey: string,
    ownershipScope: 'user' | 'business',
  ) => {
    const sourceRows = ownershipScope === 'business' ? accountingIntegrations : myAccountingIntegrations;
    return sourceRows.filter(
      (row) => row.provider === providerKey && row.status !== 'disconnected'
    );
  }, [accountingIntegrations, myAccountingIntegrations]);

  const getCurrentUserProviderIntegration = useCallback((
    providerKey: string,
    ownershipScope: 'user' | 'business',
  ) => {
    return getCurrentUserProviderIntegrations(providerKey, ownershipScope)[0] || null;
  }, [getCurrentUserProviderIntegrations]);

  const getOtherUserProviderIntegrations = useCallback((providerKey: string) => {
    const currentIds = new Set(
      myAccountingIntegrations
        .filter((row) => row.provider === providerKey && row.status !== 'disconnected')
        .map((row) => row.id),
    );
    return getVisibleProviderIntegrations(providerKey).filter((row) => !currentIds.has(row.id));
  }, [getVisibleProviderIntegrations, myAccountingIntegrations]);

  const getAccountingProviderStatus = (providerIntegrations: Integration[]) => {
    if (providerIntegrations.length > 0) {
      if (providerIntegrations.some((row) => row.status === 'error')) return { label: 'Error', dot: 'bg-red-500' };
      if (providerIntegrations.some((row) => row.status === 'expired')) return { label: 'Needs Re-auth', dot: 'bg-yellow-500' };
      return { label: 'Connected', dot: 'bg-emerald-500' };
    }
    return { label: 'Not Connected', dot: 'bg-muted-foreground/50' };
  };

  const getBusinessOpsIntegration = useCallback((providerKey: BusinessOpsProvider) => {
    return (
      businessOpsIntegrations.find(
        (row) => row.provider === providerKey && row.status !== 'disconnected'
      ) || null
    );
  }, [businessOpsIntegrations]);

  const getBusinessOpsProviderStatus = (connection: FinanceOAuthConnection | null) => {
    if (connection) {
      if (connection.status === 'error') return { label: 'Error', dot: 'bg-red-500' };
      if (connection.status === 'expired') return { label: 'Needs Re-auth', dot: 'bg-yellow-500' };
      return { label: 'Connected', dot: 'bg-emerald-500' };
    }
    return { label: 'Not connected', dot: 'bg-muted-foreground/50' };
  };

  const getBusinessOpsProviderAvailability = (provider: BusinessOpsProvider) => {
    const meta = BUSINESS_OPS_PROVIDER_META[provider];
    const { isPreview, superadminOnly, providerEnabled, providerAccessible, visible } =
      resolvePlatformProviderVisibility(provider, {
        fallbackEnabled: meta.enabled,
        fallbackPreview: meta.preview,
      });
    return {
      isPreview,
      superadminOnly,
      providerEnabled,
      providerAccessible,
      visible,
    };
  };

  const getConflictingBusinessOpsIntegration = useCallback(
    (providerKey: BusinessOpsProvider) => {
      const targetSlot = BUSINESS_OPS_PROVIDER_META[providerKey].slot;
      return (
        businessOpsIntegrations.find(
          (row) =>
            row.provider !== providerKey &&
            row.status !== 'disconnected' &&
            BUSINESS_OPS_PROVIDER_META[row.provider as BusinessOpsProvider]?.slot === targetSlot,
        ) || null
      );
    },
    [businessOpsIntegrations],
  );

  const accountingProviders = providers.filter((provider) => {
    const source = provider.source ?? 'accountingcli';
    return (
      provider.key !== 'truelayer' &&
      source === 'accountingcli' &&
      resolvePlatformProviderVisibility(provider.key, { providerInfo: provider }).visible
    );
  });

  const activeExternalAccountingProvider = useMemo(
    () =>
      accountingProviders.find((provider) => {
        const ownershipScope =
          provider.ownership_scope ?? (provider.key === 'truelayer' ? 'business' : 'user');
        const integrations = getCurrentUserProviderIntegrations(provider.key, ownershipScope);
        return integrations.some((row) => row.status !== 'disconnected');
      }) || null,
    [accountingProviders, getCurrentUserProviderIntegrations]
  );

  const bankProviders = providers.filter((provider) => {
    const source = provider.source ?? 'accountingcli';
    return (
      (provider.key === 'truelayer' ||
        source === 'truelayer' ||
        provider.key === 'plaid' ||
        source === 'plaid') &&
      resolvePlatformProviderVisibility(provider.key, { providerInfo: provider }).visible
    );
  });

  const mcpProviderItems = useMemo(
    () =>
      [
        {
          key: 'google_workspace' as const,
          label: 'Google Workspace',
          blurb: 'Your Gmail, Calendar, Sheets, and Docs account for chat, scheduling, and artifact export',
        },
        { key: 'github_mcp' as const, label: 'GitHub', blurb: 'Repos and pull requests' },
        { key: 'linear_mcp' as const, label: 'Linear', blurb: 'Issues and project workflow' },
        { key: 'notion_mcp' as const, label: 'Notion', blurb: 'Docs and databases' },
      ] as const,
    []
  );

  const visibleMcpProviderItems = useMemo(() => {
    if (loadingAiWorkspaceAccess && !aiWorkspaceAccess) return [];
    const hasWorkspaceAccessData = Boolean(aiWorkspaceAccess?.workspaces?.length);
    if (!hasWorkspaceAccessData) {
      return mcpProviderItems.filter((item) => resolvePlatformProviderVisibility(item.key).visible);
    }

    return mcpProviderItems.filter((item) => {
      const toolTag = mcpProviderToToolTag(item.key);
      const usedIn = (['engineering', 'finance', 'growth'] as const).filter((domain) =>
        getToolsIntendedForOpsDomain(domain).includes(toolTag)
      );
      return (
        usedIn.some((domain) => enabledWorkspaceKeys.has(domain)) &&
        resolvePlatformProviderVisibility(item.key).visible
      );
    });
  }, [
    aiWorkspaceAccess,
    aiWorkspaceAccess?.workspaces,
    enabledWorkspaceKeys,
    loadingAiWorkspaceAccess,
    mcpProviderItems,
    resolvePlatformProviderVisibility,
  ]);
  const visibleMailProviders = useMemo(
    () =>
      (['gmail', 'outlook'] as const).filter((provider) =>
        resolvePlatformProviderVisibility(provider, {
          providerInfo: providerInfoByKey.get(provider),
          fallbackEnabled: provider === 'gmail',
          fallbackPreview: MAIL_PROVIDER_META[provider].preview,
        }).visible,
      ),
    [providerInfoByKey, resolvePlatformProviderVisibility],
  );
  const visibleBusinessOpsSections = useMemo(
    () =>
      (
        [
          {
            key: 'crm',
            title: 'CRM Integration',
            description: 'Choose one CRM provider for customer context and operating signals.',
            providers: ['attio'] as const,
          },
          {
            key: 'revenue',
            title: 'Revenue Integration',
            description: 'Choose one revenue provider for billing, payments context and revenue operations.',
            providers: ['stripe'] as const,
          },
        ] as const
      )
        .map((section) => ({
          ...section,
          providers: section.providers.filter((provider) =>
            resolvePlatformProviderVisibility(provider, {
              fallbackEnabled: BUSINESS_OPS_PROVIDER_META[provider].enabled,
              fallbackPreview: BUSINESS_OPS_PROVIDER_META[provider].preview,
            }).visible,
          ),
        }))
        .filter((section) => section.providers.length > 0),
    [resolvePlatformProviderVisibility],
  );
  const renderLedgerSectionContent = () => {
    if (!activeLedgerSection) return null;

    const meta = LEDGER_SECTION_META[activeLedgerSection];
    const rows = ledgerSectionData[activeLedgerSection];

    if (loadingLedgerSection && !rows) {
      return (
        <div className="flex justify-center py-8">
          <div className="h-6 w-6 animate-spin rounded-full border-2 border-primary border-t-transparent" />
        </div>
      );
    }

    if (!rows || rows.length === 0) {
      return (
        <div className="rounded-lg border border-dashed border-border bg-secondary/10 p-4 text-sm text-muted-foreground">
          {meta.emptyText}
        </div>
      );
    }

    if (activeLedgerSection === 'accounts') {
      return (
        <div className="space-y-2">
          {(rows as LedgerAccountRecord[]).map((row) => (
            <div key={row.id} className="rounded-lg border border-border bg-secondary/10 p-3">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="text-sm font-semibold text-foreground">{row.code} · {row.name}</p>
                  <p className="text-xs text-muted-foreground">
                    {row.account_type.replaceAll('_', ' ')}
                    {row.reporting_group ? ` · ${row.reporting_group}` : ''}
                    {row.default_tax_code ? ` · default ${row.default_tax_code}` : ''}
                    {row.currency ? ` · ${row.currency}` : ''}
                  </p>
                  {row.conversation_tags && row.conversation_tags.length > 0 ? (
                    <div className="mt-2 flex flex-wrap gap-1">
                      {row.conversation_tags.slice(0, 6).map((tag) => (
                        <Badge key={`${row.id}-${tag}`} variant="secondary" className="bg-card text-[10px] text-muted-foreground">
                          {tag}
                        </Badge>
                      ))}
                    </div>
                  ) : null}
                </div>
                <Badge variant="outline" className="bg-card text-[11px]">
                  {row.active ? row.normal_balance ? `${row.normal_balance} / active` : 'Active' : 'Inactive'}
                </Badge>
              </div>
            </div>
          ))}
        </div>
      );
    }

    if (activeLedgerSection === 'liquiditySources') {
      return (
        <div className="space-y-2">
          {(rows as LedgerLiquiditySourceRecord[]).map((row) => {
            const selectedAccountId = row.mapped_account_id || '';
            const providerIcon = getProviderIcon(row.provider);
            return (
              <div key={row.id} className="rounded-lg border border-border bg-secondary/10 p-3">
                <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      {providerIcon ? (
                        <img src={providerIcon} alt={row.provider} className="h-5 w-5 rounded-sm object-contain" />
                      ) : null}
                      <p className="text-sm font-semibold text-foreground">{row.display_name}</p>
                    </div>
                    <p className="text-xs text-muted-foreground">
                      {row.provider_label || row.provider}
                      {row.currency ? ` · ${row.currency}` : ''}
                      {row.external_account_id ? ` · ${row.external_account_id}` : ''}
                    </p>
                    <p className="mt-1 text-xs text-muted-foreground">
                      {row.mapped_account_code && row.mapped_account_name
                        ? `Mapped to ${row.mapped_account_code} · ${row.mapped_account_name}`
                        : row.suggested_account_code && row.suggested_account_name
                          ? `Suggested ${row.suggested_account_code} · ${row.suggested_account_name}`
                          : 'Not linked to a ledger account yet'}
                    </p>
                  </div>

                  <div className="grid gap-2 sm:min-w-[240px]">
                    <select
                      value={selectedAccountId}
                      onChange={(event) => void handleSaveLiquidityMapping(row, event.target.value)}
                      disabled={savingLiquiditySourceId === row.id || ledgerLiquidityAccountOptions.length === 0}
                      className="rounded-lg border border-border bg-card px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-primary/30 disabled:opacity-50"
                    >
                      <option value="" disabled>
                        Select ledger account
                      </option>
                      {ledgerLiquidityAccountOptions.map((account) => (
                        <option key={account.id} value={account.id}>
                          {account.code} · {account.name}
                        </option>
                      ))}
                    </select>
                    <div className="flex items-center justify-between gap-2">
                      <Badge variant="outline" className="bg-card text-[11px]">
                        {row.connection_status || 'active'}
                      </Badge>
                      {savingLiquiditySourceId === row.id ? (
                        <span className="text-[11px] text-muted-foreground">Saving…</span>
                      ) : null}
                    </div>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      );
    }

    if (activeLedgerSection === 'taxCodes') {
      return (
        <div className="space-y-2">
          {(rows as LedgerTaxCodeRecord[]).map((row) => (
            <div key={row.id} className="rounded-lg border border-border bg-secondary/10 p-3">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="text-sm font-semibold text-foreground">{row.code} · {row.name}</p>
                  <p className="text-xs text-muted-foreground">
                    {row.treatment_kind.replaceAll('_', ' ')} · {row.direction} · {row.regime}
                  </p>
                  <p className="mt-1 text-xs text-muted-foreground">
                    {row.price_basis ? `${row.price_basis} pricing` : 'exclusive pricing'}
                    {row.allowed_account_types?.length ? ` · ${row.allowed_account_types.join(', ')}` : ''}
                    {row.review_required ? ' · review required' : ''}
                  </p>
                  {row.box_mapping && Object.keys(row.box_mapping).length > 0 ? (
                    <div className="mt-2 flex flex-wrap gap-1">
                      {Object.entries(row.box_mapping).map(([box, source]) => (
                        <Badge key={`${row.id}-${box}`} variant="secondary" className="bg-card text-[10px] text-muted-foreground">
                          {box}: {String(source)}
                        </Badge>
                      ))}
                    </div>
                  ) : null}
                </div>
                <Badge variant="outline" className="bg-card text-[11px]">
                  {((row.rate ?? 0) <= 1 ? (row.rate ?? 0) * 100 : row.rate ?? 0).toFixed(2)}%
                </Badge>
              </div>
            </div>
          ))}
        </div>
      );
    }

    if (activeLedgerSection === 'journals') {
      return (
        <div className="space-y-2">
          {(rows as LedgerJournalEntryRecord[]).map((row) => (
            <div key={row.id} className="rounded-lg border border-border bg-secondary/10 p-3">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="text-sm font-semibold text-foreground">{row.memo || 'Journal entry'}</p>
                  <p className="text-xs text-muted-foreground">
                    {formatLedgerDate(row.entry_date)}
                    {row.line_count ? ` · ${row.line_count} lines` : ''}
                    {row.reversal_of_id ? ' · reversal' : ''}
                  </p>
                </div>
                <div className="text-right">
                  <p className="text-sm font-semibold text-foreground">{formatLedgerAmount(row.debit_total, row.currency)}</p>
                  <p className="text-xs text-muted-foreground">
                    Cr {formatLedgerAmount(row.credit_total, row.currency)}
                  </p>
                </div>
              </div>
            </div>
          ))}
        </div>
      );
    }

    if (activeLedgerSection === 'pendingProposals' || activeLedgerSection === 'proposals') {
      return (
        <div className="space-y-2">
          {(rows as LedgerJournalProposalRecord[]).map((row) => (
            <div key={row.id} className="rounded-lg border border-border bg-secondary/10 p-3">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="text-sm font-semibold text-foreground">{row.summary}</p>
                  <p className="text-xs text-muted-foreground">
                    {row.provider || 'internal'}
                    {row.created_at ? ` · ${formatLedgerDate(row.created_at)}` : ''}
                    {Number.isFinite(row.confidence_score) ? ` · ${(row.confidence_score * 100).toFixed(0)}% confidence` : ''}
                  </p>
                </div>
                <div className="text-right">
                  <Badge variant="outline" className="bg-card text-[11px]">
                    {row.status.replaceAll('_', ' ')}
                  </Badge>
                  <p className="mt-1 text-xs text-muted-foreground">
                    {formatLedgerAmount(row.gross_amount, row.currency)}
                  </p>
                </div>
              </div>
            </div>
          ))}
        </div>
      );
    }

    if (activeLedgerSection === 'vatPeriods') {
      return (
        <div className="space-y-2">
          {(rows as LedgerVatPeriodRecord[]).map((row) => (
            <div key={row.id} className="rounded-lg border border-border bg-secondary/10 p-3">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="text-sm font-semibold text-foreground">
                    {formatLedgerDate(row.start_date)} to {formatLedgerDate(row.end_date)}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    Due {formatLedgerDate(row.due_date)} · {row.regime}
                  </p>
                </div>
                <Badge variant="outline" className="bg-card text-[11px]">
                  {row.status.replaceAll('_', ' ')}
                </Badge>
              </div>
            </div>
          ))}
        </div>
      );
    }

    if (activeLedgerSection === 'draftVatReturns') {
      return (
        <div className="space-y-2">
          {(rows as LedgerVatReturnRecord[]).map((row) => {
            const summary = (row.summary || {}) as { boxes?: Record<string, number> };
            const box5 = Number(summary.boxes?.['5'] ?? 0);
            const box1 = Number(summary.boxes?.['1'] ?? 0);
            const box4 = Number(summary.boxes?.['4'] ?? 0);
            return (
              <div key={row.id} className="rounded-lg border border-border bg-secondary/10 p-3">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="text-sm font-semibold text-foreground">VAT return {row.tax_period_id.slice(0, 8)}</p>
                    <p className="text-xs text-muted-foreground">
                      Created {formatLedgerDate(row.created_at)}
                      {row.approved_at ? ` · approved ${formatLedgerDate(row.approved_at)}` : ''}
                    </p>
                  </div>
                  <Badge variant="outline" className="bg-card text-[11px]">
                    {row.status.replaceAll('_', ' ')}
                  </Badge>
                </div>
                <div className="mt-2 grid grid-cols-3 gap-2 text-xs text-muted-foreground">
                  <div>Box 1: {formatLedgerAmount(box1)}</div>
                  <div>Box 4: {formatLedgerAmount(box4)}</div>
                  <div>Box 5: {formatLedgerAmount(box5)}</div>
                </div>
              </div>
            );
          })}
        </div>
      );
    }

    if (activeLedgerSection === 'sourceObjects') {
      return (
        <div className="space-y-2">
          {(rows as LedgerSourceObjectRecord[]).map((row) => (
            <div key={row.id} className="rounded-lg border border-border bg-secondary/10 p-3">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="text-sm font-semibold text-foreground">
                    {row.description || `${row.provider} ${row.object_type}`}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {row.provider} · {row.object_type} · {row.external_id}
                  </p>
                </div>
                <div className="text-right">
                  <p className="text-sm font-semibold text-foreground">{formatLedgerAmount(row.amount, row.currency)}</p>
                  <p className="text-xs text-muted-foreground">
                    Seen {formatLedgerDate(row.observed_at || row.provider_updated_at)}
                  </p>
                </div>
              </div>
            </div>
          ))}
        </div>
      );
    }

    return null;
  };

  const renderLedgerCard = () => {
    const connection = ledgerOverview?.connection;
    const summary = ledgerOverview?.summary;
    const isConnected = Boolean(connection?.enabled);
    const status = isConnected
      ? { label: 'Connected', dot: 'bg-emerald-500' }
      : { label: 'Disconnected', dot: 'bg-muted-foreground/50' };
    const metrics: Array<{ key: LedgerDrilldownKey; label: string; value: number }> = [
      { key: 'accounts', label: 'Accounts', value: summary?.accounts_count ?? 0 },
      { key: 'liquiditySources', label: 'Liquidity Sources', value: summary?.liquidity_sources_count ?? 0 },
      { key: 'taxCodes', label: 'Tax Codes', value: summary?.tax_codes_count ?? 0 },
      { key: 'journals', label: 'Journals', value: summary?.journal_entries_count ?? 0 },
      { key: 'pendingProposals', label: 'Pending Review', value: summary?.pending_journal_proposals_count ?? 0 },
      { key: 'vatPeriods', label: 'VAT Periods', value: summary?.vat_periods_count ?? 0 },
      { key: 'draftVatReturns', label: 'Draft VAT Returns', value: summary?.draft_vat_returns_count ?? 0 },
      { key: 'sourceObjects', label: 'Source Objects', value: summary?.source_objects_count ?? 0 },
      { key: 'proposals', label: 'Proposals', value: summary?.journal_proposals_count ?? 0 },
    ];

    return (
      <div
        className={cn(
          'rounded-xl border p-4 transition-all',
          isConnected ? 'border-primary/40 bg-card' : 'border-border bg-secondary/30 hover:border-primary/30'
        )}
      >
        <div className="flex items-start gap-3">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center overflow-hidden rounded-lg border border-border bg-card sm:h-10 sm:w-10">
            <StimulirLogo className="h-7 w-7" />
          </div>

          <div className="min-w-0 flex-1">
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <p className="font-medium text-foreground">Stimulir Ledger</p>
                  <span
                    className={cn('inline-block h-2.5 w-2.5 rounded-full', status.dot)}
                    title={status.label}
                    aria-label={status.label}
                  />
                  <Badge variant="outline" className="bg-secondary/40 text-[11px]">
                    Internal
                  </Badge>
                </div>
                <p className="text-xs text-muted-foreground">
                  Internal chart of accounts, VAT workflow, journal proposals, and ledger reporting.
                </p>
                {isConnected && connection?.connected_at ? (
                  <p className="mt-1 text-xs text-muted-foreground">
                    Connected {new Date(connection.connected_at).toLocaleDateString()}
                  </p>
                ) : null}
              </div>

              {isConnected ? (
                <button
                  type="button"
                  onClick={() => setLedgerExpanded((current) => !current)}
                  className="inline-flex items-center gap-1 rounded-lg border border-border bg-card px-2.5 py-1.5 text-xs font-medium text-foreground hover:bg-secondary/50"
                >
                  Details
                  <ChevronRight className={cn('h-4 w-4 transition-transform', ledgerExpanded && 'rotate-90')} />
                </button>
              ) : null}
            </div>

            <div className="mt-2 flex flex-wrap gap-1.5">
              <span className="rounded-md border border-border bg-secondary/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                finance
              </span>
              <span className="rounded-md border border-border bg-secondary/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                source: stimulir
              </span>
              <span className="rounded-md border border-border bg-secondary/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                business scope
              </span>
              <span className="rounded-md border border-border bg-secondary/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                {status.label}
              </span>
              {isConnected && summary?.last_posted_at ? (
                <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground">
                  <Clock className="h-3 w-3" />
                  Last journal {new Date(summary.last_posted_at).toLocaleDateString()}
                </span>
              ) : null}
            </div>
          </div>
        </div>

        <div className="mt-3 grid grid-cols-1 gap-2 sm:flex sm:justify-end">
          {isConnected ? (
            <button
              type="button"
              onClick={() => void handleDisconnectLedger()}
              disabled={togglingLedgerConnection}
              className="w-full rounded-lg bg-secondary px-4 py-2 text-sm font-medium text-muted-foreground transition-all hover:bg-red-100 hover:text-red-700 disabled:opacity-50 sm:w-auto dark:hover:bg-red-900/30 dark:hover:text-red-400"
            >
              {togglingLedgerConnection ? 'Disconnecting…' : 'Disconnect'}
            </button>
          ) : (
            <button
              type="button"
              onClick={() => void handleConnectLedger()}
              disabled={togglingLedgerConnection}
              className="w-full rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50 sm:w-auto"
            >
              {togglingLedgerConnection ? 'Connecting…' : 'Connect'}
            </button>
          )}
        </div>

        <AnimatePresence initial={false}>
          {isConnected && ledgerExpanded ? (
            <motion.div
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: 'auto' }}
              exit={{ opacity: 0, height: 0 }}
              className="overflow-hidden"
            >
              <div className="mt-4 border-t border-border pt-4">
                {loadingLedgerOverview && !ledgerOverview ? (
                  <div className="flex justify-center py-6">
                    <div className="h-6 w-6 animate-spin rounded-full border-2 border-primary border-t-transparent" />
                  </div>
                ) : (
                  <>
                    <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                      {metrics.map((metric) => (
                        <button
                          key={metric.key}
                          type="button"
                          onClick={() => void handleOpenLedgerSection(metric.key)}
                          className={cn(
                            'rounded-lg border p-3 text-left transition-colors',
                            activeLedgerSection === metric.key
                              ? 'border-primary/50 bg-primary/10'
                              : 'border-border bg-secondary/20 hover:border-primary/30 hover:bg-secondary/30'
                          )}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <p className="text-[11px] uppercase tracking-[0.08em] text-muted-foreground">{metric.label}</p>
                            <ChevronRight
                              className={cn('h-4 w-4 text-muted-foreground transition-transform', activeLedgerSection === metric.key && 'rotate-90')}
                            />
                          </div>
                          <p className="mt-1 text-lg font-semibold text-foreground">{metric.value}</p>
                        </button>
                      ))}
                    </div>
                    <div className="mt-3 rounded-lg border border-border bg-secondary/20 p-3 text-xs text-muted-foreground">
                      {isConnected
                        ? 'Ledger is active for this business profile. External accounting providers stay visible for reference, but new accounting connections are locked until you disconnect Stimulir Ledger.'
                        : 'Connect Stimulir Ledger to seed the internal chart of accounts, VAT codes, and ledger review workflow for this business profile.'}
                    </div>
                    {activeLedgerSection ? (
                      <div className="mt-3 rounded-lg border border-border bg-card p-3">
                        <div className="mb-3 flex items-start justify-between gap-3">
                          <div>
                            <p className="text-sm font-semibold text-foreground">
                              {LEDGER_SECTION_META[activeLedgerSection].title}
                            </p>
                            <p className="text-xs text-muted-foreground">
                              {activeLedgerSection === 'liquiditySources'
                                ? 'Discover linked bank and Stripe sources, then map them onto ledger cash and clearing accounts.'
                                : 'Seeded ledger records for this business profile.'}
                            </p>
                          </div>
                          <div className="flex items-center gap-2">
                            {activeLedgerSection === 'liquiditySources' ? (
                              <button
                                type="button"
                                onClick={() => void handleImportLiquiditySources()}
                                disabled={importingLiquiditySources}
                                className="inline-flex items-center gap-1 rounded-lg border border-border bg-secondary/20 px-2.5 py-1.5 text-xs font-medium text-foreground hover:bg-secondary/40 disabled:opacity-50"
                              >
                                <Link2 className="h-3.5 w-3.5" />
                                {importingLiquiditySources ? 'Importing…' : 'Import sources'}
                              </button>
                            ) : null}
                            <button
                              type="button"
                              onClick={() => void fetchLedgerSection(activeLedgerSection, true)}
                              disabled={loadingLedgerSection}
                              className="inline-flex items-center gap-1 rounded-lg border border-border bg-secondary/20 px-2.5 py-1.5 text-xs font-medium text-foreground hover:bg-secondary/40 disabled:opacity-50"
                            >
                              <RefreshCw className={cn('h-3.5 w-3.5', loadingLedgerSection && 'animate-spin')} />
                              Refresh
                            </button>
                          </div>
                        </div>
                        {renderLedgerSectionContent()}
                      </div>
                    ) : null}
                  </>
                )}
              </div>
            </motion.div>
          ) : null}
        </AnimatePresence>
      </div>
    );
  };

  const renderFinanceProviderCard = (
    provider: Provider
  ) => {
    const isPreview = Boolean(provider.is_preview);
    const superadminOnly = Boolean(provider.superadmin_only);
    const canUseProvider = !superadminOnly || isOverlord;
    const platformEnabled = provider.platform_enabled ?? true;
    const providerEnabled = platformEnabled && canUseProvider;
    const providerSource = provider.source ?? 'accountingcli';
    const isTrueLayer = provider.key === 'truelayer';
    const isPlaid = provider.key === 'plaid';
    const isBanking = isTrueLayer || isPlaid;
    const ownershipScope =
      provider.ownership_scope ?? (isBanking ? 'business' : 'user');
    const allProviderIntegrations = getVisibleProviderIntegrations(provider.key);
    const providerIntegrations = getCurrentUserProviderIntegrations(provider.key, ownershipScope);
    const providerIntegration = getCurrentUserProviderIntegration(provider.key, ownershipScope);
    const otherUserProviderIntegrations =
      ownershipScope === 'user' ? getOtherUserProviderIntegrations(provider.key) : [];
    const visibleProviderIntegrationCount = allProviderIntegrations.length;
    const isCurrent = providerIntegrations.length > 0;
    const ledgerConnected = Boolean(ledgerOverview?.connection?.enabled);
    const ledgerLocksProvider = ledgerConnected && !isBanking;
    const lockedByActiveAccountingProvider =
      !isBanking &&
      !isCurrent &&
      Boolean(activeExternalAccountingProvider && activeExternalAccountingProvider.key !== provider.key);
    const status = ledgerLocksProvider && !providerIntegration
      ? { label: 'Managed by Ledger', dot: 'bg-primary/70' }
      : lockedByActiveAccountingProvider
        ? {
            label: `Using ${activeExternalAccountingProvider?.display_name || 'another provider'}`,
            dot: 'bg-primary/70',
          }
      : providerEnabled
        ? getAccountingProviderStatus(providerIntegrations)
        : {
            label: superadminOnly && !isOverlord ? 'Superadmin only' : 'Disabled',
            dot: 'bg-zinc-400',
          };
    const canConnect = Boolean(
      providerEnabled &&
      !ledgerLocksProvider &&
      !lockedByActiveAccountingProvider &&
      (isTrueLayer || !providerIntegration)
    );
    const canSync = Boolean(providerIntegration?.status === 'active' && !ledgerLocksProvider);
    const syncFrequencyValue = BANK_SYNC_OPTIONS.some(
      (option) => option.value === providerIntegration?.sync_frequency
    )
      ? String(providerIntegration?.sync_frequency)
      : 'manual';
    const connectedAt = providerIntegration?.connected_at;
    const lastSyncAt = providerIntegration?.last_sync_at;
    const tenantName = providerIntegration?.tenant_name;
    const ownerEmail = String(providerIntegration?.owner_email || '').trim();
    const errorMessage = providerIntegration?.error_message;
    const consentExpiresAt = providerIntegration?.consent_expires_at;
    const connectedAccountCount = providerIntegration?.connected_account_count;
    const showRenewConsent =
      isTrueLayer &&
      Boolean(providerIntegration) &&
      providerIntegration?.status !== 'expired' &&
      isTrueLayerConsentExpiringSoon(consentExpiresAt);
    const otherUserLabels = Array.from(
      new Set(
        otherUserProviderIntegrations
          .map((row) => String(row.owner_email || '').trim())
          .filter(Boolean)
      )
    );
    const otherUserSummary = otherUserLabels.slice(0, 2).join(', ');
    const otherUserSuffix =
      otherUserLabels.length > 2 ? ` +${otherUserLabels.length - 2} more` : '';
    const ownerLabel =
      ownerEmail && currentUserEmail && ownerEmail.toLowerCase() === currentUserEmail
        ? 'Connected by you'
        : ownerEmail
          ? `Connected by ${ownerEmail}`
          : null;
    const providerIcon = getProviderIcon(provider.key);

    return (
      <div
        key={provider.key}
        className={cn(
          "rounded-xl border transition-all p-4",
          isCurrent
            ? "bg-card border-primary/40"
            : ledgerLocksProvider || lockedByActiveAccountingProvider
              ? "bg-secondary/20 border-border opacity-60"
            : "bg-secondary/30 border-border hover:border-primary/30",
        )}
      >
        <div className="flex items-start gap-3">
          <div className="h-9 w-9 sm:h-10 sm:w-10 rounded-lg border border-border bg-card flex items-center justify-center flex-shrink-0 overflow-hidden">
            {providerIcon ? (
              <img
                src={providerIcon}
                alt={provider.display_name}
                className={cn(
                  "h-7 w-7",
                  !providerEnabled && !isCurrent && !isPreview && "grayscale"
                )}
              />
            ) : (
              <Link2 className="h-4 w-4 text-muted-foreground" />
            )}
          </div>

          <div className="min-w-0 flex-1">
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <p className="font-medium text-foreground">{provider.display_name}</p>
                  <span
                    className={cn("inline-block h-2.5 w-2.5 rounded-full", status.dot)}
                    title={status.label}
                    aria-label={status.label}
                  />
                  {isPreview ? (
                    <PreviewIndicator responsive className="bg-secondary/50 px-2 text-[11px]" />
                  ) : null}
                  {superadminOnly ? (
                    <span className="rounded-md border border-border bg-secondary/50 px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                      Superadmin only
                    </span>
                  ) : null}
                </div>
                <p className="text-xs text-muted-foreground">
                  {ACCOUNTING_PROVIDER_META[provider.key]?.blurb || 'Accounting integration'}
                </p>
                {ownerLabel ? (
                  <p className="text-xs text-muted-foreground mt-1 truncate">
                    {ownerLabel}
                  </p>
                ) : null}
                {tenantName ? (
                  <p className="text-xs text-muted-foreground mt-1 truncate">
                    {tenantName}
                  </p>
                ) : null}
                {otherUserLabels.length > 0 ? (
                  <p className="mt-1 text-xs text-muted-foreground truncate">
                    {isCurrent ? 'Also connected by ' : 'Other users connected: '}
                    {otherUserSummary}
                    {otherUserSuffix}
                  </p>
                ) : null}
                {ledgerLocksProvider && !providerIntegration ? (
                  <p className="mt-1 text-xs text-muted-foreground">
                    Disconnect Stimulir Ledger to connect an external accounting provider.
                  </p>
                ) : null}
                {lockedByActiveAccountingProvider ? (
                  <p className="mt-1 text-xs text-muted-foreground">
                    Disconnect your {activeExternalAccountingProvider?.display_name || 'active provider'} connection to switch accounting providers.
                  </p>
                ) : null}
              </div>
            </div>

            <div className="mt-2 flex flex-wrap gap-1.5">
              <span
                className="rounded-md border border-border bg-secondary/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground"
                title="Workspace where this tool is intended to be used"
              >
                finance
              </span>
              <span className="rounded-md border border-border bg-secondary/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                source: {providerSource}
              </span>
              <span className="rounded-md border border-border bg-secondary/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                {ownershipScope === 'business' ? 'business scope' : 'user scope'}
              </span>
              <span className="rounded-md border border-border bg-secondary/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                {status.label}
              </span>
              {ownershipScope === 'user' && otherUserProviderIntegrations.length > 0 ? (
                <span className="rounded-md border border-border bg-secondary/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                  {otherUserProviderIntegrations.length} other user connection{otherUserProviderIntegrations.length === 1 ? '' : 's'}
                </span>
              ) : null}
              {isBanking && visibleProviderIntegrationCount > 0 ? (
                <span className="rounded-md border border-border bg-secondary/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                  {visibleProviderIntegrationCount} connection{visibleProviderIntegrationCount === 1 ? '' : 's'}
                </span>
              ) : null}
              {typeof connectedAccountCount === 'number' ? (
                <span className="rounded-md border border-border bg-secondary/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                  {connectedAccountCount} account{connectedAccountCount === 1 ? '' : 's'}
                </span>
              ) : null}
              {connectedAt ? (
                <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground">
                  <Clock className="h-3 w-3" />
                  Connected {new Date(connectedAt).toLocaleDateString()}
                </span>
              ) : null}
              {lastSyncAt ? (
                <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground">
                  <RefreshCw className="h-3 w-3" />
                  Last sync {new Date(lastSyncAt).toLocaleDateString()}
                </span>
              ) : null}
              {consentExpiresAt ? (
                <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground">
                  <Clock className="h-3 w-3" />
                  Consent until {new Date(consentExpiresAt).toLocaleDateString()}
                </span>
              ) : null}
              {errorMessage ? (
                <span className="inline-flex items-center gap-1 text-[11px] text-red-600">
                  <AlertCircle className="h-3 w-3" />
                  {errorMessage}
                </span>
              ) : null}
            </div>
            {isBanking && visibleProviderIntegrationCount > 1 ? (
              <div className="mt-2 space-y-1">
                {allProviderIntegrations.slice(0, 3).map((row) => (
                  <p key={row.id} className="text-[11px] text-muted-foreground truncate">
                    {(row.tenant_name || row.connection_id || row.id)} · {row.status}
                  </p>
                ))}
                {visibleProviderIntegrationCount > 3 ? (
                  <p className="text-[11px] text-muted-foreground">
                    +{visibleProviderIntegrationCount - 3} more connection{visibleProviderIntegrationCount - 3 === 1 ? '' : 's'}
                  </p>
                ) : null}
              </div>
            ) : null}
          </div>
        </div>

        {isCurrent && isBanking ? (
          <div className="mt-3 flex flex-col gap-1.5 sm:max-w-[220px]">
            <label className="text-[11px] font-medium uppercase tracking-[0.08em] text-muted-foreground">
              Feed sync schedule
            </label>
            <select
              value={syncFrequencyValue}
              disabled={updatingSyncIntegrationId === providerIntegration?.id}
              onChange={(event) => {
                if (!providerIntegration) return;
                void handleSyncFrequencyChange(providerIntegration, event.target.value);
              }}
              className="rounded-lg border border-border bg-card px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-primary/30 disabled:opacity-50"
            >
              {BANK_SYNC_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>
        ) : null}

        <div className="mt-3 grid grid-cols-1 gap-2 sm:flex sm:justify-end">
          {isCurrent ? (
            <>
              {isBanking ? (
                <button
                  type="button"
                  onClick={() => handleConnect(provider)}
                  disabled={connecting || plaidConnect.isProcessing}
                  className="w-full sm:w-auto px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
                >
                  {(connecting || plaidConnect.isProcessing)
                    ? (providerIntegration?.status === 'expired' ? 'Reconnecting...' : 'Connecting...')
                    : (providerIntegration?.status === 'expired' ? 'Reconnect bank' : 'Add bank')}
                </button>
              ) : null}
              {showRenewConsent && providerIntegration ? (
                <button
                  type="button"
                  onClick={() => void handleRenewTrueLayer(provider, providerIntegration)}
                  disabled={connecting}
                  className="w-full sm:w-auto px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
                >
                  {connecting ? 'Opening…' : 'Renew consent'}
                </button>
              ) : null}
              <button
                type="button"
                onClick={() => void handleSync(providerIntegration!)}
                disabled={syncing || !canSync}
                className="w-full sm:w-auto flex items-center justify-center gap-2 px-4 py-2 bg-secondary text-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
              >
                <span className="relative inline-flex h-3.5 w-3.5 items-center justify-center">
                  <RefreshCw className={cn("w-3.5 h-3.5", syncing && "animate-spin")} />
                  <Zap className="absolute h-2.5 w-2.5" />
                </span>
                {syncing ? 'Syncing…' : 'Sync Now'}
              </button>
              <button
                type="button"
                onClick={() => void handleDisconnect(providerIntegration!)}
                disabled={connecting}
                className="w-full sm:w-auto flex items-center justify-center gap-2 px-4 py-2 bg-secondary text-muted-foreground rounded-lg font-medium hover:bg-red-100 hover:text-red-700 dark:hover:bg-red-900/30 dark:hover:text-red-400 transition-all disabled:opacity-50"
              >
                <Link2Off className="w-4 h-4" />
                Disconnect
              </button>
            </>
          ) : canConnect ? (
            <button
              type="button"
              onClick={() => handleConnect(provider)}
              disabled={connecting}
              className="w-full sm:w-auto px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
            >
              {(connecting || plaidConnect.isProcessing) ? 'Connecting...' : (isBanking ? 'Add bank' : 'Connect')}
            </button>
          ) : (
            <button
              type="button"
              disabled
              className="w-full sm:w-auto px-4 py-2 bg-secondary text-muted-foreground rounded-lg text-sm font-medium cursor-not-allowed"
            >
              {ledgerLocksProvider
                ? 'Managed by Ledger'
                : lockedByActiveAccountingProvider
                  ? `Using ${activeExternalAccountingProvider?.display_name || 'another provider'}`
                : superadminOnly && !isOverlord
                ? 'Superadmin only'
                : providerEnabled
                  ? 'Connect'
                  : 'Disabled'}
            </button>
          )}
        </div>
      </div>
    );
  };

  const hybrieConfiguredProvidersByName = useMemo(
    () => new Map((hybrieByokMetadata?.providers || []).map((provider) => [provider.provider, provider])),
    [hybrieByokMetadata?.providers],
  );
  const hasHybrieProviderKeyDraft = HYBRIE_PROVIDER_ORDER.some((provider) => hybrieProviderKeys[provider].trim());

  const tabs = [
    { id: 'general' as const, label: 'General', icon: Building2, hidden: false },
    { id: 'team' as const, label: 'Team', icon: Users, disabled: isCreating, hidden: false },
    { id: 'integrations' as const, label: 'Integrations', icon: Link2, disabled: isCreating, hidden: false },
    { id: 'api-keys' as const, label: 'API Keys', icon: KeyRound, disabled: isCreating, hidden: !currentHybrieLicense },
    { id: 'workflows' as const, label: 'Workflows', icon: Settings2, hidden: false },
  ];

  return (
      <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      className={cn(
        'fixed inset-0 z-50 flex items-start justify-center bg-black/50 p-2 backdrop-blur-sm sm:items-center sm:p-4',
        isMobile ? 'overflow-hidden' : 'overflow-y-auto'
      )}
      onClick={onClose}
    >
      <motion.div
        initial={{ scale: 0.95, opacity: 0 }}
        animate={{ scale: 1, opacity: 1 }}
        exit={{ scale: 0.95, opacity: 0 }}
        onClick={(e) => e.stopPropagation()}
        className={cn(
          'my-2 flex w-full max-w-3xl self-start flex-col overflow-hidden rounded-[1.75rem] border border-border bg-card shadow-2xl sm:my-0 sm:self-auto sm:rounded-2xl',
          isMobile ? 'h-[calc(100dvh-1rem)] max-h-[calc(100dvh-1rem)]' : 'max-h-[90dvh]'
        )}
      >
        {/* Header */}
        <div className="px-4 sm:px-6 py-4 border-b border-border flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="p-2 bg-primary/10 rounded-lg">
              <Building2 className="w-5 h-5 text-primary" />
            </div>
            <div>
              <h2 className="text-lg font-semibold text-foreground">
                {isCreating ? 'Create Business Profile' : 'Edit Business Profile'}
              </h2>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={onClose}
              className="p-2 hover:bg-secondary rounded-lg transition-colors"
            >
              <X className="w-5 h-5 text-muted-foreground" />
            </button>
          </div>
        </div>

        {/* Tabs (scrollable on mobile with peek/fade) */}
        <div className="relative border-b border-border">
          <div className="overflow-x-auto scrollbar-hide px-4 sm:px-6 pt-3">
            <div className="flex min-w-max gap-0.5 sm:gap-2">
              {tabs.map(tab => {
                const Icon = tab.icon;
                if (tab.disabled || tab.hidden) return null;
                return (
                  <button
                    key={tab.id}
                    data-tutor-target-id={`profile.editor.tab.${tab.id}`}
                    onClick={() => handleTabSelect(tab.id)}
                    className={cn(
                      "shrink-0 whitespace-nowrap flex items-center gap-1 px-2 py-1 sm:px-4 sm:py-2 rounded-t-lg text-[11px] sm:text-sm font-medium transition-colors -mb-px",
                      activeTab === tab.id
                        ? "bg-card border border-border border-b-card text-foreground"
                        : "text-muted-foreground hover:text-foreground hover:bg-secondary/50"
                    )}
                  >
                    <Icon className="w-4 h-4" />
                    {tab.label}
                  </button>
                );
              })}
              <div className="w-12 shrink-0" />
            </div>
          </div>
          <div className="pointer-events-none absolute inset-y-0 right-0 w-14 bg-gradient-to-l from-card via-card/90 to-transparent" />
        </div>

        {/* Content */}
        <div
          className={cn(
            'min-h-0 flex-1 overscroll-contain px-4 pt-4 pb-8 [touch-action:pan-y] [-webkit-overflow-scrolling:touch] sm:px-6 sm:pt-6 sm:pb-6',
            isMobile ? 'overflow-y-scroll' : 'overflow-y-auto'
          )}
        >
          <AnimatePresence mode="wait">
            {activeTab === 'general' && (
              <motion.div
                key="general"
                initial={{ opacity: 0, x: -10 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, x: 10 }}
                className="space-y-6 pb-2"
              >
                <div>
                  <label className="block text-sm font-medium text-foreground mb-1.5">
                    Business Name *
                  </label>
                  <input
                    type="text"
                    value={formData.name}
                    onChange={(e) => setFormData(prev => ({ ...prev, name: e.target.value }))}
                    className="w-full px-4 py-2.5 bg-secondary/50 border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/50"
                    placeholder="Enter business name"
                  />
                </div>

                <div>
                  <label className="block text-sm font-medium text-foreground mb-1.5">
                    Industry
                  </label>
                  <select
                    value={formData.industry}
                    onChange={(e) => setFormData(prev => ({ ...prev, industry: e.target.value }))}
                    className="w-full px-4 py-2.5 bg-secondary/50 border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/50"
                  >
                    <option value="">Select industry</option>
                    {industryOptions.map((option) => (
                      <option key={option} value={option}>{option}</option>
                    ))}
                  </select>
                </div>

                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <div>
                    <label className="block text-sm font-medium text-foreground mb-1.5">
                      Company Size
                    </label>
                    <select
                      value={formData.metadata.size || ''}
                      onChange={(e) => setFormData(prev => ({
                        ...prev,
                        metadata: { ...prev.metadata, size: e.target.value }
                      }))}
                      className="w-full px-4 py-2.5 bg-secondary/50 border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/50"
                    >
                      <option value="">Select size</option>
                      <option value="1-10">1-10 employees</option>
                      <option value="11-50">11-50 employees</option>
                      <option value="51-200">51-200 employees</option>
                      <option value="201-500">201-500 employees</option>
                      <option value="500+">500+ employees</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-foreground mb-1.5">
                      Location
                    </label>
                    <input
                      type="text"
                      value={formData.metadata.location || ''}
                      onChange={(e) => setFormData(prev => ({
                        ...prev,
                        metadata: { ...prev.metadata, location: e.target.value }
                      }))}
                      className="w-full px-4 py-2.5 bg-secondary/50 border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/50"
                      placeholder="e.g., London, UK"
                    />
                  </div>
                </div>
              </motion.div>
            )}

            {activeTab === 'team' && (
              <motion.div
                key="team"
                initial={{ opacity: 0, x: -10 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, x: 10 }}
                className="space-y-6"
              >
                {/* Invite Section */}
                <div className="bg-secondary/30 p-4 rounded-xl border border-border" data-tutor-target-id="profile.team.invite_form">
                  <h3 className="text-sm font-semibold text-foreground mb-3 flex items-center gap-2">
                    <UserPlus className="w-4 h-4" />
                    Invite Team Member
                  </h3>
                  <div className="flex gap-2">
                    <div className="relative flex-1">
                      <Mail className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
                      <input
                        type="email"
                        value={inviteEmail}
                        onChange={(e) => setInviteEmail(e.target.value)}
                        className="w-full pl-10 pr-4 py-2 bg-card border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                        placeholder="colleague@company.com"
                      />
                    </div>
                    <select
                      value={inviteRole}
                      onChange={(e) => setInviteRole(e.target.value)}
                      className="px-3 py-2 bg-card border border-border rounded-lg text-sm focus:outline-none"
                    >
                      <option value="owner">Owner</option>
                      <option value="accountant">Accountant</option>
                      <option value="staff">Staff</option>
                      <option value="viewer">Viewer</option>
                    </select>
                    <button
                      onClick={handleInvite}
                      disabled={!inviteEmail}
                      className="px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
                    >
                      Invite
                    </button>
                  </div>
                  <p className="text-[11px] text-muted-foreground mt-2">
                    If they have not signed up yet, we will email an invite and auto-add them to this team after signup.
                  </p>
                </div>

                {/* Members List */}
                <div className="space-y-3">
                  <h3 className="text-xs font-bold text-muted-foreground uppercase tracking-wider">
                    Current Members ({members.length})
                  </h3>

                  {loadingMembers ? (
                    <div className="flex justify-center py-8">
                      <div className="w-6 h-6 border-2 border-primary border-t-transparent rounded-full animate-spin" />
                    </div>
                  ) : (
                    <div className="space-y-2">
                      {members.map((member) => (
                        <div key={member.id} className="flex items-center justify-between p-3 bg-secondary/20 rounded-lg border border-transparent hover:border-border transition-colors">
                          <div className="flex items-center gap-3">
                            <div className="w-10 h-10 rounded-full bg-primary/10 flex items-center justify-center text-primary font-bold overflow-hidden">
                              {member.avatar_url ? (
                                <img src={member.avatar_url} alt="" className="w-full h-full object-cover" />
                              ) : (
                                member.email[0].toUpperCase()
                              )}
                            </div>
                            <div>
                              <p className="text-sm font-medium text-foreground">{member.full_name || member.email}</p>
                              <div className="flex items-center gap-2">
                                <span className={cn(
                                  "text-[10px] px-1.5 py-0.5 rounded font-bold uppercase tracking-wider",
                                  member.role === 'owner' ? "bg-red-100 text-red-700" :
                                  member.role === 'accountant' ? "bg-purple-100 text-purple-700" :
                                  "bg-blue-100 text-blue-700"
                                )}>
                                  {member.role}
                                </span>
                                <span className="text-[10px] text-muted-foreground">Joined {new Date(member.joined_at).toLocaleDateString()}</span>
                              </div>
                            </div>
                          </div>
                          <button
                            onClick={() => handleRemoveMember(member.id)}
                            className="p-2 text-muted-foreground hover:text-destructive hover:bg-destructive/10 rounded-lg transition-colors"
                            title="Remove from team"
                          >
                            <Trash2 className="w-4 h-4" />
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </motion.div>
            )}

            {activeTab === 'integrations' && (
              <motion.div
                key="integrations"
                initial={{ opacity: 0, x: -10 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, x: 10 }}
                className="space-y-6"
              >
                {loadingIntegration ? (
                  <div className="flex justify-center py-12">
                    <div className="w-8 h-8 border-2 border-primary border-t-transparent rounded-full animate-spin" />
                  </div>
                ) : (
                  <>
                    <div className="rounded-xl border border-border bg-secondary/20 p-4">
                      <div className="mb-3 flex items-start justify-between gap-3">
                        <div>
                          <h3 className="text-sm font-semibold text-foreground">Accounting Integrations</h3>
                          <p className="text-xs text-muted-foreground">
                            Your accounting connection powers your workflows, and Stimulir Ledger augments your existing setup when enabled.
                          </p>
                        </div>
                      </div>

                      <div className="space-y-2">
                        {renderLedgerCard()}
                        {accountingProviders.map((provider) => renderFinanceProviderCard(provider))}
                      </div>

                      {accountingProviders.length === 0 ? (
                        <p className="mt-2 text-xs text-muted-foreground">No external accounting providers available.</p>
                      ) : null}
                    </div>

                    {bankProviders.length > 0 ? (
                      <div className="rounded-xl border border-border bg-secondary/20 p-4">
                        <div className="mb-3 flex items-start justify-between gap-3">
                          <div>
                            <h3 className="text-sm font-semibold text-foreground">Bank Integrations</h3>
                            <p className="text-xs text-muted-foreground">
                              Open banking bank-feed integrations for this business profile.
                            </p>
                          </div>
                        </div>
                        <div className="space-y-2">
                          {bankProviders.map((provider) => (
                            renderFinanceProviderCard(provider)
                          ))}
                        </div>
                      </div>
                    ) : null}
                  </>
                )}

                <div className="space-y-4">
                  {visibleBusinessOpsSections.map((slotSection) => (
                    <div key={slotSection.key} className="rounded-xl border border-border bg-secondary/20 p-4">
                      <div className="mb-3 flex items-start justify-between gap-3">
                        <div>
                          <h3 className="text-sm font-semibold text-foreground">{slotSection.title}</h3>
                          <p className="text-xs text-muted-foreground">{slotSection.description}</p>
                        </div>
                      </div>

                      <div className="space-y-2">
                        {slotSection.providers.map((provider) => {
                      const meta = BUSINESS_OPS_PROVIDER_META[provider];
                      const { isPreview, superadminOnly, providerEnabled, providerAccessible } =
                        getBusinessOpsProviderAvailability(provider);
                      const connection = getBusinessOpsIntegration(provider);
                      const conflictingConnection = getConflictingBusinessOpsIntegration(provider);
                      const status = getBusinessOpsProviderStatus(connection);
                      const workspaceLabel = connection?.external_workspace_name || connection?.external_workspace_id || null;
                      const accountLabel = connection?.external_account_name || connection?.external_account_id || null;
                      const isConnectingBusinessOps = connectingBusinessOpsProvider === provider;
                      const canConnectBusinessOps =
                        currentMemberRole === 'owner' &&
                        providerAccessible &&
                        !conflictingConnection &&
                        !connection;
                      const availabilityLabel = !providerEnabled
                        ? 'Disabled'
                        : superadminOnly && !isOverlord
                          ? 'Superadmin only'
                          : conflictingConnection
                            ? `Using ${BUSINESS_OPS_PROVIDER_META[conflictingConnection.provider as BusinessOpsProvider]?.label || conflictingConnection.provider}`
                          : status.label;

                          return (
                            <div
                              key={provider}
                              className={cn(
                                "rounded-xl border transition-all p-4",
                                connection
                                  ? "bg-card border-primary/40"
                                  : "bg-secondary/30 border-border hover:border-primary/30"
                              )}
                            >
                              <div className="flex items-start gap-3">
                                <div className="h-9 w-9 sm:h-10 sm:w-10 rounded-lg border border-border bg-card flex items-center justify-center flex-shrink-0 overflow-hidden">
                                  <BusinessOpsProviderLogo provider={provider} />
                                </div>

                                <div className="min-w-0 flex-1">
                                  <div className="flex items-start justify-between gap-3">
                                    <div className="min-w-0">
                                      <div className="flex items-center gap-2">
                                        <p className="font-medium text-foreground">{meta.label}</p>
                                        <span
                                          className={cn(
                                            "inline-block h-2.5 w-2.5 rounded-full",
                                            providerAccessible ? status.dot : 'bg-zinc-400',
                                          )}
                                          title={availabilityLabel}
                                          aria-label={availabilityLabel}
                                        />
                                        {isPreview ? (
                                          <PreviewIndicator responsive className="bg-secondary/50 px-2 text-[11px]" />
                                        ) : null}
                                        {superadminOnly ? (
                                          <span className="rounded-md border border-border bg-secondary/50 px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                                            Superadmin only
                                          </span>
                                        ) : null}
                                      </div>
                                      <p className="text-xs text-muted-foreground">{meta.blurb}</p>
                                      {workspaceLabel ? (
                                        <p className="text-xs text-muted-foreground mt-1 truncate">
                                          Workspace {workspaceLabel}
                                        </p>
                                      ) : null}
                                      {accountLabel ? (
                                        <p className="text-xs text-muted-foreground mt-1 truncate">
                                          Authorised as {accountLabel}
                                        </p>
                                      ) : null}
                                    </div>
                                  </div>

                                  <div className="mt-2 flex flex-wrap gap-1.5">
                                    <span className="rounded-md border border-border bg-secondary/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                                      {meta.slotLabel}
                                    </span>
                                    <span className="rounded-md border border-border bg-secondary/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                                      source: finance_oauth
                                    </span>
                                    <span className="rounded-md border border-border bg-secondary/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                                      business scope
                                    </span>
                                    <span className="rounded-md border border-border bg-secondary/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                                      {availabilityLabel}
                                    </span>
                                    {connection?.connected_at ? (
                                      <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground">
                                        <Clock className="h-3 w-3" />
                                        Connected {new Date(connection.connected_at).toLocaleDateString()}
                                      </span>
                                    ) : null}
                                    {connection?.last_validated_at ? (
                                      <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground">
                                        <RefreshCw className="h-3 w-3" />
                                        Validated {new Date(connection.last_validated_at).toLocaleDateString()}
                                      </span>
                                    ) : null}
                                    {connection?.last_error ? (
                                      <span className="inline-flex items-center gap-1 text-[11px] text-red-600">
                                        <AlertCircle className="h-3 w-3" />
                                        {connection.last_error}
                                      </span>
                                    ) : null}
                                    {conflictingConnection ? (
                                      <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground">
                                        <Clock className="h-3 w-3" />
                                        {BUSINESS_OPS_PROVIDER_META[conflictingConnection.provider as BusinessOpsProvider]?.label || conflictingConnection.provider}
                                        {' '}already occupies this {meta.slotLabel.toLowerCase()} slot
                                      </span>
                                    ) : null}
                                  </div>
                                </div>
                              </div>

                              <div className="mt-3 grid grid-cols-1 gap-2 sm:flex sm:justify-end">
                                {connection ? (
                                  <button
                                    type="button"
                                    onClick={() => void handleDisconnectBusinessOps(provider, connection)}
                                    disabled={Boolean(connectingBusinessOpsProvider)}
                                    className="w-full sm:w-auto flex items-center justify-center gap-2 px-4 py-2 bg-secondary text-muted-foreground rounded-lg font-medium hover:bg-red-100 hover:text-red-700 dark:hover:bg-red-900/30 dark:hover:text-red-400 transition-all disabled:opacity-50"
                                  >
                                    <Link2Off className="w-4 h-4" />
                                    {isConnectingBusinessOps ? 'Disconnecting...' : 'Disconnect'}
                                  </button>
                                ) : !providerEnabled ? (
                                  <button
                                    type="button"
                                    disabled
                                    className="w-full sm:w-auto px-4 py-2 bg-secondary text-muted-foreground rounded-lg text-sm font-medium cursor-not-allowed"
                                  >
                                    Disabled
                                  </button>
                                ) : superadminOnly && !isOverlord ? (
                                  <button
                                    type="button"
                                    disabled
                                    className="w-full sm:w-auto px-4 py-2 bg-secondary text-muted-foreground rounded-lg text-sm font-medium cursor-not-allowed"
                                  >
                                    Superadmin only
                                  </button>
                                ) : conflictingConnection ? (
                                  <button
                                    type="button"
                                    disabled
                                    className="w-full sm:w-auto px-4 py-2 bg-secondary text-muted-foreground rounded-lg text-sm font-medium cursor-not-allowed"
                                  >
                                    Using {BUSINESS_OPS_PROVIDER_META[conflictingConnection.provider as BusinessOpsProvider]?.label || conflictingConnection.provider}
                                  </button>
                                ) : (
                                  <button
                                    type="button"
                                    onClick={() => void handleConnectBusinessOps(provider)}
                                    disabled={!canConnectBusinessOps || Boolean(connectingBusinessOpsProvider)}
                                    className="w-full sm:w-auto px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
                                  >
                                    {isConnectingBusinessOps ? 'Connecting...' : currentMemberRole === 'owner' ? 'Connect' : 'Owner only'}
                                  </button>
                                )}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  ))}
                </div>

                {visibleMailProviders.length > 0 ? (
                  <div className="rounded-xl border border-border bg-secondary/20 p-4">
                    <div className="mb-3 flex items-start justify-between gap-3">
                      <div>
                        <h3 className="text-sm font-semibold text-foreground">Mail Integrations</h3>
                        <p className="text-xs text-muted-foreground">
                          Provider availability and preview labels are inherited from platform toggles.
                        </p>
                      </div>
                    </div>

                    <div className="space-y-2">
                    {visibleMailProviders.map((provider) => {
                      const meta = MAIL_PROVIDER_META[provider];
                      const providerInfo = providerInfoByKey.get(provider);
                      const { isPreview, superadminOnly, providerEnabled, providerAccessible } =
                        resolvePlatformProviderVisibility(provider, {
                          providerInfo,
                          fallbackEnabled: provider === 'gmail',
                          fallbackPreview: meta.preview,
                        });
                      const mailStatus = mailStatuses[provider] || { status: 'not_connected', connected_email: null, owner_user_id: null, ownership_scope: 'user' };
                      const currentUserId = String(user?.id || '').trim();
                      const currentUserEmail = String(user?.email || '').trim().toLowerCase();
                      const ownerUserId = String(mailStatus.owner_user_id || '').trim();
                      const ownerEmail = String(mailStatus.owner_email || '').trim().toLowerCase();
                      const connectedEmail = String(mailStatus.connected_email || '').trim().toLowerCase();
                      const mailOwnerMatchesCurrentUser = ownerUserId
                        ? Boolean(
                            (currentUserId && ownerUserId === currentUserId) ||
                            (currentUserEmail &&
                              ((ownerEmail && ownerEmail === currentUserEmail) ||
                                (connectedEmail && connectedEmail === currentUserEmail)))
                          )
                        : true;
                      const isConnected =
                        providerAccessible &&
                        mailStatus.status === 'connected' &&
                        (mailStatus.ownership_scope || 'user') === 'user' &&
                        mailOwnerMatchesCurrentUser;
                      const isConnectingMail = connectingMailProvider === provider;
                      return (
                        <div
                          key={provider}
                          className={cn(
                            "rounded-xl border border-border bg-secondary/30 p-4",
                          )}
                          aria-disabled={isPreview ? "true" : "false"}
                        >
                          <div className="flex items-start gap-3">
                          <div className="h-9 w-9 sm:h-10 sm:w-10 rounded-lg border border-border bg-card flex items-center justify-center flex-shrink-0">
                              <MailProviderLogo provider={provider} />
                            </div>

                            <div className="min-w-0 flex-1">
                              <div className="flex items-start justify-between gap-3">
                                <div className="min-w-0">
                                  <div className="flex items-center gap-2">
                                    <p className="font-medium text-foreground">{meta.label}</p>
                                    <span
                                      className={cn(
                                        "inline-block h-2.5 w-2.5 rounded-full",
                                        isPreview ? "bg-slate-400" : isConnected ? "bg-emerald-500" : "bg-muted-foreground/50",
                                      )}
                                    />
                                    {isPreview ? (
                                      <PreviewIndicator responsive className="bg-secondary/50 px-2 text-[11px]" />
                                    ) : null}
                                    {superadminOnly ? (
                                      <span className="rounded-md border border-border bg-secondary/50 px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                                        Superadmin only
                                      </span>
                                    ) : null}
                                  </div>
                                  <p className="text-xs text-muted-foreground">{meta.blurb}</p>
                                </div>
                              </div>

                              <div className="mt-2 flex flex-wrap gap-1.5">
                                <span className="rounded-md border border-border bg-secondary/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                                  mail
                                </span>
                                <span className="rounded-md border border-border bg-secondary/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                                  source: mailcli
                                </span>
                                {isPreview ? (
                                  <span className="rounded-md border border-border bg-secondary/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                                    {!providerEnabled ? 'Disabled' : 'Not connected'}
                                  </span>
                                ) : (
                                  <span className="rounded-md border border-border bg-secondary/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                                    {!providerEnabled
                                      ? 'Disabled'
                                      : superadminOnly && !isOverlord
                                        ? 'Superadmin only'
                                        : isConnected
                                          ? 'Connected'
                                          : 'Not connected'}
                                  </span>
                                )}
                                {!isPreview && isConnected && mailStatus.connected_email ? (
                                  <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground">
                                    <Clock className="h-3 w-3" />
                                    {mailStatus.connected_email}
                                  </span>
                                ) : null}
                              </div>
                            </div>
                          </div>

                          <div className="mt-3 grid grid-cols-1 gap-2 sm:flex sm:justify-end">
                            {!providerEnabled ? (
                              <button
                                type="button"
                                disabled
                                className="w-full sm:w-auto px-4 py-2 bg-secondary text-muted-foreground rounded-lg text-sm font-medium cursor-not-allowed"
                              >
                                Disabled
                              </button>
                            ) : superadminOnly && !isOverlord ? (
                              <button
                                type="button"
                                disabled
                                className="w-full sm:w-auto px-4 py-2 bg-secondary text-muted-foreground rounded-lg text-sm font-medium cursor-not-allowed"
                              >
                                Superadmin only
                              </button>
                            ) : isConnected ? (
                              <button
                                type="button"
                                onClick={() => void handleDisconnectMail(provider)}
                                disabled={Boolean(connectingMailProvider)}
                                className="w-full sm:w-auto flex items-center justify-center gap-2 px-4 py-2 bg-secondary text-muted-foreground rounded-lg font-medium hover:bg-red-100 hover:text-red-700 dark:hover:bg-red-900/30 dark:hover:text-red-400 transition-all disabled:opacity-50"
                              >
                                <Link2Off className="w-4 h-4" />
                                {isConnectingMail ? 'Disconnecting...' : 'Disconnect'}
                              </button>
                            ) : (
                              <button
                                type="button"
                                onClick={() => void handleConnectMail(provider)}
                                disabled={Boolean(connectingMailProvider)}
                                className="w-full sm:w-auto px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
                              >
                                {isConnectingMail ? 'Connecting...' : 'Connect'}
                              </button>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
                ) : null}

                {visibleCommunicationProviders.length > 0 ? (
                  <div className="rounded-xl border border-border bg-secondary/20 p-4">
                    <div className="mb-3">
                      <div>
                        <h3 className="text-sm font-semibold text-foreground">Communication Integrations</h3>
                        <p className="text-xs text-muted-foreground">
                          Each provider gets a business-specific handoff path. The first inbound message binds the customer chat identity to this business, and later routing follows that identity.
                        </p>
                      </div>
                    </div>

                    <div className="space-y-2">
                      {visibleCommunicationProviders.map((provider) => {
                      const meta = getCommunicationProviderMeta(provider);
                      const providerInfo = providerInfoByKey.get(provider);
                      const sessions = communicationSessionsByProvider[provider] || [];
                      const latestSession = sessions[0] || null;
                      const { isPreview, superadminOnly, providerEnabled, providerAccessible } =
                        resolvePlatformProviderVisibility(provider, {
                          providerInfo,
                          fallbackPreview: meta.preview,
                        });
                      const isActiveInbox = communicationInbox?.provider === provider;
                      const latestUpdatedAt = latestSession?.updated_at ? new Date(latestSession.updated_at).toLocaleString() : null;
                      const isWhatsApp = provider === 'whatsapp';
                      const isSlack = provider === 'slack';
                      const runtimeIdentity = communicationIdentities[provider];
                      const providerSlackInstallations = isSlack ? slackInstallations : [];
                      const slackInstallationCount = providerSlackInstallations.length;
                      const runtimeConfigured = isWhatsApp
                        ? whatsAppStatus?.configured
                        : runtimeIdentity?.configured;
                      const whatsAppLinked = isWhatsApp && Boolean(whatsAppStatus?.connected);
                      const whatsAppHasQr = isWhatsApp && Boolean(whatsAppStatus?.qr_data_url);
                      const identity = getCommunicationProviderIdentity(provider, {
                        runtimeIdentity,
                        whatsAppBusinessNumber: whatsAppStatus?.business_number,
                        whatsAppLinkedNumber: whatsAppStatus?.self_e164,
                      });
                      const connectLink = getCommunicationConnectLink(provider, {
                        profileId: profile?.id,
                        profileName: profile?.name,
                        slackInstallUrl: provider === 'slack' ? slackInstallLink?.url : undefined,
                        teamsInstallUrl: provider === 'teams' ? runtimeIdentity?.install_url : undefined,
                        telegramUsername: provider === 'telegram' ? identity.value : undefined,
                        whatsAppBusinessNumber: provider === 'whatsapp' ? whatsAppStatus?.business_number || identity.value : undefined,
                      });
                      const isExpanded = expandedCommunicationProviders[provider] ?? false;
                      const canExpand = providerEnabled;
                      const showInlineHandoffActions = Boolean(connectLink) && !isExpanded;
                      const inlineHandoffLink = showInlineHandoffActions ? connectLink : null;
                      const suppressFooterConnectActions = Boolean(connectLink) && isExpanded;
                      const installPanelTitle =
                        connectLink?.label ||
                        (provider === 'slack'
                          ? 'Workspace install'
                          : provider === 'teams'
                            ? 'Tenant install'
                            : 'Customer handoff');
                      const installPanelDescription =
                        connectLink?.description ||
                        (provider === 'slack'
                          ? 'Open the business-specific Slack install link to add the Stimulir app in the customer workspace.'
                          : provider === 'teams'
                            ? 'Open the business-specific Teams install link to add the Stimulir app in the customer tenant.'
                            : 'Share this business-specific handoff link with the customer.');

                      let statusChipLabel: string | null = null;
                      let activityChipLabel: string | null = null;
                      const hasBusinessReadyState =
                        provider === 'whatsapp'
                          ? Boolean(whatsAppLinked && connectLink)
                          : provider === 'slack'
                            ? slackInstallationCount > 0
                            : false;

                      if (!providerEnabled) {
                        statusChipLabel = 'Disabled';
                      } else if (superadminOnly && !isOverlord) {
                        statusChipLabel = 'Superadmin only';
                      } else if (provider === 'whatsapp') {
                        if (runtimeConfigured === false) {
                          statusChipLabel = 'Not configured';
                        } else if (whatsAppStatus?.last_error) {
                          statusChipLabel = 'Connect error';
                        } else if (whatsAppHasQr || !whatsAppLinked) {
                          statusChipLabel = 'Needs connect';
                        } else if (connectLink && sessions.length === 0) {
                          statusChipLabel = 'Link ready';
                        }
                      } else if (provider === 'telegram') {
                        if (runtimeConfigured === false) {
                          statusChipLabel = 'Bot not configured';
                        } else if (connectLink && sessions.length === 0) {
                          statusChipLabel = 'Link ready';
                        }
                      } else if (provider === 'slack') {
                        const myInstall = slackInstallations.find((i) => i.user_id && i.connected_by_email);
                        statusChipLabel =
                          runtimeConfigured === false
                            ? 'Not configured'
                            : myInstall
                              ? 'Your connection'
                              : slackInstallationCount > 0
                                ? `${slackInstallationCount} team member${slackInstallationCount === 1 ? '' : 's'} connected`
                                : 'Needs install';
                      }

                      if (sessions.length > 0) {
                        activityChipLabel = `${sessions.length} conversation${sessions.length === 1 ? '' : 's'}`;
                      }

                      return (
                        <div
                          key={provider}
                          className={cn(
                            'rounded-xl border border-border bg-secondary/30 p-4',
                            isActiveInbox && 'border-primary/40 bg-card'
                          )}
                        >
                          <div className="flex items-start gap-3">
                            <div className="h-9 w-9 sm:h-10 sm:w-10 rounded-lg border border-border bg-card flex items-center justify-center flex-shrink-0">
                              <CommunicationProviderLogo provider={provider} className="h-7 w-7" />
                            </div>

                            <div className="min-w-0 flex-1">
                              <div className="flex items-start justify-between gap-3">
                                <div className="min-w-0">
                                  <div className="flex items-center gap-2">
                                    <p className="font-medium text-foreground">{meta.label}</p>
                                    <span
                                      className={cn(
                                        'inline-block h-2.5 w-2.5 rounded-full',
                                        providerAccessible && runtimeConfigured !== false && (sessions.length > 0 || hasBusinessReadyState)
                                          ? 'bg-emerald-500'
                                          : 'bg-muted-foreground/50'
                                      )}
                                    />
                                    {isPreview ? (
                                      <PreviewIndicator responsive className="bg-secondary/50 px-2 text-[11px]" />
                                    ) : null}
                                    {superadminOnly ? (
                                      <span className="rounded-md border border-border bg-secondary/50 px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                                        Superadmin only
                                      </span>
                                    ) : null}
                                  </div>
                                  <p className="text-xs text-muted-foreground">{meta.blurb}</p>
                                  {identity.value ? (
                                    <p className="mt-1 text-xs text-muted-foreground">
                                      {identity.label}: <span className="font-medium text-foreground/80">{identity.value}</span>
                                      {identity.linkedValue && identity.linkedValue !== identity.value ? (
                                        <>
                                          {' '}· {identity.linkedLabel}: <span className="font-medium text-foreground/80">{identity.linkedValue}</span>
                                        </>
                                      ) : null}
                                    </p>
                                  ) : null}
                                </div>
                                {canExpand ? (
                                  <button
                                    type="button"
                                    onClick={() => toggleCommunicationProviderExpanded(provider)}
                                    className="inline-flex items-center gap-1 rounded-md border border-border bg-card px-2 py-1 text-[11px] font-medium text-muted-foreground hover:bg-secondary/70"
                                  >
                                    {isExpanded ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                                    {isExpanded ? 'Collapse' : 'Expand'}
                                  </button>
                                ) : null}
                              </div>

                              <div className="mt-2 flex flex-wrap gap-1.5">
                                {provider === 'slack' && slackInstallationCount > 0 ? (
                                  <span className="rounded-md border border-primary/30 bg-primary/5 px-2 py-0.5 text-[11px] font-medium text-primary">
                                    connected by: {slackInstallations[0]?.connected_by_email?.split('@')[0] || 'you'}
                                  </span>
                                ) : (
                                  <span className="rounded-md border border-border bg-secondary/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                                    {meta.sourceLabel}
                                  </span>
                                )}
                                {statusChipLabel ? (
                                  <span className="rounded-md border border-border bg-secondary/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                                    {statusChipLabel}
                                  </span>
                                ) : null}
                                {activityChipLabel ? (
                                  <span className="rounded-md border border-border bg-secondary/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                                    {activityChipLabel}
                                  </span>
                                ) : null}
                                {latestUpdatedAt ? (
                                  <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground">
                                    <Clock className="h-3 w-3" />
                                    {latestUpdatedAt}
                                  </span>
                                  ) : null}
                              </div>
                            </div>
                          </div>

                          {isExpanded ? (
                            <div className="mt-4 space-y-3">
                              {connectLink || isSlack || provider === 'teams' ? (
                                <div className="rounded-xl border border-border bg-card/70 p-4">
                                  <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_220px] xl:items-start">
                                    <div className="min-w-0">
                                      <p className="text-sm font-semibold text-foreground">{installPanelTitle}</p>
                                      <p className="mt-1 text-xs leading-5 text-muted-foreground">
                                        {installPanelDescription}
                                      </p>
                                      <div className="mt-3 flex flex-wrap items-center gap-2">
                                        <button
                                          type="button"
                                          onClick={() =>
                                            isSlack && !connectLink
                                              ? void handleStartSlackInstall()
                                              : connectLink
                                                ? void handleOpenCommunicationConnectLink(provider, connectLink.url)
                                                : undefined
                                          }
                                          disabled={isSlack ? connectingSlackInstall || runtimeConfigured === false : !connectLink}
                                          className="inline-flex items-center justify-center gap-2 rounded-lg border border-border bg-card px-3 py-2 text-sm font-medium text-foreground hover:bg-secondary/70 disabled:opacity-50"
                                        >
                                          <Link2 className="h-4 w-4" />
                                          {connectLink?.actionLabel || 'Connect'}
                                        </button>
                                        {connectLink ? (
                                          <button
                                            type="button"
                                            onClick={() => void handleCopyCommunicationConnectLink(provider, connectLink.url)}
                                            className="inline-flex items-center justify-center gap-2 rounded-lg border border-border bg-card px-3 py-2 text-sm font-medium text-foreground hover:bg-secondary/70"
                                          >
                                            <Copy className="h-4 w-4" />
                                            Copy link
                                          </button>
                                        ) : null}
                                      </div>
                                      {connectLink ? (
                                        <p className="mt-3 break-all rounded-lg border border-border bg-background px-3 py-2 font-mono text-[11px] text-muted-foreground">
                                          {connectLink.url}
                                        </p>
                                      ) : (
                                        <p className="mt-3 rounded-lg border border-dashed border-border bg-background px-3 py-3 text-xs text-muted-foreground">
                                          {isSlack && connectingSlackInstall
                                            ? 'Preparing Slack install link...'
                                            : provider === 'slack'
                                              ? 'Open Connect Slack to generate a fresh workspace connect link and QR.'
                                              : 'Teams install link is unavailable until the runtime is configured.'}
                                        </p>
                                      )}
                                    </div>
                                    {connectLink ? (
                                      <CommunicationLinkQr
                                        url={connectLink.url}
                                        alt={`${meta.label} handoff QR`}
                                        caption={connectLink.qrCaption}
                                      />
                                    ) : (
                                      <div className="flex flex-col items-center rounded-xl border border-border bg-background p-3">
                                        <div className="flex h-44 w-44 items-center justify-center rounded-lg border border-dashed border-border bg-card text-xs text-muted-foreground">
                                          {isSlack && connectingSlackInstall ? 'Preparing QR...' : 'QR unavailable'}
                                        </div>
                                        <p className="mt-2 max-w-[14rem] text-center text-[11px] text-muted-foreground">
                                          {provider === 'slack'
                                            ? 'Generate a fresh Slack install link to show the workspace install QR.'
                                            : 'Teams install QR appears once the runtime exposes the Teams app install link.'}
                                        </p>
                                      </div>
                                    )}
                                  </div>
                                </div>
                              ) : null}

                            </div>
                          ) : null}

                          <div className="mt-3 grid grid-cols-1 gap-2 sm:flex sm:justify-end">
                            {!providerEnabled ? (
                              <button
                                type="button"
                                disabled
                                className="w-full sm:w-auto px-4 py-2 bg-secondary text-muted-foreground rounded-lg text-sm font-medium cursor-not-allowed"
                              >
                                Disabled
                              </button>
                            ) : superadminOnly && !isOverlord ? (
                              <button
                                type="button"
                                disabled
                                className="w-full sm:w-auto px-4 py-2 bg-secondary text-muted-foreground rounded-lg text-sm font-medium cursor-not-allowed"
                              >
                                Superadmin only
                              </button>
                            ) : isSlack ? (
                              <>
                                {(() => {
                                  const myInstall = slackInstallations.find((i) => i.user_id && i.connected_by_email);
                                  const hasAnyInstall = slackInstallationCount > 0;
                                  const isMine = Boolean(myInstall);

                                  if (isMine) {
                                    // User has their own connection — show disconnect
                                    return (
                                      <button
                                        type="button"
                                        onClick={async () => {
                                          try {
                                            await apiClient.post('/api/v1/agent-ping/channels/slack/disconnect', null, {
                                              headers: profile?.id ? { 'X-Business-Profile-Id': profile.id } : {},
                                            });
                                            await fetchSlackInstallations({ silent: true });
                                            addToast('Slack disconnected', 'success');
                                          } catch (err: any) {
                                            addToast(err?.response?.data?.detail || 'Failed to disconnect Slack', 'error');
                                          }
                                        }}
                                        className="w-full sm:w-auto inline-flex items-center justify-center gap-2 px-4 py-2 bg-secondary text-muted-foreground rounded-lg text-sm font-medium hover:bg-red-100 hover:text-red-700 transition-all disabled:opacity-50"
                                      >
                                        <Link2Off className="h-4 w-4" />
                                        Disconnect
                                      </button>
                                    );
                                  }

                                  if (hasAnyInstall && !isMine) {
                                    // Workspace has connections from other users — current user can connect their own
                                    return (
                                      <button
                                        type="button"
                                        onClick={() => void handleStartSlackInstall()}
                                        disabled={connectingSlackInstall || runtimeConfigured === false}
                                        className="w-full sm:w-auto inline-flex items-center justify-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
                                      >
                                        <Link2 className="h-4 w-4" />
                                        {connectingSlackInstall ? 'Connecting...' : 'Connect your Slack'}
                                      </button>
                                    );
                                  }

                                  // No connections at all — first install
                                  if (!isExpanded) {
                                    return (
                                      <button
                                        type="button"
                                        onClick={() => void handleStartSlackInstall()}
                                        disabled={connectingSlackInstall || runtimeConfigured === false}
                                        className="w-full sm:w-auto inline-flex items-center justify-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
                                      >
                                        <Link2 className="h-4 w-4" />
                                        {connectingSlackInstall ? 'Connecting...' : 'Connect'}
                                      </button>
                                    );
                                  }
                                  return null;
                                })()}
                                {sessions.length > 0 ? (
                                  <button
                                    type="button"
                                    onClick={() => void handleOpenCommunicationInbox(provider)}
                                    className="w-full sm:w-auto inline-flex items-center justify-center gap-2 rounded-lg border border-border bg-card px-4 py-2 text-sm font-medium text-foreground hover:bg-secondary/70"
                                  >
                                    <MessageSquare className="h-4 w-4" />
                                    {isActiveInbox ? 'Inbox open' : 'Open inbox'}
                                  </button>
                                ) : null}
                              </>
                            ) : isWhatsApp && sessions.length === 0 ? (
                              <>
                                {!suppressFooterConnectActions && inlineHandoffLink ? (
                                  <>
                                    <button
                                      type="button"
                                      onClick={() => void handleOpenCommunicationConnectLink(provider, inlineHandoffLink.url)}
                                      className="w-full sm:w-auto inline-flex items-center justify-center gap-2 rounded-lg border border-border bg-card px-4 py-2 text-sm font-medium text-foreground hover:bg-secondary/70"
                                    >
                                      <Link2 className="h-4 w-4" />
                                      {inlineHandoffLink.actionLabel}
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => void handleCopyCommunicationConnectLink(provider, inlineHandoffLink.url)}
                                      className="w-full sm:w-auto inline-flex items-center justify-center gap-2 rounded-lg border border-border bg-card px-4 py-2 text-sm font-medium text-foreground hover:bg-secondary/70"
                                    >
                                      <Copy className="h-4 w-4" />
                                      Copy link
                                    </button>
                                  </>
                                ) : null}
                                {whatsAppLinked ? (
                                  <button
                                    type="button"
                                    onClick={() => void handleLogoutWhatsApp()}
                                    disabled={linkingWhatsApp}
                                    className="w-full sm:w-auto inline-flex items-center justify-center gap-2 px-4 py-2 bg-secondary text-muted-foreground rounded-lg text-sm font-medium hover:bg-red-100 hover:text-red-700 disabled:opacity-50"
                                  >
                                    <Link2Off className="h-4 w-4" />
                                    Disconnect
                                  </button>
                                ) : (
                                  <button
                                    type="button"
                                    onClick={() => void handleStartWhatsAppLink(false)}
                                    disabled={linkingWhatsApp || runtimeConfigured === false}
                                    className="w-full sm:w-auto inline-flex items-center justify-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
                                  >
                                    <Link2 className="h-4 w-4" />
                                    {linkingWhatsApp ? 'Connecting...' : 'Connect'}
                                  </button>
                                )}
                              </>
                            ) : sessions.length === 0 ? (
                              <>
                                {!suppressFooterConnectActions && inlineHandoffLink ? (
                                  <>
                                    <button
                                      type="button"
                                      onClick={() => void handleOpenCommunicationConnectLink(provider, inlineHandoffLink.url)}
                                      className="w-full sm:w-auto inline-flex items-center justify-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90"
                                    >
                                      <Link2 className="h-4 w-4" />
                                      Connect
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => void handleCopyCommunicationConnectLink(provider, inlineHandoffLink.url)}
                                      className="w-full sm:w-auto inline-flex items-center justify-center gap-2 rounded-lg border border-border bg-card px-4 py-2 text-sm font-medium text-foreground hover:bg-secondary/70"
                                    >
                                      <Copy className="h-4 w-4" />
                                      Copy link
                                    </button>
                                  </>
                                ) : null}
                              </>
                            ) : (
                              <button
                                type="button"
                                onClick={() => void handleOpenCommunicationInbox(provider)}
                                className="w-full sm:w-auto inline-flex items-center justify-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90"
                              >
                                <MessageSquare className="h-4 w-4" />
                                {isActiveInbox ? 'Inbox open' : 'Open inbox'}
                              </button>
                            )}
                          </div>
                        </div>
                      );
                      })}
                    </div>

                    {communicationInbox ? (
                      <div className="mt-4 rounded-xl border border-border bg-card">
                        <div className="flex items-center justify-between gap-3 border-b border-border px-4 py-3">
                          <div>
                            <h4 className="text-sm font-semibold text-foreground">
                              {getCommunicationProviderMeta(communicationInbox.provider).label} activity log
                            </h4>
                            <p className="text-xs text-muted-foreground">
                              Recent agent-ping sessions for this business. Replies go back through the same channel route.
                            </p>
                          </div>
                          <button
                            type="button"
                            onClick={() => setCommunicationInbox(null)}
                            className="rounded-lg border border-border bg-secondary/30 px-3 py-1.5 text-xs font-medium text-muted-foreground hover:bg-secondary/50"
                          >
                            Close
                          </button>
                        </div>

                        <div className="grid gap-0 lg:grid-cols-[280px_minmax(0,1fr)]">
                          <div className="border-b border-border lg:border-b-0 lg:border-r border-border p-3">
                            <div className="space-y-2">
                              {(communicationSessionsByProvider[communicationInbox.provider] || []).map((session) => {
                                const active = communicationInbox.sessionKey === session.session_key;
                                return (
                                  <button
                                    key={session.session_key}
                                    type="button"
                                    onClick={() => void handleSelectCommunicationSession(communicationInbox.provider, session.session_key)}
                                    className={cn(
                                      'w-full rounded-xl border px-3 py-2 text-left transition-colors',
                                      active ? 'border-primary/50 bg-primary/5' : 'border-border bg-secondary/20 hover:bg-secondary/40'
                                    )}
                                  >
                                    <p className="text-sm font-medium text-foreground truncate">
                                      {formatCommunicationPeerLabel(session)}
                                    </p>
                                    <p className="mt-1 text-[11px] text-muted-foreground">
                                      Session {session.session_key}
                                    </p>
                                    <p className="mt-1 text-[11px] text-muted-foreground">
                                      Updated {new Date(session.updated_at).toLocaleString()}
                                    </p>
                                  </button>
                                );
                              })}
                            </div>
                          </div>

                          <div className="flex min-h-[320px] flex-col p-3">
                            <div className="flex-1 space-y-3 overflow-y-auto rounded-xl border border-border bg-secondary/10 p-3">
                              {loadingCommunicationMessages ? (
                                <p className="text-sm text-muted-foreground">Loading conversation...</p>
                              ) : communicationMessages.length === 0 ? (
                                <p className="text-sm text-muted-foreground">No messages in this session yet.</p>
                              ) : (
                                communicationMessages
                                  .slice()
                                  .reverse()
                                  .map((message) => (
                                    <div
                                      key={message.id}
                                      className={cn(
                                        'rounded-xl border border-border px-3 py-2 text-sm',
                                        message.direction === 'outbound' ? 'bg-primary/5' : 'bg-card'
                                      )}
                                    >
                                      <div className="mb-1 flex items-center justify-between gap-3 text-[11px] text-muted-foreground">
                                        <span className="uppercase tracking-wide">{message.direction}</span>
                                        <span>{new Date(message.created_at).toLocaleString()}</span>
                                      </div>
                                      <div className="whitespace-pre-wrap text-foreground">
                                        {message.content || 'No text content'}
                                      </div>
                                    </div>
                                  ))
                              )}
                            </div>

                            <div className="mt-3 flex gap-2">
                              <textarea
                                value={communicationDraft}
                                onChange={(event) => setCommunicationDraft(event.target.value)}
                                placeholder={`Reply on ${getCommunicationProviderMeta(communicationInbox.provider).label}...`}
                                rows={3}
                                className="min-h-[84px] flex-1 rounded-xl border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-primary/20"
                              />
                              <button
                                type="button"
                                onClick={() => void handleSendCommunicationReply()}
                                disabled={sendingCommunication || !communicationDraft.trim() || !communicationInbox.sessionKey}
                                className="inline-flex items-center justify-center gap-2 self-end rounded-xl bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50"
                              >
                                <SendHorizontal className="h-4 w-4" />
                                {sendingCommunication ? 'Sending...' : 'Send'}
                              </button>
                            </div>
                          </div>
                        </div>
                      </div>
                    ) : null}
                  </div>
                ) : null}

                {isOverlord && visibleMcpProviderItems.length > 0 ? (
                  <div className="rounded-xl border border-border bg-secondary/20 p-4">
                    <div className="mb-3 flex items-start justify-between gap-3">
                      <div>
                        <h3 className="text-sm font-semibold text-foreground">Workspace Integrations</h3>
                        <p className="text-xs text-muted-foreground">
                          Connect your own workspace accounts for Google Workspace, GitHub, Linear, and Notion in enabled workspaces. Overlord users manage visibility here, but each OAuth grant belongs to the signed-in user.
                        </p>
                      </div>
                    </div>

                    <div className="space-y-2">
                      {visibleMcpProviderItems.map((item) => {
                        const row = mcpIntegrations?.[item.key];
                        const { isPreview } = resolvePlatformProviderVisibility(item.key);
                        const toolTag = mcpProviderToToolTag(item.key);
                        const usedIn: OpsDomain[] = (['engineering', 'finance', 'growth'] as const).filter((d) =>
                          getToolsIntendedForOpsDomain(d).includes(toolTag)
                        );

                        const statusLabel = mcpStatusLabel(row);
                        const googleConnection = item.key === 'google_workspace' ? describeGoogleWorkspaceConnection(row) : null;
                        const googleMissingCapabilities =
                          item.key === 'google_workspace' ? googleWorkspaceMissingCapabilityLabels(row?.missing_scopes) : [];
                        const hasToken = Boolean(row?.has_token);
                        const connected = item.key === 'google_workspace'
                          ? Boolean(googleConnection?.connected)
                          : statusLabel === 'Connected';
                        const needsReconnect = item.key === 'google_workspace' && Boolean(googleConnection?.needsReconnect);
                        const isConnectingMcp = connectingMcpProvider === item.key;
                        const statusDotTone = connected
                          ? 'bg-emerald-500'
                          : needsReconnect
                            ? 'bg-amber-500'
                            : statusLabel === 'Error'
                              ? 'bg-red-500'
                              : 'bg-red-500';

                        return (
                          <div
                            key={item.key}
                            className={cn(
                              "rounded-xl border transition-all",
                              "bg-secondary/30 border-border hover:border-primary/30",
                              "p-4"
                            )}
                          >
                            <div className="flex items-start gap-3">
                              <div className="h-9 w-9 sm:h-10 sm:w-10 rounded-lg border border-border bg-card flex items-center justify-center flex-shrink-0">
                                <McpProviderLogo provider={item.key} />
                              </div>

                              <div className="min-w-0 flex-1">
                                <div className="flex items-start justify-between gap-3">
                                  <div className="min-w-0">
                                    <div className="flex items-center gap-2">
                                      <p className="font-medium text-foreground">{item.label}</p>
                                      <span
                                        className={cn("inline-block h-2.5 w-2.5 rounded-full", statusDotTone)}
                                        title={loadingMcpIntegrations ? 'Loading…' : statusLabel}
                                        aria-label={loadingMcpIntegrations ? 'Loading…' : statusLabel}
                                      />
                                      {isPreview ? (
                                        <PreviewIndicator responsive className="bg-secondary/50 px-2 text-[11px]" />
                                      ) : null}
                                    </div>
                                    <p className="text-xs text-muted-foreground">
                                      {item.blurb}
                                    </p>
                                  </div>

                                  {/* OAuth-only: no manual token/config UI */}
                                </div>

                                <div className="mt-2 flex flex-wrap gap-1.5">
                                  {usedIn.map((domain) => (
                                    <span
                                      key={domain}
                                      className="rounded-md border border-border bg-secondary/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground"
                                      title="Workspace where this tool is intended to be used"
                                    >
                                      {domain}
                                    </span>
                                  ))}
                                  {row?.last_validated_at ? (
                                    <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground">
                                      <Clock className="h-3 w-3" />
                                      Validated {new Date(row.last_validated_at).toLocaleDateString()}
                                    </span>
                                  ) : null}
                                  {row?.last_error ? (
                                    <span className="inline-flex items-center gap-1 text-[11px] text-red-600">
                                      <AlertCircle className="h-3 w-3" />
                                      {row.last_error}
                                    </span>
                                  ) : null}
                                  {item.key === 'google_workspace' && googleConnection?.detail && !row?.last_error ? (
                                    <span
                                      className={cn(
                                        'inline-flex items-center gap-1 text-[11px]',
                                        needsReconnect ? 'text-amber-700' : 'text-muted-foreground',
                                      )}
                                    >
                                      <AlertCircle className="h-3 w-3" />
                                      {googleConnection.detail}
                                    </span>
                                  ) : null}
                                  {item.key === 'google_workspace' && needsReconnect && googleMissingCapabilities.length > 0 ? (
                                    <span className="inline-flex items-center gap-1 text-[11px] text-amber-700">
                                      <AlertCircle className="h-3 w-3" />
                                      Reconnect to add {googleMissingCapabilities.join(', ')}.
                                    </span>
                                  ) : null}
                                </div>
                              </div>
                            </div>

                            <div className="mt-3 grid grid-cols-1 gap-2 sm:flex sm:justify-end">
                              {hasToken ? (
                                <>
                                  {item.key === 'linear_mcp' && connected ? (
                                    <button
                                      type="button"
                                      onClick={syncLinearIssues}
                                      disabled={syncingLinear || loadingMcpIntegrations || Boolean(connectingMcpProvider)}
                                      className="w-full sm:w-auto flex items-center justify-center gap-2 px-4 py-2 bg-secondary text-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
                                      title="Pull latest issues from Linear into the backlog"
                                    >
                                      <span className="relative inline-flex h-3.5 w-3.5 items-center justify-center">
                                        <RefreshCw className={cn("w-3.5 h-3.5", syncingLinear && "animate-spin")} />
                                        <Zap className="absolute h-2.5 w-2.5" />
                                      </span>
                                      {syncingLinear ? 'Syncing…' : 'Sync Issues'}
                                    </button>
                                  ) : null}
                                  {needsReconnect ? (
                                    <button
                                      type="button"
                                      onClick={() => connectMcpOAuth(item.key)}
                                      disabled={loadingMcpIntegrations || Boolean(connectingMcpProvider) || !profile || isCreating}
                                      className="w-full sm:w-auto px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
                                    >
                                      {isConnectingMcp ? 'Reconnecting...' : 'Reconnect'}
                                    </button>
                                  ) : (
                                    <button
                                      type="button"
                                      onClick={() => validateMcp(item.key)}
                                      disabled={loadingMcpIntegrations || Boolean(connectingMcpProvider) || !row?.has_token}
                                      className="w-full sm:w-auto px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
                                    >
                                      Verify
                                    </button>
                                  )}
                                    <button
                                      type="button"
                                      onClick={() => disconnectMcp(item.key)}
                                      disabled={loadingMcpIntegrations || Boolean(connectingMcpProvider) || !row?.has_token}
                                    className="w-full sm:w-auto flex items-center justify-center gap-2 px-4 py-2 bg-secondary text-muted-foreground rounded-lg font-medium hover:bg-red-100 hover:text-red-700 dark:hover:bg-red-900/30 dark:hover:text-red-400 transition-all disabled:opacity-50"
                                  >
                                    <Link2Off className="w-4 h-4" />
                                    Disconnect
                                  </button>
                                </>
                              ) : (
                                <button
                                  type="button"
                                  onClick={() => connectMcpOAuth(item.key)}
                                  disabled={loadingMcpIntegrations || Boolean(connectingMcpProvider) || !profile || isCreating}
                                  className="w-full sm:w-auto px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
                                  title="Connect via OAuth"
                                >
                                  {isConnectingMcp ? 'Connecting...' : 'Connect'}
                                </button>
                              )}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                ) : null}

              </motion.div>
            )}

            {activeTab === 'api-keys' && (
              <motion.div
                key="api-keys"
                initial={{ opacity: 0, x: -10 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, x: 10 }}
                className="space-y-5 pb-2"
              >
                {loadingHybrieLicenses ? (
                  <div className="flex justify-center py-12">
                    <div className="h-8 w-8 animate-spin rounded-full border-2 border-primary border-t-transparent" />
                  </div>
                ) : !currentHybrieLicense ? (
                  <div className="rounded-xl border border-dashed border-border bg-secondary/20 p-5">
                    <h3 className="flex items-center gap-2 text-sm font-semibold text-foreground">
                      <KeyRound className="h-4 w-4" />
                      Hybrie license required
                    </h3>
                    <p className="mt-2 text-sm text-muted-foreground">
                      Hybrie API keys are available after Hybrie ops issues a license for this business.
                    </p>
                  </div>
                ) : (
                  <>
                    <div className="rounded-xl border border-border bg-secondary/20 p-4">
                      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                        <div>
                          <h3 className="flex items-center gap-2 text-sm font-semibold text-foreground">
                            <ShieldCheck className="h-4 w-4 text-primary" />
                            Hybrie orchestration key
                          </h3>
                          <p className="mt-1 text-xs text-muted-foreground">
                            This key lets the integrated product call Hybrie orchestration. Plaintext is shown only when issued or rotated.
                          </p>
                        </div>
                        <button
                          type="button"
                          onClick={() => void handleRotateHybrieKey()}
                          disabled={rotatingHybrieKey}
                          className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50 sm:w-auto"
                        >
                          <RefreshCw className={cn('h-4 w-4', rotatingHybrieKey && 'animate-spin')} />
                          {rotatingHybrieKey ? 'Issuing...' : currentHybrieLicense.api_key_hash ? 'Rotate key' : 'Issue key'}
                        </button>
                      </div>

                      <div className="mt-4 grid gap-3 sm:grid-cols-3">
                        <div className="rounded-lg border border-border bg-card p-3">
                          <p className="text-[11px] uppercase tracking-wide text-muted-foreground">Status</p>
                          <p className="mt-1 text-sm font-semibold capitalize text-foreground">{currentHybrieLicense.status}</p>
                        </div>
                        <div className="rounded-lg border border-border bg-card p-3">
                          <p className="text-[11px] uppercase tracking-wide text-muted-foreground">Mode</p>
                          <p className="mt-1 text-sm font-semibold text-foreground">
                            {currentHybrieLicense.inference_mode.replaceAll('_', ' ')}
                          </p>
                        </div>
                        <div className="rounded-lg border border-border bg-card p-3">
                          <p className="text-[11px] uppercase tracking-wide text-muted-foreground">Tier</p>
                          <p className="mt-1 text-sm font-semibold capitalize text-foreground">{currentHybrieLicense.tier}</p>
                        </div>
                      </div>

                      {hybrieSecret ? (
                        <div className="mt-4 rounded-xl border border-primary/30 bg-primary/5 p-3">
                          <div className="mb-3 flex items-start gap-2 text-xs text-muted-foreground">
                            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-primary" />
                            Store this credential in the integrated product secret store now. It is not persisted in the client UI.
                          </div>
                          <div className="space-y-3">
                            <div>
                              <label className="mb-1 block text-xs font-medium text-foreground">Hybrie API key</label>
                              <div className="flex gap-2">
                                <input
                                  readOnly
                                  value={hybrieSecret.api_key}
                                  className="min-w-0 flex-1 rounded-lg border border-border bg-card px-3 py-2 font-mono text-xs text-foreground"
                                />
                                <button
                                  type="button"
                                  onClick={() => void handleCopyHybrieSecret('api_key')}
                                  className="inline-flex items-center justify-center gap-2 rounded-lg border border-border bg-card px-3 py-2 text-xs font-medium text-foreground hover:bg-secondary"
                                >
                                  <Copy className="h-3.5 w-3.5" />
                                  Copy
                                </button>
                              </div>
                            </div>
                            <div>
                              <label className="mb-1 block text-xs font-medium text-foreground">Runtime JWT</label>
                              <div className="flex gap-2">
                                <input
                                  readOnly
                                  value={hybrieSecret.jwt}
                                  className="min-w-0 flex-1 rounded-lg border border-border bg-card px-3 py-2 font-mono text-xs text-foreground"
                                />
                                <button
                                  type="button"
                                  onClick={() => void handleCopyHybrieSecret('jwt')}
                                  className="inline-flex items-center justify-center gap-2 rounded-lg border border-border bg-card px-3 py-2 text-xs font-medium text-foreground hover:bg-secondary"
                                >
                                  <Copy className="h-3.5 w-3.5" />
                                  Copy
                                </button>
                              </div>
                            </div>
                          </div>
                        </div>
                      ) : null}
                    </div>

                    <div className="rounded-xl border border-border bg-secondary/20 p-4">
                      <div className="flex items-start justify-between gap-3">
                        <div>
                          <h3 className="flex items-center gap-2 text-sm font-semibold text-foreground">
                            <KeyRound className="h-4 w-4" />
                            Provider key management
                          </h3>
                          <p className="mt-1 text-xs text-muted-foreground">
                            BYOK secrets are sent to Hybrie once, stored server-side, and returned here only as hints/fingerprints.
                          </p>
                        </div>
                        {loadingHybrieByok ? (
                          <RefreshCw className="h-4 w-4 animate-spin text-muted-foreground" />
                        ) : null}
                      </div>

                      {currentHybrieLicense.inference_mode !== 'byo_keys' ? (
                        <div className="mt-4 rounded-lg border border-border bg-card p-3 text-sm text-muted-foreground">
                          This license uses {currentHybrieLicense.inference_mode.replaceAll('_', ' ')}. Provider keys are only collected for BYOK licenses.
                        </div>
                      ) : (
                        <div className="mt-4 space-y-4">
                          <div className="grid gap-3">
                            {HYBRIE_PROVIDER_ORDER.map((provider) => {
                              const meta = HYBRIE_PROVIDER_META[provider];
                              const configured = hybrieConfiguredProvidersByName.get(provider);
                              return (
                                <div key={provider} className="rounded-xl border border-border bg-card p-3">
                                  <div className="mb-2 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                                    <div>
                                      <p className="text-sm font-medium text-foreground">{meta.label}</p>
                                      {configured?.configured ? (
                                        <p className="text-xs text-muted-foreground">
                                          Stored {configured.key_hint ? `(${configured.key_hint})` : ''} fingerprint {configured.fingerprint || 'unavailable'}
                                        </p>
                                      ) : (
                                        <p className="text-xs text-muted-foreground">No key stored for this provider.</p>
                                      )}
                                    </div>
                                    {configured?.configured ? (
                                      <button
                                        type="button"
                                        onClick={() => void handleDeleteHybrieByokProvider(provider)}
                                        disabled={savingHybrieByok}
                                        className="inline-flex w-full items-center justify-center gap-2 rounded-lg border border-border bg-secondary/40 px-3 py-1.5 text-xs font-medium text-muted-foreground hover:bg-red-100 hover:text-red-700 disabled:opacity-50 sm:w-auto"
                                      >
                                        <Trash2 className="h-3.5 w-3.5" />
                                        Remove
                                      </button>
                                    ) : null}
                                  </div>
                                  <input
                                    type="password"
                                    autoComplete="off"
                                    value={hybrieProviderKeys[provider]}
                                    onChange={(event) => setHybrieProviderKeys((current) => ({
                                      ...current,
                                      [provider]: event.target.value,
                                    }))}
                                    placeholder={configured?.configured ? 'Paste replacement key...' : meta.placeholder}
                                    className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground outline-none transition-colors focus:border-primary"
                                  />
                                </div>
                              );
                            })}
                          </div>

                          <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                            <p className="text-xs text-muted-foreground">
                              Hybrie meters usage against the license while provider spend remains attributable to this business.
                            </p>
                            <button
                              type="button"
                              onClick={() => void handleStoreHybrieByok()}
                              disabled={savingHybrieByok || !hasHybrieProviderKeyDraft}
                              className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50 sm:w-auto"
                            >
                              <ShieldCheck className="h-4 w-4" />
                              {savingHybrieByok ? 'Saving...' : 'Save provider keys'}
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  </>
                )}
              </motion.div>
            )}

            {activeTab === 'workflows' && (
              <motion.div
                key="workflows"
                initial={{ opacity: 0, x: -10 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, x: 10 }}
                className="space-y-6 pb-2"
              >
                <p className="text-sm text-muted-foreground">
                  Configure approval workflows and thresholds.
                </p>

                <div className="space-y-4">
                  <div className="flex items-center justify-between gap-4 rounded-lg bg-secondary/50 p-4">
                    <div className="min-w-0 flex-1">
                      <p className="font-medium">Require MFA</p>
                      <p className="text-sm text-muted-foreground">Require multi-factor authentication for users accessing this workspace</p>
                    </div>
                    <SettingToggle
                      checked={Boolean(formData.approval_workflows.requires_mfa)}
                      onClick={() => setFormData(prev => ({
                        ...prev,
                        approval_workflows: {
                          ...prev.approval_workflows,
                          requires_mfa: !prev.approval_workflows.requires_mfa,
                        },
                      }))}
                      ariaLabel="Toggle MFA requirement"
                    />
                  </div>

                  {formData.approval_workflows.requires_mfa && (
                    <div className="ml-1">
                      <MFASetup />
                    </div>
                  )}

                  <div className="flex items-center justify-between gap-4 rounded-lg bg-secondary/50 p-4" data-tutor-target-id="profile.workflows.approval_toggle">
                    <div className="min-w-0 flex-1">
                      <p className="font-medium">Require Approval</p>
                      <p className="text-sm text-muted-foreground">Tasks above threshold require manual approval</p>
                    </div>
                    <SettingToggle
                      checked={Boolean(formData.approval_workflows.requires_approval)}
                      onClick={() => setFormData(prev => ({
                        ...prev,
                        approval_workflows: {
                          ...prev.approval_workflows,
                          requires_approval: !prev.approval_workflows.requires_approval,
                        },
                      }))}
                      ariaLabel="Toggle approval requirement"
                    />
                  </div>

                  <div>
                    <label className="block text-sm font-medium text-foreground mb-1.5">
                      Approval Threshold (Amount)
                    </label>
                    <div className="relative">
                      <span className="absolute left-4 top-1/2 -translate-y-1/2 text-muted-foreground">£</span>
                      <input
                        type="number"
                        value={formData.approval_workflows.threshold || 1000}
                        onChange={(e) => setFormData(prev => ({
                          ...prev,
                          approval_workflows: {
                            ...prev.approval_workflows,
                            threshold: parseFloat(e.target.value),
                          },
                        }))}
                        className="w-full pl-8 pr-4 py-2.5 bg-secondary/50 border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/50"
                      />
                    </div>
                  </div>

                  <div className="flex items-center justify-between rounded-lg bg-secondary/50 p-4">
                    <div className="min-w-0 flex-1 pr-4">
                      <p className="font-medium">Enable Govern Mode</p>
                      <p className="text-sm text-muted-foreground">
                        Show the Govern workspace lane and let users manually switch between Swipe, List, and Board views.
                      </p>
                    </div>
                    <SettingToggle
                      checked={formData.approval_workflows.govern_mode_enabled === true}
                      onClick={() => setFormData(prev => ({
                        ...prev,
                        approval_workflows: {
                          ...prev.approval_workflows,
                          govern_mode_enabled: prev.approval_workflows.govern_mode_enabled !== true,
                        },
                      }))}
                      ariaLabel="Toggle govern mode visibility"
                    />
                  </div>

                  <div className="rounded-lg border border-border bg-card p-4 space-y-3">
                    <div>
                      <div className="flex items-center gap-2">
                        <p className="font-medium">Audit Mode by Workspace</p>
                        {workspaceAuditFeature?.is_preview ? (
                          <PreviewIndicator responsive className="bg-secondary/50" />
                        ) : null}
                      </div>
                      <p className="text-sm text-muted-foreground">
                        Choose whether new tasks default to timeline audit or retro video audit.
                      </p>
                    </div>

                    {([
                      { key: 'finance_mode' as const, label: 'Finance' },
                      { key: 'growth_mode' as const, label: 'Growth' },
                    ]).map(({ key, label }) => (
                      <div key={key} className="flex items-center justify-between gap-3">
                        <span className="text-sm font-medium text-foreground">{label}</span>
                        <div className="inline-flex rounded-lg border border-border bg-secondary/40 p-1">
                          {(['timeline', 'retro_video'] as const).map((mode) => {
                            const active = auditSettings[key] === mode;
                            return (
                              <button
                                key={mode}
                                type="button"
                                disabled={auditControlsDisabled}
                                onClick={() => {
                                  setAuditSettings((prev) => ({ ...prev, [key]: mode }));
                                  setAuditSettingsDirty(true);
                                }}
                                className={cn(
                                  'rounded-md px-3 py-1.5 text-xs font-semibold transition-colors',
                                  active
                                    ? 'bg-primary text-primary-foreground'
                                    : 'text-muted-foreground hover:text-foreground',
                                  auditControlsDisabled && 'cursor-not-allowed opacity-60'
                                )}
                              >
                                {mode === 'timeline' ? 'Timeline' : 'Retro Video'}
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    ))}

                    {isCreating && (
                      <p className="text-xs text-muted-foreground">
                        Audit mode settings become available after creating the profile.
                      </p>
                    )}
                    {!isCreating && workspaceAuditHint && (
                      <p className="text-xs text-muted-foreground">
                        {workspaceAuditHint}
                      </p>
                    )}
                    {!isCreating && !workspaceAuditHint && !canEditAuditSettings && (
                      <p className="text-xs text-muted-foreground">
                        Only owner/accountant can change audit mode.
                      </p>
                    )}
                  </div>

                  {!isCreating && showOwnerManagedAiControls ? (
                    <div className="rounded-lg border border-border bg-card p-4 space-y-4">
                      {showOwnerManagedAiWorkspaces ? (
                        <div className="space-y-3" data-tutor-target-id="profile.workflows.workspace_access">
                          <div className="flex items-center justify-between gap-3">
                            <div>
                              <p className="font-medium">AI Workspace Access</p>
                              <p className="text-xs text-muted-foreground">Owner-controlled workspaces.</p>
                            </div>
                            {!canManageAiWorkspaces ? (
                              <p className="text-xs text-muted-foreground">Owner only</p>
                            ) : null}
                          </div>

                          {loadingAiWorkspaceAccess ? (
                            <div className="flex justify-center py-6">
                              <div className="w-6 h-6 border-2 border-primary border-t-transparent rounded-full animate-spin" />
                            </div>
                          ) : (
                            <div className="space-y-2">
                              {ownerManagedAiWorkspaces.map((row) => {
                                const disabled =
                                  togglingAiWorkspace === row.key ||
                                  !canManageAiWorkspaces ||
                                  !row.platform_enabled ||
                                  row.superadmin_only;
                                const statusLabel = !row.platform_enabled
                                  ? 'Disabled by platform'
                                  : row.superadmin_only
                                    ? 'Superadmin only'
                                    : row.business_enabled
                                      ? 'Enabled for this business'
                                      : 'Available for owner enablement';

                                return (
                                  <div
                                    key={row.key}
                                    className="flex items-center justify-between gap-3 rounded-lg border border-border bg-secondary/30 px-4 py-3"
                                  >
                                    <div className="min-w-0">
                                      <div className="flex items-center gap-2">
                                        <p className="text-sm font-medium text-foreground">{row.label}</p>
                                        {row.is_preview ? (
                                          <PreviewIndicator responsive className="bg-secondary/50" />
                                        ) : null}
                                      </div>
                                      <p className="text-xs text-muted-foreground">{statusLabel}</p>
                                    </div>
                                    <button
                                      type="button"
                                      onClick={() => void handleToggleAiWorkspace(row.key, !row.business_enabled)}
                                      disabled={disabled}
                                      className={cn(
                                        "relative inline-flex h-7 w-12 shrink-0 rounded-full transition-colors",
                                        row.business_enabled ? "bg-primary" : "bg-secondary",
                                        disabled ? "cursor-not-allowed opacity-60" : "cursor-pointer"
                                      )}
                                      aria-pressed={row.business_enabled}
                                      aria-disabled={disabled}
                                      aria-label={`Toggle ${row.label}`}
                                    >
                                      <span
                                        className={cn(
                                          "absolute top-1 h-5 w-5 rounded-full bg-white shadow transition-transform",
                                          row.business_enabled ? "translate-x-6" : "translate-x-1"
                                        )}
                                      />
                                    </button>
                                  </div>
                                );
                              })}
                            </div>
                          )}
                        </div>
                      ) : null}

                      {showOwnerManagedAiFeatures ? (
                        <div className={cn("space-y-3", showOwnerManagedAiWorkspaces && "border-t border-border pt-4")}>
                          <div className="flex items-center justify-between gap-3">
                            <div>
                              <p className="font-medium">AI Feature Access</p>
                              <p className="text-xs text-muted-foreground">Owner-controlled features.</p>
                            </div>
                            {!canManageAiWorkspaces ? (
                              <p className="text-xs text-muted-foreground">Owner only</p>
                            ) : null}
                          </div>

                          {loadingAiWorkspaceAccess ? (
                            <div className="flex justify-center py-6">
                              <div className="w-6 h-6 border-2 border-primary border-t-transparent rounded-full animate-spin" />
                            </div>
                          ) : (
                            <div className="space-y-2">
                              {visibleOwnerManagedAiFeatures.map((row) => {
                                const disabled =
                                  togglingAiFeature === row.key ||
                                  !canManageAiWorkspaces ||
                                  !row.platform_enabled ||
                                  row.superadmin_only;
                                const statusLabel = !row.platform_enabled
                                  ? 'Disabled by platform'
                                  : row.superadmin_only
                                    ? 'Superadmin only'
                                    : row.business_enabled
                                      ? 'Enabled for this business'
                                      : 'Available for owner enablement';

                                return (
                                  <div
                                    key={row.key}
                                    className="flex items-center justify-between gap-3 rounded-lg border border-border bg-secondary/30 px-4 py-3"
                                  >
                                    <div className="min-w-0">
                                      <div className="flex items-center gap-2">
                                        <p className="text-sm font-medium text-foreground">{row.label}</p>
                                        {row.is_preview ? (
                                          <PreviewIndicator responsive className="bg-secondary/50" />
                                        ) : null}
                                      </div>
                                      <p className="text-xs text-muted-foreground">{statusLabel}</p>
                                      {row.key === 'voice_mode' ? (
                                        <p className="mt-1 text-xs text-muted-foreground">
                                          Browser capture with cloud speech is supported; the desktop app can also use the local voice runtime.
                                        </p>
                                      ) : null}
                                    </div>
                                    <button
                                      type="button"
                                      onClick={() => void handleToggleAiFeature(row.key, !row.business_enabled)}
                                      disabled={disabled}
                                      className={cn(
                                        "relative inline-flex h-7 w-12 shrink-0 rounded-full transition-colors",
                                        row.business_enabled ? "bg-primary" : "bg-secondary",
                                        disabled ? "cursor-not-allowed opacity-60" : "cursor-pointer"
                                      )}
                                      aria-pressed={row.business_enabled}
                                      aria-disabled={disabled}
                                      aria-label={`Toggle ${row.label}`}
                                    >
                                      <span
                                        className={cn(
                                          "absolute top-1 h-5 w-5 rounded-full bg-white shadow transition-transform",
                                          row.business_enabled ? "translate-x-6" : "translate-x-1"
                                        )}
                                      />
                                    </button>
                                  </div>
                                );
                              })}
                            </div>
                          )}
                        </div>
                      ) : null}

                    </div>
                  ) : null}

                </div>
              </motion.div>
            )}

          </AnimatePresence>
        </div>

        {/* OAuth-only: remove manual token/config modal */}

        {/* Footer */}
        <div className="shrink-0 border-t border-border px-4 pt-4 pb-[calc(1rem+env(safe-area-inset-bottom))] sm:px-6 flex items-center justify-end gap-3">
          <button
            onClick={onClose}
            className="px-4 py-2 text-muted-foreground hover:text-foreground transition-colors"
          >
            Cancel
          </button>
          <button
            onClick={handleSave}
            disabled={!formData.name || saving}
            className="flex items-center gap-2 px-6 py-2 bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {saving ? (
              <>
                <div className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                Saving...
              </>
            ) : (
              <>
                <Save className="w-4 h-4" />
                {isCreating ? 'Create Profile' : 'Save Changes'}
              </>
            )}
          </button>
        </div>
      </motion.div>
    </motion.div>
  );
}
