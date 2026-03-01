import React, { useEffect, useMemo, useState } from 'react';
import {
  Alert,
  Modal,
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
import Svg, { Path, Rect } from 'react-native-svg';
import { SvgUri } from 'react-native-svg';

import {
  addBusinessProfileMember,
  connectIntegration,
  createBusinessProfile,
  disconnectMailOAuth,
  disconnectIntegration,
  fetchEngineeringIntegrations,
  fetchAdminIntegrationProviderToggles,
  fetchIntegrationProviders,
  fetchIntegrations,
  fetchBusinessAuditSettings,
  fetchMailOAuthStatus,
  fetchBusinessProfileMembers,
  fetchBusinessProfileStats,
  removeBusinessProfileMember,
  resyncIntegration,
  startEngineeringOAuth,
  syncEngineeringLinear,
  startMailOAuth,
  type BusinessProfileMutation,
  type BusinessAuditSettingsMutation,
  updateBusinessProfile,
  updateBusinessAuditSettings,
  updateEngineeringIntegration,
  validateEngineeringIntegration,
  verifyNangoIntegration,
} from '../lib/api';
import { fixturesEnabled } from '../lib/parity-fixtures';
import { colors, radii, spacing, typography } from '../lib/theme';
import { Icon } from '../components/mobile/Icon';
import type { MoreStackParamList } from '../navigation/types';
import { useAuth } from '../state/auth';
import { useProfiles } from '../state/profile';
import type {
  BusinessAuditSettings,
  BusinessProfile,
  BusinessProfileMember,
  BusinessProfileStats,
  EngineeringIntegrationConfig,
  EngineeringIntegrationProvider,
  IntegrationConnection,
  IntegrationProvider,
} from '../types/api';

type Navigation = NativeStackNavigationProp<MoreStackParamList, 'ManageProfiles'>;
type ScreenRoute = RouteProp<MoreStackParamList, 'ManageProfiles'>;
type EditorMode = 'create' | 'edit';
type EditorTab = 'general' | 'team' | 'integrations' | 'vendors' | 'workflows' | 'patterns';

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

const EDIT_TABS: Array<{ key: EditorTab; label: string; icon: 'building-2' | 'file-text' | 'settings' | 'trending-up' | 'link' | 'layers' }> = [
  { key: 'general', label: 'General', icon: 'building-2' },
  { key: 'team', label: 'Team', icon: 'layers' },
  { key: 'integrations', label: 'Integrations', icon: 'link' },
  { key: 'vendors', label: 'Vendors', icon: 'file-text' },
  { key: 'workflows', label: 'Workflows', icon: 'settings' },
  { key: 'patterns', label: 'Patterns', icon: 'trending-up' },
];

const CREATE_TABS: Array<{ key: EditorTab; label: string; icon: 'building-2' | 'file-text' | 'settings' | 'trending-up' }> = [
  { key: 'general', label: 'General', icon: 'building-2' },
  { key: 'vendors', label: 'Vendors', icon: 'file-text' },
  { key: 'workflows', label: 'Workflows', icon: 'settings' },
  { key: 'patterns', label: 'Patterns', icon: 'trending-up' },
];

type McpProvider = EngineeringIntegrationProvider;
type MailProvider = 'gmail' | 'outlook';

interface MailOAuthStatus {
  status: string;
  connected_email?: string | null;
}

interface PlatformProviderToggleState {
  provider: string;
  enabled: boolean;
  is_preview: boolean;
}

const ACCOUNTING_PROVIDER_META: Record<string, { blurb: string }> = {
  xero: { blurb: 'Bank feeds, bills and invoices' },
  quickbooks: { blurb: 'Banking, bills and invoices' },
  free_agent: { blurb: 'Transactions, bills and expenses' },
};

const MAIL_PROVIDER_META: Record<MailProvider, { label: string; blurb: string; preview: boolean }> = {
  gmail: { label: 'Gmail', blurb: 'Mailbox sync, attachment capture and ingestion triggers', preview: false },
  outlook: { label: 'Outlook', blurb: 'Mailbox sync, attachment capture and ingestion triggers', preview: true },
};

const MCP_ITEMS: Array<{ key: McpProvider; label: string; blurb: string; domains: string[] }> = [
  { key: 'github_mcp', label: 'GitHub', blurb: 'Repos and pull requests', domains: ['engineering'] },
  { key: 'linear_mcp', label: 'Linear', blurb: 'Issues and project workflow', domains: ['engineering'] },
  { key: 'notion_mcp', label: 'Notion', blurb: 'Docs and databases', domains: ['engineering', 'finance', 'growth'] },
];

const PROVIDER_LOGO_URI: Record<string, string> = {
  xero: 'https://console.stimulir.com/assets/integrations/xero.svg',
  quickbooks: 'https://console.stimulir.com/assets/integrations/quickbooks.svg',
  free_agent: 'https://console.stimulir.com/assets/integrations/free-agent.svg',
  gmail: 'https://console.stimulir.com/assets/integrations/gmail.svg',
  outlook: 'https://console.stimulir.com/assets/integrations/outlook.svg',
};

async function openInAppAuthUrl(url: string): Promise<void> {
  const target = String(url || '').trim();
  if (!target) throw new Error('Missing OAuth URL');
  await WebBrowser.openBrowserAsync(target, {
    controlsColor: colors.primary,
  });
}

export function ManageProfilesScreen() {
  const navigation = useNavigation<Navigation>();
  const route = useRoute<ScreenRoute>();
  const { profiles, selectedProfileId, setSelectedProfileId, refreshProfiles } = useProfiles();

  const [searchQuery, setSearchQuery] = useState('');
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

                {profile.integration ? (
                  <View style={[styles.integrationRow, integrationStyleForStatus(profile.integration.status)]}>
                    <View style={styles.integrationLeft}>
                      <Text style={styles.integrationProvider} numberOfLines={1}>
                        {profile.integration.tenant_name || titleCase(profile.integration.provider)}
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
                    <Text style={styles.statValue}>{Object.keys(profile.vendor_patterns || {}).length}</Text>
                    <Text style={styles.statLabel}>Vendors</Text>
                  </View>
                  <View style={styles.statCell}>
                    <Icon name="trending-up" size={14} color={colors.mutedForeground} />
                    <Text style={styles.statValue}>{Object.keys(profile.context_patterns || {}).length}</Text>
                    <Text style={styles.statLabel}>Patterns</Text>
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
                      v{Number(profile.version || 1).toFixed(2)}
                    </Text>
                    <Text style={styles.profileFooterDot}>•</Text>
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
          <View style={styles.placeholderCard}>
            <View style={styles.selectedProfileHeader}>
              <View style={styles.placeholderIconWrap}>
                <Icon name="building-2" size={22} color={colors.primary} strokeWidth={1.6} />
              </View>
              <View style={styles.selectedProfileHeaderText}>
                <Text style={styles.selectedProfileName}>{selectedProfile.name}</Text>
                <Text style={styles.selectedProfileIndustry}>{selectedProfile.industry || 'Profile'}</Text>
              </View>
            </View>
            <Text style={styles.placeholderSub}>
              Tap the settings icon on this profile card to open edit tabs for team, integrations, vendors, workflows, and patterns.
            </Text>
          </View>
        ) : (
          <View style={styles.placeholderCard}>
            <View style={styles.placeholderIconWrap}>
              <Icon name="building-2" size={38} color={colors.borderSoft} strokeWidth={1.5} />
            </View>
            <Text style={styles.placeholderTitle}>Select a Profile</Text>
            <Text style={styles.placeholderSub}>
              Choose a business profile from the list to view its statistics and patterns.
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
  const tabs = isCreating ? CREATE_TABS : EDIT_TABS;

  const [activeTab, setActiveTab] = useState<EditorTab>('general');
  const [name, setName] = useState('');
  const [industry, setIndustry] = useState('');
  const [companySize, setCompanySize] = useState('');
  const [location, setLocation] = useState('');
  const [saving, setSaving] = useState(false);
  const [optionPicker, setOptionPicker] = useState<'industry' | 'size' | null>(null);
  const [stats, setStats] = useState<BusinessProfileStats | null>(null);
  const [members, setMembers] = useState<BusinessProfileMember[]>([]);
  const [currentMemberRole, setCurrentMemberRole] = useState<string | null>(null);
  const [loadingStats, setLoadingStats] = useState(false);
  const [loadingMembers, setLoadingMembers] = useState(false);
  const [inviteEmail, setInviteEmail] = useState('');
  const [inviteRole, setInviteRole] = useState<'owner' | 'accountant' | 'staff' | 'viewer'>('staff');
  const [vendorDraft, setVendorDraft] = useState({ name: '', category: '' });
  const [vendorPatterns, setVendorPatterns] = useState<Record<string, unknown>>({});
  const [approvalThreshold, setApprovalThreshold] = useState('1000');
  const [requiresApproval, setRequiresApproval] = useState(true);
  const [workflowApprovers, setWorkflowApprovers] = useState('');
  const [loadingAuditSettings, setLoadingAuditSettings] = useState(false);
  const [auditSettings, setAuditSettings] = useState<BusinessAuditSettings>({
    finance_mode: 'timeline',
    growth_mode: 'timeline',
  });
  const [auditSettingsDirty, setAuditSettingsDirty] = useState(false);
  const [integrationProviders, setIntegrationProviders] = useState<IntegrationProvider[]>([]);
  const [platformProviderToggles, setPlatformProviderToggles] = useState<Record<string, PlatformProviderToggleState>>({});
  const [activeIntegration, setActiveIntegration] = useState<IntegrationConnection | null>(null);
  const [loadingIntegrations, setLoadingIntegrations] = useState(false);
  const [syncingIntegration, setSyncingIntegration] = useState(false);
  const [connectingIntegration, setConnectingIntegration] = useState(false);
  const [connectingMailProvider, setConnectingMailProvider] = useState<MailProvider | null>(null);
  const [mailStatuses, setMailStatuses] = useState<Record<MailProvider, MailOAuthStatus>>({
    gmail: { status: 'not_connected', connected_email: null },
    outlook: { status: 'not_connected', connected_email: null },
  });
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
  });

  useEffect(() => {
    if (!visible) return;
    setActiveTab('general');
    setName(profile?.name || '');
    setIndustry(profile?.industry || '');
    setCompanySize(String(profile?.metadata?.size || ''));
    setLocation(String(profile?.metadata?.location || ''));
    setVendorPatterns((profile?.vendor_patterns as Record<string, unknown>) || {});
    setInviteEmail('');
    setInviteRole('staff');
    setVendorDraft({ name: '', category: '' });

    const workflow = (profile?.approval_workflows as Record<string, unknown>) || {};
    const threshold = Number(workflow.threshold ?? 1000);
    setApprovalThreshold(Number.isFinite(threshold) ? String(threshold) : '1000');
    setRequiresApproval(Boolean(workflow.requires_approval ?? true));
    const approvers = Array.isArray(workflow.approvers)
      ? workflow.approvers.map((item) => String(item)).join(', ')
      : '';
    setWorkflowApprovers(approvers);
    setCurrentMemberRole(null);
    setAuditSettings({
      finance_mode: 'timeline',
      growth_mode: 'timeline',
    });
    setAuditSettingsDirty(false);
  }, [profile, visible]);

  useEffect(() => {
    if (visible) return;
    setOptionPicker(null);
    setSaving(false);
    setStats(null);
    setMembers([]);
    setLoadingStats(false);
    setLoadingMembers(false);
    setCurrentMemberRole(null);
    setLoadingAuditSettings(false);
    setAuditSettings({
      finance_mode: 'timeline',
      growth_mode: 'timeline',
    });
    setAuditSettingsDirty(false);
    setIntegrationProviders([]);
    setPlatformProviderToggles({});
    setActiveIntegration(null);
    setLoadingIntegrations(false);
    setSyncingIntegration(false);
    setConnectingIntegration(false);
    setConnectingMailProvider(null);
    setMailStatuses({
      gmail: { status: 'not_connected', connected_email: null },
      outlook: { status: 'not_connected', connected_email: null },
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

    if (activeTab === 'patterns' && !stats) {
      if (fixturesEnabled) {
        setStats({
          total_tasks: 12,
          pending_tasks: 3,
          approved_tasks: 8,
          rejected_tasks: 1,
          needs_context_tasks: 0,
          avg_confidence: 0.74,
          top_vendors: [{ name: 'AWS', count: 5 }],
          top_categories: [{ name: 'Cloud Infrastructure', count: 4 }],
          verification_rate: 0.67,
        });
        return;
      }
      setLoadingStats(true);
      void fetchBusinessProfileStats(profile.id)
        .then((result) => setStats(result))
        .catch((error: any) => {
          const message = typeof error?.message === 'string' ? error.message : 'Unable to load profile statistics';
          Alert.alert('Unable to load statistics', message);
        })
        .finally(() => setLoadingStats(false));
    }

    if (activeTab === 'workflows') {
      void loadAuditSettingsData();
      void loadCurrentMemberRole();
    }
  }, [activeTab, isCreating, profile?.id, stats, user?.email, user?.id, visible]);

  const loadIntegrationData = async () => {
    if (!profile?.id) return;
    if (fixturesEnabled) {
      setIntegrationProviders([
        { key: 'xero', display_name: 'Xero', logo: '', available: true, scopes: [], source: 'nango' },
        { key: 'quickbooks', display_name: 'QuickBooks', logo: '', available: false, scopes: [], source: 'nango' },
        { key: 'free_agent', display_name: 'FreeAgent', logo: '', available: false, scopes: [], source: 'nango' },
      ]);
      setActiveIntegration({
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
        source: 'nango',
      });
      return;
    }

    setLoadingIntegrations(true);
    try {
      const [providers, integrations, platformToggles] = await Promise.all([
        fetchIntegrationProviders(),
        fetchIntegrations({ businessProfileId: profile.id }),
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
          };
        }
        setPlatformProviderToggles(next);
      } else {
        setPlatformProviderToggles({});
      }
      const next = (integrations || []).find((row) => row.status !== 'disconnected') || null;
      setActiveIntegration(next);
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Unable to load integrations';
      Alert.alert('Unable to load integrations', message);
    } finally {
      setLoadingIntegrations(false);
    }
  };

  const loadMcpIntegrationData = async () => {
    if (!profile?.id || !isOverlord || fixturesEnabled) return;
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
      };
      for (const row of rows || []) {
        next[row.provider] = row;
      }
      setMcpIntegrations(next);
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Unable to load MCP integrations';
      Alert.alert('Unable to load MCP integrations', message);
    } finally {
      setLoadingMcpIntegrations(false);
    }
  };

  const loadMailIntegrationData = async () => {
    if (!profile?.id || fixturesEnabled) {
      setMailStatuses({
        gmail: { status: 'not_connected', connected_email: null },
        outlook: { status: 'not_connected', connected_email: null },
      });
      return;
    }
    try {
      const [gmail, outlook] = await Promise.all([
        fetchMailOAuthStatus({ provider: 'gmail', businessProfileId: profile.id }),
        fetchMailOAuthStatus({ provider: 'outlook', businessProfileId: profile.id }),
      ]);
      setMailStatuses({
        gmail: {
          status: String(gmail?.status || 'not_connected'),
          connected_email: gmail?.connected_email ?? null,
        },
        outlook: {
          status: String(outlook?.status || 'not_connected'),
          connected_email: outlook?.connected_email ?? null,
        },
      });
    } catch (error) {
      setMailStatuses({
        gmail: { status: 'not_connected', connected_email: null },
        outlook: { status: 'not_connected', connected_email: null },
      });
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
      const message = typeof error?.message === 'string' ? error.message : 'Unable to load audit settings';
      Alert.alert('Unable to load audit settings', message);
    } finally {
      setLoadingAuditSettings(false);
    }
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

  useEffect(() => {
    if (!visible || isCreating || activeTab !== 'integrations' || !profile?.id) return;
    void loadIntegrationData();
    void loadMailIntegrationData();
    void loadMcpIntegrationData();
  }, [activeTab, isCreating, profile?.id, visible, isOverlord]);

  const getAccountingProviderStatus = (provider: IntegrationProvider) => {
    const isCurrent = activeIntegration?.provider === provider.key && activeIntegration.status !== 'disconnected';
    if (isCurrent) {
      if (activeIntegration.status === 'error') return { label: 'Error', dotColor: colors.reject };
      if (activeIntegration.status === 'expired') return { label: 'Needs Re-auth', dotColor: colors.warning };
      return { label: 'Connected', dotColor: colors.success };
    }
    if (!provider.available) return { label: 'Disabled', dotColor: colors.mutedForeground };
    return { label: 'Not Connected', dotColor: colors.mutedForeground };
  };

  const connectAccountingProvider = async (provider: IntegrationProvider) => {
    if (!profile?.id) return;
    if (fixturesEnabled) {
      Alert.alert('Fixture mode', 'Provider OAuth is disabled in fixture mode.');
      return;
    }

    if (activeIntegration && activeIntegration.provider !== provider.key) {
      Alert.alert(
        'Switch provider',
        `Disconnect ${titleCase(activeIntegration.provider)} and connect ${provider.display_name}?`,
        [
          { text: 'Cancel', style: 'cancel' },
          {
            text: 'Switch',
            style: 'destructive',
            onPress: () => {
              void disconnectAccountingProvider(true).then(() => void connectAccountingProvider(provider));
            },
          },
        ]
      );
      return;
    }

    setConnectingIntegration(true);
    try {
      const result = await connectIntegration({
        provider: provider.key,
        businessProfileId: profile.id,
        redirectUri: 'https://console.stimulir.com/integrations/callback',
      });
      await openInAppAuthUrl(result.auth_url);
      Alert.alert(
        'Continue after OAuth',
        'After completing provider OAuth in the browser, return here and tap Verify.'
      );
      await loadIntegrationData();
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Failed to start connection';
      Alert.alert('Connect failed', message);
    } finally {
      setConnectingIntegration(false);
    }
  };

  const connectMailProvider = async (provider: MailProvider) => {
    if (!profile?.id) return;
    if (fixturesEnabled) {
      Alert.alert('Fixture mode', 'Provider OAuth is disabled in fixture mode.');
      return;
    }

    setConnectingMailProvider(provider);
    try {
      const result = await startMailOAuth({
        provider,
        businessProfileId: profile.id,
        referrerUrl: 'https://console.stimulir.com/profiles',
      });
      const authUrl = (result as any)?.authorization_url || (result as any)?.auth_url;
      if (!authUrl) {
        Alert.alert('Connect failed', `No auth URL returned for ${MAIL_PROVIDER_META[provider].label}`);
        return;
      }
      await openInAppAuthUrl(String(authUrl));
      Alert.alert(
        'Continue after OAuth',
        `Complete ${MAIL_PROVIDER_META[provider].label} OAuth in the browser, then return to the app.`
      );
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
        [provider]: { status: 'not_connected', connected_email: null },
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

  const verifyAccountingProvider = async (providerKey: string) => {
    if (!profile?.id || fixturesEnabled) return;
    setConnectingIntegration(true);
    try {
      await verifyNangoIntegration({
        provider: providerKey,
        businessProfileId: profile.id,
      });
      await loadIntegrationData();
      Alert.alert('Verified', 'Integration state refreshed from provider.');
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Verification failed';
      Alert.alert('Verify failed', message);
    } finally {
      setConnectingIntegration(false);
    }
  };

  const syncAccountingProvider = async () => {
    if (!activeIntegration?.id || fixturesEnabled) return;
    setSyncingIntegration(true);
    try {
      await resyncIntegration(activeIntegration.id);
      await loadIntegrationData();
      Alert.alert('Sync started', 'A fresh sync has been queued.');
    } catch (error: any) {
      const message = typeof error?.message === 'string' ? error.message : 'Sync failed';
      Alert.alert('Sync failed', message);
    } finally {
      setSyncingIntegration(false);
    }
  };

  const disconnectAccountingProvider = async (silent = false) => {
    if (!activeIntegration?.id) return;
    if (fixturesEnabled) {
      setActiveIntegration(null);
      return;
    }

    const run = async () => {
      try {
        await disconnectIntegration(activeIntegration.id);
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

  const mcpStatusLabel = (row?: EngineeringIntegrationConfig | null) => {
    if (!row) return 'Not connected';
    if (!row.has_token && !(row.config as any)?.installation_id) return 'Not connected';
    if (row.last_error) return 'Error';
    return 'Connected';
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
      await updateEngineeringIntegration({
        businessProfileId: profile.id,
        provider,
        enabled: false,
        token: '',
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
      Alert.alert('Continue after OAuth', 'After OAuth completes, return here and tap Verify.');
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
  const canEditAuditSettings =
    normalizedMemberRole === 'owner' ||
    normalizedMemberRole === 'accountant' ||
    normalizedMemberRole === 'admin';

  const submitDisabled = !name.trim() || saving;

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
        vendor_patterns: vendorPatterns,
        approval_workflows: {
          ...((profile?.approval_workflows as Record<string, unknown>) || {}),
          threshold: Number(approvalThreshold || '0') || 0,
          requires_approval: requiresApproval,
          approvers: workflowApprovers
            .split(',')
            .map((chunk) => chunk.trim())
            .filter(Boolean),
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
          approval_workflows: { threshold: 1000, requires_approval: true },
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

  const addVendorPatternEntry = () => {
    const key = vendorDraft.name.trim();
    const value = vendorDraft.category.trim();
    if (!key || !value) return;
    setVendorPatterns((prev) => ({ ...prev, [key]: value }));
    setVendorDraft({ name: '', category: '' });
  };

  const removeVendorPatternEntry = (key: string) => {
    setVendorPatterns((prev) => {
      const next = { ...prev };
      delete next[key];
      return next;
    });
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
      <Pressable style={styles.modalBackdrop} onPress={onClose}>
        <Pressable style={styles.editorCard} onPress={() => undefined}>
          <View style={styles.editorHeader}>
            <View style={styles.editorHeaderLeft}>
              <View style={styles.editorIconWrap}>
                <Icon name="building-2" size={16} color={colors.primary} strokeWidth={1.75} />
              </View>
              <View>
                <Text style={styles.editorTitle}>
                  {isCreating ? 'Create Business Profile' : 'Edit Business Profile'}
                </Text>
                {!isCreating ? (
                  <Text style={styles.editorVersion}>Version {Number(profile?.version || 1).toFixed(2)}</Text>
                ) : null}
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

          <ScrollView contentContainerStyle={styles.editorBody}>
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
                <View style={styles.inlineSection}>
                  <Text style={styles.inlineSectionTitle}>Accounting Integrations</Text>
                  <Text style={styles.tabPlaceholderBody}>
                    One active accounting provider per business. Connect, verify, sync, and switch providers from one surface.
                  </Text>

                  {loadingIntegrations ? (
                    <Text style={styles.tabPlaceholderBody}>Loading integrations...</Text>
                  ) : (
                    <View style={styles.integrationCardsStack}>
                      {integrationProviders.map((provider) => {
                        const isCurrent =
                          activeIntegration?.provider === provider.key && activeIntegration.status !== 'disconnected';
                        const isPreview = Boolean(provider.is_preview);
                        const status = getAccountingProviderStatus(provider);
                        const isNango = (provider.source || 'nango') === 'nango';
                        const canConnect = Boolean(provider.available && !activeIntegration);
                        const canSwitch = Boolean(provider.available && activeIntegration && !isCurrent);
                        const canSync = Boolean(isCurrent && activeIntegration?.status === 'active');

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
                                    <View style={styles.integrationPreviewBadge}>
                                      <Text style={styles.integrationPreviewBadgeText}>Preview</Text>
                                    </View>
                                  ) : null}
                                </View>
                                <Text style={styles.integrationProviderBlurb}>
                                  {ACCOUNTING_PROVIDER_META[provider.key]?.blurb || 'Accounting integration'}
                                </Text>
                                {isCurrent && activeIntegration?.tenant_name ? (
                                  <Text style={styles.integrationSubtleText} numberOfLines={1}>
                                    {activeIntegration.tenant_name}
                                  </Text>
                                ) : null}
                              </View>
                            </View>

                            <View style={styles.integrationChipRow}>
                              <IntegrationChip label="finance" />
                              <IntegrationChip label={`source: ${isNango ? 'nango' : 'tool'}`} />
                              <IntegrationChip label={status.label} />
                            </View>

                            {isCurrent && activeIntegration?.connected_at ? (
                              <View style={styles.integrationMetaRow}>
                                <Icon name="clock" size={12} color={colors.mutedForeground} />
                                <Text style={styles.integrationMetaText}>
                                  Connected {new Date(activeIntegration.connected_at).toLocaleDateString()}
                                </Text>
                              </View>
                            ) : null}
                            {isCurrent && activeIntegration?.last_sync_at ? (
                              <View style={styles.integrationMetaRow}>
                                <Icon name="refresh-cw" size={12} color={colors.mutedForeground} />
                                <Text style={styles.integrationMetaText}>
                                  Last sync {new Date(activeIntegration.last_sync_at).toLocaleDateString()}
                                </Text>
                              </View>
                            ) : null}
                            {isCurrent && activeIntegration?.error_message ? (
                              <View style={styles.integrationMetaRow}>
                                <Icon name="x" size={12} color={colors.reject} />
                                <Text style={[styles.integrationMetaText, styles.integrationMetaTextDanger]}>
                                  {activeIntegration.error_message}
                                </Text>
                              </View>
                            ) : null}

                            <View style={styles.integrationActionsWrap}>
                              {isCurrent ? (
                                <>
                                  <TouchableOpacity
                                    style={[styles.integrationActionBtn, styles.integrationActionBtnGhost]}
                                    onPress={() => void syncAccountingProvider()}
                                    disabled={syncingIntegration || !canSync}
                                  >
                                    <Icon name="refresh-cw" size={13} color={colors.foreground} />
                                    <Text style={styles.integrationActionGhostText}>
                                      {syncingIntegration ? 'Syncing…' : 'Sync Now'}
                                    </Text>
                                  </TouchableOpacity>
                                  {isNango ? (
                                    <TouchableOpacity
                                      style={[styles.integrationActionBtn, styles.integrationActionBtnPrimary]}
                                      onPress={() => void verifyAccountingProvider(provider.key)}
                                      disabled={connectingIntegration}
                                    >
                                      <Text style={styles.integrationActionPrimaryText}>Verify</Text>
                                    </TouchableOpacity>
                                  ) : null}
                                  <TouchableOpacity
                                    style={[styles.integrationActionBtn, styles.integrationActionBtnGhost]}
                                    onPress={() => void disconnectAccountingProvider()}
                                    disabled={connectingIntegration}
                                  >
                                    <Icon name="link-off" size={13} color={colors.mutedForeground} />
                                    <Text style={styles.integrationActionGhostText}>Disconnect</Text>
                                  </TouchableOpacity>
                                </>
                              ) : canConnect || canSwitch ? (
                                <TouchableOpacity
                                  style={[styles.integrationActionBtn, styles.integrationActionBtnPrimary]}
                                  onPress={() => void connectAccountingProvider(provider)}
                                  disabled={connectingIntegration}
                                >
                                  <Text style={styles.integrationActionPrimaryText}>
                                    {connectingIntegration ? (canSwitch ? 'Switching…' : 'Connecting…') : canSwitch ? 'Switch' : 'Connect'}
                                  </Text>
                                </TouchableOpacity>
                              ) : (
                                <TouchableOpacity
                                  style={[styles.integrationActionBtn, styles.integrationActionBtnDisabled]}
                                  disabled
                                >
                                  <Text style={styles.integrationActionDisabledText}>
                                    {provider.available ? 'Connect' : 'Disabled'}
                                  </Text>
                                </TouchableOpacity>
                              )}
                            </View>
                          </View>
                        );
                      })}
                    </View>
                  )}

                  <Text style={styles.integrationFootnote}>Only one accounting integration per business is allowed.</Text>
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
                      const isPreview = providerToggle?.is_preview ?? meta.preview;
                      const providerEnabled = providerToggle?.enabled ?? (providerKey === 'gmail');
                      const mailStatus = mailStatuses[providerKey] || { status: 'not_connected', connected_email: null };
                      const isConnected = providerEnabled && mailStatus.status === 'connected';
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
                                  <View style={styles.integrationPreviewBadge}>
                                    <Text style={styles.integrationPreviewBadgeText}>Preview</Text>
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
                          {!isPreview && mailStatus.connected_email ? (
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

                {isOverlord ? (
                  <View style={styles.inlineSection}>
                    <Text style={styles.inlineSectionTitle}>Agent Tools (MCP)</Text>
                    <Text style={styles.tabPlaceholderBody}>
                      Per-business MCP connections. Tools may be used by Context Studio depending on workspace.
                      Visible to Overlord users only.
                    </Text>

                    {loadingMcpIntegrations ? (
                      <Text style={styles.tabPlaceholderBody}>Loading MCP integrations...</Text>
                    ) : (
                      <View style={styles.integrationCardsStack}>
                        {MCP_ITEMS.map((item) => {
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

            {activeTab === 'vendors' ? (
              <>
                <View style={styles.inlineSection}>
                  <Text style={styles.inlineSectionTitle}>Add Vendor Pattern</Text>
                  <View style={styles.doubleFieldRow}>
                    <View style={[styles.fieldGroup, styles.halfField]}>
                      <Text style={styles.fieldLabel}>Vendor</Text>
                      <TextInput
                        value={vendorDraft.name}
                        onChangeText={(value) => setVendorDraft((prev) => ({ ...prev, name: value }))}
                        placeholder="Vendor name"
                        placeholderTextColor={colors.mutedForeground}
                        style={styles.input}
                      />
                    </View>
                    <View style={[styles.fieldGroup, styles.halfField]}>
                      <Text style={styles.fieldLabel}>Category</Text>
                      <TextInput
                        value={vendorDraft.category}
                        onChangeText={(value) => setVendorDraft((prev) => ({ ...prev, category: value }))}
                        placeholder="Category"
                        placeholderTextColor={colors.mutedForeground}
                        style={styles.input}
                      />
                    </View>
                  </View>
                  <TouchableOpacity
                    style={[styles.saveBtn, (!vendorDraft.name.trim() || !vendorDraft.category.trim()) && styles.saveBtnDisabled]}
                    onPress={addVendorPatternEntry}
                    disabled={!vendorDraft.name.trim() || !vendorDraft.category.trim()}
                  >
                    <Icon name="plus" size={13} color={colors.primaryForeground} />
                    <Text style={styles.saveText}>Add Pattern</Text>
                  </TouchableOpacity>
                </View>

                <View style={styles.inlineSection}>
                  <Text style={styles.inlineSectionTitle}>Vendor Patterns</Text>
                  {Object.keys(vendorPatterns).length === 0 ? (
                    <Text style={styles.tabPlaceholderBody}>No vendor patterns yet.</Text>
                  ) : (
                    Object.entries(vendorPatterns).map(([vendor, category]) => (
                      <View key={vendor} style={styles.rowWithAction}>
                        <View style={styles.rowWithActionText}>
                          <Text style={styles.rowPrimaryText}>{vendor}</Text>
                          <Text style={styles.rowSecondaryText}>{String(category)}</Text>
                        </View>
                        <TouchableOpacity
                          style={styles.memberRemoveBtn}
                          onPress={() => removeVendorPatternEntry(vendor)}
                        >
                          <Icon name="x" size={14} color={colors.mutedForeground} />
                        </TouchableOpacity>
                      </View>
                    ))
                  )}
                </View>
              </>
            ) : null}

            {activeTab === 'workflows' ? (
              <>
                <View style={styles.inlineSection}>
                  <Text style={styles.inlineSectionTitle}>Approval Workflow</Text>
                  <View style={styles.doubleFieldRow}>
                    <View style={[styles.fieldGroup, styles.halfField]}>
                      <Text style={styles.fieldLabel}>Threshold</Text>
                      <TextInput
                        value={approvalThreshold}
                        onChangeText={setApprovalThreshold}
                        placeholder="1000"
                        placeholderTextColor={colors.mutedForeground}
                        style={styles.input}
                        keyboardType="numeric"
                      />
                    </View>
                    <View style={[styles.fieldGroup, styles.halfField]}>
                      <Text style={styles.fieldLabel}>Requires Approval</Text>
                      <TouchableOpacity
                        style={[styles.selectField, !requiresApproval && styles.selectFieldInactive]}
                        onPress={() => setRequiresApproval((prev) => !prev)}
                      >
                        <Text style={styles.selectText}>{requiresApproval ? 'Enabled' : 'Disabled'}</Text>
                        <Icon name={requiresApproval ? 'check' : 'minus'} size={14} color={colors.mutedForeground} />
                      </TouchableOpacity>
                    </View>
                  </View>
                  <View style={styles.fieldGroup}>
                    <Text style={styles.fieldLabel}>Approvers (comma-separated)</Text>
                    <TextInput
                      value={workflowApprovers}
                      onChangeText={setWorkflowApprovers}
                      placeholder="finance@company.com, owner@company.com"
                      placeholderTextColor={colors.mutedForeground}
                      style={styles.input}
                    />
                  </View>
                </View>

                <View style={styles.inlineSection}>
                  <Text style={styles.inlineSectionTitle}>Audit Mode by Domain</Text>
                  <Text style={styles.tabPlaceholderBody}>
                    Choose whether new tasks default to timeline audit or retro video audit.
                  </Text>
                  {!isCreating && loadingAuditSettings ? (
                    <Text style={styles.tabPlaceholderBody}>Loading audit settings...</Text>
                  ) : null}

                  {([
                    { key: 'finance_mode' as const, label: 'Finance' },
                    { key: 'growth_mode' as const, label: 'Growth' },
                  ]).map(({ key, label }) => {
                    const disabled = isCreating || loadingAuditSettings || !canEditAuditSettings;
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
                                  disabled && styles.auditModeBtnDisabled,
                                ]}
                                disabled={disabled}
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
                  {!isCreating && !canEditAuditSettings ? (
                    <Text style={styles.auditHintText}>Only owner/accountant can change audit mode.</Text>
                  ) : null}
                </View>
              </>
            ) : null}

            {activeTab === 'patterns' ? (
              <View style={styles.inlineSection}>
                <Text style={styles.inlineSectionTitle}>Profile Statistics</Text>
                {loadingStats ? (
                  <Text style={styles.tabPlaceholderBody}>Loading statistics...</Text>
                ) : stats ? (
                  <>
                    <View style={styles.statsRow}>
                      <View style={styles.statsCell}>
                        <Text style={styles.statsValue}>{stats.total_tasks}</Text>
                        <Text style={styles.statsLabel}>Tasks</Text>
                      </View>
                      <View style={styles.statsCell}>
                        <Text style={styles.statsValue}>{stats.pending_tasks}</Text>
                        <Text style={styles.statsLabel}>Pending</Text>
                      </View>
                      <View style={styles.statsCell}>
                        <Text style={styles.statsValue}>{Math.round((stats.verification_rate || 0) * 100)}%</Text>
                        <Text style={styles.statsLabel}>Verification</Text>
                      </View>
                    </View>
                    <View style={styles.rowWithAction}>
                      <View style={styles.rowWithActionText}>
                        <Text style={styles.rowPrimaryText}>Top Vendor</Text>
                        <Text style={styles.rowSecondaryText}>
                          {stats.top_vendors?.[0]?.name || 'None'} ({stats.top_vendors?.[0]?.count || 0})
                        </Text>
                      </View>
                    </View>
                    <View style={styles.rowWithAction}>
                      <View style={styles.rowWithActionText}>
                        <Text style={styles.rowPrimaryText}>Top Category</Text>
                        <Text style={styles.rowSecondaryText}>
                          {stats.top_categories?.[0]?.name || 'None'} ({stats.top_categories?.[0]?.count || 0})
                        </Text>
                      </View>
                    </View>
                  </>
                ) : (
                  <Text style={styles.tabPlaceholderBody}>No statistics available yet.</Text>
                )}
              </View>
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
        </Pressable>
      </Pressable>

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

  if (!uri || errored) {
    return <Text style={styles.integrationLogoFallback}>{fallback}</Text>;
  }

  return (
    <View style={styles.integrationLogoInner}>
      <SvgUri
        uri={uri}
        width="100%"
        height="100%"
        onError={() => setErrored(true)}
      />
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
  profileFooterDot: {
    ...typography.caption,
    color: colors.mutedForeground,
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

  modalBackdrop: {
    flex: 1,
    backgroundColor: colors.overlay,
    alignItems: 'center',
    justifyContent: 'center',
    padding: spacing.md,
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
  editorVersion: {
    ...typography.caption,
    color: colors.mutedForeground,
    marginTop: 1,
    fontWeight: '500',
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
    opacity: 0.72,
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
  optionRowTextActive: {
    fontWeight: '700',
  },
});
