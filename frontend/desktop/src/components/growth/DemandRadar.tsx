import React, { useRef, useState, useEffect } from 'react';
import { useLocation } from 'react-router-dom';
import { cn } from '@/lib/utils';
import {
  Radar,
  Plus,
  Filter,
  RefreshCw,
  Search,
  Zap,
  Database,
  Sparkles,
  Map,
  X,
  Check,
  Loader2,
  FolderKanban,
  ChevronDown,
  Settings,
  Trash2,
  Globe,
  Pencil,
} from 'lucide-react';
import { SignalCard } from './SignalCard';
import { SignalDetailModal } from './SignalDetailModal';
import { computeDemandSignalConfidence, resolveSignalTimestamp } from '@/lib/growth/signal-metrics';
import { WorkerStatusBar } from './WorkerStatusBar';
import { AnalysisConfigPanel } from './AnalysisConfigPanel';
import { SignalFilters, SignalFiltersState } from './SignalFilters';
import { useToast } from '@/components/ui/toaster';
import { useBusiness } from '@/lib/business-context';
import { readOverlayState, writeOverlayState } from '@/lib/ui/popover-continuity';
import {
  projectsApi,
  topicsApi,
  topicProjectApi,
  signalsApi,
  subredditsApi,
  browserServiceApi,
  radarApi,
  linkedinApi,
  workerApi,
  SubredditResult,
  BrowserServiceStatus,
  ContextStatusResponse,
  PlatformSearchRequest,
  CommunityDiscoveryRequest,
  DiscoveredCommunity,
  LinkedInCommunity,
  LinkedInGraphStatus,
  WorkerStatusResponse,
  GrowthWorkerTask,
} from '@/lib/api/growth';
import type { GrowthProject, GrowthTopic, DemandSignal } from '@/lib/types/growth';

// Platform configuration with SVG icons
const PLATFORMS = [
  { id: 'all', label: 'All Platforms', icon: null, emoji: '🌐', requiresAuth: false },
  { id: 'web_search', label: 'Web Search', icon: null, emoji: '🌐', requiresAuth: false },
  { id: 'reddit', label: 'Reddit', icon: '/icons/reddit.svg', emoji: '🔴', requiresAuth: false },
  { id: 'linkedin', label: 'LinkedIn', icon: '/icons/linkedin.svg', emoji: '🔵', requiresAuth: true },
  { id: 'twitter', label: 'Twitter/X', icon: '/icons/twitter.svg', emoji: '🐦', requiresAuth: true },
  { id: 'hackernews', label: 'Hacker News', icon: '/icons/hackernews.svg', emoji: '🟠', requiresAuth: false },
  { id: 'instagram', label: 'Instagram', icon: '/icons/instagram.svg', emoji: '📸', requiresAuth: true },
  { id: 'producthunt', label: 'Product Hunt', icon: '/icons/producthunt.svg', emoji: '🚀', requiresAuth: false },
  { id: 'substack', label: 'Substack', icon: '/icons/substack.svg', emoji: '📝', requiresAuth: false },
] as const;

const LOOKBACK_OPTIONS = [
  { value: '24h', label: 'Last 24 hours' },
  { value: '3d', label: 'Last 3 days' },
  { value: '7d', label: 'Last 7 days' },
  { value: '30d', label: 'Last 30 days' },
] as const;

const PEOPLE_FILTER_OPTIONS = [
  { value: 'all', label: 'All' },
  { value: 'web_search', label: 'Web Search' },
  { value: 'linkedin', label: 'LinkedIn' },
  { value: 'other', label: 'Other' },
] as const;

const COMMUNITY_DISCOVERY_PLATFORMS = ['reddit', 'linkedin', 'twitter', 'instagram', 'producthunt', 'substack', 'hackernews'] as const;
type CommunityDiscoveryPlatform = (typeof COMMUNITY_DISCOVERY_PLATFORMS)[number];
const PROFILE_BOOTSTRAP_COOLDOWN_MS = 5000;
const GRAPH_STATUS_COOLDOWN_MS = 30_000;
const profileBootstrapAtById = new globalThis.Map<string, number>();
const graphStatusFetchAtById = new globalThis.Map<string, number>();

function isCommunityDiscoveryPlatform(value: string): value is CommunityDiscoveryPlatform {
  return COMMUNITY_DISCOVERY_PLATFORMS.includes(value as CommunityDiscoveryPlatform);
}

const DEFAULT_TOPIC_FORM_STATE = {
  name: '',
  platform: '' as string,  // reddit, linkedin, web_search, twitter, hackernews, etc.
  keywords: '',
  subreddits: '',
  twitter_hashtags: '',
  linkedin_keywords: '',
  people_filters: ['all'] as string[],
  exa_max_results: 10,
  lookback_window: '30d' as '24h' | '3d' | '7d' | '30d',
};

function clampExaMaxResults(value: unknown): number {
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return 10;
  return Math.max(1, Math.min(25, Math.trunc(parsed)));
}

// Platform icon component for filter buttons
function PlatformFilterIcon({ platform }: { platform: typeof PLATFORMS[number] }) {
  const [imgError, setImgError] = React.useState(false);

  if (platform.id === 'all' || platform.id === 'web_search') {
    return <Globe className="h-3.5 w-3.5" />;
  }

  if (platform.icon && !imgError) {
    return (
      <img
        src={platform.icon}
        alt={platform.label}
        className="w-4 h-4"
        onError={() => setImgError(true)}
      />
    );
  }

  return <span>{platform.emoji}</span>;
}

type PlatformId = typeof PLATFORMS[number]['id'];

export interface DemandRadarProps {
  onSelectSignal?: (signal: DemandSignal) => void;
  compact?: boolean;
}

export function DemandRadar({ onSelectSignal, compact = false }: DemandRadarProps) {
  const { activeProfile } = useBusiness();
  const location = useLocation();
  // Project state
  const [projects, setProjects] = useState<GrowthProject[]>([]);
  const [selectedProject, setSelectedProject] = useState<string | null>(null);
  const [showProjectDropdown, setShowProjectDropdown] = useState(false);
  const [showProjectForm, setShowProjectForm] = useState(false);
  const [newProjectName, setNewProjectName] = useState('');
  const [newProjectColor, setNewProjectColor] = useState('#6366F1');

  const [topics, setTopics] = useState<GrowthTopic[]>([]);
  const [signals, setSignals] = useState<DemandSignal[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadingSignals, setLoadingSignals] = useState(false);
  const [selectedTopic, setSelectedTopic] = useState<string | null>(null);
  const [signalFilters, setSignalFilters] = useState<SignalFiltersState>({ status: [], platforms: [] });
  const [filtersOpen, setFiltersOpen] = useState(false);
  const filtersContinuityHydratedRef = useRef<string | null>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [isRunningRadar, setIsRunningRadar] = useState(false);
  const [showTopicForm, setShowTopicForm] = useState(false);
  const { addToast } = useToast();

  // New topic form state
  const [newTopic, setNewTopic] = useState(DEFAULT_TOPIC_FORM_STATE);

  // Topic edit mode
  const [editingTopicId, setEditingTopicId] = useState<string | null>(null);

  // Discovery method: 'reddit-graph' (Map of Reddit), 'linkedin-graph' (Map of LinkedIn), or 'browser' (Browser Agent)
  type DiscoveryMethod = 'reddit-graph' | 'linkedin-graph' | 'browser';
  const [discoveryMethod, setDiscoveryMethod] = useState<DiscoveryMethod>('reddit-graph');

  // Subreddit/community discovery state
  const [showSubredditDiscovery, setShowSubredditDiscovery] = useState(false);
  const [discoveredSubreddits, setDiscoveredSubreddits] = useState<SubredditResult[]>([]);
  const [isDiscovering, setIsDiscovering] = useState(false);
  const [selectedSuggestions, setSelectedSuggestions] = useState<Set<string>>(new Set());
  const [graphStatus, setGraphStatus] = useState<{ loaded: boolean; node_count?: number } | null>(null);

  // LinkedIn graph status
  const [linkedinGraphStatus, setLinkedinGraphStatus] = useState<LinkedInGraphStatus | null>(null);

  // Browser-based discovery results (for LinkedIn, Twitter, etc.)
  const [browserDiscoveryResults, setBrowserDiscoveryResults] = useState<{
    platform: string;
    results: Array<{ name: string; description?: string; url?: string; followers?: number; type?: string }>;
  } | null>(null);
  const [lastDiscoveryPlatform, setLastDiscoveryPlatform] = useState<CommunityDiscoveryPlatform | null>(null);

  // Browser service status
  const [browserStatus, setBrowserStatus] = useState<BrowserServiceStatus | null>(null);

  // Recordings browser modal state


  // Platform filtering and direct search
  const [selectedPlatform, setSelectedPlatform] = useState<PlatformId>('all');
  const [contextStatus, setContextStatus] = useState<ContextStatusResponse | null>(null);
  const [directSearchKeywords, setDirectSearchKeywords] = useState('');
  const [isSearching, setIsSearching] = useState(false);

  // Worker status for tracking radar runs across tab switches
  const [workerStatus, setWorkerStatus] = useState<WorkerStatusResponse | null>(null);
  const [radarTasks, setRadarTasks] = useState<GrowthWorkerTask[]>([]);
  const [showRadarTasks, setShowRadarTasks] = useState(true);
  const pollIntervalRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const pollTickRef = useRef(0);
  const workerStatusInFlightRef = useRef(false);
  const signalsInFlightRef = useRef(false);
  const pollCycleInFlightRef = useRef(false);
  const graphStatusInFlightRef = useRef(false);

  // Signal detail modal
  const [selectedSignal, setSelectedSignal] = useState<DemandSignal | null>(null);
  const filtersContinuityKey = React.useMemo(
    () => `stimulir_overlay:demand-radar-filters:${activeProfile?.id || 'no-profile'}:${compact ? 'compact' : 'full'}:${location.pathname}`,
    [activeProfile?.id, compact, location.pathname]
  );

  // Topic context menu for moving to projects
  const [topicMenuOpen, setTopicMenuOpen] = useState<string | null>(null);

  // Check worker status to restore running state after tab switch
  const fetchRadarTasks = async () => {
    try {
      const taskRes = await workerApi.listTasks({
        task_type: 'radar_scan',
        limit: 100,
      });
      const activeStatuses = new Set(['pending', 'leased', 'running']);
      const next = taskRes.tasks.filter((task) => activeStatuses.has(task.status));
      setRadarTasks((prev) => {
        if (
          prev.length === next.length &&
          prev.every((t, i) => t.id === next[i]?.id && t.status === next[i]?.status)
        ) {
          return prev;
        }
        return next;
      });
    } catch (err) {
      console.error('Failed to fetch active radar tasks:', err);
    }
  };

  const fetchWorkerStatus = async () => {
    if (!activeProfile?.id) {
      setWorkerStatus(null);
      return null;
    }
    if (workerStatusInFlightRef.current) return null;
    workerStatusInFlightRef.current = true;
    try {
      const status = await workerApi.getStatus();
      setWorkerStatus(status);

      // If there are pending/running tasks, set isRunningRadar
      const hasPendingTasks = (status.queue.total_pending || 0) > 0 || (status.queue.total_running || 0) > 0;
      if (hasPendingTasks && !isRunningRadar) {
        setIsRunningRadar(true);
        fetchRadarTasks();
        // Start polling for updates if not already polling
        if (!pollIntervalRef.current) {
          startPolling();
        }
      } else if (!hasPendingTasks && isRunningRadar) {
        setIsRunningRadar(false);
        setRadarTasks([]);
        if (pollIntervalRef.current) {
          clearInterval(pollIntervalRef.current);
          pollIntervalRef.current = null;
        }
      }

      return status;
    } catch (err) {
      console.error('Failed to fetch worker status:', err);
      return null;
    } finally {
      workerStatusInFlightRef.current = false;
    }
  };

  // Start polling for task completion
  const startPolling = () => {
    if (pollIntervalRef.current) return; // Already polling

    const interval = setInterval(async () => {
      if (pollCycleInFlightRef.current) return;
      pollCycleInFlightRef.current = true;
      try {
        const status = await fetchWorkerStatus();
        await fetchRadarTasks();

        // Keep UI responsive during polling: avoid heavy list refresh every tick.
        pollTickRef.current += 1;
        if (pollTickRef.current % 3 === 0) {
          await fetchSignals(selectedTopic);
          await fetchTopics(selectedProject || undefined);
        }

        // Check if all tasks are done
        if (status && status.queue.total_pending === 0 && status.queue.total_running === 0) {
          setIsRunningRadar(false);
          setRadarTasks([]);
          clearInterval(interval);
          pollIntervalRef.current = null;
          pollTickRef.current = 0;

          // Final refresh of all data after scan completes
          await Promise.all([
            fetchTopics(selectedProject || undefined),
            fetchProjects(),
            fetchSignals(selectedTopic),
          ]);

          addToast('Radar scan completed. Check signals below for new findings.', 'success');
        }
      } finally {
        pollCycleInFlightRef.current = false;
      }
    }, 5000); // Poll every 5 seconds (faster feedback)

    pollIntervalRef.current = interval;
  };

  // Cleanup polling on unmount
  useEffect(() => {
    return () => {
      if (pollIntervalRef.current) {
        clearInterval(pollIntervalRef.current);
        pollIntervalRef.current = null;
      }
    };
  }, []);

  useEffect(() => {
    if (filtersContinuityHydratedRef.current === filtersContinuityKey) return;
    const persisted = readOverlayState<{ is_open?: boolean }>(filtersContinuityKey);
    if (persisted) {
      setFiltersOpen(Boolean(persisted.is_open));
    }
    filtersContinuityHydratedRef.current = filtersContinuityKey;
  }, [filtersContinuityKey]);

  useEffect(() => {
    if (filtersContinuityHydratedRef.current !== filtersContinuityKey) return;
    writeOverlayState(filtersContinuityKey, { is_open: filtersOpen });
  }, [filtersContinuityKey, filtersOpen]);

  // Close dropdowns when clicking outside
  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      const target = e.target as Element;
      if (showProjectDropdown && !target.closest('[data-project-dropdown]')) {
        setShowProjectDropdown(false);
      }
      if (topicMenuOpen && !target.closest('[data-topic-menu]')) {
        setTopicMenuOpen(null);
      }
    };
    document.addEventListener('click', handleClickOutside);
    return () => document.removeEventListener('click', handleClickOutside);
  }, [showProjectDropdown, topicMenuOpen]);

  useEffect(() => {
    const profileId = activeProfile?.id;
    if (pollIntervalRef.current) {
      clearInterval(pollIntervalRef.current);
      pollIntervalRef.current = null;
    }
    pollCycleInFlightRef.current = false;
    pollTickRef.current = 0;
    setIsRunningRadar(false);
    setProjects([]);
    setTopics([]);
    setSignals([]);
    setSelectedProject(null);
    setSelectedTopic(null);
    setRadarTasks([]);
    setWorkerStatus(null);
    if (!profileId) {
      setLoading(false);
      return;
    }
    const now = Date.now();
    const lastBootAt = profileBootstrapAtById.get(profileId) ?? 0;
    if (now - lastBootAt < PROFILE_BOOTSTRAP_COOLDOWN_MS) {
      return;
    }
    profileBootstrapAtById.set(profileId, now);
    fetchProjects();
    fetchTopics();
    fetchBrowserStatus();
    fetchContextStatus();
    fetchLinkedInGraphStatus();
    fetchWorkerStatus(); // Check if radar is already running
  }, [activeProfile?.id]);

  // Fetch projects
  const fetchProjects = async () => {
    if (!activeProfile?.id) {
      setProjects([]);
      setLoading(false);
      return;
    }
    try {
      const data = await projectsApi.list(true);
      setProjects(data || []);
      // Auto-select default project if none selected
      if (!selectedProject && data.length > 0) {
        const defaultProject = data.find(p => p.is_default) || data[0];
        setSelectedProject(defaultProject.id);
      }
    } catch (err) {
      console.error('Failed to fetch projects:', err);
    }
  };

  // Re-fetch topics when project changes and clear signals
  useEffect(() => {
    if (selectedProject) {
      fetchTopics(selectedProject);
      // Clear signals when project changes - they'll be re-fetched when a topic is selected
      setSignals([]);
      setSelectedTopic(null);
    }
  }, [selectedProject]);

  // Auto-show live view when radar starts running
  // Worker status bar is automatically shown when isRunningRadar is true

  const fetchBrowserStatus = async () => {
    if (!activeProfile?.id) {
      setBrowserStatus(null);
      return;
    }
    try {
      const status = await browserServiceApi.getStatus();
      setBrowserStatus(status);
    } catch (err) {
      console.error('Failed to fetch browser status:', err);
      setBrowserStatus({
        success: false,
        configured: false,
        running: false,
        browser_url: null,
        novnc_url: null,
        message: 'Failed to check browser service status',
      });
    }
  };

  const fetchContextStatus = async () => {
    if (!activeProfile?.id) {
      setContextStatus(null);
      return;
    }
    try {
      const status = await radarApi.getContextStatus();
      setContextStatus(status);
    } catch (err) {
      console.error('Failed to fetch context status:', err);
    }
  };

  const fetchLinkedInGraphStatus = async () => {
    if (!activeProfile?.id) {
      setLinkedinGraphStatus(null);
      return;
    }
    try {
      const status = await linkedinApi.getGraphStatus();
      setLinkedinGraphStatus(status);
    } catch (err) {
      console.error('Failed to fetch LinkedIn graph status:', err);
    }
  };

  useEffect(() => {
    if (topics.length > 0 && !selectedTopic) {
      setSelectedTopic(topics[0].id);
    }
  }, [topics]);

  useEffect(() => {
    // Fetch signals when topic changes or filters change
    // null means "All" topics - fetch all signals for the project
    fetchSignals(selectedTopic);
  }, [selectedTopic, signalFilters, selectedProject]);

  const fetchTopics = async (projectId?: string) => {
    if (!activeProfile?.id) {
      setTopics([]);
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const data = await topicsApi.list(false, projectId); // Include inactive, filter by project
      setTopics(data || []);
      // Reset selected topic if it's not in the new list
      if (selectedTopic && !data?.find(t => t.id === selectedTopic)) {
        setSelectedTopic(data?.[0]?.id || null);
      }
    } catch (err: any) {
      console.error('Failed to fetch topics:', err);
      setTopics([]);
    } finally {
      setLoading(false);
    }
  };

  const fetchSignals = async (topicId: string | null) => {
    if (!activeProfile?.id) {
      setSignals([]);
      setLoadingSignals(false);
      return;
    }
    if (signalsInFlightRef.current) return;
    signalsInFlightRef.current = true;
    setLoadingSignals(true);
    try {
      const params: any = {};

      // If topicId is provided, filter by topic; otherwise fetch all for the project
      if (topicId) {
        params.topic_id = topicId;
      }

      // Also filter by project for extra safety
      if (selectedProject) {
        params.project_id = selectedProject;
      }
      // Apply status filters from SignalFilters
      if (signalFilters.status.length > 0) {
        if (signalFilters.status.includes('qualified')) params.stage = 'qualified';
        if (signalFilters.status.includes('dismissed')) params.dismissed = true;
      }
      // Platform filter will be applied client-side in filteredSignals

      const data = await signalsApi.list(params);
      setSignals(data || []);
    } catch (err: any) {
      console.error('Failed to fetch signals:', err);
      setSignals([]);
    } finally {
      setLoadingSignals(false);
      signalsInFlightRef.current = false;
    }
  };

  const togglePeopleFilter = (filterValue: string) => {
    setNewTopic((prev) => {
      const current = new Set(prev.people_filters || ['all']);

      if (filterValue === 'all') {
        return { ...prev, people_filters: ['all'] };
      }

      // Remove "all" when selecting specific filters.
      current.delete('all');

      if (current.has(filterValue)) {
        current.delete(filterValue);
      } else {
        current.add(filterValue);
      }

      const next = Array.from(current);
      return {
        ...prev,
        people_filters: next.length > 0 ? next : ['all'],
      };
    });
  };

  const handleRunRadar = async () => {
    // Double-check browser status before running
    if (!browserStatus?.running) {
      await fetchBrowserStatus();
      if (!browserStatus?.running) {
        addToast(
          'Browser agent is not running. Start it with: ./scripts/start.sh growth',
          'error'
        );
        return;
      }
    }

    const topicScope = selectedTopic
      ? topics.filter((topic) => topic.id === selectedTopic)
      : selectedPlatform !== 'all'
      ? topics.filter((topic) => topic.platform === selectedPlatform)
      : topics;

    const scopedRun = Boolean(selectedTopic) || selectedPlatform !== 'all';

    const redditMissingSubreddits = topicScope.filter(
      (topic) => topic.platform === 'reddit' && (!topic.subreddits || topic.subreddits.length === 0)
    );
    if (redditMissingSubreddits.length > 0) {
      if (redditMissingSubreddits.length === 1) {
        const label = redditMissingSubreddits[0]?.name || 'selected topic';
        addToast(`Add at least one subreddit to "${label}" before running Reddit radar`, 'warning');
      } else {
        addToast(`${redditMissingSubreddits.length} Reddit topics have no subreddits configured`, 'warning');
      }
    }

    const linkedinMissingKeywords = topicScope.filter(
      (topic) => topic.platform === 'linkedin' && (!topic.linkedin_keywords || topic.linkedin_keywords.length === 0)
    );
    if (linkedinMissingKeywords.length > 0) {
      if (linkedinMissingKeywords.length === 1) {
        const label = linkedinMissingKeywords[0]?.name || 'selected topic';
        addToast(`Add LinkedIn keywords to "${label}" before running LinkedIn radar`, 'warning');
      } else {
        addToast(`${linkedinMissingKeywords.length} LinkedIn topics have no linkedin keywords configured`, 'warning');
      }
    }

    const invalidTopicCount = redditMissingSubreddits.length + linkedinMissingKeywords.length;
    if (invalidTopicCount > 0 && (scopedRun || invalidTopicCount >= topicScope.length)) {
      return;
    }

    setIsRunningRadar(true);

    try {
      // Use topic's platform field directly for deterministic behavior
      let platformFilter: string[] | undefined;
      let platformLabel = 'all platforms';

      if (selectedTopic) {
        const topic = topics.find(t => t.id === selectedTopic);
        if (topic?.platform) {
          platformFilter = [topic.platform];
          platformLabel = PLATFORMS.find(p => p.id === topic.platform)?.label || topic.platform;
        }
      } else if (selectedPlatform !== 'all') {
        // No topic selected, use platform tab
        platformFilter = [selectedPlatform];
        platformLabel = PLATFORMS.find(p => p.id === selectedPlatform)?.label || selectedPlatform;
      }

      if (!activeProfile?.id) {
        addToast('Select a business profile before running Demand Radar', 'warning');
        setIsRunningRadar(false);
        return;
      }

      const result = await topicsApi.runRadar(
        selectedTopic ? [selectedTopic] : undefined,
        platformFilter,
        activeProfile.id,
      );

      if (!result?.success) {
        addToast(result?.message || 'No radar tasks were created for the selected topic/platform.', 'warning');
        setIsRunningRadar(false);
        return;
      }

      // Show task count if available
      const taskCount = (result as any).task_count || 'multiple';
      addToast(
        `Radar scan started with ${taskCount} tasks on ${platformLabel}! Browser agents are searching communities.`,
        'success'
      );

      // Start polling to track task completion
      // This polling is resilient to tab switches - it checks worker status
      await fetchRadarTasks();
      startPolling();

    } catch (err: any) {
      const errorDetail = err.response?.data?.detail || err.message || 'Failed to start radar scan';

      // Check if it's a browser service connection error
      if (errorDetail.includes('browser_service') || errorDetail.includes('unreachable') || errorDetail.includes('connect')) {
        addToast(
          'Cannot connect to browser agent. Start it with: ./scripts/start.sh growth',
          'error'
        );
        // Refresh browser status
        fetchBrowserStatus();
      } else {
        addToast(errorDetail, 'error');
      }
      setIsRunningRadar(false);
    }
  };

  const handleCancelRadar = async () => {
    try {
      const result = await workerApi.cancelAllTasks();
      addToast(`Cancelled ${result.cancelled_count} tasks`, 'success');
      setIsRunningRadar(false);
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to cancel tasks', 'error');
    }
  };

  // Direct platform search without pre-defined topics
  const handleDirectSearch = async () => {
    if (!directSearchKeywords.trim()) {
      addToast('Enter keywords to search', 'warning');
      return;
    }

    if (selectedPlatform === 'all') {
      addToast('Select a specific platform for direct search', 'warning');
      return;
    }

    const usesBrowserSearch = selectedPlatform !== 'web_search';

    // Browser-only platforms require the browser service.
    if (usesBrowserSearch && !browserStatus?.running) {
      addToast('Browser agent is not running. Start it with: ./scripts/start.sh growth', 'error');
      return;
    }

    const platform = selectedPlatform as Exclude<PlatformId, 'all'>;
    const platformConfig = PLATFORMS.find(p => p.id === platform);

    // Check if platform requires auth and if context is available
    const hasAuth = contextStatus?.platforms?.[platform]?.has_context ?? false;
    if (platformConfig?.requiresAuth && !hasAuth) {
      addToast(
        `${platformConfig.label} works best with authentication. Login to ${platformConfig.label} in your browser and sync cookies from stimulir-browser extension.`,
        'warning'
      );
    }

    setIsSearching(true);

    try {
      const keywords = directSearchKeywords.split(',').map(k => k.trim()).filter(Boolean);

      const request: PlatformSearchRequest = {
        platform,
        keywords,
        use_auth: usesBrowserSearch ? hasAuth : false,
        max_results: 15,
      };

      // Add subreddits for Reddit searches
      if (platform === 'reddit' && newTopic.subreddits) {
        request.subreddits = newTopic.subreddits.split(',').map(s => s.trim()).filter(Boolean);
      }

      // Add hashtags for Twitter/Instagram
      if ((platform === 'twitter' || platform === 'instagram') && newTopic.twitter_hashtags) {
        request.hashtags = newTopic.twitter_hashtags.split(',').map(h => h.trim()).filter(Boolean);
      }

      if (platform === 'substack' && newTopic.subreddits) {
        request.publications = newTopic.subreddits.split(',').map((p) => p.trim()).filter(Boolean);
      }

      await radarApi.searchPlatform(request);
      addToast(
        `Search started on ${platformConfig?.label}. Results will appear below.`,
        'success'
      );

      // Poll for new signals
      let pollCount = 0;
      const maxPolls = 12;
      const pollInterval = setInterval(async () => {
        pollCount++;
        if (pollCount >= maxPolls) {
          clearInterval(pollInterval);
          setIsSearching(false);
          addToast('Search completed. Check signals below.', 'success');
          return;
        }

        // Refresh signals (filter by platform)
        if (selectedTopic) {
          await fetchSignals(selectedTopic);
        }
      }, 10000);

    } catch (err: any) {
      const errorDetail = err.response?.data?.detail || err.message || 'Search failed';
      addToast(errorDetail, 'error');
      setIsSearching(false);
    }
  };

  const handleCreateTopic = async () => {
    if (!newTopic.name || !newTopic.keywords) {
      addToast('Please fill in topic name and keywords', 'warning');
      return;
    }

    if (!newTopic.platform) {
      addToast('Please select a platform for this topic', 'warning');
      return;
    }

    try {
      await topicsApi.create({
        project_id: selectedProject || undefined,
        name: newTopic.name,
        platform: newTopic.platform,
        keywords: newTopic.keywords.split(',').map(k => k.trim()).filter(Boolean),
        subreddits: newTopic.subreddits.split(',').map(s => s.trim()).filter(Boolean),
        substack_publications: newTopic.platform === 'substack'
          ? newTopic.subreddits.split(',').map((s) => s.trim()).filter(Boolean)
          : [],
        twitter_hashtags: newTopic.twitter_hashtags.split(',').map(h => h.trim()).filter(Boolean),
        linkedin_keywords: newTopic.linkedin_keywords.split(',').map(k => k.trim()).filter(Boolean),
        people_filters: newTopic.people_filters,
        exa_max_results: clampExaMaxResults(newTopic.exa_max_results),
        lookback_window: newTopic.lookback_window,
      });
      addToast('Topic created successfully', 'success');
      setShowTopicForm(false);
      setNewTopic({ ...DEFAULT_TOPIC_FORM_STATE });
      setDiscoveredSubreddits([]);
      setSelectedSuggestions(new Set());
      setLastDiscoveryPlatform(null);
      fetchTopics(selectedProject || undefined);
      fetchProjects(); // Refresh project counts
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to create topic', 'error');
    }
  };

  const handleEditTopic = (topic: GrowthTopic) => {
    // Prefill form with topic data
    setNewTopic({
      name: topic.name,
      platform: topic.platform || '',
      keywords: (topic.keywords || []).join(', '),
      subreddits: ((
        topic.platform === 'substack'
          ? (topic.substack_publications?.length ? topic.substack_publications : topic.subreddits)
          : topic.subreddits
      ) || []).join(', '),
      twitter_hashtags: (topic.twitter_hashtags || []).join(', '),
      linkedin_keywords: (topic.linkedin_keywords || []).join(', '),
      people_filters: topic.people_filters && topic.people_filters.length > 0 ? topic.people_filters : ['all'],
      exa_max_results: clampExaMaxResults(topic.exa_max_results),
      lookback_window: (topic.lookback_window || '30d') as '24h' | '3d' | '7d' | '30d',
    });
    setEditingTopicId(topic.id);
    setShowTopicForm(true);

    // Set discovery method based on platform
    if (topic.platform === 'linkedin') {
      setDiscoveryMethod('linkedin-graph');
    } else if (topic.platform === 'reddit') {
      setDiscoveryMethod('reddit-graph');
    } else {
      setDiscoveryMethod('browser');
    }
  };

  const handleUpdateTopic = async () => {
    if (!editingTopicId) return;

    if (!newTopic.name || !newTopic.keywords) {
      addToast('Please fill in topic name and keywords', 'warning');
      return;
    }

    try {
      await topicsApi.update(editingTopicId, {
        name: newTopic.name,
        // Platform is locked, don't update
        keywords: newTopic.keywords.split(',').map(k => k.trim()).filter(Boolean),
        subreddits: newTopic.subreddits.split(',').map(s => s.trim()).filter(Boolean),
        substack_publications: newTopic.platform === 'substack'
          ? newTopic.subreddits.split(',').map((s) => s.trim()).filter(Boolean)
          : [],
        twitter_hashtags: newTopic.twitter_hashtags.split(',').map(h => h.trim()).filter(Boolean),
        linkedin_keywords: newTopic.linkedin_keywords.split(',').map(k => k.trim()).filter(Boolean),
        people_filters: newTopic.people_filters,
        exa_max_results: clampExaMaxResults(newTopic.exa_max_results),
        lookback_window: newTopic.lookback_window,
      });

      // Update local state immediately
      setTopics(prev => prev.map(t =>
        t.id === editingTopicId
          ? {
              ...t,
              name: newTopic.name,
              keywords: newTopic.keywords.split(',').map(k => k.trim()).filter(Boolean),
              subreddits: newTopic.subreddits.split(',').map(s => s.trim()).filter(Boolean),
              substack_publications: newTopic.platform === 'substack'
                ? newTopic.subreddits.split(',').map((s) => s.trim()).filter(Boolean)
                : [],
              twitter_hashtags: newTopic.twitter_hashtags.split(',').map(h => h.trim()).filter(Boolean),
              linkedin_keywords: newTopic.linkedin_keywords.split(',').map(k => k.trim()).filter(Boolean),
              people_filters: newTopic.people_filters,
              exa_max_results: clampExaMaxResults(newTopic.exa_max_results),
              lookback_window: newTopic.lookback_window,
            }
          : t
      ));

      addToast('Topic updated successfully', 'success');
      setShowTopicForm(false);
      setEditingTopicId(null);
      setNewTopic({ ...DEFAULT_TOPIC_FORM_STATE });
      setDiscoveredSubreddits([]);
      setSelectedSuggestions(new Set());
      setLastDiscoveryPlatform(null);
    } catch (err: any) {
      console.error('Topic update error:', err.response?.status, err.response?.data);
      const errorMessage = err.response?.data?.detail
        || err.response?.data?.message
        || (err.response?.status === 403 ? 'Permission denied - superadmin required' : null)
        || (err.response?.status === 404 ? 'Topic not found' : null)
        || 'Failed to update topic';
      addToast(errorMessage, 'error');
    }
  };

  const handleCancelTopicForm = () => {
    setShowTopicForm(false);
    setEditingTopicId(null);
    setNewTopic({ ...DEFAULT_TOPIC_FORM_STATE });
    setDiscoveredSubreddits([]);
    setSelectedSuggestions(new Set());
    setShowSubredditDiscovery(false);
    setLastDiscoveryPlatform(null);
  };

  // Discover communities - supports Map of Reddit, Map of LinkedIn, and browser-based methods
  const handleDiscoverCommunities = async (platform: CommunityDiscoveryPlatform = 'reddit') => {
    const keywords = newTopic.keywords.split(',').map(k => k.trim()).filter(Boolean);
    const existingSubs = newTopic.subreddits.split(',').map(s => s.trim()).filter(Boolean);
    const linkedinKeywords = newTopic.linkedin_keywords.split(',').map(k => k.trim()).filter(Boolean);

    // Use linkedin keywords if available for linkedin discovery
    const searchKeywords = platform === 'linkedin' && linkedinKeywords.length > 0
      ? linkedinKeywords
      : keywords;

    if (searchKeywords.length === 0 && existingSubs.length === 0) {
      addToast('Add some keywords first to discover communities', 'warning');
      return;
    }

    setIsDiscovering(true);
    setShowSubredditDiscovery(true);
    setBrowserDiscoveryResults(null);
    setLastDiscoveryPlatform(platform);

    try {
      // Map of Reddit (graph-based, fast)
      if (platform === 'reddit' && discoveryMethod === 'reddit-graph') {
        let response;

        if (existingSubs.length > 0) {
          response = await subredditsApi.discover({
            seeds: existingSubs,
            depth: 2,
            min_weight: 8.0,
            max_results: 25,
          });
          setDiscoveredSubreddits(response.subreddits);
        } else {
          response = await subredditsApi.suggest({
            keywords: keywords,
            existing_subreddits: [],
            max_results: 25,
          });
          setDiscoveredSubreddits(response.subreddits);
        }

        addToast(`Found ${response.count} related subreddits via Map of Reddit`, 'success');
      }
      // Map of LinkedIn (browser-based, requires auth)
      else if (discoveryMethod === 'linkedin-graph' || (platform === 'linkedin' && discoveryMethod !== 'browser')) {
        if (!browserStatus?.running) {
          addToast('Browser agent not running. Start it with: ./scripts/start.sh growth', 'error');
          setIsDiscovering(false);
          return;
        }

        if (!linkedinGraphStatus?.has_auth) {
          addToast('LinkedIn authentication needed. Login to LinkedIn and sync cookies via stimulir-browser extension.', 'warning');
        }

        const response = await linkedinApi.discoverCommunities({
          keywords: searchKeywords,
          max_results: 25,
        });

        if (response.success) {
          // Convert to SubredditResult format for compatibility in the UI
          const asSubreddits: SubredditResult[] = response.communities.map(c => ({
            name: c.name,
            score: c.relevance_score || 0.5,
            connection_count: c.member_count || c.follower_count || 0,
          }));
          setDiscoveredSubreddits(asSubreddits);

          // Store full LinkedIn results with type info
          setBrowserDiscoveryResults({
            platform: 'linkedin',
            results: response.communities.map(c => ({
              name: c.name,
              description: c.description,
              url: c.url,
              followers: c.follower_count || c.member_count,
              type: c.type,
            })),
          });

          const breakdown = response.breakdown;
          addToast(
            `Found ${response.count} LinkedIn communities: ${breakdown?.groups || 0} groups, ${breakdown?.companies || 0} companies, ${breakdown?.influencers || 0} influencers, ${breakdown?.hashtags || 0} hashtags`,
            'success'
          );
        } else {
          throw new Error(response.message || 'LinkedIn discovery failed');
        }
      }
      // Browser Agent (works for any platform)
      else {
        if (!browserStatus?.running) {
          addToast('Browser agent not running. Start it with: ./scripts/start.sh growth', 'error');
          setIsDiscovering(false);
          return;
        }

        const hasAuth = contextStatus?.platforms?.[platform]?.has_context ?? false;

        const response = await radarApi.discoverCommunities({
          platform,
          keywords: searchKeywords,
          seed_communities: platform === 'reddit' ? existingSubs : undefined,
          use_auth: hasAuth,
          max_results: 25,
        });

        if (response.success) {
          const asSubreddits: SubredditResult[] = response.communities.map(c => ({
            name: c.name,
            score: c.relevance_score || 0.5,
            connection_count: c.member_count || 0,
          }));
          setDiscoveredSubreddits(asSubreddits);

          setBrowserDiscoveryResults({
            platform,
            results: response.communities.map(c => ({
              name: c.name,
              description: c.description,
              url: c.url,
              followers: c.member_count,
              type: c.type,
            })),
          });

          addToast(`Found ${response.count} communities on ${platform} via Browser Agent`, 'success');
        } else {
          throw new Error(response.message || 'Discovery failed');
        }
      }
    } catch (err: any) {
      console.error('Failed to discover communities:', err);
      addToast(err.response?.data?.detail || err.message || 'Failed to discover communities', 'error');
      setDiscoveredSubreddits([]);
    } finally {
      setIsDiscovering(false);
    }
  };

  // Legacy alias for backwards compatibility
  const handleDiscoverSubreddits = () => handleDiscoverCommunities('reddit');

  // Toggle subreddit selection
  const toggleSubredditSelection = (name: string) => {
    setSelectedSuggestions(prev => {
      const newSet = new Set(prev);
      if (newSet.has(name)) {
        newSet.delete(name);
      } else {
        newSet.add(name);
      }
      return newSet;
    });
  };

  // Add selected subreddits to the topic form
  const addSelectedSubreddits = () => {
    if (selectedSuggestions.size === 0) return;

    const discoveryPlatform = (lastDiscoveryPlatform ||
      (discoveryMethod === 'linkedin-graph'
        ? 'linkedin'
        : discoveryMethod === 'reddit-graph'
          ? 'reddit'
          : null)) as CommunityDiscoveryPlatform | null;

    const targetField = discoveryPlatform === 'linkedin' ? 'linkedin_keywords' : 'subreddits';
    const currentValue = targetField === 'linkedin_keywords' ? newTopic.linkedin_keywords : newTopic.subreddits;
    const currentItems = currentValue
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
    const currentItemsLower = new Set(currentItems.map((s) => s.toLowerCase()));
    const additions = Array.from(selectedSuggestions).filter(
      (item) => !currentItemsLower.has(item.trim().toLowerCase())
    );

    if (additions.length > 0) {
      const updated = currentItems.length > 0
        ? `${currentValue}, ${additions.join(', ')}`
        : additions.join(', ');

      if (targetField === 'linkedin_keywords') {
        setNewTopic({ ...newTopic, linkedin_keywords: updated });
      } else {
        setNewTopic({ ...newTopic, subreddits: updated });
      }

      const singular = discoveryPlatform === 'linkedin' ? 'LinkedIn community' : 'community';
      const plural = discoveryPlatform === 'linkedin' ? 'LinkedIn communities' : 'communities';
      addToast(`Added ${additions.length} ${additions.length > 1 ? plural : singular} to topic`, 'success');
    }

    setSelectedSuggestions(new Set());
    setShowSubredditDiscovery(false);
  };

  // Fetch graph status on mount
  useEffect(() => {
    const profileId = activeProfile?.id;
    if (!profileId) return;

    const fetchGraphStatus = async () => {
      if (graphStatusInFlightRef.current) return;
      const now = Date.now();
      const lastFetchAt = graphStatusFetchAtById.get(profileId) ?? 0;
      if (now - lastFetchAt < GRAPH_STATUS_COOLDOWN_MS) return;
      graphStatusInFlightRef.current = true;
      graphStatusFetchAtById.set(profileId, now);
      try {
        const status = await subredditsApi.getGraphStatus();
        setGraphStatus(status);
      } catch (err) {
        console.error('Failed to fetch graph status:', err);
      } finally {
        graphStatusInFlightRef.current = false;
      }
    };
    void fetchGraphStatus();
  }, [activeProfile?.id]);

  // Auto-suggest subreddits when keywords change (debounced)
  useEffect(() => {
    const keywords = newTopic.keywords.split(',').map(k => k.trim()).filter(Boolean);

    if (newTopic.platform !== 'reddit') {
      return;
    }

    // Only auto-suggest if we have 2+ keywords and no subreddits yet
    if (keywords.length < 2 || newTopic.subreddits.trim().length > 0) {
      return;
    }

    const timeoutId = setTimeout(async () => {
      try {
        const response = await subredditsApi.suggest({
          keywords: keywords,
          existing_subreddits: [],
          max_results: 10,
        });

        if (response.subreddits.length > 0) {
          setDiscoveredSubreddits(response.subreddits);
          setShowSubredditDiscovery(true);
        }
      } catch (err) {
        // Silent fail for auto-suggest
        console.error('Auto-suggest failed:', err);
      }
    }, 1000); // 1 second debounce

    return () => clearTimeout(timeoutId);
  }, [newTopic.keywords, newTopic.platform, newTopic.subreddits]);

  const handleQualifySignal = async (signalId: string) => {
    try {
      await signalsApi.qualify(signalId);
      setSignals(prev => prev.map(s =>
        s.id === signalId ? { ...s, stage: 'qualified' as const } : s
      ));
      addToast('Signal qualified and lead created', 'success');
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to qualify signal', 'error');
    }
  };

  const handleUnqualifySignal = async (signalId: string) => {
    try {
      await signalsApi.unqualify(signalId);
      setSignals(prev => prev.map(s =>
        s.id === signalId ? { ...s, stage: 'signal' as const, lead_id: undefined } : s
      ));
      addToast('Signal unqualified and lead removed', 'success');
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to unqualify signal', 'error');
    }
  };

  const handleDismissSignal = async (signalId: string) => {
    try {
      await signalsApi.dismiss(signalId);
      setSignals(prev => prev.map(s =>
        s.id === signalId ? { ...s, dismissed: true } : s
      ));
      addToast('Signal dismissed', 'success');
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to dismiss signal', 'error');
    }
  };

  const handleDeleteSignal = async (signalId: string) => {
    try {
      await signalsApi.delete(signalId);
      setSignals(prev => prev.filter(s => s.id !== signalId));
      addToast('Signal deleted', 'success');
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to delete signal', 'error');
    }
  };

  const handleAutoConvertSignal = async (signalId: string): Promise<{ success: boolean; lead_id?: string; error?: string }> => {
    try {
      const result = await signalsApi.autoConvert(signalId);
      if (result.success && result.lead_id) {
        // Update signal in local state to show it's converted
        setSignals(prev => prev.map(s =>
          s.id === signalId ? { ...s, stage: 'qualified' as const, lead_id: result.lead_id } : s
        ));
        addToast('Signal auto-converted to lead with profile enrichment', 'success');
      }
      return result;
    } catch (err: any) {
      const errorMsg = err.response?.data?.detail || 'Failed to auto-convert signal';
      addToast(errorMsg, 'error');
      return { success: false, error: errorMsg };
    }
  };

  const handleCreateProject = async () => {
    if (!newProjectName.trim()) {
      addToast('Please enter a project name', 'error');
      return;
    }
    try {
      const newProject = await projectsApi.create({
        name: newProjectName.trim(),
        color: newProjectColor,
      });
      setProjects(prev => [...prev, newProject]);
      setSelectedProject(newProject.id);
      setNewProjectName('');
      setShowProjectForm(false);
      addToast('Project created successfully', 'success');
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to create project', 'error');
    }
  };

  const handleDeleteProject = async (projectId: string) => {
    const project = projects.find(p => p.id === projectId);
    if (project?.is_default) {
      addToast('Cannot delete the default project', 'error');
      return;
    }
    try {
      await projectsApi.delete(projectId);
      setProjects(prev => prev.filter(p => p.id !== projectId));
      if (selectedProject === projectId) {
        const defaultProject = projects.find(p => p.is_default);
        setSelectedProject(defaultProject?.id || projects[0]?.id || null);
      }
      addToast('Project deleted', 'success');
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to delete project', 'error');
    }
  };

  const handleMoveTopicToProject = async (topicId: string, newProjectId: string) => {
    try {
      const result = await topicProjectApi.moveToProject(topicId, newProjectId, true);
      addToast(`Topic moved with ${result.signals_moved} signals`, 'success');
      setTopicMenuOpen(null);
      // Refresh data
      fetchProjects();
      fetchTopics(selectedProject || undefined);
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to move topic', 'error');
    }
  };

  const getSignalStatus = (signal: DemandSignal): 'new' | 'qualified' | 'converted' | 'dismissed' => {
    if (signal.dismissed) return 'dismissed';
    if (signal.lead_id) return 'converted';
    if (signal.stage === 'qualified') return 'qualified';
    return 'new';
  };

  const normalizeSignalPlatform = (source?: string | null) => {
    const signalPlatform = source?.toLowerCase() || '';
    const platformMap: Record<string, string> = {
      reddit: 'reddit',
      linkedin: 'linkedin',
      twitter: 'twitter_x',
      twitter_x: 'twitter_x',
      x: 'twitter_x',
      web_search: 'web_search',
      people: 'people',
      company: 'company',
      hackernews: 'hackernews',
      hacker_news: 'hackernews',
      instagram: 'instagram',
      producthunt: 'producthunt',
      product_hunt: 'producthunt',
      substack: 'substack',
    };
    return platformMap[signalPlatform] || signalPlatform;
  };

  const platformFilterValue = selectedPlatform === 'twitter' ? 'twitter_x' : selectedPlatform;
  const displayedTopics = selectedPlatform === 'all'
    ? topics
    : topics.filter((topic) => topic.platform === selectedPlatform);

  useEffect(() => {
    if (!selectedTopic || selectedPlatform === 'all') return;
    const active = topics.find((t) => t.id === selectedTopic);
    if (active && active.platform !== selectedPlatform) {
      setSelectedTopic(null);
    }
  }, [selectedPlatform, selectedTopic, topics]);

  const filteredSignals = signals.filter(signal => {
    // Search query filter
    if (searchQuery) {
      const query = searchQuery.toLowerCase();
      const matchesSearch = (
        signal.title?.toLowerCase().includes(query) ||
        signal.content?.toLowerCase().includes(query) ||
        signal.author?.toLowerCase().includes(query)
      );
      if (!matchesSearch) return false;
    }

    // Status filter
    if (signalFilters.status.length > 0) {
      const status = getSignalStatus(signal);
      if (!signalFilters.status.includes(status)) return false;
    }

    // Platform filter
    if (signalFilters.platforms.length > 0) {
      const normalizedPlatform = normalizeSignalPlatform(signal.source);
      if (!signalFilters.platforms.includes(normalizedPlatform)) return false;
    }

    // Enforce selected platform tab as an additional filter.
    if (selectedPlatform !== 'all') {
      const normalizedPlatform = normalizeSignalPlatform(signal.source);
      if (selectedPlatform === 'web_search') {
        if (!['web_search', 'people', 'company'].includes(normalizedPlatform)) return false;
      } else if (normalizedPlatform !== platformFilterValue) {
        return false;
      }
    }

    return true;
  });

  const getRadarTaskLabel = (task: GrowthWorkerTask) => {
    if (task.platform === 'reddit') {
      if (task.subreddit && task.keyword) return `r/${task.subreddit} - ${task.keyword}`;
      if (task.subreddit) return `r/${task.subreddit}`;
    }
    if (task.platform === 'linkedin') {
      if (task.group_name && task.keyword) return `${task.group_name} - ${task.keyword}`;
      if (task.keyword) return task.keyword;
      if (task.group_name) return task.group_name;
    }
    if (task.keyword) return task.keyword;
    return task.prompt_name || task.task_type;
  };

  const getRadarTaskBadgeClass = (status: string) => {
    if (status === 'running') return 'bg-white text-blue-700 border border-blue-300 dark:bg-card dark:text-blue-300 dark:border-blue-700';
    if (status === 'leased') return 'bg-white text-amber-700 border border-amber-300 dark:bg-card dark:text-amber-300 dark:border-amber-700';
    return 'bg-white text-slate-600 border border-slate-300 dark:bg-card dark:text-slate-300 dark:border-slate-700';
  };

  if (loading) {
    return (
      <div className={cn("flex items-center justify-center", compact ? "py-10" : "py-20")}>
        <RefreshCw className="w-8 h-8 animate-spin text-muted-foreground" />
      </div>
    );
  }

  const browserReady = browserStatus?.running === true;
  const selectedPlatformRequiresBrowser = selectedPlatform !== 'all' && selectedPlatform !== 'web_search';
  const normalizedTopicPlatform = String(newTopic.platform || '').trim().toLowerCase();
  const browserDiscoveryPlatform = isCommunityDiscoveryPlatform(normalizedTopicPlatform)
    ? normalizedTopicPlatform
    : null;
  const primaryDiscoveryPlatform: CommunityDiscoveryPlatform | null = discoveryMethod === 'linkedin-graph'
    ? 'linkedin'
    : discoveryMethod === 'reddit-graph'
      ? 'reddit'
      : browserDiscoveryPlatform;
  const canRunPrimaryDiscover = Boolean(primaryDiscoveryPlatform);

  return (
    <div className={cn("space-y-6", compact && "space-y-4")}>
      {/* Browser Service Warning */}
      {browserStatus && !browserReady && (
        <div className="bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800 rounded-xl p-4">
          <div className="flex items-start gap-3">
            <div className="p-2 bg-amber-100 dark:bg-amber-900/50 rounded-lg">
              <Zap className="w-5 h-5 text-amber-600 dark:text-amber-400" />
            </div>
            <div className="flex-1">
              <h3 className="font-semibold text-amber-800 dark:text-amber-200">Browser Agent Not Running</h3>
              <p className="text-sm text-amber-700 dark:text-amber-300 mt-1">
                {browserStatus.configured
                  ? 'The growth browser service is configured but not responding. Start it to enable radar scanning.'
                  : 'No browser service URL configured. Set GROWTH_BROWSER_SERVICE_URL in your .env file.'}
              </p>
              <div className="mt-2 flex items-center gap-4">
                <code className="text-xs bg-amber-100 dark:bg-amber-900/50 px-2 py-1 rounded font-mono">
                  ./scripts/start.sh growth
                </code>
                <button
                  onClick={fetchBrowserStatus}
                  className="text-xs text-amber-700 dark:text-amber-300 hover:underline"
                >
                  Refresh status
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Header */}
      <div className={cn("flex flex-col justify-between gap-4", compact && "gap-2", !compact && "sm:flex-row sm:items-center")}>
        <div className="min-w-0">
          <h2 className={cn("font-bold", compact ? "text-lg" : "text-2xl")}>Demand Radar</h2>
          <p className={cn("text-muted-foreground mt-1", compact && "mt-0.5 text-sm")}>
            Capture buying signals from communities and social platforms
          </p>
        </div>
        <div className={cn("flex items-center gap-2", compact && "flex-wrap")}>
          {/* Browser Status Indicator */}
          <div className={cn("flex items-center gap-2 text-sm", compact && "w-full")}>
            <div className={cn(
              "w-2 h-2 rounded-full",
              browserReady ? "bg-green-500" : browserStatus?.configured ? "bg-amber-500" : "bg-red-500"
            )} />
            <span className="text-muted-foreground">
              {browserReady ? 'Agent Ready' : browserStatus?.configured ? 'Agent Offline' : 'Not Configured'}
            </span>
          </div>

          {/* Refresh Button */}
          <button
            onClick={() => {
              fetchTopics(selectedProject || undefined);
              fetchSignals(selectedTopic);
              fetchProjects();
              fetchBrowserStatus();
            }}
            className="p-2 hover:bg-secondary rounded-lg transition-colors text-muted-foreground"
            title="Refresh data"
          >
            <RefreshCw className="w-5 h-5" />
          </button>

          {isRunningRadar ? (
            <button
              onClick={handleCancelRadar}
              className={cn(
                "flex items-center gap-2 rounded-lg font-medium transition-colors bg-red-500 text-white hover:bg-red-600",
                compact ? "px-3 py-1.5 text-sm" : "px-4 py-2"
              )}
            >
              <X className="w-4 h-4" />
              Cancel
            </button>
          ) : (
            <button
              onClick={handleRunRadar}
              disabled={!browserReady}
              title={!browserReady ? 'Start the growth browser service first' : undefined}
              className={cn(
                "flex items-center gap-2 rounded-lg font-medium transition-colors",
                compact ? "px-3 py-1.5 text-sm" : "px-4 py-2",
                !browserReady
                  ? "bg-secondary text-muted-foreground cursor-not-allowed"
                  : "bg-primary text-primary-foreground hover:bg-primary/90"
              )}
            >
              <Radar className="w-4 h-4" />
              Run Radar
            </button>
          )}
        </div>
      </div>

      {/* Worker Status Bar - Shows active workers */}
      {browserStatus?.running && (isRunningRadar || isSearching) && (
        <WorkerStatusBar isRunning={isRunningRadar || isSearching} />
      )}

      {/* Live Radar Task Status */}
      {isRunningRadar && (
        <div className="bg-card border border-border rounded-xl p-4 space-y-3">
          <div className="flex items-center justify-between gap-3">
            <button
              type="button"
              onClick={() => setShowRadarTasks((prev) => !prev)}
              className="flex min-w-0 items-center gap-2 rounded-lg px-1 py-1 text-left hover:bg-secondary/50"
              aria-expanded={showRadarTasks}
              aria-label={showRadarTasks ? 'Collapse radar tasks' : 'Expand radar tasks'}
            >
              <Loader2 className="w-4 h-4 animate-spin text-primary" />
              <h3 className="font-semibold">Radar Tasks In Progress</h3>
              <ChevronDown className={cn('h-4 w-4 text-muted-foreground transition-transform', showRadarTasks && 'rotate-180')} />
            </button>
            <span className="text-xs text-muted-foreground whitespace-nowrap">
              {workerStatus?.queue.total_running || 0} running, {workerStatus?.queue.total_pending || 0} pending
              {typeof workerStatus?.worker.max_parallel === 'number' ? `, cap ${workerStatus.worker.max_parallel}` : ''}
            </span>
          </div>

          {showRadarTasks ? (
            radarTasks.length > 0 ? (
            <div
              className={cn(
                'space-y-2 overflow-y-auto pr-1 [touch-action:pan-y] [overscroll-behavior:contain] [-webkit-overflow-scrolling:touch]',
                compact ? 'max-h-[30vh]' : 'max-h-[26rem]'
              )}
            >
              {radarTasks.map((task) => (
                <div
                  key={task.id}
                  className="flex items-start justify-between gap-2 bg-white border border-border rounded-lg px-2.5 py-2 sm:gap-3 sm:px-3 dark:bg-card"
                >
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-medium leading-snug break-words line-clamp-2">{getRadarTaskLabel(task)}</p>
                    <p className="text-xs text-muted-foreground leading-snug break-words line-clamp-2">
                      {(task.platform || 'unknown').toUpperCase()} - {task.task_type}
                    </p>
                  </div>
                  <span className={cn('shrink-0 text-[11px] rounded-full px-2 py-0.5 capitalize', getRadarTaskBadgeClass(task.status))}>
                    {task.status}
                  </span>
                </div>
              ))}
            </div>
            ) : (
            <p className="text-sm text-muted-foreground">Queue is warming up. Task details will appear shortly.</p>
            )
          ) : (
            <p className="text-sm text-muted-foreground">Hidden. Expand to view active radar tasks.</p>
          )}
        </div>
      )}

      {/* Platform Tabs & Direct Search */}
      <div className={cn("bg-card border border-border rounded-xl space-y-4", compact ? "space-y-3 p-2.5" : "p-4")}>
        {/* Platform Tabs */}
        <div className={cn('items-center gap-2 pb-2', compact ? 'flex flex-wrap overflow-visible' : 'flex overflow-x-auto')}>
          {PLATFORMS.map((platform) => {
            const hasContext = contextStatus?.platforms?.[platform.id]?.has_context ?? false;
            const isSelected = selectedPlatform === platform.id;

            return (
              <button
                key={platform.id}
                onClick={() => setSelectedPlatform(platform.id)}
                className={cn(
                  "inline-flex items-center gap-2 rounded-lg font-medium whitespace-nowrap transition-colors",
                  compact ? "px-2.5 py-1.5 text-[11px]" : "px-3 py-2 text-sm",
                  isSelected
                    ? "bg-primary text-primary-foreground"
                    : "bg-secondary hover:bg-secondary/80 text-muted-foreground hover:text-foreground"
                )}
              >
                <PlatformFilterIcon platform={platform} />
                <span>{platform.label}</span>
                {platform.requiresAuth && (
                  <span className={cn(
                    "w-2 h-2 rounded-full",
                    hasContext ? "bg-green-500" : "bg-amber-500"
                  )} title={hasContext ? 'Authenticated' : 'No auth - login to browser and sync'} />
                )}
              </button>
            );
          })}
        </div>

        {/* Direct Search Bar */}
        {selectedPlatform !== 'all' && (
          <div className={cn("flex items-center gap-3", compact && "flex-col items-stretch")}>
            <div className="flex-1 relative">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
              <input
                type="text"
                value={directSearchKeywords}
                onChange={(e) => setDirectSearchKeywords(e.target.value)}
                placeholder={
                  selectedPlatform === 'web_search'
                    ? `Search ${PLATFORMS.find(p => p.id === selectedPlatform)?.label} for people/company queries (comma-separated)...`
                    : `Search ${PLATFORMS.find(p => p.id === selectedPlatform)?.label} for keywords (comma-separated)...`
                }
                className={cn(
                  "w-full pl-10 pr-4 bg-secondary rounded-lg focus:outline-none focus:ring-2 focus:ring-primary",
                  compact ? "py-2 text-sm" : "py-2.5"
                )}
                onKeyDown={(e) => e.key === 'Enter' && handleDirectSearch()}
              />
            </div>
            <button
              onClick={handleDirectSearch}
              disabled={isSearching || (selectedPlatformRequiresBrowser && !browserReady) || !directSearchKeywords.trim()}
                className={cn(
                  "flex items-center gap-2 rounded-lg font-medium transition-colors",
                  compact ? "w-full justify-center px-3 py-2 text-sm" : "px-4 py-2.5",
                  isSearching || (selectedPlatformRequiresBrowser && !browserReady) || !directSearchKeywords.trim()
                    ? "bg-secondary text-muted-foreground cursor-not-allowed"
                    : "bg-gradient-to-r from-orange-500 to-amber-500 text-white hover:from-orange-600 hover:to-amber-600"
              )}
            >
              {isSearching ? (
                <RefreshCw className="w-4 h-4 animate-spin" />
              ) : (
                <Search className="w-4 h-4" />
              )}
              {isSearching ? 'Searching...' : 'Search'}
            </button>
          </div>
        )}

        {/* Auth hint for selected platform */}
        {selectedPlatform !== 'all' && PLATFORMS.find(p => p.id === selectedPlatform)?.requiresAuth &&
         !contextStatus?.platforms?.[selectedPlatform]?.has_context && (
          <div className="flex items-center gap-2 p-3 bg-amber-50 dark:bg-amber-950/30 rounded-lg text-sm">
            <Zap className="w-4 h-4 text-amber-500" />
            <span className="text-amber-700 dark:text-amber-300">
              For best results, login to {PLATFORMS.find(p => p.id === selectedPlatform)?.label} in your browser,
              then sync cookies using the stimulir-browser extension.
            </span>
          </div>
        )}
      </div>

      {/* Project Selector */}
      <div className={cn("bg-card border border-border rounded-xl", compact ? "p-3" : "p-4")}>
        <div className="flex items-center justify-between mb-3">
          <div className="flex items-center gap-2">
            <FolderKanban className="w-5 h-5 text-muted-foreground" />
            <h3 className="font-semibold">Project</h3>
          </div>
          {!compact ? (
            <button
              onClick={() => setShowProjectForm(!showProjectForm)}
              className="flex items-center gap-1 text-sm text-primary hover:text-primary/80 transition-colors"
            >
              <Plus className="w-4 h-4" />
              New Project
            </button>
          ) : null}
        </div>

        {/* Project Dropdown */}
        {compact ? (
          <div className="space-y-2">
            <div className="rounded-lg border border-border bg-secondary/30 px-3 py-2">
              <label className="mb-1 block text-xs font-medium text-muted-foreground">Select project</label>
              <select
                value={selectedProject || ''}
                onChange={(e) => setSelectedProject(e.target.value || null)}
                className="w-full rounded-md border border-border bg-card px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-primary/40"
              >
                {projects.length === 0 ? <option value="">No projects</option> : null}
                {projects.map((project) => (
                  <option key={project.id} value={project.id}>
                    {project.name} ({project.topic_count} topics, {project.signal_count || 0} signals)
                  </option>
                ))}
              </select>
            </div>
          </div>
        ) : (
          <div className="relative" data-project-dropdown>
            <button
              onClick={() => setShowProjectDropdown(!showProjectDropdown)}
              className="w-full flex items-center justify-between px-4 py-3 bg-secondary/50 hover:bg-secondary rounded-lg transition-colors"
            >
              <div className="flex items-center gap-3">
                <div
                  className="w-3 h-3 rounded-full"
                  style={{ backgroundColor: projects.find(p => p.id === selectedProject)?.color || '#6366F1' }}
                />
                <span className="font-medium">
                  {projects.find(p => p.id === selectedProject)?.name || 'Select Project'}
                </span>
                {projects.find(p => p.id === selectedProject)?.is_default && (
                  <span className="text-xs bg-primary/10 text-primary px-2 py-0.5 rounded-full">Default</span>
                )}
              </div>
              <div className="flex items-center gap-2">
                <span className="text-xs text-muted-foreground">
                  {projects.find(p => p.id === selectedProject)?.topic_count || 0} topics, {' '}
                  {projects.find(p => p.id === selectedProject)?.signal_count || 0} signals
                </span>
                <ChevronDown className={cn("w-4 h-4 transition-transform", showProjectDropdown && "rotate-180")} />
              </div>
            </button>

            {/* Dropdown Menu */}
            {showProjectDropdown && (
              <div className="absolute z-20 w-full mt-1 bg-card border border-border rounded-lg shadow-lg overflow-hidden">
                {projects.map((project) => (
                  <button
                    key={project.id}
                    onClick={() => {
                      setSelectedProject(project.id);
                      setShowProjectDropdown(false);
                    }}
                    className={cn(
                      "w-full flex items-center justify-between px-4 py-3 hover:bg-secondary/50 transition-colors",
                      selectedProject === project.id && "bg-secondary"
                    )}
                  >
                    <div className="flex items-center gap-3">
                      <div
                        className="w-3 h-3 rounded-full"
                        style={{ backgroundColor: project.color || '#6366F1' }}
                      />
                      <span className="font-medium">{project.name}</span>
                      {project.is_default && (
                        <span className="text-xs bg-primary/10 text-primary px-2 py-0.5 rounded-full">Default</span>
                      )}
                    </div>
                    <div className="flex items-center gap-3">
                      <span className="text-xs text-muted-foreground">
                        {project.topic_count} topics
                      </span>
                      {!project.is_default && (
                        <button
                          onClick={(e) => {
                            e.stopPropagation();
                            handleDeleteProject(project.id);
                          }}
                          className="p-1 hover:bg-red-100 dark:hover:bg-red-900/30 rounded text-red-500"
                          title="Delete project"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      )}
                    </div>
                  </button>
                ))}
              </div>
            )}
          </div>
        )}

        {/* New Project Form */}
        {showProjectForm && (
          <div className="mt-3 p-3 bg-secondary/30 rounded-lg space-y-3">
            <input
              type="text"
              placeholder="Project name (e.g., Q1 Accounting Campaign)"
              value={newProjectName}
              onChange={(e) => setNewProjectName(e.target.value)}
              className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
              onKeyDown={(e) => e.key === 'Enter' && handleCreateProject()}
            />
            <div className="flex items-center gap-3">
              <label className="text-sm text-muted-foreground">Color:</label>
              <div className="flex gap-2">
                {['#6366F1', '#EC4899', '#F59E0B', '#10B981', '#3B82F6', '#8B5CF6'].map((color) => (
                  <button
                    key={color}
                    onClick={() => setNewProjectColor(color)}
                    className={cn(
                      "w-6 h-6 rounded-full transition-transform",
                      newProjectColor === color && "ring-2 ring-offset-2 ring-primary scale-110"
                    )}
                    style={{ backgroundColor: color }}
                  />
                ))}
              </div>
            </div>
            <div className="flex gap-2">
              <button
                onClick={handleCreateProject}
                className="flex-1 px-3 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:bg-primary/90"
              >
                Create Project
              </button>
              <button
                onClick={() => {
                  setShowProjectForm(false);
                  setNewProjectName('');
                }}
                className="px-3 py-2 bg-secondary text-muted-foreground rounded-lg text-sm hover:bg-secondary/80"
              >
                Cancel
              </button>
            </div>
          </div>
        )}

        {/* Analysis Configuration for selected project */}
        {selectedProject && (
          <AnalysisConfigPanel projectId={selectedProject} className="mt-3" />
        )}
      </div>

      {/* Topics Bar */}
      <div className="bg-card border border-border rounded-xl p-4">
        <div className="flex items-center justify-between mb-3">
          <h3 className="font-semibold">Topics</h3>
          <button
            onClick={() => setShowTopicForm(!showTopicForm)}
            className="flex items-center gap-1 text-sm text-primary hover:text-primary/80 transition-colors"
          >
            <Plus className="w-4 h-4" />
            Add Topic
          </button>
        </div>

        {/* Topic Form */}
        {showTopicForm && (
          <div className="mb-4 p-4 bg-secondary/30 rounded-lg space-y-3">
            {/* Platform Selection - Required (Locked when editing) */}
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-muted-foreground">
                Platform *{editingTopicId && <span className="text-amber-500 ml-1">(locked)</span>}
              </label>
              <div className="flex flex-wrap gap-2">
                {PLATFORMS.filter(p => p.id !== 'all').map((platform) => (
                  <button
                    key={platform.id}
                    onClick={() => {
                      if (editingTopicId) return; // Locked when editing
                      setNewTopic({
                        ...newTopic,
                        platform: platform.id,
                        people_filters: platform.id === 'web_search'
                          ? (newTopic.people_filters?.length ? newTopic.people_filters : ['all'])
                          : ['all'],
                      });
                      if (platform.id === 'web_search') {
                        setShowSubredditDiscovery(false);
                        setDiscoveredSubreddits([]);
                        setSelectedSuggestions(new Set());
                        setLastDiscoveryPlatform(null);
                      }
                      // Auto-set discovery method based on platform
                      if (platform.id === 'linkedin') {
                        setDiscoveryMethod('linkedin-graph');
                      } else if (platform.id === 'reddit') {
                        setDiscoveryMethod('reddit-graph');
                      } else {
                        setDiscoveryMethod('browser');
                      }
                    }}
                    disabled={!!editingTopicId}
                    className={cn(
                      "flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm border transition-all",
                      newTopic.platform === platform.id
                        ? platform.id === 'linkedin'
                          ? "bg-blue-600 text-white border-blue-600"
                          : platform.id === 'reddit'
                          ? "bg-orange-500 text-white border-orange-500"
                          : "bg-primary text-primary-foreground border-primary"
                        : "bg-background border-border hover:border-primary/50",
                      editingTopicId && "opacity-60 cursor-not-allowed"
                    )}
                  >
                    <PlatformFilterIcon platform={platform} />
                    <span>{platform.label}</span>
                  </button>
                ))}
              </div>
            </div>

            <input
              type="text"
              placeholder="Topic name"
              value={newTopic.name}
              onChange={(e) => setNewTopic({ ...newTopic, name: e.target.value })}
              className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
            />
            <input
              type="text"
              placeholder={newTopic.platform === 'web_search'
                ? "People/company queries (comma-separated)"
                : "Keywords (comma-separated)"}
              value={newTopic.keywords}
              onChange={(e) => setNewTopic({ ...newTopic, keywords: e.target.value })}
              className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
            />

            {newTopic.platform === 'web_search' && (
              <div className="space-y-1.5">
                <label className="text-xs font-medium text-muted-foreground">
                  People Source Filters
                </label>
                <div className="flex flex-wrap gap-2">
                  {PEOPLE_FILTER_OPTIONS.map((option) => {
                    const selected = (newTopic.people_filters || ['all']).includes(option.value);
                    return (
                      <button
                        key={option.value}
                        onClick={() => togglePeopleFilter(option.value)}
                        className={cn(
                          "px-3 py-1.5 rounded-lg text-xs border transition-colors",
                          selected
                            ? "bg-primary text-primary-foreground border-primary"
                            : "bg-background border-border hover:border-primary/50"
                        )}
                      >
                        {option.label}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            {newTopic.platform === 'web_search' && (
              <div className="space-y-1.5">
                <label className="text-xs font-medium text-muted-foreground">
                  Results Per Query (1-25)
                </label>
                <input
                  type="number"
                  min={1}
                  max={25}
                  step={1}
                  value={newTopic.exa_max_results}
                  onChange={(e) =>
                    setNewTopic({
                      ...newTopic,
                      exa_max_results: clampExaMaxResults(e.target.value),
                    })
                  }
                  className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                />
              </div>
            )}

            <div className="space-y-1.5">
              <label className="text-xs font-medium text-muted-foreground">Lookback Window</label>
              <select
                value={newTopic.lookback_window}
                onChange={(e) =>
                  setNewTopic({
                    ...newTopic,
                    lookback_window: e.target.value as '24h' | '3d' | '7d' | '30d',
                  })
                }
                className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
              >
                {LOOKBACK_OPTIONS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </div>

            {newTopic.platform !== 'web_search' && (
              <>
            {/* Discovery Method Toggle */}
            <div className={cn('p-2 bg-secondary/50 rounded-lg', compact ? 'space-y-2' : 'flex items-center gap-2')}>
              <span className="text-xs text-muted-foreground">Discovery:</span>
              <div className={cn('rounded-lg overflow-hidden border border-border', compact ? 'grid grid-cols-3' : 'flex')}>
                <button
                  onClick={() => setDiscoveryMethod('reddit-graph')}
                  className={cn(
                    "px-3 py-1 text-xs font-medium transition-colors inline-flex items-center justify-center gap-1",
                    discoveryMethod === 'reddit-graph'
                      ? "bg-primary text-primary-foreground"
                      : "bg-background hover:bg-secondary"
                  )}
                  title="Fast, uses pre-computed Map of Reddit graph (115K+ subreddits)"
                >
                  <Map className="w-3 h-3 inline mr-1" />
                  Reddit
                </button>
                <button
                  onClick={() => setDiscoveryMethod('linkedin-graph')}
                  className={cn(
                    "px-3 py-1 text-xs font-medium transition-colors inline-flex items-center justify-center gap-1",
                    discoveryMethod === 'linkedin-graph'
                      ? "bg-blue-600 text-white"
                      : "bg-background hover:bg-secondary"
                  )}
                  title="Map of LinkedIn - discover groups, companies, influencers"
                >
                  <img src="/icons/linkedin.svg" alt="LinkedIn" className="h-3.5 w-3.5" />
                  <span className={cn(compact && 'hidden sm:inline')}>LinkedIn</span>
                </button>
                <button
                  onClick={() => setDiscoveryMethod('browser')}
                  className={cn(
                    "px-3 py-1 text-xs font-medium transition-colors inline-flex items-center justify-center gap-1",
                    discoveryMethod === 'browser'
                      ? "bg-gradient-to-r from-orange-500 to-amber-500 text-white"
                      : "bg-background hover:bg-secondary"
                  )}
                  title="Live search using browser agent (works for all platforms)"
                >
                  <Globe className="w-3 h-3 inline mr-1" />
                  Browser
                </button>
              </div>
              {discoveryMethod === 'browser' && !browserStatus?.running && (
                <span className="text-xs text-amber-600">Agent offline</span>
              )}
              {discoveryMethod === 'linkedin-graph' && !linkedinGraphStatus?.has_auth && (
                <span className="text-xs text-amber-600">Needs auth</span>
              )}
            </div>

            {/* Communities Discovery - dynamic based on selected method */}
            <div className="space-y-2">
              <div className={cn('flex gap-2', compact && 'flex-col')}>
                <input
                  type="text"
                  placeholder={
                    discoveryMethod === 'reddit-graph'
                      ? "Subreddits (comma-separated, e.g., webdev, programming)"
                      : discoveryMethod === 'linkedin-graph'
                      ? "LinkedIn groups, companies (comma-separated, e.g., CFO Network, Fintech)"
                      : "Communities (comma-separated)"
                  }
                  value={discoveryMethod === 'linkedin-graph' ? newTopic.linkedin_keywords : newTopic.subreddits}
                  onChange={(e) => {
                    if (discoveryMethod === 'linkedin-graph') {
                      setNewTopic({ ...newTopic, linkedin_keywords: e.target.value });
                    } else {
                      setNewTopic({ ...newTopic, subreddits: e.target.value });
                    }
                  }}
                  className="min-w-0 flex-1 px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                />
                <button
                  onClick={() => {
                    if (!primaryDiscoveryPlatform) {
                      addToast(
                        'Community discovery is supported for Reddit, LinkedIn, Twitter/X, Instagram, Product Hunt, Substack, and Hacker News topics.',
                        'warning'
                      );
                      return;
                    }
                    handleDiscoverCommunities(primaryDiscoveryPlatform);
                  }}
                  disabled={isDiscovering || (discoveryMethod === 'browser' && !browserStatus?.running) || !canRunPrimaryDiscover}
                  className={cn(
                    "flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg text-sm font-medium transition-all min-w-0",
                    discoveryMethod === 'reddit-graph'
                      ? "bg-primary text-primary-foreground hover:bg-primary/90"
                      : discoveryMethod === 'linkedin-graph'
                      ? "bg-blue-600 text-white hover:bg-blue-700"
                      : "bg-gradient-to-r from-orange-500 to-amber-500 text-white hover:from-orange-600 hover:to-amber-600",
                    "disabled:opacity-50 disabled:cursor-not-allowed",
                    compact && 'w-full'
                  )}
                  title={
                    discoveryMethod === 'reddit-graph'
                      ? "Discover via Map of Reddit"
                      : discoveryMethod === 'linkedin-graph'
                      ? "Discover via Map of LinkedIn"
                      : primaryDiscoveryPlatform
                      ? `Discover via Browser Agent on ${primaryDiscoveryPlatform}`
                      : "Select a supported topic platform to discover communities"
                  }
                >
                  {isDiscovering ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <Map className="w-4 h-4" />
                  )}
                  <span className={cn(compact ? 'inline' : 'hidden sm:inline')}>Discover</span>
                </button>
              </div>

              {/* Discovery method hint */}
              {discoveryMethod === 'reddit-graph' && graphStatus?.loaded && (
                <p className="text-xs text-muted-foreground flex items-center gap-1">
                  <Sparkles className="w-3 h-3" />
                  Powered by Map of Reddit ({graphStatus.node_count?.toLocaleString()} communities)
                </p>
              )}
              {discoveryMethod === 'linkedin-graph' && (
                <p className="text-xs text-muted-foreground flex items-center gap-1">
                  <Map className="w-3 h-3" />
                  Map of LinkedIn - discovers groups, companies, influencers, hashtags
                </p>
              )}
              {discoveryMethod === 'browser' && (
                <p className="text-xs text-muted-foreground flex items-center gap-1">
                  <Globe className="w-3 h-3" />
                  {primaryDiscoveryPlatform
                    ? 'Live search via browser agent'
                    : 'Select a supported topic platform to enable community discovery'}
                </p>
              )}
            </div>

            {/* LinkedIn Keywords (for browser-based discovery) */}
            <div className="space-y-2">
              <div className={cn('flex gap-2', compact && 'flex-col')}>
                <input
                  type="text"
                  placeholder="LinkedIn keywords (optional, for LinkedIn radar)"
                  value={newTopic.linkedin_keywords}
                  onChange={(e) => setNewTopic({ ...newTopic, linkedin_keywords: e.target.value })}
                  className="min-w-0 flex-1 px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                />
                <div className={cn('flex gap-2', compact && 'grid grid-cols-2')}>
                  <button
                    onClick={() => handleDiscoverCommunities('linkedin')}
                    disabled={isDiscovering || !browserStatus?.running}
                    className={cn(
                      'flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg text-sm font-medium transition-all min-w-0',
                      'bg-blue-500 text-white hover:bg-blue-600',
                      'disabled:opacity-50 disabled:cursor-not-allowed',
                      compact && 'w-full'
                    )}
                    title="Discover LinkedIn groups, companies, and influencers"
                  >
                    {isDiscovering ? (
                      <Loader2 className="w-4 h-4 animate-spin" />
                    ) : (
                      <img src="/icons/linkedin.svg" alt="LinkedIn" className="h-3.5 w-3.5" />
                    )}
                    <span className={cn(compact ? 'hidden' : 'hidden sm:inline')}>LinkedIn</span>
                  </button>
                  <button
                    onClick={() => handleDiscoverCommunities('twitter')}
                    disabled={isDiscovering || !browserStatus?.running}
                    className={cn(
                      'flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg text-sm font-medium transition-all min-w-0',
                      'bg-sky-500 text-white hover:bg-sky-600',
                      'disabled:opacity-50 disabled:cursor-not-allowed',
                      compact && 'w-full'
                    )}
                    title="Discover Twitter hashtags and accounts"
                  >
                    {isDiscovering ? (
                      <Loader2 className="w-4 h-4 animate-spin" />
                    ) : (
                      <img src="/icons/twitter.svg" alt="X" className="h-3.5 w-3.5" />
                    )}
                    <span className={cn(compact ? 'hidden' : 'hidden sm:inline')}>Twitter</span>
                  </button>
                </div>
              </div>
            </div>

            {/* Community Discovery Panel - adapts to platform */}
            {showSubredditDiscovery && (() => {
              // Determine which platform we're discovering for
              const discoveryPlatform = browserDiscoveryResults?.platform ||
                (discoveryMethod === 'linkedin-graph' ? 'linkedin' :
                 discoveryMethod === 'reddit-graph'
                   ? 'reddit'
                   : (lastDiscoveryPlatform || primaryDiscoveryPlatform || 'reddit'));

              const platformConfig: Record<string, { title: string; icon: string; color: string; prefix: string; emptyMsg: string }> = {
                reddit: {
                  title: 'Related Subreddits',
                  icon: '🟠',
                  color: 'text-orange-500',
                  prefix: 'r/',
                  emptyMsg: 'No related subreddits found. Try different keywords or seed subreddits.'
                },
                linkedin: {
                  title: 'LinkedIn Communities',
                  icon: '🔵',
                  color: 'text-blue-600',
                  prefix: '',
                  emptyMsg: 'No LinkedIn communities found. Try different keywords.'
                },
                twitter: {
                  title: 'Twitter/X Communities',
                  icon: '⚫',
                  color: 'text-gray-800',
                  prefix: '#',
                  emptyMsg: 'No Twitter communities found. Try different keywords.'
                },
                instagram: {
                  title: 'Instagram Communities',
                  icon: '📸',
                  color: 'text-pink-500',
                  prefix: '#',
                  emptyMsg: 'No Instagram communities found. Try different keywords.'
                },
                producthunt: {
                  title: 'Product Hunt Communities',
                  icon: '🚀',
                  color: 'text-orange-500',
                  prefix: '',
                  emptyMsg: 'No Product Hunt communities found. Try different keywords.'
                },
                substack: {
                  title: 'Substack Publications',
                  icon: '📝',
                  color: 'text-amber-600',
                  prefix: '',
                  emptyMsg: 'No Substack publications found. Try different keywords.'
                },
                hackernews: {
                  title: 'Hacker News Communities',
                  icon: '🟠',
                  color: 'text-orange-600',
                  prefix: '',
                  emptyMsg: 'No Hacker News communities found. Try different keywords.'
                },
              };

              const config = platformConfig[discoveryPlatform] || platformConfig.reddit;

              return (
                <div className="p-3 bg-background border border-border rounded-lg space-y-3">
                  <div className="flex items-center justify-between">
                    <h4 className="text-sm font-medium flex items-center gap-2">
                      <Map className={cn("w-4 h-4", config.color)} />
                      {config.title}
                    </h4>
                    <button
                      onClick={() => setShowSubredditDiscovery(false)}
                      className="p-1 hover:bg-secondary rounded"
                    >
                      <X className="w-4 h-4" />
                    </button>
                  </div>

                  {isDiscovering ? (
                    <div className="flex items-center justify-center py-6">
                      <Loader2 className={cn("w-5 h-5 animate-spin", config.color)} />
                      <span className="ml-2 text-sm text-muted-foreground">
                        {discoveryPlatform === 'linkedin'
                          ? 'Discovering LinkedIn groups, companies, influencers...'
                          : discoveryPlatform === 'twitter'
                          ? 'Discovering Twitter/X accounts and hashtags...'
                          : discoveryPlatform === 'instagram'
                          ? 'Discovering Instagram accounts and hashtags...'
                          : discoveryPlatform === 'producthunt'
                          ? 'Discovering Product Hunt topics and makers...'
                          : discoveryPlatform === 'substack'
                          ? 'Discovering Substack publications and writers...'
                          : discoveryPlatform === 'hackernews'
                          ? 'Discovering Hacker News threads and themes...'
                          : 'Analyzing community relationships...'}
                      </span>
                    </div>
                  ) : discoveredSubreddits.length > 0 ? (
                    <>
                      <div className="flex flex-wrap gap-2 max-h-48 overflow-y-auto">
                        {discoveredSubreddits.map((sub) => {
                          const isSelected = selectedSuggestions.has(sub.name);
                          // Get extra info from browserDiscoveryResults if available
                          const extraInfo = browserDiscoveryResults?.results?.find(r => r.name === sub.name);
                          return (
                            <button
                              key={sub.name}
                              onClick={() => toggleSubredditSelection(sub.name)}
                              className={cn(
                                "flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium transition-all",
                                isSelected
                                  ? discoveryPlatform === 'linkedin'
                                    ? "bg-blue-600 text-white"
                                    : discoveryPlatform === 'twitter'
                                    ? "bg-sky-600 text-white"
                                    : discoveryPlatform === 'instagram'
                                    ? "bg-pink-600 text-white"
                                    : discoveryPlatform === 'substack'
                                    ? "bg-amber-600 text-white"
                                    : discoveryPlatform === 'producthunt'
                                    ? "bg-orange-500 text-white"
                                    : discoveryPlatform === 'hackernews'
                                    ? "bg-orange-600 text-white"
                                    : "bg-orange-500 text-white"
                                  : "bg-secondary hover:bg-secondary/80"
                              )}
                              title={extraInfo?.type
                                ? `${extraInfo.type} | ${sub.connection_count} members/followers`
                                : `Score: ${sub.score} | Connections: ${sub.connection_count}${sub.via?.length ? ` | Via: ${sub.via.join(', ')}` : ''}`}
                            >
                              {isSelected && <Check className="w-3 h-3" />}
                              <span>{config.prefix}{sub.name}</span>
                              {extraInfo?.type && (
                                <span className={cn(
                                  "px-1 py-0.5 rounded text-[10px]",
                                  isSelected ? "bg-white/20" : "bg-background"
                                )}>
                                  {extraInfo.type}
                                </span>
                              )}
                              <span className={cn(
                                "px-1 py-0.5 rounded text-[10px]",
                                isSelected ? "bg-white/20" : "bg-background"
                              )}>
                                {sub.connection_count}
                              </span>
                            </button>
                          );
                        })}
                      </div>

                      {selectedSuggestions.size > 0 && (
                        <div className="flex items-center justify-between pt-2 border-t border-border">
                          <span className="text-xs text-muted-foreground">
                            {selectedSuggestions.size} selected
                          </span>
                          <button
                            onClick={addSelectedSubreddits}
                            className={cn(
                              "flex items-center gap-1.5 px-3 py-1.5 text-white rounded-lg text-xs font-medium transition-colors",
                              discoveryPlatform === 'linkedin'
                                ? "bg-blue-600 hover:bg-blue-700"
                                : discoveryPlatform === 'twitter'
                                ? "bg-sky-600 hover:bg-sky-700"
                                : discoveryPlatform === 'instagram'
                                ? "bg-pink-600 hover:bg-pink-700"
                                : discoveryPlatform === 'substack'
                                ? "bg-amber-600 hover:bg-amber-700"
                                : "bg-orange-500 hover:bg-orange-600"
                            )}
                          >
                            <Plus className="w-3 h-3" />
                            Add to Topic
                          </button>
                        </div>
                      )}
                    </>
                  ) : (
                    <p className="text-sm text-muted-foreground text-center py-4">
                      {config.emptyMsg}
                    </p>
                  )}
                </div>
              );
            })()}

            <input
              type="text"
              placeholder="Twitter hashtags (comma-separated)"
              value={newTopic.twitter_hashtags}
              onChange={(e) => setNewTopic({ ...newTopic, twitter_hashtags: e.target.value })}
              className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
            />
              </>
            )}
            <div className="flex justify-end gap-2">
              <button
                onClick={handleCancelTopicForm}
                className="px-3 py-1.5 text-sm hover:bg-secondary rounded-lg transition-colors"
              >
                Cancel
              </button>
              <button
                onClick={editingTopicId ? handleUpdateTopic : handleCreateTopic}
                className="px-3 py-1.5 text-sm bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 transition-colors"
              >
                {editingTopicId ? 'Save' : 'Create'}
              </button>
            </div>
          </div>
        )}

        {/* Topics List */}
        <div className="flex flex-wrap gap-2">
          {/* All Topics Button */}
          <button
            onClick={() => setSelectedTopic(null)}
            className={cn(
              "flex items-center gap-2 px-3 py-1.5 rounded-lg text-sm font-medium transition-all",
              selectedTopic === null
                ? "bg-primary text-primary-foreground"
                : "bg-secondary hover:bg-secondary/80"
            )}
          >
            <span>All</span>
            <span className={cn(
              "px-1.5 py-0.5 rounded text-xs",
              selectedTopic === null
                ? "bg-white/20"
                : "bg-background"
            )}>
              {displayedTopics.reduce((sum, t) => sum + (t.signal_count || 0), 0)}
            </span>
          </button>

          {displayedTopics.map((topic) => (
            <div key={topic.id} className="relative group" data-topic-menu>
              <button
                onClick={() => setSelectedTopic(topic.id)}
                onContextMenu={(e) => {
                  e.preventDefault();
                  setTopicMenuOpen(topicMenuOpen === topic.id ? null : topic.id);
                }}
                className={cn(
                  "flex items-center gap-2 px-3 py-1.5 rounded-lg text-sm font-medium transition-all",
                  selectedTopic === topic.id
                    ? "bg-primary text-primary-foreground"
                    : "bg-secondary hover:bg-secondary/80",
                  !topic.is_active && "opacity-50"
                )}
              >
                <span>{topic.name}</span>
                <span className={cn(
                  "px-1.5 py-0.5 rounded text-xs",
                  selectedTopic === topic.id
                    ? "bg-white/20"
                    : "bg-background"
                )}>
                  {topic.signal_count || 0}
                </span>
                {/* Edit icon - visible on hover */}
                <Pencil
                  className={cn(
                    "w-3 h-3 opacity-0 group-hover:opacity-50 hover:!opacity-100 transition-opacity",
                    selectedTopic === topic.id && "text-primary-foreground"
                  )}
                  onClick={(e) => {
                    e.stopPropagation();
                    handleEditTopic(topic);
                  }}
                />
                {/* Dropdown trigger */}
                <ChevronDown
                  className="w-3 h-3 opacity-50 hover:opacity-100"
                  onClick={(e) => {
                    e.stopPropagation();
                    setTopicMenuOpen(topicMenuOpen === topic.id ? null : topic.id);
                  }}
                />
              </button>

              {/* Topic context menu */}
              {topicMenuOpen === topic.id && (
                <div className="absolute z-30 top-full left-0 mt-1 w-48 bg-card border border-border rounded-lg shadow-lg overflow-hidden">
                  <div className="px-3 py-2 border-b border-border">
                    <span className="text-xs text-muted-foreground">Move to project:</span>
                  </div>
                  {projects.map((project) => (
                    <button
                      key={project.id}
                      onClick={() => handleMoveTopicToProject(topic.id, project.id)}
                      disabled={project.id === topic.project_id}
                      className={cn(
                        "w-full flex items-center gap-2 px-3 py-2 text-sm hover:bg-secondary/50 transition-colors text-left",
                        project.id === topic.project_id && "opacity-50 cursor-not-allowed"
                      )}
                    >
                      <div
                        className="w-2.5 h-2.5 rounded-full"
                        style={{ backgroundColor: project.color || '#6366F1' }}
                      />
                      <span>{project.name}</span>
                      {project.id === topic.project_id && (
                        <Check className="w-3 h-3 ml-auto text-green-500" />
                      )}
                    </button>
                  ))}
                  <div className="border-t border-border">
                    <button
                      onClick={() => {
                        handleEditTopic(topic);
                        setTopicMenuOpen(null);
                      }}
                      className="w-full flex items-center gap-2 px-3 py-2 text-sm hover:bg-secondary/50 transition-colors"
                    >
                      <Pencil className="w-3.5 h-3.5" />
                      Edit Topic
                    </button>
                    <button
                      onClick={async () => {
                        try {
                          await topicsApi.delete(topic.id);
                          addToast('Topic deleted', 'success');
                          setTopicMenuOpen(null);
                          fetchTopics(selectedProject || undefined);
                          fetchProjects();
                        } catch (err: any) {
                          addToast(err.response?.data?.detail || 'Failed to delete topic', 'error');
                        }
                      }}
                      className="w-full flex items-center gap-2 px-3 py-2 text-sm text-red-500 hover:bg-red-50 dark:hover:bg-red-900/20 transition-colors"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                      Delete Topic
                    </button>
                  </div>
                </div>
              )}
            </div>
          ))}
          {displayedTopics.length === 0 && (
            <p className="text-sm text-muted-foreground">
              No topics yet. Create one to start capturing signals.
            </p>
          )}
        </div>
      </div>

      {/* Signals Section */}
      <div className="space-y-4">
        {/* Filters */}
        <div className="flex flex-col sm:flex-row gap-3">
          <div className="relative flex-1">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
            <input
              type="text"
              placeholder="Search signals..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="w-full pl-10 pr-4 py-2 bg-card border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
            />
          </div>
          <SignalFilters
            filters={signalFilters}
            onChange={setSignalFilters}
            isOpen={filtersOpen}
            onToggle={() => setFiltersOpen(!filtersOpen)}
          />
        </div>

        {/* Signals Grid */}
        {loadingSignals ? (
          <div className="flex items-center justify-center py-12">
            <RefreshCw className="w-6 h-6 animate-spin text-muted-foreground" />
          </div>
        ) : filteredSignals.length > 0 ? (
          <div className={cn("grid gap-4", compact ? "grid-cols-1" : "grid-cols-1 lg:grid-cols-2")}>
            {filteredSignals.map((signal) => {
              // Convert numeric sentiment to string for SignalCard
              const sentimentLabel = signal.sentiment !== undefined
                ? signal.sentiment > 0.3 ? 'positive'
                  : signal.sentiment < -0.3 ? 'negative'
                  : 'neutral'
                : undefined;

              return (
                <SignalCard
                  key={signal.id}
                  id={signal.id}
                  source={signal.source || 'manual'}
                  sourceId={signal.source_id}
                  sourceUrl={signal.source_url}
                  title={signal.title || 'Untitled Signal'}
                  content={signal.content || ''}
                  url={signal.source_url}
                  author={signal.author}
                  authorProfileUrl={signal.author_profile_url}
                  score={signal.score}
                  numComments={signal.num_comments}
                  commentsCount={signal.comments?.length}
                  painPoints={signal.pain_points}
                  buyingTriggers={signal.buying_triggers}
                  engagement={signal.engagement}
                  intentScore={computeDemandSignalConfidence(signal) ?? undefined}
                  sentiment={sentimentLabel}
                  capturedAt={resolveSignalTimestamp(signal) ?? signal.created_at ?? ''}
                  status={getSignalStatus(signal)}
                  leadId={signal.lead_id}
                  hasInsight={signal.has_insight}
                  onQualify={handleQualifySignal}
                  onUnqualify={handleUnqualifySignal}
                  onDismiss={handleDismissSignal}
                  onDelete={handleDeleteSignal}
                  onAutoConvert={handleAutoConvertSignal}
                  onAnalyze={() => fetchSignals(selectedTopic)}
                  compact={compact}
                  onClick={() => {
                    setSelectedSignal(signal);
                    onSelectSignal?.(signal);
                  }}
                />
              );
            })}
          </div>
        ) : (
          <div className="flex flex-col items-center justify-center py-12 text-center">
            <Database className="w-12 h-12 text-muted-foreground/30 mb-4" />
            <h3 className="font-semibold mb-1">No signals found</h3>
            <p className="text-sm text-muted-foreground">
              {selectedTopic ? 'Run the radar to capture new signals' : 'Select a topic to view signals'}
            </p>
          </div>
        )}
      </div>

      {/* Signal Detail Modal */}
      {selectedSignal && (
        <SignalDetailModal
          signal={{
            id: selectedSignal.id,
            source: selectedSignal.source || 'manual',
            source_id: selectedSignal.source_id,
            source_url: selectedSignal.source_url,
            title: selectedSignal.title || 'Untitled Signal',
            content: selectedSignal.content,
            author: selectedSignal.author,
            author_profile_url: selectedSignal.author_profile_url,
            comments: selectedSignal.comments,
            score: selectedSignal.score,
            num_comments: selectedSignal.num_comments,
            posted_ago: selectedSignal.posted_ago,
            pain_points: selectedSignal.pain_points,
            buying_triggers: selectedSignal.buying_triggers,
            sentiment: selectedSignal.sentiment !== undefined
              ? selectedSignal.sentiment > 0.3 ? 'positive'
                : selectedSignal.sentiment < -0.3 ? 'negative'
                : 'neutral'
              : undefined,
            urgency_score: computeDemandSignalConfidence(selectedSignal) ?? undefined,
            stage: selectedSignal.stage,
            lead_id: selectedSignal.lead_id,
	            captured_at: resolveSignalTimestamp(selectedSignal) ?? selectedSignal.created_at ?? '',
            created_at: selectedSignal.created_at,
          }}
          isOpen={!!selectedSignal}
          onClose={() => setSelectedSignal(null)}
          onQualify={handleQualifySignal}
          onUnqualify={handleUnqualifySignal}
          onDismiss={handleDismissSignal}
        />
      )}

    </div>
  );
}
