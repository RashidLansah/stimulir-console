import { describe, expect, it } from 'vitest';
import { hydrateMessageTranscript, normalizeMessageContentParts } from './transcript-parts';
import type { ChatMessage } from '@/lib/types/agent-chat';

function makeMessage(overrides: Partial<ChatMessage> = {}): ChatMessage {
  return {
    id: 'msg-1',
    sessionId: 'session-1',
    role: 'assistant',
    content: 'Hello world',
    status: 'complete',
    createdAt: '2026-04-03T00:00:00.000Z',
    ...overrides,
  };
}

describe('transcript-parts', () => {
  it('hydrates visible text when legacy contentParts only contains an empty reasoning placeholder', () => {
    const hydrated = hydrateMessageTranscript(
      makeMessage({
        content: 'Inspecting the repo now.',
        status: 'streaming',
        contentParts: [{ type: 'reasoning', text: '', streaming: true }],
      }),
    );

    expect(hydrated.contentParts).toEqual([
      { type: 'text', text: 'Inspecting the repo now.', streaming: true },
    ]);
  });

  it('converts typed chunks into canonical transcript parts when contentParts are absent', () => {
    const parts = normalizeMessageContentParts(
      makeMessage({
        content: '',
        chunks: [
          { id: 'chunk-1', type: 'prose', content: 'Repo scan started.', streaming: true },
          { id: 'chunk-2', type: 'html_widget', content: '<div>Widget</div>', streaming: false },
        ],
      }),
    );

    expect(parts).toEqual([
      { type: 'text', text: 'Repo scan started.', streaming: true },
      { type: 'widget', html: '<div>Widget</div>', streaming: false, widgetId: 'chunk-2' },
    ]);
  });

  it('restores a status-only reasoning part from completed reasoning timing metadata', () => {
    const parts = normalizeMessageContentParts(
      makeMessage({
        content: 'Completed response.',
        thinkingDurationMs: 7000,
        contentParts: [{ type: 'text', text: 'Completed response.', streaming: false }],
      }),
    );

    expect(parts[0]).toEqual({ type: 'reasoning', text: '', streaming: false });
    expect(parts[1]).toEqual({ type: 'text', text: 'Completed response.', streaming: false });
  });

  it('does not add a duplicate reasoning part when an analysis lane already exists', () => {
    const parts = normalizeMessageContentParts(
      makeMessage({
        content: 'Visible answer.',
        reasoning: 'Legacy reasoning payload.',
        contentParts: [
          { type: 'analysis', text: 'Planning lane payload.', streaming: false },
          { type: 'text', text: 'Visible answer.', streaming: false },
        ],
      }),
    );

    expect(parts).toEqual([
      { type: 'analysis', text: 'Planning lane payload.', streaming: false },
      { type: 'text', text: 'Visible answer.', streaming: false },
    ]);
  });

  it('appends legacy tool calls as transcript parts when no interleaved tool parts exist', () => {
    const parts = normalizeMessageContentParts(
      makeMessage({
        content: 'Checking integrations.',
        toolCalls: [
          {
            id: 'tool-1',
            name: 'list_engineering_integrations',
            arguments: {},
            status: 'completed',
            output: { ok: true },
          },
        ],
      }),
    );

    expect(parts).toEqual([
      { type: 'text', text: 'Checking integrations.', streaming: false },
      {
        type: 'tool_call',
        toolCallId: 'tool-1',
        name: 'list_engineering_integrations',
        args: {},
        status: 'completed',
        result: { ok: true },
        error: undefined,
        durationMs: undefined,
      },
    ]);
  });

  it('restores inline artifact markup from persisted metadata when raw content is missing it', () => {
    const hydrated = hydrateMessageTranscript(
      makeMessage({
        content: 'I generated the export for you.',
        metadata: {
          artifacts: [
            {
              identifier: 'month-close-report',
              title: 'Acme Corporation - March 2026 Month-End Close Report',
              type: 'text/markdown',
              content: '# Month-End Close Status -- March 2026',
            },
          ],
        },
      }),
    );

    expect(hydrated.content).toContain('<antArtifact');
    expect(hydrated.content).toContain('Acme Corporation - March 2026 Month-End Close Report');
    expect(hydrated.contentParts).toContainEqual({
      type: 'text',
      text: 'I generated the export for you.',
      streaming: false,
    });
  });

  it('strips provider tool-call markup from restored reasoning and text parts', () => {
    const hydrated = hydrateMessageTranscript(
      makeMessage({
        content: 'Baseline ready.\n<minimax:tool_call><invoke name="query_stripe_charges"><parameter name="limit">50</parameter></invoke></minimax:tool_call>',
        contentParts: [
          {
            type: 'reasoning',
            text: '<minimax:tool_call><invoke name="query_stripe_balance"></invoke></minimax:tool_call>',
            streaming: true,
          },
          {
            type: 'text',
            text: 'Baseline ready.\n<invoke name="query_stripe_invoices"><parameter name="limit">25</parameter></invoke>',
            streaming: true,
          },
        ],
      }),
    );

    const parts = hydrated.contentParts || [];
    expect(parts).toHaveLength(1);
    expect(parts[0]?.type).toBe('text');
    expect(String((parts[0] as { text?: string })?.text || '').trim()).toBe('Baseline ready.');
  });

  it('strips restored tool-intent control JSON from text parts', () => {
    const hydrated = hydrateMessageTranscript(
      makeMessage({
        content: 'Building the workbook.\n```json\n{"tool_intents":[{"tool":"generate_financial_model_workbook","args":{"sourcePromptRef":"latest_user_message"}}]}\n```',
        contentParts: [
          {
            type: 'text',
            text: 'Building the workbook.\n```json\n{"tool_intents":[{"tool":"generate_financial_model_workbook","args":{"sourcePromptRef":"latest_user_message"}}]}\n```',
            streaming: false,
          },
        ],
      }),
    );

    const parts = hydrated.contentParts || [];
    expect(parts).toEqual([
      { type: 'text', text: 'Building the workbook.', streaming: false },
    ]);
  });

  it('strips bare and escaped MiniMax tool-call markup restored from persisted transcripts', () => {
    const hydrated = hydrateMessageTranscript(
      makeMessage({
        content: 'Done.\nminimax:tool_call<invoke name="query_stripe_balance"></invoke> <invoke name="query_stripe_charges"><parameter name="limit">50</parameter></invoke> </minimax:tool_call>',
        contentParts: [
          {
            type: 'reasoning',
            text: 'minimax:tool_call<invoke name="query_stripe_balance"></invoke> <invoke name="query_stripe_charges"></invoke>',
            streaming: true,
          },
          {
            type: 'text',
            text: 'Done.\n&lt;invoke name="query_stripe_invoices"&gt;&lt;parameter name="limit"&gt;25&lt;/parameter&gt;&lt;/invoke&gt;',
            streaming: true,
          },
        ],
      }),
    );

    const parts = hydrated.contentParts || [];
    expect(JSON.stringify(parts)).not.toContain('minimax:tool_call');
    expect(JSON.stringify(parts)).not.toContain('query_stripe');
    expect(parts).toHaveLength(1);
    expect(String((parts[0] as { text?: string })?.text || '').trim()).toBe('Done.');
  });
});
