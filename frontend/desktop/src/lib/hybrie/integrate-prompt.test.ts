import { describe, expect, it } from 'vitest';
import {
  applyIntegrateHybriePromptOverride,
  INTEGRATE_HYBRIE_PROMPT_KEY,
  INTEGRATE_HYBRIE_PROMPT_TEXT,
} from './integrate-prompt';
import type { OpsEmptyStatePrompt } from '@/lib/api/ops-bootstrap';

const sample: OpsEmptyStatePrompt[] = [
  { key: 'pr-review-queue', label: 'PR review queue', prompt: 'PRs?' },
  { key: 'engineering-overview', label: 'Engineering overview', prompt: 'Overview' },
  { key: 'deploy-status', label: 'Deploy status', prompt: 'Deploy?' },
];

describe('applyIntegrateHybriePromptOverride', () => {
  it('passes through prompts unchanged for non-engineering workspaces', () => {
    const out = applyIntegrateHybriePromptOverride(sample, 'finance');
    expect(out).toBe(sample);
  });

  it('replaces engineering-overview with integrate-hybrie in place', () => {
    const out = applyIntegrateHybriePromptOverride(sample, 'engineering');
    const labels = out.map((chip) => chip.key);
    expect(labels).toEqual(['pr-review-queue', INTEGRATE_HYBRIE_PROMPT_KEY, 'deploy-status']);
    expect(out.find((chip) => chip.key === 'engineering-overview')).toBeUndefined();
    const integrate = out.find((chip) => chip.key === INTEGRATE_HYBRIE_PROMPT_KEY)!;
    expect(integrate.label).toBe('Integrate Hybrie');
    expect(integrate.variant).toBe('accent');
  });

  it('prepends integrate-hybrie when engineering-overview is missing', () => {
    const without: OpsEmptyStatePrompt[] = [
      { key: 'pr-review-queue', label: 'PR review queue', prompt: 'PRs?' },
    ];
    const out = applyIntegrateHybriePromptOverride(without, 'engineering');
    expect(out[0]?.key).toBe(INTEGRATE_HYBRIE_PROMPT_KEY);
  });

  it('does not duplicate when integrate-hybrie is already present', () => {
    const already: OpsEmptyStatePrompt[] = [
      {
        key: INTEGRATE_HYBRIE_PROMPT_KEY,
        label: 'Integrate Hybrie',
        prompt: 'preexisting',
      },
      { key: 'pr-review-queue', label: 'PR review queue', prompt: 'PRs?' },
    ];
    const out = applyIntegrateHybriePromptOverride(already, 'engineering');
    expect(out.filter((chip) => chip.key === INTEGRATE_HYBRIE_PROMPT_KEY)).toHaveLength(1);
  });

  it('keeps license issuance manual instead of linking to the wizard', () => {
    expect(INTEGRATE_HYBRIE_PROMPT_TEXT).toContain('operator-ready manual license request');
    expect(INTEGRATE_HYBRIE_PROMPT_TEXT).not.toContain('/ops/engineering/licenses/new');
  });
});
