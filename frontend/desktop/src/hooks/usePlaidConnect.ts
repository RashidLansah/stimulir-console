import { useState, useCallback, useEffect, useRef } from 'react';
import { plaidApi } from '@/lib/api/plaid';
import { useBusiness } from '@/lib/business-context';
import { useToast } from '@/components/ui/toaster';

interface UsePlaidConnectOptions {
  onSuccess?: (connectionId: string) => void;
  onError?: (error: string) => void;
  connectionId?: string;
}

interface PlaidInstitution {
  institution_id?: string;
  name?: string;
}

interface PlaidAccount {
  id: string;
  name: string;
  type: string;
  subtype?: string | null;
}

interface PlaidSuccessMetadata {
  institution?: PlaidInstitution;
  accounts?: PlaidAccount[];
}

interface PlaidExitError {
  display_message?: string | null;
  error_message?: string | null;
}

interface PlaidHandler {
  open: () => void;
  destroy?: () => void;
  exit?: (options?: { force?: boolean }, callback?: () => void) => void;
}

interface PlaidCreateConfig {
  token: string;
  onSuccess: (publicToken: string, metadata: PlaidSuccessMetadata) => void;
  onExit: (error: PlaidExitError | null, metadata: unknown) => void;
  onLoad?: () => void;
}

interface PlaidGlobal {
  create: (config: PlaidCreateConfig) => PlaidHandler;
}

declare global {
  interface Window {
    Plaid?: PlaidGlobal;
  }
}

const PLAID_SCRIPT_ID = 'plaid-link-script';
const PLAID_SCRIPT_SRC = 'https://cdn.plaid.com/link/v2/stable/link-initialize.js';

let plaidScriptPromise: Promise<void> | null = null;

function loadPlaidScript(): Promise<void> {
  if (typeof window === 'undefined') {
    return Promise.reject(new Error('Plaid Link is only available in the browser.'));
  }
  if (window.Plaid?.create) {
    return Promise.resolve();
  }
  if (plaidScriptPromise) {
    return plaidScriptPromise;
  }

  plaidScriptPromise = new Promise<void>((resolve, reject) => {
    const existing = document.getElementById(PLAID_SCRIPT_ID) as HTMLScriptElement | null;
    if (existing) {
      existing.addEventListener('load', () => resolve(), { once: true });
      existing.addEventListener('error', () => reject(new Error('Failed to load Plaid Link')), {
        once: true,
      });
      return;
    }

    const script = document.createElement('script');
    script.id = PLAID_SCRIPT_ID;
    script.src = PLAID_SCRIPT_SRC;
    script.async = true;
    script.onload = () => resolve();
    script.onerror = () => reject(new Error('Failed to load Plaid Link'));
    document.head.appendChild(script);
  }).catch((error) => {
    plaidScriptPromise = null;
    throw error;
  });

  return plaidScriptPromise;
}

export function usePlaidConnect(options?: UsePlaidConnectOptions) {
  const { activeProfile } = useBusiness();
  const { addToast } = useToast();
  const [linkToken, setLinkToken] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [exchanging, setExchanging] = useState(false);
  const [ready, setReady] = useState(false);

  const optionsRef = useRef(options);
  const handlerRef = useRef<PlaidHandler | null>(null);
  const hasAutoOpened = useRef(false);
  optionsRef.current = options;

  const open = useCallback(() => {
    if (!handlerRef.current || !ready) return;
    handlerRef.current.open();
  }, [ready]);

  const initiate = useCallback(async () => {
    if (!activeProfile?.id) {
      addToast('Please select a business profile first', 'warning');
      return;
    }
    setLoading(true);
    setReady(false);
    try {
      const { link_token } = await plaidApi.createLinkToken(
        activeProfile.id,
        optionsRef.current?.connectionId,
      );
      setLinkToken(link_token);
    } catch (err: any) {
      const msg = err.response?.data?.detail || 'Failed to initialize Plaid';
      addToast(msg, 'error');
      optionsRef.current?.onError?.(msg);
    } finally {
      setLoading(false);
    }
  }, [activeProfile?.id, addToast]);

  const onSuccess = useCallback(
    async (publicToken: string, metadata: PlaidSuccessMetadata) => {
      if (!activeProfile?.id) return;
      setExchanging(true);
      try {
        const result = await plaidApi.exchangePublicToken({
          public_token: publicToken,
          business_profile_id: activeProfile.id,
          institution_id: metadata.institution?.institution_id,
          institution_name: metadata.institution?.name,
          accounts: metadata.accounts?.map((account) => ({
            id: account.id,
            name: account.name,
            type: account.type,
            subtype: account.subtype || '',
          })),
        });
        addToast(
          `Connected ${result.account_count} account${result.account_count !== 1 ? 's' : ''} via Plaid`,
          'success',
        );
        optionsRef.current?.onSuccess?.(result.connection_id);
      } catch (err: any) {
        const msg = err.response?.data?.detail || 'Failed to complete Plaid connection';
        addToast(msg, 'error');
        optionsRef.current?.onError?.(msg);
      } finally {
        setExchanging(false);
        setReady(false);
        setLinkToken(null);
        handlerRef.current?.destroy?.();
        handlerRef.current = null;
      }
    },
    [activeProfile?.id, addToast],
  );

  const onExit = useCallback(
    (error: PlaidExitError | null) => {
      setLinkToken(null);
      setReady(false);
      handlerRef.current?.destroy?.();
      handlerRef.current = null;
      if (error) {
        addToast(
          `Plaid: ${error.display_message || error.error_message || 'Connection cancelled'}`,
          'info',
        );
      }
    },
    [addToast],
  );

  useEffect(() => {
    let cancelled = false;

    if (!linkToken) {
      setReady(false);
      hasAutoOpened.current = false;
      handlerRef.current?.destroy?.();
      handlerRef.current = null;
      return;
    }

    setReady(false);
    handlerRef.current?.destroy?.();
    handlerRef.current = null;

    void loadPlaidScript()
      .then(() => {
        if (cancelled) return;
        if (!window.Plaid?.create) {
          throw new Error('Plaid Link is unavailable');
        }
        handlerRef.current = window.Plaid.create({
          token: linkToken,
          onSuccess,
          onExit: (error) => onExit(error),
          onLoad: () => {
            if (!cancelled) {
              setReady(true);
            }
          },
        });
      })
      .catch((error) => {
        if (cancelled) return;
        const msg = error instanceof Error ? error.message : 'Failed to load Plaid Link';
        setReady(false);
        setLinkToken(null);
        addToast(msg, 'error');
        optionsRef.current?.onError?.(msg);
      });

    return () => {
      cancelled = true;
    };
  }, [linkToken, onExit, onSuccess, addToast]);

  useEffect(() => {
    if (ready && linkToken && !hasAutoOpened.current) {
      hasAutoOpened.current = true;
      open();
    }
    if (!linkToken) {
      hasAutoOpened.current = false;
    }
  }, [ready, linkToken, open]);

  return {
    initiate,
    open,
    ready: ready && !!linkToken,
    loading,
    exchanging,
    isProcessing: loading || exchanging,
  };
}
