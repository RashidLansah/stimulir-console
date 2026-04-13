import { describe, expect, it } from 'vitest'

import {
  buildWorkspaceTutorTargets,
  isTutorEligibleThreadType,
  WORKSPACE_TUTOR_TARGET_IDS,
  workspaceTutorPromptTargetId,
} from '@/lib/workspace-tutor'

describe('workspace tutor helpers', () => {
  it('marks workspace and setup threads as tutor-eligible', () => {
    expect(isTutorEligibleThreadType('setup_thread')).toBe(true)
    expect(isTutorEligibleThreadType('month_workspace')).toBe(true)
    expect(isTutorEligibleThreadType('task_thread')).toBe(true)
    expect(isTutorEligibleThreadType('unknown')).toBe(false)
  })

  it('builds prompt-chip tutor targets plus the composer target', () => {
    const targets = buildWorkspaceTutorTargets([
      {
        key: 'confirm-business-profile',
        label: 'Confirm business profile',
        prompt: 'Help me complete onboarding.',
        action_type: 'open_business_profile_confirm',
      },
      {
        key: 'connect-first-integration',
        label: 'Connect first integration',
        prompt: 'Help me connect a source.',
      },
      {
        key: 'run-first-task',
        label: 'Choose first task',
        prompt: 'Show me the fastest first task.',
        action_type: 'open_first_task_launcher',
      },
    ])

    expect(targets[0]?.id).toBe(WORKSPACE_TUTOR_TARGET_IDS.composer)
    expect(targets.map((target) => target.id)).toContain(workspaceTutorPromptTargetId('confirm-business-profile'))
    expect(targets.map((target) => target.step)).toContain('business_profile_confirm')
    expect(targets.map((target) => target.step)).toContain('integration_connect')
    expect(targets.map((target) => target.step)).toContain('first_task')
  })
})
