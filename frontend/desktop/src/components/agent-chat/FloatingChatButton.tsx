/**
 * FloatingChatButton Component
 * Global floating button to open the Agent Chat from anywhere
 */

import React, { useState } from 'react';
import { cn } from '@/lib/utils';
import {
  MessageSquare,
  X,
  Globe,
  Code,
  Sparkles,
} from 'lucide-react';
import { AgentChat } from './AgentChat';
import type { AgentMode } from '@/lib/types/agent-chat';

interface FloatingChatButtonProps {
  /** Default agent mode */
  defaultMode?: AgentMode;
  /** Position of the button */
  position?: 'bottom-right' | 'bottom-left';
  /** Context to pass to the chat */
  context?: {
    leadId?: string;
    signalId?: string;
    playbookId?: string;
  };
}

export function FloatingChatButton({
  defaultMode = 'browser',
  position = 'bottom-right',
  context,
}: FloatingChatButtonProps) {
  const [isOpen, setIsOpen] = useState(false);
  const [isHovered, setIsHovered] = useState(false);

  return (
    <>
      {/* Floating Button */}
      <div
        className={cn(
          "fixed z-40 transition-all duration-300",
          position === 'bottom-right' ? "bottom-6 right-6" : "bottom-6 left-6",
          isOpen && "pointer-events-none opacity-0"
        )}
      >
        {/* Tooltip */}
        {isHovered && !isOpen && (
          <div
            className={cn(
              "absolute bottom-full mb-2 px-3 py-1.5 bg-card border border-border rounded-lg shadow-lg text-sm whitespace-nowrap",
              position === 'bottom-right' ? "right-0" : "left-0"
            )}
          >
            <div className="font-medium">Agent Chat</div>
            <div className="text-xs text-muted-foreground">Browser & Code AI Agents</div>
          </div>
        )}

        {/* Button */}
        <button
          onClick={() => setIsOpen(true)}
          onMouseEnter={() => setIsHovered(true)}
          onMouseLeave={() => setIsHovered(false)}
          className={cn(
            "group relative w-14 h-14 rounded-full shadow-lg transition-all duration-300",
            "bg-gradient-to-br from-primary to-primary/80 hover:from-primary/90 hover:to-primary/70",
            "flex items-center justify-center",
            "hover:scale-110 hover:shadow-xl",
            "focus:outline-none focus:ring-4 focus:ring-primary/30"
          )}
        >
          <MessageSquare className="w-6 h-6 text-primary-foreground" />
          
          {/* Pulse animation */}
          <span className="absolute inset-0 rounded-full bg-primary/30 animate-ping" />
          
          {/* Mode indicators */}
          <div className="absolute -top-1 -right-1 flex gap-0.5">
            <div className="w-3 h-3 rounded-full bg-blue-500 border-2 border-background" title="Browser Agent" />
            <div className="w-3 h-3 rounded-full bg-green-500 border-2 border-background" title="Code Agent" />
          </div>
        </button>
      </div>

      {/* Chat Panel */}
      {isOpen && (
        <AgentChat
          isOpen={isOpen}
          onClose={() => setIsOpen(false)}
          initialMode={defaultMode}
          context={context}
        />
      )}
    </>
  );
}

export default FloatingChatButton;
