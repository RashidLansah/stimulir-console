import apiClient from './client';
import { capabilitiesApi, type CapabilityScope } from '@/lib/api/capabilities';
import { toCapabilityOpsDomain } from '@/lib/capabilities/scope';

function buildIntegrationScope(params: {
  businessProfileId?: string | null;
  opsDomain?: string | null;
}): CapabilityScope {
  return {
    businessProfileId: params.businessProfileId || undefined,
    opsDomain: toCapabilityOpsDomain(params.opsDomain),
    mode: 'govern',
    modeContext: 'workspace',
  };
}

export async function connectIntegrationViaCapability(params: {
  provider: string;
  businessProfileId: string;
  redirectUri?: string;
  opsDomain?: string | null;
}): Promise<{ provider?: string; authUrl?: string; connectionId?: string }> {
  const response = await capabilitiesApi.execute({
    key: 'connect_integration',
    scope: buildIntegrationScope(params),
    args: {
      provider: params.provider,
      redirectUri: params.redirectUri,
    },
    confirmed: true,
  });
  return (response.result.data || {}) as { provider?: string; authUrl?: string; connectionId?: string };
}

export async function disconnectIntegrationViaCapability(params: {
  businessProfileId: string;
  opsDomain?: string | null;
  provider?: string;
  integrationId?: string;
}): Promise<Record<string, unknown>> {
  const response = await capabilitiesApi.execute({
    key: 'disconnect_integration',
    scope: buildIntegrationScope(params),
    args: {
      provider: params.provider,
      integrationId: params.integrationId,
    },
    confirmed: true,
  });
  return (response.result.data?.connection || {}) as Record<string, unknown>;
}

export async function resyncIntegrationViaCapability(params: {
  businessProfileId: string;
  integrationId: string;
  opsDomain?: string | null;
  month?: string;
  syncTypes?: string[];
}): Promise<Record<string, unknown>> {
  const requestBody = {
    month: params.month,
    sync_types: params.syncTypes,
  };

  try {
    const response = await apiClient.post(
      `/api/v1/integrations/${params.integrationId}/resync`,
      requestBody,
    );
    return (response.data || {}) as Record<string, unknown>;
  } catch (error: any) {
    const status = Number(error?.response?.status || 0);
    // Fall back to the capability route for older environments or if the
    // direct endpoint is temporarily unavailable behind a mismatched deploy.
    if (status && ![404, 405, 501].includes(status)) {
      throw error;
    }
  }

  const response = await capabilitiesApi.execute({
    key: 'resync_integration',
    scope: buildIntegrationScope(params),
    args: {
      integrationId: params.integrationId,
      month: params.month,
      syncTypes: params.syncTypes,
    },
    confirmed: true,
  });
  return (response.result.data?.result || {}) as Record<string, unknown>;
}

export async function updateIntegrationSettingsViaCapability(params: {
  businessProfileId: string;
  integrationId: string;
  opsDomain?: string | null;
  syncFrequency?: string;
}): Promise<Record<string, unknown>> {
  const response = await capabilitiesApi.execute({
    key: 'update_integration_settings',
    scope: buildIntegrationScope(params),
    args: {
      integrationId: params.integrationId,
      syncFrequency: params.syncFrequency,
    },
    confirmed: true,
  });
  return (response.result.data?.connection || {}) as Record<string, unknown>;
}

export async function renewIntegrationConsentViaCapability(params: {
  businessProfileId: string;
  integrationId: string;
  opsDomain?: string | null;
  redirectUri?: string;
  consentConfirmed?: boolean;
}): Promise<{ status?: string; connectionId?: string; authUrl?: string }> {
  const response = await capabilitiesApi.execute({
    key: 'renew_integration_consent',
    scope: buildIntegrationScope(params),
    args: {
      integrationId: params.integrationId,
      redirectUri: params.redirectUri,
      consentConfirmed: params.consentConfirmed ?? true,
    },
    confirmed: true,
  });
  return (response.result.data || {}) as { status?: string; connectionId?: string; authUrl?: string };
}

export async function connectMailOAuthViaCapability(params: {
  provider: 'gmail' | 'outlook';
  businessProfileId: string;
  referrerUrl?: string;
  opsDomain?: string | null;
}): Promise<{ provider?: string; authUrl?: string }> {
  const response = await capabilitiesApi.execute({
    key: 'connect_mail_oauth',
    scope: buildIntegrationScope(params),
    args: {
      provider: params.provider,
      referrerUrl: params.referrerUrl,
    },
    confirmed: true,
  });
  return (response.result.data || {}) as { provider?: string; authUrl?: string };
}

export async function disconnectMailOAuthViaCapability(params: {
  provider: 'gmail' | 'outlook';
  businessProfileId: string;
  opsDomain?: string | null;
}): Promise<Record<string, unknown>> {
  const response = await capabilitiesApi.execute({
    key: 'disconnect_mail_oauth',
    scope: buildIntegrationScope(params),
    args: {
      provider: params.provider,
    },
    confirmed: true,
  });
  return (response.result.data?.result || {}) as Record<string, unknown>;
}

export async function listIntegrationsViaCapability(params: {
  businessProfileId?: string | null;
  opsDomain?: string | null;
  scope?: 'mine' | 'business';
}): Promise<Record<string, unknown>[]> {
  const response = await capabilitiesApi.execute({
    key: 'list_integrations',
    scope: buildIntegrationScope(params),
    args: {
      scope: params.scope || 'mine',
    },
    confirmed: true,
  });
  return Array.isArray(response.result.data?.integrations) ? response.result.data?.integrations as Record<string, unknown>[] : [];
}

export async function listFinanceOAuthConnectionsViaCapability(params: {
  businessProfileId: string;
  opsDomain?: string | null;
  provider?: 'attio' | 'stripe';
}): Promise<Record<string, unknown>[]> {
  const response = await capabilitiesApi.execute({
    key: 'list_finance_oauth_connections',
    scope: buildIntegrationScope(params),
    args: {
      provider: params.provider,
    },
    confirmed: true,
  });
  return Array.isArray(response.result.data?.connections) ? response.result.data?.connections as Record<string, unknown>[] : [];
}

export async function getMailOAuthStatusViaCapability(params: {
  provider: 'gmail' | 'outlook';
  businessProfileId: string;
  opsDomain?: string | null;
}): Promise<Record<string, unknown>> {
  const response = await capabilitiesApi.execute({
    key: 'get_mail_oauth_status',
    scope: buildIntegrationScope(params),
    args: {
      provider: params.provider,
    },
    confirmed: true,
  });
  return (response.result.data?.status || {}) as Record<string, unknown>;
}
