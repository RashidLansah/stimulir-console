/**
 * AutoModeActionCard Component
 * 
 * Displays action proposals from Auto mode with:
 * - Action details (type, target, payload)
 * - Confidence indicator
 * - Auto-execute countdown (when enabled)
 * - Approve/Cancel buttons
 */

import React, { useState, useEffect, useRef } from 'react';
import { cn } from '@/lib/utils';
import {
  Mail,
  Linkedin,
  Twitter,
  Calendar,
  ArrowRight,
  UserPlus,
  Search,
  Check,
  X,
  AlertCircle,
  Loader2,
  MessageSquare,
  FileText,
  Sparkles,
  Code,
  Database,
  PlayCircle,
  PauseCircle,
  Globe,
  Target,
  Clock,
} from 'lucide-react';
import type { AutoModeActionProposal } from '@/lib/api/agent-chat';

interface AutoModeActionCardProps {
  action: AutoModeActionProposal;
  autoExecuteEnabled: boolean;
  autoExecuteDelay?: number; // milliseconds
  onApprove: (action: AutoModeActionProposal, autoExecuted: boolean) => Promise<void>;
  onCancel: (action: AutoModeActionProposal) => void;
  onStopAutoExecute?: () => void;
  disabled?: boolean;
}

// Action type configuration with icons and colors
const ACTION_CONFIG: Record<string, { icon: React.ElementType; color: string; label: string; category: string }> = {
  // Browser actions
  send_linkedin_message: { icon: Linkedin, color: 'text-blue-600', label: 'LinkedIn Message', category: 'browser' },
  send_email: { icon: Mail, color: 'text-blue-500', label: 'Send Email', category: 'browser' },
  send_twitter_dm: { icon: Twitter, color: 'text-sky-500', label: 'Twitter DM', category: 'browser' },
  research_company: { icon: Search, color: 'text-purple-500', label: 'Research Company', category: 'browser' },
  research_person: { icon: Search, color: 'text-purple-500', label: 'Research Person', category: 'browser' },
  scrape_website: { icon: Globe, color: 'text-green-500', label: 'Scrape Website', category: 'browser' },
  post_linkedin: { icon: Linkedin, color: 'text-blue-600', label: 'Post to LinkedIn', category: 'browser' },
  post_twitter: { icon: Twitter, color: 'text-sky-500', label: 'Post to Twitter', category: 'browser' },
  
  // Code actions
  generate_script: { icon: Code, color: 'text-green-500', label: 'Generate Script', category: 'code' },
  run_code: { icon: Code, color: 'text-green-500', label: 'Run Code', category: 'code' },
  analyze_data: { icon: Database, color: 'text-indigo-500', label: 'Analyze Data', category: 'code' },
  export_data: { icon: FileText, color: 'text-amber-500', label: 'Export Data', category: 'code' },
  transform_data: { icon: Database, color: 'text-indigo-500', label: 'Transform Data', category: 'code' },
  
  // Data actions
  update_lead: { icon: UserPlus, color: 'text-amber-500', label: 'Update Lead', category: 'data' },
  create_lead: { icon: UserPlus, color: 'text-emerald-500', label: 'Create Lead', category: 'data' },
  qualify_signal: { icon: Check, color: 'text-green-500', label: 'Qualify Signal', category: 'data' },
  dismiss_signal: { icon: X, color: 'text-red-500', label: 'Dismiss Signal', category: 'data' },
  create_artifact: { icon: FileText, color: 'text-purple-500', label: 'Create Artifact', category: 'data' },
  update_lead_stage: { icon: ArrowRight, color: 'text-amber-500', label: 'Update Stage', category: 'data' },
};

// Category colors for the card border
const CATEGORY_COLORS: Record<string, string> = {
  browser: 'border-blue-500/30 bg-blue-500/5',
  code: 'border-green-500/30 bg-green-500/5',
  data: 'border-amber-500/30 bg-amber-500/5',
  unknown: 'border-gray-500/30 bg-gray-500/5',
};

// Double play icon for auto-execute
function DoublePlayIcon({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <polygon points="5,3 15,12 5,21" />
      <polygon points="14,3 24,12 14,21" />
    </svg>
  );
}

export function AutoModeActionCard({
  action,
  autoExecuteEnabled,
  autoExecuteDelay = 3000,
  onApprove,
  onCancel,
  onStopAutoExecute,
  disabled,
}: AutoModeActionCardProps) {
  const [isExecuting, setIsExecuting] = useState(false);
  const [executed, setExecuted] = useState(false);
  const [cancelled, setCancelled] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [countdown, setCountdown] = useState<number | null>(null);
  const countdownRef = useRef<NodeJS.Timeout | null>(null);
  const autoExecuteRef = useRef<NodeJS.Timeout | null>(null);

  const config = ACTION_CONFIG[action.action_type] || {
    icon: AlertCircle,
    color: 'text-gray-500',
    label: action.action_type,
    category: 'unknown',
  };
  const Icon = config.icon;
  const categoryColor = CATEGORY_COLORS[config.category] || CATEGORY_COLORS.unknown;

  // Handle auto-execute countdown
  useEffect(() => {
    if (autoExecuteEnabled && action.auto_execute_eligible && !executed && !cancelled && !isExecuting) {
      // Start countdown
      const totalSeconds = Math.ceil(autoExecuteDelay / 1000);
      setCountdown(totalSeconds);

      // Countdown timer
      countdownRef.current = setInterval(() => {
        setCountdown(prev => {
          if (prev === null || prev <= 1) {
            return null;
          }
          return prev - 1;
        });
      }, 1000);

      // Auto-execute timer
      autoExecuteRef.current = setTimeout(() => {
        handleApprove(true);
      }, autoExecuteDelay);

      return () => {
        if (countdownRef.current) clearInterval(countdownRef.current);
        if (autoExecuteRef.current) clearTimeout(autoExecuteRef.current);
      };
    }
  }, [autoExecuteEnabled, action.auto_execute_eligible, executed, cancelled, isExecuting]);

  const stopAutoExecute = () => {
    if (countdownRef.current) clearInterval(countdownRef.current);
    if (autoExecuteRef.current) clearTimeout(autoExecuteRef.current);
    setCountdown(null);
    onStopAutoExecute?.();
  };

  const handleApprove = async (autoExecuted: boolean = false) => {
    // Stop any running countdown
    if (countdownRef.current) clearInterval(countdownRef.current);
    if (autoExecuteRef.current) clearTimeout(autoExecuteRef.current);
    setCountdown(null);

    setIsExecuting(true);
    setError(null);
    
    try {
      await onApprove(action, autoExecuted);
      setExecuted(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Action failed');
    } finally {
      setIsExecuting(false);
    }
  };

  const handleCancel = () => {
    // Stop any running countdown
    if (countdownRef.current) clearInterval(countdownRef.current);
    if (autoExecuteRef.current) clearTimeout(autoExecuteRef.current);
    setCountdown(null);
    
    setCancelled(true);
    onCancel(action);
  };

  // Render payload details based on action type
  const renderPayloadDetails = () => {
    const { payload } = action;
    
    if (action.action_type === 'send_email' || action.action_type === 'send_linkedin_message') {
      return (
        <div className="space-y-2 text-sm">
          {(payload.to || action.target_name) && (
            <div className="flex items-center gap-2">
              <span className="text-muted-foreground min-w-16">To:</span>
              <span className="font-medium">{payload.to || action.target_name}</span>
            </div>
          )}
          {payload.subject && (
            <div className="flex items-start gap-2">
              <span className="text-muted-foreground min-w-16">Subject:</span>
              <span>{payload.subject}</span>
            </div>
          )}
          {(payload.body || payload.message) && (
            <div className="mt-2 p-3 bg-secondary/50 rounded-lg text-xs whitespace-pre-wrap max-h-32 overflow-y-auto border border-border/50">
              {payload.body || payload.message}
            </div>
          )}
        </div>
      );
    }
    
    if (action.action_type.includes('code') || action.action_type === 'generate_script') {
      return (
        <div className="space-y-2 text-sm">
          {payload.description && (
            <div className="text-muted-foreground">{payload.description}</div>
          )}
          {payload.code && (
            <pre className="mt-2 p-3 bg-secondary/50 rounded-lg text-xs overflow-x-auto max-h-32 border border-border/50 font-mono">
              {payload.code}
            </pre>
          )}
        </div>
      );
    }
    
    // Generic payload display
    const displayKeys = Object.keys(payload).filter(k => 
      !['id', 'type', 'target_id', 'target_type'].includes(k) && payload[k]
    );
    
    if (displayKeys.length === 0) return null;
    
    return (
      <div className="space-y-1 text-sm">
        {displayKeys.slice(0, 4).map(key => (
          <div key={key} className="flex items-start gap-2">
            <span className="text-muted-foreground capitalize min-w-20">
              {key.replace(/_/g, ' ')}:
            </span>
            <span className="truncate">
              {typeof payload[key] === 'string' 
                ? payload[key].slice(0, 100) 
                : JSON.stringify(payload[key]).slice(0, 50)}
            </span>
          </div>
        ))}
      </div>
    );
  };

  // Completed state
  if (executed) {
    return (
      <div className="border border-green-500/30 bg-green-500/10 rounded-xl p-4">
        <div className="flex items-center gap-2 text-green-600 dark:text-green-400">
          <Check className="w-5 h-5" />
          <span className="font-medium">Action Executed</span>
        </div>
        <p className="text-sm text-muted-foreground mt-1">{action.title}</p>
      </div>
    );
  }

  // Cancelled state
  if (cancelled) {
    return (
      <div className="border border-gray-500/30 bg-gray-500/10 rounded-xl p-4 opacity-60">
        <div className="flex items-center gap-2 text-muted-foreground">
          <X className="w-5 h-5" />
          <span className="font-medium">Action Cancelled</span>
        </div>
        <p className="text-sm text-muted-foreground mt-1">{action.title}</p>
      </div>
    );
  }

  return (
    <div className={cn(
      "border rounded-xl overflow-hidden transition-all",
      error ? "border-red-500/30 bg-red-500/5" : categoryColor
    )}>
      {/* Header */}
      <div className={cn(
        "flex items-center gap-3 px-4 py-3 border-b",
        config.category === 'browser' && "border-blue-500/20 bg-blue-500/10",
        config.category === 'code' && "border-green-500/20 bg-green-500/10",
        config.category === 'data' && "border-amber-500/20 bg-amber-500/10",
      )}>
        <div className={cn("p-2 rounded-lg bg-background shadow-sm", config.color)}>
          <Icon className="w-4 h-4" />
        </div>
        <div className="flex-1 min-w-0">
          <div className="font-medium text-sm flex items-center gap-2">
            {config.label}
            {config.category === 'browser' && (
              <span className="text-xs px-1.5 py-0.5 bg-blue-100 dark:bg-blue-900/30 text-blue-600 dark:text-blue-400 rounded">
                Browser
              </span>
            )}
            {config.category === 'code' && (
              <span className="text-xs px-1.5 py-0.5 bg-green-100 dark:bg-green-900/30 text-green-600 dark:text-green-400 rounded">
                Code
              </span>
            )}
          </div>
          <div className="text-xs text-muted-foreground truncate">{action.title}</div>
        </div>
        
        {/* Confidence indicator */}
        <div className="flex items-center gap-2">
          <div className="text-xs text-muted-foreground flex items-center gap-1">
            <Target className="w-3 h-3" />
            {Math.round(action.confidence * 100)}%
          </div>
        </div>
      </div>

      {/* Body */}
      <div className="p-4 space-y-3">
        {/* Description */}
        <p className="text-sm text-muted-foreground">{action.description}</p>

        {/* Target info */}
        {action.target_name && (
          <div className="flex items-center gap-2 text-sm">
            <span className="text-muted-foreground">Target:</span>
            <span className="font-medium">{action.target_name}</span>
          </div>
        )}

        {/* Payload details */}
        {renderPayloadDetails()}

        {/* Reasoning */}
        {action.reasoning && (
          <div className="text-xs text-muted-foreground italic border-l-2 border-primary/30 pl-3 py-1">
            {action.reasoning}
          </div>
        )}

        {/* Error message */}
        {error && (
          <div className="flex items-center gap-2 text-red-500 text-sm p-2 bg-red-500/10 rounded-lg">
            <AlertCircle className="w-4 h-4 flex-shrink-0" />
            {error}
          </div>
        )}
      </div>

      {/* Auto-execute countdown */}
      {countdown !== null && autoExecuteEnabled && (
        <div className="px-4 py-2 bg-amber-500/10 border-t border-amber-500/20 flex items-center justify-between">
          <div className="flex items-center gap-2 text-amber-600 dark:text-amber-400">
            <DoublePlayIcon className="w-4 h-4" />
            <span className="text-sm font-medium">
              Auto-executing in {countdown}s...
            </span>
          </div>
          <button
            onClick={stopAutoExecute}
            className="flex items-center gap-1 px-2 py-1 text-xs bg-amber-500/20 hover:bg-amber-500/30 text-amber-700 dark:text-amber-300 rounded transition-colors"
          >
            <PauseCircle className="w-3 h-3" />
            Stop
          </button>
        </div>
      )}

      {/* Actions */}
      <div className="flex items-center gap-2 px-4 py-3 border-t border-border/50 bg-background/50">
        <button
          onClick={() => handleApprove(false)}
          disabled={disabled || isExecuting}
          className={cn(
            "flex-1 flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg text-sm font-medium transition-all",
            config.category === 'browser' && "bg-blue-500 hover:bg-blue-600 text-white",
            config.category === 'code' && "bg-green-500 hover:bg-green-600 text-white",
            config.category === 'data' && "bg-amber-500 hover:bg-amber-600 text-white",
            config.category === 'unknown' && "bg-primary hover:bg-primary/90 text-primary-foreground",
            "disabled:opacity-50 disabled:cursor-not-allowed"
          )}
        >
          {isExecuting ? (
            <>
              <Loader2 className="w-4 h-4 animate-spin" />
              Executing...
            </>
          ) : (
            <>
              <Check className="w-4 h-4" />
              Approve & Execute
            </>
          )}
        </button>
        <button
          onClick={handleCancel}
          disabled={disabled || isExecuting}
          className={cn(
            "px-4 py-2.5 rounded-lg text-sm font-medium transition-colors",
            "border border-border hover:bg-secondary",
            "disabled:opacity-50 disabled:cursor-not-allowed"
          )}
        >
          Cancel
        </button>
      </div>
    </div>
  );
}

export default AutoModeActionCard;
