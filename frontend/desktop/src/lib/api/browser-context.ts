import apiClient from './client';

export async function startBrowserContextTakeover(requestId: string) {
  const id = String(requestId || '').trim();
  if (!id) throw new Error('Missing browser context request id');
  return apiClient.post(`/api/v1/browser-context/${id}/takeover/start`);
}

export async function completeBrowserContextTakeover(
  requestId: string,
  contextMetadata: Record<string, unknown> = {}
) {
  const id = String(requestId || '').trim();
  if (!id) throw new Error('Missing browser context request id');
  return apiClient.post(`/api/v1/browser-context/${id}/takeover/complete`, {
    context_metadata: contextMetadata,
  });
}

