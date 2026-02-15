const { app, BrowserWindow, dialog, ipcMain, shell } = require('electron');
const { autoUpdater } = require('electron-updater');
const fs = require('fs');
const path = require('path');

if (process.platform === 'win32') {
  try {
    if (require('electron-squirrel-startup')) {
      app.quit();
    }
  } catch (_err) {
    // Optional dependency for Windows installers only.
  }
}

function setupAutoUpdate() {
  const feedUrl = process.env.ELECTRON_UPDATE_URL;

  try {
    if (feedUrl) {
      autoUpdater.setFeedURL({ provider: 'generic', url: feedUrl });
    }
    autoUpdater.on('error', (error) => {
      console.warn('[electron] auto-update error:', error?.message || error);
    });
    autoUpdater.on('update-downloaded', () => {
      autoUpdater.quitAndInstall();
    });
    autoUpdater.checkForUpdatesAndNotify();
  } catch (error) {
    console.warn('[electron] auto-update setup skipped:', error?.message || error);
  }
}

function createWindow() {
  const devDockIcon = path.join(__dirname, '../build/icon.png');
  if (process.platform === 'darwin' && !app.isPackaged && app.dock && fs.existsSync(devDockIcon)) {
    try {
      app.dock.setIcon(devDockIcon);
    } catch (_err) {
      // Best-effort only.
    }
  }

  const mainWindow = new BrowserWindow({
    width: 1280,
    height: 840,
    minWidth: 1100,
    minHeight: 700,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      nodeIntegration: false,
      contextIsolation: true,
    },
  });

  const devServerUrl = process.env.VITE_DEV_SERVER_URL || (!app.isPackaged ? 'http://127.0.0.1:5174' : undefined);
  if (devServerUrl) {
    mainWindow.loadURL(devServerUrl);
  } else {
    mainWindow.loadFile(path.join(__dirname, '../dist/index.html'));
  }

  mainWindow.webContents.on('did-fail-load', (_event, errorCode, errorDescription, validatedURL) => {
    console.warn('[electron] did-fail-load', { errorCode, errorDescription, validatedURL });
  });
}

app.on('ready', () => {
  createWindow();
  if (app.isPackaged) {
    setupAutoUpdate();
  }
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit();
  }
});

app.on('activate', () => {
  if (BrowserWindow.getAllWindows().length === 0) {
    createWindow();
  }
});

ipcMain.handle('desktop:choose-workspace', async () => {
  const result = await dialog.showOpenDialog({
    title: 'Select Local Workspace',
    properties: ['openDirectory', 'createDirectory', 'promptToCreate'],
  });
  if (result.canceled || !Array.isArray(result.filePaths) || result.filePaths.length === 0) {
    return null;
  }
  return result.filePaths[0];
});

ipcMain.handle('desktop:open-full-disk-access-settings', async () => {
  try {
    // Apple-supported deep link for Privacy settings.
    await shell.openExternal('x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles');
    return true;
  } catch (_error) {
    return false;
  }
});
