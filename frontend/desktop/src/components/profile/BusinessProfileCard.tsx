import React from 'react';
import { cn } from '@/lib/utils';
import {
  Building2,
  Users,
  FileCheck,
  Settings,
  ChevronRight,
  Activity,
  Clock,
  Link2,
  Link2Off,
  AlertCircle,
  CheckCircle2
} from 'lucide-react';
import { motion } from 'framer-motion';
import { PROVIDER_ICONS } from '@/lib/types/integration';

// Integration status for business profiles
export interface ProfileIntegration {
  provider: string;
  status: 'active' | 'expired' | 'error' | 'disconnected' | 'pending';
  tenant_name?: string;
  last_sync_at?: string;
}

export interface BusinessProfile {
  id: string;
  name: string;
  industry?: string;
  metadata: {
    size?: string;
    location?: string;
    [key: string]: any;
  };
  vendor_patterns: Record<string, string | object>;
  approval_workflows: {
    threshold?: number;
    requires_approval?: boolean;
    approvers?: string[];
    auto_approve_categories?: string[];
  };
  entity_mappings: Record<string, object>;
  context_patterns: Record<string, object>;
  created_at: string;
  updated_at: string;
  version: number;
  task_count?: number;
  approved_count?: number;
  rejected_count?: number;
  // Integration info
  integration?: ProfileIntegration | null;
  integrations?: ProfileIntegration[] | null;
}

interface BusinessProfileCardProps {
  profile: BusinessProfile;
  isSelected?: boolean;
  onClick?: () => void;
  onSettings?: () => void;
}

const PROFILE_PROVIDER_LABELS: Record<string, string> = {
  stimulir_ledger: 'Stimulir Ledger',
  xero: 'Xero',
  quickbooks: 'QuickBooks',
  free_agent: 'FreeAgent',
  truelayer: 'TrueLayer',
  attio: 'Attio',
  stripe: 'Stripe',
  gmail: 'Gmail',
  outlook: 'Outlook',
  github_mcp: 'GitHub',
  linear_mcp: 'Linear',
  notion_mcp: 'Notion',
};

export function getActiveProfileIntegrations(profile: BusinessProfile): ProfileIntegration[] {
  const rows = Array.isArray(profile.integrations) ? profile.integrations : [];
  const activeRows = rows.filter((row) => row && row.status === 'active');
  if (activeRows.length > 0) return activeRows;
  return profile.integration && profile.integration.status === 'active' ? [profile.integration] : [];
}

export function getProfileIntegrationLabel(provider: string): string {
  return PROFILE_PROVIDER_LABELS[provider] || provider.replace(/_/g, ' ').replace(/\bmcp\b/gi, '').trim();
}

export function getProfileIntegrationDisplayName(integration: ProfileIntegration): string {
  return String(integration.tenant_name || getProfileIntegrationLabel(integration.provider)).trim();
}

function IntegrationStackLogo({
  integration,
  className,
  style,
}: {
  integration: ProfileIntegration;
  className?: string;
  style?: React.CSSProperties;
}) {
  const iconSrc = PROVIDER_ICONS[integration.provider];
  const fallback = getProfileIntegrationLabel(integration.provider).charAt(0).toUpperCase() || '?';

  return (
    <div
      className={cn(
        'flex h-9 w-9 items-center justify-center rounded-full border border-background bg-card shadow-sm overflow-hidden',
        className,
      )}
      style={style}
      title={getProfileIntegrationDisplayName(integration)}
    >
      {iconSrc ? (
        <img src={iconSrc} alt={integration.provider} className="h-full w-full object-contain bg-card p-1.5" />
      ) : (
        <span className="text-xs font-semibold text-foreground">{fallback}</span>
      )}
    </div>
  );
}

export function ConnectedIntegrationStack({
  integrations,
  className,
  size = 'md',
}: {
  integrations: ProfileIntegration[];
  className?: string;
  size?: 'sm' | 'md';
}) {
  const visible = integrations.slice(0, 4);
  const extra = integrations.length - visible.length;
  const itemSizeClass = size === 'sm' ? 'h-8 w-8' : 'h-9 w-9';
  const overlapClass = size === 'sm' ? '-ml-2.5' : '-ml-3';

  return (
    <div className={cn('flex items-center', className)}>
      {visible.map((integration, index) => (
        <IntegrationStackLogo
          key={`${integration.provider}-${index}`}
          integration={integration}
          className={cn('relative', itemSizeClass, index > 0 && overlapClass)}
          style={{ zIndex: visible.length - index }}
        />
      ))}
      {extra > 0 ? (
        <div
          className={cn(
            'relative flex items-center justify-center rounded-full border border-background bg-primary/10 text-xs font-semibold text-primary shadow-sm',
            itemSizeClass,
            overlapClass,
          )}
          style={{ zIndex: 0 }}
          title={`${extra} more connected integration${extra === 1 ? '' : 's'}`}
        >
          +{extra}
        </div>
      ) : null}
    </div>
  );
}

export function BusinessProfileCard({ profile, isSelected, onClick, onSettings }: BusinessProfileCardProps) {
  const vendorCount = Object.keys(profile.vendor_patterns || {}).length;
  const patternCount = Object.keys(profile.context_patterns || {}).length;
  const activeIntegrations = getActiveProfileIntegrations(profile);
  const connectedSummary = activeIntegrations.map(getProfileIntegrationDisplayName).join(' · ');

  return (
    <motion.div
      whileHover={{ scale: 1.02 }}
      whileTap={{ scale: 0.98 }}
      onClick={onClick}
      className={cn(
        "bg-card border rounded-xl p-5 cursor-pointer transition-all",
        isSelected
          ? "border-primary ring-2 ring-primary/20 shadow-lg"
          : "border-border hover:border-primary/50 hover:shadow-md"
      )}
    >
      {/* Header */}
      <div className="flex items-start justify-between mb-4">
        <div className="flex items-center gap-3">
          <div className="p-2.5 bg-primary/10 rounded-lg">
            <Building2 className="w-6 h-6 text-primary" />
          </div>
          <div>
            <h3 className="font-semibold text-foreground text-lg">{profile.name}</h3>
            {profile.industry && (
              <p className="text-sm text-muted-foreground">{profile.industry}</p>
            )}
          </div>
        </div>
        <button
          onClick={(e) => { e.stopPropagation(); onSettings?.(); }}
          className="p-2 hover:bg-secondary rounded-lg transition-colors"
        >
          <Settings className="w-4 h-4 text-muted-foreground" />
        </button>
      </div>

      {/* Integration Status Badge */}
      {activeIntegrations.length > 0 ? (
        <div className="flex items-center gap-3 px-3 py-2 rounded-lg mb-4 border bg-green-50 border-green-200 dark:bg-green-900/20 dark:border-green-800">
          <ConnectedIntegrationStack integrations={activeIntegrations} />
          <div className="flex-1 min-w-0">
            <p className="text-xs font-medium truncate">
              {activeIntegrations.length === 1
                ? getProfileIntegrationDisplayName(activeIntegrations[0])
                : `${activeIntegrations.length} connected integrations`}
            </p>
            <p className="text-[10px] text-muted-foreground truncate">
              {activeIntegrations.length === 1 ? 'Connected' : connectedSummary}
            </p>
          </div>
          <CheckCircle2 className="w-4 h-4 text-green-600 flex-shrink-0" />
        </div>
      ) : profile.integration ? (
        <div className={cn(
          "flex items-center gap-2 px-3 py-2 rounded-lg mb-4 border",
          profile.integration.status === 'active'
            ? "bg-green-50 border-green-200 dark:bg-green-900/20 dark:border-green-800"
            : profile.integration.status === 'expired'
              ? "bg-yellow-50 border-yellow-200 dark:bg-yellow-900/20 dark:border-yellow-800"
              : profile.integration.status === 'error'
                ? "bg-red-50 border-red-200 dark:bg-red-900/20 dark:border-red-800"
                : "bg-slate-50 border-slate-200 dark:bg-slate-800 dark:border-slate-700"
        )}>
          {PROVIDER_ICONS[profile.integration.provider] ? (
            <img
              src={PROVIDER_ICONS[profile.integration.provider]}
              alt={profile.integration.provider}
              className="w-5 h-5"
            />
          ) : (
            <Link2 className="w-4 h-4 text-muted-foreground" />
          )}
          <div className="flex-1 min-w-0">
            <p className="text-xs font-medium capitalize truncate">
              {getProfileIntegrationDisplayName(profile.integration)}
            </p>
            <p className="text-[10px] text-muted-foreground capitalize">
              {profile.integration.status === 'active' ? 'Connected' : profile.integration.status}
            </p>
          </div>
          {profile.integration.status === 'active' && (
            <CheckCircle2 className="w-4 h-4 text-green-600 flex-shrink-0" />
          )}
          {profile.integration.status === 'expired' && (
            <AlertCircle className="w-4 h-4 text-yellow-600 flex-shrink-0" />
          )}
          {profile.integration.status === 'error' && (
            <AlertCircle className="w-4 h-4 text-red-600 flex-shrink-0" />
          )}
        </div>
      ) : (
        <div className="flex items-center gap-2 px-3 py-2 rounded-lg mb-4 border border-dashed border-slate-300 dark:border-slate-600 bg-slate-50/50 dark:bg-slate-800/50">
          <Link2Off className="w-4 h-4 text-muted-foreground" />
          <p className="text-xs text-muted-foreground">No accounting integration</p>
        </div>
      )}

      {/* Stats */}
      <div className="grid grid-cols-3 gap-3 mb-4">
        <div className="bg-secondary/50 rounded-lg p-3 text-center">
          <FileCheck className="w-4 h-4 mx-auto mb-1 text-blue-500" />
          <p className="text-lg font-semibold text-foreground">{profile.task_count || 0}</p>
          <p className="text-xs text-muted-foreground">Tasks</p>
        </div>
        <div className="bg-secondary/50 rounded-lg p-3 text-center">
          <Users className="w-4 h-4 mx-auto mb-1 text-purple-500" />
          <p className="text-lg font-semibold text-foreground">{vendorCount}</p>
          <p className="text-xs text-muted-foreground">Vendors</p>
        </div>
        <div className="bg-secondary/50 rounded-lg p-3 text-center">
          <Activity className="w-4 h-4 mx-auto mb-1 text-green-500" />
          <p className="text-lg font-semibold text-foreground">{patternCount}</p>
          <p className="text-xs text-muted-foreground">Patterns</p>
        </div>
      </div>

      {/* Metadata */}
      {(profile.metadata?.size || profile.metadata?.location) && (
        <div className="flex items-center gap-4 text-sm text-muted-foreground mb-4">
          {profile.metadata?.size && (
            <span className="flex items-center gap-1">
              <Users className="w-3.5 h-3.5" />
              {profile.metadata.size}
            </span>
          )}
          {profile.metadata?.location && (
            <span className="flex items-center gap-1">
              <Building2 className="w-3.5 h-3.5" />
              {profile.metadata.location}
            </span>
          )}
        </div>
      )}

      {/* Footer */}
      <div className="flex items-center justify-between pt-3 border-t border-border">
        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          <Clock className="w-3.5 h-3.5" />
          <span>Updated {formatDate(profile.updated_at)}</span>
        </div>
        <ChevronRight className="w-4 h-4 text-muted-foreground" />
      </div>
    </motion.div>
  );
}

function formatDate(dateString: string) {
  const date = new Date(dateString);
  const now = new Date();
  const diffMs = now.getTime() - date.getTime();
  const diffDays = Math.floor(diffMs / (1000 * 60 * 60 * 24));

  if (diffDays === 0) return 'today';
  if (diffDays === 1) return 'yesterday';
  if (diffDays < 7) return `${diffDays} days ago`;
  return date.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });
}
