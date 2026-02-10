import { describe, expect, it } from 'vitest';
import { computeNextSelection } from './selection';

describe('computeNextSelection', () => {
  const orderedIds = ['a', 'b', 'c', 'd', 'e'];

  it('single click selects only clicked item', () => {
    const result = computeNextSelection({
      orderedIds,
      selectedIds: new Set(['a', 'c']),
      lastSelectedId: 'c',
      clickedId: 'd',
      shiftKey: false,
      ctrlOrMetaKey: false,
    });

    expect(Array.from(result.selectedIds)).toEqual(['d']);
    expect(result.lastSelectedId).toBe('d');
  });

  it('single click on already-selected item toggles it off', () => {
    const result = computeNextSelection({
      orderedIds,
      selectedIds: new Set(['c']),
      lastSelectedId: 'c',
      clickedId: 'c',
      shiftKey: false,
      ctrlOrMetaKey: false,
    });

    expect(Array.from(result.selectedIds)).toEqual([]);
    expect(result.lastSelectedId).toBeNull();
  });

  it('ctrl click toggles item while preserving others', () => {
    const result = computeNextSelection({
      orderedIds,
      selectedIds: new Set(['b']),
      lastSelectedId: 'b',
      clickedId: 'd',
      shiftKey: false,
      ctrlOrMetaKey: true,
    });

    expect(Array.from(result.selectedIds).sort()).toEqual(['b', 'd']);
  });

  it('shift click selects range from anchor and replaces selection', () => {
    const result = computeNextSelection({
      orderedIds,
      selectedIds: new Set(['a']),
      lastSelectedId: 'b',
      clickedId: 'e',
      shiftKey: true,
      ctrlOrMetaKey: false,
    });

    expect(Array.from(result.selectedIds)).toEqual(['b', 'c', 'd', 'e']);
  });

  it('ctrl+shift click unions range with existing selection', () => {
    const result = computeNextSelection({
      orderedIds,
      selectedIds: new Set(['a']),
      lastSelectedId: 'c',
      clickedId: 'e',
      shiftKey: true,
      ctrlOrMetaKey: true,
    });

    expect(Array.from(result.selectedIds).sort()).toEqual(['a', 'c', 'd', 'e']);
  });
});
