import { describe, expect, it, vi, beforeEach } from 'vitest';
import { renderHook, act } from '@testing-library/react';

let capturedRequests: any[] = [];
let streamMode: 'immediate' | 'manual' = 'immediate';
let pendingComplete: (() => Promise<void>) | null = null;

vi.mock('../api/agent-chat', async () => {
  const actual = await vi.importActual<any>('../api/agent-chat');
  return {
    ...actual,
    simpleChatApi: {
      ...actual.simpleChatApi,
      chatStream: vi.fn(async (request: any, _onChunk: any, onDone: any) => {
        capturedRequests.push(request);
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

import { useAgentChat } from './useAgentChat';

describe('useAgentChat pinned attachments', () => {
  beforeEach(() => {
    capturedRequests = [];
    streamMode = 'immediate';
    pendingComplete = null;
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
});
