import { useState, useCallback, useEffect, useRef } from 'react';
import { usePlaidLink, type PlaidLinkOnSuccess, type PlaidLinkOnExit } from 'react-plaid-link';
import { plaidApi } from '@/lib/api/plaid';
import { useBusiness } from '@/lib/business-context';
import { useToast } from '@/components/ui/toaster';

interface UsePlaidConnectOptions {
  /** Called after a successful exchange with the backend. */
  onSuccess?: (connectionId: string) => void;
  /** Called when any step of the flow fails. */
  onError?: (error: string) => void;
  /** Pass an existing connection ID to trigger Plaid Link in update/re-auth mode. */
  connectionId?: string;
}

/**
 * Hook that encapsulates the full Plaid Link flow:
 *
 * 1. `initiate()` - Creates a link_token from the backend
 * 2. Plaid Link widget opens automatically when the token is ready
 * 3. On success, exchanges the public_token for an access_token via the backend
 * 4. Fires `onSuccess` / `onError` callbacks
 */
export function usePlaidConnect(options?: UsePlaidConnectOptions) {
  const { activeProfile } = useBusiness();
  const { addToast } = useToast();
  const [linkToken, setLinkToken] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [exchanging, setExchanging] = useState(false);

  // Stabilize option callbacks to avoid re-creating Plaid Link config on every render.
  const optionsRef = useRef(options);
  optionsRef.current = options;

  const initiate = useCallback(async () => {
    if (!activeProfile?.id) {
      addToast('Please select a business profile first', 'warning');
      return;
    }
    setLoading(true);
    try {
      const { link_token } = await plaidApi.createLinkToken(
        activeProfile.id,
        optionsRef.current?.connectionId,
      );
      setLinkToken(link_token);
    } catch (err: any) {
      const msg =
        err.response?.data?.detail || 'Failed to initialize Plaid';
      addToast(msg, 'error');
      optionsRef.current?.onError?.(msg);
    } finally {
      setLoading(false);
    }
  }, [activeProfile?.id, addToast]);

  const onSuccess: PlaidLinkOnSuccess = useCallback(
    async (publicToken, metadata) => {
      if (!activeProfile?.id) return;
      setExchanging(true);
      try {
        const result = await plaidApi.exchangePublicToken({
          public_token: publicToken,
          business_profile_id: activeProfile.id,
          institution_id: metadata.institution?.institution_id,
          institution_name: metadata.institution?.name,
          accounts: metadata.accounts?.map((a) => ({
            id: a.id,
            name: a.name,
            type: a.type,
            subtype: a.subtype || '',
          })),
        });
        addToast(
          `Connected ${result.account_count} account${result.account_count !== 1 ? 's' : ''} via Plaid`,
          'success',
        );
        optionsRef.current?.onSuccess?.(result.connection_id);
      } catch (err: any) {
        const msg =
          err.response?.data?.detail || 'Failed to complete Plaid connection';
        addToast(msg, 'error');
        optionsRef.current?.onError?.(msg);
      } finally {
        setExchanging(false);
        setLinkToken(null);
      }
    },
    [activeProfile?.id, addToast],
  );

  const onExit: PlaidLinkOnExit = useCallback(
    (error, _metadata) => {
      setLinkToken(null);
      if (error) {
        addToast(
          `Plaid: ${error.display_message || error.error_message || 'Connection cancelled'}`,
          'info',
        );
      }
    },
    [addToast],
  );

  const { open, ready } = usePlaidLink({
    token: linkToken,
    onSuccess,
    onExit,
  });

  // Auto-open the Plaid Link widget as soon as the token is ready.
  const hasAutoOpened = useRef(false);
  useEffect(() => {
    if (ready && linkToken && !hasAutoOpened.current) {
      hasAutoOpened.current = true;
      open();
    }
    // Reset the auto-open guard when the link token is cleared (flow ended).
    if (!linkToken) {
      hasAutoOpened.current = false;
    }
  }, [ready, linkToken, open]);

  return {
    /** Call this to start the Plaid Link flow (fetches link_token, then auto-opens widget). */
    initiate,
    /** Manually open the Plaid Link widget (only works when `ready` is true). */
    open,
    /** Whether the Plaid Link widget is ready to open (link_token loaded + SDK ready). */
    ready: ready && !!linkToken,
    /** Whether the link_token is being fetched from the backend. */
    loading,
    /** Whether the public_token exchange is in progress. */
    exchanging,
    /** Convenience: true when any async operation is in flight. */
    isProcessing: loading || exchanging,
  };
}
