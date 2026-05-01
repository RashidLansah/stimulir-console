import { describe, expect, it } from 'vitest';
import {
  buildEditedWorkbookArtifactContent,
  buildWorkbookDisplayModel,
  parseWorkbookArtifactContent,
} from './workbook-artifacts';

const workbookPayload = {
  type: 'application/vnd.stimulir.workbook+json',
  schema_version: '1.0.0',
  workbook_id: 'financial-model',
  title: 'Financial Model',
  capabilities: {
    editable: true,
    formulas: true,
  },
  state: {
    active_sheet: 'summary',
  },
  model: {
    kind: 'sheet',
    sheets: [
      {
        id: 'assumptions',
        name: 'Assumptions',
        columns: [
          { key: 'A', header: 'Driver', type: 'string' },
          { key: 'B', header: 'Value', type: 'number', editable: true },
        ],
        rows: [
          {
            cells: {
              A: { value: 'Starting MRR' },
              B: { value: 100 },
            },
          },
        ],
      },
      {
        id: 'revenue',
        name: 'Revenue',
        columns: [
          { key: 'A', header: 'Metric', type: 'string' },
          { key: 'B', header: 'Apr', type: 'currency' },
        ],
        rows: [
          {
            cells: {
              A: { value: 'Revenue' },
              B: { value: 200, formula: '=Assumptions!B1*2', format: 'currency' },
            },
          },
        ],
      },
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
              A: { value: 'Gross Revenue' },
              B: { value: 250, formula: '=Revenue!B1+50', format: 'currency' },
            },
          },
        ],
      },
    ],
  },
};

describe('workbook artifacts', () => {
  it('parses workbook artifacts and recalculates cross-sheet formulas', () => {
    const parsed = parseWorkbookArtifactContent(JSON.stringify(workbookPayload));
    const display = parsed ? buildWorkbookDisplayModel(parsed) : null;

    expect(parsed?.type).toBe('application/vnd.stimulir.workbook+json');
    expect(display?.activeSheetName).toBe('Summary');
    expect(display?.rows[0]?.cells[1]?.value).toBe(250);
    expect(display?.rows[0]?.cells[1]?.editable).toBe(false);
  });

  it('updates dependent sheets after an assumption edit', () => {
    const parsed = parseWorkbookArtifactContent(JSON.stringify({ ...workbookPayload, state: { active_sheet: 'assumptions' } }));
    const display = parsed ? buildWorkbookDisplayModel(parsed) : null;
    expect(parsed && display).toBeTruthy();

    const saved = buildEditedWorkbookArtifactContent(parsed!, display!, {
      [display!.rows[0]!.cells[1]!.key]: '150',
    });

    const reparsed = parseWorkbookArtifactContent(saved);
    const summary = reparsed
      ? buildWorkbookDisplayModel({
          ...reparsed,
          state: { ...reparsed.state, active_sheet: 'summary' },
        })
      : null;

    expect(summary?.rows[0]?.cells[1]?.value).toBe(350);
  });

  it('accepts model.kind workbook as an alias for sheet workbooks', () => {
    const parsed = parseWorkbookArtifactContent(
      JSON.stringify({
        ...workbookPayload,
        model: {
          ...workbookPayload.model,
          kind: 'workbook',
        },
      })
    );

    expect(parsed?.model.kind).toBe('sheet');
    if (parsed?.model.kind !== 'sheet') throw new Error('expected sheet workbook');
    expect(parsed.model.sheets).toHaveLength(3);
  });

  it('recovers a workbook MIME payload when sheets are complete but trailing user text malforms the root', () => {
    const malformed = `{
      "type":"application/vnd.stimulir.workbook+json",
      "schema_version":"1.0.0",
      "workbook_id":"trailing-question-workbook",
      "title":"Trailing Question Workbook",
      "capabilities":{"editable":true,"formulas":true},
      "state":{"active_sheet":"summary"},
      "model":{"kind":"workbook","sheets":${JSON.stringify(workbookPayload.model.sheets)}

User Question: What changed in the workbook?`;

    const parsed = parseWorkbookArtifactContent(malformed);
    const display = parsed ? buildWorkbookDisplayModel(parsed) : null;

    expect(parsed).not.toBeNull();
    expect(parsed?.grid_id).toBe('trailing-question-workbook');
    expect(display?.activeSheetName).toBe('Summary');
    expect(display?.rows[0]?.cells[1]?.value).toBe(250);
  });
});
