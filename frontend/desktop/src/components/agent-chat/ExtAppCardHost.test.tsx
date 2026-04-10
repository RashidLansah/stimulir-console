import { describe, expect, it, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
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
      invocationId: 'inv-1',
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
              industry: 'Salon',
            },
            sections: [
              {
                id: 'profile-summary',
                kind: 'summary',
                items: [
                  { label: 'Name', value: 'Better Company' },
                  { label: 'Industry', value: 'Salon' },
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
              { id: 'industry', type: 'text', label: 'Industry', value: '' },
            ],
          },
        ],
        actions: [{ id: 'save_profile', label: 'Save profile', kind: 'primary', eventType: 'submit' }],
      },
    ];

    render(
      <MemoryRouter>
        <ToastProvider>
          <ExtAppCardHost cards={cards} />
        </ToastProvider>
      </MemoryRouter>
    );

    const textboxes = screen.getAllByRole('textbox');
    fireEvent.change(textboxes[0], { target: { value: 'Better Company' } });
    fireEvent.change(textboxes[1], { target: { value: 'Salon' } });
    fireEvent.click(screen.getByText('Save profile'));

    expect(executeSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        key: 'update_business_profile',
        args: expect.objectContaining({
          profileId: 'bp-1',
          name: 'Better Company',
          industry: 'Salon',
          returnCard: true,
          returnCardInvocationId: 'inv-1',
        }),
      })
    );
  });
});
