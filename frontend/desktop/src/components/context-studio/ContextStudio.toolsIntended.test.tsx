import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { ContextStudio } from './ContextStudio';
import { ToastProvider } from '@/components/ui/toaster';
import { AppDialogProvider } from '@/components/ui/app-dialog';

const sendMessageSpy = vi.hoisted(() => vi.fn());
const setPlatformModelModeSpy = vi.hoisted(() => vi.fn());
const capabilitiesExecuteSpy = vi.hoisted(() => vi.fn());
const setPinnedTrayCollapsedSpy = vi.hoisted(() => vi.fn());
const useContextStudioStoreMock = vi.hoisted(() => vi.fn());
const apiGetSpy = vi.hoisted(() =>
  vi.fn<(url?: string, config?: unknown) => Promise<{ data: any }>>(async () => ({ data: [] }))
);
const useBusinessMock = vi.hoisted(() => vi.fn(() => ({
  activeProfile: { id: '24c7a1f8-485e-4053-ad69-5adacc95e6d1', name: 'Acme Corporation' },
  emptyStatePrompts: [
    {
      key: 'connect-first-integration',
      label: 'Connect first integration',
      prompt: 'Help me connect my first finance integration and recommend the best data source to start with.',
      variant: 'accent',
    },
    {
      key: 'review-task-status',
      label: 'Review task status',
      prompt: "What's the status of my tasks this month?",
    },
    {
      key: 'revenue-dashboard',
      label: 'Revenue dashboard',
      prompt: 'Build a revenue dashboard for this month and highlight the main drivers.',
    },
  ],
  profiles: [{ id: '24c7a1f8-485e-4053-ad69-5adacc95e6d1', name: 'Acme Corporation' }],
  loading: false,
  setActiveProfile: vi.fn(),
  refreshProfiles: vi.fn(async () => undefined),
})));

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
    sendMessage: sendMessageSpy,
    createSession: vi.fn(async () => ({ id: 'sess-1' })),
    loadSession: vi.fn(async () => ({})),
  })),
}));

vi.mock('@/lib/stores/context-studio-store', () => ({
  useContextStudioStore: useContextStudioStoreMock,
}));

vi.mock('@/lib/auth/auth-context', () => ({
  useAuth: vi.fn(() => ({
    user: { email: 'user@example.com', user_metadata: { full_name: 'Test User' } },
  })),
}));

vi.mock('@/lib/business-context', () => ({
  useBusiness: useBusinessMock,
}));

vi.mock('@/lib/api/capabilities', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api/capabilities')>();
  return {
    ...actual,
    capabilitiesApi: {
      ...actual.capabilitiesApi,
      execute: capabilitiesExecuteSpy,
    },
  };
});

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
    get: apiGetSpy,
    post: vi.fn(async () => ({ data: { success: true } })),
  },
}));

describe('ContextStudio tool pin visibility', () => {
  beforeEach(() => {
    sendMessageSpy.mockReset();
    setPlatformModelModeSpy.mockReset();
    capabilitiesExecuteSpy.mockReset();
    setPinnedTrayCollapsedSpy.mockReset();
    useContextStudioStoreMock.mockReset();
    useContextStudioStoreMock.mockReturnValue({
      mode: 'chat_only',
      platformModelMode: 'llm_direct',
      splitRatio: 0.55,
      openArtifactId: '',
      pinnedTrayCollapsed: false,
      setSplitRatio: vi.fn(),
      setMode: vi.fn(),
      setPlatformModelMode: setPlatformModelModeSpy,
      setPinnedTrayCollapsed: setPinnedTrayCollapsedSpy,
      upsertArtifact: vi.fn(),
      clearArtifactsForScope: vi.fn(),
      openArtifact: vi.fn(),
      closeArtifact: vi.fn(),
      getArtifactsForScope: vi.fn(() => []),
      getOpenArtifactForScope: vi.fn(() => null),
    });
    apiGetSpy.mockReset();
    apiGetSpy.mockResolvedValue({ data: [] });
    useBusinessMock.mockReset();
    useBusinessMock.mockReturnValue({
      activeProfile: { id: '24c7a1f8-485e-4053-ad69-5adacc95e6d1', name: 'Acme Corporation' },
      emptyStatePrompts: [
        {
          key: 'connect-first-integration',
          label: 'Connect first integration',
          prompt: 'Help me connect my first finance integration and recommend the best data source to start with.',
          variant: 'accent',
        },
        {
          key: 'review-task-status',
          label: 'Review task status',
          prompt: "What's the status of my tasks this month?",
        },
        {
          key: 'revenue-dashboard',
          label: 'Revenue dashboard',
          prompt: 'Build a revenue dashboard for this month and highlight the main drivers.',
        },
      ],
      profiles: [{ id: '24c7a1f8-485e-4053-ad69-5adacc95e6d1', name: 'Acme Corporation' }],
      loading: false,
      setActiveProfile: vi.fn(),
      refreshProfiles: vi.fn(async () => undefined),
    });
    window.localStorage.clear();
    (globalThis as any).ResizeObserver = class {
      observe() {}
      unobserve() {}
      disconnect() {}
    };
  });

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

  it('renders suggested prompts in the empty floating composer state', () => {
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

    expect(screen.getByText('Connect first integration')).toBeTruthy();
    expect(screen.getByText('Review task status')).toBeTruthy();
    expect(screen.getByText('Revenue dashboard')).toBeTruthy();
    expect(screen.getByText('Connect first integration').closest('button')?.dataset.tutorTargetId).toBe(
      'workspace.prompt.connect-first-integration'
    );
  });

  it('fills the composer when a floating prompt chip is clicked without sending a message', () => {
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

    fireEvent.click(screen.getByText('Revenue dashboard'));

    expect((screen.getByPlaceholderText('Message Stimulir...') as HTMLTextAreaElement).value).toBe(
      'Build a revenue dashboard for this month and highlight the main drivers.'
    );
    expect(sendMessageSpy).not.toHaveBeenCalled();
  });

  it('opens the onboarding business-profile mini-app instead of prefilling chat for structured onboarding prompts', async () => {
    capabilitiesExecuteSpy.mockResolvedValue({
      invocationId: 'inv-1',
      result: {
        success: true,
        cards: [
          {
            cardId: 'business-profile:24c7a1f8-485e-4053-ad69-5adacc95e6d1',
            type: 'business_profile_confirm',
            status: 'active',
            title: 'Confirm business profile',
            description: 'We drafted this from signup details. Edit it here before you continue.',
            payload: {
              profileId: '24c7a1f8-485e-4053-ad69-5adacc95e6d1',
              name: 'Pribodunke Hair',
              draftValues: { name: 'Pribodunke Hair', industry: '' },
            },
            sections: [
              {
                id: 'profile-form',
                title: 'Review details',
                kind: 'form',
                fields: [
                  { id: 'name', type: 'text', label: 'Business name', value: 'Pribodunke Hair', required: true },
                  { id: 'industry', type: 'text', label: 'Industry', value: '' },
                ],
              },
            ],
            actions: [{ id: 'save_profile', label: 'Save profile', kind: 'primary', eventType: 'submit' }],
          },
        ],
      },
    });
    useBusinessMock.mockReturnValue({
      activeProfile: { id: '24c7a1f8-485e-4053-ad69-5adacc95e6d1', name: 'Pribodunke Hair' },
      emptyStatePrompts: [
        {
          key: 'confirm-business-profile',
          label: 'Confirm business profile',
          prompt: 'Help me complete onboarding by confirming my business profile and choosing what I want to do first.',
          action_type: 'open_business_profile_confirm',
        } as any,
      ],
      profiles: [{ id: '24c7a1f8-485e-4053-ad69-5adacc95e6d1', name: 'Pribodunke Hair' }],
      loading: false,
      setActiveProfile: vi.fn(),
      refreshProfiles: vi.fn(async () => undefined),
    });

    renderStudio(
      <ContextStudio
        workspace={{ scopeKey: 'scope-1', title: 'Workspace' }}
        chat={{
          transport: 'finance',
          sessionTopicId: 'topic-1',
          sessionMetadata: {
            businessProfileId: '24c7a1f8-485e-4053-ad69-5adacc95e6d1',
            defaultOpsDomain: 'finance',
          },
        }}
      />
    );

    fireEvent.click(screen.getByText('Confirm business profile'));

    await waitFor(() => {
      expect(capabilitiesExecuteSpy).toHaveBeenCalledWith(
        expect.objectContaining({ key: 'get_business_profile_confirmation_card' })
      );
    });
    await waitFor(() => {
      expect(screen.getByText('Review details')).toBeTruthy();
    });
    expect(screen.getByDisplayValue('Pribodunke Hair')).toBeTruthy();
    expect(sendMessageSpy).not.toHaveBeenCalled();
  });

  it('does not render the platform model mode selector in the business workspace', () => {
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

    expect(screen.queryByRole('group', { name: 'Platform Model Toggles' })).toBeNull();
    expect(setPlatformModelModeSpy).not.toHaveBeenCalled();
  });

  it('shows a Tasks entry in the desktop tools drawer and pins selected month tasks into chat context', async () => {
    apiGetSpy.mockResolvedValueOnce({
      data: [
        {
          id: 'task-ctx',
          task_type: 'invoice_review',
          summary: 'Review Supabase context request',
          confidence_score: 0.74,
          status: 'pending',
          created_at: '2026-03-20T10:00:00Z',
          extracted_data: {
            amount: 18.56,
            currency: 'GBP',
            vendor: 'Supabase',
          },
          tags: ['needs_context'],
        },
        {
          id: 'task-1',
          task_type: 'invoice_review',
          summary: 'Review Anthropic invoice',
          confidence_score: 0.82,
          status: 'pending',
          created_at: '2026-03-12T10:00:00Z',
          extracted_data: {
            amount: 90,
            currency: 'GBP',
            vendor: 'Anthropic',
          },
          tags: [],
        },
      ],
    } as any);

    renderStudio(
      <ContextStudio
        workspace={{ scopeKey: 'scope-1', title: 'Workspace' }}
        chat={{
          transport: 'finance',
          sessionTopicId: 'topic-1',
          sessionMetadata: {
            businessProfileId: '24c7a1f8-485e-4053-ad69-5adacc95e6d1',
            monthKey: '2026-03',
            threadType: 'month_workspace',
          },
        }}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: 'Open tools' }));
    fireEvent.click(screen.getByText('Tasks').closest('button') as HTMLButtonElement);

    await waitFor(() => {
      expect(screen.getByText('Review Anthropic invoice')).toBeTruthy();
      expect(screen.getByText('Review Supabase context request')).toBeTruthy();
      expect(screen.getByText(/needs context/i)).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Review Anthropic invoice/i }));
    fireEvent.click(screen.getByRole('button', { name: 'Pin selected' }));

    await waitFor(() => {
      expect(screen.getByText('Review Anthropic invoice')).toBeTruthy();
      expect(screen.getByText(/Attached context \(1\)/)).toBeTruthy();
    });
  });

  it('does not auto-expand attached context when pinning tasks while the tray is collapsed', async () => {
    useContextStudioStoreMock.mockReturnValue({
      mode: 'chat_only',
      platformModelMode: 'llm_direct',
      splitRatio: 0.55,
      openArtifactId: '',
      pinnedTrayCollapsed: true,
      setSplitRatio: vi.fn(),
      setMode: vi.fn(),
      setPlatformModelMode: setPlatformModelModeSpy,
      setPinnedTrayCollapsed: setPinnedTrayCollapsedSpy,
      upsertArtifact: vi.fn(),
      clearArtifactsForScope: vi.fn(),
      openArtifact: vi.fn(),
      closeArtifact: vi.fn(),
      getArtifactsForScope: vi.fn(() => []),
      getOpenArtifactForScope: vi.fn(() => null),
    });

    apiGetSpy.mockResolvedValueOnce({
      data: [
        {
          id: 'task-1',
          task_type: 'invoice_review',
          summary: 'Review Anthropic invoice',
          confidence_score: 0.82,
          status: 'pending',
          created_at: '2026-03-12T10:00:00Z',
          extracted_data: {
            amount: 90,
            currency: 'GBP',
            vendor: 'Anthropic',
          },
          tags: [],
        },
      ],
    } as any);

    renderStudio(
      <ContextStudio
        workspace={{ scopeKey: 'scope-1', title: 'Workspace' }}
        chat={{
          transport: 'finance',
          sessionTopicId: 'topic-1',
          sessionMetadata: {
            businessProfileId: '24c7a1f8-485e-4053-ad69-5adacc95e6d1',
            monthKey: '2026-03',
            threadType: 'month_workspace',
          },
        }}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: 'Open tools' }));
    fireEvent.click(screen.getByText('Tasks').closest('button') as HTMLButtonElement);

    await waitFor(() => {
      expect(screen.getByText('Review Anthropic invoice')).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Review Anthropic invoice/i }));
    fireEvent.click(screen.getByRole('button', { name: 'Pin selected' }));

    await waitFor(() => {
      expect(screen.getByText(/Attached context \(1\)/)).toBeTruthy();
    });
    expect(setPinnedTrayCollapsedSpy).not.toHaveBeenCalled();
  });

  it('renders Google Workspace inside the scrollable desktop tools drawer list', async () => {
    renderStudio(
      <ContextStudio
        workspace={{ scopeKey: 'scope-1', title: 'Workspace' }}
        chat={{
          transport: 'finance',
          sessionTopicId: 'topic-1',
          sessionMetadata: {
            businessProfileId: '24c7a1f8-485e-4053-ad69-5adacc95e6d1',
            monthKey: '2026-03',
            threadType: 'month_workspace',
            toolsIntended: ['accounting', 'notion', 'google_workspace'],
          },
        }}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: 'Open tools' }));

    const googleRow = await screen.findByText('Google Workspace');
    expect(googleRow).toBeTruthy();
    expect(googleRow.closest('.min-h-0.flex-1.overflow-y-auto')).toBeTruthy();
  });
});
