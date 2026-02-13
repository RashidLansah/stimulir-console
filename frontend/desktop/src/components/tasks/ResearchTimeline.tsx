import React from 'react';
import { 
  CheckCircle2, 
  XCircle, 
  AlertCircle, 
  ChevronRight,
  Loader2 
} from 'lucide-react';
import { cn } from '@/lib/utils';

interface BrowserHistoryStep {
  type: string;
  description: string;
  screenshot_url?: string;
  step_number: number;
  url?: string;
  is_done?: boolean;
  error?: string;
  extracted_content?: string;
}

interface BrowserAttempt {
  attempt_number: number;
  history: BrowserHistoryStep[];
  research_confidence?: number;
  attempt_confidence?: number;
}

interface ResearchTimelineProps {
  attempts: BrowserAttempt[];
  selectedAttempt: number;
  selectedStep: number;
  onSelectStep: (stepIdx: number) => void;
  onHoverStep: (stepIdx: number) => void;
  isExecuting: boolean;
}

export function ResearchTimeline({
  attempts,
  selectedAttempt,
  selectedStep,
  onSelectStep,
  onHoverStep,
  isExecuting,
}: ResearchTimelineProps) {
  const attempt = attempts.find(a => a.attempt_number === selectedAttempt);
  const steps = attempt?.history || [];
  const attemptScore = attempt?.attempt_confidence ?? attempt?.research_confidence;

  const totalDuration = steps.length * 2.5; // Approximate
  const completedSteps = steps.filter(s => s.is_done || s.step_number < selectedStep + 1).length;

  return (
    <div className="h-full flex flex-col bg-card border-r border-border">
      {/* Header */}
      <div className="px-3 py-2 border-b border-border bg-secondary/30">
        <div className="flex items-center justify-between">
          <span className="text-xs font-medium text-muted-foreground uppercase tracking-wider">
            Execution Steps
          </span>
          <span className="text-[10px] text-muted-foreground">
            {steps.length} steps • {completedSteps}/{steps.length} done
          </span>
        </div>
        {typeof attemptScore === 'number' && (
          <p className="mt-1 text-[10px] text-muted-foreground">
            Attempt score: {(attemptScore * 100).toFixed(0)}%
          </p>
        )}
      </div>

      {/* Steps List */}
      <div className="flex-1 overflow-y-auto">
        {steps.length > 0 ? (
          <div className="py-2 space-y-0.5">
            {steps.map((step, index) => (
              <TimelineStepItem
                key={step.step_number}
                step={step}
                index={index}
                isSelected={index === selectedStep}
                isPast={index < selectedStep}
                isCurrent={index === selectedStep && isExecuting}
                onSelect={() => onSelectStep(index)}
                onHover={() => onHoverStep(index)}
                onHoverEnd={() => onHoverStep(selectedStep)}
              />
            ))}
          </div>
        ) : (
          <div className="flex items-center justify-center h-32">
            <p className="text-xs text-muted-foreground">No steps yet</p>
          </div>
        )}
      </div>

      {/* Footer Stats */}
      <div className="px-3 py-2 border-t border-border bg-secondary/30">
        <div className="flex items-center justify-between text-[10px] text-muted-foreground">
          <div className="flex items-center gap-3">
            <span className="flex items-center gap-1">
              <div className="w-1.5 h-1.5 rounded-full bg-green-500" />
              {steps.filter(s => s.is_done).length} done
            </span>
            {steps.some(s => s.error) && (
              <span className="flex items-center gap-1 text-red-500">
                <AlertCircle className="w-3 h-3" />
                {steps.filter(s => s.error).length} error
              </span>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

interface TimelineStepItemProps {
  step: BrowserHistoryStep;
  index: number;
  isSelected: boolean;
  isPast: boolean;
  isCurrent: boolean;
  onSelect: () => void;
  onHover: () => void;
  onHoverEnd: () => void;
}

function TimelineStepItem({
  step,
  index,
  isSelected,
  isPast,
  isCurrent,
  onSelect,
  onHover,
  onHoverEnd,
}: TimelineStepItemProps) {
  const hasScreenshot = !!step.screenshot_url;
  const hasError = !!step.error;
  const isComplete = !!step.is_done;

  return (
    <button
      onClick={onSelect}
      onMouseEnter={onHover}
      onMouseLeave={onHoverEnd}
      className={cn(
        "w-full flex items-center gap-2 px-3 py-2 text-left transition-all rounded-md",
        "hover:bg-accent",
        isSelected && "bg-accent ring-1 ring-primary",
        isCurrent && "animate-pulse bg-accent/50"
      )}
    >
      {/* Step Indicator */}
      <div className={cn(
        "relative flex-shrink-0 w-6 h-6 rounded-full flex items-center justify-center text-[10px] font-medium",
        isComplete 
          ? "bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400"
          : hasError
            ? "bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400"
            : "bg-secondary text-muted-foreground"
      )}>
        {isCurrent ? (
          <Loader2 className="w-3 h-3 animate-spin" />
        ) : isComplete ? (
          <CheckCircle2 className="w-3 h-3" />
        ) : hasError ? (
          <XCircle className="w-3 h-3" />
        ) : (
          <span>{index + 1}</span>
        )}
      </div>

      {/* Thumbnail Preview */}
      {hasScreenshot && (
        <div className="flex-shrink-0 w-8 h-8 rounded overflow-hidden border border-border bg-secondary">
          <img
            src={step.screenshot_url}
            alt=""
            className="w-full h-full object-cover"
          />
        </div>
      )}

      {/* Step Content */}
      <div className="flex-1 min-w-0">
        <p className={cn(
          "text-xs font-medium truncate",
          isSelected ? "text-foreground" : "text-muted-foreground",
          isComplete && "text-foreground"
        )}>
          {step.description || `Step ${index + 1}`}
        </p>
        {step.url && (
          <p className="text-[10px] text-muted-foreground/70 truncate">
            {step.url}
          </p>
        )}
      </div>

      {/* Status Icon */}
      <ChevronRight className={cn(
        "w-3 h-3 flex-shrink-0 transition-transform",
        isSelected && "rotate-90"
      )} />
    </button>
  );
}
