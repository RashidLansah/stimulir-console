import { describe, expect, it, vi, beforeEach } from 'vitest';
import { renderHook, act, waitFor } from '@testing-library/react';

let capturedRequests: any[] = [];
let streamMode: 'immediate' | 'manual' = 'immediate';
let pendingComplete: (() => Promise<void>) | null = null;
let streamEvents: Array<Record<string, any>> = [];
let persistedSessionResponse: any = null;
let createdChatStreams: any[] = [];
let streamConnectCount = 0;
let batchInvocationStatusRequests: string[][] = [];
let batchInvocationStatusResponse: any = { invocations: [] };

vi.mock('../api/agent-chat', async () => {
  const actual = await vi.importActual<any>('../api/agent-chat');
  return {
    ...actual,
    chatSessionsApi: {
      ...actual.chatSessionsApi,
      getByKey: vi.fn(async () => {
        if (!persistedSessionResponse) {
          throw new Error('not found');
        }
        return persistedSessionResponse;
      }),
    },
    simpleChatApi: {
      ...actual.simpleChatApi,
      chatStream: vi.fn(async (request: any, onChunk: any, onDone: any, onError: any, onEvent: any) => {
        capturedRequests.push(request);
        for (const event of streamEvents) {
          const eventText =
            typeof event.content === 'string'
              ? event.content
              : typeof event.delta === 'string'
                ? event.delta
                : typeof event.data?.content === 'string'
                  ? event.data.content
                  : typeof event.data?.delta === 'string'
                    ? event.data.delta
                    : '';
          if (
            (event.type === 'content' || event.type === 'message_delta' || event.type === 'item.delta') &&
            eventText
          ) {
            onChunk(eventText);
            onEvent?.(event);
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
    createChatStream: vi.fn((options: any) => {
      createdChatStreams.push(options);
      return {
        connect: vi.fn(() => {
          streamConnectCount += 1;
        }),
        disconnect: vi.fn(),
      };
    }),
  };
});

vi.mock('../api/capabilities', async () => {
  const actual = await vi.importActual<any>('../api/capabilities');
  return {
    ...actual,
    capabilitiesApi: {
      ...actual.capabilitiesApi,
      getSessionCards: vi.fn(async () => ({ records: [] })),
      batchInvocationStatus: vi.fn(async (invocationIds: string[]) => {
        batchInvocationStatusRequests.push(invocationIds);
        return batchInvocationStatusResponse;
      }),
    },
  };
});

import {
  extractExtAppCardsFromSessionRecords,
  mergeLocalRichParts,
  parseStoredArray,
  restorePersistentExtAppCards,
  useAgentChat,
} from './useAgentChat';

describe('useAgentChat pinned attachments', () => {
  beforeEach(() => {
    capturedRequests = [];
    streamMode = 'immediate';
    pendingComplete = null;
    streamEvents = [];
    persistedSessionResponse = null;
    createdChatStreams = [];
    streamConnectCount = 0;
    batchInvocationStatusRequests = [];
    batchInvocationStatusResponse = { invocations: [] };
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

  it('derives engineering sandbox runtime context from an attached developer worker pin', async () => {
    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        transport: 'engineering',
        autoConnect: false,
      })
    );

    await act(async () => {
      await result.current.createSession('chat', {
        topicId: 'eng-topic-1',
        metadata: {
          domain: 'engineering_ops',
          sandboxEnabled: false,
          sandboxMode: 'off',
        },
      });
    });

    await act(async () => {
      await result.current.sendMessage(
        'inspect the repo and fix the bug',
        [
          {
            id: 'tool:developer-worker',
            type: 'developer_worker',
            name: 'Developer Worker',
            content: JSON.stringify({
              tool: 'developer_worker',
              executionTarget: 'local_project',
              permissionProfile: 'full',
              workspacePath: '/Users/test/workspace/repo',
              clientPlatform: 'desktop',
            }),
          },
        ],
        { attachmentsMode: 'pinned' }
      );
    });

    expect(capturedRequests.length).toBe(1);
    expect(capturedRequests[0].context.domain).toBe('engineering_ops');
    expect(capturedRequests[0].context.sandbox_enabled).toBe(true);
    expect(capturedRequests[0].context.sandbox_mode).toBe('auto');
    expect(capturedRequests[0].context.sandbox_execution_target).toBe('local_project');
    expect(capturedRequests[0].context.sandbox_permission_profile).toBe('full');
    expect(capturedRequests[0].context.sandbox_workspace_path).toBe('/Users/test/workspace/repo');
  });

  it('marks engineering month workspace sessions as code-runtime workspace turns', async () => {
    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        transport: 'engineering',
        autoConnect: false,
      })
    );

    await act(async () => {
      await result.current.createSession('chat', {
        topicId: 'workspace:engineering_ops:bp-1:2026-04',
        metadata: {
          domain: 'engineering_ops',
          threadType: 'month_workspace',
          operationType: 'engineering_delivery',
          monthKey: '2026-04',
        },
      });
    });

    await act(async () => {
      await result.current.sendMessage('List the engineering integrations connected for this workspace');
    });

    expect(capturedRequests.length).toBe(1);
    expect(capturedRequests[0].context.domain).toBe('engineering_ops');
    expect(capturedRequests[0].context.thread_type).toBe('month_workspace');
    expect(capturedRequests[0].context.chat_mode).toBe('workspace');
    expect(capturedRequests[0].context.thread).toBe('workspace');
  });

  it('forces workspace code-runtime context from a cloud developer worker pin in finance', async () => {
    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        transport: 'finance',
        autoConnect: false,
      })
    );

    await act(async () => {
      await result.current.createSession('chat', {
        topicId: 'fin-topic-1',
        metadata: {
          domain: 'finance_ops',
          sandboxEnabled: false,
          sandboxMode: 'off',
        },
      });
    });

    await act(async () => {
      await result.current.sendMessage(
        'analyse this close report in the runtime and finish the task',
        [
          {
            id: 'tool:developer-worker',
            type: 'developer_worker',
            name: 'Developer Worker',
            content: JSON.stringify({
              tool: 'developer_worker',
              executionTarget: 'cloud',
              permissionProfile: 'default',
              workspacePath: '/workspace/acme-finance',
              clientPlatform: 'desktop',
            }),
          },
        ],
        { attachmentsMode: 'pinned' }
      );
    });

    expect(capturedRequests.length).toBe(1);
    expect(capturedRequests[0].context.domain).toBe('finance_ops');
    expect(capturedRequests[0].context.chat_mode).toBe('workspace');
    expect(capturedRequests[0].context.permission_mode).toBe('default');
    expect(capturedRequests[0].context.sandbox_enabled).toBe(true);
    expect(capturedRequests[0].context.sandbox_mode).toBe('auto');
    expect(capturedRequests[0].context.sandbox_execution_target).toBe('cloud');
    expect(capturedRequests[0].context.sandbox_permission_profile).toBe('default');
    expect(capturedRequests[0].context.sandbox_workspace_path).toBe('/workspace/acme-finance');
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

  it('does not create a fake reasoning state before the first stream event', async () => {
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
    expect(inFlightAssistant?.activity).toBeUndefined();
    expect(inFlightAssistant?.activityStartedAt).toBeUndefined();
    expect(inFlightAssistant?.thinkingStartedAt).toBeUndefined();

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

  it('keeps the canonical reasoning lane after reasoning completes', async () => {
    streamEvents = [
      { type: 'reasoning_delta', reasoning: 'Private plan stays in the reasoning lane.' },
      { type: 'reasoning_done' },
      { type: 'item.delta', data: { delta: 'Visible response text.' } },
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
    expect(assistant?.content).toContain('Visible response text.');
    expect(assistant?.content).not.toContain('Private plan');
    const reasoningPart = assistant?.contentParts?.find((part: any) => part.type === 'reasoning') as any;
    expect(reasoningPart).toBeTruthy();
    expect(reasoningPart?.streaming).toBe(false);
    expect(reasoningPart?.text).toContain('Private plan stays in the reasoning lane.');
  });

  it('does not create a visible reasoning timer when reasoning_start has no deltas', async () => {
    streamEvents = [
      { type: 'phase', phase: 'reasoning' },
      { type: 'reasoning_start' },
      { type: 'item.delta', data: { delta: 'Working through the repository now.' } },
    ];

    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        transport: 'engineering',
        autoConnect: false,
      })
    );

    await act(async () => {
      await result.current.sendMessage('Inspect the repo');
    });

    const assistant = result.current.messages.find((m) => m.role === 'assistant');
    expect(assistant?.thinking).toBeUndefined();
    expect(assistant?.thinkingStartedAt).toBeUndefined();
    expect(assistant?.content).toContain('Working through the repository now.');
  });

  it('strips inline think markup from visible streamed content', async () => {
    streamEvents = [
      {
        type: 'item.delta',
        data: {
          delta: 'Let me verify the branch. <think>I should inspect git history first.</think> The branch is ready.',
        },
      },
    ];

    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        transport: 'engineering',
        autoConnect: false,
      })
    );

    await act(async () => {
      await result.current.sendMessage('create a draft pr');
    });

    const assistant = result.current.messages.find((m) => m.role === 'assistant');
    expect(assistant?.content).toContain('Let me verify the branch.');
    expect(assistant?.content).toContain('The branch is ready.');
    expect(assistant?.content).not.toContain('<think>');
    expect(assistant?.content).not.toContain('inspect git history');
  });

  it('hydrates tool call and status parts from nested code-runtime event payloads', async () => {
    streamEvents = [
      { type: 'phase', phase: 'analyzing' },
      {
        type: 'tool_call_start',
        data: {
          tool_call_id: 'functions.grep_search:0',
          tool_name: 'grep_search',
          arguments: { pattern: 'chat pipeline' },
        },
      },
      {
        type: 'status_update',
        data: {
          label: 'Using Tool',
          detail: 'Running grep_search',
          phase: 'running',
          status_family: 'analysis',
        },
      },
      {
        type: 'tool_call_result',
        data: {
          tool_call_id: 'functions.grep_search:0',
          tool_name: 'grep_search',
          result: { matches: ['frontend/desktop/src/lib/hooks/useAgentChat.ts'] },
        },
      },
      { type: 'item.delta', data: { delta: 'The main files are in the desktop chat pipeline.' } },
    ];

    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        transport: 'engineering',
        autoConnect: false,
      })
    );

    await act(async () => {
      await result.current.sendMessage('Read the Context Studio chat pipeline and identify the root cause by file.');
    });

    const assistant = result.current.messages.find((m) => m.role === 'assistant');
    expect(assistant?.toolCalls?.[0]?.id).toBe('functions.grep_search:0');
    expect(assistant?.contentParts?.some((part: any) => part.type === 'tool_call' && part.toolCallId === 'functions.grep_search:0')).toBe(true);
    expect(assistant?.contentParts?.some((part: any) => part.type === 'status' && part.label === 'Using Tool')).toBe(true);
    const statusPart = assistant?.contentParts?.find((part: any) => part.type === 'status') as any;
    expect(statusPart?.phase).toBe('running');
    expect(statusPart?.statusFamily).toBe('analysis');
    const analysisPart = assistant?.contentParts?.find((part: any) => part.type === 'analysis') as any;
    expect(analysisPart?.text).toContain('Understanding the request and gathering relevant context.');
    expect(analysisPart?.text).toContain('Searching the repo for "chat pipeline".');
    expect(analysisPart?.text).toContain('Running grep_search.');
    expect(typeof assistant?.thinkingDurationMs).toBe('number');
  });

  it('replaces retrieving data with the matched skill during preflight', async () => {
    streamMode = 'manual';
    streamEvents = [
      { type: 'phase', phase: 'analyzing' },
      { type: 'skill_matched', skill_name: 'Finance Close Tracker', output_format: 'inline_widget' },
    ];

    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        transport: 'finance',
        autoConnect: false,
      })
    );

    let sendPromise!: Promise<void>;
    act(() => {
      sendPromise = result.current.sendMessage('What is the status of my tasks this month?');
    });

    await waitFor(() => {
      expect(pendingComplete).not.toBeNull();
    });

    const inFlightAssistant = result.current.messages.find(
      (m) => m.role === 'assistant' && m.status === 'streaming'
    );
    expect(inFlightAssistant?.skillName).toBe('Finance Close Tracker');
    expect(inFlightAssistant?.activity).toBe('Finance Close Tracker');
    expect(inFlightAssistant?.streamEvents?.some((event) =>
      event.kind === 'skill' &&
      event.label === 'Finance Close Tracker' &&
      event.status === 'active'
    )).toBe(true);

    await act(async () => {
      await pendingComplete?.();
    });
    await act(async () => {
      await sendPromise;
    });
  });

  it('keeps matched skill visible without blocking later phase activity updates', async () => {
    streamMode = 'manual';
    streamEvents = [
      { type: 'phase', phase: 'analyzing' },
      { type: 'skill_matched', skill_name: 'Finance Close Tracker', output_format: 'inline_widget' },
      { type: 'phase', phase: 'writing' },
      { type: 'content', content: 'Your close status is loading.' },
      { type: 'phase', phase: 'finalizing' },
    ];

    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        transport: 'finance',
        autoConnect: false,
      })
    );

    let sendPromise!: Promise<void>;
    act(() => {
      sendPromise = result.current.sendMessage('What is the status of my tasks this month?');
    });

    await waitFor(() => {
      expect(pendingComplete).not.toBeNull();
    });

    const inFlightAssistant = result.current.messages.find(
      (m) => m.role === 'assistant' && m.status === 'streaming'
    );
    expect(inFlightAssistant?.skillName).toBe('Finance Close Tracker');
    expect(inFlightAssistant?.activity).toBe('Finalizing');
    expect(inFlightAssistant?.streamEvents?.some((event) =>
      event.kind === 'phase' &&
      event.label === 'Finalizing' &&
      event.status === 'active'
    )).toBe(true);

    await act(async () => {
      await pendingComplete?.();
    });
    await act(async () => {
      await sendPromise;
    });
  });

  it('stores the selected runtime lane on the assistant message', async () => {
    streamEvents = [
      { type: 'runtime_selected', runtime_lane: 'code-runtime', runtime_label: 'code-runtime' },
      { type: 'content', content: 'Inspecting the repo now.' },
    ];

    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        transport: 'engineering',
        autoConnect: false,
      })
    );

    await act(async () => {
      await result.current.sendMessage('Read the Context Studio chat pipeline');
    });

    const assistant = result.current.messages.find((m) => m.role === 'assistant');
    expect(assistant?.runtimeLane).toBe('code-runtime');
    expect(assistant?.runtimeLabel).toBe('code-runtime');
  });

  it('carries forward runtime checkpoint and active skill on continuation prompts', async () => {
    streamEvents = [
      { type: 'runtime_selected', runtime_lane: 'code-runtime', runtime_label: 'code-runtime' },
      {
        type: 'runtime_checkpoint',
        checkpoint: {
          status: 'awaiting_input',
          runtimeLane: 'code-runtime',
          runtimeLabel: 'code-runtime',
          runtimeSessionId: 'engineering:workspace:repo:tosi-n--smart-form:schema:wsrepo-v2',
          repo_root: '/workspace/bp123/smart-form',
          requestId: 'req-123',
        },
      },
      {
        type: 'skill_matched',
        skill_id: 'repo_orienter',
        skill_name: 'Repo Orienter',
        skill_version: '1.2.0',
      },
      { type: 'content', content: 'I need one more piece of input before continuing.' },
    ];

    const developerWorkerAttachment = {
      id: 'developer-worker',
      type: 'developer_worker' as const,
      name: 'Developer Worker',
      content: JSON.stringify({
        tool: 'developer_worker',
        executionTarget: 'cloud',
        permissionProfile: 'default',
        workspacePath: '/workspace',
        clientPlatform: 'desktop',
      }),
    };

    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        transport: 'engineering',
        autoConnect: false,
      })
    );

    await act(async () => {
      await result.current.sendMessage('Inspect the repo', [developerWorkerAttachment]);
    });

    await act(async () => {
      await result.current.sendMessage('continue');
    });

    expect(capturedRequests).toHaveLength(2);
    expect(capturedRequests[1].context.chat_mode).toBe('workspace');
    expect(capturedRequests[1].context.resume_runtime_session_id).toBe(
      'engineering:workspace:repo:tosi-n--smart-form:schema:wsrepo-v2',
    );
    expect(capturedRequests[1].context.resume_runtime_checkpoint.requestId).toBe('req-123');
    expect(capturedRequests[1].context._active_skill).toMatchObject({
      skill_id: 'repo_orienter',
      skill_name: 'Repo Orienter',
      skill_version: '1.2.0',
    });
  });

  it('keeps streamed prose visible when contentParts already contain reasoning metadata', async () => {
    streamEvents = [
      { type: 'runtime_selected', runtime_lane: 'code-runtime', runtime_label: 'code-runtime' },
      { type: 'reasoning_start' },
      { type: 'item.delta', data: { item_id: 'assistant', delta: 'Inspecting the repo now.' } },
      { type: 'reasoning_done' },
    ];

    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        transport: 'engineering',
        autoConnect: false,
      })
    );

    await act(async () => {
      await result.current.sendMessage('Read the Context Studio chat pipeline');
    });

    const assistant = result.current.messages.find((m) => m.role === 'assistant');
    expect(assistant?.content).toContain('Inspecting the repo now.');
    expect(assistant?.contentParts?.some((part: any) => part.type === 'text' && part.text.includes('Inspecting the repo now.'))).toBe(true);
    expect(assistant?.contentParts?.some((part: any) => part.type === 'reasoning')).toBe(false);
  });

  it('replaces synthetic analysis with real reasoning when reasoning tokens arrive', async () => {
    streamEvents = [
      { type: 'phase', phase: 'analyzing' },
      {
        type: 'tool_call_start',
        data: {
          tool_call_id: 'functions.grep_search:0',
          tool_name: 'grep_search',
          arguments: { pattern: 'runtime health' },
        },
      },
      { type: 'reasoning_delta', reasoning: 'I should inspect the desktop chat types first.' },
      { type: 'item.delta', data: { delta: 'The likely files live in desktop chat rendering.' } },
    ];

    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        transport: 'engineering',
        autoConnect: false,
      })
    );

    await act(async () => {
      await result.current.sendMessage('Find the files for the Code Runtime health indicator.');
    });

    const assistant = result.current.messages.find((m) => m.role === 'assistant');
    expect(assistant?.contentParts?.some((part: any) => part.type === 'analysis')).toBe(false);
    const reasoningPart = assistant?.contentParts?.find((part: any) => part.type === 'reasoning') as any;
    expect(reasoningPart?.text).toContain('inspect the desktop chat types first');
  });

  it('restores ext-app cards from persisted message tool outputs when the card cache is empty', async () => {
    const sessionId = 'local-ext-app-session';
    const messages = [
      {
        id: 'user-1',
        sessionId,
        role: 'user',
        content: 'Give me an engineering overview',
        status: 'complete',
        createdAt: '2026-04-02T18:00:00.000Z',
      },
      {
        id: 'assistant-1',
        sessionId,
        role: 'assistant',
        content: 'Connect GitHub to continue.',
        status: 'complete',
        createdAt: '2026-04-02T18:00:05.000Z',
        toolCalls: [
          {
            id: 'tool-1',
            name: 'list_pull_requests',
            arguments: { status: 'open' },
            status: 'completed',
            output: {
              _invocationId: 'inv-1',
              _extAppCards: [
                {
                  cardId: 'integration:github_mcp:inv-1',
                  type: 'integration_connect',
                  status: 'awaiting_external',
                  title: 'Connect GitHub',
                  payload: {
                    provider: 'github_mcp',
                    authUrl: 'https://example.test/oauth',
                    businessProfileId: 'bp-123',
                  },
                },
              ],
            },
          },
        ],
      },
    ] as any;

    const restored = restorePersistentExtAppCards(sessionId, messages, {
      domain: 'engineering_ops',
      businessProfileId: 'bp-123',
    });

    expect(restored).toHaveLength(1);
    expect(restored[0].type).toBe('integration_connect');
    expect(restored[0].invocationId).toBe('inv-1');
    expect(restored[0].scope?.opsDomain).toBe('engineering_ops');
    expect(restored[0].scope?.businessProfileId).toBe('bp-123');
  });

  it('binds streamed ext-app cards to the active chat session scope', async () => {
    streamEvents = [
      {
        type: 'tool_call_result',
        tool_call_id: 'tool-1',
        tool_name: 'get_business_profile_confirmation_card',
        result: {
          _invocationId: 'inv-1',
          _extAppCards: [
            {
              cardId: 'business-profile:bp-123',
              type: 'business_profile_confirm',
              status: 'active',
              title: 'Confirm business profile',
              payload: {
                profileId: 'bp-123',
              },
            },
          ],
        },
      },
    ];

    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        transport: 'engineering',
        autoConnect: false,
      })
    );

    await act(async () => {
      await result.current.createSession('chat', {
        metadata: {
          domain: 'engineering_ops',
          businessProfileId: 'bp-123',
        },
      } as any);
    });

    const activeSessionId = result.current.session?.id;
    expect(activeSessionId).toBeTruthy();

    await act(async () => {
      await result.current.sendMessage('Confirm the profile');
    });

    expect(result.current.extAppCards).toHaveLength(1);
    expect(result.current.extAppCards[0].invocationId).toBe('inv-1');
    expect(result.current.extAppCards[0].scope?.sessionId).toBe(activeSessionId);
    expect(result.current.extAppCards[0].scope?.businessProfileId).toBe('bp-123');
  });

  it('restores latest ext-app cards from persisted session records', () => {
    const restored = extractExtAppCardsFromSessionRecords(
      'local-ext-app-session',
      [
        {
          invocationId: 'inv-2',
          capabilityKey: 'list_linear_issues',
          status: 'completed',
          createdAt: '2026-04-02T18:01:00.000Z',
          cards: [
            {
              cardId: 'integration:linear_mcp:inv-2',
              type: 'integration_connect',
              status: 'complete',
              title: 'Connect Linear',
              payload: {
                provider: 'linear_mcp',
                businessProfileId: 'bp-123',
                connectionId: 'conn-123',
              },
            },
          ],
        },
      ] as any,
      {
        domain: 'engineering_ops',
        businessProfileId: 'bp-123',
      },
    );

    expect(restored).toHaveLength(1);
    expect(restored[0].status).toBe('complete');
    expect(restored[0].payload.connectionId).toBe('conn-123');
    expect(restored[0].scope?.opsDomain).toBe('engineering_ops');
  });

  it('polls queued non-growth ext-app invocation cards and merges completion updates', async () => {
    batchInvocationStatusResponse = {
      invocations: [
        {
          invocationId: 'inv-finance-model-1',
          status: 'completed',
          capabilityKey: 'generate_financial_model_workbook',
          updatedAt: '2026-05-01T09:00:00.000Z',
          cards: [
            {
              cardId: 'financial-model-workbook:inv-finance-model-1',
              type: 'worker_dispatch_progress',
              status: 'complete',
              title: 'Financial model workbook ready',
              payload: {
                capability: 'generate_financial_model_workbook',
                workerType: 'Financial Model Workbook',
                taskId: 'inv-finance-model-1',
                phase: 'completed',
                statusText: 'Complete',
                artifactPayload: {
                  identifier: 'financial-model-inv-finance-model-1',
                  title: 'Financial model workbook',
                  type: 'application/vnd.stimulir.workbook+json',
                  content: '{"model":{"sheets":[]}}',
                },
              },
            },
          ],
        },
      ],
    };

    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        transport: 'finance',
        autoConnect: false,
      })
    );

    await act(async () => {
      await result.current.createSession('chat', {
        metadata: {
          domain: 'finance_ops',
          businessProfileId: 'bp-finance',
        },
      } as any);
    });

    await act(async () => {
      result.current.setExtAppCards([
        {
          invocationId: 'inv-finance-model-1',
          scope: {
            businessProfileId: 'bp-finance',
            opsDomain: 'finance_ops',
            mode: 'chat',
          },
          cardId: 'financial-model-workbook:inv-finance-model-1',
          type: 'worker_dispatch_progress',
          status: 'in_progress',
          title: 'Financial model workbook queued',
          payload: {
            capability: 'generate_financial_model_workbook',
            workerType: 'Financial Model Workbook',
            taskId: 'inv-finance-model-1',
            phase: 'queued',
          },
        },
      ] as any);
    });

    await waitFor(() => {
      expect(batchInvocationStatusRequests).toContainEqual(['inv-finance-model-1']);
    });
    await waitFor(() => {
      expect(result.current.extAppCards[0].status).toBe('complete');
      expect(result.current.extAppCards[0].payload.artifactPayload).toEqual(
        expect.objectContaining({ type: 'application/vnd.stimulir.workbook+json' })
      );
    });
  });

  it('rehydrates a local simple-mode session from backend traces when available', async () => {
    const sessionId = 'local-restore-1';
    localStorage.setItem(
      // Namespace resolves to "anon" without an auth session in tests.
      'stimulir_chat_sessions:anon',
      JSON.stringify([
        {
          id: sessionId,
          mode: 'chat',
          title: 'Local session',
          createdAt: '2026-04-03T09:00:00.000Z',
          updatedAt: '2026-04-03T09:00:00.000Z',
          messageCount: 2,
          metadata: {
            domain: 'engineering_ops',
            summary: 'Local summary',
          },
        },
      ]),
    );
    localStorage.setItem(
      `stimulir_chat_messages:anon:${sessionId}`,
      JSON.stringify([
        {
          id: 'user-1',
          sessionId,
          role: 'user',
          content: 'Read the pipeline',
          status: 'complete',
          createdAt: '2026-04-03T09:00:00.000Z',
        },
        {
          id: 'assistant-1',
          sessionId,
          role: 'assistant',
          content: 'Local cached answer',
          status: 'complete',
          createdAt: '2026-04-03T09:00:01.000Z',
        },
      ]),
    );

    persistedSessionResponse = {
      id: sessionId,
      mode: 'chat',
      status: 'closed',
      title: 'Persisted session',
      createdAt: '2026-04-03T09:00:00.000Z',
      updatedAt: '2026-04-03T09:00:05.000Z',
      lastMessageAt: '2026-04-03T09:00:05.000Z',
      context: {
        metadata: {
          domain: 'engineering_ops',
          summary: 'Persisted backend summary',
        },
      },
      messages: [
        {
          id: 'user-1',
          sessionId,
          role: 'user',
          content: 'Read the pipeline',
          status: 'complete',
          createdAt: '2026-04-03T09:00:00.000Z',
        },
        {
          id: 'assistant-2',
          sessionId,
          role: 'assistant',
          content: 'Persisted backend answer',
          status: 'complete',
          runtimeLane: 'code-runtime',
          runtimeLabel: 'code-runtime',
          contentParts: [
            {
              type: 'text',
              text: 'Persisted backend answer',
              streaming: false,
            },
          ],
          createdAt: '2026-04-03T09:00:05.000Z',
        },
      ],
    };

    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        autoConnect: false,
        sessionId,
      }),
    );

    await waitFor(() => {
      expect(result.current.messages.at(-1)?.content).toBe('Persisted backend answer');
    });

    expect(result.current.session?.title).toBe('Persisted session');
    expect(result.current.messages.at(-1)?.runtimeLane).toBe('code-runtime');
  });

  it('does not reconnect a closed backend-restored session', async () => {
    const sessionId = 'closed-restore-1';
    persistedSessionResponse = {
      id: sessionId,
      mode: 'chat',
      status: 'closed',
      title: 'Closed session',
      createdAt: '2026-04-03T09:00:00.000Z',
      updatedAt: '2026-04-03T09:00:05.000Z',
      lastMessageAt: '2026-04-03T09:00:05.000Z',
      context: { metadata: { domain: 'finance_ops' } },
      messages: [
        {
          id: 'assistant-1',
          sessionId,
          role: 'assistant',
          content: 'Previous response was interrupted. Please retry.',
          status: 'error',
          createdAt: '2026-04-03T09:00:05.000Z',
        },
      ],
    };

    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        autoConnect: true,
        sessionId,
      }),
    );

    await waitFor(() => {
      expect(result.current.session?.status).toBe('closed');
    });

    expect(streamConnectCount).toBe(0);
    expect(createdChatStreams).toHaveLength(0);
  });

  it('preserves locally cached inline artifacts when backend rehydrate returns a poorer transcript', () => {
    const sessionId = 'local-artifact-restore-1';
    const localArtifactBlock = `<antArtifact identifier="month-close-report" type="text/markdown" title="Acme Corporation - March 2026 Month-End Close Report">\n# Month-End Close Status -- March 2026\n</antArtifact>`;

    const merged = mergeLocalRichParts(
      [
        {
          id: 'user-1',
          sessionId,
          role: 'user',
          content: 'Generate the month-end close report',
          status: 'complete',
          createdAt: '2026-04-03T09:00:00.000Z',
        },
        {
          id: 'assistant-1',
          sessionId,
          role: 'assistant',
          content: 'I generated the export for you.',
          status: 'complete',
          createdAt: '2026-04-03T09:00:01.000Z',
        },
      ] as any,
      [
        {
          id: 'user-1',
          sessionId,
          role: 'user',
          content: 'Generate the month-end close report',
          status: 'complete',
          createdAt: '2026-04-03T09:00:00.000Z',
        },
        {
          id: 'assistant-1',
          sessionId,
          role: 'assistant',
          content: `I generated the export for you.\n\n${localArtifactBlock}`,
          status: 'complete',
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
          createdAt: '2026-04-03T09:00:01.000Z',
        },
      ] as any,
    );

    const assistant = merged.find((message) => message.id === 'assistant-1');
    expect(assistant?.content).toContain('<antArtifact');
    expect(assistant?.content).toContain('Acme Corporation - March 2026 Month-End Close Report');
    expect(Array.isArray((assistant?.metadata as any)?.artifacts)).toBe(true);
  });

  it('preserves live structured stream events when durable hydration returns a poorer transcript', () => {
    const sessionId = 'stream-events-restore-1';
    const merged = mergeLocalRichParts(
      [
        {
          id: 'assistant-1',
          sessionId,
          role: 'assistant',
          content: '',
          status: 'streaming',
          metadata: { durableRunId: 'run-1' },
          createdAt: '2026-04-03T09:00:01.000Z',
        },
      ] as any,
      [
        {
          id: 'assistant-1',
          sessionId,
          role: 'assistant',
          content: '',
          status: 'streaming',
          metadata: { durableRunId: 'run-1' },
          streamEvents: [
            {
              id: 'skill:finance_task_status',
              kind: 'skill',
              label: 'Finance Task Status',
              status: 'active',
              startedAt: '2026-04-03T09:00:01.000Z',
            },
          ],
          createdAt: '2026-04-03T09:00:01.000Z',
        },
      ] as any,
    );

    expect(merged[0].streamEvents?.[0]?.label).toBe('Finance Task Status');
  });

  it('attaches separate ext-app card events to matching content-parts tool calls', async () => {
    streamEvents = [
      { type: 'content', content: 'Checking engineering state.' },
      { type: 'tool_call_start', tool_call_id: 'call-1', tool_name: 'list_pull_requests', arguments: { status: 'open' } },
      {
        type: 'ext_app_cards',
        tool_call_id: 'call-1',
        invocationId: 'inv-1',
        cards: [
          {
            cardId: 'integration:github_mcp:inv-1',
            type: 'integration_connect',
            status: 'awaiting_external',
            title: 'Connect GitHub',
            payload: { provider: 'github_mcp' },
          },
        ],
      },
    ];

    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        autoConnect: false,
      })
    );

    await act(async () => {
      await result.current.sendMessage('Give me an engineering overview');
    });

    const assistant = result.current.messages.find((m) => m.role === 'assistant');
    const toolPart = assistant?.contentParts?.find((part: any) => part.type === 'tool_call') as any;
    expect(toolPart).toBeTruthy();
    expect(toolPart.result?._invocationId).toBe('inv-1');
    expect(Array.isArray(toolPart.result?._extAppCards)).toBe(true);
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

  it('preserves visible prose when a final snapshot contains only artifact markup', async () => {
    const artifactBlock =
      '<antArtifact identifier="revenue-dashboard" title="Revenue Dashboard — April 2026" type="application/vnd.stimulir.finance+json">\n' +
      '{"type":"finance_dashboard","title":"Revenue Dashboard — April 2026"}\n' +
      '</antArtifact>';
    streamEvents = [
      { type: 'content', content: 'Here is the April revenue dashboard. Main driver: March invoices still dominate collections.' },
      {
        type: 'artifact_start',
        artifact: {
          identifier: 'revenue-dashboard',
          title: 'Revenue Dashboard — April 2026',
          type: 'application/vnd.stimulir.finance+json',
        },
      },
      { type: 'item.completed', content: artifactBlock },
    ];

    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        transport: 'finance',
        autoConnect: false,
      })
    );

    await act(async () => {
      await result.current.sendMessage('Build a revenue dashboard for this month.');
    });

    const assistant = result.current.messages.find((m) => m.role === 'assistant');
    const textPart = assistant?.contentParts?.find((part: any) => part.type === 'text') as any;
    expect(assistant?.content).toContain('Here is the April revenue dashboard.');
    expect(assistant?.content).toContain('<antArtifact identifier="revenue-dashboard"');
    expect((assistant?.content.match(/<antArtifact\b/g) || []).length).toBe(1);
    expect(textPart?.text).toContain('Here is the April revenue dashboard.');
    expect(textPart?.text).toContain('<antArtifact identifier="revenue-dashboard"');
  });

  it('preserves earlier streamed prose when the final artifact snapshot only includes the trailing lead-in', async () => {
    const artifactBlock =
      '<antArtifact identifier="revenue-dashboard" title="Revenue Dashboard — April 2026" type="application/vnd.stimulir.finance+json">\n' +
      '{"type":"finance_dashboard","title":"Revenue Dashboard — April 2026"}\n' +
      '</antArtifact>';
    streamEvents = [
      {
        type: 'content',
        content:
          "Looking at your data, I can see April's Stripe revenue is currently showing £0 billed while March remains the latest active month.",
      },
      {
        type: 'content',
        content: '\n\nLet me build the dashboard with what the data shows:',
      },
      {
        type: 'artifact_start',
        artifact: {
          identifier: 'revenue-dashboard',
          title: 'Revenue Dashboard — April 2026',
          type: 'application/vnd.stimulir.finance+json',
        },
      },
      {
        type: 'item.completed',
        content: `Let me build the dashboard with what the data shows:\n\n${artifactBlock}`,
      },
    ];

    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        transport: 'finance',
        autoConnect: false,
      })
    );

    await act(async () => {
      await result.current.sendMessage('Build a revenue dashboard for this month.');
    });

    const assistant = result.current.messages.find((m) => m.role === 'assistant');
    const textPart = assistant?.contentParts?.find((part: any) => part.type === 'text') as any;

    expect(assistant?.content).toContain("Looking at your data, I can see April's Stripe revenue");
    expect(assistant?.content).toContain('Let me build the dashboard with what the data shows:');
    expect(assistant?.content).toContain('<antArtifact identifier="revenue-dashboard"');
    expect((assistant?.content.match(/Let me build the dashboard with what the data shows:/g) || []).length).toBe(1);
    expect(textPart?.text).toContain("Looking at your data, I can see April's Stripe revenue");
    expect(textPart?.text).toContain('<antArtifact identifier="revenue-dashboard"');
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

  it('hides partial tool_intents JSON while keeping the visible preamble', async () => {
    streamEvents = [
      { type: 'content', content: 'Pulling the current engineering state.\n```json\n{"tool_intents": [' },
      { type: 'content', content: '{"tool":"list_pull_requests","args":{"status":"open"}}' },
      { type: 'content', content: ']}\n```' },
    ];

    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        autoConnect: false,
      })
    );

    await act(async () => {
      await result.current.sendMessage('Give me an engineering overview');
    });

    const assistant = result.current.messages.find((m) => m.role === 'assistant');
    expect(assistant).toBeTruthy();
    expect(assistant?.content).toContain('Pulling the current engineering state.');
    expect(assistant?.content).not.toContain('"tool_intents"');
    expect(assistant?.content).not.toContain('list_pull_requests');
  });

  it('hides orphaned send_via_email tool-intent tails from the visible draft preview', async () => {
    streamEvents = [
      {
        type: 'content',
        content:
          'Hi Arthur,\n\nJust following up on our onboarding thread.\n\nKind regards,\nTosin\n\n{"tool_intents":[{"tool":"send_via_email","args":{"to_email":"arthur@sortedtech.io","subject":"Follow-up","body":"Hi Arthur',
      },
      {
        type: 'content',
        content:
          '", "template_id": "client_deliverable", "sender_identity": "gmail"}}]}',
      },
    ];

    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        autoConnect: false,
      })
    );

    await act(async () => {
      await result.current.sendMessage('Send the follow-up email');
    });

    const assistant = result.current.messages.find((m) => m.role === 'assistant');
    expect(assistant).toBeTruthy();
    expect(assistant?.content).toContain('Hi Arthur,');
    expect(assistant?.content).toContain('Kind regards,\nTosin');
    expect(assistant?.content).not.toContain('template_id');
    expect(assistant?.content).not.toContain('sender_identity');
    expect(assistant?.content).not.toContain('client_deliverable');
  });

  it('hides malformed send_via_email tail values that leak without JSON keys', async () => {
    streamEvents = [
      {
        type: 'content',
        content:
          'Hi Alina, Hi Angie,\n\nGreat meeting you both last week.\n\nBest,\nTosin\n\nclient_deliverable gmail false Runware Outreach — First Email text/html',
      },
    ];

    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        autoConnect: false,
      })
    );

    await act(async () => {
      await result.current.sendMessage('send the email');
    });

    const assistant = result.current.messages.find((m) => m.role === 'assistant');
    expect(assistant).toBeTruthy();
    expect(assistant?.content).toContain('Hi Alina, Hi Angie,');
    expect(assistant?.content).toContain('Best,\nTosin');
    expect(assistant?.content).not.toContain('client_deliverable gmail false');
    expect(assistant?.content).not.toContain('Runware Outreach');
    expect(assistant?.content).not.toContain('text/html');
  });

  it('hides malformed send_via_email intent JSON blocks while preserving the widget flow', async () => {
    streamEvents = [
      {
        type: 'content',
        content:
          'json{"tol_intents":[{"tol":"send_via_email","args":{"to_email":"tosi-n@stimulir.com","subject":"Re: Stimulir Onboarding","body":"<p>Hi Tosin,</p><p>Thanks for the update.</p>","template_id":"brief_summary","sender_identity":"gmail"}}]}',
      },
      {
        type: 'tool_call_result',
        tool_name: 'send_via_email',
        tool_call_id: 'post_stream_send_via_email',
        result: {
          success: false,
          _invocationId: 'inv-email-1',
          _extAppCards: [
            {
              cardId: 'email-compose',
              type: 'pending_confirmation',
              title: 'Review email',
              payload: { message: 'Compose email' },
            },
          ],
        },
      },
      {
        type: 'ext_app_cards',
        capability: 'send_via_email',
        invocationId: 'inv-email-1',
        cards: [
          {
            cardId: 'email-compose',
            type: 'pending_confirmation',
            title: 'Review email',
            payload: { message: 'Compose email' },
          },
        ],
      },
    ];

    const { result } = renderHook(() =>
      useAgentChat({
        mode: 'chat',
        autoConnect: false,
      })
    );

    await act(async () => {
      await result.current.sendMessage('let us send it');
    });

    const assistant = result.current.messages.find((m) => m.role === 'assistant');
    expect(assistant).toBeTruthy();
    expect(assistant?.content ?? '').not.toContain('tol_intents');
    expect(assistant?.content ?? '').not.toContain('send_via_email');
    expect(assistant?.content ?? '').not.toContain('template_id');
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
