/**
 * Developer Worker Type Definitions
 * Types for the containerized code/ops agent
 */

// =============================================================================
// ENUMS
// =============================================================================

export type DevSessionStatus =
  | 'initializing'
  | 'ready'
  | 'executing'
  | 'waiting'
  | 'error'
  | 'terminated';

export type DevActionType =
  | 'run_command'
  | 'task_handoff'
  | 'write_file'
  | 'read_file'
  | 'edit_file'
  | 'delete_file'
  | 'list_files'
  | 'search_files'
  | 'git_status'
  | 'git_commit'
  | 'git_push'
  | 'npm_install'
  | 'npm_run'
  | 'python_run'
  | 'docker_build'
  | 'docker_run';

export type FileType =
  | 'file'
  | 'directory'
  | 'symlink';

// =============================================================================
// SESSION TYPES
// =============================================================================

export interface DevEnvironment {
  /** Container ID or name */
  containerId?: string;
  /** Working directory */
  workingDirectory: string;
  /** Environment variables */
  envVars?: Record<string, string>;
  /** Available runtimes */
  runtimes: {
    node?: string;
    python?: string;
    go?: string;
    rust?: string;
  };
  /** Git status */
  gitStatus?: {
    branch: string;
    hasChanges: boolean;
    ahead: number;
    behind: number;
  };
  /** Resource limits */
  resources?: {
    cpuLimit?: string;
    memoryLimit?: string;
    diskLimit?: string;
  };
  executionTarget?: DevExecutionTarget;
  permissionProfile?: DevPermissionProfile;
  clientPlatform?: DevClientPlatform;
}

export type DevExecutionTarget = 'cloud' | 'local_project';
export type DevPermissionProfile = 'default' | 'full';
export type DevClientPlatform = 'web' | 'desktop' | 'mobile';

export interface DevSession {
  id: string;
  chatSessionId: string;
  status: DevSessionStatus;
  environment: DevEnvironment;
  /** Current executing action */
  currentAction?: DevAction;
  /** Recent actions history */
  actionHistory: DevAction[];
  /** Error message if status is 'error' */
  errorMessage?: string;
  /** Session creation time */
  createdAt: string;
  /** Last activity time */
  lastActivityAt: string;
  /** Session will be terminated after this time if idle */
  expiresAt?: string;
}

export interface DevSessionSummary {
  id: string;
  chatSessionId: string;
  status: DevSessionStatus;
  workingDirectory: string;
  executionTarget?: DevExecutionTarget;
  permissionProfile?: DevPermissionProfile;
  clientPlatform?: DevClientPlatform;
  gitBranch?: string;
  lastActivityAt: string;
}

// =============================================================================
// ACTION TYPES
// =============================================================================

export interface DevAction {
  id: string;
  type: DevActionType;
  params: Record<string, any>;
  status: 'pending' | 'executing' | 'completed' | 'failed' | 'cancelled';
  /** Command output (stdout) */
  output?: string;
  /** Error output (stderr) */
  errorOutput?: string;
  /** Exit code for commands */
  exitCode?: number;
  /** Result data (for file operations, etc.) */
  result?: any;
  error?: string;
  startedAt?: string;
  completedAt?: string;
  durationMs?: number;
}

export interface RunCommandAction {
  type: 'run_command';
  params: {
    command: string;
    cwd?: string;
    timeout?: number;
    env?: Record<string, string>;
  };
}

export interface TaskHandoffPayload {
  task_id: string;
  task_type?: string;
  summary: string;
  status: string;
  lane: string;
  business_profile_id?: string;
}

export interface WriteFileAction {
  type: 'write_file';
  params: {
    path: string;
    content: string;
    createDirs?: boolean;
  };
}

export interface ReadFileAction {
  type: 'read_file';
  params: {
    path: string;
    encoding?: string;
    maxSize?: number;
  };
}

export interface EditFileAction {
  type: 'edit_file';
  params: {
    path: string;
    edits: Array<{
      oldText: string;
      newText: string;
      replaceAll?: boolean;
    }>;
  };
}

export interface ListFilesAction {
  type: 'list_files';
  params: {
    path: string;
    recursive?: boolean;
    pattern?: string;
    maxDepth?: number;
  };
}

export interface SearchFilesAction {
  type: 'search_files';
  params: {
    pattern: string;
    path?: string;
    include?: string;
    exclude?: string;
    maxResults?: number;
  };
}

// =============================================================================
// FILE SYSTEM TYPES
// =============================================================================

export interface FileInfo {
  name: string;
  path: string;
  type: FileType;
  size?: number;
  modifiedAt?: string;
  permissions?: string;
  isHidden?: boolean;
}

export interface FileContent {
  path: string;
  content: string;
  encoding: string;
  size: number;
  language?: string;
  lineCount?: number;
}

export interface FileSearchResult {
  path: string;
  line: number;
  column: number;
  match: string;
  context: string;
}

// =============================================================================
// STREAMING TYPES
// =============================================================================

export type DevStreamEventType =
  | 'session_created'
  | 'session_ready'
  | 'action_start'
  | 'action_output'
  | 'action_error'
  | 'action_complete'
  | 'file_changed'
  | 'environment_update'
  | 'error'
  | 'session_terminated';

export interface DevStreamEvent {
  type: DevStreamEventType;
  sessionId: string;
  data: {
    action?: DevAction;
    output?: string;
    error?: string;
    file?: FileInfo;
    environment?: Partial<DevEnvironment>;
  };
  timestamp: string;
}

// =============================================================================
// API REQUEST/RESPONSE TYPES
// =============================================================================

export interface CreateDevSessionRequest {
  chatSessionId: string;
  /** Working directory (defaults to /workspace) */
  workingDirectory?: string;
  executionTarget?: DevExecutionTarget;
  permissionProfile?: DevPermissionProfile;
  workspacePath?: string;
  clientPlatform?: DevClientPlatform;
  /** Docker image to use */
  image?: string;
  /** Environment variables */
  envVars?: Record<string, string>;
  /** Mount points */
  mounts?: Array<{
    source: string;
    target: string;
    readOnly?: boolean;
  }>;
}

export interface CreateDevSessionResponse {
  session: DevSession;
}

export interface ExecuteDevActionRequest {
  sessionId: string;
  action: {
    type: DevActionType;
    params: Record<string, any>;
  };
}

export interface ExecuteDevActionResponse {
  actionId: string;
  status: 'queued' | 'executing';
}

// =============================================================================
// HOOK TYPES
// =============================================================================

export interface UseDevSessionOptions {
  chatSessionId: string;
  authToken?: string;
  autoConnect?: boolean;
  onOutput?: (output: string, actionId: string) => void;
  onActionComplete?: (action: DevAction) => void;
  onFileChanged?: (file: FileInfo) => void;
  onError?: (error: string) => void;
}

export interface UseDevSessionReturn {
  // State
  session: DevSession | null;
  isConnected: boolean;
  isLoading: boolean;
  isExecuting: boolean;
  currentOutput: string;
  error: string | null;
  errorDetail: DevWorkerErrorDetail | null;
  capabilities: DevCapabilities | null;
  
  // Actions
  createSession: (options?: Partial<CreateDevSessionRequest>) => Promise<DevSession>;
  refreshCapabilities: () => Promise<DevCapabilities | null>;
  runCommand: (command: string, options?: { cwd?: string; timeout?: number }) => Promise<DevAction>;
  sendTaskHandoff: (payload: TaskHandoffPayload) => Promise<DevAction>;
  writeFile: (path: string, content: string) => Promise<void>;
  readFile: (path: string) => Promise<string>;
  editFile: (path: string, edits: EditFileAction['params']['edits']) => Promise<void>;
  deleteFile: (path: string) => Promise<void>;
  listFiles: (path: string, options?: { recursive?: boolean }) => Promise<FileInfo[]>;
  searchFiles: (pattern: string, options?: { path?: string }) => Promise<FileSearchResult[]>;
  cancelAction: (actionId: string) => Promise<void>;
  terminateSession: () => Promise<void>;
}

export type DevWorkerAvailabilityState = 'ready' | 'degraded' | 'offline';

export interface DevWorkerErrorDetail {
  message: string;
  errorCode?: string;
  retryable?: boolean;
  availabilityState?: DevWorkerAvailabilityState;
  upstreamStatus?: number;
  upstreamDetail?: string;
}

export interface DevCapabilities {
  enabled: boolean;
  streaming: boolean;
  files: boolean;
  search: boolean;
  executionTargetsSupported?: DevExecutionTarget[];
  permissionProfilesSupported?: DevPermissionProfile[];
  platformLocalExecutionAllowed?: boolean;
  supportedActions: string[];
  upstreamHealthy?: boolean;
  reason?: string | null;
  requiredConfig?: string[];
  defaults?: {
    agent?: string;
    agentMode?: string;
    permissionMode?: string;
    model?: string;
  };
  agents?: string[];
  availabilityState?: DevWorkerAvailabilityState;
  errorCode?: string;
  errorMessage?: string;
  retryable?: boolean;
  lastCheckedAt?: string;
}

// =============================================================================
// COMPONENT PROP TYPES
// =============================================================================

export interface TerminalOutputProps {
  output: string;
  isRunning?: boolean;
  onClear?: () => void;
  maxHeight?: number;
}

export interface FileBrowserProps {
  files: FileInfo[];
  currentPath: string;
  onNavigate: (path: string) => void;
  onFileSelect: (file: FileInfo) => void;
  onFileCreate?: (path: string, type: FileType) => void;
  onFileDelete?: (path: string) => void;
  isLoading?: boolean;
}

export interface CodeEditorProps {
  file: FileContent | null;
  onChange?: (content: string) => void;
  onSave?: (content: string) => void;
  readOnly?: boolean;
  language?: string;
}

export interface DevActionLogProps {
  actions: DevAction[];
  currentAction?: DevAction;
  onActionClick?: (action: DevAction) => void;
  maxHeight?: number;
}

export interface DevEnvironmentInfoProps {
  environment: DevEnvironment;
  compact?: boolean;
}
