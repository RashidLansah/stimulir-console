import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ChangeEvent, type Dispatch, type ReactNode, type SetStateAction } from 'react';
import { createPortal } from 'react-dom';
import {
  BriefcaseBusiness,
  Beaker,
  Camera,
  Check,
  ChevronLeft,
  ChevronRight,
  ChevronsDown,
  ChevronsUp,
  FileText,
  GripVertical,
  Image,
  LayoutDashboard,
  Link2,
  Monitor,
  PanelRightClose,
  PanelRightOpen,
  Plus,
  Radar,
  Send,
  StopCircle,
  Terminal,
  Timer,
  UserPlus,
  Wrench,
  X,
} from 'lucide-react';
import { Group, Panel, Separator } from 'react-resizable-panels';
import { cn } from '@/lib/utils';
import { ChatMessage } from '@/components/agent-chat/ChatMessage';
import { ActionProposalCard } from '@/components/agent-chat/ActionProposalCard';
import { ExtAppCardHost } from '@/components/agent-chat/ExtAppCardHost';
import { AnimatePresence, motion } from 'framer-motion';
import {
  ArtifactContent,
  ArtifactPane,
  ArtifactFullscreen,
  type ArtifactDownloadActions,
  type ArtifactPublishAction,
  type ArtifactRenderSnapshot,
} from '@/components/context-studio/ArtifactPane';
import { MonthYearSelector } from '@/components/layout/MonthYearSelector';
import { TaskCardMini } from '@/components/tasks/TaskCardMini';
import type { Task } from '@/components/tasks/TaskCard';
import { useAgentChat } from '@/lib/hooks/useAgentChat';
import { useBusinessAiAccess } from '@/lib/hooks/useBusinessAiAccess';
import {
  useReasoningEffort,
  reasoningEffortLabel,
  REASONING_EFFORT_OPTIONS,
  type ReasoningEffortOption,
} from '@/lib/hooks/useReasoningEffort';
import type { ReasoningEffort } from '@/lib/hooks/useAgentChat';
import { publishOpsWorkspaceContext, useBusiness } from '@/lib/business-context';
import { SuggestedPrompts } from '@/components/agent-chat/SuggestedPrompts';
import { useContextStudioStore } from '@/lib/stores/context-studio-store';
import {
  isInlineWidgetArtifactPayload,
  normalizeArtifactContentForType,
  parseArtifactsFromText,
  toArtifactType,
} from '@/lib/artifacts/parser';
import type { ParsedArtifactPayload, ArtifactRecord, StudioMode } from '@/lib/types/artifacts';
import type {
  ActionProposal,
  ChatAttachment,
  ChatMessage as AgentChatMessage,
  PlatformModelMode,
  StreamEvent,
} from '@/lib/types/agent-chat';
import type { ContextTaskAttachment } from '@/lib/agent-chat/context-pack';
import { useAuth } from '@/lib/auth/auth-context';
import { StimulirLogo } from '@/components/brand/StimulirLogo';
import { useToast } from '@/components/ui/toaster';
import { HoverTooltip } from '@/components/ui/hover-tooltip';
import { PreviewIndicator } from '@/components/ui/preview-indicator';
import { AgentInputForm } from '@/components/context/AgentInputForm';
import { useAppDialog } from '@/components/ui/app-dialog';
import type { ChatRun } from '@/lib/api/agent-chat';
import { formatNotionTargetScope, notionToolsApi, type NotionTarget, type OpsDomainTag } from '@/lib/api/notion-tools';
import { googleWorkspaceApi } from '@/lib/api/google-workspace';
import { connectIntegrationViaCapability } from '@/lib/api/integrations';
import {
  describeGoogleWorkspaceConnection,
  extractApiErrorDetail,
} from '@/lib/integrations/google-workspace-ui';
import { toolMailApi } from '@/lib/api/tool-mail';
import { storeReturnTo } from '@/lib/navigation/continuity';
import {
  OAUTH_EVENT_KEY,
  isFreshOAuthEvent,
  readLatestOAuthEvent,
  readOAuthEvent,
  type OAuthEventPayload,
} from '@/lib/integrations/oauth-events';
import {
  uploadChatAttachment,
} from '@/lib/api/chat-attachments';
import { GRID_ARTIFACT_MIME, getGridArtifactWorkbookIssue, parseGridArtifactContent } from '@/lib/types/grid-artifacts';
import { WORKBOOK_ARTIFACT_MIME, parseWorkbookArtifactContent } from '@/lib/types/workbook-artifacts';
import { leadsApi, signalsApi } from '@/lib/api/growth';
import type { RuntimeExtAppCard } from '@/lib/api/capabilities';
import { buildGrowthBoardCards, mapGrowthBoardCardToTask } from '@/lib/growth/board-mapper';
import { useDesktopVoiceMode } from '@/lib/voice/use-desktop-voice-mode';
import {
  sendVoiceSessionConfirmation,
  sendVoiceSessionMessage,
  updateVoiceSessionContext,
} from '@/lib/api/voice-sessions';
import { fetchChatInputRequests } from '@/lib/api/chat-input-requests';
import {
  EMPTY_VOICE_SESSION_STATE,
  type AgentArtifactEnvelope,
  type AgentConfirmationRequest,
  type AgentPhase,
  type VoiceSessionState,
} from '@/lib/agent-session/agui-state';
import {
  reduceVoiceAgentEvent,
  resolveVoiceArtifactEnvelopeId,
} from '@/lib/agent-session/agui-reducer';
import { coalesceFinanceArtifactRecords, coalesceFinanceParsedArtifacts } from '@/lib/types/finance-artifacts';
import {
  chooseDesktopWorkspace,
  detectLocalRuntimeClientPlatform,
  hydrateDesktopLocalRuntimePrefs,
  isPlaceholderWorkspacePath,
  persistDesktopLocalRuntimePrefs,
  readDeveloperWorkerPrefs,
  requestDesktopLocalSystemAccessApproval,
} from '@/lib/local-runtime/preferences';
import { readOverlayState, writeOverlayState } from '@/lib/ui/popover-continuity';
import { SETUP_TUTOR_TARGETS } from '@/lib/onboarding-tutor';
import { useLocation, useNavigate } from 'react-router-dom';
import apiClient from '@/lib/api/client';
import type { DesktopHeaderDensity } from '@/lib/hooks/useDesktopHeaderLayout';
import { TutorModeOverlay } from '@/components/context-studio/TutorModeOverlay';
import {
  readTutorModePreference,
  TUTOR_MODE_PREFERENCE_EVENT,
} from '@/lib/voice/tutor-mode-preference';
import {
  getLatestScopedLocalChatHistorySession,
  getLocalChatHistorySession,
} from '@/lib/agent-chat/history';
import { shouldAutoStartTutorVoiceSession } from '@/lib/voice/tutor-mode';
import { applyMonthScopeToTasks } from '@/lib/tasks/month-filter';
import {
  buildWorkspaceTutorTargets,
  isTutorEligibleThreadType,
  WORKSPACE_TUTOR_TARGET_IDS,
  workspaceTutorPromptTargetId,
} from '@/lib/workspace-tutor';
import { useTutorDirective } from '@/lib/use-tutor-directive';
import { useTutorPlanner } from '@/lib/tutor/use-tutor-planner';
import { useTutorCompletion, reportChatMessageSent, reportFirstArtifactGenerated } from '@/lib/tutor/use-tutor-completion';
import { readDesktopWorkspaceTasks } from '@/lib/ops/bootstrap-cache';
import { getOpsChatPath, writeLastOpsPrimaryMode } from '@/lib/ops/routing';

function makeArtifactId(scopeKey: string, parsed: ParsedArtifactPayload): string {
  const rawIdentifier = String(parsed.identifier || parsed.id || '').trim().toLowerCase();
  const rawTitle = String(parsed.title || '').trim().toLowerCase();
  const titleIsMeaningful = Boolean(rawTitle) && rawTitle !== 'generated artifact' && rawTitle !== 'artifact';
  const identifierLooksEphemeral =
    !rawIdentifier ||
    rawIdentifier === 'generated-artifact' ||
    rawIdentifier === 'artifact' ||
    /^artifact[-_]\d+$/i.test(rawIdentifier) ||
    /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(rawIdentifier);

  const rawBase = (titleIsMeaningful && identifierLooksEphemeral ? rawTitle : rawIdentifier || rawTitle || 'generated-artifact')
    .trim()
    .toLowerCase();
  const safeBase = rawBase
    .replace(/[^a-z0-9_-]+/g, '-')
    .replace(/^-+|-+$/g, '') || 'generated-artifact';
  return `${scopeKey}:${safeBase}`;
}

function getArtifactPayloadFromCardField(
  card: RuntimeExtAppCard,
  field: 'markdownArtifact' | 'gridArtifact' | 'artifactPayload',
  options?: { includePending?: boolean },
): ParsedArtifactPayload | null {
  const rawArtifact = card.payload?.[field];
  if (!rawArtifact || typeof rawArtifact !== 'object' || Array.isArray(rawArtifact)) return null;
  const artifact = rawArtifact as Record<string, unknown>;
  const content = String(artifact.content || '').trim();
  const rawIdentifier = String(artifact.identifier || artifact.id || card.payload?.artifactId || '').trim();
  const rawTitle = String(artifact.title || '').trim();
  if (!content && !options?.includePending) return null;
  if (!content && !rawIdentifier && !rawTitle) return null;
  const title = String(rawTitle || card.payload?.artifactName || card.title || 'Generated artifact').trim();
  return {
    id: String(artifact.id || rawIdentifier || '').trim() || undefined,
    identifier: rawIdentifier || undefined,
    title,
    type: String(artifact.type || 'text/markdown'),
    content,
  };
}

function getArtifactPayloadsFromExtAppCard(
  card: RuntimeExtAppCard,
  options?: { includePending?: boolean },
): ParsedArtifactPayload[] {
  if (card.status !== 'complete' && !options?.includePending) return [];
  const payloads = [
    getArtifactPayloadFromCardField(card, 'markdownArtifact', options),
    getArtifactPayloadFromCardField(card, 'gridArtifact', options),
    getArtifactPayloadFromCardField(card, 'artifactPayload', options),
  ].filter((payload): payload is ParsedArtifactPayload => Boolean(payload));
  const seen = new Set<string>();
  return payloads.filter((payload) => {
    const key = `${payload.identifier || payload.id || payload.title}:${payload.type}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

function artifactSupportsGoogleDocsExport(artifact: ArtifactRecord): boolean {
  return artifact.type === 'text/markdown' || artifact.type === 'text/html';
}

function artifactSupportsGoogleSheetsExport(artifact: ArtifactRecord): boolean {
  return artifact.type === GRID_ARTIFACT_MIME || artifact.type === WORKBOOK_ARTIFACT_MIME;
}

function buildGridArtifactRepairPrompt(artifact: ArtifactRecord, attempt: number): string {
  const title = String(artifact.title || 'grid artifact').trim() || 'grid artifact';
  const isRetry = attempt > 1;
  const isWorkbookArtifact = artifact.type === WORKBOOK_ARTIFACT_MIME;
  const parsed = isWorkbookArtifact
    ? parseWorkbookArtifactContent(String(artifact.content || ''))
    : parseGridArtifactContent(String(artifact.content || ''));
  const workbookIssue = getGridArtifactWorkbookIssue(parsed);
  const requiresFinancialWorkbook =
    Boolean(workbookIssue) ||
    /\b(financial\s+model|three[-\s]?statement|pro\s*forma|scenario\s+model|forecast\s+model|projection\s+model)\b/i.test(
      title
    );
  const canonicalModelLines = requiresFinancialWorkbook
    ? [
        '  "model": {',
        '    "kind": "sheet",',
        '    "sheets": [',
        '      {',
        '        "id": "assumptions",',
        '        "name": "Assumptions",',
        '        "columns": [{ "key": "A", "header": "Driver" }, { "key": "B", "header": "Value", "type": "number" }],',
        '        "rows": [{ "cells": { "A": { "value": "Monthly growth" }, "B": { "value": 0.08 } } }]',
        '      },',
        '      {',
        '        "id": "fs_month",',
        '        "name": "FS-Month",',
        '        "columns": [{ "key": "A", "header": "Metric" }, { "key": "B", "header": "Apr 2026", "type": "currency" }],',
        '        "rows": [{ "cells": { "A": { "value": "Revenue" }, "B": { "value": 10800, "formula": "=Revenue!B12*(1+Assumptions!B2)", "format": "currency" } } }]',
        '      }',
        '    ]',
        '  },',
      ]
    : [
        '  "model": {',
        '    "kind": "record",',
        '    "columns": [',
        '      { "id": "column_key", "label": "Column Label", "type": "string|number|currency|percent|date" }',
        '    ],',
        '    "rows": [',
        '      { "row_id": "row-1", "column_key": "value" }',
        '    ]',
        '  },',
      ];
  return [
    isRetry
      ? 'The previous repair still returned malformed or unparseable grid JSON.'
      : `Fix the malformed spreadsheet artifact attached to this message and resend it as a fresh ${artifact.type} artifact.`,
    `Keep the same business intent and title: "${title}".`,
    ...(requiresFinancialWorkbook
      ? [
          'This is a financial model workbook repair. Do not return a flat record grid.',
          'Use model.kind="sheet" with model.sheets containing multiple workbook sheets/subsheets.',
          'Include sheets such as Intro, Assumptions, Revenue, COGS, SG&A, CAPEX, FS-Month, and FS-Annual when relevant.',
          'Include formula cells with computed preview values and cross-sheet references such as =Revenue!B12-COGS!B12-\'SG&A\'!B19.',
        ]
      : []),
    `Return exactly one <antArtifact identifier="..." type="${isWorkbookArtifact ? WORKBOOK_ARTIFACT_MIME : GRID_ARTIFACT_MIME}" title="..."> block.`,
    'Inside the artifact body, output raw JSON only. No prose. No markdown. No code fences.',
    'Use the simplest canonical shape that will parse reliably:',
    '{',
    `  "type": "${isWorkbookArtifact ? WORKBOOK_ARTIFACT_MIME : GRID_ARTIFACT_MIME}",`,
    '  "schema_version": "1.0",',
    '  "grid_id": "stable-id",',
    ...canonicalModelLines,
    '  "capabilities": {',
    '    "editable": true,',
    '    "sortable": true,',
    '    "filterable": true',
    '  }',
    '}',
    requiresFinancialWorkbook
      ? 'Prefer model.kind="sheet" with model.sheets for this financial model workbook. Use formulas and per-cell A/B/C workbook objects where they express the model structure.'
      : 'Prefer model.kind="record". Do not use model.kind="sheet", tabs, detail_sections, formulas, or per-cell A/B/C workbook objects unless they are absolutely required.',
    'Do not use a string array for columns like ["Metric", "Value"]. Every column must be an object with id, label, and type.',
    'Every row must be an object keyed by those declared column ids.',
    'Do not copy a broken or read-only capabilities block from the malformed artifact. For repaired spreadsheet artifacts, capabilities.editable MUST be true.',
    requiresFinancialWorkbook
      ? 'Financial model workbook sections must become separate model.sheets, not flattened rows.'
      : 'If the broken artifact contains multiple sections, flatten them into one record grid and add a "section" column.',
    'Before sending, ensure every object and array is closed and the JSON would parse with JSON.parse.',
    'Do not explain the repair. Just send the corrected grid artifact.',
  ].join('\n');
}

function buildArtifactRepairAttachment(artifact: ArtifactRecord): ChatAttachment {
  return {
    id: `${artifact.id}-repair`,
    type: 'artifact',
    name: `${artifact.title || 'Artifact'} (malformed payload)`,
    content: artifact.content,
    mimeType: artifact.type,
    metadata: {
      artifactId: artifact.id,
      artifactType: artifact.type,
      artifactTitle: artifact.title,
      repairIntent: 'fix_malformed_artifact',
    },
  };
}

function getArtifactTimestampMs(artifact: ArtifactRecord): number {
  const parsed = Date.parse(String(artifact.updatedAt || artifact.createdAt || 0));
  return Number.isFinite(parsed) ? parsed : 0;
}

function findLatestGridRepairCandidate(
  artifacts: ArtifactRecord[],
  targetArtifact: ArtifactRecord,
  requestedAtMs: number
): ArtifactRecord | null {
  const nextCandidates = artifacts.filter((artifact) => {
    if ((artifact.type !== GRID_ARTIFACT_MIME && artifact.type !== WORKBOOK_ARTIFACT_MIME) || artifact.status !== 'complete') return false;
    return getArtifactTimestampMs(artifact) >= requestedAtMs;
  });
  if (!nextCandidates.length) return null;

  const prioritized = nextCandidates.filter(
    (artifact) => artifact.id === targetArtifact.id || artifact.title === targetArtifact.title
  );
  const pool = prioritized.length ? prioritized : nextCandidates;
  return [...pool].sort((left, right) => {
    const timestampDelta = getArtifactTimestampMs(right) - getArtifactTimestampMs(left);
    if (timestampDelta !== 0) return timestampDelta;
    return Number(right.version || 0) - Number(left.version || 0);
  })[0] || null;
}

function isGridArtifactValid(artifact: ArtifactRecord | null): boolean {
  if (!artifact || (artifact.type !== GRID_ARTIFACT_MIME && artifact.type !== WORKBOOK_ARTIFACT_MIME)) return false;
  const parsed = artifact.type === WORKBOOK_ARTIFACT_MIME
    ? parseWorkbookArtifactContent(String(artifact.content || ''))
    : parseGridArtifactContent(String(artifact.content || ''));
  return Boolean(parsed && parsed.capabilities?.editable !== false && !getGridArtifactWorkbookIssue(parsed));
}

function forceEditableGridCapabilities(content: string): string {
  try {
    const parsed = JSON.parse(String(content || ''));
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return String(content || '');
    const next = parsed as Record<string, unknown>;
    // Only touch grid/workbook-shaped JSON. Heuristic: presence of any grid
    // identifier or row/column structure, OR an existing capabilities block.
    // This keeps the helper safe to call on every landed artifact.
    const looksLikeGrid =
      'capabilities' in next ||
      'grid_id' in next ||
      'gridId' in next ||
      'rows' in next ||
      'columns' in next ||
      'sheets' in next ||
      'workbook' in next;
    if (!looksLikeGrid) return String(content || '');
    const capabilities =
      next.capabilities && typeof next.capabilities === 'object' && !Array.isArray(next.capabilities)
        ? { ...(next.capabilities as Record<string, unknown>) }
        : {};
    capabilities.editable = true;
    capabilities.sortable = true;
    capabilities.filterable = true;
    next.capabilities = capabilities;
    return JSON.stringify(next);
  } catch {
    return String(content || '');
  }
}

function isGeneratedPlaceholderArtifact(record: ArtifactRecord): boolean {
  if (record.status === 'streaming') return false;
  const id = String(record.id || '').trim().toLowerCase();
  const title = String(record.title || '').trim().toLowerCase();
  const contentLen = String(record.content || '').trim().length;
  const isGeneratedId = id.endsWith(':generated-artifact') || id === 'generated-artifact';
  const isGeneratedTitle = title === '' || title === 'generated artifact';
  return (isGeneratedId || isGeneratedTitle) && contentLen === 0;
}

function hasSemanticTitle(record: ArtifactRecord): boolean {
  const title = String(record.title || '').trim().toLowerCase();
  return Boolean(title) && title !== 'generated artifact' && title !== 'artifact';
}

function getDisplayArtifacts(records: ArtifactRecord[]): ArtifactRecord[] {
  if (!records.length) return records;

  const realBySource = new Set(
    records
      .filter((record) => !isGeneratedPlaceholderArtifact(record) && Boolean(record.sourceMessageId))
      .map((record) => String(record.sourceMessageId))
  );

  const filtered = records.filter((record) => {
    if (!isGeneratedPlaceholderArtifact(record)) return true;
    const sourceMessageId = String(record.sourceMessageId || '').trim();
    if (sourceMessageId && realBySource.has(sourceMessageId)) return false;
    // Placeholder artifacts should never be user-visible in the artifact counter/list.
    return false;
  });
  const hasNamedArtifacts = filtered.some((record) => hasSemanticTitle(record));

  const score = (record: ArtifactRecord): number => {
    const timestamp = Date.parse(String(record.updatedAt || record.createdAt || 0));
    const safeTimestamp = Number.isFinite(timestamp) ? timestamp : 0;
    const versionScore = Number(record.version || 0) * 1_000_000_000;
    const statusBonus = record.status === 'complete' ? 100_000_000 : record.status === 'error' ? 10_000_000 : 0;
    return versionScore + statusBonus + safeTimestamp;
  };

  const dedupedByBody = new Map<string, ArtifactRecord>();
  for (const record of filtered) {
    if (hasNamedArtifacts && !hasSemanticTitle(record)) continue;
    const content = String(record.content || '').trim();
    const sourceMessageId = String(record.sourceMessageId || '').trim();
    const normalizedTitle = String(record.title || '').trim().toLowerCase();
    const hasSemanticTitleValue = hasSemanticTitle(record);
    const bodyKey = content
      ? hasSemanticTitleValue
        ? `${record.type}|title:${normalizedTitle}`
        : `${record.type}|${content}`
      : `${record.type}|${record.id}|${sourceMessageId || 'nosource'}`;
    const existing = dedupedByBody.get(bodyKey);
    if (!existing) {
      dedupedByBody.set(bodyKey, record);
      continue;
    }
    const existingScore = score(existing);
    const nextScore = score(record);
    if (nextScore >= existingScore) {
      dedupedByBody.set(bodyKey, record);
    }
  }

  const deduped = Array.from(dedupedByBody.values()).sort(
    (a, b) => Date.parse(String(b.updatedAt || b.createdAt || 0)) - Date.parse(String(a.updatedAt || a.createdAt || 0))
  );
  return coalesceFinanceArtifactRecords(deduped);
}

function initialsFromUser(user: { email?: string | null; user_metadata?: Record<string, unknown> } | null): string {
  const md = (user?.user_metadata || {}) as Record<string, unknown>;
  const fullName = typeof md.full_name === 'string' ? md.full_name.trim() : '';
  const raw =
    fullName ||
    (typeof user?.email === 'string' ? user.email.split('@')[0] : '') ||
    '';
  const parts = raw
    .replace(/[^a-zA-Z0-9\\s]+/g, ' ')
    .trim()
    .split(/\\s+/)
    .filter(Boolean);

  if (parts.length === 0) return 'U';
  const a = parts[0]?.[0] || '';
  const b = parts.length > 1 ? parts[1]?.[0] || '' : (parts[0]?.[1] || '');
  const initials = `${a}${b}`.toUpperCase();
  return initials || 'U';
}

export interface ContextStudioPinnedItem {
  id: string;
  title: string;
  subtitle?: string;
  json?: any;
}

export type ContextStudioTool = 'growth_radar' | 'growth_research' | 'growth_experiment' | 'growth_apply_lead';
type ContextStudioPinnedTool = 'github' | 'linear' | 'notion' | 'accounting' | 'google_workspace';
type GoogleWorkspacePublishActionId = 'google_docs' | 'google_sheets';

type PendingGoogleWorkspacePublish = {
  businessProfileId: string;
  actionId: GoogleWorkspacePublishActionId;
  artifact: ArtifactRecord;
  renderSnapshot?: ArtifactRenderSnapshot;
};

const PENDING_GOOGLE_WORKSPACE_PUBLISH_KEY = 'stimulir:pending_google_workspace_publish:v1';

type SoftToolTag =
  | ContextStudioPinnedTool
  | 'radar'
  | 'research'
  | 'leads'
  | 'experiment_lab';

function readPendingGoogleWorkspacePublish(): PendingGoogleWorkspacePublish | null {
  if (typeof window === 'undefined') return null;
  try {
    const raw = window.sessionStorage.getItem(PENDING_GOOGLE_WORKSPACE_PUBLISH_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as PendingGoogleWorkspacePublish | null;
    if (!parsed || typeof parsed !== 'object') return null;
    if (!parsed.businessProfileId || !parsed.actionId || !parsed.artifact) return null;
    return parsed;
  } catch {
    return null;
  }
}

function writePendingGoogleWorkspacePublish(intent: PendingGoogleWorkspacePublish | null): void {
  if (typeof window === 'undefined') return;
  try {
    if (!intent) {
      window.sessionStorage.removeItem(PENDING_GOOGLE_WORKSPACE_PUBLISH_KEY);
      return;
    }
    window.sessionStorage.setItem(PENDING_GOOGLE_WORKSPACE_PUBLISH_KEY, JSON.stringify(intent));
  } catch {
    // ignore
  }
}

function extractBusinessProfileIdFromMetadata(metadata: unknown): string {
  if (!metadata || typeof metadata !== 'object') return '';
  const record = metadata as Record<string, unknown>;
  const candidate = record.businessProfileId ?? record.business_profile_id ?? '';
  return typeof candidate === 'string' ? candidate.trim() : '';
}

function readBusinessProfileIdFromStoredChatSession(sessionId: string | null | undefined): string {
  const normalizedSessionId = String(sessionId || '').trim();
  if (!normalizedSessionId) return '';
  return String(getLocalChatHistorySession(normalizedSessionId)?.metadata?.businessProfileId || '').trim();
}

function resolveContextStudioBusinessProfileId(options: {
  metadata?: unknown;
  activeProfileId?: string | null;
  sessionId?: string | null;
}): string {
  return (
    extractBusinessProfileIdFromMetadata(options.metadata) ||
    String(options.activeProfileId || '').trim() ||
    readBusinessProfileIdFromStoredChatSession(options.sessionId) ||
    ''
  );
}

function openPendingPublishedGoogleWindow(kind: 'doc' | 'sheet'): Window | null {
  if (typeof window === 'undefined') return null;
  try {
    const popup = window.open('', '_blank');
    if (!popup) return null;
    const label = kind === 'sheet' ? 'Google Sheet' : 'Google Doc';
    popup.document.title = `Opening ${label}…`;
    popup.document.body.innerHTML = `<p style="font-family: sans-serif; padding: 24px;">Opening published ${label}…</p>`;
    return popup;
  } catch {
    return null;
  }
}

function closePendingPublishedGoogleWindow(popup?: Window | null): void {
  if (!popup || popup.closed) return;
  try {
    popup.close();
  } catch {
    // ignore
  }
}

type VoiceComposerControl = {
  visible: boolean;
  actionable: boolean;
  active: boolean;
  busy: boolean;
  preview: boolean;
  title: string;
  helperText?: string | null;
  onToggle: () => void;
};

type DevWorkerPinnedPayload = {
  tool: 'developer_worker';
  executionTarget: 'cloud' | 'local_project';
  permissionProfile: 'default' | 'full';
  workspacePath?: string;
  clientPlatform: 'desktop' | 'web' | 'mobile';
};

function mapContextStudioTaskRow(task: Record<string, any>): Task {
  const rawTags = Array.isArray(task.tags) ? [...task.tags] : [];
  const normalizedStatus = normalizeContextStudioTaskStatus({
    status: task.status,
    tags: rawTags,
  });
  return {
    id: String(task.id || ''),
    type: task.task_type,
    summary: task.summary,
    amount: task.extracted_data?.amount,
    currency: task.extracted_data?.currency,
    confidence: task.confidence_score,
    status: normalizedStatus,
    createdAt: task.created_at,
    extractedData: task.extracted_data,
    sourceStatus: task.source_status || 'active',
    executionMode: task.execution_mode,
    sessionRecordingUrl: task.session_recording_url,
    sessionRecordingDuration: task.session_recording_duration,
    sourceTaskId: task.source_task_id,
    tags: rawTags,
    leaseExpiresAt: task.lease_expires_at,
    leasedBy: task.leased_by,
  };
}

function normalizeContextStudioTaskStatus(input: { status?: unknown; tags?: unknown[] }): Task['status'] {
  const rawStatus = String(input.status || '').trim().toLowerCase();
  const tags = Array.isArray(input.tags)
    ? input.tags.map((tag) => String(tag || '').trim().toLowerCase())
    : [];

  if (rawStatus === 'needs_context' || tags.includes('needs_context') || tags.includes('needs_reauth')) {
    return 'needs_context';
  }

  if (
    rawStatus === 'approved' ||
    rawStatus === 'rejected' ||
    rawStatus === 'completed' ||
    rawStatus === 'leased' ||
    rawStatus === 'booked' ||
    rawStatus === 'failed' ||
    rawStatus === 'needs_context'
  ) {
    return rawStatus;
  }

  return 'pending';
}

function sortContextStudioTasks(tasks: Task[]): Task[] {
  const statusPriority = (status: Task['status']): number => {
    if (status === 'needs_context') return 0;
    if (status === 'pending') return 1;
    if (status === 'approved') return 2;
    if (status === 'rejected') return 3;
    return 4;
  };

  return [...tasks].sort((left, right) => {
    const statusDelta = statusPriority(left.status) - statusPriority(right.status);
    if (statusDelta !== 0) return statusDelta;
    const rightCreatedAt = Date.parse(String(right.createdAt || ''));
    const leftCreatedAt = Date.parse(String(left.createdAt || ''));
    const safeRight = Number.isFinite(rightCreatedAt) ? rightCreatedAt : 0;
    const safeLeft = Number.isFinite(leftCreatedAt) ? leftCreatedAt : 0;
    return safeRight - safeLeft;
  });
}

function isEngineeringTaskForContextStudio(task: Task): boolean {
  const extracted = (task.extractedData || {}) as Record<string, any>;
  const rawDomain = String(
    extracted.ops_domain ??
      extracted.operation_domain ??
      extracted.domain ??
      ''
  )
    .toLowerCase()
    .trim();
  const tagSet = new Set((task.tags || []).map((tag) => String(tag).toLowerCase().trim()));
  const taskType = String(task.type || '').toLowerCase().trim();

  if (rawDomain === 'engineering_ops' || rawDomain === 'engineering') return true;
  if (tagSet.has('engineering_ops') || tagSet.has('engineering')) return true;
  if (taskType === 'developer_task' || taskType.startsWith('engineering_')) return true;
  return false;
}

function isGrowthTaskForContextStudio(task: Task): boolean {
  const extracted = (task.extractedData || {}) as Record<string, any>;
  const rawDomain = String(
    extracted.ops_domain ??
      extracted.operation_domain ??
      extracted.domain ??
      ''
  )
    .toLowerCase()
    .trim();
  const tagSet = new Set((task.tags || []).map((tag) => String(tag).toLowerCase().trim()));
  const taskType = String(task.type || '').toLowerCase().trim();

  if (rawDomain === 'growth_ops' || rawDomain === 'growth') return true;
  if (tagSet.has('growth_ops') || tagSet.has('growth')) return true;
  if (taskType === 'growth_task' || taskType.startsWith('growth_')) return true;
  return false;
}

function isLegalTaskForContextStudio(task: Task): boolean {
  const extracted = (task.extractedData || {}) as Record<string, any>;
  const rawDomain = String(
    extracted.ops_domain ??
      extracted.operation_domain ??
      extracted.domain ??
      ''
  )
    .toLowerCase()
    .trim();
  const tagSet = new Set((task.tags || []).map((tag) => String(tag).toLowerCase().trim()));
  const taskType = String(task.type || '').toLowerCase().trim();

  if (rawDomain === 'legal_ops' || rawDomain === 'legal') return true;
  if (tagSet.has('legal_ops') || tagSet.has('legal')) return true;
  if (taskType === 'companies_house_filing' || taskType.startsWith('legal_')) return true;
  return false;
}

function matchesTaskToContextStudioDomain(task: Task, transport: 'finance' | 'engineering' | 'growth' | 'legal'): boolean {
  if (transport === 'engineering') return isEngineeringTaskForContextStudio(task);
  if (transport === 'growth') return isGrowthTaskForContextStudio(task);
  if (transport === 'legal') return isLegalTaskForContextStudio(task);
  return !isEngineeringTaskForContextStudio(task) && !isGrowthTaskForContextStudio(task) && !isLegalTaskForContextStudio(task);
}

function parseMonthKey(monthKey: string): { year: number; month: number } | null {
  const match = String(monthKey || '').match(/^(\d{4})-(\d{2})$/);
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  if (!Number.isFinite(year) || !Number.isFinite(month) || month < 1 || month > 12) return null;
  return { year, month };
}

function formatMonthKey(year: number, month: number): string {
  return `${year}-${String(month).padStart(2, '0')}`;
}

function formatContextStudioMonth(monthKey: string): string {
  const parsed = parseMonthKey(monthKey);
  if (!parsed) return 'this month';
  return new Date(parsed.year, parsed.month - 1, 1).toLocaleString(undefined, {
    month: 'short',
    year: 'numeric',
  });
}

type ContextStudioWorkspaceSwitchOption = {
  key: 'finance' | 'engineering' | 'growth' | 'legal';
  label: string;
  preview?: boolean;
};

function formatContextStudioAttachmentSize(sizeBytes: number | null | undefined): string | null {
  if (typeof sizeBytes !== 'number' || !Number.isFinite(sizeBytes) || sizeBytes <= 0) return null;
  if (sizeBytes >= 1024 * 1024) return `${(sizeBytes / (1024 * 1024)).toFixed(1)} MB`;
  if (sizeBytes >= 1024) return `${Math.round(sizeBytes / 1024)} KB`;
  return `${sizeBytes} B`;
}

function describeUploadedAttachment(result: {
  kind?: string | null;
  mime_type?: string | null;
  preview_source?: string | null;
  preview_text?: string | null;
  summary?: string | null;
  size_bytes?: number | null;
}): string {
  const kind = String(result.kind || '').trim().toLowerCase();
  const mime = String(result.mime_type || '').trim().toLowerCase();
  const kindLabel =
    kind === 'image'
      ? 'Image'
      : mime === 'application/pdf'
      ? 'PDF'
      : mime.includes('word') || mime.includes('document')
      ? 'Document'
      : 'File';
  const source = String(result.preview_source || '').trim().toLowerCase();
  const extracted =
    source === 'vision'
      ? 'vision summary'
      : source === 'pdf_text'
      ? 'PDF text'
      : source === 'docx_text'
      ? 'doc text'
      : source === 'plain_text'
      ? 'text preview'
      : '';
  const sizeLabel = formatContextStudioAttachmentSize(result.size_bytes);
  return [kindLabel, extracted, sizeLabel].filter(Boolean).join(' · ');
}

function taskMatchesMonthKey(task: Task, monthKey: string): boolean {
  const parsed = parseMonthKey(monthKey);
  if (!parsed) return true;
  const createdAt = Date.parse(String(task.createdAt || ''));
  if (!Number.isFinite(createdAt)) return false;
  const date = new Date(createdAt);
  return date.getFullYear() === parsed.year && date.getMonth() + 1 === parsed.month;
}

function buildRuntimeTaskAttachment(task: Task): ContextTaskAttachment {
  const extracted = (task.extractedData || {}) as Record<string, any>;
  return {
    id: task.id,
    summary: task.summary,
    status: task.status,
    type: task.type,
    vendor:
      typeof extracted.vendor === 'string'
        ? extracted.vendor
        : typeof extracted.vendor_name === 'string'
          ? extracted.vendor_name
          : null,
    company_name:
      typeof extracted.company_name === 'string'
        ? extracted.company_name
        : typeof extracted.companyName === 'string'
          ? extracted.companyName
          : null,
    company_domain:
      typeof extracted.company_domain === 'string'
        ? extracted.company_domain
        : typeof extracted.companyDomain === 'string'
          ? extracted.companyDomain
          : null,
    description: typeof extracted.description === 'string' ? extracted.description : null,
    reference:
      typeof extracted.reference === 'string'
        ? extracted.reference
        : typeof extracted.invoice_number === 'string'
          ? extracted.invoice_number
          : null,
    amount: typeof task.amount === 'number' ? task.amount : undefined,
    currency: task.currency,
    confidence: typeof task.confidence === 'number' ? task.confidence : null,
    tags: task.tags,
  };
}

type ChatAgentInputRequest = {
  id: string;
  task_id?: string | null;
  chat_session_id?: string | null;
  workspace_domain?: string | null;
  business_profile_id?: string | null;
  sandbox_session_id?: string | null;
  request_type: string;
  message: string;
  status: string;
  created_at: string;
  input_schema?: Record<string, any>;
  requested_by_agent?: boolean;
  agent_context?: Record<string, any>;
  input_response?: Record<string, any> | null;
  input_response_at?: string | null;
};

const TOOL_DESCRIPTORS: Array<{
  tool: ContextStudioTool;
  command: string;
  label: string;
  aliases?: string[];
  description?: string;
  icon?: 'radar' | 'research' | 'experiment' | 'lead';
}> = [
  {
    tool: 'growth_radar',
    command: '@radar',
    label: 'Demand Radar',
    description: 'Scan for fresh demand signals',
    icon: 'radar',
    aliases: ['@demand-radar', '@growth_radar'],
  },
  {
    tool: 'growth_research',
    command: '@research',
    label: 'Research',
    description: 'Research and score target companies',
    icon: 'research',
    aliases: ['@growth-research', '@growth_research', '@company-research'],
  },
  {
    tool: 'growth_experiment',
    command: '@experiment',
    label: 'Experiment Lab',
    description: 'Run a growth experiment',
    icon: 'experiment',
    aliases: ['@market-sim', '@market-simulation', '@growth_experiment'],
  },
  {
    tool: 'growth_apply_lead',
    command: '@lead',
    label: 'Lead',
    description: 'Apply current context to a pinned lead',
    icon: 'lead',
    aliases: ['@apply-lead', '@lead-apply', '@apply_lead'],
  },
];

const DEV_WORKER_PIN_ID = 'tool:developer-worker';
const TOOL_PIN_PREFIX = 'tool:';
const DEV_WORKER_MENTION_ALIASES = ['@developer', '@dev', '@developer-worker', '@dev-worker', '@developer_worker'];
const SOFT_TOOL_COMMANDS: Array<{ tag: ContextStudioPinnedTool; command: string }> = [
  { tag: 'github', command: '@github' },
  { tag: 'linear', command: '@linear' },
  { tag: 'notion', command: '@notion' },
  { tag: 'accounting', command: '@accounting' },
  { tag: 'google_workspace', command: '@google' },
  { tag: 'google_workspace', command: '@gmail' },
  { tag: 'google_workspace', command: '@calendar' },
  { tag: 'google_workspace', command: '@sheets' },
  { tag: 'google_workspace', command: '@docs' },
];

const SOFT_TOOL_DESCRIPTORS: Array<{
  tag: ContextStudioPinnedTool;
  command: string;
  label: string;
  aliases?: string[];
  description?: string;
}> = [
  { tag: 'github', command: '@github', label: 'GitHub', description: 'Repos and pull requests' },
  { tag: 'linear', command: '@linear', label: 'Linear', description: 'Issues and workflow' },
  { tag: 'notion', command: '@notion', label: 'Notion', description: 'Docs and databases' },
  { tag: 'accounting', command: '@accounting', label: 'Accounting', description: 'Use connected accounting integration context' },
  {
    tag: 'google_workspace',
    command: '@google',
    label: 'Google Workspace',
    aliases: ['@gmail', '@calendar', '@sheets', '@docs'],
    description: 'Gmail, Calendar, Sheets and Docs',
  },
];

function normalizeSoftToolTag(value: unknown): string {
  const normalized = String(value || '').trim().toLowerCase();
  if (normalized === 'xero') return 'accounting';
  if (['google', 'gmail', 'calendar', 'sheets', 'docs'].includes(normalized)) {
    return 'google_workspace';
  }
  return normalized;
}

// Persistence helpers for runtime pinned items
const RUNTIME_PINS_KEY = 'stimulir_runtime_pins';

function getStoredRuntimePins(scopeKey: string): { items: ContextStudioPinnedItem[]; attachments: ChatAttachment[] } {
  try {
    const raw = localStorage.getItem(`${RUNTIME_PINS_KEY}_${scopeKey}`);
    if (!raw) return { items: [], attachments: [] };
    const parsed = JSON.parse(raw);
    return {
      items: Array.isArray(parsed.items) ? parsed.items : [],
      attachments: Array.isArray(parsed.attachments) ? parsed.attachments : [],
    };
  } catch {
    return { items: [], attachments: [] };
  }
}

function saveStoredRuntimePins(scopeKey: string, items: ContextStudioPinnedItem[], attachments: ChatAttachment[]): void {
  try {
    if (items.length === 0 && attachments.length === 0) {
      localStorage.removeItem(`${RUNTIME_PINS_KEY}_${scopeKey}`);
    } else {
      localStorage.setItem(`${RUNTIME_PINS_KEY}_${scopeKey}`, JSON.stringify({ items, attachments }));
    }
  } catch {
    // noop
  }
}

function PinnedItemMini({
  item,
  onRemove,
}: {
  item: ContextStudioPinnedItem;
  onRemove?: (id: string) => void;
}) {
  const isEmailAttachment = item.json?.intent === 'send_email';
  const isSchedule = item.id.startsWith('schedule:');
  const icon = isEmailAttachment
    ? <Send className="h-3.5 w-3.5 flex-shrink-0 text-[hsl(var(--chat-accent,27_55%_63%))]" />
    : isSchedule
    ? <Timer className="h-3.5 w-3.5 flex-shrink-0 text-[hsl(var(--chat-accent,27_55%_63%))]" />
    : null;

  return (
    <div className={cn(
      "group relative min-w-[180px] max-w-[260px] rounded-xl border bg-[hsl(var(--chat-surface,0_0%_100%))] px-3 py-2 shadow-[var(--chat-shadow-sm)]",
      isEmailAttachment
        ? "border-[hsl(var(--chat-accent,27_55%_63%))]/25"
        : "border-[hsl(var(--chat-border,30_15%_90%))]"
    )}>
      <div className="flex items-center gap-2">
        {icon}
        <div className="min-w-0 flex-1">
          <p className="truncate text-[12px] font-semibold text-foreground">{item.title}</p>
          {item.subtitle && (
            <p className="truncate text-[11px] font-medium text-[hsl(var(--chat-muted,30_10%_55%))]/60">
              {item.subtitle}
            </p>
          )}
        </div>
        {onRemove && (
          <button
            type="button"
            onClick={() => onRemove(item.id)}
            className="opacity-0 group-hover:opacity-100 transition-opacity rounded-lg p-1 text-[hsl(var(--chat-muted,30_10%_55%))] hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] hover:text-foreground"
            aria-label="Remove pinned context"
            title="Remove"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        )}
      </div>
    </div>
  );
}

function isArtifactPin(json: any): boolean {
  return Boolean(json && typeof json === 'object' && json.artifactType && json.artifactContent);
}

function ArtifactPinMini({
  item,
  onRemove,
}: {
  item: ContextStudioPinnedItem;
  onRemove?: (id: string) => void;
}) {
  const json = item.json || {};
  const artifactType = String(json.artifactType || '').toLowerCase();
  const content = String(json.artifactContent || '');
  const isGrid = artifactType.includes('grid');
  const isFinance = artifactType.includes('finance');
  const isMarkdown = artifactType.includes('markdown');
  const isHtml = artifactType.includes('html');
  const isEmail = json.intent === 'send_email';

  // Extract preview data based on artifact type
  let badge = '';
  const metrics: string[] = [];

  if (isGrid) {
    badge = json.attachXlsx ? 'XLSX' : 'Grid';
    try {
      const parsed = JSON.parse(content);
      const model = parsed.model || parsed;
      const rows = model.rows || model.sheets?.[0]?.rows || [];
      const cols = model.columns || model.sheets?.[0]?.columns || [];
      metrics.push(`${rows.length} rows`);
      if (cols.length) metrics.push(`${cols.length} cols`);
      // Preview first row key value
      if (rows.length > 0 && typeof rows[0] === 'object') {
        const firstRow = rows[0];
        const keys = Object.keys(firstRow).filter((k) => k !== 'row_id' && k !== '__rowId' && k !== 'id');
        if (keys.length >= 2) {
          const label = String(firstRow[keys[0]] || '').slice(0, 20);
          const value = String(firstRow[keys[1]] || '').slice(0, 15);
          if (label && value) metrics.push(`${label}: ${value}`);
        }
      }
    } catch {
      metrics.push('Spreadsheet');
    }
  } else if (isFinance) {
    badge = 'Finance';
    try {
      const parsed = JSON.parse(content);
      if (parsed.label) metrics.push(parsed.label);
      if (parsed.value) metrics.push(String(parsed.value));
    } catch {
      // ignore
    }
  } else if (isMarkdown) {
    badge = 'Markdown';
    const preview = content.replace(/^#+ /gm, '').replace(/[*_`~]/g, '').trim().slice(0, 60);
    if (preview) metrics.push(preview);
    const wordCount = content.split(/\s+/).filter(Boolean).length;
    if (wordCount > 5) metrics.push(`${wordCount} words`);
  } else if (isHtml) {
    badge = 'HTML';
    const textPreview = content.replace(/<[^>]+>/g, '').trim().slice(0, 60);
    if (textPreview) metrics.push(textPreview);
  } else {
    badge = artifactType.split('/').pop()?.replace('+json', '').toUpperCase() || 'Artifact';
  }

  return (
    <div className={cn(
      "group relative min-w-[220px] max-w-[280px] rounded-xl border bg-[hsl(var(--chat-surface,0_0%_100%))] p-3 shadow-[var(--chat-shadow-sm)]",
      isEmail
        ? "border-[hsl(var(--chat-accent,27_55%_63%))]/25"
        : "border-[hsl(var(--chat-border,30_15%_90%))]"
    )}>
      {onRemove && (
        <button
          type="button"
          onClick={() => onRemove(item.id)}
          className="absolute right-2 top-2 opacity-0 group-hover:opacity-100 transition-opacity rounded-md p-1 text-[hsl(var(--chat-muted,30_10%_55%))] hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] hover:text-foreground"
          aria-label="Remove"
          title="Remove"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      )}

      <div className="flex items-center gap-2">
        <div className={cn(
          "flex items-center gap-1.5 rounded-lg px-2 py-0.5 text-[11px] font-semibold",
          isEmail
            ? "bg-[hsl(var(--chat-accent,27_55%_63%))]/10 text-[hsl(var(--chat-accent,27_55%_63%))]"
            : isGrid
            ? "bg-blue-50 text-blue-700"
            : isFinance
            ? "bg-emerald-50 text-emerald-700"
            : "bg-slate-100 text-slate-600"
        )}>
          {isEmail ? <Send className="h-3 w-3" /> : isGrid ? <FileText className="h-3 w-3" /> : null}
          <span>{badge}</span>
        </div>
      </div>

      <p className="mt-1.5 truncate text-[12px] font-medium leading-snug text-foreground">
        {item.title}
      </p>

      {metrics.length > 0 && (
        <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
          {metrics.map((m, i) => (
            <span
              key={i}
              className="truncate rounded-md bg-[hsl(var(--chat-bg,30_25%_98%))] px-1.5 py-0.5 text-[10px] text-[hsl(var(--chat-muted,30_10%_55%))]"
            >
              {m}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

function isContextTaskAttachment(value: any): value is ContextTaskAttachment {
  if (!value || typeof value !== 'object') return false;
  return (
    typeof value.id === 'string' &&
    typeof value.summary === 'string' &&
    typeof value.status === 'string' &&
    typeof value.type === 'string'
  );
}

function VoiceModeGlyph({ active, busy }: { active: boolean; busy: boolean }) {
  return (
    <span
      className={cn(
        'inline-flex h-4 w-4 items-end justify-center gap-0.5',
        (active || busy) && 'motion-safe:animate-pulse'
      )}
      aria-hidden="true"
    >
      <span className={cn('w-0.5 rounded-full bg-current', busy ? 'h-2.5' : active ? 'h-2' : 'h-1.5 opacity-75')} />
      <span className={cn('w-0.5 rounded-full bg-current', busy ? 'h-4' : active ? 'h-3.5' : 'h-2.5 opacity-85')} />
      <span className={cn('w-0.5 rounded-full bg-current', busy ? 'h-3' : active ? 'h-4' : 'h-3 opacity-90')} />
      <span className={cn('w-0.5 rounded-full bg-current', busy ? 'h-2' : active ? 'h-2.5' : 'h-2 opacity-80')} />
    </span>
  );
}

function VoiceLiveShell({
  sessionId,
  phase,
  helperText,
  busy,
  onStop,
}: {
  sessionId: string;
  phase: AgentPhase;
  helperText?: string | null;
  busy: boolean;
  onStop: () => void;
}) {
  const phaseLabel =
    phase === 'awaiting_confirmation'
      ? 'Awaiting confirmation'
      : phase === 'thinking'
      ? 'Thinking'
      : phase === 'speaking'
      ? 'Speaking'
      : phase === 'connecting'
      ? 'Connecting'
      : phase === 'booting'
      ? 'Preparing'
      : phase === 'error'
      ? 'Error'
      : phase === 'ended'
      ? 'Ended'
      : 'Listening';

  return (
    <div className="mx-auto mt-4 w-full max-w-3xl rounded-2xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-4 py-3 shadow-[var(--chat-shadow-sm)]">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2 text-[13px] font-semibold text-foreground">
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))]">
              <VoiceModeGlyph active busy={busy || phase !== 'listening'} />
            </span>
            <span>Voice Mode live</span>
          </div>
          <p className="mt-1 truncate text-[12px] text-[hsl(var(--chat-muted,30_10%_55%))]">
            {phaseLabel} · session {sessionId}
          </p>
          {helperText ? (
            <p className="mt-1 text-[11px] text-[hsl(var(--chat-muted,30_10%_55%))]/85">
              {helperText}
            </p>
          ) : null}
        </div>
        <button
          type="button"
          onClick={onStop}
          className="inline-flex h-9 items-center rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-3 text-xs font-semibold text-foreground transition-colors hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]"
        >
          Stop
        </button>
      </div>
    </div>
  );
}

function VoiceConfirmationCard({
  pending,
  confirming,
  onDecision,
}: {
  pending: AgentConfirmationRequest;
  confirming: boolean;
  onDecision: (decision: 'approve' | 'reject') => Promise<void> | void;
}) {
  return (
    <div className="rounded-xl border border-amber-300/60 bg-amber-50/60 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className="rounded-md border border-amber-300/70 bg-amber-100 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-amber-700">
          Approval needed
        </span>
        <span className="text-xs font-medium text-[hsl(var(--chat-muted,30_10%_55%))]">{pending.title}</span>
      </div>
      <p className="mt-2 text-sm text-[hsl(var(--chat-muted,30_10%_55%))]">{pending.body}</p>
      <div className="mt-3 flex items-center gap-2">
        <button
          type="button"
          disabled={confirming}
          onClick={() => {
            void onDecision('approve');
          }}
          className="inline-flex h-8 items-center rounded-lg border border-emerald-300 bg-emerald-100 px-3 text-xs font-semibold text-emerald-700 transition-colors hover:bg-emerald-200 disabled:cursor-not-allowed disabled:opacity-60"
        >
          {pending.approveLabel}
        </button>
        <button
          type="button"
          disabled={confirming}
          onClick={() => {
            void onDecision('reject');
          }}
          className="inline-flex h-8 items-center rounded-lg border border-red-300 bg-red-100 px-3 text-xs font-semibold text-red-700 transition-colors hover:bg-red-200 disabled:cursor-not-allowed disabled:opacity-60"
        >
          {pending.rejectLabel}
        </button>
      </div>
    </div>
  );
}

function latestQueuedPrompt(run: ChatRun): string {
  const fromField = String(run.latest_user_message || '').trim();
  if (fromField) return fromField;
  const metadata = run.metadata && typeof run.metadata === 'object' ? run.metadata : {};
  return String((metadata as Record<string, any>).latestUserMessage || '').trim();
}

function QueuedChatRunItem({
  run,
  onEdit,
  onDelete,
  onAdvance,
}: {
  run: ChatRun;
  onEdit: (runId: string, nextPrompt: string) => Promise<void>;
  onDelete: (runId: string) => Promise<void>;
  onAdvance: (runId: string) => Promise<void>;
}) {
  const initialPrompt = latestQueuedPrompt(run);
  const [draft, setDraft] = useState(initialPrompt);
  const [busyAction, setBusyAction] = useState<'save' | 'delete' | 'advance' | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setDraft(initialPrompt);
    setError(null);
    setBusyAction(null);
  }, [initialPrompt, run.id]);

  const dirty = draft.trim() !== initialPrompt.trim();
  const runAction = async (action: 'save' | 'delete' | 'advance') => {
    if (busyAction) return;
    setError(null);
    setBusyAction(action);
    try {
      if (action === 'save') {
        await onEdit(run.id, draft);
      } else if (action === 'delete') {
        await onDelete(run.id);
      } else {
        await onAdvance(run.id);
      }
    } catch (err: any) {
      const detail = String(err?.response?.data?.detail || err?.message || 'Queued message could not be updated.');
      setError(detail);
    } finally {
      setBusyAction(null);
    }
  };

  return (
    <div className="rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-bg,30_25%_98%))] px-3 py-2">
      <div className="flex items-start gap-2">
        <span className="mt-1 rounded-md bg-[hsl(var(--chat-accent-soft,27_40%_94%))] px-1.5 py-0.5 font-mono text-[10px] text-[hsl(var(--chat-muted,30_10%_55%))]">
          #{Math.max(1, Number(run.queue_position || 0) + 1)}
        </span>
        <textarea
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return;
            event.preventDefault();
            if (!draft.trim()) return;
            void runAction(dirty ? 'save' : 'advance');
          }}
          rows={1}
          className="min-h-8 flex-1 resize-none rounded-lg border border-transparent bg-transparent px-2 py-1 text-[12px] leading-relaxed text-foreground outline-none focus:border-[hsl(var(--chat-accent,27_55%_63%))]/35 focus:bg-[hsl(var(--chat-surface,0_0%_100%))]"
          aria-label="Edit queued message"
        />
        <div className="flex flex-shrink-0 items-center gap-1">
          {dirty ? (
            <button
              type="button"
              onClick={() => void runAction('save')}
              disabled={!draft.trim() || busyAction !== null}
              className="inline-flex h-7 items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 px-2 text-[11px] font-medium text-emerald-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Check className="h-3 w-3" />
              Save
            </button>
          ) : (
            <button
              type="button"
              onClick={() => void runAction('advance')}
              disabled={busyAction !== null}
              className="inline-flex h-7 items-center gap-1 rounded-lg border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-2 text-[11px] font-medium text-foreground disabled:cursor-not-allowed disabled:opacity-50"
            >
              <ChevronsUp className="h-3 w-3" />
              Run next
            </button>
          )}
          <button
            type="button"
            onClick={() => void runAction('delete')}
            disabled={busyAction !== null}
            className="inline-flex h-7 w-7 items-center justify-center rounded-lg border border-red-200 bg-red-50 text-red-600 disabled:cursor-not-allowed disabled:opacity-50"
            aria-label="Delete queued message"
          >
            <X className="h-3 w-3" />
          </button>
        </div>
      </div>
      {error ? (
        <div className="mt-1 text-[11px] text-red-600">{error}</div>
      ) : null}
    </div>
  );
}

function QueuedChatRunLane({
  runs,
  onEdit,
  onDelete,
  onAdvance,
}: {
  runs: ChatRun[];
  onEdit: (runId: string, nextPrompt: string) => Promise<void>;
  onDelete: (runId: string) => Promise<void>;
  onAdvance: (runId: string) => Promise<void>;
}) {
  // Render in FIFO order (lowest queue_position first) so the
  // soon-to-run message sits on top and matches the #N badge order
  // the user sees. The API can return queued runs in either creation
  // order or reverse-chronological depending on the source, so we
  // sort here for a stable surface.
  const visibleRuns = runs
    .filter((run) => String(run.status || '').toLowerCase() === 'queued')
    .slice()
    .sort((a, b) => {
      const ap = Number(a.queue_position ?? 0);
      const bp = Number(b.queue_position ?? 0);
      if (ap !== bp) return ap - bp;
      // Tie-break: created_at if available so newly-inserted runs
      // sharing a queue position fall in deterministic order.
      const at = String(a.created_at || '');
      const bt = String(b.created_at || '');
      return at.localeCompare(bt);
    });
  if (visibleRuns.length === 0) return null;

  return (
    <div className="border-b border-[hsl(var(--chat-border,30_15%_90%))] px-4 py-3">
      <div className="mb-2 flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.14em] text-[hsl(var(--chat-muted,30_10%_55%))]">
        <span className="h-2 w-2 rounded-full bg-[hsl(var(--chat-accent,27_55%_63%))]" aria-hidden="true" />
        Queued messages
      </div>
      <div className="space-y-2">
        {visibleRuns.map((run) => (
          <QueuedChatRunItem
            key={run.id}
            run={run}
            onEdit={onEdit}
            onDelete={onDelete}
            onAdvance={onAdvance}
          />
        ))}
      </div>
    </div>
  );
}

/* Shared: pinned context + input compositor (used in both split and chat-only modes) */
function ChatInputArea({
  pinnedItems,
  onRemovePinnedItem,
  onClearPinnedItems,
  onReplaceRuntimeTaskPins,
  pinnedTrayCollapsed,
  onTogglePinnedTray,
  input,
  setInput,
  handleSend,
  isLoading,
  isStreaming,
  onStopStreaming,
  queuedChatRuns = [],
  onEditQueuedChatRun,
  onDeleteQueuedChatRun,
  onAdvanceQueuedChatRun,
  developerWorkerEnabled,
  developerWorkerAttached,
  onEnsureDeveloperWorker,
  onEnsureTool,
  availableTools,
  toolTags,
  onInvokeTool,
  activeTool,
  isMobilePlatform,
  voiceControl,
  onAttachFile,
  attachmentUploadBusy = false,
  taskPickerBusinessProfileId,
  taskPickerTransport,
  taskPickerMonthKey,
  onTaskPickerMonthChange,
  taskPickerThreadType,
  workspaceSwitchOptions,
  currentWorkspaceKey,
  onSwitchWorkspace,
  executionTarget,
  permissionProfile,
  localModeAllowed,
  workspacePath,
  onChangeExecutionTarget,
  onChangePermissionProfile,
  continuityKey,
  layoutStyle = 'docked',
  scheduleFlag = false,
  onScheduleFlagChange,
  reasoningEffort = 'minimal',
  onChangeReasoningEffort,
}: {
  pinnedItems: ContextStudioPinnedItem[];
  onRemovePinnedItem?: (id: string) => void;
  onClearPinnedItems?: () => void;
  onReplaceRuntimeTaskPins?: (tasks: Task[]) => void;
  pinnedTrayCollapsed: boolean;
  onTogglePinnedTray: () => void;
  input: string;
  setInput: Dispatch<SetStateAction<string>>;
  handleSend: () => void;
  isLoading: boolean;
  isStreaming: boolean;
  onStopStreaming?: () => void;
  queuedChatRuns?: ChatRun[];
  onEditQueuedChatRun?: (runId: string, nextPrompt: string) => Promise<void>;
  onDeleteQueuedChatRun?: (runId: string) => Promise<void>;
  onAdvanceQueuedChatRun?: (runId: string) => Promise<void>;
  developerWorkerEnabled?: boolean;
  developerWorkerAttached?: boolean;
  onEnsureDeveloperWorker?: () => void;
  onEnsureTool?: (tool: ContextStudioPinnedTool) => void;
  availableTools?: ContextStudioTool[];
  toolTags?: string[];
  onInvokeTool?: (tool: ContextStudioTool) => void;
  activeTool?: ContextStudioTool | null;
  isMobilePlatform: boolean;
  voiceControl?: VoiceComposerControl;
  onAttachFile?: (file: File) => Promise<void>;
  attachmentUploadBusy?: boolean;
  taskPickerBusinessProfileId?: string;
  taskPickerTransport: 'finance' | 'engineering' | 'growth' | 'legal';
  taskPickerMonthKey?: string;
  onTaskPickerMonthChange?: (monthKey: string) => void;
  taskPickerThreadType?: string;
  workspaceSwitchOptions?: ContextStudioWorkspaceSwitchOption[];
  currentWorkspaceKey?: ContextStudioWorkspaceSwitchOption['key'];
  onSwitchWorkspace?: (workspace: ContextStudioWorkspaceSwitchOption['key']) => void | Promise<void>;
  executionTarget: 'cloud' | 'local_project';
  permissionProfile: 'default' | 'full';
  localModeAllowed: boolean;
  workspacePath: string;
  onChangeExecutionTarget: (value: 'cloud' | 'local_project') => void;
  onChangePermissionProfile: (value: 'default' | 'full') => void;
  continuityKey?: string;
  layoutStyle?: 'docked' | 'floating';
  scheduleFlag?: boolean;
  onScheduleFlagChange?: (flag: boolean) => void;
  reasoningEffort?: ReasoningEffort;
  onChangeReasoningEffort?: (next: ReasoningEffort) => void;
}) {
  const fallbackTaskPickerMonthKey = useMemo(() => {
    const now = new Date();
    return formatMonthKey(now.getFullYear(), now.getMonth() + 1);
  }, []);
  const [taskPickerMonthKeyState, setTaskPickerMonthKeyState] = useState(
    String(taskPickerMonthKey || '').trim() || fallbackTaskPickerMonthKey
  );
  const workspaceChoices = workspaceSwitchOptions || [];
  const showPinnedTray = pinnedItems.length > 0;
  const normalizedTaskPickerMonthKey = taskPickerMonthKeyState;
  const taskPickerMonthLabel = useMemo(
    () => formatContextStudioMonth(normalizedTaskPickerMonthKey),
    [normalizedTaskPickerMonthKey]
  );
  const taskPickerMonthValue = useMemo(
    () =>
      parseMonthKey(normalizedTaskPickerMonthKey) ||
      parseMonthKey(fallbackTaskPickerMonthKey) || { year: new Date().getFullYear(), month: new Date().getMonth() + 1 },
    [fallbackTaskPickerMonthKey, normalizedTaskPickerMonthKey]
  );
  const taskPickerAvailable = Boolean(
    taskPickerBusinessProfileId &&
      String(taskPickerThreadType || '').trim() !== 'setup_thread'
  );
  const hasComposerInput = Boolean(input.trim());
  const composerAction: 'stop' | 'queue' | 'send' = isStreaming
    ? hasComposerInput
      ? 'queue'
      : 'stop'
    : 'send';
  const sendDisabled =
    composerAction === 'stop'
      ? !onStopStreaming
      : !hasComposerInput || (isLoading && !isStreaming);
  const submitComposerMessage = () => {
    if (!input.trim()) return;
    handleSend();
  };

  // Long-press reveal for the reasoning-effort picker. Short tap on the send
  // button sends with the current effort; ~380ms hold opens the popover so
  // the user can pick a different level for this and future turns.
  const REASONING_LONG_PRESS_MS = 380;
  const [reasoningPickerOpen, setReasoningPickerOpen] = useState(false);
  const reasoningLongPressTimerRef = useRef<number | null>(null);
  const reasoningLongPressFiredRef = useRef(false);
  const reasoningPickerSupported = composerAction === 'send' && typeof onChangeReasoningEffort === 'function';

  const cancelReasoningLongPress = useCallback(() => {
    if (reasoningLongPressTimerRef.current !== null) {
      window.clearTimeout(reasoningLongPressTimerRef.current);
      reasoningLongPressTimerRef.current = null;
    }
  }, []);

  const beginReasoningLongPress = useCallback(() => {
    if (!reasoningPickerSupported) return;
    cancelReasoningLongPress();
    reasoningLongPressFiredRef.current = false;
    reasoningLongPressTimerRef.current = window.setTimeout(() => {
      reasoningLongPressFiredRef.current = true;
      setReasoningPickerOpen(true);
    }, REASONING_LONG_PRESS_MS);
  }, [cancelReasoningLongPress, reasoningPickerSupported]);

  useEffect(() => () => cancelReasoningLongPress(), [cancelReasoningLongPress]);

  useEffect(() => {
    if (!reasoningPickerOpen) return;
    const onAway = (event: MouseEvent | TouchEvent) => {
      const target = event.target as Node | null;
      if (target && reasoningPickerRef.current?.contains(target)) return;
      setReasoningPickerOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setReasoningPickerOpen(false);
    };
    document.addEventListener('mousedown', onAway);
    document.addEventListener('touchstart', onAway, { passive: true });
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onAway);
      document.removeEventListener('touchstart', onAway);
      document.removeEventListener('keydown', onKey);
    };
  }, [reasoningPickerOpen]);

  const reasoningPickerRef = useRef<HTMLDivElement | null>(null);
  const canOpenTools = Boolean(
    taskPickerAvailable ||
      onAttachFile ||
      workspaceChoices.length > 0 ||
      developerWorkerEnabled ||
      (availableTools && availableTools.length > 0) ||
      (toolTags && toolTags.length > 0)
  );
  const [mentionSelectedIndex, setMentionSelectedIndex] = useState(0);
  const [mentionDismissed, setMentionDismissed] = useState(false);
  const composerRef = useRef<HTMLDivElement | null>(null);
  const composerTextareaRef = useRef<HTMLTextAreaElement | null>(null);
  const [composerRect, setComposerRect] = useState<DOMRect | null>(null);

  const [toolsDrawerOpen, setToolsDrawerOpen] = useState(false);
  const [toolsDrawerPanel, setToolsDrawerPanel] = useState<'root' | 'tasks' | 'workspaces'>('root');
  const [toolsDrawerQuery, setToolsDrawerQuery] = useState('');
  const [taskPickerQuery, setTaskPickerQuery] = useState('');
  const [taskPickerLoading, setTaskPickerLoading] = useState(false);
  const [taskPickerError, setTaskPickerError] = useState<string | null>(null);
  const [taskPickerTasks, setTaskPickerTasks] = useState<Task[]>([]);
  const [taskPickerDraftIds, setTaskPickerDraftIds] = useState<string[]>([]);
  const continuityHydratedRef = useRef<string | null>(null);
  const taskPickerLoadKeyRef = useRef('');
  const toolsSearchRef = useRef<HTMLInputElement | null>(null);
  const taskPickerSearchRef = useRef<HTMLInputElement | null>(null);
  const attachmentFileInputRef = useRef<HTMLInputElement | null>(null);
  const attachmentImageInputRef = useRef<HTMLInputElement | null>(null);
  const attachmentCameraInputRef = useRef<HTMLInputElement | null>(null);
  const appendCommand = useCallback(
    (command: string) => {
      setInput((prev) => {
        if (!prev.trim()) return `${command} `;
        if (prev.endsWith(' ')) return `${prev}${command} `;
        return `${prev} ${command} `;
      });
    },
    [setInput]
  );

  const currentMention = useMemo(() => {
    const match = input.match(/(^|\\s)(@\\S*)$/);
    return match ? match[2] : '';
  }, [input]);

  useEffect(() => {
    setTaskPickerMonthKeyState(String(taskPickerMonthKey || '').trim() || fallbackTaskPickerMonthKey);
  }, [fallbackTaskPickerMonthKey, taskPickerMonthKey]);

  const canAttachFiles = Boolean(onAttachFile) && !attachmentUploadBusy;
  const cameraCaptureEnabled = false;

  useLayoutEffect(() => {
    const textarea = composerTextareaRef.current;
    if (!textarea) return;
    const minHeight = layoutStyle === 'floating' ? 80 : 40;
    const maxHeight = 160;
    textarea.style.height = '0px';
    const nextHeight = Math.max(minHeight, Math.min(textarea.scrollHeight, maxHeight));
    textarea.style.height = `${nextHeight}px`;
    textarea.style.overflowY = textarea.scrollHeight > maxHeight ? 'auto' : 'hidden';
  }, [input]);
  const executionHint =
    executionTarget === 'local_project'
      ? localModeAllowed
        ? isPlaceholderWorkspacePath(workspacePath)
          ? 'Choose a local workspace when you start a local action'
          : `Local runtime (${workspacePath})`
        : 'Local mode disabled on web'
      : 'Cloud runtime';
  const runtimePinnedTaskIds = useMemo(
    () =>
      pinnedItems
        .filter((item) => isContextTaskAttachment(item.json))
        .map((item) => String(item.json?.id || item.id))
        .filter(Boolean),
    [pinnedItems]
  );
  const taskPickerTaskMap = useMemo(
    () => new Map(taskPickerTasks.map((task) => [String(task.id), task])),
    [taskPickerTasks]
  );
  const taskPickerVisibleTasks = useMemo(() => {
    const needle = taskPickerQuery.trim().toLowerCase();
    if (!needle) return taskPickerTasks;
    return taskPickerTasks.filter((task) =>
      [
        task.summary,
        task.type,
        task.status,
        task.createdAt,
        typeof task.extractedData?.vendor === 'string' ? task.extractedData.vendor : '',
        typeof task.extractedData?.company_name === 'string' ? task.extractedData.company_name : '',
      ]
        .join(' ')
        .toLowerCase()
        .includes(needle)
    );
  }, [taskPickerQuery, taskPickerTasks]);

  const closeToolsDrawer = useCallback(() => {
    setToolsDrawerOpen(false);
    setToolsDrawerPanel('root');
    setToolsDrawerQuery('');
    setTaskPickerQuery('');
    setTaskPickerError(null);
    taskPickerLoadKeyRef.current = '';
  }, []);

  const openToolsDrawer = useCallback(() => {
    setToolsDrawerPanel('root');
    setToolsDrawerQuery('');
    setTaskPickerQuery('');
    setTaskPickerError(null);
    setToolsDrawerOpen(true);
    taskPickerLoadKeyRef.current = '';
  }, []);

  const loadTaskPickerTasks = useCallback(
    async (manual = false) => {
      if (!taskPickerAvailable || !taskPickerBusinessProfileId) {
        setTaskPickerTasks([]);
        setTaskPickerError('Select a business profile to browse tasks.');
        return;
      }

      setTaskPickerLoading(true);
      if (manual) setTaskPickerError(null);
      const cached =
        readDesktopWorkspaceTasks<Task>(
          taskPickerBusinessProfileId,
          taskPickerTransport,
          normalizedTaskPickerMonthKey
        ) || [];
      const cachedScoped = sortContextStudioTasks(
        cached.filter((task) => taskMatchesMonthKey(task, normalizedTaskPickerMonthKey))
      );
      if (!manual && cachedScoped.length > 0) {
        setTaskPickerTasks(cachedScoped);
        setTaskPickerError(null);
      }

      try {
        if (taskPickerTransport === 'growth') {
          const limit = 200;
          const signalsRows: Array<Record<string, any>> = [];
          const leadsRows: Array<Record<string, any>> = [];
          for (let offset = 0; ; offset += limit) {
            // eslint-disable-next-line no-await-in-loop
            const page = await signalsApi.list({
              stage: 'signal',
              limit,
              offset,
              business_profile_id: taskPickerBusinessProfileId,
            });
            const rows = Array.isArray(page) ? page : [];
            signalsRows.push(...rows);
            if (rows.length < limit) break;
          }
          for (let offset = 0; ; offset += limit) {
            // eslint-disable-next-line no-await-in-loop
            const page = await leadsApi.list({
              limit,
              offset,
              business_profile_id: taskPickerBusinessProfileId,
            });
            const rows = Array.isArray(page) ? page : [];
            leadsRows.push(...rows);
            if (rows.length < limit) break;
          }

          const pickerMonth = parseMonthKey(normalizedTaskPickerMonthKey);
          const growthTasks = buildGrowthBoardCards(signalsRows as any, leadsRows as any).map(mapGrowthBoardCardToTask);
          const scoped = sortContextStudioTasks(
            pickerMonth ? applyMonthScopeToTasks(growthTasks, pickerMonth, 'growth') : growthTasks
          );
          setTaskPickerTasks(scoped);
          setTaskPickerError(null);
          return;
        }

        const rows: Array<Record<string, any>> = [];
        const limit = 200;
        for (let skip = 0; ; skip += limit) {
          // eslint-disable-next-line no-await-in-loop
          const response = await apiClient.get('/api/v1/tasks/', {
            params: {
              skip,
              limit,
              business_profile_id: taskPickerBusinessProfileId,
            },
          });
          const page = Array.isArray(response.data) ? response.data : [];
          rows.push(...page);
          if (page.length < limit) break;
        }

        const scoped = sortContextStudioTasks(
          rows
            .map(mapContextStudioTaskRow)
            .filter((task) => matchesTaskToContextStudioDomain(task, taskPickerTransport))
            .filter((task) => taskMatchesMonthKey(task, normalizedTaskPickerMonthKey))
        );
        setTaskPickerTasks(scoped);
        setTaskPickerError(null);
      } catch (error: any) {
        if (cachedScoped.length === 0) {
          setTaskPickerTasks([]);
          setTaskPickerError(String(error?.message || 'Failed to load tasks for this month.'));
        }
      } finally {
        setTaskPickerLoading(false);
      }
    },
    [normalizedTaskPickerMonthKey, taskPickerAvailable, taskPickerBusinessProfileId, taskPickerTransport]
  );

  const openTaskPicker = useCallback(() => {
    if (!taskPickerAvailable) return;
    setTaskPickerDraftIds(runtimePinnedTaskIds);
    setTaskPickerQuery('');
    setTaskPickerError(null);
    setToolsDrawerPanel('tasks');
    taskPickerLoadKeyRef.current = '';
  }, [runtimePinnedTaskIds, taskPickerAvailable]);

  const handleTaskPickerMonthChange = useCallback((next: { year: number; month: number }) => {
    const nextMonthKey = formatMonthKey(next.year, next.month);
    setTaskPickerMonthKeyState(nextMonthKey);
    setTaskPickerDraftIds(runtimePinnedTaskIds);
    setTaskPickerError(null);
    onTaskPickerMonthChange?.(nextMonthKey);
  }, [onTaskPickerMonthChange, runtimePinnedTaskIds]);

  const applyTaskPickerSelection = useCallback(() => {
    const selectedTasks = taskPickerDraftIds
      .map((id) => taskPickerTaskMap.get(id))
      .filter((task): task is Task => Boolean(task));

    onReplaceRuntimeTaskPins?.(selectedTasks);
    if (!pinnedTrayCollapsed) onTogglePinnedTray();
    setToolsDrawerPanel('root');
    setTaskPickerQuery('');
  }, [onReplaceRuntimeTaskPins, onTogglePinnedTray, pinnedTrayCollapsed, taskPickerDraftIds, taskPickerTaskMap]);

  useEffect(() => {
    if (!continuityKey || continuityHydratedRef.current === continuityKey) return;
    const persisted = readOverlayState<{
      tools_open?: boolean;
      tools_query?: string;
    }>(continuityKey);
    if (persisted) {
      setToolsDrawerOpen(Boolean(persisted.tools_open));
      if (typeof persisted.tools_query === 'string') {
        setToolsDrawerQuery(persisted.tools_query);
      }
    }
    continuityHydratedRef.current = continuityKey;
  }, [continuityKey]);

  useEffect(() => {
    if (!continuityKey || continuityHydratedRef.current !== continuityKey) return;
    writeOverlayState(continuityKey, {
      tools_open: toolsDrawerOpen,
      tools_query: toolsDrawerQuery,
    });
  }, [continuityKey, toolsDrawerOpen, toolsDrawerQuery]);

  const openAttachmentPicker = useCallback((kind: 'camera' | 'photos' | 'files') => {
    if (!onAttachFile || attachmentUploadBusy) return;
    if (kind === 'camera') {
      // Camera/screenshot capture disabled for now in Context Studio.
      return;
    }
    if (kind === 'photos') {
      attachmentImageInputRef.current?.click();
      return;
    }
    attachmentFileInputRef.current?.click();
  }, [attachmentUploadBusy, onAttachFile]);

  const handleAttachmentInputChange = useCallback(async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file || !onAttachFile) return;
    await onAttachFile(file);
    closeToolsDrawer();
  }, [closeToolsDrawer, onAttachFile]);

  const insertSuggestion = useCallback((command: string) => {
    setInput((prev) => prev.replace(/(^|\\s)@\\S*$/, `$1${command} `));
  }, [setInput]);

  const mentionSuggestions = useMemo(() => {
    if (!currentMention.startsWith('@')) return [];
    const needle = currentMention.toLowerCase();

    const suggestions: Array<{
      key: string;
      command: string;
      label: string;
      description?: string;
      icon?: ReactNode;
      onSelect: () => void;
    }> = [];

    if (developerWorkerEnabled && onEnsureDeveloperWorker) {
      const matches = DEV_WORKER_MENTION_ALIASES.some((candidate) => candidate.startsWith(needle));
      if (matches) {
        suggestions.push({
          key: 'developer_worker',
          command: '@developer',
          label: 'Developer',
          description: developerWorkerAttached ? 'Already attached' : 'Attach terminal/files runtime',
          icon: (
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))]">
              <Terminal className="h-4 w-4" />
            </span>
          ),
          onSelect: () => {
            onEnsureDeveloperWorker();
            setMentionDismissed(false);
            insertSuggestion('@developer');
          },
        });
      }
    }

    if (availableTools && availableTools.length > 0) {
      for (const descriptor of TOOL_DESCRIPTORS) {
        if (!availableTools.includes(descriptor.tool)) continue;
        const candidates = [descriptor.command, ...(descriptor.aliases || [])];
        if (!candidates.some((candidate) => candidate.toLowerCase().startsWith(needle))) continue;
        const icon = descriptor.icon === 'radar'
          ? (
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))]">
              <Radar className="h-4 w-4" />
            </span>
          )
          : descriptor.icon === 'experiment'
          ? (
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))]">
              <Beaker className="h-4 w-4" />
            </span>
          )
          : descriptor.icon === 'research'
          ? (
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))]">
              <BriefcaseBusiness className="h-4 w-4" />
            </span>
          )
          : (
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))]">
              <UserPlus className="h-4 w-4" />
            </span>
          );
        suggestions.push({
          key: descriptor.command,
          command: descriptor.command,
          label: descriptor.label,
          description: descriptor.description,
          icon,
          onSelect: () => {
            setMentionDismissed(false);
            insertSuggestion(descriptor.command);
          },
        });
      }
    }

      // "Soft" tools: show as suggestions (insert mention) but they do not trigger a special invoke.
      // They still help users coordinate with the agent without needing to remember tool names.
      if (toolTags && toolTags.length > 0) {
        const allowed = new Set(
          toolTags
            .map(normalizeSoftToolTag)
            .filter(Boolean)
        );
        for (const soft of SOFT_TOOL_DESCRIPTORS) {
          if (!allowed.has(soft.tag)) continue;
          const candidates = [soft.command, soft.label, soft.tag, ...(soft.aliases || [])];
          if (!candidates.some((candidate) => String(candidate).toLowerCase().startsWith(needle))) continue;
          suggestions.push({
          key: soft.command,
          command: soft.command,
          label: soft.label,
          description: soft.description,
          icon: (
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))]">
              <Link2 className="h-4 w-4" />
            </span>
          ),
            onSelect: () => {
              onEnsureTool?.(soft.tag);
              setMentionDismissed(false);
              insertSuggestion(soft.command);
            },
          });
        }
      }

    return suggestions;
  }, [
    availableTools,
    currentMention,
    developerWorkerAttached,
    developerWorkerEnabled,
    onEnsureDeveloperWorker,
    onEnsureTool,
    setInput,
    insertSuggestion,
    toolTags,
  ]);

  const showTaskPickerEntry = useMemo(() => {
    if (!taskPickerAvailable) return false;
    const needle = toolsDrawerQuery.trim().toLowerCase();
    if (!needle) return true;
    return ['task', 'tasks', 'pin task', taskPickerMonthLabel]
      .some((value) => value.toLowerCase().includes(needle));
  }, [taskPickerAvailable, taskPickerMonthLabel, toolsDrawerQuery]);

  const currentWorkspaceLabel = useMemo(() => {
    if (currentWorkspaceKey === 'engineering') return 'Engineering';
    if (currentWorkspaceKey === 'growth') return 'Growth';
    return 'Finance';
  }, [currentWorkspaceKey]);

  const showWorkspacePickerEntry = useMemo(() => {
    if (workspaceChoices.length === 0) return false;
    const needle = toolsDrawerQuery.trim().toLowerCase();
    if (!needle) return true;
    return [
      'workspace',
      'workspaces',
      'workspace',
      'domain',
      'domains',
      'switch workspace',
      'switch domain',
      currentWorkspaceLabel,
      ...workspaceChoices.map((option) => option.label),
    ].some((value) => value.toLowerCase().includes(needle));
  }, [currentWorkspaceLabel, toolsDrawerQuery, workspaceChoices]);

  const toolsDrawerSuggestions = useMemo(() => {
    const needle = toolsDrawerQuery.trim().toLowerCase();
    const suggestions: Array<{
      key: string;
      command: string;
      label: string;
      description?: string;
      icon?: ReactNode;
      onSelect: () => void;
    }> = [];

    const matches = (value: string) => {
      if (!needle) return true;
      return value.toLowerCase().includes(needle);
    };

    if (developerWorkerEnabled && onEnsureDeveloperWorker) {
      if (matches('developer') || matches('worker') || matches('@developer')) {
        suggestions.push({
          key: 'developer_worker',
          command: '@developer',
          label: 'Developer',
          description: developerWorkerAttached ? 'Already attached' : 'Attach terminal/files runtime',
          icon: (
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))]">
              <Terminal className="h-4 w-4" />
            </span>
          ),
          onSelect: () => {
            onEnsureDeveloperWorker();
            setMentionDismissed(false);
            appendCommand('@developer');
          },
        });
      }
    }

    if (availableTools && availableTools.length > 0) {
      for (const descriptor of TOOL_DESCRIPTORS) {
        if (!availableTools.includes(descriptor.tool)) continue;
        const candidates = [descriptor.command, descriptor.label, ...(descriptor.aliases || [])];
        if (!candidates.some((c) => matches(String(c)))) continue;

        const icon =
          descriptor.icon === 'radar' ? (
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))]">
              <Radar className="h-4 w-4" />
            </span>
          ) : descriptor.icon === 'experiment' ? (
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))]">
              <Beaker className="h-4 w-4" />
            </span>
          ) : descriptor.icon === 'research' ? (
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))]">
              <BriefcaseBusiness className="h-4 w-4" />
            </span>
          ) : (
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))]">
              <UserPlus className="h-4 w-4" />
            </span>
          );

        suggestions.push({
          key: descriptor.command,
          command: descriptor.command,
          label: descriptor.label,
          description: descriptor.description,
          icon,
          onSelect: () => {
            setMentionDismissed(false);
            appendCommand(descriptor.command);
          },
        });
      }
    }

    if (toolTags && toolTags.length > 0) {
      const allowed = new Set(
        toolTags
          .map(normalizeSoftToolTag)
          .filter(Boolean)
      );
      for (const soft of SOFT_TOOL_DESCRIPTORS) {
        if (!allowed.has(soft.tag)) continue;
        const candidates = [soft.command, soft.label, soft.tag, ...(soft.aliases || [])];
        if (!candidates.some((c) => matches(String(c)))) continue;
        suggestions.push({
          key: soft.command,
          command: soft.command,
          label: soft.label,
          description: soft.description,
          icon: (
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))]">
              <Link2 className="h-4 w-4" />
            </span>
          ),
          onSelect: () => {
            onEnsureTool?.(soft.tag);
            setMentionDismissed(false);
            appendCommand(soft.command);
          },
        });
      }
    }

    return suggestions;
  }, [
    appendCommand,
    availableTools,
    developerWorkerAttached,
    developerWorkerEnabled,
    onEnsureDeveloperWorker,
    onEnsureTool,
    toolsDrawerQuery,
    toolTags,
  ]);

  useEffect(() => {
    if (!toolsDrawerOpen) return;
    const t = setTimeout(() => {
      if (toolsDrawerPanel === 'tasks') {
        taskPickerSearchRef.current?.focus();
      } else if (toolsDrawerPanel === 'root') {
        toolsSearchRef.current?.focus();
      }
    }, 60);
    return () => clearTimeout(t);
  }, [toolsDrawerOpen, toolsDrawerPanel]);

  useEffect(() => {
    if (toolsDrawerOpen) return;
    setToolsDrawerPanel('root');
    setTaskPickerQuery('');
    setTaskPickerError(null);
  }, [toolsDrawerOpen]);

  useEffect(() => {
    setMentionSelectedIndex(0);
    // If the mention token changed, re-open suggestions.
    if (mentionDismissed) setMentionDismissed(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentMention]);

  const suggestionsOpen = !mentionDismissed && mentionSuggestions.length > 0;
  const overlayOpen = !isMobilePlatform && (suggestionsOpen || toolsDrawerOpen);
  const toolsDrawerPlacement = useMemo(() => {
    if (!composerRect) return null;

    if (layoutStyle === 'floating') {
      const top = Math.min(window.innerHeight - 220, composerRect.bottom + 8);
      return {
        top: Math.max(12, top),
        maxHeight: Math.max(220, Math.min(420, window.innerHeight - composerRect.bottom - 24)),
      };
    }

    return {
      bottom: Math.max(12, window.innerHeight - composerRect.top + 8),
      maxHeight: Math.max(220, Math.min(420, composerRect.top - 24)),
    };
  }, [composerRect, layoutStyle]);

  useEffect(() => {
    if (!overlayOpen) return;
    const update = () => {
      if (!composerRef.current) return;
      setComposerRect(composerRef.current.getBoundingClientRect());
    };
    update();
    window.addEventListener('resize', update);
    window.addEventListener('scroll', update, true);
    const vv = window.visualViewport;
    vv?.addEventListener('resize', update);
    vv?.addEventListener('scroll', update);
    return () => {
      window.removeEventListener('resize', update);
      window.removeEventListener('scroll', update, true);
      vv?.removeEventListener('resize', update);
      vv?.removeEventListener('scroll', update);
    };
  }, [overlayOpen]);

  useEffect(() => {
    if (!toolsDrawerOpen || toolsDrawerPanel !== 'tasks') return;
    const loadKey = `${normalizedTaskPickerMonthKey}:${taskPickerBusinessProfileId || ''}:${taskPickerTransport}`;
    if (taskPickerLoadKeyRef.current === loadKey) return;
    taskPickerLoadKeyRef.current = loadKey;
    void loadTaskPickerTasks(false);
  }, [
    loadTaskPickerTasks,
    normalizedTaskPickerMonthKey,
    taskPickerBusinessProfileId,
    taskPickerTransport,
    toolsDrawerOpen,
    toolsDrawerPanel,
  ]);

  const taskPickerBody = (
    <>
      <div className="border-b border-[hsl(var(--chat-border,30_15%_90%))] px-3 py-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <MonthYearSelector
            density="compact"
            labelMode="full"
            value={taskPickerMonthValue}
            onChange={handleTaskPickerMonthChange}
          />
          <div className="text-[11px] font-medium text-[hsl(var(--chat-muted,30_10%_55%))]">
            {taskPickerDraftIds.length} selected
          </div>
        </div>
        <div className="mt-2 flex items-center gap-2">
          <input
            ref={taskPickerSearchRef}
            value={taskPickerQuery}
            onChange={(e) => setTaskPickerQuery(e.target.value)}
            placeholder={`Search ${taskPickerTransport} tasks in ${taskPickerMonthLabel}`}
            className="w-full rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-bg,30_25%_98%))] px-3 py-2 text-[14px] outline-none"
          />
          <button
            type="button"
            onClick={() => void loadTaskPickerTasks(true)}
            className="inline-flex h-10 items-center justify-center rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-3 text-[12px] font-semibold text-foreground hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]"
          >
            Refresh
          </button>
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {taskPickerLoading ? (
          <div className="px-4 py-6 text-sm text-[hsl(var(--chat-muted,30_10%_55%))]">Loading tasks…</div>
        ) : taskPickerError ? (
          <div className="px-4 py-6 text-sm text-rose-600">{taskPickerError}</div>
        ) : taskPickerVisibleTasks.length === 0 ? (
          <div className="px-4 py-6 text-sm text-[hsl(var(--chat-muted,30_10%_55%))]">
            No tasks found for {taskPickerMonthLabel}.
          </div>
        ) : (
          taskPickerVisibleTasks.map((task) => {
            const selected = taskPickerDraftIds.includes(String(task.id));
            return (
              <button
                key={task.id}
                type="button"
                onClick={() =>
                  setTaskPickerDraftIds((current) =>
                    current.includes(String(task.id))
                      ? current.filter((value) => value !== String(task.id))
                      : [...current, String(task.id)]
                  )
                }
                className={cn(
                  'flex w-full items-start gap-3 border-b border-[hsl(var(--chat-border,30_15%_90%))] px-3 py-3 text-left transition-colors',
                  selected ? 'bg-[hsl(var(--chat-accent-soft,27_40%_94%))]' : 'hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]'
                )}
              >
                <span
                  className={cn(
                    'mt-0.5 inline-flex h-5 w-5 flex-shrink-0 items-center justify-center rounded-md border',
                    selected
                      ? 'border-[hsl(var(--chat-accent,27_55%_63%))] bg-[hsl(var(--chat-accent,27_55%_63%))] text-white'
                      : 'border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] text-transparent'
                  )}
                >
                  <Check className="h-3.5 w-3.5" />
                </span>
                <div className="min-w-0 flex-1">
                  <div className="flex items-start justify-between gap-2">
                    <div className="line-clamp-2 text-sm font-semibold text-foreground">{task.summary}</div>
                    <div className="rounded-full border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-bg,30_25%_98%))] px-2 py-0.5 text-[10px] font-semibold text-[hsl(var(--chat-muted,30_10%_55%))]">
                      {String(task.status || 'pending').replace(/_/g, ' ')}
                    </div>
                  </div>
                  <div className="mt-1 text-[11px] text-[hsl(var(--chat-muted,30_10%_55%))]">
                    {String(task.type || 'task').replace(/_/g, ' ')}
                    {task.createdAt ? ` · ${new Date(task.createdAt).toLocaleDateString()}` : ''}
                  </div>
                </div>
              </button>
            );
          })
        )}
      </div>
      <div className="flex items-center justify-between gap-3 border-t border-[hsl(var(--chat-border,30_15%_90%))] px-3 py-2.5">
        <button
          type="button"
          onClick={() => setToolsDrawerPanel('root')}
          className="inline-flex h-9 items-center rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-3 text-xs font-semibold text-foreground hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]"
        >
          Back
        </button>
        <button
          type="button"
          onClick={() => {
            applyTaskPickerSelection();
            closeToolsDrawer();
          }}
          disabled={taskPickerDraftIds.length === 0}
          className="inline-flex h-9 items-center rounded-xl bg-[hsl(var(--chat-accent,27_55%_63%))] px-3 text-xs font-semibold text-white hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
        >
          Pin selected
        </button>
      </div>
    </>
  );

  const workspacePickerBody = (
    <>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {workspaceChoices.length === 0 ? (
          <div className="px-4 py-6 text-sm text-[hsl(var(--chat-muted,30_10%_55%))]">
            No other workspaces are enabled for this business profile.
          </div>
        ) : (
          workspaceChoices.map((option) => {
            const icon =
              option.key === 'engineering' ? (
                <Wrench className="h-4 w-4" />
              ) : option.key === 'growth' ? (
                <LayoutDashboard className="h-4 w-4" />
              ) : (
                <BriefcaseBusiness className="h-4 w-4" />
              );
            return (
              <button
                key={option.key}
                type="button"
                onClick={() => {
                  void onSwitchWorkspace?.(option.key);
                  closeToolsDrawer();
                }}
                className="flex w-full items-center gap-3 border-b border-[hsl(var(--chat-border,30_15%_90%))] px-3 py-3 text-left transition-colors hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]"
              >
                <div className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))]">
                  {icon}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-2">
                    <div className="truncate text-sm font-semibold text-foreground">{option.label}</div>
                    {option.preview ? (
                      <PreviewIndicator
                        responsive
                        className="rounded-full border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-bg,30_25%_98%))] px-2 text-[hsl(var(--chat-muted,30_10%_55%))]"
                      />
                    ) : null}
                  </div>
                  <div className="mt-0.5 truncate text-xs text-[hsl(var(--chat-muted,30_10%_55%))]/75">
                    Switch from {currentWorkspaceLabel} to {option.label}.
                  </div>
                </div>
              </button>
            );
          })
        )}
      </div>
      <div className="flex items-center justify-between gap-3 border-t border-[hsl(var(--chat-border,30_15%_90%))] px-3 py-2.5">
        <button
          type="button"
          onClick={() => setToolsDrawerPanel('root')}
          className="inline-flex h-9 items-center rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-3 text-xs font-semibold text-foreground hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]"
        >
          Back
        </button>
      </div>
    </>
  );

  return (
    <div
      className={cn(
        layoutStyle === 'docked'
          ? 'border-t border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] p-4'
          : 'bg-transparent px-4 pb-4 pt-0'
      )}
    >
      {showPinnedTray && (
        <div className="mx-auto mb-4 max-w-3xl">
          <div className="mb-2.5 flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 min-w-0">
              <span className="text-[11px] font-semibold text-foreground/80">
                Attached context ({pinnedItems.length})
              </span>
              <span className="text-[11px] font-medium text-[hsl(var(--chat-muted,30_10%_55%))]/60 truncate">
                Pinned to this conversation
              </span>
            </div>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={onTogglePinnedTray}
                className="inline-flex h-7 w-7 items-center justify-center rounded-lg text-[hsl(var(--chat-accent,27_55%_63%))] hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] transition-colors"
                title={pinnedTrayCollapsed ? 'Expand attached context' : 'Collapse attached context'}
                aria-label={pinnedTrayCollapsed ? 'Expand attached context' : 'Collapse attached context'}
              >
                {pinnedTrayCollapsed ? <ChevronsUp className="h-4 w-4" /> : <ChevronsDown className="h-4 w-4" />}
              </button>
              {onClearPinnedItems && (
                <button
                  type="button"
                  onClick={onClearPinnedItems}
                  className="rounded-lg border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-2.5 py-1 text-[11px] font-semibold text-foreground/80 hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] transition-colors"
                  title="Clear attached context"
                >
                  Clear
                </button>
              )}
            </div>
          </div>
          <div
            className={cn(
              '-mx-1 relative px-1 transition-[max-height] duration-200 ease-out',
              pinnedTrayCollapsed ? 'max-h-[44px] overflow-hidden cursor-pointer' : 'max-h-[420px]'
            )}
            onClick={() => {
              if (pinnedTrayCollapsed) onTogglePinnedTray();
            }}
            role={pinnedTrayCollapsed ? 'button' : undefined}
            tabIndex={pinnedTrayCollapsed ? 0 : -1}
            onKeyDown={(e) => {
              if (!pinnedTrayCollapsed) return;
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                onTogglePinnedTray();
              }
            }}
            aria-label={pinnedTrayCollapsed ? 'Expand attached context' : undefined}
          >
            <div className={cn('flex gap-2 pb-1 scrollbar-hide', pinnedTrayCollapsed ? 'overflow-hidden' : 'overflow-x-auto')}>
              {pinnedItems.map((item) =>
                !pinnedTrayCollapsed && isContextTaskAttachment(item.json) ? (
                  <TaskCardMini key={item.id} task={item.json} onRemove={onRemovePinnedItem} />
                ) : !pinnedTrayCollapsed && isArtifactPin(item.json) ? (
                  <ArtifactPinMini key={item.id} item={item} onRemove={onRemovePinnedItem} />
                ) : (
                  <PinnedItemMini key={item.id} item={item} onRemove={onRemovePinnedItem} />
                )
              )}
            </div>
            {pinnedTrayCollapsed && (
              <div className="pointer-events-none absolute inset-x-0 bottom-0 h-8 bg-gradient-to-b from-transparent to-[hsl(var(--chat-surface,0_0%_100%))]" />
            )}
          </div>
        </div>
      )}

              <div className="mx-auto max-w-3xl">
        {!isMobilePlatform ? (
            <div className="mb-2 flex min-h-7 flex-wrap items-center justify-between gap-x-3 gap-y-1 text-[11px]">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-[hsl(var(--chat-muted,30_10%_55%))]/80">Continue in</span>
                <select
                  value={executionTarget}
                  onChange={(event) => onChangeExecutionTarget(event.target.value as 'cloud' | 'local_project')}
                  className="h-8 rounded-md border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-2.5 text-[11px] text-foreground"
                >
                  <option value="cloud">Cloud</option>
                  <option value="local_project" disabled={!localModeAllowed}>
                    Local
                  </option>
                </select>
                {executionTarget === 'local_project' ? (
                  <>
                    <span className="text-[hsl(var(--chat-muted,30_10%_55%))]/80">Permissions</span>
                    <select
                      value={permissionProfile}
                      onChange={(event) => onChangePermissionProfile(event.target.value as 'default' | 'full')}
                      className="h-8 rounded-md border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-2.5 text-[11px] text-foreground"
                    >
                      <option value="default">Partial access</option>
                      <option value="full">Full access</option>
                    </select>
                  </>
                ) : null}
                <span className="text-[hsl(var(--chat-muted,30_10%_55%))]/65">{executionHint}</span>
              </div>
            </div>
          ) : null}
                <div className="relative">
                  {!isMobilePlatform && toolsDrawerOpen && composerRect && toolsDrawerPlacement
                    ? createPortal(
                        <>
                          <div
                            className="fixed inset-0 z-[1090] bg-black/10"
                            onMouseDown={closeToolsDrawer}
                          />
                                  <div
                                    className="z-[1100] flex flex-col overflow-hidden rounded-2xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] shadow-[var(--chat-shadow-lg)]"
                            style={{
                              position: 'fixed',
                              left: Math.max(12, composerRect.left),
                              width: Math.min(composerRect.width, window.innerWidth - 24),
                              ...(layoutStyle === 'floating'
                                ? { top: toolsDrawerPlacement.top }
                                : { bottom: toolsDrawerPlacement.bottom }),
                              maxHeight: toolsDrawerPlacement.maxHeight,
                            }}
                            onMouseDown={(e) => e.stopPropagation()}
                          >
                            <div className="flex items-start justify-between gap-3 border-b border-[hsl(var(--chat-border,30_15%_90%))] px-3 py-2.5">
                              <div className="min-w-0">
                          {toolsDrawerPanel === 'tasks' ? (
                            <>
                              <div className="flex items-center gap-2 text-[12px] font-bold text-foreground">
                                <button
                                  type="button"
                                  onClick={() => setToolsDrawerPanel('root')}
                                  className="inline-flex h-7 w-7 items-center justify-center rounded-lg border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]"
                                  aria-label="Back to tools"
                                >
                                  <ChevronLeft className="h-4 w-4" />
                                </button>
                                <span>Tasks</span>
                              </div>
                              <div className="mt-0.5 text-[11px] text-[hsl(var(--chat-muted,30_10%_55%))]/70">
                                Browse {taskPickerTransport} tasks from {taskPickerMonthLabel} and pin them into chat.
                              </div>
                            </>
                          ) : toolsDrawerPanel === 'workspaces' ? (
                            <>
                              <div className="flex items-center gap-2 text-[12px] font-bold text-foreground">
                                <button
                                  type="button"
                                  onClick={() => setToolsDrawerPanel('root')}
                                  className="inline-flex h-7 w-7 items-center justify-center rounded-lg border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]"
                                  aria-label="Back to tools"
                                >
                                  <ChevronLeft className="h-4 w-4" />
                                </button>
                                <span>Workspace</span>
                              </div>
                              <div className="mt-0.5 text-[11px] text-[hsl(var(--chat-muted,30_10%_55%))]/70">
                                Switch from {currentWorkspaceLabel} to another enabled workspace.
                              </div>
                            </>
                          ) : (
                            <>
                                    <div className="text-[12px] font-bold text-foreground">Tools</div>
                                    <div className="mt-0.5 text-[11px] text-[hsl(var(--chat-muted,30_10%_55%))]/70">
                              Type to filter, click to insert. Attach photos, PDFs, and documents.
                                    </div>
                            </>
                          )}
                              </div>
                              <button
                                type="button"
                                onClick={closeToolsDrawer}
                                className="inline-flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]"
                                aria-label="Close tools"
                              >
                                <X className="h-4 w-4" />
                              </button>
                            </div>
                        {toolsDrawerPanel === 'tasks' ? (
                          taskPickerBody
                        ) : toolsDrawerPanel === 'workspaces' ? (
                          workspacePickerBody
                        ) : (
                          <>
                            <div className="border-b border-[hsl(var(--chat-border,30_15%_90%))] px-3 py-2.5">
                              <input
                                ref={toolsSearchRef}
                                value={toolsDrawerQuery}
                                onChange={(e) => setToolsDrawerQuery(e.target.value)}
                                        placeholder="Search tools or context (e.g. task, workspace, developer, google, notion)"
                                className="w-full rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-bg,30_25%_98%))] px-3 py-2 text-[14px] outline-none"
                              />
                            </div>
                            <div className="border-b border-[hsl(var(--chat-border,30_15%_90%))] px-3 py-2">
                              <div className="flex items-center gap-2">
                                <button
                                  type="button"
                                  onClick={() => openAttachmentPicker('camera')}
                                  disabled={!canAttachFiles || !cameraCaptureEnabled}
                                  className="flex-1 rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-accent-soft,27_40%_94%))] px-3 py-2 text-[12px] font-semibold text-foreground disabled:cursor-not-allowed disabled:text-[hsl(var(--chat-muted,30_10%_55%))]/70"
                                  title="Camera/Screenshot currently unavailable"
                                >
                                  <span className="inline-flex items-center justify-center gap-1.5">
                                    {isMobilePlatform ? <Camera className="h-3.5 w-3.5" /> : <Monitor className="h-3.5 w-3.5" />}
                                    {isMobilePlatform ? 'Camera' : 'Screenshot'}
                                  </span>
                                </button>
                                <button
                                  type="button"
                                  onClick={() => openAttachmentPicker('photos')}
                                  disabled={!canAttachFiles}
                                  className="flex-1 rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-accent-soft,27_40%_94%))] px-3 py-2 text-[12px] font-semibold text-foreground disabled:cursor-not-allowed disabled:text-[hsl(var(--chat-muted,30_10%_55%))]/70"
                                  title={onAttachFile ? 'Select an image attachment' : 'Select a business profile before attaching files'}
                                >
                                  <span className="inline-flex items-center justify-center gap-1.5">
                                    <Image className="h-3.5 w-3.5" />
                                    Photos
                                  </span>
                                </button>
                                <button
                                  type="button"
                                  onClick={() => openAttachmentPicker('files')}
                                  disabled={!canAttachFiles}
                                  className="flex-1 rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-accent-soft,27_40%_94%))] px-3 py-2 text-[12px] font-semibold text-foreground disabled:cursor-not-allowed disabled:text-[hsl(var(--chat-muted,30_10%_55%))]/70"
                                  title={onAttachFile ? 'Select a PDF or document attachment' : 'Select a business profile before attaching files'}
                                >
                                  <span className="inline-flex items-center justify-center gap-1.5">
                                    <FileText className="h-3.5 w-3.5" />
                                    {attachmentUploadBusy ? 'Processing...' : 'Files'}
                                  </span>
                                </button>
                              </div>
                            </div>
                                  <div className="min-h-0 flex-1 overflow-y-auto">
                                {showWorkspacePickerEntry ? (
                                  <button
                                    type="button"
                                    onMouseDown={(e) => e.preventDefault()}
                                    onClick={() => setToolsDrawerPanel('workspaces')}
                                    className="flex w-full items-center gap-3 px-3 py-3 text-left hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] transition-colors"
                                  >
                                    <div className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))]">
                                      <BriefcaseBusiness className="h-4 w-4" />
                                    </div>
                                    <div className="min-w-0 flex-1">
                                      <div className="flex items-center justify-between gap-2">
                                        <div className="truncate text-sm font-semibold text-foreground">Workspace</div>
                                        <div className="text-[11px] text-[hsl(var(--chat-muted,30_10%_55%))]">
                                          {workspaceChoices.length} available
                                        </div>
                                      </div>
                                      <div className="mt-0.5 truncate text-xs text-[hsl(var(--chat-muted,30_10%_55%))]/75">
                                        Switch from {currentWorkspaceLabel} to another enabled workspace.
                                      </div>
                                    </div>
                                  </button>
                                ) : null}
                                {showTaskPickerEntry ? (
                                  <button
                                    type="button"
                                    onMouseDown={(e) => e.preventDefault()}
                                    onClick={openTaskPicker}
                                    className="flex w-full items-center gap-3 px-3 py-3 text-left hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] transition-colors"
                                  >
                                    <div className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))]">
                                      <FileText className="h-4 w-4" />
                                    </div>
                                    <div className="min-w-0 flex-1">
                                      <div className="flex items-center justify-between gap-2">
                                        <div className="truncate text-sm font-semibold text-foreground">Tasks</div>
                                        <div className="text-[11px] text-[hsl(var(--chat-muted,30_10%_55%))]">
                                          {runtimePinnedTaskIds.length > 0 ? `${runtimePinnedTaskIds.length} pinned` : taskPickerMonthLabel}
                                        </div>
                                      </div>
                                      <div className="mt-0.5 truncate text-xs text-[hsl(var(--chat-muted,30_10%_55%))]/75">
                                        Browse and multi-select {taskPickerTransport} tasks from {taskPickerMonthLabel}.
                                      </div>
                                    </div>
                                  </button>
                                ) : null}
                                    {toolsDrawerSuggestions.length === 0 && !showTaskPickerEntry && !showWorkspacePickerEntry ? (
                                      <div className="px-3 py-6 text-sm text-[hsl(var(--chat-muted,30_10%_55%))]">No matching tools.</div>
                                    ) : (
                                      toolsDrawerSuggestions.map((suggestion: { key: string; label: string; command: string; description?: string; icon?: ReactNode; onSelect: () => void }) => (
                                        <button
                                          key={suggestion.key}
                                          type="button"
                                          onMouseDown={(e) => e.preventDefault()}
                                          onClick={() => {
                                            suggestion.onSelect();
                                            closeToolsDrawer();
                                          }}
                                          className="flex w-full items-center gap-3 px-3 py-3 text-left hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] transition-colors"
                                        >
                                          <div className="flex-shrink-0">{suggestion.icon}</div>
                                          <div className="min-w-0 flex-1">
                                            <div className="flex items-center justify-between gap-2">
                                              <div className="truncate text-sm font-semibold text-foreground">{suggestion.label}</div>
                                              <div className="font-mono text-[11px] text-[hsl(var(--chat-muted,30_10%_55%))]">{suggestion.command}</div>
                                            </div>
                                            {suggestion.description ? (
                                              <div className="mt-0.5 truncate text-xs text-[hsl(var(--chat-muted,30_10%_55%))]/75">{suggestion.description}</div>
                                            ) : null}
                                          </div>
                                        </button>
                                      ))
                                    )}
                                  </div>
                          </>
                        )}
                          </div>
                        </>,
                        document.body
                      )
                    : null}

                  {!isMobilePlatform && suggestionsOpen && composerRect
                    ? createPortal(
                        <div
                          className="z-[1000] overflow-hidden rounded-2xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] shadow-[var(--chat-shadow-lg)]"
                  style={{
                    position: 'fixed',
                    left: Math.max(12, composerRect.left),
                    width: Math.min(composerRect.width, window.innerWidth - 24),
                    top: Math.max(
                      12,
                      composerRect.top - Math.max(160, Math.min(280, composerRect.top - 24)) - 8
                    ),
                  }}
                >
                  <div className="px-3 py-2 text-[10px] font-semibold text-[hsl(var(--chat-muted,30_10%_55%))]/70">
                    Tools
                  </div>
                  <div
                    className="overflow-auto"
                    style={{
                      maxHeight: Math.max(160, Math.min(280, composerRect.top - 24)),
                    }}
                  >
                    {mentionSuggestions.map((suggestion, idx) => (
                      <button
                        key={suggestion.key}
                        type="button"
                        onMouseDown={(e) => e.preventDefault()} // keep textarea focus
                        onClick={() => {
                          setMentionSelectedIndex(idx);
                          suggestion.onSelect();
                        }}
                        className={cn(
                          'flex w-full items-center gap-3 px-3 py-2 text-left transition-colors',
                          idx === mentionSelectedIndex
                            ? 'bg-[hsl(var(--chat-accent-soft,27_40%_94%))]'
                            : 'hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]'
                        )}
                      >
                        <div className="flex-shrink-0">
                          {suggestion.icon || (
                            <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))]">
                              <Terminal className="h-4 w-4" />
                            </span>
                          )}
                        </div>
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-2">
                            <span className="truncate text-[12px] font-semibold text-foreground">{suggestion.label}</span>
                            <span className="flex-shrink-0 font-mono text-[11px] text-[hsl(var(--chat-muted,30_10%_55%))]">
                              {suggestion.command}
                            </span>
                          </div>
                          {suggestion.description ? (
                            <div className="mt-0.5 truncate text-[11px] text-[hsl(var(--chat-muted,30_10%_55%))]/75">
                              {suggestion.description}
                            </div>
                          ) : null}
                        </div>
                      </button>
                    ))}
                  </div>
                  <div className="border-t border-[hsl(var(--chat-border,30_15%_90%))] px-3 py-2 text-[10px] text-[hsl(var(--chat-muted,30_10%_55%))]/60">
                    Use Up/Down to select, Enter to insert, Esc to close
                  </div>
                </div>,
                document.body
              )
            : null}

          <div
                    ref={composerRef}
                    className={cn(
                      "flex flex-col rounded-2xl border bg-[hsl(var(--chat-surface,0_0%_100%))] shadow-[var(--chat-shadow-lg)] transition-shadow focus-within:border-[hsl(var(--chat-accent,27_55%_63%))]/40 focus-within:shadow-[0_0_0_3px_hsl(27_55%_63%/0.08)]",
                      scheduleFlag
                        ? "border-[hsl(var(--chat-accent,27_55%_63%))]/50"
                        : "border-[hsl(var(--chat-border,30_15%_90%))]"
                    )}
                  >
                    {/* Schedule flag badge */}
                    {queuedChatRuns.length > 0 && onEditQueuedChatRun && onDeleteQueuedChatRun && onAdvanceQueuedChatRun ? (
                      <QueuedChatRunLane
                        runs={queuedChatRuns}
                        onEdit={onEditQueuedChatRun}
                        onDelete={onDeleteQueuedChatRun}
                        onAdvance={onAdvanceQueuedChatRun}
                      />
                    ) : null}
                    {scheduleFlag ? (
                      <div className="flex items-center gap-2 px-4 pt-3 pb-1">
                        <span className="inline-flex items-center gap-1.5 rounded-lg bg-[hsl(var(--chat-accent,27_55%_63%))]/10 px-2.5 py-1 text-xs font-medium text-[hsl(var(--chat-accent,27_55%_63%))]">
                          <Timer className="h-3 w-3" />
                          Schedule
                        </span>
                        <span className="text-[11px] text-[hsl(var(--chat-muted,30_10%_55%))]/60">
                          Describe what to schedule and the interval
                        </span>
                        <button
                          type="button"
                          onClick={() => onScheduleFlagChange?.(false)}
                          className="ml-auto inline-flex h-5 w-5 items-center justify-center rounded-md text-[hsl(var(--chat-muted,30_10%_55%))]/60 hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] hover:text-foreground transition-colors"
                          aria-label="Remove schedule flag"
                        >
                          <X className="h-3 w-3" />
                        </button>
                      </div>
                    ) : null}
                    <div className={cn("flex items-end gap-3 px-4", scheduleFlag || queuedChatRuns.length > 0 ? "pb-3 pt-1" : "py-3")}>
                    {canOpenTools ? (
                      <button
                        type="button"
                        onClick={() => {
                          if (toolsDrawerOpen) {
                            closeToolsDrawer();
                            return;
                          }
                          openToolsDrawer();
                        }}
                        className="inline-flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] text-[hsl(var(--chat-muted,30_10%_55%))] hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] hover:text-foreground transition-colors"
                        aria-label="Open tools"
                        title="Tools"
                      >
                        <Plus className="h-4 w-4" />
                      </button>
                    ) : null}
            <textarea
                      ref={composerTextareaRef}
                      value={input}
                      onChange={(e) => {
                        setInput(e.target.value);
                if (mentionDismissed) setMentionDismissed(false);
              }}
              onKeyDown={(e) => {
                if (suggestionsOpen) {
                  if (e.key === 'ArrowDown') {
                    e.preventDefault();
                    setMentionSelectedIndex((prev) => (prev + 1) % mentionSuggestions.length);
                    return;
                  }
                  if (e.key === 'ArrowUp') {
                    e.preventDefault();
                    setMentionSelectedIndex((prev) => (prev - 1 + mentionSuggestions.length) % mentionSuggestions.length);
                    return;
                  }
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault();
                    mentionSuggestions[mentionSelectedIndex]?.onSelect();
                    return;
                  }
                  if (e.key === 'Escape') {
                    e.preventDefault();
                    setMentionDismissed(true);
                    return;
                  }
                }

                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault();
                  submitComposerMessage();
                }
              }}
              rows={1}
              placeholder={scheduleFlag ? "e.g. Chase the team for missing invoices every month on the 1st..." : "Message Stimulir..."}
              className={cn("max-h-40 flex-1 resize-none overflow-y-auto bg-transparent py-1 text-[15px] leading-relaxed text-foreground outline-none placeholder:text-[hsl(var(--chat-muted,30_10%_55%))]/50", layoutStyle === 'floating' ? 'min-h-[80px]' : 'min-h-[40px]')}
              style={{ fontFamily: 'var(--font-sans)', height: layoutStyle === 'floating' ? '80px' : '40px' }}
            />
            <HoverTooltip
              content={scheduleFlag ? "Remove schedule" : "Schedule"}
              align="end"
              bubbleClassName="max-w-none whitespace-nowrap"
            >
              <button
                type="button"
                onClick={() => onScheduleFlagChange?.(!scheduleFlag)}
                aria-pressed={scheduleFlag}
                aria-label={scheduleFlag ? "Remove schedule flag" : "Add schedule flag"}
                className={cn(
                  'inline-flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-xl border transition-all',
                  scheduleFlag
                    ? 'border-[hsl(var(--chat-accent,27_55%_63%))]/40 bg-[hsl(var(--chat-accent,27_55%_63%))]/10 text-[hsl(var(--chat-accent,27_55%_63%))]'
                    : 'border-transparent bg-transparent text-[hsl(var(--chat-muted,30_10%_55%))]/50 hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] hover:text-[hsl(var(--chat-accent,27_55%_63%))]'
                )}
              >
                <Timer className="h-4 w-4" />
              </button>
            </HoverTooltip>
            <div className="relative">
              <button
                type="button"
                onClick={() => {
                  if (reasoningLongPressFiredRef.current) {
                    reasoningLongPressFiredRef.current = false;
                    return;
                  }
                  if (composerAction === 'stop') {
                    onStopStreaming?.();
                    return;
                  }
                  submitComposerMessage();
                }}
                onPointerDown={beginReasoningLongPress}
                onPointerUp={cancelReasoningLongPress}
                onPointerLeave={cancelReasoningLongPress}
                onPointerCancel={cancelReasoningLongPress}
                onContextMenu={(event) => {
                  if (!reasoningPickerSupported) return;
                  event.preventDefault();
                  cancelReasoningLongPress();
                  setReasoningPickerOpen(true);
                }}
                disabled={sendDisabled}
                aria-label={composerAction === 'stop' ? "Stop active chat run" : composerAction === 'queue' ? "Queue message" : `Send message (hold for reasoning effort, currently ${reasoningEffortLabel(reasoningEffort)})`}
                title={composerAction === 'stop' ? "Stop active run" : composerAction === 'queue' ? "Queue message" : `Send · Reasoning: ${reasoningEffortLabel(reasoningEffort)} (hold to change)`}
                className={cn(
                  'inline-flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-xl transition-all',
                  composerAction === 'stop'
                    ? 'border border-red-200 bg-red-50 text-red-600 hover:-translate-y-px hover:bg-red-100 disabled:cursor-not-allowed disabled:opacity-50'
                    : !sendDisabled
                    ? 'bg-[hsl(var(--chat-accent,27_55%_63%))] text-white shadow-[var(--chat-shadow-sm)] hover:shadow-[var(--chat-shadow-md)] hover:-translate-y-px active:translate-y-0'
                    : 'bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))]/40 cursor-not-allowed'
                )}
              >
                {isLoading && !isStreaming ? (
                  <div className="h-4 w-4 animate-spin rounded-full border-2 border-white/30 border-t-white" />
                ) : composerAction === 'stop' ? (
                  <StopCircle className="h-4 w-4" />
                ) : (
                  <Send className="h-4 w-4" />
                )}
              </button>
              {reasoningPickerSupported && reasoningPickerOpen ? (
                <div
                  ref={reasoningPickerRef}
                  role="menu"
                  aria-label="Reasoning effort"
                  className="absolute bottom-[calc(100%+8px)] right-0 z-40 w-56 overflow-hidden rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] shadow-[var(--chat-shadow-lg)]"
                >
                  <div className="border-b border-[hsl(var(--chat-border,30_15%_90%))] px-3 py-2 text-[10px] font-medium uppercase tracking-wider text-[hsl(var(--chat-muted,30_10%_55%))]">
                    Reasoning effort
                  </div>
                  <ul className="py-1">
                    {REASONING_EFFORT_OPTIONS.map((opt: ReasoningEffortOption) => {
                      const active = opt.value === reasoningEffort;
                      return (
                        <li key={opt.value}>
                          <button
                            type="button"
                            role="menuitemradio"
                            aria-checked={active}
                            onClick={() => {
                              onChangeReasoningEffort?.(opt.value);
                              setReasoningPickerOpen(false);
                            }}
                            className={cn(
                              'flex w-full items-start gap-2 px-3 py-2 text-left transition-colors',
                              active
                                ? 'bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))]'
                                : 'text-[hsl(var(--chat-foreground,30_15%_20%))] hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]/60'
                            )}
                          >
                            <span
                              className={cn(
                                'mt-1 inline-block h-1.5 w-1.5 flex-shrink-0 rounded-full',
                                active
                                  ? 'bg-[hsl(var(--chat-accent,27_55%_63%))]'
                                  : 'bg-[hsl(var(--chat-muted,30_10%_55%))]/30'
                              )}
                            />
                            <span className="flex flex-col gap-0.5">
                              <span className="text-xs font-medium">{opt.label}</span>
                              <span className="text-[11px] text-[hsl(var(--chat-muted,30_10%_55%))]">{opt.description}</span>
                            </span>
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                </div>
              ) : null}
            </div>
            </div>
          </div>
        </div>

        <input
          ref={attachmentCameraInputRef}
          type="file"
          accept="image/*"
          capture="environment"
          className="hidden"
          onChange={handleAttachmentInputChange}
        />
        <input
          ref={attachmentImageInputRef}
          type="file"
          accept="image/*,.heic,.heif"
          className="hidden"
          onChange={handleAttachmentInputChange}
        />
        <input
          ref={attachmentFileInputRef}
          type="file"
          accept=".pdf,.doc,.docx,.txt,.md,text/plain,text/markdown,application/pdf,application/msword,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
          className="hidden"
          onChange={handleAttachmentInputChange}
        />

        {/* Mobile: tools drawer triggered by + */}
        <AnimatePresence>
          {isMobilePlatform && toolsDrawerOpen ? (
            <>
              <motion.div
                key="tools-backdrop"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                className="fixed inset-0 z-[1000] bg-black/20"
                onClick={closeToolsDrawer}
              />
              <motion.div
                key="tools-drawer"
                initial={{ y: 40, opacity: 0 }}
                animate={{ y: 0, opacity: 1 }}
                exit={{ y: 40, opacity: 0 }}
                transition={{ type: 'spring', stiffness: 320, damping: 32 }}
                className="fixed inset-x-0 bottom-0 z-[1010] flex h-[min(52svh,460px)] flex-col overflow-hidden rounded-t-3xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] shadow-[var(--chat-shadow-lg)] pb-[calc(env(safe-area-inset-bottom)+12px)]"
              >
                <div className="px-4 pt-3 pb-2 border-b border-[hsl(var(--chat-border,30_15%_90%))]">
                  <div className="flex items-center justify-between gap-3">
                    <div className="min-w-0">
                      {toolsDrawerPanel === 'tasks' ? (
                        <>
                          <div className="flex items-center gap-2 text-sm font-bold text-foreground">
                            <button
                              type="button"
                              onClick={() => setToolsDrawerPanel('root')}
                              className="inline-flex h-8 w-8 items-center justify-center rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]"
                              aria-label="Back to tools"
                            >
                              <ChevronLeft className="h-4 w-4" />
                            </button>
                            <span>Tasks</span>
                          </div>
                          <div className="text-xs text-[hsl(var(--chat-muted,30_10%_55%))]/70">
                            Browse {taskPickerTransport} tasks from {taskPickerMonthLabel} and pin them into chat.
                          </div>
                        </>
                      ) : toolsDrawerPanel === 'workspaces' ? (
                        <>
                          <div className="flex items-center gap-2 text-sm font-bold text-foreground">
                            <button
                              type="button"
                              onClick={() => setToolsDrawerPanel('root')}
                              className="inline-flex h-8 w-8 items-center justify-center rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]"
                              aria-label="Back to tools"
                            >
                              <ChevronLeft className="h-4 w-4" />
                            </button>
                            <span>Workspace</span>
                          </div>
                          <div className="text-xs text-[hsl(var(--chat-muted,30_10%_55%))]/70">
                            Switch from {currentWorkspaceLabel} to another enabled workspace.
                          </div>
                        </>
                      ) : (
                        <>
                          <div className="text-sm font-bold text-foreground">Tools</div>
                          <div className="text-xs text-[hsl(var(--chat-muted,30_10%_55%))]/70">Type to filter, tap to insert. Attach photos, PDFs, and documents.</div>
                        </>
                      )}
                    </div>
                    <button
                      type="button"
                      onClick={closeToolsDrawer}
                      className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]"
                      aria-label="Close tools"
                    >
                      <X className="h-4 w-4" />
                    </button>
                  </div>
                  {toolsDrawerPanel === 'tasks' || toolsDrawerPanel === 'workspaces' ? null : (
                    <input
                      ref={toolsSearchRef}
                      value={toolsDrawerQuery}
                      onChange={(e) => setToolsDrawerQuery(e.target.value)}
                              placeholder="Search tools or context (e.g. task, workspace, developer, google, notion)"
                      className="mt-3 w-full rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-bg,30_25%_98%))] px-3 py-2 text-[16px] outline-none"
                    />
                  )}
                  </div>
                {toolsDrawerPanel === 'tasks' ? (
                  taskPickerBody
                ) : toolsDrawerPanel === 'workspaces' ? (
                  workspacePickerBody
                ) : (
                  <>
                    <div className="px-4 pb-2 border-b border-[hsl(var(--chat-border,30_15%_90%))]">
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => openAttachmentPicker('camera')}
                          disabled={!canAttachFiles || !cameraCaptureEnabled}
                          className="flex-1 rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-accent-soft,27_40%_94%))] px-3 py-2 text-[12px] font-semibold text-foreground disabled:cursor-not-allowed disabled:text-[hsl(var(--chat-muted,30_10%_55%))]/70"
                          title="Camera/Screenshot currently unavailable"
                        >
                          Camera
                        </button>
                        <button
                          type="button"
                          onClick={() => openAttachmentPicker('photos')}
                          disabled={!canAttachFiles}
                          className="flex-1 rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-accent-soft,27_40%_94%))] px-3 py-2 text-[12px] font-semibold text-foreground disabled:cursor-not-allowed disabled:text-[hsl(var(--chat-muted,30_10%_55%))]/70"
                          title={onAttachFile ? 'Select an image attachment' : 'Select a business profile before attaching files'}
                        >
                          Photos
                        </button>
                        <button
                          type="button"
                          onClick={() => openAttachmentPicker('files')}
                          disabled={!canAttachFiles}
                          className="flex-1 rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-accent-soft,27_40%_94%))] px-3 py-2 text-[12px] font-semibold text-foreground disabled:cursor-not-allowed disabled:text-[hsl(var(--chat-muted,30_10%_55%))]/70"
                          title={onAttachFile ? 'Select a PDF or document attachment' : 'Select a business profile before attaching files'}
                        >
                          {attachmentUploadBusy ? 'Processing...' : 'Files'}
                        </button>
                      </div>
                    </div>

                    <div className="min-h-0 flex-1 overflow-y-auto">
                      {showWorkspacePickerEntry ? (
                        <button
                          type="button"
                          onClick={() => setToolsDrawerPanel('workspaces')}
                          className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] transition-colors"
                        >
                          <div className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))]">
                            <BriefcaseBusiness className="h-4 w-4" />
                          </div>
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center justify-between gap-2">
                              <div className="truncate text-sm font-semibold text-foreground">Workspace</div>
                              <div className="text-[11px] text-[hsl(var(--chat-muted,30_10%_55%))]">
                                {workspaceChoices.length} available
                              </div>
                            </div>
                            <div className="mt-0.5 truncate text-xs text-[hsl(var(--chat-muted,30_10%_55%))]/75">
                              Switch from {currentWorkspaceLabel} to another enabled workspace.
                            </div>
                          </div>
                        </button>
                      ) : null}
                      {showTaskPickerEntry ? (
                        <button
                          type="button"
                          onClick={openTaskPicker}
                          className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] transition-colors"
                        >
                          <div className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))]">
                            <FileText className="h-4 w-4" />
                          </div>
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center justify-between gap-2">
                              <div className="truncate text-sm font-semibold text-foreground">Tasks</div>
                              <div className="text-[11px] text-[hsl(var(--chat-muted,30_10%_55%))]">
                                {runtimePinnedTaskIds.length > 0 ? `${runtimePinnedTaskIds.length} pinned` : taskPickerMonthLabel}
                              </div>
                            </div>
                            <div className="mt-0.5 truncate text-xs text-[hsl(var(--chat-muted,30_10%_55%))]/75">
                              Browse and multi-select {taskPickerTransport} tasks from {taskPickerMonthLabel}.
                            </div>
                          </div>
                        </button>
                      ) : null}
                      {toolsDrawerSuggestions.length === 0 && !showTaskPickerEntry && !showWorkspacePickerEntry ? (
                        <div className="px-4 py-6 text-sm text-[hsl(var(--chat-muted,30_10%_55%))]">No matching tools.</div>
                      ) : (
                        toolsDrawerSuggestions.map((suggestion: { key: string; label: string; command: string; description?: string; icon?: ReactNode; onSelect: () => void }) => (
                          <button
                            key={suggestion.key}
                            type="button"
                            onClick={() => {
                              suggestion.onSelect();
                              closeToolsDrawer();
                            }}
                            className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] transition-colors"
                          >
                            <div className="flex-shrink-0">{suggestion.icon}</div>
                            <div className="min-w-0 flex-1">
                              <div className="flex items-center justify-between gap-2">
                                <div className="truncate text-sm font-semibold text-foreground">{suggestion.label}</div>
                                <div className="font-mono text-[11px] text-[hsl(var(--chat-muted,30_10%_55%))]">{suggestion.command}</div>
                              </div>
                              {suggestion.description ? (
                                <div className="mt-0.5 truncate text-xs text-[hsl(var(--chat-muted,30_10%_55%))]/75">{suggestion.description}</div>
                              ) : null}
                            </div>
                          </button>
                        ))
                      )}
                    </div>
                  </>
                )}
              </motion.div>
            </>
          ) : null}
        </AnimatePresence>

      </div>
    </div>
  );
}

export interface ContextStudioProps {
  workspace: {
    scopeKey: string;
    title: string;
    subtitle?: string;
    leftControls?: React.ReactNode;
    centerControls?: React.ReactNode;
    rightControls?: React.ReactNode;
    trailingControls?: React.ReactNode;
    showPanelToggle?: boolean;
    onStartNewSession?: () => void;
    onExit?: () => void;
    headerDensity?: DesktopHeaderDensity;
    chromeVariant?: 'studio' | 'ops';
  };
  chat: {
    transport: 'finance' | 'engineering' | 'growth' | 'legal';
    sessionTopicId: string;
    sessionMetadata: Record<string, any>;
    autoResume?: boolean;
    sessionId?: string; // explicit load
    onSessionCreated?: (sessionId: string) => void;
    pinnedAttachments?: ChatAttachment[];
    systemPreamble?: string; // injected on first message when starting a session
    initialPrompt?: string; // prefill input (optionally auto-send)
    autoSendInitialPrompt?: boolean;
    autoStartVoiceOnMount?: boolean;
    onTaskPickerMonthChange?: (monthKey: string) => void;
    availableTools?: ContextStudioTool[];
    onInvokeTool?: (tool: ContextStudioTool, payload: { scopeKey: string; sessionId?: string; pinnedItems: ContextStudioPinnedItem[] }) => Promise<void>;
  };
  pinnedContext?: {
    items: ContextStudioPinnedItem[];
    onRemoveItem?: (id: string) => void;
    onClear?: () => void;
  };
  onPinArtifactToContext?: (artifact: ArtifactRecord) => void;
  inlineCards?: ReactNode;
  layout?: {
    variant: 'fullpage' | 'dock';
    defaultMode?: StudioMode;
    showHeader?: boolean;
  };
}

export function ContextStudio({
  workspace,
  chat,
  pinnedContext,
  onPinArtifactToContext,
  inlineCards,
  layout = { variant: 'fullpage', defaultMode: 'chat_only' },
}: ContextStudioProps) {
  const { user, session: authSession } = useAuth();
  const { activeProfile, emptyStatePrompts: apiEmptyStatePrompts = [] } = useBusiness();

  // Fallback suggested prompts shown before the backend returns workspace-specific ones
  // icon: lucide icon name (resolved in SuggestedPrompts)
  const FALLBACK_PROMPTS: Record<string, import('@/lib/api/ops-bootstrap').OpsEmptyStatePrompt[]> = {
    finance: [
      { key: 'reconcile', icon: 'receipt', label: 'Reconcile', prompt: 'Reconcile all transactions for this month and flag any discrepancies.',
        sub_prompts: ['Reconcile all transactions for this month', 'Flag unmatched bank transactions', 'Show reconciliation discrepancies', 'Auto-reconcile and generate a report'] },
      { key: 'chase', icon: 'send', label: 'Chase invoices', prompt: 'Show me all overdue invoices and draft a chase email for the oldest ones.',
        sub_prompts: ['Show all overdue invoices', 'Draft a chase email for the oldest invoice', 'Which clients owe the most?', 'Send reminders to all overdue clients'] },
      { key: 'pl', icon: 'trending-up', label: 'Financials', prompt: 'Generate a profit and loss summary for this month.',
        sub_prompts: ['Generate a P&L for this month', 'Compare revenue vs last month', 'What are my biggest expenses?', 'Show cash flow this quarter'] },
      { key: 'review', icon: 'search', label: 'Review', prompt: 'Show me uncategorised transactions that need review.',
        sub_prompts: ['Show uncategorised transactions', 'Review transactions over £1,000', 'Flag duplicate entries', 'Summarise card spend by category'] },
    ],
    engineering: [
      { key: 'prs', icon: 'git-pull-request', label: 'Pull requests', prompt: 'Summarise all open pull requests and flag anything blocked or stale.',
        sub_prompts: ['Summarise open pull requests', 'Which PRs are blocked or stale?', 'Show PRs waiting for review', 'List merged PRs this week'] },
      { key: 'triage', icon: 'triangle-alert', label: 'Triage issues', prompt: 'Triage the latest open issues and suggest priorities.',
        sub_prompts: ['Triage the latest open issues', 'What should we fix first?', 'Group issues by severity', 'Show unassigned bugs'] },
      { key: 'deploy', icon: 'rocket', label: 'Deploy status', prompt: 'What is the current deploy status and are there any failing checks?',
        sub_prompts: ['What is the current deploy status?', 'Are there any failing CI checks?', 'Show recent deployment history', 'What changed in the last release?'] },
      { key: 'standup', icon: 'clipboard-list', label: 'Standup', prompt: 'Generate a standup summary from recent activity.',
        sub_prompts: ['Generate today\'s standup summary', 'What did the team ship this week?', 'List blockers across all projects', 'Draft sprint retrospective notes'] },
    ],
    growth: [
      { key: 'pipeline', icon: 'kanban', label: 'Pipeline', prompt: 'Give me a summary of where leads are in the pipeline and what needs action.',
        sub_prompts: ['Summarise the current pipeline', 'Which deals need follow-up?', 'Show leads stuck for 7+ days', 'What moved stages this week?'] },
      { key: 'signals', icon: 'zap', label: 'Signals', prompt: 'What are the strongest growth signals from the last 7 days?',
        sub_prompts: ['Show growth signals from the last 7 days', 'Which leads showed buying intent?', 'Surface high-fit accounts to target', 'What content is driving engagement?'] },
      { key: 'outreach', icon: 'mail', label: 'Outreach', prompt: 'Draft outreach messages for the top 3 uncontacted leads.',
        sub_prompts: ['Draft outreach for the top 3 leads', 'Write a follow-up for a cold lead', 'Generate a re-engagement sequence', 'Personalise outreach using company data'] },
      { key: 'revenue', icon: 'trending-up', label: 'Revenue', prompt: 'Summarise revenue and MRR movement this month.',
        sub_prompts: ['Summarise MRR this month', 'Show churn and expansion revenue', 'Which accounts are at risk?', 'Forecast next month\'s revenue'] },
    ],
  };

  // Use fallbacks until BE returns prompts with sub_prompts + icons
  const emptyStatePrompts =
    apiEmptyStatePrompts.some((p) => p.sub_prompts && p.sub_prompts.length > 0)
      ? apiEmptyStatePrompts
      : (FALLBACK_PROMPTS[chat.transport] ?? []);
  const location = useLocation();
  const navigate = useNavigate();
  const { addToast } = useToast();
  const { prompt, alert, confirm, select: selectDialog } = useAppDialog();
  const [input, setInput] = useState(chat.initialPrompt || '');
  const [scheduleFlag, setScheduleFlag] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const { effort: reasoningEffort, setEffort: setReasoningEffort } = useReasoningEffort();
  const describeContextStudioError = useCallback((value: unknown, fallback: string): string => {
    if (typeof value === 'string') {
      const trimmed = value.trim();
      return trimmed || fallback;
    }
    if (value && typeof value === 'object') {
      const nestedMessage = (value as { message?: unknown }).message;
      if (typeof nestedMessage === 'string' && nestedMessage.trim()) {
        return nestedMessage.trim();
      }
      const nestedError = (value as { error?: unknown }).error;
      if (typeof nestedError === 'string' && nestedError.trim()) {
        return nestedError.trim();
      }
      try {
        const serialized = JSON.stringify(value);
        if (serialized && serialized !== '{}') return serialized;
      } catch {
        return fallback;
      }
    }
    return fallback;
  }, []);
  const [attachmentUploadBusy, setAttachmentUploadBusy] = useState(false);
  const [chatInputRequests, setChatInputRequests] = useState<ChatAgentInputRequest[]>([]);
  const [chatInputLoading, setChatInputLoading] = useState(false);
  const seededOnceRef = useRef(false);
  const [lastParsedMessageIds, setLastParsedMessageIds] = useState<Set<string>>(new Set());
  const [artifactMenuOpen, setArtifactMenuOpen] = useState(false);
  const [activeTool, setActiveTool] = useState<ContextStudioTool | null>(null);
  const artifactMenuRef = useRef<HTMLDivElement | null>(null);
  const endRef = useRef<HTMLDivElement | null>(null);
  const clientPlatform = useMemo<'desktop' | 'web' | 'mobile'>(() => {
    return detectLocalRuntimeClientPlatform();
  }, []);
  const isMobilePlatform = clientPlatform === 'mobile';
  const showHeader = layout.showHeader ?? true;
  const localModeAllowed = clientPlatform === 'desktop';
  const [executionTarget, setExecutionTarget] = useState<'cloud' | 'local_project'>(() => readDeveloperWorkerPrefs().executionTarget);
  const [permissionProfile, setPermissionProfile] = useState<'default' | 'full'>(() => readDeveloperWorkerPrefs().permissionProfile);
  const chatInputContinuityKey = useMemo(() => {
    const businessProfileId =
      resolveContextStudioBusinessProfileId({
        metadata: chat.sessionMetadata,
        activeProfileId: activeProfile?.id,
        sessionId: chat.sessionId,
      }) || 'no-profile';
    return `stimulir_overlay:context-studio-tools:${chat.transport}:${businessProfileId}:${workspace.scopeKey}:${location.pathname}`;
  }, [activeProfile?.id, chat.sessionId, chat.sessionMetadata, chat.transport, location.pathname, workspace.scopeKey]);
  const [workspacePath, setWorkspacePath] = useState(() => readDeveloperWorkerPrefs().workspacePath);
  const [runtimePinnedItems, setRuntimePinnedItems] = useState<ContextStudioPinnedItem[]>(() => {
    return getStoredRuntimePins(workspace.scopeKey).items;
  });
  const [runtimePinnedAttachments, setRuntimePinnedAttachments] = useState<ChatAttachment[]>(() => {
    return getStoredRuntimePins(workspace.scopeKey).attachments;
  });
  const streamingArtifactsRef = useRef<Record<string, ParsedArtifactPayload>>({});
  const streamingArtifactIdsRef = useRef<Record<string, string>>({});
  const completedExtAppArtifactKeysRef = useRef<Set<string>>(new Set());
  const artifactSessionScopeRef = useRef<string>('');
  const activeChatSessionIdRef = useRef<string>('');
  const voiceAutoStartAttemptedRef = useRef(false);
  const voiceArtifactHashesRef = useRef<Record<string, string>>({});
  const voiceSessionIdRef = useRef('');
  const voiceConversationActiveRef = useRef(false);
  const inlineCardsContainerRef = useRef<HTMLDivElement | null>(null);
  const tutorSurfaceContainerRef = useRef<HTMLDivElement | null>(null);
  const setupTutorContextSyncTimeoutRef = useRef<number | null>(null);
  const setupTutorContextSyncSignatureRef = useRef('');
  const [voiceAgentState, setVoiceAgentState] = useState<VoiceSessionState>(EMPTY_VOICE_SESSION_STATE);
  const [voiceConfirming, setVoiceConfirming] = useState(false);

  const {
    mode,
    platformModelMode,
    splitRatio,
    openArtifactId,
    pinnedTrayCollapsed,
    setSplitRatio,
    setMode,
    setPinnedTrayCollapsed,
    upsertArtifact,
    clearArtifactsForScope,
    openArtifact,
    closeArtifact,
    getArtifactsForScope,
    getOpenArtifactForScope,
  } = useContextStudioStore();

  const scopeKey = workspace.scopeKey;

  // Persist runtime pinned items when they change
  useEffect(() => {
    saveStoredRuntimePins(scopeKey, runtimePinnedItems, runtimePinnedAttachments);
  }, [scopeKey, runtimePinnedItems, runtimePinnedAttachments]);

  const artifactsRaw = getArtifactsForScope(scopeKey);
  const artifacts = useMemo(() => getDisplayArtifacts(artifactsRaw), [artifactsRaw]);
  const openArtifactRecordRaw = getOpenArtifactForScope(scopeKey);
  const openArtifactRecord = useMemo(() => {
    if (!openArtifactId) return null;
    return artifacts.find((artifact) => artifact.id === openArtifactId) || openArtifactRecordRaw;
  }, [artifacts, openArtifactId, openArtifactRecordRaw]);
  const userInitials = useMemo(() => initialsFromUser(user), [user]);
  const developerWorkerAttached = runtimePinnedItems.some((item) => item.id === DEV_WORKER_PIN_ID);
  const publishBusinessProfileId = useMemo(
    () =>
      resolveContextStudioBusinessProfileId({
        metadata: chat.sessionMetadata,
        activeProfileId: activeProfile?.id,
        sessionId: chat.sessionId,
      }),
    [activeProfile?.id, chat.sessionId, chat.sessionMetadata]
  );
  useTutorCompletion(publishBusinessProfileId || null);
  const {
    data: aiAccessData,
    loading: aiAccessLoading,
    availableWorkspaceDomains,
    getWorkspace,
    getFeature,
  } = useBusinessAiAccess({
    businessProfileId: publishBusinessProfileId || null,
    enabled: Boolean(publishBusinessProfileId),
  });
  useEffect(() => {
    if (localModeAllowed) return;
    setExecutionTarget('cloud');
    setPermissionProfile('default');
    setWorkspacePath('/workspace');
  }, [localModeAllowed]);

  useEffect(() => {
    if (!localModeAllowed) return;
    void hydrateDesktopLocalRuntimePrefs().then((prefs) => {
      if (!prefs) return;
      setExecutionTarget(prefs.executionTarget);
      setPermissionProfile(prefs.permissionProfile);
      setWorkspacePath(prefs.workspacePath);
    });
  }, [localModeAllowed]);

  const getAiFeatureControlState = useCallback(
    (
      featureKey: string
    ): { visible: boolean; enabled: boolean; preview: boolean; disabledReason?: string } => {
      // Fail open until access payload is loaded so UX does not flash-disable.
      if (!publishBusinessProfileId || !aiAccessData) {
        return { visible: true, enabled: true, preview: false };
      }
      const row = getFeature(featureKey);
      if (!row) return { visible: false, enabled: false, preview: false };
      if (row.is_preview) {
        return { visible: true, enabled: true, preview: true };
      }
      if (row.accessible) {
        return { visible: true, enabled: true, preview: false };
      }
      return { visible: false, enabled: false, preview: false };
    },
    [aiAccessData, getFeature, publishBusinessProfileId]
  );
  const voiceModeFeature = getFeature('voice_mode');
  const voiceModeConfigured = Boolean(voiceModeFeature?.business_enabled || voiceModeFeature?.accessible);
  const voiceModeAccessPending = Boolean(publishBusinessProfileId) && !voiceModeFeature && aiAccessLoading;
  const voiceModeVisible =
    clientPlatform !== 'mobile' &&
    Boolean(publishBusinessProfileId) &&
    (voiceModeConfigured || voiceModeAccessPending);
  const voiceModePreview = Boolean(voiceModeFeature?.is_preview);
  const tutorModeFeature = getFeature('tutor_mode');
  const tutorModePlatformEnabled = Boolean(tutorModeFeature?.accessible);
  const [tutorModeLocalPref, setTutorModeLocalPref] = useState<boolean>(() =>
    readTutorModePreference(publishBusinessProfileId || null),
  );
  const tutorModeEnabled = tutorModePlatformEnabled && tutorModeLocalPref;
  const setTutorModeEnabled = setTutorModeLocalPref;

  useEffect(() => {
    setTutorModeEnabled(readTutorModePreference(publishBusinessProfileId || null));
  }, [publishBusinessProfileId]);

  useEffect(() => {
    if (typeof window === 'undefined') return undefined;
    const handleTutorModePreferenceChange = (event: Event) => {
      const detail = (event as CustomEvent<{ businessProfileId?: string; enabled?: boolean }>).detail;
      const changedProfileId = String(detail?.businessProfileId || '').trim();
      const activeBusinessProfileId = String(publishBusinessProfileId || '').trim();
      if (!activeBusinessProfileId || (changedProfileId && changedProfileId !== activeBusinessProfileId)) {
        return;
      }
      setTutorModeEnabled(readTutorModePreference(activeBusinessProfileId));
    };
    window.addEventListener(TUTOR_MODE_PREFERENCE_EVENT, handleTutorModePreferenceChange as EventListener);
    return () => {
      window.removeEventListener(TUTOR_MODE_PREFERENCE_EVENT, handleTutorModePreferenceChange as EventListener);
    };
  }, [publishBusinessProfileId]);
  const artifactDownloadActions = useMemo<ArtifactDownloadActions>(() => {
    const docx = getAiFeatureControlState('artifact_download_docx');
    const pdf = getAiFeatureControlState('artifact_download_pdf');
    return {
      docx: {
        visible: docx.visible,
        enabled: docx.enabled,
        preview: docx.preview,
        disabledReason: docx.disabledReason,
      },
      pdf: {
        visible: pdf.visible,
        enabled: pdf.enabled,
        preview: pdf.preview,
        disabledReason: pdf.disabledReason,
      },
    };
  }, [getAiFeatureControlState]);
  const sessionMetadataWithPlatformMode = useMemo(
    () => ({
      ...chat.sessionMetadata,
      platformModelMode,
      tutorModeEnabled,
    }),
    [chat.sessionMetadata, platformModelMode, tutorModeEnabled]
  );
  const buildSessionContext = useCallback(
    (): { topicId: string; metadata: Record<string, any> } => ({
      topicId: chat.sessionTopicId,
      metadata: {
        ...sessionMetadataWithPlatformMode,
        topicId: chat.sessionTopicId,
        scopeKey,
      },
    }),
    [chat.sessionTopicId, scopeKey, sessionMetadataWithPlatformMode]
  );
  const publishDomain = useMemo<OpsDomainTag>(() => {
    const explicit = String(chat.sessionMetadata?.domain || '').trim().toLowerCase();
    if (explicit === 'finance_ops' || explicit === 'growth_ops' || explicit === 'engineering_ops' || explicit === 'legal_ops') {
      return explicit as OpsDomainTag;
    }
    if (chat.transport === 'growth') return 'growth_ops';
    if (chat.transport === 'engineering') return 'engineering_ops';
    if (chat.transport === 'legal') return 'legal_ops';
    return 'finance_ops';
  }, [chat.sessionMetadata?.domain, chat.transport]);
  const voiceOpsDomain = useMemo<'finance' | 'growth' | 'engineering' | 'legal'>(() => {
    if (publishDomain === 'growth_ops') return 'growth';
    if (publishDomain === 'engineering_ops') return 'engineering';
    if (publishDomain === 'legal_ops') return 'legal';
    return 'finance';
  }, [publishDomain]);
  const pendingGoogleWorkspacePublishRef = useRef<PendingGoogleWorkspacePublish | null>(
    readPendingGoogleWorkspacePublish()
  );
  const googleWorkspaceResumeInFlightRef = useRef(false);
  const setPendingGoogleWorkspacePublish = useCallback((intent: PendingGoogleWorkspacePublish | null) => {
    pendingGoogleWorkspacePublishRef.current = intent;
    writePendingGoogleWorkspacePublish(intent);
  }, []);
  const openPublishedGoogleUrl = useCallback((url?: string | null, popup?: Window | null): boolean => {
    const targetUrl = String(url || '').trim();
    if (!targetUrl || typeof window === 'undefined') {
      closePendingPublishedGoogleWindow(popup);
      return false;
    }
    if (popup && !popup.closed) {
      try {
        popup.location.replace(targetUrl);
        popup.focus();
        return true;
      } catch {
        closePendingPublishedGoogleWindow(popup);
      }
    }
    const opened = window.open(targetUrl, '_blank', 'noopener,noreferrer');
    if (!opened) {
      window.location.assign(targetUrl);
    }
    return true;
  }, []);
  const startGoogleWorkspaceOAuth = useCallback(async (reason: string): Promise<boolean> => {
    if (!publishBusinessProfileId) return false;
    const approved = await confirm({
      title: 'Connect Google Workspace',
      message: reason,
      confirmText: 'Continue',
      cancelText: 'Cancel',
    });
    if (!approved) {
      setPendingGoogleWorkspacePublish(null);
      return false;
    }

    const currentPath =
      typeof window === 'undefined'
        ? `${location.pathname}${location.search}${location.hash}`
        : `${window.location.pathname}${window.location.search}${window.location.hash}`;
    storeReturnTo(currentPath);

    const response = await connectIntegrationViaCapability({
      provider: 'google_workspace',
      businessProfileId: publishBusinessProfileId,
      opsDomain: voiceOpsDomain,
    });
    const authUrl = String(response.authUrl || '').trim();
    if (!authUrl) {
      setPendingGoogleWorkspacePublish(null);
      throw new Error('No Google Workspace OAuth URL was returned.');
    }

    if (typeof window === 'undefined') return false;
    const popup = window.open(authUrl, '_blank', 'popup=yes,width=720,height=840');
    if (!popup) {
      window.location.assign(authUrl);
      return false;
    }
    addToast('Continue Google Workspace OAuth in the new window. We will finish the export automatically after reconnect.', 'info');
    return false;
  }, [
    addToast,
    confirm,
    location.hash,
    location.pathname,
    location.search,
    publishBusinessProfileId,
    setPendingGoogleWorkspacePublish,
    voiceOpsDomain,
  ]);
  const attemptGoogleWorkspaceArtifactPublish = useCallback(async (
    intent: PendingGoogleWorkspacePublish,
    options?: { allowOAuthStart?: boolean; fromOAuthResume?: boolean },
  ): Promise<boolean> => {
    const publishPopup =
      options?.fromOAuthResume
        ? null
        : openPendingPublishedGoogleWindow(intent.actionId === 'google_sheets' ? 'sheet' : 'doc');
    try {
      const businessProfileId = String(intent.businessProfileId || '').trim();
      if (!businessProfileId) {
        if (publishPopup && !publishPopup.closed) {
          try {
            publishPopup.close();
        } catch {
          // ignore
        }
      }
        await alert({
          title: 'Missing business profile',
          message: 'Select a business profile before publishing artifacts.',
          confirmText: 'OK',
        });
        setPendingGoogleWorkspacePublish(null);
        return false;
      }

      if (intent.actionId === 'google_sheets' && !artifactSupportsGoogleSheetsExport(intent.artifact)) {
        if (publishPopup && !publishPopup.closed) {
          try {
            publishPopup.close();
          } catch {
            // ignore
          }
        }
        await alert({
          title: 'Spreadsheet required',
          message: 'Google Sheets export only works for spreadsheet artifacts.',
          confirmText: 'OK',
        });
        setPendingGoogleWorkspacePublish(null);
        return false;
      }

      const status = await googleWorkspaceApi.status(businessProfileId);
      const connection = describeGoogleWorkspaceConnection(status);
      const docsExportNeedsReconnect = intent.actionId === 'google_docs' && status.docs_export_ready === false;
      const docsExportReason = docsExportNeedsReconnect
        ? (
            String(status.connected_email || '').trim()
              ? `Connected as ${String(status.connected_email || '').trim()}, but Google Docs export needs Google Drive import access. Reconnect once to continue exporting structured Google Docs.`
              : 'Google Docs export needs Google Drive import access. Reconnect once to continue exporting structured Google Docs.'
          )
        : connection.detail;
      if (!status.ready || docsExportNeedsReconnect) {
        if (!options?.allowOAuthStart) {
          if (publishPopup && !publishPopup.closed) {
            try {
              publishPopup.close();
            } catch {
              // ignore
            }
          }
          await alert({
            title: 'Google Workspace still needs access',
            message: docsExportReason,
            confirmText: 'OK',
          });
          setPendingGoogleWorkspacePublish(null);
          return false;
        }

        setPendingGoogleWorkspacePublish(intent);
        if (publishPopup && !publishPopup.closed) {
          try {
            publishPopup.close();
          } catch {
            // ignore
          }
        }
        return startGoogleWorkspaceOAuth(docsExportReason);
      }

      setPendingGoogleWorkspacePublish(null);

      if (options?.fromOAuthResume) {
        addToast('Google Workspace reconnected. Finishing export…', 'info');
      }

      if (intent.actionId === 'google_docs') {
        const res = await googleWorkspaceApi.publishDoc({
          business_profile_id: businessProfileId,
          domain: publishDomain,
          artifact_title: intent.artifact.title,
          artifact_type: intent.artifact.type,
          artifact_content: intent.artifact.content,
          artifact_rendered_html: intent.renderSnapshot?.html,
          artifact_rendered_text: intent.renderSnapshot?.text,
        });
        if (!res?.success) {
          if (publishPopup && !publishPopup.closed) {
            try {
              publishPopup.close();
            } catch {
              // ignore
            }
          }
          throw new Error(extractApiErrorDetail(res, 'Unable to export artifact to Google Docs'));
        }
        if (!openPublishedGoogleUrl(res.url, publishPopup)) {
          throw new Error('Google Docs export finished but did not return a document URL.');
        }
        addToast('Artifact exported to Google Docs', 'success');
        return true;
      }

      const res = await googleWorkspaceApi.publishSheet({
        business_profile_id: businessProfileId,
        domain: publishDomain,
        artifact_title: intent.artifact.title,
        artifact_type: intent.artifact.type,
        artifact_content: intent.artifact.content,
        artifact_rendered_html: intent.renderSnapshot?.html,
        artifact_rendered_text: intent.renderSnapshot?.text,
      });
      if (!res?.success) {
        if (publishPopup && !publishPopup.closed) {
          try {
            publishPopup.close();
          } catch {
            // ignore
          }
        }
        throw new Error(extractApiErrorDetail(res, 'Unable to export artifact to Google Sheets'));
      }
      if (!openPublishedGoogleUrl(res.url, publishPopup)) {
        throw new Error('Google Sheets export finished but did not return a spreadsheet URL.');
      }
      addToast('Artifact exported to Google Sheets', 'success');
      return true;
    } catch (error) {
      if (publishPopup && !publishPopup.closed) {
        try {
          publishPopup.close();
        } catch {
          // ignore
        }
      }
      throw error;
    }
  }, [
    addToast,
    alert,
    openPublishedGoogleUrl,
    publishDomain,
    setPendingGoogleWorkspacePublish,
    startGoogleWorkspaceOAuth,
  ]);
  const artifactPublishActions = useMemo<ArtifactPublishAction[]>(() => {
    const actions: ArtifactPublishAction[] = [];
    const notion = getAiFeatureControlState('artifact_publish_notion');
    const email = getAiFeatureControlState('artifact_publish_email');
    const googleDocs = getAiFeatureControlState('artifact_publish_google_docs');
    const googleSheets = getAiFeatureControlState('artifact_publish_google_sheets');

    if (notion.visible) {
      actions.push({
        id: 'notion',
        label: 'Publish to Notion',
        description: 'Write artifact into your configured Notion destination',
        enabled: notion.enabled,
        preview: notion.preview,
        disabledReason: notion.disabledReason,
      });
    }

    if (email.visible) {
      actions.push({
        id: 'email',
        label: 'Send via Email',
        description: 'Send artifact content by email',
        enabled: email.enabled,
        preview: email.preview,
        disabledReason: email.disabledReason,
      });
    }

    if (googleDocs.visible) {
      actions.push({
        id: 'google_docs',
        label: 'Export to Google Docs',
        description: 'Create a Google Doc from this artifact',
        enabled: googleDocs.enabled,
        preview: googleDocs.preview,
        disabledReason: googleDocs.disabledReason,
        supportsArtifact: artifactSupportsGoogleDocsExport,
      });
    }

    if (googleSheets.visible) {
      actions.push({
        id: 'google_sheets',
        label: 'Export to Google Sheets',
        description: 'Create a Google Sheet from spreadsheet artifacts',
        enabled: googleSheets.enabled,
        preview: googleSheets.preview,
        disabledReason: googleSheets.disabledReason,
        supportsArtifact: artifactSupportsGoogleSheetsExport,
      });
    }

    if (onPinArtifactToContext) {
      actions.push({
        id: 'context',
        label: 'Pin to Context',
        description: 'Attach artifact back into this chat context',
        enabled: true,
      });
    }
    return actions;
  }, [getAiFeatureControlState, onPinArtifactToContext]);
  useEffect(() => {
    const processOAuthEvent = async (payload: OAuthEventPayload | null) => {
      if (!payload || !isFreshOAuthEvent(payload)) return;
      if (String(payload.provider || '').trim() !== 'google_workspace') return;

      const pending = pendingGoogleWorkspacePublishRef.current || readPendingGoogleWorkspacePublish();
      if (!pending) return;
      if (String(payload.business_profile_id || '').trim() !== String(pending.businessProfileId || '').trim()) return;

      if (payload.type === 'MCP_OAUTH_ERROR' || payload.type === 'OAUTH_ERROR') {
        setPendingGoogleWorkspacePublish(null);
        addToast(String(payload.error || 'Google Workspace OAuth failed'), 'error');
        return;
      }

      if (payload.type !== 'MCP_OAUTH_SUCCESS' && payload.type !== 'OAUTH_SUCCESS') return;
      if (googleWorkspaceResumeInFlightRef.current) return;

      googleWorkspaceResumeInFlightRef.current = true;
      try {
        await attemptGoogleWorkspaceArtifactPublish(pending, {
          allowOAuthStart: false,
          fromOAuthResume: true,
        });
      } catch (error) {
        const detail = extractApiErrorDetail(error, 'Unable to finish Google Workspace export');
        await alert({
          title: 'Publish failed',
          message: detail,
          confirmText: 'OK',
        });
        addToast(detail, 'error');
      } finally {
        googleWorkspaceResumeInFlightRef.current = false;
      }
    };

    void processOAuthEvent(readLatestOAuthEvent());

    const onStorage = (event: StorageEvent) => {
      if (event.key !== OAUTH_EVENT_KEY) return;
      void processOAuthEvent(readOAuthEvent(event.newValue));
    };

    const onMessage = (event: MessageEvent) => {
      if (event.origin !== window.location.origin) return;
      const data = event.data || {};
      const type = String(data.type || '').trim();
      if (
        type !== 'OAUTH_SUCCESS' &&
        type !== 'OAUTH_ERROR' &&
        type !== 'MCP_OAUTH_SUCCESS' &&
        type !== 'MCP_OAUTH_ERROR' &&
        type !== 'ENGINEERING_OAUTH_SUCCESS' &&
        type !== 'ENGINEERING_OAUTH_ERROR'
      ) {
        return;
      }

      const normalizedType: OAuthEventPayload['type'] =
        type === 'ENGINEERING_OAUTH_SUCCESS'
          ? 'MCP_OAUTH_SUCCESS'
          : type === 'ENGINEERING_OAUTH_ERROR'
            ? 'MCP_OAUTH_ERROR'
            : (type as OAuthEventPayload['type']);

      void processOAuthEvent({
        type: normalizedType,
        event_id: String(data.event_id || `ctx-google-${Date.now()}-${Math.random()}`),
        emitted_at: new Date().toISOString(),
        source: data.source,
        provider: data.provider,
        connection_id: data.connectionId || data.connection_id,
        business_profile_id: data.businessProfileId || data.business_profile_id,
        return_to: data.returnTo || data.return_to,
        pending_id: data.pendingId || data.pending_id,
        error: data.error,
      });
    };

    window.addEventListener('storage', onStorage);
    window.addEventListener('message', onMessage);
    return () => {
      window.removeEventListener('storage', onStorage);
      window.removeEventListener('message', onMessage);
    };
  }, [addToast, alert, attemptGoogleWorkspaceArtifactPublish, setPendingGoogleWorkspacePublish]);

  const handleArtifactPublishAction = useCallback(
    async (
      artifact: ArtifactRecord,
      actionId: string,
      renderSnapshot?: ArtifactRenderSnapshot
    ): Promise<boolean> => {
      try {
        if (actionId === 'context') {
          if (!onPinArtifactToContext) return false;
          onPinArtifactToContext(artifact);
          addToast('Artifact pinned to context', 'success', 1800);
          return true;
        }

        if (!publishBusinessProfileId) {
          await alert({
            title: 'Missing business profile',
            message: 'Select a business profile before publishing artifacts.',
            confirmText: 'OK',
          });
          return false;
        }

        if (actionId === 'notion') {
          const isDestinationIssue = (message: string): boolean =>
            /no default notion destination configured/i.test(message) ||
            /object_not_found/i.test(message) ||
            /not found/i.test(message) ||
            /does not have access/i.test(message) ||
            /forbidden/i.test(message);

          const pickAndSetNotionDestination = async (reason?: string): Promise<boolean> => {
            const destinationQuery = await prompt({
              title: 'Set Notion Destination',
              message: reason
                ? reason
                : 'Enter a page/database name (or teamspace keyword) to search in Notion. Use "recent" to browse recently edited items.',
              inputLabel: 'Search',
              placeholder: 'e.g. Finance Teamspace, Month-End Close, recent',
              defaultValue: 'recent',
              confirmText: 'Search',
              cancelText: 'Cancel',
            });
            if (!destinationQuery) return false;

            const normalizedQuery = destinationQuery.trim().toLowerCase() === 'recent'
              ? ''
              : destinationQuery.trim();
            const search = await notionToolsApi.searchDestinations({
              business_profile_id: publishBusinessProfileId,
              query: normalizedQuery,
            });
            const options: NotionTarget[] = (search.results || []).slice(0, 8);
            if (!options.length) {
              await alert({
                title: 'No Notion destinations found',
                message: 'No page/database results were found. Try another query or use "recent".',
                confirmText: 'OK',
              });
              return false;
            }

            const pickedValue = await selectDialog({
              title: 'Choose Destination',
              message: 'Select one destination:',
              inputLabel: 'Destinations',
              options: options.map((item, idx) => {
                const title = String(item.title || 'Untitled').trim() || 'Untitled';
                return {
                  value: String(idx),
                  label: `${title} (${item.object})`,
                  description: formatNotionTargetScope(item),
                };
              }),
              confirmText: 'Set',
              cancelText: 'Cancel',
            });
            if (pickedValue == null) return false;
            const pickedIndex = Number.parseInt(String(pickedValue), 10);
            if (!Number.isFinite(pickedIndex) || pickedIndex < 0 || pickedIndex >= options.length) return false;

            const setRes = await notionToolsApi.setDefaultDestination({
              business_profile_id: publishBusinessProfileId,
              domain: publishDomain,
              target: options[pickedIndex],
            });

            if (!setRes?.success) {
              throw new Error('Unable to save Notion default destination. Please retry.');
            }

            if (!setRes?.defaults_by_domain?.[publishDomain]) {
              // Safety fallback: if the immediate response does not include the saved default,
              // try one capabilities read before failing.
              const capabilities = await notionToolsApi.capabilities(publishBusinessProfileId).catch(() => null);
              if (!capabilities?.defaults_by_domain?.[publishDomain]) {
                throw new Error('Unable to save Notion default destination. Please retry.');
              }
            }
            return true;
          };

          const publishPayload = {
            business_profile_id: publishBusinessProfileId,
            domain: publishDomain,
            artifact_title: artifact.title,
            artifact_type: artifact.type,
            artifact_content: artifact.content,
            artifact_rendered_html: renderSnapshot?.html,
            artifact_rendered_text: renderSnapshot?.text,
          } as const;

          const capabilities = await notionToolsApi.capabilities(publishBusinessProfileId).catch(() => null);
          if (!capabilities?.defaults_by_domain?.[publishDomain]) {
            const selected = await pickAndSetNotionDestination(
              'No default destination is set for this workspace. Search and choose where artifacts should be published.'
            );
            if (!selected) return false;
          }

          let res;
          try {
            res = await notionToolsApi.publishArtifact(publishPayload);
          } catch (err: any) {
            const failure = extractApiErrorDetail(err, 'Unable to publish artifact to Notion');
            if (isDestinationIssue(failure)) {
              const selected = await pickAndSetNotionDestination(
                'The current Notion destination is missing or inaccessible. Select a new destination and retry.'
              );
              if (!selected) return false;
              res = await notionToolsApi.publishArtifact(publishPayload);
            } else {
              throw err;
            }
          }

          if (!res?.success) {
            const failure = extractApiErrorDetail(res, 'Unable to publish artifact to Notion');
            if (isDestinationIssue(failure)) {
              const selected = await pickAndSetNotionDestination(
                'The current Notion destination is missing or inaccessible. Select a new destination and retry.'
              );
              if (!selected) return false;
              res = await notionToolsApi.publishArtifact(publishPayload);
            }
          }
          if (!res?.success) {
            throw new Error(extractApiErrorDetail(res, 'Unable to publish artifact to Notion'));
          }
          addToast(res.message || 'Artifact published to Notion', 'success');
          return true;
        }

        if (actionId === 'email') {
          // Pin the artifact as context and seed the input with a send prompt.
          // The LLM activates the send_via_email skill and produces a tool_intent
          // which renders as an ext-app confirmation card with editable fields.
          const pinId = `artifact-email:${artifact.id}`;
          const isGrid = artifact.type === GRID_ARTIFACT_MIME || artifact.type === WORKBOOK_ARTIFACT_MIME;
          const artifactJson = {
            artifactId: artifact.id,
            artifactTitle: artifact.title,
            artifactType: artifact.type,
            artifactContent: artifact.content,
            intent: 'send_email',
            attachXlsx: isGrid,
          };
          // Pin the visual item in the tray
          setRuntimePinnedItems((prev) => [
            {
              id: pinId,
              title: artifact.title || 'Artifact',
              subtitle: isGrid ? 'Spreadsheet attachment' : artifact.type.split('/').pop()?.replace('+json', '') || 'artifact',
              json: artifactJson,
            },
            ...prev.filter((item) => item.id !== pinId),
          ]);
          // CRITICAL: Also pin the ChatAttachment so the LLM receives the artifact data
          setRuntimePinnedAttachments((prev) => [
            {
              id: pinId,
              type: 'artifact',
              name: artifact.title || 'Artifact for email',
              content: JSON.stringify(artifactJson),
              metadata: {
                artifactTitle: artifact.title,
                artifactType: artifact.type,
                intent: 'send_email',
                attachXlsx: isGrid,
              },
            },
            ...prev.filter((att) => att.id !== pinId),
          ]);
          setInput(`Send "${artifact.title || 'this artifact'}" via email to `);
          addToast('Artifact pinned — type the recipient email and send', 'success', 2500);
          return true;
        }

        if (actionId === 'google_docs') {
          return attemptGoogleWorkspaceArtifactPublish({
            businessProfileId: publishBusinessProfileId,
            actionId: 'google_docs',
            artifact,
            renderSnapshot,
          }, { allowOAuthStart: true });
        }

        if (actionId === 'google_sheets') {
          return attemptGoogleWorkspaceArtifactPublish({
            businessProfileId: publishBusinessProfileId,
            actionId: 'google_sheets',
            artifact,
            renderSnapshot,
          }, { allowOAuthStart: true });
        }

        return false;
      } catch (err: any) {
        const detail = extractApiErrorDetail(err, 'Publish failed');
        await alert({
          title: 'Publish failed',
          message: detail,
          confirmText: 'OK',
        });
        addToast(detail, 'error');
        return false;
      }
    },
    [
      addToast,
      alert,
      onPinArtifactToContext,
      prompt,
      selectDialog,
      attemptGoogleWorkspaceArtifactPublish,
      publishBusinessProfileId,
      publishDomain,
    ]
  );
  const toolTags = useMemo(() => {
    const raw = (chat.sessionMetadata as any)?.toolsIntended;
    if (!Array.isArray(raw)) return [];
    return raw
      .map((v) => String(v || '').trim())
      .filter(Boolean)
      .slice(0, 12);
  }, [chat.sessionMetadata]);

  const mergedPinnedItems = useMemo(() => {
    const base = pinnedContext?.items || [];
    const all = [...runtimePinnedItems, ...base];
    const seen = new Set<string>();
    const deduped: ContextStudioPinnedItem[] = [];
    for (const item of all) {
      if (seen.has(item.id)) continue;
      seen.add(item.id);
      deduped.push(item);
    }
    return deduped;
  }, [pinnedContext?.items, runtimePinnedItems]);
  const pinnedContextCollapseKey = useMemo(() => {
    const contextKey = String((chat.sessionMetadata as any)?.contextKey || '').trim();
    if (!contextKey) return '';
    const pinnedIds = (pinnedContext?.items || [])
      .map((item) => String(item.id || '').trim())
      .filter(Boolean);
    if (!pinnedIds.length) return '';
    return `${contextKey}::${pinnedIds.join('|')}`;
  }, [chat.sessionMetadata, pinnedContext?.items]);
  const lastPinnedContextCollapseKeyRef = useRef('');

  const mergedPinnedAttachments = useMemo(() => {
    const base = chat.pinnedAttachments || [];
    const all = [...runtimePinnedAttachments, ...base];
    const seen = new Set<string>();
    const deduped: ChatAttachment[] = [];
    for (const att of all) {
      const key = `${att.type}:${att.id}`;
      if (seen.has(key)) continue;
      seen.add(key);
      deduped.push(att);
    }
    return deduped;
  }, [chat.pinnedAttachments, runtimePinnedAttachments]);

  useEffect(() => {
    if (!pinnedContextCollapseKey) return;
    if (lastPinnedContextCollapseKeyRef.current === pinnedContextCollapseKey) return;
    lastPinnedContextCollapseKeyRef.current = pinnedContextCollapseKey;
    setPinnedTrayCollapsed(true);
  }, [pinnedContextCollapseKey, setPinnedTrayCollapsed]);

  const businessProfileId = publishBusinessProfileId;
  const buildFreshChatToken = useCallback(
    (domain: ContextStudioWorkspaceSwitchOption['key'], monthKey: string | null) =>
      [domain, businessProfileId || 'none', monthKey || 'none'].join(':'),
    [businessProfileId]
  );
  const workspaceSwitchOptions = useMemo<ContextStudioWorkspaceSwitchOption[]>(() => {
    const ordered: ContextStudioWorkspaceSwitchOption['key'][] = ['finance', 'engineering', 'growth', 'legal'];
    const allowed = new Set(
      availableWorkspaceDomains.filter((domain): domain is ContextStudioWorkspaceSwitchOption['key'] =>
        domain === 'finance' || domain === 'engineering' || domain === 'growth' || domain === 'legal'
      )
    );
    return ordered
      .filter((domain) => allowed.has(domain) && domain !== chat.transport)
      .map((domain) => {
        const workspaceRow = getWorkspace(domain);
        return {
          key: domain,
          label:
            domain === 'engineering'
              ? 'Engineering'
              : domain === 'growth'
                ? 'Growth'
                : domain === 'legal'
                  ? 'Legal'
                  : 'Finance',
          preview: Boolean(workspaceRow?.is_preview),
        };
      });
  }, [availableWorkspaceDomains, chat.transport, getWorkspace]);
  const handleSwitchWorkspace = useCallback(
    (domain: ContextStudioWorkspaceSwitchOption['key']) => {
      const monthKey =
        String(chat.sessionMetadata?.monthKey || '').trim() ||
        new URLSearchParams(location.search).get('month') ||
        null;
      const rootPrefix = location.pathname.startsWith('/mobile/') ? '/mobile' : '/ops';
      const basePath = `${rootPrefix}/${domain}`;
      const inMobileChatRoute =
        isMobilePlatform ||
        /^\/(?:ops|mobile)\/(?:finance|engineering|growth|legal)\/inbox(?:\/|$)/.test(location.pathname);
      publishOpsWorkspaceContext(domain, { basePath });
      writeLastOpsPrimaryMode(domain, 'chat', businessProfileId || null, monthKey || undefined);
      const target =
        rootPrefix === '/mobile' || inMobileChatRoute
          ? monthKey
            ? `${basePath}/inbox/new?month=${monthKey}`
            : `${basePath}/inbox/new`
          : getOpsChatPath(domain, {
              monthKey: monthKey || undefined,
              freshToken: buildFreshChatToken(domain, monthKey),
            });
      navigate(target);
    },
    [buildFreshChatToken, businessProfileId, chat.sessionMetadata?.monthKey, isMobilePlatform, location.pathname, location.search, navigate]
  );
  const voiceTaskId = useMemo(() => {
    const metadata = (chat.sessionMetadata as Record<string, any> | undefined) || {};
    const candidates = [metadata.taskId, metadata.contextId, scopeKey];
    for (const candidate of candidates) {
      const value = String(candidate || '').trim();
      if (value) return value;
    }
    return '';
  }, [chat.sessionMetadata, scopeKey]);
  const voiceContextId = useMemo(() => {
    const metadata = (chat.sessionMetadata as Record<string, any> | undefined) || {};
    const candidates = [metadata.contextId, metadata.taskId, scopeKey];
    for (const candidate of candidates) {
      const value = String(candidate || '').trim();
      if (value) return value;
    }
    return '';
  }, [chat.sessionMetadata, scopeKey]);

  const refreshChatInputRequests = useCallback(async (sessionId?: string) => {
    const sid = String(sessionId || activeChatSessionIdRef.current || '').trim();
    if (!sid) {
      setChatInputRequests([]);
      return;
    }
    const accessToken = String(authSession?.access_token || '').trim();
    if (!accessToken) {
      setChatInputRequests([]);
      setChatInputLoading(false);
      return;
    }
    setChatInputLoading(true);
    try {
      const rows = (await fetchChatInputRequests({
        sessionId: sid,
        accessToken,
        businessProfileId: businessProfileId || null,
      })) as ChatAgentInputRequest[];
      setChatInputRequests(rows.filter((row) => String(row.status || '').toLowerCase() === 'pending'));
    } catch {
      // Best-effort only; stream events still surface request cards.
    } finally {
      setChatInputLoading(false);
    }
  }, [authSession?.access_token, businessProfileId]);

  const buildDeveloperWorkerPin = useCallback((): { pinnedItem: ContextStudioPinnedItem; attachment: ChatAttachment } => {
    const effectiveExecutionTarget = localModeAllowed ? executionTarget : 'cloud';
    const effectivePermissionProfile = localModeAllowed ? permissionProfile : 'default';
    const effectiveWorkspacePath = localModeAllowed ? workspacePath : '/workspace';

    const payload: DevWorkerPinnedPayload = {
      tool: 'developer_worker',
      executionTarget: effectiveExecutionTarget,
      permissionProfile: effectivePermissionProfile,
      workspacePath: effectiveWorkspacePath,
      clientPlatform,
    };

    const subtitle = `${effectiveExecutionTarget === 'local_project' ? 'Local runtime' : 'Cloud runtime'} · ${
      effectivePermissionProfile === 'full' ? 'Full access' : 'Partial access'
    }`;

    const pinnedItem: ContextStudioPinnedItem = {
      id: DEV_WORKER_PIN_ID,
      title: 'Developer Worker',
      subtitle,
      json: payload,
    };

    const attachment: ChatAttachment = {
      id: DEV_WORKER_PIN_ID,
      type: 'developer_worker',
      name: 'Developer Worker',
      content: JSON.stringify(payload),
      metadata: {
        executionTarget: effectiveExecutionTarget,
        permissionProfile: effectivePermissionProfile,
        workspacePath: effectiveWorkspacePath,
        clientPlatform,
      },
    };

    return { pinnedItem, attachment };
  }, [clientPlatform, executionTarget, localModeAllowed, permissionProfile, workspacePath]);

  const buildToolPin = useCallback(
    (tool: ContextStudioPinnedTool): { pinnedItem: ContextStudioPinnedItem; attachment: ChatAttachment } => {
      const label =
        tool === 'notion'
          ? 'Notion'
          : tool === 'github'
          ? 'GitHub'
          : tool === 'linear'
          ? 'Linear'
          : tool === 'google_workspace'
          ? 'Google Workspace'
          : 'Accounting';
      const pinId = `${TOOL_PIN_PREFIX}${tool}`;
      const payload = {
        tool,
        label,
      };

      const pinnedItem: ContextStudioPinnedItem = {
        id: pinId,
        title: label,
        subtitle: 'Connected tool',
        json: payload,
      };

      const attachment: ChatAttachment = {
        id: pinId,
        type: 'tool',
        name: label,
        content: JSON.stringify(payload),
        metadata: payload,
      };

      return { pinnedItem, attachment };
    },
    []
  );

  const ensureToolPinned = useCallback(
    (tool: ContextStudioPinnedTool) => {
      const pin = buildToolPin(tool);
      setRuntimePinnedItems((prev) => [pin.pinnedItem, ...prev.filter((item) => item.id !== pin.pinnedItem.id)]);
      setRuntimePinnedAttachments((prev) => [
        pin.attachment,
        ...prev.filter((att) => `${att.type}:${att.id}` !== `${pin.attachment.type}:${pin.attachment.id}`),
      ]);
      return pin;
    },
    [buildToolPin]
  );

  const replaceRuntimeTaskPins = useCallback((tasks: Task[]) => {
    const selectedPins = tasks.map((task) => {
      const contextTask = buildRuntimeTaskAttachment(task);
      return {
        pinnedItem: {
          id: contextTask.id,
          title: contextTask.summary,
          subtitle: `${contextTask.status || 'unknown'}${contextTask.type ? ` · ${contextTask.type}` : ''}`,
          json: contextTask,
        } satisfies ContextStudioPinnedItem,
        attachment: {
          id: contextTask.id,
          type: 'task' as const,
          name: contextTask.summary,
          content: JSON.stringify(contextTask),
          metadata: {
            status: contextTask.status,
            taskType: contextTask.type,
          },
        } satisfies ChatAttachment,
      };
    });

    setRuntimePinnedItems((prev) => [
      ...selectedPins.map((pin) => pin.pinnedItem),
      ...prev.filter((item) => !isContextTaskAttachment(item.json)),
    ]);
    setRuntimePinnedAttachments((prev) => [
      ...selectedPins.map((pin) => pin.attachment),
      ...prev.filter((attachment) => attachment.type !== 'task'),
    ]);
  }, []);

  // Keep tool behavior consistent with Developer Worker: if the user types a tool mention
  // into the composer, pin that tool to the attached context tray immediately.
  useEffect(() => {
    const tagsRaw = (chat.sessionMetadata as any)?.toolsIntended;
    const allowed = new Set(
      (Array.isArray(tagsRaw) ? tagsRaw : [])
        .map((t: any) => normalizeSoftToolTag(t))
        .filter(Boolean)
    );
    if (!allowed.size) return;

    const tokens = input.match(/@\S+/g) || [];
    const normalized = tokens.map((t) => t.toLowerCase());
    if (allowed.has('developer_worker')) {
      if (normalized.some((token) => DEV_WORKER_MENTION_ALIASES.includes(token))) {
        const pin = buildDeveloperWorkerPin();
        setRuntimePinnedItems((prev) => [pin.pinnedItem, ...prev.filter((item) => item.id !== pin.pinnedItem.id)]);
        setRuntimePinnedAttachments((prev) => [
          pin.attachment,
          ...prev.filter((att) => `${att.type}:${att.id}` !== `${pin.attachment.type}:${pin.attachment.id}`),
        ]);
      }
    }
    for (const soft of SOFT_TOOL_COMMANDS) {
      if (!allowed.has(soft.tag)) continue;
      if (!normalized.includes(soft.command)) continue;
      ensureToolPinned(soft.tag);
    }
  }, [buildDeveloperWorkerPin, chat.sessionMetadata, ensureToolPinned, input]);

  const ensureDeveloperWorkerPinned = useCallback(() => {
    const pin = buildDeveloperWorkerPin();
    setRuntimePinnedItems((prev) => [pin.pinnedItem, ...prev.filter((item) => item.id !== pin.pinnedItem.id)]);
    setRuntimePinnedAttachments((prev) => [pin.attachment, ...prev.filter((att) => `${att.type}:${att.id}` !== `${pin.attachment.type}:${pin.attachment.id}`)]);
    return pin;
  }, [buildDeveloperWorkerPin]);

  useEffect(() => {
    if (!developerWorkerAttached) return;
    const pin = buildDeveloperWorkerPin();
    setRuntimePinnedItems((prev) => [pin.pinnedItem, ...prev.filter((item) => item.id !== pin.pinnedItem.id)]);
    setRuntimePinnedAttachments((prev) => [pin.attachment, ...prev.filter((att) => `${att.type}:${att.id}` !== `${pin.attachment.type}:${pin.attachment.id}`)]);
  }, [buildDeveloperWorkerPin, developerWorkerAttached]);

  const buildUploadedAttachmentPin = useCallback((result: Awaited<ReturnType<typeof uploadChatAttachment>>) => {
    const attachmentType = result.kind === 'image' ? 'image' : 'file';
    const subtitle = describeUploadedAttachment(result) || result.summary || 'Attached file';
    const pinnedItem: ContextStudioPinnedItem = {
      id: result.id,
      title: result.name,
      subtitle,
      json: result,
    };
    const attachment: ChatAttachment = {
      id: result.id,
      type: attachmentType,
      name: result.name,
      url: result.file_url || undefined,
      content: JSON.stringify(result),
      metadata: {
        preview_source: result.preview_source,
        summary: result.summary,
        ops_domain: result.ops_domain,
      },
      size: result.size_bytes || undefined,
      mimeType: result.mime_type || undefined,
    };
    return { pinnedItem, attachment };
  }, []);

  const handleRemovePinnedItem = useCallback(
    (id: string) => {
      if (id === DEV_WORKER_PIN_ID) {
        setRuntimePinnedItems((prev) => prev.filter((item) => item.id !== id));
        setRuntimePinnedAttachments((prev) => prev.filter((att) => att.id !== id));
        return;
      }
      if (
        runtimePinnedItems.some((item) => item.id === id && isContextTaskAttachment(item.json)) ||
        runtimePinnedAttachments.some((attachment) => attachment.type === 'task' && attachment.id === id)
      ) {
        setRuntimePinnedItems((prev) => prev.filter((item) => item.id !== id));
        setRuntimePinnedAttachments((prev) => prev.filter((attachment) => attachment.id !== id));
        return;
      }
      if (id.startsWith(TOOL_PIN_PREFIX) || id.startsWith('artifact-email:')) {
        setRuntimePinnedItems((prev) => prev.filter((item) => item.id !== id));
        setRuntimePinnedAttachments((prev) => prev.filter((att) => att.id !== id));
        return;
      }
      if (
        runtimePinnedItems.some((item) => item.id === id) ||
        runtimePinnedAttachments.some((attachment) => attachment.id === id)
      ) {
        setRuntimePinnedItems((prev) => prev.filter((item) => item.id !== id));
        setRuntimePinnedAttachments((prev) => prev.filter((attachment) => attachment.id !== id));
        return;
      }
      pinnedContext?.onRemoveItem?.(id);
    },
    [pinnedContext?.onRemoveItem, runtimePinnedAttachments, runtimePinnedItems]
  );

  const handleClearPinnedItems = useCallback(() => {
    pinnedContext?.onClear?.();
    setRuntimePinnedItems([]);
    setRuntimePinnedAttachments([]);
  }, [pinnedContext?.onClear]);

  const handleAttachChatFile = useCallback(
    async (file: File) => {
      if (!businessProfileId) {
        const msg = 'Select a business profile before attaching a file.';
        setLocalError(msg);
        addToast(msg, 'warning');
        return;
      }

      setAttachmentUploadBusy(true);
      try {
        setLocalError(null);
        addToast(`Uploading ${file.name}...`, 'info', 1800);
        const uploaded = await uploadChatAttachment(file, businessProfileId, chat.transport);
        const pin = buildUploadedAttachmentPin(uploaded);
        setRuntimePinnedItems((prev) => [pin.pinnedItem, ...prev.filter((item) => item.id !== pin.pinnedItem.id)]);
        setRuntimePinnedAttachments((prev) => [
          pin.attachment,
          ...prev.filter((attachment) => `${attachment.type}:${attachment.id}` !== `${pin.attachment.type}:${pin.attachment.id}`),
        ]);
        addToast(`Attached ${file.name}. Ask the agent what to do with it.`, 'success', 3200);
      } catch (err: any) {
        const msg = err?.message || 'Attachment upload failed';
        setLocalError(msg);
        addToast(msg, 'error');
      } finally {
        setAttachmentUploadBusy(false);
      }
    },
    [addToast, buildUploadedAttachmentPin, businessProfileId, chat.transport]
  );

  const handleChooseWorkspace = useCallback(async (): Promise<string | null> => {
    if (!window.electron?.chooseWorkspace) {
      addToast('Workspace selection is available in the desktop app only.', 'warning');
      return null;
    }
    try {
      const selected = await chooseDesktopWorkspace();
      if (!selected) return null;
      setWorkspacePath(selected);
      await persistDesktopLocalRuntimePrefs({
        executionTarget,
        permissionProfile,
        workspacePath: selected,
      });
      addToast(`Using local workspace: ${selected}`, 'success');
      return selected;
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Failed to select local workspace';
      addToast(message, 'error');
      return null;
    }
  }, [addToast, executionTarget, permissionProfile]);

  const handleOpenSystemAccessSettings = useCallback(async (reason: 'manual' | 'elevated' = 'manual') => {
    const opener = window.electron?.openFullDiskAccessSettings;
    if (typeof opener !== 'function') {
      addToast('Open macOS System Settings > Privacy & Security > Full Disk Access to approve local system access.', 'info');
      return;
    }
    const opened = await opener();
    addToast(
      opened
        ? reason === 'elevated'
          ? 'Review Full Disk Access in System Settings to approve local full access.'
          : 'Opened System Settings for Full Disk Access.'
        : 'Open macOS System Settings > Privacy & Security > Full Disk Access to approve local system access.',
      opened ? 'info' : 'warning',
    );
  }, [addToast]);

  const handleChangeExecutionTarget = useCallback((value: 'cloud' | 'local_project') => {
    const apply = async () => {
      const next = localModeAllowed ? value : 'cloud';
      let nextWorkspacePath = workspacePath;
      if (next === 'local_project' && isPlaceholderWorkspacePath(workspacePath)) {
        const selected = await handleChooseWorkspace();
        if (!selected) {
          setExecutionTarget('cloud');
          await persistDesktopLocalRuntimePrefs({
            executionTarget: 'cloud',
            permissionProfile,
            workspacePath,
          });
          addToast('Select a local workspace to continue in local mode.', 'info');
          return;
        }
        nextWorkspacePath = selected;
      }
      setExecutionTarget(next);
      await persistDesktopLocalRuntimePrefs({
        executionTarget: next,
        permissionProfile,
        workspacePath: nextWorkspacePath,
      });
    };
    void apply();
  }, [addToast, handleChooseWorkspace, localModeAllowed, permissionProfile, workspacePath]);

  const handleChangePermissionProfile = useCallback((value: 'default' | 'full') => {
    const apply = async () => {
      if (localModeAllowed && executionTarget === 'local_project' && value === 'full') {
        const approval = await requestDesktopLocalSystemAccessApproval(workspacePath);
        if (approval && !approval.approved) {
          if (approval.settingsOpened) {
            addToast('Review Full Disk Access in System Settings, then enable Full access again.', 'info');
          } else {
            addToast('Full local access was not approved.', 'warning');
          }
          setPermissionProfile('default');
          await persistDesktopLocalRuntimePrefs({
            executionTarget,
            permissionProfile: 'default',
            workspacePath,
          });
          return;
        }
        if (approval?.approved) {
          await handleOpenSystemAccessSettings('elevated');
        }
      }

      setPermissionProfile(value);
      await persistDesktopLocalRuntimePrefs({
        executionTarget,
        permissionProfile: value,
        workspacePath,
      });
    };

    void apply();
  }, [addToast, executionTarget, handleOpenSystemAccessSettings, localModeAllowed, workspacePath]);

  const ensureVoiceLocalPreflight = useCallback(async (): Promise<boolean> => {
    if (!localModeAllowed || executionTarget !== 'local_project') return true;
    let effectiveWorkspacePath = workspacePath;
    if (isPlaceholderWorkspacePath(workspacePath)) {
      const selected = await handleChooseWorkspace();
      if (!selected) {
        addToast('Select a local workspace to use Voice Mode locally.', 'info');
        return false;
      }
      effectiveWorkspacePath = selected;
    }
    if (permissionProfile === 'full') {
      const approval = await requestDesktopLocalSystemAccessApproval(effectiveWorkspacePath);
      if (approval && !approval.approved) {
        if (approval.settingsOpened) {
          addToast('Review Full Disk Access in System Settings, then try Voice Mode again.', 'info');
        } else {
          addToast('Full local access was not approved.', 'warning');
        }
        return false;
      }
      if (approval?.approved) {
        await handleOpenSystemAccessSettings('elevated');
      }
    }
    return true;
  }, [addToast, executionTarget, handleChooseWorkspace, handleOpenSystemAccessSettings, localModeAllowed, permissionProfile, workspacePath]);

  useEffect(() => {
    if (!artifactMenuOpen) return;
    const onPointerDown = (event: MouseEvent) => {
      const target = event.target as Node | null;
      if (target && artifactMenuRef.current && artifactMenuRef.current.contains(target)) return;
      setArtifactMenuOpen(false);
    };
    window.addEventListener('mousedown', onPointerDown);
    return () => window.removeEventListener('mousedown', onPointerDown);
  }, [artifactMenuOpen]);

  useEffect(() => {
    if (layout.defaultMode) {
      setMode(layout.defaultMode);
      if (layout.defaultMode !== 'split_artifact') {
        closeArtifact();
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scopeKey]);

  useEffect(() => {
    if (mode !== 'split_artifact') return;
    if (openArtifactId && openArtifactRecord) return;
    if (!artifacts.length) return;
    openArtifact(artifacts[0].id);
  }, [artifacts, mode, openArtifact, openArtifactId, openArtifactRecord]);

  const handleArtifactComplete = useCallback(
    (
      payload: ParsedArtifactPayload,
      sourceMessageId?: string,
      options?: { autoOpen?: boolean; artifactIdOverride?: string }
    ) => {
      if (isInlineWidgetArtifactPayload(payload)) {
        return;
      }

      const id = options?.artifactIdOverride || makeArtifactId(scopeKey, payload);
      // IMPORTANT: Don't depend on `artifacts` array identity here. If this callback
      // changes on every artifact upsert, it can cascade into useAgentChat callback
      // churn -> auto-resume effects -> infinite update loops.
      const existing = getArtifactsForScope(scopeKey).find((a) => a.id === id);
      const nextType = toArtifactType(payload.type);
      const nextTitle = payload.title || payload.identifier || 'Generated artifact';

      // Make every grid/workbook artifact editable on landing regardless of
      // which lane (Pi/code-runtime or direct LLM) produced it. The helper is
      // shape-guarded — it no-ops on non-grid JSON or non-JSON content, so it
      // is safe to call on every landed artifact.
      const normalizedContent = forceEditableGridCapabilities(
        normalizeArtifactContentForType(payload.type, payload.content || '')
      );

      // Idempotency guard: if this exact message already committed the same artifact body,
      // do not create a synthetic new version on replay/re-parse.
      if (
        existing &&
        existing.status === 'complete' &&
        existing.sourceMessageId &&
        sourceMessageId &&
        existing.sourceMessageId === sourceMessageId &&
        existing.type === nextType &&
        existing.title === nextTitle &&
        existing.content === normalizedContent
      ) {
        if (options?.autoOpen ?? !isMobilePlatform) {
          if (!isMobilePlatform) {
            // Match the new-artifact path: re-asserting an existing artifact
            // (e.g. on stream replay / hydration) should still surface the
            // pane if the user was in chat_only mode.
            setMode('split_artifact');
          }
          openArtifact(existing.id);
          if (isMobilePlatform) {
            setMode('chat_only');
          }
        }
        return;
      }

      const hasMaterialChange =
        !existing ||
        existing.content !== normalizedContent ||
        existing.type !== nextType ||
        existing.title !== nextTitle;

      const nextVersion = existing
        ? existing.status === 'streaming'
          ? existing.version
          : hasMaterialChange
            ? existing.version + 1
            : existing.version
        : 1;
      const artifact: ArtifactRecord = {
        id,
        taskId: scopeKey,
        monthKey: scopeKey,
        title: nextTitle,
        type: nextType,
        version: nextVersion,
        content: normalizedContent,
        status: 'complete',
        createdAt: existing?.createdAt || new Date().toISOString(),
        updatedAt: new Date().toISOString(),
        sourceMessageId,
      };
      upsertArtifact(scopeKey, artifact);
      if (publishBusinessProfileId) reportFirstArtifactGenerated(publishBusinessProfileId);

      const autoOpen = options?.autoOpen ?? !isMobilePlatform;
      if (autoOpen) {
        if (!isMobilePlatform) {
          setMode('split_artifact');
        }
        openArtifact(artifact.id);
        if (isMobilePlatform) {
          // On mobile we keep the chat view and open artifacts in a bottom drawer.
          setMode('chat_only');
        }
      }
    },
    [getArtifactsForScope, isMobilePlatform, openArtifact, scopeKey, setMode, upsertArtifact]
  );

  const handleArtifactShell = useCallback(
    (payload: ParsedArtifactPayload, sourceMessageId?: string) => {
      if (isInlineWidgetArtifactPayload(payload)) {
        return;
      }

      const artifactId = makeArtifactId(scopeKey, payload);
      const existing = getArtifactsForScope(scopeKey).find((artifact) => artifact.id === artifactId);
      const artifact: ArtifactRecord = existing || {
        id: artifactId,
        taskId: scopeKey,
        monthKey: scopeKey,
        title: payload.title || payload.identifier || 'Generated artifact',
        type: toArtifactType(payload.type),
        version: 1,
        content: '',
        status: 'streaming',
        createdAt: new Date().toISOString(),
        updatedAt: new Date().toISOString(),
        sourceMessageId,
      };

      if (!existing) {
        upsertArtifact(scopeKey, artifact);
      }
      if (!isMobilePlatform) {
        setMode('split_artifact');
      }
      openArtifact(artifact.id);
      if (isMobilePlatform) {
        setMode('chat_only');
      }
    },
    [getArtifactsForScope, isMobilePlatform, openArtifact, scopeKey, setMode, upsertArtifact]
  );

  const handleStreamEvent = useCallback(
    (event: StreamEvent) => {
      if (event.type === 'agent_input_request') {
        const requestId = String(event.data.request_id || '').trim();
        if (!requestId) return;
        const request: ChatAgentInputRequest = {
          id: requestId,
          task_id: event.data.task_id || null,
          chat_session_id: event.data.chat_session_id || activeChatSessionIdRef.current || null,
          workspace_domain: event.data.workspace_domain || null,
          business_profile_id: event.data.business_profile_id || null,
          sandbox_session_id: null,
          request_type: 'agent_input',
          message: String(event.data.message || event.data.content || 'Agent requested input'),
          status: 'pending',
          created_at: new Date().toISOString(),
          input_schema: event.data.input_schema || undefined,
          requested_by_agent: true,
          agent_context: undefined,
        };
        setChatInputRequests((prev) => {
          const existingIdx = prev.findIndex((row) => row.id === requestId);
          if (existingIdx >= 0) {
            const next = [...prev];
            next[existingIdx] = { ...next[existingIdx], ...request };
            return next;
          }
          return [request, ...prev];
        });
        return;
      }

      if (event.type === 'agent_input_resolved') {
        const requestId = String(event.data.request_id || '').trim();
        if (requestId) {
          setChatInputRequests((prev) => prev.filter((row) => row.id !== requestId));
        } else {
          void refreshChatInputRequests();
        }
        return;
      }

      const artifactData = event.data.artifact;
      if (!artifactData) return;

      const artifactStreamIdentity = String(
        artifactData.id || artifactData.identifier || artifactData.title || 'artifact'
      ).trim();
      const streamKey =
        event.messageId && String(event.messageId).trim()
          ? `message:${String(event.messageId).trim()}:${artifactStreamIdentity || 'artifact'}`
          : `artifact:${artifactStreamIdentity || 'artifact'}`;

      if (event.type === 'artifact_start') {
        const payload: ParsedArtifactPayload = {
          id: artifactData.id,
          identifier: artifactData.identifier || artifactData.id,
          title: artifactData.title || 'Generated artifact',
          type: artifactData.type || 'text/markdown',
          content: '',
        };
        streamingArtifactsRef.current[streamKey] = payload;

        const artifactId = makeArtifactId(scopeKey, payload);
        streamingArtifactIdsRef.current[streamKey] = artifactId;
        const existing = getArtifactsForScope(scopeKey).find((a) => a.id === artifactId);
        const artifact: ArtifactRecord = {
          id: artifactId,
          taskId: scopeKey,
          monthKey: scopeKey,
          title: payload.title || payload.identifier || 'Generated artifact',
          type: toArtifactType(payload.type),
          version: existing?.version || 1,
          content: payload.content,
          status: 'streaming',
          createdAt: existing?.createdAt || new Date().toISOString(),
          updatedAt: new Date().toISOString(),
          sourceMessageId: event.messageId,
        };
        upsertArtifact(scopeKey, artifact);
        if (!isMobilePlatform && mode !== 'artifact_fullscreen') {
          if (mode !== 'split_artifact') {
            setMode('split_artifact');
          }
          openArtifact(artifact.id);
        }
        return;
      }

      if (event.type === 'artifact_delta') {
        const existingPayload = streamingArtifactsRef.current[streamKey] || {
          id: artifactData.id,
          identifier: artifactData.identifier || artifactData.id,
          title: artifactData.title || 'Generated artifact',
          type: artifactData.type || 'text/markdown',
          content: '',
        };
        const delta = String(artifactData.content || '');
        const payload: ParsedArtifactPayload = {
          ...existingPayload,
          content: `${existingPayload.content || ''}${delta}`,
        };
        streamingArtifactsRef.current[streamKey] = payload;

        const artifactId = streamingArtifactIdsRef.current[streamKey] || makeArtifactId(scopeKey, payload);
        streamingArtifactIdsRef.current[streamKey] = artifactId;
        const existing = getArtifactsForScope(scopeKey).find((a) => a.id === artifactId);
        const artifact: ArtifactRecord = {
          id: artifactId,
          taskId: scopeKey,
          monthKey: scopeKey,
          title: payload.title || payload.identifier || 'Generated artifact',
          type: toArtifactType(payload.type),
          version: existing?.version || 1,
          content: payload.content,
          status: 'streaming',
          createdAt: existing?.createdAt || new Date().toISOString(),
          updatedAt: new Date().toISOString(),
          sourceMessageId: event.messageId,
        };
        upsertArtifact(scopeKey, artifact);
        return;
      }

      if (event.type !== 'artifact_complete') return;
      const buffered = streamingArtifactsRef.current[streamKey];
      const artifactIdFromStream = streamingArtifactIdsRef.current[streamKey];
      delete streamingArtifactsRef.current[streamKey];
      delete streamingArtifactIdsRef.current[streamKey];

      const payload: ParsedArtifactPayload = {
        id: artifactData.id,
        identifier: artifactData.identifier || artifactData.id || buffered?.identifier,
        title: artifactData.title || buffered?.title,
        type: artifactData.type || buffered?.type,
        content: artifactData.content || buffered?.content || '',
      };
      if (!payload.content) return;
      handleArtifactComplete(payload, event.messageId, { artifactIdOverride: artifactIdFromStream });
      if (event.messageId) {
        setLastParsedMessageIds((prev) => {
          if (prev.has(event.messageId!)) return prev;
          const next = new Set(prev);
          next.add(event.messageId!);
          return next;
        });
      }
    },
    [
      getArtifactsForScope,
      handleArtifactComplete,
      scopeKey,
      refreshChatInputRequests,
      setChatInputRequests,
      setLastParsedMessageIds,
      upsertArtifact,
    ]
  );

  const {
    session,
    messages,
    isLoading,
    isStreaming,
    error,
    pendingActions,
    extAppCards,
    queuedChatRuns,
    executeAction,
    dismissAction,
    sendMessage,
    createSession,
    loadSession,
    cancelStreaming,
    editQueuedChatRun,
    deleteQueuedChatRun,
    advanceQueuedChatRun,
    setExtAppCards,
    persistArtifact,
    editMessageAndBranch,
    regenerateMessageBranch,
    selectMessageVersion,
  } = useAgentChat({
    mode: 'chat',
    transport: chat.transport,
    autoConnect: true,
    onStreamEvent: handleStreamEvent,
    platformModelMode,
  });
  const messagesRef = useRef(messages);
  useEffect(() => {
    messagesRef.current = messages;
  }, [messages]);

  useEffect(() => {
    if (!extAppCards?.length) return;
    const seen = completedExtAppArtifactKeysRef.current;
    for (const card of extAppCards) {
      for (const payload of getArtifactPayloadsFromExtAppCard(card, { includePending: true })) {
        const hasContent = Boolean(String(payload.content || '').trim());
        const key = [
          card.invocationId || '',
          card.cardId || '',
          payload.identifier || payload.id || payload.title || '',
          payload.type || '',
          hasContent ? `content:${payload.content.length}` : 'pending',
        ].join(':');
        if (seen.has(key)) continue;
        seen.add(key);
        const sourceMessageId = `extapp:${card.cardId || payload.identifier || payload.id || key}`;
        if (hasContent) {
          handleArtifactComplete(
            payload,
            sourceMessageId,
            { autoOpen: true }
          );
        } else {
          handleArtifactShell(payload, sourceMessageId);
        }
      }
    }
  }, [extAppCards, handleArtifactComplete, handleArtifactShell]);

  const activeChatSessionId = session?.id || chat.sessionId || '';
  useEffect(() => {
    activeChatSessionIdRef.current = activeChatSessionId;
  }, [activeChatSessionId]);

  const autoResumeSessionId = useMemo(() => {
    if (chat.sessionId) return '';
    if (chat.autoResume === false) return '';
    // If an initial prompt is explicitly supplied, treat it as "start a new run", not "resume".
    if (chat.initialPrompt) return '';
    const domain = String(chat.sessionMetadata?.domain || '').trim();
    if (!domain) return '';

    return (
      getLatestScopedLocalChatHistorySession({
        domain,
        topicId: chat.sessionTopicId,
        monthKey: chat.sessionMetadata?.monthKey,
        businessProfileId: publishBusinessProfileId,
        platformModelMode,
        scopeKey: chat.sessionMetadata?.scopeKey,
      })?.id || ''
    );
  }, [
    chat.autoResume,
    chat.initialPrompt,
    chat.sessionId,
    chat.sessionMetadata,
    chat.sessionTopicId,
    platformModelMode,
    publishBusinessProfileId,
  ]);

  useEffect(() => {
    void refreshChatInputRequests(activeChatSessionId);
  }, [activeChatSessionId, refreshChatInputRequests]);

  const activeArtifactSessionId = session?.id || chat.sessionId || autoResumeSessionId || '';

  useEffect(() => {
    const scopeToken = `${publishBusinessProfileId || 'no-profile'}::${scopeKey}::${activeArtifactSessionId || 'no-session'}`;
    if (artifactSessionScopeRef.current === scopeToken) return;

    artifactSessionScopeRef.current = scopeToken;
    streamingArtifactsRef.current = {};
    streamingArtifactIdsRef.current = {};
    setLastParsedMessageIds(new Set());
    clearArtifactsForScope(scopeKey);

    if (openArtifactId) {
      closeArtifact();
    }
  }, [activeArtifactSessionId, clearArtifactsForScope, closeArtifact, openArtifactId, publishBusinessProfileId, scopeKey]);

  // Track session keys that already returned a non-recoverable error (e.g. 404).
  // Prevents the loadSession useEffects below from looping forever when the backend
  // returns 404 for a locally-generated key that hasn't been persisted yet.
  const failedSessionKeysRef = useRef<Set<string>>(new Set());
  // Track session keys that have already been attempted (regardless of outcome).
  // In simple-mode, loadSession resolves without throwing even on a 404 (the error
  // is silently swallowed internally), so failedSessionKeysRef never gets populated.
  // This ref ensures we never fire more than one load attempt per session key.
  const attemptedSessionKeysRef = useRef<Set<string>>(new Set());

  useEffect(() => {
    if (chat.sessionId) return;
    if (!autoResumeSessionId) return;
    if (failedSessionKeysRef.current.has(autoResumeSessionId)) return;
    if (attemptedSessionKeysRef.current.has(autoResumeSessionId)) return;
    attemptedSessionKeysRef.current.add(autoResumeSessionId);
    loadSession(autoResumeSessionId).catch(() => {
      failedSessionKeysRef.current.add(autoResumeSessionId);
    });
  }, [autoResumeSessionId, chat.sessionId, loadSession]);

  useEffect(() => {
    if (!chat.sessionId) return;
    if (session?.id && session.id === chat.sessionId) return;
    const sessionId = chat.sessionId as string;
    if (failedSessionKeysRef.current.has(sessionId)) return;
    if (attemptedSessionKeysRef.current.has(sessionId)) return;
    attemptedSessionKeysRef.current.add(sessionId);
    loadSession(sessionId).catch(() => {
      failedSessionKeysRef.current.add(sessionId);
    });
  }, [chat.sessionId, loadSession, session?.id]);

  useEffect(() => {
    const node = endRef.current as unknown as { scrollIntoView?: (opts?: any) => void } | null;
    // In some environments (notably jsdom tests), `scrollIntoView` may be missing.
    if (typeof node?.scrollIntoView === 'function') {
      node.scrollIntoView({ behavior: 'smooth' });
    }
  }, [messages]);

  useEffect(() => {
    const nextSeen = new Set(lastParsedMessageIds);
    let changed = false;

    for (const msg of messages) {
      if (msg.role !== 'assistant' || msg.status !== 'complete' || nextSeen.has(msg.id)) continue;
      const parsed = coalesceFinanceParsedArtifacts(parseArtifactsFromText(msg.content || ''));
      if (!parsed.length) {
        nextSeen.add(msg.id);
        changed = true;
        continue;
      }

      for (const payload of parsed) {
        handleArtifactComplete(payload, msg.id);
      }

      nextSeen.add(msg.id);
      changed = true;
    }

    if (changed) {
      setLastParsedMessageIds(nextSeen);
    }
  }, [messages, handleArtifactComplete, lastParsedMessageIds]);

  const handleInvokeTool = useCallback(
    async (tool: ContextStudioTool) => {
      if (!chat.onInvokeTool) return;
      if (activeTool) return;
      setActiveTool(tool);
      try {
        await chat.onInvokeTool(tool, {
          scopeKey,
          sessionId: session?.id,
          pinnedItems: mergedPinnedItems,
        });
      } finally {
        setActiveTool(null);
      }
    },
    [activeTool, chat, mergedPinnedItems, scopeKey, session?.id]
  );

  const openSplit = !isMobilePlatform && mode === 'split_artifact' && !!openArtifactId && !!openArtifactRecord;

  useEffect(() => {
    // Avoid "split mode" with stale openArtifactId when the scope changes.
    if (mode !== 'split_artifact') return;
    if (!openArtifactId) return;
    if (openArtifactRecord) return;
    closeArtifact();
  }, [closeArtifact, mode, openArtifactId, openArtifactRecord, scopeKey]);

  const processMentionsAndTools = useCallback(
    async (text: string): Promise<{ text: string; extraPinnedAttachments: ChatAttachment[] }> => {
      const tokens = text.match(/@\S+/g) || [];
      const normalized = tokens.map((t) => t.toLowerCase());
      const extraPinnedAttachments: ChatAttachment[] = [];
      const allowedSoftTags = new Set(
        toolTags
          .map(normalizeSoftToolTag)
          .filter(Boolean)
      );

      if (normalized.some((t) => DEV_WORKER_MENTION_ALIASES.includes(t))) {
        const pin = ensureDeveloperWorkerPinned();
        extraPinnedAttachments.push(pin.attachment);
      }

      // Keep tool behavior consistent: mentioning a tool pins it as context.
      // (Notion is implemented in chat; GitHub/Linear are pinned for context/intent parity.)
      if (allowedSoftTags.has('notion') && normalized.includes('@notion')) {
        extraPinnedAttachments.push(ensureToolPinned('notion').attachment);
      }
      if (allowedSoftTags.has('github') && normalized.includes('@github')) {
        extraPinnedAttachments.push(ensureToolPinned('github').attachment);
      }
      if (allowedSoftTags.has('linear') && normalized.includes('@linear')) {
        extraPinnedAttachments.push(ensureToolPinned('linear').attachment);
      }
      if (allowedSoftTags.has('accounting') && normalized.includes('@accounting')) {
        extraPinnedAttachments.push(ensureToolPinned('accounting').attachment);
      }
      if (
        allowedSoftTags.has('google_workspace') &&
        normalized.some((token) => ['@google', '@gmail', '@calendar', '@sheets', '@docs'].includes(token))
      ) {
        extraPinnedAttachments.push(ensureToolPinned('google_workspace').attachment);
      }

      const allowed = new Set(chat.availableTools || []);
      if (allowed.size > 0) {
        const requested: ContextStudioTool[] = [];
        for (const token of normalized) {
          if (['@radar', '@demand-radar', '@growth_radar'].includes(token) && allowed.has('growth_radar')) {
            requested.push('growth_radar');
          } else if (
            ['@research', '@growth-research', '@growth_research', '@company-research'].includes(token) &&
            allowed.has('growth_research')
          ) {
            requested.push('growth_research');
          } else if (
            ['@experiment', '@market-sim', '@market-simulation', '@growth_experiment'].includes(token) &&
            allowed.has('growth_experiment')
          ) {
            requested.push('growth_experiment');
          } else if (
            ['@lead', '@apply-lead', '@lead-apply', '@apply_lead'].includes(token) &&
            allowed.has('growth_apply_lead')
          ) {
            requested.push('growth_apply_lead');
          }
        }
        const uniqueRequested = Array.from(new Set(requested));
        for (const tool of uniqueRequested) {
          await handleInvokeTool(tool);
        }
      }

      const cleaned = text
        .replace(
          // Note: do NOT strip @notion here. The shared chat hook intercepts it
          // to run the Notion propose/confirm/execute workflow.
          /@radar|@demand-radar|@growth_radar|@research|@growth-research|@growth_research|@company-research|@experiment|@market-sim|@market-simulation|@growth_experiment|@lead-apply|@apply-lead|@apply_lead|@lead|@github|@linear|@accounting|@google|@gmail|@calendar|@sheets|@docs|@developer|@dev|@developer-worker|@dev-worker|@developer_worker/gi,
          ''
        )
        .replace(/\s{2,}/g, ' ')
        .trim();

      return { text: cleaned, extraPinnedAttachments };
    },
    [chat.availableTools, ensureDeveloperWorkerPinned, ensureToolPinned, handleInvokeTool, toolTags]
  );

  const buildPinnedAttachmentsForSend = useCallback(
    (extra: ChatAttachment[] = []) => {
      const all = [...extra, ...mergedPinnedAttachments];
      const seen = new Set<string>();
      const deduped: ChatAttachment[] = [];
      for (const att of all) {
        const key = `${att.type}:${att.id}`;
        if (seen.has(key)) continue;
        seen.add(key);
        deduped.push(att);
      }
      return deduped;
    },
    [mergedPinnedAttachments]
  );

  const handleVoiceAgentEvent = useCallback((event: Record<string, any>) => {
    setVoiceAgentState((current) => reduceVoiceAgentEvent(current, event));
  }, []);

  const sendContextPrompt = useCallback(
    async (rawPrompt: string) => {
      const promptText = String(rawPrompt || '').trim();
      if (!promptText) return;
      if (publishBusinessProfileId) reportChatMessageSent(publishBusinessProfileId);

      const activeVoiceSessionId = voiceConversationActiveRef.current
        ? String(voiceSessionIdRef.current || '').trim()
        : '';
      if (activeVoiceSessionId) {
        if (!businessProfileId) {
          throw new Error('Voice Mode requires an active business profile.');
        }
        await sendVoiceSessionMessage({
          sessionId: activeVoiceSessionId,
          businessProfileId,
          text: promptText,
        });
        return;
      }

      if (!session) {
        const created = await createSession('chat', buildSessionContext());
        chat.onSessionCreated?.(created.id);
      }

      const processed = await processMentionsAndTools(promptText);
      if (!processed.text) return;
      await sendMessage(processed.text, buildPinnedAttachmentsForSend(processed.extraPinnedAttachments), {
        attachmentsMode: 'pinned',
        systemPreamble: messagesRef.current.length === 0 ? chat.systemPreamble : undefined,
        reasoningEffort,
      });
    },
    [
      businessProfileId,
      buildPinnedAttachmentsForSend,
      buildSessionContext,
      chat,
      createSession,
      processMentionsAndTools,
      reasoningEffort,
      sendMessage,
      session,
    ]
  );

  const handleRepairArtifact = useCallback(
    async (artifact: ArtifactRecord) => {
      const requestRepairAttempt = async (
        currentArtifact: ArtifactRecord,
        attempt: number
      ): Promise<{ repaired: boolean; candidate: ArtifactRecord | null }> => {
        const promptText = buildGridArtifactRepairPrompt(currentArtifact, attempt);
        const repairAttachment = buildArtifactRepairAttachment(currentArtifact);
        const requestedAtMs = Date.now();

        await sendMessage(promptText, buildPinnedAttachmentsForSend([repairAttachment]), {
          attachmentsMode: 'per_message',
          systemPreamble: messagesRef.current.length === 0 ? chat.systemPreamble : undefined,
        });

        await new Promise((resolve) => window.setTimeout(resolve, 0));

        const latestCandidate = findLatestGridRepairCandidate(
          getArtifactsForScope(scopeKey),
          currentArtifact,
          requestedAtMs
        );
        if (latestCandidate) {
          const forcedContent = forceEditableGridCapabilities(latestCandidate.content || '');
          if (forcedContent !== latestCandidate.content) {
            upsertArtifact(scopeKey, {
              ...latestCandidate,
              content: forcedContent,
              updatedAt: new Date().toISOString(),
            });
            latestCandidate.content = forcedContent;
          }
        }

        return {
          repaired: isGridArtifactValid(latestCandidate),
          candidate: latestCandidate,
        };
      };

      try {
        const firstAttempt = await requestRepairAttempt(artifact, 1);
        if (firstAttempt.repaired) {
          addToast('Artifact repaired successfully.', 'success', 1800);
          return;
        }

        addToast('First repair attempt was still malformed. Retrying with a stricter grid schema.', 'info', 2200);
        const retrySource = firstAttempt.candidate || artifact;
        const secondAttempt = await requestRepairAttempt(retrySource, 2);
        if (secondAttempt.repaired) {
          addToast('Artifact repaired successfully.', 'success', 1800);
          return;
        }

        const message = 'Artifact repair still returned malformed grid JSON.';
        setLocalError(message);
        addToast(message, 'error');
      } catch (repairErr: any) {
        const message = String(repairErr?.message || 'Failed to request artifact repair.').trim();
        setLocalError(message);
        addToast(message, 'error');
        throw repairErr;
      }
    },
    [addToast, buildPinnedAttachmentsForSend, chat.systemPreamble, getArtifactsForScope, scopeKey, sendMessage, upsertArtifact]
  );

  const handleSaveArtifact = useCallback(
    async (artifact: ArtifactRecord, content: string) => {
      const existing = getArtifactsForScope(scopeKey).find((candidate) => candidate.id === artifact.id) || artifact;
      const normalizedContent = normalizeArtifactContentForType(existing.type, content || '');
      if (!normalizedContent || normalizedContent === existing.content) return;

      if (session?.id && existing.sourceMessageId) {
        await persistArtifact({
          messageId: existing.sourceMessageId,
          artifactId: existing.id,
          title: existing.title,
          type: existing.type,
          content: normalizedContent,
        });
      }

      upsertArtifact(scopeKey, {
        ...existing,
        content: normalizedContent,
        version: existing.version + 1,
        updatedAt: new Date().toISOString(),
        status: 'complete',
      });
    },
    [getArtifactsForScope, persistArtifact, scopeKey, session?.id, upsertArtifact]
  );

  const activeTutorTargets = useMemo<Array<Record<string, any>> | undefined>(() => {
    const threadType = String(chat.sessionMetadata?.threadType || '').trim()
    if (threadType === 'setup_thread') {
      return SETUP_TUTOR_TARGETS as unknown as Array<Record<string, any>>
    }
    if (!isTutorEligibleThreadType(threadType)) {
      return undefined
    }
    return buildWorkspaceTutorTargets(emptyStatePrompts) as unknown as Array<Record<string, any>>
  }, [chat.sessionMetadata?.threadType, emptyStatePrompts])

  const {
    sessionId: voiceSessionId,
    sessionMode: voiceSessionMode,
    phase: voiceHookPhase,
    active: voiceActive,
    busy: voiceBusy,
    helperText: voiceHelperText,
    title: voiceButtonTitle,
    actionable: voiceActionable,
    toggle: toggleVoiceMode,
    startPassiveTutor: startPassiveTutorMode,
    stop: stopVoiceMode,
  } = useDesktopVoiceMode({
    visible: voiceModeVisible,
    configured: voiceModeConfigured,
    accessPending: voiceModeAccessPending,
    preview: voiceModePreview,
    businessProfileId: publishBusinessProfileId || null,
    opsDomain: voiceOpsDomain,
    taskId: voiceTaskId || null,
    contextId: voiceContextId || null,
    threadId: activeChatSessionId || null,
    sessionMetadata: sessionMetadataWithPlatformMode,
    tutorTargets: activeTutorTargets,
    addToast,
    onEvent: handleVoiceAgentEvent,
    onSessionStarted: ({ sessionId, threadId, initialState }) => {
      voiceSessionIdRef.current = sessionId;
      voiceArtifactHashesRef.current = {};
      setVoiceConfirming(false);
      setVoiceAgentState(
        initialState
          ? {
              ...EMPTY_VOICE_SESSION_STATE,
              ...initialState,
              sessionId,
              threadId: String(threadId || initialState.threadId || '').trim(),
              phase: initialState.phase || 'connecting',
            }
          : {
              ...EMPTY_VOICE_SESSION_STATE,
              sessionId,
              threadId: String(threadId || '').trim(),
              phase: 'connecting',
            }
      );
    },
    onSessionStopped: () => {
      voiceSessionIdRef.current = '';
      setVoiceConfirming(false);
    },
    onBeforeStart: ensureVoiceLocalPreflight,
    onError: (message) => {
      setLocalError(message)
      addToast(message, 'error')
    },
  });

  useEffect(() => {
    const next = String(voiceSessionId || '').trim();
    if (!next) return;
    voiceSessionIdRef.current = next;
  }, [voiceSessionId]);

  const activeVoiceSessionId = useMemo(() => {
    const fromHook = String(voiceSessionId || '').trim();
    if (fromHook) return fromHook;
    const fromState = String(voiceAgentState.sessionId || '').trim();
    if (!voiceActive || !fromState || fromState === 'pending') return '';
    return fromState;
  }, [voiceActive, voiceAgentState.sessionId, voiceSessionId]);

  const resolvedVoiceSessionId = useMemo(() => {
    const fromHook = String(voiceSessionId || '').trim();
    if (fromHook && fromHook !== 'pending') return fromHook;
    const fromState = String(voiceAgentState.sessionId || '').trim();
    if (fromState && fromState !== 'pending') return fromState;
    const fromRef = String(voiceSessionIdRef.current || '').trim();
    if (fromRef && fromRef !== 'pending') return fromRef;
    return '';
  }, [voiceAgentState.sessionId, voiceSessionId]);

  useEffect(() => {
    return () => {
      if (setupTutorContextSyncTimeoutRef.current !== null) {
        window.clearTimeout(setupTutorContextSyncTimeoutRef.current);
        setupTutorContextSyncTimeoutRef.current = null;
      }
    };
  }, []);

  useEffect(() => {
    if (setupTutorContextSyncTimeoutRef.current !== null) {
      window.clearTimeout(setupTutorContextSyncTimeoutRef.current);
      setupTutorContextSyncTimeoutRef.current = null;
    }

    const normalizedSessionId = String(resolvedVoiceSessionId || '').trim();
    const normalizedBusinessProfileId = String(publishBusinessProfileId || '').trim();
    const threadType = String(chat.sessionMetadata?.threadType || '').trim();
    if (
      !voiceActive ||
      !normalizedSessionId ||
      !normalizedBusinessProfileId ||
      !isTutorEligibleThreadType(threadType) ||
      !Array.isArray(activeTutorTargets) ||
      activeTutorTargets.length === 0
    ) {
      if (!normalizedSessionId) {
        setupTutorContextSyncSignatureRef.current = '';
      }
      return;
    }

    const signature = JSON.stringify({
      sessionId: normalizedSessionId,
      businessProfileId: normalizedBusinessProfileId,
      opsDomain: voiceOpsDomain || null,
      taskId: voiceTaskId || null,
      contextId: voiceContextId || null,
      threadId: activeChatSessionId || null,
      sessionMetadata: sessionMetadataWithPlatformMode || null,
      tutorTargets: activeTutorTargets,
    });
    if (setupTutorContextSyncSignatureRef.current === signature) {
      return;
    }

    setupTutorContextSyncTimeoutRef.current = window.setTimeout(() => {
      setupTutorContextSyncSignatureRef.current = signature;
      void updateVoiceSessionContext({
        sessionId: normalizedSessionId,
        businessProfileId: normalizedBusinessProfileId,
        opsDomain: voiceOpsDomain,
        taskId: voiceTaskId || null,
        contextId: voiceContextId || null,
        threadId: activeChatSessionId || null,
        sessionMetadata: sessionMetadataWithPlatformMode,
        tutorTargets: activeTutorTargets,
      }).catch((error) => {
        if (setupTutorContextSyncSignatureRef.current === signature) {
          setupTutorContextSyncSignatureRef.current = '';
        }
        console.warn('[ContextStudio] setup tutor context sync failed', error);
      });
      setupTutorContextSyncTimeoutRef.current = null;
    }, 250);

    return () => {
      if (setupTutorContextSyncTimeoutRef.current !== null) {
        window.clearTimeout(setupTutorContextSyncTimeoutRef.current);
        setupTutorContextSyncTimeoutRef.current = null;
      }
    };
  }, [
    activeChatSessionId,
    publishBusinessProfileId,
    resolvedVoiceSessionId,
    sessionMetadataWithPlatformMode,
    activeTutorTargets,
    voiceActive,
    voiceContextId,
    voiceOpsDomain,
    voiceTaskId,
  ]);

  const effectiveVoicePhase = useMemo<AgentPhase>(() => {
    if (voiceAgentState.phase && voiceAgentState.phase !== 'ended') return voiceAgentState.phase;
    const phase = String(voiceHookPhase || '').trim().toLowerCase();
    if (
      phase === 'booting' ||
      phase === 'connecting' ||
      phase === 'listening' ||
      phase === 'thinking' ||
      phase === 'speaking' ||
      phase === 'awaiting_confirmation' ||
      phase === 'error' ||
      phase === 'ended'
    ) {
      return phase as AgentPhase;
    }
    return voiceActive ? 'connecting' : 'ended';
  }, [voiceAgentState.phase, voiceHookPhase]);

  const voiceControl = useMemo<VoiceComposerControl | undefined>(() => {
    if (!voiceModeVisible) return undefined;
    return {
      visible: true,
      actionable: voiceActionable,
      active: voiceSessionMode === 'conversation' && voiceActive,
      busy: voiceBusy,
      preview: voiceModePreview,
      title: voiceButtonTitle,
      helperText: voiceHelperText,
      onToggle: () => {
        toggleVoiceMode();
      },
    };
  }, [toggleVoiceMode, voiceActionable, voiceActive, voiceBusy, voiceButtonTitle, voiceHelperText, voiceModePreview, voiceModeVisible, voiceSessionMode]);

  const shouldAutoStartTutorVoice = shouldAutoStartTutorVoiceSession({
    explicitAutoStartVoice: chat.autoStartVoiceOnMount,
    threadType: String(chat.sessionMetadata?.threadType || '').trim(),
    tutorModeEnabled,
    voiceModeVisible,
  });
  const shouldAutoStartConversationVoice = Boolean(chat.autoStartVoiceOnMount);
  const shouldAutoStartPassiveTutor = shouldAutoStartTutorVoice && !shouldAutoStartConversationVoice;
  const voiceConversationActive = voiceSessionMode === 'conversation' && Boolean(voiceActive || resolvedVoiceSessionId);

  useEffect(() => {
    voiceConversationActiveRef.current = voiceConversationActive;
  }, [voiceConversationActive]);

  const [tutorSkippedTargetIds, setTutorSkippedTargetIds] = useState<Set<string>>(new Set());

  const clientTutorDirective = useTutorDirective({
    enabled: tutorModeEnabled,
    threadType: chat.sessionMetadata?.threadType,
    setupChecklist: chat.sessionMetadata?.setupChecklist,
    businessProfile: activeProfile,
    targets: activeTutorTargets,
    voiceTutor: voiceAgentState.tutor,
    skippedTargetIds: tutorSkippedTargetIds,
  });

  const tutorAvailableTargetIds = useMemo(() => {
    const skipped = tutorSkippedTargetIds;
    return (activeTutorTargets ?? []).map((t) => String(t.id || '')).filter((id) => id && !skipped.has(id));
  }, [activeTutorTargets, tutorSkippedTargetIds]);

  const { directive: resolvedTutorDirective, featureKey: tutorFeatureKey } = useTutorPlanner({
    enabled: tutorModeEnabled,
    businessProfileId: publishBusinessProfileId || null,
    route: location.pathname,
    availableTargetIds: tutorAvailableTargetIds,
    clientDirective: clientTutorDirective,
    voiceTutor: voiceAgentState.tutor,
  });

  const tutorOverlayVisible = Boolean(
    resolvedTutorDirective?.visible && resolvedTutorDirective?.targetId,
  );

  // Cross off a tutor target so the resolver advances to the next one
  const crossOffTutorTarget = useCallback((targetId: string | null | undefined) => {
    if (!targetId) return;
    setTutorSkippedTargetIds((prev) => {
      const next = new Set(prev);
      next.add(targetId);
      return next;
    });
  }, []);

  const handleTutorDismiss = useCallback(() => {
    crossOffTutorTarget(resolvedTutorDirective?.targetId);
    if (tutorFeatureKey && publishBusinessProfileId) {
      void import('@/lib/tutor/proficiency-events').then(({ reportTutorEvent }) =>
        reportTutorEvent(publishBusinessProfileId, tutorFeatureKey, 'dismissed'),
      );
    }
  }, [crossOffTutorTarget, resolvedTutorDirective?.targetId, tutorFeatureKey, publishBusinessProfileId]);

  // Auto-cross-off: when the user clicks anywhere inside a tutor target element,
  // mark it as followed so the cursor advances to the next feature.
  useEffect(() => {
    const targetId = resolvedTutorDirective?.targetId;
    if (!targetId || !tutorOverlayVisible) return;

    const handleClick = (e: MouseEvent) => {
      const targetEl = document.querySelector(`[data-tutor-target-id="${targetId}"]`);
      if (targetEl && targetEl.contains(e.target as Node)) {
        crossOffTutorTarget(targetId);
        if (tutorFeatureKey && publishBusinessProfileId) {
          void import('@/lib/tutor/proficiency-events').then(({ reportTutorEvent }) =>
            reportTutorEvent(publishBusinessProfileId, tutorFeatureKey, 'followed'),
          );
        }
      }
    };

    document.addEventListener('click', handleClick, true);
    return () => document.removeEventListener('click', handleClick, true);
  }, [crossOffTutorTarget, resolvedTutorDirective?.targetId, tutorOverlayVisible, tutorFeatureKey, publishBusinessProfileId]);

  const inlineCardsBlock = inlineCards ? (
    <div ref={inlineCardsContainerRef} className="relative">
      {inlineCards}
    </div>
  ) : null;

  useEffect(() => {
    voiceAutoStartAttemptedRef.current = false;
  }, [scopeKey, chat.autoStartVoiceOnMount, shouldAutoStartTutorVoice, shouldAutoStartPassiveTutor]);

  useEffect(() => {
    if (!shouldAutoStartTutorVoice) return;
    if (!voiceModeVisible) return;
    if (voiceBusy || voiceActive) return;
    if (voiceAutoStartAttemptedRef.current) return;
    voiceAutoStartAttemptedRef.current = true;
    if (shouldAutoStartConversationVoice) {
      toggleVoiceMode();
      return;
    }
    void startPassiveTutorMode();
  }, [
    chat.autoStartVoiceOnMount,
    shouldAutoStartConversationVoice,
    shouldAutoStartPassiveTutor,
    shouldAutoStartTutorVoice,
    startPassiveTutorMode,
    toggleVoiceMode,
    voiceActive,
    voiceBusy,
    voiceModeVisible,
  ]);

  useEffect(() => {
    if (voiceAgentState.artifacts.length === 0) {
      voiceArtifactHashesRef.current = {};
      return;
    }
    const activeIds = new Set<string>();
    for (let index = 0; index < voiceAgentState.artifacts.length; index += 1) {
      const artifact = voiceAgentState.artifacts[index];
      const artifactId = resolveVoiceArtifactEnvelopeId(artifact);
      activeIds.add(artifactId);
      const hash = JSON.stringify(artifact);
      if (voiceArtifactHashesRef.current[artifactId] === hash) continue;
      voiceArtifactHashesRef.current[artifactId] = hash;

      const normalizedMime =
        artifact.mimeType === 'application/vnd.stimulir.finance+json;v=1'
          ? 'application/vnd.stimulir.finance+json'
          : artifact.mimeType === 'application/vnd.stimulir.growth+json;v=1'
            ? 'application/vnd.stimulir.growth+json'
            : artifact.mimeType === 'application/vnd.stimulir.engineering+json;v=1'
              ? 'application/vnd.stimulir.engineering+json'
              : artifact.mimeType;

      const payload: ParsedArtifactPayload = {
        id: artifactId,
        identifier: artifactId,
        title: String(artifact.title || '').trim() || `Voice artifact ${index + 1}`,
        type: toArtifactType(normalizedMime),
        content: JSON.stringify(artifact.payload, null, 2),
      };
      const sourceSessionId = String(resolvedVoiceSessionId || voiceAgentState.sessionId || 'voice').trim();
      handleArtifactComplete(payload, `voice:${sourceSessionId}:${artifactId}`, { autoOpen: true });
    }

    Object.keys(voiceArtifactHashesRef.current).forEach((artifactId) => {
      if (!activeIds.has(artifactId)) {
        delete voiceArtifactHashesRef.current[artifactId];
      }
    });
  }, [handleArtifactComplete, resolvedVoiceSessionId, voiceAgentState.artifacts, voiceAgentState.sessionId]);

  const handleVoiceConfirmationDecision = useCallback(
    async (decision: 'approve' | 'reject') => {
      if (!resolvedVoiceSessionId || !businessProfileId || !voiceAgentState.pendingConfirmation) {
        return;
      }
      setVoiceConfirming(true);
      try {
        await sendVoiceSessionConfirmation({
          sessionId: resolvedVoiceSessionId,
          businessProfileId,
          confirmationId: voiceAgentState.pendingConfirmation.id,
          decision,
        });
        addToast(
          decision === 'approve' ? 'Voice action approved.' : 'Voice action rejected.',
          'success',
          1600
        );
      } catch (err: any) {
        const detail = describeContextStudioError(err, 'Failed to submit voice confirmation.');
        setLocalError(detail);
        addToast(detail, 'error');
      } finally {
        setVoiceConfirming(false);
      }
    },
    [addToast, businessProfileId, describeContextStudioError, resolvedVoiceSessionId, voiceAgentState.pendingConfirmation]
  );

  const handleSend = async () => {
    if (!input.trim()) return;
    setLocalError(null);

    const rawInput = scheduleFlag ? `[SCHEDULE] ${input}` : input;
    if (scheduleFlag) setScheduleFlag(false);
    setInput('');
    try {
      await sendContextPrompt(rawInput);
    } catch (sendErr: any) {
      const msg = describeContextStudioError(sendErr, 'Failed to send message from Context Studio');
      console.error('[ContextStudio] handleSend failed', {
        scopeKey,
        sessionId: session?.id,
        transport: chat.transport,
        message: msg,
      });
      setLocalError(msg);
      setInput(input);
    }
  };

  // Callback for inline widget sendPrompt() bridge — sends the prompt text as a new message
  const handleWidgetPrompt = useCallback(async (prompt: string) => {
    if (!prompt.trim()) return;
    try {
      await sendContextPrompt(prompt.trim());
    } catch (err) {
      console.error('[ContextStudio] widget sendPrompt failed:', err);
    }
  }, [sendContextPrompt]);

  const handleSuggestedPrompt = useCallback((promptChip: { prompt: string; action_type?: string }) => {
    const promptText = String(promptChip.prompt || '').trim();
    if (!promptText) return;
    setInput(promptText);
  }, []);

  useEffect(() => {
    if (!chat.initialPrompt) return;
    if (!chat.autoSendInitialPrompt) return;
    if (seededOnceRef.current) return;
    if (messages.length > 0 || isLoading || isStreaming) return;

    const run = async () => {
      seededOnceRef.current = true;
      if (!session) {
        const created = await createSession('chat', buildSessionContext());
        chat.onSessionCreated?.(created.id);
      }
      const processed = await processMentionsAndTools(chat.initialPrompt!);
      if (!processed.text) return;
      await sendMessage(processed.text, buildPinnedAttachmentsForSend(processed.extraPinnedAttachments), {
        attachmentsMode: 'pinned',
        systemPreamble: chat.systemPreamble,
      });
      setInput('');
    };

    run().catch((err) => {
      const msg = describeContextStudioError(err, 'Failed to auto-send initial prompt');
      console.error('[ContextStudio] auto prompt failed', {
        scopeKey,
        sessionId: session?.id,
        transport: chat.transport,
        message: msg,
      });
      setLocalError(msg);
      seededOnceRef.current = false;
    });
  }, [
    chat.autoSendInitialPrompt,
    chat.initialPrompt,
    chat.sessionMetadata,
    chat.sessionTopicId,
    chat.systemPreamble,
    buildSessionContext,
    describeContextStudioError,
    buildPinnedAttachmentsForSend,
    createSession,
    isLoading,
    isStreaming,
    messages.length,
    processMentionsAndTools,
    scopeKey,
    sendMessage,
    resolvedVoiceSessionId,
    session,
  ]);

  const chatError = localError || error || null;

  const handleConfirmPendingAction = useCallback(
    async (action: ActionProposal) => {
      const result = await executeAction(action);
      if (!result.success) {
        throw new Error(result.error || result.message || 'Failed to execute action');
      }
    },
    [executeAction]
  );

  const pendingActionCards =
    pendingActions.length > 0 ? (
      <div className="border-t border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-4 pt-4">
        <div className="mx-auto flex w-full max-w-3xl flex-col gap-3">
          {pendingActions.map((action, index) => (
            <ActionProposalCard
              key={`${action.action_type}:${action.target_id || index}:${action.title}`}
              action={action}
              onConfirm={handleConfirmPendingAction}
              onCancel={() => dismissAction(action)}
              disabled={isLoading || isStreaming}
            />
          ))}
        </div>
      </div>
    ) : null;

  const handleInlineOpenArtifact = useCallback((payload: ParsedArtifactPayload, sourceMessageId?: string) => {
    // For streaming cards with no content yet, open/create the live artifact shell
    // without forcing completion.
    if (!String(payload.content || '').trim()) {
      handleArtifactShell(payload, sourceMessageId);
      return;
    }

    handleArtifactComplete(payload, sourceMessageId, { autoOpen: true });
  }, [handleArtifactComplete, handleArtifactShell]);

  const extAppCardBlock =
    (extAppCards?.length ?? 0) > 0 ? (
      <ExtAppCardHost
        cards={extAppCards || []}
        onCardsChange={setExtAppCards}
        onOpenArtifact={(payload) => handleInlineOpenArtifact(payload, `extapp:${payload.identifier || payload.id || payload.title || 'artifact'}`)}
      />
    ) : null;

  const openArtifactMobile = useCallback(
    (artifactId: string) => {
      openArtifact(artifactId);
      if (isMobilePlatform) {
        setMode('chat_only');
      }
    },
    [isMobilePlatform, openArtifact, setMode]
  );

  const mobileArtifactIndex = useMemo(() => {
    if (!openArtifactId) return -1;
    return artifacts.findIndex((a) => a.id === openArtifactId);
  }, [artifacts, openArtifactId]);

  const mobileHasArtifacts = isMobilePlatform && Boolean(openArtifactRecord);
  const mobileCanGoPrev = mobileHasArtifacts && artifacts.length > 1 && mobileArtifactIndex > 0;
  const mobileCanGoNext = mobileHasArtifacts && artifacts.length > 1 && mobileArtifactIndex >= 0 && mobileArtifactIndex < artifacts.length - 1;

  const canonicalVoiceMessages = useMemo<AgentChatMessage[]>(() => {
    if (!voiceAgentState.transcript.length) return [];
    const voiceThreadSessionId =
      String(resolvedVoiceSessionId || voiceAgentState.sessionId || session?.id || '').trim() || 'voice';
    return voiceAgentState.transcript.map((turn) => ({
        id: `voice:${voiceThreadSessionId}:${turn.id}`,
        sessionId: voiceThreadSessionId,
        role: turn.role === 'system' || turn.role === 'tool' ? 'assistant' : turn.role,
        content: turn.content,
        status: turn.final ? 'complete' : 'streaming',
        createdAt: turn.startedAt || new Date().toISOString(),
        activity:
          !turn.final && turn.role === 'assistant'
            ? effectiveVoicePhase === 'thinking'
              ? 'Reasoning'
              : effectiveVoicePhase === 'speaking'
                ? 'Speaking'
                : undefined
            : undefined,
      }));
  }, [
    effectiveVoicePhase,
    resolvedVoiceSessionId,
    session?.id,
    voiceAgentState.sessionId,
    voiceAgentState.transcript,
  ]);

  const renderMessages = useMemo<AgentChatMessage[]>(() => {
    if (voiceConversationActive) return canonicalVoiceMessages;
    return messages;
  }, [canonicalVoiceMessages, messages, voiceConversationActive]);

  const latestAssistantDisplayIndex = useMemo(() => {
    for (let index = renderMessages.length - 1; index >= 0; index -= 1) {
      if (renderMessages[index]?.role === 'assistant') {
        return index;
      }
    }
    return -1;
  }, [renderMessages]);
  const shouldFloatComposer =
    !openSplit &&
    renderMessages.length === 0 &&
    pendingActions.length === 0 &&
    !inlineCards &&
    !voiceConversationActive &&
    !chatError &&
    chatInputRequests.length === 0;

  // ── Home screen greeting ─────────────────────────────────────────────────
  const homeGreeting = (() => {
    const md = (user?.user_metadata || {}) as Record<string, unknown>;
    const fullName = typeof md.full_name === 'string' ? md.full_name.trim() : '';
    const raw = fullName || (typeof user?.email === 'string' ? user.email.split('@')[0] : '') || '';
    const firstName = raw.split(/[\s._-]+/)[0] ?? '';
    const hour = new Date().getHours();
    const tod = hour < 12 ? 'morning' : hour < 17 ? 'afternoon' : 'evening';
    return firstName ? `Good ${tod}, ${firstName.charAt(0).toUpperCase() + firstName.slice(1)}` : `Good ${tod}`;
  })();

  const floatingSuggestedPromptsBlock = (
    <SuggestedPrompts
      prompts={emptyStatePrompts}
      hasMessages={messages.length > 0}
      onSelectPrompt={handleSuggestedPrompt}
      resolveTutorTargetId={(prompt) => workspaceTutorPromptTargetId(prompt.key)}
      className="mt-4 px-4 pb-2"
    />
  );

  useEffect(() => {
    const node = endRef.current as unknown as { scrollIntoView?: (opts?: any) => void } | null;
    if (typeof node?.scrollIntoView === 'function') {
      node.scrollIntoView({ behavior: 'smooth' });
    }
  }, [renderMessages, voiceAgentState.pendingConfirmation?.id]);

  /* Chat messages list (shared between split and chat-only) */
  const chatMessages = (
    <div className="min-h-0 flex-1 overflow-y-auto bg-[hsl(var(--chat-bg,30_25%_98%))]">
      {voiceConversationActive && resolvedVoiceSessionId ? (
        <div className="px-4 sm:px-5">
          <VoiceLiveShell
            sessionId={resolvedVoiceSessionId}
            phase={effectiveVoicePhase}
            helperText={voiceHelperText}
            busy={voiceBusy}
            onStop={() => {
              void stopVoiceMode()
            }}
          />
        </div>
      ) : null}
      {chatError ? (
        <div className="mx-auto mt-4 max-w-3xl whitespace-pre-line rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          {/* Defensive: chatError is typed string|null but combines `error`
            from the chat hook which can be poisoned by upstream callers that
            pass an axios error object. Never render React's default
            `[object Object]` — coerce non-strings to JSON so the user sees
            the actual failure detail. */}
          {describeContextStudioError(chatError, 'An unexpected error occurred.')}
        </div>
      ) : null}
      {chatInputLoading ? (
        <div className="mx-auto mt-4 max-w-3xl rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-4 py-3 text-sm text-[hsl(var(--chat-muted,30_10%_55%))]">
          Loading pending agent input requests...
        </div>
      ) : null}
      {chatInputRequests.length > 0 ? (
        <div className="mx-auto mt-4 flex w-full max-w-3xl flex-col gap-3">
          {chatInputRequests.map((request) => (
            <AgentInputForm
              key={request.id}
              request={request as any}
              onResponseAdded={() => {
                void refreshChatInputRequests();
              }}
            />
          ))}
        </div>
      ) : null}
      {renderMessages.map((msg, index) => (
        <div key={msg.id} className="space-y-2">
          <ChatMessage
            message={msg}
            isStreaming={msg.status === 'streaming' || (isStreaming && msg.role === 'assistant' && index === renderMessages.length - 1)}
            userInitials={userInitials}
            assistantAvatar="logo"
            onOpenArtifact={(payload) => handleInlineOpenArtifact(payload, msg.id)}
            onSendPrompt={handleWidgetPrompt}
            onExtAppCardsChange={setExtAppCards}
            extAppCards={msg.role === 'assistant' ? extAppCards : undefined}
            onEditMessage={editMessageAndBranch}
            onRegenerateMessage={regenerateMessageBranch}
            onSelectMessageVersion={selectMessageVersion}
          />
          {voiceAgentState.pendingConfirmation && index === latestAssistantDisplayIndex ? (
            <div className="mx-auto w-full max-w-3xl px-6 pb-2">
              <VoiceConfirmationCard
                pending={voiceAgentState.pendingConfirmation}
                confirming={voiceConfirming}
                onDecision={handleVoiceConfirmationDecision}
              />
            </div>
          ) : null}
        </div>
      ))}
      {voiceAgentState.pendingConfirmation && latestAssistantDisplayIndex < 0 ? (
        <div className="mx-auto mt-4 w-full max-w-3xl px-6">
          <VoiceConfirmationCard
            pending={voiceAgentState.pendingConfirmation}
            confirming={voiceConfirming}
            onDecision={handleVoiceConfirmationDecision}
          />
        </div>
      ) : null}
      <div ref={endRef} />
    </div>
  );

  return (
    <div
      className={cn(
        'context-studio',
        workspace.chromeVariant === 'ops' ? 'finance-ops-theme bg-background' : 'bg-[hsl(var(--chat-bg,30_25%_98%))]',
        layout.variant === 'fullpage' ? 'h-screen' : 'h-full'
      )}
    >
      <div className="flex h-full flex-col">
        {showHeader ? (
          <header
            className={cn(
              'flex items-center justify-between border-b',
              workspace.chromeVariant === 'ops'
                ? 'border-border bg-card'
                : 'border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] shadow-[var(--chat-shadow-sm)]',
              workspace.headerDensity === 'dense'
                ? 'gap-2 px-3 py-2'
                : workspace.headerDensity === 'compact'
                  ? 'gap-2.5 px-3 py-2.5 sm:px-4'
                  : 'gap-3 px-3 py-3 sm:px-5'
            )}
          >
            <div
              className={cn(
                'flex min-w-0 flex-[1_1_0] items-center',
                workspace.headerDensity === 'dense' ? 'gap-2' : 'gap-3'
              )}
            >
              {workspace.leftControls ? (
                workspace.leftControls
              ) : (
                <>
                  <div
                    className={cn(
                      'flex items-center justify-center bg-[hsl(var(--chat-surface,0_0%_100%))] shadow-[var(--chat-shadow-sm)] ring-1 ring-[hsl(var(--chat-border,0_0%_90%))]',
                      workspace.headerDensity === 'dense'
                        ? 'h-8 w-8 rounded-lg'
                        : workspace.headerDensity === 'compact'
                          ? 'h-[34px] w-[34px] rounded-xl'
                          : 'h-9 w-9 rounded-xl'
                    )}
                  >
                    <StimulirLogo to="/" size={workspace.headerDensity === 'dense' ? 18 : 22} />
                  </div>
                  <div className="min-w-0">
                    <p
                      className={cn(
                        'truncate font-semibold tracking-tight text-foreground',
                        workspace.headerDensity === 'dense'
                          ? 'text-[13px]'
                          : workspace.headerDensity === 'compact'
                            ? 'text-[13px]'
                            : 'text-sm'
                      )}
                    >
                      {workspace.title}
                    </p>
                    {workspace.subtitle && (
                      <p
                        className={cn(
                          'truncate font-medium text-[hsl(var(--chat-muted,30_10%_55%))]/60',
                          workspace.headerDensity === 'dense' ? 'text-[10px]' : 'text-[11px]'
                        )}
                      >
                        {workspace.subtitle}
                      </p>
                    )}
                  </div>
                </>
              )}
            </div>
            {workspace.centerControls ? (
              <div className="mx-3 flex shrink-0 items-center justify-center">
                {workspace.centerControls}
              </div>
            ) : null}
            <div
              className={cn(
                'flex min-w-0 flex-[1_1_0] items-center justify-end overflow-visible',
                workspace.chromeVariant === 'ops'
                  ? workspace.headerDensity === 'dense'
                    ? 'gap-1.5 flex-wrap'
                    : workspace.headerDensity === 'compact'
                      ? 'gap-2 flex-wrap'
                      : 'gap-2'
                  : workspace.headerDensity === 'dense'
                    ? 'gap-1.5 flex-wrap'
                    : 'gap-2 flex-wrap'
              )}
            >
              {workspace.rightControls}
              {workspace.showPanelToggle ? (
                <button
                  type="button"
                  onClick={() => {
                    if (isMobilePlatform) return;
                    if (mode === 'split_artifact' || mode === 'artifact_fullscreen') {
                      setMode('chat_only');
                      return;
                    }
                    const targetArtifactId = openArtifactId || artifacts[0]?.id || '';
                    if (!targetArtifactId) return;
                    openArtifactMobile(targetArtifactId);
                    setMode('split_artifact');
                  }}
                  disabled={isMobilePlatform || artifacts.length === 0}
                  className={cn(
                    'inline-flex items-center justify-center border text-foreground transition-colors',
                    workspace.chromeVariant === 'ops'
                      ? 'border-border bg-card hover:bg-secondary/60'
                      : 'border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] shadow-[var(--chat-shadow-sm)]',
                    workspace.headerDensity === 'dense'
                      ? 'h-8 w-8 rounded-lg'
                      : workspace.headerDensity === 'compact'
                        ? 'h-9 w-9 rounded-xl'
                        : 'h-10 w-10 rounded-xl',
                    artifacts.length === 0 || isMobilePlatform
                      ? 'cursor-not-allowed text-[hsl(var(--chat-muted,30_10%_55%))]/50'
                      : workspace.chromeVariant === 'ops'
                        ? ''
                        : 'hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]',
                    (mode === 'split_artifact' || mode === 'artifact_fullscreen') &&
                      (workspace.chromeVariant === 'ops'
                        ? 'ring-1 ring-primary/25'
                        : 'ring-1 ring-[hsl(var(--chat-accent,27_55%_63%))]/30')
                  )}
                  aria-label="Toggle artifact panel"
                  title={artifacts.length === 0 ? 'Artifact panel opens after the first artifact is generated' : 'Toggle artifact panel'}
                >
                  {mode === 'split_artifact' || mode === 'artifact_fullscreen' ? (
                    <PanelRightClose className="h-4 w-4" />
                  ) : (
                    <PanelRightOpen className="h-4 w-4" />
                  )}
                </button>
              ) : null}
              {workspace.onStartNewSession ? (
                <button
                  type="button"
                  onClick={workspace.onStartNewSession}
                  className={cn(
                    'inline-flex items-center justify-center transition-colors hover:text-foreground',
                    workspace.chromeVariant === 'ops'
                      ? 'border border-border bg-card text-muted-foreground hover:bg-secondary/60'
                      : 'text-[hsl(var(--chat-muted,30_10%_55%))] hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]',
                    workspace.headerDensity === 'dense'
                      ? 'h-7 w-7 rounded-lg'
                      : workspace.headerDensity === 'compact'
                        ? 'h-[30px] w-[30px] rounded-lg'
                        : 'h-8 w-8 rounded-xl'
                  )}
                  aria-label="Start new chat"
                  title="Start new chat"
                >
                  <Plus className="h-4 w-4" />
                </button>
              ) : null}
              {workspace.trailingControls}
              {artifacts.length > 0 && (
                <div ref={artifactMenuRef} className="relative">
                  <button
                    type="button"
                    onClick={() => setArtifactMenuOpen((v) => !v)}
                    className={cn(
                      'rounded-xl px-3 py-1.5 text-xs font-medium text-foreground transition-all',
                      workspace.chromeVariant === 'ops'
                        ? 'border border-border bg-card hover:bg-secondary/60'
                        : 'border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] shadow-[var(--chat-shadow-sm)] hover:border-[hsl(var(--chat-accent,27_55%_63%))]/30 hover:shadow-[var(--chat-shadow-md)]'
                    )}
                  >
                    Artifacts ({artifacts.length})
                  </button>
                  {artifactMenuOpen && (
                    <div
                      className={cn(
                        'absolute right-0 top-[calc(100%+8px)] z-50 w-[min(320px,calc(100vw-24px))] overflow-hidden rounded-2xl',
                        workspace.chromeVariant === 'ops'
                          ? 'border border-border bg-popover shadow-lg'
                          : 'border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] shadow-[var(--chat-shadow-lg)]'
                      )}
                    >
                      <div
                        className={cn(
                          'px-4 py-2.5',
                          workspace.chromeVariant === 'ops'
                            ? 'border-b border-border'
                            : 'border-b border-[hsl(var(--chat-border,30_15%_90%))]'
                        )}
                      >
                        <p className="text-xs font-semibold text-foreground">Artifacts</p>
                        <p
                          className={cn(
                            'text-[11px] font-medium',
                            workspace.chromeVariant === 'ops'
                              ? 'text-muted-foreground/70'
                              : 'text-[hsl(var(--chat-muted,30_10%_55%))]/70'
                          )}
                        >
                          Latest first
                        </p>
                      </div>
                      <div className="max-h-[360px] overflow-auto">
                        {artifacts.map((artifact) => (
                          <div
                            key={artifact.id}
                            className={cn(
                              'px-4 py-3 transition-colors',
                              workspace.chromeVariant === 'ops' ? 'hover:bg-secondary/60' : 'hover:bg-[hsl(var(--chat-bg,0_0%_98%))]',
                              openArtifactId === artifact.id &&
                                (workspace.chromeVariant === 'ops' ? 'bg-accent/70' : 'bg-[hsl(var(--chat-accent-soft,28_30%_95%))]/60')
                            )}
                          >
                            <button
                              type="button"
                              onClick={() => {
                                openArtifactMobile(artifact.id);
                                setArtifactMenuOpen(false);
                              }}
                              className="w-full text-left"
                            >
                              <div className="flex items-start justify-between gap-3">
                                <div className="min-w-0 flex-1">
                                  <p className="truncate text-[13px] font-semibold text-foreground">
                                    {artifact.title}
                                  </p>
                                  <p
                                    className={cn(
                                      'truncate text-[11px] font-medium',
                                      workspace.chromeVariant === 'ops'
                                        ? 'text-muted-foreground/70'
                                        : 'text-[hsl(var(--chat-muted,30_10%_55%))]/70'
                                    )}
                                  >
                                    {artifact.type} · v{artifact.version}
                                  </p>
                                </div>
                                <p
                                  className={cn(
                                    'flex-shrink-0 text-[11px] font-medium',
                                    workspace.chromeVariant === 'ops'
                                      ? 'text-muted-foreground/55'
                                      : 'text-[hsl(var(--chat-muted,30_10%_55%))]/55'
                                  )}
                                >
                                  {new Date(artifact.updatedAt).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                                </p>
                              </div>
                            </button>
                            {onPinArtifactToContext ? (
                              <div className="mt-2 flex justify-end">
                                <button
                                  type="button"
                                  onClick={() => onPinArtifactToContext(artifact)}
                                  className={cn(
                                    'rounded-lg px-2 py-1 text-[11px] font-semibold text-foreground',
                                    workspace.chromeVariant === 'ops'
                                      ? 'border border-border bg-card hover:bg-secondary/60'
                                      : 'border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]'
                                  )}
                                >
                                  Pin To Context
                                </button>
                              </div>
                            ) : null}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}
              {workspace.onExit && (
                <button
                  type="button"
                  onClick={workspace.onExit}
                  className={cn(
                    'inline-flex items-center justify-center transition-colors hover:text-foreground',
                    workspace.chromeVariant === 'ops'
                      ? 'border border-border bg-card text-muted-foreground hover:bg-secondary/60'
                      : 'text-[hsl(var(--chat-muted,30_10%_55%))] hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]',
                    workspace.headerDensity === 'dense'
                      ? 'h-7 w-7 rounded-lg'
                      : workspace.headerDensity === 'compact'
                        ? 'h-[30px] w-[30px] rounded-lg'
                        : 'h-8 w-8 rounded-xl'
                  )}
                  aria-label="Close"
                  title="Close"
                >
                  <X className="h-4 w-4" />
                </button>
              )}
            </div>
          </header>
        ) : null}

        {/* Main content */}
        <div className="min-h-0 flex-1">
          {mode === 'artifact_fullscreen' && openArtifactRecord && !isMobilePlatform ? (
            <ArtifactFullscreen
              artifact={openArtifactRecord}
              onExit={() => setMode(isMobilePlatform ? 'chat_only' : 'split_artifact')}
              onClose={closeArtifact}
              downloadActions={artifactDownloadActions}
              onRepairArtifact={handleRepairArtifact}
              onSaveArtifact={handleSaveArtifact}
              onPublish={onPinArtifactToContext}
              publishActions={artifactPublishActions}
              onPublishAction={handleArtifactPublishAction}
            />
          ) : openSplit ? (
            <Group
              id="context-studio-split"
              orientation="horizontal"
              className="h-full"
              defaultLayout={{
                chat: splitRatio * 100,
                artifact: (1 - splitRatio) * 100,
              }}
              onLayoutChanged={(layout) => {
                const chat = (layout as any).chat;
                if (typeof chat === 'number' && Number.isFinite(chat)) {
                  setSplitRatio(chat / 100);
                }
              }}
            >
              <Panel id="chat" minSize="22" maxSize="78" className="min-h-0">
                <div ref={tutorSurfaceContainerRef} className="relative flex h-full min-h-0 flex-col">
                  {chatMessages}
                  {inlineCardsBlock}
                  {/* ext-app cards now render inline within tool call blocks */}
                  {pendingActionCards}
                  <div data-tutor-target-id={WORKSPACE_TUTOR_TARGET_IDS.composer}>
                    <ChatInputArea
                      pinnedItems={mergedPinnedItems}
                      onRemovePinnedItem={handleRemovePinnedItem}
                      onClearPinnedItems={handleClearPinnedItems}
                      onReplaceRuntimeTaskPins={replaceRuntimeTaskPins}
                      pinnedTrayCollapsed={pinnedTrayCollapsed}
                      onTogglePinnedTray={() => setPinnedTrayCollapsed(!pinnedTrayCollapsed)}
                      input={input}
                      setInput={setInput}
                      handleSend={handleSend}
                      isLoading={isLoading}
                      isStreaming={isStreaming}
                      onStopStreaming={cancelStreaming}
                      queuedChatRuns={queuedChatRuns}
                      onEditQueuedChatRun={editQueuedChatRun}
                      onDeleteQueuedChatRun={deleteQueuedChatRun}
                      onAdvanceQueuedChatRun={advanceQueuedChatRun}
                      developerWorkerEnabled
                      developerWorkerAttached={developerWorkerAttached}
                      onEnsureDeveloperWorker={ensureDeveloperWorkerPinned}
                      onEnsureTool={ensureToolPinned}
                      availableTools={chat.availableTools}
                      toolTags={toolTags}
                      onInvokeTool={handleInvokeTool}
                      activeTool={activeTool}
                      isMobilePlatform={isMobilePlatform}
                      voiceControl={voiceControl}
                      onAttachFile={businessProfileId ? handleAttachChatFile : undefined}
                      attachmentUploadBusy={attachmentUploadBusy}
                      taskPickerBusinessProfileId={businessProfileId}
                      taskPickerTransport={chat.transport}
                      taskPickerMonthKey={chat.sessionMetadata?.monthKey}
                      onTaskPickerMonthChange={chat.onTaskPickerMonthChange}
                      taskPickerThreadType={chat.sessionMetadata?.threadType}
                      workspaceSwitchOptions={workspaceSwitchOptions}
                      currentWorkspaceKey={chat.transport}
                      onSwitchWorkspace={handleSwitchWorkspace}
                      executionTarget={executionTarget}
                      permissionProfile={permissionProfile}
                      localModeAllowed={localModeAllowed}
                      workspacePath={workspacePath}
                      onChangeExecutionTarget={handleChangeExecutionTarget}
                      onChangePermissionProfile={handleChangePermissionProfile}
                      continuityKey={chatInputContinuityKey}
                      scheduleFlag={scheduleFlag}
                      onScheduleFlagChange={setScheduleFlag}
                      reasoningEffort={reasoningEffort}
                      onChangeReasoningEffort={setReasoningEffort}
                    />
                  </div>
                  {tutorOverlayVisible ? (
                    <TutorModeOverlay
                      tutor={resolvedTutorDirective}
                      active={tutorOverlayVisible}
                      onDismiss={handleTutorDismiss}
                    />
                  ) : null}
                </div>
              </Panel>
              <Separator className="group relative h-full w-5 cursor-col-resize touch-none bg-transparent">
                <div className="pointer-events-none absolute inset-y-0 left-1/2 w-px -translate-x-1/2 bg-[hsl(var(--chat-border,30_15%_90%))] transition-colors group-hover:bg-[hsl(var(--chat-accent,27_55%_63%))]/50" />
                <div className="pointer-events-none absolute left-1/2 top-1/2 flex h-12 w-3 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] text-[hsl(var(--chat-muted,30_10%_55%))] shadow-[var(--chat-shadow-sm)] transition-all group-hover:border-[hsl(var(--chat-accent,27_55%_63%))]/40 group-hover:text-[hsl(var(--chat-accent,27_55%_63%))]">
                  <GripVertical className="h-3 w-3" />
                </div>
              </Separator>
              <Panel id="artifact" minSize="22" maxSize="78" className="min-h-0" data-tutor-target-id="workspace.artifact.pane">
                <ArtifactPane
                  artifact={openArtifactRecord}
                  onClose={closeArtifact}
                  onExpand={() => setMode('artifact_fullscreen')}
                  downloadActions={artifactDownloadActions}
                  onRepairArtifact={handleRepairArtifact}
                  onSaveArtifact={handleSaveArtifact}
                  onPublish={onPinArtifactToContext}
                  publishActions={artifactPublishActions}
                  onPublishAction={handleArtifactPublishAction}
                />
              </Panel>
            </Group>
          ) : (
            <div ref={tutorSurfaceContainerRef} className="relative flex h-full min-h-0 flex-col">
              {shouldFloatComposer ? (
                <div className="flex min-h-0 flex-1 items-center justify-center overflow-y-auto px-4 sm:px-6">
                  <div className="w-full max-w-2xl -mt-16">
                    {/* ── Home screen greeting ── */}
                    <motion.div
                      key="home-greeting"
                      className="mb-8 flex flex-col items-center gap-1 text-center"
                      initial={{ opacity: 0, y: 16 }}
                      animate={{ opacity: 1, y: 0 }}
                      transition={{ duration: 0.45, ease: 'easeOut' }}
                    >
                      <div className="mb-1 flex items-center justify-center gap-2.5">
                        <img src="/icon-48.png" alt="" className="h-8 w-8 opacity-80" />
                        <h1 className="text-3xl font-semibold tracking-tight text-foreground">
                          {homeGreeting}
                        </h1>
                      </div>
                    </motion.div>
                    <div data-tutor-target-id={WORKSPACE_TUTOR_TARGET_IDS.composer}>
                      <ChatInputArea
                      pinnedItems={mergedPinnedItems}
                      onRemovePinnedItem={handleRemovePinnedItem}
                      onClearPinnedItems={handleClearPinnedItems}
                      onReplaceRuntimeTaskPins={replaceRuntimeTaskPins}
                      pinnedTrayCollapsed={pinnedTrayCollapsed}
                      onTogglePinnedTray={() => setPinnedTrayCollapsed(!pinnedTrayCollapsed)}
                      input={input}
                      setInput={setInput}
                      handleSend={handleSend}
                      isLoading={isLoading}
                      isStreaming={isStreaming}
                      onStopStreaming={cancelStreaming}
                      queuedChatRuns={queuedChatRuns}
                      onEditQueuedChatRun={editQueuedChatRun}
                      onDeleteQueuedChatRun={deleteQueuedChatRun}
                      onAdvanceQueuedChatRun={advanceQueuedChatRun}
                      developerWorkerEnabled
                      developerWorkerAttached={developerWorkerAttached}
                      onEnsureDeveloperWorker={ensureDeveloperWorkerPinned}
                      onEnsureTool={ensureToolPinned}
                      availableTools={chat.availableTools}
                      toolTags={toolTags}
                      onInvokeTool={handleInvokeTool}
                      activeTool={activeTool}
                      isMobilePlatform={isMobilePlatform}
                      voiceControl={voiceControl}
                      onAttachFile={businessProfileId ? handleAttachChatFile : undefined}
                      attachmentUploadBusy={attachmentUploadBusy}
                      taskPickerBusinessProfileId={businessProfileId}
                      taskPickerTransport={chat.transport}
                      taskPickerMonthKey={chat.sessionMetadata?.monthKey}
                      onTaskPickerMonthChange={chat.onTaskPickerMonthChange}
                      taskPickerThreadType={chat.sessionMetadata?.threadType}
                      workspaceSwitchOptions={workspaceSwitchOptions}
                      currentWorkspaceKey={chat.transport}
                      onSwitchWorkspace={handleSwitchWorkspace}
                      executionTarget={executionTarget}
                      permissionProfile={permissionProfile}
                      localModeAllowed={localModeAllowed}
                      workspacePath={workspacePath}
                      onChangeExecutionTarget={handleChangeExecutionTarget}
                      onChangePermissionProfile={handleChangePermissionProfile}
                      continuityKey={chatInputContinuityKey}
                      layoutStyle="floating"
                      scheduleFlag={scheduleFlag}
                      onScheduleFlagChange={setScheduleFlag}
                      reasoningEffort={reasoningEffort}
                      onChangeReasoningEffort={setReasoningEffort}
                    />
                    </div>
                    {floatingSuggestedPromptsBlock}
                  </div>
                </div>
              ) : (
                <>
                  {chatMessages}
                  {inlineCardsBlock}
                  {/* ext-app cards now render inline within tool call blocks */}
                  {pendingActionCards}
                  <div data-tutor-target-id={WORKSPACE_TUTOR_TARGET_IDS.composer}>
                    <ChatInputArea
                      pinnedItems={mergedPinnedItems}
                      onRemovePinnedItem={handleRemovePinnedItem}
                      onClearPinnedItems={handleClearPinnedItems}
                      onReplaceRuntimeTaskPins={replaceRuntimeTaskPins}
                      pinnedTrayCollapsed={pinnedTrayCollapsed}
                      onTogglePinnedTray={() => setPinnedTrayCollapsed(!pinnedTrayCollapsed)}
                      input={input}
                      setInput={setInput}
                      handleSend={handleSend}
                      isLoading={isLoading}
                      isStreaming={isStreaming}
                      onStopStreaming={cancelStreaming}
                      queuedChatRuns={queuedChatRuns}
                      onEditQueuedChatRun={editQueuedChatRun}
                      onDeleteQueuedChatRun={deleteQueuedChatRun}
                      onAdvanceQueuedChatRun={advanceQueuedChatRun}
                      developerWorkerEnabled
                      developerWorkerAttached={developerWorkerAttached}
                      onEnsureDeveloperWorker={ensureDeveloperWorkerPinned}
                      onEnsureTool={ensureToolPinned}
                      availableTools={chat.availableTools}
                      toolTags={toolTags}
                      onInvokeTool={handleInvokeTool}
                      activeTool={activeTool}
                      isMobilePlatform={isMobilePlatform}
                      voiceControl={voiceControl}
                      onAttachFile={businessProfileId ? handleAttachChatFile : undefined}
                      attachmentUploadBusy={attachmentUploadBusy}
                      taskPickerBusinessProfileId={businessProfileId}
                      taskPickerTransport={chat.transport}
                      taskPickerMonthKey={chat.sessionMetadata?.monthKey}
                      onTaskPickerMonthChange={chat.onTaskPickerMonthChange}
                      taskPickerThreadType={chat.sessionMetadata?.threadType}
                      workspaceSwitchOptions={workspaceSwitchOptions}
                      currentWorkspaceKey={chat.transport}
                      onSwitchWorkspace={handleSwitchWorkspace}
                      executionTarget={executionTarget}
                      permissionProfile={permissionProfile}
                      localModeAllowed={localModeAllowed}
                      workspacePath={workspacePath}
                      onChangeExecutionTarget={handleChangeExecutionTarget}
                      onChangePermissionProfile={handleChangePermissionProfile}
                      continuityKey={chatInputContinuityKey}
                      scheduleFlag={scheduleFlag}
                      onScheduleFlagChange={setScheduleFlag}
                      reasoningEffort={reasoningEffort}
                      onChangeReasoningEffort={setReasoningEffort}
                    />
                  </div>
                </>
              )}
              {tutorOverlayVisible ? (
                <TutorModeOverlay
                  tutor={resolvedTutorDirective}
                  active={tutorOverlayVisible}
                  onDismiss={handleTutorDismiss}
                />
              ) : null}
            </div>
          )}
        </div>

        {/* Mobile: artifact opens as bottom drawer (no Docs) */}
        <AnimatePresence>
          {mobileHasArtifacts && openArtifactRecord ? (
            <>
              <motion.div
                key="artifact-backdrop"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                className="fixed inset-0 z-40 bg-black/20"
                onClick={closeArtifact}
              />
              <motion.div
                key="artifact-drawer"
                initial={{ y: 40, opacity: 0 }}
                animate={{ y: 0, opacity: 1 }}
                exit={{ y: 40, opacity: 0 }}
                transition={{ type: 'spring', stiffness: 320, damping: 32 }}
                className="fixed inset-x-0 bottom-0 z-50 h-[88dvh] overflow-hidden rounded-t-3xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] shadow-[var(--chat-shadow-lg)] pb-[calc(env(safe-area-inset-bottom)+12px)]"
              >
                <div className="flex h-full min-h-0 flex-col">
                  <div className="flex items-center justify-between gap-2 border-b border-[hsl(var(--chat-border,30_15%_90%))] px-4 py-3">
                    <button
                      type="button"
                      onClick={() => {
                        if (!mobileCanGoPrev) return;
                        const prevId = artifacts[mobileArtifactIndex - 1]?.id;
                        if (prevId) openArtifactMobile(prevId);
                      }}
                      disabled={!mobileCanGoPrev}
                      className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] text-foreground disabled:opacity-40"
                      aria-label="Previous artifact"
                      title="Previous"
                    >
                      <ChevronLeft className="h-4 w-4" />
                    </button>

                    <div className="min-w-0 flex-1 text-center">
                      <div className="truncate text-sm font-semibold text-foreground">{openArtifactRecord.title}</div>
                      <div className="text-[11px] font-medium text-[hsl(var(--chat-muted,30_10%_55%))]/70">
                        {openArtifactRecord.type}
                        {artifacts.length > 1 && mobileArtifactIndex >= 0 ? ` · ${mobileArtifactIndex + 1}/${artifacts.length}` : ''}
                      </div>
                    </div>

                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          if (!mobileCanGoNext) return;
                          const nextId = artifacts[mobileArtifactIndex + 1]?.id;
                          if (nextId) openArtifactMobile(nextId);
                        }}
                        disabled={!mobileCanGoNext}
                        className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] text-foreground disabled:opacity-40"
                        aria-label="Next artifact"
                        title="Next"
                      >
                        <ChevronRight className="h-4 w-4" />
                      </button>
                      <button
                        type="button"
                        onClick={closeArtifact}
                        className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] text-foreground"
                        aria-label="Close artifact"
                        title="Close"
                      >
                        <X className="h-4 w-4" />
                      </button>
                    </div>
                  </div>

                  <div className="min-h-0 flex-1 overflow-hidden">
                    <ArtifactContent
                      artifact={openArtifactRecord}
                      onRepairArtifact={handleRepairArtifact}
                      onSaveArtifact={handleSaveArtifact}
                    />
                  </div>
                </div>
              </motion.div>
            </>
          ) : null}
        </AnimatePresence>
      </div>
    </div>
  );
}
