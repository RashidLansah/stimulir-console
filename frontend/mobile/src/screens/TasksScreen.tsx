import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ActivityIndicator,
  FlatList,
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
import { fetchTasks, fetchTasksForProfile } from '../lib/api';
import type { RootStackParamList } from '../navigation/types';
import { useAuth } from '../state/auth';
import { useProfiles } from '../state/profile';

type Nav = NativeStackNavigationProp<RootStackParamList>;

function formatPercent(score: number | null | undefined) {
  const v = typeof score === 'number' ? Math.round(score) : 0;
  return `${Math.max(0, Math.min(100, v))}%`;
}

export function TasksScreen() {
  const navigation = useNavigation<Nav>();
  const { push } = useAuth();
  const { profiles, selectedProfileId, setSelectedProfileId, loading: profilesLoading } = useProfiles();

  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tasks, setTasks] = useState<Task[]>([]);

  const unreadChip = useMemo(() => {
    if (!push.error) {
      return push.registered ? 'Push ready' : 'Push pending';
    }
    return 'Push error';
  }, [push.error, push.registered]);

  const load = useCallback(async () => {
    setError(null);
    try {
      const rows = selectedProfileId
        ? await fetchTasksForProfile(selectedProfileId)
        : await fetchTasks();
      setTasks(rows);
    } catch (err: any) {
      setError(err?.message || 'Failed to load tasks');
    }
  }, [selectedProfileId]);

  useEffect(() => {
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

  return (
    <SafeAreaView style={styles.safe}>
      <View style={styles.header}>
        <View style={{ flex: 1 }}>
          <Text style={styles.title}>Tasks</Text>
          <Text style={styles.subtitle}>Queue across your businesses</Text>
        </View>
        <View style={styles.chip}>
          <Text style={styles.chipText}>{unreadChip}</Text>
        </View>
      </View>

      <View style={styles.profileRow}>
        <Text style={styles.profileLabel}>Business</Text>
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.profileScroller}>
          {profilesLoading && profiles.length === 0 ? (
            <View style={[styles.profilePill, styles.profilePillInactive]}>
              <Text style={styles.profilePillText}>Loading…</Text>
            </View>
          ) : null}
          {profiles.map((p) => {
            const active = p.id === selectedProfileId;
            return (
              <TouchableOpacity
                key={p.id}
                style={[styles.profilePill, !active && styles.profilePillInactive]}
                onPress={() => setSelectedProfileId(p.id)}
              >
                <Text style={[styles.profilePillText, !active && styles.profilePillTextInactive]} numberOfLines={1}>
                  {p.name}
                </Text>
              </TouchableOpacity>
            );
          })}
          <TouchableOpacity
            style={[styles.profilePill, styles.profilePillInactive]}
            onPress={() => setSelectedProfileId(null)}
          >
            <Text style={[styles.profilePillText, styles.profilePillTextInactive]}>All</Text>
          </TouchableOpacity>
        </ScrollView>
      </View>

      {push.error ? <Text style={styles.inlineError}>{push.error}</Text> : null}
      {error ? <Text style={styles.inlineError}>{error}</Text> : null}

      {loading ? (
        <View style={styles.center}>
          <ActivityIndicator size="large" color="#FFB700" />
        </View>
      ) : (
        <FlatList
          data={tasks}
          keyExtractor={(t) => t.id}
          contentContainerStyle={styles.list}
          refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor="#FFB700" />}
          renderItem={({ item }) => (
            <TouchableOpacity
              style={styles.card}
              onPress={() => navigation.navigate('TaskDetail', { taskId: item.id })}
            >
              <Text style={styles.cardTitle} numberOfLines={2}>
                {item.summary || item.task_type}
              </Text>
              <View style={styles.metaRow}>
                <Text style={styles.metaText}>Status: {item.status}</Text>
                <Text style={styles.metaText}>Confidence: {formatPercent(item.confidence_score)}</Text>
              </View>
            </TouchableOpacity>
          )}
          ListEmptyComponent={
            <View style={styles.empty}>
              <Text style={styles.emptyTitle}>No tasks</Text>
              <Text style={styles.emptyText}>When agents create work, it will show up here.</Text>
            </View>
          }
        />
      )}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: '#0f172a' },
  header: {
    paddingHorizontal: 16,
    paddingTop: 8,
    paddingBottom: 10,
    flexDirection: 'row',
    alignItems: 'flex-end',
    gap: 12,
  },
  title: { color: '#f8fafc', fontSize: 26, fontWeight: '900', letterSpacing: -0.5 },
  subtitle: { color: '#94a3b8', marginTop: 4 },
  chip: {
    backgroundColor: 'rgba(245, 158, 11, 0.95)',
    borderRadius: 999,
    paddingHorizontal: 10,
    paddingVertical: 6,
  },
  chipText: { color: '#0f172a', fontWeight: '900', fontSize: 12 },
  profileRow: { paddingHorizontal: 16, paddingBottom: 8 },
  profileLabel: { color: '#94a3b8', fontSize: 12, fontWeight: '800', marginBottom: 8, letterSpacing: 0.6, textTransform: 'uppercase' },
  profileScroller: { gap: 10, paddingRight: 16 },
  profilePill: {
    backgroundColor: '#FFC800',
    borderRadius: 999,
    paddingHorizontal: 12,
    paddingVertical: 8,
    maxWidth: 200,
  },
  profilePillInactive: { backgroundColor: 'rgba(17, 24, 39, 0.85)', borderWidth: 1, borderColor: 'rgba(51,65,85,0.9)' },
  profilePillText: { color: '#0f172a', fontWeight: '900', fontSize: 12 },
  profilePillTextInactive: { color: '#e2e8f0' },
  inlineError: { color: '#fda4af', paddingHorizontal: 16, paddingBottom: 6 },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  list: { paddingHorizontal: 16, paddingTop: 8, paddingBottom: 24, gap: 10 },
  card: {
    backgroundColor: '#111827',
    borderRadius: 18,
    padding: 14,
    borderWidth: 1,
    borderColor: 'rgba(51, 65, 85, 0.9)',
  },
  cardTitle: { color: '#f8fafc', fontWeight: '800', fontSize: 15, lineHeight: 20 },
  metaRow: { marginTop: 10, flexDirection: 'row', justifyContent: 'space-between', gap: 10 },
  metaText: { color: '#cbd5e1', fontSize: 12 },
  empty: { padding: 18, borderRadius: 18, borderWidth: 1, borderColor: 'rgba(51,65,85,0.6)' },
  emptyTitle: { color: '#e2e8f0', fontWeight: '800' },
  emptyText: { color: '#94a3b8', marginTop: 6 },
});
