import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Alert,
  ActivityIndicator,
  KeyboardAvoidingView,
  Modal,
  Platform,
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
  createGrowthIcp,
  createGrowthLead,
  createGrowthExperiment,
  createGrowthPlaybook,
  createGrowthProject,
  createGrowthTopic,
  fetchAllTasks,
  fetchGrowthArtifacts,
  fetchBookkeeperWorkerStatus,
  fetchIngestionWorkerStatus,
  fetchGrowthIcps,
  fetchGrowthLeadsPage,
  fetchGrowthExperiments,
  fetchGrowthExperimentResults,
  fetchGrowthPersonas,
  fetchGrowthPlaybooks,
  fetchGrowthProjects,
  fetchGrowthSignalsPage,
  fetchGrowthTopics,
  fetchGrowthWorkerActivity,
  fetchResearchWorkerStatus,
  generateGrowthIcp,
  generateGrowthExperimentSociety,
  generateGrowthPlaybook,
  runGrowthExperiment,
  runGrowthRadar,
  updateGrowthExperiment,
  type BookkeeperWorkerStatus,
  type GrowthWorkerActivity,
  type IngestionWorkerStatus,
  type ResearchWorkerStatus,
} from '../lib/api';
import type {
  GrowthArtifact,
  GrowthExperiment,
  GrowthICP,
  GrowthLead,
  GrowthPersona,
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
type ExperimentSimulationMode = 'manual' | 'scheduled';
type ExperimentPlatform = 'linkedin' | 'twitter_x' | 'reddit' | 'hackernews' | 'instagram';
type ExperimentRegion = 'us_west' | 'us_east' | 'uk' | 'eu_west' | 'apac';
type ExperimentResultsTab = 'overview' | 'platforms' | 'regions' | 'personas' | 'performance' | 'society' | 'interviews';

type ExperimentFormState = {
  name: string;
  description: string;
  hypothesis: string;
  artifactIds: string[];
  personaIds: string[];
  platforms: ExperimentPlatform[];
  regions: ExperimentRegion[];
  numPersonas: number;
  rounds: number;
  simulationMode: ExperimentSimulationMode;
  scheduleCron: string;
  scheduleIntervalMinutes: number;
  platformScanEnabled: boolean;
  platformScanMode: 'signals_db' | 'browser';
  platformScanLookbackDays: number;
  societyNodeCount: number;
  personaDistribution: Record<string, number>;
  platformWeights: Record<string, number>;
};

type LeadFormState = {
  name: string;
  title: string;
  companyName: string;
  companyUrl: string;
  email: string;
  linkedinUrl: string;
  notes: string;
  tagsText: string;
  icpId: string;
};

type IcpFormState = {
  name: string;
  description: string;
  industriesText: string;
  companySizesText: string;
  titlesText: string;
  techStackText: string;
  triggerSignalsText: string;
  regionsText: string;
};

type IcpGenerateFormState = {
  description: string;
  productContext: string;
  industryFocus: string;
};

type PlaybookFormState = {
  name: string;
  description: string;
  icpId: string;
  positioningStatement: string;
  tagline: string;
  valuePropsText: string;
  objectionHandlersText: string;
  proofPointsText: string;
  discoveryQuestionsText: string;
};

type PlaybookGenerateFormState = {
  icpId: string;
  name: string;
  competitorsText: string;
};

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

const EXPERIMENT_PLATFORM_OPTIONS: Array<{ id: ExperimentPlatform; label: string; icon: string }> = [
  { id: 'linkedin', label: 'LinkedIn', icon: '💼' },
  { id: 'twitter_x', label: 'Twitter/X', icon: '☁️' },
  { id: 'reddit', label: 'Reddit', icon: '🔴' },
  { id: 'hackernews', label: 'Hacker News', icon: '🟠' },
  { id: 'instagram', label: 'Instagram', icon: '📸' },
];

const EXPERIMENT_REGION_OPTIONS: Array<{ id: ExperimentRegion; label: string }> = [
  { id: 'us_west', label: 'US West' },
  { id: 'us_east', label: 'US East' },
  { id: 'uk', label: 'UK' },
  { id: 'eu_west', label: 'EU West' },
  { id: 'apac', label: 'APAC' },
];

const EXPERIMENT_RESULTS_TABS: Array<{ id: ExperimentResultsTab; label: string; icon: 'layers' | 'globe' | 'radio' | 'building-2' | 'trending-up' | 'zap' | 'message-square' }> = [
  { id: 'overview', label: 'Overview', icon: 'layers' },
  { id: 'platforms', label: 'Platforms', icon: 'globe' },
  { id: 'regions', label: 'Regions', icon: 'radio' },
  { id: 'personas', label: 'Personas', icon: 'building-2' },
  { id: 'performance', label: 'Performance', icon: 'trending-up' },
  { id: 'society', label: 'Society', icon: 'zap' },
  { id: 'interviews', label: 'Interviews', icon: 'message-square' },
];

const EXPERIMENT_HYPOTHESIS_PREVIEW_CHARS = 260;
const EXPERIMENT_RESULTS_HYPOTHESIS_PREVIEW_CHARS = 300;

const DEFAULT_EXPERIMENT_FORM: ExperimentFormState = {
  name: '',
  description: '',
  hypothesis: '',
  artifactIds: [],
  personaIds: [],
  platforms: ['linkedin', 'twitter_x', 'reddit', 'hackernews', 'instagram'],
  regions: ['us_west', 'us_east'],
  numPersonas: 50,
  rounds: 5,
  simulationMode: 'manual',
  scheduleCron: '',
  scheduleIntervalMinutes: 0,
  platformScanEnabled: true,
  platformScanMode: 'browser',
  platformScanLookbackDays: 30,
  societyNodeCount: 120,
  personaDistribution: {},
  platformWeights: {},
};

const DEFAULT_LEAD_FORM: LeadFormState = {
  name: '',
  title: '',
  companyName: '',
  companyUrl: '',
  email: '',
  linkedinUrl: '',
  notes: '',
  tagsText: '',
  icpId: '',
};

const DEFAULT_ICP_FORM: IcpFormState = {
  name: '',
  description: '',
  industriesText: '',
  companySizesText: '',
  titlesText: '',
  techStackText: '',
  triggerSignalsText: '',
  regionsText: '',
};

const DEFAULT_ICP_GENERATE_FORM: IcpGenerateFormState = {
  description: '',
  productContext: '',
  industryFocus: '',
};

const DEFAULT_PLAYBOOK_FORM: PlaybookFormState = {
  name: '',
  description: '',
  icpId: '',
  positioningStatement: '',
  tagline: '',
  valuePropsText: '',
  objectionHandlersText: '',
  proofPointsText: '',
  discoveryQuestionsText: '',
};

const DEFAULT_PLAYBOOK_GENERATE_FORM: PlaybookGenerateFormState = {
  icpId: '',
  name: '',
  competitorsText: '',
};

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

function formatPercent(value?: number | null) {
  if (typeof value !== 'number' || Number.isNaN(value)) return '—';
  return `${(value * 100).toFixed(1)}%`;
}

function formatScore(value?: number | null) {
  if (typeof value !== 'number' || Number.isNaN(value)) return '—';
  return value.toFixed(1);
}

function getHypothesisPreview(
  value: string | null | undefined,
  maxChars: number
): { text: string; truncated: boolean; normalized: string } {
  const normalized = String(value || '').replace(/\s+/g, ' ').trim();
  if (!normalized) {
    return { text: '', truncated: false, normalized: '' };
  }
  if (normalized.length <= maxChars) {
    return { text: normalized, truncated: false, normalized };
  }
  return { text: `${normalized.slice(0, maxChars).trimEnd()}…`, truncated: true, normalized };
}

function getApiErrorMessage(err: any, fallback: string) {
  const detail = err?.response?.data?.detail;
  if (typeof detail === 'string' && detail.trim()) return detail.trim();
  if (Array.isArray(detail) && detail.length > 0) {
    const joined = detail
      .map((item) => {
        if (typeof item === 'string') return item;
        if (item && typeof item === 'object') return String(item.msg || item.message || JSON.stringify(item));
        return String(item);
      })
      .filter(Boolean)
      .join(' | ');
    if (joined) return joined;
  }
  const message = err?.response?.data?.message || err?.message;
  if (typeof message === 'string' && message.trim()) return message.trim();
  return fallback;
}

function splitMultiValueText(text: string) {
  return text
    .split(/[\n,]/)
    .map((value) => value.trim())
    .filter(Boolean);
}

function parseValueProps(text: string): Array<Record<string, unknown>> {
  return text
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const [headlineRaw, ...rest] = line.split('|');
      const headline = headlineRaw.trim();
      const description = rest.join('|').trim();
      return description ? { headline, description } : { headline };
    });
}

function parseObjectionHandlers(text: string): Record<string, string> {
  return text
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
    .reduce((acc, line) => {
      const [objectionRaw, ...rest] = line.split('|');
      const objection = objectionRaw.trim();
      if (!objection) return acc;
      acc[objection] = rest.join('|').trim();
      return acc;
    }, {} as Record<string, string>);
}

function parseProofPoints(text: string): Array<Record<string, unknown>> {
  return text
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const [typeRaw, ...rest] = line.split('|');
      const type = typeRaw.trim();
      const content = rest.join('|').trim();
      return content ? { type, content } : { content: type };
    });
}

function toExperimentFormState(experiment: GrowthExperiment): ExperimentFormState {
  const config = (experiment.config || {}) as Record<string, any>;
  const experimentAny = experiment as unknown as { artifact_ids?: unknown[]; persona_ids?: unknown[] };
  const schedule = (config.schedule && typeof config.schedule === 'object') ? config.schedule : null;
  const platforms = Array.isArray(config.platforms)
    ? config.platforms.filter((value: unknown): value is ExperimentPlatform =>
        EXPERIMENT_PLATFORM_OPTIONS.some((option) => option.id === value)
      )
    : [];
  const regions = Array.isArray(config.regions)
    ? config.regions.filter((value: unknown): value is ExperimentRegion =>
        EXPERIMENT_REGION_OPTIONS.some((option) => option.id === value)
      )
    : [];

  return {
    name: String(experiment.name || ''),
    description: String(experiment.description || ''),
    hypothesis: String(experiment.hypothesis || ''),
    artifactIds: Array.isArray(experimentAny.artifact_ids)
      ? experimentAny.artifact_ids.map((id: unknown) => String(id))
      : [],
    personaIds: Array.isArray(experimentAny.persona_ids)
      ? experimentAny.persona_ids.map((id: unknown) => String(id))
      : [],
    platforms: platforms.length > 0 ? platforms : [...DEFAULT_EXPERIMENT_FORM.platforms],
    regions: regions.length > 0 ? regions : [...DEFAULT_EXPERIMENT_FORM.regions],
    numPersonas: Number(config.num_personas || DEFAULT_EXPERIMENT_FORM.numPersonas),
    rounds: Number(config.rounds || DEFAULT_EXPERIMENT_FORM.rounds),
    simulationMode: config.simulation_mode === 'scheduled' ? 'scheduled' : 'manual',
    scheduleCron: String(schedule?.cron || ''),
    scheduleIntervalMinutes: Number(schedule?.interval_minutes || 0),
    platformScanEnabled:
      typeof config.platform_scan_enabled === 'boolean'
        ? config.platform_scan_enabled
        : DEFAULT_EXPERIMENT_FORM.platformScanEnabled,
    platformScanMode: config.platform_scan_mode === 'signals_db' ? 'signals_db' : 'browser',
    platformScanLookbackDays: Number(config.platform_scan_lookback_days || DEFAULT_EXPERIMENT_FORM.platformScanLookbackDays),
    societyNodeCount: Number(config.society_node_count || DEFAULT_EXPERIMENT_FORM.societyNodeCount),
    personaDistribution:
      config.persona_distribution && typeof config.persona_distribution === 'object'
        ? (config.persona_distribution as Record<string, number>)
        : {},
    platformWeights:
      config.platform_weights && typeof config.platform_weights === 'object'
        ? (config.platform_weights as Record<string, number>)
        : {},
  };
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
    loading: aiAccessLoading,
    data: aiAccessData,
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
  const [growthIcps, setGrowthIcps] = useState<GrowthICP[]>([]);
  const [growthLeads, setGrowthLeads] = useState<GrowthLead[]>([]);
  const [growthArtifacts, setGrowthArtifacts] = useState<GrowthArtifact[]>([]);
  const [growthPersonas, setGrowthPersonas] = useState<GrowthPersona[]>([]);
  const [growthExperiments, setGrowthExperiments] = useState<GrowthExperiment[]>([]);
  const [growthPlaybooks, setGrowthPlaybooks] = useState<GrowthPlaybook[]>([]);
  const [growthProjects, setGrowthProjects] = useState<GrowthProject[]>([]);
  const [growthTopics, setGrowthTopics] = useState<GrowthTopic[]>([]);
  const [selectedGrowthProjectId, setSelectedGrowthProjectId] = useState<string | null>(null);
  const [selectedGrowthTopicId, setSelectedGrowthTopicId] = useState<string | null>(null);
  const [topicSearchQuery, setTopicSearchQuery] = useState('');
  const [topicModalOpen, setTopicModalOpen] = useState(false);
  const [projectModalOpen, setProjectModalOpen] = useState(false);
  const [creatingTopic, setCreatingTopic] = useState(false);
  const [creatingProject, setCreatingProject] = useState(false);
  const [runningRadar, setRunningRadar] = useState(false);
  const [runningExperimentId, setRunningExperimentId] = useState<string | null>(null);
  const [experimentModalOpen, setExperimentModalOpen] = useState(false);
  const [editingExperimentId, setEditingExperimentId] = useState<string | null>(null);
  const [savingExperiment, setSavingExperiment] = useState(false);
  const [generatingExperimentSociety, setGeneratingExperimentSociety] = useState(false);
  const [experimentForm, setExperimentForm] = useState<ExperimentFormState>(DEFAULT_EXPERIMENT_FORM);
  const [leadModalOpen, setLeadModalOpen] = useState(false);
  const [savingLead, setSavingLead] = useState(false);
  const [leadForm, setLeadForm] = useState<LeadFormState>(DEFAULT_LEAD_FORM);
  const [icpModalOpen, setIcpModalOpen] = useState(false);
  const [savingIcp, setSavingIcp] = useState(false);
  const [icpForm, setIcpForm] = useState<IcpFormState>(DEFAULT_ICP_FORM);
  const [icpGenerateModalOpen, setIcpGenerateModalOpen] = useState(false);
  const [generatingIcp, setGeneratingIcp] = useState(false);
  const [icpGenerateForm, setIcpGenerateForm] = useState<IcpGenerateFormState>(DEFAULT_ICP_GENERATE_FORM);
  const [playbookModalOpen, setPlaybookModalOpen] = useState(false);
  const [savingPlaybook, setSavingPlaybook] = useState(false);
  const [playbookForm, setPlaybookForm] = useState<PlaybookFormState>(DEFAULT_PLAYBOOK_FORM);
  const [playbookGenerateModalOpen, setPlaybookGenerateModalOpen] = useState(false);
  const [generatingPlaybook, setGeneratingPlaybook] = useState(false);
  const [playbookGenerateForm, setPlaybookGenerateForm] = useState<PlaybookGenerateFormState>(DEFAULT_PLAYBOOK_GENERATE_FORM);
  const [resultsExperiment, setResultsExperiment] = useState<GrowthExperiment | null>(null);
  const [resultsTab, setResultsTab] = useState<ExperimentResultsTab>('overview');
  const [resultsPayload, setResultsPayload] = useState<Record<string, unknown> | null>(null);
  const [resultsLoading, setResultsLoading] = useState(false);
  const [resultsError, setResultsError] = useState<string | null>(null);
  const [expandedExperimentHypotheses, setExpandedExperimentHypotheses] = useState<Record<string, boolean>>({});
  const [resultsHypothesisExpanded, setResultsHypothesisExpanded] = useState(false);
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
    if (aiAccessLoading || !aiAccessData) return;
    if (isWorkspaceAccessible(opsDomain)) return;
    void setOpsDomain(defaultWorkspace);
  }, [aiAccessData, aiAccessLoading, defaultWorkspace, isWorkspaceAccessible, opsDomain, setOpsDomain]);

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
        setGrowthIcps([
          {
            id: 'fixture-icp-1',
            name: 'Mid-Market B2B Finance Leader',
            description: 'Finance operators with painful month-end close and audit workflows.',
            industries: ['SaaS', 'Fintech'],
            company_sizes: ['50-250', '250-1000'],
            titles: ['CFO', 'Head of Accounting'],
            trigger_signals: ['manual close', 'revenue recognition'],
            regions: ['us_west', 'us_east'],
          },
        ]);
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
        setGrowthArtifacts([
          {
            id: 'fixture-artifact-1',
            name: 'Tosin Dairo - cold_email',
            artifact_type: 'cold_email',
            status: 'active',
          },
          {
            id: 'fixture-artifact-2',
            name: 'Neil Woodfield - cold_email',
            artifact_type: 'cold_email',
            status: 'active',
          },
        ]);
        setGrowthPersonas([
          { id: 'fixture-persona-1', name: 'Tom - Bookkeeper at Agency', persona_type: 'bookkeeper', region: 'us_west' },
          { id: 'fixture-persona-2', name: 'Linda - Head of Accounting', persona_type: 'head_of_accounting', region: 'us_east' },
          { id: 'fixture-persona-3', name: 'Rachel - Non-Technical Founder', persona_type: 'founder', region: 'uk' },
          { id: 'fixture-persona-4', name: 'Alex - Technical Founder', persona_type: 'founder', region: 'eu_west' },
          { id: 'fixture-persona-5', name: 'Jennifer - VP Finance at Tech Company', persona_type: 'vp_finance', region: 'us_west' },
          { id: 'fixture-persona-6', name: 'James - CFO at E-commerce Company', persona_type: 'cfo', region: 'us_east' },
          { id: 'fixture-persona-7', name: 'Michael - CFO at Fintech Startup', persona_type: 'cfo', region: 'uk' },
          { id: 'fixture-persona-8', name: 'Sarah - CFO at Mid-Market SaaS', persona_type: 'cfo', region: 'apac' },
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
        setGrowthIcps([]);
        setGrowthLeads([]);
        setGrowthArtifacts([]);
        setGrowthPersonas([]);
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
        setGrowthIcps([]);
        setGrowthLeads([]);
        setGrowthArtifacts([]);
        setGrowthPersonas([]);
        setGrowthExperiments([]);
        setGrowthPlaybooks([]);
        setGrowthProjects([]);
        setGrowthTopics([]);
        setSelectedGrowthProjectId(null);
        setError('Select a business profile to view worker status.');
        return;
      }

      const [activity, signals, icps, leads, artifacts, personas, projects, experiments, activePlaybooksRows, archivedPlaybookRows] = await Promise.all([
        fetchGrowthWorkerActivity({ businessProfileId: selectedProfileId }),
        fetchGrowthSignalsPage({ stage: 'signal', limit: 30, offset: 0, businessProfileId: selectedProfileId }),
        fetchGrowthIcps({ activeOnly: true, businessProfileId: selectedProfileId }).catch(() => []),
        fetchGrowthLeadsPage({ limit: 30, offset: 0, businessProfileId: selectedProfileId }),
        fetchGrowthArtifacts({ businessProfileId: selectedProfileId }).catch(() => []),
        fetchGrowthPersonas({ includeDefaults: true, businessProfileId: selectedProfileId }).catch(() => []),
        fetchGrowthProjects({ activeOnly: true, businessProfileId: selectedProfileId }),
        fetchGrowthExperiments({ businessProfileId: selectedProfileId }).catch(() => []),
        fetchGrowthPlaybooks({ status: 'active', businessProfileId: selectedProfileId }).catch(() => []),
        fetchGrowthPlaybooks({ status: 'archived', businessProfileId: selectedProfileId }).catch(() => []),
      ]);
      const scopedSignals = filterGrowthRowsByProfile(signals || [], selectedProfileId);
      const scopedIcps = filterGrowthRowsByProfile(icps || [], selectedProfileId);
      const scopedLeads = filterGrowthRowsByProfile(leads || [], selectedProfileId);
      setGrowth(activity);
      setGrowthSignals(scopedSignals);
      setGrowthIcps(scopedIcps);
      setGrowthLeads(scopedLeads);
      setGrowthArtifacts(artifacts || []);
      setGrowthPersonas(personas || []);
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
        setGrowthIcps([]);
        setGrowthLeads([]);
        setGrowthArtifacts([]);
        setGrowthPersonas([]);
        setGrowthExperiments([]);
        setGrowthPlaybooks([]);
        setGrowthProjects([]);
        setGrowthTopics([]);
        setSelectedGrowthProjectId(null);
        setError('Select a business profile to view worker status.');
        return;
      }

      const rows = await fetchAllTasks({ businessProfileId: selectedProfileId, pageSize: 200 });
      setEngineeringTasks(rows.filter((task) => matchesOpsDomain(task, 'engineering')));
      setResearch(null);
      setBookkeeper(null);
      setIngestion(null);
      setGrowth(null);
      setGrowthSignals([]);
      setGrowthIcps([]);
      setGrowthLeads([]);
      setGrowthArtifacts([]);
      setGrowthPersonas([]);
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
      setGrowthIcps([]);
      setGrowthLeads([]);
      setGrowthArtifacts([]);
      setGrowthPersonas([]);
      setGrowthExperiments([]);
      setGrowthPlaybooks([]);
      setGrowthProjects([]);
      setGrowthTopics([]);
      setSelectedGrowthProjectId(null);
      setError('Select a business profile to view worker status.');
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
    setGrowthIcps([]);
    setGrowthLeads([]);
    setGrowthArtifacts([]);
    setGrowthPersonas([]);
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
      setError(err?.message || 'Failed to load worker status');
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
      setError(err?.message || 'Failed to refresh worker status');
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

  const selectedGrowthTopic = useMemo(
    () => growthTopics.find((topic) => topic.id === selectedGrowthTopicId) || null,
    [growthTopics, selectedGrowthTopicId]
  );

  useEffect(() => {
    if (opsDomain !== 'growth' || growthTopics.length === 0) {
      setSelectedGrowthTopicId(null);
      return;
    }
    setSelectedGrowthTopicId((current) => {
      if (current && growthTopics.some((topic) => topic.id === current)) return current;
      return growthTopics[0]?.id || null;
    });
  }, [growthTopics, opsDomain]);

  useEffect(() => {
    setExpandedExperimentHypotheses((previous) => {
      const next: Record<string, boolean> = {};
      for (const experiment of growthExperiments) {
        if (previous[experiment.id]) {
          next[experiment.id] = true;
        }
      }
      return next;
    });
  }, [growthExperiments]);

  const selectedExperimentModalData = useMemo(() => {
    if (!resultsExperiment) return null;

    const response = (resultsPayload || {}) as Record<string, any>;
    const results = (
      (response.results && typeof response.results === 'object' ? response.results : null)
      || (resultsExperiment.results && typeof resultsExperiment.results === 'object' ? resultsExperiment.results : null)
      || {}
    ) as Record<string, any>;
    const rawResults = (
      (response.raw_results && typeof response.raw_results === 'object' ? response.raw_results : null)
      || ((resultsExperiment as any).raw_results && typeof (resultsExperiment as any).raw_results === 'object'
        ? (resultsExperiment as any).raw_results
        : null)
      || {}
    ) as Record<string, any>;
    const aggregate = (
      (rawResults.aggregate && typeof rawResults.aggregate === 'object' ? rawResults.aggregate : null)
      || (results.aggregate && typeof results.aggregate === 'object' ? results.aggregate : null)
      || results
      || {}
    ) as Record<string, any>;

    const total =
      Number(results.total) ||
      Number(results.total_interactions) ||
      Number(aggregate.total_reactions) ||
      Number(aggregate.total_simulations) ||
      0;
    const positive =
      Number(results.positive) ||
      Number(results.positive_responses) ||
      (typeof aggregate.like_rate === 'number' ? Math.round(aggregate.like_rate * total) : 0);
    const negative =
      Number(results.negative) ||
      Number(results.negative_responses) ||
      (typeof aggregate.dislike_rate === 'number' ? Math.round(aggregate.dislike_rate * total) : 0);
    const confidenceRaw =
      Number(results.confidence) ||
      Number(results.confidence_score) ||
      Number(aggregate.average_score) ||
      0;
    const confidencePct = Math.round((confidenceRaw > 1 ? confidenceRaw / 10 : confidenceRaw) * 100);

    const insights = Array.isArray(rawResults.insights)
      ? rawResults.insights.map((value: unknown) => String(value)).filter(Boolean)
      : Array.isArray(results.insights)
        ? results.insights.map((value: unknown) => String(value)).filter(Boolean)
        : Array.isArray(results.key_insights)
          ? results.key_insights.map((value: unknown) => String(value)).filter(Boolean)
          : [];
    const interviews = Array.isArray(rawResults.interview_responses)
      ? rawResults.interview_responses
          .filter((item: unknown) => item && typeof item === 'object')
          .map((item: any) => ({
            personaType: String(item.persona_type || ''),
            personaName: String(item.persona_name || ''),
            platform: String(item.platform || ''),
            region: String(item.region || ''),
            response: String(item.response || ''),
          }))
      : [];
    const topObjectionsData = Array.isArray(aggregate.top_objections)
      ? aggregate.top_objections
      : [];
    const topObjections = topObjectionsData
      .map((item: any) => {
        if (!item || typeof item !== 'object') return null;
        const text = String(item.text || '').trim();
        if (!text) return null;
        const count = Number(item.count || 0);
        return { text, count };
      })
      .filter(Boolean) as Array<{ text: string; count: number }>;
    const topObjectionLabels = topObjections
      .map((item) => (item.count > 0 ? `${item.text} (${item.count}x)` : item.text))
      .filter(Boolean);
    const resonantElements = Array.isArray(aggregate.resonant_elements)
      ? aggregate.resonant_elements
          .map((item: any) => {
            if (!item || typeof item !== 'object') return null;
            const text = String(item.text || '').trim();
            if (!text) return null;
            const count = Number(item.count || 0);
            return { text, count };
          })
          .filter(Boolean) as Array<{ text: string; count: number }>
      : [];

    const config = (resultsExperiment.config || {}) as Record<string, any>;
    const platforms = Array.isArray(config.platforms) ? config.platforms.length : 0;
    const regions = Array.isArray(config.regions) ? config.regions.length : 0;
    const rounds = Number(config.rounds || 0);
    const personas = Number(config.num_personas || 0);
    const mode = String(config.simulation_mode || 'manual');
    const status = String(response.status || resultsExperiment.status || 'draft');
    const hypothesis = resultsExperiment.hypothesis || resultsExperiment.description || 'No hypothesis provided';
    const byPlatform = (
      (rawResults.by_platform && typeof rawResults.by_platform === 'object' ? rawResults.by_platform : null)
      || (results.by_platform && typeof results.by_platform === 'object' ? results.by_platform : null)
      || {}
    ) as Record<string, any>;
    const byRegion = (
      (rawResults.by_region && typeof rawResults.by_region === 'object' ? rawResults.by_region : null)
      || (results.by_region && typeof results.by_region === 'object' ? results.by_region : null)
      || {}
    ) as Record<string, any>;
    const byPersonaType = (
      (rawResults.by_persona_type && typeof rawResults.by_persona_type === 'object' ? rawResults.by_persona_type : null)
      || (results.by_persona_type && typeof results.by_persona_type === 'object' ? results.by_persona_type : null)
      || {}
    ) as Record<string, any>;
    const artifactScores = (rawResults.artifact_scores && typeof rawResults.artifact_scores === 'object'
      ? rawResults.artifact_scores
      : {}) as Record<string, any>;
    const playbookScores = (rawResults.playbook_scores && typeof rawResults.playbook_scores === 'object'
      ? rawResults.playbook_scores
      : {}) as Record<string, any>;
    const societySnapshot = (
      (rawResults.society_snapshot && typeof rawResults.society_snapshot === 'object' ? rawResults.society_snapshot : null)
      || (results.society_snapshot && typeof results.society_snapshot === 'object' ? results.society_snapshot : null)
      || {}
    ) as Record<string, any>;
    const leadOutcomes = Array.isArray(rawResults.lead_outcomes)
      ? rawResults.lead_outcomes
      : Array.isArray(results.lead_outcomes)
        ? results.lead_outcomes
        : [];

    return {
      status,
      total,
      positive,
      negative,
      confidencePct,
      insights,
      topObjections: topObjectionLabels,
      topObjectionItems: topObjections,
      resonantElements,
      rounds,
      personas,
      platforms,
      regions,
      mode,
      hypothesis,
      aggregate,
      byPlatform,
      byRegion,
      byPersonaType,
      interviews,
      artifactScores,
      playbookScores,
      societySnapshot,
      leadOutcomes,
    };
  }, [resultsExperiment, resultsPayload]);

  const selectedExperimentArtifactCount = experimentForm.artifactIds.length;

  const isEditingExperiment = Boolean(editingExperimentId);

  const openCreateExperimentModal = useCallback(() => {
    setEditingExperimentId(null);
    setExperimentForm({
      ...DEFAULT_EXPERIMENT_FORM,
      artifactIds: [],
      personaIds: [],
      platforms: [...DEFAULT_EXPERIMENT_FORM.platforms],
      regions: [...DEFAULT_EXPERIMENT_FORM.regions],
      personaDistribution: {},
      platformWeights: {},
    });
    setExperimentModalOpen(true);
  }, []);

  const openEditExperimentModal = useCallback((experiment: GrowthExperiment) => {
    setEditingExperimentId(experiment.id);
    setExperimentForm(toExperimentFormState(experiment));
    setExperimentModalOpen(true);
  }, []);

  const closeExperimentModal = useCallback(() => {
    setExperimentModalOpen(false);
    setEditingExperimentId(null);
    setSavingExperiment(false);
    setGeneratingExperimentSociety(false);
    setExperimentForm({
      ...DEFAULT_EXPERIMENT_FORM,
      artifactIds: [],
      personaIds: [],
      platforms: [...DEFAULT_EXPERIMENT_FORM.platforms],
      regions: [...DEFAULT_EXPERIMENT_FORM.regions],
      personaDistribution: {},
      platformWeights: {},
    });
  }, []);

  const openLeadModal = useCallback(() => {
    setLeadForm({
      ...DEFAULT_LEAD_FORM,
      icpId: growthIcps[0]?.id || '',
    });
    setLeadModalOpen(true);
  }, [growthIcps]);

  const closeLeadModal = useCallback(() => {
    setLeadModalOpen(false);
    setSavingLead(false);
    setLeadForm(DEFAULT_LEAD_FORM);
  }, []);

  const openIcpModal = useCallback(() => {
    setIcpForm(DEFAULT_ICP_FORM);
    setIcpModalOpen(true);
  }, []);

  const closeIcpModal = useCallback(() => {
    setIcpModalOpen(false);
    setSavingIcp(false);
    setIcpForm(DEFAULT_ICP_FORM);
  }, []);

  const openIcpGenerateModal = useCallback(() => {
    setIcpGenerateForm(DEFAULT_ICP_GENERATE_FORM);
    setIcpGenerateModalOpen(true);
  }, []);

  const closeIcpGenerateModal = useCallback(() => {
    setIcpGenerateModalOpen(false);
    setGeneratingIcp(false);
    setIcpGenerateForm(DEFAULT_ICP_GENERATE_FORM);
  }, []);

  const openPlaybookModal = useCallback(() => {
    setPlaybookForm({
      ...DEFAULT_PLAYBOOK_FORM,
      icpId: growthIcps[0]?.id || '',
    });
    setPlaybookModalOpen(true);
  }, [growthIcps]);

  const closePlaybookModal = useCallback(() => {
    setPlaybookModalOpen(false);
    setSavingPlaybook(false);
    setPlaybookForm(DEFAULT_PLAYBOOK_FORM);
  }, []);

  const openPlaybookGenerateModal = useCallback(() => {
    setPlaybookGenerateForm({
      ...DEFAULT_PLAYBOOK_GENERATE_FORM,
      icpId: growthIcps[0]?.id || '',
    });
    setPlaybookGenerateModalOpen(true);
  }, [growthIcps]);

  const closePlaybookGenerateModal = useCallback(() => {
    setPlaybookGenerateModalOpen(false);
    setGeneratingPlaybook(false);
    setPlaybookGenerateForm(DEFAULT_PLAYBOOK_GENERATE_FORM);
  }, []);

  const toggleExperimentArtifact = useCallback((artifactId: string) => {
    setExperimentForm((prev) => ({
      ...prev,
      artifactIds: prev.artifactIds.includes(artifactId)
        ? prev.artifactIds.filter((id) => id !== artifactId)
        : [...prev.artifactIds, artifactId],
    }));
  }, []);

  const toggleExperimentPersona = useCallback((personaId: string) => {
    setExperimentForm((prev) => ({
      ...prev,
      personaIds: prev.personaIds.includes(personaId)
        ? prev.personaIds.filter((id) => id !== personaId)
        : [...prev.personaIds, personaId],
    }));
  }, []);

  const toggleExperimentPlatform = useCallback((platform: ExperimentPlatform) => {
    setExperimentForm((prev) => ({
      ...prev,
      platforms: prev.platforms.includes(platform)
        ? prev.platforms.filter((value) => value !== platform)
        : [...prev.platforms, platform],
    }));
  }, []);

  const toggleExperimentRegion = useCallback((region: ExperimentRegion) => {
    setExperimentForm((prev) => ({
      ...prev,
      regions: prev.regions.includes(region)
        ? prev.regions.filter((value) => value !== region)
        : [...prev.regions, region],
    }));
  }, []);

  const generateExperimentSociety = useCallback(async () => {
    const name = experimentForm.name.trim();
    if (!name) {
      Alert.alert('Name required', 'Add an experiment name before generating society.');
      return;
    }
    setGeneratingExperimentSociety(true);
    try {
      const generated = await generateGrowthExperimentSociety({
        name,
        description: experimentForm.description.trim() || undefined,
        hypothesis: experimentForm.hypothesis.trim() || undefined,
        artifact_ids: experimentForm.artifactIds,
        persona_ids: experimentForm.personaIds,
        platforms: experimentForm.platforms,
        regions: experimentForm.regions,
      });
      setExperimentForm((prev) => ({
        ...prev,
        societyNodeCount:
          typeof generated.society_node_count === 'number' && generated.society_node_count > 0
            ? generated.society_node_count
            : prev.societyNodeCount,
        personaDistribution:
          generated.persona_distribution && typeof generated.persona_distribution === 'object'
            ? generated.persona_distribution
            : prev.personaDistribution,
        platformWeights:
          generated.platform_weights && typeof generated.platform_weights === 'object'
            ? generated.platform_weights
            : prev.platformWeights,
      }));
      Alert.alert('Society generated', 'Persona mix and platform weights were updated.');
    } catch (err: any) {
      Alert.alert('Generate Society failed', getApiErrorMessage(err, 'Unable to generate society profile'));
    } finally {
      setGeneratingExperimentSociety(false);
    }
  }, [experimentForm]);

  const saveExperiment = useCallback(async () => {
    const name = experimentForm.name.trim();
    const hypothesis = experimentForm.hypothesis.trim();

    if (!name || !hypothesis) {
      Alert.alert('Missing fields', 'Experiment name and hypothesis are required.');
      return;
    }
    if (experimentForm.artifactIds.length === 0) {
      Alert.alert('Artifacts required', 'Select at least one artifact to simulate.');
      return;
    }
    if (experimentForm.platforms.length === 0) {
      Alert.alert('Platforms required', 'Select at least one platform.');
      return;
    }
    if (experimentForm.regions.length === 0) {
      Alert.alert('Regions required', 'Select at least one region.');
      return;
    }

    setSavingExperiment(true);
    try {
      const schedule =
        experimentForm.simulationMode === 'scheduled'
          ? {
              cron: experimentForm.scheduleCron.trim() || undefined,
              interval_minutes: experimentForm.scheduleIntervalMinutes > 0 ? experimentForm.scheduleIntervalMinutes : undefined,
            }
          : null;

      const config = {
        num_personas: Math.max(1, experimentForm.numPersonas),
        rounds: Math.max(1, experimentForm.rounds),
        platforms: experimentForm.platforms,
        regions: experimentForm.regions,
        simulation_mode: experimentForm.simulationMode,
        schedule,
        platform_scan_enabled: experimentForm.platformScanEnabled,
        platform_scan_mode: experimentForm.platformScanMode,
        platform_scan_lookback_days: Math.max(1, experimentForm.platformScanLookbackDays),
        society_node_count: Math.max(20, experimentForm.societyNodeCount),
        persona_distribution: experimentForm.personaDistribution,
        platform_weights: experimentForm.platformWeights,
      };

      const payload = {
        name,
        description: experimentForm.description.trim() || undefined,
        hypothesis,
        artifact_ids: experimentForm.artifactIds,
        persona_ids: experimentForm.personaIds,
        config,
      };

      if (editingExperimentId) {
        await updateGrowthExperiment(editingExperimentId, payload);
      } else {
        await createGrowthExperiment(payload);
      }

      closeExperimentModal();
      await onRefresh();
    } catch (err: any) {
      Alert.alert(
        editingExperimentId ? 'Update Experiment failed' : 'Create Experiment failed',
        getApiErrorMessage(err, editingExperimentId ? 'Unable to update experiment' : 'Unable to create experiment')
      );
    } finally {
      setSavingExperiment(false);
    }
  }, [closeExperimentModal, editingExperimentId, experimentForm, onRefresh]);

  const saveLead = useCallback(async () => {
    if (!selectedProfileId) {
      Alert.alert('Select a business profile', 'Choose a business profile before creating a lead.');
      return;
    }
    if (!leadForm.name.trim() && !leadForm.companyName.trim() && !leadForm.email.trim()) {
      Alert.alert('Lead details required', 'Add at least a lead name, company name, or email.');
      return;
    }

    setSavingLead(true);
    try {
      await createGrowthLead({
        name: leadForm.name.trim() || undefined,
        title: leadForm.title.trim() || undefined,
        company_name: leadForm.companyName.trim() || undefined,
        company_url: leadForm.companyUrl.trim() || undefined,
        email: leadForm.email.trim() || undefined,
        linkedin_url: leadForm.linkedinUrl.trim() || undefined,
        notes: leadForm.notes.trim() || undefined,
        tags: splitMultiValueText(leadForm.tagsText),
        icp_id: leadForm.icpId || undefined,
        businessProfileId: selectedProfileId,
      });
      closeLeadModal();
      await onRefresh();
    } catch (err: any) {
      Alert.alert('Create Lead failed', getApiErrorMessage(err, 'Unable to create lead'));
    } finally {
      setSavingLead(false);
    }
  }, [closeLeadModal, leadForm, onRefresh, selectedProfileId]);

  const saveIcp = useCallback(async () => {
    if (!selectedProfileId) {
      Alert.alert('Select a business profile', 'Choose a business profile before creating an ICP.');
      return;
    }
    if (!icpForm.name.trim()) {
      Alert.alert('ICP name required', 'Add a name for the ICP.');
      return;
    }

    setSavingIcp(true);
    try {
      await createGrowthIcp({
        name: icpForm.name.trim(),
        description: icpForm.description.trim() || undefined,
        industries: splitMultiValueText(icpForm.industriesText),
        company_sizes: splitMultiValueText(icpForm.companySizesText),
        titles: splitMultiValueText(icpForm.titlesText),
        tech_stack: splitMultiValueText(icpForm.techStackText),
        trigger_signals: splitMultiValueText(icpForm.triggerSignalsText),
        regions: splitMultiValueText(icpForm.regionsText),
        businessProfileId: selectedProfileId,
      });
      closeIcpModal();
      await onRefresh();
    } catch (err: any) {
      Alert.alert('Create ICP failed', getApiErrorMessage(err, 'Unable to create ICP'));
    } finally {
      setSavingIcp(false);
    }
  }, [closeIcpModal, icpForm, onRefresh, selectedProfileId]);

  const saveGeneratedIcp = useCallback(async () => {
    if (!selectedProfileId) {
      Alert.alert('Select a business profile', 'Choose a business profile before generating an ICP.');
      return;
    }
    if (!icpGenerateForm.description.trim()) {
      Alert.alert('Description required', 'Describe the target customer before generating an ICP.');
      return;
    }

    setGeneratingIcp(true);
    try {
      await generateGrowthIcp({
        description: icpGenerateForm.description.trim(),
        product_context: icpGenerateForm.productContext.trim() || undefined,
        industry_focus: icpGenerateForm.industryFocus.trim() || undefined,
        businessProfileId: selectedProfileId,
      });
      closeIcpGenerateModal();
      await onRefresh();
    } catch (err: any) {
      Alert.alert('Generate ICP failed', getApiErrorMessage(err, 'Unable to generate ICP'));
    } finally {
      setGeneratingIcp(false);
    }
  }, [closeIcpGenerateModal, icpGenerateForm, onRefresh, selectedProfileId]);

  const savePlaybook = useCallback(async () => {
    if (!selectedProfileId) {
      Alert.alert('Select a business profile', 'Choose a business profile before creating a playbook.');
      return;
    }
    if (!playbookForm.name.trim()) {
      Alert.alert('Playbook name required', 'Add a name for the playbook.');
      return;
    }

    setSavingPlaybook(true);
    try {
      await createGrowthPlaybook({
        name: playbookForm.name.trim(),
        description: playbookForm.description.trim() || undefined,
        icp_id: playbookForm.icpId || undefined,
        positioning_statement: playbookForm.positioningStatement.trim() || undefined,
        tagline: playbookForm.tagline.trim() || undefined,
        value_props: parseValueProps(playbookForm.valuePropsText),
        objection_handlers: parseObjectionHandlers(playbookForm.objectionHandlersText),
        proof_points: parseProofPoints(playbookForm.proofPointsText),
        discovery_questions: splitMultiValueText(playbookForm.discoveryQuestionsText),
        businessProfileId: selectedProfileId,
      });
      setPlaybookViewMode('active');
      closePlaybookModal();
      await onRefresh();
    } catch (err: any) {
      Alert.alert('Create Playbook failed', getApiErrorMessage(err, 'Unable to create playbook'));
    } finally {
      setSavingPlaybook(false);
    }
  }, [closePlaybookModal, onRefresh, playbookForm, selectedProfileId]);

  const saveGeneratedPlaybook = useCallback(async () => {
    if (!selectedProfileId) {
      Alert.alert('Select a business profile', 'Choose a business profile before generating a playbook.');
      return;
    }
    if (!playbookGenerateForm.icpId) {
      Alert.alert('ICP required', 'Select an ICP before generating a playbook.');
      return;
    }

    setGeneratingPlaybook(true);
    try {
      await generateGrowthPlaybook({
        icp_id: playbookGenerateForm.icpId,
        name: playbookGenerateForm.name.trim() || undefined,
        competitors: splitMultiValueText(playbookGenerateForm.competitorsText),
        businessProfileId: selectedProfileId,
      });
      setPlaybookViewMode('active');
      closePlaybookGenerateModal();
      await onRefresh();
    } catch (err: any) {
      Alert.alert('Generate Playbook failed', getApiErrorMessage(err, 'Unable to generate playbook'));
    } finally {
      setGeneratingPlaybook(false);
    }
  }, [closePlaybookGenerateModal, onRefresh, playbookGenerateForm, selectedProfileId]);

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
    const topicToRun = selectedGrowthTopicId && growthTopics.some((topic) => topic.id === selectedGrowthTopicId)
      ? selectedGrowthTopicId
      : growthTopics[0]?.id;
    if (!topicToRun) {
      Alert.alert('No topic selected', 'Select at least one topic before running Growth Radar.');
      return;
    }
    setRunningRadar(true);
    try {
      await runGrowthRadar({
        topic_ids: [topicToRun],
        business_profile_id: selectedProfileId,
      });
      await onRefresh();
    } catch (err: any) {
      const message = typeof err?.message === 'string' ? err.message : 'Unable to run radar';
      Alert.alert('Run Radar failed', message);
    } finally {
      setRunningRadar(false);
    }
  }, [growthTopics, onRefresh, selectedGrowthTopicId, selectedProfileId]);

  const runExperimentNow = useCallback(async (experimentId: string) => {
    if (!selectedProfileId) {
      Alert.alert('Select a business profile', 'Choose a business profile before running an experiment.');
      return;
    }
    setRunningExperimentId(experimentId);
    try {
      await runGrowthExperiment({
        experimentId,
        businessProfileId: selectedProfileId,
      });
      await onRefresh();
    } catch (err: any) {
      const message = typeof err?.message === 'string' ? err.message : 'Unable to run experiment';
      Alert.alert('Run Experiment failed', message);
    } finally {
      setRunningExperimentId((current) => (current === experimentId ? null : current));
    }
  }, [onRefresh, selectedProfileId]);

  const toggleExperimentHypothesisExpansion = useCallback((experimentId: string) => {
    setExpandedExperimentHypotheses((previous) => ({
      ...previous,
      [experimentId]: !previous[experimentId],
    }));
  }, []);

  const openExperimentResults = useCallback(async (experiment: GrowthExperiment) => {
    setResultsExperiment(experiment);
    setResultsTab('overview');
    setResultsHypothesisExpanded(false);
    setResultsPayload(null);
    setResultsError(null);
    setResultsLoading(true);
    try {
      const payload = await fetchGrowthExperimentResults(experiment.id);
      setResultsPayload(payload);
    } catch (err: any) {
      const message = typeof err?.message === 'string' ? err.message : 'Unable to load experiment results';
      setResultsError(message);
    } finally {
      setResultsLoading(false);
    }
  }, []);

  const closeExperimentResults = useCallback(() => {
    setResultsExperiment(null);
    setResultsTab('overview');
    setResultsHypothesisExpanded(false);
    setResultsPayload(null);
    setResultsError(null);
    setResultsLoading(false);
  }, []);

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
                  {selectedGrowthTopic ? (
                    <Text style={styles.readyText}>Selected topic: {selectedGrowthTopic.name}</Text>
                  ) : null}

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
                      {filteredGrowthTopics.map((topic) => {
                        const active = topic.id === selectedGrowthTopicId;
                        return (
                          <TouchableOpacity
                            key={topic.id}
                            style={[styles.topicChip, active && styles.topicChipActive]}
                            onPress={() => setSelectedGrowthTopicId(topic.id)}
                            accessibilityRole="button"
                          >
                            <Text style={[styles.topicChipText, active && styles.topicChipTextActive]} numberOfLines={1}>
                              {topic.name}
                              {Number(topic.signal_count || 0) > 0 ? ` (${topic.signal_count})` : ''}
                            </Text>
                          </TouchableOpacity>
                        );
                      })}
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
                      <ScrollView
                        style={styles.signalsList}
                        contentContainerStyle={styles.signalsListContent}
                        showsVerticalScrollIndicator
                        nestedScrollEnabled
                      >
                        {growthSignals.map((signal, index) => (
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
                        ))}
                      </ScrollView>
                    )}
                  </View>
                </View>
              ) : null}

              {growthWorkerEnabled && growthTab === 'market_sim' ? (
                <View style={styles.growthPanel}>
                  <Text style={styles.growthPanelTitle}>Experiment Lab</Text>
                  <Text style={styles.growthPanelSub}>Run multi-agent simulations to test messaging</Text>

                  <TouchableOpacity
                    style={styles.darkButton}
                    onPress={openCreateExperimentModal}
                  >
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
                      const aggregate = (results as Record<string, any>).aggregate || {};

                      const personas = Number(config.num_personas || 0);
                      const platforms = Array.isArray(config.platforms) ? config.platforms.length : 0;
                      const regions = Array.isArray(config.regions) ? config.regions.length : 0;
                      const rounds = Number(config.rounds || 0);
                      const total =
                        Number((results as Record<string, any>).total) ||
                        Number((results as Record<string, any>).total_interactions) ||
                        Number(aggregate.total_reactions) ||
                        Number(aggregate.total_simulations) ||
                        0;
                      const positive =
                        Number((results as Record<string, any>).positive) ||
                        Number((results as Record<string, any>).positive_responses) ||
                        (typeof aggregate.like_rate === 'number' ? Math.round(aggregate.like_rate * total) : 0);
                      const negative =
                        Number((results as Record<string, any>).negative) ||
                        Number((results as Record<string, any>).negative_responses) ||
                        (typeof aggregate.dislike_rate === 'number' ? Math.round(aggregate.dislike_rate * total) : 0);
                      const confidenceRaw =
                        Number((results as Record<string, any>).confidence) ||
                        Number((results as Record<string, any>).confidence_score) ||
                        Number(aggregate.average_score) ||
                        0;
                      const confidence = confidenceRaw > 1 ? confidenceRaw / 10 : confidenceRaw;

                      const experimentIsRunning = status === 'running' || runningExperimentId === experiment.id;
                      const hypothesisSource = String(
                        experiment.hypothesis || experiment.description || 'No hypothesis provided'
                      );
                      const isHypothesisExpanded = Boolean(expandedExperimentHypotheses[experiment.id]);
                      const hypothesisPreview = getHypothesisPreview(
                        hypothesisSource,
                        EXPERIMENT_HYPOTHESIS_PREVIEW_CHARS
                      );
                      const hypothesisDisplay = isHypothesisExpanded
                        ? hypothesisPreview.normalized || hypothesisSource
                        : hypothesisPreview.text || hypothesisSource;

                      return (
                        <View key={experiment.id} style={styles.experimentCard}>
                          <View style={styles.experimentHeader}>
                            <View style={styles.experimentTitleWrap}>
                              <Text
                                style={styles.experimentTitle}
                                numberOfLines={1}
                                ellipsizeMode="tail"
                              >
                                {experiment.name || 'Untitled Experiment'}
                              </Text>
                            </View>
                            <View style={styles.experimentHeaderActions}>
                              <View style={badgeStyle}>
                                <Text style={badgeTextStyle}>{statusLabel}</Text>
                              </View>
                              {status !== 'running' ? (
                                <>
                                  <TouchableOpacity
                                    style={styles.experimentEditButton}
                                    onPress={() => openEditExperimentModal(experiment)}
                                  >
                                    <Text style={styles.experimentEditButtonText}>Edit</Text>
                                  </TouchableOpacity>
                                  <TouchableOpacity
                                    style={[styles.experimentRunButton, experimentIsRunning && styles.experimentRunButtonDisabled]}
                                    onPress={() => void runExperimentNow(experiment.id)}
                                    disabled={experimentIsRunning}
                                  >
                                    <Text style={styles.experimentRunButtonText}>
                                      {experimentIsRunning ? 'Running...' : 'Run'}
                                    </Text>
                                  </TouchableOpacity>
                                </>
                              ) : null}
                            </View>
                          </View>
                          <Text style={styles.experimentDesc}>
                            {hypothesisDisplay}
                          </Text>
                          {hypothesisPreview.truncated ? (
                            <TouchableOpacity
                              style={styles.experimentDescToggle}
                              onPress={() => toggleExperimentHypothesisExpansion(experiment.id)}
                            >
                              <Text style={styles.experimentDescToggleText}>
                                {isHypothesisExpanded ? 'Collapse' : 'Expand'}
                              </Text>
                            </TouchableOpacity>
                          ) : null}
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
                            <TouchableOpacity onPress={() => void openExperimentResults(experiment)}>
                              <Text style={styles.experimentFooterAction}>View Results</Text>
                            </TouchableOpacity>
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

                  <TouchableOpacity style={styles.darkButton} onPress={openLeadModal}>
                    <Icon name="plus" size={14} color={colors.primaryForeground} />
                    <Text style={styles.darkButtonText}>Add Lead</Text>
                  </TouchableOpacity>

                  <View style={styles.leadIcpCard}>
                    <View style={styles.leadIcpHeader}>
                      <Text style={styles.leadIcpTitle}>Ideal Customer Profiles</Text>
                      <View style={styles.leadIcpActions}>
                        <TouchableOpacity style={styles.generateAiButton} onPress={openIcpGenerateModal}>
                          <Icon name="zap" size={12} color={colors.primaryForeground} />
                          <Text style={styles.generateAiText}>Generate with AI</Text>
                        </TouchableOpacity>
                        <TouchableOpacity onPress={openIcpModal}>
                          <Text style={styles.manualText}>+ Manual</Text>
                        </TouchableOpacity>
                      </View>
                    </View>
                    <View style={styles.leadSummaryRow}>
                      <View style={styles.leadSummaryCard}>
                        <Text style={styles.leadSummaryTitle}>All Leads</Text>
                        <Text style={styles.leadSummaryValue}>{growthLeads.length}</Text>
                      </View>
                      <View style={styles.leadSummaryCard}>
                        <Text style={styles.leadSummaryTitle}>ICPs</Text>
                        <Text style={styles.leadSummaryValue}>{growthIcps.length}</Text>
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
                        {(growthIcps[0]?.name || growthLeads[0]?.company_name || 'Mid-Market B2B Finance').slice(0, 28)}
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

                  <TouchableOpacity style={styles.gradientButton} onPress={openPlaybookGenerateModal}>
                    <Text style={styles.gradientButtonText}>Generate with AI</Text>
                  </TouchableOpacity>

                  <TouchableOpacity style={styles.darkButton} onPress={openPlaybookModal}>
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

      <Modal
        visible={experimentModalOpen}
        transparent
        animationType="fade"
        onRequestClose={closeExperimentModal}
      >
        <View style={styles.modalRoot}>
          <View style={styles.modalBackdropDismiss} />
          <KeyboardAvoidingView
            behavior={Platform.OS === 'ios' ? 'padding' : undefined}
            style={styles.modalKeyboardWrap}
          >
          <View style={[styles.modalCard, styles.experimentModalCard]}>
            <View style={styles.modalHeader}>
              <Text style={styles.modalTitle}>{isEditingExperiment ? 'Edit Experiment' : 'Create New Experiment'}</Text>
              <TouchableOpacity style={styles.modalCloseButton} onPress={closeExperimentModal}>
                <Icon name="x" size={16} color={colors.mutedForeground} />
              </TouchableOpacity>
            </View>
            <ScrollView
              style={styles.experimentFormScroll}
              contentContainerStyle={styles.experimentFormScrollContent}
              showsVerticalScrollIndicator={false}
              keyboardShouldPersistTaps="handled"
              keyboardDismissMode={Platform.OS === 'ios' ? 'interactive' : 'on-drag'}
            >
              <Text style={styles.modalFieldLabel}>Experiment Name *</Text>
              <TextInput
                value={experimentForm.name}
                onChangeText={(value) => setExperimentForm((prev) => ({ ...prev, name: value }))}
                placeholder="Pain-point messaging test - Feb 2026"
                placeholderTextColor={colors.mutedForeground}
                style={styles.modalInput}
              />

              <Text style={styles.modalFieldLabel}>Description</Text>
              <TextInput
                value={experimentForm.description}
                onChangeText={(value) => setExperimentForm((prev) => ({ ...prev, description: value }))}
                placeholder="Optional context for this experiment"
                placeholderTextColor={colors.mutedForeground}
                style={[styles.modalInput, styles.modalInputMultiline]}
                multiline
              />

              <Text style={styles.modalFieldLabel}>Hypothesis *</Text>
              <TextInput
                value={experimentForm.hypothesis}
                onChangeText={(value) => setExperimentForm((prev) => ({ ...prev, hypothesis: value }))}
                placeholder="Pain-point messaging will generate 2x more responses"
                placeholderTextColor={colors.mutedForeground}
                style={[styles.modalInput, styles.modalInputMultiline]}
                multiline
              />

              <View style={styles.modalTwoColumnRow}>
                <View style={styles.modalFieldColumn}>
                  <Text style={styles.modalFieldLabel}>Simulation Mode</Text>
                  <View style={styles.modalChipWrap}>
                    <TouchableOpacity
                      style={[styles.modalChip, experimentForm.simulationMode === 'manual' && styles.modalChipActive]}
                      onPress={() => setExperimentForm((prev) => ({ ...prev, simulationMode: 'manual' }))}
                    >
                      <Text style={[styles.modalChipText, experimentForm.simulationMode === 'manual' && styles.modalChipTextActive]}>
                        Manual
                      </Text>
                    </TouchableOpacity>
                    <TouchableOpacity
                      style={[styles.modalChip, experimentForm.simulationMode === 'scheduled' && styles.modalChipActive]}
                      onPress={() => setExperimentForm((prev) => ({ ...prev, simulationMode: 'scheduled' }))}
                    >
                      <Text style={[styles.modalChipText, experimentForm.simulationMode === 'scheduled' && styles.modalChipTextActive]}>
                        Scheduled
                      </Text>
                    </TouchableOpacity>
                  </View>
                </View>
                <View style={styles.modalFieldColumn}>
                  <Text style={styles.modalFieldLabel}>Schedule</Text>
                  <View style={styles.modalScheduleInputs}>
                    <TextInput
                      value={experimentForm.scheduleCron}
                      onChangeText={(value) => setExperimentForm((prev) => ({ ...prev, scheduleCron: value }))}
                      placeholder="Cron (e.g. 0 9 * * 1)"
                      placeholderTextColor={colors.mutedForeground}
                      editable={experimentForm.simulationMode === 'scheduled'}
                      style={[styles.modalInput, styles.modalInputSmall, experimentForm.simulationMode !== 'scheduled' && styles.modalInputDisabled]}
                    />
                    <TextInput
                      value={experimentForm.scheduleIntervalMinutes > 0 ? String(experimentForm.scheduleIntervalMinutes) : ''}
                      onChangeText={(value) =>
                        setExperimentForm((prev) => ({
                          ...prev,
                          scheduleIntervalMinutes: Number(value.replace(/[^0-9]/g, '')) || 0,
                        }))
                      }
                      placeholder="Interval (min)"
                      placeholderTextColor={colors.mutedForeground}
                      keyboardType="number-pad"
                      editable={experimentForm.simulationMode === 'scheduled'}
                      style={[styles.modalInput, styles.modalInputSmall, experimentForm.simulationMode !== 'scheduled' && styles.modalInputDisabled]}
                    />
                  </View>
                  <Text style={styles.modalHintText}>Use cron or interval minutes for scheduled runs.</Text>
                </View>
              </View>

              <View style={styles.modalTwoColumnRow}>
                <View style={styles.modalFieldColumn}>
                  <Text style={styles.modalFieldLabel}>Platform Scan</Text>
                  <View style={styles.modalChipWrap}>
                    <TouchableOpacity
                      style={[styles.modalChip, experimentForm.platformScanEnabled && styles.modalChipActive]}
                      onPress={() => setExperimentForm((prev) => ({ ...prev, platformScanEnabled: true }))}
                    >
                      <Text style={[styles.modalChipText, experimentForm.platformScanEnabled && styles.modalChipTextActive]}>
                        Enabled
                      </Text>
                    </TouchableOpacity>
                    <TouchableOpacity
                      style={[styles.modalChip, !experimentForm.platformScanEnabled && styles.modalChipActive]}
                      onPress={() => setExperimentForm((prev) => ({ ...prev, platformScanEnabled: false }))}
                    >
                      <Text style={[styles.modalChipText, !experimentForm.platformScanEnabled && styles.modalChipTextActive]}>
                        Disabled
                      </Text>
                    </TouchableOpacity>
                  </View>
                  <View style={styles.modalChipWrap}>
                    <TouchableOpacity
                      style={[
                        styles.modalChip,
                        experimentForm.platformScanMode === 'signals_db' && experimentForm.platformScanEnabled && styles.modalChipActive,
                        !experimentForm.platformScanEnabled && styles.modalChipDisabled,
                      ]}
                      onPress={() => setExperimentForm((prev) => ({ ...prev, platformScanMode: 'signals_db' }))}
                      disabled={!experimentForm.platformScanEnabled}
                    >
                      <Text
                        style={[
                          styles.modalChipText,
                          experimentForm.platformScanMode === 'signals_db' && experimentForm.platformScanEnabled && styles.modalChipTextActive,
                        ]}
                      >
                        Signals DB
                      </Text>
                    </TouchableOpacity>
                    <TouchableOpacity
                      style={[
                        styles.modalChip,
                        experimentForm.platformScanMode === 'browser' && experimentForm.platformScanEnabled && styles.modalChipActive,
                        !experimentForm.platformScanEnabled && styles.modalChipDisabled,
                      ]}
                      onPress={() => setExperimentForm((prev) => ({ ...prev, platformScanMode: 'browser' }))}
                      disabled={!experimentForm.platformScanEnabled}
                    >
                      <Text
                        style={[
                          styles.modalChipText,
                          experimentForm.platformScanMode === 'browser' && experimentForm.platformScanEnabled && styles.modalChipTextActive,
                        ]}
                      >
                        Browser Scan
                      </Text>
                    </TouchableOpacity>
                    <TextInput
                      value={String(experimentForm.platformScanLookbackDays)}
                      onChangeText={(value) =>
                        setExperimentForm((prev) => ({
                          ...prev,
                          platformScanLookbackDays: Number(value.replace(/[^0-9]/g, '')) || 30,
                        }))
                      }
                      placeholder="30"
                      placeholderTextColor={colors.mutedForeground}
                      keyboardType="number-pad"
                      editable={experimentForm.platformScanEnabled && experimentForm.platformScanMode === 'signals_db'}
                      style={[
                        styles.modalInput,
                        styles.modalInputLookback,
                        (!experimentForm.platformScanEnabled || experimentForm.platformScanMode !== 'signals_db') && styles.modalInputDisabled,
                      ]}
                    />
                  </View>
                  <Text style={styles.modalHintText}>Use signals data or run a live browser scan.</Text>
                </View>
                <View style={styles.modalFieldColumn}>
                  <Text style={styles.modalFieldLabel}>Society Size</Text>
                  <TextInput
                    value={String(experimentForm.societyNodeCount)}
                    onChangeText={(value) =>
                      setExperimentForm((prev) => ({
                        ...prev,
                        societyNodeCount: Number(value.replace(/[^0-9]/g, '')) || 120,
                      }))
                    }
                    placeholder="120"
                    placeholderTextColor={colors.mutedForeground}
                    keyboardType="number-pad"
                    style={[styles.modalInput, styles.modalInputCompactNumber]}
                  />
                  <Text style={styles.modalHintText}>Nodes shown in society visualization.</Text>
                </View>
              </View>

              <Text style={styles.modalFieldLabel}>Society Builder</Text>
              <View style={styles.modalBuilderRow}>
                <TouchableOpacity
                  style={[styles.darkButton, generatingExperimentSociety && styles.darkButtonDisabled]}
                  onPress={() => void generateExperimentSociety()}
                  disabled={generatingExperimentSociety}
                >
                  <Text style={styles.darkButtonText}>
                    {generatingExperimentSociety ? 'Generating…' : 'Generate with AI'}
                  </Text>
                </TouchableOpacity>
                <Text style={styles.modalBuilderHint}>
                  Uses selected growth data to infer persona and platform weights.
                </Text>
              </View>

              <Text style={styles.modalFieldLabel}>Artifacts to Simulate *</Text>
              <View style={styles.modalChipWrap}>
                {growthArtifacts.map((artifact) => {
                  const active = experimentForm.artifactIds.includes(artifact.id);
                  return (
                    <TouchableOpacity
                      key={artifact.id}
                      style={[styles.modalChip, active && styles.modalChipActive]}
                      onPress={() => toggleExperimentArtifact(artifact.id)}
                    >
                      <Text style={[styles.modalChipText, active && styles.modalChipTextActive]}>{artifact.name}</Text>
                    </TouchableOpacity>
                  );
                })}
              </View>
              {growthArtifacts.length === 0 ? (
                <Text style={styles.modalHintText}>No artifacts available yet.</Text>
              ) : (
                <Text style={styles.modalHintText}>
                  Selected {selectedExperimentArtifactCount} artifact{selectedExperimentArtifactCount === 1 ? '' : 's'}.
                </Text>
              )}

              <Text style={styles.modalFieldLabel}>Personas to Simulate</Text>
              <View style={styles.modalChipWrap}>
                {growthPersonas.map((persona) => {
                  const active = experimentForm.personaIds.includes(persona.id);
                  return (
                    <TouchableOpacity
                      key={persona.id}
                      style={[styles.modalChip, active && styles.modalChipActive]}
                      onPress={() => toggleExperimentPersona(persona.id)}
                    >
                      <Text style={[styles.modalChipText, active && styles.modalChipTextActive]}>{persona.name}</Text>
                    </TouchableOpacity>
                  );
                })}
              </View>
              {growthPersonas.length === 0 ? <Text style={styles.modalHintText}>No personas available. Create some first.</Text> : null}

              <Text style={styles.modalFieldLabel}>Platforms</Text>
              <View style={styles.modalChipWrap}>
                {EXPERIMENT_PLATFORM_OPTIONS.map((platform) => {
                  const active = experimentForm.platforms.includes(platform.id);
                  return (
                    <TouchableOpacity
                      key={platform.id}
                      style={[styles.modalChip, active && styles.modalChipActive]}
                      onPress={() => toggleExperimentPlatform(platform.id)}
                    >
                      <Text style={[styles.modalChipText, active && styles.modalChipTextActive]}>
                        {platform.icon} {platform.label}
                      </Text>
                    </TouchableOpacity>
                  );
                })}
              </View>

              <Text style={styles.modalFieldLabel}>Regions</Text>
              <View style={styles.modalChipWrap}>
                {EXPERIMENT_REGION_OPTIONS.map((region) => {
                  const active = experimentForm.regions.includes(region.id);
                  return (
                    <TouchableOpacity
                      key={region.id}
                      style={[styles.modalChip, active && styles.modalChipActive]}
                      onPress={() => toggleExperimentRegion(region.id)}
                    >
                      <Text style={[styles.modalChipText, active && styles.modalChipTextActive]}>{region.label}</Text>
                    </TouchableOpacity>
                  );
                })}
              </View>

              <Text style={styles.modalFieldLabel}>Simulated Personas</Text>
              <TextInput
                value={String(experimentForm.numPersonas)}
                onChangeText={(value) =>
                  setExperimentForm((prev) => ({
                    ...prev,
                    numPersonas: Number(value.replace(/[^0-9]/g, '')) || 50,
                  }))
                }
                placeholder="50"
                placeholderTextColor={colors.mutedForeground}
                keyboardType="number-pad"
                style={[styles.modalInput, styles.modalInputCompactNumber]}
              />

              <Text style={styles.modalFieldLabel}>Simulation Rounds</Text>
              <TextInput
                value={String(experimentForm.rounds)}
                onChangeText={(value) =>
                  setExperimentForm((prev) => ({
                    ...prev,
                    rounds: Number(value.replace(/[^0-9]/g, '')) || 5,
                  }))
                }
                placeholder="5"
                placeholderTextColor={colors.mutedForeground}
                keyboardType="number-pad"
                style={[styles.modalInput, styles.modalInputCompactNumber]}
              />
            </ScrollView>
            <View style={styles.modalFooter}>
              <TouchableOpacity style={styles.modalSecondaryButton} onPress={closeExperimentModal}>
                <Text style={styles.modalSecondaryText}>Cancel</Text>
              </TouchableOpacity>
              <TouchableOpacity
                style={[
                  styles.modalPrimaryButton,
                  (savingExperiment || selectedExperimentArtifactCount === 0 || !experimentForm.name.trim() || !experimentForm.hypothesis.trim()) &&
                    styles.modalPrimaryButtonDisabled,
                ]}
                onPress={() => void saveExperiment()}
                disabled={savingExperiment || selectedExperimentArtifactCount === 0 || !experimentForm.name.trim() || !experimentForm.hypothesis.trim()}
              >
                <Text style={styles.modalPrimaryText}>
                  {savingExperiment ? 'Saving…' : isEditingExperiment ? 'Save Changes' : 'Create Experiment'}
                </Text>
              </TouchableOpacity>
            </View>
          </View>
          </KeyboardAvoidingView>
        </View>
      </Modal>

      <Modal visible={leadModalOpen} transparent animationType="fade" onRequestClose={closeLeadModal}>
        <View style={styles.modalRoot}>
          <View style={styles.modalBackdropDismiss} />
          <KeyboardAvoidingView
            behavior={Platform.OS === 'ios' ? 'padding' : undefined}
            style={styles.modalKeyboardWrap}
          >
            <View style={[styles.modalCard, styles.formModalCard]}>
              <View style={styles.modalHeader}>
                <Text style={styles.modalTitle}>Add Lead</Text>
                <TouchableOpacity style={styles.modalCloseButton} onPress={closeLeadModal}>
                  <Icon name="x" size={16} color={colors.mutedForeground} />
                </TouchableOpacity>
              </View>
              <ScrollView
                style={styles.experimentFormScroll}
                contentContainerStyle={styles.experimentFormScrollContent}
                showsVerticalScrollIndicator={false}
                keyboardShouldPersistTaps="handled"
                keyboardDismissMode={Platform.OS === 'ios' ? 'interactive' : 'on-drag'}
              >
                <Text style={styles.modalFieldLabel}>Lead Name</Text>
                <TextInput
                  value={leadForm.name}
                  onChangeText={(value) => setLeadForm((prev) => ({ ...prev, name: value }))}
                  placeholder="Mike Stevenson"
                  placeholderTextColor={colors.mutedForeground}
                  style={styles.modalInput}
                />

                <Text style={styles.modalFieldLabel}>Title</Text>
                <TextInput
                  value={leadForm.title}
                  onChangeText={(value) => setLeadForm((prev) => ({ ...prev, title: value }))}
                  placeholder="Finance & Operations Director"
                  placeholderTextColor={colors.mutedForeground}
                  style={styles.modalInput}
                />

                <Text style={styles.modalFieldLabel}>Company</Text>
                <TextInput
                  value={leadForm.companyName}
                  onChangeText={(value) => setLeadForm((prev) => ({ ...prev, companyName: value }))}
                  placeholder="Cyb3r Operations"
                  placeholderTextColor={colors.mutedForeground}
                  style={styles.modalInput}
                />

                <Text style={styles.modalFieldLabel}>Company URL</Text>
                <TextInput
                  value={leadForm.companyUrl}
                  onChangeText={(value) => setLeadForm((prev) => ({ ...prev, companyUrl: value }))}
                  placeholder="https://cyb3roperations.com"
                  placeholderTextColor={colors.mutedForeground}
                  style={styles.modalInput}
                  autoCapitalize="none"
                />

                <Text style={styles.modalFieldLabel}>Email</Text>
                <TextInput
                  value={leadForm.email}
                  onChangeText={(value) => setLeadForm((prev) => ({ ...prev, email: value }))}
                  placeholder="mike@company.com"
                  placeholderTextColor={colors.mutedForeground}
                  style={styles.modalInput}
                  autoCapitalize="none"
                  keyboardType="email-address"
                />

                <Text style={styles.modalFieldLabel}>LinkedIn URL</Text>
                <TextInput
                  value={leadForm.linkedinUrl}
                  onChangeText={(value) => setLeadForm((prev) => ({ ...prev, linkedinUrl: value }))}
                  placeholder="https://linkedin.com/in/..."
                  placeholderTextColor={colors.mutedForeground}
                  style={styles.modalInput}
                  autoCapitalize="none"
                />

                <Text style={styles.modalFieldLabel}>ICP</Text>
                <View style={styles.modalChipWrap}>
                  {growthIcps.length === 0 ? (
                    <Text style={styles.modalHintText}>No ICPs yet. Create one first or leave unassigned.</Text>
                  ) : (
                    growthIcps.map((icp) => {
                      const active = leadForm.icpId === icp.id;
                      return (
                        <TouchableOpacity
                          key={icp.id}
                          style={[styles.modalChip, active && styles.modalChipActive]}
                          onPress={() =>
                            setLeadForm((prev) => ({
                              ...prev,
                              icpId: prev.icpId === icp.id ? '' : icp.id,
                            }))
                          }
                        >
                          <Text style={[styles.modalChipText, active && styles.modalChipTextActive]}>{icp.name}</Text>
                        </TouchableOpacity>
                      );
                    })
                  )}
                </View>

                <Text style={styles.modalFieldLabel}>Notes</Text>
                <TextInput
                  value={leadForm.notes}
                  onChangeText={(value) => setLeadForm((prev) => ({ ...prev, notes: value }))}
                  placeholder="Optional context for outreach"
                  placeholderTextColor={colors.mutedForeground}
                  style={[styles.modalInput, styles.modalInputMultiline]}
                  multiline
                />

                <Text style={styles.modalFieldLabel}>Tags</Text>
                <TextInput
                  value={leadForm.tagsText}
                  onChangeText={(value) => setLeadForm((prev) => ({ ...prev, tagsText: value }))}
                  placeholder="finance, outbound, priority"
                  placeholderTextColor={colors.mutedForeground}
                  style={styles.modalInput}
                />
                <Text style={styles.modalHintText}>Use commas or new lines for multiple tags.</Text>
              </ScrollView>
              <View style={styles.modalFooter}>
                <TouchableOpacity style={styles.modalSecondaryButton} onPress={closeLeadModal}>
                  <Text style={styles.modalSecondaryText}>Cancel</Text>
                </TouchableOpacity>
                <TouchableOpacity
                  style={[
                    styles.modalPrimaryButton,
                    (savingLead || (!leadForm.name.trim() && !leadForm.companyName.trim() && !leadForm.email.trim())) &&
                      styles.modalPrimaryButtonDisabled,
                  ]}
                  onPress={() => void saveLead()}
                  disabled={savingLead || (!leadForm.name.trim() && !leadForm.companyName.trim() && !leadForm.email.trim())}
                >
                  <Text style={styles.modalPrimaryText}>{savingLead ? 'Creating…' : 'Create Lead'}</Text>
                </TouchableOpacity>
              </View>
            </View>
          </KeyboardAvoidingView>
        </View>
      </Modal>

      <Modal visible={icpModalOpen} transparent animationType="fade" onRequestClose={closeIcpModal}>
        <View style={styles.modalRoot}>
          <View style={styles.modalBackdropDismiss} />
          <KeyboardAvoidingView
            behavior={Platform.OS === 'ios' ? 'padding' : undefined}
            style={styles.modalKeyboardWrap}
          >
            <View style={[styles.modalCard, styles.formModalCard]}>
              <View style={styles.modalHeader}>
                <Text style={styles.modalTitle}>Create ICP</Text>
                <TouchableOpacity style={styles.modalCloseButton} onPress={closeIcpModal}>
                  <Icon name="x" size={16} color={colors.mutedForeground} />
                </TouchableOpacity>
              </View>
              <ScrollView
                style={styles.experimentFormScroll}
                contentContainerStyle={styles.experimentFormScrollContent}
                showsVerticalScrollIndicator={false}
                keyboardShouldPersistTaps="handled"
                keyboardDismissMode={Platform.OS === 'ios' ? 'interactive' : 'on-drag'}
              >
                <Text style={styles.modalFieldLabel}>Name *</Text>
                <TextInput
                  value={icpForm.name}
                  onChangeText={(value) => setIcpForm((prev) => ({ ...prev, name: value }))}
                  placeholder="Mid-Market B2B Finance Leader"
                  placeholderTextColor={colors.mutedForeground}
                  style={styles.modalInput}
                />

                <Text style={styles.modalFieldLabel}>Description</Text>
                <TextInput
                  value={icpForm.description}
                  onChangeText={(value) => setIcpForm((prev) => ({ ...prev, description: value }))}
                  placeholder="Who this ICP is and what they care about"
                  placeholderTextColor={colors.mutedForeground}
                  style={[styles.modalInput, styles.modalInputMultiline]}
                  multiline
                />

                <Text style={styles.modalFieldLabel}>Industries</Text>
                <TextInput
                  value={icpForm.industriesText}
                  onChangeText={(value) => setIcpForm((prev) => ({ ...prev, industriesText: value }))}
                  placeholder="SaaS, Fintech"
                  placeholderTextColor={colors.mutedForeground}
                  style={styles.modalInput}
                />

                <Text style={styles.modalFieldLabel}>Company Sizes</Text>
                <TextInput
                  value={icpForm.companySizesText}
                  onChangeText={(value) => setIcpForm((prev) => ({ ...prev, companySizesText: value }))}
                  placeholder="50-250, 250-1000"
                  placeholderTextColor={colors.mutedForeground}
                  style={styles.modalInput}
                />

                <Text style={styles.modalFieldLabel}>Titles</Text>
                <TextInput
                  value={icpForm.titlesText}
                  onChangeText={(value) => setIcpForm((prev) => ({ ...prev, titlesText: value }))}
                  placeholder="CFO, VP Finance, Head of Accounting"
                  placeholderTextColor={colors.mutedForeground}
                  style={styles.modalInput}
                />

                <Text style={styles.modalFieldLabel}>Tech Stack</Text>
                <TextInput
                  value={icpForm.techStackText}
                  onChangeText={(value) => setIcpForm((prev) => ({ ...prev, techStackText: value }))}
                  placeholder="NetSuite, Stripe, QuickBooks"
                  placeholderTextColor={colors.mutedForeground}
                  style={styles.modalInput}
                />

                <Text style={styles.modalFieldLabel}>Trigger Signals</Text>
                <TextInput
                  value={icpForm.triggerSignalsText}
                  onChangeText={(value) => setIcpForm((prev) => ({ ...prev, triggerSignalsText: value }))}
                  placeholder="manual close, revenue recognition"
                  placeholderTextColor={colors.mutedForeground}
                  style={[styles.modalInput, styles.modalInputMultiline]}
                  multiline
                />

                <Text style={styles.modalFieldLabel}>Regions</Text>
                <TextInput
                  value={icpForm.regionsText}
                  onChangeText={(value) => setIcpForm((prev) => ({ ...prev, regionsText: value }))}
                  placeholder="us_west, us_east, uk"
                  placeholderTextColor={colors.mutedForeground}
                  style={styles.modalInput}
                />
                <Text style={styles.modalHintText}>Use commas or new lines for multiple values.</Text>
              </ScrollView>
              <View style={styles.modalFooter}>
                <TouchableOpacity style={styles.modalSecondaryButton} onPress={closeIcpModal}>
                  <Text style={styles.modalSecondaryText}>Cancel</Text>
                </TouchableOpacity>
                <TouchableOpacity
                  style={[styles.modalPrimaryButton, (!icpForm.name.trim() || savingIcp) && styles.modalPrimaryButtonDisabled]}
                  onPress={() => void saveIcp()}
                  disabled={!icpForm.name.trim() || savingIcp}
                >
                  <Text style={styles.modalPrimaryText}>{savingIcp ? 'Creating…' : 'Create ICP'}</Text>
                </TouchableOpacity>
              </View>
            </View>
          </KeyboardAvoidingView>
        </View>
      </Modal>

      <Modal visible={icpGenerateModalOpen} transparent animationType="fade" onRequestClose={closeIcpGenerateModal}>
        <View style={styles.modalRoot}>
          <View style={styles.modalBackdropDismiss} />
          <KeyboardAvoidingView
            behavior={Platform.OS === 'ios' ? 'padding' : undefined}
            style={styles.modalKeyboardWrap}
          >
            <View style={[styles.modalCard, styles.formModalCard]}>
              <View style={styles.modalHeader}>
                <Text style={styles.modalTitle}>Generate ICP with AI</Text>
                <TouchableOpacity style={styles.modalCloseButton} onPress={closeIcpGenerateModal}>
                  <Icon name="x" size={16} color={colors.mutedForeground} />
                </TouchableOpacity>
              </View>
              <ScrollView
                style={styles.experimentFormScroll}
                contentContainerStyle={styles.experimentFormScrollContent}
                showsVerticalScrollIndicator={false}
                keyboardShouldPersistTaps="handled"
                keyboardDismissMode={Platform.OS === 'ios' ? 'interactive' : 'on-drag'}
              >
                <Text style={styles.modalFieldLabel}>Describe the ICP *</Text>
                <TextInput
                  value={icpGenerateForm.description}
                  onChangeText={(value) => setIcpGenerateForm((prev) => ({ ...prev, description: value }))}
                  placeholder="Finance leaders at mid-market B2B SaaS companies struggling with manual close, reconciliation, and audit risk."
                  placeholderTextColor={colors.mutedForeground}
                  style={[styles.modalInput, styles.modalInputMultiline, styles.modalTextAreaLarge]}
                  multiline
                />

                <Text style={styles.modalFieldLabel}>Product Context</Text>
                <TextInput
                  value={icpGenerateForm.productContext}
                  onChangeText={(value) => setIcpGenerateForm((prev) => ({ ...prev, productContext: value }))}
                  placeholder="What your product does and the outcomes it creates"
                  placeholderTextColor={colors.mutedForeground}
                  style={[styles.modalInput, styles.modalInputMultiline]}
                  multiline
                />

                <Text style={styles.modalFieldLabel}>Industry Focus</Text>
                <TextInput
                  value={icpGenerateForm.industryFocus}
                  onChangeText={(value) => setIcpGenerateForm((prev) => ({ ...prev, industryFocus: value }))}
                  placeholder="SaaS, Fintech, E-commerce"
                  placeholderTextColor={colors.mutedForeground}
                  style={styles.modalInput}
                />
              </ScrollView>
              <View style={styles.modalFooter}>
                <TouchableOpacity style={styles.modalSecondaryButton} onPress={closeIcpGenerateModal}>
                  <Text style={styles.modalSecondaryText}>Cancel</Text>
                </TouchableOpacity>
                <TouchableOpacity
                  style={[
                    styles.modalPrimaryButton,
                    (!icpGenerateForm.description.trim() || generatingIcp) && styles.modalPrimaryButtonDisabled,
                  ]}
                  onPress={() => void saveGeneratedIcp()}
                  disabled={!icpGenerateForm.description.trim() || generatingIcp}
                >
                  <Text style={styles.modalPrimaryText}>{generatingIcp ? 'Generating…' : 'Generate ICP'}</Text>
                </TouchableOpacity>
              </View>
            </View>
          </KeyboardAvoidingView>
        </View>
      </Modal>

      <Modal visible={playbookModalOpen} transparent animationType="fade" onRequestClose={closePlaybookModal}>
        <View style={styles.modalRoot}>
          <View style={styles.modalBackdropDismiss} />
          <KeyboardAvoidingView
            behavior={Platform.OS === 'ios' ? 'padding' : undefined}
            style={styles.modalKeyboardWrap}
          >
            <View style={[styles.modalCard, styles.formModalCard]}>
              <View style={styles.modalHeader}>
                <Text style={styles.modalTitle}>Create Playbook</Text>
                <TouchableOpacity style={styles.modalCloseButton} onPress={closePlaybookModal}>
                  <Icon name="x" size={16} color={colors.mutedForeground} />
                </TouchableOpacity>
              </View>
              <ScrollView
                style={styles.experimentFormScroll}
                contentContainerStyle={styles.experimentFormScrollContent}
                showsVerticalScrollIndicator={false}
                keyboardShouldPersistTaps="handled"
                keyboardDismissMode={Platform.OS === 'ios' ? 'interactive' : 'on-drag'}
              >
                <Text style={styles.modalFieldLabel}>Playbook Name *</Text>
                <TextInput
                  value={playbookForm.name}
                  onChangeText={(value) => setPlaybookForm((prev) => ({ ...prev, name: value }))}
                  placeholder="Mid-Market B2B Finance Leader"
                  placeholderTextColor={colors.mutedForeground}
                  style={styles.modalInput}
                />

                <Text style={styles.modalFieldLabel}>ICP</Text>
                <View style={styles.modalChipWrap}>
                  {growthIcps.length === 0 ? (
                    <Text style={styles.modalHintText}>No ICPs yet. Create one first or leave this unassigned.</Text>
                  ) : (
                    growthIcps.map((icp) => {
                      const active = playbookForm.icpId === icp.id;
                      return (
                        <TouchableOpacity
                          key={icp.id}
                          style={[styles.modalChip, active && styles.modalChipActive]}
                          onPress={() =>
                            setPlaybookForm((prev) => ({
                              ...prev,
                              icpId: prev.icpId === icp.id ? '' : icp.id,
                            }))
                          }
                        >
                          <Text style={[styles.modalChipText, active && styles.modalChipTextActive]}>{icp.name}</Text>
                        </TouchableOpacity>
                      );
                    })
                  )}
                </View>

                <Text style={styles.modalFieldLabel}>Description</Text>
                <TextInput
                  value={playbookForm.description}
                  onChangeText={(value) => setPlaybookForm((prev) => ({ ...prev, description: value }))}
                  placeholder="Optional context for the playbook"
                  placeholderTextColor={colors.mutedForeground}
                  style={[styles.modalInput, styles.modalInputMultiline]}
                  multiline
                />

                <Text style={styles.modalFieldLabel}>Positioning Statement</Text>
                <TextInput
                  value={playbookForm.positioningStatement}
                  onChangeText={(value) => setPlaybookForm((prev) => ({ ...prev, positioningStatement: value }))}
                  placeholder="For finance teams that need to close faster without adding headcount..."
                  placeholderTextColor={colors.mutedForeground}
                  style={[styles.modalInput, styles.modalInputMultiline]}
                  multiline
                />

                <Text style={styles.modalFieldLabel}>Tagline</Text>
                <TextInput
                  value={playbookForm.tagline}
                  onChangeText={(value) => setPlaybookForm((prev) => ({ ...prev, tagline: value }))}
                  placeholder="Close faster. Audit easier."
                  placeholderTextColor={colors.mutedForeground}
                  style={styles.modalInput}
                />

                <Text style={styles.modalFieldLabel}>Value Props</Text>
                <TextInput
                  value={playbookForm.valuePropsText}
                  onChangeText={(value) => setPlaybookForm((prev) => ({ ...prev, valuePropsText: value }))}
                  placeholder={"Outcome headline | Why it matters\nCut close from 15 days to 3 | Reduce manual reconciliation work"}
                  placeholderTextColor={colors.mutedForeground}
                  style={[styles.modalInput, styles.modalInputMultiline, styles.modalTextAreaLarge]}
                  multiline
                />

                <Text style={styles.modalFieldLabel}>Objection Handlers</Text>
                <TextInput
                  value={playbookForm.objectionHandlersText}
                  onChangeText={(value) => setPlaybookForm((prev) => ({ ...prev, objectionHandlersText: value }))}
                  placeholder={"We're too busy right now | Implementation can be phased by workflow\nHow does this work with our ERP? | It integrates with your existing stack."}
                  placeholderTextColor={colors.mutedForeground}
                  style={[styles.modalInput, styles.modalInputMultiline, styles.modalTextAreaLarge]}
                  multiline
                />

                <Text style={styles.modalFieldLabel}>Discovery Questions</Text>
                <TextInput
                  value={playbookForm.discoveryQuestionsText}
                  onChangeText={(value) => setPlaybookForm((prev) => ({ ...prev, discoveryQuestionsText: value }))}
                  placeholder={"How long does month-end close take today?\nWhere does manual reconciliation create the most risk?"}
                  placeholderTextColor={colors.mutedForeground}
                  style={[styles.modalInput, styles.modalInputMultiline]}
                  multiline
                />

                <Text style={styles.modalFieldLabel}>Proof Points</Text>
                <TextInput
                  value={playbookForm.proofPointsText}
                  onChangeText={(value) => setPlaybookForm((prev) => ({ ...prev, proofPointsText: value }))}
                  placeholder={"Case study | Reduced close by 80%\nMetric | Saved 20 hours per month"}
                  placeholderTextColor={colors.mutedForeground}
                  style={[styles.modalInput, styles.modalInputMultiline]}
                  multiline
                />
                <Text style={styles.modalHintText}>
                  Use one line per entry. For structured rows use "label | content".
                </Text>
              </ScrollView>
              <View style={styles.modalFooter}>
                <TouchableOpacity style={styles.modalSecondaryButton} onPress={closePlaybookModal}>
                  <Text style={styles.modalSecondaryText}>Cancel</Text>
                </TouchableOpacity>
                <TouchableOpacity
                  style={[
                    styles.modalPrimaryButton,
                    (!playbookForm.name.trim() || savingPlaybook) && styles.modalPrimaryButtonDisabled,
                  ]}
                  onPress={() => void savePlaybook()}
                  disabled={!playbookForm.name.trim() || savingPlaybook}
                >
                  <Text style={styles.modalPrimaryText}>{savingPlaybook ? 'Creating…' : 'Create Playbook'}</Text>
                </TouchableOpacity>
              </View>
            </View>
          </KeyboardAvoidingView>
        </View>
      </Modal>

      <Modal
        visible={playbookGenerateModalOpen}
        transparent
        animationType="fade"
        onRequestClose={closePlaybookGenerateModal}
      >
        <View style={styles.modalRoot}>
          <View style={styles.modalBackdropDismiss} />
          <KeyboardAvoidingView
            behavior={Platform.OS === 'ios' ? 'padding' : undefined}
            style={styles.modalKeyboardWrap}
          >
            <View style={[styles.modalCard, styles.formModalCard]}>
              <View style={styles.modalHeader}>
                <Text style={styles.modalTitle}>Generate Playbook with AI</Text>
                <TouchableOpacity style={styles.modalCloseButton} onPress={closePlaybookGenerateModal}>
                  <Icon name="x" size={16} color={colors.mutedForeground} />
                </TouchableOpacity>
              </View>
              <ScrollView
                style={styles.experimentFormScroll}
                contentContainerStyle={styles.experimentFormScrollContent}
                showsVerticalScrollIndicator={false}
                keyboardShouldPersistTaps="handled"
                keyboardDismissMode={Platform.OS === 'ios' ? 'interactive' : 'on-drag'}
              >
                <Text style={styles.modalFieldLabel}>ICP *</Text>
                <View style={styles.modalChipWrap}>
                  {growthIcps.length === 0 ? (
                    <Text style={styles.modalHintText}>No ICPs available yet. Generate or create an ICP first.</Text>
                  ) : (
                    growthIcps.map((icp) => {
                      const active = playbookGenerateForm.icpId === icp.id;
                      return (
                        <TouchableOpacity
                          key={icp.id}
                          style={[styles.modalChip, active && styles.modalChipActive]}
                          onPress={() => setPlaybookGenerateForm((prev) => ({ ...prev, icpId: icp.id }))}
                        >
                          <Text style={[styles.modalChipText, active && styles.modalChipTextActive]}>{icp.name}</Text>
                        </TouchableOpacity>
                      );
                    })
                  )}
                </View>

                <Text style={styles.modalFieldLabel}>Playbook Name</Text>
                <TextInput
                  value={playbookGenerateForm.name}
                  onChangeText={(value) => setPlaybookGenerateForm((prev) => ({ ...prev, name: value }))}
                  placeholder="Optional custom playbook name"
                  placeholderTextColor={colors.mutedForeground}
                  style={styles.modalInput}
                />

                <Text style={styles.modalFieldLabel}>Competitors</Text>
                <TextInput
                  value={playbookGenerateForm.competitorsText}
                  onChangeText={(value) => setPlaybookGenerateForm((prev) => ({ ...prev, competitorsText: value }))}
                  placeholder="FloQast, Numeric, BlackLine"
                  placeholderTextColor={colors.mutedForeground}
                  style={styles.modalInput}
                />
                <Text style={styles.modalHintText}>Use commas or new lines for multiple competitors.</Text>
              </ScrollView>
              <View style={styles.modalFooter}>
                <TouchableOpacity style={styles.modalSecondaryButton} onPress={closePlaybookGenerateModal}>
                  <Text style={styles.modalSecondaryText}>Cancel</Text>
                </TouchableOpacity>
                <TouchableOpacity
                  style={[
                    styles.modalPrimaryButton,
                    (!playbookGenerateForm.icpId || generatingPlaybook) && styles.modalPrimaryButtonDisabled,
                  ]}
                  onPress={() => void saveGeneratedPlaybook()}
                  disabled={!playbookGenerateForm.icpId || generatingPlaybook}
                >
                  <Text style={styles.modalPrimaryText}>{generatingPlaybook ? 'Generating…' : 'Generate Playbook'}</Text>
                </TouchableOpacity>
              </View>
            </View>
          </KeyboardAvoidingView>
        </View>
      </Modal>

      <Modal
        visible={Boolean(resultsExperiment)}
        transparent
        animationType="fade"
        onRequestClose={closeExperimentResults}
      >
        <View style={styles.modalRoot}>
          <View style={styles.modalBackdropDismiss} />
          <View style={[styles.modalCard, styles.resultsModalCard]}>
            <View style={styles.modalHeader}>
              <Text style={styles.modalTitle} numberOfLines={1}>
                {resultsExperiment?.name || 'Experiment Results'}
              </Text>
              <TouchableOpacity style={styles.modalCloseButton} onPress={closeExperimentResults}>
                <Icon name="x" size={16} color={colors.mutedForeground} />
              </TouchableOpacity>
            </View>
            <View style={[styles.modalBody, styles.resultsModalBody]}>
              {selectedExperimentModalData ? (
                (() => {
                  const hypothesisPreview = getHypothesisPreview(
                    selectedExperimentModalData.hypothesis,
                    EXPERIMENT_RESULTS_HYPOTHESIS_PREVIEW_CHARS
                  );
                  const hypothesisText = resultsHypothesisExpanded
                    ? (hypothesisPreview.normalized || selectedExperimentModalData.hypothesis)
                    : (hypothesisPreview.text || selectedExperimentModalData.hypothesis);
                  return (
                    <View style={styles.resultsHypothesisWrap}>
                      <Text style={styles.resultsHypothesis}>
                        {hypothesisText}
                      </Text>
                      {hypothesisPreview.truncated ? (
                        <TouchableOpacity
                          style={styles.resultsHypothesisToggle}
                          onPress={() => setResultsHypothesisExpanded((current) => !current)}
                        >
                          <Text style={styles.resultsHypothesisToggleText}>
                            {resultsHypothesisExpanded ? 'Collapse' : 'Expand'}
                          </Text>
                        </TouchableOpacity>
                      ) : null}
                    </View>
                  );
                })()
              ) : null}

              {resultsLoading ? (
                <View style={styles.resultsLoadingWrap}>
                  <ActivityIndicator color={colors.primary} />
                  <Text style={styles.resultsEmptyText}>Loading results…</Text>
                </View>
              ) : resultsError ? (
                <Text style={styles.resultsErrorText}>{resultsError}</Text>
              ) : selectedExperimentModalData ? (
                <>
                  <ScrollView
                    horizontal
                    style={styles.resultsTabsScroll}
                    contentContainerStyle={styles.resultsTabsContent}
                    showsHorizontalScrollIndicator={false}
                    nestedScrollEnabled
                  >
                    {EXPERIMENT_RESULTS_TABS.map((tab) => {
                      const active = resultsTab === tab.id;
                      return (
                        <TouchableOpacity
                          key={tab.id}
                          style={[styles.resultsTabPill, active && styles.resultsTabPillActive]}
                          onPress={() => setResultsTab(tab.id)}
                        >
                          <Icon
                            name={tab.icon}
                            size={13}
                            color={active ? colors.foreground : colors.mutedForeground}
                          />
                          <Text style={[styles.resultsTabText, active && styles.resultsTabTextActive]}>{tab.label}</Text>
                        </TouchableOpacity>
                      );
                    })}
                  </ScrollView>

                  <ScrollView
                    style={styles.resultsScroll}
                    contentContainerStyle={styles.resultsScrollContent}
                    showsVerticalScrollIndicator={false}
                    nestedScrollEnabled
                    keyboardShouldPersistTaps="handled"
                  >
                    <View style={styles.resultsMetaRow}>
                      <Text style={styles.resultsMetaText}>{formatTitleCase(selectedExperimentModalData.status)}</Text>
                      <Text style={styles.resultsMetaText}>{selectedExperimentModalData.personas} personas</Text>
                      <Text style={styles.resultsMetaText}>{selectedExperimentModalData.platforms} platforms</Text>
                      <Text style={styles.resultsMetaText}>{selectedExperimentModalData.regions} regions</Text>
                    </View>
                    <View style={styles.resultsMetaRow}>
                      <Text style={styles.resultsMetaText}>{selectedExperimentModalData.rounds} rounds</Text>
                      <Text style={styles.resultsMetaText}>{selectedExperimentModalData.mode}</Text>
                      <Text style={styles.resultsMetaText}>Created {formatDateShort(resultsExperiment?.created_at)}</Text>
                    </View>

                    {resultsTab === 'overview' ? (
                      <>
                        <View style={styles.resultsMetricGrid}>
                          <View style={styles.resultsMetricCard}>
                            <Text style={styles.resultsMetricLabel}>Engagement Rate</Text>
                            <Text style={styles.resultsMetricValue}>{formatPercent(selectedExperimentModalData.aggregate.engagement_rate)}</Text>
                          </View>
                          <View style={styles.resultsMetricCard}>
                            <Text style={styles.resultsMetricLabel}>Like Rate</Text>
                            <Text style={styles.resultsMetricValue}>
                              {formatPercent(selectedExperimentModalData.aggregate.like_rate ?? selectedExperimentModalData.aggregate.open_rate)}
                            </Text>
                          </View>
                          <View style={styles.resultsMetricCard}>
                            <Text style={styles.resultsMetricLabel}>Dislike/Ignore Rate</Text>
                            <Text style={styles.resultsMetricValue}>
                              {formatPercent(selectedExperimentModalData.aggregate.dislike_rate ?? selectedExperimentModalData.aggregate.ignore_rate)}
                            </Text>
                          </View>
                          <View style={styles.resultsMetricCard}>
                            <Text style={styles.resultsMetricLabel}>Net Sentiment</Text>
                            <Text style={styles.resultsMetricValue}>
                              {formatScore(selectedExperimentModalData.aggregate.net_sentiment ?? selectedExperimentModalData.aggregate.average_score)}
                            </Text>
                          </View>
                          <View style={styles.resultsMetricCard}>
                            <Text style={styles.resultsMetricLabel}>Total Simulations</Text>
                            <Text style={styles.resultsMetricValue}>{selectedExperimentModalData.total}</Text>
                          </View>
                          <View style={styles.resultsMetricCard}>
                            <Text style={styles.resultsMetricLabel}>Comment/Reply Rate</Text>
                            <Text style={styles.resultsMetricValue}>
                              {formatPercent(selectedExperimentModalData.aggregate.comment_rate ?? selectedExperimentModalData.aggregate.reply_rate)}
                            </Text>
                          </View>
                          <View style={styles.resultsMetricCard}>
                            <Text style={styles.resultsMetricLabel}>Click Rate</Text>
                            <Text style={styles.resultsMetricValue}>{formatPercent(selectedExperimentModalData.aggregate.click_rate)}</Text>
                          </View>
                          <View style={styles.resultsMetricCard}>
                            <Text style={styles.resultsMetricLabel}>Avg Score</Text>
                            <Text style={styles.resultsMetricValue}>{formatScore(selectedExperimentModalData.aggregate.average_score)}</Text>
                          </View>
                        </View>

                        <View style={styles.resultsSection}>
                          <Text style={styles.resultsSectionTitle}>Key Insights</Text>
                          {selectedExperimentModalData.insights.length > 0 ? (
                            selectedExperimentModalData.insights.slice(0, 8).map((insight, index) => (
                              <Text key={`${index}:${insight}`} style={styles.resultsListItem}>
                                - {insight}
                              </Text>
                            ))
                          ) : (
                            <Text style={styles.resultsEmptyText}>No insights available yet.</Text>
                          )}
                        </View>

                        <View style={styles.resultsSection}>
                          <Text style={styles.resultsSectionTitle}>Top Objections</Text>
                          {selectedExperimentModalData.topObjections.length > 0 ? (
                            selectedExperimentModalData.topObjections.slice(0, 8).map((objection, index) => (
                              <Text key={`${index}:${objection}`} style={styles.resultsListItem}>
                                - {objection}
                              </Text>
                            ))
                          ) : (
                            <Text style={styles.resultsEmptyText}>No objections captured yet.</Text>
                          )}
                        </View>

                        <View style={styles.resultsSection}>
                          <Text style={styles.resultsSectionTitle}>What Resonated</Text>
                          {selectedExperimentModalData.resonantElements.length > 0 ? (
                            <View style={styles.resultsBadgeWrap}>
                              {selectedExperimentModalData.resonantElements.slice(0, 10).map((item, index) => (
                                <View key={`${index}:${item.text}`} style={styles.resultsSuccessBadge}>
                                  <Text style={styles.resultsSuccessBadgeText}>
                                    {item.text} {item.count > 0 ? `(${item.count})` : ''}
                                  </Text>
                                </View>
                              ))}
                            </View>
                          ) : (
                            <Text style={styles.resultsEmptyText}>No resonant elements captured yet.</Text>
                          )}
                        </View>
                      </>
                    ) : null}

                    {resultsTab === 'platforms' ? (
                      <View style={styles.resultsSection}>
                        {Object.keys(selectedExperimentModalData.byPlatform).length > 0 ? (
                          Object.entries(selectedExperimentModalData.byPlatform).map(([platform, data]) => {
                            const row = (data && typeof data === 'object' ? data : {}) as Record<string, any>;
                            const metrics = (row.aggregate && typeof row.aggregate === 'object' ? row.aggregate : row) as Record<string, any>;
                            const count = Number(row.count || row.total || row.agent_count || 0);
                            return (
                              <View key={platform} style={styles.resultsBreakdownCard}>
                                <View style={styles.resultsBreakdownHead}>
                                  <Text style={styles.resultsBreakdownTitle}>{formatTitleCase(platform)}</Text>
                                  <Text style={styles.resultsMetaText}>{count} simulations</Text>
                                </View>
                                <View style={styles.resultsBreakdownGrid}>
                                  <Text style={styles.resultsListItem}>Engagement: {formatPercent(metrics.engagement_rate)}</Text>
                                  <Text style={styles.resultsListItem}>Clicks: {formatPercent(metrics.click_rate)}</Text>
                                  <Text style={styles.resultsListItem}>Avg Score: {formatScore(metrics.average_score)}</Text>
                                </View>
                              </View>
                            );
                          })
                        ) : (
                          <Text style={styles.resultsEmptyText}>No platform breakdown available.</Text>
                        )}
                      </View>
                    ) : null}

                    {resultsTab === 'regions' ? (
                      <View style={styles.resultsSection}>
                        {Object.keys(selectedExperimentModalData.byRegion).length > 0 ? (
                          Object.entries(selectedExperimentModalData.byRegion).map(([region, data]) => {
                            const row = (data && typeof data === 'object' ? data : {}) as Record<string, any>;
                            const count = Number(row.count || 0);
                            return (
                              <View key={region} style={styles.resultsBreakdownCard}>
                                <View style={styles.resultsBreakdownHead}>
                                  <Text style={styles.resultsBreakdownTitle}>{formatTitleCase(region)}</Text>
                                  <Text style={styles.resultsMetaText}>{count} simulations</Text>
                                </View>
                                <View style={styles.resultsBreakdownGrid}>
                                  <Text style={styles.resultsListItem}>Engagement: {formatPercent(row.engagement_rate)}</Text>
                                  <Text style={styles.resultsListItem}>Avg Score: {formatScore(row.average_score)}</Text>
                                </View>
                              </View>
                            );
                          })
                        ) : (
                          <Text style={styles.resultsEmptyText}>No regional breakdown available.</Text>
                        )}
                      </View>
                    ) : null}

                    {resultsTab === 'personas' ? (
                      <View style={styles.resultsSection}>
                        {Object.keys(selectedExperimentModalData.byPersonaType).length > 0 ? (
                          Object.entries(selectedExperimentModalData.byPersonaType).map(([personaType, data]) => {
                            const row = (data && typeof data === 'object' ? data : {}) as Record<string, any>;
                            const count = Number(row.count || 0);
                            const objections = Array.isArray(row.top_objections) ? row.top_objections : [];
                            return (
                              <View key={personaType} style={styles.resultsBreakdownCard}>
                                <View style={styles.resultsBreakdownHead}>
                                  <Text style={styles.resultsBreakdownTitle}>{formatTitleCase(personaType)}</Text>
                                  <Text style={styles.resultsMetaText}>{count} simulations</Text>
                                </View>
                                <View style={styles.resultsBreakdownGrid}>
                                  <Text style={styles.resultsListItem}>Engagement: {formatPercent(row.engagement_rate)}</Text>
                                  <Text style={styles.resultsListItem}>Avg Score: {formatScore(row.average_score)}</Text>
                                </View>
                                {objections.length > 0 ? (
                                  <View style={styles.resultsBadgeWrap}>
                                    {objections.slice(0, 4).map((item: any, index: number) => {
                                      const text = String(item?.text || '').trim();
                                      if (!text) return null;
                                      return (
                                        <View key={`${index}:${text}`} style={styles.resultsWarningBadge}>
                                          <Text style={styles.resultsWarningBadgeText}>{text}</Text>
                                        </View>
                                      );
                                    })}
                                  </View>
                                ) : null}
                              </View>
                            );
                          })
                        ) : (
                          <Text style={styles.resultsEmptyText}>No persona breakdown available.</Text>
                        )}
                      </View>
                    ) : null}

                    {resultsTab === 'performance' ? (
                      <View style={styles.resultsSection}>
                        <Text style={styles.resultsSectionTitle}>Artifact Performance</Text>
                        {Object.values(selectedExperimentModalData.artifactScores).length > 0 ? (
                          Object.values(selectedExperimentModalData.artifactScores).map((item: any, index: number) => {
                            const score = Number(item?.score || 0);
                            return (
                              <View key={String(item?.artifact_id || item?.artifact_name || index)} style={styles.resultsScoreRow}>
                                <View style={styles.resultsScoreBody}>
                                  <Text style={styles.resultsScoreTitle}>{String(item?.artifact_name || 'Untitled artifact')}</Text>
                                  <Text style={styles.resultsMetaText}>{String(item?.artifact_type || 'artifact')}</Text>
                                </View>
                                <View style={styles.resultsProgressTrack}>
                                  <View style={[styles.resultsProgressFill, { width: `${Math.min(Math.max(score, 0), 100)}%` }]} />
                                </View>
                                <Text style={styles.resultsScoreValue}>{Number.isFinite(score) ? score.toFixed(1) : '—'}</Text>
                              </View>
                            );
                          })
                        ) : (
                          <Text style={styles.resultsEmptyText}>No artifact scores yet.</Text>
                        )}

                        <Text style={styles.resultsSectionTitle}>Playbook Performance</Text>
                        {Object.values(selectedExperimentModalData.playbookScores).length > 0 ? (
                          Object.values(selectedExperimentModalData.playbookScores).map((item: any, index: number) => {
                            const score = Number(item?.score || 0);
                            return (
                              <View key={String(item?.playbook_id || item?.playbook_name || index)} style={styles.resultsScoreRow}>
                                <View style={styles.resultsScoreBody}>
                                  <Text style={styles.resultsScoreTitle}>{String(item?.playbook_name || item?.playbook_id || 'Playbook')}</Text>
                                  <Text style={styles.resultsMetaText}>{Number(item?.count || 0)} artifacts</Text>
                                </View>
                                <View style={styles.resultsProgressTrack}>
                                  <View style={[styles.resultsProgressFillSecondary, { width: `${Math.min(Math.max(score, 0), 100)}%` }]} />
                                </View>
                                <Text style={styles.resultsScoreValue}>{Number.isFinite(score) ? score.toFixed(1) : '—'}</Text>
                              </View>
                            );
                          })
                        ) : (
                          <Text style={styles.resultsEmptyText}>No playbook scores yet.</Text>
                        )}
                      </View>
                    ) : null}

                    {resultsTab === 'society' ? (
                      <View style={styles.resultsSection}>
                        <Text style={styles.resultsSectionTitle}>Society Graph</Text>
                        <Text style={styles.resultsListItem}>
                          Nodes: {Array.isArray(selectedExperimentModalData.societySnapshot.nodes) ? selectedExperimentModalData.societySnapshot.nodes.length : 0}
                          {' · '}
                          Links: {Array.isArray(selectedExperimentModalData.societySnapshot.edges) ? selectedExperimentModalData.societySnapshot.edges.length : 0}
                        </Text>
                        <Text style={styles.resultsListItem}>
                          Impact Score: {formatScore(Number(selectedExperimentModalData.societySnapshot.impact_score ?? NaN))}
                        </Text>

                        {selectedExperimentModalData.societySnapshot.attention ? (
                          <View style={styles.resultsAttentionWrap}>
                            {(['full', 'partial', 'ignore'] as const).map((key) => {
                              const value = Number(selectedExperimentModalData.societySnapshot.attention?.[key] || 0);
                              return (
                                <View key={key} style={styles.resultsAttentionRow}>
                                  <Text style={styles.resultsAttentionLabel}>{formatTitleCase(key)}</Text>
                                  <View style={styles.resultsAttentionTrack}>
                                    <View style={[styles.resultsAttentionFill, { width: `${Math.max(0, Math.min(value * 100, 100))}%` }]} />
                                  </View>
                                  <Text style={styles.resultsAttentionValue}>{Math.round(value * 100)}%</Text>
                                </View>
                              );
                            })}
                          </View>
                        ) : null}

                        {selectedExperimentModalData.leadOutcomes.length > 0 ? (
                          <View style={styles.resultsBreakdownCard}>
                            <Text style={styles.resultsSectionTitle}>Lead Outcomes</Text>
                            {selectedExperimentModalData.leadOutcomes.slice(0, 6).map((lead: any, index: number) => (
                              <Text key={`${index}:${String(lead?.lead_id || lead?.lead_name || index)}`} style={styles.resultsListItem}>
                                {String(lead?.lead_name || 'Lead')} · Reply {Math.round(Number(lead?.reply_probability || 0) * 100)}% · Convert {Math.round(Number(lead?.conversion_probability || 0) * 100)}%
                              </Text>
                            ))}
                          </View>
                        ) : null}
                      </View>
                    ) : null}

                    {resultsTab === 'interviews' ? (
                      <View style={styles.resultsSection}>
                        {selectedExperimentModalData.interviews.length > 0 ? (
                          selectedExperimentModalData.interviews.map((interview, index) => (
                            <View key={`${index}:${interview.response}`} style={styles.resultsBreakdownCard}>
                              <Text style={styles.resultsMetaText}>
                                {[interview.personaType, interview.platform, interview.region, interview.personaName]
                                  .filter(Boolean)
                                  .join(' · ')}
                              </Text>
                              <Text style={styles.resultsListItem}>{interview.response || 'No interview response text.'}</Text>
                            </View>
                          ))
                        ) : (
                          <Text style={styles.resultsEmptyText}>No interview responses available.</Text>
                        )}
                      </View>
                    ) : null}
                  </ScrollView>
                </>
              ) : (
                <Text style={styles.resultsEmptyText}>No results available.</Text>
              )}
            </View>
            <View style={styles.modalFooter}>
              <TouchableOpacity style={styles.modalSecondaryButton} onPress={closeExperimentResults}>
                <Text style={styles.modalSecondaryText}>Close</Text>
              </TouchableOpacity>
            </View>
          </View>
        </View>
      </Modal>

      <Modal visible={projectModalOpen} transparent animationType="fade" onRequestClose={() => setProjectModalOpen(false)}>
        <View style={styles.modalRoot}>
          <Pressable style={styles.modalBackdropDismiss} onPress={() => setProjectModalOpen(false)} />
          <View style={styles.modalCard}>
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
          </View>
        </View>
      </Modal>

      <Modal visible={topicModalOpen} transparent animationType="fade" onRequestClose={() => setTopicModalOpen(false)}>
        <View style={styles.modalRoot}>
          <Pressable style={styles.modalBackdropDismiss} onPress={() => setTopicModalOpen(false)} />
          <View style={styles.modalCard}>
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
          </View>
        </View>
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
  signalsList: {
    maxHeight: 280,
  },
  signalsListContent: {
    paddingBottom: spacing.xs,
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
  experimentTitleWrap: {
    flex: 1,
    minWidth: 0,
  },
  experimentHeaderActions: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
    flexShrink: 0,
  },
  experimentTitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
    flexShrink: 1,
  },
  experimentRunButton: {
    marginLeft: 'auto',
    minHeight: 24,
    paddingHorizontal: spacing.sm,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.primary,
    alignItems: 'center',
    justifyContent: 'center',
  },
  experimentRunButtonDisabled: {
    opacity: 0.6,
  },
  experimentRunButtonText: {
    ...typography.caption,
    color: colors.primaryForeground,
  },
  experimentEditButton: {
    minHeight: 24,
    paddingHorizontal: spacing.sm,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
  },
  experimentEditButtonText: {
    ...typography.caption,
    color: colors.foreground,
  },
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
  experimentDescToggle: {
    paddingHorizontal: spacing.md,
    marginTop: 2,
    alignSelf: 'flex-start',
  },
  experimentDescToggleText: {
    ...typography.caption,
    color: colors.foreground,
    fontWeight: '700',
  },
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

  modalRoot: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    padding: spacing.md,
  },
  modalBackdropDismiss: {
    ...StyleSheet.absoluteFillObject,
    backgroundColor: 'transparent',
  },
  modalKeyboardWrap: {
    flex: 1,
    width: '100%',
    alignItems: 'center',
    justifyContent: 'center',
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
  formModalCard: {
    maxHeight: '90%',
    minHeight: '68%',
  },
  resultsModalCard: {
    maxHeight: '90%',
    minHeight: '72%',
  },
  experimentModalCard: {
    maxHeight: '92%',
    minHeight: '80%',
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
  experimentFormScroll: {
    flex: 1,
  },
  experimentFormScrollContent: {
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.md,
    gap: spacing.sm,
    paddingBottom: spacing.lg,
  },
  modalTwoColumnRow: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: spacing.sm,
  },
  modalFieldColumn: {
    flex: 1,
    minWidth: 0,
    gap: spacing.xs,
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
  modalTextAreaLarge: {
    minHeight: 108,
  },
  modalInputSmall: {
    flex: 1,
    minHeight: 36,
  },
  modalInputLookback: {
    minWidth: 56,
    minHeight: 34,
    paddingHorizontal: spacing.xs,
    textAlign: 'center',
  },
  modalInputCompactNumber: {
    width: 84,
    minHeight: 36,
  },
  modalInputDisabled: {
    opacity: 0.55,
  },
  modalStaticText: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 13,
    lineHeight: 18,
  },
  modalScheduleInputs: {
    flexDirection: 'row',
    gap: spacing.xs,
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
  modalChipDisabled: {
    opacity: 0.45,
  },
  modalChipText: {
    ...typography.caption,
    color: colors.mutedForeground,
  },
  modalChipTextActive: {
    color: colors.foreground,
    fontWeight: '700',
  },
  modalHintText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '500',
    fontSize: 11,
    lineHeight: 16,
  },
  modalBuilderRow: {
    gap: spacing.xs,
  },
  modalBuilderHint: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 11,
    lineHeight: 16,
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
  resultsHypothesisWrap: {
    gap: 2,
  },
  resultsHypothesis: {
    ...typography.body,
    color: colors.foreground,
    fontSize: 13,
    lineHeight: 18,
  },
  resultsHypothesisToggle: {
    alignSelf: 'flex-start',
  },
  resultsHypothesisToggleText: {
    ...typography.caption,
    color: colors.foreground,
    fontWeight: '700',
  },
  resultsLoadingWrap: {
    flex: 1,
    minHeight: 72,
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.xs,
  },
  resultsScroll: {
    flex: 1,
    minHeight: 220,
  },
  resultsScrollContent: {
    gap: spacing.sm,
    paddingBottom: spacing.xs,
  },
  resultsTabsScroll: {
    maxHeight: 42,
    marginBottom: spacing.xs,
    flexGrow: 0,
  },
  resultsTabsContent: {
    gap: spacing.xs,
    paddingBottom: spacing.xs,
  },
  resultsTabPill: {
    minHeight: 30,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  resultsTabPillActive: {
    borderColor: colors.foreground,
    backgroundColor: colors.secondary,
  },
  resultsTabText: {
    ...typography.caption,
    color: colors.mutedForeground,
  },
  resultsTabTextActive: {
    color: colors.foreground,
    fontWeight: '700',
  },
  resultsMetaRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.xs,
  },
  resultsMetaText: {
    ...typography.caption,
    color: colors.mutedForeground,
  },
  resultsMetricGrid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.xs,
  },
  resultsMetricCard: {
    width: '48%',
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.sm,
    backgroundColor: colors.background,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
    gap: 2,
  },
  resultsMetricLabel: {
    ...typography.caption,
    color: colors.mutedForeground,
  },
  resultsMetricValue: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 16,
    lineHeight: 22,
  },
  resultsSection: {
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.sm,
    backgroundColor: colors.background,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
    gap: spacing.xs,
  },
  resultsSectionTitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 13,
    lineHeight: 18,
  },
  resultsBadgeWrap: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.xs,
  },
  resultsSuccessBadge: {
    borderWidth: 1,
    borderColor: '#86efac',
    backgroundColor: '#dcfce7',
    borderRadius: radii.pill,
    paddingHorizontal: spacing.sm,
    paddingVertical: 3,
  },
  resultsSuccessBadgeText: {
    ...typography.caption,
    color: '#166534',
    fontSize: 11,
    lineHeight: 15,
  },
  resultsWarningBadge: {
    borderWidth: 1,
    borderColor: '#fca5a5',
    backgroundColor: '#fef2f2',
    borderRadius: radii.pill,
    paddingHorizontal: spacing.sm,
    paddingVertical: 3,
  },
  resultsWarningBadgeText: {
    ...typography.caption,
    color: '#991b1b',
    fontSize: 11,
    lineHeight: 15,
  },
  resultsBreakdownCard: {
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.sm,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
    gap: spacing.xs,
  },
  resultsBreakdownHead: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  resultsBreakdownTitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 13,
    lineHeight: 18,
  },
  resultsBreakdownGrid: {
    gap: spacing.xs,
  },
  resultsScoreRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  resultsScoreBody: {
    flex: 1,
    minWidth: 0,
  },
  resultsScoreTitle: {
    ...typography.caption,
    color: colors.foreground,
    fontSize: 12,
    lineHeight: 16,
  },
  resultsProgressTrack: {
    width: 76,
    height: 6,
    borderRadius: radii.pill,
    backgroundColor: colors.secondary,
    overflow: 'hidden',
  },
  resultsProgressFill: {
    height: '100%',
    borderRadius: radii.pill,
    backgroundColor: colors.primary,
  },
  resultsProgressFillSecondary: {
    height: '100%',
    borderRadius: radii.pill,
    backgroundColor: '#3b82f6',
  },
  resultsScoreValue: {
    ...typography.caption,
    color: colors.foreground,
    minWidth: 34,
    textAlign: 'right',
  },
  resultsAttentionWrap: {
    gap: spacing.xs,
  },
  resultsAttentionRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  resultsAttentionLabel: {
    ...typography.caption,
    color: colors.mutedForeground,
    width: 52,
  },
  resultsAttentionTrack: {
    flex: 1,
    height: 6,
    borderRadius: radii.pill,
    backgroundColor: colors.secondary,
    overflow: 'hidden',
  },
  resultsAttentionFill: {
    height: '100%',
    borderRadius: radii.pill,
    backgroundColor: colors.primary,
  },
  resultsAttentionValue: {
    ...typography.caption,
    color: colors.foreground,
    width: 34,
    textAlign: 'right',
  },
  resultsListItem: {
    ...typography.caption,
    color: colors.foreground,
    fontSize: 12,
    lineHeight: 17,
  },
  resultsEmptyText: {
    ...typography.caption,
    color: colors.mutedForeground,
  },
  resultsErrorText: {
    ...typography.caption,
    color: '#b91c1c',
  },
  resultsModalBody: {
    flex: 1,
  },
});
