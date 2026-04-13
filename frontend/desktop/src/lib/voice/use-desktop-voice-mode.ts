import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ConnectionState, Room, RoomEvent, Track, type RemoteTrack } from 'livekit-client'

import {
  createVoiceSession,
  sendVoiceSessionMessage,
  streamVoiceSessionEvents,
  synthesizeVoiceSessionSpeech,
} from '@/lib/api/voice-sessions'
import {
  speakDesktopVoice,
  stopDesktopVoicePlayback,
  ensureDesktopMicrophoneAccess,
  getDesktopVoiceDependencyStatus,
  type DesktopVoiceDependencyStatus,
} from '@/lib/voice/desktop-voice-runtime'
import {
  browserSpeechRecognitionSupported,
  createBrowserSpeechController,
  createDesktopTranscriptionController,
  desktopTranscriptionControllerSupported,
  primeBrowserMicrophoneCapture,
  type BrowserSpeechController,
} from '@/lib/voice/browser-speech'

type ToastKind = 'success' | 'info' | 'warning' | 'error'
export type VoiceSessionMode = 'conversation' | 'tutor_passive' | 'tutor_narrate' | 'tutor_listen'
export type VoicePhase =
  | 'booting'
  | 'connecting'
  | 'listening'
  | 'thinking'
  | 'acting'
  | 'speaking'
  | 'awaiting_confirmation'
  | 'error'
  | 'unknown'

interface UseDesktopVoiceModeOptions {
  visible: boolean
  configured: boolean
  accessPending: boolean
  preview: boolean
  businessProfileId?: string | null
  opsDomain?: string | null
  taskId?: string | null
  contextId?: string | null
  threadId?: string | null
  sessionMetadata?: Record<string, any> | null
  tutorTargets?: Array<Record<string, any>> | null
  addToast: (message: string, kind?: ToastKind, duration?: number) => void
  onBeforeStart?: () => Promise<boolean> | boolean
  onError?: (message: string) => void
  onEvent?: (event: Record<string, any>) => void
  onSessionStarted?: (session: {
    sessionId: string
    businessProfileId: string
    threadId?: string | null
    initialState?: Record<string, any> | null
  }) => void
  onSessionStopped?: () => void
}

export interface DesktopVoiceModeState {
  dependencyStatus: DesktopVoiceDependencyStatus | null
  sessionId: string | null
  sessionMode: VoiceSessionMode | null
  active: boolean
  busy: boolean
  listening: boolean
  processing: boolean
  phase: VoicePhase
  helperText: string | null
  title: string
  actionable: boolean
  toggle: () => void
  startPassiveTutor: (mode?: 'tutor_passive' | 'tutor_narrate' | 'tutor_listen') => Promise<void>
  stop: (silent?: boolean) => Promise<void>
  tutorNarrationEnabled: boolean
  tutorListeningEnabled: boolean
  setTutorNarration: (enabled: boolean) => void
  setTutorListening: (enabled: boolean) => void
}

type VoiceCaptureTransport = 'desktop_local' | 'browser_recognition' | 'unavailable'
type VoicePlaybackTransport = 'desktop_local' | 'cloud_audio' | 'unavailable'

function resolveVoiceCaptureTransport(): VoiceCaptureTransport {
  if (desktopTranscriptionControllerSupported()) {
    return 'desktop_local'
  }
  if (browserSpeechRecognitionSupported()) {
    return 'browser_recognition'
  }
  return 'unavailable'
}

function resolveVoicePlaybackTransport(): VoicePlaybackTransport {
  if (typeof window !== 'undefined' && Boolean(window.electron?.speakVoiceText)) {
    return 'desktop_local'
  }
  if (typeof window !== 'undefined' && typeof Audio !== 'undefined' && typeof URL !== 'undefined') {
    return 'cloud_audio'
  }
  return 'unavailable'
}

function normalizeVoiceErrorMessage(error: unknown, fallback: string): string {
  if (typeof error === 'string') {
    const trimmed = error.trim()
    return trimmed || fallback
  }
  if (error && typeof error === 'object') {
    const record = error as Record<string, any>
    if (typeof record.message === 'string' && record.message.trim()) {
      return record.message.trim()
    }
    if (record.message && typeof record.message === 'object') {
      const nested = normalizeVoiceErrorMessage(record.message, '')
      if (nested) return nested
    }
    const responseData = record.response?.data
    if (responseData && typeof responseData === 'object') {
      const detail = (responseData as Record<string, any>).detail
      if (typeof detail === 'string' && detail.trim()) return detail.trim()
      const message = (responseData as Record<string, any>).message
      if (typeof message === 'string' && message.trim()) return message.trim()
      try {
        const serialized = JSON.stringify(responseData)
        if (serialized && serialized !== '{}') return serialized
      } catch {
        // noop
      }
    }
    try {
      const serialized = JSON.stringify(error)
      if (serialized && serialized !== '{}') return serialized
    } catch {
      // noop
    }
  }
  return fallback
}

function normalizeVoicePhase(value: unknown): VoicePhase {
  const phase = String(value || '').trim().toLowerCase()
  switch (phase) {
    case 'booting':
    case 'connecting':
    case 'listening':
    case 'thinking':
    case 'acting':
    case 'speaking':
    case 'awaiting_confirmation':
    case 'error':
      return phase
    default:
      return 'unknown'
  }
}

function phaseState(phase: VoicePhase): { listening: boolean; processing: boolean } {
  if (phase === 'booting' || phase === 'connecting' || phase === 'listening') {
    return { listening: true, processing: false }
  }
  if (phase === 'thinking' || phase === 'acting') {
    return { listening: false, processing: true }
  }
  if (phase === 'speaking') {
    return { listening: false, processing: false }
  }
  return { listening: false, processing: false }
}

function isTutorMode(mode: VoiceSessionMode | null): boolean {
  return mode === 'tutor_passive' || mode === 'tutor_narrate' || mode === 'tutor_listen'
}

export function useDesktopVoiceMode({
  visible,
  configured,
  accessPending,
  preview,
  businessProfileId,
  opsDomain,
  taskId,
  contextId,
  threadId,
  sessionMetadata,
  tutorTargets,
  addToast,
  onBeforeStart,
  onError,
  onEvent,
  onSessionStarted,
  onSessionStopped,
}: UseDesktopVoiceModeOptions): DesktopVoiceModeState {
  const [dependencyStatus, setDependencyStatus] = useState<DesktopVoiceDependencyStatus | null>(null)
  const [sessionId, setSessionId] = useState<string | null>(null)
  const [sessionMode, setSessionMode] = useState<VoiceSessionMode | null>(null)
  const [busy, setBusy] = useState(false)
  const [active, setActive] = useState(false)
  const [listening, setListening] = useState(false)
  const [processing, setProcessing] = useState(false)
  const [phase, setPhase] = useState<VoicePhase>('unknown')

  const captureTransport = useMemo(resolveVoiceCaptureTransport, [])
  const playbackTransport = useMemo(resolveVoicePlaybackTransport, [])
  const voiceSupported = captureTransport !== 'unavailable' && playbackTransport !== 'unavailable'
  const transportLabel = captureTransport === 'desktop_local' ? 'desktop app' : 'browser'

  const roomRef = useRef<Room | null>(null)
  const streamAbortRef = useRef<AbortController | null>(null)
  const speechControllerRef = useRef<BrowserSpeechController | null>(null)
  const audioHostRef = useRef<HTMLDivElement | null>(null)
  const assistantAudioRef = useRef<HTMLAudioElement | null>(null)
  const assistantAudioUrlRef = useRef<string | null>(null)
  const activeSessionRef = useRef<{ sessionId: string; businessProfileId: string } | null>(null)
  const sessionModeRef = useRef<VoiceSessionMode | null>(null)
  const connectingRef = useRef(false)
  const stoppingRef = useRef(false)
  const phaseRef = useRef<VoicePhase>('unknown')
  const speechPlaybackTokenRef = useRef(0)
  const assistantPlaybackActiveRef = useRef(false)
  const addToastRef = useRef(addToast)
  const onBeforeStartRef = useRef(onBeforeStart)
  const onErrorRef = useRef(onError)
  const onEventRef = useRef(onEvent)
  const onSessionStartedRef = useRef(onSessionStarted)
  const onSessionStoppedRef = useRef(onSessionStopped)
  const stopRef = useRef<(silent?: boolean) => Promise<void>>(async () => {})

  useEffect(() => {
    addToastRef.current = addToast
    onBeforeStartRef.current = onBeforeStart
    onErrorRef.current = onError
    onEventRef.current = onEvent
    onSessionStartedRef.current = onSessionStarted
    onSessionStoppedRef.current = onSessionStopped
  }, [addToast, onBeforeStart, onError, onEvent, onSessionStarted, onSessionStopped])

  const reportVoiceError = useCallback((message: string, modeOverride?: VoiceSessionMode | null) => {
    const mode = modeOverride ?? sessionModeRef.current
    if (isTutorMode(mode)) {
      console.warn('[tutor] tutor voice error', message)
      return
    }
    onErrorRef.current?.(message)
  }, [])

  const clearSessionState = useCallback(() => {
    setListening(false)
    setProcessing(false)
    setPhase('unknown')
    phaseRef.current = 'unknown'
    setSessionMode(null)
    sessionModeRef.current = null
  }, [])

  const stopSpeechController = useCallback(() => {
    const controller = speechControllerRef.current
    if (!controller) return
    try {
      controller.stop()
    } catch {
      // noop
    }
  }, [])

  const destroySpeechController = useCallback(() => {
    const controller = speechControllerRef.current
    speechControllerRef.current = null
    if (!controller) return
    try {
      controller.destroy()
    } catch {
      // noop
    }
  }, [])

  const syncSpeechController = useCallback((nextPhase: VoicePhase, activeOverride?: boolean) => {
    const controller = speechControllerRef.current
    if (!controller) return
    const shouldBeActive = activeOverride ?? activeSessionRef.current !== null
    if (!shouldBeActive) {
      try {
        controller.stop()
      } catch {
        // noop
      }
      return
    }
    if (assistantPlaybackActiveRef.current) {
      try {
        controller.stop()
      } catch {
        // noop
      }
      return
    }
    if (nextPhase === 'listening') {
      try {
        controller.start()
      } catch {
        // noop
      }
      return
    }
    try {
      controller.stop()
    } catch {
      // noop
    }
  }, [])

  const cleanupAudioHost = useCallback(() => {
    const audio = assistantAudioRef.current
    assistantAudioRef.current = null
    if (audio) {
      try {
        audio.pause()
        audio.src = ''
        audio.remove()
      } catch {
        // noop
      }
    }
    const objectUrl = assistantAudioUrlRef.current
    assistantAudioUrlRef.current = null
    if (objectUrl) {
      try {
        URL.revokeObjectURL(objectUrl)
      } catch {
        // noop
      }
    }
    const host = audioHostRef.current
    if (!host) return
    try {
      host.innerHTML = ''
      host.remove()
    } catch {
      // noop
    }
    audioHostRef.current = null
  }, [])

  const ensureAudioHost = useCallback((): HTMLDivElement | null => {
    if (typeof document === 'undefined') return null
    if (audioHostRef.current) return audioHostRef.current
    const host = document.createElement('div')
    host.setAttribute('data-stimulir-voice-audio', 'true')
    host.style.position = 'fixed'
    host.style.width = '1px'
    host.style.height = '1px'
    host.style.opacity = '0'
    host.style.pointerEvents = 'none'
    host.style.bottom = '0'
    host.style.left = '0'
    document.body.appendChild(host)
    audioHostRef.current = host
    return host
  }, [])

  const stopCloudVoicePlayback = useCallback(() => {
    const audio = assistantAudioRef.current
    assistantAudioRef.current = null
    if (audio) {
      try {
        audio.pause()
        audio.src = ''
        audio.remove()
      } catch {
        // noop
      }
    }
    const objectUrl = assistantAudioUrlRef.current
    assistantAudioUrlRef.current = null
    if (objectUrl) {
      try {
        URL.revokeObjectURL(objectUrl)
      } catch {
        // noop
      }
    }
  }, [])

  const stopAssistantPlayback = useCallback(async () => {
    stopCloudVoicePlayback()
    try {
      await stopDesktopVoicePlayback()
    } catch {
      // noop
    }
  }, [stopCloudVoicePlayback])

  const speakAssistantTurn = useCallback(async (text: string) => {
    const spoken = String(text || '').trim()
    const activeSession = activeSessionRef.current
    if (!spoken || !activeSession) return
    const playbackToken = speechPlaybackTokenRef.current + 1
    speechPlaybackTokenRef.current = playbackToken
    assistantPlaybackActiveRef.current = true
    stopSpeechController()
    await stopAssistantPlayback()
    try {
      if (playbackTransport === 'desktop_local') {
        const result = await speakDesktopVoice(spoken)
        if (!result.success) {
          throw new Error(result.error || 'Voice playback failed.')
        }
      } else if (playbackTransport === 'cloud_audio') {
        const host = ensureAudioHost()
        if (!host) {
          throw new Error('Voice playback host is unavailable in this browser context.')
        }
        const audioBlob = await synthesizeVoiceSessionSpeech({
          sessionId: activeSession.sessionId,
          businessProfileId: activeSession.businessProfileId,
          text: spoken,
        })
        if (speechPlaybackTokenRef.current !== playbackToken) {
          return
        }

        stopCloudVoicePlayback()
        const objectUrl = URL.createObjectURL(audioBlob)
        assistantAudioUrlRef.current = objectUrl
        const audio = document.createElement('audio')
        audio.autoplay = true
        audio.preload = 'auto'
        audio.src = objectUrl
        audio.setAttribute('data-stimulir-voice-assistant', 'true')
        host.appendChild(audio)
        assistantAudioRef.current = audio

        await new Promise<void>((resolve, reject) => {
          const cleanup = () => {
            audio.onended = null
            audio.onerror = null
          }
          audio.onended = () => {
            cleanup()
            resolve()
          }
          audio.onerror = () => {
            cleanup()
            reject(new Error('Cloud voice playback failed.'))
          }
          const playPromise = audio.play()
          if (playPromise && typeof playPromise.then === 'function') {
            playPromise.catch((error: any) => {
              cleanup()
              reject(new Error(String(error?.message || 'Cloud voice playback failed.').trim()))
            })
          }
        })
      } else {
          throw new Error('Voice playback is unavailable in this browser context.')
      }
    } catch (error: any) {
      reportVoiceError(normalizeVoiceErrorMessage(error, 'Voice playback failed.'))
    } finally {
      if (playbackTransport === 'cloud_audio') {
        stopCloudVoicePlayback()
      }
      if (speechPlaybackTokenRef.current === playbackToken) {
        assistantPlaybackActiveRef.current = false
        if (activeSessionRef.current && phaseRef.current === 'listening') {
          syncSpeechController('listening', true)
        }
      }
    }
  }, [ensureAudioHost, playbackTransport, reportVoiceError, stopAssistantPlayback, stopCloudVoicePlayback, stopSpeechController, syncSpeechController])

  const applyPhase = useCallback((nextPhase: VoicePhase) => {
    phaseRef.current = nextPhase
    setPhase(nextPhase)
    const next = phaseState(nextPhase)
    setListening(next.listening)
    setProcessing(next.processing)
    syncSpeechController(nextPhase)
  }, [syncSpeechController])

  const handleVoiceEvent = useCallback(
    (event: Record<string, any>) => {
      onEventRef.current?.(event)
      const type = String(event.type || '').trim()
      if (!type) return
      const payload =
        event?.data && typeof event.data === 'object'
          ? (event.data as Record<string, any>)
          : event

      if (type === 'RUN_ERROR') {
        const message = String(payload.message || event.message || 'Voice agent run failed.').trim()
        reportVoiceError(message)
        applyPhase('error')
        return
      }

      if (type === 'TEXT_MESSAGE_END') {
        const role = String(payload.role || event.role || '').trim().toLowerCase()
        const content = String(payload.content || event.content || '').trim()
        if (role === 'assistant' && content) {
          void speakAssistantTurn(content)
        }
        return
      }

      if (type === 'STATE_SNAPSHOT') {
        const snapshot =
          payload && typeof payload === 'object'
            ? payload
            : event.snapshot
        if (snapshot && typeof snapshot === 'object') {
          applyPhase(normalizeVoicePhase((snapshot as Record<string, any>).phase))
        }
        return
      }

      if (type === 'STATE_DELTA') {
        const delta = Array.isArray(payload)
          ? payload
          : Array.isArray(payload.delta)
            ? payload.delta
            : Array.isArray(event.delta)
              ? event.delta
              : []
        for (const operation of delta) {
          if (!operation || typeof operation !== 'object') continue
          const opPath = String((operation as Record<string, any>).path || '')
          if (opPath === '/phase') {
            applyPhase(normalizeVoicePhase((operation as Record<string, any>).value))
          }
        }
        return
      }

      if (type === 'tutor_state_snapshot' || type === 'TUTOR_STATE_SNAPSHOT') {
        const currentMode = sessionModeRef.current
        if (currentMode === 'tutor_narrate' || currentMode === 'tutor_listen') {
          const hint = String(payload.spoken_hint || payload.instruction || '').trim()
          if (hint && typeof window !== 'undefined' && window.speechSynthesis) {
            window.speechSynthesis.cancel()
            const utterance = new SpeechSynthesisUtterance(hint)
            utterance.rate = 0.95
            utterance.pitch = 1.0
            window.speechSynthesis.speak(utterance)
          }
        }
        return
      }
    },
    [applyPhase, reportVoiceError, speakAssistantTurn]
  )

  const stop = useCallback(
    async (silent: boolean = false) => {
      if (stoppingRef.current) {
        return
      }
      stoppingRef.current = true
      try {
        const priorMode = sessionModeRef.current

        // Cancel any in-progress browser TTS for tutor narration
        if (typeof window !== 'undefined' && window.speechSynthesis) {
          try {
            window.speechSynthesis.cancel()
          } catch {
            // noop
          }
        }

        const streamAbort = streamAbortRef.current
        streamAbortRef.current = null
        if (streamAbort) {
          try {
            streamAbort.abort()
          } catch {
            // noop
          }
        }

        const room = roomRef.current
        roomRef.current = null
        if (room) {
          try {
            await room.localParticipant.setMicrophoneEnabled(false)
          } catch {
            // noop
          }
          try {
            room.disconnect()
          } catch {
            // noop
          }
        }

        destroySpeechController()
        await stopAssistantPlayback()
        cleanupAudioHost()
        const hadActiveSession = Boolean(activeSessionRef.current)
        activeSessionRef.current = null
        assistantPlaybackActiveRef.current = false
        connectingRef.current = false
        setSessionId(null)
        clearSessionState()
        setActive(false)
        if (hadActiveSession) {
          onSessionStoppedRef.current?.()
        }
        if (!silent && priorMode === 'conversation') {
          addToastRef.current('Voice Mode turned off.', 'info', 1800)
        }
      } finally {
        stoppingRef.current = false
      }
    },
    [cleanupAudioHost, clearSessionState, destroySpeechController, stopAssistantPlayback]
  )

  useEffect(() => {
    stopRef.current = stop
  }, [stop])

  useEffect(() => {
    if (!visible) {
      setDependencyStatus(null)
      return
    }
    let cancelled = false
    void getDesktopVoiceDependencyStatus()
      .then((status) => {
        if (!cancelled) {
          setDependencyStatus(status)
        }
      })
      .catch(() => {
        if (!cancelled) {
          setDependencyStatus(null)
        }
      })
    return () => {
      cancelled = true
    }
  }, [visible])

  useEffect(() => {
    return () => {
      void stopRef.current(true)
    }
  }, [])

  const createTutorSpeechController = useCallback((): BrowserSpeechController | null => {
    const transport = captureTransport
    if (transport === 'desktop_local') {
      return createDesktopTranscriptionController({
        onTranscript: async (spokenText: string) => {
          const activeSession = activeSessionRef.current
          if (!activeSession) return
          await sendVoiceSessionMessage({
            sessionId: activeSession.sessionId,
            businessProfileId: activeSession.businessProfileId,
            text: spokenText,
            transport: 'voice',
          })
        },
        onError: (message) => {
          reportVoiceError(message, 'tutor_listen')
        },
      })
    }
    if (transport === 'browser_recognition') {
      return createBrowserSpeechController({
        onTranscript: async (spokenText: string) => {
          const activeSession = activeSessionRef.current
          if (!activeSession) return
          await sendVoiceSessionMessage({
            sessionId: activeSession.sessionId,
            businessProfileId: activeSession.businessProfileId,
            text: spokenText,
            transport: 'voice',
          })
        },
        onError: (message) => {
          reportVoiceError(message, 'tutor_listen')
        },
      })
    }
    return null
  }, [captureTransport, reportVoiceError])

  const startVoiceSession = useCallback(async (mode: VoiceSessionMode) => {
    const resolvedBusinessProfileId = String(businessProfileId || '').trim()
    if (!resolvedBusinessProfileId) {
      throw new Error('Select a business profile before starting Voice Mode.')
    }
    if (connectingRef.current) {
      return
    }
    connectingRef.current = true

    try {
      const bootstrap = await createVoiceSession({
        businessProfileId: resolvedBusinessProfileId,
        opsDomain,
        taskId,
        contextId,
        threadId,
        sessionMetadata,
        tutorTargets,
      })
      activeSessionRef.current = {
        sessionId: bootstrap.sessionId,
        businessProfileId: resolvedBusinessProfileId,
      }
      sessionModeRef.current = mode
      setSessionMode(mode)
      setSessionId(bootstrap.sessionId)
      onSessionStartedRef.current?.({
        sessionId: bootstrap.sessionId,
        businessProfileId: resolvedBusinessProfileId,
        threadId: bootstrap.threadId ?? null,
        initialState: bootstrap.initialState ?? null,
      })

      const host = ensureAudioHost()
      if (!host) {
        throw new Error('Voice Mode audio host is unavailable in this browser context.')
      }

      if (mode === 'conversation') {
        const room = new Room()
        roomRef.current = room

        room.on(RoomEvent.ConnectionStateChanged, (nextState: ConnectionState) => {
          if (nextState === ConnectionState.Connected) {
            applyPhase('listening')
          }
          if (nextState === ConnectionState.Connecting || nextState === ConnectionState.Reconnecting) {
            applyPhase('connecting')
          }
          if (nextState === ConnectionState.Disconnected) {
            setListening(false)
          }
        })

        room.on(RoomEvent.TrackSubscribed, (track: RemoteTrack) => {
          if (track.kind !== Track.Kind.Audio) return
          const attached = track.attach()
          const elements = Array.isArray(attached) ? attached : [attached]
          for (const element of elements) {
            element.autoplay = true
            host.appendChild(element)
          }
        })

        room.on(RoomEvent.TrackUnsubscribed, (track: RemoteTrack) => {
          const detached = track.detach()
          for (const element of detached) {
            try {
              element.remove()
            } catch {
              // noop
            }
          }
        })

        try {
          await room.connect(bootstrap.livekitUrl, bootstrap.participantToken)
          await room.localParticipant.setMicrophoneEnabled(true)
        } catch (error) {
          console.warn('[voice] livekit connect failed; continuing in local mic/speaker mode', error)
          try {
            room.disconnect()
          } catch {
            // noop
          }
          roomRef.current = null
          addToastRef.current('Live audio relay unavailable. Continuing with local mic and speaker mode.', 'warning', 2400)
        }
      }

      const streamAbort = new AbortController()
      streamAbortRef.current = streamAbort
      void streamVoiceSessionEvents({
        eventsUrl: bootstrap.eventsUrl,
        businessProfileId: resolvedBusinessProfileId,
        onEvent: handleVoiceEvent,
        signal: streamAbort.signal,
      }).catch((error: any) => {
        if (streamAbort.signal.aborted) return
        reportVoiceError(normalizeVoiceErrorMessage(error, 'Voice event stream disconnected.'), mode)
      })

      if (mode === 'conversation' || mode === 'tutor_listen') {
        const speechController =
          captureTransport === 'desktop_local'
            ? createDesktopTranscriptionController({
                onTranscript: async (spokenText: string) => {
                  const activeSession = activeSessionRef.current
                  if (!activeSession) return
                  await sendVoiceSessionMessage({
                    sessionId: activeSession.sessionId,
                    businessProfileId: activeSession.businessProfileId,
                    text: spokenText,
                    transport: 'voice',
                  })
                },
                onError: (message) => {
                  reportVoiceError(message, mode)
                },
              })
            : captureTransport === 'browser_recognition'
              ? createBrowserSpeechController({
                  onTranscript: async (spokenText: string) => {
                    const activeSession = activeSessionRef.current
                    if (!activeSession) return
                    await sendVoiceSessionMessage({
                      sessionId: activeSession.sessionId,
                      businessProfileId: activeSession.businessProfileId,
                      text: spokenText,
                      transport: 'voice',
                    })
                  },
                  onError: (message) => {
                    reportVoiceError(message, mode)
                  },
                })
              : null
        if (mode === 'conversation' && !speechController) {
          throw new Error('Voice capture is unavailable in this browser context.')
        }
        if (speechController) {
          speechControllerRef.current = speechController
        } else {
          console.warn('[tutor_listen] Voice capture unavailable; continuing without STT.')
        }
      }

      setActive(true)
      const bootstrapPhase = normalizeVoicePhase(bootstrap.initialState?.phase)
      if (bootstrapPhase !== 'unknown') {
        applyPhase(bootstrapPhase)
      } else {
        applyPhase('connecting')
      }
    } finally {
      connectingRef.current = false
    }
  }, [
    applyPhase,
    businessProfileId,
    contextId,
    captureTransport,
    ensureAudioHost,
    handleVoiceEvent,
    opsDomain,
    reportVoiceError,
    sessionMetadata,
    taskId,
    threadId,
    tutorTargets,
  ])

  const startPassiveTutor = useCallback(async (mode: 'tutor_passive' | 'tutor_narrate' | 'tutor_listen' = 'tutor_passive') => {
    if (busy || active) return
    if (accessPending || !visible || !configured) return
    if (playbackTransport === 'unavailable') return

    setBusy(true)
    try {
      await startVoiceSession(mode)
    } catch (error: any) {
      const message = normalizeVoiceErrorMessage(error, 'Unable to start tutor guidance.')
      reportVoiceError(message, mode)
      await stop(true)
    } finally {
      setBusy(false)
    }
  }, [accessPending, active, busy, configured, playbackTransport, reportVoiceError, startVoiceSession, stop, visible])

  const tutorNarrationEnabled = useMemo(() => {
    return sessionMode === 'tutor_narrate' || sessionMode === 'tutor_listen'
  }, [sessionMode])

  const tutorListeningEnabled = useMemo(() => {
    return sessionMode === 'tutor_listen'
  }, [sessionMode])

  const setTutorNarration = useCallback((enabled: boolean) => {
    if (enabled) {
      // Turn on TTS narration
      if (!active) {
        void startPassiveTutor('tutor_narrate')
        return
      }
      // Already in an active session — upgrade mode to tutor_narrate if currently passive
      const currentMode = sessionModeRef.current
      if (currentMode === 'tutor_passive') {
        sessionModeRef.current = 'tutor_narrate'
        setSessionMode('tutor_narrate')
      }
    } else {
      // Turn off TTS narration
      if (typeof window !== 'undefined' && window.speechSynthesis) {
        try {
          window.speechSynthesis.cancel()
        } catch {
          // noop
        }
      }
      // If STT is also off, stop the session entirely
      const currentMode = sessionModeRef.current
      if (currentMode === 'tutor_listen') {
        // STT is still on — downgrade to tutor_passive (narration off, but STT stays via tutor_listen->tutor_passive doesn't make sense)
        // Actually if narration is off but listening is on, there's no matching mode.
        // The spec says: "TTS off: stop speechSynthesis, if STT also off, stop the session"
        // So we just cancel TTS but leave the session running. STT stays on.
        // No mode change needed since tutor_listen implies STT on; TTS is an additive behavior.
        return
      }
      if (currentMode === 'tutor_narrate') {
        // Both narration and listening are now off — stop the session
        void stop(true)
      }
    }
  }, [active, startPassiveTutor, stop])

  const setTutorListening = useCallback((enabled: boolean) => {
    if (enabled) {
      // Turn on STT
      if (!active) {
        void startPassiveTutor('tutor_listen')
        return
      }
      // Already active — upgrade to tutor_listen and create speech controller
      const currentMode = sessionModeRef.current
      if (currentMode === 'tutor_narrate' || currentMode === 'tutor_passive') {
        sessionModeRef.current = 'tutor_listen'
        setSessionMode('tutor_listen')
        // Create speech controller if not already present
        if (!speechControllerRef.current) {
          const controller = createTutorSpeechController()
          if (controller) {
            speechControllerRef.current = controller
            // Start listening if we're in a listening phase
            if (phaseRef.current === 'listening') {
              try {
                controller.start()
              } catch {
                // noop
              }
            }
          } else {
            console.warn('[tutor_listen] Voice capture unavailable; continuing without STT.')
          }
        }
      }
    } else {
      // Turn off STT — destroy speech controller, downgrade mode
      destroySpeechController()
      const currentMode = sessionModeRef.current
      if (currentMode === 'tutor_listen') {
        sessionModeRef.current = 'tutor_narrate'
        setSessionMode('tutor_narrate')
      }
    }
  }, [active, createTutorSpeechController, destroySpeechController, startPassiveTutor])

  const toggle = useCallback(async () => {
    if (busy) return
    if (active) {
      await stop()
      return
    }
    if (accessPending) {
      addToastRef.current('Loading Voice Mode access for this business.', 'info', 1800)
      return
    }
    if (!visible || !configured) {
      addToastRef.current(`Enable Voice Mode in Business Profile settings to use it in the ${transportLabel}.`, 'info')
      return
    }
    if (!voiceSupported) {
      const reason =
        captureTransport === 'unavailable'
          ? 'Voice capture is unavailable in this browser.'
          : 'Voice playback is unavailable in this browser.'
      addToastRef.current(reason, 'warning', 2400)
      return
    }

    setBusy(true)
    try {
      const canStart = await onBeforeStartRef.current?.()
      if (canStart === false) {
        return
      }

      if (captureTransport === 'desktop_local') {
        const microphoneAccess = await ensureDesktopMicrophoneAccess()
        const prepared = microphoneAccess.dependencyStatus ?? null
        if (prepared) {
          setDependencyStatus(prepared)
          if (!prepared.supported) {
            throw new Error('Voice capture is unavailable in this desktop build.')
          }
          if (prepared.installState === 'approval_declined') {
            addToastRef.current('Voice Mode installation was cancelled.', 'info', 2200)
            return
          }
          if (prepared.installState === 'installer_unavailable') {
            throw new Error('This desktop build is missing the local voice runtime bundle.')
          }
          if (prepared.installState === 'install_failed') {
            throw new Error(prepared.lastError || 'Voice runtime installation failed.')
          }
          if (prepared.installState !== 'ready') {
            throw new Error('Voice runtime is not ready yet.')
          }
        }

        if (!microphoneAccess.granted) {
          if (microphoneAccess.promptDeclined) {
            addToastRef.current('Voice Mode start was cancelled.', 'info', 2000)
            return
          }
          if (microphoneAccess.settingsOpened) {
            addToastRef.current('Enable microphone access in System Settings, then try Voice Mode again.', 'info', 2600)
            return
          }
          throw new Error(
            microphoneAccess.error ||
              (microphoneAccess.status === 'denied'
                ? 'Microphone access is denied for Stimulir. Enable it in System Settings to use Voice Mode.'
                : microphoneAccess.status === 'restricted'
                  ? 'Microphone access is restricted on this Mac.'
                  : 'Microphone permission is required to use Voice Mode.')
          )
        }
      } else if (captureTransport === 'browser_recognition') {
        await primeBrowserMicrophoneCapture()
      }

      await startVoiceSession('conversation')
      addToastRef.current(
        preview ? `Voice Mode is listening in this ${transportLabel}.` : 'Voice Mode is listening.',
        'success',
        2200
      )
    } catch (error: any) {
      const message = normalizeVoiceErrorMessage(error, 'Unable to start Voice Mode.')
      reportVoiceError(message, 'conversation')
      await stop(true)
    } finally {
      setBusy(false)
    }
  }, [
    accessPending,
    active,
    busy,
    captureTransport,
    configured,
    preview,
    startVoiceSession,
    stop,
    transportLabel,
    visible,
    voiceSupported,
  ])

  const helperText = useMemo(() => {
    if (!visible) return null
    if (busy) return `Preparing Voice Mode in this ${transportLabel}...`
    if (accessPending) return 'Loading Voice Mode access for this business...'
    if (listening) return 'Listening for your next instruction...'
    if (processing) return 'Thinking...'
    if (phase === 'speaking') return 'Speaking...'
    if (active) return `Voice Mode is armed in this ${transportLabel}.`
    if (!configured) return `Enable Voice Mode in Business Profile settings to use it in the ${transportLabel}.`
    if (!voiceSupported) {
      if (captureTransport === 'unavailable') return 'Voice capture is unavailable in this browser.'
      return 'Voice playback is unavailable in this browser.'
    }
    if (captureTransport === 'desktop_local' && dependencyStatus?.installState === 'approval_required') {
      return 'Voice runs locally in the desktop app. First use asks for install approval.'
    }
    if (captureTransport === 'desktop_local' && dependencyStatus?.installState === 'installer_unavailable') {
      return 'This build is missing the packaged local voice runtime bundle.'
    }
    if (captureTransport === 'desktop_local' && dependencyStatus?.installState === 'install_failed' && dependencyStatus.lastError) {
      return `Voice runtime error: ${dependencyStatus.lastError}`
    }
    if (captureTransport === 'browser_recognition' && playbackTransport === 'cloud_audio') {
      return preview
        ? 'Voice Mode is enabled as a preview and uses browser capture with cloud speech playback.'
        : 'Voice Mode uses browser capture with cloud speech playback.'
    }
    return preview ? 'Voice Mode is enabled as a preview for this business.' : `Voice Mode runs in the ${transportLabel}.`
  }, [
    accessPending,
    active,
    busy,
    captureTransport,
    configured,
    dependencyStatus,
    listening,
    phase,
    playbackTransport,
    preview,
    processing,
    transportLabel,
    visible,
    voiceSupported,
  ])

  const title = useMemo(() => {
    if (!visible) return 'Voice Mode is unavailable for this context'
    if (active) return 'Turn off Voice Mode'
    if (accessPending) return 'Loading Voice Mode access'
    if (!configured) return `Enable Voice Mode in Business Profile settings to use it in the ${transportLabel}.`
    if (!voiceSupported) return 'Voice Mode is unavailable in this browser'
    if (busy) return 'Preparing Voice Mode'
    if (preview) return 'Turn on Voice Mode (Preview)'
    return 'Turn on Voice Mode'
  }, [accessPending, active, busy, configured, preview, transportLabel, visible, voiceSupported])

  return {
    dependencyStatus,
    sessionId,
    sessionMode,
    active,
    busy,
    listening,
    processing,
    phase,
    helperText,
    title,
    actionable: !busy && configured && voiceSupported,
    toggle: () => {
      void toggle()
    },
    startPassiveTutor,
    stop,
    tutorNarrationEnabled,
    tutorListeningEnabled,
    setTutorNarration,
    setTutorListening,
  }
}
