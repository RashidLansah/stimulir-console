export const LEGAL_TERMS_URL = 'https://www.stimulir.com/terms';
export const LEGAL_PRIVACY_URL = 'https://www.stimulir.com/privacy';
export const LEGAL_ENTITY_NAME = 'STIMULIR TECHNOLOGY LIMITED';
export const LEGAL_CONSENT_VERSION = '2026-03-02';

export type SignupLegalConsentSource = 'email_signup' | 'google_signup';

export type SignupLegalConsentMetadata = {
  legal_terms_accepted_at: string;
  legal_privacy_acknowledged_at: string;
  legal_terms_url: string;
  legal_privacy_url: string;
  legal_entity_name: string;
  legal_consent_version: string;
  legal_consent_source: SignupLegalConsentSource;
};

export const SIGNUP_LEGAL_CONSENT_STORAGE_KEY = 'stimulir_signup_legal_consent_v1';

export function createSignupLegalConsentMetadata(
  source: SignupLegalConsentSource,
  acceptedAt = new Date().toISOString(),
): SignupLegalConsentMetadata {
  return {
    legal_terms_accepted_at: acceptedAt,
    legal_privacy_acknowledged_at: acceptedAt,
    legal_terms_url: LEGAL_TERMS_URL,
    legal_privacy_url: LEGAL_PRIVACY_URL,
    legal_entity_name: LEGAL_ENTITY_NAME,
    legal_consent_version: LEGAL_CONSENT_VERSION,
    legal_consent_source: source,
  };
}

export function persistPendingSignupLegalConsent(metadata: SignupLegalConsentMetadata) {
  try {
    window.localStorage.setItem(SIGNUP_LEGAL_CONSENT_STORAGE_KEY, JSON.stringify(metadata));
  } catch {
    // Consent is still captured in the UI; storage is best-effort for OAuth redirects.
  }
}

export function readPendingSignupLegalConsent(): SignupLegalConsentMetadata | null {
  try {
    const raw = window.localStorage.getItem(SIGNUP_LEGAL_CONSENT_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<SignupLegalConsentMetadata>;
    if (
      typeof parsed.legal_terms_accepted_at !== 'string' ||
      typeof parsed.legal_privacy_acknowledged_at !== 'string' ||
      typeof parsed.legal_terms_url !== 'string' ||
      typeof parsed.legal_privacy_url !== 'string'
    ) {
      return null;
    }
    return {
      legal_terms_accepted_at: parsed.legal_terms_accepted_at,
      legal_privacy_acknowledged_at: parsed.legal_privacy_acknowledged_at,
      legal_terms_url: parsed.legal_terms_url,
      legal_privacy_url: parsed.legal_privacy_url,
      legal_entity_name: parsed.legal_entity_name || LEGAL_ENTITY_NAME,
      legal_consent_version: parsed.legal_consent_version || LEGAL_CONSENT_VERSION,
      legal_consent_source:
        parsed.legal_consent_source === 'google_signup' ? 'google_signup' : 'email_signup',
    };
  } catch {
    return null;
  }
}

export function clearPendingSignupLegalConsent() {
  try {
    window.localStorage.removeItem(SIGNUP_LEGAL_CONSENT_STORAGE_KEY);
  } catch {
    // Best-effort cleanup.
  }
}
