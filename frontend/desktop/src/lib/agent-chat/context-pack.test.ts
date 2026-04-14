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

  it('preserves full task data and metadata for pinned chat context', () => {
    const pack = buildContextPack({
      mode: 'swipe',
      monthKey: '2026-03',
      taskId: 'growth-1',
      domain: 'growth_ops',
      tasks: [
        {
          id: 'growth-1',
          type: 'growth_task',
          summary: 'Reply to founder looking for attribution tooling',
          confidence: 91,
          status: 'pending',
          createdAt: '2026-03-14T12:00:00Z',
          sourceStatus: 'active',
          executionMode: 'browser',
          sourceTaskId: 'signal-42',
          leaseExpiresAt: '2026-03-14T12:30:00Z',
          leasedBy: 'growth-worker',
          tags: ['growth_ops', 'high_priority'],
          extractedData: {
            growth_entity_type: 'lead',
            growth_entity_id: 'lead-42',
            company_name: 'Acme',
            intent_score: 88,
            recommended_action: 'respond',
            pain_points: ['Attribution', 'ROI'],
          },
        },
      ],
    });

    expect(pack.tasks[0].createdAt).toBe('2026-03-14T12:00:00Z');
    expect(pack.tasks[0].sourceTaskId).toBe('signal-42');
    expect(pack.tasks[0].leasedBy).toBe('growth-worker');
    expect(pack.tasks[0].extractedData?.growth_entity_type).toBe('lead');
    expect(pack.tasks[0].extractedData?.growth_entity_id).toBe('lead-42');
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
