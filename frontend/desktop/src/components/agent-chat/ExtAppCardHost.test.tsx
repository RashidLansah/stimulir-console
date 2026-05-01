import { describe, expect, it, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { ToastProvider } from '@/components/ui/toaster';
import { ExtAppCardHost } from '@/components/agent-chat/ExtAppCardHost';
import type { RuntimeExtAppCard } from '@/lib/api/capabilities';

const executeSpy = vi.hoisted(() => vi.fn());

vi.mock('@/lib/api/capabilities', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api/capabilities')>();
  return {
    ...actual,
    capabilitiesApi: {
      ...actual.capabilitiesApi,
      execute: executeSpy,
    },
  };
});

describe('ExtAppCardHost business profile onboarding card', () => {
  beforeEach(() => {
    executeSpy.mockReset();
  });

  it('submits edited business profile values through update_business_profile', async () => {
    const onCardsChange = vi.fn();
    executeSpy.mockResolvedValue({
      invocationId: 'inv-2',
      result: {
        success: true,
        cards: [
          {
            cardId: 'business-profile:bp-1',
            type: 'business_profile_confirm',
            status: 'complete',
            title: 'Business profile ready',
            payload: {
              profileId: 'bp-1',
              name: 'Better Company',
              industry: 'Technology',
            },
            sections: [
              {
                id: 'profile-summary',
                kind: 'summary',
                items: [
                  { label: 'Name', value: 'Better Company' },
                  { label: 'Industry', value: 'Technology' },
                ],
              },
            ],
            actions: [],
          },
        ],
        uiActions: [],
      },
    });

    const cards: RuntimeExtAppCard[] = [
      {
        invocationId: 'inv-1',
        scope: {
          businessProfileId: 'bp-1',
          opsDomain: 'finance_ops',
          mode: 'chat',
          sessionId: 'chat-123',
        },
        cardId: 'business-profile:bp-1',
        type: 'business_profile_confirm',
        status: 'active',
        title: 'Confirm business profile',
        description: 'We drafted this from signup details. Edit it here before you continue.',
        payload: {
          profileId: 'bp-1',
          name: 'Pribodunke Hair',
          industry: '',
          metadata: { setup_draft: true, onboarding_status: 'draft' },
          draftValues: { name: 'Pribodunke Hair', industry: '' },
        },
        sections: [
          {
            id: 'profile-form',
            title: 'Review details',
            kind: 'form',
            fields: [
              { id: 'name', type: 'text', label: 'Business name', value: 'Pribodunke Hair', required: true },
              {
                id: 'industry',
                type: 'select',
                label: 'Industry',
                value: '',
                options: [
                  { label: 'Technology', value: 'Technology' },
                  { label: 'Finance', value: 'Finance' },
                  { label: 'Other', value: 'Other' },
                ],
              },
            ],
          },
        ],
        actions: [{ id: 'save_profile', label: 'Save profile', kind: 'primary', eventType: 'submit' }],
      },
    ];

    const { rerender } = render(
      <MemoryRouter>
        <ToastProvider>
          <ExtAppCardHost cards={cards} onCardsChange={onCardsChange} />
        </ToastProvider>
      </MemoryRouter>
    );

    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Better Company' } });
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'Technology' } });
    fireEvent.click(screen.getByText('Save profile'));

    await waitFor(() => {
      expect(executeSpy).toHaveBeenCalledWith(
        expect.objectContaining({
          key: 'update_business_profile',
          scope: expect.objectContaining({
            sessionId: 'chat-123',
          }),
          args: expect.objectContaining({
            profileId: 'bp-1',
            name: 'Better Company',
            industry: 'Technology',
            returnCard: true,
            returnCardInvocationId: 'inv-1',
          }),
        })
      );
    });

    await waitFor(() => {
      expect(onCardsChange).toHaveBeenCalledWith(
        expect.arrayContaining([
          expect.objectContaining({
            invocationId: 'inv-2',
            scope: expect.objectContaining({
              sessionId: 'chat-123',
            }),
            status: 'complete',
          }),
        ])
      );
    });

    rerender(
      <MemoryRouter>
        <ToastProvider>
          <ExtAppCardHost
            cards={[
              cards[0],
              {
                ...cards[0],
                invocationId: 'inv-2',
                status: 'complete',
                title: 'Business profile ready',
                description: 'Your business profile is confirmed.',
                payload: {
                  ...cards[0].payload,
                  name: 'Better Company',
                  industry: 'Technology',
                },
                sections: [
                  {
                    id: 'profile-summary',
                    kind: 'summary',
                    items: [
                      { label: 'Name', value: 'Better Company' },
                      { label: 'Industry', value: 'Technology' },
                    ],
                  },
                ],
                actions: [],
              },
            ]}
          />
        </ToastProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('Business profile ready')).toBeTruthy();
    });
    expect(screen.queryByText('Edit business profile')).toBeNull();
    expect(screen.queryByText('Save profile')).toBeNull();
    expect(screen.getAllByText(/Technology/)).toHaveLength(1);
  });
});

describe('ExtAppCardHost capability-backed submit actions', () => {
  beforeEach(() => {
    executeSpy.mockReset();
  });

  it('dispatches capability-backed submit actions through capabilities.execute', async () => {
    executeSpy.mockResolvedValue({
      invocationId: 'inv-radar-2',
      result: {
        success: true,
        cards: [
          {
            cardId: 'growth-radar-search:inv-radar-2',
            type: 'worker_dispatch_progress',
            status: 'active',
            title: 'Ad hoc radar search dispatched',
            payload: {
              taskId: 'task-1',
            },
            actions: [],
          },
        ],
        uiActions: [],
      },
    });

    const cards: RuntimeExtAppCard[] = [
      {
        invocationId: 'inv-radar-1',
        scope: {
          businessProfileId: 'bp-1',
          opsDomain: 'growth_ops',
          mode: 'chat',
        },
        cardId: 'empty-signal-search',
        type: 'growth_empty_search',
        status: 'active',
        title: 'No signals found',
        payload: {
          query: 'R-Consulting',
        },
        actions: [
          {
            id: 'run_radar',
            label: 'Run Demand Radar',
            kind: 'primary',
            eventType: 'submit',
            payload: {
              capabilityKey: 'run_growth_radar_search',
              platform: 'web_search',
              keywords: ['R-Consulting'],
              maxResults: 10,
            },
          },
        ],
      },
    ];

    render(
      <MemoryRouter>
        <ToastProvider>
          <ExtAppCardHost cards={cards} />
        </ToastProvider>
      </MemoryRouter>
    );

    fireEvent.click(screen.getByText('Run Demand Radar'));

    await waitFor(() => {
      expect(executeSpy).toHaveBeenCalledWith(
        expect.objectContaining({
          key: 'run_growth_radar_search',
          scope: expect.objectContaining({
            businessProfileId: 'bp-1',
            opsDomain: 'growth_ops',
            mode: 'chat',
          }),
          args: expect.objectContaining({
            platform: 'web_search',
            keywords: ['R-Consulting'],
            maxResults: 10,
          }),
          confirmed: true,
        })
      );
    });
  });
});

describe('ExtAppCardHost sync status cards', () => {
  it('shows 100% for completed sync cards when progress is omitted', () => {
    const cards: RuntimeExtAppCard[] = [
      {
        invocationId: 'inv-sync-1',
        scope: {
          businessProfileId: 'bp-1',
          opsDomain: 'finance_ops',
          mode: 'chat',
        },
        cardId: 'financial-model-workbook:artifact-1',
        type: 'sync_status',
        status: 'complete',
        title: 'Financial model workbook ready',
        subtitle: 'Editable workbook artifact generated from the Financial Modeling skill.',
        payload: {
          capability: 'generate_financial_model_workbook',
          statusText: 'Complete',
        },
        actions: [],
      },
    ];

    render(
      <MemoryRouter>
        <ToastProvider>
          <ExtAppCardHost cards={cards} />
        </ToastProvider>
      </MemoryRouter>
    );

    expect(screen.getByText('Financial model workbook ready')).toBeTruthy();
    expect(screen.getByText('100%')).toBeTruthy();
  });
});

describe('ExtAppCardHost financial model worker card', () => {
  it('renders queued workbook generation as an artifact placeholder', () => {
    const onOpenArtifact = vi.fn();
    const cards: RuntimeExtAppCard[] = [
      {
        invocationId: 'inv-finance-model-1',
        scope: {
          businessProfileId: 'bp-1',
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
          statusText: 'Queued for workbook generation',
        },
        actions: [],
      },
    ];

    render(
      <MemoryRouter>
        <ToastProvider>
          <ExtAppCardHost cards={cards} onOpenArtifact={onOpenArtifact} />
        </ToastProvider>
      </MemoryRouter>
    );

    expect(screen.getByText('Financial model workbook queued')).toBeTruthy();
    expect(screen.getByText('Financial model workbook')).toBeTruthy();
    expect(screen.getByText('Artifact queued')).toBeTruthy();
    expect(screen.queryByText('application/vnd.stimulir.workbook+json')).toBeNull();
    fireEvent.click(screen.getByText('Artifact queued'));
    expect(onOpenArtifact).toHaveBeenCalledWith(
      expect.objectContaining({
        identifier: 'inv-finance-model-1',
        type: 'application/vnd.stimulir.workbook+json',
        content: '',
      })
    );
  });

  it('renders generic queued worker artifacts from explicit payload metadata', () => {
    const onOpenArtifact = vi.fn();
    const cards: RuntimeExtAppCard[] = [
      {
        invocationId: 'inv-legal-1',
        scope: {
          businessProfileId: 'bp-1',
          opsDomain: 'legal_ops',
          mode: 'chat',
        },
        cardId: 'generate_companies_house_filing_packet:inv-legal-1',
        type: 'worker_dispatch_progress',
        status: 'in_progress',
        title: 'Companies House filing packet queued',
        payload: {
          capability: 'generate_companies_house_filing_packet',
          workerType: 'Companies House Filing Packet',
          taskId: 'inv-legal-1',
          phase: 'queued',
          statusText: 'Queued for filing packet preparation',
          artifactTitle: 'Companies House filing packet',
          artifactType: 'text/markdown',
        },
        actions: [],
      },
    ];

    render(
      <MemoryRouter>
        <ToastProvider>
          <ExtAppCardHost cards={cards} onOpenArtifact={onOpenArtifact} />
        </ToastProvider>
      </MemoryRouter>
    );

    expect(screen.getByText('Companies House filing packet queued')).toBeTruthy();
    expect(screen.getByText('Companies House filing packet')).toBeTruthy();
    expect(screen.getByText('Artifact queued')).toBeTruthy();
    expect(screen.queryByText('text/markdown')).toBeNull();
    fireEvent.click(screen.getByText('Artifact queued'));
    expect(onOpenArtifact).toHaveBeenCalledWith(
      expect.objectContaining({
        identifier: 'inv-legal-1',
        title: 'Companies House filing packet',
        type: 'text/markdown',
        content: '',
      })
    );
  });
});

describe('ExtAppCardHost growth content chain card', () => {
  it('renders completed Content Skill Graph artifacts', () => {
    const onOpenArtifact = vi.fn();
    const cards: RuntimeExtAppCard[] = [
      {
        invocationId: 'inv-content-1',
        scope: {
          businessProfileId: 'bp-1',
          opsDomain: 'growth_ops',
          mode: 'chat',
        },
        cardId: 'growth-worker-progress:task-content-1',
        type: 'growth_content_chain',
        status: 'complete',
        title: 'Content chain ready',
        description: 'Generated platform-native drafts.',
        payload: {
          topic: 'Adaptive intelligence is anti scaling law',
          artifactName: 'Adaptive intelligence - Content Chain',
          artifactId: 'artifact-123',
          markdownArtifact: {
            identifier: 'growth-content-chain-artifact-123',
            title: 'Adaptive intelligence - Content Chain',
            type: 'text/markdown',
            content: '# Adaptive intelligence - Content Chain\n',
          },
          summary: 'Generated platform-native drafts.',
          platforms: ['x', 'linkedin', 'newsletter'],
          platformOutputs: [
            { platform: 'x', title: 'Scale is not enough', format: 'Thread' },
            { platform: 'newsletter', title: 'Why adaptability beats scale', format: 'Newsletter' },
          ],
        },
        actions: [],
      },
    ];

    render(
      <MemoryRouter>
        <ToastProvider>
          <ExtAppCardHost cards={cards} onOpenArtifact={onOpenArtifact} />
        </ToastProvider>
      </MemoryRouter>
    );

    expect(screen.getByText('Content chain ready')).toBeTruthy();
    expect(screen.getByText('text/markdown')).toBeTruthy();
    fireEvent.click(screen.getByText('Open artifact'));
    expect(onOpenArtifact).toHaveBeenCalledWith(
      expect.objectContaining({
        identifier: 'growth-content-chain-artifact-123',
        type: 'text/markdown',
      })
    );
    expect(screen.getByText('Adaptive intelligence is anti scaling law')).toBeTruthy();
    expect(screen.getAllByText('Adaptive intelligence - Content Chain').length).toBeGreaterThan(0);
    expect(screen.getByText('Markdown artifact ready: Adaptive intelligence - Content Chain')).toBeTruthy();
    expect(screen.getByText('artifact-123')).toBeTruthy();
    expect(screen.getByText('Scale is not enough')).toBeTruthy();
    expect(screen.getByText('Why adaptability beats scale')).toBeTruthy();
  });

  it('renders queued Content Skill Graph work as an artifact placeholder', () => {
    const onOpenArtifact = vi.fn();
    const cards: RuntimeExtAppCard[] = [
      {
        invocationId: 'inv-content-2',
        scope: {
          businessProfileId: 'bp-1',
          opsDomain: 'growth_ops',
          mode: 'chat',
        },
        cardId: 'growth-worker-progress:task-content-2',
        type: 'worker_dispatch_progress',
        status: 'in_progress',
        title: 'Content chain generation dispatched',
        description: 'Generating platform-native content chain.',
        payload: {
          workerType: 'Content Skill Graph',
          taskId: 'task-content-2',
          phase: 'generating_content',
          statusText: 'Generating x draft',
          keywords: ['Adaptive intelligence'],
        },
        actions: [],
      },
    ];

    render(
      <MemoryRouter>
        <ToastProvider>
          <ExtAppCardHost cards={cards} onOpenArtifact={onOpenArtifact} />
        </ToastProvider>
      </MemoryRouter>
    );

    expect(screen.getByText('Adaptive intelligence - Content Chain')).toBeTruthy();
    expect(screen.getByText('Artifact queued')).toBeTruthy();
    expect(screen.queryByText('text/markdown')).toBeNull();
    fireEvent.click(screen.getByText('Artifact queued'));
    expect(onOpenArtifact).toHaveBeenCalledWith(
      expect.objectContaining({
        title: 'Adaptive intelligence - Content Chain',
        content: '',
      })
    );
  });

  it('renders queued Growth Research work as grid and HTML artifact placeholders', () => {
    const onOpenArtifact = vi.fn();
    const cards: RuntimeExtAppCard[] = [
      {
        invocationId: 'inv-research-1',
        scope: {
          businessProfileId: 'bp-1',
          opsDomain: 'growth_ops',
          mode: 'chat',
        },
        cardId: 'growth-worker-progress:task-research-1',
        type: 'worker_dispatch_progress',
        status: 'in_progress',
        title: 'Research dispatched',
        description: 'Researching target companies.',
        payload: {
          workerType: 'Research',
          taskId: 'task-research-1',
          phase: 'researching',
          statusText: 'Researching target companies',
          keywords: ['AI finance operations companies'],
          gridArtifact: {
            identifier: 'growth-company-research-grid-task-research-1',
            title: 'AI Finance Research - Grid',
            type: 'application/vnd.stimulir.grid+json',
            content: '',
          },
          artifactPayload: {
            identifier: 'growth-company-research-html-task-research-1',
            title: 'AI Finance Research',
            type: 'text/html',
            content: '',
          },
        },
        actions: [],
      },
    ];

    render(
      <MemoryRouter>
        <ToastProvider>
          <ExtAppCardHost cards={cards} onOpenArtifact={onOpenArtifact} />
        </ToastProvider>
      </MemoryRouter>
    );

    expect(screen.getByText('AI Finance Research - Grid')).toBeTruthy();
    expect(screen.getByText('AI Finance Research')).toBeTruthy();
    expect(screen.getAllByText('Artifact queued')).toHaveLength(2);
    expect(screen.queryByText('application/vnd.stimulir.grid+json')).toBeNull();
    expect(screen.queryByText('text/html')).toBeNull();

    fireEvent.click(screen.getByText('AI Finance Research - Grid'));
    expect(onOpenArtifact).toHaveBeenCalledWith(
      expect.objectContaining({
        identifier: 'growth-company-research-grid-task-research-1',
        type: 'application/vnd.stimulir.grid+json',
        content: '',
      })
    );
  });
});

describe('ExtAppCardHost email recipient collapse behavior', () => {
  beforeEach(() => {
    executeSpy.mockReset();
  });

  function renderEmailCard(cards: RuntimeExtAppCard[]) {
    return render(
      <MemoryRouter>
        <ToastProvider>
          <ExtAppCardHost cards={cards} />
        </ToastProvider>
      </MemoryRouter>
    );
  }

  it('keeps CC/BCC collapsed by default when there are no values', () => {
    const cards: RuntimeExtAppCard[] = [
      {
        invocationId: 'inv-email-1',
        scope: {
          businessProfileId: 'bp-1',
          opsDomain: 'growth_ops',
          mode: 'chat',
        },
        cardId: 'email:leo',
        type: 'pending_confirmation',
        status: 'active',
        title: 'Send email',
        payload: {},
        sections: [
          {
            id: 'email-recipients',
            title: 'Recipients',
            kind: 'form',
            fields: [
              { id: 'to_email', type: 'text', label: 'To', value: 'leo@example.com', required: true },
              { id: 'cc', type: 'text', label: 'CC', value: '', collapsible: true, collapsedByDefault: true },
              { id: 'bcc', type: 'text', label: 'BCC', value: '', collapsible: true, collapsedByDefault: true },
            ],
          },
        ],
        actions: [],
      },
    ];

    renderEmailCard(cards);

    expect(screen.getByRole('button', { name: 'Add CC / BCC' })).toBeTruthy();
    expect(screen.queryByDisplayValue('cc@example.com')).toBeNull();
    expect(screen.queryByText('CC')).toBeNull();
    expect(screen.queryByText('BCC')).toBeNull();
  });

  it('re-collapses CC/BCC when the same card updates back to empty values', () => {
    const baseCard: RuntimeExtAppCard = {
      invocationId: 'inv-email-2',
      scope: {
        businessProfileId: 'bp-1',
        opsDomain: 'growth_ops',
        mode: 'chat',
      },
      cardId: 'email:leo',
      type: 'pending_confirmation',
      status: 'active',
      title: 'Send email',
      payload: {},
      sections: [
        {
          id: 'email-recipients',
          title: 'Recipients',
          kind: 'form',
          fields: [
            { id: 'to_email', type: 'text', label: 'To', value: 'leo@example.com', required: true },
            { id: 'cc', type: 'text', label: 'CC', value: 'ops@example.com', collapsible: true, collapsedByDefault: false },
            { id: 'bcc', type: 'text', label: 'BCC', value: '', collapsible: true, collapsedByDefault: true },
          ],
        },
      ],
      actions: [],
    };

    const { rerender } = renderEmailCard([baseCard]);
    expect(screen.getByDisplayValue('ops@example.com')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Hide CC / BCC' })).toBeTruthy();

    const updatedCard: RuntimeExtAppCard = {
      ...baseCard,
      sections: [
        {
          id: 'email-recipients',
          title: 'Recipients',
          kind: 'form',
          fields: [
            { id: 'to_email', type: 'text', label: 'To', value: 'leo@example.com', required: true },
            { id: 'cc', type: 'text', label: 'CC', value: '', collapsible: true, collapsedByDefault: true },
            { id: 'bcc', type: 'text', label: 'BCC', value: '', collapsible: true, collapsedByDefault: true },
          ],
        },
      ],
    };

    rerender(
      <MemoryRouter>
        <ToastProvider>
          <ExtAppCardHost cards={[updatedCard]} />
        </ToastProvider>
      </MemoryRouter>
    );

    expect(screen.getByRole('button', { name: 'Add CC / BCC' })).toBeTruthy();
    expect(screen.queryByDisplayValue('ops@example.com')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Hide CC / BCC' })).toBeNull();
  });

  it('renders the email body editor with a larger resizable textarea', () => {
    const cards: RuntimeExtAppCard[] = [
      {
        invocationId: 'inv-email-3',
        scope: {
          businessProfileId: 'bp-1',
          opsDomain: 'growth_ops',
          mode: 'chat',
        },
        cardId: 'email:body',
        type: 'pending_confirmation',
        status: 'active',
        title: 'Send email',
        payload: {},
        sections: [
          {
            id: 'email-compose',
            title: 'Compose',
            kind: 'form',
            fields: [
              { id: 'subject', type: 'text', label: 'Subject', value: 'Follow-up', required: true },
              {
                id: 'body',
                type: 'textarea',
                label: 'Body',
                value: 'Hi Arthur,\n\nFollowing up on the onboarding timeline.\n\nKind regards,\nTosin',
                rows: 12,
                resize: 'vertical',
              },
            ],
          },
        ],
        actions: [],
      },
    ];

    renderEmailCard(cards);

    const textarea = screen.getByRole('textbox', { name: 'Body' }) as HTMLTextAreaElement;
    expect(textarea.rows).toBe(12);
    expect(textarea.className).toContain('min-h-[220px]');
    expect(textarea.className).toContain('resize-y');
  });
});

describe('ExtAppCardHost Google Calendar pending confirmation card', () => {
  function renderCalendarCard(cards: RuntimeExtAppCard[]) {
    return render(
      <MemoryRouter>
        <ToastProvider>
          <ExtAppCardHost cards={cards} />
        </ToastProvider>
      </MemoryRouter>
    );
  }

  it('renders editable calendar event fields for pending confirmation', () => {
    const cards: RuntimeExtAppCard[] = [
      {
        invocationId: 'inv-calendar-1',
        scope: {
          businessProfileId: 'bp-1',
          opsDomain: 'engineering_ops',
          mode: 'chat',
        },
        cardId: 'confirm:inv-calendar-1',
        type: 'pending_confirmation',
        status: 'active',
        title: 'Create event: Weekly sync',
        subtitle: 'Weekly sync',
        payload: {},
        sections: [
          {
            id: 'calendar-event-main',
            title: 'Event details',
            kind: 'form',
            fields: [
              { id: 'title', type: 'text', label: 'Title', value: 'Weekly sync', required: true },
              { id: 'start', type: 'text', label: 'Start', value: '2026-04-14T09:00:00+01:00', required: true },
              { id: 'end', type: 'text', label: 'End', value: '2026-04-14T09:30:00+01:00', required: true },
              { id: 'timezone', type: 'text', label: 'Timezone', value: 'Europe/London' },
            ],
          },
          {
            id: 'calendar-event-notes',
            title: 'Notes and attendees',
            kind: 'form',
            fields: [
              { id: 'attendees', type: 'textarea', label: 'Attendees', value: 'alex@example.com\nsam@example.com' },
              { id: 'description', type: 'textarea', label: 'Description', value: 'Agenda here' },
            ],
          },
        ],
        actions: [],
      },
    ];

    renderCalendarCard(cards);

    expect(screen.getByDisplayValue('Weekly sync')).toBeTruthy();
    expect(screen.getByDisplayValue('2026-04-14T09:00:00+01:00')).toBeTruthy();
    expect(screen.getByDisplayValue('Europe/London')).toBeTruthy();
    expect((screen.getByRole('textbox', { name: 'Attendees' }) as HTMLTextAreaElement).value).toBe('alex@example.com\nsam@example.com');
    expect((screen.getByRole('textbox', { name: 'Description' }) as HTMLTextAreaElement).value).toBe('Agenda here');
  });
});
