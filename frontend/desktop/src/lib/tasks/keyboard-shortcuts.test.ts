import { describe, expect, it } from 'vitest';
import { isSelectAllShortcut } from './keyboard-shortcuts';

describe('isSelectAllShortcut', () => {
  it('returns true for ctrl+a', () => {
    expect(isSelectAllShortcut({ key: 'a', ctrlKey: true, metaKey: false })).toBe(true);
  });

  it('returns true for cmd+a', () => {
    expect(isSelectAllShortcut({ key: 'A', ctrlKey: false, metaKey: true })).toBe(true);
  });

  it('returns false when modifier is missing', () => {
    expect(isSelectAllShortcut({ key: 'a', ctrlKey: false, metaKey: false })).toBe(false);
  });
});
