import { transcribeDesktopVoice } from '@/lib/voice/desktop-voice-runtime'

const DESKTOP_CHUNK_MIME_CANDIDATES = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus']
const DESKTOP_SILENCE_RMS_THRESHOLD = 0.018
const DESKTOP_MIN_UTTERANCE_MS = 650
const DESKTOP_MAX_UTTERANCE_MS = 8_500
const DESKTOP_SILENCE_END_MS = 950
const DESKTOP_ANALYZER_INTERVAL_MS = 120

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

function pickSupportedMediaRecorderMimeType(): string | undefined {
  if (typeof MediaRecorder === 'undefined' || typeof MediaRecorder.isTypeSupported !== 'function') {
    return undefined
  }
  for (const candidate of DESKTOP_CHUNK_MIME_CANDIDATES) {
    if (MediaRecorder.isTypeSupported(candidate)) {
      return candidate
    }
  }
  return undefined
}

export function desktopTranscriptionControllerSupported(): boolean {
  return typeof window !== 'undefined' &&
    typeof navigator !== 'undefined' &&
    Boolean(window.electron?.transcribeVoiceAudio) &&
    typeof MediaRecorder !== 'undefined' &&
    Boolean(navigator?.mediaDevices?.getUserMedia)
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

export function createDesktopTranscriptionController(callbacks: BrowserSpeechCallbacks): BrowserSpeechController {
  if (!desktopTranscriptionControllerSupported()) {
    throw new Error('Local desktop transcription is unavailable in this build.')
  }

  const mimeType = pickSupportedMediaRecorderMimeType()
  let active = false
  let listening = false
  let processing = false
  let stream: MediaStream | null = null
  let mediaRecorder: MediaRecorder | null = null
  let recordedChunks: BlobPart[] = []
  let audioContext: AudioContext | null = null
  let analyser: AnalyserNode | null = null
  let sourceNode: MediaStreamAudioSourceNode | null = null
  let utteranceStartedAt = 0
  let speechDetectedAt = 0
  let lastSpeechAt = 0
  let monitorTimer: number | null = null
  let maxDurationTimer: number | null = null
  let stoppingRecorder = false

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

  const clearTimers = () => {
    if (monitorTimer !== null) {
      window.clearTimeout(monitorTimer)
      monitorTimer = null
    }
    if (maxDurationTimer !== null) {
      window.clearTimeout(maxDurationTimer)
      maxDurationTimer = null
    }
  }

  const stopRecorder = () => {
    if (!mediaRecorder || mediaRecorder.state === 'inactive') return
    try {
      stoppingRecorder = true
      mediaRecorder.stop()
    } catch {
      stoppingRecorder = false
    }
  }

  const releaseAudioResources = () => {
    clearTimers()
    stopRecorder()
    mediaRecorder = null
    recordedChunks = []
    setListening(false)
    try {
      sourceNode?.disconnect()
    } catch {
      // noop
    }
    sourceNode = null
    analyser = null
    if (audioContext) {
      void audioContext.close().catch(() => undefined)
    }
    audioContext = null
    if (stream) {
      for (const track of stream.getTracks()) {
        try {
          track.stop()
        } catch {
          // noop
        }
      }
    }
    stream = null
  }

  const monitorAudioLevels = () => {
    if (!active || !analyser || !mediaRecorder || mediaRecorder.state === 'inactive') return
    const now = Date.now()
    const samples = new Float32Array(analyser.fftSize)
    analyser.getFloatTimeDomainData(samples)
    let sumSquares = 0
    for (const sample of samples) {
      sumSquares += sample * sample
    }
    const rms = Math.sqrt(sumSquares / Math.max(1, samples.length))
    if (rms >= DESKTOP_SILENCE_RMS_THRESHOLD) {
      if (!speechDetectedAt) {
        speechDetectedAt = now
      }
      lastSpeechAt = now
    }

    if (
      speechDetectedAt > 0 &&
      now - utteranceStartedAt >= DESKTOP_MIN_UTTERANCE_MS &&
      now - lastSpeechAt >= DESKTOP_SILENCE_END_MS
    ) {
      clearTimers()
      stopRecorder()
      return
    }

    monitorTimer = window.setTimeout(monitorAudioLevels, DESKTOP_ANALYZER_INTERVAL_MS)
  }

  const transcribeCapturedChunk = async () => {
    const blob = new Blob(recordedChunks, { type: mimeType || 'audio/webm' })
    recordedChunks = []

    const durationMs = Date.now() - utteranceStartedAt
    if (blob.size === 0) {
      return
    }
    if (speechDetectedAt <= 0 || durationMs < DESKTOP_MIN_UTTERANCE_MS) {
      return
    }

    const buffer = new Uint8Array(await blob.arrayBuffer())
    const transcription = await transcribeDesktopVoice(buffer, blob.type || mimeType || 'audio/webm', 'en')
    if (!transcription.success) {
      throw new Error(transcription.error || 'Local voice transcription failed.')
    }
    const text = String(transcription.text || '').trim()
    if (text) {
      await callbacks.onTranscript(text)
    }
  }

  const startRecorderLoop = async () => {
    if (!active) return
    if (!stream) {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      })
    }

    if (!audioContext) {
      audioContext = new AudioContext()
    }
    if (audioContext.state === 'suspended') {
      await audioContext.resume()
    }
    if (!sourceNode) {
      sourceNode = audioContext.createMediaStreamSource(stream)
    }
    if (!analyser) {
      analyser = audioContext.createAnalyser()
      analyser.fftSize = 2048
      sourceNode.connect(analyser)
    }

    recordedChunks = []
    utteranceStartedAt = Date.now()
    speechDetectedAt = 0
    lastSpeechAt = utteranceStartedAt
    stoppingRecorder = false

    mediaRecorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream)
    mediaRecorder.ondataavailable = (event) => {
      if (event.data && event.data.size > 0) {
        recordedChunks.push(event.data)
      }
    }
    mediaRecorder.onerror = (event: any) => {
      callbacks.onError?.(event?.error?.message || 'Audio capture failed while recording.')
    }
    mediaRecorder.onstop = () => {
      clearTimers()
      setListening(false)
      if (!stoppingRecorder) return
      stoppingRecorder = false
      if (!active) return

      setProcessing(true)
      callbacks.onInterimTranscript?.('')
      void transcribeCapturedChunk()
        .catch((error: any) => {
          callbacks.onError?.(error?.message || 'Unable to transcribe local voice audio.')
        })
        .finally(() => {
          setProcessing(false)
          if (active) {
            void startRecorderLoop().catch((error: any) => {
              callbacks.onError?.(error?.message || 'Unable to continue Voice Mode recording.')
            })
          }
        })
    }

    mediaRecorder.start(250)
    setListening(true)
    monitorAudioLevels()
    maxDurationTimer = window.setTimeout(() => {
      stopRecorder()
    }, DESKTOP_MAX_UTTERANCE_MS)
  }

  return {
    start() {
      if (active) return
      active = true
      void startRecorderLoop().catch((error: any) => {
        active = false
        releaseAudioResources()
        setProcessing(false)
        callbacks.onError?.(error?.message || 'Unable to start local Voice Mode.')
      })
    },
    stop() {
      if (!active) return
      active = false
      clearTimers()
      callbacks.onInterimTranscript?.('')
      setProcessing(false)
      releaseAudioResources()
    },
    destroy() {
      active = false
      clearTimers()
      callbacks.onInterimTranscript?.('')
      setProcessing(false)
      releaseAudioResources()
    },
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
    if (errorCode === 'network') {
      active = false
      clearRestart()
      callbacks.onInterimTranscript?.('')
      callbacks.onError?.(
        'Voice recognition service is unavailable in this Electron build. Microphone access is working, but speech recognition failed upstream.'
      )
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
