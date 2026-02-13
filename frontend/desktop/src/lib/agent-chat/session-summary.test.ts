import { describe, expect, it } from 'vitest';
import { buildFallbackSessionSummary, parseSessionSummaryResponse } from './session-summary';

describe('session-summary helpers', () => {
  it('builds fallback title and summary from first user+assistant interaction', () => {
    const result = buildFallbackSessionSummary(
      'Please prioritize these pending transactions for quick close',
      'Start with reconciliation mismatch, then high-value invoices, then travel expenses.',
    );

    expect(result.title.length).toBeGreaterThan(0);
    expect(result.summary).toContain('User asked:');
    expect(result.summary).toContain('Agent:');
  });

  it('parses valid JSON response with title and summary', () => {
    const raw = '{"title":"Dec Close Priorities","summary":"User asked for priority guidance; assistant proposed sequence for reconciliation and invoices."}';
    const result = parseSessionSummaryResponse(raw, 'u', 'a');
    expect(result.title).toBe('Dec Close Priorities');
    expect(result.summary).toContain('priority guidance');
  });

  it('falls back when malformed response provided', () => {
    const result = parseSessionSummaryResponse('not json', 'User input', 'Assistant output');
    expect(result.title).toContain('User input');
    expect(result.summary).toContain('Agent:');
  });
});
