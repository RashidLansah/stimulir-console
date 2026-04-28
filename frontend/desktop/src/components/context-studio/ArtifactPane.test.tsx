import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ArtifactPane, ArtifactFullscreen } from './ArtifactPane';
import type { ArtifactRecord } from '@/lib/types/artifacts';

const html2pdfFromSpy = vi.fn();
const html2pdfOutputSpy = vi.fn().mockResolvedValue(new Blob(['%PDF-1.4'], { type: 'application/pdf' }));

vi.mock('mermaid', () => ({
  default: {
    initialize: vi.fn(),
    render: vi.fn().mockResolvedValue({ svg: '<svg>mock</svg>' }),
  },
}));

vi.mock('html2pdf.js', () => ({
  default: () => {
    const chain = {
      set: vi.fn().mockReturnThis(),
      from: vi.fn((...args: unknown[]) => {
        html2pdfFromSpy(...args);
        return chain;
      }),
      toPdf: vi.fn().mockReturnThis(),
      outputPdf: vi.fn((...args: unknown[]) => {
        html2pdfOutputSpy(...args);
        return Promise.resolve(new Blob(['%PDF-1.4'], { type: 'application/pdf' }));
      }),
    };
    return chain;
  },
}));

vi.mock('./ReactArtifactSandbox', () => ({
  ReactArtifactSandbox: ({ title }: { title: string }) => <div data-testid="react-sandbox">{title}</div>,
}));

function makeArtifact(overrides: Partial<ArtifactRecord> = {}): ArtifactRecord {
  return {
    id: 'art-1',
    taskId: 'task-1',
    monthKey: '2026-02',
    title: 'Monthly Summary',
    type: 'text/markdown',
    version: 1,
    content: '# Summary\n\nThis is the summary.',
    status: 'complete',
    createdAt: '2026-02-10T00:00:00Z',
    updatedAt: '2026-02-10T00:00:00Z',
    ...overrides,
  };
}

describe('ArtifactPane', () => {
  const defaultProps = {
    onClose: vi.fn(),
    onExpand: vi.fn(),
  };

  describe('header', () => {
    it('renders artifact title', () => {
      render(<ArtifactPane artifact={makeArtifact()} {...defaultProps} />);
      expect(screen.getByText('Monthly Summary')).toBeTruthy();
    });

    it('displays human-readable type for markdown', () => {
      render(<ArtifactPane artifact={makeArtifact({ type: 'text/markdown' })} {...defaultProps} />);
      expect(screen.getByText(/Document/)).toBeTruthy();
    });

    it('displays human-readable type for HTML', () => {
      render(<ArtifactPane artifact={makeArtifact({ type: 'text/html', content: '<p>Hello</p>' })} {...defaultProps} />);
      expect(screen.getByText(/Rich content/)).toBeTruthy();
    });

    it('displays human-readable type for SVG', () => {
      render(<ArtifactPane artifact={makeArtifact({ type: 'image/svg+xml', content: '<svg></svg>' })} {...defaultProps} />);
      expect(screen.getByText(/SVG graphic/)).toBeTruthy();
    });

    it('displays human-readable type for mermaid', () => {
      render(<ArtifactPane artifact={makeArtifact({ type: 'application/vnd.ant.mermaid', content: 'graph TD; A-->B' })} {...defaultProps} />);
      expect(screen.getByText(/Diagram/)).toBeTruthy();
    });

    it('displays human-readable type for react', () => {
      render(<ArtifactPane artifact={makeArtifact({ type: 'application/vnd.ant.react', content: 'export default () => <div/>' })} {...defaultProps} />);
      expect(screen.getByText(/Interactive/)).toBeTruthy();
    });

    it('displays human-readable type for grid artifacts', () => {
      render(
        <ArtifactPane
          artifact={makeArtifact({
            type: 'application/vnd.stimulir.grid+json',
            content: JSON.stringify({
              type: 'application/vnd.stimulir.grid+json',
              schema_version: '1.0.0',
              grid_id: 'grid-1',
              model: {
                kind: 'record',
                columns: [{ id: 'company', label: 'Company' }],
                rows: [{ row_id: 'row-1', company: 'Acme' }],
              },
            }),
          })}
          {...defaultProps}
        />
      );
      expect(screen.getByText(/Grid workbook/)).toBeTruthy();
    });

    it('displays human-readable type for workbook artifacts', () => {
      render(
        <ArtifactPane
          artifact={makeArtifact({
            type: 'application/vnd.stimulir.workbook+json',
            content: JSON.stringify({
              type: 'application/vnd.stimulir.workbook+json',
              schema_version: '1.0.0',
              workbook_id: 'financial-model',
              model: {
                kind: 'sheet',
                sheets: [
                  {
                    id: 'assumptions',
                    name: 'Assumptions',
                    columns: [{ key: 'A', header: 'Driver' }],
                    rows: [{ cells: { A: { value: 'Starting MRR' } } }],
                  },
                ],
              },
            }),
          })}
          {...defaultProps}
        />
      );
      expect(screen.getAllByText(/Spreadsheet workbook/).length).toBeGreaterThan(0);
    });

    it('displays version number', () => {
      render(<ArtifactPane artifact={makeArtifact({ version: 3 })} {...defaultProps} />);
      expect(screen.getByText(/Version 3/)).toBeTruthy();
    });
  });

  describe('content rendering', () => {
    it('renders markdown content through ReactMarkdown', () => {
      render(<ArtifactPane artifact={makeArtifact({ content: '# Hello World' })} {...defaultProps} />);
      expect(screen.getByText('Hello World')).toBeTruthy();
    });

    it('auto-saves editable markdown artifacts and updates the rendered preview', async () => {
      const onSaveArtifact = vi.fn().mockResolvedValue(undefined);

      render(
        <ArtifactPane
          artifact={makeArtifact({ content: '# Hello World\n\nInitial copy.' })}
          {...defaultProps}
          onSaveArtifact={onSaveArtifact}
        />
      );

      fireEvent.click(screen.getByRole('button', { name: 'Edit source' }));
      fireEvent.change(screen.getByLabelText('Edit artifact source'), {
        target: { value: '# Hello World\n\nUpdated copy.' },
      });
      await waitFor(() => expect(onSaveArtifact).toHaveBeenCalledTimes(1), { timeout: 2000 });
      expect(onSaveArtifact.mock.calls[0]?.[1]).toContain('Updated copy.');

      fireEvent.click(screen.getByRole('button', { name: 'Show preview' }));
      expect(screen.getByText('Updated copy.')).toBeTruthy();
    });

    it('applies chat-prose class to markdown content', () => {
      const { container } = render(<ArtifactPane artifact={makeArtifact()} {...defaultProps} />);
      const prose = container.querySelector('.chat-prose');
      expect(prose).toBeTruthy();
    });

    it('renders actual HTML artifacts in an iframe', () => {
      const { container } = render(
        <ArtifactPane
          artifact={makeArtifact({
            type: 'text/html',
            content: '<div><p>Rendered HTML</p></div>',
          })}
          {...defaultProps}
        />
      );
      const iframe = container.querySelector('iframe');
      expect(iframe).toBeTruthy();
      const srcdoc = iframe?.getAttribute('srcdoc') || '';
      expect(srcdoc).toContain('Rendered HTML');
      expect(iframe?.getAttribute('scrolling')).toBe('no');
      expect(iframe?.style.overflow).toBe('hidden');
    });

    it('falls back to markdown rendering for markdown-in-HTML artifacts', () => {
      const { container } = render(
        <ArtifactPane
          artifact={makeArtifact({
            type: 'text/html',
            content: '**Bold text**\n\n## Heading\n\n- List item',
          })}
          {...defaultProps}
        />
      );
      // Should render through ReactMarkdown, so should have chat-prose
      const prose = container.querySelector('.chat-prose');
      expect(prose).toBeTruthy();
      expect(container.textContent).toContain('Bold text');
    });

    it('renders react artifacts through sandbox', () => {
      render(
        <ArtifactPane
          artifact={makeArtifact({ type: 'application/vnd.ant.react', content: 'export default () => <div/>' })}
          {...defaultProps}
        />
      );
      expect(screen.getByTestId('react-sandbox')).toBeTruthy();
    });

    it('renders grid artifacts through the spreadsheet-style panel', () => {
      render(
        <ArtifactPane
          artifact={makeArtifact({
            type: 'application/vnd.stimulir.grid+json',
            content: JSON.stringify({
              type: 'application/vnd.stimulir.grid+json',
              schema_version: '1.0.0',
              grid_id: 'grid-1',
              title: 'CRM grid',
              model: {
                kind: 'record',
                columns: [
                  { id: 'company', label: 'Company' },
                  { id: 'stage', label: 'Stage' },
                ],
                rows: [{ row_id: 'row-1', company: 'Acme', stage: 'Qualified' }],
              },
            }),
          })}
          {...defaultProps}
        />
      );
      expect(screen.getByText('CRM grid')).toBeTruthy();
      expect(screen.getByText('Qualified')).toBeTruthy();
      expect(screen.getByRole('button', { name: 'Copy artifact content' })).toBeTruthy();
      expect(screen.getByRole('button', { name: 'Download artifact' })).toBeTruthy();
      expect(screen.queryByRole('button', { name: 'Copy TSV' })).toBeNull();
    });

    it('renders workbook artifacts with recalculated sheet formulas', async () => {
      render(
        <ArtifactPane
          artifact={makeArtifact({
            type: 'application/vnd.stimulir.workbook+json',
            content: JSON.stringify({
              type: 'application/vnd.stimulir.workbook+json',
              schema_version: '1.0.0',
              workbook_id: 'financial-model',
              title: 'Financial model',
              state: { active_sheet: 'summary' },
              capabilities: { editable: true, formulas: true },
              model: {
                kind: 'sheet',
                sheets: [
                  {
                    id: 'assumptions',
                    name: 'Assumptions',
                    columns: [
                      { key: 'A', header: 'Input', type: 'string' },
                      { key: 'B', header: 'Value', type: 'number' },
                    ],
                    rows: [{ cells: { A: { value: 'Starting MRR' }, B: { value: 100 } } }],
                  },
                  {
                    id: 'summary',
                    name: 'Summary',
                    columns: [
                      { key: 'A', header: 'Metric', type: 'string' },
                      { key: 'B', header: 'Value', type: 'currency' },
                    ],
                    rows: [{ cells: { A: { value: 'Revenue' }, B: { value: 200, formula: '=Assumptions!B1*2', format: 'currency' } } }],
                  },
                ],
              },
            }),
          })}
          {...defaultProps}
        />
      );

      expect(screen.getAllByText('Financial model').length).toBeGreaterThan(0);
      expect(screen.getByRole('tab', { name: 'Summary' })).toBeTruthy();
      expect(screen.getByText('£200.00')).toBeTruthy();
      await userEvent.click(screen.getByRole('tab', { name: 'Assumptions' }));
      expect(screen.getByText('Starting MRR')).toBeTruthy();
    });

    it('lets users switch workbook sheets inside grid artifacts', async () => {
      render(
        <ArtifactPane
          artifact={makeArtifact({
            type: 'application/vnd.stimulir.grid+json',
            content: JSON.stringify({
              type: 'application/vnd.stimulir.grid+json',
              schema_version: '1.0.0',
              grid_id: 'financial-model-grid',
              title: 'Financial model',
              state: { active_sheet: 'assumptions' },
              model: {
                kind: 'sheet',
                sheets: [
                  {
                    id: 'assumptions',
                    name: 'Assumptions',
                    columns: [{ key: 'A', header: 'Input' }],
                    rows: [{ cells: { A: { value: 'Starting MRR' } } }],
                  },
                  {
                    id: 'fs_month',
                    name: 'FS-Month',
                    columns: [{ key: 'A', header: 'Metric' }],
                    rows: [{ cells: { A: { value: 'EBITDA', formula: '=Revenue!B15-COGS!B15' } } }],
                  },
                ],
              },
            }),
          })}
          {...defaultProps}
        />
      );

      expect(screen.getByRole('tab', { name: 'Assumptions' })).toBeTruthy();
      await userEvent.click(screen.getByRole('tab', { name: 'FS-Month' }));
      expect(screen.getByText('EBITDA')).toBeTruthy();
      expect(screen.getByText('=Revenue!B15-COGS!B15')).toBeTruthy();
    });

    it('prompts repair when a financial model grid is not a workbook with sub-sheets', () => {
      const onRepairArtifact = vi.fn();

      render(
        <ArtifactPane
          artifact={makeArtifact({
            type: 'application/vnd.stimulir.grid+json',
            title: '12-Month Financial Model',
            content: JSON.stringify({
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
            }),
          })}
          {...defaultProps}
          onRepairArtifact={onRepairArtifact}
        />
      );

      expect(screen.getByText('Financial models need workbook sheets, not a flat grid.')).toBeTruthy();
      fireEvent.click(screen.getByRole('button', { name: 'Fix workbook sheets' }));
      expect(onRepairArtifact).toHaveBeenCalledTimes(1);
    });

    it('does not show source editing controls for grid artifacts', () => {
      const onSaveArtifact = vi.fn().mockResolvedValue(undefined);

      render(
        <ArtifactPane
          artifact={makeArtifact({
            type: 'application/vnd.stimulir.grid+json',
            content: JSON.stringify({
              type: 'application/vnd.stimulir.grid+json',
              schema_version: '1.0.0',
              grid_id: 'grid-source-edit',
              title: 'Editable source grid',
              model: {
                kind: 'record',
                columns: [
                  { id: 'company', label: 'Company', type: 'string' },
                  { id: 'stage', label: 'Stage', type: 'string' },
                ],
                rows: [{ row_id: 'row-1', company: 'Acme', stage: 'Qualified' }],
              },
            }),
          })}
          {...defaultProps}
          onSaveArtifact={onSaveArtifact}
        />
      );

      expect(screen.queryByRole('button', { name: 'Edit source' })).toBeNull();
    });

    it('auto-saves editable finance artifacts and keeps the native finance preview', async () => {
      const onSaveArtifact = vi.fn().mockResolvedValue(undefined);

      render(
        <ArtifactPane
          artifact={makeArtifact({
            type: 'application/vnd.stimulir.finance+json',
            content: JSON.stringify({
              kind: 'kpi',
              id: 'mrr',
              label: 'MRR',
              value: '£1,240',
            }),
          })}
          {...defaultProps}
          onSaveArtifact={onSaveArtifact}
        />
      );

      fireEvent.click(screen.getByRole('button', { name: 'Edit source' }));
      fireEvent.change(screen.getByLabelText('Edit artifact source'), {
        target: {
          value: JSON.stringify(
            {
              kind: 'kpi',
              id: 'mrr',
              label: 'MRR',
              value: '£1,500',
            },
            null,
            2
          ),
        },
      });
      await waitFor(() => expect(onSaveArtifact).toHaveBeenCalledTimes(1), { timeout: 2000 });
      expect(onSaveArtifact.mock.calls[0]?.[1]).toContain('£1,500');

      fireEvent.click(screen.getByRole('button', { name: 'Show preview' }));
      expect(screen.getByText('£1,500')).toBeTruthy();
    });

    it('does not keep finance JSON validation errors pinned in preview mode', async () => {
      const onSaveArtifact = vi.fn().mockResolvedValue(undefined);

      render(
        <ArtifactPane
          artifact={makeArtifact({
            type: 'application/vnd.stimulir.finance+json',
            content: JSON.stringify({
              kind: 'kpi',
              id: 'mrr',
              label: 'MRR',
              value: '£1,240',
            }),
          })}
          {...defaultProps}
          onSaveArtifact={onSaveArtifact}
        />
      );

      fireEvent.click(screen.getByRole('button', { name: 'Edit source' }));
      fireEvent.change(screen.getByLabelText('Edit artifact source'), {
        target: { value: '{"kind":"kpi"' },
      });

      expect(screen.getAllByText('Fix the finance JSON shape before auto-save can continue.').length).toBeGreaterThan(0);

      fireEvent.click(screen.getByRole('button', { name: 'Show preview' }));

      expect(screen.queryByText('Fix the finance JSON shape before auto-save can continue.')).toBeNull();
      expect(screen.getByText('Ready to edit.')).toBeTruthy();
    });

    it('uses a taller default viewport for larger grid artifacts', () => {
      const rows = new Array(16).fill(null).map((_, index) => ({
        row_id: `row-${index + 1}`,
        company: `Company ${index + 1}`,
        stage: 'Qualified',
      }));

      const { container } = render(
        <ArtifactPane
          artifact={makeArtifact({
            type: 'application/vnd.stimulir.grid+json',
            content: JSON.stringify({
              type: 'application/vnd.stimulir.grid+json',
              schema_version: '1.0.0',
              grid_id: 'grid-tall',
              title: 'Tall CRM grid',
              model: {
                kind: 'record',
                columns: [
                  { id: 'company', label: 'Company' },
                  { id: 'stage', label: 'Stage' },
                ],
                rows,
              },
            }),
          })}
          {...defaultProps}
        />
      );

      const gridViewport = container.querySelector('[tabindex="0"]');
      expect(gridViewport?.className).toContain('h-[min(74vh,48rem)]');
    });

    it('auto-saves editable grid artifacts after cell edits', async () => {
      const onSaveArtifact = vi.fn().mockResolvedValue(undefined);

      render(
        <ArtifactPane
          artifact={makeArtifact({
            type: 'application/vnd.stimulir.grid+json',
            content: JSON.stringify({
              type: 'application/vnd.stimulir.grid+json',
              schema_version: '1.0.0',
              grid_id: 'editable-grid',
              title: 'Editable grid',
              capabilities: { editable: true },
              model: {
                kind: 'record',
                columns: [
                  { id: 'company', label: 'Company', type: 'string' },
                  { id: 'mrr', label: 'MRR', type: 'currency' },
                ],
                rows: [{ row_id: 'row-1', company: 'Acme', mrr: 1240 }],
              },
            }),
          })}
          {...defaultProps}
          onSaveArtifact={onSaveArtifact}
        />
      );

      const inputs = screen.getAllByRole('textbox');
      fireEvent.change(inputs[1], { target: { value: 'Acme Updated' } });

      await waitFor(() => expect(onSaveArtifact).toHaveBeenCalledTimes(1), { timeout: 2000 });
      const savedContent = onSaveArtifact.mock.calls[0]?.[1];
      expect(savedContent).toContain('Acme Updated');
    });

    it('updates sheet-grid cells immediately when editing values with display metadata', async () => {
      const onSaveArtifact = vi.fn().mockResolvedValue(undefined);

      render(
        <ArtifactPane
          artifact={makeArtifact({
            type: 'application/vnd.stimulir.grid+json',
            content: JSON.stringify({
              type: 'application/vnd.stimulir.grid+json',
              schema_version: '1.0.0',
              grid_id: 'display-grid',
              title: 'Display grid',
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
            }),
          })}
          {...defaultProps}
          onSaveArtifact={onSaveArtifact}
        />
      );

      fireEvent.change(screen.getByDisplayValue('Cash Collected'), { target: { value: 'Cash Received' } });

      expect(screen.getByRole('button', { name: 'Cash Received' })).toBeTruthy();

      await waitFor(() => expect(onSaveArtifact).toHaveBeenCalledTimes(1), { timeout: 2000 });
      const savedContent = JSON.parse(String(onSaveArtifact.mock.calls[0]?.[1] || '{}'));
      expect(savedContent.model.sheets[0].rows[0].cells[0].value).toBe('Cash Received');
      expect(savedContent.model.sheets[0].rows[0].cells[0].display).toBeUndefined();
      expect(savedContent.model.sheets[0].cell_meta.A1?.display).toBeUndefined();
      expect(savedContent.model.sheets[0].cell_meta.A1?.formula).toBeUndefined();
    });

    it('supports inline cell editing for editable grid artifacts', async () => {
      const onSaveArtifact = vi.fn().mockResolvedValue(undefined);
      const user = userEvent.setup();

      render(
        <ArtifactPane
          artifact={makeArtifact({
            type: 'application/vnd.stimulir.grid+json',
            content: JSON.stringify({
              type: 'application/vnd.stimulir.grid+json',
              schema_version: '1.0.0',
              grid_id: 'editable-grid-inline',
              title: 'Editable inline grid',
              capabilities: { editable: true },
              model: {
                kind: 'record',
                columns: [
                  { id: 'company', label: 'Company', type: 'string' },
                  { id: 'mrr', label: 'MRR', type: 'currency' },
                ],
                rows: [{ row_id: 'row-1', company: 'Acme', mrr: 1240 }],
              },
            }),
          })}
          {...defaultProps}
          onSaveArtifact={onSaveArtifact}
        />
      );

      await user.dblClick(screen.getByRole('button', { name: 'Acme' }));

      const inlineInput = screen.getByRole('textbox', { name: 'Edit cell A1' });
      fireEvent.change(inlineInput, { target: { value: 'Acme Inline' } });

      await waitFor(() => expect(onSaveArtifact).toHaveBeenCalledTimes(1), { timeout: 2000 });
      const savedContent = onSaveArtifact.mock.calls[0]?.[1];
      expect(savedContent).toContain('Acme Inline');
    });

    it('starts inline cell editing when typing on a selected grid cell', async () => {
      const onSaveArtifact = vi.fn().mockResolvedValue(undefined);
      const user = userEvent.setup();

      const { container } = render(
        <ArtifactPane
          artifact={makeArtifact({
            type: 'application/vnd.stimulir.grid+json',
            content: JSON.stringify({
              type: 'application/vnd.stimulir.grid+json',
              schema_version: '1.0.0',
              grid_id: 'editable-grid-keyboard',
              title: 'Editable keyboard grid',
              capabilities: { editable: true },
              model: {
                kind: 'record',
                columns: [
                  { id: 'company', label: 'Company', type: 'string' },
                  { id: 'mrr', label: 'MRR', type: 'currency' },
                ],
                rows: [{ row_id: 'row-1', company: 'Acme', mrr: 1240 }],
              },
            }),
          })}
          {...defaultProps}
          onSaveArtifact={onSaveArtifact}
        />
      );

      await user.click(screen.getByRole('button', { name: 'Acme' }));
      const gridViewport = container.querySelector('[tabindex="0"]') as HTMLDivElement;
      gridViewport.focus();
      await user.keyboard('B');

      const inlineInput = screen.getByRole('textbox', { name: 'Edit cell A1' }) as HTMLInputElement;
      expect(inlineInput.value).toBe('B');

      fireEvent.change(inlineInput, { target: { value: 'Beta' } });

      await waitFor(() => expect(onSaveArtifact).toHaveBeenCalledTimes(1), { timeout: 2000 });
      const savedContent = onSaveArtifact.mock.calls[0]?.[1];
      expect(savedContent).toContain('Beta');
    });

    it('offers a repair action for malformed grid artifacts', async () => {
      const onRepairArtifact = vi.fn().mockResolvedValue(undefined);
      render(
        <ArtifactPane
          artifact={makeArtifact({
            type: 'application/vnd.stimulir.grid+json',
            content: '{"type":"application/vnd.stimulir.grid+json","model":{"kind":"sheet","rows":[{"cells":{"A":{"value":"broken"}}}',
          })}
          {...defaultProps}
          onRepairArtifact={onRepairArtifact}
        />
      );

      fireEvent.click(screen.getByRole('button', { name: 'Fix malformed artifact' }));

      await waitFor(() => expect(onRepairArtifact).toHaveBeenCalledTimes(1));
    });

    it('renders unknown types as preformatted text', () => {
      const { container } = render(
        <ArtifactPane
          artifact={makeArtifact({ type: 'text/plain' as any, content: 'plain text here' })}
          {...defaultProps}
        />
      );
      const pre = container.querySelector('pre');
      expect(pre).toBeTruthy();
      expect(pre?.textContent).toBe('plain text here');
    });
  });

  describe('warm styling', () => {
    it('uses warm background on content area', () => {
      const { container } = render(<ArtifactPane artifact={makeArtifact()} {...defaultProps} />);
      const contentArea = container.querySelector('[class*="chat-bg"]');
      expect(contentArea).toBeTruthy();
    });

    it('uses warm surface color on header', () => {
      const { container } = render(<ArtifactPane artifact={makeArtifact()} {...defaultProps} />);
      const header = container.querySelector('[class*="chat-surface"]');
      expect(header).toBeTruthy();
    });
  });

  describe('artifact actions', () => {
    it('copies source content from copy menu', async () => {
      const writeText = vi.fn().mockResolvedValue(undefined);
      Object.defineProperty(navigator, 'clipboard', {
        value: { writeText },
        configurable: true,
      });

      render(<ArtifactPane artifact={makeArtifact({ content: '# Export me' })} {...defaultProps} />);
      fireEvent.click(screen.getByRole('button', { name: 'Copy artifact content' }));
      fireEvent.click(screen.getByText('Copy source'));

      await waitFor(() => {
        expect(writeText).toHaveBeenCalledWith('# Export me');
      });
    });

    it('downloads artifact content from download menu', () => {
      const createObjectURL = vi.fn().mockReturnValue('blob:artifact');
      const revokeObjectURL = vi.fn();
      const originalCreateObjectURL = URL.createObjectURL;
      const originalRevokeObjectURL = URL.revokeObjectURL;
      (URL as any).createObjectURL = createObjectURL;
      (URL as any).revokeObjectURL = revokeObjectURL;

      try {
        render(<ArtifactPane artifact={makeArtifact({ content: '# Download me' })} {...defaultProps} />);
        fireEvent.click(screen.getByRole('button', { name: 'Download artifact' }));
        fireEvent.click(screen.getByText('Download source (.md)'));
        expect(createObjectURL).toHaveBeenCalled();
        expect(revokeObjectURL).toHaveBeenCalledWith('blob:artifact');
      } finally {
        (URL as any).createObjectURL = originalCreateObjectURL;
        (URL as any).revokeObjectURL = originalRevokeObjectURL;
      }
    });

    it('renders PDF from an isolated light print document', async () => {
      const createObjectURL = vi.fn().mockReturnValue('blob:artifact-pdf');
      const revokeObjectURL = vi.fn();
      const originalCreateObjectURL = URL.createObjectURL;
      const originalRevokeObjectURL = URL.revokeObjectURL;
      (URL as any).createObjectURL = createObjectURL;
      (URL as any).revokeObjectURL = revokeObjectURL;

      try {
        html2pdfFromSpy.mockClear();
        html2pdfOutputSpy.mockClear();
        render(<ArtifactPane artifact={makeArtifact({ content: '# PDF title\n\n| A | B |\n| --- | --- |\n| 1 | 2 |' })} {...defaultProps} />);
        fireEvent.click(screen.getByRole('button', { name: 'Download artifact' }));
        fireEvent.click(screen.getByText('Download as .pdf'));
        await waitFor(() => {
          expect(html2pdfFromSpy).toHaveBeenCalled();
        });
        const fromArgs = html2pdfFromSpy.mock.calls[0] || [];
        const renderSurface = fromArgs[0] as HTMLElement;
        expect(renderSurface).toBeInstanceOf(HTMLElement);
        expect(renderSurface.getAttribute('data-pdf-render-root')).toBe('true');
        expect(renderSurface.innerHTML).toContain('<table');
        expect(renderSurface.textContent).toContain('PDF title');
        expect(html2pdfOutputSpy).toHaveBeenCalledWith('blob');
        expect(createObjectURL).toHaveBeenCalled();
      } finally {
        (URL as any).createObjectURL = originalCreateObjectURL;
        (URL as any).revokeObjectURL = originalRevokeObjectURL;
      }
    });

    it('excludes editable artifact chrome from PDF export snapshots', async () => {
      const createObjectURL = vi.fn().mockReturnValue('blob:artifact-pdf');
      const revokeObjectURL = vi.fn();
      const originalCreateObjectURL = URL.createObjectURL;
      const originalRevokeObjectURL = URL.revokeObjectURL;
      (URL as any).createObjectURL = createObjectURL;
      (URL as any).revokeObjectURL = revokeObjectURL;

      try {
        html2pdfFromSpy.mockClear();
        render(
          <ArtifactPane
            artifact={makeArtifact({ title: 'March 2026 Month-End Close Report', content: '# Month-End Close Status -- March 2026\n\nBody copy.' })}
            {...defaultProps}
            onSaveArtifact={vi.fn().mockResolvedValue(undefined)}
          />
        );
        fireEvent.click(screen.getByRole('button', { name: 'Download artifact' }));
        fireEvent.click(screen.getByText('Download as .pdf'));
        await waitFor(() => {
          expect(html2pdfFromSpy).toHaveBeenCalled();
        });
        const renderSurface = html2pdfFromSpy.mock.calls[0]?.[0] as HTMLElement;
        const exportedHtml = renderSurface?.innerHTML || '';
        const exportedText = renderSurface?.textContent || '';
        expect(exportedHtml).toContain('Month-End Close Status');
        expect(exportedHtml).not.toContain('Editable artifact');
        expect(exportedText).not.toContain('Editable artifact');
        expect(exportedText).not.toContain('Preview mode. Switch to edit source in place.');
        expect(exportedText).not.toContain('Ready to edit.');
        expect(exportedText).not.toContain('Edit source');
      } finally {
        (URL as any).createObjectURL = originalCreateObjectURL;
        (URL as any).revokeObjectURL = originalRevokeObjectURL;
      }
    });

    it('hides docx/pdf options when download actions are disabled', () => {
      render(
        <ArtifactPane
          artifact={makeArtifact()}
          {...defaultProps}
          downloadActions={{ docx: false, pdf: false }}
        />
      );
      fireEvent.click(screen.getByRole('button', { name: 'Download artifact' }));
      expect(screen.queryByText('Download as .docx')).toBeNull();
      expect(screen.queryByText('Download as .pdf')).toBeNull();
      expect(screen.getByText('Download source (.md)')).toBeTruthy();
    });

    it('shows preview download options as disabled', () => {
      render(
        <ArtifactPane
          artifact={makeArtifact()}
          {...defaultProps}
          downloadActions={{
            docx: { visible: true, enabled: false, preview: true, disabledReason: 'Preview' },
            pdf: { visible: true, enabled: false, preview: true, disabledReason: 'Preview' },
          }}
        />
      );
      fireEvent.click(screen.getByRole('button', { name: 'Download artifact' }));
      const doc = screen.getByRole('button', { name: /Download as \.doc\b/ });
      const pdf = screen.getByRole('button', { name: /Download as \.pdf/ });
      expect(doc.getAttribute('disabled')).not.toBeNull();
      expect(pdf.getAttribute('disabled')).not.toBeNull();
    });

    it('publishes artifact through callback', async () => {
      const onPublish = vi.fn().mockResolvedValue(undefined);
      render(<ArtifactPane artifact={makeArtifact()} {...defaultProps} onPublish={onPublish} />);
      fireEvent.click(screen.getByRole('button', { name: 'Publish artifact' }));
      await waitFor(() => {
        expect(onPublish).toHaveBeenCalledTimes(1);
      });
    });

    it('passes rendered snapshot to publish action callbacks', async () => {
      const onPublishAction = vi.fn().mockResolvedValue(true);
      render(
        <ArtifactPane
          artifact={makeArtifact({ content: '# Snapshot Title\n\nExport body text.' })}
          {...defaultProps}
          onSaveArtifact={vi.fn().mockResolvedValue(undefined)}
          publishActions={[{ id: 'email', label: 'Send via Email' }]}
          onPublishAction={onPublishAction}
        />
      );

      fireEvent.click(screen.getByRole('button', { name: 'Publish artifact' }));
      fireEvent.click(screen.getByText('Send via Email'));

      await waitFor(() => {
        expect(onPublishAction).toHaveBeenCalledTimes(1);
      });

      const [, , renderSnapshot] = onPublishAction.mock.calls[0];
      expect(renderSnapshot?.html).toContain('Snapshot Title');
      expect(renderSnapshot?.text).toContain('Export body text.');
      expect(renderSnapshot?.html).not.toContain('Editable artifact');
      expect(renderSnapshot?.text).not.toContain('Editable artifact');
      expect(renderSnapshot?.text).not.toContain('Preview mode. Switch to edit source in place.');
      expect(renderSnapshot?.text).not.toContain('Ready to edit.');
      expect(renderSnapshot?.text).not.toContain('Edit source');
    });

    it('shows preview publish action as disabled', () => {
      const onPublishAction = vi.fn().mockResolvedValue(true);
      render(
        <ArtifactPane
          artifact={makeArtifact()}
          {...defaultProps}
          publishActions={[
            {
              id: 'email',
              label: 'Send via Email',
              enabled: false,
              preview: true,
              disabledReason: 'Preview',
            },
          ]}
          onPublishAction={onPublishAction}
        />
      );

      fireEvent.click(screen.getByRole('button', { name: 'Publish artifact' }));
      const action = screen.getByRole('button', { name: /Send via Email/ });
      expect(action.getAttribute('disabled')).not.toBeNull();
    });

    it('filters Google export actions by artifact type before rendering the publish menu', () => {
      const onPublishAction = vi.fn().mockResolvedValue(true);
      const docsAction = {
        id: 'google_docs',
        label: 'Export to Google Docs',
        supportsArtifact: (artifact: ArtifactRecord) => artifact.type === 'text/markdown' || artifact.type === 'text/html',
      };
      const sheetsAction = {
        id: 'google_sheets',
        label: 'Export to Google Sheets',
        supportsArtifact: (artifact: ArtifactRecord) => artifact.type === 'application/vnd.stimulir.grid+json',
      };

      const { unmount } = render(
        <ArtifactPane
          artifact={makeArtifact()}
          {...defaultProps}
          publishActions={[docsAction, sheetsAction]}
          onPublishAction={onPublishAction}
        />
      );

      fireEvent.click(screen.getByRole('button', { name: 'Publish artifact' }));
      expect(screen.getByText('Export to Google Docs')).toBeTruthy();
      expect(screen.queryByText('Export to Google Sheets')).toBeNull();

      unmount();

      render(
        <ArtifactPane
          artifact={makeArtifact({
            type: 'application/vnd.stimulir.grid+json',
            content: JSON.stringify({
              type: 'application/vnd.stimulir.grid+json',
              schema_version: '1.0.0',
              grid_id: 'grid-1',
              model: {
                kind: 'record',
                columns: [{ id: 'company', label: 'Company' }],
                rows: [{ row_id: 'row-1', company: 'Acme' }],
              },
            }),
          })}
          {...defaultProps}
          publishActions={[docsAction, sheetsAction]}
          onPublishAction={onPublishAction}
        />
      );

      fireEvent.click(screen.getByRole('button', { name: 'Publish artifact' }));
      expect(screen.getByText('Export to Google Sheets')).toBeTruthy();
      expect(screen.queryByText('Export to Google Docs')).toBeNull();
    });
  });
});

describe('ArtifactFullscreen', () => {
  const defaultProps = {
    onExit: vi.fn(),
    onClose: vi.fn(),
  };

  it('renders artifact title', () => {
    render(<ArtifactFullscreen artifact={makeArtifact()} {...defaultProps} />);
    // Title appears in both fullscreen header and nested ArtifactPane
    const titles = screen.getAllByText('Monthly Summary');
    expect(titles.length).toBeGreaterThanOrEqual(1);
  });

  it('renders human-readable type in fullscreen header', () => {
    render(<ArtifactFullscreen artifact={makeArtifact()} {...defaultProps} />);
    const typeLabels = screen.getAllByText(/Document/);
    expect(typeLabels.length).toBeGreaterThanOrEqual(1);
  });

  it('shows exit fullscreen button', () => {
    render(<ArtifactFullscreen artifact={makeArtifact()} {...defaultProps} />);
    expect(screen.getByText('Exit fullscreen')).toBeTruthy();
  });

  it('shows close button', () => {
    render(<ArtifactFullscreen artifact={makeArtifact()} {...defaultProps} />);
    expect(screen.getByText('Back to chat')).toBeTruthy();
  });

  it('uses warm background for fullscreen overlay', () => {
    const { container } = render(<ArtifactFullscreen artifact={makeArtifact()} {...defaultProps} />);
    const overlay = container.querySelector('[class*="chat-bg"]');
    expect(overlay).toBeTruthy();
  });
});
