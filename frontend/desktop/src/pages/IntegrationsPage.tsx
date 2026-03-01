import React, { useState, useEffect, useCallback, useMemo } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import {
  Plus,
  RefreshCw,
  Trash2,
  Clock,
  CheckCircle2,
  AlertTriangle,
  XCircle,
  ExternalLink,
  ChevronRight,
  Activity,
  Settings,
  History,
  Bell,
  ArrowLeft
} from 'lucide-react';
import { Link } from 'react-router-dom';
import apiClient from '@/lib/api/client';
import { useAuth } from '@/lib/auth/auth-context';
import { useBusiness } from '@/lib/business-context';
import { useToast } from '@/components/ui/toaster';
import { useAppDialog } from '@/components/ui/app-dialog';
import { cn } from '@/lib/utils';
import {
  Provider,
  Integration,
  SyncTelemetry,
  IntegrationAlert,
  PROVIDER_ICONS,
  STATUS_COLORS,
  STATUS_LABELS,
  ALERT_SEVERITY_COLORS
} from '@/lib/types/integration';
import { ConnectIntegrationModal } from '@/components/integrations/ConnectIntegrationModal';

export function IntegrationsPage() {
  const [providers, setProviders] = useState<Provider[]>([]);
  const [integrations, setIntegrations] = useState<Integration[]>([]);
  const [selectedIntegration, setSelectedIntegration] = useState<Integration | null>(null);
  const [syncHistory, setSyncHistory] = useState<SyncTelemetry[]>([]);
  const [alerts, setAlerts] = useState<IntegrationAlert[]>([]);
  const [loading, setLoading] = useState(true);
  const [syncing, setSyncing] = useState<string | null>(null);
  const [showConnectModal, setShowConnectModal] = useState(false);
  const [restoredSelectionId, setRestoredSelectionId] = useState<string | null>(null);

  const { user } = useAuth();
  const { activeProfile } = useBusiness();
  const { addToast } = useToast();
  const { confirm } = useAppDialog();
  const uiStateKey = useMemo(
    () => `stimulir:integrations_page_ui:v1:${activeProfile?.id || 'none'}`,
    [activeProfile?.id]
  );

  // Fetch providers and integrations
  const fetchData = useCallback(async () => {
    if (!activeProfile) return;

    setLoading(true);
    try {
      const [providersRes, integrationsRes] = await Promise.all([
        apiClient.get('/api/v1/integrations/providers'),
        apiClient.get('/api/v1/integrations', {
          params: { business_profile_id: activeProfile.id }
        })
      ]);

      setProviders(providersRes.data);
      setIntegrations(integrationsRes.data);
    } catch (error) {
      console.error('Failed to fetch integrations:', error);
      addToast('Failed to load integrations', 'error');
    } finally {
      setLoading(false);
    }
  }, [activeProfile, addToast]);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  useEffect(() => {
    if (!activeProfile?.id) return;
    try {
      const raw = localStorage.getItem(uiStateKey);
      if (!raw) return;
      const parsed = JSON.parse(raw) as {
        connect_modal_open?: boolean;
        selected_integration_id?: string | null;
      };
      setShowConnectModal(Boolean(parsed.connect_modal_open));
      setRestoredSelectionId(parsed.selected_integration_id || null);
    } catch {
      // ignore
    }
  }, [activeProfile?.id, uiStateKey]);

  useEffect(() => {
    if (!restoredSelectionId) return;
    const match = integrations.find((item) => item.id === restoredSelectionId);
    if (match) {
      setSelectedIntegration(match);
    }
  }, [integrations, restoredSelectionId]);

  useEffect(() => {
    if (!activeProfile?.id) return;
    try {
      localStorage.setItem(
        uiStateKey,
        JSON.stringify({
          connect_modal_open: showConnectModal,
          selected_integration_id: selectedIntegration?.id || null,
          updated_at: new Date().toISOString(),
        })
      );
    } catch {
      // ignore
    }
  }, [activeProfile?.id, selectedIntegration?.id, showConnectModal, uiStateKey]);

  // Fetch details for selected integration
  useEffect(() => {
    if (!selectedIntegration) return;

    const fetchDetails = async () => {
      try {
        const [syncsRes, alertsRes] = await Promise.all([
          apiClient.get(`/api/v1/integrations/${selectedIntegration.id}/syncs`),
          apiClient.get(`/api/v1/integrations/${selectedIntegration.id}/alerts`)
        ]);

        setSyncHistory(syncsRes.data);
        setAlerts(alertsRes.data);
      } catch (error) {
        console.error('Failed to fetch integration details:', error);
      }
    };

    fetchDetails();
  }, [selectedIntegration]);

  // Handle manual sync trigger
  const handleResync = async (integration: Integration) => {
    setSyncing(integration.id);
    try {
      await apiClient.post(`/api/v1/integrations/${integration.id}/resync`, {});
      addToast('Sync triggered successfully', 'success');

      // Refresh data
      await fetchData();

      // Refresh sync history if viewing this integration
      if (selectedIntegration?.id === integration.id) {
        const syncsRes = await apiClient.get(`/api/v1/integrations/${integration.id}/syncs`);
        setSyncHistory(syncsRes.data);
      }
    } catch (error) {
      console.error('Failed to trigger sync:', error);
      addToast('Failed to trigger sync', 'error');
    } finally {
      setSyncing(null);
    }
  };

  // Handle disconnect
  const handleDisconnect = async (integration: Integration) => {
    const shouldDisconnect = await confirm({
      title: 'Disconnect Integration',
      message: `Are you sure you want to disconnect ${integration.provider}? This will revoke access.`,
      confirmText: 'Disconnect',
      destructive: true,
    });
    if (!shouldDisconnect) {
      return;
    }

    try {
      await apiClient.delete(`/api/v1/integrations/${integration.id}`);
      addToast('Integration disconnected', 'success');

      setSelectedIntegration(null);
      await fetchData();
    } catch (error) {
      console.error('Failed to disconnect:', error);
      addToast('Failed to disconnect integration', 'error');
    }
  };

  // Handle connection complete
  const handleConnectionComplete = async () => {
    setShowConnectModal(false);
    await fetchData();
    addToast('Integration connected successfully!', 'success');
  };

  // Get status icon
  const getStatusIcon = (status: string) => {
    switch (status) {
      case 'active':
        return <CheckCircle2 className="w-4 h-4 text-green-600" />;
      case 'expired':
        return <AlertTriangle className="w-4 h-4 text-yellow-600" />;
      case 'error':
        return <XCircle className="w-4 h-4 text-red-600" />;
      default:
        return <Clock className="w-4 h-4 text-gray-400" />;
    }
  };

  // Format relative time
  const formatRelativeTime = (date?: string) => {
    if (!date) return 'Never';
    const now = new Date();
    const then = new Date(date);
    const diffMs = now.getTime() - then.getTime();
    const diffMins = Math.floor(diffMs / 60000);
    const diffHours = Math.floor(diffMins / 60);
    const diffDays = Math.floor(diffHours / 24);

    if (diffMins < 1) return 'Just now';
    if (diffMins < 60) return `${diffMins}m ago`;
    if (diffHours < 24) return `${diffHours}h ago`;
    return `${diffDays}d ago`;
  };

  // BUSINESS RULE: A business can only have ONE active integration at a time
  const hasActiveIntegration = integrations.some(
    i => i.status === 'active' || i.status === 'expired' || i.status === 'error'
  );
  const activeIntegration = integrations.find(
    i => i.status !== 'disconnected'
  );

  if (!activeProfile) {
    return (
      <div className="min-h-screen bg-background flex items-center justify-center">
        <div className="text-center">
          <h2 className="text-xl font-semibold text-foreground mb-2">No Business Selected</h2>
          <p className="text-muted-foreground">Please select a business profile to manage integrations.</p>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-gradient-to-br from-slate-50 to-slate-100 dark:from-slate-900 dark:to-slate-800">
      {/* Header */}
      <header className="sticky top-0 z-40 backdrop-blur-xl bg-white/80 dark:bg-slate-900/80 border-b border-slate-200 dark:border-slate-700">
        <div className="max-w-7xl mx-auto px-6 py-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-4">
              <Link to="/" className="p-2 hover:bg-slate-100 dark:hover:bg-slate-800 rounded-lg transition-colors">
                <ArrowLeft className="w-5 h-5 text-slate-600 dark:text-slate-400" />
              </Link>
              <div>
                <h1 className="text-2xl font-bold text-slate-900 dark:text-white">Integrations</h1>
                <p className="text-sm text-slate-600 dark:text-slate-400">
                  Connect your accounting software to sync transactions
                </p>
              </div>
            </div>

            <button
              onClick={() => setShowConnectModal(true)}
              disabled={hasActiveIntegration}
              title={hasActiveIntegration ? `Already connected to ${activeIntegration?.provider}. Disconnect first to change providers.` : undefined}
              className={cn(
                "flex items-center gap-2 px-4 py-2 rounded-lg font-medium transition-opacity",
                hasActiveIntegration
                  ? "bg-slate-200 dark:bg-slate-700 text-slate-500 dark:text-slate-400 cursor-not-allowed"
                  : "bg-primary text-primary-foreground hover:opacity-90"
              )}
            >
              <Plus className="w-4 h-4" />
              {hasActiveIntegration ? 'Integration Active' : 'Connect Integration'}
            </button>
          </div>
        </div>
      </header>

      <main className="max-w-7xl mx-auto px-6 py-8">
        {loading ? (
          <div className="flex items-center justify-center py-20">
            <RefreshCw className="w-8 h-8 text-primary animate-spin" />
          </div>
        ) : (
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            {/* Integrations List */}
            <div className="lg:col-span-2 space-y-4">
              <h2 className="text-lg font-semibold text-slate-900 dark:text-white">
                Connected Accounts
              </h2>

              {integrations.length === 0 ? (
                <motion.div
                  initial={{ opacity: 0, y: 20 }}
                  animate={{ opacity: 1, y: 0 }}
                  className="bg-white dark:bg-slate-800 rounded-2xl border border-slate-200 dark:border-slate-700 p-12 text-center"
                >
                  <div className="w-16 h-16 mx-auto mb-4 bg-slate-100 dark:bg-slate-700 rounded-full flex items-center justify-center">
                    <Settings className="w-8 h-8 text-slate-400" />
                  </div>
                  <h3 className="text-lg font-medium text-slate-900 dark:text-white mb-2">
                    No Integrations Connected
                  </h3>
                  <p className="text-slate-600 dark:text-slate-400 mb-6">
                    Connect your accounting software to start syncing transactions and automating your bookkeeping.
                  </p>
                  <button
                    onClick={() => setShowConnectModal(true)}
                    className="px-6 py-3 bg-primary text-primary-foreground rounded-xl font-medium hover:opacity-90 transition-opacity"
                  >
                    Connect Your First Integration
                  </button>
                </motion.div>
              ) : (
                <div className="space-y-3">
                  {integrations.map((integration) => (
                    <motion.div
                      key={integration.id}
                      initial={{ opacity: 0, y: 10 }}
                      animate={{ opacity: 1, y: 0 }}
                      onClick={() => setSelectedIntegration(integration)}
                      className={cn(
                        "bg-white dark:bg-slate-800 rounded-xl border p-4 cursor-pointer transition-all",
                        selectedIntegration?.id === integration.id
                          ? "border-primary ring-2 ring-primary/20"
                          : "border-slate-200 dark:border-slate-700 hover:border-slate-300 dark:hover:border-slate-600"
                      )}
                    >
                      <div className="flex items-center gap-4">
                        <img
                          src={PROVIDER_ICONS[integration.provider]}
                          alt={integration.provider}
                          className="w-12 h-12 rounded-lg"
                        />

                        <div className="flex-1 min-w-0">
                          <div className="flex items-center gap-2">
                            <h3 className="font-semibold text-slate-900 dark:text-white capitalize">
                              {integration.provider}
                            </h3>
                            <span className={cn(
                              "px-2 py-0.5 text-xs font-medium rounded-full border",
                              STATUS_COLORS[integration.status]
                            )}>
                              {STATUS_LABELS[integration.status]}
                            </span>
                          </div>

                          {integration.tenant_name && (
                            <p className="text-sm text-slate-600 dark:text-slate-400 truncate">
                              {integration.tenant_name}
                            </p>
                          )}

                          <div className="flex items-center gap-4 mt-1 text-xs text-slate-500">
                            <span className="flex items-center gap-1">
                              <Clock className="w-3 h-3" />
                              Last sync: {formatRelativeTime(integration.last_sync_at)}
                            </span>
                          </div>
                        </div>

                        <div className="flex items-center gap-2">
                          <button
                            onClick={(e) => {
                              e.stopPropagation();
                              handleResync(integration);
                            }}
                            disabled={syncing === integration.id || integration.status !== 'active'}
                            className="p-2 hover:bg-slate-100 dark:hover:bg-slate-700 rounded-lg transition-colors disabled:opacity-50"
                            title="Sync now"
                          >
                            <RefreshCw className={cn(
                              "w-4 h-4 text-slate-600 dark:text-slate-400",
                              syncing === integration.id && "animate-spin"
                            )} />
                          </button>

                          <ChevronRight className="w-5 h-5 text-slate-400" />
                        </div>
                      </div>
                    </motion.div>
                  ))}
                </div>
              )}

              {/* Available Providers */}
              <div className="mt-8">
                <div className="flex items-center justify-between mb-4">
                  <h2 className="text-lg font-semibold text-slate-900 dark:text-white">
                    Available Integrations
                  </h2>
                  {hasActiveIntegration && (
                    <span className="text-xs text-slate-500 bg-slate-100 dark:bg-slate-700 px-2 py-1 rounded">
                      Only one integration per business
                    </span>
                  )}
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                  {providers.map((provider) => {
                    const isConnected = integrations.some(
                      i => i.provider === provider.key && i.status !== 'disconnected'
                    );
                    const isBlocked = hasActiveIntegration && !isConnected;

                    return (
                      <div
                        key={provider.key}
                        className={cn(
                          "bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 p-4",
                          (!provider.available || isBlocked) && "opacity-50"
                        )}
                      >
                        <div className="flex items-center gap-3 mb-3">
                          <img
                            src={provider.logo}
                            alt={provider.display_name}
                            className="w-10 h-10 rounded-lg"
                          />
                          <div>
                            <h3 className="font-medium text-slate-900 dark:text-white">
                              {provider.display_name}
                            </h3>
                            <p className="text-xs text-slate-500">
                              {!provider.available
                                ? 'Coming Soon'
                                : isConnected
                                  ? 'Connected'
                                  : isBlocked
                                    ? 'Unavailable'
                                    : 'Available'}
                            </p>
                          </div>
                        </div>

                        {provider.available && !isConnected && !isBlocked && (
                          <button
                            onClick={() => setShowConnectModal(true)}
                            className="w-full px-3 py-2 text-sm bg-slate-100 dark:bg-slate-700 text-slate-700 dark:text-slate-300 rounded-lg hover:bg-slate-200 dark:hover:bg-slate-600 transition-colors"
                          >
                            Connect
                          </button>
                        )}

                        {isConnected && (
                          <div className="flex items-center gap-2 text-sm text-green-600">
                            <CheckCircle2 className="w-4 h-4" />
                            Connected
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>

            {/* Detail Panel */}
            <div className="lg:col-span-1">
              <AnimatePresence mode="wait">
                {selectedIntegration ? (
                  <motion.div
                    key={selectedIntegration.id}
                    initial={{ opacity: 0, x: 20 }}
                    animate={{ opacity: 1, x: 0 }}
                    exit={{ opacity: 0, x: 20 }}
                    className="bg-white dark:bg-slate-800 rounded-2xl border border-slate-200 dark:border-slate-700 sticky top-24"
                  >
                    {/* Header */}
                    <div className="p-4 border-b border-slate-200 dark:border-slate-700">
                      <div className="flex items-center gap-3">
                        <img
                          src={PROVIDER_ICONS[selectedIntegration.provider]}
                          alt={selectedIntegration.provider}
                          className="w-10 h-10 rounded-lg"
                        />
                        <div>
                          <h3 className="font-semibold text-slate-900 dark:text-white capitalize">
                            {selectedIntegration.provider}
                          </h3>
                          {selectedIntegration.tenant_name && (
                            <p className="text-sm text-slate-500">{selectedIntegration.tenant_name}</p>
                          )}
                        </div>
                      </div>
                    </div>

                    {/* Status */}
                    <div className="p-4 border-b border-slate-200 dark:border-slate-700">
                      <div className="flex items-center justify-between mb-3">
                        <span className="text-sm text-slate-500">Status</span>
                        <span className={cn(
                          "px-2 py-1 text-xs font-medium rounded-full border",
                          STATUS_COLORS[selectedIntegration.status]
                        )}>
                          {getStatusIcon(selectedIntegration.status)}
                          <span className="ml-1">{STATUS_LABELS[selectedIntegration.status]}</span>
                        </span>
                      </div>

                      <div className="flex items-center justify-between mb-3">
                        <span className="text-sm text-slate-500">Last Sync</span>
                        <span className="text-sm text-slate-900 dark:text-white">
                          {formatRelativeTime(selectedIntegration.last_sync_at)}
                        </span>
                      </div>

                      <div className="flex items-center justify-between">
                        <span className="text-sm text-slate-500">Sync Frequency</span>
                        <span className="text-sm text-slate-900 dark:text-white capitalize">
                          {selectedIntegration.sync_frequency}
                        </span>
                      </div>
                    </div>

                    {/* Alerts */}
                    {alerts.filter(a => a.status === 'active').length > 0 && (
                      <div className="p-4 border-b border-slate-200 dark:border-slate-700">
                        <div className="flex items-center gap-2 mb-3">
                          <Bell className="w-4 h-4 text-slate-500" />
                          <span className="text-sm font-medium text-slate-700 dark:text-slate-300">
                            Active Alerts
                          </span>
                        </div>

                        <div className="space-y-2">
                          {alerts.filter(a => a.status === 'active').slice(0, 3).map((alert) => (
                            <div
                              key={alert.id}
                              className={cn(
                                "p-2 rounded-lg text-xs",
                                ALERT_SEVERITY_COLORS[alert.severity]
                              )}
                            >
                              <p className="font-medium">{alert.title}</p>
                              <p className="opacity-80">{alert.message}</p>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}

                    {/* Recent Syncs */}
                    <div className="p-4 border-b border-slate-200 dark:border-slate-700">
                      <div className="flex items-center gap-2 mb-3">
                        <History className="w-4 h-4 text-slate-500" />
                        <span className="text-sm font-medium text-slate-700 dark:text-slate-300">
                          Recent Syncs
                        </span>
                      </div>

                      {syncHistory.length === 0 ? (
                        <p className="text-xs text-slate-500">No sync history yet</p>
                      ) : (
                        <div className="space-y-2">
                          {syncHistory.slice(0, 5).map((sync) => (
                            <div key={sync.id} className="flex items-center justify-between text-xs">
                              <div className="flex items-center gap-2">
                                {sync.status === 'success' ? (
                                  <CheckCircle2 className="w-3 h-3 text-green-500" />
                                ) : sync.status === 'failed' ? (
                                  <XCircle className="w-3 h-3 text-red-500" />
                                ) : (
                                  <RefreshCw className="w-3 h-3 text-blue-500 animate-spin" />
                                )}
                                <span className="text-slate-600 dark:text-slate-400 capitalize">
                                  {sync.sync_type}
                                </span>
                              </div>
                              <span className="text-slate-500">
                                {formatRelativeTime(sync.started_at)}
                              </span>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>

                    {/* Actions */}
                    <div className="p-4 space-y-2">
                      <button
                        onClick={() => handleResync(selectedIntegration)}
                        disabled={syncing === selectedIntegration.id || selectedIntegration.status !== 'active'}
                        className="w-full flex items-center justify-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg font-medium hover:opacity-90 transition-opacity disabled:opacity-50"
                      >
                        <RefreshCw className={cn(
                          "w-4 h-4",
                          syncing === selectedIntegration.id && "animate-spin"
                        )} />
                        Sync Now
                      </button>

                      <button
                        onClick={() => handleDisconnect(selectedIntegration)}
                        className="w-full flex items-center justify-center gap-2 px-4 py-2 bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400 rounded-lg font-medium hover:bg-red-200 dark:hover:bg-red-900/50 transition-colors"
                      >
                        <Trash2 className="w-4 h-4" />
                        Disconnect
                      </button>
                    </div>
                  </motion.div>
                ) : (
                  <motion.div
                    initial={{ opacity: 0 }}
                    animate={{ opacity: 1 }}
                    className="bg-white dark:bg-slate-800 rounded-2xl border border-slate-200 dark:border-slate-700 p-8 text-center"
                  >
                    <Activity className="w-12 h-12 mx-auto mb-4 text-slate-300 dark:text-slate-600" />
                    <p className="text-slate-500 dark:text-slate-400">
                      Select an integration to view details
                    </p>
                  </motion.div>
                )}
              </AnimatePresence>
            </div>
          </div>
        )}
      </main>

      {/* Connect Modal */}
      <ConnectIntegrationModal
        isOpen={showConnectModal}
        onClose={() => setShowConnectModal(false)}
        onSuccess={handleConnectionComplete}
        providers={providers}
        businessProfileId={activeProfile.id}
      />
    </div>
  );
}
