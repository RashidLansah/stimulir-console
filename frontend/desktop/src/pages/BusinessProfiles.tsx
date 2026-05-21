import React, { useEffect, useState } from 'react';
import {
  BusinessProfileCard,
  BusinessProfile,
  ConnectedIntegrationStack,
  getActiveProfileIntegrations,
  getProfileIntegrationDisplayName,
} from '@/components/profile/BusinessProfileCard';
import { BusinessProfileEditor } from '@/components/profile/BusinessProfileEditor';
import { InferenceSettings } from '@/components/profile/InferenceSettings';
import { UserProfile } from '@/components/auth/UserProfile';
// MFASetup is now in BusinessProfileEditor Workflows tab
import { BusinessSwitcher } from '@/components/profile/BusinessSwitcher';
import { StimulirLogo } from '@/components/brand/StimulirLogo';
import { useToast } from '@/components/ui/toaster';
import apiClient from '@/lib/api/client';
import { cn } from '@/lib/utils';
import { useIsMobile } from '@/lib/hooks/useIsMobile';
import { resolveLastOpsLaunchPath } from '@/lib/ops/routing';
import { MobileBottomTabs } from '@/pages/mobile/components/MobileBottomTabs';
import { useBusinessAiAccess } from '@/lib/hooks/useBusinessAiAccess';
import { useBusiness } from '@/lib/business-context';
import { isGovernModeEnabled } from '@/lib/govern-mode';
import { BillingPlansPanel } from '@/pages/Billing';
import { PreviewIndicator } from '@/components/ui/preview-indicator';
import {
  AdaptiveExecutionLineageCard,
  type BusinessAdaptiveExecutionLineage,
} from '@/components/admin/AdaptiveExecutionLineageCard';
import {
  ArrowLeft,
  Plus,
  Building2,
  Brain,
  BriefcaseBusiness,
  Clock3,
  Cpu,
  FileCheck2,
  Search,
  TrendingUp,
  Activity,
  PieChart,
  Link2Off,
  CheckCircle2,
  MapPin,
  ShieldCheck,
  Workflow,
} from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom';

interface ProfileStats {
  total_tasks: number;
  pending_tasks: number;
  approved_tasks: number;
  rejected_tasks: number;
  needs_context_tasks: number;
  avg_confidence: number;
  verification_rate: number;
}

interface BrowserContextRequestItem {
  id: string;
  task_id: string;
  status: string;
  domains: string[];
  expires_at: string;
  needs_reauth: boolean;
  reauth_message?: string | null;
}

type EditorTab = 'general' | 'vendors' | 'workflows' | 'memory' | 'team' | 'integrations' | 'api-keys';
type LegacyEditorTab = EditorTab | 'patterns';
type ProfileViewTab = 'overview' | 'adaptive-memory' | 'adaptive-inference' | 'billing';

export function BusinessProfiles() {
  const [profiles, setProfiles] = useState<BusinessProfile[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedProfile, setSelectedProfile] = useState<BusinessProfile | null>(null);
  const [selectedStats, setSelectedStats] = useState<ProfileStats | null>(null);
  const [selectedLineage, setSelectedLineage] = useState<BusinessAdaptiveExecutionLineage | null>(null);
  const [contextRequests, setContextRequests] = useState<BrowserContextRequestItem[]>([]);
  const [contextLoading, setContextLoading] = useState(false);
  const [lineageLoading, setLineageLoading] = useState(false);
  const [isEditorOpen, setIsEditorOpen] = useState(false);
  const [isCreating, setIsCreating] = useState(false);
  const [editorTab, setEditorTab] = useState<EditorTab>('general');
  const [searchQuery, setSearchQuery] = useState('');
  const [profileViewTab, setProfileViewTab] = useState<ProfileViewTab>('overview');

  const { addToast } = useToast();
  const isMobile = useIsMobile();
  const navigate = useNavigate();
  const location = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();
  const editorStateKey = 'stimulir:business_profiles_editor:v1';
  const [editorRestoreDone, setEditorRestoreDone] = useState(false);
  const { activeProfile: contextActiveProfile, refreshProfiles, setActiveProfile } = useBusiness();
  const aiAccessProfileId = selectedProfile?.id ?? contextActiveProfile?.id ?? null;
  const {
    data: selectedAiAccessData,
    loading: selectedAiAccessLoading,
    availableWorkspaceDomains,
    defaultWorkspace,
    getFeature,
  } = useBusinessAiAccess({
    businessProfileId: aiAccessProfileId,
    enabled: Boolean(aiAccessProfileId),
  });
  const governModeEnabled = isGovernModeEnabled(contextActiveProfile);

  const resolveOpsDomain = (): 'finance' | 'engineering' | 'growth' | 'legal' => {
    const available: Array<'finance' | 'engineering' | 'growth' | 'legal'> =
      availableWorkspaceDomains.length > 0 ? availableWorkspaceDomains : ['finance'];
    let ops: 'finance' | 'engineering' | 'growth' | 'legal' = defaultWorkspace;
    try {
      const last =
        localStorage.getItem('stimulir_last_ops_workspace') ||
        localStorage.getItem('stimulir_last_ops_domain');
      const lastDomain =
        last === 'finance' || last === 'engineering' || last === 'growth' || last === 'legal'
          ? (last as 'finance' | 'engineering' | 'growth' | 'legal')
          : null;
      if (lastDomain && available.includes(lastDomain)) {
        ops = lastDomain;
      } else if (!available.includes(ops)) {
        ops = available[0];
      }
    } catch {
      // ignore
    }
    return ops;
  };

  const resolveBasePrefix = (): '/ops' | '/mobile' => {
    try {
      const lastBase = localStorage.getItem('stimulir_last_ops_base') || '';
      if (lastBase.startsWith('/mobile/')) return '/mobile';
    } catch {
      // ignore
    }
    return '/ops';
  };

  const resolveBasePath = (): string => {
    const prefix = resolveBasePrefix();
    const domain = resolveOpsDomain();
    return `${prefix}/${domain}`;
  };

  const resolveWorkspaceBackPath = (): string => {
    return resolveLastOpsLaunchPath(resolveOpsDomain(), {
      businessProfileId: selectedProfile?.id ?? null,
      forcePrimaryMode: 'chat',
      freshSession: true,
    });
  };

  useEffect(() => {
    // Ensure portals (dialogs/popovers) inherit the same theme tokens.
    document.documentElement.classList.add('finance-ops-theme');
    document.body.classList.add('finance-ops-theme');
    return () => {
      document.documentElement.classList.remove('finance-ops-theme');
      document.body.classList.remove('finance-ops-theme');
    };
  }, []);

  useEffect(() => {
    if (!isMobile || !isEditorOpen) return;

    const html = document.documentElement;
    const body = document.body;
    const previousHtmlOverflow = html.style.overflow;
    const previousBodyOverflow = body.style.overflow;
    const previousBodyOverscroll = body.style.overscrollBehavior;

    html.style.overflow = 'hidden';
    body.style.overflow = 'hidden';
    body.style.overscrollBehavior = 'none';

    return () => {
      html.style.overflow = previousHtmlOverflow;
      body.style.overflow = previousBodyOverflow;
      body.style.overscrollBehavior = previousBodyOverscroll;
    };
  }, [isEditorOpen, isMobile]);

  useEffect(() => {
    fetchProfiles();
  }, []);

  useEffect(() => {
    const tabParam = searchParams.get('tab');
    const requestedTab: ProfileViewTab =
      tabParam === 'billing'
        ? 'billing'
        : tabParam === 'adaptive-memory'
          ? 'adaptive-memory'
          : tabParam === 'adaptive-inference'
            ? 'adaptive-inference'
            : 'overview';
    setProfileViewTab(requestedTab);
  }, [searchParams]);

  useEffect(() => {
    if (selectedProfile || profiles.length === 0) return;
    void handleProfileSelect(profiles[0]);
  }, [profiles, selectedProfile]);

  useEffect(() => {
    if (editorRestoreDone || loading) return;
    try {
      const raw = localStorage.getItem(editorStateKey);
      if (!raw) {
        setEditorRestoreDone(true);
        return;
      }
      const parsed = JSON.parse(raw) as {
        open?: boolean;
        is_creating?: boolean;
        selected_profile_id?: string | null;
        active_tab?: LegacyEditorTab;
      };
      if (parsed.active_tab) {
        setEditorTab(parsed.active_tab === 'patterns' ? 'memory' : parsed.active_tab);
      }
      if (!parsed.open) {
        setEditorRestoreDone(true);
        return;
      }

      const creating = Boolean(parsed.is_creating);
      setIsCreating(creating);

      if (creating) {
        setIsEditorOpen(true);
        setEditorRestoreDone(true);
        return;
      }

      const selectedProfileId = String(parsed.selected_profile_id || '').trim();
      if (!selectedProfileId) {
        setEditorRestoreDone(true);
        return;
      }
      const match = profiles.find((item) => item.id === selectedProfileId);
      if (!match) {
        setEditorRestoreDone(true);
        return;
      }

      setSelectedProfile(match);
      setSelectedLineage(null);
      void fetchProfileStats(match.id);
      void fetchBrowserContextRequests(match.id);
      setIsEditorOpen(true);
    } catch {
      // ignore
    } finally {
      setEditorRestoreDone(true);
    }
  }, [editorRestoreDone, loading, profiles]);

  useEffect(() => {
    if (!editorRestoreDone) return;
    try {
      localStorage.setItem(
        editorStateKey,
        JSON.stringify({
          open: isEditorOpen,
          is_creating: isCreating,
          selected_profile_id: selectedProfile?.id || null,
          active_tab: editorTab,
          updated_at: new Date().toISOString(),
        })
      );
    } catch {
      // ignore
    }
  }, [editorTab, isCreating, isEditorOpen, selectedProfile?.id]);

  const fetchProfiles = async () => {
    try {
      const response = await apiClient.get('/api/v1/business-profiles/');
      const nextProfiles = response.data as BusinessProfile[];
      setProfiles(nextProfiles);
      setSelectedProfile((current) => {
        if (!current) return current;
        return nextProfiles.find((profile) => profile.id === current.id) || current;
      });
    } catch (error) {
      console.error('Failed to fetch profiles:', error);
      addToast('Failed to load business profiles', 'error');
    } finally {
      setLoading(false);
    }
  };

  const fetchProfileStats = async (profileId: string) => {
    try {
      const response = await apiClient.get(`/api/v1/business-profiles/${profileId}/stats`);
      setSelectedStats(response.data);
    } catch (error) {
      console.error('Failed to fetch profile stats:', error);
    }
  };

  const fetchBrowserContextRequests = async (profileId: string) => {
    setContextLoading(true);
    try {
      const response = await apiClient.get('/api/v1/browser-context/pending', {
        params: { business_profile_id: profileId },
      });
      setContextRequests(response.data.requests || []);
    } catch (error) {
      console.error('Failed to fetch browser context requests:', error);
      setContextRequests([]);
    } finally {
      setContextLoading(false);
    }
  };

  const fetchAdaptiveMemoryLineage = async (profileId: string) => {
    setLineageLoading(true);
    try {
      const response = await apiClient.get(`/api/v1/business-profiles/${profileId}/adaptive-execution/lineage`);
      setSelectedLineage(response.data);
    } catch (error) {
      console.error('Failed to fetch adaptive memory lineage:', error);
      setSelectedLineage(null);
    } finally {
      setLineageLoading(false);
    }
  };

  const handleProfileSelect = async (profile: BusinessProfile) => {
    setSelectedProfile(profile);
    setSelectedLineage(null);
    await Promise.all([
      fetchProfileStats(profile.id),
      fetchBrowserContextRequests(profile.id),
    ]);
  };

  const handleCreateProfile = async (data: Partial<BusinessProfile>) => {
    try {
      const response = await apiClient.post('/api/v1/business-profiles/', data);
      setProfiles(prev => [response.data, ...prev]);
      await refreshProfiles();
      addToast('Business profile created successfully', 'success');
    } catch (error) {
      console.error('Failed to create profile:', error);
      addToast('Failed to create profile', 'error');
      throw error;
    }
  };

  const handleUpdateProfile = async (data: Partial<BusinessProfile>) => {
    if (!selectedProfile) return;

    try {
      const response = await apiClient.put(`/api/v1/business-profiles/${selectedProfile.id}`, data);
      setProfiles(prev => prev.map(p => p.id === selectedProfile.id ? response.data : p));
      setSelectedProfile(response.data);
      if (contextActiveProfile?.id === response.data.id) {
        setActiveProfile(response.data);
      }
      await refreshProfiles();
      addToast('Profile updated successfully', 'success');
    } catch (error: any) {
      console.error('Failed to update profile:', error);
      const detail =
        error?.response?.data?.detail ||
        error?.response?.data?.message ||
        'Failed to update profile';
      addToast(String(detail), 'error');
      throw error;
    }
  };

  const handleMarkReauth = async (requestId: string) => {
    try {
      await apiClient.post(`/api/v1/browser-context/${requestId}/mark-needs-reauth`);
      addToast('Browser context marked for reauth', 'success');
      if (selectedProfile) {
        await fetchBrowserContextRequests(selectedProfile.id);
      }
    } catch (error) {
      console.error('Failed to mark reauth:', error);
      addToast('Failed to mark reauth', 'error');
    }
  };

  const filteredProfiles = profiles.filter(p =>
    p.name.toLowerCase().includes(searchQuery.toLowerCase()) ||
    p.industry?.toLowerCase().includes(searchQuery.toLowerCase())
  );
  const selectedActiveIntegrations = selectedProfile ? getActiveProfileIntegrations(selectedProfile) : [];
  const selectedGovernModeEnabled = isGovernModeEnabled(selectedProfile);
  const selectedProfileLocation = String(selectedProfile?.metadata?.location || '').trim();
  const selectedProfileSize = String(selectedProfile?.metadata?.size || '').trim();
  const selectedCompanyRecord = selectedProfile ? resolveCompanyRecord(selectedProfile) : null;
  const selectedProfilePatternCount = selectedProfile
    ? Object.keys(selectedProfile.context_patterns || {}).length
    : 0;
  const selectedProfileRuleCount = selectedProfile
    ? Object.keys(selectedProfile.vendor_patterns || {}).length + Object.keys(selectedProfile.entity_mappings || {}).length
    : 0;
  const selectedWorkspaceLabels = availableWorkspaceDomains.length > 0
    ? availableWorkspaceDomains.map(formatOpsDomainLabel)
    : [formatOpsDomainLabel(defaultWorkspace)];
  const selectedIntegrationLabels = selectedActiveIntegrations.map(getProfileIntegrationDisplayName);
  const selectedActiveAdapterCount = selectedLineage?.summary?.active_manifests ?? 0;
  const selectedActivePolicyCount = selectedLineage?.summary?.active_policies ?? 0;
  const adaptiveComputeFeature = getFeature('adaptive_compute');
  const adaptiveComputeAccessPending = Boolean(selectedProfile && selectedAiAccessLoading && !selectedAiAccessData);
  const adaptiveMemoryVisible = adaptiveComputeAccessPending || Boolean(adaptiveComputeFeature?.accessible);
  const adaptiveMemoryPreview = adaptiveMemoryVisible && Boolean(adaptiveComputeFeature?.is_preview);
  const profileTabs: Array<{
    key: ProfileViewTab;
    label: string;
    preview: boolean;
    icon?: React.ComponentType<{ className?: string }>;
  }> = [
    { key: 'overview', label: 'Overview', preview: false },
    ...(adaptiveMemoryVisible
      ? [{ key: 'adaptive-memory' as const, label: 'Adaptive Memory', preview: adaptiveMemoryPreview }]
      : []),
    { key: 'adaptive-inference', label: 'Adaptive Inference', preview: false, icon: Cpu },
    { key: 'billing', label: 'Billing', preview: false },
  ];

  const setBusinessViewTab = (nextTab: ProfileViewTab) => {
    setProfileViewTab(nextTab);
    const nextParams = new URLSearchParams(searchParams);
    if (nextTab === 'billing') {
      nextParams.set('tab', 'billing');
    } else if (nextTab === 'adaptive-memory') {
      nextParams.set('tab', 'adaptive-memory');
    } else if (nextTab === 'adaptive-inference') {
      nextParams.set('tab', 'adaptive-inference');
    } else {
      nextParams.delete('tab');
    }
    setSearchParams(nextParams, { replace: true });
  };

  useEffect(() => {
    if (profileViewTab !== 'adaptive-memory' || adaptiveMemoryVisible) return;
    setBusinessViewTab('overview');
  }, [adaptiveMemoryVisible, profileViewTab]);

  useEffect(() => {
    if (!selectedProfile) {
      setSelectedLineage(null);
      setLineageLoading(false);
      return;
    }
    if (adaptiveComputeAccessPending) return;
    if (!adaptiveMemoryVisible) {
      setSelectedLineage(null);
      setLineageLoading(false);
      return;
    }
    void fetchAdaptiveMemoryLineage(selectedProfile.id);
  }, [adaptiveComputeAccessPending, adaptiveMemoryVisible, selectedProfile?.id]);

  if (loading) {
    return (
      <div className="flex items-center justify-center h-screen bg-background">
        <div className="flex flex-col items-center gap-4">
          <div className="w-12 h-12 border-4 border-primary border-t-transparent rounded-full animate-spin" />
          <p className="text-muted-foreground">Loading profiles...</p>
        </div>
      </div>
    );
  }

  // On mobile, render the tab strip as either a 2-col, 3-col, or 2x2 grid so
  // labels never overflow when 3 or 4 tabs are present.
  const mobileTabsGridClass =
    profileTabs.length === 2
      ? 'grid grid-cols-2 gap-1'
      : profileTabs.length === 3
        ? 'grid grid-cols-3 gap-1'
        : 'grid grid-cols-2 grid-rows-2 gap-1';

  return (
    <div className={cn('finance-ops-theme bg-background', isMobile ? 'h-[100dvh] flex flex-col overflow-hidden' : 'min-h-screen')}>
      {/* Header */}
      <header className="fixed inset-x-0 top-0 z-30 border-b border-border bg-card/95 px-3 py-3 backdrop-blur sm:px-4 sm:py-3 lg:px-6 lg:py-4">
        <div className="mx-auto max-w-[1480px] 2xl:max-w-[1560px]">
          {/* Mobile header: company dropdown + + button */}
          <div className="flex sm:hidden items-center justify-between gap-3">
            <div className="min-w-0 flex-1">
              <div>
                <div className="text-sm font-bold text-foreground">View Profile</div>
                <div className="text-xs text-muted-foreground">Manage all profiles</div>
              </div>
            </div>
            <button
              onClick={() => { setEditorTab('general'); setIsCreating(true); setIsEditorOpen(true); }}
              className="inline-flex h-10 w-10 items-center justify-center rounded-xl bg-primary text-primary-foreground hover:bg-primary/90 transition-colors"
              aria-label="New profile"
              title="New profile"
            >
              <Plus className="w-4 h-4" />
            </button>
          </div>

          {/* Desktop header */}
          <div className="hidden sm:flex items-center justify-between gap-4">
            <div className="flex min-w-0 items-center gap-3">
              <button
                type="button"
                onClick={() => navigate(resolveWorkspaceBackPath())}
                className="inline-flex h-10 w-10 items-center justify-center rounded-xl border border-border bg-card text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground"
                aria-label="Back"
                title="Back"
              >
                <ArrowLeft className="h-4 w-4" />
              </button>
              <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-card shadow-sm ring-1 ring-border">
                <StimulirLogo to="/" size={22} />
              </div>
              <div className="min-w-0">
                <p className="text-[28px] font-semibold leading-none text-foreground">Business Profiles</p>
                <p className="mt-1 text-sm text-muted-foreground">Manage your organization contexts</p>
              </div>
            </div>

            <div className="flex items-center gap-3">
              <BusinessSwitcher variant="header" />
              <div className="h-6 w-px bg-border" />
              <button
                onClick={() => { setEditorTab('general'); setIsCreating(true); setIsEditorOpen(true); }}
                className="flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-xl hover:bg-primary/90 transition-colors"
              >
                <Plus className="w-4 h-4" />
                New Profile
              </button>
              <div className="h-6 w-px bg-border" />
              <UserProfile />
            </div>
          </div>
        </div>
      </header>

      <div
        className={cn(
          'mx-auto max-w-[1480px] px-3 pt-24 py-4 sm:px-6 sm:pt-28 sm:py-6 lg:pt-32 2xl:max-w-[1560px]',
          isMobile
            ? cn(
                'flex-1 min-h-0 pb-[calc(4rem+env(safe-area-inset-bottom)+12px)]',
                isEditorOpen ? 'overflow-hidden overscroll-none' : 'overflow-y-auto'
              )
            : ''
        )}
      >
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-[320px_minmax(0,1fr)] xl:gap-6 2xl:grid-cols-[340px_minmax(0,1fr)] 2xl:gap-8">
          {/* Left: Profile List */}
          <div className="w-full">
            {/* Search */}
            <div className="relative mb-4">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search profiles..."
                className="w-full pl-10 pr-4 py-2.5 bg-card border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/50"
              />
            </div>

            {/* Profile Cards */}
            <div className="space-y-3">
              <AnimatePresence mode="popLayout">
                {filteredProfiles.map((profile, index) => (
                  <motion.div
                    key={profile.id}
                    initial={{ opacity: 0, y: 20 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0, y: -20 }}
                    transition={{ delay: index * 0.05 }}
                  >
                    <BusinessProfileCard
                      profile={profile}
                      isSelected={selectedProfile?.id === profile.id}
                      onClick={() => handleProfileSelect(profile)}
                      onSettings={() => { setSelectedProfile(profile); setEditorTab('general'); setIsCreating(false); setIsEditorOpen(true); }}
                    />
                  </motion.div>
                ))}
              </AnimatePresence>

              {filteredProfiles.length === 0 && (
                <div className="text-center py-12 text-muted-foreground">
                  <Building2 className="w-12 h-12 mx-auto mb-3 opacity-50" />
                  <p className="font-medium">No profiles found</p>
                  <p className="text-sm">Create your first business profile to get started</p>
                </div>
              )}
            </div>
          </div>

          {/* Right: Stats Panel */}
          <div className="flex-1">
            {selectedProfile ? (
              <motion.div
                initial={{ opacity: 0, x: 20 }}
                animate={{ opacity: 1, x: 0 }}
                className="min-w-0 overflow-hidden rounded-xl border border-border bg-card p-4 sm:p-6"
              >
                <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between mb-5 sm:mb-6">
                  <div className="min-w-0">
                    <h2 className="text-xl sm:text-2xl font-bold text-foreground truncate">{selectedProfile.name}</h2>
                    {selectedProfile.industry && (
                      <p className="text-sm text-muted-foreground truncate">{selectedProfile.industry}</p>
                    )}
                  </div>
                  <div className="flex w-full flex-col gap-2 sm:w-auto sm:flex-row">
                    <button
                      onClick={() => { setEditorTab('general'); setIsCreating(false); setIsEditorOpen(true); }}
                      className="w-full sm:w-auto px-4 py-2 border border-border rounded-xl hover:bg-secondary transition-colors font-semibold"
                    >
                      Edit Profile
                    </button>
                  </div>
                </div>

                <div className="mb-5">
                  <div
                    className={cn(
                      'rounded-xl border border-border bg-secondary/35 p-1',
                      isMobile ? mobileTabsGridClass : 'inline-flex'
                    )}
                  >
                    {profileTabs.map((tab) => {
                      const TabIcon = tab.icon;
                      return (
                        <button
                          key={tab.key}
                          onClick={() => setBusinessViewTab(tab.key)}
                          aria-label={tab.preview ? `${tab.label} preview` : tab.label}
                          className={cn(
                            'rounded-lg font-semibold transition-colors',
                            isMobile
                              ? 'min-h-[42px] min-w-0 overflow-hidden px-1.5 py-1.5 text-center text-[11px] leading-tight'
                              : tab.key === 'adaptive-memory'
                                ? 'min-w-[138px] px-3 py-2 text-sm'
                                : tab.key === 'adaptive-inference'
                                  ? 'min-w-[150px] px-3 py-2 text-sm'
                                  : 'min-w-[108px] px-3 py-2 text-sm',
                            profileViewTab === tab.key
                              ? 'bg-card text-foreground shadow-sm ring-1 ring-primary/20'
                              : 'text-muted-foreground hover:bg-card/70 hover:text-foreground',
                          )}
                        >
                          <span
                            className={cn(
                              'min-w-0 items-center justify-center overflow-hidden',
                              isMobile ? 'inline-flex w-full gap-1' : 'inline-flex gap-1.5'
                            )}
                          >
                            {TabIcon ? (
                              <TabIcon className={cn('shrink-0', isMobile ? 'h-3.5 w-3.5' : 'h-4 w-4')} />
                            ) : null}
                            <span className={cn('min-w-0 text-center', isMobile ? 'max-w-full truncate' : 'truncate')}>
                              {tab.label}
                            </span>
                            {tab.preview ? (
                              <PreviewIndicator iconOnly={isMobile} className={isMobile ? 'h-4 w-4' : undefined} />
                            ) : null}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </div>

                {profileViewTab === 'adaptive-inference' ? (
                  <InferenceSettings
                    businessProfileId={selectedProfile?.id || ''}
                    initialSubtab={(() => {
                      const sub = (searchParams.get('sub') || '').trim().toLowerCase();
                      return sub === 'byok' || sub === 'usage' || sub === 'api-keys' ? sub : undefined;
                    })()}
                  />
                ) : profileViewTab === 'billing' ? (
                  <BillingPlansPanel
                    embedded
                    businessProfileId={selectedProfile.id}
                    businessProfileName={selectedProfile.name}
                  />
                ) : profileViewTab === 'adaptive-memory' ? (
                  <div className="space-y-4">
                    <AdaptiveExecutionLineageCard
                      data={selectedLineage}
                      loading={lineageLoading}
                      presentation="profile"
                      context={
                        selectedProfile
                          ? {
                              name: selectedProfile.name,
                              industry: selectedProfile.industry || null,
                              location: String(selectedProfile.metadata?.location || '').trim() || null,
                              updated_at: selectedProfile.updated_at,
                              integration_labels: getActiveProfileIntegrations(selectedProfile).map(getProfileIntegrationDisplayName),
                              task_count: selectedStats?.total_tasks ?? null,
                              description:
                                'Business-scoped system that learns from operating context and skill outcomes, compiles them into adapters, and reuses those adapters to tailor future inference.',
                            }
                          : null
                      }
                    />
                  </div>
                ) : !selectedStats ? (
                  <div className="rounded-xl border border-border bg-secondary/20 p-4 text-sm text-muted-foreground">
                    Loading profile metrics…
                  </div>
                ) : (
                  <>
                    {/* Stats Grid */}
                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 sm:gap-4 mb-5 sm:mb-6">
                      <StatCard
                        label="Total Tasks"
                        value={selectedStats.total_tasks}
                        icon={<Activity className="w-5 h-5" />}
                        color="blue"
                      />
                      <StatCard
                        label="Approved"
                        value={selectedStats.approved_tasks}
                        icon={<TrendingUp className="w-5 h-5" />}
                        color="green"
                      />
                      <StatCard
                        label="Avg Confidence"
                        value={`${selectedStats.avg_confidence}%`}
                        icon={<PieChart className="w-5 h-5" />}
                        color="purple"
                      />
                      <StatCard
                        label="Verification Rate"
                        value={`${Math.round(selectedStats.verification_rate * 100)}%`}
                        icon={<Activity className="w-5 h-5" />}
                        color="orange"
                      />
                    </div>

                    {/* Business Context */}
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 sm:gap-6">
                      <ProfileOverviewPanel
                        title="Operating Context"
                        icon={<BriefcaseBusiness className="h-4 w-4" />}
                      >
                        <ProfileOverviewRow
                          icon={<Building2 className="h-4 w-4" />}
                          label="Industry"
                          value={selectedProfile.industry || 'Not set'}
                          tone={selectedProfile.industry ? 'default' : 'muted'}
                        />
                        <ProfileOverviewRow
                          icon={<MapPin className="h-4 w-4" />}
                          label="Location"
                          value={selectedProfileLocation || 'Not set'}
                          tone={selectedProfileLocation ? 'default' : 'muted'}
                        />
                        <ProfileOverviewRow
                          icon={<Activity className="h-4 w-4" />}
                          label="Team size"
                          value={selectedProfileSize || 'Not set'}
                          tone={selectedProfileSize ? 'default' : 'muted'}
                        />
                        <ProfileOverviewRow
                          icon={<FileCheck2 className="h-4 w-4" />}
                          label="Company record"
                          value={selectedCompanyRecord?.value || 'Not set'}
                          meta={selectedCompanyRecord?.meta}
                          detail={selectedCompanyRecord?.detail}
                          tone={selectedCompanyRecord?.tone || 'muted'}
                        />
                        <ProfileOverviewRow
                          icon={<Clock3 className="h-4 w-4" />}
                          label="Profile updated"
                          value={formatProfileDate(selectedProfile.updated_at)}
                          tone="default"
                        />
                      </ProfileOverviewPanel>

                      <ProfileOverviewPanel
                        title="Stimulir Setup"
                        icon={<Workflow className="h-4 w-4" />}
                      >
                        <ProfileOverviewRow
                          icon={<Workflow className="h-4 w-4" />}
                          label="Enabled workspaces"
                          value={selectedWorkspaceLabels.join(', ')}
                          meta={pluralize(selectedWorkspaceLabels.length, 'workspace')}
                          tone="default"
                        />
                        <ProfileOverviewRow
                          icon={<CheckCircle2 className="h-4 w-4" />}
                          label="Connected apps"
                          value={selectedActiveIntegrations.length > 0 ? pluralize(selectedActiveIntegrations.length, 'integration') : 'None'}
                          detail={selectedIntegrationLabels.slice(0, 3).join(', ') || undefined}
                          tone={selectedActiveIntegrations.length > 0 ? 'success' : 'muted'}
                        />
                        <ProfileOverviewRow
                          icon={<Activity className="h-4 w-4" />}
                          label="Browser context"
                          value={
                            contextLoading
                              ? 'Checking'
                              : contextRequests.length > 0
                                ? pluralize(contextRequests.length, 'active request')
                                : 'Clear'
                          }
                          tone={contextLoading || contextRequests.length > 0 ? 'default' : 'success'}
                        />
                        <ProfileOverviewRow
                          icon={<ShieldCheck className="h-4 w-4" />}
                          label="Govern mode"
                          value={selectedGovernModeEnabled ? 'Enabled' : 'Off'}
                          meta={selectedProfileRuleCount > 0 ? pluralize(selectedProfileRuleCount, 'control rule') : undefined}
                          tone={selectedGovernModeEnabled ? 'success' : 'muted'}
                        />
                        {adaptiveMemoryVisible ? (
                          <ProfileOverviewRow
                            icon={<Brain className="h-4 w-4" />}
                            label="Adaptive memory"
                            value={
                              selectedActiveAdapterCount > 0
                                ? pluralize(selectedActiveAdapterCount, 'active adapter')
                                : selectedProfilePatternCount > 0
                                  ? pluralize(selectedProfilePatternCount, 'adaptation')
                                  : 'No adaptations yet'
                            }
                            meta={
                              adaptiveMemoryPreview
                                ? <PreviewIndicator responsive className="bg-secondary/50" />
                                : selectedActivePolicyCount > 0
                                  ? pluralize(selectedActivePolicyCount, 'policy', 'policies')
                                  : undefined
                            }
                            detail={
                              adaptiveMemoryPreview && selectedActivePolicyCount > 0
                                ? pluralize(selectedActivePolicyCount, 'policy', 'policies')
                                : undefined
                            }
                            tone={selectedActiveAdapterCount > 0 || selectedProfilePatternCount > 0 ? 'success' : 'muted'}
                          />
                        ) : null}
                      </ProfileOverviewPanel>
                    </div>

                    {/* Task Distribution */}
                    <div className="mt-6 pt-6 border-t border-border">
                      <h3 className="text-sm font-medium text-muted-foreground uppercase tracking-wider mb-3">
                        Task Distribution
                      </h3>
                      <div className="flex items-center gap-2">
                        {selectedStats.total_tasks > 0 && (
                          <>
                            <div
                              className="h-3 bg-yellow-500 rounded-l-full"
                              style={{ width: `${(selectedStats.pending_tasks / selectedStats.total_tasks) * 100}%` }}
                              title={`Pending: ${selectedStats.pending_tasks}`}
                            />
                            <div
                              className="h-3 bg-green-500"
                              style={{ width: `${(selectedStats.approved_tasks / selectedStats.total_tasks) * 100}%` }}
                              title={`Approved: ${selectedStats.approved_tasks}`}
                            />
                            <div
                              className="h-3 bg-red-500"
                              style={{ width: `${(selectedStats.rejected_tasks / selectedStats.total_tasks) * 100}%` }}
                              title={`Rejected: ${selectedStats.rejected_tasks}`}
                            />
                            <div
                              className="h-3 bg-blue-500 rounded-r-full"
                              style={{ width: `${(selectedStats.needs_context_tasks / selectedStats.total_tasks) * 100}%` }}
                              title={`Needs Context: ${selectedStats.needs_context_tasks}`}
                            />
                          </>
                        )}
                      </div>
                      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
                        <span className="flex items-center gap-1"><span className="w-2 h-2 bg-yellow-500 rounded-full" /> Pending</span>
                        <span className="flex items-center gap-1"><span className="w-2 h-2 bg-green-500 rounded-full" /> Approved</span>
                        <span className="flex items-center gap-1"><span className="w-2 h-2 bg-red-500 rounded-full" /> Rejected</span>
                        <span className="flex items-center gap-1"><span className="w-2 h-2 bg-blue-500 rounded-full" /> Needs Context</span>
                      </div>
                    </div>

                    {/* Integration Quick View */}
                    <div className="mt-6 pt-6 border-t border-border">
                      <div className="flex items-center justify-between mb-3">
                        <h3 className="text-sm font-medium text-muted-foreground uppercase tracking-wider">
                          Integrations
                        </h3>
                        <button
                          onClick={() => { setEditorTab('general'); setIsCreating(false); setIsEditorOpen(true); }}
                          className="text-xs text-primary hover:underline"
                        >
                          Manage →
                        </button>
                      </div>

                      {selectedActiveIntegrations.length > 0 ? (
                        <div className="flex flex-col items-start gap-3 rounded-lg border border-green-200 bg-green-50 p-3 dark:border-green-800 dark:bg-green-950/30 sm:flex-row sm:items-center">
                          <ConnectedIntegrationStack integrations={selectedActiveIntegrations} size="sm" />
                          <div className="flex-1 min-w-0">
                            <p className="text-sm font-medium truncate">
                              {selectedActiveIntegrations.length === 1
                                ? getProfileIntegrationDisplayName(selectedActiveIntegrations[0])
                                : `${selectedActiveIntegrations.length} connected integrations`}
                            </p>
                            <p className="flex items-center gap-1 text-xs text-green-600">
                              <CheckCircle2 className="w-3 h-3" /> Connected
                            </p>
                          </div>
                        </div>
                      ) : (
                        <div className="flex items-center gap-3 p-3 bg-secondary/30 rounded-lg border border-dashed border-border">
                          <Link2Off className="w-6 h-6 text-muted-foreground/50" />
                          <p className="text-sm text-muted-foreground">No integration connected</p>
                        </div>
                      )}
                    </div>

                    {/* Browser Context */}
                    <div className="mt-6 pt-6 border-t border-border">
                      <div className="flex items-center justify-between mb-3">
                        <h3 className="text-sm font-medium text-muted-foreground uppercase tracking-wider">
                          Browser Context
                        </h3>
                        <button
                          onClick={() => selectedProfile && fetchBrowserContextRequests(selectedProfile.id)}
                          className="text-xs text-primary hover:underline"
                        >
                          Refresh →
                        </button>
                      </div>

                      {contextLoading ? (
                        <p className="text-sm text-muted-foreground">Loading browser context…</p>
                      ) : contextRequests.length > 0 ? (
                        <div className="space-y-3">
                          {contextRequests.map((req) => (
                            <div key={req.id} className="p-3 border border-border rounded-lg bg-secondary/30">
                              <div className="flex items-center justify-between">
                                <div>
                                  <p className="text-sm font-medium">{req.needs_reauth ? 'Needs reauth' : 'Pending context'}</p>
                                  <p className="text-xs text-muted-foreground">Workspaces: {req.domains.join(', ')}</p>
                                </div>
                                <button
                                  onClick={() => handleMarkReauth(req.id)}
                                  className="px-3 py-1.5 text-xs border border-border rounded-lg hover:bg-secondary transition-colors"
                                >
                                  Mark reauth
                                </button>
                              </div>
                              <div className="text-xs text-muted-foreground mt-2">
                                Expires: {new Date(req.expires_at).toLocaleString()}
                              </div>
                              {req.reauth_message && (
                                <div className="text-xs text-amber-600 mt-1">{req.reauth_message}</div>
                              )}
                            </div>
                          ))}
                        </div>
                      ) : (
                        <p className="text-sm text-muted-foreground">No active context requests.</p>
                      )}
                    </div>
                  </>
                )}
              </motion.div>
            ) : (
              <div className="bg-card border border-border rounded-xl p-12 text-center">
                <Building2 className="w-16 h-16 mx-auto mb-4 text-muted-foreground/30" />
                <h3 className="text-lg font-medium text-foreground mb-2">Select a Profile</h3>
                <p className="text-muted-foreground">
                  Choose a business profile from the list to view its setup and adaptive memory.
                </p>
              </div>
            )}
          </div>
        </div>
      </div>

      {isMobile ? (
        <MobileBottomTabs
          active="more"
          showHome={governModeEnabled}
          onNavigate={(tab) => {
            const base = resolveBasePath();
            const from = (location.state as any)?.from;
            const moreTarget =
              typeof from === 'string' && (from.startsWith('/ops/') || from.startsWith('/mobile/'))
                ? from
                : `${base}/more?section=business`;
            const next =
              tab === 'home'
                ? `${base}/govern`
                : tab === 'inbox'
                  ? `${base}/inbox`
                  : tab === 'live'
                    ? `${base}/live`
                    : moreTarget;
            navigate(next);
          }}
          variant="fixed"
        />
      ) : null}

      {/* Editor Modal */}
      <AnimatePresence>
        {isEditorOpen && (
          <BusinessProfileEditor
            profile={isCreating ? null : selectedProfile}
            onSave={isCreating ? handleCreateProfile : handleUpdateProfile}
            onIntegrationChange={async () => {
              await fetchProfiles();
            }}
            onClose={() => {
              setIsEditorOpen(false);
              setIsCreating(false);
              setEditorTab('general');
              try {
                localStorage.removeItem(editorStateKey);
              } catch {
                // ignore
              }
            }}
            isCreating={isCreating}
            initialTab={editorTab}
            onTabChange={setEditorTab}
          />
        )}
      </AnimatePresence>
    </div>
  );
}

function StatCard({ label, value, icon, color }: { label: string; value: string | number; icon: React.ReactNode; color: string }) {
  const colors = {
    blue: 'bg-blue-100 text-blue-600',
    green: 'bg-green-100 text-green-600',
    purple: 'bg-purple-100 text-purple-600',
    orange: 'bg-orange-100 text-orange-600',
  };

  return (
    <div className="bg-secondary/30 rounded-xl p-3 sm:p-4">
      <div className={cn("p-2 rounded-lg w-fit mb-2", colors[color as keyof typeof colors])}>
        {icon}
      </div>
      <p className="text-xl sm:text-2xl font-bold text-foreground leading-tight">{value}</p>
      <p className="text-xs sm:text-sm text-muted-foreground leading-tight">{label}</p>
    </div>
  );
}

function formatOpsDomainLabel(domain: string): string {
  const labels: Record<string, string> = {
    finance: 'Finance',
    engineering: 'Engineering',
    growth: 'Growth',
    legal: 'Legal',
  };
  return labels[domain] || domain;
}

function formatProfileDate(value?: string | null): string {
  if (!value) return 'Not set';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return 'Not set';

  return new Intl.DateTimeFormat(undefined, {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
  }).format(date);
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

function pluralize(count: number, singular: string, plural = `${singular}s`): string {
  return `${count} ${count === 1 ? singular : plural}`;
}

type ProfileOverviewTone = 'default' | 'success' | 'muted';

function ProfileOverviewPanel({
  title,
  icon,
  children,
}: {
  title: string;
  icon: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <section className="min-w-0 rounded-xl bg-secondary/25 p-4">
      <div className="mb-3 flex items-center gap-2 text-sm font-medium uppercase tracking-wider text-muted-foreground">
        <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-card text-primary ring-1 ring-border">
          {icon}
        </span>
        <span className="truncate">{title}</span>
      </div>
      <div className="grid auto-rows-[58px] gap-2">{children}</div>
    </section>
  );
}

function ProfileOverviewRow({
  icon,
  label,
  value,
  meta,
  detail,
  tone = 'default',
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
  meta?: React.ReactNode;
  detail?: string;
  tone?: ProfileOverviewTone;
}) {
  const toneClass: Record<ProfileOverviewTone, string> = {
    default: 'border-l-2 border-l-transparent bg-card text-foreground ring-border',
    success: 'border-l-2 border-l-primary bg-card text-foreground ring-border',
    muted: 'border-l-2 border-l-transparent bg-secondary/35 text-muted-foreground ring-border',
  };
  const iconClass: Record<ProfileOverviewTone, string> = {
    default: 'text-muted-foreground',
    success: 'text-primary',
    muted: 'text-muted-foreground',
  };

  return (
    <div className={cn('flex h-full min-w-0 items-center gap-3 rounded-lg px-3 py-2 ring-1', toneClass[tone])}>
      <span className={cn('shrink-0', iconClass[tone])}>{icon}</span>
      <div className="min-w-0 flex-1">
        <div className="flex min-w-0 items-center justify-between gap-3">
          <p className="truncate text-xs font-semibold uppercase tracking-wider text-muted-foreground">{label}</p>
          {meta ? (
            <div className="shrink-0 text-xs text-muted-foreground">{meta}</div>
          ) : null}
        </div>
        <div className="mt-1 flex min-w-0 items-baseline gap-2">
          <p className={cn('truncate text-sm font-semibold', detail ? 'max-w-[48%] shrink-0' : 'min-w-0 flex-1')}>
            {value}
          </p>
          {detail ? <p className="min-w-0 flex-1 truncate text-xs text-muted-foreground">{detail}</p> : null}
        </div>
      </div>
    </div>
  );
}
