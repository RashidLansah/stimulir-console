import React, { useState, useEffect, useCallback } from 'react';
import { personasApi, experimentsApi, artifactsApi } from '@/lib/api/growth';
import type {
  GrowthPersona,
  GrowthExperiment,
  GrowthArtifact,
  ExperimentCreate,
  ExperimentUpdate,
  ExperimentConfig,
  SocialPlatform,
  NetworkRegion,
  ExperimentStatus
} from '@/lib/types/growth';
import { cn } from '@/lib/utils';
import {
  FlaskConical,
  Plus,
  Play,
  RefreshCw,
  Users,
  Globe,
  Target,
  Sparkles,
  ChevronRight,
  CheckCircle2,
  Zap,
  Pencil,
} from 'lucide-react';
import { useToast } from '@/components/ui/toaster';
import { useBusiness } from '@/lib/business-context';
import { useAuth } from '@/lib/auth/auth-context';
import { ExperimentResults } from './ExperimentResults';

const PLATFORMS: { id: SocialPlatform; label: string; icon: string }[] = [
  { id: 'linkedin', label: 'LinkedIn', icon: '💼' },
  { id: 'twitter_x', label: 'Twitter/X', icon: '🐦' },
  { id: 'reddit', label: 'Reddit', icon: '🔴' },
  { id: 'hackernews', label: 'Hacker News', icon: '🟠' },
  { id: 'instagram', label: 'Instagram', icon: '📸' },
];

const REGIONS: { id: NetworkRegion; label: string }[] = [
  { id: 'us_west', label: 'US West' },
  { id: 'us_east', label: 'US East' },
  { id: 'uk', label: 'UK' },
  { id: 'eu_west', label: 'EU West' },
  { id: 'apac', label: 'APAC' },
];

const HYPOTHESIS_PREVIEW_CHARS = 260;

function getHypothesisPreview(text: string, limit = HYPOTHESIS_PREVIEW_CHARS): { text: string; truncated: boolean } {
  const normalized = String(text || '').replace(/\s+/g, ' ').trim();
  if (!normalized) {
    return { text: '', truncated: false };
  }
  if (normalized.length <= limit) {
    return { text: normalized, truncated: false };
  }
  return { text: `${normalized.slice(0, limit).trimEnd()}…`, truncated: true };
}


interface ExperimentLabProps {
  compact?: boolean;
}

interface ExperimentFormState {
  name: string;
  description: string;
  hypothesis: string;
  artifact_ids: string[];
  persona_ids: string[];
  platforms: SocialPlatform[];
  regions: NetworkRegion[];
  num_personas: number;
  rounds: number;
  simulation_mode: 'manual' | 'scheduled';
  schedule_cron: string;
  schedule_interval_minutes: number;
  platform_scan_enabled: boolean;
  platform_scan_mode: 'signals_db' | 'browser';
  platform_scan_lookback_days: number;
  society_node_count: number;
  persona_distribution: Record<string, number>;
  platform_weights: Partial<Record<SocialPlatform, number>>;
}

function getApiErrorMessage(err: any, fallback: string): string {
  const detail = err?.response?.data?.detail;
  if (typeof detail === 'string' && detail.trim()) {
    return detail;
  }
  if (Array.isArray(detail) && detail.length > 0) {
    const parsed = detail
      .map((item) => {
        if (typeof item === 'string') return item;
        if (item && typeof item === 'object') {
          return String(item.msg || item.message || JSON.stringify(item));
        }
        return String(item);
      })
      .filter(Boolean)
      .join(' | ');
    if (parsed) return parsed;
  }
  const message = err?.response?.data?.message || err?.message;
  if (typeof message === 'string' && message.trim()) {
    return message;
  }
  return fallback;
}

const DEFAULT_EXPERIMENT_FORM: ExperimentFormState = {
  name: '',
  description: '',
  hypothesis: '',
  artifact_ids: [] as string[],
  persona_ids: [] as string[],
  platforms: ['linkedin', 'twitter_x', 'reddit', 'hackernews', 'instagram'] as SocialPlatform[],
  regions: ['us_west', 'us_east'] as NetworkRegion[],
  num_personas: 50,
  rounds: 5,
  simulation_mode: 'manual' as const,
  schedule_cron: '',
  schedule_interval_minutes: 0,
  platform_scan_enabled: true,
  platform_scan_mode: 'browser' as const,
  platform_scan_lookback_days: 30,
  society_node_count: 120,
  persona_distribution: {} as Record<string, number>,
  platform_weights: {} as Partial<Record<SocialPlatform, number>>,
};

function toExperimentFormState(experiment: GrowthExperiment): ExperimentFormState {
  const config = (experiment.config || {}) as Partial<ExperimentConfig>;
  const schedule = config.schedule || null;
  const platforms =
    Array.isArray(config.platforms) && config.platforms.length > 0
      ? (config.platforms as SocialPlatform[])
      : DEFAULT_EXPERIMENT_FORM.platforms;
  const regions =
    Array.isArray(config.regions) && config.regions.length > 0
      ? (config.regions as NetworkRegion[])
      : DEFAULT_EXPERIMENT_FORM.regions;

  const simulationMode = config.simulation_mode === 'scheduled' ? 'scheduled' : 'manual';
  const platformScanMode = config.platform_scan_mode === 'signals_db' ? 'signals_db' : 'browser';

  return {
    name: experiment.name || '',
    description: experiment.description || '',
    hypothesis: experiment.hypothesis || '',
    artifact_ids: Array.isArray(experiment.artifact_ids) ? [...experiment.artifact_ids] : [],
    persona_ids: Array.isArray(experiment.persona_ids) ? [...experiment.persona_ids] : [],
    platforms: [...platforms],
    regions: [...regions],
    num_personas:
      typeof config.num_personas === 'number' && config.num_personas > 0
        ? config.num_personas
        : DEFAULT_EXPERIMENT_FORM.num_personas,
    rounds:
      typeof config.rounds === 'number' && config.rounds > 0
        ? config.rounds
        : DEFAULT_EXPERIMENT_FORM.rounds,
    simulation_mode: simulationMode,
    schedule_cron: schedule?.cron || '',
    schedule_interval_minutes:
      typeof schedule?.interval_minutes === 'number' && schedule.interval_minutes > 0
        ? schedule.interval_minutes
        : 0,
    platform_scan_enabled:
      typeof config.platform_scan_enabled === 'boolean'
        ? config.platform_scan_enabled
        : DEFAULT_EXPERIMENT_FORM.platform_scan_enabled,
    platform_scan_mode: platformScanMode,
    platform_scan_lookback_days:
      typeof config.platform_scan_lookback_days === 'number' && config.platform_scan_lookback_days > 0
        ? config.platform_scan_lookback_days
        : DEFAULT_EXPERIMENT_FORM.platform_scan_lookback_days,
    society_node_count:
      typeof config.society_node_count === 'number' && config.society_node_count > 0
        ? config.society_node_count
        : DEFAULT_EXPERIMENT_FORM.society_node_count,
    persona_distribution: (config.persona_distribution || {}) as Record<string, number>,
    platform_weights: (config.platform_weights || {}) as Partial<Record<SocialPlatform, number>>,
  };
}

export function ExperimentLab({ compact = false }: ExperimentLabProps) {
  const [experiments, setExperiments] = useState<GrowthExperiment[]>([]);
  const [personas, setPersonas] = useState<GrowthPersona[]>([]);
  const [artifacts, setArtifacts] = useState<GrowthArtifact[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedExperiment, setSelectedExperiment] = useState<GrowthExperiment | null>(null);
  const [expandedHypotheses, setExpandedHypotheses] = useState<Record<string, boolean>>({});
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [editingExperimentId, setEditingExperimentId] = useState<string | null>(null);
  const [isRunning, setIsRunning] = useState(false);
  const { addToast } = useToast();
  const { activeProfile, loading: businessLoading } = useBusiness();
  const { session, loading: authLoading } = useAuth();

  const [newExperiment, setNewExperiment] = useState<ExperimentFormState>(DEFAULT_EXPERIMENT_FORM);

  const isInitializing = authLoading || businessLoading;

  const fetchData = useCallback(async (options?: { background?: boolean }) => {
    if (isInitializing) {
      setLoading(true);
      return;
    }
    if (!activeProfile?.id || !session?.access_token) {
      setExperiments([]);
      setPersonas([]);
      setArtifacts([]);
      setSelectedExperiment(null);
      setLoading(false);
      return;
    }
    const background = Boolean(options?.background);
    if (!background) {
      setLoading(true);
    }
    try {
      const [experimentsData, personasData, artifactsData] = await Promise.all([
        experimentsApi.list(),
        personasApi.list(),
        artifactsApi.list({}),
      ]);

      const hydratedExperiments = await Promise.all(
        (experimentsData || []).map(async (experiment) => {
          if (experiment.status === 'draft') {
            return experiment;
          }
          try {
            const details = await experimentsApi.getResults(experiment.id);
            return {
              ...experiment,
              status: (details.status as ExperimentStatus) || experiment.status,
              progress: details.progress ?? experiment.progress,
              results: (details.results || experiment.results) as any,
              raw_results: details.raw_results || (experiment as any).raw_results,
              started_at: details.started_at || experiment.started_at,
              completed_at: details.completed_at || experiment.completed_at,
            } as GrowthExperiment;
          } catch {
            return experiment;
          }
        })
      );

      setExperiments(hydratedExperiments);
      setPersonas(personasData || []);
      setArtifacts(artifactsData || []);
    } catch (err: any) {
      console.error('Failed to fetch data:', err);
      if (!background) {
        addToast('Failed to load experiment data', 'error');
      }
      if (!background) {
        setExperiments([]);
        setPersonas([]);
        setArtifacts([]);
      }
    } finally {
      if (!background) {
        setLoading(false);
      }
    }
  }, [activeProfile?.id, addToast, isInitializing, session?.access_token]);

  useEffect(() => {
    void fetchData();
  }, [fetchData]);

  useEffect(() => {
    if (!experiments.some((experiment) => experiment.status === 'running')) {
      return;
    }
    const intervalId = window.setInterval(() => {
      void fetchData({ background: true });
    }, 5000);
    return () => {
      window.clearInterval(intervalId);
    };
  }, [experiments, fetchData]);

  useEffect(() => {
    setExpandedHypotheses((previous) => {
      const next: Record<string, boolean> = {};
      for (const experiment of experiments) {
        if (previous[experiment.id]) {
          next[experiment.id] = true;
        }
      }
      return next;
    });
  }, [experiments]);

  const closeExperimentModal = () => {
    setShowCreateModal(false);
    setEditingExperimentId(null);
    setNewExperiment(DEFAULT_EXPERIMENT_FORM);
  };

  const openCreateExperimentModal = () => {
    setEditingExperimentId(null);
    setNewExperiment(DEFAULT_EXPERIMENT_FORM);
    setShowCreateModal(true);
  };

  const openEditExperimentModal = (experiment: GrowthExperiment) => {
    setEditingExperimentId(experiment.id);
    setNewExperiment(toExperimentFormState(experiment));
    setShowCreateModal(true);
  };

  const isEditing = Boolean(editingExperimentId);

  const handleSaveExperiment = async () => {
    if (!newExperiment.name || !newExperiment.hypothesis) {
      addToast('Please provide a name and hypothesis', 'warning');
      return;
    }
    if (newExperiment.artifact_ids.length === 0) {
      addToast('Select at least one artifact for simulation', 'warning');
      return;
    }
    if (newExperiment.platforms.length === 0) {
      addToast('Select at least one platform', 'warning');
      return;
    }
    if (newExperiment.regions.length === 0) {
      addToast('Select at least one region', 'warning');
      return;
    }

    try {
      const schedule = newExperiment.simulation_mode === 'scheduled'
        ? {
            cron: newExperiment.schedule_cron || undefined,
            interval_minutes: newExperiment.schedule_interval_minutes || undefined,
          }
        : null;

      const config: ExperimentConfig = {
        num_personas: newExperiment.num_personas,
        rounds: newExperiment.rounds,
        platforms: newExperiment.platforms,
        regions: newExperiment.regions,
        simulation_mode: newExperiment.simulation_mode,
        schedule,
        platform_scan_enabled: newExperiment.platform_scan_enabled,
        platform_scan_mode: newExperiment.platform_scan_mode,
        platform_scan_lookback_days: newExperiment.platform_scan_lookback_days,
        society_node_count: newExperiment.society_node_count,
        persona_distribution: newExperiment.persona_distribution,
        platform_weights: newExperiment.platform_weights,
      };

      const experimentData: ExperimentCreate = {
        name: newExperiment.name,
        description: newExperiment.description || undefined,
        hypothesis: newExperiment.hypothesis,
        artifact_ids: newExperiment.artifact_ids.length > 0 ? newExperiment.artifact_ids : undefined,
        persona_ids: newExperiment.persona_ids,
        config,
      };

      if (editingExperimentId) {
        const updateData: ExperimentUpdate = {
          name: experimentData.name,
          description: experimentData.description,
          hypothesis: experimentData.hypothesis,
          artifact_ids: experimentData.artifact_ids,
          persona_ids: experimentData.persona_ids,
          config,
        };
        await experimentsApi.update(editingExperimentId, updateData);
        addToast('Experiment updated', 'success');
      } else {
        await experimentsApi.create(experimentData);
        addToast('Experiment created', 'success');
      }

      closeExperimentModal();
      await fetchData({ background: true });
    } catch (err: any) {
      addToast(getApiErrorMessage(err, isEditing ? 'Failed to update experiment' : 'Failed to create experiment'), 'error');
      console.error('Experiment save failed', {
        editingExperimentId,
        payload: newExperiment,
        response: err?.response?.data,
        status: err?.response?.status,
        error: err,
      });
    }
  };

  const handleRunExperiment = async (experiment: GrowthExperiment) => {
    if (!experiment.artifact_ids?.length) {
      addToast('Attach at least one artifact before running this simulation', 'warning');
      return;
    }
    setIsRunning(true);
    try {
      await experimentsApi.run(experiment.id, { businessProfileId: activeProfile?.id });
      addToast('Experiment started', 'success');
      await fetchData({ background: true });
    } catch (err: any) {
      addToast(getApiErrorMessage(err, 'Failed to run experiment'), 'error');
    } finally {
      setIsRunning(false);
    }
  };

  const experimentRuns = (experiment: GrowthExperiment) => {
    const results = (experiment.results || {}) as Record<string, any>;
    return results.run_history || [];
  };

  const toggleHypothesisExpansion = (experimentId: string) => {
    setExpandedHypotheses((previous) => ({
      ...previous,
      [experimentId]: !previous[experimentId],
    }));
  };

  const togglePersona = (personaId: string) => {
    setNewExperiment(prev => ({
      ...prev,
      persona_ids: prev.persona_ids.includes(personaId)
        ? prev.persona_ids.filter(id => id !== personaId)
        : [...prev.persona_ids, personaId],
    }));
  };

  const togglePlatform = (platformId: SocialPlatform) => {
    setNewExperiment(prev => ({
      ...prev,
      platforms: prev.platforms.includes(platformId)
        ? prev.platforms.filter(id => id !== platformId)
        : [...prev.platforms, platformId],
    }));
  };

  const toggleRegion = (regionId: NetworkRegion) => {
    setNewExperiment(prev => ({
      ...prev,
      regions: prev.regions.includes(regionId)
        ? prev.regions.filter(id => id !== regionId)
        : [...prev.regions, regionId],
    }));
  };

  const toggleArtifact = (artifactId: string) => {
    setNewExperiment((prev) => ({
      ...prev,
      artifact_ids: prev.artifact_ids.includes(artifactId)
        ? prev.artifact_ids.filter((id) => id !== artifactId)
        : [...prev.artifact_ids, artifactId],
    }));
  };

  const statusColors: Record<ExperimentStatus, string> = {
    draft: 'bg-white border border-slate-300 text-slate-600 dark:bg-card dark:border-slate-700 dark:text-slate-300',
    running: 'bg-white border border-blue-300 text-blue-700 dark:bg-card dark:border-blue-700 dark:text-blue-300',
    completed: 'bg-white border border-green-300 text-green-700 dark:bg-card dark:border-green-700 dark:text-green-300',
    failed: 'bg-white border border-red-300 text-red-700 dark:bg-card dark:border-red-700 dark:text-red-300',
    cancelled: 'bg-white border border-amber-300 text-amber-700 dark:bg-card dark:border-amber-700 dark:text-amber-300',
  };

  if (loading || isInitializing) {
    return (
      <div className={cn("flex items-center justify-center", compact ? "py-10" : "py-20")}>
        <RefreshCw className="w-8 h-8 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (!activeProfile?.id) {
    return (
      <div className={cn("flex flex-col items-center justify-center text-center", compact ? "py-10" : "py-20")}>
        <FlaskConical className="w-12 h-12 text-muted-foreground mb-4" />
        <p className="text-muted-foreground">Select a business profile to view experiments</p>
      </div>
    );
  }

  return (
    <div className={cn("space-y-6", compact && "space-y-4")}>
      {/* Header */}
      <div className={cn("flex flex-col justify-between gap-4", !compact && "sm:flex-row sm:items-center")}>
        <div className="min-w-0">
          <h2 className={cn("font-bold", compact ? "text-xl" : "text-2xl")}>Experiment Lab</h2>
          <p className="text-muted-foreground mt-1">
            Run multi-agent simulations to test messaging
          </p>
        </div>
        <button
          onClick={openCreateExperimentModal}
          className={cn(
            "flex items-center gap-2 bg-primary text-primary-foreground rounded-lg font-medium hover:bg-primary/90 transition-colors",
            compact ? "self-start px-3 py-1.5 text-sm" : "px-4 py-2"
          )}
        >
          <Plus className="w-4 h-4" />
          New Experiment
        </button>
      </div>

      {/* Create Experiment Modal */}
      {showCreateModal && (
        <div className="fixed inset-0 z-50 bg-transparent flex items-center justify-center p-4">
          <div className="bg-card border border-border rounded-xl p-6 w-full max-w-2xl max-h-[80vh] overflow-y-auto">
            <h3 className="text-lg font-semibold mb-4">{isEditing ? 'Edit Experiment' : 'Create New Experiment'}</h3>
            <div className="space-y-4">
              <input
                type="text"
                placeholder="Experiment Name *"
                value={newExperiment.name}
                onChange={(e) => setNewExperiment({ ...newExperiment, name: e.target.value })}
                className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
              />
              <textarea
                placeholder="Description"
                value={newExperiment.description}
                onChange={(e) => setNewExperiment({ ...newExperiment, description: e.target.value })}
                className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50 resize-none"
                rows={2}
              />
              <textarea
                placeholder="Hypothesis * (e.g., 'Pain-point messaging will generate 2x more responses')"
                value={newExperiment.hypothesis}
                onChange={(e) => setNewExperiment({ ...newExperiment, hypothesis: e.target.value })}
                className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50 resize-none"
                rows={2}
              />

              <div className="grid gap-4 md:grid-cols-2">
                <div className="space-y-2">
                  <label className="text-sm font-medium block">Simulation Mode</label>
                  <div className="flex gap-2">
                    <button
                      onClick={() => setNewExperiment({ ...newExperiment, simulation_mode: 'manual' })}
                      className={cn(
                        "px-3 py-1.5 rounded-lg text-sm font-medium transition-all",
                        newExperiment.simulation_mode === 'manual'
                          ? "bg-primary text-primary-foreground"
                          : "bg-secondary hover:bg-secondary/80"
                      )}
                    >
                      Manual
                    </button>
                    <button
                      onClick={() => setNewExperiment({ ...newExperiment, simulation_mode: 'scheduled' })}
                      className={cn(
                        "px-3 py-1.5 rounded-lg text-sm font-medium transition-all",
                        newExperiment.simulation_mode === 'scheduled'
                          ? "bg-primary text-primary-foreground"
                          : "bg-secondary hover:bg-secondary/80"
                      )}
                    >
                      Scheduled
                    </button>
                  </div>
                </div>
                <div className="space-y-2">
                  <label className="text-sm font-medium block">Schedule</label>
                  <div className="grid grid-cols-2 gap-2">
                    <input
                      type="text"
                      placeholder="Cron (e.g. 0 9 * * 1)"
                      value={newExperiment.schedule_cron}
                      onChange={(e) => setNewExperiment({ ...newExperiment, schedule_cron: e.target.value })}
                      disabled={newExperiment.simulation_mode !== 'scheduled'}
                      className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50 disabled:opacity-50"
                    />
                    <input
                      type="number"
                      min={0}
                      placeholder="Interval (min)"
                      value={newExperiment.schedule_interval_minutes || ''}
                      onChange={(e) => setNewExperiment({ ...newExperiment, schedule_interval_minutes: parseInt(e.target.value) || 0 })}
                      disabled={newExperiment.simulation_mode !== 'scheduled'}
                      className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50 disabled:opacity-50"
                    />
                  </div>
                  <p className="text-xs text-muted-foreground">Use cron or interval minutes for scheduled runs.</p>
                </div>
              </div>

              <div className="grid gap-4 md:grid-cols-2">
                <div>
                  <label className="text-sm font-medium mb-2 block">Platform Scan</label>
                  <div className="flex flex-wrap gap-2">
                    <button
                      onClick={() => setNewExperiment({ ...newExperiment, platform_scan_enabled: true })}
                      className={cn(
                        "px-3 py-1.5 rounded-lg text-sm font-medium transition-all",
                        newExperiment.platform_scan_enabled
                          ? "bg-primary text-primary-foreground"
                          : "bg-secondary hover:bg-secondary/80"
                      )}
                    >
                      Enabled
                    </button>
                    <button
                      onClick={() => setNewExperiment({ ...newExperiment, platform_scan_enabled: false })}
                      className={cn(
                        "px-3 py-1.5 rounded-lg text-sm font-medium transition-all",
                        !newExperiment.platform_scan_enabled
                          ? "bg-primary text-primary-foreground"
                          : "bg-secondary hover:bg-secondary/80"
                      )}
                    >
                      Disabled
                    </button>
                  </div>
                  <div className="mt-2 flex flex-wrap gap-2">
                    <button
                      onClick={() => setNewExperiment({ ...newExperiment, platform_scan_mode: 'signals_db' })}
                      disabled={!newExperiment.platform_scan_enabled}
                      className={cn(
                        "px-3 py-1.5 rounded-lg text-xs font-medium transition-all",
                        newExperiment.platform_scan_mode === 'signals_db'
                          ? "bg-primary/80 text-primary-foreground"
                          : "bg-secondary hover:bg-secondary/80",
                        !newExperiment.platform_scan_enabled && "opacity-50 cursor-not-allowed"
                      )}
                    >
                      Signals DB
                    </button>
                    <button
                      onClick={() => setNewExperiment({ ...newExperiment, platform_scan_mode: 'browser' })}
                      disabled={!newExperiment.platform_scan_enabled}
                      className={cn(
                        "px-3 py-1.5 rounded-lg text-xs font-medium transition-all",
                        newExperiment.platform_scan_mode === 'browser'
                          ? "bg-primary/80 text-primary-foreground"
                          : "bg-secondary hover:bg-secondary/80",
                        !newExperiment.platform_scan_enabled && "opacity-50 cursor-not-allowed"
                      )}
                    >
                      Browser Scan
                    </button>
                    <input
                      type="number"
                      min={1}
                      max={180}
                      value={newExperiment.platform_scan_lookback_days}
                      disabled={!newExperiment.platform_scan_enabled || newExperiment.platform_scan_mode !== 'signals_db'}
                      onChange={(e) => setNewExperiment({ ...newExperiment, platform_scan_lookback_days: parseInt(e.target.value) || 30 })}
                      className="w-24 px-2 py-1.5 bg-background border border-border rounded-lg text-xs focus:outline-none focus:ring-2 focus:ring-primary/50 disabled:opacity-50"
                    />
                  </div>
                  <p className="text-xs text-muted-foreground mt-1">Use signals data or run a live browser scan.</p>
                </div>
                <div>
                  <label className="text-sm font-medium mb-2 block">Society Size</label>
                  <input
                    type="number"
                    min={50}
                    max={300}
                    value={newExperiment.society_node_count || 120}
                    onChange={(e) => setNewExperiment({ ...newExperiment, society_node_count: parseInt(e.target.value) || 120 })}
                    className="w-28 px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                  />
                  <p className="text-xs text-muted-foreground mt-1">Nodes shown in society visualization.</p>
                </div>
              </div>

              <div>
                <label className="text-sm font-medium mb-2 block">Society Builder</label>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={async () => {
                      try {
                        const response = await experimentsApi.generateSociety({
                          name: newExperiment.name,
                          description: newExperiment.description,
                          hypothesis: newExperiment.hypothesis,
                          artifact_ids: newExperiment.artifact_ids,
                          persona_ids: newExperiment.persona_ids,
                          platforms: newExperiment.platforms,
                          regions: newExperiment.regions,
                        });
                        setNewExperiment({
                          ...newExperiment,
                          persona_distribution: response.persona_distribution || {},
                          platform_weights: response.platform_weights || {},
                          society_node_count: response.society_node_count || newExperiment.society_node_count,
                        });
                        addToast('Society model generated', 'success');
                      } catch (err: any) {
                        addToast(err.response?.data?.detail || 'Failed to generate society model', 'error');
                      }
                    }}
                    className="px-3 py-2 text-sm bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 transition-colors"
                  >
                    Generate with AI
                  </button>
                  <span className="text-xs text-muted-foreground">Uses selected growth data to infer persona and platform weights.</span>
                </div>
              </div>

              {/* Artifacts */}
              <div>
                <label className="text-sm font-medium mb-2 block">Artifacts to Simulate *</label>
                <div className="flex flex-wrap gap-2">
                  {artifacts.map((artifact) => (
                    <button
                      key={artifact.id}
                      type="button"
                      onClick={() => toggleArtifact(artifact.id)}
                      className={cn(
                        "px-3 py-1.5 rounded-lg text-sm font-medium transition-all",
                        newExperiment.artifact_ids.includes(artifact.id)
                          ? "bg-primary text-primary-foreground"
                          : "bg-secondary hover:bg-secondary/80"
                      )}
                    >
                      {artifact.name}
                    </button>
                  ))}
                </div>
                {artifacts.length === 0 ? (
                  <p className="text-sm text-muted-foreground">No artifacts found. Create artifacts first in Artifact Factory.</p>
                ) : (
                  <p className="text-xs text-muted-foreground mt-2">
                    Selected {newExperiment.artifact_ids.length} artifact{newExperiment.artifact_ids.length === 1 ? '' : 's'}.
                  </p>
                )}
              </div>

              {/* Personas */}
              <div>
                <label className="text-sm font-medium mb-2 block">Personas to Simulate</label>
                <div className="flex flex-wrap gap-2">
                  {personas.map((persona) => (
                    <button
                      key={persona.id}
                      onClick={() => togglePersona(persona.id)}
                      className={cn(
                        "px-3 py-1.5 rounded-lg text-sm font-medium transition-all",
                        newExperiment.persona_ids.includes(persona.id)
                          ? "bg-primary text-primary-foreground"
                          : "bg-secondary hover:bg-secondary/80"
                      )}
                    >
                      {persona.name}
                    </button>
                  ))}
                </div>
                {personas.length === 0 && (
                  <p className="text-sm text-muted-foreground">No personas available. Create some first.</p>
                )}
              </div>

              {/* Platforms */}
              <div>
                <label className="text-sm font-medium mb-2 block">Platforms</label>
                <div className="flex flex-wrap gap-2">
                  {PLATFORMS.map((platform) => (
                    <button
                      key={platform.id}
                      onClick={() => togglePlatform(platform.id)}
                      className={cn(
                        "px-3 py-1.5 rounded-lg text-sm font-medium transition-all flex items-center gap-1",
                        newExperiment.platforms.includes(platform.id)
                          ? "bg-primary text-primary-foreground"
                          : "bg-secondary hover:bg-secondary/80"
                      )}
                    >
                      <span>{platform.icon}</span>
                      {platform.label}
                    </button>
                  ))}
                </div>
              </div>

              {/* Regions */}
              <div>
                <label className="text-sm font-medium mb-2 block">Regions</label>
                <div className="flex flex-wrap gap-2">
                  {REGIONS.map((region) => (
                    <button
                      key={region.id}
                      onClick={() => toggleRegion(region.id)}
                      className={cn(
                        "px-3 py-1.5 rounded-lg text-sm font-medium transition-all",
                        newExperiment.regions.includes(region.id)
                          ? "bg-primary text-primary-foreground"
                          : "bg-secondary hover:bg-secondary/80"
                      )}
                    >
                      {region.label}
                    </button>
                  ))}
                </div>
              </div>

              {/* Rounds */}
              <div>
                <label className="text-sm font-medium mb-2 block">Simulated Personas</label>
                <input
                  type="number"
                  min={1}
                  max={500}
                  value={newExperiment.num_personas}
                  onChange={(e) => setNewExperiment({ ...newExperiment, num_personas: parseInt(e.target.value) || 50 })}
                  className="w-24 px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                />
              </div>

              <div>
                <label className="text-sm font-medium mb-2 block">Simulation Rounds</label>
                <input
                  type="number"
                  min={1}
                  max={20}
                  value={newExperiment.rounds}
                  onChange={(e) => setNewExperiment({ ...newExperiment, rounds: parseInt(e.target.value) || 5 })}
                  className="w-24 px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                />
              </div>
            </div>
            <div className="flex justify-end gap-2 mt-6">
              <button
                onClick={closeExperimentModal}
                className="px-4 py-2 text-sm hover:bg-secondary rounded-lg transition-colors"
              >
                Cancel
              </button>
              <button
                onClick={handleSaveExperiment}
                disabled={newExperiment.artifact_ids.length === 0}
                className="px-4 py-2 text-sm bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 transition-colors disabled:opacity-50"
              >
                {isEditing ? 'Save Changes' : 'Create Experiment'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Experiments Grid */}
      {experiments.length > 0 ? (
        <div className={cn("grid gap-6", compact ? "grid-cols-1" : "grid-cols-1 lg:grid-cols-2")}>
          {experiments.map((experiment) => (
            <div
              key={experiment.id}
              className="bg-card border border-border rounded-xl overflow-hidden hover:shadow-md transition-all"
            >
              {/* Header */}
              <div className="p-5 border-b border-border">
                <div className="flex items-start justify-between gap-3 mb-3">
                  <div className="flex items-center gap-2">
                    <div className="p-2 bg-primary/10 rounded-lg">
                      <FlaskConical className="w-5 h-5 text-primary" />
                    </div>
                    <div>
                      <h3 className="font-semibold">{experiment.name}</h3>
                      <span className={cn(
                        "px-2 py-0.5 rounded-full text-xs font-medium capitalize",
                        statusColors[experiment.status]
                      )}>
                        {experiment.status}
                      </span>
                    </div>
                  </div>
                  {experiment.status !== 'running' && (
                    <div className="flex items-center gap-2">
                      <button
                        onClick={() => openEditExperimentModal(experiment)}
                        className={cn(
                          "flex items-center gap-1 bg-secondary text-secondary-foreground rounded-lg font-medium hover:bg-secondary/80 transition-colors",
                          compact ? "px-2.5 py-1 text-xs" : "px-3 py-1.5 text-sm"
                        )}
                      >
                        <Pencil className="w-4 h-4" />
                        Edit
                      </button>
                        <button
                          onClick={() => handleRunExperiment(experiment)}
                          disabled={isRunning}
                          className={cn(
                            "flex items-center gap-1 bg-primary text-primary-foreground rounded-lg font-medium hover:bg-primary/90 transition-colors disabled:opacity-50",
                            compact ? "px-2.5 py-1 text-xs" : "px-3 py-1.5 text-sm"
                          )}
                        >
                          <Play className="w-4 h-4" />
                          Run
                        </button>
                    </div>
                  )}
                  {experiment.status === 'running' && (
                    <div className={cn(
                      "flex items-center gap-1 bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400 rounded-lg font-medium",
                      compact ? "px-2.5 py-1 text-xs" : "px-3 py-1.5 text-sm"
                    )}>
                      <RefreshCw className="w-4 h-4 animate-spin" />
                      Running
                    </div>
                  )}
                </div>

                {(() => {
                  const hypothesisSource = experiment.hypothesis || experiment.description || 'No hypothesis provided';
                  const isExpanded = Boolean(expandedHypotheses[experiment.id]);
                  const preview = getHypothesisPreview(hypothesisSource);
                  const hypothesisText = isExpanded ? hypothesisSource : preview.text;
                  return (
                    <div className="mb-3 text-sm text-muted-foreground">
                      <div className="font-semibold text-foreground/90">Hypothesis</div>
                      <div
                        className={cn(
                          "mt-1 whitespace-pre-wrap break-words",
                          isExpanded && "max-h-48 overflow-y-auto pr-1"
                        )}
                      >
                        {hypothesisText}
                      </div>
                      {preview.truncated && (
                        <button
                          type="button"
                          onClick={() => toggleHypothesisExpansion(experiment.id)}
                          className="mt-1 text-xs font-medium text-primary hover:text-primary/80 transition-colors"
                        >
                          {isExpanded ? 'Collapse' : 'Expand'}
                        </button>
                      )}
                    </div>
                  );
                })()}

                {/* Config Summary */}
                <div className="flex flex-wrap gap-3 text-xs">
                  <div className="flex items-center gap-1 text-muted-foreground">
                    <Users className="w-3 h-3" />
                    {experiment.persona_names?.join(', ') || `${experiment.config?.num_personas || experiment.persona_ids.length} personas`}
                  </div>
                  <div className="flex items-center gap-1 text-muted-foreground">
                    <Globe className="w-3 h-3" />
                    {Array.isArray(experiment.config?.platforms) ? experiment.config.platforms.length : 0} platforms
                  </div>
                  <div className="flex items-center gap-1 text-muted-foreground">
                    <Target className="w-3 h-3" />
                    {Array.isArray(experiment.config?.regions) ? experiment.config.regions.length : 0} regions
                  </div>
                  <div className="flex items-center gap-1 text-muted-foreground">
                    <Zap className="w-3 h-3" />
                    {experiment.config?.simulation_mode || 'manual'}
                  </div>
                </div>

                {experimentRuns(experiment).length > 0 && (
                  <div className="mt-3">
                    <div className="text-xs font-medium text-muted-foreground mb-1">Recent runs</div>
                    <div className="space-y-1">
                      {experimentRuns(experiment).slice(0, 3).map((run: any) => (
                        <div key={run.run_id || run.started_at} className="text-xs text-muted-foreground">
                          {run.started_at ? new Date(run.started_at).toLocaleString() : 'Unknown'}
                          {run.status ? ` • ${run.status}` : ''}
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>

              {/* Results */}
              {experiment.results && (
                <div className="p-5">
                  {(() => {
                    const summary = experiment.results as Record<string, any>;
                    const aggregate = summary.aggregate || {};
                    const insights = summary.key_insights || summary.insights || [];
                    const total =
                      Number(summary.total_interactions) ||
                      Number(summary.total_reactions) ||
                      Number(aggregate.total_reactions) ||
                      Number(aggregate.total_simulations) ||
                      0;
                    const positive =
                      Number(summary.positive_responses) ||
                      Number(summary.positive) ||
                      (typeof aggregate.like_rate === 'number' ? Math.round(aggregate.like_rate * total) : 0);
                    const negative =
                      Number(summary.negative_responses) ||
                      Number(summary.negative) ||
                      (typeof aggregate.dislike_rate === 'number' ? Math.round(aggregate.dislike_rate * total) : 0);
                    const confidence = Number(summary.confidence_score) || Number(aggregate.average_score) || 0;
                    return (
                      <>
                        {/* Stats */}
                        <div className={cn("grid gap-4 mb-4", compact ? "grid-cols-2" : "grid-cols-4")}>
                          <div className="text-center">
                            <div className="text-2xl font-bold">{total || '—'}</div>
                            <div className="text-xs text-muted-foreground">Total</div>
                          </div>
                          <div className="text-center">
                            <div className="text-2xl font-bold text-green-600">{positive || '—'}</div>
                            <div className="text-xs text-muted-foreground">Positive</div>
                          </div>
                          <div className="text-center">
                            <div className="text-2xl font-bold text-red-600">{negative || '—'}</div>
                            <div className="text-xs text-muted-foreground">Negative</div>
                          </div>
                          <div className="text-center">
                            <div className="text-2xl font-bold text-blue-600">{confidence || '—'}</div>
                            <div className="text-xs text-muted-foreground">Confidence</div>
                          </div>
                        </div>

                        {/* Key Insights */}
                        {insights.length > 0 && (
                          <div className="p-3 bg-muted/40 border border-border/60 rounded-lg">
                            <div className="flex items-center gap-1 text-xs font-medium text-muted-foreground mb-2">
                              <Sparkles className="w-3 h-3" />
                              Key Insights
                            </div>
                            <ul className="space-y-1">
                              {insights.slice(0, 3).map((insight: string, i: number) => (
                                <li key={i} className="text-sm flex items-start gap-2">
                                  <CheckCircle2 className="w-4 h-4 text-green-500 mt-0.5 flex-shrink-0" />
                                  {insight}
                                </li>
                              ))}
                            </ul>
                          </div>
                        )}
                      </>
                    );
                  })()}
                </div>
              )}

              {/* Footer */}
              <div className="px-5 py-3 border-t border-border flex items-center justify-between bg-card">
                <span className="text-xs text-muted-foreground">
                  {experiment.config?.rounds || 0} rounds
                </span>
                <button
                  onClick={() => setSelectedExperiment(experiment)}
                  className="text-sm text-primary hover:text-primary/80 transition-colors font-medium flex items-center gap-1"
                >
                  View Details
                  <ChevronRight className="w-4 h-4" />
                </button>
              </div>
            </div>
          ))}
        </div>
      ) : (
        <div className="flex flex-col items-center justify-center py-20 text-center">
          <FlaskConical className="w-16 h-16 text-muted-foreground/30 mb-4" />
          <h3 className="text-lg font-semibold mb-2">No experiments yet</h3>
          <p className="text-muted-foreground mb-6 max-w-md">
            Create your first experiment to test messaging with simulated buyer personas
          </p>
          <button
            onClick={openCreateExperimentModal}
            className="flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg font-medium hover:bg-primary/90 transition-colors"
          >
            <Plus className="w-4 h-4" />
            Create Experiment
          </button>
        </div>
      )}

      {/* Experiment Results Modal */}
      {selectedExperiment && (
        <ExperimentResults
          experiment={selectedExperiment}
          onClose={() => setSelectedExperiment(null)}
        />
      )}
    </div>
  );
}
