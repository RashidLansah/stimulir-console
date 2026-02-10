import React from 'react';
import { CheckCircle2, XCircle, Clock, ArrowRight, RefreshCw, LogIn, Building2, Search, FileCheck, AlertCircle } from 'lucide-react';
import { cn } from '@/lib/utils';

interface TimelineStep {
  step_number: number;
  action: string;
  success: boolean;
  duration_ms: number;
  url?: string;
  error?: string;
  data?: Record<string, any>;
}

interface ExecutionTimelineProps {
  timeline: TimelineStep[];
  flow_name?: string;
  className?: string;
}

const actionIcons: Record<string, React.ReactNode> = {
  navigate: <LogIn className="w-4 h-4" />,
  click: <ArrowRight className="w-4 h-4" />,
  fill: <FileCheck className="w-4 h-4" />,
  wait_for_selector: <Clock className="w-4 h-4" />,
  wait_for_render: <RefreshCw className="w-4 h-4" />,
  check_login_state: <Building2 className="w-4 h-4" />,
  check_form_elements: <Search className="w-4 h-4" />,
  find_transaction: <Search className="w-4 h-4" />,
  check_existing_match: <FileCheck className="w-4 h-4" />,
};

const actionLabels: Record<string, string> = {
  navigate: 'Navigate',
  click: 'Click',
  fill: 'Fill Input',
  wait_for_selector: 'Wait for Element',
  wait_for_render: 'Wait for Page Load',
  check_login_state: 'Check Login Status',
  check_form_elements: 'Find Form Fields',
  find_transaction: 'Find Transaction',
  check_existing_match: 'Check for Match',
};

export function ExecutionTimeline({ timeline, flow_name, className }: ExecutionTimelineProps) {
  // Group steps by flow phase
  const loginSteps = timeline.filter(s => s.step_number <= 7);
  const reconciliationSteps = timeline.filter(s => s.step_number > 7);
  
  const totalDuration = timeline.reduce((acc, step) => acc + step.duration_ms, 0);
  const successCount = timeline.filter(s => s.success).length;
  const failedSteps = timeline.filter(s => !s.success);

  return (
    <div className={cn("space-y-6", className)}>
      {/* Header Stats */}
      <div className="flex items-center justify-between p-4 bg-muted rounded-lg">
        <div className="flex items-center gap-4">
          <div className="text-sm">
            <span className="text-muted-foreground">Total Steps:</span>
            <span className="ml-1 font-medium">{timeline.length}</span>
          </div>
          <div className="text-sm">
            <span className="text-muted-foreground">Duration:</span>
            <span className="ml-1 font-medium">{(totalDuration / 1000).toFixed(1)}s</span>
          </div>
          <div className="text-sm">
            <span className="text-muted-foreground">Success Rate:</span>
            <span className={cn(
              "ml-1 font-medium",
              successCount === timeline.length ? "text-green-600" : "text-yellow-600"
            )}>
              {successCount}/{timeline.length}
            </span>
          </div>
        </div>
        {failedSteps.length > 0 && (
          <div className="flex items-center gap-2 text-red-600 text-sm">
            <AlertCircle className="w-4 h-4" />
            <span>{failedSteps.length} step(s) failed</span>
          </div>
        )}
      </div>

      {/* Phase 1: Xero Login */}
      <div className="space-y-3">
        <div className="flex items-center gap-2 text-sm font-medium text-muted-foreground uppercase tracking-wide">
          <LogIn className="w-4 h-4" />
          Phase 1: Xero Login
          {loginSteps.every(s => s.success) && (
            <CheckCircle2 className="w-4 h-4 text-green-500" />
          )}
        </div>
        
        <div className="relative">
          {/* Connection Line */}
          <div className="absolute left-4 top-0 bottom-0 w-0.5 bg-border" />
          
          {/* Steps */}
          <div className="space-y-2">
            {loginSteps.map((step, index) => (
              <TimelineStepItem 
                key={step.step_number} 
                step={step} 
                isLast={index === loginSteps.length - 1}
              />
            ))}
          </div>
        </div>
      </div>

      {/* Phase 2: Bank Reconciliation (if applicable) */}
      {reconciliationSteps.length > 0 && (
        <div className="space-y-3">
          <div className="flex items-center gap-2 text-sm font-medium text-muted-foreground uppercase tracking-wide">
            <Building2 className="w-4 h-4" />
            Phase 2: Bank Reconciliation
            {reconciliationSteps.every(s => s.success) && (
              <CheckCircle2 className="w-4 h-4 text-green-500" />
            )}
          </div>
          
          <div className="relative">
            {/* Connection Line */}
            <div className="absolute left-4 top-0 bottom-0 w-0.5 bg-border" />
            
            {/* Steps */}
            <div className="space-y-2">
              {reconciliationSteps.map((step, index) => (
                <TimelineStepItem 
                  key={step.step_number} 
                  step={step}
                  isLast={index === reconciliationSteps.length - 1}
                />
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Error Details */}
      {failedSteps.length > 0 && (
        <div className="p-4 bg-red-50 border border-red-200 rounded-lg">
          <h4 className="text-sm font-medium text-red-800 mb-2">Failed Steps</h4>
          <div className="space-y-2">
            {failedSteps.map(step => (
              <div key={step.step_number} className="text-sm text-red-700">
                <span className="font-medium">Step {step.step_number}:</span>
                <span className="ml-1">{actionLabels[step.action] || step.action}</span>
                {step.error && (
                  <p className="mt-1 text-red-600 text-xs">{step.error}</p>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function TimelineStepItem({ step, isLast }: { step: TimelineStep; isLast: boolean }) {
  const isSuccess = step.success;
  const Icon = actionIcons[step.action] || <ArrowRight className="w-4 h-4" />;
  const label = actionLabels[step.action] || step.action;
  
  return (
    <div className={cn(
      "relative flex items-start gap-3 p-3 rounded-lg transition-colors",
      isSuccess ? "bg-green-50/50" : "bg-red-50/50",
      "hover:bg-accent/50"
    )}>
      {/* Step Indicator */}
      <div className={cn(
        "relative z-10 flex items-center justify-center w-8 h-8 rounded-full border-2 shrink-0",
        isSuccess 
          ? "bg-green-100 border-green-500 text-green-700" 
          : "bg-red-100 border-red-500 text-red-700"
      )}>
        {isSuccess ? (
          <CheckCircle2 className="w-4 h-4" />
        ) : (
          <XCircle className="w-4 h-4" />
        )}
      </div>
      
      {/* Step Content */}
      <div className="flex-1 min-w-0">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <span className="text-muted-foreground">{Icon}</span>
            <span className="font-medium text-sm">{label}</span>
          </div>
          <span className="text-xs text-muted-foreground">
            {(step.duration_ms / 1000).toFixed(2)}s
          </span>
        </div>
        
        {/* Step Details */}
        <div className="mt-1 text-xs text-muted-foreground space-y-1">
          {step.url && (
            <div className="truncate">{step.url}</div>
          )}
          {step.data && Object.keys(step.data).length > 0 && (
            <div className="text-xs">
              {Object.entries(step.data).map(([key, value]) => (
                <span key={key} className="mr-2">
                  {key}: {String(value)}
                </span>
              ))}
            </div>
          )}
          {step.error && (
            <div className="text-red-600 text-xs mt-1">{step.error}</div>
          )}
        </div>
      </div>
      
      {/* Step Number Badge */}
      <div className="shrink-0 text-xs text-muted-foreground font-mono">
        #{step.step_number.toString().padStart(2, '0')}
      </div>
    </div>
  );
}
