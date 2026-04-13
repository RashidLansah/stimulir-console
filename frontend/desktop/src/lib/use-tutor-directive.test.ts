import { renderHook } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { useTutorDirective } from '@/lib/use-tutor-directive';
import { SETUP_TUTOR_TARGETS } from '@/lib/onboarding-tutor';
import type { SetupStepDescriptor } from '@/lib/onboarding';
import type { BusinessProfile } from '@/components/profile/BusinessProfileCard';

function makeProfile(overrides: Partial<BusinessProfile> = {}): BusinessProfile {
  return {
    id: 'bp-1',
    name: 'Acme Corp',
    industry: 'Tech',
    metadata: {},
    vendor_patterns: {},
    approval_workflows: {},
    entity_mappings: {},
    context_patterns: {},
    created_at: '',
    updated_at: '',
    version: 1,
    ...overrides,
  };
}

function makeChecklist(statuses: Record<string, 'pending' | 'complete'>): SetupStepDescriptor[] {
  return Object.entries(statuses).map(([type, status]) => ({
    type: type as SetupStepDescriptor['type'],
    status,
    payload: {},
    requiresConfirmation: false,
  }));
}

const setupTargets = SETUP_TUTOR_TARGETS as unknown as Array<Record<string, any>>;

describe('useTutorDirective', () => {
  it('returns null when disabled', () => {
    const { result } = renderHook(() =>
      useTutorDirective({
        enabled: false,
        threadType: 'setup_thread',
        setupChecklist: makeChecklist({ business_profile_confirm: 'pending' }),
        businessProfile: makeProfile({ name: '' }),
        targets: setupTargets,
      }),
    );
    expect(result.current).toBeNull();
  });

  it('returns null for non-eligible thread type', () => {
    const { result } = renderHook(() =>
      useTutorDirective({
        enabled: true,
        threadType: 'other_thread',
        businessProfile: makeProfile(),
        targets: setupTargets,
      }),
    );
    expect(result.current).toBeNull();
  });

  it('points at business name input when name missing in setup', () => {
    const { result } = renderHook(() =>
      useTutorDirective({
        enabled: true,
        threadType: 'setup_thread',
        setupChecklist: makeChecklist({ business_profile_confirm: 'pending' }),
        businessProfile: makeProfile({ name: '' }),
        targets: setupTargets,
      }),
    );
    expect(result.current).not.toBeNull();
    expect(result.current!.visible).toBe(true);
    expect(result.current!.targetId).toBe('setup.business_profile.name_input');
    expect(result.current!.action).toBe('type');
  });

  it('points at industry input when name present but industry missing', () => {
    const { result } = renderHook(() =>
      useTutorDirective({
        enabled: true,
        threadType: 'setup_thread',
        setupChecklist: makeChecklist({ business_profile_confirm: 'pending' }),
        businessProfile: makeProfile({ name: 'Acme', industry: '' }),
        targets: setupTargets,
      }),
    );
    expect(result.current!.targetId).toBe('setup.business_profile.industry_input');
    expect(result.current!.action).toBe('type');
  });

  it('points at confirm button when profile is filled but not confirmed', () => {
    const { result } = renderHook(() =>
      useTutorDirective({
        enabled: true,
        threadType: 'setup_thread',
        setupChecklist: makeChecklist({ business_profile_confirm: 'pending' }),
        businessProfile: makeProfile({ name: 'Acme', industry: 'Tech' }),
        targets: setupTargets,
      }),
    );
    expect(result.current!.targetId).toBe('setup.business_profile.confirm_button');
    expect(result.current!.action).toBe('click');
  });

  it('advances to goal selection after profile is confirmed', () => {
    const { result } = renderHook(() =>
      useTutorDirective({
        enabled: true,
        threadType: 'setup_thread',
        setupChecklist: makeChecklist({
          business_profile_confirm: 'complete',
          onboarding_goal_select: 'pending',
        }),
        businessProfile: makeProfile(),
        targets: setupTargets,
      }),
    );
    expect(result.current!.visible).toBe(true);
    expect(result.current!.instruction).toContain('goal');
  });

  it('points at enter workspace when other steps complete', () => {
    const { result } = renderHook(() =>
      useTutorDirective({
        enabled: true,
        threadType: 'setup_thread',
        setupChecklist: makeChecklist({
          business_profile_confirm: 'complete',
          onboarding_goal_select: 'complete',
          domain_preferences: 'complete',
          enter_workspace: 'pending',
        }),
        businessProfile: makeProfile(),
        targets: setupTargets,
      }),
    );
    expect(result.current!.targetId).toBe('setup.enter_workspace.button');
    expect(result.current!.action).toBe('click');
  });

  it('returns null when all setup steps complete', () => {
    const { result } = renderHook(() =>
      useTutorDirective({
        enabled: true,
        threadType: 'setup_thread',
        setupChecklist: makeChecklist({
          business_profile_confirm: 'complete',
          onboarding_goal_select: 'complete',
          domain_preferences: 'complete',
          enter_workspace: 'complete',
        }),
        businessProfile: makeProfile(),
        targets: setupTargets,
      }),
    );
    expect(result.current).toBeNull();
  });

  it('points at composer for workspace thread with complete profile', () => {
    const targets = [
      { id: 'workspace.chat.composer', step: 'composer', kind: 'control' },
    ];
    const { result } = renderHook(() =>
      useTutorDirective({
        enabled: true,
        threadType: 'month_workspace',
        businessProfile: makeProfile({ integrations: [{ provider: 'xero', status: 'active' }] }),
        targets,
      }),
    );
    expect(result.current!.targetId).toBe('workspace.chat.composer');
    expect(result.current!.action).toBe('type');
  });

  it('prefers voice tutor state when visible', () => {
    const voiceTutor = {
      visible: true,
      targetId: 'voice-override-target',
      instruction: 'Voice says do this',
      action: 'click' as const,
      offsetX: 0,
      offsetY: 0,
      spotlightPadding: 14,
    };
    const { result } = renderHook(() =>
      useTutorDirective({
        enabled: true,
        threadType: 'setup_thread',
        setupChecklist: makeChecklist({ business_profile_confirm: 'pending' }),
        businessProfile: makeProfile({ name: '' }),
        targets: setupTargets,
        voiceTutor,
      }),
    );
    expect(result.current).toBe(voiceTutor);
  });
});
