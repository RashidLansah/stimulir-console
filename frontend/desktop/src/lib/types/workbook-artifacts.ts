import FormulaParser from 'fast-formula-parser';
import {
  buildEditedGridArtifactContent,
  buildGridDisplayModel,
  GRID_ARTIFACT_MIME,
  normalizeGridArtifactEnvelope,
  parseGridArtifactContent,
  type GridArtifactCellMeta,
  type GridDisplayCell,
  type GridDisplayModel,
  type NormalizedGridArtifactEnvelope,
} from './grid-artifacts';

export const WORKBOOK_ARTIFACT_MIME = 'application/vnd.stimulir.workbook+json' as const;

type WorkbookCellRef = { sheet?: string; row: number; col: number };
type WorkbookRangeRef = { sheet?: string; from: { row: number; col: number }; to: { row: number; col: number } };
type WorkbookSheetModel = Extract<NormalizedGridArtifactEnvelope['model'], { kind: 'sheet' }>;
type WorkbookSheet = WorkbookSheetModel['sheets'][number];

interface IndexedSheetDisplay {
  key: string;
  display: GridDisplayModel;
}

interface WorkbookIndex {
  sheets: IndexedSheetDisplay[];
  byAlias: Map<string, IndexedSheetDisplay>;
}

function asObject(value: unknown): Record<string, unknown> | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
  return value as Record<string, unknown>;
}

function asString(value: unknown): string | undefined {
  return typeof value === 'string' && value.trim() ? value.trim() : undefined;
}

function sanitizeJsonLike(raw: string): string {
  return String(raw || '')
    .replace(/[\u200B-\u200D\u2060\uFEFF]/g, '')
    .replace(/[\u201C\u201D]/g, '"')
    .replace(/[\u2018\u2019]/g, "'")
    .replace(/,\s*([}\]])/g, '$1');
}

function extractBalancedJsonObject(raw: string): string | null {
  const start = raw.indexOf('{');
  if (start === -1) return null;

  let depth = 0;
  let inString = false;
  let escaped = false;

  for (let index = start; index < raw.length; index += 1) {
    const char = raw[index];

    if (inString) {
      if (escaped) {
        escaped = false;
        continue;
      }
      if (char === '\\') {
        escaped = true;
        continue;
      }
      if (char === '"') {
        inString = false;
      }
      continue;
    }

    if (char === '"') {
      inString = true;
      continue;
    }
    if (char === '{') {
      depth += 1;
      continue;
    }
    if (char === '}') {
      depth -= 1;
      if (depth === 0) {
        return raw.slice(start, index + 1);
      }
    }
  }

  return null;
}

function extractBalancedValueForKey(raw: string, key: string): string | null {
  const keyPattern = new RegExp(`"${key}"\\s*:`, 'i');
  const match = keyPattern.exec(raw);
  if (!match) return null;

  let index = match.index + match[0].length;
  while (index < raw.length && /\s/.test(raw[index])) index += 1;
  if (index >= raw.length) return null;

  const opener = raw[index];
  const closer = opener === '{' ? '}' : opener === '[' ? ']' : null;
  if (!closer) return null;

  let depth = 0;
  let inString = false;
  let escaped = false;

  for (let cursor = index; cursor < raw.length; cursor += 1) {
    const char = raw[cursor];

    if (inString) {
      if (escaped) {
        escaped = false;
        continue;
      }
      if (char === '\\') {
        escaped = true;
        continue;
      }
      if (char === '"') {
        inString = false;
      }
      continue;
    }

    if (char === '"') {
      inString = true;
      continue;
    }
    if (char === opener) {
      depth += 1;
      continue;
    }
    if (char === closer) {
      depth -= 1;
      if (depth === 0) {
        return raw.slice(index, cursor + 1);
      }
    }
  }

  return null;
}

function extractStringValue(raw: string, key: string): string | undefined {
  const pattern = new RegExp(`"${key}"\\s*:\\s*"((?:\\\\.|[^"\\\\])*)"`, 'i');
  const match = pattern.exec(raw);
  if (!match) return undefined;
  try {
    return JSON.parse(`"${match[1]}"`);
  } catch {
    return match[1];
  }
}

function parseJsonArray(raw: string | null): unknown[] | null {
  if (!raw) return null;
  try {
    const parsed = JSON.parse(sanitizeJsonLike(raw));
    return Array.isArray(parsed) ? parsed : null;
  } catch {
    return null;
  }
}

function parseJsonObject(raw: string): Record<string, unknown> | null {
  try {
    const parsed = JSON.parse(raw);
    if (typeof parsed === 'string') {
      try {
        return asObject(JSON.parse(parsed));
      } catch {
        return null;
      }
    }
    return asObject(parsed);
  } catch {
    return null;
  }
}

function extractJsonCandidate(raw: string): string | null {
  const withoutFences = raw.replace(/^```(?:json)?\s*/i, '').replace(/\s*```$/, '');
  const withoutArtifactTags = withoutFences.replace(/<\/?antArtifact\b[^>]*>/gi, '').trim();
  return extractBalancedJsonObject(withoutArtifactTags);
}

function parseLooseWorkbookEnvelope(raw: string): Record<string, unknown> | null {
  const normalized = sanitizeJsonLike(raw);
  if (!/"type"\s*:\s*"application\/vnd\.stimulir\.workbook\+json"/i.test(normalized)) {
    return null;
  }

  const modelRaw = extractBalancedValueForKey(normalized, 'model');
  const modelSource = modelRaw || normalized;
  const kind = extractStringValue(modelSource, 'kind');
  if (kind !== 'sheet' && kind !== 'workbook') return null;

  const sheets = parseJsonArray(extractBalancedValueForKey(modelSource, 'sheets'));
  if (!sheets) return null;

  let capabilities: Record<string, unknown> | undefined;
  const capabilitiesRaw = extractBalancedValueForKey(normalized, 'capabilities');
  if (capabilitiesRaw) {
    try {
      capabilities = JSON.parse(sanitizeJsonLike(capabilitiesRaw));
    } catch {
      // Ignore malformed optional metadata; the sheet model is the recoverable part.
    }
  }

  let state: Record<string, unknown> | undefined;
  const stateRaw = extractBalancedValueForKey(normalized, 'state');
  if (stateRaw) {
    try {
      state = JSON.parse(sanitizeJsonLike(stateRaw));
    } catch {
      // Ignore malformed optional metadata.
    }
  }

  return {
    type: WORKBOOK_ARTIFACT_MIME,
    schema_version: extractStringValue(normalized, 'schema_version') || '1.0.0',
    workbook_id:
      extractStringValue(normalized, 'workbook_id') ||
      extractStringValue(normalized, 'grid_id') ||
      extractStringValue(normalized, 'id') ||
      'workbook-artifact',
    title: extractStringValue(normalized, 'title') || extractStringValue(normalized, 'name'),
    capabilities: capabilities || { editable: true, formulas: true },
    state,
    model: {
      kind,
      title: extractStringValue(modelSource, 'title'),
      name: extractStringValue(modelSource, 'name'),
      sheets,
    },
  };
}

function normalizeWorkbookPayload(raw: Record<string, unknown>): NormalizedGridArtifactEnvelope | null {
  const model = asObject(raw.model);
  if (!model) return null;

  const nextModel = { ...model };
  if (String(nextModel.kind || '').trim().toLowerCase() === 'workbook') {
    nextModel.kind = 'sheet';
  }

  const capabilities = asObject(raw.capabilities) || {};
  const workbookId =
    asString(raw.workbook_id) ||
    asString(raw.grid_id) ||
    asString(raw.id) ||
    asString(raw.identifier) ||
    'workbook-artifact';

  const normalized = normalizeGridArtifactEnvelope({
    ...raw,
    type: WORKBOOK_ARTIFACT_MIME,
    grid_id: workbookId,
    capabilities: {
      editable: true,
      formulas: true,
      ...capabilities,
    },
    model: nextModel,
  });
  if (!normalized || normalized.model.kind !== 'sheet') return null;

  return {
    ...normalized,
    type: WORKBOOK_ARTIFACT_MIME,
    capabilities: {
      ...normalized.capabilities,
      editable: normalized.capabilities.editable !== false,
      formulas: true,
    },
  };
}

export function parseWorkbookArtifactContent(content: string): NormalizedGridArtifactEnvelope | null {
  const source = String(content || '').trim();
  if (!source) return null;

  const direct =
    parseJsonObject(sanitizeJsonLike(source)) ||
    (() => {
      const candidate = extractJsonCandidate(source);
      return candidate ? parseJsonObject(sanitizeJsonLike(candidate)) : null;
    })() ||
    parseLooseWorkbookEnvelope(source);
  if (direct) {
    const normalized = normalizeWorkbookPayload(direct);
    if (normalized) return normalized;
  }

  const gridCompatible = parseGridArtifactContent(
    source
      .replaceAll(WORKBOOK_ARTIFACT_MIME, GRID_ARTIFACT_MIME)
      .replace(/"kind"\s*:\s*"workbook"/gi, '"kind":"sheet"')
  );
  if (!gridCompatible || gridCompatible.model.kind !== 'sheet') return null;
  return {
    ...gridCompatible,
    type: WORKBOOK_ARTIFACT_MIME,
    capabilities: {
      ...gridCompatible.capabilities,
      formulas: true,
    },
  };
}

function normalizeAlias(value: string | undefined): string {
  return String(value || '').trim().replace(/^'|'$/g, '').toLowerCase();
}

function columnLetter(index: number): string {
  let current = index + 1;
  let result = '';
  while (current > 0) {
    const remainder = (current - 1) % 26;
    result = String.fromCharCode(65 + remainder) + result;
    current = Math.floor((current - 1) / 26);
  }
  return result;
}

function getCellMeta(sheet: WorkbookSheet, rowIndex: number, colIndex: number): GridArtifactCellMeta | undefined {
  return sheet.cell_meta[`${rowIndex}:${colIndex}`] || sheet.cell_meta[`${columnLetter(colIndex)}${rowIndex + 1}`];
}

function cellObject(value: unknown): Record<string, unknown> | null {
  const obj = asObject(value);
  if (!obj) return null;
  const hasCellShape = ['value', 'display', 'formula', 'data_type', 'dataType', 'format', 'style', 'align', 'editable']
    .some((key) => key in obj);
  return hasCellShape ? obj : null;
}

function formulaForRawCell(rawCell: unknown, meta?: GridArtifactCellMeta): string | undefined {
  return asString(cellObject(rawCell)?.formula) || asString(meta?.formula);
}

function buildWorkbookIndex(envelope: NormalizedGridArtifactEnvelope): WorkbookIndex {
  const byAlias = new Map<string, IndexedSheetDisplay>();
  const sheets: IndexedSheetDisplay[] = [];
  if (envelope.model.kind !== 'sheet') return { sheets, byAlias };

  const addAlias = (alias: string | undefined, item: IndexedSheetDisplay) => {
    const normalized = normalizeAlias(alias);
    if (normalized && !byAlias.has(normalized)) {
      byAlias.set(normalized, item);
    }
  };

  for (const sheet of envelope.model.sheets) {
    const display = buildGridDisplayModel({
      ...envelope,
      state: {
        ...envelope.state,
        active_sheet: sheet.id || sheet.name,
      },
    });
    if (!display) continue;
    const item = {
      key: sheet.id || sheet.name || display.activeSheetId || display.activeSheetName || `sheet-${sheets.length + 1}`,
      display,
    };
    sheets.push(item);
    addAlias(sheet.id, item);
    addAlias(sheet.name, item);
    addAlias(display.activeSheetId, item);
    addAlias(display.activeSheetName, item);
  }

  return { sheets, byAlias };
}

function coerceFormulaInput(value: unknown): unknown {
  if (value === null || value === undefined || value === '') return 0;
  if (typeof value === 'number' || typeof value === 'boolean') return value;
  if (typeof value !== 'string') return value;

  const trimmed = value.trim();
  if (!trimmed) return 0;
  const isPercent = trimmed.endsWith('%');
  const numeric = trimmed.replace(/[£$€,]/g, '').replace(/%$/, '').trim();
  if (/^-?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?$/.test(numeric)) {
    const parsed = Number(numeric.replace(/,/g, ''));
    if (Number.isFinite(parsed)) return isPercent ? parsed / 100 : parsed;
  }
  return trimmed;
}

function normalizeFormulaResult(value: unknown): unknown {
  if (Array.isArray(value)) return value.flat().find((item) => item !== undefined) ?? null;
  if (typeof value === 'number' && !Number.isFinite(value)) return '#NUM!';
  return value;
}

function createWorkbookEvaluator(envelope: NormalizedGridArtifactEnvelope) {
  const index = buildWorkbookIndex(envelope);
  const cache = new Map<string, unknown>();
  const visiting = new Set<string>();
  let activeFormulaSheet = '';

  const resolveSheet = (sheetName?: string): IndexedSheetDisplay | null => {
    const normalized = normalizeAlias(sheetName || activeFormulaSheet);
    if (normalized && index.byAlias.has(normalized)) return index.byAlias.get(normalized) || null;
    return index.sheets[0] || null;
  };

  const getCell = (sheetName: string | undefined, row: number, col: number): { cell: GridDisplayCell | null; sheet: IndexedSheetDisplay | null } => {
    const sheet = resolveSheet(sheetName);
    if (!sheet) return { cell: null, sheet: null };
    return {
      sheet,
      cell: sheet.display.rows[row - 1]?.cells[col - 1] || null,
    };
  };

  const evaluateCell = (sheetName: string | undefined, row: number, col: number): unknown => {
    const { cell, sheet } = getCell(sheetName, row, col);
    if (!cell || !sheet) return 0;

    const cacheKey = `${sheet.key}:${row}:${col}`;
    if (cache.has(cacheKey)) return cache.get(cacheKey);
    if (visiting.has(cacheKey)) return '#CYCLE!';

    if (!cell.formula) {
      const value = coerceFormulaInput(cell.value);
      cache.set(cacheKey, value);
      return value;
    }

    visiting.add(cacheKey);
    const previousSheet = activeFormulaSheet;
    activeFormulaSheet = sheet.key;
    try {
      const formula = cell.formula.trim().replace(/^=/, '');
      const result = normalizeFormulaResult(
        parser.parse(formula, {
          row,
          col,
          sheet: sheet.display.activeSheetName || sheet.display.activeSheetId || sheet.key,
        })
      );
      cache.set(cacheKey, result);
      return result;
    } catch {
      cache.set(cacheKey, '#ERROR!');
      return '#ERROR!';
    } finally {
      activeFormulaSheet = previousSheet;
      visiting.delete(cacheKey);
    }
  };

  const rangeValues = (ref: WorkbookRangeRef): unknown[][] => {
    const fromRow = Math.min(ref.from.row, ref.to.row);
    const toRow = Math.max(ref.from.row, ref.to.row);
    const fromCol = Math.min(ref.from.col, ref.to.col);
    const toCol = Math.max(ref.from.col, ref.to.col);
    const rows: unknown[][] = [];

    for (let row = fromRow; row <= toRow; row += 1) {
      const values: unknown[] = [];
      for (let col = fromCol; col <= toCol; col += 1) {
        values.push(evaluateCell(ref.sheet, row, col));
      }
      rows.push(values);
    }
    return rows;
  };

  const parser = new FormulaParser({
    onCell: (ref: WorkbookCellRef) => evaluateCell(ref.sheet, ref.row, ref.col),
    onRange: rangeValues,
  });

  return {
    evaluateCell,
  };
}

export function buildRecalculatedWorkbookArtifactContent(envelope: NormalizedGridArtifactEnvelope): string {
  if (envelope.model.kind !== 'sheet') return JSON.stringify(envelope, null, 2);
  const evaluator = createWorkbookEvaluator(envelope);

  const nextSheets = envelope.model.sheets.map((sheet) => ({
    ...sheet,
    rows: sheet.rows.map((row, rowIndex) => ({
      ...row,
      cells: row.cells.map((rawCell, colIndex) => {
        const formula = formulaForRawCell(rawCell, getCellMeta(sheet, rowIndex, colIndex));
        if (!formula) return rawCell;

        const result = evaluator.evaluateCell(sheet.id || sheet.name, rowIndex + 1, colIndex + 1);
        const nextCell: Record<string, unknown> = {
          ...(cellObject(rawCell) || {}),
          value: result,
          formula,
          editable: false,
        };
        delete nextCell.display;
        return nextCell;
      }),
    })),
  }));

  return JSON.stringify(
    {
      ...envelope,
      type: WORKBOOK_ARTIFACT_MIME,
      capabilities: {
        ...envelope.capabilities,
        formulas: true,
      },
      model: {
        ...envelope.model,
        sheets: nextSheets,
      },
    },
    null,
    2
  );
}

export function buildEditedWorkbookArtifactContent(
  envelope: NormalizedGridArtifactEnvelope,
  display: GridDisplayModel,
  edits: Record<string, unknown>
): string {
  const editedContent = buildEditedGridArtifactContent(envelope, display, edits);
  const editedEnvelope = parseWorkbookArtifactContent(editedContent);
  return editedEnvelope ? buildRecalculatedWorkbookArtifactContent(editedEnvelope) : editedContent;
}

export function buildWorkbookDisplayModel(envelope: NormalizedGridArtifactEnvelope): GridDisplayModel | null {
  if (envelope.model.kind !== 'sheet') return null;
  const baseDisplay = buildGridDisplayModel(envelope);
  if (!baseDisplay) return null;

  const evaluator = createWorkbookEvaluator(envelope);
  const activeSheetKey = baseDisplay.activeSheetId || baseDisplay.activeSheetName;

  return {
    ...baseDisplay,
    capabilities: {
      ...baseDisplay.capabilities,
      formulas: true,
    },
    rows: baseDisplay.rows.map((row, rowIndex) => ({
      ...row,
      cells: row.cells.map((cell, colIndex) => {
        if (!cell.formula) return cell;
        return {
          ...cell,
          value: evaluator.evaluateCell(activeSheetKey, rowIndex + 1, colIndex + 1),
          display: undefined,
          editable: false,
        };
      }),
    })),
  };
}
