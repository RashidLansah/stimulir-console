import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Animated,
  KeyboardAvoidingView,
  Modal,
  PanResponder,
  Platform,
  Pressable,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  useWindowDimensions,
  View,
} from 'react-native';
import { useNavigation, useRoute } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import Markdown from 'react-native-markdown-display';
import { WebView } from 'react-native-webview';

import { fetchTaskById, getGrowthLead, getGrowthSignal, simpleChat, simpleChatStream, type SimpleChatMessage } from '../lib/api';
import { colors, mobileMetrics, radii, spacing, typography } from '../lib/theme';
import {
  createEmptyChatSession,
  getLocalChatSession,
  summarizeChatSession,
  type ChatMessage,
  type LocalChatSession,
  upsertLocalChatSession,
} from '../lib/chat-history';
import { normalizeOpsWorkspace, toWorkspaceTag } from '../navigation/domain-routing';
import type { RootStackParamList } from '../navigation/types';
import { fixturesEnabled, getFixtureChatSessions } from '../lib/parity-fixtures';
import { MobileBottomTabs, type BottomTabKey } from '../components/mobile/MobileBottomTabs';
import { Icon, type IconName } from '../components/mobile/Icon';
import { PreviewIndicator } from '../components/mobile/PreviewIndicator';
import { parseArtifactsFromText, type ParsedArtifact } from '../lib/artifacts';
import { useMonthScope, monthScopeKey, type MonthScope } from '../state/month-scope';
import { useProfiles } from '../state/profile';
import { useOpsWorkspace } from '../state/ops-domain';
import type { Task } from '../types/api';
import type { OpsDomain } from '../lib/ops-domain';
import { mapGrowthBoardCardToTask, mapLeadToGrowthBoardCard, mapSignalToGrowthBoardCard } from '../lib/growth-board-mapper';
import { useBusinessAiAccess } from '../hooks/useBusinessAiAccess';
import { FinanceArtifactPanel, isFinanceArtifact } from '../components/mobile/FinanceArtifactPanel';
import { GridArtifactPanel, isGridArtifact } from '../components/mobile/GridArtifactPanel';
import { MobileSegmentedControl } from '../components/mobile/MobileSegmentedControl';
import { BusinessSheet } from '../components/mobile/BusinessSheet';
import { isGovernModeEnabled } from '../lib/govern-mode';
import { useMobileOpsTasks } from '../hooks/useMobileOpsTasks';

type Nav = NativeStackNavigationProp<RootStackParamList>;

type UiMessage = {
  id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  createdAt: string;
  artifacts?: ParsedArtifact[];
  reasoning?: string;
  reasoningStartedAt?: string;
  reasoningDurationMs?: number;
  activity?: string;
  activityStartedAt?: string;
  toolCalls?: UiToolCall[];
};

type UiToolCall = {
  id: string;
  name: string;
  status: 'running' | 'completed' | 'error';
  detail?: string;
};
type PrimaryMode = 'chat' | 'govern';
type DeferredToolsPicker = 'domain' | 'tasks';

type MobileEntityRef =
  | { kind: 'task'; id: string }
  | { kind: 'growth-signal'; id: string }
  | { kind: 'growth-lead'; id: string };

type TaskAttachment = {
  id: string;
  ref: string;
  name: string;
  metadata: Record<string, unknown>;
  data: Record<string, unknown>;
};

type ToolTag =
  | 'notion'
  | 'accounting'
  | 'google_workspace'
  | 'github'
  | 'linear'
  | 'companies_house'
  | 'developer_worker'
  | 'growth_radar'
  | 'growth_experiment'
  | 'growth_apply_lead';

type ToolItem = {
  id: string;
  name: string;
  handle: string;
  tag: ToolTag;
  desc: string;
  icon: IconName;
};

function makeId(prefix: string) {
  return `${prefix}-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function parseMobileEntityId(raw: string): MobileEntityRef {
  const value = String(raw || '').trim();
  if (!value) return { kind: 'task', id: '' };

  const idx = value.indexOf(':');
  if (idx === -1) return { kind: 'task', id: value };

  const prefix = value.slice(0, idx);
  const id = value.slice(idx + 1);
  if (prefix === 'growth-signal') return { kind: 'growth-signal', id };
  if (prefix === 'growth-lead') return { kind: 'growth-lead', id };
  return { kind: 'task', id: value };
}

function isPinnedContextMessage(content: string): boolean {
  return /^Pinned context:\s*attachments/i.test(String(content || '').trim());
}

function normalizeMobileTaskStatus(task: Pick<Task, 'status' | 'tags'>): string {
  const rawStatus = String(task.status || '').trim().toLowerCase();
  const tags = Array.isArray(task.tags)
    ? task.tags.map((tag) => String(tag || '').trim().toLowerCase())
    : [];

  if (
    rawStatus === 'needs_context' ||
    rawStatus === 'needs_human' ||
    tags.includes('needs_context') ||
    tags.includes('needs_reauth')
  ) {
    return 'needs_context';
  }

  if (
    rawStatus === 'approved' ||
    rawStatus === 'rejected' ||
    rawStatus === 'completed' ||
    rawStatus === 'booked' ||
    rawStatus === 'leased' ||
    rawStatus === 'failed' ||
    rawStatus === 'pending' ||
    rawStatus === 'backlog' ||
    rawStatus === 'executing' ||
    rawStatus === 'blocked'
  ) {
    return rawStatus;
  }

  return rawStatus || 'pending';
}

function toTaskAttachment(task: Task): TaskAttachment {
  const normalizedStatus = normalizeMobileTaskStatus(task);
  return {
    id: String(task.id),
    ref: String(task.id).slice(0, 8),
    name: String(task.summary || task.task_type || 'Task'),
    metadata: {
      status: normalizedStatus,
      taskType: String(task.task_type || 'task'),
    },
    data: {
      id: task.id,
      summary: task.summary,
      status: normalizedStatus,
      type: task.task_type,
      extractedData: task.extracted_data || {},
      confidence: task.confidence_score ?? null,
      createdAt: task.created_at || null,
      tags: Array.isArray(task.tags) ? [...task.tags] : [],
    },
  };
}

function buildPinnedContextSystemMessage(attachments: TaskAttachment[]): SimpleChatMessage | null {
  if (attachments.length === 0) return null;
  return {
    role: 'system',
    content: `Pinned context: attachments\n\n${JSON.stringify(
      attachments.map((attachment) => ({
        id: attachment.id,
        type: attachment.id.startsWith('tool:') ? 'tool' : 'task',
        name: attachment.name,
        ref: attachment.ref,
        metadata: attachment.metadata,
        data: attachment.data,
      }))
    )}`,
  };
}

function toolTagLabel(tag: ToolTag): string {
  if (tag === 'developer_worker') return 'Developer Worker';
  if (tag === 'growth_radar') return 'Growth Radar';
  if (tag === 'growth_experiment') return 'Growth Experiment';
  if (tag === 'growth_apply_lead') return 'Apply Lead';
  if (tag === 'companies_house') return 'Companies House';
  if (tag === 'accounting') return 'Accounting';
  if (tag === 'google_workspace') return 'Google Workspace';
  if (tag === 'github') return 'GitHub';
  if (tag === 'linear') return 'Linear';
  return 'Notion';
}

function canonicalizeToolTag(tag: ToolTag): ToolTag {
  return tag;
}

function appendStreamChunk(accumulated: string, incoming: string): string {
  const next = String(incoming || '');
  if (!next) return accumulated;
  if (!accumulated) return next;
  if (next.startsWith(accumulated)) return next;
  if (accumulated.endsWith(next)) return accumulated;

  if (next.length >= accumulated.length) {
    const fullMatchIdx = next.lastIndexOf(accumulated);
    if (fullMatchIdx >= 0) {
      const suffix = next.slice(fullMatchIdx + accumulated.length);
      return suffix ? accumulated + suffix : accumulated;
    }
  }

  const maxOverlap = Math.min(accumulated.length, next.length);
  for (let overlap = maxOverlap; overlap > 0; overlap -= 1) {
    if (accumulated.slice(-overlap) === next.slice(0, overlap)) {
      return accumulated + next.slice(overlap);
    }
  }
  return accumulated + next;
}

function parseMentionedTools(input: string, domain: OpsDomain): ToolTag[] {
  const text = String(input || '').toLowerCase();
  const tags = new Set<ToolTag>();
  if (/@notion\b/.test(text)) tags.add('notion');
  if (/@google\b|@gmail\b|@calendar\b|@sheets\b|@docs\b/.test(text)) tags.add('google_workspace');
  if (/@accounting\b/.test(text) && domain === 'finance') tags.add('accounting');
  if (/@github\b/.test(text) && domain === 'engineering') tags.add('github');
  if (/@linear\b/.test(text) && domain === 'engineering') tags.add('linear');
  if (/@developer\b|@dev\b|@developer-worker\b|@dev-worker\b|@developer_worker\b/.test(text)) {
    tags.add('developer_worker');
  }
  if (domain === 'growth' && /@radar\b|@demand-radar\b|@growth_radar\b/.test(text)) tags.add('growth_radar');
  if (domain === 'growth' && /@experiment\b|@market-sim\b|@market-simulation\b|@growth_experiment\b/.test(text)) {
    tags.add('growth_experiment');
  }
  if (domain === 'growth' && /@lead\b|@apply-lead\b|@lead-apply\b|@apply_lead\b/.test(text)) tags.add('growth_apply_lead');
  if (domain === 'legal' && /@companies-house\b|@companies_house\b|@company-filings?\b|@filings?\b/.test(text)) {
    tags.add('companies_house');
  }
  return Array.from(tags);
}

function toToolPinnedAttachment(tag: ToolTag): TaskAttachment {
  const id = `tool:${tag}`;
  return {
    id,
    ref: tag,
    name: toolTagLabel(tag),
    metadata: {
      tool: tag,
      source: 'mobile_tool_picker',
    },
    data: {
      tool: tag,
      label: toolTagLabel(tag),
    },
  };
}

function buildFallbackTaskAttachments(routeTaskIds: string[]): TaskAttachment[] {
  return routeTaskIds
    .map((rawId) => parseMobileEntityId(rawId))
    .filter((entity) => Boolean(entity.id))
    .map((entity) => {
      const normalizedId =
        entity.kind === 'task' ? entity.id : `${entity.kind}:${entity.id}`;
      const labelPrefix =
        entity.kind === 'growth-signal'
          ? 'Growth signal'
          : entity.kind === 'growth-lead'
            ? 'Growth lead'
            : 'Task';
      return {
        id: normalizedId,
        ref: normalizedId.slice(0, 8),
        name: `${labelPrefix} ${normalizedId.slice(0, 8)}`,
        metadata: {
          status: 'pending',
          taskType: entity.kind,
        },
        data: {
          id: normalizedId,
          summary: `${labelPrefix} ${normalizedId.slice(0, 8)}`,
          status: 'pending',
          type: entity.kind,
        },
      };
    });
}

function formatPhaseLabel(raw: string): string {
  const phase = String(raw || '').trim().toLowerCase();
  if (!phase) return 'Processing';
  if (phase === 'starting') return 'Starting';
  if (phase === 'preparing_runtime') return 'Preparing Code Runtime';
  if (phase === 'analyzing') return 'Retrieving Data';
  if (phase === 'reasoning') return 'Reasoning';
  if (phase === 'writing') return 'Writing Response';
  if (phase === 'tooling') return 'Using Tool';
  if (phase === 'validating_artifact') return 'Generating Artifact';
  if (phase === 'finalizing') return 'Finalizing';
  return phase.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

function toolNameFromEvent(event: Record<string, any>): string {
  const tool = event?.toolCall || event?.data?.toolCall || {};
  return String(tool?.name || event?.name || event?.tool || event?.data?.name || 'Tool');
}

function toolCallIdFromEvent(event: Record<string, any>): string {
  const tool = event?.toolCall || event?.data?.toolCall || {};
  return String(tool?.id || event?.tool_call_id || event?.data?.tool_call_id || toolNameFromEvent(event));
}

function toolDetailFromEvent(event: Record<string, any>): string {
  const tool = event?.toolCall || event?.data?.toolCall || {};
  const candidates = [tool?.error, event?.error, tool?.output, event?.output, event?.data?.error];
  for (const value of candidates) {
    if (value == null) continue;
    if (typeof value === 'string' && value.trim()) return value.trim().slice(0, 160);
    if (typeof value === 'object') {
      try {
        const serialized = JSON.stringify(value);
        if (serialized.trim()) return serialized.slice(0, 160);
      } catch {
        continue;
      }
    }
  }
  return '';
}

function upsertStreamArtifact(
  map: Map<string, ParsedArtifact>,
  event: Record<string, any>,
  fallbackIdentifier?: string
): string | null {
  const artifact = event?.artifact || event?.data?.artifact;
  if (!artifact || typeof artifact !== 'object') return fallbackIdentifier || null;
  const explicitIdentifier = String(artifact.identifier || artifact.id || '').trim();
  const identifier = explicitIdentifier || String(fallbackIdentifier || 'generated-artifact').trim();
  const movedPrevious =
    fallbackIdentifier && fallbackIdentifier !== identifier ? map.get(fallbackIdentifier) : undefined;
  const previous = map.get(identifier) || movedPrevious;
  const eventType = String(event?.type || '').trim().toLowerCase();
  const shouldAppend = eventType === 'artifact_delta';
  const nextContent = artifact.content == null
    ? previous?.content || ''
    : `${shouldAppend ? previous?.content || '' : ''}${String(artifact.content)}`;
  if (movedPrevious && fallbackIdentifier && fallbackIdentifier !== identifier) {
    map.delete(fallbackIdentifier);
  }
  map.set(identifier, {
    identifier,
    title: String(artifact.title || previous?.title || 'Generated artifact'),
    type: String(artifact.type || previous?.type || 'text/markdown'),
    content: nextContent,
  });
  return identifier;
}

function mergeArtifactsFromSources(parsed: ParsedArtifact[], streamed: ParsedArtifact[]): ParsedArtifact[] {
  const merged = new Map<string, ParsedArtifact>();
  for (const artifact of [...parsed, ...streamed]) {
    const key = `${artifact.identifier || artifact.title}|${artifact.type}`;
    const existing = merged.get(key);
    if (!existing) {
      merged.set(key, artifact);
      continue;
    }
    const existingLen = String(existing.content || '').length;
    const candidateLen = String(artifact.content || '').length;
    if (candidateLen >= existingLen) {
      merged.set(key, artifact);
    }
  }

  const values = Array.from(merged.values());
  if (values.length <= 1) return values;

  let hasRealArtifact = false;
  for (const artifact of values) {
    const id = String(artifact.identifier || '').trim().toLowerCase();
    const contentLen = String(artifact.content || '').trim().length;
    if (id && id !== 'generated-artifact' && contentLen > 0) {
      hasRealArtifact = true;
      break;
    }
  }

  return values.filter((artifact) => {
    const id = String(artifact.identifier || '').trim().toLowerCase();
    if (id !== 'generated-artifact') return true;
    if (!hasRealArtifact) return true;
    return false;
  });
}

function isRenderableArtifact(
  artifact: ParsedArtifact,
  options?: { allowStreamingPlaceholder?: boolean }
): boolean {
  const allowStreamingPlaceholder = options?.allowStreamingPlaceholder === true;
  const id = String(artifact.identifier || '').trim().toLowerCase();
  const title = String(artifact.title || '').trim().toLowerCase();
  const contentLen = String(artifact.content || '').trim().length;
  if (
    contentLen === 0 &&
    (id === 'generated-artifact' || title === '' || title === 'generated artifact')
  ) {
    return allowStreamingPlaceholder;
  }
  return true;
}

function toolsIntendedForDomain(domain: OpsDomain): ToolTag[] {
  if (domain === 'engineering') return ['developer_worker', 'github', 'linear', 'notion', 'google_workspace'];
  if (domain === 'growth') return ['growth_radar', 'growth_experiment', 'growth_apply_lead', 'notion', 'google_workspace'];
  if (domain === 'legal') return ['companies_house', 'notion', 'google_workspace', 'developer_worker'];
  return ['accounting', 'notion', 'google_workspace', 'developer_worker'];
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

function formatMonthScopeTitle(scope: MonthScope) {
  return new Date(scope.year, scope.month - 1, 1).toLocaleString(undefined, {
    month: 'short',
    year: 'numeric',
  });
}

function formatOpsDomainLabel(domain: OpsDomain) {
  if (domain === 'engineering') return 'Engineering';
  if (domain === 'growth') return 'Growth';
  if (domain === 'legal') return 'Legal';
  return 'Finance';
}

function starterPromptsForDomain(domain: OpsDomain): string[] {
  if (domain === 'engineering') {
    return [
      'Summarize what is blocked right now.',
      'What should the team focus on this week?',
      'Show the riskiest execution work.',
    ];
  }
  if (domain === 'growth') {
    return [
      'Summarize the best growth signals this month.',
      'What needs follow-up right now?',
      'Where are we losing momentum?',
    ];
  }
  if (domain === 'legal') {
    return [
      'Prepare a Companies House filing',
      'Review confirmation statement tasks',
      'Check officer and PSC updates',
      'Draft a filing checklist',
    ];
  }
  return [
    'Review task status',
    'Revenue dashboard',
    'Outstanding items',
    'Unpaid invoices',
    'Missing receipts',
    'Cash position',
    'Bank reconciliation',
  ];
}

function matchesTaskMonthScope(task: Task, scope: MonthScope) {
  const dt = new Date(task.created_at || '');
  if (!Number.isFinite(+dt)) return false;
  return dt.getFullYear() === scope.year && dt.getMonth() + 1 === scope.month;
}

function formatTaskMonthBadge(value: string | null | undefined) {
  const dt = new Date(value || '');
  if (!Number.isFinite(+dt)) return '';
  return dt.toLocaleString(undefined, { month: 'short', year: 'numeric' });
}

function formatTaskStatusLabel(task: Task, routeDomain: OpsDomain) {
  if (routeDomain === 'growth') {
    const extracted = (task.extracted_data || {}) as Record<string, unknown>;
    const stage = String(extracted.growth_stage || extracted.stage || task.status || 'signals')
      .replace(/_/g, ' ')
      .trim();
    return stage ? stage.replace(/\b\w/g, (char) => char.toUpperCase()) : 'Signal';
  }

  const normalized = normalizeMobileTaskStatus(task)
    .replace(/_/g, ' ')
    .trim();
  return normalized ? normalized.replace(/\b\w/g, (char) => char.toUpperCase()) : 'Pending';
}

function taskPickerStatusPriority(status: string, routeDomain: OpsDomain): number {
  if (routeDomain === 'engineering') {
    if (status === 'blocked' || status === 'needs_context') return 0;
    if (status === 'backlog' || status === 'pending') return 1;
    if (status === 'executing' || status === 'leased') return 2;
    if (status === 'completed' || status === 'approved' || status === 'booked') return 3;
    if (status === 'failed' || status === 'rejected') return 4;
    return 5;
  }

  if (routeDomain === 'growth') return 0;

  if (status === 'needs_context') return 0;
  if (status === 'pending') return 1;
  if (status === 'approved' || status === 'booked' || status === 'completed') return 2;
  if (status === 'rejected') return 3;
  if (status === 'failed') return 4;
  if (status === 'leased') return 5;
  return 6;
}

function sortTaskPickerTasks(tasks: Task[], routeDomain: OpsDomain): Task[] {
  return [...tasks].sort((left, right) => {
    const statusDelta =
      taskPickerStatusPriority(normalizeMobileTaskStatus(left), routeDomain) -
      taskPickerStatusPriority(normalizeMobileTaskStatus(right), routeDomain);
    if (statusDelta !== 0) return statusDelta;

    const rightCreatedAt = Date.parse(String(right.created_at || ''));
    const leftCreatedAt = Date.parse(String(left.created_at || ''));
    const safeRight = Number.isFinite(rightCreatedAt) ? rightCreatedAt : 0;
    const safeLeft = Number.isFinite(leftCreatedAt) ? leftCreatedAt : 0;
    return safeRight - safeLeft;
  });
}

function formatTaskTypeLabel(taskType: unknown): string {
  const normalized = String(taskType || 'task')
    .replace(/_/g, ' ')
    .trim();
  return normalized ? normalized.replace(/\b\w/g, (char) => char.toUpperCase()) : 'Task';
}

function taskStatusTone(status: string): { bg: string; border: string; text: string } {
  const normalized = String(status || '').trim().toLowerCase();
  if (normalized === 'approved' || normalized === 'completed' || normalized === 'booked') {
    return { bg: colors.successSoft, border: colors.successBorder, text: colors.success };
  }
  if (normalized === 'rejected' || normalized === 'failed') {
    return { bg: colors.rejectSoft, border: colors.rejectBorder, text: colors.reject };
  }
  if (normalized === 'needs_context' || normalized === 'blocked') {
    return { bg: colors.warningSoft, border: colors.warningBorder, text: colors.warning };
  }
  if (normalized === 'leased' || normalized === 'executing') {
    return { bg: colors.infoSoft, border: colors.infoBorder, text: colors.info };
  }
  return { bg: colors.secondary, border: colors.border, text: colors.warning };
}

function elapsedSeconds(value: string | undefined, nowMs: number): number | undefined {
  if (!value) return undefined;
  const startMs = Date.parse(value);
  if (!Number.isFinite(startMs)) return undefined;
  return Math.max(0, Math.floor((nowMs - startMs) / 1000));
}

function streamActivityIcon(activity: string): IconName {
  const normalized = String(activity || '').toLowerCase();
  if (!normalized) return 'zap';
  if (normalized.includes('artifact')) return 'file-text';
  if (normalized.includes('tool') || normalized.includes('using')) return 'refresh-cw';
  if (normalized.includes('analyz') || normalized.includes('retriev') || normalized.includes('validat')) return 'search';
  return 'zap';
}

export function ChatThreadScreen() {
  const navigation = useNavigation<Nav>();
  const route = useRoute<any>();
  const safeAreaInsets = useSafeAreaInsets();
  const { width: windowWidth, height: windowHeight } = useWindowDimensions();
  const scrollRef = useRef<ScrollView | null>(null);
  const inputRef = useRef<TextInput | null>(null);
  const sessionIdRef = useRef<string>('');
  const sendInFlightRef = useRef(false);
  const { monthScope } = useMonthScope();
  const { profiles, selectedProfileId, setSelectedProfileId, loading: profilesLoading } = useProfiles();
  const { setOpsWorkspace } = useOpsWorkspace();
  const { availableWorkspaces, defaultWorkspace, getWorkspace, isWorkerAccessible, isWorkspaceAccessible } = useBusinessAiAccess(selectedProfileId);
  const compactWidth = windowWidth <= 440;
  const shortHeight = windowHeight <= 760;
  const compactUi = compactWidth || shortHeight;
  const horizontalPad = compactUi ? spacing.md : spacing.lg;
  const topChevronSize = compactUi ? 12 : 14;
  const toolbarIconSize = compactUi ? 18 : 20;

  const mode: 'new' | 'session' = route.name === 'ChatThreadSession' ? 'session' : 'new';
  const routeDomain = normalizeOpsWorkspace(route.params?.opsWorkspace || route.params?.opsDomain || 'finance');
  if (!sessionIdRef.current) {
    sessionIdRef.current = mode === 'session' ? String(route.params?.sessionId || '') : makeId('session');
  }
  const sessionId = sessionIdRef.current;
  const initialPrompt = String(route.params?.prompt || '');
  const routeTaskIds = useMemo<string[]>(() => {
    const ids: string[] = Array.isArray(route.params?.taskIds)
      ? route.params.taskIds.map((value: unknown) => String(value || '').trim()).filter(Boolean)
      : [];
    const singleTaskId = String(route.params?.taskId || '').trim();
    if (singleTaskId) ids.unshift(singleTaskId);
    return Array.from(new Set(ids));
  }, [route.params?.taskId, route.params?.taskIds]);
  const isTaskThread = routeTaskIds.length > 0;
  const entrySource: 'home' | 'inbox' | 'task' = useMemo(() => {
    const source = route.params?.source;
    if (source === 'home' || source === 'inbox' || source === 'task') return source;
    if (mode === 'session') return 'inbox';
    if (isTaskThread) return 'task';
    return 'home';
  }, [isTaskThread, mode, route.params?.source]);
  const useHomeChrome = entrySource === 'home';

  const [loading, setLoading] = useState(mode === 'session');
  const [messages, setMessages] = useState<UiMessage[]>([]);
  const [sending, setSending] = useState(false);
  const [input, setInput] = useState(initialPrompt);
  const [error, setError] = useState<string | null>(null);
  const [taskAttachments, setTaskAttachments] = useState<TaskAttachment[]>([]);
  const [taskAttachmentsReady, setTaskAttachmentsReady] = useState(routeTaskIds.length === 0);
  const [selectedTools, setSelectedTools] = useState<ToolTag[]>(() => parseMentionedTools(initialPrompt, routeDomain));

  const [toolsOpen, setToolsOpen] = useState(false);
  const [deferredToolsPicker, setDeferredToolsPicker] = useState<DeferredToolsPicker | null>(null);
  const [toolQuery, setToolQuery] = useState('');
  const [domainPickerOpen, setDomainPickerOpen] = useState(false);
  const [taskPickerOpen, setTaskPickerOpen] = useState(false);
  const [taskPickerQuery, setTaskPickerQuery] = useState('');
  const [taskPickerDraftIds, setTaskPickerDraftIds] = useState<string[]>([]);
  const [artifactsOpen, setArtifactsOpen] = useState(false);
  const [businessOpen, setBusinessOpen] = useState(false);
  const [openArtifact, setOpenArtifact] = useState<ParsedArtifact | null>(null);
  const [streamNowMs, setStreamNowMs] = useState<number>(() => Date.now());
  const artifactDrawerMinHeight = Math.round(windowHeight * 0.75);
  const artifactDrawerMaxHeight = Math.round(windowHeight * 0.85);
  const artifactDrawerHeight = useRef(new Animated.Value(artifactDrawerMinHeight)).current;
  const artifactDrawerStartHeight = useRef(artifactDrawerMinHeight);

  const sessionTitle = useMemo(() => {
    const title = String(route.params?.title || '').trim();
    if (title) return title;
    if (isTaskThread) return 'Task chat';
    return mode === 'new' ? 'Chat' : 'Workspace chat';
  }, [isTaskThread, mode, route.params?.title]);
  const monthKey = useMemo(() => monthScopeKey(monthScope), [monthScope]);
  const monthTitle = useMemo(() => formatMonthScopeTitle(monthScope), [monthScope]);
  const routeDomainLabel = useMemo(() => formatOpsDomainLabel(routeDomain), [routeDomain]);
  const domainOptions = useMemo(
    () =>
      availableWorkspaces
        .filter((domain) => domain !== routeDomain)
        .map((domain) => ({
          value: domain,
          label: formatOpsDomainLabel(domain),
          preview: Boolean(getWorkspace(domain)?.is_preview),
        })),
    [availableWorkspaces, getWorkspace, routeDomain]
  );
  const activeProfileName = useMemo(
    () => profiles.find((profile) => profile.id === selectedProfileId)?.name || 'All businesses',
    [profiles, selectedProfileId]
  );
  const activeProfile = useMemo(
    () => profiles.find((profile) => profile.id === selectedProfileId) || null,
    [profiles, selectedProfileId]
  );
  const governModeEnabled = useMemo(() => isGovernModeEnabled(activeProfile), [activeProfile]);
  const toolsIntended = useMemo(() => {
    if (routeDomain !== 'growth') return toolsIntendedForDomain(routeDomain);
    const tools: ToolTag[] = ['notion'];
    if (isWorkerAccessible('growth_radar')) tools.push('growth_radar');
    if (isWorkerAccessible('market_simulation')) tools.push('growth_experiment');
    if (isWorkerAccessible('growth_worker')) tools.push('growth_apply_lead');
    return tools;
  }, [isWorkerAccessible, routeDomain]);
  const allowedToolSet = useMemo(() => new Set<ToolTag>(toolsIntended.map(canonicalizeToolTag)), [toolsIntended]);
  const starterPrompts = useMemo(() => starterPromptsForDomain(routeDomain), [routeDomain]);
  const showInlineNewChatComposer = mode === 'new' && messages.length === 0 && !isTaskThread;
  const messageBlockStyle = useMemo(
    () => ({
      minHeight: compactUi ? 88 : 101.5,
      paddingHorizontal: compactUi ? spacing.md : 24,
      paddingTop: compactUi ? spacing.lg : 24,
      paddingBottom: compactUi ? spacing.lg : 24,
    }),
    [compactUi]
  );

  const {
    allTasks: taskPickerAllTasks,
    loading: taskPickerLoading,
    error: taskPickerError,
    refresh: refreshTaskPicker,
  } = useMobileOpsTasks({
    opsDomain: routeDomain,
    selectedProfileId,
    profilesLoading,
    viewMode: 'list',
    monthScope,
    enabled: taskPickerOpen,
  });
  const assistantMessageBlockStyle = useMemo(
    () => ({
      minHeight: compactUi ? 136 : 160,
    }),
    [compactUi]
  );
  const taskPickerAvailableTasks = useMemo(() => {
    const monthScoped =
      routeDomain === 'engineering'
        ? taskPickerAllTasks.filter((task) => matchesTaskMonthScope(task, monthScope))
        : taskPickerAllTasks;
    return sortTaskPickerTasks(monthScoped, routeDomain);
  }, [monthScope, routeDomain, taskPickerAllTasks]);
  const taskPickerVisibleTasks = useMemo(() => {
    const query = taskPickerQuery.trim().toLowerCase();
    if (!query) return taskPickerAvailableTasks;
    return taskPickerAvailableTasks.filter((task) => {
      const haystack = [
        task.summary,
        task.task_type,
        formatTaskStatusLabel(task, routeDomain),
        task.created_at || '',
      ]
        .join(' ')
        .toLowerCase();
      return haystack.includes(query);
    });
  }, [routeDomain, taskPickerAvailableTasks, taskPickerQuery]);
  const taskPickerTaskMap = useMemo(
    () => new Map(taskPickerAvailableTasks.map((task) => [String(task.id), task])),
    [taskPickerAvailableTasks]
  );
  const effectivePinnedAttachments = useMemo(
    () => (taskAttachmentsReady ? taskAttachments : buildFallbackTaskAttachments(routeTaskIds)),
    [routeTaskIds, taskAttachments, taskAttachmentsReady]
  );
  const threadContentStyle = useMemo(
    () => ({
      paddingHorizontal: horizontalPad,
      paddingTop: showInlineNewChatComposer ? spacing.lg : spacing.xs,
      paddingBottom: showInlineNewChatComposer ? mobileMetrics.bottomTabsHeight + spacing.xxl : effectivePinnedAttachments.length > 0 ? 294 : 214,
    }),
    [effectivePinnedAttachments.length, horizontalPad, showInlineNewChatComposer]
  );
  const pinnedTaskIds = useMemo(
    () => effectivePinnedAttachments.map((attachment) => String(attachment.id)),
    [effectivePinnedAttachments]
  );
  const markdownStyles = useMemo(
    () => ({
      body: {
        color: colors.foreground,
        fontSize: compactUi ? 15 : 16,
        lineHeight: compactUi ? 24 : 26,
        letterSpacing: -0.08,
      },
      heading1: { color: colors.foreground, fontSize: compactUi ? 21 : 24, lineHeight: compactUi ? 29 : 32, fontWeight: '700' as const },
      heading2: { color: colors.foreground, fontSize: compactUi ? 19 : 21, lineHeight: compactUi ? 27 : 30, fontWeight: '700' as const },
      heading3: { color: colors.foreground, fontSize: compactUi ? 17 : 18, lineHeight: compactUi ? 24 : 26, fontWeight: '700' as const },
      paragraph: { color: colors.foreground, fontSize: compactUi ? 15 : 16, lineHeight: compactUi ? 24 : 26, letterSpacing: -0.08 },
      bullet_list: { marginTop: 4, marginBottom: 8 },
      ordered_list: { marginTop: 4, marginBottom: 8 },
      list_item: { color: colors.foreground, fontSize: compactUi ? 15 : 16, lineHeight: compactUi ? 22 : 24 },
      strong: { color: colors.foreground, fontWeight: '700' as const },
      em: { color: colors.foreground },
      blockquote: {
        borderLeftWidth: 3,
        borderLeftColor: colors.border,
        color: colors.mutedForeground,
        paddingLeft: 10,
        marginVertical: 6,
      },
      code_inline: {
        backgroundColor: colors.secondary,
        color: colors.foreground,
        borderRadius: 8,
        paddingHorizontal: 6,
        paddingVertical: 2,
      },
      code_block: {
        backgroundColor: colors.secondary,
        borderColor: colors.border,
        borderWidth: 1,
        borderRadius: 12,
        padding: compactUi ? 8 : 10,
        color: colors.foreground,
      },
      fence: {
        backgroundColor: colors.secondary,
        borderColor: colors.border,
        borderWidth: 1,
        borderRadius: 12,
        padding: compactUi ? 8 : 10,
        color: colors.foreground,
      },
      hr: {
        backgroundColor: colors.border,
        height: 1,
        marginVertical: 10,
      },
      table: {
        borderWidth: 1,
        borderColor: colors.border,
        width: '100%' as const,
        alignSelf: 'stretch' as const,
      },
      th: {
        borderWidth: 1,
        borderColor: colors.border,
        backgroundColor: colors.secondary,
        color: colors.foreground,
        paddingHorizontal: compactUi ? 4 : 6,
        paddingVertical: compactUi ? 3 : 4,
      },
      td: {
        borderWidth: 1,
        borderColor: colors.border,
        color: colors.foreground,
        paddingHorizontal: compactUi ? 4 : 6,
        paddingVertical: compactUi ? 3 : 4,
      },
    }),
    [compactUi]
  );

  const openDeferredToolsPicker = useCallback((picker: DeferredToolsPicker) => {
    setDeferredToolsPicker(picker);
    setToolsOpen(false);
  }, []);

  const openTaskPicker = useCallback(() => {
    setTaskPickerQuery('');
    setTaskPickerDraftIds(pinnedTaskIds);
    openDeferredToolsPicker('tasks');
  }, [openDeferredToolsPicker, pinnedTaskIds]);

  const applyTaskPickerSelection = useCallback(() => {
    const next = new Map<string, TaskAttachment>();
    for (const attachment of effectivePinnedAttachments) {
      if (!taskPickerTaskMap.has(String(attachment.id))) {
        next.set(String(attachment.id), attachment);
      }
    }

    for (const taskId of taskPickerDraftIds) {
      const task = taskPickerTaskMap.get(taskId);
      if (!task) continue;
      next.set(taskId, toTaskAttachment(task));
    }

    setTaskAttachments(Array.from(next.values()));
    setTaskAttachmentsReady(true);
    setTaskPickerOpen(false);
  }, [effectivePinnedAttachments, taskPickerDraftIds, taskPickerTaskMap]);

  const removePinnedTask = useCallback((attachmentId: string) => {
    setTaskAttachments((prev) => prev.filter((attachment) => String(attachment.id) !== attachmentId));
    setTaskAttachmentsReady(true);
  }, []);

  const openDeferredPickerAfterToolsClose = useCallback(() => {
    if (!deferredToolsPicker) return;
    const picker = deferredToolsPicker;
    setDeferredToolsPicker(null);
    if (picker === 'domain') {
      setDomainPickerOpen(true);
      return;
    }
    setTaskPickerOpen(true);
  }, [deferredToolsPicker]);

  useEffect(() => {
    if (toolsOpen || !deferredToolsPicker) return undefined;
    const timer = setTimeout(openDeferredPickerAfterToolsClose, Platform.OS === 'ios' ? 350 : 0);
    return () => clearTimeout(timer);
  }, [deferredToolsPicker, openDeferredPickerAfterToolsClose, toolsOpen]);

  useEffect(() => {
    const allowed = new Set<ToolTag>(toolsIntended);
    setSelectedTools((prev) => prev.filter((tool) => allowed.has(canonicalizeToolTag(tool))));
  }, [toolsIntended]);

  useEffect(() => {
    let cancelled = false;
    const run = async () => {
      if (routeTaskIds.length === 0) {
        setTaskAttachments([]);
        setTaskAttachmentsReady(true);
        return;
      }

      setTaskAttachmentsReady(false);

      try {
        const loaded: Task[] = [];
        for (const rawId of routeTaskIds) {
          const entity = parseMobileEntityId(rawId);
          if (!entity.id) continue;

          try {
            if (fixturesEnabled && entity.kind === 'task') {
              const fixture = getFixtureChatSessions(routeDomain)
                .flatMap((session) => session.messages)
                .find((message) => String(message.id || '') === entity.id);
              if (fixture) {
                loaded.push({
                  id: entity.id,
                  summary: fixture.content || 'Task',
                  status: 'pending',
                  task_type: 'task',
                  confidence_score: null,
                } as Task);
                continue;
              }
            }

            if (entity.kind === 'task') {
              // eslint-disable-next-line no-await-in-loop
              loaded.push(await fetchTaskById(entity.id));
            } else if (entity.kind === 'growth-signal') {
              // eslint-disable-next-line no-await-in-loop
              const signal = await getGrowthSignal(entity.id);
              loaded.push(mapGrowthBoardCardToTask(mapSignalToGrowthBoardCard(signal)));
            } else if (entity.kind === 'growth-lead') {
              // eslint-disable-next-line no-await-in-loop
              const lead = await getGrowthLead(entity.id);
              loaded.push(mapGrowthBoardCardToTask(mapLeadToGrowthBoardCard(lead)));
            }
          } catch {
            // keep loading other attachments if one fails
          }
        }

        if (cancelled) return;
        setTaskAttachments(loaded.map(toTaskAttachment));
        setTaskAttachmentsReady(true);
      } catch {
        if (!cancelled) {
          setTaskAttachments([]);
          setTaskAttachmentsReady(true);
        }
      }
    };
    void run();
    return () => {
      cancelled = true;
    };
  }, [routeDomain, routeTaskIds]);

  useEffect(() => {
    let mounted = true;
    (async () => {
      if (mode !== 'session') {
        setMessages([]);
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

  useEffect(() => {
    if (!sending) return;
    const id = setInterval(() => setStreamNowMs(Date.now()), 500);
    return () => clearInterval(id);
  }, [sending]);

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
    if (!text || sending || sendInFlightRef.current) return;
    const latestUserMessage = [...messages].reverse().find((msg) => msg.role === 'user');
    if (
      latestUserMessage &&
      latestUserMessage.content.trim() === text &&
      Number.isFinite(Date.parse(latestUserMessage.createdAt)) &&
      Date.now() - Date.parse(latestUserMessage.createdAt) < 1800
    ) {
      return;
    }
    if (routeDomain === 'engineering' && !selectedProfileId) {
      setError('Select a business profile before starting engineering chat.');
      return;
    }

    sendInFlightRef.current = true;
    setSending(true);
    setError(null);
    setInput('');

    const now = new Date().toISOString();
    const userMsg: UiMessage = { id: makeId('user'), role: 'user', content: text, createdAt: now };
    const assistantId = makeId('assistant');
    const assistantShell: UiMessage = {
      id: assistantId,
      role: 'assistant',
      content: '',
      createdAt: now,
    };

    setMessages((cur) => {
      const next = [...cur, userMsg, assistantShell];
      void persistMessages(next);
      return next;
    });

    const updateAssistant = (mutate: (msg: UiMessage) => UiMessage) => {
      setMessages((cur) => {
        const next = cur.map((m) => (m.id === assistantId ? mutate(m) : m));
        void persistMessages(next);
        return next;
      });
    };

    let assistantHasSubstantiveOutput = false;
    try {
      if (fixturesEnabled) {
        const canned = `Fixture reply (${routeDomain}): captured "${text.slice(0, 120)}".`;
        await new Promise((r) => setTimeout(r, 120));
        updateAssistant((msg) => {
          return { ...msg, content: canned, activity: undefined, reasoning: undefined, toolCalls: undefined };
        });
        requestAnimationFrame(() => scrollRef.current?.scrollToEnd({ animated: true }));
        return;
      }

      const mentionedTools = parseMentionedTools(text, routeDomain).filter(
        (tool) => allowedToolSet.has(canonicalizeToolTag(tool))
      );
      const effectiveToolsIntended = Array.from(new Set<ToolTag>([
        ...toolsIntended.map(canonicalizeToolTag),
        ...selectedTools.map(canonicalizeToolTag),
        ...mentionedTools.map(canonicalizeToolTag),
      ]));
      const effectiveAttachments = effectivePinnedAttachments;
      const effectiveTaskIds = effectiveAttachments.map((attachment) => attachment.id);
      const pinnedContextForRequest = buildPinnedContextSystemMessage([
        ...effectiveAttachments,
        ...effectiveToolsIntended.map((tool) => toToolPinnedAttachment(tool)),
      ]);

      const payloadMessages: SimpleChatMessage[] = [...messages, userMsg]
        .filter((m) => !(m.role === 'system' && isPinnedContextMessage(m.content)))
        .map((m) => ({
        role: m.role,
        content: m.content,
      }));
      if (pinnedContextForRequest) payloadMessages.unshift(pinnedContextForRequest);

      let streamed = '';
      let reasoning = '';
      let reasoningStartedAt = '';
      let reasoningDurationMs: number | undefined;
      let activity = '';
      let activityStartedAt = new Date().toISOString();
      const streamTools = new Map<string, UiToolCall>();
      const streamArtifacts = new Map<string, ParsedArtifact>();
      let activeStreamArtifactIdentifier: string | undefined;
      const syncAssistant = () => {
        const parsed = parseArtifactsFromText(streamed);
        const mergedArtifacts = mergeArtifactsFromSources(parsed.artifacts, Array.from(streamArtifacts.values()));
        updateAssistant((msg) => ({
          ...msg,
          content: parsed.visibleText || streamed,
          artifacts: mergedArtifacts.length > 0 ? mergedArtifacts : undefined,
          reasoning: reasoning.trim() ? reasoning : undefined,
          reasoningStartedAt: reasoningStartedAt || undefined,
          reasoningDurationMs,
          activity: activity || undefined,
          activityStartedAt: activity ? activityStartedAt : undefined,
          toolCalls: streamTools.size > 0 ? Array.from(streamTools.values()) : undefined,
        }));
      };

      const requestPayload = {
        mode: 'chat' as const,
        messages: payloadMessages,
        context: {
          domain: toWorkspaceTag(routeDomain),
          opsWorkspace: toWorkspaceTag(routeDomain),
          opsDomain: toWorkspaceTag(routeDomain),
          platform: 'mobile',
          modeContext: isTaskThread ? 'task_thread' : 'chat_thread',
          threadType: isTaskThread ? (effectiveTaskIds.length > 1 ? 'task_list_thread' : 'task_thread') : 'workspace_thread',
          sessionId,
          business_profile_id: selectedProfileId || undefined,
          businessProfileId: selectedProfileId || undefined,
          business_profile_name: activeProfileName,
          month_key: monthKey,
          monthKey,
          task_id: effectiveTaskIds.length === 1 ? effectiveTaskIds[0] : undefined,
          task_ids: effectiveTaskIds.length > 0 ? effectiveTaskIds : undefined,
          tools_intended: effectiveToolsIntended,
          toolsIntended: effectiveToolsIntended,
        },
      };

      await simpleChatStream({
        request: requestPayload,
        onChunk: (chunk) => {
          const chunkText = String(chunk || '');
          if (chunkText.trim()) assistantHasSubstantiveOutput = true;

          streamed = appendStreamChunk(streamed, chunkText);
          syncAssistant();
        },
        onEvent: (event) => {
          const type = String(event?.type || '').trim().toLowerCase();
          if (!type) return;

          if (type === 'reasoning_start') {
            if (!reasoningStartedAt) reasoningStartedAt = new Date().toISOString();
            if (!activity) activity = 'Reasoning';
            reasoningDurationMs = undefined;
            syncAssistant();
            return;
          }
          if (type === 'reasoning_delta') {
            const delta = String(event?.reasoning || event?.data?.reasoning || '');
            if (delta) {
              reasoning = appendStreamChunk(reasoning, delta);
              if (delta.trim()) assistantHasSubstantiveOutput = true;
            }
            if (!reasoningStartedAt) reasoningStartedAt = new Date().toISOString();
            syncAssistant();
            return;
          }
          if (type === 'reasoning_done') {
            if (reasoningStartedAt) {
              const startedAtMs = Date.parse(reasoningStartedAt);
              if (Number.isFinite(startedAtMs)) {
                reasoningDurationMs = Math.max(0, Date.now() - startedAtMs);
              }
            }
            syncAssistant();
            return;
          }
          if (type === 'phase') {
            activity = formatPhaseLabel(String(event?.phase || event?.data?.phase || '')) || 'Processing';
            activityStartedAt = new Date().toISOString();
            syncAssistant();
            return;
          }
          if (type.startsWith('tool_')) {
            const toolId = toolCallIdFromEvent(event);
            const status: UiToolCall['status'] = type.includes('error')
              ? 'error'
              : type.includes('complete') || type.includes('result')
                ? 'completed'
                : 'running';
            const existing = streamTools.get(toolId);
            streamTools.set(toolId, {
              id: toolId,
              name: toolNameFromEvent(event),
              status,
              detail: toolDetailFromEvent(event) || existing?.detail,
            });
            activity = `Using ${toolNameFromEvent(event)}`;
            activityStartedAt = new Date().toISOString();
            syncAssistant();
            return;
          }
          if (type.startsWith('artifact_')) {
            assistantHasSubstantiveOutput = true;
            const updatedIdentifier = upsertStreamArtifact(streamArtifacts, event, activeStreamArtifactIdentifier);
            if (updatedIdentifier) activeStreamArtifactIdentifier = updatedIdentifier;
            activity = type === 'artifact_complete' ? 'Finalizing' : 'Generating Artifact';
            activityStartedAt = new Date().toISOString();
            syncAssistant();
            return;
          }
          if (type === 'agent_input_request') {
            const note = String(event?.message || event?.content || 'Agent requested additional input.');
            if (note.trim()) {
              streamed = streamed ? `${streamed}\n\n${note}` : note;
              assistantHasSubstantiveOutput = true;
            }
            activity = 'Waiting For Input';
            activityStartedAt = new Date().toISOString();
            syncAssistant();
            return;
          }
          if (type === 'agent_input_resolved') {
            activity = 'Resuming';
            activityStartedAt = new Date().toISOString();
            syncAssistant();
          }
        },
        onDone: () => {
          if (!reasoningDurationMs && reasoningStartedAt) {
            const startedAtMs = Date.parse(reasoningStartedAt);
            if (Number.isFinite(startedAtMs)) {
              reasoningDurationMs = Math.max(0, Date.now() - startedAtMs);
            }
          }
          activity = '';
          syncAssistant();
        },
        onError: (e) => {
          throw new Error(e);
        },
      });

      requestAnimationFrame(() => scrollRef.current?.scrollToEnd({ animated: true }));
    } catch (err: any) {
      setError(err?.message || 'Failed to send');
      setMessages((cur) => {
        const hasAssistantOutput = assistantHasSubstantiveOutput || cur.some(
          (m) =>
            m.id === assistantId &&
            (Boolean(String(m.content || '').trim()) ||
              Boolean(String(m.reasoning || '').trim()) ||
              Boolean(Array.isArray(m.artifacts) && m.artifacts.length > 0))
        );
        const next = hasAssistantOutput
          ? cur
          : cur.filter((m) => m.id !== assistantId && m.id !== userMsg.id);
        void persistMessages(next);
        return next;
      });
      setInput(text);
    } finally {
      setSending(false);
      sendInFlightRef.current = false;
    }
  }, [
    activeProfileName,
    input,
    isTaskThread,
    messages,
    monthKey,
    persistMessages,
    routeTaskIds,
    routeDomain,
    selectedProfileId,
    selectedTools,
    sending,
    sessionId,
    effectivePinnedAttachments,
    allowedToolSet,
    toolsIntended,
  ]);

  const toolItems = useMemo(() => {
    let items: ToolItem[] = [
      {
        id: 'developer',
        name: 'Developer Worker',
        handle: '@developer',
        tag: 'developer_worker',
        desc: 'Attach terminal/files runtime',
        icon: 'chevron-right',
      },
      {
        id: 'notion',
        name: 'Notion',
        handle: '@notion',
        tag: 'notion',
        desc: 'Docs and databases',
        icon: 'link',
      },
      {
        id: 'google-workspace',
        name: 'Google Workspace',
        handle: '@google',
        tag: 'google_workspace',
        desc: 'Gmail, Calendar, Sheets and Docs',
        icon: 'link',
      },
    ];
    if (routeDomain === 'engineering') {
      items.push(
        {
          id: 'github',
          name: 'GitHub',
          handle: '@github',
          tag: 'github',
          desc: 'Repos and pull requests',
          icon: 'link',
        },
        {
          id: 'linear',
          name: 'Linear',
          handle: '@linear',
          tag: 'linear',
          desc: 'Issues and workflow',
          icon: 'link',
        }
      );
    }
    if (routeDomain === 'finance') {
      items.push({
        id: 'accounting',
        name: 'Accounting',
        handle: '@accounting',
        tag: 'accounting',
        desc: 'Use connected accounting integration context',
        icon: 'file-text',
      });
    }
    if (routeDomain === 'legal') {
      items.push({
        id: 'companies-house',
        name: 'Companies House',
        handle: '@companies-house',
        tag: 'companies_house',
        desc: 'Prepare statutory filings and register checks',
        icon: 'file-text',
      });
    }
    if (routeDomain === 'growth') {
      items.push(
        {
          id: 'growth-radar',
          name: 'Growth Radar',
          handle: '@radar',
          tag: 'growth_radar',
          desc: 'Capture and triage buying signals',
          icon: 'refresh-cw',
        },
        {
          id: 'growth-experiment',
          name: 'Growth Experiment',
          handle: '@experiment',
          tag: 'growth_experiment',
          desc: 'Run messaging simulation',
          icon: 'refresh-cw',
        },
        {
          id: 'growth-lead',
          name: 'Apply Lead',
          handle: '@lead',
          tag: 'growth_apply_lead',
          desc: 'Apply context to a selected lead',
          icon: 'refresh-cw',
        }
      );
    }
    items = items.filter((item) => allowedToolSet.has(canonicalizeToolTag(item.tag)));
    const query = toolQuery.trim().toLowerCase();
    if (!query) return items;
    return items.filter((item) => `${item.name} ${item.handle} ${item.desc}`.toLowerCase().includes(query));
  }, [allowedToolSet, routeDomain, toolQuery]);

  useEffect(() => {
    if (!useHomeChrome || availableWorkspaces.length === 0) return;
    if (isWorkspaceAccessible(routeDomain)) return;
    navigation.replace('ChatThreadNew', { opsWorkspace: defaultWorkspace, opsDomain: defaultWorkspace, source: 'inbox' });
  }, [availableWorkspaces.length, defaultWorkspace, isWorkspaceAccessible, navigation, routeDomain, useHomeChrome]);

  const handlePrimaryModeChange = useCallback(
    (next: PrimaryMode) => {
      if (next === 'govern' && governModeEnabled) {
        navigation.navigate('Main', { screen: 'Home', params: { opsWorkspace: routeDomain, opsDomain: routeDomain } });
      }
    },
    [governModeEnabled, navigation, routeDomain]
  );

  const showHistoryShortcut = !isTaskThread && entrySource === 'inbox';
  const openChatHistory = useCallback(() => {
    navigation.navigate('Main', { screen: 'Inbox', params: { opsWorkspace: routeDomain, opsDomain: routeDomain } });
  }, [navigation, routeDomain]);
  const handleBackPress = useCallback(() => {
    if (showHistoryShortcut) {
      openChatHistory();
      return;
    }
    if (!navigation.canGoBack()) {
      navigation.replace('ChatThreadNew', { opsWorkspace: routeDomain, opsDomain: routeDomain, source: 'inbox' });
      return;
    }
    navigation.goBack();
  }, [navigation, openChatHistory, routeDomain, showHistoryShortcut]);

  const switchDomainToNewChat = useCallback(
    async (nextDomain: OpsDomain) => {
      await setOpsWorkspace(nextDomain);
      setDomainPickerOpen(false);
      setToolsOpen(false);
      navigation.replace('ChatThreadNew', { opsWorkspace: nextDomain, opsDomain: nextDomain, source: 'inbox' });
    },
    [navigation, setOpsWorkspace]
  );

  const bottomTabsActive: BottomTabKey = governModeEnabled
    ? entrySource === 'inbox'
      ? 'inbox'
      : 'home'
    : 'inbox';

  const navigateTab = useCallback(
    (tab: BottomTabKey) => {
      const screen = tab === 'home' ? 'Home' : tab === 'inbox' ? 'Inbox' : tab === 'live' ? 'Live' : 'More';
      if (screen === 'More') {
        navigation.navigate('Main', {
          screen: 'More',
          params: { screen: 'MoreHome', params: { opsWorkspace: routeDomain, opsDomain: routeDomain } },
        });
        return;
      }
      navigation.navigate('Main', { screen, params: { opsWorkspace: routeDomain, opsDomain: routeDomain } });
    },
    [navigation, routeDomain]
  );

  const allArtifacts = useMemo(() => {
    const rows = new Map<string, ParsedArtifact & { key: string }>();
    for (const msg of messages) {
      if (!Array.isArray(msg.artifacts) || msg.artifacts.length === 0) continue;
      for (let i = 0; i < msg.artifacts.length; i += 1) {
        const artifact = msg.artifacts[i];
        if (!isRenderableArtifact(artifact)) continue;
        const id = String(artifact.identifier || '').trim().toLowerCase();
        const title = String(artifact.title || '').trim().toLowerCase();
        const content = String(artifact.content || '').trim();
        const isGeneratedPlaceholder =
          content.length === 0 &&
          (id === 'generated-artifact' || title === '' || title === 'generated artifact');
        if (isGeneratedPlaceholder) continue;

        const dedupeKey = content
          ? `${String(artifact.type || 'text/markdown')}|${content}`
          : `${String(artifact.identifier || artifact.title || 'generated-artifact')}|${String(artifact.type || 'text/markdown')}`;
        rows.set(dedupeKey, {
          ...artifact,
          key: `${msg.id}-${artifact.identifier || artifact.title || i}`,
        });
      }
    }
    return Array.from(rows.values());
  }, [messages]);

  const clampArtifactDrawerHeight = useCallback(
    (value: number) => Math.max(artifactDrawerMinHeight, Math.min(artifactDrawerMaxHeight, value)),
    [artifactDrawerMaxHeight, artifactDrawerMinHeight]
  );

  const snapArtifactDrawer = useCallback(
    (target: number) => {
      Animated.spring(artifactDrawerHeight, {
        toValue: clampArtifactDrawerHeight(target),
        damping: 22,
        stiffness: 240,
        mass: 0.9,
        useNativeDriver: false,
      }).start();
    },
    [artifactDrawerHeight, clampArtifactDrawerHeight]
  );

  const artifactDrawerPanResponder = useMemo(
    () =>
      PanResponder.create({
        onStartShouldSetPanResponder: () => true,
        onMoveShouldSetPanResponder: (_, gestureState) => Math.abs(gestureState.dy) > 2,
        onPanResponderGrant: () => {
          artifactDrawerHeight.stopAnimation((value) => {
            artifactDrawerStartHeight.current = value;
          });
        },
        onPanResponderMove: (_, gestureState) => {
          const next = clampArtifactDrawerHeight(artifactDrawerStartHeight.current - gestureState.dy);
          artifactDrawerHeight.setValue(next);
        },
        onPanResponderRelease: (_, gestureState) => {
          const current = clampArtifactDrawerHeight(artifactDrawerStartHeight.current - gestureState.dy);
          const midpoint = (artifactDrawerMinHeight + artifactDrawerMaxHeight) / 2;
          snapArtifactDrawer(current >= midpoint ? artifactDrawerMaxHeight : artifactDrawerMinHeight);
        },
        onPanResponderTerminate: () => {
          artifactDrawerHeight.stopAnimation((value) => {
            const midpoint = (artifactDrawerMinHeight + artifactDrawerMaxHeight) / 2;
            snapArtifactDrawer(value >= midpoint ? artifactDrawerMaxHeight : artifactDrawerMinHeight);
          });
        },
      }),
    [
      artifactDrawerHeight,
      artifactDrawerMaxHeight,
      artifactDrawerMinHeight,
      clampArtifactDrawerHeight,
      snapArtifactDrawer,
    ]
  );

  useEffect(() => {
    if (!openArtifact) return;
    artifactDrawerHeight.setValue(artifactDrawerMinHeight);
    artifactDrawerStartHeight.current = artifactDrawerMinHeight;
  }, [artifactDrawerHeight, artifactDrawerMinHeight, openArtifact]);

  const ScreenShell = showInlineNewChatComposer ? View : SafeAreaView;

  return (
    <ScreenShell style={[styles.safe, showInlineNewChatComposer ? { paddingTop: safeAreaInsets.top } : null]}>
      <View style={styles.root}>
        <View style={styles.headerShell}>
          {showInlineNewChatComposer ? (
            <View style={styles.inlineWorkspaceHeader}>
              <TouchableOpacity
                style={styles.inlineMenuButton}
                onPress={openChatHistory}
                accessibilityLabel="Open chat and notification history"
              >
                <Icon name="menu" size={18} color={colors.foreground} />
              </TouchableOpacity>

              {governModeEnabled ? (
                <View style={styles.inlineWorkspaceModeSlot}>
                  <MobileSegmentedControl<PrimaryMode>
                    value="chat"
                    onChange={handlePrimaryModeChange}
                    compact
                    style={styles.inlineWorkspaceModeControl}
                    items={[
                      {
                        value: 'chat',
                        label: 'Chat',
                        icon: <Icon name="message-square-text" size={16} color={colors.foreground} />,
                        iconOnly: true,
                      },
                      {
                        value: 'govern',
                        label: 'Govern',
                        icon: <Icon name="settings" size={16} color={colors.mutedForeground} />,
                        iconOnly: true,
                      },
                    ]}
                  />
                </View>
              ) : null}
            </View>
          ) : useHomeChrome ? (
              <View style={[styles.topBar, compactUi && styles.topBarCompact]}>
                <TouchableOpacity
                  style={[styles.headerChip, styles.headerChipCompany, compactUi && styles.headerChipCompact]}
                  onPress={() => setBusinessOpen(true)}
                >
                  <Text style={[styles.headerChipText, compactUi && styles.headerChipTextCompact]} numberOfLines={1}>
                    Workspace
                  </Text>
                  <Icon name="chevron-down" size={topChevronSize} color={colors.mutedForeground} />
                </TouchableOpacity>

                {governModeEnabled ? (
                  <View style={styles.topBarModeSlot}>
                    <MobileSegmentedControl<PrimaryMode>
                      value="chat"
                      onChange={handlePrimaryModeChange}
                      compact={compactUi}
                      style={styles.topBarModeControl}
                      items={[
                        {
                          value: 'chat',
                          label: 'Chat',
                          icon: <Icon name="message-square-text" size={toolbarIconSize} color={colors.foreground} />,
                        },
                        {
                          value: 'govern',
                          label: 'Govern',
                          icon: <Icon name="settings" size={toolbarIconSize} color={colors.mutedForeground} />,
                        },
                      ]}
                    />
                  </View>
                ) : null}
              </View>
            ) : (
              <View style={styles.header}>
                <TouchableOpacity
                  style={styles.backButton}
                  onPress={handleBackPress}
                  accessibilityLabel={showHistoryShortcut ? 'Back to inbox' : 'Back'}
                >
                  <Icon
                    name={showHistoryShortcut ? 'menu' : 'arrow-left'}
                    size={16}
                    color={colors.foreground}
                  />
                  <Text style={styles.backText}>{showHistoryShortcut ? 'Inbox' : 'Back'}</Text>
                </TouchableOpacity>

                <View style={styles.headerCenter}>
                  <Text style={styles.headerTitle} numberOfLines={1} ellipsizeMode="tail">
                    {sessionTitle}
                  </Text>
                </View>
                {governModeEnabled ? (
                  <MobileSegmentedControl<PrimaryMode>
                    value="chat"
                    onChange={handlePrimaryModeChange}
                    items={[
                      {
                        value: 'chat',
                        label: 'Chat',
                        icon: <Icon name="message-square-text" size={16} color={colors.foreground} />,
                        iconOnly: true,
                      },
                      {
                        value: 'govern',
                        label: 'Govern',
                        icon: <Icon name="settings" size={16} color={colors.mutedForeground} />,
                        iconOnly: true,
                      },
                    ]}
                    compact
                    style={styles.headerModeInline}
                  />
                ) : null}
              </View>
            )}
          {allArtifacts.length > 0 ? (
            <View style={styles.headerArtifactsRow}>
              <TouchableOpacity style={styles.headerArtifactsButton} onPress={() => setArtifactsOpen(true)}>
                <Text style={styles.headerArtifactsText} numberOfLines={1} ellipsizeMode="tail">
                  Artifacts ({allArtifacts.length})
                </Text>
              </TouchableOpacity>
            </View>
          ) : null}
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
            contentContainerStyle={threadContentStyle}
            onContentSizeChange={() => scrollRef.current?.scrollToEnd({ animated: true })}
          >
            {showInlineNewChatComposer ? (
              <View style={styles.inlineNewChatWrap}>
                <View style={[styles.composerCard, styles.inlineComposerCard]}>
                  <TouchableOpacity style={[styles.plusButton, styles.inlineComposerButton]} onPress={() => setToolsOpen(true)}>
                    <Icon name="plus" size={15} color={colors.mutedForeground} />
                  </TouchableOpacity>

                  <TextInput
                    ref={inputRef}
                    value={input}
                    onChangeText={setInput}
                    style={[styles.input, styles.inlineComposerInput]}
                    placeholder="Message Stimulir..."
                    placeholderTextColor="rgba(117,117,117,0.55)"
                    autoCorrect={false}
                    autoCapitalize="sentences"
                  />

                  <View style={styles.inlineComposerUtility}>
                    <Icon name="clock" size={14} color={colors.mutedForeground} />
                  </View>

                  <TouchableOpacity
                    style={[styles.sendButton, styles.inlineSendButton, sending && styles.sendButtonDisabled]}
                    onPress={send}
                    disabled={sending}
                  >
                    <Icon name="send" size={15} color={colors.primary} />
                  </TouchableOpacity>
                </View>

                <View style={styles.inlinePromptCluster}>
                  {starterPrompts.map((prompt: string) => (
                    <TouchableOpacity
                      key={prompt}
                      style={styles.inlinePromptChip}
                      onPress={() => {
                        setInput(prompt);
                        requestAnimationFrame(() => inputRef.current?.focus());
                      }}
                    >
                      <Text style={styles.inlinePromptText}>{prompt}</Text>
                    </TouchableOpacity>
                  ))}
                </View>
              </View>
            ) : messages.length === 0 ? (
              <View style={styles.emptyStateCard}>
                <View style={styles.emptyStateMetaRow}>
                  <View style={styles.emptyStateMetaChip}>
                    <Text style={styles.emptyStateMetaChipText}>{routeDomainLabel}</Text>
                  </View>
                  <View style={styles.emptyStateMetaChip}>
                    <Text style={styles.emptyStateMetaChipText}>{monthTitle}</Text>
                  </View>
                  {isTaskThread ? (
                    <View style={styles.emptyStateMetaChip}>
                      <Text style={styles.emptyStateMetaChipText}>
                        {effectivePinnedAttachments.length} pinned
                      </Text>
                    </View>
                  ) : null}
                </View>
                <Text style={styles.emptyStateTitle}>
                  {isTaskThread ? 'Ask about the pinned task context' : 'Start a native workspace chat'}
                </Text>
                <Text style={styles.emptyStateBody}>
                  {isTaskThread
                    ? 'Use the composer below to review the attached task context, request follow-up, or draft the next action.'
                    : `Ask Stimulir to plan, summarize, or unblock ${routeDomainLabel.toLowerCase()} work for ${monthTitle}.`}
                </Text>
                {!isTaskThread ? (
                  <View style={styles.emptyStatePromptRow}>
                    {starterPrompts.map((prompt: string) => (
                      <TouchableOpacity
                        key={prompt}
                        style={styles.emptyStatePromptChip}
                        onPress={() => {
                          setInput(prompt);
                          requestAnimationFrame(() => inputRef.current?.focus());
                        }}
                      >
                        <Text style={styles.emptyStatePromptText}>{prompt}</Text>
                      </TouchableOpacity>
                    ))}
                  </View>
                ) : null}
              </View>
            ) : null}
            {messages.map((msg, index) => {
              const who = msg.role === 'assistant' ? 'Stimulir' : msg.role === 'user' ? 'You' : 'System';
              const isAssistant = msg.role === 'assistant';
              const isStreamingAssistant = isAssistant && sending && index === messages.length - 1;
              const reasoningSeconds = typeof msg.reasoningDurationMs === 'number'
                ? Math.max(0, Math.floor(msg.reasoningDurationMs / 1000))
                : isStreamingAssistant
                  ? elapsedSeconds(msg.reasoningStartedAt, streamNowMs)
                  : undefined;
              const activitySeconds = isStreamingAssistant ? elapsedSeconds(msg.activityStartedAt, streamNowMs) : undefined;
              const normalizedActivity = String(msg.activity || '').trim().toLowerCase();
              const topStatusIsReasoning = Boolean(msg.reasoningStartedAt);
              const topStatusText = topStatusIsReasoning ? 'Reasoning' : (msg.activity || 'Processing');
              const topStatusSeconds = topStatusIsReasoning
                ? reasoningSeconds
                : isStreamingAssistant
                  ? activitySeconds
                  : undefined;
              const showTopStatus = isAssistant && (topStatusIsReasoning || isStreamingAssistant);
              const showBottomActivity =
                isStreamingAssistant &&
                topStatusIsReasoning &&
                Boolean(msg.activity) &&
                !normalizedActivity.startsWith('reasoning') &&
                normalizedActivity !== 'starting';
              const isArtifactStreaming = isStreamingAssistant && normalizedActivity.includes('artifact');
              const visibleArtifacts = Array.isArray(msg.artifacts)
                ? msg.artifacts.filter((artifact) =>
                    isRenderableArtifact(artifact, {
                      allowStreamingPlaceholder: isArtifactStreaming,
                    })
                  )
                : [];
              return (
                <View
                  key={msg.id}
                  style={[
                    styles.msgBlock,
                    messageBlockStyle,
                    isAssistant && styles.msgBlockAlt,
                    isAssistant && assistantMessageBlockStyle,
                  ]}
                >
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
                    {showTopStatus ? (
                      <View style={styles.streamStatusWrap}>
                        <View style={styles.streamStatusRow}>
                          <Icon name="chevron-right" size={13} color={colors.primary} />
                          <Icon name="zap" size={13} color={colors.primary} />
                          <Text style={styles.streamStatusText}>{topStatusText}...</Text>
                          {typeof topStatusSeconds === 'number' ? (
                            <Text style={styles.streamStatusSeconds}>
                              {topStatusSeconds}s
                            </Text>
                          ) : null}
                        </View>
                      </View>
                    ) : null}
                    {msg.content ? (
                      isAssistant ? (
                        <View style={styles.msgMarkdownWrap}>
                          <Markdown style={markdownStyles}>{msg.content}</Markdown>
                        </View>
                      ) : (
                        <Text style={styles.msgText}>{msg.content}</Text>
                      )
                    ) : msg.role === 'assistant' ? (
                      visibleArtifacts.length > 0 ? (
                        <Text style={styles.msgText}>
                          {isArtifactStreaming ? 'Generating artifact. Preview card below.' : 'Artifact ready. Open from the cards below.'}
                        </Text>
                      ) : !isStreamingAssistant ? (
                        <Text style={styles.msgText}>...</Text>
                      ) : null
                    ) : null}

                    {showBottomActivity ? (
                      <View style={styles.streamStatusWrap}>
                        <View style={styles.streamStatusRow}>
                          <Icon name={streamActivityIcon(msg.activity || '')} size={13} color={colors.primary} />
                          <Text style={styles.streamStatusText}>{msg.activity}...</Text>
                          {typeof activitySeconds === 'number' ? (
                            <Text style={styles.streamStatusSeconds}>{activitySeconds}s</Text>
                          ) : null}
                        </View>
                      </View>
                    ) : null}
                    {Array.isArray(msg.toolCalls) && msg.toolCalls.length > 0 ? (
                      <View style={styles.toolCallsWrap}>
                        {msg.toolCalls.map((tool) => (
                          <View key={`${msg.id}-${tool.id}`} style={styles.toolCallItem}>
                            <Icon
                              name={tool.status === 'error' ? 'x' : tool.status === 'completed' ? 'check' : 'refresh-cw'}
                              size={11}
                              color={tool.status === 'error' ? colors.destructive : tool.status === 'completed' ? '#008236' : colors.mutedForeground}
                            />
                            <Text style={styles.toolCallName}>{tool.name}</Text>
                            <Text style={styles.toolCallStatus}>{tool.status}</Text>
                          </View>
                        ))}
                      </View>
                    ) : null}

                    {visibleArtifacts.length > 0 ? (
                      <View style={styles.inlineArtifacts}>
                        {visibleArtifacts.map((artifact, idx) => (
                          isFinanceArtifact(artifact) ? (
                            <TouchableOpacity
                              key={`${msg.id}-${artifact.identifier}-${idx}`}
                              style={styles.inlineFinanceArtifactCard}
                              onPress={() => setOpenArtifact(artifact)}
                              activeOpacity={0.92}
                            >
                              <FinanceArtifactPanel artifact={artifact} compact />
                            </TouchableOpacity>
                          ) : isGridArtifact(artifact) ? (
                            <TouchableOpacity
                              key={`${msg.id}-${artifact.identifier}-${idx}`}
                              style={styles.inlineFinanceArtifactCard}
                              onPress={() => setOpenArtifact(artifact)}
                              activeOpacity={0.92}
                            >
                              <GridArtifactPanel artifact={artifact} compact />
                            </TouchableOpacity>
                          ) : (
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
                                  {String(artifact.title || artifact.identifier || 'Generated artifact')}
                                </Text>
                                <Text style={styles.inlineArtifactMeta} numberOfLines={1}>
                                  {String(artifact.type || 'text/markdown')}
                                </Text>
                              </View>
                            </TouchableOpacity>
                          )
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

        <BusinessSheet
          visible={businessOpen}
          profiles={profiles}
          selectedProfileId={selectedProfileId}
          compact={compactUi}
          short={shortHeight}
          onSelectProfile={(id) => {
            void setSelectedProfileId(id);
            setBusinessOpen(false);
            navigation.replace('ChatThreadNew', { opsWorkspace: routeDomain, opsDomain: routeDomain, source: 'inbox' });
          }}
          onClose={() => setBusinessOpen(false)}
        />

        <KeyboardAvoidingView
          style={styles.bottomDock}
          behavior={Platform.OS === 'ios' ? 'padding' : undefined}
          keyboardVerticalOffset={0}
        >
          {showInlineNewChatComposer ? null : (
            <View style={styles.composerWrap}>
              {effectivePinnedAttachments.length > 0 ? (
                <View style={styles.pinnedContextBlock}>
                  <View style={styles.pinnedContextHeader}>
                    <Text style={styles.pinnedContextTitle}>Pinned task context</Text>
                    <Text style={styles.pinnedContextMeta}>{effectivePinnedAttachments.length} selected</Text>
                  </View>
                  <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.pinnedContextRow}>
                    {effectivePinnedAttachments.map((attachment) => (
                      <PinnedTaskContextCard
                        key={attachment.id}
                        attachment={attachment}
                        routeDomain={routeDomain}
                        onRemove={() => removePinnedTask(String(attachment.id))}
                      />
                    ))}
                  </ScrollView>
                </View>
              ) : null}
              <View style={styles.composerCard}>
                <TouchableOpacity style={styles.plusButton} onPress={() => setToolsOpen(true)}>
                  <Icon name="plus" size={16} color={colors.foreground} />
                </TouchableOpacity>

                <TextInput
                  ref={inputRef}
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
          )}

          <MobileBottomTabs active={bottomTabsActive} onNavigate={navigateTab} showHome={governModeEnabled} />
        </KeyboardAvoidingView>

        <Modal
          visible={toolsOpen}
          transparent
          animationType="fade"
          onDismiss={openDeferredPickerAfterToolsClose}
          onRequestClose={() => setToolsOpen(false)}
        >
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
                placeholder="Search tools or context (e.g. task, developer, google, notion, accounting)"
                placeholderTextColor="rgba(2,8,23,0.5)"
              />

              <View style={styles.attachmentRow}>
                <AttachmentButton label="Camera" disabled />
                <AttachmentButton label="Photos" />
                <AttachmentButton label="Files" />
              </View>

              <ScrollView contentContainerStyle={styles.toolsList}>
                {domainOptions.length > 0 ? (
                  <TouchableOpacity
                    style={styles.toolRow}
                    onPress={() => openDeferredToolsPicker('domain')}
                  >
                    <View style={styles.toolIconWrap}>
                      <Icon name="globe" size={16} color={colors.primary} />
                    </View>
                    <View style={styles.toolBody}>
                      <View style={styles.toolTopRow}>
                        <Text style={styles.toolName}>Workspace</Text>
                        <Text style={styles.toolHandle}>{domainOptions.length} available</Text>
                      </View>
                      <Text style={styles.toolDesc}>Switch from {routeDomainLabel} to a fresh chat in another workspace.</Text>
                    </View>
                  </TouchableOpacity>
                ) : null}
                <TouchableOpacity
                  style={[styles.toolRow, pinnedTaskIds.length > 0 && styles.toolRowAttached]}
                  onPress={openTaskPicker}
                >
                  <View style={styles.toolIconWrap}>
                    <Icon name="clipboard" size={16} color={colors.primary} />
                  </View>
                  <View style={styles.toolBody}>
                    <View style={styles.toolTopRow}>
                      <Text style={styles.toolName}>Tasks</Text>
                      <Text style={styles.toolHandle}>{pinnedTaskIds.length > 0 ? `${pinnedTaskIds.length} pinned` : monthTitle}</Text>
                    </View>
                    <Text style={styles.toolDesc}>Pick one or more {routeDomain} tasks from {monthTitle} and pin them into chat.</Text>
                  </View>
                </TouchableOpacity>
                {toolItems.map((tool) => {
                  const attached = selectedTools.includes(tool.tag);
                  return (
                    <TouchableOpacity
                      key={tool.id}
                      style={[styles.toolRow, attached && styles.toolRowAttached]}
                      onPress={() => {
                        setSelectedTools((prev) => {
                          if (prev.includes(tool.tag)) return prev.filter((tag) => tag !== tool.tag);
                          return [...prev, tool.tag];
                        });
                        setInput((cur) => {
                          const token = tool.handle;
                          if (new RegExp(`${token}\\b`, 'i').test(cur)) return cur;
                          return `${cur.trim()} ${token}`.trim();
                        });
                      }}
                    >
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
                  );
                })}
              </ScrollView>
            </Pressable>
          </Pressable>
        </Modal>

        <Modal visible={domainPickerOpen} transparent animationType="slide" onRequestClose={() => setDomainPickerOpen(false)}>
          <Pressable style={styles.toolsBackdrop} onPress={() => setDomainPickerOpen(false)}>
            <Pressable style={styles.toolsSheet} onPress={(event) => event.stopPropagation()}>
              <View style={styles.toolsHeader}>
                <View>
                  <Text style={styles.toolsTitle}>Workspace</Text>
                  <Text style={styles.toolsSub}>Switch from {routeDomainLabel} to another enabled workspace.</Text>
                </View>
                <TouchableOpacity style={styles.toolsClose} onPress={() => setDomainPickerOpen(false)}>
                  <Icon name="x" size={16} color={colors.foreground} />
                </TouchableOpacity>
              </View>

              <ScrollView contentContainerStyle={styles.toolsList}>
                {domainOptions.map((domain) => (
                  <TouchableOpacity
                    key={domain.value}
                    style={styles.toolRow}
                    onPress={() => void switchDomainToNewChat(domain.value)}
                  >
                    <View style={styles.toolIconWrap}>
                      <Icon name="globe" size={16} color={colors.primary} />
                    </View>
                    <View style={styles.toolBody}>
                      <View style={styles.toolTopRow}>
                        <Text style={styles.toolName}>{domain.label}</Text>
                        {domain.preview ? <PreviewIndicator /> : null}
                      </View>
                      <Text style={styles.toolDesc}>Open a new {domain.label} chat.</Text>
                    </View>
                  </TouchableOpacity>
                ))}
              </ScrollView>
            </Pressable>
          </Pressable>
        </Modal>

        <Modal visible={taskPickerOpen} transparent animationType="slide" onRequestClose={() => setTaskPickerOpen(false)}>
          <Pressable style={styles.toolsBackdrop} onPress={() => setTaskPickerOpen(false)}>
            <Pressable style={styles.taskPickerSheet} onPress={(event) => event.stopPropagation()}>
              <View style={styles.taskPickerHeader}>
                <View>
                  <Text style={styles.toolsTitle}>Pin tasks</Text>
                  <Text style={styles.toolsSub}>Select {routeDomain} tasks from {monthTitle} to add chat context.</Text>
                </View>
                <TouchableOpacity style={styles.toolsClose} onPress={() => setTaskPickerOpen(false)}>
                  <Icon name="x" size={16} color={colors.foreground} />
                </TouchableOpacity>
              </View>

              <TextInput
                style={styles.toolsSearch}
                value={taskPickerQuery}
                onChangeText={setTaskPickerQuery}
                placeholder={`Search ${routeDomain} tasks in ${monthTitle}`}
                placeholderTextColor="rgba(2,8,23,0.5)"
              />

              <View style={styles.taskPickerStatusRow}>
                <Text style={styles.taskPickerStatusText}>
                  {taskPickerDraftIds.length} selected
                </Text>
                <TouchableOpacity onPress={() => void refreshTaskPicker(true)}>
                  <Text style={styles.taskPickerRefreshText}>Refresh</Text>
                </TouchableOpacity>
              </View>

              <View style={styles.taskPickerBodyRegion}>
                {taskPickerLoading ? (
                  <View style={styles.taskPickerLoadingWrap}>
                    <ActivityIndicator size="small" color={colors.primary} />
                  </View>
                ) : taskPickerError ? (
                  <View style={styles.taskPickerEmptyWrap}>
                    <Text style={styles.taskPickerEmptyTitle}>Couldn’t load tasks</Text>
                    <Text style={styles.taskPickerEmptySub}>{taskPickerError}</Text>
                  </View>
                ) : taskPickerVisibleTasks.length === 0 ? (
                  <View style={styles.taskPickerEmptyWrap}>
                    <Text style={styles.taskPickerEmptyTitle}>No tasks in {monthTitle}</Text>
                    <Text style={styles.taskPickerEmptySub}>Try another month in More or clear your search.</Text>
                  </View>
                ) : (
                  <ScrollView style={styles.taskPickerListScroll} contentContainerStyle={styles.taskPickerList}>
                    {taskPickerVisibleTasks.map((task) => {
                      const selected = taskPickerDraftIds.includes(String(task.id));
                      return (
                        <TouchableOpacity
                          key={task.id}
                          style={[styles.taskPickerRow, selected && styles.taskPickerRowSelected]}
                          onPress={() => {
                            const taskId = String(task.id);
                            setTaskPickerDraftIds((prev) =>
                              prev.includes(taskId) ? prev.filter((value) => value !== taskId) : [...prev, taskId]
                            );
                          }}
                        >
                          <View style={[styles.taskPickerCheckbox, selected && styles.taskPickerCheckboxSelected]}>
                            {selected ? <Icon name="check" size={12} color={colors.primaryForeground} /> : null}
                          </View>
                          <View style={styles.taskPickerBody}>
                            <View style={styles.taskPickerTopRow}>
                              <Text style={styles.taskPickerTitle} numberOfLines={2}>
                                {task.summary || 'Task'}
                              </Text>
                              <Text style={styles.taskPickerMeta}>
                                {formatTaskStatusLabel(task, routeDomain)}
                              </Text>
                            </View>
                            <Text style={styles.taskPickerSub} numberOfLines={1}>
                              {formatTaskTypeLabel(task.task_type)}
                              {formatTaskMonthBadge(task.created_at) ? ` • ${formatTaskMonthBadge(task.created_at)}` : ''}
                            </Text>
                          </View>
                        </TouchableOpacity>
                      );
                    })}
                  </ScrollView>
                )}
              </View>

              <View style={styles.taskPickerFooter}>
                <TouchableOpacity style={styles.taskPickerSecondaryButton} onPress={() => setTaskPickerOpen(false)}>
                  <Text style={styles.taskPickerSecondaryButtonText}>Cancel</Text>
                </TouchableOpacity>
                <TouchableOpacity style={styles.taskPickerPrimaryButton} onPress={applyTaskPickerSelection}>
                  <Text style={styles.taskPickerPrimaryButtonText}>Pin selected</Text>
                </TouchableOpacity>
              </View>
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

        <Modal visible={Boolean(openArtifact)} transparent animationType="slide" onRequestClose={() => setOpenArtifact(null)}>
          <Pressable style={styles.artifactModalBackdrop} onPress={() => setOpenArtifact(null)}>
            <Animated.View style={[styles.artifactModalSheet, { height: artifactDrawerHeight }]}>
              <Pressable style={styles.artifactModalSheetInner} onPress={(event) => event.stopPropagation()}>
                <View style={styles.artifactDrawerHandleWrap} {...artifactDrawerPanResponder.panHandlers}>
                  <View style={styles.artifactDrawerHandle} />
                </View>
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

                {openArtifact && isFinanceArtifact(openArtifact) ? (
                  <ScrollView style={styles.artifactModalScroll} contentContainerStyle={styles.artifactModalBody}>
                    <FinanceArtifactPanel artifact={openArtifact} />
                  </ScrollView>
                ) : openArtifact && isGridArtifact(openArtifact) ? (
                  <ScrollView style={styles.artifactModalScroll} contentContainerStyle={styles.artifactModalBody}>
                    <GridArtifactPanel artifact={openArtifact} />
                  </ScrollView>
                ) : openArtifact?.type === 'text/markdown' ? (
                  <ScrollView style={styles.artifactModalScroll} contentContainerStyle={styles.artifactModalBody}>
                    <Markdown style={artifactMarkdownStyles}>{openArtifact?.content || ''}</Markdown>
                  </ScrollView>
                ) : openArtifact?.type === 'text/html' ? (
                  <WebView
                    style={styles.artifactModalWebView}
                    originWhitelist={['*']}
                    source={{ html: openArtifact?.content || '' }}
                  />
                ) : (
                  <ScrollView style={styles.artifactModalScroll} contentContainerStyle={styles.artifactModalBody}>
                    <Text style={styles.artifactModalContent}>{openArtifact?.content || ''}</Text>
                  </ScrollView>
                )}
              </Pressable>
            </Animated.View>
          </Pressable>
        </Modal>
      </View>
    </ScreenShell>
  );
}

function AttachmentButton({ label, disabled }: { label: string; disabled?: boolean }) {
  return (
    <TouchableOpacity style={[styles.attachmentButton, disabled && styles.attachmentButtonDisabled]} disabled={disabled}>
      <Text style={[styles.attachmentText, disabled && styles.attachmentTextDisabled]}>{label}</Text>
    </TouchableOpacity>
  );
}

function PinnedTaskContextCard({
  attachment,
  routeDomain,
  onRemove,
}: {
  attachment: TaskAttachment;
  routeDomain: OpsDomain;
  onRemove: () => void;
}) {
  const data = (attachment.data || {}) as Record<string, unknown>;
  const status = normalizeMobileTaskStatus({
    status: String(data.status || ''),
    tags: Array.isArray(data.tags) ? (data.tags as string[]) : [],
  });
  const statusTone = taskStatusTone(status);
  const confidenceRaw =
    typeof data.confidence === 'number'
      ? data.confidence
      : typeof data.confidence === 'string' && data.confidence.trim()
        ? Number(data.confidence)
        : NaN;
  const confidence = Number.isFinite(confidenceRaw) ? Math.max(0, Math.min(100, Math.round(confidenceRaw))) : null;
  const monthBadge = formatTaskMonthBadge(
    typeof data.createdAt === 'string' || data.createdAt == null ? (data.createdAt as string | null | undefined) : null
  );
  const taskType = formatTaskTypeLabel(data.type || attachment.metadata?.['taskType'] || 'task');
  const statusLabel = routeDomain === 'growth'
    ? formatTaskStatusLabel(
        {
          id: String(attachment.id),
          summary: String(data.summary || attachment.name || 'Task'),
          status,
          task_type: String(data.type || attachment.metadata?.['taskType'] || 'task'),
          confidence_score: confidence,
          created_at: typeof data.createdAt === 'string' ? data.createdAt : null,
          extracted_data:
            data.extractedData && typeof data.extractedData === 'object' && !Array.isArray(data.extractedData)
              ? (data.extractedData as Record<string, unknown>)
              : {},
          tags: Array.isArray(data.tags) ? (data.tags as string[]) : [],
        },
        routeDomain
      )
    : status.replace(/_/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase());

  return (
    <View style={styles.pinnedTaskCard}>
      <View style={styles.pinnedTaskCardHeader}>
        <View style={styles.pinnedTaskTypePill}>
          <Text style={styles.pinnedTaskTypePillText} numberOfLines={1}>
            {taskType}
          </Text>
        </View>
        <TouchableOpacity
          style={styles.pinnedTaskCardRemove}
          onPress={onRemove}
          accessibilityLabel={`Remove ${attachment.name}`}
        >
          <Icon name="x" size={12} color={colors.mutedForeground} />
        </TouchableOpacity>
      </View>

      <Text style={styles.pinnedTaskCardTitle} numberOfLines={2}>
        {String(data.summary || attachment.name || 'Task')}
      </Text>

      <View style={styles.pinnedTaskCardFooter}>
        <Text style={styles.pinnedTaskCardMeta} numberOfLines={1}>
          {monthBadge || `ID ${attachment.ref}`}
        </Text>
        <View
          style={[
            styles.pinnedTaskStatusPill,
            {
              backgroundColor: statusTone.bg,
              borderColor: statusTone.border,
            },
          ]}
        >
          <Text style={[styles.pinnedTaskStatusPillText, { color: statusTone.text }]} numberOfLines={1}>
            {statusLabel}
          </Text>
        </View>
      </View>

      {confidence !== null ? (
        <View style={styles.pinnedTaskConfidenceWrap}>
          <View style={styles.pinnedTaskConfidenceHeader}>
            <Text style={styles.pinnedTaskConfidenceLabel}>Confidence</Text>
            <Text style={styles.pinnedTaskConfidenceValue}>{confidence}%</Text>
          </View>
          <View style={styles.pinnedTaskConfidenceTrack}>
            <View
              style={[
                styles.pinnedTaskConfidenceFill,
                {
                  width: `${confidence}%`,
                  backgroundColor: confidence >= 70 ? colors.successStrong : colors.reject,
                },
              ]}
            />
          </View>
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  root: { flex: 1, backgroundColor: colors.background },
  topBar: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: spacing.md,
    paddingTop: spacing.sm,
    paddingBottom: spacing.xs,
  },
  topBarCompact: {
    paddingTop: spacing.xs,
    paddingBottom: spacing.xxs,
  },
  headerChip: {
    minHeight: mobileMetrics.headerControlHeight,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.lg,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  headerChipCompact: {
    minHeight: 38,
    paddingHorizontal: spacing.md,
  },
  headerChipCompany: {
    flex: 2,
    minWidth: 0,
  },
  topBarModeSlot: {
    flex: 1.35,
    minWidth: 0,
    marginLeft: spacing.sm,
  },
  topBarModeControl: {
    width: '100%',
  },
  headerChipText: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontWeight: '600',
    fontSize: 13,
    lineHeight: 18,
    flexShrink: 1,
  },
  headerChipTextCompact: {
    fontSize: 12,
    lineHeight: 16,
  },
  headerShell: {
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    backgroundColor: colors.card,
  },
  inlineWorkspaceHeader: {
    minHeight: 56,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  inlineMenuButton: {
    width: 40,
    height: 40,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
  },
  inlineWorkspaceModeSlot: {
    minWidth: 92,
    maxWidth: 148,
  },
  inlineWorkspaceModeControl: {
    width: '100%',
  },
  header: {
    paddingHorizontal: spacing.md,
    paddingTop: spacing.sm,
    paddingBottom: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  backButton: {
    minWidth: 84,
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
  headerCenter: { flex: 1, minWidth: 0, alignItems: 'center', paddingHorizontal: spacing.xs },
  headerTitle: { ...typography.bodyStrong, color: colors.foreground, fontWeight: '700', maxWidth: '100%' },
  headerModeInline: {
    flexShrink: 0,
  },
  headerArtifactsRow: {
    paddingHorizontal: spacing.md,
    paddingBottom: spacing.sm,
    alignItems: 'flex-end',
  },
  headerArtifactsButton: {
    minWidth: 118,
    height: 38,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.borderSoft,
    backgroundColor: colors.card,
    paddingHorizontal: 12,
    alignItems: 'center',
    justifyContent: 'center',
  },
  headerArtifactsText: { ...typography.bodyStrong, color: colors.foreground, fontWeight: '500' },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  inlineNewChatWrap: {
    paddingTop: spacing.xs,
    alignItems: 'stretch',
    gap: spacing.lg,
  },
  inlineComposerCard: {
    minHeight: 50,
    alignItems: 'center',
    paddingHorizontal: spacing.md,
    paddingTop: spacing.sm,
    paddingBottom: spacing.sm,
    gap: spacing.sm,
  },
  inlineComposerButton: {
    width: 34,
    height: 34,
    borderRadius: radii.md,
  },
  inlineComposerInput: {
    maxHeight: 44,
    fontSize: 14,
    lineHeight: 20,
    paddingTop: 0,
    paddingBottom: 0,
    alignSelf: 'center',
  },
  inlineComposerUtility: {
    width: 24,
    height: 24,
    alignItems: 'center',
    justifyContent: 'center',
    opacity: 0.72,
  },
  inlineSendButton: {
    width: 34,
    height: 34,
    borderRadius: radii.md,
    backgroundColor: colors.accent,
    borderWidth: 1,
    borderColor: colors.borderSoft,
  },
  inlinePromptCluster: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'center',
    alignSelf: 'center',
    gap: spacing.sm,
    maxWidth: 292,
  },
  inlinePromptChip: {
    minHeight: 34,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.borderSoft,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  inlinePromptText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '500',
  },
  emptyStateCard: {
    marginTop: spacing.sm,
    marginBottom: spacing.md,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.lg,
    gap: spacing.md,
  },
  emptyStateMetaRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.sm,
  },
  emptyStateMetaChip: {
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.borderSoft,
    backgroundColor: colors.secondary,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
  },
  emptyStateMetaChipText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '700',
  },
  emptyStateTitle: {
    ...typography.h3,
    color: colors.foreground,
    fontSize: 22,
    lineHeight: 28,
    fontWeight: '700',
  },
  emptyStateBody: {
    ...typography.body,
    color: colors.mutedForeground,
    fontSize: 15,
    lineHeight: 22,
  },
  emptyStatePromptRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.sm,
  },
  emptyStatePromptChip: {
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
  },
  emptyStatePromptText: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontWeight: '600',
  },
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
  msgMarkdownWrap: {
    marginTop: spacing.xs,
  },
  streamStatusWrap: {
    marginTop: spacing.xs,
    gap: 8,
  },
  streamStatusRow: {
    minHeight: 36,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.borderSoft,
    backgroundColor: colors.secondary,
    paddingHorizontal: 10,
    paddingVertical: 7,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 7,
  },
  streamStatusText: {
    ...typography.body,
    color: colors.primary,
    fontWeight: '500',
    fontSize: 14,
    lineHeight: 20,
    flex: 1,
  },
  streamStatusSeconds: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '500',
  },
  toolCallsWrap: {
    marginTop: spacing.xs,
    gap: 4,
  },
  toolCallItem: {
    minHeight: 24,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.borderSoft,
    backgroundColor: colors.card,
    paddingHorizontal: 8,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  toolCallName: { ...typography.caption, color: colors.foreground, fontWeight: '600', flexShrink: 1 },
  toolCallStatus: { ...typography.caption, color: colors.mutedForeground, textTransform: 'capitalize' },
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
  inlineFinanceArtifactCard: {
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.borderSoft,
    backgroundColor: colors.card,
    padding: spacing.sm,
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
  bottomDock: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: 'transparent',
  },
  composerWrap: {
    borderTopWidth: 1,
    borderTopColor: colors.borderSoft,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    paddingTop: 17,
    paddingBottom: spacing.sm,
  },
  pinnedContextBlock: {
    marginBottom: spacing.sm,
    gap: spacing.xs,
  },
  pinnedContextHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  pinnedContextTitle: {
    ...typography.caption,
    color: colors.foreground,
    fontWeight: '700',
  },
  pinnedContextMeta: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '600',
  },
  pinnedContextRow: {
    gap: spacing.xs,
    paddingRight: spacing.md,
  },
  pinnedTaskCard: {
    width: 244,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.borderSoft,
    backgroundColor: colors.card,
    padding: spacing.sm,
    gap: spacing.xs,
  },
  pinnedTaskCardHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  pinnedTaskTypePill: {
    minHeight: 24,
    maxWidth: 170,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    paddingHorizontal: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  pinnedTaskTypePillText: {
    ...typography.caption,
    color: colors.foreground,
    fontWeight: '600',
  },
  pinnedTaskCardRemove: {
    width: 24,
    height: 24,
    borderRadius: 12,
    alignItems: 'center',
    justifyContent: 'center',
  },
  pinnedTaskCardTitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
    minHeight: 40,
  },
  pinnedTaskCardFooter: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  pinnedTaskCardMeta: {
    ...typography.caption,
    color: colors.mutedForeground,
    flex: 1,
  },
  pinnedTaskStatusPill: {
    minHeight: 24,
    borderRadius: radii.pill,
    borderWidth: 1,
    paddingHorizontal: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
    flexShrink: 0,
  },
  pinnedTaskStatusPillText: {
    ...typography.caption,
    fontWeight: '700',
  },
  pinnedTaskConfidenceWrap: {
    gap: 6,
  },
  pinnedTaskConfidenceHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  pinnedTaskConfidenceLabel: {
    ...typography.caption,
    color: colors.mutedForeground,
  },
  pinnedTaskConfidenceValue: {
    ...typography.caption,
    color: colors.foreground,
    fontWeight: '700',
  },
  pinnedTaskConfidenceTrack: {
    height: 6,
    borderRadius: radii.pill,
    overflow: 'hidden',
    backgroundColor: colors.secondary,
  },
  pinnedTaskConfidenceFill: {
    height: '100%',
    borderRadius: radii.pill,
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
    paddingBottom: spacing.md,
  },
  toolRow: {
    minHeight: 62,
    paddingHorizontal: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  toolRowAttached: {
    backgroundColor: colors.cardMuted,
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
  taskPickerSheet: {
    height: '78%',
    borderTopLeftRadius: radii.xl,
    borderTopRightRadius: radii.xl,
    borderWidth: 1,
    borderColor: colors.borderSoft,
    backgroundColor: colors.card,
    overflow: 'hidden',
  },
  taskPickerHeader: {
    minHeight: 88,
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
  taskPickerStatusRow: {
    minHeight: 42,
    paddingHorizontal: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  taskPickerStatusText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '600',
  },
  taskPickerRefreshText: {
    ...typography.caption,
    color: colors.primary,
    fontWeight: '700',
  },
  taskPickerLoadingWrap: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
  taskPickerBodyRegion: {
    flex: 1,
    minHeight: 0,
  },
  taskPickerEmptyWrap: {
    flex: 1,
    paddingHorizontal: spacing.lg,
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.xs,
  },
  taskPickerEmptyTitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
    textAlign: 'center',
  },
  taskPickerEmptySub: {
    ...typography.caption,
    color: colors.mutedForeground,
    textAlign: 'center',
  },
  taskPickerList: {
    paddingHorizontal: spacing.md,
    paddingBottom: spacing.lg,
    gap: spacing.xs,
  },
  taskPickerListScroll: {
    flex: 1,
  },
  taskPickerRow: {
    minHeight: 72,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.borderSoft,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  taskPickerRowSelected: {
    borderColor: colors.primary,
    backgroundColor: colors.cardMuted,
  },
  taskPickerCheckbox: {
    width: 24,
    height: 24,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
    flexShrink: 0,
  },
  taskPickerCheckboxSelected: {
    borderColor: colors.primary,
    backgroundColor: colors.primary,
  },
  taskPickerBody: {
    flex: 1,
    minWidth: 0,
  },
  taskPickerTopRow: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  taskPickerTitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
    flex: 1,
  },
  taskPickerMeta: {
    ...typography.caption,
    color: colors.primary,
    fontWeight: '700',
    flexShrink: 0,
  },
  taskPickerSub: {
    ...typography.caption,
    color: colors.mutedForeground,
    marginTop: 4,
  },
  taskPickerFooter: {
    borderTopWidth: 1,
    borderTopColor: colors.borderSoft,
    paddingHorizontal: spacing.md,
    paddingTop: spacing.sm,
    paddingBottom: spacing.md,
    flexDirection: 'row',
    gap: spacing.sm,
  },
  taskPickerSecondaryButton: {
    flex: 1,
    minHeight: 42,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
  },
  taskPickerSecondaryButtonText: {
    ...typography.bodyStrong,
    color: colors.foreground,
  },
  taskPickerPrimaryButton: {
    flex: 1,
    minHeight: 42,
    borderRadius: radii.md,
    backgroundColor: colors.primary,
    alignItems: 'center',
    justifyContent: 'center',
  },
  taskPickerPrimaryButtonText: {
    ...typography.bodyStrong,
    color: colors.primaryForeground,
  },
  artifactModalBackdrop: {
    flex: 1,
    backgroundColor: colors.overlaySoft,
    justifyContent: 'flex-end',
  },
  artifactModalSheet: {
    borderTopLeftRadius: radii.xl,
    borderTopRightRadius: radii.xl,
    borderWidth: 1,
    borderColor: colors.borderSoft,
    backgroundColor: colors.card,
    overflow: 'hidden',
  },
  artifactModalSheetInner: {
    flex: 1,
  },
  artifactDrawerHandleWrap: {
    height: 22,
    alignItems: 'center',
    justifyContent: 'center',
  },
  artifactDrawerHandle: {
    width: 42,
    height: 4,
    borderRadius: 999,
    backgroundColor: colors.border,
  },
  artifactModalHeader: {
    minHeight: 62,
    borderBottomWidth: 1,
    borderBottomColor: colors.borderSoft,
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
    borderColor: colors.borderSoft,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: spacing.sm,
  },
  artifactModalCloseText: { ...typography.caption, color: colors.foreground, fontWeight: '700' },
  artifactModalScroll: {
    flex: 1,
  },
  artifactModalBody: {
    padding: spacing.md,
    paddingBottom: spacing.xl,
  },
  artifactModalContent: { ...typography.body, color: colors.foreground, lineHeight: 22 },
  artifactModalWebView: {
    flex: 1,
    backgroundColor: colors.background,
  },
});

const chatMarkdownStyles = {
  body: {
    color: colors.foreground,
    fontSize: 16,
    lineHeight: 26,
    letterSpacing: -0.08,
  },
  heading1: { color: colors.foreground, fontSize: 24, lineHeight: 32, fontWeight: '700' as const },
  heading2: { color: colors.foreground, fontSize: 21, lineHeight: 30, fontWeight: '700' as const },
  heading3: { color: colors.foreground, fontSize: 18, lineHeight: 26, fontWeight: '700' as const },
  paragraph: { color: colors.foreground, fontSize: 16, lineHeight: 26, letterSpacing: -0.08 },
  bullet_list: { marginTop: 4, marginBottom: 8 },
  ordered_list: { marginTop: 4, marginBottom: 8 },
  list_item: { color: colors.foreground, fontSize: 16, lineHeight: 24 },
  strong: { color: colors.foreground, fontWeight: '700' as const },
  em: { color: colors.foreground },
  blockquote: {
    borderLeftWidth: 3,
    borderLeftColor: colors.border,
    color: colors.mutedForeground,
    paddingLeft: 10,
    marginVertical: 6,
  },
  code_inline: {
    backgroundColor: colors.secondary,
    color: colors.foreground,
    borderRadius: 8,
    paddingHorizontal: 6,
    paddingVertical: 2,
  },
  code_block: {
    backgroundColor: colors.secondary,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: 12,
    padding: 10,
    color: colors.foreground,
  },
  fence: {
    backgroundColor: colors.secondary,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: 12,
    padding: 10,
    color: colors.foreground,
  },
  hr: {
    backgroundColor: colors.border,
    height: 1,
    marginVertical: 10,
  },
  table: {
    borderWidth: 1,
    borderColor: colors.border,
  },
  th: {
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    color: colors.foreground,
    paddingHorizontal: 6,
    paddingVertical: 4,
  },
  td: {
    borderWidth: 1,
    borderColor: colors.border,
    color: colors.foreground,
    paddingHorizontal: 6,
    paddingVertical: 4,
  },
};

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
