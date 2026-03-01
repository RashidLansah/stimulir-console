/**
 * FloatingChatButton Component
 * Global floating button to open the Agent Chat from anywhere
 */

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { cn } from '@/lib/utils';
import {
  Sparkles,
} from 'lucide-react';
import { AgentChat } from './AgentChat';
import type { AgentMode } from '@/lib/types/agent-chat';
import { useLocation } from 'react-router-dom';
import { readOverlayState, writeOverlayState } from '@/lib/ui/popover-continuity';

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
  const location = useLocation();
  const [isOpen, setIsOpen] = useState(false);
  const [isHovered, setIsHovered] = useState(false);
  const continuityKey = useMemo(
    () => `stimulir:popover:floating_chat:v1:${location.pathname}`,
    [location.pathname]
  );
  const hasRestoredContinuityRef = useRef(false);

  useEffect(() => {
    const persisted = readOverlayState<{ is_open?: boolean }>(continuityKey);
    if (persisted) {
      setIsOpen(Boolean(persisted.is_open));
    }
    hasRestoredContinuityRef.current = true;
  }, [continuityKey]);

  useEffect(() => {
    if (!hasRestoredContinuityRef.current) return;
    writeOverlayState(continuityKey, {
      is_open: isOpen,
    });
  }, [continuityKey, isOpen]);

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
              "absolute bottom-full mb-2 px-3 py-2 bg-card border border-purple-200 dark:border-purple-800 rounded-lg shadow-lg text-sm whitespace-nowrap",
              position === 'bottom-right' ? "right-0" : "left-0"
            )}
          >
            <div className="font-medium text-purple-700 dark:text-purple-300">AI Agent Chat</div>
            <div className="text-xs text-muted-foreground">Browser & Code Agents</div>
          </div>
        )}

        {/* Button */}
        <button
          onClick={() => setIsOpen(true)}
          onMouseEnter={() => setIsHovered(true)}
          onMouseLeave={() => setIsHovered(false)}
          className={cn(
            "group relative w-14 h-14 rounded-full shadow-lg transition-all duration-300",
            "bg-gradient-to-r from-purple-500 to-pink-500 hover:from-purple-600 hover:to-pink-600",
            "flex items-center justify-center",
            "hover:scale-110 hover:shadow-xl",
            "focus:outline-none focus:ring-4 focus:ring-purple-500/30"
          )}
        >
          <Sparkles className="w-6 h-6 text-white" />

          {/* Pulse animation */}
          <span className="absolute inset-0 rounded-full bg-purple-500/30 animate-ping" />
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
