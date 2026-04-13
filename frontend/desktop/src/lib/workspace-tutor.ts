import type { OpsEmptyStatePrompt } from '@/lib/api/ops-bootstrap'

export const WORKSPACE_TUTOR_TARGET_IDS = {
  composer: 'workspace.chat.composer',
} as const

export interface WorkspaceTutorTargetDescriptor {
  id: string
  label: string
  step: string
  kind: 'section' | 'control'
  actionHint?: string
}

export function workspaceTutorPromptTargetId(key: string): string {
  const normalized = String(key || '')
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')

  return `workspace.prompt.${normalized || 'suggested'}`
}

export function isTutorEligibleThreadType(threadType?: string | null): boolean {
  const normalized = String(threadType || '').trim().toLowerCase()
  return normalized === 'setup_thread' || normalized === 'month_workspace' || normalized === 'task_thread' || normalized === 'task_list_thread'
}

export function resolveWorkspacePromptTutorStep(prompt: OpsEmptyStatePrompt): string {
  const actionType = String(prompt.action_type || 'prefill_prompt').trim().toLowerCase()
  const key = String(prompt.key || '').trim().toLowerCase()

  if (actionType === 'open_business_profile_confirm') return 'business_profile_confirm'
  if (actionType === 'open_first_task_launcher') return 'first_task'
  if (key === 'connect-first-integration') return 'integration_connect'
  return 'prompt_example'
}

export function buildWorkspaceTutorTargets(prompts: OpsEmptyStatePrompt[]): WorkspaceTutorTargetDescriptor[] {
  const targets: WorkspaceTutorTargetDescriptor[] = [
    {
      id: WORKSPACE_TUTOR_TARGET_IDS.composer,
      label: 'Workspace chat composer',
      step: 'composer',
      kind: 'control',
      actionHint: 'type directly in the workspace chat composer',
    },
  ]

  for (const prompt of prompts) {
    const key = String(prompt.key || '').trim()
    const label = String(prompt.label || '').trim()
    if (!key || !label) continue
    targets.push({
      id: workspaceTutorPromptTargetId(key),
      label: `${label} prompt`,
      step: resolveWorkspacePromptTutorStep(prompt),
      kind: 'control',
      actionHint: key,
    })
  }

  return targets
}
