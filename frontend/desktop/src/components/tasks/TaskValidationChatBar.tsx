import { useMemo, useState } from 'react';
import { Send } from 'lucide-react';
import type { Task } from './TaskCard';
import { buildSeedContext, parseAgentIntent, type ViewMode } from '@/lib/tasks/agent-intent';
import { cn } from '@/lib/utils';

interface TaskValidationChatBarProps {
  viewMode: ViewMode;
  currentTask: Task | null;
  selectedTask: Task | null;
  visibleTasks: Task[];
  laneCounts: Record<'pending' | 'needs_context' | 'approved' | 'rejected' | 'leased' | 'failed', number>;
  onApprove: (taskId: string) => Promise<void> | void;
  onReject: (taskId: string) => Promise<void> | void;
  onSkip: (taskId: string) => Promise<void> | void;
  onContext: (taskId: string) => Promise<void> | void;
  onAsk: (seed: string, query: string, taskId?: string) => Promise<void> | void;
  onError: (message: string) => void;
  extraActions?: Array<{
    id: string;
    label: string;
    onClick: () => Promise<void> | void;
    disabled?: boolean;
  }>;
}

type ExecutionTarget = 'cloud' | 'local_project';
type PermissionProfile = 'default' | 'full';

export function TaskValidationChatBar({
  viewMode,
  currentTask,
  selectedTask,
  visibleTasks,
  laneCounts,
  onApprove,
  onReject,
  onSkip,
  onContext,
  onAsk,
  onError,
  extraActions,
}: TaskValidationChatBarProps) {
  const [input, setInput] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [executionTarget, setExecutionTarget] = useState<ExecutionTarget>(() => {
    try {
      const raw = localStorage.getItem('stimulir_task_chat_exec_target_v1');
      return raw === 'local_project' ? 'local_project' : 'cloud';
    } catch {
      return 'cloud';
    }
  });
  const [permissionProfile, setPermissionProfile] = useState<PermissionProfile>(() => {
    try {
      const raw = localStorage.getItem('stimulir_task_chat_permission_profile_v1');
      return raw === 'full' ? 'full' : 'default';
    } catch {
      return 'default';
    }
  });

  const clientPlatform = useMemo<'desktop' | 'web'>(() => {
    const ua = typeof navigator !== 'undefined' ? navigator.userAgent.toLowerCase() : '';
    return ua.includes('electron') ? 'desktop' : 'web';
  }, []);
  const localModeAllowed = clientPlatform === 'desktop';

  const targetTask = useMemo(() => {
    if (viewMode === 'swipe') return currentTask;
    return selectedTask || visibleTasks[0] || null;
  }, [viewMode, currentTask, selectedTask, visibleTasks]);

  const contextHint = useMemo(() => {
    if (viewMode === 'swipe') {
      return currentTask ? `Active task: ${currentTask.summary}` : 'No active task';
    }
    if (viewMode === 'list') {
      return `${visibleTasks.length} tasks in current list scope`;
    }
    return `Board overview: ${laneCounts.pending} pending · ${laneCounts.needs_context} needs context`;
  }, [viewMode, currentTask, visibleTasks.length, laneCounts.pending, laneCounts.needs_context]);

  const executionHint = useMemo(() => {
    if (executionTarget !== 'local_project') return 'Cloud runtime';
    return localModeAllowed ? 'Local runtime (desktop)' : 'Local mode disabled on web';
  }, [executionTarget, localModeAllowed]);

  const submit = async () => {
    const text = input.trim();
    if (!text || isSubmitting) return;
    setIsSubmitting(true);

    try {
      const intent = parseAgentIntent(text);
      if (intent.action !== 'ask' && !targetTask) {
        onError('Select a task first or switch to swipe mode.');
        return;
      }

      switch (intent.action) {
        case 'approve':
          await onApprove(targetTask!.id);
          setInput('');
          return;
        case 'reject':
          await onReject(targetTask!.id);
          setInput('');
          return;
        case 'skip':
          await onSkip(targetTask!.id);
          setInput('');
          return;
        case 'context':
          await onContext(targetTask!.id);
          setInput('');
          return;
        case 'ask': {
          const baseSeed = buildSeedContext(viewMode, targetTask, visibleTasks, laneCounts);
          const seed = `${baseSeed}\nExecution preference: target=${executionTarget}; permission_profile=${permissionProfile}.`;
          await onAsk(seed, text, targetTask?.id);
          setInput('');
          return;
        }
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  const setTarget = (value: ExecutionTarget) => {
    const next = value === 'local_project' && !localModeAllowed ? 'cloud' : value;
    setExecutionTarget(next);
    try {
      localStorage.setItem('stimulir_task_chat_exec_target_v1', next);
    } catch {
      // Ignore storage failures.
    }
  };

  const setPermission = (value: PermissionProfile) => {
    setPermissionProfile(value);
    try {
      localStorage.setItem('stimulir_task_chat_permission_profile_v1', value);
    } catch {
      // Ignore storage failures.
    }
  };

  return (
    <div className="border-t border-border bg-card px-4 py-4">
      <div className="mx-auto flex w-full max-w-5xl flex-col gap-2">
        {extraActions && extraActions.length > 0 && (
          <div className="flex flex-wrap items-center gap-2">
            {extraActions.map((action) => (
              <button
                key={action.id}
                type="button"
                onClick={action.onClick}
                disabled={action.disabled || isSubmitting}
                className={cn(
                  'rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition-colors',
                  action.disabled || isSubmitting
                    ? 'border-border bg-secondary/50 text-muted-foreground cursor-not-allowed'
                    : 'border-border bg-card text-foreground hover:bg-secondary/70'
                )}
              >
                {action.label}
              </button>
            ))}
          </div>
        )}
        <div className="flex items-center justify-between gap-3">
          <div className="text-[11px] text-muted-foreground/80">{contextHint}</div>
          <div className="text-[11px] text-muted-foreground/80">Esc to exit chat</div>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-[11px]">
          <span className="text-muted-foreground/80">Continue in</span>
          <select
            value={executionTarget}
            onChange={(e) => setTarget(e.target.value as ExecutionTarget)}
            className="h-7 rounded-md border border-border bg-background px-2 text-[11px] text-foreground"
          >
            <option value="cloud">Cloud</option>
            <option value="local_project" disabled={!localModeAllowed}>
              Local
            </option>
          </select>
          {executionTarget === 'local_project' ? (
            <>
              <span className="text-muted-foreground/80">Permissions</span>
              <select
                value={permissionProfile}
                onChange={(e) => setPermission(e.target.value as PermissionProfile)}
                className="h-7 rounded-md border border-border bg-background px-2 text-[11px] text-foreground"
              >
                <option value="default">Partial access</option>
                <option value="full">Full access</option>
              </select>
            </>
          ) : null}
          <span className="text-muted-foreground/70">{executionHint}</span>
        </div>
        {input.includes('@') && (
          <div className="text-[11px] text-muted-foreground/80">
            Tools run in full Context Studio. Open context, then use <code>@radar</code>, <code>@experiment</code>, or <code>@apply-lead</code>.
          </div>
        )}
        <div className="flex items-end gap-3 rounded-2xl border border-border bg-card px-4 py-3 shadow-sm transition-shadow focus-within:border-primary/40 focus-within:shadow-[0_0_0_3px_hsl(var(--primary)/0.10)]">
          <div className="flex min-w-0 flex-1 items-center gap-2">
            <textarea
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault();
                  submit();
                }
              }}
              rows={1}
              placeholder="Ask about active task, or type approve/reject/skip/context..."
              className="max-h-40 min-h-[40px] w-full flex-1 resize-none bg-transparent py-1 text-[15px] leading-relaxed text-foreground outline-none placeholder:text-muted-foreground/50"
              style={{ fontFamily: 'var(--font-sans)' }}
            />
          </div>
          <button
            type="button"
            onClick={submit}
            disabled={!input.trim() || isSubmitting}
            className={cn(
              'inline-flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-xl transition-all',
              input.trim() && !isSubmitting
                ? 'bg-[hsl(var(--primary,28_41%_63%))] text-white shadow-sm hover:shadow-md hover:-translate-y-px active:translate-y-0'
                : 'bg-[hsl(var(--accent,28_30%_95%))] text-[hsl(var(--primary,28_41%_63%)/0.40)] cursor-not-allowed'
            )}
            aria-label="Send validation command"
          >
            <Send className="h-4 w-4" />
          </button>
        </div>
      </div>
    </div>
  );
}
