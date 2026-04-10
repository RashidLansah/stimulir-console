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
  useContextStudioStore: vi.fn(() => ({
    mode: 'chat_only',
    platformModelMode: 'llm_direct',
    splitRatio: 0.55,
    openArtifactId: '',
    pinnedTrayCollapsed: false,
    setSplitRatio: vi.fn(),
    setMode: vi.fn(),
    setPlatformModelMode: setPlatformModelModeSpy,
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
    get: vi.fn(async () => ({ data: { success: true, data: [] } })),
    post: vi.fn(async () => ({ data: { success: true } })),
  },
}));

describe('ContextStudio tool pin visibility', () => {
  beforeEach(() => {
    sendMessageSpy.mockReset();
    setPlatformModelModeSpy.mockReset();
    capabilitiesExecuteSpy.mockReset();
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
});
