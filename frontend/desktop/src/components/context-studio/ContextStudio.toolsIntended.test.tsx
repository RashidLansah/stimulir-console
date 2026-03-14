import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { ContextStudio } from './ContextStudio';
import { ToastProvider } from '@/components/ui/toaster';
import { AppDialogProvider } from '@/components/ui/app-dialog';

vi.mock('@/lib/hooks/useAgentChat', () => ({
  useAgentChat: vi.fn(() => ({
    session: { id: 'sess-1' },
    messages: [],
    isLoading: false,
    isStreaming: false,
    error: null,
    pendingActions: [],
    executeAction: vi.fn(async () => ({ ok: true })),
    dismissAction: vi.fn(async () => ({ ok: true })),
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
    clearArtifactsForScope: vi.fn(),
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

vi.mock('@/lib/business-context', () => ({
  useBusiness: vi.fn(() => ({
    activeProfile: { id: '24c7a1f8-485e-4053-ad69-5adacc95e6d1', name: 'Acme Corporation' },
    profiles: [{ id: '24c7a1f8-485e-4053-ad69-5adacc95e6d1', name: 'Acme Corporation' }],
    loading: false,
    setActiveProfile: vi.fn(),
    refreshProfiles: vi.fn(async () => undefined),
  })),
}));

vi.mock('@/lib/hooks/useBusinessAiAccess', () => ({
  useBusinessAiAccess: vi.fn(() => ({
    data: null,
    getFeature: vi.fn(() => null),
  })),
}));

vi.mock('@/components/brand/StimulirLogo', () => ({
  StimulirLogo: () => null,
}));

vi.mock('@/lib/api/client', () => ({
  default: {
    get: vi.fn(async () => ({ data: { success: true, data: [] } })),
    post: vi.fn(async () => ({ data: { success: true } })),
  },
}));

describe('ContextStudio tool pin visibility', () => {
  const renderStudio = (node: ReactNode) => render(
    <MemoryRouter>
      <ToastProvider>
        <AppDialogProvider>{node}</AppDialogProvider>
      </ToastProvider>
    </MemoryRouter>
  );

  it('does not render header badges for toolsIntended-only metadata', () => {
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

    expect(screen.queryByTitle('Attached tool')).toBeNull();
  });

  it('does not render header badges when there are no attached tool pins', () => {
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

  it('shows pinned tool cards only when they are explicitly attached', () => {
    renderStudio(
      <ContextStudio
        workspace={{ scopeKey: 'scope-1', title: 'Workspace' }}
        chat={{
          transport: 'finance',
          sessionTopicId: 'topic-1',
          sessionMetadata: { toolsIntended: ['notion', 'developer_worker'] },
        }}
        pinnedContext={{
          items: [
            { id: 'tool:notion', title: 'Notion', subtitle: 'Connected tool', json: { tool: 'notion' } },
            {
              id: 'tool:developer-worker',
              title: 'Developer Worker',
              subtitle: 'Cloud runtime',
              json: { tool: 'developer_worker' },
            },
          ],
        }}
      />
    );

    expect(screen.getByText('Notion')).toBeTruthy();
    expect(screen.getByText('Developer Worker')).toBeTruthy();
    expect(screen.queryByTitle('Attached tool')).toBeNull();
  });
});
