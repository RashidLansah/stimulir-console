import React, { useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { X, ExternalLink, CheckCircle2, Loader2, AlertCircle } from 'lucide-react';
import apiClient from '@/lib/api/client';
import { useToast } from '@/components/ui/toaster';
import { useAppDialog } from '@/components/ui/app-dialog';
import { cn } from '@/lib/utils';
import { Provider, PROVIDER_ICONS, ConnectResponse } from '@/lib/types/integration';

interface ConnectIntegrationModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSuccess: () => void;
  providers: Provider[];
  businessProfileId: string;
}

type Step = 'select' | 'connecting' | 'callback' | 'success' | 'error';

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
  const { addToast } = useToast();
  const { confirm } = useAppDialog();

  const availableProviders = providers.filter(p => p.available);

  const handleProviderSelect = (provider: Provider) => {
    setSelectedProvider(provider);
  };

  const handleConnect = async () => {
    if (!selectedProvider) return;
    
    setStep('connecting');
    setError(null);
    
    try {
      // Get auth URL from backend
      const response = await apiClient.post<ConnectResponse>('/api/v1/integrations/connect', {
        provider: selectedProvider.key,
        business_profile_id: businessProfileId,
        redirect_uri: window.location.origin + '/integrations/callback'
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
      
      // Listen for popup close or message
      setStep('callback');
      
      const checkPopup = setInterval(() => {
        if (popup.closed) {
          clearInterval(checkPopup);
          handlePopupClosed(connection_id);
        }
      }, 500);
      
      // Also listen for postMessage from callback page
      const handleMessage = (event: MessageEvent) => {
        if (event.origin !== window.location.origin) return;
        
        if (event.data.type === 'OAUTH_SUCCESS') {
          clearInterval(checkPopup);
          popup.close();
          handleOAuthSuccess(connection_id);
        } else if (event.data.type === 'OAUTH_ERROR') {
          clearInterval(checkPopup);
          popup.close();
          handleOAuthError(event.data.error);
        }
      };
      
      window.addEventListener('message', handleMessage);
      
      // Cleanup listener after 5 minutes
      setTimeout(() => {
        window.removeEventListener('message', handleMessage);
        clearInterval(checkPopup);
      }, 300000);
      
    } catch (err: any) {
      console.error('Failed to initiate connection:', err);
      setError(err.response?.data?.detail || 'Failed to start connection. Please try again.');
      setStep('error');
    }
  };

  const handlePopupClosed = async (connId: string) => {
    // Check if connection was successful by calling callback endpoint
    try {
      await apiClient.post('/api/v1/integrations/callback', null, {
        params: {
          provider: selectedProvider?.key,
          connection_id: connId,
          business_profile_id: businessProfileId
        }
      });
      
      handleOAuthSuccess(connId);
    } catch (err: any) {
      // Connection might not be complete - show error
      setError('Connection window was closed. Please try again to complete the connection.');
      setStep('error');
    }
  };

  const handleOAuthSuccess = (connId: string) => {
    setStep('success');
    
    // Auto-close after short delay
    setTimeout(() => {
      onSuccess();
      resetModal();
    }, 2000);
  };

  const handleOAuthError = (errorMessage: string) => {
    setError(errorMessage || 'OAuth authorization failed. Please try again.');
    setStep('error');
  };

  const resetModal = () => {
    setSelectedProvider(null);
    setStep('select');
    setError(null);
    setConnectionId(null);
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
