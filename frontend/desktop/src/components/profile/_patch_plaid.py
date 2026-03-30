#!/usr/bin/env python3
"""Apply targeted Plaid Link integration patches to BusinessProfileEditor.tsx"""
import re

FILE = '/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/src/components/profile/BusinessProfileEditor.tsx'

with open(FILE, 'r') as f:
    content = f.read()

lines = content.split('\n')

# ─────────────────────────────────────────────────────────────────────
# PATCH 1: Add imports after the integrations import block (after line 91)
# ─────────────────────────────────────────────────────────────────────
import_marker = "} from '@/lib/api/integrations';"
idx = None
for i, line in enumerate(lines):
    if line.strip() == import_marker:
        idx = i
        break

if idx is None:
    raise RuntimeError("Could not find import marker for integrations")

new_imports = [
    "import { usePlaidConnect } from '@/hooks/usePlaidConnect';",
    "import { isBankingProvider, isPlaidProvider, isTrueLayerProvider } from '@/lib/integrations/banking-providers';",
]
for j, imp in enumerate(new_imports):
    lines.insert(idx + 1 + j, imp)

# Re-join after this patch so subsequent searches work on updated content
content = '\n'.join(lines)

# ─────────────────────────────────────────────────────────────────────
# PATCH 2: Add ACCOUNTING_PROVIDER_META entry for plaid
# ─────────────────────────────────────────────────────────────────────
content = content.replace(
    "  truelayer: { blurb: 'Open banking bank feeds and consented account access' },\n};",
    "  truelayer: { blurb: 'Open banking bank feeds and consented account access' },\n  plaid: { blurb: 'Open banking via Plaid Link' },\n};",
)

# ─────────────────────────────────────────────────────────────────────
# PATCH 3: Add the Plaid hook in the component body
#   Insert right after the `const { addToast } = useToast();` line
# ─────────────────────────────────────────────────────────────────────
hook_marker = "  const { addToast } = useToast();"
hook_insertion = """
  const plaidConnect = usePlaidConnect({
    onSuccess: () => {
      void fetchIntegrationData();
      addToast('Plaid bank account connected', 'success');
    },
    onError: (error) => {
      addToast(error, 'error');
    },
  });
"""

# We need to be careful — fetchIntegrationData is defined later in the component.
# The hook needs to be placed AFTER fetchIntegrationData is defined.
# Let's instead place it right after the refs are defined, near the end of the
# hooks section. We'll place it right after the `accountingFlowKey` line block.

# Actually, usePlaidConnect references addToast internally, and the onSuccess
# callback references fetchIntegrationData. In React, the hook itself is fine
# to call early — the callback closure will capture the latest value.
# But fetchIntegrationData is a useCallback defined much later.
# Let's place it right before the processOAuthEvent useEffect instead.

# Find the processOAuthEvent effect
lines2 = content.split('\n')
process_marker_idx = None
for i, line in enumerate(lines2):
    if 'const processOAuthEvent = async (payload: OAuthEventPayload | null) => {' in line:
        process_marker_idx = i
        break

if process_marker_idx is None:
    raise RuntimeError("Could not find processOAuthEvent")

# Find the useEffect that contains processOAuthEvent — go backwards to find its `useEffect`
effect_start_idx = None
for i in range(process_marker_idx, max(process_marker_idx - 20, 0), -1):
    if 'useEffect(' in lines2[i]:
        effect_start_idx = i
        break

if effect_start_idx is None:
    raise RuntimeError("Could not find useEffect for processOAuthEvent")

# Insert plaid hook right before this useEffect
plaid_hook_lines = [
    "  // Plaid Link embedded widget flow (no OAuth redirect needed)",
    "  const plaidConnect = usePlaidConnect({",
    "    onSuccess: () => {",
    "      void fetchIntegrationData();",
    "      addToast('Plaid bank account connected', 'success');",
    "    },",
    "    onError: (error) => {",
    "      addToast(error, 'error');",
    "    },",
    "  });",
    "",
]

for j, line in enumerate(plaid_hook_lines):
    lines2.insert(effect_start_idx + j, line)

content = '\n'.join(lines2)

# ─────────────────────────────────────────────────────────────────────
# PATCH 4: Update handleConnect to bail early for Plaid
#   After `if (!profile) return;` add Plaid check
# ─────────────────────────────────────────────────────────────────────
# The handleConnect function starts with:
#   const handleConnect = async (provider: Provider) => {
#     if (!profile) return;
#
#     const isTrueLayer = provider.key === 'truelayer' ...

handle_connect_pattern = (
    "  const handleConnect = async (provider: Provider) => {\n"
    "    if (!profile) return;\n"
    "\n"
    "    const isTrueLayer = provider.key === 'truelayer'"
)

handle_connect_replacement = (
    "  const handleConnect = async (provider: Provider) => {\n"
    "    if (!profile) return;\n"
    "\n"
    "    // Plaid uses an embedded Link widget, not an OAuth redirect\n"
    "    if (isPlaidProvider(provider.key)) {\n"
    "      plaidConnect.initiate();\n"
    "      return;\n"
    "    }\n"
    "\n"
    "    const isTrueLayer = provider.key === 'truelayer'"
)

content = content.replace(handle_connect_pattern, handle_connect_replacement, 1)

# ─────────────────────────────────────────────────────────────────────
# PATCH 5: Update the "exclusive accounting provider" guard in handleConnect
#   The current guard uses `!isTrueLayer` — banking providers (TrueLayer, Plaid)
#   should all be allowed alongside an active accounting provider.
#   Replace:
#     const isTrueLayer = provider.key === 'truelayer' || (provider.source ?? 'accountingcli') === 'truelayer';
#     if (
#       !isTrueLayer &&
#   With:
#     const isTrueLayerOrBanking = isBankingProvider(provider.key) || isBankingProvider(provider.source ?? '');
#     if (
#       !isTrueLayerOrBanking &&
# ─────────────────────────────────────────────────────────────────────
content = content.replace(
    "    const isTrueLayer = provider.key === 'truelayer' || (provider.source ?? 'accountingcli') === 'truelayer';\n"
    "    if (\n"
    "      !isTrueLayer &&\n"
    "      activeExternalAccountingProvider &&",
    "    const isTrueLayerOrBanking = isBankingProvider(provider.key) || isBankingProvider(provider.source ?? '');\n"
    "    if (\n"
    "      !isTrueLayerOrBanking &&\n"
    "      activeExternalAccountingProvider &&",
    1,
)

# ─────────────────────────────────────────────────────────────────────
# PATCH 6: Update bankProviders filter to include Plaid
# ─────────────────────────────────────────────────────────────────────
content = content.replace(
    "  const bankProviders = providers.filter((provider) => {\n"
    "    const source = provider.source ?? 'accountingcli';\n"
    "    return provider.key === 'truelayer' || source === 'truelayer';\n"
    "  });",
    "  const bankProviders = providers.filter((provider) => {\n"
    "    const source = provider.source ?? 'accountingcli';\n"
    "    return isBankingProvider(provider.key) || isBankingProvider(source);\n"
    "  });",
    1,
)

# ─────────────────────────────────────────────────────────────────────
# PATCH 7: Update accountingProviders filter to also exclude Plaid
# ─────────────────────────────────────────────────────────────────────
content = content.replace(
    "  const accountingProviders = providers.filter((provider) => {\n"
    "    const source = provider.source ?? 'accountingcli';\n"
    "    return provider.key !== 'truelayer' && source === 'accountingcli';\n"
    "  });",
    "  const accountingProviders = providers.filter((provider) => {\n"
    "    const source = provider.source ?? 'accountingcli';\n"
    "    return !isBankingProvider(provider.key) && !isBankingProvider(source) && source === 'accountingcli';\n"
    "  });",
    1,
)

# ─────────────────────────────────────────────────────────────────────
# PATCH 8: Update renderFinanceProviderCard to use banking helpers
# ─────────────────────────────────────────────────────────────────────

# 8a: Replace the isTrueLayer declaration
content = content.replace(
    "    const isTrueLayer = provider.key === 'truelayer';\n"
    "    const ownershipScope =\n"
    "      provider.ownership_scope ?? (isTrueLayer ? 'business' : 'user');",
    "    const isBanking = isBankingProvider(provider.key) || isBankingProvider(provider.source ?? '');\n"
    "    const isTrueLayer = isTrueLayerProvider(provider.key);\n"
    "    const isPlaid = isPlaidProvider(provider.key);\n"
    "    const ownershipScope =\n"
    "      provider.ownership_scope ?? (isBanking ? 'business' : 'user');",
    1,
)

# 8b: ledgerLocksProvider should not lock any banking provider
content = content.replace(
    "    const ledgerLocksProvider = ledgerConnected && !isTrueLayer;\n"
    "    const lockedByActiveAccountingProvider =\n"
    "      !isTrueLayer &&",
    "    const ledgerLocksProvider = ledgerConnected && !isBanking;\n"
    "    const lockedByActiveAccountingProvider =\n"
    "      !isBanking &&",
    1,
)

# 8c: canConnect should allow multiple connections for all banking providers
content = content.replace(
    "    const canConnect = Boolean(\n"
    "      providerEnabled &&\n"
    "      !ledgerLocksProvider &&\n"
    "      !lockedByActiveAccountingProvider &&\n"
    "      (isTrueLayer || !providerIntegration)\n"
    "    );",
    "    const canConnect = Boolean(\n"
    "      providerEnabled &&\n"
    "      !ledgerLocksProvider &&\n"
    "      !lockedByActiveAccountingProvider &&\n"
    "      (isBanking || !providerIntegration)\n"
    "    );",
    1,
)

# 8d: showRenewConsent is TrueLayer-only (keep isTrueLayer) — already correct

# 8e: connection count badge — show for all banking providers
content = content.replace(
    "              {isTrueLayer && visibleProviderIntegrationCount > 0 ? (\n"
    "                <span className=\"rounded-md border border-border bg-secondary/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground\">\n"
    "                  {visibleProviderIntegrationCount} connection{visibleProviderIntegrationCount === 1 ? '' : 's'}\n"
    "                </span>\n"
    "              ) : null}",
    "              {isBanking && visibleProviderIntegrationCount > 0 ? (\n"
    "                <span className=\"rounded-md border border-border bg-secondary/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground\">\n"
    "                  {visibleProviderIntegrationCount} connection{visibleProviderIntegrationCount === 1 ? '' : 's'}\n"
    "                </span>\n"
    "              ) : null}",
    1,
)

# 8f: multiple connection rows — show for all banking providers
content = content.replace(
    "            {isTrueLayer && visibleProviderIntegrationCount > 1 ? (\n",
    "            {isBanking && visibleProviderIntegrationCount > 1 ? (\n",
    1,
)

# 8g: sync schedule — only show for TrueLayer (keep isTrueLayer)
# Already correct: `{isCurrent && isTrueLayer ? (`

# 8h: "Add bank" button for connected state — show for all banking providers
content = content.replace(
    "              {isTrueLayer ? (\n"
    "                <button\n"
    "                  type=\"button\"\n"
    "                  onClick={() => handleConnect(provider)}\n"
    "                  disabled={connecting}\n"
    "                  className=\"w-full sm:w-auto px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50\"\n"
    "                >\n"
    "                  {connecting\n"
    "                    ? (providerIntegration?.status === 'expired' ? 'Reconnecting...' : 'Connecting...')\n"
    "                    : (providerIntegration?.status === 'expired' ? 'Reconnect bank' : 'Add bank')}\n"
    "                </button>\n"
    "              ) : null}",
    "              {isBanking ? (\n"
    "                <button\n"
    "                  type=\"button\"\n"
    "                  onClick={() => handleConnect(provider)}\n"
    "                  disabled={connecting || (isPlaid && plaidConnect.isProcessing)}\n"
    "                  className=\"w-full sm:w-auto px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50\"\n"
    "                >\n"
    "                  {isPlaid && plaidConnect.isProcessing ? (\n"
    "                    <RefreshCw className=\"w-4 h-4 animate-spin inline-block\" />\n"
    "                  ) : connecting\n"
    "                    ? (providerIntegration?.status === 'expired' ? 'Reconnecting...' : 'Connecting...')\n"
    "                    : (providerIntegration?.status === 'expired' ? 'Reconnect bank' : 'Add bank')}\n"
    "                </button>\n"
    "              ) : null}",
    1,
)

# 8i: Not-connected connect button — add Plaid processing state
content = content.replace(
    "              {connecting ? 'Connecting...' : (isTrueLayer ? 'Add bank' : 'Connect')}",
    "              {isPlaid && plaidConnect.isProcessing ? (\n"
    "                <RefreshCw className=\"w-4 h-4 animate-spin inline-block\" />\n"
    "              ) : connecting ? 'Connecting...' : (isBanking ? 'Add bank' : 'Connect')}",
    1,
)

# ─────────────────────────────────────────────────────────────────────
# PATCH 9: Skip Plaid in the OAuth callback event handler
#   In processOAuthEvent, after the `isMcpProvider` check, add a Plaid skip
# ─────────────────────────────────────────────────────────────────────
content = content.replace(
    "        if (isMcpProvider(providerKey)) {\n"
    "          return;\n"
    "        }\n"
    "        const shouldHandleAsAccountingIntegration = Boolean(",
    "        if (isMcpProvider(providerKey)) {\n"
    "          return;\n"
    "        }\n"
    "        // Plaid uses embedded Link widget, not OAuth callbacks\n"
    "        if (isPlaidProvider(providerKey)) {\n"
    "          return;\n"
    "        }\n"
    "        const shouldHandleAsAccountingIntegration = Boolean(",
    1,
)

# ─────────────────────────────────────────────────────────────────────
# PATCH 10: Update the activeExternalAccountingProvider to use isBankingProvider
# ─────────────────────────────────────────────────────────────────────
content = content.replace(
    "          provider.ownership_scope ?? (provider.key === 'truelayer' ? 'business' : 'user');",
    "          provider.ownership_scope ?? (isBankingProvider(provider.key) ? 'business' : 'user');",
    1,
)

# ─────────────────────────────────────────────────────────────────────
# PATCH 11: Update the connect button for not-yet-connected state to
# handle Plaid processing state
# ─────────────────────────────────────────────────────────────────────
# The not-connected connect button at ~line 3890:
#   onClick={() => handleConnect(provider)}
#   disabled={connecting}
# Update disabled to also account for Plaid processing
content = content.replace(
    "          ) : canConnect ? (\n"
    "            <button\n"
    "              type=\"button\"\n"
    "              onClick={() => handleConnect(provider)}\n"
    "              disabled={connecting}\n"
    "              className=\"w-full sm:w-auto px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50\"\n"
    "            >\n"
    "              {isPlaid && plaidConnect.isProcessing ? (\n"
    "                <RefreshCw className=\"w-4 h-4 animate-spin inline-block\" />\n"
    "              ) : connecting ? 'Connecting...' : (isBanking ? 'Add bank' : 'Connect')}",
    "          ) : canConnect ? (\n"
    "            <button\n"
    "              type=\"button\"\n"
    "              onClick={() => handleConnect(provider)}\n"
    "              disabled={connecting || (isPlaid && plaidConnect.isProcessing)}\n"
    "              className=\"w-full sm:w-auto px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50\"\n"
    "            >\n"
    "              {isPlaid && plaidConnect.isProcessing ? (\n"
    "                <RefreshCw className=\"w-4 h-4 animate-spin inline-block\" />\n"
    "              ) : connecting ? 'Connecting...' : (isBanking ? 'Add bank' : 'Connect')}",
    1,
)

with open(FILE, 'w') as f:
    f.write(content)

print("All patches applied successfully.")
