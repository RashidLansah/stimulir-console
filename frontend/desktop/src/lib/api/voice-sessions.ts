import { normalizeApiBaseUrl } from './base-url';
import { supabase } from '../supabase';
import type { VoiceSessionState } from '../agent-session/agui-state';

const VOICE_SESSIONS_BASE = '/api/v1/voice-sessions';

export interface VoiceSessionBootstrap {
  sessionId: string;
  threadId?: string | null;
  roomName?: string | null;
  livekitUrl: string;
  participantToken: string;
  eventsUrl: string;
  initialState?: VoiceSessionState | null;
}

export interface CreateVoiceSessionOptions {
  businessProfileId: string;
  opsDomain?: string | null;
  taskId?: string | null;
  contextId?: string | null;
  threadId?: string | null;
  sessionMetadata?: Record<string, any> | null;
  tutorTargets?: Array<Record<string, any>> | null;
}

export interface UpdateVoiceSessionContextOptions extends CreateVoiceSessionOptions {
  sessionId: string;
}

export interface SynthesizeVoiceSessionSpeechOptions {
  sessionId: string;
  businessProfileId: string;
  text: string;
  voice?: string | null;
  responseFormat?: 'mp3' | 'wav';
}

export interface StreamVoiceSessionEventsOptions {
  eventsUrl: string;
  businessProfileId: string;
  onEvent: (event: Record<string, any>) => void;
  signal?: AbortSignal;
}

interface SseParseState {
  lineBuffer: string;
  eventName: string;
  dataLines: string[];
}

type SseDispatchResult = 'continue' | 'done' | 'error';

function createSseParseState(): SseParseState {
  return {
    lineBuffer: '',
    eventName: '',
    dataLines: [],
  };
}

function consumeSseChunk(
  chunk: string,
  state: SseParseState,
  dispatchData: (dataStr: string, eventName?: string) => SseDispatchResult
): SseDispatchResult {
  state.lineBuffer += chunk;
  let cursor = 0;

  const flushFrame = (): SseDispatchResult => {
    if (!state.dataLines.length) {
      state.eventName = '';
      return 'continue';
    }
    const payload = state.dataLines.join('\n');
    const eventName = state.eventName || undefined;
    state.dataLines = [];
    state.eventName = '';
    return dispatchData(payload, eventName);
  };

  while (true) {
    const newlineIndex = state.lineBuffer.indexOf('\n', cursor);
    if (newlineIndex < 0) break;
    let line = state.lineBuffer.slice(cursor, newlineIndex);
    cursor = newlineIndex + 1;
    if (line.endsWith('\r')) line = line.slice(0, -1);

    if (line === '') {
      const result = flushFrame();
      if (result !== 'continue') {
        state.lineBuffer = state.lineBuffer.slice(cursor);
        return result;
      }
      continue;
    }
    if (line.startsWith(':')) continue;

    const colonIdx = line.indexOf(':');
    const field = colonIdx >= 0 ? line.slice(0, colonIdx) : line;
    let value = colonIdx >= 0 ? line.slice(colonIdx + 1) : '';
    if (value.startsWith(' ')) value = value.slice(1);

    if (field === 'event') {
      state.eventName = value;
      continue;
    }
    if (field === 'data') {
      state.dataLines.push(value);
      continue;
    }
  }

  state.lineBuffer = state.lineBuffer.slice(cursor);
  return 'continue';
}

function flushSseState(
  state: SseParseState,
  dispatchData: (dataStr: string, eventName?: string) => SseDispatchResult
): SseDispatchResult {
  return consumeSseChunk('\n\n', state, dispatchData);
}

function resolveVoiceSessionId(payload: Record<string, any>): string {
  return String(payload.session_id || payload.sessionId || '').trim();
}

function resolveLivekitUrl(payload: Record<string, any>): string {
  return String(payload.livekit_url || payload.livekitUrl || '').trim();
}

function resolveParticipantToken(payload: Record<string, any>): string {
  return String(payload.participant_token || payload.participantToken || '').trim();
}

function resolveRoomName(payload: Record<string, any>): string | null {
  const raw = String(payload.room_name || payload.roomName || '').trim();
  return raw || null;
}

function resolveEventsUrl(payload: Record<string, any>): string {
  const raw = String(payload.events_url || payload.eventsUrl || '').trim();
  if (raw) return raw;
  return '';
}

function resolveThreadId(payload: Record<string, any>): string | null {
  const raw = String(payload.thread_id || payload.threadId || '').trim();
  return raw || null;
}

function resolveInitialState(payload: Record<string, any>): VoiceSessionState | null {
  const value = payload.initial_state ?? payload.initialState;
  if (value && typeof value === 'object' && !Array.isArray(value)) {
    return value as VoiceSessionState;
  }
  return null;
}

async function getAccessToken(): Promise<string> {
  const {
    data: { session },
  } = await supabase.auth.getSession();
  const token = String(session?.access_token || '').trim();
  if (!token) {
    throw new Error('Authentication token is missing for Voice Mode.');
  }
  return token;
}

function normalizeErrorPayload(raw: string): string {
  const trimmed = String(raw || '').trim();
  if (!trimmed) return 'Request failed';
  try {
    const parsed = JSON.parse(trimmed);
    if (parsed && typeof parsed === 'object') {
      const normalizeNested = (value: unknown): string => {
        if (typeof value === 'string') {
          const nested = value.trim();
          return nested || '';
        }
        if (value && typeof value === 'object') {
          const nestedRecord = value as Record<string, any>;
          const nestedDetail = normalizeNested(nestedRecord.detail);
          if (nestedDetail) return nestedDetail;
          const nestedError = normalizeNested(nestedRecord.error);
          if (nestedError) return nestedError;
          const nestedMessage = normalizeNested(nestedRecord.message);
          if (nestedMessage) return nestedMessage;
          try {
            const serialized = JSON.stringify(value);
            return serialized && serialized !== '{}' ? serialized : '';
          } catch {
            return '';
          }
        }
        return '';
      };

      const detail = normalizeNested((parsed as Record<string, any>).detail);
      if (detail) return detail;
      const error = normalizeNested((parsed as Record<string, any>).error);
      if (error) return error;
      const message = normalizeNested((parsed as Record<string, any>).message);
      if (message) return message;
    }
  } catch {
    // pass through
  }
  return trimmed;
}

function buildApiUrl(path: string): string {
  const baseUrl = normalizeApiBaseUrl(import.meta.env.VITE_API_URL || 'http://localhost:8000');
  return `${baseUrl}${path}`;
}

export async function createVoiceSession({
  businessProfileId,
  opsDomain,
  taskId,
  contextId,
  threadId,
  sessionMetadata,
  tutorTargets,
}: CreateVoiceSessionOptions): Promise<VoiceSessionBootstrap> {
  const token = await getAccessToken();
  const resolvedBusinessProfileId = String(businessProfileId || '').trim();
  if (!resolvedBusinessProfileId) {
    throw new Error('Business profile is required to start Voice Mode.');
  }
  const resolvedOpsDomain = String(opsDomain || '').trim() || null;
  const resolvedTaskId = String(taskId || '').trim() || null;
  const resolvedContextId = String(contextId || '').trim() || null;
  const resolvedThreadId = String(threadId || '').trim() || null;

  const response = await fetch(buildApiUrl(VOICE_SESSIONS_BASE), {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
      Authorization: `Bearer ${token}`,
      'X-Business-Profile-Id': resolvedBusinessProfileId,
    },
    body: JSON.stringify({
      business_profile_id: resolvedBusinessProfileId,
      ops_domain: resolvedOpsDomain,
      task_id: resolvedTaskId,
      context_id: resolvedContextId,
      thread_id: resolvedThreadId,
      session_metadata:
        sessionMetadata && typeof sessionMetadata === 'object' ? sessionMetadata : undefined,
      tutor_targets: Array.isArray(tutorTargets) ? tutorTargets : undefined,
    }),
  });

  if (!response.ok) {
    const text = await response.text();
    throw new Error(normalizeErrorPayload(text) || `Voice session bootstrap failed (${response.status})`);
  }

  const payload = (await response.json()) as Record<string, any>;
  const sessionId = resolveVoiceSessionId(payload);
  const livekitUrl = resolveLivekitUrl(payload);
  const participantToken = resolveParticipantToken(payload);
  const eventsUrl = resolveEventsUrl(payload);
  if (!sessionId || !livekitUrl || !participantToken || !eventsUrl) {
    throw new Error('Voice session bootstrap returned an invalid payload.');
  }
  return {
    sessionId,
    threadId: resolveThreadId(payload),
    roomName: resolveRoomName(payload),
    livekitUrl,
    participantToken,
    eventsUrl,
    initialState: resolveInitialState(payload),
  };
}

export async function updateVoiceSessionContext({
  sessionId,
  businessProfileId,
  opsDomain,
  taskId,
  contextId,
  threadId,
  sessionMetadata,
  tutorTargets,
}: UpdateVoiceSessionContextOptions): Promise<Record<string, any>> {
  const token = await getAccessToken();
  const resolvedBusinessProfileId = String(businessProfileId || '').trim();
  const resolvedSessionId = String(sessionId || '').trim();
  if (!resolvedBusinessProfileId) {
    throw new Error('Business profile is required to update Voice Mode context.');
  }
  if (!resolvedSessionId) {
    throw new Error('Voice session id is required to update tutor context.');
  }

  const response = await fetch(buildApiUrl(`${VOICE_SESSIONS_BASE}/${encodeURIComponent(resolvedSessionId)}/context`), {
    method: 'PATCH',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
      Authorization: `Bearer ${token}`,
      'X-Business-Profile-Id': resolvedBusinessProfileId,
    },
    body: JSON.stringify({
      business_profile_id: resolvedBusinessProfileId,
      ops_domain: String(opsDomain || '').trim() || null,
      task_id: String(taskId || '').trim() || null,
      context_id: String(contextId || '').trim() || null,
      thread_id: String(threadId || '').trim() || null,
      session_metadata:
        sessionMetadata && typeof sessionMetadata === 'object' ? sessionMetadata : undefined,
      tutor_targets: Array.isArray(tutorTargets) ? tutorTargets : undefined,
    }),
  });

  if (!response.ok) {
    const text = await response.text();
    throw new Error(normalizeErrorPayload(text) || `Voice context update failed (${response.status})`);
  }

  const payload = (await response.json()) as Record<string, any>;
  return payload && typeof payload === 'object' ? payload : { success: true };
}

export async function streamVoiceSessionEvents({
  eventsUrl,
  businessProfileId,
  onEvent,
  signal,
}: StreamVoiceSessionEventsOptions): Promise<void> {
  const token = await getAccessToken();
  const resolvedEventsUrl = String(eventsUrl || '').trim();
  const resolvedBusinessProfileId = String(businessProfileId || '').trim();
  if (!resolvedEventsUrl) {
    throw new Error('Voice events URL is required for event streaming.');
  }
  if (!resolvedBusinessProfileId) {
    throw new Error('Business profile is required for voice event streaming.');
  }

  const url =
    resolvedEventsUrl.startsWith('http://') || resolvedEventsUrl.startsWith('https://')
      ? resolvedEventsUrl
      : buildApiUrl(resolvedEventsUrl);

  const response = await fetch(url, {
    method: 'GET',
    headers: {
      Accept: 'text/event-stream',
      Authorization: `Bearer ${token}`,
      'X-Business-Profile-Id': resolvedBusinessProfileId,
    },
    signal,
  });

  if (!response.ok) {
    const text = await response.text();
    throw new Error(normalizeErrorPayload(text) || `Voice stream failed (${response.status})`);
  }

  const reader = response.body?.getReader();
  if (!reader) {
    throw new Error('Voice stream is unavailable in this browser context.');
  }

  const decoder = new TextDecoder();
  const sseState = createSseParseState();

  const dispatchDataLine = (dataStr: string, eventName?: string): SseDispatchResult => {
    if (dataStr.trim() === '[DONE]') return 'done';
    try {
      const parsed = JSON.parse(dataStr.trim());
      const eventPayload =
        eventName && (!parsed || typeof parsed !== 'object' || !String((parsed as Record<string, any>).type || '').trim())
          ? { ...(parsed as Record<string, any>), type: eventName }
          : parsed;
      if (!eventPayload || typeof eventPayload !== 'object') return 'continue';
      onEvent(eventPayload as Record<string, any>);
      return 'continue';
    } catch {
      return 'continue';
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) {
      flushSseState(sseState, dispatchDataLine);
      break;
    }
    const chunk = decoder.decode(value, { stream: true });
    const dispatchResult = consumeSseChunk(chunk, sseState, dispatchDataLine);
    if (dispatchResult === 'done' || dispatchResult === 'error') {
      break;
    }
  }
}

export async function sendVoiceSessionMessage(params: {
  sessionId: string;
  businessProfileId: string;
  text: string;
  transport?: 'text' | 'voice';
}): Promise<void> {
  const token = await getAccessToken();
  const sessionId = String(params.sessionId || '').trim();
  const businessProfileId = String(params.businessProfileId || '').trim();
  const text = String(params.text || '').trim();
  const transport = params.transport === 'voice' ? 'voice' : 'text';
  if (!sessionId || !businessProfileId || !text) {
    throw new Error('Voice message requires session, business profile, and text.');
  }

  const response = await fetch(buildApiUrl(`${VOICE_SESSIONS_BASE}/${encodeURIComponent(sessionId)}/messages`), {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
      Authorization: `Bearer ${token}`,
      'X-Business-Profile-Id': businessProfileId,
    },
    body: JSON.stringify({
      business_profile_id: businessProfileId,
      content: text,
      transport,
    }),
  });

  if (!response.ok) {
    const raw = await response.text();
    throw new Error(normalizeErrorPayload(raw) || `Voice message failed (${response.status})`);
  }
}

export async function sendVoiceSessionConfirmation(params: {
  sessionId: string;
  businessProfileId: string;
  confirmationId: string;
  decision: 'approve' | 'reject';
}): Promise<void> {
  const token = await getAccessToken();
  const sessionId = String(params.sessionId || '').trim();
  const businessProfileId = String(params.businessProfileId || '').trim();
  const confirmationId = String(params.confirmationId || '').trim();
  if (!sessionId || !businessProfileId || !confirmationId) {
    throw new Error('Voice confirmation requires session, business profile, and confirmation id.');
  }

  const response = await fetch(
    buildApiUrl(
      `${VOICE_SESSIONS_BASE}/${encodeURIComponent(sessionId)}/confirmations/${encodeURIComponent(confirmationId)}`
    ),
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
        Authorization: `Bearer ${token}`,
        'X-Business-Profile-Id': businessProfileId,
      },
      body: JSON.stringify({
        business_profile_id: businessProfileId,
        decision: params.decision,
      }),
    }
  );

  if (!response.ok) {
    const raw = await response.text();
    throw new Error(normalizeErrorPayload(raw) || `Voice confirmation failed (${response.status})`);
  }
}

export async function synthesizeVoiceSessionSpeech({
  sessionId,
  businessProfileId,
  text,
  voice,
  responseFormat = 'mp3',
}: SynthesizeVoiceSessionSpeechOptions): Promise<Blob> {
  const token = await getAccessToken();
  const resolvedSessionId = String(sessionId || '').trim();
  const resolvedBusinessProfileId = String(businessProfileId || '').trim();
  const resolvedText = String(text || '').trim();
  if (!resolvedSessionId || !resolvedBusinessProfileId || !resolvedText) {
    throw new Error('Voice speech synthesis requires session, business profile, and text.');
  }

  const response = await fetch(
    buildApiUrl(`${VOICE_SESSIONS_BASE}/${encodeURIComponent(resolvedSessionId)}/speech`),
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'audio/mpeg, audio/wav, application/octet-stream',
        Authorization: `Bearer ${token}`,
        'X-Business-Profile-Id': resolvedBusinessProfileId,
      },
      body: JSON.stringify({
        business_profile_id: resolvedBusinessProfileId,
        text: resolvedText,
        voice: String(voice || '').trim() || undefined,
        response_format: responseFormat,
      }),
    },
  );

  if (!response.ok) {
    const raw = await response.text();
    throw new Error(normalizeErrorPayload(raw) || `Voice speech synthesis failed (${response.status})`);
  }

  return response.blob();
}
