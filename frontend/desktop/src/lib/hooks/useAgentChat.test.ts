import { describe, expect, it, vi, beforeEach } from 'vitest';
import { renderHook, act, waitFor } from '@testing-library/react';

let capturedRequests: any[] = [];
let streamMode: 'immediate' | 'manual' = 'immediate';
let pendingComplete: (() => Promise<void>) | null = null;
let streamEvents: Array<Record<string, any>> = [];

vi.mock('../api/agent-chat', async () => {
  const actual = await vi.importActual<any>('../api/agent-chat');
  return {
    ...actual,
    simpleChatApi: {
      ...actual.simpleChatApi,
      chatStream: vi.fn(async (request: any, onChunk: any, onDone: any, onError: any, onEvent: any) => {
        capturedRequests.push(request);
        for (const event of streamEvents) {
          if (event.type === 'content' && event.content) {
            onChunk(event.content);
          } else if (event.type === 'error') {
            onEvent?.(event);
            onError?.(event.error || 'stream error');
            return;
          } else {
            onEvent?.(event);
          }
        }
        if (streamMode === 'manual') {
          await new Promise<void>((resolve) => {
            pendingComplete = async () => {
              await onDone();
              resolve();
            };
          });
          pendingComplete = null;
          return;
        }
        await onDone();
      }),
    },
  };
});

import { parseStoredArray, useAgentChat } from './useAgentChat';

describe('useAgentChat pinned attachments', () => {
  beforeEach(() => {
    capturedRequests = [];
    streamMode = 'immediate';
    pendingComplete = null;
    streamEvents = [];
    localStorage.clear();
  });

  it('does not attach attachments to user messages and injects pinned system context once', async () => {
    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        autoConnect: false,
      })
    );

    await act(async () => {
      await result.current.sendMessage(
        'hello',
        [
          {
            id: 'task-1',
            type: 'task',
            name: 'Task 1',
            content: JSON.stringify({ id: 'task-1', type: 'bank_transaction', status: 'pending', summary: 'T1' }),
          },
        ],
        { attachmentsMode: 'pinned' }
      );
    });

    const userMsg = result.current.messages.find((m) => m.role === 'user');
    expect(userMsg?.attachments).toBeUndefined();
    expect(capturedRequests.length).toBe(1);
    const firstReqMessages = capturedRequests[0].messages as Array<{ role: string; content: string }>;
    expect(firstReqMessages.some((m) => m.role === 'system' && /Pinned context: attachments/i.test(m.content))).toBe(true);

    await act(async () => {
      await result.current.sendMessage(
        'second',
        [
          {
            id: 'task-1',
            type: 'task',
            name: 'Task 1',
            content: JSON.stringify({ id: 'task-1', type: 'bank_transaction', status: 'pending', summary: 'T1' }),
          },
        ],
        { attachmentsMode: 'pinned' }
      );
    });

    expect(capturedRequests.length).toBe(2);
    const secondReqMessages = capturedRequests[1].messages as Array<{ role: string; content: string }>;
    const pinnedCount = secondReqMessages.filter((m) => m.role === 'system' && /Pinned context: attachments/i.test(m.content)).length;
    expect(pinnedCount).toBe(1);
  });

  it('does not wipe in-flight messages when loadSession is called with the active session id', async () => {
    streamMode = 'manual';

    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        autoConnect: false,
      })
    );

    let createdSessionId = '';
    await act(async () => {
      const created = await result.current.createSession('chat');
      createdSessionId = created.id;
    });

    let sendPromise: Promise<void>;
    act(() => {
      sendPromise = result.current.sendMessage('hello');
    });

    // Simulate URL-driven effects calling loadSession right after session creation.
    await act(async () => {
      await result.current.loadSession(createdSessionId);
    });

    expect(pendingComplete).not.toBeNull();

    await act(async () => {
      await pendingComplete?.();
    });
    await act(async () => {
      await sendPromise;
    });

    const userMsgs = result.current.messages.filter((m) => m.role === 'user');
    expect(userMsgs.some((m) => m.content === 'hello')).toBe(true);
    expect(result.current.messages.some((m) => m.role === 'assistant')).toBe(true);
  });

  it('falls back to empty arrays when restored local storage contains a non-array payload', () => {
    expect(parseStoredArray(JSON.stringify({ nope: true }))).toEqual([]);
    expect(parseStoredArray('not json')).toEqual([]);
    expect(parseStoredArray(JSON.stringify(['ok']))).toEqual(['ok']);
  });

  it('sets initial streaming activity immediately before first stream event', async () => {
    streamMode = 'manual';

    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        autoConnect: false,
      })
    );

    let sendPromise!: Promise<void>;
    act(() => {
      sendPromise = result.current.sendMessage('hello');
    });

    await waitFor(() => {
      expect(pendingComplete).not.toBeNull();
    });

    const inFlightAssistant = result.current.messages.find(
      (m) => m.role === 'assistant' && m.status === 'streaming'
    );
    expect(inFlightAssistant).toBeTruthy();
    expect(inFlightAssistant?.activity).toBe('Reasoning');
    expect(inFlightAssistant?.activityStartedAt).toBeTruthy();
    expect(inFlightAssistant?.thinkingStartedAt).toBeTruthy();

    await act(async () => {
      await pendingComplete?.();
    });
    await act(async () => {
      await sendPromise;
    });
  });

  it('accumulates reasoning stream events onto assistant thinking text', async () => {
    streamEvents = [
      { type: 'phase', phase: 'analyzing' },
      { type: 'reasoning_start' },
      { type: 'reasoning_delta', reasoning: 'Check' },
      { type: 'reasoning_delta', reasoning: ' ' },
      { type: 'reasoning_delta', reasoning: 'totals.\n' },
      { type: 'reasoning_delta', reasoning: 'Validate confidence bounds.' },
      { type: 'phase', phase: 'finalizing' },
    ];

    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        autoConnect: false,
      })
    );

    await act(async () => {
      await result.current.sendMessage('Summarize the tasks');
    });

    const assistant = result.current.messages.find((m) => m.role === 'assistant');
    expect(assistant).toBeTruthy();
    expect(assistant?.thinking).toContain('Check totals.');
    expect(assistant?.thinking).toContain('\n');
    expect(assistant?.thinking).toContain('Validate confidence bounds.');
  });

  it('preserves streamed chat content when artifact lane fails', async () => {
    streamEvents = [
      { type: 'content', content: 'Stance: clear to close with minor pending reconciliations.' },
      {
        type: 'artifact_error',
        error: 'Missing required text/html artifact output.',
        error_code: 'artifact_contract_violation',
        trace_id: 'trace-123',
      },
      {
        type: 'error',
        error: 'Artifact generation failed: streamed model output did not contain a valid text/html artifact.',
        error_code: 'artifact_contract_violation',
        trace_id: 'trace-123',
      },
    ];

    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        autoConnect: false,
      })
    );

    await act(async () => {
      await result.current.sendMessage('visualise and report');
    });

    const assistant = result.current.messages.find((m) => m.role === 'assistant');
    expect(assistant).toBeTruthy();
    expect(assistant?.content).toContain('Stance: clear to close');
    expect(assistant?.content).toContain('Error: Artifact generation failed');
    expect(assistant?.status).toBe('error');
    expect(assistant?.traceId).toBe('trace-123');
    expect(result.current.error).toContain('Artifact generation failed');
  });

  it('keeps newline-rich chunk when provider sends equivalent whitespace variants', async () => {
    streamEvents = [
      { type: 'content', content: '| Metric | Value | | --- | --- |' },
      { type: 'content', content: '| Metric | Value |\n| --- | --- |' },
      { type: 'content', content: '\n| Total Exposure | £267.11 |' },
    ];

    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        autoConnect: false,
      })
    );

    await act(async () => {
      await result.current.sendMessage('summarise as table');
    });

    const assistant = result.current.messages.find((m) => m.role === 'assistant');
    expect(assistant).toBeTruthy();
    expect(assistant?.content).toContain('| Metric | Value |\n| --- | --- |');
    expect(assistant?.content).toContain('| Total Exposure | £267.11 |');
  });

  it('does not hardcode finance artifact contract in the browser for chart asks', async () => {
    streamEvents = [{ type: 'content', content: 'Working on the finance artifact.' }];

    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        transport: 'finance',
        autoConnect: false,
      })
    );

    await act(async () => {
      await result.current.sendMessage(
        'Show me a revenue trend chart and dashboard',
        [
          {
            id: 'task-1',
            type: 'task',
            name: 'Review Supabase invoice',
            content: JSON.stringify({ id: 'task-1', summary: 'Review Supabase invoice mismatch', status: 'pending' }),
          },
        ],
        { attachmentsMode: 'pinned' }
      );
    });

    expect(capturedRequests.length).toBe(1);
    expect(capturedRequests[0]?.context?.artifact_type).toBeUndefined();
    expect(capturedRequests[0]?.context?.visualization_required).toBeUndefined();
    expect(capturedRequests[0]?.context?.output_style).toBeUndefined();
  });
});
