export type ArtifactType =
  | 'text/markdown'
  | 'text/html'
  | 'application/vnd.ant.react'
  | 'image/svg+xml'
  | 'application/vnd.stimulir.widget+html'
  | 'application/vnd.stimulir.widget+svg'
  | 'application/vnd.ant.mermaid'
  | 'application/vnd.stimulir.finance+json'
  | 'application/vnd.stimulir.finance+json;v=1'
  | 'application/vnd.stimulir.growth+json'
  | 'application/vnd.stimulir.growth+json;v=1'
  | 'application/vnd.stimulir.engineering+json'
  | 'application/vnd.stimulir.engineering+json;v=1'
  | 'application/vnd.stimulir.grid+json'
  | 'application/vnd.stimulir.workbook+json';

export interface ArtifactVersionSnapshot {
  version: number;
  title: string;
  type: ArtifactType;
  content: string;
  updatedAt: string;
}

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
  history?: ArtifactVersionSnapshot[];
}

export type StudioMode = 'chat_only' | 'split_artifact' | 'artifact_fullscreen';

export interface ParsedArtifactPayload {
  id?: string;
  identifier?: string;
  title?: string;
  type?: ArtifactType | string;
  content: string;
}
