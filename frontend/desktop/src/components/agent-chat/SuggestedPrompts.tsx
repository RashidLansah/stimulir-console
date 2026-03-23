import { cn } from '@/lib/utils';
import type { OpsEmptyStatePrompt } from '@/lib/api/ops-bootstrap';

interface SuggestedPromptsProps {
  prompts: OpsEmptyStatePrompt[];
  hasMessages: boolean;
  onSelectPrompt: (prompt: string) => void;
  className?: string;
}

export function SuggestedPrompts({
  prompts,
  hasMessages,
  onSelectPrompt,
  className,
}: SuggestedPromptsProps) {
  if (hasMessages || prompts.length === 0) return null;

  return (
    <div
      className={cn(
        'mx-auto flex max-w-2xl flex-wrap items-center justify-center gap-2',
        className
      )}
    >
      {prompts.slice(0, 3).map((chip) => (
        <button
          key={chip.key || chip.label}
          type="button"
          onClick={() => onSelectPrompt(chip.prompt)}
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
  );
}

export default SuggestedPrompts;
