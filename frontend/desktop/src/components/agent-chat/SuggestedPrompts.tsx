import { useState } from 'react';
import { X, Receipt, Send, TrendingUp, Search, GitPullRequest, TriangleAlert, Rocket, ClipboardList, Kanban, Zap, Mail, BarChart2 } from 'lucide-react';
import { AnimatePresence, motion } from 'framer-motion';
import { cn } from '@/lib/utils';
import type { OpsEmptyStatePrompt } from '@/lib/api/ops-bootstrap';

// Map lucide icon name strings → components
const ICON_MAP: Record<string, React.ElementType> = {
  'receipt':          Receipt,
  'send':             Send,
  'trending-up':      TrendingUp,
  'search':           Search,
  'git-pull-request': GitPullRequest,
  'triangle-alert':   TriangleAlert,
  'rocket':           Rocket,
  'clipboard-list':   ClipboardList,
  'kanban':           Kanban,
  'zap':              Zap,
  'mail':             Mail,
  'bar-chart-2':      BarChart2,
};

function PromptIcon({ name, className }: { name?: string; className?: string }) {
  if (!name) return null;
  const Icon = ICON_MAP[name];
  if (!Icon) return null;
  return <Icon className={cn('h-3.5 w-3.5 shrink-0', className)} />;
}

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
  const [expandedKey, setExpandedKey] = useState<string | null>(null);

  const expandedPrompt = expandedKey
    ? (prompts.find((p) => (p.key || p.label) === expandedKey) ?? null)
    : null;

  if (hasMessages || prompts.length === 0) return null;

  return (
    <motion.div
      className={cn('flex flex-col items-center gap-3', className)}
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.35, ease: 'easeOut', delay: 0.1 }}
    >
      {/* ── Category pills ── */}
      <div className="flex flex-wrap items-center justify-center gap-2">
        {prompts.map((chip) => {
          const chipKey = chip.key || chip.label;
          const isExpanded = expandedKey === chipKey;
          const hasSubPrompts = Array.isArray(chip.sub_prompts) && chip.sub_prompts.length > 0;

          return (
            <button
              key={chipKey}
              type="button"
              onClick={() => {
                if (hasSubPrompts) {
                  setExpandedKey(isExpanded ? null : chipKey);
                } else {
                  onSelectPrompt(chip);
                }
              }}
              data-testid="suggested-prompts-row"
              data-tutor-target-id={resolveTutorTargetId?.(chip)}
              className={cn(
                'inline-flex items-center gap-2 rounded-full border px-4 py-2 text-sm font-medium transition-all',
                isExpanded
                  ? 'border-foreground/20 bg-secondary text-foreground'
                  : chip.variant === 'accent'
                    ? 'border-primary/30 bg-primary/10 text-primary hover:bg-primary/20'
                    : 'border-border bg-card text-muted-foreground hover:border-foreground/20 hover:bg-secondary hover:text-foreground',
              )}
            >
              <PromptIcon name={chip.icon} />
              {chip.label}
            </button>
          );
        })}
      </div>

      {/* ── Expanded sub-prompts panel ── */}
      <AnimatePresence mode="wait">
        {expandedPrompt?.sub_prompts && expandedPrompt.sub_prompts.length > 0 && (
          <motion.div
            key={expandedKey}
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 4 }}
            transition={{ duration: 0.15, ease: 'easeOut' }}
            className="w-full overflow-hidden rounded-2xl border border-border bg-card shadow-sm"
          >
            {/* Panel header */}
            <div className="flex items-center justify-between border-b border-border/60 px-4 py-3">
              <div className="flex items-center gap-2 text-sm font-medium text-muted-foreground">
                <PromptIcon name={expandedPrompt.icon} />
                {expandedPrompt.label}
              </div>
              <button
                type="button"
                onClick={() => setExpandedKey(null)}
                className="inline-flex h-6 w-6 items-center justify-center rounded-md text-muted-foreground/60 transition-colors hover:bg-secondary hover:text-foreground"
                aria-label="Close suggestions"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* Sub-prompt items */}
            {expandedPrompt.sub_prompts.map((subText, idx) => (
              <button
                key={idx}
                type="button"
                onClick={() => {
                  onSelectPrompt({
                    key: `${expandedPrompt.key || expandedPrompt.label}__sub__${idx}`,
                    label: subText,
                    prompt: subText,
                    variant: 'default',
                    icon: expandedPrompt.icon,
                  });
                  setExpandedKey(null);
                }}
                className={cn(
                  'block w-full px-4 py-3.5 text-left text-sm text-foreground/80 transition-colors hover:bg-secondary/60',
                  idx < expandedPrompt.sub_prompts!.length - 1 && 'border-b border-border/40',
                )}
              >
                {subText}
              </button>
            ))}
          </motion.div>
        )}
      </AnimatePresence>
    </motion.div>
  );
}

export default SuggestedPrompts;
