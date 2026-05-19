import { describe, expect, it, vi } from 'vitest';

vi.mock('./client', () => {
  return {
    default: {
      post: vi.fn(async (url: string) => ({ data: { success: true, content: url } })),
      get: vi.fn(),
      put: vi.fn(),
      delete: vi.fn(),
    },
  };
});

// supabase is not used by simpleChatApi.chat (non-streaming) but is imported by module;
// mock it to avoid side effects.
vi.mock('../supabase', () => {
  return {
    supabase: {
      auth: {
        getSession: vi.fn(async () => ({ data: { session: null } })),
      },
    },
  };
});

import apiClient from './client';
import { formatStrictErrorPayload, simpleChatApi } from './agent-chat';

describe('simpleChatApi routing', () => {
  it('routes engineering_ops to /api/v1/engineering-chat', async () => {
    await simpleChatApi.chat({
      messages: [{ role: 'user', content: 'hi' }],
      mode: 'chat',
      context: { domain: 'engineering_ops' },
    });
    expect(apiClient.post).toHaveBeenCalled();
    const url = (apiClient.post as any).mock.calls[0][0] as string;
    expect(url).toContain('/api/v1/engineering-chat/chat');
  });

  it('routes finance_ops to /api/v1/finance-chat', async () => {
    await simpleChatApi.chat({
      messages: [{ role: 'user', content: 'hi' }],
      mode: 'chat',
      context: { domain: 'finance_ops' },
    });
    const url = (apiClient.post as any).mock.calls[(apiClient.post as any).mock.calls.length - 1][0] as string;
    expect(url).toContain('/api/v1/finance-chat/chat');
  });

  it('formats nested stream error payloads', () => {
    const rendered = formatStrictErrorPayload({
      type: 'error',
      data: {
        error: 'Workspace coding runtime unavailable: provider request failed',
        error_code: 'coding_runtime_unavailable',
        trace_id: 'trace-123',
        quality_failures: ['missing_evidence'],
      },
    });

    expect(rendered).toContain('Workspace coding runtime unavailable: provider request failed');
    expect(rendered).toContain('code: coding_runtime_unavailable');
    expect(rendered).toContain('trace: trace-123');
    expect(rendered).toContain('quality: missing_evidence');
  });

  it('streams code runtime item.delta payloads as assistant chunks', async () => {
    const encoder = new TextEncoder();
    const frames = [
      'data: {"type":"runtime_selected","runtime_lane":"code-runtime","runtime_label":"code-runtime"}\n\n',
      'data: {"type":"item.delta","data":{"item_id":"assistant","delta":"Inspecting the repo now."}}\n\n',
      'data: {"type":"done"}\n\n',
    ];
    const read = vi
      .fn()
      .mockResolvedValueOnce({ done: false, value: encoder.encode(frames[0]) })
      .mockResolvedValueOnce({ done: false, value: encoder.encode(frames[1]) })
      .mockResolvedValueOnce({ done: false, value: encoder.encode(frames[2]) })
      .mockResolvedValueOnce({ done: true, value: undefined });
    const fetchMock = vi.fn(async () => ({
      ok: true,
      body: {
        getReader: () => ({ read }),
      },
    }));
    vi.stubGlobal('fetch', fetchMock as unknown as typeof fetch);

    const chunks: string[] = [];
    const events: Array<Record<string, any>> = [];
    const done = vi.fn();
    const error = vi.fn();

    await simpleChatApi.chatStream(
      {
        messages: [{ role: 'user', content: 'Inspect the repo' }],
        mode: 'chat',
        context: { domain: 'engineering_ops' },
      },
      (content) => chunks.push(content),
      done,
      error,
      (event) => events.push(event),
    );

    expect(chunks).toEqual(['Inspecting the repo now.']);
    expect(events.some((event) => event.type === 'item.delta')).toBe(true);
    expect(done).toHaveBeenCalled();
    expect(error).not.toHaveBeenCalled();
  });

  it('routes content_type reasoning item.delta payloads away from assistant chunks', async () => {
    const encoder = new TextEncoder();
    const frames = [
      'data: {"type":"item.delta","data":{"item_id":"assistant","content_type":"reasoning","delta":"Private plan should stay hidden."}}\n\n',
      'data: {"type":"item.delta","data":{"item_id":"assistant","delta":"Visible answer."}}\n\n',
      'data: {"type":"done"}\n\n',
    ];
    const read = vi
      .fn()
      .mockResolvedValueOnce({ done: false, value: encoder.encode(frames[0]) })
      .mockResolvedValueOnce({ done: false, value: encoder.encode(frames[1]) })
      .mockResolvedValueOnce({ done: false, value: encoder.encode(frames[2]) })
      .mockResolvedValueOnce({ done: true, value: undefined });
    const fetchMock = vi.fn(async () => ({
      ok: true,
      body: {
        getReader: () => ({ read }),
      },
    }));
    vi.stubGlobal('fetch', fetchMock as unknown as typeof fetch);

    const chunks: string[] = [];
    const events: Array<Record<string, any>> = [];
    const done = vi.fn();
    const error = vi.fn();

    await simpleChatApi.chatStream(
      {
        messages: [{ role: 'user', content: 'Inspect the repo' }],
        mode: 'chat',
        context: { domain: 'engineering_ops' },
      },
      (content) => chunks.push(content),
      done,
      error,
      (event) => events.push(event),
    );

    expect(chunks).toEqual(['Visible answer.']);
    expect(events).toContainEqual({ type: 'reasoning_delta', reasoning: 'Private plan should stay hidden.' });
    expect(done).toHaveBeenCalled();
    expect(error).not.toHaveBeenCalled();
  });
});
