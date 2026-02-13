/**
 * AutoExecuteToggle Component
 * 
 * Toggle button for auto-execute mode in Agent Chat.
 * Shows double-play icon when enabled, single-play when disabled.
 */

import React from 'react';
import { cn } from '@/lib/utils';
import { PlayCircle } from 'lucide-react';

interface AutoExecuteToggleProps {
  enabled: boolean;
  onToggle: (enabled: boolean) => void;
  disabled?: boolean;
  className?: string;
}

// Double play icon for auto-execute mode
function DoublePlayIcon({ className }: { className?: string }) {
  return (
    <svg 
      className={className} 
      viewBox="0 0 24 24" 
      fill="currentColor" 
      stroke="none"
    >
      <path d="M4 4l10 8-10 8V4z" />
      <path d="M14 4l10 8-10 8V4z" />
    </svg>
  );
}

// Single play icon (outline style to differentiate)
function SinglePlayIcon({ className }: { className?: string }) {
  return (
    <svg 
      className={className} 
      viewBox="0 0 24 24" 
      fill="none" 
      stroke="currentColor" 
      strokeWidth="2"
      strokeLinecap="round" 
      strokeLinejoin="round"
    >
      <polygon points="5,3 19,12 5,21" />
    </svg>
  );
}

export function AutoExecuteToggle({ 
  enabled, 
  onToggle, 
  disabled,
  className 
}: AutoExecuteToggleProps) {
  return (
    <button
      type="button"
      onClick={() => onToggle(!enabled)}
      disabled={disabled}
      className={cn(
        "flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium transition-all",
        enabled 
          ? "bg-amber-500/20 text-amber-600 dark:text-amber-400 hover:bg-amber-500/30 border border-amber-500/30" 
          : "bg-secondary/50 text-muted-foreground hover:bg-secondary hover:text-foreground border border-transparent",
        disabled && "opacity-50 cursor-not-allowed",
        className
      )}
      title={enabled ? "Auto-execute enabled - actions will run automatically after countdown" : "Auto-execute disabled - actions require manual approval"}
    >
      {enabled ? (
        <>
          <DoublePlayIcon className="w-3.5 h-3.5" />
          <span>Auto</span>
        </>
      ) : (
        <>
          <SinglePlayIcon className="w-3.5 h-3.5" />
          <span>Manual</span>
        </>
      )}
    </button>
  );
}

// Compact version for inline display
export function AutoExecuteToggleCompact({ 
  enabled, 
  onToggle, 
  disabled,
  className 
}: AutoExecuteToggleProps) {
  return (
    <button
      type="button"
      onClick={() => onToggle(!enabled)}
      disabled={disabled}
      className={cn(
        "p-1.5 rounded-lg transition-all",
        enabled 
          ? "bg-amber-500/20 text-amber-600 dark:text-amber-400 hover:bg-amber-500/30" 
          : "text-muted-foreground hover:bg-secondary hover:text-foreground",
        disabled && "opacity-50 cursor-not-allowed",
        className
      )}
      title={enabled ? "Auto-execute ON" : "Auto-execute OFF"}
    >
      {enabled ? (
        <DoublePlayIcon className="w-4 h-4" />
      ) : (
        <SinglePlayIcon className="w-4 h-4" />
      )}
    </button>
  );
}

export default AutoExecuteToggle;
