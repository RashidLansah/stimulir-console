const { app, BrowserWindow, dialog, ipcMain, shell, systemPreferences } = require('electron');
const { autoUpdater } = require('electron-updater');
const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');

const VOICE_RUNTIME_DIR_NAME = 'voice-runtime';
const VOICE_RUNTIME_STATE_FILE = 'state.json';
const VOICE_RUNTIME_STATE_VERSION = 1;

let mainWindow = null;
let activeVoiceSpeechProcess = null;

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

  mainWindow = new BrowserWindow({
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

function stopActiveVoiceSpeech() {
  if (!activeVoiceSpeechProcess) return false;
  try {
    activeVoiceSpeechProcess.kill('SIGTERM');
  } catch (_error) {
    return false;
  } finally {
    activeVoiceSpeechProcess = null;
  }
  return true;
}

function getVoiceRuntimeRoot() {
  return path.join(app.getPath('userData'), VOICE_RUNTIME_DIR_NAME);
}

function getVoiceRuntimeStatePath() {
  return path.join(getVoiceRuntimeRoot(), VOICE_RUNTIME_STATE_FILE);
}

function resolveVoiceInstallerPath() {
  const candidates = [];
  const configured = String(process.env.STIMULIR_VOICE_INSTALLER_PATH || '').trim();
  if (configured) {
    candidates.push(configured);
  }

  const packagedCandidate = path.join(process.resourcesPath, 'voice-runtime', 'install.sh');
  const devCandidate = path.join(app.getAppPath(), 'electron', 'voice-runtime', 'install.sh');
  candidates.push(packagedCandidate, devCandidate);

  return candidates.find((candidate) => {
    try {
      return Boolean(candidate) && fs.existsSync(candidate);
    } catch (_error) {
      return false;
    }
  }) || null;
}

async function readVoiceRuntimeState() {
  const defaults = {
    stateVersion: VOICE_RUNTIME_STATE_VERSION,
    approvedAt: null,
    approvedByAppVersion: null,
    installedAt: null,
    lastError: null,
  };

  try {
    const raw = await fs.promises.readFile(getVoiceRuntimeStatePath(), 'utf8');
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object') {
      return defaults;
    }
    return {
      ...defaults,
      approvedAt: typeof parsed.approvedAt === 'string' ? parsed.approvedAt : null,
      approvedByAppVersion: typeof parsed.approvedByAppVersion === 'string' ? parsed.approvedByAppVersion : null,
      installedAt: typeof parsed.installedAt === 'string' ? parsed.installedAt : null,
      lastError: typeof parsed.lastError === 'string' ? parsed.lastError : null,
    };
  } catch (_error) {
    return defaults;
  }
}

async function writeVoiceRuntimeState(nextState) {
  const payload = {
    stateVersion: VOICE_RUNTIME_STATE_VERSION,
    approvedAt: nextState.approvedAt || null,
    approvedByAppVersion: nextState.approvedByAppVersion || null,
    installedAt: nextState.installedAt || null,
    lastError: nextState.lastError || null,
  };
  await fs.promises.mkdir(getVoiceRuntimeRoot(), { recursive: true });
  await fs.promises.writeFile(getVoiceRuntimeStatePath(), JSON.stringify(payload, null, 2), 'utf8');
  return payload;
}

function buildVoiceRuntimeStatus(state) {
  const installerPath = resolveVoiceInstallerPath();
  const supported = process.platform === 'darwin';
  const approved = Boolean(state.approvedAt);
  const installed = Boolean(state.installedAt);

  let installState = 'approval_required';
  if (!supported) {
    installState = 'unsupported';
  } else if (installed) {
    installState = 'ready';
  } else if (approved) {
    installState = installerPath ? 'not_installed' : 'installer_unavailable';
  }

  return {
    supported,
    approved,
    installed,
    installerAvailable: Boolean(installerPath),
    installState,
    installPath: installerPath,
    runtimePath: getVoiceRuntimeRoot(),
    approvedAt: state.approvedAt || null,
    installedAt: state.installedAt || null,
    lastError: state.lastError || null,
  };
}

function getMicrophoneAccessStatus() {
  if (process.platform !== 'darwin') return 'unsupported';
  try {
    return systemPreferences.getMediaAccessStatus('microphone');
  } catch (_error) {
    return 'unknown';
  }
}

async function promptForVoiceDependencyApproval() {
  const windowRef = mainWindow || BrowserWindow.getFocusedWindow() || undefined;
  const result = await dialog.showMessageBox(windowRef, {
    type: 'question',
    buttons: ['Install', 'Cancel'],
    defaultId: 0,
    cancelId: 1,
    title: 'Install Local Voice Runtime',
    message: 'Voice Mode needs local runtime components the first time it is used on this desktop app.',
    detail:
      'This prepares the local voice runtime components on this machine. Nothing will be installed unless you approve it.',
    noLink: true,
  });
  return result.response === 0;
}

async function runVoiceInstaller(installerPath) {
  return await new Promise((resolve, reject) => {
    const child = spawn(installerPath, [getVoiceRuntimeRoot()], {
      stdio: ['ignore', 'pipe', 'pipe'],
      shell: process.platform === 'win32',
      env: {
        ...process.env,
        STIMULIR_VOICE_RUNTIME_ROOT: getVoiceRuntimeRoot(),
      },
    });

    let stderr = '';

    child.stderr.on('data', (chunk) => {
      stderr += String(chunk || '');
    });

    child.on('error', (error) => {
      reject(error);
    });

    child.on('close', (code) => {
      if (code === 0) {
        resolve();
        return;
      }
      reject(new Error((stderr || `Installer exited with code ${code}`).trim()));
    });
  });
}

app.on('ready', () => {
  createWindow();
  if (app.isPackaged) {
    setupAutoUpdate();
  }
});

app.on('window-all-closed', () => {
  stopActiveVoiceSpeech();
  if (process.platform !== 'darwin') {
    app.quit();
  }
});

app.on('activate', () => {
  if (BrowserWindow.getAllWindows().length === 0) {
    createWindow();
  }
});

app.on('before-quit', () => {
  stopActiveVoiceSpeech();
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

ipcMain.handle('desktop:voice-dependencies-status', async () => {
  const state = await readVoiceRuntimeState();
  return buildVoiceRuntimeStatus(state);
});

ipcMain.handle('desktop:prepare-voice-dependencies', async () => {
  let state = await readVoiceRuntimeState();
  let status = buildVoiceRuntimeStatus(state);
  if (!status.supported || status.installed) {
    return status;
  }

  if (!status.approved) {
    const approved = await promptForVoiceDependencyApproval();
    if (!approved) {
      return {
        ...status,
        installState: 'approval_declined',
      };
    }
    state = await writeVoiceRuntimeState({
      ...state,
      approvedAt: new Date().toISOString(),
      approvedByAppVersion: app.getVersion(),
      lastError: null,
    });
    status = buildVoiceRuntimeStatus(state);
  }

  if (!status.installerAvailable || !status.installPath) {
    return status;
  }

  try {
    await runVoiceInstaller(status.installPath);
    state = await writeVoiceRuntimeState({
      ...state,
      installedAt: new Date().toISOString(),
      lastError: null,
    });
    return buildVoiceRuntimeStatus(state);
  } catch (error) {
    state = await writeVoiceRuntimeState({
      ...state,
      lastError: error instanceof Error ? error.message : 'Voice runtime installation failed',
    });
    return {
      ...buildVoiceRuntimeStatus(state),
      installState: 'install_failed',
    };
  }
});

ipcMain.handle('desktop:microphone-access-status', async () => {
  const status = getMicrophoneAccessStatus();
  return {
    status,
    granted: status === 'granted',
  };
});

ipcMain.handle('desktop:ensure-microphone-access', async () => {
  const initialStatus = getMicrophoneAccessStatus();
  if (initialStatus === 'granted') {
    return { status: initialStatus, granted: true, error: null };
  }
  if (process.platform !== 'darwin' || typeof systemPreferences.askForMediaAccess !== 'function') {
    return {
      status: initialStatus,
      granted: false,
      error: initialStatus === 'unsupported' ? 'Microphone access is unsupported on this platform.' : null,
    };
  }

  try {
    const granted = await systemPreferences.askForMediaAccess('microphone');
    const status = getMicrophoneAccessStatus();
    return {
      status,
      granted: granted && status === 'granted',
      error: null,
    };
  } catch (error) {
    return {
      status: getMicrophoneAccessStatus(),
      granted: false,
      error: error instanceof Error ? error.message : 'Unable to request microphone access',
    };
  }
});

ipcMain.handle('desktop:voice-speak', async (_event, text) => {
  if (process.platform !== 'darwin') {
    return { success: false, error: 'Voice playback is only supported on macOS desktop builds.' };
  }

  const safeText = String(text || '').trim();
  if (!safeText) {
    return { success: true, spokenText: '' };
  }

  stopActiveVoiceSpeech();

  return await new Promise((resolve) => {
    const child = spawn('say', ['-r', '185', safeText], {
      stdio: ['ignore', 'ignore', 'pipe'],
    });
    activeVoiceSpeechProcess = child;

    let stderr = '';
    child.stderr.on('data', (chunk) => {
      stderr += String(chunk || '');
    });

    child.on('error', (error) => {
      if (activeVoiceSpeechProcess === child) {
        activeVoiceSpeechProcess = null;
      }
      resolve({
        success: false,
        error: error instanceof Error ? error.message : 'Voice playback failed.',
      });
    });

    child.on('close', (code, signal) => {
      if (activeVoiceSpeechProcess === child) {
        activeVoiceSpeechProcess = null;
      }
      if (code === 0 || signal === 'SIGTERM') {
        resolve({ success: true, spokenText: safeText });
        return;
      }
      resolve({
        success: false,
        error: (stderr || `Voice playback exited with code ${code}`).trim(),
      });
    });
  });
});

ipcMain.handle('desktop:voice-stop-speaking', async () => {
  return stopActiveVoiceSpeech();
});
