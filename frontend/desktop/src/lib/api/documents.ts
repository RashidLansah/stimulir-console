import apiClient from './client';

export interface DocumentAccessUrlResponse {
  document_id: string;
  access_url: string;
  expires_at: string;
  bucket: string;
  storage_key: string;
  document_kind: string;
  content_type: string;
  size_bytes: number;
  source: string;
}

export async function createDocumentAccessUrl(
  documentId: string,
  options?: {
    expiresInSeconds?: number;
    download?: boolean;
  }
): Promise<DocumentAccessUrlResponse> {
  const id = String(documentId || '').trim();
  if (!id) throw new Error('Missing document id');

  const payload: Record<string, unknown> = {};
  if (typeof options?.expiresInSeconds === 'number') {
    payload.expires_in_seconds = options.expiresInSeconds;
  }
  if (typeof options?.download === 'boolean') {
    payload.download = options.download;
  }

  const response = await apiClient.post(`/api/v1/documents/${encodeURIComponent(id)}/access-url`, payload);
  return response.data as DocumentAccessUrlResponse;
}
