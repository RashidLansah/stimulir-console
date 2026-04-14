import type { Task } from '@/components/tasks/TaskCard';

export type AgentIntentAction = 'approve' | 'reject' | 'skip' | 'context' | 'ask';

export interface AgentIntent {
  action: AgentIntentAction;
  query?: string;
}

// Treat the validation chat bar as freeform chat first.
// Only classify an entry as a command when the user clearly starts with an imperative action.
const APPROVE_REGEX = /^(approve|accept)\b/i;
const REJECT_REGEX = /^(reject|decline|deny)\b/i;
const SKIP_REGEX = /^(skip|hold)\b/i;
const CONTEXT_COMMAND_REGEX =
  /^(\/context|context\b|need(?:s)?\s+context(?:\s+from\s+client)?\b|need\s+info\b|missing\s+info\b|ask\s+client\b)/i;

export function parseAgentIntent(input: string): AgentIntent {
  const query = input.trim();
  if (!query) return { action: 'ask', query: '' };

  if (query.startsWith('/approve') || APPROVE_REGEX.test(query)) return { action: 'approve', query };
  if (query.startsWith('/reject') || REJECT_REGEX.test(query)) return { action: 'reject', query };
  if (query.startsWith('/skip') || SKIP_REGEX.test(query)) return { action: 'skip', query };
  // Only treat "context" as an explicit command when it leads the input.
  // Natural language questions like "give me more context and chart this" should remain ask.
  if (CONTEXT_COMMAND_REGEX.test(query.toLowerCase())) return { action: 'context', query };
  return { action: 'ask', query };
}

export type ViewMode = 'swipe' | 'list' | 'kanban';

export function buildSeedContext(
  viewMode: ViewMode,
  targetTask: Task | null,
  visibleTasks: Task[],
  laneCounts: Record<'pending' | 'needs_context' | 'approved' | 'rejected' | 'leased' | 'failed', number>
): string {
  if (viewMode === 'swipe') {
    if (!targetTask) return 'No active swipe task is selected.';
    return `Active swipe task: ${targetTask.summary}. Type: ${targetTask.type}. Status: ${targetTask.status}. Confidence: ${targetTask.confidence ?? 'n/a'}.`;
  }

  if (viewMode === 'list') {
    const top = visibleTasks.slice(0, 5).map((t, i) => `${i + 1}. ${t.summary} (${t.status})`).join(' ');
    return `List view with ${visibleTasks.length} visible tasks. Top tasks: ${top || 'none'}.`;
  }

  return `Board lane counts -> leased: ${laneCounts.leased}, pending: ${laneCounts.pending}, needs_context: ${laneCounts.needs_context}, failed: ${laneCounts.failed}, approved: ${laneCounts.approved}, rejected: ${laneCounts.rejected}.`;
}
