import { describe, expect, it } from 'vitest';
import type { SyncedUser } from '@/lib/auth/auth-context';
import type { BusinessProfile } from '@/components/profile/BusinessProfileCard';
import { getDefaultOpsDomain, resolveAppAccessPhase } from '@/lib/onboarding';

function makeUser(overrides?: Partial<SyncedUser>): SyncedUser {
  return {
    id: 'user-1',
    aud: 'authenticated',
    app_metadata: {},
    user_metadata: {},
    created_at: '2026-03-15T00:00:00.000Z',
    is_superadmin: false,
    signup_status: 'approved',
    signup_business_name: 'Acme',
    signup_industry: 'SaaS',
    signup_job_role: 'Founder',
    signup_requested_at: '2026-03-15T00:00:00.000Z',
    approval_requested_at: null,
    details_reminder_count: null,
    details_last_reminder_at: null,
    admin_nudge_count: null,
    admin_last_nudged_at: null,
    approved_by: null,
    approved_at: null,
    approval_notes: null,
    ...overrides,
  } as SyncedUser;
}

function makeProfile(overrides?: Partial<BusinessProfile>): BusinessProfile {
  return {
    id: 'profile-1',
    name: 'Acme',
    industry: 'SaaS',
    metadata: {},
    vendor_patterns: {},
    approval_workflows: {},
    entity_mappings: {},
    context_patterns: {},
    created_at: '2026-03-15T00:00:00.000Z',
    updated_at: '2026-03-15T00:00:00.000Z',
    version: 1,
    ...overrides,
  };
}

describe('onboarding access phase', () => {
  it('returns needs_details for pending approvals missing required business fields', () => {
    const user = makeUser({
      signup_status: 'pending_approval',
      signup_business_name: null,
      signup_industry: null,
      signup_job_role: null,
    });

    expect(
      resolveAppAccessPhase({
        user,
        profiles: [],
        featureEnabled: true,
      })
    ).toBe('needs_details');
  });

  it('returns needs_approval for pending approvals with completed details', () => {
    const user = makeUser({
      signup_status: 'pending_approval',
    });

    expect(
      resolveAppAccessPhase({
        user,
        profiles: [],
        featureEnabled: true,
      })
    ).toBe('needs_approval');
  });

  it('returns needs_setup for approved users without the setup checkpoint', () => {
    const user = makeUser({
      user_metadata: {
        signup_plan_selected_at: '2026-03-15T00:00:00.000Z',
      },
    });

    expect(
      resolveAppAccessPhase({
        user,
        profiles: [makeProfile({ metadata: { setup_draft: true } })],
        featureEnabled: true,
      })
    ).toBe('needs_setup');
  });

  it('returns ready after chat-first setup is completed', () => {
    const user = makeUser({
      user_metadata: {
        signup_plan_selected_at: '2026-03-15T00:00:00.000Z',
        default_ops_domain: 'growth',
        stimulir_setup_completed_at: '2026-03-15T01:00:00.000Z',
      },
    });

    expect(
      resolveAppAccessPhase({
        user,
        profiles: [makeProfile({ metadata: { setup_draft: true } })],
        featureEnabled: true,
      })
    ).toBe('ready');
    expect(getDefaultOpsDomain(user)).toBe('growth');
  });

  it('keeps legacy approved users ready when a non-draft profile and plan already exist', () => {
    const user = makeUser({
      user_metadata: {
        signup_plan_selected_at: '2026-03-15T00:00:00.000Z',
      },
    });

    expect(
      resolveAppAccessPhase({
        user,
        profiles: [makeProfile({ metadata: { onboarding_status: 'confirmed' } })],
        featureEnabled: true,
      })
    ).toBe('ready');
  });

  it('short-circuits to ready when the feature flag is disabled', () => {
    const user = makeUser({
      user_metadata: {},
    });

    expect(
      resolveAppAccessPhase({
        user,
        profiles: [],
        featureEnabled: false,
      })
    ).toBe('ready');
  });
});
