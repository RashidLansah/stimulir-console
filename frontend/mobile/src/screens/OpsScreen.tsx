import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Animated,
  FlatList,
  PanResponder,
  RefreshControl,
  SafeAreaView,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';

import type { RootStackParamList } from '../navigation/types';
import type { Task } from '../types/api';
import { fetchTasks, fetchTasksForProfile, updateTaskStatus } from '../lib/api';
import { matchesOpsDomain, type OpsDomain } from '../lib/ops-domain';
import { useProfiles } from '../state/profile';

type Nav = NativeStackNavigationProp<RootStackParamList>;

type ViewMode = 'queue' | 'swipe';

type UndoState = {
  taskId: string;
  prevStatus: string;
  nextStatus: string;
  label: string;
  swipeIndexBefore?: number;
};

function formatPercent(score: number | null | undefined) {
  const v = typeof score === 'number' ? Math.round(score) : 0;
  return `${Math.max(0, Math.min(100, v))}%`;
}

function statusLabel(status: string) {
  const s = String(status || '').toLowerCase();
  if (s === 'needs_context') return 'needs context';
  return s || 'pending';
}

export function OpsScreen() {
  const navigation = useNavigation<Nav>();
  const { profiles, selectedProfileId, setSelectedProfileId, loading: profilesLoading } = useProfiles();

  const [opsDomain, setOpsDomain] = useState<OpsDomain>('finance');
  const [viewMode, setViewMode] = useState<ViewMode>('queue');
  const [statusFilter, setStatusFilter] = useState<string>('pending');

  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [undo, setUndo] = useState<UndoState | null>(null);
  const undoTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const load = useCallback(async () => {
    setError(null);
    const rows = selectedProfileId
      ? await fetchTasksForProfile(selectedProfileId)
      : await fetchTasks();
    setTasks(rows);
  }, [selectedProfileId]);

  useEffect(() => {
    (async () => {
      setLoading(true);
      try {
        await load();
      } catch (err: any) {
        setError(err?.message || 'Failed to load tasks');
      } finally {
        setLoading(false);
      }
    })();
  }, [load]);

  const onRefresh = useCallback(async () => {
    setRefreshing(true);
    try {
      await load();
    } catch (err: any) {
      setError(err?.message || 'Failed to refresh');
    } finally {
      setRefreshing(false);
    }
  }, [load]);

  const visibleTasks = useMemo(() => {
    return tasks.filter((t) => matchesOpsDomain(t, opsDomain));
  }, [opsDomain, tasks]);

  const queueTasks = useMemo(() => {
    const status = String(statusFilter || '').toLowerCase();
    const base = visibleTasks.filter((t) => String(t.status || '').toLowerCase() === status);
    base.sort((a, b) => (b.confidence_score || 0) - (a.confidence_score || 0));
    return base;
  }, [statusFilter, visibleTasks]);

  const swipeQueue = useMemo(() => {
    return visibleTasks
      .filter((t) => String(t.status || '').toLowerCase() === 'pending')
      .sort((a, b) => (b.confidence_score || 0) - (a.confidence_score || 0));
  }, [visibleTasks]);

  const [swipeIndex, setSwipeIndex] = useState(0);
  useEffect(() => {
    setSwipeIndex(0);
  }, [opsDomain, selectedProfileId]);

  const currentSwipeTask = swipeQueue[swipeIndex] || null;

  const clearUndo = useCallback(() => {
    if (undoTimerRef.current) {
      clearTimeout(undoTimerRef.current);
      undoTimerRef.current = null;
    }
    setUndo(null);
  }, []);

  useEffect(() => {
    return () => {
      if (undoTimerRef.current) {
        clearTimeout(undoTimerRef.current);
      }
    };
  }, []);

  const showUndo = useCallback((next: UndoState) => {
    if (undoTimerRef.current) {
      clearTimeout(undoTimerRef.current);
      undoTimerRef.current = null;
    }
    setUndo(next);
    undoTimerRef.current = setTimeout(() => {
      setUndo(null);
      undoTimerRef.current = null;
    }, 5500);
  }, []);

  const mutateStatus = useCallback(
    async (task: Task, nextStatus: string, opts?: { showUndo?: boolean; swipeIndexBefore?: number }): Promise<boolean> => {
      const prev = task;
      setTasks((cur) => cur.map((t) => (t.id === task.id ? { ...t, status: nextStatus } : t)));
      try {
        const verifiedAt =
          nextStatus === 'approved' || nextStatus === 'rejected'
            ? new Date().toISOString()
            : nextStatus === 'pending'
              ? null
              : undefined;
        const updated = await updateTaskStatus({ taskId: task.id, status: nextStatus, verifiedAt });
        setTasks((cur) => cur.map((t) => (t.id === task.id ? updated : t)));

        if (opts?.showUndo) {
          const label = nextStatus === 'approved' ? 'Approved' : nextStatus === 'rejected' ? 'Rejected' : 'Updated';
          showUndo({
            taskId: task.id,
            prevStatus: String(prev.status || 'pending'),
            nextStatus,
            label,
            swipeIndexBefore: opts.swipeIndexBefore,
          });
        }

        return true;
      } catch (err: any) {
        setTasks((cur) => cur.map((t) => (t.id === task.id ? prev : t)));
        setError(err?.message || 'Failed to update task');
        return false;
      }
    },
    [showUndo]
  );

  // --- Swipe gesture ---
  const pan = useRef(new Animated.ValueXY()).current;
  const [swipeHint, setSwipeHint] = useState<string | null>(null);

  const resetCard = useCallback(() => {
    setSwipeHint(null);
    Animated.spring(pan, {
      toValue: { x: 0, y: 0 },
      useNativeDriver: false,
    }).start();
  }, [pan]);

  const commitSwipe = useCallback(
    async (direction: 'left' | 'right' | 'up' | 'down') => {
      const t = currentSwipeTask;
      if (!t) return;

      if (direction === 'up') {
        // skip = move to end (just advance index)
        setSwipeIndex((i) => Math.min(i + 1, Math.max(0, swipeQueue.length - 1)));
        resetCard();
        return;
      }

      if (direction === 'down') {
        navigation.navigate('ContextStudio', { taskId: t.id });
        resetCard();
        return;
      }

      const nextStatus = direction === 'right' ? 'approved' : 'rejected';
      const ok = await mutateStatus(t, nextStatus, { showUndo: true, swipeIndexBefore: swipeIndex });
      if (!ok) {
        resetCard();
        return;
      }
      setSwipeIndex((i) => Math.min(i + 1, Math.max(0, swipeQueue.length - 1)));
      resetCard();
    },
    [currentSwipeTask, mutateStatus, navigation, resetCard, swipeIndex, swipeQueue.length]
  );

  const handleUndo = useCallback(async () => {
    if (!undo) return;
    const t = tasks.find((x) => x.id === undo.taskId) || null;
    const fallback: Task =
      t ||
      ({
        id: undo.taskId,
        summary: '',
        status: undo.nextStatus,
        task_type: 'task',
        confidence_score: null,
      } as any);
    clearUndo();
    await mutateStatus(fallback, undo.prevStatus, { showUndo: false });
    if (typeof undo.swipeIndexBefore === 'number') {
      setSwipeIndex(Math.max(0, undo.swipeIndexBefore));
    }
  }, [clearUndo, mutateStatus, tasks, undo]);

  const panResponder = useMemo(() => {
    return PanResponder.create({
      onMoveShouldSetPanResponder: (_evt, gesture) => {
        return Math.abs(gesture.dx) > 6 || Math.abs(gesture.dy) > 6;
      },
      onPanResponderMove: (_evt, gesture) => {
        pan.setValue({ x: gesture.dx, y: gesture.dy });
        const absX = Math.abs(gesture.dx);
        const absY = Math.abs(gesture.dy);
        if (absX > absY) {
          if (gesture.dx > 24) setSwipeHint('approve');
          else if (gesture.dx < -24) setSwipeHint('reject');
          else setSwipeHint(null);
        } else {
          if (gesture.dy < -24) setSwipeHint('skip');
          else if (gesture.dy > 24) setSwipeHint('context');
          else setSwipeHint(null);
        }
      },
      onPanResponderRelease: async (_evt, gesture) => {
        const absX = Math.abs(gesture.dx);
        const absY = Math.abs(gesture.dy);
        const threshold = 90;
        if (absX > absY && absX > threshold) {
          await commitSwipe(gesture.dx > 0 ? 'right' : 'left');
          return;
        }
        if (absY > absX && absY > threshold) {
          await commitSwipe(gesture.dy > 0 ? 'down' : 'up');
          return;
        }
        resetCard();
      },
    });
  }, [commitSwipe, pan, resetCard]);

  return (
    <SafeAreaView style={styles.safe}>
      <View style={styles.header}>
        <View style={{ flex: 1 }}>
          <Text style={styles.title}>Ops</Text>
          <Text style={styles.subtitle}>Queue + swipe + context</Text>
        </View>
        <View style={styles.modeRow}>
          <TouchableOpacity
            style={[styles.modePill, viewMode !== 'queue' && styles.modePillInactive]}
            onPress={() => setViewMode('queue')}
          >
            <Text style={[styles.modeText, viewMode !== 'queue' && styles.modeTextInactive]}>Queue</Text>
          </TouchableOpacity>
          <TouchableOpacity
            style={[styles.modePill, viewMode !== 'swipe' && styles.modePillInactive]}
            onPress={() => setViewMode('swipe')}
          >
            <Text style={[styles.modeText, viewMode !== 'swipe' && styles.modeTextInactive]}>Swipe</Text>
          </TouchableOpacity>
        </View>
      </View>

      {error ? <Text style={styles.inlineError}>{error}</Text> : null}

      <View style={styles.row}>
        {([
          { key: 'finance', label: 'Finance' },
          { key: 'engineering', label: 'Engineering' },
          { key: 'growth', label: 'Growth' },
        ] as const).map((d) => {
          const active = d.key === opsDomain;
          return (
            <TouchableOpacity
              key={d.key}
              style={[styles.pill, !active && styles.pillInactive]}
              onPress={() => setOpsDomain(d.key)}
            >
              <Text style={[styles.pillText, !active && styles.pillTextInactive]}>{d.label}</Text>
            </TouchableOpacity>
          );
        })}
      </View>

      <View style={styles.row}>
        <Text style={styles.profileLabel}>Business</Text>
        <FlatList
          horizontal
          data={[{ id: 'all', name: 'All' }, ...profiles] as any[]}
          keyExtractor={(p) => p.id}
          showsHorizontalScrollIndicator={false}
          contentContainerStyle={{ gap: 10, paddingRight: 12 }}
          renderItem={({ item }) => {
            const id = item.id === 'all' ? null : item.id;
            const active = id === selectedProfileId;
            return (
              <TouchableOpacity
                style={[styles.smallPill, !active && styles.smallPillInactive]}
                onPress={() => setSelectedProfileId(id)}
                disabled={profilesLoading}
              >
                <Text style={[styles.smallPillText, !active && styles.smallPillTextInactive]} numberOfLines={1}>
                  {item.name}
                </Text>
              </TouchableOpacity>
            );
          }}
        />
      </View>

      {loading ? (
        <View style={styles.center}>
          <ActivityIndicator size="large" color="#FFB700" />
        </View>
      ) : viewMode === 'queue' ? (
        <>
          <View style={styles.row}>
            {['pending', 'needs_context', 'approved', 'rejected', 'failed'].map((s) => {
              const active = s === statusFilter;
              return (
                <TouchableOpacity
                  key={s}
                  style={[styles.smallPill, !active && styles.smallPillInactive]}
                  onPress={() => setStatusFilter(s)}
                >
                  <Text style={[styles.smallPillText, !active && styles.smallPillTextInactive]}>{statusLabel(s)}</Text>
                </TouchableOpacity>
              );
            })}
          </View>

          <FlatList
            data={queueTasks}
            keyExtractor={(t) => t.id}
            contentContainerStyle={styles.list}
            refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor="#FFB700" />}
            renderItem={({ item }) => (
              <View style={styles.card}>
                <TouchableOpacity onPress={() => navigation.navigate('TaskDetail', { taskId: item.id })}>
                  <Text style={styles.cardTitle} numberOfLines={2}>
                    {item.summary || item.task_type}
                  </Text>
                  <View style={styles.metaRow}>
                    <Text style={styles.metaText}>Status: {statusLabel(item.status)}</Text>
                    <Text style={styles.metaText}>Conf: {formatPercent(item.confidence_score)}</Text>
                  </View>
                </TouchableOpacity>

                <View style={styles.actionRow}>
                  <TouchableOpacity style={[styles.actionBtn, styles.btnApprove]} onPress={() => mutateStatus(item, 'approved', { showUndo: true })}>
                    <Text style={styles.btnTextDark}>Approve</Text>
                  </TouchableOpacity>
                  <TouchableOpacity style={[styles.actionBtn, styles.btnReject]} onPress={() => mutateStatus(item, 'rejected', { showUndo: true })}>
                    <Text style={styles.btnTextLight}>Reject</Text>
                  </TouchableOpacity>
                  <TouchableOpacity style={[styles.actionBtn, styles.btnContext]} onPress={() => navigation.navigate('ContextStudio', { taskId: item.id })}>
                    <Text style={styles.btnTextLight}>Context</Text>
                  </TouchableOpacity>
                </View>
              </View>
            )}
            ListEmptyComponent={
              <View style={styles.empty}>
                <Text style={styles.emptyTitle}>No tasks</Text>
                <Text style={styles.emptyText}>Try another status or refresh.</Text>
              </View>
            }
          />
        </>
      ) : (
        <View style={styles.swipeWrap}>
          {currentSwipeTask ? (
            <>
              <View style={styles.swipeLegend}>
                <Text style={styles.legendText}>Left: Reject · Right: Approve</Text>
                <Text style={styles.legendText}>Up: Skip · Down: Context</Text>
              </View>

              <Animated.View
                {...panResponder.panHandlers}
                style={[
                  styles.swipeCard,
                  {
                    transform: [{ translateX: pan.x }, { translateY: pan.y }, { rotate: pan.x.interpolate({
                      inputRange: [-220, 0, 220],
                      outputRange: ['-10deg', '0deg', '10deg'],
                    }) }],
                  },
                ]}
              >
                <Text style={styles.swipeTitle} numberOfLines={3}>{currentSwipeTask.summary || currentSwipeTask.task_type}</Text>
                <Text style={styles.swipeMeta}>Confidence {formatPercent(currentSwipeTask.confidence_score)}</Text>
                {swipeHint ? (
                  <View style={styles.hintPill}>
                    <Text style={styles.hintText}>{swipeHint}</Text>
                  </View>
                ) : null}

                <TouchableOpacity
                  style={styles.openBtn}
                  onPress={() => navigation.navigate('ContextStudio', { taskId: currentSwipeTask.id })}
                >
                  <Text style={styles.openBtnText}>Open Context Studio</Text>
                </TouchableOpacity>
              </Animated.View>

              <View style={styles.swipeCount}>
                <Text style={styles.metaText}>Pending: {swipeQueue.length} · Showing {Math.min(swipeIndex + 1, swipeQueue.length)}/{swipeQueue.length}</Text>
              </View>
            </>
          ) : (
            <View style={styles.empty}>
              <Text style={styles.emptyTitle}>No pending tasks</Text>
              <Text style={styles.emptyText}>Switch domain or refresh.</Text>
              <TouchableOpacity style={styles.refreshBtn} onPress={onRefresh}>
                <Text style={styles.refreshBtnText}>Refresh</Text>
              </TouchableOpacity>
            </View>
          )}
        </View>
      )}

      {undo ? (
        <View style={styles.undoBar}>
          <Text style={styles.undoText} numberOfLines={1}>
            {undo.label}
          </Text>
          <TouchableOpacity style={styles.undoButton} onPress={handleUndo}>
            <Text style={styles.undoButtonText}>Undo</Text>
          </TouchableOpacity>
          <TouchableOpacity style={styles.undoDismiss} onPress={clearUndo}>
            <Text style={styles.undoDismissText}>Dismiss</Text>
          </TouchableOpacity>
        </View>
      ) : null}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: '#0f172a' },
  header: { paddingHorizontal: 16, paddingTop: 8, paddingBottom: 10, flexDirection: 'row', gap: 12, alignItems: 'flex-end' },
  title: { color: '#f8fafc', fontSize: 26, fontWeight: '900', letterSpacing: -0.5 },
  subtitle: { color: '#94a3b8', marginTop: 4 },
  modeRow: { flexDirection: 'row', gap: 10 },
  modePill: { backgroundColor: '#FFC800', borderRadius: 999, paddingHorizontal: 12, paddingVertical: 8 },
  modePillInactive: { backgroundColor: 'rgba(17, 24, 39, 0.85)', borderWidth: 1, borderColor: 'rgba(51,65,85,0.9)' },
  modeText: { color: '#0f172a', fontWeight: '900', fontSize: 12 },
  modeTextInactive: { color: '#e2e8f0' },
  row: { paddingHorizontal: 16, paddingBottom: 10, flexDirection: 'row', gap: 10, alignItems: 'center' },
  pill: { backgroundColor: '#FFC800', borderRadius: 999, paddingHorizontal: 12, paddingVertical: 8 },
  pillInactive: { backgroundColor: 'rgba(17, 24, 39, 0.85)', borderWidth: 1, borderColor: 'rgba(51,65,85,0.9)' },
  pillText: { color: '#0f172a', fontWeight: '900', fontSize: 12 },
  pillTextInactive: { color: '#e2e8f0' },
  profileLabel: { color: '#94a3b8', fontSize: 12, fontWeight: '800', letterSpacing: 0.6, textTransform: 'uppercase' },
  smallPill: { backgroundColor: '#FFC800', borderRadius: 999, paddingHorizontal: 12, paddingVertical: 8, maxWidth: 180 },
  smallPillInactive: { backgroundColor: 'rgba(17, 24, 39, 0.85)', borderWidth: 1, borderColor: 'rgba(51,65,85,0.9)' },
  smallPillText: { color: '#0f172a', fontWeight: '900', fontSize: 12 },
  smallPillTextInactive: { color: '#e2e8f0' },
  inlineError: { color: '#fda4af', paddingHorizontal: 16, paddingBottom: 6 },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  list: { paddingHorizontal: 16, paddingTop: 4, paddingBottom: 24, gap: 10 },
  card: { backgroundColor: '#111827', borderRadius: 18, padding: 14, borderWidth: 1, borderColor: 'rgba(51, 65, 85, 0.9)' },
  cardTitle: { color: '#f8fafc', fontWeight: '800', fontSize: 15, lineHeight: 20 },
  metaRow: { marginTop: 10, flexDirection: 'row', justifyContent: 'space-between', gap: 10 },
  metaText: { color: '#cbd5e1', fontSize: 12 },
  actionRow: { marginTop: 12, flexDirection: 'row', gap: 10 },
  actionBtn: { flex: 1, borderRadius: 14, paddingVertical: 10, alignItems: 'center', borderWidth: 1 },
  btnApprove: { backgroundColor: '#FFC800', borderColor: 'rgba(255,200,0,0.7)' },
  btnReject: { backgroundColor: 'rgba(248, 113, 113, 0.15)', borderColor: 'rgba(248, 113, 113, 0.5)' },
  btnContext: { backgroundColor: 'rgba(59, 130, 246, 0.15)', borderColor: 'rgba(59, 130, 246, 0.5)' },
  btnTextDark: { color: '#0f172a', fontWeight: '900' },
  btnTextLight: { color: '#e2e8f0', fontWeight: '900' },
  empty: { padding: 18, borderRadius: 18, borderWidth: 1, borderColor: 'rgba(51,65,85,0.6)', margin: 16 },
  emptyTitle: { color: '#e2e8f0', fontWeight: '800' },
  emptyText: { color: '#94a3b8', marginTop: 6 },
  refreshBtn: { marginTop: 14, borderWidth: 1, borderColor: 'rgba(255,200,0,0.4)', borderRadius: 14, paddingVertical: 12, alignItems: 'center' },
  refreshBtnText: { color: '#FFC800', fontWeight: '900' },
  swipeWrap: { flex: 1, paddingHorizontal: 16, paddingTop: 8 },
  swipeLegend: { paddingVertical: 8 },
  legendText: { color: '#94a3b8', fontSize: 12 },
  swipeCard: { flex: 1, maxHeight: 420, backgroundColor: '#111827', borderRadius: 22, padding: 16, borderWidth: 1, borderColor: 'rgba(51, 65, 85, 0.9)', justifyContent: 'space-between' },
  swipeTitle: { color: '#f8fafc', fontWeight: '900', fontSize: 18, lineHeight: 22 },
  swipeMeta: { color: '#cbd5e1', marginTop: 10 },
  hintPill: { marginTop: 12, alignSelf: 'flex-start', backgroundColor: 'rgba(255,200,0,0.18)', borderRadius: 999, paddingHorizontal: 10, paddingVertical: 6, borderWidth: 1, borderColor: 'rgba(255,200,0,0.35)' },
  hintText: { color: '#FFC800', fontWeight: '900', textTransform: 'uppercase', letterSpacing: 0.8, fontSize: 11 },
  openBtn: { marginTop: 16, backgroundColor: '#FFC800', borderRadius: 14, paddingVertical: 12, alignItems: 'center' },
  openBtnText: { color: '#0f172a', fontWeight: '900' },
  swipeCount: { paddingVertical: 12, alignItems: 'center' },
  undoBar: {
    position: 'absolute',
    left: 12,
    right: 12,
    bottom: 12,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    backgroundColor: 'rgba(17, 24, 39, 0.98)',
    borderRadius: 18,
    paddingHorizontal: 14,
    paddingVertical: 12,
    borderWidth: 1,
    borderColor: 'rgba(51, 65, 85, 0.9)',
  },
  undoText: { flex: 1, color: '#e2e8f0', fontWeight: '800' },
  undoButton: { backgroundColor: '#FFC800', borderRadius: 12, paddingHorizontal: 12, paddingVertical: 8 },
  undoButtonText: { color: '#0f172a', fontWeight: '900' },
  undoDismiss: { borderWidth: 1, borderColor: 'rgba(148, 163, 184, 0.35)', borderRadius: 12, paddingHorizontal: 10, paddingVertical: 8 },
  undoDismissText: { color: '#cbd5e1', fontWeight: '800' },
});
