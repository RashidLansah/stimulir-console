import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import type { ArtifactRecord, StudioMode } from '@/lib/types/artifacts';

interface ContextStudioStore {
  mode: StudioMode;
  splitRatio: number;
  openArtifactId: string | null;
  pinnedTrayCollapsed: boolean;
  artifactsByScope: Record<string, ArtifactRecord[]>;
  setMode: (mode: StudioMode) => void;
  setSplitRatio: (ratio: number) => void;
  setPinnedTrayCollapsed: (collapsed: boolean) => void;
  upsertArtifact: (scopeKey: string, artifact: ArtifactRecord) => void;
  openArtifact: (artifactId: string) => void;
  closeArtifact: () => void;
  getArtifactsForScope: (scopeKey: string) => ArtifactRecord[];
  getOpenArtifactForScope: (scopeKey: string) => ArtifactRecord | null;
}

const STORAGE_KEY = 'stimulir_context_studio_state_v1';
const MAX_ARTIFACTS_PER_SCOPE = 10;
const MAX_ARTIFACT_CONTENT_CHARS = 200_000;
const EMPTY_ARTIFACTS: ArtifactRecord[] = [];

function clampSplitRatio(value: number): number {
  return Math.min(0.78, Math.max(0.22, value));
}

function trimArtifactsByScope(input: Record<string, ArtifactRecord[]>): Record<string, ArtifactRecord[]> {
  const out: Record<string, ArtifactRecord[]> = {};
  for (const [scopeKey, artifacts] of Object.entries(input || {})) {
    const trimmed = (artifacts || []).slice(0, MAX_ARTIFACTS_PER_SCOPE).map((a) => {
      const content = typeof a.content === 'string' ? a.content : String(a.content ?? '');
      return content.length > MAX_ARTIFACT_CONTENT_CHARS
        ? { ...a, content: content.slice(0, MAX_ARTIFACT_CONTENT_CHARS) }
        : a;
    });
    if (trimmed.length) out[scopeKey] = trimmed;
  }
  return out;
}

export const useContextStudioStore = create<ContextStudioStore>()(
  persist(
    (set, get) => ({
      mode: 'chat_only',
      splitRatio: 0.48,
      openArtifactId: null,
      pinnedTrayCollapsed: true,
      artifactsByScope: {},
      setMode: (mode) => set({ mode }),
      setSplitRatio: (splitRatio) => set({ splitRatio: clampSplitRatio(splitRatio) }),
      setPinnedTrayCollapsed: (pinnedTrayCollapsed) => set({ pinnedTrayCollapsed }),
      upsertArtifact: (scopeKey, artifact) =>
        set((state) => {
          const existing = state.artifactsByScope[scopeKey] || [];
          const next = existing.some((a) => a.id === artifact.id)
            ? existing.map((a) => (a.id === artifact.id ? artifact : a))
            : [artifact, ...existing];
          return {
            artifactsByScope: {
              ...state.artifactsByScope,
              [scopeKey]: next,
            },
          };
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
      getArtifactsForScope: (scopeKey) => get().artifactsByScope[scopeKey] || EMPTY_ARTIFACTS,
      getOpenArtifactForScope: (scopeKey) => {
        const state = get();
        if (!state.openArtifactId) return null;
        const artifacts = state.artifactsByScope[scopeKey] || EMPTY_ARTIFACTS;
        return artifacts.find((a) => a.id === state.openArtifactId) || null;
      },
    }),
    {
      name: STORAGE_KEY,
      partialize: (state) => ({
        splitRatio: clampSplitRatio(state.splitRatio),
        pinnedTrayCollapsed: state.pinnedTrayCollapsed,
        artifactsByScope: trimArtifactsByScope(state.artifactsByScope),
      }),
    }
  )
);
