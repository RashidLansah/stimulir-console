import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ActivityIndicator,
  FlatList,
  RefreshControl,
  SafeAreaView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  useWindowDimensions,
  View,
} from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';

import type { RootStackParamList } from '../navigation/types';
import type { NotificationItem } from '../types/api';
import { fetchNotifications, markNotificationRead, openNotification } from '../lib/api';
import { deleteLocalChatSession, listLocalChatSessions, type LocalChatSession } from '../lib/chat-history';
import { useOpsDomain } from '../state/ops-domain';
import { useProfiles } from '../state/profile';
import { monthScopeKey, useMonthScope } from '../state/month-scope';
import { MobileSegmentedControl } from '../components/mobile/MobileSegmentedControl';
import { colors, radii, spacing, typography } from '../lib/theme';
import { parseServerDeepLinkPath } from '../navigation/domain-routing';
import { fixturesEnabled, getFixtureChatSessions, getFixtureNotifications } from '../lib/parity-fixtures';

type Nav = NativeStackNavigationProp<RootStackParamList>;
type Tab = 'chats' | 'notifications';

function toFriendlyNotificationError(error: unknown): string {
  const status = Number((error as any)?.status || 0);
  if (status >= 500) {
    return 'Unable to load notifications right now.';
  }
  const message = String((error as any)?.detail || (error as any)?.message || '').trim();
  if (!message) {
    return 'Unable to load notifications right now.';
  }
  return message.length > 140 ? 'Unable to load notifications right now.' : message;
}

function formatRelative(dateString: string): string {
  const ts = +new Date(dateString);
  if (!Number.isFinite(ts)) return '';
  const now = Date.now();
  const diffMin = Math.floor((now - ts) / 60_000);
  if (diffMin < 1) return 'just now';
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffH = Math.floor(diffMin / 60);
  if (diffH < 24) return `${diffH}h ago`;
  const diffD = Math.floor(diffH / 24);
  if (diffD < 7) return `${diffD}d ago`;
  return new Date(ts).toISOString().slice(0, 10);
}

export function InboxScreen() {
  const navigation = useNavigation<Nav>();
  const { opsDomain } = useOpsDomain();
  const { profiles, selectedProfileId } = useProfiles();
  const { monthScope } = useMonthScope();
  const { width: screenWidth } = useWindowDimensions();
  const compactUi = screenWidth <= 390;
  const horizontalPad = compactUi ? spacing.md : spacing.lg;
  const [tab, setTab] = useState<Tab>('chats');
  const [search, setSearch] = useState('');
  const [sessions, setSessions] = useState<LocalChatSession[]>([]);

  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);

  const monthKey = useMemo(() => monthScopeKey(monthScope), [monthScope]);
  const activeProfileName = useMemo(
    () => profiles.find((profile) => profile.id === selectedProfileId)?.name || 'All businesses',
    [profiles, selectedProfileId]
  );

  const loadChats = useCallback(async () => {
    if (fixturesEnabled) {
      setSessions(getFixtureChatSessions(opsDomain));
      return;
    }
    const rows = await listLocalChatSessions(opsDomain, selectedProfileId, monthKey);
    setSessions(rows);
  }, [monthKey, opsDomain, selectedProfileId]);

  const loadNotifications = useCallback(async () => {
    setError(null);
    try {
      if (fixturesEnabled) {
        setNotifications(getFixtureNotifications(opsDomain));
        return;
      }
      const rows = await fetchNotifications({
        businessProfileId: selectedProfileId || undefined,
        limit: 30,
      });
      setNotifications(rows);
    } catch (err: any) {
      setError(toFriendlyNotificationError(err));
    }
  }, [opsDomain, selectedProfileId]);

  const loadAll = useCallback(async () => {
    await Promise.all([loadChats(), loadNotifications()]);
  }, [loadChats, loadNotifications]);

  useEffect(() => {
    (async () => {
      setLoading(true);
      await loadAll();
      setLoading(false);
    })();
  }, [loadAll]);

  const onRefresh = useCallback(async () => {
    setRefreshing(true);
    await loadAll();
    setRefreshing(false);
  }, [loadAll]);

  const unreadCount = useMemo(() => notifications.filter((n) => !n.is_read).length, [notifications]);
  const filteredChats = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return sessions;
    return sessions.filter((s) => `${s.title}\n${s.preview}`.toLowerCase().includes(q));
  }, [search, sessions]);
  const listContentStyle = useMemo(
    () => ({
      paddingHorizontal: horizontalPad,
      paddingTop: spacing.xs,
      paddingBottom: spacing.xxl,
      gap: spacing.sm,
    }),
    [horizontalPad]
  );

  return (
    <SafeAreaView style={styles.safe}>
      <View style={[styles.header, compactUi && styles.headerCompact, { paddingHorizontal: horizontalPad }]}>
        <View style={styles.headerLeft}>
          <Text style={styles.title}>Inbox</Text>
          <Text style={styles.subtitle} numberOfLines={1} ellipsizeMode="tail">
            {activeProfileName} · {monthKey}
          </Text>
        </View>
        <TouchableOpacity
          style={[styles.newButton, compactUi && styles.newButtonCompact]}
          onPress={() => navigation.navigate('ChatThreadNew', { opsDomain, source: 'inbox' })}
        >
          <Text style={styles.newButtonPlus}>+</Text>
          <Text style={styles.newButtonText} numberOfLines={1}>
            New chat
          </Text>
        </TouchableOpacity>
      </View>

      <View style={[styles.tabRow, { paddingHorizontal: horizontalPad }]}>
        <MobileSegmentedControl<Tab>
          value={tab}
          onChange={setTab}
          compact={compactUi}
          items={[
            { value: 'chats', label: `Chats (${sessions.length})` },
            { value: 'notifications', label: `Notifications (${unreadCount})` },
          ]}
        />
      </View>

      {tab === 'chats' ? (
        <View style={[styles.searchWrap, { paddingHorizontal: horizontalPad }]}>
          <TextInput
            style={[styles.searchInput, compactUi && styles.searchInputCompact]}
            value={search}
            onChangeText={setSearch}
            placeholder="Search chats"
            placeholderTextColor={colors.mutedForeground}
            autoCapitalize="none"
          />
        </View>
      ) : null}

      {error ? <Text style={[styles.inlineError, { paddingHorizontal: horizontalPad }]}>{error}</Text> : null}

      {loading ? (
        <View style={styles.center}>
          <ActivityIndicator size="large" color={colors.primary} />
        </View>
      ) : tab === 'chats' ? (
        <FlatList
          data={filteredChats}
          keyExtractor={(c) => c.id}
          contentContainerStyle={listContentStyle}
          refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={colors.primary} />}
          renderItem={({ item }) => (
            <View style={styles.card}>
              <TouchableOpacity
                onPress={() =>
                  navigation.navigate('ChatThreadSession', {
                    opsDomain,
                    sessionId: item.id,
                    source: 'inbox',
                  })
                }
              >
                <View style={styles.cardTitleRow}>
                  <Text style={styles.cardTitle} numberOfLines={2}>{item.title}</Text>
                  <TouchableOpacity
                    style={styles.deleteButtonInline}
                    onPress={async () => {
                      await deleteLocalChatSession(item.id);
                      await loadChats();
                    }}
                  >
                    <Text style={styles.deleteButtonText}>⋯</Text>
                  </TouchableOpacity>
                </View>
                <Text style={styles.cardMeta}>{formatRelative(item.updatedAt)} · {item.messageCount} messages</Text>
                <View style={styles.tagRow}>
                  <View style={[styles.tag, styles.tagDomain]}>
                    <Text style={[styles.tagText, styles.tagDomainText]}>{item.opsDomain}</Text>
                  </View>
                  <View style={[styles.tag, styles.tagDate]}>
                    <Text style={[styles.tagText, styles.tagDateText]}>
                      {item.monthKey || new Date(item.updatedAt).toISOString().slice(0, 7)}
                    </Text>
                  </View>
                  {item.messageCount > 0 ? (
                    <View style={[styles.tag, styles.tagCount]}>
                      <Text style={[styles.tagText, styles.tagCountText]}>{item.messageCount} messages</Text>
                    </View>
                  ) : null}
                </View>
              </TouchableOpacity>
            </View>
          )}
          ListEmptyComponent={
            <View style={styles.empty}>
              <Text style={styles.emptyTitle}>No chats yet</Text>
              <Text style={styles.emptyText}>Start a new chat to coordinate work.</Text>
            </View>
          }
        />
      ) : (
        <FlatList
          data={notifications}
          keyExtractor={(n) => n.id}
          contentContainerStyle={listContentStyle}
          refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={colors.primary} />}
          renderItem={({ item }) => (
            <TouchableOpacity
              style={[styles.card, item.is_read && styles.cardRead]}
              onPress={async () => {
                try {
                  if (fixturesEnabled) {
                    const taskId = item.task_id || null;
                    if (taskId) {
                      navigation.navigate('TaskDetail', { taskId, opsDomain });
                    }
                    return;
                  }
                  const res = await openNotification(item.id);
                  const parsed = parseServerDeepLinkPath(res.deep_link_path);
                  if (parsed?.kind === 'task') {
                    navigation.navigate('TaskDetail', {
                      taskId: parsed.taskId,
                      opsDomain: parsed.opsDomain,
                    });
                  } else if (parsed?.kind === 'context') {
                    navigation.navigate('TaskDetail', {
                      taskId: parsed.taskId,
                      opsDomain: parsed.opsDomain,
                      focusAsk: true,
                    });
                  } else if (item.task_id) {
                    navigation.navigate('TaskDetail', { taskId: item.task_id, opsDomain });
                  }
                } catch {
                  // ignore
                } finally {
                  if (!item.is_read) {
                    try {
                      await markNotificationRead(item.id);
                      setNotifications((cur) => cur.map((n) => (n.id === item.id ? { ...n, is_read: true } : n)));
                    } catch {
                      // ignore
                    }
                  }
                }
              }}
            >
              <Text style={styles.cardTitle} numberOfLines={2}>{item.title}</Text>
              <Text style={styles.cardBody} numberOfLines={3}>{item.message || item.type}</Text>
              <Text style={styles.cardMeta}>{new Date(item.created_at).toISOString().slice(0, 10)}</Text>
            </TouchableOpacity>
          )}
          ListEmptyComponent={
            <View style={styles.empty}>
              <Text style={styles.emptyTitle}>No notifications</Text>
              <Text style={styles.emptyText}>When agents need you, they’ll appear here.</Text>
            </View>
          }
        />
      )}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  header: {
    paddingTop: spacing.sm,
    paddingBottom: spacing.md,
    flexDirection: 'row',
    alignItems: 'flex-start',
    justifyContent: 'space-between',
  },
  headerCompact: {
    paddingTop: spacing.xs,
    paddingBottom: spacing.sm,
  },
  headerLeft: { flex: 1 },
  title: { ...typography.h2, color: colors.foreground },
  subtitle: { ...typography.caption, color: colors.mutedForeground, marginTop: spacing.xs },
  tabRow: {
    paddingBottom: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  newButton: {
    flexDirection: 'row',
    borderRadius: radii.pill,
    minHeight: 36,
    backgroundColor: colors.foreground,
    paddingHorizontal: spacing.md,
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.xs,
  },
  newButtonCompact: {
    minHeight: 34,
    paddingHorizontal: spacing.sm,
    gap: 4,
  },
  newButtonPlus: { color: colors.primaryForeground, fontSize: 16, lineHeight: 20, fontWeight: '400' },
  newButtonText: { ...typography.caption, color: colors.primaryForeground, fontWeight: '700' },
  searchWrap: { paddingBottom: spacing.sm },
  searchInput: {
    height: 38,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    color: colors.foreground,
    ...typography.body,
  },
  searchInputCompact: {
    height: 36,
  },
  inlineError: { color: colors.destructive, paddingBottom: spacing.sm },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  card: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    padding: spacing.md,
  },
  cardRead: { opacity: 0.82 },
  cardTitle: { ...typography.bodyStrong, color: colors.foreground, flex: 1, minWidth: 0 },
  cardBody: { ...typography.body, color: colors.mutedForeground, marginTop: spacing.sm },
  cardMeta: { ...typography.caption, color: colors.mutedForeground, marginTop: spacing.sm },
  cardTitleRow: { flexDirection: 'row', alignItems: 'flex-start', justifyContent: 'space-between', gap: spacing.sm },
  deleteButtonInline: {
    width: 28,
    height: 28,
    alignItems: 'center',
    justifyContent: 'center',
    borderRadius: radii.xs,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    flexShrink: 0,
  },
  deleteButtonText: { ...typography.caption, color: colors.mutedForeground, fontSize: 16 },
  tagRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.xs,
    marginTop: spacing.sm,
  },
  tag: {
    borderRadius: radii.pill,
    paddingHorizontal: spacing.sm,
    paddingVertical: 3,
    borderWidth: 1,
  },
  tagText: { ...typography.caption, fontWeight: '600' },
  tagDomain: { backgroundColor: colors.successSoft, borderColor: colors.successBorder },
  tagDomainText: { color: colors.success },
  tagDate: { backgroundColor: colors.secondary, borderColor: colors.border },
  tagDateText: { color: colors.mutedForeground },
  tagCount: { backgroundColor: 'rgba(245,158,11,0.1)', borderColor: 'rgba(245,158,11,0.3)' },
  tagCountText: { color: '#b45309' },
  empty: { padding: spacing.lg, borderRadius: radii.lg, borderWidth: 1, borderColor: colors.border },
  emptyTitle: { ...typography.bodyStrong, color: colors.foreground },
  emptyText: { ...typography.body, color: colors.mutedForeground, marginTop: spacing.xs },
});
