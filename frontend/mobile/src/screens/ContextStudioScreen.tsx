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
import { fetchTaskById, fetchTasks, fetchTasksForProfile, simpleChatStream, type SimpleChatMessage } from '../lib/api';
import { parseArtifactsFromText, type ParsedArtifact } from '../lib/artifacts';
import { useProfiles } from '../state/profile';

type R = RouteProp<RootStackParamList, 'ContextStudio'>;

type UiMessage = {
  id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  artifacts?: ParsedArtifact[];
};

function makeId(prefix: string) {
  return `${prefix}-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

export function ContextStudioScreen() {
  const route = useRoute<R>();
  const { taskId } = route.params;
  const { selectedProfileId } = useProfiles();

  const [loadingTask, setLoadingTask] = useState(true);
  const [task, setTask] = useState<Task | null>(null);
  const [taskError, setTaskError] = useState<string | null>(null);

  const [messages, setMessages] = useState<UiMessage[]>(() => {
    return [
      {
        id: makeId('system'),
        role: 'system',
        content: 'Pinned context: this chat is scoped to the selected task. Ask for missing details and propose next actions.',
      },
    ];
  });

  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [domain, setDomain] = useState<'finance_ops' | 'engineering_ops' | 'growth_ops'>('finance_ops');

  const [openArtifact, setOpenArtifact] = useState<ParsedArtifact | null>(null);
  const scrollRef = useRef<ScrollView | null>(null);

  const storageKey = useMemo(() => {
    const profile = selectedProfileId || 'all';
    return `stimulir:context_studio_v1:${profile}:${taskId}:${domain}`;
  }, [domain, selectedProfileId, taskId]);

  const pinnedSummary = useMemo(() => {
    if (!task) return '';
    return `${task.summary || task.task_type} · ${task.status}`;
  }, [task]);

  const loadTask = useCallback(async () => {
    setTaskError(null);
    try {
      const found = await fetchTaskById(taskId);
      setTask(found);
    } catch (err: any) {
      // Fallback: if /tasks/{id} is not available for some reason, try from feed.
      try {
        const rows = selectedProfileId
          ? await fetchTasksForProfile(selectedProfileId)
          : await fetchTasks();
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
        setMessages(parsed.messages);
      }
    } catch {
      // ignore
    }
  }, [storageKey]);

  const persistConversation = useCallback(async (next: UiMessage[]) => {
    try {
      await AsyncStorage.setItem(storageKey, JSON.stringify({ messages: next }));
    } catch {
      // ignore
    }
  }, [storageKey]);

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

  const send = useCallback(async () => {
    const text = input.trim();
    if (!text || sending) return;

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
            businessProfileId: selectedProfileId,
            platform: 'mobile',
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
  }, [domain, input, messages, persistConversation, pinnedSummary, selectedProfileId, sending, task, taskId]);

  return (
    <SafeAreaView style={styles.safe}>
      <View style={styles.container}>
        <View style={styles.pinnedCard}>
          <View style={styles.pinnedTopRow}>
            <Text style={styles.pinnedKicker}>PINNED TASK</Text>
            <TouchableOpacity
              style={styles.clearButton}
              onPress={async () => {
                const reset: UiMessage[] = [
                  {
                    id: makeId('system'),
                    role: 'system',
                    content:
                      'Pinned context: this chat is scoped to the selected task. Ask for missing details and propose next actions.',
                  },
                ];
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
            return (
              <TouchableOpacity
                key={d.key}
                style={[styles.domainPill, !active && styles.domainPillInactive]}
                onPress={() => setDomain(d.key)}
                disabled={sending}
              >
                <Text style={[styles.domainText, !active && styles.domainTextInactive]}>{d.label}</Text>
              </TouchableOpacity>
            );
          })}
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
              <Text style={styles.bubbleText}>{m.content}</Text>

              {m.artifacts && m.artifacts.length > 0 ? (
                <View style={styles.artifacts}>
                  {m.artifacts.map((a) => (
                    <TouchableOpacity key={a.identifier} style={styles.artifactCard} onPress={() => setOpenArtifact(a)}>
                      <Text style={styles.artifactTitle} numberOfLines={1}>{a.title}</Text>
                      <Text style={styles.artifactMeta} numberOfLines={1}>{a.type}</Text>
                    </TouchableOpacity>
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
          {openArtifact?.type === 'text/markdown' ? (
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
    </SafeAreaView>
  );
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
  domainRow: { flexDirection: 'row', gap: 10 },
  domainPill: { backgroundColor: '#FFC800', borderRadius: 999, paddingHorizontal: 12, paddingVertical: 8 },
  domainPillInactive: { backgroundColor: 'rgba(17, 24, 39, 0.85)', borderWidth: 1, borderColor: 'rgba(51,65,85,0.9)' },
  domainText: { color: '#0f172a', fontWeight: '900', fontSize: 12 },
  domainTextInactive: { color: '#e2e8f0' },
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
