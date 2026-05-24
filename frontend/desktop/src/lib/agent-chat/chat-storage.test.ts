import { beforeEach, describe, expect, it, vi } from 'vitest';

const runtimeSessionRef = vi.hoisted(() => ({ value: null as any }));

vi.mock('@/lib/auth/runtime-session', () => ({
  getRuntimeSession: () => runtimeSessionRef.value,
  setRuntimeSession: (v: any) => {
    runtimeSessionRef.value = v;
  },
  getSessionSafely: () => Promise.resolve(runtimeSessionRef.value),
}));

import {
  chatStorageNamespaceForImpersonation,
  clearChatStorageForNamespace,
  clearChatStorageForUser,
  getChatMessagesKey,
  getChatSessionsKey,
  purgeLegacyChatStorage,
  resolveChatStorageNamespace,
} from './chat-storage';

function installLocalStorageStub(): void {
  const store = new Map<string, string>();
  Object.defineProperty(window, 'localStorage', {
    configurable: true,
    value: {
      getItem: (key: string) => (store.has(key) ? store.get(key)! : null),
      setItem: (key: string, value: string) => {
        store.set(key, String(value));
      },
      removeItem: (key: string) => {
        store.delete(key);
      },
      key: (index: number) => Array.from(store.keys())[index] ?? null,
      get length() {
        return store.size;
      },
      clear: () => store.clear(),
    },
  });
  Object.defineProperty(window, 'sessionStorage', {
    configurable: true,
    value: {
      getItem: () => null,
      setItem: () => undefined,
      removeItem: () => undefined,
      key: () => null,
      get length() {
        return 0;
      },
      clear: () => undefined,
    },
  });
}

describe('chat-storage namespace partitioning', () => {
  beforeEach(() => {
    installLocalStorageStub();
    runtimeSessionRef.value = null;
  });

  it('resolves to "anon" when no auth session is present', () => {
    expect(resolveChatStorageNamespace()).toBe('anon');
    expect(getChatSessionsKey()).toBe('stimulir_chat_sessions:anon');
  });

  it('scopes the key to the real user id when no impersonation is active', () => {
    runtimeSessionRef.value = { user: { id: 'user-alpha' } };
    expect(resolveChatStorageNamespace()).toBe('user-alpha');
    expect(getChatSessionsKey()).toBe('stimulir_chat_sessions:user-alpha');
    expect(getChatMessagesKey('sess-1')).toBe('stimulir_chat_messages:user-alpha:sess-1');
  });

  it('switches namespace when impersonating, isolating chats from the real user namespace', () => {
    runtimeSessionRef.value = { user: { id: 'staff-1' } };
    window.localStorage.setItem(
      'stimulir_impersonation_session',
      JSON.stringify({
        adminUserId: 'staff-1',
        userId: 'tenant-user-9',
        email: 't@example.com',
        startedAt: '2026-04-10T08:00:00Z',
      }),
    );

    expect(resolveChatStorageNamespace()).toBe('staff-1:imp:tenant-user-9');
    expect(getChatSessionsKey()).toBe('stimulir_chat_sessions:staff-1:imp:tenant-user-9');
  });

  it('ignores impersonation records belonging to a different admin', () => {
    runtimeSessionRef.value = { user: { id: 'staff-1' } };
    window.localStorage.setItem(
      'stimulir_impersonation_session',
      JSON.stringify({
        adminUserId: 'someone-else',
        userId: 'tenant-user-9',
        email: 't@example.com',
        startedAt: '2026-04-10T08:00:00Z',
      }),
    );

    // A stale or hijacked impersonation record from a different admin must
    // NOT switch this user's namespace.
    expect(resolveChatStorageNamespace()).toBe('staff-1');
  });

  it('purges the legacy global keys so pre-scoping data cannot resurface', () => {
    window.localStorage.setItem('stimulir_chat_sessions', '[{"id":"legacy"}]');
    window.localStorage.setItem('stimulir_chat_messages_legacy-1', '[]');

    purgeLegacyChatStorage();

    expect(window.localStorage.getItem('stimulir_chat_sessions')).toBeNull();
    expect(window.localStorage.getItem('stimulir_chat_messages_legacy-1')).toBeNull();
  });

  it('clearChatStorageForNamespace removes only that namespace, not siblings', () => {
    window.localStorage.setItem('stimulir_chat_sessions:user-a', '[]');
    window.localStorage.setItem('stimulir_chat_sessions:user-b', '[]');
    window.localStorage.setItem('stimulir_chat_messages:user-a:s1', '[]');
    window.localStorage.setItem('stimulir_chat_messages:user-b:s2', '[]');

    clearChatStorageForNamespace('user-a');

    expect(window.localStorage.getItem('stimulir_chat_sessions:user-a')).toBeNull();
    expect(window.localStorage.getItem('stimulir_chat_messages:user-a:s1')).toBeNull();
    expect(window.localStorage.getItem('stimulir_chat_sessions:user-b')).not.toBeNull();
    expect(window.localStorage.getItem('stimulir_chat_messages:user-b:s2')).not.toBeNull();
  });

  it('clearChatStorageForUser wipes own + every impersonation namespace owned by the user', () => {
    window.localStorage.setItem('stimulir_chat_sessions:staff-1', '[]');
    window.localStorage.setItem('stimulir_chat_sessions:staff-1:imp:tenant-1', '[]');
    window.localStorage.setItem('stimulir_chat_sessions:staff-1:imp:tenant-2', '[]');
    window.localStorage.setItem('stimulir_chat_messages:staff-1:s', '[]');
    window.localStorage.setItem('stimulir_chat_messages:staff-1:imp:tenant-1:s', '[]');
    // Different user's data must remain untouched.
    window.localStorage.setItem('stimulir_chat_sessions:staff-2', '[]');
    window.localStorage.setItem('stimulir_chat_messages:staff-2:s', '[]');

    clearChatStorageForUser('staff-1');

    expect(window.localStorage.getItem('stimulir_chat_sessions:staff-1')).toBeNull();
    expect(window.localStorage.getItem('stimulir_chat_sessions:staff-1:imp:tenant-1')).toBeNull();
    expect(window.localStorage.getItem('stimulir_chat_sessions:staff-1:imp:tenant-2')).toBeNull();
    expect(window.localStorage.getItem('stimulir_chat_messages:staff-1:s')).toBeNull();
    expect(window.localStorage.getItem('stimulir_chat_messages:staff-1:imp:tenant-1:s')).toBeNull();
    expect(window.localStorage.getItem('stimulir_chat_sessions:staff-2')).not.toBeNull();
    expect(window.localStorage.getItem('stimulir_chat_messages:staff-2:s')).not.toBeNull();
  });

  it('chatStorageNamespaceForImpersonation builds a stable composite key', () => {
    expect(chatStorageNamespaceForImpersonation('a', 'b')).toBe('a:imp:b');
    expect(chatStorageNamespaceForImpersonation('', 'b')).toBe('anon');
    expect(chatStorageNamespaceForImpersonation('a', '')).toBe('anon');
  });
});
