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

export type GridColumnWidth = 'xs' | 'sm' | 'md' | 'lg' | 'xl' | number;
export type GridColumnAlign = 'left' | 'center' | 'right';

export interface GridArtifactColumn {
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
}

export interface GridArtifactView {
  frozen_rows?: number;
  frozen_columns?: number;
  density?: 'compact' | 'comfortable';
  default_column_width?: GridColumnWidth;
  initial_height?: 'sm' | 'md' | 'lg' | 'xl' | number;
}

export interface GridArtifactSort {
  column?: string;
  column_id?: string;
  direction?: 'asc' | 'desc';
}

export interface GridArtifactFilter {
  column?: string;
  op?: string;
  value?: unknown;
}

export interface GridArtifactSelection {
  row?: number;
  col?: number;
  row_end?: number;
  col_end?: number;
}

export interface GridArtifactState {
  sort?: GridArtifactSort[];
  filters?: GridArtifactFilter[];
  selection?: GridArtifactSelection | null;
  active_sheet?: string;
}

export interface GridArtifactExportCapabilities {
  csv?: boolean;
  xlsx?: boolean;
  json?: boolean;
}

export interface GridArtifactCapabilities {
  editable?: boolean;
  formulas?: boolean;
  sortable?: boolean;
  filterable?: boolean;
  export?: boolean | GridArtifactExportCapabilities;
  copy?: boolean;
}

export interface GridArtifactRecordModel {
  kind: 'record';
  columns?: GridArtifactColumn[];
  rows: Array<Record<string, unknown>>;
}

export interface GridArtifactCellMeta {
  display?: string;
  formula?: string;
  format?: string;
  style?: string;
  data_type?: GridDataType;
  dataType?: GridDataType;
  align?: GridColumnAlign;
  editable?: boolean;
}

export interface GridArtifactSheet {
  id?: string;
  name?: string;
  title?: string;
  columns?: GridArtifactColumn[];
  values?: unknown[][];
  rows?: Array<{ id?: string; cells?: unknown[] } | Record<string, unknown>>;
  cell_meta?: Record<string, GridArtifactCellMeta>;
}

export interface GridArtifactSheetModel {
  kind: 'sheet';
  sheets?: GridArtifactSheet[];
  tabs?: GridArtifactSheet[];
  title?: string;
  name?: string;
  subtitle?: string;
  columns?: GridArtifactColumn[];
  values?: unknown[][];
  rows?: Array<{ id?: string; cells?: unknown[] } | Record<string, unknown>>;
  cell_meta?: Record<string, GridArtifactCellMeta>;
  detail_sections?: GridArtifactSheet[];
}

export interface GridArtifactDelta {
  op: string;
  path?: string;
  row_id?: string;
  row_index?: number;
  column_id?: string;
  value?: unknown;
}

export interface GridArtifactSource {
  vendor_type?: string;
  label?: string;
  generated_at?: string;
}

export interface GridArtifactEnvelope {
  type?: string;
  schema_version?: string;
  grid_id?: string;
  title?: string;
  source?: GridArtifactSource;
  view?: GridArtifactView;
  state?: GridArtifactState;
  capabilities?: GridArtifactCapabilities;
  model?: GridArtifactRecordModel | GridArtifactSheetModel;
  delta?: GridArtifactDelta[];
}

export interface GridDisplayColumn {
  id: string;
  field: string;
  label: string;
  dataType: GridDataType;
  width?: GridColumnWidth;
  align: GridColumnAlign;
  editable: boolean;
  frozen: boolean;
}

export interface GridDisplayCell {
  key: string;
  rowId: string;
  columnId: string;
  value: unknown;
  display?: string;
  formula?: string;
  dataType: GridDataType;
  align: GridColumnAlign;
  editable: boolean;
}

export interface GridDisplayRow {
  id: string;
  cells: GridDisplayCell[];
}

export interface GridDisplaySheet {
  id: string;
  name: string;
}

export interface GridDisplayModel {
  title: string;
  gridId: string;
  source: GridArtifactSource | undefined;
  view: GridArtifactView;
  state: GridArtifactState;
  capabilities: GridArtifactCapabilities;
  columns: GridDisplayColumn[];
  rows: GridDisplayRow[];
  sheets?: GridDisplaySheet[];
  activeSheetId?: string;
  activeSheetName?: string;
  deltaCount: number;
}

interface NormalizedGridArtifactRecordModel {
  kind: 'record';
  columns: GridArtifactColumn[];
  rows: Array<Record<string, unknown>>;
}

interface NormalizedGridArtifactSheetRow {
  id?: string;
  cells: unknown[];
}

interface NormalizedGridArtifactSheet {
  id: string;
  name: string;
  columns: GridArtifactColumn[];
  rows: NormalizedGridArtifactSheetRow[];
  cell_meta: Record<string, GridArtifactCellMeta>;
}

interface NormalizedGridArtifactSheetModel {
  kind: 'sheet';
  title?: string;
  subtitle?: string;
  sheets: NormalizedGridArtifactSheet[];
}

export interface NormalizedGridArtifactEnvelope {
  type: string;
  schema_version: string;
  grid_id: string;
  title?: string;
  source?: GridArtifactSource;
  view: GridArtifactView;
  state: GridArtifactState;
  capabilities: GridArtifactCapabilities;
  model: NormalizedGridArtifactRecordModel | NormalizedGridArtifactSheetModel;
  delta: GridArtifactDelta[];
}

function asObject(value: unknown): Record<string, unknown> | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
  return value as Record<string, unknown>;
}

function asString(value: unknown): string | undefined {
  return typeof value === 'string' && value.trim() ? value.trim() : undefined;
}

function asNumber(value: unknown): number | undefined {
  if (typeof value === 'number' && Number.isFinite(value)) return value;
  if (typeof value === 'string' && value.trim()) {
    const parsed = Number(value);
    if (Number.isFinite(parsed)) return parsed;
  }
  return undefined;
}

function asBoolean(value: unknown): boolean | undefined {
  return typeof value === 'boolean' ? value : undefined;
}

function humanizeKey(key: string): string {
  return key
    .replace(/[_-]+/g, ' ')
    .replace(/\b\w/g, (char) => char.toUpperCase());
}

function inferDataType(value: unknown): GridDataType {
  if (typeof value === 'number') return 'number';
  if (typeof value === 'boolean') return 'boolean';
  if (value instanceof Date) return 'datetime';
  if (value && typeof value === 'object') return 'json';
  return 'string';
}

function normalizeDataType(value: unknown): GridDataType {
  const explicit = asString(value)?.toLowerCase();
  if (
    explicit === 'string' ||
    explicit === 'number' ||
    explicit === 'currency' ||
    explicit === 'percent' ||
    explicit === 'date' ||
    explicit === 'datetime' ||
    explicit === 'boolean' ||
    explicit === 'json'
  ) {
    return explicit;
  }

  if (explicit === 'text') return 'string';
  return 'string';
}

function normalizeAlign(value: unknown, dataType: GridDataType): GridColumnAlign {
  const explicit = asString(value);
  if (explicit === 'left' || explicit === 'center' || explicit === 'right') return explicit;
  return dataType === 'number' || dataType === 'currency' || dataType === 'percent' ? 'right' : 'left';
}

function normalizeExplicitAlign(value: unknown): GridColumnAlign | undefined {
  const explicit = asString(value);
  return explicit === 'left' || explicit === 'center' || explicit === 'right' ? explicit : undefined;
}

function normalizeColumnWidth(value: unknown): GridColumnWidth | undefined {
  if (typeof value === 'number' && Number.isFinite(value)) return value;
  if (value === 'xs' || value === 'sm' || value === 'md' || value === 'lg' || value === 'xl') return value;
  return undefined;
}

function normalizeExplicitDataType(value: unknown): GridDataType | undefined {
  const explicit = asString(value);
  if (!explicit) return undefined;
  return normalizeDataType(explicit);
}

function normalizeCellMetaValue(raw: unknown): GridArtifactCellMeta | undefined {
  const obj = asObject(raw);
  if (!obj) return undefined;
  const meta: GridArtifactCellMeta = {};
  const display = asString(obj.display);
  const formula = asString(obj.formula);
  const format = asString(obj.format);
  const style = asString(obj.style);
  const dataType = normalizeExplicitDataType(obj.data_type || obj.dataType || obj.type || obj.format);
  const align = normalizeExplicitAlign(obj.align);
  if (display) meta.display = display;
  if (formula) meta.formula = formula;
  if (format) meta.format = format;
  if (style) meta.style = style;
  if (dataType) meta.data_type = dataType;
  if (align) meta.align = align;
  if (typeof obj.editable === 'boolean') meta.editable = obj.editable;
  return Object.keys(meta).length > 0 ? meta : undefined;
}

function normalizeArtifactColumn(raw: unknown, index: number, fallbackKey?: string): GridArtifactColumn {
  const obj = asObject(raw) || {};
  const key = asString(obj.key) || asString(obj.id) || asString(obj.field) || fallbackKey || columnLetter(index);
  const label = asString(obj.label) || asString(obj.header) || asString(obj.headerName) || key;
  const type = normalizeExplicitDataType(obj.data_type || obj.dataType || obj.type || obj.format);
  const align = normalizeExplicitAlign(obj.align);

  return {
    id: asString(obj.id) || key,
    key,
    field: asString(obj.field) || key,
    header: asString(obj.header),
    label,
    headerName: asString(obj.headerName) || label,
    type,
    data_type: type,
    format: asString(obj.format),
    width: normalizeColumnWidth(obj.width),
    align,
    editable: typeof obj.editable === 'boolean' ? obj.editable : undefined,
    frozen: typeof obj.frozen === 'boolean' ? obj.frozen : undefined,
  };
}

function normalizeCellMetaMap(raw: unknown): Record<string, GridArtifactCellMeta> {
  const obj = asObject(raw);
  if (!obj) return {};

  const result: Record<string, GridArtifactCellMeta> = {};
  for (const [key, value] of Object.entries(obj)) {
    const meta = normalizeCellMetaValue(value);
    if (meta) result[key] = meta;
  }
  return result;
}

function normalizeSource(raw: unknown): GridArtifactSource | undefined {
  const obj = asObject(raw);
  if (!obj) return undefined;

  const source: GridArtifactSource = {};
  const vendorType =
    asString(obj.vendor_type) || asString(obj.type) || asString(obj.provider) || asString(obj.slot);
  const label =
    asString(obj.label) ||
    asString(obj.account_label) ||
    asString(obj.account) ||
    asString(obj.provider) ||
    asString(obj.source);
  const generatedAt = asString(obj.generated_at) || asString(obj.last_updated) || asString(obj.updated_at);

  if (vendorType) source.vendor_type = vendorType;
  if (label) source.label = label;
  if (generatedAt) source.generated_at = generatedAt;

  return Object.keys(source).length > 0 ? source : undefined;
}

function normalizeView(raw: unknown): GridArtifactView {
  const obj = asObject(raw);
  if (!obj) return {};

  const density = asString(obj.density);
  const view: GridArtifactView = {};
  const frozenRows = asNumber(obj.frozen_rows);
  const frozenColumns = asNumber(obj.frozen_columns);
  const defaultColumnWidth = normalizeColumnWidth(obj.default_column_width);
  const initialHeight = normalizeColumnWidth(obj.initial_height) || asNumber(obj.initial_height);

  if (frozenRows !== undefined) view.frozen_rows = frozenRows;
  if (frozenColumns !== undefined) view.frozen_columns = frozenColumns;
  if (density === 'compact' || density === 'comfortable') view.density = density;
  if (defaultColumnWidth !== undefined) view.default_column_width = defaultColumnWidth;
  if (
    initialHeight === 'sm' ||
    initialHeight === 'md' ||
    initialHeight === 'lg' ||
    initialHeight === 'xl' ||
    typeof initialHeight === 'number'
  ) {
    view.initial_height = initialHeight;
  }

  return view;
}

function normalizeSort(raw: unknown): GridArtifactSort | undefined {
  const obj = asObject(raw);
  if (!obj) return undefined;

  const column = asString(obj.column) || asString(obj.column_id) || asString(obj.field);
  if (!column) return undefined;

  return {
    column,
    column_id: asString(obj.column_id) || column,
    direction: asString(obj.direction) === 'desc' ? 'desc' : 'asc',
  };
}

function normalizeFilter(raw: unknown): GridArtifactFilter | undefined {
  const obj = asObject(raw);
  if (!obj) return undefined;

  const column = asString(obj.column) || asString(obj.column_id) || asString(obj.field);
  if (!column) return undefined;

  return {
    column,
    op: asString(obj.op) || asString(obj.operator),
    value: obj.value,
  };
}

function normalizeSelection(raw: unknown): GridArtifactSelection | null | undefined {
  if (raw === null) return null;
  const obj = asObject(raw);
  if (!obj) return undefined;

  const selection: GridArtifactSelection = {};
  const row = asNumber(obj.row);
  const col = asNumber(obj.col);
  const rowEnd = asNumber(obj.row_end);
  const colEnd = asNumber(obj.col_end);

  if (row !== undefined) selection.row = row;
  if (col !== undefined) selection.col = col;
  if (rowEnd !== undefined) selection.row_end = rowEnd;
  if (colEnd !== undefined) selection.col_end = colEnd;

  return Object.keys(selection).length > 0 ? selection : undefined;
}

function normalizeState(raw: unknown): GridArtifactState {
  const obj = asObject(raw);
  if (!obj) return {};

  const sortList = Array.isArray(obj.sort)
    ? obj.sort.map(normalizeSort).filter((item): item is GridArtifactSort => Boolean(item))
    : [];
  const aliasSortColumn = asString(obj.sort_column) || asString(obj.sortColumn);
  if (!sortList.length && aliasSortColumn) {
    sortList.push({
      column: aliasSortColumn,
      column_id: aliasSortColumn,
      direction: asString(obj.sort_direction) === 'desc' ? 'desc' : 'asc',
    });
  }

  const filters = Array.isArray(obj.filters)
    ? obj.filters.map(normalizeFilter).filter((item): item is GridArtifactFilter => Boolean(item))
    : [];
  const selection =
    normalizeSelection(obj.selection) ??
    normalizeSelection(obj.selected_cell) ??
    (obj.selected_cell === null ? null : undefined);

  const activeSheet =
    asString(obj.active_sheet) || asString(obj.activeSheet) || asString(obj.sheet) || asString(obj.sheet_name);

  const state: GridArtifactState = {};
  if (sortList.length) state.sort = sortList;
  if (filters.length) state.filters = filters;
  if (selection !== undefined) state.selection = selection;
  if (activeSheet) state.active_sheet = activeSheet;
  return state;
}

function normalizeExportCapabilities(raw: unknown): boolean | GridArtifactExportCapabilities | undefined {
  if (typeof raw === 'boolean') return raw;
  const obj = asObject(raw);
  if (!obj) return undefined;

  const exportCaps: GridArtifactExportCapabilities = {};
  const csv = asBoolean(obj.csv);
  const xlsx = asBoolean(obj.xlsx);
  const json = asBoolean(obj.json);

  if (csv !== undefined) exportCaps.csv = csv;
  if (xlsx !== undefined) exportCaps.xlsx = xlsx;
  if (json !== undefined) exportCaps.json = json;

  return Object.keys(exportCaps).length > 0 ? exportCaps : undefined;
}

function normalizeCapabilities(raw: unknown): GridArtifactCapabilities {
  const obj = asObject(raw);
  if (!obj) return { editable: true };

  const capabilities: GridArtifactCapabilities = {};
  const editable = asBoolean(obj.editable);
  const formulas = asBoolean(obj.formulas);
  const sortable = asBoolean(obj.sortable);
  const filterable = asBoolean(obj.filterable);
  const copy = asBoolean(obj.copy) ?? asBoolean(obj.clipboard);
  const exportCaps = normalizeExportCapabilities(obj.export);
  const exportable = asBoolean(obj.exportable);

  capabilities.editable = editable ?? true;
  if (formulas !== undefined) capabilities.formulas = formulas;
  if (sortable !== undefined) capabilities.sortable = sortable;
  if (filterable !== undefined) capabilities.filterable = filterable;
  if (copy !== undefined) capabilities.copy = copy;
  if (exportCaps !== undefined) capabilities.export = exportCaps;
  else if (exportable !== undefined) capabilities.export = exportable;

  return capabilities;
}

function normalizeDelta(raw: unknown): GridArtifactDelta[] {
  if (!Array.isArray(raw)) return [];

  return raw
    .map((item) => {
      const obj = asObject(item);
      if (!obj) return null;
      const op = asString(obj.op);
      if (!op) return null;

      const delta: GridArtifactDelta = { op };
      const path = asString(obj.path);
      const rowId = asString(obj.row_id);
      const rowIndex = asNumber(obj.row_index);
      const columnId = asString(obj.column_id);

      if (path) delta.path = path;
      if (rowId) delta.row_id = rowId;
      if (rowIndex !== undefined) delta.row_index = rowIndex;
      if (columnId) delta.column_id = columnId;
      if ('value' in obj) delta.value = obj.value;
      return delta;
    })
    .filter((item): item is GridArtifactDelta => Boolean(item));
}

function inferSheetObjectKeys(rawRows: unknown[]): string[] {
  for (const rawRow of rawRows) {
    const rowObject = asObject(rawRow);
    const cellsObject = asObject(rowObject?.cells);
    if (cellsObject) return Object.keys(cellsObject);

    if (rowObject) {
      const keys = Object.keys(rowObject).filter((key) => !['id', 'row_id', '__rowId', 'cells'].includes(key));
      if (keys.length) return keys;
    }
  }

  return [];
}

function inferSheetColumnCount(rawRows: unknown[]): number {
  return rawRows.reduce<number>((max, rawRow) => {
    if (Array.isArray(rawRow)) return Math.max(max, rawRow.length);

    const rowObject = asObject(rawRow);
    if (!rowObject) return max;

    const cellArray = Array.isArray(rowObject.cells) ? rowObject.cells : null;
    if (cellArray) return Math.max(max, cellArray.length);

    const cellsObject = asObject(rowObject.cells);
    if (cellsObject) return Math.max(max, Object.keys(cellsObject).length);

    const valueKeys = Object.keys(rowObject).filter((key) => !['id', 'row_id', '__rowId', 'cells'].includes(key));
    return Math.max(max, valueKeys.length);
  }, 0);
}

function inferSheetColumns(rawRows: unknown[]): GridArtifactColumn[] {
  const objectKeys = inferSheetObjectKeys(rawRows);
  if (objectKeys.length > 0) {
    return objectKeys.map((key, index) =>
      normalizeArtifactColumn(
        {
          id: key,
          key,
          field: key,
          label: humanizeKey(key),
        },
        index,
        key
      )
    );
  }

  const count = inferSheetColumnCount(rawRows);
  return Array.from({ length: count }, (_, index) => normalizeArtifactColumn({}, index, columnLetter(index)));
}

function normalizeSheetRow(rawRow: unknown, columns: GridArtifactColumn[]): NormalizedGridArtifactSheetRow {
  const rowObject = asObject(rawRow);
  const rowId = asString(rowObject?.id) || asString(rowObject?.row_id) || asString(rowObject?.__rowId);
  const cellArray = Array.isArray(rawRow)
    ? rawRow
    : Array.isArray(rowObject?.cells)
    ? (rowObject?.cells as unknown[])
    : null;
  const cellsObject = asObject(rowObject?.cells);

  let cells: unknown[] = [];

  if (cellArray) {
    cells = cellArray;
  } else if (cellsObject) {
    cells = columns.map((column, index) => {
      const keyCandidates = [column.field, column.id, column.key, columnLetter(index)].filter(
        (value): value is string => Boolean(value)
      );
      return keyCandidates.map((key) => cellsObject[key]).find((value) => value !== undefined);
    });
  } else if (rowObject) {
    cells = columns.map((column, index) => {
      const keyCandidates = [column.field, column.id, column.key, columnLetter(index)].filter(
        (value): value is string => Boolean(value)
      );
      return keyCandidates.map((key) => rowObject[key]).find((value) => value !== undefined);
    });
  }

  return { id: rowId, cells };
}

function normalizeSheet(raw: unknown, index: number, fallbackName?: string): NormalizedGridArtifactSheet | null {
  const obj = asObject(raw);
  if (!obj) return null;

  const rawRows = Array.isArray(obj.rows) ? obj.rows : Array.isArray(obj.values) ? obj.values : [];
  if (!Array.isArray(obj.columns) || obj.columns.length === 0) return null;
  const columns = obj.columns.map((column, columnIndex) => normalizeArtifactColumn(column, columnIndex));
  if (!columns.length && !rawRows.length) return null;

  const name = asString(obj.name) || asString(obj.title) || fallbackName || `Sheet ${index + 1}`;
  const id = asString(obj.id) || name;

  return {
    id,
    name,
    columns,
    rows: rawRows.map((row) => normalizeSheetRow(row, columns)),
    cell_meta: normalizeCellMetaMap(obj.cell_meta),
  };
}

function normalizeRecordRows(raw: unknown): Array<Record<string, unknown>> {
  if (!Array.isArray(raw)) return [];
  return raw.map((item) => asObject(item)).filter((item): item is Record<string, unknown> => Boolean(item));
}

function normalizeRecordArtifactModel(raw: Record<string, unknown>): NormalizedGridArtifactRecordModel | null {
  const rows = normalizeRecordRows(raw.rows);
  if (!Array.isArray(raw.rows)) return null;

  const columns = Array.isArray(raw.columns)
    ? raw.columns.map((column, index) => normalizeArtifactColumn(column, index))
    : [];

  return {
    kind: 'record',
    columns,
    rows,
  };
}

function normalizeSheetModelCanonical(raw: Record<string, unknown>): NormalizedGridArtifactSheetModel | null {
  const title = asString(raw.title) || asString(raw.name);
  const subtitle = asString(raw.subtitle);

  const sheets: NormalizedGridArtifactSheet[] = [];
  const pushSheets = (collection: unknown, prefix: string) => {
    if (!Array.isArray(collection)) return;
    collection.forEach((sheet, index) => {
      const normalized = normalizeSheet(sheet, sheets.length, `${prefix} ${index + 1}`);
      if (normalized) sheets.push(normalized);
    });
  };

  pushSheets(raw.sheets, 'Sheet');
  pushSheets(raw.tabs, 'Tab');

  if (!sheets.length && (Array.isArray(raw.columns) || Array.isArray(raw.rows) || Array.isArray(raw.values))) {
    const normalized = normalizeSheet(raw, 0, title || 'Sheet 1');
    if (normalized) sheets.push(normalized);
  }

  pushSheets(raw.detail_sections, 'Detail');

  if (!sheets.length) return null;

  return {
    kind: 'sheet',
    title,
    subtitle,
    sheets,
  };
}

export function normalizeGridArtifactEnvelope(raw: Record<string, unknown>): NormalizedGridArtifactEnvelope | null {
  const model = asObject(raw.model);
  if (!model) return null;

  const kind = asString(model.kind);
  if (kind !== 'record' && kind !== 'sheet') return null;

  const normalizedModel =
    kind === 'record' ? normalizeRecordArtifactModel(model) : normalizeSheetModelCanonical(model);
  if (!normalizedModel) return null;
  const normalizedTitle = normalizedModel.kind === 'sheet' ? normalizedModel.title : undefined;

  const normalized: NormalizedGridArtifactEnvelope = {
    type: asString(raw.type) || GRID_ARTIFACT_MIME,
    schema_version: asString(raw.schema_version) || '1.0.0',
    grid_id: asString(raw.grid_id) || asString(raw.id) || 'grid-artifact',
    title: asString(raw.title) || normalizedTitle,
    source: normalizeSource(raw.source),
    view: normalizeView(raw.view),
    state: normalizeState(raw.state),
    capabilities: normalizeCapabilities(raw.capabilities),
    model: normalizedModel,
    delta: normalizeDelta(raw.delta),
  };

  return normalized;
}

function normalizedGridLooksLikeFinancialModel(envelope: NormalizedGridArtifactEnvelope): boolean {
  const model = envelope.model;
  const modelText =
    model.kind === 'sheet'
      ? [
          model.title,
          model.subtitle,
          ...model.sheets.map((sheet) => sheet.name),
        ]
      : [];
  const signature = [
    envelope.title,
    envelope.grid_id,
    ...modelText,
  ]
    .filter(Boolean)
    .join(' ')
    .toLowerCase();

  return /\b(financial\s+model|three[-\s]?statement|pro\s*forma|scenario\s+model|forecast\s+model|projection\s+model)\b/.test(
    signature
  );
}

function sheetHasCrossSheetFormula(sheet: NormalizedGridArtifactSheet): boolean {
  const metaHasFormula = Object.values(sheet.cell_meta).some(
    (meta) => typeof meta.formula === 'string' && meta.formula.includes('!')
  );
  if (metaHasFormula) return true;

  return sheet.rows.some((row) =>
    row.cells.some((cell) => {
      const obj = asObject(cell);
      return typeof obj?.formula === 'string' && obj.formula.includes('!');
    })
  );
}

export function getGridArtifactWorkbookIssue(envelope: NormalizedGridArtifactEnvelope | null): string | null {
  if (!envelope || !normalizedGridLooksLikeFinancialModel(envelope)) return null;
  if (envelope.model.kind !== 'sheet') {
    return 'Financial models need workbook sheets, not a flat grid.';
  }
  if (envelope.model.sheets.length < 2) {
    return 'Financial models need multiple workbook sheets.';
  }
  if (!envelope.model.sheets.some(sheetHasCrossSheetFormula)) {
    return 'Financial models need cross-sheet formulas.';
  }
  return null;
}

function normalizeColumn(
  raw: GridArtifactColumn,
  index: number,
  defaults: { width?: GridColumnWidth; frozenColumns: number; editable: boolean }
): GridDisplayColumn {
  const field = asString(raw.field) || asString(raw.key) || asString(raw.id) || `column_${index + 1}`;
  const dataType = normalizeDataType(raw.data_type || raw.dataType || raw.type || raw.format);
  return {
    id: asString(raw.id) || asString(raw.key) || field,
    field,
    label: asString(raw.label) || asString(raw.header) || asString(raw.headerName) || asString(raw.key) || field,
    dataType,
    width: raw.width ?? defaults.width,
    align: normalizeAlign(raw.align, dataType),
    editable: raw.editable ?? defaults.editable,
    frozen: Boolean(raw.frozen) || index < defaults.frozenColumns,
  };
}

function inferRecordColumns(
  rows: Array<Record<string, unknown>>,
  defaults: { width?: GridColumnWidth; frozenColumns: number; editable: boolean }
): GridDisplayColumn[] {
  const first = rows[0] || {};
  return Object.keys(first)
    .filter((key) => key !== 'row_id' && key !== '__rowId')
    .map((key, index) =>
      normalizeColumn(
        {
          id: key,
          field: key,
          label: key
            .replace(/[_-]+/g, ' ')
            .replace(/\b\w/g, (char) => char.toUpperCase()),
          data_type: inferDataType(first[key]),
        },
        index,
        defaults
      )
    );
}

function normalizeRecordModel(
  model: GridArtifactRecordModel,
  envelope: GridArtifactEnvelope
): Pick<GridDisplayModel, 'columns' | 'rows'> {
  const rows = Array.isArray(model.rows) ? model.rows : [];
  const defaults = {
    width: envelope.view?.default_column_width,
    frozenColumns: Math.max(0, Number(envelope.view?.frozen_columns || 0)),
    editable: envelope.capabilities?.editable !== undefined ? Boolean(envelope.capabilities.editable) : true,
  };
  const columns =
    Array.isArray(model.columns) && model.columns.length > 0
      ? model.columns.map((column, index) => normalizeColumn(column, index, defaults))
      : inferRecordColumns(rows, defaults);

  return {
    columns,
    rows: rows.map((row, rowIndex) => {
      const rowId =
        asString(row.row_id) ||
        asString(row.__rowId) ||
        asString(row.id) ||
        `${envelope.grid_id || 'grid'}:row:${rowIndex + 1}`;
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
            align: column.align || normalizeAlign(undefined, inferDataType(value)),
            editable: column.editable,
          };
        }),
      };
    }),
  };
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

function sheetCellMeta(
  sheet: GridArtifactSheet,
  rowIndex: number,
  colIndex: number
): GridArtifactCellMeta | undefined {
  const meta = sheet.cell_meta || {};
  const direct = meta[`${rowIndex}:${colIndex}`];
  if (direct) return direct;
  return meta[`${columnLetter(colIndex)}${rowIndex + 1}`];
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

function normalizedSheetCellMeta(
  sheet: NormalizedGridArtifactSheet,
  rowIndex: number,
  colIndex: number
): GridArtifactCellMeta | undefined {
  return sheet.cell_meta[`${rowIndex}:${colIndex}`] || sheet.cell_meta[`${columnLetter(colIndex)}${rowIndex + 1}`];
}

function normalizeSheetModel(
  model: GridArtifactSheetModel,
  envelope: GridArtifactEnvelope
): Pick<GridDisplayModel, 'columns' | 'rows' | 'sheets' | 'activeSheetId' | 'activeSheetName'> {
  const activeSheetId = asString(envelope.state?.active_sheet);
  const fallbackSheet =
    Array.isArray(model.columns) || Array.isArray(model.rows) || Array.isArray(model.values)
      ? {
          id: asString(model.title) || asString(model.name) || 'sheet-1',
          name: asString(model.title) || asString(model.name) || 'Sheet 1',
          title: asString(model.title),
          columns: model.columns,
          rows: model.rows as GridArtifactSheet['rows'],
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
  const sheetItems = availableSheets
    .map((candidate, index) => {
      const name = asString(candidate.name) || asString(candidate.title) || asString(candidate.id) || `Sheet ${index + 1}`;
      return {
        id: asString(candidate.id) || name,
        name,
      };
    })
    .filter((sheetItem) => sheetItem.id && sheetItem.name);
  const sheet = activeSheetId
    ? availableSheets.find((candidate) => asString(candidate.id) === activeSheetId || asString(candidate.name) === activeSheetId) ||
      availableSheets[0]
    : availableSheets[0];
  if (!sheet) {
    return { columns: [], rows: [], sheets: sheetItems };
  }
  const sheetName = asString(sheet.name) || asString(sheet.title) || asString(sheet.id);
  const sheetId = asString(sheet.id) || sheetName;

  const defaults = {
    width: envelope.view?.default_column_width,
    frozenColumns: Math.max(0, Number(envelope.view?.frozen_columns || 0)),
    editable: envelope.capabilities?.editable !== undefined ? Boolean(envelope.capabilities.editable) : true,
  };

  const rawRows =
    Array.isArray(sheet.values)
      ? sheet.values
      : Array.isArray(sheet.rows)
      ? sheet.rows.map((row) => {
          if (Array.isArray((row as { cells?: unknown[] }).cells)) {
            return (row as { cells?: unknown[] }).cells || [];
          }
          const rowObject = asObject(row);
          const cellsObject = asObject(rowObject?.cells);
          if (cellsObject) {
            return cellsObject;
          }
          if (asObject(row)) {
            return row;
          }
          return [];
        })
      : [];
  if (!Array.isArray(sheet.columns) || sheet.columns.length === 0) {
    return { activeSheetId: sheetId, activeSheetName: sheetName, sheets: sheetItems, columns: [], rows: [] };
  }
  const columns = sheet.columns.map((column, index) => normalizeColumn(column, index, defaults));

  return {
    activeSheetId: sheetId,
    activeSheetName: sheetName,
    sheets: sheetItems,
    columns,
    rows: rawRows.map((row, rowIndex) => {
      const sourceRow = sheet.rows?.[rowIndex];
      const sourceRowObject = asObject(sourceRow);
      const rowId =
        asString(sourceRowObject?.id) || `${envelope.grid_id || 'grid'}:sheet-row:${rowIndex + 1}`;
      return {
        id: rowId,
        cells: columns.map((column, colIndex) => {
          const rowObject = asObject(row);
          const cellValue = Array.isArray(row)
            ? row[colIndex]
            : rowObject
            ? rowObject[column.field] ?? rowObject[column.id] ?? asObject(rowObject.cells)?.[column.field] ?? asObject(rowObject.cells)?.[column.id]
            : undefined;
          const extracted = extractSheetCell(cellValue);
          const meta = sheetCellMeta(sheet, rowIndex, colIndex) || extracted.meta;
          const metaFormatDataType = meta?.format ? normalizeDataType(meta.format) : undefined;
          const dataType =
            meta?.data_type ||
            meta?.dataType ||
            metaFormatDataType ||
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

export function parseGridArtifactContent(content: string): NormalizedGridArtifactEnvelope | null {
  if (!String(content || '').trim()) return null;

  const parseJsonObject = (raw: string): Record<string, unknown> | null => {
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
  };

  const sanitizeJsonLike = (raw: string): string =>
    raw
      .replace(/[\u200B-\u200D\u2060\uFEFF]/g, '')
      .replace(/[\u201C\u201D]/g, '"')
      .replace(/[\u2018\u2019]/g, "'")
      .replace(/,\s*([}\]])/g, '$1');

  const extractBalancedJsonObject = (raw: string): string | null => {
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
  };

  const extractBalancedValueForKey = (raw: string, key: string): string | null => {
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
  };

  const extractStringValue = (raw: string, key: string): string | undefined => {
    const pattern = new RegExp(`"${key}"\\s*:\\s*"((?:\\\\.|[^"\\\\])*)"`, 'i');
    const match = pattern.exec(raw);
    if (!match) return undefined;
    try {
      return JSON.parse(`"${match[1]}"`);
    } catch {
      return match[1];
    }
  };

  const parseJsonArray = (raw: string | null): unknown[] | null => {
    if (!raw) return null;
    try {
      const parsed = JSON.parse(sanitizeJsonLike(raw));
      return Array.isArray(parsed) ? parsed : null;
    } catch {
      return null;
    }
  };

  const parseLooseGridEnvelope = (raw: string): Record<string, unknown> | null => {
    const normalized = sanitizeJsonLike(raw);
    if (!/"type"\s*:\s*"application\/vnd\.stimulir\.grid\+json"/i.test(normalized)) {
      return null;
    }

    const modelRaw = extractBalancedValueForKey(normalized, 'model');
    const modelSource = modelRaw || normalized;
    const kind = extractStringValue(modelSource, 'kind');
    if (kind !== 'record' && kind !== 'sheet') return null;

    const model: Record<string, unknown> = { kind };
    const title = extractStringValue(modelSource, 'title');
    const name = extractStringValue(modelSource, 'name');
    if (title) model.title = title;
    if (name) model.name = name;

    if (kind === 'record') {
      const columns = parseJsonArray(extractBalancedValueForKey(modelSource, 'columns'));
      const rows = parseJsonArray(extractBalancedValueForKey(modelSource, 'rows'));
      if (!rows) return null;
      if (columns) model.columns = columns;
      model.rows = rows;
    } else {
      const sheets = parseJsonArray(extractBalancedValueForKey(modelSource, 'sheets'));
      const tabs = parseJsonArray(extractBalancedValueForKey(modelSource, 'tabs'));
      const detailSections = parseJsonArray(extractBalancedValueForKey(modelSource, 'detail_sections'));
      const columns = parseJsonArray(extractBalancedValueForKey(modelSource, 'columns'));
      const rows = parseJsonArray(extractBalancedValueForKey(modelSource, 'rows'));
      const values = parseJsonArray(extractBalancedValueForKey(modelSource, 'values'));
      if (!sheets && !tabs && !detailSections && !rows && !values) return null;
      if (sheets) model.sheets = sheets;
      if (tabs) model.tabs = tabs;
      if (detailSections) model.detail_sections = detailSections;
      if (columns) model.columns = columns;
      if (rows) model.rows = rows;
      if (values) model.values = values;
    }

    // Extract capabilities if present; default editable to true
    let capabilities: Record<string, unknown> | undefined;
    const capabilitiesRaw = extractBalancedValueForKey(normalized, 'capabilities');
    if (capabilitiesRaw) {
      try {
        capabilities = JSON.parse(sanitizeJsonLike(capabilitiesRaw));
      } catch {
        // ignore parse failure
      }
    }

    return {
      type: GRID_ARTIFACT_MIME,
      schema_version: extractStringValue(normalized, 'schema_version') || '1.0.0',
      grid_id: extractStringValue(normalized, 'grid_id') || extractStringValue(normalized, 'id') || 'grid-artifact',
      title: extractStringValue(normalized, 'title') || extractStringValue(normalized, 'name'),
      capabilities: capabilities || { editable: true },
      model,
    };
  };

  const extractJsonCandidate = (raw: string): string | null => {
    const withoutFences = raw.replace(/^```(?:json)?\s*/i, '').replace(/\s*```$/, '');
    const withoutArtifactTags = withoutFences.replace(/<\/?antArtifact\b[^>]*>/gi, '').trim();
    return extractBalancedJsonObject(withoutArtifactTags);
  };

  try {
    const trimmed = String(content || '')
      .replace(/^\uFEFF/, '')
      .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F]/g, '')
      .trim();
    const obj =
      parseJsonObject(trimmed) ||
      (() => {
        const candidate = extractJsonCandidate(trimmed);
        return candidate ? parseJsonObject(sanitizeJsonLike(candidate)) : null;
      })() ||
      parseLooseGridEnvelope(trimmed);
    if (!obj) return null;

    return normalizeGridArtifactEnvelope(obj);
  } catch {
    return null;
  }
}

function buildNormalizedSheetDisplayModel(
  model: NormalizedGridArtifactSheetModel,
  envelope: NormalizedGridArtifactEnvelope
): Pick<GridDisplayModel, 'columns' | 'rows' | 'sheets' | 'activeSheetId' | 'activeSheetName'> {
  const activeSheetId = asString(envelope.state.active_sheet);
  const sheetItems = model.sheets.map((sheet) => ({
    id: sheet.id,
    name: sheet.name,
  }));
  const sheet = activeSheetId
    ? model.sheets.find((candidate) => candidate.id === activeSheetId || candidate.name === activeSheetId) ||
      model.sheets[0]
    : model.sheets[0];
  if (!sheet) return { columns: [], rows: [], sheets: sheetItems };

  const defaults = {
    width: envelope.view.default_column_width,
    frozenColumns: Math.max(0, Number(envelope.view.frozen_columns || 0)),
    editable: envelope.capabilities.editable !== undefined ? Boolean(envelope.capabilities.editable) : true,
  };
  const columns = sheet.columns.map((column, index) => normalizeColumn(column, index, defaults));

  return {
    activeSheetId: sheet.id,
    activeSheetName: sheet.name,
    sheets: sheetItems,
    columns,
    rows: sheet.rows.map((row, rowIndex) => {
      const rowId = row.id || `${envelope.grid_id || 'grid'}:sheet-row:${rowIndex + 1}`;
      return {
        id: rowId,
        cells: columns.map((column, colIndex) => {
          const extracted = extractSheetCell(row.cells[colIndex]);
          const meta = normalizedSheetCellMeta(sheet, rowIndex, colIndex) || extracted.meta;
          const metaFormatDataType = meta?.format ? normalizeDataType(meta.format) : undefined;
          const dataType = meta?.data_type || meta?.dataType || metaFormatDataType || column.dataType || inferDataType(extracted.value);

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

export function buildGridDisplayModel(envelope: NormalizedGridArtifactEnvelope): GridDisplayModel | null {
  if (!envelope.model) return null;
  const modelTitle =
    envelope.model.kind === 'sheet'
      ? envelope.model.title
      : undefined;
  const common = {
    title: envelope.title || modelTitle || 'Grid artifact',
    gridId: envelope.grid_id || 'grid-artifact',
    source: envelope.source,
    view: envelope.view || {},
    state: envelope.state || {},
    capabilities: envelope.capabilities?.editable !== undefined
      ? envelope.capabilities
      : { ...envelope.capabilities, editable: true },
    deltaCount: Array.isArray(envelope.delta) ? envelope.delta.length : 0,
  };

  if (envelope.model.kind === 'record') {
    const normalized = normalizeRecordModel(envelope.model, envelope);
    return {
      ...common,
      ...normalized,
    };
  }

  if (envelope.model.kind === 'sheet') {
    const normalized = buildNormalizedSheetDisplayModel(envelope.model, envelope);
    return {
      ...common,
      ...normalized,
    };
  }

  return null;
}

function isCellObjectShape(value: unknown): value is Record<string, unknown> {
  const obj = asObject(value);
  if (!obj) return false;
  return (
    'value' in obj ||
    'display' in obj ||
    'formula' in obj ||
    'data_type' in obj ||
    'dataType' in obj ||
    'format' in obj ||
    'style' in obj ||
    'align' in obj ||
    'editable' in obj
  );
}

function columnIdentity(column: GridArtifactColumn, index: number): string {
  return asString(column.id) || asString(column.key) || asString(column.field) || `column_${index + 1}`;
}

function stripEditedCellMeta(meta: GridArtifactCellMeta | undefined): GridArtifactCellMeta | undefined {
  if (!meta) return undefined;
  const nextMeta = { ...meta };
  delete nextMeta.display;
  delete nextMeta.formula;
  return Object.keys(nextMeta).length > 0 ? nextMeta : undefined;
}

function coerceEditedGridValue(value: unknown, dataType: GridDataType): unknown {
  if (value === null || value === undefined) return null;
  if (typeof value !== 'string') return value;

  const trimmed = value.trim();
  if (!trimmed) return null;

  if (dataType === 'currency' || dataType === 'number') {
    const normalized = trimmed.replace(/[^0-9.-]/g, '');
    const parsed = Number(normalized);
    return Number.isFinite(parsed) ? parsed : trimmed;
  }

  if (dataType === 'percent') {
    const normalized = trimmed.replace(/[^0-9.-]/g, '');
    const parsed = Number(normalized);
    if (!Number.isFinite(parsed)) return trimmed;
    return trimmed.includes('%') || parsed > 1 ? parsed / 100 : parsed;
  }

  if (dataType === 'boolean') {
    const lowered = trimmed.toLowerCase();
    if (['true', 'yes', '1'].includes(lowered)) return true;
    if (['false', 'no', '0'].includes(lowered)) return false;
    return trimmed;
  }

  return trimmed;
}

export function buildEditedGridArtifactContent(
  envelope: NormalizedGridArtifactEnvelope,
  display: GridDisplayModel,
  edits: Record<string, unknown>
): string {
  if (!Object.keys(edits).length) {
    return JSON.stringify(envelope, null, 2);
  }

  if (envelope.model.kind === 'record') {
    const columns =
      envelope.model.columns.length > 0
        ? envelope.model.columns
        : display.columns.map((column) => ({
            id: column.id,
            field: column.field,
            label: column.label,
            data_type: column.dataType,
            width: column.width,
            align: column.align,
            editable: column.editable,
            frozen: column.frozen,
          }));

    const nextEnvelope: NormalizedGridArtifactEnvelope = {
      ...envelope,
      model: {
        ...envelope.model,
        columns,
        rows: envelope.model.rows.map((row, rowIndex) => {
          const nextRow = { ...row };
          const displayRow = display.rows[rowIndex];
          if (!displayRow) return nextRow;

          display.columns.forEach((column, columnIndex) => {
            const cell = displayRow.cells[columnIndex];
            if (!cell || !(cell.key in edits)) return;
            nextRow[column.field] = coerceEditedGridValue(edits[cell.key], column.dataType);
          });

          return nextRow;
        }),
      },
    };

    return JSON.stringify(nextEnvelope, null, 2);
  }

  const activeSheetName = display.activeSheetName || envelope.state.active_sheet || envelope.model.sheets[0]?.name;
  const nextSheets = envelope.model.sheets.map((sheet) => {
    if (sheet.name !== activeSheetName && sheet.id !== activeSheetName) return sheet;

    let nextCellMeta = sheet.cell_meta;
    let cellMetaChanged = false;

    const updateCellMetaEntry = (key: string) => {
      if (!(key in sheet.cell_meta)) return;
      if (!cellMetaChanged) {
        nextCellMeta = { ...sheet.cell_meta };
        cellMetaChanged = true;
      }
      const sanitized = stripEditedCellMeta(sheet.cell_meta[key]);
      if (sanitized) {
        nextCellMeta[key] = sanitized;
      } else {
        delete nextCellMeta[key];
      }
    };

    const nextRows = sheet.rows.map((row, rowIndex) => {
      const rowId = row.id || `${envelope.grid_id || 'grid'}:sheet-row:${rowIndex + 1}`;
      const nextCells = [...row.cells];

      sheet.columns.forEach((column, columnIndex) => {
        const cellKey = `${rowId}:${columnIdentity(column, columnIndex)}:${columnIndex}`;
        if (!(cellKey in edits)) return;

        const rawCell = nextCells[columnIndex];
        const extracted = extractSheetCell(rawCell);
        const meta = normalizedSheetCellMeta(sheet, rowIndex, columnIndex) || extracted.meta;
        const inferredType =
          meta?.data_type ||
          meta?.dataType ||
          (meta?.format ? normalizeDataType(meta.format) : undefined) ||
          normalizeDataType(column.data_type || column.dataType || column.type || column.format) ||
          inferDataType(extracted.value);
        const nextValue = coerceEditedGridValue(edits[cellKey], inferredType);

        if (isCellObjectShape(rawCell) || meta) {
          const nextCell = isCellObjectShape(rawCell) ? { ...rawCell } : {};
          delete nextCell.display;
          delete nextCell.formula;
          nextCell.value = nextValue;
          nextCells[columnIndex] = nextCell;
        } else {
          nextCells[columnIndex] = nextValue;
        }

        updateCellMetaEntry(`${rowIndex}:${columnIndex}`);
        updateCellMetaEntry(`${columnLetter(columnIndex)}${rowIndex + 1}`);
      });

      return {
        ...row,
        cells: nextCells,
      };
    });

    return {
      ...sheet,
      cell_meta: cellMetaChanged ? nextCellMeta : sheet.cell_meta,
      rows: nextRows,
    };
  });

  const nextEnvelope: NormalizedGridArtifactEnvelope = {
    ...envelope,
    model: {
      ...envelope.model,
      sheets: nextSheets,
    },
  };

  return JSON.stringify(nextEnvelope, null, 2);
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

export function stringifyGridCellValue(value: unknown): string {
  if (value === null || value === undefined) return '';
  if (typeof value === 'object') {
    try {
      return JSON.stringify(value);
    } catch {
      return String(value);
    }
  }
  return String(value);
}
