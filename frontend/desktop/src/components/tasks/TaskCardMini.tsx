import React from 'react';
import { X } from 'lucide-react';
import { cn } from '@/lib/utils';
import type { ContextTaskAttachment } from '@/lib/agent-chat/context-pack';
import {
  deriveGrowthInsightSummary,
  deriveTaskPriority,
  formatCurrency,
  getConfidenceColor,
  getTypeColor,
  getTypeIcon,
  growthActionPillClasses,
  priorityPillClasses,
  type GrowthRecommendedAction,
  type TaskType,
} from './task-card-utils';

function statusPillClasses(status: string): string {
  switch (status) {
    case 'approved':
      return 'bg-green-100 text-green-700 border-green-200';
    case 'rejected':
      return 'bg-rose-100 text-rose-700 border-rose-200';
    case 'needs_context':
      return 'bg-amber-100 text-amber-800 border-amber-200';
    case 'failed':
      return 'bg-red-100 text-red-700 border-red-200';
    case 'leased':
      return 'bg-blue-100 text-blue-700 border-blue-200';
    case 'completed':
    case 'booked':
      return 'bg-slate-100 text-slate-700 border-slate-200';
    default:
      return 'bg-secondary text-muted-foreground border-border';
  }
}

export function TaskCardMini({
  task,
  className,
  onRemove,
}: {
  task: ContextTaskAttachment;
  className?: string;
  onRemove?: (taskId: string) => void;
}) {
  const confidence = typeof task.confidence === 'number' ? task.confidence : null;
  const confidenceColors = getConfidenceColor(confidence);
  const typeColor = getTypeColor(task.type as TaskType);
  const isGrowthTask = task.type === 'growth_signal' || task.type === 'growth_lead' || task.type === 'growth_task';
  const isEngineeringTask = task.type === 'engineering_linear_issue' || task.type === 'developer_task';
  const growthInsight = isGrowthTask
    ? deriveGrowthInsightSummary({
        intent_score: task.growth_intent_score,
        recommended_action: task.growth_recommended_action,
        pain_points_count: task.growth_pain_points_count,
        playbook_used: task.growth_playbook_used,
      })
    : null;
  const priority = isEngineeringTask
    ? deriveTaskPriority({
        type: task.type as TaskType,
        tags: task.tags,
        amount: task.amount,
        confidence,
        extractedData: {
          priority: task.priority_level,
        },
      })
    : null;
  const amountText = typeof task.amount === 'number' ? formatCurrency(task.amount, task.currency || 'GBP') : null;

  return (
    <div
      className={cn(
        'relative min-w-[220px] max-w-[260px] rounded-xl border bg-card p-3 shadow-sm',
        confidence ? confidenceColors.border : 'border-border',
        className
      )}
    >
      {onRemove && (
        <button
          type="button"
          onClick={() => onRemove(task.id)}
          className="absolute right-2 top-2 rounded-md p-1 text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
          aria-label="Remove from attached context"
          title="Remove"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      )}

      <div className="flex items-center justify-between gap-2">
        <div className={cn('flex items-center gap-1.5 rounded-lg px-2 py-0.5 text-[11px] font-semibold', typeColor)}>
          {getTypeIcon(task.type as TaskType, 'w-3.5 h-3.5')}
          <span className="capitalize">{task.type.replace('_', ' ')}</span>
        </div>
        <span className="text-[10px] font-medium text-muted-foreground">ID: {task.id.slice(0, 8)}</span>
      </div>

      <p className="mt-2 line-clamp-2 text-[13px] font-medium leading-snug text-foreground">{task.summary}</p>

      <div className="mt-2.5 flex items-center justify-between gap-2">
        {!isGrowthTask && !isEngineeringTask ? (
          <span className="text-[11px] font-semibold text-foreground/80">{amountText || '—'}</span>
        ) : isGrowthTask ? (
          <span
            className={cn(
              'inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-semibold',
              (growthActionPillClasses((growthInsight?.recommendedAction || 'monitor') as GrowthRecommendedAction).bg),
              (growthActionPillClasses((growthInsight?.recommendedAction || 'monitor') as GrowthRecommendedAction).text)
            )}
          >
            {(growthInsight?.recommendedAction || 'monitor').toUpperCase()}
            {typeof growthInsight?.intentScore === 'number' ? ` ${growthInsight.intentScore}` : ''}
          </span>
        ) : priority ? (
          <span className={cn('inline-flex items-center rounded-full border px-2 py-0.5 text-[10px] font-semibold', priorityPillClasses(priority.level))}>
            {priority.label}
          </span>
        ) : (
          <span className="text-[11px] font-semibold text-foreground/80">—</span>
        )}
        <span className={cn('rounded-full border px-2 py-0.5 text-[10px] font-semibold', statusPillClasses(task.status))}>
          {task.status.replace('_', ' ')}
        </span>
      </div>

      {confidence !== null && (
        <div className="mt-2">
          <div className="flex items-center justify-between text-[10px] font-medium text-muted-foreground">
            <span>Confidence</span>
            <span className={cn('font-semibold', confidenceColors.text)}>{Math.round(confidence)}%</span>
          </div>
          <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-muted">
            <div
              className={cn(
                'h-full rounded-full',
                confidence >= 90
                  ? 'bg-green-500'
                  : confidence >= 70
                    ? 'bg-yellow-500'
                    : confidence >= 50
                      ? 'bg-orange-500'
                      : 'bg-red-500'
              )}
              style={{ width: `${Math.max(0, Math.min(100, confidence))}%` }}
            />
          </div>
        </div>
      )}
    </div>
  );
}
