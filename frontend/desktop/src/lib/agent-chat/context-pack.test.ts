import { describe, expect, it, beforeEach } from 'vitest';
import { buildContextPack, readContextPack, saveContextPack } from './context-pack';

describe('context-pack', () => {
  beforeEach(() => {
    const store: Record<string, string> = {};
    Object.defineProperty(window, 'sessionStorage', {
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

  it('builds task thread pack for swipe with task id', () => {
    const pack = buildContextPack({
      mode: 'swipe',
      monthKey: '2026-02',
      taskId: 't1',
      tasks: [
        { id: 't1', type: 'invoice', summary: 'Invoice 1', confidence: 80, status: 'pending', createdAt: '2026-02-01T00:00:00Z' },
      ],
    });
    expect(pack.threadType).toBe('task_thread');
    expect(pack.domain).toBe('finance_ops');
    expect(pack.taskCount).toBe(1);
  });

  it('persists and reads context pack', () => {
    const pack = buildContextPack({
      mode: 'list',
      monthKey: '2026-02',
      tasks: [
        { id: 't1', type: 'invoice', summary: 'Invoice 1', confidence: 80, status: 'pending', createdAt: '2026-02-01T00:00:00Z' },
      ],
    });

    const ref = saveContextPack(pack);
    const loaded = readContextPack(ref);
    expect(loaded?.monthKey).toBe('2026-02');
    expect(loaded?.taskCount).toBe(1);
    expect(loaded?.domain).toBe('finance_ops');
  });
});
