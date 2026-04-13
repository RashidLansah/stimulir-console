export type AgentPhase =
  | 'booting'
  | 'connecting'
  | 'listening'
  | 'thinking'
  | 'speaking'
  | 'awaiting_confirmation'
  | 'error'
  | 'ended';

export type AgentTransport = 'text' | 'voice';

export type AgentTranscriptRole = 'user' | 'assistant' | 'system' | 'tool';

export interface AgentTranscriptTurn {
  id: string;
  role: AgentTranscriptRole;
  transport: AgentTransport;
  content: string;
  final: boolean;
  startedAt: string;
  completedAt?: string | null;
  artifactIds?: string[];
  confirmationId?: string | null;
}

export interface AgentArtifactEnvelope {
  id: string;
  mimeType:
    | 'application/vnd.stimulir.finance+json;v=1'
    | 'application/vnd.stimulir.growth+json;v=1'
    | 'application/vnd.stimulir.engineering+json;v=1'
    | string;
  title: string;
  version: 1;
  payload: Record<string, unknown>;
}

export interface AgentConfirmationRequest {
  id: string;
  title: string;
  body: string;
  approveLabel: string;
  rejectLabel: string;
  metadata?: Record<string, unknown>;
}

export interface AgentActivityItem {
  id: string;
  label: string;
  state: 'queued' | 'running' | 'completed' | 'failed';
  detail?: string | null;
}

export type VoiceTutorAction = 'idle' | 'point' | 'click' | 'type' | 'scroll';

export interface VoiceTutorState {
  visible: boolean;
  targetId: string | null;
  instruction: string | null;
  action: VoiceTutorAction;
  offsetX: number;
  offsetY: number;
  spotlightPadding: number;
}

export interface VoiceSessionState {
  sessionId: string;
  threadId: string;
  phase: AgentPhase;
  transcript: AgentTranscriptTurn[];
  artifacts: AgentArtifactEnvelope[];
  activity: AgentActivityItem[];
  tutor: VoiceTutorState | null;
  pendingConfirmation: AgentConfirmationRequest | null;
  lastError: string | null;
}

export const EMPTY_VOICE_TUTOR_STATE: VoiceTutorState = {
  visible: false,
  targetId: null,
  instruction: null,
  action: 'idle',
  offsetX: 0,
  offsetY: 0,
  spotlightPadding: 14,
};

export const EMPTY_VOICE_SESSION_STATE: VoiceSessionState = {
  sessionId: '',
  threadId: '',
  phase: 'ended',
  transcript: [],
  artifacts: [],
  activity: [],
  tutor: null,
  pendingConfirmation: null,
  lastError: null,
};

export function cloneVoiceSessionState(state: VoiceSessionState): VoiceSessionState {
  return {
    ...state,
    transcript: state.transcript.map((turn) => ({ ...turn })),
    artifacts: state.artifacts.map((artifact) => ({
      ...artifact,
      payload: { ...artifact.payload },
    })),
    activity: state.activity.map((item) => ({ ...item })),
    tutor: state.tutor
      ? {
          ...state.tutor,
        }
      : null,
    pendingConfirmation: state.pendingConfirmation
      ? {
          ...state.pendingConfirmation,
          metadata: state.pendingConfirmation.metadata
            ? { ...state.pendingConfirmation.metadata }
            : undefined,
        }
      : null,
  };
}
