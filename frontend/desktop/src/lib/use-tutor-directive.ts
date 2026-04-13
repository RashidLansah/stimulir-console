import { useMemo } from 'react';
import type { VoiceTutorState, VoiceTutorAction } from '@/lib/agent-session/agui-state';
import type { SetupStepDescriptor } from '@/lib/onboarding';
import { isDraftBusinessProfile } from '@/lib/onboarding';
import { isTutorEligibleThreadType } from '@/lib/workspace-tutor';
import type { BusinessProfile } from '@/components/profile/BusinessProfileCard';

interface TutorTarget {
  id: string;
  step: string;
  kind: 'section' | 'control';
  actionHint?: string;
  [key: string]: unknown;
}

interface TutorDirectiveInput {
  enabled: boolean;
  threadType: string | null | undefined;
  setupChecklist?: SetupStepDescriptor[] | null;
  businessProfile: BusinessProfile | null;
  targets: Array<Record<string, any>> | null | undefined;
  voiceTutor?: VoiceTutorState | null;
  skippedTargetIds?: Set<string>;
}

function findTarget(
  targets: TutorTarget[],
  step: string,
  kind?: 'section' | 'control',
  keywords?: string[],
): string | null {
  let fallback: string | null = null;
  for (const t of targets) {
    if (t.step !== step) continue;
    const id = String(t.id || '').trim();
    if (!id) continue;
    if (kind && t.kind === kind && !fallback) fallback = id;
    if (kind && t.kind !== kind) continue;
    if (keywords?.length) {
      const haystack = [id, t.actionHint || ''].join(' ').toLowerCase();
      if (!keywords.every((kw) => haystack.includes(kw))) continue;
    }
    return id;
  }
  return fallback;
}

function state(
  targetId: string | null,
  instruction: string,
  action: VoiceTutorAction,
  offsetX = 0,
  offsetY = 0,
  padding = 14,
): VoiceTutorState {
  return {
    visible: Boolean(targetId),
    targetId,
    instruction,
    action,
    offsetX,
    offsetY,
    spotlightPadding: padding,
  };
}

function resolveSetup(
  targets: TutorTarget[],
  checklist: SetupStepDescriptor[],
  profile: BusinessProfile | null,
): VoiceTutorState | null {
  const stepMap = new Map(checklist.map((s) => [s.type, s]));

  const bpc = stepMap.get('business_profile_confirm');
  if (!bpc || bpc.status !== 'complete') {
    const name = String(profile?.name || '').trim();
    const industry = String(profile?.industry || '').trim();
    if (!name) {
      return state(
        findTarget(targets, 'business_profile_confirm', 'control', ['name']),
        'Type the business name first.',
        'type',
      );
    }
    if (!industry) {
      return state(
        findTarget(targets, 'business_profile_confirm', 'control', ['industry']),
        'Add the industry next.',
        'type',
      );
    }
    return state(
      findTarget(targets, 'business_profile_confirm', 'control', ['confirm']) ||
        findTarget(targets, 'business_profile_confirm', 'section'),
      'Confirm the profile to continue.',
      'click',
      6,
      4,
    );
  }

  const goal = stepMap.get('onboarding_goal_select');
  if (!goal || goal.status !== 'complete') {
    return state(
      findTarget(targets, 'onboarding_goal_select', 'control') ||
        findTarget(targets, 'onboarding_goal_select', 'section'),
      'Pick the main goal for this workspace.',
      'click',
    );
  }

  const domain = stepMap.get('domain_preferences');
  if (!domain || domain.status !== 'complete') {
    const domainTarget =
      findTarget(targets, 'domain_preferences', 'control', ['save']) ||
      findTarget(targets, 'domain_preferences', 'control') ||
      findTarget(targets, 'domain_preferences', 'section');
    return state(domainTarget, 'Choose the default workspace.', 'click', 6, 4);
  }

  const enter = stepMap.get('enter_workspace');
  if (!enter || enter.status !== 'complete') {
    return state(
      findTarget(targets, 'enter_workspace', 'control', ['enter']) ||
        findTarget(targets, 'enter_workspace', 'section'),
      'Enter the workspace when you\'re ready.',
      'click',
      8,
      6,
    );
  }

  return null;
}

function resolveWorkspace(
  targets: TutorTarget[],
  profile: BusinessProfile | null,
): VoiceTutorState | null {
  const composer = findTarget(targets, 'composer', 'control');

  if (isDraftBusinessProfile(profile)) {
    return state(
      findTarget(targets, 'business_profile_confirm', 'control') || composer,
      'Start with the business profile prompt.',
      findTarget(targets, 'business_profile_confirm', 'control') ? 'click' : 'type',
    );
  }

  const hasIntegrations = (profile?.integrations ?? []).some(
    (i) => i && i.status === 'active',
  );
  if (!hasIntegrations) {
    const intTarget = findTarget(targets, 'integration_connect', 'control');
    if (intTarget) {
      return state(intTarget, 'Connect your first integration.', 'click');
    }
  }

  const firstTask = findTarget(targets, 'first_task', 'control');
  if (firstTask) {
    return state(firstTask, 'Run your first task from here.', 'click');
  }

  const prompt = findTarget(targets, 'prompt_example', 'control');
  if (prompt) {
    return state(prompt, 'Start with one of the example prompts.', 'click');
  }

  if (composer) {
    return state(composer, 'Ask directly in chat.', 'type');
  }

  return null;
}

export function useTutorDirective(input: TutorDirectiveInput): VoiceTutorState | null {
  const {
    enabled,
    threadType,
    setupChecklist,
    businessProfile,
    targets,
    voiceTutor,
    skippedTargetIds,
  } = input;

  return useMemo(() => {
    if (voiceTutor?.visible && voiceTutor.targetId) return voiceTutor;
    if (!enabled) return null;

    const normalized = String(threadType || '').trim().toLowerCase();
    const rawTargets = targets ?? [];
    const skipped = skippedTargetIds ?? new Set<string>();
    const targetList: TutorTarget[] = rawTargets
      .filter((t): t is Record<string, any> & TutorTarget => Boolean(t?.id && t?.step && t?.kind))
      .filter((t) => !skipped.has(String(t.id)))
      .map((t) => ({ id: String(t.id), step: String(t.step), kind: t.kind as 'section' | 'control', actionHint: t.actionHint ? String(t.actionHint) : undefined }));
    if (!targetList.length) return null;

    if (normalized === 'setup_thread') {
      const checklist = Array.isArray(setupChecklist) ? setupChecklist : [];
      if (!checklist.length) return null;
      return resolveSetup(targetList, checklist, businessProfile);
    }

    if (!isTutorEligibleThreadType(normalized)) return null;
    return resolveWorkspace(targetList, businessProfile);
  }, [enabled, threadType, setupChecklist, businessProfile, targets, voiceTutor, skippedTargetIds]);
}
