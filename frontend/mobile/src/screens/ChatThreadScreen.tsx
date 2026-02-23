import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Modal,
  Platform,
  Pressable,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import { useNavigation, useRoute } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import Markdown from 'react-native-markdown-display';
import { WebView } from 'react-native-webview';

import { simpleChatStream, type SimpleChatMessage } from '../lib/api';
import { colors, radii, spacing, typography } from '../lib/theme';
import {
  createEmptyChatSession,
  getLocalChatSession,
  summarizeChatSession,
  type ChatMessage,
  type LocalChatSession,
  upsertLocalChatSession,
} from '../lib/chat-history';
import { normalizeOpsDomain, toDomainTag } from '../navigation/domain-routing';
import type { RootStackParamList } from '../navigation/types';
import { fixturesEnabled, getFixtureChatSessions } from '../lib/parity-fixtures';
import { MobileBottomTabs, type BottomTabKey } from '../components/mobile/MobileBottomTabs';
import { Icon, type IconName } from '../components/mobile/Icon';
import { parseArtifactsFromText, type ParsedArtifact } from '../lib/artifacts';
import { useMonthScope, monthScopeKey } from '../state/month-scope';
import { useProfiles } from '../state/profile';

type Nav = NativeStackNavigationProp<RootStackParamList>;

type UiMessage = {
  id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  createdAt: string;
  artifacts?: ParsedArtifact[];
};

type ToolItem = {
  id: string;
  name: string;
  handle: string;
  desc: string;
  icon: IconName;
};

function makeId(prefix: string) {
  return `${prefix}-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function toUi(messages: ChatMessage[]): UiMessage[] {
  return messages.map((m) => {
    const parsed =
      m.role === 'assistant' && !Array.isArray(m.artifacts) ? parseArtifactsFromText(String(m.content || '')) : null;
    return {
      id: m.id,
      role: m.role,
      content: parsed ? parsed.visibleText || String(m.content || '') : m.content,
      createdAt: m.createdAt || new Date().toISOString(),
      artifacts: Array.isArray(m.artifacts) ? m.artifacts : parsed?.artifacts?.length ? parsed.artifacts : undefined,
    };
  });
}

function toHistoryMessage(msg: UiMessage): ChatMessage {
  return {
    id: msg.id,
    role: msg.role,
    content: msg.content,
    createdAt: msg.createdAt || new Date().toISOString(),
    artifacts: Array.isArray(msg.artifacts) ? msg.artifacts : undefined,
  };
}

function formatClock(value: string) {
  const dt = new Date(value);
  if (!Number.isFinite(+dt)) return '09:51';
  return dt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
}

export function ChatThreadScreen() {
  const navigation = useNavigation<Nav>();
  const route = useRoute<any>();
  const scrollRef = useRef<ScrollView | null>(null);
  const { monthScope } = useMonthScope();
  const { profiles, selectedProfileId } = useProfiles();

  const mode: 'new' | 'session' = route.name === 'ChatThreadSession' ? 'session' : 'new';
  const routeDomain = normalizeOpsDomain(route.params?.opsDomain || 'finance');
  const sessionId = mode === 'session' ? String(route.params?.sessionId || '') : makeId('session');
  const initialPrompt = String(route.params?.prompt || '');

  const [loading, setLoading] = useState(mode === 'session');
  const [messages, setMessages] = useState<UiMessage[]>([]);
  const [sending, setSending] = useState(false);
  const [input, setInput] = useState(initialPrompt);
  const [error, setError] = useState<string | null>(null);

  const [toolsOpen, setToolsOpen] = useState(false);
  const [toolQuery, setToolQuery] = useState('');
  const [artifactsOpen, setArtifactsOpen] = useState(false);
  const [openArtifact, setOpenArtifact] = useState<ParsedArtifact | null>(null);

  const sessionTitle = useMemo(() => {
    const title = String(route.params?.title || '').trim();
    if (title) return title;
    return mode === 'session' ? 'AI Chat' : 'AI Chat';
  }, [mode, route.params?.title]);
  const monthKey = useMemo(() => monthScopeKey(monthScope), [monthScope]);
  const activeProfileName = useMemo(
    () => profiles.find((profile) => profile.id === selectedProfileId)?.name || 'All businesses',
    [profiles, selectedProfileId]
  );

  useEffect(() => {
    let mounted = true;
    (async () => {
      if (mode !== 'session') {
        setMessages([
          {
            id: makeId('system'),
            role: 'system',
            content: 'Workspace chat is scoped to the current mobile ops workspace.',
            createdAt: new Date().toISOString(),
          },
        ]);
        setLoading(false);
        return;
      }

      try {
        if (fixturesEnabled) {
          const fixture = getFixtureChatSessions(routeDomain).find((s) => s.id === sessionId) || null;
          if (!mounted) return;
          if (fixture) {
            setMessages(toUi(fixture.messages));
          }
          return;
        }

        const existing = await getLocalChatSession(sessionId);
        if (!mounted) return;
        if (!existing) {
          setMessages([
            {
              id: makeId('system'),
              role: 'system',
              content: 'Session not found. Starting a new chat.',
              createdAt: new Date().toISOString(),
            },
          ]);
          return;
        }
        setMessages(toUi(existing.messages));
      } finally {
        if (mounted) setLoading(false);
      }
    })();

    return () => {
      mounted = false;
    };
  }, [mode, routeDomain, sessionId]);

  const persistMessages = useCallback(
    async (next: UiMessage[]) => {
      if (fixturesEnabled) return;
      const existing = await getLocalChatSession(sessionId);
      const base: LocalChatSession =
        existing ||
        createEmptyChatSession({
          id: sessionId,
          opsDomain: routeDomain,
          title: sessionTitle,
          businessProfileId: selectedProfileId,
          businessProfileName: activeProfileName,
          monthKey,
        });
      base.title = base.title || sessionTitle;
      base.businessProfileId = selectedProfileId || null;
      base.businessProfileName = activeProfileName || null;
      base.monthKey = monthKey;
      base.messages = next.map(toHistoryMessage);
      await upsertLocalChatSession(summarizeChatSession(base));
    },
    [activeProfileName, monthKey, routeDomain, selectedProfileId, sessionId, sessionTitle]
  );

  const send = useCallback(async () => {
    const text = input.trim();
    if (!text || sending) return;
    if (routeDomain === 'engineering' && !selectedProfileId) {
      setError('Select a business profile before starting engineering chat.');
      return;
    }

    setSending(true);
    setError(null);
    setInput('');

    const now = new Date().toISOString();
    const userMsg: UiMessage = { id: makeId('user'), role: 'user', content: text, createdAt: now };
    const assistantId = makeId('assistant');
    const assistantShell: UiMessage = { id: assistantId, role: 'assistant', content: '', createdAt: now };

    setMessages((cur) => {
      const next = [...cur, userMsg, assistantShell];
      void persistMessages(next);
      return next;
    });

    try {
      if (fixturesEnabled) {
        const canned = `Fixture reply (${routeDomain}): captured "${text.slice(0, 120)}".`;
        await new Promise((r) => setTimeout(r, 120));
        setMessages((cur) => {
          const next = cur.map((m) => (m.id === assistantId ? { ...m, content: canned } : m));
          void persistMessages(next);
          return next;
        });
        requestAnimationFrame(() => scrollRef.current?.scrollToEnd({ animated: true }));
        return;
      }

      const payloadMessages: SimpleChatMessage[] = [...messages, userMsg].map((m) => ({
        role: m.role,
        content: m.content,
      }));

      let streamed = '';
      await simpleChatStream({
        request: {
          mode: 'chat',
          messages: payloadMessages,
          context: {
            domain: toDomainTag(routeDomain),
            platform: 'mobile',
            modeContext: 'chat_thread',
            sessionId,
            business_profile_id: selectedProfileId || undefined,
            businessProfileId: selectedProfileId || undefined,
            business_profile_name: activeProfileName,
            month_key: monthKey,
            monthKey,
          },
        },
        onChunk: (chunk) => {
          streamed += chunk;
          const parsed = parseArtifactsFromText(streamed);
          setMessages((cur) => {
            const next = cur.map((m) =>
              m.id === assistantId
                ? {
                    ...m,
                    content: parsed.visibleText || streamed,
                    artifacts: parsed.artifacts.length > 0 ? parsed.artifacts : undefined,
                  }
                : m
            );
            void persistMessages(next);
            return next;
          });
        },
        onDone: () => {
          const parsed = parseArtifactsFromText(streamed);
          setMessages((cur) => {
            const next = cur.map((m) =>
              m.id === assistantId
                ? {
                    ...m,
                    content: parsed.visibleText || streamed,
                    artifacts: parsed.artifacts.length > 0 ? parsed.artifacts : undefined,
                  }
                : m
            );
            void persistMessages(next);
            return next;
          });
        },
        onError: (e) => {
          throw new Error(e);
        },
      });

      requestAnimationFrame(() => scrollRef.current?.scrollToEnd({ animated: true }));
    } catch (err: any) {
      setError(err?.message || 'Failed to send');
      setMessages((cur) => {
        const next = cur.filter((m) => m.id !== assistantId);
        void persistMessages(next);
        return next;
      });
      setInput(text);
    } finally {
      setSending(false);
    }
  }, [activeProfileName, input, messages, monthKey, persistMessages, routeDomain, selectedProfileId, sending, sessionId]);

  const toolItems = useMemo(() => {
    const items: ToolItem[] = [
      {
        id: 'developer',
        name: 'Developer Worker',
        handle: '@developer',
        desc: 'Attach terminal/files runtime',
        icon: 'chevron-right',
      },
      {
        id: 'notion',
        name: 'Notion',
        handle: '@notion',
        desc: 'Docs and databases',
        icon: 'link',
      },
    ];
    const query = toolQuery.trim().toLowerCase();
    if (!query) return items;
    return items.filter((item) => `${item.name} ${item.handle} ${item.desc}`.toLowerCase().includes(query));
  }, [toolQuery]);

  const navigateTab = useCallback(
    (tab: BottomTabKey) => {
      const screen = tab === 'home' ? 'Home' : tab === 'inbox' ? 'Inbox' : tab === 'live' ? 'Live' : 'More';
      if (screen === 'More') {
        navigation.navigate('Main', {
          screen: 'More',
          params: { screen: 'MoreHome', params: { opsDomain: routeDomain } },
        });
        return;
      }
      navigation.navigate('Main', { screen, params: { opsDomain: routeDomain } });
    },
    [navigation, routeDomain]
  );

  const allArtifacts = useMemo(() => {
    const rows: Array<ParsedArtifact & { key: string }> = [];
    for (const msg of messages) {
      if (!Array.isArray(msg.artifacts) || msg.artifacts.length === 0) continue;
      for (let i = 0; i < msg.artifacts.length; i += 1) {
        const artifact = msg.artifacts[i];
        rows.push({
          ...artifact,
          key: `${msg.id}-${artifact.identifier}-${i}`,
        });
      }
    }
    return rows;
  }, [messages]);

  return (
    <SafeAreaView style={styles.safe}>
      <KeyboardAvoidingView style={styles.root} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <View style={styles.header}>
          <TouchableOpacity style={styles.backButton} onPress={() => navigation.goBack()}>
            <Icon name="arrow-left" size={16} color={colors.foreground} />
            <Text style={styles.backText}>Back</Text>
          </TouchableOpacity>

          <View style={styles.headerCenter}>
            <Text style={styles.headerTitle}>{sessionTitle}</Text>
            <Text style={styles.headerSub}>{activeProfileName} · {monthKey}</Text>
          </View>

          <View style={styles.headerSpacer} />
        </View>

        <View style={styles.workspaceHeader}>
          <View style={styles.workspaceBrandWrap}>
            <View style={styles.workspaceLogo}>
              <Icon name="zap" size={16} color="#c79e7a" />
            </View>
            <View>
              <Text style={styles.workspaceTitle}>Workspace chat</Text>
              <Text style={styles.workspaceSub}>{activeProfileName} · {monthKey}</Text>
              <View style={styles.workspaceTags}>
                <View style={styles.workspaceTag}>
                  <Text style={styles.workspaceTagText}>notion</Text>
                </View>
                <View style={styles.workspaceTag}>
                  <Text style={styles.workspaceTagText}>developer_worker</Text>
                </View>
              </View>
            </View>
          </View>

          <View style={styles.workspaceActions}>
            <TouchableOpacity
              style={[styles.artifactsButton, allArtifacts.length === 0 && styles.artifactsButtonDisabled]}
              disabled={allArtifacts.length === 0}
              onPress={() => setArtifactsOpen(true)}
            >
              <Text style={[styles.artifactsText, allArtifacts.length === 0 && styles.artifactsTextDisabled]}>
                Artifacts ({allArtifacts.length})
              </Text>
            </TouchableOpacity>
            <TouchableOpacity style={styles.dismissButton} onPress={() => setArtifactsOpen(false)}>
              <Icon name="x" size={16} color={colors.foreground} />
            </TouchableOpacity>
          </View>
        </View>

        {loading ? (
          <View style={styles.center}>
            <ActivityIndicator size="large" color={colors.primary} />
          </View>
        ) : (
          <ScrollView
            ref={(node) => {
              scrollRef.current = node;
            }}
            contentContainerStyle={styles.thread}
            onContentSizeChange={() => scrollRef.current?.scrollToEnd({ animated: true })}
          >
            {messages.map((msg) => {
              const who = msg.role === 'assistant' ? 'Stimulir' : msg.role === 'user' ? 'You' : 'System';
              const isAssistant = msg.role === 'assistant';
              return (
                <View key={msg.id} style={[styles.msgBlock, isAssistant && styles.msgBlockAlt]}>
                  <View style={[styles.msgAvatar, isAssistant && styles.msgAvatarAssistant]}>
                    {isAssistant ? (
                      <Icon name="zap" size={14} color="#c79e7a" />
                    ) : (
                      <Text style={styles.msgAvatarText}>TO</Text>
                    )}
                  </View>

                  <View style={styles.msgBody}>
                    <View style={styles.msgHead}>
                      <Text style={styles.msgWho}>{who}</Text>
                      <Text style={styles.msgWhen}>{formatClock(msg.createdAt)}</Text>
                    </View>
                    <Text style={styles.msgText}>{msg.content || (msg.role === 'assistant' ? '...' : '')}</Text>

                    {Array.isArray(msg.artifacts) && msg.artifacts.length > 0 ? (
                      <View style={styles.inlineArtifacts}>
                        {msg.artifacts.map((artifact, idx) => (
                          <TouchableOpacity
                            key={`${msg.id}-${artifact.identifier}-${idx}`}
                            style={styles.inlineArtifactCard}
                            onPress={() => setOpenArtifact(artifact)}
                          >
                            <View style={styles.inlineArtifactIcon}>
                              <Icon name="file-text" size={14} color={colors.primary} />
                            </View>
                            <View style={styles.inlineArtifactBody}>
                              <Text style={styles.inlineArtifactTitle} numberOfLines={1}>
                                {artifact.title}
                              </Text>
                              <Text style={styles.inlineArtifactMeta} numberOfLines={1}>
                                {artifact.type}
                              </Text>
                            </View>
                          </TouchableOpacity>
                        ))}
                      </View>
                    ) : null}
                  </View>
                </View>
              );
            })}
            {error ? <Text style={styles.inlineError}>{error}</Text> : null}
          </ScrollView>
        )}

        <View style={styles.composerWrap}>
          <View style={styles.composerCard}>
            <TouchableOpacity style={styles.plusButton} onPress={() => setToolsOpen(true)}>
              <Icon name="plus" size={16} color={colors.foreground} />
            </TouchableOpacity>

            <TextInput
              value={input}
              onChangeText={setInput}
              style={styles.input}
              multiline
              placeholder="Message Stimulir..."
              placeholderTextColor="rgba(2,8,23,0.5)"
            />

            <TouchableOpacity style={[styles.sendButton, sending && styles.sendButtonDisabled]} onPress={send} disabled={sending}>
              <Icon name="send" size={16} color={colors.foreground} />
            </TouchableOpacity>
          </View>
          <Text style={styles.disclaimer}>Stimulir may make mistakes. Verify important information.</Text>
        </View>

        <View style={styles.bottomTabsWrap}>
          <MobileBottomTabs active="inbox" onNavigate={navigateTab} />
        </View>

        <Modal visible={toolsOpen} transparent animationType="fade" onRequestClose={() => setToolsOpen(false)}>
          <Pressable style={styles.toolsBackdrop} onPress={() => setToolsOpen(false)}>
            <Pressable style={styles.toolsSheet} onPress={() => undefined}>
              <View style={styles.toolsHeader}>
                <View>
                  <Text style={styles.toolsTitle}>Tools</Text>
                  <Text style={styles.toolsSub}>Type to filter, tap to insert. Attach bank statements with photos/files.</Text>
                </View>
                <TouchableOpacity style={styles.toolsClose} onPress={() => setToolsOpen(false)}>
                  <Icon name="x" size={16} color={colors.foreground} />
                </TouchableOpacity>
              </View>

              <TextInput
                style={styles.toolsSearch}
                value={toolQuery}
                onChangeText={setToolQuery}
                placeholder="Search tools (e.g. developer, radar, experiment, lead, github, linear, notion)"
                placeholderTextColor="rgba(2,8,23,0.5)"
              />

              <View style={styles.attachmentRow}>
                <AttachmentButton label="Camera" disabled />
                <AttachmentButton label="Photos" />
                <AttachmentButton label="Files" />
              </View>

              <ScrollView contentContainerStyle={styles.toolsList}>
                {toolItems.map((tool) => (
                  <TouchableOpacity key={tool.id} style={styles.toolRow}>
                    <View style={styles.toolIconWrap}>
                      <Icon name={tool.icon} size={16} color={tool.id === 'developer' ? '#c79e7a' : '#9a7a58'} />
                    </View>
                    <View style={styles.toolBody}>
                      <View style={styles.toolTopRow}>
                        <Text style={styles.toolName}>{tool.name}</Text>
                        <Text style={styles.toolHandle}>{tool.handle}</Text>
                      </View>
                      <Text style={styles.toolDesc}>{tool.desc}</Text>
                    </View>
                  </TouchableOpacity>
                ))}
              </ScrollView>
            </Pressable>
          </Pressable>
        </Modal>

        <Modal visible={artifactsOpen} transparent animationType="slide" onRequestClose={() => setArtifactsOpen(false)}>
          <Pressable style={styles.toolsBackdrop} onPress={() => setArtifactsOpen(false)}>
            <Pressable style={styles.artifactsSheet} onPress={() => undefined}>
              <View style={styles.artifactsSheetHeader}>
                <View>
                  <Text style={styles.artifactsSheetTitle}>Artifacts ({allArtifacts.length})</Text>
                  <Text style={styles.artifactsSheetSub}>Generated in this chat thread</Text>
                </View>
                <TouchableOpacity style={styles.toolsClose} onPress={() => setArtifactsOpen(false)}>
                  <Icon name="x" size={16} color={colors.foreground} />
                </TouchableOpacity>
              </View>

              {allArtifacts.length === 0 ? (
                <View style={styles.artifactsEmptyWrap}>
                  <Text style={styles.artifactsEmptyText}>No artifacts yet.</Text>
                </View>
              ) : (
                <ScrollView contentContainerStyle={styles.artifactsList}>
                  {allArtifacts.map((artifact) => (
                    <TouchableOpacity
                      key={artifact.key}
                      style={styles.artifactListItem}
                      onPress={() => {
                        setArtifactsOpen(false);
                        setOpenArtifact(artifact);
                      }}
                    >
                      <View style={styles.artifactListIcon}>
                        <Icon name="file-text" size={14} color={colors.primary} />
                      </View>
                      <View style={styles.artifactListBody}>
                        <Text style={styles.artifactListTitle} numberOfLines={1}>
                          {artifact.title}
                        </Text>
                        <Text style={styles.artifactListMeta} numberOfLines={1}>
                          {artifact.type}
                        </Text>
                      </View>
                    </TouchableOpacity>
                  ))}
                </ScrollView>
              )}
            </Pressable>
          </Pressable>
        </Modal>

        <Modal visible={Boolean(openArtifact)} animationType="slide" onRequestClose={() => setOpenArtifact(null)}>
          <SafeAreaView style={styles.artifactModalSafe}>
            <View style={styles.artifactModalHeader}>
              <View style={styles.artifactModalHeaderText}>
                <Text style={styles.artifactModalTitle} numberOfLines={1}>
                  {openArtifact?.title || 'Artifact'}
                </Text>
                <Text style={styles.artifactModalMeta} numberOfLines={1}>
                  {openArtifact?.type || ''}
                </Text>
              </View>
              <TouchableOpacity style={styles.artifactModalClose} onPress={() => setOpenArtifact(null)}>
                <Text style={styles.artifactModalCloseText}>Close</Text>
              </TouchableOpacity>
            </View>

            {openArtifact?.type === 'text/markdown' ? (
              <ScrollView contentContainerStyle={styles.artifactModalBody}>
                <Markdown style={artifactMarkdownStyles}>{openArtifact?.content || ''}</Markdown>
              </ScrollView>
            ) : openArtifact?.type === 'text/html' ? (
              <WebView
                style={styles.artifactModalWebView}
                originWhitelist={['*']}
                source={{ html: openArtifact?.content || '' }}
              />
            ) : (
              <ScrollView contentContainerStyle={styles.artifactModalBody}>
                <Text style={styles.artifactModalContent}>{openArtifact?.content || ''}</Text>
              </ScrollView>
            )}
          </SafeAreaView>
        </Modal>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

function AttachmentButton({ label, disabled }: { label: string; disabled?: boolean }) {
  return (
    <TouchableOpacity style={[styles.attachmentButton, disabled && styles.attachmentButtonDisabled]} disabled={disabled}>
      <Text style={[styles.attachmentText, disabled && styles.attachmentTextDisabled]}>{label}</Text>
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  root: { flex: 1, backgroundColor: colors.background },
  header: {
    height: 63,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  backButton: {
    minWidth: 82,
    height: 38,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
    flexDirection: 'row',
    gap: spacing.xs,
  },
  backText: { ...typography.bodyStrong, color: colors.foreground },
  headerCenter: { flex: 1, alignItems: 'center' },
  headerTitle: { ...typography.bodyStrong, color: colors.foreground, fontWeight: '700' },
  headerSub: { ...typography.caption, color: colors.mutedForeground, marginTop: 1 },
  headerSpacer: { width: 82 },
  workspaceHeader: {
    minHeight: 86.5,
    borderBottomWidth: 1,
    borderBottomColor: colors.borderSoft,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  workspaceBrandWrap: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    flex: 1,
  },
  workspaceLogo: {
    width: 36,
    height: 36,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.borderSoft,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
  },
  workspaceTitle: { ...typography.bodyStrong, color: colors.foreground, letterSpacing: -0.2 },
  workspaceSub: { fontSize: 11, lineHeight: 16.5, color: 'rgba(117,117,117,0.6)', fontWeight: '500' },
  workspaceTags: { flexDirection: 'row', gap: spacing.xs, marginTop: 4 },
  workspaceTag: {
    minHeight: 21,
    borderRadius: 8,
    borderWidth: 1,
    borderColor: colors.borderSoft,
    backgroundColor: colors.secondary,
    paddingHorizontal: 9,
    justifyContent: 'center',
  },
  workspaceTagText: { fontSize: 10, lineHeight: 15, fontWeight: '600', color: colors.primary },
  workspaceActions: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  artifactsButton: {
    minHeight: 30,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.borderSoft,
    backgroundColor: colors.card,
    paddingHorizontal: 13,
    alignItems: 'center',
    justifyContent: 'center',
  },
  artifactsButtonDisabled: {
    opacity: 0.55,
  },
  artifactsText: { ...typography.caption, color: colors.foreground, fontWeight: '500' },
  artifactsTextDisabled: { color: colors.mutedForeground },
  dismissButton: {
    width: 32,
    height: 32,
    borderRadius: radii.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  thread: {
    paddingBottom: 214,
  },
  msgBlock: {
    minHeight: 101.5,
    paddingHorizontal: 24,
    paddingTop: 24,
    paddingBottom: 24,
    flexDirection: 'row',
    gap: spacing.sm,
    backgroundColor: colors.card,
  },
  msgBlockAlt: {
    backgroundColor: colors.cardMuted,
    minHeight: 160,
  },
  msgAvatar: {
    width: 28,
    height: 28,
    borderRadius: 8,
    backgroundColor: colors.secondary,
    alignItems: 'center',
    justifyContent: 'center',
  },
  msgAvatarAssistant: {
    backgroundColor: colors.card,
    borderWidth: 1,
    borderColor: colors.borderSoft,
  },
  msgAvatarText: {
    fontSize: 11,
    lineHeight: 16.5,
    fontWeight: '600',
    color: colors.primary,
  },
  msgBody: { flex: 1 },
  msgHead: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  msgWho: { fontSize: 13, lineHeight: 19.5, color: colors.foreground, fontWeight: '600', letterSpacing: -0.3 },
  msgWhen: { fontSize: 11, lineHeight: 16.5, color: 'rgba(117,117,117,0.6)', fontWeight: '500' },
  msgText: {
    marginTop: spacing.xs,
    fontSize: 16,
    lineHeight: 26,
    letterSpacing: -0.08,
    color: colors.foreground,
  },
  inlineArtifacts: {
    marginTop: spacing.sm,
    gap: spacing.xs,
  },
  inlineArtifactCard: {
    minHeight: 66,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.borderSoft,
    backgroundColor: colors.card,
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: spacing.sm,
    gap: spacing.sm,
  },
  inlineArtifactIcon: {
    width: 28,
    height: 28,
    borderRadius: radii.sm,
    backgroundColor: colors.secondary,
    alignItems: 'center',
    justifyContent: 'center',
  },
  inlineArtifactBody: { flex: 1, minWidth: 0 },
  inlineArtifactTitle: { ...typography.bodyStrong, color: colors.foreground, fontSize: 15, lineHeight: 20 },
  inlineArtifactMeta: { ...typography.caption, color: colors.mutedForeground, marginTop: 2 },
  inlineError: {
    color: colors.destructive,
    marginTop: spacing.sm,
    marginHorizontal: spacing.md,
  },
  composerWrap: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 64,
    borderTopWidth: 1,
    borderTopColor: colors.borderSoft,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    paddingTop: 17,
    paddingBottom: spacing.sm,
  },
  composerCard: {
    minHeight: 66,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.borderSoft,
    backgroundColor: colors.card,
    shadowColor: '#000',
    shadowOpacity: 0.08,
    shadowRadius: 14,
    shadowOffset: { width: 0, height: 6 },
    elevation: 3,
    flexDirection: 'row',
    alignItems: 'flex-end',
    gap: spacing.sm,
    paddingHorizontal: 17,
    paddingTop: 13,
    paddingBottom: 13,
  },
  plusButton: {
    width: 40,
    height: 40,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.borderSoft,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
  },
  input: {
    flex: 1,
    maxHeight: 90,
    color: colors.foreground,
    fontSize: 16,
    lineHeight: 24,
    paddingTop: 4,
  },
  sendButton: {
    width: 40,
    height: 40,
    borderRadius: radii.sm,
    backgroundColor: colors.secondary,
    alignItems: 'center',
    justifyContent: 'center',
  },
  sendButtonDisabled: {
    opacity: 0.55,
  },
  disclaimer: {
    marginTop: spacing.xs,
    textAlign: 'center',
    fontSize: 11,
    lineHeight: 16.5,
    color: 'rgba(117,117,117,0.6)',
  },
  bottomTabsWrap: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
  },
  toolsBackdrop: {
    flex: 1,
    backgroundColor: colors.overlaySoft,
    justifyContent: 'flex-end',
  },
  toolsSheet: {
    height: 460,
    borderTopLeftRadius: radii.xl,
    borderTopRightRadius: radii.xl,
    borderWidth: 1,
    borderColor: colors.borderSoft,
    backgroundColor: colors.card,
    overflow: 'hidden',
  },
  artifactsSheet: {
    height: 420,
    borderTopLeftRadius: radii.xl,
    borderTopRightRadius: radii.xl,
    borderWidth: 1,
    borderColor: colors.borderSoft,
    backgroundColor: colors.card,
    overflow: 'hidden',
  },
  artifactsSheetHeader: {
    minHeight: 78,
    borderBottomWidth: 1,
    borderBottomColor: colors.borderSoft,
    paddingHorizontal: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  artifactsSheetTitle: { ...typography.bodyStrong, color: colors.foreground, fontWeight: '700' },
  artifactsSheetSub: { ...typography.caption, color: colors.mutedForeground, marginTop: 2 },
  artifactsEmptyWrap: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
  artifactsEmptyText: { ...typography.body, color: colors.mutedForeground },
  artifactsList: {
    paddingVertical: spacing.sm,
    gap: spacing.xs,
  },
  artifactListItem: {
    minHeight: 66,
    marginHorizontal: spacing.md,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.borderSoft,
    backgroundColor: colors.card,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    paddingHorizontal: spacing.sm,
  },
  artifactListIcon: {
    width: 28,
    height: 28,
    borderRadius: radii.sm,
    backgroundColor: colors.secondary,
    alignItems: 'center',
    justifyContent: 'center',
  },
  artifactListBody: { flex: 1, minWidth: 0 },
  artifactListTitle: { ...typography.bodyStrong, color: colors.foreground, fontSize: 15, lineHeight: 20 },
  artifactListMeta: { ...typography.caption, color: colors.mutedForeground, marginTop: 2 },
  toolsHeader: {
    minHeight: 127,
    borderBottomWidth: 1,
    borderBottomColor: colors.borderSoft,
    paddingHorizontal: spacing.md,
    paddingTop: 12,
    paddingBottom: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  toolsTitle: { ...typography.bodyStrong, color: colors.foreground, fontWeight: '700' },
  toolsSub: {
    marginTop: 4,
    fontSize: 12,
    lineHeight: 16,
    color: 'rgba(117,117,117,0.7)',
    maxWidth: 306,
  },
  toolsClose: {
    width: 35,
    height: 36,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.borderSoft,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colors.card,
  },
  toolsSearch: {
    marginHorizontal: spacing.md,
    marginTop: spacing.sm,
    height: 42,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.borderSoft,
    backgroundColor: colors.background,
    paddingHorizontal: 12,
    color: colors.foreground,
    fontSize: 16,
    lineHeight: 20,
  },
  attachmentRow: {
    marginTop: spacing.sm,
    borderTopWidth: 1,
    borderTopColor: colors.borderSoft,
    borderBottomWidth: 1,
    borderBottomColor: colors.borderSoft,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    flexDirection: 'row',
    gap: spacing.sm,
  },
  attachmentButton: {
    flex: 1,
    minHeight: 36,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.borderSoft,
    backgroundColor: colors.secondary,
    alignItems: 'center',
    justifyContent: 'center',
  },
  attachmentButtonDisabled: {
    opacity: 0.65,
  },
  attachmentText: { ...typography.caption, color: colors.foreground, fontWeight: '600' },
  attachmentTextDisabled: { color: 'rgba(117,117,117,0.7)' },
  toolsList: {
    paddingTop: spacing.xs,
  },
  toolRow: {
    minHeight: 62,
    paddingHorizontal: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  toolIconWrap: {
    width: 32,
    height: 32,
    borderRadius: radii.sm,
    backgroundColor: colors.secondary,
    alignItems: 'center',
    justifyContent: 'center',
  },
  toolBody: { flex: 1 },
  toolTopRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  toolName: { ...typography.bodyStrong, color: colors.foreground },
  toolHandle: {
    fontSize: 11,
    lineHeight: 16.5,
    color: '#757575',
    fontFamily: 'Courier',
  },
  toolDesc: {
    ...typography.caption,
    color: 'rgba(117,117,117,0.75)',
    marginTop: 2,
  },
  artifactModalSafe: {
    flex: 1,
    backgroundColor: colors.background,
  },
  artifactModalHeader: {
    minHeight: 62,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    backgroundColor: colors.card,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
    paddingHorizontal: spacing.md,
  },
  artifactModalHeaderText: { flex: 1, minWidth: 0 },
  artifactModalTitle: { ...typography.bodyStrong, color: colors.foreground, fontWeight: '700' },
  artifactModalMeta: { ...typography.caption, color: colors.mutedForeground, marginTop: 2 },
  artifactModalClose: {
    minWidth: 68,
    height: 36,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: spacing.sm,
  },
  artifactModalCloseText: { ...typography.caption, color: colors.foreground, fontWeight: '700' },
  artifactModalBody: {
    padding: spacing.md,
  },
  artifactModalContent: { ...typography.body, color: colors.foreground, lineHeight: 22 },
  artifactModalWebView: {
    flex: 1,
    backgroundColor: colors.background,
  },
});

const artifactMarkdownStyles = {
  body: { color: colors.foreground, lineHeight: 22 },
  heading1: { color: colors.foreground },
  heading2: { color: colors.foreground },
  heading3: { color: colors.foreground },
  strong: { color: colors.foreground },
  code_inline: {
    backgroundColor: colors.secondary,
    color: colors.foreground,
    borderRadius: 8,
    paddingHorizontal: 6,
    paddingVertical: 2,
  },
  fence: {
    backgroundColor: colors.secondary,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: 12,
    padding: 10,
    color: colors.foreground,
  },
};
