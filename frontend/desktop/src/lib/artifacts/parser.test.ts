import { describe, expect, it } from 'vitest';
import {
  isInlineWidgetArtifactPayload,
  normalizeMarkdownForDisplay,
  parseArtifactsFromText,
  parseInlineContentBlocks,
  stripArtifactMarkupFromText,
  stripControlMarkupFromText,
  toArtifactType,
} from './parser';

describe('artifact parser', () => {
  it('extracts antArtifact blocks', () => {
    const text = `hello\n<antArtifact identifier="jan-report" title="Jan Report" type="text/markdown"># Report\nline</antArtifact>\nbye`;
    const parsed = parseArtifactsFromText(text);

    expect(parsed).toHaveLength(1);
    expect(parsed[0].identifier).toBe('jan-report');
    expect(parsed[0].title).toBe('Jan Report');
    expect(parsed[0].type).toBe('text/markdown');
    expect(parsed[0].content).toContain('# Report');
  });

  it('returns empty array when no artifacts', () => {
    expect(parseArtifactsFromText('plain response')).toEqual([]);
  });

  it('extracts antArtifact blocks case-insensitively', () => {
    const text = `hello\n<antartifact identifier="jan-report" title="Jan Report" type="text/markdown"># Report</antartifact>\nbye`;
    const parsed = parseArtifactsFromText(text);
    expect(parsed).toHaveLength(1);
    expect(parsed[0].identifier).toBe('jan-report');
  });

  it('extracts malformed antArtifact blocks without a leading angle bracket', () => {
    const text =
      'Prepared dashboard.\n\nantArtifact identifier="rev-chart" title="Revenue Chart" type="text/html"><div>chart</div></antArtifact>';
    const parsed = parseArtifactsFromText(text);
    expect(parsed).toHaveLength(1);
    expect(parsed[0].identifier).toBe('rev-chart');
    expect(parsed[0].type).toBe('text/html');
    expect(parsed[0].content).toContain('<div>chart</div>');
  });

  it('preserves markdown artifact content exactly (aside from outer trim/newline normalization)', () => {
    const text =
      '<antArtifact identifier="a1" title="T" type="text/markdown">' +
      '| H1 | H2 | | --- | --- | | A | B |\r\n' +
      '</antArtifact>';
    const parsed = parseArtifactsFromText(text);
    expect(parsed).toHaveLength(1);
    expect(parsed[0].content).toBe('| H1 | H2 | | --- | --- | | A | B |');
  });

  it('normalizes unknown types to markdown', () => {
    expect(toArtifactType('application/unknown')).toBe('text/markdown');
    expect(toArtifactType('application/vnd.ant.react')).toBe('application/vnd.ant.react');
    expect(toArtifactType('application/vnd.stimulir.finance+json')).toBe('application/vnd.stimulir.finance+json');
    expect(toArtifactType('application/vnd.stimulir.grid+json')).toBe('application/vnd.stimulir.grid+json');
    expect(toArtifactType('application/vnd.stimulir.workbook+json')).toBe('application/vnd.stimulir.workbook+json');
  });

  it('classifies stimulir widget payloads as inline widgets', () => {
    expect(
      isInlineWidgetArtifactPayload({
        type: 'application/vnd.stimulir.widget+html',
        content: '<div style="padding:12px">Widget</div>',
      })
    ).toBe(true);
  });

  it('classifies interactive html artifacts with sendPrompt as inline widgets but keeps plain html artifacts eligible', () => {
    expect(
      isInlineWidgetArtifactPayload({
        type: 'text/html',
        content: '<div style="padding:12px"><button onclick="sendPrompt(\'Review\')">Review</button></div>',
      })
    ).toBe(true);
    expect(
      isInlineWidgetArtifactPayload({
        type: 'text/html',
        content: '<div style="padding:12px">Static chart</div>',
      })
    ).toBe(false);
  });

  it('parses fenced interactive html as an inline widget instead of markdown code', () => {
    const html = `
      <div data-stimulir-widget="seed-choice">
        <h3>Choose seed data</h3>
        <button onclick="sendPrompt('Start fresh')">Start fresh</button>
      </div>
    `;
    const blocks = parseInlineContentBlocks(`Before\n\n\`\`\`html\n${html}\n\`\`\`\n\nAfter`);

    expect(blocks).toEqual([
      { kind: 'text', content: 'Before' },
      { kind: 'html_widget', html: html.trim() },
      { kind: 'text', content: 'After' },
    ]);
  });

  it('hides transient streaming widget prefix shards before html arrives', () => {
    expect(parseInlineContentBlocks('Summary ready.\n\n|', true)).toEqual([
      { kind: 'text', content: 'Summary ready.' },
      { kind: 'html_widget_loading' },
    ]);
    expect(parseInlineContentBlocks('Summary ready.\n\nI', true)).toEqual([
      { kind: 'text', content: 'Summary ready.' },
      { kind: 'html_widget_loading' },
    ]);
    expect(parseInlineContentBlocks('Summary ready.\n\n\u2502', true)).toEqual([
      { kind: 'text', content: 'Summary ready.' },
      { kind: 'html_widget_loading' },
    ]);
    expect(parseInlineContentBlocks('```html\n|', true)).toEqual([
      { kind: 'html_widget_loading' },
    ]);
    expect(parseInlineContentBlocks('```html\n\u2502', true)).toEqual([
      { kind: 'html_widget_loading' },
    ]);
  });

  it('strips tool-intent and provider control payloads from visible text', () => {
    const output = stripControlMarkupFromText(
      'Ready.\n<tool_intents>{"tool":"x"}</tool_intents>\n<minimax:tool_call><invoke name="x"></invoke></minimax:tool_call>\nDone.',
    );

    expect(output).toBe('Ready.\n\nDone.');
    expect(normalizeMarkdownForDisplay('Ready.\n```json\n{"tool_intents":[{"tool":"x"}]}\n```\nDone.')).toBe('Ready.\n\nDone.');
  });

  it('strips complete artifact markup from visible content', () => {
    const text = `Intro\n<antArtifact identifier="a1" type="text/markdown" title="T"># hello</antArtifact>\nTail`;
    expect(stripArtifactMarkupFromText(text)).toBe('Intro\n\nTail');
  });

  it('strips incomplete artifact markup while streaming', () => {
    const text = 'Working...\n<antArtifact identifier="a1" type="text/markdown"';
    expect(stripArtifactMarkupFromText(text)).toBe('Working...');
  });

  it('strips malformed artifact markup without a leading angle bracket', () => {
    const text =
      'Prepared dashboard.\n\nantArtifact identifier="rev-chart" type="text/html" title="Revenue Chart"><div>chart</div></antArtifact>';
    expect(stripArtifactMarkupFromText(text)).toBe('Prepared dashboard.');
  });

  it('strips partial < prefixes while streaming', () => {
    const prefixes = ['<', '<a', '<an', '<ant', '<antA', '</', '</a', '</an', '</ant', '</antA'];
    for (const prefix of prefixes) {
      expect(stripArtifactMarkupFromText(`Working...\n${prefix}`)).toBe('Working...');
    }
  });

  it('repairs collapsed markdown table lines for display', () => {
    const input =
      '| Task | Amount | Status | Type | ------|------|------|------|Apple | £49.99 | pending | reconciliation |Supabase | £18.56 | needs_context | bookkeeping |';
    const output = normalizeMarkdownForDisplay(input);

    expect(output).toContain('| Task | Amount | Status | Type |');
    expect(output).toContain('| --- | --- | --- | --- |');
    expect(output).toContain('| Apple | £49.99 | pending | reconciliation |');
    expect(output).toContain('| Supabase | £18.56 | needs_context | bookkeeping |');
  });

  it('normalizes pseudo "I" table separators into markdown table pipes', () => {
    const input =
      'I Rank I Task I Status I Amount I ------- I ------- I ------- I ------- I P2 I Supabase I needs_context I £18.56 I P3 I Apple I pending I £49.99 I';
    const output = normalizeMarkdownForDisplay(input);

    expect(output).toContain('| Rank | Task | Status | Amount |');
    expect(output).toContain('| --- | --- | --- | --- |');
    expect(output).toContain('| P2 | Supabase | needs_context | £18.56 |');
    expect(output).toContain('| P3 | Apple | pending | £49.99 |');
  });

  it('repairs provider-fused prose word/number spacing without changing month labels', () => {
    const input = 'The9 blocked tasks came from16 April. Approve the6 auto-matched items by M12. Revenue is GBP90.00.';
    const output = normalizeMarkdownForDisplay(input);

    expect(output).toContain('The 9 blocked tasks');
    expect(output).toContain('from 16 April');
    expect(output).toContain('the 6 auto-matched items');
    expect(output).toContain('M12');
    expect(output).toContain('GBP 90.00');
  });

  it('repairs malformed leading "I" plus collapsed pipe rows', () => {
    const input =
      'I Task | Amount | Status | Type | ------|--------|------| Apple (LinkedIn Premium) | £49.99 | pending | reconciliation | Supabase | £18.56 | needs_context | bookkeeping | Anthropic, PBC | £90.00 | pending | reconciliation |';
    const output = normalizeMarkdownForDisplay(input);

    expect(output).toContain('| Task | Amount | Status | Type |');
    expect(output).toContain('| --- | --- | --- | --- |');
    expect(output).toContain('| Anthropic, PBC | £90.00 | pending | reconciliation |');
  });

  it('repairs multiline table rows that are missing a leading pipe', () => {
    const input = [
      '| Metric | Value |',
      '|--------|-------|',
      ' Total transactions | 5 |',
      ' Gross exposure | £267.11 |',
      '| Approved | 1 (£18.56) |',
    ].join('\n');
    const output = normalizeMarkdownForDisplay(input);

    expect(output).toContain('| Metric | Value |');
    expect(output).toContain('| --- | --- |');
    expect(output).toContain('| Total transactions | 5 |');
    expect(output).toContain('| Gross exposure | £267.11 |');
    expect(output).toContain('| Approved | 1 (£18.56) |');
  });

  it('promotes report section labels and spaces repaired tables for rendering', () => {
    const input = [
      'Task Status Breakdown',
      'I Status I Count I Total Value I ---|---|---|Pending | 5 | GBP 257.10 | Approved | 2 | GBP 108.56 | Total | 7 | GBP 365.66 |',
      'Pending Tasks (Blocking Close)',
      'I Priority I Vendor I Amount I Date I Type I ---|---|---|---|---|P1 | Apple (LinkedIn Premium) | GBP 49.99 | 18 Mar 2026 | Reconciliation |',
      'Recommended Actions',
      '1. Approve all 5 pending tasks',
    ].join('\n');

    const output = normalizeMarkdownForDisplay(input);

    expect(output).toContain('### Task Status Breakdown\n\n| Status | Count | Total Value |');
    expect(output).toContain('| Pending | 5 | GBP 257.10 |');
    expect(output).toContain('### Pending Tasks (Blocking Close)\n\n| Priority | Vendor | Amount | Date | Type |');
    expect(output).toContain('| P1 | Apple (LinkedIn Premium) | GBP 49.99 | 18 Mar 2026 | Reconciliation |');
    expect(output).toContain('### Recommended Actions');
  });

  it('repairs fused summary metrics heading and first metric bullet', () => {
    const input = [
      '## Task Stack',
      '| Rank | Vendor | Amount | Status | Type | Date |',
      '| --- | --- | --- | --- | --- | --- |',
      '| P3 | Apple (LinkedIn Premium) | GBP 49.99 | Pending | Reconciliation | 18 Mar 2026 |',
      '## Summary Metricstal Tasks:** 7',
      '- **Approved:** 2 (GBP 108.56)',
      '- **Pending:** 5 (GBP 227.10)',
      '## Confidence Signals',
      '- All pending items are auto-matched',
    ].join('\n');

    const output = normalizeMarkdownForDisplay(input);

    expect(output).toContain('## Summary Metrics\n\n- **Total Tasks:** 7');
    expect(output).toContain('- **Approved:** 2 (GBP 108.56)');
    expect(output).toContain('## Confidence Signals');
  });

  it('repairs collapsed finance markdown section headings for display', () => {
    const input = [
      'SituationYour Stripe connection is live and showing March activity.',
      '£29,542.21 was billed this month.',
      'March is your first full month of revenue flow.## Business StakeCash exposure of £19,131.77 is sitting unreconciled.',
      '## ConfidenceHigh because the data comes directly from Stripe.',
      '## Next ActionPush the three open invoices to payment before close.',
    ].join('\n');

    const output = normalizeMarkdownForDisplay(input);

    expect(output).toContain('### Situation');
    expect(output).toContain('## Business Stake');
    expect(output).toContain('## Confidence\n\nHigh because the data comes directly from Stripe.');
    expect(output).toContain('## Next Action\n\nPush the three open invoices to payment before close.');
  });

  it('fixes mixed pipe/I separators and duplicate separator rows in tables', () => {
    const input = [
      'Task Details',
      '| Status I Vendor I Amount I Date |',
      '| --- | --- | --- | --- |',
      '| --- | --- | --- | --- |',
      '| **P3** Pending I Apple I GBP 49.99 I 18 Mar 2026 |',
      '| **P3** Pending I Supabase I GBP 18.56 I 18 Mar 2026 |',
    ].join('\n');

    const output = normalizeMarkdownForDisplay(input);

    // Tables must render: no duplicate separator, I replaced with |
    expect(output).toContain('| Status |'); // I replaced with |
    expect(output).toContain('| Apple |'); // I replaced in data rows
    // Should have exactly one separator line (not two consecutive separator lines)
    const separatorLines = output.split('\n').filter(l => /^\|\s*---/.test(l.trim()));
    expect(separatorLines.length).toBe(1);
  });

  it('injects missing separator row when table has none', () => {
    const input = [
      '| # | Vendor | Amount |',
      '| 1 | Apple | GBP 49.99 |',
      '| 2 | Supabase | GBP 18.56 |',
    ].join('\n');

    const output = normalizeMarkdownForDisplay(input);
    expect(output).toContain('| --- | --- | --- |');
  });

  it('strips hidden think blocks from visible markdown', () => {
    const input = [
      'Let me check the branch status.',
      '<think>I should inspect git history before creating the PR.</think>',
      'The branch is ready.',
    ].join('\n');

    const output = normalizeMarkdownForDisplay(input);
    expect(output).toContain('Let me check the branch status.');
    expect(output).toContain('The branch is ready.');
    expect(output).not.toContain('<think>');
    expect(output).not.toContain('inspect git history');
  });

  it('wraps bare diff-like lines in fenced diff blocks', () => {
    const input = [
      'Here is the committed diff:',
      '+## Code Runtime',
      '+',
      '+The engineering workspace includes a **Code Runtime** lane.',
      '+- **Sandbox Environment**: Isolated code execution.',
    ].join('\n');

    const output = normalizeMarkdownForDisplay(input);
    expect(output).toContain('```diff');
    expect(output).toContain('+## Code Runtime');
    expect(output).toContain('+- **Sandbox Environment**: Isolated code execution.');
    expect(output).toContain('```');
  });

  it('repairs code-runtime fused engineering heading and paragraph text', () => {
    const input =
      '# Hybrie Integration Plan — Acme CorporationGiven you specified the full modality stack, this is the plan.';
    const output = normalizeMarkdownForDisplay(input);

    expect(output).toContain('# Hybrie Integration Plan — Acme Corporation\n\nGiven you specified');
  });

  it('repairs fused engineering headings and inline list chains', () => {
    const input =
      '## Tenant Boundary- Tenant owns: provider API keys and file uploads.- Hybrie owns: policy routing and usage metering.## Verification- Smoke Test: call /v1/chat/completions.- Tool Call Test: invoke a dummy tool.';
    const output = normalizeMarkdownForDisplay(input);

    expect(output).toContain('## Tenant Boundary\n\n- Tenant owns: provider API keys and file uploads.');
    expect(output).toContain('- Hybrie owns: policy routing and usage metering.');
    expect(output).toContain('## Verification\n\n- Smoke Test: call /v1/chat/completions.');
    expect(output).toContain('- Tool Call Test: invoke a dummy tool.');
  });
});
