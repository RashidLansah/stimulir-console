/**
 * ActionProposalCard Component
 * Displays a proposed action from the AI with confirm/cancel buttons
 */

import React, { useState } from 'react';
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
  ListTodo,
} from 'lucide-react';
import type { ActionProposal, ActionType } from '@/lib/types/agent-chat';

interface ActionProposalCardProps {
  action: ActionProposal;
  onConfirm: (action: ActionProposal) => Promise<void>;
  onCancel: () => void;
  disabled?: boolean;
}

// Action type configuration
const ACTION_CONFIG: Record<ActionType, { icon: React.ElementType; color: string; label: string }> = {
  send_email: { icon: Mail, color: 'text-blue-500', label: 'Send Email' },
  send_linkedin_message: { icon: Linkedin, color: 'text-blue-600', label: 'LinkedIn Message' },
  send_twitter_dm: { icon: Twitter, color: 'text-sky-500', label: 'Twitter DM' },
  schedule_call: { icon: Calendar, color: 'text-green-500', label: 'Schedule Call' },
  post_linkedin: { icon: Linkedin, color: 'text-blue-600', label: 'Post to LinkedIn' },
  post_twitter: { icon: Twitter, color: 'text-sky-500', label: 'Post to Twitter' },
  post_reddit: { icon: MessageSquare, color: 'text-orange-500', label: 'Post to Reddit' },
  reply_to_thread: { icon: MessageSquare, color: 'text-purple-500', label: 'Reply to Thread' },
  update_lead_stage: { icon: ArrowRight, color: 'text-amber-500', label: 'Update Lead Stage' },
  assign_lead: { icon: UserPlus, color: 'text-green-500', label: 'Assign Lead' },
  create_lead: { icon: UserPlus, color: 'text-emerald-500', label: 'Create Lead' },
  enrich_lead: { icon: Search, color: 'text-indigo-500', label: 'Enrich Lead' },
  qualify_signal: { icon: Check, color: 'text-green-500', label: 'Qualify Signal' },
  dismiss_signal: { icon: X, color: 'text-red-500', label: 'Dismiss Signal' },
  generate_artifact: { icon: FileText, color: 'text-purple-500', label: 'Generate Content' },
  update_playbook: { icon: Sparkles, color: 'text-amber-500', label: 'Update Playbook' },
  attio_create_task: { icon: ListTodo, color: 'text-neutral-700', label: 'Attio Follow-up Task' },

  notion_create_page: { icon: FileText, color: 'text-neutral-700', label: 'Notion: Create Page' },
  notion_append_blocks: { icon: MessageSquare, color: 'text-neutral-700', label: 'Notion: Append Blocks' },
  notion_update_page: { icon: ArrowRight, color: 'text-neutral-700', label: 'Notion: Update Page' },
  notion_add_database_item: { icon: FileText, color: 'text-neutral-700', label: 'Notion: Add DB Item' },
};

export function ActionProposalCard({ action, onConfirm, onCancel, disabled }: ActionProposalCardProps) {
  const [isExecuting, setIsExecuting] = useState(false);
  const [executed, setExecuted] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const config = ACTION_CONFIG[action.action_type] || {
    icon: AlertCircle,
    color: 'text-gray-500',
    label: action.action_type,
  };
  const Icon = config.icon;

  const handleConfirm = async () => {
    setIsExecuting(true);
    setError(null);
    try {
      await onConfirm(action);
      setExecuted(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Action failed');
    } finally {
      setIsExecuting(false);
    }
  };

  // Render payload details based on action type
  const renderPayloadDetails = () => {
    const { payload } = action;
    
    switch (action.action_type) {
      case 'send_email':
        return (
          <div className="space-y-2 text-sm">
            {payload.to && (
              <div><span className="text-muted-foreground">To:</span> {payload.to}</div>
            )}
            {payload.subject && (
              <div><span className="text-muted-foreground">Subject:</span> {payload.subject}</div>
            )}
            {payload.body && (
              <div className="mt-2 p-2 bg-secondary/50 rounded text-xs whitespace-pre-wrap max-h-32 overflow-y-auto">
                {payload.body}
              </div>
            )}
          </div>
        );
      
      case 'send_linkedin_message':
        return (
          <div className="space-y-2 text-sm">
            {payload.to && (
              <div><span className="text-muted-foreground">To:</span> {payload.to}</div>
            )}
            {payload.message && (
              <div className="mt-2 p-2 bg-secondary/50 rounded text-xs whitespace-pre-wrap max-h-32 overflow-y-auto">
                {payload.message}
              </div>
            )}
          </div>
        );
      
      case 'update_lead_stage':
        return (
          <div className="space-y-1 text-sm">
            {payload.from_stage && (
              <div><span className="text-muted-foreground">From:</span> {payload.from_stage}</div>
            )}
            {payload.to_stage && (
              <div><span className="text-muted-foreground">To:</span> {payload.to_stage}</div>
            )}
          </div>
        );

      case 'attio_create_task':
        return (
          <div className="space-y-2 text-sm">
            {payload.company_name && (
              <div>
                <span className="text-muted-foreground">Company:</span> {payload.company_name}
              </div>
            )}
            {payload.title && (
              <div>
                <span className="text-muted-foreground">Task:</span> {payload.title}
              </div>
            )}
            {payload.due_in_days && (
              <div>
                <span className="text-muted-foreground">Due in:</span> {payload.due_in_days} day{Number(payload.due_in_days) === 1 ? '' : 's'}
              </div>
            )}
            {payload.source_task_summary && (
              <div className="mt-2 p-2 bg-secondary/50 rounded text-xs whitespace-pre-wrap max-h-32 overflow-y-auto">
                {String(payload.source_task_summary).slice(0, 240)}
              </div>
            )}
          </div>
        );

      case 'notion_create_page':
      case 'notion_append_blocks':
      case 'notion_update_page':
      case 'notion_add_database_item':
        return (
          <div className="space-y-2 text-sm">
            {payload?.target?.object && (
              <div>
                <span className="text-muted-foreground">Target:</span>{' '}
                {payload.target.object} {payload.target.id ? `(${String(payload.target.id).slice(0, 8)}...)` : ''}
              </div>
            )}
            {(payload?.page_title || payload?.item_title) && (
              <div>
                <span className="text-muted-foreground">Title:</span> {payload.page_title || payload.item_title}
              </div>
            )}
            {payload?.content_markdown && (
              <div className="mt-2 p-2 bg-secondary/50 rounded text-xs whitespace-pre-wrap max-h-32 overflow-y-auto">
                {String(payload.content_markdown).slice(0, 1200)}
              </div>
            )}
          </div>
        );
      
      default:
        // Generic payload display
        return (
          <div className="space-y-1 text-sm">
            {Object.entries(payload).slice(0, 3).map(([key, value]) => (
              <div key={key}>
                <span className="text-muted-foreground capitalize">{key.replace(/_/g, ' ')}:</span>{' '}
                {typeof value === 'string' ? value.slice(0, 100) : JSON.stringify(value).slice(0, 50)}
              </div>
            ))}
          </div>
        );
    }
  };

  if (executed) {
    return (
      <div className="border border-green-500/30 bg-green-500/10 rounded-lg p-4">
        <div className="flex items-center gap-2 text-green-600">
          <Check className="w-5 h-5" />
          <span className="font-medium">Action Executed</span>
        </div>
        <p className="text-sm text-muted-foreground mt-1">{action.title}</p>
      </div>
    );
  }

  return (
    <div className={cn(
      "border rounded-lg overflow-hidden",
      error ? "border-red-500/30 bg-red-500/5" : "border-amber-500/30 bg-amber-500/5"
    )}>
      {/* Header */}
      <div className="flex items-center gap-3 px-4 py-3 border-b border-amber-500/20 bg-amber-500/10">
        <div className={cn("p-2 rounded-full bg-background", config.color)}>
          <Icon className="w-4 h-4" />
        </div>
        <div className="flex-1 min-w-0">
          <div className="font-medium text-sm">{config.label}</div>
          <div className="text-xs text-muted-foreground truncate">{action.title}</div>
        </div>
        <div className="text-xs text-muted-foreground">
          {Math.round(action.confidence * 100)}% confidence
        </div>
      </div>

      {/* Body */}
      <div className="p-4 space-y-3">
        {/* Description */}
        <p className="text-sm text-muted-foreground">{action.description}</p>

        {/* Payload details */}
        {renderPayloadDetails()}

        {/* Reasoning */}
        {action.reasoning && (
          <div className="text-xs text-muted-foreground italic border-l-2 border-amber-500/30 pl-2">
            {action.reasoning}
          </div>
        )}

        {/* Error message */}
        {error && (
          <div className="flex items-center gap-2 text-red-500 text-sm">
            <AlertCircle className="w-4 h-4" />
            {error}
          </div>
        )}
      </div>

      {/* Actions */}
      <div className="flex items-center gap-2 px-4 py-3 border-t border-amber-500/20 bg-background">
        <button
          onClick={handleConfirm}
          disabled={disabled || isExecuting}
          className={cn(
            "flex-1 flex items-center justify-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition-colors",
            "bg-amber-500 text-white hover:bg-amber-600",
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
              Confirm & Execute
            </>
          )}
        </button>
        <button
          onClick={onCancel}
          disabled={disabled || isExecuting}
          className={cn(
            "px-4 py-2 rounded-lg text-sm font-medium transition-colors",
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

export default ActionProposalCard;
