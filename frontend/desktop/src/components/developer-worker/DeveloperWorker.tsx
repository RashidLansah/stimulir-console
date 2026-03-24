/**
 * DeveloperWorker Component
 * Main interface for the containerized code/ops agent
 */

import React, { useState, useCallback, useEffect, useMemo, useRef } from 'react';
import { cn } from '@/lib/utils';
import {
  Code,
  Terminal as TerminalIcon,
  FolderTree,
  Play,
  Square,
  RefreshCw,
  GitBranch,
  Search,
  X,
  ChevronLeft,
  ChevronRight,
  Maximize2,
  Minimize2,
  Loader2,
  AlertTriangle,
  Wrench,
} from 'lucide-react';
import { useDevSession } from '@/lib/hooks/useDevSession';
import { TerminalOutput } from './TerminalOutput';
import { FileBrowser } from './FileBrowser';
import type {
  DevClientPlatform,
  DevExecutionTarget,
  DevPermissionProfile,
  FileInfo,
  TaskHandoffPayload,
} from '@/lib/types/developer-worker';
import { useToast } from '@/components/ui/toaster';
import { useAuth } from '@/lib/auth/auth-context';
import {
  defaultExecutionTarget,
  defaultWorkspacePath,
  getDesktopStimulirHomePaths,
  hydrateDesktopLocalRuntimePrefs,
  persistDesktopLocalRuntimePrefs,
  readDeveloperWorkerPrefs,
  requestDesktopLocalSystemAccessApproval,
} from '@/lib/local-runtime/preferences';

interface DeveloperWorkerProps {
  chatSessionId: string;
  isOpen?: boolean;
  onClose?: () => void;
  embedded?: boolean;
  autoStart?: boolean;
  handoffTask?: TaskHandoffPayload | null;
  handoffNonce?: number;
}

export function DeveloperWorker({
  chatSessionId,
  isOpen = true,
  onClose,
  embedded = false,
  autoStart = true,
  handoffTask = null,
  handoffNonce = 0,
}: DeveloperWorkerProps) {
  const [isMobileViewport, setIsMobileViewport] = useState(() =>
    typeof window !== 'undefined' ? window.innerWidth < 768 : false
  );
  const { session: authSession } = useAuth();
  const [activeTab, setActiveTab] = useState<'terminal' | 'files'>('terminal');
  const [commandInput, setCommandInput] = useState('');
  const [files, setFiles] = useState<FileInfo[]>([]);
  const [currentPath, setCurrentPath] = useState(() => readDeveloperWorkerPrefs().workspacePath);
  const [showSidebar, setShowSidebar] = useState(() =>
    typeof window !== 'undefined' ? window.innerWidth >= 768 : true
  );
  const [isMaximized, setIsMaximized] = useState(false);
  const [executionTarget, setExecutionTarget] = useState<DevExecutionTarget>(() => defaultExecutionTarget());
  const [permissionProfile, setPermissionProfile] = useState<DevPermissionProfile>('default');
  const [workspacePath, setWorkspacePath] = useState(() => readDeveloperWorkerPrefs().workspacePath);
  const [stimulirHomePath, setStimulirHomePath] = useState<string | null>(null);
  const [autoRetryExhausted, setAutoRetryExhausted] = useState(false);
  const [autoRetryAttempts, setAutoRetryAttempts] = useState(0);
  const [bootstrapTick, setBootstrapTick] = useState(0);
  const [manualStartRequested, setManualStartRequested] = useState(false);
  const { addToast } = useToast();
  const retryTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const retryAttemptsRef = useRef(0);
  const createInFlightRef = useRef(false);
  const handoffSignatureRef = useRef<string | null>(null);
  const MAX_AUTO_RETRIES = 4;
  const clientPlatform: DevClientPlatform = useMemo(() => {
    const ua = typeof navigator !== 'undefined' ? navigator.userAgent.toLowerCase() : '';
    if (ua.includes('electron')) return 'desktop';
    if (ua.includes('iphone') || ua.includes('ipad') || ua.includes('android') || ua.includes('mobile')) return 'mobile';
    return 'web';
  }, []);
  const localModeAllowed = clientPlatform === 'desktop';
  const useOverlaySidebar = embedded && isMobileViewport;

  useEffect(() => {
    const onResize = () => {
      setIsMobileViewport(window.innerWidth < 768);
    };
    onResize();
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  useEffect(() => {
    if (!embedded) return;
    if (isMobileViewport) {
      setShowSidebar(false);
    }
  }, [embedded, isMobileViewport]);

  useEffect(() => {
    if (!localModeAllowed) return;
    void hydrateDesktopLocalRuntimePrefs().then((parsed) => {
      if (!parsed) return;
      setExecutionTarget(parsed.executionTarget);
      setPermissionProfile(parsed.permissionProfile);
      setWorkspacePath(parsed.workspacePath);
    });
  }, [localModeAllowed]);

  useEffect(() => {
    if (!localModeAllowed) return;
    void persistDesktopLocalRuntimePrefs({
      executionTarget,
      permissionProfile,
      workspacePath,
    });
  }, [localModeAllowed, executionTarget, permissionProfile, workspacePath]);

  useEffect(() => {
    if (!localModeAllowed) return;
    void getDesktopStimulirHomePaths().then((paths) => {
      if (!paths?.home) return;
      setStimulirHomePath(paths.home);
    });
  }, [localModeAllowed]);

  const notifyError = useCallback(
    (err: string) => {
      addToast(err, 'error', 4000, undefined, {
        dedupeKey: `developer-worker:${chatSessionId}`,
        dedupeMs: 60000,
      });
    },
    [addToast, chatSessionId],
  );

  const {
    session,
    isConnected,
    isLoading,
    isExecuting,
    currentOutput,
    error,
    errorDetail,
    capabilities,
    createSession,
    refreshCapabilities,
    runCommand,
    sendTaskHandoff,
    listFiles,
    readFile,
    deleteFile,
    cancelAction,
    terminateSession,
  } = useDevSession({
    chatSessionId,
    authToken: authSession?.access_token,
    onError: notifyError,
    onActionComplete: (action) => {
      if (action.type === 'list_files' && action.result) {
        setFiles(action.result);
      }
    },
  });

  const filesEnabled = capabilities?.files ?? false;

  const clearRetryTimer = useCallback(() => {
    if (retryTimerRef.current) {
      clearTimeout(retryTimerRef.current);
      retryTimerRef.current = null;
    }
  }, []);

  const handleRetrySession = useCallback(async () => {
    clearRetryTimer();
    retryAttemptsRef.current = 0;
    setAutoRetryAttempts(0);
    setAutoRetryExhausted(false);
    await refreshCapabilities();
    setBootstrapTick((value) => value + 1);
  }, [clearRetryTimer, refreshCapabilities]);

  // Initialize session with bounded retry/backoff.
  useEffect(() => {
    if (
      !isOpen ||
      session ||
      isLoading ||
      autoRetryExhausted ||
      createInFlightRef.current ||
      retryTimerRef.current
    ) {
      return;
    }
    if (!autoStart && !manualStartRequested) {
      return;
    }
    if (capabilities && !capabilities.enabled) {
      return;
    }

    let cancelled = false;
    createInFlightRef.current = true;
    if (executionTarget === 'local_project' && !localModeAllowed) {
      setExecutionTarget('cloud');
      return;
    }
    const desiredWorkspace =
      executionTarget === 'local_project'
        ? (workspacePath.trim() || defaultWorkspacePath())
        : defaultWorkspacePath();
    void createSession({
      workingDirectory: desiredWorkspace,
      workspacePath: executionTarget === 'local_project' ? desiredWorkspace : undefined,
      executionTarget,
      permissionProfile,
      clientPlatform,
    })
      .then(() => {
        if (cancelled) return;
        clearRetryTimer();
        retryAttemptsRef.current = 0;
        setAutoRetryAttempts(0);
        setAutoRetryExhausted(false);
        setManualStartRequested(false);
      })
      .catch((err: any) => {
        if (cancelled) return;
        const retryable = err?.__devWorkerDetail?.retryable;
        retryAttemptsRef.current += 1;
        const attempts = retryAttemptsRef.current;
        setAutoRetryAttempts(attempts);
        const shouldRetry = retryable === false ? false : attempts < MAX_AUTO_RETRIES;
        setAutoRetryExhausted(!shouldRetry);
        if (shouldRetry) {
          const delayMs = Math.min(1000 * 2 ** (attempts - 1), 12000);
          clearRetryTimer();
          retryTimerRef.current = setTimeout(() => {
            retryTimerRef.current = null;
            setBootstrapTick((value) => value + 1);
          }, delayMs);
        }
      })
      .finally(() => {
        createInFlightRef.current = false;
      });

    return () => {
      cancelled = true;
    };
  }, [
    isOpen,
    session,
    isLoading,
    autoRetryExhausted,
    manualStartRequested,
    autoStart,
    capabilities?.enabled,
    executionTarget,
    permissionProfile,
    workspacePath,
    localModeAllowed,
    clientPlatform,
    createSession,
    clearRetryTimer,
    bootstrapTick,
  ]);

  // Load files when path changes
  useEffect(() => {
    if (filesEnabled && session?.status === 'ready') {
      handleRefreshFiles();
    }
  }, [filesEnabled, session?.status, currentPath]);

  useEffect(() => {
    if (!filesEnabled && activeTab === 'files') {
      setActiveTab('terminal');
    }
  }, [activeTab, filesEnabled]);

  // Auto-send executing task context to developer worker once per task/lane.
  useEffect(() => {
    if (!session || !handoffTask || handoffTask.lane !== 'executing') {
      return;
    }
    const signature = [
      session.id,
      handoffTask.task_id,
      handoffTask.status,
      handoffTask.lane,
      handoffNonce,
    ].join(':');
    if (handoffSignatureRef.current === signature) {
      return;
    }

    handoffSignatureRef.current = signature;
    void sendTaskHandoff(handoffTask).catch((err) => {
      const message = err instanceof Error ? err.message : 'Failed to send task context to developer worker';
      notifyError(message);
    });
  }, [session, handoffTask, handoffNonce, sendTaskHandoff, notifyError]);

  // Handle command submission
  const handleRunCommand = useCallback(async () => {
    if (!commandInput.trim()) return;
    const cmd = commandInput;
    setCommandInput('');
    await runCommand(cmd);
  }, [commandInput, runCommand]);

  // Handle keyboard shortcut
  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleRunCommand();
    }
  };

  // Refresh files
  const handleRefreshFiles = useCallback(async () => {
    if (!filesEnabled) return;
    if (!session) return;
    const fileList = await listFiles(currentPath);
    setFiles(fileList);
  }, [filesEnabled, session, currentPath, listFiles]);

  // Handle file navigation
  const handleNavigate = useCallback((path: string) => {
    setCurrentPath(path);
  }, []);

  // Handle file selection
  const handleFileSelect = useCallback(async (file: FileInfo) => {
    if (file.type !== 'directory') {
      // Open file in editor (simplified - just show content in terminal)
      const content = await readFile(file.path);
      addToast(`File: ${file.name}\n${content.substring(0, 500)}...`, 'info');
    }
  }, [readFile, addToast]);

  // Handle file delete
  const handleFileDelete = useCallback(async (path: string) => {
    await deleteFile(path);
    handleRefreshFiles();
  }, [deleteFile, handleRefreshFiles]);

  const handleChooseWorkspace = useCallback(async () => {
    try {
      const picker = window.electron?.chooseWorkspace;
      if (typeof picker !== 'function') {
        addToast('Workspace picker is available in the desktop app only.', 'warning');
        return;
      }
      const selected = await picker();
      if (selected) {
        setWorkspacePath(selected);
      }
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Failed to select workspace';
      addToast(message, 'error');
    }
  }, [addToast]);

  const handleOpenFullDiskAccessSettings = useCallback(async () => {
    try {
      const opener = window.electron?.openFullDiskAccessSettings;
      if (typeof opener !== 'function') {
        addToast('Open System Settings from macOS Privacy & Security > Full Disk Access.', 'info');
        return;
      }
      await opener();
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Failed to open System Settings';
      addToast(message, 'error');
    }
  }, [addToast]);

  useEffect(() => {
    return () => {
      clearRetryTimer();
    };
  }, [clearRetryTimer]);

  useEffect(() => {
    if (clientPlatform !== 'desktop' && executionTarget !== 'cloud') {
      setExecutionTarget('cloud');
    }
  }, [clientPlatform, executionTarget]);

  useEffect(() => {
    if (isOpen) {
      return;
    }
    clearRetryTimer();
    createInFlightRef.current = false;
    retryAttemptsRef.current = 0;
    setAutoRetryAttempts(0);
    setAutoRetryExhausted(false);
    setManualStartRequested(false);
  }, [isOpen, clearRetryTimer]);

  if (!isOpen && !embedded) return null;

  const capabilityUnavailable = Boolean(capabilities && !capabilities.enabled);
  const setupHints = capabilities?.requiredConfig?.length
    ? `Missing configuration: ${capabilities.requiredConfig.join(', ')}`
    : null;
  const offlineMessage =
    capabilities?.errorMessage ||
    capabilities?.reason ||
    errorDetail?.message ||
    error ||
    'Developer worker is currently unavailable.';
  const runState: 'Starting' | 'Ready' | 'Running' | 'Error' | 'Disconnected' =
    isLoading
      ? 'Starting'
      : (error || capabilityUnavailable)
        ? 'Error'
        : isExecuting
          ? 'Running'
          : (session && isConnected)
            ? 'Ready'
            : 'Disconnected';
  const runStateTone =
    runState === 'Ready'
      ? 'text-emerald-600'
      : runState === 'Running'
        ? 'text-indigo-600'
        : runState === 'Error'
          ? 'text-rose-600'
          : 'text-muted-foreground';

  const triggerManualStart = () => {
    setManualStartRequested(true);
    setBootstrapTick((value) => value + 1);
  };

  const quickActions = [
    {
      key: 'pwd',
      label: 'Show workspace path',
      command: 'pwd',
      icon: FolderTree,
    },
    {
      key: 'ls',
      label: 'List workspace files',
      command: 'ls -la',
      icon: Search,
    },
    {
      key: 'git_status',
      label: 'Check git status',
      command: 'git status --short --branch',
      icon: GitBranch,
    },
    {
      key: 'git_log',
      label: 'Recent commits',
      command: 'git log --oneline -n 5',
      icon: TerminalIcon,
    },
  ] as const;

  const content = (
    <div className={cn(
      "relative flex bg-background",
      embedded ? "h-full rounded-xl border border-border overflow-y-auto overflow-x-hidden" : "h-full"
    )}>
      {useOverlaySidebar && showSidebar ? (
        <button
          type="button"
          className="absolute inset-0 z-10 bg-black/20"
          onClick={() => setShowSidebar(false)}
          aria-label="Close worker sidebar"
        />
      ) : null}
      {/* Sidebar */}
      {showSidebar && (
        <div
          className={cn(
            "border-r border-border flex flex-col bg-card",
            useOverlaySidebar
              ? "absolute inset-y-0 left-0 z-20 w-[88%] max-w-[320px] shadow-2xl"
              : "w-64"
          )}
        >
          {/* Environment Info */}
          <div className="p-3 border-b border-border">
            <div className="flex items-center gap-2 mb-3">
              <div className={cn(
                "p-1.5 rounded-lg",
                session?.status === 'ready' && "bg-green-100 dark:bg-green-900/30 text-green-600",
                session?.status === 'executing' && "bg-amber-100 dark:bg-amber-900/30 text-amber-600",
                !session && "bg-gray-100 dark:bg-gray-900/30 text-gray-600"
              )}>
                <Code className="w-4 h-4" />
              </div>
              <div>
                <h3 className="font-semibold text-sm">Developer Worker</h3>
                <div className="flex items-center gap-1 text-xs text-muted-foreground">
                  <span className={cn(
                    "w-1.5 h-1.5 rounded-full",
                    runState === 'Ready'
                      ? "bg-emerald-500"
                      : runState === 'Running'
                        ? "bg-indigo-500 animate-pulse"
                        : runState === 'Error'
                          ? "bg-rose-500"
                          : "bg-gray-400"
                  )} />
                  <span className={runStateTone}>{runState}</span>
                </div>
              </div>
              {useOverlaySidebar ? (
                <button
                  type="button"
                  onClick={() => setShowSidebar(false)}
                  className="ml-auto p-1.5 rounded-md hover:bg-secondary"
                  aria-label="Close sidebar"
                >
                  <X className="w-4 h-4" />
                </button>
              ) : null}
            </div>

            {session?.environment && (
              <div className="space-y-2 text-xs">
                {/* Git status */}
                {session.environment.gitStatus && (
                  <div className="flex items-center gap-2 text-muted-foreground">
                    <GitBranch className="w-3.5 h-3.5" />
                    <span>{session.environment.gitStatus.branch}</span>
                    {session.environment.gitStatus.hasChanges && (
                      <span className="text-amber-500">*</span>
                    )}
                  </div>
                )}

                {/* Working directory */}
                <div className="flex items-center gap-2 text-muted-foreground">
                  <FolderTree className="w-3.5 h-3.5" />
                  <span className="truncate">{session.environment.workingDirectory}</span>
                </div>

                <div className="flex flex-wrap gap-1.5">
                  <span className="px-1.5 py-0.5 rounded text-xs bg-indigo-100 text-indigo-700 dark:bg-indigo-900/30 dark:text-indigo-400">
                    {session.environment.executionTarget === 'local_project' ? 'Local' : 'Cloud'}
                  </span>
                  {session.environment.executionTarget === 'local_project' ? (
                    <span className="px-1.5 py-0.5 rounded text-xs bg-slate-100 text-slate-700 dark:bg-slate-900/30 dark:text-slate-400">
                      {session.environment.permissionProfile === 'full' ? 'Full access' : 'Partial access'}
                    </span>
                  ) : null}
                </div>

                {/* Runtimes */}
                <div className="flex flex-wrap gap-1.5">
                  {session.environment.runtimes.node && (
                    <span className="px-1.5 py-0.5 bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-400 rounded text-xs">
                      Node {session.environment.runtimes.node}
                    </span>
                  )}
                  {session.environment.runtimes.python && (
                    <span className="px-1.5 py-0.5 bg-blue-100 dark:bg-blue-900/30 text-blue-700 dark:text-blue-400 rounded text-xs">
                      Python {session.environment.runtimes.python}
                    </span>
                  )}
                </div>
              </div>
            )}
          </div>

          {/* Quick Actions */}
          <div className="p-3 border-b border-border space-y-1">
            {quickActions.map((action) => {
              const ActionIcon = action.icon;
              return (
                <button
                  key={action.key}
                  onClick={() => runCommand(action.command)}
                  disabled={isExecuting || !session}
                  className="w-full flex items-center gap-2 px-3 py-2 text-sm hover:bg-secondary rounded-lg transition-colors disabled:opacity-50"
                >
                  <ActionIcon className="w-4 h-4" />
                  {action.label}
                </button>
              );
            })}
          </div>

          {/* Session management */}
          <div className="mt-auto p-3 border-t border-border">
            <button
              onClick={terminateSession}
              disabled={!session}
              className="w-full flex items-center justify-center gap-2 px-3 py-2 text-sm text-red-500 hover:bg-red-100 dark:hover:bg-red-900/30 rounded-lg transition-colors disabled:opacity-50"
            >
              <Square className="w-4 h-4" />
              Terminate Session
            </button>
          </div>
        </div>
      )}

      {/* Main area */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Header */}
        <div className="flex items-center justify-between px-4 py-3 border-b border-border">
          <div className="flex items-center gap-3">
            <button
              onClick={() => setShowSidebar(!showSidebar)}
              className="p-2 hover:bg-secondary rounded-lg transition-colors"
            >
              {showSidebar ? (
                <ChevronLeft className="w-5 h-5" />
              ) : (
                <ChevronRight className="w-5 h-5" />
              )}
            </button>

            {/* Tabs */}
            <div className="flex bg-secondary rounded-lg p-1">
              <button
                onClick={() => setActiveTab('terminal')}
                className={cn(
                  "flex items-center gap-2 px-2.5 py-1.5 rounded text-sm transition-colors",
                  activeTab === 'terminal'
                    ? "bg-background shadow-sm"
                    : "hover:bg-secondary-foreground/10"
                )}
              >
                <TerminalIcon className="w-4 h-4" />
                <span className={cn(useOverlaySidebar && 'text-xs')}>Terminal</span>
              </button>
              {filesEnabled ? (
                <button
                  onClick={() => setActiveTab('files')}
                  className={cn(
                    "flex items-center gap-2 px-2.5 py-1.5 rounded text-sm transition-colors",
                    activeTab === 'files'
                      ? "bg-background shadow-sm"
                      : "hover:bg-secondary-foreground/10"
                  )}
                >
                  <FolderTree className="w-4 h-4" />
                  <span className={cn(useOverlaySidebar && 'text-xs')}>Files</span>
                </button>
              ) : null}
            </div>
          </div>

          <div className="flex items-center gap-2">
            <div className="hidden md:flex items-center gap-2">
              <select
                value={executionTarget}
                onChange={(event) => {
                  const next = event.target.value as DevExecutionTarget;
                  if (next === 'local_project' && !localModeAllowed) {
                    addToast('Local mode is available in the desktop app only.', 'warning');
                    setExecutionTarget('cloud');
                    return;
                  }
                  setExecutionTarget(next);
                }}
                className="h-8 rounded-md border border-border bg-background px-2 text-xs"
              >
                <option value="cloud">Cloud</option>
                <option value="local_project" disabled={!localModeAllowed}>
                  Local
                </option>
              </select>
              {executionTarget === 'local_project' ? (
                <select
                  value={permissionProfile}
                  onChange={(event) => {
                    const next = event.target.value as DevPermissionProfile
                    const apply = async () => {
                      if (next === 'full' && localModeAllowed) {
                        const approval = await requestDesktopLocalSystemAccessApproval(workspacePath)
                        if (approval && !approval.approved) {
                          if (approval.settingsOpened) {
                            addToast('Review Full Disk Access in System Settings, then enable Full access again.', 'info')
                          } else {
                            addToast('Full local access was not approved.', 'warning')
                          }
                          setPermissionProfile('default')
                          return
                        }
                        if (approval?.approved) {
                          await handleOpenFullDiskAccessSettings()
                        }
                      }
                      setPermissionProfile(next)
                    }
                    void apply()
                  }}
                  className="h-8 rounded-md border border-border bg-background px-2 text-xs"
                >
                  <option value="default">Partial access</option>
                  <option value="full">Full access</option>
                </select>
              ) : null}
            </div>
            {!embedded && (
              <>
                <button
                  onClick={() => setIsMaximized(!isMaximized)}
                  className="p-2 hover:bg-secondary rounded-lg transition-colors"
                >
                  {isMaximized ? (
                    <Minimize2 className="w-4 h-4" />
                  ) : (
                    <Maximize2 className="w-4 h-4" />
                  )}
                </button>
                {onClose && (
                  <button
                    onClick={onClose}
                    className="p-2 hover:bg-secondary rounded-lg transition-colors"
                  >
                    <X className="w-4 h-4" />
                  </button>
                )}
              </>
            )}
          </div>
        </div>

        {/* Content */}
        <div className="flex-1 overflow-y-auto">
          {(capabilityUnavailable || (error && !session)) && (
            <div className="mx-4 mt-4 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
              <div className="flex items-start gap-2">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                <div className="min-w-0 flex-1">
                  <p className="font-medium">{offlineMessage}</p>
                  {setupHints ? <p className="mt-1 text-xs text-rose-600">{setupHints}</p> : null}
                  {capabilities?.errorCode ? (
                    <p className="mt-1 text-[11px] text-rose-600/90">
                      Code: {capabilities.errorCode}
                    </p>
                  ) : null}
                </div>
                  <button
                    onClick={() => void handleRetrySession()}
                    className="rounded-lg border border-rose-300 bg-white px-2.5 py-1 text-xs font-medium text-rose-700 hover:bg-rose-100"
                  >
                    Retry
                  </button>
              </div>
            </div>
          )}
          {executionTarget === 'local_project' ? (
            <div className="mx-4 mt-4 rounded-xl border border-border bg-card/70 px-3 py-2 text-xs text-muted-foreground">
              <div className="flex flex-wrap items-center gap-2">
                <span>Local workspace:</span>
                <code className="rounded bg-secondary px-1.5 py-0.5 text-[11px] text-foreground">
                  {workspacePath}
                </code>
                <button
                  onClick={() => void handleChooseWorkspace()}
                  className="rounded-md border border-border px-2 py-1 text-xs text-foreground hover:bg-secondary/50"
                >
                  Choose folder
                </button>
                <button
                  onClick={() => void handleOpenFullDiskAccessSettings()}
                  className="rounded-md border border-border px-2 py-1 text-xs text-foreground hover:bg-secondary/50"
                >
                  Full Disk Access help
                </button>
              </div>
              {stimulirHomePath ? (
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <span>Desktop home:</span>
                  <code className="rounded bg-secondary px-1.5 py-0.5 text-[11px] text-foreground">
                    {stimulirHomePath}
                  </code>
                </div>
              ) : null}
            </div>
          ) : null}
          {isLoading ? (
            <div className="flex items-center justify-center h-full">
              <div className="flex flex-col items-center gap-4">
                <Loader2 className="w-8 h-8 animate-spin text-primary" />
                <p className="text-sm text-muted-foreground">Connecting to developer worker runtime...</p>
              </div>
            </div>
          ) : !session ? (
            <div className="flex h-full items-center justify-center p-6">
              <div className="w-full max-w-md rounded-xl border border-border bg-card p-5 text-center">
                <div className="mx-auto mb-3 flex h-10 w-10 items-center justify-center rounded-full bg-[hsl(var(--accent,28_30%_95%))] text-primary">
                  <Wrench className="h-5 w-5" />
                </div>
                <p className="text-sm font-semibold text-foreground">Developer worker disconnected</p>
                <p className="mt-1 text-xs text-muted-foreground">
                  {!autoStart && !manualStartRequested
                    ? 'Worker auto-start is paused until a task enters Executing. You can connect manually anytime.'
                    : autoRetryExhausted
                    ? 'Auto-retry is paused after repeated failures. Retry manually when the sandbox agent is healthy.'
                    : 'Preparing developer environment...'}
                </p>
                {autoRetryAttempts > 0 ? (
                  <p className="mt-2 text-[11px] text-muted-foreground">
                    Retry attempts: {autoRetryAttempts}/{MAX_AUTO_RETRIES}
                  </p>
                ) : null}
                <button
                  onClick={() => {
                    if (!autoStart) {
                      triggerManualStart();
                      return;
                    }
                    void handleRetrySession();
                  }}
                  className="mt-4 inline-flex items-center gap-2 rounded-lg border border-border bg-card px-3 py-1.5 text-xs font-medium text-foreground hover:bg-secondary/60"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  {!autoStart && !manualStartRequested ? 'Connect worker' : 'Retry connection'}
                </button>
              </div>
            </div>
          ) : activeTab === 'terminal' ? (
            <div className="h-full flex flex-col p-4">
              <TerminalOutput
                output={currentOutput}
                isRunning={isExecuting}
                onCancel={() => session?.currentAction && cancelAction(session.currentAction.id)}
                className="flex-1"
                maxHeight="none"
              />

              {/* Command input */}
              <div className="mt-4 flex gap-2">
                <div className="flex-1 relative">
                  <span className="absolute left-3 top-1/2 -translate-y-1/2 text-green-500 font-mono text-sm">
                    $
                  </span>
                  <input
                    type="text"
                    value={commandInput}
                    onChange={(e) => setCommandInput(e.target.value)}
                    onKeyDown={handleKeyDown}
                    placeholder="Enter command..."
                    disabled={!session || isExecuting}
                    className="w-full pl-8 pr-4 py-2.5 bg-gray-900 text-gray-100 rounded-lg font-mono text-sm focus:outline-none focus:ring-2 focus:ring-primary/50 disabled:opacity-50"
                  />
                </div>
                <button
                  onClick={handleRunCommand}
                  disabled={!session || !commandInput.trim() || isExecuting}
                  className="px-4 py-2.5 bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 transition-colors disabled:opacity-50"
                >
                  {isExecuting ? (
                    <Loader2 className="w-5 h-5 animate-spin" />
                  ) : (
                    <Play className="w-5 h-5" />
                  )}
                </button>
              </div>
            </div>
          ) : (
            <div className="h-full p-4">
              {filesEnabled ? (
                <FileBrowser
                  files={files}
                  currentPath={currentPath}
                  onNavigate={handleNavigate}
                  onFileSelect={handleFileSelect}
                  onFileDelete={handleFileDelete}
                  onRefresh={handleRefreshFiles}
                  isLoading={isExecuting}
                  className="h-full"
                />
              ) : (
                <div className="flex h-full items-center justify-center rounded-xl border border-dashed border-border bg-secondary/30 text-sm text-muted-foreground">
                  File tools are disabled for this environment.
                </div>
              )}
            </div>
          )}
        </div>

        {/* Error display */}
        {error && session && !capabilityUnavailable && (
          <div className="mx-4 mb-4 p-3 bg-red-100 dark:bg-red-900/30 text-red-600 dark:text-red-400 rounded-lg text-sm">
            {error}
          </div>
        )}
      </div>
    </div>
  );

  // Floating panel mode
  if (!embedded) {
    return (
      <div
        className={cn(
          "fixed z-50 bg-background border border-border shadow-2xl rounded-xl overflow-hidden transition-all duration-300",
          isMaximized
            ? "inset-4"
            : "bottom-4 right-4 w-[700px] h-[500px]"
        )}
      >
        {content}
      </div>
    );
  }

  return content;
}

export default DeveloperWorker;
