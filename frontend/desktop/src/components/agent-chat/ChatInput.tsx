/**
 * ChatInput Component
 * Message input with attach button, mode selector, and send functionality
 */

import React, { useState, useRef, useEffect, KeyboardEvent } from 'react';
import { cn } from '@/lib/utils';
import {
  Send,
  Paperclip,
  X,
  Globe,
  Code,
  Sparkles,
  Mic,
  StopCircle,
  Image,
  Link,
  FileText,
  User,
  Target,
  FileCode,
} from 'lucide-react';
import type { AgentMode, ChatAttachment, AttachmentType } from '@/lib/types/agent-chat';

interface ChatInputProps {
  onSend: (content: string, attachments?: ChatAttachment[]) => void;
  disabled?: boolean;
  placeholder?: string;
  mode: AgentMode;
  onModeChange?: (mode: AgentMode) => void;
  showModeSelector?: boolean;
  allowAttachments?: boolean;
  isStreaming?: boolean;
  onCancel?: () => void;
}

const AGENT_MODES: { value: AgentMode; label: string; icon: React.ReactNode; description: string }[] = [
  {
    value: 'browser',
    label: 'Browser Agent',
    icon: <Globe className="w-4 h-4" />,
    description: 'Web automation, research, data extraction',
  },
  {
    value: 'code',
    label: 'Code Agent',
    icon: <Code className="w-4 h-4" />,
    description: 'Write code, run commands, file operations',
  },
  {
    value: 'auto',
    label: 'Auto Select',
    icon: <Sparkles className="w-4 h-4" />,
    description: 'AI chooses the best agent for the task',
  },
];

const ATTACHMENT_TYPES: { value: AttachmentType; label: string; icon: React.ReactNode }[] = [
  { value: 'url', label: 'URL', icon: <Link className="w-4 h-4" /> },
  { value: 'file', label: 'File', icon: <FileText className="w-4 h-4" /> },
  { value: 'image', label: 'Image', icon: <Image className="w-4 h-4" /> },
  { value: 'lead', label: 'Lead', icon: <User className="w-4 h-4" /> },
  { value: 'signal', label: 'Signal', icon: <Target className="w-4 h-4" /> },
  { value: 'playbook', label: 'Playbook', icon: <FileCode className="w-4 h-4" /> },
];

export function ChatInput({
  onSend,
  disabled = false,
  placeholder = 'Ask the agent anything...',
  mode,
  onModeChange,
  showModeSelector = true,
  allowAttachments = true,
  isStreaming = false,
  onCancel,
}: ChatInputProps) {
  const [message, setMessage] = useState('');
  const [attachments, setAttachments] = useState<ChatAttachment[]>([]);
  const [showModeDropdown, setShowModeDropdown] = useState(false);
  const [showAttachMenu, setShowAttachMenu] = useState(false);
  const [showUrlInput, setShowUrlInput] = useState(false);
  const [urlInput, setUrlInput] = useState('');
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Auto-resize textarea
  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
      textareaRef.current.style.height = `${Math.min(textareaRef.current.scrollHeight, 200)}px`;
    }
  }, [message]);

  const handleSend = () => {
    if ((!message.trim() && attachments.length === 0) || disabled) return;
    onSend(message, attachments.length > 0 ? attachments : undefined);
    setMessage('');
    setAttachments([]);
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
    }
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const handleFileSelect = (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    if (files) {
      const newAttachments: ChatAttachment[] = Array.from(files).map(file => ({
        id: `file-${Date.now()}-${Math.random().toString(36).substr(2, 9)}`,
        type: file.type.startsWith('image/') ? 'image' : 'file',
        name: file.name,
        size: file.size,
        mimeType: file.type,
      }));
      setAttachments(prev => [...prev, ...newAttachments]);
    }
    setShowAttachMenu(false);
  };

  const handleUrlAdd = () => {
    if (urlInput.trim()) {
      const attachment: ChatAttachment = {
        id: `url-${Date.now()}`,
        type: 'url',
        name: urlInput,
        url: urlInput,
      };
      setAttachments(prev => [...prev, attachment]);
      setUrlInput('');
      setShowUrlInput(false);
    }
  };

  const removeAttachment = (id: string) => {
    setAttachments(prev => prev.filter(a => a.id !== id));
  };

  const selectedMode = AGENT_MODES.find(m => m.value === mode) || AGENT_MODES[0];

  return (
    <div className="border-t border-border bg-card p-4">
      {/* Attachments preview */}
      {attachments.length > 0 && (
        <div className="flex flex-wrap gap-2 mb-3">
          {attachments.map(attachment => (
            <div
              key={attachment.id}
              className="flex items-center gap-2 px-2 py-1 bg-secondary rounded-lg text-sm"
            >
              {attachment.type === 'url' && <Link className="w-3 h-3" />}
              {attachment.type === 'file' && <FileText className="w-3 h-3" />}
              {attachment.type === 'image' && <Image className="w-3 h-3" />}
              <span className="truncate max-w-32">{attachment.name}</span>
              <button
                onClick={() => removeAttachment(attachment.id)}
                className="hover:text-red-500 transition-colors"
              >
                <X className="w-3 h-3" />
              </button>
            </div>
          ))}
        </div>
      )}

      {/* URL input overlay */}
      {showUrlInput && (
        <div className="flex gap-2 mb-3">
          <input
            type="url"
            value={urlInput}
            onChange={(e) => setUrlInput(e.target.value)}
            placeholder="Enter URL..."
            className="flex-1 px-3 py-2 bg-secondary rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
            onKeyDown={(e) => e.key === 'Enter' && handleUrlAdd()}
            autoFocus
          />
          <button
            onClick={handleUrlAdd}
            className="px-3 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90"
          >
            Add
          </button>
          <button
            onClick={() => { setShowUrlInput(false); setUrlInput(''); }}
            className="px-3 py-2 bg-secondary rounded-lg text-sm hover:bg-secondary/80"
          >
            Cancel
          </button>
        </div>
      )}

      {/* Main input area */}
      <div className="flex items-end gap-2">
        {/* Mode selector */}
        {showModeSelector && onModeChange && (
          <div className="relative">
            <button
              onClick={() => setShowModeDropdown(!showModeDropdown)}
              className={cn(
                "flex items-center gap-2 px-3 py-2 rounded-lg text-sm transition-colors",
                mode === 'browser' && "bg-blue-100 dark:bg-blue-900/30 text-blue-600 dark:text-blue-400",
                mode === 'code' && "bg-green-100 dark:bg-green-900/30 text-green-600 dark:text-green-400",
                mode === 'auto' && "bg-purple-100 dark:bg-purple-900/30 text-purple-600 dark:text-purple-400"
              )}
              title={selectedMode.description}
            >
              {selectedMode.icon}
              <span className="hidden sm:inline">{selectedMode.label}</span>
            </button>

            {showModeDropdown && (
              <>
                <div
                  className="fixed inset-0 z-10"
                  onClick={() => setShowModeDropdown(false)}
                />
                <div className="absolute bottom-full left-0 mb-2 bg-card border border-border rounded-lg shadow-lg overflow-hidden z-20 min-w-48">
                  {AGENT_MODES.map((m) => (
                    <button
                      key={m.value}
                      onClick={() => {
                        onModeChange(m.value);
                        setShowModeDropdown(false);
                      }}
                      className={cn(
                        "w-full flex items-center gap-3 px-4 py-3 text-left hover:bg-secondary transition-colors",
                        mode === m.value && "bg-secondary"
                      )}
                    >
                      <div className={cn(
                        "p-1.5 rounded",
                        m.value === 'browser' && "bg-blue-100 dark:bg-blue-900/30 text-blue-600 dark:text-blue-400",
                        m.value === 'code' && "bg-green-100 dark:bg-green-900/30 text-green-600 dark:text-green-400",
                        m.value === 'auto' && "bg-purple-100 dark:bg-purple-900/30 text-purple-600 dark:text-purple-400"
                      )}>
                        {m.icon}
                      </div>
                      <div>
                        <div className="font-medium text-sm">{m.label}</div>
                        <div className="text-xs text-muted-foreground">{m.description}</div>
                      </div>
                    </button>
                  ))}
                </div>
              </>
            )}
          </div>
        )}

        {/* Attach button */}
        {allowAttachments && (
          <div className="relative">
            <button
              onClick={() => setShowAttachMenu(!showAttachMenu)}
              className="p-2 hover:bg-secondary rounded-lg transition-colors text-muted-foreground hover:text-foreground"
              title="Attach"
            >
              <Paperclip className="w-5 h-5" />
            </button>

            {showAttachMenu && (
              <>
                <div
                  className="fixed inset-0 z-10"
                  onClick={() => setShowAttachMenu(false)}
                />
                <div className="absolute bottom-full left-0 mb-2 bg-card border border-border rounded-lg shadow-lg overflow-hidden z-20">
                  <button
                    onClick={() => {
                      setShowUrlInput(true);
                      setShowAttachMenu(false);
                    }}
                    className="w-full flex items-center gap-2 px-4 py-2 text-sm hover:bg-secondary transition-colors"
                  >
                    <Link className="w-4 h-4" />
                    Add URL
                  </button>
                  <button
                    onClick={() => {
                      fileInputRef.current?.click();
                    }}
                    className="w-full flex items-center gap-2 px-4 py-2 text-sm hover:bg-secondary transition-colors"
                  >
                    <FileText className="w-4 h-4" />
                    Upload File
                  </button>
                </div>
              </>
            )}

            <input
              ref={fileInputRef}
              type="file"
              multiple
              onChange={handleFileSelect}
              className="hidden"
            />
          </div>
        )}

        {/* Text input */}
        <div className="flex-1 relative">
          <textarea
            ref={textareaRef}
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder={placeholder}
            disabled={disabled || isStreaming}
            rows={1}
            className={cn(
              "w-full px-4 py-2.5 bg-secondary rounded-lg text-sm resize-none",
              "focus:outline-none focus:ring-2 focus:ring-primary/50",
              "placeholder:text-muted-foreground",
              "disabled:opacity-50 disabled:cursor-not-allowed",
              "max-h-48 overflow-y-auto"
            )}
          />
        </div>

        {/* Send/Cancel button */}
        {isStreaming ? (
          <button
            onClick={onCancel}
            className="p-2.5 bg-red-500 text-white rounded-lg hover:bg-red-600 transition-colors"
            title="Stop"
          >
            <StopCircle className="w-5 h-5" />
          </button>
        ) : (
          <button
            onClick={handleSend}
            disabled={disabled || (!message.trim() && attachments.length === 0)}
            className={cn(
              "p-2.5 rounded-lg transition-colors",
              "disabled:opacity-50 disabled:cursor-not-allowed",
              message.trim() || attachments.length > 0
                ? "bg-primary text-primary-foreground hover:bg-primary/90"
                : "bg-secondary text-muted-foreground"
            )}
            title="Send (Enter)"
          >
            <Send className="w-5 h-5" />
          </button>
        )}
      </div>

      {/* Keyboard hint */}
      <div className="flex items-center justify-between mt-2 text-xs text-muted-foreground">
        <span>Press <kbd className="px-1 py-0.5 bg-secondary rounded">Enter</kbd> to send, <kbd className="px-1 py-0.5 bg-secondary rounded">Shift+Enter</kbd> for new line</span>
        {mode === 'browser' && (
          <span className="text-blue-500">Browser agent will navigate and interact with websites</span>
        )}
        {mode === 'code' && (
          <span className="text-green-500">Code agent will write and execute code</span>
        )}
      </div>
    </div>
  );
}

export default ChatInput;
