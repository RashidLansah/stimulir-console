export interface SelectionInput {
  orderedIds: string[];
  selectedIds: Set<string>;
  lastSelectedId: string | null;
  clickedId: string;
  shiftKey: boolean;
  ctrlOrMetaKey: boolean;
}

export interface SelectionResult {
  selectedIds: Set<string>;
  lastSelectedId: string | null;
}

export function computeNextSelection(input: SelectionInput): SelectionResult {
  const {
    orderedIds,
    selectedIds,
    lastSelectedId,
    clickedId,
    shiftKey,
    ctrlOrMetaKey,
  } = input;

  const next = new Set(selectedIds);

  if (shiftKey && lastSelectedId) {
    const start = orderedIds.indexOf(lastSelectedId);
    const end = orderedIds.indexOf(clickedId);

    if (start !== -1 && end !== -1) {
      const [from, to] = start < end ? [start, end] : [end, start];
      const range = orderedIds.slice(from, to + 1);
      if (!ctrlOrMetaKey) {
        next.clear();
      }
      for (const id of range) next.add(id);
      return { selectedIds: next, lastSelectedId: clickedId };
    }
  }

  if (ctrlOrMetaKey) {
    if (next.has(clickedId)) next.delete(clickedId);
    else next.add(clickedId);
    return { selectedIds: next, lastSelectedId: clickedId };
  }

  if (next.size === 1 && next.has(clickedId)) {
    return { selectedIds: new Set(), lastSelectedId: null };
  }

  return { selectedIds: new Set([clickedId]), lastSelectedId: clickedId };
}
