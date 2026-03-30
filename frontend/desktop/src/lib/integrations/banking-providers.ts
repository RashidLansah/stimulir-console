/**
 * Banking provider helpers.
 *
 * Centralizes the logic for determining whether a provider belongs to the
 * "banking" category (TrueLayer, Plaid, or future open-banking providers)
 * so that consumer code does not need to maintain inline lists of provider keys.
 */

/** Provider keys that are classified as open-banking / bank-feed providers. */
const BANKING_PROVIDER_KEYS = new Set(['truelayer', 'plaid']);

/** Source values that identify bank-feed providers in the backend response. */
const BANKING_SOURCE_VALUES = new Set(['truelayer', 'plaid']);

/** Whether a given provider key or source is a banking/open-banking provider. */
export function isBankingProvider(providerKeyOrSource: string | null | undefined): boolean {
  if (!providerKeyOrSource) return false;
  const normalized = providerKeyOrSource.toLowerCase().trim();
  return BANKING_PROVIDER_KEYS.has(normalized) || BANKING_SOURCE_VALUES.has(normalized);
}

/** Whether a given provider key is specifically Plaid (uses embedded Link widget). */
export function isPlaidProvider(providerKey: string | null | undefined): boolean {
  return providerKey?.toLowerCase().trim() === 'plaid';
}

/** Whether a given provider key is specifically TrueLayer (uses OAuth redirect). */
export function isTrueLayerProvider(providerKey: string | null | undefined): boolean {
  return providerKey?.toLowerCase().trim() === 'truelayer';
}

/** Blurbs for banking provider cards. */
export const BANKING_PROVIDER_BLURBS: Record<string, string> = {
  truelayer: 'Open banking bank feeds and consented account access',
  plaid: 'Open banking via Plaid Link',
};
