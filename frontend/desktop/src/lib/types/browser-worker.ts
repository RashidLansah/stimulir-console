/**
 * Browser Worker Type Definitions
 * Types for durable browser sessions with persistent context
 */

// =============================================================================
// ENUMS
// =============================================================================

export type BrowserSessionStatus = 
  | 'initializing'
  | 'ready'
  | 'navigating'
  | 'executing'
  | 'waiting'
  | 'error'
  | 'closed';

export type BrowserActionType =
  | 'navigate'
  | 'click'
  | 'type'
  | 'scroll'
  | 'screenshot'
  | 'extract'
  | 'wait'
  | 'evaluate'
  | 'fill_form'
  | 'select'
  | 'hover';

// =============================================================================
// SESSION TYPES
// =============================================================================

export interface BrowserContext {
  /** Currently loaded URL */
  currentUrl?: string;
  /** Page title */
  pageTitle?: string;
  /** Cookies for authenticated sessions */
  cookies?: Array<{
    name: string;
    value: string;
    domain: string;
    path?: string;
    expires?: number;
    secure?: boolean;
    httpOnly?: boolean;
  }>;
  /** Local storage data */
  localStorage?: Record<string, string>;
  /** Session storage data */
  sessionStorage?: Record<string, string>;
  /** Authenticated domains */
  authenticatedDomains?: string[];
  /** User agent string */
  userAgent?: string;
  /** Viewport size */
  viewport?: {
    width: number;
    height: number;
  };
}

export interface BrowserSession {
  id: string;
  chatSessionId: string;
  workerId?: string;
  status: BrowserSessionStatus;
  context: BrowserContext;
  /** Last screenshot (base64) */
  screenshot?: string;
  /** Screenshot timestamp */
  screenshotAt?: string;
  /** Currently executing action */
  currentAction?: BrowserAction;
  /** Error message if status is 'error' */
  errorMessage?: string;
  /** Session creation time */
  createdAt: string;
  /** Last activity time */
  lastActivityAt: string;
  /** Session will be closed after this time if idle */
  expiresAt?: string;
}

export interface BrowserSessionSummary {
  id: string;
  chatSessionId: string;
  status: BrowserSessionStatus;
  currentUrl?: string;
  pageTitle?: string;
  authenticatedDomains: string[];
  lastActivityAt: string;
}

// =============================================================================
// ACTION TYPES
// =============================================================================

export interface BrowserAction {
  id: string;
  type: BrowserActionType;
  params: Record<string, any>;
  status: 'pending' | 'executing' | 'completed' | 'failed';
  result?: any;
  error?: string;
  startedAt?: string;
  completedAt?: string;
  durationMs?: number;
}

export interface NavigateAction {
  type: 'navigate';
  params: {
    url: string;
    waitUntil?: 'load' | 'domcontentloaded' | 'networkidle';
  };
}

export interface ClickAction {
  type: 'click';
  params: {
    selector: string;
    button?: 'left' | 'right' | 'middle';
    clickCount?: number;
  };
}

export interface TypeAction {
  type: 'type';
  params: {
    selector: string;
    text: string;
    delay?: number;
  };
}

export interface ExtractAction {
  type: 'extract';
  params: {
    selector?: string;
    extractType: 'text' | 'html' | 'attribute' | 'table' | 'links';
    attribute?: string;
  };
}

export interface ScreenshotAction {
  type: 'screenshot';
  params: {
    fullPage?: boolean;
    selector?: string;
  };
}

// =============================================================================
// STREAMING TYPES
// =============================================================================

export type BrowserStreamEventType =
  | 'session_created'
  | 'session_ready'
  | 'action_start'
  | 'action_progress'
  | 'action_complete'
  | 'navigation_start'
  | 'navigation_complete'
  | 'screenshot_update'
  | 'context_update'
  | 'error'
  | 'session_closed';

export interface BrowserStreamEvent {
  type: BrowserStreamEventType;
  sessionId: string;
  data: {
    action?: BrowserAction;
    screenshot?: string;
    context?: Partial<BrowserContext>;
    error?: string;
    progress?: {
      message: string;
      percent?: number;
    };
  };
  timestamp: string;
}

// =============================================================================
// API REQUEST/RESPONSE TYPES
// =============================================================================

export interface CreateBrowserSessionRequest {
  chatSessionId: string;
  /** Initial URL to navigate to */
  initialUrl?: string;
  /** Restore context from a previous session */
  restoreFromSessionId?: string;
  /** Use authenticated context for these domains */
  withAuthDomains?: string[];
}

export interface CreateBrowserSessionResponse {
  session: BrowserSession;
  workerId: string;
}

export interface ExecuteBrowserActionRequest {
  sessionId: string;
  action: {
    type: BrowserActionType;
    params: Record<string, any>;
  };
}

export interface ExecuteBrowserActionResponse {
  actionId: string;
  status: 'queued' | 'executing';
}

export interface SaveBrowserContextRequest {
  sessionId: string;
  /** Name for the saved context (for later restoration) */
  name?: string;
}

export interface SaveBrowserContextResponse {
  success: boolean;
  contextId: string;
}

// =============================================================================
// HOOK TYPES
// =============================================================================

export interface UseBrowserSessionOptions {
  chatSessionId: string;
  autoConnect?: boolean;
  onScreenshot?: (screenshot: string) => void;
  onContextChange?: (context: BrowserContext) => void;
  onActionComplete?: (action: BrowserAction) => void;
  onError?: (error: string) => void;
}

export interface UseBrowserSessionReturn {
  // State
  session: BrowserSession | null;
  isConnected: boolean;
  isLoading: boolean;
  isExecuting: boolean;
  screenshot: string | null;
  error: string | null;
  
  // Actions
  createSession: (options?: Partial<CreateBrowserSessionRequest>) => Promise<BrowserSession>;
  executeAction: (type: BrowserActionType, params: Record<string, any>) => Promise<BrowserAction>;
  navigate: (url: string) => Promise<void>;
  click: (selector: string) => Promise<void>;
  type: (selector: string, text: string) => Promise<void>;
  extract: (selector?: string, extractType?: string) => Promise<any>;
  takeScreenshot: (fullPage?: boolean) => Promise<string>;
  saveContext: (name?: string) => Promise<string>;
  closeSession: () => Promise<void>;
}

// =============================================================================
// COMPONENT PROP TYPES
// =============================================================================

export interface BrowserPreviewProps {
  session: BrowserSession | null;
  screenshot?: string;
  isLoading?: boolean;
  onNavigate?: (url: string) => void;
  onRefresh?: () => void;
  showUrlBar?: boolean;
  showControls?: boolean;
}

export interface BrowserActionLogProps {
  actions: BrowserAction[];
  currentAction?: BrowserAction;
  maxHeight?: number;
}

export interface BrowserContextIndicatorProps {
  context: BrowserContext;
  compact?: boolean;
}
