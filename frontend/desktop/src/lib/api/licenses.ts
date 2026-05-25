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
export type LicenseTier = 'starter' | 'pro' | 'enterprise' | 'growth' | 'scale';
export type AllowedProvider = 'openai' | 'anthropic' | 'gemini';
export type Capability = 'llm' | 'vision' | 'tts' | 'p2p' | 'embeddings' | 'artifacts' | 'widgets';

export interface License {
  id: string;
  business_profile_id: string;
  customer_user_id?: string;
  customer_label?: string;
  inference_mode: InferenceMode;
  tier: LicenseTier;
  max_qps: number | null;
  monthly_request_quota: number | null;
  allowed_providers: AllowedProvider[];
  capabilities: Capability[];
  status: LicenseStatus;
  jwt: string | null;
  api_key_hash?: string;
  api_key_hash_algorithm?: string;
  /** Plaintext only present in issuance / rotate-key responses. */
  api_key?: string | null;
  inference_config?: Record<string, unknown>;
  features?: string[];
  grace_period_s?: number;
  byok_overage_pct?: number;
  free_tier_daily_requests?: number;
  byok_secret_arn?: string | null;
  cloud_endpoint: string | null;
  routing_token: string | null;
  byo_cloud_base_url: string | null;
  stripe_customer_id: string | null;
  customer_billing_id?: string | null;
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

export interface LicenseCreateRequest {
  business_profile_id: string;
  tier: Extract<LicenseTier, 'starter' | 'pro' | 'enterprise'>;
  inference_mode: InferenceMode;
  duration_days?: number;
  allowed_providers?: AllowedProvider[] | null;
  features?: string[];
  max_qps?: number | null;
  grace_period_s?: number;
  billing_id?: string | null;
  monthly_request_quota?: number | null;
  byok_overage_pct?: number;
  free_tier_daily_requests?: number;
  cloud_endpoint?: string | null;
  rate_card_version?: string | null;
  markup_input_pct?: number | null;
  markup_output_pct?: number | null;
}

export interface IssueLicenseRequest {
  business_profile_id?: string;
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
  jwt?: string;
  api_key_hash_algorithm?: string;
}

export interface LicenseSecretResponse {
  license: License;
  api_key: string;
  api_key_hash_algorithm: string;
  jwt: string;
}

export interface ManagedInferenceIssueRequest {
  business_profile_id: string;
  customer_id?: string | null;
  customer_name?: string | null;
  customer_email?: string | null;
  duration_days?: number;
  max_qps?: number | null;
  monthly_request_quota?: number | null;
}

export interface ByokProviderMetadata {
  provider: AllowedProvider;
  configured: boolean;
  key_hint: string | null;
  fingerprint: string | null;
}

export interface ByokMetadata {
  license_id: string;
  providers: ByokProviderMetadata[];
  has_secret: boolean;
}

export type ByokProviderKeys = Partial<Record<AllowedProvider, string>>;

export interface StoreByokKeysResponse {
  license_id: string;
  secret_arn: string;
  providers_set: AllowedProvider[];
}

function coerceProvider(value: string): AllowedProvider | null {
  const provider = value.toLowerCase().trim();
  return provider === 'openai' || provider === 'anthropic' || provider === 'gemini'
    ? provider
    : null;
}

function normalizeLicense(raw: any): License {
  const inferenceConfig = raw?.inference_config && typeof raw.inference_config === 'object'
    ? raw.inference_config as Record<string, unknown>
    : {};
  const providerValues = Array.isArray(raw?.allowed_providers)
    ? raw.allowed_providers
    : Array.isArray(inferenceConfig.allowed_providers)
      ? inferenceConfig.allowed_providers
      : [];
  const allowedProviders = providerValues
    .map((provider: unknown) => coerceProvider(String(provider || '')))
    .filter(Boolean) as AllowedProvider[];
  const features = Array.isArray(raw?.features)
    ? raw.features.map((item: unknown) => String(item || '').trim()).filter(Boolean)
    : [];
  const configString = (key: string): string | null => {
    const value = inferenceConfig[key];
    return typeof value === 'string' && value ? value : null;
  };

  return {
    ...raw,
    id: String(raw?.id || ''),
    business_profile_id: String(raw?.business_profile_id || ''),
    customer_user_id: raw?.customer_user_id ? String(raw.customer_user_id) : undefined,
    customer_label: raw?.customer_label || raw?.business_profile_id || raw?.id || '',
    inference_mode: raw?.inference_mode,
    tier: raw?.tier,
    status: raw?.status,
    max_qps: raw?.max_qps ?? null,
    monthly_request_quota: raw?.monthly_request_quota ?? null,
    allowed_providers: allowedProviders,
    capabilities: (Array.isArray(raw?.capabilities) ? raw.capabilities : features) as Capability[],
    features,
    jwt: raw?.jwt || null,
    inference_config: inferenceConfig,
    cloud_endpoint: raw?.cloud_endpoint || configString('cloud_endpoint'),
    routing_token: raw?.routing_token || configString('routing_token'),
    byo_cloud_base_url: raw?.byo_cloud_base_url || null,
    stripe_customer_id: raw?.stripe_customer_id || raw?.customer_billing_id || null,
    customer_billing_id: raw?.customer_billing_id || raw?.stripe_customer_id || null,
    use_case: raw?.use_case || null,
    notes: raw?.notes || null,
    created_at: raw?.created_at || '',
    updated_at: raw?.updated_at || raw?.created_at || '',
    expires_at: raw?.expires_at || null,
    last_used_at: raw?.last_used_at || null,
    revoked_at: raw?.revoked_at || null,
  };
}

function normalizeSecretResponse(raw: any): LicenseSecretResponse {
  return {
    license: normalizeLicense(raw?.license || {}),
    api_key: String(raw?.api_key || ''),
    api_key_hash_algorithm: String(raw?.api_key_hash_algorithm || ''),
    jwt: String(raw?.jwt || ''),
  };
}

export async function listLicenses(params?: { business_profile_id?: string | null }): Promise<License[]> {
  const { data } = await apiClient.get<{ items: any[] } | any[]>(
    '/api/v1/licenses',
    { params: params?.business_profile_id ? { business_profile_id: params.business_profile_id } : undefined },
  );
  const rows = Array.isArray(data) ? data : data?.items || [];
  return rows.map(normalizeLicense);
}

export async function getLicense(licenseId: string): Promise<License> {
  const { data } = await apiClient.get(`/api/v1/licenses/${encodeURIComponent(licenseId)}`);
  return normalizeLicense(data);
}

export async function createLicense(payload: LicenseCreateRequest): Promise<License> {
  const { data } = await apiClient.post('/api/v1/licenses', payload);
  return normalizeLicense(data);
}

export async function approveLicense(licenseId: string): Promise<LicenseSecretResponse> {
  const { data } = await apiClient.post(`/api/v1/licenses/${encodeURIComponent(licenseId)}/approve`, {});
  return normalizeSecretResponse(data);
}

export async function issueLicense(
  payload: IssueLicenseRequest
): Promise<IssueLicenseResponse> {
  const backendPayload: LicenseCreateRequest = {
    business_profile_id: String(payload.business_profile_id || ''),
    tier: payload.tier === 'enterprise' ? 'enterprise' : payload.tier === 'starter' ? 'starter' : 'pro',
    inference_mode: payload.inference_mode,
    allowed_providers: payload.allowed_providers || undefined,
    features: payload.capabilities || [],
    max_qps: payload.max_qps ?? undefined,
    monthly_request_quota: payload.monthly_request_quota ?? undefined,
    billing_id: payload.stripe_customer_id || undefined,
  };
  const license = await createLicense(backendPayload);
  return { license, api_key: '' };
}

export async function revokeLicense(licenseId: string, reason?: string): Promise<License> {
  const { data } = await apiClient.post<License>(
    `/api/v1/licenses/${encodeURIComponent(licenseId)}/revoke`,
    { reason: reason || null }
  );
  return normalizeLicense(data);
}

export async function rotateLicenseKey(
  licenseId: string
): Promise<LicenseSecretResponse> {
  const { data } = await apiClient.post(
    `/api/v1/licenses/${encodeURIComponent(licenseId)}/rotate-key`,
    {}
  );
  return normalizeSecretResponse(data);
}

export async function enableManagedInferenceLicense(
  payload: ManagedInferenceIssueRequest,
): Promise<License> {
  const { data } = await apiClient.post(
    '/api/v1/licenses/admin/managed-inference/enable',
    payload,
  );
  return normalizeLicense(data);
}

export async function getByokKeys(licenseId: string): Promise<ByokMetadata> {
  const { data } = await apiClient.get<ByokMetadata>(`/api/v1/licenses/${encodeURIComponent(licenseId)}/byok`);
  return data;
}

export async function storeByokKeys(
  licenseId: string,
  providerKeys: ByokProviderKeys,
): Promise<StoreByokKeysResponse> {
  const { data } = await apiClient.post<StoreByokKeysResponse>(
    `/api/v1/licenses/${encodeURIComponent(licenseId)}/byok`,
    providerKeys,
  );
  return data;
}

export async function deleteByokProviderKey(
  licenseId: string,
  provider: AllowedProvider,
): Promise<ByokMetadata> {
  const { data } = await apiClient.delete<ByokMetadata>(
    `/api/v1/licenses/${encodeURIComponent(licenseId)}/byok/${encodeURIComponent(provider)}`,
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
