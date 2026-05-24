import { queryClient, clearPersistedQueryCache } from '@/lib/query/client';
import {
  chatStorageNamespaceForImpersonation,
  clearChatStorageForNamespace,
  purgeLegacyChatStorage,
} from '@/lib/agent-chat/chat-storage';

export interface ImpersonationSession {
  adminUserId: string;
  userId: string;
  email: string;
  fullName: string | null;
  startedAt: string;
  previousProfileId?: string | null;
}

export const IMPERSONATION_STORAGE_KEY = 'stimulir_impersonation_session';
export const IMPERSONATION_CHANGE_EVENT = 'stimulir-impersonation-change';
export const IMPERSONATION_HEADER_NAME = 'X-Impersonate-User-Id';
export const ACTIVE_PROFILE_STORAGE_KEY = 'stimulir_active_profile_id';

const BUSINESS_CONTEXT_CACHE_PREFIX = 'stimulir:business_context:v1:';

const IMPERSONATION_EXCLUDED_PATH_PREFIXES = [
  '/api/v1/admin/',
  '/api/v1/users/',
  '/api/v1/notification-endpoints/',
  '/api/v1/notification-preferences/',
];

function normalizeString(value: unknown): string {
  return typeof value === 'string' ? value.trim() : '';
}

function writeActiveProfileId(profileId: string | null | undefined): void {
  if (typeof window === 'undefined') return;
  const normalizedProfileId = normalizeString(profileId);
  if (normalizedProfileId) {
    localStorage.setItem(ACTIVE_PROFILE_STORAGE_KEY, normalizedProfileId);
    return;
  }
  localStorage.removeItem(ACTIVE_PROFILE_STORAGE_KEY);
}

function clearCachedBusinessContext(userId: string | null | undefined): void {
  if (typeof window === 'undefined') return;
  const normalizedUserId = normalizeString(userId);
  if (!normalizedUserId) return;
  const prefix = `${BUSINESS_CONTEXT_CACHE_PREFIX}${normalizedUserId}`;
  const keysToDelete: string[] = [];
  for (let index = 0; index < localStorage.length; index += 1) {
    const key = localStorage.key(index);
    if (!key || (key !== prefix && !key.startsWith(`${prefix}:`))) continue;
    keysToDelete.push(key);
  }
  for (const key of keysToDelete) {
    localStorage.removeItem(key);
  }
}

function clearImpersonationRuntimeCaches(): void {
  queryClient.removeQueries({ queryKey: ['ops-bootstrap'] });
  clearPersistedQueryCache();
}

export function readImpersonationSession(): ImpersonationSession | null {
  if (typeof window === 'undefined') return null;
  try {
    const raw = localStorage.getItem(IMPERSONATION_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<ImpersonationSession> | null;
    if (!parsed || typeof parsed !== 'object') return null;

    const adminUserId = normalizeString(parsed.adminUserId);
    const userId = normalizeString(parsed.userId);
    const email = normalizeString(parsed.email);
    const startedAt = normalizeString(parsed.startedAt);
    if (!adminUserId || !userId || !email || !startedAt) return null;

    return {
      adminUserId,
      userId,
      email,
      fullName: typeof parsed.fullName === 'string' && parsed.fullName.trim() ? parsed.fullName.trim() : null,
      startedAt,
      previousProfileId: normalizeString(parsed.previousProfileId) || null,
    };
  } catch {
    return null;
  }
}

export function getActiveImpersonationSession(adminUserId?: string | null): ImpersonationSession | null {
  const session = readImpersonationSession();
  if (!session) return null;
  const normalizedAdminUserId = normalizeString(adminUserId);
  if (!normalizedAdminUserId || session.adminUserId !== normalizedAdminUserId) {
    return null;
  }
  return session;
}

function emitImpersonationChange(session: ImpersonationSession | null): void {
  if (typeof window === 'undefined') return;
  window.dispatchEvent(new CustomEvent(IMPERSONATION_CHANGE_EVENT, { detail: session }));
}

export function setImpersonationSession(session: ImpersonationSession): void {
  if (typeof window === 'undefined') return;
  const normalizedSession: ImpersonationSession = {
    ...session,
    previousProfileId: normalizeString(session.previousProfileId) || null,
  };
  // Drop any stale chats from a previous impersonation cycle of the same target
  // before switching the active namespace. This keeps each support session
  // isolated from the next and prevents cross-tenant content lingering.
  purgeLegacyChatStorage();
  const impersonationNamespace = chatStorageNamespaceForImpersonation(
    normalizedSession.adminUserId,
    normalizedSession.userId,
  );
  clearChatStorageForNamespace(impersonationNamespace);
  clearCachedBusinessContext(normalizedSession.adminUserId);
  clearCachedBusinessContext(normalizedSession.userId);
  clearImpersonationRuntimeCaches();
  localStorage.setItem(IMPERSONATION_STORAGE_KEY, JSON.stringify(normalizedSession));
  emitImpersonationChange(normalizedSession);
}

export function clearImpersonationSession(options?: { restoreProfile?: boolean }): void {
  if (typeof window === 'undefined') return;
  const session = readImpersonationSession();
  if (options?.restoreProfile) {
    writeActiveProfileId(session?.previousProfileId ?? null);
  }
  // Wipe chats accumulated under this impersonation namespace so they don't
  // resurface if the staff member impersonates the same target again.
  if (session?.adminUserId && session?.userId) {
    const impersonationNamespace = chatStorageNamespaceForImpersonation(
      session.adminUserId,
      session.userId,
    );
    clearChatStorageForNamespace(impersonationNamespace);
  }
  clearCachedBusinessContext(session?.adminUserId);
  clearCachedBusinessContext(session?.userId);
  clearImpersonationRuntimeCaches();
  localStorage.removeItem(IMPERSONATION_STORAGE_KEY);
  emitImpersonationChange(null);
}

export function shouldAttachImpersonationToPath(pathname: string): boolean {
  const normalizedPath = normalizeString(pathname);
  if (!normalizedPath || !normalizedPath.startsWith('/api/')) return false;
  return !IMPERSONATION_EXCLUDED_PATH_PREFIXES.some((prefix) => normalizedPath.startsWith(prefix));
}
