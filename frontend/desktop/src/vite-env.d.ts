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
  };
}
