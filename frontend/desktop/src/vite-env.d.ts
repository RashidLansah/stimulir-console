/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_SUPABASE_URL: string
  readonly VITE_SUPABASE_ANON_KEY: string
  readonly VITE_API_URL: string
  readonly VITE_WS_URL?: string  // DEPRECATED: WebSocket replaced by REST polling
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
    openFullDiskAccessSettings?: () => Promise<boolean>;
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
      error?: string | null;
    }>;
    speakVoiceText?: (text: string) => Promise<{
      success: boolean;
      spokenText?: string;
      error?: string | null;
    }>;
    stopVoiceTextPlayback?: () => Promise<boolean>;
  };
}
