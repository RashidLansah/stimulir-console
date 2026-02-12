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
});
