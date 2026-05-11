import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { useState, type ReactNode } from 'react';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { ContextStudio } from './ContextStudio';
import { ToastProvider } from '@/components/ui/toaster';
import { AppDialogProvider } from '@/components/ui/app-dialog';
import { useAgentChat } from '@/lib/hooks/useAgentChat';

const sendMessageSpy = vi.hoisted(() => vi.fn());
const cancelStreamingSpy = vi.hoisted(() => vi.fn());
const editQueuedChatRunSpy = vi.hoisted(() => vi.fn());
const deleteQueuedChatRunSpy = vi.hoisted(() => vi.fn());
const advanceQueuedChatRunSpy = vi.hoisted(() => vi.fn());
const setPlatformModelModeSpy = vi.hoisted(() => vi.fn());
const capabilitiesExecuteSpy = vi.hoisted(() => vi.fn());
const setPinnedTrayCollapsedSpy = vi.hoisted(() => vi.fn());
const useContextStudioStoreMock = vi.hoisted(() => vi.fn());
const apiGetSpy = vi.hoisted(() =>
  vi.fn<(url?: string, config?: unknown) => Promise<{ data: any }>>(async () => ({ data: [] }))
);
const useBusinessAiAccessMock = vi.hoisted(() => vi.fn());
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
    queuedChatRuns: [],
    executeAction: vi.fn(async () => ({ ok: true })),
    dismissAction: vi.fn(async () => ({ ok: true })),
    sendMessage: sendMessageSpy,
    createSession: vi.fn(async () => ({ id: 'sess-1' })),
    loadSession: vi.fn(async () => ({})),
    cancelStreaming: cancelStreamingSpy,
    editQueuedChatRun: editQueuedChatRunSpy,
    deleteQueuedChatRun: deleteQueuedChatRunSpy,
    advanceQueuedChatRun: advanceQueuedChatRunSpy,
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
  publishOpsWorkspaceContext: vi.fn(),
  publishOpsDomainContext: vi.fn(),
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
  useBusinessAiAccess: useBusinessAiAccessMock,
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
    cancelStreamingSpy.mockReset();
    editQueuedChatRunSpy.mockReset();
    deleteQueuedChatRunSpy.mockReset();
    advanceQueuedChatRunSpy.mockReset();
    vi.mocked(useAgentChat).mockReset();
    vi.mocked(useAgentChat).mockReturnValue({
      session: { id: 'sess-1' },
      messages: [],
      isLoading: false,
      isStreaming: false,
      error: null,
      pendingActions: [],
      extAppCards: [],
      queuedChatRuns: [],
      executeAction: vi.fn(async () => ({ ok: true })),
      dismissAction: vi.fn(async () => ({ ok: true })),
      sendMessage: sendMessageSpy,
      createSession: vi.fn(async () => ({ id: 'sess-1' })),
      loadSession: vi.fn(async () => ({})),
      cancelStreaming: cancelStreamingSpy,
      editQueuedChatRun: editQueuedChatRunSpy,
      deleteQueuedChatRun: deleteQueuedChatRunSpy,
      advanceQueuedChatRun: advanceQueuedChatRunSpy,
      setExtAppCards: vi.fn(),
      persistArtifact: vi.fn(),
    } as any);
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
    useBusinessAiAccessMock.mockReset();
    useBusinessAiAccessMock.mockReturnValue({
      data: null,
      loading: false,
      availableWorkspaceDomains: ['finance'],
      defaultWorkspace: 'finance',
      getWorkspace: vi.fn(() => null),
      getFeature: vi.fn(() => null),
    });
    window.localStorage.clear();
    (globalThis as any).ResizeObserver = class {
      observe() {}
      unobserve() {}
      disconnect() {}
    };
  });

  const LocationProbe = () => {
    const location = useLocation();
    return <div data-testid="location-probe">{location.pathname}{location.search}</div>;
  };

  const renderStudio = (node: ReactNode, initialEntries: string[] = ['/ops/finance/chat']) => render(
    <MemoryRouter initialEntries={initialEntries}>
      <LocationProbe />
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

  it('collapses attached context when a fresh route context thread loads with pinned items', () => {
    renderStudio(
      <ContextStudio
        workspace={{ scopeKey: 'scope-1', title: 'Workspace' }}
        chat={{
          transport: 'growth',
          sessionTopicId: 'growth-lead:1',
          sessionMetadata: {
            contextKey: 'growth:lead:1',
          },
        }}
        pinnedContext={{
          items: [
            { id: 'growth-lead:1', title: 'Growth Lead', subtitle: 'Pinned from route', json: { kind: 'growth_lead' } },
          ],
        }}
      />
    );

    expect(setPinnedTrayCollapsedSpy).toHaveBeenCalledWith(true);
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

  it('keeps the composer active and exposes stop/queue controls while streaming', async () => {
    vi.mocked(useAgentChat).mockReturnValue({
      session: { id: 'sess-1' },
      messages: [
        {
          id: 'assistant-streaming',
          sessionId: 'sess-1',
          role: 'assistant',
          content: 'Working',
          status: 'streaming',
          createdAt: new Date().toISOString(),
        },
      ],
      isLoading: false,
      isStreaming: true,
      error: null,
      pendingActions: [],
      extAppCards: [],
      queuedChatRuns: [],
      executeAction: vi.fn(async () => ({ ok: true })),
      dismissAction: vi.fn(async () => ({ ok: true })),
      sendMessage: sendMessageSpy,
      createSession: vi.fn(async () => ({ id: 'sess-1' })),
      loadSession: vi.fn(async () => ({})),
      cancelStreaming: cancelStreamingSpy,
      editQueuedChatRun: editQueuedChatRunSpy,
      deleteQueuedChatRun: deleteQueuedChatRunSpy,
      advanceQueuedChatRun: advanceQueuedChatRunSpy,
      setExtAppCards: vi.fn(),
      persistArtifact: vi.fn(),
    } as any);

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

    const stopButton = screen.getByRole('button', { name: 'Stop active chat run' }) as HTMLButtonElement;
    expect(stopButton.disabled).toBe(false);
    fireEvent.click(stopButton);
    expect(cancelStreamingSpy).toHaveBeenCalledTimes(1);

    const textarea = screen.getByPlaceholderText('Message Stimulir...') as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: 'next step' } });

    const queueButton = screen.getByRole('button', { name: 'Queue message' }) as HTMLButtonElement;
    expect(queueButton.disabled).toBe(false);
    fireEvent.keyDown(textarea, { key: 'Enter', code: 'Enter' });

    await waitFor(() => {
      expect(sendMessageSpy).toHaveBeenCalled();
      expect(sendMessageSpy.mock.calls[0]?.[0]).toBe('next step');
    });
  });

  it('shows queued chat runs with edit, advance, and delete controls', async () => {
    vi.mocked(useAgentChat).mockReturnValue({
      session: { id: 'sess-1' },
      messages: [],
      isLoading: false,
      isStreaming: true,
      error: null,
      pendingActions: [],
      extAppCards: [],
      queuedChatRuns: [
        {
          id: 'run-queued-1',
          session_key: 'sess-1',
          domain: 'finance',
          mode: 'chat',
          status: 'queued',
          queue_position: 1,
          stop_requested: false,
          latest_user_message: 'make this an artifact too',
        },
      ],
      executeAction: vi.fn(async () => ({ ok: true })),
      dismissAction: vi.fn(async () => ({ ok: true })),
      sendMessage: sendMessageSpy,
      createSession: vi.fn(async () => ({ id: 'sess-1' })),
      loadSession: vi.fn(async () => ({})),
      cancelStreaming: cancelStreamingSpy,
      editQueuedChatRun: editQueuedChatRunSpy,
      deleteQueuedChatRun: deleteQueuedChatRunSpy,
      advanceQueuedChatRun: advanceQueuedChatRunSpy,
      setExtAppCards: vi.fn(),
      persistArtifact: vi.fn(),
    } as any);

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

    expect(screen.getByText('Queued messages')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Run next' }));
    await waitFor(() => {
      expect(advanceQueuedChatRunSpy).toHaveBeenCalledWith('run-queued-1');
    });

    fireEvent.change(screen.getByLabelText('Edit queued message'), {
      target: { value: 'make this an editable artifact too' },
    });
    fireEvent.keyDown(screen.getByLabelText('Edit queued message'), { key: 'Enter', code: 'Enter' });
    await waitFor(() => {
      expect(editQueuedChatRunSpy).toHaveBeenCalledWith('run-queued-1', 'make this an editable artifact too');
    });

    fireEvent.click(screen.getByRole('button', { name: 'Delete queued message' }));
    await waitFor(() => {
      expect(deleteQueuedChatRunSpy).toHaveBeenCalledWith('run-queued-1');
    });
  });

  it('autosizes the composer textarea for multiline input and scrolls at the height cap', async () => {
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

    const textarea = screen.getByPlaceholderText('Message Stimulir...') as HTMLTextAreaElement;
    Object.defineProperty(textarea, 'scrollHeight', {
      configurable: true,
      get() {
        const value = textarea.value || '';
        if (!value.trim()) return 28;
        const lineCount = value.split('\n').length;
        return Math.max(28, lineCount * 36);
      },
    });

    fireEvent.change(textarea, {
      target: {
        value: 'Line 1\nLine 2\nLine 3\nLine 4\nLine 5',
      },
    });

    await waitFor(() => {
      expect(Number.parseInt(textarea.style.height || '0', 10)).toBeGreaterThan(40);
    });
    expect(textarea.style.overflowY).toBe('auto');

    fireEvent.change(textarea, {
      target: {
        value: 'Short follow-up',
      },
    });

    await waitFor(() => {
      expect(Number.parseInt(textarea.style.height || '0', 10)).toBeLessThan(160);
    });
    expect(textarea.style.overflowY).toBe('hidden');
  });

  it('prefills the composer for confirm business profile prompt chips', async () => {
    useBusinessMock.mockReturnValue({
      activeProfile: { id: '24c7a1f8-485e-4053-ad69-5adacc95e6d1', name: 'Pribodunke Hair' },
      emptyStatePrompts: [
        {
          key: 'confirm-business-profile',
          label: 'Confirm business profile',
          prompt: 'Help me complete onboarding by confirming my business profile and choosing what I want to do first.',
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
      expect((screen.getByPlaceholderText('Message Stimulir...') as HTMLTextAreaElement).value).toBe(
        'Help me complete onboarding by confirming my business profile and choosing what I want to do first.'
      );
    });
    expect(capabilitiesExecuteSpy).not.toHaveBeenCalled();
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

  it('loads growth task picker items from growth lane entities instead of generic task rows', async () => {
    apiGetSpy.mockImplementation(async (url?: string) => {
      if (url === '/api/v1/growth/signals') {
        return { data: [] };
      }
      if (url === '/api/v1/growth/leads') {
        return {
          data: [
            {
              id: 'lead-1',
              name: 'Stimulir Technology Limited',
              company_name: 'Business',
              stage: 'qualified',
              created_at: '2026-03-07T08:53:27.865523Z',
              updated_at: '2026-03-08T08:53:27.865523Z',
              icp_score: 0.81,
              email: 'hello@stimulir.com',
            },
          ],
        };
      }
      if (url === '/api/v1/tasks/') {
        return {
          data: [
            {
              id: 'task-demand-radar',
              task_type: 'growth_signal',
              summary: 'Demand Radar task',
              confidence_score: 0.11,
              status: 'pending',
              created_at: '2026-03-09T10:00:00Z',
              extracted_data: {
                domain: 'growth_ops',
                vendor: 'Demand Radar',
              },
              tags: ['growth_ops'],
            },
          ],
        };
      }
      return { data: [] };
    });

    renderStudio(
      <ContextStudio
        workspace={{ scopeKey: 'scope-1', title: 'Workspace' }}
        chat={{
          transport: 'growth',
          sessionTopicId: 'topic-growth-1',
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
      expect(screen.getByText('Stimulir Technology Limited · Business')).toBeTruthy();
    });
    expect(screen.queryByText('Demand Radar task')).toBeNull();
  });

  it('lets the task picker month selector change which month of tasks is shown', async () => {
    apiGetSpy.mockResolvedValue({
      data: [
        {
          id: 'task-mar',
          task_type: 'invoice_review',
          summary: 'Review March invoice',
          confidence_score: 0.74,
          status: 'pending',
          created_at: '2026-03-20T10:00:00Z',
          extracted_data: {},
          tags: [],
        },
        {
          id: 'task-feb',
          task_type: 'invoice_review',
          summary: 'Review February invoice',
          confidence_score: 0.81,
          status: 'pending',
          created_at: '2026-02-10T10:00:00Z',
          extracted_data: {},
          tags: [],
        },
      ],
    } as any);

    const MonthSyncHarness = () => {
      const [monthKey, setMonthKey] = useState('2026-03');
      return (
        <>
          <div data-testid="global-month">{monthKey}</div>
          <ContextStudio
            workspace={{ scopeKey: 'scope-1', title: 'Workspace', subtitle: monthKey }}
            chat={{
              transport: 'finance',
              sessionTopicId: 'topic-1',
              sessionMetadata: {
                businessProfileId: '24c7a1f8-485e-4053-ad69-5adacc95e6d1',
                monthKey,
                threadType: 'month_workspace',
              },
              onTaskPickerMonthChange: setMonthKey,
            }}
          />
        </>
      );
    };

    renderStudio(
      <MonthSyncHarness />
    );

    fireEvent.click(screen.getByRole('button', { name: 'Open tools' }));
    fireEvent.click(screen.getByText('Tasks').closest('button') as HTMLButtonElement);

    await waitFor(() => {
      expect(screen.getByText('Review March invoice')).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: 'Previous month' }));

    await waitFor(() => {
      expect(screen.getByText('Review February invoice')).toBeTruthy();
      expect(screen.getByTestId('global-month').textContent).toBe('2026-02');
    });
    expect(screen.queryByText('Review March invoice')).toBeNull();
  });

  it('collapses attached context after pinning tasks when the tray is open', async () => {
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
    expect(setPinnedTrayCollapsedSpy).toHaveBeenCalledWith(true);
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

  it('shows enabled alternate workspaces in the tools drawer and navigates when one is selected', async () => {
    useBusinessAiAccessMock.mockReturnValue({
      data: null,
      loading: false,
      availableWorkspaceDomains: ['finance', 'engineering', 'growth'],
      defaultWorkspace: 'finance',
      getWorkspace: vi.fn((workspace: string) => ({ key: workspace, is_preview: workspace === 'growth' })),
      getFeature: vi.fn(() => null),
    });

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
      />,
      ['/ops/finance/chat?month=2026-03']
    );

    fireEvent.click(screen.getByRole('button', { name: 'Open tools' }));

    const workspaceButton = (await screen.findAllByText('Workspace'))
      .map((row) => row.closest('button'))
      .find((button) => button?.textContent?.includes('available'));
    expect(workspaceButton).toBeTruthy();

    fireEvent.click(workspaceButton as HTMLButtonElement);
    fireEvent.click(await screen.findByText('Growth'));

    await waitFor(() => {
      expect(screen.getByTestId('location-probe').textContent).toContain('/ops/growth/chat?month=2026-03');
    });
  });

  it('routes mobile webview workspace switches to a fresh inbox chat', async () => {
    useBusinessAiAccessMock.mockReturnValue({
      data: null,
      loading: false,
      availableWorkspaceDomains: ['finance', 'engineering', 'growth'],
      defaultWorkspace: 'finance',
      getWorkspace: vi.fn((workspace: string) => ({ key: workspace, is_preview: false })),
      getFeature: vi.fn(() => null),
    });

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
      />,
      ['/ops/finance/inbox/new?month=2026-03']
    );

    fireEvent.click(screen.getByRole('button', { name: 'Open tools' }));
    const workspaceButton = (await screen.findAllByText('Workspace'))
      .map((row) => row.closest('button'))
      .find((button) => button?.textContent?.includes('available'));
    expect(workspaceButton).toBeTruthy();
    fireEvent.click(workspaceButton as HTMLButtonElement);
    fireEvent.click(await screen.findByText('Growth'));

    await waitFor(() => {
      expect(screen.getByTestId('location-probe').textContent).toContain('/ops/growth/inbox/new?month=2026-03');
    });
  });
});
