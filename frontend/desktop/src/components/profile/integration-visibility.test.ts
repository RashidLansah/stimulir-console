import { describe, expect, it } from 'vitest';

import {
  resolveBusinessProfileIntegrationVisibility,
  resolveBusinessProfileVisibility,
} from './integration-visibility';

describe('resolveBusinessProfileIntegrationVisibility', () => {
  it('hides disabled non-preview providers', () => {
    expect(
      resolveBusinessProfileIntegrationVisibility({
        enabled: false,
        isPreview: false,
        superadminOnly: false,
        isOverlord: false,
      }).visible,
    ).toBe(false);
  });

  it('shows disabled preview providers', () => {
    expect(
      resolveBusinessProfileIntegrationVisibility({
        enabled: false,
        isPreview: true,
        superadminOnly: false,
        isOverlord: false,
      }).visible,
    ).toBe(true);
  });

  it('hides superadmin-only providers from non-overlords', () => {
    expect(
      resolveBusinessProfileIntegrationVisibility({
        enabled: true,
        isPreview: true,
        superadminOnly: true,
        isOverlord: false,
      }).visible,
    ).toBe(false);
  });
});

describe('resolveBusinessProfileVisibility', () => {
  it('shows preview surfaces even when disabled', () => {
    expect(
      resolveBusinessProfileVisibility({
        enabled: false,
        isPreview: true,
        superadminOnly: false,
        isOverlord: false,
      }).visible,
    ).toBe(true);
  });

  it('hides superadmin-only surfaces for non-overlords', () => {
    expect(
      resolveBusinessProfileVisibility({
        enabled: true,
        isPreview: true,
        superadminOnly: true,
        isOverlord: false,
      }).visible,
    ).toBe(false);
  });
});
