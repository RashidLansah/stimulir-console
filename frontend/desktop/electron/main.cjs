const { app, BrowserWindow, clipboard, dialog, ipcMain, shell, systemPreferences, session: electronSession } = require('electron');
const { autoUpdater } = require('electron-updater');
const { randomUUID } = require('crypto');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { execFile, spawn } = require('child_process');

const STIMULIR_HOME_DIR_NAME = '.stimulir';
const STIMULIR_HOME_SUBDIRS = ['config', 'runtime', 'voice', 'skills', 'plugins', 'logs', 'memory', 'bin', 'hybrie'];
const VOICE_RUNTIME_DIR_NAME = 'runtime';
const VOICE_RUNTIME_STATE_FILE = 'state.json';
const VOICE_RUNTIME_STATE_VERSION = 1;
const VOICE_TRANSCRIBE_TIMEOUT_MS = 90_000;
const VOICE_TRANSCRIBE_MODEL = process.env.STIMULIR_VOICE_MODEL || 'tiny.en';
const HYBRIE_RUNTIME_STATE_FILE = 'state.json';
const HYBRIE_RUNTIME_STATE_VERSION = 3;
const HYBRIE_SERVER_PORT = 9099;
const HYBRIE_LOCAL_HOST_ALIAS =
  String(process.env.HYBRIE_LOCAL_HOST_ALIAS || process.env.HYBRIE_LOCAL_MOUNT_ALIAS || 'hybrie').trim() ||
  'hybrie';
const HYBRIE_INFERENCE_API_BIND = '127.0.0.1:8019';
const HYBRIE_LEGACY_SERVER_PORTS = [9090];
const HYBRIE_LEGACY_INFERENCE_API_PORTS = [8001];
const HYBRIE_D2L_MODEL_ID = 'Qwen/Qwen3-4B-Instruct-2507';
const HYBRIE_D2L_BASE_MODEL_DIRNAME = 'qwen3-4b-instruct-2507';
const HYBRIE_HEALTH_TIMEOUT_MS = 15_000;
const HYBRIE_NODE_ID_TIMEOUT_MS = 15_000;
const HYBRIE_NODE_ID_POLL_MS = 500;
const HYBRIE_STARTUP_GRACE_MS = 30_000;
const HYBRIE_CAPACITY_CACHE_MS = 30_000;
const HYBRIE_D2L_CHECKPOINT_VERSION = 'native-checkpoint-20000';
const LOCAL_RUNTIME_PREFS_FILE = 'local-runtime.json';
const LOCAL_PERMISSIONS_FILE = 'permissions.json';
const LOCAL_DEV_EVENT_CHANNEL = 'desktop:local-dev-worker-event';
const LOCAL_DEV_SESSION_EXPIRY_MS = 30 * 60 * 1000;
const MANAGED_AUTH_PROVIDER_CONFIG = {
  xero: {
    loginUrl: 'https://go.xero.com/',
    displayName: 'Xero',
    seedDomains: ['.xero.com', 'login.xero.com', 'go.xero.com'],
    cookieDomainTokens: ['xero.com'],
  },
  google: {
    loginUrl: 'https://accounts.google.com/signin/v2/identifier?service=mail',
    displayName: 'Google',
    seedDomains: ['.google.com', 'mail.google.com', 'calendar.google.com'],
    cookieDomainTokens: ['google.com', 'gmail.com'],
  },
};
const LOCAL_DEV_SUPPORTED_ACTIONS = [
  'run_command',
  'task_handoff',
  'write_file',
  'read_file',
  'edit_file',
  'delete_file',
  'list_files',
  'search_files',
  'git_status',
  'git_commit',
  'git_push',
  'npm_install',
  'npm_run',
  'python_run',
  'docker_build',
  'docker_run',
];
const STIMULIR_BUNDLE_ID = 'com.stimulir.console';
const STIMULIR_APP_NAME = 'Stimulir';

let mainWindow = null;
let activeVoiceSpeechProcess = null;
let stimulirHomeReadyPromise = null;
let voiceRuntimeMigrationPromise = null;
let voiceAgentProcess = null;
let hybrieServerProcess = null;
let hybrieServerStartedAt = 0;
let hybrieCapacityProfileCache = { value: null, expiresAt: 0 };
let hybrieCapacityProfilePromise = null;
let hybrieBaseModelBootstrapPromise = null;
let hybrieNativeCheckpointBootstrapPromise = null;
const localDevSessions = new Map();
const localDevActions = new Map();
const managedAuthWindows = new Map();
const managedAuthLastEventByProvider = new Map();

try {
  app.setName(STIMULIR_APP_NAME);
  if (process.platform === 'darwin') {
    app.setAboutPanelOptions({
      applicationName: STIMULIR_APP_NAME,
    });
  }
} catch (_error) {
  // Best-effort app identity normalization for macOS menu bar and About panel.
}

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

function execFileText(file, args, options = {}) {
  return new Promise((resolve, reject) => {
    execFile(file, args, { maxBuffer: 1024 * 1024, ...options }, (error, stdout, stderr) => {
      if (error) {
        error.stdout = stdout;
        error.stderr = stderr;
        reject(error);
        return;
      }
      resolve({
        stdout: String(stdout || ''),
        stderr: String(stderr || ''),
      });
    });
  });
}

function isTrustedRendererOrigin(rawOrigin) {
  const value = String(rawOrigin || '').trim();
  if (!value) return false;
  if (value.startsWith('file://')) return true;
  try {
    const parsed = new URL(value);
    if (parsed.protocol === 'file:') return true;
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return false;
    if (parsed.hostname === 'console.stimulir.com') return true;
    if ((parsed.hostname === '127.0.0.1' || parsed.hostname === 'localhost') && parsed.port === '5174') {
      return true;
    }
    return false;
  } catch (_error) {
    return false;
  }
}

function configureDesktopMediaPermissions() {
  const defaultSession = electronSession.defaultSession;
  if (!defaultSession || typeof defaultSession.setPermissionRequestHandler !== 'function') {
    return;
  }

  defaultSession.setPermissionRequestHandler((webContents, permission, callback, details) => {
    if (permission !== 'media') {
      callback(false);
      return;
    }

    const mediaTypes = Array.isArray(details?.mediaTypes) ? details.mediaTypes : [];
    if (mediaTypes.includes('video')) {
      callback(false);
      return;
    }

    const originCandidate =
      details?.requestingUrl ||
      details?.securityOrigin ||
      (typeof webContents?.getURL === 'function' ? webContents.getURL() : '');

    callback(isTrustedRendererOrigin(originCandidate));
  });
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
    title: STIMULIR_APP_NAME,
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

  mainWindow.webContents.on('page-title-updated', (event) => {
    event.preventDefault();
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.setTitle(STIMULIR_APP_NAME);
    }
  });

  mainWindow.webContents.on('render-process-gone', (_event, details) => {
    console.error('[electron] render-process-gone', details || {});
  });

  mainWindow.webContents.on('console-message', (_event, level, message, line, sourceId) => {
    if (level >= 2) {
      console.error('[renderer]', { level, message, line, sourceId });
    }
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

function getStimulirHomeRoot() {
  return path.join(os.homedir(), STIMULIR_HOME_DIR_NAME);
}

function getStimulirConfigRoot() {
  return path.join(getStimulirHomeRoot(), 'config');
}

function getLegacyVoiceRuntimeRoot() {
  return path.join(app.getPath('userData'), 'voice-runtime');
}

function getLegacyVoiceRuntimeStatePath() {
  return path.join(getLegacyVoiceRuntimeRoot(), VOICE_RUNTIME_STATE_FILE);
}

function getVoiceRuntimeRoot() {
  return path.join(getStimulirHomeRoot(), 'voice', VOICE_RUNTIME_DIR_NAME);
}

function getVoiceRuntimeStatePath() {
  return path.join(getStimulirHomeRoot(), 'voice', VOICE_RUNTIME_STATE_FILE);
}

function getVoiceRuntimeLogsDir() {
  return path.join(getStimulirHomeRoot(), 'logs', 'voice');
}

function getLocalRuntimePrefsPath() {
  return path.join(getStimulirConfigRoot(), LOCAL_RUNTIME_PREFS_FILE);
}

function getLocalPermissionsPath() {
  return path.join(getStimulirConfigRoot(), LOCAL_PERMISSIONS_FILE);
}

function getHybrieRuntimeRoot() {
  return path.join(getStimulirHomeRoot(), 'hybrie');
}

function getHybrieRuntimeStatePath() {
  return path.join(getHybrieRuntimeRoot(), HYBRIE_RUNTIME_STATE_FILE);
}

function getHybrieConfigPath() {
  return path.join(getHybrieRuntimeRoot(), 'config', 'hybrie-config.toml');
}

function getHybrieBinaryPath() {
  return path.join(getHybrieRuntimeRoot(), 'bin', 'hybrie-server');
}

function getHybrieLogsDir() {
  return path.join(getStimulirHomeRoot(), 'logs', 'hybrie');
}

function getHybrieLogPath() {
  return path.join(getHybrieLogsDir(), 'hybrie-server.log');
}

function getHybrieMountRoot() {
  return String(process.env.HYBRIE_MOUNT_ROOT || path.join(os.homedir(), 'hybrie-mounts')).trim();
}

function getHybrieMountSourceRoot() {
  return String(
    process.env.HYBRIE_MOUNT_SOURCE_ROOT || path.join(getHybrieRuntimeRoot(), 'mount-source')
  ).trim();
}

function getHybrieHfBucket() {
  return String(process.env.HYBRIE_HF_BUCKET || 'tosi-n/hybrie-mount').trim();
}

function buildDesktopRuntimePath() {
  const entries = [
    path.join(os.homedir(), '.local', 'bin'),
    path.join(os.homedir(), '.cargo', 'bin'),
    '/opt/homebrew/bin',
    '/usr/local/bin',
    '/usr/bin',
    '/bin',
    '/usr/sbin',
    '/sbin',
    process.env.PATH || '',
  ]
    .flatMap((entry) => String(entry || '').split(path.delimiter))
    .map((entry) => entry.trim())
    .filter(Boolean);

  return Array.from(new Set(entries)).join(path.delimiter);
}

function buildHybrieProcessEnv(extra = {}) {
  return {
    ...process.env,
    PATH: buildDesktopRuntimePath(),
    HYBRIE_LOCAL_HOST_ALIAS: process.env.HYBRIE_LOCAL_HOST_ALIAS || HYBRIE_LOCAL_HOST_ALIAS,
    HYBRIE_LOCAL_MOUNT_ALIAS: process.env.HYBRIE_LOCAL_MOUNT_ALIAS || HYBRIE_LOCAL_HOST_ALIAS,
    HYBRIE_MOUNT_SOURCE_ROOT: process.env.HYBRIE_MOUNT_SOURCE_ROOT || getHybrieMountSourceRoot(),
    HYBRIE_HF_TOKEN_FILE:
      process.env.HYBRIE_HF_TOKEN_FILE || path.join(getHybrieRuntimeRoot(), 'hf-token'),
    ...extra,
  };
}

function getHybrieModelsCacheDir() {
  return path.join(getHybrieMountRoot(), 'models', 'public');
}

function getHybrieOutputsDir() {
  return path.join(getHybrieMountRoot(), 'outputs');
}

function getHybrieD2LBaseModelDir() {
  const explicit = String(process.env.HYBRIE_D2L_BASE_MODEL_DIR || '').trim();
  if (explicit) {
    return explicit;
  }

  return path.join(getHybrieMountRoot(), 'models', 'public', HYBRIE_D2L_BASE_MODEL_DIRNAME);
}

function getHybrieRuntimeCacheRoot() {
  return path.join(getHybrieRuntimeRoot(), 'cache');
}

function getHybrieCanonicalD2LModelCacheDir() {
  return path.join(getHybrieMountRoot(), 'cache', 'doc-to-lora');
}

function getHybrieLegacyD2LModelCacheDir() {
  return path.join(getHybrieRuntimeCacheRoot(), 'doc-to-lora');
}

function isHybrieNativeCheckpointReadySync(checkpointDir) {
  if (!checkpointDir) {
    return false;
  }

  const requiredPaths = [
    path.join(checkpointDir, 'metadata.json'),
    path.join(checkpointDir, 'model.safetensors'),
  ];

  return requiredPaths.every((target) => {
    try {
      fs.accessSync(target, fs.constants.R_OK);
      return true;
    } catch (_error) {
      return false;
    }
  });
}

function getHybrieD2LNativeCheckpointDirCandidates() {
  const explicitModelCacheDir = String(process.env.HYBRIE_D2L_MODEL_CACHE || '').trim();
  const explicitCheckpointDir = String(process.env.HYBRIE_D2L_NATIVE_CHECKPOINT_DIR || '').trim();
  const checkpointVersion = HYBRIE_D2L_CHECKPOINT_VERSION;
  const candidates = [
    explicitCheckpointDir,
    explicitModelCacheDir ? path.join(explicitModelCacheDir, 'qwen_4b_d2l', checkpointVersion) : '',
    path.join(getHybrieCanonicalD2LModelCacheDir(), 'qwen_4b_d2l', checkpointVersion),
    path.join(getHybrieLegacyD2LModelCacheDir(), 'qwen_4b_d2l', checkpointVersion),
  ]
    .map((value) => String(value || '').trim())
    .filter(Boolean);

  return Array.from(new Set(candidates));
}

function getHybrieD2LModelCacheDir() {
  const explicit = String(process.env.HYBRIE_D2L_MODEL_CACHE || '').trim();
  if (explicit) {
    const explicitCheckpointDir = path.join(
      explicit,
      'qwen_4b_d2l',
      HYBRIE_D2L_CHECKPOINT_VERSION,
    );
    if (
      isHybrieNativeCheckpointReadySync(explicitCheckpointDir)
      || !isHybrieNativeCheckpointReadySync(
        path.join(getHybrieCanonicalD2LModelCacheDir(), 'qwen_4b_d2l', HYBRIE_D2L_CHECKPOINT_VERSION),
      )
    ) {
      return explicit;
    }
  }

  if (
    isHybrieNativeCheckpointReadySync(
      path.join(getHybrieCanonicalD2LModelCacheDir(), 'qwen_4b_d2l', HYBRIE_D2L_CHECKPOINT_VERSION),
    )
  ) {
    return getHybrieCanonicalD2LModelCacheDir();
  }

  if (
    isHybrieNativeCheckpointReadySync(
      path.join(getHybrieLegacyD2LModelCacheDir(), 'qwen_4b_d2l', HYBRIE_D2L_CHECKPOINT_VERSION),
    )
  ) {
    return getHybrieLegacyD2LModelCacheDir();
  }

  return explicit || getHybrieCanonicalD2LModelCacheDir();
}

const HYBRIE_BUSINESS_PROFILE_SEGMENT_RE = /^[A-Za-z0-9_-]{1,128}$/;

function normalizeHybrieBusinessProfileId(value) {
  const raw = typeof value === 'string' ? value.trim() : '';
  if (!raw) return null;
  if (!HYBRIE_BUSINESS_PROFILE_SEGMENT_RE.test(raw)) return null;
  return raw;
}

function getHybriePersistedBusinessProfileIdSync() {
  try {
    const raw = fs.readFileSync(getHybrieRuntimeStatePath(), 'utf8');
    const parsed = JSON.parse(raw);
    return normalizeHybrieBusinessProfileId(parsed?.businessProfileId);
  } catch (_error) {
    return null;
  }
}

function getHybrieD2LArtifactRoot(businessProfileId = null) {
  const explicit = String(process.env.HYBRIE_D2L_ARTIFACT_ROOT || '').trim();
  if (explicit) {
    return explicit;
  }

  const root = path.join(getHybrieMountRoot(), 'd2l-artifacts');
  const scopedBusinessProfileId =
    normalizeHybrieBusinessProfileId(businessProfileId) || getHybriePersistedBusinessProfileIdSync();
  if (!scopedBusinessProfileId) {
    return root;
  }
  return path.join(root, 'tenants', scopedBusinessProfileId);
}

function getHybrieD2LNativeCheckpointDir() {
  const candidates = getHybrieD2LNativeCheckpointDirCandidates();
  const readyCheckpoint = candidates.find((candidate) => isHybrieNativeCheckpointReadySync(candidate));
  if (readyCheckpoint) {
    return readyCheckpoint;
  }

  const existingDir = candidates.find((candidate) => {
    try {
      return fs.existsSync(candidate) && fs.statSync(candidate).isDirectory();
    } catch (_error) {
      return false;
    }
  });
  if (existingDir) {
    return existingDir;
  }

  return candidates[0] || path.join(getHybrieCanonicalD2LModelCacheDir(), 'qwen_4b_d2l', HYBRIE_D2L_CHECKPOINT_VERSION);
}

function getHybrieStorageLocalCacheDir() {
  return String(process.env.HYBRIE_LOCAL_CACHE_DIR || path.join(getHybrieMountRoot(), 'models')).trim();
}

function getHybrieBaseModelRequiredPaths(modelDir) {
  return {
    config: path.join(modelDir, 'config.json'),
    tokenizerConfig: path.join(modelDir, 'tokenizer_config.json'),
    tokenizer: path.join(modelDir, 'tokenizer.json'),
    modelWeights: path.join(modelDir, 'model.safetensors'),
    modelIndex: path.join(modelDir, 'model.safetensors.index.json'),
  };
}

function isHybrieBaseModelReadySync(modelDir = getHybrieD2LBaseModelDir()) {
  if (!modelDir) {
    return false;
  }

  const requiredPaths = getHybrieBaseModelRequiredPaths(modelDir);
  try {
    fs.accessSync(requiredPaths.config, fs.constants.R_OK);
    const hasTokenizer = [requiredPaths.tokenizerConfig, requiredPaths.tokenizer].some((target) => {
      try {
        fs.accessSync(target, fs.constants.R_OK);
        return true;
      } catch (_error) {
        return false;
      }
    });
    if (!hasTokenizer) {
      return false;
    }

    return [requiredPaths.modelWeights, requiredPaths.modelIndex].some((target) => {
      try {
        fs.accessSync(target, fs.constants.R_OK);
        return true;
      } catch (_error) {
        return false;
      }
    });
  } catch (_error) {
    return false;
  }
}

function getHybrieLocalRuntimeGrpcEndpoint() {
  return `http://127.0.0.1:${HYBRIE_SERVER_PORT}`;
}

function resolveHybrieWorkspaceRoot() {
  const candidates = [];
  const configured = String(
    process.env.STIMULIR_HYBRIE_WORKSPACE_ROOT || process.env.STIMULIR_HYBRIE_REPO_PATH || ''
  ).trim();
  if (configured) {
    candidates.push(configured);
  }

  candidates.push(
    path.resolve(__dirname, '../../../..', 'hybrie'),
    path.resolve(app.getAppPath(), '../../../..', 'hybrie'),
    path.resolve(process.cwd(), '../hybrie')
  );

  return candidates.find((candidate) => {
    try {
      return Boolean(candidate) && fs.existsSync(candidate) && fs.statSync(candidate).isDirectory();
    } catch (_error) {
      return false;
    }
  }) || null;
}

function findExistingFile(candidates) {
  for (const candidate of candidates) {
    try {
      if (Boolean(candidate) && fs.existsSync(candidate) && fs.statSync(candidate).isFile()) {
        return candidate;
      }
    } catch (_error) {
      // Ignore unreadable candidates and keep searching.
    }
  }
  return null;
}

function resolveHybrieRuntimeResourcePath(resourceName, options = {}) {
  const candidates = [];
  const configuredRuntimeDir = String(process.env.STIMULIR_HYBRIE_RUNTIME_RESOURCE_DIR || '').trim();
  if (configuredRuntimeDir) {
    candidates.push(path.join(configuredRuntimeDir, resourceName));
  }

  if (process.resourcesPath) {
    candidates.push(path.join(process.resourcesPath, 'hybrie-runtime', resourceName));
  }
  candidates.push(path.join(app.getAppPath(), 'electron', 'hybrie-runtime', resourceName));

  if (options.includeWorkspaceScripts) {
    const workspaceRoot = resolveHybrieWorkspaceRoot();
    if (workspaceRoot) {
      candidates.push(path.join(workspaceRoot, 'scripts', resourceName));
    }
  }

  return findExistingFile(candidates);
}

function resolveHybrieScriptPath(scriptName) {
  return resolveHybrieRuntimeResourcePath(scriptName, { includeWorkspaceScripts: true });
}

function getDefaultLocalWorkspacePath() {
  const candidates = [
    String(process.env.STIMULIR_DEFAULT_WORKSPACE || '').trim(),
    process.cwd(),
    app.isReady() ? app.getPath('documents') : path.join(os.homedir(), 'Documents'),
    os.homedir(),
  ].filter(Boolean);

  for (const candidate of candidates) {
    try {
      const resolved = path.resolve(candidate);
      if (resolved === path.parse(resolved).root) {
        continue;
      }
      if (fs.existsSync(resolved) && fs.statSync(resolved).isDirectory()) {
        return resolved;
      }
    } catch (_error) {
      // Ignore invalid workspace candidates.
    }
  }

  return os.homedir();
}

function normalizeLocalWorkspacePath(value) {
  const raw = typeof value === 'string' ? value.trim() : '';
  if (!raw) return getDefaultLocalWorkspacePath();
  if (raw === '/workspace' && !fs.existsSync('/workspace')) {
    return getDefaultLocalWorkspacePath();
  }
  try {
    const resolved = path.resolve(raw);
    if (resolved === path.parse(resolved).root) {
      return getDefaultLocalWorkspacePath();
    }
    return resolved;
  } catch (_error) {
    return getDefaultLocalWorkspacePath();
  }
}

function nowIso() {
  return new Date().toISOString();
}

function getLocalDevShell() {
  const candidate = String(process.env.SHELL || '').trim();
  if (candidate && fs.existsSync(candidate)) {
    return candidate;
  }
  return process.platform === 'win32' ? 'cmd.exe' : '/bin/zsh';
}

function emitLocalDevEvent(event) {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  mainWindow.webContents.send(LOCAL_DEV_EVENT_CHANNEL, event);
}

function createLocalDevCapabilities() {
  return {
    enabled: true,
    streaming: true,
    files: true,
    search: true,
    executionTargetsSupported: ['local_project'],
    permissionProfilesSupported: ['default', 'full'],
    platformLocalExecutionAllowed: true,
    supportedActions: [...LOCAL_DEV_SUPPORTED_ACTIONS],
    availabilityState: 'ready',
    lastCheckedAt: nowIso(),
  };
}

function cloneJson(value) {
  return JSON.parse(JSON.stringify(value));
}

function toLocalDevSessionSummary(session) {
  return {
    id: session.id,
    chatSessionId: session.chatSessionId,
    status: session.status,
    workingDirectory: session.environment.workingDirectory,
    executionTarget: session.environment.executionTarget,
    permissionProfile: session.environment.permissionProfile,
    clientPlatform: session.environment.clientPlatform,
    gitBranch: session.environment.gitStatus?.branch,
    lastActivityAt: session.lastActivityAt,
  };
}

function getPublicLocalDevSession(session) {
  return cloneJson({
    id: session.id,
    chatSessionId: session.chatSessionId,
    status: session.status,
    environment: session.environment,
    currentAction: session.currentAction || undefined,
    actionHistory: session.actionHistory || [],
    errorMessage: session.errorMessage || undefined,
    createdAt: session.createdAt,
    lastActivityAt: session.lastActivityAt,
    expiresAt: session.expiresAt,
  });
}

function requireLocalDevSession(sessionId) {
  const session = localDevSessions.get(String(sessionId || '').trim());
  if (!session) {
    throw new Error('Developer worker session not found');
  }
  return session;
}

function touchLocalDevSession(session) {
  session.lastActivityAt = nowIso();
  session.expiresAt = new Date(Date.now() + LOCAL_DEV_SESSION_EXPIRY_MS).toISOString();
}

async function readLocalPermissionState() {
  const defaults = { version: 1, workspaces: {} };
  try {
    await ensureStimulirHomeLayout();
    const raw = await fs.promises.readFile(getLocalPermissionsPath(), 'utf8');
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object') {
      return defaults;
    }
    return {
      version: 1,
      workspaces: parsed.workspaces && typeof parsed.workspaces === 'object' ? parsed.workspaces : {},
    };
  } catch (_error) {
    return defaults;
  }
}

async function writeLocalPermissionState(nextState) {
  await ensureStimulirHomeLayout();
  const payload = {
    version: 1,
    workspaces: nextState?.workspaces && typeof nextState.workspaces === 'object' ? nextState.workspaces : {},
  };
  await fs.promises.writeFile(getLocalPermissionsPath(), JSON.stringify(payload, null, 2), 'utf8');
  return payload;
}

async function openFullDiskAccessSettings() {
  try {
    await shell.openExternal('x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles');
    return true;
  } catch (_error) {
    return false;
  }
}

async function openMicrophoneSettings() {
  try {
    await shell.openExternal('x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone');
    return true;
  } catch (_error) {
    return false;
  }
}

async function resetMicrophoneAccessPermission() {
  if (process.platform !== 'darwin') return false;
  return await new Promise((resolve) => {
    const child = spawn('/usr/bin/tccutil', ['reset', 'Microphone', STIMULIR_BUNDLE_ID], {
      stdio: 'ignore',
    });

    child.on('error', () => resolve(false));
    child.on('close', (code) => resolve(code === 0));
  });
}

async function requestLocalSystemAccessApproval(workspacePath) {
  const normalizedWorkspace = normalizeLocalWorkspacePath(workspacePath);
  const state = await readLocalPermissionState();
  const existing = state.workspaces[normalizedWorkspace];
  if (existing?.fullAccessApprovedAt) {
    return {
      approved: true,
      workspacePath: normalizedWorkspace,
      settingsOpened: false,
      approvedAt: existing.fullAccessApprovedAt,
    };
  }

  const windowRef = mainWindow || BrowserWindow.getFocusedWindow() || undefined;
  const result = await dialog.showMessageBox(windowRef, {
    type: 'question',
    buttons: ['Cancel', 'Allow full access', 'Open Settings'],
    defaultId: 1,
    cancelId: 0,
    noLink: true,
    title: 'Approve Local System Access',
    message: 'Allow Stimulir local full access for this workspace?',
    detail: `Workspace: ${normalizedWorkspace}\n\nThis allows Stimulir to run local commands and file changes with full desktop scope for this workspace. macOS may still require Full Disk Access in System Settings.`,
  });

  if (result.response === 2) {
    const opened = await openFullDiskAccessSettings();
    return {
      approved: false,
      workspacePath: normalizedWorkspace,
      settingsOpened: opened,
      approvedAt: null,
    };
  }

  if (result.response !== 1) {
    return {
      approved: false,
      workspacePath: normalizedWorkspace,
      settingsOpened: false,
      approvedAt: null,
    };
  }

  const approvedAt = nowIso();
  await writeLocalPermissionState({
    ...state,
    workspaces: {
      ...state.workspaces,
      [normalizedWorkspace]: {
        fullAccessApprovedAt: approvedAt,
        approvedByAppVersion: app.getVersion(),
      },
    },
  });

  return {
    approved: true,
    workspacePath: normalizedWorkspace,
    settingsOpened: false,
    approvedAt,
  };
}

async function promptForLocalActionApproval(session, action) {
  const permissionProfile = session.environment.permissionProfile || 'default';
  if (permissionProfile === 'full') {
    const approval = await requestLocalSystemAccessApproval(session.environment.workingDirectory);
    if (!approval.approved) {
      throw new Error('Local full access was not approved.');
    }
    return;
  }

  const riskyActions = new Set([
    'run_command',
    'git_commit',
    'git_push',
    'npm_install',
    'npm_run',
    'python_run',
    'docker_build',
    'docker_run',
    'write_file',
    'edit_file',
    'delete_file',
  ]);
  if (!riskyActions.has(action.type)) return;

  let detail = `Workspace: ${session.environment.workingDirectory}`;
  if (action.type === 'run_command') {
    detail += `\n\nCommand:\n${String(action.params?.command || '').trim()}`;
  } else if (action.type === 'write_file' || action.type === 'edit_file' || action.type === 'delete_file') {
    detail += `\n\nPath:\n${String(action.params?.path || '').trim()}`;
  }

  const windowRef = mainWindow || BrowserWindow.getFocusedWindow() || undefined;
  const result = await dialog.showMessageBox(windowRef, {
    type: 'question',
    buttons: ['Cancel', 'Approve'],
    defaultId: 1,
    cancelId: 0,
    noLink: true,
    title: 'Approve Local Action',
    message: `Allow Stimulir to ${action.type.replace(/_/g, ' ')} in local mode?`,
    detail,
  });

  if (result.response !== 1) {
    throw new Error('Local action was not approved.');
  }
}

function assertPathWithinWorkspace(workspacePath, candidatePath) {
  const relative = path.relative(workspacePath, candidatePath);
  if (relative.startsWith('..') || path.isAbsolute(relative)) {
    throw new Error('Path is outside the approved local workspace.');
  }
}

function resolveLocalPathForSession(session, requestedPath) {
  const workspacePath = normalizeLocalWorkspacePath(session.environment.workingDirectory);
  const raw = typeof requestedPath === 'string' && requestedPath.trim() ? requestedPath.trim() : workspacePath;
  const resolved = path.isAbsolute(raw) ? path.resolve(raw) : path.resolve(workspacePath, raw);
  if (session.environment.permissionProfile !== 'full') {
    assertPathWithinWorkspace(workspacePath, resolved);
  }
  return resolved;
}

function getLocalDevActionRecord(actionId) {
  const record = localDevActions.get(String(actionId || '').trim());
  if (!record) {
    throw new Error('Developer worker action not found');
  }
  return record;
}

function updateLocalSessionEnvironment(session, nextEnvironment) {
  session.environment = {
    ...session.environment,
    ...nextEnvironment,
  };
  touchLocalDevSession(session);
  emitLocalDevEvent({
    type: 'environment_update',
    sessionId: session.id,
    data: { environment: cloneJson(nextEnvironment) },
    timestamp: nowIso(),
  });
}

function buildLocalAction(sessionId, actionType, params) {
  const startedAt = nowIso();
  return {
    id: `local-action-${randomUUID()}`,
    type: actionType,
    params: cloneJson(params || {}),
    status: 'executing',
    startedAt,
  };
}

function startLocalAction(session, action) {
  touchLocalDevSession(session);
  session.status = 'executing';
  session.currentAction = action;
  session.errorMessage = undefined;
  localDevActions.set(action.id, {
    sessionId: session.id,
    action,
    output: '',
    errorOutput: '',
    child: null,
    cancelled: false,
    timer: null,
  });
  emitLocalDevEvent({
    type: 'action_start',
    sessionId: session.id,
    data: { action: cloneJson(action) },
    timestamp: nowIso(),
  });
}

async function finalizeLocalAction(session, actionId, updates) {
  const record = getLocalDevActionRecord(actionId);
  if (record.timer) {
    clearTimeout(record.timer);
    record.timer = null;
  }
  const action = {
    ...record.action,
    output: record.output || undefined,
    errorOutput: record.errorOutput || undefined,
    completedAt: nowIso(),
    durationMs:
      record.action.startedAt
        ? Date.now() - new Date(record.action.startedAt).getTime()
        : undefined,
    ...updates,
  };
  record.action = action;
  session.currentAction = undefined;
  session.status = action.status === 'failed' ? 'error' : 'ready';
  session.errorMessage = action.status === 'failed' ? (action.error || action.errorOutput || 'Developer worker action failed') : undefined;
  session.actionHistory = [...(session.actionHistory || []), action].slice(-50);
  touchLocalDevSession(session);
  localDevActions.set(action.id, record);
  emitLocalDevEvent({
    type: action.status === 'failed' ? 'action_error' : 'action_complete',
    sessionId: session.id,
    data: action.status === 'failed'
      ? {
          action: cloneJson(action),
          error: action.error || action.errorOutput || 'Developer worker action failed',
        }
      : { action: cloneJson(action) },
    timestamp: nowIso(),
  });

  try {
    const gitStatus = await detectGitStatus(session.environment.workingDirectory);
    updateLocalSessionEnvironment(session, { gitStatus });
  } catch (_error) {
    // Ignore git refresh failures.
  }

  return action;
}

function appendLocalActionOutput(sessionId, actionId, chunk, errorStream = false) {
  if (!chunk) return;
  const record = getLocalDevActionRecord(actionId);
  const text = String(chunk);
  if (errorStream) {
    record.errorOutput += text;
  } else {
    record.output += text;
  }
  localDevActions.set(actionId, record);
  emitLocalDevEvent({
    type: errorStream ? 'action_error' : 'action_output',
    sessionId,
    data: errorStream ? { error: text } : { output: text },
    timestamp: nowIso(),
  });
}

async function runProcessCapture(command, args, options = {}) {
  return await new Promise((resolve, reject) => {
    const child = spawn(command, args, {
      cwd: options.cwd,
      env: options.env,
      stdio: ['ignore', 'pipe', 'pipe'],
    });
    let stdout = '';
    let stderr = '';
    let timedOut = false;
    let timer = null;

    if (options.timeoutMs) {
      timer = setTimeout(() => {
        timedOut = true;
        try {
          child.kill('SIGTERM');
        } catch (_error) {
          // Ignore kill failures.
        }
      }, options.timeoutMs);
    }

    child.stdout.on('data', (chunk) => {
      stdout += String(chunk || '');
    });
    child.stderr.on('data', (chunk) => {
      stderr += String(chunk || '');
    });
    child.on('error', (error) => {
      if (timer) clearTimeout(timer);
      reject(error);
    });
    child.on('close', (code, signal) => {
      if (timer) clearTimeout(timer);
      resolve({
        code: timedOut ? 124 : (typeof code === 'number' ? code : 1),
        signal,
        stdout,
        stderr,
      });
    });
  });
}

async function runShellCapture(command, options = {}) {
  const shellPath = getLocalDevShell();
  const shellArgs = process.platform === 'win32' ? ['/d', '/s', '/c', command] : ['-lc', command];
  return runProcessCapture(shellPath, shellArgs, options);
}

function resolveLocalCommand(actionType, params = {}) {
  if (actionType === 'run_command') {
    const command = String(params.command || '').trim();
    if (!command) {
      throw new Error('Command is required');
    }
    return command;
  }
  if (actionType === 'git_status') return 'git status --short --branch';
  if (actionType === 'git_commit') {
    const message = String(params.message || '').trim() || 'chore: update files';
    const files = Array.isArray(params.files) ? params.files.filter(Boolean) : [];
    const fileSuffix = files.length ? ` ${files.map((file) => `"${String(file)}"`).join(' ')}` : '';
    return `git commit${fileSuffix} -m ${JSON.stringify(message)}`;
  }
  if (actionType === 'git_push') return 'git push';
  if (actionType === 'npm_install') {
    const packages = Array.isArray(params.packages) ? params.packages.filter(Boolean) : [];
    return `npm install${packages.length ? ` ${packages.join(' ')}` : ''}`;
  }
  if (actionType === 'npm_run') {
    const script = String(params.script || '').trim();
    if (!script) throw new Error('Script is required for npm_run');
    return `npm run ${script}`;
  }
  if (actionType === 'python_run') {
    const script = String(params.script || '').trim();
    if (!script) throw new Error('Script is required for python_run');
    return `python3 -c ${JSON.stringify(script)}`;
  }
  if (actionType === 'docker_build') {
    const dockerfile = String(params.dockerfile || 'Dockerfile').trim();
    const tag = String(params.tag || '').trim();
    const contextPath = String(params.context || '.').trim();
    return `docker build -f ${dockerfile}${tag ? ` -t ${tag}` : ''} ${contextPath}`;
  }
  if (actionType === 'docker_run') {
    const image = String(params.image || '').trim();
    if (!image) throw new Error('Image is required for docker_run');
    const extraArgs = String(params.args || '').trim();
    return `docker run ${extraArgs ? `${extraArgs} ` : ''}${image}`;
  }
  throw new Error(`Unsupported action type: ${actionType}`);
}

async function detectGitStatus(workingDirectory) {
  try {
    const cwd = normalizeLocalWorkspacePath(workingDirectory);
    const branchResult = await runProcessCapture('git', ['rev-parse', '--abbrev-ref', 'HEAD'], {
      cwd,
      timeoutMs: 4000,
      env: process.env,
    });
    if (branchResult.code !== 0) return undefined;
    const statusResult = await runProcessCapture('git', ['status', '--porcelain', '--branch'], {
      cwd,
      timeoutMs: 4000,
      env: process.env,
    });
    const lines = String(statusResult.stdout || '').trim().split('\n').filter(Boolean);
    const first = lines[0] || '';
    const aheadMatch = first.match(/ahead (\d+)/i);
    const behindMatch = first.match(/behind (\d+)/i);
    return {
      branch: String(branchResult.stdout || '').trim() || 'HEAD',
      hasChanges: lines.slice(1).length > 0,
      ahead: aheadMatch ? Number(aheadMatch[1]) : 0,
      behind: behindMatch ? Number(behindMatch[1]) : 0,
    };
  } catch (_error) {
    return undefined;
  }
}

async function detectLocalRuntimes(workingDirectory) {
  const runtimes = {};
  runtimes.node = String(process.versions.node || '').trim() || undefined;
  try {
    const python = await runProcessCapture('python3', ['--version'], {
      cwd: workingDirectory,
      timeoutMs: 4000,
      env: process.env,
    });
    const raw = String(python.stdout || python.stderr || '').trim();
    if (python.code === 0 && raw) {
      runtimes.python = raw.replace(/^Python\s+/i, '');
    }
  } catch (_error) {
    // Ignore missing python.
  }
  return runtimes;
}

async function createLocalDevSession(request) {
  const workingDirectory = normalizeLocalWorkspacePath(request.workspacePath || request.workingDirectory);
  await ensureStimulirHomeLayout();
  await fs.promises.mkdir(workingDirectory, { recursive: true });
  const runtimes = await detectLocalRuntimes(workingDirectory);
  const gitStatus = await detectGitStatus(workingDirectory);
  const createdAt = nowIso();
  const session = {
    id: `local-${randomUUID()}`,
    chatSessionId: request.chatSessionId,
    status: 'ready',
    environment: {
      workingDirectory,
      envVars: {},
      runtimes,
      gitStatus,
      resources: {
        cpuLimit: 'host',
        memoryLimit: 'host',
        diskLimit: 'host',
      },
      executionTarget: 'local_project',
      permissionProfile: request.permissionProfile || 'default',
      clientPlatform: 'desktop',
    },
    actionHistory: [],
    createdAt,
    lastActivityAt: createdAt,
    expiresAt: new Date(Date.now() + LOCAL_DEV_SESSION_EXPIRY_MS).toISOString(),
  };
  localDevSessions.set(session.id, session);
  emitLocalDevEvent({
    type: 'session_created',
    sessionId: session.id,
    data: { environment: cloneJson(session.environment) },
    timestamp: createdAt,
  });
  emitLocalDevEvent({
    type: 'session_ready',
    sessionId: session.id,
    data: { environment: cloneJson(session.environment) },
    timestamp: createdAt,
  });
  return { session: getPublicLocalDevSession(session) };
}

async function listLocalFiles(sessionId, requestedPath, options = {}) {
  const session = requireLocalDevSession(sessionId);
  const rootPath = resolveLocalPathForSession(session, requestedPath);
  const recursive = Boolean(options.recursive);
  const maxDepth = Number.isFinite(Number(options.maxDepth)) ? Number(options.maxDepth) : 2;
  const pattern = typeof options.pattern === 'string' && options.pattern.trim() ? options.pattern.trim() : null;
  const results = [];

  async function walk(currentPath, depth) {
    const dirents = await fs.promises.readdir(currentPath, { withFileTypes: true });
    for (const dirent of dirents) {
      if (pattern && !dirent.name.includes(pattern)) continue;
      const fullPath = path.join(currentPath, dirent.name);
      const stat = await fs.promises.lstat(fullPath);
      results.push({
        name: dirent.name,
        path: fullPath,
        type: dirent.isSymbolicLink() ? 'symlink' : dirent.isDirectory() ? 'directory' : 'file',
        size: stat.size,
        modifiedAt: stat.mtime.toISOString(),
        permissions: (stat.mode & 0o777).toString(8),
        isHidden: dirent.name.startsWith('.'),
      });
      if (recursive && dirent.isDirectory() && depth < maxDepth) {
        await walk(fullPath, depth + 1);
      }
    }
  }

  await walk(rootPath, 0);
  return results;
}

async function readLocalFile(sessionId, requestedPath) {
  const session = requireLocalDevSession(sessionId);
  const resolvedPath = resolveLocalPathForSession(session, requestedPath);
  const content = await fs.promises.readFile(resolvedPath, 'utf8');
  return {
    path: resolvedPath,
    content,
    encoding: 'utf8',
    size: Buffer.byteLength(content, 'utf8'),
    language: path.extname(resolvedPath).replace(/^\./, '') || undefined,
    lineCount: content ? content.split(/\r?\n/).length : 0,
  };
}

async function searchLocalFiles(sessionId, pattern, options = {}) {
  const session = requireLocalDevSession(sessionId);
  const searchRoot = resolveLocalPathForSession(session, options.path || session.environment.workingDirectory);
  try {
    const args = ['--json', '--line-number', '--column', String(pattern || ''), searchRoot];
    if (typeof options.include === 'string' && options.include.trim()) {
      args.unshift('--glob', options.include.trim());
    }
    const result = await runProcessCapture('rg', args, {
      cwd: searchRoot,
      timeoutMs: 15000,
      env: process.env,
    });
    const rows = [];
    for (const line of String(result.stdout || '').split('\n')) {
      if (!line.trim()) continue;
      try {
        const parsed = JSON.parse(line);
        if (parsed.type !== 'match') continue;
        const match = parsed.data?.submatches?.[0];
        rows.push({
          path: parsed.data?.path?.text,
          line: Number(parsed.data?.line_number || 0),
          column: Number(match?.start || 0) + 1,
          match: match?.match?.text || '',
          context: parsed.data?.lines?.text || '',
        });
      } catch (_error) {
        // Ignore malformed rg lines.
      }
    }
    return rows;
  } catch (_error) {
    return [];
  }
}

async function writeLocalFile(sessionId, filePath, content, createDirs = true) {
  const session = requireLocalDevSession(sessionId);
  const resolvedPath = resolveLocalPathForSession(session, filePath);
  if (createDirs) {
    await fs.promises.mkdir(path.dirname(resolvedPath), { recursive: true });
  }
  await fs.promises.writeFile(resolvedPath, String(content ?? ''), 'utf8');
  const stat = await fs.promises.stat(resolvedPath);
  return {
    name: path.basename(resolvedPath),
    path: resolvedPath,
    type: 'file',
    size: stat.size,
    modifiedAt: stat.mtime.toISOString(),
    permissions: (stat.mode & 0o777).toString(8),
    isHidden: path.basename(resolvedPath).startsWith('.'),
  };
}

async function editLocalFile(sessionId, filePath, edits) {
  const session = requireLocalDevSession(sessionId);
  const resolvedPath = resolveLocalPathForSession(session, filePath);
  let content = await fs.promises.readFile(resolvedPath, 'utf8');
  const safeEdits = Array.isArray(edits) ? edits : [];
  for (const edit of safeEdits) {
    const oldText = String(edit?.oldText || '');
    const newText = String(edit?.newText || '');
    if (!oldText) continue;
    if (edit?.replaceAll) {
      content = content.split(oldText).join(newText);
    } else {
      content = content.replace(oldText, newText);
    }
  }
  await fs.promises.writeFile(resolvedPath, content, 'utf8');
  const stat = await fs.promises.stat(resolvedPath);
  return {
    name: path.basename(resolvedPath),
    path: resolvedPath,
    type: 'file',
    size: stat.size,
    modifiedAt: stat.mtime.toISOString(),
    permissions: (stat.mode & 0o777).toString(8),
    isHidden: path.basename(resolvedPath).startsWith('.'),
  };
}

async function deleteLocalPath(sessionId, targetPath) {
  const session = requireLocalDevSession(sessionId);
  const resolvedPath = resolveLocalPathForSession(session, targetPath);
  await fs.promises.rm(resolvedPath, { recursive: true, force: true });
  return {
    name: path.basename(resolvedPath),
    path: resolvedPath,
    type: 'file',
  };
}

async function executeImmediateLocalAction(session, action, executor) {
  startLocalAction(session, action);
  try {
    await promptForLocalActionApproval(session, action);
    const result = await executor();
    if (result && typeof result === 'object' && typeof result.path === 'string') {
      emitLocalDevEvent({
        type: 'file_changed',
        sessionId: session.id,
        data: { file: cloneJson(result) },
        timestamp: nowIso(),
      });
    }
    await finalizeLocalAction(session, action.id, {
      status: 'completed',
      result,
    });
    return { actionId: action.id, status: 'executing' };
  } catch (error) {
    const message = error instanceof Error ? error.message : 'Developer worker action failed';
    await finalizeLocalAction(session, action.id, {
      status: 'failed',
      error: message,
      exitCode: 1,
    });
    throw new Error(message);
  }
}

async function executeLocalCommandAction(session, action, command, options = {}) {
  startLocalAction(session, action);
  try {
    await promptForLocalActionApproval(session, action);
  } catch (error) {
    const message = error instanceof Error ? error.message : 'Local action was not approved.';
    await finalizeLocalAction(session, action.id, {
      status: 'failed',
      error: message,
      exitCode: 1,
    });
    throw new Error(message);
  }

  const cwd = resolveLocalPathForSession(session, options.cwd || session.environment.workingDirectory);
  const timeoutMs = Math.max(5_000, Math.min(Number(options.timeout || 120_000), 900_000));
  const env = {
    ...process.env,
    ...(options.env && typeof options.env === 'object' ? options.env : {}),
    STIMULIR_HOME: getStimulirHomeRoot(),
    STIMULIR_WORKSPACE: session.environment.workingDirectory,
  };
  const shellPath = getLocalDevShell();
  const shellArgs = process.platform === 'win32' ? ['/d', '/s', '/c', command] : ['-lc', command];

  await new Promise((resolve, reject) => {
    const child = spawn(shellPath, shellArgs, {
      cwd,
      env,
      stdio: ['pipe', 'pipe', 'pipe'],
    });
    const record = getLocalDevActionRecord(action.id);
    record.child = child;
    record.cwd = cwd;
    localDevActions.set(action.id, record);

    record.timer = setTimeout(() => {
      record.timedOut = true;
      try {
        child.kill('SIGTERM');
      } catch (_error) {
        // Ignore kill failures.
      }
    }, timeoutMs);

    child.stdout.on('data', (chunk) => appendLocalActionOutput(session.id, action.id, chunk, false));
    child.stderr.on('data', (chunk) => appendLocalActionOutput(session.id, action.id, chunk, true));
    child.on('error', async (error) => {
      try {
        await finalizeLocalAction(session, action.id, {
          status: 'failed',
          error: error instanceof Error ? error.message : 'Command execution failed',
          exitCode: 1,
        });
      } catch (_inner) {
        // Ignore finalize failure.
      }
      reject(error);
    });
    child.on('close', async (code, signal) => {
      const current = getLocalDevActionRecord(action.id);
      const cancelled = Boolean(current.cancelled);
      const exitCode =
        current.timedOut
          ? 124
          : typeof code === 'number'
            ? code
            : cancelled
              ? 130
              : 1;
      const status =
        cancelled
          ? 'cancelled'
          : exitCode === 0
            ? 'completed'
            : 'failed';

      const result = {
        cwd,
        signal: signal || null,
      };
      const finalError =
        status === 'failed'
          ? (current.errorOutput || `Command exited with code ${exitCode}`).trim()
          : status === 'cancelled'
            ? 'Command cancelled'
            : undefined;

      await finalizeLocalAction(session, action.id, {
        status,
        exitCode,
        result,
        error: finalError,
      });

      if (status === 'failed') {
        reject(new Error(finalError || 'Command failed'));
        return;
      }
      resolve();
    });
  });

  return { actionId: action.id, status: 'executing' };
}

async function executeLocalDevAction(sessionId, actionPayload) {
  const session = requireLocalDevSession(sessionId);
  const actionType = String(actionPayload?.type || '').trim();
  const params = actionPayload?.params && typeof actionPayload.params === 'object' ? actionPayload.params : {};
  if (!LOCAL_DEV_SUPPORTED_ACTIONS.includes(actionType)) {
    throw new Error(`Unsupported local action type: ${actionType}`);
  }

  const action = buildLocalAction(session.id, actionType, params);
  touchLocalDevSession(session);

  if (['run_command', 'git_status', 'git_commit', 'git_push', 'npm_install', 'npm_run', 'python_run', 'docker_build', 'docker_run'].includes(actionType)) {
    const command = resolveLocalCommand(actionType, params);
    return executeLocalCommandAction(session, action, command, params);
  }

  if (actionType === 'task_handoff') {
    return executeImmediateLocalAction(session, action, async () => ({
      handoffAccepted: true,
      summary: String(params.summary || '').trim() || 'Task handoff received',
      taskId: String(params.task_id || '').trim() || null,
    }));
  }

  if (actionType === 'write_file') {
    return executeImmediateLocalAction(session, action, async () =>
      writeLocalFile(session.id, params.path, params.content, params.createDirs !== false)
    );
  }

  if (actionType === 'read_file') {
    return executeImmediateLocalAction(session, action, async () =>
      readLocalFile(session.id, params.path)
    );
  }

  if (actionType === 'edit_file') {
    return executeImmediateLocalAction(session, action, async () =>
      editLocalFile(session.id, params.path, params.edits)
    );
  }

  if (actionType === 'delete_file') {
    return executeImmediateLocalAction(session, action, async () =>
      deleteLocalPath(session.id, params.path)
    );
  }

  if (actionType === 'list_files') {
    return executeImmediateLocalAction(session, action, async () =>
      listLocalFiles(session.id, params.path || session.environment.workingDirectory, params)
    );
  }

  if (actionType === 'search_files') {
    return executeImmediateLocalAction(session, action, async () =>
      searchLocalFiles(session.id, params.pattern, params)
    );
  }

  throw new Error(`Unsupported local action type: ${actionType}`);
}

async function ensureStimulirHomeLayout() {
  if (!stimulirHomeReadyPromise) {
    stimulirHomeReadyPromise = (async () => {
      await fs.promises.mkdir(getStimulirHomeRoot(), { recursive: true });
      await Promise.all(
        STIMULIR_HOME_SUBDIRS.map((subdir) =>
          fs.promises.mkdir(path.join(getStimulirHomeRoot(), subdir), { recursive: true })
        )
      );
    })();
  }
  return stimulirHomeReadyPromise;
}

async function migrateLegacyVoiceRuntimeIfNeeded() {
  if (!voiceRuntimeMigrationPromise) {
    voiceRuntimeMigrationPromise = (async () => {
      await ensureStimulirHomeLayout();
      const legacyRoot = getLegacyVoiceRuntimeRoot();
      const legacyStatePath = getLegacyVoiceRuntimeStatePath();
      const nextRoot = getVoiceRuntimeRoot();
      const nextStatePath = getVoiceRuntimeStatePath();

      const legacyRootExists = fs.existsSync(legacyRoot);
      const legacyStateExists = fs.existsSync(legacyStatePath);
      const nextRootExists = fs.existsSync(nextRoot);
      const nextStateExists = fs.existsSync(nextStatePath);

      if (!legacyRootExists && !legacyStateExists) return;

      if (legacyRootExists && !nextRootExists) {
        await fs.promises.cp(legacyRoot, nextRoot, { recursive: true });
      }
      if (legacyStateExists && !nextStateExists) {
        await fs.promises.copyFile(legacyStatePath, nextStatePath);
      }
    })().catch((error) => {
      console.warn('[electron] failed to migrate legacy voice runtime:', error?.message || error);
    });
  }
  return voiceRuntimeMigrationPromise;
}

async function readLocalRuntimePrefs() {
  const defaults = {
    executionTarget: 'local_project',
    permissionProfile: 'default',
    workspacePath: getDefaultLocalWorkspacePath(),
  };

  try {
    await ensureStimulirHomeLayout();
    const raw = await fs.promises.readFile(getLocalRuntimePrefsPath(), 'utf8');
    const parsed = JSON.parse(raw);
    return {
      executionTarget:
        parsed?.executionTarget === 'cloud' || parsed?.executionTarget === 'local_project'
          ? parsed.executionTarget
          : defaults.executionTarget,
      permissionProfile:
        parsed?.permissionProfile === 'default' || parsed?.permissionProfile === 'full'
          ? parsed.permissionProfile
          : defaults.permissionProfile,
      workspacePath:
        typeof parsed?.workspacePath === 'string' && parsed.workspacePath.trim()
          ? normalizeLocalWorkspacePath(parsed.workspacePath)
          : defaults.workspacePath,
    };
  } catch (_error) {
    return defaults;
  }
}

async function writeLocalRuntimePrefs(nextPrefs) {
  const current = await readLocalRuntimePrefs();
  const merged = {
    executionTarget:
      nextPrefs?.executionTarget === 'cloud' || nextPrefs?.executionTarget === 'local_project'
        ? nextPrefs.executionTarget
        : current.executionTarget,
    permissionProfile:
      nextPrefs?.permissionProfile === 'default' || nextPrefs?.permissionProfile === 'full'
        ? nextPrefs.permissionProfile
        : current.permissionProfile,
    workspacePath:
      typeof nextPrefs?.workspacePath === 'string' && nextPrefs.workspacePath.trim()
        ? normalizeLocalWorkspacePath(nextPrefs.workspacePath)
        : current.workspacePath,
  };

  await ensureStimulirHomeLayout();
  await fs.promises.writeFile(getLocalRuntimePrefsPath(), JSON.stringify(merged, null, 2), 'utf8');
  return merged;
}

function getStimulirDesktopPaths() {
  return {
    home: getStimulirHomeRoot(),
    config: getStimulirConfigRoot(),
    runtime: path.join(getStimulirHomeRoot(), 'runtime'),
    voice: path.join(getStimulirHomeRoot(), 'voice'),
    skills: path.join(getStimulirHomeRoot(), 'skills'),
    plugins: path.join(getStimulirHomeRoot(), 'plugins'),
    logs: path.join(getStimulirHomeRoot(), 'logs'),
    localRuntimePrefs: getLocalRuntimePrefsPath(),
    permissions: getLocalPermissionsPath(),
    hybrie: getHybrieRuntimeRoot(),
  };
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
  await ensureStimulirHomeLayout();
  await migrateLegacyVoiceRuntimeIfNeeded();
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
      endpointId: typeof parsed.endpointId === 'string' ? parsed.endpointId : null,
      hostname: typeof parsed.hostname === 'string' ? parsed.hostname : null,
    };
  } catch (_error) {
    return defaults;
  }
}

async function writeVoiceRuntimeState(nextState) {
  await ensureStimulirHomeLayout();
  await migrateLegacyVoiceRuntimeIfNeeded();
  const payload = {
    stateVersion: VOICE_RUNTIME_STATE_VERSION,
    approvedAt: nextState.approvedAt || null,
    approvedByAppVersion: nextState.approvedByAppVersion || null,
    installedAt: nextState.installedAt || null,
    lastError: nextState.lastError || null,
  };
  await fs.promises.mkdir(getVoiceRuntimeRoot(), { recursive: true });
  await fs.promises.mkdir(path.dirname(getVoiceRuntimeStatePath()), { recursive: true });
  await fs.promises.writeFile(getVoiceRuntimeStatePath(), JSON.stringify(payload, null, 2), 'utf8');
  return payload;
}

function buildVoiceRuntimeStatus(state) {
  const installerPath = resolveVoiceInstallerPath();
  const supported = process.platform === 'darwin';
  const approved = Boolean(state.approvedAt);
  const runtimeComponentsPresent =
    Boolean(resolveVoiceRuntimePythonPath()) &&
    Boolean(resolveVoiceRuntimeTranscriberPath()) &&
    Boolean(resolveVoiceAgentMainPath()) &&
    Boolean(resolveVoiceAgentLlmClientPath());
  const installed = Boolean(state.installedAt) && runtimeComponentsPresent;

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

async function ensureVoiceRuntimeDependenciesReady() {
  let state = await readVoiceRuntimeState();
  let status = buildVoiceRuntimeStatus(state);
  if (!status.supported) {
    return status;
  }
  if (status.installed) {
    await ensureVoiceAgentRunning();
    return buildVoiceRuntimeStatus(state);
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
    await ensureVoiceAgentRunning();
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
}

// ---------------------------------------------------------------------------
// HybrIE Runtime Sidecar
// ---------------------------------------------------------------------------

function resolveHybrieInstallerPath() {
  const candidates = [];
  const configured = String(process.env.STIMULIR_HYBRIE_INSTALLER_PATH || '').trim();
  if (configured) {
    candidates.push(configured);
  }

  const bundledInstaller = resolveHybrieRuntimeResourcePath('install.sh');
  if (bundledInstaller) {
    candidates.push(bundledInstaller);
  }

  return findExistingFile(candidates);
}

async function readHybrieRuntimeState() {
  await ensureStimulirHomeLayout();
  const defaults = {
    stateVersion: HYBRIE_RUNTIME_STATE_VERSION,
    approvedAt: null,
    approvedByAppVersion: null,
    installedAt: null,
    lastError: null,
    endpointId: null,
    hostname: null,
    desiredEnabled: null,
    businessProfileId: null,
  };

  try {
    const raw = await fs.promises.readFile(getHybrieRuntimeStatePath(), 'utf8');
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
      endpointId: typeof parsed.endpointId === 'string' ? parsed.endpointId : null,
      hostname: typeof parsed.hostname === 'string' ? parsed.hostname : null,
      desiredEnabled: typeof parsed.desiredEnabled === 'boolean' ? parsed.desiredEnabled : null,
      businessProfileId: normalizeHybrieBusinessProfileId(parsed.businessProfileId),
    };
  } catch (_error) {
    return defaults;
  }
}

async function writeHybrieRuntimeState(nextState) {
  await ensureStimulirHomeLayout();
  const payload = {
    stateVersion: HYBRIE_RUNTIME_STATE_VERSION,
    approvedAt: nextState.approvedAt || null,
    approvedByAppVersion: nextState.approvedByAppVersion || null,
    installedAt: nextState.installedAt || null,
    lastError: nextState.lastError || null,
    endpointId: nextState.endpointId || null,
    hostname: nextState.hostname || null,
    desiredEnabled: typeof nextState.desiredEnabled === 'boolean' ? nextState.desiredEnabled : null,
    businessProfileId: normalizeHybrieBusinessProfileId(nextState.businessProfileId),
  };
  await fs.promises.mkdir(getHybrieRuntimeRoot(), { recursive: true });
  await fs.promises.mkdir(path.dirname(getHybrieRuntimeStatePath()), { recursive: true });
  await fs.promises.writeFile(getHybrieRuntimeStatePath(), JSON.stringify(payload, null, 2), 'utf8');
  return payload;
}

async function writeHybrieRuntimeLastError(error, fallbackMessage = 'HybrIE runtime failed') {
  const state = await readHybrieRuntimeState();
  return await writeHybrieRuntimeState({
    ...state,
    lastError: formatRuntimeError(error, fallbackMessage),
  });
}

function redactRuntimeErrorText(value) {
  return String(value || '')
    .replace(/hf_[A-Za-z0-9_-]+/g, '[HF_TOKEN_REDACTED]')
    .replace(/gh[pousr]_[A-Za-z0-9_]+/g, '[GITHUB_TOKEN_REDACTED]')
    .replace(/(Authorization:\s*Bearer\s+)[^\s]+/gi, '$1[REDACTED]');
}

function compactRuntimeErrorText(value) {
  const normalized = redactRuntimeErrorText(value)
    .split('\n')
    .map((line) => line.trimEnd())
    .filter(Boolean)
    .join('\n')
    .trim();
  if (normalized.length <= 2000) {
    return normalized;
  }
  return `...${normalized.slice(-2000)}`;
}

function formatRuntimeError(error, fallbackMessage = 'Runtime failed') {
  const message = error instanceof Error ? error.message : fallbackMessage;
  const details = [
    error && typeof error.stderr === 'string' ? error.stderr : '',
    error && typeof error.stdout === 'string' ? error.stdout : '',
  ]
    .map((part) => compactRuntimeErrorText(part))
    .filter(Boolean);

  return compactRuntimeErrorText([message, ...details].join('\n'));
}

function readHybrieManifestVersion() {
  try {
    const raw = fs.readFileSync(path.join(getHybrieRuntimeRoot(), 'manifest.json'), 'utf8');
    const parsed = JSON.parse(raw);
    return parsed?.version || null;
  } catch (_error) {
    return null;
  }
}

function readDesiredHybrieVersion() {
  const installerPath = resolveHybrieInstallerPath();
  if (!installerPath) {
    return null;
  }

  try {
    const raw = fs.readFileSync(installerPath, 'utf8');
    const match = raw.match(/HYBRIE_VERSION="\$\{HYBRIE_VERSION:-([^"}]+)\}"/);
    return match?.[1]?.trim() || null;
  } catch (_error) {
    return null;
  }
}

function runExecFile(command, args = [], options = {}) {
  return new Promise((resolve, reject) => {
    execFile(
      command,
      args,
      {
        timeout: options.timeout || 5_000,
        maxBuffer: options.maxBuffer || 4 * 1024 * 1024,
        windowsHide: true,
        cwd: options.cwd,
        env: options.env,
      },
      (error, stdout, stderr) => {
        if (error) {
          error.stdout = stdout;
          error.stderr = stderr;
          reject(error);
          return;
        }
        resolve({
          stdout: String(stdout || ''),
          stderr: String(stderr || ''),
        });
      }
    );
  });
}

async function runBashScript(scriptPath, args = [], options = {}) {
  return await runExecFile('/bin/bash', [scriptPath, ...args], options);
}

function parseJsonOrNull(raw) {
  try {
    return JSON.parse(String(raw || ''));
  } catch (_error) {
    return null;
  }
}

function safeInteger(value) {
  const numeric = Number(value);
  if (!Number.isFinite(numeric) || numeric <= 0) {
    return 0;
  }
  return Math.round(numeric);
}

function maybeInteger(value) {
  const numeric = Number(value);
  if (!Number.isFinite(numeric) || numeric < 0) {
    return null;
  }
  return Math.round(numeric);
}

function toTomlString(value) {
  return JSON.stringify(String(value ?? ''));
}

function parseMacGpuEntries(raw) {
  const parsed = parseJsonOrNull(raw) || {};
  const entries = Array.isArray(parsed.SPDisplaysDataType) ? parsed.SPDisplaysDataType : [];
  return entries
    .map((entry, index) => {
      if (!entry || typeof entry !== 'object') return null;
      const modelName = String(
        entry.sppci_model || entry._name || entry.spdisplays_device || `GPU ${index + 1}`
      ).trim();
      if (!modelName) return null;
      const vendor = String(entry.spdisplays_vendor || '').trim() || null;
      const coreCount = maybeInteger(entry.sppci_cores);
      return {
        index,
        name: modelName,
        vendor,
        coreCount,
      };
    })
    .filter(Boolean);
}

function parseIogpuWiredLimitMb(raw) {
  const match = String(raw || '').match(/iogpu\.wired_limit_mb:\s*(\d+)/i);
  return match ? safeInteger(match[1]) : 0;
}

function parseNvidiaSmiRows(raw, hasReservedColumn) {
  return String(raw || '')
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line, index) => {
      const parts = line.split(',').map((value) => value.trim());
      if (parts.length < 3) return null;
      const totalMiB = safeInteger(parts[1]);
      const freeMiB = safeInteger(parts[2]);
      const reservedMiB = hasReservedColumn ? maybeInteger(parts[3]) : null;
      return {
        index,
        name: parts[0] || `GPU ${index + 1}`,
        vendor: 'NVIDIA',
        coreCount: null,
        totalVramBytes: totalMiB * 1024 * 1024,
        availableVramBytes: freeMiB * 1024 * 1024,
        reservedVramBytes: reservedMiB != null ? reservedMiB * 1024 * 1024 : null,
        unifiedMemory: false,
      };
    })
    .filter(Boolean);
}

async function collectDesktopCapacityProfile() {
  const hostname = os.hostname();
  const totalMemoryBytes = safeInteger(os.totalmem());
  const freeMemoryBytes = safeInteger(os.freemem());
  const cpuInfo = Array.isArray(os.cpus()) ? os.cpus() : [];
  const logicalCores = cpuInfo.length;
  const cpuModel = logicalCores > 0 ? String(cpuInfo[0]?.model || '').trim() || null : null;

  let gpuDevices = [];
  let gpuReservedVramBytes = null;
  let gpuTotalVramBytes = 0;
  let gpuAvailableVramBytes = 0;
  let unifiedMemory = false;
  let memoryReserveBytes = null;

  if (process.platform === 'darwin') {
    const [displaysResult, wiredLimitResult] = await Promise.all([
      runExecFile('/usr/sbin/system_profiler', ['SPDisplaysDataType', '-json'], { timeout: 15_000 }).catch(() => ({ stdout: '' })),
      runExecFile('/usr/sbin/sysctl', ['iogpu.wired_limit_mb'], { timeout: 3_000 }).catch(() => ({ stdout: '' })),
    ]);

    const displayEntries = parseMacGpuEntries(displaysResult.stdout);
    const wiredLimitMb = parseIogpuWiredLimitMb(wiredLimitResult.stdout);
    memoryReserveBytes = wiredLimitMb > 0
      ? null
      : Math.round(totalMemoryBytes * 0.25);
    gpuTotalVramBytes = wiredLimitMb > 0
      ? wiredLimitMb * 1024 * 1024
      : Math.max(0, totalMemoryBytes - (memoryReserveBytes || 0));
    gpuAvailableVramBytes = Math.min(freeMemoryBytes, gpuTotalVramBytes);
    gpuReservedVramBytes = memoryReserveBytes;
    unifiedMemory = true;

    const baseDevices = displayEntries.length > 0
      ? displayEntries
      : [{ index: 0, name: 'Apple GPU', vendor: 'Apple', coreCount: null }];

    gpuDevices = baseDevices.map((device, index) => ({
      index,
      name: device.name,
      vendor: device.vendor,
      coreCount: device.coreCount,
      totalVramBytes: gpuTotalVramBytes,
      availableVramBytes: gpuAvailableVramBytes,
      reservedVramBytes: gpuReservedVramBytes,
      unifiedMemory: true,
    }));
  } else {
    let nvidiaResult = null;
    let hasReservedColumn = true;
    try {
      nvidiaResult = await runExecFile(
        'nvidia-smi',
        ['--query-gpu=name,memory.total,memory.free,memory.reserved', '--format=csv,noheader,nounits'],
        { timeout: 5_000 }
      );
    } catch (_error) {
      try {
        nvidiaResult = await runExecFile(
          'nvidia-smi',
          ['--query-gpu=name,memory.total,memory.free', '--format=csv,noheader,nounits'],
          { timeout: 5_000 }
        );
        hasReservedColumn = false;
      } catch (_fallbackError) {
        nvidiaResult = null;
      }
    }

    gpuDevices = nvidiaResult
      ? parseNvidiaSmiRows(nvidiaResult.stdout, hasReservedColumn)
      : [];
    gpuTotalVramBytes = gpuDevices.reduce((sum, device) => sum + safeInteger(device.totalVramBytes), 0);
    gpuAvailableVramBytes = gpuDevices.reduce((sum, device) => sum + safeInteger(device.availableVramBytes), 0);
    const reservedValues = gpuDevices
      .map((device) => maybeInteger(device.reservedVramBytes))
      .filter((value) => value != null);
    gpuReservedVramBytes = reservedValues.length > 0
      ? reservedValues.reduce((sum, value) => sum + value, 0)
      : null;
  }

  return {
    collectedAt: new Date().toISOString(),
    host: {
      hostname,
      platform: process.platform,
      arch: process.arch,
    },
    cpu: {
      model: cpuModel,
      logicalCores,
      loadAvg1m: Number(os.loadavg()[0] || 0),
      loadAvg5m: Number(os.loadavg()[1] || 0),
      loadAvg15m: Number(os.loadavg()[2] || 0),
    },
    memory: {
      totalBytes: totalMemoryBytes,
      freeBytes: freeMemoryBytes,
      usedBytes: Math.max(0, totalMemoryBytes - freeMemoryBytes),
      reserveBytes: memoryReserveBytes,
    },
    gpu: {
      count: gpuDevices.length,
      totalVramBytes: gpuTotalVramBytes,
      availableVramBytes: gpuAvailableVramBytes,
      reservedVramBytes: gpuReservedVramBytes,
      unifiedMemory,
      devices: gpuDevices,
    },
  };
}

async function getCachedDesktopCapacityProfile(options = {}) {
  const forceRefresh = options.forceRefresh === true;
  const now = Date.now();
  if (!forceRefresh && hybrieCapacityProfileCache.value && hybrieCapacityProfileCache.expiresAt > now) {
    return hybrieCapacityProfileCache.value;
  }
  if (!forceRefresh && hybrieCapacityProfilePromise) {
    return hybrieCapacityProfilePromise;
  }

  hybrieCapacityProfilePromise = collectDesktopCapacityProfile()
    .then((profile) => {
      hybrieCapacityProfileCache = {
        value: profile,
        expiresAt: Date.now() + HYBRIE_CAPACITY_CACHE_MS,
      };
      return profile;
    })
    .catch((error) => {
      console.warn('[hybrie] Failed to collect desktop capacity profile:', error?.message || error);
      return hybrieCapacityProfileCache.value || null;
    })
    .finally(() => {
      hybrieCapacityProfilePromise = null;
    });

  return hybrieCapacityProfilePromise;
}

function defaultHybrieRuntimeReadiness() {
  return {
    mountRoot: getHybrieMountRoot(),
    mountReady: false,
    mountScriptAvailable: Boolean(resolveHybrieScriptPath('mount-hf-bucket.sh')),
    nativeCheckpointDir: getHybrieD2LNativeCheckpointDir(),
    nativeCheckpointReady: false,
    d2lReady: false,
  };
}

async function isMountActive(mountRoot) {
  try {
    const { stdout } = await runExecFile('mount', [], { timeout: 3_000 });
    return stdout.includes(` on ${mountRoot} `);
  } catch (_error) {
    return false;
  }
}

async function isHybrieNativeCheckpointReady() {
  const checkpointDir = getHybrieD2LNativeCheckpointDir();
  const requiredPaths = [
    path.join(checkpointDir, 'metadata.json'),
    path.join(checkpointDir, 'model.safetensors'),
  ];

  try {
    await Promise.all(requiredPaths.map((target) => fs.promises.access(target, fs.constants.R_OK)));
    return true;
  } catch (_error) {
    return false;
  }
}

async function isHybrieBaseModelReady() {
  const modelDir = getHybrieD2LBaseModelDir();
  const requiredPaths = getHybrieBaseModelRequiredPaths(modelDir);

  try {
    await fs.promises.access(requiredPaths.config, fs.constants.R_OK);
    const hasTokenizer = await Promise.any([
      fs.promises.access(requiredPaths.tokenizerConfig, fs.constants.R_OK),
      fs.promises.access(requiredPaths.tokenizer, fs.constants.R_OK),
    ])
      .then(() => true)
      .catch(() => false);
    if (!hasTokenizer) {
      return false;
    }

    return await Promise.any([
      fs.promises.access(requiredPaths.modelWeights, fs.constants.R_OK),
      fs.promises.access(requiredPaths.modelIndex, fs.constants.R_OK),
    ])
      .then(() => true)
      .catch(() => false);
  } catch (_error) {
    return false;
  }
}

async function collectHybrieRuntimeReadiness() {
  const base = defaultHybrieRuntimeReadiness();
  const [mountReady, baseModelReady, nativeCheckpointReady] = await Promise.all([
    isMountActive(base.mountRoot),
    isHybrieBaseModelReady(),
    isHybrieNativeCheckpointReady(),
  ]);
  return {
    ...base,
    mountReady,
    nativeCheckpointReady,
    d2lReady: mountReady && baseModelReady && nativeCheckpointReady,
  };
}

async function ensureHybrieMountReady() {
  const mountRoot = getHybrieMountRoot();
  if (!(await isMountActive(mountRoot))) {
    const scriptPath = resolveHybrieScriptPath('mount-hf-bucket.sh');
    if (!scriptPath) {
      throw new Error('HybrIE mount script is unavailable. Set STIMULIR_HYBRIE_WORKSPACE_ROOT or mount the bucket manually.');
    }

    await runBashScript(scriptPath, [], {
      timeout: 120_000,
      env: buildHybrieProcessEnv({
        HYBRIE_MOUNT_ROOT: mountRoot,
        HYBRIE_MOUNT_SOURCE_ROOT: getHybrieMountSourceRoot(),
        HYBRIE_HF_BUCKET: getHybrieHfBucket(),
      }),
    });

    if (!(await isMountActive(mountRoot))) {
      throw new Error(`HybrIE mount is not active at ${mountRoot}.`);
    }
  }

  await fs.promises.mkdir(getHybrieOutputsDir(), { recursive: true });
  await fs.promises.mkdir(getHybrieD2LArtifactRoot(), { recursive: true });
  await fs.promises.mkdir(getHybrieD2LModelCacheDir(), { recursive: true });
  await fs.promises.mkdir(getHybrieStorageLocalCacheDir(), { recursive: true });

  await ensureHybrieBaseModelReady();

  return mountRoot;
}

async function ensureHybrieBaseModelReady() {
  if (await isHybrieBaseModelReady()) {
    return getHybrieD2LBaseModelDir();
  }

  if (hybrieBaseModelBootstrapPromise) {
    await hybrieBaseModelBootstrapPromise;
    if (!(await isHybrieBaseModelReady())) {
      throw new Error(
        `HybrIE D2L base model dir is still missing required files at ${getHybrieD2LBaseModelDir()}.`
      );
    }
    return getHybrieD2LBaseModelDir();
  }

  const scriptPath = resolveHybrieScriptPath('bootstrap-base-model.sh');
  if (!scriptPath) {
    throw new Error(
      'HybrIE base model bootstrap script is unavailable. Install the updated hybrie-runtime bundle or provision the base model manually.'
    );
  }

  hybrieBaseModelBootstrapPromise = runBashScript(scriptPath, [], {
    timeout: 90 * 60_000,
    env: buildHybrieProcessEnv({
      HYBRIE_MOUNT_ROOT: getHybrieMountRoot(),
      HYBRIE_HF_BUCKET: getHybrieHfBucket(),
      HYBRIE_D2L_BASE_MODEL_DIR: getHybrieD2LBaseModelDir(),
      HYBRIE_D2L_BASE_MODEL_ID: HYBRIE_D2L_MODEL_ID,
      HYBRIE_D2L_BASE_MODEL_SOURCE_DIR: String(process.env.HYBRIE_D2L_BASE_MODEL_SOURCE_DIR || '').trim(),
    }),
  });

  try {
    await hybrieBaseModelBootstrapPromise;
  } finally {
    hybrieBaseModelBootstrapPromise = null;
  }

  if (!(await isHybrieBaseModelReady())) {
    throw new Error(
      `HybrIE D2L base model dir is still missing required files at ${getHybrieD2LBaseModelDir()}.`
    );
  }

  return getHybrieD2LBaseModelDir();
}

async function ensureHybrieNativeCheckpointReady() {
  if (await isHybrieNativeCheckpointReady()) {
    return getHybrieD2LNativeCheckpointDir();
  }

  if (hybrieNativeCheckpointBootstrapPromise) {
    await hybrieNativeCheckpointBootstrapPromise;
    if (!(await isHybrieNativeCheckpointReady())) {
      throw new Error(
        `HybrIE native adapter checkpoint is still missing at ${getHybrieD2LNativeCheckpointDir()}.`
      );
    }
    return getHybrieD2LNativeCheckpointDir();
  }

  const scriptPath = resolveHybrieScriptPath('bootstrap-native-checkpoint.sh');
  if (!scriptPath) {
    throw new Error(
      'HybrIE native checkpoint bootstrap script is unavailable. Install the updated hybrie-runtime bundle or provision the checkpoint manually.'
    );
  }

  hybrieNativeCheckpointBootstrapPromise = runBashScript(scriptPath, [], {
    timeout: 45 * 60_000,
    env: buildHybrieProcessEnv({
      HYBRIE_MOUNT_ROOT: getHybrieMountRoot(),
      HYBRIE_HF_BUCKET: getHybrieHfBucket(),
      HYBRIE_D2L_MODEL_CACHE: getHybrieD2LModelCacheDir(),
      HYBRIE_D2L_NATIVE_CHECKPOINT_DIR: getHybrieD2LNativeCheckpointDir(),
    }),
  });

  try {
    await hybrieNativeCheckpointBootstrapPromise;
  } finally {
    hybrieNativeCheckpointBootstrapPromise = null;
  }

  if (!(await isHybrieNativeCheckpointReady())) {
    throw new Error(
      `HybrIE native adapter checkpoint is still missing at ${getHybrieD2LNativeCheckpointDir()}.`
    );
  }

  return getHybrieD2LNativeCheckpointDir();
}

async function unmountHybrieMountPath(mountRoot, options = {}) {
  const stopHelpers = Boolean(options.stopHelpers);
  if (!(await isMountActive(mountRoot))) {
    return false;
  }

  const gracefulAttempts =
    process.platform === 'linux'
      ? [
          ['fusermount3', ['-u', mountRoot]],
          ['fusermount', ['-u', mountRoot]],
          ['umount', [mountRoot]],
        ]
      : process.platform === 'darwin'
        ? [
            ['diskutil', ['unmount', mountRoot]],
            ['umount', [mountRoot]],
          ]
        : [
            ['umount', [mountRoot]],
          ];

  const forceAttempts =
    process.platform === 'linux'
      ? [
          ['fusermount3', ['-uz', mountRoot]],
          ['fusermount', ['-uz', mountRoot]],
          ['umount', ['-l', mountRoot]],
          ['umount', ['-f', mountRoot]],
        ]
      : process.platform === 'darwin'
        ? [
            ['diskutil', ['unmount', 'force', mountRoot]],
            ['umount', ['-f', mountRoot]],
          ]
        : [
            ['umount', ['-f', mountRoot]],
          ];

  let lastError = null;

  async function runUnmountAttempts(attempts) {
    for (const [command, args] of attempts) {
      try {
        await runExecFile(command, args, { timeout: 30_000 });
        if (!(await isMountActive(mountRoot))) {
          return true;
        }
      } catch (error) {
        if (error?.code === 'ENOENT') {
          continue;
        }
        lastError = error;
      }
    }
    return !(await isMountActive(mountRoot));
  }

  if (await runUnmountAttempts(gracefulAttempts)) {
    if (stopHelpers) {
      await stopHybrieMountHelperProcesses(mountRoot);
    }
    return true;
  }

  if (stopHelpers) {
    await stopHybrieMountHelperProcesses(mountRoot);
    await sleep(500);
  }

  if (await runUnmountAttempts(forceAttempts)) {
    return true;
  }

  if (await isMountActive(mountRoot)) {
    const holders = await summarizeHybrieMountHolders(mountRoot);
    const holderSuffix = holders ? ` Active holders: ${holders}` : '';
    if (lastError instanceof Error) {
      throw new Error(`Failed to unmount HybrIE mount at ${mountRoot}: ${lastError.message}.${holderSuffix}`);
    }
    throw new Error(`Failed to unmount HybrIE mount at ${mountRoot}.${holderSuffix}`);
  }

  return true;
}

async function unmountHybrieMount() {
  const mountRoot = getHybrieMountRoot();
  const sourceRoot = getHybrieMountSourceRoot();
  const rootsAreDistinct = path.resolve(mountRoot) !== path.resolve(sourceRoot);
  let unmountedAny = false;

  if (rootsAreDistinct) {
    unmountedAny = (await unmountHybrieMountPath(mountRoot)) || unmountedAny;
    unmountedAny = (await unmountHybrieMountPath(sourceRoot, { stopHelpers: true })) || unmountedAny;
    if (!(await isMountActive(sourceRoot))) {
      await stopHybrieMountHelperProcesses(sourceRoot);
    }
    return unmountedAny;
  }

  return await unmountHybrieMountPath(mountRoot, { stopHelpers: true });
}

async function stopHybrieMountHelperProcesses(mountRoot) {
  let stdout = '';
  try {
    const result = await runExecFile('ps', ['ax', '-o', 'pid=', '-o', 'command='], { timeout: 5_000 });
    stdout = result.stdout;
  } catch (_error) {
    return false;
  }

  const pids = [];
  for (const rawLine of stdout.split('\n')) {
    const line = rawLine.trim();
    if (!line) continue;
    if (!line.includes('hf-mount') || !line.includes(mountRoot)) continue;
    const match = line.match(/^(\d+)\s+/);
    const pid = match ? Number(match[1]) : 0;
    if (Number.isFinite(pid) && pid > 0) {
      pids.push(pid);
    }
  }

  let stoppedAny = false;
  for (const pid of pids) {
    try {
      process.kill(pid, 'SIGTERM');
      stoppedAny = true;
    } catch (error) {
      if (error?.code !== 'ESRCH') {
        continue;
      }
    }
  }

  for (const pid of pids) {
    const exited = await waitForProcessExit(pid, 3_000);
    if (!exited) {
      try {
        process.kill(pid, 'SIGKILL');
        stoppedAny = true;
      } catch (_error) {
        // Best-effort cleanup only.
      }
    }
  }

  return stoppedAny;
}

async function summarizeHybrieMountHolders(mountRoot) {
  try {
    const { stdout } = await runExecFile('lsof', ['-nP', '+D', mountRoot], {
      timeout: 5_000,
      maxBuffer: 1024 * 1024,
    });
    const holders = new Set();
    for (const line of stdout.split('\n').slice(1)) {
      const fields = line.trim().split(/\s+/);
      if (fields[0] && fields[1]) {
        holders.add(`${fields[0]}:${fields[1]}`);
      }
      if (holders.size >= 6) break;
    }
    return [...holders].join(', ');
  } catch (_error) {
    return '';
  }
}

function buildHybrieRuntimeConfigToml() {
  const nativeCheckpointDir = getHybrieD2LNativeCheckpointDir();
  const lines = [
    '[server]',
    `host = ${toTomlString('127.0.0.1')}`,
    `port = ${HYBRIE_SERVER_PORT}`,
    'max_concurrent_requests = 1',
    'request_timeout_seconds = 300',
    '',
    '[models]',
    `cache_dir = ${toTomlString(getHybrieModelsCacheDir())}`,
    '',
    '[api]',
    `output_directory = ${toTomlString(getHybrieOutputsDir())}`,
    '',
    '[llm]',
    'enabled = true',
    'embedded_runtime_enabled = true',
    'gpu_memory_fraction = 0.7',
    '',
    '[llm.d2l]',
    'enabled = true',
    `model_id = ${toTomlString(HYBRIE_D2L_MODEL_ID)}`,
    `model_dir = ${toTomlString(getHybrieD2LBaseModelDir())}`,
    `canonical_model_id = ${toTomlString(HYBRIE_D2L_MODEL_ID)}`,
    `artifact_root = ${toTomlString(getHybrieD2LArtifactRoot())}`,
    `native_checkpoint_dir = ${toTomlString(nativeCheckpointDir)}`,
    '',
    '[storage]',
    `local_cache_dir = ${toTomlString(getHybrieStorageLocalCacheDir())}`,
    '',
    '[p2p]',
    'enabled = true',
    `transport = ${toTomlString('iroh')}`,
    '',
  ];

  return lines.join('\n');
}

async function rewriteHybrieRuntimeConfig() {
  const configPath = getHybrieConfigPath();
  await fs.promises.mkdir(path.dirname(configPath), { recursive: true });
  await fs.promises.writeFile(configPath, buildHybrieRuntimeConfigToml(), 'utf8');
  return configPath;
}

async function ensureHybrieRuntimeBootstrapReady() {
  await ensureHybrieMountReady();
  await ensureHybrieNativeCheckpointReady();
  await rewriteHybrieRuntimeConfig();
  return await collectHybrieRuntimeReadiness();
}

function buildHybrieRuntimeStatus(state, overrides = {}) {
  const installerPath = resolveHybrieInstallerPath();
  const supported = process.platform === 'darwin' || process.platform === 'linux';
  const approved = Boolean(state.approvedAt);
  const binaryExists = fs.existsSync(getHybrieBinaryPath());
  const configExists = fs.existsSync(getHybrieConfigPath());
  const version = readHybrieManifestVersion();
  const requiredVersion = readDesiredHybrieVersion();
  const needsUpdate = Boolean(requiredVersion) && version !== requiredVersion;
  const installed = Boolean(state.installedAt) && binaryExists && configExists && !needsUpdate;
  const running = typeof overrides.running === 'boolean'
    ? overrides.running
    : Boolean(hybrieServerProcess && !hybrieServerProcess.killed);
  const desiredEnabled = typeof overrides.desiredEnabled === 'boolean'
      ? overrides.desiredEnabled
      : typeof state.desiredEnabled === 'boolean'
        ? state.desiredEnabled
        : running;
  const readiness = overrides.readiness || defaultHybrieRuntimeReadiness();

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
    running,
    installerAvailable: Boolean(installerPath),
    installState,
    installPath: installerPath,
    runtimePath: getHybrieRuntimeRoot(),
    desiredEnabled,
    irohConnected: Boolean(overrides.irohConnected),
    endpointId: overrides.endpointId || state.endpointId || null,
    hostname: overrides.hostname || state.hostname || os.hostname(),
    version,
    requiredVersion,
    needsUpdate,
    businessProfileId: state.businessProfileId || null,
    readiness,
    approvedAt: state.approvedAt || null,
    installedAt: state.installedAt || null,
    lastError: state.lastError || null,
    error: overrides.error || state.lastError || null,
    capacityProfile: overrides.capacityProfile || null,
  };
}

async function isHybrieHealthy(timeoutMs = 1_500) {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(getHybrieHealthUrl(), {
      method: 'GET',
      headers: { accept: 'application/json' },
      signal: controller.signal,
    });
    return response.ok;
  } catch (_error) {
    return false;
  } finally {
    clearTimeout(timeoutId);
  }
}

async function getHybrieRuntimeStatus() {
  let state = await readHybrieRuntimeState();
  const [capacityProfile, readiness] = await Promise.all([
    getCachedDesktopCapacityProfile().catch(() => null),
    collectHybrieRuntimeReadiness().catch(() => defaultHybrieRuntimeReadiness()),
  ]);
  const baseStatus = buildHybrieRuntimeStatus(state, {
    hostname: capacityProfile?.host?.hostname || state.hostname || os.hostname(),
    capacityProfile,
    readiness,
  });

  if (!baseStatus.supported || !baseStatus.installed) {
    return baseStatus;
  }

  let endpointId = null;
  let irohConnected = false;
  let sidecarResponsive = false;
  let sidecarListenerPresent = false;

  try {
    const payload = await fetchHybrieNodeIdPayload(1_500);
    const liveEndpointId = typeof payload?.node_id === 'string' ? payload.node_id.trim() : '';
    if (liveEndpointId) {
      sidecarResponsive = true;
      endpointId = liveEndpointId;
      irohConnected = true;
      const nextHostname = capacityProfile?.host?.hostname || state.hostname || os.hostname();
      if (state.endpointId !== liveEndpointId || state.hostname !== nextHostname || state.lastError) {
        state = await writeHybrieRuntimeState({
          ...state,
          endpointId: liveEndpointId,
          hostname: nextHostname,
          lastError: null,
        });
      }
    }
  } catch (_error) {
    // The native health endpoint can block while the embedded model/adapters
    // warm up. Peering only needs node identity, so status polling must not
    // trigger heavyweight health checks.
  }

  if (!sidecarResponsive) {
    sidecarListenerPresent = await hasHybrieInferenceApiListener().catch(() => false);
  }

  if (!sidecarResponsive && sidecarListenerPresent && isHybrieServerInStartupGrace()) {
    sidecarResponsive = true;
  }

  const staleListenerError =
    !sidecarResponsive && sidecarListenerPresent
      ? `HybrIE listener on ${HYBRIE_INFERENCE_API_BIND} is unresponsive. Fully quit Stimulir or reboot macOS if it cannot be cleared.`
      : null;

  if (!sidecarResponsive && state.endpointId) {
    state = await writeHybrieRuntimeState({
      ...state,
      endpointId: null,
    });
  } else if (sidecarResponsive && state.lastError) {
    state = await writeHybrieRuntimeState({
      ...state,
      lastError: null,
    });
  }

  return buildHybrieRuntimeStatus(state, {
    running: sidecarResponsive,
    endpointId: sidecarResponsive ? endpointId : null,
    irohConnected,
    hostname: capacityProfile?.host?.hostname || state.hostname || os.hostname(),
    capacityProfile,
    readiness,
    error: staleListenerError,
  });
}

async function runHybrieInstaller(installerPath) {
  return await new Promise((resolve, reject) => {
    const child = spawn(installerPath, [getHybrieRuntimeRoot()], {
      stdio: ['ignore', 'pipe', 'pipe'],
      shell: process.platform === 'win32',
      env: buildHybrieProcessEnv({
        STIMULIR_HYBRIE_RUNTIME_ROOT: getHybrieRuntimeRoot(),
      }),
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
      reject(new Error((stderr || `Hybrie installer exited with code ${code}`).trim()));
    });
  });
}

function getHybrieHealthUrl() {
  return `http://${HYBRIE_INFERENCE_API_BIND}/v1/health`;
}

async function fetchHybrieNodeIdPayload(timeoutMs = 2_000) {
  const http = require('http');

  return await new Promise((resolve, reject) => {
    const request = http.get(`http://${HYBRIE_INFERENCE_API_BIND}/v1/node-id`, (res) => {
      let data = '';
      res.on('data', (chunk) => {
        data += chunk;
      });
      res.on('end', () => {
        try {
          resolve(JSON.parse(data));
        } catch (error) {
          reject(error);
        }
      });
    });
    request.setTimeout(timeoutMs, () => {
      request.destroy(new Error(`Timed out fetching HybrIE node id after ${timeoutMs}ms`));
    });
    request.on('error', reject);
  });
}

async function waitForHybrieEndpointId(timeoutMs = HYBRIE_NODE_ID_TIMEOUT_MS) {
  const start = Date.now();
  let lastPayload = null;
  let lastError = null;

  while (Date.now() - start < timeoutMs) {
    try {
      const payload = await fetchHybrieNodeIdPayload();
      lastPayload = payload;
      const endpointId = typeof payload?.node_id === 'string' ? payload.node_id.trim() : '';
      if (endpointId) {
        return { endpointId, payload };
      }
    } catch (error) {
      lastError = error;
    }

    await sleep(HYBRIE_NODE_ID_POLL_MS);
  }

  if (lastError instanceof Error) {
    console.warn(`[hybrie] Timed out waiting for endpoint ID: ${lastError.message}`);
  } else if (lastPayload) {
    console.warn('[hybrie] Timed out waiting for endpoint ID:', JSON.stringify(lastPayload));
  } else {
    console.warn('[hybrie] Timed out waiting for endpoint ID with no payload');
  }

  return { endpointId: null, payload: lastPayload };
}

async function waitForHybrieHealthy(timeoutMs = HYBRIE_HEALTH_TIMEOUT_MS) {
  const start = Date.now();
  let lastError = null;
  while (Date.now() - start < timeoutMs) {
    try {
      const response = await fetch(getHybrieHealthUrl(), {
        method: 'GET',
        headers: { accept: 'application/json' },
      });
      if (response.ok) {
        return true;
      }
    } catch (error) {
      lastError = error;
    }
    await sleep(500);
  }
  throw new Error(
    lastError instanceof Error
      ? `Hybrie server failed health check: ${lastError.message}`
      : 'Hybrie server failed health check'
  );
}

function isHybrieServerInStartupGrace() {
  if (!hybrieServerProcess || hybrieServerProcess.killed || !hybrieServerStartedAt) {
    return false;
  }
  return Date.now() - hybrieServerStartedAt < HYBRIE_STARTUP_GRACE_MS;
}

function getHybrieInferenceApiPort() {
  const value = Number(String(HYBRIE_INFERENCE_API_BIND).split(':').pop());
  return Number.isFinite(value) && value > 0 ? value : null;
}

function isLikelyHybrieCommand(command) {
  return String(command || '').toLowerCase().includes('hybrie');
}

async function listTcpPortListeners(port) {
  if (!port) {
    return [];
  }

  try {
    const { stdout } = await execFileText('lsof', ['-nP', `-iTCP:${port}`, '-sTCP:LISTEN', '-Fpc']);
    const listeners = [];
    let current = null;

    for (const rawLine of String(stdout || '').split('\n')) {
      const line = rawLine.trim();
      if (!line) continue;
      const field = line[0];
      const value = line.slice(1).trim();
      if (field === 'p') {
        const pid = Number(value);
        current = Number.isFinite(pid) && pid > 0 ? { pid, command: null } : null;
        if (current) {
          listeners.push(current);
        }
        continue;
      }
      if (field === 'c' && current) {
        current.command = value || null;
      }
    }

    return listeners;
  } catch (error) {
    if (error && (error.code === 1 || error.code === '1')) {
      return [];
    }
    throw error;
  }
}

async function listHybriePortListeners() {
  return await listTcpPortListeners(getHybrieInferenceApiPort());
}

function formatHybrieListenerLabel(listener) {
  if (!listener?.pid || listener.pid <= 0) {
    return listener?.command || 'unknown listener';
  }
  return listener.command ? `${listener.command} (PID ${listener.pid})` : `PID ${listener.pid}`;
}

async function hasHybrieInferenceApiListener() {
  const listeners = await listHybriePortListeners();
  return listeners.some((listener) => isLikelyHybrieCommand(listener.command));
}

function isProcessAlive(pid) {
  try {
    process.kill(pid, 0);
    return true;
  } catch (_error) {
    return false;
  }
}

async function waitForProcessExit(pid, timeoutMs = 5_000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    if (!isProcessAlive(pid)) {
      return true;
    }
    await sleep(100);
  }
  return !isProcessAlive(pid);
}

async function stopHybriePortListeners(options = {}) {
  const ignoreForeignListeners = Boolean(options.ignoreForeignListeners);
  const listeners = await listHybriePortListeners();
  let stoppedAny = false;

  for (const listener of listeners) {
    if (!listener?.pid || listener.pid <= 0) continue;
    if (hybrieServerProcess?.pid === listener.pid && !hybrieServerProcess.killed) {
      continue;
    }
    if (!isLikelyHybrieCommand(listener.command)) {
      if (ignoreForeignListeners) {
        continue;
      }
      throw new Error(
        `HybrIE port ${getHybrieInferenceApiPort()} is occupied by ${listener.command || `PID ${listener.pid}`}; refusing to terminate an unrelated process.`,
      );
    }
    try {
      process.kill(listener.pid, 'SIGTERM');
    } catch (error) {
      if (error?.code !== 'ESRCH') {
        throw error;
      }
    }
    const exited = await waitForProcessExit(listener.pid);
    if (!exited) {
      try {
        process.kill(listener.pid, 'SIGKILL');
      } catch (error) {
        if (error?.code !== 'ESRCH') {
          throw error;
        }
      }
      await waitForProcessExit(listener.pid, 1_000);
    }
    stoppedAny = true;
  }

  return stoppedAny;
}

async function stopOrphanedHybrieServerProcesses() {
  const binaryPath = getHybrieBinaryPath();
  let stdout = '';
  try {
    const result = await runExecFile('ps', ['ax', '-o', 'pid=', '-o', 'stat=', '-o', 'command='], { timeout: 5_000 });
    stdout = result.stdout;
  } catch (_error) {
    return false;
  }

  const pids = [];
  for (const rawLine of stdout.split('\n')) {
    const match = rawLine.match(/^\s*(\d+)\s+(\S+)\s+(.+)$/);
    if (!match) continue;
    const pid = Number(match[1]);
    const command = match[3] || '';
    if (!Number.isFinite(pid) || pid <= 0) continue;
    if (pid === hybrieServerProcess?.pid && !hybrieServerProcess.killed) continue;
    if (!command.includes(binaryPath)) continue;
    pids.push(pid);
  }

  let stoppedAny = false;
  for (const pid of pids) {
    try {
      process.kill(pid, 'SIGTERM');
      stoppedAny = true;
    } catch (error) {
      if (error?.code !== 'ESRCH') {
        continue;
      }
    }
  }

  for (const pid of pids) {
    const exited = await waitForProcessExit(pid, 2_000);
    if (!exited) {
      try {
        process.kill(pid, 'SIGKILL');
        stoppedAny = true;
      } catch (_error) {
        // Best-effort cleanup only.
      }
      await waitForProcessExit(pid, 500);
    }
  }

  return stoppedAny;
}

async function stopLikelyHybrieListenersOnPort(port) {
  const listeners = await listTcpPortListeners(port);
  let stoppedAny = false;

  for (const listener of listeners) {
    if (!listener?.pid || listener.pid <= 0) continue;
    if (!isLikelyHybrieCommand(listener.command)) {
      continue;
    }
    try {
      process.kill(listener.pid, 'SIGTERM');
    } catch (error) {
      if (error?.code !== 'ESRCH') {
        throw error;
      }
    }
    const exited = await waitForProcessExit(listener.pid);
    if (!exited) {
      try {
        process.kill(listener.pid, 'SIGKILL');
      } catch (error) {
        if (error?.code !== 'ESRCH') {
          throw error;
        }
      }
      await waitForProcessExit(listener.pid, 1_000);
    }
    stoppedAny = true;
  }

  return stoppedAny;
}

async function stopLegacyHybrieListeners() {
  const ports = [
    ...HYBRIE_LEGACY_INFERENCE_API_PORTS,
    ...HYBRIE_LEGACY_SERVER_PORTS,
  ].filter((port, index, all) => {
    if (!Number.isFinite(port) || port <= 0) return false;
    if (all.indexOf(port) !== index) return false;
    return port !== getHybrieInferenceApiPort() && port !== HYBRIE_SERVER_PORT;
  });

  for (const port of ports) {
    await stopLikelyHybrieListenersOnPort(port);
  }
}

async function startHybrieServer(options = {}) {
  const forceRestart = Boolean(options.forceRestart);
  await ensureHybrieRuntimeBootstrapReady();

  if (forceRestart) {
    await stopHybrieServer();
  }

  if (hybrieServerProcess && !hybrieServerProcess.killed) {
    const endpointId = await registerHybrieDevice();
    if (endpointId) {
      console.log(`[hybrie] Registered device with endpoint ID: ${endpointId}`);
      return;
    }
    console.warn('[hybrie] Existing sidecar is not returning a node id; restarting it.');
    await stopHybrieServer();
  }

  await stopLegacyHybrieListeners();
  await stopOrphanedHybrieServerProcesses();

  let listeners = await listHybriePortListeners();
  if (listeners.length > 0) {
    await stopHybriePortListeners();
    listeners = await listHybriePortListeners();
    if (listeners.length > 0) {
      const stuckListener = listeners.find((listener) => isLikelyHybrieCommand(listener.command)) || listeners[0];
      throw new Error(
        `HybrIE listener on ${HYBRIE_INFERENCE_API_BIND} could not be cleared (${formatHybrieListenerLabel(stuckListener)}). Fully quit Stimulir or reboot macOS.`,
      );
    }
  }

  const binaryPath = getHybrieBinaryPath();
  const configPath = getHybrieConfigPath();
  if (!fs.existsSync(binaryPath)) {
    throw new Error('HybrIE server binary is not installed yet.');
  }
  if (!fs.existsSync(configPath)) {
    throw new Error('HybrIE server config is not installed yet.');
  }

  const logsDir = getHybrieLogsDir();
  await fs.promises.mkdir(logsDir, { recursive: true });
  const logStream = fs.createWriteStream(getHybrieLogPath(), { flags: 'a' });

  const child = spawn(binaryPath, [
    '--config',
    configPath,
    '--inference-api-bind',
    HYBRIE_INFERENCE_API_BIND,
    '--inference-api-enabled',
    '--grpc-enabled',
  ], {
    cwd: getHybrieRuntimeRoot(),
    env: buildHybrieProcessEnv({
      HYBRIE_LOG: process.env.HYBRIE_LOG || 'info',
      HYBRIE_REQUIRE_BUCKET_MOUNT: '1',
      HYBRIE_MOUNT_ROOT: getHybrieMountRoot(),
      HYBRIE_HF_BUCKET: getHybrieHfBucket(),
      HYBRIE_D2L_MODEL_CACHE: getHybrieD2LModelCacheDir(),
      HYBRIE_D2L_NATIVE_CHECKPOINT_DIR: getHybrieD2LNativeCheckpointDir(),
      HYBRIE_D2L_ARTIFACT_ROOT: getHybrieD2LArtifactRoot(),
      HYBRIE_D2L_BASE_MODEL_DIR: getHybrieD2LBaseModelDir(),
    }),
    stdio: ['ignore', 'pipe', 'pipe'],
  });

  child.stdout.on('data', (chunk) => {
    logStream.write(chunk);
  });
  child.stderr.on('data', (chunk) => {
    logStream.write(chunk);
  });
  child.on('exit', () => {
    hybrieServerProcess = null;
    hybrieServerStartedAt = 0;
    logStream.end();
  });

  hybrieServerProcess = child;
  hybrieServerStartedAt = Date.now();
  const endpointId = await registerHybrieDevice();
  if (endpointId) {
    console.log(`[hybrie] Registered device with endpoint ID: ${endpointId}`);
  } else {
    console.warn('[hybrie] Started sidecar before endpoint ID became available; status polling will retry peering.');
  }
}

async function stopHybrieServer(options = {}) {
  const ignoreForeignListeners = Boolean(options.ignoreForeignListeners);
  let stopped = false;
  if (!hybrieServerProcess || hybrieServerProcess.killed) {
    hybrieServerProcess = null;
    hybrieServerStartedAt = 0;
  } else {
    try {
      hybrieServerProcess.kill('SIGTERM');
      stopped = true;
    } catch (_error) {
      // Best-effort cleanup.
    } finally {
      hybrieServerProcess = null;
      hybrieServerStartedAt = 0;
    }
  }
  const stoppedListeners = await stopHybriePortListeners({ ignoreForeignListeners });
  const stoppedOrphans = await stopOrphanedHybrieServerProcesses();
  return stopped || stoppedListeners || stoppedOrphans;
}

async function registerHybrieDevice() {
  try {
    const { endpointId, payload } = await waitForHybrieEndpointId();

    if (!endpointId) {
      const state = await readHybrieRuntimeState();
      state.endpointId = null;
      await writeHybrieRuntimeState(state);
      console.log('[hybrie] No endpoint ID available, skipping registration', payload || null);
      return null;
    }

    const os = require('os');

    console.log(`[hybrie] Got endpoint ID: ${endpointId}`);

    // Register with backend
    // Note: the backend URL and auth token need to come from the app's stored config
    // For now, store the endpoint ID in state so the renderer can do the registration
    const state = await readHybrieRuntimeState();
    state.endpointId = endpointId;
    state.hostname = os.hostname();
    await writeHybrieRuntimeState(state);

    return endpointId;
  } catch (err) {
    console.error('[hybrie] Device registration failed:', err.message);
    return null;
  }
}

async function ensureHybrieRuntimeDependenciesReady() {
  let state = await readHybrieRuntimeState();
  let status = buildHybrieRuntimeStatus(state);
  if (!status.supported) {
    return status;
  }
  try {
    if (status.installed) {
      if (state.desiredEnabled === false) {
        return await getHybrieRuntimeStatus();
      }
      await startHybrieServer();
      state = await readHybrieRuntimeState();
      return buildHybrieRuntimeStatus(state);
    }

    if (!status.approved) {
      return status;
    }

    if (!status.installerAvailable || !status.installPath) {
      return status;
    }

    await stopHybrieServer();
    await runHybrieInstaller(status.installPath);
    state = await writeHybrieRuntimeState({
      ...state,
      installedAt: new Date().toISOString(),
      lastError: null,
    });
    await startHybrieServer();
    return await getHybrieRuntimeStatus();
  } catch (error) {
    state = await writeHybrieRuntimeState({
      ...state,
      lastError: error instanceof Error ? error.message : 'Hybrie runtime installation failed',
    });
    return {
      ...buildHybrieRuntimeStatus(state),
      installState: status.installed ? 'ready' : 'install_failed',
    };
  }
}

async function maybeResumeHybrieOnLaunch() {
  try {
    const state = await readHybrieRuntimeState();
    if (state.desiredEnabled !== true) {
      return;
    }
    const status = await ensureHybrieRuntimeDependenciesReady();
    if (status?.error) {
      console.warn('[hybrie] Auto-resume failed:', status.error);
    }
  } catch (error) {
    await writeHybrieRuntimeLastError(error, 'HybrIE auto-resume failed').catch(() => null);
    console.warn('[hybrie] Auto-resume failed:', error instanceof Error ? error.message : error);
  }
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

async function promptForMicrophoneSettings(status = 'denied') {
  const windowRef = mainWindow || BrowserWindow.getFocusedWindow() || undefined;
  const result = await dialog.showMessageBox(windowRef, {
    type: 'warning',
    buttons: status === 'denied' ? ['Try Again', 'Open Settings', 'Cancel'] : ['Open Settings', 'Cancel'],
    defaultId: 0,
    cancelId: status === 'denied' ? 2 : 1,
    noLink: true,
    title: 'Microphone Access Needed',
    message: 'Microphone access is not available for Stimulir.',
    detail:
      status === 'denied'
        ? 'Stimulir can try to reset microphone permission and request it again, or you can enable microphone access in macOS System Settings.'
        : 'Open macOS System Settings and enable microphone access for Stimulir to use Voice Mode.',
  });

  if (status === 'denied' && result.response === 0) {
    return 'retry';
  }
  const shouldOpenSettings = status === 'denied' ? result.response === 1 : result.response === 0;
  if (!shouldOpenSettings) {
    return 'cancel';
  }
  const opened = await openMicrophoneSettings();
  return opened ? 'settings' : 'cancel';
}

async function requestNativeMicrophoneAccess() {
  const granted = await systemPreferences.askForMediaAccess('microphone');
  const status = getMicrophoneAccessStatus();
  return {
    granted: Boolean(granted) && status === 'granted',
    status,
  };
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

function resolveVoiceRuntimePythonPath() {
  const runtimeRoot = getVoiceRuntimeRoot();
  const candidates = [
    path.join(runtimeRoot, '.venv', 'bin', 'python3'),
    path.join(runtimeRoot, '.venv', 'bin', 'python'),
  ];
  return candidates.find((candidate) => fs.existsSync(candidate)) || null;
}

function resolveVoiceRuntimeTranscriberPath() {
  const runtimeRoot = getVoiceRuntimeRoot();
  const candidates = [
    path.join(runtimeRoot, 'bin', 'transcribe.py'),
  ];
  return candidates.find((candidate) => fs.existsSync(candidate)) || null;
}

function resolveVoiceAgentMainPath() {
  const runtimeRoot = getVoiceRuntimeRoot();
  const candidates = [
    path.join(runtimeRoot, 'service', 'stimulir_voice_agent', 'main.py'),
  ];
  return candidates.find((candidate) => fs.existsSync(candidate)) || null;
}

function resolveVoiceAgentLlmClientPath() {
  const runtimeRoot = getVoiceRuntimeRoot();
  const candidates = [
    path.join(runtimeRoot, 'service', 'stimulir_voice_agent', 'llm_client.py'),
  ];
  return candidates.find((candidate) => fs.existsSync(candidate)) || null;
}

function getVoiceAgentPort() {
  return Number(process.env.STIMULIR_VOICE_AGENT_PORT || 4040);
}

function getVoiceAgentHealthUrl() {
  return `http://127.0.0.1:${getVoiceAgentPort()}/healthz`;
}

function getVoiceAgentLogPath() {
  return path.join(getVoiceRuntimeLogsDir(), 'agent.log');
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function waitForVoiceAgentHealthy(timeoutMs = 10000) {
  const start = Date.now();
  let lastError = null;
  while (Date.now() - start < timeoutMs) {
    try {
      const response = await fetch(getVoiceAgentHealthUrl(), {
        method: 'GET',
        headers: { accept: 'application/json' },
      });
      if (response.ok) {
        const payload = await response.json().catch(() => ({}));
        if (payload?.status === 'ok') {
          return true;
        }
      }
    } catch (error) {
      lastError = error;
    }
    await sleep(250);
  }
  throw new Error(
    lastError instanceof Error
      ? `Voice agent failed health check: ${lastError.message}`
      : 'Voice agent failed health check'
  );
}

async function ensureVoiceAgentRunning() {
  if (voiceAgentProcess && !voiceAgentProcess.killed) {
    await waitForVoiceAgentHealthy();
    return;
  }

  const pythonPath = resolveVoiceRuntimePythonPath();
  const agentMainPath = resolveVoiceAgentMainPath();
  if (!pythonPath || !agentMainPath) {
    throw new Error('Local voice agent runtime is not installed yet.');
  }

  const runtimeRoot = getVoiceRuntimeRoot();
  const serviceRoot = path.join(runtimeRoot, 'service');
  const logsDir = getVoiceRuntimeLogsDir();
  await fs.promises.mkdir(logsDir, { recursive: true });
  const logStream = fs.createWriteStream(getVoiceAgentLogPath(), { flags: 'a' });
  const child = spawn(pythonPath, ['-m', 'stimulir_voice_agent.main'], {
    cwd: serviceRoot,
    env: {
      ...process.env,
      PYTHONPATH: [serviceRoot, process.env.PYTHONPATH].filter(Boolean).join(path.delimiter),
      PORT: String(getVoiceAgentPort()),
      LIVEKIT_URL: process.env.STIMULIR_LOCAL_LIVEKIT_URL || 'ws://127.0.0.1:7880',
      LIVEKIT_API_KEY: process.env.LIVEKIT_API_KEY || 'devkey',
      LIVEKIT_API_SECRET: process.env.LIVEKIT_API_SECRET || 'secret',
      STIMULIR_VOICE_RUNTIME_ROOT: runtimeRoot,
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  });

  child.stdout.on('data', (chunk) => {
    logStream.write(chunk);
  });
  child.stderr.on('data', (chunk) => {
    logStream.write(chunk);
  });
  child.on('exit', () => {
    voiceAgentProcess = null;
    logStream.end();
  });

  voiceAgentProcess = child;
  try {
    await waitForVoiceAgentHealthy();
  } catch (error) {
    try {
      child.kill('SIGTERM');
    } catch (_killError) {
      // Ignore best-effort cleanup.
    }
    throw error;
  }
}

function normalizeVoiceAudioBuffer(payload) {
  const candidate = payload?.audioBytes ?? payload?.bytes ?? payload?.audio ?? null;
  if (!candidate) return null;
  if (Buffer.isBuffer(candidate)) return candidate;
  if (candidate instanceof Uint8Array) return Buffer.from(candidate);
  if (Array.isArray(candidate)) return Buffer.from(candidate);
  if (typeof candidate === 'string') {
    const trimmed = candidate.trim();
    if (!trimmed) return null;
    try {
      return Buffer.from(trimmed, 'base64');
    } catch (_error) {
      return null;
    }
  }
  if (candidate?.type === 'Buffer' && Array.isArray(candidate.data)) {
    return Buffer.from(candidate.data);
  }
  return null;
}

function inferVoiceAudioExtension(mimeType) {
  const normalized = String(mimeType || '').toLowerCase();
  if (normalized.includes('webm')) return 'webm';
  if (normalized.includes('ogg')) return 'ogg';
  if (normalized.includes('wav')) return 'wav';
  if (normalized.includes('mpeg') || normalized.includes('mp3')) return 'mp3';
  if (normalized.includes('m4a') || normalized.includes('mp4')) return 'm4a';
  return 'webm';
}

async function runVoiceRuntimeTranscription({ audioPath, language = 'en' }) {
  const pythonPath = resolveVoiceRuntimePythonPath();
  const transcriberPath = resolveVoiceRuntimeTranscriberPath();
  if (!pythonPath || !transcriberPath) {
    throw new Error('Local voice runtime is not installed yet.');
  }

  const cacheRoot = path.join(getVoiceRuntimeRoot(), 'cache');
  await fs.promises.mkdir(cacheRoot, { recursive: true });

  return await new Promise((resolve, reject) => {
    const args = [
      transcriberPath,
      '--audio-path',
      audioPath,
      '--cache-root',
      cacheRoot,
      '--model',
      VOICE_TRANSCRIBE_MODEL,
      '--language',
      String(language || 'en'),
    ];
    const child = spawn(pythonPath, args, {
      stdio: ['ignore', 'pipe', 'pipe'],
      env: {
        ...process.env,
        STIMULIR_VOICE_RUNTIME_ROOT: getVoiceRuntimeRoot(),
      },
    });

    let stdout = '';
    let stderr = '';
    const timeout = setTimeout(() => {
      try {
        child.kill('SIGTERM');
      } catch (_error) {
        // noop
      }
    }, VOICE_TRANSCRIBE_TIMEOUT_MS);

    child.stdout.on('data', (chunk) => {
      stdout += String(chunk || '');
    });

    child.stderr.on('data', (chunk) => {
      stderr += String(chunk || '');
    });

    child.on('error', (error) => {
      clearTimeout(timeout);
      reject(error);
    });

    child.on('close', (code) => {
      clearTimeout(timeout);
      const trimmedOut = stdout.trim();
      if (!trimmedOut) {
        reject(new Error((stderr || `Voice transcription exited with code ${code}`).trim()));
        return;
      }

      try {
        const parsed = JSON.parse(trimmedOut);
        if (!parsed || parsed.success === false) {
          reject(new Error(parsed?.error || stderr || 'Local voice transcription failed.'));
          return;
        }
        resolve({
          success: true,
          text: String(parsed.text || '').trim(),
          language: parsed.language || null,
          elapsedSeconds:
            Number.isFinite(Number(parsed.elapsedSeconds)) ? Number(parsed.elapsedSeconds) : null,
        });
      } catch (_error) {
        reject(new Error((stderr || 'Local voice runtime returned invalid JSON output.').trim()));
      }
    });
  });
}

function normalizeManagedAuthProvider(value) {
  const provider = String(value || '').trim().toLowerCase();
  if (provider in MANAGED_AUTH_PROVIDER_CONFIG) {
    return provider;
  }
  return null;
}

function resolveManagedAuthTargetUrl(provider, maybeUrl) {
  const providerConfig = MANAGED_AUTH_PROVIDER_CONFIG[provider];
  if (!providerConfig) {
    return null;
  }
  const raw = String(maybeUrl || '').trim();
  if (raw && /^https?:\/\//i.test(raw)) {
    return raw;
  }
  return providerConfig.loginUrl;
}

function getManagedAuthPartition(provider) {
  return `persist:stimulir-managed-auth-${provider}`;
}

function mapElectronSameSite(sameSite) {
  const normalized = String(sameSite || '').trim().toLowerCase();
  if (normalized === 'strict') return 'strict';
  if (normalized === 'lax') return 'lax';
  if (normalized === 'none' || normalized === 'no_restriction') return 'no_restriction';
  return 'unspecified';
}

function mapElectronCookieToBrowserCookie(cookie) {
  if (!cookie || typeof cookie !== 'object') return null;
  const name = String(cookie.name || '').trim();
  const value = String(cookie.value || '');
  const domain = String(cookie.domain || '').trim();
  if (!name || !domain) return null;
  const host = domain.replace(/^\./, '');
  return {
    name,
    value,
    domain,
    path: String(cookie.path || '/'),
    secure: Boolean(cookie.secure),
    httpOnly: Boolean(cookie.httpOnly),
    expires:
      Number.isFinite(Number(cookie.expirationDate)) && Number(cookie.expirationDate) > 0
        ? Math.floor(Number(cookie.expirationDate))
        : -1,
    sameSite: mapElectronSameSite(cookie.sameSite),
    url: host ? `https://${host}/` : undefined,
  };
}

function emitManagedAuthEvent(payload) {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  try {
    mainWindow.webContents.send('desktop:managed-auth-event', payload);
  } catch (_error) {
    // Best effort only.
  }
}

function isManagedAuthAuthenticatedUrl(provider, maybeUrl) {
  const url = String(maybeUrl || '').trim();
  if (!url) return false;
  try {
    const parsed = new URL(url);
    const host = String(parsed.hostname || '').toLowerCase();
    const pathname = String(parsed.pathname || '').toLowerCase();
    if (provider === 'xero') {
      const isXeroHost = host === 'xero.com' || host.endsWith('.xero.com');
      if (!isXeroHost) return false;
      // Keep login wall and identity pages as unauthenticated.
      if (host === 'login.xero.com' || pathname.includes('/identity/user/login') || pathname.includes('/identity/')) {
        return false;
      }
      return true;
    }
    if (provider === 'google') {
      const isGoogleHost =
        host === 'google.com' ||
        host.endsWith('.google.com') ||
        host === 'gmail.com' ||
        host.endsWith('.gmail.com');
      const isYoutubeGoogleBridge = host.endsWith('.youtube.com');
      const isGoogleLoginWall =
        (host === 'accounts.google.com' || host.endsWith('.accounts.google.com')) &&
        (
          pathname.includes('/servicelogin') ||
          pathname.includes('/signin') ||
          pathname.includes('/identifier') ||
          pathname.includes('/challenge') ||
          pathname.includes('/logout')
        );
      if (isGoogleLoginWall) return false;
      if (isYoutubeGoogleBridge) {
        return (
          pathname.includes('/accounts/setsid') ||
          pathname.includes('/accounts/setosid') ||
          pathname.includes('/accounts/checkcookie')
        );
      }
      if (!isGoogleHost) return false;
      if (host.includes('mail.google.com') || host.includes('calendar.google.com')) return true;
      if (host === 'accounts.google.com') {
        return !isGoogleLoginWall;
      }
      return true;
    }
    return false;
  } catch (_error) {
    return false;
  }
}

function emitManagedAuthNavigationEvent(provider, maybeUrl) {
  const currentUrl = String(maybeUrl || '').trim();
  if (!currentUrl) return;
  const status = isManagedAuthAuthenticatedUrl(provider, currentUrl) ? 'authenticated' : 'navigated';
  const dedupeKey = `${status}|${currentUrl}`;
  if (managedAuthLastEventByProvider.get(provider) === dedupeKey) return;
  managedAuthLastEventByProvider.set(provider, dedupeKey);
  emitManagedAuthEvent({
    type: 'navigation',
    provider,
    status,
    currentUrl,
    at: new Date().toISOString(),
  });
}

async function resetManagedAuthLocalSession(provider) {
  const authWindow = managedAuthWindows.get(provider);
  if (authWindow && !authWindow.isDestroyed()) {
    authWindow.destroy();
  }
  managedAuthWindows.delete(provider);
  managedAuthLastEventByProvider.delete(provider);

  const managedSession = electronSession.fromPartition(getManagedAuthPartition(provider));
  try {
    await managedSession.clearStorageData();
  } catch (_error) {
    // Best effort only.
  }
  try {
    await managedSession.clearCache();
  } catch (_error) {
    // Best effort only.
  }
  try {
    await managedSession.flushStorageData();
  } catch (_error) {
    // Best effort only.
  }
}

async function openManagedAuthLocalWindow(payload = {}) {
  const provider = normalizeManagedAuthProvider(payload.provider);
  if (!provider) {
    throw new Error('Managed auth provider is required (xero/google).');
  }
  const providerConfig = MANAGED_AUTH_PROVIDER_CONFIG[provider];
  const targetUrl = resolveManagedAuthTargetUrl(provider, payload.url);
  if (!targetUrl) {
    throw new Error('Unable to resolve managed auth target URL.');
  }
  const shouldResetSession =
    payload.resetSession === true || String(payload.resetSession || '').toLowerCase() === 'true';
  if (shouldResetSession) {
    await resetManagedAuthLocalSession(provider);
  }
  managedAuthLastEventByProvider.delete(provider);

  let authWindow = managedAuthWindows.get(provider);
  if (!authWindow || authWindow.isDestroyed()) {
    const isCompactManagedAuthProvider = provider === 'xero' || provider === 'google';
    authWindow = new BrowserWindow({
      width: isCompactManagedAuthProvider ? 1080 : 1320,
      height: isCompactManagedAuthProvider ? 760 : 920,
      minWidth: isCompactManagedAuthProvider ? 920 : 1080,
      minHeight: isCompactManagedAuthProvider ? 620 : 700,
      show: false,
      title: `Stimulir Managed Auth - ${providerConfig.displayName}`,
      webPreferences: {
        partition: getManagedAuthPartition(provider),
        nodeIntegration: false,
        contextIsolation: true,
        sandbox: true,
      },
    });
    authWindow.setMenuBarVisibility(false);
    authWindow.on('closed', () => {
      if (managedAuthWindows.get(provider) === authWindow) {
        managedAuthWindows.delete(provider);
      }
      managedAuthLastEventByProvider.delete(provider);
      emitManagedAuthEvent({
        type: 'window_closed',
        provider,
        at: new Date().toISOString(),
      });
    });
    authWindow.webContents.setWindowOpenHandler(({ url }) => {
      if (/^https?:\/\//i.test(String(url || ''))) {
        try {
          authWindow.loadURL(url);
        } catch (_error) {
          // Ignore load failures; caller can retry via button.
        }
      } else if (url) {
        void shell.openExternal(url);
      }
      return { action: 'deny' };
    });
    authWindow.webContents.on('did-fail-load', (_event, errorCode, errorDescription, validatedURL) => {
      console.warn('[electron] managed-auth did-fail-load', { provider, errorCode, errorDescription, validatedURL });
    });
    authWindow.webContents.on('did-finish-load', () => {
      emitManagedAuthNavigationEvent(provider, authWindow.webContents.getURL());
    });
    authWindow.webContents.on('did-navigate', (_event, url) => {
      emitManagedAuthNavigationEvent(provider, url);
    });
    authWindow.webContents.on('did-navigate-in-page', (_event, url) => {
      emitManagedAuthNavigationEvent(provider, url);
    });
    authWindow.webContents.on('did-redirect-navigation', (_event, url) => {
      emitManagedAuthNavigationEvent(provider, url);
    });
    authWindow.webContents.on('before-input-event', (event, input) => {
      const key = String(input?.key || '').toLowerCase();
      if (input.type === 'keyDown' && key === 'escape') {
        if (mainWindow && !mainWindow.isDestroyed()) {
          mainWindow.show();
          if (mainWindow.isMinimized()) {
            mainWindow.restore();
          }
          mainWindow.focus();
          event.preventDefault();
        }
      }
    });
    managedAuthWindows.set(provider, authWindow);
  }

  const currentUrl = authWindow.webContents.getURL();
  if (!currentUrl || String(payload.forceReload || '').toLowerCase() === 'true' || payload.forceReload === true) {
    await authWindow.loadURL(targetUrl);
  } else if (targetUrl && currentUrl !== targetUrl && payload.navigate === true) {
    await authWindow.loadURL(targetUrl);
  }
  authWindow.show();
  authWindow.focus();
  const currentUrlAfterOpen = authWindow.webContents.getURL() || targetUrl;
  emitManagedAuthEvent({
    type: 'window_opened',
    provider,
    currentUrl: currentUrlAfterOpen,
    at: new Date().toISOString(),
  });
  emitManagedAuthNavigationEvent(provider, currentUrlAfterOpen);
  return {
    provider,
    providerLabel: providerConfig.displayName,
    targetUrl,
    currentUrl: currentUrlAfterOpen,
  };
}

async function snapshotManagedAuthLocalSession(payload = {}) {
  const provider = normalizeManagedAuthProvider(payload.provider);
  if (!provider) {
    throw new Error('Managed auth provider is required (xero/google).');
  }
  const providerConfig = MANAGED_AUTH_PROVIDER_CONFIG[provider];
  const authWindow = managedAuthWindows.get(provider);
  const managedSession = electronSession.fromPartition(getManagedAuthPartition(provider));
  const allCookies = await managedSession.cookies.get({});
  const filteredCookies = allCookies.filter((cookie) => {
    const domain = String(cookie?.domain || '').toLowerCase();
    return providerConfig.cookieDomainTokens.some((token) => domain.includes(token));
  });
  const sourceCookies = filteredCookies.length > 0 ? filteredCookies : allCookies;
  const cookies = sourceCookies
    .map(mapElectronCookieToBrowserCookie)
    .filter((cookie) => cookie && cookie.name && cookie.domain);

  const domains = new Set(providerConfig.seedDomains || []);
  for (const cookie of cookies) {
    const domain = String(cookie.domain || '').trim();
    if (domain) domains.add(domain);
  }

  if (payload.closeWindow) {
    if (authWindow && !authWindow.isDestroyed()) {
      authWindow.close();
    }
  } else if (authWindow && !authWindow.isDestroyed()) {
    authWindow.focus();
  }

  return {
    provider,
    providerLabel: providerConfig.displayName,
    cookies,
    domains: [...domains],
    cookieCount: cookies.length,
    userAgent:
      authWindow && !authWindow.isDestroyed() ? authWindow.webContents.getUserAgent() : undefined,
    currentUrl: authWindow && !authWindow.isDestroyed() ? authWindow.webContents.getURL() : undefined,
  };
}

async function closeManagedAuthLocalWindow(payload = {}) {
  const provider = normalizeManagedAuthProvider(payload.provider);
  if (!provider) {
    return { closed: false };
  }
  const authWindow = managedAuthWindows.get(provider);
  if (!authWindow || authWindow.isDestroyed()) {
    managedAuthWindows.delete(provider);
    return { closed: false };
  }
  authWindow.close();
  managedAuthWindows.delete(provider);
  return { closed: true };
}

async function getManagedAuthLocalSessionStatus(payload = {}) {
  const provider = normalizeManagedAuthProvider(payload.provider);
  if (!provider) {
    throw new Error('Managed auth provider is required (xero/google).');
  }
  const providerConfig = MANAGED_AUTH_PROVIDER_CONFIG[provider];
  const authWindow = managedAuthWindows.get(provider);
  const windowOpen = Boolean(authWindow && !authWindow.isDestroyed());
  const currentUrl = windowOpen ? String(authWindow.webContents.getURL() || '') : '';
  const status = currentUrl
    ? (isManagedAuthAuthenticatedUrl(provider, currentUrl) ? 'authenticated' : 'navigated')
    : 'unknown';
  return {
    provider,
    providerLabel: providerConfig.displayName,
    windowOpen,
    currentUrl: currentUrl || null,
    status,
  };
}

async function focusManagedAuthLocalWindow(payload = {}) {
  const provider = normalizeManagedAuthProvider(payload.provider);
  if (!provider) {
    throw new Error('Managed auth provider is required (xero/google).');
  }
  const authWindow = managedAuthWindows.get(provider);
  if (!authWindow || authWindow.isDestroyed()) {
    managedAuthWindows.delete(provider);
    return { focused: false, windowOpen: false };
  }
  if (authWindow.isMinimized()) {
    authWindow.restore();
  }
  authWindow.show();
  authWindow.focus();
  return { focused: true, windowOpen: true };
}

async function focusMainConsoleWindow() {
  if (!mainWindow || mainWindow.isDestroyed()) {
    return { focused: false };
  }
  if (mainWindow.isMinimized()) {
    mainWindow.restore();
  }
  mainWindow.show();
  mainWindow.focus();
  return { focused: true };
}

app.on('ready', () => {
  void ensureStimulirHomeLayout();
  void migrateLegacyVoiceRuntimeIfNeeded();
  configureDesktopMediaPermissions();
  createWindow();
  void maybeResumeHybrieOnLaunch();
  if (app.isPackaged) {
    setupAutoUpdate();
  }
});

app.on('window-all-closed', () => {
  stopActiveVoiceSpeech();
  if (voiceAgentProcess && !voiceAgentProcess.killed) {
    try {
      voiceAgentProcess.kill('SIGTERM');
    } catch (_error) {
      // Ignore best-effort cleanup.
    }
  }
  if (hybrieServerProcess && !hybrieServerProcess.killed) {
    try {
      hybrieServerProcess.kill('SIGTERM');
    } catch (_error) {
      // Ignore best-effort cleanup.
    }
  }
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
  if (voiceAgentProcess && !voiceAgentProcess.killed) {
    try {
      voiceAgentProcess.kill('SIGTERM');
    } catch (_error) {
      // Ignore best-effort cleanup.
    }
  }
  if (hybrieServerProcess && !hybrieServerProcess.killed) {
    try {
      hybrieServerProcess.kill('SIGTERM');
    } catch (_error) {
      // Ignore best-effort cleanup.
    }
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

ipcMain.handle('desktop:get-local-runtime-prefs', async () => {
  return readLocalRuntimePrefs();
});

ipcMain.handle('desktop:set-local-runtime-prefs', async (_event, nextPrefs) => {
  return writeLocalRuntimePrefs(nextPrefs || {});
});

ipcMain.handle('desktop:get-stimulir-home-paths', async () => {
  await ensureStimulirHomeLayout();
  return getStimulirDesktopPaths();
});

ipcMain.handle('desktop:open-full-disk-access-settings', async () => {
  return openFullDiskAccessSettings();
});

ipcMain.handle('desktop:request-local-system-access', async (_event, payload) => {
  return requestLocalSystemAccessApproval(payload?.workspacePath);
});

ipcMain.handle('desktop:local-dev-worker-capabilities', async () => {
  return createLocalDevCapabilities();
});

ipcMain.handle('desktop:local-dev-worker-list-sessions', async (_event, params) => {
  const chatSessionId = typeof params?.chatSessionId === 'string' ? params.chatSessionId.trim() : '';
  const statusFilter = typeof params?.status === 'string' ? params.status.trim() : '';
  const limit = Number.isFinite(Number(params?.limit)) ? Number(params.limit) : 20;
  return [...localDevSessions.values()]
    .filter((session) => {
      if (chatSessionId && session.chatSessionId !== chatSessionId) return false;
      if (statusFilter && session.status !== statusFilter) return false;
      return true;
    })
    .sort((a, b) => new Date(b.lastActivityAt).getTime() - new Date(a.lastActivityAt).getTime())
    .slice(0, Math.max(1, Math.min(limit, 100)))
    .map(toLocalDevSessionSummary);
});

ipcMain.handle('desktop:local-dev-worker-get-session', async (_event, sessionId) => {
  return getPublicLocalDevSession(requireLocalDevSession(sessionId));
});

ipcMain.handle('desktop:local-dev-worker-create-session', async (_event, request) => {
  const payload = request && typeof request === 'object' ? request : {};
  return createLocalDevSession({
    chatSessionId: String(payload.chatSessionId || '').trim(),
    workingDirectory: payload.workingDirectory,
    workspacePath: payload.workspacePath,
    permissionProfile: payload.permissionProfile === 'full' ? 'full' : 'default',
  });
});

ipcMain.handle('desktop:local-dev-worker-terminate-session', async (_event, sessionId) => {
  const session = requireLocalDevSession(sessionId);
  if (session.currentAction?.id) {
    const record = localDevActions.get(session.currentAction.id);
    if (record?.child) {
      record.cancelled = true;
      try {
        record.child.kill('SIGTERM');
      } catch (_error) {
        // Ignore child termination failures.
      }
    }
  }
  session.status = 'terminated';
  session.currentAction = undefined;
  touchLocalDevSession(session);
  emitLocalDevEvent({
    type: 'session_terminated',
    sessionId: session.id,
    data: {},
    timestamp: nowIso(),
  });
  localDevSessions.delete(session.id);
  return { success: true };
});

ipcMain.handle('desktop:local-dev-worker-keepalive', async (_event, sessionId) => {
  const session = requireLocalDevSession(sessionId);
  touchLocalDevSession(session);
  return { expiresAt: session.expiresAt };
});

ipcMain.handle('desktop:local-dev-worker-get-environment', async (_event, sessionId) => {
  return cloneJson(requireLocalDevSession(sessionId).environment);
});

ipcMain.handle('desktop:local-dev-worker-execute-action', async (_event, request) => {
  const payload = request && typeof request === 'object' ? request : {};
  return executeLocalDevAction(String(payload.sessionId || '').trim(), payload.action || {});
});

ipcMain.handle('desktop:local-dev-worker-get-action', async (_event, actionId) => {
  return cloneJson(getLocalDevActionRecord(actionId).action);
});

ipcMain.handle('desktop:local-dev-worker-cancel-action', async (_event, actionId) => {
  const record = getLocalDevActionRecord(actionId);
  if (record.child) {
    record.cancelled = true;
    try {
      record.child.kill('SIGTERM');
    } catch (_error) {
      // Ignore kill failures.
    }
  } else {
    const session = requireLocalDevSession(record.sessionId);
    await finalizeLocalAction(session, record.action.id, {
      status: 'cancelled',
      exitCode: 130,
      error: 'Action cancelled',
    });
  }
  return { success: true };
});

ipcMain.handle('desktop:local-dev-worker-get-action-output', async (_event, actionId, offset = 0) => {
  const record = getLocalDevActionRecord(actionId);
  const combined = `${record.output || ''}${record.errorOutput || ''}`;
  const safeOffset = Math.max(0, Number(offset) || 0);
  const actionStatus = record.action?.status;
  return {
    output: combined.slice(safeOffset),
    isComplete: ['completed', 'failed', 'cancelled'].includes(actionStatus),
  };
});

ipcMain.handle('desktop:local-dev-worker-list-files', async (_event, sessionId, requestedPath, options) => {
  return listLocalFiles(sessionId, requestedPath, options || {});
});

ipcMain.handle('desktop:local-dev-worker-read-file', async (_event, sessionId, requestedPath) => {
  return readLocalFile(sessionId, requestedPath);
});

ipcMain.handle('desktop:local-dev-worker-search-files', async (_event, sessionId, pattern, options) => {
  return searchLocalFiles(sessionId, pattern, options || {});
});

ipcMain.handle('desktop:clipboard-write', async (_event, text) => {
  clipboard.writeText(typeof text === 'string' ? text : String(text ?? ''));
  return { success: true };
});

ipcMain.handle('desktop:voice-dependencies-status', async () => {
  const state = await readVoiceRuntimeState();
  return buildVoiceRuntimeStatus(state);
});

ipcMain.handle('desktop:prepare-voice-dependencies', async () => {
  return await ensureVoiceRuntimeDependenciesReady();
});

// ---------------------------------------------------------------------------
// HybrIE Runtime IPC Handlers
// ---------------------------------------------------------------------------

ipcMain.handle('desktop:hybrie-status', async () => {
  try {
    return await getHybrieRuntimeStatus();
  } catch (error) {
    return {
      supported: false,
      approved: false,
      installed: false,
      running: false,
      installerAvailable: false,
      installState: 'unsupported',
      installPath: null,
      runtimePath: '',
      desiredEnabled: false,
      irohConnected: false,
      endpointId: null,
      hostname: null,
      version: null,
      requiredVersion: readDesiredHybrieVersion(),
      needsUpdate: false,
      readiness: defaultHybrieRuntimeReadiness(),
      approvedAt: null,
      installedAt: null,
      lastError: null,
      error: error instanceof Error ? error.message : 'Failed to read hybrie status.',
      capacityProfile: null,
    };
  }
});

ipcMain.handle('desktop:hybrie-approve-install', async () => {
  try {
    let state = await readHybrieRuntimeState();
    state = await writeHybrieRuntimeState({
      ...state,
      approvedAt: new Date().toISOString(),
      approvedByAppVersion: app.getVersion(),
      lastError: null,
    });
    return buildHybrieRuntimeStatus(state);
  } catch (error) {
    return {
      supported: true,
      approved: false,
      installed: false,
      running: false,
      installerAvailable: false,
      installState: 'approval_required',
      installPath: null,
      runtimePath: '',
      desiredEnabled: false,
      irohConnected: false,
      endpointId: null,
      hostname: null,
      version: null,
      requiredVersion: readDesiredHybrieVersion(),
      needsUpdate: false,
      readiness: defaultHybrieRuntimeReadiness(),
      approvedAt: null,
      installedAt: null,
      lastError: null,
      error: error instanceof Error ? error.message : 'Failed to approve hybrie install.',
      capacityProfile: null,
    };
  }
});

ipcMain.handle('desktop:hybrie-prepare', async () => {
  try {
    return await ensureHybrieRuntimeDependenciesReady();
  } catch (error) {
    return {
      supported: true,
      approved: false,
      installed: false,
      running: false,
      installerAvailable: false,
      installState: 'install_failed',
      installPath: null,
      runtimePath: '',
      desiredEnabled: false,
      irohConnected: false,
      endpointId: null,
      hostname: null,
      version: null,
      requiredVersion: readDesiredHybrieVersion(),
      needsUpdate: false,
      readiness: defaultHybrieRuntimeReadiness(),
      approvedAt: null,
      installedAt: null,
      lastError: null,
      error: error instanceof Error ? error.message : 'Failed to prepare hybrie runtime.',
      capacityProfile: null,
    };
  }
});

ipcMain.handle('desktop:hybrie-start', async (_event, payload) => {
  try {
    let state = await readHybrieRuntimeState();
    const requestedBusinessProfileId = normalizeHybrieBusinessProfileId(payload?.businessProfileId);
    const nextBusinessProfileId = requestedBusinessProfileId || state.businessProfileId || null;
    const shouldRebindArtifactScope = nextBusinessProfileId !== (state.businessProfileId || null);
    state = await writeHybrieRuntimeState({
      ...state,
      desiredEnabled: true,
      lastError: null,
      businessProfileId: nextBusinessProfileId,
    });
    let status = await getHybrieRuntimeStatus();
    if (!status.installed && status.approved) {
      status = await ensureHybrieRuntimeDependenciesReady();
    }
    if (!status.installed) {
      return { ...status, error: 'HybrIE runtime is not installed yet.' };
    }
    const shouldReconcileRuntime =
      !status.running ||
      !status.desiredEnabled ||
      !status.readiness?.mountReady ||
      !status.readiness?.d2lReady ||
      shouldRebindArtifactScope ||
      (!status.endpointId && !isHybrieServerInStartupGrace());
    await startHybrieServer({ forceRestart: shouldReconcileRuntime });
    return await getHybrieRuntimeStatus();
  } catch (error) {
    const state = await writeHybrieRuntimeLastError(error, 'Failed to start hybrie server.').catch(() => ({}));
    return {
      ...buildHybrieRuntimeStatus(state),
      error: error instanceof Error ? error.message : 'Failed to start hybrie server.',
    };
  }
});

ipcMain.handle('desktop:hybrie-stop', async () => {
  let state = await readHybrieRuntimeState().catch(() => ({}));
  try {
    await writeHybrieRuntimeState({
      ...state,
      desiredEnabled: false,
      endpointId: null,
      lastError: null,
    });
    await stopHybrieServer({ ignoreForeignListeners: true });
    await unmountHybrieMount();
    return await getHybrieRuntimeStatus();
  } catch (error) {
    state = await writeHybrieRuntimeState({
      ...state,
      desiredEnabled: false,
      endpointId: null,
      lastError: null,
    }).catch(() => state);
    return {
      ...buildHybrieRuntimeStatus(state, {
        desiredEnabled: false,
      }),
      desiredEnabled: false,
      error: error instanceof Error ? error.message : 'Failed to stop hybrie server.',
    };
  }
});

ipcMain.handle('desktop:hybrie-health', async () => {
  try {
    const response = await fetch(getHybrieHealthUrl(), {
      method: 'GET',
      headers: { accept: 'application/json' },
    });
    if (response.ok) {
      const payload = await response.json().catch(() => ({}));
      return {
        status: payload?.status === 'ok' ? 'ok' : 'degraded',
        backends: payload?.backends || {},
      };
    }
    return { status: 'degraded', backends: {} };
  } catch (_error) {
    return { status: 'unavailable', backends: {} };
  }
});

ipcMain.handle('desktop:hybrie-peers', async () => {
  try {
    const response = await fetch(`http://${HYBRIE_INFERENCE_API_BIND}/v1/peers`, {
      method: 'GET',
      headers: { accept: 'application/json' },
    });
    if (response.ok) {
      const payload = await response.json().catch(() => []);
      return Array.isArray(payload) ? payload : payload?.peers || [];
    }
    return [];
  } catch (_error) {
    return [];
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
  const dependencyStatus = await ensureVoiceRuntimeDependenciesReady();
  if (!dependencyStatus.supported) {
    return {
      status: getMicrophoneAccessStatus(),
      granted: false,
      error: 'Voice Mode currently supports the macOS desktop app only.',
      settingsOpened: false,
      promptDeclined: false,
      dependencyStatus,
    };
  }
  if (dependencyStatus.installState === 'approval_declined') {
    return {
      status: getMicrophoneAccessStatus(),
      granted: false,
      error: 'Voice Mode installation was cancelled.',
      settingsOpened: false,
      promptDeclined: true,
      dependencyStatus,
    };
  }
  if (dependencyStatus.installState === 'installer_unavailable') {
    return {
      status: getMicrophoneAccessStatus(),
      granted: false,
      error: 'This desktop build is missing the local voice runtime bundle.',
      settingsOpened: false,
      promptDeclined: false,
      dependencyStatus,
    };
  }
  if (dependencyStatus.installState === 'install_failed') {
    return {
      status: getMicrophoneAccessStatus(),
      granted: false,
      error: dependencyStatus.lastError || 'Voice runtime installation failed.',
      settingsOpened: false,
      promptDeclined: false,
      dependencyStatus,
    };
  }
  if (dependencyStatus.installState !== 'ready') {
    return {
      status: getMicrophoneAccessStatus(),
      granted: false,
      error: 'Voice runtime is not ready yet.',
      settingsOpened: false,
      promptDeclined: false,
      dependencyStatus,
    };
  }

  const initialStatus = getMicrophoneAccessStatus();
  if (initialStatus === 'granted') {
    return {
      status: initialStatus,
      granted: true,
      error: null,
      settingsOpened: false,
      promptDeclined: false,
      dependencyStatus,
    };
  }
  if (process.platform !== 'darwin' || typeof systemPreferences.askForMediaAccess !== 'function') {
    return {
      status: initialStatus,
      granted: false,
      error: initialStatus === 'unsupported' ? 'Microphone access is unsupported on this platform.' : null,
      settingsOpened: false,
      promptDeclined: false,
      dependencyStatus,
    };
  }

  try {
    if (initialStatus === 'denied' || initialStatus === 'restricted') {
      const action = await promptForMicrophoneSettings(initialStatus);
      if (initialStatus === 'denied' && action === 'retry') {
        const reset = await resetMicrophoneAccessPermission();
        if (reset) {
          const retried = await requestNativeMicrophoneAccess();
          if (retried.granted) {
            return {
              status: retried.status,
              granted: true,
              error: null,
              settingsOpened: false,
              promptDeclined: false,
              dependencyStatus,
            };
          }
          const followupAction =
            retried.status === 'denied' || retried.status === 'restricted'
              ? await promptForMicrophoneSettings(retried.status)
              : 'cancel';
          return {
            status: retried.status,
            granted: false,
            error:
              retried.status === 'denied'
                ? 'Microphone access is denied for Stimulir. Enable it in System Settings to use Voice Mode.'
                : retried.status === 'restricted'
                  ? 'Microphone access is restricted on this Mac.'
                : 'Microphone permission is required to use Voice Mode.',
            settingsOpened: followupAction === 'settings',
            promptDeclined: followupAction === 'cancel',
            dependencyStatus,
          };
        }
      }
      return {
        status: initialStatus,
        granted: false,
        error:
          initialStatus === 'denied'
            ? 'Microphone access is denied for Stimulir. Enable it in System Settings to use Voice Mode.'
            : 'Microphone access is restricted on this Mac.',
        settingsOpened: action === 'settings',
        promptDeclined: action === 'cancel',
        dependencyStatus,
      };
    }

    const prompted = await requestNativeMicrophoneAccess();
    if (!prompted.granted) {
      const action =
        prompted.status === 'denied' || prompted.status === 'restricted'
          ? await promptForMicrophoneSettings(prompted.status)
          : 'cancel';
      return {
        status: prompted.status,
        granted: false,
        error:
          prompted.status === 'denied'
            ? 'Microphone access is denied for Stimulir. Enable it in System Settings to use Voice Mode.'
            : prompted.status === 'restricted'
              ? 'Microphone access is restricted on this Mac.'
            : 'Microphone permission is required to use Voice Mode.',
        settingsOpened: action === 'settings',
        promptDeclined: action === 'cancel',
        dependencyStatus,
      };
    }
    return {
      status: prompted.status,
      granted: true,
      error: null,
      settingsOpened: false,
      promptDeclined: false,
      dependencyStatus,
    };
  } catch (error) {
    return {
      status: getMicrophoneAccessStatus(),
      granted: false,
      error: error instanceof Error ? error.message : 'Unable to request microphone access',
      settingsOpened: false,
      promptDeclined: false,
      dependencyStatus,
    };
  }
});

ipcMain.handle('desktop:voice-transcribe', async (_event, payload) => {
  if (process.platform !== 'darwin') {
    return {
      success: false,
      error: 'Local voice transcription is only supported on macOS desktop builds.',
    };
  }

  const state = await readVoiceRuntimeState();
  const status = buildVoiceRuntimeStatus(state);
  if (!status.supported || !status.installed) {
    return {
      success: false,
      error: 'Local voice runtime is not ready yet. Install it from Voice Mode first.',
    };
  }

  const audioBuffer = normalizeVoiceAudioBuffer(payload);
  if (!audioBuffer || audioBuffer.byteLength === 0) {
    return {
      success: false,
      error: 'No audio payload was provided for transcription.',
    };
  }

  const mimeType = String(payload?.mimeType || '').trim();
  const extension = inferVoiceAudioExtension(mimeType);
  const tempDir = path.join(getVoiceRuntimeRoot(), 'tmp');
  const tempName = `${Date.now()}-${Math.random().toString(36).slice(2)}.${extension}`;
  const tempPath = path.join(tempDir, tempName);

  try {
    await fs.promises.mkdir(tempDir, { recursive: true });
    await fs.promises.writeFile(tempPath, audioBuffer);
    const result = await runVoiceRuntimeTranscription({
      audioPath: tempPath,
      language: String(payload?.language || 'en'),
    });
    return {
      success: true,
      text: String(result.text || '').trim(),
      language: result.language || null,
      elapsedSeconds: result.elapsedSeconds,
    };
  } catch (error) {
    return {
      success: false,
      error: error instanceof Error ? error.message : 'Local voice transcription failed.',
    };
  } finally {
    try {
      await fs.promises.unlink(tempPath);
    } catch (_error) {
      // noop
    }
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

ipcMain.handle('desktop:managed-auth-open-local', async (_event, payload) => {
  try {
    const result = await openManagedAuthLocalWindow(payload || {});
    return { success: true, ...result };
  } catch (error) {
    return {
      success: false,
      error: error instanceof Error ? error.message : 'Unable to open local managed auth window.',
    };
  }
});

ipcMain.handle('desktop:managed-auth-snapshot-local', async (_event, payload) => {
  try {
    const result = await snapshotManagedAuthLocalSession(payload || {});
    return { success: true, ...result };
  } catch (error) {
    return {
      success: false,
      error: error instanceof Error ? error.message : 'Unable to snapshot local managed auth session.',
    };
  }
});

ipcMain.handle('desktop:managed-auth-close-local', async (_event, payload) => {
  try {
    const result = await closeManagedAuthLocalWindow(payload || {});
    return { success: true, ...result };
  } catch (error) {
    return {
      success: false,
      error: error instanceof Error ? error.message : 'Unable to close local managed auth window.',
    };
  }
});

ipcMain.handle('desktop:managed-auth-status-local', async (_event, payload) => {
  try {
    const result = await getManagedAuthLocalSessionStatus(payload || {});
    return { success: true, ...result };
  } catch (error) {
    return {
      success: false,
      error: error instanceof Error ? error.message : 'Unable to fetch local managed auth status.',
    };
  }
});

ipcMain.handle('desktop:managed-auth-focus-local', async (_event, payload) => {
  try {
    const result = await focusManagedAuthLocalWindow(payload || {});
    return { success: true, ...result };
  } catch (error) {
    return {
      success: false,
      error: error instanceof Error ? error.message : 'Unable to focus local managed auth window.',
    };
  }
});

ipcMain.handle('desktop:focus-main-window', async () => {
  try {
    const result = await focusMainConsoleWindow();
    return { success: true, ...result };
  } catch (error) {
    return {
      success: false,
      error: error instanceof Error ? error.message : 'Unable to focus main window.',
    };
  }
});
