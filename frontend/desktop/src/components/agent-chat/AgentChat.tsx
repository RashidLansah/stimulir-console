/**
 * AgentChat Component
 * Clean, modern chat interface inspired by Claude/ChatGPT
 */

import React, { useState, useEffect, useMemo, useRef, useCallback } from 'react';
import { cn } from '@/lib/utils';
import {
  X,
  Maximize2,
  Minimize2,
  Plus,
  Trash2,
  MessageCircle,
  Globe,
  Code,
  Sparkles,
  ChevronDown,
  RefreshCw,
  Send,
  Paperclip,
  TrendingUp,
  Users,
  FileText,
  Search,
  Zap,
  PanelLeftClose,
  PanelLeft,
  Image,
  Link,
  Upload,
  Target,
  BookOpen,
  Package,
  Eye,
  EyeOff,
} from 'lucide-react';
import { useAgentChat } from '@/lib/hooks/useAgentChat';
import { ChatMessage } from './ChatMessage';
import { SuggestedPrompts } from './SuggestedPrompts';
import type { AgentMode, ChatSessionSummary, ChatAttachment, PlatformModelMode } from '@/lib/types/agent-chat';
import { useToast } from '@/components/ui/toaster';
import { useAppDialog } from '@/components/ui/app-dialog';
import { AttachmentSelector, AttachmentChip } from './AttachmentSelector';
import { ActionProposalCard } from './ActionProposalCard';
import { AutoModeActionCard } from './AutoModeActionCard';
import { BrowserViewPopover } from './BrowserViewPopover';
import { AgentPingChatPanel } from './AgentPingChatPanel';
import { ExtAppCardHost } from './ExtAppCardHost';
import { useLocation } from 'react-router-dom';
import { readOverlayState, writeOverlayState } from '@/lib/ui/popover-continuity';
import { useBusiness } from '@/lib/business-context';
import { useContextStudioStore } from '@/lib/stores/context-studio-store';

interface AgentChatProps {
  isOpen?: boolean;
  onClose?: () => void;
  initialMode?: AgentMode;
  embedded?: boolean;
  context?: {
    leadId?: string;
    signalId?: string;
    playbookId?: string;
    topicId?: string;
    url?: string;
  };
}

const MODE_CONFIG = {
  chat: {
    icon: MessageCircle,
    label: 'Chat',
    color: 'purple',
    description: 'General conversation',
    disabled: false,
  },
  browser: {
    icon: Globe,
    label: 'Browser',
    color: 'blue',
    description: 'Web automation & research',
    disabled: false,
  },
  code: {
    icon: Code,
    label: 'Code',
    color: 'green',
    description: 'Write & run code',
    disabled: false,
  },
  auto: {
    icon: Sparkles,
    label: 'Auto',
    color: 'amber',
    description: 'AI chooses best approach',
    disabled: true,
    tag: 'Unavailable',
  },
  channels: {
    icon: MessageCircle,
    label: 'Channels',
    color: 'teal',
    description: 'External channel inbox',
    disabled: false,
  },
};

// Model configuration for HybrIE AI models
const MODEL_CONFIG = {
  'kimi-k2.5': {
    label: 'Kimi K2.5',
    description: 'Default',
    color: 'blue',
  },
  'minimax-m2.1': {
    label: 'MiniMax M2.1',
    description: 'Fallback (fast)',
    color: 'emerald',
  },
  'kimi-k2': {
    label: 'Kimi K2',
    description: 'Alias for K2.5',
    color: 'blue',
  },
  'glm-4.7': {
    label: 'GLM 4.7',
    description: 'Alternative reasoning',
    color: 'violet',
  },
};

type ModelKey = keyof typeof MODEL_CONFIG;

/** Resolve current ops domain from the URL path or localStorage fallback. */
function resolveOpsDomain(): 'finance' | 'growth' | 'engineering' {
  try {
    const pathname = String(window.location?.pathname || '');
    const fromPath = pathname.match(/^\/(?:ops|mobile)\/(finance|engineering|growth)(?:\/|$)/)?.[1];
    if (fromPath === 'finance' || fromPath === 'engineering' || fromPath === 'growth') {
      return fromPath;
    }
    const fromStorage = String(localStorage.getItem('stimulir_last_ops_domain') || '').trim();
    if (fromStorage === 'finance' || fromStorage === 'engineering' || fromStorage === 'growth') {
      return fromStorage;
    }
  } catch {
    // ignore
  }
  return 'finance';
}

export function AgentChat({
  isOpen = true,
  onClose,
  initialMode = 'chat',
  embedded = false,
  context,
}: AgentChatProps) {
  const location = useLocation();
  const [mode, setMode] = useState<AgentMode>(initialMode);
  const [showSidebar, setShowSidebar] = useState(false);
  const [sessions, setSessions] = useState<ChatSessionSummary[]>([]);
  const [isMaximized, setIsMaximized] = useState(false);
  const [message, setMessage] = useState('');
  const [showModeMenu, setShowModeMenu] = useState(false);
  const [showModelMenu, setShowModelMenu] = useState(false);
  const [showPlusMenu, setShowPlusMenu] = useState(false);
  const [attachments, setAttachments] = useState<ChatAttachment[]>([]);
  const [attachmentSelectorType, setAttachmentSelectorType] = useState<'lead' | 'signal' | 'playbook' | 'artifact' | null>(null);
  const [showBrowserPopover, setShowBrowserPopover] = useState(false);
  const browserPopoverContinuityKey = useMemo(
    () => `stimulir:popover:agent_chat_browser_view:v1:${embedded ? 'embedded' : 'panel'}:${location.pathname}`,
    [embedded, location.pathname]
  );
  const hasRestoredBrowserPopoverRef = useRef(false);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const browserEyeButtonRef = useRef<HTMLButtonElement>(null);
  const { addToast } = useToast();
  const { confirm } = useAppDialog();

  const { emptyStatePrompts = [] } = useBusiness();
  const platformModelMode = useContextStudioStore((s) => s.platformModelMode);
  const setPlatformModelMode = useContextStudioStore((s) => s.setPlatformModelMode);
  const platformModelModeOptions = useMemo<Array<{ value: PlatformModelMode; label: string; description: string }>>(() => [
    { value: 'llm_direct', label: 'LLM direct', description: 'Use the base model without D2L adapters.' },
    { value: 'd2l_only', label: 'D2L only', description: 'Select a D2L adapter and stay on that path.' },
    { value: 'd2l_chain', label: 'D2L chain', description: 'Run D2L context internalization before the final model.' },
  ], []);

  // Resolve opsDomain from the current route
  const opsDomain = useMemo(() => resolveOpsDomain(), [location.pathname]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const persisted = readOverlayState<{ is_open?: boolean }>(browserPopoverContinuityKey);
    if (persisted) {
      setShowBrowserPopover(Boolean(persisted.is_open));
    }
    hasRestoredBrowserPopoverRef.current = true;
  }, [browserPopoverContinuityKey]);

  useEffect(() => {
    if (!hasRestoredBrowserPopoverRef.current) return;
    writeOverlayState(browserPopoverContinuityKey, {
      is_open: showBrowserPopover,
    });
  }, [browserPopoverContinuityKey, showBrowserPopover]);

  const {
    session,
    messages,
    isConnected,
    isLoading,
    isStreaming,
    error,
    pendingActions,
    extAppCards,
    // Auto mode state
    autoModeAction,
    autoExecuteEnabled,
    lastIntentType,
    isAutoExecuting,
    autoExecutionId,
    // Browser mode state
    isBrowserExecuting,
    browserExecutionId,
    browserVncUrl,
    browserVncInfo,
    // Actions
    sendMessage,
    createSession,
    switchMode,
    clearMessages,
    retryLastMessage,
    cancelStreaming,
    executeAction,
    dismissAction,
    // Auto mode actions
    executeAutoModeAction,
    cancelAutoModeAction,
    toggleAutoExecute,
    clearAutoModeAction,
    // Code mode state
    isCodeExecuting,
    selectedModel: hookSelectedModel,
    setSelectedModel: setHookSelectedModel,
    // Session management
    loadSession,
    listSessions,
    deleteSession,
  } = useAgentChat({
    mode,
    autoConnect: true,
    platformModelMode,
    onError: (err) => addToast(err, 'error'),
  });

  // Load sessions list and optionally restore most recent
  const loadSessionsList = async (autoLoadRecent: boolean = false) => {
    const list = await listSessions();
    setSessions(list);
    return list;
  };

  // Auto-restore most recent session on initial mount
  useEffect(() => {
    const initializeChat = async () => {
      const list = await listSessions();
      setSessions(list);

      // Auto-load the most recent session if exists
      if (list.length > 0) {
        const mostRecent = list[0]; // Sessions are ordered newest first
        await loadSession(mostRecent.id);
        setMode(mostRecent.mode);
      }
    };

    initializeChat();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, extAppCards]);

  // Auto-resize textarea
  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
      textareaRef.current.style.height = `${Math.min(textareaRef.current.scrollHeight, 200)}px`;
    }
  }, [message]);

  const handleSend = async () => {
    if (mode === 'channels') return;
    if ((!message.trim() && attachments.length === 0) || isLoading) return;
    const content = message;
    const currentAttachments = attachments.length > 0 ? [...attachments] : undefined;
    setMessage('');
    setAttachments([]);
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
    }
    await sendMessage(content, currentAttachments);
    // Refresh sessions list after sending (to update history with new title)
    setTimeout(() => loadSessionsList(), 1500);
  };

  const handleWidgetPrompt = useCallback((prompt: string) => {
    const next = String(prompt || '').trim();
    if (!next) return;
    void sendMessage(next, []);
  }, [sendMessage]);

  const handleAddAttachment = (attachment: ChatAttachment) => {
    // Don't add duplicates
    if (attachments.some(a => a.id === attachment.id && a.type === attachment.type)) {
      addToast('Already attached', 'info');
      return;
    }
    setAttachments(prev => [...prev, attachment]);
  };

  const handleRemoveAttachment = (attachmentId: string) => {
    setAttachments(prev => prev.filter(a => a.id !== attachmentId));
  };

  const readAsDataUrl = (file: File): Promise<string> =>
    new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ''));
      reader.onerror = () => reject(new Error(`Failed to read file: ${file.name}`));
      reader.readAsDataURL(file);
    });

  const handleFilesPicked = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    const maxBytes = 12 * 1024 * 1024;
    const picked = Array.from(files).slice(0, 5);

    for (const file of picked) {
      if (file.size > maxBytes) {
        addToast(`${file.name} is too large (max 12MB).`, 'warning');
        continue;
      }
      try {
        const dataUrl = await readAsDataUrl(file);
        const isImage = (file.type || '').startsWith('image/');
        const attachment: ChatAttachment = {
          id: `local-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
          type: isImage ? 'image' : 'file',
          name: file.name,
          size: file.size,
          mimeType: file.type || undefined,
          content: dataUrl,
          metadata: {
            source: 'local_upload',
          },
        };
        handleAddAttachment(attachment);
      } catch (err: any) {
        addToast(err?.message || `Failed to attach ${file.name}`, 'error');
      }
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const handleModeChange = async (newMode: AgentMode) => {
    setMode(newMode);
    setShowModeMenu(false);
    if (newMode !== 'channels' && session) {
      await switchMode(newMode);
    }
  };

  const handleNewSession = async () => {
    await createSession(mode, context);
    loadSessionsList();
  };

  const handleSelectSession = async (sessionId: string) => {
    await loadSession(sessionId);
    setShowSidebar(false);
  };

  const handleDeleteSession = async (sessionId: string) => {
    const shouldDelete = await confirm({
      title: 'Delete Conversation',
      message: 'Delete this conversation?',
      confirmText: 'Delete',
      destructive: true,
    });
    if (!shouldDelete) return;
    await deleteSession(sessionId);
    loadSessionsList();
  };

  const handleQuickAction = (prompt: string) => {
    setMessage(prompt);
    textareaRef.current?.focus();
  };

  // SuggestedPrompts handlers
  const handleSelectPrompt = useCallback((prompt: string) => {
    setMessage(prompt);
    textareaRef.current?.focus();
  }, []);

  if (!isOpen && !embedded) return null;

  const currentMode = MODE_CONFIG[mode];
  const ModeIcon = currentMode.icon;

  // Whether to show SuggestedPrompts (chat mode only, no messages)
  const showSuggestedPrompts = mode === 'chat' && messages.length === 0;

  const renderPlatformModelToggle = (className?: string) => (
    <div className={cn('inline-flex items-center gap-2', className)}>
      <span className="text-[11px] text-muted-foreground/80">Platform model</span>
      <div
        className="inline-flex items-stretch rounded-full border border-border bg-card p-0.5 shadow-sm"
        role="group"
        aria-label="Platform model"
      >
        {platformModelModeOptions.map((option) => {
          const active = platformModelMode === option.value;
          return (
            <button
              key={option.value}
              type="button"
              aria-pressed={active}
              title={option.description}
              onClick={() => setPlatformModelMode(option.value)}
              className={cn(
                'min-w-[104px] rounded-full px-3 py-1.5 text-[11px] font-semibold transition-colors',
                active
                  ? 'bg-secondary text-foreground shadow-sm'
                  : 'text-muted-foreground hover:bg-secondary/70 hover:text-foreground'
              )}
            >
              {option.label}
            </button>
          );
        })}
      </div>
    </div>
  );

  // Empty state - centered design like Claude/ChatGPT
  const emptyState = mode === 'channels' ? (
    <div className="flex-1 flex flex-col p-4">
      <AgentPingChatPanel />
    </div>
  ) : (
    <div className="flex-1 flex flex-col items-center justify-center px-4">
      <div className="w-full max-w-2xl mx-auto text-center">
        {/* Greeting */}
        <h1 className="text-2xl font-medium text-foreground mb-4">
          What can I help you with?
        </h1>

        <div className="mb-6 flex justify-center">
          {renderPlatformModelToggle()}
        </div>

        {/* Input Box */}
        <div className="relative mb-6">
          <div className="relative bg-card border border-border rounded-2xl shadow-sm focus-within:border-primary/50 focus-within:ring-2 focus-within:ring-primary/20 transition-all">
            {/* Attachment chips */}
            {attachments.length > 0 && (
              <div className="flex flex-wrap gap-2 px-4 pt-3">
                {attachments.map((attachment) => (
                  <AttachmentChip
                    key={`${attachment.type}-${attachment.id}`}
                    attachment={attachment}
                    onRemove={() => handleRemoveAttachment(attachment.id)}
                  />
                ))}
              </div>
            )}
            <textarea
              ref={textareaRef}
              value={message}
              onChange={(e) => setMessage(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder={attachments.length > 0 ? "Ask about the attached context..." : "Ask anything..."}
              rows={1}
              className={cn(
                "w-full px-4 py-4 bg-transparent text-base resize-none",
                attachments.length > 0 ? "rounded-none" : "rounded-t-2xl",
                "focus:outline-none",
                "placeholder:text-muted-foreground/60",
                "max-h-48"
              )}
            />

            {/* Bottom toolbar inside input */}
            <div className="flex items-center justify-between px-3 pb-3">
              {/* Left: Plus button */}
              <button
                onClick={() => setShowPlusMenu(!showPlusMenu)}
                className={cn(
                  "flex items-center justify-center w-8 h-8 rounded-lg border transition-colors",
                  showPlusMenu
                    ? "bg-secondary border-border text-foreground"
                    : "border-border/50 text-muted-foreground hover:text-foreground hover:bg-secondary hover:border-border"
                )}
                title="Add content"
              >
                <Plus className="w-4 h-4" />
              </button>

              {/* Right: Mode selector + Send */}
              <div className="flex items-center gap-2">
                {/* Mode dropdown trigger */}
                <button
                  onClick={() => setShowModeMenu(!showModeMenu)}
                  className={cn(
                    "flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-sm font-medium transition-colors border",
                    currentMode.color === 'purple' && "text-purple-600 dark:text-purple-400 border-purple-200 dark:border-purple-800 bg-purple-50 dark:bg-purple-900/20",
                    currentMode.color === 'blue' && "text-blue-600 dark:text-blue-400 border-blue-200 dark:border-blue-800 bg-blue-50 dark:bg-blue-900/20",
                    currentMode.color === 'green' && "text-green-600 dark:text-green-400 border-green-200 dark:border-green-800 bg-green-50 dark:bg-green-900/20",
                    currentMode.color === 'amber' && "text-amber-600 dark:text-amber-400 border-amber-200 dark:border-amber-800 bg-amber-50 dark:bg-amber-900/20",
                    currentMode.color === 'teal' && "text-teal-600 dark:text-teal-400 border-teal-200 dark:border-teal-800 bg-teal-50 dark:bg-teal-900/20"
                  )}
                >
                  <ModeIcon className="w-4 h-4" />
                  <span>{currentMode.label}</span>
                  <ChevronDown className="w-3.5 h-3.5 opacity-60" />
                </button>

                {/* Send button */}
                <button
                  onClick={handleSend}
                  disabled={(!message.trim() && attachments.length === 0) || isLoading}
                  className={cn(
                    "flex items-center justify-center w-8 h-8 rounded-lg transition-all",
                    (message.trim() || attachments.length > 0)
                      ? "bg-primary text-primary-foreground hover:bg-primary/90"
                      : "bg-secondary text-muted-foreground"
                  )}
                >
                  <Send className="w-4 h-4" />
                </button>
              </div>
            </div>
          </div>

          {/* Plus dropdown menu - OUTSIDE the input box */}
          {showPlusMenu && (
            <>
              <div className="fixed inset-0 z-40" onClick={() => setShowPlusMenu(false)} />
              <div className="absolute left-3 bottom-16 bg-card border border-border rounded-xl shadow-2xl z-50 min-w-52">
                <div className="py-1">
                  <PlusMenuItem icon={Upload} label="Upload file" onClick={() => { fileInputRef.current?.click(); setShowPlusMenu(false); }} />
                  <PlusMenuItem icon={Image} label="Add image" onClick={() => { fileInputRef.current?.click(); setShowPlusMenu(false); }} />
                  <PlusMenuItem icon={Link} label="Add URL" onClick={() => { setShowPlusMenu(false); addToast('URL attachment coming soon', 'info'); }} />
                  <div className="h-px bg-border my-1" />
                  <PlusMenuItem icon={Users} label="Attach lead" onClick={() => { setShowPlusMenu(false); setAttachmentSelectorType('lead'); }} />
                  <PlusMenuItem icon={Target} label="Attach signal" onClick={() => { setShowPlusMenu(false); setAttachmentSelectorType('signal'); }} />
                  <PlusMenuItem icon={BookOpen} label="Attach playbook" onClick={() => { setShowPlusMenu(false); setAttachmentSelectorType('playbook'); }} />
                  <PlusMenuItem icon={Package} label="Attach artifact" onClick={() => { setShowPlusMenu(false); setAttachmentSelectorType('artifact'); }} />
                </div>
              </div>
            </>
          )}

          {/* Mode dropdown menu - OUTSIDE the input box */}
          {showModeMenu && (
            <>
              <div className="fixed inset-0 z-40" onClick={() => setShowModeMenu(false)} />
              <div className="absolute right-3 bottom-16 bg-card border border-border rounded-xl shadow-2xl z-50 min-w-48">
                {(Object.entries(MODE_CONFIG) as [AgentMode, typeof MODE_CONFIG.chat & { disabled?: boolean; tag?: string }][]).map(([key, config]) => {
                  const Icon = config.icon;
                  const isDisabled = config.disabled;
                  return (
                    <button
                      key={key}
                      onClick={() => !isDisabled && handleModeChange(key)}
                      disabled={isDisabled}
                      className={cn(
                        "w-full flex items-center gap-2.5 px-3 py-2.5 text-sm transition-colors first:rounded-t-xl last:rounded-b-xl",
                        isDisabled
                          ? "opacity-50 cursor-not-allowed"
                          : "hover:bg-secondary",
                        mode === key && !isDisabled && "bg-secondary"
                      )}
                    >
                      <Icon className={cn(
                        "w-4 h-4",
                        config.color === 'purple' && "text-purple-500",
                        config.color === 'blue' && "text-blue-500",
                        config.color === 'green' && "text-green-500",
                        config.color === 'amber' && "text-amber-500",
                        config.color === 'teal' && "text-teal-500"
                      )} />
                      <div className="text-left flex-1">
                        <div className="font-medium flex items-center gap-2">
                          {config.label}
                          {config.tag && (
                            <span className="text-[10px] px-1.5 py-0.5 rounded bg-muted text-muted-foreground">
                              {config.tag}
                            </span>
                          )}
                        </div>
                        <div className="text-xs text-muted-foreground">{config.description}</div>
                      </div>
                    </button>
                  );
                })}
              </div>
            </>
          )}

        </div>

        {/* Suggested prompt chips for Chat mode */}
        {showSuggestedPrompts ? (
          <SuggestedPrompts
            prompts={emptyStatePrompts}
            hasMessages={messages.length > 0}
            onSelectPrompt={handleSelectPrompt}
            className="mb-2"
          />
        ) : (
          /* Quick suggestions for other modes (browser, code, auto) */
          <div className="grid grid-cols-2 gap-2 max-w-md mx-auto">
            {mode === 'browser' && (
              <>
                <QuickSuggestion icon={Search} label="Research competitors" onClick={() => handleQuickAction('Research competitor pricing and features')} />
                <QuickSuggestion icon={Users} label="Find contacts" onClick={() => handleQuickAction('Find contact info for decision makers at a company')} />
                <QuickSuggestion icon={Globe} label="Monitor website" onClick={() => handleQuickAction('Monitor a website for changes')} />
                <QuickSuggestion icon={FileText} label="Extract data" onClick={() => handleQuickAction('Extract data from a webpage')} />
              </>
            )}
            {mode === 'code' && (
              <>
                <QuickSuggestion icon={Code} label="Write code" onClick={() => handleQuickAction('Create a new React component')} />
                <QuickSuggestion icon={Zap} label="Fix errors" onClick={() => handleQuickAction('Fix TypeScript errors in my code')} />
                <QuickSuggestion icon={FileText} label="Write tests" onClick={() => handleQuickAction('Write unit tests for my components')} />
                <QuickSuggestion icon={Search} label="Code review" onClick={() => handleQuickAction('Review my code for improvements')} />
              </>
            )}
            {mode === 'auto' && (
              <>
                <QuickSuggestion icon={Sparkles} label="Help with task" onClick={() => handleQuickAction('Help me with a task')} />
                <QuickSuggestion icon={TrendingUp} label="Analyze data" onClick={() => handleQuickAction('Analyze this data for me')} />
                <QuickSuggestion icon={Search} label="Research topic" onClick={() => handleQuickAction('Research a topic for me')} />
                <QuickSuggestion icon={FileText} label="Create content" onClick={() => handleQuickAction('Help me create some content')} />
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );

  // Messages view
  const messagesView = mode === 'channels' ? (
    <div className="flex-1 flex flex-col p-4">
      <AgentPingChatPanel />
    </div>
  ) : (
    <div className="flex-1 flex flex-col min-h-0">
      {/* Messages */}
      <div className="flex-1 overflow-y-auto">
        <div className="max-w-3xl mx-auto">
          {messages.map((msg, idx) => (
            <React.Fragment key={msg.id}>
              <ChatMessage
                message={msg}
                isStreaming={isStreaming && idx === messages.length - 1 && msg.role === 'assistant'}
                onRetry={msg.status === 'error' ? retryLastMessage : undefined}
                onSendPrompt={handleWidgetPrompt}
                extAppCards={extAppCards}
              />
              {/* Ext-app cards now render inside ToolCallDisplay */}
            </React.Fragment>
          ))}

          {/* Auto Mode Action Proposal */}
          {mode === 'auto' && autoModeAction && (
            <div className="px-4 py-3">
              <AutoModeActionCard
                action={autoModeAction}
                autoExecuteEnabled={autoExecuteEnabled}
                autoExecuteDelay={3000}
                onApprove={async (action, autoExecuted) => {
                  const result = await executeAutoModeAction(action, autoExecuted);
                  if (result.success) {
                    addToast(
                      autoExecuted
                        ? `Auto-executed: ${action.title}`
                        : result.message || 'Action executed successfully',
                      'success'
                    );
                  } else {
                    addToast(result.error || 'Action failed', 'error');
                  }
                }}
                onCancel={(action) => cancelAutoModeAction(action)}
                onStopAutoExecute={() => toggleAutoExecute(false)}
                disabled={isLoading}
              />
            </div>
          )}

          {/* ext-app cards now render inline after the last assistant message above */}

          {/* Pending Actions (for non-auto modes) */}
          {mode !== 'auto' && pendingActions && pendingActions.length > 0 && (
            <div className="px-4 py-3 space-y-3">
              <div className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
                Proposed Actions
              </div>
              {pendingActions.map((action, idx) => (
                <ActionProposalCard
                  key={`${action.action_type}-${action.target_id || idx}`}
                  action={action}
                  onConfirm={async (a) => {
                    const result = await executeAction(a);
                    if (result.success) {
                      addToast(result.message || 'Action executed successfully', 'success');
                    } else {
                      addToast(result.error || 'Action failed', 'error');
                    }
                  }}
                  onCancel={() => dismissAction(action)}
                  disabled={isLoading}
                />
              ))}
            </div>
          )}

          <div ref={messagesEndRef} />
        </div>
      </div>

      {/* Error message */}
      {error && (
        <div className="max-w-3xl mx-auto px-4 mb-4">
          <div className="p-3 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 text-red-600 dark:text-red-400 rounded-lg text-sm">
            {error}
          </div>
        </div>
      )}

      {/* Input at bottom */}
      <div className="border-t border-border bg-background/95 backdrop-blur-sm">
        <div className="max-w-3xl mx-auto p-4 relative">
          <div className="relative bg-card border border-border rounded-2xl shadow-sm focus-within:border-primary/50 focus-within:ring-2 focus-within:ring-primary/20 transition-all">
            <textarea
              value={message}
              onChange={(e) => setMessage(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="Message..."
              disabled={isStreaming}
              rows={1}
              className={cn(
                "w-full px-4 py-3 bg-transparent text-sm resize-none rounded-t-2xl",
                "focus:outline-none",
                "placeholder:text-muted-foreground/60",
                "disabled:opacity-50",
                "max-h-48"
              )}
            />

            {/* Bottom toolbar */}
            <div className="flex items-center justify-between gap-3 px-3 pb-3">
              <div className="flex items-center gap-3">
                {/* Left: Plus button */}
                <button
                onClick={() => setShowPlusMenu(!showPlusMenu)}
                className={cn(
                  "flex items-center justify-center w-8 h-8 rounded-lg border transition-colors",
                  showPlusMenu
                    ? "bg-secondary border-border text-foreground"
                    : "border-border/50 text-muted-foreground hover:text-foreground hover:bg-secondary hover:border-border"
                )}
                title="Add content"
              >
                <Plus className="w-4 h-4" />
                </button>
                <div className="hidden lg:flex">
                  {renderPlatformModelToggle()}
                </div>
              </div>

              {/* Right: Model selector + Mode selector + Send */}
              <div className="flex items-center gap-2">
                {/* Model dropdown button - show for browser, code, and auto modes */}
                {(mode === 'browser' || mode === 'code' || mode === 'auto') && (
                  <button
                    onClick={() => setShowModelMenu(!showModelMenu)}
                    className={cn(
                      "flex items-center gap-1 px-2 py-1.5 rounded-lg text-xs font-medium transition-colors border",
                      MODEL_CONFIG[hookSelectedModel as ModelKey].color === 'emerald' && "text-emerald-600 dark:text-emerald-400 border-emerald-200 dark:border-emerald-800 bg-emerald-50 dark:bg-emerald-900/20",
                      MODEL_CONFIG[hookSelectedModel as ModelKey].color === 'blue' && "text-blue-600 dark:text-blue-400 border-blue-200 dark:border-blue-800 bg-blue-50 dark:bg-blue-900/20",
                      MODEL_CONFIG[hookSelectedModel as ModelKey].color === 'violet' && "text-violet-600 dark:text-violet-400 border-violet-200 dark:border-violet-800 bg-violet-50 dark:bg-violet-900/20"
                    )}
                    title="Select model"
                  >
                    <Zap className="w-3 h-3" />
                    <span className="hidden sm:inline">{MODEL_CONFIG[hookSelectedModel as ModelKey].label}</span>
                    <ChevronDown className="w-3 h-3 opacity-60" />
                  </button>
                )}

                {/* Mode dropdown button */}
                <button
                  onClick={() => setShowModeMenu(!showModeMenu)}
                  className={cn(
                    "flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium transition-colors border",
                    currentMode.color === 'purple' && "text-purple-600 dark:text-purple-400 border-purple-200 dark:border-purple-800 bg-purple-50 dark:bg-purple-900/20",
                    currentMode.color === 'blue' && "text-blue-600 dark:text-blue-400 border-blue-200 dark:border-blue-800 bg-blue-50 dark:bg-blue-900/20",
                    currentMode.color === 'green' && "text-green-600 dark:text-green-400 border-green-200 dark:border-green-800 bg-green-50 dark:bg-green-900/20",
                    currentMode.color === 'amber' && "text-amber-600 dark:text-amber-400 border-amber-200 dark:border-amber-800 bg-amber-50 dark:bg-amber-900/20"
                  )}
                >
                  <ModeIcon className="w-3.5 h-3.5" />
                  <span>{currentMode.label}</span>
                  <ChevronDown className="w-3 h-3 opacity-60" />
                </button>

                {isStreaming ? (
                  <button
                    onClick={cancelStreaming}
                    className="flex items-center justify-center w-8 h-8 bg-red-500 text-white rounded-lg hover:bg-red-600 transition-colors"
                  >
                    <X className="w-4 h-4" />
                  </button>
                ) : (
                  <button
                    onClick={handleSend}
                    disabled={!message.trim() || isLoading}
                    className={cn(
                      "flex items-center justify-center w-8 h-8 rounded-lg transition-all",
                      message.trim()
                        ? "bg-primary text-primary-foreground hover:bg-primary/90"
                        : "bg-secondary text-muted-foreground"
                    )}
                  >
                    <Send className="w-4 h-4" />
                  </button>
                )}
              </div>
            </div>
          </div>

          {/* Plus dropdown menu - OUTSIDE the input box */}
          {showPlusMenu && (
            <>
              <div className="fixed inset-0 z-40" onClick={() => setShowPlusMenu(false)} />
              <div className="absolute left-4 bottom-20 bg-card border border-border rounded-xl shadow-2xl z-50 min-w-52">
                <div className="py-1">
                  <PlusMenuItem icon={Upload} label="Upload file" onClick={() => { fileInputRef.current?.click(); setShowPlusMenu(false); }} />
                  <PlusMenuItem icon={Image} label="Add image" onClick={() => { fileInputRef.current?.click(); setShowPlusMenu(false); }} />
                  <PlusMenuItem icon={Link} label="Add URL" onClick={() => { setShowPlusMenu(false); addToast('URL attachment coming soon', 'info'); }} />
                  <div className="h-px bg-border my-1" />
                  <PlusMenuItem icon={Users} label="Attach lead" onClick={() => { setShowPlusMenu(false); setAttachmentSelectorType('lead'); }} />
                  <PlusMenuItem icon={Target} label="Attach signal" onClick={() => { setShowPlusMenu(false); setAttachmentSelectorType('signal'); }} />
                  <PlusMenuItem icon={BookOpen} label="Attach playbook" onClick={() => { setShowPlusMenu(false); setAttachmentSelectorType('playbook'); }} />
                  <PlusMenuItem icon={Package} label="Attach artifact" onClick={() => { setShowPlusMenu(false); setAttachmentSelectorType('artifact'); }} />
                </div>
              </div>
            </>
          )}

          {/* Mode dropdown menu - OUTSIDE the input box */}
          {showModeMenu && (
            <>
              <div className="fixed inset-0 z-40" onClick={() => setShowModeMenu(false)} />
              <div className="absolute right-4 bottom-20 bg-card border border-border rounded-xl shadow-2xl z-50 min-w-48">
                {(Object.entries(MODE_CONFIG) as [AgentMode, typeof MODE_CONFIG.chat & { disabled?: boolean; tag?: string }][]).map(([key, config]) => {
                  const Icon = config.icon;
                  const isDisabled = config.disabled;
                  return (
                    <button
                      key={key}
                      onClick={() => !isDisabled && handleModeChange(key)}
                      disabled={isDisabled}
                      className={cn(
                        "w-full flex items-center gap-2.5 px-3 py-2.5 text-sm transition-colors first:rounded-t-xl last:rounded-b-xl",
                        isDisabled
                          ? "opacity-50 cursor-not-allowed"
                          : "hover:bg-secondary",
                        mode === key && !isDisabled && "bg-secondary"
                      )}
                    >
                      <Icon className={cn(
                        "w-4 h-4",
                        config.color === 'purple' && "text-purple-500",
                        config.color === 'blue' && "text-blue-500",
                        config.color === 'green' && "text-green-500",
                        config.color === 'amber' && "text-amber-500"
                      )} />
                      <div className="text-left flex-1">
                        <div className="font-medium flex items-center gap-2">
                          {config.label}
                          {config.tag && (
                            <span className="text-[10px] px-1.5 py-0.5 rounded bg-muted text-muted-foreground">
                              {config.tag}
                            </span>
                          )}
                        </div>
                        <div className="text-xs text-muted-foreground">{config.description}</div>
                      </div>
                    </button>
                  );
                })}
              </div>
            </>
          )}

          {/* Model dropdown menu - OUTSIDE the input box */}
          {showModelMenu && (
            <>
              <div className="fixed inset-0 z-40" onClick={() => setShowModelMenu(false)} />
              <div className="absolute right-24 bottom-20 bg-card border border-border rounded-xl shadow-2xl z-50 min-w-44">
                <div className="px-3 py-2 border-b border-border">
                  <div className="text-xs font-medium text-muted-foreground">Select Model</div>
                </div>
                {(Object.entries(MODEL_CONFIG) as [ModelKey, typeof MODEL_CONFIG['minimax-m2.1']][]).map(([key, config]) => (
                  <button
                    key={key}
                    onClick={() => {
                      setHookSelectedModel(key);
                      setShowModelMenu(false);
                    }}
                    className={cn(
                      "w-full flex items-center gap-2.5 px-3 py-2.5 text-sm hover:bg-secondary transition-colors last:rounded-b-xl",
                      hookSelectedModel === key && "bg-secondary"
                    )}
                  >
                    <Zap className={cn(
                      "w-4 h-4",
                      config.color === 'emerald' && "text-emerald-500",
                      config.color === 'blue' && "text-blue-500",
                      config.color === 'violet' && "text-violet-500"
                    )} />
                    <div className="text-left">
                      <div className="font-medium">{config.label}</div>
                      <div className="text-xs text-muted-foreground">{config.description}</div>
                    </div>
                  </button>
                ))}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );

  const mainContent = (
    <div className="flex h-full bg-background overflow-hidden">
      {/* Sidebar */}
      {showSidebar && (
        <div className="w-60 border-r border-border flex flex-col bg-card/50">
          <div className="p-3 border-b border-border flex items-center justify-between">
            <span className="text-sm font-medium">History</span>
            <button
              onClick={() => setShowSidebar(false)}
              className="p-1 hover:bg-secondary rounded transition-colors text-muted-foreground"
            >
              <PanelLeftClose className="w-4 h-4" />
            </button>
          </div>
          <div className="p-2">
            <button
              onClick={handleNewSession}
              className="w-full flex items-center justify-center gap-1.5 px-3 py-2 border border-dashed border-border hover:border-primary/50 hover:bg-secondary/50 rounded-lg text-sm text-muted-foreground hover:text-foreground transition-colors"
            >
              <Plus className="w-4 h-4" />
              New chat
            </button>
          </div>
          <div className="flex-1 overflow-y-auto p-2 space-y-1">
            {sessions.length === 0 ? (
              <div className="text-center py-8 text-muted-foreground text-xs">
                No conversations yet
              </div>
            ) : (
              sessions.map((s) => {
                const sMode = MODE_CONFIG[s.mode];
                const SIcon = sMode.icon;
                return (
                  <div
                    key={s.id}
                    className={cn(
                      "group flex items-center gap-2 px-2 py-2 rounded-lg cursor-pointer transition-colors",
                      session?.id === s.id ? "bg-secondary" : "hover:bg-secondary/50"
                    )}
                    onClick={() => handleSelectSession(s.id)}
                  >
                    <SIcon className={cn(
                      "w-4 h-4 flex-shrink-0",
                      sMode.color === 'purple' && "text-purple-500",
                      sMode.color === 'blue' && "text-blue-500",
                      sMode.color === 'green' && "text-green-500",
                      sMode.color === 'amber' && "text-amber-500"
                    )} />
                    <span className="flex-1 text-sm truncate">
                      {s.title || 'New conversation'}
                    </span>
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        handleDeleteSession(s.id);
                      }}
                      className="opacity-0 group-hover:opacity-100 p-1 hover:bg-red-100 dark:hover:bg-red-900/30 text-red-500 rounded transition-all"
                    >
                      <Trash2 className="w-3 h-3" />
                    </button>
                  </div>
                );
              })
            )}
          </div>
        </div>
      )}

      {/* Main area */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Minimal header */}
        <div className="flex items-center justify-between px-3 py-2 border-b border-border">
          <div className="flex items-center gap-2">
            {!showSidebar && (
              <button
                onClick={() => setShowSidebar(true)}
                className="p-1.5 hover:bg-secondary rounded-md transition-colors text-muted-foreground hover:text-foreground"
                title="Show history"
              >
                <PanelLeft className="w-4 h-4" />
              </button>
            )}
            <button
              onClick={handleNewSession}
              className="p-1.5 hover:bg-secondary rounded-md transition-colors text-muted-foreground hover:text-foreground"
              title="New chat"
            >
              <Plus className="w-4 h-4" />
            </button>
          </div>

          <div className="flex items-center gap-1.5">
            <div className={cn(
              "w-1.5 h-1.5 rounded-full",
              isConnected ? "bg-green-500" : "bg-amber-500 animate-pulse"
            )} />
            <span className="text-xs text-muted-foreground">
              {isConnected ? 'Connected' : 'Connecting...'}
            </span>
          </div>

          <div className="flex items-center gap-1">
            {/* Container View Toggle - show for browser, code, and auto modes */}
            {(mode === 'browser' || mode === 'code' || mode === 'auto') && (
              <button
                ref={browserEyeButtonRef}
                onClick={() => setShowBrowserPopover(!showBrowserPopover)}
                className={cn(
                  "relative p-1.5 rounded-md transition-colors",
                  showBrowserPopover
                    ? mode === 'auto'
                      ? "bg-amber-100 dark:bg-amber-900/30 text-amber-600 dark:text-amber-400"
                      : mode === 'code'
                      ? "bg-green-100 dark:bg-green-900/30 text-green-600 dark:text-green-400"
                      : "bg-blue-100 dark:bg-blue-900/30 text-blue-600 dark:text-blue-400"
                    : "hover:bg-secondary text-muted-foreground hover:text-foreground",
                  (isBrowserExecuting || isCodeExecuting || isAutoExecuting) && !showBrowserPopover &&
                    (mode === 'auto' ? "text-amber-500" : mode === 'code' ? "text-green-500" : "text-blue-500")
                )}
                title={showBrowserPopover
                  ? 'Hide container view'
                  : mode === 'auto' ? 'Watch auto agent' : mode === 'code' ? 'Watch code terminal' : 'Watch browser agent'}
              >
                {showBrowserPopover ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                {(isBrowserExecuting || isCodeExecuting || isAutoExecuting) && !showBrowserPopover && (
                  <span className={cn(
                    "absolute -top-0.5 -right-0.5 w-2 h-2 rounded-full animate-pulse",
                    mode === 'auto' ? "bg-amber-500" : mode === 'code' ? "bg-green-500" : "bg-blue-500"
                  )} />
                )}
              </button>
            )}
            {!embedded && (
              <>
                <button
                  onClick={() => setIsMaximized(!isMaximized)}
                  className="p-1.5 hover:bg-secondary rounded-md transition-colors text-muted-foreground hover:text-foreground"
                >
                  {isMaximized ? <Minimize2 className="w-4 h-4" /> : <Maximize2 className="w-4 h-4" />}
                </button>
                {onClose && (
                  <button
                    onClick={onClose}
                    className="p-1.5 hover:bg-secondary rounded-md transition-colors text-muted-foreground hover:text-foreground"
                  >
                    <X className="w-4 h-4" />
                  </button>
                )}
              </>
            )}
          </div>
        </div>

        {/* Container View Popover - shows live noVNC view when eye icon clicked (browser + terminal) */}
        {(mode === 'browser' || mode === 'code' || mode === 'auto') && (
          <BrowserViewPopover
            isOpen={showBrowserPopover}
            onClose={() => setShowBrowserPopover(false)}
            isExecuting={mode === 'auto' ? isAutoExecuting : mode === 'code' ? isCodeExecuting : isBrowserExecuting}
            executionId={browserExecutionId || undefined}
            anchorRef={browserEyeButtonRef}
            mode={mode}
          />
        )}

        {/* Content */}
        {messages.length === 0 ? emptyState : messagesView}

        <input
          ref={fileInputRef}
          type="file"
          multiple
          className="hidden"
          onChange={(e) => {
            handleFilesPicked(e.target.files);
            e.target.value = '';
          }}
        />

        {/* Loading */}
        {isLoading && messages.length === 0 && (
          <div className="absolute inset-0 flex items-center justify-center bg-background/50">
            <RefreshCw className="w-6 h-6 animate-spin text-muted-foreground" />
          </div>
        )}
      </div>
    </div>
  );

  // Floating panel mode
  if (!embedded) {
    return (
      <>
        <div
          className={cn(
            "fixed z-50 bg-background border border-border shadow-2xl rounded-xl overflow-hidden transition-all duration-300",
            isMaximized
              ? "inset-4"
              : "bottom-4 right-4 w-[500px] h-[650px]"
          )}
        >
          {mainContent}
        </div>
        {/* Attachment Selector Modal */}
        {attachmentSelectorType && (
          <AttachmentSelector
            type={attachmentSelectorType}
            isOpen={true}
            onClose={() => setAttachmentSelectorType(null)}
            onSelect={handleAddAttachment}
          />
        )}
      </>
    );
  }

  // Embedded mode - fit within viewport, no outer scroll
  // Account for: header(64) + nav(48) + main py-8(32) + dropdown(60) + gap(24) + pb-4(16) ≈ 244px
  return (
    <>
      <div
        className="w-full rounded-xl border border-border overflow-hidden"
        style={{ height: 'calc(100vh - 250px)' }}
      >
        {mainContent}
      </div>
      {/* Attachment Selector Modal */}
      {attachmentSelectorType && (
        <AttachmentSelector
          type={attachmentSelectorType}
          isOpen={true}
          onClose={() => setAttachmentSelectorType(null)}
          onSelect={handleAddAttachment}
        />
      )}
    </>
  );
}

// Quick suggestion button
function QuickSuggestion({
  icon: Icon,
  label,
  onClick
}: {
  icon: React.ComponentType<{ className?: string }>;
  label: string;
  onClick: () => void;
}) {
  return (
    <button
      onClick={onClick}
      className="flex items-center gap-2 px-3 py-2.5 bg-secondary/30 hover:bg-secondary/60 border border-border/50 rounded-xl text-sm text-muted-foreground hover:text-foreground transition-all text-left"
    >
      <Icon className="w-4 h-4 flex-shrink-0" />
      <span>{label}</span>
    </button>
  );
}

// Plus menu item
function PlusMenuItem({
  icon: Icon,
  label,
  onClick
}: {
  icon: React.ComponentType<{ className?: string }>;
  label: string;
  onClick: () => void;
}) {
  return (
    <button
      onClick={onClick}
      className="w-full flex items-center gap-3 px-3 py-2.5 text-sm text-foreground hover:bg-secondary transition-colors text-left"
    >
      <Icon className="w-4 h-4 text-muted-foreground" />
      <span>{label}</span>
    </button>
  );
}

export default AgentChat;
