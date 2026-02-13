export type ArtifactType =
  | 'text/markdown'
  | 'text/html'
  | 'application/vnd.ant.react'
  | 'image/svg+xml'
  | 'application/vnd.ant.mermaid';

export interface ArtifactRecord {
  id: string;
  taskId: string;
  monthKey: string;
  title: string;
  type: ArtifactType;
  version: number;
  content: string;
  status: 'streaming' | 'complete' | 'error';
  createdAt: string;
  updatedAt: string;
  sourceMessageId?: string;
}

export type StudioMode = 'chat_only' | 'split_artifact' | 'artifact_fullscreen';

export interface ParsedArtifactPayload {
  id?: string;
  identifier?: string;
  title?: string;
  type?: ArtifactType | string;
  content: string;
}
