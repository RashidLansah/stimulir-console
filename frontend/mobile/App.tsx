import React, { useEffect, useMemo, useState } from 'react';
import {
  ActivityIndicator,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import { fetchNotifications, fetchTasks, login, logout } from './src/lib/api';
import { supabase } from './src/lib/supabase';
import { usePushRegistration } from './src/hooks/usePushRegistration';
import type { NotificationItem, Task } from './src/types/api';

export default function App() {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [sessionReady, setSessionReady] = useState(false);
  const [loading, setLoading] = useState(false);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [error, setError] = useState<string | null>(null);

  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const { registered: pushRegistered, error: pushError } = usePushRegistration(isAuthenticated);

  useEffect(() => {
    supabase.auth.getSession().then(({ data }) => {
      setIsAuthenticated(Boolean(data.session));
      setSessionReady(true);
    });

    const { data: sub } = supabase.auth.onAuthStateChange((_event, session) => {
      setIsAuthenticated(Boolean(session));
    });

    return () => {
      sub.subscription.unsubscribe();
    };
  }, []);

  const refreshData = async () => {
    setLoading(true);
    setError(null);
    try {
      const [taskRows, notificationRows] = await Promise.all([fetchTasks(), fetchNotifications()]);
      setTasks(taskRows);
      setNotifications(notificationRows);
    } catch (err: any) {
      setError(err?.message || 'Failed to load data');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (isAuthenticated) {
      refreshData();
    } else {
      setTasks([]);
      setNotifications([]);
    }
  }, [isAuthenticated]);

  const inboxCount = useMemo(() => notifications.filter((n) => !n.is_read).length, [notifications]);

  if (!sessionReady) {
    return (
      <SafeAreaView style={styles.centered}>
        <ActivityIndicator size="large" color="#FFC800" />
      </SafeAreaView>
    );
  }

  if (!isAuthenticated) {
    return (
      <SafeAreaView style={styles.container}>
        <View style={styles.header}>
          <Text style={styles.title}>Stimulir Console</Text>
          <Text style={styles.subtitle}>iPhone Operator App</Text>
        </View>

        <View style={styles.card}>
          <TextInput
            autoCapitalize="none"
            placeholder="Email"
            placeholderTextColor="#64748b"
            style={styles.input}
            value={email}
            onChangeText={setEmail}
          />
          <TextInput
            secureTextEntry
            placeholder="Password"
            placeholderTextColor="#64748b"
            style={styles.input}
            value={password}
            onChangeText={setPassword}
          />
          <TouchableOpacity
            style={styles.button}
            onPress={async () => {
              setLoading(true);
              setError(null);
              try {
                await login(email, password);
              } catch (err: any) {
                setError(err?.message || 'Login failed');
              } finally {
                setLoading(false);
              }
            }}
          >
            {loading ? <ActivityIndicator color="#0f172a" /> : <Text style={styles.buttonText}>Sign In</Text>}
          </TouchableOpacity>

          {error ? <Text style={styles.error}>{error}</Text> : null}
        </View>
      </SafeAreaView>
    );
  }

  return (
    <SafeAreaView style={styles.container}>
      <View style={styles.topBar}>
        <View>
          <Text style={styles.title}>Stimulir Ops</Text>
          <Text style={styles.subtitle}>Tasks: {tasks.length} | Inbox unread: {inboxCount}</Text>
        </View>
        <TouchableOpacity style={styles.secondaryButton} onPress={() => logout()}>
          <Text style={styles.secondaryButtonText}>Logout</Text>
        </TouchableOpacity>
      </View>

      <View style={styles.statusRow}>
        <Text style={styles.statusChip}>{pushRegistered ? 'Push ready' : 'Push pending'}</Text>
        {pushError ? <Text style={styles.error}>{pushError}</Text> : null}
      </View>

      <TouchableOpacity style={styles.button} onPress={refreshData}>
        <Text style={styles.buttonText}>{loading ? 'Refreshing...' : 'Refresh'}</Text>
      </TouchableOpacity>

      <ScrollView style={styles.scroll} contentContainerStyle={styles.scrollContent}>
        <Text style={styles.sectionTitle}>Task Queue</Text>
        {tasks.map((task) => (
          <View key={task.id} style={styles.itemCard}>
            <Text style={styles.itemTitle}>{task.summary || task.task_type}</Text>
            <Text style={styles.itemMeta}>Status: {task.status} | Confidence: {Math.round(task.confidence_score || 0)}%</Text>
          </View>
        ))}

        <Text style={styles.sectionTitle}>Notifications</Text>
        {notifications.map((notification) => (
          <View key={notification.id} style={styles.itemCard}>
            <Text style={styles.itemTitle}>{notification.title}</Text>
            <Text style={styles.itemMeta}>{notification.message || notification.type}</Text>
          </View>
        ))}
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: '#0f172a',
    paddingHorizontal: 16,
    paddingTop: 24,
  },
  centered: {
    flex: 1,
    justifyContent: 'center',
    alignItems: 'center',
    backgroundColor: '#0f172a',
  },
  header: {
    marginBottom: 24,
  },
  topBar: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    marginBottom: 12,
  },
  title: {
    color: '#f8fafc',
    fontSize: 26,
    fontWeight: '700',
  },
  subtitle: {
    color: '#cbd5e1',
    marginTop: 4,
  },
  card: {
    backgroundColor: '#111827',
    borderRadius: 16,
    padding: 16,
    gap: 12,
    borderColor: '#334155',
    borderWidth: 1,
  },
  input: {
    borderWidth: 1,
    borderColor: '#334155',
    borderRadius: 12,
    color: '#f8fafc',
    paddingHorizontal: 12,
    paddingVertical: 10,
  },
  button: {
    backgroundColor: '#FFC800',
    borderRadius: 12,
    alignItems: 'center',
    justifyContent: 'center',
    paddingVertical: 12,
    marginBottom: 8,
  },
  buttonText: {
    color: '#0f172a',
    fontWeight: '700',
  },
  secondaryButton: {
    borderColor: '#475569',
    borderWidth: 1,
    borderRadius: 10,
    paddingHorizontal: 10,
    paddingVertical: 6,
  },
  secondaryButtonText: {
    color: '#e2e8f0',
    fontWeight: '600',
  },
  statusRow: {
    marginBottom: 8,
    flexDirection: 'row',
    gap: 10,
    alignItems: 'center',
  },
  statusChip: {
    color: '#0f172a',
    backgroundColor: '#f59e0b',
    borderRadius: 20,
    paddingHorizontal: 10,
    paddingVertical: 4,
    fontWeight: '700',
    overflow: 'hidden',
  },
  scroll: {
    flex: 1,
  },
  scrollContent: {
    gap: 8,
    paddingBottom: 48,
  },
  sectionTitle: {
    color: '#e2e8f0',
    fontWeight: '700',
    fontSize: 18,
    marginTop: 12,
  },
  itemCard: {
    backgroundColor: '#111827',
    borderColor: '#334155',
    borderWidth: 1,
    borderRadius: 12,
    padding: 12,
    gap: 4,
  },
  itemTitle: {
    color: '#f8fafc',
    fontWeight: '700',
  },
  itemMeta: {
    color: '#cbd5e1',
    fontSize: 12,
  },
  error: {
    color: '#fda4af',
    marginTop: 4,
  },
});
