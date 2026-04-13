import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  ActivityIndicator,
  Animated,
  FlatList,
  type GestureResponderEvent,
  Modal,
  PanResponder,
  Pressable,
  RefreshControl,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  TouchableOpacity,
  useWindowDimensions,
  View,
} from 'react-native';
import { useNavigation, useRoute } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import type { RouteProp } from '@react-navigation/native';

import type { MainTabParamList, RootStackParamList } from '../navigation/types';
import type { OpsDomain } from '../lib/ops-domain';
import type { Task } from '../types/api';
import { fetchIntegrations, resyncIntegration } from '../lib/api';
import { useProfiles } from '../state/profile';
import { useOpsDomain } from '../state/ops-domain';
import { useMonthScope } from '../state/month-scope';
import { useBusinessAiAccess } from '../hooks/useBusinessAiAccess';
import {
  useMobileOpsTasks,
  type MobileTaskFiltersState,
  type MobileViewMode,
  type MonthScope,
} from '../hooks/useMobileOpsTasks';
import { MobileSegmentedControl } from '../components/mobile/MobileSegmentedControl';
import { MobileActionBar } from '../components/mobile/MobileActionBar';
import { MobileCard } from '../components/mobile/MobileCard';
import { Icon, type IconName } from '../components/mobile/Icon';
import { colors, mobileMetrics, radii, spacing, typography } from '../lib/theme';
import { isGovernModeEnabled } from '../lib/govern-mode';

type Nav = NativeStackNavigationProp<RootStackParamList>;
type HomeRoute = RouteProp<MainTabParamList, 'Home'>;
type PrimaryMode = 'chat' | 'govern';

type HeaderStat = {
  id: string;
  label: string;
  value: number;
  tone: 'amber' | 'neutral' | 'blue' | 'indigo';
};

type ConfidenceOption = {
  id: string;
  label: string;
  icon: IconName;
  color: string;
  range: [number, number];
};

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

const CONFIDENCE_OPTIONS: ConfidenceOption[] = [
  { id: 'high', label: 'High (90-100%)', icon: 'trending-up', color: colors.success, range: [90, 100] },
  { id: 'medium', label: 'Medium (70-89%)', icon: 'minus', color: '#b45309', range: [70, 89] },
  { id: 'low', label: 'Low (50-69%)', icon: 'trending-down', color: '#ea580c', range: [50, 69] },
  { id: 'verylow', label: 'Very Low (<50%)', icon: 'trending-down', color: colors.reject, range: [0, 49] },
];

function defaultViewModeForDomain(domain: OpsDomain): MobileViewMode {
  return domain === 'finance' ? 'swipe' : 'board';
}

function formatOpsDomainLabel(domain: OpsDomain): string {
  if (domain === 'engineering') return 'Engineering';
  if (domain === 'growth') return 'Growth';
  return 'Finance';
}

function monthLabel(scope: MonthScope): string {
  return `${MONTHS[scope.month - 1]} ${scope.year}`;
}

function clamp(score: number | null | undefined) {
  const v = typeof score === 'number' ? Math.round(score) : 0;
  return Math.max(0, Math.min(100, v));
}

function formatAgo(dateStr?: string | null) {
  if (!dateStr) return '';
  const ts = +new Date(dateStr);
  if (!Number.isFinite(ts)) return '';
  const diffMin = Math.floor((Date.now() - ts) / 60_000);
  if (diffMin < 60) return `${Math.max(0, diffMin)}m ago`;
  const h = Math.floor(diffMin / 60);
  if (h < 24) return `${h}h ago`;
  return `${Math.floor(h / 24)}d ago`;
}

function formatDate(dateStr?: string | null): string {
  if (!dateStr) return '';
  const ts = +new Date(dateStr);
  if (!Number.isFinite(ts)) return dateStr;
  return new Date(ts).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
}

function shortId(id: string) {
  return id.replace(/-/g, '').slice(0, 8).toLowerCase();
}

function amountLabel(task: Task): string {
  const ed = (task.extracted_data || {}) as Record<string, unknown>;
  const raw = ed.amount ?? ed.total_amount ?? ed.transaction_amount ?? ed.deal_value;
  const curRaw = ed.currency ?? ed.currency_code ?? 'GBP';
  const amount = typeof raw === 'number' ? raw : Number(raw || 0);
  const currency = typeof curRaw === 'string' ? curRaw.toUpperCase() : 'GBP';
  const sym = currency === 'USD' ? '$' : currency === 'EUR' ? 'EUR ' : '£';
  if (!Number.isFinite(amount) || amount === 0) return '';
  return `${sym} ${amount.toFixed(2)}`;
}

function extractedFields(task: Task): { vendor: string; category: string; date: string; description: string } {
  const ed = (task.extracted_data || {}) as Record<string, unknown>;
  const str = (v: unknown) => (v != null ? String(v) : '');
  return {
    vendor: str(ed.vendor ?? ed.vendor_name ?? ed.contact_name ?? ed.supplier ?? ed.author ?? ed.company_name ?? ''),
    category: str(ed.category ?? ed.account_category ?? ed.expense_category ?? ed.growth_stage ?? ed.stage ?? ''),
    date: str(ed.date ?? ed.transaction_date ?? ed.created_date ?? task.created_at ?? ''),
    description: str(ed.description ?? ed.notes ?? ed.memo ?? ed.post_content ?? ''),
  };
}

function typeChip(taskType: string, domain: OpsDomain): { label: string; bg: string; border: string; textColor: string; icon: IconName } {
  const t = String(taskType || '').toLowerCase();

  if (domain === 'growth' || t.includes('growth')) {
    return {
      label: 'Growth Signal',
      bg: 'rgba(59,130,246,0.12)',
      border: 'rgba(59,130,246,0.35)',
      textColor: '#1d4ed8',
      icon: 'zap',
    };
  }
  if (t.includes('reconcil')) {
    return {
      label: 'Reconciliation',
      bg: 'rgba(249,115,22,0.12)',
      border: 'rgba(249,115,22,0.35)',
      textColor: '#ea580c',
      icon: 'refresh-cw',
    };
  }
  if (t.includes('invoice')) {
    return {
      label: 'Invoice',
      bg: 'rgba(99,102,241,0.10)',
      border: 'rgba(99,102,241,0.30)',
      textColor: '#6366f1',
      icon: 'file-text',
    };
  }
  if (t.includes('expense')) {
    return {
      label: 'Expense',
      bg: 'rgba(16,185,129,0.10)',
      border: 'rgba(16,185,129,0.30)',
      textColor: '#059669',
      icon: 'tag',
    };
  }
  if (t.includes('bank')) {
    return {
      label: 'Bank Transaction',
      bg: 'rgba(59,130,246,0.10)',
      border: 'rgba(59,130,246,0.30)',
      textColor: '#2563eb',
      icon: 'layers',
    };
  }
  if (t.includes('engineering') || t.includes('developer') || t.includes('linear')) {
    return {
      label: 'Engineering Issue',
      bg: 'rgba(100,116,139,0.12)',
      border: 'rgba(100,116,139,0.30)',
      textColor: '#475569',
      icon: 'tag',
    };
  }

  return {
    label: String(taskType || 'Task').replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase()),
    bg: colors.secondary,
    border: colors.border,
    textColor: colors.foreground,
    icon: 'file-text',
  };
}

function statusLabel(status: string): string {
  const s = String(status || '').toLowerCase();
  if (s === 'needs_context') return 'Needs Context';
  if (s === 'needs_human') return 'Needs Human';
  return s.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

function statusOptionsForDomain(domain: OpsDomain): Array<{ id: string; label: string }> {
  if (domain === 'engineering') {
    return [
      { id: 'pending', label: 'Backlog' },
      { id: 'needs_context', label: 'Blocked' },
      { id: 'leased', label: 'Executing' },
      { id: 'approved', label: 'Completed' },
      { id: 'failed', label: 'Failed' },
    ];
  }
  if (domain === 'growth') {
    return [
      { id: 'signals', label: 'Signals' },
      { id: 'qualified', label: 'Qualified' },
      { id: 'contacted', label: 'Contacted' },
      { id: 'engaged', label: 'Engaged' },
      { id: 'demo', label: 'Demo' },
      { id: 'converted', label: 'Converted' },
      { id: 'lost', label: 'Lost' },
    ];
  }
  return [
    { id: 'pending', label: 'Pending' },
    { id: 'needs_context', label: 'Context' },
    { id: 'leased', label: 'Leased' },
    { id: 'approved', label: 'Approved' },
    { id: 'rejected', label: 'Rejected' },
    { id: 'failed', label: 'Failed' },
  ];
}

function typeOptionsFromTasks(tasks: Task[], domain: OpsDomain): Array<{ id: string; label: string; icon: IconName }> {
  const fallback =
    domain === 'growth'
      ? [
          { id: 'growth_signal', label: 'Growth Signal', icon: 'zap' as IconName },
          { id: 'growth_lead', label: 'Growth Lead', icon: 'tag' as IconName },
        ]
      : [
          { id: 'invoice', label: 'Invoice', icon: 'file-text' as IconName },
          { id: 'expense', label: 'Expense', icon: 'tag' as IconName },
          { id: 'reconciliation', label: 'Reconciliation', icon: 'refresh-cw' as IconName },
          { id: 'bank_transaction', label: 'Bank Transaction', icon: 'layers' as IconName },
        ];

  const uniq = Array.from(new Set(tasks.map((task) => String(task.task_type || '').toLowerCase().trim()).filter(Boolean)));
  if (uniq.length === 0) return fallback;

  return uniq.map((id) => {
    if (id.includes('invoice')) return { id, label: 'Invoice', icon: 'file-text' as IconName };
    if (id.includes('expense')) return { id, label: 'Expense', icon: 'tag' as IconName };
    if (id.includes('reconcil')) return { id, label: 'Reconciliation', icon: 'refresh-cw' as IconName };
    if (id.includes('bank')) return { id, label: 'Bank Transaction', icon: 'layers' as IconName };
    if (id.includes('growth')) return { id, label: id.replace(/_/g, ' '), icon: 'zap' as IconName };
    return {
      id,
      label: id.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase()),
      icon: 'tag' as IconName,
    };
  });
}

function buildHeaderStats(
  domain: OpsDomain,
  attentionCounts: { pending: number; needs_context: number },
  boardCounts: Record<string, number>
): HeaderStat[] {
  if (domain === 'engineering') {
    return [
      { id: 'pending', label: 'Backlog', value: attentionCounts.pending || 0, tone: 'amber' },
      { id: 'needs_context', label: 'Blocked', value: attentionCounts.needs_context || 0, tone: 'neutral' },
    ];
  }
  if (domain === 'growth') {
    return [
      { id: 'signals', label: 'Signals', value: boardCounts.signals || 0, tone: 'blue' },
      { id: 'qualified', label: 'Qualified', value: boardCounts.qualified || 0, tone: 'indigo' },
    ];
  }
  return [
    { id: 'pending', label: 'Pending', value: attentionCounts.pending || 0, tone: 'amber' },
    { id: 'needs_context', label: 'Context', value: attentionCounts.needs_context || 0, tone: 'neutral' },
  ];
}

function engineeringPriority(task: Task): { label: string; tone: 'urgent' | 'high' | 'normal' | 'low' | 'none' } {
  const extracted = (task.extracted_data || {}) as Record<string, unknown>;
  const linear = (extracted.linear && typeof extracted.linear === 'object'
    ? extracted.linear
    : {}) as Record<string, unknown>;
  const raw = typeof linear.priority === 'number' ? linear.priority : Number(linear.priority);
  if (!Number.isFinite(raw)) return { label: 'N/A', tone: 'none' };
  const priority = Math.round(raw);
  if (priority === 1) return { label: 'Urgent', tone: 'urgent' };
  if (priority === 2) return { label: 'High', tone: 'high' };
  if (priority === 3) return { label: 'Normal', tone: 'normal' };
  if (priority === 4) return { label: 'Low', tone: 'low' };
  if (priority === 0) return { label: 'None', tone: 'none' };
  return { label: 'N/A', tone: 'none' };
}

function growthRecommendation(extracted: Record<string, unknown>): {
  label: 'Respond' | 'Qualify' | 'Monitor' | 'Ignore';
  tone: 'respond' | 'qualify' | 'monitor' | 'ignore';
  intentScore: number | null;
} {
  const insight =
    extracted.insight && typeof extracted.insight === 'object'
      ? (extracted.insight as Record<string, unknown>)
      : extracted;
  const rawAction = String(insight.recommended_action || insight.recommendedAction || '').trim().toLowerCase();
  const tone: 'respond' | 'qualify' | 'monitor' | 'ignore' =
    rawAction === 'respond' || rawAction === 'qualify' || rawAction === 'ignore' ? rawAction : 'monitor';
  const label = tone.charAt(0).toUpperCase() + tone.slice(1);
  const rawIntent = Number(insight.intent_score ?? insight.intentScore);
  return {
    label: label as 'Respond' | 'Qualify' | 'Monitor' | 'Ignore',
    tone,
    intentScore: Number.isFinite(rawIntent) ? Math.max(0, Math.min(100, Math.round(rawIntent))) : null,
  };
}

function statusPillStyles(tone: HeaderStat['tone'], active: boolean) {
  if (tone === 'blue') {
    return {
      backgroundColor: active ? 'rgba(59,130,246,0.20)' : 'rgba(59,130,246,0.10)',
      borderColor: 'rgba(59,130,246,0.40)',
      textColor: '#1e40af',
    };
  }
  if (tone === 'indigo') {
    return {
      backgroundColor: active ? 'rgba(99,102,241,0.20)' : 'rgba(99,102,241,0.10)',
      borderColor: 'rgba(99,102,241,0.35)',
      textColor: '#4338ca',
    };
  }
  if (tone === 'amber') {
    return {
      backgroundColor: active ? 'rgba(245,158,11,0.22)' : 'rgba(245,158,11,0.14)',
      borderColor: 'rgba(245,158,11,0.35)',
      textColor: '#92400e',
    };
  }
  return {
    backgroundColor: active ? colors.secondary : 'rgba(148,163,184,0.14)',
    borderColor: colors.border,
    textColor: colors.foreground,
  };
}

export function OpsScreen() {
  const navigation = useNavigation<Nav>();
  const route = useRoute<HomeRoute>();
  const { profiles, selectedProfileId, setSelectedProfileId, loading: profilesLoading } = useProfiles();
  const { opsDomain, setOpsDomain } = useOpsDomain();
  const { monthScope } = useMonthScope();
  const {
    availableWorkspaces,
    defaultWorkspace,
    getFeature,
    isWorkspaceAccessible,
    getWorkspace,
    loading: aiAccessLoading,
    data: aiAccessData,
  } = useBusinessAiAccess(selectedProfileId);
  const { width: screenWidth, height: screenHeight } = useWindowDimensions();

  // Baseline visuals should match the original compact webview look on iPhone sizes.
  const compactWidth = screenWidth <= 440;
  const shortHeight = screenHeight <= 760;
  const compactUi = compactWidth || shortHeight;
  const topChevronSize = compactUi ? 12 : 14;
  const toolbarIconSize = compactUi ? 18 : 20;
  const quickValidationFeature = getFeature('quick_validation');
  const quickValidationEnabled = quickValidationFeature ? Boolean(quickValidationFeature.accessible) : true;

  const [viewMode, setViewMode] = useState<MobileViewMode>(defaultViewModeForDomain(opsDomain));
  const [businessOpen, setBusinessOpen] = useState(false);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [leasedLaneSyncing, setLeasedLaneSyncing] = useState(false);

  const [selectionMode, setSelectionMode] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const handleSelectPrimaryMode = useCallback(
    (next: PrimaryMode) => {
      if (next === 'chat') {
        navigation.navigate('ChatThreadNew', { opsDomain, source: 'home' });
      }
    },
    [navigation, opsDomain]
  );

  const {
    loading,
    refreshing,
    error,
    tasks,
    allTasks,
    currentTask,
    filters,
    setFilters,
    attentionCounts,
    board,
    refresh,
    updateTaskStatus,
    skipTask,
  } = useMobileOpsTasks({
    opsDomain,
    selectedProfileId,
    profilesLoading,
    viewMode,
    monthScope,
  });
  const opsDomainRef = useRef<OpsDomain>(opsDomain);

  const pan = useRef(new Animated.ValueXY()).current;
  const panStartTsRef = useRef(0);
  const [swipeHint, setSwipeHint] = useState<string | null>(null);
  const approveOpacity = useMemo(
    () =>
      pan.x.interpolate({
        inputRange: [0, 40, 140],
        outputRange: [0, 0.25, 0.9],
        extrapolate: 'clamp',
      }),
    [pan.x]
  );
  const rejectOpacity = useMemo(
    () =>
      pan.x.interpolate({
        inputRange: [-140, -40, 0],
        outputRange: [0.9, 0.25, 0],
        extrapolate: 'clamp',
      }),
    [pan.x]
  );
  const skipOpacity = useMemo(
    () =>
      pan.y.interpolate({
        inputRange: [-140, -40, 0],
        outputRange: [0.9, 0.25, 0],
        extrapolate: 'clamp',
      }),
    [pan.y]
  );
  const contextOpacity = useMemo(
    () =>
      pan.y.interpolate({
        inputRange: [0, 40, 140],
        outputRange: [0, 0.25, 0.9],
        extrapolate: 'clamp',
      }),
    [pan.y]
  );
  const cardOpacity = useMemo(
    () =>
      pan.x.interpolate({
        inputRange: [-200, -100, 0, 100, 200],
        outputRange: [0.6, 1, 1, 1, 0.6],
        extrapolate: 'clamp',
      }),
    [pan.x]
  );

  useEffect(() => {
    opsDomainRef.current = opsDomain;
  }, [opsDomain]);

  useEffect(() => {
    const incomingDomain = route.params?.opsDomain;
    if (!incomingDomain || incomingDomain === opsDomainRef.current) return;
    void setOpsDomain(incomingDomain);
  }, [route.params?.opsDomain, setOpsDomain]);

  useEffect(() => {
    setViewMode(defaultViewModeForDomain(opsDomain));
    setSelectionMode(false);
    setSelectedIds(new Set());
    setFilters({ status: [], type: [], confidenceRange: [0, 100] });
  }, [opsDomain, setFilters]);

  useEffect(() => {
    setSelectedIds(new Set());
    if (viewMode !== 'list') {
      setSelectionMode(false);
    }
  }, [viewMode, tasks.length]);

  useEffect(() => {
    pan.setValue({ x: 0, y: 0 });
    setSwipeHint(null);
  }, [currentTask?.id, pan]);

  const activeProfile = useMemo(
    () => profiles.find((profile) => profile.id === selectedProfileId) || null,
    [profiles, selectedProfileId]
  );
  const governModeEnabled = useMemo(() => isGovernModeEnabled(activeProfile), [activeProfile]);
  const workspaceOptions = useMemo(
    () =>
      availableWorkspaces.map((value) => ({
        value,
        label: value === 'engineering' ? 'Engineering' : value === 'growth' ? 'Growth' : 'Finance',
        preview: Boolean(getWorkspace(value)?.is_preview),
      })),
    [availableWorkspaces, getWorkspace]
  );

  useEffect(() => {
    if (aiAccessLoading || !aiAccessData) return;
    if (isWorkspaceAccessible(opsDomain)) return;
    void setOpsDomain(defaultWorkspace);
  }, [aiAccessData, aiAccessLoading, defaultWorkspace, isWorkspaceAccessible, opsDomain, setOpsDomain]);

  useEffect(() => {
    if (governModeEnabled) return;
    navigation.navigate('Main', { screen: 'Inbox', params: { opsDomain } });
  }, [governModeEnabled, navigation, opsDomain]);

  const headerStats = useMemo(
    () => buildHeaderStats(opsDomain, attentionCounts, board.counts as Record<string, number>),
    [attentionCounts, board.counts, opsDomain]
  );

  const statusOptions = useMemo(() => statusOptionsForDomain(opsDomain), [opsDomain]);
  const typeOptions = useMemo(() => typeOptionsFromTasks(allTasks, opsDomain), [allTasks, opsDomain]);
  const currentMonthKey = useMemo(
    () => `${monthScope.year}-${String(monthScope.month).padStart(2, '0')}`,
    [monthScope.month, monthScope.year]
  );
  const currentMonthTitle = useMemo(() => monthLabel(monthScope), [monthScope]);
  const opsDomainLabel = useMemo(() => formatOpsDomainLabel(opsDomain), [opsDomain]);
  const viewModeLabel = useMemo(() => {
    if (viewMode === 'swipe') return 'Swipe review';
    if (viewMode === 'list') return 'List review';
    return 'Board review';
  }, [viewMode]);
  const visibleTaskLabel = useMemo(() => `${tasks.length} ${tasks.length === 1 ? 'item' : 'items'} visible`, [tasks.length]);
  const homeHeaderBody = useMemo(() => {
    if (opsDomain === 'engineering') {
      return 'Triage the issue queue, inspect blockers, and move into chat when a task needs deeper context.';
    }
    if (opsDomain === 'growth') {
      return 'Work signals and leads, qualify momentum, and carry the next decision into chat when a thread needs collaboration.';
    }
    return 'Review finance work, clear exceptions quickly, and open chat when a task needs narrative or follow-up.';
  }, [opsDomain]);

  const onRefresh = useCallback(async () => {
    await refresh(true);
  }, [refresh]);

  const onLeasedLaneSync = useCallback(async () => {
    if (opsDomain !== 'finance') return;
    if (!selectedProfileId) {
      Alert.alert('No business selected', 'Select a business profile before syncing bank feeds.');
      return;
    }
    if (leasedLaneSyncing) return;

    setLeasedLaneSyncing(true);
    try {
      const integrations = await (async () => {
        try {
          return await fetchIntegrations({ businessProfileId: selectedProfileId, scope: 'business' });
        } catch (error: any) {
          const message = String(error?.message || '').toLowerCase();
          const isForbidden = message.includes('403') || message.includes('forbidden');
          if (!isForbidden) throw error;
          return fetchIntegrations({ businessProfileId: selectedProfileId, scope: 'mine' });
        }
      })();

      const activeTrueLayer = integrations.filter((row) => {
        const provider = String(row?.provider || '').toLowerCase();
        const source = String(row?.source || '').toLowerCase();
        const status = String(row?.status || '').toLowerCase();
        return (provider === 'truelayer' || source === 'truelayer') && status === 'active';
      });
      if (activeTrueLayer.length === 0) {
        Alert.alert('No active TrueLayer connection', 'Connect an active bank feed first.');
        return;
      }

      const results = await Promise.allSettled(
        activeTrueLayer.map((row) => resyncIntegration(row.id, { month: currentMonthKey }))
      );
      const successCount = results.filter((result) => result.status === 'fulfilled').length;
      if (successCount === 0) {
        Alert.alert('Sync failed', 'Could not start bank feed sync.');
        return;
      }

      Alert.alert(
        'Sync started',
        successCount === activeTrueLayer.length
          ? `Bank feed sync queued for ${currentMonthKey}.`
          : `Started ${successCount}/${activeTrueLayer.length} bank feed sync jobs for ${currentMonthKey}.`
      );
      await refresh(true);
    } catch (error: any) {
      const message = String(error?.message || 'Failed to start bank feed sync.');
      Alert.alert('Sync failed', message);
    } finally {
      setLeasedLaneSyncing(false);
    }
  }, [currentMonthKey, leasedLaneSyncing, opsDomain, refresh, selectedProfileId]);

  const toggleHeaderFilter = useCallback(
    (statusId: string) => {
      setFilters((prev) => {
        const active = prev.status.length === 1 && prev.status[0] === statusId;
        return {
          ...prev,
          status: active ? [] : [statusId],
        };
      });
    },
    [setFilters]
  );

  const toggleTypeFilter = useCallback(
    (taskType: string) => {
      setFilters((prev) => {
        const exists = prev.type.includes(taskType);
        return {
          ...prev,
          type: exists ? prev.type.filter((row) => row !== taskType) : [...prev.type, taskType],
        };
      });
    },
    [setFilters]
  );

  const setConfidenceRange = useCallback(
    (range: [number, number]) => {
      setFilters((prev) => {
        const current: [number, number] = [prev.confidenceRange[0], prev.confidenceRange[1]];
        const same = current[0] === range[0] && current[1] === range[1];
        return {
          ...prev,
          confidenceRange: same ? [0, 100] : range,
        };
      });
    },
    [setFilters]
  );

  const resetFilters = useCallback(() => {
    setFilters({ status: [], type: [], confidenceRange: [0, 100] });
  }, [setFilters]);

  const toggleSelectItem = useCallback((id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  const clearSelection = useCallback(() => {
    setSelectedIds(new Set());
    setSelectionMode(false);
  }, []);

  const selectAllVisible = useCallback(() => {
    setSelectionMode(true);
    setSelectedIds(new Set(tasks.map((task) => task.id)));
  }, [tasks]);

  const bulkUpdate = useCallback(
    async (status: string) => {
      const ids = Array.from(selectedIds);
      for (const id of ids) {
        // eslint-disable-next-line no-await-in-loop
        await updateTaskStatus(id, status);
      }
      clearSelection();
      await refresh(true);
    },
    [clearSelection, refresh, selectedIds, updateTaskStatus]
  );

  const resetSwipeCard = useCallback(() => {
    setSwipeHint(null);
    Animated.spring(pan, {
      toValue: { x: 0, y: 0 },
      useNativeDriver: false,
    }).start();
  }, [pan]);

  const commitSwipe = useCallback(
    async (direction: 'left' | 'right' | 'up' | 'down') => {
      const task = currentTask;
      if (!task) return;

      if (direction === 'up') {
        skipTask(task.id);
        resetSwipeCard();
        return;
      }

      if (direction === 'down') {
        navigation.navigate('TaskDetail', { taskId: task.id, opsDomain, focusAsk: true });
        resetSwipeCard();
        return;
      }

      await updateTaskStatus(task.id, direction === 'right' ? 'approved' : 'rejected');
      resetSwipeCard();
    },
    [currentTask, navigation, opsDomain, resetSwipeCard, skipTask, updateTaskStatus]
  );

  const panResponder = useMemo(
    () =>
      PanResponder.create({
        onStartShouldSetPanResponder: () => true,
        onStartShouldSetPanResponderCapture: () => true,
        onMoveShouldSetPanResponder: (_evt, gesture) => Math.abs(gesture.dx) > 6 || Math.abs(gesture.dy) > 6,
        onMoveShouldSetPanResponderCapture: (_evt, gesture) => Math.abs(gesture.dx) > 6 || Math.abs(gesture.dy) > 6,
        onPanResponderGrant: () => {
          panStartTsRef.current = Date.now();
        },
        onPanResponderMove: (_evt, gesture) => {
          pan.setValue({ x: quickValidationEnabled ? gesture.dx : 0, y: gesture.dy });
          const absX = Math.abs(gesture.dx);
          const absY = Math.abs(gesture.dy);
          if (quickValidationEnabled && absX > absY) {
            if (gesture.dx > 24) setSwipeHint('Approve');
            else if (gesture.dx < -24) setSwipeHint('Reject');
            else setSwipeHint(null);
            return;
          }
          if (gesture.dy < -24) setSwipeHint('Skip');
          else if (gesture.dy > 24) setSwipeHint('Context');
          else setSwipeHint(null);
        },
        onPanResponderRelease: (_evt, gesture) => {
          const threshold = 100;
          const fastDistance = 50;
          const velocityThreshold = 0.5;
          const absX = Math.abs(gesture.dx);
          const absY = Math.abs(gesture.dy);
          const elapsed = Date.now() - panStartTsRef.current;

          if (quickValidationEnabled && absX > absY) {
            if (gesture.dx > threshold || (gesture.dx > fastDistance && gesture.vx > velocityThreshold)) {
              void commitSwipe('right');
              return;
            }
            if (gesture.dx < -threshold || (gesture.dx < -fastDistance && gesture.vx < -velocityThreshold)) {
              void commitSwipe('left');
              return;
            }
          }

          if (absY > absX) {
            if (gesture.dy < -threshold || (gesture.dy < -fastDistance && gesture.vy < -velocityThreshold)) {
              void commitSwipe('up');
              return;
            }
            if (gesture.dy > threshold || (gesture.dy > fastDistance && gesture.vy > velocityThreshold)) {
              void commitSwipe('down');
              return;
            }
          }

          if (absX < 8 && absY < 8 && elapsed < 260 && currentTask) {
            navigation.navigate('TaskDetail', { taskId: currentTask.id, opsDomain });
            resetSwipeCard();
            return;
          }

          resetSwipeCard();
        },
        onPanResponderTerminationRequest: () => false,
      }),
    [commitSwipe, currentTask, navigation, opsDomain, pan, quickValidationEnabled, resetSwipeCard]
  );

  const swipeTask = currentTask;

  const listData = tasks;
  const boardLanes = board.lanes as Array<{ id: string; label: string; dot: string }>;
  const boardGroups = board.groups as Record<string, Task[]>;

  return (
    <SafeAreaView style={styles.safe}>
      <View style={[styles.topBar, compactUi && styles.topBarCompact]}>
        <TouchableOpacity style={[styles.headerChip, styles.headerChipCompany, compactUi && styles.headerChipCompact]} onPress={() => setBusinessOpen(true)}>
          <Text style={[styles.headerChipText, compactUi && styles.headerChipTextCompact]} numberOfLines={1}>
            {activeProfile?.name || (profilesLoading ? 'Loading...' : 'Select business')}
          </Text>
          <Icon name="chevron-down" size={topChevronSize} color={colors.mutedForeground} />
        </TouchableOpacity>

        {governModeEnabled ? (
          <View style={styles.topBarModeSlot}>
            <MobileSegmentedControl<PrimaryMode>
              value="govern"
              onChange={handleSelectPrimaryMode}
              compact={compactUi}
              style={styles.topBarModeControl}
              items={[
                {
                  value: 'chat',
                  label: 'Chat',
                  icon: <Icon name="message-square-text" size={toolbarIconSize} color={colors.mutedForeground} />,
                },
                {
                  value: 'govern',
                  label: 'Govern',
                  icon: <Icon name="settings" size={toolbarIconSize} color={colors.foreground} />,
                },
              ]}
            />
          </View>
        ) : null}
      </View>

      <View style={[styles.screenHeaderCard, compactUi && styles.screenHeaderCardCompact]}>
        <View style={styles.screenHeaderMetaRow}>
          <View style={styles.screenHeaderMetaChip}>
            <Text style={styles.screenHeaderMetaChipText}>{opsDomainLabel}</Text>
          </View>
          <View style={styles.screenHeaderMetaChip}>
            <Text style={styles.screenHeaderMetaChipText}>{currentMonthKey}</Text>
          </View>
          <View style={styles.screenHeaderMetaChip}>
            <Text style={styles.screenHeaderMetaChipText}>{viewModeLabel}</Text>
          </View>
        </View>
        <Text style={styles.screenHeaderTitle}>{opsDomainLabel} workspace</Text>
        <Text style={styles.screenHeaderSubtitle} numberOfLines={1}>
          {activeProfile?.name || 'All businesses'} · {currentMonthTitle}
        </Text>
        <Text style={styles.screenHeaderBody}>{homeHeaderBody}</Text>
        <View style={styles.screenHeaderSummaryRow}>
          <View style={styles.screenHeaderSummaryChip}>
            <Text style={styles.screenHeaderSummaryChipText}>{visibleTaskLabel}</Text>
          </View>
          {headerStats.map((stat: HeaderStat) => {
            const tone = statusPillStyles(stat.tone, false);
            return (
              <View
                key={stat.id}
                style={[
                  styles.screenHeaderSummaryChip,
                  {
                    backgroundColor: tone.backgroundColor,
                    borderColor: tone.borderColor,
                  },
                ]}
              >
                <Text style={[styles.screenHeaderSummaryChipText, { color: tone.textColor }]}>
                  {stat.value} {stat.label.toLowerCase()}
                </Text>
              </View>
            );
          })}
        </View>
      </View>

      <View style={[styles.toolbar, compactUi && styles.toolbarCompact]}>
        <View style={styles.toolbarSegmentSlot}>
          <MobileSegmentedControl<MobileViewMode>
            value={viewMode}
            onChange={setViewMode}
            compact={compactUi}
            style={styles.toolbarSegmentControl}
            items={[
              {
                value: 'swipe',
                label: 'Swipe',
                iconOnly: true,
                icon: <Icon name="layers" size={toolbarIconSize} color={viewMode === 'swipe' ? colors.foreground : colors.mutedForeground} />,
              },
              {
                value: 'list',
                label: 'List',
                iconOnly: true,
                icon: <Icon name="list" size={toolbarIconSize} color={viewMode === 'list' ? colors.foreground : colors.mutedForeground} />,
              },
              {
                value: 'board',
                label: 'Board',
                iconOnly: true,
                icon: <Icon name="board" size={toolbarIconSize} color={viewMode === 'board' ? colors.foreground : colors.mutedForeground} />,
              },
            ]}
          />
        </View>

        <View style={styles.toolbarIconSlot}>
          <TouchableOpacity style={[styles.iconBtn, styles.iconBtnFill, compactUi && styles.iconBtnCompact]} onPress={() => setFiltersOpen(true)}>
            <Icon name="filter" size={toolbarIconSize} color={colors.foreground} />
          </TouchableOpacity>
        </View>

        <View style={styles.toolbarIconSlot}>
          <TouchableOpacity style={[styles.iconBtn, styles.iconBtnFill, compactUi && styles.iconBtnCompact]} onPress={() => void onRefresh()}>
            <Icon name="refresh-cw" size={toolbarIconSize} color={refreshing ? colors.primary : colors.foreground} />
          </TouchableOpacity>
        </View>

        {headerStats.map((stat: HeaderStat) => {
          const active = filters.status.length === 1 && filters.status[0] === stat.id;
          const tone = statusPillStyles(stat.tone, active);
          return (
            <View key={stat.id} style={styles.toolbarPillSlot}>
              <TouchableOpacity
                style={[
                  styles.statusPill,
                  styles.statusPillFill,
                  compactUi && styles.statusPillCompact,
                  { backgroundColor: tone.backgroundColor, borderColor: tone.borderColor },
                ]}
                onPress={() => toggleHeaderFilter(stat.id)}
              >
                <Text style={[styles.statusPillText, compactUi && styles.statusPillTextCompact, { color: tone.textColor }]} numberOfLines={1}>
                  {stat.value} {stat.label}
                </Text>
              </TouchableOpacity>
            </View>
          );
        })}
      </View>

      {error ? <Text style={styles.inlineError}>{error}</Text> : null}

      {loading ? (
        <View style={styles.center}>
          <ActivityIndicator size="large" color={colors.primary} />
        </View>
      ) : viewMode === 'swipe' ? (
        <View style={styles.swipeRoot}>
          {swipeTask ? (
            <View style={[styles.swipeCardArea, compactUi && styles.swipeCardAreaCompact, shortHeight && styles.swipeCardAreaShort]}>
                <View style={styles.swipeStage}>
                  {quickValidationEnabled ? (
                    <>
                      <Animated.View pointerEvents="none" style={[styles.swipeOverlay, styles.swipeOverlayApprove, { opacity: approveOpacity }]}>
                        <View style={[styles.swipeOverlayBubble, styles.swipeOverlayBubbleApprove]}>
                          <Icon name="check" size={compactUi ? 18 : 22} color="#ffffff" />
                        </View>
                      </Animated.View>

                      <Animated.View pointerEvents="none" style={[styles.swipeOverlay, styles.swipeOverlayReject, { opacity: rejectOpacity }]}>
                        <View style={[styles.swipeOverlayBubble, styles.swipeOverlayBubbleReject]}>
                          <Icon name="x" size={compactUi ? 18 : 22} color="#ffffff" />
                        </View>
                      </Animated.View>
                    </>
                  ) : null}

                  <Animated.View pointerEvents="none" style={[styles.swipeOverlay, styles.swipeOverlaySkip, { opacity: skipOpacity }]}>
                    <View style={[styles.swipeOverlayBubble, styles.swipeOverlayBubbleSkip]}>
                      <Icon name="skip-forward" size={compactUi ? 18 : 22} color="#ffffff" />
                    </View>
                  </Animated.View>

                  <Animated.View pointerEvents="none" style={[styles.swipeOverlay, styles.swipeOverlayContext, { opacity: contextOpacity }]}>
                    <View style={[styles.swipeOverlayBubble, styles.swipeOverlayBubbleContext]}>
                      <Icon name="message-square" size={compactUi ? 18 : 22} color="#ffffff" />
                    </View>
                  </Animated.View>

                <Animated.View
                  {...panResponder.panHandlers}
                  style={[
                    styles.swipeCardMotion,
                    {
                      opacity: cardOpacity,
                      transform: [
                        { translateX: pan.x },
                        { translateY: pan.y },
                        {
                          rotate: pan.x.interpolate({
                            inputRange: [-220, 0, 220],
                            outputRange: ['-9deg', '0deg', '9deg'],
                          }),
                        },
                      ],
                    },
                  ]}
                >
                  <SwipeCard task={swipeTask} opsDomain={opsDomain} />
                </Animated.View>
                </View>

                {swipeHint ? (
                  <View style={styles.swipeHintPill}>
                    <Text style={styles.swipeHintText}>{swipeHint}</Text>
                  </View>
                ) : null}

                <Text style={styles.swipeMeta}>
                  Pending {tasks.length}
                </Text>
            </View>
          ) : (
            <ScrollView
              contentContainerStyle={styles.emptyWrap}
              refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={colors.primary} />}
            >
              <View style={styles.emptyCard}>
                <Icon name="inbox" size={28} color={colors.mutedForeground} />
                <Text style={styles.emptyTitle}>No pending tasks</Text>
                <Text style={styles.emptyText}>Switch workspace, profile, or refresh.</Text>
              </View>
            </ScrollView>
          )}

          <View style={styles.swipeActionDock}>
            <MobileActionBar
              compact={compactUi}
              onReject={() => void commitSwipe('left')}
              onSkip={() => void commitSwipe('up')}
              onContext={() => void commitSwipe('down')}
              onApprove={() => void commitSwipe('right')}
            />
          </View>
        </View>
      ) : viewMode === 'list' ? (
        <View style={{ flex: 1 }}>
          <View style={styles.selectRow}>
            <TouchableOpacity
              style={[styles.selectBtn, selectionMode && styles.selectBtnActive]}
              onPress={() => {
                if (selectionMode) clearSelection();
                else setSelectionMode(true);
              }}
            >
              <Text style={[styles.selectBtnText, selectionMode && styles.selectBtnTextActive]}>{selectionMode ? 'Done' : 'Select'}</Text>
            </TouchableOpacity>

            <TouchableOpacity style={styles.selectBtn} onPress={selectAllVisible}>
              <Text style={styles.selectBtnText}>Select all</Text>
            </TouchableOpacity>

            {selectionMode && selectedIds.size > 0 ? (
              <TouchableOpacity style={styles.selectBtn} onPress={clearSelection}>
                <Text style={styles.selectBtnText}>Clear ({selectedIds.size})</Text>
              </TouchableOpacity>
            ) : null}
          </View>

          {selectionMode && selectedIds.size > 0 ? (
            <View style={styles.bulkRow}>
              <TouchableOpacity style={[styles.bulkBtn, styles.bulkApprove]} onPress={() => void bulkUpdate('approved')}>
                <Text style={[styles.bulkBtnText, { color: colors.success }]}>Approve</Text>
              </TouchableOpacity>
              <TouchableOpacity style={[styles.bulkBtn, styles.bulkReject]} onPress={() => void bulkUpdate('rejected')}>
                <Text style={[styles.bulkBtnText, { color: colors.reject }]}>Reject</Text>
              </TouchableOpacity>
            </View>
          ) : null}

          <FlatList
            data={listData}
            keyExtractor={(task) => task.id}
            contentContainerStyle={styles.listContent}
            refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={colors.primary} />}
            renderItem={({ item }) => {
              const confidence = clamp(item.confidence_score);
              const amount = opsDomain === 'finance' ? amountLabel(item) : '';
              const selected = selectedIds.has(item.id);
              return (
                <TouchableOpacity
                  style={[styles.listCard, selected && styles.listCardSelected]}
                  onPress={() => {
                    if (selectionMode) {
                      toggleSelectItem(item.id);
                      return;
                    }
                    navigation.navigate('TaskDetail', { taskId: item.id, opsDomain });
                  }}
                  onLongPress={() => {
                    if (!selectionMode) setSelectionMode(true);
                    toggleSelectItem(item.id);
                  }}
                  activeOpacity={0.78}
                >
                  <View style={styles.listCardTop}>
                    <Text style={styles.listCardTitle} numberOfLines={2}>{item.summary || item.task_type}</Text>
                    <Text style={styles.listCardPercent}>{confidence}%</Text>
                  </View>
                  <Text style={styles.listCardMeta}>
                    {String(item.task_type || '').replace(/_/g, ' ')}
                    {amount ? ` · ${amount}` : ''}
                  </Text>
                  <View style={styles.listConfTrack}>
                    <View style={[styles.listConfFill, { width: `${confidence}%`, backgroundColor: confidence >= 70 ? colors.successStrong : colors.reject }]} />
                  </View>
                </TouchableOpacity>
              );
            }}
            ListEmptyComponent={
              <View style={styles.emptyCard}>
                <Icon name="inbox" size={28} color={colors.mutedForeground} />
                <Text style={styles.emptyTitle}>No tasks</Text>
                <Text style={styles.emptyText}>Try clearing filters or refreshing.</Text>
              </View>
            }
          />
        </View>
      ) : (
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.boardOuter}>
          {boardLanes.map((lane) => {
            const laneTasks = boardGroups[lane.id] || [];
            const showLeasedSyncAction = opsDomain === 'finance' && lane.id === 'leased';
            return (
              <View key={lane.id} style={styles.boardCol}>
                <View style={styles.boardColHeader}>
                  <View style={[styles.boardDot, { backgroundColor: lane.dot }]} />
                  <Text style={styles.boardColTitle}>{lane.label}</Text>
                  <View style={styles.boardCountBubble}>
                    <Text style={styles.boardCountText}>{laneTasks.length}</Text>
                  </View>
                  {showLeasedSyncAction ? (
                    <TouchableOpacity
                      onPress={() => void onLeasedLaneSync()}
                      disabled={leasedLaneSyncing}
                      style={[styles.boardSyncBtn, leasedLaneSyncing && styles.boardSyncBtnDisabled]}
                      accessibilityLabel={`Sync leased lane tasks for ${currentMonthKey}`}
                    >
                      {leasedLaneSyncing ? (
                        <ActivityIndicator size="small" color={colors.mutedForeground} />
                      ) : (
                        <View style={styles.boardSyncGlyph}>
                          <Icon name="refresh-cw" size={13} color={colors.mutedForeground} />
                          <View style={styles.boardSyncGlyphOverlay}>
                            <Icon name="zap" size={8} color={colors.mutedForeground} />
                          </View>
                        </View>
                      )}
                    </TouchableOpacity>
                  ) : null}
                </View>

                <ScrollView showsVerticalScrollIndicator={false} contentContainerStyle={styles.boardCardsWrap}>
                  {laneTasks.map((task) => {
                    const chip = typeChip(task.task_type, opsDomain);
                    const confidence = clamp(task.confidence_score);
                    return (
                      <TouchableOpacity
                        key={task.id}
                        onPress={() => navigation.navigate('TaskDetail', { taskId: task.id, opsDomain })}
                        activeOpacity={0.8}
                      >
                        <MobileCard style={styles.boardCard}>
                          <View style={[styles.typeChip, { backgroundColor: chip.bg, borderColor: chip.border, alignSelf: 'flex-start' }]}>
                            <Icon name={chip.icon} size={11} color={chip.textColor} />
                            <Text style={[styles.typeChipText, { color: chip.textColor }]} numberOfLines={1}>
                              {chip.label}
                            </Text>
                          </View>
                          <Text style={styles.boardCardTitle} numberOfLines={2}>{task.summary || task.task_type}</Text>
                          <Text style={styles.boardCardMeta}>Confidence</Text>
                          <View style={styles.listConfTrack}>
                            <View
                              style={[
                                styles.listConfFill,
                                {
                                  width: `${confidence}%`,
                                  backgroundColor: confidence >= 70 ? colors.successStrong : colors.reject,
                                },
                              ]}
                            />
                          </View>
                        </MobileCard>
                      </TouchableOpacity>
                    );
                  })}
                  {laneTasks.length === 0 ? (
                    <View style={styles.boardEmpty}>
                      <Text style={styles.boardEmptyText}>No tasks</Text>
                    </View>
                  ) : null}
                </ScrollView>
              </View>
            );
          })}
        </ScrollView>
      )}

      <BusinessSheet
        visible={businessOpen}
        profiles={profiles}
        selectedProfileId={selectedProfileId}
        opsDomain={opsDomain}
        workspaceOptions={workspaceOptions}
        compact={compactUi}
        short={shortHeight}
        onSelectProfile={(id) => {
          void setSelectedProfileId(id);
          setBusinessOpen(false);
        }}
        onSelectDomain={(nextDomain) => {
          void setOpsDomain(nextDomain);
          setBusinessOpen(false);
        }}
        onClose={() => setBusinessOpen(false)}
      />

      <FilterSheet
        visible={filtersOpen}
        filters={filters}
        statusOptions={statusOptions}
        typeOptions={typeOptions}
        compact={compactUi}
        short={shortHeight}
        onToggleStatus={(id) => {
          setFilters((prev) => {
            const exists = prev.status.includes(id);
            return {
              ...prev,
              status: exists ? prev.status.filter((row) => row !== id) : [...prev.status, id],
            };
          });
        }}
        onClearStatus={() => {
          setFilters((prev) => ({ ...prev, status: [] }));
        }}
        onToggleType={toggleTypeFilter}
        onSelectConfidence={setConfidenceRange}
        onReset={resetFilters}
        onClose={() => setFiltersOpen(false)}
      />
    </SafeAreaView>
  );
}

function SwipeCard({
  task,
  opsDomain,
}: {
  task: Task;
  opsDomain: OpsDomain;
}) {
  const chip = typeChip(task.task_type, opsDomain);
  const confidence = clamp(task.confidence_score);
  const fields = extractedFields(task);
  const extracted = (task.extracted_data || {}) as Record<string, unknown>;
  const taskType = String(task.task_type || '').toLowerCase();
  const domainRaw = String(extracted.ops_domain || extracted.domain || '').toLowerCase();
  const isGrowthTask = opsDomain === 'growth' || taskType.includes('growth') || domainRaw === 'growth_ops';
  const isEngineeringTask =
    opsDomain === 'engineering' ||
    taskType.includes('engineering') ||
    taskType.includes('developer') ||
    taskType.includes('linear') ||
    domainRaw === 'engineering_ops';
  const showAmount = opsDomain === 'finance' && !isGrowthTask && !isEngineeringTask;
  const amount = showAmount ? amountLabel(task) : '';
  const execMode = String(extracted.execution_mode ?? extracted.mode ?? '').toLowerCase();
  const showBrowserChip = execMode === 'browser';
  const showApiChip = execMode === 'api';
  const rawTags = Array.isArray(task.tags) ? task.tags.map((tag) => String(tag).toLowerCase().trim()).filter(Boolean) : [];
  const badges: Array<{ label: string; tone: 'info' | 'success' }> = [];
  const growthRec = growthRecommendation(extracted);
  const engineeringPrio = engineeringPriority(task);
  const fallbackStatusTag = String(task.status || '').toLowerCase().trim();
  const visibleTaskTags = rawTags.filter((tag) => {
    if (!tag) return false;
    if (tag === 'growth_ops') return false;
    if (tag.startsWith('growth_stage:')) return false;
    return true;
  });
  if (isEngineeringTask && visibleTaskTags.length === 0) {
    if (domainRaw) visibleTaskTags.push(domainRaw);
    if (fallbackStatusTag === 'leased') visibleTaskTags.push('executing');
    else if (fallbackStatusTag) visibleTaskTags.push(fallbackStatusTag);
  }
  const recommendationTone: Record<
    'respond' | 'qualify' | 'monitor' | 'ignore',
    { bg: string; border: string; text: string }
  > = {
    respond: { bg: colors.successSoft, border: colors.successBorder, text: colors.success },
    qualify: { bg: 'rgba(59,130,246,0.12)', border: 'rgba(59,130,246,0.30)', text: '#1d4ed8' },
    monitor: { bg: colors.warningSoft, border: colors.warningBorder, text: colors.warning },
    ignore: { bg: colors.secondary, border: colors.border, text: colors.mutedForeground },
  };
  const priorityTone: Record<'urgent' | 'high' | 'normal' | 'low' | 'none', { bg: string; border: string; text: string }> =
    {
      urgent: { bg: colors.rejectSoft, border: colors.rejectBorder, text: colors.reject },
      high: { bg: '#ffedd5', border: '#fdba74', text: '#c2410c' },
      normal: { bg: '#dbeafe', border: '#bfdbfe', text: '#1d4ed8' },
      low: { bg: colors.successSoft, border: colors.successBorder, text: colors.success },
      none: { bg: colors.secondary, border: colors.border, text: colors.mutedForeground },
    };
  const vendorLabel = isEngineeringTask ? 'Issue' : isGrowthTask ? 'Source' : 'Vendor';
  const categoryLabel = isEngineeringTask ? 'State' : isGrowthTask ? 'Stage' : 'Category';
  const dateLabel = isEngineeringTask ? 'Updated' : isGrowthTask ? 'Captured' : 'Date';
  const descriptionLabel = isGrowthTask ? 'Post Context' : 'Description';
  const dateValue = isGrowthTask || isEngineeringTask ? fields.date : formatDate(fields.date);
  const externalUrl = String(extracted.external_url || '').trim();
  const originalPostUrl = String(extracted.original_post_url || '').trim();
  const linkText = externalUrl
    ? isEngineeringTask
      ? 'Open Linear issue'
      : 'Open source post'
    : originalPostUrl
      ? 'Open source post'
      : '';

  if (rawTags.some((tag) => tag.includes('invoice'))) {
    badges.push({ label: 'Invoice Found', tone: 'info' });
  }
  if (rawTags.some((tag) => tag.includes('auto') || tag.includes('match'))) {
    badges.push({ label: 'Auto-matched', tone: 'success' });
  }
  if (badges.length === 0 && opsDomain === 'finance') {
    badges.push({ label: 'Invoice Found', tone: 'info' }, { label: 'Auto-matched', tone: 'success' });
  }

  return (
    <View pointerEvents="none" style={styles.swipeCard}>
      <View style={styles.swipeTopRow}>
        <View style={[styles.swipeTypeChip, { backgroundColor: chip.bg, borderColor: chip.border }]}>
          <Icon name={chip.icon} size={12} color={chip.textColor} />
          <Text style={[styles.swipeTypeChipText, { color: chip.textColor }]}>{chip.label}</Text>
        </View>
        {task.created_at ? (
          <View style={styles.ageWrap}>
            <Icon name="clock" size={13} color={colors.mutedForeground} />
            <Text style={styles.ageText}>{formatAgo(task.created_at)}</Text>
          </View>
        ) : null}
      </View>

      {showBrowserChip ? (
        <View style={styles.browserChip}>
          <Icon name="globe" size={11} color="#7c3aed" />
          <Text style={styles.browserChipText}>Browser</Text>
        </View>
      ) : null}
      {showApiChip ? (
        <View style={styles.apiChip}>
          <Icon name="layers" size={11} color="#475569" />
          <Text style={styles.apiChipText}>API</Text>
        </View>
      ) : null}

      <Text style={styles.swipeTitle}>{task.summary || task.task_type}</Text>

      {opsDomain === 'finance' && badges.length > 0 ? (
        <View style={styles.badgesRow}>
          {badges.slice(0, 2).map((badge) => (
            <View key={badge.label} style={[styles.badgeChip, badge.tone === 'success' ? styles.badgeChipSuccess : styles.badgeChipInfo]}>
              <Icon name="tag" size={11} color={badge.tone === 'success' ? colors.success : '#1d4ed8'} />
              <Text style={[styles.badgeChipText, { color: badge.tone === 'success' ? colors.success : '#1d4ed8' }]}>{badge.label}</Text>
            </View>
          ))}
        </View>
      ) : null}
      {opsDomain !== 'finance' && visibleTaskTags.length > 0 ? (
        <View style={styles.taskTagRow}>
          {visibleTaskTags.slice(0, 3).map((tag) => (
            <View key={tag} style={styles.taskTagChip}>
              <Icon name="tag" size={10} color={colors.mutedForeground} />
              <Text style={styles.taskTagChipText}>{tag}</Text>
            </View>
          ))}
        </View>
      ) : null}

      <View style={styles.swipeDivider} />

      {showAmount ? (
        <View style={styles.amountRow}>
          <Text style={styles.amountLabel}>Amount</Text>
          <Text style={styles.amountValue}>{amount || '—'}</Text>
        </View>
      ) : isGrowthTask ? (
        <View style={styles.signalRecommendationRow}>
          <Text style={styles.signalRecommendationLabel}>Recommendation</Text>
          <View style={styles.signalRecommendationRight}>
            {typeof growthRec.intentScore === 'number' ? (
              <Text style={styles.signalRecommendationScore}>{growthRec.intentScore}</Text>
            ) : null}
            <View
              style={[
                styles.signalRecommendationPill,
                {
                  backgroundColor: recommendationTone[growthRec.tone].bg,
                  borderColor: recommendationTone[growthRec.tone].border,
                },
              ]}
            >
              <Text
                style={[
                  styles.signalRecommendationPillText,
                  { color: recommendationTone[growthRec.tone].text },
                ]}
              >
                {growthRec.label}
              </Text>
            </View>
          </View>
        </View>
      ) : isEngineeringTask ? (
        <View style={styles.priorityRow}>
          <Text style={styles.priorityLabel}>Priority</Text>
          <View
            style={[
              styles.priorityBadge,
              {
                backgroundColor: priorityTone[engineeringPrio.tone].bg,
                borderColor: priorityTone[engineeringPrio.tone].border,
              },
            ]}
          >
            <Text style={[styles.priorityBadgeText, { color: priorityTone[engineeringPrio.tone].text }]}>
              {engineeringPrio.label}
            </Text>
          </View>
        </View>
      ) : null}

      <View style={styles.dataGrid}>
        <View style={styles.dataGridRow}>
          <View style={styles.dataCell}>
            <Text style={styles.dataCellLabel}>{vendorLabel}</Text>
            <Text style={styles.dataCellValue} numberOfLines={2}>{fields.vendor || 'Not available'}</Text>
          </View>
          <View style={styles.dataCell}>
            <Text style={styles.dataCellLabel}>{categoryLabel}</Text>
            <Text style={styles.dataCellValue} numberOfLines={2}>{fields.category || '—'}</Text>
          </View>
        </View>

        <View style={styles.dataGridRow}>
          <View style={styles.dataCell}>
            <Text style={styles.dataCellLabel}>{dateLabel}</Text>
            <Text style={styles.dataCellValue}>{dateValue || '—'}</Text>
          </View>
          <View style={styles.dataCellGhost} />
        </View>

        <View style={styles.dataCellFull}>
          <Text style={styles.dataCellLabel}>{descriptionLabel}</Text>
          <Text style={styles.dataCellValueMuted} numberOfLines={3}>{fields.description || 'No extracted context'}</Text>
          {linkText ? (
            <View style={styles.descriptionLinkRow}>
              <Text style={styles.descriptionLinkText}>{linkText}</Text>
              <Icon name="link" size={11} color={colors.mutedForeground} />
            </View>
          ) : null}
        </View>
      </View>

      <View style={styles.swipeBodySpacer} />

      <View style={styles.confidenceSection}>
        <View style={styles.confidenceFooter}>
          <View style={styles.confidenceLeft}>
            <Icon name={confidence >= 70 ? 'trending-up' : 'trending-down'} size={18} color={confidence >= 70 ? colors.success : colors.reject} />
            <Text style={[styles.confidenceText, { color: confidence >= 70 ? colors.success : colors.reject }]}>{confidence}% Confidence</Text>
          </View>
          <Text style={styles.confidenceId}>ID: {shortId(task.id)}</Text>
        </View>

        <View style={styles.confidenceTrack}>
          <View style={[styles.confidenceFill, { width: `${confidence}%`, backgroundColor: confidence >= 70 ? colors.successStrong : colors.reject }]} />
        </View>
      </View>
    </View>
  );
}

function BusinessSheet({
  visible,
  profiles,
  selectedProfileId,
  opsDomain,
  workspaceOptions,
  compact,
  short,
  onSelectProfile,
  onSelectDomain,
  onClose,
}: {
  visible: boolean;
  profiles: Array<{ id: string; name: string; industry?: string | null }>;
  selectedProfileId: string | null;
  opsDomain: OpsDomain;
  workspaceOptions: Array<{ value: OpsDomain; label: string; preview?: boolean }>;
  compact: boolean;
  short: boolean;
  onSelectProfile: (id: string) => void;
  onSelectDomain: (domain: OpsDomain) => void;
  onClose: () => void;
}) {
  const stopSheetDismiss = (event: GestureResponderEvent) => {
    event.stopPropagation();
  };

  return (
    <Modal visible={visible} transparent animationType="slide" presentationStyle="overFullScreen" onRequestClose={onClose}>
      <Pressable style={styles.sheetBackdrop} onPress={onClose}>
        <Pressable
          style={[styles.sheet, compact && styles.sheetCompact, short && styles.sheetShort]}
          onPress={stopSheetDismiss}
        >
          <View style={[styles.sheetHeader, compact && styles.sheetHeaderCompact]}>
            <View style={styles.sheetHeadingWrap}>
              <View style={styles.sheetTitleRow}>
                <Icon name="building-2" size={15} color={colors.mutedForeground} />
                <Text style={styles.sheetTitle}>Business</Text>
              </View>
              <Text style={styles.sheetSubtitle}>Switch company and workspace</Text>
            </View>
            <TouchableOpacity style={styles.sheetClose} onPress={onClose}>
              <Icon name="x" size={16} color={colors.foreground} />
            </TouchableOpacity>
          </View>

          <ScrollView contentContainerStyle={[styles.sheetBody, compact && styles.sheetBodyCompact]}>
            {profiles.length === 0 ? (
              <View style={styles.profileEmptyCard}>
                <Text style={styles.profileEmptyTitle}>No business profiles</Text>
                <Text style={styles.profileEmptyText}>Create or join a business profile to load workspace tasks.</Text>
              </View>
            ) : null}

            {profiles.map((profile) => {
              const active = profile.id === selectedProfileId;
              return (
                <TouchableOpacity
                  key={profile.id}
                  style={[styles.profileCard, active && styles.profileCardActive]}
                  onPress={() => onSelectProfile(profile.id)}
                >
                  <View style={{ flex: 1 }}>
                    <Text style={styles.profileName}>{profile.name}</Text>
                    <Text style={styles.profileIndustry}>{profile.industry || 'Technology'}</Text>
                  </View>
                  {active ? <Icon name="check" size={16} color={colors.foreground} /> : null}
                </TouchableOpacity>
              );
            })}

            <View style={styles.workspaceBlock}>
              <Text style={styles.workspaceLabel}>OPS WORKSPACE</Text>
              <View style={styles.workspaceRow}>
                {workspaceOptions.map((domain) => {
                  const active = opsDomain === domain.value;
                  return (
                    <TouchableOpacity
                      key={domain.value}
                      style={[styles.workspacePill, compact && styles.workspacePillCompact, active && styles.workspacePillActive]}
                      onPress={() => onSelectDomain(domain.value)}
                    >
                      <View style={styles.workspacePillContent}>
                        <Text style={[styles.workspacePillText, compact && styles.workspacePillTextCompact, active && styles.workspacePillTextActive]}>{domain.label}</Text>
                        {domain.preview ? (
                          <View style={styles.workspacePreviewBadge}>
                            <Text style={styles.workspacePreviewBadgeText}>Preview</Text>
                          </View>
                        ) : null}
                      </View>
                    </TouchableOpacity>
                  );
                })}
              </View>
              <Text style={styles.workspaceHint}>Workspace is part of the company switcher.</Text>
            </View>
          </ScrollView>
        </Pressable>
      </Pressable>
    </Modal>
  );
}

function MonthSheet({
  visible,
  monthScope,
  compact,
  short,
  onSelectMonth,
  onClose,
}: {
  visible: boolean;
  monthScope: MonthScope;
  compact: boolean;
  short: boolean;
  onSelectMonth: (month: number) => void;
  onClose: () => void;
}) {
  const stopSheetDismiss = (event: GestureResponderEvent) => {
    event.stopPropagation();
  };

  return (
    <Modal visible={visible} transparent animationType="slide" presentationStyle="overFullScreen" onRequestClose={onClose}>
      <Pressable style={styles.sheetBackdrop} onPress={onClose}>
        <Pressable
          style={[styles.sheetSmall, compact && styles.sheetSmallCompact, short && styles.sheetSmallShort]}
          onPress={stopSheetDismiss}
        >
          <View style={[styles.sheetHeader, compact && styles.sheetHeaderCompact]}>
            <View>
              <Text style={styles.sheetTitle}>Month</Text>
              <Text style={styles.sheetSubtitle}>{monthLabel(monthScope)}</Text>
            </View>
            <TouchableOpacity style={styles.sheetClose} onPress={onClose}>
              <Icon name="x" size={16} color={colors.foreground} />
            </TouchableOpacity>
          </View>

          <View style={[styles.monthGrid, compact && styles.monthGridCompact]}>
            {Array.from({ length: 4 }).map((_, rowIdx) => (
              <View key={`month-row-${rowIdx}`} style={styles.monthGridRow}>
                {MONTHS.slice(rowIdx * 3, rowIdx * 3 + 3).map((monthName, colIdx) => {
                  const value = rowIdx * 3 + colIdx + 1;
                  const active = monthScope.month === value;
                  return (
                    <TouchableOpacity key={monthName} style={[styles.monthCell, compact && styles.monthCellCompact, active && styles.monthCellActive]} onPress={() => onSelectMonth(value)}>
                      <Text style={[styles.monthCellText, compact && styles.monthCellTextCompact, active && styles.monthCellTextActive]}>{monthName}</Text>
                    </TouchableOpacity>
                  );
                })}
              </View>
            ))}
          </View>
        </Pressable>
      </Pressable>
    </Modal>
  );
}

function FilterSheet({
  visible,
  filters,
  statusOptions,
  typeOptions,
  compact,
  short,
  onToggleStatus,
  onClearStatus,
  onToggleType,
  onSelectConfidence,
  onReset,
  onClose,
}: {
  visible: boolean;
  filters: MobileTaskFiltersState;
  statusOptions: Array<{ id: string; label: string }>;
  typeOptions: Array<{ id: string; label: string; icon: IconName }>;
  compact: boolean;
  short: boolean;
  onToggleStatus: (id: string) => void;
  onClearStatus: () => void;
  onToggleType: (id: string) => void;
  onSelectConfidence: (range: [number, number]) => void;
  onReset: () => void;
  onClose: () => void;
}) {
  const stopSheetDismiss = (event: GestureResponderEvent) => {
    event.stopPropagation();
  };

  return (
    <Modal visible={visible} transparent animationType="slide" presentationStyle="overFullScreen" onRequestClose={onClose}>
      <Pressable style={styles.sheetBackdrop} onPress={onClose}>
        <Pressable
          style={[styles.sheetLarge, compact && styles.sheetLargeCompact, short && styles.sheetLargeShort]}
          onPress={stopSheetDismiss}
        >
          <View style={[styles.sheetHeader, compact && styles.sheetHeaderCompact]}>
            <View>
              <Text style={styles.sheetTitle}>Filter Tasks</Text>
              <Text style={styles.sheetSubtitle}>Refine what you see on Home</Text>
            </View>
            <View style={styles.sheetHeaderActions}>
              <TouchableOpacity onPress={onReset}>
                <Text style={styles.resetText}>Reset</Text>
              </TouchableOpacity>
              <TouchableOpacity style={styles.sheetClose} onPress={onClose}>
                <Icon name="x" size={16} color={colors.foreground} />
              </TouchableOpacity>
            </View>
          </View>

          <ScrollView contentContainerStyle={[styles.sheetBody, compact && styles.sheetBodyCompact]}>
            <Text style={styles.filterLabel}>STATUS</Text>
            <View style={styles.filterRowWrap}>
              <TouchableOpacity
                style={[styles.filterPill, filters.status.length === 0 && styles.filterPillActive]}
                onPress={onClearStatus}
              >
                <Text style={[styles.filterPillText, filters.status.length === 0 && styles.filterPillTextActive]}>All</Text>
              </TouchableOpacity>

              {statusOptions.map((option) => {
                const active = filters.status.includes(option.id);
                return (
                  <TouchableOpacity key={option.id} style={[styles.filterPill, active && styles.filterPillActive]} onPress={() => onToggleStatus(option.id)}>
                    <Text style={[styles.filterPillText, active && styles.filterPillTextActive]}>{option.label}</Text>
                  </TouchableOpacity>
                );
              })}
            </View>

            <Text style={styles.filterLabel}>TYPE</Text>
            <View style={styles.filterRowWrap}>
              {typeOptions.map((option) => {
                const active = filters.type.includes(option.id);
                return (
                  <TouchableOpacity key={option.id} style={[styles.filterTypeChip, active && styles.filterTypeChipActive]} onPress={() => onToggleType(option.id)}>
                    <Icon name={option.icon} size={14} color={active ? colors.foreground : colors.mutedForeground} />
                    <Text style={[styles.filterTypeText, active && styles.filterTypeTextActive]}>{option.label}</Text>
                  </TouchableOpacity>
                );
              })}
            </View>

            <Text style={styles.filterLabel}>CONFIDENCE</Text>
            {CONFIDENCE_OPTIONS.map((option) => {
              const active = filters.confidenceRange[0] === option.range[0] && filters.confidenceRange[1] === option.range[1];
              return (
                <TouchableOpacity
                  key={option.id}
                  style={[styles.confidenceItem, active && styles.confidenceItemActive]}
                  onPress={() => onSelectConfidence(option.range)}
                >
                  <View style={styles.confidenceIconWrap}>
                    <Icon name={option.icon} size={16} color={option.color} />
                  </View>
                  <View style={{ flex: 1 }}>
                    <Text style={styles.confidenceLabel}>{option.label}</Text>
                    <Text style={styles.confidenceSub}>Tap to toggle</Text>
                  </View>
                </TouchableOpacity>
              );
            })}
          </ScrollView>

          <View style={styles.sheetFooter}>
            <TouchableOpacity style={styles.applyBtn} onPress={onClose}>
              <Text style={styles.applyBtnText}>Apply Filters</Text>
            </TouchableOpacity>
          </View>
        </Pressable>
      </Pressable>
    </Modal>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center' },

  topBar: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: spacing.md,
    paddingTop: spacing.sm,
    paddingBottom: spacing.xs,
  },
  topBarCompact: {
    paddingTop: spacing.xs,
    paddingBottom: spacing.xxs,
  },
  headerChip: {
    minHeight: mobileMetrics.headerControlHeight,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.lg,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  headerChipCompact: {
    minHeight: 38,
    paddingHorizontal: spacing.md,
  },
  headerChipCompany: {
    flex: 2,
    minWidth: 0,
  },
  topBarModeSlot: {
    flex: 1.35,
    minWidth: 0,
    marginLeft: spacing.sm,
  },
  topBarModeControl: {
    width: '100%',
  },
  topBarSpacer: {
    flex: 1,
  },
  topBarSpacerCompact: {
    flex: 1,
  },
  headerChipMonth: {
    flex: 1,
    minWidth: 0,
  },
  headerChipText: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontWeight: '600',
    fontSize: 13,
    lineHeight: 18,
    flexShrink: 1,
  },
  headerChipTextCompact: {
    fontSize: 12,
    lineHeight: 16,
  },
  screenHeaderCard: {
    marginHorizontal: spacing.md,
    marginBottom: spacing.sm,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.borderSoft,
    backgroundColor: colors.cardMuted,
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.lg,
    gap: spacing.sm,
  },
  screenHeaderCardCompact: {
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.md,
    gap: spacing.xs,
  },
  screenHeaderMetaRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.sm,
  },
  screenHeaderMetaChip: {
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.borderSoft,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
  },
  screenHeaderMetaChipText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '700',
  },
  screenHeaderTitle: {
    ...typography.h3,
    color: colors.foreground,
    fontSize: 24,
    lineHeight: 30,
    fontWeight: '700',
  },
  screenHeaderSubtitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
  },
  screenHeaderBody: {
    ...typography.body,
    color: colors.mutedForeground,
    fontSize: 15,
    lineHeight: 22,
  },
  screenHeaderSummaryRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.sm,
    paddingTop: spacing.xs,
  },
  screenHeaderSummaryChip: {
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
  },
  screenHeaderSummaryChipText: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontWeight: '600',
  },

  toolbar: {
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    paddingHorizontal: spacing.sm,
    paddingTop: spacing.xs,
    paddingBottom: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.xs,
  },
  toolbarCompact: {
    paddingTop: spacing.xxs,
    paddingBottom: spacing.xs,
    gap: spacing.xs,
  },
  toolbarSegmentSlot: { flex: 3, minWidth: 0 },
  toolbarSegmentControl: { width: '100%' },
  toolbarIconSlot: { flex: 1, minWidth: 0 },
  toolbarPillSlot: { flex: 2, minWidth: 0 },
  iconBtn: {
    width: 34,
    height: mobileMetrics.segmentedControlHeight,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
  },
  iconBtnFill: {
    width: '100%',
  },
  iconBtnCompact: {
    height: mobileMetrics.segmentedControlHeight,
  },
  statusPill: {
    minHeight: mobileMetrics.segmentedControlHeight,
    borderRadius: radii.md,
    borderWidth: 1,
    paddingHorizontal: 8,
    alignItems: 'center',
    justifyContent: 'center',
  },
  statusPillFill: {
    width: '100%',
  },
  statusPillCompact: {
    minHeight: mobileMetrics.segmentedControlHeight,
    paddingHorizontal: 8,
    borderRadius: radii.md,
  },
  statusPillText: {
    ...typography.caption,
    fontSize: 11,
    lineHeight: 14,
    fontWeight: '700',
    textAlign: 'center',
  },
  statusPillTextCompact: {
    fontSize: 11,
    lineHeight: 14,
  },

  inlineError: {
    ...typography.caption,
    color: colors.destructive,
    marginHorizontal: spacing.lg,
    marginTop: spacing.sm,
  },

  swipeRoot: {
    flex: 1,
    position: 'relative',
  },
  swipeCardArea: {
    flex: 1,
    paddingHorizontal: spacing.md,
    paddingTop: spacing.md,
    paddingBottom: mobileMetrics.actionButtonHeight + 22,
    gap: spacing.sm,
  },
  swipeCardAreaCompact: {
    paddingHorizontal: spacing.sm,
    paddingTop: spacing.sm,
  },
  swipeCardAreaShort: {
    paddingBottom: mobileMetrics.actionButtonHeight + 14,
  },
  swipeStage: {
    flex: 1,
    position: 'relative',
    borderRadius: radii.lg,
    overflow: 'hidden',
  },
  swipeOverlay: {
    ...StyleSheet.absoluteFillObject,
    borderRadius: radii.lg,
    zIndex: 1,
  },
  swipeOverlayApprove: {
    backgroundColor: 'rgba(0, 201, 80, 0.20)',
    alignItems: 'flex-end',
    justifyContent: 'center',
    paddingRight: spacing.xl,
  },
  swipeOverlayReject: {
    backgroundColor: 'rgba(193, 0, 7, 0.20)',
    alignItems: 'flex-start',
    justifyContent: 'center',
    paddingLeft: spacing.xl,
  },
  swipeOverlaySkip: {
    backgroundColor: 'rgba(100, 116, 139, 0.20)',
    alignItems: 'center',
    justifyContent: 'flex-start',
    paddingTop: spacing.xl,
  },
  swipeOverlayContext: {
    backgroundColor: 'rgba(199, 158, 122, 0.20)',
    alignItems: 'center',
    justifyContent: 'flex-end',
    paddingBottom: spacing.xl,
  },
  swipeOverlayBubble: {
    width: 48,
    height: 48,
    borderRadius: 24,
    alignItems: 'center',
    justifyContent: 'center',
  },
  swipeOverlayBubbleApprove: { backgroundColor: colors.successStrong },
  swipeOverlayBubbleReject: { backgroundColor: colors.reject },
  swipeOverlayBubbleSkip: { backgroundColor: '#64748b' },
  swipeOverlayBubbleContext: { backgroundColor: colors.primary },
  swipeCardMotion: {
    flex: 1,
    borderRadius: radii.lg,
    zIndex: 5,
  },
  swipeCard: {
    flex: 1,
    borderRadius: mobileMetrics.taskCardRadius,
    borderWidth: 1.5,
    borderColor: colors.successBorder,
    backgroundColor: colors.card,
    padding: spacing.md,
    gap: spacing.sm,
    shadowColor: '#000',
    shadowOpacity: 0.06,
    shadowRadius: 5,
    shadowOffset: { width: 0, height: 2 },
    elevation: 2,
  },
  swipeTopRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  ageWrap: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  ageText: { ...typography.caption, color: colors.mutedForeground },
  swipeTitle: { ...typography.h3, color: colors.foreground, lineHeight: 36 },
  swipeDivider: { height: 1, backgroundColor: colors.border },

  swipeTypeChip: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
    borderRadius: radii.pill,
    borderWidth: 1,
    minHeight: 34,
    paddingHorizontal: 12,
    paddingVertical: 6,
  },
  swipeTypeChipText: { ...typography.bodyStrong, fontWeight: '600' },
  browserChip: {
    alignSelf: 'flex-start',
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    borderRadius: radii.sm,
    backgroundColor: '#eee9ff',
    minHeight: 28,
    paddingHorizontal: 10,
    marginTop: -2,
  },
  browserChipText: {
    ...typography.caption,
    color: '#6d28d9',
    fontWeight: '600',
  },
  apiChip: {
    alignSelf: 'flex-start',
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: 'rgba(100,116,139,0.35)',
    backgroundColor: 'rgba(100,116,139,0.12)',
    minHeight: 28,
    paddingHorizontal: 10,
    marginTop: -2,
  },
  apiChipText: {
    ...typography.caption,
    color: '#475569',
    fontWeight: '600',
  },
  badgesRow: {
    flexDirection: 'row',
    gap: spacing.sm,
    flexWrap: 'wrap',
    marginTop: 2,
  },
  badgeChip: {
    minHeight: 28,
    borderRadius: radii.pill,
    paddingHorizontal: 10,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
  },
  badgeChipInfo: {
    backgroundColor: '#dbeafe',
  },
  badgeChipSuccess: {
    backgroundColor: '#c6f6d5',
  },
  badgeChipText: {
    ...typography.caption,
    fontWeight: '600',
  },
  taskTagRow: {
    flexDirection: 'row',
    gap: spacing.xs,
    flexWrap: 'wrap',
    marginTop: 2,
  },
  taskTagChip: {
    minHeight: 24,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    paddingHorizontal: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
  },
  taskTagChipText: { ...typography.caption, color: colors.mutedForeground, fontSize: 11, lineHeight: 14 },

  typeChip: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
    borderRadius: radii.pill,
    borderWidth: 1,
    paddingHorizontal: spacing.sm,
    paddingVertical: 4,
  },
  typeChipText: { ...typography.caption, fontWeight: '600' },

  amountRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  amountLabel: { ...typography.h2, color: colors.mutedForeground, fontWeight: '500' },
  amountValue: { ...typography.h1, color: colors.foreground, fontWeight: '700' },
  signalRecommendationRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: spacing.sm },
  signalRecommendationLabel: { ...typography.body, color: colors.mutedForeground, fontSize: 18, lineHeight: 26 },
  signalRecommendationRight: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  signalRecommendationScore: { ...typography.caption, color: colors.foreground, fontWeight: '700' },
  signalRecommendationPill: {
    borderRadius: radii.xs,
    borderWidth: 1,
    minHeight: 24,
    paddingHorizontal: spacing.xs,
    alignItems: 'center',
    justifyContent: 'center',
  },
  signalRecommendationPillText: { ...typography.caption, fontSize: 11, lineHeight: 14, fontWeight: '700' },
  priorityRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: spacing.sm },
  priorityLabel: { ...typography.body, color: colors.mutedForeground, fontSize: 18, lineHeight: 26 },
  priorityBadge: {
    borderRadius: radii.pill,
    borderWidth: 1,
    minHeight: 24,
    paddingHorizontal: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  priorityBadgeText: { ...typography.caption, fontSize: 11, lineHeight: 14, fontWeight: '700' },

  dataGrid: { gap: spacing.xs },
  dataGridRow: { flexDirection: 'row', gap: spacing.xs },
  dataCell: {
    flex: 1,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: '#f6f8fb',
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.sm,
  },
  dataCellGhost: {
    flex: 1,
  },
  dataCellFull: {
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: '#f6f8fb',
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.sm,
  },
  dataCellLabel: { ...typography.caption, color: colors.mutedForeground },
  dataCellValue: { ...typography.bodyStrong, color: colors.foreground, marginTop: 2 },
  dataCellValueMuted: { ...typography.body, color: colors.mutedForeground, marginTop: 2 },
  descriptionLinkRow: {
    marginTop: spacing.xs,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    alignSelf: 'flex-start',
  },
  descriptionLinkText: { ...typography.caption, color: colors.mutedForeground, fontWeight: '700' },

  swipeBodySpacer: { flex: 1, minHeight: 0 },
  confidenceSection: {
    marginHorizontal: -spacing.md,
    marginBottom: -spacing.md,
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.md,
    paddingBottom: spacing.md,
    borderTopWidth: 1,
    borderTopColor: colors.successBorder,
    backgroundColor: colors.successHighlight,
    borderBottomLeftRadius: mobileMetrics.taskCardRadius - 1,
    borderBottomRightRadius: mobileMetrics.taskCardRadius - 1,
    gap: spacing.sm,
  },
  confidenceFooter: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginTop: spacing.xs },
  confidenceLeft: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  confidenceText: { ...typography.h2, fontWeight: '700' },
  confidenceId: { ...typography.caption, color: colors.mutedForeground },
  confidenceTrack: { height: 11, borderRadius: radii.pill, overflow: 'hidden', backgroundColor: 'rgba(255,255,255,0.65)' },
  confidenceFill: { height: '100%', borderRadius: radii.pill },

  swipeHintPill: {
    alignSelf: 'center',
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.warningBorder,
    backgroundColor: colors.warningSoft,
    paddingHorizontal: spacing.md,
    minHeight: 28,
    alignItems: 'center',
    justifyContent: 'center',
    marginTop: spacing.sm,
  },
  swipeHintText: { ...typography.caption, color: colors.warning, fontWeight: '700' },
  swipeMeta: { ...typography.caption, color: colors.mutedForeground, textAlign: 'center' },
  swipeActionDock: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
  },

  emptyWrap: { flex: 1, paddingHorizontal: spacing.lg, paddingTop: spacing.xl },
  emptyCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    padding: spacing.lg,
    alignItems: 'center',
    gap: spacing.sm,
  },
  emptyTitle: { ...typography.bodyStrong, color: colors.foreground },
  emptyText: { ...typography.body, color: colors.mutedForeground, textAlign: 'center' },

  selectRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.sm,
    paddingBottom: spacing.xs,
    flexWrap: 'wrap',
  },
  selectBtn: {
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    paddingVertical: 7,
  },
  selectBtnActive: {
    borderColor: colors.primary,
    backgroundColor: colors.accent,
  },
  selectBtnText: { ...typography.bodyStrong, color: colors.foreground },
  selectBtnTextActive: { color: colors.foreground, fontWeight: '700' },

  bulkRow: {
    flexDirection: 'row',
    gap: spacing.sm,
    paddingHorizontal: spacing.lg,
    paddingBottom: spacing.sm,
  },
  bulkBtn: {
    flex: 1,
    minHeight: 36,
    borderRadius: radii.md,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
  bulkApprove: { backgroundColor: colors.successSoft, borderColor: colors.successBorder },
  bulkReject: { backgroundColor: colors.rejectSoft, borderColor: colors.rejectBorder },
  bulkBtnText: { ...typography.bodyStrong, fontWeight: '700' },

  listContent: { paddingHorizontal: spacing.lg, paddingTop: spacing.xs, paddingBottom: 96, gap: spacing.sm },
  listCard: {
    borderRadius: mobileMetrics.taskCardRadius,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    padding: spacing.md,
    gap: spacing.xs,
    shadowColor: '#000',
    shadowOpacity: 0.04,
    shadowRadius: 2,
    shadowOffset: { width: 0, height: 1 },
    elevation: 1,
  },
  listCardSelected: {
    borderColor: colors.primary,
    backgroundColor: colors.accent,
  },
  listCardTop: { flexDirection: 'row', justifyContent: 'space-between', gap: spacing.sm },
  listCardTitle: { ...typography.h3, color: colors.foreground, flex: 1, lineHeight: 40 },
  listCardPercent: { ...typography.h3, color: colors.mutedForeground, fontWeight: '700' },
  listCardMeta: { ...typography.body, color: colors.mutedForeground },
  listConfTrack: {
    height: 8,
    borderRadius: radii.pill,
    overflow: 'hidden',
    backgroundColor: colors.secondary,
    marginTop: spacing.xs,
  },
  listConfFill: {
    height: '100%',
    borderRadius: radii.pill,
  },

  boardOuter: {
    paddingLeft: spacing.md,
    paddingTop: spacing.md,
    paddingBottom: 96,
    gap: spacing.md,
  },
  boardCol: {
    width: 320,
    gap: spacing.sm,
    marginRight: spacing.sm,
  },
  boardColHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
  },
  boardDot: { width: 10, height: 10, borderRadius: 5 },
  boardColTitle: { ...typography.h3, color: colors.foreground, flex: 1 },
  boardCountBubble: {
    minWidth: 28,
    height: 28,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: spacing.xs,
  },
  boardCountText: { ...typography.bodyStrong, color: colors.foreground },
  boardSyncBtn: {
    width: 30,
    height: 30,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
  },
  boardSyncBtnDisabled: {
    opacity: 0.55,
  },
  boardSyncGlyph: {
    width: 14,
    height: 14,
    alignItems: 'center',
    justifyContent: 'center',
  },
  boardSyncGlyphOverlay: {
    position: 'absolute',
    top: 3,
    left: 3,
  },
  boardCardsWrap: { gap: spacing.sm, paddingBottom: spacing.xl },
  boardCard: { gap: spacing.sm },
  boardCardTitle: { ...typography.h3, color: colors.foreground, lineHeight: 40 },
  boardCardMeta: { ...typography.caption, color: colors.mutedForeground },
  boardEmpty: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
    paddingVertical: spacing.xl,
  },
  boardEmptyText: { ...typography.caption, color: colors.mutedForeground },

  sheetBackdrop: { flex: 1, backgroundColor: colors.overlaySoft, justifyContent: 'flex-end' },
  sheet: {
    maxHeight: '72%',
    borderTopLeftRadius: radii.xl,
    borderTopRightRadius: radii.xl,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    overflow: 'hidden',
  },
  sheetCompact: { maxHeight: '76%' },
  sheetShort: { maxHeight: '82%' },
  sheetSmall: {
    borderTopLeftRadius: radii.xl,
    borderTopRightRadius: radii.xl,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    overflow: 'hidden',
  },
  sheetSmallCompact: { maxHeight: '58%' },
  sheetSmallShort: { maxHeight: '64%' },
  sheetLarge: {
    maxHeight: '86%',
    borderTopLeftRadius: radii.xl,
    borderTopRightRadius: radii.xl,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    overflow: 'hidden',
  },
  sheetLargeCompact: { maxHeight: '90%' },
  sheetLargeShort: { maxHeight: '92%' },
  sheetHeader: {
    minHeight: 72,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    paddingHorizontal: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  sheetHeaderCompact: {
    minHeight: 64,
  },
  sheetHeadingWrap: {
    flex: 1,
    minWidth: 0,
  },
  sheetTitleRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  sheetHeaderActions: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  sheetTitle: { ...typography.h3, color: colors.foreground },
  sheetSubtitle: { ...typography.caption, color: colors.mutedForeground, marginTop: 2 },
  sheetClose: {
    width: 40,
    height: 40,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
  },
  resetText: { ...typography.bodyStrong, color: colors.foreground },
  sheetBody: { padding: spacing.md, gap: spacing.sm, paddingBottom: spacing.xxl },
  sheetBodyCompact: { padding: spacing.sm, paddingBottom: spacing.xl, gap: spacing.xs },

  profileCard: {
    flexDirection: 'row',
    alignItems: 'center',
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    padding: spacing.md,
  },
  profileCardActive: { borderColor: colors.primary, backgroundColor: colors.accent },
  profileName: { ...typography.h3, color: colors.foreground, lineHeight: 30 },
  profileIndustry: { ...typography.body, color: colors.mutedForeground },
  profileEmptyCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondarySoft,
    padding: spacing.md,
    gap: spacing.xs,
  },
  profileEmptyTitle: { ...typography.bodyStrong, color: colors.foreground },
  profileEmptyText: { ...typography.caption, color: colors.mutedForeground },

  workspaceBlock: {
    gap: spacing.sm,
    marginTop: spacing.xs,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondarySoft,
    padding: spacing.md,
  },
  workspaceLabel: {
    ...typography.caption,
    textTransform: 'uppercase',
    color: colors.mutedForeground,
    fontWeight: '700',
    letterSpacing: 0.6,
  },
  workspaceRow: { flexDirection: 'row', gap: spacing.sm },
  workspacePillContent: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  workspacePill: {
    flex: 1,
    minHeight: 42,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
  },
  workspacePillCompact: {
    minHeight: 38,
    borderRadius: radii.sm,
  },
  workspacePillActive: {
    borderColor: colors.foreground,
    backgroundColor: colors.secondary,
  },
  workspacePillText: { ...typography.bodyStrong, color: colors.mutedForeground },
  workspacePillTextCompact: { fontSize: 12, lineHeight: 16 },
  workspacePillTextActive: { color: colors.foreground, fontWeight: '700' },
  workspacePreviewBadge: {
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondarySoft,
    borderRadius: 999,
    paddingHorizontal: 6,
    paddingVertical: 2,
  },
  workspacePreviewBadgeText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 10,
    lineHeight: 12,
    fontWeight: '700',
  },
  workspaceHint: { ...typography.caption, color: colors.mutedForeground },

  monthGrid: {
    paddingHorizontal: spacing.md,
    paddingTop: spacing.md,
    paddingBottom: spacing.lg,
    gap: spacing.sm,
  },
  monthGridCompact: {
    paddingHorizontal: spacing.sm,
    paddingTop: spacing.sm,
    paddingBottom: spacing.md,
    gap: spacing.xs,
  },
  monthGridRow: {
    flexDirection: 'row',
    gap: spacing.sm,
  },
  monthCell: {
    flex: 1,
    minHeight: 42,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
  },
  monthCellCompact: {
    minHeight: 38,
    borderRadius: radii.sm,
  },
  monthCellActive: {
    borderColor: colors.foreground,
    backgroundColor: colors.secondary,
  },
  monthCellText: { ...typography.bodyStrong, color: colors.mutedForeground },
  monthCellTextCompact: { fontSize: 12, lineHeight: 16 },
  monthCellTextActive: { color: colors.foreground, fontWeight: '700' },

  filterLabel: {
    ...typography.caption,
    textTransform: 'uppercase',
    color: colors.mutedForeground,
    fontWeight: '700',
    letterSpacing: 0.6,
    marginTop: spacing.xs,
  },
  filterRowWrap: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  filterPill: {
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    paddingHorizontal: spacing.md,
    paddingVertical: 7,
  },
  filterPillActive: {
    borderColor: colors.foreground,
    backgroundColor: colors.foreground,
  },
  filterPillText: { ...typography.bodyStrong, color: colors.foreground },
  filterPillTextActive: { color: colors.primaryForeground, fontWeight: '700' },

  filterTypeChip: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    paddingHorizontal: spacing.sm,
    paddingVertical: 7,
  },
  filterTypeChipActive: {
    borderColor: colors.foreground,
    backgroundColor: colors.card,
  },
  filterTypeText: { ...typography.caption, color: colors.mutedForeground, fontWeight: '600' },
  filterTypeTextActive: { color: colors.foreground },

  confidenceItem: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    padding: spacing.sm,
  },
  confidenceItemActive: {
    borderColor: colors.foreground,
    backgroundColor: colors.card,
  },
  confidenceIconWrap: {
    width: 34,
    height: 34,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
  },
  confidenceLabel: { ...typography.bodyStrong, color: colors.foreground },
  confidenceSub: { ...typography.caption, color: colors.mutedForeground, marginTop: 1 },

  sheetFooter: {
    borderTopWidth: 1,
    borderTopColor: colors.border,
    padding: spacing.md,
  },
  applyBtn: {
    minHeight: 44,
    borderRadius: radii.lg,
    backgroundColor: colors.primary,
    alignItems: 'center',
    justifyContent: 'center',
  },
  applyBtnText: {
    ...typography.bodyStrong,
    color: colors.primaryForeground,
    fontWeight: '700',
  },
});
