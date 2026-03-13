import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ConnectionState, Room, RoomEvent, Track, type RemoteTrack } from 'livekit-client'

import {
  createVoiceSession,
  sendVoiceSessionMessage,
  streamVoiceSessionEvents,
} from '@/lib/api/voice-sessions'
import {
  speakDesktopVoice,
  stopDesktopVoicePlayback,
  ensureDesktopMicrophoneAccess,
  getDesktopVoiceDependencyStatus,
  type DesktopVoiceDependencyStatus,
} from '@/lib/voice/desktop-voice-runtime'
import { createDesktopTranscriptionController, type BrowserSpeechController } from '@/lib/voice/browser-speech'

type ToastKind = 'success' | 'info' | 'warning' | 'error'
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
  desktopOnly: boolean
  preview: boolean
  businessProfileId?: string | null
  opsDomain?: string | null
  taskId?: string | null
  contextId?: string | null
  threadId?: string | null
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
  active: boolean
  busy: boolean
  listening: boolean
  processing: boolean
  phase: VoicePhase
  helperText: string | null
  title: string
  actionable: boolean
  toggle: () => void
  stop: (silent?: boolean) => Promise<void>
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

export function useDesktopVoiceMode({
  visible,
  configured,
  accessPending,
  desktopOnly,
  preview,
  businessProfileId,
  opsDomain,
  taskId,
  contextId,
  threadId,
  addToast,
  onBeforeStart,
  onError,
  onEvent,
  onSessionStarted,
  onSessionStopped,
}: UseDesktopVoiceModeOptions): DesktopVoiceModeState {
  const [dependencyStatus, setDependencyStatus] = useState<DesktopVoiceDependencyStatus | null>(null)
  const [sessionId, setSessionId] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [active, setActive] = useState(false)
  const [listening, setListening] = useState(false)
  const [processing, setProcessing] = useState(false)
  const [phase, setPhase] = useState<VoicePhase>('unknown')

  const roomRef = useRef<Room | null>(null)
  const streamAbortRef = useRef<AbortController | null>(null)
  const speechControllerRef = useRef<BrowserSpeechController | null>(null)
  const audioHostRef = useRef<HTMLDivElement | null>(null)
  const activeSessionRef = useRef<{ sessionId: string; businessProfileId: string } | null>(null)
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

  const clearSessionState = useCallback(() => {
    setListening(false)
    setProcessing(false)
    setPhase('unknown')
    phaseRef.current = 'unknown'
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

  const speakAssistantTurn = useCallback(async (text: string) => {
    const spoken = String(text || '').trim()
    if (!spoken || !activeSessionRef.current) return
    const playbackToken = speechPlaybackTokenRef.current + 1
    speechPlaybackTokenRef.current = playbackToken
    assistantPlaybackActiveRef.current = true
    stopSpeechController()
    try {
      await stopDesktopVoicePlayback()
    } catch {
      // noop
    }
    const result = await speakDesktopVoice(spoken)
    if (!result.success) {
      onErrorRef.current?.(result.error || 'Voice playback failed.')
    }
    if (speechPlaybackTokenRef.current === playbackToken) {
      assistantPlaybackActiveRef.current = false
      if (activeSessionRef.current && phaseRef.current === 'listening') {
        syncSpeechController('listening', true)
      }
    }
  }, [stopSpeechController, syncSpeechController])

  const cleanupAudioHost = useCallback(() => {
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
        onErrorRef.current?.(message)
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
    },
    [applyPhase, speakAssistantTurn]
  )

  const stop = useCallback(
    async (silent: boolean = false) => {
      if (stoppingRef.current) {
        return
      }
      stoppingRef.current = true
      try {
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
        try {
          await stopDesktopVoicePlayback()
        } catch {
          // noop
        }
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
        if (!silent) {
          addToastRef.current('Voice Mode turned off.', 'info', 1800)
        }
      } finally {
        stoppingRef.current = false
      }
    },
    [cleanupAudioHost, clearSessionState, destroySpeechController]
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

  const startVoiceSession = useCallback(async () => {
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
      })
      activeSessionRef.current = {
        sessionId: bootstrap.sessionId,
        businessProfileId: resolvedBusinessProfileId,
      }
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

      let livekitConnected = false
      try {
        await room.connect(bootstrap.livekitUrl, bootstrap.participantToken)
        await room.localParticipant.setMicrophoneEnabled(true)
        livekitConnected = true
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

      const streamAbort = new AbortController()
      streamAbortRef.current = streamAbort
      void streamVoiceSessionEvents({
        eventsUrl: bootstrap.eventsUrl,
        businessProfileId: resolvedBusinessProfileId,
        onEvent: handleVoiceEvent,
        signal: streamAbort.signal,
      }).catch((error: any) => {
        if (streamAbort.signal.aborted) return
        onErrorRef.current?.(normalizeVoiceErrorMessage(error, 'Voice event stream disconnected.'))
      })

      const speechController = createDesktopTranscriptionController({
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
          onErrorRef.current?.(message)
        },
      })
      speechControllerRef.current = speechController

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
  }, [applyPhase, businessProfileId, contextId, ensureAudioHost, handleVoiceEvent, opsDomain, taskId, threadId])

  const toggle = useCallback(async () => {
    if (busy) return
    if (active) {
      await stop()
      return
    }
    if (desktopOnly) return
    if (accessPending) {
      addToastRef.current('Loading Voice Mode access for this business.', 'info', 1800)
      return
    }
    if (!visible || !configured) {
      addToastRef.current('Enable Voice Mode in Business Profile settings to use it in the desktop app.', 'info')
      return
    }

    setBusy(true)
    try {
      const canStart = await onBeforeStartRef.current?.()
      if (canStart === false) {
        return
      }

      const microphoneAccess = await ensureDesktopMicrophoneAccess()
      const prepared = microphoneAccess.dependencyStatus ?? null
      if (prepared) {
        setDependencyStatus(prepared)
        if (!prepared.supported) {
          addToastRef.current('Voice Mode currently supports the macOS desktop app only.', 'warning')
          return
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

      await startVoiceSession()
      addToastRef.current(
        preview ? 'Voice Mode is listening on this desktop app.' : 'Voice Mode is listening.',
        'success',
        2200
      )
    } catch (error: any) {
      const message = normalizeVoiceErrorMessage(error, 'Unable to start Voice Mode.')
      onErrorRef.current?.(message)
      await stop(true)
    } finally {
      setBusy(false)
    }
  }, [
    accessPending,
    active,
    busy,
    configured,
    desktopOnly,
    preview,
    startVoiceSession,
    stop,
    visible,
  ])

  const helperText = useMemo(() => {
    if (!visible) return null
    if (busy) return 'Preparing Voice Mode on this desktop app...'
    if (accessPending) return 'Loading Voice Mode access for this business...'
    if (listening) return 'Listening for your next instruction...'
    if (processing) return 'Thinking...'
    if (phase === 'speaking') return 'Speaking...'
    if (active) return 'Voice Mode is armed on this desktop app.'
    if (!configured) return 'Enable Voice Mode in Business Profile settings to use it in the desktop app.'
    if (desktopOnly) return 'Voice Mode is available in the desktop app only'
    if (dependencyStatus?.installState === 'approval_required') {
      return 'Voice runs locally in the desktop app. First use asks for install approval.'
    }
    if (dependencyStatus?.installState === 'installer_unavailable') {
      return 'This build is missing the packaged local voice runtime bundle.'
    }
    if (dependencyStatus?.installState === 'install_failed' && dependencyStatus.lastError) {
      return `Voice runtime error: ${dependencyStatus.lastError}`
    }
    return preview ? 'Voice Mode is enabled as a preview for this business.' : 'Voice Mode runs in the desktop app.'
  }, [
    accessPending,
    active,
    busy,
    configured,
    dependencyStatus,
    desktopOnly,
    listening,
    phase,
    preview,
    processing,
    visible,
  ])

  const title = useMemo(() => {
    if (!visible) return 'Voice Mode is unavailable for this context'
    if (active) return 'Turn off Voice Mode'
    if (accessPending) return 'Loading Voice Mode access'
    if (desktopOnly) return 'Voice Mode is available in the desktop app only'
    if (!configured) return 'Enable Voice Mode in Business Profile settings to use it in the desktop app.'
    if (busy) return 'Preparing Voice Mode'
    if (preview) return 'Turn on Voice Mode (Preview)'
    return 'Turn on Voice Mode'
  }, [accessPending, active, busy, configured, desktopOnly, preview, visible])

  return {
    dependencyStatus,
    sessionId,
    active,
    busy,
    listening,
    processing,
    phase,
    helperText,
    title,
    actionable: !busy && !desktopOnly && configured,
    toggle: () => {
      void toggle()
    },
    stop,
  }
}
