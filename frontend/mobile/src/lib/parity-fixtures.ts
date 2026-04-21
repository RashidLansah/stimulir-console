import type { Task, NotificationItem, BusinessProfile } from '../types/api';
import type { OpsDomain } from './ops-domain';
import type { LocalChatSession } from './chat-history';
import type { BookkeeperWorkerStatus, GrowthWorkerActivity, ResearchWorkerStatus } from './api';
import { ENABLE_PARITY_FIXTURES } from './config';

type TaskSeed = {
  id: string;
  summary: string;
  status: string;
  confidence: number;
  taskType: string;
  tags?: string[];
};

const TASK_SEEDS: Record<OpsDomain, TaskSeed[]> = {
  finance: [
    {
      id: '11111111-1111-4111-8111-111111111111',
      summary: 'Invoice 2026-0219 from ACME Holdings requires approval',
      status: 'pending',
      confidence: 91,
      taskType: 'invoice',
      tags: ['finance_ops', 'invoice'],
    },
    {
      id: '11111111-1111-4111-8111-111111111112',
      summary: 'Expense receipt mismatch for travel claim',
      status: 'needs_context',
      confidence: 54,
      taskType: 'expense',
      tags: ['finance_ops', 'expense'],
    },
    {
      id: '11111111-1111-4111-8111-111111111113',
      summary: 'Bank feed transaction auto-categorized to Payroll',
      status: 'approved',
      confidence: 87,
      taskType: 'bank_transaction',
      tags: ['finance_ops'],
    },
    {
      id: '11111111-1111-4111-8111-111111111114',
      summary: 'Unrecognized vendor in AP import',
      status: 'rejected',
      confidence: 39,
      taskType: 'vendor_review',
      tags: ['finance_ops'],
    },
  ],
  engineering: [
    {
      id: '22222222-2222-4222-8222-222222222221',
      summary: 'Fix flaky webhook test in CI lane',
      status: 'pending',
      confidence: 78,
      taskType: 'developer_task',
      tags: ['engineering_ops'],
    },
    {
      id: '22222222-2222-4222-8222-222222222222',
      summary: 'Refactor OAuth callback handler into shared module',
      status: 'needs_context',
      confidence: 58,
      taskType: 'developer_task',
      tags: ['engineering_ops'],
    },
    {
      id: '22222222-2222-4222-8222-222222222223',
      summary: 'Ship mobile deep-link parser patch',
      status: 'approved',
      confidence: 82,
      taskType: 'developer_task',
      tags: ['engineering_ops'],
    },
  ],
  growth: [
    {
      id: '33333333-3333-4333-8333-333333333331',
      summary: 'growth-signal: qualify Reddit demand signal from r/startups',
      status: 'pending',
      confidence: 67,
      taskType: 'growth_task',
      tags: ['growth_ops'],
    },
    {
      id: '33333333-3333-4333-8333-333333333332',
      summary: 'growth-lead: draft outreach sequence for qualified lead',
      status: 'needs_context',
      confidence: 49,
      taskType: 'growth_task',
      tags: ['growth_ops'],
    },
    {
      id: '33333333-3333-4333-8333-333333333333',
      summary: 'Experiment summary generated for Q1 positioning test',
      status: 'approved',
      confidence: 88,
      taskType: 'growth_task',
      tags: ['growth_ops'],
    },
  ],
  legal: [
    {
      id: '44444444-4444-4444-8444-444444444441',
      summary: 'Companies House confirmation statement needs review',
      status: 'pending',
      confidence: 88,
      taskType: 'companies_house_filing',
      tags: ['legal_ops', 'companies_house'],
    },
    {
      id: '44444444-4444-4444-8444-444444444442',
      summary: 'Registered office address change is waiting for confirmation',
      status: 'needs_context',
      confidence: 76,
      taskType: 'companies_house_filing',
      tags: ['legal_ops', 'registered_office'],
    },
  ],
};

function makeTask(seed: TaskSeed, domain: OpsDomain, idx: number): Task {
  const created = new Date(Date.now() - idx * 86_400_000).toISOString();
  return {
    id: seed.id,
    summary: seed.summary,
    status: seed.status,
    task_type: seed.taskType,
    confidence_score: seed.confidence,
    created_at: created,
    verified_at: seed.status === 'approved' || seed.status === 'rejected' ? new Date(Date.now() - (idx + 1) * 3_600_000).toISOString() : null,
    tags: seed.tags,
    extracted_data: {
      ops_domain:
        domain === 'finance'
          ? 'finance_ops'
          : domain === 'engineering'
            ? 'engineering_ops'
            : domain === 'legal'
              ? 'legal_ops'
              : 'growth_ops',
      source: 'parity_fixture',
    },
  };
}

export const fixturesEnabled = ENABLE_PARITY_FIXTURES;

const FIXTURE_PROFILES: BusinessProfile[] = [
  {
    id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
    name: 'Acme Holdings Ltd',
    industry: 'Technology',
    metadata: { size: '51-200', location: 'London, UK' },
    vendor_patterns: { 'AWS': 'Cloud Infrastructure', 'Stripe': 'Payments' },
    approval_workflows: {
      threshold: 1000,
      requires_approval: true,
      requires_mfa: false,
      govern_mode_enabled: true,
    },
    entity_mappings: {},
    context_patterns: {},
    created_at: new Date(Date.now() - 90 * 86_400_000).toISOString(),
    updated_at: new Date(Date.now() - 2 * 86_400_000).toISOString(),
    version: 1,
    task_count: 12,
    approved_count: 8,
    rejected_count: 1,
    integration: {
      provider: 'xero',
      status: 'active',
      tenant_name: 'Acme Holdings',
      last_sync_at: new Date(Date.now() - 3_600_000).toISOString(),
    },
  },
  {
    id: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
    name: 'Nimbus Ventures',
    industry: 'Finance',
    metadata: { size: '11-50', location: 'New York, US' },
    vendor_patterns: { 'QuickBooks': 'Accounting' },
    approval_workflows: {
      threshold: 500,
      requires_approval: true,
      requires_mfa: false,
      govern_mode_enabled: false,
    },
    entity_mappings: {},
    context_patterns: {},
    created_at: new Date(Date.now() - 60 * 86_400_000).toISOString(),
    updated_at: new Date(Date.now() - 5 * 86_400_000).toISOString(),
    version: 1,
    task_count: 6,
    approved_count: 3,
    rejected_count: 0,
    integration: null,
  },
];

export function getFixtureProfiles(): BusinessProfile[] {
  return FIXTURE_PROFILES;
}

export function getFixtureTasks(domain: OpsDomain): Task[] {
  return TASK_SEEDS[domain].map((seed, idx) => makeTask(seed, domain, idx));
}

export function getFixtureTaskById(taskId: string, domain?: OpsDomain): Task | null {
  if (domain) return getFixtureTasks(domain).find((t) => t.id === taskId) || null;
  for (const d of ['finance', 'engineering', 'growth', 'legal'] as const) {
    const found = getFixtureTasks(d).find((t) => t.id === taskId);
    if (found) return found;
  }
  return null;
}

export function getFixtureNotifications(domain: OpsDomain): NotificationItem[] {
  const tasks = getFixtureTasks(domain);
  return tasks.slice(0, 3).map((task, idx) => ({
    id: `${domain}-notif-${idx + 1}`,
    title: `Action needed: ${task.task_type}`,
    message: task.summary,
    type: 'task_alert',
    is_read: idx !== 0,
    created_at: new Date(Date.now() - idx * 3_600_000).toISOString(),
    task_id: task.id,
    data: {
      deep_link_path: `/ops/${domain}/context/${task.id}`,
    },
  }));
}

function mkMessage(id: string, role: 'user' | 'assistant' | 'system', content: string, agoMin: number) {
  return {
    id,
    role,
    content,
    createdAt: new Date(Date.now() - agoMin * 60_000).toISOString(),
  } as const;
}

export function getFixtureChatSessions(domain: OpsDomain): LocalChatSession[] {
  const firstTask = getFixtureTasks(domain)[0];
  const sessionId = `${domain}-session-1`;
  const messages = [
    mkMessage(`${sessionId}-system`, 'system', 'Fixture mode: deterministic parity chat seed.', 45),
    mkMessage(`${sessionId}-user`, 'user', `What should I do with ${firstTask.task_type}?`, 44),
    mkMessage(`${sessionId}-assistant`, 'assistant', 'Approve if the extracted fields match source docs.', 43),
  ];
  return [
    {
      id: sessionId,
      opsDomain: domain,
      title: `${domain[0].toUpperCase()}${domain.slice(1)} review`,
      createdAt: new Date(Date.now() - 2_400_000).toISOString(),
      updatedAt: new Date(Date.now() - 2_100_000).toISOString(),
      messageCount: 2,
      preview: 'Approve if the extracted fields match source docs.',
      messages: [...messages],
    },
    {
      id: `${domain}-session-2`,
      opsDomain: domain,
      title: `${domain[0].toUpperCase()}${domain.slice(1)} handoff`,
      createdAt: new Date(Date.now() - 7_200_000).toISOString(),
      updatedAt: new Date(Date.now() - 5_400_000).toISOString(),
      messageCount: 1,
      preview: 'Waiting on additional context.',
      messages: [
        mkMessage(`${domain}-session-2-system`, 'system', 'Fixture mode.', 130),
        mkMessage(`${domain}-session-2-assistant`, 'assistant', 'Waiting on additional context.', 90),
      ],
    },
  ];
}

export function getFixtureLiveStatus(domain: OpsDomain): {
  research: ResearchWorkerStatus | null;
  bookkeeper: BookkeeperWorkerStatus | null;
  growth: GrowthWorkerActivity | null;
} {
  if (domain === 'growth') {
    return {
      research: null,
      bookkeeper: null,
      growth: {
        success: true,
        has_activity: true,
        tasks_pending: 5,
        tasks_running: 2,
        currently_executing: true,
        queued_tasks: {
          radar: 3,
          experiment: 2,
        },
        last_tick: new Date(Date.now() - 90_000).toISOString(),
        last_error: null,
      },
    };
  }

  if (domain === 'finance') {
    return {
      research: {
        tasks_queued: 0,
        tasks_executing: 0,
        tasks_researched: 41,
        tasks_failed: 0,
        worker_running: true,
        worker_last_tick: new Date(Date.now() - 19 * 3_600_000).toISOString(),
        worker_last_error: null,
        currently_executing: null,
        queued_tasks: [],
      },
      bookkeeper: {
        tasks_pending: 0,
        tasks_executing: 0,
        tasks_booked: 1,
        tasks_failed: 0,
        worker_running: true,
        worker_last_heartbeat: new Date(Date.now() - 19 * 3_600_000).toISOString(),
        worker_last_error: null,
        currently_executing: null,
        queued_tasks: [],
        recent_bookings: [
          {
            id: '2c1fc233-e6b4-49fb-b20a-4e125a183d54',
            completed_at: new Date(Date.now() - 49 * 3_600_000).toISOString(),
          },
        ],
      },
      growth: null,
    };
  }

  return {
    research: {
      tasks_queued: 4,
      tasks_executing: 1,
      tasks_researched: 27,
      tasks_failed: 2,
      worker_running: true,
      worker_last_tick: new Date(Date.now() - 75_000).toISOString(),
      worker_last_error: null,
      currently_executing: {
        id: `${domain}-research-exec`,
        task_type: domain === 'engineering' ? 'developer_task' : 'invoice',
        summary: 'Fixture worker executing task',
      },
      queued_tasks: [
        {
          id: `${domain}-queued-1`,
          task_type: domain === 'engineering' ? 'developer_task' : 'invoice',
          summary: 'Fixture queued task',
        },
      ],
    },
    bookkeeper: {
      tasks_pending: 2,
      tasks_executing: 1,
      tasks_booked: 19,
      tasks_failed: 1,
      worker_running: true,
      worker_last_heartbeat: new Date(Date.now() - 85_000).toISOString(),
      worker_last_error: null,
      currently_executing: { id: `${domain}-bookkeeper-exec` },
      queued_tasks: [{ id: `${domain}-bookkeeper-queued` }],
    },
    growth: null,
  };
}
