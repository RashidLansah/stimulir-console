/**
 * useAgentChat Hook
 * Manages agent chat state, streaming, and session management
 */

import { useState, useCallback, useEffect, useRef } from 'react';
import { agentChatApi, chatRunsApi, chatSessionsApi, createChatStream, simpleChatApi, growthSimpleChatApi, financeChatApi, financeActionChatApi, actionChatApi, autoModeApi, browserModeApi, codeModeApi, SimpleChatMessage, type ChatRun } from '../api/agent-chat';
import { capabilitiesApi, mergeRuntimeExtAppCards, toRuntimeExtAppCards, type RuntimeExtAppCard, type SessionCardRecord } from '../api/capabilities';
import { formatNotionTargetScope, notionToolsApi, type NotionTarget, type OpsDomainTag } from '../api/notion-tools';
import { buildChatCapabilityScopeFromMetadata } from '../capabilities/scope';
import type { AutoModeActionProposal, AutoModeResponse, BrowserExecuteResponse, BrowserVncUrlResponse, CodeExecuteResponse } from '../api/agent-chat';
import type {
  AgentMode,
  ChatSession,
  ChatSessionSummary,
  ChatMessage,
  ChatAttachment,
  StreamEvent,
  PlatformModelMode,
  UseAgentChatOptions,
  UseAgentChatReturn,
  MessageStatus,
  ActionProposal,
  ChatStreamEvent,
  ToolCall,
} from '../types/agent-chat';
import { parseSessionSummaryResponse } from '../agent-chat/session-summary';
import { stripArtifactMarkupFromText } from '../artifacts/parser';
import { hydrateMessageTranscript } from '../agent-chat/transcript-parts';

// Canonical 4-level reasoning-effort scale shared with the backend
// (`backend/app/services/inference/router.py:REASONING_EFFORT_LEVELS`).
// 'minimal' (default) disables thinking; 'low'/'high'/'xhigh' enable thinking
// with increasing budget where the model supports it.
export type ReasoningEffort = 'minimal' | 'low' | 'high' | 'xhigh';
import { GRID_ARTIFACT_MIME } from '../types/grid-artifacts';
import { emitLocalChatHistoryChanged } from '../agent-chat/history';
import {
  getChatMessagesKey,
  getChatSessionsKey,
  purgeLegacyChatStorage,
} from '../agent-chat/chat-storage';
import { getRuntimeBusinessProfileId } from '../api/client';

// Durable draft index lives in localStorage; larger per-session UI caches are transient.
// Chat session/message keys are partitioned per (user, impersonation-target) by
// chat-storage.ts to avoid cross-tenant accumulation.
const EXT_APP_CARDS_KEY = 'stimulir_ext_app_cards';
const PENDING_ACTIONS_KEY = 'stimulir_pending_actions';
const FINANCE_ARTIFACT_TYPE = 'application/vnd.stimulir.finance+json' as const;
const MAX_STORED_SESSION_SUMMARIES = 100;
const MAX_SESSION_SUMMARY_LENGTH = 280;
const MAX_SESSION_TITLE_LENGTH = 120;
const MAX_TOOLS_INTENDED = 12;
const DURABLE_CHAT_ACTIVE_STATUSES = new Set(['queued', 'running', 'stopping']);
const DURABLE_CHAT_TERMINAL_STATUSES = new Set(['completed', 'failed', 'stopped', 'cancelled']);
const DURABLE_CHAT_RUNS_ENABLED =
  String(import.meta.env.VITE_DURABLE_CHAT_RUNS ?? 'true').toLowerCase() !== 'false' &&
  String(import.meta.env.MODE || '').toLowerCase() !== 'test';

interface StoredSession {
  id: string;
  mode: AgentMode;
  title: string;
  createdAt: string;
  updatedAt: string;
  messageCount: number;
  metadata?: {
    domain?: 'finance_ops' | 'engineering_ops' | 'growth_ops' | 'legal_ops' | 'setup' | string;
    threadType?: 'task_thread' | 'month_workspace' | 'setup_thread';
    operationType?: 'month_end_close' | 'reporting' | 'forecasting' | 'board_updates' | string;
    modeContext?: 'swipe' | 'list' | 'kanban';
    monthKey?: string;
    taskCount?: number;
    summary?: string;
    topicId?: string;
    businessProfileId?: string;
    businessProfileName?: string;
    businessIndustry?: string;
    toolsIntended?: string[];
    platformModelMode?: PlatformModelMode;
  };
}

type StoredSessionMetadata = NonNullable<StoredSession['metadata']>;

function clipStoredText(value: unknown, limit: number): string | undefined {
  const trimmed = String(value || '').trim();
  if (!trimmed) return undefined;
  return trimmed.length <= limit ? trimmed : `${trimmed.slice(0, Math.max(1, limit - 1)).trimEnd()}…`;
}

function sanitizeStoredSession(input: unknown): StoredSession | null {
  const raw = input && typeof input === 'object' ? input as Record<string, any> : null;
  const id = String(raw?.id || '').trim();
  if (!id) return null;

  const metadata = raw?.metadata && typeof raw.metadata === 'object'
    ? raw.metadata as Record<string, any>
    : null;
  const toolsIntended = Array.isArray(metadata?.toolsIntended)
    ? metadata.toolsIntended.map((item) => clipStoredText(item, 40)).filter(Boolean).slice(0, MAX_TOOLS_INTENDED) as string[]
    : undefined;

  const sanitizedMetadata: StoredSessionMetadata = {
    domain: clipStoredText(metadata?.domain, 40),
    threadType: clipStoredText(metadata?.threadType, 40) as StoredSessionMetadata['threadType'],
    operationType: clipStoredText(metadata?.operationType, 60),
    modeContext: clipStoredText(metadata?.modeContext, 20) as StoredSessionMetadata['modeContext'],
    monthKey: clipStoredText(metadata?.monthKey, 20),
    taskCount: typeof metadata?.taskCount === 'number' && Number.isFinite(metadata.taskCount) ? metadata.taskCount : undefined,
    summary: clipStoredText(metadata?.summary, MAX_SESSION_SUMMARY_LENGTH),
    topicId: clipStoredText(metadata?.topicId, 120),
    businessProfileId: clipStoredText(metadata?.businessProfileId, 120),
    businessProfileName: clipStoredText(metadata?.businessProfileName, 120),
    businessIndustry: clipStoredText(metadata?.businessIndustry, 80),
    toolsIntended: toolsIntended && toolsIntended.length > 0 ? toolsIntended : undefined,
    platformModelMode: clipStoredText(metadata?.platformModelMode, 40) as PlatformModelMode | undefined,
  };

  const cleanedMetadata = Object.fromEntries(
    Object.entries(sanitizedMetadata).filter(([, value]) => typeof value !== 'undefined')
  ) as StoredSessionMetadata;

  return {
    id,
    mode: (clipStoredText(raw?.mode, 40) || 'chat') as AgentMode,
    title: clipStoredText(raw?.title, MAX_SESSION_TITLE_LENGTH) || 'New conversation',
    createdAt: clipStoredText(raw?.createdAt, 80) || new Date(0).toISOString(),
    updatedAt: clipStoredText(raw?.updatedAt, 80) || clipStoredText(raw?.createdAt, 80) || new Date(0).toISOString(),
    messageCount: typeof raw?.messageCount === 'number' && Number.isFinite(raw.messageCount) ? raw.messageCount : 0,
    metadata: Object.keys(cleanedMetadata || {}).length > 0 ? cleanedMetadata : undefined,
  };
}

function compactStoredSessions(input: unknown[]): StoredSession[] {
  const deduped = new Map<string, StoredSession>();
  for (const candidate of input || []) {
    const sanitized = sanitizeStoredSession(candidate);
    if (!sanitized) continue;
    const existing = deduped.get(sanitized.id);
    if (!existing || new Date(sanitized.updatedAt).getTime() >= new Date(existing.updatedAt).getTime()) {
      deduped.set(sanitized.id, sanitized);
    }
  }

  return [...deduped.values()]
    .sort((a, b) => new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime())
    .slice(0, MAX_STORED_SESSION_SUMMARIES);
}

function getSessionStorage(): Storage | null {
  try {
    if (typeof window === 'undefined') return null;
    return window.sessionStorage;
  } catch {
    return null;
  }
}

function readTransientStorageItem(key: string): string | null {
  const transientStorage = getSessionStorage();
  const transientValue = transientStorage?.getItem(key) ?? null;
  if (transientValue !== null) return transientValue;

  try {
    const legacyValue = localStorage.getItem(key);
    if (legacyValue !== null && transientStorage) {
      transientStorage.setItem(key, legacyValue);
      localStorage.removeItem(key);
    }
    return legacyValue;
  } catch {
    return null;
  }
}

function writeTransientStorageItem(key: string, value: string): boolean {
  const transientStorage = getSessionStorage();
  if (!transientStorage) return false;

  try {
    transientStorage.setItem(key, value);
    localStorage.removeItem(key);
    return true;
  } catch {
    return false;
  }
}

function removeTransientStorageItem(key: string): void {
  try {
    getSessionStorage()?.removeItem(key);
  } catch {
    // noop
  }

  try {
    localStorage.removeItem(key);
  } catch {
    // noop
  }
}

function createSimpleSessionKey(): string {
  const randomId =
    typeof globalThis.crypto?.randomUUID === 'function'
      ? globalThis.crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
  return `chat-${randomId}`;
}

export function parseStoredArray<T>(stored: string | null): T[] {
  if (!stored) return [];
  try {
    const parsed = JSON.parse(stored);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function hasVisibleReasoningPart(parts?: ChatMessage['contentParts']): boolean {
  return Boolean(
    (parts || []).some(
      (part) =>
        // Synthetic analysis rows are phase/tool placeholders until real provider reasoning arrives.
        part.type === 'reasoning' &&
        (String(part.text || '').trim().length > 0 || Boolean(part.streaming))
    )
  );
}

function removeAnalysisParts(parts?: ChatMessage['contentParts']): NonNullable<ChatMessage['contentParts']> {
  return [...(parts || [])].filter((part) => part.type !== 'analysis');
}

function normalizeAnalysisLine(line: string): string {
  const collapsed = String(line || '').replace(/\s+/g, ' ').trim();
  if (!collapsed) return '';
  return /[.!?]$/.test(collapsed) ? collapsed : `${collapsed}.`;
}

function appendAnalysisLine(
  parts: ChatMessage['contentParts'] | undefined,
  line: string,
): NonNullable<ChatMessage['contentParts']> {
  const normalizedLine = normalizeAnalysisLine(line);
  if (!normalizedLine) return [...(parts || [])];
  if (hasVisibleReasoningPart(parts)) return removeAnalysisParts(parts);

  const nextParts = [...(parts || [])];
  const analysisIndex = nextParts.findLastIndex((part) => part.type === 'analysis');
  if (analysisIndex >= 0) {
    const existingPart = nextParts[analysisIndex] as { type: 'analysis'; text: string; streaming?: boolean };
    const lastLine = existingPart.text
      .split('\n')
      .map((entry) => entry.trim())
      .filter(Boolean)
      .at(-1);
    if (lastLine === normalizedLine) {
      return nextParts;
    }
    nextParts[analysisIndex] = {
      ...existingPart,
      text: existingPart.text ? `${existingPart.text}\n${normalizedLine}` : normalizedLine,
      streaming: true,
    };
    return nextParts;
  }

  nextParts.push({ type: 'analysis', text: normalizedLine, streaming: true });
  return nextParts;
}

function describeAnalysisPhase(phase: string): string {
  const normalized = String(phase || '').trim().toLowerCase();
  switch (normalized) {
    case 'planning':
      return 'Planning the response';
    case 'preparing_runtime':
    case 'using_code_runtime':
      return 'Using the code runtime';
    case 'analyzing':
      return 'Understanding the request and gathering relevant context';
    case 'tooling':
      return 'Using tools';
    case 'writing':
      return 'Writing the response';
    case 'creating_artifact':
    case 'validating_artifact':
      return 'Creating the artifact';
    case 'waiting_for_input':
      return 'Waiting for your input';
    case 'finalizing':
      return 'Finalizing the response';
    default:
      return '';
  }
}

function formatStreamPhase(value: string): string {
  if (!value) return '';
  const normalized = value.trim().toLowerCase();
  if (normalized === 'planning') return 'Planning';
  if (normalized === 'preparing_runtime') return 'Using code-runtime';
  if (normalized === 'using_code_runtime') return 'Using code-runtime';
  if (normalized === 'analyzing') return 'Planning';
  if (normalized === 'reasoning') return 'Reasoning';
  if (normalized === 'tooling') return 'Using code-runtime';
  if (normalized === 'writing') return 'Writing response';
  if (normalized === 'creating_artifact') return 'Creating artifact';
  if (normalized === 'validating_artifact') return 'Creating artifact';
  if (normalized === 'waiting_for_input') return 'Waiting for input';
  if (normalized === 'finalizing') return 'Finalizing';
  return normalized
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

const STREAM_EVENT_HISTORY_LIMIT = 24;

function isTerminalStreamEventStatus(status: ChatStreamEvent['status']): boolean {
  return status === 'complete' || status === 'error' || status === 'blocked';
}

function upsertChatStreamEvent(
  events: ChatStreamEvent[] | undefined,
  patch: ChatStreamEvent,
  options: { completeOtherKind?: ChatStreamEvent['kind']; nowIso?: string } = {},
): ChatStreamEvent[] {
  const nowIso = options.nowIso || new Date().toISOString();
  const current = [...(events || [])];
  const eventIndex = current.findIndex((event) => event.id === patch.id);
  const existing = eventIndex >= 0 ? current[eventIndex] : null;
  const nextEvent: ChatStreamEvent = {
    ...existing,
    ...patch,
    startedAt: existing?.startedAt || patch.startedAt || nowIso,
    updatedAt: nowIso,
  };

  const next = current.map((event) => {
    if (
      options.completeOtherKind &&
      event.kind === options.completeOtherKind &&
      event.id !== patch.id &&
      !isTerminalStreamEventStatus(event.status)
    ) {
      return {
        ...event,
        status: 'complete' as const,
        completedAt: event.completedAt || nowIso,
        updatedAt: nowIso,
      };
    }
    return event;
  });

  if (eventIndex >= 0) {
    next[eventIndex] = nextEvent;
  } else {
    next.push(nextEvent);
  }

  return next.slice(-STREAM_EVENT_HISTORY_LIMIT);
}

function completeChatStreamEvent(
  events: ChatStreamEvent[] | undefined,
  id: string,
  status: ChatStreamEvent['status'] = 'complete',
  nowIso = new Date().toISOString(),
): ChatStreamEvent[] {
  return [...(events || [])].map((event) =>
    event.id === id
      ? {
          ...event,
          status,
          completedAt: event.completedAt || nowIso,
          updatedAt: nowIso,
        }
      : event
  );
}

/**
 * Merge backend-rehydrated messages with locally-stored messages.
 *
 * The backend transcript may lack rich client-side data that only the
 * streaming path captured:
 *   - widget contentParts (interactive HTML widgets)
 *   - _extAppCards embedded in tool call outputs/results
 *   - tool call outputs entirely (backend may omit large payloads)
 *
 * For each message present in both sets (matched by id), we use the backend
 * version as the base and carry over any missing rich parts from the local
 * copy.  Messages only in the backend set are returned as-is.
 */
export function mergeLocalRichParts(
  backendMessages: ChatMessage[],
  localMessages: ChatMessage[],
): ChatMessage[] {
  if (localMessages.length === 0) return backendMessages;

  const localById = new Map<string, ChatMessage>();
  for (const msg of localMessages) {
    localById.set(msg.id, msg);
  }

  return backendMessages.map((backendMsg) => {
    const localMsg = localById.get(backendMsg.id);
    if (!localMsg) return backendMsg;

    const backendContent = String(backendMsg.content || '');
    const localContent = String(localMsg.content || '');
    const backendHasArtifacts = /<antArtifact\b/i.test(backendContent);
    const localHasArtifacts = /<antArtifact\b/i.test(localContent);
    const mergedContent = !backendHasArtifacts && localHasArtifacts ? localContent : backendContent;

    const backendMetadata = (backendMsg.metadata && typeof backendMsg.metadata === 'object')
      ? backendMsg.metadata as Record<string, any>
      : null;
    const localMetadata = (localMsg.metadata && typeof localMsg.metadata === 'object')
      ? localMsg.metadata as Record<string, any>
      : null;
    const backendArtifacts = Array.isArray(backendMetadata?.artifacts) ? backendMetadata.artifacts : null;
    const localArtifacts = Array.isArray(localMetadata?.artifacts) ? localMetadata.artifacts : null;
    let mergedMetadata = backendMsg.metadata;
    if (backendMetadata || localMetadata) {
      const nextMetadata = { ...(backendMetadata || {}) };
      let metadataChanged = false;
      if (!backendArtifacts?.length && localArtifacts?.length) {
        nextMetadata.artifacts = localArtifacts;
        metadataChanged = true;
      }
      for (const key of ['durableRunId', 'durableRunStatus', 'queuePosition']) {
        if (nextMetadata[key] === undefined && localMetadata?.[key] !== undefined) {
          nextMetadata[key] = localMetadata[key];
          metadataChanged = true;
        }
      }
      mergedMetadata = metadataChanged ? nextMetadata : backendMsg.metadata;
    }

    // --- Carry over widget contentParts missing from the backend ---
    const backendParts = backendMsg.contentParts || [];
    const localParts = localMsg.contentParts || [];
    const localWidgets = localParts.filter((p) => p.type === 'widget');
    const backendHasWidgets = backendParts.some((p) => p.type === 'widget');
    const mergedStreamEvents =
      Array.isArray(backendMsg.streamEvents) && backendMsg.streamEvents.length > 0
        ? backendMsg.streamEvents
        : localMsg.streamEvents;

    let mergedParts = backendParts;
    if (localWidgets.length > 0 && !backendHasWidgets) {
      // Preserve ordering: insert widgets at their original positions.
      // Simple approach: append local widgets that the backend lacks.
      mergedParts = [...backendParts, ...localWidgets];
    }

    // --- Carry over _extAppCards in tool call outputs/results ---
    const localToolCalls = localMsg.toolCalls || [];
    const backendToolCalls = backendMsg.toolCalls || [];
    let mergedToolCalls = backendToolCalls;
    if (localToolCalls.length > 0) {
      const localToolMap = new Map<string, typeof localToolCalls[0]>();
      for (const tc of localToolCalls) localToolMap.set(tc.id, tc);

      mergedToolCalls = backendToolCalls.map((btc) => {
        const ltc = localToolMap.get(btc.id);
        if (!ltc) return btc;
        const backendOutput = (typeof btc.output === 'object' && btc.output) ? btc.output as Record<string, any> : {};
        const localOutput = (typeof ltc.output === 'object' && ltc.output) ? ltc.output as Record<string, any> : {};
        // If backend output is missing _extAppCards but local has them, merge
        if (!Array.isArray(backendOutput._extAppCards) && Array.isArray(localOutput._extAppCards)) {
          return {
            ...btc,
            output: { ...backendOutput, _extAppCards: localOutput._extAppCards, _invocationId: localOutput._invocationId || backendOutput._invocationId },
          };
        }
        return btc;
      });
    }

    // --- Carry over _extAppCards in contentParts tool_call results ---
    if (localParts.length > 0) {
      const localPartMap = new Map<string, typeof localParts[0]>();
      for (const p of localParts) {
        if (p.type === 'tool_call' && p.toolCallId) localPartMap.set(p.toolCallId, p);
      }
      mergedParts = mergedParts.map((bp) => {
        if (bp.type !== 'tool_call' || !bp.toolCallId) return bp;
        const lp = localPartMap.get(bp.toolCallId);
        if (!lp || lp.type !== 'tool_call') return bp;
        const bResult = (typeof bp.result === 'object' && bp.result) ? bp.result as Record<string, any> : {};
        const lResult = (typeof lp.result === 'object' && lp.result) ? lp.result as Record<string, any> : {};
        if (!Array.isArray(bResult._extAppCards) && Array.isArray(lResult._extAppCards)) {
          return {
            ...bp,
            result: { ...bResult, _extAppCards: lResult._extAppCards, _invocationId: lResult._invocationId || bResult._invocationId },
          };
        }
        return bp;
      });
    }

    const needsMerge =
      mergedParts !== backendParts ||
      mergedToolCalls !== backendToolCalls ||
      mergedContent !== backendContent ||
      mergedMetadata !== backendMsg.metadata ||
      mergedStreamEvents !== backendMsg.streamEvents;
    if (!needsMerge) return backendMsg;

    return {
      ...backendMsg,
      content: mergedContent,
      metadata: mergedMetadata,
      contentParts: mergedParts,
      toolCalls: mergedToolCalls,
      streamEvents: mergedStreamEvents,
    };
  });
}

function describeAnalysisStatus(label: string, detail?: string): string {
  const safeLabel = String(label || '').trim();
  const safeDetail = String(detail || '').trim();
  if (!safeLabel) return '';
  if (!safeDetail) return safeLabel;
  if (safeLabel.toLowerCase() === 'using tool') return safeDetail;
  if (safeDetail.toLowerCase().includes(safeLabel.toLowerCase())) return safeDetail;
  return `${safeLabel}: ${safeDetail}`;
}

function normalizeStatusPartFields(event: Record<string, any>, eventData: Record<string, any>) {
  const phase = String(event.phase || eventData.phase || '').trim();
  const statusFamily = String(event.status_family || event.statusFamily || eventData.status_family || eventData.statusFamily || '').trim();
  const workerType = String(event.worker_type || event.workerType || eventData.worker_type || eventData.workerType || '').trim();
  const taskId = String(event.task_id || event.taskId || eventData.task_id || eventData.taskId || '').trim();
  return {
    phase: phase || undefined,
    statusFamily: statusFamily || undefined,
    workerType: workerType || undefined,
    taskId: taskId || undefined,
  };
}

function asRecord(value: unknown): Record<string, any> | null {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, any>)
    : null;
}

function getStreamContentKind(event: Record<string, any>, eventData: Record<string, any> = {}): string {
  const explicitKind = String(
    event.content_kind ||
    event.content_type ||
    eventData.content_kind ||
    eventData.content_type ||
    ''
  ).trim().toLowerCase();
  if (explicitKind === 'analysis') return 'reasoning';
  if (explicitKind) return explicitKind;

  if (typeof event.reasoning === 'string' || typeof eventData.reasoning === 'string') {
    return 'reasoning';
  }

  const nestedType = String(eventData.type || '').trim().toLowerCase();
  if (nestedType === 'reasoning' || nestedType === 'analysis') return 'reasoning';
  return '';
}

function isReasoningStreamContent(event: Record<string, any>, eventData: Record<string, any> = {}): boolean {
  return getStreamContentKind(event, eventData) === 'reasoning';
}

function getMessageMetadata(message: ChatMessage | null | undefined): Record<string, any> {
  return asRecord(message?.metadata) || {};
}

function getMessageRuntimeCheckpoint(message: ChatMessage | null | undefined): Record<string, any> | null {
  return asRecord(getMessageMetadata(message).runtimeCheckpoint);
}

function mergeMessageMetadata(
  message: ChatMessage,
  patch: Record<string, unknown>,
): Record<string, any> {
  const next = { ...getMessageMetadata(message) };
  for (const [key, value] of Object.entries(patch)) {
    if (value === undefined) continue;
    next[key] = value;
  }
  return next;
}

function getMessageDurableRunId(message: ChatMessage): string {
  const metadata = getMessageMetadata(message);
  return String(metadata.durableRunId || metadata.durable_run_id || '').trim();
}

function settleDormantDurableStreamMessage(message: ChatMessage, completedAt: string): ChatMessage {
  const completedAtMs = Date.parse(completedAt);
  const thinkingStartedAtMs = message.thinkingStartedAt ? Date.parse(message.thinkingStartedAt) : NaN;
  return {
    ...message,
    status: 'complete' as MessageStatus,
    activity: undefined,
    activityStartedAt: undefined,
    thinkingStartedAt: undefined,
    thinkingDurationMs:
      typeof message.thinkingDurationMs === 'number'
        ? message.thinkingDurationMs
        : Number.isFinite(completedAtMs) && Number.isFinite(thinkingStartedAtMs)
          ? Math.max(0, completedAtMs - thinkingStartedAtMs)
          : message.thinkingDurationMs,
    completedAt: message.completedAt || completedAt,
    contentParts: (message.contentParts || []).map((part) =>
      'streaming' in part ? { ...part, streaming: false } : part
    ),
    chunks: (message.chunks || []).map((chunk) => ({ ...chunk, streaming: false })),
    metadata: mergeMessageMetadata(message, {
      durableRunStatus: getMessageDurableRunId(message) ? 'completed' : undefined,
    }),
  };
}

function isLikelyContinuationPrompt(content: string): boolean {
  const normalized = String(content || '').trim().toLowerCase();
  if (!normalized) return false;
  if (normalized.length > 80) return false;
  return /^(continue|carry on|go on|keep going|proceed|resume|finish (it|this)|complete (it|this)|try again|keep working|what next)\b/.test(normalized);
}

function pickPendingConfirmationCard(cards: unknown): Record<string, any> | null {
  if (!Array.isArray(cards)) return null;
  for (const rawCard of cards) {
    const card = asRecord(rawCard);
    if (!card) continue;
    if (String(card.type || '').trim() !== 'pending_confirmation' && !card.requiresConfirmation) {
      continue;
    }
    return {
      cardId: String(card.cardId || card.id || '').trim() || undefined,
      title: String(card.title || '').trim() || undefined,
      capabilityKey:
        String(card.capabilityKey || card.capability_key || '').trim() || undefined,
      invocationId:
        String(card.invocationId || card.invocation_id || '').trim() || undefined,
    };
  }
  return null;
}

function extractContinuationState(
  messages: ChatMessage[],
  nextUserContent: string,
): {
  runtimeCheckpoint: Record<string, any> | null;
  activeSkill: Record<string, any> | null;
  resumeWorkspaceMode: boolean;
} {
  const continuationPrompt = isLikelyContinuationPrompt(nextUserContent);
  let runtimeCheckpoint: Record<string, any> | null = null;
  let activeSkill: Record<string, any> | null = null;

  for (let index = messages.length - 1; index >= 0; index -= 1) {
    const message = messages[index];
    if (message.role !== 'assistant') continue;
    const metadata = getMessageMetadata(message);
    const checkpoint = getMessageRuntimeCheckpoint(message);
    const skillId = String(metadata.skillId || '').trim();
    const skillName = String(metadata.skillName || message.skillName || '').trim();
    const skillVersion = String(metadata.skillVersion || '').trim();

    if (!runtimeCheckpoint && checkpoint) {
      runtimeCheckpoint = checkpoint;
    }

    if (!activeSkill && skillId) {
      activeSkill = {
        skill_id: skillId,
        skill_name: skillName || skillId,
        ...(skillVersion ? { skill_version: skillVersion } : {}),
      };
    }

    if (runtimeCheckpoint && activeSkill) break;
  }

  const checkpointStatus = String(runtimeCheckpoint?.status || '').trim().toLowerCase();
  const unfinishedCheckpoint = Boolean(
    runtimeCheckpoint && checkpointStatus && checkpointStatus !== 'completed' && checkpointStatus !== 'failed',
  );
  const runtimeLane = String(
    runtimeCheckpoint?.runtimeLane || runtimeCheckpoint?.runtime_lane || '',
  ).trim();
  const resumeWorkspaceMode = unfinishedCheckpoint && runtimeLane === 'code-runtime';

  return {
    runtimeCheckpoint: unfinishedCheckpoint || continuationPrompt ? runtimeCheckpoint : null,
    activeSkill: unfinishedCheckpoint || continuationPrompt ? activeSkill : null,
    resumeWorkspaceMode,
  };
}

function describeAnalysisToolStart(name: string, args?: Record<string, unknown>): string {
  const safeName = String(name || '').trim() || 'tool';
  const path = typeof args?.path === 'string' ? args.path : '';
  const pattern = typeof args?.pattern === 'string' ? args.pattern : '';
  const query = typeof args?.query === 'string' ? args.query : '';
  switch (safeName) {
    case 'grep_search':
      return pattern ? `Searching the repo for "${pattern}"` : 'Searching the repo for matching code';
    case 'read_file':
      return path ? `Inspecting ${path}` : 'Inspecting a file from the repo';
    case 'list_dir':
      return path ? `Listing ${path}` : 'Listing the current directory';
    case 'glob_search':
      return pattern ? `Scanning paths matching "${pattern}"` : 'Scanning the repository paths';
    case 'search_growth_signals':
      return query ? `Searching live demand signals for "${query}"` : 'Searching live demand signals';
    case 'list_growth_signals':
      return 'Reviewing the recent demand-signal queue';
    case 'get_growth_signal':
      return 'Inspecting the selected growth signal';
    case 'list_growth_leads':
      return 'Reviewing the current lead pipeline';
    case 'get_growth_lead':
      return 'Inspecting the selected lead';
    case 'qualify_growth_signal':
      return 'Promoting the signal into the lead pipeline';
    case 'dismiss_growth_signal':
      return 'Clearing the signal from active review';
    case 'run_growth_radar':
    case 'run_choreo_growth_radar':
    case 'run_choreo_growth_radar_search':
      return 'Dispatching Demand Radar to gather fresh market evidence';
    case 'run_growth_research':
    case 'run_choreo_growth_research':
      return 'Dispatching Signal Research';
    case 'run_growth_experiment':
    case 'run_choreo_growth_experiment':
      return 'Dispatching the experiment runner';
    case 'generate_growth_content_chain':
    case 'run_choreo_growth_content_chain':
      return 'Dispatching the Content Skill Graph';
    default:
      return `Running ${safeName}`;
  }
}

function describeAnalysisToolResult(name: string): string {
  const safeName = String(name || '').trim();
  if (!safeName) return '';
  switch (safeName) {
    case 'grep_search':
      return 'Reviewing the matching code references';
    case 'read_file':
      return 'Reviewing the file contents';
    case 'list_dir':
      return 'Reviewing the directory structure';
    case 'search_growth_signals':
    case 'list_growth_signals':
    case 'get_growth_signal':
      return 'Reviewing the signal evidence';
    case 'list_growth_leads':
    case 'get_growth_lead':
      return 'Reviewing the lead pipeline evidence';
    case 'qualify_growth_signal':
      return 'Reviewing the newly created lead';
    case 'dismiss_growth_signal':
      return 'Reviewing the updated signal queue';
    case 'run_growth_radar':
    case 'run_choreo_growth_radar':
    case 'run_choreo_growth_radar_search':
      return 'Waiting for Demand Radar to complete';
    case 'run_growth_research':
    case 'run_choreo_growth_research':
      return 'Waiting for Signal Research to complete';
    case 'run_growth_experiment':
    case 'run_choreo_growth_experiment':
      return 'Waiting for the experiment runner to complete';
    case 'generate_growth_content_chain':
    case 'run_choreo_growth_content_chain':
      return 'Waiting for the Content Skill Graph to complete';
    default:
      return `Reviewing the results from ${safeName}`;
  }
}

function describeAnalysisToolError(name: string, error?: string): string {
  const safeName = String(name || '').trim() || 'tool';
  const safeError = String(error || '').trim();
  return safeError
    ? `${safeName} ran into an issue: ${safeError}`
    : `${safeName} ran into an issue`;
}

// Helper to get sessions from local storage
function getStoredSessions(): StoredSession[] {
  purgeLegacyChatStorage();
  const key = getChatSessionsKey();
  const raw = parseStoredArray<unknown>(localStorage.getItem(key));
  const compacted = compactStoredSessions(raw);
  try {
    const nextSerialized = JSON.stringify(compacted);
    if (localStorage.getItem(key) !== nextSerialized) {
      localStorage.setItem(key, nextSerialized);
    }
  } catch {
    // noop
  }
  return compacted;
}

// Helper to save sessions to local storage
function saveStoredSessions(sessions: StoredSession[]): boolean {
  let compacted = compactStoredSessions(sessions as unknown[]);
  const key = getChatSessionsKey();
  try {
    while (compacted.length > 0) {
      try {
        localStorage.setItem(key, JSON.stringify(compacted));
        emitLocalChatHistoryChanged();
        return true;
      } catch (error) {
        if (compacted.length <= 10) throw error;
        compacted = compacted.slice(0, Math.max(10, Math.floor(compacted.length / 2)));
      }
    }
    localStorage.removeItem(key);
    emitLocalChatHistoryChanged();
    return true;
  } catch (error) {
    console.error('[useAgentChat] Failed to persist sessions', error);
    return false;
  }
}

// Helper to get messages for a session
function getStoredMessages(sessionId: string): ChatMessage[] {
  const messages = parseStoredArray<ChatMessage>(readTransientStorageItem(getChatMessagesKey(sessionId)));
  return messages.map((message) => hydrateMessageTranscript(message));
}

// Helper to save messages for a session
function saveStoredMessages(sessionId: string, messages: ChatMessage[]): boolean {
  try {
    return writeTransientStorageItem(getChatMessagesKey(sessionId), JSON.stringify(messages));
  } catch (error) {
    console.error('[useAgentChat] Failed to persist messages', { sessionId, error });
    return false;
  }
}

// Helper to delete messages for a session
function deleteStoredMessages(sessionId: string) {
  removeTransientStorageItem(getChatMessagesKey(sessionId));
}

// Tenant-stamp resolution. Prefer the businessProfileId provided in the
// session context; fall back to the runtime active profile (same source the
// apiClient interceptor uses for X-Business-Profile-Id). Returns undefined if
// neither is available — the caller decides whether to drop the persist or
// stamp with an obvious sentinel.
function resolveSessionBusinessProfileId(provided: unknown): string | undefined {
  const cleaned = String(provided || '').trim();
  if (cleaned) return cleaned;
  const fallback = String(getRuntimeBusinessProfileId() || '').trim();
  return fallback || undefined;
}

// Helper to get ext-app cards for a session
function getStoredExtAppCards(sessionId: string): RuntimeExtAppCard[] {
  return parseStoredArray<RuntimeExtAppCard>(readTransientStorageItem(`${EXT_APP_CARDS_KEY}_${sessionId}`));
}

// Helper to save ext-app cards for a session
function saveStoredExtAppCards(sessionId: string, cards: RuntimeExtAppCard[]): void {
  try {
    if (cards.length === 0) {
      removeTransientStorageItem(`${EXT_APP_CARDS_KEY}_${sessionId}`);
    } else {
      writeTransientStorageItem(`${EXT_APP_CARDS_KEY}_${sessionId}`, JSON.stringify(cards));
    }
  } catch {
    // noop
  }
}

function mergeContextWithPlatformModelMode(
  context: ChatSession['context'] | undefined,
  platformModelMode: PlatformModelMode
): ChatSession['context'] {
  return {
    ...(context || {}),
    metadata: {
      ...((context?.metadata || {}) as Record<string, any>),
      platformModelMode,
    },
  };
}

function syncStoredSessionPlatformModelMode(
  sessionId: string,
  platformModelMode: PlatformModelMode
): void {
  if (!sessionId) return;
  const sessions = getStoredSessions();
  const index = sessions.findIndex((candidate) => candidate.id === sessionId);
  if (index < 0) return;
  const metadata = { ...(sessions[index].metadata || {}), platformModelMode };
  sessions[index] = {
    ...sessions[index],
    metadata,
    updatedAt: new Date().toISOString(),
  };
  saveStoredSessions(sessions);
}

// Helper to delete ext-app cards for a session
function deleteStoredExtAppCards(sessionId: string) {
  removeTransientStorageItem(`${EXT_APP_CARDS_KEY}_${sessionId}`);
}

export function extractExtAppCardsFromMessages(
  sessionId: string,
  messages: ChatMessage[],
  metadata?: Record<string, unknown> | null,
): RuntimeExtAppCard[] {
  const scope = buildChatCapabilityScopeFromMetadata({
    ...(metadata || {}),
    sessionId: String((metadata as Record<string, unknown> | undefined)?.sessionId || (metadata as Record<string, unknown> | undefined)?.session_id || sessionId).trim() || sessionId,
  });

  let restoredCards: RuntimeExtAppCard[] = [];
  for (const message of messages || []) {
    // Check toolCalls[].output for ext-app cards
    for (const tool of message.toolCalls || []) {
      const output = tool.output;
      if (!output || typeof output !== 'object') continue;
      const outputRecord = output as Record<string, any>;
      const rawCards = Array.isArray(outputRecord._extAppCards)
        ? outputRecord._extAppCards
        : Array.isArray(outputRecord.cards)
          ? outputRecord.cards
          : [];
      if (rawCards.length === 0) continue;
      const invocationId = String(outputRecord._invocationId || outputRecord.invocationId || tool.id || '').trim();
      const runtimeCards: RuntimeExtAppCard[] = rawCards.map((card: any) => ({
        ...card,
        invocationId: String(card?.invocationId || invocationId).trim(),
        scope: card?.scope || scope,
      }));
      restoredCards = mergeRuntimeExtAppCards(restoredCards, runtimeCards);
    }
    // Fallback: check contentParts[].result for ext-app cards not found in toolCalls
    for (const part of message.contentParts || []) {
      if (part.type !== 'tool_call') continue;
      const result = part.result;
      if (!result || typeof result !== 'object') continue;
      const resultRecord = result as Record<string, any>;
      const rawCards = Array.isArray(resultRecord._extAppCards)
        ? resultRecord._extAppCards
        : Array.isArray(resultRecord.cards)
          ? resultRecord.cards
          : [];
      if (rawCards.length === 0) continue;
      const invocationId = String(resultRecord._invocationId || resultRecord.invocationId || part.toolCallId || '').trim();
      const runtimeCards: RuntimeExtAppCard[] = rawCards.map((card: any) => ({
        ...card,
        invocationId: String(card?.invocationId || invocationId).trim(),
        scope: card?.scope || scope,
      }));
      restoredCards = mergeRuntimeExtAppCards(restoredCards, runtimeCards);
    }
  }
  return restoredCards;
}

export function restorePersistentExtAppCards(
  sessionId: string,
  messages: ChatMessage[],
  metadata?: Record<string, unknown> | null,
): RuntimeExtAppCard[] {
  const derivedCards = extractExtAppCardsFromMessages(sessionId, messages, metadata);
  const storedCards = getStoredExtAppCards(sessionId);
  const merged = mergeRuntimeExtAppCards(derivedCards, storedCards);
  if (merged.length > 0) {
    saveStoredExtAppCards(sessionId, merged);
  }
  return merged;
}

function getGrowthWorkerTaskId(card: RuntimeExtAppCard): string | null {
  const taskId = String(card.payload?.taskId || '').trim();
  return taskId || null;
}

function isGrowthWorkerCard(card: RuntimeExtAppCard): boolean {
  const taskId = getGrowthWorkerTaskId(card);
  const needsContentChainArtifactBackfill =
    card.scope?.opsDomain === 'growth_ops'
    && card.type === 'growth_content_chain'
    && card.status === 'complete'
    && !card.payload?.markdownArtifact;
  const needsResearchArtifactBackfill =
    card.scope?.opsDomain === 'growth_ops'
    && card.type === 'growth_research'
    && card.status === 'complete'
    && (!card.payload?.gridArtifact || !card.payload?.artifactPayload);
  return (
    card.scope?.opsDomain === 'growth_ops'
    && Boolean(taskId)
    && (
      (card.type === 'worker_dispatch_progress' && !isTerminalCardStatus(card.status))
      || needsContentChainArtifactBackfill
      || needsResearchArtifactBackfill
    )
  );
}

function isInvocationStatusPollableCard(card: RuntimeExtAppCard): boolean {
  const invocationId = String(card.invocationId || '').trim();
  if (!invocationId || isTerminalCardStatus(card.status) || isGrowthWorkerCard(card)) return false;
  if (card.type === 'pending_confirmation' || card.type === 'integration_connect') return false;
  if (card.type === 'worker_dispatch_progress') return true;
  return card.type === 'sync_status' && Boolean(String(card.payload?.capability || '').trim());
}

function mergeGrowthWorkerCardUpdates(
  current: RuntimeExtAppCard[],
  updates: RuntimeExtAppCard[],
): RuntimeExtAppCard[] {
  if (updates.length === 0) return current;

  let next = [...current];
  for (const update of updates) {
    const updateTaskId = getGrowthWorkerTaskId(update);
    next = next.filter((card) => {
      if (card.invocationId !== update.invocationId) return true;
      const taskId = getGrowthWorkerTaskId(card);
      if (!taskId || !updateTaskId) return true;
      return taskId !== updateTaskId;
    });
    next = mergeRuntimeExtAppCards(next, [update]);
  }
  return next;
}

function isTerminalCardStatus(status: RuntimeExtAppCard['status']): boolean {
  return status === 'complete' || status === 'failed' || status === 'dismissed';
}

export function extractExtAppCardsFromSessionRecords(
  sessionId: string,
  records: SessionCardRecord[],
  metadata?: Record<string, unknown> | null,
): RuntimeExtAppCard[] {
  const scope = buildChatCapabilityScopeFromMetadata({
    ...(metadata || {}),
    sessionId: String((metadata as Record<string, unknown> | undefined)?.sessionId || (metadata as Record<string, unknown> | undefined)?.session_id || sessionId).trim() || sessionId,
  });

  let restoredCards: RuntimeExtAppCard[] = [];
  for (const record of records || []) {
    const invocationId = String(record?.invocationId || '').trim();
    if (!invocationId || !Array.isArray(record?.cards)) continue;
    const runtimeCards = record.cards.map((card) => ({
      ...card,
      invocationId,
      scope,
      chainId: null,
    }));
    restoredCards = mergeRuntimeExtAppCards(restoredCards, runtimeCards);
  }
  return restoredCards;
}

// Helper to get pending actions for a session
function getStoredPendingActions(sessionId: string): ActionProposal[] {
  return parseStoredArray<ActionProposal>(readTransientStorageItem(`${PENDING_ACTIONS_KEY}_${sessionId}`));
}

// Helper to save pending actions for a session
function saveStoredPendingActions(sessionId: string, actions: ActionProposal[]): void {
  try {
    if (actions.length === 0) {
      removeTransientStorageItem(`${PENDING_ACTIONS_KEY}_${sessionId}`);
    } else {
      writeTransientStorageItem(`${PENDING_ACTIONS_KEY}_${sessionId}`, JSON.stringify(actions));
    }
  } catch {
    // noop
  }
}

// Helper to delete pending actions for a session
function deleteStoredPendingActions(sessionId: string) {
  removeTransientStorageItem(`${PENDING_ACTIONS_KEY}_${sessionId}`);
}

function sanitizeSessionTitle(title: string): string {
  return title
    .replace(/`+/g, '')
    .replace(/\*\*|__/g, '')
    .replace(/\*|_/g, '')
    .replace(/^#+\s+/g, '')
    .replace(/\[(.*?)\]\([^)]*\)/g, '$1')
    .replace(/^[-*>\s]+/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

const HIDDEN_TOOL_INTENTS_MARKER = '<!--tool_intents_hidden-->';
const HIDDEN_THINK_MARKER = '<!--think_hidden-->';
const ORPHAN_TOOL_INTENT_TAIL_PATTERNS = [
  /["',\s]*"(?:template_id|sender_identity|attach_xlsx|artifact_title|artifact_type|artifact_content|to_email|cc|bcc|subject|body)"\s*:\s*[\s\S]*?\}\s*\]\s*\}\s*$/gi,
  /\b(?:formal_report|internal_update|client_deliverable|brief_summary)\b\s+\b(?:gmail|stimulir)\b\s+\b(?:true|false)\b[\s\S]*?(?:text\/html|text\/markdown|application\/vnd\.stimulir\.[^\s]+)\s*$/gi,
];
const MALFORMED_SEND_EMAIL_INTENT_BLOCK_PATTERNS = [
  /```(?:json)?\s*\{[\s\S]*?"(?:tool(?:_name)?|tol|name)"\s*:\s*"send_via_email"[\s\S]*?\}\s*```/gi,
  /(?:^|\n)\s*(?:json)?\s*\{[\s\S]*?"(?:tool(?:_name)?|tol|name)"\s*:\s*"send_via_email"[\s\S]*?\}\s*(?=\n|$)/gi,
];

function stripHiddenPlanningMarkup(content: string, trimEdges = true): string {
  if (!content) return '';

  let cleaned = String(content);
  const blockPatterns = [
    /<tool_intent_schema\b[^>]*>[\s\S]*?<\/tool_intent_schema>/gi,
    /<tool_intents\b[^>]*>[\s\S]*?<\/tool_intents>/gi,
    /<available_capabilities\b[^>]*>[\s\S]*?<\/available_capabilities>/gi,
    /<minimax:tool_call\b[^>]*>[\s\S]*?<\/minimax:tool_call>/gi,
    /<tool_call\b[^>]*>[\s\S]*?<\/tool_call>/gi,
    /(?:\s*<invoke\b[^>]*>[\s\S]*?<\/invoke>\s*)+/gi,
    /&lt;minimax:tool_call\b[\s\S]*?&lt;\/minimax:tool_call&gt;/gi,
    /&lt;tool_call\b[\s\S]*?&lt;\/tool_call&gt;/gi,
    /(?:\s*&lt;invoke\b[\s\S]*?&lt;\/invoke&gt;\s*)+/gi,
    /\bminimax:tool_call\b\s*(?:<invoke\b[^>]*>[\s\S]*?<\/invoke>\s*)+(?:<\/minimax:tool_call>)?/gi,
    /\btool_call\b\s*(?:<invoke\b[^>]*>[\s\S]*?<\/invoke>\s*)+(?:<\/tool_call>)?/gi,
    /<think\b[^>]*>[\s\S]*?<\/think>/gi,
    /```(?:json)?\s*\{\s*"tool_intents"\s*:\s*\[[\s\S]*?\]\s*\}\s*```/gi,
    /(?:^|\n)\s*\{\s*"tool_intents"\s*:\s*\[[\s\S]*?\]\s*\}\s*(?=\n|$)/gi,
    ...MALFORMED_SEND_EMAIL_INTENT_BLOCK_PATTERNS,
  ];
  for (const pattern of blockPatterns) {
    cleaned = cleaned.replace(pattern, '');
  }
  for (const pattern of ORPHAN_TOOL_INTENT_TAIL_PATTERNS) {
    cleaned = cleaned.replace(pattern, '');
  }

  const partialTagCandidates = [
    '<tool_intent_schema',
    '</tool_intent_schema',
    '<tool_intents',
    '</tool_intents',
    '<available_capabilities',
    '</available_capabilities',
    '<minimax:tool_call',
    '</minimax:tool_call',
    '<tool_call',
    '</tool_call',
    '<invoke',
    '</invoke',
    '<parameter',
    '</parameter',
    '<think',
    '</think',
  ];
  const lowered = cleaned.toLowerCase();
  const lastLt = lowered.lastIndexOf('<');
  if (lastLt >= 0) {
    const tail = lowered.slice(lastLt);
    if (partialTagCandidates.some((candidate) => candidate.startsWith(tail))) {
      const marker = tail.startsWith('<think') || tail.startsWith('</think')
        ? trimEdges
          ? ''
          : HIDDEN_THINK_MARKER
        : '';
      cleaned = `${cleaned.slice(0, lastLt)}${marker}`;
    }
  }

  const lastThinkStart = cleaned.toLowerCase().lastIndexOf('<think');
  const lastThinkClose = cleaned.toLowerCase().lastIndexOf('</think>');
  if (lastThinkStart >= 0 && lastThinkStart > lastThinkClose) {
    cleaned = `${cleaned.slice(0, lastThinkStart)}${trimEdges ? '' : HIDDEN_THINK_MARKER}`;
  }

  for (const [startTag, endTag] of [
    ['<minimax:tool_call', '</minimax:tool_call>'],
    ['<tool_call', '</tool_call>'],
    ['<invoke', '</invoke>'],
  ] as const) {
    const lower = cleaned.toLowerCase();
    const startIndex = lower.lastIndexOf(startTag);
    const closeIndex = lower.lastIndexOf(endTag);
    if (startIndex >= 0 && startIndex > closeIndex) {
      cleaned = cleaned.slice(0, startIndex);
      break;
    }
  }

  const toolIntentBlockStarts = Array.from(
    cleaned.matchAll(/```(?:json)?\s*\{\s*"tool_intents"\s*:|(?:^|\n)\s*\{\s*"tool_intents"\s*:/gi)
  );
  const lastToolIntentStart = toolIntentBlockStarts.at(-1);
  const lastToolIntentIndex = typeof lastToolIntentStart?.index === 'number' ? lastToolIntentStart.index : -1;
  if (lastToolIntentIndex >= 0) {
    const trailing = cleaned.slice(lastToolIntentIndex);
    const hasClosedFencedBlock = /```(?:json)?\s*\{\s*"tool_intents"\s*:\s*\[[\s\S]*?\]\s*\}\s*```/i.test(trailing);
    const hasClosedBareBlock = /\{\s*"tool_intents"\s*:\s*\[[\s\S]*?\]\s*\}\s*$/i.test(trailing);
    if (!hasClosedFencedBlock && !hasClosedBareBlock) {
      cleaned = `${cleaned.slice(0, lastToolIntentIndex)}${trimEdges ? '' : HIDDEN_TOOL_INTENTS_MARKER}`;
    }
  }

  cleaned = cleaned
    .replace(/<\/?tool_intent_schema[^>]*>/gi, '')
    .replace(/<\/?tool_intents[^>]*>/gi, '')
    .replace(/<\/?available_capabilities[^>]*>/gi, '')
    .replace(/&lt;\/?(?:minimax:tool_call|tool_call|invoke|parameter)[\s\S]*?&gt;/gi, '')
    .replace(/<\/?minimax:tool_call[^>]*>/gi, '')
    .replace(/<\/?tool_call[^>]*>/gi, '')
    .replace(/<\/?invoke[^>]*>/gi, '')
    .replace(/<\/?parameter[^>]*>/gi, '')
    .replace(/\bminimax:tool_call\b/gi, '')
    .replace(/<\/?think[^>]*>/gi, '')
    .replace(/\n{3,}/g, '\n\n');

  if (trimEdges) {
    cleaned = cleaned.replaceAll(HIDDEN_TOOL_INTENTS_MARKER, '');
    cleaned = cleaned.replaceAll(HIDDEN_THINK_MARKER, '');
  }

  return trimEdges ? cleaned.trim() : cleaned;
}

function inferArtifactPreferences(
  userText: string,
  taskCount: number = 0,
): {
  artifactType: 'text/html' | 'text/markdown' | typeof GRID_ARTIFACT_MIME;
  visualizationRequired: boolean;
  outputStyle: 'dashboard' | 'document' | 'grid';
} {
  const text = (userText || '').toLowerCase();
  const spreadsheetRequired =
    /\b(excel|spreadsheet|grid|worksheet|cell matrix|tabular)\b/.test(text) ||
    (/\b(stripe|crm|attio|hubspot|salesforce|pipedrive)\b/.test(text) &&
      /\b(json|csv|records?|rows?|columns?)\b/.test(text));
  const visualizationRequired =
    !spreadsheetRequired && /(chart|graph|dashboard|visual|distribution|stacked|plot|matrix)/.test(text);
  const presentationDeliverable =
    /(presentation|deck|slides?|board\s+readout|board\s+update|executive\s+brief|exec\s+brief|one[-\s]?pager)/.test(text);

  // Reports/analysis with attached tasks benefit from styled HTML output
  const analysisWithData =
    taskCount >= 2 &&
    /(analy[sz]e|summar|prioriti[sz]e|rank|report|review|overview|breakdown|assess)/.test(text);

  const needsHtml = visualizationRequired || presentationDeliverable || analysisWithData;
  return {
    artifactType: spreadsheetRequired ? GRID_ARTIFACT_MIME : needsHtml ? 'text/html' : 'text/markdown',
    visualizationRequired,
    outputStyle: spreadsheetRequired ? 'grid' : needsHtml ? 'dashboard' : 'document',
  };
}

function looksLikeFinanceAttioTaskIntent(message: string, attachments?: ChatAttachment[]): boolean {
  const text = String(message || '').trim().toLowerCase();
  if (!text) return false;

  const hasProvider = /\battio\b/.test(text);
  const hasCreateVerb = /\b(create|add|log|open|make|set up|setup)\b/.test(text);
  const hasTaskPhrase = /\b(task|follow-up|follow up|todo|action item)\b/.test(text);
  const mentionsTaskIntent = (hasProvider && hasTaskPhrase) || (hasCreateVerb && hasTaskPhrase) || (hasCreateVerb && hasProvider);
  if (!mentionsTaskIntent) return false;

  if (!attachments || attachments.length === 0) {
    return /\battio\b/.test(text);
  }

  return attachments.some((attachment) => attachment.type === 'task') || /\battio\b/.test(text);
}

function slugifyArtifactIdentifier(value: string): string {
  const slug = String(value || 'finance-artifact')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/(^-|-$)/g, '');
  return slug || 'finance-artifact';
}

function appendStreamChunk(accumulated: string, incoming: string): string {
  const next = String(incoming || '');
  if (!next) return accumulated;
  if (accumulated.includes(HIDDEN_TOOL_INTENTS_MARKER)) {
    const markerIndex = accumulated.indexOf(HIDDEN_TOOL_INTENTS_MARKER);
    const visiblePrefix = accumulated.slice(0, markerIndex);
    const closingMatch = next.match(/^[\s\S]*?\]\s*\}\s*(?:```)?\s*([\s\S]*)$/i);
    if (closingMatch) {
      return stripHiddenPlanningMarkup(visiblePrefix + (closingMatch[1] || ''), false);
    }
    return `${visiblePrefix}${HIDDEN_TOOL_INTENTS_MARKER}`;
  }
  if (!accumulated) return stripHiddenPlanningMarkup(next, false);
  if (next.startsWith(accumulated)) return stripHiddenPlanningMarkup(next, false);
  if (accumulated.endsWith(next)) return stripHiddenPlanningMarkup(accumulated, false);
  const normalize = (value: string) => value.replace(/\s+/g, ' ').trim();
  const normalizedAccumulated = normalize(accumulated);
  const normalizedNext = normalize(next);
  if (normalizedNext && normalizedNext === normalizedAccumulated) {
    // If content is semantically identical but whitespace differs, prefer the richer
    // (more structured) form so markdown/table newlines are not flattened.
    const structureScore = (value: string) => {
      const lineBreaks = (value.match(/\n/g) || []).length;
      const hardWraps = (value.match(/\|/g) || []).length;
      const multiSpaceRuns = (value.match(/\s{2,}/g) || []).length;
      return lineBreaks * 8 + hardWraps * 2 + multiSpaceRuns;
    };
    return stripHiddenPlanningMarkup(
      structureScore(next) >= structureScore(accumulated) ? next : accumulated,
      false,
    );
  }

  // Some providers emit "full text so far" snapshots intermittently.
  // If we can find the full accumulated string inside the incoming chunk,
  // append only the non-overlapping suffix.
  if (next.length >= accumulated.length) {
    const fullMatchIdx = next.lastIndexOf(accumulated);
    if (fullMatchIdx >= 0) {
      const suffix = next.slice(fullMatchIdx + accumulated.length);
      return stripHiddenPlanningMarkup(suffix ? accumulated + suffix : accumulated, false);
    }
  }

  const maxOverlap = Math.min(accumulated.length, next.length);
  for (let overlap = maxOverlap; overlap > 0; overlap -= 1) {
    if (accumulated.slice(-overlap) === next.slice(0, overlap)) {
      return stripHiddenPlanningMarkup(accumulated + next.slice(overlap), false);
    }
  }
  return stripHiddenPlanningMarkup(accumulated + next, false);
}

function hashAttachments(attachments: ChatAttachment[]): string {
  return [...attachments]
    .map((a) => `${a.type}:${a.id}`)
    .sort()
    .join('|');
}

function buildPinnedContextSystemMessage(attachments: ChatAttachment[]): SimpleChatMessage | null {
  if (!attachments || attachments.length === 0) return null;
  const payload = attachments.map((att) => {
    let parsed: any = null;
    if (att.content) {
      try {
        parsed = JSON.parse(att.content);
      } catch {
        parsed = null;
      }
    }

    return {
      id: att.id,
      // A short, human-friendly reference you can use if an identifier is needed.
      // Avoid using raw UUIDs in user-visible output.
      ref: att.id?.slice(0, 8),
      type: att.type,
      name: att.name,
      metadata: att.metadata ?? undefined,
      data: parsed ?? (att.content ? att.content : undefined),
    };
  });

  return {
    role: 'system',
    content:
      'Pinned context: attachments\n' +
      'Instruction: Treat pinned items as source of truth. When referencing pinned items, use their names/summaries and key fields. Avoid raw IDs/UUIDs unless the user explicitly asks.\n\n' +
      JSON.stringify(payload, null, 2),
  };
}

function extractDeveloperWorkerRuntimePrefs(
  attachments?: ChatAttachment[],
): {
  sandboxEnabled: true;
  sandboxMode: 'auto';
  sandboxExecutionTarget?: 'cloud' | 'local_project';
  sandboxPermissionProfile?: 'default' | 'full';
  sandboxWorkspacePath?: string;
} | null {
  if (!attachments || attachments.length === 0) return null;

  for (let index = attachments.length - 1; index >= 0; index -= 1) {
    const attachment = attachments[index];
    if (attachment?.type !== 'developer_worker') continue;

    let payload: Record<string, any> = {};
    if (attachment.content) {
      try {
        const parsed = JSON.parse(attachment.content);
        if (parsed && typeof parsed === 'object') {
          payload = parsed as Record<string, any>;
        }
      } catch {
        payload = {};
      }
    }
    if (attachment.metadata && typeof attachment.metadata === 'object') {
      payload = {
        ...payload,
        ...attachment.metadata,
      };
    }

    const sandboxExecutionTarget =
      payload.executionTarget === 'cloud' || payload.executionTarget === 'local_project'
        ? payload.executionTarget
        : undefined;
    const sandboxPermissionProfile =
      payload.permissionProfile === 'default' || payload.permissionProfile === 'full'
        ? payload.permissionProfile
        : undefined;
    const sandboxWorkspacePath = String(payload.workspacePath || '').trim() || undefined;

    return {
      sandboxEnabled: true,
      sandboxMode: 'auto',
      sandboxExecutionTarget,
      sandboxPermissionProfile,
      sandboxWorkspacePath,
    };
  }

  return null;
}

function mapDeveloperWorkerPermissionMode(
  permissionProfile?: 'default' | 'full'
): 'default' | 'bypass' | undefined {
  if (permissionProfile === 'full') return 'bypass';
  if (permissionProfile === 'default') return 'default';
  return undefined;
}

function buildArtifactBlock(eventArtifact: {
  id?: string;
  identifier?: string;
  title?: string;
  type?: string;
  content?: string;
}): string {
  const identifier = eventArtifact.identifier || eventArtifact.id || 'generated-artifact';
  const title = eventArtifact.title || 'Generated artifact';
  const type = eventArtifact.type || 'text/markdown';
  const content = eventArtifact.content || '';
  return `<antArtifact identifier="${identifier}" type="${type}" title="${title}">\n${content}\n</antArtifact>`;
}

function buildFinanceArtifactBlock(
  title: string,
  payload: Record<string, any>,
  identifier = slugifyArtifactIdentifier(title),
): string {
  return buildArtifactBlock({
    identifier,
    type: FINANCE_ARTIFACT_TYPE,
    title,
    content: JSON.stringify(payload, null, 2),
  });
}

function normalizeAgentChatError(error: unknown, fallback: string): string {
  if (typeof error === 'string') {
    const trimmed = error.trim();
    return trimmed || fallback;
  }
  if (error && typeof error === 'object') {
    const record = error as Record<string, any>;
    if (typeof record.message === 'string' && record.message.trim()) {
      return record.message.trim();
    }
    if (record.message && typeof record.message === 'object') {
      const nestedMessage = normalizeAgentChatError(record.message, '');
      if (nestedMessage) return nestedMessage;
    }
    const responseData = record.response?.data;
    if (responseData && typeof responseData === 'object') {
      const detail = (responseData as Record<string, any>).detail;
      if (typeof detail === 'string' && detail.trim()) return detail.trim();
      if (detail && typeof detail === 'object') {
        const nestedDetail = normalizeAgentChatError(detail, '');
        if (nestedDetail) return nestedDetail;
      }
      const message = (responseData as Record<string, any>).message;
      if (typeof message === 'string' && message.trim()) return message.trim();
      try {
        const serialized = JSON.stringify(responseData);
        if (serialized && serialized !== '{}') return serialized;
      } catch {
        return fallback;
      }
    }
    try {
      const serialized = JSON.stringify(error);
      if (serialized && serialized !== '{}') return serialized;
    } catch {
      return fallback;
    }
  }
  return fallback;
}

function buildAttioPendingConfirmationArtifact(action: ActionProposal): string {
  return buildFinanceArtifactBlock('Pending approval', {
    kind: 'pending_confirmation',
    id: slugifyArtifactIdentifier(`pending-${action.title}`),
    actionLabel: action.title,
    summary: action.description,
    toolName: 'attio',
    expiresAt: 'when the business owner confirms or cancels',
  });
}

function buildAttioActionResultArtifact(
  action: ActionProposal,
  status: 'completed' | 'cancelled' | 'failed',
  detail?: string | null,
  externalUrl?: string | null,
): string {
  return buildFinanceArtifactBlock(`Attio ${status}`, {
    kind: 'action_result',
    id: slugifyArtifactIdentifier(`${status}-${action.title}`),
    status,
    label: action.title,
    target: String(action.payload?.company_name || action.payload?.provider || 'attio'),
    detail: detail || undefined,
    externalUrl: externalUrl || undefined,
  });
}

function composeContentWithArtifact(
  chatContent: string,
  artifact: {
    id?: string;
    identifier?: string;
    title?: string;
    type?: string;
    content?: string;
  } | null,
  trailingChatContent = '',
): string {
  const cleanedChat = stripHiddenPlanningMarkup(chatContent);
  const cleanedTrailing = stripHiddenPlanningMarkup(trailingChatContent);
  if (!artifact) {
    return cleanedTrailing ? `${cleanedChat}${cleanedTrailing}` : cleanedChat;
  }
  const artifactBlock = buildArtifactBlock(artifact);
  const head = cleanedChat ? `${cleanedChat}\n\n${artifactBlock}` : artifactBlock;
  return cleanedTrailing ? `${head}\n\n${cleanedTrailing}` : head;
}

function visibleAssistantText(content: string): string {
  return stripArtifactMarkupFromText(stripHiddenPlanningMarkup(content)).trim();
}

function normalizeComparableAssistantText(content: string): string {
  return visibleAssistantText(content).replace(/\s+/g, ' ').trim();
}

function shouldPreserveExistingArtifactProse(existingContent: string, completionSnapshot: string): boolean {
  const cleanedSnapshot = stripHiddenPlanningMarkup(completionSnapshot);
  if (!/<antArtifact\b/i.test(cleanedSnapshot)) return false;

  const existingVisible = normalizeComparableAssistantText(existingContent);
  if (!existingVisible) return false;

  const snapshotVisible = normalizeComparableAssistantText(cleanedSnapshot);
  if (!snapshotVisible) return true;
  if (snapshotVisible === existingVisible) return false;
  if (snapshotVisible.length >= existingVisible.length) return false;
  return existingVisible.includes(snapshotVisible);
}

function mergeArtifactCompletionSnapshot(existingContent: string, completionSnapshot: string): string {
  const existingVisible = visibleAssistantText(existingContent);
  const cleanedSnapshot = stripHiddenPlanningMarkup(completionSnapshot).trim();
  if (!existingVisible) return cleanedSnapshot;
  if (!cleanedSnapshot) return stripHiddenPlanningMarkup(existingContent).trim();

  const firstArtifactIndex = cleanedSnapshot.search(/<antArtifact\b/i);
  if (firstArtifactIndex < 0) return cleanedSnapshot;

  const artifactAndTrailingContent = cleanedSnapshot.slice(firstArtifactIndex).trim();
  if (!artifactAndTrailingContent) return existingVisible;
  return `${existingVisible}\n\n${artifactAndTrailingContent}`;
}

// Generate title from first message (fallback)
function generateSessionTitleFallback(messages: ChatMessage[]): string {
  const firstUserMsg = messages.find(m => m.role === 'user');
  if (firstUserMsg?.content) {
    const title = sanitizeSessionTitle(firstUserMsg.content).slice(0, 40);
    return title.length < firstUserMsg.content.length ? `${title}...` : title;
  }
  return 'New conversation';
}

  // Save the lightweight local draft index plus transient in-tab transcript cache.
function saveConversationToStorage(
  sessionId: string,
  messages: ChatMessage[],
  details?: {
    title?: string;
    summary?: string;
  }
) {
  // Save messages
  saveStoredMessages(sessionId, messages);

  // Update session metadata
  const sessions = getStoredSessions();
  const sessionIndex = sessions.findIndex(s => s.id === sessionId);
  if (sessionIndex >= 0) {
    sessions[sessionIndex].messageCount = messages.length;
    sessions[sessionIndex].updatedAt = new Date().toISOString();
    if (details?.title) {
      sessions[sessionIndex].title = details.title;
    }
    if (details?.summary) {
      sessions[sessionIndex].metadata = {
        ...sessions[sessionIndex].metadata,
        summary: details.summary,
      };
    }
    saveStoredSessions(sessions);
  }
}

async function saveConversationWithGeneratedTitle(
  sessionId: string,
  allMessages: ChatMessage[],
  userContent: string,
  assistantContent: string,
  isFirstResponse: boolean,
  transport: 'finance' | 'engineering' | 'growth' | 'legal' = 'finance'
) {
  if (!isFirstResponse) {
    saveConversationToStorage(sessionId, allMessages);
    return;
  }

  // Unit tests (and some offline dev flows) run without a backend. Avoid hanging on
  // the summary endpoint and fall back to local title/summary derivation.
  if (import.meta.env.MODE === 'test') {
    const cleanedAssistant = stripArtifactMarkupFromText(assistantContent || '').replace(/\s+/g, ' ').trim();
    const fallback = parseSessionSummaryResponse(undefined, userContent, cleanedAssistant);
    saveConversationToStorage(sessionId, allMessages, {
      title: sanitizeSessionTitle(fallback.title || generateSessionTitleFallback(allMessages)).slice(0, 50),
      summary: fallback.summary,
    });
    return;
  }

  // Non-finance transports do not use finance-chat session-summary.
  if (transport !== 'finance') {
    const cleanedAssistant = stripArtifactMarkupFromText(assistantContent || '').replace(/\s+/g, ' ').trim();
    const fallback = parseSessionSummaryResponse(undefined, userContent, cleanedAssistant);
    saveConversationToStorage(sessionId, allMessages, {
      title: sanitizeSessionTitle(fallback.title || generateSessionTitleFallback(allMessages)).slice(0, 50),
      summary: fallback.summary,
    });
    return;
  }

  try {
    const sessions = getStoredSessions();
    const sessionMeta = sessions.find((s) => s.id === sessionId)?.metadata;
    const cleanedAssistant = stripArtifactMarkupFromText(assistantContent || '').replace(/\s+/g, ' ').trim();
    const assistantForSummary = cleanedAssistant.slice(0, 800);

    const summaryResponse = await financeChatApi.sessionSummary({
      user_content: (userContent || '').slice(0, 1200),
      assistant_content: assistantForSummary,
      context: {
        month_key: sessionMeta?.monthKey,
        operation_type: sessionMeta?.operationType,
      },
    });

    const generated = parseSessionSummaryResponse(
      summaryResponse?.success ? JSON.stringify({ title: summaryResponse.title, summary: summaryResponse.summary }) : undefined,
      userContent,
      cleanedAssistant
    );
    saveConversationToStorage(sessionId, allMessages, {
      title: sanitizeSessionTitle(generated.title).slice(0, 50),
      summary: generated.summary,
    });
  } catch {
    const cleanedAssistant = stripArtifactMarkupFromText(assistantContent || '').replace(/\s+/g, ' ').trim();
    const fallback = parseSessionSummaryResponse(undefined, userContent, cleanedAssistant);
    saveConversationToStorage(sessionId, allMessages, {
      title: sanitizeSessionTitle(fallback.title || generateSessionTitleFallback(allMessages)).slice(0, 50),
      summary: fallback.summary,
    });
  }
}

export function useAgentChat(options: UseAgentChatOptions = {}): UseAgentChatReturn {
  const {
    sessionId: initialSessionId,
    mode: initialMode = 'browser',
    platformModelMode: initialPlatformModelMode = 'llm_direct',
    transport = 'finance',
    autoConnect = true,
    onMessage,
    onStreamEvent,
    onError,
    onSessionChange,
  } = options;

  // State
  const [session, setSession] = useState<ChatSession | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [isConnected, setIsConnected] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [isStreaming, setIsStreaming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [streamingMessageId, setStreamingMessageId] = useState<string | null>(null);
  const [queuedChatRuns, setQueuedChatRuns] = useState<ChatRun[]>([]);
  const [useSimpleMode, setUseSimpleMode] = useState(true); // Active streaming path with DB-backed session restore
  const [useStreaming, setUseStreaming] = useState(true);
  const [pendingActions, _setPendingActions] = useState<ActionProposal[]>([]); // Proposed actions awaiting confirmation
  const [extAppCards, _setExtAppCards] = useState<RuntimeExtAppCard[]>([]);

  // Wrapped setters that auto-persist to localStorage
  const sessionIdRef = useRef<string | null>(null);
  const setPendingActions: typeof _setPendingActions = useCallback((value) => {
    _setPendingActions((prev) => {
      const next = typeof value === 'function' ? value(prev) : value;
      const sid = sessionIdRef.current;
      if (sid) saveStoredPendingActions(sid, next);
      return next;
    });
  }, []);
  const setExtAppCards: typeof _setExtAppCards = useCallback((value) => {
    _setExtAppCards((prev) => {
      const next = typeof value === 'function' ? value(prev) : value;
      const sid = sessionIdRef.current;
      if (sid) saveStoredExtAppCards(sid, next);
      return next;
    });
  }, []);

  const persistArtifact = useCallback(async (payload: {
    messageId: string;
    artifactId: string;
    title: string;
    type: string;
    content: string;
  }): Promise<ChatMessage | null> => {
    const currentSessionId = sessionRef.current?.id || session?.id || '';
    if (!currentSessionId) return null;
    const persistedMessage = await chatSessionsApi.persistArtifact(currentSessionId, payload);
    if (!persistedMessage?.id) return null;
    const hydratedMessage = hydrateMessageTranscript(persistedMessage);

    let nextMessages: ChatMessage[] = [];
    setMessages((prev) => {
      nextMessages = prev.map((message) =>
        message.id === hydratedMessage.id ? hydratedMessage : message
      );
      return nextMessages;
    });

    if (nextMessages.length > 0) {
      conversationRef.current = nextMessages.map((message) => ({
        role: message.role as 'user' | 'assistant' | 'system',
        content: message.content,
      }));
      if (useSimpleMode) {
        saveConversationToStorage(currentSessionId, nextMessages);
      }
    }

    return hydratedMessage;
  }, [session?.id, useSimpleMode]);

  type NotionPickerState = {
    businessProfileId: string;
    domain: OpsDomainTag;
    instruction: string;
    query: string;
    results: NotionTarget[];
  };
  const [notionPicker, setNotionPicker] = useState<NotionPickerState | null>(null);

  // Auto mode state
  const [autoModeSessionId, setAutoModeSessionId] = useState<string | null>(null);
  const [autoExecuteEnabled, setAutoExecuteEnabled] = useState(false);
  const [autoModeAction, setAutoModeAction] = useState<AutoModeActionProposal | null>(null);
  const [lastIntentType, setLastIntentType] = useState<string | null>(null);
  const [isAutoExecuting, setIsAutoExecuting] = useState(false);
  const [autoExecutionId, setAutoExecutionId] = useState<string | null>(null);

  // Browser mode state
  const [isBrowserExecuting, setIsBrowserExecuting] = useState(false);
  const [browserExecutionId, setBrowserExecutionId] = useState<string | null>(null);
  const [browserVncUrl, setBrowserVncUrl] = useState<string | null>(null);
  const [browserVncInfo, setBrowserVncInfo] = useState<BrowserVncUrlResponse | null>(null);

  // Code mode state
  const [isCodeExecuting, setIsCodeExecuting] = useState(false);
  const [codeExecutionId, setCodeExecutionId] = useState<string | null>(null);
  const [lastGeneratedCode, setLastGeneratedCode] = useState<string | null>(null);
  const [selectedModel, setSelectedModel] = useState<string>('MiniMaxAI/MiniMax-M2.5');
  type BranchRunOptions = {
    branchId: string;
    replyToMessageId: string;
    editedFromMessageId?: string | null;
    regeneratedFromMessageId?: string | null;
    skipUserAppend?: boolean;
    messages?: SimpleChatMessage[];
  };
  type SendMessageOptions = {
    attachmentsMode?: 'per_message' | 'pinned';
    systemPreamble?: string;
    branchRun?: BranchRunOptions;
    reasoningEffort?: ReasoningEffort;
  };

  useEffect(() => {
    if (!sessionRef.current) return;
    const nextContext = mergeContextWithPlatformModelMode(sessionRef.current.context, initialPlatformModelMode as PlatformModelMode);
    const nextMetadata = (nextContext?.metadata || {}) as Record<string, any>;
    if (nextMetadata.platformModelMode === sessionRef.current.context?.metadata?.platformModelMode) return;

    const nextSession: ChatSession = {
      ...sessionRef.current,
      context: nextContext,
    };
    sessionRef.current = nextSession;
    setSession(nextSession);
    syncStoredSessionPlatformModelMode(nextSession.id, initialPlatformModelMode as PlatformModelMode);
  }, [initialPlatformModelMode]);

  // Refs
  const streamRef = useRef<ReturnType<typeof createChatStream> | null>(null);
  const sessionRef = useRef<ChatSession | null>(null);
  const messagesRef = useRef<ChatMessage[]>([]);
  const lastMessageRef = useRef<{
    content: string;
    attachments?: ChatAttachment[];
    opts?: SendMessageOptions;
  } | null>(null);
  const conversationRef = useRef<SimpleChatMessage[]>([]);
  const pendingActionsRef = useRef<ActionProposal[]>([]);
  const notionPickerRef = useRef<NotionPickerState | null>(null);
  const toolContextInjectedRef = useRef<Set<string>>(new Set());
  const abortControllerRef = useRef<AbortController | null>(null);
  const activeDurableRunIdRef = useRef<string | null>(null);
  const activeDurableRunSnapshotRef = useRef<ChatRun | null>(null);
  const durableRunPollTimerRef = useRef<number | null>(null);
  const durableRunEventControllerRef = useRef<AbortController | null>(null);
  const durableHydrationTimerRef = useRef<number | null>(null);
  const pinnedAttachmentsHashRef = useRef<string | null>(null);
  const systemPreambleHashRef = useRef<string | null>(null);

  useEffect(() => {
    messagesRef.current = messages;
  }, [messages]);

  const clearDurableRunPolling = useCallback(() => {
    if (durableRunPollTimerRef.current !== null) {
      window.clearTimeout(durableRunPollTimerRef.current);
      durableRunPollTimerRef.current = null;
    }
    if (durableHydrationTimerRef.current !== null) {
      window.clearTimeout(durableHydrationTimerRef.current);
      durableHydrationTimerRef.current = null;
    }
    if (durableRunEventControllerRef.current) {
      durableRunEventControllerRef.current.abort();
      durableRunEventControllerRef.current = null;
    }
    activeDurableRunSnapshotRef.current = null;
  }, []);

  const applyDurableLiveLatency = useCallback((items: ChatMessage[], run?: ChatRun | null): ChatMessage[] => {
    if (!run || DURABLE_CHAT_TERMINAL_STATUSES.has(String(run.status))) return items;
    const runStartedAt = String(run?.started_at || run?.created_at || '').trim();
    if (!runStartedAt) return items;
    const runId = String(run.id || '').trim();
    let targetIndex = -1;
    let latestStreamingAssistantIndex = -1;
    const streamingAssistantIndexes = new Set<number>();

    items.forEach((message, index) => {
      if (message.role !== 'assistant' || message.status !== 'streaming') return;
      streamingAssistantIndexes.add(index);
      latestStreamingAssistantIndex = index;
      if (runId && getMessageDurableRunId(message) === runId) {
        targetIndex = index;
      }
    });

    if (streamingAssistantIndexes.size === 0) return items;
    if (targetIndex < 0) targetIndex = latestStreamingAssistantIndex;
    const completedAt = new Date().toISOString();

    return items.map((message, index) => {
      if (message.role !== 'assistant' || message.status !== 'streaming') return message;
      if (index !== targetIndex) {
        return settleDormantDurableStreamMessage(message, completedAt);
      }
      const next: ChatMessage = { ...message };
      next.metadata = mergeMessageMetadata(message, {
        durableRunId: runId || undefined,
        durableRunStatus: run.status,
        queuePosition: run.queue_position,
      });
      if (!next.thinkingStartedAt && typeof next.thinkingDurationMs !== 'number') {
        next.thinkingStartedAt = runStartedAt;
      }
      if (next.activity && !next.activityStartedAt) {
        next.activityStartedAt = runStartedAt;
      }
      return next;
    });
  }, []);

  const refreshQueuedChatRuns = useCallback(async (sessionId?: string | null): Promise<ChatRun[]> => {
    const cleanSessionId = String(sessionId || sessionRef.current?.id || session?.id || '').trim();
    if (!DURABLE_CHAT_RUNS_ENABLED || !cleanSessionId) {
      setQueuedChatRuns([]);
      return [];
    }
    const rows = await chatRunsApi.list({
      session_key: cleanSessionId,
      status: 'queued',
      limit: 20,
    });
    setQueuedChatRuns(rows);
    return rows;
  }, [session?.id]);

  const hydrateDurableSession = useCallback(async (sessionId: string, activeRun?: ChatRun | null): Promise<boolean> => {
    const persistedSession = await chatSessionsApi.getByKey(sessionId);
    if (sessionRef.current?.id !== sessionId) return false;

    const storedMessages = getStoredMessages(sessionId);
    const hydratedMessages = (persistedSession.messages || []).map((message) =>
      hydrateMessageTranscript(message)
    );
    const hydratedMetadata: Record<string, unknown> = {
      ...((sessionRef.current?.context?.metadata || {}) as Record<string, unknown>),
      ...((persistedSession.context?.metadata || {}) as Record<string, unknown>),
      platformModelMode:
        (persistedSession.context?.metadata as Record<string, unknown> | undefined)?.platformModelMode ||
        sessionRef.current?.context?.metadata?.platformModelMode ||
        initialPlatformModelMode,
    };
    const finalMessages = applyDurableLiveLatency(
      mergeLocalRichParts(hydratedMessages, storedMessages),
      activeRun,
    );
    const nextSession: ChatSession = {
      ...persistedSession,
      context: {
        ...(persistedSession.context || {}),
        metadata: hydratedMetadata,
      },
      messages: finalMessages,
    };
    sessionRef.current = nextSession;
    setSession(nextSession);
    setMessages(finalMessages);
    conversationRef.current = finalMessages.map((message) => ({
      role: message.role as 'user' | 'assistant' | 'system',
      content: message.content,
    }));
    const restoredCards = restorePersistentExtAppCards(
      sessionId,
      finalMessages,
      hydratedMetadata,
    );
    setExtAppCards(restoredCards);
    saveConversationToStorage(sessionId, finalMessages, {
      title: nextSession.title,
      summary: String(hydratedMetadata.summary || ''),
    });
    onSessionChange?.(nextSession);
    return true;
  }, [applyDurableLiveLatency, initialPlatformModelMode, onSessionChange, setExtAppCards]);

  const startDurableRunPolling = useCallback((runId: string, sessionId: string) => {
    const cleanRunId = String(runId || '').trim();
    const cleanSessionId = String(sessionId || '').trim();
    if (!cleanRunId || !cleanSessionId) return;

    clearDurableRunPolling();
    activeDurableRunIdRef.current = cleanRunId;
    setIsStreaming(true);

    const applyLiveRunEvent = (runEvent: import('../api/agent-chat').ChatRunEvent) => {
      const payload = asRecord(runEvent.payload) || {};
      const eventData = asRecord(payload.data) || {};
      const eventType = String(payload.type || runEvent.event_type || '').trim();
      const createdAt = String(runEvent.created_at || '').trim() || new Date().toISOString();
      const toolCallId = String(
        payload.tool_call_id || eventData.tool_call_id || payload.toolCall?.id || eventData.toolCall?.id || ''
      ).trim();
      const toolCallName = String(
        payload.tool_name || eventData.tool_name || payload.toolCall?.name || eventData.toolCall?.name || 'tool'
      ).trim() || 'tool';

      setMessages(prev => prev.map((msg) => {
        if (String(getMessageMetadata(msg).durableRunId || '') !== cleanRunId) return msg;

        let next: ChatMessage = { ...msg };
        const upsertEvent = (
          patch: ChatStreamEvent,
          options: { completeOtherKind?: ChatStreamEvent['kind'] } = {},
        ) => {
          next = {
            ...next,
            streamEvents: upsertChatStreamEvent(
              next.streamEvents,
              patch,
              { ...options, nowIso: createdAt },
            ),
          };
        };
        const completeEvent = (
          id: string,
          status: ChatStreamEvent['status'] = 'complete',
        ) => {
          next = {
            ...next,
            streamEvents: completeChatStreamEvent(next.streamEvents, id, status, createdAt),
          };
        };

        if (eventType === 'skill_matched' || eventType === 'skill_activated') {
          const skillName = String(payload.skill_name || payload.skill_id || '').trim();
          const skillId = String(payload.skill_id || '').trim();
          const skillVersion = String(payload.skill_version || '').trim();
          if (skillName) {
            next = {
              ...next,
              skillName,
              metadata: mergeMessageMetadata(next, {
                skillName,
                ...(skillId ? { skillId } : {}),
                ...(skillVersion ? { skillVersion } : {}),
              }),
            };
            upsertEvent({
              id: `skill:${skillId || skillName}`,
              kind: 'skill',
              label: skillName,
              detail: skillVersion ? `v${skillVersion}` : undefined,
              status: 'active',
              startedAt: createdAt,
            });
          }
          return next;
        }

        if (eventType === 'runtime_selected') {
          const runtimeLabel = String(payload.runtime_label || eventData.runtime_label || '').trim();
          const runtimeLane = String(payload.runtime_lane || eventData.runtime_lane || '').trim();
          if (runtimeLabel || runtimeLane) {
            next = {
              ...next,
              runtimeLabel: runtimeLabel || next.runtimeLabel,
              runtimeLane: runtimeLane || next.runtimeLane,
            };
            upsertEvent({
              id: `runtime:${runtimeLane || runtimeLabel}`,
              kind: 'runtime',
              label: runtimeLabel || runtimeLane,
              detail: runtimeLane && runtimeLabel && runtimeLane !== runtimeLabel ? runtimeLane : undefined,
              status: 'active',
              startedAt: createdAt,
            });
          }
          return next;
        }

        if (eventType === 'phase') {
          const phase = String(payload.phase || eventData.phase || '').trim();
          const label = formatStreamPhase(phase);
          const detail = describeAnalysisPhase(phase);
          if (label) {
            next = {
              ...next,
              activity: label,
              activityStartedAt: next.activity === label ? next.activityStartedAt : createdAt,
            };
            upsertEvent(
              {
                id: `phase:${String(phase || label).trim().toLowerCase()}`,
                kind: 'phase',
                label,
                detail: detail || undefined,
                status: 'active',
                startedAt: createdAt,
              },
              { completeOtherKind: 'phase' },
            );
          }
          return next;
        }

        if (eventType === 'reasoning_delta') {
          const delta = String(payload.reasoning || payload.content || eventData.reasoning || eventData.content || '');
          if (!delta) return next;
          // Reasoning IS part of Planning in product narrative — don't let it
          // steal the activity chip from product-phase events.
          const productNarrativePhases = new Set([
            'Planning',
            'Using code-runtime',
            'Creating artifact',
            'Waiting for input',
            'Finalizing',
          ]);
          const keepActivity = productNarrativePhases.has(String(next.activity || ''));
          const reasoning = appendStreamChunk(String(next.thinking || next.reasoning || ''), delta);
          const parts = removeAnalysisParts(next.contentParts || []);
          const reasoningIndex = parts.findLastIndex((part) => part.type === 'reasoning');
          if (reasoningIndex >= 0) {
            const reasoningPart = parts[reasoningIndex] as { type: 'reasoning'; text: string; streaming?: boolean };
            parts[reasoningIndex] = {
              ...reasoningPart,
              text: appendStreamChunk(String(reasoningPart.text || ''), delta),
              streaming: true,
            };
          } else {
            parts.push({ type: 'reasoning', text: delta, streaming: true });
          }
          return {
            ...next,
            thinking: reasoning,
            thinkingStartedAt: next.thinkingStartedAt || createdAt,
            activity: keepActivity ? next.activity : 'Reasoning',
            activityStartedAt: keepActivity
              ? next.activityStartedAt
              : (next.activity === 'Reasoning' ? next.activityStartedAt : createdAt),
            contentParts: parts,
          };
        }

        if (eventType === 'reasoning_done') {
          return {
            ...next,
            contentParts: (next.contentParts || [])
              .filter((part) => !(part.type === 'reasoning' && !String(part.text || '').trim()))
              .map((part) => part.type === 'reasoning' ? { ...part, streaming: false } : part),
          };
        }

        if (eventType === 'content' || eventType === 'message_delta' || eventType === 'item.delta') {
          const delta = String(
            payload.content || payload.delta || eventData.content || eventData.delta || ''
          );
          if (!delta) return next;
          if (isReasoningStreamContent(payload, eventData)) {
            const productNarrativePhases = new Set([
              'Planning',
              'Using code-runtime',
              'Creating artifact',
              'Waiting for input',
              'Finalizing',
            ]);
            const keepActivity = productNarrativePhases.has(String(next.activity || ''));
            const reasoning = appendStreamChunk(String(next.thinking || next.reasoning || ''), delta);
            const parts = removeAnalysisParts(next.contentParts || []);
            const reasoningIndex = parts.findLastIndex((part) => part.type === 'reasoning');
            if (reasoningIndex >= 0) {
              const reasoningPart = parts[reasoningIndex] as { type: 'reasoning'; text: string; streaming?: boolean };
              parts[reasoningIndex] = {
                ...reasoningPart,
                text: appendStreamChunk(String(reasoningPart.text || ''), delta),
                streaming: true,
              };
            } else {
              parts.push({ type: 'reasoning', text: delta, streaming: true });
            }
            return {
              ...next,
              thinking: reasoning,
              thinkingStartedAt: next.thinkingStartedAt || createdAt,
              activity: keepActivity ? next.activity : 'Reasoning',
              activityStartedAt: keepActivity
                ? next.activityStartedAt
                : (next.activity === 'Reasoning' ? next.activityStartedAt : createdAt),
              contentParts: parts,
            };
          }
          const content = appendStreamChunk(String(next.content || ''), stripHiddenPlanningMarkup(delta));
          const parts = [...(next.contentParts || [])];
          const lastPart = parts[parts.length - 1];
          if (lastPart?.type === 'text') {
            parts[parts.length - 1] = {
              ...lastPart,
              text: appendStreamChunk(String(lastPart.text || ''), stripHiddenPlanningMarkup(delta)),
              streaming: true,
            };
          } else {
            parts.push({ type: 'text', text: stripHiddenPlanningMarkup(delta), streaming: true });
          }
          return { ...next, content, contentParts: parts };
        }

        if (eventType === 'tool_call_start') {
          upsertEvent({
            id: `tool:${toolCallId || toolCallName}`,
            kind: 'tool',
            label: `Using ${toolCallName}`,
            status: 'running',
            startedAt: createdAt,
          });
          return {
            ...next,
            activity: `Using Tool: ${toolCallName}`,
            activityStartedAt: createdAt,
          };
        }

        if (eventType === 'tool_call_result') {
          completeEvent(`tool:${toolCallId || toolCallName}`, 'complete');
          return next;
        }

        if (eventType === 'tool_call_error') {
          upsertEvent({
            id: `tool:${toolCallId || toolCallName}`,
            kind: 'tool',
            label: `Using ${toolCallName}`,
            detail: String(payload.error || eventData.error || 'Tool call failed'),
            status: 'error',
            startedAt: createdAt,
          });
          return next;
        }

        if (eventType === 'status_update') {
          const label = String(payload.label || eventData.label || '').trim();
          const detail = String(payload.detail || eventData.detail || '').trim();
          if (label) {
            upsertEvent({
              id: `status:${String(payload.task_id || payload.taskId || eventData.task_id || eventData.taskId || label).trim()}`,
              kind: 'status',
              label,
              detail: detail || undefined,
              status: 'active',
              startedAt: createdAt,
            });
            return {
              ...next,
              activity: label,
              activityStartedAt: next.activity === label ? next.activityStartedAt : createdAt,
            };
          }
          return next;
        }

        if (eventType === 'artifact_start') {
          const artifact = asRecord(payload.artifact) || {};
          const artifactId = String(artifact.identifier || artifact.id || 'generated').trim();
          const title = String(artifact.title || 'Generating artifact').trim();
          upsertEvent({
            id: `artifact:${artifactId}`,
            kind: 'artifact',
            label: title,
            detail: String(artifact.type || '').trim() || undefined,
            status: 'running',
            startedAt: createdAt,
          });
          return {
            ...next,
            activity: 'Generating Artifact',
            activityStartedAt: createdAt,
          };
        }

        if (eventType === 'artifact_complete' || eventType === 'widget_block') {
          const artifact = asRecord(payload.artifact) || {};
          const artifactId = String(artifact.identifier || artifact.id || 'generated').trim();
          completeEvent(`artifact:${artifactId}`, 'complete');
          return next;
        }

        if (eventType === 'agent_input_request') {
          const requestId = String(payload.request_id || eventData.request_id || 'agent').trim() || 'agent';
          const note = String(payload.message || payload.content || 'Agent requested additional input.');
          upsertEvent({
            id: `input:${requestId}`,
            kind: 'input',
            label: 'Waiting for input',
            detail: note,
            status: 'blocked',
            startedAt: createdAt,
          });
          return {
            ...next,
            activity: 'Waiting For Input',
            activityStartedAt: createdAt,
          };
        }

        if (eventType === 'agent_input_resolved') {
          const requestId = String(payload.request_id || eventData.request_id || 'agent').trim() || 'agent';
          completeEvent(`input:${requestId}`, 'complete');
          return next;
        }

        return next;
      }));
    };

    const hydrateFromLiveEvent = () => {
      if (activeDurableRunIdRef.current !== cleanRunId) return;
      if (durableHydrationTimerRef.current !== null) {
        window.clearTimeout(durableHydrationTimerRef.current);
      }
      durableHydrationTimerRef.current = window.setTimeout(() => {
        durableHydrationTimerRef.current = null;
        if (activeDurableRunIdRef.current !== cleanRunId) return;
        const runSnapshot = activeDurableRunSnapshotRef.current || ({
          id: cleanRunId,
          session_key: cleanSessionId,
          domain: 'finance',
          mode: 'chat',
          status: 'running',
          queue_position: 0,
          stop_requested: false,
          created_at: new Date().toISOString(),
        } as ChatRun);
        void hydrateDurableSession(cleanSessionId, runSnapshot).catch(() => false);
      }, 120);
    };

    const poll = async () => {
      if (activeDurableRunIdRef.current !== cleanRunId) return;
      try {
        const [runResult] = await Promise.allSettled([
          chatRunsApi.get(cleanRunId),
        ]);
        if (activeDurableRunIdRef.current !== cleanRunId) return;

        const run = runResult.status === 'fulfilled' ? runResult.value : null;
        activeDurableRunSnapshotRef.current = run;
        await Promise.allSettled([
          hydrateDurableSession(cleanSessionId, run).catch(() => false),
          refreshQueuedChatRuns(cleanSessionId).catch(() => []),
        ]);
        if (activeDurableRunIdRef.current !== cleanRunId) return;

        if (run && DURABLE_CHAT_TERMINAL_STATUSES.has(String(run.status))) {
          activeDurableRunIdRef.current = null;
          clearDurableRunPolling();
          await hydrateDurableSession(cleanSessionId, run).catch(() => false);
          await refreshQueuedChatRuns(cleanSessionId).catch(() => []);
          setIsStreaming(false);
          setIsLoading(false);
          setStreamingMessageId(null);
          return;
        }
      } catch (error) {
        console.debug('[useAgentChat] Durable chat run polling failed', error);
      }

      if (activeDurableRunIdRef.current === cleanRunId) {
        durableRunPollTimerRef.current = window.setTimeout(poll, 1000);
      }
    };

    const eventController = new AbortController();
    durableRunEventControllerRef.current = eventController;
    void chatRunsApi.streamEvents(cleanRunId, {
      signal: eventController.signal,
      onEvent: (event) => {
        if (activeDurableRunIdRef.current !== cleanRunId) return;
        applyLiveRunEvent(event);
        if (DURABLE_CHAT_TERMINAL_STATUSES.has(String(event.event_type))) {
          void poll();
          return;
        }
        hydrateFromLiveEvent();
      },
      onError: (message) => {
        if (!eventController.signal.aborted) {
          console.debug('[useAgentChat] Durable chat run event stream failed', message);
        }
      },
    }).catch((error) => {
      if (!eventController.signal.aborted) {
        console.debug('[useAgentChat] Durable chat run event stream unavailable', error);
      }
    });

    void poll();
  }, [clearDurableRunPolling, hydrateDurableSession, refreshQueuedChatRuns]);

  useEffect(() => {
    if (!DURABLE_CHAT_RUNS_ENABLED || !useSimpleMode || initialMode !== 'chat' || !session?.id) return;
    let cancelled = false;
    void (async () => {
      try {
        await refreshQueuedChatRuns(session.id).catch(() => []);
        const activeRuns = await chatRunsApi.list({
          session_key: session.id,
          status: 'queued,running,stopping',
          limit: 1,
        });
        if (cancelled || !activeRuns.length) return;
        startDurableRunPolling(activeRuns[0].id, session.id);
      } catch (error) {
        console.debug('[useAgentChat] Durable chat run resume unavailable', error);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [initialMode, refreshQueuedChatRuns, session?.id, startDurableRunPolling, useSimpleMode]);

  // Handle stream events
  const handleStreamEvent = useCallback((event: StreamEvent) => {
    onStreamEvent?.(event);

    switch (event.type) {
      case 'message_start':
        setIsStreaming(true);
        setStreamingMessageId(event.messageId || null);
        {
          const initialContent = stripHiddenPlanningMarkup(event.data.content || '');
          const newMessage: ChatMessage = {
            id: event.messageId || `msg-${Date.now()}`,
            sessionId: event.sessionId,
            role: 'assistant',
            content: initialContent,
            status: 'streaming',
            createdAt: event.timestamp,
            contentParts: initialContent ? [{ type: 'text', text: initialContent, streaming: true }] : [],
            streamEvents: [],
          };
          setMessages(prev => [...prev, newMessage]);
          onMessage?.(newMessage);
        }
        break;

      case 'message_delta':
        if (event.messageId && event.data.content) {
          setMessages(prev => prev.map(msg => {
            if (msg.id !== event.messageId) return msg;
            const newContent = appendStreamChunk(String(msg.content || ''), String(event.data.content || ''));
            // Also update contentParts — append to last text part or create one
            const parts = [...(msg.contentParts || [])];
            const lastPart = parts[parts.length - 1];
            if (lastPart && lastPart.type === 'text') {
              parts[parts.length - 1] = { ...lastPart, text: newContent, streaming: true };
            } else {
              parts.push({ type: 'text', text: String(event.data.content || ''), streaming: true });
            }
            return { ...msg, content: newContent, contentParts: parts };
          }));
        }
        break;

      case 'message_complete':
        setIsStreaming(false);
        setStreamingMessageId(null);
        if (event.messageId) {
          const completedAtMs = event.timestamp ? Date.parse(event.timestamp) : Date.now();
          setMessages(prev => prev.map(msg => {
            if (msg.id !== event.messageId) return msg;
            const sanitizedContent = stripHiddenPlanningMarkup(String(msg.content || ''));
            // Mark all streaming parts as complete
            const parts = (msg.contentParts || []).map(p =>
              p.type === 'text'
                ? { ...p, text: sanitizedContent, streaming: false }
                : ('streaming' in p ? { ...p, streaming: false } : p)
            );
            return {
              ...msg,
              content: sanitizedContent,
              status: 'complete' as MessageStatus,
              completedAt: event.timestamp,
              thinkingDurationMs:
                msg.thinkingStartedAt
                  ? Math.max(0, completedAtMs - Date.parse(msg.thinkingStartedAt))
                  : msg.thinkingDurationMs,
              contentParts: parts,
              streamEvents: (msg.streamEvents || []).map((streamEvent) =>
                isTerminalStreamEventStatus(streamEvent.status)
                  ? streamEvent
                  : {
                      ...streamEvent,
                      status: 'complete' as const,
                      completedAt: streamEvent.completedAt || event.timestamp,
                      updatedAt: event.timestamp,
                    }
              ),
            };
          }));
        }
        break;

      case 'runtime_selected': {
        const runtimeLabel = String(event.runtime_label || event.data?.runtime_label || '').trim();
        const runtimeLane = String(event.runtime_lane || event.data?.runtime_lane || '').trim();
        if (event.messageId && (runtimeLabel || runtimeLane)) {
          setMessages(prev => prev.map(msg =>
            msg.id === event.messageId
              ? {
                  ...msg,
                  runtimeLabel: runtimeLabel || msg.runtimeLabel,
                  runtimeLane: runtimeLane || msg.runtimeLane,
                  streamEvents: upsertChatStreamEvent(msg.streamEvents, {
                    id: `runtime:${runtimeLane || runtimeLabel}`,
                    kind: 'runtime',
                    label: runtimeLabel || runtimeLane,
                    detail: runtimeLane && runtimeLabel && runtimeLane !== runtimeLabel ? runtimeLane : undefined,
                    status: 'active',
                    startedAt: event.timestamp,
                  }, { nowIso: event.timestamp }),
                }
              : msg
          ));
        }
        break;
      }

      case 'skill_matched':
      case 'skill_activated': {
        const skillName = String(event.skill_name || event.skill_id || '').trim();
        if (event.messageId && skillName) {
          setMessages(prev => prev.map(msg =>
            msg.id === event.messageId
              ? {
                  ...msg,
                  skillName,
                  streamEvents: upsertChatStreamEvent(msg.streamEvents, {
                    id: `skill:${String(event.skill_id || skillName).trim() || skillName}`,
                    kind: 'skill',
                    label: skillName,
                    status: 'active',
                    startedAt: event.timestamp,
                  }, { nowIso: event.timestamp }),
                }
              : msg
          ));
        }
        break;
      }

      case 'reasoning_start':
        // Wait for actual reasoning deltas before rendering a reasoning block.
        break;

      case 'reasoning_delta':
        if (event.messageId && (event.data?.reasoning || event.reasoning)) {
          setMessages(prev => prev.map(msg => {
            if (msg.id !== event.messageId) return msg;
            const delta = String(event.data?.reasoning || event.reasoning || '');
            const reasoning = (msg.reasoning || '') + delta;
            // Update contentParts — append to last reasoning part
            const parts = removeAnalysisParts(msg.contentParts || []);
            const lastReasoning = parts.findLastIndex(p => p.type === 'reasoning');
            if (lastReasoning >= 0) {
              const rp = parts[lastReasoning] as { type: 'reasoning'; text: string; streaming?: boolean };
              parts[lastReasoning] = { ...rp, text: rp.text + delta };
            } else {
              parts.push({ type: 'reasoning', text: delta, streaming: true });
            }
            return { ...msg, reasoning, contentParts: parts };
          }));
        }
        break;

      case 'reasoning_done':
        if (event.messageId) {
          setMessages(prev => prev.map(msg => {
            if (msg.id !== event.messageId) return msg;
            const parts = (msg.contentParts || [])
              .filter((part) => !(part.type === 'reasoning' && !String(part.text || '').trim()))
              .map((p) => (p.type === 'reasoning' ? { ...p, streaming: false } : p));
            return { ...msg, contentParts: parts };
          }));
        }
        break;

      case 'tool_call_start':
        if (event.messageId && event.data?.toolCall) {
          const nowIso = new Date().toISOString();
          setMessages(prev => prev.map(msg => {
            if (msg.id !== event.messageId) return msg;
            const tc = event.data.toolCall!;
            const toolCalls = [...(msg.toolCalls || [])];
            const existingIdx = toolCalls.findIndex(t => t.id === tc.id);
            if (existingIdx >= 0) {
              toolCalls[existingIdx] = tc;
            } else {
              toolCalls.push(tc);
            }
            // Add to contentParts
            const parts = appendAnalysisLine(
              [...(msg.contentParts || [])],
              describeAnalysisToolStart(tc.name, tc.arguments || {}),
            );
            parts.push({
              type: 'tool_call',
              toolCallId: tc.id,
              name: tc.name,
              args: tc.arguments || {},
              status: tc.status || 'running',
            });
            return {
              ...msg,
              toolCalls,
              contentParts: parts,
              streamEvents: upsertChatStreamEvent(msg.streamEvents, {
                id: `tool:${tc.id || tc.name}`,
                kind: 'tool',
                label: `Using ${tc.name}`,
                status: 'running',
                startedAt: nowIso,
              }, { nowIso }),
              thinkingStartedAt: msg.thinkingStartedAt || nowIso,
            };
          }));
        }
        break;

      case 'tool_call_result':
        if (event.messageId && event.data?.toolCall) {
          const nowIso = new Date().toISOString();
          setMessages(prev => prev.map(msg => {
            if (msg.id !== event.messageId) return msg;
            const tc = event.data.toolCall!;
            const toolCalls = [...(msg.toolCalls || [])];
            const existingIdx = toolCalls.findIndex(t => t.id === tc.id);
            if (existingIdx >= 0) {
              toolCalls[existingIdx] = tc;
            } else {
              toolCalls.push(tc);
            }
            // Update contentParts — find matching tool_call part and update
            const parts = appendAnalysisLine(
              (msg.contentParts || []).map(p =>
              p.type === 'tool_call' && p.toolCallId === tc.id
                ? { ...p, status: tc.status || 'completed', result: tc.output, error: tc.error }
                : p
              ),
              describeAnalysisToolResult(tc.name),
            );
            return {
              ...msg,
              toolCalls,
              contentParts: parts,
              streamEvents: completeChatStreamEvent(msg.streamEvents, `tool:${tc.id || tc.name}`, 'complete', nowIso),
              thinkingStartedAt: msg.thinkingStartedAt || nowIso,
            };
          }));
        }
        break;

      case 'file_change':
        if (event.messageId && event.data.path) {
          setMessages(prev => prev.map(msg => {
            if (msg.id !== event.messageId) return msg;
            const parts = [...(msg.contentParts || [])];
            parts.push({
              type: 'file_ref',
              path: String(event.data.path || ''),
              action: String(event.data.action || 'modify'),
              diff: event.data.diff,
            });
            return { ...msg, contentParts: parts };
          }));
        }
        break;

      case 'stream_reset':
        // Verifier-driven retry: clear the failed attempt's content
        // (text + reasoning + analysis) so the retry's deltas don't
        // stack onto the corrupted prior reply. Status rows, tool
        // calls, ext-app cards, and file refs stay — those are the
        // audit trail of what the supervisor + capabilities did. The
        // retry's reasoning_start will then create the single
        // reasoning lane the user expects.
        if (event.messageId) {
          setMessages(prev => prev.map(msg => {
            if (msg.id !== event.messageId) return msg;
            const parts = (msg.contentParts || []).filter(
              (p) => p.type !== 'text'
                && p.type !== 'reasoning'
                && p.type !== 'analysis',
            );
            return {
              ...msg,
              content: '',
              contentParts: parts,
              // Reset the thinking timer + activity affordance so the
              // retry's reasoning lane renders as a fresh "Reasoning"
              // chip, not a continuation of attempt-1's elapsed time.
              thinkingStartedAt: undefined,
              thinkingDurationMs: undefined,
              activity: undefined,
              activityStartedAt: undefined,
            };
          }));
        }
        break;

      case 'status_update':
        if (event.messageId) {
          const nowIso = new Date().toISOString();
          setMessages(prev => prev.map(msg => {
            if (msg.id !== event.messageId) return msg;
            const parts = appendAnalysisLine(
              [...(msg.contentParts || [])],
              describeAnalysisStatus(
                String(event.data.label || ''),
                typeof event.data.detail === 'string' ? event.data.detail : undefined,
              ),
            );
            parts.push({
              type: 'status',
              label: String(event.data.label || ''),
              detail: event.data.detail,
              phase: typeof event.data.phase === 'string' ? event.data.phase : undefined,
              statusFamily:
                typeof (event.data as any).status_family === 'string'
                  ? (event.data as any).status_family
                  : typeof (event.data as any).statusFamily === 'string'
                    ? (event.data as any).statusFamily
                    : undefined,
              workerType:
                typeof (event.data as any).worker_type === 'string'
                  ? (event.data as any).worker_type
                  : typeof (event.data as any).workerType === 'string'
                    ? (event.data as any).workerType
                    : undefined,
              taskId:
                typeof (event.data as any).task_id === 'string'
                  ? (event.data as any).task_id
                  : typeof (event.data as any).taskId === 'string'
                    ? (event.data as any).taskId
                    : undefined,
            });
            return {
              ...msg,
              contentParts: parts,
              streamEvents: upsertChatStreamEvent(msg.streamEvents, {
                id: `status:${String((event.data as any).task_id || (event.data as any).taskId || event.data.label || 'status')}`,
                kind: 'status',
                label: String(event.data.label || 'Status update'),
                detail: typeof event.data.detail === 'string' ? event.data.detail : undefined,
                status: 'active',
                startedAt: nowIso,
              }, { nowIso }),
              thinkingStartedAt: msg.thinkingStartedAt || nowIso,
            };
          }));
        }
        break;

      case 'tool_start':
      case 'tool_progress':
      case 'tool_complete':
        // Legacy tool events (non-interleaved path)
        if (event.messageId && event.data.toolCall) {
          setMessages(prev => prev.map(msg => {
            if (msg.id !== event.messageId) return msg;
            const toolCalls = msg.toolCalls || [];
            const existingIdx = toolCalls.findIndex(tc => tc.id === event.data.toolCall!.id);
            if (existingIdx >= 0) {
              toolCalls[existingIdx] = event.data.toolCall!;
            } else {
              toolCalls.push(event.data.toolCall!);
            }
            return { ...msg, toolCalls: [...toolCalls] };
          }));
        }
        break;

      case 'error':
        setIsStreaming(false);
        setStreamingMessageId(null);
        const errorMsg = normalizeAgentChatError(event.data.error, 'An error occurred');
        setError(errorMsg);
        onError?.(errorMsg);
        if (event.messageId) {
          setMessages(prev => prev.map(msg =>
            msg.id === event.messageId
              ? { ...msg, status: 'error' as MessageStatus }
              : msg
          ));
        }
        break;

      case 'session_update':
        if (event.data.session) {
          setSession(prev => prev ? { ...prev, ...event.data.session } : null);
          if (session) onSessionChange?.(session);
        }
        break;

      case 'browser_screenshot':
        // Screenshot events can be used for live preview
        // Store in session context or emit to parent
        break;
      case 'agent_input_request':
      case 'agent_input_resolved':
        break;
    }
  }, [onMessage, onStreamEvent, onError, onSessionChange, session]);

  // Connect to stream
  const connectStream = useCallback((sid: string) => {
    if (streamRef.current) {
      streamRef.current.disconnect();
    }

    streamRef.current = createChatStream({
      sessionId: sid,
      onEvent: handleStreamEvent,
      onConnect: () => setIsConnected(true),
      onDisconnect: () => setIsConnected(false),
      onError: (err) => {
        const message = normalizeAgentChatError(err, 'Connection error');
        setIsStreaming(false);
        setStreamingMessageId(null);
        setMessages((prev) =>
          prev.map((msg, index) => {
            if (index !== prev.length - 1 || msg.role !== 'assistant' || msg.status !== 'streaming') {
              return msg;
            }
            return {
              ...msg,
              status: 'error' as MessageStatus,
              content: String(msg.content || '').trim() || message,
              contentParts: (msg.contentParts || []).map((part) =>
                'streaming' in part ? { ...part, streaming: false } : part,
              ),
            };
          }),
        );
        setError(message);
        onError?.(message);
      },
    });

    streamRef.current.connect();
  }, [handleStreamEvent, onError]);

  // Create a new session
  const createSession = useCallback(async (
    mode: AgentMode,
    context?: ChatSession['context']
  ): Promise<ChatSession> => {
    setIsLoading(true);
    setError(null);
    const resolvedContext = mergeContextWithPlatformModelMode(context, initialPlatformModelMode as PlatformModelMode);

    // In simple mode, create a stable external session key and persist to localStorage
    if (useSimpleMode) {
      const sessionId = createSimpleSessionKey();
      const now = new Date().toISOString();
      const localSession: ChatSession = {
        id: sessionId,
        mode,
        status: 'active',
        messages: [],
        context: resolvedContext,
        createdAt: now,
        updatedAt: now,
      };

      // Save to local storage. Every session MUST be tenant-tagged — sessions
      // without a businessProfileId would leak across workspaces if the inbox
      // filter ever loosened, so refuse to persist (the in-memory session is
      // still returned to the caller so the current view keeps working).
      const stampedBusinessProfileId = resolveSessionBusinessProfileId(
        resolvedContext?.metadata?.businessProfileId,
      );
      if (!stampedBusinessProfileId) {
        console.warn(
          '[useAgentChat] Skipping local persist of session without businessProfileId',
          { sessionId, mode },
        );
      } else {
        const sessions = getStoredSessions();
        sessions.unshift({
          id: sessionId,
          mode,
          title: 'New conversation',
          createdAt: now,
          updatedAt: now,
          messageCount: 0,
          metadata: {
            domain: resolvedContext?.metadata?.domain,
            threadType: resolvedContext?.metadata?.threadType,
            operationType: resolvedContext?.metadata?.operationType,
            modeContext: resolvedContext?.metadata?.modeContext,
            monthKey: resolvedContext?.metadata?.monthKey,
            taskCount: resolvedContext?.metadata?.taskCount,
            topicId: resolvedContext?.topicId,
            businessProfileId: stampedBusinessProfileId,
            businessProfileName: resolvedContext?.metadata?.businessProfileName,
            businessIndustry: resolvedContext?.metadata?.businessIndustry,
            toolsIntended: Array.isArray(resolvedContext?.metadata?.toolsIntended) ? resolvedContext?.metadata?.toolsIntended : undefined,
            platformModelMode: resolvedContext?.metadata?.platformModelMode as PlatformModelMode | undefined,
          },
        });
        saveStoredSessions(sessions);
      }

      sessionRef.current = localSession;
      setSession(localSession);
      setMessages([]);
      conversationRef.current = [];
      pinnedAttachmentsHashRef.current = null;
      systemPreambleHashRef.current = null;
      setIsConnected(true);
      setIsLoading(false);
      onSessionChange?.(localSession);
      return localSession;
    }

    try {
      const response = await agentChatApi.sessions.create({ mode, context: resolvedContext });
      sessionRef.current = response.session;
      setSession(response.session);
      setMessages(response.session.messages || []);
      pinnedAttachmentsHashRef.current = null;
      systemPreambleHashRef.current = null;

      if (autoConnect) {
        connectStream(response.session.id);
      }

      onSessionChange?.(response.session);
      return response.session;
    } catch (err: any) {
      const errorMsg = normalizeAgentChatError(err, 'Failed to create session');
      setError(errorMsg);
      onError?.(errorMsg);
      throw err;
    } finally {
      setIsLoading(false);
    }
  }, [autoConnect, connectStream, initialPlatformModelMode, onSessionChange, onError, useSimpleMode]);

  // Load an existing session
  const loadSession = useCallback(async (sessionId: string): Promise<void> => {
    // Guard: the Context Studio URL sync can set `sessionId` immediately after
    // `createSession()` resolves (before React state updates flush). In that
    // window, route effects may call `loadSession()` with the same session id,
    // which would otherwise wipe in-flight messages (blank screen / stuck send).
    if (sessionRef.current?.id === sessionId) {
      return;
    }

    setIsLoading(true);
    setError(null);

    // In simple mode, load from local storage when available
    if (useSimpleMode) {
      const storedSessions = getStoredSessions();
      const storedSession = storedSessions.find(s => s.id === sessionId);

      if (storedSession) {
        const storedMessages = getStoredMessages(sessionId);
        const storedMetadata: Record<string, unknown> = {
          ...(storedSession.metadata || {}),
          platformModelMode:
            storedSession.metadata?.platformModelMode || initialPlatformModelMode,
        };
        const localSession: ChatSession = {
          id: sessionId,
          mode: storedSession.mode,
          status: 'active',
          messages: storedMessages,
          context: storedSession.metadata
            ? {
                topicId: storedSession.metadata.topicId,
                metadata: storedMetadata,
              }
            : undefined,
          createdAt: storedSession.createdAt,
          updatedAt: storedSession.updatedAt,
        };
        sessionRef.current = localSession;
        setSession(localSession);
        setMessages(storedMessages);
        // Restore ext-app cards synchronously to avoid flash of empty state
        const restoredCards = restorePersistentExtAppCards(
          sessionId,
          storedMessages,
          (storedSession.metadata || {}) as Record<string, unknown>,
        );
        if (restoredCards.length > 0) {
          _setExtAppCards(restoredCards);
        }
        const restoredActions = getStoredPendingActions(sessionId);
        if (restoredActions.length > 0) {
          _setPendingActions(restoredActions);
        }
        // Rebuild conversation ref from messages
        conversationRef.current = storedMessages.map(m => ({
          role: m.role as 'user' | 'assistant' | 'system',
          content: m.content,
        }));
        pinnedAttachmentsHashRef.current = null;
        systemPreambleHashRef.current = null;
        setIsConnected(true);
        onSessionChange?.(localSession);
        setIsLoading(false);
        void (async () => {
          try {
            const persistedSession = await chatSessionsApi.getByKey(sessionId);
            const hydratedMessages = (persistedSession.messages || []).map((message) => hydrateMessageTranscript(message));
            const mergedMetadata: Record<string, unknown> = {
              ...((storedSession.metadata || {}) as Record<string, unknown>),
              ...((persistedSession.context?.metadata || {}) as Record<string, unknown>),
              platformModelMode:
                (persistedSession.context?.metadata as Record<string, unknown> | undefined)?.platformModelMode ||
                storedSession.metadata?.platformModelMode ||
                initialPlatformModelMode,
            };
            const mergedSession: ChatSession = {
              ...persistedSession,
              context: {
                ...(persistedSession.context || {}),
                metadata: mergedMetadata,
              },
              messages: hydratedMessages,
            };
            if (sessionRef.current?.id !== sessionId) return;
            // Merge rich client-side parts (widgets, ext-app cards) from the
            // locally-stored messages into the backend-hydrated messages so
            // interactive components survive page reloads.
            const finalMessages = mergeLocalRichParts(hydratedMessages, storedMessages);
            sessionRef.current = { ...mergedSession, messages: finalMessages };
            setSession(sessionRef.current);
            setMessages(finalMessages);
            conversationRef.current = finalMessages.map((m) => ({
              role: m.role as 'user' | 'assistant' | 'system',
              content: m.content,
            }));
            const backendCards = restorePersistentExtAppCards(
              sessionId,
              finalMessages,
              mergedMetadata,
            );
            _setExtAppCards(backendCards);
            saveConversationToStorage(sessionId, finalMessages, {
              title: mergedSession.title,
              summary: String(mergedMetadata.summary || ''),
            });
            onSessionChange?.(mergedSession);
          } catch (error) {
            console.debug('[useAgentChat] Backend session rehydrate unavailable', error);
          }
        })();
        return;
      }
    }

    try {
      const loadedSession = await chatSessionsApi.getByKey(sessionId);
      const hydratedMessages = (loadedSession.messages || []).map((message) => hydrateMessageTranscript(message));
      const hydratedMetadata: Record<string, unknown> = {
        ...((loadedSession.context?.metadata || {}) as Record<string, unknown>),
        platformModelMode:
          (loadedSession.context?.metadata as Record<string, unknown> | undefined)?.platformModelMode ||
          initialPlatformModelMode,
      };
      const hydratedSession: ChatSession = {
        ...loadedSession,
        context: loadedSession.context
          ? {
              ...loadedSession.context,
              metadata: hydratedMetadata,
            }
          : undefined,
        messages: hydratedMessages,
      };
      sessionRef.current = hydratedSession;
      setSession(hydratedSession);
      setMessages(hydratedMessages);
      const restoredCards = restorePersistentExtAppCards(
        sessionId,
        hydratedMessages,
        hydratedMetadata,
      );
      _setExtAppCards(restoredCards);
      pinnedAttachmentsHashRef.current = null;
      systemPreambleHashRef.current = null;

      if (autoConnect && hydratedSession.status === 'active') {
        connectStream(sessionId);
      }

      onSessionChange?.(loadedSession);
    } catch (err: any) {
      const errorMsg = normalizeAgentChatError(err, 'Failed to load session');
      setError(errorMsg);
      onError?.(errorMsg);
      throw err;
    } finally {
      setIsLoading(false);
    }
  }, [autoConnect, connectStream, initialPlatformModelMode, onSessionChange, onError, useSimpleMode]);

  // Send a message
  const sendMessage = useCallback(async (
    content: string,
    attachments?: ChatAttachment[],
    opts?: SendMessageOptions
  ): Promise<void> => {
    if (!content.trim() && (!attachments || attachments.length === 0)) return;

    setError(null);
    setIsLoading(true);
    lastMessageRef.current = { content, attachments, opts };
    const attachmentsMode = opts?.attachmentsMode || 'per_message';
    const systemPreamble = (opts?.systemPreamble || '').trim();
    const branchRun = opts?.branchRun;

    // Create a session if we don't have one (first message)
    let currentSession = sessionRef.current || session;
    if (!currentSession && useSimpleMode) {
      currentSession = await createSession(initialMode);
    }

    // Build content with attachment context for the LLM
    let contentForLLM = content;
    if (systemPreamble) {
      // Only inject once per session per distinct preamble to avoid ballooning context.
      if (systemPreambleHashRef.current !== systemPreamble) {
        conversationRef.current.push({
          role: 'system',
          content: `Context seed (not user-visible):\n${systemPreamble}`,
        });
        systemPreambleHashRef.current = systemPreamble;
      }
    }
    if (attachmentsMode === 'pinned') {
      const normalized = attachments || [];
      const nextHash = hashAttachments(normalized); // empty string if no attachments
      if (pinnedAttachmentsHashRef.current !== nextHash) {
        // Avoid adding noise for the first message when nothing is attached.
        const hadPinnedBefore = !!pinnedAttachmentsHashRef.current;
        if (normalized.length > 0 || hadPinnedBefore) {
          const systemMsg = buildPinnedContextSystemMessage(normalized);
          if (systemMsg) conversationRef.current.push(systemMsg);
        }
        pinnedAttachmentsHashRef.current = nextHash;
      }
    }

    if (attachmentsMode === 'per_message' && attachments && attachments.length > 0) {
      const attachmentContextParts = attachments.map(att => {
        const typeLabel = att.type.charAt(0).toUpperCase() + att.type.slice(1);
        let contextStr = `[Attached ${typeLabel}: ${att.name}]`;
        if (att.content) {
          try {
            const parsed = JSON.parse(att.content);
            contextStr += `\n${typeLabel} Data: ${JSON.stringify(parsed, null, 2)}`;
          } catch {
            contextStr += `\n${typeLabel} Data: ${att.content}`;
          }
        }
        return contextStr;
      });
      contentForLLM = `${attachmentContextParts.join('\n\n')}\n\nUser Question: ${content}`;
    }
    if (branchRun?.messages?.length) {
      conversationRef.current = branchRun.messages.map((message) => ({
        role: message.role,
        content: message.content,
      }));
    }

    // Add user message to state immediately (shows original content to user)
    const userMessage: ChatMessage = {
      id: `user-${Date.now()}`,
      sessionId: currentSession?.id || 'local',
      role: 'user',
      content,
      status: 'complete',
      attachments: attachmentsMode === 'per_message' ? attachments : undefined,
      createdAt: new Date().toISOString(),
    };
    if (!branchRun?.skipUserAppend) {
      setMessages(prev => [...prev, userMessage]);
      onMessage?.(userMessage);
    }

    // Add to conversation history WITH attachment context for the LLM
    if (!branchRun?.skipUserAppend) {
      conversationRef.current.push({ role: 'user', content: contentForLLM });
    }

    // Use simple chat API with streaming
    if (useSimpleMode) {
      const notionSessionMetadata = (currentSession?.context?.metadata || session?.context?.metadata || {}) as Record<string, any>;
      const notionSessionTopicId = currentSession?.context?.topicId || session?.context?.topicId;
      const businessProfileId = String(notionSessionMetadata.businessProfileId || '').trim();
      const domain = (String(notionSessionMetadata.domain || 'finance_ops') as OpsDomainTag) || 'finance_ops';

      const trimmed = (content || '').trim();

      const currentPendingActions = pendingActionsRef.current || [];
      const hasNotionPending = currentPendingActions.some((a) => String(a.action_type || '').startsWith('notion_'));
      const notionPending = currentPendingActions.find((a) => String(a.action_type || '').startsWith('notion_')) || null;
      const financePending =
        currentPendingActions.length === 1 && String(currentPendingActions[0]?.action_type || '') === 'attio_create_task'
          ? currentPendingActions[0]
          : null;
      const isConfirm = /^(confirm|approve|yes|yep|ok|okay)\b/i.test(trimmed);
      const isCancel = /^(cancel|dismiss|reject|decline|no|nope|stop)\b/i.test(trimmed);

      const appendAssistant = (assistantContent: string) => {
        const cleanAssistantContent = stripHiddenPlanningMarkup(assistantContent);
        const msg: ChatMessage = {
          id: `assistant-${Date.now()}`,
          sessionId: currentSession?.id || 'local',
          role: 'assistant',
          content: cleanAssistantContent,
          status: 'complete',
          createdAt: new Date().toISOString(),
        };
        setMessages((prev) => [...prev, msg]);
        onMessage?.(msg);
        conversationRef.current.push({ role: 'assistant', content: cleanAssistantContent });
      };

      const renderDestinationList = (results: NotionTarget[], query: string) => {
        if (!results.length) {
          return `I couldn't find any Notion pages/databases for "${query}".\n\nType a new search query (e.g. "Finance SOP" or "Month-End Close"), and I'll search again.`;
        }
        const lines = results.map((r, idx) => {
          const title = (r.title || 'Untitled').trim();
          const kind = r.object;
          const scope = formatNotionTargetScope(r);
          const url = r.url ? ` - ${r.url}` : '';
          return `${idx + 1}) ${title} (${kind}) - ${scope}${url}`;
        });
        return [
          `Pick a Notion destination for this workspace (${domain.replace('_ops', '')}).`,
          `Search: "${query}"`,
          '',
          ...lines,
          '',
          'Reply with the number to select, or type a new search query to refine.',
        ].join('\n');
      };

      // 1) If user is selecting a destination (chat-based picker)
      const pickerState = notionPickerRef.current;
      if (pickerState) {
        if (!businessProfileId) {
          appendAssistant('No business profile is selected for this chat, so I cannot access Notion. Select a business profile and try again.');
          setNotionPicker(null);
          setIsLoading(false);
          return;
        }

        const selectedNumber = trimmed.match(/^\s*(\d{1,2})\s*$/);
        if (selectedNumber) {
          const idx = Number(selectedNumber[1]) - 1;
          const choice = pickerState.results[idx];
          if (!choice) {
            appendAssistant(`That number doesn't match any option. Reply with a number between 1 and ${pickerState.results.length}.`);
            setIsLoading(false);
            return;
          }

          // Persist as the per-domain default (recommended behavior).
          try {
            await notionToolsApi.setDefaultDestination({
              business_profile_id: businessProfileId,
              domain: pickerState.domain,
              target: choice,
            });
          } catch {
            // Best-effort only; we can still proceed.
          }

          const propose2 = await notionToolsApi.proposeAction({
            business_profile_id: businessProfileId,
            domain: pickerState.domain,
            instruction: pickerState.instruction,
            target: choice,
            context: {
              task_id: notionSessionTopicId,
              chat_session_id: currentSession?.id || session?.id,
            },
          });

          if (!propose2.success || !propose2.proposal) {
            appendAssistant(propose2.error || 'Failed to propose a Notion action.');
            setNotionPicker(null);
            setIsLoading(false);
            return;
          }

          setPendingActions([propose2.proposal as any]);
          setNotionPicker(null);
          appendAssistant(
            [
              `Proposed Notion change: ${propose2.proposal.title}`,
              propose2.proposal.description ? propose2.proposal.description : '',
              '',
              'Reply `confirm` to execute, or `cancel` to dismiss.',
            ]
              .filter(Boolean)
              .join('\n')
          );
          setIsLoading(false);
          return;
        }

        // Treat any non-numeric response as a new search query.
        // Accept common intents like "recent"/"all"/"list" to browse.
        const normalizedQuery = trimmed.toLowerCase();
        const query = (normalizedQuery === 'recent' || normalizedQuery === 'all' || normalizedQuery === 'list')
          ? ''
          : trimmed.slice(0, 200);
        if (!query) {
          // Empty query -> browse recently edited items.
        }
        try {
          const search = await notionToolsApi.searchDestinations({
            business_profile_id: businessProfileId,
            query,
          });
          const next = { ...pickerState, query, results: search.results || [] };
          setNotionPicker(next);
          appendAssistant(renderDestinationList(next.results, query || 'recent'));
        } catch (e: any) {
          appendAssistant(e?.response?.data?.detail || e?.message || 'Failed to search Notion destinations.');
        }
        setIsLoading(false);
        return;
      }

      // 2) Text-based confirm/cancel for Notion actions (works in all chat surfaces)
      if (hasNotionPending && notionPending) {
        if (isCancel) {
          setPendingActions((prev) => prev.filter((a) => a !== notionPending));
          appendAssistant(`Cancelled: ${notionPending.title}`);
          setIsLoading(false);
          return;
        }
        if (isConfirm) {
          const res = await executeAction(notionPending);
          if (!res.success) {
            appendAssistant(res.error || 'Failed to execute Notion action.');
          }
          setIsLoading(false);
          return;
        }
      }

      if (financePending) {
        if (isCancel) {
          setPendingActions((prev) => prev.filter((a) => a !== financePending));
          appendAssistant(`Cancelled: ${financePending.title}`);
          setIsLoading(false);
          return;
        }
        if (isConfirm) {
          const res = await executeAction(financePending);
          if (!res.success) {
            appendAssistant(res.error || 'Failed to execute Attio action.');
          }
          setIsLoading(false);
          return;
        }
      }

      // 3) New @notion command
      if (/\B@notion\b/i.test(content)) {
        if (!toolContextInjectedRef.current.has('notion')) {
          toolContextInjectedRef.current.add('notion');
          conversationRef.current.push({
            role: 'system',
            content:
              'Connected tool: Notion. You can propose changes, then wait for user confirmation (confirm/cancel) before executing writes. ' +
              'The tool can only access pages/databases shared with the integration. Use search terms or "recent" to browse.'
          });
        }
        if (!businessProfileId) {
          appendAssistant('No business profile is selected for this chat, so I cannot access Notion. Select a business profile and try again.');
          setIsLoading(false);
          return;
        }

        const instruction = trimmed.replace(/\B@notion\b/gi, '').trim();
        if (!instruction) {
          appendAssistant('Usage: `@notion <what to do>` (e.g. `@notion create a page titled Month-End Close Checklist with the steps`).');
          setIsLoading(false);
          return;
        }

        // Help/capabilities shortcut: don't force a destination search.
        if (/^(help|capabilities|what\s+can\s+we\s+do|what\s+can\s+you\s+do)\b/i.test(instruction)) {
          appendAssistant(
            [
              'Notion tool capabilities (scoped to what the connected integration can access):',
              '- Search pages/databases and pick a destination by name',
              '- Create a child page under a chosen page',
              '- Append content to an existing page',
              '- Add an item to a chosen database',
              '',
              'Limits:',
              '- It can only see pages/databases shared with the integration',
              '- "List everything" is limited; use search or type `recent` to browse recently edited items',
              '',
              'Try:',
              '- `@notion create a page called Month-End Close Checklist`',
              '- `@notion append these notes to Finance SOP`',
            ].join('\n')
          );
          setIsLoading(false);
          return;
        }

        try {
          const propose = await notionToolsApi.proposeAction({
            business_profile_id: businessProfileId,
            domain,
            instruction,
            context: {
              task_id: notionSessionTopicId,
              chat_session_id: currentSession?.id || session?.id,
            },
          });

          if (!propose.success) {
            appendAssistant(propose.error || 'Notion is not available for this workspace.');
            setIsLoading(false);
            return;
          }

          if (propose.requires_target) {
            const suggestion = String(propose.suggested_query || '').trim();
            // If the suggestion is too generic, fall back to "recent" (empty query on backend).
            const query = (suggestion && suggestion.length >= 3 ? suggestion : '').slice(0, 200);
            const search = await notionToolsApi.searchDestinations({
              business_profile_id: businessProfileId,
              query,
            });
            const state: NotionPickerState = {
              businessProfileId,
              domain,
              instruction,
              query,
              results: search.results || [],
            };
            setNotionPicker(state);
            appendAssistant(renderDestinationList(state.results, query || 'recent'));
            setIsLoading(false);
            return;
          }

          if (propose.proposal) {
            setPendingActions([propose.proposal as any]);
            appendAssistant(
              [
                `Proposed Notion change: ${propose.proposal.title}`,
                propose.proposal.description ? propose.proposal.description : '',
                '',
                'Reply `confirm` to execute, or `cancel` to dismiss.',
              ]
                .filter(Boolean)
                .join('\n')
            );
            setIsLoading(false);
            return;
          }

          appendAssistant('I could not generate a Notion action proposal for that request.');
          setIsLoading(false);
          return;
        } catch (e: any) {
          appendAssistant(e?.response?.data?.detail || e?.message || 'Notion request failed.');
          setIsLoading(false);
          return;
        }
      }

      // Create abort controller for cancellation
      abortControllerRef.current = new AbortController();
      // Create a placeholder assistant message
      const assistantMsgId = `assistant-${Date.now()}`;
      const sessionId = currentSession?.id || 'local';
      const assistantMessage: ChatMessage = {
        id: assistantMsgId,
        sessionId,
        role: 'assistant',
        content: '',
        status: 'streaming',
        createdAt: new Date().toISOString(),
      };
      setMessages(prev => [...prev, assistantMessage]);
      setIsStreaming(true);
      setStreamingMessageId(assistantMsgId);

      // Track accumulated content for conversation history
      let accumulatedContent = '';
      let accumulatedReasoning = '';
      let currentPhase = '';
      let currentActivityLabel = '';
      let transientSkillActivityLabel: string | null = null;
      let latestStreamTraceId = '';
      let latestStreamErrorMessage = '';
      let streamingArtifact: {
        id?: string;
        identifier?: string;
        title?: string;
        type?: string;
        content: string;
      } | null = null;
      let artifactStreamStarted = false;
      let trailingContentAfterArtifact = '';
      let awaitingAgentInput = false;
      let nonTextOutputSeen = false;

      // Check mode and route accordingly
      const isAutoMode = initialMode === 'auto';
      const isBrowserMode = initialMode === 'browser';
      const isCodeMode = initialMode === 'code';

      // Code mode - use code execution API with terminal display
      if (isCodeMode) {
        try {
          setIsCodeExecuting(true);

          // Determine if this is direct code or a prompt for code generation
          const isDirectCode = content.trim().startsWith('```') ||
            content.includes('print(') ||
            content.includes('console.log') ||
            content.includes('def ') ||
            content.includes('function ') ||
            content.includes('const ') ||
            content.includes('import ');

          let codeResponse: CodeExecuteResponse;

          if (isDirectCode) {
            // Extract code from potential markdown code block
            let codeToExecute = content;
            const codeBlockMatch = content.match(/```(\w*)\n?([\s\S]*?)```/);
            if (codeBlockMatch) {
              codeToExecute = codeBlockMatch[2];
            }

            // Detect language
            let language = 'python';
            if (content.includes('console.log') || content.includes('const ') || content.includes('function ')) {
              language = 'javascript';
            } else if (content.startsWith('#!/bin/bash') || content.includes('#!/bin/sh')) {
              language = 'shell';
            }

            // Execute code directly
            codeResponse = await codeModeApi.execute({
              chat_session_id: sessionId,
              code: codeToExecute,
              language,
              show_in_terminal: true,
              model: selectedModel,
            });
          } else {
            // Generate code from natural language prompt
            // Extract file content from attachments for code analysis
            let fileContent: string | undefined;
            let fileName: string | undefined;
            if (attachments && attachments.length > 0) {
              const fileAttachment = attachments.find(att => att.content);
              if (fileAttachment) {
                fileContent = fileAttachment.content;
                fileName = fileAttachment.name;
              }
            }

            codeResponse = await codeModeApi.generate({
              chat_session_id: sessionId,
              prompt: content,
              language: 'python', // Default to python
              execute: true,
              show_in_terminal: true,
              model: selectedModel,
              file_content: fileContent,
              file_name: fileName,
            });
          }

          if (codeResponse.success) {
            accumulatedContent = stripHiddenPlanningMarkup(codeResponse.output || '');

            // Store execution info
            if (codeResponse.execution_id) {
              setCodeExecutionId(codeResponse.execution_id);
            }
            if (codeResponse.generated_code) {
              setLastGeneratedCode(codeResponse.generated_code);
            }

            // Build response content
            let responseContent = '';
            if (codeResponse.generated_code) {
              responseContent += '**Generated Code:**\n```' + (codeResponse.language || 'python') + '\n' +
                codeResponse.generated_code + '\n```\n\n';
            }
            if (codeResponse.output) {
              responseContent += '**Output:**\n```\n' + codeResponse.output + '\n```';
            }
            if (codeResponse.error) {
              responseContent += '\n\n**Error:**\n```\n' + codeResponse.error + '\n```';
            }

            responseContent = stripHiddenPlanningMarkup(responseContent);

            // Update assistant message
            const completedAssistantMessage: ChatMessage = {
              ...assistantMessage,
              content: responseContent || 'Code executed successfully (no output)',
              status: 'complete' as MessageStatus,
            };

            setMessages(prev => {
              const withoutStreaming = prev.filter(m => m.status !== 'streaming');
              return [...withoutStreaming, completedAssistantMessage];
            });

            // Add to conversation history
            if (responseContent) {
              conversationRef.current.push({ role: 'assistant', content: responseContent });
            }

            // Save to localStorage
            if (sessionId && useSimpleMode) {
              const existingMessages = getStoredMessages(sessionId);
              const isFirstResponse = existingMessages.filter(m => m.role === 'assistant').length === 0;
              const allMessagesToSave = [...existingMessages, userMessage, completedAssistantMessage];
              await saveConversationWithGeneratedTitle(
                sessionId,
                allMessagesToSave,
                content,
                responseContent,
                isFirstResponse,
                transport
              );
            }
          } else {
            throw new Error(codeResponse.error || 'Code execution failed');
          }

          setIsLoading(false);
          setIsStreaming(false);
          setStreamingMessageId(null);
          setIsCodeExecuting(false);
          abortControllerRef.current = null;
          return; // Exit early for Code mode
        } catch (err: any) {
          const message = normalizeAgentChatError(err, 'Code execution failed');
          setError(message);
          onError?.(message);
          setMessages(prev => prev.map(msg =>
            msg.id === assistantMsgId
              ? { ...msg, content: message, status: 'error' as MessageStatus }
              : msg
          ));
          setIsLoading(false);
          setIsStreaming(false);
          setStreamingMessageId(null);
          setIsCodeExecuting(false);
          abortControllerRef.current = null;
          return; // Exit early for Code mode
        }
      }

      // Browser mode - use browser execution API with noVNC
      if (isBrowserMode) {
        try {
          setIsBrowserExecuting(true);

          // Get VNC info first
          try {
            const vncInfo = await browserModeApi.getVncUrl();
            setBrowserVncInfo(vncInfo);
            if (vncInfo.vnc_url) {
              setBrowserVncUrl(vncInfo.vnc_url);
            }
          } catch (e) {
            console.warn('Failed to get VNC info:', e);
          }

          // Execute browser task
          const browserResponse = await browserModeApi.execute({
            chat_session_id: sessionId,
            message: content,
            conversation_history: conversationRef.current.slice(-10),
          });

          if (browserResponse.success) {
            // Use clean content (no raw logs)
            accumulatedContent = stripHiddenPlanningMarkup(browserResponse.content || '');

            // Store execution info
            if (browserResponse.execution_id) {
              setBrowserExecutionId(browserResponse.execution_id);
            }
            if (browserResponse.vnc_url) {
              setBrowserVncUrl(browserResponse.vnc_url);
            }

            // Clean content - only include extracted data if present
            let responseContent = accumulatedContent;
            if (browserResponse.extracted_data && Object.keys(browserResponse.extracted_data).length > 0) {
              responseContent += '\n\n**Extracted Data:**\n```json\n' +
                JSON.stringify(browserResponse.extracted_data, null, 2) + '\n```';
            }

            responseContent = stripHiddenPlanningMarkup(responseContent);

            // Update assistant message with structured fields
            // Steps and thinking go into collapsible ThinkingBlock
            const completedAssistantMessage: ChatMessage = {
              ...assistantMessage,
              content: responseContent,
              status: 'complete' as MessageStatus,
              // Browser execution fields for ThinkingBlock
              thinking: browserResponse.thinking,
              thinkingDurationMs: browserResponse.thinking_duration_ms,
              browserSteps: browserResponse.steps,
              traceId: browserResponse.trace_id,
            };

            setMessages(prev => {
              const withoutStreaming = prev.filter(m => m.status !== 'streaming');
              return [...withoutStreaming, completedAssistantMessage];
            });

            // Add to conversation history
            if (accumulatedContent) {
              conversationRef.current.push({ role: 'assistant', content: accumulatedContent });
            }

            // Save to localStorage
            if (sessionId && useSimpleMode) {
              const existingMessages = getStoredMessages(sessionId);
              const isFirstResponse = existingMessages.filter(m => m.role === 'assistant').length === 0;
              const allMessagesToSave = [...existingMessages, userMessage, completedAssistantMessage];
              await saveConversationWithGeneratedTitle(
                sessionId,
                allMessagesToSave,
                content,
                accumulatedContent,
                isFirstResponse,
                transport
              );
            }
          } else {
            throw new Error(browserResponse.error || 'Browser execution failed');
          }

          setIsLoading(false);
          setIsStreaming(false);
          setStreamingMessageId(null);
          setIsBrowserExecuting(false);
          abortControllerRef.current = null;
          return; // Exit early for Browser mode
        } catch (err: any) {
          const message = normalizeAgentChatError(err, 'Browser execution failed');
          setError(message);
          onError?.(message);
          setMessages(prev => prev.map(msg =>
            msg.id === assistantMsgId
              ? { ...msg, content: message, status: 'error' as MessageStatus }
              : msg
          ));
          setIsLoading(false);
          setIsStreaming(false);
          setStreamingMessageId(null);
          setIsBrowserExecuting(false);
          abortControllerRef.current = null;
          return; // Exit early for Browser mode
        }
      }

      if (isAutoMode) {
        // Use Auto mode API with LLM intent router
        // Direct execution for browser/code actions (like Browser mode)
        try {
          setIsAutoExecuting(true);

          // Get VNC info first (for Eyes view)
          try {
            const vncInfo = await browserModeApi.getVncUrl();
            setBrowserVncInfo(vncInfo);
            if (vncInfo.vnc_url) {
              setBrowserVncUrl(vncInfo.vnc_url);
            }
          } catch (e) {
            console.warn('Failed to get VNC info:', e);
          }

          const autoResponse = await autoModeApi.chat({
            chat_session_id: sessionId,
            message: content,
            attachments: attachments?.map(att => ({
              id: att.id,
              type: att.type,
              name: att.name,
              content: att.content,
            })),
            conversation_history: conversationRef.current.slice(-10), // Last 10 messages for context
          });

          if (autoResponse.success) {
            accumulatedContent = stripHiddenPlanningMarkup(autoResponse.content || '');

            // Store Auto mode session ID
            if (autoResponse.session_id) {
              setAutoModeSessionId(autoResponse.session_id);
            }

            // Store execution ID for Eyes view
            if (autoResponse.execution_id) {
              setAutoExecutionId(autoResponse.execution_id);
            }

            // Update auto-execute state
            setAutoExecuteEnabled(autoResponse.auto_execute_enabled);

            // Store intent type
            setLastIntentType(autoResponse.intent_type);

            // Only show action card for data_action (mutations need approval)
            // browser_action and code_action execute directly
            if (autoResponse.intent_type === 'data_action' && autoResponse.action_proposal) {
              setAutoModeAction(autoResponse.action_proposal);
            } else {
              setAutoModeAction(null);
            }

            // Build response content - include extracted data if present (like Browser mode)
            let responseContent = accumulatedContent;
            if (autoResponse.extracted_data && Object.keys(autoResponse.extracted_data).length > 0) {
              responseContent += '\n\n**Extracted Data:**\n```json\n' +
                JSON.stringify(autoResponse.extracted_data, null, 2) + '\n```';
            }

            responseContent = stripHiddenPlanningMarkup(responseContent);

            // Update assistant message with structured fields (like Browser mode)
            // Steps and thinking go into collapsible ThinkingBlock
            const completedAssistantMessage: ChatMessage = {
              ...assistantMessage,
              content: responseContent,
              status: 'complete' as MessageStatus,
              // Auto execution fields for ThinkingBlock
              thinking: autoResponse.thinking,
              thinkingDurationMs: autoResponse.thinking_duration_ms,
              browserSteps: autoResponse.steps,
              traceId: autoResponse.trace_id,
            };

            setMessages(prev => {
              const withoutStreaming = prev.filter(m => m.status !== 'streaming');
              return [...withoutStreaming, completedAssistantMessage];
            });

            // Add to conversation history
            if (accumulatedContent) {
              conversationRef.current.push({ role: 'assistant', content: accumulatedContent });
            }

            // Save to localStorage if we have a session
            if (sessionId && useSimpleMode) {
              const existingMessages = getStoredMessages(sessionId);
              const isFirstResponse = existingMessages.filter(m => m.role === 'assistant').length === 0;
              const allMessagesToSave = [...existingMessages, userMessage, completedAssistantMessage];
              await saveConversationWithGeneratedTitle(
                sessionId,
                allMessagesToSave,
                content,
                accumulatedContent,
                isFirstResponse,
                transport
              );
            }
          } else {
            throw new Error(autoResponse.error || 'Auto mode chat failed');
          }

          setIsLoading(false);
          setIsStreaming(false);
          setStreamingMessageId(null);
          setIsAutoExecuting(false);
          abortControllerRef.current = null;
          return; // Exit early for Auto mode
        } catch (err: any) {
          const message = normalizeAgentChatError(err, 'Auto mode chat failed');
          setError(message);
          onError?.(message);
          setMessages(prev => prev.map(msg =>
            msg.id === assistantMsgId
              ? { ...msg, content: message, status: 'error' as MessageStatus }
              : msg
          ));
          setIsLoading(false);
          setIsStreaming(false);
          setStreamingMessageId(null);
          setIsAutoExecuting(false);
          abortControllerRef.current = null;
          return; // Exit early for Auto mode
        }
      }

      const taskAttachmentCount = (attachments || []).filter((att) => att.type === 'task').length;
      const artifactPreferences = inferArtifactPreferences(content, taskAttachmentCount);
      const isFinanceChatTurn = transport === 'finance' && initialMode === 'chat';
      const resolvedArtifactType = isFinanceChatTurn ? undefined : artifactPreferences.artifactType;
      const resolvedVisualizationRequired = isFinanceChatTurn ? undefined : artifactPreferences.visualizationRequired;
      const resolvedOutputStyle = isFinanceChatTurn ? undefined : artifactPreferences.outputStyle;
      const sessionMetadata = (currentSession?.context?.metadata || session?.context?.metadata || {}) as Record<string, any>;
      const continuationState = extractContinuationState(messagesRef.current, content);
      const sessionPlatformModelMode = String(
        initialPlatformModelMode || sessionMetadata.platformModelMode || 'llm_direct'
      ).trim() as PlatformModelMode;
      const sessionTopicId = currentSession?.context?.topicId || session?.context?.topicId;
      const sandboxModeRaw = String(sessionMetadata.sandboxMode ?? sessionMetadata.sandbox_mode ?? '').trim();
      const sandboxMode =
        sandboxModeRaw === 'off' || sandboxModeRaw === 'force' || sandboxModeRaw === 'auto'
          ? sandboxModeRaw
          : undefined;
      const sandboxEnabled =
        typeof sessionMetadata.sandboxEnabled === 'boolean'
          ? sessionMetadata.sandboxEnabled
          : typeof sessionMetadata.sandbox_enabled === 'boolean'
          ? sessionMetadata.sandbox_enabled
          : undefined;
      const sandboxExecutionTarget = String(
        sessionMetadata.sandboxExecutionTarget ?? sessionMetadata.sandbox_execution_target ?? ''
      ).trim();
      const sandboxPermissionProfile = String(
        sessionMetadata.sandboxPermissionProfile ?? sessionMetadata.sandbox_permission_profile ?? ''
      ).trim();
      const sandboxWorkspacePath = String(
        sessionMetadata.sandboxWorkspacePath ?? sessionMetadata.sandbox_workspace_path ?? ''
      ).trim();
      const sessionThreadType = String(sessionMetadata.threadType ?? sessionMetadata.thread_type ?? '').trim();
      const developerWorkerRuntimePrefs = extractDeveloperWorkerRuntimePrefs(attachments);
      const developerWorkerWorkspaceModeRequested =
        !!developerWorkerRuntimePrefs &&
        (developerWorkerRuntimePrefs.sandboxExecutionTarget === undefined ||
          developerWorkerRuntimePrefs.sandboxExecutionTarget === 'cloud');
      const engineeringWorkspaceThreadRequested =
        transport === 'engineering' && sessionThreadType === 'month_workspace';
      // Finance / growth / legal ride the same Choreo foreground supervisor as
      // engineering, with the same Pi-through-Agent-OS dispatch — the only
      // intentional difference is the runtime chip on the assistant bubble
      // (skill tag instead of the green code-runtime pill). The orchestrator
      // gates the supervisor + tag on these domains.
      const nonEngineeringWorkspaceModeRequested =
        transport === 'finance' || transport === 'growth' || transport === 'legal';
      const workspaceModeRequested =
        developerWorkerWorkspaceModeRequested ||
        continuationState.resumeWorkspaceMode ||
        engineeringWorkspaceThreadRequested ||
        nonEngineeringWorkspaceModeRequested;
      const sandboxRuntimeAllowedForTurn =
        transport === 'engineering' || workspaceModeRequested;
      const permissionMode =
        mapDeveloperWorkerPermissionMode(developerWorkerRuntimePrefs?.sandboxPermissionProfile) ||
        String(sessionMetadata.permissionMode ?? sessionMetadata.permission_mode ?? '').trim() ||
        undefined;
      const financeContext = {
        domain: sessionMetadata.domain || 'finance_ops',
        operation_type: sessionMetadata.operationType || 'month_end_close',
        thread_type: sessionMetadata.threadType || 'task_thread',
        mode_context: sessionMetadata.modeContext || initialMode,
        month_key: sessionMetadata.monthKey,
        task_id: sessionTopicId,
        business_profile_id: sessionMetadata.businessProfileId,
        business_profile_name: sessionMetadata.businessProfileName,
        business_industry: sessionMetadata.businessIndustry,
        platform_model_mode: sessionPlatformModelMode,
        chat_session_id: currentSession?.id || session?.id,
        tools_intended: sessionMetadata.toolsIntended,
        ...(workspaceModeRequested ? { chat_mode: 'workspace' as const, thread: 'workspace' as const } : {}),
        ...(permissionMode ? { permission_mode: permissionMode } : {}),
        ...(continuationState.runtimeCheckpoint
          ? {
              resume_runtime_checkpoint: continuationState.runtimeCheckpoint,
              resume_runtime_session_id:
                String(continuationState.runtimeCheckpoint.runtimeSessionId || '').trim() || undefined,
              resume_runtime_request_id:
                String(continuationState.runtimeCheckpoint.requestId || '').trim() || undefined,
            }
          : {}),
        ...(continuationState.activeSkill ? { _active_skill: continuationState.activeSkill } : {}),
        ...(opts?.reasoningEffort ? { reasoning_effort: opts.reasoningEffort } : {}),
        ...(resolvedArtifactType ? { artifact_type: resolvedArtifactType } : {}),
        ...(typeof resolvedVisualizationRequired === 'boolean'
          ? { visualization_required: resolvedVisualizationRequired }
          : {}),
        ...(resolvedOutputStyle ? { output_style: resolvedOutputStyle } : {}),
        task_ids: (attachments || [])
          .filter((att) => att.type === 'task')
          .map((att) => att.id),
        ...(sandboxRuntimeAllowedForTurn
          ? {
              sandbox_enabled: developerWorkerRuntimePrefs?.sandboxEnabled ?? sandboxEnabled,
              sandbox_mode: developerWorkerRuntimePrefs?.sandboxMode ?? sandboxMode,
              sandbox_execution_target:
                developerWorkerRuntimePrefs?.sandboxExecutionTarget ??
                (sandboxExecutionTarget === 'cloud' || sandboxExecutionTarget === 'local_project'
                  ? sandboxExecutionTarget
                  : undefined),
              sandbox_permission_profile:
                developerWorkerRuntimePrefs?.sandboxPermissionProfile ??
                (sandboxPermissionProfile === 'default' || sandboxPermissionProfile === 'full'
                  ? sandboxPermissionProfile
                  : undefined),
              sandbox_workspace_path:
                developerWorkerRuntimePrefs?.sandboxWorkspacePath ??
                (sandboxWorkspacePath ? sandboxWorkspacePath : undefined),
            }
          : {}),
      };

      // Check if we have attachments - use action-aware API for non-chat modes.
      const hasAttachments = attachments && attachments.length > 0;
      const shouldUseFinanceActionApi =
        transport === 'finance' &&
        initialMode === 'chat' &&
        looksLikeFinanceAttioTaskIntent(content, attachments);
      const shouldUseActionApi = !!hasAttachments && initialMode !== 'chat';

      if (shouldUseFinanceActionApi) {
        try {
          const actionResponse = await financeActionChatApi.chat({
            messages: conversationRef.current,
            mode: initialMode,
            attachments: (attachments || []).map((att) => ({
              id: att.id,
              type: att.type,
              name: att.name,
              content: att.content,
            })),
            context: financeContext,
          });

          if (actionResponse.success) {
            accumulatedContent = stripHiddenPlanningMarkup(actionResponse.content || '');

            if (actionResponse.proposed_actions && actionResponse.proposed_actions.length > 0) {
              setPendingActions(actionResponse.proposed_actions);
            }

            const completedAssistantMessage: ChatMessage = {
              ...assistantMessage,
              content: accumulatedContent,
              status: 'complete' as MessageStatus,
            };

            setMessages((prev) => {
              const withoutStreaming = prev.filter((m) => m.status !== 'streaming');
              return [...withoutStreaming, completedAssistantMessage];
            });

            if (accumulatedContent) {
              conversationRef.current.push({ role: 'assistant', content: accumulatedContent });
            }

            if (sessionId && useSimpleMode) {
              const existingMessages = getStoredMessages(sessionId);
              const isFirstResponse = existingMessages.filter((m) => m.role === 'assistant').length === 0;
              const allMessagesToSave = [...existingMessages, userMessage, completedAssistantMessage];
              await saveConversationWithGeneratedTitle(
                sessionId,
                allMessagesToSave,
                content,
                accumulatedContent,
                isFirstResponse,
                transport
              );
            }
          } else {
            throw new Error(actionResponse.error || 'Finance action chat failed');
          }

          setIsLoading(false);
          setIsStreaming(false);
          setStreamingMessageId(null);
          abortControllerRef.current = null;
        } catch (err: any) {
          const message = normalizeAgentChatError(err, 'Finance action chat failed');
          setError(message);
          onError?.(message);
          setMessages((prev) =>
            prev.map((msg) =>
              msg.id === assistantMsgId
                ? { ...msg, content: message, status: 'error' as MessageStatus }
                : msg
            )
          );
          setIsLoading(false);
          setIsStreaming(false);
          setStreamingMessageId(null);
          abortControllerRef.current = null;
        }
      } else if (shouldUseActionApi) {
        // Use action-aware chat API (non-streaming) for messages with attachments
        try {
          const actionResponse = await actionChatApi.chat({
            messages: conversationRef.current,
            mode: initialMode,
            attachments: attachments.map(att => ({
              id: att.id,
              type: att.type,
              name: att.name,
              content: att.content,
            })),
            context: financeContext,
          });

          if (actionResponse.success) {
            accumulatedContent = stripHiddenPlanningMarkup(actionResponse.content || '');

            // Check for proposed actions
            if (actionResponse.proposed_actions && actionResponse.proposed_actions.length > 0) {
              setPendingActions(actionResponse.proposed_actions);
            }

            // Update assistant message
            const completedAssistantMessage: ChatMessage = {
              ...assistantMessage,
              content: accumulatedContent,
              status: 'complete' as MessageStatus,
            };

            setMessages(prev => {
              const withoutStreaming = prev.filter(m => m.status !== 'streaming');
              return [...withoutStreaming, completedAssistantMessage];
            });

            // Add to conversation history
            if (accumulatedContent) {
              conversationRef.current.push({ role: 'assistant', content: accumulatedContent });
            }

            // Save to localStorage if we have a session
            if (sessionId && useSimpleMode) {
              const existingMessages = getStoredMessages(sessionId);
              const isFirstResponse = existingMessages.filter(m => m.role === 'assistant').length === 0;
              const allMessagesToSave = [...existingMessages, userMessage, completedAssistantMessage];
              await saveConversationWithGeneratedTitle(
                sessionId,
                allMessagesToSave,
                content,
                accumulatedContent,
                isFirstResponse,
                transport
              );
            }
          } else {
            throw new Error(actionResponse.error || 'Action chat failed');
          }

          setIsLoading(false);
          setIsStreaming(false);
          setStreamingMessageId(null);
          abortControllerRef.current = null;
        } catch (err: any) {
          const message = normalizeAgentChatError(err, 'Action chat failed');
          setError(message);
          onError?.(message);
          setMessages(prev => prev.map(msg =>
            msg.id === assistantMsgId
              ? { ...msg, content: message, status: 'error' as MessageStatus }
              : msg
          ));
          setIsLoading(false);
          setIsStreaming(false);
          setStreamingMessageId(null);
          abortControllerRef.current = null;
        }
      } else if (useStreaming) {
        // Use streaming API (no attachments)
        try {
          const isSkillPreflightPhase = (value: string): boolean => {
            const normalized = String(value || '').trim().toLowerCase();
            return normalized === 'analyzing' || normalized === 'preparing_runtime';
          };

          const setStreamingActivity = (nextActivity: string): void => {
            const label = String(nextActivity || '').trim();
            if (!label) return;
            const changed = currentActivityLabel !== label;
            if (changed) currentActivityLabel = label;
            const nowIso = new Date().toISOString();
            setMessages(prev => prev.map(msg =>
              msg.id === assistantMsgId
                ? {
                    ...msg,
                    activity: label,
                    activityStartedAt: changed ? nowIso : (msg.activityStartedAt || nowIso),
                  }
                : msg
            ));
          };

          const upsertStreamEvent = (
            patch: ChatStreamEvent,
            options: { completeOtherKind?: ChatStreamEvent['kind'] } = {},
          ): void => {
            const nowIso = new Date().toISOString();
            setMessages(prev => prev.map(msg =>
              msg.id === assistantMsgId
                ? {
                    ...msg,
                    streamEvents: upsertChatStreamEvent(
                      msg.streamEvents,
                      patch,
                      { ...options, nowIso },
                    ),
                  }
                : msg
            ));
          };

          const completeStreamEvent = (
            id: string,
            status: ChatStreamEvent['status'] = 'complete',
          ): void => {
            if (!id) return;
            const nowIso = new Date().toISOString();
            setMessages(prev => prev.map(msg =>
              msg.id === assistantMsgId
                ? {
                    ...msg,
                    streamEvents: completeChatStreamEvent(msg.streamEvents, id, status, nowIso),
                  }
                : msg
            ));
          };

          const releaseTransientSkillActivity = (): void => {
            transientSkillActivityLabel = null;
          };

          const streamStartIso = new Date().toISOString();
          // -- Typed chunk tracking (StreamChunker protocol) --
          let activeChunkId: string | null = null;
          setMessages(prev => prev.map(msg =>
            msg.id === assistantMsgId
              ? {
                  ...msg,
                  activity: undefined,
                  activityStartedAt: undefined,
                  streamEvents: [],
                  thinkingStartedAt: msg.thinkingStartedAt,
                }
              : msg
          ));

          if (DURABLE_CHAT_RUNS_ENABLED && initialMode === 'chat') {
            try {
              const contextDomain = String(financeContext.domain || '').toLowerCase();
              const durableDomain =
                transport === 'growth' || contextDomain === 'growth_ops'
                  ? 'growth'
                  : transport === 'engineering' || contextDomain === 'engineering_ops'
                    ? 'engineering'
                    : 'finance';
              const durableContext = branchRun
                ? {
                    ...financeContext,
                    branch_id: branchRun.branchId,
                    reply_to_message_id: branchRun.replyToMessageId,
                    edited_from_message_id: branchRun.editedFromMessageId || undefined,
                    regenerated_from_message_id: branchRun.regeneratedFromMessageId || undefined,
                    skip_user_message: branchRun.skipUserAppend === true,
                  }
                : financeContext;
              const run = await chatRunsApi.create({
                session_key: sessionId,
                domain: durableDomain,
                mode: initialMode,
                messages: conversationRef.current,
                context: durableContext,
                metadata: {
                  transport,
                  latestUserMessage: content,
                  branchId: branchRun?.branchId,
                  replyToMessageId: branchRun?.replyToMessageId,
                  editedFromMessageId: branchRun?.editedFromMessageId || undefined,
                  regeneratedFromMessageId: branchRun?.regeneratedFromMessageId || undefined,
                  submittedAt: new Date().toISOString(),
                },
              });
              abortControllerRef.current = null;
              const startedAt = new Date().toISOString();
              const queuedBehindActiveTurn = run.status === 'queued' && run.queue_position > 0;
              const queuedAssistantMessage: ChatMessage = {
                ...assistantMessage,
                content: queuedBehindActiveTurn ? 'Queued behind the active turn.' : '',
                status: 'streaming' as MessageStatus,
                activity: queuedBehindActiveTurn ? 'Queued' : undefined,
                activityStartedAt: queuedBehindActiveTurn ? startedAt : undefined,
                thinkingStartedAt: queuedBehindActiveTurn ? undefined : startedAt,
                metadata: mergeMessageMetadata(assistantMessage, {
                  durableRunId: run.id,
                  durableRunStatus: run.status,
                  queuePosition: run.queue_position,
                }),
              };
              setMessages(prev => prev.map(msg =>
                msg.id === assistantMsgId ? queuedAssistantMessage : msg
              ));
              if (sessionId && useSimpleMode) {
                const existingMessages = branchRun?.skipUserAppend
                  ? messagesRef.current
                  : getStoredMessages(sessionId);
                const nextStored = branchRun?.skipUserAppend
                  ? [...existingMessages, queuedAssistantMessage]
                  : [...existingMessages, userMessage, queuedAssistantMessage];
                saveConversationToStorage(sessionId, nextStored);
              }
              setIsLoading(false);
              setIsStreaming(true);
              setStreamingMessageId(assistantMsgId);
              await refreshQueuedChatRuns(sessionId).catch(() => []);
              startDurableRunPolling(run.id, sessionId);
              return;
            } catch (err: any) {
              const message = normalizeAgentChatError(err, 'Failed to start durable chat run');
              setError(message);
              onError?.(message);
              setMessages(prev => prev.map(msg =>
                msg.id === assistantMsgId
                  ? { ...msg, content: message, status: 'error' as MessageStatus, activity: undefined, activityStartedAt: undefined }
                  : msg
              ));
              setIsLoading(false);
              setIsStreaming(false);
              setStreamingMessageId(null);
              abortControllerRef.current = null;
              return;
            }
          }

          const simpleApi = transport === 'growth' ? growthSimpleChatApi : simpleChatApi;
          await simpleApi.chatStream(
            {
              messages: conversationRef.current,
              mode: initialMode,
              context: financeContext,
            },
            // onChunk - append content as it streams
            (chunk: string) => {
              const chunkText = String(chunk || '');
              if (artifactStreamStarted) {
                trailingContentAfterArtifact = appendStreamChunk(trailingContentAfterArtifact, chunkText);
              } else {
                accumulatedContent = appendStreamChunk(accumulatedContent, chunkText);
              }
              const nextContent = composeContentWithArtifact(
                accumulatedContent,
                streamingArtifact,
                trailingContentAfterArtifact
              );
              // Update both content (backwards compat) and active chunk
              setMessages(prev => prev.map(msg => {
                if (msg.id !== assistantMsgId) return msg;
                const updated: Record<string, any> = { ...msg, content: nextContent };
                if (activeChunkId && msg.chunks?.length) {
                  updated.chunks = msg.chunks.map((c: import('@/lib/types/agent-chat').MessageChunk) =>
                    c.id === activeChunkId
                      ? { ...c, content: c.content + chunkText }
                      : c
                  );
                }
                const parts = [...(msg.contentParts || [])];
                const lastPart = parts[parts.length - 1];
                if (lastPart && lastPart.type === 'text') {
                  parts[parts.length - 1] = {
                    ...lastPart,
                    text: appendStreamChunk(String(lastPart.text || ''), chunkText),
                    streaming: true,
                  };
                } else if (chunkText) {
                  parts.push({ type: 'text', text: chunkText, streaming: true });
                }
                updated.contentParts = parts;
                return updated as typeof msg;
              }));
            },
            // onDone - mark message complete and save to storage
            async () => {
              const completedAtMs = Date.now();
              const completedAt = new Date(completedAtMs).toISOString();
              const finalRenderedContent = composeContentWithArtifact(
                accumulatedContent,
                streamingArtifact,
                trailingContentAfterArtifact
              );
              const hasAssistantContent = Boolean(String(finalRenderedContent || '').trim());
              if (!hasAssistantContent && !awaitingAgentInput && !nonTextOutputSeen) {
                const noContentMsg = latestStreamErrorMessage || 'Assistant turn ended without response content.';
                setError(noContentMsg);
                onError?.(noContentMsg);
                setMessages(prev => prev.map(msg =>
                  msg.id === assistantMsgId
                    ? {
                        ...msg,
                        content: noContentMsg,
                        status: 'error' as MessageStatus,
                        activity: undefined,
                        activityStartedAt: undefined,
                        completedAt,
                      }
                    : msg
                ));
                setIsLoading(false);
                setIsStreaming(false);
                setStreamingMessageId(null);
                abortControllerRef.current = null;
                return;
              }
              let completedAssistantMessage: ChatMessage | null = null;

              setMessages(prev => {
                const next = prev.map(msg => {
                  if (msg.id !== assistantMsgId) return msg;
                  const updated: ChatMessage = {
                    ...msg,
                    content: finalRenderedContent || msg.content || '',
                    status: 'complete' as MessageStatus,
                    thinking: msg.thinking || accumulatedReasoning || undefined,
                    thinkingDurationMs:
                      msg.thinkingStartedAt
                        ? Math.max(0, completedAtMs - Date.parse(msg.thinkingStartedAt))
                        : msg.thinkingDurationMs,
                    activity: undefined,
                    activityStartedAt: undefined,
                    streamEvents: (msg.streamEvents || []).map((event) =>
                      isTerminalStreamEventStatus(event.status)
                        ? event
                        : {
                            ...event,
                            status: 'complete' as const,
                            completedAt: event.completedAt || completedAt,
                            updatedAt: completedAt,
                          }
                    ),
                    completedAt,
                    contentParts: (() => {
                      const nextParts = (msg.contentParts || [])
                        .filter((part) => !(part.type === 'reasoning' && !String(part.text || '').trim()))
                        .map((part) =>
                          part.type === 'text'
                            ? { ...part, streaming: false }
                            : ('streaming' in part ? { ...part, streaming: false } : part)
                        );
                      if (!nextParts.some((part) => part.type === 'text') && finalRenderedContent.trim()) {
                        nextParts.push({ type: 'text', text: finalRenderedContent, streaming: false });
                      }
                      return nextParts;
                    })(),
                  };
                  completedAssistantMessage = updated;
                  return updated;
                });

                if (!completedAssistantMessage) {
                  completedAssistantMessage = {
                    ...assistantMessage,
                    content: finalRenderedContent,
                    status: 'complete' as MessageStatus,
                    thinking: accumulatedReasoning || undefined,
                    thinkingDurationMs:
                      assistantMessage.thinkingStartedAt
                        ? Math.max(0, completedAtMs - Date.parse(assistantMessage.thinkingStartedAt))
                        : undefined,
                    activity: undefined,
                    activityStartedAt: undefined,
                    completedAt,
                  };
                  next.push(completedAssistantMessage);
                }
                return next;
              });

              const finalizedAssistantMessage =
                completedAssistantMessage ||
                ({
                  ...assistantMessage,
                  content: finalRenderedContent,
                  status: 'complete' as MessageStatus,
                  thinking: accumulatedReasoning || undefined,
                  thinkingDurationMs:
                    assistantMessage.thinkingStartedAt
                      ? Math.max(0, completedAtMs - Date.parse(assistantMessage.thinkingStartedAt))
                      : undefined,
                  activity: undefined,
                  activityStartedAt: undefined,
                  completedAt,
                } as ChatMessage);

              // Add to conversation history
              if (finalRenderedContent) {
                conversationRef.current.push({ role: 'assistant', content: finalRenderedContent });
              }

                // Do not block input re-enable on title/summary generation.
                if (sessionId && useSimpleMode) {
                  const existingMessages = getStoredMessages(sessionId);
                  const isFirstResponse = existingMessages.filter(m => m.role === 'assistant').length === 0;
                  const allMessagesToSave = [...existingMessages, userMessage, finalizedAssistantMessage];
                  void saveConversationWithGeneratedTitle(
                    sessionId,
                    allMessagesToSave,
                    content,
                    finalRenderedContent,
                    isFirstResponse,
                    transport
                  );
                }


              setIsLoading(false);
              setIsStreaming(false);
              setStreamingMessageId(null);
              abortControllerRef.current = null;
            },
            // onError
            (error: string) => {
              const traceId = latestStreamTraceId.trim();
              const renderedOnError = composeContentWithArtifact(
                accumulatedContent,
                streamingArtifact,
                trailingContentAfterArtifact
              );
              const hasContent = Boolean((renderedOnError || '').trim());
              setError(error);
              onError?.(error);

              setMessages(prev => prev.map(msg =>
                msg.id === assistantMsgId
                  ? {
                      ...msg,
                      content:
                        hasContent
                          ? `${renderedOnError}\n\nError: ${latestStreamErrorMessage || error}`
                          : (error || 'An error occurred'),
                      status: 'error' as MessageStatus,
                      activity: undefined,
                      activityStartedAt: undefined,
                      traceId: msg.traceId || traceId || undefined,
                    }
                  : msg
              ));

              if (hasContent) {
                conversationRef.current.push({ role: 'assistant', content: renderedOnError });
              }

              setIsLoading(false);
              setIsStreaming(false);
              setStreamingMessageId(null);
              abortControllerRef.current = null;
            },
            // onEvent
            (event: Record<string, any>) => {
              const eventType = String(event.type || '').trim();
              const eventData = event.data && typeof event.data === 'object' ? event.data : {};
              const phaseText = String(event.phase || '').trim();
              if (eventType === 'error' || eventType === 'artifact_error') {
                latestStreamTraceId = String(event.trace_id || eventData.trace_id || '').trim();
                latestStreamErrorMessage = String(event.error || eventData.error || '').trim();
              }
              const toolCallId = String(event.tool_call_id || eventData.tool_call_id || event.toolCall?.id || '').trim();
              const toolCallName = String(event.tool_name || eventData.tool_name || event.toolCall?.name || 'tool').trim() || 'tool';
              const formatPhase = (value: string): string => {
                return formatStreamPhase(value);
              };

              const upsertToolCall = (
                status: ToolCall['status'],
                extras?: Partial<ToolCall>,
              ) => {
                if (!toolCallId) return;
                setMessages(prev => prev.map(msg => {
                  if (msg.id !== assistantMsgId) return msg;
                  const existing = [...(msg.toolCalls || [])];
                  const index = existing.findIndex(tc => tc.id === toolCallId);
                  const base: ToolCall = index >= 0
                    ? existing[index]
                    : {
                        id: toolCallId,
                        name: toolCallName,
                        arguments: {},
                        status: 'pending',
                      };
                  const updated: ToolCall = {
                    ...base,
                    name: toolCallName,
                    status,
                    ...extras,
                  };
                  if (index >= 0) {
                    existing[index] = updated;
                  } else {
                    existing.push(updated);
                  }
                  const parts = [...(msg.contentParts || [])];
                  const partIndex = parts.findIndex(
                    (part) => part.type === 'tool_call' && part.toolCallId === toolCallId
                  );
                  const basePart = {
                    type: 'tool_call' as const,
                    toolCallId,
                    name: toolCallName,
                    args: updated.arguments || {},
                    status,
                    result: updated.output,
                    error: updated.error,
                  };
                  if (partIndex >= 0) {
                    parts[partIndex] = {
                      ...parts[partIndex],
                      ...basePart,
                    };
                  } else {
                    parts.push(basePart);
                  }
                  return {
                    ...msg,
                    toolCalls: existing,
                    contentParts: parts,
                  };
                }));
              };

              if (eventType === 'skill_matched' || eventType === 'skill_activated') {
                const skillName = String(event.skill_name || event.skill_id || '').trim();
                const skillId = String(event.skill_id || '').trim();
                const skillVersion = String(event.skill_version || '').trim();
                if (skillName) {
                  upsertStreamEvent({
                    id: `skill:${skillId || skillName}`,
                    kind: 'skill',
                    label: skillName,
                    detail: skillVersion ? `v${skillVersion}` : undefined,
                    status: 'active',
                  });
                  setMessages(prev => prev.map(msg =>
                    msg.id === assistantMsgId
                      ? {
                          ...msg,
                          skillName,
                          metadata: mergeMessageMetadata(msg, {
                            skillName,
                            ...(skillId ? { skillId } : {}),
                            ...(skillVersion ? { skillVersion } : {}),
                          }),
                        }
                      : msg
                  ));
                  if (!currentPhase || isSkillPreflightPhase(currentPhase)) {
                    transientSkillActivityLabel = skillName;
                    setStreamingActivity(skillName);
                  }
                }
              }

              if (eventType === 'runtime_selected') {
                const runtimeLabel = String(event.runtime_label || event.data?.runtime_label || '').trim();
                const runtimeLane = String(event.runtime_lane || event.data?.runtime_lane || '').trim();
                if (runtimeLabel || runtimeLane) {
                  upsertStreamEvent({
                    id: `runtime:${runtimeLane || runtimeLabel}`,
                    kind: 'runtime',
                    label: runtimeLabel || runtimeLane,
                    detail: runtimeLane && runtimeLabel && runtimeLane !== runtimeLabel ? runtimeLane : undefined,
                    status: 'active',
                  });
                  setMessages(prev => prev.map(msg =>
                    msg.id === assistantMsgId
                      ? {
                          ...msg,
                          runtimeLabel: runtimeLabel || msg.runtimeLabel,
                          runtimeLane: runtimeLane || msg.runtimeLane,
                          metadata: mergeMessageMetadata(msg, {
                            ...(runtimeLabel ? { runtimeLabel } : {}),
                            ...(runtimeLane ? { runtimeLane } : {}),
                          }),
                        }
                      : msg
                  ));
                }
              }

              if (eventType === 'runtime_checkpoint') {
                const checkpoint = asRecord(event.checkpoint || eventData.checkpoint);
                if (checkpoint) {
                  const runtimeLabel = String(
                    checkpoint.runtimeLabel || checkpoint.runtime_label || '',
                  ).trim();
                  const runtimeLane = String(
                    checkpoint.runtimeLane || checkpoint.runtime_lane || '',
                  ).trim();
                  setMessages(prev => prev.map(msg =>
                    msg.id === assistantMsgId
                      ? {
                          ...msg,
                          runtimeLabel: runtimeLabel || msg.runtimeLabel,
                          runtimeLane: runtimeLane || msg.runtimeLane,
                          metadata: mergeMessageMetadata(msg, {
                            runtimeCheckpoint: checkpoint,
                            ...(runtimeLabel ? { runtimeLabel } : {}),
                            ...(runtimeLane ? { runtimeLane } : {}),
                          }),
                        }
                      : msg
                  ));
                }
              }

              // ── StreamChunker typed chunk events ──────────────────
              if (eventType === 'chunk_start') {
                const chunkId = String(event.chunk_id || '');
                const chunkType = String(event.chunk_type || 'prose') as 'prose' | 'html_widget';
                activeChunkId = chunkId;
                setMessages(prev => prev.map(msg => {
                  if (msg.id !== assistantMsgId) return msg;
                  const chunks = [...(msg.chunks || [])];
                  chunks.push({ id: chunkId, type: chunkType, content: '', streaming: true });
                  return { ...msg, chunks };
                }));
              }

              if (eventType === 'chunk_end') {
                const chunkId = String(event.chunk_id || '');
                if (activeChunkId === chunkId) activeChunkId = null;
                setMessages(prev => prev.map(msg => {
                  if (msg.id !== assistantMsgId) return msg;
                  const chunks = (msg.chunks || []).map(c =>
                    c.id === chunkId ? { ...c, streaming: false } : c
                  );
                  return { ...msg, chunks };
                }));
              }

              if (eventType === 'phase') {
                currentPhase = phaseText || String(eventData.phase || '') || currentPhase;
                const nowIso = new Date().toISOString();
                const phaseLabel = formatPhase(currentPhase);
                const analysisLine = describeAnalysisPhase(currentPhase);
                if (phaseLabel) {
                  upsertStreamEvent(
                    {
                      id: `phase:${String(currentPhase || phaseLabel).trim().toLowerCase()}`,
                      kind: 'phase',
                      label: phaseLabel,
                      detail: analysisLine || undefined,
                      status: 'active',
                    },
                    { completeOtherKind: 'phase' },
                  );
                }
                if (transientSkillActivityLabel && isSkillPreflightPhase(currentPhase)) {
                  setStreamingActivity(transientSkillActivityLabel);
                  if (analysisLine) {
                    setMessages(prev => prev.map(msg =>
                      msg.id === assistantMsgId
                        ? {
                            ...msg,
                            contentParts: appendAnalysisLine(msg.contentParts || [], analysisLine),
                            thinkingStartedAt: msg.thinkingStartedAt || nowIso,
                          }
                        : msg
                    ));
                  }
                  return;
                }
                releaseTransientSkillActivity();
                if (phaseLabel) setStreamingActivity(phaseLabel);
                if (analysisLine) {
                  setMessages(prev => prev.map(msg =>
                    msg.id === assistantMsgId
                      ? {
                          ...msg,
                          contentParts: appendAnalysisLine(msg.contentParts || [], analysisLine),
                          thinkingStartedAt: msg.thinkingStartedAt || nowIso,
                        }
                      : msg
                  ));
                }
              }

              if (eventType === 'item.completed' || eventType === 'message_complete') {
                const completedContent = stripHiddenPlanningMarkup(String(event.content || ''));
                if (completedContent.trim()) {
                  const renderedBeforeCompletion = composeContentWithArtifact(
                    accumulatedContent,
                    streamingArtifact,
                    trailingContentAfterArtifact
                  );
                  const nextCompletedContent =
                    shouldPreserveExistingArtifactProse(renderedBeforeCompletion, completedContent)
                      ? mergeArtifactCompletionSnapshot(renderedBeforeCompletion, completedContent)
                      : completedContent;
                  accumulatedContent = nextCompletedContent;
                  trailingContentAfterArtifact = '';
                  artifactStreamStarted = false;
                  streamingArtifact = null;
                  setMessages(prev => prev.map(msg =>
                    msg.id === assistantMsgId
                      ? {
                          ...msg,
                          content: nextCompletedContent,
                          contentParts: (() => {
                            const rawParts = [...(msg.contentParts || [])];
                            // Replace the analysis part (progress indicator) with the
                            // completion text at the same position, so the text appears
                            // before tool-call sections rather than appended at the end.
                            const analysisIndex = rawParts.findIndex((p) => p.type === 'analysis');
                            const textPartIndex = rawParts.findIndex((part) => part.type === 'text');
                            const textPart = { type: 'text' as const, text: nextCompletedContent, streaming: false };
                            if (analysisIndex >= 0) {
                              // Swap analysis → text in-place; drop any other analysis parts.
                              const nextParts = rawParts.filter((p) => p.type !== 'analysis');
                              const insertAt = Math.min(analysisIndex, nextParts.length);
                              nextParts.splice(insertAt, 0, textPart);
                              return nextParts;
                            }
                            if (textPartIndex >= 0) {
                              rawParts[textPartIndex] = textPart;
                              return rawParts;
                            }
                            rawParts.push(textPart);
                            return rawParts;
                          })(),
                        }
                      : msg
                  ));
                }
              }

              if (eventType === 'reasoning_start' && !accumulatedReasoning) {
                // Do not render an empty reasoning block/timer until we have
                // actual reasoning text. Some providers emit reasoning_start
                // without any subsequent reasoning tokens.
                releaseTransientSkillActivity();
              }

              if (eventType === 'reasoning_delta') {
                const reasoningDelta = String(event.reasoning || event.content || eventData.reasoning || eventData.content || '');
                if (!reasoningDelta) return;
                // Preserve provider-emitted whitespace/newlines so tokenized reasoning
                // does not collapse into unreadable text in the ThinkingBlock.
                if (!accumulatedReasoning && !reasoningDelta.trim()) return;
                const nowIso = new Date().toISOString();
                releaseTransientSkillActivity();
                if (currentActivityLabel !== 'Reasoning') {
                  currentActivityLabel = 'Reasoning';
                }
                accumulatedReasoning = appendStreamChunk(accumulatedReasoning, reasoningDelta);
                setMessages(prev => prev.map(msg =>
                  msg.id === assistantMsgId
                    ? {
                        ...msg,
                        thinking: accumulatedReasoning,
                        thinkingStartedAt: msg.thinkingStartedAt || nowIso,
                        activity: currentActivityLabel,
                        activityStartedAt: msg.activityStartedAt || nowIso,
                        contentParts: (() => {
                          const parts = removeAnalysisParts(msg.contentParts || []);
                          const lastReasoning = parts.findLastIndex((part) => part.type === 'reasoning');
                          if (lastReasoning >= 0) {
                            const reasoningPart = parts[lastReasoning] as { type: 'reasoning'; text: string; streaming?: boolean };
                            parts[lastReasoning] = {
                              ...reasoningPart,
                              text: appendStreamChunk(String(reasoningPart.text || ''), reasoningDelta),
                              streaming: true,
                            };
                          } else {
                            parts.push({ type: 'reasoning', text: reasoningDelta, streaming: true });
                          }
                          return parts;
                        })(),
                      }
                    : msg
                ));
              }

              if (eventType === 'reasoning_done') {
                setMessages(prev => prev.map(msg => {
                  if (msg.id !== assistantMsgId) return msg;
                  const nextParts = (msg.contentParts || [])
                    .filter((part) => !(part.type === 'reasoning' && !String(part.text || '').trim()))
                    .map((part) =>
                      part.type === 'reasoning' ? { ...part, streaming: false } : part
                    );
                  return { ...msg, contentParts: nextParts };
                }));
              }

              if (eventType === 'tool_call_start') {
                nonTextOutputSeen = true;
                releaseTransientSkillActivity();
                const nextActivity = `Using Tool: ${toolCallName}`;
                setStreamingActivity(nextActivity);
                upsertStreamEvent({
                  id: `tool:${toolCallId || toolCallName}`,
                  kind: 'tool',
                  label: `Using ${toolCallName}`,
                  status: 'running',
                });
                const nowIso = new Date().toISOString();
                const toolArgs =
                  (event.arguments && typeof event.arguments === 'object')
                    ? event.arguments
                    : (eventData.arguments && typeof eventData.arguments === 'object')
                      ? eventData.arguments
                      : {};
                setMessages(prev => prev.map(msg =>
                  msg.id === assistantMsgId
                    ? {
                        ...msg,
                        contentParts: appendAnalysisLine(
                          msg.contentParts || [],
                          describeAnalysisToolStart(toolCallName, toolArgs as Record<string, unknown>),
                        ),
                        thinkingStartedAt: msg.thinkingStartedAt || nowIso,
                      }
                    : msg
                ));
                upsertToolCall('running', {
                  arguments: toolArgs,
                });
              } else if (eventType === 'tool_call_result') {
                nonTextOutputSeen = true;
                const nowIso = new Date().toISOString();
                const toolResultPayload = (event.result ?? event.output ?? eventData.result ?? eventData.output ?? null) as Record<string, any> | null;
                setMessages(prev => prev.map(msg =>
                  msg.id === assistantMsgId
                    ? {
                        ...msg,
                        contentParts: appendAnalysisLine(
                          msg.contentParts || [],
                          describeAnalysisToolResult(toolCallName),
                        ),
                        thinkingStartedAt: msg.thinkingStartedAt || nowIso,
                      }
                    : msg
                ));
                upsertToolCall('completed', {
                  output: toolResultPayload,
                });
                completeStreamEvent(`tool:${toolCallId || toolCallName}`, 'complete');
                // Extract ext-app cards embedded in the tool result.
                // Backend sends cards in either `_extAppCards` or `cards` field.
                const embeddedCards = Array.isArray(toolResultPayload?._extAppCards)
                  ? toolResultPayload._extAppCards
                  : Array.isArray(toolResultPayload?.cards)
                    ? toolResultPayload.cards
                    : [];
                if (embeddedCards.length > 0) {
                  const embeddedInvocationId = String(
                    toolResultPayload?._invocationId || toolResultPayload?.invocationId || toolCallId || ''
                  ).trim();
                  const pendingConfirmation = pickPendingConfirmationCard(embeddedCards);
                  const sessionMeta = (sessionRef.current?.context?.metadata || session?.context?.metadata || {}) as Record<string, any>;
                  const resolvedBpId = String(
                    sessionMeta.businessProfileId
                    || sessionMeta.business_profile_id
                    || financeContext.business_profile_id
                    || ''
                  ).trim() || null;
                  const minimalScope: import('../api/capabilities').CapabilityScope = {
                    businessProfileId: resolvedBpId,
                    opsDomain: ((sessionMeta.opsDomain || sessionMeta.domain || financeContext.domain || 'finance_ops') as import('../api/capabilities').CapabilityScope['opsDomain']),
                    mode: 'chat',
                    monthKey: (sessionMeta.monthKey || sessionMeta.month_key || financeContext.month_key || null) as string | null,
                    sessionId: (session?.id || sessionRef.current?.id || sessionMeta.sessionId || sessionMeta.session_id || null) as string | null,
                    topicId: (sessionMeta.topicId || sessionMeta.topic_id || null) as string | null,
                    modeContext: (sessionMeta.modeContext || sessionMeta.mode_context || sessionMeta.threadType || null) as import('../api/capabilities').CapabilityScope['modeContext'],
                  };
                  const runtimeCards: RuntimeExtAppCard[] = embeddedCards.map((card: any) => ({
                    ...card,
                    invocationId: embeddedInvocationId,
                    scope: minimalScope,
                  }));
                  setExtAppCards((prev) => mergeRuntimeExtAppCards(prev, runtimeCards));
                  // Also embed into tool output for persistence across refreshes
                  upsertToolCall('completed', {
                    output: {
                      ...(typeof toolResultPayload === 'object' ? toolResultPayload : {}),
                      _extAppCards: embeddedCards,
                      _invocationId: embeddedInvocationId,
                    },
                  });
                  if (pendingConfirmation) {
                    setMessages(prev => prev.map(msg => {
                      if (msg.id !== assistantMsgId) return msg;
                      const existingCheckpoint = getMessageRuntimeCheckpoint(msg) || {};
                      return {
                        ...msg,
                        metadata: mergeMessageMetadata(msg, {
                          runtimeCheckpoint: {
                            ...existingCheckpoint,
                            status: 'pending_confirmation',
                            pendingConfirmation: {
                              ...pendingConfirmation,
                              invocationId:
                                pendingConfirmation.invocationId || embeddedInvocationId || undefined,
                            },
                            awaitingAgentInput: false,
                            requestId: existingCheckpoint.requestId,
                            requestMessage: existingCheckpoint.requestMessage,
                          },
                        }),
                      };
                    }));
                  }
                }
              } else if (eventType === 'tool_call_error') {
                const toolError = String(event.error || eventData.error || 'Tool call failed');
                const nowIso = new Date().toISOString();
                upsertStreamEvent({
                  id: `tool:${toolCallId || toolCallName}`,
                  kind: 'tool',
                  label: `Using ${toolCallName}`,
                  detail: toolError,
                  status: 'error',
                });
                setMessages(prev => prev.map(msg =>
                  msg.id === assistantMsgId
                    ? {
                        ...msg,
                        contentParts: appendAnalysisLine(
                          msg.contentParts || [],
                          describeAnalysisToolError(toolCallName, toolError),
                        ),
                        thinkingStartedAt: msg.thinkingStartedAt || nowIso,
                      }
                    : msg
                ));
                upsertToolCall('error', {
                  error: toolError,
                });
              }

              if (eventType === 'status_update') {
                nonTextOutputSeen = true;
                releaseTransientSkillActivity();
                const label = String(event.label || eventData.label || '').trim();
                const detail = String(event.detail || eventData.detail || '').trim();
                const statusFields = normalizeStatusPartFields(event as Record<string, any>, eventData as Record<string, any>);
                const nowIso = new Date().toISOString();
                if (label) {
                  setStreamingActivity(label);
                  upsertStreamEvent({
                    id: `status:${statusFields.taskId || statusFields.phase || label}`,
                    kind: 'status',
                    label,
                    detail: detail || undefined,
                    status: 'active',
                  });
                  setMessages(prev => prev.map(msg => {
                    if (msg.id !== assistantMsgId) return msg;
                    const nextParts = appendAnalysisLine(
                      [...(msg.contentParts || [])],
                      describeAnalysisStatus(label, detail || undefined),
                    );
                    nextParts.push({
                      type: 'status',
                      label,
                      detail: detail || undefined,
                      ...statusFields,
                    });
                    return {
                      ...msg,
                      contentParts: nextParts,
                      thinkingStartedAt: msg.thinkingStartedAt || nowIso,
                    };
                  }));
                }
              }

              // Handle ext-app cards delivered as a separate SSE event
              if (eventType === 'ext_app_cards' && Array.isArray(event.cards) && event.invocationId) {
                nonTextOutputSeen = true;
                const extInvocationId = String(event.invocationId);
                const sessionMeta = (sessionRef.current?.context?.metadata || session?.context?.metadata || {}) as Record<string, any>;
                const minimalScope: import('../api/capabilities').CapabilityScope = {
                  businessProfileId: (sessionMeta.businessProfileId as string | null) || null,
                  opsDomain: ((sessionMeta.opsDomain || sessionMeta.domain || 'finance_ops') as import('../api/capabilities').CapabilityScope['opsDomain']),
                  mode: 'chat',
                  monthKey: (sessionMeta.monthKey as string | null) || null,
                  sessionId: (session?.id || sessionRef.current?.id || sessionMeta.sessionId || sessionMeta.session_id || null) as string | null,
                  topicId: (sessionMeta.topicId || sessionMeta.topic_id || null) as string | null,
                  modeContext: (sessionMeta.modeContext || sessionMeta.mode_context || sessionMeta.threadType || null) as import('../api/capabilities').CapabilityScope['modeContext'],
                };
                const incomingCards: RuntimeExtAppCard[] = event.cards.map((card: any) => ({
                  ...card,
                  invocationId: extInvocationId,
                  scope: minimalScope,
                }));
                if (incomingCards.length > 0) {
                  const pendingConfirmation = pickPendingConfirmationCard(event.cards);
                  setExtAppCards((prev) => mergeRuntimeExtAppCards(prev, incomingCards));
                  // Embed ext-app cards into both toolCalls and contentParts in a
                  // single setMessages call so the original tool result data is
                  // preserved (not overwritten) and cards persist across reloads.
                  setMessages(prev => prev.map(msg => {
                    if (msg.id !== assistantMsgId) return msg;

                    // --- update toolCalls ---
                    const tools = [...(msg.toolCalls || [])];
                    const matchToolIndex = toolCallId
                      ? tools.findIndex((t) => t.id === toolCallId)
                      : tools.length - 1;
                    if (matchToolIndex >= 0) {
                      const matchedTool = tools[matchToolIndex];
                      const existingOutput =
                        typeof matchedTool.output === 'object' && matchedTool.output
                          ? matchedTool.output
                          : {};
                      tools[matchToolIndex] = {
                        ...matchedTool,
                        output: {
                          ...existingOutput,
                          _extAppCards: event.cards,
                          _invocationId: extInvocationId,
                        },
                      };
                    }

                    // --- update contentParts ---
                    const nextParts = (msg.contentParts || []).map((part) => {
                      if (part.type !== 'tool_call') return part;
                      const existingResult =
                        typeof part.result === 'object' && part.result
                          ? (part.result as Record<string, unknown>)
                          : {};
                      const partInvocationId = String(
                        existingResult._invocationId || existingResult.invocationId || ''
                      ).trim();
                      const matchesTool =
                        (toolCallId && part.toolCallId === toolCallId)
                        || partInvocationId === extInvocationId
                        || String(part.toolCallId || '').includes(extInvocationId);
                      if (!matchesTool) return part;
                      return {
                        ...part,
                        result: {
                          ...existingResult,
                          _extAppCards: event.cards,
                          _invocationId: extInvocationId,
                        },
                      };
                    });

                    const nextMessage: ChatMessage = { ...msg, toolCalls: tools, contentParts: nextParts };
                    if (!pendingConfirmation) return nextMessage;
                    const existingCheckpoint = getMessageRuntimeCheckpoint(msg) || {};
                    return {
                      ...nextMessage,
                      metadata: mergeMessageMetadata(msg, {
                        runtimeCheckpoint: {
                          ...existingCheckpoint,
                          status: 'pending_confirmation',
                          pendingConfirmation: {
                            ...pendingConfirmation,
                            invocationId:
                              pendingConfirmation.invocationId || extInvocationId || undefined,
                          },
                          awaitingAgentInput: false,
                          requestId: existingCheckpoint.requestId,
                          requestMessage: existingCheckpoint.requestMessage,
                        },
                      }),
                    };
                  }));
                }
              }

              if (eventType === 'widget_block' && event.artifact?.content) {
                releaseTransientSkillActivity();
                const widgetId = String(
                  event.artifact.identifier || event.artifact.id || `${assistantMsgId}-widget`
                ).trim();
                const widgetHtml = String(event.artifact.content || '');
                setMessages(prev => prev.map(msg => {
                  if (msg.id !== assistantMsgId) return msg;
                  const nextParts = [...(msg.contentParts || [])];
                  const widgetPart = {
                    type: 'widget' as const,
                    html: widgetHtml,
                    streaming: false,
                    widgetId,
                  };
                  const existingIndex = nextParts.findIndex(
                    (part) => part.type === 'widget' && part.widgetId === widgetId
                  );
                  if (existingIndex >= 0) {
                    nextParts[existingIndex] = widgetPart;
                  } else {
                    nextParts.push(widgetPart);
                  }
                  return { ...msg, contentParts: nextParts };
                }));
                upsertStreamEvent({
                  id: `artifact:${widgetId}`,
                  kind: 'artifact',
                  label: String(event.artifact.title || 'Artifact ready'),
                  status: 'complete',
                });
              } else if (eventType === 'artifact_complete' && event.artifact?.content) {
                nonTextOutputSeen = true;
                releaseTransientSkillActivity();
                const artifact = {
                  ...(event.artifact || {}),
                  content: String(event.artifact?.content || streamingArtifact?.content || ''),
                };
                accumulatedContent = composeContentWithArtifact(
                  accumulatedContent,
                  artifact,
                  trailingContentAfterArtifact
                );
                trailingContentAfterArtifact = '';
                artifactStreamStarted = false;
                setMessages(prev => prev.map(msg =>
                  msg.id === assistantMsgId
                    ? {
                        ...msg,
                        content: accumulatedContent,
                      }
                    : msg
                ));
                setStreamingActivity('Finalizing');
                completeStreamEvent(`artifact:${artifact.identifier || artifact.id || 'generated'}`, 'complete');
                streamingArtifact = null;
              } else if (eventType === 'artifact_start') {
                nonTextOutputSeen = true;
                releaseTransientSkillActivity();
                artifactStreamStarted = true;
                setStreamingActivity('Generating Artifact');
                streamingArtifact = {
                  id: event.artifact?.id,
                  identifier: event.artifact?.identifier || event.artifact?.id,
                  title: event.artifact?.title || 'Generated artifact',
                  type: event.artifact?.type || 'text/markdown',
                  content: '',
                };
                upsertStreamEvent({
                  id: `artifact:${streamingArtifact.identifier || streamingArtifact.id || 'generated'}`,
                  kind: 'artifact',
                  label: streamingArtifact.title || 'Generating artifact',
                  detail: streamingArtifact.type || undefined,
                  status: 'running',
                });
                const artifactPreview = composeContentWithArtifact(
                  accumulatedContent,
                  streamingArtifact,
                  trailingContentAfterArtifact
                );
                setMessages(prev => prev.map(msg =>
                  msg.id === assistantMsgId
                    ? { ...msg, content: artifactPreview }
                    : msg
                ));
              } else if (eventType === 'artifact_delta') {
                if (!streamingArtifact) {
                  streamingArtifact = {
                    id: event.artifact?.id,
                    identifier: event.artifact?.identifier || event.artifact?.id,
                    title: event.artifact?.title || 'Generated artifact',
                    type: event.artifact?.type || 'text/markdown',
                    content: '',
                  };
                }
                streamingArtifact.content += String(event.artifact?.content || '');
                const artifactPreview = composeContentWithArtifact(
                  accumulatedContent,
                  streamingArtifact,
                  trailingContentAfterArtifact
                );
                setMessages(prev => prev.map(msg =>
                  msg.id === assistantMsgId
                    ? { ...msg, content: artifactPreview }
                    : msg
                ));
              } else if (eventType === 'agent_input_request') {
                awaitingAgentInput = true;
                releaseTransientSkillActivity();
                const note = String(event.message || event.content || 'Agent requested additional input.');
                const requestId = String(event.request_id || eventData.request_id || '').trim();
                const nowIso = new Date().toISOString();
                upsertStreamEvent({
                  id: `input:${requestId || 'agent'}`,
                  kind: 'input',
                  label: 'Waiting for input',
                  detail: note,
                  status: 'blocked',
                });
                setMessages(prev => prev.map(msg =>
                  msg.id === assistantMsgId
                    ? {
                        ...msg,
                        activity: 'Waiting For Input',
                        activityStartedAt: nowIso,
                        content: msg.content ? `${msg.content}\n\n${note}` : note,
                        metadata: mergeMessageMetadata(msg, {
                          runtimeCheckpoint: {
                            ...(getMessageRuntimeCheckpoint(msg) || {}),
                            status: 'awaiting_input',
                            awaitingAgentInput: true,
                            requestId: requestId || undefined,
                            requestMessage: note,
                          },
                        }),
                      }
                    : msg
                ));
              } else if (eventType === 'agent_input_resolved') {
                awaitingAgentInput = false;
                releaseTransientSkillActivity();
                setStreamingActivity('Resuming');
                completeStreamEvent(`input:${String(event.request_id || eventData.request_id || 'agent').trim() || 'agent'}`, 'complete');
                setMessages(prev => prev.map(msg => {
                  if (msg.id !== assistantMsgId) return msg;
                  const existingCheckpoint = getMessageRuntimeCheckpoint(msg);
                  if (!existingCheckpoint) return msg;
                  return {
                    ...msg,
                    metadata: mergeMessageMetadata(msg, {
                      runtimeCheckpoint: {
                        ...existingCheckpoint,
                        status: 'running',
                        awaitingAgentInput: false,
                        requestId: undefined,
                        requestMessage: undefined,
                      },
                    }),
                  };
                }));
              }

              const eventToolCall: ToolCall | undefined =
                toolCallId && (eventType === 'tool_call_start' || eventType === 'tool_call_result' || eventType === 'tool_call_error' || eventType === 'tool_call_killed')
                  ? {
                      id: toolCallId,
                      name: toolCallName,
                      arguments: (event.arguments && typeof event.arguments === 'object') ? event.arguments : {},
                      status:
                        eventType === 'tool_call_start'
                          ? 'running'
                          : eventType === 'tool_call_result'
                          ? 'completed'
                          : 'error',
                      output: eventType === 'tool_call_result' ? (event.result ?? event.output ?? null) : undefined,
                      // tool_call_killed is the watchdog's synthetic "tool stalled"
                      // event. Treat it like an error for the chip UI; the `reason`
                      // string explains the budget overrun so the user sees
                      // "Tool X stalled" instead of a silent failure.
                      error:
                        eventType === 'tool_call_error'
                          ? String(event.error || 'Tool call failed')
                          : eventType === 'tool_call_killed'
                          ? String(event.reason || `Tool call killed after ${event.elapsed_ms ?? '?'}ms`)
                          : undefined,
                    }
                  : undefined;

              onStreamEvent?.({
                type: event.type,
                sessionId: sessionId || session?.id || 'local',
                messageId: event.messageId || assistantMsgId,
                data: {
                  content: event.content,
                  toolCall: eventToolCall,
                  error: event.error,
                  detail: event.detail,
                  status_family: (event as any).status_family || (eventData as any).status_family,
                  worker_type: (event as any).worker_type || (eventData as any).worker_type,
                  artifact: event.artifact,
                  error_code: event.error_code,
                  trace_id: event.trace_id,
                  provider: event.provider,
                  model: event.model,
                  quality_failures: event.quality_failures,
                  reasoning: event.reasoning || eventData.reasoning,
                  phase: event.phase || eventData.phase,
                  request_id: event.request_id,
                  chat_session_id: event.chat_session_id,
                  task_id: event.task_id,
                  workspace_domain: event.workspace_domain,
                  business_profile_id: event.business_profile_id,
                  input_schema: event.input_schema,
                  title: event.title,
                },
                timestamp: event.timestamp || new Date().toISOString(),
              });
            },
            abortControllerRef.current.signal
          );
        } catch (err: any) {
          // Handle abort
          if (err.name === 'AbortError') {
            setMessages(prev => prev.filter(msg => msg.status !== 'streaming'));
            conversationRef.current.pop();
          }
          setIsLoading(false);
          setIsStreaming(false);
          setStreamingMessageId(null);
          abortControllerRef.current = null;
        }
      } else {
        const strictStreamingMsg = 'Streaming transport is required. Enable streaming and retry.';
        setError(strictStreamingMsg);
        onError?.(strictStreamingMsg);
        setMessages(prev => prev.map(msg =>
          msg.id === assistantMsgId
            ? { ...msg, content: strictStreamingMsg, status: 'error' as MessageStatus }
            : msg
        ));
        setIsLoading(false);
        setIsStreaming(false);
        setStreamingMessageId(null);
        abortControllerRef.current = null;
      }
      return;
    }

    const strictStreamingMsg = 'Streaming transport is required. Legacy WebSocket fallback is disabled.';
    setError(strictStreamingMsg);
    onError?.(strictStreamingMsg);
    setIsLoading(false);
    setIsStreaming(false);
    setStreamingMessageId(null);
    abortControllerRef.current = null;
  }, [session, createSession, initialMode, initialPlatformModelMode, onMessage, onError, refreshQueuedChatRuns, startDurableRunPolling, useSimpleMode]);

  // Switch agent mode
  const switchMode = useCallback(async (mode: AgentMode): Promise<void> => {
    // If we have an active session, create a new one with the new mode
    if (session) {
      await createSession(mode, session.context);
    }
  }, [session, createSession]);

  // Clear messages
  const clearMessages = useCallback(() => {
    if (session && !useSimpleMode) {
      agentChatApi.sessions.clearMessages(session.id).catch(console.error);
    }
    setMessages([]);
    conversationRef.current = [];
    pinnedAttachmentsHashRef.current = null;
    systemPreambleHashRef.current = null;
  }, [session, useSimpleMode]);

  // Retry last message
  const retryLastMessage = useCallback(async (): Promise<void> => {
    if (lastMessageRef.current) {
      const { content, attachments, opts } = lastMessageRef.current;
      // Remove the last error message if present
      setMessages(prev => {
        const lastMsg = prev[prev.length - 1];
        if (lastMsg?.status === 'error' && lastMsg.role === 'assistant') {
          return prev.slice(0, -1);
        }
        return prev;
      });
      await sendMessage(content, attachments, opts);
    }
  }, [sendMessage]);

  const applyPersistedSession = useCallback((persistedSession: ChatSession): ChatMessage[] => {
    const currentSessionId = String(persistedSession.id || sessionRef.current?.id || session?.id || '').trim();
    const hydratedMessages = (persistedSession.messages || []).map((message) =>
      hydrateMessageTranscript(message)
    );
    const nextSession: ChatSession = {
      ...persistedSession,
      messages: hydratedMessages,
    };
    sessionRef.current = nextSession;
    setSession(nextSession);
    setMessages(hydratedMessages);
    conversationRef.current = hydratedMessages
      .filter((message) => message.role === 'user' || message.role === 'assistant' || message.role === 'system')
      .map((message) => ({
        role: message.role as 'user' | 'assistant' | 'system',
        content: message.content,
      }));
    if (currentSessionId) {
      saveConversationToStorage(currentSessionId, hydratedMessages, {
        title: nextSession.title,
        summary: String(nextSession.context?.metadata?.summary || ''),
      });
    }
    onSessionChange?.(nextSession);
    return hydratedMessages;
  }, [onSessionChange, session?.id]);

  const editMessageAndBranch = useCallback(async (messageId: string, nextContent: string): Promise<void> => {
    const currentSession = sessionRef.current || session;
    const sessionId = String(currentSession?.id || '').trim();
    const content = String(nextContent || '').trim();
    if (!sessionId || !messageId || !content) return;

    setError(null);
    setIsLoading(true);
    try {
      const result = await chatSessionsApi.editMessage(sessionId, messageId, { content });
      const branchMessages = applyPersistedSession(result.session);
      const replyToMessageId = String(result.replyToMessageId || result.message?.id || '').trim();
      if (!replyToMessageId || !result.branchId) {
        throw new Error('Edited branch did not return a reply anchor');
      }
      await sendMessage(content, undefined, {
        branchRun: {
          branchId: result.branchId,
          replyToMessageId,
          editedFromMessageId: result.editedFromMessageId || messageId,
          skipUserAppend: true,
          messages: branchMessages.map((message) => ({
            role: message.role as 'user' | 'assistant' | 'system',
            content: message.content,
          })),
        },
      });
    } catch (err: any) {
      const message = normalizeAgentChatError(err, 'Failed to edit chat message');
      setError(message);
      onError?.(message);
      setIsLoading(false);
    }
  }, [applyPersistedSession, onError, sendMessage, session]);

  const regenerateMessageBranch = useCallback(async (messageId: string): Promise<void> => {
    const currentSession = sessionRef.current || session;
    const sessionId = String(currentSession?.id || '').trim();
    if (!sessionId || !messageId) return;

    setError(null);
    setIsLoading(true);
    try {
      const result = await chatSessionsApi.regenerateMessage(sessionId, messageId);
      const branchMessages = applyPersistedSession(result.session);
      const latestUser = [...branchMessages].reverse().find((message) => message.role === 'user');
      const content = String(latestUser?.content || '').trim();
      const replyToMessageId = String(result.replyToMessageId || latestUser?.id || '').trim();
      if (!content || !replyToMessageId || !result.branchId) {
        throw new Error('Regenerated branch did not return a user anchor');
      }
      await sendMessage(content, undefined, {
        branchRun: {
          branchId: result.branchId,
          replyToMessageId,
          regeneratedFromMessageId: result.regeneratedFromMessageId || messageId,
          skipUserAppend: true,
          messages: branchMessages.map((message) => ({
            role: message.role as 'user' | 'assistant' | 'system',
            content: message.content,
          })),
        },
      });
    } catch (err: any) {
      const message = normalizeAgentChatError(err, 'Failed to regenerate message');
      setError(message);
      onError?.(message);
      setIsLoading(false);
    }
  }, [applyPersistedSession, onError, sendMessage, session]);

  const selectMessageVersion = useCallback(async (messageId: string): Promise<void> => {
    const currentSession = sessionRef.current || session;
    const sessionId = String(currentSession?.id || '').trim();
    if (!sessionId || !messageId) return;
    try {
      const persistedSession = await chatSessionsApi.selectMessageVersion(sessionId, messageId);
      applyPersistedSession(persistedSession);
    } catch (err: any) {
      const message = normalizeAgentChatError(err, 'Failed to switch message version');
      setError(message);
      onError?.(message);
    }
  }, [applyPersistedSession, onError, session]);

  // Cancel streaming
  const cancelStreaming = useCallback(() => {
    const durableRunId = activeDurableRunIdRef.current;
    if (durableRunId) {
      void chatRunsApi.stop(durableRunId).catch((error) => {
        console.debug('[useAgentChat] Failed to stop durable chat run', error);
      });
      setMessages(prev => prev.map(msg =>
        msg.status === 'streaming' && msg.role === 'assistant'
          ? {
              ...msg,
              activity: 'Stopping',
              activityStartedAt: new Date().toISOString(),
              metadata: mergeMessageMetadata(msg, {
                durableRunStatus: 'stopping',
              }),
            }
          : msg
      ));
      return;
    }

    // In simple mode, abort the fetch request
    if (useSimpleMode && abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
      setIsStreaming(false);
      setIsLoading(false);
      setStreamingMessageId(null);
      // Remove the streaming message
      setMessages(prev => prev.filter(msg => msg.status !== 'streaming'));
      return;
    }

    // In WebSocket mode, call the cancel API
    if (streamingMessageId) {
      agentChatApi.messages.cancel(streamingMessageId).catch(console.error);
      setIsStreaming(false);
      setStreamingMessageId(null);
    }
  }, [streamingMessageId, useSimpleMode]);

  const editQueuedChatRun = useCallback(async (runId: string, nextPrompt: string): Promise<void> => {
    const cleanRunId = String(runId || '').trim();
    const cleanPrompt = String(nextPrompt || '').trim();
    if (!cleanRunId || !cleanPrompt) return;
    const current = queuedChatRuns.find((run) => run.id === cleanRunId);
    await chatRunsApi.updateQueued(cleanRunId, {
      messages: [{ role: 'user', content: cleanPrompt }],
      metadata: {
        ...((current?.metadata || {}) as Record<string, any>),
        latestUserMessage: cleanPrompt,
        editedAt: new Date().toISOString(),
      },
    });
    await refreshQueuedChatRuns(current?.session_key || sessionRef.current?.id || session?.id).catch(() => []);
  }, [queuedChatRuns, refreshQueuedChatRuns, session?.id]);

  const deleteQueuedChatRun = useCallback(async (runId: string): Promise<void> => {
    const cleanRunId = String(runId || '').trim();
    if (!cleanRunId) return;
    const current = queuedChatRuns.find((run) => run.id === cleanRunId);
    await chatRunsApi.deleteQueued(cleanRunId);
    await refreshQueuedChatRuns(current?.session_key || sessionRef.current?.id || session?.id).catch(() => []);
  }, [queuedChatRuns, refreshQueuedChatRuns, session?.id]);

  const advanceQueuedChatRun = useCallback(async (runId: string): Promise<void> => {
    const cleanRunId = String(runId || '').trim();
    if (!cleanRunId) return;
    const current = queuedChatRuns.find((run) => run.id === cleanRunId);
    await chatRunsApi.advance(cleanRunId);
    await refreshQueuedChatRuns(current?.session_key || sessionRef.current?.id || session?.id).catch(() => []);
  }, [queuedChatRuns, refreshQueuedChatRuns, session?.id]);

  // List sessions
  const listSessions = useCallback(async (): Promise<ChatSessionSummary[]> => {
    // In simple mode, backend chat history is authoritative. Keep only local
    // draft summaries for unsent/new sessions that have not persisted yet.
    if (useSimpleMode) {
      const stored = getStoredSessions();
      try {
        const persisted = await chatSessionsApi.list();
        const persistedIds = new Set(persisted.map((row) => row.id));
        const localDrafts = stored
          .filter((row) => !persistedIds.has(row.id))
          .map((row) => ({
            id: row.id,
            mode: row.mode,
            title: row.title,
            status: 'active' as const,
            messageCount: row.messageCount,
            lastMessage: row.metadata?.summary,
            createdAt: row.createdAt,
            updatedAt: row.updatedAt,
          }));
        const merged = [...persisted, ...localDrafts];
        return merged.sort((a, b) => {
          if (a.messageCount > 0 && b.messageCount === 0) return -1;
          if (b.messageCount > 0 && a.messageCount === 0) return 1;
          return new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime();
        });
      } catch (err: any) {
        console.warn('Persisted chat sessions unavailable, falling back to local cache:', err?.message || err);
      }
      const sorted = [...stored].sort((a, b) => {
        if (a.messageCount > 0 && b.messageCount === 0) return -1;
        if (b.messageCount > 0 && a.messageCount === 0) return 1;
        return new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime();
      });
      return sorted.map(s => ({
        id: s.id,
        mode: s.mode,
        title: s.title,
        status: 'active' as const,
        messageCount: s.messageCount,
        lastMessage: s.metadata?.summary,
        createdAt: s.createdAt,
        updatedAt: s.updatedAt,
      }));
    }
    try {
      return await agentChatApi.sessions.list();
    } catch (err: any) {
      // Don't show error if endpoint doesn't exist
      console.warn('Sessions API not available:', err.message);
      return [];
    }
  }, [useSimpleMode]);

  // Delete session
  const deleteSession = useCallback(async (sessionId: string): Promise<void> => {
    // In simple mode, persisted chat state lives in Postgres. Only lightweight
    // draft metadata and transient in-tab caches remain client-side.
    if (useSimpleMode) {
      try {
        await chatSessionsApi.delete(sessionId);
      } catch (err) {
        console.debug('[useAgentChat] Persisted delete unavailable', err);
      }
      const sessions = getStoredSessions();
      const filtered = sessions.filter(s => s.id !== sessionId);
      saveStoredSessions(filtered);
      deleteStoredMessages(sessionId);
      deleteStoredExtAppCards(sessionId);
      deleteStoredPendingActions(sessionId);

      if (session?.id === sessionId) {
        sessionRef.current = null;
        setSession(null);
        setMessages([]);
        conversationRef.current = [];
        pinnedAttachmentsHashRef.current = null;
        systemPreambleHashRef.current = null;
      }
      return;
    }

    try {
      await agentChatApi.sessions.delete(sessionId);
      if (session?.id === sessionId) {
        sessionRef.current = null;
        setSession(null);
        setMessages([]);
        streamRef.current?.disconnect();
      }
    } catch (err: any) {
      const errorMsg = normalizeAgentChatError(err, 'Failed to delete session');
      onError?.(errorMsg);
    }
  }, [session, onError, useSimpleMode]);

  // Initialize with existing session
  useEffect(() => {
    if (initialSessionId) {
      loadSession(initialSessionId);
    } else if (useSimpleMode) {
      // In simple mode, we're always "connected"
      setIsConnected(true);
    }
  }, [initialSessionId, loadSession, useSimpleMode]);

  useEffect(() => {
    sessionRef.current = session;
    sessionIdRef.current = session?.id || null;
  }, [session]);

  // Restore ext-app cards and pending actions when session changes
  useEffect(() => {
    if (session?.id) {
      const restoredCards = restorePersistentExtAppCards(
        session.id,
        messages.length > 0 ? messages : (session.messages || []),
        (session.context?.metadata || {}) as Record<string, unknown>,
      );
      const restoredActions = getStoredPendingActions(session.id);
      // Use the raw setters to avoid re-persisting what we just loaded
      _setExtAppCards(restoredCards);
      _setPendingActions(restoredActions);
    } else {
      _setExtAppCards([]);
      _setPendingActions([]);
    }
  }, [session?.id]);

  useEffect(() => {
    if (!session?.id) return;
    let cancelled = false;
    const sessionId = session.id;
    const metadata = (session.context?.metadata || {}) as Record<string, unknown>;

    void capabilitiesApi.getSessionCards(sessionId)
      .then(({ records }) => {
        if (cancelled || !Array.isArray(records) || records.length === 0) return;
        const runtimeCards = extractExtAppCardsFromSessionRecords(sessionId, records, metadata);
        if (runtimeCards.length === 0) return;
        setExtAppCards((prev) => mergeRuntimeExtAppCards(prev, runtimeCards));
      })
      .catch(() => {
        // Best-effort rehydration. Missing server state should not block chat.
      });

    return () => {
      cancelled = true;
    };
  }, [session?.id, setExtAppCards]);

  useEffect(() => {
    if (!session?.id || extAppCards.length === 0) return;

    const pollableCards = extAppCards.filter(isGrowthWorkerCard);
    if (pollableCards.length === 0) return;

    let cancelled = false;
    let timerId: number | null = null;

    const poll = async () => {
      try {
        const updates = (
          await Promise.all(
            pollableCards.map(async (card) => {
              const taskId = getGrowthWorkerTaskId(card);
              if (!taskId) return null;
              const response = await capabilitiesApi.getGrowthWorkerTaskCard(taskId);
              if (!response?.success || !response.card) return null;
              return {
                ...response.card,
                invocationId: card.invocationId,
                scope: card.scope,
                chainId: card.chainId ?? null,
              } as RuntimeExtAppCard;
            }),
          )
        ).filter((card): card is RuntimeExtAppCard => Boolean(card));

        if (!cancelled && updates.length > 0) {
          setExtAppCards((prev) => mergeGrowthWorkerCardUpdates(prev, updates));
        }
      } catch {
        // Best-effort polling only.
      } finally {
        if (!cancelled) {
          timerId = window.setTimeout(poll, 4000);
        }
      }
    };

    void poll();

    return () => {
      cancelled = true;
      if (timerId != null) window.clearTimeout(timerId);
    };
  }, [session?.id, extAppCards, setExtAppCards]);

  useEffect(() => {
    if (!session?.id || extAppCards.length === 0) return;

    const pollableCards = extAppCards.filter(isInvocationStatusPollableCard);
    if (pollableCards.length === 0) return;

    const cardsByInvocation = new Map<string, RuntimeExtAppCard>();
    for (const card of pollableCards) {
      if (!cardsByInvocation.has(card.invocationId)) {
        cardsByInvocation.set(card.invocationId, card);
      }
    }
    const invocationIds = Array.from(cardsByInvocation.keys());
    let cancelled = false;
    let timerId: number | null = null;

    const poll = async () => {
      try {
        const response = await capabilitiesApi.batchInvocationStatus(invocationIds);
        const updates: RuntimeExtAppCard[] = [];
        for (const item of response.invocations || []) {
          const invocationId = String(item.invocationId || '').trim();
          const sourceCard = cardsByInvocation.get(invocationId);
          if (!sourceCard || !Array.isArray(item.cards)) continue;
          for (const card of item.cards) {
            updates.push({
              ...card,
              invocationId,
              scope: sourceCard.scope,
              chainId: sourceCard.chainId ?? null,
            });
          }
        }

        if (!cancelled && updates.length > 0) {
          setExtAppCards((prev) => mergeRuntimeExtAppCards(prev, updates));
        }
      } catch {
        // Best-effort polling only.
      } finally {
        if (!cancelled) {
          timerId = window.setTimeout(poll, 4000);
        }
      }
    };

    void poll();

    return () => {
      cancelled = true;
      if (timerId != null) window.clearTimeout(timerId);
    };
  }, [session?.id, extAppCards, setExtAppCards]);

  useEffect(() => {
    pendingActionsRef.current = pendingActions;
  }, [pendingActions]);

  useEffect(() => {
    notionPickerRef.current = notionPicker;
  }, [notionPicker]);

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      streamRef.current?.disconnect();
      clearDurableRunPolling();
    };
  }, [clearDurableRunPolling]);

  // Execute a confirmed action
  const executeAction = useCallback(async (action: ActionProposal): Promise<{ success: boolean; message?: string; error?: string }> => {
    try {
      const actionType = String(action.action_type || '');
      const meta = (sessionRef.current?.context?.metadata || session?.context?.metadata || {}) as Record<string, any>;
      const capabilityScope = buildChatCapabilityScopeFromMetadata({
        ...meta,
        sessionId: session?.id || meta.sessionId || meta.session_id,
      });

      const execution = await capabilitiesApi.execute({
        key: 'execute_action_proposal',
        scope: capabilityScope,
        args: { action },
        confirmed: true,
      });
      const runtimeCards = toRuntimeExtAppCards(execution, capabilityScope);
      if (runtimeCards.length > 0) {
        setExtAppCards((prev) => mergeRuntimeExtAppCards(prev, runtimeCards));
      }
      const response = {
        success: !!execution.result?.success,
        message: execution.result?.data?.message as string | undefined,
        result: execution.result?.data?.result as Record<string, any> | undefined,
        error: execution.result?.error || undefined,
      };

      // Add result message to chat
      const resultUrl = String(response.result?.url || '').trim();
      const financeActionArtifact =
        actionType === 'attio_create_task'
          ? buildAttioActionResultArtifact(
              action,
              response.success ? 'completed' : 'failed',
              response.success ? (response.message || 'Attio follow-up task created.') : (response.error || 'Attio task creation failed.'),
              resultUrl || undefined,
            )
          : '';
      const resultMessage: ChatMessage = {
        id: `action-result-${Date.now()}`,
        sessionId: session?.id || 'local',
        role: 'assistant',
        content:
          actionType === 'attio_create_task'
            ? [
                response.success
                  ? `Action "${action.title}" executed successfully. ${response.message || ''}${resultUrl ? `\n${resultUrl}` : ''}`
                  : `Action failed: ${response.error || 'Unknown error'}`,
                financeActionArtifact,
              ]
                .filter(Boolean)
                .join('\n\n')
            : response.success
            ? `Action "${action.title}" executed successfully. ${response.message || ''}${resultUrl ? `\n${resultUrl}` : ''}`
            : `Action failed: ${response.error || 'Unknown error'}`,
        status: 'complete',
        createdAt: new Date().toISOString(),
      };
      setMessages((prev) => [...prev, resultMessage]);

      // Remove from pending actions
      setPendingActions((prev) => prev.filter((a) => a !== action));

      return response;
    } catch (err: any) {
      const errorMsg = normalizeAgentChatError(err, 'Failed to execute action');
      setError(errorMsg);
      if (String(action.action_type || '') === 'attio_create_task') {
        const resultMessage: ChatMessage = {
          id: `action-result-${Date.now()}`,
          sessionId: session?.id || 'local',
          role: 'assistant',
          content: [
            `Action failed: ${errorMsg}`,
            buildAttioActionResultArtifact(action, 'failed', errorMsg),
          ].join('\n\n'),
          status: 'complete',
          createdAt: new Date().toISOString(),
        };
        setMessages((prev) => [...prev, resultMessage]);
        setPendingActions((prev) => prev.filter((a) => a !== action));
      }
      return { success: false, error: errorMsg };
    }
  }, [session]);

  // Cancel/dismiss a proposed action
  const dismissAction = useCallback((action: ActionProposal) => {
    setPendingActions((prev) => prev.filter((a) => a !== action));

    // Add cancellation message to chat
    const cancelMessage: ChatMessage = {
      id: `action-cancel-${Date.now()}`,
      sessionId: session?.id || 'local',
      role: 'assistant',
      content:
        action.action_type === 'attio_create_task'
          ? [
              `Action "${action.title}" was cancelled.`,
              buildAttioActionResultArtifact(
                action,
                'cancelled',
                'The finance owner cancelled the Attio follow-up task before execution.',
              ),
            ].join('\n\n')
          : `Action "${action.title}" was cancelled.`,
      status: 'complete',
      createdAt: new Date().toISOString(),
    };
    setMessages(prev => [...prev, cancelMessage]);
  }, [session]);

  // Clear all pending actions
  const clearPendingActions = useCallback(() => {
    setPendingActions([]);
  }, [setPendingActions]);

  const clearExtAppCards = useCallback(() => {
    setExtAppCards([]);
  }, [setExtAppCards]);

  // =========================================================================
  // AUTO MODE FUNCTIONS
  // =========================================================================

  // Execute an Auto mode action
  const executeAutoModeAction = useCallback(async (
    action: AutoModeActionProposal,
    autoExecuted: boolean = false
  ): Promise<{ success: boolean; message?: string; error?: string }> => {
    try {
      const response = await autoModeApi.executeAction({
        action_id: action.id,
        auto_executed: autoExecuted,
      });

      // Add result message to chat
      const resultMessage: ChatMessage = {
        id: `auto-action-result-${Date.now()}`,
        sessionId: session?.id || 'local',
        role: 'assistant',
        content: response.success
          ? `${autoExecuted ? '▶▶ Auto-executed: ' : ''}${action.title} completed successfully. ${response.message || ''}`
          : `Action failed: ${response.error || 'Unknown error'}`,
        status: 'complete',
        createdAt: new Date().toISOString(),
      };
      setMessages(prev => [...prev, resultMessage]);

      // Clear the action proposal
      setAutoModeAction(null);

      return response;
    } catch (err: any) {
      const errorMsg = normalizeAgentChatError(err, 'Failed to execute action');
      setError(errorMsg);
      return { success: false, error: errorMsg };
    }
  }, [session]);

  // Cancel an Auto mode action
  const cancelAutoModeAction = useCallback(async (action: AutoModeActionProposal) => {
    try {
      await autoModeApi.cancelAction(action.id);

      // Add cancellation message to chat
      const cancelMessage: ChatMessage = {
        id: `auto-action-cancel-${Date.now()}`,
        sessionId: session?.id || 'local',
        role: 'assistant',
        content: `Action "${action.title}" was cancelled.`,
        status: 'complete',
        createdAt: new Date().toISOString(),
      };
      setMessages(prev => [...prev, cancelMessage]);

      // Clear the action proposal
      setAutoModeAction(null);
    } catch (err: any) {
      console.error('Failed to cancel action:', err);
    }
  }, [session]);

  // Toggle auto-execute mode
  const toggleAutoExecute = useCallback(async (enabled: boolean) => {
    if (!autoModeSessionId) {
      // Just update local state if no server session
      setAutoExecuteEnabled(enabled);
      return;
    }

    try {
      const response = await autoModeApi.toggleAutoExecute({
        chat_session_id: autoModeSessionId,
        enabled,
      });

      if (response.success) {
        setAutoExecuteEnabled(response.auto_execute);
      }
    } catch (err: any) {
      console.error('Failed to toggle auto-execute:', err);
      // Still update local state
      setAutoExecuteEnabled(enabled);
    }
  }, [autoModeSessionId]);

  // Clear Auto mode action
  const clearAutoModeAction = useCallback(() => {
    setAutoModeAction(null);
  }, []);

  return {
    // State
    session,
    messages,
    isConnected,
    isLoading,
    isStreaming,
    error,
    pendingActions, // Proposed actions awaiting confirmation
    extAppCards,
    queuedChatRuns,

    // Auto mode state
    autoModeAction,
    autoExecuteEnabled,
    lastIntentType,
    isAutoExecuting,
    autoExecutionId,

    // Browser mode state
    isBrowserExecuting,
    browserExecutionId,
    browserVncUrl,
    browserVncInfo,

    // Code mode state
    isCodeExecuting,
    codeExecutionId,
    lastGeneratedCode,
    selectedModel,
    setSelectedModel,

    // Actions
    sendMessage,
    createSession,
    switchMode,
    clearMessages,
    retryLastMessage,
    cancelStreaming,
    editQueuedChatRun,
    deleteQueuedChatRun,
    advanceQueuedChatRun,

    // Action execution
    executeAction,
    dismissAction,
    clearPendingActions,
    clearExtAppCards,
    setExtAppCards,
    persistArtifact,
    editMessageAndBranch,
    regenerateMessageBranch,
    selectMessageVersion,

    // Auto mode actions
    executeAutoModeAction,
    cancelAutoModeAction,
    toggleAutoExecute,
    clearAutoModeAction,

    // Session management
    loadSession,
    listSessions,
    deleteSession,
  };
}

export default useAgentChat;
