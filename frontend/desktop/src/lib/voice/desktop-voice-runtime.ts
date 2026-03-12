export type DesktopVoiceInstallState =
  | 'ready'
  | 'approval_required'
  | 'approval_declined'
  | 'not_installed'
  | 'installer_unavailable'
  | 'install_failed'
  | 'unsupported'

export interface DesktopVoiceDependencyStatus {
  supported: boolean
  approved: boolean
  installed: boolean
  installerAvailable: boolean
  installState: DesktopVoiceInstallState
  installPath: string | null
  runtimePath: string
  approvedAt: string | null
  installedAt: string | null
  lastError: string | null
}

export type DesktopMicrophoneAccessStatus =
  | 'not-determined'
  | 'granted'
  | 'denied'
  | 'restricted'
  | 'unknown'
  | 'unsupported'

export interface DesktopMicrophoneAccessResult {
  status: DesktopMicrophoneAccessStatus
  granted: boolean
  settingsOpened?: boolean
  promptDeclined?: boolean
  error?: string | null
  dependencyStatus?: DesktopVoiceDependencyStatus | null
}

export interface DesktopVoiceSpeechResult {
  success: boolean
  spokenText?: string
  error?: string | null
}

export interface DesktopVoiceTranscriptionResult {
  success: boolean
  text?: string
  language?: string | null
  elapsedSeconds?: number | null
  error?: string | null
}

function unsupportedStatus(): DesktopVoiceDependencyStatus {
  return {
    supported: false,
    approved: false,
    installed: false,
    installerAvailable: false,
    installState: 'unsupported',
    installPath: null,
    runtimePath: '',
    approvedAt: null,
    installedAt: null,
    lastError: null,
  }
}

export async function getDesktopVoiceDependencyStatus(): Promise<DesktopVoiceDependencyStatus> {
  const getter = window.electron?.getVoiceDependencyStatus
  if (!getter) return unsupportedStatus()
  return getter()
}

export async function prepareDesktopVoiceDependencies(): Promise<DesktopVoiceDependencyStatus> {
  const prepare = window.electron?.prepareVoiceDependencies
  if (!prepare) return unsupportedStatus()
  return prepare()
}

export async function getDesktopMicrophoneAccessStatus(): Promise<DesktopMicrophoneAccessResult> {
  const getter = window.electron?.getMicrophoneAccessStatus
  if (!getter) return { status: 'unsupported', granted: false, error: null }
  return getter()
}

export async function ensureDesktopMicrophoneAccess(): Promise<DesktopMicrophoneAccessResult> {
  const ensure = window.electron?.ensureMicrophoneAccess
  if (!ensure) return { status: 'unsupported', granted: false, error: null }
  return ensure()
}

export function desktopVoiceTranscriptionSupported(): boolean {
  return Boolean(window.electron?.transcribeVoiceAudio)
}

export async function transcribeDesktopVoice(
  audioBytes: Uint8Array,
  mimeType: string,
  language: string = 'en'
): Promise<DesktopVoiceTranscriptionResult> {
  const transcribe = window.electron?.transcribeVoiceAudio
  if (!transcribe) {
    return { success: false, error: 'Desktop voice transcription is unavailable.' }
  }
  return transcribe(audioBytes, mimeType, language)
}

export async function speakDesktopVoice(text: string): Promise<DesktopVoiceSpeechResult> {
  const speak = window.electron?.speakVoiceText
  if (!speak) return { success: false, error: 'Desktop voice playback is unavailable.' }
  return speak(text)
}

export async function stopDesktopVoicePlayback(): Promise<boolean> {
  const stop = window.electron?.stopVoiceTextPlayback
  if (!stop) return false
  return stop()
}
