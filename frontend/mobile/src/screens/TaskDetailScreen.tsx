import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ActivityIndicator,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';
import type { RouteProp } from '@react-navigation/native';
import { useRoute } from '@react-navigation/native';

import type { RootStackParamList } from '../navigation/types';
import type { Task } from '../types/api';
import { fetchTaskById, updateTaskStatus } from '../lib/api';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';

type Nav = NativeStackNavigationProp<RootStackParamList>;

type R = RouteProp<RootStackParamList, 'TaskDetail'>;

export function TaskDetailScreen() {
  const route = useRoute<R>();
  const { taskId } = route.params;
  const navigation = useNavigation<Nav>();

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [task, setTask] = useState<Task | null>(null);
  const [mutating, setMutating] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      const found = await fetchTaskById(taskId);
      setTask(found);
    } catch (err: any) {
      setError(err?.message || 'Failed to load task');
      setTask(null);
    }
  }, [taskId]);

  useEffect(() => {
    (async () => {
      setLoading(true);
      await load();
      setLoading(false);
    })();
  }, [load]);

  const header = useMemo(() => {
    if (!task) return 'Task';
    return task.summary || task.task_type;
  }, [task]);

  const mutateStatus = useCallback(
    async (status: string) => {
      if (!task) return;
      if (mutating) return;
      setMutating(true);
      setError(null);
      const prev = task;
      const verifiedAt = status === 'approved' || status === 'rejected' ? new Date().toISOString() : status === 'pending' ? null : undefined;
      setTask({ ...task, status });
      try {
        const updated = await updateTaskStatus({ taskId: task.id, status, verifiedAt });
        setTask(updated);
      } catch (err: any) {
        setTask(prev);
        setError(err?.message || 'Failed to update task');
      } finally {
        setMutating(false);
      }
    },
    [mutating, task]
  );

  return (
    <SafeAreaView style={styles.safe}>
      <ScrollView contentContainerStyle={styles.content}>
        <Text style={styles.title} numberOfLines={3}>
          {header}
        </Text>

        {loading ? (
          <View style={styles.center}>
            <ActivityIndicator size="large" color="#FFB700" />
          </View>
        ) : (
          <>
            {error ? <Text style={styles.error}>{error}</Text> : null}
            {task ? (
              <View style={styles.card}>
                <View style={styles.row}>
                  <Text style={styles.label}>Status</Text>
                  <Text style={styles.value}>{task.status}</Text>
                </View>
                <View style={styles.row}>
                  <Text style={styles.label}>Type</Text>
                  <Text style={styles.value}>{task.task_type}</Text>
                </View>
                <View style={styles.row}>
                  <Text style={styles.label}>Confidence</Text>
                  <Text style={styles.value}>{Math.round(task.confidence_score || 0)}%</Text>
                </View>

                {task.created_at ? (
                  <View style={styles.row}>
                    <Text style={styles.label}>Created</Text>
                    <Text style={styles.value}>{String(task.created_at).slice(0, 19)}</Text>
                  </View>
                ) : null}
                {task.verified_at ? (
                  <View style={styles.row}>
                    <Text style={styles.label}>Verified</Text>
                    <Text style={styles.value}>{String(task.verified_at).slice(0, 19)}</Text>
                  </View>
                ) : null}
                {task.tags && task.tags.length ? (
                  <View style={styles.tagsRow}>
                    {task.tags.slice(0, 8).map((t) => (
                      <View key={t} style={styles.tagPill}>
                        <Text style={styles.tagText}>{t}</Text>
                      </View>
                    ))}
                  </View>
                ) : null}

                <View style={styles.divider} />
                <Text style={styles.note}>
                  Use Context Studio to ask follow-ups and pin this task in chat.
                </Text>

                <View style={styles.actionsRow}>
                  <TouchableOpacity
                    style={[styles.actionButton, styles.actionApprove, mutating && styles.actionDisabled]}
                    onPress={() => mutateStatus('approved')}
                    disabled={mutating}
                  >
                    <Text style={styles.actionTextDark}>Approve</Text>
                  </TouchableOpacity>
                  <TouchableOpacity
                    style={[styles.actionButton, styles.actionReject, mutating && styles.actionDisabled]}
                    onPress={() => mutateStatus('rejected')}
                    disabled={mutating}
                  >
                    <Text style={styles.actionTextLight}>Reject</Text>
                  </TouchableOpacity>
                </View>

                <View style={styles.actionsRow}>
                  <TouchableOpacity
                    style={[styles.actionButton, styles.actionContext, mutating && styles.actionDisabled]}
                    onPress={() => mutateStatus('needs_context')}
                    disabled={mutating}
                  >
                    <Text style={styles.actionTextLight}>Needs Context</Text>
                  </TouchableOpacity>
                  <TouchableOpacity
                    style={[styles.actionButton, styles.actionPending, mutating && styles.actionDisabled]}
                    onPress={() => mutateStatus('pending')}
                    disabled={mutating}
                  >
                    <Text style={styles.actionTextLight}>Re-Queue</Text>
                  </TouchableOpacity>
                </View>

                <TouchableOpacity
                  style={styles.primaryButton}
                  onPress={() => navigation.navigate('ContextStudio', { taskId })}
                >
                  <Text style={styles.primaryButtonText}>Open Context Studio</Text>
                </TouchableOpacity>

                {task.extracted_data ? (
                  <>
                    <View style={styles.divider} />
                    <Text style={styles.sectionTitle}>Extracted Data</Text>
                    <View style={styles.codeBox}>
                      <Text style={styles.codeText} selectable>
                        {safeJson(task.extracted_data)}
                      </Text>
                    </View>
                  </>
                ) : null}
              </View>
            ) : null}

            <TouchableOpacity style={styles.secondaryButton} onPress={load}>
              <Text style={styles.secondaryButtonText}>Refresh</Text>
            </TouchableOpacity>
          </>
        )}
      </ScrollView>
    </SafeAreaView>
  );
}

function safeJson(value: unknown): string {
  try {
    const s = JSON.stringify(value, null, 2) || '';
    return s.length > 12000 ? `${s.slice(0, 12000)}\n…` : s;
  } catch {
    return String(value || '');
  }
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: '#0f172a' },
  content: { padding: 16, gap: 12, paddingBottom: 30 },
  title: { color: '#f8fafc', fontSize: 22, fontWeight: '900', letterSpacing: -0.3 },
  center: { paddingTop: 22 },
  error: { color: '#fda4af' },
  card: {
    backgroundColor: '#111827',
    borderRadius: 18,
    padding: 14,
    borderWidth: 1,
    borderColor: 'rgba(51, 65, 85, 0.9)',
  },
  row: { flexDirection: 'row', justifyContent: 'space-between', gap: 10, paddingVertical: 8 },
  label: { color: '#94a3b8', fontSize: 12, fontWeight: '800', textTransform: 'uppercase', letterSpacing: 0.6 },
  value: { color: '#e2e8f0', fontSize: 13, fontWeight: '700', flexShrink: 1, textAlign: 'right' },
  divider: { height: 1, backgroundColor: 'rgba(51,65,85,0.6)', marginVertical: 12 },
  note: { color: '#cbd5e1', lineHeight: 18 },
  sectionTitle: { marginTop: 4, color: '#e2e8f0', fontWeight: '900', letterSpacing: 0.6, textTransform: 'uppercase', fontSize: 12 },
  codeBox: {
    marginTop: 10,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: 'rgba(51, 65, 85, 0.9)',
    backgroundColor: 'rgba(15, 23, 42, 0.7)',
    padding: 12,
  },
  codeText: { color: '#e2e8f0', fontFamily: 'Courier', fontSize: 12, lineHeight: 16 },
  tagsRow: { marginTop: 10, flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  tagPill: {
    borderRadius: 999,
    borderWidth: 1,
    borderColor: 'rgba(255,200,0,0.25)',
    backgroundColor: 'rgba(255,200,0,0.10)',
    paddingHorizontal: 10,
    paddingVertical: 6,
  },
  tagText: { color: '#FFC800', fontWeight: '900', fontSize: 11 },
  actionsRow: { marginTop: 12, flexDirection: 'row', gap: 10 },
  actionButton: { flex: 1, borderRadius: 14, paddingVertical: 12, alignItems: 'center', borderWidth: 1 },
  actionApprove: { backgroundColor: '#FFC800', borderColor: 'rgba(255,200,0,0.7)' },
  actionReject: { backgroundColor: 'rgba(248, 113, 113, 0.15)', borderColor: 'rgba(248, 113, 113, 0.5)' },
  actionContext: { backgroundColor: 'rgba(59, 130, 246, 0.15)', borderColor: 'rgba(59, 130, 246, 0.5)' },
  actionPending: { backgroundColor: 'rgba(148, 163, 184, 0.12)', borderColor: 'rgba(148, 163, 184, 0.4)' },
  actionDisabled: { opacity: 0.55 },
  actionTextDark: { color: '#0f172a', fontWeight: '900' },
  actionTextLight: { color: '#e2e8f0', fontWeight: '900' },
  primaryButton: {
    marginTop: 14,
    backgroundColor: '#FFC800',
    borderRadius: 14,
    paddingVertical: 12,
    alignItems: 'center',
  },
  primaryButtonText: { color: '#0f172a', fontWeight: '900' },
  secondaryButton: {
    borderColor: '#475569',
    borderWidth: 1,
    borderRadius: 14,
    paddingVertical: 12,
    alignItems: 'center',
  },
  secondaryButtonText: { color: '#e2e8f0', fontWeight: '800' },
});
