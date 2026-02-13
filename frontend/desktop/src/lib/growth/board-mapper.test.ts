import { describe, expect, it } from 'vitest';
import {
  buildGrowthBoardCards,
  computeGrowthPipelineCounts,
  mapGrowthBoardCardToTask,
  mapLeadToGrowthBoardCard,
  mapSignalToGrowthBoardCard,
  normalizeLeadStageToGrowthLane,
} from './board-mapper';

describe('normalizeLeadStageToGrowthLane', () => {
  it('maps signal stage to signals lane', () => {
    expect(normalizeLeadStageToGrowthLane('signal')).toBe('signals');
  });

  it('maps lead stage synonyms', () => {
    expect(normalizeLeadStageToGrowthLane('proposal')).toBe('demo');
    expect(normalizeLeadStageToGrowthLane('negotiation')).toBe('demo');
    expect(normalizeLeadStageToGrowthLane('closed_won')).toBe('converted');
    expect(normalizeLeadStageToGrowthLane('closed_lost')).toBe('lost');
  });
});

describe('computeGrowthPipelineCounts', () => {
  it('counts mixed signals and leads correctly', () => {
    const cards = buildGrowthBoardCards(
      [
        {
          id: 's1',
          stage: 'signal',
          dismissed: false,
          lead_id: undefined,
          created_at: '2026-02-01T00:00:00Z',
        } as any,
      ],
      [
        { id: 'l1', stage: 'qualified', created_at: '2026-02-01T00:00:00Z' } as any,
        { id: 'l2', stage: 'contacted', created_at: '2026-02-01T00:00:00Z' } as any,
        { id: 'l3', stage: 'closed_won', created_at: '2026-02-01T00:00:00Z' } as any,
      ],
    );

    const counts = computeGrowthPipelineCounts(cards);
    expect(counts.signals).toBe(1);
    expect(counts.qualified).toBe(1);
    expect(counts.contacted).toBe(1);
    expect(counts.converted).toBe(1);
  });
});

describe('growth confidence and date mapping', () => {
  it('normalizes signal urgency score whether 0-1 or 0-100 scale', () => {
    const fractional = mapSignalToGrowthBoardCard({
      id: 's1',
      stage: 'signal',
      dismissed: false,
      lead_id: undefined,
      created_at: '2026-02-01T00:00:00Z',
      urgency_score: 0.82,
    } as any);
    const percent = mapSignalToGrowthBoardCard({
      id: 's2',
      stage: 'signal',
      dismissed: false,
      lead_id: undefined,
      created_at: '2026-02-01T00:00:00Z',
      urgency_score: 82,
    } as any);

    expect(fractional.confidence).toBe(82);
    expect(percent.confidence).toBe(82);
    expect(fractional.confidenceSource).toBe('urgency_score');
  });

  it('uses captured_at when present for signal date awareness', () => {
    const card = mapSignalToGrowthBoardCard({
      id: 's3',
      stage: 'signal',
      dismissed: false,
      lead_id: undefined,
      created_at: '2026-01-01T00:00:00Z',
      captured_at: '2026-02-01T12:30:00Z',
    } as any);
    expect(card.createdAt).toBe('2026-02-01T12:30:00.000Z');
  });

  it('normalizes lead icp score whether 0-1 or 0-100 scale', () => {
    const fractionalLead = mapLeadToGrowthBoardCard({
      id: 'l1',
      stage: 'qualified',
      created_at: '2026-02-01T00:00:00Z',
      icp_score: 0.91,
    } as any);
    const percentLead = mapLeadToGrowthBoardCard({
      id: 'l2',
      stage: 'qualified',
      created_at: '2026-02-01T00:00:00Z',
      icp_score: 91,
    } as any);

    expect(fractionalLead.confidence).toBe(91);
    expect(percentLead.confidence).toBe(91);
    expect(percentLead.confidenceSource).toBe('icp_score');
  });

  it('maps growth signal card metadata into task extractedData for TaskCard details', () => {
    const signalCard = mapSignalToGrowthBoardCard({
      id: 's-meta',
      stage: 'signal',
      dismissed: false,
      lead_id: undefined,
      source: 'reddit',
      source_url: 'https://reddit.com/r/test/comments/abc',
      title: 'Need a better bookkeeping flow',
      content: 'Looking for automation around month-end close',
      comments: [{ author: 'ops1', text: 'same issue', posted_ago: '2h ago' }],
      num_comments: 12,
      score: 24,
      created_at: '2026-02-01T10:00:00Z',
      urgency_score: 0.77,
    } as any);

    const task = mapGrowthBoardCardToTask(signalCard);
    expect(task.extractedData?.vendor).toBe('REDDIT');
    expect(task.extractedData?.category).toBe('Signal/signals');
    expect(task.extractedData?.description).toContain('Looking for automation');
    expect(task.extractedData?.confidence_source).toBe('urgency_score');
    expect(task.extractedData?.original_post_url).toBe('https://reddit.com/r/test/comments/abc');
    expect(task.extractedData?.comments_count).toBe(12);
    expect(task.extractedData?.reactions).toBe(24);
  });
});
