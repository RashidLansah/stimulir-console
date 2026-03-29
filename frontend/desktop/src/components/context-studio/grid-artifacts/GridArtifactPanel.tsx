import { useEffect, useMemo, useRef, useState } from 'react';
import type { ArtifactRecord } from '@/lib/types/artifacts';
import {
  buildEditedGridArtifactContent,
  buildGridDisplayModel,
  formatGridCellValue,
  parseGridArtifactContent,
  stringifyGridCellValue,
  type GridDisplayCell,
  type GridDisplayColumn,
  type GridDisplayRow,
} from '@/lib/types/grid-artifacts';
import { cn } from '@/lib/utils';

interface GridArtifactPanelProps {
  artifact: ArtifactRecord;
  className?: string;
  onRepairArtifact?: (artifact: ArtifactRecord) => void | Promise<void>;
  onSaveArtifact?: (artifact: ArtifactRecord, content: string) => void | Promise<void>;
}

interface GridSelection {
  row: number;
  col: number;
}

type DraftEdits = Record<string, unknown>;

function hasDraftEdit(edits: DraftEdits, key: string): boolean {
  return Object.prototype.hasOwnProperty.call(edits, key);
}

function columnWidthClass(width?: GridDisplayColumn['width']): string {
  if (typeof width === 'number') {
    if (width <= 96) return 'w-24 min-w-24';
    if (width <= 128) return 'w-32 min-w-32';
    if (width <= 160) return 'w-40 min-w-40';
    if (width <= 192) return 'w-48 min-w-48';
    if (width <= 256) return 'w-64 min-w-64';
    return 'w-80 min-w-80';
  }

  switch (width) {
    case 'xs':
      return 'w-24 min-w-24';
    case 'sm':
      return 'w-32 min-w-32';
    case 'lg':
      return 'w-56 min-w-56';
    case 'xl':
      return 'w-72 min-w-72';
    case 'md':
    default:
      return 'w-40 min-w-40';
  }
}

function gridHeightClass(height: number | 'sm' | 'md' | 'lg' | 'xl' | undefined, rowCount: number): string {
  if (typeof height === 'number') {
    if (height <= 320) return 'h-80';
    if (height <= 480) return 'h-[min(64vh,32rem)]';
    if (height <= 640) return 'h-[min(72vh,42rem)]';
    return 'h-[min(80vh,56rem)]';
  }

  switch (height) {
    case 'sm':
      return 'h-80';
    case 'xl':
      return 'h-[min(80vh,56rem)]';
    case 'lg':
      return 'h-[min(74vh,48rem)]';
    case 'md':
      return 'h-[min(68vh,40rem)]';
    default:
      if (rowCount <= 8) return 'h-[min(58vh,28rem)]';
      if (rowCount <= 14) return 'h-[min(68vh,40rem)]';
      if (rowCount <= 24) return 'h-[min(74vh,48rem)]';
      return 'h-[min(80vh,56rem)]';
  }
}

function alignClass(align: GridDisplayColumn['align']): string {
  if (align === 'center') return 'text-center';
  if (align === 'right') return 'text-right';
  return 'text-left';
}

function cellCoordinate(columnIndex: number, rowIndex: number): string {
  let current = columnIndex + 1;
  let column = '';
  while (current > 0) {
    const remainder = (current - 1) % 26;
    column = String.fromCharCode(65 + remainder) + column;
    current = Math.floor((current - 1) / 26);
  }
  return `${column}${rowIndex + 1}`;
}

function sortRows(
  rows: Array<{ id: string; cells: GridDisplayCell[] }>,
  columns: GridDisplayColumn[],
  sort: { columnId: string; direction: 'asc' | 'desc' } | null,
  edits: DraftEdits
) {
  if (!sort) return rows;
  const columnIndex = columns.findIndex((column) => column.id === sort.columnId);
  if (columnIndex < 0) return rows;

  return [...rows].sort((left, right) => {
    const leftCell = left.cells[columnIndex];
    const rightCell = right.cells[columnIndex];
    const leftValue = stringifyGridCellValue(edits[leftCell.key] ?? leftCell.value).toLowerCase();
    const rightValue = stringifyGridCellValue(edits[rightCell.key] ?? rightCell.value).toLowerCase();
    if (leftValue === rightValue) return 0;
    const result = leftValue > rightValue ? 1 : -1;
    return sort.direction === 'asc' ? result : -result;
  });
}

function filterRows(
  rows: Array<{ id: string; cells: GridDisplayCell[] }>,
  query: string,
  edits: DraftEdits
) {
  const normalized = query.trim().toLowerCase();
  if (!normalized) return rows;

  return rows.filter((row) =>
    row.cells.some((cell) => stringifyGridCellValue(edits[cell.key] ?? cell.value).toLowerCase().includes(normalized))
  );
}

function buildTsv(
  columns: GridDisplayColumn[],
  rows: Array<{ id: string; cells: GridDisplayCell[] }>,
  edits: DraftEdits
): string {
  const header = columns.map((column) => column.label).join('\t');
  const body = rows.map((row) =>
    row.cells
      .map((cell, index) => {
        const draftApplied = hasDraftEdit(edits, cell.key);
        return formatGridCellValue(
          edits[cell.key] ?? cell.value,
          columns[index]?.dataType || cell.dataType,
          draftApplied ? undefined : cell.display
        );
      })
      .join('\t')
  );
  return [header, ...body].join('\n');
}

function downloadBlob(filename: string, content: string, mimeType: string) {
  const blob = new Blob([content], { type: mimeType });
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = objectUrl;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(objectUrl);
}

function downloadXlsx(
  gridId: string,
  columns: GridDisplayColumn[],
  rows: GridDisplayRow[],
  draftEdits: DraftEdits
) {
  void import('xlsx').then((XLSX) => {
    const headers = columns.map((c) => c.label);
    const data = rows.map((row) =>
      row.cells.map((cell) => {
        const draft = draftEdits[cell.key];
        const value = draft !== undefined ? draft : cell.value;
        return value;
      })
    );
    const ws = XLSX.utils.aoa_to_sheet([headers, ...data]);
    const wb = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(wb, ws, 'Sheet1');
    XLSX.writeFile(wb, `${gridId}.xlsx`);
  });
}

export function GridArtifactPanel({ artifact, className, onRepairArtifact, onSaveArtifact }: GridArtifactPanelProps) {
  const parsed = useMemo(() => parseGridArtifactContent(artifact.content || ''), [artifact.content]);
  const display = useMemo(() => {
    const model = parsed ? buildGridDisplayModel(parsed) : null;
    if (model && model.capabilities.editable === undefined) {
      model.capabilities = { ...model.capabilities, editable: true };
    }
    // Ensure all columns/cells default to editable when grid-level is editable
    if (model && model.capabilities.editable !== false) {
      for (const col of model.columns) {
        if (col.editable === undefined) col.editable = true;
      }
      for (const row of model.rows) {
        for (const cell of row.cells) {
          if (cell.editable === undefined) cell.editable = true;
        }
      }
    }
    return model;
  }, [parsed]);
  const gridRef = useRef<HTMLDivElement | null>(null);
  const inlineInputRef = useRef<HTMLInputElement | null>(null);
  const saveTimerRef = useRef<number | null>(null);
  const [query, setQuery] = useState('');
  const [sort, setSort] = useState<{ columnId: string; direction: 'asc' | 'desc' } | null>(null);
  const [selection, setSelection] = useState<GridSelection | null>(null);
  const [draftEdits, setDraftEdits] = useState<DraftEdits>({});
  const [editingCellKey, setEditingCellKey] = useState<string | null>(null);
  const [repairing, setRepairing] = useState(false);
  const [saveState, setSaveState] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle');
  const [saveError, setSaveError] = useState<string | null>(null);

  useEffect(() => {
    if (!display) {
      setSort(null);
      setSelection(null);
      setDraftEdits({});
      setEditingCellKey(null);
      setSaveState('idle');
      setSaveError(null);
      return;
    }
    const initialSort = display.state.sort?.[0];
    const columnId = String(initialSort?.column_id || initialSort?.column || '').trim();
    const direction = initialSort?.direction === 'desc' ? 'desc' : 'asc';
    setSort(columnId ? { columnId, direction } : null);
    setDraftEdits({});
    setEditingCellKey(null);
    const selectedRow = Math.max(0, Number(display.state.selection?.row || 0));
    const selectedCol = Math.max(0, Number(display.state.selection?.col || 0));
    setSelection(display.rows.length && display.columns.length ? { row: selectedRow, col: selectedCol } : null);
  }, [display?.gridId]);

  useEffect(
    () => () => {
      if (saveTimerRef.current) {
        window.clearTimeout(saveTimerRef.current);
      }
    },
    []
  );

  const filteredRows = useMemo(() => (display ? filterRows(display.rows, query, draftEdits) : []), [display, draftEdits, query]);
  const visibleRows = useMemo(
    () => (display ? sortRows(filteredRows, display.columns, sort, draftEdits) : []),
    [display, draftEdits, filteredRows, sort]
  );
  const activeCell =
    display && selection && visibleRows[selection.row] && display.columns[selection.col]
      ? visibleRows[selection.row].cells[selection.col]
      : null;
  const activeColumn = display && selection ? display.columns[selection.col] : null;
  const activeValue = activeCell ? draftEdits[activeCell.key] ?? activeCell.value : '';
  const canEditActiveCell = display?.capabilities.editable !== false && activeCell?.editable !== false && Boolean(activeCell);

  useEffect(() => {
    if (!display || !display.rows.length || !display.columns.length) {
      setSelection(null);
      setEditingCellKey(null);
      return;
    }
    setSelection((previous) => {
      if (!previous) return { row: 0, col: 0 };
      return {
        row: Math.min(previous.row, Math.max(visibleRows.length - 1, 0)),
        col: Math.min(previous.col, Math.max(display.columns.length - 1, 0)),
      };
    });
  }, [display, visibleRows.length]);

  useEffect(() => {
    if (!editingCellKey) return;
    if (!activeCell || activeCell.key !== editingCellKey) {
      setEditingCellKey(null);
    }
  }, [activeCell, editingCellKey]);

  useEffect(() => {
    if (!editingCellKey || !inlineInputRef.current) return;
    inlineInputRef.current.focus();
    inlineInputRef.current.select();
  }, [editingCellKey]);

  useEffect(() => {
    if (!onSaveArtifact || !parsed || !display || display.capabilities.editable === false) {
      if (!Object.keys(draftEdits).length) {
        setSaveState('idle');
        setSaveError(null);
      }
      return;
    }

    if (!Object.keys(draftEdits).length) {
      if (saveState === 'saved') {
        const resetTimer = window.setTimeout(() => setSaveState('idle'), 1200);
        return () => window.clearTimeout(resetTimer);
      }
      return;
    }

    const nextContent = buildEditedGridArtifactContent(parsed, display, draftEdits);
    if (nextContent === artifact.content) {
      return;
    }

    if (saveTimerRef.current) {
      window.clearTimeout(saveTimerRef.current);
    }

    saveTimerRef.current = window.setTimeout(() => {
      const saveSnapshot = { ...draftEdits };
      const saveContent = buildEditedGridArtifactContent(parsed, display, saveSnapshot);
      setSaveState('saving');
      setSaveError(null);

      void Promise.resolve(onSaveArtifact(artifact, saveContent))
        .then(() => {
          setDraftEdits((previous) => {
            const next = { ...previous };
            for (const [key, value] of Object.entries(saveSnapshot)) {
              if (Object.is(previous[key], value)) {
                delete next[key];
              }
            }
            return next;
          });
          setSaveState('saved');
        })
        .catch((error: unknown) => {
          setSaveState('error');
          setSaveError(String((error as { message?: string } | null)?.message || 'Failed to auto-save artifact.'));
        });
    }, 700);

    return () => {
      if (saveTimerRef.current) {
        window.clearTimeout(saveTimerRef.current);
      }
    };
  }, [artifact, display, draftEdits, onSaveArtifact, parsed, saveState]);

  const handleRepairArtifact = async () => {
    if (!onRepairArtifact || repairing) return;
    setRepairing(true);
    try {
      await onRepairArtifact(artifact);
    } finally {
      setRepairing(false);
    }
  };

  if (!parsed || !display) {
    return (
      <div className={cn('space-y-3 p-4', className)}>
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span>Grid artifact payload is invalid or uses an unsupported shape.</span>
            {onRepairArtifact ? (
              <button
                type="button"
                onClick={() => void handleRepairArtifact()}
                disabled={repairing}
                className="inline-flex items-center rounded-lg border border-red-300 bg-white px-3 py-1.5 text-xs font-medium text-red-700 transition-colors hover:bg-red-100 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {repairing ? 'Fixing artifact...' : 'Fix malformed artifact'}
              </button>
            ) : null}
          </div>
        </div>
        <pre className="overflow-x-auto rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] p-4 text-xs text-foreground">
          {artifact.content}
        </pre>
      </div>
    );
  }
  const canExportCsv =
    display.capabilities.export === true ||
    (typeof display.capabilities.export === 'object' && display.capabilities.export.csv !== false);
  const canExportJson =
    display.capabilities.export === true ||
    (typeof display.capabilities.export === 'object' && display.capabilities.export.json !== false);
  const canExportXlsx =
    display.capabilities.export === true ||
    (typeof display.capabilities.export === 'object' && display.capabilities.export.xlsx !== false);

  const handleHeaderSort = (columnId: string) => {
    setSort((previous) => {
      if (!previous || previous.columnId !== columnId) return { columnId, direction: 'asc' };
      if (previous.direction === 'asc') return { columnId, direction: 'desc' };
      return null;
    });
  };

  const handleCopyVisible = async () => {
    await navigator.clipboard.writeText(buildTsv(display.columns, visibleRows, draftEdits));
  };

  const startEditingCell = (row: number, col: number) => {
    const rowData = visibleRows[row];
    const cell = rowData?.cells[col];
    // Allow editing if the grid-level capability is true, even if the individual
    // cell/column didn't explicitly set editable (default-open policy).
    const gridEditable = display.capabilities.editable !== false;
    const cellEditable = cell?.editable !== false;
    if (!gridEditable || !cellEditable || !cell) return;
    setSelection({ row, col });
    setEditingCellKey(cell.key);
  };

  const startKeyboardEditing = (cell: GridDisplayCell, nextValue?: string) => {
    if (nextValue !== undefined) {
      setDraftEdits((previous) => ({ ...previous, [cell.key]: nextValue }));
    }
    setEditingCellKey(cell.key);
  };

  const handleKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (!display.columns.length || !visibleRows.length) return;

    const isPrintableKey =
      event.key.length === 1 &&
      !event.metaKey &&
      !event.ctrlKey &&
      !event.altKey;

    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'c' && activeCell) {
      event.preventDefault();
      const draftApplied = hasDraftEdit(draftEdits, activeCell.key);
      void navigator.clipboard.writeText(
        formatGridCellValue(
          activeValue,
          activeColumn?.dataType || activeCell.dataType,
          draftApplied ? undefined : activeCell.display
        )
      );
      return;
    }

    if (editingCellKey) {
      return;
    }

    if (!selection) {
      setSelection({ row: 0, col: 0 });
      return;
    }

    const maxRow = Math.max(visibleRows.length - 1, 0);
    const maxCol = Math.max(display.columns.length - 1, 0);
    if (event.key === 'Enter' && canEditActiveCell && activeCell) {
      event.preventDefault();
      startKeyboardEditing(activeCell);
    } else if (event.key === 'F2' && canEditActiveCell && activeCell) {
      event.preventDefault();
      startKeyboardEditing(activeCell);
    } else if ((event.key === 'Backspace' || event.key === 'Delete') && canEditActiveCell && activeCell) {
      event.preventDefault();
      startKeyboardEditing(activeCell, '');
    } else if (isPrintableKey && canEditActiveCell && activeCell) {
      event.preventDefault();
      startKeyboardEditing(activeCell, event.key);
    } else if (event.key === 'ArrowDown' || event.key === 'Enter') {
      event.preventDefault();
      setSelection({ row: Math.min(selection.row + 1, maxRow), col: selection.col });
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      setSelection({ row: Math.max(selection.row - 1, 0), col: selection.col });
    } else if (event.key === 'ArrowRight' || event.key === 'Tab') {
      event.preventDefault();
      setSelection({ row: selection.row, col: Math.min(selection.col + 1, maxCol) });
    } else if (event.key === 'ArrowLeft') {
      event.preventDefault();
      setSelection({ row: selection.row, col: Math.max(selection.col - 1, 0) });
    }
  };

  return (
    <div className={cn('space-y-4 p-4', className)}>
      <div className="overflow-hidden rounded-2xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] shadow-[var(--chat-shadow-sm)]">
        <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-accent-soft,28_30%_95%))] px-4 py-4">
          <div className="space-y-2">
            <div>
              <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-[hsl(var(--chat-muted,30_10%_55%))]">
                Grid artifact
              </p>
              <h3 className="text-base font-semibold text-foreground">{display.title}</h3>
            </div>
            <div className="flex flex-wrap gap-2 text-[11px] text-[hsl(var(--chat-muted,30_10%_55%))]">
              <span className="rounded-full border border-[hsl(var(--chat-border,30_15%_90%))] bg-white px-2 py-1">
                {visibleRows.length} rows
              </span>
              <span className="rounded-full border border-[hsl(var(--chat-border,30_15%_90%))] bg-white px-2 py-1">
                {display.columns.length} columns
              </span>
              {display.activeSheetName && (
                <span className="rounded-full border border-[hsl(var(--chat-border,30_15%_90%))] bg-white px-2 py-1">
                  {display.activeSheetName}
                </span>
              )}
              {display.source?.label && (
                <span className="rounded-full border border-[hsl(var(--chat-border,30_15%_90%))] bg-white px-2 py-1">
                  {display.source.label}
                </span>
              )}
              {display.source?.vendor_type && (
                <span className="rounded-full border border-[hsl(var(--chat-border,30_15%_90%))] bg-white px-2 py-1 font-mono">
                  {display.source.vendor_type}
                </span>
              )}
              {display.capabilities.formulas && (
                <span className="rounded-full border border-[hsl(var(--chat-border,30_15%_90%))] bg-white px-2 py-1">
                  formulas
                </span>
              )}
              {display.capabilities.editable && (
                <span className="rounded-full border border-[hsl(var(--chat-border,30_15%_90%))] bg-white px-2 py-1">
                  editable
                </span>
              )}
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => void handleCopyVisible()}
              className="rounded-lg border border-[hsl(var(--chat-border,30_15%_90%))] bg-white px-3 py-2 text-xs font-medium text-foreground transition hover:bg-[hsl(var(--chat-bg,30_25%_98%))]"
            >
              Copy TSV
            </button>
            {canExportCsv && (
              <button
                type="button"
                onClick={() =>
                  downloadBlob(`${display.gridId}.csv`, buildTsv(display.columns, visibleRows, draftEdits), 'text/csv;charset=utf-8')
                }
                className="rounded-lg border border-[hsl(var(--chat-border,30_15%_90%))] bg-white px-3 py-2 text-xs font-medium text-foreground transition hover:bg-[hsl(var(--chat-bg,30_25%_98%))]"
              >
                Download CSV
              </button>
            )}
            {canExportJson && (
              <button
                type="button"
                onClick={() =>
                  downloadBlob(
                    `${display.gridId}.json`,
                    JSON.stringify(parsed, null, 2),
                    'application/json;charset=utf-8'
                  )
                }
                className="rounded-lg border border-[hsl(var(--chat-border,30_15%_90%))] bg-white px-3 py-2 text-xs font-medium text-foreground transition hover:bg-[hsl(var(--chat-bg,30_25%_98%))]"
              >
                Download JSON
              </button>
            )}
            {canExportXlsx && (
              <button
                type="button"
                onClick={() => downloadXlsx(display.gridId, display.columns, visibleRows, draftEdits)}
                className="rounded-lg border border-[hsl(var(--chat-border,30_15%_90%))] bg-white px-3 py-2 text-xs font-medium text-foreground transition hover:bg-[hsl(var(--chat-bg,30_25%_98%))]"
              >
                Download XLSX
              </button>
            )}
          </div>
        </div>

        <div className="grid gap-3 border-b border-[hsl(var(--chat-border,30_15%_90%))] px-4 py-3 lg:grid-cols-[minmax(0,1fr)_minmax(18rem,24rem)]">
          <label className="block space-y-1">
            <span className="text-[11px] font-semibold uppercase tracking-[0.16em] text-[hsl(var(--chat-muted,30_10%_55%))]">
              Filter rows
            </span>
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Search across visible cells"
              className="w-full rounded-lg border border-[hsl(var(--chat-border,30_15%_90%))] bg-white px-3 py-2 text-sm text-foreground outline-none ring-0 placeholder:text-[hsl(var(--chat-muted,30_10%_55%))] focus:border-[hsl(var(--chat-accent,28_41%_63%))]"
            />
          </label>
          <div className="space-y-1 rounded-lg border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-bg,30_25%_98%))] px-3 py-2">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11px] font-semibold uppercase tracking-[0.16em] text-[hsl(var(--chat-muted,30_10%_55%))]">
                {selection ? `Cell ${cellCoordinate(selection.col, selection.row)}` : 'Formula bar'}
              </span>
              {activeCell?.formula && (
                <span className="rounded-full bg-white px-2 py-1 text-[10px] font-medium text-[hsl(var(--chat-muted,30_10%_55%))]">
                  {activeCell.formula}
                </span>
              )}
            </div>
            {canEditActiveCell ? (
              <input
                value={String(activeValue ?? '')}
                onChange={(event) => {
                  if (!activeCell) return;
                  setDraftEdits((previous) => ({ ...previous, [activeCell.key]: event.target.value }));
                }}
                className="w-full rounded-md border border-[hsl(var(--chat-border,30_15%_90%))] bg-white px-3 py-2 text-sm text-foreground outline-none placeholder:text-[hsl(var(--chat-muted,30_10%_55%))] focus:border-[hsl(var(--chat-accent,28_41%_63%))]"
              />
            ) : (
              <div className="min-h-10 rounded-md border border-[hsl(var(--chat-border,30_15%_90%))] bg-white px-3 py-2 text-sm text-foreground">
                {activeCell && activeColumn
                  ? formatGridCellValue(
                      activeValue,
                      activeColumn.dataType || activeCell.dataType,
                      hasDraftEdit(draftEdits, activeCell.key) ? undefined : activeCell.display
                    )
                  : 'Select a cell to inspect its value'}
              </div>
            )}
            {display.capabilities.editable && onSaveArtifact && (
              <p
                className={cn(
                  'text-[11px]',
                  saveState === 'error'
                    ? 'text-red-600'
                    : 'text-[hsl(var(--chat-muted,30_10%_55%))]'
                )}
              >
                {saveState === 'saving'
                  ? 'Auto-saving changes...'
                  : saveState === 'saved'
                  ? 'Changes auto-saved.'
                  : saveState === 'error'
                  ? saveError || 'Failed to auto-save artifact.'
                  : canEditActiveCell
                  ? 'Changes auto-save after you pause typing.'
                  : 'Select an editable cell to update this artifact.'}
              </p>
            )}
          </div>
        </div>

        <div
          ref={gridRef}
          tabIndex={0}
          onKeyDown={handleKeyDown}
          className={cn(
            'overflow-auto bg-[hsl(var(--chat-bg,30_25%_98%))] outline-none focus:ring-2 focus:ring-[hsl(var(--chat-accent,28_41%_63%))] focus:ring-offset-0',
            gridHeightClass(display.view.initial_height, visibleRows.length)
          )}
        >
          {visibleRows.length === 0 ? (
            <div className="flex h-full items-center justify-center px-6 py-10 text-sm text-[hsl(var(--chat-muted,30_10%_55%))]">
              No rows match the current filter.
            </div>
          ) : (
            <table className="min-w-full border-separate border-spacing-0 text-sm">
              <thead>
                <tr>
                  <th className="sticky top-0 left-0 z-30 w-14 border-b border-r border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-bg-assistant,0_0%_96%))] px-3 py-2 text-left text-[11px] font-semibold uppercase tracking-[0.16em] text-[hsl(var(--chat-muted,30_10%_55%))]">
                    #
                  </th>
                  {display.columns.map((column) => {
                    const isSorted = sort?.columnId === column.id;
                    return (
                      <th
                        key={column.id}
                        className={cn(
                          'sticky top-0 z-20 border-b border-r border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-bg-assistant,0_0%_96%))] px-3 py-2',
                          columnWidthClass(column.width),
                          alignClass(column.align)
                        )}
                      >
                        <button
                          type="button"
                          onClick={() => handleHeaderSort(column.id)}
                          className={cn(
                            'flex w-full items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.12em]',
                            column.align === 'right' ? 'justify-end' : column.align === 'center' ? 'justify-center' : 'justify-start',
                            'text-[hsl(var(--chat-muted,30_10%_55%))]'
                          )}
                        >
                          <span>{column.label}</span>
                          {isSorted && <span>{sort?.direction === 'asc' ? 'ASC' : 'DESC'}</span>}
                        </button>
                      </th>
                    );
                  })}
                </tr>
              </thead>
              <tbody>
                {visibleRows.map((row, rowIndex) => (
                  <tr key={row.id}>
                    <th className="sticky left-0 z-10 w-14 border-b border-r border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-3 py-2 text-left text-xs text-[hsl(var(--chat-muted,30_10%_55%))]">
                      {rowIndex + 1}
                    </th>
                    {row.cells.map((cell, colIndex) => {
                      const column = display.columns[colIndex];
                      const selected = selection?.row === rowIndex && selection?.col === colIndex;
                      const editable = display.capabilities.editable !== false && cell.editable !== false;
                      const value = draftEdits[cell.key] ?? cell.value;
                      const draftApplied = hasDraftEdit(draftEdits, cell.key);
                      return (
                        <td
                          key={cell.key}
                          className={cn(
                            'border-b border-r border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))]',
                            columnWidthClass(column.width)
                          )}
                        >
                          {editingCellKey === cell.key ? (
                            <div className="px-2 py-2">
                              <input
                                ref={inlineInputRef}
                                aria-label={`Edit cell ${cellCoordinate(colIndex, rowIndex)}`}
                                value={String(value ?? '')}
                                onChange={(event) => {
                                  setDraftEdits((previous) => ({ ...previous, [cell.key]: event.target.value }));
                                }}
                                onBlur={() => {
                                  setEditingCellKey(null);
                                  gridRef.current?.focus();
                                }}
                                onKeyDown={(event) => {
                                  event.stopPropagation();
                                  if (event.key === 'Enter') {
                                    event.preventDefault();
                                    setEditingCellKey(null);
                                    gridRef.current?.focus();
                                  } else if (event.key === 'Escape') {
                                    event.preventDefault();
                                    setEditingCellKey(null);
                                    gridRef.current?.focus();
                                  }
                                }}
                                className={cn(
                                  'w-full rounded-md border border-[hsl(var(--chat-accent,28_41%_63%))] bg-white px-2 py-1 text-[13px] text-foreground outline-none',
                                  column.align === 'right'
                                    ? 'text-right'
                                    : column.align === 'center'
                                    ? 'text-center'
                                    : 'text-left'
                                )}
                              />
                            </div>
                          ) : (
                            <button
                              type="button"
                              onClick={(event) => {
                                setSelection({ row: rowIndex, col: colIndex });
                                if (editable && (selected || event.detail >= 2)) {
                                  setEditingCellKey(cell.key);
                                  return;
                                }
                                setEditingCellKey(null);
                                gridRef.current?.focus();
                              }}
                              onDoubleClick={() => startEditingCell(rowIndex, colIndex)}
                              className={cn(
                                'block min-h-11 w-full px-3 py-2 font-mono text-[13px] transition',
                                alignClass(column.align),
                                selected
                                  ? 'bg-[hsl(var(--chat-accent-soft,28_30%_95%))] shadow-[inset_0_0_0_1px_hsl(var(--chat-accent,28_41%_63%))]'
                                  : 'hover:bg-[hsl(var(--chat-bg,30_25%_98%))]'
                              )}
                            >
                              <span className="block truncate">
                                {formatGridCellValue(
                                  value,
                                  column.dataType || cell.dataType,
                                  draftApplied ? undefined : cell.display
                                ) || '\u00A0'}
                              </span>
                            </button>
                          )}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        {display.deltaCount > 0 && (
          <div className="border-t border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-bg,30_25%_98%))] px-4 py-2 text-[11px] text-[hsl(var(--chat-muted,30_10%_55%))]">
            {display.deltaCount} delta entries attached. The current renderer uses the canonical snapshot in `model`.
          </div>
        )}
      </div>
    </div>
  );
}
