import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { SetupFlowCards } from './SetupFlowCards';

const capabilitiesExecuteSpy = vi.hoisted(() => vi.fn());
const updateUserMetadataSpy = vi.hoisted(() => vi.fn(async () => undefined));
const completePlanOnboardingSpy = vi.hoisted(() => vi.fn(async () => undefined));
const refreshProfilesSpy = vi.hoisted(() => vi.fn(async () => undefined));
const setActiveProfileSpy = vi.hoisted(() => vi.fn());
const addToastSpy = vi.hoisted(() => vi.fn());
const confirmSpy = vi.hoisted(() => vi.fn(async () => true));
const listProductsSpy = vi.hoisted(() => vi.fn(async () => []));
const getCustomerSpy = vi.hoisted(() => vi.fn(async () => ({ customer: null })));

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

vi.mock('@/lib/api/billing', () => ({
  billingApi: {
    listProducts: listProductsSpy,
    getCustomer: getCustomerSpy,
  },
}));

vi.mock('@/lib/auth/auth-context', () => ({
  useAuth: vi.fn(() => ({
    user: {
      id: 'user-1',
      email: 'user@example.com',
      signup_status: 'approved',
      signup_business_name: 'Pribodunke Hair',
      signup_industry: 'Beauty',
      signup_requested_at: '2026-04-12T16:00:00Z',
      user_metadata: { full_name: 'Pribodunke Hair' },
    },
    updateUserMetadata: updateUserMetadataSpy,
    completePlanOnboarding: completePlanOnboardingSpy,
  })),
  hasCompletedPlanOnboarding: vi.fn(() => false),
  hasCompletedFreeTierBootstrap: vi.fn(() => false),
}));

vi.mock('@/lib/business-context', () => ({
  useBusiness: vi.fn(() => ({
    activeProfile: {
      id: 'bp-1',
      name: 'Pribodunke Hair',
      industry: 'Beauty',
      metadata: {
        setup_draft: true,
        onboarding_status: 'draft',
      },
      integrations: [],
    },
    profiles: [
      {
        id: 'bp-1',
        name: 'Pribodunke Hair',
        industry: 'Beauty',
        metadata: {
          setup_draft: true,
          onboarding_status: 'draft',
        },
        integrations: [],
      },
    ],
    loading: false,
    refreshProfiles: refreshProfilesSpy,
    setActiveProfile: setActiveProfileSpy,
  })),
}));

vi.mock('@/components/ui/toaster', () => ({
  useToast: vi.fn(() => ({
    addToast: addToastSpy,
  })),
}));

vi.mock('@/components/ui/app-dialog', () => ({
  useAppDialog: vi.fn(() => ({
    confirm: confirmSpy,
  })),
}));

vi.mock('@/lib/api/client', () => ({
  default: {
    post: vi.fn(async () => ({ data: { success: true } })),
  },
}));

describe('SetupFlowCards business profile confirmation', () => {
  beforeEach(() => {
    capabilitiesExecuteSpy.mockReset();
    updateUserMetadataSpy.mockClear();
    completePlanOnboardingSpy.mockClear();
    refreshProfilesSpy.mockClear();
    setActiveProfileSpy.mockClear();
    addToastSpy.mockClear();
    confirmSpy.mockClear();
    listProductsSpy.mockClear();
    getCustomerSpy.mockClear();

    capabilitiesExecuteSpy.mockResolvedValue({
      invocationId: 'inv-setup-profile',
      result: {
        success: true,
        cards: [
          {
            cardId: 'business-profile:bp-1',
            type: 'business_profile_confirm',
            status: 'active',
            title: 'Confirm business profile',
            payload: {
              profileId: 'bp-1',
              name: 'Pribodunke Hair',
              industry: 'Beauty',
            },
            sections: [],
            actions: [],
          },
        ],
        uiActions: [],
      },
    });
  });

  it('hydrates the ext-app confirmation card and does not render a local save-profile form', async () => {
    const extAppCardsSpy = vi.fn();

    render(
      <SetupFlowCards
        sessionId="setup-session-1"
        onEnterWorkspace={vi.fn()}
        onExtAppCards={extAppCardsSpy}
      />
    );

    await waitFor(() => {
      expect(capabilitiesExecuteSpy).toHaveBeenCalledWith(
        expect.objectContaining({
          key: 'get_business_profile_confirmation_card',
          args: expect.objectContaining({
            profileId: 'bp-1',
          }),
        })
      );
    });

    await waitFor(() => {
      expect(extAppCardsSpy).toHaveBeenCalledWith(
        expect.arrayContaining([
          expect.objectContaining({
            type: 'business_profile_confirm',
            title: 'Confirm business profile',
          }),
        ])
      );
    });

    expect(screen.queryByText('Save profile')).toBeNull();
    expect(screen.queryByRole('textbox', { name: /business name/i })).toBeNull();
    expect(screen.getByText('Review and save this draft in the confirmation mini-app below.')).toBeTruthy();
  });
});
