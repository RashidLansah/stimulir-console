import React, { useEffect, useMemo, useState } from 'react';
import {
  Alert,
  Image,
  KeyboardAvoidingView,
  Modal,
  Platform,
  Pressable,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import * as WebBrowser from 'expo-web-browser';
import { useNavigation, useRoute } from '@react-navigation/native';
import type { RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import Svg, { Circle, Path, Rect } from 'react-native-svg';
import { SvgUri } from 'react-native-svg';

import {
  addBusinessProfileMember,
  billingAttach,
  billingCancel,
  billingCheckout,
  connectLedger,
  connectIntegration,
  completeIntegrationCallback,
  createBusinessProfile,
  disconnectLedger,
  disconnectFinanceOAuth,
  disconnectEngineeringIntegration,
  fetchAgentPingMessages,
  fetchAgentPingSessions,
  disconnectMailOAuth,
  extendTrueLayerIntegration,
  disconnectIntegration,
  fetchBillingCustomer,
  fetchBillingProducts,
  fetchBusinessAdaptiveExecutionLineage,
  fetchFinanceOAuthConnections,
  fetchEngineeringIntegrations,
  fetchAdminIntegrationProviderToggles,
  fetchBusinessAiAccess,
  fetchIntegrationProviders,
  fetchIntegrations,
  fetchLedgerAccounts,
  fetchLedgerJournalEntries,
  fetchLedgerJournalProposals,
  fetchLedgerLiquiditySources,
  fetchLedgerOverview,
  fetchLedgerSourceObjects,
  fetchLedgerTaxCodes,
  fetchLedgerVatPeriods,
  fetchLedgerVatReturns,
  fetchPendingBrowserContextRequests,
  fetchBusinessAuditSettings,
  fetchMailOAuthStatus,
  fetchBusinessProfileMembers,
  fetchBusinessProfileStats,
  importLedgerLiquiditySources,
  openBillingPortal,
  removeBusinessProfileMember,
  resyncIntegration,
  saveLedgerAccountMapping,
  sendAgentPingMessage,
  startEngineeringOAuth,
  startFinanceOAuth,
  syncEngineeringLinear,
  startMailOAuth,
  updateIntegration,
  type BillingCheckoutResult,
  type BillingCustomerResponse,
  type BillingOption,
  type BillingProduct,
  type BusinessProfileMutation,
  type BusinessAuditSettingsMutation,
  updateBusinessProfile,
  updateBusinessAiFeatureEnabled,
  updateBusinessAiWorkspaceEnabled,
  updateBusinessAuditSettings,
  updateEngineeringIntegration,
  validateEngineeringIntegration,
} from '../lib/api';
import { fixturesEnabled } from '../lib/parity-fixtures';
import { colors, radii, spacing, typography } from '../lib/theme';
import { Icon } from '../components/mobile/Icon';
import { PreviewIndicator } from '../components/mobile/PreviewIndicator';
import { useBusinessAiAccess } from '../hooks/useBusinessAiAccess';
import type { MoreStackParamList } from '../navigation/types';
import { useAuth } from '../state/auth';
import { useProfiles } from '../state/profile';
import { monthScopeKey, useMonthScope } from '../state/month-scope';
import type {
  BusinessAuditSettings,
  AdaptiveExecutionLineageEvent,
  AdaptiveExecutionLineageNode,
  AgentPingMessage,
  AgentPingSession,
  BusinessAdaptiveExecutionLineage,
  BusinessAiAccess,
  BusinessProfile,
  BusinessProfileMember,
  BusinessProfileStats,
  EngineeringIntegrationConfig,
  EngineeringIntegrationProvider,
  FinanceOAuthConnection,
  IntegrationConnection,
  IntegrationProvider,
  LedgerAccountRecord,
  LedgerJournalEntryRecord,
  LedgerJournalProposalRecord,
  LedgerLiquiditySourceRecord,
  LedgerOverview,
  LedgerSourceObjectRecord,
  LedgerTaxCodeRecord,
  LedgerVatPeriodRecord,
  LedgerVatReturnRecord,
  OpsWorkspace,
} from '../types/api';
import type { PendingBrowserContextRequest } from '../lib/api';

type Navigation = NativeStackNavigationProp<MoreStackParamList, 'ManageProfiles'>;
type ScreenRoute = RouteProp<MoreStackParamList, 'ManageProfiles'>;
type MobileIconName = React.ComponentProps<typeof Icon>['name'];
type EditorMode = 'create' | 'edit';
type EditorTab = 'general' | 'team' | 'integrations' | 'workflows';
type ProfileViewTab = 'overview' | 'adaptive-memory' | 'billing';
type BusinessOpsProvider = 'attio' | 'stripe';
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

WebBrowser.maybeCompleteAuthSession();

const PRO_MONTHLY_PRODUCT_ID = 'pro';
const PRO_ANNUAL_PRODUCT_ID = 'pro-annual';
const CASH_ADDON_PRODUCT_ID = 'unlimited';
const BILLING_PRODUCT_ORDER = ['free', 'pro', 'pro-annual', 'unlimited', 'starter-pack', 'plus-pack', 'power-pack'];
const BILLING_SCENARIO_TEXT: Record<string, string> = {
  scheduled: 'Plan Scheduled',
  active: 'Current Plan',
  renew: 'Renew',
  upgrade: 'Upgrade',
  new: 'Enable',
  downgrade: 'Downgrade',
  cancel: 'Cancel Plan',
};
const WORKSPACE_AUDIT_FEATURE_KEY = 'workspace_audit';
const QUICK_VALIDATION_FEATURE_KEY = 'quick_validation';
const ADAPTIVE_COMPUTE_FEATURE_KEY = 'adaptive_compute';

const INDUSTRY_OPTIONS = [
  'Technology',
  'Finance',
  'Healthcare',
  'Retail',
  'Manufacturing',
  'Professional Services',
  'Other',
];

const COMPANY_SIZE_OPTIONS = ['1-10', '11-50', '51-200', '201-500', '500+'];

const EDIT_TABS: Array<{ key: EditorTab; label: string; icon: 'building-2' | 'settings' | 'link' | 'layers' }> = [
  { key: 'general', label: 'General', icon: 'building-2' },
  { key: 'team', label: 'Team', icon: 'layers' },
  { key: 'integrations', label: 'Integrations', icon: 'link' },
  { key: 'workflows', label: 'Workflows', icon: 'settings' },
];

const CREATE_TABS: Array<{ key: EditorTab; label: string; icon: 'building-2' | 'settings' }> = [
  { key: 'general', label: 'General', icon: 'building-2' },
  { key: 'workflows', label: 'Workflows', icon: 'settings' },
];

type McpProvider = EngineeringIntegrationProvider;
type MailProvider = 'gmail' | 'outlook';
type CommunicationProvider = string;

interface MailOAuthStatus {
  status: string;
  connected_email?: string | null;
  owner_user_id?: string | null;
  owner_email?: string | null;
  ownership_scope?: 'user' | 'business' | string;
}

interface PlatformProviderToggleState {
  provider: string;
  enabled: boolean;
  is_preview: boolean;
  superadmin_only?: boolean;
}

interface CommunicationInboxState {
  provider: CommunicationProvider;
  sessionKey: string | null;
}

const ACCOUNTING_PROVIDER_META: Record<string, { blurb: string }> = {
  xero: { blurb: 'Bank feeds, bills and invoices' },
  quickbooks: { blurb: 'Banking, bills and invoices' },
  free_agent: { blurb: 'Transactions, bills and expenses' },
  truelayer: { blurb: 'Open banking bank feeds and consented account access' },
};

const TRUELAYER_SYNC_OPTIONS = [
  { value: 'manual', label: 'Manual only' },
  { value: 'weekly', label: 'Weekly' },
  { value: 'twice_weekly', label: 'Twice weekly' },
] as const;
const TRUELAYER_RENEWAL_PROMPT_DAYS = 14;

function getWorkspaceAuditFeature(access: BusinessAiAccess | null) {
  return access?.features?.find((row) => row.key === WORKSPACE_AUDIT_FEATURE_KEY) || null;
}

function isWorkspaceAuditDisabledError(error: unknown): boolean {
  const statusCode = Number((error as any)?.status || (error as any)?.response?.status || 0);
  const detail = String(
    (error as any)?.detail ||
      (error as any)?.response?.data?.detail ||
      (error as any)?.message ||
      ''
  ).toLowerCase();
  return (statusCode === 403 && detail.includes('workspace audit')) || detail.includes('workspace audit is disabled');
}

const MAIL_PROVIDER_META: Record<MailProvider, { label: string; blurb: string; preview: boolean }> = {
  gmail: { label: 'Gmail', blurb: 'Mailbox sync, attachment capture and ingestion triggers', preview: false },
  outlook: { label: 'Outlook', blurb: 'Mailbox sync, attachment capture and ingestion triggers', preview: true },
};

const COMMUNICATION_PROVIDER_ORDER: CommunicationProvider[] = ['slack', 'teams', 'telegram', 'whatsapp'];

const COMMUNICATION_PROVIDER_META: Record<
  string,
  {
    label: string;
    blurb: string;
    preview: boolean;
    sourceLabel: string;
    setupHint?: string;
    identityLabel?: string;
    defaultIdentity?: string;
  }
> = {
  slack: {
    label: 'Slack',
    blurb: 'Workspace channels and DMs routed through the execution-engine gateway',
    preview: true,
    sourceLabel: 'source: agent-ping',
    setupHint: 'Install the Slack app in the target workspace, then send the first DM or channel message to create a session.',
    identityLabel: 'Stimulir bot',
    defaultIdentity: 'Stimulir Slack bot',
  },
  teams: {
    label: 'Teams',
    blurb: 'Teams threads and DMs available for context requests and replies',
    preview: true,
    sourceLabel: 'source: agent-ping',
    setupHint: 'Register the bot messaging endpoint, then send the first Teams message to create a session.',
    identityLabel: 'Stimulir bot',
    defaultIdentity: 'Stimulir Teams bot',
  },
  telegram: {
    label: 'Telegram',
    blurb: 'Bot-based Telegram conversations via @stimulirbot delivered into the execution-engine gateway',
    preview: true,
    sourceLabel: 'source: agent-ping',
    setupHint: 'Set the bot token, keep the username at @stimulirbot, then have the customer send the first message to the bot.',
    identityLabel: 'Stimulir username',
    defaultIdentity: '@stimulirbot',
  },
  whatsapp: {
    label: 'WhatsApp',
    blurb: 'Linked-device WhatsApp number routed through the execution-engine transport',
    preview: true,
    sourceLabel: 'source: agent-ping',
    setupHint: 'Link the Stimulir WhatsApp number via QR in the execution-engine before expecting inbound sessions.',
    identityLabel: 'Stimulir number',
    defaultIdentity: '+44 7704 809176',
  },
  discord: {
    label: 'Discord',
    blurb: 'Discord community threads and DMs delivered through the execution-engine gateway',
    preview: true,
    sourceLabel: 'source: agent-ping',
    setupHint: 'Enable the Discord bot, then send the first DM or thread message to create a session.',
    identityLabel: 'Stimulir bot',
    defaultIdentity: 'Stimulir Discord bot',
  },
};

function getCommunicationProviderMeta(provider: string) {
  const meta = COMMUNICATION_PROVIDER_META[provider];
  if (meta) return meta;
  return {
    label: titleCase(provider.replace(/_/g, ' ')),
    blurb: 'Communication sessions delivered through the execution-engine gateway',
    preview: true,
    sourceLabel: 'source: agent-ping',
    setupHint: 'Enable the provider and deliver the first inbound message to create a session.',
    identityLabel: 'Stimulir identity',
  };
}

function getCommunicationProviderIdentity(provider: string) {
  const meta = getCommunicationProviderMeta(provider);
  return {
    label: meta.identityLabel || 'Stimulir identity',
    value: meta.defaultIdentity || null,
  };
}

function getOrderedCommunicationProviders(providers: Iterable<string>): CommunicationProvider[] {
  const unique = [...new Set(Array.from(providers).map((provider) => String(provider || '').trim().toLowerCase()).filter(Boolean))];
  const known = COMMUNICATION_PROVIDER_ORDER.filter((provider) => unique.includes(provider));
  const extras = unique
    .filter((provider) => !COMMUNICATION_PROVIDER_ORDER.includes(provider))
    .sort((a, b) => a.localeCompare(b));
  return [...known, ...extras];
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

const MCP_ITEMS: Array<{ key: McpProvider; label: string; blurb: string; domains: string[] }> = [
  { key: 'github_mcp', label: 'GitHub', blurb: 'Repos and pull requests', domains: ['engineering'] },
  { key: 'linear_mcp', label: 'Linear', blurb: 'Issues and project workflow', domains: ['engineering'] },
  { key: 'notion_mcp', label: 'Notion', blurb: 'Docs and databases', domains: ['engineering', 'finance', 'growth'] },
  {
    key: 'google_workspace',
    label: 'Google Workspace',
    blurb: 'Gmail, Calendar, Sheets and Docs for chat, scheduling, and artifact export',
    domains: ['engineering', 'finance', 'growth'],
  },
];

const PROVIDER_LOGO_URI: Record<string, string> = {
  stimulir_ledger: 'https://console.stimulir.com/icon-48.png',
  xero: 'https://console.stimulir.com/assets/integrations/xero.svg',
  quickbooks: 'https://console.stimulir.com/assets/integrations/quickbooks.svg',
  free_agent: 'https://console.stimulir.com/assets/integrations/free-agent.svg',
  truelayer: 'https://console.stimulir.com/assets/integrations/truelayer.png',
  attio: 'https://console.stimulir.com/assets/integrations/attio.svg',
  stripe: 'https://console.stimulir.com/assets/integrations/stripe.svg',
  gmail: 'https://console.stimulir.com/assets/integrations/gmail.svg',
  outlook: 'https://console.stimulir.com/assets/integrations/outlook.svg',
  google_workspace: 'https://console.stimulir.com/assets/integrations/google.svg',
};

const PROFILE_PROVIDER_LABELS: Record<string, string> = {
  stimulir_ledger: 'Stimulir Ledger',
  xero: 'Xero',
  quickbooks: 'QuickBooks',
  free_agent: 'FreeAgent',
  truelayer: 'TrueLayer',
  attio: 'Attio',
  stripe: 'Stripe',
  gmail: 'Gmail',
  outlook: 'Outlook',
  google_workspace: 'Google Workspace',
  slack: 'Slack',
  teams: 'Teams',
  telegram: 'Telegram',
  whatsapp: 'WhatsApp',
  github_mcp: 'GitHub',
  linear_mcp: 'Linear',
  notion_mcp: 'Notion',
};

type ProfileIntegration = NonNullable<BusinessProfile['integration']>;

function getProfileIntegrationLabel(provider: string): string {
  return PROFILE_PROVIDER_LABELS[provider] || titleCase(provider.replace(/_mcp$/i, '').replace(/_/g, ' '));
}

function getActiveProfileIntegrations(profile: BusinessProfile): ProfileIntegration[] {
  const rows = Array.isArray(profile.integrations) ? profile.integrations : [];
  const activeRows = rows.filter((row): row is ProfileIntegration => Boolean(row && row.status === 'active'));
  if (activeRows.length > 0) return activeRows;
  return profile.integration && profile.integration.status === 'active' ? [profile.integration] : [];
}

function getProfileIntegrationDisplayName(integration: ProfileIntegration): string {
  return String(integration.tenant_name || getProfileIntegrationLabel(integration.provider)).trim();
}

function ConnectedIntegrationStack({
  integrations,
}: {
  integrations: ProfileIntegration[];
}) {
  const visible = integrations.slice(0, 4);
  const extra = integrations.length - visible.length;

  return (
    <View style={styles.integrationStack}>
      {visible.map((integration, index) => (
        <View
          key={`${integration.provider}-${index}`}
          style={[
            styles.integrationStackItem,
            index > 0 && styles.integrationStackItemOverlap,
            { zIndex: visible.length - index },
          ]}
        >
          <ProviderLogo provider={integration.provider} />
        </View>
      ))}
      {extra > 0 ? (
        <View style={[styles.integrationStackItem, styles.integrationStackItemOverlap, styles.integrationStackExtra]}>
          <Text style={styles.integrationStackExtraText}>+{extra}</Text>
        </View>
      ) : null}
    </View>
  );
}

const LEDGER_SECTION_META: Record<
  LedgerDrilldownKey,
  {
    label: string;
    title: string;
    emptyText: string;
    loader: (businessProfileId: string) => Promise<LedgerDrilldownItemsMap[LedgerDrilldownKey]>;
  }
> = {
  accounts: {
    label: 'Accounts',
    title: 'Chart of accounts',
    emptyText: 'No ledger accounts seeded yet.',
    loader: fetchLedgerAccounts,
  },
  liquiditySources: {
    label: 'Liquidity Sources',
    title: 'Bank and clearing sources',
    emptyText: 'No bank or Stripe sources discovered yet.',
    loader: (businessProfileId) => fetchLedgerLiquiditySources(businessProfileId, { providers: ['truelayer', 'stripe'] }),
  },
  taxCodes: {
    label: 'Tax Codes',
    title: 'Tax code catalog',
    emptyText: 'No tax codes seeded yet.',
    loader: fetchLedgerTaxCodes,
  },
  journals: {
    label: 'Journals',
    title: 'Posted journals',
    emptyText: 'No journal entries posted yet.',
    loader: (businessProfileId) => fetchLedgerJournalEntries(businessProfileId, { limit: 50 }),
  },
  pendingProposals: {
    label: 'Pending Review',
    title: 'Pending journal proposals',
    emptyText: 'No pending proposals right now.',
    loader: (businessProfileId) => fetchLedgerJournalProposals(businessProfileId, { status: 'pending_review' }),
  },
  vatPeriods: {
    label: 'VAT Periods',
    title: 'VAT periods',
    emptyText: 'No VAT periods available yet.',
    loader: fetchLedgerVatPeriods,
  },
  draftVatReturns: {
    label: 'Draft VAT Returns',
    title: 'Draft VAT returns',
    emptyText: 'No draft VAT returns yet.',
    loader: (businessProfileId) => fetchLedgerVatReturns(businessProfileId, { status: 'draft', limit: 50 }),
  },
  sourceObjects: {
    label: 'Source Objects',
    title: 'Ledger source objects',
    emptyText: 'No source objects have been ingested yet.',
    loader: (businessProfileId) => fetchLedgerSourceObjects(businessProfileId, { limit: 50 }),
  },
  proposals: {
    label: 'Proposals',
    title: 'All journal proposals',
    emptyText: 'No journal proposals yet.',
    loader: (businessProfileId) => fetchLedgerJournalProposals(businessProfileId),
  },
};

async function openInAppAuthUrl(url: string): Promise<void> {
  const target = String(url || '').trim();
  if (!target) throw new Error('Missing OAuth URL');
  await WebBrowser.openBrowserAsync(target, {
    controlsColor: colors.primary,
  });
}

function makeFinanceOAuthRedirectUri(params: {
  businessProfileId: string;
  provider: BusinessOpsProvider;
}): string {
  const search = new URLSearchParams({
    source: 'finance_oauth',
    provider: params.provider,
    business_profile_id: params.businessProfileId,
  });
  return `stimulir://integrations/callback?${search.toString()}`;
}

function parseFinanceOAuthCallback(url: string): {
  status?: string;
  error?: string;
} {
  try {
    const parsed = new URL(url);
    return {
      status: parsed.searchParams.get('status') || undefined,
      error: parsed.searchParams.get('error') || undefined,
    };
  } catch {
    return {};
  }
}

async function openInAppAuthSession(
  url: string,
  redirectUri: string,
): Promise<{ type: 'success'; url: string } | { type: 'cancel' }> {
  const target = String(url || '').trim();
  const redirectTarget = String(redirectUri || '').trim();
  if (!target) throw new Error('Missing OAuth URL');
  if (!redirectTarget) throw new Error('Missing OAuth redirect URI');
  const result = await WebBrowser.openAuthSessionAsync(target, redirectTarget, {
    preferEphemeralSession: true,
  });
  if (result.type !== 'success' || !result.url) {
    return { type: 'cancel' };
  }
  return { type: 'success', url: result.url };
}

function isTrueLayerConsentExpiringSoon(consentExpiresAt?: string | null): boolean {
  if (!consentExpiresAt) return false;
  const expiryMs = new Date(consentExpiresAt).getTime();
  if (!Number.isFinite(expiryMs)) return false;
  return expiryMs <= Date.now() + (TRUELAYER_RENEWAL_PROMPT_DAYS * 24 * 60 * 60 * 1000);
}

function sortBillingProducts(products: BillingProduct[]): BillingProduct[] {
  return [...products].sort((a, b) => {
    const aIdx = BILLING_PRODUCT_ORDER.indexOf(String(a.id || '').toLowerCase());
    const bIdx = BILLING_PRODUCT_ORDER.indexOf(String(b.id || '').toLowerCase());
    const aRank = aIdx >= 0 ? aIdx : Number.MAX_SAFE_INTEGER;
    const bRank = bIdx >= 0 ? bIdx : Number.MAX_SAFE_INTEGER;
    if (aRank !== bRank) return aRank - bRank;
    return String(a.name || '').localeCompare(String(b.name || ''));
  });
}

function isCreditPack(product: BillingProduct): boolean {
  return Boolean((product.items || []).some((item) => String(item?.usage_model || '').toLowerCase() === 'prepaid'));
}

function isRestrictedPlanAddon(product: BillingProduct): boolean {
  return Boolean(product.is_add_on) && !isCreditPack(product);
}

function getPricingButtonText(product: BillingProduct): string {
  const scenario = String(product.scenario || '').toLowerCase();
  const props = product.properties || {};
  if (props.has_trial) return 'Start Trial';
  if (scenario === 'active' && props.updateable) return 'Update';
  if (scenario === 'new' && props.is_one_off) return 'Purchase';
  return BILLING_SCENARIO_TEXT[scenario] || 'Enable Plan';
}

function formatScenarioLabel(scenario?: string | null): string {
  const value = String(scenario || '').trim();
  if (!value) return 'New';
  return value.charAt(0).toUpperCase() + value.slice(1);
}

function buildPrepaidOptions(product: BillingProduct): BillingOption[] {
  const prepaidItem = (product.items || []).find((item) => {
    return String(item?.usage_model || '').toLowerCase() === 'prepaid' && typeof item?.feature_id === 'string';
  });
  if (!prepaidItem || !prepaidItem.feature_id) return [];
  const quantity = Number(prepaidItem.billing_units || 0);
  if (!Number.isFinite(quantity) || quantity <= 0) return [];
  return [{ feature_id: prepaidItem.feature_id, quantity }];
}

function formatPreviewTotal(total?: number, currency?: string): string | null {
  if (typeof total !== 'number' || Number.isNaN(total)) return null;
  const safeCurrency = String(currency || 'USD').trim().toUpperCase() || 'USD';
  try {
    return new Intl.NumberFormat(undefined, { style: 'currency', currency: safeCurrency }).format(total);
  } catch {
    return `${safeCurrency} ${total.toFixed(2)}`;
  }
}

function getConfirmationTexts(result: BillingCheckoutResult): { title: string; message: string } {
  const product = result.product;
  const currentProduct = result.current_product;
  const scenario = String(product?.scenario || '').toLowerCase();
  const productName = String(product?.name || 'this plan');
  const currentProductName = String(currentProduct?.name || 'your current plan');
  const nextCycleDate = result.next_cycle?.starts_at
    ? new Date(result.next_cycle.starts_at).toLocaleDateString()
    : undefined;
  const isRecurring = !product?.properties?.is_one_off;

  if (scenario === 'new') {
    return isRecurring
      ? { title: `Subscribe to ${productName}`, message: `Subscribe to ${productName}. Charged immediately.` }
      : { title: `Purchase ${productName}`, message: `Purchase ${productName}. Charged immediately.` };
  }

  const confirmationText: Record<string, { title: string; message: string }> = {
    scheduled: { title: 'Already Scheduled', message: 'You already have this product scheduled.' },
    active: { title: 'Already Active', message: 'You are already subscribed to this product.' },
    renew: { title: 'Renew', message: `Renew your subscription to ${productName}.` },
    upgrade: {
      title: `Upgrade to ${productName}`,
      message: `Upgrade to ${productName}. Your card will be charged immediately.`,
    },
    downgrade: {
      title: `Downgrade to ${productName}`,
      message: `${currentProductName} will be cancelled. ${productName} begins ${nextCycleDate ?? 'next cycle'}.`,
    },
    cancel: {
      title: 'Cancel',
      message: `Your subscription to ${currentProductName} will end ${nextCycleDate ?? 'at the end of cycle'}.`,
    },
  };

  return confirmationText[scenario] || {
    title: 'Change Subscription',
    message: 'You are about to change your subscription.',
  };
}

function formatUsageBalance(value: unknown): string {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) return '∞';
    return new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(value);
  }
  if (typeof value === 'string') {
    const trimmed = value.trim();
    if (!trimmed) return '—';
    const lowered = trimmed.toLowerCase();
    if (lowered === 'inf' || lowered === 'infinity' || lowered === 'unlimited' || lowered === '∞') return '∞';
    const numeric = Number(trimmed);
    if (Number.isFinite(numeric)) return new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(numeric);
    return trimmed;
  }
  return '—';
}

function getFeatureBalance(customer: Record<string, unknown> | null, featureId: string): string {
  if (!customer) return '—';
  const features = customer.features;
  if (!features || typeof features !== 'object' || Array.isArray(features)) return '—';
  const feature = (features as Record<string, unknown>)[featureId];
  if (feature === null || feature === undefined) return '—';

  if (typeof feature === 'object' && !Array.isArray(feature)) {
    const featureObj = feature as Record<string, unknown>;
    if (featureObj.unlimited === true) return '∞';
    const candidate =
      featureObj.balance ??
      featureObj.remaining ??
      featureObj.value ??
      featureObj.included_usage ??
      null;
    return formatUsageBalance(candidate);
  }
  return formatUsageBalance(feature);
}

function getPrepaidPackUnits(product: BillingProduct): number | null {
  const prepaidItem = (product.items || []).find((item) => String(item?.usage_model || '').toLowerCase() === 'prepaid');
  const units = Number(prepaidItem?.billing_units || 0);
  if (!Number.isFinite(units) || units <= 0) return null;
  return units;
}

function getPrepaidPackPriceLabel(product: BillingProduct): string | null {
  const prepaidItem = (product.items || []).find((item) => String(item?.usage_model || '').toLowerCase() === 'prepaid');
  if (!prepaidItem) return null;

  if (prepaidItem.display && typeof prepaidItem.display === 'object' && !Array.isArray(prepaidItem.display)) {
    const primaryText = (prepaidItem.display as Record<string, unknown>).primary_text;
    if (typeof primaryText === 'string' && primaryText.trim()) {
      const normalized = primaryText.trim();
      const perIdx = normalized.toLowerCase().indexOf(' per ');
      return (perIdx > 0 ? normalized.slice(0, perIdx) : normalized).trim();
    }
  }

  const directAmount = Number(prepaidItem.price || 0);
  if (Number.isFinite(directAmount) && directAmount > 0) {
    return `£${directAmount.toLocaleString(undefined, { maximumFractionDigits: 2 })}`;
  }

  const tierAmountRaw = Array.isArray(prepaidItem.tiers) ? prepaidItem.tiers[0]?.amount : null;
  const tierAmount = Number(tierAmountRaw || 0);
  if (Number.isFinite(tierAmount) && tierAmount > 0) {
    return `£${tierAmount.toLocaleString(undefined, { maximumFractionDigits: 2 })}`;
  }
  return null;
}

function getRecurringPriceLabel(product: BillingProduct | null): string | null {
  if (!product) return null;
  const priceItem = (product.items || []).find((item) => {
    const amount = Number(item?.price);
    return Number.isFinite(amount) && amount > 0;
  });
  if (!priceItem) return null;
  const amount = Number(priceItem.price);
  const interval = String(priceItem.interval || '').toLowerCase();
  const cycle = interval === 'year' ? 'year' : interval === 'month' ? 'month' : interval;
  if (!cycle) return `£${amount.toLocaleString()}`;
  return `£${amount.toLocaleString()} / ${cycle}`;
}

type ActiveCustomerProduct = {
  id: string;
  name: string;
  status: string;
  isAddOn: boolean;
  quantity?: number | null;
};

function getActiveCustomerProducts(customer: Record<string, unknown> | null): ActiveCustomerProduct[] {
  if (!customer) return [];
  const products = customer.products;
  if (!Array.isArray(products)) return [];
  const activeStatuses = new Set(['active', 'scheduled']);

  return products
    .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === 'object'))
    .map((item) => {
      const quantityRaw = Number(item.quantity);
      return {
        id: String(item.id || '').trim(),
        name: String(item.name || item.id || 'Unknown').trim(),
        status: String(item.status || '').toLowerCase(),
        isAddOn: Boolean(item.is_add_on),
        quantity: Number.isFinite(quantityRaw) ? quantityRaw : null,
      };
    })
    .filter((item) => item.id && activeStatuses.has(item.status));
}

function getDisplayProductName(product: BillingProduct | ActiveCustomerProduct): string {
  const id = String(product.id || '').trim().toLowerCase();
  if (id === CASH_ADDON_PRODUCT_ID) return 'Cash';
  if (id === PRO_ANNUAL_PRODUCT_ID) return 'Pro (Annual)';
  return String(product.name || product.id || 'Unknown').trim();
}

function isCurrentPlanScenario(scenario?: string | null): boolean {
  const value = String(scenario || '').toLowerCase();
  return value === 'active' || value === 'scheduled';
}

function confirmNative(title: string, message: string, confirmText = 'Confirm', cancelText = 'Cancel'): Promise<boolean> {
  return new Promise((resolve) => {
    Alert.alert(title, message, [
      { text: cancelText, style: 'cancel', onPress: () => resolve(false) },
      { text: confirmText, onPress: () => resolve(true) },
    ]);
  });
}

function extractApiErrorMessage(error: unknown, fallback: string): string {
  const message = String((error as any)?.message || '').trim();
  if (!message) return fallback;
  try {
    const parsed = JSON.parse(message);
    if (typeof parsed?.detail === 'string' && parsed.detail.trim()) return parsed.detail.trim();
    if (typeof parsed?.detail?.message === 'string' && parsed.detail.message.trim()) return parsed.detail.message.trim();
  } catch {
    // fall through
  }
  return message || fallback;
}

type ProfileOverviewTone = 'default' | 'muted';
type AdaptiveLayoutMode = 'columns' | 'grouped';
type AdaptiveEventFilter = 'all' | 'failed' | 'running' | 'queued' | 'succeeded';

const ADAPTIVE_COLUMN_ORDER = ['sources', 'packs', 'manifests', 'policies', 'activations'] as const;
const ADAPTIVE_COLUMN_LABELS: Record<string, string> = {
  sources: 'Adaptations',
  packs: 'Packs',
  manifests: 'Adapters',
  policies: 'Policies',
  activations: 'Runtime',
};
const ADAPTIVE_EVENT_FILTERS: Array<{ key: AdaptiveEventFilter; label: string }> = [
  { key: 'all', label: 'all' },
  { key: 'failed', label: 'failed' },
  { key: 'running', label: 'in-progress' },
  { key: 'queued', label: 'queued' },
  { key: 'succeeded', label: 'succeeded' },
];

function formatOpsDomainLabel(domain: string): string {
  const labels: Record<string, string> = {
    finance: 'Finance',
    engineering: 'Engineering',
    growth: 'Growth',
    legal: 'Legal',
  };
  return labels[domain] || titleCase(domain);
}

function readProfileMetadataString(profile: BusinessProfile, keys: string[]): string {
  const metadata = profile.metadata || {};
  for (const key of keys) {
    const value = metadata[key];
    if (typeof value === 'string' && value.trim()) return value.trim();
    if (typeof value === 'number' && Number.isFinite(value)) return String(value);
  }
  return '';
}

function formatProfileDate(value?: string | null): string {
  if (!value) return 'Not set';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return 'Not set';
  return date.toLocaleDateString(undefined, { day: '2-digit', month: 'short', year: 'numeric' });
}

function resolveCompanyRecord(profile: BusinessProfile): {
  value: string;
  meta?: string;
  detail?: string;
  tone: ProfileOverviewTone;
} {
  const companyNumber = readProfileMetadataString(profile, [
    'company_number',
    'companyNumber',
    'companies_house_number',
    'companiesHouseNumber',
    'company_registration_number',
    'companyRegistrationNumber',
    'registration_number',
    'registered_number',
  ]);
  const incorporatedOn = readProfileMetadataString(profile, [
    'incorporated_on',
    'incorporatedOn',
    'incorporation_date',
    'incorporationDate',
    'date_of_incorporation',
    'dateOfIncorporation',
  ]);
  const entityType = readProfileMetadataString(profile, [
    'company_type',
    'companyType',
    'legal_entity_type',
    'legalEntityType',
    'entity_type',
    'entityType',
  ]);
  const registry = readProfileMetadataString(profile, [
    'company_registry',
    'companyRegistry',
    'registration_authority',
    'registrationAuthority',
    'jurisdiction',
  ]);
  const valueParts = [
    companyNumber ? `No. ${companyNumber}` : '',
    incorporatedOn ? `Incorporated ${formatProfileDate(incorporatedOn)}` : '',
  ].filter(Boolean);

  return {
    value: valueParts.length > 0 ? valueParts.join(' · ') : 'Not set',
    meta: entityType || undefined,
    detail: registry || (companyNumber ? 'Company register' : undefined),
    tone: valueParts.length > 0 ? 'default' : 'muted',
  };
}

function isGovernModeEnabled(profile: BusinessProfile | null): boolean {
  if (!profile) return false;
  const workflows = profile.approval_workflows || {};
  return Boolean(workflows.govern_mode_enabled);
}

function adaptiveStatusBucket(status?: string | null): AdaptiveEventFilter | 'neutral' {
  const value = String(status || '').toLowerCase();
  if (['failed', 'error', 'cancelled'].includes(value)) return 'failed';
  if (['running', 'in_progress', 'processing', 'active'].includes(value)) return 'running';
  if (['queued', 'pending', 'scheduled'].includes(value)) return 'queued';
  if (['succeeded', 'success', 'completed', 'compiled', 'adapted', 'ok'].includes(value)) return 'succeeded';
  return 'neutral';
}

function sortAdaptiveByRecency<T extends { timestamp?: string | null }>(left: T, right: T): number {
  const leftTime = new Date(left.timestamp || 0).getTime() || 0;
  const rightTime = new Date(right.timestamp || 0).getTime() || 0;
  return rightTime - leftTime;
}

function adaptiveKindLabel(kind?: string | null): string {
  const value = String(kind || '').replace(/[_-]/g, ' ');
  if (!value.trim()) return 'Record';
  return value
    .split(' ')
    .filter(Boolean)
    .map((chunk) => chunk.charAt(0).toUpperCase() + chunk.slice(1))
    .join(' ');
}

function adaptiveNodeLabel(node: AdaptiveExecutionLineageNode): string {
  const label = String(node.label || '').trim();
  if (label) return label;
  const metaLabel = String(node.meta?.name || node.meta?.title || '').trim();
  return metaLabel || adaptiveKindLabel(node.kind);
}

function adaptiveNodeSubtitle(node: AdaptiveExecutionLineageNode): string | null {
  const scope = String(node.meta?.scope || node.meta?.source || node.meta?.domain || '').trim();
  if (scope) return scope;
  const column = ADAPTIVE_COLUMN_LABELS[node.column];
  return column || null;
}

function adaptiveShortText(value: string, maxLength = 42): string {
  const text = String(value || '').trim();
  if (text.length <= maxLength) return text;
  return `${text.slice(0, Math.max(0, maxLength - 1)).trim()}…`;
}

function formatAdaptiveTimestamp(value?: string | null): string {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '—';
  return date.toLocaleDateString(undefined, {
    day: '2-digit',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function adaptiveNodeAccentColor(kind?: string | null): string {
  const value = String(kind || '').toLowerCase();
  if (value.includes('manifest') || value.includes('adapter_pack')) return '#0ea5e9';
  if (value.includes('adapter')) return '#f97316';
  if (value.includes('policy')) return '#f59e0b';
  if (value.includes('runtime') || value.includes('generation')) return '#10b981';
  return colors.primary;
}

function adaptiveStatusColor(status?: string | null): string {
  const bucket = adaptiveStatusBucket(status);
  if (bucket === 'failed') return colors.reject;
  if (bucket === 'running') return '#f59e0b';
  if (bucket === 'queued') return '#6366f1';
  if (bucket === 'succeeded') return colors.success;
  return colors.mutedForeground;
}

function adaptiveStatusSoftColor(status?: string | null): string {
  const bucket = adaptiveStatusBucket(status);
  if (bucket === 'failed') return colors.rejectSoft;
  if (bucket === 'running') return colors.warningSoft;
  if (bucket === 'queued') return '#eef2ff';
  if (bucket === 'succeeded') return colors.successSoft;
  return colors.cardSoft;
}

function matchesAdaptiveNodeQuery(node: AdaptiveExecutionLineageNode, query: string): boolean {
  const needle = query.trim().toLowerCase();
  if (!needle) return true;
  const haystack = [
    node.id,
    node.label,
    node.kind,
    node.column,
    node.status,
    ...Object.entries(node.meta || {}).map(([key, value]) => `${key} ${String(value)}`),
  ]
    .filter(Boolean)
    .join(' ')
    .toLowerCase();
  return haystack.includes(needle);
}

function matchesAdaptiveEventQuery(
  event: AdaptiveExecutionLineageEvent,
  query: string,
  nodeMap: Map<string, AdaptiveExecutionLineageNode>
): boolean {
  const needle = query.trim().toLowerCase();
  if (!needle) return true;
  const relatedNode = event.related_node_id ? nodeMap.get(event.related_node_id) : null;
  const haystack = [event.title, event.kind, event.status, event.detail, relatedNode?.label]
    .filter(Boolean)
    .join(' ')
    .toLowerCase();
  return haystack.includes(needle);
}

function makeFixtureAdaptiveLineage(profileId: string): BusinessAdaptiveExecutionLineage {
  const now = new Date();
  const isoMinutesAgo = (minutes: number) => new Date(now.getTime() - minutes * 60 * 1000).toISOString();
  const nodes: AdaptiveExecutionLineageNode[] = [
    { id: 'source-business-pattern', column: 'sources', kind: 'business_pattern', label: 'Business pattern adapted', status: 'adapted', timestamp: isoMinutesAgo(9), meta: { scope: 'business' } },
    { id: 'source-skill', column: 'sources', kind: 'skill_adapted', label: 'Skill adapted', status: 'failed', timestamp: isoMinutesAgo(14), meta: { scope: 'skill' } },
    { id: 'pack-1', column: 'packs', kind: 'adapter_pack', label: 'Skill adapted pack', status: 'succeeded', timestamp: isoMinutesAgo(6), meta: { source: 'skill adapted' } },
    { id: 'manifest-1', column: 'manifests', kind: 'adapter', label: 'Skill adapted build', status: 'completed', timestamp: isoMinutesAgo(4), meta: { domain: 'finance' } },
    { id: 'policy-1', column: 'policies', kind: 'policy', label: 'Business pattern route', status: 'running', timestamp: isoMinutesAgo(3), meta: { domain: 'finance' } },
    { id: 'runtime-1', column: 'activations', kind: 'runtime', label: 'system:adaptive-loop-probe', status: 'succeeded', timestamp: isoMinutesAgo(2), meta: { source: 'generation' } },
  ];
  return {
    business_id: profileId,
    summary: {
      active_patterns: 1,
      internalization_packs: 3,
      active_manifests: 1,
      active_policies: 1,
      runtime_activations: 1,
      failed_activations: 1,
    },
    nodes,
    edges: [
      { source: 'source-business-pattern', target: 'pack-1', label: 'adapted' },
      { source: 'source-skill', target: 'pack-1', label: 'compiled' },
      { source: 'pack-1', target: 'manifest-1', label: 'compiled' },
      { source: 'manifest-1', target: 'policy-1', label: 'queued' },
      { source: 'policy-1', target: 'runtime-1', label: 'runtime' },
    ],
    events: [
      { id: 'event-1', kind: 'system:adaptive-loop-probe', title: 'system:adaptive-loop-probe', status: 'succeeded', timestamp: isoMinutesAgo(2), related_node_id: 'runtime-1', detail: 'generation · Skill adapted build · ok' },
      { id: 'event-2', kind: 'smoke_runtime_load', title: 'smoke_runtime_load', status: 'succeeded', timestamp: isoMinutesAgo(3), related_node_id: 'manifest-1', detail: 'adapter validation · Skill adapted adapter · ok' },
      { id: 'event-3', kind: 'signal_search', title: 'signal_search', status: 'failed', timestamp: isoMinutesAgo(12), related_node_id: 'source-skill', detail: 'generation · Skill adapted build · fail' },
      { id: 'event-4', kind: '24c7a1f8-485e-4053-ac69-5adacc95e6d1', title: '24c7a1f8-485e-4053-ac69-5adacc95e6d1', status: 'running', timestamp: isoMinutesAgo(20), related_node_id: 'policy-1', detail: 'generation · Business pattern adapted build · warn' },
    ],
  };
}

export function ManageProfilesScreen() {
  const navigation = useNavigation<Navigation>();
  const route = useRoute<ScreenRoute>();
  const { profiles, selectedProfileId, setSelectedProfileId, refreshProfiles } = useProfiles();

  const [searchQuery, setSearchQuery] = useState('');
  const [profileViewTab, setProfileViewTab] = useState<ProfileViewTab>('overview');
  const [editorMode, setEditorMode] = useState<EditorMode | null>(null);
  const [editingProfile, setEditingProfile] = useState<BusinessProfile | null>(null);

  useEffect(() => {
    if (!route.params?.openCreate) return;
    setEditingProfile(null);
    setEditorMode('create');
    navigation.setParams({ openCreate: undefined });
  }, [navigation, route.params?.openCreate]);

  const filteredProfiles = useMemo(() => {
    const needle = searchQuery.trim().toLowerCase();
    if (!needle) return profiles;
    return profiles.filter((profile) => {
      const haystack = `${profile.name || ''} ${profile.industry || ''}`.toLowerCase();
      return haystack.includes(needle);
    });
  }, [profiles, searchQuery]);

  const selectedProfile = useMemo(
    () => profiles.find((profile) => profile.id === selectedProfileId) || null,
    [profiles, selectedProfileId]
  );
  const {
    data: selectedAiAccessData,
    loading: selectedAiAccessLoading,
    availableWorkspaces,
    defaultWorkspace,
    getFeature,
  } = useBusinessAiAccess(selectedProfile?.id ?? null);
  const [selectedLineage, setSelectedLineage] = useState<BusinessAdaptiveExecutionLineage | null>(null);
  const [lineageLoading, setLineageLoading] = useState(false);

  const adaptiveComputeFeature = getFeature(ADAPTIVE_COMPUTE_FEATURE_KEY);
  const adaptiveMemoryAccessPending = Boolean(selectedProfile && selectedAiAccessLoading && !selectedAiAccessData);
  const adaptiveMemoryVisible = Boolean(
    selectedProfile && (fixturesEnabled || adaptiveMemoryAccessPending || adaptiveComputeFeature?.accessible)
  );
  const adaptiveMemoryPreview = adaptiveMemoryVisible && (fixturesEnabled || Boolean(adaptiveComputeFeature?.is_preview));
  const profileTabs = useMemo<Array<{ key: ProfileViewTab; label: string; preview?: boolean }>>(
    () => [
      { key: 'overview', label: 'Overview' },
      ...(adaptiveMemoryVisible
        ? [{ key: 'adaptive-memory' as const, label: 'Adaptive Memory', preview: adaptiveMemoryPreview }]
        : []),
      { key: 'billing', label: 'Billing' },
    ],
    [adaptiveMemoryPreview, adaptiveMemoryVisible]
  );

  useEffect(() => {
    if (profileViewTab === 'adaptive-memory' && !adaptiveMemoryVisible) {
      setProfileViewTab('overview');
    }
  }, [adaptiveMemoryVisible, profileViewTab]);

  useEffect(() => {
    const profileId = String(selectedProfile?.id || '').trim();
    if (!profileId || (!fixturesEnabled && !adaptiveComputeFeature?.accessible)) {
      setSelectedLineage(null);
      setLineageLoading(false);
      return;
    }

    let cancelled = false;
    setLineageLoading(true);

    if (fixturesEnabled) {
      setSelectedLineage(makeFixtureAdaptiveLineage(profileId));
      setLineageLoading(false);
      return;
    }

    void fetchBusinessAdaptiveExecutionLineage(profileId)
      .then((lineage) => {
        if (!cancelled) setSelectedLineage(lineage);
      })
      .catch(() => {
        if (!cancelled) setSelectedLineage(null);
      })
      .finally(() => {
        if (!cancelled) setLineageLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [adaptiveComputeFeature?.accessible, selectedProfile?.id]);

  return (
    <SafeAreaView style={styles.safe}>
      <View style={styles.header}>
        <View style={styles.headerTextWrap}>
          <Text style={styles.headerTitle}>View Profile</Text>
          <Text style={styles.headerSubtitle}>Manage all profiles</Text>
        </View>

        <TouchableOpacity
          style={styles.addButton}
          onPress={() => {
            setEditingProfile(null);
            setEditorMode('create');
          }}
          accessibilityLabel="Create business profile"
        >
          <Icon name="plus" size={16} color={colors.primaryForeground} />
        </TouchableOpacity>
      </View>

      <ScrollView contentContainerStyle={styles.scroll}>
        <View style={styles.searchWrap}>
          <Icon name="search" size={15} color={colors.mutedForeground} />
          <TextInput
            value={searchQuery}
            onChangeText={setSearchQuery}
            placeholder="Search profiles..."
            placeholderTextColor={colors.mutedForeground}
            style={styles.searchInput}
          />
        </View>

        <View style={styles.profileList}>
          {filteredProfiles.map((profile) => {
            const selected = profile.id === selectedProfileId;
            const activeIntegrations = getActiveProfileIntegrations(profile);
            const activeSummary = activeIntegrations.map(getProfileIntegrationDisplayName).join(' · ');
            return (
              <TouchableOpacity
                key={profile.id}
                style={[styles.profileCard, selected && styles.profileCardSelected]}
                activeOpacity={0.9}
                onPress={() => void setSelectedProfileId(profile.id)}
              >
                <View style={styles.profileHeaderRow}>
                  <View style={styles.profileHeaderLeft}>
                    <View style={styles.profileIconWrap}>
                      <Icon name="building-2" size={16} color={colors.primary} strokeWidth={1.75} />
                    </View>
                    <View style={styles.profileHeaderText}>
                      <Text style={styles.profileName} numberOfLines={1}>
                        {profile.name}
                      </Text>
                      <Text style={styles.profileIndustry} numberOfLines={1}>
                        {profile.industry || 'Profile'}
                      </Text>
                    </View>
                  </View>
                  <TouchableOpacity
                    style={styles.profileSettingsBtn}
                    onPress={(event) => {
                      event.stopPropagation();
                      setEditingProfile(profile);
                      setEditorMode('edit');
                    }}
                    accessibilityLabel={`Edit ${profile.name}`}
                  >
                    <Icon name="settings" size={14} color={colors.mutedForeground} strokeWidth={1.8} />
                  </TouchableOpacity>
                </View>

                {activeIntegrations.length > 0 ? (
                  <View style={[styles.integrationRow, integrationStyleForStatus('active')]}>
                    <ConnectedIntegrationStack integrations={activeIntegrations} />
                    <View style={styles.integrationSummaryTextWrap}>
                      <Text style={styles.integrationProvider} numberOfLines={1}>
                        {activeIntegrations.length === 1
                          ? getProfileIntegrationDisplayName(activeIntegrations[0])
                          : `${activeIntegrations.length} connected integrations`}
                      </Text>
                      <Text style={styles.integrationState} numberOfLines={1}>
                        {activeIntegrations.length === 1 ? 'Connected' : activeSummary}
                      </Text>
                    </View>
                    <Icon name="check" size={14} color={colors.success} />
                  </View>
                ) : profile.integration ? (
                  <View style={[styles.integrationRow, integrationStyleForStatus(profile.integration.status)]}>
                    <View style={styles.integrationLeft}>
                      <Text style={styles.integrationProvider} numberOfLines={1}>
                        {getProfileIntegrationDisplayName(profile.integration)}
                      </Text>
                      <Text style={styles.integrationState}>
                        {profile.integration.status === 'active'
                          ? 'Connected'
                          : titleCase(profile.integration.status)}
                      </Text>
                    </View>
                    {profile.integration.status === 'active' ? (
                      <Icon name="check" size={14} color={colors.success} />
                    ) : (
                      <Icon name="clock" size={14} color={colors.mutedForeground} />
                    )}
                  </View>
                ) : null}

                <View style={styles.statRow}>
                  <View style={styles.statCell}>
                    <Icon name="clipboard" size={14} color={colors.mutedForeground} />
                    <Text style={styles.statValue}>{profile.task_count ?? 0}</Text>
                    <Text style={styles.statLabel}>Tasks</Text>
                  </View>
                  <View style={styles.statCell}>
                    <Icon name="tag" size={14} color={colors.mutedForeground} />
                    <Text style={styles.statValue}>{activeIntegrations.length}</Text>
                    <Text style={styles.statLabel}>Connected</Text>
                  </View>
                  <View style={styles.statCell}>
                    <Icon name="trending-up" size={14} color={colors.mutedForeground} />
                    <Text style={styles.statValue}>{Object.keys(profile.context_patterns || {}).length}</Text>
                    <Text style={styles.statLabel}>Memory</Text>
                  </View>
                </View>

                {(profile.metadata?.size || profile.metadata?.location) ? (
                  <View style={styles.metaRow}>
                    {profile.metadata?.size ? (
                      <Text style={styles.metaText}>{String(profile.metadata.size)}</Text>
                    ) : null}
                    {profile.metadata?.location ? (
                      <Text style={styles.metaText}>{String(profile.metadata.location)}</Text>
                    ) : null}
                  </View>
                ) : null}

                <View style={styles.profileFooter}>
                  <View style={styles.profileFooterLeft}>
                    <Icon name="clock" size={12} color={colors.mutedForeground} />
                    <Text style={styles.profileFooterText}>
                      Updated {formatUpdatedDate(profile.updated_at)}
                    </Text>
                  </View>
                  <Icon name="chevron-right" size={14} color={colors.mutedForeground} />
                </View>
              </TouchableOpacity>
            );
          })}

          {filteredProfiles.length === 0 ? (
            <View style={styles.emptySearchWrap}>
              <Text style={styles.emptySearchTitle}>No profiles found</Text>
              <Text style={styles.emptySearchSub}>Try another search or create a new profile.</Text>
            </View>
          ) : null}
        </View>

        {selectedProfile ? (
          <View style={styles.selectedProfileShell}>
            <View style={styles.selectedProfileSummaryCard}>
              <View style={styles.selectedProfileSummaryTopRow}>
                <View style={styles.selectedProfileHeader}>
                  <View style={styles.placeholderIconWrap}>
                    <Icon name="building-2" size={22} color={colors.primary} strokeWidth={1.6} />
                  </View>
                  <View style={styles.selectedProfileHeaderText}>
                    <Text style={styles.selectedProfileName}>{selectedProfile.name}</Text>
                    <Text style={styles.selectedProfileIndustry}>{selectedProfile.industry || 'Profile'}</Text>
                  </View>
                </View>
                <TouchableOpacity
                  style={styles.editProfileBtn}
                  onPress={() => {
                    setEditingProfile(selectedProfile);
                    setEditorMode('edit');
                  }}
                >
                  <Text style={styles.editProfileBtnText}>Edit Profile</Text>
                </TouchableOpacity>
              </View>
              <View style={styles.profileTabRow}>
                {profileTabs.map((tab) => {
                  const active = profileViewTab === tab.key;
                  return (
                    <TouchableOpacity
                      key={tab.key}
                      style={[styles.profileTabBtn, active && styles.profileTabBtnActive]}
                      onPress={() => setProfileViewTab(tab.key)}
                      accessibilityLabel={tab.preview ? `${tab.label} preview` : tab.label}
                    >
                      <View style={styles.profileTabTextRow}>
                        <Text
                          style={[styles.profileTabText, active && styles.profileTabTextActive]}
                          numberOfLines={1}
                          adjustsFontSizeToFit
                          minimumFontScale={0.82}
                        >
                          {tab.label}
                        </Text>
                        {tab.preview ? <PreviewIndicator /> : null}
                      </View>
                    </TouchableOpacity>
                  );
                })}
              </View>
            </View>

            {profileViewTab === 'billing' ? (
              <BusinessProfileBillingPanel profile={selectedProfile} />
            ) : profileViewTab === 'adaptive-memory' ? (
              <BusinessProfileAdaptiveMemoryPanel
                profile={selectedProfile}
                lineage={selectedLineage}
                loading={lineageLoading || adaptiveMemoryAccessPending}
              />
            ) : (
              <BusinessProfileOverviewPanel
                profile={selectedProfile}
                adaptiveMemoryVisible={adaptiveMemoryVisible}
                adaptiveMemoryPreview={adaptiveMemoryPreview}
                adaptiveLineage={selectedLineage}
                adaptiveLineageLoading={lineageLoading || adaptiveMemoryAccessPending}
                availableWorkspaces={availableWorkspaces}
                defaultWorkspace={defaultWorkspace}
                onEditProfile={() => {
                  setEditingProfile(selectedProfile);
                  setEditorMode('edit');
                }}
              />
            )}
          </View>
        ) : (
          <View style={styles.placeholderCard}>
            <View style={styles.placeholderIconWrap}>
              <Icon name="building-2" size={38} color={colors.borderSoft} strokeWidth={1.5} />
            </View>
            <Text style={styles.placeholderTitle}>Select a Profile</Text>
            <Text style={styles.placeholderSub}>
              Choose a business profile from the list to view its setup and adaptive memory.
            </Text>
          </View>
        )}
      </ScrollView>

      <BusinessProfileEditorModal
        visible={editorMode !== null}
        mode={editorMode || 'edit'}
        profile={editingProfile}
        onClose={() => {
          setEditorMode(null);
          setEditingProfile(null);
        }}
        onSaved={async (profile) => {
          await refreshProfiles();
          await setSelectedProfileId(profile.id);
        }}
      />
    </SafeAreaView>
  );
}

function BusinessProfileBillingPanel({ profile }: { profile: BusinessProfile }) {
  const businessProfileId = String(profile.id || '').trim();
  const [loading, setLoading] = useState(true);
  const [products, setProducts] = useState<BillingProduct[]>([]);
  const [customerSnapshot, setCustomerSnapshot] = useState<BillingCustomerResponse | null>(null);
  const [actingProductId, setActingProductId] = useState<string | null>(null);
  const [openingPortal, setOpeningPortal] = useState(false);
  const [proBillingCycle, setProBillingCycle] = useState<'monthly' | 'annual'>('monthly');

  const loadBillingData = async (showLoading = true) => {
    if (!businessProfileId) {
      setProducts([]);
      setCustomerSnapshot(null);
      setLoading(false);
      return;
    }
    if (showLoading) setLoading(true);

    const [productsResult, customerResult] = await Promise.allSettled([
      fetchBillingProducts({ businessProfileId }),
      fetchBillingCustomer({ businessProfileId }),
    ]);

    if (productsResult.status === 'fulfilled') {
      setProducts(sortBillingProducts(productsResult.value));
    } else {
      setProducts([]);
      Alert.alert(
        'Billing Error',
        extractApiErrorMessage(productsResult.reason, 'Failed to load billing plans.'),
      );
    }

    if (customerResult.status === 'fulfilled') {
      setCustomerSnapshot(customerResult.value);
    } else {
      setCustomerSnapshot(null);
    }
    setLoading(false);
  };

  useEffect(() => {
    let mounted = true;
    const run = async () => {
      if (!mounted) return;
      await loadBillingData(true);
    };
    void run();
    return () => {
      mounted = false;
    };
  }, [businessProfileId]);

  const activeCustomerProducts = useMemo(
    () => getActiveCustomerProducts(customerSnapshot?.customer || null),
    [customerSnapshot?.customer],
  );
  const activeCustomerProductIds = useMemo(
    () => new Set(activeCustomerProducts.map((product) => product.id)),
    [activeCustomerProducts],
  );
  const subscriptionProducts = useMemo(
    () => products.filter((product) => !isCreditPack(product) && !isRestrictedPlanAddon(product)),
    [products],
  );
  const creditPackProducts = useMemo(
    () => products.filter((product) => isCreditPack(product)),
    [products],
  );
  const coreSubscriptionProducts = useMemo(
    () => subscriptionProducts.filter((product) => !product.is_add_on),
    [subscriptionProducts],
  );
  const freeProduct = useMemo(
    () => coreSubscriptionProducts.find((product) => product.id === 'free') || null,
    [coreSubscriptionProducts],
  );
  const proMonthlyProduct = useMemo(
    () => coreSubscriptionProducts.find((product) => product.id === PRO_MONTHLY_PRODUCT_ID) || null,
    [coreSubscriptionProducts],
  );
  const proAnnualProduct = useMemo(
    () => coreSubscriptionProducts.find((product) => product.id === PRO_ANNUAL_PRODUCT_ID) || null,
    [coreSubscriptionProducts],
  );
  const selectedProProduct = useMemo(() => {
    if (proBillingCycle === 'annual') return proAnnualProduct || proMonthlyProduct;
    return proMonthlyProduct || proAnnualProduct;
  }, [proBillingCycle, proAnnualProduct, proMonthlyProduct]);
  const otherCoreProducts = useMemo(
    () =>
      coreSubscriptionProducts.filter((product) => {
        return !['free', PRO_MONTHLY_PRODUCT_ID, PRO_ANNUAL_PRODUCT_ID].includes(product.id);
      }),
    [coreSubscriptionProducts],
  );
  const currentPlanProducts = useMemo(() => {
    const fromCustomer = activeCustomerProducts.filter((product) => !product.isAddOn);
    if (fromCustomer.length > 0) return fromCustomer;
    return coreSubscriptionProducts
      .filter((product) => isCurrentPlanScenario(product.scenario))
      .map((product) => ({
        id: product.id,
        name: product.name,
        status: String(product.scenario || ''),
        isAddOn: Boolean(product.is_add_on),
        quantity: null,
      }));
  }, [activeCustomerProducts, coreSubscriptionProducts]);
  const activeAddOnProducts = useMemo(
    () => activeCustomerProducts.filter((product) => product.isAddOn && product.id === CASH_ADDON_PRODUCT_ID),
    [activeCustomerProducts],
  );
  const hasCashAddOn = useMemo(
    () => activeCustomerProducts.some((product) => product.id === CASH_ADDON_PRODUCT_ID),
    [activeCustomerProducts],
  );

  useEffect(() => {
    if (activeCustomerProductIds.has(PRO_ANNUAL_PRODUCT_ID)) {
      setProBillingCycle('annual');
      return;
    }
    if (activeCustomerProductIds.has(PRO_MONTHLY_PRODUCT_ID)) {
      setProBillingCycle('monthly');
    }
  }, [activeCustomerProductIds]);

  const hasProducts = products.length > 0;

  const handleProductAction = async (product: BillingProduct) => {
    const productId = String(product.id || '').trim();
    if (!productId || !businessProfileId) return;
    const options = buildPrepaidOptions(product);

    try {
      setActingProductId(productId);
      const scenario = String(product.scenario || '').toLowerCase();

      if (scenario === 'cancel') {
        const approved = await confirmNative(
          `Cancel ${product.name}`,
          `End billing for ${product.name}.`,
          'Cancel Plan',
          'Keep Plan',
        );
        if (!approved) return;
        await billingCancel({
          product_id: productId,
          business_profile_id: businessProfileId,
        });
        Alert.alert('Billing', 'Plan cancellation updated.');
        await loadBillingData(false);
        return;
      }

      const checkoutResult = await billingCheckout({
        product_id: productId,
        business_profile_id: businessProfileId,
        options: options.length > 0 ? options : undefined,
      });

      if (checkoutResult.url) {
        await openInAppAuthUrl(checkoutResult.url);
        await loadBillingData(false);
        return;
      }

      const texts = getConfirmationTexts(checkoutResult.data);
      const amountText = formatPreviewTotal(checkoutResult.data.total, checkoutResult.data.currency);
      const approved = await confirmNative(
        texts.title,
        amountText ? `${texts.message}\n\nTotal: ${amountText}` : texts.message,
      );
      if (!approved) return;

      await billingAttach({
        product_id: productId,
        business_profile_id: businessProfileId,
        options: options.length > 0 ? options : undefined,
      });
      Alert.alert('Billing', 'Billing updated successfully.');
      await loadBillingData(false);
    } catch (error) {
      Alert.alert('Billing Error', extractApiErrorMessage(error, 'Billing action failed.'));
    } finally {
      setActingProductId(null);
    }
  };

  const handleOpenBillingPortal = async () => {
    if (!businessProfileId) return;
    try {
      setOpeningPortal(true);
      const result = await openBillingPortal({
        business_profile_id: businessProfileId,
      });
      if (!result?.url) {
        Alert.alert('Billing Error', 'Billing portal URL not returned by provider.');
        return;
      }
      await openInAppAuthUrl(result.url);
      await loadBillingData(false);
    } catch (error) {
      Alert.alert('Billing Error', extractApiErrorMessage(error, 'Failed to open billing portal.'));
    } finally {
      setOpeningPortal(false);
    }
  };

  const renderProductCard = (
    product: BillingProduct,
    opts?: {
      active?: boolean;
      showUsageModel?: boolean;
      footerText?: string | null;
      children?: React.ReactNode;
      disabled?: boolean;
      buttonLabel?: string;
    },
  ) => {
    const isBusy = actingProductId === product.id;
    const isActiveForCustomer = opts?.active ?? activeCustomerProductIds.has(product.id);
    const disabled = Boolean(opts?.disabled) || isBusy || isActiveForCustomer;
    const buttonLabel = opts?.buttonLabel || (isActiveForCustomer ? 'Current Plan' : getPricingButtonText(product));
    const usageModelText = opts?.showUsageModel ? 'Usage model: prepaid credits pack' : null;

    return (
      <View key={product.id} style={styles.billingPlanCard}>
        <View style={styles.billingPlanCardHeader}>
          <Text style={styles.billingPlanTitle}>{getDisplayProductName(product)}</Text>
          <View style={styles.billingBadge}>
            <Text style={styles.billingBadgeText}>{isActiveForCustomer ? 'Active' : formatScenarioLabel(product.scenario)}</Text>
          </View>
        </View>
        {usageModelText ? <Text style={styles.billingMetaText}>{usageModelText}</Text> : null}
        {opts?.footerText ? <Text style={styles.billingMetaText}>{opts.footerText}</Text> : null}
        {opts?.children}
        <TouchableOpacity
          style={[
            styles.billingActionBtn,
            disabled ? styles.billingActionBtnDisabled : styles.billingActionBtnPrimary,
          ]}
          disabled={disabled}
          onPress={() => void handleProductAction(product)}
        >
          <Text style={disabled ? styles.billingActionBtnTextDisabled : styles.billingActionBtnTextPrimary}>
            {isBusy ? 'Working…' : buttonLabel}
          </Text>
        </TouchableOpacity>
      </View>
    );
  };

  return (
    <View style={styles.billingPanelWrap}>
      <View style={styles.billingSummaryCard}>
        <View>
          <Text style={styles.billingSummaryTitle}>Business Billing</Text>
          <Text style={styles.billingSummarySub}>{profile.name}</Text>
        </View>
        <View style={styles.currentPlanPills}>
          {currentPlanProducts.length > 0 ? (
            currentPlanProducts.map((plan) => (
              <View key={`current-plan-${plan.id}`} style={styles.currentPlanPill}>
                <Text style={styles.currentPlanPillText}>Plan: {getDisplayProductName(plan)}</Text>
              </View>
            ))
          ) : (
            <View style={styles.currentPlanPill}>
              <Text style={styles.currentPlanPillText}>Plan: —</Text>
            </View>
          )}
        </View>
        <View style={styles.billingSummaryActions}>
          <TouchableOpacity
            style={[
              styles.billingSummaryPortalBtn,
              openingPortal && styles.billingSummaryPortalBtnDisabled,
            ]}
            onPress={() => void handleOpenBillingPortal()}
            disabled={openingPortal}
          >
            <Text
              style={[
                styles.billingSummaryPortalBtnText,
                openingPortal && styles.billingSummaryPortalBtnTextDisabled,
              ]}
            >
              {openingPortal ? 'Opening…' : 'Manage Payment Methods'}
            </Text>
          </TouchableOpacity>
          <Text style={styles.billingSummaryHintText}>
            Remove or update saved cards in secure billing portal. If a paid plan is active, downgrade/cancel first.
          </Text>
        </View>
      </View>

      <View style={styles.usageCard}>
        <Text style={styles.sectionTitle}>Usage &amp; Balances</Text>
        <View style={styles.usageGrid}>
          <View style={styles.usageTile}>
            <Text style={styles.usageTileLabel}>Credits Remaining</Text>
            <Text style={styles.usageTileValue}>{getFeatureBalance(customerSnapshot?.customer || null, 'credits')}</Text>
          </View>
          <View style={styles.usageTile}>
            <Text style={styles.usageTileLabel}>Tasks Per Agent Remaining</Text>
            <Text style={styles.usageTileValue}>
              {hasCashAddOn ? '∞' : getFeatureBalance(customerSnapshot?.customer || null, 'tasks_per_agent')}
            </Text>
          </View>
        </View>
        {activeAddOnProducts.length > 0 ? (
          <View style={styles.activeAddonRow}>
            <Text style={styles.usageTileLabel}>Active Add-on Impact</Text>
            <View style={styles.addonImpactPill}>
              <Text style={styles.addonImpactPillText}>Cash - Unlimited tasks per agent</Text>
            </View>
          </View>
        ) : null}
      </View>

      {loading ? (
        <View style={styles.billingLoadingCard}>
          <Text style={styles.billingLoadingText}>Loading billing plans…</Text>
        </View>
      ) : !hasProducts ? (
        <View style={styles.billingLoadingCard}>
          <Text style={styles.billingEmptyText}>
            No Stimulir plans returned. Ensure billing plans are configured for this environment.
          </Text>
        </View>
      ) : (
        <>
          <View style={styles.billingSectionCard}>
            <View style={styles.billingSectionHeader}>
              <Text style={styles.sectionTitle}>Subscription Plans</Text>
              <Text style={styles.billingSectionHint}>Choose one core plan for this business.</Text>
            </View>
            <View style={styles.billingPlanStack}>
              {freeProduct ? renderProductCard(freeProduct) : null}

              {selectedProProduct ? (
                renderProductCard(selectedProProduct, {
                  active:
                    activeCustomerProductIds.has(PRO_MONTHLY_PRODUCT_ID) ||
                    activeCustomerProductIds.has(PRO_ANNUAL_PRODUCT_ID),
                  children:
                    proMonthlyProduct && proAnnualProduct ? (
                      <View style={styles.billingCycleWrap}>
                        <Text style={styles.billingCycleLabel}>Billing Cycle</Text>
                        <View style={styles.billingCycleToggle}>
                          <TouchableOpacity
                            style={[
                              styles.billingCycleBtn,
                              proBillingCycle === 'monthly' && styles.billingCycleBtnActive,
                            ]}
                            onPress={() => setProBillingCycle('monthly')}
                          >
                            <Text
                              style={[
                                styles.billingCycleBtnText,
                                proBillingCycle === 'monthly' && styles.billingCycleBtnTextActive,
                              ]}
                            >
                              Monthly
                            </Text>
                          </TouchableOpacity>
                          <TouchableOpacity
                            style={[
                              styles.billingCycleBtn,
                              proBillingCycle === 'annual' && styles.billingCycleBtnActive,
                            ]}
                            onPress={() => setProBillingCycle('annual')}
                          >
                            <Text
                              style={[
                                styles.billingCycleBtnText,
                                proBillingCycle === 'annual' && styles.billingCycleBtnTextActive,
                              ]}
                            >
                              Annual
                            </Text>
                          </TouchableOpacity>
                        </View>
                        <Text style={styles.billingMetaText}>
                          {proBillingCycle === 'annual'
                            ? getRecurringPriceLabel(proAnnualProduct) || 'Annual cycle'
                            : getRecurringPriceLabel(proMonthlyProduct) || 'Monthly cycle'}
                        </Text>
                      </View>
                    ) : (
                      <Text style={styles.billingMetaText}>{getRecurringPriceLabel(selectedProProduct)}</Text>
                    ),
                })
              ) : null}

              {otherCoreProducts.map((product) => renderProductCard(product))}
            </View>
          </View>

          {creditPackProducts.length > 0 ? (
            <View style={styles.billingSectionCard}>
              <View style={styles.billingSectionHeader}>
                <Text style={styles.sectionTitle}>Credit Packs</Text>
                <Text style={styles.billingSectionHint}>One-off prepaid top-ups.</Text>
              </View>
              <View style={styles.billingPlanStack}>
                {creditPackProducts.map((product) => {
                  const packUnits = getPrepaidPackUnits(product);
                  const packPrice = getPrepaidPackPriceLabel(product);
                  const footerBits = [
                    packPrice ? `One-off price: ${packPrice}` : null,
                    packUnits ? `${packUnits.toLocaleString()} credits` : null,
                  ].filter(Boolean);
                  const footerText = footerBits.join('\n');
                  return renderProductCard(product, {
                    showUsageModel: true,
                    footerText: footerText || null,
                  });
                })}
              </View>
            </View>
          ) : null}
        </>
      )}
    </View>
  );
}

function BusinessProfileAdaptiveMemoryPanel({
  profile,
  lineage,
  loading,
}: {
  profile: BusinessProfile;
  lineage: BusinessAdaptiveExecutionLineage | null;
  loading: boolean;
}) {
  const [nodeQuery, setNodeQuery] = useState('');
  const [eventQuery, setEventQuery] = useState('');
  const [eventFilter, setEventFilter] = useState<AdaptiveEventFilter>('all');
  const [layoutMode, setLayoutMode] = useState<AdaptiveLayoutMode>('columns');
  const [zoomLevel, setZoomLevel] = useState(1);

  const allNodes = lineage?.nodes || [];
  const allEdges = lineage?.edges || [];
  const allEvents = lineage?.events || [];
  const nodeMap = useMemo(() => new Map(allNodes.map((node) => [node.id, node])), [allNodes]);

  const filteredNodes = useMemo(() => {
    const visible = allNodes.filter((node) => matchesAdaptiveNodeQuery(node, nodeQuery));
    return visible.length > 0 ? visible : allNodes;
  }, [allNodes, nodeQuery]);

  const graph = useMemo(() => {
    const visibleNodeIds = new Set(filteredNodes.map((node) => node.id));
    const visibleEdges = allEdges.filter((edge) => visibleNodeIds.has(edge.source) && visibleNodeIds.has(edge.target));
    const grouped = ADAPTIVE_COLUMN_ORDER.map((column) => {
      const nodes = filteredNodes
        .filter((node) => node.column === column)
        .sort((left, right) => {
          if (layoutMode === 'grouped') {
            const order = ['failed', 'running', 'queued', 'succeeded', 'neutral'];
            const delta =
              order.indexOf(adaptiveStatusBucket(left.status)) -
              order.indexOf(adaptiveStatusBucket(right.status));
            if (delta !== 0) return delta;
          }
          return sortAdaptiveByRecency(left, right);
        });
      return { column, nodes };
    });

    const nodeWidth = Math.round(190 * zoomLevel);
    const nodeHeight = Math.round(88 * zoomLevel);
    const columnGap = Math.round(34 * zoomLevel);
    const rowGap = Math.round(16 * zoomLevel);
    const padding = Math.round(24 * zoomLevel);
    const headerHeight = Math.round(36 * zoomLevel);
    const maxRows = Math.max(...grouped.map((group) => group.nodes.length), 1);
    const graphWidth = padding * 2 + ADAPTIVE_COLUMN_ORDER.length * nodeWidth + (ADAPTIVE_COLUMN_ORDER.length - 1) * columnGap;
    const graphHeight = headerHeight + padding * 2 + maxRows * nodeHeight + Math.max(0, maxRows - 1) * rowGap;

    const positions = new Map<string, AdaptiveExecutionLineageNode & { x: number; y: number }>();
    const positioned: Array<AdaptiveExecutionLineageNode & { x: number; y: number }> = [];
    grouped.forEach((group, columnIndex) => {
      group.nodes.forEach((node, rowIndex) => {
        const positionedNode = {
          ...node,
          x: padding + columnIndex * (nodeWidth + columnGap),
          y: headerHeight + padding + rowIndex * (nodeHeight + rowGap),
        };
        positions.set(node.id, positionedNode);
        positioned.push(positionedNode);
      });
    });

    return {
      visibleEdges,
      grouped,
      positioned,
      positions,
      nodeWidth,
      nodeHeight,
      graphWidth,
      graphHeight,
      headerHeight,
      padding,
    };
  }, [allEdges, filteredNodes, layoutMode, zoomLevel]);

  const filteredEvents = useMemo(() => {
    return allEvents
      .filter((event) => eventFilter === 'all' || adaptiveStatusBucket(event.status) === eventFilter)
      .filter((event) => matchesAdaptiveEventQuery(event, eventQuery, nodeMap))
      .sort(sortAdaptiveByRecency);
  }, [allEvents, eventFilter, eventQuery, nodeMap]);

  const activeJobCount = useMemo(
    () =>
      allNodes.filter(
        (node) =>
          String(node.kind || '').toLowerCase().includes('generation') &&
          ['running', 'queued'].includes(adaptiveStatusBucket(node.status))
      ).length,
    [allNodes]
  );
  const failureCount = useMemo(
    () => allEvents.filter((event) => adaptiveStatusBucket(event.status) === 'failed').length,
    [allEvents]
  );
  const eventStatusCounts = useMemo(
    () => ({
      all: allEvents.length,
      failed: allEvents.filter((event) => adaptiveStatusBucket(event.status) === 'failed').length,
      running: allEvents.filter((event) => adaptiveStatusBucket(event.status) === 'running').length,
      queued: allEvents.filter((event) => adaptiveStatusBucket(event.status) === 'queued').length,
      succeeded: allEvents.filter((event) => adaptiveStatusBucket(event.status) === 'succeeded').length,
    }),
    [allEvents]
  );

  if (loading) {
    return (
      <View style={styles.adaptiveLoadingCard}>
        <Text style={styles.billingLoadingText}>Loading adaptive memory…</Text>
      </View>
    );
  }

  if (!lineage) {
    return (
      <View style={styles.adaptiveLoadingCard}>
        <Text style={styles.billingLoadingText}>No adaptive memory available yet.</Text>
        <Text style={styles.billingSummaryHintText}>{profile.name}</Text>
      </View>
    );
  }

  const summaryMetrics = [
    {
      label: 'Adaptations',
      value: lineage.summary.active_patterns,
      hint: `${lineage.summary.internalization_packs} packs`,
      icon: 'zap' as const,
    },
    {
      label: 'Nodes',
      value: allNodes.length,
      hint: `${failureCount} failing`,
      icon: 'layers' as const,
    },
    {
      label: 'Adapters',
      value: lineage.summary.active_manifests,
      hint: `${lineage.summary.internalization_packs} compiled`,
      icon: 'eye' as const,
    },
    {
      label: 'Policies',
      value: lineage.summary.active_policies,
      hint: `${lineage.summary.runtime_activations} active routes`,
      icon: 'link' as const,
    },
    {
      label: 'Active Jobs',
      value: activeJobCount,
      hint: 'queued + running',
      icon: 'grid' as const,
    },
    {
      label: 'Failures (24h)',
      value: failureCount,
      hint: 'generation + runtime',
      icon: 'trending-down' as const,
    },
  ];
  const zoomPercentage = Math.round(zoomLevel * 100);

  return (
    <View style={styles.adaptiveMemoryWrap}>
      <View style={styles.adaptiveMetricsCard}>
        {summaryMetrics.map((metric, index) => (
          <View
            key={metric.label}
            style={[
              styles.adaptiveMetricRow,
              index === summaryMetrics.length - 1 && styles.adaptiveMetricRowLast,
            ]}
          >
            <View style={styles.adaptiveMetricLabelRow}>
              <Icon name={metric.icon} size={13} color={colors.mutedForeground} strokeWidth={1.75} />
              <Text style={styles.adaptiveMetricLabel}>{metric.label}</Text>
            </View>
            <Text style={styles.adaptiveMetricValue}>{metric.value}</Text>
            <Text style={styles.adaptiveMetricHint}>{metric.hint}</Text>
          </View>
        ))}
      </View>

      <View style={styles.adaptiveTopologyCard}>
        <View style={styles.adaptiveTopologyHeader}>
          <View style={styles.adaptiveTopologyTitleRow}>
            <Text style={styles.adaptiveSectionTitle}>Topology</Text>
            <Text style={styles.adaptiveTopologyMeta}>{filteredNodes.length} nodes</Text>
            <Text style={styles.adaptiveTopologyMeta}>{graph.visibleEdges.length} edges</Text>
          </View>

          <View style={styles.adaptiveSearchWrap}>
            <Icon name="search" size={13} color={colors.mutedForeground} />
            <TextInput
              value={nodeQuery}
              onChangeText={setNodeQuery}
              placeholder="Filter nodes or metadata"
              placeholderTextColor={colors.mutedForeground}
              style={styles.adaptiveSearchInput}
            />
          </View>

          <View style={styles.adaptiveControlWrap}>
            <View style={styles.adaptiveModeGroup}>
              {([
                { key: 'columns' as const, label: 'Columns' },
                { key: 'flow' as const, label: 'Flow', disabled: true },
                { key: 'grouped' as const, label: 'Grouped' },
              ]).map((button) => {
                const active = button.key === layoutMode;
                return (
                  <TouchableOpacity
                    key={button.key}
                    style={[
                      styles.adaptiveModeButton,
                      active && styles.adaptiveModeButtonActive,
                      button.disabled && styles.adaptiveModeButtonDisabled,
                    ]}
                    disabled={button.disabled}
                    onPress={() => {
                      if (button.key === 'columns' || button.key === 'grouped') setLayoutMode(button.key);
                    }}
                  >
                    <Text
                      style={[
                        styles.adaptiveModeButtonText,
                        active && styles.adaptiveModeButtonTextActive,
                      ]}
                    >
                      {button.label}
                    </Text>
                  </TouchableOpacity>
                );
              })}
            </View>

            <View style={styles.adaptiveControlChip}>
              <Text style={styles.adaptiveControlChipMuted}>Color</Text>
              <Text style={styles.adaptiveControlChipText}>By Category</Text>
            </View>

            <View style={styles.adaptiveZoomGroup}>
              <TouchableOpacity
                style={styles.adaptiveZoomButton}
                onPress={() => setZoomLevel((current) => Math.max(0.7, Number((current - 0.1).toFixed(2))))}
                accessibilityLabel="Zoom out"
              >
                <Icon name="minus" size={13} color={colors.mutedForeground} />
              </TouchableOpacity>
              <TouchableOpacity
                style={styles.adaptiveZoomCenter}
                onPress={() => setZoomLevel(1)}
                accessibilityLabel="Reset zoom"
              >
                <Text style={styles.adaptiveZoomText}>{zoomPercentage}%</Text>
              </TouchableOpacity>
              <TouchableOpacity
                style={styles.adaptiveZoomButton}
                onPress={() => setZoomLevel((current) => Math.min(1.5, Number((current + 0.1).toFixed(2))))}
                accessibilityLabel="Zoom in"
              >
                <Icon name="plus" size={13} color={colors.mutedForeground} />
              </TouchableOpacity>
            </View>
          </View>
        </View>

        <View style={styles.adaptiveGraphViewport}>
          <ScrollView horizontal showsHorizontalScrollIndicator={false}>
            <ScrollView
              nestedScrollEnabled
              showsVerticalScrollIndicator={false}
              style={{ width: graph.graphWidth }}
              contentContainerStyle={{
                width: graph.graphWidth,
                height: Math.max(graph.graphHeight, 430),
              }}
            >
              <View
                style={[
                  styles.adaptiveGraphContent,
                  { width: graph.graphWidth, height: Math.max(graph.graphHeight, 430) },
                ]}
              >
                <View style={[styles.adaptiveGraphColumnHeaderRow, { height: graph.headerHeight }]}>
                  {graph.grouped.map((group, index) => (
                    <View
                      key={group.column}
                      style={[
                        styles.adaptiveGraphColumnHeader,
                        {
                          left: graph.padding + index * (graph.nodeWidth + Math.round(34 * zoomLevel)),
                          width: graph.nodeWidth,
                        },
                      ]}
                    >
                      <Text style={styles.adaptiveGraphColumnLabel}>{ADAPTIVE_COLUMN_LABELS[group.column]}</Text>
                      <Text style={styles.adaptiveGraphColumnCount}>{group.nodes.length}</Text>
                    </View>
                  ))}
                </View>

                <Svg
                  width={graph.graphWidth}
                  height={Math.max(graph.graphHeight, 430)}
                  style={styles.adaptiveGraphEdges}
                >
                  {graph.visibleEdges.map((edge) => {
                    const source = graph.positions.get(edge.source);
                    const target = graph.positions.get(edge.target);
                    if (!source || !target) return null;
                    const startX = source.x + graph.nodeWidth - 8;
                    const startY = source.y + graph.nodeHeight / 2;
                    const endX = target.x + 8;
                    const endY = target.y + graph.nodeHeight / 2;
                    const controlOffset = Math.max(34, Math.abs(endX - startX) * 0.42);
                    const path = `M ${startX} ${startY} C ${startX + controlOffset} ${startY}, ${endX - controlOffset} ${endY}, ${endX} ${endY}`;
                    return (
                      <Path
                        key={`${edge.source}-${edge.target}-${edge.label || ''}`}
                        d={path}
                        stroke={colors.border}
                        strokeWidth={1.2}
                        fill="none"
                      />
                    );
                  })}
                </Svg>

                {graph.positioned.map((node) => {
                  const bucket = adaptiveStatusBucket(node.status);
                  const subtitle = adaptiveNodeSubtitle(node);
                  return (
                    <View
                      key={node.id}
                      style={[
                        styles.adaptiveGraphNode,
                        {
                          left: node.x,
                          top: node.y,
                          width: graph.nodeWidth,
                          minHeight: graph.nodeHeight,
                          borderColor: adaptiveStatusSoftColor(node.status),
                        },
                      ]}
                    >
                      <View style={styles.adaptiveGraphNodeTopRow}>
                        <View style={[styles.adaptiveGraphNodeDot, { backgroundColor: adaptiveNodeAccentColor(node.kind) }]} />
                        <View style={styles.adaptiveGraphNodeTextWrap}>
                          <Text style={styles.adaptiveGraphNodeKind} numberOfLines={1}>
                            {adaptiveKindLabel(node.kind)}
                          </Text>
                          {subtitle ? (
                            <Text style={styles.adaptiveGraphNodeSubtitle} numberOfLines={1}>
                              {adaptiveShortText(subtitle, 28)}
                            </Text>
                          ) : null}
                        </View>
                        <View style={[styles.adaptiveGraphStatusBadge, { backgroundColor: adaptiveStatusSoftColor(node.status) }]}>
                          <Text style={[styles.adaptiveGraphStatusText, { color: adaptiveStatusColor(node.status) }]}>
                            {bucket === 'neutral' ? String(node.status || 'recorded') : bucket}
                          </Text>
                        </View>
                      </View>
                      <Text style={styles.adaptiveGraphNodeLabel} numberOfLines={2}>
                        {adaptiveShortText(adaptiveNodeLabel(node), 50)}
                      </Text>
                      <Text style={styles.adaptiveGraphNodeTime} numberOfLines={1}>
                        {formatAdaptiveTimestamp(node.timestamp)}
                      </Text>
                    </View>
                  );
                })}
              </View>
            </ScrollView>
          </ScrollView>

          <View pointerEvents="none" style={styles.adaptiveGraphLegend}>
            <Text style={styles.adaptiveLegendText}>Legend:</Text>
            {[
              ['Adaptation', colors.primary],
              ['Adapter Pack', '#0ea5e9'],
              ['Adapter', '#f97316'],
              ['Policy', '#f59e0b'],
              ['Runtime', '#10b981'],
            ].map(([label, color]) => (
              <View key={label} style={styles.adaptiveLegendItem}>
                <View style={[styles.adaptiveLegendDot, { backgroundColor: color }]} />
                <Text style={styles.adaptiveLegendText}>{String(label).toLowerCase()}</Text>
              </View>
            ))}
          </View>
        </View>
      </View>

      <View style={styles.adaptiveEventsCard}>
        <View style={styles.adaptiveEventsHeader}>
          <Text style={styles.adaptiveSectionTitle}>Recent Adaptive Events</Text>
          <Text style={styles.adaptiveTopologyMeta}>
            {allEvents.length} shown · {failureCount} failing
          </Text>
        </View>
        <View style={styles.adaptiveSearchWrap}>
          <Icon name="search" size={13} color={colors.mutedForeground} />
          <TextInput
            value={eventQuery}
            onChangeText={setEventQuery}
            placeholder="Filter by label or node"
            placeholderTextColor={colors.mutedForeground}
            style={styles.adaptiveSearchInput}
          />
        </View>
        <ScrollView horizontal showsHorizontalScrollIndicator={false}>
          <View style={styles.adaptiveEventFilterRow}>
            {ADAPTIVE_EVENT_FILTERS.map((filter) => {
              const active = eventFilter === filter.key;
              const count = eventStatusCounts[filter.key];
              return (
                <TouchableOpacity
                  key={filter.key}
                  style={[styles.adaptiveFilterPill, active && styles.adaptiveFilterPillActive]}
                  onPress={() => setEventFilter(filter.key)}
                >
                  <Text style={[styles.adaptiveFilterText, active && styles.adaptiveFilterTextActive]}>
                    {filter.label}
                    {filter.key === 'all' ? '' : ` ${count}`}
                  </Text>
                </TouchableOpacity>
              );
            })}
          </View>
        </ScrollView>

        <View style={styles.adaptiveEventTableHeader}>
          <Text style={styles.adaptiveEventTableHeaderText}>Event · Node</Text>
        </View>
        <View style={styles.adaptiveEventList}>
          {filteredEvents.length > 0 ? (
            filteredEvents.slice(0, 8).map((event) => {
              const relatedNode = event.related_node_id ? nodeMap.get(event.related_node_id) : null;
              return (
                <View key={event.id} style={styles.adaptiveEventRow}>
                  <View style={[styles.adaptiveEventDot, { backgroundColor: adaptiveStatusColor(event.status) }]} />
                  <View style={styles.adaptiveEventTextWrap}>
                    <Text style={styles.adaptiveEventTitle} numberOfLines={1}>
                      {adaptiveShortText(event.title || event.kind, 54)}
                    </Text>
                    <Text style={styles.adaptiveEventDetail} numberOfLines={1}>
                      {event.detail || relatedNode?.label || adaptiveKindLabel(event.kind)}
                    </Text>
                  </View>
                  <Text style={styles.adaptiveEventTime} numberOfLines={1}>
                    {formatAdaptiveTimestamp(event.timestamp)}
                  </Text>
                </View>
              );
            })
          ) : (
            <Text style={styles.overviewEmptyText}>No matching adaptive events.</Text>
          )}
        </View>
      </View>
    </View>
  );
}

function BusinessProfileOverviewPanel({
  profile,
  adaptiveMemoryVisible,
  adaptiveMemoryPreview,
  adaptiveLineage,
  adaptiveLineageLoading,
  availableWorkspaces,
  defaultWorkspace,
  onEditProfile,
}: {
  profile: BusinessProfile;
  adaptiveMemoryVisible: boolean;
  adaptiveMemoryPreview: boolean;
  adaptiveLineage: BusinessAdaptiveExecutionLineage | null;
  adaptiveLineageLoading: boolean;
  availableWorkspaces: OpsWorkspace[];
  defaultWorkspace: OpsWorkspace;
  onEditProfile: () => void;
}) {
  const profileId = String(profile.id || '').trim();
  const [statsLoading, setStatsLoading] = useState(true);
  const [stats, setStats] = useState<BusinessProfileStats | null>(null);
  const [contextLoading, setContextLoading] = useState(true);
  const [contextRequests, setContextRequests] = useState<PendingBrowserContextRequest[]>([]);

  const loadOverviewData = async () => {
    if (!profileId) {
      setStats(null);
      setContextRequests([]);
      setStatsLoading(false);
      setContextLoading(false);
      return;
    }

    setStatsLoading(true);
    setContextLoading(true);

    const [statsResult, contextResult] = await Promise.allSettled([
      fetchBusinessProfileStats(profileId),
      fetchPendingBrowserContextRequests({ businessProfileId: profileId }),
    ]);

    if (statsResult.status === 'fulfilled') {
      setStats(statsResult.value);
    } else {
      setStats(null);
    }
    setStatsLoading(false);

    if (contextResult.status === 'fulfilled') {
      setContextRequests(contextResult.value);
    } else {
      setContextRequests([]);
    }
    setContextLoading(false);
  };

  useEffect(() => {
    void loadOverviewData();
  }, [profileId]);

  const totalTasks = stats?.total_tasks ?? Number(profile.task_count || 0);
  const approvedTasks = stats?.approved_tasks ?? Number(profile.approved_count || 0);
  const rejectedTasks = stats?.rejected_tasks ?? Number(profile.rejected_count || 0);
  const pendingTasks = stats?.pending_tasks ?? Math.max(totalTasks - approvedTasks - rejectedTasks, 0);
  const needsContextTasks = stats?.needs_context_tasks ?? 0;
  const avgConfidence = stats ? `${Number(stats.avg_confidence || 0).toFixed(2)}%` : '—';
  const verificationRate = stats ? `${Math.round(Number(stats.verification_rate || 0) * 100)}%` : '—';
  const activeIntegrations = getActiveProfileIntegrations(profile);
  const activeSummary = activeIntegrations.map(getProfileIntegrationDisplayName).join(' · ');
  const profileLocation = String(profile.metadata?.location || '').trim();
  const profileSize = String(profile.metadata?.size || '').trim();
  const companyRecord = resolveCompanyRecord(profile);
  const workspaceLabels =
    availableWorkspaces.length > 0
      ? availableWorkspaces.map(formatOpsDomainLabel)
      : [formatOpsDomainLabel(defaultWorkspace)];
  const integrationLabels = activeIntegrations.map(getProfileIntegrationDisplayName);
  const activeAdapterCount = adaptiveLineage?.summary?.active_manifests ?? 0;
  const activePolicyCount = adaptiveLineage?.summary?.active_policies ?? 0;
  const browserContextValue = contextLoading
    ? 'Loading'
    : contextRequests.length > 0
      ? `${contextRequests.length} pending`
      : 'Clear';
  const browserContextDetail = contextRequests.some((request) => request.needs_reauth)
    ? 'reauth required'
    : contextRequests.length > 0
      ? 'awaiting browser context'
      : undefined;

  const safeTotal = Math.max(totalTasks, 0);
  const segments =
    safeTotal > 0
      ? [
          { key: 'pending', value: pendingTasks, color: '#eab308' },
          { key: 'approved', value: approvedTasks, color: '#22c55e' },
          { key: 'rejected', value: rejectedTasks, color: '#ef4444' },
          { key: 'needs_context', value: needsContextTasks, color: '#3b82f6' },
        ].map((segment) => ({
          ...segment,
          flex: Math.max(segment.value, 0.0001),
        }))
      : [];

  const handleRefreshContext = async () => {
    if (!profileId) return;
    setContextLoading(true);
    try {
      const rows = await fetchPendingBrowserContextRequests({ businessProfileId: profileId });
      setContextRequests(rows);
    } catch {
      setContextRequests([]);
      Alert.alert('Browser Context', 'Failed to refresh browser context.');
    } finally {
      setContextLoading(false);
    }
  };

  if (statsLoading) {
    return (
      <View style={styles.overviewCard}>
        <Text style={styles.billingLoadingText}>Loading profile overview…</Text>
      </View>
    );
  }

  return (
    <View style={styles.overviewWrap}>
      <View style={styles.overviewStatsGrid}>
        <OverviewStatTile
          label="Total Tasks"
          value={String(totalTasks)}
          icon="clipboard"
          tintBg="#dbeafe"
          tintColor="#2563eb"
        />
        <OverviewStatTile
          label="Approved"
          value={String(approvedTasks)}
          icon="trending-up"
          tintBg="#dcfce7"
          tintColor="#16a34a"
        />
        <OverviewStatTile
          label="Avg Confidence"
          value={avgConfidence}
          icon="clock"
          tintBg="#f3e8ff"
          tintColor="#9333ea"
        />
        <OverviewStatTile
          label="Verification Rate"
          value={verificationRate}
          icon="zap"
          tintBg="#ffedd5"
          tintColor="#ea580c"
        />
      </View>

      <ProfileOverviewPanel title="Operating Context" icon="clipboard">
        <ProfileOverviewRow
          icon="building-2"
          label="Industry"
          value={profile.industry || 'Not set'}
          tone={profile.industry ? 'default' : 'muted'}
        />
        <ProfileOverviewRow
          icon="globe"
          label="Location"
          value={profileLocation || 'Not set'}
          tone={profileLocation ? 'default' : 'muted'}
        />
        <ProfileOverviewRow
          icon="layers"
          label="Team Size"
          value={profileSize || 'Not set'}
          tone={profileSize ? 'default' : 'muted'}
        />
        <ProfileOverviewRow
          icon="file-text"
          label="Company Record"
          value={companyRecord.value}
          meta={companyRecord.meta}
          detail={companyRecord.detail}
          tone={companyRecord.tone}
        />
        <ProfileOverviewRow
          icon="clock"
          label="Profile Updated"
          value={formatProfileDate(profile.updated_at)}
        />
      </ProfileOverviewPanel>

      <ProfileOverviewPanel title="Stimulir Setup" icon="layers">
        <ProfileOverviewRow
          icon="grid"
          label="Enabled Workspaces"
          value={workspaceLabels.join(', ')}
          meta={`${workspaceLabels.length} workspace${workspaceLabels.length === 1 ? '' : 's'}`}
        />
        <ProfileOverviewRow
          icon="link"
          label="Connected Apps"
          value={
            activeIntegrations.length === 1
              ? '1 integration'
              : `${activeIntegrations.length} integrations`
          }
          meta={integrationLabels.length > 0 ? integrationLabels.join(', ') : undefined}
          detail={activeSummary || undefined}
          tone={activeIntegrations.length > 0 ? 'default' : 'muted'}
          onPress={onEditProfile}
        />
        <ProfileOverviewRow
          icon="eye"
          label="Browser Context"
          value={browserContextValue}
          detail={browserContextDetail}
          tone={contextRequests.length > 0 ? 'default' : 'muted'}
          onPress={() => void handleRefreshContext()}
        />
        <ProfileOverviewRow
          icon="settings"
          label="Govern Mode"
          value={isGovernModeEnabled(profile) ? 'On' : 'Off'}
          detail={isGovernModeEnabled(profile) ? 'manual route controls enabled' : undefined}
          tone={isGovernModeEnabled(profile) ? 'default' : 'muted'}
        />
        {adaptiveMemoryVisible ? (
          <ProfileOverviewRow
            icon="zap"
            label="Adaptive Memory"
            value={
              adaptiveLineageLoading
                ? 'Loading'
                : `${activeAdapterCount} active adapter${activeAdapterCount === 1 ? '' : 's'}`
            }
            metaPreview={adaptiveMemoryPreview}
            detail={`${activePolicyCount} polic${activePolicyCount === 1 ? 'y' : 'ies'}`}
            tone={activeAdapterCount > 0 ? 'default' : 'muted'}
          />
        ) : null}
      </ProfileOverviewPanel>

      <View style={styles.overviewSectionCard}>
        <Text style={styles.overviewSectionTitle}>Task Distribution</Text>
        <View style={styles.distributionBar}>
          {segments.length > 0 ? (
            segments.map((segment, index) => (
              <View
                key={segment.key}
                style={[
                  styles.distributionSegment,
                  { flex: segment.flex, backgroundColor: segment.color },
                  index === 0 && styles.distributionSegmentLeft,
                  index === segments.length - 1 && styles.distributionSegmentRight,
                ]}
              />
            ))
          ) : (
            <View style={styles.distributionEmpty} />
          )}
        </View>
        <View style={styles.distributionLegend}>
          <View style={styles.legendItem}>
            <View style={[styles.legendDot, { backgroundColor: '#eab308' }]} />
            <Text style={styles.legendText}>Pending</Text>
          </View>
          <View style={styles.legendItem}>
            <View style={[styles.legendDot, { backgroundColor: '#22c55e' }]} />
            <Text style={styles.legendText}>Approved</Text>
          </View>
          <View style={styles.legendItem}>
            <View style={[styles.legendDot, { backgroundColor: '#ef4444' }]} />
            <Text style={styles.legendText}>Rejected</Text>
          </View>
          <View style={styles.legendItem}>
            <View style={[styles.legendDot, { backgroundColor: '#3b82f6' }]} />
            <Text style={styles.legendText}>Needs Context</Text>
          </View>
        </View>
      </View>
    </View>
  );
}

function OverviewStatTile({
  label,
  value,
  icon,
  tintBg,
  tintColor,
}: {
  label: string;
  value: string;
  icon: 'clipboard' | 'trending-up' | 'clock' | 'zap';
  tintBg: string;
  tintColor: string;
}) {
  return (
    <View style={styles.overviewStatTile}>
      <View style={[styles.overviewStatIconWrap, { backgroundColor: tintBg }]}>
        <Icon name={icon} size={16} color={tintColor} />
      </View>
      <Text style={styles.overviewStatValue}>{value}</Text>
      <Text style={styles.overviewStatLabel}>{label}</Text>
    </View>
  );
}

function ProfileOverviewPanel({
  title,
  icon,
  children,
}: {
  title: string;
  icon: MobileIconName;
  children: React.ReactNode;
}) {
  return (
    <View style={styles.overviewSectionCard}>
      <View style={styles.profileOverviewPanelHeader}>
        <View style={styles.profileOverviewPanelIcon}>
          <Icon name={icon} size={14} color={colors.primary} strokeWidth={1.75} />
        </View>
        <Text style={styles.overviewSectionTitle}>{title}</Text>
      </View>
      <View style={styles.profileOverviewRows}>{children}</View>
    </View>
  );
}

function ProfileOverviewRow({
  icon,
  label,
  value,
  meta,
  metaPreview,
  detail,
  tone = 'default',
  onPress,
}: {
  icon: MobileIconName;
  label: string;
  value: string;
  meta?: string;
  metaPreview?: boolean;
  detail?: string;
  tone?: ProfileOverviewTone;
  onPress?: () => void;
}) {
  const rowContent = (
    <>
      <View style={styles.profileOverviewRowIcon}>
        <Icon name={icon} size={13} color={colors.mutedForeground} strokeWidth={1.8} />
      </View>
      <View style={styles.profileOverviewRowText}>
        <View style={styles.profileOverviewRowLabelLine}>
          <Text style={styles.profileOverviewRowLabel} numberOfLines={1}>
            {label}
          </Text>
          {metaPreview ? (
            <PreviewIndicator style={styles.profileOverviewRowMetaIcon} />
          ) : meta ? (
            <Text style={styles.profileOverviewRowMeta} numberOfLines={1}>
              {meta}
            </Text>
          ) : null}
        </View>
        <Text
          style={[
            styles.profileOverviewRowValue,
            tone === 'muted' && styles.profileOverviewRowValueMuted,
          ]}
          numberOfLines={1}
        >
          {value}
        </Text>
        {detail ? (
          <Text style={styles.profileOverviewRowDetail} numberOfLines={1}>
            {detail}
          </Text>
        ) : null}
      </View>
      {onPress ? <Icon name="chevron-right" size={13} color={colors.mutedForeground} /> : null}
    </>
  );

  if (onPress) {
    return (
      <TouchableOpacity
        style={[styles.profileOverviewRow, tone === 'muted' && styles.profileOverviewRowMuted]}
        activeOpacity={0.88}
        onPress={onPress}
      >
        {rowContent}
      </TouchableOpacity>
    );
  }

  return (
    <View style={[styles.profileOverviewRow, tone === 'muted' && styles.profileOverviewRowMuted]}>
      {rowContent}
    </View>
  );
}

function WorkflowToggleRow({
  title,
  description,
  value,
  onToggle,
  disabled = false,
}: {
  title: string;
  description: string;
  value: boolean;
  onToggle: () => void;
  disabled?: boolean;
}) {
  return (
    <View style={styles.aiAccessRow}>
      <View style={styles.workflowToggleTextWrap}>
        <Text style={styles.workflowToggleTitle}>{title}</Text>
        <Text style={styles.workflowToggleDescription}>{description}</Text>
      </View>
      <TouchableOpacity
        style={[
          styles.aiAccessToggle,
          value && styles.aiAccessToggleActive,
          disabled && styles.aiAccessToggleDisabled,
        ]}
        disabled={disabled}
        onPress={onToggle}
        accessibilityRole="switch"
        accessibilityState={{ checked: value, disabled }}
        accessibilityLabel={title}
      >
        <View
          style={[
            styles.aiAccessToggleThumb,
            value && styles.aiAccessToggleThumbActive,
          ]}
        />
      </TouchableOpacity>
    </View>
  );
}

function BusinessProfileEditorModal({
  visible,
  mode,
  profile,
  onClose,
  onSaved,
}: {
  visible: boolean;
  mode: EditorMode;
  profile: BusinessProfile | null;
  onClose: () => void;
  onSaved: (profile: BusinessProfile) => Promise<void>;
}) {
  const isCreating = mode === 'create';
  const { isOverlord, user } = useAuth();
  const { monthScope } = useMonthScope();
  const currentMonthKey = monthScopeKey(monthScope);
  const tabs = isCreating ? CREATE_TABS : EDIT_TABS;

  const [activeTab, setActiveTab] = useState<EditorTab>('general');
  const [name, setName] = useState('');
  const [industry, setIndustry] = useState('');
  const [companySize, setCompanySize] = useState('');
  const [location, setLocation] = useState('');
  const [saving, setSaving] = useState(false);
  const [optionPicker, setOptionPicker] = useState<'industry' | 'size' | null>(null);
  const [members, setMembers] = useState<BusinessProfileMember[]>([]);
  const [currentMemberRole, setCurrentMemberRole] = useState<string | null>(null);
  const [loadingMembers, setLoadingMembers] = useState(false);
  const [inviteEmail, setInviteEmail] = useState('');
  const [inviteRole, setInviteRole] = useState<'owner' | 'accountant' | 'staff' | 'viewer'>('staff');
  const [approvalThreshold, setApprovalThreshold] = useState('1000');
  const [requiresApproval, setRequiresApproval] = useState(true);
  const [requiresMfa, setRequiresMfa] = useState(false);
  const [governModeEnabled, setGovernModeEnabled] = useState(false);
  const [loadingAuditSettings, setLoadingAuditSettings] = useState(false);
  const [auditSettings, setAuditSettings] = useState<BusinessAuditSettings>({
    finance_mode: 'timeline',
    growth_mode: 'timeline',
  });
  const [auditSettingsDirty, setAuditSettingsDirty] = useState(false);
  const [loadingAiWorkspaceAccess, setLoadingAiWorkspaceAccess] = useState(false);
  const [aiWorkspaceAccess, setAiWorkspaceAccess] = useState<BusinessAiAccess | null>(null);
  const [togglingAiWorkspace, setTogglingAiWorkspace] = useState<string | null>(null);
  const [togglingAiFeature, setTogglingAiFeature] = useState<string | null>(null);
  const [integrationProviders, setIntegrationProviders] = useState<IntegrationProvider[]>([]);
  const [platformProviderToggles, setPlatformProviderToggles] = useState<Record<string, PlatformProviderToggleState>>({});
  const [accountingIntegrations, setAccountingIntegrations] = useState<IntegrationConnection[]>([]);
  const [ledgerOverview, setLedgerOverview] = useState<LedgerOverview | null>(null);
  const [loadingLedgerOverview, setLoadingLedgerOverview] = useState(false);
  const [togglingLedgerConnection, setTogglingLedgerConnection] = useState(false);
  const [ledgerExpanded, setLedgerExpanded] = useState(false);
  const [activeLedgerSection, setActiveLedgerSection] = useState<LedgerDrilldownKey | null>(null);
  const [loadingLedgerSection, setLoadingLedgerSection] = useState(false);
  const [ledgerSectionData, setLedgerSectionData] = useState<Partial<LedgerDrilldownItemsMap>>({});
  const [importingLiquiditySources, setImportingLiquiditySources] = useState(false);
  const [savingLiquiditySourceId, setSavingLiquiditySourceId] = useState<string | null>(null);
  const [mappingLiquiditySource, setMappingLiquiditySource] = useState<LedgerLiquiditySourceRecord | null>(null);
  const [businessOpsIntegrations, setBusinessOpsIntegrations] = useState<FinanceOAuthConnection[]>([]);
  const [loadingIntegrations, setLoadingIntegrations] = useState(false);
  const [syncingIntegration, setSyncingIntegration] = useState(false);
  const [updatingSyncIntegrationId, setUpdatingSyncIntegrationId] = useState<string | null>(null);
  const [connectingIntegration, setConnectingIntegration] = useState(false);
  const [connectingBusinessOpsProvider, setConnectingBusinessOpsProvider] = useState<BusinessOpsProvider | null>(null);
  const [connectingMailProvider, setConnectingMailProvider] = useState<MailProvider | null>(null);
  const [mailStatuses, setMailStatuses] = useState<Record<MailProvider, MailOAuthStatus>>({
    gmail: { status: 'not_connected', connected_email: null, owner_user_id: null, owner_email: null, ownership_scope: 'user' },
    outlook: { status: 'not_connected', connected_email: null, owner_user_id: null, owner_email: null, ownership_scope: 'user' },
  });
  const [communicationSessions, setCommunicationSessions] = useState<AgentPingSession[]>([]);
  const [communicationInbox, setCommunicationInbox] = useState<CommunicationInboxState | null>(null);
  const [communicationMessages, setCommunicationMessages] = useState<AgentPingMessage[]>([]);
  const [communicationDraft, setCommunicationDraft] = useState('');
  const [loadingCommunicationMessages, setLoadingCommunicationMessages] = useState(false);
  const [sendingCommunication, setSendingCommunication] = useState(false);
  const [syncingLinear, setSyncingLinear] = useState(false);
  const [loadingMcpIntegrations, setLoadingMcpIntegrations] = useState(false);
  const [mcpIntegrations, setMcpIntegrations] = useState<Record<McpProvider, EngineeringIntegrationConfig>>({
    github_mcp: {
      provider: 'github_mcp',
      enabled: false,
      auth_type: 'token',
      has_token: false,
      config: {},
      last_error: null,
      last_validated_at: null,
    },
    linear_mcp: {
      provider: 'linear_mcp',
      enabled: false,
      auth_type: 'token',
      has_token: false,
      config: {},
      last_error: null,
      last_validated_at: null,
    },
    notion_mcp: {
      provider: 'notion_mcp',
      enabled: false,
      auth_type: 'token',
      has_token: false,
      config: {},
      last_error: null,
      last_validated_at: null,
    },
    google_workspace: {
      provider: 'google_workspace',
      enabled: false,
      auth_type: 'oauth',
      has_token: false,
      config: {},
      last_error: null,
      last_validated_at: null,
    },
  });

  useEffect(() => {
    if (!visible) return;
    setActiveTab('general');
    setName(profile?.name || '');
    setIndustry(profile?.industry || '');
    setCompanySize(String(profile?.metadata?.size || ''));
    setLocation(String(profile?.metadata?.location || ''));
    setInviteEmail('');
    setInviteRole('staff');

    const workflow = (profile?.approval_workflows as Record<string, unknown>) || {};
    const threshold = Number(workflow.threshold ?? 1000);
    setApprovalThreshold(Number.isFinite(threshold) ? String(threshold) : '1000');
    setRequiresApproval(Boolean(workflow.requires_approval ?? true));
    setRequiresMfa(Boolean(workflow.requires_mfa ?? false));
    setGovernModeEnabled(Boolean(workflow.govern_mode_enabled ?? false));
    setCurrentMemberRole(null);
    setAuditSettings({
      finance_mode: 'timeline',
      growth_mode: 'timeline',
    });
    setAuditSettingsDirty(false);
    setLedgerExpanded(false);
    setActiveLedgerSection(null);
    setLedgerSectionData({});
    setMappingLiquiditySource(null);
    setAiWorkspaceAccess(null);
    setTogglingAiWorkspace(null);
    setTogglingAiFeature(null);
  }, [profile, visible]);

  useEffect(() => {
    if (visible) return;
    setOptionPicker(null);
    setSaving(false);
    setMembers([]);
    setLoadingMembers(false);
    setCurrentMemberRole(null);
    setLoadingAuditSettings(false);
    setAuditSettings({
      finance_mode: 'timeline',
      growth_mode: 'timeline',
    });
    setAuditSettingsDirty(false);
    setRequiresMfa(false);
    setGovernModeEnabled(false);
    setLoadingAiWorkspaceAccess(false);
    setAiWorkspaceAccess(null);
    setIntegrationProviders([]);
    setPlatformProviderToggles({});
    setAccountingIntegrations([]);
    setLedgerOverview(null);
    setLoadingLedgerOverview(false);
    setTogglingLedgerConnection(false);
    setLedgerExpanded(false);
    setActiveLedgerSection(null);
    setLoadingLedgerSection(false);
    setLedgerSectionData({});
    setImportingLiquiditySources(false);
    setSavingLiquiditySourceId(null);
    setMappingLiquiditySource(null);
    setBusinessOpsIntegrations([]);
    setLoadingIntegrations(false);
    setSyncingIntegration(false);
    setUpdatingSyncIntegrationId(null);
    setConnectingIntegration(false);
    setConnectingBusinessOpsProvider(null);
    setConnectingMailProvider(null);
    setMailStatuses({
      gmail: { status: 'not_connected', connected_email: null, owner_user_id: null, owner_email: null, ownership_scope: 'user' },
      outlook: { status: 'not_connected', connected_email: null, owner_user_id: null, owner_email: null, ownership_scope: 'user' },
    });
    setSyncingLinear(false);
    setLoadingMcpIntegrations(false);
  }, [visible]);

  useEffect(() => {
    if (!visible || isCreating || !profile?.id) return;

    if (activeTab === 'team') {
      if (fixturesEnabled) {
        setMembers([]);
        return;
      }
      setLoadingMembers(true);
      void fetchBusinessProfileMembers(profile.id)
        .then((rows) => setMembers(rows || []))
        .catch((error: any) => {
          const message = typeof error?.message === 'string' ? error.message : 'Unable to load team members';
          Alert.alert('Unable to load team', message);
        })
        .finally(() => setLoadingMembers(false));
    }

    if (activeTab === 'integrations' || activeTab === 'workflows') {
      void loadCurrentMemberRole();
    }

    if (activeTab === 'workflows') {
      void loadWorkflowTabData();
    }
  }, [activeTab, isCreating, profile?.id, user?.email, user?.id, visible]);

  const loadIntegrationData = async (): Promise<IntegrationConnection[]> => {
    if (!profile?.id) return [];
    if (fixturesEnabled) {
      const fixtureRows: IntegrationConnection[] = [
        {
          id: 'fixture-integration-xero',
          business_profile_id: profile.id,
          provider: 'xero',
          connection_id: 'fixture-xero',
          status: 'active',
          tenant_name: 'Xero',
          connected_at: new Date().toISOString(),
          last_sync_at: new Date().toISOString(),
          sync_frequency: 'manual',
          enabled_syncs: [],
          source: 'accountingcli',
          owner_user_id: 'fixture-user',
          ownership_scope: 'user',
        },
      ];
      setIntegrationProviders([
        { key: 'xero', display_name: 'Xero', logo: '', available: true, scopes: [], source: 'accountingcli' },
        { key: 'quickbooks', display_name: 'QuickBooks', logo: '', available: false, scopes: [], source: 'accountingcli' },
        { key: 'free_agent', display_name: 'FreeAgent', logo: '', available: false, scopes: [], source: 'accountingcli' },
        { key: 'truelayer', display_name: 'TrueLayer', logo: '', available: true, scopes: [], source: 'truelayer', ownership_scope: 'business' },
      ]);
      setAccountingIntegrations(fixtureRows);
      return fixtureRows;
    }

    setLoadingIntegrations(true);
    try {
      const integrationsPromise = (async () => {
        try {
          return await fetchIntegrations({ businessProfileId: profile.id, scope: 'business' });
        } catch (error: any) {
          const raw = String(error?.message || '').toLowerCase();
          const isForbidden = raw.includes('403') || raw.includes('forbidden');
          if (!isForbidden) throw error;
          return fetchIntegrations({ businessProfileId: profile.id, scope: 'mine' });
        }
      })();
      const [providers, integrations, platformToggles] = await Promise.all([
        fetchIntegrationProviders(),
        integrationsPromise,
        isOverlord ? fetchAdminIntegrationProviderToggles() : Promise.resolve([]),
      ]);
      setIntegrationProviders(providers || []);
      if (isOverlord) {
        const next: Record<string, PlatformProviderToggleState> = {};
        for (const row of platformToggles || []) {
          const provider = String((row as any)?.provider || '').trim();
          if (!provider) continue;
          next[provider] = {
            provider,
            enabled: Boolean((row as any)?.enabled),
            is_preview: Boolean((row as any)?.is_preview),
            superadmin_only: Boolean((row as any)?.superadmin_only),
          };
        }
        setPlatformProviderToggles(next);
      } else {
        setPlatformProviderToggles({});
      }
      const nextRows = (integrations || []) as IntegrationConnection[];
      const accountingRows = nextRows.filter((row) => (row.source || 'accountingcli') !== 'agent_ping');
      setAccountingIntegrations(accountingRows);
      return accountingRows;
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Unable to load integrations';
      Alert.alert('Unable to load integrations', message);
      return [];
    } finally {
      setLoadingIntegrations(false);
    }
  };

  const loadLedgerOverview = async (): Promise<LedgerOverview | null> => {
    if (!profile?.id) {
      setLedgerOverview(null);
      return null;
    }
    if (fixturesEnabled) {
      const fixtureOverview: LedgerOverview = {
        connection: {
          business_profile_id: profile.id,
          enabled: true,
          status: 'connected',
          connected_at: new Date().toISOString(),
        },
        summary: {
          accounts_count: 56,
          tax_codes_count: 13,
          source_objects_count: 4,
          liquidity_sources_count: 2,
          journal_proposals_count: 3,
          pending_journal_proposals_count: 2,
          journal_entries_count: 8,
          vat_periods_count: 4,
          draft_vat_returns_count: 1,
          last_posted_at: new Date().toISOString(),
        },
      };
      setLedgerOverview(fixtureOverview);
      return fixtureOverview;
    }

    setLoadingLedgerOverview(true);
    try {
      const next = await fetchLedgerOverview(profile.id);
      setLedgerOverview(next);
      return next;
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Unable to load Stimulir Ledger';
      Alert.alert('Unable to load Stimulir Ledger', message);
      setLedgerOverview(null);
      return null;
    } finally {
      setLoadingLedgerOverview(false);
    }
  };

  const loadLedgerSection = async (
    key: LedgerDrilldownKey,
    force = false,
  ): Promise<void> => {
    if (!profile?.id) return;
    if (!force && ledgerSectionData[key]) return;
    setLoadingLedgerSection(true);
    try {
      const rows = await LEDGER_SECTION_META[key].loader(profile.id);
      setLedgerSectionData((prev) => ({
        ...prev,
        [key]: rows as LedgerDrilldownItemsMap[typeof key],
      }));
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : `Unable to load ${LEDGER_SECTION_META[key].label}`;
      Alert.alert(`Unable to load ${LEDGER_SECTION_META[key].label}`, message);
    } finally {
      setLoadingLedgerSection(false);
    }
  };

  const loadBusinessOpsIntegrationData = async (): Promise<FinanceOAuthConnection[]> => {
    if (!profile?.id) return [];
    if (fixturesEnabled) {
      const fixtureRows: FinanceOAuthConnection[] = [
        {
          id: 'fixture-attio-business-oauth',
          business_profile_id: profile.id,
          provider: 'attio',
          status: 'active',
          enabled: true,
          scopes: ['records:read', 'tasks:write'],
          owner_user_id: 'fixture-user',
          external_workspace_id: 'workspace_fixture',
          external_workspace_name: 'Attio Demo Workspace',
          connected_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
          metadata: {},
        },
      ];
      setBusinessOpsIntegrations(fixtureRows);
      return fixtureRows;
    }
    try {
      const rows = await fetchFinanceOAuthConnections({ businessProfileId: profile.id });
      const nextRows = Array.isArray(rows) ? rows : [];
      setBusinessOpsIntegrations(nextRows);
      return nextRows;
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Unable to load business integrations';
      Alert.alert('Unable to load business integrations', message);
      setBusinessOpsIntegrations([]);
      return [];
    }
  };

  const loadMcpIntegrationData = async (): Promise<Record<McpProvider, EngineeringIntegrationConfig> | null> => {
    if (!profile?.id || !isOverlord || fixturesEnabled) return null;
    setLoadingMcpIntegrations(true);
    try {
      const rows = await fetchEngineeringIntegrations(profile.id);
      const next: Record<McpProvider, EngineeringIntegrationConfig> = {
        github_mcp: {
          provider: 'github_mcp',
          enabled: false,
          auth_type: 'token',
          has_token: false,
          config: {},
          last_error: null,
          last_validated_at: null,
        },
        linear_mcp: {
          provider: 'linear_mcp',
          enabled: false,
          auth_type: 'token',
          has_token: false,
          config: {},
          last_error: null,
          last_validated_at: null,
        },
        notion_mcp: {
          provider: 'notion_mcp',
          enabled: false,
          auth_type: 'token',
          has_token: false,
          config: {},
          last_error: null,
          last_validated_at: null,
        },
        google_workspace: {
          provider: 'google_workspace',
          enabled: false,
          auth_type: 'oauth',
          has_token: false,
          config: {},
          last_error: null,
          last_validated_at: null,
        },
      };
      for (const row of rows || []) {
        next[row.provider] = row;
      }
      setMcpIntegrations(next);
      return next;
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Unable to load workspace integrations';
      Alert.alert('Unable to load workspace integrations', message);
      return null;
    } finally {
      setLoadingMcpIntegrations(false);
    }
  };

  const loadMailIntegrationData = async (): Promise<Record<MailProvider, MailOAuthStatus>> => {
    const emptyStatuses: Record<MailProvider, MailOAuthStatus> = {
      gmail: { status: 'not_connected', connected_email: null, owner_user_id: null, owner_email: null, ownership_scope: 'user' },
      outlook: { status: 'not_connected', connected_email: null, owner_user_id: null, owner_email: null, ownership_scope: 'user' },
    };
    if (!profile?.id || fixturesEnabled) {
      setMailStatuses(emptyStatuses);
      return emptyStatuses;
    }
    try {
      const [gmail, outlook] = await Promise.allSettled([
        fetchMailOAuthStatus({ provider: 'gmail', businessProfileId: profile.id }),
        fetchMailOAuthStatus({ provider: 'outlook', businessProfileId: profile.id }),
      ]);
      const toMailStatus = (result: PromiseSettledResult<any>): MailOAuthStatus => {
        if (result.status === 'fulfilled') {
          return {
            status: String(result.value?.status || 'not_connected'),
            connected_email: result.value?.connected_email ?? null,
            owner_user_id: result.value?.owner_user_id ?? null,
            owner_email: result.value?.owner_email ?? null,
            ownership_scope: result.value?.ownership_scope ?? 'user',
          };
        }
        const code = Number((result as PromiseRejectedResult).reason?.status || 0);
        if (code === 403) {
          return { status: 'disabled', connected_email: null, owner_user_id: null, owner_email: null, ownership_scope: 'user' };
        }
        return { status: 'not_connected', connected_email: null, owner_user_id: null, owner_email: null, ownership_scope: 'user' };
      };
      const nextStatuses: Record<MailProvider, MailOAuthStatus> = {
        gmail: toMailStatus(gmail),
        outlook: toMailStatus(outlook),
      };
      setMailStatuses(nextStatuses);
      return nextStatuses;
    } catch (error) {
      setMailStatuses(emptyStatuses);
      return emptyStatuses;
    }
  };

  const loadCommunicationSessionData = async (
    options: { silent?: boolean } = {}
  ): Promise<AgentPingSession[]> => {
    if (!profile?.id || fixturesEnabled) {
      setCommunicationSessions([]);
      return [];
    }
    try {
      const sessions = await fetchAgentPingSessions();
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
        const fallback = rows.find((session) => String((session.last_route || {})['channel'] || '').trim().toLowerCase() === current.provider);
        return fallback ? { provider: current.provider, sessionKey: fallback.session_key } : null;
      });
      return rows;
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Unable to load communication activity';
      if (!options.silent) {
        Alert.alert('Unable to load communication activity', message);
      }
      setCommunicationSessions([]);
      return [];
    }
  };

  const loadCommunicationMessages = async (sessionKey: string): Promise<AgentPingMessage[]> => {
    setLoadingCommunicationMessages(true);
    try {
      const messages = await fetchAgentPingMessages(sessionKey);
      setCommunicationMessages(messages);
      return messages;
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Unable to load communication log';
      Alert.alert('Unable to load communication log', message);
      setCommunicationMessages([]);
      return [];
    } finally {
      setLoadingCommunicationMessages(false);
    }
  };

  const loadAuditSettingsData = async () => {
    if (!profile?.id || isCreating) return;
    if (fixturesEnabled) {
      setAuditSettings({
        finance_mode: 'timeline',
        growth_mode: 'timeline',
      });
      setAuditSettingsDirty(false);
      return;
    }

    setLoadingAuditSettings(true);
    try {
      const incoming = await fetchBusinessAuditSettings(profile.id);
      setAuditSettings({
        finance_mode: incoming.finance_mode === 'retro_video' ? 'retro_video' : 'timeline',
        growth_mode: incoming.growth_mode === 'retro_video' ? 'retro_video' : 'timeline',
      });
      setAuditSettingsDirty(false);
    } catch (error: any) {
      if (isWorkspaceAuditDisabledError(error)) {
        setAuditSettings({
          finance_mode: 'timeline',
          growth_mode: 'timeline',
        });
        setAuditSettingsDirty(false);
        return;
      }
      const message = typeof error?.message === 'string' ? error.message : 'Unable to load audit settings';
      Alert.alert('Unable to load audit settings', message);
    } finally {
      setLoadingAuditSettings(false);
    }
  };

  const loadAiWorkspaceAccessData = async (): Promise<BusinessAiAccess | null> => {
    if (!profile?.id || isCreating) return null;
    if (fixturesEnabled) {
      const fixtureAccess: BusinessAiAccess = {
        business_profile_id: profile.id,
        is_superadmin: false,
        default_workspace: 'finance',
        available_workspaces: ['finance'],
        workspaces: [
          {
            scope: 'workspace',
            key: 'growth',
            label: 'Growth Ops',
            business_enabled: false,
            platform_enabled: true,
            effective_enabled: false,
            is_preview: false,
            superadmin_only: false,
            business_admin_toggleable: true,
            accessible: false,
          },
        ],
        workers: [],
        features: [
          {
            scope: 'feature',
            key: WORKSPACE_AUDIT_FEATURE_KEY,
            label: 'Workspace Audit',
            business_enabled: true,
            platform_enabled: true,
            effective_enabled: true,
            is_preview: false,
            superadmin_only: false,
            business_admin_toggleable: false,
            accessible: true,
          },
          {
            scope: 'feature',
            key: QUICK_VALIDATION_FEATURE_KEY,
            label: 'Quick Validation',
            business_enabled: true,
            platform_enabled: true,
            effective_enabled: true,
            is_preview: false,
            superadmin_only: false,
            business_admin_toggleable: true,
            accessible: true,
          },
        ],
      };
      setAiWorkspaceAccess(fixtureAccess);
      return fixtureAccess;
    }

    setLoadingAiWorkspaceAccess(true);
    try {
      const access = await fetchBusinessAiAccess(profile.id);
      setAiWorkspaceAccess(access);
      return access;
    } catch {
      setAiWorkspaceAccess(null);
      return null;
    } finally {
      setLoadingAiWorkspaceAccess(false);
    }
  };

  const loadWorkflowTabData = async () => {
    const access = await loadAiWorkspaceAccessData();
    const workspaceAuditFeature = getWorkspaceAuditFeature(access);
    if (workspaceAuditFeature && !workspaceAuditFeature.accessible) {
      setAuditSettings({
        finance_mode: 'timeline',
        growth_mode: 'timeline',
      });
      setAuditSettingsDirty(false);
      return;
    }
    await loadAuditSettingsData();
  };

  const loadCurrentMemberRole = async () => {
    if (!profile?.id || isCreating) return;
    if (fixturesEnabled) {
      setCurrentMemberRole('owner');
      return;
    }

    try {
      const rows = await fetchBusinessProfileMembers(profile.id);
      const currentEmail = String(user?.email || '').toLowerCase();
      const me =
        rows.find((row) => row.id === user?.id) ||
        rows.find((row) => currentEmail.length > 0 && String(row.email || '').toLowerCase() === currentEmail) ||
        null;
      setCurrentMemberRole(me?.role || null);
    } catch {
      setCurrentMemberRole(null);
    }
  };

  const handleToggleAiWorkspace = async (workspaceKey: string, enabled: boolean) => {
    if (!profile?.id || fixturesEnabled) return;
    setTogglingAiWorkspace(workspaceKey);
    try {
      await updateBusinessAiWorkspaceEnabled(profile.id, workspaceKey, enabled);
      const refreshed = await fetchBusinessAiAccess(profile.id);
      setAiWorkspaceAccess(refreshed);
      Alert.alert('Updated', `Workspace ${enabled ? 'enabled' : 'disabled'}.`);
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Failed to update AI workspace';
      Alert.alert('Update failed', message);
    } finally {
      setTogglingAiWorkspace(null);
    }
  };

  const handleToggleAiFeature = async (featureKey: string, enabled: boolean) => {
    if (!profile?.id || fixturesEnabled) return;
    setTogglingAiFeature(featureKey);
    try {
      await updateBusinessAiFeatureEnabled(profile.id, featureKey, enabled);
      const refreshed = await fetchBusinessAiAccess(profile.id);
      setAiWorkspaceAccess(refreshed);
      Alert.alert('Updated', `Feature ${enabled ? 'enabled' : 'disabled'}.`);
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Failed to update AI feature';
      Alert.alert('Update failed', message);
    } finally {
      setTogglingAiFeature(null);
    }
  };

  useEffect(() => {
    if (!visible || isCreating || activeTab !== 'integrations' || !profile?.id) return;
    void loadIntegrationData();
    void loadLedgerOverview();
    void loadBusinessOpsIntegrationData();
    void loadMailIntegrationData();
    void loadAiWorkspaceAccessData();
    void loadMcpIntegrationData();
  }, [activeTab, isCreating, profile?.id, visible, isOverlord]);
  useEffect(() => {
    if (communicationInbox?.sessionKey) return;
    setCommunicationMessages([]);
    setCommunicationDraft('');
  }, [communicationInbox?.sessionKey]);
  const providerInfoByKey = useMemo(
    () => new Map(integrationProviders.map((provider) => [provider.key, provider])),
    [integrationProviders]
  );
  const enabledWorkspaceKeys = useMemo(() => {
    const keys = new Set<string>();
    for (const row of aiWorkspaceAccess?.workspaces || []) {
      const workspaceKey = String(row.workspace || row.key || '').trim().toLowerCase();
      if (!row.effective_enabled || !row.accessible) continue;
      if (workspaceKey === 'finance' || workspaceKey === 'engineering' || workspaceKey === 'growth' || workspaceKey === 'legal') {
        keys.add(workspaceKey);
      }
    }
    return keys;
  }, [aiWorkspaceAccess]);
  const visibleCommunicationProviders = useMemo(() => {
    const configuredProviders = integrationProviders
      .filter((provider) => (provider.source || 'accountingcli') === 'agent_ping')
      .map((provider) => provider.key);
    const sessionProviders = communicationSessions
      .map((session) => String(((session.last_route || {}) as Record<string, unknown>).channel || '').trim().toLowerCase())
      .filter(Boolean);
    return getOrderedCommunicationProviders([...configuredProviders, ...sessionProviders]).filter((provider) => {
      const providerToggle = platformProviderToggles[provider];
      const providerInfo = providerInfoByKey.get(provider);
      const superadminOnly = Boolean(providerToggle?.superadmin_only ?? providerInfo?.superadmin_only);
      const providerEnabled = providerToggle?.enabled ?? providerInfo?.platform_enabled ?? true;
      return providerEnabled && (!superadminOnly || isOverlord);
    });
  }, [communicationSessions, integrationProviders, isOverlord, platformProviderToggles, providerInfoByKey]);
  const visibleMcpProviderItems = useMemo(() => {
    if (loadingAiWorkspaceAccess && !aiWorkspaceAccess) return [];
    const hasWorkspaceAccessData = Boolean(aiWorkspaceAccess?.workspaces?.length);
    if (!hasWorkspaceAccessData) return [...MCP_ITEMS];
    return MCP_ITEMS.filter((item) => item.domains.some((domain) => enabledWorkspaceKeys.has(domain)));
  }, [aiWorkspaceAccess, aiWorkspaceAccess?.workspaces, enabledWorkspaceKeys, loadingAiWorkspaceAccess]);
  const communicationSessionsByProvider = useMemo(() => {
    const grouped: Record<string, AgentPingSession[]> = Object.fromEntries(
      visibleCommunicationProviders.map((provider) => [provider, [] as AgentPingSession[]])
    );
    for (const session of communicationSessions) {
      const route = (session.last_route || {}) as Record<string, unknown>;
      const channel = String(route.channel || '').trim().toLowerCase();
      if (!channel) continue;
      (grouped[channel] ||= []).push(session);
    }
    for (const provider of Object.keys(grouped)) {
      grouped[provider].sort((a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime());
    }
    return grouped;
  }, [communicationSessions, visibleCommunicationProviders]);

  useEffect(() => {
    if (!visible || isCreating || activeTab !== 'integrations' || !profile?.id || loadingIntegrations) return;
    void loadCommunicationSessionData({ silent: true });
  }, [
    activeTab,
    isCreating,
    loadingIntegrations,
    profile?.id,
    visible,
  ]);

  const getProviderIntegrations = (providerKey: string): IntegrationConnection[] => {
    return accountingIntegrations.filter(
      (row) => row.provider === providerKey && row.status !== 'disconnected'
    );
  };

  const getAccountingProviderStatus = (providerIntegrations: IntegrationConnection[]) => {
    if (providerIntegrations.length > 0) {
      if (providerIntegrations.some((row) => row.status === 'error')) return { label: 'Error', dotColor: colors.reject };
      if (providerIntegrations.some((row) => row.status === 'expired')) return { label: 'Needs Re-auth', dotColor: colors.warning };
      return { label: 'Connected', dotColor: colors.success };
    }
    return { label: 'Not Connected', dotColor: colors.mutedForeground };
  };

  const getBusinessOpsIntegration = (providerKey: BusinessOpsProvider): FinanceOAuthConnection | null => {
    return (
      businessOpsIntegrations.find(
        (row) => row.provider === providerKey && row.status !== 'disconnected'
      ) || null
    );
  };

  const getBusinessOpsProviderStatus = (connection: FinanceOAuthConnection | null) => {
    if (connection) {
      if (connection.status === 'error') return { label: 'Error', dotColor: colors.reject };
      if (connection.status === 'expired') return { label: 'Needs Re-auth', dotColor: colors.warning };
      return { label: 'Connected', dotColor: colors.success };
    }
    return { label: 'Not connected', dotColor: colors.mutedForeground };
  };

  const getBusinessOpsProviderAvailability = (provider: BusinessOpsProvider) => {
    const meta = BUSINESS_OPS_PROVIDER_META[provider];
    const providerToggle = platformProviderToggles[provider];
    const isPreview = providerToggle?.is_preview ?? meta.preview;
    const superadminOnly = Boolean(providerToggle?.superadmin_only);
    const providerEnabled = providerToggle?.enabled ?? meta.enabled;
    const providerAccessible = providerEnabled && (!superadminOnly || isOverlord);
    return {
      isPreview,
      superadminOnly,
      providerEnabled,
      providerAccessible,
    };
  };

  const getConflictingBusinessOpsIntegration = (providerKey: BusinessOpsProvider): FinanceOAuthConnection | null => {
    const targetSlot = BUSINESS_OPS_PROVIDER_META[providerKey].slot;
    return (
      businessOpsIntegrations.find(
        (row) =>
          row.provider !== providerKey &&
          row.status !== 'disconnected' &&
          BUSINESS_OPS_PROVIDER_META[row.provider as BusinessOpsProvider]?.slot === targetSlot
      ) || null
    );
  };

  const accountingProviders = integrationProviders.filter((provider) => {
    const source = provider.source || 'accountingcli';
    return provider.key !== 'truelayer' && source === 'accountingcli';
  });

  const activeExternalAccountingProvider =
    accountingProviders.find((provider) =>
      getProviderIntegrations(provider.key).some((row) => row.status !== 'disconnected')
    ) || null;

  const bankProviders = integrationProviders.filter((provider) => {
    const source = provider.source || 'accountingcli';
    return (provider.key === 'truelayer' || source === 'truelayer') && source !== 'finance_oauth';
  });

  const ledgerLiquidityAccountOptions = (ledgerSectionData.accounts || []).filter(
    (row) => row.account_type === 'asset' || row.account_type === 'liability'
  );

  const isMailConnectedForCurrentUser = (mailStatus: MailOAuthStatus | null | undefined): boolean => {
    if (!mailStatus) return false;
    if (mailStatus.status !== 'connected') return false;
    if ((mailStatus.ownership_scope || 'user') !== 'user') return false;
    const ownerUserId = String(mailStatus.owner_user_id || '').trim();
    const ownerEmail = String(mailStatus.owner_email || '').trim().toLowerCase();
    const connectedEmail = String(mailStatus.connected_email || '').trim().toLowerCase();
    const currentUserEmail = String(user?.email || '').trim().toLowerCase();
    if (!ownerUserId) return true;
    const currentUserId = String(user?.id || '').trim();
    const idMatches = Boolean(currentUserId && ownerUserId === currentUserId);
    const emailMatches = Boolean(
      currentUserEmail &&
      ((ownerEmail && ownerEmail === currentUserEmail) ||
        (connectedEmail && connectedEmail === currentUserEmail))
    );
    return idMatches || emailMatches;
  };

  const isMcpConnectedRow = (row?: EngineeringIntegrationConfig | null): boolean => {
    if (!row) return false;
    if (!row.has_token) return false;
    if (row.last_error) return false;
    return true;
  };

  const connectAccountingProvider = async (provider: IntegrationProvider) => {
    if (!profile?.id) return;
    if (fixturesEnabled) {
      Alert.alert('Fixture mode', 'Provider OAuth is disabled in fixture mode.');
      return;
    }

    const existingProviderConnectionIds = new Set(
      accountingIntegrations
        .filter((row) => row.provider === provider.key && row.status !== 'disconnected')
        .map((row) => row.id)
    );

    setConnectingIntegration(true);
    try {
      const callbackParams = new URLSearchParams({
        source: 'mobile_manage_profiles',
        business_profile_id: profile.id,
        provider: provider.key,
      });
      const result = await connectIntegration({
        provider: provider.key,
        businessProfileId: profile.id,
        redirectUri: `https://console.stimulir.com/integrations/callback?${callbackParams.toString()}`,
      });
      await openInAppAuthUrl(result.auth_url);
      try {
        await completeIntegrationCallback({
          provider: provider.key,
          businessProfileId: profile.id,
          connectionId: result.connection_id,
        });
      } catch {
        // OAuth callback may still be propagating; we refresh state below.
      }
      const rows = await loadIntegrationData();
      const connected =
        provider.key === 'truelayer'
          ? rows.find(
              (row) =>
                row.provider === provider.key &&
                row.status !== 'disconnected' &&
                !existingProviderConnectionIds.has(row.id)
            )
          : rows.find((row) => row.provider === provider.key && row.status !== 'disconnected');
      if (connected) {
        Alert.alert('Connected', `${provider.display_name} connected. Status refreshed.`);
      } else {
        Alert.alert(
          'OAuth complete',
          `${provider.display_name} OAuth finished. Status refreshed.`
        );
      }
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Failed to start connection';
      Alert.alert('Connect failed', message);
    } finally {
      setConnectingIntegration(false);
    }
  };

  const renewTrueLayerConsent = async (
    provider: IntegrationProvider,
    targetIntegration: IntegrationConnection
  ) => {
    if (!profile?.id || !targetIntegration?.id || fixturesEnabled) return;

    setConnectingIntegration(true);
    try {
      const callbackParams = new URLSearchParams({
        source: 'mobile_manage_profiles',
        business_profile_id: profile.id,
        provider: provider.key,
      });
      const renewal = await extendTrueLayerIntegration(targetIntegration.id, {
        redirect_uri: `https://console.stimulir.com/integrations/callback?${callbackParams.toString()}`,
        consent_confirmed: true,
      });

      if (renewal.status === 'completed') {
        await loadIntegrationData();
        Alert.alert('Renewed', 'Bank consent renewed successfully.');
        return;
      }

      const authUrl = String(renewal.auth_url || '').trim();
      if (!authUrl) {
        throw new Error('No renewal authorization URL returned');
      }
      await openInAppAuthUrl(authUrl);
      await loadIntegrationData();
      Alert.alert('OAuth complete', 'Consent renewal flow completed. Status refreshed.');
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Failed to renew consent';
      Alert.alert('Renew failed', message);
    } finally {
      setConnectingIntegration(false);
    }
  };

  const connectBusinessOpsProvider = async (provider: BusinessOpsProvider) => {
    if (!profile?.id) return;
    if (fixturesEnabled) {
      Alert.alert('Fixture mode', 'Business OAuth is disabled in fixture mode.');
      return;
    }

    const conflictingConnection = getConflictingBusinessOpsIntegration(provider);
    if (conflictingConnection) {
      const conflictingLabel =
        BUSINESS_OPS_PROVIDER_META[conflictingConnection.provider as BusinessOpsProvider]?.label ||
        conflictingConnection.provider;
      Alert.alert(
        'Provider already in use',
        `${conflictingLabel} already occupies this ${BUSINESS_OPS_PROVIDER_META[provider].slotLabel.toLowerCase()} slot.`,
      );
      return;
    }

    setConnectingBusinessOpsProvider(provider);
    try {
      const redirectUri = makeFinanceOAuthRedirectUri({
        businessProfileId: profile.id,
        provider,
      });
      const result = await startFinanceOAuth({
        businessProfileId: profile.id,
        provider,
        redirectUri,
      });
      const authUrl = String((result as any)?.auth_url || '').trim();
      if (!authUrl) {
        throw new Error(`No auth URL returned for ${BUSINESS_OPS_PROVIDER_META[provider].label}`);
      }
      const authResult = await openInAppAuthSession(authUrl, redirectUri);
      if (authResult.type !== 'success') {
        return;
      }
      const callback = parseFinanceOAuthCallback(authResult.url);
      if (callback.status === 'error') {
        throw new Error(callback.error || `Failed to connect ${BUSINESS_OPS_PROVIDER_META[provider].label}`);
      }
      const rows = await loadBusinessOpsIntegrationData();
      const connected = rows.find((row) => row.provider === provider && row.status !== 'disconnected');
      if (connected) {
        Alert.alert('Connected', `${BUSINESS_OPS_PROVIDER_META[provider].label} connected. Status refreshed.`);
      } else {
        Alert.alert(
          'OAuth complete',
          `${BUSINESS_OPS_PROVIDER_META[provider].label} OAuth finished. Status refreshed and awaiting connection confirmation.`,
        );
      }
    } catch (error: any) {
      const message = typeof error?.message === 'string'
        ? error.message
        : `Failed to start ${BUSINESS_OPS_PROVIDER_META[provider].label} OAuth`;
      Alert.alert('Connect failed', message);
    } finally {
      setConnectingBusinessOpsProvider(null);
    }
  };

  const disconnectBusinessOpsProvider = async (
    provider: BusinessOpsProvider,
    connection: FinanceOAuthConnection,
  ) => {
    if (!profile?.id) return;
    Alert.alert(
      'Disconnect business integration',
      `This will disconnect ${BUSINESS_OPS_PROVIDER_META[provider].label} for this business.`,
      [
        { text: 'Cancel', style: 'cancel' },
        {
          text: 'Disconnect',
          style: 'destructive',
          onPress: () => {
            void (async () => {
              setConnectingBusinessOpsProvider(provider);
              try {
                await disconnectFinanceOAuth({
                  businessProfileId: profile.id,
                  provider,
                });
                await loadBusinessOpsIntegrationData();
                Alert.alert('Disconnected', `${BUSINESS_OPS_PROVIDER_META[provider].label} disconnected.`);
              } catch (error: any) {
                const message = typeof error?.message === 'string' ? error.message : 'Disconnect failed';
                Alert.alert('Disconnect failed', message);
              } finally {
                setConnectingBusinessOpsProvider(null);
              }
            })();
          },
        },
      ]
    );
  };

  const connectMailProvider = async (provider: MailProvider) => {
    if (!profile?.id) return;
    if (fixturesEnabled) {
      Alert.alert('Fixture mode', 'Provider OAuth is disabled in fixture mode.');
      return;
    }

    setConnectingMailProvider(provider);
    try {
      const callbackParams = new URLSearchParams({
        source: 'mobile_manage_profiles',
        business_profile_id: profile.id,
        provider,
      });
      const result = await startMailOAuth({
        provider,
        businessProfileId: profile.id,
        referrerUrl: `https://console.stimulir.com/integrations/callback?${callbackParams.toString()}`,
      });
      const authUrl = (result as any)?.authorization_url || (result as any)?.auth_url;
      if (!authUrl) {
        Alert.alert('Connect failed', `No auth URL returned for ${MAIL_PROVIDER_META[provider].label}`);
        return;
      }
      await openInAppAuthUrl(String(authUrl));
      const statuses = await loadMailIntegrationData();
      if (isMailConnectedForCurrentUser(statuses[provider])) {
        Alert.alert('Connected', `${MAIL_PROVIDER_META[provider].label} connected. Status refreshed.`);
      } else {
        Alert.alert(
          'OAuth complete',
          `${MAIL_PROVIDER_META[provider].label} OAuth finished. Status refreshed and awaiting connection confirmation.`
        );
      }
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Failed to start connection';
      Alert.alert('Connect failed', message);
    } finally {
      setConnectingMailProvider(null);
    }
  };

  const disconnectMailProvider = async (provider: MailProvider) => {
    if (!profile?.id) return;
    if (fixturesEnabled) {
      setMailStatuses((prev) => ({
        ...prev,
        [provider]: { status: 'not_connected', connected_email: null, owner_user_id: null, owner_email: null, ownership_scope: 'user' },
      }));
      return;
    }

    Alert.alert(
      'Disconnect mail integration',
      `This will disconnect ${MAIL_PROVIDER_META[provider].label} for this business.`,
      [
        { text: 'Cancel', style: 'cancel' },
        {
          text: 'Disconnect',
          style: 'destructive',
          onPress: () => {
            void (async () => {
              setConnectingMailProvider(provider);
              try {
                await disconnectMailOAuth({
                  provider,
                  businessProfileId: profile.id,
                });
                await loadMailIntegrationData();
                Alert.alert('Disconnected', `${MAIL_PROVIDER_META[provider].label} disconnected.`);
              } catch (error: any) {
                const message = typeof error?.message === 'string' ? error.message : 'Disconnect failed';
                Alert.alert('Disconnect failed', message);
              } finally {
                setConnectingMailProvider(null);
              }
            })();
          },
        },
      ]
    );
  };

  const openCommunicationInbox = async (provider: CommunicationProvider) => {
    const sessions = communicationSessionsByProvider[provider] || [];
    const firstSession = sessions[0];
    if (!firstSession) {
      Alert.alert('No sessions yet', `${getCommunicationProviderMeta(provider).label} has not delivered a session to this business yet.`);
      return;
    }
    setCommunicationInbox({ provider, sessionKey: firstSession.session_key });
    setCommunicationDraft('');
    await loadCommunicationMessages(firstSession.session_key);
  };

  const selectCommunicationSession = async (provider: CommunicationProvider, sessionKey: string) => {
    setCommunicationInbox({ provider, sessionKey });
    setCommunicationDraft('');
    await loadCommunicationMessages(sessionKey);
  };

  const sendCommunicationReply = async () => {
    const sessionKey = String(communicationInbox?.sessionKey || '').trim();
    const text = communicationDraft.trim();
    if (!sessionKey || !text) return;
    setSendingCommunication(true);
    try {
      await sendAgentPingMessage({ sessionKey, text });
      setCommunicationDraft('');
      await Promise.all([
        loadCommunicationMessages(sessionKey),
        loadCommunicationSessionData({ silent: true }),
      ]);
      Alert.alert('Reply sent', 'The response was queued for delivery through the communication gateway.');
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Failed to send reply';
      Alert.alert('Send failed', message);
    } finally {
      setSendingCommunication(false);
    }
  };

  const syncAccountingProvider = async (targetIntegration: IntegrationConnection) => {
    if (!targetIntegration?.id || fixturesEnabled) return;
    setSyncingIntegration(true);
    try {
      const isTrueLayer =
        targetIntegration.provider === 'truelayer' || targetIntegration.source === 'truelayer';
      await resyncIntegration(
        targetIntegration.id,
        isTrueLayer ? { month: currentMonthKey } : undefined
      );
      await loadIntegrationData();
      Alert.alert('Sync started', 'A fresh sync has been queued.');
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Sync failed';
      Alert.alert('Sync failed', message);
    } finally {
      setSyncingIntegration(false);
    }
  };

  const updateIntegrationSyncFrequency = async (
    targetIntegration: IntegrationConnection,
    syncFrequency: 'manual' | 'weekly' | 'twice_weekly'
  ) => {
    if (!targetIntegration?.id || fixturesEnabled) return;
    setUpdatingSyncIntegrationId(targetIntegration.id);
    try {
      await updateIntegration(targetIntegration.id, { sync_frequency: syncFrequency });
      await loadIntegrationData();
      Alert.alert('Updated', 'Sync schedule updated.');
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Failed to update sync schedule';
      Alert.alert('Update failed', message);
    } finally {
      setUpdatingSyncIntegrationId((current) =>
        current === targetIntegration.id ? null : current
      );
    }
  };

  const disconnectAccountingProvider = async (targetIntegration: IntegrationConnection, silent = false) => {
    if (!targetIntegration?.id) return;
    if (fixturesEnabled) {
      setAccountingIntegrations((prev) => prev.filter((row) => row.id !== targetIntegration.id));
      return;
    }

    const run = async () => {
      try {
        await disconnectIntegration(targetIntegration.id);
        await loadIntegrationData();
        if (!silent) Alert.alert('Disconnected', 'Integration disconnected successfully.');
      } catch (error: any) {
        const message = typeof error?.message === 'string' ? error.message : 'Disconnect failed';
        Alert.alert('Disconnect failed', message);
      }
    };

    if (silent) {
      await run();
      return;
    }
    Alert.alert('Disconnect integration', 'This will stop syncing data for this business.', [
      { text: 'Cancel', style: 'cancel' },
      {
        text: 'Disconnect',
        style: 'destructive',
        onPress: () => {
          void run();
        },
      },
    ]);
  };

  const handleConnectLedger = async () => {
    if (!profile?.id) return;
    if (fixturesEnabled) {
      setLedgerOverview({
        connection: {
          business_profile_id: profile.id,
          enabled: true,
          status: 'connected',
          connected_at: new Date().toISOString(),
        },
        summary: {
          accounts_count: 56,
          tax_codes_count: 13,
          source_objects_count: 0,
          liquidity_sources_count: 0,
          journal_proposals_count: 0,
          pending_journal_proposals_count: 0,
          journal_entries_count: 0,
          vat_periods_count: 4,
          draft_vat_returns_count: 0,
          last_posted_at: null,
        },
      });
      setLedgerExpanded(true);
      return;
    }
    setTogglingLedgerConnection(true);
    try {
      await connectLedger(profile.id);
      const refreshed = await loadLedgerOverview();
      setLedgerExpanded(Boolean(refreshed?.connection?.enabled));
      setActiveLedgerSection(null);
      setLedgerSectionData({});
      await loadIntegrationData();
      Alert.alert('Connected', 'Stimulir Ledger is now active for this business.');
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Failed to connect Stimulir Ledger';
      Alert.alert('Connect failed', message);
    } finally {
      setTogglingLedgerConnection(false);
    }
  };

  const handleDisconnectLedger = async () => {
    if (!profile?.id) return;
    Alert.alert(
      'Disconnect Stimulir Ledger',
      'This turns off the business ledger connection but keeps historical ledger data intact.',
      [
        { text: 'Cancel', style: 'cancel' },
        {
          text: 'Disconnect',
          style: 'destructive',
          onPress: () => {
            void (async () => {
              setTogglingLedgerConnection(true);
              try {
                await disconnectLedger(profile.id);
                const refreshed = await loadLedgerOverview();
                setLedgerExpanded(Boolean(refreshed?.connection?.enabled) && ledgerExpanded);
                setActiveLedgerSection(null);
                await loadIntegrationData();
                Alert.alert('Disconnected', 'Stimulir Ledger is disconnected for this business.');
              } catch (error: any) {
                const message = typeof error?.message === 'string' ? error.message : 'Failed to disconnect Stimulir Ledger';
                Alert.alert('Disconnect failed', message);
              } finally {
                setTogglingLedgerConnection(false);
              }
            })();
          },
        },
      ],
    );
  };

  const handleOpenLedgerSection = async (key: LedgerDrilldownKey) => {
    if (activeLedgerSection === key) {
      setActiveLedgerSection(null);
      return;
    }
    setActiveLedgerSection(key);
    if (key === 'liquiditySources') {
      await loadLedgerSection('accounts');
    }
    await loadLedgerSection(key);
  };

  const handleImportLiquiditySources = async () => {
    if (!profile?.id) return;
    setImportingLiquiditySources(true);
    try {
      await importLedgerLiquiditySources(profile.id, ['truelayer', 'stripe']);
      await loadLedgerOverview();
      await loadLedgerSection('accounts', true);
      await loadLedgerSection('liquiditySources', true);
      Alert.alert('Imported', 'Bank and Stripe sources were imported into Stimulir Ledger.');
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Failed to import liquidity sources';
      Alert.alert('Import failed', message);
    } finally {
      setImportingLiquiditySources(false);
    }
  };

  const handleSaveLiquidityMapping = async (source: LedgerLiquiditySourceRecord, accountId: string) => {
    if (!profile?.id || !accountId) return;
    setSavingLiquiditySourceId(source.id);
    try {
      await saveLedgerAccountMapping({
        businessProfileId: profile.id,
        provider: source.provider,
        accountId,
        externalAccountId: source.external_account_id,
        externalCode: source.external_code,
        externalName: source.display_name,
        metadata: {
          source_kind: source.source_kind,
          provider_label: source.provider_label,
        },
      });
      setMappingLiquiditySource(null);
      await loadLedgerOverview();
      await loadLedgerSection('liquiditySources', true);
      Alert.alert('Mapped', `${source.display_name} is now linked to a ledger account.`);
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Failed to save liquidity mapping';
      Alert.alert('Save failed', message);
    } finally {
      setSavingLiquiditySourceId(null);
    }
  };

  const renderLedgerSectionContent = () => {
    if (!activeLedgerSection) return null;

    const rows = ledgerSectionData[activeLedgerSection];
    const meta = LEDGER_SECTION_META[activeLedgerSection];

    if (loadingLedgerSection && !rows) {
      return <Text style={styles.tabPlaceholderBody}>Loading {meta.label.toLowerCase()}…</Text>;
    }

    if (!rows || rows.length === 0) {
      return (
        <View style={styles.ledgerEmptyState}>
          <Text style={styles.tabPlaceholderBody}>{meta.emptyText}</Text>
        </View>
      );
    }

    if (activeLedgerSection === 'accounts') {
      return (
        <View style={styles.ledgerSectionRows}>
          {(rows as LedgerAccountRecord[]).map((row) => (
            <View key={row.id} style={styles.ledgerRowCard}>
              <View style={styles.ledgerRowHeader}>
                <View style={styles.ledgerRowText}>
                  <Text style={styles.ledgerRowTitle}>{row.code} · {row.name}</Text>
                  <Text style={styles.ledgerRowMeta}>
                    {row.account_type.replaceAll('_', ' ')}
                    {row.reporting_group ? ` · ${row.reporting_group}` : ''}
                    {row.default_tax_code ? ` · ${row.default_tax_code}` : ''}
                  </Text>
                </View>
                <IntegrationChip
                  label={row.active ? row.normal_balance ? `${row.normal_balance} / active` : 'Active' : 'Inactive'}
                />
              </View>
              {row.conversation_tags?.length ? (
                <View style={styles.integrationChipRow}>
                  {row.conversation_tags.slice(0, 6).map((tag) => (
                    <IntegrationChip key={`${row.id}-${tag}`} label={tag} />
                  ))}
                </View>
              ) : null}
            </View>
          ))}
        </View>
      );
    }

    if (activeLedgerSection === 'liquiditySources') {
      return (
        <View style={styles.ledgerSectionRows}>
          {(rows as LedgerLiquiditySourceRecord[]).map((row) => (
            <View key={row.id} style={styles.ledgerRowCard}>
              <View style={styles.ledgerRowHeader}>
                <View style={styles.ledgerRowLead}>
                  <View style={styles.integrationLogoWrap}>
                    <ProviderLogo provider={row.provider} />
                  </View>
                  <View style={styles.ledgerRowText}>
                    <Text style={styles.ledgerRowTitle}>{row.display_name}</Text>
                    <Text style={styles.ledgerRowMeta}>
                      {row.provider_label || titleCase(row.provider)}
                      {row.currency ? ` · ${row.currency}` : ''}
                      {row.external_account_id ? ` · ${row.external_account_id}` : ''}
                    </Text>
                    <Text style={styles.ledgerRowHint}>
                      {row.mapped_account_code && row.mapped_account_name
                        ? `Mapped to ${row.mapped_account_code} · ${row.mapped_account_name}`
                        : row.suggested_account_code && row.suggested_account_name
                          ? `Suggested ${row.suggested_account_code} · ${row.suggested_account_name}`
                          : 'Not linked to a ledger account yet'}
                    </Text>
                  </View>
                </View>
                <IntegrationChip label={row.connection_status || 'active'} />
              </View>
              <TouchableOpacity
                style={[
                  styles.ledgerSelectBtn,
                  savingLiquiditySourceId === row.id && styles.ledgerSelectBtnDisabled,
                ]}
                onPress={() => setMappingLiquiditySource(row)}
                disabled={savingLiquiditySourceId === row.id || ledgerLiquidityAccountOptions.length === 0}
              >
                <Text
                  style={[
                    styles.ledgerSelectBtnText,
                    !row.mapped_account_id && styles.ledgerSelectBtnTextPlaceholder,
                  ]}
                >
                  {row.mapped_account_code && row.mapped_account_name
                    ? `${row.mapped_account_code} · ${row.mapped_account_name}`
                    : 'Select ledger account'}
                </Text>
                <Icon name="chevron-right" size={14} color={colors.mutedForeground} />
              </TouchableOpacity>
            </View>
          ))}
        </View>
      );
    }

    if (activeLedgerSection === 'taxCodes') {
      return (
        <View style={styles.ledgerSectionRows}>
          {(rows as LedgerTaxCodeRecord[]).map((row) => (
            <View key={row.id} style={styles.ledgerRowCard}>
              <View style={styles.ledgerRowHeader}>
                <View style={styles.ledgerRowText}>
                  <Text style={styles.ledgerRowTitle}>{row.code} · {row.name}</Text>
                  <Text style={styles.ledgerRowMeta}>
                    {row.treatment_kind.replaceAll('_', ' ')} · {row.direction} · {row.regime}
                  </Text>
                  <Text style={styles.ledgerRowHint}>
                    {row.price_basis ? `${row.price_basis} pricing` : 'exclusive pricing'}
                    {row.review_required ? ' · review required' : ''}
                  </Text>
                </View>
                <IntegrationChip label={`${formatLedgerPercent(row.rate)}%`} />
              </View>
              {row.box_mapping && Object.keys(row.box_mapping).length > 0 ? (
                <View style={styles.integrationChipRow}>
                  {Object.entries(row.box_mapping).map(([box, source]) => (
                    <IntegrationChip key={`${row.id}-${box}`} label={`${box}: ${String(source)}`} />
                  ))}
                </View>
              ) : null}
            </View>
          ))}
        </View>
      );
    }

    if (activeLedgerSection === 'journals') {
      return (
        <View style={styles.ledgerSectionRows}>
          {(rows as LedgerJournalEntryRecord[]).map((row) => (
            <View key={row.id} style={styles.ledgerRowCard}>
              <View style={styles.ledgerRowHeader}>
                <View style={styles.ledgerRowText}>
                  <Text style={styles.ledgerRowTitle}>{row.memo || 'Journal entry'}</Text>
                  <Text style={styles.ledgerRowMeta}>
                    {formatLedgerDate(row.entry_date)}
                    {row.line_count ? ` · ${row.line_count} lines` : ''}
                    {row.reversal_of_id ? ' · reversal' : ''}
                  </Text>
                </View>
                <View style={styles.ledgerAmountWrap}>
                  <Text style={styles.ledgerAmountValue}>{formatLedgerAmount(row.debit_total, row.currency)}</Text>
                  <Text style={styles.ledgerAmountMeta}>Cr {formatLedgerAmount(row.credit_total, row.currency)}</Text>
                </View>
              </View>
            </View>
          ))}
        </View>
      );
    }

    if (activeLedgerSection === 'pendingProposals' || activeLedgerSection === 'proposals') {
      return (
        <View style={styles.ledgerSectionRows}>
          {(rows as LedgerJournalProposalRecord[]).map((row) => (
            <View key={row.id} style={styles.ledgerRowCard}>
              <View style={styles.ledgerRowHeader}>
                <View style={styles.ledgerRowText}>
                  <Text style={styles.ledgerRowTitle}>{row.summary}</Text>
                  <Text style={styles.ledgerRowMeta}>
                    {row.provider || 'internal'}
                    {row.created_at ? ` · ${formatLedgerDate(row.created_at)}` : ''}
                    {Number.isFinite(row.confidence_score)
                      ? ` · ${(row.confidence_score * 100).toFixed(0)}% confidence`
                      : ''}
                  </Text>
                </View>
                <View style={styles.ledgerAmountWrap}>
                  <IntegrationChip label={row.status.replaceAll('_', ' ')} />
                  <Text style={styles.ledgerAmountMeta}>{formatLedgerAmount(row.gross_amount, row.currency)}</Text>
                </View>
              </View>
            </View>
          ))}
        </View>
      );
    }

    if (activeLedgerSection === 'vatPeriods') {
      return (
        <View style={styles.ledgerSectionRows}>
          {(rows as LedgerVatPeriodRecord[]).map((row) => (
            <View key={row.id} style={styles.ledgerRowCard}>
              <View style={styles.ledgerRowHeader}>
                <View style={styles.ledgerRowText}>
                  <Text style={styles.ledgerRowTitle}>
                    {formatLedgerDate(row.start_date)} to {formatLedgerDate(row.end_date)}
                  </Text>
                  <Text style={styles.ledgerRowMeta}>
                    Due {formatLedgerDate(row.due_date)} · {row.regime}
                  </Text>
                </View>
                <IntegrationChip label={row.status.replaceAll('_', ' ')} />
              </View>
            </View>
          ))}
        </View>
      );
    }

    if (activeLedgerSection === 'draftVatReturns') {
      return (
        <View style={styles.ledgerSectionRows}>
          {(rows as LedgerVatReturnRecord[]).map((row) => {
            const summary = (row.summary || {}) as { boxes?: Record<string, number> };
            const box1 = Number(summary.boxes?.['1'] ?? 0);
            const box4 = Number(summary.boxes?.['4'] ?? 0);
            const box5 = Number(summary.boxes?.['5'] ?? 0);
            return (
              <View key={row.id} style={styles.ledgerRowCard}>
                <View style={styles.ledgerRowHeader}>
                  <View style={styles.ledgerRowText}>
                    <Text style={styles.ledgerRowTitle}>VAT return {row.tax_period_id.slice(0, 8)}</Text>
                    <Text style={styles.ledgerRowMeta}>
                      Created {formatLedgerDate(row.created_at)}
                      {row.approved_at ? ` · approved ${formatLedgerDate(row.approved_at)}` : ''}
                    </Text>
                  </View>
                  <IntegrationChip label={row.status.replaceAll('_', ' ')} />
                </View>
                <View style={styles.ledgerBoxGrid}>
                  <Text style={styles.ledgerBoxText}>Box 1: {formatLedgerAmount(box1)}</Text>
                  <Text style={styles.ledgerBoxText}>Box 4: {formatLedgerAmount(box4)}</Text>
                  <Text style={styles.ledgerBoxText}>Box 5: {formatLedgerAmount(box5)}</Text>
                </View>
              </View>
            );
          })}
        </View>
      );
    }

    if (activeLedgerSection === 'sourceObjects') {
      return (
        <View style={styles.ledgerSectionRows}>
          {(rows as LedgerSourceObjectRecord[]).map((row) => (
            <View key={row.id} style={styles.ledgerRowCard}>
              <View style={styles.ledgerRowHeader}>
                <View style={styles.ledgerRowText}>
                  <Text style={styles.ledgerRowTitle}>{row.description || `${row.provider} ${row.object_type}`}</Text>
                  <Text style={styles.ledgerRowMeta}>
                    {row.provider} · {row.object_type} · {row.external_id}
                  </Text>
                </View>
                <View style={styles.ledgerAmountWrap}>
                  <Text style={styles.ledgerAmountValue}>{formatLedgerAmount(row.amount, row.currency)}</Text>
                  <Text style={styles.ledgerAmountMeta}>
                    Seen {formatLedgerDate(row.observed_at || row.provider_updated_at)}
                  </Text>
                </View>
              </View>
            </View>
          ))}
        </View>
      );
    }

    return null;
  };

  const renderLedgerCard = () => {
    const connection = ledgerOverview?.connection;
    const summary = ledgerOverview?.summary;
    const isConnected = Boolean(connection?.enabled);
    const status = isConnected
      ? { label: 'Connected', dotColor: colors.success }
      : { label: 'Disconnected', dotColor: colors.mutedForeground };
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
      <View style={[styles.integrationProviderCard, isConnected && styles.integrationProviderCardCurrent]}>
        <View style={styles.integrationProviderTopRow}>
          <View style={styles.integrationLogoWrap}>
            <ProviderLogo provider="stimulir_ledger" />
          </View>
          <View style={styles.integrationProviderMain}>
            <View style={styles.integrationProviderTitleRow}>
              <Text style={styles.integrationProviderName}>Stimulir Ledger</Text>
              <View style={[styles.integrationStatusDot, { backgroundColor: status.dotColor }]} />
              <View style={styles.integrationPreviewBadge}>
                <Text style={styles.integrationPreviewBadgeText}>Internal</Text>
              </View>
            </View>
            <Text style={styles.integrationProviderBlurb}>
              Internal chart of accounts, VAT workflow, journal proposals, and ledger reporting.
            </Text>
            {isConnected && connection?.connected_at ? (
              <Text style={styles.integrationSubtleText}>
                Connected {new Date(connection.connected_at).toLocaleDateString()}
              </Text>
            ) : null}
          </View>
        </View>

        <View style={styles.integrationChipRow}>
          <IntegrationChip label="finance" />
          <IntegrationChip label="source: stimulir" />
          <IntegrationChip label="business scope" />
          <IntegrationChip label={status.label} />
          {isConnected && summary?.last_posted_at ? (
            <IntegrationChip
              label={`Last journal ${new Date(summary.last_posted_at).toLocaleDateString()}`}
              icon="clock"
            />
          ) : null}
        </View>

        <View style={styles.integrationActionsWrap}>
          {isConnected ? (
            <>
              <TouchableOpacity
                style={[styles.integrationActionBtn, styles.integrationActionBtnGhost]}
                onPress={() => setLedgerExpanded((current) => !current)}
                disabled={togglingLedgerConnection}
              >
                <Text style={styles.integrationActionGhostText}>{ledgerExpanded ? 'Hide details' : 'Details'}</Text>
                <Icon
                  name={ledgerExpanded ? 'chevron-down' : 'chevron-right'}
                  size={13}
                  color={colors.foreground}
                />
              </TouchableOpacity>
              <TouchableOpacity
                style={[styles.integrationActionBtn, styles.integrationActionBtnGhost]}
                onPress={() => void handleDisconnectLedger()}
                disabled={togglingLedgerConnection}
              >
                <Icon name="link-off" size={13} color={colors.mutedForeground} />
                <Text style={styles.integrationActionGhostText}>
                  {togglingLedgerConnection ? 'Disconnecting…' : 'Disconnect'}
                </Text>
              </TouchableOpacity>
            </>
          ) : (
            <TouchableOpacity
              style={[styles.integrationActionBtn, styles.integrationActionBtnPrimary]}
              onPress={() => void handleConnectLedger()}
              disabled={togglingLedgerConnection}
            >
              <Text style={styles.integrationActionPrimaryText}>
                {togglingLedgerConnection ? 'Connecting…' : 'Connect'}
              </Text>
            </TouchableOpacity>
          )}
        </View>

        {isConnected && ledgerExpanded ? (
          <View style={styles.ledgerDetailsWrap}>
            <View style={styles.ledgerMetricGrid}>
              {metrics.map((metric) => (
                <TouchableOpacity
                  key={metric.key}
                  style={[
                    styles.ledgerMetricTile,
                    activeLedgerSection === metric.key && styles.ledgerMetricTileActive,
                  ]}
                  onPress={() => void handleOpenLedgerSection(metric.key)}
                >
                  <View style={styles.ledgerMetricHeader}>
                    <Text style={styles.ledgerMetricLabel}>{metric.label}</Text>
                    <Icon
                      name={activeLedgerSection === metric.key ? 'chevron-down' : 'chevron-right'}
                      size={13}
                      color={colors.mutedForeground}
                    />
                  </View>
                  <Text style={styles.ledgerMetricValue}>{metric.value}</Text>
                </TouchableOpacity>
              ))}
            </View>

            <View style={styles.ledgerStatusNote}>
              <Text style={styles.tabPlaceholderBody}>
                Ledger is active for this business. External accounting providers stay visible for reference, but new accounting connections are locked until you disconnect Stimulir Ledger.
              </Text>
            </View>

            {activeLedgerSection ? (
              <View style={styles.ledgerSectionCard}>
                <View style={styles.ledgerSectionHeader}>
                  <View style={styles.ledgerSectionHeaderText}>
                    <Text style={styles.inlineSectionTitle}>{LEDGER_SECTION_META[activeLedgerSection].title}</Text>
                    <Text style={styles.tabPlaceholderBody}>
                      {activeLedgerSection === 'liquiditySources'
                        ? 'Discover linked bank and Stripe sources, then map them onto ledger cash and clearing accounts.'
                        : 'Seeded ledger records for this business profile.'}
                    </Text>
                  </View>
                  <View style={styles.ledgerSectionHeaderActions}>
                    {activeLedgerSection === 'liquiditySources' ? (
                      <TouchableOpacity
                        style={[styles.integrationActionBtn, styles.integrationActionBtnGhost]}
                        onPress={() => void handleImportLiquiditySources()}
                        disabled={importingLiquiditySources}
                      >
                        <Text style={styles.integrationActionGhostText}>
                          {importingLiquiditySources ? 'Importing…' : 'Import sources'}
                        </Text>
                      </TouchableOpacity>
                    ) : null}
                    <TouchableOpacity
                      style={[styles.integrationActionBtn, styles.integrationActionBtnGhost]}
                      onPress={() => void loadLedgerSection(activeLedgerSection, true)}
                      disabled={loadingLedgerSection}
                    >
                      <Icon name="refresh-cw" size={13} color={colors.foreground} />
                      <Text style={styles.integrationActionGhostText}>Refresh</Text>
                    </TouchableOpacity>
                  </View>
                </View>
                {renderLedgerSectionContent()}
              </View>
            ) : null}
          </View>
        ) : null}
      </View>
    );
  };

  const mcpStatusLabel = (row?: EngineeringIntegrationConfig | null) => {
    if (isMcpConnectedRow(row)) return 'Connected';
    if (row?.last_error) return 'Error';
    return 'Not connected';
  };

  const validateMcpProvider = async (provider: McpProvider) => {
    if (!profile?.id || fixturesEnabled) return;
    try {
      await validateEngineeringIntegration({ businessProfileId: profile.id, provider });
      await loadMcpIntegrationData();
      Alert.alert('Validation complete', 'Connection validated successfully.');
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Validation failed';
      Alert.alert('Validation failed', message);
      await loadMcpIntegrationData();
    }
  };

  const disconnectMcpProvider = async (provider: McpProvider) => {
    if (!profile?.id || fixturesEnabled) return;
    try {
      await disconnectEngineeringIntegration({
        businessProfileId: profile.id,
        provider,
      });
      await loadMcpIntegrationData();
      Alert.alert('Disconnected', 'MCP integration disconnected.');
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Disconnect failed';
      Alert.alert('Disconnect failed', message);
    }
  };

  const connectMcpProvider = async (provider: McpProvider) => {
    if (!profile?.id || fixturesEnabled) return;
    try {
      const start = await startEngineeringOAuth({ businessProfileId: profile.id, provider });
      await openInAppAuthUrl(start.auth_url);
      const rows = await loadMcpIntegrationData();
      if (isMcpConnectedRow(rows?.[provider])) {
        Alert.alert('Connected', 'Integration connected. Status refreshed.');
      } else {
        Alert.alert('OAuth complete', 'Returned to the app. Status refreshed; tap Verify if still pending.');
      }
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Failed to start OAuth';
      Alert.alert('Connect failed', message);
    }
  };

  const syncLinearMcp = async () => {
    if (!profile?.id || fixturesEnabled) return;
    setSyncingLinear(true);
    try {
      const result = await syncEngineeringLinear(profile.id);
      Alert.alert('Linear synced', `Synced ${result.synced} issue${result.synced === 1 ? '' : 's'}.`);
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Linear sync failed';
      Alert.alert('Sync failed', message);
    } finally {
      setSyncingLinear(false);
    }
  };

  const normalizedMemberRole = String(currentMemberRole || '').toLowerCase();
  const canManageAiWorkspaces = normalizedMemberRole === 'owner';
  const ownerManagedAiWorkspaces = (aiWorkspaceAccess?.workspaces || []).filter((row) =>
    Boolean(row.business_admin_toggleable)
  );
  const ownerManagedAiFeatures = (aiWorkspaceAccess?.features || []).filter((row) =>
    Boolean(row.business_admin_toggleable)
  );
  const workspaceAuditFeature = getWorkspaceAuditFeature(aiWorkspaceAccess);
  const isWorkspaceAuditAccessible = workspaceAuditFeature ? workspaceAuditFeature.accessible : true;
  const canEditAuditSettings =
    normalizedMemberRole === 'owner' ||
    normalizedMemberRole === 'accountant' ||
    normalizedMemberRole === 'admin';
  const auditControlsDisabled =
    isCreating || loadingAuditSettings || loadingAiWorkspaceAccess || !canEditAuditSettings || !isWorkspaceAuditAccessible;
  const workspaceAuditHint =
    !workspaceAuditFeature || isWorkspaceAuditAccessible
      ? null
      : !workspaceAuditFeature.platform_enabled
        ? 'Workspace audit is disabled by Overlord.'
        : !workspaceAuditFeature.business_enabled
          ? 'Workspace audit is disabled for this business.'
          : workspaceAuditFeature.superadmin_only
            ? 'Workspace audit is currently restricted to superadmin.'
            : 'Workspace audit is not available for this business.';

  const submitDisabled = !name.trim() || saving;
  const workflowControlsDisabled = saving;

  const save = async () => {
    if (!name.trim()) return;
    if (!isCreating && !profile?.id) {
      Alert.alert('Unable to edit profile', 'No profile was selected for editing.');
      return;
    }
    setSaving(true);
    try {
      const payload: BusinessProfileMutation = {
        name: name.trim(),
        industry: industry || null,
        metadata: {
          ...(profile?.metadata || {}),
          size: companySize || null,
          location: location || null,
        },
        vendor_patterns: ((profile?.vendor_patterns as Record<string, unknown>) || {}),
        approval_workflows: {
          ...((profile?.approval_workflows as Record<string, unknown>) || {}),
          threshold: Number(approvalThreshold || '0') || 0,
          requires_approval: requiresApproval,
          requires_mfa: requiresMfa,
          govern_mode_enabled: governModeEnabled,
        },
      };

      let next: BusinessProfile;
      if (fixturesEnabled) {
        next = {
          id: profile?.id || `fixture-${Date.now()}`,
          name: payload.name,
          industry: payload.industry,
          metadata: payload.metadata,
          vendor_patterns: payload.vendor_patterns,
          approval_workflows: payload.approval_workflows,
          created_at: profile?.created_at || new Date().toISOString(),
          updated_at: new Date().toISOString(),
          version: (profile?.version || 0) + 1,
        };
      } else if (isCreating) {
        next = await createBusinessProfile({
          ...payload,
          vendor_patterns: {},
          approval_workflows: payload.approval_workflows,
        });
      } else {
        const profileId = profile?.id;
        if (!profileId) {
          throw new Error('No profile id provided');
        }
        next = await updateBusinessProfile(profileId, payload);
      }

      if (!fixturesEnabled && !isCreating && profile?.id && auditSettingsDirty && canEditAuditSettings) {
        const auditPayload: BusinessAuditSettingsMutation = {
          finance_mode: auditSettings.finance_mode === 'retro_video' ? 'retro_video' : 'timeline',
          growth_mode: auditSettings.growth_mode === 'retro_video' ? 'retro_video' : 'timeline',
        };
        await updateBusinessAuditSettings(profile.id, auditPayload);
      }

      await onSaved(next);
      onClose();
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Unable to save profile';
      Alert.alert(isCreating ? 'Create failed' : 'Save failed', message);
    } finally {
      setSaving(false);
    }
  };

  const inviteMember = async () => {
    if (!profile?.id || !inviteEmail.trim()) return;
    if (fixturesEnabled) {
      Alert.alert('Fixture mode', 'Member invites are disabled in fixture mode.');
      return;
    }
    try {
      await addBusinessProfileMember(profile.id, {
        email: inviteEmail.trim(),
        role: inviteRole,
      });
      setInviteEmail('');
      const rows = await fetchBusinessProfileMembers(profile.id);
      setMembers(rows || []);
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Unable to invite member';
      Alert.alert('Invite failed', message);
    }
  };

  const removeMember = async (memberId: string) => {
    if (!profile?.id) return;
    if (fixturesEnabled) return;
    try {
      await removeBusinessProfileMember(profile.id, memberId);
      const rows = await fetchBusinessProfileMembers(profile.id);
      setMembers(rows || []);
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Unable to remove member';
      Alert.alert('Remove failed', message);
    }
  };

  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={onClose}>
      <View style={styles.modalBackdrop}>
        <Pressable style={styles.modalDismissLayer} onPress={onClose} />
        <KeyboardAvoidingView
          behavior={Platform.OS === 'ios' ? 'padding' : undefined}
          style={styles.modalKeyboardWrap}
        >
        <View style={styles.editorCard}>
          <View style={styles.editorHeader}>
            <View style={styles.editorHeaderLeft}>
              <View style={styles.editorIconWrap}>
                <Icon name="building-2" size={16} color={colors.primary} strokeWidth={1.75} />
              </View>
              <View>
                <Text style={styles.editorTitle}>
                  {isCreating ? 'Create Business Profile' : 'Edit Business Profile'}
                </Text>
              </View>
            </View>

            <TouchableOpacity style={styles.editorCloseBtn} onPress={onClose}>
              <Icon name="x" size={16} color={colors.mutedForeground} />
            </TouchableOpacity>
          </View>

          <View style={styles.editorTabsWrap}>
            <ScrollView horizontal showsHorizontalScrollIndicator={false}>
              <View style={styles.editorTabsRow}>
                {tabs.map((tab) => {
                  const active = activeTab === tab.key;
                  return (
                    <TouchableOpacity
                      key={tab.key}
                      style={[styles.editorTabBtn, active && styles.editorTabBtnActive]}
                      onPress={() => setActiveTab(tab.key)}
                    >
                      <Icon
                        name={tab.icon}
                        size={12}
                        color={active ? colors.foreground : colors.mutedForeground}
                        strokeWidth={1.8}
                      />
                      <Text style={[styles.editorTabText, active && styles.editorTabTextActive]}>
                        {tab.label}
                      </Text>
                    </TouchableOpacity>
                  );
                })}
              </View>
            </ScrollView>
          </View>

          <ScrollView
            contentContainerStyle={styles.editorBody}
            keyboardShouldPersistTaps="handled"
            keyboardDismissMode={Platform.OS === 'ios' ? 'interactive' : 'on-drag'}
          >
            {activeTab === 'general' ? (
              <>
                <View style={styles.fieldGroup}>
                  <Text style={styles.fieldLabel}>Business Name *</Text>
                  <TextInput
                    value={name}
                    onChangeText={setName}
                    placeholder="Enter business name"
                    placeholderTextColor={colors.mutedForeground}
                    style={styles.input}
                  />
                </View>

                <View style={styles.fieldGroup}>
                  <Text style={styles.fieldLabel}>Industry</Text>
                  <TouchableOpacity style={styles.selectField} onPress={() => setOptionPicker('industry')}>
                    <Text style={[styles.selectText, !industry && styles.selectPlaceholder]}>
                      {industry || 'Select industry'}
                    </Text>
                    <Icon name="chevron-down" size={16} color={colors.mutedForeground} />
                  </TouchableOpacity>
                </View>

                <View style={styles.doubleFieldRow}>
                  <View style={[styles.fieldGroup, styles.halfField]}>
                    <Text style={styles.fieldLabel}>Company Size</Text>
                    <TouchableOpacity style={styles.selectField} onPress={() => setOptionPicker('size')}>
                      <Text style={[styles.selectText, !companySize && styles.selectPlaceholder]}>
                        {companySize || 'Select size'}
                      </Text>
                      <Icon name="chevron-down" size={16} color={colors.mutedForeground} />
                    </TouchableOpacity>
                  </View>

                  <View style={[styles.fieldGroup, styles.halfField]}>
                    <Text style={styles.fieldLabel}>Location</Text>
                    <TextInput
                      value={location}
                      onChangeText={setLocation}
                      placeholder="e.g., London, UK"
                      placeholderTextColor={colors.mutedForeground}
                      style={styles.input}
                    />
                  </View>
                </View>
              </>
            ) : null}

            {activeTab === 'team' ? (
              <>
                <View style={styles.inlineSection}>
                  <Text style={styles.inlineSectionTitle}>Invite Team Member</Text>
                  <View style={styles.fieldGroup}>
                    <Text style={styles.fieldLabel}>Email</Text>
                    <TextInput
                      value={inviteEmail}
                      onChangeText={setInviteEmail}
                      placeholder="name@company.com"
                      placeholderTextColor={colors.mutedForeground}
                      style={styles.input}
                      autoCapitalize="none"
                      keyboardType="email-address"
                    />
                  </View>
                  <View style={styles.fieldGroup}>
                    <Text style={styles.fieldLabel}>Role</Text>
                    <View style={styles.roleRow}>
                      {(['owner', 'accountant', 'staff', 'viewer'] as const).map((role) => {
                        const active = inviteRole === role;
                        return (
                          <TouchableOpacity
                            key={role}
                            style={[styles.rolePill, active && styles.rolePillActive]}
                            onPress={() => setInviteRole(role)}
                          >
                            <Text style={[styles.rolePillText, active && styles.rolePillTextActive]}>
                              {titleCase(role)}
                            </Text>
                          </TouchableOpacity>
                        );
                      })}
                    </View>
                  </View>
                  <TouchableOpacity
                    style={[styles.saveBtn, !inviteEmail.trim() && styles.saveBtnDisabled]}
                    onPress={() => void inviteMember()}
                    disabled={!inviteEmail.trim()}
                  >
                    <Icon name="plus" size={13} color={colors.primaryForeground} />
                    <Text style={styles.saveText}>Invite Member</Text>
                  </TouchableOpacity>
                </View>

                <View style={styles.inlineSection}>
                  <Text style={styles.inlineSectionTitle}>Current Members</Text>
                  {loadingMembers ? (
                    <Text style={styles.tabPlaceholderBody}>Loading members...</Text>
                  ) : members.length === 0 ? (
                    <Text style={styles.tabPlaceholderBody}>No members found for this profile.</Text>
                  ) : (
                    members.map((member) => (
                      <View key={member.id} style={styles.memberRow}>
                        <View style={styles.memberLeft}>
                          <View style={styles.memberAvatar}>
                            <Icon name="layers" size={12} color={colors.mutedForeground} />
                          </View>
                          <View style={styles.memberTextWrap}>
                            <Text style={styles.memberName}>{member.full_name || member.email}</Text>
                            <Text style={styles.memberMeta}>
                              {member.email} · {titleCase(member.role)}
                            </Text>
                          </View>
                        </View>
                        <TouchableOpacity
                          style={styles.memberRemoveBtn}
                          onPress={() => void removeMember(member.id)}
                        >
                          <Icon name="x" size={14} color={colors.mutedForeground} />
                        </TouchableOpacity>
                      </View>
                    ))
                  )}
                </View>
              </>
            ) : null}

            {activeTab === 'integrations' ? (
              <>
                {(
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
                ).map((slotSection) => (
                  <View key={slotSection.key} style={styles.inlineSection}>
                    <Text style={styles.inlineSectionTitle}>{slotSection.title}</Text>
                    <Text style={styles.tabPlaceholderBody}>{slotSection.description}</Text>

                    <View style={styles.integrationCardsStack}>
                      {slotSection.providers.map((provider) => {
                        const meta = BUSINESS_OPS_PROVIDER_META[provider];
                        const { isPreview, superadminOnly, providerEnabled, providerAccessible } =
                          getBusinessOpsProviderAvailability(provider);
                        const connection = getBusinessOpsIntegration(provider);
                        const conflictingConnection = getConflictingBusinessOpsIntegration(provider);
                        const status = getBusinessOpsProviderStatus(connection);
                        const availabilityLabel = !providerEnabled
                          ? 'Disabled'
                          : superadminOnly && !isOverlord
                            ? 'Superadmin only'
                            : conflictingConnection
                              ? `Using ${BUSINESS_OPS_PROVIDER_META[conflictingConnection.provider as BusinessOpsProvider]?.label || conflictingConnection.provider}`
                              : status.label;
                        const workspaceLabel =
                          connection?.external_workspace_name || connection?.external_workspace_id || null;
                        const accountLabel =
                          connection?.external_account_name || connection?.external_account_id || null;
                        const isConnecting = connectingBusinessOpsProvider === provider;
                        const canConnect =
                          currentMemberRole === 'owner' &&
                          providerAccessible &&
                          !conflictingConnection &&
                          !connection;

                        return (
                          <View
                            key={provider}
                            style={[
                              styles.integrationProviderCard,
                              connection ? styles.integrationProviderCardCurrent : null,
                            ]}
                          >
                            <View style={styles.integrationProviderTopRow}>
                              <View style={styles.integrationLogoWrap}>
                                <ProviderLogo provider={provider} />
                              </View>

                              <View style={styles.integrationProviderMain}>
                                <View style={styles.integrationProviderTitleRow}>
                                  <Text style={styles.integrationProviderName}>{meta.label}</Text>
                                  <View
                                    style={[
                                      styles.integrationStatusDot,
                                      {
                                        backgroundColor: providerAccessible
                                          ? status.dotColor
                                          : colors.mutedForeground,
                                      },
                                    ]}
                                  />
                                  {isPreview ? (
                                    <PreviewIndicator />
                                  ) : null}
                                  {superadminOnly ? (
                                    <View style={styles.integrationPreviewBadge}>
                                      <Text style={styles.integrationPreviewBadgeText}>Superadmin only</Text>
                                    </View>
                                  ) : null}
                                </View>
                                <Text style={styles.integrationProviderBlurb}>{meta.blurb}</Text>
                                {workspaceLabel ? (
                                  <Text style={styles.integrationSubtleText} numberOfLines={1}>
                                    Workspace {workspaceLabel}
                                  </Text>
                                ) : null}
                                {accountLabel ? (
                                  <Text style={styles.integrationSubtleText} numberOfLines={1}>
                                    Authorised as {accountLabel}
                                  </Text>
                                ) : null}
                              </View>
                            </View>

                            <View style={styles.integrationChipRow}>
                              <IntegrationChip label={meta.slotLabel} />
                              <IntegrationChip label="source: finance_oauth" />
                              <IntegrationChip label="business scope" />
                              <IntegrationChip label={availabilityLabel} />
                            </View>

                            {connection?.connected_at ? (
                              <View style={styles.integrationMetaRow}>
                                <Icon name="clock" size={12} color={colors.mutedForeground} />
                                <Text style={styles.integrationMetaText}>
                                  Connected {new Date(connection.connected_at).toLocaleDateString()}
                                </Text>
                              </View>
                            ) : null}
                            {connection?.last_validated_at ? (
                              <View style={styles.integrationMetaRow}>
                                <Icon name="refresh-cw" size={12} color={colors.mutedForeground} />
                                <Text style={styles.integrationMetaText}>
                                  Validated {new Date(connection.last_validated_at).toLocaleDateString()}
                                </Text>
                              </View>
                            ) : null}
                            {connection?.last_error ? (
                              <View style={styles.integrationMetaRow}>
                                <Icon name="x" size={12} color={colors.reject} />
                                <Text style={[styles.integrationMetaText, styles.integrationMetaTextDanger]}>
                                  {connection.last_error}
                                </Text>
                              </View>
                            ) : null}

                            <View style={styles.integrationActionsWrap}>
                              {connection ? (
                                <TouchableOpacity
                                  style={[styles.integrationActionBtn, styles.integrationActionBtnGhost]}
                                  onPress={() => void disconnectBusinessOpsProvider(provider, connection)}
                                  disabled={isConnecting}
                                >
                                  <Icon name="link-off" size={13} color={colors.mutedForeground} />
                                  <Text style={styles.integrationActionGhostText}>
                                    {isConnecting ? 'Disconnecting…' : 'Disconnect'}
                                  </Text>
                                </TouchableOpacity>
                              ) : canConnect ? (
                                <TouchableOpacity
                                  style={[styles.integrationActionBtn, styles.integrationActionBtnPrimary]}
                                  onPress={() => void connectBusinessOpsProvider(provider)}
                                  disabled={isConnecting}
                                >
                                  <Text style={styles.integrationActionPrimaryText}>
                                    {isConnecting ? 'Connecting…' : 'Connect'}
                                  </Text>
                                </TouchableOpacity>
                              ) : (
                                <TouchableOpacity
                                  style={[styles.integrationActionBtn, styles.integrationActionBtnDisabled]}
                                  disabled
                                >
                                  <Text style={styles.integrationActionDisabledText}>
                                    {currentMemberRole !== 'owner'
                                      ? 'Owner only'
                                      : availabilityLabel}
                                  </Text>
                                </TouchableOpacity>
                              )}
                            </View>
                          </View>
                        );
                      })}
                    </View>
                  </View>
                ))}

                <View style={styles.inlineSection}>
                  <Text style={styles.inlineSectionTitle}>Accounting Integrations</Text>
                  <Text style={styles.tabPlaceholderBody}>
                    Your accounting connection powers your workflows, and Stimulir Ledger augments your existing setup when enabled.
                  </Text>

                  <View style={styles.integrationCardsStack}>
                    {renderLedgerCard()}
                    {loadingIntegrations ? (
                      <Text style={styles.tabPlaceholderBody}>Loading integrations...</Text>
                    ) : (
                      <>
                      {accountingProviders.map((provider) => {
                        const providerIntegrations = getProviderIntegrations(provider.key);
                        const providerIntegration = providerIntegrations[0] || null;
                        const isCurrent = providerIntegrations.length > 0;
                        const isPreview = Boolean(provider.is_preview);
                        const superadminOnly = Boolean(provider.superadmin_only);
                        const canUseProvider = !superadminOnly || isOverlord;
                        const providerEnabled = Boolean(provider.available) && canUseProvider;
                        const ledgerConnected = Boolean(ledgerOverview?.connection?.enabled);
                        const ledgerLocksProvider = ledgerConnected;
                        const lockedByActiveAccountingProvider =
                          !isCurrent &&
                          Boolean(activeExternalAccountingProvider && activeExternalAccountingProvider.key !== provider.key);
                        const status = providerEnabled
                          ? ledgerLocksProvider && !providerIntegration
                            ? { label: 'Managed by Ledger', dotColor: colors.primary }
                            : lockedByActiveAccountingProvider
                              ? {
                                  label: `Using ${activeExternalAccountingProvider?.display_name || 'another provider'}`,
                                  dotColor: colors.primary,
                                }
                              : getAccountingProviderStatus(providerIntegrations)
                          : {
                              label: superadminOnly && !isOverlord ? 'Superadmin only' : 'Disabled',
                              dotColor: colors.mutedForeground,
                            };
                        const providerSource = provider.source || 'accountingcli';
                        const canConnect = Boolean(
                          providerEnabled &&
                          !ledgerLocksProvider &&
                          !lockedByActiveAccountingProvider &&
                          !providerIntegration
                        );
                        const canSync = Boolean(providerIntegration?.status === 'active' && !ledgerLocksProvider);
                        const ownerEmail = String(providerIntegration?.owner_email || '').trim();

                        return (
                          <View
                            key={provider.key}
                            style={[
                              styles.integrationProviderCard,
                              isCurrent && styles.integrationProviderCardCurrent,
                            ]}
                          >
                            <View style={styles.integrationProviderTopRow}>
                              <View style={styles.integrationLogoWrap}>
                                <ProviderLogo provider={provider.key} />
                              </View>

                              <View style={styles.integrationProviderMain}>
                                <View style={styles.integrationProviderTitleRow}>
                                  <Text style={styles.integrationProviderName}>{provider.display_name}</Text>
                                  <View style={[styles.integrationStatusDot, { backgroundColor: status.dotColor }]} />
                                  {isPreview ? (
                                    <PreviewIndicator />
                                  ) : null}
                                  {superadminOnly ? (
                                    <View style={styles.integrationPreviewBadge}>
                                      <Text style={styles.integrationPreviewBadgeText}>Superadmin only</Text>
                                    </View>
                                  ) : null}
                                </View>
                                <Text style={styles.integrationProviderBlurb}>
                                  {ACCOUNTING_PROVIDER_META[provider.key]?.blurb || 'Accounting integration'}
                                </Text>
                                {ownerEmail ? (
                                  <Text style={styles.integrationSubtleText} numberOfLines={1}>
                                    Connected by {ownerEmail}
                                  </Text>
                                ) : null}
                                {providerIntegration?.tenant_name ? (
                                  <Text style={styles.integrationSubtleText} numberOfLines={1}>
                                    {providerIntegration.tenant_name}
                                  </Text>
                                ) : null}
                              </View>
                            </View>

                            <View style={styles.integrationChipRow}>
                              <IntegrationChip label="finance" />
                              <IntegrationChip label={`source: ${providerSource}`} />
                              <IntegrationChip label="user scope" />
                              <IntegrationChip label={status.label} />
                            </View>

                            {providerIntegration?.connected_at ? (
                              <View style={styles.integrationMetaRow}>
                                <Icon name="clock" size={12} color={colors.mutedForeground} />
                                <Text style={styles.integrationMetaText}>
                                  Connected {new Date(providerIntegration.connected_at).toLocaleDateString()}
                                </Text>
                              </View>
                            ) : null}
                            {providerIntegration?.last_sync_at ? (
                              <View style={styles.integrationMetaRow}>
                                <Icon name="refresh-cw" size={12} color={colors.mutedForeground} />
                                <Text style={styles.integrationMetaText}>
                                  Last sync {new Date(providerIntegration.last_sync_at).toLocaleDateString()}
                                </Text>
                              </View>
                            ) : null}
                            {providerIntegration?.error_message ? (
                              <View style={styles.integrationMetaRow}>
                                <Icon name="x" size={12} color={colors.reject} />
                                <Text style={[styles.integrationMetaText, styles.integrationMetaTextDanger]}>
                                  {providerIntegration.error_message}
                                </Text>
                              </View>
                            ) : null}

                            <View style={styles.integrationActionsWrap}>
                              {isCurrent ? (
                                <>
                                  <TouchableOpacity
                                    style={[styles.integrationActionBtn, styles.integrationActionBtnGhost]}
                                    onPress={() => void syncAccountingProvider(providerIntegration!)}
                                    disabled={syncingIntegration || !canSync}
                                  >
                                    <Icon name="refresh-cw" size={13} color={colors.foreground} />
                                    <Text style={styles.integrationActionGhostText}>
                                      {syncingIntegration ? 'Syncing…' : 'Sync Now'}
                                    </Text>
                                  </TouchableOpacity>
                                  <TouchableOpacity
                                    style={[styles.integrationActionBtn, styles.integrationActionBtnGhost]}
                                    onPress={() => void disconnectAccountingProvider(providerIntegration!)}
                                    disabled={connectingIntegration}
                                  >
                                    <Icon name="link-off" size={13} color={colors.mutedForeground} />
                                    <Text style={styles.integrationActionGhostText}>Disconnect</Text>
                                  </TouchableOpacity>
                                </>
                              ) : canConnect ? (
                                <TouchableOpacity
                                  style={[styles.integrationActionBtn, styles.integrationActionBtnPrimary]}
                                  onPress={() => void connectAccountingProvider(provider)}
                                  disabled={connectingIntegration}
                                >
                                  <Text style={styles.integrationActionPrimaryText}>
                                    {connectingIntegration ? 'Connecting…' : 'Connect'}
                                  </Text>
                                </TouchableOpacity>
                              ) : (
                                <TouchableOpacity
                                  style={[styles.integrationActionBtn, styles.integrationActionBtnDisabled]}
                                  disabled
                                >
                                  <Text style={styles.integrationActionDisabledText}>
                                    {superadminOnly && !isOverlord
                                      ? 'Superadmin only'
                                      : ledgerLocksProvider
                                        ? 'Managed by Ledger'
                                        : lockedByActiveAccountingProvider
                                          ? `Using ${activeExternalAccountingProvider?.display_name || 'another provider'}`
                                          : provider.available
                                            ? 'Connect'
                                            : 'Disabled'}
                                  </Text>
                                </TouchableOpacity>
                              )}
                            </View>
                          </View>
                        );
                      })}
                      </>
                    )}
                  </View>
                </View>

                <View style={styles.inlineSection}>
                  <Text style={styles.inlineSectionTitle}>Bank Integrations</Text>
                  <Text style={styles.tabPlaceholderBody}>
                    Open banking feeds for month-scoped reconciliation task creation.
                  </Text>

                  {loadingIntegrations ? (
                    <Text style={styles.tabPlaceholderBody}>Loading integrations...</Text>
                  ) : (
                    <View style={styles.integrationCardsStack}>
                      {bankProviders.map((provider) => {
                        const providerIntegrations = getProviderIntegrations(provider.key);
                        const providerIntegration = providerIntegrations[0] || null;
                        const providerIntegrationCount = providerIntegrations.length;
                        const isCurrent = providerIntegrationCount > 0;
                        const isPreview = Boolean(provider.is_preview);
                        const providerSource = provider.source || 'accountingcli';
                        const isTrueLayer = provider.key === 'truelayer' || providerSource === 'truelayer';
                        const superadminOnly = Boolean(provider.superadmin_only);
                        const canUseProvider = !superadminOnly || isOverlord;
                        const providerEnabled = Boolean(provider.available) && canUseProvider;
                        const status = providerEnabled
                          ? getAccountingProviderStatus(providerIntegrations)
                          : {
                              label: superadminOnly && !isOverlord ? 'Superadmin only' : 'Disabled',
                              dotColor: colors.mutedForeground,
                            };
                        const canConnect = Boolean(providerEnabled && (isTrueLayer || !providerIntegration));
                        const canSync = Boolean(providerIntegration?.status === 'active');
                        const ownerEmail = String(providerIntegration?.owner_email || '').trim();
                        const ownershipScope =
                          providerIntegration?.ownership_scope ||
                          provider.ownership_scope ||
                          (isTrueLayer ? 'business' : 'user');
                        const connectedAccountCount = providerIntegration?.connected_account_count;
                        const syncFrequencyValue = TRUELAYER_SYNC_OPTIONS.some(
                          (option) => option.value === providerIntegration?.sync_frequency
                        )
                          ? String(providerIntegration?.sync_frequency)
                          : 'manual';
                        const showRenewConsent =
                          isTrueLayer &&
                          Boolean(providerIntegration) &&
                          providerIntegration?.status !== 'expired' &&
                          isTrueLayerConsentExpiringSoon(providerIntegration?.consent_expires_at);

                        return (
                          <View
                            key={provider.key}
                            style={[
                              styles.integrationProviderCard,
                              isCurrent && styles.integrationProviderCardCurrent,
                              isPreview && !isCurrent && styles.integrationProviderCardPreview,
                            ]}
                          >
                            <View style={styles.integrationProviderTopRow}>
                              <View style={styles.integrationLogoWrap}>
                                <ProviderLogo provider={provider.key} />
                              </View>

                              <View style={styles.integrationProviderMain}>
                                <View style={styles.integrationProviderTitleRow}>
                                  <Text style={styles.integrationProviderName}>{provider.display_name}</Text>
                                  <View style={[styles.integrationStatusDot, { backgroundColor: status.dotColor }]} />
                                  {isPreview ? (
                                    <PreviewIndicator />
                                  ) : null}
                                  {superadminOnly ? (
                                    <View style={styles.integrationPreviewBadge}>
                                      <Text style={styles.integrationPreviewBadgeText}>Superadmin only</Text>
                                    </View>
                                  ) : null}
                                </View>
                                <Text style={styles.integrationProviderBlurb}>
                                  {ACCOUNTING_PROVIDER_META[provider.key]?.blurb || 'Bank integration'}
                                </Text>
                                {ownerEmail ? (
                                  <Text style={styles.integrationSubtleText} numberOfLines={1}>
                                    Connected by {ownerEmail}
                                  </Text>
                                ) : null}
                                {providerIntegration?.tenant_name ? (
                                  <Text style={styles.integrationSubtleText} numberOfLines={1}>
                                    {providerIntegration.tenant_name}
                                  </Text>
                                ) : null}
                              </View>
                            </View>

                            <View style={styles.integrationChipRow}>
                              <IntegrationChip label="finance" />
                              <IntegrationChip label={`source: ${providerSource}`} />
                              <IntegrationChip label={ownershipScope === 'business' ? 'business scope' : 'user scope'} />
                              <IntegrationChip label={status.label} />
                              {providerIntegrationCount > 0 ? (
                                <IntegrationChip
                                  label={`${providerIntegrationCount} connection${providerIntegrationCount === 1 ? '' : 's'}`}
                                />
                              ) : null}
                              {typeof connectedAccountCount === 'number' ? (
                                <IntegrationChip
                                  label={`${connectedAccountCount} account${connectedAccountCount === 1 ? '' : 's'}`}
                                />
                              ) : null}
                            </View>

                            {providerIntegration?.connected_at ? (
                              <View style={styles.integrationMetaRow}>
                                <Icon name="clock" size={12} color={colors.mutedForeground} />
                                <Text style={styles.integrationMetaText}>
                                  Connected {new Date(providerIntegration.connected_at).toLocaleDateString()}
                                </Text>
                              </View>
                            ) : null}
                            {providerIntegration?.last_sync_at ? (
                              <View style={styles.integrationMetaRow}>
                                <Icon name="refresh-cw" size={12} color={colors.mutedForeground} />
                                <Text style={styles.integrationMetaText}>
                                  Last sync {new Date(providerIntegration.last_sync_at).toLocaleDateString()}
                                </Text>
                              </View>
                            ) : null}
                            {providerIntegration?.consent_expires_at ? (
                              <View style={styles.integrationMetaRow}>
                                <Icon name="clock" size={12} color={colors.mutedForeground} />
                                <Text style={styles.integrationMetaText}>
                                  Consent until {new Date(providerIntegration.consent_expires_at).toLocaleDateString()}
                                </Text>
                              </View>
                            ) : null}
                            {providerIntegration?.error_message ? (
                              <View style={styles.integrationMetaRow}>
                                <Icon name="x" size={12} color={colors.reject} />
                                <Text style={[styles.integrationMetaText, styles.integrationMetaTextDanger]}>
                                  {providerIntegration.error_message}
                                </Text>
                              </View>
                            ) : null}

                            {isCurrent && isTrueLayer && providerIntegration ? (
                              <View style={styles.integrationScheduleWrap}>
                                <Text style={styles.integrationScheduleLabel}>Feed sync schedule</Text>
                                <View style={styles.integrationScheduleOptions}>
                                  {TRUELAYER_SYNC_OPTIONS.map((option) => {
                                    const active = syncFrequencyValue === option.value;
                                    const disabled =
                                      updatingSyncIntegrationId === providerIntegration.id || connectingIntegration;
                                    return (
                                      <TouchableOpacity
                                        key={option.value}
                                        style={[
                                          styles.integrationScheduleOption,
                                          active && styles.integrationScheduleOptionActive,
                                          disabled && styles.integrationScheduleOptionDisabled,
                                        ]}
                                        onPress={() =>
                                          void updateIntegrationSyncFrequency(
                                            providerIntegration,
                                            option.value
                                          )
                                        }
                                        disabled={disabled}
                                      >
                                        <Text
                                          style={[
                                            styles.integrationScheduleOptionText,
                                            active && styles.integrationScheduleOptionTextActive,
                                          ]}
                                        >
                                          {option.label}
                                        </Text>
                                      </TouchableOpacity>
                                    );
                                  })}
                                </View>
                              </View>
                            ) : null}

                            <View style={styles.integrationActionsWrap}>
                              {isCurrent ? (
                                <>
                                  {isTrueLayer ? (
                                    <TouchableOpacity
                                      style={[styles.integrationActionBtn, styles.integrationActionBtnPrimary]}
                                      onPress={() => void connectAccountingProvider(provider)}
                                      disabled={connectingIntegration}
                                    >
                                      <Text style={styles.integrationActionPrimaryText}>
                                        {connectingIntegration
                                          ? providerIntegration?.status === 'expired'
                                            ? 'Reconnecting…'
                                            : 'Connecting…'
                                          : providerIntegration?.status === 'expired'
                                            ? 'Reconnect bank'
                                            : 'Add bank'}
                                      </Text>
                                    </TouchableOpacity>
                                  ) : null}
                                  {showRenewConsent ? (
                                    <TouchableOpacity
                                      style={[styles.integrationActionBtn, styles.integrationActionBtnGhost]}
                                      onPress={() => {
                                        if (!providerIntegration) return;
                                        void renewTrueLayerConsent(provider, providerIntegration);
                                      }}
                                      disabled={connectingIntegration}
                                    >
                                      <Text style={styles.integrationActionGhostText}>Renew consent</Text>
                                    </TouchableOpacity>
                                  ) : null}
                                  <TouchableOpacity
                                    style={[styles.integrationActionBtn, styles.integrationActionBtnGhost]}
                                    onPress={() => void syncAccountingProvider(providerIntegration!)}
                                    disabled={syncingIntegration || !canSync}
                                  >
                                    <Icon name="refresh-cw" size={13} color={colors.foreground} />
                                    <Text style={styles.integrationActionGhostText}>
                                      {syncingIntegration ? 'Syncing…' : `Sync ${currentMonthKey}`}
                                    </Text>
                                  </TouchableOpacity>
                                  <TouchableOpacity
                                    style={[styles.integrationActionBtn, styles.integrationActionBtnGhost]}
                                    onPress={() => void disconnectAccountingProvider(providerIntegration!)}
                                    disabled={connectingIntegration}
                                  >
                                    <Icon name="link-off" size={13} color={colors.mutedForeground} />
                                    <Text style={styles.integrationActionGhostText}>Disconnect</Text>
                                  </TouchableOpacity>
                                </>
                              ) : canConnect ? (
                                <TouchableOpacity
                                  style={[styles.integrationActionBtn, styles.integrationActionBtnPrimary]}
                                  onPress={() => void connectAccountingProvider(provider)}
                                  disabled={connectingIntegration}
                                >
                                  <Text style={styles.integrationActionPrimaryText}>
                                    {connectingIntegration ? 'Connecting…' : 'Add bank'}
                                  </Text>
                                </TouchableOpacity>
                              ) : (
                                <TouchableOpacity
                                  style={[styles.integrationActionBtn, styles.integrationActionBtnDisabled]}
                                  disabled
                                >
                                  <Text style={styles.integrationActionDisabledText}>
                                    {superadminOnly && !isOverlord ? 'Superadmin only' : provider.available ? 'Connect' : 'Disabled'}
                                  </Text>
                                </TouchableOpacity>
                              )}
                            </View>
                          </View>
                        );
                      })}
                    </View>
                  )}
                </View>

                <View style={styles.inlineSection}>
                  <Text style={styles.inlineSectionTitle}>Mail Integrations</Text>
                  <Text style={styles.tabPlaceholderBody}>
                    Provider availability and preview labels are inherited from Overlord platform toggles.
                  </Text>

                  <View style={styles.integrationCardsStack}>
                    {(['gmail', 'outlook'] as const).map((providerKey) => {
                      const meta = MAIL_PROVIDER_META[providerKey];
                      const providerToggle = platformProviderToggles[providerKey];
                      const providerInfo = providerInfoByKey.get(providerKey);
                      const isPreview = providerToggle?.is_preview ?? providerInfo?.is_preview ?? meta.preview;
                      const superadminOnly = Boolean(providerToggle?.superadmin_only ?? providerInfo?.superadmin_only);
                      const providerEnabled = providerToggle?.enabled ?? providerInfo?.platform_enabled ?? (providerKey === 'gmail');
                      const mailStatus = mailStatuses[providerKey] || {
                        status: 'not_connected',
                        connected_email: null,
                        owner_user_id: null,
                        ownership_scope: 'user',
                      };
                      const ownerUserId = String(mailStatus.owner_user_id || '').trim();
                      const ownerEmail = String(mailStatus.owner_email || '').trim().toLowerCase();
                      const connectedEmail = String(mailStatus.connected_email || '').trim().toLowerCase();
                      const currentUserId = String(user?.id || '').trim();
                      const currentUserEmail = String(user?.email || '').trim().toLowerCase();
                      const ownerMatchesCurrentUser = ownerUserId
                        ? Boolean(
                            (currentUserId && ownerUserId === currentUserId) ||
                            (currentUserEmail &&
                              ((ownerEmail && ownerEmail === currentUserEmail) ||
                                (connectedEmail && connectedEmail === currentUserEmail)))
                          )
                        : true;
                      const isConnected =
                        providerEnabled &&
                        mailStatus.status === 'connected' &&
                        (mailStatus.ownership_scope || 'user') === 'user' &&
                        ownerMatchesCurrentUser;
                      const isConnectingMail = connectingMailProvider === providerKey;
                      return (
                        <View
                          key={providerKey}
                          style={[
                            styles.integrationProviderCard,
                            isPreview ? styles.integrationProviderCardPreview : null,
                          ]}
                        >
                          <View style={styles.integrationProviderTopRow}>
                            <View style={styles.integrationLogoWrap}>
                              <ProviderLogo provider={providerKey} />
                            </View>
                            <View style={styles.integrationProviderMain}>
                          <View style={styles.integrationProviderTitleRow}>
                                <Text style={styles.integrationProviderName}>{meta.label}</Text>
                                <View
                                  style={[
                                    styles.integrationStatusDot,
                                    {
                                      backgroundColor: isPreview
                                        ? colors.mutedForeground
                                        : isConnected
                                          ? colors.success
                                          : colors.mutedForeground,
                                    },
                                  ]}
                                />
                                {isPreview ? (
                                  <PreviewIndicator />
                                ) : null}
                                {superadminOnly ? (
                                  <View style={styles.integrationPreviewBadge}>
                                    <Text style={styles.integrationPreviewBadgeText}>Superadmin only</Text>
                                  </View>
                                ) : null}
                              </View>
                              <Text style={styles.integrationProviderBlurb}>{meta.blurb}</Text>
                            </View>
                          </View>

                          <View style={styles.integrationChipRow}>
                            <IntegrationChip label="mail" />
                            <IntegrationChip label="source: mailcli" />
                            <IntegrationChip label={!providerEnabled ? 'Disabled' : isConnected ? 'Connected' : 'Not connected'} />
                          </View>
                          {!isPreview && isConnected && mailStatus.connected_email ? (
                            <View style={styles.integrationMetaRow}>
                              <Icon name="clock" size={12} color={colors.mutedForeground} />
                              <Text style={styles.integrationMetaText}>{mailStatus.connected_email}</Text>
                            </View>
                          ) : null}

                          <View style={styles.integrationActionsWrap}>
                            {!providerEnabled ? (
                              <TouchableOpacity style={[styles.integrationActionBtn, styles.integrationActionBtnDisabled]} disabled>
                                <Text style={styles.integrationActionDisabledText}>Disabled</Text>
                              </TouchableOpacity>
                            ) : superadminOnly && !isOverlord ? (
                              <TouchableOpacity style={[styles.integrationActionBtn, styles.integrationActionBtnDisabled]} disabled>
                                <Text style={styles.integrationActionDisabledText}>Superadmin only</Text>
                              </TouchableOpacity>
                            ) : isConnected ? (
                              <TouchableOpacity
                                style={[styles.integrationActionBtn, styles.integrationActionBtnGhost]}
                                onPress={() => void disconnectMailProvider(providerKey)}
                                disabled={Boolean(connectingMailProvider)}
                              >
                                <Icon name="link-off" size={13} color={colors.mutedForeground} />
                                <Text style={styles.integrationActionGhostText}>
                                  {isConnectingMail ? 'Disconnecting…' : 'Disconnect'}
                                </Text>
                              </TouchableOpacity>
                            ) : (
                              <TouchableOpacity
                                style={[styles.integrationActionBtn, styles.integrationActionBtnPrimary]}
                                onPress={() => void connectMailProvider(providerKey)}
                                disabled={Boolean(connectingMailProvider)}
                              >
                                <Text style={styles.integrationActionPrimaryText}>
                                  {isConnectingMail ? 'Connecting…' : 'Connect'}
                                </Text>
                              </TouchableOpacity>
                            )}
                          </View>
                        </View>
                      );
                    })}
                  </View>
                </View>

                {visibleCommunicationProviders.length > 0 ? (
                  <View style={styles.inlineSection}>
                    <View style={styles.inlineSectionHeaderTextWrap}>
                      <Text style={styles.inlineSectionTitle}>Communication Integrations</Text>
                      <Text style={styles.tabPlaceholderBody}>
                        Active communication channels appear here once a session exists.
                      </Text>
                    </View>

                    <View style={styles.integrationCardsStack}>
                      {visibleCommunicationProviders.map((providerKey) => {
                      const meta = getCommunicationProviderMeta(providerKey);
                      const providerToggle = platformProviderToggles[providerKey];
                      const providerInfo = providerInfoByKey.get(providerKey);
                      const isPreview = providerToggle?.is_preview ?? providerInfo?.is_preview ?? meta.preview;
                      const superadminOnly = Boolean(providerToggle?.superadmin_only ?? providerInfo?.superadmin_only);
                      const providerEnabled = providerToggle?.enabled ?? providerInfo?.platform_enabled ?? true;
                      const sessions = communicationSessionsByProvider[providerKey] || [];
                      const latestSession = sessions[0] || null;
                      const isActiveInbox = communicationInbox?.provider === providerKey;
                      const latestUpdatedAt = latestSession?.updated_at ? new Date(latestSession.updated_at).toLocaleString() : null;
                      const latestRoute = String(((latestSession?.last_route || {}) as Record<string, unknown>).peer_id || latestSession?.session_key || '').trim();
                      const identity = getCommunicationProviderIdentity(providerKey);
                      const statusLabel = !providerEnabled
                        ? 'Disabled'
                        : superadminOnly && !isOverlord
                          ? 'Superadmin only'
                          : sessions.length > 0
                            ? `${sessions.length} active ${sessions.length === 1 ? 'session' : 'sessions'}`
                            : 'Awaiting first session';
                      return (
                        <View
                          key={providerKey}
                          style={[
                            styles.integrationProviderCard,
                            isPreview ? styles.integrationProviderCardPreview : null,
                            isActiveInbox ? styles.integrationProviderCardActive : null,
                          ]}
                        >
                          <View style={styles.integrationProviderTopRow}>
                            <View style={styles.integrationLogoWrap}>
                              <ProviderLogo provider={providerKey} />
                            </View>
                            <View style={styles.integrationProviderMain}>
                              <View style={styles.integrationProviderTitleRow}>
                                <Text style={styles.integrationProviderName}>{meta.label}</Text>
                                <View
                                  style={[
                                    styles.integrationStatusDot,
                                    {
                                      backgroundColor: providerEnabled && sessions.length > 0 ? colors.success : colors.mutedForeground,
                                    },
                                  ]}
                                />
                                {isPreview ? (
                                  <PreviewIndicator />
                                ) : null}
                                {superadminOnly ? (
                                  <View style={styles.integrationPreviewBadge}>
                                    <Text style={styles.integrationPreviewBadgeText}>Superadmin only</Text>
                                  </View>
                                ) : null}
                              </View>
                              <Text style={styles.integrationProviderBlurb}>{meta.blurb}</Text>
                              {identity.value ? (
                                <Text style={styles.integrationProviderMetaLine}>
                                  {identity.label}: {identity.value}
                                </Text>
                              ) : null}
                              {latestRoute ? (
                                <Text style={styles.integrationProviderMetaLine}>Latest route: {latestRoute}</Text>
                              ) : !providerEnabled ? null : meta.setupHint ? (
                                <Text style={styles.integrationProviderMetaLine}>Next step: {meta.setupHint}</Text>
                              ) : null}
                            </View>
                          </View>

                          <View style={styles.integrationChipRow}>
                            <IntegrationChip label="communication" />
                            <IntegrationChip label={meta.sourceLabel} />
                            <IntegrationChip label={statusLabel} />
                          </View>
                          {latestUpdatedAt ? (
                            <View style={styles.integrationMetaRow}>
                              <Icon name="clock" size={12} color={colors.mutedForeground} />
                              <Text style={styles.integrationMetaText}>{latestUpdatedAt}</Text>
                            </View>
                          ) : null}

                          <View style={styles.integrationActionsWrap}>
                            {!providerEnabled ? (
                              <TouchableOpacity style={[styles.integrationActionBtn, styles.integrationActionBtnDisabled]} disabled>
                                <Text style={styles.integrationActionDisabledText}>Disabled</Text>
                              </TouchableOpacity>
                            ) : superadminOnly && !isOverlord ? (
                              <TouchableOpacity style={[styles.integrationActionBtn, styles.integrationActionBtnDisabled]} disabled>
                                <Text style={styles.integrationActionDisabledText}>Superadmin only</Text>
                              </TouchableOpacity>
                            ) : sessions.length === 0 ? (
                              <TouchableOpacity style={[styles.integrationActionBtn, styles.integrationActionBtnDisabled]} disabled>
                                <Text style={styles.integrationActionDisabledText}>Awaiting first session</Text>
                              </TouchableOpacity>
                            ) : (
                              <TouchableOpacity
                                style={[styles.integrationActionBtn, styles.integrationActionBtnPrimary]}
                                onPress={() => void openCommunicationInbox(providerKey)}
                              >
                                <Icon name="message-square" size={13} color={colors.primaryForeground} />
                                <Text style={styles.integrationActionPrimaryText}>
                                  {isActiveInbox ? 'Inbox open' : 'Open inbox'}
                                </Text>
                              </TouchableOpacity>
                            )}
                          </View>
                        </View>
                      );
                      })}
                    </View>

                    {communicationInbox ? (
                      <View style={styles.communicationLogCard}>
                        <View style={styles.communicationLogHeader}>
                          <View style={styles.communicationLogHeaderTextWrap}>
                            <Text style={styles.integrationProviderName}>
                              {getCommunicationProviderMeta(communicationInbox.provider).label} activity log
                            </Text>
                            <Text style={styles.tabPlaceholderBody}>
                              Recent sessions and replies for this business.
                            </Text>
                          </View>
                          <TouchableOpacity
                            style={[styles.integrationActionBtn, styles.integrationActionBtnGhost]}
                            onPress={() => setCommunicationInbox(null)}
                          >
                            <Text style={styles.integrationActionGhostText}>Close</Text>
                          </TouchableOpacity>
                        </View>

                        <View style={styles.communicationSessionList}>
                          {(communicationSessionsByProvider[communicationInbox.provider] || []).map((session) => {
                            const active = communicationInbox.sessionKey === session.session_key;
                            const peerLabel = String(((session.last_route || {}) as Record<string, unknown>).peer_id || session.session_key || '').trim();
                            return (
                              <TouchableOpacity
                                key={session.session_key}
                                style={[styles.communicationSessionItem, active ? styles.communicationSessionItemActive : null]}
                                onPress={() => void selectCommunicationSession(communicationInbox.provider, session.session_key)}
                              >
                                <Text style={styles.communicationSessionPeer}>{peerLabel || session.session_key}</Text>
                                <Text style={styles.communicationSessionMeta}>Session {session.session_key}</Text>
                                <Text style={styles.communicationSessionMeta}>
                                  Updated {new Date(session.updated_at).toLocaleString()}
                                </Text>
                              </TouchableOpacity>
                            );
                          })}
                        </View>

                        <View style={styles.communicationMessageList}>
                          {loadingCommunicationMessages ? (
                            <Text style={styles.tabPlaceholderBody}>Loading conversation…</Text>
                          ) : communicationMessages.length === 0 ? (
                            <Text style={styles.tabPlaceholderBody}>No messages yet.</Text>
                          ) : (
                            communicationMessages
                              .slice()
                              .reverse()
                              .map((message) => (
                                <View
                                  key={message.id}
                                  style={[
                                    styles.communicationMessageBubble,
                                    message.direction === 'outbound' ? styles.communicationMessageBubbleOutbound : null,
                                  ]}
                                >
                                  <View style={styles.communicationMessageMetaRow}>
                                    <Text style={styles.communicationMessageMeta}>{message.direction.toUpperCase()}</Text>
                                    <Text style={styles.communicationMessageMeta}>
                                      {new Date(message.created_at).toLocaleString()}
                                    </Text>
                                  </View>
                                  <Text style={styles.communicationMessageBody}>{message.content || 'No text content'}</Text>
                                </View>
                              ))
                          )}
                        </View>

                        <View style={styles.communicationComposer}>
                          <TextInput
                            value={communicationDraft}
                            onChangeText={setCommunicationDraft}
                            placeholder={`Reply on ${getCommunicationProviderMeta(communicationInbox.provider).label}...`}
                            multiline
                            style={styles.communicationComposerInput}
                          />
                          <TouchableOpacity
                            style={[
                              styles.integrationActionBtn,
                              styles.integrationActionBtnPrimary,
                              (!communicationDraft.trim() || sendingCommunication) && styles.integrationActionBtnDisabled,
                            ]}
                            onPress={() => void sendCommunicationReply()}
                            disabled={!communicationDraft.trim() || sendingCommunication}
                          >
                            <Icon name="send" size={13} color={colors.primaryForeground} />
                            <Text style={styles.integrationActionPrimaryText}>
                              {sendingCommunication ? 'Sending…' : 'Send'}
                            </Text>
                          </TouchableOpacity>
                        </View>
                      </View>
                    ) : null}
                  </View>
                ) : null}

                {isOverlord && visibleMcpProviderItems.length > 0 ? (
                  <View style={styles.inlineSection}>
                    <Text style={styles.inlineSectionTitle}>Workspace Integrations</Text>
                    <Text style={styles.tabPlaceholderBody}>
                      Connect your own workspace accounts for Google Workspace, GitHub, Linear, and Notion in enabled workspaces.
                      Overlord users manage visibility here, but each OAuth grant belongs to the signed-in user.
                    </Text>

                    {loadingMcpIntegrations ? (
                      <Text style={styles.tabPlaceholderBody}>Loading workspace integrations...</Text>
                    ) : (
                      <View style={styles.integrationCardsStack}>
                        {visibleMcpProviderItems.map((item) => {
                          const row = mcpIntegrations[item.key];
                          const statusLabel = mcpStatusLabel(row);
                          const connected = statusLabel === 'Connected';
                          const dotColor = connected
                            ? colors.success
                            : statusLabel === 'Error'
                              ? colors.reject
                              : colors.mutedForeground;

                          return (
                            <View key={item.key} style={styles.integrationProviderCard}>
                              <View style={styles.integrationProviderTopRow}>
                                <View style={styles.integrationLogoWrap}>
                                  <McpLogo provider={item.key} />
                                </View>
                                <View style={styles.integrationProviderMain}>
                                  <View style={styles.integrationProviderTitleRow}>
                                    <Text style={styles.integrationProviderName}>{item.label}</Text>
                                    <View style={[styles.integrationStatusDot, { backgroundColor: dotColor }]} />
                                  </View>
                                  <Text style={styles.integrationProviderBlurb}>{item.blurb}</Text>
                                </View>
                              </View>

                              <View style={styles.integrationChipRow}>
                                {item.domains.map((domain) => (
                                  <IntegrationChip key={`${item.key}-${domain}`} label={domain} />
                                ))}
                              </View>

                              {row?.last_validated_at ? (
                                <View style={styles.integrationMetaRow}>
                                  <Icon name="clock" size={12} color={colors.mutedForeground} />
                                  <Text style={styles.integrationMetaText}>
                                    Validated {new Date(row.last_validated_at).toLocaleDateString()}
                                  </Text>
                                </View>
                              ) : null}
                              {row?.last_error ? (
                                <View style={styles.integrationMetaRow}>
                                  <Icon name="x" size={12} color={colors.reject} />
                                  <Text style={[styles.integrationMetaText, styles.integrationMetaTextDanger]}>
                                    {row.last_error}
                                  </Text>
                                </View>
                              ) : null}

                              <View style={styles.integrationActionsWrap}>
                                {connected ? (
                                  <>
                                    {item.key === 'linear_mcp' ? (
                                      <TouchableOpacity
                                        style={[styles.integrationActionBtn, styles.integrationActionBtnGhost]}
                                        onPress={() => void syncLinearMcp()}
                                        disabled={syncingLinear}
                                      >
                                        <Icon name="refresh-cw" size={13} color={colors.foreground} />
                                        <Text style={styles.integrationActionGhostText}>
                                          {syncingLinear ? 'Syncing…' : 'Sync Issues'}
                                        </Text>
                                      </TouchableOpacity>
                                    ) : null}

                                    <TouchableOpacity
                                      style={[styles.integrationActionBtn, styles.integrationActionBtnPrimary]}
                                      onPress={() => void validateMcpProvider(item.key)}
                                    >
                                      <Text style={styles.integrationActionPrimaryText}>Verify</Text>
                                    </TouchableOpacity>
                                    <TouchableOpacity
                                      style={[styles.integrationActionBtn, styles.integrationActionBtnGhost]}
                                      onPress={() => void disconnectMcpProvider(item.key)}
                                    >
                                      <Icon name="link-off" size={13} color={colors.mutedForeground} />
                                      <Text style={styles.integrationActionGhostText}>Disconnect</Text>
                                    </TouchableOpacity>
                                  </>
                                ) : (
                                  <TouchableOpacity
                                    style={[styles.integrationActionBtn, styles.integrationActionBtnPrimary]}
                                    onPress={() => void connectMcpProvider(item.key)}
                                  >
                                    <Text style={styles.integrationActionPrimaryText}>Connect</Text>
                                  </TouchableOpacity>
                                )}
                              </View>
                            </View>
                          );
                        })}
                      </View>
                    )}
                  </View>
                ) : null}
              </>
            ) : null}

            {activeTab === 'workflows' ? (
              <>
                <View style={styles.inlineSection}>
                  <Text style={styles.tabPlaceholderBody}>Configure approval workflows and thresholds.</Text>
                  <WorkflowToggleRow
                    title="Require MFA"
                    description="Require multi-factor authentication for users accessing this workspace."
                    value={requiresMfa}
                    disabled={workflowControlsDisabled}
                    onToggle={() => setRequiresMfa((prev) => !prev)}
                  />
                  <WorkflowToggleRow
                    title="Require Approval"
                    description="Tasks above threshold require manual approval."
                    value={requiresApproval}
                    disabled={workflowControlsDisabled}
                    onToggle={() => setRequiresApproval((prev) => !prev)}
                  />
                  <View style={styles.fieldGroup}>
                    <Text style={styles.fieldLabel}>Approval Threshold (Amount)</Text>
                    <TextInput
                      value={approvalThreshold}
                      onChangeText={setApprovalThreshold}
                      placeholder="1000"
                      placeholderTextColor={colors.mutedForeground}
                      style={styles.input}
                      keyboardType="numeric"
                    />
                  </View>
                  <WorkflowToggleRow
                    title="Enable Govern Mode"
                    description="Show the Govern workspace lane and let users manually switch between Swipe, List, and Board views."
                    value={governModeEnabled}
                    disabled={workflowControlsDisabled}
                    onToggle={() => setGovernModeEnabled((prev) => !prev)}
                  />
                </View>

                <View style={styles.inlineSection}>
                  <View style={styles.inlineSectionTitleRow}>
                    <Text style={styles.inlineSectionTitle}>Audit Mode by Workspace</Text>
                    {workspaceAuditFeature?.is_preview ? <PreviewIndicator /> : null}
                  </View>
                  <Text style={styles.tabPlaceholderBody}>
                    Choose whether new tasks default to timeline audit or retro video audit.
                  </Text>
                  {!isCreating && (loadingAuditSettings || loadingAiWorkspaceAccess) ? (
                    <Text style={styles.tabPlaceholderBody}>Loading audit settings...</Text>
                  ) : null}

                  {([
                    { key: 'finance_mode' as const, label: 'Finance' },
                    { key: 'growth_mode' as const, label: 'Growth' },
                  ]).map(({ key, label }) => {
                    return (
                      <View key={key} style={styles.auditModeRow}>
                        <Text style={styles.auditModeLabel}>{label}</Text>
                        <View style={styles.auditModeGroup}>
                          {(['timeline', 'retro_video'] as const).map((mode) => {
                            const active = auditSettings[key] === mode;
                            return (
                              <TouchableOpacity
                                key={mode}
                                style={[
                                  styles.auditModeBtn,
                                  active && styles.auditModeBtnActive,
                                  auditControlsDisabled && styles.auditModeBtnDisabled,
                                ]}
                                disabled={auditControlsDisabled}
                                onPress={() => {
                                  setAuditSettings((prev) => ({ ...prev, [key]: mode }));
                                  setAuditSettingsDirty(true);
                                }}
                              >
                                <Text style={[styles.auditModeBtnText, active && styles.auditModeBtnTextActive]}>
                                  {mode === 'timeline' ? 'Timeline' : 'Retro Video'}
                                </Text>
                              </TouchableOpacity>
                            );
                          })}
                        </View>
                      </View>
                    );
                  })}

                  {isCreating ? (
                    <Text style={styles.auditHintText}>Audit mode settings become available after creating profile.</Text>
                  ) : null}
                  {!isCreating && workspaceAuditHint ? (
                    <Text style={styles.auditHintText}>{workspaceAuditHint}</Text>
                  ) : null}
                  {!isCreating && !workspaceAuditHint && !canEditAuditSettings ? (
                    <Text style={styles.auditHintText}>Only owner/accountant can change audit mode.</Text>
                  ) : null}
                </View>

                {!isCreating ? (
                  <View style={styles.inlineSection}>
                    <Text style={styles.inlineSectionTitle}>AI Workspace Access</Text>
                    <Text style={styles.tabPlaceholderBody}>
                      Workspaces marked by Overlord for owner control can be turned on or off here for this business.
                    </Text>

                    {loadingAiWorkspaceAccess ? (
                      <Text style={styles.tabPlaceholderBody}>Loading AI access...</Text>
                    ) : ownerManagedAiWorkspaces.length > 0 ? (
                      ownerManagedAiWorkspaces.map((row) => {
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
                          <View key={row.key} style={styles.aiAccessRow}>
                            <View style={styles.rowWithActionText}>
                              <View style={styles.inlineSectionTitleRow}>
                                <Text style={styles.rowPrimaryText}>{row.label}</Text>
                                {row.is_preview ? <PreviewIndicator /> : null}
                              </View>
                              <Text style={styles.rowSecondaryText}>{statusLabel}</Text>
                            </View>
                            <TouchableOpacity
                              style={[
                                styles.aiAccessToggle,
                                row.business_enabled && styles.aiAccessToggleActive,
                                disabled && styles.aiAccessToggleDisabled,
                              ]}
                              disabled={disabled}
                              onPress={() => void handleToggleAiWorkspace(row.key, !row.business_enabled)}
                            >
                              <View
                                style={[
                                  styles.aiAccessToggleThumb,
                                  row.business_enabled && styles.aiAccessToggleThumbActive,
                                ]}
                              />
                            </TouchableOpacity>
                          </View>
                        );
                      })
                    ) : (
                      <Text style={styles.auditHintText}>No AI workspaces are currently delegated to business owners.</Text>
                    )}

                    {!canManageAiWorkspaces ? (
                      <Text style={styles.auditHintText}>Only owners can change AI workspace availability.</Text>
                    ) : null}
                  </View>
                ) : null}

                {!isCreating ? (
                  <View style={styles.inlineSection}>
                    <Text style={styles.inlineSectionTitle}>AI Feature Access</Text>
                    <Text style={styles.tabPlaceholderBody}>
                      Owner-managed workflow features can be turned on or off here for this business.
                    </Text>
                    <Text style={styles.auditHintText}>
                      Quick Validation only affects left/right swipe to approve or reject. Up/down swipe for skip and context stays available.
                    </Text>

                    {loadingAiWorkspaceAccess ? (
                      <Text style={styles.tabPlaceholderBody}>Loading AI access...</Text>
                    ) : ownerManagedAiFeatures.length > 0 ? (
                      ownerManagedAiFeatures.map((row) => {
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
                          <View key={row.key} style={styles.aiAccessRow}>
                            <View style={styles.rowWithActionText}>
                              <View style={styles.inlineSectionTitleRow}>
                                <Text style={styles.rowPrimaryText}>{row.label}</Text>
                                {row.is_preview ? <PreviewIndicator /> : null}
                              </View>
                              <Text style={styles.rowSecondaryText}>{statusLabel}</Text>
                            </View>
                            <TouchableOpacity
                              style={[
                                styles.aiAccessToggle,
                                row.business_enabled && styles.aiAccessToggleActive,
                                disabled && styles.aiAccessToggleDisabled,
                              ]}
                              disabled={disabled}
                              onPress={() => void handleToggleAiFeature(row.key, !row.business_enabled)}
                            >
                              <View
                                style={[
                                  styles.aiAccessToggleThumb,
                                  row.business_enabled && styles.aiAccessToggleThumbActive,
                                ]}
                              />
                            </TouchableOpacity>
                          </View>
                        );
                      })
                    ) : (
                      <Text style={styles.auditHintText}>No AI features are currently delegated to business owners.</Text>
                    )}

                    {!canManageAiWorkspaces ? (
                      <Text style={styles.auditHintText}>Only owners can change AI feature availability.</Text>
                    ) : null}
                  </View>
                ) : null}
              </>
            ) : null}

          </ScrollView>

          <View style={styles.editorFooter}>
            <TouchableOpacity style={styles.cancelBtn} onPress={onClose} disabled={saving}>
              <Text style={styles.cancelText}>Cancel</Text>
            </TouchableOpacity>
            <TouchableOpacity
              style={[styles.saveBtn, submitDisabled && styles.saveBtnDisabled]}
              onPress={save}
              disabled={submitDisabled}
            >
              <Icon name="file-text" size={13} color={colors.primaryForeground} />
              <Text style={[styles.saveText, submitDisabled && styles.saveTextDisabled]}>
                {saving ? (isCreating ? 'Creating...' : 'Saving...') : isCreating ? 'Create Profile' : 'Save Changes'}
              </Text>
            </TouchableOpacity>
          </View>
        </View>
        </KeyboardAvoidingView>
      </View>

      <OptionPicker
        visible={optionPicker === 'industry'}
        title="Industry"
        options={INDUSTRY_OPTIONS}
        selectedValue={industry}
        onSelect={(value) => setIndustry(value)}
        onClose={() => setOptionPicker(null)}
      />

      <OptionPicker
        visible={optionPicker === 'size'}
        title="Company Size"
        options={COMPANY_SIZE_OPTIONS}
        selectedValue={companySize}
        onSelect={(value) => setCompanySize(value)}
        onClose={() => setOptionPicker(null)}
      />

      <LedgerAccountPicker
        visible={Boolean(mappingLiquiditySource)}
        source={mappingLiquiditySource}
        options={ledgerLiquidityAccountOptions}
        saving={Boolean(mappingLiquiditySource && savingLiquiditySourceId === mappingLiquiditySource.id)}
        onSelect={(accountId) => {
          if (!mappingLiquiditySource) return;
          void handleSaveLiquidityMapping(mappingLiquiditySource, accountId);
        }}
        onClose={() => setMappingLiquiditySource(null)}
      />
    </Modal>
  );
}

function OptionPicker({
  visible,
  title,
  options,
  selectedValue,
  onSelect,
  onClose,
}: {
  visible: boolean;
  title: string;
  options: string[];
  selectedValue: string;
  onSelect: (value: string) => void;
  onClose: () => void;
}) {
  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={onClose}>
      <Pressable style={styles.optionBackdrop} onPress={onClose}>
        <Pressable style={styles.optionCard} onPress={() => undefined}>
          <View style={styles.optionHeader}>
            <Text style={styles.optionTitle}>{title}</Text>
            <TouchableOpacity style={styles.optionCloseBtn} onPress={onClose}>
              <Icon name="x" size={16} color={colors.mutedForeground} />
            </TouchableOpacity>
          </View>

          <View style={styles.optionList}>
            {options.map((option) => {
              const active = option === selectedValue;
              return (
                <TouchableOpacity
                  key={option}
                  style={[styles.optionRow, active && styles.optionRowActive]}
                  onPress={() => {
                    onSelect(option);
                    onClose();
                  }}
                >
                  <Text style={[styles.optionRowText, active && styles.optionRowTextActive]}>{option}</Text>
                  {active ? <Icon name="check" size={14} color={colors.foreground} /> : null}
                </TouchableOpacity>
              );
            })}
          </View>
        </Pressable>
      </Pressable>
    </Modal>
  );
}

function LedgerAccountPicker({
  visible,
  source,
  options,
  saving,
  onSelect,
  onClose,
}: {
  visible: boolean;
  source: LedgerLiquiditySourceRecord | null;
  options: LedgerAccountRecord[];
  saving: boolean;
  onSelect: (accountId: string) => void;
  onClose: () => void;
}) {
  if (!visible || !source) return null;

  return (
    <Modal visible transparent animationType="fade" onRequestClose={onClose}>
      <Pressable style={styles.optionBackdrop} onPress={onClose}>
        <Pressable style={styles.optionCard} onPress={(event) => event.stopPropagation()}>
          <Text style={styles.optionTitle}>Link ledger account</Text>
          <Text style={styles.optionSubtitle}>{source.display_name}</Text>
          <ScrollView style={styles.ledgerPickerList} contentContainerStyle={styles.ledgerPickerListContent}>
            {options.map((option) => {
              const active = option.id === source.mapped_account_id;
              return (
                <TouchableOpacity
                  key={option.id}
                  style={[styles.optionRow, active && styles.optionRowActive]}
                  onPress={() => onSelect(option.id)}
                  disabled={saving}
                >
                  <View style={styles.optionRowTextWrap}>
                    <Text style={[styles.optionRowText, active && styles.optionRowTextActive]}>
                      {option.code} · {option.name}
                    </Text>
                    <Text style={styles.optionRowSubtext}>
                      {option.account_type.replaceAll('_', ' ')}
                      {option.reporting_group ? ` · ${option.reporting_group}` : ''}
                    </Text>
                  </View>
                  {active ? <Icon name="check" size={14} color={colors.foreground} /> : null}
                </TouchableOpacity>
              );
            })}
          </ScrollView>
        </Pressable>
      </Pressable>
    </Modal>
  );
}

function formatLedgerDate(value?: string | null): string {
  if (!value) return '—';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return '—';
  return parsed.toLocaleDateString();
}

function formatLedgerAmount(value?: number | null, currency?: string | null): string {
  const amount = Number(value ?? 0);
  return new Intl.NumberFormat('en-GB', {
    style: 'currency',
    currency: currency || 'GBP',
    maximumFractionDigits: 2,
  }).format(amount);
}

function formatLedgerPercent(value?: number | null): string {
  const rate = Number(value ?? 0);
  const normalized = rate <= 1 ? rate * 100 : rate;
  return normalized.toFixed(2);
}

function IntegrationChip({
  label,
  icon,
  tone = 'default',
}: {
  label: string;
  icon?: 'clock' | 'refresh-cw' | 'x';
  tone?: 'default' | 'danger';
}) {
  return (
    <View
      style={[
        styles.integrationChip,
        tone === 'danger' && styles.integrationChipDanger,
      ]}
    >
      {icon ? (
        <Icon
          name={icon}
          size={11}
          color={tone === 'danger' ? colors.reject : colors.mutedForeground}
          strokeWidth={1.8}
        />
      ) : null}
      <Text
        style={[
          styles.integrationChipText,
          tone === 'danger' && styles.integrationChipTextDanger,
        ]}
        numberOfLines={1}
      >
        {label}
      </Text>
    </View>
  );
}

function ProviderLogo({ provider }: { provider: string }) {
  const [errored, setErrored] = useState(false);
  const uri = PROVIDER_LOGO_URI[provider];
  const fallback = provider.replace(/[_-]/g, ' ').slice(0, 2).toUpperCase();
  const isRaster = /\.png($|\?)/i.test(String(uri || ''));

  if (provider === 'outlook') {
    return (
      <View style={styles.integrationLogoInner}>
        <Svg width="100%" height="100%" viewBox="0 0 24 24">
          <Rect x="2" y="4" width="20" height="16" rx="2.8" fill="#0A64AD" />
          <Rect x="2" y="4" width="7.5" height="16" rx="2.8" fill="#064A8C" />
          <Rect x="10" y="8" width="10" height="8" rx="1.4" fill="#1B75D0" />
          <Path d="M10.8 9.1L15 12.1l4.2-3" fill="none" stroke="#FFFFFF" strokeWidth="1.2" strokeLinecap="round" strokeLinejoin="round" />
          <Path d="M10.8 15.1l2.7-2 1.5 1.1 1.5-1.1 2.7 2" fill="none" stroke="#FFFFFF" strokeWidth="1.2" strokeLinecap="round" strokeLinejoin="round" />
          <Path
            d="M6.1 8.2c1.5 0 2.7 1.2 2.7 3s-1.2 3-2.7 3-2.7-1.2-2.7-3 1.2-3 2.7-3Zm0 1.3c-.8 0-1.4.7-1.4 1.7s.6 1.7 1.4 1.7 1.4-.7 1.4-1.7-.6-1.7-1.4-1.7Z"
            fill="#FFFFFF"
          />
        </Svg>
      </View>
    );
  }

  if (provider === 'slack') {
    return (
      <View style={styles.integrationLogoInner}>
        <Svg width="100%" height="100%" viewBox="0 0 512 512" fill="none">
          <Path d="m110 207h97m0-97h.1v-.1" stroke="#36C5F0" strokeWidth={78} strokeLinecap="round" />
          <Path d="m305 110v97m97 0v.1h.1" stroke="#2EB67D" strokeWidth={78} strokeLinecap="round" />
          <Path d="m402 305h-97m0 97h-.1v.1" stroke="#ECB22E" strokeWidth={78} strokeLinecap="round" />
          <Path d="M110 305h.1v.1m97 0v97" stroke="#E01E5A" strokeWidth={78} strokeLinecap="round" />
        </Svg>
      </View>
    );
  }

  if (provider === 'teams') {
    return (
      <View style={styles.integrationLogoInner}>
        <Svg width="100%" height="100%" viewBox="0 0 32 32">
          <Path d="M28.65 12h-6.788L21 13.1v7.263C21 22.37 23.015 24 25.5 24s4.5-1.63 4.5-3.641V13.1a1.242 1.242 0 0 0-1.35-1.1z" fill="#5059C9" />
          <Circle cx="26" cy="8" r="3" fill="#5059C9" />
          <Path d="M10 22.755v-9.617A1.138 1.138 0 0 1 11.138 12h10.724A1.138 1.138 0 0 1 23 13.138v9.617A6.245 6.245 0 0 1 16.755 29h-.51A6.245 6.245 0 0 1 10 22.755z" fill="#7B83EB" />
          <Circle cx="17" cy="7" r="4" fill="#7B83EB" />
          <Path d="M10.125 24h4.1C15.756 24 17 23.394 17 21.846V12h-5.846C10.517 12 10 14.517 10 15.154v7.6A6.222 6.222 0 0 0 10.125 24zm6.807-13.007A1.4 1.4 0 0 0 15.6 10h-1.22a3.958 3.958 0 0 0 2.552.993z" fill="#000000" opacity={0.5} />
          <Rect x="2" y="9" width="14" height="14" rx="1.4" fill="#4B53BC" />
          <Path d="M13.49 13.154h-3.111v7.778H8.823v-7.778H5.712V11.6h7.778z" fill="#FFFFFF" />
        </Svg>
      </View>
    );
  }

  if (provider === 'telegram') {
    return (
      <View style={styles.integrationLogoInner}>
        <Svg width="100%" height="100%" viewBox="0 0 24 24">
          <Path d="M12 2a10 10 0 1 1 0 20 10 10 0 0 1 0-20Z" fill="#229ED9" />
          <Path d="M6.3 11.7 17.4 7.4c.5-.2.9.1.8.7l-1.9 8.9c-.1.5-.5.7-.9.5l-2.9-2.1-1.4 1.3c-.2.2-.3.3-.7.3l.2-3 5.5-5c.2-.2 0-.4-.3-.2l-6.8 4.3-2.9-.9c-.6-.2-.6-.6.1-.9Z" fill="#FFFFFF" />
        </Svg>
      </View>
    );
  }

  if (provider === 'whatsapp') {
    return (
      <View style={styles.integrationLogoInner}>
        <Svg width="100%" height="100%" viewBox="0 0 24 24">
          <Path fill="#25D366" d="M17.472 14.382c-.297-.149-1.758-.867-2.03-.967-.273-.099-.471-.148-.67.15-.197.297-.767.966-.94 1.164-.173.199-.347.223-.644.075-.297-.15-1.255-.463-2.39-1.475-.883-.788-1.48-1.761-1.653-2.059-.173-.297-.018-.458.13-.606.134-.133.298-.347.446-.52.149-.174.198-.298.298-.497.099-.198.05-.371-.025-.52-.075-.149-.669-1.612-.916-2.207-.242-.579-.487-.5-.669-.51-.173-.008-.371-.01-.57-.01-.198 0-.52.074-.792.372-.272.297-1.04 1.016-1.04 2.479 0 1.462 1.065 2.875 1.213 3.074.149.198 2.096 3.2 5.077 4.487.709.306 1.262.489 1.694.625.712.227 1.36.195 1.871.118.571-.085 1.758-.719 2.006-1.413.248-.694.248-1.289.173-1.413-.074-.124-.272-.198-.57-.347m-5.421 7.403h-.004a9.87 9.87 0 01-5.031-1.378l-.361-.214-3.741.982.998-3.648-.235-.374a9.86 9.86 0 01-1.51-5.26c.001-5.45 4.436-9.884 9.888-9.884 2.64 0 5.122 1.03 6.988 2.898a9.825 9.825 0 012.893 6.994c-.003 5.45-4.437 9.884-9.885 9.884" />
        </Svg>
      </View>
    );
  }

  if (provider === 'discord') {
    return (
      <View style={styles.integrationLogoInner}>
        <Svg width="100%" height="100%" viewBox="0 0 24 24">
          <Path
            fill="#5865F2"
            d="M20.317 4.37a19.79 19.79 0 0 0-4.885-1.515.074.074 0 0 0-.079.037c-.21.375-.444.864-.608 1.249a18.27 18.27 0 0 0-5.487 0 12.64 12.64 0 0 0-.617-1.249.077.077 0 0 0-.079-.037 19.74 19.74 0 0 0-4.885 1.515.07.07 0 0 0-.032.027C.533 9.046-.32 13.58.099 18.057a.082.082 0 0 0 .031.056 19.9 19.9 0 0 0 5.993 3.03.078.078 0 0 0 .084-.028 14.09 14.09 0 0 0 1.226-1.994.076.076 0 0 0-.041-.106 13.1 13.1 0 0 1-1.872-.892.077.077 0 0 1-.008-.128c.126-.095.252-.194.372-.295a.074.074 0 0 1 .077-.01c3.927 1.793 8.18 1.793 12.061 0a.074.074 0 0 1 .078.009c.12.102.246.201.373.296a.077.077 0 0 1-.006.127 12.3 12.3 0 0 1-1.873.892.077.077 0 0 0-.04.107c.36.698.772 1.363 1.225 1.993a.076.076 0 0 0 .084.028 19.87 19.87 0 0 0 6.002-3.03.077.077 0 0 0 .031-.055c.5-5.177-.838-9.674-3.549-13.66a.061.061 0 0 0-.031-.03ZM8.02 15.331c-1.183 0-2.157-1.085-2.157-2.418 0-1.333.955-2.418 2.157-2.418 1.21 0 2.176 1.095 2.157 2.418 0 1.333-.956 2.418-2.157 2.418Zm7.974 0c-1.183 0-2.157-1.085-2.157-2.418 0-1.333.955-2.418 2.157-2.418 1.21 0 2.176 1.095 2.157 2.418 0 1.333-.947 2.418-2.157 2.418Z"
          />
        </Svg>
      </View>
    );
  }

  if (!uri || errored) {
    return <Text style={styles.integrationLogoFallback}>{fallback}</Text>;
  }

  return (
    <View style={styles.integrationLogoInner}>
      {isRaster ? (
        <Image
          source={{ uri }}
          style={styles.integrationLogoImage}
          resizeMode="contain"
          onError={() => setErrored(true)}
        />
      ) : (
        <SvgUri
          uri={uri}
          width="100%"
          height="100%"
          onError={() => setErrored(true)}
        />
      )}
    </View>
  );
}

function McpLogo({ provider }: { provider: McpProvider }) {
  if (provider === 'github_mcp') {
    return (
      <Svg width={18} height={18} viewBox="0 0 24 24">
        <Path
          fill="#181717"
          d="M12 .297c-6.63 0-12 5.373-12 12 0 5.303 3.438 9.8 8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04-.015-2.04-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729.084-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776.417-1.305.76-1.605-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135-.303-.54-1.523.105-3.176 0 0 1.005-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.645 1.653.24 2.873.12 3.176.765.84 1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81 2.22 0 1.606-.015 2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5.373-12-12-12"
        />
      </Svg>
    );
  }

  if (provider === 'linear_mcp') {
    return (
      <Svg width={18} height={18} viewBox="0 0 24 24">
        <Path
          fill="#5E6AD2"
          d="M2.886 4.18A11.982 11.982 0 0 1 11.99 0C18.624 0 24 5.376 24 12.009c0 3.64-1.62 6.903-4.18 9.105L2.887 4.18ZM1.817 5.626l16.556 16.556c-.524.33-1.075.62-1.65.866L.951 7.277c.247-.575.537-1.126.866-1.65ZM.322 9.163l14.515 14.515c-.71.172-1.443.282-2.195.322L0 11.358a12 12 0 0 1 .322-2.195Zm-.17 4.862 9.823 9.824a12.02 12.02 0 0 1-9.824-9.824Z"
        />
      </Svg>
    );
  }

  if (provider === 'google_workspace') {
    return <ProviderLogo provider="google_workspace" />;
  }

  return (
    <Svg width={18} height={18} viewBox="0 0 24 24">
      <Path
        fill="#111111"
        d="M4.459 4.208c.746.606 1.026.56 2.428.466l13.215-.793c.28 0 .047-.28-.046-.326L17.86 1.968c-.42-.326-.981-.7-2.055-.607L3.01 2.295c-.466.046-.56.28-.374.466zm.793 3.08v13.904c0 .747.373 1.027 1.214.98l14.523-.84c.841-.046.935-.56.935-1.167V6.354c0-.606-.233-.933-.748-.887l-15.177.887c-.56.047-.747.327-.747.933zm14.337.745c.093.42 0 .84-.42.888l-.7.14v10.264c-.608.327-1.168.514-1.635.514-.748 0-.935-.234-1.495-.933l-4.577-7.186v6.952L12.21 19s0 .84-1.168.84l-3.222.186c-.093-.186 0-.653.327-.746l.84-.233V9.854L7.822 9.76c-.094-.42.14-1.026.793-1.073l3.456-.233 4.764 7.279v-6.44l-1.215-.139c-.093-.514.28-.887.747-.933zM1.936 1.035l13.31-.98c1.634-.14 2.055-.047 3.082.7l4.249 2.986c.7.513.934.653.934 1.213v16.378c0 1.026-.373 1.634-1.68 1.726l-15.458.934c-.98.047-1.448-.093-1.962-.747l-3.129-4.06c-.56-.747-.793-1.306-.793-1.96V2.667c0-.839.374-1.54 1.447-1.632z"
      />
    </Svg>
  );
}

function titleCase(value: string) {
  return value
    .replace(/[_-]/g, ' ')
    .split(' ')
    .filter(Boolean)
    .map((chunk) => chunk.charAt(0).toUpperCase() + chunk.slice(1))
    .join(' ');
}

function formatUpdatedDate(raw?: string) {
  if (!raw) return 'today';
  const date = new Date(raw);
  if (Number.isNaN(date.getTime())) return 'today';

  const now = new Date();
  const diff = now.getTime() - date.getTime();
  const days = Math.floor(diff / (1000 * 60 * 60 * 24));
  if (days <= 0) return 'today';
  if (days === 1) return 'yesterday';
  if (days < 7) return `${days}d ago`;
  return date.toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
}

function integrationStyleForStatus(status: string) {
  if (status === 'active') {
    return { backgroundColor: colors.successSoft, borderColor: colors.successBorder };
  }
  if (status === 'expired') {
    return { backgroundColor: colors.warningSoft, borderColor: colors.warningBorder };
  }
  if (status === 'error') {
    return { backgroundColor: colors.rejectSoft, borderColor: colors.rejectBorder };
  }
  return { backgroundColor: colors.secondarySoft, borderColor: colors.border };
}

const styles = StyleSheet.create({
  safe: {
    flex: 1,
    backgroundColor: colors.background,
  },
  header: {
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    paddingTop: spacing.sm,
    paddingBottom: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.md,
  },
  headerTextWrap: { flex: 1 },
  headerTitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 16,
    lineHeight: 20,
    fontWeight: '700',
  },
  headerSubtitle: {
    ...typography.caption,
    color: colors.mutedForeground,
    marginTop: 1,
    fontWeight: '500',
  },
  addButton: {
    width: 32,
    height: 32,
    borderRadius: 10,
    backgroundColor: colors.primary,
    alignItems: 'center',
    justifyContent: 'center',
  },

  scroll: {
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.md,
    paddingBottom: spacing.xxl * 2,
    gap: spacing.md,
  },
  searchWrap: {
    minHeight: 40,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    paddingHorizontal: spacing.md,
  },
  searchInput: {
    flex: 1,
    ...typography.body,
    color: colors.foreground,
    paddingVertical: spacing.sm,
  },

  profileList: {
    gap: spacing.sm,
  },
  profileCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    padding: spacing.md,
    gap: spacing.sm,
  },
  profileCardSelected: {
    borderColor: colors.successBorder,
    backgroundColor: colors.successSoft,
  },
  profileHeaderRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: spacing.sm,
  },
  profileHeaderLeft: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    flex: 1,
  },
  profileIconWrap: {
    width: 26,
    height: 26,
    borderRadius: radii.sm,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colors.accent,
  },
  profileHeaderText: {
    flex: 1,
  },
  profileName: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 18,
    lineHeight: 24,
  },
  profileIndustry: {
    ...typography.caption,
    color: colors.mutedForeground,
    marginTop: 1,
    fontWeight: '500',
  },
  profileSettingsBtn: {
    width: 28,
    height: 28,
    borderRadius: radii.sm,
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
  },

  integrationRow: {
    minHeight: 34,
    borderRadius: radii.sm,
    borderWidth: 1,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  integrationLeft: {
    flex: 1,
  },
  integrationSummaryTextWrap: {
    flex: 1,
    minWidth: 0,
  },
  integrationProvider: {
    ...typography.caption,
    color: colors.foreground,
    fontWeight: '700',
  },
  integrationState: {
    ...typography.caption,
    color: colors.mutedForeground,
    marginTop: 1,
    fontWeight: '500',
    fontSize: 11,
    lineHeight: 14,
  },
  integrationStack: {
    flexDirection: 'row',
    alignItems: 'center',
    flexShrink: 0,
  },
  integrationStackItem: {
    width: 30,
    height: 30,
    borderRadius: 15,
    borderWidth: 1,
    borderColor: colors.card,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
    overflow: 'hidden',
  },
  integrationStackItemOverlap: {
    marginLeft: -10,
  },
  integrationStackExtra: {
    backgroundColor: colors.accent,
    borderColor: colors.card,
  },
  integrationStackExtraText: {
    ...typography.caption,
    color: colors.primary,
    fontSize: 10,
    lineHeight: 12,
    fontWeight: '700',
  },

  statRow: {
    flexDirection: 'row',
    gap: spacing.sm,
  },
  statCell: {
    flex: 1,
    borderRadius: radii.sm,
    backgroundColor: colors.cardSoft,
    borderWidth: 1,
    borderColor: colors.border,
    alignItems: 'center',
    justifyContent: 'center',
    minHeight: 72,
    gap: spacing.xs,
  },
  statValue: {
    ...typography.h3,
    color: colors.foreground,
    fontSize: 28,
    lineHeight: 30,
    fontWeight: '700',
  },
  statLabel: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '500',
  },

  metaRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  metaText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '500',
  },

  profileFooter: {
    borderTopWidth: 1,
    borderTopColor: colors.border,
    paddingTop: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  profileFooterLeft: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
    flex: 1,
  },
  profileFooterText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '500',
    fontSize: 11,
  },

  emptySearchWrap: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingVertical: spacing.xl,
    paddingHorizontal: spacing.md,
    alignItems: 'center',
    gap: spacing.xs,
  },
  emptySearchTitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
  },
  emptySearchSub: {
    ...typography.caption,
    color: colors.mutedForeground,
    textAlign: 'center',
    fontWeight: '500',
  },

  placeholderCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.xxl + spacing.md,
    alignItems: 'center',
    gap: spacing.sm,
  },
  placeholderIconWrap: {
    width: 76,
    height: 76,
    borderRadius: radii.lg,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colors.cardSoft,
    borderWidth: 1,
    borderColor: colors.border,
  },
  placeholderTitle: {
    ...typography.h3,
    color: colors.foreground,
    marginTop: spacing.sm,
  },
  placeholderSub: {
    ...typography.body,
    color: colors.mutedForeground,
    textAlign: 'center',
  },
  selectedProfileHeader: {
    width: '100%',
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  selectedProfileHeaderText: { flex: 1 },
  selectedProfileName: { ...typography.bodyStrong, color: colors.foreground, fontSize: 15, lineHeight: 21 },
  selectedProfileIndustry: { ...typography.caption, color: colors.mutedForeground, marginTop: 1 },
  overviewWrap: {
    gap: spacing.sm,
  },
  overviewCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    padding: spacing.md,
    alignItems: 'center',
    justifyContent: 'center',
    minHeight: 120,
  },
  overviewStatsGrid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.sm,
  },
  overviewStatTile: {
    width: '48%',
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.cardSoft,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    gap: spacing.xs,
  },
  overviewStatIconWrap: {
    width: 28,
    height: 28,
    borderRadius: radii.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  overviewStatValue: {
    ...typography.h3,
    color: colors.foreground,
    fontSize: 30,
    lineHeight: 34,
    fontWeight: '700',
  },
  overviewStatLabel: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '500',
  },
  overviewSectionCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    padding: spacing.md,
    gap: spacing.sm,
  },
  overviewSectionHeaderRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  overviewSectionTitle: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '700',
    fontSize: 13,
    lineHeight: 16,
    textTransform: 'uppercase',
    letterSpacing: 0.4,
  },
  profileOverviewPanelHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  profileOverviewPanelIcon: {
    width: 26,
    height: 26,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
  },
  profileOverviewRows: {
    gap: spacing.xs,
  },
  profileOverviewRow: {
    minHeight: 54,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.cardSoft,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  profileOverviewRowMuted: {
    backgroundColor: colors.card,
  },
  profileOverviewRowIcon: {
    width: 22,
    height: 22,
    borderRadius: radii.xs,
    alignItems: 'center',
    justifyContent: 'center',
    flexShrink: 0,
  },
  profileOverviewRowText: {
    flex: 1,
    minWidth: 0,
  },
  profileOverviewRowLabelLine: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  profileOverviewRowLabel: {
    ...typography.mono,
    color: colors.mutedForeground,
    fontSize: 10,
    lineHeight: 13,
    fontWeight: '700',
    textTransform: 'uppercase',
    letterSpacing: 1,
  },
  profileOverviewRowMeta: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 10,
    lineHeight: 13,
    fontWeight: '500',
    marginLeft: 'auto',
  },
  profileOverviewRowMetaIcon: {
    marginLeft: 'auto',
  },
  profileOverviewRowValue: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 13,
    lineHeight: 18,
    marginTop: 1,
  },
  profileOverviewRowValueMuted: {
    color: colors.mutedForeground,
  },
  profileOverviewRowDetail: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 10,
    lineHeight: 13,
    fontWeight: '500',
    marginTop: 1,
  },
  overviewSectionAction: {
    ...typography.caption,
    color: colors.primary,
    fontWeight: '700',
  },
  overviewListStack: {
    gap: spacing.xs,
  },
  overviewListRow: {
    minHeight: 36,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.cardSoft,
    paddingHorizontal: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  overviewListName: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 14,
    lineHeight: 18,
    flex: 1,
  },
  overviewListCount: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '500',
  },
  overviewEmptyText: {
    ...typography.body,
    color: colors.mutedForeground,
  },
  overviewEmptyStateRow: {
    minHeight: 44,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderStyle: 'dashed',
    borderColor: colors.border,
    backgroundColor: colors.cardSoft,
    paddingHorizontal: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  distributionBar: {
    minHeight: 10,
    borderRadius: radii.pill,
    backgroundColor: colors.cardSoft,
    borderWidth: 1,
    borderColor: colors.border,
    overflow: 'hidden',
    flexDirection: 'row',
    width: '100%',
  },
  distributionSegment: {
    minHeight: 10,
  },
  distributionSegmentLeft: {
    borderTopLeftRadius: radii.pill,
    borderBottomLeftRadius: radii.pill,
  },
  distributionSegmentRight: {
    borderTopRightRadius: radii.pill,
    borderBottomRightRadius: radii.pill,
  },
  distributionEmpty: {
    flex: 1,
    minHeight: 10,
    backgroundColor: colors.cardSoft,
  },
  distributionLegend: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.sm,
  },
  legendItem: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  legendDot: {
    width: 7,
    height: 7,
    borderRadius: radii.pill,
  },
  legendText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '500',
  },
  browserContextStack: {
    gap: spacing.xs,
  },
  browserContextRow: {
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.cardSoft,
    padding: spacing.sm,
    gap: spacing.sm,
  },
  browserContextTextWrap: {
    gap: spacing.xs,
  },
  browserContextTitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 13,
    lineHeight: 18,
  },
  browserContextMeta: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '500',
  },
  browserContextWarn: {
    ...typography.caption,
    color: colors.warning,
    fontWeight: '600',
  },
  browserContextActionBtn: {
    alignSelf: 'flex-start',
    minHeight: 30,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  browserContextActionText: {
    ...typography.caption,
    color: colors.foreground,
    fontWeight: '700',
  },
  selectedProfileShell: {
    gap: spacing.sm,
  },
  selectedProfileSummaryCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    padding: spacing.md,
    gap: spacing.sm,
  },
  selectedProfileSummaryTopRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  editProfileBtn: {
    minHeight: 34,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    alignItems: 'center',
    justifyContent: 'center',
  },
  editProfileBtnText: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 13,
  },
  profileTabRow: {
    flexDirection: 'row',
    gap: spacing.sm,
  },
  profileTabBtn: {
    flex: 1,
    minHeight: 30,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.xs,
    alignItems: 'center',
    justifyContent: 'center',
  },
  profileTabBtnActive: {
    borderColor: colors.warning,
    backgroundColor: colors.warningSoft,
  },
  profileTabText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '600',
  },
  profileTabTextActive: {
    color: colors.foreground,
    fontWeight: '700',
  },
  profileTabTextRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.xs,
    maxWidth: '100%',
  },
  adaptiveMemoryWrap: {
    gap: spacing.sm,
  },
  adaptiveLoadingCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.xl,
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.xs,
  },
  adaptiveMetricsCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    overflow: 'hidden',
  },
  adaptiveMetricRow: {
    minHeight: 72,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    justifyContent: 'center',
    gap: spacing.xs,
  },
  adaptiveMetricRowLast: {
    borderBottomWidth: 0,
  },
  adaptiveMetricLabelRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  adaptiveMetricLabel: {
    ...typography.mono,
    color: colors.mutedForeground,
    fontSize: 10,
    lineHeight: 13,
    fontWeight: '700',
    textTransform: 'uppercase',
    letterSpacing: 1.4,
  },
  adaptiveMetricValue: {
    ...typography.h3,
    color: colors.foreground,
    fontSize: 28,
    lineHeight: 31,
    fontWeight: '700',
  },
  adaptiveMetricHint: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '500',
  },
  adaptiveTopologyCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    overflow: 'hidden',
  },
  adaptiveTopologyHeader: {
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    padding: spacing.md,
    gap: spacing.sm,
  },
  adaptiveTopologyTitleRow: {
    flexDirection: 'row',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: spacing.sm,
  },
  adaptiveSectionTitle: {
    ...typography.mono,
    color: colors.mutedForeground,
    fontSize: 10,
    lineHeight: 13,
    fontWeight: '700',
    textTransform: 'uppercase',
    letterSpacing: 1.4,
  },
  adaptiveTopologyMeta: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 11,
    lineHeight: 14,
    fontWeight: '500',
  },
  adaptiveSearchWrap: {
    minHeight: 34,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
    paddingHorizontal: spacing.sm,
  },
  adaptiveSearchInput: {
    flex: 1,
    ...typography.caption,
    color: colors.foreground,
    paddingVertical: spacing.xs,
  },
  adaptiveControlWrap: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: spacing.xs,
  },
  adaptiveModeGroup: {
    flexDirection: 'row',
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    padding: 2,
  },
  adaptiveModeButton: {
    minHeight: 26,
    borderRadius: radii.xs,
    paddingHorizontal: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  adaptiveModeButtonActive: {
    backgroundColor: colors.accent,
  },
  adaptiveModeButtonDisabled: {
    opacity: 0.45,
  },
  adaptiveModeButtonText: {
    ...typography.mono,
    color: colors.mutedForeground,
    fontSize: 9,
    lineHeight: 12,
    fontWeight: '700',
    textTransform: 'uppercase',
    letterSpacing: 1,
  },
  adaptiveModeButtonTextActive: {
    color: colors.primary,
  },
  adaptiveControlChip: {
    minHeight: 30,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  adaptiveControlChipMuted: {
    ...typography.mono,
    color: colors.mutedForeground,
    fontSize: 9,
    lineHeight: 12,
    fontWeight: '700',
    textTransform: 'uppercase',
    letterSpacing: 1,
  },
  adaptiveControlChipText: {
    ...typography.mono,
    color: colors.foreground,
    fontSize: 9,
    lineHeight: 12,
    fontWeight: '700',
    textTransform: 'uppercase',
    letterSpacing: 1,
  },
  adaptiveZoomGroup: {
    minHeight: 30,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    flexDirection: 'row',
    alignItems: 'center',
    overflow: 'hidden',
  },
  adaptiveZoomButton: {
    width: 30,
    minHeight: 30,
    alignItems: 'center',
    justifyContent: 'center',
  },
  adaptiveZoomCenter: {
    minWidth: 48,
    minHeight: 30,
    borderLeftWidth: 1,
    borderRightWidth: 1,
    borderColor: colors.border,
    alignItems: 'center',
    justifyContent: 'center',
  },
  adaptiveZoomText: {
    ...typography.mono,
    color: colors.foreground,
    fontSize: 10,
    lineHeight: 13,
    fontWeight: '700',
    textTransform: 'uppercase',
    letterSpacing: 1,
  },
  adaptiveGraphViewport: {
    position: 'relative',
    minHeight: 430,
    maxHeight: 520,
    overflow: 'hidden',
    backgroundColor: colors.cardSoft,
  },
  adaptiveGraphContent: {
    position: 'relative',
    backgroundColor: colors.cardSoft,
  },
  adaptiveGraphEdges: {
    position: 'absolute',
    left: 0,
    top: 0,
  },
  adaptiveGraphColumnHeaderRow: {
    position: 'absolute',
    left: 0,
    top: 0,
    right: 0,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    backgroundColor: colors.card,
    zIndex: 2,
  },
  adaptiveGraphColumnHeader: {
    position: 'absolute',
    top: spacing.xs,
    alignItems: 'center',
  },
  adaptiveGraphColumnLabel: {
    ...typography.mono,
    color: colors.mutedForeground,
    fontSize: 9,
    lineHeight: 12,
    fontWeight: '700',
    textTransform: 'uppercase',
    letterSpacing: 1.3,
  },
  adaptiveGraphColumnCount: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 10,
    lineHeight: 12,
    fontWeight: '500',
  },
  adaptiveGraphNode: {
    position: 'absolute',
    borderRadius: radii.sm,
    borderWidth: 1,
    backgroundColor: colors.card,
    padding: spacing.sm,
    gap: spacing.xs,
  },
  adaptiveGraphNodeTopRow: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: spacing.xs,
  },
  adaptiveGraphNodeDot: {
    width: 8,
    height: 8,
    borderRadius: radii.pill,
    marginTop: 4,
    flexShrink: 0,
  },
  adaptiveGraphNodeTextWrap: {
    flex: 1,
    minWidth: 0,
  },
  adaptiveGraphNodeKind: {
    ...typography.mono,
    color: colors.mutedForeground,
    fontSize: 9,
    lineHeight: 12,
    fontWeight: '700',
    textTransform: 'uppercase',
    letterSpacing: 1.1,
  },
  adaptiveGraphNodeSubtitle: {
    ...typography.mono,
    color: colors.mutedForegroundSoft,
    fontSize: 9,
    lineHeight: 12,
    fontWeight: '600',
    textTransform: 'uppercase',
    letterSpacing: 0.9,
    marginTop: 1,
  },
  adaptiveGraphStatusBadge: {
    borderRadius: radii.pill,
    paddingHorizontal: spacing.xs,
    paddingVertical: 2,
    flexShrink: 0,
  },
  adaptiveGraphStatusText: {
    ...typography.mono,
    fontSize: 8,
    lineHeight: 11,
    fontWeight: '700',
    textTransform: 'uppercase',
    letterSpacing: 0.8,
  },
  adaptiveGraphNodeLabel: {
    ...typography.mono,
    color: colors.foreground,
    fontSize: 11,
    lineHeight: 16,
    fontWeight: '600',
  },
  adaptiveGraphNodeTime: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 10,
    lineHeight: 12,
    fontWeight: '500',
  },
  adaptiveGraphLegend: {
    position: 'absolute',
    right: spacing.sm,
    bottom: spacing.sm,
    maxWidth: '86%',
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'flex-end',
    gap: spacing.xs,
    zIndex: 5,
  },
  adaptiveLegendItem: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  adaptiveLegendDot: {
    width: 7,
    height: 7,
    borderRadius: radii.pill,
  },
  adaptiveLegendText: {
    ...typography.mono,
    color: colors.mutedForeground,
    fontSize: 9,
    lineHeight: 12,
    fontWeight: '700',
    textTransform: 'uppercase',
    letterSpacing: 0.8,
  },
  adaptiveEventsCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    padding: spacing.md,
    gap: spacing.sm,
  },
  adaptiveEventsHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  adaptiveEventFilterRow: {
    flexDirection: 'row',
    gap: spacing.xs,
    paddingRight: spacing.md,
  },
  adaptiveFilterPill: {
    minHeight: 28,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  adaptiveFilterPillActive: {
    borderColor: colors.primary,
    backgroundColor: colors.accent,
  },
  adaptiveFilterText: {
    ...typography.mono,
    color: colors.mutedForeground,
    fontSize: 9,
    lineHeight: 12,
    fontWeight: '700',
    textTransform: 'uppercase',
    letterSpacing: 1,
  },
  adaptiveFilterTextActive: {
    color: colors.foreground,
  },
  adaptiveEventTableHeader: {
    minHeight: 30,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    justifyContent: 'center',
  },
  adaptiveEventTableHeaderText: {
    ...typography.mono,
    color: colors.mutedForeground,
    fontSize: 10,
    lineHeight: 13,
    fontWeight: '700',
    textTransform: 'uppercase',
    letterSpacing: 1.1,
  },
  adaptiveEventList: {
    gap: spacing.xs,
  },
  adaptiveEventRow: {
    minHeight: 54,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    borderBottomWidth: 1,
    borderBottomColor: colors.borderSoft,
    paddingVertical: spacing.xs,
  },
  adaptiveEventDot: {
    width: 8,
    height: 8,
    borderRadius: radii.pill,
    flexShrink: 0,
  },
  adaptiveEventTextWrap: {
    flex: 1,
    minWidth: 0,
  },
  adaptiveEventTitle: {
    ...typography.mono,
    color: colors.foreground,
    fontSize: 11,
    lineHeight: 15,
    fontWeight: '600',
  },
  adaptiveEventDetail: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 10,
    lineHeight: 13,
    fontWeight: '500',
    marginTop: 1,
  },
  adaptiveEventTime: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 9,
    lineHeight: 12,
    fontWeight: '500',
    maxWidth: 72,
  },
  billingPanelWrap: {
    gap: spacing.sm,
  },
  billingSummaryCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    padding: spacing.md,
    gap: spacing.sm,
  },
  billingSummaryTitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 18,
    lineHeight: 24,
  },
  billingSummarySub: {
    ...typography.caption,
    color: colors.mutedForeground,
    marginTop: 1,
  },
  billingSummaryActions: {
    gap: spacing.xs,
  },
  billingSummaryPortalBtn: {
    alignSelf: 'flex-start',
    minHeight: 34,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    alignItems: 'center',
    justifyContent: 'center',
  },
  billingSummaryPortalBtnDisabled: {
    backgroundColor: colors.cardSoft,
  },
  billingSummaryPortalBtnText: {
    ...typography.caption,
    color: colors.foreground,
    fontWeight: '700',
  },
  billingSummaryPortalBtnTextDisabled: {
    color: colors.mutedForeground,
  },
  billingSummaryHintText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '500',
  },
  currentPlanPills: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.xs,
  },
  currentPlanPill: {
    minHeight: 24,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondarySoft,
    paddingHorizontal: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  currentPlanPillText: {
    ...typography.caption,
    color: colors.foreground,
    fontWeight: '700',
    fontSize: 11,
    lineHeight: 14,
  },
  usageCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    padding: spacing.md,
    gap: spacing.sm,
  },
  sectionTitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 15,
    lineHeight: 20,
  },
  usageGrid: {
    gap: spacing.sm,
  },
  usageTile: {
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.cardSoft,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    gap: spacing.xs,
  },
  usageTileLabel: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '600',
    fontSize: 11,
    textTransform: 'uppercase',
  },
  usageTileValue: {
    ...typography.h3,
    color: colors.foreground,
    fontSize: 30,
    lineHeight: 34,
    fontWeight: '700',
  },
  activeAddonRow: {
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.cardSoft,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    gap: spacing.xs,
  },
  addonImpactPill: {
    alignSelf: 'flex-start',
    minHeight: 24,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    justifyContent: 'center',
  },
  addonImpactPillText: {
    ...typography.caption,
    color: colors.foreground,
    fontSize: 12,
    lineHeight: 16,
    fontWeight: '600',
  },
  billingLoadingCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.xl,
    alignItems: 'center',
    justifyContent: 'center',
  },
  billingLoadingText: {
    ...typography.body,
    color: colors.mutedForeground,
  },
  billingEmptyText: {
    ...typography.body,
    color: colors.mutedForeground,
    textAlign: 'center',
  },
  billingSectionCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    padding: spacing.md,
    gap: spacing.sm,
  },
  billingSectionHeader: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  billingSectionHint: {
    ...typography.caption,
    color: colors.mutedForeground,
    textAlign: 'right',
    maxWidth: 170,
    fontWeight: '500',
  },
  billingPlanStack: {
    gap: spacing.sm,
  },
  billingPlanCard: {
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    padding: spacing.md,
    gap: spacing.sm,
  },
  billingPlanCardHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  billingPlanTitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 18,
    lineHeight: 24,
  },
  billingBadge: {
    minHeight: 24,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  billingBadgeText: {
    ...typography.caption,
    color: colors.foreground,
    fontSize: 11,
    lineHeight: 14,
    fontWeight: '600',
  },
  billingMetaText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '500',
  },
  billingCycleWrap: {
    gap: spacing.xs,
  },
  billingCycleLabel: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '700',
    fontSize: 10,
    letterSpacing: 0.4,
    textTransform: 'uppercase',
  },
  billingCycleToggle: {
    minHeight: 34,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondarySoft,
    padding: 2,
    flexDirection: 'row',
    gap: 2,
  },
  billingCycleBtn: {
    flex: 1,
    borderRadius: radii.xs,
    alignItems: 'center',
    justifyContent: 'center',
    minHeight: 28,
  },
  billingCycleBtnActive: {
    backgroundColor: colors.card,
  },
  billingCycleBtnText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '700',
    fontSize: 11,
  },
  billingCycleBtnTextActive: {
    color: colors.foreground,
  },
  billingActionBtn: {
    minHeight: 42,
    borderRadius: radii.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  billingActionBtnPrimary: {
    backgroundColor: colors.primary,
  },
  billingActionBtnDisabled: {
    backgroundColor: colors.cardSoft,
    borderWidth: 1,
    borderColor: colors.border,
  },
  billingActionBtnTextPrimary: {
    ...typography.bodyStrong,
    color: colors.primaryForeground,
  },
  billingActionBtnTextDisabled: {
    ...typography.bodyStrong,
    color: colors.mutedForeground,
  },

  modalBackdrop: {
    flex: 1,
    backgroundColor: colors.overlay,
    alignItems: 'center',
    justifyContent: 'center',
    padding: spacing.md,
  },
  modalDismissLayer: {
    ...StyleSheet.absoluteFillObject,
  },
  modalKeyboardWrap: {
    flex: 1,
    width: '100%',
    alignItems: 'center',
    justifyContent: 'center',
  },
  editorCard: {
    width: '100%',
    maxWidth: 360,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    overflow: 'hidden',
    maxHeight: '86%',
  },
  editorHeader: {
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  editorHeaderLeft: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    flex: 1,
  },
  editorIconWrap: {
    width: 26,
    height: 26,
    borderRadius: radii.sm,
    backgroundColor: colors.accent,
    alignItems: 'center',
    justifyContent: 'center',
  },
  editorTitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 14,
    lineHeight: 20,
  },
  editorCloseBtn: {
    width: 28,
    height: 28,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    alignItems: 'center',
    justifyContent: 'center',
  },

  editorTabsWrap: {
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
  },
  editorTabsRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
    paddingRight: spacing.sm,
  },
  editorTabBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
    paddingHorizontal: spacing.sm,
    height: 24,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
  },
  editorTabBtnActive: {
    backgroundColor: colors.secondary,
    borderColor: colors.foreground,
  },
  editorTabText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '500',
    fontSize: 11,
  },
  editorTabTextActive: {
    color: colors.foreground,
    fontWeight: '700',
  },

  editorBody: {
    padding: spacing.md,
    gap: spacing.sm,
  },
  fieldGroup: {
    gap: spacing.xs,
  },
  fieldLabel: {
    ...typography.caption,
    color: colors.foreground,
    fontWeight: '500',
  },
  input: {
    minHeight: 40,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.cardSoft,
    paddingHorizontal: spacing.md,
    ...typography.body,
    color: colors.foreground,
  },
  selectField: {
    minHeight: 40,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.cardSoft,
    paddingHorizontal: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  selectText: {
    ...typography.body,
    color: colors.foreground,
    flex: 1,
  },
  selectPlaceholder: {
    color: colors.mutedForeground,
  },
  doubleFieldRow: {
    flexDirection: 'row',
    gap: spacing.sm,
  },
  halfField: {
    flex: 1,
  },
  selectFieldInactive: {
    opacity: 0.8,
  },

  tabPlaceholderWrap: {
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    backgroundColor: colors.cardSoft,
    padding: spacing.md,
    gap: spacing.xs,
  },
  tabPlaceholderTitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
  },
  tabPlaceholderBody: {
    ...typography.body,
    color: colors.mutedForeground,
  },
  inlineSection: {
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    backgroundColor: colors.cardSoft,
    padding: spacing.md,
    gap: spacing.sm,
  },
  inlineSectionTitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
  },
  inlineSectionTitleRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  auditModeRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  auditModeLabel: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 13,
    lineHeight: 18,
  },
  auditModeGroup: {
    flexDirection: 'row',
    alignItems: 'center',
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.sm,
    backgroundColor: colors.secondarySoft,
    padding: 2,
    gap: 2,
  },
  auditModeBtn: {
    minHeight: 28,
    borderRadius: radii.xs,
    paddingHorizontal: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  auditModeBtnActive: {
    backgroundColor: colors.primary,
  },
  auditModeBtnDisabled: {
    opacity: 0.6,
  },
  auditModeBtnText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '700',
    fontSize: 11,
    lineHeight: 14,
  },
  auditModeBtnTextActive: {
    color: colors.primaryForeground,
  },
  auditHintText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '500',
  },
  aiAccessRow: {
    minHeight: 44,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.sm,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  aiAccessToggle: {
    width: 44,
    height: 26,
    borderRadius: radii.pill,
    backgroundColor: colors.secondarySoft,
    borderWidth: 1,
    borderColor: colors.border,
    justifyContent: 'center',
    paddingHorizontal: 2,
  },
  aiAccessToggleActive: {
    backgroundColor: colors.primary,
    borderColor: colors.primary,
  },
  aiAccessToggleDisabled: {
    opacity: 0.6,
  },
  aiAccessToggleThumb: {
    width: 20,
    height: 20,
    borderRadius: 10,
    backgroundColor: colors.card,
  },
  aiAccessToggleThumbActive: {
    alignSelf: 'flex-end',
  },
  integrationCardsStack: {
    gap: spacing.sm,
  },
  integrationProviderCard: {
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    backgroundColor: colors.card,
    padding: spacing.sm + 2,
    gap: spacing.sm,
  },
  integrationProviderCardCurrent: {
    borderColor: colors.primary,
    backgroundColor: colors.accent,
  },
  integrationProviderCardPreview: {
    borderColor: colors.infoBorder,
  },
  integrationProviderTopRow: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: spacing.sm,
  },
  integrationLogoWrap: {
    width: 36,
    height: 36,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
    overflow: 'hidden',
  },
  integrationLogoInner: {
    width: 24,
    height: 24,
    alignItems: 'center',
    justifyContent: 'center',
    overflow: 'hidden',
  },
  integrationLogoImage: {
    width: '100%',
    height: '100%',
  },
  integrationLogoFallback: {
    ...typography.caption,
    color: colors.foreground,
    fontSize: 10,
    lineHeight: 12,
    fontWeight: '700',
    letterSpacing: 0.4,
  },
  integrationProviderMain: {
    flex: 1,
    gap: spacing.xs,
  },
  integrationProviderTitleRow: {
    flexDirection: 'row',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: spacing.xs,
  },
  integrationProviderName: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 14,
    lineHeight: 20,
  },
  integrationProviderBlurb: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '500',
  },
  integrationSubtleText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 11,
    lineHeight: 14,
    fontWeight: '500',
  },
  integrationStatusDot: {
    width: 8,
    height: 8,
    borderRadius: radii.pill,
  },
  integrationPreviewBadge: {
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.sm,
    backgroundColor: colors.secondarySoft,
    paddingHorizontal: spacing.xs + 2,
    paddingVertical: spacing.xs - 1,
  },
  integrationPreviewBadgeText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 10,
    lineHeight: 12,
    fontWeight: '600',
  },
  integrationChipRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.xs,
  },
  integrationChip: {
    minHeight: 22,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondarySoft,
    paddingHorizontal: spacing.xs + 2,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
    maxWidth: '100%',
  },
  integrationChipDanger: {
    borderColor: colors.rejectBorder,
    backgroundColor: colors.rejectSoft,
  },
  integrationChipText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 10,
    lineHeight: 12,
    fontWeight: '500',
    flexShrink: 1,
  },
  integrationChipTextDanger: {
    color: colors.reject,
  },
  integrationMetaRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  integrationMetaText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 11,
    lineHeight: 14,
    fontWeight: '500',
    flexShrink: 1,
  },
  integrationMetaTextDanger: {
    color: colors.reject,
  },
  integrationActionsWrap: {
    gap: spacing.xs,
  },
  integrationScheduleWrap: {
    gap: spacing.xs,
  },
  integrationScheduleLabel: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 10,
    lineHeight: 12,
    letterSpacing: 0.6,
    textTransform: 'uppercase',
    fontWeight: '700',
  },
  integrationScheduleOptions: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.xs,
  },
  integrationScheduleOption: {
    minHeight: 28,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondarySoft,
    paddingHorizontal: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  integrationScheduleOptionActive: {
    borderColor: colors.primary,
    backgroundColor: colors.accent,
  },
  integrationScheduleOptionDisabled: {
    opacity: 0.6,
  },
  integrationScheduleOptionText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 11,
    lineHeight: 14,
    fontWeight: '600',
  },
  integrationScheduleOptionTextActive: {
    color: colors.foreground,
  },
  integrationActionBtn: {
    minHeight: 34,
    borderRadius: radii.sm,
    paddingHorizontal: spacing.md,
    alignItems: 'center',
    justifyContent: 'center',
    flexDirection: 'row',
    gap: spacing.xs,
  },
  integrationActionBtnPrimary: {
    backgroundColor: colors.primary,
  },
  integrationActionBtnGhost: {
    backgroundColor: colors.secondary,
    borderWidth: 1,
    borderColor: colors.border,
  },
  integrationActionBtnDisabled: {
    backgroundColor: colors.cardSoft,
    borderWidth: 1,
    borderColor: colors.border,
  },
  integrationActionPrimaryText: {
    ...typography.bodyStrong,
    color: colors.primaryForeground,
    fontSize: 14,
    lineHeight: 18,
  },
  integrationActionGhostText: {
    ...typography.caption,
    color: colors.foreground,
    fontWeight: '600',
    fontSize: 12,
    lineHeight: 16,
  },
  integrationActionDisabledText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '600',
    fontSize: 12,
    lineHeight: 16,
  },
  inlineSectionHeaderRow: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  inlineSectionHeaderTextWrap: {
    flex: 1,
    gap: spacing.xs,
  },
  integrationProviderCardActive: {
    borderColor: colors.primary,
    backgroundColor: colors.accent,
  },
  integrationProviderMetaLine: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 11,
    lineHeight: 14,
    fontWeight: '500',
  },
  communicationLogCard: {
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    backgroundColor: colors.card,
    padding: spacing.sm + 2,
    gap: spacing.sm,
  },
  communicationLogHeader: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  communicationLogHeaderTextWrap: {
    flex: 1,
    gap: spacing.xs,
  },
  communicationSessionList: {
    gap: spacing.xs,
  },
  communicationSessionItem: {
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.sm,
    backgroundColor: colors.secondarySoft,
    padding: spacing.sm,
    gap: 2,
  },
  communicationSessionItemActive: {
    borderColor: colors.primary,
    backgroundColor: colors.accent,
  },
  communicationSessionPeer: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 13,
    lineHeight: 18,
  },
  communicationSessionMeta: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 11,
    lineHeight: 14,
    fontWeight: '500',
  },
  communicationMessageList: {
    gap: spacing.sm,
  },
  communicationMessageBubble: {
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    backgroundColor: colors.secondarySoft,
    padding: spacing.sm,
    gap: spacing.xs,
  },
  communicationMessageBubbleOutbound: {
    backgroundColor: colors.accent,
    borderColor: colors.primary,
  },
  communicationMessageMetaRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  communicationMessageMeta: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 10,
    lineHeight: 12,
    fontWeight: '700',
  },
  communicationMessageBody: {
    ...typography.body,
    color: colors.foreground,
  },
  communicationComposer: {
    gap: spacing.sm,
  },
  communicationComposerInput: {
    minHeight: 88,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    backgroundColor: colors.secondarySoft,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.sm,
    color: colors.foreground,
    textAlignVertical: 'top',
  },
  ledgerDetailsWrap: {
    borderTopWidth: 1,
    borderTopColor: colors.border,
    paddingTop: spacing.sm,
    gap: spacing.sm,
  },
  ledgerMetricGrid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.sm,
  },
  ledgerMetricTile: {
    width: '47%',
    minHeight: 76,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.sm,
    backgroundColor: colors.secondarySoft,
    padding: spacing.sm,
    gap: spacing.xs,
  },
  ledgerMetricTileActive: {
    borderColor: colors.primary,
    backgroundColor: colors.accent,
  },
  ledgerMetricHeader: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    justifyContent: 'space-between',
    gap: spacing.xs,
  },
  ledgerMetricLabel: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 10,
    lineHeight: 12,
    fontWeight: '700',
    letterSpacing: 0.6,
    textTransform: 'uppercase',
    flex: 1,
  },
  ledgerMetricValue: {
    ...typography.h3,
    color: colors.foreground,
    fontSize: 18,
    lineHeight: 22,
  },
  ledgerStatusNote: {
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.sm,
    backgroundColor: colors.secondarySoft,
    padding: spacing.sm,
  },
  ledgerSectionCard: {
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.sm,
    backgroundColor: colors.card,
    padding: spacing.sm,
    gap: spacing.sm,
  },
  ledgerSectionHeader: {
    gap: spacing.sm,
  },
  ledgerSectionHeaderText: {
    gap: spacing.xs,
  },
  ledgerSectionHeaderActions: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.xs,
  },
  ledgerSectionRows: {
    gap: spacing.sm,
  },
  ledgerRowCard: {
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.sm,
    backgroundColor: colors.secondarySoft,
    padding: spacing.sm,
    gap: spacing.sm,
  },
  ledgerRowHeader: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  ledgerRowLead: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: spacing.sm,
    flex: 1,
  },
  ledgerRowText: {
    flex: 1,
    gap: 2,
  },
  ledgerRowTitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 13,
    lineHeight: 18,
  },
  ledgerRowMeta: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 11,
    lineHeight: 14,
  },
  ledgerRowHint: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 11,
    lineHeight: 14,
    fontWeight: '500',
  },
  ledgerSelectBtn: {
    minHeight: 36,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.sm,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  ledgerSelectBtnDisabled: {
    opacity: 0.6,
  },
  ledgerSelectBtnText: {
    ...typography.body,
    color: colors.foreground,
    flex: 1,
  },
  ledgerSelectBtnTextPlaceholder: {
    color: colors.mutedForeground,
  },
  ledgerAmountWrap: {
    alignItems: 'flex-end',
    gap: 2,
  },
  ledgerAmountValue: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 13,
    lineHeight: 18,
  },
  ledgerAmountMeta: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 11,
    lineHeight: 14,
    textAlign: 'right',
  },
  ledgerBoxGrid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.sm,
  },
  ledgerBoxText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 11,
    lineHeight: 14,
    minWidth: 88,
  },
  ledgerEmptyState: {
    borderWidth: 1,
    borderStyle: 'dashed',
    borderColor: colors.border,
    borderRadius: radii.sm,
    backgroundColor: colors.secondarySoft,
    padding: spacing.sm,
  },
  integrationFootnote: {
    ...typography.caption,
    color: colors.mutedForeground,
    textAlign: 'center',
    fontWeight: '500',
    marginTop: spacing.xs,
  },
  roleRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.xs,
  },
  rolePill: {
    minHeight: 30,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  rolePillActive: {
    borderColor: colors.foreground,
    backgroundColor: colors.secondary,
  },
  rolePillText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '600',
  },
  rolePillTextActive: {
    color: colors.foreground,
    fontWeight: '700',
  },
  memberRow: {
    minHeight: 44,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.sm,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  memberLeft: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    flex: 1,
  },
  memberAvatar: {
    width: 24,
    height: 24,
    borderRadius: radii.pill,
    backgroundColor: colors.secondary,
    alignItems: 'center',
    justifyContent: 'center',
  },
  memberTextWrap: { flex: 1 },
  memberName: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 13,
    lineHeight: 18,
  },
  memberMeta: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 11,
    lineHeight: 14,
    marginTop: 1,
  },
  memberRemoveBtn: {
    width: 24,
    height: 24,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colors.card,
  },
  rowWithAction: {
    minHeight: 44,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.sm,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  rowWithActionText: { flex: 1 },
  rowPrimaryText: { ...typography.caption, color: colors.foreground, fontWeight: '700' },
  rowSecondaryText: { ...typography.caption, color: colors.mutedForeground, marginTop: 1 },
  workflowToggleTextWrap: {
    flex: 1,
    gap: spacing.xxs,
  },
  workflowToggleTitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 14,
    lineHeight: 18,
  },
  workflowToggleDescription: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '500',
  },
  statsRow: {
    flexDirection: 'row',
    gap: spacing.sm,
  },
  statsCell: {
    flex: 1,
    minHeight: 64,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.sm,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.xs,
  },
  statsValue: {
    ...typography.h3,
    color: colors.foreground,
    fontSize: 20,
    lineHeight: 26,
  },
  statsLabel: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '600',
  },

  editorFooter: {
    borderTopWidth: 1,
    borderTopColor: colors.border,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'flex-end',
    gap: spacing.sm,
  },
  cancelBtn: {
    minHeight: 38,
    borderRadius: radii.sm,
    paddingHorizontal: spacing.md,
    alignItems: 'center',
    justifyContent: 'center',
  },
  cancelText: {
    ...typography.body,
    color: colors.mutedForeground,
  },
  saveBtn: {
    minHeight: 38,
    borderRadius: radii.sm,
    paddingHorizontal: spacing.md,
    backgroundColor: colors.primary,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.xs,
  },
  saveBtnDisabled: {
    backgroundColor: colors.border,
  },
  saveText: {
    ...typography.bodyStrong,
    color: colors.primaryForeground,
  },
  saveTextDisabled: {
    color: colors.mutedForeground,
  },

  optionBackdrop: {
    flex: 1,
    backgroundColor: colors.overlaySoft,
    alignItems: 'center',
    justifyContent: 'center',
    padding: spacing.md,
  },
  optionCard: {
    width: '100%',
    maxWidth: 320,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    overflow: 'hidden',
  },
  optionHeader: {
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  optionTitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
  },
  optionSubtitle: {
    ...typography.caption,
    color: colors.mutedForeground,
    paddingHorizontal: spacing.md,
    paddingBottom: spacing.xs,
  },
  optionCloseBtn: {
    width: 26,
    height: 26,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    alignItems: 'center',
    justifyContent: 'center',
  },
  optionList: {
    padding: spacing.sm,
    gap: spacing.xs,
  },
  optionRow: {
    minHeight: 36,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  optionRowActive: {
    backgroundColor: colors.secondary,
    borderColor: colors.foreground,
  },
  optionRowText: {
    ...typography.body,
    color: colors.foreground,
  },
  optionRowTextWrap: {
    flex: 1,
    gap: 2,
  },
  optionRowSubtext: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 11,
    lineHeight: 14,
  },
  optionRowTextActive: {
    fontWeight: '700',
  },
  ledgerPickerList: {
    maxHeight: 360,
  },
  ledgerPickerListContent: {
    padding: spacing.sm,
    gap: spacing.xs,
  },
});
