import { beforeEach, describe, expect, it } from 'vitest';
import {
  getDefaultGovernViewMode,
  getGovernRouteSegment,
  getGovernViewModeFromPathname,
  getGovernViewModeFromSegment,
  getOpsGovernPath,
  readLastOpsChatPath,
  readLastGovernViewMode,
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
});
