import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import type { PlatformModelMode } from '@/lib/types/agent-chat';
import type { ArtifactRecord, StudioMode } from '@/lib/types/artifacts';

interface ContextStudioStore {
  mode: StudioMode;
  platformModelMode: PlatformModelMode;
  splitRatio: number;
  openArtifactId: string | null;
  pinnedTrayCollapsed: boolean;
  artifactsByScope: Record<string, ArtifactRecord[]>;
  setMode: (mode: StudioMode) => void;
  setPlatformModelMode: (mode: PlatformModelMode) => void;
  setSplitRatio: (ratio: number) => void;
  setPinnedTrayCollapsed: (collapsed: boolean) => void;
  upsertArtifact: (scopeKey: string, artifact: ArtifactRecord) => void;
  clearArtifactsForScope: (scopeKey: string) => void;
  openArtifact: (artifactId: string) => void;
  closeArtifact: () => void;
  getArtifactsForScope: (scopeKey: string) => ArtifactRecord[];
  getOpenArtifactForScope: (scopeKey: string) => ArtifactRecord | null;
}

const STORAGE_KEY = 'stimulir_context_studio_state_v3';
const MAX_ARTIFACT_HISTORY_PER_ITEM = 8;
const EMPTY_ARTIFACTS: ArtifactRecord[] = [];
const CANONICAL_ARTIFACT_CACHE = new WeakMap<ArtifactRecord[], ArtifactRecord[]>();

function clampSplitRatio(value: number): number {
  return Math.min(0.78, Math.max(0.22, value));
}

function artifactTimestamp(record: ArtifactRecord): number {
  const updated = Date.parse(String(record.updatedAt || ''));
  if (Number.isFinite(updated)) return updated;
  const created = Date.parse(String(record.createdAt || ''));
  return Number.isFinite(created) ? created : 0;
}

function artifactScore(record: ArtifactRecord): number {
  const versionScore = Number(record.version || 0) * 1_000_000_000;
  const statusBonus = record.status === 'complete' ? 100_000_000 : record.status === 'error' ? 10_000_000 : 0;
  return versionScore + statusBonus + artifactTimestamp(record);
}

function isGeneratedPlaceholder(record: ArtifactRecord): boolean {
  if (record.status === 'streaming') return false;
  const id = String(record.id || '').trim().toLowerCase();
  const title = String(record.title || '').trim().toLowerCase();
  const contentLen = String(record.content || '').trim().length;
  const placeholderId = id.endsWith(':generated-artifact') || id === 'generated-artifact';
  const placeholderTitle = !title || title === 'generated artifact';
  return (placeholderId || placeholderTitle) && contentLen === 0;
}

function hasSemanticTitle(record: ArtifactRecord): boolean {
  const title = String(record.title || '').trim().toLowerCase();
  return Boolean(title) && title !== 'generated artifact' && title !== 'artifact';
}

function dedupeArtifacts(records: ArtifactRecord[]): ArtifactRecord[] {
  if (!records.length) return EMPTY_ARTIFACTS;

  const realBySource = new Set(
    records
      .filter((record) => !isGeneratedPlaceholder(record) && Boolean(record.sourceMessageId))
      .map((record) => String(record.sourceMessageId))
  );
  const filtered = records.filter((record) => {
    if (!isGeneratedPlaceholder(record)) return true;
    const sourceMessageId = String(record.sourceMessageId || '').trim();
    if (sourceMessageId && realBySource.has(sourceMessageId)) return false;
    return false;
  });
  if (!filtered.length) return EMPTY_ARTIFACTS;
  const hasNamedArtifacts = filtered.some((record) => hasSemanticTitle(record));

  const byBody = new Map<string, ArtifactRecord>();
  for (const record of filtered) {
    if (hasNamedArtifacts && !hasSemanticTitle(record)) continue;
    const content = String(record.content || '').trim();
    const sourceMessageId = String(record.sourceMessageId || '').trim();
    const normalizedTitle = String(record.title || '').trim().toLowerCase();
    const hasSemanticTitleValue = hasSemanticTitle(record);
    const dedupeKey = content
      ? hasSemanticTitleValue
        ? `title:${normalizedTitle}`
        : `${record.type}|${content}`
      : `${record.type}|${record.id}|${sourceMessageId || 'nosource'}`;
    const existing = byBody.get(dedupeKey);
    if (!existing) {
      byBody.set(dedupeKey, record);
      continue;
    }
    const existingScore = artifactScore(existing);
    const candidateScore = artifactScore(record);
    if (candidateScore >= existingScore) byBody.set(dedupeKey, record);
  }

  return Array.from(byBody.values()).sort((a, b) => artifactTimestamp(b) - artifactTimestamp(a));
}

function canonicalizeArtifactRecords(records: ArtifactRecord[]): ArtifactRecord[] {
  if (!records.length) return EMPTY_ARTIFACTS;
  const cached = CANONICAL_ARTIFACT_CACHE.get(records);
  if (cached) return cached;
  const canonical = dedupeArtifacts(records);
  CANONICAL_ARTIFACT_CACHE.set(records, canonical);
  return canonical;
}

export const useContextStudioStore = create<ContextStudioStore>()(
  persist(
    (set, get) => ({
      mode: 'chat_only',
      platformModelMode: 'llm_direct',
      splitRatio: 0.48,
      openArtifactId: null,
      pinnedTrayCollapsed: true,
      artifactsByScope: {},
      setMode: (mode) => set({ mode }),
      setPlatformModelMode: (platformModelMode) => set({ platformModelMode }),
      setSplitRatio: (splitRatio) => set({ splitRatio: clampSplitRatio(splitRatio) }),
      setPinnedTrayCollapsed: (pinnedTrayCollapsed) => set({ pinnedTrayCollapsed }),
      upsertArtifact: (scopeKey, artifact) =>
        set((state) => {
          const existing = state.artifactsByScope[scopeKey] || [];
          const idx = existing.findIndex((a) => a.id === artifact.id);
          let next: ArtifactRecord[];

          if (idx >= 0) {
            const previous = existing[idx];
            const hasVersionChange = previous.version !== artifact.version;
            const hasMeaningfulChange =
              hasVersionChange ||
              previous.content !== artifact.content ||
              previous.type !== artifact.type ||
              previous.title !== artifact.title;

            let mergedHistory = previous.history ? [...previous.history] : [];
            if (hasVersionChange) {
              const alreadyCaptured = mergedHistory.some((snapshot) => snapshot.version === previous.version);
              if (!alreadyCaptured) {
                mergedHistory.push({
                  version: previous.version,
                  title: previous.title,
                  type: previous.type,
                  content: previous.content,
                  updatedAt: previous.updatedAt,
                });
              }
            }

            if (mergedHistory.length > MAX_ARTIFACT_HISTORY_PER_ITEM) {
              mergedHistory = mergedHistory.slice(-MAX_ARTIFACT_HISTORY_PER_ITEM);
            }

            const merged: ArtifactRecord = {
              ...artifact,
              history: mergedHistory.length ? mergedHistory : undefined,
            };

            next = [...existing];
            next[idx] = merged;
          } else {
            next = [artifact, ...existing];
          }
          const canonical = dedupeArtifacts(next);

          return {
            artifactsByScope: {
              ...state.artifactsByScope,
              [scopeKey]: canonical,
            },
          };
        }),
      clearArtifactsForScope: (scopeKey) =>
        set((state) => {
          if (!state.artifactsByScope[scopeKey]) return state;
          const next = { ...state.artifactsByScope };
          delete next[scopeKey];
          return { artifactsByScope: next };
        }),
      openArtifact: (openArtifactId) =>
        set({
          openArtifactId,
          mode: 'split_artifact',
        }),
      closeArtifact: () =>
        set({
          openArtifactId: null,
          mode: 'chat_only',
        }),
      // IMPORTANT: must return a stable reference when empty. React will warn and can
      // infinite-loop if getSnapshot returns a new array each call (e.g. `|| []`).
      getArtifactsForScope: (scopeKey) => {
        const records = get().artifactsByScope[scopeKey] || EMPTY_ARTIFACTS;
        return canonicalizeArtifactRecords(records);
      },
      getOpenArtifactForScope: (scopeKey) => {
        const state = get();
        if (!state.openArtifactId) return null;
        const artifacts = state.artifactsByScope[scopeKey] || EMPTY_ARTIFACTS;
        return artifacts.find((a) => a.id === state.openArtifactId) || null;
      },
    }),
    {
      name: STORAGE_KEY,
      version: 1,
      migrate: (persistedState: any) => ({
        splitRatio: clampSplitRatio(Number(persistedState?.splitRatio ?? 0.48)),
        pinnedTrayCollapsed: Boolean(persistedState?.pinnedTrayCollapsed ?? true),
        platformModelMode: 'llm_direct' as PlatformModelMode,
      }),
      partialize: (state) => ({
        splitRatio: clampSplitRatio(state.splitRatio),
        pinnedTrayCollapsed: state.pinnedTrayCollapsed,
        platformModelMode: state.platformModelMode,
      }),
    }
  )
);
