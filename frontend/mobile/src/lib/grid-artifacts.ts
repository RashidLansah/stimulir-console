export const GRID_ARTIFACT_MIME = 'application/vnd.stimulir.grid+json' as const;

export type GridDataType =
  | 'string'
  | 'number'
  | 'currency'
  | 'percent'
  | 'date'
  | 'datetime'
  | 'boolean'
  | 'json';

type GridColumnWidth = 'xs' | 'sm' | 'md' | 'lg' | 'xl' | number;
type GridColumnAlign = 'left' | 'center' | 'right';

type GridArtifactColumn = {
  id?: string;
  key?: string;
  field?: string;
  header?: string;
  label?: string;
  headerName?: string;
  type?: GridDataType | string;
  data_type?: GridDataType;
  dataType?: GridDataType;
  format?: string;
  width?: GridColumnWidth;
  align?: GridColumnAlign;
  editable?: boolean;
  frozen?: boolean;
};

type GridArtifactCapabilities = {
  editable?: boolean;
  formulas?: boolean;
  sortable?: boolean;
  filterable?: boolean;
  export?: boolean | { csv?: boolean; xlsx?: boolean; json?: boolean };
  copy?: boolean;
};

type GridArtifactCellMeta = {
  display?: string;
  formula?: string;
  format?: string;
  style?: string;
  data_type?: GridDataType;
  dataType?: GridDataType;
  align?: GridColumnAlign;
  editable?: boolean;
};

type GridArtifactSheet = {
  id?: string;
  name?: string;
  columns?: GridArtifactColumn[];
  values?: unknown[][];
  rows?: Array<{ id?: string; cells?: unknown[] } | Record<string, unknown>>;
  cell_meta?: Record<string, GridArtifactCellMeta>;
};

type GridArtifactRecordModel = {
  kind: 'record';
  columns?: GridArtifactColumn[];
  rows: Array<Record<string, unknown>>;
};

type GridArtifactSheetModel = {
  kind: 'sheet';
  sheets?: GridArtifactSheet[];
  tabs?: GridArtifactSheet[];
  title?: string;
  name?: string;
  columns?: GridArtifactColumn[];
  values?: unknown[][];
  rows?: Array<{ id?: string; cells?: unknown[] } | Record<string, unknown>>;
  cell_meta?: Record<string, GridArtifactCellMeta>;
  detail_sections?: GridArtifactSheet[];
};

type GridArtifactEnvelope = {
  type: string;
  schema_version: string;
  grid_id: string;
  title?: string;
  source?: { label?: string; vendor_type?: string };
  capabilities: GridArtifactCapabilities;
  model: GridArtifactRecordModel | GridArtifactSheetModel;
};

export type GridDisplayColumn = {
  id: string;
  field: string;
  label: string;
  dataType: GridDataType;
  width?: GridColumnWidth;
  align: GridColumnAlign;
  editable: boolean;
};

export type GridDisplayCell = {
  key: string;
  rowId: string;
  columnId: string;
  value: unknown;
  display?: string;
  formula?: string;
  dataType: GridDataType;
  align: GridColumnAlign;
  editable: boolean;
};

export type GridDisplayRow = {
  id: string;
  cells: GridDisplayCell[];
};

export type GridDisplayModel = {
  title: string;
  gridId: string;
  activeSheetName?: string;
  columns: GridDisplayColumn[];
  rows: GridDisplayRow[];
  capabilities: GridArtifactCapabilities;
  source?: { label?: string; vendor_type?: string };
};

function asObject(value: unknown): Record<string, unknown> | null {
  return value && typeof value === 'object' && !Array.isArray(value) ? (value as Record<string, unknown>) : null;
}

function asString(value: unknown): string | undefined {
  return typeof value === 'string' && value.trim() ? value.trim() : undefined;
}

function asBoolean(value: unknown): boolean | undefined {
  return typeof value === 'boolean' ? value : undefined;
}

function inferDataType(value: unknown): GridDataType {
  if (typeof value === 'number') return 'number';
  if (typeof value === 'boolean') return 'boolean';
  if (typeof value === 'string') {
    const trimmed = value.trim();
    if (!trimmed) return 'string';
    if (/^\d{4}-\d{2}-\d{2}$/.test(trimmed)) return 'date';
    if (/^\d{4}-\d{2}-\d{2}T/.test(trimmed)) return 'datetime';
    return 'string';
  }
  if (value && typeof value === 'object') return 'json';
  return 'string';
}

function normalizeDataType(value: unknown): GridDataType {
  const raw = String(value || '').trim().toLowerCase();
  if (raw === 'currency' || raw === 'money') return 'currency';
  if (raw === 'percent' || raw === 'percentage') return 'percent';
  if (raw === 'number' || raw === 'int' || raw === 'integer' || raw === 'float' || raw === 'decimal') return 'number';
  if (raw === 'date') return 'date';
  if (raw === 'datetime' || raw === 'timestamp') return 'datetime';
  if (raw === 'boolean' || raw === 'bool') return 'boolean';
  if (raw === 'json') return 'json';
  return 'string';
}

function normalizeAlign(value: unknown, dataType: GridDataType): GridColumnAlign {
  const raw = String(value || '').trim().toLowerCase();
  if (raw === 'center') return 'center';
  if (raw === 'right') return 'right';
  if (raw === 'left') return 'left';
  return dataType === 'number' || dataType === 'currency' || dataType === 'percent' ? 'right' : 'left';
}

function normalizeCapabilities(raw: unknown): GridArtifactCapabilities {
  const obj = asObject(raw);
  if (!obj) return { editable: true };

  const exportObj = asObject(obj.export);
  const exportCaps =
    exportObj && Object.keys(exportObj).length > 0
      ? {
          csv: asBoolean(exportObj.csv),
          xlsx: asBoolean(exportObj.xlsx),
          json: asBoolean(exportObj.json),
        }
      : undefined;

  return {
    editable: asBoolean(obj.editable) ?? true,
    formulas: asBoolean(obj.formulas),
    sortable: asBoolean(obj.sortable),
    filterable: asBoolean(obj.filterable),
    copy: asBoolean(obj.copy) ?? asBoolean(obj.clipboard),
    export: exportCaps || asBoolean(obj.exportable),
  };
}

function normalizeColumn(raw: GridArtifactColumn, index: number, defaultEditable: boolean): GridDisplayColumn {
  const field = asString(raw.field) || asString(raw.key) || asString(raw.id) || `column_${index + 1}`;
  const dataType = normalizeDataType(raw.data_type || raw.dataType || raw.type || raw.format);
  return {
    id: asString(raw.id) || asString(raw.key) || field,
    field,
    label: asString(raw.label) || asString(raw.header) || asString(raw.headerName) || asString(raw.key) || field,
    dataType,
    width: raw.width,
    align: normalizeAlign(raw.align, dataType),
    editable: raw.editable ?? defaultEditable,
  };
}

function inferRecordColumns(rows: Array<Record<string, unknown>>, defaultEditable: boolean): GridDisplayColumn[] {
  const first = rows[0] || {};
  return Object.keys(first)
    .filter((key) => key !== 'row_id' && key !== '__rowId' && key !== 'id')
    .map((key, index) =>
      normalizeColumn(
        {
          id: key,
          field: key,
          label: key.replace(/[_-]+/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase()),
          data_type: inferDataType(first[key]),
        },
        index,
        defaultEditable,
      ),
    );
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

function normalizeCellMetaValue(raw: Record<string, unknown>): GridArtifactCellMeta {
  return {
    display: asString(raw.display),
    formula: asString(raw.formula),
    format: asString(raw.format),
    style: asString(raw.style),
    data_type: asString(raw.data_type) as GridDataType | undefined,
    dataType: asString(raw.dataType) as GridDataType | undefined,
    align: asString(raw.align) as GridColumnAlign | undefined,
    editable: asBoolean(raw.editable),
  };
}

function sheetCellMeta(sheet: GridArtifactSheet, rowIndex: number, colIndex: number): GridArtifactCellMeta | undefined {
  const meta = sheet.cell_meta || {};
  return meta[`${rowIndex}:${colIndex}`] || meta[`${columnLetter(colIndex)}${rowIndex + 1}`];
}

function extractSheetCell(raw: unknown): { value: unknown; meta?: GridArtifactCellMeta } {
  const obj = asObject(raw);
  if (!obj) return { value: raw };
  const hasCellShape =
    'value' in obj ||
    'display' in obj ||
    'formula' in obj ||
    'data_type' in obj ||
    'dataType' in obj ||
    'format' in obj ||
    'style' in obj ||
    'align' in obj ||
    'editable' in obj;
  if (!hasCellShape) return { value: raw };
  return {
    value: obj.value,
    meta: normalizeCellMetaValue(obj),
  };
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

function sanitizeJsonLike(raw: string): string {
  return raw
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

    if (char === '{') depth += 1;
    if (char === '}') depth -= 1;

    if (depth === 0) {
      return raw.slice(start, index + 1);
    }
  }

  return null;
}

function extractJsonCandidate(raw: string): string | null {
  const withoutFences = raw.replace(/^```(?:json)?\s*/i, '').replace(/\s*```$/, '');
  const withoutArtifactTags = withoutFences.replace(/<\/?antArtifact\b[^>]*>/gi, '').trim();
  return extractBalancedJsonObject(withoutArtifactTags);
}

export function parseGridArtifactContent(content: string): GridArtifactEnvelope | null {
  const trimmed = String(content || '')
    .replace(/^\uFEFF/, '')
    .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F]/g, '')
    .trim();
  if (!trimmed) return null;

  const obj =
    parseJsonObject(trimmed) ||
    (() => {
      const candidate = extractJsonCandidate(trimmed);
      return candidate ? parseJsonObject(sanitizeJsonLike(candidate)) : null;
    })();
  if (!obj) return null;

  const model = asObject(obj.model);
  const kind = asString(model?.kind);
  if (!model || (kind !== 'record' && kind !== 'sheet')) return null;

  const envelope: GridArtifactEnvelope = {
    type: asString(obj.type) || GRID_ARTIFACT_MIME,
    schema_version: asString(obj.schema_version) || '1.0.0',
    grid_id: asString(obj.grid_id) || asString(obj.id) || 'grid-artifact',
    title: asString(obj.title) || asString(model.title) || asString(model.name),
    source: (() => {
      const source = asObject(obj.source);
      if (!source) return undefined;
      return {
        label: asString(source.label) || asString(source.provider),
        vendor_type: asString(source.vendor_type),
      };
    })(),
    capabilities: normalizeCapabilities(obj.capabilities),
    model: kind === 'record'
      ? {
          kind: 'record',
          columns: Array.isArray(model.columns) ? (model.columns as GridArtifactColumn[]) : undefined,
          rows: Array.isArray(model.rows)
            ? model.rows.map((row) => (asObject(row) ? row : {}))
            : [],
        }
      : {
          kind: 'sheet',
          title: asString(model.title) || asString(model.name),
          name: asString(model.name) || asString(model.title),
          columns: Array.isArray(model.columns) ? (model.columns as GridArtifactColumn[]) : undefined,
          values: Array.isArray(model.values) ? (model.values as unknown[][]) : undefined,
          rows: Array.isArray(model.rows) ? (model.rows as Array<{ id?: string; cells?: unknown[] } | Record<string, unknown>>) : undefined,
          cell_meta: asObject(model.cell_meta) as Record<string, GridArtifactCellMeta> | undefined,
          sheets: Array.isArray(model.sheets) ? (model.sheets as GridArtifactSheet[]) : undefined,
          tabs: Array.isArray(model.tabs) ? (model.tabs as GridArtifactSheet[]) : undefined,
          detail_sections: Array.isArray(model.detail_sections) ? (model.detail_sections as GridArtifactSheet[]) : undefined,
        },
  };

  return envelope;
}

function buildRecordDisplay(envelope: GridArtifactEnvelope): Pick<GridDisplayModel, 'columns' | 'rows'> {
  if (envelope.model.kind !== 'record') return { columns: [], rows: [] };
  const rows = Array.isArray(envelope.model.rows) ? envelope.model.rows : [];
  const columns =
    Array.isArray(envelope.model.columns) && envelope.model.columns.length > 0
      ? envelope.model.columns.map((column, index) => normalizeColumn(column, index, Boolean(envelope.capabilities.editable)))
      : inferRecordColumns(rows, Boolean(envelope.capabilities.editable));

  return {
    columns,
    rows: rows.map((row, rowIndex) => {
      const rowId =
        asString(row.row_id) ||
        asString(row.__rowId) ||
        asString(row.id) ||
        `${envelope.grid_id}:row:${rowIndex + 1}`;
      return {
        id: rowId,
        cells: columns.map((column, columnIndex) => {
          const value = row[column.field];
          return {
            key: `${rowId}:${column.id}:${columnIndex}`,
            rowId,
            columnId: column.id,
            value,
            dataType: column.dataType || inferDataType(value),
            align: column.align,
            editable: column.editable,
          };
        }),
      };
    }),
  };
}

function buildSheetDisplay(envelope: GridArtifactEnvelope): Pick<GridDisplayModel, 'columns' | 'rows' | 'activeSheetName'> {
  if (envelope.model.kind !== 'sheet') return { columns: [], rows: [] };
  const model = envelope.model;
  const fallbackSheet =
    Array.isArray(model.columns) || Array.isArray(model.rows) || Array.isArray(model.values)
      ? {
          id: asString(model.title) || asString(model.name) || 'sheet-1',
          name: asString(model.title) || asString(model.name) || 'Sheet 1',
          columns: model.columns,
          rows: model.rows,
          values: model.values,
          cell_meta: model.cell_meta,
        }
      : null;
  const explicitSheets =
    Array.isArray(model.sheets) && model.sheets.length > 0
      ? model.sheets
      : Array.isArray(model.tabs) && model.tabs.length > 0
      ? model.tabs
      : null;
  const detailSheets = Array.isArray(model.detail_sections) && model.detail_sections.length > 0 ? model.detail_sections : [];
  const availableSheets = explicitSheets || (fallbackSheet ? [fallbackSheet, ...detailSheets] : detailSheets);
  const sheet = availableSheets[0];
  if (!sheet) return { columns: [], rows: [] };

  const rawRows =
    Array.isArray(sheet.values)
      ? sheet.values
      : Array.isArray(sheet.rows)
      ? sheet.rows.map((row) => {
          const rowObject = asObject(row);
          if (Array.isArray((row as { cells?: unknown[] }).cells)) {
            return (row as { cells?: unknown[] }).cells || [];
          }
          const cellsObject = asObject(rowObject?.cells);
          if (cellsObject) return cellsObject;
          if (rowObject) return rowObject;
          return [];
        })
      : [];

  const columnCount = rawRows.reduce((max, row) => {
    if (Array.isArray(row)) return Math.max(max, row.length);
    if (asObject(row)) return Math.max(max, Object.keys(row).length);
    return max;
  }, 0);

  const baseColumns =
    Array.isArray(sheet.columns) && sheet.columns.length > 0
      ? sheet.columns
      : new Array(columnCount).fill(null).map((_, index) => ({
          id: columnLetter(index),
          field: columnLetter(index),
          label: columnLetter(index),
        }));
  const columns = baseColumns.map((column, index) => normalizeColumn(column, index, Boolean(envelope.capabilities.editable)));

  return {
    activeSheetName: asString(sheet.name) || asString(sheet.id),
    columns,
    rows: rawRows.map((row, rowIndex) => {
      const sourceRow = sheet.rows?.[rowIndex];
      const sourceRowObject = asObject(sourceRow);
      const rowId = asString(sourceRowObject?.id) || `${envelope.grid_id}:sheet-row:${rowIndex + 1}`;
      return {
        id: rowId,
        cells: columns.map((column, colIndex) => {
          const rowObject = asObject(row);
          const cellValue = Array.isArray(row)
            ? row[colIndex]
            : rowObject
            ? rowObject[column.field] ??
              rowObject[column.id] ??
              asObject(rowObject.cells)?.[column.field] ??
              asObject(rowObject.cells)?.[column.id]
            : undefined;
          const extracted = extractSheetCell(cellValue);
          const meta = sheetCellMeta(sheet, rowIndex, colIndex) || extracted.meta;
          const dataType =
            meta?.data_type ||
            meta?.dataType ||
            (meta?.format ? normalizeDataType(meta.format) : undefined) ||
            column.dataType ||
            inferDataType(extracted.value);
          return {
            key: `${rowId}:${column.id}:${colIndex}`,
            rowId,
            columnId: column.id,
            value: extracted.value,
            display: meta?.display,
            formula: meta?.formula,
            dataType,
            align: normalizeAlign(meta?.align || column.align, dataType),
            editable: meta?.editable ?? column.editable,
          };
        }),
      };
    }),
  };
}

export function buildGridDisplayModel(envelope: GridArtifactEnvelope): GridDisplayModel | null {
  const common = {
    title:
      envelope.title ||
      (envelope.model.kind === 'sheet' ? envelope.model.title || envelope.model.name : undefined) ||
      'Grid artifact',
    gridId: envelope.grid_id,
    capabilities: envelope.capabilities,
    source: envelope.source,
  };

  if (envelope.model.kind === 'record') {
    return {
      ...common,
      ...buildRecordDisplay(envelope),
    };
  }

  if (envelope.model.kind === 'sheet') {
    return {
      ...common,
      ...buildSheetDisplay(envelope),
    };
  }

  return null;
}

export function formatGridCellValue(value: unknown, dataType: GridDataType, display?: string): string {
  if (typeof display === 'string' && display.trim()) return display;
  if (value === null || value === undefined) return '';
  if (dataType === 'currency' && typeof value === 'number') {
    return new Intl.NumberFormat('en-GB', {
      style: 'currency',
      currency: 'GBP',
      maximumFractionDigits: 2,
    }).format(value);
  }
  if (dataType === 'percent' && typeof value === 'number') {
    return `${(value * 100).toFixed(1)}%`;
  }
  if (dataType === 'number' && typeof value === 'number') {
    return new Intl.NumberFormat('en-GB', { maximumFractionDigits: 2 }).format(value);
  }
  if (dataType === 'boolean') {
    return value ? 'TRUE' : 'FALSE';
  }
  if ((dataType === 'date' || dataType === 'datetime') && typeof value === 'string') {
    const parsed = new Date(value);
    if (!Number.isNaN(parsed.getTime())) {
      return dataType === 'date' ? parsed.toLocaleDateString('en-GB') : parsed.toLocaleString('en-GB');
    }
  }
  if (typeof value === 'object') {
    try {
      return JSON.stringify(value);
    } catch {
      return String(value);
    }
  }
  return String(value);
}
