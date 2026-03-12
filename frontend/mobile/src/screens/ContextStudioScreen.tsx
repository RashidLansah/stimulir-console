import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Modal,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import { useRoute } from '@react-navigation/native';
import type { RouteProp } from '@react-navigation/native';
import AsyncStorage from '@react-native-async-storage/async-storage';
import Markdown from 'react-native-markdown-display';
import { WebView } from 'react-native-webview';

import type { RootStackParamList } from '../navigation/types';
import type { Task } from '../types/api';
import {
  fetchTaskById,
  fetchTaskContinuation,
  fetchTasks,
  fetchTasksForProfile,
  simpleChatStream,
  type SimpleChatMessage,
} from '../lib/api';
import { parseArtifactsFromText, type ParsedArtifact } from '../lib/artifacts';
import { useProfiles } from '../state/profile';
import { monthScopeKey, useMonthScope } from '../state/month-scope';
import type { PinnedItem } from '../types/pinned';
import { toDomainTag } from '../navigation/domain-routing';
import { fixturesEnabled, getFixtureTaskById } from '../lib/parity-fixtures';
import { useBusinessAiAccess } from '../hooks/useBusinessAiAccess';
import { FinanceArtifactPanel, isFinanceArtifact } from '../components/mobile/FinanceArtifactPanel';
import { GridArtifactPanel, isGridArtifact } from '../components/mobile/GridArtifactPanel';

type R = RouteProp<RootStackParamList, 'ContextStudio'>;

type UiMessage = {
  id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  artifacts?: ParsedArtifact[];
};

const LEGACY_CONTEXT_STUDIO_SYSTEM_PROMPT =
  'Pinned context: this chat is scoped to the selected task. Ask for missing details and propose next actions.';

function makeId(prefix: string) {
  return `${prefix}-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function sanitizeContextStudioMessages(messages: UiMessage[]): UiMessage[] {
  return messages.filter(
    (message) =>
      !(
        message.role === 'system' &&
        String(message.content || '').trim() === LEGACY_CONTEXT_STUDIO_SYSTEM_PROMPT
      )
  );
}

export function ContextStudioScreen() {
  const route = useRoute<R>();
  const { taskId, opsDomain } = route.params;
  const { selectedProfileId } = useProfiles();
  const { getWorkspace } = useBusinessAiAccess(selectedProfileId);
  const { monthScope } = useMonthScope();
  const monthKey = useMemo(() => monthScopeKey(monthScope), [monthScope]);

  const [loadingTask, setLoadingTask] = useState(true);
  const [task, setTask] = useState<Task | null>(null);
  const [taskError, setTaskError] = useState<string | null>(null);

  const [messages, setMessages] = useState<UiMessage[]>([]);

  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [domain, setDomain] = useState<'finance_ops' | 'engineering_ops' | 'growth_ops'>(() =>
    toDomainTag(opsDomain || 'finance')
  );

  const [pinnedItems, setPinnedItems] = useState<PinnedItem[]>([]);
  const [openPinned, setOpenPinned] = useState<PinnedItem | null>(null);
  const [noteOpen, setNoteOpen] = useState(false);
  const [noteText, setNoteText] = useState('');

  const [openArtifact, setOpenArtifact] = useState<ParsedArtifact | null>(null);
  const scrollRef = useRef<ScrollView | null>(null);

  const storageKey = useMemo(() => {
    const profile = selectedProfileId || 'all';
    return `stimulir:context_studio_v1:${profile}:${taskId}:${domain}:${monthKey}`;
  }, [domain, monthKey, selectedProfileId, taskId]);

  const pinnedKey = useMemo(() => {
    const profile = selectedProfileId || 'all';
    return `stimulir:pinned_items_v1:${profile}:${taskId}:${domain}:${monthKey}`;
  }, [domain, monthKey, selectedProfileId, taskId]);

  const pinnedSummary = useMemo(() => {
    if (!task) return '';
    return `${task.summary || task.task_type} · ${task.status}`;
  }, [task]);

  const loadTask = useCallback(async () => {
    setTaskError(null);
    try {
      if (fixturesEnabled) {
        const seeded = getFixtureTaskById(taskId, opsDomain || 'finance');
        setTask(seeded);
        if (!seeded) setTaskError('Fixture task not found');
        return;
      }
      const found = await fetchTaskById(taskId);
      setTask(found);
    } catch (err: any) {
      // Fallback: if /tasks/{id} is not available for some reason, try from feed.
      try {
        const rows = selectedProfileId
          ? await fetchTasksForProfile(selectedProfileId)
          : opsDomain === 'growth'
            ? await fetchTasks()
            : [];
        const found = rows.find((t) => t.id === taskId) || null;
        setTask(found);
        if (!found) setTaskError('Task not found in current feed (try refreshing Tasks, then reopen).');
      } catch (inner: any) {
        setTask(null);
        setTaskError(inner?.message || err?.message || 'Failed to load task');
      }
    }
  }, [selectedProfileId, taskId]);

  const loadConversation = useCallback(async () => {
    try {
      const raw = await AsyncStorage.getItem(storageKey);
      if (!raw) return;
      const parsed = JSON.parse(raw) as { messages?: UiMessage[] };
      if (parsed.messages && Array.isArray(parsed.messages) && parsed.messages.length > 0) {
        setMessages(sanitizeContextStudioMessages(parsed.messages));
      }
    } catch {
      // ignore
    }
  }, [storageKey]);

  const persistConversation = useCallback(async (next: UiMessage[]) => {
    try {
      await AsyncStorage.setItem(storageKey, JSON.stringify({ messages: sanitizeContextStudioMessages(next) }));
    } catch {
      // ignore
    }
  }, [storageKey]);

  const loadPinned = useCallback(async () => {
    try {
      const raw = await AsyncStorage.getItem(pinnedKey);
      if (!raw) return;
      const parsed = JSON.parse(raw) as { items?: PinnedItem[] };
      if (parsed.items && Array.isArray(parsed.items)) {
        setPinnedItems(parsed.items);
      }
    } catch {
      // ignore
    }
  }, [pinnedKey]);

  const persistPinned = useCallback(
    async (items: PinnedItem[]) => {
      try {
        await AsyncStorage.setItem(pinnedKey, JSON.stringify({ items }));
      } catch {
        // ignore
      }
    },
    [pinnedKey]
  );

  useEffect(() => {
    (async () => {
      setLoadingTask(true);
      await loadTask();
      setLoadingTask(false);
    })();
  }, [loadTask]);

  useEffect(() => {
    void loadConversation();
  }, [loadConversation]);

  useEffect(() => {
    void loadPinned();
  }, [loadPinned]);

  const seedPinnedDefaults = useCallback(async () => {
    if (!task) return;

    const taskItem: PinnedItem = {
      id: `task:${task.id}`,
      type: 'task',
      title: task.summary || task.task_type,
      subtitle: `${task.status}`,
      json: task,
      created_at: new Date().toISOString(),
    };

    setPinnedItems((cur) => {
      const rest = cur.filter((x) => x.id !== taskItem.id);
      const next = [taskItem, ...rest].slice(0, 10);
      void persistPinned(next);
      return next;
    });

    if (fixturesEnabled) return;

    try {
      const continuation = await fetchTaskContinuation(task.id);
      const contItem: PinnedItem = {
        id: `continuation:${task.id}`,
        type: 'continuation',
        title: 'Continuation Context',
        subtitle: continuation?.next_recommended_action || continuation?.ops_domain || null,
        json: continuation,
        created_at: new Date().toISOString(),
      };

      setPinnedItems((cur) => {
        const keepTask = cur.find((x) => x.id === taskItem.id) || taskItem;
        const rest = cur.filter((x) => x.id !== keepTask.id && x.id !== contItem.id);
        const next = [keepTask, contItem, ...rest].slice(0, 10);
        void persistPinned(next);
        return next;
      });
    } catch {
      // optional
    }
  }, [persistPinned, task]);

  useEffect(() => {
    if (!task) return;
    void seedPinnedDefaults();
  }, [seedPinnedDefaults, task]);

  const send = useCallback(async () => {
    const text = input.trim();
    if (!text || sending) return;
    if (domain === 'engineering_ops' && !selectedProfileId) {
      setError('Select a business profile before starting engineering chat.');
      return;
    }

    setSending(true);
    setError(null);
    setInput('');

    const userMsg: UiMessage = { id: makeId('user'), role: 'user', content: text };
    const assistantId = makeId('assistant');
    const assistantPlaceholder: UiMessage = { id: assistantId, role: 'assistant', content: '' };

    setMessages((cur) => {
      const next = [...cur, userMsg, assistantPlaceholder];
      void persistConversation(next);
      return next;
    });

    try {
      if (fixturesEnabled) {
        const response = `Fixture mode (${domain}): use task metadata + pinned notes to decide next action.`;
        setMessages((cur) => {
          const next = cur.map((m) =>
            m.id === assistantId
              ? { ...m, content: response, artifacts: [] }
              : m
          );
          void persistConversation(next);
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
              domain,
              pinnedTask: task || { id: taskId },
              pinnedSummary,
              business_profile_id: selectedProfileId,
              businessProfileId: selectedProfileId,
              month_key: monthKey,
              monthKey,
              platform: 'mobile',
              pinnedItems,
            },
          },
        onChunk: (c) => {
          streamed += c;
          setMessages((cur) => {
            const next = cur.map((m) => (m.id === assistantId ? { ...m, content: streamed } : m));
            void persistConversation(next);
            return next;
          });
        },
        onDone: () => {
          const parsed = parseArtifactsFromText(streamed);
          setMessages((cur) => {
            const next = cur.map((m) =>
              m.id === assistantId
                ? { ...m, content: parsed.visibleText || streamed, artifacts: parsed.artifacts }
                : m
            );
            void persistConversation(next);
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
      // restore input so user can retry
      setInput(text);
      setMessages((cur) => {
        const next = cur.filter((m) => m.id !== assistantId);
        void persistConversation(next);
        return next;
      });
    } finally {
      setSending(false);
    }
  }, [domain, input, messages, monthKey, persistConversation, pinnedItems, pinnedSummary, selectedProfileId, sending, task, taskId]);

  return (
    <SafeAreaView style={styles.safe}>
      <View style={styles.container}>
        <View style={styles.pinnedCard}>
          <View style={styles.pinnedTopRow}>
            <Text style={styles.pinnedKicker}>PINNED TASK</Text>
            <TouchableOpacity
              style={styles.clearButton}
              onPress={async () => {
                const reset: UiMessage[] = [];
                setMessages(reset);
                await persistConversation(reset);
              }}
            >
              <Text style={styles.clearButtonText}>Clear</Text>
            </TouchableOpacity>
          </View>
          {loadingTask ? (
            <View style={{ paddingVertical: 10 }}>
              <ActivityIndicator color="#FFB700" />
            </View>
          ) : task ? (
            <>
              <Text style={styles.pinnedTitle} numberOfLines={2}>
                {task.summary || task.task_type}
              </Text>
              <Text style={styles.pinnedMeta} numberOfLines={1}>
                {task.status} · {task.id}
              </Text>
            </>
          ) : (
            <Text style={styles.errorText}>{taskError || 'No task loaded'}</Text>
          )}
        </View>

        <View style={styles.domainRow}>
          {([
            { key: 'finance_ops', label: 'Finance' },
            { key: 'engineering_ops', label: 'Engineering' },
            { key: 'growth_ops', label: 'Growth' },
          ] as const).map((d) => {
            const active = d.key === domain;
            const workspaceKey =
              d.key === 'engineering_ops' ? 'engineering' : d.key === 'growth_ops' ? 'growth' : 'finance';
            const preview = Boolean(getWorkspace(workspaceKey)?.is_preview);
            return (
              <TouchableOpacity
                key={d.key}
                style={[styles.domainPill, !active && styles.domainPillInactive]}
                onPress={() => setDomain(d.key)}
                disabled={sending}
              >
                <View style={styles.domainPillContent}>
                  <Text style={[styles.domainText, !active && styles.domainTextInactive]}>{d.label}</Text>
                  {preview ? (
                    <View style={styles.domainPreviewBadge}>
                      <Text style={styles.domainPreviewBadgeText}>Preview</Text>
                    </View>
                  ) : null}
                </View>
              </TouchableOpacity>
            );
          })}
        </View>

        <View style={styles.pinsRow}>
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.pinsScroller}>
            {pinnedItems.map((p) => (
              <TouchableOpacity
                key={p.id}
                style={styles.pinPill}
                onPress={() => setOpenPinned(p)}
              >
                <Text style={styles.pinTitle} numberOfLines={1}>
                  {p.title}
                </Text>
                {p.subtitle ? (
                  <Text style={styles.pinSubtitle} numberOfLines={1}>
                    {p.subtitle}
                  </Text>
                ) : null}
              </TouchableOpacity>
            ))}
            <TouchableOpacity
              style={[styles.pinPill, styles.pinPillSecondary]}
              onPress={() => {
                setNoteText('');
                setNoteOpen(true);
              }}
              disabled={sending}
            >
              <Text style={styles.pinTitle}>+ Note</Text>
              <Text style={styles.pinSubtitle} numberOfLines={1}>
                Pin a reminder
              </Text>
            </TouchableOpacity>
          </ScrollView>
        </View>

        <ScrollView
          ref={(r) => {
            scrollRef.current = r;
          }}
          contentContainerStyle={styles.chat}
          keyboardShouldPersistTaps="handled"
        >
          {messages.map((m) => (
            <View
              key={m.id}
              style={[styles.bubble, m.role === 'user' ? styles.bubbleUser : styles.bubbleAssistant]}
            >
              <Text style={styles.bubbleRole}>{m.role === 'user' ? 'You' : m.role === 'assistant' ? 'Stimulir' : 'System'}</Text>
              {m.content ? <Text style={styles.bubbleText}>{m.content}</Text> : null}

              {m.artifacts && m.artifacts.length > 0 ? (
                <View style={styles.artifacts}>
                  {m.artifacts.map((a) => (
                    isFinanceArtifact(a) ? (
                      <TouchableOpacity
                        key={a.identifier}
                        style={styles.financeArtifactCard}
                        onPress={() => setOpenArtifact(a)}
                        activeOpacity={0.92}
                      >
                        <FinanceArtifactPanel artifact={a} compact />
                      </TouchableOpacity>
                    ) : isGridArtifact(a) ? (
                      <TouchableOpacity
                        key={a.identifier}
                        style={styles.financeArtifactCard}
                        onPress={() => setOpenArtifact(a)}
                        activeOpacity={0.92}
                      >
                        <GridArtifactPanel artifact={a} compact />
                      </TouchableOpacity>
                    ) : (
                      <TouchableOpacity key={a.identifier} style={styles.artifactCard} onPress={() => setOpenArtifact(a)}>
                        <Text style={styles.artifactTitle} numberOfLines={1}>{a.title}</Text>
                        <Text style={styles.artifactMeta} numberOfLines={1}>{a.type}</Text>
                      </TouchableOpacity>
                    )
                  ))}
                </View>
              ) : null}
            </View>
          ))}

          {error ? <Text style={styles.errorText}>{error}</Text> : null}
        </ScrollView>

        <View style={styles.composer}>
          <TextInput
            style={styles.input}
            placeholder="Ask for missing context..."
            placeholderTextColor="#64748b"
            value={input}
            onChangeText={setInput}
            editable={!sending}
            multiline
          />
          <TouchableOpacity
            style={[styles.send, (!input.trim() || sending) && styles.sendDisabled]}
            onPress={send}
            disabled={!input.trim() || sending}
          >
            {sending ? <ActivityIndicator color="#0f172a" /> : <Text style={styles.sendText}>Send</Text>}
          </TouchableOpacity>
        </View>
      </View>

      <Modal visible={Boolean(openArtifact)} animationType="slide" onRequestClose={() => setOpenArtifact(null)}>
        <SafeAreaView style={styles.modalSafe}>
          <View style={styles.modalHeader}>
            <View style={{ flex: 1 }}>
              <Text style={styles.modalTitle} numberOfLines={1}>{openArtifact?.title || 'Artifact'}</Text>
              <Text style={styles.modalMeta} numberOfLines={1}>{openArtifact?.type || ''}</Text>
            </View>
            <TouchableOpacity style={styles.modalClose} onPress={() => setOpenArtifact(null)}>
              <Text style={styles.modalCloseText}>Close</Text>
            </TouchableOpacity>
          </View>
          {openArtifact && isFinanceArtifact(openArtifact) ? (
            <ScrollView contentContainerStyle={styles.modalBody}>
              <FinanceArtifactPanel artifact={openArtifact} />
            </ScrollView>
          ) : openArtifact && isGridArtifact(openArtifact) ? (
            <ScrollView contentContainerStyle={styles.modalBody}>
              <GridArtifactPanel artifact={openArtifact} />
            </ScrollView>
          ) : openArtifact?.type === 'text/markdown' ? (
            <ScrollView contentContainerStyle={styles.modalBody}>
              <Markdown style={markdownStyles}>{openArtifact?.content || ''}</Markdown>
            </ScrollView>
          ) : openArtifact?.type === 'text/html' ? (
            <WebView
              style={{ flex: 1, backgroundColor: '#0f172a' }}
              originWhitelist={["*"]}
              source={{ html: openArtifact?.content || '' }}
            />
          ) : (
            <ScrollView contentContainerStyle={styles.modalBody}>
              <Text style={styles.modalContent}>{openArtifact?.content || ''}</Text>
            </ScrollView>
          )}
        </SafeAreaView>
      </Modal>

      <Modal visible={Boolean(openPinned)} animationType="slide" onRequestClose={() => setOpenPinned(null)}>
        <SafeAreaView style={styles.modalSafe}>
          <View style={styles.modalHeader}>
            <View style={{ flex: 1 }}>
              <Text style={styles.modalTitle} numberOfLines={1}>
                {openPinned?.title || 'Pinned'}
              </Text>
              <Text style={styles.modalMeta} numberOfLines={1}>
                {openPinned?.type || ''}
              </Text>
            </View>
            <TouchableOpacity style={styles.modalClose} onPress={() => setOpenPinned(null)}>
              <Text style={styles.modalCloseText}>Close</Text>
            </TouchableOpacity>
          </View>
          <ScrollView contentContainerStyle={styles.modalBody}>
            <Text style={styles.modalContent} selectable>
              {openPinned?.text ? openPinned.text : safeJson(openPinned?.json)}
            </Text>
          </ScrollView>
          {openPinned && openPinned.type !== 'task' ? (
            <View style={styles.pinnedActions}>
              <TouchableOpacity
                style={styles.pinnedRemove}
                onPress={() => {
                  const id = openPinned.id;
                  setOpenPinned(null);
                  setPinnedItems((cur) => {
                    const next = cur.filter((x) => x.id !== id);
                    void persistPinned(next);
                    return next;
                  });
                }}
              >
                <Text style={styles.pinnedRemoveText}>Remove Pin</Text>
              </TouchableOpacity>
            </View>
          ) : null}
        </SafeAreaView>
      </Modal>

      <Modal visible={noteOpen} animationType="slide" onRequestClose={() => setNoteOpen(false)}>
        <SafeAreaView style={styles.modalSafe}>
          <View style={styles.modalHeader}>
            <View style={{ flex: 1 }}>
              <Text style={styles.modalTitle}>Pinned Note</Text>
              <Text style={styles.modalMeta}>note</Text>
            </View>
            <TouchableOpacity style={styles.modalClose} onPress={() => setNoteOpen(false)}>
              <Text style={styles.modalCloseText}>Close</Text>
            </TouchableOpacity>
          </View>
          <View style={styles.modalBody}>
            <TextInput
              value={noteText}
              onChangeText={setNoteText}
              placeholder="Type a note to pin..."
              placeholderTextColor="#64748b"
              style={styles.noteInput}
              multiline
            />
            <TouchableOpacity
              style={[styles.send, (!noteText.trim()) && styles.sendDisabled]}
              onPress={() => {
                const text = noteText.trim();
                if (!text) return;
                const item: PinnedItem = {
                  id: `note:${Date.now()}`,
                  type: 'note',
                  title: 'Note',
                  subtitle: text.slice(0, 60),
                  text,
                  created_at: new Date().toISOString(),
                };
                setPinnedItems((cur) => {
                  const next = [item, ...cur].slice(0, 10);
                  void persistPinned(next);
                  return next;
                });
                setNoteOpen(false);
              }}
            >
              <Text style={styles.sendText}>Pin Note</Text>
            </TouchableOpacity>
          </View>
        </SafeAreaView>
      </Modal>
    </SafeAreaView>
  );
}

function safeJson(value: unknown): string {
  try {
    const s = JSON.stringify(value, null, 2) || '';
    return s.length > 20000 ? `${s.slice(0, 20000)}\n…` : s;
  } catch {
    return String(value || '');
  }
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: '#0f172a' },
  container: { flex: 1, padding: 12, gap: 10 },
  pinnedCard: {
    backgroundColor: '#111827',
    borderRadius: 18,
    padding: 14,
    borderWidth: 1,
    borderColor: 'rgba(51, 65, 85, 0.9)',
  },
  pinnedTopRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 10 },
  clearButton: { borderWidth: 1, borderColor: 'rgba(255,200,0,0.35)', borderRadius: 12, paddingHorizontal: 10, paddingVertical: 6 },
  clearButtonText: { color: '#FFC800', fontWeight: '900', fontSize: 12 },
  pinnedKicker: { color: '#FFC800', fontWeight: '900', fontSize: 11, letterSpacing: 1.2 },
  pinnedTitle: { color: '#f8fafc', fontWeight: '900', fontSize: 15, marginTop: 8 },
  pinnedMeta: { color: '#94a3b8', marginTop: 6, fontSize: 12 },
  pinsRow: { marginTop: 10 },
  pinsScroller: { gap: 10, paddingRight: 12 },
  pinPill: {
    minWidth: 180,
    maxWidth: 260,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: 'rgba(51, 65, 85, 0.9)',
    backgroundColor: 'rgba(15, 23, 42, 0.55)',
    paddingHorizontal: 12,
    paddingVertical: 10,
  },
  pinPillSecondary: { borderColor: 'rgba(255,200,0,0.25)', backgroundColor: 'rgba(255,200,0,0.08)' },
  pinTitle: { color: '#f8fafc', fontWeight: '900', fontSize: 12 },
  pinSubtitle: { color: '#94a3b8', marginTop: 4, fontSize: 12 },
  domainRow: { flexDirection: 'row', gap: 10 },
  domainPill: { backgroundColor: '#FFC800', borderRadius: 999, paddingHorizontal: 12, paddingVertical: 8 },
  domainPillInactive: { backgroundColor: 'rgba(17, 24, 39, 0.85)', borderWidth: 1, borderColor: 'rgba(51,65,85,0.9)' },
  domainPillContent: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  domainText: { color: '#0f172a', fontWeight: '900', fontSize: 12 },
  domainTextInactive: { color: '#e2e8f0' },
  domainPreviewBadge: {
    borderRadius: 999,
    borderWidth: 1,
    borderColor: 'rgba(148,163,184,0.45)',
    backgroundColor: 'rgba(255,255,255,0.16)',
    paddingHorizontal: 6,
    paddingVertical: 2,
  },
  domainPreviewBadgeText: {
    color: '#e2e8f0',
    fontWeight: '800',
    fontSize: 10,
  },
  chat: { paddingBottom: 12, gap: 10 },
  bubble: {
    borderRadius: 18,
    padding: 12,
    borderWidth: 1,
  },
  bubbleUser: { backgroundColor: 'rgba(255, 200, 0, 0.10)', borderColor: 'rgba(255, 200, 0, 0.35)' },
  bubbleAssistant: { backgroundColor: '#111827', borderColor: 'rgba(51, 65, 85, 0.9)' },
  bubbleRole: { color: '#94a3b8', fontSize: 11, fontWeight: '800', letterSpacing: 0.6, textTransform: 'uppercase' },
  bubbleText: { color: '#e2e8f0', marginTop: 6, lineHeight: 18 },
  artifacts: { marginTop: 10, gap: 8 },
  artifactCard: {
    borderRadius: 14,
    borderWidth: 1,
    borderColor: 'rgba(51, 65, 85, 0.9)',
    backgroundColor: 'rgba(15, 23, 42, 0.6)',
    padding: 10,
  },
  financeArtifactCard: {
    borderRadius: 14,
    borderWidth: 1,
    borderColor: 'rgba(51, 65, 85, 0.9)',
    backgroundColor: 'rgba(15, 23, 42, 0.45)',
    padding: 10,
  },
  artifactTitle: { color: '#f8fafc', fontWeight: '900' },
  artifactMeta: { color: '#94a3b8', marginTop: 4, fontSize: 12 },
  composer: {
    flexDirection: 'row',
    gap: 10,
    alignItems: 'flex-end',
    borderRadius: 18,
    borderWidth: 1,
    borderColor: 'rgba(51, 65, 85, 0.9)',
    backgroundColor: '#111827',
    padding: 10,
  },
  input: { flex: 1, color: '#f8fafc', maxHeight: 120, paddingVertical: 6 },
  send: { backgroundColor: '#FFC800', borderRadius: 14, paddingHorizontal: 14, paddingVertical: 10 },
  sendDisabled: { opacity: 0.55 },
  sendText: { color: '#0f172a', fontWeight: '900' },
  errorText: { color: '#fda4af', fontWeight: '700' },
  modalSafe: { flex: 1, backgroundColor: '#0f172a' },
  modalHeader: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingHorizontal: 14, paddingVertical: 12, borderBottomWidth: 1, borderBottomColor: 'rgba(51, 65, 85, 0.9)' },
  modalTitle: { color: '#f8fafc', fontWeight: '900' },
  modalMeta: { color: '#94a3b8', marginTop: 4, fontSize: 12 },
  modalClose: { borderWidth: 1, borderColor: 'rgba(255, 200, 0, 0.4)', borderRadius: 12, paddingHorizontal: 12, paddingVertical: 8 },
  modalCloseText: { color: '#FFC800', fontWeight: '900' },
  modalBody: { padding: 14 },
  modalContent: { color: '#e2e8f0', lineHeight: 18, fontFamily: 'Courier' },
  pinnedActions: { padding: 14, paddingTop: 0 },
  pinnedRemove: {
    borderWidth: 1,
    borderColor: 'rgba(248, 113, 113, 0.5)',
    borderRadius: 14,
    paddingVertical: 12,
    alignItems: 'center',
  },
  pinnedRemoveText: { color: '#f87171', fontWeight: '900' },
  noteInput: {
    borderWidth: 1,
    borderColor: 'rgba(51, 65, 85, 0.9)',
    borderRadius: 16,
    backgroundColor: 'rgba(15, 23, 42, 0.7)',
    color: '#f8fafc',
    padding: 12,
    minHeight: 140,
    textAlignVertical: 'top',
  },
});

const markdownStyles = {
  body: { color: '#e2e8f0', lineHeight: 18 },
  heading1: { color: '#f8fafc' },
  heading2: { color: '#f8fafc' },
  heading3: { color: '#f8fafc' },
  strong: { color: '#f8fafc' },
  code_inline: {
    backgroundColor: 'rgba(255,200,0,0.12)',
    color: '#f8fafc',
    borderRadius: 8,
    paddingHorizontal: 6,
    paddingVertical: 2,
  },
  fence: {
    backgroundColor: 'rgba(15, 23, 42, 0.7)',
    borderColor: 'rgba(51,65,85,0.9)',
    borderWidth: 1,
    borderRadius: 14,
    padding: 10,
    color: '#e2e8f0',
  },
};
