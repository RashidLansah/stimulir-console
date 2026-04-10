import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

const useAuthMock = vi.hoisted(() => vi.fn());
const getActiveImpersonationSessionMock = vi.hoisted(() => vi.fn());

vi.mock('@/lib/auth/auth-context', () => ({
  useAuth: () => useAuthMock(),
}));

vi.mock('@/lib/auth/impersonation', () => ({
  getActiveImpersonationSession: (...args: unknown[]) => getActiveImpersonationSessionMock(...args),
  IMPERSONATION_CHANGE_EVENT: 'stimulir-impersonation-change',
}));

import { UserProfile } from './UserProfile';

describe('UserProfile impersonation state', () => {
  beforeEach(() => {
    useAuthMock.mockReturnValue({
      user: {
        id: 'admin-1',
        email: 'tosi-n@stimulir.com',
        is_superadmin: true,
        user_metadata: {},
      },
      signOut: vi.fn(),
    });
    getActiveImpersonationSessionMock.mockReturnValue({
      adminUserId: 'admin-1',
      userId: 'member-1',
      email: 'hairbypribodunke@gmail.com',
      fullName: null,
      startedAt: '2026-04-10T08:00:00Z',
      previousProfileId: 'bp-admin',
    });
  });

  it('shows the impersonated identity in the user menu while viewing as another account', async () => {
    render(
      <MemoryRouter>
        <UserProfile />
      </MemoryRouter>
    );

    fireEvent.click(screen.getByRole('button'));

    expect(await screen.findByText('hairbypribodunke@gmail.com')).toBeTruthy();
    expect(screen.getByText('Viewing As')).toBeTruthy();
    expect(screen.getByText('Signed in as tosi-n@stimulir.com')).toBeTruthy();
  });
});
