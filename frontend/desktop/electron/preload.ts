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
  openFullDiskAccessSettings: () => ipcRenderer.invoke('desktop:open-full-disk-access-settings'),
  getVoiceDependencyStatus: () => ipcRenderer.invoke('desktop:voice-dependencies-status'),
  prepareVoiceDependencies: () => ipcRenderer.invoke('desktop:prepare-voice-dependencies'),
  getMicrophoneAccessStatus: () => ipcRenderer.invoke('desktop:microphone-access-status'),
  ensureMicrophoneAccess: () => ipcRenderer.invoke('desktop:ensure-microphone-access'),
  speakVoiceText: (text: string) => ipcRenderer.invoke('desktop:voice-speak', text),
  stopVoiceTextPlayback: () => ipcRenderer.invoke('desktop:voice-stop-speaking'),
})
