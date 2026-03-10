import { describe, expect, it } from 'vitest';
import type { ArtifactRecord, ParsedArtifactPayload } from '@/lib/types/artifacts';
import { coalesceFinanceArtifactRecords, coalesceFinanceParsedArtifacts } from './finance-artifacts';

function makeFinancePayload(title: string, content: string): ParsedArtifactPayload {
  return {
    identifier: title.toLowerCase().replace(/[^a-z0-9]+/g, '-'),
    title,
    type: 'application/vnd.stimulir.finance+json',
    content,
  };
}

function makeFinanceRecord(id: string, title: string, content: string): ArtifactRecord {
  return {
    id,
    taskId: 'scope',
    monthKey: 'scope',
    title,
    type: 'application/vnd.stimulir.finance+json',
    version: 1,
    content,
    status: 'complete',
    createdAt: '2026-03-10T00:00:00.000Z',
    updatedAt: '2026-03-10T00:00:00.000Z',
    sourceMessageId: 'assistant-1',
  };
}

describe('finance artifact coalescing', () => {
  it('bundles multiple finance visual payloads into one dashboard payload', () => {
    const payloads = [
      makeFinancePayload(
        'Revenue Dashboard - March 2026',
        JSON.stringify({ kind: 'kpi', id: 'cash-collected', label: 'Cash collected', value: '£10,410.44' })
      ),
      makeFinancePayload(
        'Billed vs Collected Trend',
        JSON.stringify({
          kind: 'chart',
          id: 'revenue-trend',
          title: 'Billed vs Collected',
          chartType: 'line',
          xKey: 'month',
          series: [{ key: 'billed', label: 'Billed' }],
          data: [{ month: 'Mar', billed: 29542.21 }],
        })
      ),
    ];

    const bundled = coalesceFinanceParsedArtifacts(payloads);
    expect(bundled).toHaveLength(1);
    expect(bundled[0].title).toBe('Revenue Dashboard - March 2026');
    const parsed = JSON.parse(bundled[0].content);
    expect(parsed.artifacts).toHaveLength(2);
  });

  it('bundles multiple finance visual records from the same source message into one dashboard record', () => {
    const records = [
      makeFinanceRecord(
        'scope:cash-collected',
        'Revenue Dashboard - March 2026',
        JSON.stringify({ kind: 'kpi', id: 'cash-collected', label: 'Cash collected', value: '£10,410.44' })
      ),
      makeFinanceRecord(
        'scope:revenue-trend',
        'Billed vs Collected Trend',
        JSON.stringify({
          kind: 'chart',
          id: 'revenue-trend',
          title: 'Billed vs Collected',
          chartType: 'line',
          xKey: 'month',
          series: [{ key: 'billed', label: 'Billed' }],
          data: [{ month: 'Mar', billed: 29542.21 }],
        })
      ),
    ];

    const bundled = coalesceFinanceArtifactRecords(records);
    expect(bundled).toHaveLength(1);
    expect(bundled[0].title).toBe('Revenue Dashboard - March 2026');
    const parsed = JSON.parse(bundled[0].content);
    expect(parsed.artifacts).toHaveLength(2);
  });
});
