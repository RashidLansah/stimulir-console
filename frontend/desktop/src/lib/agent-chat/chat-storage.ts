import { getRuntimeSession } from '@/lib/auth/runtime-session';

// Storage layout
//
// Chat data is partitioned by (real user, impersonation target) so cross-tenant
// content cannot accumulate in the same key. Stimulir staff impersonate tenant
// users for support; before this scoping, every impersonation wrote to a single
// global key, which surfaced as cross-tenant chats in the Inbox after switching
// impersonations or logging out/in.
//
// Keys:
//   stimulir_chat_sessions:<userId>                  — own sessions
//   stimulir_chat_sessions:<userId>:imp:<targetId>   — sessions written while
//                                                      impersonating targetId
//   stimulir_chat_messages:<namespace>:<sessionId>   — per-session messages
//
// The legacy non-scoped keys (`stimulir_chat_sessions`, `stimulir_chat_messages_*`)
// are deleted on first access — that data was not tenant-tagged and is unsafe
// to surface.

const SESSIONS_KEY_PREFIX = 'stimulir_chat_sessions:';
const MESSAGES_KEY_PREFIX = 'stimulir_chat_messages:';
const LEGACY_SESSIONS_KEY = 'stimulir_chat_sessions';
const LEGACY_MESSAGES_KEY_PREFIX = 'stimulir_chat_messages_';
const ANON_NAMESPACE = 'anon';

// Inlined to avoid an import cycle with auth/impersonation, which itself
// needs to call into this module to clear storage on transitions.
const IMPERSONATION_STORAGE_KEY = 'stimulir_impersonation_session';

interface StoredImpersonation {
  adminUserId?: unknown;
  userId?: unknown;
}

function readImpersonationTarget(currentUserId: string): string | null {
  if (typeof window === 'undefined') return null;
  try {
    const raw = localStorage.getItem(IMPERSONATION_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as StoredImpersonation | null;
    const adminUserId = String(parsed?.adminUserId || '').trim();
    const targetUserId = String(parsed?.userId || '').trim();
    if (!adminUserId || !targetUserId) return null;
    if (adminUserId !== currentUserId) return null;
    return targetUserId;
  } catch {
    return null;
  }
}

export function chatStorageNamespaceForImpersonation(
  adminUserId: string | null | undefined,
  impersonatedUserId: string | null | undefined,
): string {
  const admin = String(adminUserId || '').trim();
  const target = String(impersonatedUserId || '').trim();
  if (!admin || !target) return ANON_NAMESPACE;
  return `${admin}:imp:${target}`;
}

export function resolveChatStorageNamespace(): string {
  if (typeof window === 'undefined') return ANON_NAMESPACE;
  const session = getRuntimeSession();
  const realUserId = String(session?.user?.id || '').trim();
  if (!realUserId) return ANON_NAMESPACE;
  const target = readImpersonationTarget(realUserId);
  if (target) return chatStorageNamespaceForImpersonation(realUserId, target);
  return realUserId;
}

export function getChatSessionsKey(): string {
  return `${SESSIONS_KEY_PREFIX}${resolveChatStorageNamespace()}`;
}

export function getChatMessagesKey(sessionId: string): string {
  return `${MESSAGES_KEY_PREFIX}${resolveChatStorageNamespace()}:${sessionId}`;
}

let legacyPurgeDone = false;

export function purgeLegacyChatStorage(): void {
  if (legacyPurgeDone || typeof window === 'undefined') return;
  legacyPurgeDone = true;
  try {
    localStorage.removeItem(LEGACY_SESSIONS_KEY);
    const toRemove: string[] = [];
    for (let i = 0; i < localStorage.length; i += 1) {
      const key = localStorage.key(i);
      if (!key) continue;
      if (key.startsWith(LEGACY_MESSAGES_KEY_PREFIX) && !key.startsWith(MESSAGES_KEY_PREFIX)) {
        toRemove.push(key);
      }
    }
    for (const key of toRemove) localStorage.removeItem(key);
    try {
      sessionStorage.removeItem(LEGACY_SESSIONS_KEY);
    } catch {
      // ignore
    }
  } catch {
    // ignore
  }
}

export function clearChatStorageForNamespace(namespace: string): void {
  if (typeof window === 'undefined') return;
  const ns = String(namespace || '').trim();
  if (!ns) return;
  const sessionsKey = `${SESSIONS_KEY_PREFIX}${ns}`;
  const messagesPrefix = `${MESSAGES_KEY_PREFIX}${ns}:`;
  try {
    localStorage.removeItem(sessionsKey);
    const toRemove: string[] = [];
    for (let i = 0; i < localStorage.length; i += 1) {
      const key = localStorage.key(i);
      if (key && key.startsWith(messagesPrefix)) toRemove.push(key);
    }
    for (const key of toRemove) localStorage.removeItem(key);
  } catch {
    // ignore
  }
  try {
    const toRemoveSession: string[] = [];
    for (let i = 0; i < sessionStorage.length; i += 1) {
      const key = sessionStorage.key(i);
      if (key && key.startsWith(messagesPrefix)) toRemoveSession.push(key);
    }
    for (const key of toRemoveSession) sessionStorage.removeItem(key);
  } catch {
    // ignore
  }
}

export function clearChatStorageForUser(userId: string | null | undefined): void {
  if (typeof window === 'undefined') return;
  const id = String(userId || '').trim();
  if (!id) return;
  const sessionsSelf = `${SESSIONS_KEY_PREFIX}${id}`;
  const sessionsImpPrefix = `${SESSIONS_KEY_PREFIX}${id}:imp:`;
  const messagesSelfPrefix = `${MESSAGES_KEY_PREFIX}${id}:`;
  try {
    const toRemove: string[] = [];
    for (let i = 0; i < localStorage.length; i += 1) {
      const key = localStorage.key(i);
      if (!key) continue;
      if (
        key === sessionsSelf ||
        key.startsWith(sessionsImpPrefix) ||
        key.startsWith(messagesSelfPrefix)
      ) {
        toRemove.push(key);
      }
    }
    for (const key of toRemove) localStorage.removeItem(key);
  } catch {
    // ignore
  }
  try {
    const toRemoveSession: string[] = [];
    for (let i = 0; i < sessionStorage.length; i += 1) {
      const key = sessionStorage.key(i);
      if (key && key.startsWith(messagesSelfPrefix)) toRemoveSession.push(key);
    }
    for (const key of toRemoveSession) sessionStorage.removeItem(key);
  } catch {
    // ignore
  }
}

export function isChatStorageKey(key: string | null | undefined): boolean {
  if (!key) return false;
  return key.startsWith(SESSIONS_KEY_PREFIX) || key.startsWith(MESSAGES_KEY_PREFIX);
}
