export const LEGAL_TERMS_URL = 'https://www.stimulir.com/terms';
export const LEGAL_PRIVACY_URL = 'https://www.stimulir.com/privacy';
export const LEGAL_ENTITY_NAME = 'STIMULIR TECHNOLOGY LIMITED';
export const LEGAL_CONSENT_VERSION = '2026-03-02';

export type SignupLegalConsentMetadata = {
  legal_terms_accepted_at: string;
  legal_privacy_acknowledged_at: string;
  legal_terms_url: string;
  legal_privacy_url: string;
  legal_entity_name: string;
  legal_consent_version: string;
  legal_consent_source: 'mobile_email_signup';
};

export function createSignupLegalConsentMetadata(
  acceptedAt = new Date().toISOString(),
): SignupLegalConsentMetadata {
  return {
    legal_terms_accepted_at: acceptedAt,
    legal_privacy_acknowledged_at: acceptedAt,
    legal_terms_url: LEGAL_TERMS_URL,
    legal_privacy_url: LEGAL_PRIVACY_URL,
    legal_entity_name: LEGAL_ENTITY_NAME,
    legal_consent_version: LEGAL_CONSENT_VERSION,
    legal_consent_source: 'mobile_email_signup',
  };
}
