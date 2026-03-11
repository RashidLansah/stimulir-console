import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import {
  browserSpeechRecognitionSupported,
  createBrowserSpeechController,
  createDesktopTranscriptionController,
  desktopTranscriptionControllerSupported,
  primeBrowserMicrophoneCapture,
  type BrowserSpeechController,
} from '@/lib/voice/browser-speech'
import {
  ensureDesktopMicrophoneAccess,
  getDesktopVoiceDependencyStatus,
  prepareDesktopVoiceDependencies,
  stopDesktopVoicePlayback,
  type DesktopVoiceDependencyStatus,
} from '@/lib/voice/desktop-voice-runtime'

type ToastKind = 'success' | 'info' | 'warning' | 'error'

interface UseDesktopVoiceModeOptions {
  visible: boolean
  configured: boolean
  accessPending: boolean
  desktopOnly: boolean
  preview: boolean
  addToast: (message: string, kind?: ToastKind, duration?: number) => void
  onBeforeStart?: () => Promise<boolean> | boolean
  onTranscript: (text: string) => Promise<void> | void
  onError?: (message: string) => void
}

export interface DesktopVoiceModeState {
  dependencyStatus: DesktopVoiceDependencyStatus | null
  active: boolean
  busy: boolean
  listening: boolean
  processing: boolean
  helperText: string | null
  title: string
  actionable: boolean
  toggle: () => void
  stop: (silent?: boolean) => Promise<void>
}

export function useDesktopVoiceMode({
  visible,
  configured,
  accessPending,
  desktopOnly,
  preview,
  addToast,
  onBeforeStart,
  onTranscript,
  onError,
}: UseDesktopVoiceModeOptions): DesktopVoiceModeState {
  const [dependencyStatus, setDependencyStatus] = useState<DesktopVoiceDependencyStatus | null>(null)
  const [busy, setBusy] = useState(false)
  const [active, setActive] = useState(false)
  const [listening, setListening] = useState(false)
  const [processing, setProcessing] = useState(false)
  const [interimTranscript, setInterimTranscript] = useState('')
  const [lastTranscript, setLastTranscript] = useState('')
  const controllerRef = useRef<BrowserSpeechController | null>(null)

  const clearSessionState = useCallback(() => {
    setListening(false)
    setProcessing(false)
    setInterimTranscript('')
    setLastTranscript('')
  }, [])

  const stop = useCallback(
    async (silent: boolean = false) => {
      controllerRef.current?.stop()
      controllerRef.current?.destroy()
      controllerRef.current = null
      await stopDesktopVoicePlayback().catch(() => false)
      clearSessionState()
      setActive(false)
      if (!silent) {
        addToast('Voice Mode turned off.', 'info', 1800)
      }
    },
    [addToast, clearSessionState]
  )

  useEffect(() => {
    if (!visible) {
      setDependencyStatus(null)
      void stop(true)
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
  }, [stop, visible])

  useEffect(() => {
    return () => {
      void stop(true)
    }
  }, [stop])

  const startListening = useCallback(async () => {
    await primeBrowserMicrophoneCapture()

    controllerRef.current?.destroy()
    const callbacks = {
      onTranscript: async (text: string) => {
        const trimmed = String(text || '').trim()
        if (!trimmed) return
        setLastTranscript(trimmed)
        await onTranscript(trimmed)
      },
      onInterimTranscript: (text: string) => {
        setInterimTranscript(String(text || '').trim())
      },
      onListeningChange: (next: boolean) => {
        setListening(next)
      },
      onProcessingChange: (next: boolean) => {
        setProcessing(next)
      },
      onError: (message: string) => {
        const msg = message || 'Voice recognition failed.'
        onError?.(msg)
      },
    }

    if (desktopTranscriptionControllerSupported()) {
      controllerRef.current = createDesktopTranscriptionController(callbacks)
    } else if (browserSpeechRecognitionSupported()) {
      controllerRef.current = createBrowserSpeechController(callbacks)
    } else {
      throw new Error('Speech recognition is unavailable in this desktop build.')
    }

    controllerRef.current.start()
    setActive(true)
  }, [onError, onTranscript])

  const toggle = useCallback(async () => {
    if (busy) return
    if (active) {
      await stop()
      return
    }
    if (desktopOnly) return
    if (accessPending) {
      addToast('Loading Voice Mode access for this business.', 'info', 1800)
      return
    }
    if (!visible || !configured) {
      addToast('Enable Voice Mode in Business Profile settings to use it in the desktop app.', 'info')
      return
    }

    setBusy(true)
    try {
      const canStart = await onBeforeStart?.()
      if (canStart === false) {
        return
      }

      const prepared = await prepareDesktopVoiceDependencies()
      setDependencyStatus(prepared)

      if (!prepared.supported) {
        addToast('Voice Mode currently supports the macOS desktop app only.', 'warning')
        return
      }
      if (prepared.installState === 'approval_declined') {
        addToast('Voice Mode installation was cancelled.', 'info', 2200)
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

      const microphoneAccess = await ensureDesktopMicrophoneAccess()
      if (!microphoneAccess.granted) {
        if (microphoneAccess.promptDeclined) {
          addToast('Voice Mode start was cancelled.', 'info', 2000)
          return
        }
        if (microphoneAccess.settingsOpened) {
          addToast('Enable microphone access in System Settings, then try Voice Mode again.', 'info', 2600)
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

      await startListening()
      addToast(preview ? 'Voice Mode is listening on this desktop app.' : 'Voice Mode is listening.', 'success', 2200)
    } catch (error: any) {
      const msg = error?.message || 'Unable to start Voice Mode.'
      onError?.(msg)
    } finally {
      setBusy(false)
    }
  }, [accessPending, active, addToast, busy, configured, desktopOnly, onBeforeStart, onError, preview, startListening, stop, visible])

  const helperText = useMemo(() => {
    if (!visible) return null
    if (busy) return 'Preparing the local voice runtime for this desktop app...'
    if (accessPending) return 'Loading Voice Mode access for this business...'
    if (processing && lastTranscript) return `Working on: "${lastTranscript}"`
    if (interimTranscript) return `Listening: "${interimTranscript}"`
    if (listening) return 'Listening for your next instruction...'
    if (active) return 'Voice Mode is armed locally on this machine.'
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
    return preview ? 'Voice Mode is enabled as a preview for this business.' : 'Voice Mode runs locally in the desktop app.'
  }, [accessPending, active, busy, configured, dependencyStatus, desktopOnly, interimTranscript, lastTranscript, listening, preview, processing, visible])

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
    active,
    busy,
    listening,
    processing,
    helperText,
    title,
    actionable: !busy && !desktopOnly && configured,
    toggle: () => {
      void toggle()
    },
    stop,
  }
}
