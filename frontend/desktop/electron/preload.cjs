const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('electron', {
  ipcRenderer: {
    send: (channel, data) => ipcRenderer.send(channel, data),
    on: (channel, func) => {
      const subscription = (_event, ...args) => func(...args);
      ipcRenderer.on(channel, subscription);
      return () => ipcRenderer.removeListener(channel, subscription);
    },
  },
  chooseWorkspace: () => ipcRenderer.invoke('desktop:choose-workspace'),
  getLocalRuntimePrefs: () => ipcRenderer.invoke('desktop:get-local-runtime-prefs'),
  setLocalRuntimePrefs: (prefs) => ipcRenderer.invoke('desktop:set-local-runtime-prefs', prefs),
  getStimulirHomePaths: () => ipcRenderer.invoke('desktop:get-stimulir-home-paths'),
  openFullDiskAccessSettings: () => ipcRenderer.invoke('desktop:open-full-disk-access-settings'),
  requestLocalSystemAccessApproval: (workspacePath) =>
    ipcRenderer.invoke('desktop:request-local-system-access', { workspacePath }),
  writeClipboardText: (text) => ipcRenderer.invoke('desktop:clipboard-write', text),
  getVoiceDependencyStatus: () => ipcRenderer.invoke('desktop:voice-dependencies-status'),
  prepareVoiceDependencies: () => ipcRenderer.invoke('desktop:prepare-voice-dependencies'),
  getMicrophoneAccessStatus: () => ipcRenderer.invoke('desktop:microphone-access-status'),
  ensureMicrophoneAccess: () => ipcRenderer.invoke('desktop:ensure-microphone-access'),
  transcribeVoiceAudio: (audioBytes, mimeType, language = 'en') =>
    ipcRenderer.invoke('desktop:voice-transcribe', { audioBytes, mimeType, language }),
  speakVoiceText: (text) => ipcRenderer.invoke('desktop:voice-speak', text),
  stopVoiceTextPlayback: () => ipcRenderer.invoke('desktop:voice-stop-speaking'),
  focusMainWindow: () => ipcRenderer.invoke('desktop:focus-main-window'),
  managedAuth: {
    openLocalSession: (payload) => ipcRenderer.invoke('desktop:managed-auth-open-local', payload),
    snapshotLocalSession: (payload) => ipcRenderer.invoke('desktop:managed-auth-snapshot-local', payload),
    closeLocalSession: (payload) => ipcRenderer.invoke('desktop:managed-auth-close-local', payload),
    getLocalSessionStatus: (payload) => ipcRenderer.invoke('desktop:managed-auth-status-local', payload),
    focusLocalSession: (payload) => ipcRenderer.invoke('desktop:managed-auth-focus-local', payload),
    onEvent: (handler) => {
      const subscription = (_event, payload) => handler(payload);
      ipcRenderer.on('desktop:managed-auth-event', subscription);
      return () => ipcRenderer.removeListener('desktop:managed-auth-event', subscription);
    },
  },
  memoryLink: {
    start: () => ipcRenderer.invoke('desktop:memory-link-start'),
    connect: (payload) => ipcRenderer.invoke('desktop:memory-link-connect', payload),
    disconnect: () => ipcRenderer.invoke('desktop:memory-link-disconnect'),
    stop: () => ipcRenderer.invoke('desktop:memory-link-stop'),
    getStatus: () => ipcRenderer.invoke('desktop:memory-link-status'),
    checkUpdate: () => ipcRenderer.invoke('desktop:memory-link-check-update'),
    ensureBinary: () => ipcRenderer.invoke('desktop:memory-link-ensure-binary'),
  },
  localDevWorker: {
    getCapabilities: () => ipcRenderer.invoke('desktop:local-dev-worker-capabilities'),
    listSessions: (params) => ipcRenderer.invoke('desktop:local-dev-worker-list-sessions', params),
    getSession: (sessionId) => ipcRenderer.invoke('desktop:local-dev-worker-get-session', sessionId),
    createSession: (request) => ipcRenderer.invoke('desktop:local-dev-worker-create-session', request),
    terminateSession: (sessionId) => ipcRenderer.invoke('desktop:local-dev-worker-terminate-session', sessionId),
    keepAlive: (sessionId) => ipcRenderer.invoke('desktop:local-dev-worker-keepalive', sessionId),
    getEnvironment: (sessionId) => ipcRenderer.invoke('desktop:local-dev-worker-get-environment', sessionId),
    executeAction: (request) => ipcRenderer.invoke('desktop:local-dev-worker-execute-action', request),
    getAction: (actionId) => ipcRenderer.invoke('desktop:local-dev-worker-get-action', actionId),
    cancelAction: (actionId) => ipcRenderer.invoke('desktop:local-dev-worker-cancel-action', actionId),
    getActionOutput: (actionId, offset = 0) =>
      ipcRenderer.invoke('desktop:local-dev-worker-get-action-output', actionId, offset),
    listFiles: (sessionId, requestedPath, options) =>
      ipcRenderer.invoke('desktop:local-dev-worker-list-files', sessionId, requestedPath, options),
    readFile: (sessionId, requestedPath) =>
      ipcRenderer.invoke('desktop:local-dev-worker-read-file', sessionId, requestedPath),
    searchFiles: (sessionId, pattern, options) =>
      ipcRenderer.invoke('desktop:local-dev-worker-search-files', sessionId, pattern, options),
    onEvent: (handler) => {
      const subscription = (_event, payload) => handler(payload);
      ipcRenderer.on('desktop:local-dev-worker-event', subscription);
      return () => ipcRenderer.removeListener('desktop:local-dev-worker-event', subscription);
    },
  },
});
