/**
 * Hybrie integration prompt — replaces the "Engineering overview" example
 * in the engineering workspace's chat suggestions.
 *
 * The prompt is delivered as the first-turn user message via the existing
 * `setInput()` path (see `ContextStudio.handleSuggestedPrompt`). The body
 * encodes the entire conversation contract so the LLM behind the chat
 * thread can drive the conversation without a separate system-prompt
 * injection. License issuance remains a manual Hybrie ops/admin step; the
 * chat produces an operator-ready request and usage projection.
 */
import type { OpsEmptyStatePrompt } from '@/lib/api/ops-bootstrap';

export const INTEGRATE_HYBRIE_PROMPT_KEY = 'integrate-hybrie';

export const INTEGRATE_HYBRIE_PROMPT_LABEL = 'Integrate Hybrie';

export const INTEGRATE_HYBRIE_PROMPT_TEXT = [
  "I'd like to integrate Hybrie. Walk me through the integration conversationally — don't show me a form.",
  '',
  'Use the Hybrie multimodal integration and Hybrie usage economics skills where relevant.',
  '',
  'Please gather these from me one or two at a time, explaining trade-offs honestly:',
  '1. My product/tool surface and the artifacts or widgets Hybrie will power.',
  '2. Modalities needed: text, code, tool calls, vision/images, audio/TTS/STT, embeddings, video, files, and any tenant-owned adapters.',
  '3. Routing mode and cost model: BYOK, BYOC, Hybrie native cloud, local open-weight inference, or adaptive local/cloud compute.',
  '4. Provider mix to compare, including OpenAI, Anthropic, Gemini/OpenRouter and open-weight cloud options when cloud fallback is needed.',
  '5. Expected users, requests, token volume, latency/seconds budget, concurrency, and data/IP isolation requirements.',
  '',
  'Be conversational, not formy. Do not issue a license in chat and do not send me to a license wizard.',
  'When the inputs are clear, summarize an operator-ready manual license request, integration checklist,',
  'and pricing projection that Hybrie ops/admin can use to issue the license and runtime credentials manually.',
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
