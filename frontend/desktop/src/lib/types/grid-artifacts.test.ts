import { describe, expect, it } from 'vitest';
import {
  buildEditedGridArtifactContent,
  buildGridDisplayModel,
  getGridArtifactWorkbookIssue,
  parseGridArtifactContent,
} from './grid-artifacts';

describe('grid artifacts', () => {
  it('parses a record-mode grid artifact envelope', () => {
    const parsed = parseGridArtifactContent(
      JSON.stringify({
        type: 'application/vnd.stimulir.grid+json',
        schema_version: '1.0.0',
        grid_id: 'stripe-revenue-grid',
        title: 'Stripe revenue',
        source: {
          vendor_type: 'application/vnd.stripe.revenue+json',
          label: 'Stripe',
        },
        model: {
          kind: 'record',
          columns: [
            { id: 'customer', label: 'Customer' },
            { id: 'mrr', label: 'MRR', data_type: 'currency' },
          ],
          rows: [
            { row_id: 'row-1', customer: 'Acme', mrr: 1240 },
            { row_id: 'row-2', customer: 'Beta', mrr: 980 },
          ],
        },
      })
    );

    expect(parsed?.grid_id).toBe('stripe-revenue-grid');
    expect(parsed?.model?.kind).toBe('record');
  });

  it('builds a display model from a sheet-mode payload', () => {
    const parsed = parseGridArtifactContent(
      JSON.stringify({
        type: 'application/vnd.stimulir.grid+json',
        schema_version: '1.0.0',
        grid_id: 'crm-pipeline-grid',
        model: {
          kind: 'sheet',
          sheets: [
            {
              id: 'pipeline',
              name: 'Pipeline',
              columns: [
                { key: 'company', label: 'Company', type: 'string' },
                { key: 'stage', label: 'Stage', type: 'string' },
                { key: 'arr', label: 'ARR', type: 'currency' },
              ],
              values: [
                ['Company', 'Stage', 'ARR'],
                ['Acme', 'Qualified', 54000],
              ],
              cell_meta: {
                '1:2': { data_type: 'currency' },
              },
            },
          ],
        },
      })
    );

    const display = parsed ? buildGridDisplayModel(parsed) : null;

    expect(display?.columns).toHaveLength(3);
    expect(display?.rows).toHaveLength(2);
    expect(display?.rows[1]?.cells[2]?.dataType).toBe('currency');
  });

  it('accepts a single-sheet shorthand payload with columns and object rows', () => {
    const parsed = parseGridArtifactContent(
      JSON.stringify({
        type: 'application/vnd.stimulir.grid+json',
        schema_version: '1.0.0',
        grid_id: 'stripe-revenue-3month',
        model: {
          kind: 'sheet',
          title: 'Stripe Revenue Summary',
          columns: [
            { key: 'month', label: 'Month', width: 12, format: 'text' },
            { key: 'billed', label: 'Billed (£)', width: 14, format: 'currency', align: 'right' },
            { key: 'invoice_count', label: 'Invoices', width: 10, format: 'number', align: 'right' },
          ],
          rows: [
            { month: 'January 2026', billed: 0, invoice_count: 0 },
            { month: 'March 2026', billed: 29542.21, invoice_count: 3 },
          ],
        },
      })
    );

    const display = parsed ? buildGridDisplayModel(parsed) : null;

    expect(display?.activeSheetName).toBe('Stripe Revenue Summary');
    expect(display?.columns[0]?.field).toBe('month');
    expect(display?.columns[1]?.dataType).toBe('currency');
    expect(display?.rows[1]?.cells[1]?.value).toBe(29542.21);
  });

  it('defaults grid artifacts to editable unless they explicitly opt out', () => {
    const parsed = parseGridArtifactContent(
      JSON.stringify({
        type: 'application/vnd.stimulir.grid+json',
        schema_version: '1.0.0',
        grid_id: 'default-editable-grid',
        model: {
          kind: 'record',
          columns: [
            { id: 'company', label: 'Company', type: 'string' },
            { id: 'mrr', label: 'MRR', type: 'currency' },
          ],
          rows: [{ row_id: 'row-1', company: 'Acme', mrr: 1240 }],
        },
      })
    );

    const display = parsed ? buildGridDisplayModel(parsed) : null;

    expect(parsed?.capabilities.editable).toBe(true);
    expect(display?.capabilities.editable).toBe(true);
    expect(display?.rows[0]?.cells[0]?.editable).toBe(true);
  });

  it('recovers a grid payload wrapped with artifact tags and trailing noise', () => {
    const parsed = parseGridArtifactContent(`
<antArtifact identifier="grid-1" type="application/vnd.stimulir.grid+json" title="Wrapped grid">
{"type":"application/vnd.stimulir.grid+json","schema_version":"1.0.0","grid_id":"wrapped-grid","model":{"kind":"sheet","columns":[{"key":"month","label":"Month"}],"rows":[{"month":"March 2026"}]}}
</antArtifact>
    `);

    expect(parsed).not.toBeNull();
    expect(parsed?.grid_id).toBe('wrapped-grid');
  });

  it('recovers the first balanced json object from duplicated stream content', () => {
    const payload = JSON.stringify({
      type: 'application/vnd.stimulir.grid+json',
      schema_version: '1.0.0',
      grid_id: 'duplicated-grid',
      model: {
        kind: 'sheet',
        columns: [{ key: 'month', label: 'Month', type: 'string' }],
        rows: [{ month: 'March 2026' }],
      },
    });

    const parsed = parseGridArtifactContent(`${payload}\n${payload}`);
    expect(parsed).not.toBeNull();
    expect(parsed?.grid_id).toBe('duplicated-grid');
  });

  it('recovers a usable grid model when the outer envelope tail is malformed', () => {
    const malformed = '{"type":"application/vnd.stimulir.grid+json","schema_version":"1.0","grid_id":"bad-grid","model":{"kind":"sheet","columns":[{"key":"month","label":"Month"}],"rows":[{"month":"Mar 2026"}]},"view":{"frozen_rows":1,}}';

    const parsed = parseGridArtifactContent(malformed);
    expect(parsed).not.toBeNull();
    expect(parsed?.grid_id).toBe('bad-grid');
  });

  it('accepts a multi-tab sheet payload using tabs[] as a sheets alias', () => {
    const parsed = parseGridArtifactContent(
      JSON.stringify({
        type: 'application/vnd.stimulir.grid+json',
        schema_version: '1.0',
        grid_id: 'stripe-revenue-sheet',
        state: { active_sheet: 'Invoice Detail' },
        model: {
          kind: 'sheet',
          title: 'Stripe Revenue',
          tabs: [
            {
              name: 'Monthly Summary',
              columns: [
                { key: 'month', label: 'Month', type: 'string' },
                { key: 'billed', label: 'Billed (£)', type: 'currency' },
              ],
              rows: [{ month: 'Mar 2026', billed: 29542.21 }],
            },
            {
              name: 'Invoice Detail',
              columns: [
                { key: 'invoice_id', label: 'Invoice ID', type: 'string' },
                { key: 'amount', label: 'Amount (£)', type: 'currency' },
              ],
              rows: [{ invoice_id: 'INV-001', amount: 208.23 }],
            },
          ],
        },
      })
    );

    const display = parsed ? buildGridDisplayModel(parsed) : null;

    expect(display?.activeSheetName).toBe('Invoice Detail');
    expect(display?.activeSheetId).toBe('Invoice Detail');
    expect(display?.sheets?.map((sheet) => sheet.name)).toEqual(['Monthly Summary', 'Invoice Detail']);
    expect(display?.columns[0]?.field).toBe('invoice_id');
    expect(display?.rows[0]?.cells[1]?.value).toBe(208.23);
  });

  it('flags financial model payloads that are flat grids instead of workbook sheets', () => {
    const parsed = parseGridArtifactContent(
      JSON.stringify({
        type: 'application/vnd.stimulir.grid+json',
        schema_version: '1.0.0',
        grid_id: 'financial-model-grid',
        title: '12-Month Financial Model',
        model: {
          kind: 'record',
          columns: [
            { id: 'metric', label: 'Metric', type: 'string' },
            { id: 'base_case', label: 'Base Case', type: 'number' },
          ],
          rows: [{ row_id: 'row-1', metric: 'Monthly Revenue Growth', base_case: 0.08 }],
        },
      })
    );

    expect(getGridArtifactWorkbookIssue(parsed)).toBe('Financial models need workbook sheets, not a flat grid.');
  });

  it('flags financial model workbooks without cross-sheet formulas', () => {
    const parsed = parseGridArtifactContent(
      JSON.stringify({
        type: 'application/vnd.stimulir.grid+json',
        schema_version: '1.0.0',
        grid_id: 'financial-model-workbook',
        title: 'Financial Model',
        model: {
          kind: 'sheet',
          sheets: [
            {
              id: 'assumptions',
              name: 'Assumptions',
              columns: [{ key: 'A', header: 'Driver' }],
              rows: [{ cells: { A: { value: 'Monthly growth' } } }],
            },
            {
              id: 'fs_month',
              name: 'FS-Month',
              columns: [{ key: 'A', header: 'Metric' }],
              rows: [{ cells: { A: { value: 'Revenue' } } }],
            },
          ],
        },
      })
    );

    expect(getGridArtifactWorkbookIssue(parsed)).toBe('Financial models need cross-sheet formulas.');
  });

  it('accepts financial model workbooks with sub-sheets and cross-sheet formulas', () => {
    const parsed = parseGridArtifactContent(
      JSON.stringify({
        type: 'application/vnd.stimulir.grid+json',
        schema_version: '1.0.0',
        grid_id: 'financial-model-workbook',
        title: 'Financial Model',
        model: {
          kind: 'sheet',
          sheets: [
            {
              id: 'assumptions',
              name: 'Assumptions',
              columns: [
                { key: 'A', header: 'Driver' },
                { key: 'B', header: 'Value', type: 'number' },
              ],
              rows: [{ cells: { A: { value: 'Monthly growth' }, B: { value: 0.08 } } }],
            },
            {
              id: 'fs_month',
              name: 'FS-Month',
              columns: [
                { key: 'A', header: 'Metric' },
                { key: 'B', header: 'Apr 2026', type: 'currency' },
              ],
              rows: [
                {
                  cells: {
                    A: { value: 'Revenue' },
                    B: { value: 10800, formula: '=Revenue!B12*(1+Assumptions!B2)', format: 'currency' },
                  },
                },
              ],
            },
          ],
        },
      })
    );

    expect(getGridArtifactWorkbookIssue(parsed)).toBeNull();
  });

  it('serializes edited record-grid values back into artifact JSON', () => {
    const parsed = parseGridArtifactContent(
      JSON.stringify({
        type: 'application/vnd.stimulir.grid+json',
        schema_version: '1.0.0',
        grid_id: 'editable-grid',
        capabilities: { editable: true },
        model: {
          kind: 'record',
          columns: [
            { id: 'company', label: 'Company', type: 'string' },
            { id: 'mrr', label: 'MRR', type: 'currency' },
          ],
          rows: [{ row_id: 'row-1', company: 'Acme', mrr: 1240 }],
        },
      })
    );

    const display = parsed ? buildGridDisplayModel(parsed) : null;
    expect(parsed && display).toBeTruthy();

    const content = buildEditedGridArtifactContent(parsed!, display!, {
      [display!.rows[0].cells[0].key]: 'Acme Updated',
      [display!.rows[0].cells[1].key]: '1550.50',
    });

    const reparsed = parseGridArtifactContent(content);
    const redisplay = reparsed ? buildGridDisplayModel(reparsed) : null;

    expect(redisplay?.rows[0]?.cells[0]?.value).toBe('Acme Updated');
    expect(redisplay?.rows[0]?.cells[1]?.value).toBe(1550.5);
  });

  it('clears stale sheet display metadata after editing a cell', () => {
    const parsed = parseGridArtifactContent(
      JSON.stringify({
        type: 'application/vnd.stimulir.grid+json',
        schema_version: '1.0.0',
        grid_id: 'sheet-display-grid',
        capabilities: { editable: true },
        state: { selection: { row: 0, col: 0 } },
        model: {
          kind: 'sheet',
          sheets: [
            {
              id: 'summary',
              name: 'Summary',
              columns: [
                { key: 'A', header: 'Metric', type: 'string' },
                { key: 'B', header: 'Value', type: 'currency' },
              ],
              rows: [
                {
                  cells: {
                    A: { value: 'Cash Collected', display: 'Cash Collected', formula: '=UPPER("cash collected")' },
                    B: { value: 10410.44, display: '£10,410.44' },
                  },
                },
              ],
              cell_meta: {
                A1: { display: 'Cash Collected', formula: '=UPPER("cash collected")' },
              },
            },
          ],
        },
      })
    );

    const display = parsed ? buildGridDisplayModel(parsed) : null;
    expect(parsed && display).toBeTruthy();

    const content = buildEditedGridArtifactContent(parsed!, display!, {
      [display!.rows[0].cells[0].key]: 'Cash Received',
    });

    const reparsed = parseGridArtifactContent(content);
    const redisplay = reparsed ? buildGridDisplayModel(reparsed) : null;

    expect(redisplay?.rows[0]?.cells[0]?.value).toBe('Cash Received');
    expect(redisplay?.rows[0]?.cells[0]?.display).toBeUndefined();
    expect(redisplay?.rows[0]?.cells[0]?.formula).toBeUndefined();
  });

  it('rejects sheet payloads that omit explicit columns', () => {
    const parsed = parseGridArtifactContent(
      JSON.stringify({
        type: 'application/vnd.stimulir.grid+json',
        schema_version: '1.0.0',
        grid_id: 'sheet-object-keys',
        capabilities: { editable: true },
        model: {
          kind: 'sheet',
          rows: [
            {
              cells: {
                section: { value: 'KPI Summary' },
                metric: { value: 'Monthly Billed' },
                value: { value: 29542.21 },
              },
            },
          ],
        },
      })
    );

    expect(parsed).toBeNull();
  });

  it('accepts a matrix-style sheet with row cells keyed by column letters', () => {
    const parsed = parseGridArtifactContent(
      JSON.stringify({
        type: 'application/vnd.stimulir.grid+json',
        schema_version: '1.0',
        grid_id: 'stripe-revenue-2026-q1',
        model: {
          kind: 'sheet',
          name: 'Stripe Revenue Summary',
          columns: [
            { key: 'A', header: '', width: 20 },
            { key: 'B', header: 'January', width: 15 },
            { key: 'C', header: 'February', width: 15 },
            { key: 'D', header: 'March', width: 15 },
            { key: 'E', header: 'Q1 Total', width: 15 },
          ],
          rows: [
            {
              cells: {
                A: { value: 'Billed Revenue', style: 'bold' },
                B: { value: 0, format: 'currency' },
                C: { value: 0, format: 'currency' },
                D: { value: 29542.21, format: 'currency' },
                E: { value: 29542.21, format: 'currency', formula: '=SUM(B2:D2)' },
              },
            },
          ],
          detail_sections: [
            {
              name: 'Open Invoices Detail',
              columns: [
                { key: 'A', header: 'Customer' },
                { key: 'B', header: 'Amount', type: 'currency' },
              ],
              rows: [
                {
                  cells: {
                    A: { value: 'Prosperia Ltd' },
                    B: { value: 1364.4, format: 'currency' },
                  },
                },
              ],
            },
          ],
        },
      })
    );

    const display = parsed ? buildGridDisplayModel(parsed) : null;

    expect(display?.title).toBe('Stripe Revenue Summary');
    expect(display?.sheets?.map((sheet) => sheet.name)).toEqual(['Stripe Revenue Summary', 'Open Invoices Detail']);
    expect(display?.columns[1]?.label).toBe('January');
    expect(display?.rows[0]?.cells[3]?.value).toBe(29542.21);
    expect(display?.rows[0]?.cells[4]?.dataType).toBe('currency');
    expect(display?.rows[0]?.cells[4]?.formula).toBe('=SUM(B2:D2)');
  });

  it('normalizes sheet aliases into a canonical sheets model', () => {
    const parsed = parseGridArtifactContent(
      JSON.stringify({
        type: 'application/vnd.stimulir.grid+json',
        schema_version: '1.0',
        grid_id: 'stripe-revenue-extended',
        state: {
          selected_cell: { row: 0, col: 2 },
          sort_column: 'amount',
          sort_direction: 'desc',
        },
        capabilities: {
          exportable: true,
        },
        model: {
          kind: 'sheet',
          name: 'Stripe Revenue Summary',
          tabs: [
            {
              name: 'Monthly Summary',
              columns: [
                { key: 'A', header: '', width: 22 },
                { key: 'B', header: 'Mar', width: 12 },
              ],
              rows: [
                {
                  cells: {
                    A: { value: 'Billed Revenue', style: 'bold' },
                    B: { value: 29542.21, format: 'currency' },
                  },
                },
              ],
            },
          ],
          detail_sections: [
            {
              name: 'Open Invoices',
              columns: [
                { key: 'customer', header: 'Customer' },
                { key: 'amount', header: 'Amount', type: 'currency' },
              ],
              rows: [{ customer: 'Prosperia Ltd', amount: 1364.4 }],
            },
          ],
        },
      })
    );

    expect(parsed?.model.kind).toBe('sheet');
    if (!parsed || parsed.model.kind !== 'sheet') throw new Error('expected normalized sheet model');

    expect(parsed.title).toBe('Stripe Revenue Summary');
    expect(parsed.model.sheets).toHaveLength(2);
    expect(parsed.model.sheets[0]?.name).toBe('Monthly Summary');
    expect(parsed.model.sheets[0]?.columns[1]?.label).toBe('Mar');
    expect(parsed.model.sheets[1]?.columns[1]?.field).toBe('amount');
    expect(parsed.state.selection).toEqual({ row: 0, col: 2 });
    expect(parsed.state.sort?.[0]).toEqual({ column: 'amount', column_id: 'amount', direction: 'desc' });
    expect(parsed.capabilities.export).toBe(true);
  });

  it('rejects payloads without a valid model', () => {
    expect(parseGridArtifactContent('{"type":"application/vnd.stimulir.grid+json"}')).toBeNull();
  });

  it('parses a record grid with no capabilities and comma-value rows', () => {
    const raw = '{"type":"application/vnd.stimulir.grid+json","schema_version":"1.0","grid_id":"revenue-dashboard","model":{"kind":"record","columns":[{"id":"metric","label":"Metric","type":"string"},{"id":"value","label":"Value","type":"string"},{"id":"status","label":"Status","type":"string"},{"id":"notes","label":"Notes","type":"string"}],"rows":[{"metric":"Monthly Billed","value":"£29,542.21","status":"up","notes":"Mar 2026 Stripe revenue"},{"metric":"Cash Collected","value":"£10,410.44","status":"down","notes":"Mar 2026 charge collections"},{"metric":"Open Invoices","value":"£19,131.77","status":"flat","notes":"Awaiting payment"},{"metric":"","value":"","status":"","notes":""},{"metric":"Top Open Invoices","value":"","status":"","notes":""},{"metric":"Prosperia Ltd","value":"£1,364.40","status":"open","notes":"Due 15 Mar"},{"metric":"XTX Markets","value":"£248.40","status":"open","notes":"Due 15 Mar"},{"metric":"Kara Accountants","value":"£208.23","status":"open","notes":"Due 15 Mar"}]}}';
    const parsed = parseGridArtifactContent(raw);
    expect(parsed).not.toBeNull();
    expect(parsed?.model.kind).toBe('record');

    const display = parsed ? buildGridDisplayModel(parsed) : null;
    expect(display).not.toBeNull();
    expect(display?.capabilities.editable).not.toBe(false);
    expect(display?.rows.length).toBe(8);
    expect(display?.columns.length).toBe(4);
  });
});
