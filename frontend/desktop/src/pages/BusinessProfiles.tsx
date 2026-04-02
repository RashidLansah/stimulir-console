import React, { useEffect, useState } from 'react';
import {
  BusinessProfileCard,
  BusinessProfile,
  ConnectedIntegrationStack,
  getActiveProfileIntegrations,
  getProfileIntegrationDisplayName,
} from '@/components/profile/BusinessProfileCard';
import { BusinessProfileEditor } from '@/components/profile/BusinessProfileEditor';
import { UserProfile } from '@/components/auth/UserProfile';
// MFASetup is now in BusinessProfileEditor Workflows tab
import { BusinessSwitcher } from '@/components/profile/BusinessSwitcher';
import { StimulirLogo } from '@/components/brand/StimulirLogo';
import { useToast } from '@/components/ui/toaster';
import apiClient from '@/lib/api/client';
import { financeMemoryApi, type KnowledgeSummaryResponse, type ProfilePattern } from '@/lib/api/finance-memory';
import { MemoryGraphVisualization } from '@/components/profile/MemoryGraphVisualization';
import { cn } from '@/lib/utils';
import { useIsMobile } from '@/lib/hooks/useIsMobile';
import { resolvePathFromRouterState } from '@/lib/navigation/continuity';
import { resolveLastOpsLaunchPath } from '@/lib/ops/routing';
import { MobileBottomTabs } from '@/pages/mobile/components/MobileBottomTabs';
import { useBusinessAiAccess } from '@/lib/hooks/useBusinessAiAccess';
import { resolveBusinessProfileVisibility } from '@/components/profile/integration-visibility';
import { BillingPlansPanel } from '@/pages/Billing';
import {
  ArrowLeft,
  Plus,
  Building2,
  Search,
  TrendingUp,
  Activity,
  PieChart,
  Link2Off,
  CheckCircle2,
  RefreshCw,
  Brain,
  Database,
  GitBranch,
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
  top_vendors: { name: string; count: number }[];
  top_categories: { name: string; count: number }[];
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

type EditorTab = 'general' | 'vendors' | 'workflows' | 'memory' | 'team' | 'integrations';
type LegacyEditorTab = EditorTab | 'patterns';
type ProfileViewTab = 'overview' | 'memory' | 'billing';
const KNOWLEDGE_MEMORY_FEATURE_KEY = 'knowledge_memory';

function MemoryVisualization({
  businessProfileId,
  memorySummary,
  memoryPatterns,
  loading,
  onRefresh,
  previewOnly = false,
}: {
  businessProfileId?: string;
  memorySummary: KnowledgeSummaryResponse | null;
  memoryPatterns: ProfilePattern[];
  loading: boolean;
  onRefresh: () => void;
  previewOnly?: boolean;
}) {
  useEffect(() => {
    if (businessProfileId) onRefresh();
  }, [businessProfileId]);

  if (!businessProfileId) {
    return (
      <div className="p-8 text-center text-muted-foreground">
        <p className="text-sm">Select a business profile to view its memory graph.</p>
      </div>
    );
  }

  return (
    <div className="p-6 space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-semibold text-foreground">Knowledge Memory</h3>
          <p className="text-sm text-muted-foreground mt-0.5">
            Finance entities, patterns, and relationships learned by Stimulir
          </p>
        </div>
        <button
          onClick={onRefresh}
          disabled={loading || previewOnly}
          className="px-3 py-1.5 rounded-lg border border-border text-sm font-medium hover:bg-secondary/50 transition-colors disabled:opacity-50 flex items-center gap-1.5"
        >
          <RefreshCw className={cn("w-3.5 h-3.5", loading && "animate-spin")} />
          Refresh
        </button>
      </div>

      {previewOnly ? (
        <div className="rounded-xl border border-border bg-secondary/20 p-4 text-sm text-muted-foreground">
          Memory is visible in preview mode. Enable the Memory feature in Edit Profile → Workflows to activate the live knowledge graph for this business.
        </div>
      ) : loading && !memorySummary ? (
        <div className="p-8 text-center text-muted-foreground">
          <RefreshCw className="w-6 h-6 animate-spin mx-auto mb-2" />
          <p className="text-sm">Loading memory graph...</p>
        </div>
      ) : memorySummary ? (
        <>
          {/* Graph Overview Cards */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <div className="p-4 rounded-xl border border-border bg-card text-center">
              <div className="text-2xl font-bold text-foreground">{memorySummary.total_nodes}</div>
              <div className="text-xs text-muted-foreground mt-1 uppercase">Total Nodes</div>
            </div>
            <div className="p-4 rounded-xl border border-border bg-card text-center">
              <div className="text-2xl font-bold text-foreground">{memorySummary.total_edges}</div>
              <div className="text-xs text-muted-foreground mt-1 uppercase">Total Edges</div>
            </div>
            <div className="p-4 rounded-xl border border-border bg-card text-center">
              <div className="text-2xl font-bold text-foreground">
                {Object.keys(memorySummary.node_types || {}).length}
              </div>
              <div className="text-xs text-muted-foreground mt-1 uppercase">Node Types</div>
            </div>
            <div className="p-4 rounded-xl border border-border bg-card text-center">
              <div className="text-2xl font-bold text-foreground">
                {Object.keys(memorySummary.edge_types || {}).length}
              </div>
              <div className="text-xs text-muted-foreground mt-1 uppercase">Edge Types</div>
            </div>
          </div>

          {/* Interactive Graph Visualization */}
          {Object.keys(memorySummary.node_types || {}).length > 0 && (
            <MemoryGraphVisualization
              nodeTypes={memorySummary.node_types || {}}
              edgeTypes={memorySummary.edge_types || {}}
            />
          )}

          {/* Node Type Breakdown */}
          <div className="rounded-xl border border-border bg-card p-4">
            <div className="flex items-center gap-2 mb-3">
              <Database className="w-4 h-4 text-primary" />
              <h4 className="text-sm font-semibold text-foreground">Entity Types</h4>
            </div>
            <div className="space-y-2">
              {Object.entries(memorySummary.node_types || {})
                .filter(([k]) => k !== 'BusinessProfile')
                .sort(([, a], [, b]) => b - a)
                .map(([type, count]) => {
                  const maxCount = Math.max(...Object.values(memorySummary.node_types || {}).filter((_, i) => i > 0));
                  const pct = maxCount > 0 ? (count / maxCount) * 100 : 0;
                  return (
                    <div key={type} className="flex items-center gap-3">
                      <div className="w-28 text-xs text-foreground font-medium truncate">{type}</div>
                      <div className="flex-1 h-5 bg-secondary/30 rounded-full overflow-hidden">
                        <div
                          className="h-full bg-primary/40 rounded-full transition-all"
                          style={{ width: `${Math.max(pct, 2)}%` }}
                        />
                      </div>
                      <div className="w-10 text-right text-xs text-muted-foreground font-mono">{count}</div>
                    </div>
                  );
                })}
            </div>
          </div>

          {/* Edge Type Breakdown */}
          <div className="rounded-xl border border-border bg-card p-4">
            <div className="flex items-center gap-2 mb-3">
              <GitBranch className="w-4 h-4 text-emerald-600" />
              <h4 className="text-sm font-semibold text-foreground">Relationships</h4>
            </div>
            <div className="flex flex-wrap gap-2">
              {Object.entries(memorySummary.edge_types || {})
                .sort(([, a], [, b]) => b - a)
                .map(([type, count]) => (
                  <span
                    key={type}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs bg-emerald-50 text-emerald-700 border border-emerald-200/50 font-medium"
                  >
                    {type}
                    <span className="text-emerald-500/70">{count}</span>
                  </span>
                ))}
            </div>
          </div>

          {/* Learned Patterns */}
          {memoryPatterns.length > 0 && (
            <div className="rounded-xl border border-border bg-card p-4">
              <div className="flex items-center gap-2 mb-3">
                <Brain className="w-4 h-4 text-primary" />
                <h4 className="text-sm font-semibold text-foreground">Learned Patterns</h4>
                <span className="text-xs text-muted-foreground">({memoryPatterns.length})</span>
              </div>
              <div className="space-y-2">
                {memoryPatterns.map((pattern) => (
                  <div key={pattern.id} className="flex items-start gap-3 p-3 rounded-lg bg-secondary/20 hover:bg-secondary/30 transition-colors">
                    <div className="w-10 h-10 rounded-full bg-primary/10 flex items-center justify-center shrink-0 mt-0.5">
                      <span className="text-sm font-bold text-primary">
                        {Math.round((pattern.confidence || 0) * 100)}%
                      </span>
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="text-sm font-medium text-foreground">{pattern.summary}</div>
                      <div className="flex items-center gap-3 mt-1">
                        <span className="text-xs text-muted-foreground">
                          {pattern.pattern_type}/{pattern.pattern_key}
                        </span>
                        <span className="text-xs text-muted-foreground">
                          {pattern.evidence_count} observations
                        </span>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </>
      ) : (
        <div className="p-8 text-center text-muted-foreground">
          <Database className="w-8 h-8 mx-auto mb-2 opacity-40" />
          <p className="text-sm font-medium">No memory data yet</p>
          <p className="text-xs mt-1">Memory graph will populate as Stimulir processes finance tasks</p>
        </div>
      )}
    </div>
  );
}

export function BusinessProfiles() {
  const [profiles, setProfiles] = useState<BusinessProfile[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedProfile, setSelectedProfile] = useState<BusinessProfile | null>(null);
  const [selectedStats, setSelectedStats] = useState<ProfileStats | null>(null);
  const [contextRequests, setContextRequests] = useState<BrowserContextRequestItem[]>([]);
  const [contextLoading, setContextLoading] = useState(false);
  const [isEditorOpen, setIsEditorOpen] = useState(false);
  const [isCreating, setIsCreating] = useState(false);
  const [editorTab, setEditorTab] = useState<EditorTab>('general');
  const [searchQuery, setSearchQuery] = useState('');
  const [profileViewTab, setProfileViewTab] = useState<ProfileViewTab>('overview');
  const [memorySummary, setMemorySummary] = useState<KnowledgeSummaryResponse | null>(null);
  const [memoryPatterns, setMemoryPatterns] = useState<ProfilePattern[]>([]);
  const [memoryLoading, setMemoryLoading] = useState(false);

  const { addToast } = useToast();
  const isMobile = useIsMobile();
  const navigate = useNavigate();
  const location = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();
  const editorStateKey = 'stimulir:business_profiles_editor:v1';
  const [editorRestoreDone, setEditorRestoreDone] = useState(false);
  const { availableWorkspaceDomains, defaultWorkspace } = useBusinessAiAccess();
  const {
    data: selectedProfileAiAccess,
    getFeature,
    isFeatureActionable,
  } = useBusinessAiAccess({
    businessProfileId: selectedProfile?.id ?? null,
    enabled: Boolean(selectedProfile?.id),
  });

  const resolveOpsDomain = (): 'finance' | 'engineering' | 'growth' => {
    const available: Array<'finance' | 'engineering' | 'growth'> =
      availableWorkspaceDomains.length > 0 ? availableWorkspaceDomains : ['finance'];
    let ops: 'finance' | 'engineering' | 'growth' = defaultWorkspace;
    try {
      const last = localStorage.getItem('stimulir_last_ops_domain');
      const lastDomain =
        last === 'finance' || last === 'engineering' || last === 'growth'
          ? (last as 'finance' | 'engineering' | 'growth')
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
    const fromState = resolvePathFromRouterState(location.state);
    if (fromState && (fromState.includes('/chat') || fromState.includes('/context/'))) {
      return fromState;
    }

    return resolveLastOpsLaunchPath(resolveOpsDomain(), {
      businessProfileId: selectedProfile?.id ?? null,
      forcePrimaryMode: 'chat',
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
    fetchProfiles();
  }, []);

  useEffect(() => {
    const tabParam = searchParams.get('tab');
    const requestedTab: ProfileViewTab =
      tabParam === 'billing' ? 'billing' : tabParam === 'memory' ? 'memory' : 'overview';
    setProfileViewTab(requestedTab);
  }, [searchParams]);

  const memoryFeature = getFeature(KNOWLEDGE_MEMORY_FEATURE_KEY);
  const memoryViewVisibility = memoryFeature
    ? resolveBusinessProfileVisibility({
        enabled: memoryFeature.effective_enabled,
        isPreview: memoryFeature.is_preview,
        superadminOnly: memoryFeature.superadmin_only,
        isOverlord: Boolean(selectedProfileAiAccess?.is_superadmin),
      })
    : resolveBusinessProfileVisibility({
        enabled: true,
        isPreview: false,
        superadminOnly: false,
        isOverlord: Boolean(selectedProfileAiAccess?.is_superadmin),
      });
  const isMemoryViewVisible = memoryViewVisibility.visible;
  const isMemoryViewActionable = memoryFeature
    ? isFeatureActionable(KNOWLEDGE_MEMORY_FEATURE_KEY)
    : true;

  useEffect(() => {
    if (profileViewTab !== 'memory') return;
    if (isMemoryViewVisible) return;
    setProfileViewTab('overview');
    const nextParams = new URLSearchParams(searchParams);
    if (nextParams.get('tab') === 'memory') {
      nextParams.delete('tab');
      setSearchParams(nextParams, { replace: true });
    }
  }, [isMemoryViewVisible, profileViewTab, searchParams, setSearchParams]);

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

  const handleProfileSelect = async (profile: BusinessProfile) => {
    setSelectedProfile(profile);
    await fetchProfileStats(profile.id);
    await fetchBrowserContextRequests(profile.id);
  };

  const handleCreateProfile = async (data: Partial<BusinessProfile>) => {
    try {
      const response = await apiClient.post('/api/v1/business-profiles/', data);
      setProfiles(prev => [response.data, ...prev]);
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

  const setBusinessViewTab = (nextTab: ProfileViewTab) => {
    setProfileViewTab(nextTab);
    const nextParams = new URLSearchParams(searchParams);
    if (nextTab === 'billing') {
      nextParams.set('tab', 'billing');
    } else if (nextTab === 'memory') {
      nextParams.set('tab', 'memory');
    } else {
      nextParams.delete('tab');
    }
    setSearchParams(nextParams, { replace: true });
  };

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

  return (
    <div className={cn('finance-ops-theme bg-background', isMobile ? 'h-[100dvh] flex flex-col overflow-hidden' : 'min-h-screen')}>
      {/* Header */}
      <header className="fixed inset-x-0 top-0 z-30 border-b border-border bg-card/95 px-3 py-3 backdrop-blur sm:px-4 sm:py-3 lg:px-6 lg:py-4">
        <div className="max-w-7xl mx-auto">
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
                <StimulirLogo size={22} />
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
          'max-w-7xl mx-auto px-3 pt-24 sm:px-6 sm:pt-28 lg:pt-32 py-4 sm:py-6',
          isMobile ? 'flex-1 min-h-0 overflow-y-auto pb-[calc(4rem+env(safe-area-inset-bottom)+12px)]' : ''
        )}
      >
        <div className="flex flex-col lg:flex-row gap-4 lg:gap-6">
          {/* Left: Profile List */}
          <div className="w-full lg:w-96 flex-shrink-0">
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
                className="bg-card border border-border rounded-xl p-4 sm:p-6"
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
                  <div className="inline-flex rounded-xl border border-border bg-secondary/35 p-1">
                    <button
                      onClick={() => setBusinessViewTab('overview')}
                      className={cn(
                        'min-w-[108px] rounded-lg px-4 py-2 text-sm font-semibold transition-colors',
                        profileViewTab === 'overview'
                          ? 'bg-card text-foreground shadow-sm ring-1 ring-primary/20'
                          : 'text-muted-foreground hover:bg-card/70 hover:text-foreground',
                      )}
                    >
                      Overview
                    </button>
                    {isMemoryViewVisible ? (
                      <button
                        onClick={() => setBusinessViewTab('memory')}
                        className={cn(
                          'min-w-[108px] rounded-lg px-4 py-2 text-sm font-semibold transition-colors',
                          profileViewTab === 'memory'
                            ? 'bg-card text-foreground shadow-sm ring-1 ring-primary/20'
                            : 'text-muted-foreground hover:bg-card/70 hover:text-foreground',
                        )}
                      >
                        Memory
                        {memoryFeature?.is_preview ? (
                          <span className="ml-2 rounded-md border border-border bg-secondary/50 px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                            Preview
                          </span>
                        ) : null}
                      </button>
                    ) : null}
                    <button
                      onClick={() => setBusinessViewTab('billing')}
                      className={cn(
                        'min-w-[108px] rounded-lg px-4 py-2 text-sm font-semibold transition-colors',
                        profileViewTab === 'billing'
                          ? 'bg-card text-foreground shadow-sm ring-1 ring-primary/20'
                          : 'text-muted-foreground hover:bg-card/70 hover:text-foreground',
                      )}
                    >
                      Billing
                    </button>
                  </div>
                </div>

                {profileViewTab === 'memory' ? (
                  <MemoryVisualization
                    businessProfileId={selectedProfile?.id}
                    memorySummary={memorySummary}
                    memoryPatterns={memoryPatterns}
                    loading={memoryLoading}
                    previewOnly={!isMemoryViewActionable}
                    onRefresh={async () => {
                      if (!selectedProfile?.id) return;
                      if (!isMemoryViewActionable) {
                        setMemorySummary(null);
                        setMemoryPatterns([]);
                        setMemoryLoading(false);
                        return;
                      }
                      setMemoryLoading(true);
                      try {
                        const summary = await financeMemoryApi.getKnowledgeSummary(selectedProfile.id);
                        setMemorySummary(summary);
                      } catch (err) { console.error('[Memory] Summary failed:', err); }
                      try {
                        const patterns = await financeMemoryApi.getProfilePatterns(selectedProfile.id, { limit: 20 });
                        setMemoryPatterns(patterns.patterns || []);
                      } catch (err) { console.error('[Memory] Patterns failed:', err); }
                      setMemoryLoading(false);
                    }}
                  />
                ) : profileViewTab === 'billing' ? (
                  <BillingPlansPanel
                    embedded
                    businessProfileId={selectedProfile.id}
                    businessProfileName={selectedProfile.name}
                  />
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

                    {/* Top Vendors & Categories */}
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 sm:gap-6">
                      <div>
                        <h3 className="text-sm font-medium text-muted-foreground uppercase tracking-wider mb-3">
                          Top Vendors
                        </h3>
                        {selectedStats.top_vendors.length > 0 ? (
                          <div className="space-y-2">
                            {selectedStats.top_vendors.map((vendor) => (
                              <div key={vendor.name} className="flex items-center justify-between gap-3 px-3 py-2 bg-secondary/50 rounded-lg">
                                <span className="text-sm font-medium truncate">{vendor.name}</span>
                                <span className="text-xs text-muted-foreground">{vendor.count} tasks</span>
                              </div>
                            ))}
                          </div>
                        ) : (
                          <p className="text-sm text-muted-foreground">No vendors yet</p>
                        )}
                      </div>

                      <div>
                        <h3 className="text-sm font-medium text-muted-foreground uppercase tracking-wider mb-3">
                          Top Categories
                        </h3>
                        {selectedStats.top_categories.length > 0 ? (
                          <div className="space-y-2">
                            {selectedStats.top_categories.map((cat) => (
                              <div key={cat.name} className="flex items-center justify-between gap-3 px-3 py-2 bg-secondary/50 rounded-lg">
                                <span className="text-sm font-medium truncate">{cat.name}</span>
                                <span className="text-xs text-muted-foreground">{cat.count} tasks</span>
                              </div>
                            ))}
                          </div>
                        ) : (
                          <p className="text-sm text-muted-foreground">No categories yet</p>
                        )}
                      </div>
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
                      <div className="flex items-center gap-4 mt-2 text-xs text-muted-foreground">
                        <span className="flex items-center gap-1"><span className="w-2 h-2 bg-yellow-500 rounded-full" /> Pending</span>
                        <span className="flex items-center gap-1"><span className="w-2 h-2 bg-green-500 rounded-full" /> Approved</span>
                        <span className="flex items-center gap-1"><span className="w-2 h-2 bg-red-500 rounded-full" /> Rejected</span>
                        <span className="flex items-center gap-1"><span className="w-2 h-2 bg-blue-500 rounded-full" /> Needs Context</span>
                      </div>
                    </div>

                    {/* Accounting Quick View */}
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
                        <div className="flex items-center gap-3 p-3 bg-green-50 dark:bg-green-950/30 rounded-lg border border-green-200 dark:border-green-800">
                          <ConnectedIntegrationStack integrations={selectedActiveIntegrations} size="sm" />
                          <div className="flex-1 min-w-0">
                            <p className="text-sm font-medium truncate">
                              {selectedActiveIntegrations.length === 1
                                ? getProfileIntegrationDisplayName(selectedActiveIntegrations[0])
                                : `${selectedActiveIntegrations.length} connected integrations`}
                            </p>
                            <p className="text-xs text-green-600 flex items-center gap-1">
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
                                  <p className="text-xs text-muted-foreground">Domains: {req.domains.join(', ')}</p>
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
                  Choose a business profile from the list to view its statistics and patterns.
                </p>
              </div>
            )}
          </div>
        </div>
      </div>

      {isMobile ? (
        <MobileBottomTabs
          active="more"
          onNavigate={(tab) => {
            const base = resolveBasePath();
            const from = (location.state as any)?.from;
            const moreTarget =
              typeof from === 'string' && (from.startsWith('/ops/') || from.startsWith('/mobile/'))
                ? from
                : `${base}/more?section=business`;
            const next =
              tab === 'home'
                ? base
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
