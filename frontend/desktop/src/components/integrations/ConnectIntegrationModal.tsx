import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { X, ExternalLink, CheckCircle2, Loader2, AlertCircle } from 'lucide-react';
import apiClient from '@/lib/api/client';
import { useToast } from '@/components/ui/toaster';
import { useAppDialog } from '@/components/ui/app-dialog';
import { cn } from '@/lib/utils';
import { Provider, ConnectResponse } from '@/lib/types/integration';
import {
  isFreshOAuthEvent,
  markOAuthEventHandled,
  OAUTH_EVENT_KEY,
  readLastHandledOAuthEventId,
  readOAuthEvent,
  readLatestOAuthEvent,
  type OAuthEventPayload,
} from '@/lib/integrations/oauth-events';

interface ConnectIntegrationModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSuccess: () => void;
  providers: Provider[];
  businessProfileId: string;
}

type Step = 'select' | 'connecting' | 'callback' | 'success' | 'error';

type PersistedModalFlow = {
  selected_provider_key?: string | null;
  step?: Step;
  connection_id?: string | null;
  pending_id?: string | null;
  error?: string | null;
  updated_at?: string;
};

function modalFlowKey(businessProfileId: string): string {
  return `stimulir:connect_integration_modal:v1:${businessProfileId}`;
}

function nowIso(): string {
  return new Date().toISOString();
}

function makePendingId(): string {
  try {
    return crypto.randomUUID();
  } catch {
    return `pending-${Date.now()}-${Math.random().toString(16).slice(2)}`;
  }
}

export function ConnectIntegrationModal({
  isOpen,
  onClose,
  onSuccess,
  providers,
  businessProfileId
}: ConnectIntegrationModalProps) {
  const [selectedProvider, setSelectedProvider] = useState<Provider | null>(null);
  const [step, setStep] = useState<Step>('select');
  const [error, setError] = useState<string | null>(null);
  const [connectionId, setConnectionId] = useState<string | null>(null);
  const [pendingId, setPendingId] = useState<string | null>(null);
  const { addToast } = useToast();
  const { confirm } = useAppDialog();
  const popupRef = useRef<Window | null>(null);
  const popupCheckRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const processedEventIdsRef = useRef<Set<string>>(new Set());
  const flowStorageKey = useMemo(() => modalFlowKey(businessProfileId), [businessProfileId]);

  const availableProviders = providers.filter(p => p.available);

  const clearPopupWatcher = useCallback(() => {
    if (popupCheckRef.current) {
      clearInterval(popupCheckRef.current);
      popupCheckRef.current = null;
    }
  }, []);

  const clearPersistedFlow = useCallback(() => {
    try {
      localStorage.removeItem(flowStorageKey);
    } catch {
      // ignore
    }
  }, [flowStorageKey]);

  const persistFlow = useCallback((next: PersistedModalFlow) => {
    try {
      localStorage.setItem(flowStorageKey, JSON.stringify(next));
    } catch {
      // ignore
    }
  }, [flowStorageKey]);

  const finalizeConnection = useCallback(
    async (providerKey: string, connId: string) => {
      await apiClient.post('/api/v1/integrations/callback', null, {
        params: {
          provider: providerKey,
          connection_id: connId,
          business_profile_id: businessProfileId,
        },
      });
    },
    [businessProfileId]
  );

  const resetModal = useCallback(() => {
    clearPopupWatcher();
    popupRef.current = null;
    setSelectedProvider(null);
    setStep('select');
    setError(null);
    setConnectionId(null);
    setPendingId(null);
    clearPersistedFlow();
    processedEventIdsRef.current.clear();
  }, [clearPersistedFlow, clearPopupWatcher]);

  const handleOAuthSuccess = useCallback(async (
    providerKey: string,
    connId: string,
    options?: { skipFinalize?: boolean }
  ) => {
    if (!options?.skipFinalize) {
      try {
        await finalizeConnection(providerKey, connId);
      } catch (err: any) {
        const detail = err?.response?.data?.detail || 'Connected, but verification is still processing.';
        addToast(String(detail), 'warning');
      }
    }

    setStep('success');
    setError(null);
    clearPopupWatcher();
    clearPersistedFlow();

    setTimeout(() => {
      onSuccess();
      resetModal();
    }, 2000);
  }, [addToast, clearPersistedFlow, clearPopupWatcher, finalizeConnection, onSuccess, resetModal]);

  const handleOAuthError = useCallback((errorMessage: string) => {
    setError(errorMessage || 'OAuth authorization failed. Please try again.');
    setStep('error');
    clearPopupWatcher();
  }, [clearPopupWatcher]);

  const handlePopupClosed = useCallback(async (providerKey: string, connId: string) => {
    try {
      await finalizeConnection(providerKey, connId);
      await handleOAuthSuccess(providerKey, connId, { skipFinalize: true });
    } catch {
      setError('Connection window was closed before completion. Please try again.');
      setStep('error');
    }
  }, [finalizeConnection, handleOAuthSuccess]);

  const processOAuthEvent = useCallback(async (payload: OAuthEventPayload | null) => {
    if (!payload || !isFreshOAuthEvent(payload)) return;
    if (payload.event_id && readLastHandledOAuthEventId() === payload.event_id) return;

    const eventId = payload.event_id || `${payload.type}:${payload.connection_id || ''}:${payload.provider || ''}:${payload.error || ''}`;
    if (processedEventIdsRef.current.has(eventId)) return;
    processedEventIdsRef.current.add(eventId);

    const source = String(payload.source || '').trim();
    if (source && source !== 'connect_integration_modal') return;

    const profileId = String(payload.business_profile_id || '').trim();
    if (profileId && profileId !== businessProfileId) return;
    markOAuthEventHandled(payload.event_id);

    const providerKey = String(payload.provider || selectedProvider?.key || '').trim();
    const connId = String(payload.connection_id || connectionId || '').trim();

    if (payload.type === 'OAUTH_SUCCESS') {
      if (!providerKey || !connId) return;
      await handleOAuthSuccess(providerKey, connId);
      return;
    }

    if (payload.type === 'OAUTH_ERROR') {
      handleOAuthError(String(payload.error || 'OAuth authorization failed.'));
    }
  }, [businessProfileId, connectionId, handleOAuthError, handleOAuthSuccess, selectedProvider?.key]);

  useEffect(() => {
    if (!isOpen) return;

    try {
      const raw = localStorage.getItem(flowStorageKey);
      const parsed = raw ? (JSON.parse(raw) as PersistedModalFlow) : null;
      if (parsed?.updated_at) {
        const ts = Date.parse(parsed.updated_at);
        if (Number.isFinite(ts) && Date.now() - ts <= 15 * 60 * 1000) {
          const provider = availableProviders.find((p) => p.key === parsed.selected_provider_key) || null;
          setSelectedProvider(provider);
          setStep(parsed.step || 'select');
          setConnectionId(parsed.connection_id || null);
          setPendingId(parsed.pending_id || null);
          setError(parsed.error || null);
        }
      }
    } catch {
      // ignore
    }

    void processOAuthEvent(readLatestOAuthEvent());
  }, [availableProviders, flowStorageKey, isOpen, processOAuthEvent]);

  useEffect(() => {
    if (!isOpen) return;
    persistFlow({
      selected_provider_key: selectedProvider?.key || null,
      step,
      connection_id: connectionId,
      pending_id: pendingId,
      error,
      updated_at: nowIso(),
    });
  }, [connectionId, error, isOpen, pendingId, persistFlow, selectedProvider?.key, step]);

  useEffect(() => {
    if (!isOpen) return;

    const onMessage = (event: MessageEvent) => {
      if (event.origin !== window.location.origin) return;
      const data = event.data || {};
      const type = String(data.type || '').trim() as OAuthEventPayload['type'];
      if (type !== 'OAUTH_SUCCESS' && type !== 'OAUTH_ERROR') return;
      const payload: OAuthEventPayload = {
        type,
        event_id: String(data.event_id || `msg-${Date.now()}-${Math.random()}`),
        emitted_at: nowIso(),
        source: data.source,
        provider: data.provider,
        connection_id: data.connectionId || data.connection_id,
        business_profile_id: data.businessProfileId || data.business_profile_id,
        return_to: data.returnTo || data.return_to,
        pending_id: data.pendingId || data.pending_id,
        error: data.error,
      };
      void processOAuthEvent(payload);
    };

    const onStorage = (event: StorageEvent) => {
      if (event.key !== OAUTH_EVENT_KEY) return;
      const payload = readOAuthEvent(event.newValue);
      void processOAuthEvent(payload);
    };

    window.addEventListener('message', onMessage);
    window.addEventListener('storage', onStorage);
    return () => {
      window.removeEventListener('message', onMessage);
      window.removeEventListener('storage', onStorage);
    };
  }, [isOpen, processOAuthEvent]);

  useEffect(() => {
    if (isOpen) return;
    clearPopupWatcher();
    popupRef.current = null;
  }, [clearPopupWatcher, isOpen]);

  const handleProviderSelect = (provider: Provider) => {
    setSelectedProvider(provider);
  };

  const handleConnect = async () => {
    if (!selectedProvider) return;

    setStep('connecting');
    setError(null);

    try {
      const nextPendingId = makePendingId();
      setPendingId(nextPendingId);
      const returnTo = `${window.location.pathname}${window.location.search}${window.location.hash}`;
      const callbackParams = new URLSearchParams({
        source: 'connect_integration_modal',
        business_profile_id: businessProfileId,
        provider: selectedProvider.key,
        return_to: returnTo,
        pending_id: nextPendingId,
      });
      const redirectUri = `${window.location.origin}/integrations/callback?${callbackParams.toString()}`;

      // Get auth URL from backend
      const response = await apiClient.post<ConnectResponse>('/api/v1/integrations/connect', {
        provider: selectedProvider.key,
        business_profile_id: businessProfileId,
        redirect_uri: redirectUri,
      });

      const { auth_url, connection_id } = response.data;
      setConnectionId(connection_id);

      // Open OAuth popup
      const width = 600;
      const height = 700;
      const left = window.screenX + (window.outerWidth - width) / 2;
      const top = window.screenY + (window.outerHeight - height) / 2;

      const popup = window.open(
        auth_url,
        'Connect Integration',
        `width=${width},height=${height},left=${left},top=${top},toolbar=no,menubar=no`
      );

      if (!popup) {
        // Popup blocked - fallback to redirect
        window.location.href = auth_url;
        return;
      }
      popupRef.current = popup;

      // Listen for popup close or message
      setStep('callback');

      clearPopupWatcher();
      popupCheckRef.current = setInterval(() => {
        if (popupRef.current?.closed) {
          clearPopupWatcher();
          void handlePopupClosed(selectedProvider.key, connection_id);
        }
      }, 500);

    } catch (err: any) {
      console.error('Failed to initiate connection:', err);
      setError(err.response?.data?.detail || 'Failed to start connection. Please try again.');
      setStep('error');
    }
  };

  const handleClose = async () => {
    if (step === 'connecting' || step === 'callback') {
      const shouldClose = await confirm({
        title: 'Cancel Connection',
        message: 'Connection in progress. Are you sure you want to cancel?',
        confirmText: 'Cancel connection',
        destructive: true,
      });
      if (!shouldClose) {
        return;
      }
    }
    resetModal();
    onClose();
  };

  return (
    <AnimatePresence>
      {isOpen && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4"
          onClick={handleClose}
        >
          <motion.div
            initial={{ scale: 0.95, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            exit={{ scale: 0.95, opacity: 0 }}
            transition={{ type: 'spring', stiffness: 300, damping: 30 }}
            className="bg-white dark:bg-slate-800 rounded-2xl shadow-2xl w-full max-w-lg overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            {/* Header */}
            <div className="flex items-center justify-between p-6 border-b border-slate-200 dark:border-slate-700">
              <h2 className="text-xl font-bold text-slate-900 dark:text-white">
                Connect Integration
              </h2>
              <button
                onClick={handleClose}
                className="p-2 hover:bg-slate-100 dark:hover:bg-slate-700 rounded-lg transition-colors"
              >
                <X className="w-5 h-5 text-slate-500" />
              </button>
            </div>

            {/* Content */}
            <div className="p-6">
              <AnimatePresence mode="wait">
                {/* Step 1: Select Provider */}
                {step === 'select' && (
                  <motion.div
                    key="select"
                    initial={{ opacity: 0, y: 10 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0, y: -10 }}
                  >
                    <p className="text-slate-600 dark:text-slate-400 mb-6">
                      Select your accounting software to connect and sync your data.
                    </p>

                    <div className="space-y-3">
                      {availableProviders.map((provider) => (
                        <button
                          key={provider.key}
                          onClick={() => handleProviderSelect(provider)}
                          className={cn(
                            "w-full flex items-center gap-4 p-4 rounded-xl border-2 transition-all",
                            selectedProvider?.key === provider.key
                              ? "border-primary bg-primary/5"
                              : "border-slate-200 dark:border-slate-700 hover:border-slate-300 dark:hover:border-slate-600"
                          )}
                        >
                          <img
                            src={provider.logo}
                            alt={provider.display_name}
                            className="w-12 h-12 rounded-lg"
                          />
                          <div className="flex-1 text-left">
                            <h3 className="font-semibold text-slate-900 dark:text-white">
                              {provider.display_name}
                            </h3>
                            <p className="text-sm text-slate-500">
                              Sync bank transactions, invoices, and contacts
                            </p>
                          </div>
                          {selectedProvider?.key === provider.key && (
                            <CheckCircle2 className="w-6 h-6 text-primary" />
                          )}
                        </button>
                      ))}
                    </div>

                    <button
                      onClick={handleConnect}
                      disabled={!selectedProvider}
                      className="w-full mt-6 flex items-center justify-center gap-2 px-6 py-3 bg-primary text-primary-foreground rounded-xl font-medium hover:opacity-90 transition-opacity disabled:opacity-50 disabled:cursor-not-allowed"
                    >
                      <ExternalLink className="w-4 h-4" />
                      Connect to {selectedProvider?.display_name || 'Provider'}
                    </button>
                  </motion.div>
                )}

                {/* Step 2: Connecting */}
                {(step === 'connecting' || step === 'callback') && (
                  <motion.div
                    key="connecting"
                    initial={{ opacity: 0, y: 10 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0, y: -10 }}
                    className="text-center py-8"
                  >
                    <div className="w-16 h-16 mx-auto mb-6 bg-primary/10 rounded-full flex items-center justify-center">
                      <Loader2 className="w-8 h-8 text-primary animate-spin" />
                    </div>
                    <h3 className="text-lg font-semibold text-slate-900 dark:text-white mb-2">
                      {step === 'connecting' ? 'Connecting...' : 'Waiting for Authorization'}
                    </h3>
                    <p className="text-slate-600 dark:text-slate-400">
                      {step === 'connecting'
                        ? `Opening ${selectedProvider?.display_name} authorization...`
                        : 'Please complete the authorization in the popup window.'
                      }
                    </p>

                    <p className="text-sm text-slate-500 mt-4">
                      Don't see the popup? Check if it was blocked by your browser.
                    </p>
                  </motion.div>
                )}

                {/* Step 3: Success */}
                {step === 'success' && (
                  <motion.div
                    key="success"
                    initial={{ opacity: 0, scale: 0.9 }}
                    animate={{ opacity: 1, scale: 1 }}
                    exit={{ opacity: 0, scale: 0.9 }}
                    className="text-center py-8"
                  >
                    <div className="w-16 h-16 mx-auto mb-6 bg-green-100 dark:bg-green-900/30 rounded-full flex items-center justify-center">
                      <CheckCircle2 className="w-8 h-8 text-green-600 dark:text-green-400" />
                    </div>
                    <h3 className="text-lg font-semibold text-slate-900 dark:text-white mb-2">
                      Successfully Connected!
                    </h3>
                    <p className="text-slate-600 dark:text-slate-400">
                      Your {selectedProvider?.display_name} account is now connected.
                      Data sync will start automatically.
                    </p>
                  </motion.div>
                )}

                {/* Step 4: Error */}
                {step === 'error' && (
                  <motion.div
                    key="error"
                    initial={{ opacity: 0, y: 10 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0, y: -10 }}
                    className="text-center py-8"
                  >
                    <div className="w-16 h-16 mx-auto mb-6 bg-red-100 dark:bg-red-900/30 rounded-full flex items-center justify-center">
                      <AlertCircle className="w-8 h-8 text-red-600 dark:text-red-400" />
                    </div>
                    <h3 className="text-lg font-semibold text-slate-900 dark:text-white mb-2">
                      Connection Failed
                    </h3>
                    <p className="text-slate-600 dark:text-slate-400 mb-6">
                      {error}
                    </p>

                    <div className="flex gap-3 justify-center">
                      <button
                        onClick={resetModal}
                        className="px-6 py-2 bg-slate-100 dark:bg-slate-700 text-slate-700 dark:text-slate-300 rounded-lg font-medium hover:bg-slate-200 dark:hover:bg-slate-600 transition-colors"
                      >
                        Try Again
                      </button>
                      <button
                        onClick={handleClose}
                        className="px-6 py-2 bg-slate-200 dark:bg-slate-600 text-slate-700 dark:text-slate-300 rounded-lg font-medium hover:bg-slate-300 dark:hover:bg-slate-500 transition-colors"
                      >
                        Cancel
                      </button>
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
