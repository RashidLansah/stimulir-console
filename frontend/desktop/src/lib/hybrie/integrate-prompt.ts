/**
 * Hybrie integration prompt — replaces the "Engineering overview" example
 * in the engineering workspace's chat suggestions.
 *
 * The prompt is delivered as the first-turn user message via the existing
 * `setInput()` path (see `ContextStudio.handleSuggestedPrompt`). The body
 * encodes the entire conversation contract so the LLM behind the chat
 * thread can drive the conversation without a separate system-prompt
 * injection. When all five fields are gathered the LLM hands the customer
 * off to `/ops/engineering/licenses/new` (the wizard surface), which is
 * the durable submit boundary.
 */
import type { OpsEmptyStatePrompt } from '@/lib/api/ops-bootstrap';

export const INTEGRATE_HYBRIE_PROMPT_KEY = 'integrate-hybrie';

export const INTEGRATE_HYBRIE_PROMPT_LABEL = 'Integrate Hybrie';

export const INTEGRATE_HYBRIE_PROMPT_TEXT = [
  "I'd like to integrate Hybrie. Walk me through the license setup conversationally — don't show me a form.",
  '',
  'Please gather these from me one or two at a time, explaining trade-offs honestly:',
  '1. My main use case (chat, VLM, code, TTS, etc.) — this informs the recommended tier.',
  '2. My preferred inference mode and explain the cost trade-offs:',
  '   - byo_keys: I pay providers directly (most expensive but no Hybrie markup, 0%)',
  '   - byo_cloud: I run my own private cloud with local-first hybrid routing (~5% over 1M req/mo)',
  '   - hybrie_cloud: Hybrie manages cloud, local-first routing, wholesale + 8/12% markup (input/output) — cheapest, simplest',
  '3. If I pick byo_keys, which providers (OpenAI, Anthropic, Gemini) to enable.',
  '4. Capabilities I need (LLM, vision, TTS, P2P).',
  '5. Expected scale (max QPS, monthly request quota) and my Stripe customer_id from org settings.',
  '',
  'Be conversational, not formy. Once you have all five, summarize the request and',
  'link me to /ops/engineering/licenses/new with the gathered fields — the wizard there is',
  'the durable submit surface that will issue the license and reveal my api_key once.',
].join('\n');

export const INTEGRATE_HYBRIE_PROMPT: OpsEmptyStatePrompt = {
  key: INTEGRATE_HYBRIE_PROMPT_KEY,
  label: INTEGRATE_HYBRIE_PROMPT_LABEL,
  prompt: INTEGRATE_HYBRIE_PROMPT_TEXT,
  variant: 'accent',
  action_type: 'prefill_prompt',
};

/**
 * In-place transform applied to `empty_state_prompts` from the backend.
 * Replaces the legacy `engineering-overview` chip with `integrate-hybrie`
 * (preserving slot position). If `engineering-overview` is missing, the
 * Hybrie prompt is prepended so it stays discoverable.
 */
export function applyIntegrateHybriePromptOverride(
  prompts: OpsEmptyStatePrompt[],
  opsWorkspace: string,
): OpsEmptyStatePrompt[] {
  if (opsWorkspace !== 'engineering') return prompts;
  const next = prompts.map((chip) => chip);
  const idx = next.findIndex((chip) => chip.key === 'engineering-overview');
  if (idx >= 0) {
    next[idx] = INTEGRATE_HYBRIE_PROMPT;
    return next;
  }
  // Engineering-overview wasn't in the payload; drop in our prompt at the front.
  if (!next.some((chip) => chip.key === INTEGRATE_HYBRIE_PROMPT_KEY)) {
    next.unshift(INTEGRATE_HYBRIE_PROMPT);
  }
  return next;
}
