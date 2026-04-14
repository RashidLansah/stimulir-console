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
});
