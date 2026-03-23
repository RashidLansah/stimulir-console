import { contextBridge, ipcRenderer } from 'electron'

contextBridge.exposeInMainWorld('electron', {
  ipcRenderer: {
    send: (channel: string, data: any) => ipcRenderer.send(channel, data),
    on: (channel: string, func: (...args: any[]) => void) => {
      const subscription = (_event: any, ...args: any[]) => func(...args)
      ipcRenderer.on(channel, subscription)
      return () => ipcRenderer.removeListener(channel, subscription)
    },
  },
  chooseWorkspace: () => ipcRenderer.invoke('desktop:choose-workspace'),
  getLocalRuntimePrefs: () => ipcRenderer.invoke('desktop:get-local-runtime-prefs'),
  setLocalRuntimePrefs: (prefs: unknown) => ipcRenderer.invoke('desktop:set-local-runtime-prefs', prefs),
  getStimulirHomePaths: () => ipcRenderer.invoke('desktop:get-stimulir-home-paths'),
  openFullDiskAccessSettings: () => ipcRenderer.invoke('desktop:open-full-disk-access-settings'),
  requestLocalSystemAccessApproval: (workspacePath: string) =>
    ipcRenderer.invoke('desktop:request-local-system-access', { workspacePath }),
  writeClipboardText: (text: string) => ipcRenderer.invoke('desktop:clipboard-write', text),
  getVoiceDependencyStatus: () => ipcRenderer.invoke('desktop:voice-dependencies-status'),
  prepareVoiceDependencies: () => ipcRenderer.invoke('desktop:prepare-voice-dependencies'),
  getMicrophoneAccessStatus: () => ipcRenderer.invoke('desktop:microphone-access-status'),
  ensureMicrophoneAccess: () => ipcRenderer.invoke('desktop:ensure-microphone-access'),
  transcribeVoiceAudio: (audioBytes: Uint8Array | number[] | string, mimeType?: string, language: string = 'en') =>
    ipcRenderer.invoke('desktop:voice-transcribe', { audioBytes, mimeType, language }),
  speakVoiceText: (text: string) => ipcRenderer.invoke('desktop:voice-speak', text),
  stopVoiceTextPlayback: () => ipcRenderer.invoke('desktop:voice-stop-speaking'),
  focusMainWindow: () => ipcRenderer.invoke('desktop:focus-main-window'),
  managedAuth: {
    openLocalSession: (payload: unknown) => ipcRenderer.invoke('desktop:managed-auth-open-local', payload),
    snapshotLocalSession: (payload: unknown) => ipcRenderer.invoke('desktop:managed-auth-snapshot-local', payload),
    closeLocalSession: (payload: unknown) => ipcRenderer.invoke('desktop:managed-auth-close-local', payload),
    getLocalSessionStatus: (payload: unknown) => ipcRenderer.invoke('desktop:managed-auth-status-local', payload),
    focusLocalSession: (payload: unknown) => ipcRenderer.invoke('desktop:managed-auth-focus-local', payload),
    onEvent: (handler: (event: unknown) => void) => {
      const subscription = (_event: Electron.IpcRendererEvent, payload: unknown) => handler(payload)
      ipcRenderer.on('desktop:managed-auth-event', subscription)
      return () => ipcRenderer.removeListener('desktop:managed-auth-event', subscription)
    },
  },
  memoryLink: {
    start: () => ipcRenderer.invoke('desktop:memory-link-start'),
    connect: (payload: { apiBaseUrl: string; token: string; businessProfileId: string }) =>
      ipcRenderer.invoke('desktop:memory-link-connect', payload),
    disconnect: () => ipcRenderer.invoke('desktop:memory-link-disconnect'),
    stop: () => ipcRenderer.invoke('desktop:memory-link-stop'),
    getStatus: () => ipcRenderer.invoke('desktop:memory-link-status'),
    checkUpdate: () => ipcRenderer.invoke('desktop:memory-link-check-update'),
    ensureBinary: () => ipcRenderer.invoke('desktop:memory-link-ensure-binary'),
  },
  localDevWorker: {
    getCapabilities: () => ipcRenderer.invoke('desktop:local-dev-worker-capabilities'),
    listSessions: (params: unknown) => ipcRenderer.invoke('desktop:local-dev-worker-list-sessions', params),
    getSession: (sessionId: string) => ipcRenderer.invoke('desktop:local-dev-worker-get-session', sessionId),
    createSession: (request: unknown) => ipcRenderer.invoke('desktop:local-dev-worker-create-session', request),
    terminateSession: (sessionId: string) => ipcRenderer.invoke('desktop:local-dev-worker-terminate-session', sessionId),
    keepAlive: (sessionId: string) => ipcRenderer.invoke('desktop:local-dev-worker-keepalive', sessionId),
    getEnvironment: (sessionId: string) => ipcRenderer.invoke('desktop:local-dev-worker-get-environment', sessionId),
    executeAction: (request: unknown) => ipcRenderer.invoke('desktop:local-dev-worker-execute-action', request),
    getAction: (actionId: string) => ipcRenderer.invoke('desktop:local-dev-worker-get-action', actionId),
    cancelAction: (actionId: string) => ipcRenderer.invoke('desktop:local-dev-worker-cancel-action', actionId),
    getActionOutput: (actionId: string, offset = 0) =>
      ipcRenderer.invoke('desktop:local-dev-worker-get-action-output', actionId, offset),
    listFiles: (sessionId: string, requestedPath: string, options?: unknown) =>
      ipcRenderer.invoke('desktop:local-dev-worker-list-files', sessionId, requestedPath, options),
    readFile: (sessionId: string, requestedPath: string) =>
      ipcRenderer.invoke('desktop:local-dev-worker-read-file', sessionId, requestedPath),
    searchFiles: (sessionId: string, pattern: string, options?: unknown) =>
      ipcRenderer.invoke('desktop:local-dev-worker-search-files', sessionId, pattern, options),
    onEvent: (handler: (event: unknown) => void) => {
      const subscription = (_event: Electron.IpcRendererEvent, payload: unknown) => handler(payload)
      ipcRenderer.on('desktop:local-dev-worker-event', subscription)
      return () => ipcRenderer.removeListener('desktop:local-dev-worker-event', subscription)
    },
  },
})
