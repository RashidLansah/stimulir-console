import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mockUseAuth = vi.fn();
const mockUseBusiness = vi.fn();
let mockChatFirstOnboardingEnabled = false;

vi.mock('@/lib/auth/auth-context', () => ({
  useAuth: () => mockUseAuth(),
  hasCompletedPlanOnboarding: () => true,
}));

vi.mock('@/lib/business-context', () => ({
  useBusiness: () => mockUseBusiness(),
}));

vi.mock('@/lib/flags', () => ({
  isChatFirstOnboardingEnabled: () => mockChatFirstOnboardingEnabled,
}));

vi.mock('@/lib/hooks/useIsMobile', () => ({
  useIsMobile: () => false,
}));

vi.mock('@/lib/onboarding', () => ({
  getDefaultOpsWorkspace: () => 'finance',
  getDefaultOpsDomain: () => 'finance',
  resolveAppAccessPhase: () => 'ready',
}));

vi.mock('@/lib/ops/routing', () => ({
  resolveLastOpsLaunchPath: () => '/ops/finance/chat',
}));

vi.mock('@/components/auth/RequireMFA', () => ({
  RequireMFA: ({ children, enabled, requireEnrollment }: { children: React.ReactNode; enabled?: boolean; requireEnrollment?: boolean }) => (
    <div
      data-testid="require-mfa"
      data-enabled={String(enabled)}
      data-require-enrollment={String(requireEnrollment)}
    >
      {children}
    </div>
  ),
}));

import { RequireAuth } from './RequireAuth';

describe('RequireAuth', () => {
  beforeEach(() => {
    mockChatFirstOnboardingEnabled = false;
    mockUseAuth.mockReturnValue({
      user: { signup_status: 'approved' },
      loading: false,
      isSynced: true,
    });
  });

  it('disables the MFA gate when the active business profile does not require MFA', () => {
    mockUseBusiness.mockReturnValue({
      activeProfile: {
        id: 'bp-1',
        approval_workflows: { requires_mfa: false },
      },
      profiles: [],
      loading: false,
    });

    render(
      <MemoryRouter>
        <RequireAuth>
          <div>Protected content</div>
        </RequireAuth>
      </MemoryRouter>,
    );

    expect(screen.getByTestId('require-mfa').getAttribute('data-enabled')).toBe('false');
    expect(screen.getByTestId('require-mfa').getAttribute('data-require-enrollment')).toBe('false');
    expect(screen.getByText('Protected content')).toBeTruthy();
  });


  it('does not block approved users on the auth gate while business bootstrap is still loading', () => {
    mockChatFirstOnboardingEnabled = true;
    window.localStorage.setItem('stimulir_active_profile_id', 'bp-cached');
    mockUseBusiness.mockReturnValue({
      activeProfile: null,
      profiles: [],
      loading: true,
    });

    render(
      <MemoryRouter initialEntries={['/ops/engineering/chat']}>
        <RequireAuth>
          <div>Protected content</div>
        </RequireAuth>
      </MemoryRouter>,
    );

    expect(screen.getByText('Protected content')).toBeTruthy();
  });

  it('enables the MFA gate when the active business profile requires MFA', () => {
    mockUseBusiness.mockReturnValue({
      activeProfile: {
        id: 'bp-1',
        approval_workflows: { requires_mfa: true },
      },
      profiles: [],
      loading: false,
    });

    render(
      <MemoryRouter>
        <RequireAuth>
          <div>Protected content</div>
        </RequireAuth>
      </MemoryRouter>,
    );

    expect(screen.getByTestId('require-mfa').getAttribute('data-enabled')).toBe('true');
    expect(screen.getByTestId('require-mfa').getAttribute('data-require-enrollment')).toBe('true');
  });
});
