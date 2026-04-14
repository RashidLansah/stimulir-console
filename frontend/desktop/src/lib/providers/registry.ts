/**
 * Provider Registry
 *
 * Single source of truth for all integration provider metadata:
 * logos, colors, labels, categories, and display attributes.
 * Used by ext-app cards, mini-components, pinned context, and govern views.
 */

export type ProviderCategory = 'accounting' | 'banking' | 'revenue' | 'crm' | 'mail' | 'internal';

export interface ProviderMeta {
  id: string;
  name: string;
  shortName: string;
  category: ProviderCategory;
  logo: string;
  /** Brand color as Tailwind class (bg-*) */
  brandBg: string;
  /** Brand color as Tailwind text class */
  brandText: string;
  /** Subtle brand background for cards */
  brandBgSoft: string;
  /** Border accent */
  brandBorder: string;
  /** Provider description */
  description: string;
  /** What data this provider surfaces */
  dataTypes: string[];
}

export const PROVIDER_REGISTRY: Record<string, ProviderMeta> = {
  xero: {
    id: 'xero',
    name: 'Xero',
    shortName: 'Xero',
    category: 'accounting',
    logo: '/assets/integrations/xero.svg',
    brandBg: 'bg-[#13B5EA]',
    brandText: 'text-[#13B5EA]',
    brandBgSoft: 'bg-[#13B5EA]/10',
    brandBorder: 'border-[#13B5EA]/30',
    description: 'Bank feeds, bills and invoices',
    dataTypes: ['invoices', 'bank_transactions', 'contacts', 'payments'],
  },
  quickbooks: {
    id: 'quickbooks',
    name: 'QuickBooks',
    shortName: 'QB',
    category: 'accounting',
    logo: '/assets/integrations/quickbooks.svg',
    brandBg: 'bg-[#2CA01C]',
    brandText: 'text-[#2CA01C]',
    brandBgSoft: 'bg-[#2CA01C]/10',
    brandBorder: 'border-[#2CA01C]/30',
    description: 'Banking, bills and invoices',
    dataTypes: ['invoices', 'bank_transactions', 'expenses', 'payments'],
  },
  free_agent: {
    id: 'free_agent',
    name: 'FreeAgent',
    shortName: 'FA',
    category: 'accounting',
    logo: '/assets/integrations/free-agent.svg',
    brandBg: 'bg-[#049C9A]',
    brandText: 'text-[#049C9A]',
    brandBgSoft: 'bg-[#049C9A]/10',
    brandBorder: 'border-[#049C9A]/30',
    description: 'Transactions, bills and expenses',
    dataTypes: ['invoices', 'bank_transactions', 'expenses'],
  },
  truelayer: {
    id: 'truelayer',
    name: 'TrueLayer',
    shortName: 'TL',
    category: 'banking',
    logo: '/assets/integrations/truelayer.png',
    brandBg: 'bg-[#232946]',
    brandText: 'text-[#232946]',
    brandBgSoft: 'bg-[#232946]/10',
    brandBorder: 'border-[#232946]/30',
    description: 'Open banking bank feeds',
    dataTypes: ['bank_accounts', 'bank_transactions', 'balances'],
  },
  plaid: {
    id: 'plaid',
    name: 'Plaid',
    shortName: 'Plaid',
    category: 'banking',
    logo: '/assets/integrations/plaid.svg',
    brandBg: 'bg-[#0A85EA]',
    brandText: 'text-[#0A85EA]',
    brandBgSoft: 'bg-[#0A85EA]/10',
    brandBorder: 'border-[#0A85EA]/30',
    description: 'Open banking via Plaid Link',
    dataTypes: ['bank_accounts', 'bank_transactions', 'balances'],
  },
  stripe: {
    id: 'stripe',
    name: 'Stripe',
    shortName: 'Stripe',
    category: 'revenue',
    logo: '/assets/integrations/stripe.svg',
    brandBg: 'bg-[#635BFF]',
    brandText: 'text-[#635BFF]',
    brandBgSoft: 'bg-[#635BFF]/10',
    brandBorder: 'border-[#635BFF]/30',
    description: 'Business billing and payments',
    dataTypes: ['invoices', 'charges', 'subscriptions', 'customers'],
  },
  attio: {
    id: 'attio',
    name: 'Attio',
    shortName: 'Attio',
    category: 'crm',
    logo: '/assets/integrations/attio.svg',
    brandBg: 'bg-[#5046E5]',
    brandText: 'text-[#5046E5]',
    brandBgSoft: 'bg-[#5046E5]/10',
    brandBorder: 'border-[#5046E5]/30',
    description: 'CRM and contact management',
    dataTypes: ['contacts', 'companies', 'deals', 'notes'],
  },
  gmail: {
    id: 'gmail',
    name: 'Gmail',
    shortName: 'Gmail',
    category: 'mail',
    logo: '/assets/integrations/gmail.svg',
    brandBg: 'bg-[#EA4335]',
    brandText: 'text-[#EA4335]',
    brandBgSoft: 'bg-[#EA4335]/10',
    brandBorder: 'border-[#EA4335]/30',
    description: 'Mailbox sync and attachment capture',
    dataTypes: ['emails', 'attachments'],
  },
  outlook: {
    id: 'outlook',
    name: 'Outlook',
    shortName: 'Outlook',
    category: 'mail',
    logo: '/assets/integrations/outlook.svg',
    brandBg: 'bg-[#0078D4]',
    brandText: 'text-[#0078D4]',
    brandBgSoft: 'bg-[#0078D4]/10',
    brandBorder: 'border-[#0078D4]/30',
    description: 'Mailbox sync and attachment capture',
    dataTypes: ['emails', 'attachments'],
  },
  google_workspace: {
    id: 'google_workspace',
    name: 'Google Workspace',
    shortName: 'Google',
    category: 'mail',
    logo: '/assets/integrations/google.svg',
    brandBg: 'bg-[#4285F4]',
    brandText: 'text-[#4285F4]',
    brandBgSoft: 'bg-[#4285F4]/10',
    brandBorder: 'border-[#4285F4]/30',
    description: 'Gmail, Calendar, Sheets and Docs',
    dataTypes: ['emails', 'calendar', 'spreadsheets', 'documents'],
  },
  github_mcp: {
    id: 'github_mcp',
    name: 'GitHub',
    shortName: 'GitHub',
    category: 'internal',
    logo: '/assets/integrations/github.svg',
    brandBg: 'bg-[#181717]',
    brandText: 'text-[#181717]',
    brandBgSoft: 'bg-[#181717]/10',
    brandBorder: 'border-[#181717]/20',
    description: 'Repositories, pull requests and issues',
    dataTypes: ['repos', 'pull_requests', 'issues'],
  },
  linear_mcp: {
    id: 'linear_mcp',
    name: 'Linear',
    shortName: 'Linear',
    category: 'internal',
    logo: '/assets/integrations/linear.svg',
    brandBg: 'bg-[#5E6AD2]',
    brandText: 'text-[#5E6AD2]',
    brandBgSoft: 'bg-[#5E6AD2]/10',
    brandBorder: 'border-[#5E6AD2]/20',
    description: 'Issues and project workflow',
    dataTypes: ['issues', 'projects', 'cycles'],
  },
  notion_mcp: {
    id: 'notion_mcp',
    name: 'Notion',
    shortName: 'Notion',
    category: 'internal',
    logo: '/assets/integrations/notion.svg',
    brandBg: 'bg-[#111111]',
    brandText: 'text-[#111111]',
    brandBgSoft: 'bg-[#111111]/10',
    brandBorder: 'border-[#111111]/20',
    description: 'Docs and databases',
    dataTypes: ['pages', 'databases', 'docs'],
  },
  stimulir_ledger: {
    id: 'stimulir_ledger',
    name: 'Stimulir Ledger',
    shortName: 'Ledger',
    category: 'internal',
    logo: '/icon-48.png',
    brandBg: 'bg-primary',
    brandText: 'text-primary',
    brandBgSoft: 'bg-primary/10',
    brandBorder: 'border-primary/30',
    description: 'Internal chart of accounts and VAT workflow',
    dataTypes: ['journal_entries', 'chart_of_accounts', 'vat'],
  },
};

/** Look up a provider, returning a fallback for unknown providers. */
export function getProvider(providerId: string): ProviderMeta {
  const normalized = providerId.toLowerCase().replace(/[-\s]/g, '_');
  return PROVIDER_REGISTRY[normalized] ?? {
    id: normalized,
    name: providerId,
    shortName: providerId.slice(0, 4),
    category: 'internal' as ProviderCategory,
    logo: '/icon-48.png',
    brandBg: 'bg-secondary',
    brandText: 'text-foreground',
    brandBgSoft: 'bg-secondary/50',
    brandBorder: 'border-border',
    description: '',
    dataTypes: [],
  };
}

/** Get all providers in a category. */
export function getProvidersByCategory(category: ProviderCategory): ProviderMeta[] {
  return Object.values(PROVIDER_REGISTRY).filter((p) => p.category === category);
}

// ── Status styling ──────────────────────────────────────────────────────

export type ConnectionStatus = 'connected' | 'active' | 'expired' | 'error' | 'disconnected' | 'not_connected';

export const CONNECTION_STATUS_STYLES: Record<ConnectionStatus, {
  bg: string;
  text: string;
  border: string;
  label: string;
  dot: string;
}> = {
  connected: { bg: 'bg-emerald-50', text: 'text-emerald-700', border: 'border-emerald-200', label: 'Connected', dot: 'bg-emerald-500' },
  active: { bg: 'bg-emerald-50', text: 'text-emerald-700', border: 'border-emerald-200', label: 'Connected', dot: 'bg-emerald-500' },
  expired: { bg: 'bg-amber-50', text: 'text-amber-700', border: 'border-amber-200', label: 'Needs Re-auth', dot: 'bg-amber-500' },
  error: { bg: 'bg-rose-50', text: 'text-rose-700', border: 'border-rose-200', label: 'Error', dot: 'bg-rose-500' },
  disconnected: { bg: 'bg-slate-50', text: 'text-slate-600', border: 'border-slate-200', label: 'Disconnected', dot: 'bg-slate-400' },
  not_connected: { bg: 'bg-slate-50', text: 'text-slate-500', border: 'border-slate-200', label: 'Not Connected', dot: 'bg-slate-300' },
};

// ── Task type styling ───────────────────────────────────────────────────

export type TaskTypeKey = 'invoice' | 'expense' | 'reconciliation' | 'bank_transaction' | 'engineering_linear_issue' | 'growth_radar_scan' | 'growth_experiment_run';

export const TASK_TYPE_STYLES: Record<string, {
  label: string;
  bg: string;
  text: string;
  border: string;
  icon: string;
}> = {
  invoice: { label: 'Invoice', bg: 'bg-blue-50', text: 'text-blue-700', border: 'border-blue-200', icon: 'FileText' },
  expense: { label: 'Expense', bg: 'bg-orange-50', text: 'text-orange-700', border: 'border-orange-200', icon: 'Receipt' },
  reconciliation: { label: 'Reconciliation', bg: 'bg-purple-50', text: 'text-purple-700', border: 'border-purple-200', icon: 'GitCompare' },
  bank_transaction: { label: 'Bank Transaction', bg: 'bg-teal-50', text: 'text-teal-700', border: 'border-teal-200', icon: 'Landmark' },
  engineering_linear_issue: { label: 'Linear Issue', bg: 'bg-indigo-50', text: 'text-indigo-700', border: 'border-indigo-200', icon: 'Code' },
  growth_radar_scan: { label: 'Radar Scan', bg: 'bg-pink-50', text: 'text-pink-700', border: 'border-pink-200', icon: 'Radio' },
  growth_experiment_run: { label: 'Experiment', bg: 'bg-cyan-50', text: 'text-cyan-700', border: 'border-cyan-200', icon: 'FlaskConical' },
};

export function getTaskTypeStyle(taskType: string) {
  return TASK_TYPE_STYLES[taskType] ?? {
    label: taskType.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase()),
    bg: 'bg-secondary',
    text: 'text-foreground',
    border: 'border-border',
    icon: 'ClipboardList',
  };
}

// ── Domain styling ──────────────────────────────────────────────────────

export const DOMAIN_STYLES: Record<string, {
  label: string;
  bg: string;
  text: string;
  border: string;
}> = {
  finance: { label: 'Finance', bg: 'bg-primary/10', text: 'text-primary', border: 'border-primary/30' },
  finance_ops: { label: 'Finance', bg: 'bg-primary/10', text: 'text-primary', border: 'border-primary/30' },
  growth: { label: 'Growth', bg: 'bg-pink-50', text: 'text-pink-700', border: 'border-pink-200' },
  growth_ops: { label: 'Growth', bg: 'bg-pink-50', text: 'text-pink-700', border: 'border-pink-200' },
  engineering: { label: 'Engineering', bg: 'bg-indigo-50', text: 'text-indigo-700', border: 'border-indigo-200' },
  engineering_ops: { label: 'Engineering', bg: 'bg-indigo-50', text: 'text-indigo-700', border: 'border-indigo-200' },
};
