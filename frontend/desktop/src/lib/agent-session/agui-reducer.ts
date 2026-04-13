import {
  EMPTY_VOICE_SESSION_STATE,
  EMPTY_VOICE_TUTOR_STATE,
  type AgentActivityItem,
  type AgentArtifactEnvelope,
  type AgentConfirmationRequest,
  type AgentPhase,
  type AgentTranscriptRole,
  type AgentTranscriptTurn,
  type VoiceTutorAction,
  type VoiceTutorState,
  type VoiceSessionState,
  cloneVoiceSessionState,
} from './agui-state';

type DeltaOperation =
  | {
      op?: string;
      type?: string;
      path?: string;
      value?: unknown;
      item?: unknown;
      index?: number;
    }
  | Record<string, unknown>;

type SessionSnapshotLike = {
  sessionId?: string | null;
  session_id?: string | null;
  threadId?: string | null;
  thread_id?: string | null;
  phase?: string | null;
  transcript?: unknown;
  artifacts?: unknown;
  activity?: unknown;
  tutor?: unknown;
  pendingConfirmation?: unknown;
  pending_confirmation?: unknown;
  lastError?: string | null;
  last_error?: string | null;
};

type EventPayloadLike = {
  type?: string;
  event?: string;
  data?: unknown;
  payload?: unknown;
} & Record<string, unknown>;

const VALID_PHASES: AgentPhase[] = [
  'booting',
  'connecting',
  'listening',
  'thinking',
  'speaking',
  'awaiting_confirmation',
  'error',
  'ended',
];

function toRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

function toString(value: unknown): string | undefined {
  return typeof value === 'string' ? value : undefined;
}

function normalizePhase(value: unknown): AgentPhase {
  const phase = typeof value === 'string' ? value.trim().toLowerCase() : '';
  return VALID_PHASES.includes(phase as AgentPhase) ? (phase as AgentPhase) : 'connecting';
}

function toTransport(value: unknown): 'text' | 'voice' {
  return typeof value === 'string' && value.trim().toLowerCase() === 'voice' ? 'voice' : 'text';
}

function toRole(value: unknown): AgentTranscriptRole {
  const role = typeof value === 'string' ? value.trim().toLowerCase() : '';
  switch (role) {
    case 'assistant':
    case 'system':
    case 'tool':
      return role;
    default:
      return 'user';
  }
}

function toTranscriptTurn(value: unknown): AgentTranscriptTurn | null {
  const record = toRecord(value);
  if (!record) {
    return null;
  }

  const id = toString(record.id) ?? toString(record.turnId) ?? toString(record.turn_id);
  if (!id) {
    return null;
  }

  const startedAt =
    toString(record.startedAt) ??
    toString(record.started_at) ??
    toString(record.createdAt) ??
    toString(record.created_at) ??
    new Date().toISOString();

  const artifactIdsValue = Array.isArray(record.artifactIds)
    ? record.artifactIds
    : Array.isArray(record.artifact_ids)
      ? record.artifact_ids
      : [];

  return {
    id,
    role: toRole(record.role),
    transport: toTransport(record.transport),
    content: toString(record.content) ?? '',
    final: Boolean(record.final ?? record.isFinal),
    startedAt,
    completedAt:
      toString(record.completedAt) ?? toString(record.completed_at) ?? null,
    artifactIds: artifactIdsValue
      .map((item) => (typeof item === 'string' ? item : null))
      .filter((item): item is string => Boolean(item)),
    confirmationId:
      toString(record.confirmationId) ?? toString(record.confirmation_id) ?? null,
  };
}

function toArtifactEnvelope(value: unknown): AgentArtifactEnvelope | null {
  const record = toRecord(value);
  if (!record) {
    return null;
  }

  const id = toString(record.id) ?? toString(record.artifactId) ?? toString(record.artifact_id);
  if (!id) {
    return null;
  }

  const payload = toRecord(record.payload) ?? {};

  return {
    id,
    mimeType:
      toString(record.mimeType) ??
      toString(record.mime_type) ??
      'application/vnd.stimulir.finance+json;v=1',
    title: toString(record.title) ?? toString(payload.title) ?? id,
    version: 1,
    payload,
  };
}

function toActivityItem(value: unknown): AgentActivityItem | null {
  const record = toRecord(value);
  if (!record) {
    return null;
  }

  const id = toString(record.id);
  const label = toString(record.label);
  const state = toString(record.state);
  if (!id || !label || !state) {
    return null;
  }

  if (!['queued', 'running', 'completed', 'failed'].includes(state)) {
    return null;
  }

  return {
    id,
    label,
    state: state as AgentActivityItem['state'],
    detail: toString(record.detail) ?? null,
  };
}

function toConfirmation(value: unknown): AgentConfirmationRequest | null {
  const record = toRecord(value);
  if (!record) {
    return null;
  }

  const id = toString(record.id) ?? toString(record.confirmationId) ?? toString(record.confirmation_id);
  const title = toString(record.title) ?? 'Confirm action';
  const body = toString(record.body) ?? '';
  if (!id) {
    return null;
  }

  return {
    id,
    title,
    body,
    approveLabel: toString(record.approveLabel) ?? toString(record.approve_label) ?? 'Approve',
    rejectLabel: toString(record.rejectLabel) ?? toString(record.reject_label) ?? 'Reject',
    metadata: toRecord(record.metadata) ?? undefined,
  };
}

function toTutorAction(value: unknown): VoiceTutorAction {
  const action = typeof value === 'string' ? value.trim().toLowerCase() : '';
  if (action === 'point' || action === 'click' || action === 'type' || action === 'scroll') {
    return action;
  }
  return 'idle';
}

function toNumber(value: unknown, fallback: number): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : fallback;
}

function toTutorState(value: unknown): VoiceTutorState | null {
  const record = toRecord(value);
  if (!record) {
    return null;
  }

  return {
    visible: Boolean(record.visible ?? record.active ?? true),
    targetId:
      toString(record.targetId) ?? toString(record.target_id) ?? null,
    instruction:
      toString(record.instruction) ?? toString(record.message) ?? null,
    action: toTutorAction(record.action),
    offsetX: toNumber(record.offsetX ?? record.offset_x, 0),
    offsetY: toNumber(record.offsetY ?? record.offset_y, 0),
    spotlightPadding: toNumber(
      record.spotlightPadding ?? record.spotlight_padding,
      EMPTY_VOICE_TUTOR_STATE.spotlightPadding,
    ),
  };
}

export function toVoiceSessionStateSnapshot(value: unknown): VoiceSessionState {
  const record = toRecord(value) as SessionSnapshotLike | null;
  if (!record) {
    return EMPTY_VOICE_SESSION_STATE;
  }

  return {
    sessionId: record.sessionId ?? record.session_id ?? '',
    threadId: record.threadId ?? record.thread_id ?? '',
    phase: normalizePhase(record.phase),
    transcript: Array.isArray(record.transcript)
      ? record.transcript.map(toTranscriptTurn).filter((item): item is AgentTranscriptTurn => Boolean(item))
      : [],
    artifacts: Array.isArray(record.artifacts)
      ? record.artifacts.map(toArtifactEnvelope).filter((item): item is AgentArtifactEnvelope => Boolean(item))
      : [],
    activity: Array.isArray(record.activity)
      ? record.activity.map(toActivityItem).filter((item): item is AgentActivityItem => Boolean(item))
      : [],
    tutor: toTutorState(record.tutor),
    pendingConfirmation: toConfirmation(
      record.pendingConfirmation ?? record.pending_confirmation ?? null,
    ),
    lastError: record.lastError ?? record.last_error ?? null,
  };
}

function ensureTurnDraft(
  transcript: AgentTranscriptTurn[],
  id: string,
  role: AgentTranscriptRole,
  startedAt: string,
): AgentTranscriptTurn {
  const existing = transcript.find((turn) => turn.id === id);
  if (existing) {
    return existing;
  }

  const draft: AgentTranscriptTurn = {
    id,
    role,
    transport: 'voice',
    content: '',
    final: false,
    startedAt,
    completedAt: null,
    artifactIds: [],
    confirmationId: null,
  };
  transcript.push(draft);
  return draft;
}

function upsertArtifact(artifacts: AgentArtifactEnvelope[], artifact: AgentArtifactEnvelope) {
  const index = artifacts.findIndex((candidate) => candidate.id === artifact.id);
  if (index >= 0) {
    artifacts[index] = artifact;
    return;
  }
  artifacts.push(artifact);
}

function applyVoiceDeltaOperation(next: VoiceSessionState, operation: DeltaOperation) {
  const op = typeof operation.op === 'string' ? operation.op : typeof operation.type === 'string' ? operation.type : '';
  const path = typeof operation.path === 'string' ? operation.path : '';
  if (!op || !path) {
    return;
  }

  const normalizedPath = path
    .replace(/\//g, '.')
    .replace(/\[(\d+)\]/g, '.$1')
    .replace(/^\./, '');
  const segments = normalizedPath.split('.').filter(Boolean);
  if (segments.length === 0) {
    return;
  }

  if (segments[0] === 'phase' && (op === 'replace' || op === 'set')) {
    next.phase = normalizePhase(operation.value);
    return;
  }

  if (segments[0] === 'lastError' || segments[0] === 'last_error') {
    if (op === 'remove') {
      next.lastError = null;
    } else if (op === 'replace' || op === 'set') {
      next.lastError = toString(operation.value) ?? null;
    }
    return;
  }

  if (segments[0] === 'pendingConfirmation' || segments[0] === 'pending_confirmation') {
    if (op === 'remove') {
      next.pendingConfirmation = null;
    } else if (op === 'replace' || op === 'set') {
      next.pendingConfirmation = toConfirmation(operation.value);
    }
    return;
  }

  if (segments[0] === 'tutor') {
    if (op === 'remove') {
      next.tutor = null;
      return;
    }
    if ((op === 'replace' || op === 'set') && segments.length === 1) {
      next.tutor = toTutorState(operation.value);
      return;
    }

    const tutor = next.tutor
      ? { ...next.tutor }
      : { ...EMPTY_VOICE_TUTOR_STATE };
    const field = segments[1];
    if (!field) {
      next.tutor = tutor;
      return;
    }

    if ((field === 'visible' || field === 'active') && (op === 'replace' || op === 'set')) {
      tutor.visible = Boolean(operation.value);
      next.tutor = tutor;
      return;
    }

    if ((field === 'targetId' || field === 'target_id') && (op === 'replace' || op === 'set')) {
      tutor.targetId = toString(operation.value) ?? null;
      next.tutor = tutor;
      return;
    }

    if ((field === 'instruction' || field === 'message') && (op === 'replace' || op === 'set')) {
      tutor.instruction = toString(operation.value) ?? null;
      next.tutor = tutor;
      return;
    }

    if (field === 'action' && (op === 'replace' || op === 'set')) {
      tutor.action = toTutorAction(operation.value);
      next.tutor = tutor;
      return;
    }

    if ((field === 'offsetX' || field === 'offset_x') && (op === 'replace' || op === 'set')) {
      tutor.offsetX = toNumber(operation.value, tutor.offsetX);
      next.tutor = tutor;
      return;
    }

    if ((field === 'offsetY' || field === 'offset_y') && (op === 'replace' || op === 'set')) {
      tutor.offsetY = toNumber(operation.value, tutor.offsetY);
      next.tutor = tutor;
      return;
    }

    if (
      (field === 'spotlightPadding' || field === 'spotlight_padding') &&
      (op === 'replace' || op === 'set')
    ) {
      tutor.spotlightPadding = toNumber(operation.value, tutor.spotlightPadding);
      next.tutor = tutor;
    }
    return;
  }

  if (segments[0] === 'artifacts') {
    if (op === 'append') {
      const artifact = toArtifactEnvelope(operation.item ?? operation.value);
      if (artifact) {
        upsertArtifact(next.artifacts, artifact);
      }
      return;
    }
    if ((op === 'replace' || op === 'set') && segments.length === 2 && /^\d+$/.test(segments[1])) {
      const artifact = toArtifactEnvelope(operation.value);
      if (artifact) {
        const index = Number(segments[1]);
        next.artifacts[index] = artifact;
      }
      return;
    }
    return;
  }

  if (segments[0] === 'activity') {
    if (op === 'append') {
      const item = toActivityItem(operation.item ?? operation.value);
      if (item) {
        const index = next.activity.findIndex((candidate) => candidate.id === item.id);
        if (index >= 0) {
          next.activity[index] = item;
        } else {
          next.activity.push(item);
        }
      }
      return;
    }
    if ((op === 'replace' || op === 'set') && segments.length === 2 && /^\d+$/.test(segments[1])) {
      const item = toActivityItem(operation.value);
      if (item) {
        next.activity[Number(segments[1])] = item;
      }
      return;
    }
    return;
  }

  if (segments[0] !== 'transcript' || segments.length < 2 || !/^\d+$/.test(segments[1])) {
    return;
  }

  const index = Number(segments[1]);
  const current = next.transcript[index];
  const turnId =
    toString(operation.value && toRecord(operation.value)?.id) ??
    current?.id ??
    `voice-turn-${index}`;
  const turn = ensureTurnDraft(
    next.transcript,
    turnId,
    current?.role ?? 'assistant',
    current?.startedAt ?? new Date().toISOString(),
  );

  if (segments.length === 2 && (op === 'replace' || op === 'set')) {
    const fullTurn = toTranscriptTurn(operation.value);
    if (fullTurn) {
      next.transcript[index] = fullTurn;
    }
    return;
  }

  const field = segments[2];
  if (!field) {
    return;
  }

  if (field === 'content') {
    if (op === 'append') {
      turn.content = `${turn.content}${toString(operation.value) ?? ''}`;
    } else if (op === 'replace' || op === 'set') {
      turn.content = toString(operation.value) ?? '';
    }
    return;
  }

  if (field === 'role' && (op === 'replace' || op === 'set')) {
    turn.role = toRole(operation.value);
    return;
  }

  if (field === 'transport' && (op === 'replace' || op === 'set')) {
    turn.transport = toTransport(operation.value);
    return;
  }

  if (field === 'final' && (op === 'replace' || op === 'set')) {
    turn.final = Boolean(operation.value);
    return;
  }

  if ((field === 'completedAt' || field === 'completed_at') && (op === 'replace' || op === 'set')) {
    turn.completedAt = toString(operation.value) ?? null;
    return;
  }

  if ((field === 'confirmationId' || field === 'confirmation_id') && (op === 'replace' || op === 'set')) {
    turn.confirmationId = toString(operation.value) ?? null;
    return;
  }

  if ((field === 'artifactIds' || field === 'artifact_ids') && Array.isArray(operation.value)) {
    turn.artifactIds = operation.value
      .map((item) => (typeof item === 'string' ? item : null))
      .filter((item): item is string => Boolean(item));
  }
}

function eventTypeOf(event: unknown): string {
  const record = toRecord(event) as EventPayloadLike | null;
  if (!record) {
    return '';
  }
  return toString(record.type) ?? toString(record.event) ?? '';
}

function eventPayloadOf(event: unknown): unknown {
  const record = toRecord(event) as EventPayloadLike | null;
  if (!record) {
    return null;
  }
  return record.data ?? record.payload ?? null;
}

export function reduceVoiceAgentEvent(
  state: VoiceSessionState,
  event: unknown,
): VoiceSessionState {
  const type = eventTypeOf(event);
  const payload = eventPayloadOf(event);

  switch (type) {
    case 'RUN_STARTED': {
      const base = cloneVoiceSessionState(EMPTY_VOICE_SESSION_STATE);
      const record = toRecord(payload);
      if (record) {
        base.sessionId = toString(record.sessionId) ?? toString(record.session_id) ?? state.sessionId;
        base.threadId = toString(record.threadId) ?? toString(record.thread_id) ?? state.threadId;
      }
      base.phase = 'connecting';
      return base;
    }

    case 'STATE_SNAPSHOT': {
      const snapshot = toVoiceSessionStateSnapshot(payload);
      return {
        ...snapshot,
        sessionId: snapshot.sessionId || state.sessionId,
        threadId: snapshot.threadId || state.threadId,
      };
    }

    case 'STATE_DELTA': {
      const next = cloneVoiceSessionState(state);
      const operations = Array.isArray(payload)
        ? payload
        : Array.isArray(toRecord(payload)?.operations)
          ? (toRecord(payload)?.operations as unknown[])
          : [];
      operations.forEach((operation) => applyVoiceDeltaOperation(next, operation as DeltaOperation));
      return next;
    }

    case 'TEXT_MESSAGE_START': {
      const record = toRecord(payload);
      if (!record) {
        return state;
      }
      const next = cloneVoiceSessionState(state);
      const id =
        toString(record.id) ??
        toString(record.turnId) ??
        toString(record.turn_id) ??
        `voice-turn-${Date.now()}`;
      const turn = ensureTurnDraft(
        next.transcript,
        id,
        toRole(record.role ?? 'assistant'),
        toString(record.startedAt) ??
          toString(record.started_at) ??
          new Date().toISOString(),
      );
      turn.transport = toTransport(record.transport ?? 'voice');
      turn.content = '';
      turn.final = false;
      turn.completedAt = null;
      return next;
    }

    case 'TEXT_MESSAGE_CONTENT': {
      const record = toRecord(payload);
      if (!record) {
        return state;
      }
      const next = cloneVoiceSessionState(state);
      const id =
        toString(record.id) ??
        toString(record.turnId) ??
        toString(record.turn_id);
      if (!id) {
        return state;
      }
      const turn = ensureTurnDraft(next.transcript, id, toRole(record.role), new Date().toISOString());
      turn.content = `${turn.content}${toString(record.content) ?? toString(record.delta) ?? ''}`;
      turn.transport = toTransport(record.transport ?? turn.transport);
      return next;
    }

    case 'TEXT_MESSAGE_END': {
      const record = toRecord(payload);
      if (!record) {
        return state;
      }
      const next = cloneVoiceSessionState(state);
      const id =
        toString(record.id) ??
        toString(record.turnId) ??
        toString(record.turn_id);
      if (!id) {
        return state;
      }
      const turn = ensureTurnDraft(next.transcript, id, toRole(record.role), new Date().toISOString());
      turn.final = true;
      turn.completedAt =
        toString(record.completedAt) ??
        toString(record.completed_at) ??
        new Date().toISOString();
      if (typeof record.content === 'string') {
        turn.content = record.content;
      }
      if (Array.isArray(record.artifactIds)) {
        turn.artifactIds = record.artifactIds
          .map((item) => (typeof item === 'string' ? item : null))
          .filter((item): item is string => Boolean(item));
      }
      return next;
    }

    case 'TUTOR_STATE_SNAPSHOT': {
      const next = cloneVoiceSessionState(state);
      next.tutor = toTutorState(payload);
      return next;
    }

    case 'TUTOR_POINTER': {
      const next = cloneVoiceSessionState(state);
      next.tutor = toTutorState(payload);
      return next;
    }

    case 'TUTOR_CLEAR': {
      const next = cloneVoiceSessionState(state);
      next.tutor = null;
      return next;
    }

    case 'RUN_ERROR': {
      const next = cloneVoiceSessionState(state);
      next.phase = 'error';
      next.lastError =
        toString(payload) ??
        toString(toRecord(payload)?.message) ??
        toString(toRecord(payload)?.error) ??
        'Voice session failed';
      return next;
    }

    default:
      return state;
  }
}

export function resolveVoiceArtifactEnvelopeId(artifact: AgentArtifactEnvelope): string {
  return artifact.id;
}
