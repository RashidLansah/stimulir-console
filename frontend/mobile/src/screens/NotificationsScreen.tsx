import React, { useCallback, useEffect, useState } from 'react';
import {
  ActivityIndicator,
  FlatList,
  RefreshControl,
  SafeAreaView,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';

import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';

import type { NotificationItem } from '../types/api';
import { fetchNotifications, markNotificationRead, openNotification } from '../lib/api';
import type { RootStackParamList } from '../navigation/types';

type Nav = NativeStackNavigationProp<RootStackParamList>;

function extractTaskId(deepLinkPath: string): string | null {
  const m = String(deepLinkPath || '').match(/\/context\/([0-9a-fA-F-]{36})/);
  return m ? m[1] : null;
}

function shouldOpenContext(deepLinkPath: string): boolean {
  const p = String(deepLinkPath || '').toLowerCase();
  return p.includes('/context/');
}

export function NotificationsScreen() {
  const navigation = useNavigation<Nav>();
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [items, setItems] = useState<NotificationItem[]>([]);

  const load = useCallback(async () => {
    setError(null);
    try {
      const rows = await fetchNotifications();
      setItems(rows);
    } catch (err: any) {
      setError(err?.message || 'Failed to load notifications');
    }
  }, []);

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
        <Text style={styles.title}>Inbox</Text>
        <Text style={styles.subtitle}>Agent notifications</Text>
      </View>

      {error ? <Text style={styles.inlineError}>{error}</Text> : null}

      {loading ? (
        <View style={styles.center}>
          <ActivityIndicator size="large" color="#FFB700" />
        </View>
      ) : (
        <FlatList
          data={items}
          keyExtractor={(n) => n.id}
          contentContainerStyle={styles.list}
          refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor="#FFB700" />}
          renderItem={({ item }) => (
            <TouchableOpacity
              style={[styles.card, item.is_read ? styles.cardRead : null]}
              onPress={async () => {
                try {
                  const res = await openNotification(item.id);
                  const taskId = extractTaskId(res.deep_link_path) || item.task_id || null;
                  if (taskId) {
                    if (shouldOpenContext(res.deep_link_path)) {
                      navigation.navigate('ContextStudio', { taskId });
                    } else {
                      navigation.navigate('TaskDetail', { taskId });
                    }
                  }
                } catch {
                  // ignore
                } finally {
                  if (!item.is_read) {
                    try {
                      await markNotificationRead(item.id);
                      setItems((cur) => cur.map((n) => (n.id === item.id ? { ...n, is_read: true } : n)));
                    } catch {
                      // ignore
                    }
                  }
                }
              }}
            >
              <Text style={styles.cardTitle} numberOfLines={2}>
                {item.title}
              </Text>
              <Text style={styles.cardBody} numberOfLines={3}>
                {item.message || item.type}
              </Text>
              <Text style={styles.cardMeta}>{new Date(item.created_at).toISOString().slice(0, 10)}</Text>
            </TouchableOpacity>
          )}
          ListEmptyComponent={
            <View style={styles.empty}>
              <Text style={styles.emptyTitle}>No notifications</Text>
              <Text style={styles.emptyText}>When agents need you, you’ll see it here.</Text>
            </View>
          }
        />
      )}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: '#0f172a' },
  header: { paddingHorizontal: 16, paddingTop: 8, paddingBottom: 10 },
  title: { color: '#f8fafc', fontSize: 26, fontWeight: '900', letterSpacing: -0.5 },
  subtitle: { color: '#94a3b8', marginTop: 4 },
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
  cardRead: { opacity: 0.82 },
  cardTitle: { color: '#f8fafc', fontWeight: '800', fontSize: 15, lineHeight: 20 },
  cardBody: { color: '#cbd5e1', marginTop: 8, lineHeight: 18 },
  cardMeta: { color: '#94a3b8', marginTop: 10, fontSize: 12 },
  empty: { padding: 18, borderRadius: 18, borderWidth: 1, borderColor: 'rgba(51,65,85,0.6)' },
  emptyTitle: { color: '#e2e8f0', fontWeight: '800' },
  emptyText: { color: '#94a3b8', marginTop: 6 },
});
