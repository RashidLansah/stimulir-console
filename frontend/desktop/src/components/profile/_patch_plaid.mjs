#!/usr/bin/env node
/**
 * Apply targeted Plaid Link integration patches to BusinessProfileEditor.tsx
 *
 * Run: node frontend/desktop/src/components/profile/_patch_plaid.mjs
 */
import { readFileSync, writeFileSync } from 'fs';

const FILE = new URL('./BusinessProfileEditor.tsx', import.meta.url).pathname;

let content = readFileSync(FILE, 'utf8');
const original = content;

function assertReplace(label, search, replacement, count = 1) {
  let found = 0;
  let pos = 0;
  while (pos < content.length) {
    const idx = content.indexOf(search, pos);
    if (idx === -1) break;
    found++;
    if (found <= count) {
      content = content.slice(0, idx) + replacement + content.slice(idx + search.length);
      pos = idx + replacement.length;
    } else {
      pos = idx + search.length;
    }
  }
  if (found === 0) {
    throw new Error(`PATCH "${label}": search string not found.\nExpected:\n${search.slice(0, 200)}...`);
  }
  if (found > count) {
    console.warn(`PATCH "${label}": found ${found} matches, replaced first ${count}.`);
  }
  console.log(`  [OK] ${label}`);
}

console.log('Applying Plaid Link patches to BusinessProfileEditor.tsx...\n');

// ─── PATCH 1: Add imports ───────────────────────────────────────────
assertReplace(
  '1. Add Plaid + banking-provider imports',
  `} from '@/lib/api/integrations';\n\ntype McpProvider`,
  `} from '@/lib/api/integrations';
import { usePlaidConnect } from '@/hooks/usePlaidConnect';
import { isBankingProvider, isPlaidProvider, isTrueLayerProvider } from '@/lib/integrations/banking-providers';

type McpProvider`,
);

// ─── PATCH 2: Add plaid to ACCOUNTING_PROVIDER_META ─────────────────
assertReplace(
  '2. Add plaid blurb to ACCOUNTING_PROVIDER_META',
  `  truelayer: { blurb: 'Open banking bank feeds and consented account access' },
};`,
  `  truelayer: { blurb: 'Open banking bank feeds and consented account access' },
  plaid: { blurb: 'Open banking via Plaid Link' },
};`,
);

// ─── PATCH 3: Add Plaid hook in component body ─────────────────────
// Place it right before the processOAuthEvent useEffect block.
// Find "  useEffect(() => {" that precedes "const processOAuthEvent".
// The effect starts a few lines before processOAuthEvent.
// Looking at the code, the useEffect that contains processOAuthEvent
// is identified by the pattern below.
assertReplace(
  '3. Add usePlaidConnect hook before processOAuthEvent effect',
  `  useEffect(() => {
    const processOAuthEvent = async (payload: OAuthEventPayload | null) => {`,
  `  // Plaid Link embedded widget flow (no OAuth redirect needed)
  const plaidConnect = usePlaidConnect({
    onSuccess: () => {
      void fetchIntegrationData();
      addToast('Plaid bank account connected', 'success');
    },
    onError: (error) => {
      addToast(error, 'error');
    },
  });

  useEffect(() => {
    const processOAuthEvent = async (payload: OAuthEventPayload | null) => {`,
);

// ─── PATCH 4: handleConnect — bail early for Plaid ──────────────────
assertReplace(
  '4. Add Plaid early-return in handleConnect',
  `  const handleConnect = async (provider: Provider) => {
    if (!profile) return;

    const isTrueLayer`,
  `  const handleConnect = async (provider: Provider) => {
    if (!profile) return;

    // Plaid uses an embedded Link widget, not an OAuth redirect
    if (isPlaidProvider(provider.key)) {
      plaidConnect.initiate();
      return;
    }

    const isTrueLayer`,
);

// ─── PATCH 5: handleConnect — use isBankingProvider for the exclusive-accounting guard
assertReplace(
  '5. Use isBankingProvider in exclusive-accounting guard',
  `    const isTrueLayer = provider.key === 'truelayer' || (provider.source ?? 'accountingcli') === 'truelayer';
    if (
      !isTrueLayer &&
      activeExternalAccountingProvider &&`,
  `    const isTrueLayerOrBanking = isBankingProvider(provider.key) || isBankingProvider(provider.source ?? '');
    if (
      !isTrueLayerOrBanking &&
      activeExternalAccountingProvider &&`,
);

// ─── PATCH 6: accountingProviders filter — exclude all banking ──────
assertReplace(
  '6. Exclude all banking providers from accountingProviders',
  `  const accountingProviders = providers.filter((provider) => {
    const source = provider.source ?? 'accountingcli';
    return provider.key !== 'truelayer' && source === 'accountingcli';
  });`,
  `  const accountingProviders = providers.filter((provider) => {
    const source = provider.source ?? 'accountingcli';
    return !isBankingProvider(provider.key) && !isBankingProvider(source) && source === 'accountingcli';
  });`,
);

// ─── PATCH 7: activeExternalAccountingProvider ownership ────────────
assertReplace(
  '7. Use isBankingProvider in activeExternalAccountingProvider ownership',
  `          provider.ownership_scope ?? (provider.key === 'truelayer' ? 'business' : 'user');`,
  `          provider.ownership_scope ?? (isBankingProvider(provider.key) ? 'business' : 'user');`,
);

// ─── PATCH 8: bankProviders filter — include all banking ────────────
assertReplace(
  '8. Use isBankingProvider in bankProviders filter',
  `  const bankProviders = providers.filter((provider) => {
    const source = provider.source ?? 'accountingcli';
    return provider.key === 'truelayer' || source === 'truelayer';
  });`,
  `  const bankProviders = providers.filter((provider) => {
    const source = provider.source ?? 'accountingcli';
    return isBankingProvider(provider.key) || isBankingProvider(source);
  });`,
);

// ─── PATCH 9: renderFinanceProviderCard — add isBanking/isPlaid ─────
assertReplace(
  '9a. Add isBanking/isPlaid declarations in renderFinanceProviderCard',
  `    const isTrueLayer = provider.key === 'truelayer';
    const ownershipScope =
      provider.ownership_scope ?? (isTrueLayer ? 'business' : 'user');`,
  `    const isBanking = isBankingProvider(provider.key) || isBankingProvider(provider.source ?? '');
    const isTrueLayer = isTrueLayerProvider(provider.key);
    const isPlaid = isPlaidProvider(provider.key);
    const ownershipScope =
      provider.ownership_scope ?? (isBanking ? 'business' : 'user');`,
);

assertReplace(
  '9b. Use isBanking for ledgerLocksProvider',
  `    const ledgerLocksProvider = ledgerConnected && !isTrueLayer;
    const lockedByActiveAccountingProvider =
      !isTrueLayer &&`,
  `    const ledgerLocksProvider = ledgerConnected && !isBanking;
    const lockedByActiveAccountingProvider =
      !isBanking &&`,
);

assertReplace(
  '9c. Use isBanking for canConnect (allow multiple connections)',
  `      (isTrueLayer || !providerIntegration)`,
  `      (isBanking || !providerIntegration)`,
);

assertReplace(
  '9d. Use isBanking for connection count badge',
  `              {isTrueLayer && visibleProviderIntegrationCount > 0 ? (`,
  `              {isBanking && visibleProviderIntegrationCount > 0 ? (`,
);

assertReplace(
  '9e. Use isBanking for multiple-connection detail rows',
  `            {isTrueLayer && visibleProviderIntegrationCount > 1 ? (`,
  `            {isBanking && visibleProviderIntegrationCount > 1 ? (`,
);

// ─── PATCH 10: "Add bank" button for connected state ────────────────
assertReplace(
  '10. Update connected-state "Add bank" button for banking providers + Plaid loading',
  `              {isTrueLayer ? (
                <button
                  type="button"
                  onClick={() => handleConnect(provider)}
                  disabled={connecting}
                  className="w-full sm:w-auto px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
                >
                  {connecting
                    ? (providerIntegration?.status === 'expired' ? 'Reconnecting...' : 'Connecting...')
                    : (providerIntegration?.status === 'expired' ? 'Reconnect bank' : 'Add bank')}
                </button>
              ) : null}`,
  `              {isBanking ? (
                <button
                  type="button"
                  onClick={() => handleConnect(provider)}
                  disabled={connecting || (isPlaid && plaidConnect.isProcessing)}
                  className="w-full sm:w-auto px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
                >
                  {isPlaid && plaidConnect.isProcessing ? (
                    <RefreshCw className="w-4 h-4 animate-spin inline-block" />
                  ) : connecting
                    ? (providerIntegration?.status === 'expired' ? 'Reconnecting...' : 'Connecting...')
                    : (providerIntegration?.status === 'expired' ? 'Reconnect bank' : 'Add bank')}
                </button>
              ) : null}`,
);

// ─── PATCH 11: Not-connected connect button ─────────────────────────
assertReplace(
  '11. Update not-connected connect button for Plaid loading + isBanking label',
  `              {connecting ? 'Connecting...' : (isTrueLayer ? 'Add bank' : 'Connect')}`,
  `              {isPlaid && plaidConnect.isProcessing ? (
                <RefreshCw className="w-4 h-4 animate-spin inline-block" />
              ) : connecting ? 'Connecting...' : (isBanking ? 'Add bank' : 'Connect')}`,
);

// Now also update the disabled prop on that button (immediately above)
assertReplace(
  '11b. Update disabled on not-connected connect button for Plaid',
  `          ) : canConnect ? (
            <button
              type="button"
              onClick={() => handleConnect(provider)}
              disabled={connecting}
              className="w-full sm:w-auto px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
            >
              {isPlaid && plaidConnect.isProcessing`,
  `          ) : canConnect ? (
            <button
              type="button"
              onClick={() => handleConnect(provider)}
              disabled={connecting || (isPlaid && plaidConnect.isProcessing)}
              className="w-full sm:w-auto px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
            >
              {isPlaid && plaidConnect.isProcessing`,
);

// ─── PATCH 12: Skip Plaid in processOAuthEvent ──────────────────────
assertReplace(
  '12. Skip Plaid provider in processOAuthEvent accounting handler',
  `        if (isMcpProvider(providerKey)) {
          return;
        }
        const shouldHandleAsAccountingIntegration = Boolean(`,
  `        if (isMcpProvider(providerKey)) {
          return;
        }
        // Plaid uses embedded Link widget, not OAuth callbacks
        if (isPlaidProvider(providerKey)) {
          return;
        }
        const shouldHandleAsAccountingIntegration = Boolean(`,
);

// ─── Write result ───────────────────────────────────────────────────
writeFileSync(FILE, content, 'utf8');

const newLines = content.split('\n').length;
const oldLines = original.split('\n').length;
console.log(`\nDone. ${oldLines} -> ${newLines} lines (+${newLines - oldLines}).`);
