import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import type { ReactNode } from 'react';
import { ContextStudio } from './ContextStudio';
import { ToastProvider } from '@/components/ui/toaster';

vi.mock('@/lib/hooks/useAgentChat', () => ({
  useAgentChat: vi.fn(() => ({
    session: { id: 'sess-1' },
    messages: [],
    isLoading: false,
    isStreaming: false,
    error: null,
    sendMessage: vi.fn(),
    createSession: vi.fn(async () => ({ id: 'sess-1' })),
    loadSession: vi.fn(async () => ({})),
  })),
}));

vi.mock('@/lib/stores/context-studio-store', () => ({
  useContextStudioStore: vi.fn(() => ({
    mode: 'chat_only',
    splitRatio: 0.55,
    openArtifactId: '',
    pinnedTrayCollapsed: false,
    setSplitRatio: vi.fn(),
    setMode: vi.fn(),
    setPinnedTrayCollapsed: vi.fn(),
    upsertArtifact: vi.fn(),
    openArtifact: vi.fn(),
    closeArtifact: vi.fn(),
    getArtifactsForScope: vi.fn(() => []),
    getOpenArtifactForScope: vi.fn(() => null),
  })),
}));

vi.mock('@/lib/auth/auth-context', () => ({
  useAuth: vi.fn(() => ({
    user: { email: 'user@example.com', user_metadata: { full_name: 'Test User' } },
  })),
}));

describe('ContextStudio toolsIntended tags', () => {
  const renderStudio = (node: ReactNode) => render(<ToastProvider>{node}</ToastProvider>);

  it('renders tool tags when provided in session metadata', () => {
    renderStudio(
      <ContextStudio
        workspace={{ scopeKey: 'scope-1', title: 'Workspace', subtitle: 'Sub' }}
        chat={{
          transport: 'finance',
          sessionTopicId: 'topic-1',
          sessionMetadata: { toolsIntended: ['notion', 'developer_worker'] },
        }}
      />
    );

    expect(screen.getByText('notion')).toBeTruthy();
    expect(screen.getByText('developer_worker')).toBeTruthy();
  });

  it('does not render tool tags when toolsIntended is missing', () => {
    renderStudio(
      <ContextStudio
        workspace={{ scopeKey: 'scope-1', title: 'Workspace' }}
        chat={{
          transport: 'finance',
          sessionTopicId: 'topic-1',
          sessionMetadata: {},
        }}
      />
    );

    expect(screen.queryByText('notion')).toBeNull();
    expect(screen.queryByText('developer_worker')).toBeNull();
  });

  it('caps tool tags at 12 entries', () => {
    const tools = Array.from({ length: 20 }).map((_, idx) => `tool_${idx}`);
    renderStudio(
      <ContextStudio
        workspace={{ scopeKey: 'scope-1', title: 'Workspace' }}
        chat={{
          transport: 'finance',
          sessionTopicId: 'topic-1',
          sessionMetadata: { toolsIntended: tools },
        }}
      />
    );

    expect(screen.getByText('tool_0')).toBeTruthy();
    expect(screen.getByText('tool_11')).toBeTruthy();
    expect(screen.queryByText('tool_12')).toBeNull();
  });
});
