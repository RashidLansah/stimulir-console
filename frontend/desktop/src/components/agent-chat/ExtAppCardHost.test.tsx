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
          <ExtAppCardHost cards={cards} />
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
});
