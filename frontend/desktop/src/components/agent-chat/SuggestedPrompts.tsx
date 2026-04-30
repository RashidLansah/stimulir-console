import { cn } from '@/lib/utils';
import type { OpsEmptyStatePrompt } from '@/lib/api/ops-bootstrap';

interface SuggestedPromptsProps {
  prompts: OpsEmptyStatePrompt[];
  hasMessages: boolean;
  onSelectPrompt: (prompt: OpsEmptyStatePrompt) => void;
  className?: string;
  resolveTutorTargetId?: (prompt: OpsEmptyStatePrompt) => string | undefined;
}

export function SuggestedPrompts({
  prompts,
  hasMessages,
  onSelectPrompt,
  className,
  resolveTutorTargetId,
}: SuggestedPromptsProps) {
  if (hasMessages || prompts.length === 0) return null;

  const rows: OpsEmptyStatePrompt[][] = [];
  for (let index = 0; index < prompts.length; index += 4) {
    rows.push(prompts.slice(index, index + 4));
  }

  return (
    <div className={cn('mx-auto flex max-w-4xl flex-col items-center gap-3', className)}>
      {rows.map((row, index) => (
        <div
          key={`prompt-row-${index}`}
          data-testid="suggested-prompts-row"
          className="flex flex-wrap items-center justify-center gap-x-2 gap-y-3"
        >
          {row.map((chip) => (
            <button
              key={chip.key || chip.label}
              type="button"
              onClick={() => onSelectPrompt(chip)}
              data-tutor-target-id={resolveTutorTargetId?.(chip)}
              className={cn(
                'rounded-full border px-4 py-2.5 text-sm transition-colors',
                chip.variant === 'accent'
                  ? 'border-primary/30 bg-primary/10 font-medium text-primary hover:bg-primary/20'
                  : 'border-border bg-card text-muted-foreground hover:bg-secondary hover:text-foreground'
              )}
            >
              {chip.label}
            </button>
          ))}
        </div>
      ))}
    </div>
  );
}

export default SuggestedPrompts;
