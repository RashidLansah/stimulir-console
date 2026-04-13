import { describe, expect, it } from 'vitest'

import { shouldAutoStartTutorVoiceSession } from '@/lib/voice/tutor-mode'

describe('shouldAutoStartTutorVoiceSession', () => {
  it('starts when explicit voice autostart is requested', () => {
    expect(
      shouldAutoStartTutorVoiceSession({
        explicitAutoStartVoice: true,
        threadType: 'task_thread',
        tutorModeEnabled: false,
        voiceModeVisible: false,
      }),
    ).toBe(true)
  })

  it('starts setup tutor voice when tutor mode is enabled and voice is visible', () => {
    expect(
      shouldAutoStartTutorVoiceSession({
        threadType: 'setup_thread',
        tutorModeEnabled: true,
        voiceModeVisible: true,
      }),
    ).toBe(true)
  })

  it('starts workspace tutor voice when tutor mode is enabled and voice is visible', () => {
    expect(
      shouldAutoStartTutorVoiceSession({
        threadType: 'month_workspace',
        tutorModeEnabled: true,
        voiceModeVisible: true,
      }),
    ).toBe(true)
  })

  it('does not start for ineligible threads without explicit voice autostart', () => {
    expect(
      shouldAutoStartTutorVoiceSession({
        threadType: 'unknown',
        tutorModeEnabled: true,
        voiceModeVisible: true,
      }),
    ).toBe(false)
  })

  it('does not start when tutor mode is enabled but voice is not available', () => {
    expect(
      shouldAutoStartTutorVoiceSession({
        threadType: 'setup_thread',
        tutorModeEnabled: true,
        voiceModeVisible: false,
      }),
    ).toBe(false)
  })
})
