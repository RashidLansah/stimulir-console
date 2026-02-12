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
import { simpleChatApi } from './agent-chat';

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
});

