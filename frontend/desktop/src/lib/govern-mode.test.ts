import { describe, expect, it } from 'vitest';

import { isGovernModeEnabled } from './govern-mode';

describe('isGovernModeEnabled', () => {
  it('defaults to disabled when the setting is missing', () => {
    expect(isGovernModeEnabled(null)).toBe(false);
    expect(isGovernModeEnabled({ approval_workflows: {} })).toBe(false);
  });

  it('returns true only when the approval workflow explicitly enables govern mode', () => {
    expect(isGovernModeEnabled({ approval_workflows: { govern_mode_enabled: false } })).toBe(false);
    expect(isGovernModeEnabled({ approval_workflows: { govern_mode_enabled: true } })).toBe(true);
  });
});
