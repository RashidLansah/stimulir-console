import { useCallback, useEffect, useState } from 'react';
import type { ReasoningEffort } from './useAgentChat';

/**
 * 4-level reasoning effort picker, mirroring Cursor's UX.
 *
 * UI labels → backend `reasoning_effort` value:
 *   Low         → 'minimal'   (thinking off — fastest)
 *   Medium      → 'low'       (~1k token budget, 1-3s overhead)
 *   High        → 'high'      (~8k token budget, 5-15s)
 *   Extra high  → 'xhigh'     (~32k token budget, 20-60s)
 *
 * The backend (`backend/app/services/inference/router.py`) stamps these into
 * `metadata.hybrie.thinking_mode` + `metadata.hybrie.max_thinking_tokens`,
 * which HybrIE forwards to vLLM's `thinking_token_budget` for open models
 * including MiniMax-M2.5. Selection persists in localStorage per workspace.
 */

export type ReasoningEffortOption = {
  value: ReasoningEffort;
  label: string;
  description: string;
};

export const REASONING_EFFORT_OPTIONS: ReasoningEffortOption[] = [
  { value: 'minimal', label: 'Low', description: 'Fastest. No reasoning.' },
  { value: 'low', label: 'Medium', description: 'Light reasoning, ~1-3s.' },
  { value: 'high', label: 'High', description: 'Deeper reasoning, ~5-15s.' },
  { value: 'xhigh', label: 'Extra high', description: 'Maximum budget, ~20-60s.' },
];

const DEFAULT_EFFORT: ReasoningEffort = 'minimal';
const STORAGE_KEY = 'stimulir.reasoningEffort.v1';

function readStoredEffort(): ReasoningEffort {
  if (typeof window === 'undefined') return DEFAULT_EFFORT;
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return DEFAULT_EFFORT;
    if (REASONING_EFFORT_OPTIONS.some((opt) => opt.value === raw)) {
      return raw as ReasoningEffort;
    }
  } catch {
    // ignore storage errors (private mode, etc.)
  }
  return DEFAULT_EFFORT;
}

export function reasoningEffortLabel(value: ReasoningEffort): string {
  return REASONING_EFFORT_OPTIONS.find((opt) => opt.value === value)?.label || 'Low';
}

export function useReasoningEffort() {
  const [effort, setEffortState] = useState<ReasoningEffort>(() => readStoredEffort());

  useEffect(() => {
    if (typeof window === 'undefined') return;
    try {
      window.localStorage.setItem(STORAGE_KEY, effort);
    } catch {
      // ignore
    }
  }, [effort]);

  const setEffort = useCallback((next: ReasoningEffort) => {
    setEffortState(next);
  }, []);

  return { effort, setEffort, options: REASONING_EFFORT_OPTIONS };
}
