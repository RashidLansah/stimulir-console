/**
 * DeveloperWorker Component
 * Main interface for the containerized code/ops agent
 */

import React, { useState, useCallback, useEffect } from 'react';
import { cn } from '@/lib/utils';
import {
  Code,
  Terminal as TerminalIcon,
  FolderTree,
  Play,
  Square,
  RefreshCw,
  Settings,
  GitBranch,
  Package,
  Cpu,
  HardDrive,
  X,
  ChevronLeft,
  ChevronRight,
  Maximize2,
  Minimize2,
  Loader2,
} from 'lucide-react';
import { useDevSession } from '@/lib/hooks/useDevSession';
import { TerminalOutput } from './TerminalOutput';
import { FileBrowser } from './FileBrowser';
import type { FileInfo, DevEnvironment } from '@/lib/types/developer-worker';
import { useToast } from '@/components/ui/toaster';

interface DeveloperWorkerProps {
  chatSessionId: string;
  isOpen?: boolean;
  onClose?: () => void;
  embedded?: boolean;
}

export function DeveloperWorker({
  chatSessionId,
  isOpen = true,
  onClose,
  embedded = false,
}: DeveloperWorkerProps) {
  const [activeTab, setActiveTab] = useState<'terminal' | 'files'>('terminal');
  const [commandInput, setCommandInput] = useState('');
  const [files, setFiles] = useState<FileInfo[]>([]);
  const [currentPath, setCurrentPath] = useState('/workspace');
  const [showSidebar, setShowSidebar] = useState(true);
  const [isMaximized, setIsMaximized] = useState(false);
  const { addToast } = useToast();

  const {
    session,
    isConnected,
    isLoading,
    isExecuting,
    currentOutput,
    error,
    createSession,
    runCommand,
    listFiles,
    readFile,
    writeFile,
    deleteFile,
    cancelAction,
    terminateSession,
  } = useDevSession({
    chatSessionId,
    onError: (err) => addToast(err, 'error'),
    onActionComplete: (action) => {
      if (action.type === 'list_files' && action.result) {
        setFiles(action.result);
      }
    },
  });

  // Initialize session
  useEffect(() => {
    if (isOpen && !session) {
      createSession({ workingDirectory: '/workspace' });
    }
  }, [isOpen, session, createSession]);

  // Load files when path changes
  useEffect(() => {
    if (session?.status === 'ready') {
      handleRefreshFiles();
    }
  }, [session?.status, currentPath]);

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
    if (!session) return;
    const fileList = await listFiles(currentPath);
    setFiles(fileList);
  }, [session, currentPath, listFiles]);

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

  if (!isOpen && !embedded) return null;

  const content = (
    <div className={cn(
      "flex h-full bg-background",
      embedded ? "rounded-xl border border-border overflow-hidden" : ""
    )}>
      {/* Sidebar */}
      {showSidebar && (
        <div className="w-64 border-r border-border flex flex-col bg-card">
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
                    isConnected ? "bg-green-500" : "bg-gray-400"
                  )} />
                  {session?.status || 'Disconnected'}
                </div>
              </div>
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
            <button
              onClick={() => runCommand('npm install')}
              disabled={isExecuting || !session}
              className="w-full flex items-center gap-2 px-3 py-2 text-sm hover:bg-secondary rounded-lg transition-colors disabled:opacity-50"
            >
              <Package className="w-4 h-4" />
              npm install
            </button>
            <button
              onClick={() => runCommand('npm run build')}
              disabled={isExecuting || !session}
              className="w-full flex items-center gap-2 px-3 py-2 text-sm hover:bg-secondary rounded-lg transition-colors disabled:opacity-50"
            >
              <Play className="w-4 h-4" />
              npm run build
            </button>
            <button
              onClick={() => runCommand('npm test')}
              disabled={isExecuting || !session}
              className="w-full flex items-center gap-2 px-3 py-2 text-sm hover:bg-secondary rounded-lg transition-colors disabled:opacity-50"
            >
              <Play className="w-4 h-4" />
              npm test
            </button>
            <button
              onClick={() => runCommand('git status')}
              disabled={isExecuting || !session}
              className="w-full flex items-center gap-2 px-3 py-2 text-sm hover:bg-secondary rounded-lg transition-colors disabled:opacity-50"
            >
              <GitBranch className="w-4 h-4" />
              git status
            </button>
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
                  "flex items-center gap-2 px-3 py-1.5 rounded text-sm transition-colors",
                  activeTab === 'terminal'
                    ? "bg-background shadow-sm"
                    : "hover:bg-secondary-foreground/10"
                )}
              >
                <TerminalIcon className="w-4 h-4" />
                Terminal
              </button>
              <button
                onClick={() => setActiveTab('files')}
                className={cn(
                  "flex items-center gap-2 px-3 py-1.5 rounded text-sm transition-colors",
                  activeTab === 'files'
                    ? "bg-background shadow-sm"
                    : "hover:bg-secondary-foreground/10"
                )}
              >
                <FolderTree className="w-4 h-4" />
                Files
              </button>
            </div>
          </div>

          <div className="flex items-center gap-1">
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
        <div className="flex-1 overflow-hidden">
          {isLoading ? (
            <div className="flex items-center justify-center h-full">
              <div className="flex flex-col items-center gap-4">
                <Loader2 className="w-8 h-8 animate-spin text-primary" />
                <p className="text-sm text-muted-foreground">Starting developer environment...</p>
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
            </div>
          )}
        </div>

        {/* Error display */}
        {error && (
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
