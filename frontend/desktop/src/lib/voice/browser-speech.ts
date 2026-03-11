type SpeechRecognitionResultLike = {
  readonly isFinal: boolean
  readonly length: number
  [index: number]: {
    transcript: string
  }
}

type SpeechRecognitionEventLike = {
  readonly resultIndex: number
  readonly results: {
    readonly length: number
    [index: number]: SpeechRecognitionResultLike
  }
}

type SpeechRecognitionErrorEventLike = {
  readonly error?: string
  readonly message?: string
}

type SpeechRecognitionLike = {
  continuous: boolean
  interimResults: boolean
  lang: string
  maxAlternatives?: number
  onaudiostart: (() => void) | null
  onaudioend: (() => void) | null
  onend: (() => void) | null
  onerror: ((event: SpeechRecognitionErrorEventLike) => void) | null
  onresult: ((event: SpeechRecognitionEventLike) => void) | null
  start: () => void
  stop: () => void
  abort: () => void
}

type SpeechRecognitionConstructor = new () => SpeechRecognitionLike

export interface BrowserSpeechCallbacks {
  onTranscript: (text: string) => Promise<void> | void
  onInterimTranscript?: (text: string) => void
  onListeningChange?: (listening: boolean) => void
  onProcessingChange?: (processing: boolean) => void
  onError?: (message: string) => void
}

export interface BrowserSpeechController {
  start: () => void
  stop: () => void
  destroy: () => void
}

export async function primeBrowserMicrophoneCapture(): Promise<void> {
  if (typeof navigator === 'undefined') {
    throw new Error('Browser microphone capture is unavailable in this environment.')
  }

  const mediaDevices = navigator.mediaDevices
  if (!mediaDevices?.getUserMedia) {
    throw new Error('Microphone capture is unavailable in this desktop build.')
  }

  let stream: MediaStream | null = null
  try {
    stream = await mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    })
  } catch (error: any) {
    const message = String(error?.message || '').trim()
    throw new Error(message || 'Unable to access the microphone for Voice Mode.')
  } finally {
    stream?.getTracks().forEach((track) => {
      try {
        track.stop()
      } catch {
        // noop
      }
    })
  }
}

function getRecognitionConstructor(): SpeechRecognitionConstructor | null {
  if (typeof window === 'undefined') return null
  const candidate = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition
  return typeof candidate === 'function' ? (candidate as SpeechRecognitionConstructor) : null
}

export function browserSpeechRecognitionSupported(): boolean {
  return Boolean(getRecognitionConstructor())
}

export function createBrowserSpeechController(callbacks: BrowserSpeechCallbacks): BrowserSpeechController {
  const RecognitionCtor = getRecognitionConstructor()
  if (!RecognitionCtor) {
    throw new Error('Speech recognition is unavailable in this desktop build.')
  }

  const recognition = new RecognitionCtor()
  recognition.continuous = true
  recognition.interimResults = true
  recognition.lang = 'en-GB'
  recognition.maxAlternatives = 1

  let active = false
  let listening = false
  let processing = false
  let restartTimer: number | null = null

  const setListening = (next: boolean) => {
    if (listening === next) return
    listening = next
    callbacks.onListeningChange?.(next)
  }

  const setProcessing = (next: boolean) => {
    if (processing === next) return
    processing = next
    callbacks.onProcessingChange?.(next)
  }

  const clearRestart = () => {
    if (restartTimer !== null) {
      window.clearTimeout(restartTimer)
      restartTimer = null
    }
  }

  const safeStart = () => {
    if (!active) return
    clearRestart()
    try {
      recognition.start()
    } catch (error: any) {
      const message = String(error?.message || '').toLowerCase()
      if (message.includes('already started') || message.includes('start')) {
        return
      }
      callbacks.onError?.(error?.message || 'Unable to start speech recognition.')
    }
  }

  const scheduleRestart = () => {
    if (!active) return
    clearRestart()
    restartTimer = window.setTimeout(() => {
      safeStart()
    }, 450)
  }

  recognition.onaudiostart = () => {
    setListening(true)
  }

  recognition.onaudioend = () => {
    setListening(false)
  }

  recognition.onend = () => {
    setListening(false)
    callbacks.onInterimTranscript?.('')
    if (active && !processing) {
      scheduleRestart()
    }
  }

  recognition.onerror = (event) => {
    setListening(false)
    const errorCode = String(event?.error || '').trim().toLowerCase()
    if (!errorCode || errorCode === 'aborted' || errorCode === 'no-speech') {
      if (active && !processing) scheduleRestart()
      return
    }
    if (errorCode === 'audio-capture') {
      callbacks.onError?.('No microphone input is available for Voice Mode.')
    } else if (errorCode === 'not-allowed' || errorCode === 'service-not-allowed') {
      callbacks.onError?.('Microphone access is denied for Voice Mode.')
    } else {
      callbacks.onError?.(event?.message || `Voice recognition error: ${errorCode}`)
    }
    if (active && !processing) scheduleRestart()
  }

  recognition.onresult = (event) => {
    let interim = ''
    const finals: string[] = []

    for (let index = event.resultIndex; index < event.results.length; index += 1) {
      const result = event.results[index]
      const chunk = String(result?.[0]?.transcript || '').trim()
      if (!chunk) continue
      if (result.isFinal) {
        finals.push(chunk)
      } else {
        interim = `${interim} ${chunk}`.trim()
      }
    }

    callbacks.onInterimTranscript?.(interim)

    const finalTranscript = finals.join(' ').trim()
    if (!finalTranscript || processing) return

    setProcessing(true)
    setListening(false)
    callbacks.onInterimTranscript?.('')
    try {
      recognition.stop()
    } catch {
      // noop
    }

    Promise.resolve(callbacks.onTranscript(finalTranscript))
      .catch((error: any) => {
        callbacks.onError?.(error?.message || 'Unable to process the voice transcript.')
      })
      .finally(() => {
        setProcessing(false)
        if (active) {
          scheduleRestart()
        }
      })
  }

  return {
    start() {
      active = true
      safeStart()
    },
    stop() {
      active = false
      clearRestart()
      callbacks.onInterimTranscript?.('')
      setProcessing(false)
      setListening(false)
      try {
        recognition.abort()
      } catch {
        // noop
      }
    },
    destroy() {
      active = false
      clearRestart()
      callbacks.onInterimTranscript?.('')
      setProcessing(false)
      setListening(false)
      recognition.onresult = null
      recognition.onerror = null
      recognition.onend = null
      recognition.onaudiostart = null
      recognition.onaudioend = null
      try {
        recognition.abort()
      } catch {
        // noop
      }
    },
  }
}
