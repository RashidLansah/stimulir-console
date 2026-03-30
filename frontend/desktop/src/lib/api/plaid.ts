import apiClient from './client';

export interface PlaidLinkTokenResponse {
  link_token: string;
  expiration: string;
}

export interface PlaidExchangeResponse {
  success: boolean;
  connection_id: string;
  item_id: string;
  account_count: number;
}

export interface PlaidDisconnectResponse {
  success: boolean;
}

export const plaidApi = {
  createLinkToken: async (
    businessProfileId: string,
    connectionId?: string,
  ): Promise<PlaidLinkTokenResponse> => {
    const res = await apiClient.post('/api/v1/integrations/plaid/link-token', {
      business_profile_id: businessProfileId,
      connection_id: connectionId,
    });
    return res.data;
  },

  exchangePublicToken: async (params: {
    public_token: string;
    business_profile_id: string;
    institution_id?: string;
    institution_name?: string;
    accounts?: Array<{
      id: string;
      name: string;
      type: string;
      subtype: string;
    }>;
  }): Promise<PlaidExchangeResponse> => {
    const res = await apiClient.post('/api/v1/integrations/plaid/exchange', params);
    return res.data;
  },

  disconnect: async (connectionId: string): Promise<PlaidDisconnectResponse> => {
    const res = await apiClient.post('/api/v1/integrations/plaid/disconnect', {
      connection_id: connectionId,
    });
    return res.data;
  },
};
