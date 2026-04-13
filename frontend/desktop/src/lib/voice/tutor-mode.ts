import { isTutorEligibleThreadType } from '@/lib/workspace-tutor'

export function shouldAutoStartTutorVoiceSession(input: {
  explicitAutoStartVoice?: boolean
  threadType?: string | null
  tutorModeEnabled?: boolean
  voiceModeVisible?: boolean
}): boolean {
  if (input.explicitAutoStartVoice) return true
  if (!input.voiceModeVisible) return false
  return isTutorEligibleThreadType(input.threadType) && Boolean(input.tutorModeEnabled)
}
