/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_SUPABASE_URL: string
  readonly VITE_SUPABASE_ANON_KEY: string
  readonly VITE_API_URL: string
  readonly VITE_WS_URL?: string  // DEPRECATED: WebSocket replaced by REST polling
  readonly VITE_VOICE_MODE_AUTO_GREETING_PROMPT?: string
  readonly VITE_CHAT_FIRST_ONBOARDING?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}

// Chrome extension API types for cross-extension messaging
// Used when Console broadcasts session updates to Stimulir Browser Extension
declare const chrome: {
  runtime?: {
    sendMessage: (
      extensionId: string,
      message: unknown,
      callback?: (response: { success?: boolean }) => void
    ) => void;
    lastError?: { message: string };
  };
} | undefined;

interface Window {
  electron?: {
    ipcRenderer: {
      send: (channel: string, data?: unknown) => void;
      on: (channel: string, func: (...args: any[]) => void) => () => void;
    };
    chooseWorkspace?: () => Promise<string | null>;
    getLocalRuntimePrefs?: () => Promise<{
      executionTarget: 'cloud' | 'local_project';
      permissionProfile: 'default' | 'full';
      workspacePath: string;
    }>;
    setLocalRuntimePrefs?: (prefs: {
      executionTarget?: 'cloud' | 'local_project';
      permissionProfile?: 'default' | 'full';
      workspacePath?: string;
    }) => Promise<{
      executionTarget: 'cloud' | 'local_project';
      permissionProfile: 'default' | 'full';
      workspacePath: string;
    }>;
    getStimulirHomePaths?: () => Promise<{
      home: string;
      config: string;
      runtime: string;
      voice: string;
      skills: string;
      plugins: string;
      logs: string;
      localRuntimePrefs: string;
      permissions: string;
    }>;
    openFullDiskAccessSettings?: () => Promise<boolean>;
    requestLocalSystemAccessApproval?: (workspacePath: string) => Promise<{
      approved: boolean;
      workspacePath: string;
      settingsOpened: boolean;
      approvedAt: string | null;
    }>;
    writeClipboardText?: (text: string) => Promise<{
      success: boolean;
    }>;
    getVoiceDependencyStatus?: () => Promise<{
      supported: boolean;
      approved: boolean;
      installed: boolean;
      installerAvailable: boolean;
      installState:
        | 'ready'
        | 'approval_required'
        | 'approval_declined'
        | 'not_installed'
        | 'installer_unavailable'
        | 'install_failed'
        | 'unsupported';
      installPath: string | null;
      runtimePath: string;
      approvedAt: string | null;
      installedAt: string | null;
      lastError: string | null;
    }>;
    prepareVoiceDependencies?: () => Promise<{
      supported: boolean;
      approved: boolean;
      installed: boolean;
      installerAvailable: boolean;
      installState:
        | 'ready'
        | 'approval_required'
        | 'approval_declined'
        | 'not_installed'
        | 'installer_unavailable'
        | 'install_failed'
        | 'unsupported';
      installPath: string | null;
      runtimePath: string;
      approvedAt: string | null;
      installedAt: string | null;
      lastError: string | null;
    }>;
    getMicrophoneAccessStatus?: () => Promise<{
      status: 'not-determined' | 'granted' | 'denied' | 'restricted' | 'unknown' | 'unsupported';
      granted: boolean;
    }>;
    ensureMicrophoneAccess?: () => Promise<{
      status: 'not-determined' | 'granted' | 'denied' | 'restricted' | 'unknown' | 'unsupported';
      granted: boolean;
      settingsOpened?: boolean;
      promptDeclined?: boolean;
      error?: string | null;
      dependencyStatus?: {
        supported: boolean;
        approved: boolean;
        installed: boolean;
        installerAvailable: boolean;
        installState:
          | 'ready'
          | 'approval_required'
          | 'approval_declined'
          | 'not_installed'
          | 'installer_unavailable'
          | 'install_failed'
          | 'unsupported';
        installPath: string | null;
        runtimePath: string;
        approvedAt: string | null;
        installedAt: string | null;
        lastError: string | null;
      } | null;
    }>;
    transcribeVoiceAudio?: (
      audioBytes: Uint8Array | number[] | string,
      mimeType?: string,
      language?: string
    ) => Promise<{
      success: boolean;
      text?: string;
      language?: string | null;
      elapsedSeconds?: number | null;
      error?: string | null;
    }>;
    speakVoiceText?: (text: string) => Promise<{
      success: boolean;
      spokenText?: string;
      error?: string | null;
    }>;
    stopVoiceTextPlayback?: () => Promise<boolean>;
    focusMainWindow?: () => Promise<{
      success: boolean;
      error?: string;
      focused?: boolean;
    }>;
    managedAuth?: {
      openLocalSession: (payload: {
        provider: 'xero' | 'google';
        url?: string;
        forceReload?: boolean;
        navigate?: boolean;
        resetSession?: boolean;
      }) => Promise<{
        success: boolean;
        error?: string;
        provider?: 'xero' | 'google';
        providerLabel?: string;
        targetUrl?: string;
        currentUrl?: string;
      }>;
      snapshotLocalSession: (payload: {
        provider: 'xero' | 'google';
        closeWindow?: boolean;
      }) => Promise<{
        success: boolean;
        error?: string;
        provider?: 'xero' | 'google';
        providerLabel?: string;
        cookies?: Array<{
          name: string;
          value: string;
          domain: string;
          path: string;
          secure: boolean;
          httpOnly: boolean;
          expires: number;
          sameSite: string;
          url?: string;
        }>;
        domains?: string[];
        cookieCount?: number;
        userAgent?: string;
        currentUrl?: string;
      }>;
      closeLocalSession: (payload: {
        provider: 'xero' | 'google';
      }) => Promise<{
        success: boolean;
        error?: string;
        closed?: boolean;
      }>;
      getLocalSessionStatus?: (payload: {
        provider: 'xero' | 'google';
      }) => Promise<{
        success: boolean;
        error?: string;
        provider?: 'xero' | 'google';
        providerLabel?: string;
        windowOpen?: boolean;
        status?: 'authenticated' | 'navigated' | 'unknown';
        currentUrl?: string | null;
      }>;
      focusLocalSession?: (payload: {
        provider: 'xero' | 'google';
      }) => Promise<{
        success: boolean;
        error?: string;
        focused?: boolean;
        windowOpen?: boolean;
      }>;
      onEvent?: (
        handler: (event: {
          type?: 'window_opened' | 'navigation' | 'window_closed';
          provider?: 'xero' | 'google';
          status?: 'authenticated' | 'navigated';
          currentUrl?: string;
          at?: string;
        }) => void
      ) => () => void;
    };
    localDevWorker?: {
      getCapabilities: () => Promise<{
        enabled: boolean;
        streaming: boolean;
        files: boolean;
        search: boolean;
        executionTargetsSupported?: Array<'cloud' | 'local_project'>;
        permissionProfilesSupported?: Array<'default' | 'full'>;
        platformLocalExecutionAllowed?: boolean;
        supportedActions: string[];
        availabilityState?: 'ready' | 'degraded' | 'offline';
        errorCode?: string;
        errorMessage?: string;
        retryable?: boolean;
        lastCheckedAt?: string;
      }>;
      listSessions: (params?: {
        chatSessionId?: string;
        status?: string;
        limit?: number;
      }) => Promise<Array<{
        id: string;
        chatSessionId: string;
        status: string;
        workingDirectory: string;
        executionTarget?: 'cloud' | 'local_project';
        permissionProfile?: 'default' | 'full';
        clientPlatform?: 'web' | 'desktop' | 'mobile';
        gitBranch?: string;
        lastActivityAt: string;
      }>>;
      getSession: (sessionId: string) => Promise<unknown>;
      createSession: (request: unknown) => Promise<{
        session: unknown;
      }>;
      terminateSession: (sessionId: string) => Promise<{ success: boolean }>;
      keepAlive: (sessionId: string) => Promise<{ expiresAt: string }>;
      getEnvironment: (sessionId: string) => Promise<unknown>;
      executeAction: (request: unknown) => Promise<{ actionId: string; status: 'queued' | 'executing' }>;
      getAction: (actionId: string) => Promise<unknown>;
      cancelAction: (actionId: string) => Promise<{ success: boolean }>;
      getActionOutput: (actionId: string, offset?: number) => Promise<{ output: string; isComplete: boolean }>;
      listFiles: (sessionId: string, requestedPath: string, options?: unknown) => Promise<unknown>;
      readFile: (sessionId: string, requestedPath: string) => Promise<unknown>;
      searchFiles: (sessionId: string, pattern: string, options?: unknown) => Promise<unknown>;
      onEvent: (handler: (event: unknown) => void) => () => void;
    };
  };
}
