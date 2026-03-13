import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ActivityIndicator,
  Dimensions,
  FlatList,
  Modal,
  Pressable,
  RefreshControl,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';

import type { Task } from '../types/api';
import { fetchTasks, fetchTasksForProfile, updateTaskStatus } from '../lib/api';
import type { RootStackParamList } from '../navigation/types';
import { useProfiles } from '../state/profile';
import { useOpsDomain } from '../state/ops-domain';
import { colors, radii, spacing, typography } from '../lib/theme';
import { fixturesEnabled, getFixtureTasks } from '../lib/parity-fixtures';
import { Icon, type IconName } from '../components/mobile/Icon';

// Deprecated: OpsScreen is the canonical Home implementation for native parity.
// Keep this file only as a temporary reference until removal.

type Nav = NativeStackNavigationProp<RootStackParamList>;
type ViewMode = 'swipe' | 'list' | 'board';
type FilterStatus = 'all' | 'pending' | 'context';

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const SCREEN_W = Dimensions.get('window').width;

// ─── Workspace helpers ────────────────────────────────────────────────────────

function getWorkspaceLabels(domain: string) {
  if (domain === 'engineering') return { pending: 'Backlog', context: 'Blocked' };
  if (domain === 'growth') return { pending: 'Queued', context: 'Blocked' };
  return { pending: 'Pending', context: 'Context' };
}

type BoardColumn = { id: string; label: string; dot: string; statuses: string[] };
function getBoardColumns(domain: string): BoardColumn[] {
  if (domain === 'engineering') return [
    { id: 'pending', label: 'Backlog', dot: '#f59e0b', statuses: ['pending'] },
    { id: 'context', label: 'Blocked', dot: '#f97316', statuses: ['needs_context', 'needs_human'] },
    { id: 'done', label: 'Done', dot: colors.success, statuses: ['approved', 'completed'] },
  ];
  if (domain === 'growth') return [
    { id: 'pending', label: 'Queued', dot: '#f59e0b', statuses: ['pending'] },
    { id: 'context', label: 'Blocked', dot: '#f97316', statuses: ['needs_context', 'needs_human'] },
    { id: 'done', label: 'Done', dot: colors.success, statuses: ['approved', 'completed'] },
  ];
  return [
    { id: 'pending', label: 'Pending', dot: '#f59e0b', statuses: ['pending'] },
    { id: 'context', label: 'Needs Context', dot: '#f97316', statuses: ['needs_context', 'needs_human'] },
    { id: 'done', label: 'Done', dot: colors.success, statuses: ['approved', 'completed'] },
  ];
}

// ─── Task helpers ─────────────────────────────────────────────────────────────

function amountLabel(task: Task): string {
  const ed = (task.extracted_data || {}) as Record<string, unknown>;
  const raw = ed.amount ?? ed.total_amount ?? ed.transaction_amount;
  const curRaw = ed.currency ?? ed.currency_code ?? 'GBP';
  const amount = typeof raw === 'number' ? raw : Number(raw || 0);
  const currency = typeof curRaw === 'string' ? curRaw.toUpperCase() : 'GBP';
  const sym = currency === 'USD' ? '$' : currency === 'EUR' ? 'EUR ' : '£';
  if (!Number.isFinite(amount) || amount === 0) return '';
  return `${sym} ${amount.toFixed(2)}`;
}

function typeChip(taskType: string): { label: string; bg: string; border: string; textColor: string; icon: IconName } {
  const t = String(taskType || '').toLowerCase();
  if (t.includes('reconcil')) return { label: 'Reconciliation', bg: 'rgba(249,115,22,0.12)', border: 'rgba(249,115,22,0.35)', textColor: '#ea580c', icon: 'refresh-cw' };
  if (t.includes('invoice')) return { label: 'Invoice', bg: 'rgba(99,102,241,0.1)', border: 'rgba(99,102,241,0.3)', textColor: '#6366f1', icon: 'file-text' };
  if (t.includes('expense')) return { label: 'Expense', bg: 'rgba(16,185,129,0.1)', border: 'rgba(16,185,129,0.3)', textColor: '#059669', icon: 'tag' };
  if (t.includes('bank')) return { label: 'Bank Transaction', bg: 'rgba(59,130,246,0.1)', border: 'rgba(59,130,246,0.3)', textColor: '#2563eb', icon: 'layers' };
  const label = String(taskType || '').replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
  return { label, bg: colors.secondary, border: colors.border, textColor: colors.foreground, icon: 'file-text' };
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

function shortId(id: string) {
  return id.replace(/-/g, '').slice(0, 8).toLowerCase();
}

function formatDate(dateStr?: string | null): string {
  if (!dateStr) return '';
  const ts = +new Date(dateStr);
  if (!Number.isFinite(ts)) return dateStr;
  return new Date(ts).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
}

function extractedFields(task: Task): { vendor: string; category: string; date: string; description: string } {
  const ed = (task.extracted_data || {}) as Record<string, unknown>;
  const str = (v: unknown) => (v != null ? String(v) : '');
  return {
    vendor: str(ed.vendor ?? ed.vendor_name ?? ed.contact_name ?? ed.supplier ?? ''),
    category: str(ed.category ?? ed.account_category ?? ed.expense_category ?? ''),
    date: str(ed.date ?? ed.transaction_date ?? ed.created_date ?? ''),
    description: str(ed.description ?? ed.notes ?? ed.memo ?? ''),
  };
}

function taskMatchesFilter(task: Task, filterStatus: FilterStatus): boolean {
  if (filterStatus === 'all') return true;
  const s = String(task.status).toLowerCase();
  if (filterStatus === 'pending') return s === 'pending';
  if (filterStatus === 'context') return s === 'needs_context' || s === 'needs_human';
  return true;
}

// ─── Main Component ───────────────────────────────────────────────────────────

export function TasksScreen() {
  const navigation = useNavigation<Nav>();
  const { opsDomain, setOpsDomain } = useOpsDomain();
  const { profiles, selectedProfileId, setSelectedProfileId } = useProfiles();

  const [viewMode, setViewMode] = useState<ViewMode>('swipe');
  const [swipeIndex, setSwipeIndex] = useState(0);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [mutating, setMutating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Selection state (list mode)
  const [selectionMode, setSelectionMode] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());

  // Filters
  const [filterStatus, setFilterStatus] = useState<FilterStatus>('all');

  // Drawers
  const [businessOpen, setBusinessOpen] = useState(false);
  const [monthOpen, setMonthOpen] = useState(false);
  const [filterOpen, setFilterOpen] = useState(false);

  // Month
  const now = new Date();
  const [selectedMonth, setSelectedMonth] = useState(now.getMonth() + 1);

  const wsLabels = useMemo(() => getWorkspaceLabels(opsDomain), [opsDomain]);
  const boardColumns = useMemo(() => getBoardColumns(opsDomain), [opsDomain]);
  const activeProfile = useMemo(() => profiles.find((p) => p.id === selectedProfileId) || null, [profiles, selectedProfileId]);

  const load = useCallback(async () => {
    setError(null);
    try {
      if (fixturesEnabled) {
        setTasks(getFixtureTasks(opsDomain));
        return;
      }
      const rows = selectedProfileId
        ? await fetchTasksForProfile(selectedProfileId)
        : await fetchTasks();
      setTasks(rows);
    } catch (err: any) {
      setError(err?.message || 'Failed to load tasks');
    }
  }, [opsDomain, selectedProfileId]);

  useEffect(() => {
    setSwipeIndex(0);
    (async () => {
      setLoading(true);
      await load();
      setLoading(false);
    })();
  }, [load]);

  const onRefresh = useCallback(async () => {
    setRefreshing(true);
    await load();
    setRefreshing(false);
  }, [load]);

  // Filtered task list
  const filteredTasks = useMemo(
    () => tasks.filter((t) => taskMatchesFilter(t, filterStatus)),
    [tasks, filterStatus]
  );

  // Status counts (workspace-specific pills)
  const pendingCount = useMemo(() => tasks.filter((t) => String(t.status).toLowerCase() === 'pending').length, [tasks]);
  const contextCount = useMemo(() => tasks.filter((t) => ['needs_context', 'needs_human'].includes(String(t.status).toLowerCase())).length, [tasks]);

  // Current swipe task
  const swipeTask = filteredTasks[swipeIndex] ?? null;

  // Board grouped tasks
  const boardGroups = useMemo(() => {
    const groups: Record<string, Task[]> = {};
    for (const col of boardColumns) groups[col.id] = [];
    for (const t of filteredTasks) {
      const s = String(t.status).toLowerCase();
      const col = boardColumns.find((c) => c.statuses.includes(s)) ?? boardColumns[0];
      groups[col.id]?.push(t);
    }
    return groups;
  }, [filteredTasks, boardColumns]);

  const mutateTask = useCallback(async (taskId: string, status: string) => {
    if (mutating) return;
    setMutating(true);
    const prev = [...tasks];
    setTasks((cur) => cur.map((t) => (t.id === taskId ? { ...t, status } : t)));
    setSwipeIndex((i) => Math.min(i + 1, filteredTasks.length - 1));
    try {
      if (!fixturesEnabled) {
        const verifiedAt = ['approved', 'rejected'].includes(status) ? new Date().toISOString() : undefined;
        await updateTaskStatus({ taskId, status, verifiedAt });
      }
    } catch {
      setTasks(prev);
    } finally {
      setMutating(false);
    }
  }, [mutating, tasks, filteredTasks.length]);

  const monthLabel = `${MONTHS[selectedMonth - 1]} ${now.getFullYear()}`;

  return (
    <SafeAreaView style={styles.safe}>
      {/* ── Top bar ── */}
      <View style={styles.topBar}>
        <TouchableOpacity style={styles.chip} onPress={() => setBusinessOpen(true)}>
          <Text style={styles.chipText} numberOfLines={1}>
            {activeProfile?.name || 'All businesses'}
          </Text>
          <Icon name="chevron-down" size={14} color={colors.foreground} />
        </TouchableOpacity>
        <TouchableOpacity style={styles.chip} onPress={() => setMonthOpen(true)}>
          <Text style={styles.chipText}>{monthLabel}</Text>
          <Icon name="chevron-down" size={14} color={colors.foreground} />
        </TouchableOpacity>
      </View>

      {/* ── Toolbar ── */}
      <View style={styles.toolbar}>
        <View style={styles.toolbarLeft}>
          <TouchableOpacity
            style={[styles.toolBtn, viewMode === 'swipe' && styles.toolBtnActive]}
            onPress={() => setViewMode('swipe')}
          >
            <Icon name="layers" size={18} color={viewMode === 'swipe' ? colors.foreground : colors.mutedForeground} />
          </TouchableOpacity>
          <TouchableOpacity
            style={[styles.toolBtn, viewMode === 'list' && styles.toolBtnActive]}
            onPress={() => setViewMode('list')}
          >
            <Icon name="list" size={18} color={viewMode === 'list' ? colors.foreground : colors.mutedForeground} />
          </TouchableOpacity>
          <TouchableOpacity
            style={[styles.toolBtn, viewMode === 'board' && styles.toolBtnActive]}
            onPress={() => setViewMode('board')}
          >
            <Icon name="grid" size={18} color={viewMode === 'board' ? colors.foreground : colors.mutedForeground} />
          </TouchableOpacity>
          <TouchableOpacity style={styles.toolBtn} onPress={() => setFilterOpen(true)}>
            <Icon name="filter" size={18} color={colors.mutedForeground} />
          </TouchableOpacity>
          <TouchableOpacity style={styles.toolBtn} onPress={onRefresh}>
            <Icon name="refresh-cw" size={18} color={colors.mutedForeground} />
          </TouchableOpacity>
        </View>
        <View style={styles.toolbarRight}>
          <View style={styles.statusPillAmber}>
            <Text style={styles.statusPillAmberText}>{pendingCount} {wsLabels.pending}</Text>
          </View>
          <View style={styles.statusPillNeutral}>
            <Text style={styles.statusPillNeutralText}>{contextCount} {wsLabels.context}</Text>
          </View>
        </View>
      </View>

      {/* ── Content ── */}
      {loading ? (
        <View style={styles.center}>
          <ActivityIndicator size="large" color={colors.primary} />
        </View>
      ) : viewMode === 'swipe' ? (
        <SwipeView
          task={swipeTask}
          total={filteredTasks.length}
          index={swipeIndex}
          mutating={mutating}
          onApprove={() => swipeTask && mutateTask(swipeTask.id, 'approved')}
          onReject={() => swipeTask && mutateTask(swipeTask.id, 'rejected')}
          onSkip={() => setSwipeIndex((i) => Math.min(i + 1, filteredTasks.length - 1))}
          onContext={() => swipeTask && navigation.navigate('TaskDetail', { taskId: swipeTask.id, opsDomain, focusAsk: true })}
          onTap={() => swipeTask && navigation.navigate('TaskDetail', { taskId: swipeTask.id, opsDomain })}
          refreshing={refreshing}
          onRefresh={onRefresh}
        />
      ) : viewMode === 'list' ? (
        <ListView
          tasks={filteredTasks}
          selectionMode={selectionMode}
          selectedIds={selectedIds}
          onToggleSelection={() => { setSelectionMode((v) => !v); setSelectedIds(new Set()); }}
          onSelectAll={() => setSelectedIds(new Set(filteredTasks.map((t) => t.id)))}
          onToggleItem={(id) => setSelectedIds((cur) => { const n = new Set(cur); n.has(id) ? n.delete(id) : n.add(id); return n; })}
          onPress={(task) => navigation.navigate('TaskDetail', { taskId: task.id, opsDomain })}
          refreshing={refreshing}
          onRefresh={onRefresh}
        />
      ) : (
        <BoardView
          columns={boardColumns}
          groups={boardGroups}
          onPress={(task) => navigation.navigate('TaskDetail', { taskId: task.id, opsDomain })}
        />
      )}

      {error ? <Text style={styles.floatingError}>{error}</Text> : null}

      {/* ── Drawers ── */}
      <BusinessDrawer
        visible={businessOpen}
        profiles={profiles}
        selectedProfileId={selectedProfileId}
        opsDomain={opsDomain}
        onSelectProfile={setSelectedProfileId}
        onSelectDomain={(d) => void setOpsDomain(d)}
        onClose={() => setBusinessOpen(false)}
      />
      <MonthDrawer
        visible={monthOpen}
        selectedMonth={selectedMonth}
        year={now.getFullYear()}
        onSelect={(m) => { setSelectedMonth(m); setMonthOpen(false); }}
        onClose={() => setMonthOpen(false)}
      />
      <FilterDrawer
        visible={filterOpen}
        opsDomain={opsDomain}
        filterStatus={filterStatus}
        onFilterStatus={setFilterStatus}
        onReset={() => setFilterStatus('all')}
        onClose={() => setFilterOpen(false)}
      />
    </SafeAreaView>
  );
}

// ─── Swipe View ───────────────────────────────────────────────────────────────

function SwipeView({
  task, total, index, mutating,
  onApprove, onReject, onSkip, onContext, onTap,
  refreshing, onRefresh,
}: {
  task: Task | null; total: number; index: number; mutating: boolean;
  onApprove: () => void; onReject: () => void; onSkip: () => void;
  onContext: () => void; onTap: () => void;
  refreshing: boolean; onRefresh: () => void;
}) {
  if (!task) {
    return (
      <ScrollView
        contentContainerStyle={styles.emptyWrap}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={colors.primary} />}
      >
        <View style={styles.emptyCard}>
          <Icon name="inbox" size={28} color={colors.mutedForeground} />
          <Text style={styles.emptyTitle}>No tasks</Text>
          <Text style={styles.emptyText}>When agents create work, it will show up here.</Text>
        </View>
      </ScrollView>
    );
  }

  const confidence = clamp(task.confidence_score);
  const chip = typeChip(task.task_type);
  const amt = amountLabel(task);
  const fields = extractedFields(task);
  const isHighConf = confidence >= 70;
  const cardBorderColor = isHighConf ? colors.successBorder : colors.border;
  const ed = (task.extracted_data || {}) as Record<string, unknown>;
  const execMode = String(ed.execution_mode ?? ed.mode ?? '').toLowerCase();
  const showBrowser = execMode === 'browser';

  const tags = Array.isArray(task.tags) ? task.tags : [];

  return (
    <View style={styles.swipeOuter}>
      <ScrollView
        contentContainerStyle={styles.swipeScrollContent}
        showsVerticalScrollIndicator={false}
      >
        <TouchableOpacity
          activeOpacity={0.92}
          onPress={onTap}
          style={[styles.swipeCard, { borderColor: cardBorderColor }]}
        >
          {/* Type chip + age */}
          <View style={styles.swipeTopRow}>
            <View style={[styles.typeChip, { backgroundColor: chip.bg, borderColor: chip.border }]}>
              <Icon name={chip.icon} size={12} color={chip.textColor} />
              <Text style={[styles.typeChipText, { color: chip.textColor }]}>{chip.label}</Text>
            </View>
            {task.created_at ? (
              <View style={styles.ageWrap}>
                <Icon name="clock" size={13} color={colors.mutedForeground} />
                <Text style={styles.ageText}>{formatAgo(task.created_at)}</Text>
              </View>
            ) : null}
          </View>

          {/* Browser / execution mode chip */}
          {showBrowser ? (
            <View style={styles.execChip}>
              <Icon name="globe" size={12} color="#7c3aed" />
              <Text style={styles.execChipText}>Browser</Text>
            </View>
          ) : null}

          {/* Title */}
          <Text style={styles.swipeTitle}>{task.summary || task.task_type}</Text>

          {/* Tags */}
          {tags.length > 0 ? (
            <View style={styles.tagsRow}>
              {tags.slice(0, 4).map((tag) => (
                <View key={tag} style={styles.tagChip}>
                  <Icon name="tag" size={11} color="#6366f1" />
                  <Text style={styles.tagChipText}>{String(tag).replace(/_/g, ' ')}</Text>
                </View>
              ))}
            </View>
          ) : null}

          <View style={styles.swipeDivider} />

          {/* Amount */}
          {amt ? (
            <View style={styles.amountRow}>
              <Text style={styles.amountLabel}>Amount</Text>
              <Text style={styles.amountValue}>{amt}</Text>
            </View>
          ) : null}

          {/* Extracted data grid — always render all 4 cells */}
          <View style={styles.dataGrid}>
            <View style={styles.dataGridRow}>
              <View style={styles.dataCell}>
                <Text style={styles.dataCellLabel}>Vendor</Text>
                <Text style={styles.dataCellValue} numberOfLines={2}>{fields.vendor || 'Not available'}</Text>
              </View>
              <View style={styles.dataCell}>
                <Text style={styles.dataCellLabel}>Category</Text>
                <Text style={styles.dataCellValue} numberOfLines={2}>{fields.category || '—'}</Text>
              </View>
            </View>
            <View style={styles.dataCellFull}>
              <Text style={styles.dataCellLabel}>Date</Text>
              <Text style={styles.dataCellValue}>{formatDate(fields.date) || '—'}</Text>
            </View>
            <View style={styles.dataCellFull}>
              <Text style={styles.dataCellLabel}>Description</Text>
              <Text style={styles.dataCellValue} numberOfLines={3}>{fields.description || 'No extracted context'}</Text>
            </View>
          </View>

          {/* Confidence footer */}
          <View style={styles.confidenceFooter}>
            <View style={styles.confidenceLeft}>
              <Icon name="trending-up" size={16} color={colors.success} />
              <Text style={styles.confidenceText}>{confidence}% Confidence</Text>
            </View>
            <Text style={styles.confidenceId}>ID: {shortId(task.id)}</Text>
          </View>
          <View style={styles.confidenceTrack}>
            <View style={[styles.confidenceFill, { width: `${confidence}%`, backgroundColor: isHighConf ? colors.successStrong : colors.reject }]} />
          </View>
        </TouchableOpacity>
      </ScrollView>

      {/* Action bar */}
      <ActionBar
        onReject={onReject}
        onSkip={onSkip}
        onContext={onContext}
        onApprove={onApprove}
        disabled={mutating}
      />
    </View>
  );
}

// ─── List View ────────────────────────────────────────────────────────────────

function ListView({
  tasks, selectionMode, selectedIds,
  onToggleSelection, onSelectAll, onToggleItem, onPress,
  refreshing, onRefresh,
}: {
  tasks: Task[];
  selectionMode: boolean;
  selectedIds: Set<string>;
  onToggleSelection: () => void;
  onSelectAll: () => void;
  onToggleItem: (id: string) => void;
  onPress: (task: Task) => void;
  refreshing: boolean;
  onRefresh: () => void;
}) {
  return (
    <View style={{ flex: 1 }}>
      <View style={styles.selectRow}>
        <TouchableOpacity style={styles.selectBtn} onPress={onToggleSelection}>
          <Text style={styles.selectBtnText}>{selectionMode ? 'Done' : 'Select'}</Text>
        </TouchableOpacity>
        {selectionMode ? (
          <TouchableOpacity style={styles.selectBtn} onPress={onSelectAll}>
            <Text style={styles.selectBtnText}>Select all</Text>
          </TouchableOpacity>
        ) : null}
      </View>
      <FlatList
        data={tasks}
        keyExtractor={(t) => t.id}
        contentContainerStyle={styles.listContent}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={colors.primary} />}
        renderItem={({ item }) => {
          const confidence = clamp(item.confidence_score);
          const amt = amountLabel(item);
          const isHigh = confidence >= 70;
          const isSelected = selectedIds.has(item.id);
          return (
            <TouchableOpacity
              style={[styles.listCard, isSelected && styles.listCardSelected]}
              onPress={() => selectionMode ? onToggleItem(item.id) : onPress(item)}
              activeOpacity={0.75}
            >
              <View style={styles.listCardTop}>
                <Text style={styles.listCardTitle} numberOfLines={2}>{item.summary || item.task_type}</Text>
                <Text style={[styles.listCardPercent, { color: isHigh ? colors.success : colors.reject }]}>
                  {confidence}%
                </Text>
              </View>
              <Text style={styles.listCardMeta}>
                {String(item.task_type || '').replace(/_/g, ' ')}
                {amt ? ` · ${amt}` : ''}
              </Text>
              <View style={styles.listConfTrack}>
                <View style={[styles.listConfFill, {
                  width: `${confidence}%`,
                  backgroundColor: isHigh ? colors.successStrong : colors.reject,
                }]} />
              </View>
            </TouchableOpacity>
          );
        }}
        ListEmptyComponent={
          <View style={styles.emptyCard}>
            <Icon name="inbox" size={28} color={colors.mutedForeground} />
            <Text style={styles.emptyTitle}>No tasks</Text>
            <Text style={styles.emptyText}>When agents create work, it will show up here.</Text>
          </View>
        }
      />
    </View>
  );
}

// ─── Board View ───────────────────────────────────────────────────────────────

function BoardView({
  columns, groups, onPress,
}: {
  columns: BoardColumn[];
  groups: Record<string, Task[]>;
  onPress: (task: Task) => void;
}) {
  const colW = SCREEN_W * 0.78;
  return (
    <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.boardOuter}>
      {columns.map((col) => {
        const colTasks = groups[col.id] || [];
        return (
          <View key={col.id} style={[styles.boardCol, { width: colW }]}>
            <View style={styles.boardColHeader}>
              <View style={[styles.boardDot, { backgroundColor: col.dot }]} />
              <Text style={styles.boardColTitle}>{col.label}</Text>
              <View style={styles.boardBadge}>
                <Text style={styles.boardBadgeText}>{colTasks.length}</Text>
              </View>
            </View>
            <ScrollView showsVerticalScrollIndicator={false} contentContainerStyle={styles.boardColContent}>
              {colTasks.map((task) => {
                const confidence = clamp(task.confidence_score);
                const chip = typeChip(task.task_type);
                const amt = amountLabel(task);
                const isHigh = confidence >= 70;
                return (
                  <TouchableOpacity
                    key={task.id}
                    style={[styles.boardCard, { borderColor: isHigh ? colors.successBorder : colors.border }]}
                    onPress={() => onPress(task)}
                    activeOpacity={0.75}
                  >
                    <View style={[styles.typeChip, { backgroundColor: chip.bg, borderColor: chip.border, alignSelf: 'flex-start' }]}>
                      <Icon name={chip.icon} size={11} color={chip.textColor} />
                      <Text style={[styles.typeChipText, { color: chip.textColor }]} numberOfLines={1}>{chip.label}</Text>
                    </View>
                    <Text style={styles.boardCardTitle} numberOfLines={2}>{task.summary || task.task_type}</Text>
                    {amt ? <Text style={styles.boardCardAmt}>{amt}</Text> : null}
                    <Text style={styles.boardCardConfLabel}>Confidence</Text>
                    <View style={styles.listConfTrack}>
                      <View style={[styles.listConfFill, {
                        width: `${confidence}%`,
                        backgroundColor: isHigh ? colors.successStrong : colors.reject,
                      }]} />
                    </View>
                  </TouchableOpacity>
                );
              })}
              {colTasks.length === 0 ? (
                <View style={styles.boardEmpty}>
                  <Text style={styles.boardEmptyText}>No tasks</Text>
                </View>
              ) : null}
            </ScrollView>
          </View>
        );
      })}
    </ScrollView>
  );
}

// ─── Action Bar ───────────────────────────────────────────────────────────────

function ActionBar({
  onReject, onSkip, onContext, onApprove, disabled,
}: {
  onReject: () => void; onSkip: () => void;
  onContext: () => void; onApprove: () => void;
  disabled?: boolean;
}) {
  return (
    <View style={styles.actionBar}>
      <TouchableOpacity style={[styles.actionBtn, styles.actionReject]} onPress={onReject} disabled={disabled}>
        <Icon name="x" size={20} color={colors.reject} />
        <Text style={[styles.actionBtnText, { color: colors.reject }]}>Reject</Text>
      </TouchableOpacity>
      <TouchableOpacity style={[styles.actionBtn, styles.actionSkip]} onPress={onSkip} disabled={disabled}>
        <Icon name="skip-forward" size={20} color={colors.foreground} />
        <Text style={[styles.actionBtnText, { color: colors.foreground }]}>Skip</Text>
      </TouchableOpacity>
      <TouchableOpacity style={[styles.actionBtn, styles.actionContext]} onPress={onContext} disabled={disabled}>
        <Icon name="message-square" size={20} color={colors.foreground} />
        <Text style={[styles.actionBtnText, { color: colors.foreground }]}>Context</Text>
      </TouchableOpacity>
      <TouchableOpacity style={[styles.actionBtn, styles.actionApprove]} onPress={onApprove} disabled={disabled}>
        <Icon name="check" size={20} color={colors.success} />
        <Text style={[styles.actionBtnText, { color: colors.success }]}>Approve</Text>
      </TouchableOpacity>
    </View>
  );
}

// ─── Business Drawer ──────────────────────────────────────────────────────────

type OpsDomainValue = 'finance' | 'engineering' | 'growth';
const OPS_DOMAINS: { value: OpsDomainValue; label: string }[] = [
  { value: 'finance', label: 'Finance' },
  { value: 'engineering', label: 'Engineering' },
  { value: 'growth', label: 'Growth' },
];

function BusinessDrawer({
  visible, profiles, selectedProfileId, opsDomain,
  onSelectProfile, onSelectDomain, onClose,
}: {
  visible: boolean;
  profiles: { id: string; name: string; industry?: string | null }[];
  selectedProfileId: string | null;
  opsDomain: string;
  onSelectProfile: (id: string | null) => void;
  onSelectDomain: (d: OpsDomainValue) => void;
  onClose: () => void;
}) {
  return (
    <Modal visible={visible} transparent animationType="slide" onRequestClose={onClose}>
      <Pressable style={styles.sheetBackdrop} onPress={onClose}>
        <Pressable style={styles.sheet} onPress={() => undefined}>
          <View style={styles.sheetHeader}>
            <View style={styles.sheetHeaderLeft}>
              <View style={styles.sheetIconWrap}>
                <Icon name="board" size={16} color={colors.foreground} />
              </View>
              <View>
                <Text style={styles.sheetTitle}>Business</Text>
                <Text style={styles.sheetSubtitle}>Switch company and workspace</Text>
              </View>
            </View>
            <TouchableOpacity style={styles.sheetClose} onPress={onClose}>
              <Icon name="x" size={16} color={colors.foreground} />
            </TouchableOpacity>
          </View>

          <ScrollView contentContainerStyle={styles.sheetBody}>
            {profiles.map((p) => {
              const active = p.id === selectedProfileId;
              return (
                <TouchableOpacity
                  key={p.id}
                  style={[styles.profileCard, active && styles.profileCardActive]}
                  onPress={() => { onSelectProfile(p.id); onClose(); }}
                >
                  <View style={{ flex: 1 }}>
                    <Text style={styles.profileCardName}>{p.name}</Text>
                    <Text style={styles.profileCardIndustry}>{p.industry || 'Technology'}</Text>
                  </View>
                  {active ? <Icon name="check" size={16} color={colors.foreground} /> : null}
                </TouchableOpacity>
              );
            })}

            <View style={styles.opsSection}>
              <Text style={styles.opsLabel}>OPS WORKSPACE</Text>
              <View style={styles.opsPillsRow}>
                {OPS_DOMAINS.map(({ value, label }) => {
                  const active = value === opsDomain;
                  return (
                    <TouchableOpacity
                      key={value}
                      style={[styles.opsPill, active && styles.opsPillActive]}
                      onPress={() => { onSelectDomain(value); onClose(); }}
                    >
                      <Text style={[styles.opsPillText, active && styles.opsPillTextActive]}>{label}</Text>
                    </TouchableOpacity>
                  );
                })}
              </View>
              <Text style={styles.opsHint}>Workspace is part of the company switcher.</Text>
            </View>
          </ScrollView>
        </Pressable>
      </Pressable>
    </Modal>
  );
}

// ─── Month Drawer ─────────────────────────────────────────────────────────────

function MonthDrawer({
  visible, selectedMonth, year, onSelect, onClose,
}: {
  visible: boolean; selectedMonth: number; year: number;
  onSelect: (m: number) => void; onClose: () => void;
}) {
  return (
    <Modal visible={visible} transparent animationType="slide" onRequestClose={onClose}>
      <Pressable style={styles.sheetBackdrop} onPress={onClose}>
        <Pressable style={styles.sheetSmall} onPress={() => undefined}>
          <View style={styles.sheetHeader}>
            <View>
              <Text style={styles.sheetTitle}>Month</Text>
              <Text style={styles.sheetSubtitle}>{MONTHS[selectedMonth - 1]} {year}</Text>
            </View>
            <TouchableOpacity style={styles.sheetClose} onPress={onClose}>
              <Icon name="x" size={16} color={colors.foreground} />
            </TouchableOpacity>
          </View>
          <View style={styles.monthGrid}>
            {MONTHS.map((m, i) => {
              const month = i + 1;
              const active = month === selectedMonth;
              return (
                <TouchableOpacity
                  key={month}
                  style={[styles.monthCell, active && styles.monthCellActive]}
                  onPress={() => onSelect(month)}
                >
                  <Text style={[styles.monthCellText, active && styles.monthCellTextActive]}>{m}</Text>
                </TouchableOpacity>
              );
            })}
          </View>
        </Pressable>
      </Pressable>
    </Modal>
  );
}

// ─── Filter Drawer ────────────────────────────────────────────────────────────

const CONF_ITEMS = [
  { id: 'high', label: 'High (90-100%)', icon: 'trending-up' as IconName, color: colors.success },
  { id: 'medium', label: 'Medium (70-89%)', icon: 'minus' as IconName, color: '#b45309' },
  { id: 'low', label: 'Low (50-69%)', icon: 'trending-down' as IconName, color: '#ef4444' },
  { id: 'verylow', label: 'Very Low (<50%)', icon: 'trending-down' as IconName, color: '#dc2626' },
];

const TYPE_ITEMS = [
  { id: 'invoice', label: 'Invoice', icon: 'file-text' as IconName },
  { id: 'expense', label: 'Expense', icon: 'tag' as IconName },
  { id: 'reconciliation', label: 'Reconciliation', icon: 'refresh-cw' as IconName },
  { id: 'bank_transaction', label: 'Bank Transaction', icon: 'layers' as IconName },
];

function FilterDrawer({
  visible, opsDomain, filterStatus, onFilterStatus, onReset, onClose,
}: {
  visible: boolean; opsDomain: string;
  filterStatus: FilterStatus;
  onFilterStatus: (s: FilterStatus) => void;
  onReset: () => void; onClose: () => void;
}) {
  const labels = useMemo(() => getWorkspaceLabels(opsDomain), [opsDomain]);
  return (
    <Modal visible={visible} transparent animationType="slide" onRequestClose={onClose}>
      <Pressable style={styles.sheetBackdrop} onPress={onClose}>
        <Pressable style={styles.sheetLarge} onPress={() => undefined}>
          <View style={styles.sheetHeader}>
            <View>
              <Text style={styles.sheetTitle}>Filter Tasks</Text>
              <Text style={styles.sheetSubtitle}>Refine what you see on Home</Text>
            </View>
            <View style={styles.sheetHeaderRight}>
              <TouchableOpacity onPress={onReset}>
                <Text style={styles.resetText}>Reset</Text>
              </TouchableOpacity>
              <TouchableOpacity style={styles.sheetClose} onPress={onClose}>
                <Icon name="x" size={16} color={colors.foreground} />
              </TouchableOpacity>
            </View>
          </View>

          <ScrollView contentContainerStyle={styles.sheetBody}>
            {/* STATUS */}
            <Text style={styles.filterSectionLabel}>STATUS</Text>
            <View style={styles.filterPillsRow}>
              {(['all', 'pending', 'context'] as FilterStatus[]).map((s) => {
                const active = filterStatus === s;
                const label = s === 'all' ? 'All' : s === 'pending' ? labels.pending : labels.context;
                return (
                  <TouchableOpacity
                    key={s}
                    style={[styles.filterStatusPill, active && styles.filterStatusPillActive]}
                    onPress={() => onFilterStatus(s)}
                  >
                    <Text style={[styles.filterStatusPillText, active && styles.filterStatusPillTextActive]}>{label}</Text>
                  </TouchableOpacity>
                );
              })}
            </View>

            {/* TYPE */}
            <Text style={styles.filterSectionLabel}>TYPE</Text>
            <View style={styles.filterTypeRow}>
              {TYPE_ITEMS.map((item) => (
                <TouchableOpacity key={item.id} style={styles.filterTypeChip}>
                  <Icon name={item.icon} size={14} color={colors.mutedForeground} />
                  <Text style={styles.filterTypeText}>{item.label}</Text>
                </TouchableOpacity>
              ))}
            </View>

            {/* CONFIDENCE */}
            <Text style={styles.filterSectionLabel}>CONFIDENCE</Text>
            {CONF_ITEMS.map((item) => (
              <TouchableOpacity key={item.id} style={styles.filterConfRow}>
                <View style={styles.filterConfIcon}>
                  <Icon name={item.icon} size={16} color={item.color} />
                </View>
                <View style={{ flex: 1 }}>
                  <Text style={styles.filterConfLabel}>{item.label}</Text>
                  <Text style={styles.filterConfSub}>Tap to toggle</Text>
                </View>
              </TouchableOpacity>
            ))}
          </ScrollView>
        </Pressable>
      </Pressable>
    </Modal>
  );
}

// ─── Styles ───────────────────────────────────────────────────────────────────

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  floatingError: {
    position: 'absolute', bottom: 80, left: spacing.md, right: spacing.md,
    color: colors.destructive, backgroundColor: colors.card,
    borderRadius: radii.sm, borderWidth: 1, borderColor: colors.rejectBorder,
    paddingHorizontal: spacing.sm, paddingVertical: spacing.xs,
    ...typography.caption,
  },

  // Top bar
  topBar: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.md,
    paddingBottom: spacing.md,
  },
  chip: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
    backgroundColor: colors.card,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.lg,
    paddingHorizontal: spacing.lg,
    paddingVertical: 13,
    maxWidth: '54%',
  },
  chipText: { ...typography.body, color: colors.foreground, fontWeight: '600', fontSize: 15 },

  // Toolbar
  toolbar: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: spacing.lg,
    paddingBottom: spacing.sm,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    gap: spacing.xs,
  },
  toolbarLeft: { flexDirection: 'row', alignItems: 'center', gap: 2 },
  toolbarRight: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  toolBtn: {
    width: 36, height: 36,
    alignItems: 'center', justifyContent: 'center',
    borderRadius: radii.xs,
  },
  toolBtnActive: { backgroundColor: colors.secondary, borderWidth: 1, borderColor: colors.border },
  statusPillAmber: {
    borderRadius: radii.pill, borderWidth: 1,
    borderColor: 'rgba(245,158,11,0.4)',
    backgroundColor: 'rgba(245,158,11,0.12)',
    paddingHorizontal: spacing.sm, paddingVertical: 5,
  },
  statusPillAmberText: { ...typography.caption, color: '#b45309', fontWeight: '700' },
  statusPillNeutral: {
    borderRadius: radii.pill, borderWidth: 1,
    borderColor: colors.border, backgroundColor: colors.secondary,
    paddingHorizontal: spacing.sm, paddingVertical: 5,
  },
  statusPillNeutralText: { ...typography.caption, color: colors.foreground, fontWeight: '600' },

  // Swipe view
  swipeOuter: { flex: 1 },
  swipeScrollContent: { paddingHorizontal: spacing.md, paddingTop: spacing.sm, paddingBottom: spacing.xs },
  swipeCard: {
    borderRadius: radii.lg, borderWidth: 1.5,
    backgroundColor: colors.card,
    padding: spacing.md,
    gap: spacing.sm,
    shadowColor: '#000', shadowOpacity: 0.06, shadowRadius: 4, shadowOffset: { width: 0, height: 2 },
    elevation: 2,
  },
  swipeTopRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  typeChip: {
    flexDirection: 'row', alignItems: 'center', gap: 5,
    borderRadius: radii.pill, borderWidth: 1,
    paddingHorizontal: spacing.sm, paddingVertical: 4,
  },
  typeChipText: { ...typography.caption, fontWeight: '600' },
  ageWrap: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  ageText: { ...typography.caption, color: colors.mutedForeground },
  execChip: {
    flexDirection: 'row', alignItems: 'center', gap: 4,
    alignSelf: 'flex-start',
    borderRadius: radii.pill, borderWidth: 1,
    borderColor: 'rgba(124,58,237,0.3)',
    backgroundColor: 'rgba(124,58,237,0.08)',
    paddingHorizontal: spacing.sm, paddingVertical: 3,
  },
  execChipText: { ...typography.caption, color: '#7c3aed', fontWeight: '600' },
  swipeTitle: { ...typography.body, color: colors.foreground, fontWeight: '600', lineHeight: 22 },
  tagsRow: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.xs },
  tagChip: {
    flexDirection: 'row', alignItems: 'center', gap: 4,
    borderRadius: radii.pill, borderWidth: 1,
    borderColor: 'rgba(99,102,241,0.3)', backgroundColor: 'rgba(99,102,241,0.08)',
    paddingHorizontal: spacing.sm, paddingVertical: 3,
  },
  tagChipText: { ...typography.caption, color: '#6366f1', fontWeight: '600' },
  swipeDivider: { height: 1, backgroundColor: colors.border },
  amountRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  amountLabel: { ...typography.body, color: colors.mutedForeground },
  amountValue: { ...typography.bodyStrong, color: colors.foreground, fontSize: 18, fontWeight: '700' },
  dataGrid: { gap: spacing.xs },
  dataGridRow: { flexDirection: 'row', gap: spacing.xs },
  dataCell: {
    flex: 1, borderRadius: radii.sm, borderWidth: 1,
    borderColor: colors.border, backgroundColor: colors.secondary,
    padding: spacing.sm,
  },
  dataCellFull: {
    borderRadius: radii.sm, borderWidth: 1,
    borderColor: colors.border, backgroundColor: colors.secondary,
    padding: spacing.sm,
  },
  dataCellLabel: { ...typography.caption, color: colors.mutedForeground },
  dataCellValue: { ...typography.body, color: colors.foreground, marginTop: 2, fontWeight: '500' },
  confidenceFooter: {
    flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginTop: spacing.xs,
  },
  confidenceLeft: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  confidenceText: { ...typography.bodyStrong, color: colors.success },
  confidenceId: { ...typography.caption, color: colors.mutedForeground, fontWeight: '600' },
  confidenceTrack: { height: 8, borderRadius: radii.pill, overflow: 'hidden', backgroundColor: colors.secondary },
  confidenceFill: { height: '100%', borderRadius: radii.pill },

  // Action bar
  actionBar: {
    flexDirection: 'row',
    borderTopWidth: 1, borderTopColor: colors.border,
    backgroundColor: colors.background,
  },
  actionBtn: {
    flex: 1, minHeight: 62, alignItems: 'center', justifyContent: 'center',
    gap: 4, borderRightWidth: 1, borderRightColor: colors.border,
  },
  actionBtnText: { ...typography.caption, fontWeight: '700' },
  actionReject: { backgroundColor: colors.rejectSoft },
  actionSkip: { backgroundColor: colors.card },
  actionContext: { backgroundColor: colors.card },
  actionApprove: { backgroundColor: colors.successSoft, borderRightWidth: 0 },

  // Empty state
  emptyWrap: { flex: 1, paddingHorizontal: spacing.lg, paddingTop: spacing.xl },
  emptyCard: {
    borderRadius: radii.lg, borderWidth: 1, borderColor: colors.border,
    backgroundColor: colors.card, padding: spacing.lg,
    alignItems: 'center', gap: spacing.sm,
  },
  emptyTitle: { ...typography.bodyStrong, color: colors.foreground },
  emptyText: { ...typography.body, color: colors.mutedForeground, textAlign: 'center' },

  // List view
  selectRow: {
    flexDirection: 'row', alignItems: 'center', gap: spacing.sm,
    paddingHorizontal: spacing.lg, paddingTop: spacing.sm, paddingBottom: spacing.xs,
  },
  selectBtn: {
    borderRadius: radii.pill, borderWidth: 1, borderColor: colors.border,
    backgroundColor: colors.card, paddingHorizontal: spacing.md, paddingVertical: 6,
  },
  selectBtnText: { ...typography.bodyStrong, color: colors.foreground },
  listContent: { paddingHorizontal: spacing.lg, paddingTop: spacing.xs, paddingBottom: 32, gap: spacing.sm },
  listCard: {
    borderRadius: radii.lg, borderWidth: 1, borderColor: colors.border,
    backgroundColor: colors.card, padding: spacing.md, gap: 4,
    shadowColor: '#000', shadowOpacity: 0.03, shadowRadius: 2, shadowOffset: { width: 0, height: 1 }, elevation: 1,
  },
  listCardSelected: { borderColor: colors.primary, backgroundColor: colors.accent },
  listCardTop: { flexDirection: 'row', alignItems: 'flex-start', justifyContent: 'space-between', gap: spacing.sm },
  listCardTitle: { ...typography.bodyStrong, color: colors.foreground, flex: 1 },
  listCardPercent: { ...typography.bodyStrong, fontWeight: '700' },
  listCardMeta: { ...typography.caption, color: colors.mutedForeground },
  listConfTrack: { height: 5, borderRadius: radii.pill, overflow: 'hidden', backgroundColor: colors.secondary, marginTop: 4 },
  listConfFill: { height: '100%', borderRadius: radii.pill },

  // Board view
  boardOuter: { paddingLeft: spacing.md, paddingTop: spacing.sm, paddingBottom: 32, gap: spacing.sm },
  boardCol: { gap: spacing.sm, paddingRight: spacing.sm },
  boardColHeader: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, paddingVertical: spacing.xs },
  boardDot: { width: 8, height: 8, borderRadius: 4 },
  boardColTitle: { ...typography.bodyStrong, color: colors.foreground, flex: 1 },
  boardBadge: {
    minWidth: 22, height: 22, borderRadius: radii.pill,
    backgroundColor: colors.secondary, borderWidth: 1, borderColor: colors.border,
    alignItems: 'center', justifyContent: 'center', paddingHorizontal: spacing.xs,
  },
  boardBadgeText: { ...typography.caption, color: colors.foreground, fontWeight: '700' },
  boardColContent: { gap: spacing.sm, paddingBottom: spacing.xl },
  boardCard: {
    borderRadius: radii.md, borderWidth: 1.5,
    backgroundColor: colors.card, padding: spacing.md, gap: spacing.xs,
  },
  boardCardTitle: { ...typography.body, color: colors.foreground, fontWeight: '600' },
  boardCardAmt: { ...typography.bodyStrong, color: colors.foreground },
  boardCardConfLabel: { ...typography.caption, color: colors.mutedForeground },
  boardEmpty: { padding: spacing.lg, alignItems: 'center' },
  boardEmptyText: { ...typography.caption, color: colors.mutedForeground },

  // Sheet / drawers
  sheetBackdrop: { flex: 1, backgroundColor: colors.overlaySoft, justifyContent: 'flex-end' },
  sheet: {
    maxHeight: '70%', borderTopLeftRadius: radii.xl, borderTopRightRadius: radii.xl,
    borderWidth: 1, borderColor: colors.border, backgroundColor: colors.card, overflow: 'hidden',
  },
  sheetSmall: {
    borderTopLeftRadius: radii.xl, borderTopRightRadius: radii.xl,
    borderWidth: 1, borderColor: colors.border, backgroundColor: colors.card, overflow: 'hidden',
  },
  sheetLarge: {
    maxHeight: '85%', borderTopLeftRadius: radii.xl, borderTopRightRadius: radii.xl,
    borderWidth: 1, borderColor: colors.border, backgroundColor: colors.card, overflow: 'hidden',
  },
  sheetHeader: {
    minHeight: 64, borderBottomWidth: 1, borderBottomColor: colors.border,
    paddingHorizontal: spacing.md, flexDirection: 'row',
    alignItems: 'center', justifyContent: 'space-between',
  },
  sheetHeaderLeft: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, flex: 1 },
  sheetHeaderRight: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  sheetIconWrap: {
    width: 34, height: 34, borderRadius: radii.xs,
    borderWidth: 1, borderColor: colors.border, backgroundColor: colors.secondary,
    alignItems: 'center', justifyContent: 'center',
  },
  sheetTitle: { ...typography.bodyStrong, color: colors.foreground, fontWeight: '700' },
  sheetSubtitle: { ...typography.caption, color: colors.mutedForeground, marginTop: 2 },
  sheetClose: {
    width: 34, height: 34, borderRadius: radii.sm,
    borderWidth: 1, borderColor: colors.border, backgroundColor: colors.card,
    alignItems: 'center', justifyContent: 'center',
  },
  sheetBody: { padding: spacing.md, gap: spacing.sm, paddingBottom: spacing.xxl },
  resetText: { ...typography.bodyStrong, color: colors.foreground, fontWeight: '600' },

  // Business drawer
  profileCard: {
    flexDirection: 'row', alignItems: 'center',
    borderRadius: radii.md, borderWidth: 1, borderColor: colors.border,
    backgroundColor: colors.secondary, padding: spacing.md,
  },
  profileCardActive: { backgroundColor: colors.accent, borderColor: colors.primary },
  profileCardName: { ...typography.bodyStrong, color: colors.foreground },
  profileCardIndustry: { ...typography.caption, color: colors.mutedForeground, marginTop: 2 },
  opsSection: { gap: spacing.sm, marginTop: spacing.xs },
  opsLabel: {
    ...typography.caption, fontWeight: '700', letterSpacing: 0.6,
    color: colors.mutedForeground, textTransform: 'uppercase',
  },
  opsPillsRow: { flexDirection: 'row', gap: spacing.sm },
  opsPill: {
    flex: 1, minHeight: 36, borderRadius: radii.md, borderWidth: 1,
    borderColor: colors.border, backgroundColor: colors.secondary,
    alignItems: 'center', justifyContent: 'center',
  },
  opsPillActive: { borderColor: colors.foreground, backgroundColor: colors.foreground },
  opsPillText: { ...typography.caption, color: colors.foreground, fontWeight: '600' },
  opsPillTextActive: { color: colors.primaryForeground, fontWeight: '700' },
  opsHint: { ...typography.caption, color: colors.mutedForeground },

  // Month drawer
  monthGrid: {
    flexDirection: 'row', flexWrap: 'wrap',
    paddingHorizontal: spacing.md, paddingBottom: spacing.lg, gap: spacing.sm,
  },
  monthCell: {
    width: '30%', flex: 1, minHeight: 44,
    borderRadius: radii.md, borderWidth: 1, borderColor: colors.border,
    backgroundColor: colors.secondary, alignItems: 'center', justifyContent: 'center',
  },
  monthCellActive: { borderColor: colors.foreground, backgroundColor: colors.foreground },
  monthCellText: { ...typography.bodyStrong, color: colors.foreground },
  monthCellTextActive: { color: colors.primaryForeground, fontWeight: '700' },

  // Filter drawer
  filterSectionLabel: {
    ...typography.caption, fontWeight: '700', letterSpacing: 0.6,
    color: colors.mutedForeground, textTransform: 'uppercase', marginTop: spacing.xs,
  },
  filterPillsRow: { flexDirection: 'row', gap: spacing.sm, flexWrap: 'wrap' },
  filterStatusPill: {
    borderRadius: radii.pill, borderWidth: 1, borderColor: colors.border,
    backgroundColor: colors.secondary, paddingHorizontal: spacing.md, paddingVertical: 7,
  },
  filterStatusPillActive: { borderColor: colors.foreground, backgroundColor: colors.foreground },
  filterStatusPillText: { ...typography.bodyStrong, color: colors.foreground },
  filterStatusPillTextActive: { color: colors.primaryForeground, fontWeight: '700' },
  filterTypeRow: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  filterTypeChip: {
    flexDirection: 'row', alignItems: 'center', gap: spacing.xs,
    borderRadius: radii.md, borderWidth: 1, borderColor: colors.border,
    backgroundColor: colors.secondary, paddingHorizontal: spacing.sm, paddingVertical: 7,
  },
  filterTypeText: { ...typography.caption, color: colors.foreground, fontWeight: '600' },
  filterConfRow: {
    flexDirection: 'row', alignItems: 'center', gap: spacing.sm, paddingVertical: spacing.xs,
  },
  filterConfIcon: {
    width: 36, height: 36, borderRadius: radii.sm, borderWidth: 1,
    borderColor: colors.border, backgroundColor: colors.secondary,
    alignItems: 'center', justifyContent: 'center',
  },
  filterConfLabel: { ...typography.bodyStrong, color: colors.foreground },
  filterConfSub: { ...typography.caption, color: colors.mutedForeground, marginTop: 2 },
});
