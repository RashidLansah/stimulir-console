import { useMemo, useState } from 'react';
import { Send, Sparkles } from 'lucide-react';
import type { Task } from './TaskCard';
import { buildSeedContext, parseAgentIntent, type ViewMode } from '@/lib/tasks/agent-intent';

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
}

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
}: TaskValidationChatBarProps) {
  const [input, setInput] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);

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
    return `Kanban overview: ${laneCounts.pending} pending · ${laneCounts.needs_context} needs context`;
  }, [viewMode, currentTask, visibleTasks.length, laneCounts.pending, laneCounts.needs_context]);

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
          const seed = buildSeedContext(viewMode, targetTask, visibleTasks, laneCounts);
          await onAsk(seed, text, targetTask?.id);
          setInput('');
          return;
        }
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="border-t border-border bg-card/90 px-4 py-3">
      <div className="mx-auto flex w-full max-w-5xl flex-col gap-2">
        <div className="flex items-center justify-between gap-3">
          <div className="text-xs text-muted-foreground">{contextHint}</div>
          <div className="text-[11px] text-muted-foreground">Esc to exit chat</div>
        </div>
        <div className="flex items-end gap-2 rounded-xl border border-border bg-background px-2 py-2 shadow-sm">
          <div className="flex min-w-0 flex-1 items-center gap-2">
            <Sparkles className="h-4 w-4 text-primary" />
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
              className="max-h-28 min-h-[30px] w-full resize-none bg-transparent text-sm text-foreground outline-none"
            />
          </div>
          <button
            type="button"
            onClick={submit}
            disabled={!input.trim() || isSubmitting}
            className="inline-flex h-8 w-8 items-center justify-center rounded-md bg-primary text-primary-foreground disabled:cursor-not-allowed disabled:opacity-50"
            aria-label="Send validation command"
          >
            <Send className="h-4 w-4" />
          </button>
        </div>
      </div>
    </div>
  );
}
