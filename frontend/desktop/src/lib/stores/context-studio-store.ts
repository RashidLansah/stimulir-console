import { create } from 'zustand';
import type { ArtifactRecord, StudioMode } from '@/lib/types/artifacts';

interface ContextStudioStore {
  mode: StudioMode;
  splitRatio: number;
  openArtifactId: string | null;
  artifactsByScope: Record<string, ArtifactRecord[]>;
  setMode: (mode: StudioMode) => void;
  setSplitRatio: (ratio: number) => void;
  upsertArtifact: (scopeKey: string, artifact: ArtifactRecord) => void;
  openArtifact: (artifactId: string) => void;
  closeArtifact: () => void;
  getArtifactsForScope: (scopeKey: string) => ArtifactRecord[];
  getOpenArtifactForScope: (scopeKey: string) => ArtifactRecord | null;
}

export const useContextStudioStore = create<ContextStudioStore>((set, get) => ({
  mode: 'chat_only',
  splitRatio: 0.48,
  openArtifactId: null,
  artifactsByScope: {},
  setMode: (mode) => set({ mode }),
  setSplitRatio: (splitRatio) =>
    set({ splitRatio: Math.min(0.78, Math.max(0.22, splitRatio)) }),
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
  getArtifactsForScope: (scopeKey) => get().artifactsByScope[scopeKey] || [],
  getOpenArtifactForScope: (scopeKey) => {
    const state = get();
    if (!state.openArtifactId) return null;
    const artifacts = state.artifactsByScope[scopeKey] || [];
    return artifacts.find((a) => a.id === state.openArtifactId) || null;
  },
}));
