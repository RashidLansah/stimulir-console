/**
 * AgentChat Component
 * Clean, modern chat interface inspired by Claude/ChatGPT
 */

import React, { useState, useEffect, useRef } from 'react';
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
} from 'lucide-react';
import { useAgentChat } from '@/lib/hooks/useAgentChat';
import { ChatMessage } from './ChatMessage';
import type { AgentMode, ChatSessionSummary, ChatAttachment } from '@/lib/types/agent-chat';
import { useToast } from '@/components/ui/toaster';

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
    description: 'General conversation'
  },
  browser: { 
    icon: Globe, 
    label: 'Browser', 
    color: 'blue',
    description: 'Web automation & research'
  },
  code: { 
    icon: Code, 
    label: 'Code', 
    color: 'green',
    description: 'Write & run code'
  },
  auto: { 
    icon: Sparkles, 
    label: 'Auto', 
    color: 'amber',
    description: 'AI chooses best approach'
  },
};

export function AgentChat({
  isOpen = true,
  onClose,
  initialMode = 'chat',
  embedded = false,
  context,
}: AgentChatProps) {
  const [mode, setMode] = useState<AgentMode>(initialMode);
  const [showSidebar, setShowSidebar] = useState(false);
  const [sessions, setSessions] = useState<ChatSessionSummary[]>([]);
  const [isMaximized, setIsMaximized] = useState(false);
  const [message, setMessage] = useState('');
  const [showModeMenu, setShowModeMenu] = useState(false);
  const [showPlusMenu, setShowPlusMenu] = useState(false);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const { addToast } = useToast();

  const {
    session,
    messages,
    isConnected,
    isLoading,
    isStreaming,
    error,
    sendMessage,
    createSession,
    switchMode,
    clearMessages,
    retryLastMessage,
    cancelStreaming,
    loadSession,
    listSessions,
    deleteSession,
  } = useAgentChat({
    mode,
    autoConnect: true,
    onError: (err) => addToast(err, 'error'),
  });

  useEffect(() => {
    loadSessionsList();
  }, []);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  // Auto-resize textarea
  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
      textareaRef.current.style.height = `${Math.min(textareaRef.current.scrollHeight, 200)}px`;
    }
  }, [message]);

  const loadSessionsList = async () => {
    const list = await listSessions();
    setSessions(list);
  };

  const handleSend = async () => {
    if (!message.trim() || isLoading) return;
    const content = message;
    setMessage('');
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
    }
    await sendMessage(content);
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
    if (session) {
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
    if (!confirm('Delete this conversation?')) return;
    await deleteSession(sessionId);
    loadSessionsList();
  };

  const handleQuickAction = (prompt: string) => {
    setMessage(prompt);
    textareaRef.current?.focus();
  };

  if (!isOpen && !embedded) return null;

  const currentMode = MODE_CONFIG[mode];
  const ModeIcon = currentMode.icon;

  // Empty state - centered design like Claude/ChatGPT
  const emptyState = (
    <div className="flex-1 flex flex-col items-center justify-center px-4">
      <div className="w-full max-w-2xl mx-auto text-center">
        {/* Greeting */}
        <h1 className="text-2xl font-medium text-foreground mb-8">
          What can I help you with?
        </h1>

        {/* Input Box */}
        <div className="relative mb-4">
          <div className="relative bg-secondary/50 border border-border rounded-2xl overflow-hidden focus-within:border-primary/50 focus-within:ring-2 focus-within:ring-primary/20 transition-all">
            <textarea
              ref={textareaRef}
              value={message}
              onChange={(e) => setMessage(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="Ask anything..."
              rows={1}
              className={cn(
                "w-full pl-14 pr-14 py-4 bg-transparent text-sm resize-none",
                "focus:outline-none",
                "placeholder:text-muted-foreground",
                "max-h-48"
              )}
            />
            
            {/* Left: Plus button */}
            <div className="absolute left-2 bottom-2">
              <div className="relative">
                <button
                  onClick={() => setShowPlusMenu(!showPlusMenu)}
                  className={cn(
                    "p-2 rounded-lg transition-colors",
                    showPlusMenu 
                      ? "bg-secondary text-foreground" 
                      : "text-muted-foreground hover:text-foreground hover:bg-secondary"
                  )}
                  title="Add content"
                >
                  <Plus className="w-5 h-5" />
                </button>

                {/* Plus dropdown menu */}
                {showPlusMenu && (
                  <>
                    <div className="fixed inset-0 z-10" onClick={() => setShowPlusMenu(false)} />
                    <div className="absolute bottom-full left-0 mb-2 bg-card border border-border rounded-xl shadow-xl overflow-hidden z-20 min-w-52">
                      <div className="py-1">
                        <PlusMenuItem 
                          icon={Upload} 
                          label="Upload file" 
                          onClick={() => { fileInputRef.current?.click(); setShowPlusMenu(false); }} 
                        />
                        <PlusMenuItem 
                          icon={Image} 
                          label="Add image" 
                          onClick={() => { fileInputRef.current?.click(); setShowPlusMenu(false); }} 
                        />
                        <PlusMenuItem 
                          icon={Link} 
                          label="Add URL" 
                          onClick={() => { setShowPlusMenu(false); addToast('URL attachment coming soon', 'info'); }} 
                        />
                        <div className="h-px bg-border my-1" />
                        <PlusMenuItem 
                          icon={Users} 
                          label="Attach lead" 
                          onClick={() => { setShowPlusMenu(false); addToast('Lead attachment coming soon', 'info'); }} 
                        />
                        <PlusMenuItem 
                          icon={Target} 
                          label="Attach signal" 
                          onClick={() => { setShowPlusMenu(false); addToast('Signal attachment coming soon', 'info'); }} 
                        />
                        <PlusMenuItem 
                          icon={BookOpen} 
                          label="Attach playbook" 
                          onClick={() => { setShowPlusMenu(false); addToast('Playbook attachment coming soon', 'info'); }} 
                        />
                      </div>
                    </div>
                  </>
                )}
              </div>
              <input
                ref={fileInputRef}
                type="file"
                multiple
                className="hidden"
                onChange={(e) => {
                  // Handle file upload
                  addToast('File upload coming soon', 'info');
                }}
              />
            </div>

            {/* Right: Send button */}
            <div className="absolute right-2 bottom-2">
              <button
                onClick={handleSend}
                disabled={!message.trim() || isLoading}
                className={cn(
                  "p-2 rounded-lg transition-all",
                  message.trim() 
                    ? "bg-primary text-primary-foreground hover:bg-primary/90" 
                    : "bg-secondary text-muted-foreground"
                )}
              >
                <Send className="w-5 h-5" />
              </button>
            </div>
          </div>
        </div>

        {/* Mode Pills */}
        <div className="flex items-center justify-center gap-2 flex-wrap">
          {(Object.entries(MODE_CONFIG) as [AgentMode, typeof MODE_CONFIG.chat][]).map(([key, config]) => {
            const Icon = config.icon;
            const isActive = mode === key;
            return (
              <button
                key={key}
                onClick={() => handleModeChange(key)}
                className={cn(
                  "flex items-center gap-1.5 px-3 py-1.5 rounded-full text-sm transition-all border",
                  isActive 
                    ? cn(
                        "border-current",
                        config.color === 'purple' && "bg-purple-100 dark:bg-purple-900/30 text-purple-600 dark:text-purple-400 border-purple-300 dark:border-purple-700",
                        config.color === 'blue' && "bg-blue-100 dark:bg-blue-900/30 text-blue-600 dark:text-blue-400 border-blue-300 dark:border-blue-700",
                        config.color === 'green' && "bg-green-100 dark:bg-green-900/30 text-green-600 dark:text-green-400 border-green-300 dark:border-green-700",
                        config.color === 'amber' && "bg-amber-100 dark:bg-amber-900/30 text-amber-600 dark:text-amber-400 border-amber-300 dark:border-amber-700"
                      )
                    : "border-border text-muted-foreground hover:text-foreground hover:bg-secondary/50"
                )}
              >
                <Icon className="w-4 h-4" />
                <span>{config.label}</span>
              </button>
            );
          })}
        </div>

        {/* Quick suggestions based on mode */}
        <div className="mt-8 grid grid-cols-2 gap-2 max-w-lg mx-auto">
          {mode === 'chat' && (
            <>
              <QuickSuggestion icon={TrendingUp} label="Analyze my signals" onClick={() => handleQuickAction('Help me analyze my recent demand signals')} />
              <QuickSuggestion icon={Users} label="Lead insights" onClick={() => handleQuickAction('What insights can you give me about my leads?')} />
              <QuickSuggestion icon={FileText} label="Draft outreach" onClick={() => handleQuickAction('Help me draft outreach content for a lead')} />
              <QuickSuggestion icon={Zap} label="Pipeline tips" onClick={() => handleQuickAction('Give me tips to improve my pipeline')} />
            </>
          )}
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
      </div>
    </div>
  );

  // Messages view
  const messagesView = (
    <div className="flex-1 flex flex-col min-h-0">
      {/* Messages */}
      <div className="flex-1 overflow-y-auto">
        <div className="max-w-3xl mx-auto">
          {messages.map((msg, idx) => (
            <ChatMessage
              key={msg.id}
              message={msg}
              isStreaming={isStreaming && idx === messages.length - 1 && msg.role === 'assistant'}
              onRetry={msg.status === 'error' ? retryLastMessage : undefined}
            />
          ))}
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
      <div className="border-t border-border bg-background/80 backdrop-blur-sm">
        <div className="max-w-3xl mx-auto p-4">
          <div className="relative bg-secondary/50 border border-border rounded-2xl overflow-hidden focus-within:border-primary/50 focus-within:ring-2 focus-within:ring-primary/20 transition-all">
            <textarea
              value={message}
              onChange={(e) => setMessage(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="Message..."
              disabled={isStreaming}
              rows={1}
              className={cn(
                "w-full pl-14 pr-28 py-3 bg-transparent text-sm resize-none",
                "focus:outline-none",
                "placeholder:text-muted-foreground",
                "disabled:opacity-50",
                "max-h-48"
              )}
            />
            
            {/* Left: Plus button */}
            <div className="absolute left-2 bottom-1.5">
              <div className="relative">
                <button
                  onClick={() => setShowPlusMenu(!showPlusMenu)}
                  className={cn(
                    "p-2 rounded-lg transition-colors",
                    showPlusMenu 
                      ? "bg-secondary text-foreground" 
                      : "text-muted-foreground hover:text-foreground hover:bg-secondary"
                  )}
                  title="Add content"
                >
                  <Plus className="w-4 h-4" />
                </button>

                {/* Plus dropdown menu */}
                {showPlusMenu && (
                  <>
                    <div className="fixed inset-0 z-10" onClick={() => setShowPlusMenu(false)} />
                    <div className="absolute bottom-full left-0 mb-2 bg-card border border-border rounded-xl shadow-xl overflow-hidden z-20 min-w-52">
                      <div className="py-1">
                        <PlusMenuItem icon={Upload} label="Upload file" onClick={() => { fileInputRef.current?.click(); setShowPlusMenu(false); }} />
                        <PlusMenuItem icon={Image} label="Add image" onClick={() => { fileInputRef.current?.click(); setShowPlusMenu(false); }} />
                        <PlusMenuItem icon={Link} label="Add URL" onClick={() => { setShowPlusMenu(false); addToast('URL attachment coming soon', 'info'); }} />
                        <div className="h-px bg-border my-1" />
                        <PlusMenuItem icon={Users} label="Attach lead" onClick={() => { setShowPlusMenu(false); addToast('Lead attachment coming soon', 'info'); }} />
                        <PlusMenuItem icon={Target} label="Attach signal" onClick={() => { setShowPlusMenu(false); addToast('Signal attachment coming soon', 'info'); }} />
                        <PlusMenuItem icon={BookOpen} label="Attach playbook" onClick={() => { setShowPlusMenu(false); addToast('Playbook attachment coming soon', 'info'); }} />
                      </div>
                    </div>
                  </>
                )}
              </div>
            </div>

            {/* Right: Mode selector + Send */}
            <div className="absolute right-2 bottom-1.5 flex items-center gap-1">
              {/* Mode indicator */}
              <button
                onClick={() => setShowModeMenu(!showModeMenu)}
                className={cn(
                  "flex items-center gap-1 px-2 py-1.5 rounded-lg text-xs transition-colors hover:bg-secondary",
                  currentMode.color === 'purple' && "text-purple-600 dark:text-purple-400",
                  currentMode.color === 'blue' && "text-blue-600 dark:text-blue-400",
                  currentMode.color === 'green' && "text-green-600 dark:text-green-400",
                  currentMode.color === 'amber' && "text-amber-600 dark:text-amber-400"
                )}
              >
                <ModeIcon className="w-3.5 h-3.5" />
                <ChevronDown className="w-3 h-3" />
              </button>

              {isStreaming ? (
                <button
                  onClick={cancelStreaming}
                  className="p-2 bg-red-500 text-white rounded-lg hover:bg-red-600 transition-colors"
                >
                  <X className="w-4 h-4" />
                </button>
              ) : (
                <button
                  onClick={handleSend}
                  disabled={!message.trim() || isLoading}
                  className={cn(
                    "p-2 rounded-lg transition-all",
                    message.trim() 
                      ? "bg-primary text-primary-foreground hover:bg-primary/90" 
                      : "bg-secondary text-muted-foreground"
                  )}
                >
                  <Send className="w-4 h-4" />
                </button>
              )}
            </div>

            {/* Mode dropdown */}
            {showModeMenu && (
              <>
                <div className="fixed inset-0 z-10" onClick={() => setShowModeMenu(false)} />
                <div className="absolute bottom-full right-2 mb-2 bg-card border border-border rounded-lg shadow-lg overflow-hidden z-20 min-w-40">
                  {(Object.entries(MODE_CONFIG) as [AgentMode, typeof MODE_CONFIG.chat][]).map(([key, config]) => {
                    const Icon = config.icon;
                    return (
                      <button
                        key={key}
                        onClick={() => handleModeChange(key)}
                        className={cn(
                          "w-full flex items-center gap-2 px-3 py-2 text-sm hover:bg-secondary transition-colors",
                          mode === key && "bg-secondary"
                        )}
                      >
                        <Icon className={cn(
                          "w-4 h-4",
                          config.color === 'purple' && "text-purple-500",
                          config.color === 'blue' && "text-blue-500",
                          config.color === 'green' && "text-green-500",
                          config.color === 'amber' && "text-amber-500"
                        )} />
                        <span>{config.label}</span>
                      </button>
                    );
                  })}
                </div>
              </>
            )}
          </div>
          
          <div className="flex items-center justify-center mt-2 text-xs text-muted-foreground">
            <span>Press <kbd className="px-1 py-0.5 bg-secondary rounded text-[10px]">Enter</kbd> to send</span>
          </div>
        </div>
      </div>
    </div>
  );

  const mainContent = (
    <div className={cn(
      "flex h-full bg-background",
      embedded && "rounded-xl border border-border overflow-hidden"
    )}>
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

        {/* Content */}
        {messages.length === 0 ? emptyState : messagesView}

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
    );
  }

  // Embedded mode
  return <div className="h-[600px]">{mainContent}</div>;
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
