/**
 * AgentChat Component
 * Unified chat interface for browser and code agents
 */

import React, { useState, useEffect, useRef } from 'react';
import { cn } from '@/lib/utils';
import {
  X,
  Maximize2,
  Minimize2,
  History,
  Plus,
  Trash2,
  MessageSquare,
  Globe,
  Code,
  Sparkles,
  Settings,
  ChevronLeft,
  ChevronRight,
  RefreshCw,
  Bot,
} from 'lucide-react';
import { useAgentChat } from '@/lib/hooks/useAgentChat';
import { ChatMessage } from './ChatMessage';
import { ChatInput } from './ChatInput';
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

export function AgentChat({
  isOpen = true,
  onClose,
  initialMode = 'browser',
  embedded = false,
  context,
}: AgentChatProps) {
  const [mode, setMode] = useState<AgentMode>(initialMode);
  const [showSidebar, setShowSidebar] = useState(false);
  const [sessions, setSessions] = useState<ChatSessionSummary[]>([]);
  const [isMaximized, setIsMaximized] = useState(false);
  const messagesEndRef = useRef<HTMLDivElement>(null);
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

  // Load sessions on mount
  useEffect(() => {
    loadSessionsList();
  }, []);

  // Scroll to bottom on new messages
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  const loadSessionsList = async () => {
    const list = await listSessions();
    setSessions(list);
  };

  const handleSend = async (content: string, attachments?: ChatAttachment[]) => {
    await sendMessage(content, attachments);
  };

  const handleModeChange = async (newMode: AgentMode) => {
    setMode(newMode);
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

  const getModeIcon = (m: AgentMode) => {
    switch (m) {
      case 'browser': return <Globe className="w-4 h-4" />;
      case 'code': return <Code className="w-4 h-4" />;
      case 'auto': return <Sparkles className="w-4 h-4" />;
    }
  };

  if (!isOpen && !embedded) return null;

  const chatContent = (
    <div className={cn(
      "flex h-full bg-background",
      embedded ? "rounded-xl border border-border overflow-hidden" : ""
    )}>
      {/* Sidebar - Session history */}
      {showSidebar && (
        <div className="w-64 border-r border-border flex flex-col bg-card">
          <div className="p-3 border-b border-border">
            <button
              onClick={handleNewSession}
              className="w-full flex items-center justify-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 transition-colors"
            >
              <Plus className="w-4 h-4" />
              New Chat
            </button>
          </div>

          <div className="flex-1 overflow-y-auto p-2 space-y-1">
            {sessions.length === 0 ? (
              <div className="text-center py-8 text-muted-foreground text-sm">
                No conversations yet
              </div>
            ) : (
              sessions.map((s) => (
                <div
                  key={s.id}
                  className={cn(
                    "group flex items-center gap-2 p-2 rounded-lg cursor-pointer transition-colors",
                    session?.id === s.id ? "bg-secondary" : "hover:bg-secondary/50"
                  )}
                  onClick={() => handleSelectSession(s.id)}
                >
                  <div className={cn(
                    "p-1 rounded",
                    s.mode === 'browser' && "bg-blue-100 dark:bg-blue-900/30 text-blue-600",
                    s.mode === 'code' && "bg-green-100 dark:bg-green-900/30 text-green-600",
                    s.mode === 'auto' && "bg-purple-100 dark:bg-purple-900/30 text-purple-600"
                  )}>
                    {getModeIcon(s.mode)}
                  </div>
                  <div className="flex-1 min-w-0">
                    <div className="text-sm font-medium truncate">
                      {s.title || 'New conversation'}
                    </div>
                    <div className="text-xs text-muted-foreground truncate">
                      {s.lastMessage || 'No messages'}
                    </div>
                  </div>
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      handleDeleteSession(s.id);
                    }}
                    className="opacity-0 group-hover:opacity-100 p-1 hover:bg-red-100 dark:hover:bg-red-900/30 text-red-500 rounded transition-all"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {/* Main chat area */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Header */}
        <div className="flex items-center justify-between px-4 py-3 border-b border-border">
          <div className="flex items-center gap-3">
            <button
              onClick={() => setShowSidebar(!showSidebar)}
              className="p-2 hover:bg-secondary rounded-lg transition-colors"
              title="History"
            >
              {showSidebar ? (
                <ChevronLeft className="w-5 h-5" />
              ) : (
                <History className="w-5 h-5" />
              )}
            </button>
            
            <div className="flex items-center gap-2">
              <div className={cn(
                "p-1.5 rounded-lg",
                mode === 'browser' && "bg-blue-100 dark:bg-blue-900/30 text-blue-600",
                mode === 'code' && "bg-green-100 dark:bg-green-900/30 text-green-600",
                mode === 'auto' && "bg-purple-100 dark:bg-purple-900/30 text-purple-600"
              )}>
                {getModeIcon(mode)}
              </div>
              <div>
                <h3 className="font-semibold text-sm">
                  {mode === 'browser' && 'Browser Agent'}
                  {mode === 'code' && 'Code Agent'}
                  {mode === 'auto' && 'Smart Agent'}
                </h3>
                <div className="flex items-center gap-1 text-xs text-muted-foreground">
                  <span className={cn(
                    "w-1.5 h-1.5 rounded-full",
                    isConnected ? "bg-green-500" : "bg-gray-400"
                  )} />
                  {isConnected ? 'Connected' : 'Connecting...'}
                </div>
              </div>
            </div>
          </div>

          <div className="flex items-center gap-1">
            {!embedded && (
              <>
                <button
                  onClick={() => setIsMaximized(!isMaximized)}
                  className="p-2 hover:bg-secondary rounded-lg transition-colors"
                  title={isMaximized ? 'Minimize' : 'Maximize'}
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
                    title="Close"
                  >
                    <X className="w-4 h-4" />
                  </button>
                )}
              </>
            )}
          </div>
        </div>

        {/* Messages */}
        <div className="flex-1 overflow-y-auto">
          {messages.length === 0 ? (
            <div className="flex flex-col items-center justify-center h-full p-8 text-center">
              <div className={cn(
                "p-4 rounded-2xl mb-4",
                mode === 'browser' && "bg-blue-100 dark:bg-blue-900/30",
                mode === 'code' && "bg-green-100 dark:bg-green-900/30",
                mode === 'auto' && "bg-purple-100 dark:bg-purple-900/30"
              )}>
                <Bot className="w-12 h-12 text-muted-foreground" />
              </div>
              <h3 className="text-lg font-semibold mb-2">
                {mode === 'browser' && 'Browser Agent Ready'}
                {mode === 'code' && 'Code Agent Ready'}
                {mode === 'auto' && 'Smart Agent Ready'}
              </h3>
              <p className="text-muted-foreground text-sm max-w-md">
                {mode === 'browser' && 'I can navigate websites, extract data, fill forms, and automate web tasks.'}
                {mode === 'code' && 'I can write code, run commands, edit files, and help with development tasks.'}
                {mode === 'auto' && 'Describe your task and I\'ll automatically choose the best approach.'}
              </p>
              
              {/* Quick actions */}
              <div className="flex flex-wrap gap-2 mt-6">
                {mode === 'browser' && (
                  <>
                    <QuickAction onClick={() => handleSend('Search for competitor pricing info')}>
                      Research competitors
                    </QuickAction>
                    <QuickAction onClick={() => handleSend('Find contact info for decision makers')}>
                      Find contacts
                    </QuickAction>
                    <QuickAction onClick={() => handleSend('Monitor a website for changes')}>
                      Monitor website
                    </QuickAction>
                  </>
                )}
                {mode === 'code' && (
                  <>
                    <QuickAction onClick={() => handleSend('Create a new React component')}>
                      Create component
                    </QuickAction>
                    <QuickAction onClick={() => handleSend('Fix TypeScript errors')}>
                      Fix errors
                    </QuickAction>
                    <QuickAction onClick={() => handleSend('Write unit tests')}>
                      Write tests
                    </QuickAction>
                  </>
                )}
                {mode === 'auto' && (
                  <>
                    <QuickAction onClick={() => handleSend('Help me with a task')}>
                      Get help
                    </QuickAction>
                    <QuickAction onClick={() => handleSend('Analyze this data')}>
                      Analyze data
                    </QuickAction>
                  </>
                )}
              </div>
            </div>
          ) : (
            <div className="divide-y divide-border">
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
          )}

          {/* Loading indicator */}
          {isLoading && messages.length === 0 && (
            <div className="flex items-center justify-center py-8">
              <RefreshCw className="w-6 h-6 animate-spin text-muted-foreground" />
            </div>
          )}

          {/* Error message */}
          {error && (
            <div className="mx-4 my-2 p-3 bg-red-100 dark:bg-red-900/30 text-red-600 dark:text-red-400 rounded-lg text-sm">
              {error}
            </div>
          )}
        </div>

        {/* Input */}
        <ChatInput
          onSend={handleSend}
          disabled={isLoading}
          mode={mode}
          onModeChange={handleModeChange}
          showModeSelector={true}
          allowAttachments={true}
          isStreaming={isStreaming}
          onCancel={cancelStreaming}
        />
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
            : "bottom-4 right-4 w-[480px] h-[600px]"
        )}
      >
        {chatContent}
      </div>
    );
  }

  // Embedded mode
  return chatContent;
}

// Quick action button component
function QuickAction({ children, onClick }: { children: React.ReactNode; onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      className="px-3 py-1.5 bg-secondary hover:bg-secondary/80 rounded-full text-sm transition-colors"
    >
      {children}
    </button>
  );
}

export default AgentChat;
