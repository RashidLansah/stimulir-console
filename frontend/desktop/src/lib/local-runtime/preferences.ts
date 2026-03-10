export type LocalRuntimeExecutionTarget = 'cloud' | 'local_project'
export type LocalRuntimePermissionProfile = 'default' | 'full'
export type LocalRuntimeClientPlatform = 'desktop' | 'web' | 'mobile'

export const TASK_CHAT_EXEC_TARGET_KEY = 'stimulir_task_chat_exec_target_v1'
export const TASK_CHAT_PERMISSION_KEY = 'stimulir_task_chat_permission_profile_v1'
export const DEV_WORKER_PREFS_KEY = 'stimulir_dev_worker_prefs_v1'

export interface DeveloperWorkerPrefs {
  executionTarget: LocalRuntimeExecutionTarget
  permissionProfile: LocalRuntimePermissionProfile
  workspacePath: string
}

export interface StimulirDesktopPaths {
  home: string
  config: string
  runtime: string
  voice: string
  skills: string
  plugins: string
  logs: string
  localRuntimePrefs: string
  permissions: string
}

export interface DesktopSystemAccessApproval {
  approved: boolean
  workspacePath: string
  settingsOpened: boolean
  approvedAt: string | null
}

function getUserAgent(): string {
  return typeof navigator !== 'undefined' ? navigator.userAgent.toLowerCase() : ''
}

export function detectLocalRuntimeClientPlatform(): LocalRuntimeClientPlatform {
  const ua = getUserAgent()
  if (ua.includes('electron')) return 'desktop'
  if (ua.includes('iphone') || ua.includes('ipad') || ua.includes('android') || ua.includes('mobile')) return 'mobile'
  return 'web'
}

export function isElectronDesktopClient(): boolean {
  return detectLocalRuntimeClientPlatform() === 'desktop'
}

export function defaultExecutionTarget(): LocalRuntimeExecutionTarget {
  return isElectronDesktopClient() ? 'local_project' : 'cloud'
}

export function defaultPermissionProfile(): LocalRuntimePermissionProfile {
  return 'default'
}

export function defaultWorkspacePath(): string {
  return '/workspace'
}

export function isPlaceholderWorkspacePath(value: string | null | undefined): boolean {
  const normalized = String(value || '').trim()
  return normalized === '' || normalized === '/workspace' || normalized === '/'
}

export async function chooseDesktopWorkspace(): Promise<string | null> {
  const chooser = window.electron?.chooseWorkspace
  if (!chooser) return null
  try {
    return await chooser()
  } catch {
    return null
  }
}

export function readDeveloperWorkerPrefs(): DeveloperWorkerPrefs {
  const fallback: DeveloperWorkerPrefs = {
    executionTarget: defaultExecutionTarget(),
    permissionProfile: defaultPermissionProfile(),
    workspacePath: defaultWorkspacePath(),
  }

  try {
    const raw = localStorage.getItem(DEV_WORKER_PREFS_KEY)
    if (!raw) return fallback
    const parsed = JSON.parse(raw) as Partial<DeveloperWorkerPrefs>
    return {
      executionTarget:
        parsed.executionTarget === 'cloud' || parsed.executionTarget === 'local_project'
          ? parsed.executionTarget
          : fallback.executionTarget,
      permissionProfile:
        parsed.permissionProfile === 'default' || parsed.permissionProfile === 'full'
          ? parsed.permissionProfile
          : fallback.permissionProfile,
      workspacePath:
        typeof parsed.workspacePath === 'string' && parsed.workspacePath.trim()
          ? parsed.workspacePath.trim()
          : fallback.workspacePath,
    }
  } catch {
    return fallback
  }
}

export function writeDeveloperWorkerPrefs(next: Partial<DeveloperWorkerPrefs>): DeveloperWorkerPrefs {
  const current = readDeveloperWorkerPrefs()
  const merged: DeveloperWorkerPrefs = {
    ...current,
    ...next,
    workspacePath:
      typeof next.workspacePath === 'string' && next.workspacePath.trim()
        ? next.workspacePath.trim()
        : next.workspacePath === ''
          ? defaultWorkspacePath()
          : (next.workspacePath ?? current.workspacePath),
  }

  try {
    localStorage.setItem(DEV_WORKER_PREFS_KEY, JSON.stringify(merged))
  } catch {
    // Ignore storage write failures.
  }

  return merged
}

export async function hydrateDesktopLocalRuntimePrefs(): Promise<DeveloperWorkerPrefs | null> {
  const getter = window.electron?.getLocalRuntimePrefs
  if (!getter) return null
  try {
    const prefs = await getter()
    const merged = writeDeveloperWorkerPrefs({
      executionTarget: prefs.executionTarget,
      permissionProfile: prefs.permissionProfile,
      workspacePath: prefs.workspacePath,
    })
    return merged
  } catch {
    return null
  }
}

export async function persistDesktopLocalRuntimePrefs(next: Partial<DeveloperWorkerPrefs>): Promise<DeveloperWorkerPrefs> {
  const merged = writeDeveloperWorkerPrefs(next)
  const setter = window.electron?.setLocalRuntimePrefs
  if (!setter) return merged
  try {
    const persisted = await setter(next)
    return writeDeveloperWorkerPrefs({
      executionTarget: persisted.executionTarget,
      permissionProfile: persisted.permissionProfile,
      workspacePath: persisted.workspacePath,
    })
  } catch {
    return merged
  }
}

export async function getDesktopStimulirHomePaths(): Promise<StimulirDesktopPaths | null> {
  const getter = window.electron?.getStimulirHomePaths
  if (!getter) return null
  try {
    return await getter()
  } catch {
    return null
  }
}

export async function requestDesktopLocalSystemAccessApproval(
  workspacePath: string
): Promise<DesktopSystemAccessApproval | null> {
  const requester = window.electron?.requestLocalSystemAccessApproval
  if (!requester) return null
  try {
    return await requester(workspacePath)
  } catch {
    return null
  }
}

export function readTaskChatExecutionTarget(): LocalRuntimeExecutionTarget {
  try {
    const raw = localStorage.getItem(TASK_CHAT_EXEC_TARGET_KEY)
    if (raw === 'cloud' || raw === 'local_project') return raw
  } catch {
    // Ignore storage read failures.
  }
  return defaultExecutionTarget()
}

export function writeTaskChatExecutionTarget(value: LocalRuntimeExecutionTarget): void {
  try {
    localStorage.setItem(TASK_CHAT_EXEC_TARGET_KEY, value)
  } catch {
    // Ignore storage write failures.
  }
}

export function readTaskChatPermissionProfile(): LocalRuntimePermissionProfile {
  try {
    const raw = localStorage.getItem(TASK_CHAT_PERMISSION_KEY)
    if (raw === 'default' || raw === 'full') return raw
  } catch {
    // Ignore storage read failures.
  }
  return defaultPermissionProfile()
}

export function writeTaskChatPermissionProfile(value: LocalRuntimePermissionProfile): void {
  try {
    localStorage.setItem(TASK_CHAT_PERMISSION_KEY, value)
  } catch {
    // Ignore storage write failures.
  }
}
