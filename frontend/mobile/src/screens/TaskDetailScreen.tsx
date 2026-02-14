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
import { fetchTasks } from '../lib/api';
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

  const load = useCallback(async () => {
    setError(null);
    try {
      const rows = await fetchTasks();
      const found = rows.find((t) => t.id === taskId) || null;
      setTask(found);
      if (!found) {
        setError('Task not found (try refreshing).');
      }
    } catch (err: any) {
      setError(err?.message || 'Failed to load task');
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

                <View style={styles.divider} />
                <Text style={styles.note}>
                  Use Context Studio to ask follow-ups and pin this task in chat.
                </Text>

                <TouchableOpacity
                  style={styles.primaryButton}
                  onPress={() => navigation.navigate('ContextStudio', { taskId })}
                >
                  <Text style={styles.primaryButtonText}>Open Context Studio</Text>
                </TouchableOpacity>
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
