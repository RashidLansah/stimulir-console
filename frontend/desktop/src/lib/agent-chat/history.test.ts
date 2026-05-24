import { beforeEach, describe, expect, it } from 'vitest';
import {
  deleteLocalChatHistorySession,
  getAllowedChatDomains,
  getHistoryTagClass,
  getHistoryTags,
  getLatestScopedLocalChatHistorySession,
  getLocalChatHistorySession,
  getLocalChatHistorySessions,
  getScopedLocalChatHistorySessions,
} from './history';

describe('chat history helpers', () => {
  beforeEach(() => {
    const store: Record<string, string> = {};
    Object.defineProperty(window, 'localStorage', {
      writable: true,
      value: {
        getItem: (key: string) => store[key] ?? null,
        setItem: (key: string, value: string) => {
          store[key] = value;
        },
        removeItem: (key: string) => {
          delete store[key];
        },
        clear: () => {
          Object.keys(store).forEach((key) => delete store[key]);
        },
      },
    });
  });

  it('sorts sessions by updated date descending', () => {
    localStorage.setItem(
      // The namespace resolves to "anon" when there's no auth session in tests.
      'stimulir_chat_sessions:anon',
      JSON.stringify([
        {
          id: '1',
          mode: 'chat',
          title: 'A',
          createdAt: '2026-01-01',
          updatedAt: '2026-01-01',
          messageCount: 1,
          metadata: { domain: 'finance_ops' },
        },
        {
          id: '2',
          mode: 'chat',
          title: 'B',
          createdAt: '2026-01-01',
          updatedAt: '2026-02-01',
          messageCount: 1,
          metadata: { domain: 'finance_ops' },
        },
      ])
    );

    const sessions = getLocalChatHistorySessions();
    expect(sessions[0].id).toBe('2');
  });

  it('labels Slack communication history sessions', () => {
    const tags = getHistoryTags({
      id: 'slack-session',
      mode: 'chat',
      title: 'Engineering - Slack',
      createdAt: '2026-01-01',
      updatedAt: '2026-01-01',
      messageCount: 2,
      metadata: {
        domain: 'engineering_ops',
        threadType: 'month_workspace',
        operationType: 'slack',
      },
    });

    expect(tags).toContain('Slack');
    expect(getHistoryTagClass('Slack')).toContain('emerald');
  });

  it('keeps all chat sessions visible before workspace access resolves', () => {
    localStorage.setItem(
      // The namespace resolves to "anon" when there's no auth session in tests.
      'stimulir_chat_sessions:anon',
      JSON.stringify([
        {
          id: 'finance',
          mode: 'chat',
          title: 'Finance',
          createdAt: '2026-01-01',
          updatedAt: '2026-01-03',
          messageCount: 1,
          metadata: { domain: 'finance_ops' },
        },
        {
          id: 'growth',
          mode: 'chat',
          title: 'Growth',
          createdAt: '2026-01-01',
          updatedAt: '2026-01-04',
          messageCount: 1,
          metadata: { domain: 'growth_ops' },
        },
      ])
    );

    const sessions = getLocalChatHistorySessions();
    expect(sessions).toHaveLength(2);
    expect(sessions[0].id).toBe('growth');
  });

  it('allows engineering ops sessions only when explicitly permitted', () => {
    localStorage.setItem(
      // The namespace resolves to "anon" when there's no auth session in tests.
      'stimulir_chat_sessions:anon',
      JSON.stringify([
        {
          id: 'finance',
          mode: 'chat',
          title: 'Finance',
          createdAt: '2026-01-01',
          updatedAt: '2026-01-03',
          messageCount: 1,
          metadata: { domain: 'finance_ops' },
        },
        {
          id: 'engineering',
          mode: 'chat',
          title: 'Engineering',
          createdAt: '2026-01-01',
          updatedAt: '2026-01-04',
          messageCount: 1,
          metadata: { domain: 'engineering_ops' },
        },
      ])
    );

    const overlordSessions = getLocalChatHistorySessions({
      allowedDomains: getAllowedChatDomains(true),
    });
    expect(overlordSessions).toHaveLength(2);

    const defaultSessions = getLocalChatHistorySessions();
    expect(defaultSessions).toHaveLength(2);
    expect(defaultSessions[0].id).toBe('engineering');
  });

  it('falls back to all chat domains when workspace access has not resolved yet', () => {
    expect(getAllowedChatDomains()).toEqual(['finance_ops', 'engineering_ops', 'growth_ops', 'legal_ops']);
    expect(getAllowedChatDomains([])).toEqual(['finance_ops', 'engineering_ops', 'growth_ops', 'legal_ops']);
  });

  it('retains finance session summaries in metadata', () => {
    localStorage.setItem(
      // The namespace resolves to "anon" when there's no auth session in tests.
      'stimulir_chat_sessions:anon',
      JSON.stringify([
        {
          id: 'finance-summary',
          mode: 'chat',
          title: 'Month-End Checklist',
          createdAt: '2026-01-01',
          updatedAt: '2026-02-04',
          messageCount: 2,
          metadata: {
            domain: 'finance_ops',
            summary: 'User asked for close priorities; agent suggested reconciliation first.',
          },
        },
      ])
    );

    const sessions = getLocalChatHistorySessions();
    expect(sessions).toHaveLength(1);
    expect(sessions[0].metadata?.summary).toContain('close priorities');
  });

  it('filters scoped sessions by topic and business profile', () => {
    localStorage.setItem(
      // The namespace resolves to "anon" when there's no auth session in tests.
      'stimulir_chat_sessions:anon',
      JSON.stringify([
        {
          id: 'matching',
          mode: 'chat',
          title: 'Matching session',
          createdAt: '2026-01-01',
          updatedAt: '2026-02-04',
          messageCount: 4,
          metadata: {
            domain: 'finance_ops',
            topicId: 'workspace:finance_ops:profile-1:2026-03',
            monthKey: '2026-03',
            businessProfileId: 'profile-1',
          },
        },
        {
          id: 'different-topic',
          mode: 'chat',
          title: 'Different topic',
          createdAt: '2026-01-01',
          updatedAt: '2026-02-03',
          messageCount: 2,
          metadata: {
            domain: 'finance_ops',
            topicId: 'workspace:finance_ops:profile-1:2026-02',
            monthKey: '2026-02',
            businessProfileId: 'profile-1',
          },
        },
        {
          id: 'different-profile',
          mode: 'chat',
          title: 'Different profile',
          createdAt: '2026-01-01',
          updatedAt: '2026-02-02',
          messageCount: 3,
          metadata: {
            domain: 'finance_ops',
            topicId: 'workspace:finance_ops:profile-1:2026-03',
            monthKey: '2026-03',
            businessProfileId: 'profile-2',
          },
        },
      ])
    );

    const sessions = getScopedLocalChatHistorySessions({
      domain: 'finance_ops',
      topicId: 'workspace:finance_ops:profile-1:2026-03',
      monthKey: '2026-03',
      businessProfileId: 'profile-1',
    });

    expect(sessions).toHaveLength(1);
    expect(sessions[0].id).toBe('matching');
  });

  it('returns the latest scoped session using business profile and platform model mode', () => {
    localStorage.setItem(
      // The namespace resolves to "anon" when there's no auth session in tests.
      'stimulir_chat_sessions:anon',
      JSON.stringify([
        {
          id: 'older-match',
          mode: 'chat',
          title: 'Older matching session',
          createdAt: '2026-01-01',
          updatedAt: '2026-02-03',
          messageCount: 3,
          metadata: {
            domain: 'finance_ops',
            topicId: 'workspace:finance_ops:profile-1:2026-03',
            monthKey: '2026-03',
            businessProfileId: 'profile-1',
            scopeKey: 'workspace:finance_ops:profile-1:2026-03',
            platformModelMode: 'llm_direct',
          },
        },
        {
          id: 'latest-match',
          mode: 'chat',
          title: 'Latest matching session',
          createdAt: '2026-01-01',
          updatedAt: '2026-02-05',
          messageCount: 5,
          metadata: {
            domain: 'finance_ops',
            topicId: 'workspace:finance_ops:profile-1:2026-03',
            monthKey: '2026-03',
            businessProfileId: 'profile-1',
            scopeKey: 'workspace:finance_ops:profile-1:2026-03',
            platformModelMode: 'llm_direct',
          },
        },
        {
          id: 'wrong-profile',
          mode: 'chat',
          title: 'Wrong profile',
          createdAt: '2026-01-01',
          updatedAt: '2026-02-06',
          messageCount: 4,
          metadata: {
            domain: 'finance_ops',
            topicId: 'workspace:finance_ops:profile-1:2026-03',
            monthKey: '2026-03',
            businessProfileId: 'profile-2',
            scopeKey: 'workspace:finance_ops:profile-2:2026-03',
            platformModelMode: 'llm_direct',
          },
        },
        {
          id: 'wrong-mode',
          mode: 'chat',
          title: 'Wrong model mode',
          createdAt: '2026-01-01',
          updatedAt: '2026-02-07',
          messageCount: 2,
          metadata: {
            domain: 'finance_ops',
            topicId: 'workspace:finance_ops:profile-1:2026-03',
            monthKey: '2026-03',
            businessProfileId: 'profile-1',
            scopeKey: 'workspace:finance_ops:profile-1:2026-03',
            platformModelMode: 'd2l_chain',
          },
        },
      ])
    );

    const latest = getLatestScopedLocalChatHistorySession({
      domain: 'finance_ops',
      topicId: 'workspace:finance_ops:profile-1:2026-03',
      monthKey: '2026-03',
      businessProfileId: 'profile-1',
      platformModelMode: 'llm_direct',
      scopeKey: 'workspace:finance_ops:profile-1:2026-03',
    });

    expect(latest?.id).toBe('latest-match');
  });

  it('finds a specific local session by id', () => {
    localStorage.setItem(
      // The namespace resolves to "anon" when there's no auth session in tests.
      'stimulir_chat_sessions:anon',
      JSON.stringify([
        {
          id: 'session-1',
          mode: 'chat',
          title: 'Session 1',
          createdAt: '2026-01-01',
          updatedAt: '2026-02-04',
          messageCount: 4,
          metadata: {
            domain: 'finance_ops',
            businessProfileId: 'profile-1',
          },
        },
      ])
    );

    expect(getLocalChatHistorySession('session-1')?.metadata?.businessProfileId).toBe('profile-1');
    expect(getLocalChatHistorySession('missing')).toBeNull();
  });

  it('builds readable tags from metadata', () => {
    const tags = getHistoryTags({
      id: '1',
      mode: 'chat',
      title: 'Test',
      createdAt: '2026-01-01',
      updatedAt: '2026-01-02',
      messageCount: 2,
      metadata: {
        domain: 'finance_ops',
        threadType: 'task_thread',
        operationType: 'month_end_close',
        modeContext: 'list',
        monthKey: '2026-02',
        taskCount: 3,
      },
    });

    expect(tags).toEqual(['Task Thread', 'month end close', 'list', '2026-02', '3 tasks']);
  });

  it('returns color class for known tags', () => {
    expect(getHistoryTagClass('Task Thread')).toContain('bg-blue-100');
    expect(getHistoryTagClass('board updates')).toContain('bg-rose-100');
  });

  it('deletes a local history session and its messages', () => {
    localStorage.setItem(
      // The namespace resolves to "anon" when there's no auth session in tests.
      'stimulir_chat_sessions:anon',
      JSON.stringify([
        { id: 's1', mode: 'chat', title: 'Session 1', createdAt: '2026-01-01', updatedAt: '2026-01-02', messageCount: 2 },
        { id: 's2', mode: 'chat', title: 'Session 2', createdAt: '2026-01-01', updatedAt: '2026-01-03', messageCount: 3 },
      ])
    );
    localStorage.setItem('stimulir_chat_messages:anon:s1', '[{"id":"m1"}]');

    deleteLocalChatHistorySession('s1');

    const sessions = JSON.parse(localStorage.getItem('stimulir_chat_sessions:anon') || '[]');
    expect(sessions).toHaveLength(1);
    expect(sessions[0].id).toBe('s2');
    expect(localStorage.getItem('stimulir_chat_messages:anon:s1')).toBeNull();
  });
});
