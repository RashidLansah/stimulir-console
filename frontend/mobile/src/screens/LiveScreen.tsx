import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Alert,
  ActivityIndicator,
  Modal,
  Pressable,
  RefreshControl,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  useWindowDimensions,
  View,
  type ViewStyle,
} from 'react-native';

import {
  createGrowthProject,
  createGrowthTopic,
  fetchAllTasks,
  fetchBookkeeperWorkerStatus,
  fetchIngestionWorkerStatus,
  fetchGrowthLeadsPage,
  fetchGrowthExperiments,
  fetchGrowthPlaybooks,
  fetchGrowthProjects,
  fetchGrowthSignalsPage,
  fetchGrowthTopics,
  fetchGrowthWorkerActivity,
  fetchResearchWorkerStatus,
  runGrowthRadar,
  type BookkeeperWorkerStatus,
  type GrowthWorkerActivity,
  type IngestionWorkerStatus,
  type ResearchWorkerStatus,
} from '../lib/api';
import type {
  GrowthExperiment,
  GrowthLead,
  GrowthPlaybook,
  GrowthProject,
  GrowthSignal,
  GrowthTopic,
  Task,
} from '../types/api';
import { useOpsDomain } from '../state/ops-domain';
import { useProfiles } from '../state/profile';
import { colors, radii, spacing, typography } from '../lib/theme';
import { fixturesEnabled, getFixtureLiveStatus, getFixtureTasks } from '../lib/parity-fixtures';
import { Icon } from '../components/mobile/Icon';
import { MobileSegmentedControl } from '../components/mobile/MobileSegmentedControl';
import { matchesOpsDomain } from '../lib/ops-domain';
import { useBusinessAiAccess } from '../hooks/useBusinessAiAccess';

type WorkerTab = 'ingestion' | 'research' | 'bookkeeper';
type GrowthTab = 'overview' | 'signal' | 'market_sim' | 'leads' | 'playbook';
type GrowthTabOption = {
  id: GrowthTab;
  label: string;
  workerKey?: string;
};
type PlaybookViewMode = 'active' | 'archived';
type GrowthTopicPlatform =
  | 'reddit'
  | 'linkedin'
  | 'web_search'
  | 'twitter'
  | 'hackernews'
  | 'instagram'
  | 'producthunt'
  | 'substack';

type StatTone = 'amber' | 'neutral' | 'green' | 'red' | 'blue' | 'purple';

type EngineeringSnapshot = {
  backlog: number;
  executing: number;
  blocked: number;
  completed: number;
  failed: number;
  currentTask: Task | null;
};

const EMPTY_RESEARCH_STATUS: ResearchWorkerStatus = {
  tasks_queued: 0,
  tasks_executing: 0,
  tasks_researched: 0,
  tasks_failed: 0,
  worker_running: false,
  worker_last_tick: null,
  worker_last_error: null,
  currently_executing: null,
  queued_tasks: [],
};

const EMPTY_BOOKKEEPER_STATUS: BookkeeperWorkerStatus = {
  orchestrator: 'choreo',
  tasks_pending: 0,
  tasks_executing: 0,
  tasks_booked: 0,
  tasks_failed: 0,
  worker_running: false,
  worker_last_heartbeat: null,
  worker_last_error: null,
  currently_executing: null,
  queued_tasks: [],
  recent_bookings: [],
};

const EMPTY_INGESTION_STATUS: IngestionWorkerStatus = {
  orchestrator: 'choreo',
  tasks_queued: 0,
  tasks_executing: 0,
  tasks_ingested: 0,
  tasks_failed: 0,
  worker_running: false,
  worker_last_heartbeat: null,
  worker_last_error: null,
  currently_executing: null,
};

const GROWTH_PLATFORM_OPTIONS: Array<{ value: GrowthTopicPlatform; label: string }> = [
  { value: 'reddit', label: 'Reddit' },
  { value: 'linkedin', label: 'LinkedIn' },
  { value: 'web_search', label: 'Web Search' },
  { value: 'twitter', label: 'Twitter/X' },
  { value: 'hackernews', label: 'Hacker News' },
  { value: 'instagram', label: 'Instagram' },
  { value: 'producthunt', label: 'Product Hunt' },
  { value: 'substack', label: 'Substack' },
];

function formatAgo(ts?: string | null) {
  if (!ts) return 'No heartbeat';
  const now = Date.now();
  const at = +new Date(ts);
  if (!Number.isFinite(at)) return 'No heartbeat';
  const min = Math.max(0, Math.floor((now - at) / 60_000));
  if (min < 1) return 'just now';
  if (min < 60) return `${min}m ago`;
  const hr = Math.floor(min / 60);
  if (hr < 72) return `${hr}h ago`;
  return `${Math.floor(hr / 24)}d ago`;
}

function formatCurrency(value: number, currency = 'GBP') {
  const symbol = currency.toUpperCase() === 'USD' ? '$' : currency.toUpperCase() === 'EUR' ? 'EUR ' : '£';
  return `${symbol}${value.toFixed(2)}`;
}

function formatDateShort(raw?: string | null) {
  if (!raw) return '—';
  const date = new Date(raw);
  if (Number.isNaN(date.getTime())) return '—';
  return date.toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
}

function formatTitleCase(value?: string | null) {
  const text = String(value || '').trim();
  if (!text) return 'Unknown';
  return text
    .replace(/[_-]/g, ' ')
    .split(' ')
    .filter(Boolean)
    .map((chunk) => chunk.charAt(0).toUpperCase() + chunk.slice(1))
    .join(' ');
}

function mapEngineeringSnapshot(tasks: Task[]): EngineeringSnapshot {
  let backlog = 0;
  let executing = 0;
  let blocked = 0;
  let completed = 0;
  let failed = 0;
  let currentTask: Task | null = null;

  for (const task of tasks) {
    const status = String(task.status || '').toLowerCase().trim();
    if (status === 'leased' || status === 'executing' || status === 'running') {
      executing += 1;
      if (!currentTask) currentTask = task;
      continue;
    }
    if (status === 'pending' || status === 'backlog') {
      backlog += 1;
      continue;
    }
    if (status === 'needs_context' || status === 'needs_human' || status === 'blocked') {
      blocked += 1;
      continue;
    }
    if (status === 'approved' || status === 'completed') {
      completed += 1;
      continue;
    }
    if (status === 'failed' || status === 'rejected') {
      failed += 1;
      continue;
    }
    backlog += 1;
  }

  return { backlog, executing, blocked, completed, failed, currentTask };
}

function hasLeadStage(lead: GrowthLead, stages: string[]) {
  const stage = String(lead.stage || '').toLowerCase().trim();
  return stages.includes(stage);
}

function filterGrowthRowsByProfile<T extends { business_profile_id?: string | null }>(
  rows: T[],
  selectedProfileId: string | null
): T[] {
  if (!selectedProfileId) return rows;
  const hasProfileData = rows.some((row) => typeof row.business_profile_id === 'string' && row.business_profile_id.length > 0);
  if (!hasProfileData) return rows;
  return rows.filter((row) => row.business_profile_id === selectedProfileId);
}

function toneStyle(tone: StatTone) {
  if (tone === 'amber') {
    return {
      bg: '#fff9dd',
      border: '#facc15',
      value: '#a16207',
      label: '#b45309',
    };
  }
  if (tone === 'green') {
    return {
      bg: '#ebfbf2',
      border: '#86efac',
      value: '#047857',
      label: '#0f766e',
    };
  }
  if (tone === 'red') {
    return {
      bg: '#fef2f2',
      border: '#fca5a5',
      value: '#b91c1c',
      label: '#b91c1c',
    };
  }
  if (tone === 'blue') {
    return {
      bg: '#eef2ff',
      border: '#a5b4fc',
      value: '#4338ca',
      label: '#4f46e5',
    };
  }
  if (tone === 'purple') {
    return {
      bg: '#f5f3ff',
      border: '#c4b5fd',
      value: '#6d28d9',
      label: '#7c3aed',
    };
  }
  return {
    bg: '#f7f7f7',
    border: '#b8b8b8',
    value: '#0f172a',
    label: '#475569',
  };
}

function StatCard({
  label,
  value,
  tone,
  compact = false,
  style,
}: {
  label: string;
  value: number;
  tone: StatTone;
  compact?: boolean;
  style?: ViewStyle;
}) {
  const toneDef = toneStyle(tone);
  return (
    <View
      style={[
        styles.statCard,
        compact && styles.statCardCompact,
        style,
        { backgroundColor: toneDef.bg, borderColor: toneDef.border },
      ]}
    >
      <Text style={[styles.statValue, compact && styles.statValueCompact, { color: toneDef.value }]}>{value}</Text>
      <Text numberOfLines={1} adjustsFontSizeToFit style={[styles.statLabel, compact && styles.statLabelCompact, { color: toneDef.label }]}>
        {label.toUpperCase()}
      </Text>
    </View>
  );
}

function MiniMetric({
  label,
  value,
  trend,
  icon,
}: {
  label: string;
  value: string;
  trend?: string;
  icon?: React.ReactNode;
}) {
  return (
    <View style={styles.miniMetricCard}>
      <View style={styles.miniMetricTop}>
        <Text style={styles.miniMetricLabel}>{label}</Text>
        {icon ? <View style={styles.miniMetricIcon}>{icon}</View> : null}
      </View>
      <Text style={styles.miniMetricValue}>{value}</Text>
      {trend ? <Text style={styles.miniMetricTrend}>{trend}</Text> : null}
    </View>
  );
}

export function LiveScreen() {
  const { opsDomain, setOpsDomain } = useOpsDomain();
  const { selectedProfileId } = useProfiles();
  const { width } = useWindowDimensions();
  const isCompact = width <= 393;
  const {
    defaultWorkspace,
    isWorkspaceAccessible,
    isWorkerAccessible,
    getWorker,
  } = useBusinessAiAccess(selectedProfileId);

  const [workerTab, setWorkerTab] = useState<WorkerTab>('ingestion');
  const [growthTab, setGrowthTab] = useState<GrowthTab>('overview');
  const [playbookViewMode, setPlaybookViewMode] = useState<PlaybookViewMode>('active');

  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [research, setResearch] = useState<ResearchWorkerStatus | null>(null);
  const [bookkeeper, setBookkeeper] = useState<BookkeeperWorkerStatus | null>(null);
  const [ingestion, setIngestion] = useState<IngestionWorkerStatus | null>(null);
  const [growth, setGrowth] = useState<GrowthWorkerActivity | null>(null);
  const [engineeringTasks, setEngineeringTasks] = useState<Task[]>([]);
  const [growthSignals, setGrowthSignals] = useState<GrowthSignal[]>([]);
  const [growthLeads, setGrowthLeads] = useState<GrowthLead[]>([]);
  const [growthExperiments, setGrowthExperiments] = useState<GrowthExperiment[]>([]);
  const [growthPlaybooks, setGrowthPlaybooks] = useState<GrowthPlaybook[]>([]);
  const [growthProjects, setGrowthProjects] = useState<GrowthProject[]>([]);
  const [growthTopics, setGrowthTopics] = useState<GrowthTopic[]>([]);
  const [selectedGrowthProjectId, setSelectedGrowthProjectId] = useState<string | null>(null);
  const [topicSearchQuery, setTopicSearchQuery] = useState('');
  const [topicModalOpen, setTopicModalOpen] = useState(false);
  const [projectModalOpen, setProjectModalOpen] = useState(false);
  const [creatingTopic, setCreatingTopic] = useState(false);
  const [creatingProject, setCreatingProject] = useState(false);
  const [runningRadar, setRunningRadar] = useState(false);
  const [newProjectName, setNewProjectName] = useState('');
  const [newProjectDescription, setNewProjectDescription] = useState('');
  const [newTopicName, setNewTopicName] = useState('');
  const [newTopicPlatform, setNewTopicPlatform] = useState<GrowthTopicPlatform>('reddit');
  const [newTopicKeywords, setNewTopicKeywords] = useState('');

  const growthWorkerEnabled = isWorkerAccessible('growth_worker');
  const growthTabs = useMemo<GrowthTabOption[]>(
    () =>
      ([
        { id: 'overview', label: 'Overview' },
        { id: 'signal', label: 'Signal', workerKey: 'growth_radar' },
        { id: 'market_sim', label: 'Market Sim', workerKey: 'market_simulation' },
        { id: 'leads', label: 'Leads' },
        { id: 'playbook', label: 'Playbook' },
      ] as GrowthTabOption[]).filter((tab) => {
        if (!growthWorkerEnabled) return false;
        if (!tab.workerKey) return true;
        return isWorkerAccessible(tab.workerKey);
      }),
    [growthWorkerEnabled, isWorkerAccessible]
  );

  useEffect(() => {
    if (isWorkspaceAccessible(opsDomain)) return;
    void setOpsDomain(defaultWorkspace);
  }, [defaultWorkspace, isWorkspaceAccessible, opsDomain, setOpsDomain]);

  useEffect(() => {
    if (opsDomain !== 'growth') return;
    if (growthTabs.length === 0) {
      setGrowthTab('overview');
      return;
    }
    if (!growthTabs.some((tab) => tab.id === growthTab)) {
      setGrowthTab(growthTabs[0].id);
    }
  }, [growthTab, growthTabs, opsDomain]);

  const load = useCallback(async () => {
    setError(null);

    if (fixturesEnabled) {
      const fixture = getFixtureLiveStatus(opsDomain);
      setResearch(fixture.research);
      setBookkeeper(fixture.bookkeeper);
      setIngestion(
        fixture.research
          ? {
              orchestrator: fixture.bookkeeper?.orchestrator || 'choreo',
              tasks_queued: fixture.research.tasks_queued ?? 0,
              tasks_executing: fixture.research.tasks_executing ?? 0,
              tasks_ingested: fixture.research.tasks_researched ?? 0,
              tasks_failed: fixture.research.tasks_failed ?? 0,
              worker_running: fixture.research.worker_running ?? false,
              worker_last_heartbeat: fixture.research.worker_last_tick ?? null,
              worker_last_error: fixture.research.worker_last_error ?? null,
              currently_executing: fixture.research.currently_executing
                ? {
                    id: fixture.research.currently_executing.id,
                    task_id: fixture.research.currently_executing.id,
                  }
                : null,
            }
          : null
      );
      setGrowth(fixture.growth);

      if (opsDomain === 'engineering') {
        setEngineeringTasks(getFixtureTasks('engineering'));
      } else {
        setEngineeringTasks([]);
      }

      if (opsDomain === 'growth') {
        const growthTasks = getFixtureTasks('growth');
        setGrowthSignals(
          growthTasks.map((task, idx) => ({
            id: `fixture-signal-${idx + 1}`,
            title: task.summary,
            content: task.summary,
            source: 'reddit',
            stage: 'signal',
            confidence_score: task.confidence_score || 0,
            created_at: task.created_at || new Date().toISOString(),
          }))
        );
        setGrowthLeads([
          {
            id: 'fixture-lead-1',
            name: 'Neil Woodfield',
            company_name: 'No company',
            stage: 'qualified',
            deal_value: 3200,
          },
          {
            id: 'fixture-lead-2',
            name: 'Tosin Dairo',
            company_name: 'Stimulir',
            stage: 'contacted',
            deal_value: 6400,
          },
        ]);
        setGrowthExperiments([
          {
            id: 'fixture-exp-1',
            name: 'Experiment 1',
            hypothesis: 'Pain-point messaging will generate 2x more responses',
            status: 'failed',
            progress: 1,
            created_at: new Date().toISOString(),
            config: { num_personas: 50, rounds: 5, regions: ['us'], platforms: ['reddit'] },
            results: { total: 0, positive: 0, negative: 0, confidence: 0 },
          },
        ]);
        setGrowthPlaybooks([
          {
            id: 'fixture-playbook-1',
            name: 'Mid-Market B2B Finance Leader',
            description: 'AI-generated playbook for Mid-Market B2B Finance Leader using Kimi K2',
            status: 'active',
            discovery_questions: [],
            value_props: [],
            proof_points: [],
          },
          {
            id: 'fixture-playbook-2',
            name: 'Cold Outbound',
            description: 'Multi-touch sequence for cold prospects',
            status: 'archived',
            discovery_questions: [],
            value_props: [],
            proof_points: [],
          },
        ]);
        setGrowthProjects([
          {
            id: 'fixture-project',
            name: 'Project',
            is_default: true,
            topic_count: 2,
            signal_count: growthTasks.length,
          },
        ]);
        setGrowthTopics([
          { id: 'fixture-topic-1', name: 'L-Accounting', platform: 'reddit', signal_count: 8 },
          { id: 'fixture-topic-2', name: 'R-Accounting', platform: 'linkedin', signal_count: 4 },
        ]);
        setSelectedGrowthProjectId('fixture-project');
      } else {
        setGrowthSignals([]);
        setGrowthLeads([]);
        setGrowthExperiments([]);
        setGrowthPlaybooks([]);
        setGrowthProjects([]);
        setGrowthTopics([]);
        setSelectedGrowthProjectId(null);
      }
      return;
    }

    if (opsDomain === 'growth') {
      if (!selectedProfileId) {
        setResearch(null);
        setBookkeeper(null);
        setIngestion(null);
        setGrowth(null);
        setEngineeringTasks([]);
        setGrowthSignals([]);
        setGrowthLeads([]);
        setGrowthExperiments([]);
        setGrowthPlaybooks([]);
        setGrowthProjects([]);
        setGrowthTopics([]);
        setSelectedGrowthProjectId(null);
        setError('Select a business profile to view live status.');
        return;
      }

      const [activity, signals, leads, projects, experiments, activePlaybooksRows, archivedPlaybookRows] = await Promise.all([
        fetchGrowthWorkerActivity({ businessProfileId: selectedProfileId }),
        fetchGrowthSignalsPage({ stage: 'signal', limit: 30, offset: 0, businessProfileId: selectedProfileId }),
        fetchGrowthLeadsPage({ limit: 30, offset: 0, businessProfileId: selectedProfileId }),
        fetchGrowthProjects({ activeOnly: true, businessProfileId: selectedProfileId }),
        fetchGrowthExperiments({ businessProfileId: selectedProfileId }).catch(() => []),
        fetchGrowthPlaybooks({ status: 'active', businessProfileId: selectedProfileId }).catch(() => []),
        fetchGrowthPlaybooks({ status: 'archived', businessProfileId: selectedProfileId }).catch(() => []),
      ]);
      const scopedSignals = filterGrowthRowsByProfile(signals || [], selectedProfileId);
      const scopedLeads = filterGrowthRowsByProfile(leads || [], selectedProfileId);
      setGrowth(activity);
      setGrowthSignals(scopedSignals);
      setGrowthLeads(scopedLeads);
      setGrowthExperiments(experiments || []);
      setGrowthPlaybooks([...(activePlaybooksRows || []), ...(archivedPlaybookRows || [])]);
      const nextProjects = projects || [];
      setGrowthProjects(nextProjects);
      const defaultProjectId =
        nextProjects.find((project) => project.is_default)?.id || nextProjects[0]?.id || null;
      setSelectedGrowthProjectId((current) => current || defaultProjectId);
      const topics = await fetchGrowthTopics({
        activeOnly: true,
        projectId: defaultProjectId || undefined,
        businessProfileId: selectedProfileId,
      });
      setGrowthTopics(topics || []);
      setResearch(null);
      setBookkeeper(null);
      setIngestion(null);
      setEngineeringTasks([]);
      return;
    }

    if (opsDomain === 'engineering') {
      if (!selectedProfileId) {
        setResearch(null);
        setBookkeeper(null);
        setGrowth(null);
        setEngineeringTasks([]);
        setGrowthSignals([]);
        setGrowthLeads([]);
        setGrowthExperiments([]);
        setGrowthPlaybooks([]);
        setGrowthProjects([]);
        setGrowthTopics([]);
        setSelectedGrowthProjectId(null);
        setError('Select a business profile to view live status.');
        return;
      }

      const rows = await fetchAllTasks({ businessProfileId: selectedProfileId, pageSize: 200 });
      setEngineeringTasks(rows.filter((task) => matchesOpsDomain(task, 'engineering')));
      setResearch(null);
      setBookkeeper(null);
      setIngestion(null);
      setGrowth(null);
      setGrowthSignals([]);
      setGrowthLeads([]);
      setGrowthExperiments([]);
      setGrowthPlaybooks([]);
      setGrowthProjects([]);
      setGrowthTopics([]);
      setSelectedGrowthProjectId(null);
      return;
    }

    if (!selectedProfileId) {
      setResearch(null);
      setBookkeeper(null);
      setIngestion(null);
      setGrowth(null);
      setEngineeringTasks([]);
      setGrowthSignals([]);
      setGrowthLeads([]);
      setGrowthExperiments([]);
      setGrowthPlaybooks([]);
      setGrowthProjects([]);
      setGrowthTopics([]);
      setSelectedGrowthProjectId(null);
      setError('Select a business profile to view live status.');
      return;
    }

    const [ingestionResult, researchResult, bookkeeperResult] = await Promise.allSettled([
      fetchIngestionWorkerStatus(selectedProfileId),
      fetchResearchWorkerStatus(selectedProfileId),
      fetchBookkeeperWorkerStatus(selectedProfileId),
    ]);

    const nextIngestionRaw = ingestionResult.status === 'fulfilled' ? ingestionResult.value : EMPTY_INGESTION_STATUS;
    const nextResearch = researchResult.status === 'fulfilled' ? researchResult.value : EMPTY_RESEARCH_STATUS;
    const nextBookkeeper = bookkeeperResult.status === 'fulfilled' ? bookkeeperResult.value : EMPTY_BOOKKEEPER_STATUS;

    // Ingestion uses the shared Choreo worker lane. If ingestion status is unavailable
    // or missing heartbeat fields, inherit shared worker liveness from the other finance lanes.
    const sharedWorkerRunning = Boolean(nextResearch.worker_running || nextBookkeeper.worker_running);
    const sharedHeartbeat = nextBookkeeper.worker_last_heartbeat || nextResearch.worker_last_tick || null;
    const nextIngestion: IngestionWorkerStatus = {
      ...nextIngestionRaw,
      worker_running: Boolean(nextIngestionRaw.worker_running || sharedWorkerRunning),
      worker_last_heartbeat: nextIngestionRaw.worker_last_heartbeat || sharedHeartbeat,
    };

    setIngestion(nextIngestion);
    setResearch(nextResearch);
    setBookkeeper(nextBookkeeper);
    if (ingestionResult.status === 'rejected' && researchResult.status === 'rejected' && bookkeeperResult.status === 'rejected') {
      const reason = ingestionResult.reason || researchResult.reason || bookkeeperResult.reason;
      const message =
        typeof reason?.message === 'string'
          ? reason.message
          : typeof reason === 'string'
            ? reason
            : 'Worker status endpoints unavailable';
      setError(message.includes('"detail":"Not Found"') ? 'Worker status endpoint unavailable on current backend build' : message);
    } else {
      setError(null);
    }
    setGrowth(null);
    setGrowthSignals([]);
    setGrowthLeads([]);
    setGrowthExperiments([]);
    setGrowthPlaybooks([]);
    setEngineeringTasks([]);
    setGrowthProjects([]);
    setGrowthTopics([]);
    setSelectedGrowthProjectId(null);
  }, [opsDomain, selectedProfileId]);

  useEffect(() => {
    let mounted = true;
    (async () => {
      setLoading(true);
      try {
        await load();
      } catch (err: any) {
        if (!mounted) return;
        setError(err?.message || 'Failed to load live status');
      } finally {
        if (mounted) setLoading(false);
      }
    })();
    return () => {
      mounted = false;
    };
  }, [load]);

  const onRefresh = useCallback(async () => {
    setRefreshing(true);
    try {
      await load();
    } catch (err: any) {
      setError(err?.message || 'Failed to refresh live status');
    } finally {
      setRefreshing(false);
    }
  }, [load]);

  useEffect(() => {
    if (opsDomain !== 'growth' || !selectedGrowthProjectId || !selectedProfileId || fixturesEnabled) return;
    let cancelled = false;
    void fetchGrowthTopics({
      activeOnly: true,
      projectId: selectedGrowthProjectId,
      businessProfileId: selectedProfileId,
    })
      .then((rows) => {
        if (!cancelled) setGrowthTopics(rows || []);
      })
      .catch((err: any) => {
        if (cancelled) return;
        const message = typeof err?.message === 'string' ? err.message : 'Failed to load growth topics';
        setError(message);
      });
    return () => {
      cancelled = true;
    };
  }, [opsDomain, selectedGrowthProjectId, selectedProfileId]);

  const selectedGrowthProject = useMemo(
    () => growthProjects.find((project) => project.id === selectedGrowthProjectId) || null,
    [growthProjects, selectedGrowthProjectId]
  );

  const filteredGrowthTopics = useMemo(() => {
    const needle = topicSearchQuery.trim().toLowerCase();
    if (!needle) return growthTopics;
    return growthTopics.filter((topic) => {
      const source = `${topic.name || ''} ${topic.platform || ''} ${(topic.keywords || []).join(' ')}`.toLowerCase();
      return source.includes(needle);
    });
  }, [growthTopics, topicSearchQuery]);

  const runRadarNow = useCallback(async () => {
    if (!selectedProfileId) {
      Alert.alert('Select a business profile', 'Choose a business profile before running Growth Radar.');
      return;
    }
    setRunningRadar(true);
    try {
      await runGrowthRadar({
        topic_ids: growthTopics.map((topic) => topic.id),
        business_profile_id: selectedProfileId,
      });
      await onRefresh();
    } catch (err: any) {
      const message = typeof err?.message === 'string' ? err.message : 'Unable to run radar';
      Alert.alert('Run Radar failed', message);
    } finally {
      setRunningRadar(false);
    }
  }, [growthTopics, onRefresh, selectedProfileId]);

  const createProject = useCallback(async () => {
    const name = newProjectName.trim();
    if (!name) return;
    setCreatingProject(true);
    try {
      const project = await createGrowthProject({
        name,
        description: newProjectDescription.trim() || undefined,
      });
      const projects = await fetchGrowthProjects({
        activeOnly: true,
        businessProfileId: selectedProfileId || undefined,
      });
      setGrowthProjects(projects || []);
      setSelectedGrowthProjectId(project.id);
      setProjectModalOpen(false);
      setNewProjectName('');
      setNewProjectDescription('');
    } catch (err: any) {
      const message = typeof err?.message === 'string' ? err.message : 'Unable to create project';
      Alert.alert('Create Project failed', message);
    } finally {
      setCreatingProject(false);
    }
  }, [newProjectDescription, newProjectName, selectedProfileId]);

  const createTopic = useCallback(async () => {
    const name = newTopicName.trim();
    if (!name) return;
    setCreatingTopic(true);
    try {
      await createGrowthTopic({
        project_id: selectedGrowthProjectId || undefined,
        name,
        platform: newTopicPlatform,
        keywords: newTopicKeywords
          .split(',')
          .map((keyword) => keyword.trim())
          .filter(Boolean),
      });
      const topics = await fetchGrowthTopics({
        activeOnly: true,
        projectId: selectedGrowthProjectId || undefined,
        businessProfileId: selectedProfileId || undefined,
      });
      setGrowthTopics(topics || []);
      setTopicModalOpen(false);
      setNewTopicName('');
      setNewTopicKeywords('');
      setNewTopicPlatform('reddit');
    } catch (err: any) {
      const message = typeof err?.message === 'string' ? err.message : 'Unable to create topic';
      Alert.alert('Create Topic failed', message);
    } finally {
      setCreatingTopic(false);
    }
  }, [newTopicKeywords, newTopicName, newTopicPlatform, selectedGrowthProjectId, selectedProfileId]);

  const engineeringSnapshot = useMemo(() => mapEngineeringSnapshot(engineeringTasks), [engineeringTasks]);

  const isRunning = useMemo(() => {
    if (opsDomain === 'growth') return Boolean(growth?.has_activity);
    if (opsDomain === 'engineering') return engineeringSnapshot.executing > 0;
    if (workerTab === 'ingestion') {
      return Boolean(
        ingestion?.worker_running ||
        (ingestion?.tasks_executing || 0) > 0 ||
        (ingestion?.currently_executing)
      );
    }
    if (workerTab === 'bookkeeper') return Boolean(bookkeeper?.worker_running);
    return Boolean(research?.worker_running);
  }, [bookkeeper?.worker_running, engineeringSnapshot.executing, growth?.has_activity, ingestion, opsDomain, research?.worker_running, workerTab]);

  const financeWorkerName = 'Finance Worker';
  const headerName =
    opsDomain === 'engineering' ? 'Developer Worker' : opsDomain === 'growth' ? 'Growth Worker' : financeWorkerName;
  const showRunBadge = opsDomain !== 'finance';
  const showRefreshButton = opsDomain !== 'engineering';
  const runBadge = `Worker ${isRunning ? 'Running' : 'Idle'}`;
  const financeHeaderDotColor = useMemo(() => {
    if (opsDomain !== 'finance') return '#94a3b8';
    if (workerTab === 'ingestion') {
      if (ingestion?.tasks_executing) return '#22c55e';
      if (ingestion?.tasks_queued) return '#eab308';
      return '#94a3b8';
    }
    if (workerTab === 'bookkeeper') {
      return bookkeeper?.worker_running ? '#22c55e' : '#94a3b8';
    }
    if (research?.currently_executing) return '#22c55e';
    if ((research?.tasks_queued || 0) > 0) return '#eab308';
    return '#94a3b8';
  }, [bookkeeper?.worker_running, ingestion?.tasks_executing, ingestion?.tasks_queued, opsDomain, research?.currently_executing, research?.tasks_queued, workerTab]);

  const ingestionStats = useMemo(() => {
    if (!ingestion) return null;
    return {
      queued: ingestion.tasks_queued ?? 0,
      executing: ingestion.tasks_executing ?? 0,
      ingested: ingestion.tasks_ingested ?? 0,
      failed: ingestion.tasks_failed ?? 0,
    };
  }, [ingestion]);

  const researchStats = useMemo(() => {
    if (!research) return null;
    return {
      queued: research.tasks_queued ?? 0,
      executing: research.tasks_executing ?? 0,
      researched: research.tasks_researched ?? 0,
      failed: research.tasks_failed ?? 0,
    };
  }, [research]);

  const bookkeeperStats = useMemo(() => {
    if (!bookkeeper) return null;
    return {
      pending: bookkeeper.tasks_pending ?? 0,
      executing: bookkeeper.tasks_executing ?? 0,
      booked: bookkeeper.tasks_booked ?? 0,
      failed: bookkeeper.tasks_failed ?? 0,
    };
  }, [bookkeeper]);

  const leadsValue = useMemo(
    () => growthLeads.reduce((sum, lead) => sum + Number(lead.deal_value || 0), 0),
    [growthLeads]
  );
  const convertedLeads = useMemo(
    () => growthLeads.filter((lead) => hasLeadStage(lead, ['converted', 'closed_won'])).length,
    [growthLeads]
  );
  const conversionRate = growthLeads.length > 0 ? Math.round((convertedLeads / growthLeads.length) * 100) : 0;
  const qualifiedLeads = useMemo(
    () => growthLeads.filter((lead) => hasLeadStage(lead, ['qualified'])).length,
    [growthLeads]
  );
  const contactedLeads = useMemo(
    () => growthLeads.filter((lead) => hasLeadStage(lead, ['contacted'])).length,
    [growthLeads]
  );
  const demoLeads = useMemo(
    () => growthLeads.filter((lead) => hasLeadStage(lead, ['demo', 'proposal', 'negotiation'])).length,
    [growthLeads]
  );
  const growthQueueByStatus = growth?.queue?.by_status || {};
  const growthPendingByType = growth?.queue?.pending_by_type || {};
  const growthPendingTotal = Number(growth?.queue?.total_pending || growth?.tasks_pending || 0);
  const growthRunningTotal = Number(growth?.queue?.total_running || growth?.tasks_running || 0);
  const growthActiveExperiments = Number(growthPendingByType.experiment || growth?.queued_tasks?.experiment || 0);
  const activeSignals = useMemo(
    () => growthSignals.filter((signal) => !signal.dismissed).length,
    [growthSignals]
  );
  const activePlaybooks = useMemo(
    () => growthPlaybooks.filter((playbook) => String(playbook.status || 'active').toLowerCase() === 'active'),
    [growthPlaybooks]
  );
  const archivedPlaybooks = useMemo(
    () => growthPlaybooks.filter((playbook) => String(playbook.status || '').toLowerCase() === 'archived'),
    [growthPlaybooks]
  );
  const visiblePlaybooks = useMemo(
    () => (playbookViewMode === 'archived' ? archivedPlaybooks : activePlaybooks),
    [activePlaybooks, archivedPlaybooks, playbookViewMode]
  );

  return (
    <SafeAreaView style={styles.safe}>
      <View style={[styles.header, isCompact && styles.headerCompact]}>
        <View style={styles.headerLeft}>
          <View
            style={[
              styles.headerDot,
              {
                backgroundColor:
                  opsDomain === 'engineering' || opsDomain === 'growth'
                    ? '#6366f1'
                    : financeHeaderDotColor,
              },
            ]}
          />
          <Text style={[styles.headerTitle, isCompact && styles.headerTitleCompact]}>{headerName}</Text>
        </View>

        <View style={styles.headerRight}>
          {showRunBadge ? (
            <View style={[styles.workerBadge, isCompact && styles.workerBadgeCompact]}>
              <Text style={styles.workerBadgeText}>{runBadge}</Text>
            </View>
          ) : null}
          {showRefreshButton ? (
            <TouchableOpacity style={[styles.refreshButton, isCompact && styles.refreshButtonCompact]} onPress={onRefresh}>
              <Icon name="refresh-cw" size={16} color={colors.mutedForeground} />
            </TouchableOpacity>
          ) : null}
        </View>
      </View>

      {opsDomain === 'finance' ? (
        <>
          <View style={[styles.financeTabsWrap, isCompact && styles.financeTabsWrapCompact]}>
            <MobileSegmentedControl<WorkerTab>
              value={workerTab}
              onChange={setWorkerTab}
              items={[
                { value: 'ingestion', label: 'Ingestion' },
                { value: 'research', label: 'Research' },
                { value: 'bookkeeper', label: 'Bookkeeper' },
              ]}
              style={{ width: '100%' }}
            />
          </View>

          {loading ? (
            <View style={styles.center}>
              <ActivityIndicator size="large" color={colors.primary} />
            </View>
          ) : (
            <>
              {/* Stat cards pinned outside the scroll — won't drag on pull-to-refresh */}
              <View style={[styles.financeStatsSection, isCompact && styles.financeStatsSectionCompact]}>
                {error ? <Text style={styles.errorText}>{error}</Text> : null}
                <View style={[styles.financeStatGrid, isCompact && styles.financeStatGridCompact]}>
                  {workerTab === 'ingestion' && ingestionStats ? (
                    <>
                      <StatCard label="Queued" value={ingestionStats.queued} tone="amber" compact={isCompact} style={styles.financeStatCard} />
                      <StatCard label="Executing" value={ingestionStats.executing} tone="neutral" compact={isCompact} style={styles.financeStatCard} />
                      <StatCard label="Ingested" value={ingestionStats.ingested} tone="green" compact={isCompact} style={styles.financeStatCard} />
                      <StatCard label="Failed" value={ingestionStats.failed} tone="red" compact={isCompact} style={styles.financeStatCard} />
                    </>
                  ) : workerTab === 'research' && researchStats ? (
                    <>
                      <StatCard label="Queued" value={researchStats.queued} tone="amber" compact={isCompact} style={styles.financeStatCard} />
                      <StatCard label="Executing" value={researchStats.executing} tone="neutral" compact={isCompact} style={styles.financeStatCard} />
                      <StatCard label="Researched" value={researchStats.researched} tone="green" compact={isCompact} style={styles.financeStatCard} />
                      <StatCard label="Failed" value={researchStats.failed} tone="red" compact={isCompact} style={styles.financeStatCard} />
                    </>
                  ) : workerTab === 'bookkeeper' && bookkeeperStats ? (
                    <>
                      <StatCard label="Pending" value={bookkeeperStats.pending} tone="amber" compact={isCompact} style={styles.financeStatCard} />
                      <StatCard label="Executing" value={bookkeeperStats.executing} tone="neutral" compact={isCompact} style={styles.financeStatCard} />
                      <StatCard label="Booked" value={bookkeeperStats.booked} tone="green" compact={isCompact} style={styles.financeStatCard} />
                      <StatCard label="Failed" value={bookkeeperStats.failed} tone="red" compact={isCompact} style={styles.financeStatCard} />
                    </>
                  ) : null}
                </View>
              </View>

              <ScrollView
                style={styles.scrollFlex}
                contentContainerStyle={[styles.scroll, isCompact && styles.scrollCompact]}
                refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={colors.primary} />}
              >
              <Text style={styles.sectionLabel}>DIAGNOSTICS</Text>
              <View style={styles.financeFlatPanel}>
                <View style={styles.diagRow}>
                  <Icon name="refresh-cw" size={14} color={isRunning ? '#16a34a' : colors.mutedForeground} />
                    <View style={styles.diagBody}>
                      <Text style={styles.diagTitle}>CHOREO WORKER</Text>
                      <Text style={styles.diagMeta}>
                      {workerTab === 'bookkeeper' || workerTab === 'ingestion' ? 'Last heartbeat' : 'Last tick'}{' '}
                      {formatAgo(
                        workerTab === 'bookkeeper'
                          ? bookkeeper?.worker_last_heartbeat
                          : workerTab === 'ingestion'
                            ? ingestion?.worker_last_heartbeat
                            : research?.worker_last_tick
                      )}
                      </Text>
                    </View>
                  <Text style={[styles.diagStatus, isRunning ? styles.diagStatusRun : styles.diagStatusIdle]}>
                    {isRunning ? 'Running' : 'Idle'}
                  </Text>
                </View>

                <View style={styles.diagDivider} />

                {workerTab === 'research' ? (
                  <View style={styles.diagRow}>
                    <Icon name="play" size={14} color={colors.mutedForeground} />
                    <View style={styles.diagBody}>
                      <Text style={styles.diagTitle}>EXECUTION</Text>
                      <Text style={styles.diagMeta}>
                        {research?.currently_executing?.summary || 'No active lease'}
                      </Text>
                    </View>
                    <View style={styles.diagRightCluster}>
                      <Icon name="eye" size={14} color={colors.mutedForeground} />
                      <Text style={styles.diagStatusIdle}>
                        {research?.currently_executing ? 'Executing' : 'Idle'}
                      </Text>
                    </View>
                  </View>
                ) : workerTab === 'bookkeeper' ? (
                  <View style={styles.diagRow}>
                    <Icon name="check" size={14} color="#16a34a" />
                    <View style={styles.diagBody}>
                      <Text style={styles.diagTitle}>RECENT BOOKINGS</Text>
                      <Text style={styles.diagMeta}>
                        {(bookkeeper?.recent_bookings || []).length > 0
                          ? `Task ${String(bookkeeper?.recent_bookings?.[0]?.id || '').slice(0, 8)}...`
                          : 'No recent bookings'}
                      </Text>
                    </View>
                    <Text style={styles.diagAgeText}>
                      {bookkeeper?.recent_bookings?.[0]?.completed_at
                        ? formatAgo(bookkeeper.recent_bookings[0].completed_at)
                        : ''}
                    </Text>
                  </View>
                ) : (
                  <View style={styles.diagRow}>
                    <Icon name="play" size={14} color={colors.mutedForeground} />
                    <View style={styles.diagBody}>
                      <Text style={styles.diagTitle}>INGESTION EXECUTION</Text>
                      <Text style={styles.diagMeta}>
                        {ingestion?.currently_executing?.task_id
                          ? `Task ${String(ingestion.currently_executing.task_id).slice(0, 8)}...`
                          : 'No active ingestion run'}
                      </Text>
                    </View>
                    <View style={styles.diagRightCluster}>
                      <Icon name="eye" size={14} color={colors.mutedForeground} />
                      <Text style={styles.diagStatusIdle}>
                        {ingestion?.currently_executing ? 'Executing' : 'Idle'}
                      </Text>
                    </View>
                  </View>
                )}

                {(workerTab === 'research'
                  ? research?.worker_last_error
                  : workerTab === 'bookkeeper'
                    ? bookkeeper?.worker_last_error
                    : ingestion?.worker_last_error) ? (
                  <>
                    <View style={styles.diagDivider} />
                    <Text style={styles.diagErrorText}>
                      Last error: {workerTab === 'research'
                        ? research?.worker_last_error
                        : workerTab === 'bookkeeper'
                          ? bookkeeper?.worker_last_error
                          : ingestion?.worker_last_error}
                    </Text>
                  </>
                ) : null}
              </View>

              {workerTab === 'research' ? (
                (research?.queued_tasks || []).length > 0 ? (
                  <View style={styles.financeFlatPanel}>
                    <Text style={styles.queueHeading}>RESEARCH QUEUE</Text>
                    {(research?.queued_tasks || []).slice(0, 5).map((task, index) => (
                      <View key={`${task.id}-${index}`} style={[styles.queueRow, index > 0 && styles.queueRowBorder]}>
                        <Text style={styles.queueIndex}>{index + 1}</Text>
                        <Text style={styles.queueText} numberOfLines={1}>
                          {task.summary}
                        </Text>
                      </View>
                    ))}
                  </View>
                ) : (
                  <View style={styles.financeQueueEmpty}>
                    <View style={styles.emptyIconWrap}>
                      <Icon name="search" size={24} color={colors.mutedForeground} />
                    </View>
                    <Text style={styles.emptyTitle}>No tasks in research queue</Text>
                    <Text style={styles.emptyBody}>Low confidence tasks will appear here</Text>
                  </View>
                )
              ) : workerTab === 'ingestion' ? (
                (ingestion?.tasks_queued || 0) > 0 || (ingestion?.tasks_executing || 0) > 0 ? (
                  <View style={styles.financeFlatPanel}>
                    <Text style={styles.queueHeading}>INGESTION LANE</Text>
                    <View style={styles.diagRow}>
                      <Icon name="refresh-cw" size={14} color={colors.mutedForeground} />
                      <View style={styles.diagBody}>
                        <Text style={styles.diagMeta}>
                          {(ingestion?.tasks_queued || 0) > 0
                            ? `${ingestion?.tasks_queued || 0} queued for ingestion`
                            : 'No queued ingestion runs'}
                        </Text>
                        <Text style={styles.diagMeta}>
                          {(ingestion?.tasks_executing || 0) > 0
                            ? `${ingestion?.tasks_executing || 0} executing`
                            : 'No active ingestion execution'}
                        </Text>
                      </View>
                    </View>
                  </View>
                ) : (
                  <View style={styles.financeQueueEmpty}>
                    <View style={styles.emptyIconWrap}>
                      <Icon name="search" size={24} color={colors.mutedForeground} />
                    </View>
                    <Text style={styles.emptyTitle}>No tasks in ingestion queue</Text>
                    <Text style={styles.emptyBody}>Ingestion runs appear when reconciliation starts</Text>
                  </View>
                )
              ) : null}

              <Text style={styles.footerText}>
                {workerTab === 'ingestion'
                  ? 'Ingestion prepares finance context before research'
                  : workerTab === 'research'
                  ? 'Research improves confidence | Human review required for approval'
                  : 'Bookkeeper syncs verified tasks to your systems automatically'}
              </Text>
              </ScrollView>
            </>
          )}
        </>
      ) : null}

      {opsDomain === 'engineering' ? (
        loading ? (
          <View style={styles.center}>
            <ActivityIndicator size="large" color={colors.primary} />
          </View>
        ) : (
          <ScrollView
            contentContainerStyle={[styles.scroll, isCompact && styles.scrollCompact]}
            refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={colors.primary} />}
          >
            {error ? <Text style={styles.errorText}>{error}</Text> : null}

            <View style={styles.engineeringGrid}>
              <View style={styles.engineeringGridHalf}>
                <StatCard label="Backlog" value={engineeringSnapshot.backlog} tone="amber" compact={isCompact} />
              </View>
              <View style={styles.engineeringGridHalf}>
                <StatCard label="Executing" value={engineeringSnapshot.executing} tone="blue" compact={isCompact} />
              </View>
              <View style={styles.engineeringGridHalf}>
                <StatCard label="Blocked" value={engineeringSnapshot.blocked} tone="amber" compact={isCompact} />
              </View>
              <View style={styles.engineeringGridHalf}>
                <StatCard label="Completed" value={engineeringSnapshot.completed} tone="green" compact={isCompact} />
              </View>
              <View style={styles.engineeringGridHalf}>
                <StatCard label="Failed" value={engineeringSnapshot.failed} tone="red" compact={isCompact} />
              </View>
            </View>

            <View style={styles.engineeringInfoPanel}>
              <Text style={styles.engineeringInfoTitle}>
                {engineeringSnapshot.currentTask ? 'Active task in executing lane' : 'No task is currently in executing lane'}
              </Text>
              <Text style={styles.engineeringInfoBody}>
                {engineeringSnapshot.currentTask
                  ? engineeringSnapshot.currentTask.summary
                  : 'Choreo updates lane state. Developer Worker auto-connects when a task moves to Executing.'}
              </Text>
              <TouchableOpacity
                style={[styles.engineeringInfoButton, !engineeringSnapshot.currentTask && styles.engineeringInfoButtonDisabled]}
                disabled={!engineeringSnapshot.currentTask}
              >
                <Text
                  style={[
                    styles.engineeringInfoButtonText,
                    !engineeringSnapshot.currentTask && styles.engineeringInfoButtonTextDisabled,
                  ]}
                >
                  {engineeringSnapshot.currentTask ? 'Open Task' : 'Send to Worker'}
                </Text>
              </TouchableOpacity>
            </View>

            <View style={styles.engineeringWorkerPanel}>
              <View style={styles.engineeringWorkerPanelHead}>
                <Icon name="chevron-right" size={18} color={colors.foreground} />
                <View style={styles.terminalBadge}>
                  <Icon name="terminal" size={16} color={colors.foreground} />
                  <Text style={styles.terminalBadgeText}>Terminal</Text>
                </View>
              </View>

              <View style={styles.engineeringWorkerPanelBody}>
                <View style={styles.engineeringWorkerIconWrap}>
                  <Icon name="terminal" size={30} color={colors.foreground} />
                </View>
                <Text style={styles.engineeringWorkerTitle}>
                  {engineeringSnapshot.currentTask ? 'Developer worker connected' : 'Developer worker disconnected'}
                </Text>
                <Text style={styles.engineeringWorkerBodyText}>
                  {engineeringSnapshot.currentTask
                    ? 'Worker is attached to the executing lane and running with latest task context.'
                    : 'Worker auto-start is paused until a task enters Executing. You can connect manually anytime.'}
                </Text>
                <TouchableOpacity style={styles.engineeringWorkerConnect}>
                  <Icon name="refresh-cw" size={16} color={colors.foreground} />
                  <Text style={styles.engineeringWorkerConnectText}>
                    {engineeringSnapshot.currentTask ? 'View worker' : 'Connect worker'}
                  </Text>
                </TouchableOpacity>
              </View>
            </View>
          </ScrollView>
        )
      ) : null}

      {opsDomain === 'growth' ? (
        <>
          <View style={styles.growthTabsContainer}>
            <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.growthTabsScroll}>
              {growthTabs.map(({ id, label, workerKey }) => {
                const active = growthTab === id;
                const preview = workerKey ? Boolean(getWorker(workerKey)?.is_preview) : false;
                return (
                  <TouchableOpacity
                    key={id}
                    style={[styles.growthTabPill, active && styles.growthTabPillActive]}
                    onPress={() => setGrowthTab(id)}
                  >
                    <Text style={[styles.growthTabText, active && styles.growthTabTextActive]}>{label}</Text>
                    {preview ? <Text style={styles.growthPreviewBadge}>Preview</Text> : null}
                  </TouchableOpacity>
                );
              })}
            </ScrollView>
          </View>

          {loading ? (
            <View style={styles.center}>
              <ActivityIndicator size="large" color={colors.primary} />
            </View>
          ) : (
            <ScrollView
              contentContainerStyle={[styles.scroll, isCompact && styles.scrollCompact]}
              refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={colors.primary} />}
            >
              {error ? <Text style={styles.errorText}>{error}</Text> : null}

              {!growthWorkerEnabled ? (
                <View style={styles.growthDisabledPanel}>
                  <Text style={styles.growthDisabledTitle}>Growth Worker disabled</Text>
                  <Text style={styles.growthDisabledBody}>
                    This workspace worker is currently disabled by Overlord controls.
                  </Text>
                </View>
              ) : null}

              {growthWorkerEnabled && growthTab === 'overview' ? (
                <View style={styles.growthPanel}>
                  <Text style={styles.growthPanelTitle}>Growth Scorecard</Text>
                  <Text style={styles.growthPanelSub}>Real-time health metrics for your growth engine</Text>

                  <View style={styles.growthMetricGrid}>
                    <MiniMetric label="Pipeline Value" value={formatCurrency(leadsValue)} trend="↗ +12%" icon={<Icon name="trending-up" size={12} color="#16a34a" />} />
                    <MiniMetric label="Total Leads" value={String(growthLeads.length)} trend={`${qualifiedLeads} qualified`} icon={<Icon name="inbox" size={12} color="#2563eb" />} />
                    <MiniMetric label="Conversion Rate" value={`${conversionRate}%`} trend={conversionRate > 0 ? '↗ steady' : '↘ -2%'} icon={<Icon name="eye" size={12} color="#9333ea" />} />
                    <MiniMetric
                      label="Active Experiments"
                      value={String(growthActiveExperiments)}
                      trend={growthActiveExperiments > 0 ? `${growthActiveExperiments} running` : 'No active runs'}
                      icon={<Icon name="zap" size={12} color="#ea580c" />}
                    />
                  </View>

                  <Text style={styles.growthSectionLabel}>Activity Metrics</Text>
                  <View style={styles.activityGrid}>
                    <MiniMetric label="Signals Captured" value={String(activeSignals)} />
                    <MiniMetric label="Qualified Signals" value={String(qualifiedLeads)} />
                    <MiniMetric label="Contacted" value={String(contactedLeads)} />
                    <MiniMetric label="In Demo" value={String(demoLeads)} />
                    <MiniMetric label="Booked" value={String(convertedLeads)} />
                    <MiniMetric label="Converted" value={String(convertedLeads)} />
                  </View>

                  <View style={styles.growthDiagnostics}>
                    <Text style={styles.growthDiagnosticsTitle}>Pipeline Funnel</Text>
                    <Text style={styles.growthDiagnosticsSub}>
                      pending {growthPendingTotal} · running {growthRunningTotal} · failed {Number(growthQueueByStatus.failed || 0)}
                    </Text>
                  </View>
                </View>
              ) : null}

              {growthWorkerEnabled && growthTab === 'signal' ? (
                <View style={styles.growthPanel}>
                  <Text style={styles.growthPanelTitle}>Demand Radar</Text>
                  <Text style={styles.growthPanelSub}>Capture buying signals from communities and social platforms</Text>

                  <View style={styles.readyRow}>
                    <View style={styles.readyDot} />
                    <Text style={styles.readyText}>
                      {runningRadar ? 'Radar running...' : `Agent Ready${selectedGrowthProject ? ` · ${selectedGrowthProject.name}` : ''}`}
                    </Text>
                  </View>

                  <TouchableOpacity
                    style={[
                      styles.darkButton,
                      (runningRadar || growthTopics.length === 0 || !selectedProfileId) && styles.darkButtonDisabled,
                    ]}
                    onPress={() => void runRadarNow()}
                    disabled={runningRadar || growthTopics.length === 0 || !selectedProfileId}
                  >
                    <Icon name="refresh-cw" size={14} color={colors.primaryForeground} />
                    <Text style={styles.darkButtonText}>{runningRadar ? 'Running...' : 'Run Radar'}</Text>
                  </TouchableOpacity>

                  <View style={styles.chipsWrap}>
                    <View style={styles.platformChip}>
                      <Text style={styles.platformChipText}>All Platforms</Text>
                    </View>
                    {Array.from(new Set(growthTopics.map((topic) => String(topic.platform || '').trim()).filter(Boolean)))
                      .slice(0, 8)
                      .map((platform) => (
                        <View key={platform} style={styles.platformChip}>
                          <Text style={styles.platformChipText}>{formatTitleCase(platform)}</Text>
                        </View>
                      ))}
                  </View>

                  <View style={styles.subPanel}>
                    <View style={styles.subPanelHeader}>
                      <Text style={styles.subPanelTitle}>Project</Text>
                      <TouchableOpacity onPress={() => setProjectModalOpen(true)}>
                        <Text style={styles.subPanelAction}>+ New Project</Text>
                      </TouchableOpacity>
                    </View>
                    {growthProjects.length === 0 ? (
                      <Text style={styles.subPanelEmptyText}>No projects yet. Create a project to organize radar topics.</Text>
                    ) : (
                      <View style={styles.projectChipWrap}>
                        {growthProjects.map((project) => {
                          const active = project.id === selectedGrowthProjectId;
                          const count = Number(project.topic_count || 0);
                          return (
                            <TouchableOpacity
                              key={project.id}
                              style={[styles.topicChip, active && styles.topicChipActive]}
                              onPress={() => setSelectedGrowthProjectId(project.id)}
                            >
                              <Text style={[styles.topicChipText, active && styles.topicChipTextActive]} numberOfLines={1}>
                                {project.name}
                                {count > 0 ? ` (${count})` : ''}
                              </Text>
                            </TouchableOpacity>
                          );
                        })}
                      </View>
                    )}
                  </View>

                  <View style={styles.subPanel}>
                    <View style={styles.subPanelHeader}>
                      <Text style={styles.subPanelTitle}>Topics</Text>
                      <TouchableOpacity onPress={() => setTopicModalOpen(true)}>
                        <Text style={styles.subPanelAction}>+ Add Topic</Text>
                      </TouchableOpacity>
                    </View>
                    <View style={styles.searchInputWrap}>
                      <Icon name="search" size={14} color={colors.mutedForeground} />
                      <TextInput
                        value={topicSearchQuery}
                        onChangeText={setTopicSearchQuery}
                        placeholder="Search topics..."
                        placeholderTextColor={colors.mutedForeground}
                        style={styles.searchInputText}
                      />
                    </View>
                    <View style={styles.projectChipWrap}>
                      {filteredGrowthTopics.map((topic) => (
                        <View key={topic.id} style={styles.topicChip}>
                          <Text style={styles.topicChipText} numberOfLines={1}>
                            {topic.name}
                            {Number(topic.signal_count || 0) > 0 ? ` (${topic.signal_count})` : ''}
                          </Text>
                        </View>
                      ))}
                    </View>
                    {filteredGrowthTopics.length === 0 ? (
                      <Text style={styles.subPanelEmptyText}>No topics found for this project.</Text>
                    ) : null}
                  </View>

                  <View style={styles.subPanel}>
                    <View style={styles.subPanelHeader}>
                      <Text style={styles.subPanelTitle}>Recent Signals</Text>
                      <Text style={styles.subPanelAction}>{growthSignals.length}</Text>
                    </View>
                    {growthSignals.length === 0 ? (
                      <Text style={styles.subPanelEmptyText}>No signals captured yet. Run radar to fetch new signals.</Text>
                    ) : (
                      growthSignals.slice(0, 5).map((signal, index) => (
                        <View
                          key={signal.id}
                          style={[styles.signalRow, index > 0 && styles.signalRowBorder]}
                        >
                          <View style={styles.signalRowBody}>
                            <Text style={styles.signalTitle} numberOfLines={1}>
                              {signal.title || signal.content || 'Untitled signal'}
                            </Text>
                            <Text style={styles.signalMeta}>
                              {formatTitleCase(signal.source)} · {formatAgo(signal.created_at)}
                            </Text>
                          </View>
                          <Text style={styles.signalConfidence}>
                            {Math.round(Number(signal.confidence_score || signal.score || 0) * 100)}%
                          </Text>
                        </View>
                      ))
                    )}
                  </View>
                </View>
              ) : null}

              {growthWorkerEnabled && growthTab === 'market_sim' ? (
                <View style={styles.growthPanel}>
                  <Text style={styles.growthPanelTitle}>Experiment Lab</Text>
                  <Text style={styles.growthPanelSub}>Run multi-agent simulations to test messaging</Text>

                  <TouchableOpacity style={styles.darkButton}>
                    <Icon name="plus" size={14} color={colors.primaryForeground} />
                    <Text style={styles.darkButtonText}>New Experiment</Text>
                  </TouchableOpacity>

                  {growthExperiments.length === 0 ? (
                    <View style={styles.emptyPanel}>
                      <View style={styles.emptyIconWrap}>
                        <Icon name="zap" size={22} color={colors.mutedForeground} />
                      </View>
                      <Text style={styles.emptyTitle}>No experiments yet</Text>
                      <Text style={styles.emptyBody}>Create an experiment to simulate messaging and compare outcomes.</Text>
                    </View>
                  ) : (
                    growthExperiments.slice(0, 4).map((experiment) => {
                      const status = String(experiment.status || 'draft').toLowerCase();
                      const statusLabel = formatTitleCase(status);
                      const badgeStyle =
                        status === 'failed'
                          ? styles.failedBadge
                          : status === 'running'
                          ? styles.runningBadge
                          : styles.neutralBadge;
                      const badgeTextStyle =
                        status === 'failed'
                          ? styles.failedBadgeText
                          : status === 'running'
                          ? styles.runningBadgeText
                          : styles.neutralBadgeText;
                      const config = experiment.config || {};
                      const results = experiment.results || {};

                      const personas = Number(config.num_personas || 0);
                      const platforms = Array.isArray(config.platforms) ? config.platforms.length : 0;
                      const regions = Array.isArray(config.regions) ? config.regions.length : 0;
                      const rounds = Number(config.rounds || 0);
                      const positive = Number(results.positive || 0);
                      const negative = Number(results.negative || 0);
                      const total = Number(results.total || 0);
                      const confidence = Number(results.confidence || 0);

                      return (
                        <View key={experiment.id} style={styles.experimentCard}>
                          <View style={styles.experimentHeader}>
                            <Text style={styles.experimentTitle}>{experiment.name}</Text>
                            <View style={badgeStyle}>
                              <Text style={badgeTextStyle}>{statusLabel}</Text>
                            </View>
                          </View>
                          <Text style={styles.experimentDesc}>
                            {experiment.hypothesis || experiment.description || 'No hypothesis provided'}
                          </Text>
                          <View style={styles.experimentStatsRow}>
                            <Text style={styles.experimentStat}>{personas} personas</Text>
                            <Text style={styles.experimentStat}>{platforms} platforms</Text>
                            <Text style={styles.experimentStat}>{regions} regions</Text>
                            <Text style={styles.experimentStat}>{String(config.simulation_mode || 'manual')}</Text>
                          </View>
                          <View style={styles.experimentOutcomeGrid}>
                            <Text style={styles.experimentOutcome}>{total} Total</Text>
                            <Text style={styles.experimentOutcome}>{positive} Positive</Text>
                            <Text style={styles.experimentOutcome}>{negative} Negative</Text>
                            <Text style={styles.experimentOutcome}>{Math.round(confidence * 100)}% Confidence</Text>
                          </View>
                          <View style={styles.experimentFooter}>
                            <Text style={styles.experimentFooterText}>
                              {rounds > 0 ? `${rounds} rounds` : 'No rounds configured'}
                            </Text>
                            <Text style={styles.experimentFooterAction}>
                              Created {formatDateShort(experiment.created_at)}
                            </Text>
                          </View>
                        </View>
                      );
                    })
                  )}
                </View>
              ) : null}

              {growthWorkerEnabled && growthTab === 'leads' ? (
                <View style={styles.growthPanel}>
                  <Text style={styles.growthPanelTitle}>Lead Discovery</Text>
                  <Text style={styles.growthPanelSub}>Manage ICPs and discover qualified leads</Text>

                  <TouchableOpacity style={styles.darkButton}>
                    <Icon name="plus" size={14} color={colors.primaryForeground} />
                    <Text style={styles.darkButtonText}>Add Lead</Text>
                  </TouchableOpacity>

                  <View style={styles.leadIcpCard}>
                    <View style={styles.leadIcpHeader}>
                      <Text style={styles.leadIcpTitle}>Ideal Customer Profiles</Text>
                      <View style={styles.leadIcpActions}>
                        <TouchableOpacity style={styles.generateAiButton}>
                          <Icon name="zap" size={12} color={colors.primaryForeground} />
                          <Text style={styles.generateAiText}>Generate with AI</Text>
                        </TouchableOpacity>
                        <Text style={styles.manualText}>+ Manual</Text>
                      </View>
                    </View>
                    <View style={styles.leadSummaryRow}>
                      <View style={styles.leadSummaryCard}>
                        <Text style={styles.leadSummaryTitle}>All Leads</Text>
                        <Text style={styles.leadSummaryValue}>{growthLeads.length}</Text>
                      </View>
                      <View style={styles.leadSummaryCard}>
                        <Text style={styles.leadSummaryTitle}>Top ICP</Text>
                        <Text style={styles.leadSummaryValue}>{qualifiedLeads}</Text>
                      </View>
                    </View>
                  </View>

                  <View style={styles.fakeInput}>
                    <Text style={styles.fakeInputText}>Search leads...</Text>
                  </View>

                  <View style={styles.leadFilterRow}>
                    <View style={styles.leadFilterIcon}>
                      <Icon name="filter" size={12} color={colors.mutedForeground} />
                    </View>
                    <View style={styles.leadFilterChip}>
                      <Text style={styles.leadFilterChipText}>
                        {(growthLeads[0]?.company_name || 'Mid-Market B2B Finance').slice(0, 28)}
                      </Text>
                    </View>
                  </View>

                  {growthLeads.length === 0 ? (
                    <View style={styles.emptyPanel}>
                      <View style={styles.emptyIconWrap}>
                        <Icon name="inbox" size={22} color={colors.mutedForeground} />
                      </View>
                      <Text style={styles.emptyTitle}>No leads yet</Text>
                      <Text style={styles.emptyBody}>Run radar or qualify a signal to create leads.</Text>
                    </View>
                  ) : (
                    growthLeads.slice(0, 5).map((lead) => (
                      <View key={lead.id} style={styles.leadCard}>
                        <View style={styles.leadTop}>
                          <Text style={styles.leadName}>{lead.name || 'Unnamed lead'}</Text>
                          <View style={styles.leadBadgeCluster}>
                            <View style={styles.leadCountBadge}>
                              <Text style={styles.leadCountBadgeText}>1</Text>
                            </View>
                            <Text style={styles.leadBadge}>{String(lead.stage || 'signal')}</Text>
                          </View>
                        </View>
                        <Text style={styles.leadCompany}>{lead.company_name || 'No company'}</Text>
                        <View style={styles.leadMetaRow}>
                          <Icon name="inbox" size={12} color={colors.mutedForeground} />
                          <Icon name="link" size={12} color={colors.mutedForeground} />
                        </View>
                        <View style={styles.leadActionRow}>
                          <Icon name="x" size={12} color="#ea580c" />
                          <Text style={styles.leadActionText}>Unqualify</Text>
                        </View>
                      </View>
                    ))
                  )}
                </View>
              ) : null}

              {growthWorkerEnabled && growthTab === 'playbook' ? (
                <View style={styles.growthPanel}>
                  <Text style={styles.growthPanelTitle}>Playbook Builder</Text>
                  <Text style={styles.growthPanelSub}>Create and manage messaging playbooks for each ICP</Text>

                  <TouchableOpacity style={styles.gradientButton}>
                    <Text style={styles.gradientButtonText}>Generate with AI</Text>
                  </TouchableOpacity>

                  <TouchableOpacity style={styles.darkButton}>
                    <Icon name="plus" size={14} color={colors.primaryForeground} />
                    <Text style={styles.darkButtonText}>New Playbook</Text>
                  </TouchableOpacity>

                  <View style={styles.playbookTabs}>
                    <TouchableOpacity
                      style={[styles.playbookTab, playbookViewMode === 'active' && styles.playbookTabActive]}
                      onPress={() => setPlaybookViewMode('active')}
                    >
                      <Text style={[styles.playbookTabText, playbookViewMode === 'active' && styles.playbookTabTextActive]}>
                        Active ({activePlaybooks.length})
                      </Text>
                    </TouchableOpacity>
                    <TouchableOpacity
                      style={[styles.playbookTab, playbookViewMode === 'archived' && styles.playbookTabActive]}
                      onPress={() => setPlaybookViewMode('archived')}
                    >
                      <Text style={[styles.playbookTabText, playbookViewMode === 'archived' && styles.playbookTabTextActive]}>
                        Archived ({archivedPlaybooks.length})
                      </Text>
                    </TouchableOpacity>
                  </View>

                  {visiblePlaybooks.length === 0 ? (
                    <View style={styles.emptyPanel}>
                      <View style={styles.emptyIconWrap}>
                        <Icon name="file-text" size={22} color={colors.mutedForeground} />
                      </View>
                      <Text style={styles.emptyTitle}>
                        {playbookViewMode === 'archived' ? 'No archived playbooks' : 'No active playbooks'}
                      </Text>
                      <Text style={styles.emptyBody}>
                        {playbookViewMode === 'archived'
                          ? 'Archived playbooks will appear here.'
                          : 'Create a playbook to standardize messaging by ICP.'}
                      </Text>
                    </View>
                  ) : (
                    visiblePlaybooks.slice(0, 4).map((playbook) => {
                      const status = String(playbook.status || 'active').toLowerCase();
                      const questionCount = Array.isArray(playbook.discovery_questions)
                        ? playbook.discovery_questions.length
                        : 0;
                      const proofCount = Array.isArray(playbook.proof_points) ? playbook.proof_points.length : 0;
                      const valuePropCount = Array.isArray(playbook.value_props) ? playbook.value_props.length : 0;
                      return (
                        <View key={playbook.id} style={styles.playbookCard}>
                          <View style={styles.playbookTopRow}>
                            <Text style={styles.playbookTitle}>{playbook.name}</Text>
                            <View
                              style={[
                                status === 'active' ? styles.playbookActiveBadge : styles.playbookArchivedBadge,
                                styles.playbookStatusBadge,
                              ]}
                            >
                              <Text
                                style={
                                  status === 'active'
                                    ? styles.playbookActiveBadgeText
                                    : styles.playbookArchivedBadgeText
                                }
                              >
                                {formatTitleCase(status)}
                              </Text>
                            </View>
                          </View>
                          <Text style={styles.playbookSub}>
                            {playbook.description || playbook.tagline || playbook.icp_name || 'No description'}
                          </Text>
                          <Text style={styles.playbookMeta}>{questionCount} discovery questions</Text>
                          <Text style={styles.playbookMeta}>
                            {valuePropCount} value props · {proofCount} proof points · v{Number(playbook.version || 1).toFixed(1)}
                          </Text>
                          <View style={styles.playbookIconRow}>
                            <Icon name="file-text" size={14} color={colors.mutedForeground} />
                            <Icon name="clipboard" size={14} color={colors.mutedForeground} />
                            <Icon name="inbox" size={14} color={colors.mutedForeground} />
                          </View>
                          <TouchableOpacity style={styles.playbookAction}>
                            <Text style={styles.playbookActionText}>Updated {formatDateShort(playbook.updated_at)}</Text>
                          </TouchableOpacity>
                        </View>
                      );
                    })
                  )}
                </View>
              ) : null}
            </ScrollView>
          )}
        </>
      ) : null}

      <Modal visible={projectModalOpen} transparent animationType="fade" onRequestClose={() => setProjectModalOpen(false)}>
        <Pressable style={styles.modalBackdrop} onPress={() => setProjectModalOpen(false)}>
          <Pressable style={styles.modalCard} onPress={() => undefined}>
            <View style={styles.modalHeader}>
              <Text style={styles.modalTitle}>Create Project</Text>
              <TouchableOpacity style={styles.modalCloseButton} onPress={() => setProjectModalOpen(false)}>
                <Icon name="x" size={16} color={colors.mutedForeground} />
              </TouchableOpacity>
            </View>
            <View style={styles.modalBody}>
              <Text style={styles.modalFieldLabel}>Project Name</Text>
              <TextInput
                value={newProjectName}
                onChangeText={setNewProjectName}
                placeholder="Project name"
                placeholderTextColor={colors.mutedForeground}
                style={styles.modalInput}
              />
              <Text style={styles.modalFieldLabel}>Description</Text>
              <TextInput
                value={newProjectDescription}
                onChangeText={setNewProjectDescription}
                placeholder="Optional description"
                placeholderTextColor={colors.mutedForeground}
                style={[styles.modalInput, styles.modalInputMultiline]}
                multiline
              />
            </View>
            <View style={styles.modalFooter}>
              <TouchableOpacity style={styles.modalSecondaryButton} onPress={() => setProjectModalOpen(false)}>
                <Text style={styles.modalSecondaryText}>Cancel</Text>
              </TouchableOpacity>
              <TouchableOpacity
                style={[styles.modalPrimaryButton, (!newProjectName.trim() || creatingProject) && styles.modalPrimaryButtonDisabled]}
                onPress={() => void createProject()}
                disabled={!newProjectName.trim() || creatingProject}
              >
                <Text style={styles.modalPrimaryText}>{creatingProject ? 'Creating…' : 'Create'}</Text>
              </TouchableOpacity>
            </View>
          </Pressable>
        </Pressable>
      </Modal>

      <Modal visible={topicModalOpen} transparent animationType="fade" onRequestClose={() => setTopicModalOpen(false)}>
        <Pressable style={styles.modalBackdrop} onPress={() => setTopicModalOpen(false)}>
          <Pressable style={styles.modalCard} onPress={() => undefined}>
            <View style={styles.modalHeader}>
              <Text style={styles.modalTitle}>Add Topic</Text>
              <TouchableOpacity style={styles.modalCloseButton} onPress={() => setTopicModalOpen(false)}>
                <Icon name="x" size={16} color={colors.mutedForeground} />
              </TouchableOpacity>
            </View>
            <View style={styles.modalBody}>
              <Text style={styles.modalFieldLabel}>Project</Text>
              <Text style={styles.modalStaticText}>{selectedGrowthProject?.name || 'No project selected'}</Text>

              <Text style={styles.modalFieldLabel}>Topic Name</Text>
              <TextInput
                value={newTopicName}
                onChangeText={setNewTopicName}
                placeholder="Topic name"
                placeholderTextColor={colors.mutedForeground}
                style={styles.modalInput}
              />

              <Text style={styles.modalFieldLabel}>Platform</Text>
              <View style={styles.modalChipWrap}>
                {GROWTH_PLATFORM_OPTIONS.map((option) => {
                  const active = newTopicPlatform === option.value;
                  return (
                    <TouchableOpacity
                      key={option.value}
                      style={[styles.modalChip, active && styles.modalChipActive]}
                      onPress={() => setNewTopicPlatform(option.value)}
                    >
                      <Text style={[styles.modalChipText, active && styles.modalChipTextActive]}>{option.label}</Text>
                    </TouchableOpacity>
                  );
                })}
              </View>

              <Text style={styles.modalFieldLabel}>Keywords (comma-separated)</Text>
              <TextInput
                value={newTopicKeywords}
                onChangeText={setNewTopicKeywords}
                placeholder="invoice, xero, bookkeeping"
                placeholderTextColor={colors.mutedForeground}
                style={styles.modalInput}
              />
            </View>
            <View style={styles.modalFooter}>
              <TouchableOpacity style={styles.modalSecondaryButton} onPress={() => setTopicModalOpen(false)}>
                <Text style={styles.modalSecondaryText}>Cancel</Text>
              </TouchableOpacity>
              <TouchableOpacity
                style={[styles.modalPrimaryButton, (!newTopicName.trim() || creatingTopic) && styles.modalPrimaryButtonDisabled]}
                onPress={() => void createTopic()}
                disabled={!newTopicName.trim() || creatingTopic}
              >
                <Text style={styles.modalPrimaryText}>{creatingTopic ? 'Adding…' : 'Add Topic'}</Text>
              </TouchableOpacity>
            </View>
          </Pressable>
        </Pressable>
      </Modal>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },

  header: {
    minHeight: 48,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  headerCompact: {
    minHeight: 44,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.xs,
  },
  headerLeft: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, flex: 1 },
  headerRight: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  headerDot: { width: 9, height: 9, borderRadius: radii.pill },
  headerTitle: { ...typography.bodyStrong, color: colors.foreground, fontSize: 16, lineHeight: 22, fontWeight: '700' },
  headerTitleCompact: { fontSize: 15, lineHeight: 20 },
  workerBadge: {
    minHeight: 32,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  workerBadgeCompact: {
    minHeight: 30,
    paddingHorizontal: spacing.xs,
  },
  workerBadgeText: { ...typography.caption, color: colors.mutedForeground, fontWeight: '500' },
  refreshButton: {
    width: 36,
    height: 36,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
  },
  refreshButtonCompact: {
    width: 34,
    height: 34,
  },

  financeTabsWrap: {
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.sm,
    backgroundColor: colors.card,
  },
  financeTabsWrapCompact: {
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.xs,
  },

  center: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  scrollFlex: { flex: 1 },
  scroll: {
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.sm,
    paddingBottom: spacing.xl,
    gap: spacing.sm,
  },
  scrollCompact: {
    paddingHorizontal: spacing.md,
    paddingTop: spacing.xs,
    gap: spacing.xs,
  },
  errorText: { ...typography.caption, color: colors.destructive },

  statGridFour: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.sm,
  },
  statGridFourCompact: {
    gap: spacing.xs,
  },
  financeStatsSection: {
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.sm,
    paddingBottom: spacing.xs,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    backgroundColor: colors.background,
  },
  financeStatsSectionCompact: {
    paddingHorizontal: spacing.md,
    paddingTop: spacing.xs,
  },
  financeStatGrid: {
    flexDirection: 'row',
    gap: spacing.sm,
  },
  financeStatGridCompact: {
    gap: spacing.xs,
  },
  financeStatCard: {
    flexGrow: 1,
    flexBasis: 0,
    minWidth: 0,
    minHeight: 72,
    paddingVertical: spacing.xs,
  },
  statCard: {
    flexGrow: 1,
    flexBasis: '23%',
    minWidth: 70,
    minHeight: 74,
    borderRadius: radii.md,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 1,
    paddingHorizontal: spacing.xs,
  },
  statCardCompact: {
    minHeight: 68,
    minWidth: 62,
  },
  statValue: {
    fontSize: 22,
    lineHeight: 28,
    fontWeight: '700',
    letterSpacing: -0.2,
  },
  statValueCompact: {
    fontSize: 20,
    lineHeight: 24,
  },
  statLabel: {
    fontSize: 10,
    lineHeight: 12,
    letterSpacing: 0.35,
    fontWeight: '600',
    textAlign: 'center',
  },
  statLabelCompact: {
    fontSize: 9,
    lineHeight: 11,
  },

  sectionLabel: {
    ...typography.caption,
    fontSize: 10,
    lineHeight: 14,
    color: colors.mutedForeground,
    letterSpacing: 0.7,
    fontWeight: '700',
  },
  panel: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    overflow: 'hidden',
  },
  financeFlatPanel: {
    borderTopWidth: 1,
    borderBottomWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    overflow: 'hidden',
  },
  diagRow: {
    minHeight: 56,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  diagBody: { flex: 1, minWidth: 0 },
  diagTitle: {
    ...typography.caption,
    fontSize: 10,
    lineHeight: 14,
    color: colors.mutedForeground,
    letterSpacing: 0.45,
    fontWeight: '700',
  },
  diagMeta: { ...typography.bodyStrong, color: colors.foreground, fontSize: 12, lineHeight: 17, marginTop: 1 },
  diagStatus: { ...typography.bodyStrong, fontSize: 12, lineHeight: 16 },
  diagStatusRun: { color: colors.success },
  diagStatusIdle: { color: colors.mutedForeground },
  diagRightCluster: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  diagDivider: { height: 1, backgroundColor: colors.border, marginHorizontal: spacing.md },
  diagErrorText: {
    ...typography.caption,
    color: colors.destructive,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
  },
  diagAgeText: { ...typography.caption, color: colors.mutedForeground, fontSize: 11, lineHeight: 14 },

  queueHeading: {
    ...typography.caption,
    fontSize: 10,
    lineHeight: 14,
    color: colors.mutedForeground,
    letterSpacing: 0.6,
    fontWeight: '700',
    paddingHorizontal: spacing.md,
    paddingTop: spacing.sm,
    paddingBottom: spacing.xs,
  },
  queueRow: {
    minHeight: 44,
    paddingHorizontal: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  queueRowBorder: { borderTopWidth: 1, borderTopColor: colors.border },
  queueIndex: {
    width: 18,
    textAlign: 'center',
    ...typography.caption,
    color: colors.warning,
    fontWeight: '700',
  },
  queueText: { ...typography.bodyStrong, color: colors.foreground, flex: 1, fontSize: 13, lineHeight: 18 },

  emptyPanel: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    paddingVertical: spacing.xl,
    gap: spacing.sm,
  },
  financeQueueEmpty: {
    borderTopWidth: 1,
    borderBottomWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
    paddingVertical: spacing.xxl,
    gap: spacing.sm,
    minHeight: 120,
  },
  emptyIconWrap: {
    width: 52,
    height: 52,
    borderRadius: radii.pill,
    backgroundColor: colors.secondary,
    alignItems: 'center',
    justifyContent: 'center',
  },
  emptyTitle: { ...typography.bodyStrong, color: colors.mutedForeground, fontWeight: '500', fontSize: 14, lineHeight: 20 },
  emptyBody: { ...typography.body, color: colors.mutedForeground, fontSize: 12, lineHeight: 16 },
  footerText: { ...typography.caption, color: colors.mutedForeground, textAlign: 'center', fontSize: 11, lineHeight: 15 },

  engineeringGrid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    marginHorizontal: -spacing.xs,
    rowGap: spacing.sm,
  },
  engineeringGridHalf: {
    width: '50%',
    paddingHorizontal: spacing.xs,
  },
  engineeringInfoPanel: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    padding: spacing.md,
    gap: spacing.sm,
  },
  engineeringInfoTitle: { ...typography.bodyStrong, color: colors.foreground, fontWeight: '600', fontSize: 13, lineHeight: 18 },
  engineeringInfoBody: { ...typography.body, color: colors.mutedForeground, fontSize: 12, lineHeight: 17 },
  engineeringInfoButton: {
    minHeight: 42,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
  },
  engineeringInfoButtonDisabled: { opacity: 0.6 },
  engineeringInfoButtonText: { ...typography.bodyStrong, color: colors.mutedForeground, fontSize: 14, lineHeight: 20 },
  engineeringInfoButtonTextDisabled: { color: '#94a3b8' },

  engineeringWorkerPanel: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    overflow: 'hidden',
  },
  engineeringWorkerPanelHead: {
    minHeight: 56,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    paddingHorizontal: spacing.lg,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  terminalBadge: {
    minHeight: 44,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  terminalBadgeText: { ...typography.bodyStrong, color: colors.foreground, fontSize: 14, lineHeight: 20 },
  engineeringWorkerPanelBody: {
    margin: spacing.md,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    paddingVertical: spacing.xl,
    paddingHorizontal: spacing.md,
    gap: spacing.sm,
  },
  engineeringWorkerIconWrap: {
    width: 64,
    height: 64,
    borderRadius: radii.pill,
    backgroundColor: colors.secondary,
    alignItems: 'center',
    justifyContent: 'center',
    marginBottom: spacing.sm,
  },
  engineeringWorkerTitle: { ...typography.h3, color: colors.foreground, fontSize: 16, lineHeight: 22, textAlign: 'center' },
  engineeringWorkerBodyText: {
    ...typography.body,
    color: colors.mutedForeground,
    fontSize: 13,
    lineHeight: 18,
    textAlign: 'center',
  },
  engineeringWorkerConnect: {
    marginTop: spacing.sm,
    minHeight: 42,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.xl,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.sm,
  },
  engineeringWorkerConnectText: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 14,
    lineHeight: 19,
  },

  growthTabsContainer: {
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    backgroundColor: colors.card,
  },
  growthTabsScroll: {
    flexGrow: 1,
    justifyContent: 'center',
    gap: spacing.xs,
  },
  growthTabPill: {
    minHeight: 30,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: 'transparent',
    paddingHorizontal: spacing.sm,
    flexDirection: 'row',
    gap: 6,
    alignItems: 'center',
    justifyContent: 'center',
  },
  growthTabPillActive: {
    backgroundColor: colors.card,
    borderColor: colors.foreground,
  },
  growthTabText: { ...typography.caption, color: colors.mutedForeground, fontWeight: '500', fontSize: 12, lineHeight: 16 },
  growthTabTextActive: { color: colors.foreground, fontWeight: '700' },
  growthPreviewBadge: {
    ...typography.caption,
    fontSize: 9,
    lineHeight: 11,
    fontWeight: '700',
    textTransform: 'uppercase',
    color: colors.primary,
    backgroundColor: colors.secondary,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: radii.pill,
    paddingHorizontal: 5,
    paddingVertical: 1,
  },

  growthPanel: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    padding: spacing.md,
    gap: spacing.sm,
  },
  growthPanelTitle: { ...typography.h3, color: colors.foreground, fontSize: 17, lineHeight: 24 },
  growthPanelSub: { ...typography.body, color: colors.mutedForeground, fontSize: 13, lineHeight: 18 },
  growthDisabledPanel: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.lg,
    gap: spacing.xs,
    alignItems: 'center',
  },
  growthDisabledTitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 14,
    lineHeight: 20,
  },
  growthDisabledBody: {
    ...typography.caption,
    color: colors.mutedForeground,
    textAlign: 'center',
    fontSize: 12,
    lineHeight: 16,
  },

  growthMetricGrid: { flexDirection: 'row', flexWrap: 'wrap', marginHorizontal: -spacing.xs, rowGap: spacing.sm },
  miniMetricCard: {
    width: '50%',
    paddingHorizontal: spacing.xs,
    minHeight: 84,
  },
  miniMetricTop: {
    borderWidth: 1,
    borderColor: colors.border,
    borderBottomWidth: 0,
    borderTopLeftRadius: radii.md,
    borderTopRightRadius: radii.md,
    paddingHorizontal: spacing.sm,
    paddingTop: spacing.sm,
    paddingBottom: spacing.xs,
    backgroundColor: colors.card,
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  miniMetricIcon: {
    width: 22,
    height: 22,
    borderRadius: radii.sm,
    backgroundColor: colors.secondary,
    alignItems: 'center',
    justifyContent: 'center',
  },
  miniMetricLabel: { ...typography.caption, color: colors.mutedForeground, fontWeight: '500', fontSize: 10, lineHeight: 12 },
  miniMetricValue: {
    borderWidth: 1,
    borderTopWidth: 0,
    borderBottomWidth: 0,
    borderColor: colors.border,
    paddingHorizontal: spacing.sm,
    paddingTop: spacing.sm,
    paddingBottom: spacing.xs,
    ...typography.h3,
    color: colors.foreground,
    fontWeight: '700',
    fontSize: 20,
    lineHeight: 26,
  },
  miniMetricTrend: {
    borderWidth: 1,
    borderTopWidth: 0,
    borderBottomLeftRadius: radii.md,
    borderBottomRightRadius: radii.md,
    borderColor: colors.border,
    paddingHorizontal: spacing.sm,
    paddingBottom: spacing.sm,
    ...typography.caption,
    fontSize: 10,
    lineHeight: 14,
    color: '#16a34a',
  },

  growthSectionLabel: { ...typography.bodyStrong, color: colors.foreground, marginTop: spacing.xs, fontSize: 14, lineHeight: 19 },
  activityGrid: { flexDirection: 'row', flexWrap: 'wrap', marginHorizontal: -spacing.xs, rowGap: spacing.sm },
  growthDiagnostics: {
    marginTop: spacing.sm,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    padding: spacing.md,
    gap: spacing.xs,
    backgroundColor: colors.card,
  },
  growthDiagnosticsTitle: { ...typography.bodyStrong, color: colors.foreground },
  growthDiagnosticsSub: { ...typography.caption, color: colors.mutedForeground },

  readyRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs, marginTop: spacing.xs },
  readyDot: { width: 8, height: 8, borderRadius: radii.pill, backgroundColor: '#22c55e' },
  readyText: { ...typography.caption, color: colors.mutedForeground },

  darkButton: {
    minHeight: 40,
    borderRadius: radii.sm,
    backgroundColor: '#0f172a',
    paddingHorizontal: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
    alignSelf: 'flex-start',
    marginTop: spacing.xs,
  },
  darkButtonDisabled: {
    opacity: 0.55,
  },
  darkButtonText: { ...typography.bodyStrong, color: colors.primaryForeground, fontSize: 13, lineHeight: 18 },

  chipsWrap: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.xs, marginTop: spacing.xs },
  platformChip: {
    minHeight: 28,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    paddingHorizontal: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  platformChipText: { ...typography.caption, color: colors.mutedForeground, fontWeight: '500' },
  topicChip: {
    minHeight: 30,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  topicChipText: { ...typography.caption, color: colors.foreground, fontWeight: '500' },
  topicChipActive: {
    borderColor: colors.foreground,
    backgroundColor: colors.secondary,
  },
  topicChipTextActive: {
    color: colors.foreground,
    fontWeight: '700',
  },

  subPanel: {
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    backgroundColor: colors.card,
    padding: spacing.md,
    gap: spacing.sm,
    marginTop: spacing.sm,
  },
  subPanelHeader: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  subPanelTitle: { ...typography.bodyStrong, color: colors.foreground },
  subPanelAction: { ...typography.caption, color: colors.foreground },
  subPanelEmptyText: { ...typography.caption, color: colors.mutedForeground, fontWeight: '500' },
  fakeInput: {
    minHeight: 42,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.background,
    paddingHorizontal: spacing.sm,
    alignItems: 'flex-start',
    justifyContent: 'center',
  },
  fakeInputText: { ...typography.body, color: '#94a3b8', fontSize: 13, lineHeight: 18 },
  projectChipWrap: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.xs,
  },
  searchInputWrap: {
    minHeight: 40,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.background,
    paddingHorizontal: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  searchInputText: {
    flex: 1,
    ...typography.body,
    color: colors.foreground,
    fontSize: 13,
    lineHeight: 18,
    paddingVertical: spacing.xs,
  },
  signalRow: {
    minHeight: 48,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  signalRowBorder: {
    borderTopWidth: 1,
    borderTopColor: colors.border,
  },
  signalRowBody: {
    flex: 1,
    minWidth: 0,
    paddingVertical: spacing.sm,
  },
  signalTitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 13,
    lineHeight: 18,
  },
  signalMeta: {
    ...typography.caption,
    color: colors.mutedForeground,
    marginTop: 2,
  },
  signalConfidence: {
    ...typography.bodyStrong,
    color: colors.mutedForeground,
    fontSize: 13,
    lineHeight: 18,
  },

  experimentCard: {
    marginTop: spacing.sm,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    overflow: 'hidden',
  },
  experimentHeader: {
    paddingHorizontal: spacing.md,
    paddingTop: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  experimentTitle: { ...typography.bodyStrong, color: colors.foreground },
  failedBadge: {
    minHeight: 20,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: '#fca5a5',
    backgroundColor: '#fef2f2',
    paddingHorizontal: spacing.xs,
    alignItems: 'center',
    justifyContent: 'center',
  },
  failedBadgeText: { ...typography.caption, color: '#dc2626' },
  runningBadge: {
    minHeight: 20,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: '#86efac',
    backgroundColor: '#dcfce7',
    paddingHorizontal: spacing.xs,
    alignItems: 'center',
    justifyContent: 'center',
  },
  runningBadgeText: { ...typography.caption, color: '#15803d' },
  neutralBadge: {
    minHeight: 20,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.cardSoft,
    paddingHorizontal: spacing.xs,
    alignItems: 'center',
    justifyContent: 'center',
  },
  neutralBadgeText: { ...typography.caption, color: colors.mutedForeground },
  experimentDesc: { ...typography.caption, color: colors.mutedForeground, paddingHorizontal: spacing.md, marginTop: spacing.xs },
  experimentStatsRow: {
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.sm,
  },
  experimentStat: { ...typography.caption, color: colors.mutedForeground },
  experimentOutcomeGrid: {
    borderTopWidth: 1,
    borderTopColor: colors.border,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.sm,
  },
  experimentOutcome: { width: '47%', ...typography.caption, color: colors.mutedForeground },
  experimentFooter: {
    minHeight: 36,
    paddingHorizontal: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  experimentFooterText: { ...typography.caption, color: colors.mutedForeground },
  experimentFooterAction: { ...typography.bodyStrong, color: colors.foreground, fontSize: 13, lineHeight: 18 },

  leadSummaryRow: { flexDirection: 'row', gap: spacing.sm, marginTop: spacing.sm },
  leadIcpCard: {
    marginTop: spacing.sm,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    backgroundColor: colors.card,
    padding: spacing.sm,
    gap: spacing.sm,
  },
  leadIcpHeader: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: spacing.sm },
  leadIcpTitle: { ...typography.bodyStrong, color: colors.foreground },
  leadIcpActions: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  generateAiButton: {
    minHeight: 26,
    borderRadius: radii.sm,
    backgroundColor: '#c026d3',
    paddingHorizontal: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  generateAiText: { ...typography.caption, color: colors.primaryForeground, fontWeight: '700' },
  manualText: { ...typography.caption, color: colors.foreground },
  leadSummaryCard: {
    flex: 1,
    minHeight: 72,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    padding: spacing.sm,
    justifyContent: 'space-between',
  },
  leadSummaryTitle: { ...typography.caption, color: colors.mutedForeground },
  leadSummaryValue: { ...typography.h2, color: colors.foreground, fontSize: 22, lineHeight: 28 },
  leadFilterRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, marginTop: spacing.sm },
  leadFilterIcon: {
    width: 24,
    height: 24,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
  },
  leadFilterChip: {
    minHeight: 32,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    flex: 1,
    justifyContent: 'center',
    paddingHorizontal: spacing.sm,
  },
  leadFilterChipText: { ...typography.caption, color: colors.mutedForeground },
  leadCard: {
    marginTop: spacing.sm,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    backgroundColor: colors.card,
    padding: spacing.md,
    gap: spacing.xs,
  },
  leadTop: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: spacing.sm },
  leadName: { ...typography.bodyStrong, color: colors.foreground, fontSize: 16, lineHeight: 22, flex: 1 },
  leadBadgeCluster: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  leadCountBadge: {
    minWidth: 20,
    minHeight: 18,
    borderRadius: radii.sm,
    paddingHorizontal: spacing.xs,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: '#f5e8ff',
    borderWidth: 1,
    borderColor: '#d8b4fe',
  },
  leadCountBadgeText: { ...typography.caption, color: '#7c3aed', fontWeight: '700' },
  leadBadge: {
    ...typography.caption,
    color: '#7c3aed',
    borderWidth: 1,
    borderColor: '#c4b5fd',
    backgroundColor: '#f5f3ff',
    borderRadius: radii.pill,
    paddingHorizontal: spacing.xs,
    paddingVertical: 2,
  },
  leadCompany: { ...typography.caption, color: colors.mutedForeground },
  leadMetaRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, marginTop: spacing.xs },
  leadActionRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs, marginTop: spacing.xs },
  leadActionText: { ...typography.caption, color: '#ea580c' },

  gradientButton: {
    minHeight: 40,
    borderRadius: radii.sm,
    paddingHorizontal: spacing.md,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: '#4f46e5',
    marginTop: spacing.xs,
  },
  gradientButtonText: { ...typography.bodyStrong, color: colors.primaryForeground },
  playbookTabs: { flexDirection: 'row', gap: spacing.xs, marginTop: spacing.sm },
  playbookTab: {
    minHeight: 28,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  playbookTabActive: {
    backgroundColor: '#0f172a',
    borderColor: '#0f172a',
  },
  playbookTabText: { ...typography.caption, color: colors.mutedForeground },
  playbookTabTextActive: { ...typography.caption, color: colors.primaryForeground, fontWeight: '700' },
  playbookCard: {
    marginTop: spacing.sm,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    padding: spacing.md,
    gap: spacing.sm,
  },
  playbookTopRow: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    justifyContent: 'flex-start',
    flexWrap: 'wrap',
    gap: spacing.xs,
  },
  playbookStatusBadge: {
    marginLeft: 'auto',
    maxWidth: '100%',
  },
  playbookActiveBadge: {
    minHeight: 20,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: '#86efac',
    backgroundColor: '#dcfce7',
    paddingHorizontal: spacing.xs,
    alignItems: 'center',
    justifyContent: 'center',
  },
  playbookActiveBadgeText: { ...typography.caption, color: '#15803d' },
  playbookArchivedBadge: {
    minHeight: 20,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.cardSoft,
    paddingHorizontal: spacing.xs,
    alignItems: 'center',
    justifyContent: 'center',
  },
  playbookArchivedBadgeText: { ...typography.caption, color: colors.mutedForeground },
  playbookTitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 16,
    lineHeight: 22,
    flexGrow: 1,
    flexShrink: 1,
    minWidth: 0,
  },
  playbookSub: { ...typography.caption, color: colors.mutedForeground },
  playbookMeta: { ...typography.caption, color: colors.mutedForeground },
  playbookIconRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  playbookAction: {
    minHeight: 34,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
    alignSelf: 'flex-start',
    paddingHorizontal: spacing.md,
  },
  playbookActionText: { ...typography.caption, color: colors.foreground, fontWeight: '700' },

  modalBackdrop: {
    flex: 1,
    backgroundColor: colors.overlay,
    alignItems: 'center',
    justifyContent: 'center',
    padding: spacing.md,
  },
  modalCard: {
    width: '100%',
    maxWidth: 360,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    overflow: 'hidden',
  },
  modalHeader: {
    minHeight: 52,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    paddingHorizontal: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  modalTitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 15,
    lineHeight: 21,
  },
  modalCloseButton: {
    width: 28,
    height: 28,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    alignItems: 'center',
    justifyContent: 'center',
  },
  modalBody: {
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.md,
    gap: spacing.sm,
  },
  modalFieldLabel: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '700',
    letterSpacing: 0.35,
  },
  modalInput: {
    minHeight: 40,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.background,
    paddingHorizontal: spacing.sm,
    ...typography.body,
    color: colors.foreground,
  },
  modalInputMultiline: {
    minHeight: 72,
    textAlignVertical: 'top',
    paddingTop: spacing.sm,
  },
  modalStaticText: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 13,
    lineHeight: 18,
  },
  modalChipWrap: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.xs,
  },
  modalChip: {
    minHeight: 28,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  modalChipActive: {
    borderColor: colors.foreground,
    backgroundColor: colors.secondary,
  },
  modalChipText: {
    ...typography.caption,
    color: colors.mutedForeground,
  },
  modalChipTextActive: {
    color: colors.foreground,
    fontWeight: '700',
  },
  modalFooter: {
    borderTopWidth: 1,
    borderTopColor: colors.border,
    minHeight: 56,
    paddingHorizontal: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'flex-end',
    gap: spacing.sm,
  },
  modalSecondaryButton: {
    minHeight: 36,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    paddingHorizontal: spacing.md,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colors.card,
  },
  modalSecondaryText: {
    ...typography.bodyStrong,
    color: colors.mutedForeground,
    fontSize: 13,
    lineHeight: 18,
  },
  modalPrimaryButton: {
    minHeight: 36,
    borderRadius: radii.sm,
    backgroundColor: colors.foreground,
    paddingHorizontal: spacing.md,
    alignItems: 'center',
    justifyContent: 'center',
  },
  modalPrimaryButtonDisabled: {
    opacity: 0.5,
  },
  modalPrimaryText: {
    ...typography.bodyStrong,
    color: colors.primaryForeground,
    fontSize: 13,
    lineHeight: 18,
  },
});
