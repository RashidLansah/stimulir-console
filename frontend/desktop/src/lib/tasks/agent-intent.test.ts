import { describe, expect, it } from 'vitest';
import { buildSeedContext, parseAgentIntent } from './agent-intent';

const laneCounts = {
  pending: 2,
  needs_context: 1,
  approved: 3,
  rejected: 1,
  leased: 1,
  failed: 0,
};

describe('parseAgentIntent', () => {
  it('parses approve commands', () => {
    expect(parseAgentIntent('approve this')).toEqual({ action: 'approve', query: 'approve this' });
  });

  it('parses reject commands', () => {
    expect(parseAgentIntent('reject as invalid')).toEqual({ action: 'reject', query: 'reject as invalid' });
  });

  it('parses skip commands', () => {
    expect(parseAgentIntent('skip for later')).toEqual({ action: 'skip', query: 'skip for later' });
  });

  it('parses context commands', () => {
    expect(parseAgentIntent('need context from client')).toEqual({ action: 'context', query: 'need context from client' });
  });

  it('does not misclassify natural language prompts containing context', () => {
    expect(parseAgentIntent('Give me more context and chart and visualise the numbers')).toEqual({
      action: 'ask',
      query: 'Give me more context and chart and visualise the numbers',
    });
  });

  it('does not misclassify growth prompts that ask for next steps', () => {
    expect(parseAgentIntent('What are the next steps for this lead?')).toEqual({
      action: 'ask',
      query: 'What are the next steps for this lead?',
    });
  });

  it('does not misclassify natural follow-up requests as request-context commands', () => {
    expect(parseAgentIntent('Follow up with this lead tomorrow morning')).toEqual({
      action: 'ask',
      query: 'Follow up with this lead tomorrow morning',
    });
  });

  it('falls back to ask', () => {
    expect(parseAgentIntent('what is this vendor')).toEqual({ action: 'ask', query: 'what is this vendor' });
  });
});

describe('buildSeedContext', () => {
  it('builds swipe seed from active task', () => {
    const seed = buildSeedContext(
      'swipe',
      {
        id: '1',
        type: 'invoice',
        summary: 'Office supplies',
        confidence: 85,
        status: 'pending',
        createdAt: '2026-02-01T00:00:00Z',
      },
      [],
      laneCounts
    );
    expect(seed).toContain('Active swipe task');
    expect(seed).toContain('Office supplies');
  });

  it('builds list seed from visible tasks', () => {
    const seed = buildSeedContext(
      'list',
      null,
      [
        { id: '1', type: 'invoice', summary: 'Task 1', confidence: 70, status: 'pending', createdAt: '2026-02-01T00:00:00Z' },
        { id: '2', type: 'invoice', summary: 'Task 2', confidence: 90, status: 'approved', createdAt: '2026-02-02T00:00:00Z' },
      ],
      laneCounts
    );
    expect(seed).toContain('List view with 2 visible tasks');
  });

  it('builds kanban seed with lane counts', () => {
    const seed = buildSeedContext('kanban', null, [], laneCounts);
    expect(seed).toContain('Board lane counts');
    expect(seed).toContain('pending: 2');
  });
});
