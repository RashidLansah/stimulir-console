import React, { useState } from 'react';
import { cn } from '@/lib/utils';
import type { CapabilityInvocationRecord } from '@/lib/api/capabilities';
import {
  AlertCircle,
  ArrowLeft,
  ArrowRight,
  ChevronDown,
  ChevronRight,
  Clock,
  Copy,
  Hash,
  Link2,
} from 'lucide-react';

interface InvocationDetailProps {
  invocation: CapabilityInvocationRecord;
  /** Navigate to a sibling chain step by invocation id. */
  onNavigateToStep?: (invocationId: string) => void;
  /** All invocations in the same chain, sorted by step_number. */
  chainSiblings?: CapabilityInvocationRecord[];
  className?: string;
}

function JsonSection({
  label,
  data,
  defaultCollapsed = false,
}: {
  label: string;
  data: Record<string, any> | null | undefined;
  defaultCollapsed?: boolean;
}) {
  const [collapsed, setCollapsed] = useState(defaultCollapsed);

  if (!data || Object.keys(data).length === 0) return null;

  const jsonStr = JSON.stringify(data, null, 2);

  return (
    <div>
      <button
        onClick={() => setCollapsed(!collapsed)}
        className="flex items-center gap-1.5 text-sm font-medium text-foreground hover:text-primary transition-colors"
      >
        {collapsed ? (
          <ChevronRight className="h-4 w-4 text-muted-foreground" />
        ) : (
          <ChevronDown className="h-4 w-4 text-muted-foreground" />
        )}
        {label}
        <span className="text-xs text-muted-foreground font-normal">
          ({Object.keys(data).length} keys)
        </span>
      </button>
      {!collapsed && (
        <div className="relative mt-2">
          <button
            onClick={() => navigator.clipboard.writeText(jsonStr)}
            className="absolute top-2 right-2 p-1 rounded hover:bg-secondary transition-colors text-muted-foreground hover:text-foreground"
            title="Copy JSON"
          >
            <Copy className="h-3 w-3" />
          </button>
          <pre className="font-mono text-xs bg-secondary/50 p-3 rounded-lg overflow-x-auto max-h-64 whitespace-pre-wrap break-words">
            {jsonStr}
          </pre>
        </div>
      )}
    </div>
  );
}

function KeyValueRow({
  label,
  value,
  mono = false,
}: {
  label: string;
  value: string | null | undefined;
  mono?: boolean;
}) {
  if (!value) return null;
  return (
    <div className="flex items-baseline gap-3">
      <span className="text-xs text-muted-foreground whitespace-nowrap min-w-[100px]">
        {label}:
      </span>
      <span className={cn('text-xs break-all', mono && 'font-mono')}>
        {value}
      </span>
    </div>
  );
}

interface UiEvent {
  type: string;
  timestamp?: string;
  [key: string]: any;
}

function UiEventsTimeline({ events }: { events: UiEvent[] }) {
  if (!events || events.length === 0) return null;

  return (
    <div>
      <h4 className="text-sm font-medium mb-2 flex items-center gap-1.5">
        <Clock className="h-4 w-4 text-muted-foreground" />
        UI Events ({events.length})
      </h4>
      <div className="space-y-1 max-h-48 overflow-y-auto">
        {events.map((event, idx) => (
          <div
            key={idx}
            className="flex items-start gap-3 p-2 rounded bg-secondary/30 text-sm"
          >
            <span className="text-xs text-muted-foreground w-5 shrink-0">
              {idx + 1}
            </span>
            <div className="flex-1 min-w-0">
              <div className="flex items-center gap-2">
                <span className="text-xs font-medium text-foreground">
                  {event.type}
                </span>
                {event.timestamp && (
                  <span className="text-xs text-muted-foreground">
                    {new Date(event.timestamp).toLocaleTimeString()}
                  </span>
                )}
              </div>
              {Object.keys(event).filter((k) => k !== 'type' && k !== 'timestamp').length > 0 && (
                <details className="mt-1">
                  <summary className="text-xs text-muted-foreground cursor-pointer hover:text-foreground">
                    View payload
                  </summary>
                  <pre className="text-xs mt-1 bg-secondary/50 p-2 rounded overflow-x-auto max-h-24 font-mono">
                    {JSON.stringify(
                      Object.fromEntries(
                        Object.entries(event).filter(([k]) => k !== 'type' && k !== 'timestamp')
                      ),
                      null,
                      2
                    )}
                  </pre>
                </details>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

export function InvocationDetail({
  invocation,
  onNavigateToStep,
  chainSiblings = [],
  className,
}: InvocationDetailProps) {
  const uiEvents: UiEvent[] = Array.isArray(invocation.ui_state?.events)
    ? invocation.ui_state.events
    : [];

  const currentStepIdx = chainSiblings.findIndex((s) => s.id === invocation.id);
  const prevStep = currentStepIdx > 0 ? chainSiblings[currentStepIdx - 1] : null;
  const nextStep =
    currentStepIdx >= 0 && currentStepIdx < chainSiblings.length - 1
      ? chainSiblings[currentStepIdx + 1]
      : null;

  const duration =
    invocation.completed_at && invocation.created_at
      ? new Date(invocation.completed_at).getTime() - new Date(invocation.created_at).getTime()
      : null;

  return (
    <div className={cn('border-t border-border', className)}>
      {/* Error banner */}
      {invocation.error && (
        <div className="p-4 bg-rose-500/10 border-b border-rose-500/20">
          <div className="flex items-start gap-2 text-sm">
            <AlertCircle className="h-4 w-4 text-rose-400 mt-0.5 shrink-0" />
            <div>
              <span className="font-medium text-rose-400">Error:</span>
              <p className="text-rose-300 mt-0.5 whitespace-pre-wrap break-words font-mono text-xs">
                {invocation.error}
              </p>
            </div>
          </div>
        </div>
      )}

      {/* Metadata grid */}
      <div className="p-4 space-y-2 border-b border-border bg-secondary/20">
        <KeyValueRow label="Invocation ID" value={invocation.id} mono />
        <KeyValueRow label="Created by" value={invocation.created_by} mono />
        <KeyValueRow label="Created at" value={new Date(invocation.created_at).toLocaleString()} />
        {invocation.completed_at && (
          <KeyValueRow
            label="Completed at"
            value={new Date(invocation.completed_at).toLocaleString()}
          />
        )}
        {duration !== null && (
          <KeyValueRow
            label="Duration"
            value={duration < 1000 ? `${duration}ms` : `${(duration / 1000).toFixed(2)}s`}
          />
        )}
        {invocation.confirmed_at && (
          <KeyValueRow
            label="Confirmed at"
            value={new Date(invocation.confirmed_at).toLocaleString()}
          />
        )}
        {invocation.resume_token && (
          <KeyValueRow label="Resume token" value={invocation.resume_token} mono />
        )}
        {invocation.chain_id && (
          <KeyValueRow label="Chain ID" value={invocation.chain_id} mono />
        )}
        {invocation.parent_invocation_id && (
          <KeyValueRow
            label="Parent invocation"
            value={invocation.parent_invocation_id}
            mono
          />
        )}
      </div>

      {/* Scope as key-value */}
      <div className="p-4 space-y-4 border-b border-border">
        <h4 className="text-sm font-medium flex items-center gap-1.5">
          <Hash className="h-4 w-4 text-muted-foreground" />
          Scope
        </h4>
        {invocation.scope && Object.keys(invocation.scope).length > 0 ? (
          <div className="space-y-1.5 pl-1">
            {Object.entries(invocation.scope).map(([key, value]) => (
              <div key={key} className="flex items-baseline gap-3">
                <span className="text-xs text-muted-foreground whitespace-nowrap min-w-[120px]">
                  {key}:
                </span>
                <span className="text-xs font-mono break-all">
                  {typeof value === 'object' ? JSON.stringify(value) : String(value ?? '')}
                </span>
              </div>
            ))}
          </div>
        ) : (
          <p className="text-xs text-muted-foreground">No scope data</p>
        )}
      </div>

      {/* JSON sections */}
      <div className="p-4 space-y-4 border-b border-border">
        <JsonSection label="Arguments" data={invocation.args} />
        <JsonSection label="Result" data={invocation.result} />
        <JsonSection label="UI State" data={invocation.ui_state} defaultCollapsed />
      </div>

      {/* UI events timeline */}
      {uiEvents.length > 0 && (
        <div className="p-4 border-b border-border">
          <UiEventsTimeline events={uiEvents} />
        </div>
      )}

      {/* Chain navigation */}
      {chainSiblings.length > 1 && onNavigateToStep && (
        <div className="p-4 flex items-center justify-between">
          <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <Link2 className="h-3.5 w-3.5" />
            Step {invocation.step_number} of {chainSiblings.length} in chain
          </div>
          <div className="flex items-center gap-2">
            <button
              disabled={!prevStep}
              onClick={() => prevStep && onNavigateToStep(prevStep.id)}
              className={cn(
                'flex items-center gap-1 px-3 py-1.5 text-xs rounded-lg transition-colors',
                prevStep
                  ? 'bg-secondary hover:bg-secondary/80 text-foreground'
                  : 'bg-secondary/30 text-muted-foreground cursor-not-allowed'
              )}
            >
              <ArrowLeft className="h-3 w-3" />
              Previous step
            </button>
            <button
              disabled={!nextStep}
              onClick={() => nextStep && onNavigateToStep(nextStep.id)}
              className={cn(
                'flex items-center gap-1 px-3 py-1.5 text-xs rounded-lg transition-colors',
                nextStep
                  ? 'bg-secondary hover:bg-secondary/80 text-foreground'
                  : 'bg-secondary/30 text-muted-foreground cursor-not-allowed'
              )}
            >
              Next step
              <ArrowRight className="h-3 w-3" />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
