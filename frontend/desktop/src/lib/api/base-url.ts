export function normalizeApiBaseUrl(raw: string): string {
  const s = String(raw || '').trim().replace(/\s+/g, '');
  const noTrailingSlash = s.replace(/\/+$/, '');
  // Many devs accidentally set VITE_API_URL including the version prefix.
  // Our clients already prefix requests with /api/v1, so strip it here.
  return noTrailingSlash.replace(/\/api\/v1$/i, '') || 'http://localhost:8000';
}
