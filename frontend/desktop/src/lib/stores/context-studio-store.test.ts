import { beforeEach, describe, expect, it } from 'vitest';
import { useContextStudioStore } from './context-studio-store';
import type { ArtifactRecord } from '@/lib/types/artifacts';

const STORAGE_KEY = 'stimulir_context_studio_state_v3';

function makeArtifact(overrides: Partial<ArtifactRecord> = {}): ArtifactRecord {
  return {
    id: 'scope:generated-artifact',
    taskId: 'scope',
    monthKey: 'scope',
    title: 'Generated artifact',
    type: 'text/markdown',
    version: 1,
    content: '',
    status: 'streaming',
    createdAt: '2026-03-03T00:00:00.000Z',
    updatedAt: '2026-03-03T00:00:00.000Z',
    ...overrides,
  };
}

describe('context-studio-store artifact dedupe', () => {
  beforeEach(() => {
    localStorage.removeItem(STORAGE_KEY);
    useContextStudioStore.setState(
      {
        mode: 'chat_only',
        platformModelMode: 'llm_direct',
        splitRatio: 0.48,
        openArtifactId: null,
        pinnedTrayCollapsed: true,
        artifactsByScope: {},
      }
    );
  });

  it('keeps streaming generated placeholder artifacts while content is arriving', () => {
    const store = useContextStudioStore.getState();
    store.upsertArtifact('scope', makeArtifact({ status: 'streaming', content: '' }));

    const records = useContextStudioStore.getState().getArtifactsForScope('scope');
    expect(records).toHaveLength(1);
    expect(records[0].status).toBe('streaming');
  });

  it('filters completed empty generated placeholders from artifact lists', () => {
    const store = useContextStudioStore.getState();
    store.upsertArtifact('scope', makeArtifact({ status: 'complete', content: '' }));

    const records = useContextStudioStore.getState().getArtifactsForScope('scope');
    expect(records).toHaveLength(0);
  });

  it('dedupes multiple artifacts from the same source message into one logical entry', () => {
    const store = useContextStudioStore.getState();
    store.upsertArtifact(
      'scope',
      makeArtifact({
        id: 'scope:generated-artifact',
        title: 'February Close',
        content: '# draft',
        status: 'streaming',
        sourceMessageId: 'assistant-1',
      })
    );

    store.upsertArtifact(
      'scope',
      makeArtifact({
        id: 'scope:artifact-123',
        title: 'February Close',
        content: '# final',
        status: 'complete',
        sourceMessageId: 'assistant-1',
        updatedAt: '2026-03-03T00:00:10.000Z',
      })
    );

    const records = useContextStudioStore.getState().getArtifactsForScope('scope');
    expect(records).toHaveLength(1);
    expect(records[0].id).toBe('scope:artifact-123');
    expect(records[0].status).toBe('complete');
    expect(records[0].content).toBe('# final');
  });

  it('keeps distinct titled artifacts from the same source message', () => {
    const store = useContextStudioStore.getState();
    store.upsertArtifact(
      'scope',
      makeArtifact({
        id: 'scope:revenue-dashboard',
        title: 'Revenue Dashboard - March 2026',
        content: '{"kind":"chart"}',
        type: 'application/vnd.stimulir.finance+json',
        status: 'complete',
        sourceMessageId: 'assistant-1',
        updatedAt: '2026-03-03T00:00:01.000Z',
      })
    );
    store.upsertArtifact(
      'scope',
      makeArtifact({
        id: 'scope:cash-collected',
        title: 'Cash Collected - March 2026',
        content: '{"kind":"kpi"}',
        type: 'application/vnd.stimulir.finance+json',
        status: 'complete',
        sourceMessageId: 'assistant-1',
        updatedAt: '2026-03-03T00:00:02.000Z',
      })
    );

    const records = useContextStudioStore.getState().getArtifactsForScope('scope');
    expect(records).toHaveLength(2);
    expect(records.map((record) => record.title)).toEqual([
      'Cash Collected - March 2026',
      'Revenue Dashboard - March 2026',
    ]);
  });

  it('dedupes artifacts with same semantic title across different source messages', () => {
    const store = useContextStudioStore.getState();
    store.upsertArtifact(
      'scope',
      makeArtifact({
        id: 'scope:artifact-a',
        title: 'February 2026 Close-Readiness Summary',
        content: '# version a',
        status: 'complete',
        sourceMessageId: 'assistant-1',
        updatedAt: '2026-03-03T00:00:01.000Z',
      })
    );
    store.upsertArtifact(
      'scope',
      makeArtifact({
        id: 'scope:artifact-b',
        title: 'February 2026 Close-Readiness Summary',
        content: '# version b',
        status: 'complete',
        sourceMessageId: 'assistant-2',
        updatedAt: '2026-03-03T00:00:02.000Z',
      })
    );

    const records = useContextStudioStore.getState().getArtifactsForScope('scope');
    expect(records).toHaveLength(1);
    expect(records[0].content).toBe('# version b');
  });

  it('dedupes same semantic title even when stream/final artifact types differ', () => {
    const store = useContextStudioStore.getState();
    store.upsertArtifact(
      'scope',
      makeArtifact({
        id: 'scope:artifact-stream',
        title: 'February 2026 Close-Readiness Summary',
        type: 'text/markdown',
        content: '# markdown body',
        status: 'complete',
        sourceMessageId: 'assistant-1',
        updatedAt: '2026-03-03T00:00:01.000Z',
      })
    );
    store.upsertArtifact(
      'scope',
      makeArtifact({
        id: 'scope:artifact-final',
        title: 'February 2026 Close-Readiness Summary',
        type: 'text/html',
        content: '<h1>html body</h1>',
        status: 'complete',
        sourceMessageId: 'assistant-2',
        updatedAt: '2026-03-03T00:00:02.000Z',
      })
    );

    const records = useContextStudioStore.getState().getArtifactsForScope('scope');
    expect(records).toHaveLength(1);
    expect(records[0].id).toBe('scope:artifact-final');
    expect(records[0].type).toBe('text/html');
  });

  it('drops generic titled artifacts when a semantic titled artifact exists', () => {
    const store = useContextStudioStore.getState();
    store.upsertArtifact(
      'scope',
      makeArtifact({
        id: 'scope:generated-artifact',
        title: 'Generated artifact',
        content: '# generic body',
        status: 'complete',
        sourceMessageId: 'assistant-1',
      })
    );
    store.upsertArtifact(
      'scope',
      makeArtifact({
        id: 'scope:february-2026-close-readiness-summary',
        title: 'February 2026 Close-Readiness Summary',
        content: '# semantic body',
        status: 'complete',
        sourceMessageId: 'assistant-2',
      })
    );

    const records = useContextStudioStore.getState().getArtifactsForScope('scope');
    expect(records).toHaveLength(1);
    expect(records[0].title).toBe('February 2026 Close-Readiness Summary');
  });

  it('persists the selected platform model mode', () => {
    const store = useContextStudioStore.getState();
    store.setPlatformModelMode('d2l_chain');

    expect(useContextStudioStore.getState().platformModelMode).toBe('d2l_chain');
  });
});
