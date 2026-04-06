import { beforeEach, describe, expect, it } from 'vitest';
import {
  getDefaultGovernViewMode,
  getGovernRouteSegment,
  getGovernViewModeFromPathname,
  getGovernViewModeFromSegment,
  getOpsChatPath,
  getOpsGovernPath,
  readLastOpsPrimaryMode,
  readLastOpsChatPath,
  readLastGovernViewMode,
  resolveLastOpsLaunchPath,
  writeLastOpsPrimaryMode,
  writeLastOpsChatPath,
  writeLastGovernViewMode,
} from '@/lib/ops/routing';

describe('ops routing helpers', () => {
  beforeEach(() => {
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
        clear: () => {
          store.clear();
        },
      },
    });
  });

  it('maps board segments to the kanban govern mode', () => {
    expect(getGovernRouteSegment('kanban')).toBe('board');
    expect(getGovernViewModeFromSegment('board')).toBe('kanban');
    expect(getGovernViewModeFromPathname('/ops/growth/govern/board', 'growth')).toBe('kanban');
  });

  it('builds explicit govern routes with query params', () => {
    expect(
      getOpsGovernPath('finance', 'swipe', {
        taskId: 'task-123',
        monthKey: '2026-03',
      })
    ).toBe('/ops/finance/govern/swipe?taskId=task-123&month=2026-03');
  });

  it('builds chat routes that can force a fresh workspace conversation', () => {
    expect(
      getOpsChatPath('growth', {
        monthKey: '2026-03',
        freshToken: 'switch-123',
      }),
    ).toBe('/ops/growth/chat?month=2026-03&fresh=switch-123');
  });

  it('persists and restores the last govern submode per domain/profile', () => {
    expect(readLastGovernViewMode('engineering', 'profile-1')).toBeNull();

    writeLastGovernViewMode('engineering', 'kanban', 'profile-1');

    expect(readLastGovernViewMode('engineering', 'profile-1')).toBe('kanban');
    expect(readLastGovernViewMode('engineering', 'profile-2')).toBeNull();
  });

  it('returns the domain default govern mode when nothing has been persisted', () => {
    expect(getDefaultGovernViewMode('finance')).toBe('swipe');
    expect(getDefaultGovernViewMode('growth')).toBe('kanban');
  });

  it('restores the last chat route from the unscoped fallback key when profile state hydrates later', () => {
    writeLastOpsChatPath(
      'finance',
      '/ops/finance/chat?thread=workspace&month=2026-03&fresh=123',
      null,
      '2026-03'
    );

    expect(readLastOpsChatPath('finance', 'profile-1', '2026-03')).toBe(
      '/ops/finance/chat?thread=workspace&month=2026-03&fresh=123'
    );
  });

  it('persists and restores the last primary mode per domain, profile, and month', () => {
    expect(readLastOpsPrimaryMode('finance', 'profile-1', '2026-03')).toBeNull();

    writeLastOpsPrimaryMode('finance', 'govern', 'profile-1', '2026-03');

    expect(readLastOpsPrimaryMode('finance', 'profile-1', '2026-03')).toBe('govern');
  });

  it('resolves govern launch paths from the last primary mode', () => {
    writeLastOpsPrimaryMode('finance', 'govern', 'profile-1', '2026-03');
    writeLastGovernViewMode('finance', 'swipe', 'profile-1');

    expect(
      resolveLastOpsLaunchPath('finance', {
        businessProfileId: 'profile-1',
        monthKey: '2026-03',
      }),
    ).toBe('/ops/finance/govern/swipe?month=2026-03');
  });

  it('resolves saved chat paths from the last primary mode', () => {
    writeLastOpsPrimaryMode('finance', 'chat', 'profile-1', '2026-03');
    writeLastOpsChatPath(
      'finance',
      '/ops/finance/chat?thread=workspace&month=2026-03&fresh=123',
      'profile-1',
      '2026-03',
    );

    expect(
      resolveLastOpsLaunchPath('finance', {
        businessProfileId: 'profile-1',
        monthKey: '2026-03',
      }),
    ).toBe('/ops/finance/chat?thread=workspace&month=2026-03&fresh=123');
  });

  it('defaults to the plain chat route when no mode has been stored', () => {
    expect(resolveLastOpsLaunchPath('finance')).toBe('/ops/finance/chat');
  });

  it('uses the provided chat session id in the default fallback route', () => {
    expect(
      resolveLastOpsLaunchPath('finance', {
        chatSessionId: 'setup-1',
        monthKey: '2026-03',
      }),
    ).toBe('/ops/finance/chat?session=setup-1&month=2026-03');
  });

  it('can force chat mode even when govern was the last primary mode', () => {
    writeLastOpsPrimaryMode('finance', 'govern', 'profile-1', '2026-03');
    writeLastGovernViewMode('finance', 'swipe', 'profile-1');
    writeLastOpsChatPath(
      'finance',
      '/ops/finance/chat?thread=workspace&month=2026-03&fresh=123',
      'profile-1',
      '2026-03',
    );

    expect(
      resolveLastOpsLaunchPath('finance', {
        businessProfileId: 'profile-1',
        monthKey: '2026-03',
        forcePrimaryMode: 'chat',
      }),
    ).toBe('/ops/finance/chat?thread=workspace&month=2026-03&fresh=123');
  });
});
