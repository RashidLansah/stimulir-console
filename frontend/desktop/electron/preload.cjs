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
  openFullDiskAccessSettings: () => ipcRenderer.invoke('desktop:open-full-disk-access-settings'),
  getVoiceDependencyStatus: () => ipcRenderer.invoke('desktop:voice-dependencies-status'),
  prepareVoiceDependencies: () => ipcRenderer.invoke('desktop:prepare-voice-dependencies'),
  getMicrophoneAccessStatus: () => ipcRenderer.invoke('desktop:microphone-access-status'),
  ensureMicrophoneAccess: () => ipcRenderer.invoke('desktop:ensure-microphone-access'),
  speakVoiceText: (text) => ipcRenderer.invoke('desktop:voice-speak', text),
  stopVoiceTextPlayback: () => ipcRenderer.invoke('desktop:voice-stop-speaking'),
});
