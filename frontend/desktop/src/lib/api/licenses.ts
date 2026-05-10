/**
 * Hybrie license issuance API client.
 *
 * NOTE: This is the *frontend's assumed contract* for `/api/v1/licenses`.
 * The backend agent owns the source of truth; field names and shapes here
 * are derived from the issuance spec and must stay in sync with the backend
 * implementation. If the backend deviates, update this file rather than the
 * page components — keep the contract centralized.
 *
 * Security:
 *  - `api_key` plaintext is ONLY returned by `issueLicense()` and
 *    `rotateLicenseKey()`. After display + copy, callers MUST drop it from
 *    React state and never persist it (no localStorage, no sessionStorage,
 *    no cookies, no query params).
 */
import apiClient from './client';

export type InferenceMode = 'byo_keys' | 'byo_cloud' | 'hybrie_cloud';
export type LicenseStatus =
  | 'pending'
  | 'active'
  | 'suspended'
  | 'revoked'
  | 'expired';
export type LicenseTier = 'starter' | 'growth' | 'scale' | 'enterprise';
export type AllowedProvider = 'openai' | 'anthropic' | 'gemini';
export type Capability = 'llm' | 'vision' | 'tts' | 'p2p';

export interface License {
  id: string;
  business_profile_id: string;
  customer_label: string;
  inference_mode: InferenceMode;
  tier: LicenseTier;
  max_qps: number | null;
  monthly_request_quota: number | null;
  allowed_providers: AllowedProvider[];
  capabilities: Capability[];
  status: LicenseStatus;
  jwt: string | null;
  /** Plaintext only present in issuance / rotate-key responses. */
  api_key?: string | null;
  cloud_endpoint: string | null;
  routing_token: string | null;
  byo_cloud_base_url: string | null;
  stripe_customer_id: string | null;
  use_case: string | null;
  notes: string | null;
  created_at: string;
  updated_at: string;
  expires_at: string | null;
  last_used_at: string | null;
  revoked_at: string | null;
  image_digest?: string | null;
  image_tag?: string | null;
}

export interface IssueLicenseRequest {
  customer_label: string;
  inference_mode: InferenceMode;
  tier?: LicenseTier;
  max_qps?: number | null;
  monthly_request_quota?: number | null;
  allowed_providers?: AllowedProvider[];
  capabilities?: Capability[];
  byo_cloud_base_url?: string | null;
  byo_cloud_api_key?: string | null;
  stripe_customer_id?: string | null;
  use_case?: string | null;
  notes?: string | null;
}

export interface IssueLicenseResponse {
  license: License;
  /** ALWAYS plaintext on issuance — show once, copy, drop. */
  api_key: string;
}

export interface RotateLicenseKeyResponse {
  license: License;
  /** New plaintext api_key — show once. */
  api_key: string;
}

export async function listLicenses(): Promise<License[]> {
  const { data } = await apiClient.get<{ items: License[] } | License[]>(
    '/api/v1/licenses'
  );
  if (Array.isArray(data)) return data;
  return data?.items || [];
}

export async function getLicense(licenseId: string): Promise<License> {
  const { data } = await apiClient.get<License>(`/api/v1/licenses/${encodeURIComponent(licenseId)}`);
  return data;
}

export async function issueLicense(
  payload: IssueLicenseRequest
): Promise<IssueLicenseResponse> {
  const { data } = await apiClient.post<IssueLicenseResponse>(
    '/api/v1/licenses',
    payload
  );
  return data;
}

export async function revokeLicense(licenseId: string, reason?: string): Promise<License> {
  const { data } = await apiClient.post<License>(
    `/api/v1/licenses/${encodeURIComponent(licenseId)}/revoke`,
    { reason: reason || null }
  );
  return data;
}

export async function rotateLicenseKey(
  licenseId: string
): Promise<RotateLicenseKeyResponse> {
  const { data } = await apiClient.post<RotateLicenseKeyResponse>(
    `/api/v1/licenses/${encodeURIComponent(licenseId)}/rotate-key`,
    {}
  );
  return data;
}

/** Pretty-print a status badge label. */
export function describeLicenseStatus(status: LicenseStatus): string {
  switch (status) {
    case 'pending':
      return 'Pending review';
    case 'active':
      return 'Active';
    case 'suspended':
      return 'Suspended';
    case 'revoked':
      return 'Revoked';
    case 'expired':
      return 'Expired';
    default:
      return status;
  }
}

export function describeInferenceMode(mode: InferenceMode): string {
  switch (mode) {
    case 'byo_keys':
      return 'BYO provider keys';
    case 'byo_cloud':
      return 'BYO private cloud';
    case 'hybrie_cloud':
      return 'Hybrie managed cloud';
    default:
      return mode;
  }
}

/** Human-readable countdown to expiry. Returns null when no expiry set. */
export function formatExpiryCountdown(expiresAt: string | null | undefined): string | null {
  if (!expiresAt) return null;
  const expiryMs = Date.parse(expiresAt);
  if (Number.isNaN(expiryMs)) return null;
  const diffMs = expiryMs - Date.now();
  if (diffMs <= 0) return 'Expired';
  const days = Math.floor(diffMs / (24 * 60 * 60 * 1000));
  if (days >= 30) {
    const months = Math.floor(days / 30);
    return `${months}mo left`;
  }
  if (days >= 1) return `${days}d left`;
  const hours = Math.floor(diffMs / (60 * 60 * 1000));
  if (hours >= 1) return `${hours}h left`;
  const minutes = Math.max(1, Math.floor(diffMs / (60 * 1000)));
  return `${minutes}m left`;
}

export function formatRelativeTime(iso: string | null | undefined): string {
  if (!iso) return 'Never';
  const ms = Date.parse(iso);
  if (Number.isNaN(ms)) return 'Never';
  const diffMs = Date.now() - ms;
  if (diffMs < 60_000) return 'Just now';
  const minutes = Math.floor(diffMs / 60_000);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days < 30) return `${days}d ago`;
  const months = Math.floor(days / 30);
  if (months < 12) return `${months}mo ago`;
  const years = Math.floor(months / 12);
  return `${years}y ago`;
}
