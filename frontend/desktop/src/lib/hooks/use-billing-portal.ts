import { useCallback, useState } from 'react';
import { AxiosError } from 'axios';

import apiClient from '@/lib/api/client';
import { useToast } from '@/components/ui/toaster';

interface BillingPortalResponse {
  customer_id: string;
  url: string;
}

interface BillingPortalRequest {
  business_profile_id?: string;
  return_url?: string;
}

interface UseBillingPortalResult {
  openPortal: () => Promise<void>;
  opening: boolean;
}

/**
 * Extract a human-readable error message from an axios/unknown error.
 * Falls back through: response.data.detail (FastAPI), response.data.error.message,
 * response.data.message, error.message, and finally a generic fallback.
 */
function extractApiErrorMessage(err: unknown): string {
  if (err && typeof err === 'object' && 'isAxiosError' in err) {
    const axiosErr = err as AxiosError<unknown>;
    const data = axiosErr.response?.data as
      | { detail?: unknown; error?: { message?: unknown }; message?: unknown }
      | undefined;
    if (data) {
      if (typeof data.detail === 'string' && data.detail.trim().length > 0) {
        return data.detail;
      }
      if (data.error && typeof data.error.message === 'string' && data.error.message.trim().length > 0) {
        return data.error.message;
      }
      if (typeof data.message === 'string' && data.message.trim().length > 0) {
        return data.message;
      }
    }
    if (typeof axiosErr.message === 'string' && axiosErr.message.trim().length > 0) {
      return axiosErr.message;
    }
  }
  if (err instanceof Error && err.message.trim().length > 0) {
    return err.message;
  }
  return 'Unable to reach the billing portal. Please try again.';
}

/**
 * Opens the Autumn-hosted customer billing portal in a new tab.
 *
 * Returns `{ openPortal, opening }`. While `opening` is true the trigger
 * should be disabled. Errors are surfaced via the project toaster — the
 * caller does not need to handle the rejection itself.
 */
export function useBillingPortal(businessProfileId?: string): UseBillingPortalResult {
  const [opening, setOpening] = useState(false);
  const { addToast } = useToast();

  const openPortal = useCallback(async () => {
    setOpening(true);
    try {
      const payload: BillingPortalRequest = {
        business_profile_id: businessProfileId,
        return_url: typeof window !== 'undefined' ? window.location.href : undefined,
      };
      const { data } = await apiClient.post<BillingPortalResponse>('/api/v1/billing/portal', payload);
      if (!data || typeof data.url !== 'string' || data.url.length === 0) {
        throw new Error('Billing portal URL was missing from the response.');
      }
      if (typeof window !== 'undefined' && typeof window.open === 'function') {
        window.open(data.url, '_blank', 'noopener,noreferrer');
      }
    } catch (err) {
      addToast(`Could not open billing portal: ${extractApiErrorMessage(err)}`, 'error', 5000);
    } finally {
      setOpening(false);
    }
  }, [businessProfileId, addToast]);

  return { openPortal, opening };
}
