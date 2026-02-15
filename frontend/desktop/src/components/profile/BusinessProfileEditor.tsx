import React, { useState, useEffect, useCallback } from 'react';
import { cn } from '@/lib/utils';
import { BusinessProfile } from './BusinessProfileCard';
import apiClient from '@/lib/api/client';
import { useToast } from '@/components/ui/toaster';
import { useAppDialog } from '@/components/ui/app-dialog';
import { useAuth } from '@/lib/auth/auth-context';
import { 
  X, 
  Save, 
  Building2, 
  Settings2, 
  Users, 
  FileText, 
  TrendingUp,
  Plus,
  Trash2,
  Edit2,
  ChevronDown,
  ChevronRight,
  AlertCircle,
  Check,
  Mail,
  Shield,
  UserPlus,
  Link2,
  Link2Off,
  RefreshCw,
  CheckCircle2,
  XCircle,
  Clock
} from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { PROVIDER_ICONS, Integration, Provider } from '@/lib/types/integration';
import { getToolsIntendedForOpsDomain, type IntendedToolTag, type OpsDomain } from '@/lib/context-studio/intended-tools';

type McpProvider = 'github_mcp' | 'linear_mcp' | 'notion_mcp';

interface McpConfig {
  provider: McpProvider;
  enabled: boolean;
  has_token: boolean;
  auth_type: string;
  config: Record<string, any>;
  last_validated_at?: string | null;
  last_error?: string | null;
  updated_at?: string | null;
}

interface BusinessProfileEditorProps {
  profile: BusinessProfile | null;
  onSave: (profile: Partial<BusinessProfile>) => Promise<void>;
  onClose: () => void;
  isCreating?: boolean;
}

interface Member {
  id: string;
  email: string;
  full_name: string | null;
  avatar_url: string | null;
  role: string;
  joined_at: string;
}

export function BusinessProfileEditor({ profile, onSave, onClose, isCreating }: BusinessProfileEditorProps) {
  const [activeTab, setActiveTab] = useState<'general' | 'vendors' | 'workflows' | 'patterns' | 'team' | 'integrations'>('general');
  const [saving, setSaving] = useState(false);
  const [loadingMembers, setLoadingMembers] = useState(false);
  const [members, setMembers] = useState<Member[]>([]);
  const [inviteEmail, setInviteEmail] = useState('');
  const [inviteRole, setInviteRole] = useState('staff');
  const { addToast } = useToast();
  const { confirm } = useAppDialog();
  const { user } = useAuth();
  const isOverlord = Boolean((user as any)?.is_superadmin);
  
  // Integration state
  const [providers, setProviders] = useState<Provider[]>([]);
  const [integration, setIntegration] = useState<Integration | null>(null);
  const [loadingIntegration, setLoadingIntegration] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [connecting, setConnecting] = useState(false);

  // MCP integrations (business-scoped, secure tokens stored server-side)
  const [mcpIntegrations, setMcpIntegrations] = useState<Record<McpProvider, McpConfig> | null>(null);
  const [loadingMcpIntegrations, setLoadingMcpIntegrations] = useState(false);
  const [mcpModal, setMcpModal] = useState<{
    open: boolean;
    provider: McpProvider | null;
    token: string;
    configJson: string;
  }>({ open: false, provider: null, token: '', configJson: '{}' });
  
  const [formData, setFormData] = useState({
    name: profile?.name || '',
    industry: profile?.industry || '',
    metadata: profile?.metadata || { size: '', location: '' },
    vendor_patterns: profile?.vendor_patterns || {},
    approval_workflows: profile?.approval_workflows || { threshold: 1000, requires_approval: true },
  });
  
  // New vendor form
  const [newVendor, setNewVendor] = useState({ name: '', category: '' });

  // Note: this must be defined before any hook dependency arrays reference it.
  const fetchMcpIntegrations = useCallback(async () => {
    const profileId = profile?.id;
    if (!profileId) return;
    setLoadingMcpIntegrations(true);
    try {
      const res = await apiClient.get(`/api/v1/engineering-integrations/${profileId}`);
      const rows = (res.data || []) as McpConfig[];
      const next: Record<McpProvider, McpConfig> = {
        github_mcp: rows.find((r) => r.provider === 'github_mcp') || {
          provider: 'github_mcp',
          enabled: false,
          has_token: false,
          auth_type: 'token',
          config: {},
        },
        linear_mcp: rows.find((r) => r.provider === 'linear_mcp') || {
          provider: 'linear_mcp',
          enabled: false,
          has_token: false,
          auth_type: 'token',
          config: {},
        },
        notion_mcp: rows.find((r) => r.provider === 'notion_mcp') || {
          provider: 'notion_mcp',
          enabled: false,
          has_token: false,
          auth_type: 'token',
          config: {},
        },
      };
      setMcpIntegrations(next);
    } catch (error) {
      console.error('Failed to fetch MCP configs:', error);
    } finally {
      setLoadingMcpIntegrations(false);
    }
  }, [profile?.id]);

  useEffect(() => {
    if (activeTab === 'team' && profile && !isCreating) {
      fetchMembers();
    }
    if (activeTab === 'integrations' && profile && !isCreating) {
      fetchIntegrationData();
      if (isOverlord) {
        fetchMcpIntegrations();
      }
    }
  }, [activeTab, profile, isCreating, isOverlord]);

  useEffect(() => {
    if (!isOverlord) return;
    const onMessage = (event: MessageEvent) => {
      if (event.origin !== window.location.origin) return;
      const data = event.data || {};
      if (data.type === 'MCP_OAUTH_SUCCESS' || data.type === 'ENGINEERING_OAUTH_SUCCESS') {
        void fetchMcpIntegrations();
        addToast(`Connected ${String(data.provider || 'integration')}`, 'success');
      } else if (data.type === 'MCP_OAUTH_ERROR' || data.type === 'ENGINEERING_OAUTH_ERROR') {
        addToast(String(data.error || 'OAuth failed'), 'error');
      }
    };
    window.addEventListener('message', onMessage);
    return () => window.removeEventListener('message', onMessage);
  }, [addToast, fetchMcpIntegrations, isOverlord]);

  const setMcpEnabled = async (provider: McpProvider, enabled: boolean) => {
    if (!profile) return;
    try {
      const res = await apiClient.put(`/api/v1/engineering-integrations/${profile.id}/${provider}`, { enabled });
      const row = res.data as McpConfig;
      setMcpIntegrations((prev) => (prev ? { ...prev, [provider]: row } : prev));
    } catch (error: any) {
      const detail = error.response?.data?.detail || 'Failed to update integration';
      addToast(String(detail), 'error');
    }
  };

  const validateMcp = async (provider: McpProvider) => {
    if (!profile) return;
    try {
      await apiClient.post(`/api/v1/engineering-integrations/${profile.id}/${provider}/validate`);
      await fetchMcpIntegrations();
      addToast('Validation complete', 'success');
    } catch (error: any) {
      const detail = error.response?.data?.detail || 'Validation failed';
      addToast(String(detail), 'error');
      await fetchMcpIntegrations();
    }
  };

  const disconnectMcp = async (provider: McpProvider) => {
    if (!profile) return;
    try {
      const res = await apiClient.put(`/api/v1/engineering-integrations/${profile.id}/${provider}`, { enabled: false, token: '' });
      const row = res.data as McpConfig;
      setMcpIntegrations((prev) => (prev ? { ...prev, [provider]: row } : prev));
      addToast('Disconnected', 'success');
    } catch (error: any) {
      const detail = error.response?.data?.detail || 'Failed to disconnect integration';
      addToast(String(detail), 'error');
    }
  };

  const openMcpModal = (provider: McpProvider) => {
    const existing = mcpIntegrations?.[provider];
    setMcpModal({
      open: true,
      provider,
      token: '',
      configJson: JSON.stringify(existing?.config || {}, null, 2) || '{}',
    });
  };

  const connectMcpOAuth = async (provider: McpProvider) => {
    if (!profile) return;
    try {
      const res = await apiClient.post(`/api/v1/engineering-oauth/${profile.id}/${provider}/start`);
      const auth_url = res.data?.auth_url as string | undefined;
      if (!auth_url) {
        addToast('No auth URL returned', 'error');
        return;
      }
      const oauthWindow = window.open(auth_url, '_blank', 'width=600,height=800');
      if (!oauthWindow) {
        addToast('Popup blocked. Please allow popups and retry.', 'error');
      }
    } catch (error: any) {
      const detail = error.response?.data?.detail || 'Failed to start OAuth';
      addToast(String(detail), 'error');
    }
  };

  const saveMcpModal = async () => {
    if (!profile) return;
    const provider = mcpModal.provider;
    if (!provider) return;
    let config: Record<string, any> | undefined = undefined;
    try {
      config = mcpModal.configJson?.trim() ? JSON.parse(mcpModal.configJson) : {};
    } catch {
      addToast('Config must be valid JSON', 'error');
      return;
    }
    try {
      const res = await apiClient.put(`/api/v1/engineering-integrations/${profile.id}/${provider}`, {
        enabled: true,
        token: mcpModal.token?.trim() ? mcpModal.token.trim() : undefined,
        config,
      });
      const row = res.data as McpConfig;
      setMcpIntegrations((prev) => (prev ? { ...prev, [provider]: row } : prev));
      setMcpModal({ open: false, provider: null, token: '', configJson: '{}' });
      addToast('Saved', 'success');
    } catch (error: any) {
      const detail = error.response?.data?.detail || 'Failed to save integration';
      addToast(String(detail), 'error');
    }
  };

  const fetchIntegrationData = async () => {
    if (!profile) return;
    setLoadingIntegration(true);
    try {
      const [providersRes, integrationsRes] = await Promise.all([
        apiClient.get('/api/v1/integrations/providers'),
        apiClient.get('/api/v1/integrations', { params: { business_profile_id: profile.id } })
      ]);
      setProviders(providersRes.data);
      // Get the active (non-disconnected) integration
      const activeIntegration = integrationsRes.data.find((i: Integration) => i.status !== 'disconnected');
      setIntegration(activeIntegration || null);
    } catch (error) {
      console.error('Failed to fetch integration data:', error);
    } finally {
      setLoadingIntegration(false);
    }
  };

  const handleConnect = async (provider: Provider) => {
    if (!profile) return;
    setConnecting(true);
    
    let pollInterval: NodeJS.Timeout | null = null;
    let windowCheck: NodeJS.Timeout | null = null;
    let timeoutId: NodeJS.Timeout | null = null;
    let hasCompleted = false;
    
    const cleanup = () => {
      if (pollInterval) clearInterval(pollInterval);
      if (windowCheck) clearInterval(windowCheck);
      if (timeoutId) clearTimeout(timeoutId);
    };
    
    const finalizeConnection = async (connectionId: string) => {
      if (hasCompleted) return;
      hasCompleted = true;
      cleanup();
      
      try {
        // Call callback to verify with Nango and create DB record
        await apiClient.post('/api/v1/integrations/callback', null, {
          params: {
            provider: provider.key,
            connection_id: connectionId,
            business_profile_id: profile.id
          }
        });
        
        // Fetch the newly created connection
        const checkRes = await apiClient.get('/api/v1/integrations', { 
          params: { business_profile_id: profile.id } 
        });
        const connected = checkRes.data.find(
          (i: Integration) => i.status === 'active'
        );
        
        if (connected) {
          setIntegration(connected);
          addToast(`Connected to ${provider.display_name}!`, 'success');
        } else {
          addToast(`Connected! Refresh to see integration.`, 'success');
        }
      } catch (error: any) {
        console.error('Callback error:', error);
        // Connection might still have worked - check integrations
        try {
          const checkRes = await apiClient.get('/api/v1/integrations', { 
            params: { business_profile_id: profile.id } 
          });
          const connected = checkRes.data.find((i: Integration) => i.status === 'active');
          if (connected) {
            setIntegration(connected);
            addToast(`Connected to ${provider.display_name}!`, 'success');
          } else {
            addToast(error.response?.data?.detail || 'Connection may have failed. Please try again.', 'error');
          }
        } catch (e) {
          addToast('Failed to verify connection', 'error');
        }
      }
      setConnecting(false);
    };
    
    try {
      const redirectUri = `${window.location.origin}/integrations/callback`;
      const response = await apiClient.post('/api/v1/integrations/connect', {
        business_profile_id: profile.id,
        provider: provider.key,
        redirect_uri: redirectUri,
      });
      
      const { auth_url, connection_id } = response.data;
      
      // Open OAuth window
      const oauthWindow = window.open(auth_url, '_blank', 'width=600,height=700');
      
      // Poll for connection completion (in case webhook creates it)
      pollInterval = setInterval(async () => {
        if (hasCompleted) return;
        try {
          const checkRes = await apiClient.get('/api/v1/integrations', { 
            params: { business_profile_id: profile.id } 
          });
          const connected = checkRes.data.find(
            (i: Integration) => i.status === 'active'
          );
          if (connected) {
            hasCompleted = true;
            cleanup();
            oauthWindow?.close();
            setIntegration(connected);
            addToast(`Connected to ${provider.display_name}!`, 'success');
            setConnecting(false);
          }
        } catch (e) {
          // Keep polling
        }
      }, 2000);
      
      // Stop polling after 2 minutes
      timeoutId = setTimeout(() => {
        if (!hasCompleted) {
          cleanup();
          setConnecting(false);
          addToast('Connection timeout. If you completed OAuth, please refresh.', 'warning');
        }
      }, 120000);
      
      // When window closes, try to finalize the connection
      windowCheck = setInterval(() => {
        if (oauthWindow?.closed && !hasCompleted) {
          // Give Nango a moment to process, then finalize
          setTimeout(() => {
            if (!hasCompleted) {
              finalizeConnection(connection_id);
            }
          }, 1500);
        }
      }, 1000);
      
    } catch (error: any) {
      cleanup();
      addToast(error.response?.data?.detail || 'Failed to connect', 'error');
      setConnecting(false);
    }
  };

  const handleDisconnect = async () => {
    if (!integration) return;
    const shouldDisconnect = await confirm({
      title: 'Disconnect Integration',
      message: 'Are you sure you want to disconnect? This will stop syncing data.',
      confirmText: 'Disconnect',
      destructive: true,
    });
    if (!shouldDisconnect) return;
    
    try {
      await apiClient.delete(`/api/v1/integrations/${integration.id}`);
      setIntegration(null);
      addToast('Integration disconnected', 'success');
    } catch (error) {
      addToast('Failed to disconnect', 'error');
    }
  };

  const handleSync = async () => {
    if (!integration) return;
    setSyncing(true);
    try {
      await apiClient.post(`/api/v1/integrations/${integration.id}/resync`);
      addToast('Sync triggered', 'success');
      await fetchIntegrationData();
    } catch (error) {
      addToast('Failed to sync', 'error');
    } finally {
      setSyncing(false);
    }
  };

  const handleVerifyNango = async (providerKey: string) => {
    if (!profile) return;
    setConnecting(true);
    try {
      const response = await apiClient.post('/api/v1/integrations/verify-nango', null, {
        params: {
          provider: providerKey,
          business_profile_id: profile.id
        }
      });
      
      addToast(response.data.message || 'Connection synced successfully!', 'success');
      await fetchIntegrationData();
    } catch (error: any) {
      const detail = error.response?.data?.detail || 'No connection found in Nango. Please complete OAuth first.';
      addToast(detail, 'error');
    } finally {
      setConnecting(false);
    }
  };

  const fetchMembers = async () => {
    if (!profile) return;
    setLoadingMembers(true);
    try {
      const response = await apiClient.get(`/api/v1/business-profiles/${profile.id}/members`);
      setMembers(response.data);
    } catch (error) {
      console.error('Failed to fetch members:', error);
      addToast('Failed to load team members', 'error');
    } finally {
      setLoadingMembers(false);
    }
  };

  const handleInvite = async () => {
    if (!profile || !inviteEmail) return;
    try {
      await apiClient.post(`/api/v1/business-profiles/${profile.id}/members`, {
        email: inviteEmail,
        role: inviteRole
      });
      addToast(`Invitation sent to ${inviteEmail}`, 'success');
      setInviteEmail('');
      fetchMembers();
    } catch (error: any) {
      const detail = error.response?.data?.detail || 'Failed to invite member';
      addToast(detail, 'error');
    }
  };

  const handleRemoveMember = async (userId: string) => {
    if (!profile) return;
    const shouldRemove = await confirm({
      title: 'Remove Team Member',
      message: 'Are you sure you want to remove this member?',
      confirmText: 'Remove',
      destructive: true,
    });
    if (!shouldRemove) return;
    
    try {
      await apiClient.delete(`/api/v1/business-profiles/${profile.id}/members/${userId}`);
      addToast('Member removed', 'success');
      fetchMembers();
    } catch (error) {
      addToast('Failed to remove member', 'error');
    }
  };
  
  const handleSave = async () => {
    setSaving(true);
    try {
      await onSave(formData);
      onClose();
    } catch (error) {
      console.error('Failed to save profile:', error);
    } finally {
      setSaving(false);
    }
  };

  const addVendorPattern = () => {
    if (newVendor.name && newVendor.category) {
      setFormData(prev => ({
        ...prev,
        vendor_patterns: {
          ...prev.vendor_patterns,
          [newVendor.name]: newVendor.category,
        },
      }));
      setNewVendor({ name: '', category: '' });
    }
  };

  const removeVendorPattern = (vendorName: string) => {
    setFormData(prev => {
      const newPatterns = { ...prev.vendor_patterns };
      delete newPatterns[vendorName];
      return { ...prev, vendor_patterns: newPatterns };
    });
  };

  const mcpStatusLabel = (row: McpConfig | undefined | null) => {
    if (!row) return 'Not connected';
    // GitHub App support can be configured without an OAuth token (installation id).
    if (!row.has_token && !(row.config as any)?.installation_id) return 'Not connected';
    if (row.last_error) return 'Error';
    return 'Connected';
  };

  const tabs = [
    { id: 'general' as const, label: 'General', icon: Building2 },
    { id: 'team' as const, label: 'Team', icon: Users, disabled: isCreating },
    { id: 'integrations' as const, label: 'Integrations', icon: Link2, disabled: isCreating },
    { id: 'vendors' as const, label: 'Vendors', icon: FileText },
    { id: 'workflows' as const, label: 'Workflows', icon: Settings2 },
    { id: 'patterns' as const, label: 'Patterns', icon: TrendingUp },
  ];

  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      className="fixed inset-0 z-50 bg-black/50 backdrop-blur-sm flex items-center justify-center p-4"
      onClick={onClose}
    >
      <motion.div
        initial={{ scale: 0.95, opacity: 0 }}
        animate={{ scale: 1, opacity: 1 }}
        exit={{ scale: 0.95, opacity: 0 }}
        onClick={(e) => e.stopPropagation()}
        className="bg-card border border-border rounded-2xl shadow-2xl w-full max-w-3xl max-h-[90vh] flex flex-col overflow-hidden"
      >
        {/* Header */}
        <div className="px-4 sm:px-6 py-4 border-b border-border flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="p-2 bg-primary/10 rounded-lg">
              <Building2 className="w-5 h-5 text-primary" />
            </div>
            <div>
              <h2 className="text-lg font-semibold text-foreground">
                {isCreating ? 'Create Business Profile' : 'Edit Business Profile'}
              </h2>
              {!isCreating && profile && (
                <p className="text-sm text-muted-foreground">Version {profile.version.toFixed(2)}</p>
              )}
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-2 hover:bg-secondary rounded-lg transition-colors"
          >
            <X className="w-5 h-5 text-muted-foreground" />
          </button>
        </div>

        {/* Tabs (scrollable on mobile with peek/fade) */}
        <div className="relative border-b border-border">
          <div className="overflow-x-auto scrollbar-hide px-4 sm:px-6 pt-3">
            <div className="flex min-w-max gap-0.5 sm:gap-2">
              {tabs.map(tab => {
                const Icon = tab.icon;
                if (tab.disabled) return null;
                return (
                  <button
                    key={tab.id}
                    onClick={() => setActiveTab(tab.id)}
                    className={cn(
                      "shrink-0 whitespace-nowrap flex items-center gap-1 px-2 py-1 sm:px-4 sm:py-2 rounded-t-lg text-[11px] sm:text-sm font-medium transition-colors -mb-px",
                      activeTab === tab.id 
                        ? "bg-card border border-border border-b-card text-foreground" 
                        : "text-muted-foreground hover:text-foreground hover:bg-secondary/50"
                    )}
                  >
                    <Icon className="w-4 h-4" />
                    {tab.label}
                  </button>
                );
              })}
              <div className="w-12 shrink-0" />
            </div>
          </div>
          <div className="pointer-events-none absolute inset-y-0 right-0 w-14 bg-gradient-to-l from-card via-card/90 to-transparent" />
        </div>

        {/* Content */}
        <div className="flex-1 overflow-y-auto p-4 sm:p-6">
          <AnimatePresence mode="wait">
            {activeTab === 'general' && (
              <motion.div
                key="general"
                initial={{ opacity: 0, x: -10 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, x: 10 }}
                className="space-y-4"
              >
                <div>
                  <label className="block text-sm font-medium text-foreground mb-1.5">
                    Business Name *
                  </label>
                  <input
                    type="text"
                    value={formData.name}
                    onChange={(e) => setFormData(prev => ({ ...prev, name: e.target.value }))}
                    className="w-full px-4 py-2.5 bg-secondary/50 border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/50"
                    placeholder="Enter business name"
                  />
                </div>
                
                <div>
                  <label className="block text-sm font-medium text-foreground mb-1.5">
                    Industry
                  </label>
                  <select
                    value={formData.industry}
                    onChange={(e) => setFormData(prev => ({ ...prev, industry: e.target.value }))}
                    className="w-full px-4 py-2.5 bg-secondary/50 border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/50"
                  >
                    <option value="">Select industry</option>
                    <option value="Technology">Technology</option>
                    <option value="Finance">Finance</option>
                    <option value="Healthcare">Healthcare</option>
                    <option value="Retail">Retail</option>
                    <option value="Manufacturing">Manufacturing</option>
                    <option value="Professional Services">Professional Services</option>
                    <option value="Other">Other</option>
                  </select>
                </div>

                <div className="grid grid-cols-2 gap-4">
                  <div>
                    <label className="block text-sm font-medium text-foreground mb-1.5">
                      Company Size
                    </label>
                    <select
                      value={formData.metadata.size || ''}
                      onChange={(e) => setFormData(prev => ({ 
                        ...prev, 
                        metadata: { ...prev.metadata, size: e.target.value } 
                      }))}
                      className="w-full px-4 py-2.5 bg-secondary/50 border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/50"
                    >
                      <option value="">Select size</option>
                      <option value="1-10">1-10 employees</option>
                      <option value="11-50">11-50 employees</option>
                      <option value="51-200">51-200 employees</option>
                      <option value="201-500">201-500 employees</option>
                      <option value="500+">500+ employees</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-foreground mb-1.5">
                      Location
                    </label>
                    <input
                      type="text"
                      value={formData.metadata.location || ''}
                      onChange={(e) => setFormData(prev => ({ 
                        ...prev, 
                        metadata: { ...prev.metadata, location: e.target.value } 
                      }))}
                      className="w-full px-4 py-2.5 bg-secondary/50 border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/50"
                      placeholder="e.g., London, UK"
                    />
                  </div>
                </div>
              </motion.div>
            )}

            {activeTab === 'team' && (
              <motion.div
                key="team"
                initial={{ opacity: 0, x: -10 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, x: 10 }}
                className="space-y-6"
              >
                {/* Invite Section */}
                <div className="bg-secondary/30 p-4 rounded-xl border border-border">
                  <h3 className="text-sm font-semibold text-foreground mb-3 flex items-center gap-2">
                    <UserPlus className="w-4 h-4" />
                    Invite Team Member
                  </h3>
                  <div className="flex gap-2">
                    <div className="relative flex-1">
                      <Mail className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
                      <input
                        type="email"
                        value={inviteEmail}
                        onChange={(e) => setInviteEmail(e.target.value)}
                        className="w-full pl-10 pr-4 py-2 bg-card border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                        placeholder="colleague@company.com"
                      />
                    </div>
                    <select
                      value={inviteRole}
                      onChange={(e) => setInviteRole(e.target.value)}
                      className="px-3 py-2 bg-card border border-border rounded-lg text-sm focus:outline-none"
                    >
                      <option value="owner">Owner</option>
                      <option value="accountant">Accountant</option>
                      <option value="staff">Staff</option>
                      <option value="viewer">Viewer</option>
                    </select>
                    <button
                      onClick={handleInvite}
                      disabled={!inviteEmail}
                      className="px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
                    >
                      Invite
                    </button>
                  </div>
                  <p className="text-[11px] text-muted-foreground mt-2">
                    Note: Users must have signed into Stimulir at least once to be invited.
                  </p>
                </div>

                {/* Members List */}
                <div className="space-y-3">
                  <h3 className="text-xs font-bold text-muted-foreground uppercase tracking-wider">
                    Current Members ({members.length})
                  </h3>
                  
                  {loadingMembers ? (
                    <div className="flex justify-center py-8">
                      <div className="w-6 h-6 border-2 border-primary border-t-transparent rounded-full animate-spin" />
                    </div>
                  ) : (
                    <div className="space-y-2">
                      {members.map((member) => (
                        <div key={member.id} className="flex items-center justify-between p-3 bg-secondary/20 rounded-lg border border-transparent hover:border-border transition-colors">
                          <div className="flex items-center gap-3">
                            <div className="w-10 h-10 rounded-full bg-primary/10 flex items-center justify-center text-primary font-bold overflow-hidden">
                              {member.avatar_url ? (
                                <img src={member.avatar_url} alt="" className="w-full h-full object-cover" />
                              ) : (
                                member.email[0].toUpperCase()
                              )}
                            </div>
                            <div>
                              <p className="text-sm font-medium text-foreground">{member.full_name || member.email}</p>
                              <div className="flex items-center gap-2">
                                <span className={cn(
                                  "text-[10px] px-1.5 py-0.5 rounded font-bold uppercase tracking-wider",
                                  member.role === 'owner' ? "bg-red-100 text-red-700" :
                                  member.role === 'accountant' ? "bg-purple-100 text-purple-700" :
                                  "bg-blue-100 text-blue-700"
                                )}>
                                  {member.role}
                                </span>
                                <span className="text-[10px] text-muted-foreground">Joined {new Date(member.joined_at).toLocaleDateString()}</span>
                              </div>
                            </div>
                          </div>
                          <button
                            onClick={() => handleRemoveMember(member.id)}
                            className="p-2 text-muted-foreground hover:text-destructive hover:bg-destructive/10 rounded-lg transition-colors"
                            title="Remove from team"
                          >
                            <Trash2 className="w-4 h-4" />
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </motion.div>
            )}

            {activeTab === 'integrations' && (
              <motion.div
                key="integrations"
                initial={{ opacity: 0, x: -10 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, x: 10 }}
                className="space-y-6"
              >
                {loadingIntegration ? (
                  <div className="flex justify-center py-12">
                    <div className="w-8 h-8 border-2 border-primary border-t-transparent rounded-full animate-spin" />
                  </div>
                ) : integration ? (
                  /* Connected State */
                  <div className="space-y-4">
                    {/* Success Header */}
                    <div className="flex items-center justify-center gap-2 py-3 bg-green-50 dark:bg-green-950/30 rounded-xl border border-green-200 dark:border-green-800">
                      <CheckCircle2 className="w-5 h-5 text-green-600" />
                      <span className="font-medium text-green-700 dark:text-green-400">Integration Active</span>
                    </div>
                    
                    {/* Connection Card */}
                    <div className="p-5 rounded-xl bg-card border border-border">
                      {/* Provider & Org Info */}
                      <div className="flex items-start gap-4 mb-5">
                        {PROVIDER_ICONS[integration.provider] ? (
                          <div className="p-2 bg-slate-100 dark:bg-slate-800 rounded-xl">
                            <img 
                              src={PROVIDER_ICONS[integration.provider]} 
                              alt={integration.provider} 
                              className="w-10 h-10"
                            />
                          </div>
                        ) : (
                          <div className="w-14 h-14 bg-secondary rounded-xl flex items-center justify-center">
                            <Link2 className="w-7 h-7 text-muted-foreground" />
                          </div>
                        )}
                        <div className="flex-1 min-w-0">
                          <p className="text-xs text-muted-foreground uppercase tracking-wider mb-1">
                            Connected via {integration.provider}
                          </p>
                          <h3 className="text-lg font-bold text-foreground truncate">
                            {integration.tenant_name || 'Organization Connected'}
                          </h3>
                          <div className="flex items-center gap-3 mt-2 text-xs text-muted-foreground">
                            {integration.connected_at && (
                              <span className="flex items-center gap-1">
                                <Clock className="w-3 h-3" />
                                Connected {new Date(integration.connected_at).toLocaleDateString()}
                              </span>
                            )}
                          </div>
                        </div>
                      </div>
                      
                      {/* Sync Status */}
                      <div className="flex items-center justify-between p-3 bg-secondary/50 rounded-lg mb-4">
                        <div className="flex items-center gap-2">
                          <RefreshCw className="w-4 h-4 text-muted-foreground" />
                          <span className="text-sm text-muted-foreground">Last sync</span>
                        </div>
                        <span className="text-sm font-medium">
                          {integration.last_sync_at 
                            ? new Date(integration.last_sync_at).toLocaleString(undefined, {
                                month: 'short',
                                day: 'numeric',
                                hour: '2-digit',
                                minute: '2-digit'
                              })
                            : 'Never'
                          }
                        </span>
                      </div>
                      
                      {/* Actions */}
                      <div className="flex flex-col gap-3 sm:flex-row">
                        <button
                          onClick={handleSync}
                          disabled={syncing || integration.status !== 'active'}
                          className="flex-1 flex items-center justify-center gap-2 px-4 py-2.5 bg-primary text-primary-foreground rounded-lg font-medium hover:opacity-90 disabled:opacity-50 transition-all"
                        >
                          <RefreshCw className={cn("w-4 h-4", syncing && "animate-spin")} />
                          {syncing ? 'Syncing...' : 'Sync Now'}
                        </button>
                        <button
                          onClick={handleDisconnect}
                          className="w-full sm:w-auto flex items-center justify-center gap-2 px-4 py-2.5 bg-secondary text-muted-foreground rounded-lg font-medium hover:bg-red-100 hover:text-red-700 dark:hover:bg-red-900/30 dark:hover:text-red-400 transition-all"
                        >
                          <Link2Off className="w-4 h-4" />
                          Disconnect
                        </button>
                      </div>
                    </div>
                    
                    <p className="text-xs text-muted-foreground text-center">
                      Only one accounting integration per business is allowed.
                    </p>
                  </div>
                ) : (
                  /* Not Connected State */
                  <div className="space-y-4">
                    <div className="text-center py-4">
                      <Link2Off className="w-12 h-12 mx-auto mb-3 text-muted-foreground/40" />
                      <h3 className="font-semibold text-foreground mb-1">No Integration Connected</h3>
                      <p className="text-sm text-muted-foreground">
                        Connect your accounting software to sync transactions automatically.
                      </p>
                    </div>
                    
                    <div className="space-y-2">
                      {providers.map((provider) => (
                        <div 
                          key={provider.key}
                          className={cn(
                            "flex items-center justify-between p-4 rounded-xl border transition-all",
                            provider.available 
                              ? "bg-secondary/30 border-border hover:border-primary/50 hover:bg-secondary/50" 
                              : "bg-secondary/10 border-border/50 opacity-60"
                          )}
                        >
                          <div className="flex items-center gap-3">
                            {PROVIDER_ICONS[provider.key] ? (
                              <img 
                                src={PROVIDER_ICONS[provider.key]} 
                                alt={provider.display_name} 
                                className={cn("w-10 h-10 rounded-lg", !provider.available && "grayscale")}
                              />
                            ) : (
                              <div className="w-10 h-10 bg-secondary rounded-lg flex items-center justify-center">
                                <Link2 className="w-5 h-5 text-muted-foreground" />
                              </div>
                            )}
                            <div>
                              <p className="font-medium">{provider.display_name}</p>
                              <p className="text-xs text-muted-foreground">
                                {provider.available ? 'Available' : 'Coming Soon'}
                              </p>
                            </div>
                          </div>
                          
                          {provider.available ? (
                            <div className="flex gap-2">
                              <button
                                onClick={() => handleVerifyNango(provider.key)}
                                disabled={connecting}
                                className="px-3 py-2 bg-secondary text-foreground border border-border rounded-lg text-sm font-medium hover:bg-secondary/80 disabled:opacity-50"
                                title="If you completed OAuth but don't see the connection, click to sync from Nango"
                              >
                                <RefreshCw className={cn("w-4 h-4", connecting && "animate-spin")} />
                              </button>
                              <button
                                onClick={() => handleConnect(provider)}
                                disabled={connecting}
                                className="px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
                              >
                                {connecting ? 'Connecting...' : 'Connect'}
                              </button>
                            </div>
                          ) : (
                            <span className="px-3 py-1.5 bg-secondary text-muted-foreground rounded-lg text-xs">
                              Coming Soon
                            </span>
                          )}
                        </div>
                      ))}
                    </div>
                    
                    <p className="text-xs text-muted-foreground text-center pt-2">
                      <RefreshCw className="w-3 h-3 inline-block mr-1" />
                      Click the sync button if you completed OAuth but don't see the connection.
                    </p>
                  </div>
                )}

                {isOverlord ? (
                  <div className="rounded-xl border border-border bg-secondary/20 p-4">
                    <div className="mb-3 flex items-start justify-between gap-3">
                      <div>
                        <h3 className="text-sm font-semibold text-foreground">Agent Tools (MCP)</h3>
                        <p className="text-xs text-muted-foreground">
                          Per-business MCP connections. Tools may be used by Context Studio depending on workspace. Visible to Overlord users only.
                        </p>
                      </div>
                    </div>

                    <div className="space-y-2">
                      {(
                        [
                          { key: 'github_mcp' as const, label: 'GitHub', blurb: 'Repos and pull requests' },
                          { key: 'linear_mcp' as const, label: 'Linear', blurb: 'Issues and project workflow' },
                          { key: 'notion_mcp' as const, label: 'Notion', blurb: 'Docs and databases' },
                        ] as const
                      ).map((item) => {
                        const row = mcpIntegrations?.[item.key];
                        const toolTag: IntendedToolTag =
                          item.key === 'github_mcp' ? 'github' : item.key === 'linear_mcp' ? 'linear' : 'notion';
                        const usedIn: OpsDomain[] = (['engineering', 'finance', 'growth'] as const).filter((d) =>
                          getToolsIntendedForOpsDomain(d).includes(toolTag)
                        );

                        const statusLabel = mcpStatusLabel(row);
                        const connected = statusLabel === 'Connected';
                        const statusDotTone = connected ? 'bg-emerald-500' : statusLabel === 'Error' ? 'bg-red-500' : 'bg-red-500';

                        return (
                          <div
                            key={item.key}
                            className={cn(
                              "rounded-xl border transition-all",
                              "bg-secondary/30 border-border hover:border-primary/30",
                              "p-4"
                            )}
                          >
                            <div className="flex items-start gap-3">
                              <div className="w-10 h-10 bg-secondary rounded-lg flex items-center justify-center flex-shrink-0">
                                <span className="text-sm font-semibold text-muted-foreground">{item.label.slice(0, 1)}</span>
                              </div>

                              <div className="min-w-0 flex-1">
                                <div className="flex items-start justify-between gap-3">
                                  <div className="min-w-0">
                                    <div className="flex items-center gap-2">
                                      <p className="font-medium text-foreground">{item.label}</p>
                                      <span
                                        className={cn("inline-block h-2.5 w-2.5 rounded-full", statusDotTone)}
                                        title={loadingMcpIntegrations ? 'Loading…' : statusLabel}
                                        aria-label={loadingMcpIntegrations ? 'Loading…' : statusLabel}
                                      />
                                    </div>
                                    <p className="text-xs text-muted-foreground">
                                      {item.blurb}
                                    </p>
                                  </div>

                                  <button
                                    type="button"
                                    onClick={() => openMcpModal(item.key)}
                                    disabled={loadingMcpIntegrations || !profile || isCreating}
                                    className="shrink-0 text-[11px] text-muted-foreground hover:text-foreground underline underline-offset-2"
                                    title="Advanced: token/config JSON"
                                  >
                                    Advanced
                                  </button>
                                </div>

                                <div className="mt-2 flex flex-wrap gap-1.5">
                                  {usedIn.map((domain) => (
                                    <span
                                      key={domain}
                                      className="rounded-md border border-border bg-secondary/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground"
                                      title="Workspace where this tool is intended to be used"
                                    >
                                      {domain}
                                    </span>
                                  ))}
                                  {row?.last_validated_at ? (
                                    <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground">
                                      <Clock className="h-3 w-3" />
                                      Validated {new Date(row.last_validated_at).toLocaleDateString()}
                                    </span>
                                  ) : null}
                                  {row?.last_error ? (
                                    <span className="inline-flex items-center gap-1 text-[11px] text-red-600">
                                      <AlertCircle className="h-3 w-3" />
                                      {row.last_error}
                                    </span>
                                  ) : null}
                                </div>
                              </div>
                            </div>

                            <div className="mt-3 grid grid-cols-1 gap-2 sm:flex sm:justify-end">
                              {connected ? (
                                <>
                                  <button
                                    type="button"
                                    onClick={() => validateMcp(item.key)}
                                    disabled={loadingMcpIntegrations || (!row?.has_token && !(row?.config as any)?.installation_id)}
                                    className="w-full sm:w-auto px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
                                  >
                                    Test Connection
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => disconnectMcp(item.key)}
                                    disabled={loadingMcpIntegrations || (!row?.has_token && !(row?.config as any)?.installation_id)}
                                    className="w-full sm:w-auto flex items-center justify-center gap-2 px-4 py-2 bg-secondary text-muted-foreground rounded-lg font-medium hover:bg-red-100 hover:text-red-700 dark:hover:bg-red-900/30 dark:hover:text-red-400 transition-all disabled:opacity-50"
                                  >
                                    <Link2Off className="w-4 h-4" />
                                    Disconnect
                                  </button>
                                </>
                              ) : (
                                <button
                                  type="button"
                                  onClick={() => connectMcpOAuth(item.key)}
                                  disabled={loadingMcpIntegrations || !profile || isCreating}
                                  className="w-full sm:w-auto px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
                                  title="Connect via OAuth"
                                >
                                  Connect
                                </button>
                              )}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                ) : null}
              </motion.div>
            )}

            {activeTab === 'vendors' && (
              <motion.div
                key="vendors"
                initial={{ opacity: 0, x: -10 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, x: 10 }}
                className="space-y-4"
              >
                <p className="text-sm text-muted-foreground">
                  Define vendor patterns to automatically categorize transactions.
                </p>

                {/* Add new vendor */}
                <div className="flex gap-2">
                  <input
                    type="text"
                    value={newVendor.name}
                    onChange={(e) => setNewVendor(prev => ({ ...prev, name: e.target.value }))}
                    className="flex-1 px-4 py-2 bg-secondary/50 border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/50 text-sm"
                    placeholder="Vendor name (e.g., Booking.com)"
                  />
                  <input
                    type="text"
                    value={newVendor.category}
                    onChange={(e) => setNewVendor(prev => ({ ...prev, category: e.target.value }))}
                    className="flex-1 px-4 py-2 bg-secondary/50 border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/50 text-sm"
                    placeholder="Category (e.g., Travel)"
                  />
                  <button
                    onClick={addVendorPattern}
                    disabled={!newVendor.name || !newVendor.category}
                    className="px-4 py-2 bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    <Plus className="w-4 h-4" />
                  </button>
                </div>

                {/* Vendor list */}
                <div className="space-y-2">
                  {Object.entries(formData.vendor_patterns).map(([vendor, category]) => (
                    <div
                      key={vendor}
                      className="flex items-center justify-between px-4 py-3 bg-secondary/50 rounded-lg"
                    >
                      <div className="flex items-center gap-3">
                        <Building2 className="w-4 h-4 text-muted-foreground" />
                        <span className="font-medium">{vendor}</span>
                        <span className="text-muted-foreground">→</span>
                        <span className="px-2 py-0.5 bg-primary/10 text-primary text-sm rounded">
                          {typeof category === 'string' ? category : (category as any).category}
                        </span>
                      </div>
                      <button
                        onClick={() => removeVendorPattern(vendor)}
                        className="p-1.5 hover:bg-destructive/10 text-destructive rounded transition-colors"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </div>
                  ))}
                </div>
              </motion.div>
            )}

            {activeTab === 'workflows' && (
              <motion.div
                key="workflows"
                initial={{ opacity: 0, x: -10 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, x: 10 }}
                className="space-y-4"
              >
                <p className="text-sm text-muted-foreground">
                  Configure approval workflows and thresholds.
                </p>

                <div className="space-y-4">
                  <div className="flex items-center justify-between p-4 bg-secondary/50 rounded-lg">
                    <div>
                      <p className="font-medium">Require Approval</p>
                      <p className="text-sm text-muted-foreground">Tasks above threshold require manual approval</p>
                    </div>
                    <button
                      onClick={() => setFormData(prev => ({
                        ...prev,
                        approval_workflows: {
                          ...prev.approval_workflows,
                          requires_approval: !prev.approval_workflows.requires_approval,
                        },
                      }))}
                      className={cn(
                        "w-12 h-7 rounded-full transition-colors relative",
                        formData.approval_workflows.requires_approval ? "bg-primary" : "bg-secondary"
                      )}
                    >
                      <div className={cn(
                        "absolute top-1 w-5 h-5 bg-white rounded-full shadow transition-transform",
                        formData.approval_workflows.requires_approval ? "translate-x-6" : "translate-x-1"
                      )} />
                    </button>
                  </div>

                  <div>
                    <label className="block text-sm font-medium text-foreground mb-1.5">
                      Approval Threshold (Amount)
                    </label>
                    <div className="relative">
                      <span className="absolute left-4 top-1/2 -translate-y-1/2 text-muted-foreground">£</span>
                      <input
                        type="number"
                        value={formData.approval_workflows.threshold || 1000}
                        onChange={(e) => setFormData(prev => ({
                          ...prev,
                          approval_workflows: {
                            ...prev.approval_workflows,
                            threshold: parseFloat(e.target.value),
                          },
                        }))}
                        className="w-full pl-8 pr-4 py-2.5 bg-secondary/50 border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/50"
                      />
                    </div>
                  </div>
                </div>
              </motion.div>
            )}

            {activeTab === 'patterns' && (
              <motion.div
                key="patterns"
                initial={{ opacity: 0, x: -10 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, x: 10 }}
                className="space-y-4"
              >
                <div className="bg-blue-50 dark:bg-blue-950/30 border border-blue-200 dark:border-blue-900 rounded-lg p-4">
                  <div className="flex items-start gap-3">
                    <AlertCircle className="w-5 h-5 text-blue-500 mt-0.5" />
                    <div>
                      <p className="font-medium text-blue-700 dark:text-blue-300">Auto-Learning Patterns</p>
                      <p className="text-sm text-blue-600 dark:text-blue-400">
                        Context patterns are automatically learned from your verification decisions.
                      </p>
                    </div>
                  </div>
                </div>
              </motion.div>
            )}
          </AnimatePresence>
        </div>

        <AnimatePresence>
          {mcpModal.open ? (
            <motion.div
              key="mcp-modal"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              className="fixed inset-0 z-[60] bg-black/50 backdrop-blur-sm flex items-center justify-center p-4"
              onClick={() => setMcpModal({ open: false, provider: null, token: '', configJson: '{}' })}
            >
              <motion.div
                initial={{ scale: 0.98, opacity: 0 }}
                animate={{ scale: 1, opacity: 1 }}
                exit={{ scale: 0.98, opacity: 0 }}
                onClick={(e) => e.stopPropagation()}
                className="w-full max-w-2xl rounded-2xl border border-border bg-card shadow-2xl overflow-hidden"
              >
                <div className="px-6 py-4 border-b border-border flex items-center justify-between">
                  <div>
                    <h3 className="text-sm font-semibold text-foreground">MCP Integration Settings</h3>
                    <p className="text-xs text-muted-foreground">
                      Provider: <span className="font-mono">{mcpModal.provider}</span>
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setMcpModal({ open: false, provider: null, token: '', configJson: '{}' })}
                    className="p-2 hover:bg-secondary rounded-lg transition-colors"
                    aria-label="Close"
                  >
                    <X className="w-4 h-4 text-muted-foreground" />
                  </button>
                </div>

                <div className="px-6 py-4 space-y-4">
                  <div>
                    <label className="block text-xs font-semibold text-foreground mb-1">Token (advanced)</label>
                    <p className="text-[11px] text-muted-foreground mb-2">
                      Usually not needed. Prefer using the Connect button (OAuth). Leave blank to keep existing token. Stored server-side (encrypted) per business.
                    </p>
                    <input
                      value={mcpModal.token}
                      onChange={(e) => setMcpModal((prev) => ({ ...prev, token: e.target.value }))}
                      placeholder="Optional token"
                      className="w-full px-4 py-2 bg-secondary/50 border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/50 text-sm font-mono"
                    />
                  </div>

                  <div>
                    <label className="block text-xs font-semibold text-foreground mb-1">Config (JSON)</label>
                    <textarea
                      value={mcpModal.configJson}
                      onChange={(e) => setMcpModal((prev) => ({ ...prev, configJson: e.target.value }))}
                      rows={8}
                      className="w-full px-4 py-2 bg-secondary/50 border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/50 text-sm font-mono"
                    />
                  </div>
                </div>

                <div className="px-6 py-4 border-t border-border flex items-center justify-end gap-3">
                  <button
                    type="button"
                    onClick={() => setMcpModal({ open: false, provider: null, token: '', configJson: '{}' })}
                    className="px-4 py-2 text-muted-foreground hover:text-foreground transition-colors"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    onClick={saveMcpModal}
                    className="px-6 py-2 bg-primary text-primary-foreground rounded-lg hover:bg-primary/90"
                  >
                    Save
                  </button>
                </div>
              </motion.div>
            </motion.div>
          ) : null}
        </AnimatePresence>

        {/* Footer */}
        <div className="px-6 py-4 border-t border-border flex items-center justify-end gap-3">
          <button
            onClick={onClose}
            className="px-4 py-2 text-muted-foreground hover:text-foreground transition-colors"
          >
            Cancel
          </button>
          <button
            onClick={handleSave}
            disabled={!formData.name || saving}
            className="flex items-center gap-2 px-6 py-2 bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {saving ? (
              <>
                <div className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                Saving...
              </>
            ) : (
              <>
                <Save className="w-4 h-4" />
                {isCreating ? 'Create Profile' : 'Save Changes'}
              </>
            )}
          </button>
        </div>
      </motion.div>
    </motion.div>
  );
}
