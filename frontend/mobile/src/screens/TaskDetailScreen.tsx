import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  ActivityIndicator,
  Image,
  KeyboardAvoidingView,
  Linking,
  Modal,
  Platform,
  Pressable,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
  useWindowDimensions,
} from 'react-native';
import { useNavigation, useRoute } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import type { RouteProp } from '@react-navigation/native';

import type { OpsDomain } from '../lib/ops-domain';
import type { RootStackParamList } from '../navigation/types';
import type {
  AuditVideoEntry,
  GrowthArtifact,
  GrowthSignalInsight,
  Task,
  TaskExecutionDetail,
  TaskExecutionFlowStep,
  WorkerFlowSection,
} from '../types/api';
import {
  analyzeGrowthSignals,
  completeBrowserContextTakeover,
  createDocumentAccessUrl,
  executeCapability,
  getBankStatementJob,
  startBrowserContextTakeover,
  dismissGrowthSignal,
  fetchGrowthArtifacts,
  fetchTaskExecutionDetail,
  fetchTaskById,
  getGrowthLead,
  getGrowthSignal,
  getGrowthSignalInsight,
  qualifyGrowthSignal,
  unqualifyGrowthLead,
  updateGrowthLead,
  updateGrowthLeadStage,
  updateGrowthSignal,
  updateTaskDetails,
  updateTaskStatus,
  type DocumentAccessUrlResponse,
} from '../lib/api';
import { buildGovernCapabilityScope } from '../lib/capabilities';
import { fixturesEnabled, getFixtureTaskById } from '../lib/parity-fixtures';
import { mapGrowthBoardCardToTask, mapLeadToGrowthBoardCard, mapSignalToGrowthBoardCard } from '../lib/growth-board-mapper';
import { useOpsWorkspace } from '../state/ops-domain';
import { useProfiles } from '../state/profile';
import { MobileActionBar } from '../components/mobile/MobileActionBar';
import { MobileBottomTabs, type BottomTabKey } from '../components/mobile/MobileBottomTabs';
import { Icon, type IconName } from '../components/mobile/Icon';
import { colors, radii, spacing, typography } from '../lib/theme';
import { isGovernModeEnabled } from '../lib/govern-mode';

type Nav = NativeStackNavigationProp<RootStackParamList>;
type R = RouteProp<RootStackParamList, 'TaskDetail'>;

type MobileEntityRef =
  | { kind: 'task'; id: string }
  | { kind: 'growth-signal'; id: string }
  | { kind: 'growth-lead'; id: string };

type DetailFieldRow = {
  key: string;
  label: string;
  value: string;
  icon?: IconName;
  valueTone?: 'default' | 'urgent' | 'high' | 'normal' | 'low' | 'muted';
};

type ToolItem = {
  id: string;
  name: string;
  handle: string;
  desc: string;
  icon: IconName;
};

type ExecutionStepRow = {
  key: string;
  stepNumber: number;
  label: string;
  summary: string;
  outcome: string;
  timestamp?: string | null;
};

type ExecutionWorkerSectionRow = {
  key: string;
  workerLabel: string;
  sourceLabel: string | null;
  rows: ExecutionStepRow[];
  videos: AuditVideoEntry[];
};

type TaskDetailsWorkspace = 'finance' | 'engineering' | 'growth-lead' | 'growth-signal' | 'growth-other' | 'legal';

type TaskEditFormState = {
  summary: string;
  amount: string;
  currency: string;
  vendor: string;
  category: string;
  date: string;
  description: string;
  invoiceNumber: string;
  dueOn: string;
  tax: string;
  taxCode: string;
  vatNumber: string;
  leadName: string;
  leadCompany: string;
  leadTitle: string;
  leadEmail: string;
  leadLinkedinUrl: string;
  leadStage: string;
  leadNotes: string;
};

const GROWTH_LEAD_STAGE_OPTIONS = ['qualified', 'contacted', 'engaged', 'demo', 'converted', 'lost'] as const;

function parseMobileEntityId(raw: string): MobileEntityRef {
  const value = String(raw || '').trim();
  if (!value) return { kind: 'task', id: '' };

  const idx = value.indexOf(':');
  if (idx === -1) return { kind: 'task', id: value };

  const prefix = value.slice(0, idx);
  const id = value.slice(idx + 1);
  if (prefix === 'growth-signal') return { kind: 'growth-signal', id };
  if (prefix === 'growth-lead') return { kind: 'growth-lead', id };
  return { kind: 'task', id: value };
}

function clamp(score: number | null | undefined) {
  const v = typeof score === 'number' ? Math.round(score) : 0;
  return Math.max(0, Math.min(100, v));
}

type ManagedAuthProvider = 'xero' | 'google' | 'unknown';

function normalizeManagedAuthProvider(value: unknown): ManagedAuthProvider {
  const normalized = String(value || '').trim().toLowerCase();
  if (normalized === 'xero' || normalized === 'google') return normalized;
  return 'unknown';
}

function inferManagedAuthProvider(params: {
  explicitProvider?: unknown;
  authProbeFinalUrl?: unknown;
  needsContextReason?: unknown;
  taskType?: unknown;
}): ManagedAuthProvider {
  const explicit = normalizeManagedAuthProvider(params.explicitProvider);
  if (explicit !== 'unknown') return explicit;

  const probeUrl = String(params.authProbeFinalUrl || '').trim().toLowerCase();
  if (probeUrl.includes('accounts.google.com') || probeUrl.includes('mail.google.com') || probeUrl.includes('calendar.google.com')) {
    return 'google';
  }
  if (probeUrl.includes('xero.com')) {
    return 'xero';
  }

  const reason = String(params.needsContextReason || '').trim().toLowerCase();
  if (reason.includes('gmail') || reason.includes('calendar') || reason.includes('google')) {
    return 'google';
  }
  if (reason.includes('xero')) {
    return 'xero';
  }

  const taskType = String(params.taskType || '').trim().toLowerCase();
  if (taskType === 'bank_transaction') return 'google';
  if (taskType === 'bookkeeping' || taskType === 'reconciliation') return 'xero';

  return 'unknown';
}

function providerDisplayName(provider: ManagedAuthProvider): string {
  if (provider === 'google') return 'Google';
  if (provider === 'xero') return 'Xero';
  return 'Session';
}

function isAuthBlockedReason(value: unknown): boolean {
  const reason = String(value || '').trim().toLowerCase();
  return reason === 'login_wall' || reason === 'waf_block' || reason === 'policy_login_blocked';
}

function amountLabel(task: Task): string {
  const ed = (task.extracted_data || {}) as Record<string, unknown>;
  const raw = ed.amount ?? ed.total_amount ?? ed.transaction_amount ?? ed.deal_value;
  const curRaw = ed.currency ?? ed.currency_code ?? 'GBP';
  const amount = typeof raw === 'number' ? raw : Number(raw || 0);
  const currency = typeof curRaw === 'string' ? curRaw.toUpperCase() : 'GBP';
  const sym = currency === 'USD' ? '$' : currency === 'EUR' ? 'EUR ' : '£';
  if (!Number.isFinite(amount) || amount === 0) return '';
  return `${sym} ${amount.toFixed(2)}`;
}

function formatDateTime(value?: string | null): string {
  if (!value) return '';
  const dt = new Date(value);
  if (!Number.isFinite(+dt)) return String(value);
  const date = dt.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
  const time = dt.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit', hour12: false });
  return `${date}, ${time}`;
}

function statusLabel(status: string): string {
  const s = String(status || '').toLowerCase();
  if (s === 'needs_context') return 'Needs Context';
  if (s === 'needs_human') return 'Needs Human';
  return s.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

function statusPillColors(status: string): { bg: string; text: string } {
  const s = String(status || '').toLowerCase();
  if (s === 'approved' || s === 'completed') return { bg: '#d9fbe8', text: '#008236' };
  if (s === 'rejected' || s === 'failed') return { bg: '#fee2e2', text: '#c10007' };
  if (s === 'needs_context' || s === 'needs_human') return { bg: '#fef9c2', text: '#92400e' };
  return { bg: '#fef3c7', text: '#8a4b10' };
}

function titleCaseFromSnake(value: string) {
  return value
    .replace(/_/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

function formatFieldValue(value: unknown): string {
  if (value == null) return '';
  if (typeof value === 'string') return value;
  if (typeof value === 'number') return Number.isFinite(value) ? String(value) : '';
  if (typeof value === 'boolean') return String(value);
  try {
    const json = JSON.stringify(value);
    return json.length > 120 ? `${json.slice(0, 117)}...` : json;
  } catch {
    return String(value);
  }
}

type GrowthSourceSignalSnapshot = {
  id?: string;
  author?: string;
  platform?: string;
  title?: string;
  content?: string;
  sourceUrl?: string;
  authorProfileUrl?: string;
  authorTitle?: string;
  authorCompany?: string;
  painPoints?: string[];
};

function nonEmptyText(value: unknown): string | null {
  if (typeof value !== 'string') return null;
  const trimmed = value.trim();
  return trimmed.length > 0 ? trimmed : null;
}

function toGrowthSourceSignalSnapshot(value: unknown): GrowthSourceSignalSnapshot | null {
  let payload: unknown = value;
  if (typeof payload === 'string') {
    const trimmed = payload.trim();
    if (!trimmed) return null;
    try {
      payload = JSON.parse(trimmed);
    } catch {
      return null;
    }
  }
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) return null;
  const row = payload as Record<string, unknown>;
  const painPoints = Array.isArray(row.pain_points)
    ? row.pain_points
        .map((item) => (typeof item === 'string' ? item.trim() : ''))
        .filter(Boolean)
    : undefined;
  const snapshot: GrowthSourceSignalSnapshot = {
    id: nonEmptyText(row.id) || undefined,
    author: nonEmptyText(row.author) || undefined,
    platform: nonEmptyText(row.platform) || nonEmptyText(row.source) || undefined,
    title: nonEmptyText(row.title) || undefined,
    content: nonEmptyText(row.content) || undefined,
    sourceUrl: nonEmptyText(row.source_url) || nonEmptyText(row.url) || undefined,
    authorProfileUrl: nonEmptyText(row.author_profile_url) || undefined,
    authorTitle: nonEmptyText(row.author_title) || undefined,
    authorCompany: nonEmptyText(row.author_company) || undefined,
    painPoints,
  };
  const hasAnyContent = Object.values(snapshot).some((entry) => {
    if (Array.isArray(entry)) return entry.length > 0;
    return typeof entry === 'string' && entry.length > 0;
  });
  return hasAnyContent ? snapshot : null;
}

function formatGrowthEnrichmentValue(value: unknown): string {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'string') {
    const trimmed = value.trim();
    if ((trimmed.startsWith('{') && trimmed.endsWith('}')) || (trimmed.startsWith('[') && trimmed.endsWith(']'))) {
      try {
        return JSON.stringify(JSON.parse(trimmed), null, 2);
      } catch {
        return value;
      }
    }
    return value;
  }
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  if (typeof value === 'object' && value !== null && 'raw_output' in (value as Record<string, unknown>)) {
    const rawOutput = (value as Record<string, unknown>).raw_output;
    if (typeof rawOutput === 'string' && rawOutput.trim()) return rawOutput;
  }
  if (Array.isArray(value)) {
    if (value.length === 0) return '[]';
    const primitive = value.every((item) => item === null || ['string', 'number', 'boolean'].includes(typeof item));
    if (primitive) {
      return value.map((item) => (item === null ? 'null' : String(item))).join(', ');
    }
  }
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return formatFieldValue(value);
  }
}

const GROWTH_ARTIFACT_TYPE_LABELS: Record<string, string> = {
  cold_email: 'Cold Email',
  linkedin_message: 'LinkedIn Message',
  linkedin_sequence: 'LinkedIn Sequence',
  email_sequence: 'Email Sequence',
  demo_script: 'Discovery Call Script',
  discovery_call: 'Discovery Call Script',
  one_pager: 'One Pager',
  battlecard: 'Battlecard',
  objection_handler: 'Objection Handler',
  case_study: 'Case Study',
  blog_post: 'Blog Post',
  roi_calculator: 'ROI Calculator',
  landing_page: 'Landing Page',
};

function formatGrowthArtifactTypeLabel(type: unknown): string {
  const normalized = String(type || '').trim().toLowerCase();
  if (!normalized) return 'Artifact';
  const label = GROWTH_ARTIFACT_TYPE_LABELS[normalized];
  if (label) return label;
  return normalized.replace(/[_-]+/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase());
}

function formatGrowthArtifactStatusLabel(status: unknown): string {
  const normalized = String(status || '').trim().toLowerCase();
  if (!normalized) return 'Draft';
  return normalized.replace(/[_-]+/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase());
}

function growthArtifactPreviewFromContent(content: unknown, artifactType: unknown): string {
  const candidateType = String(artifactType || '').trim().toLowerCase();
  let payload: unknown = content;
  if (payload && typeof payload === 'object' && !Array.isArray(payload)) {
    const nested = (payload as Record<string, unknown>).content;
    if (nested !== null && nested !== undefined) payload = nested;
  }

  if (typeof payload === 'string') {
    const trimmed = payload.trim();
    return trimmed.length > 180 ? `${trimmed.slice(0, 177)}...` : trimmed;
  }
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) return '';

  const row = payload as Record<string, unknown>;

  if ((candidateType === 'cold_email' || candidateType === 'email_sequence') && Array.isArray(row.emails) && row.emails.length > 0) {
    const firstSubject = typeof row.emails[0] === 'object' && row.emails[0]
      ? String((row.emails[0] as Record<string, unknown>).subject || '').trim()
      : '';
    const count = row.emails.length;
    if (firstSubject) return `${count} email${count === 1 ? '' : 's'} - "${firstSubject}"`;
    return `${count} email${count === 1 ? '' : 's'}`;
  }

  if ((candidateType === 'linkedin_message' || candidateType === 'linkedin_sequence') && Array.isArray(row.messages) && row.messages.length > 0) {
    const count = row.messages.length;
    return `${count} LinkedIn message${count === 1 ? '' : 's'}`;
  }

  if ((candidateType === 'demo_script' || candidateType === 'discovery_call') && Array.isArray(row.sections) && row.sections.length > 0) {
    const count = row.sections.length;
    return `${count} call section${count === 1 ? '' : 's'}`;
  }

  const textCandidateKeys = ['title', 'headline', 'subject', 'summary', 'quick_summary', 'problem_statement', 'message', 'hook'];
  for (const key of textCandidateKeys) {
    const value = row[key];
    if (typeof value === 'string') {
      const trimmed = value.trim();
      if (trimmed) return trimmed.length > 180 ? `${trimmed.slice(0, 177)}...` : trimmed;
    }
  }

  try {
    const fallback = JSON.stringify(payload);
    if (!fallback) return '';
    return fallback.length > 180 ? `${fallback.slice(0, 177)}...` : fallback;
  } catch {
    return '';
  }
}

const ACCOUNTING_SYNC_EXTRACTED_FIELDS = new Set<string>([
  'date',
  'duedate',
  'status',
  'memo',
  'vendor',
  'vendorname',
  'contactname',
  'suppliername',
  'payee',
  'description',
  'contactid',
  'vendorid',
  'invoiceid',
  'invoicenumber',
  'reference',
  'type',
  'invoicedate',
  'datedon',
  'dueon',
  'docnumber',
  'privatenote',
  'currencycode',
  'currency',
  'exchangerate',
  'paymentsource',
  'paymentsourcetype',
  'paymentsourceplatformid',
  'platformpaymentid',
  'datepaymentdue',
  'bankaccount',
  'vatexclusive',
  'vatregistered',
  'vatnumber',
  'vatno',
  'taxnumber',
  'lineitems',
  'tracking',
  'quantity',
  'unitamount',
  'category',
  'categoryname',
  'accountname',
  'accountcategoryname',
  'accountcode',
  'total',
  'tax',
  'taxtype',
  'taxamount',
  'accountcategory',
  'trackingcategory',
  'taxcode',
  'salestaxrate',
  'manualsalestaxamount',
  'salestaxname',
]);

function normalizeExtractedKey(key: string): string {
  return String(key || '').trim().toLowerCase().replace(/[^a-z0-9]/g, '');
}

function asRecord(value: unknown): Record<string, any> | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
  return value as Record<string, any>;
}

function collectLineItemDescriptions(input: unknown): string[] {
  if (Array.isArray(input)) {
    return input
      .map((entry) => {
        const row = asRecord(entry);
        if (!row) return '';
        const candidate = row.description;
        return typeof candidate === 'string' ? candidate.trim() : '';
      })
      .filter(Boolean);
  }
  const row = asRecord(input);
  if (!row) return [];
  const candidate = row.description;
  if (typeof candidate === 'string' && candidate.trim()) return [candidate.trim()];
  return [];
}

function firstLineItemDescription(input: unknown): string {
  const descriptions = collectLineItemDescriptions(input);
  return descriptions.length > 0 ? descriptions[0] : '';
}

function firstLineItemDescriptionFromRecord(record: Record<string, any> | null | undefined): string {
  if (!record || typeof record !== 'object') return '';
  return firstLineItemDescription(record.line_items ?? record.lineItems ?? record.LineItems);
}

function getInvoiceDetailCandidates(extracted: Record<string, any>): Array<Record<string, any>> {
  const candidates: Array<Record<string, any>> = [];
  const pushRecord = (value: unknown) => {
    const row = asRecord(value);
    if (row) candidates.push(row);
  };
  pushRecord(extracted.invoice_details);
  pushRecord(extracted.matched_invoice);
  pushRecord(extracted.accounting_invoice_context);
  pushRecord(asRecord(extracted.accounting_context)?.invoice_match);
  pushRecord(asRecord(extracted.ingestion_aggregated_result)?.invoice_details);
  return candidates;
}

function firstTextValueFromCandidates(candidates: Array<Record<string, any>>, keys: string[]): string {
  for (const candidate of candidates) {
    for (const key of keys) {
      const value = candidate[key];
      if (typeof value === 'string' && value.trim()) return value.trim();
    }
  }
  return '';
}

function firstValueFromCandidates(candidates: Array<Record<string, any>>, keys: string[]): unknown {
  for (const candidate of candidates) {
    for (const key of keys) {
      const value = candidate[key];
      if (typeof value === 'string') {
        if (value.trim()) return value;
        continue;
      }
      if (typeof value === 'number' || typeof value === 'boolean') return value;
    }
  }
  return undefined;
}

function normalizeLookupToken(value: unknown): string {
  return String(value ?? '').trim().toLowerCase();
}

function registerAccountLookup(
  lookup: Map<string, string>,
  codeOrLabel: unknown,
  name: unknown,
): void {
  const resolvedName = String(name ?? '').trim();
  if (!resolvedName) return;
  const token = normalizeLookupToken(codeOrLabel);
  if (token && !lookup.has(token)) lookup.set(token, resolvedName);
  const nameToken = normalizeLookupToken(resolvedName);
  if (nameToken && !lookup.has(nameToken)) lookup.set(nameToken, resolvedName);
}

function appendAccountCatalogToLookup(
  lookup: Map<string, string>,
  rawCatalog: unknown,
): void {
  if (!Array.isArray(rawCatalog)) return;
  for (const entry of rawCatalog) {
    const row = asRecord(entry);
    if (!row) continue;
    registerAccountLookup(
      lookup,
      row.code ?? row.account_code ?? row.accountCode ?? row.AccountCode ?? row.category,
      row.name ?? row.account_name ?? row.accountName ?? row.display_name ?? row.displayName,
    );
  }
}

function buildAccountNameLookup(
  extracted: Record<string, any>,
  invoiceDetailCandidates: Array<Record<string, any>>,
): Map<string, string> {
  const lookup = new Map<string, string>();
  const registerFromRecord = (row: Record<string, any>) => {
    registerAccountLookup(
      lookup,
      row.account_code ?? row.account_category ?? row.category ?? row.code,
      row.account_name
        ?? row.accountName
        ?? row.account_category_name
        ?? row.category_name
        ?? row.general_ledger_name
        ?? row.ledger_account_name
        ?? row.name,
    );
  };

  registerFromRecord(extracted);
  for (const candidate of invoiceDetailCandidates) {
    registerFromRecord(candidate);
  }

  const accountingContext = asRecord(extracted.accounting_context);
  appendAccountCatalogToLookup(lookup, accountingContext?.account_code_catalog);

  const ingestionResultMeta = asRecord(extracted.ingestion_result_meta);
  const ingestionAccounting = asRecord(ingestionResultMeta?.accounting);
  appendAccountCatalogToLookup(lookup, ingestionAccounting?.account_code_catalog);

  return lookup;
}

function resolveCategoryDisplayName(params: {
  key: string;
  value: unknown;
  extracted: Record<string, any>;
  invoiceDetailCandidates: Array<Record<string, any>>;
  accountNameLookup: Map<string, string>;
}): string | null {
  const normalized = normalizeExtractedKey(params.key);
  if (
    normalized !== 'category'
    && normalized !== 'accountcode'
    && normalized !== 'accountcategory'
  ) {
    return null;
  }

  const directToken = normalizeLookupToken(params.value);
  if (directToken && params.accountNameLookup.has(directToken)) {
    return params.accountNameLookup.get(directToken) || null;
  }

  const extractedFallback = [
    params.extracted.account_name,
    params.extracted.accountName,
    params.extracted.account_category_name,
    params.extracted.category_name,
    params.extracted.general_ledger_name,
    params.extracted.ledger_account_name,
  ].map((value) => String(value ?? '').trim()).find(Boolean);
  if (extractedFallback) return extractedFallback;

  const candidateFallback = firstTextValueFromCandidates(
    params.invoiceDetailCandidates,
    [
      'account_name',
      'accountName',
      'account_category_name',
      'category_name',
      'general_ledger_name',
      'ledger_account_name',
      'name',
    ],
  );
  return candidateFallback || null;
}

function isAccountingSyncedExtractedField(key: string): boolean {
  const normalized = normalizeExtractedKey(key);
  if (!normalized) return false;
  if (ACCOUNTING_SYNC_EXTRACTED_FIELDS.has(normalized)) return true;
  if (normalized.startsWith('lineitems') || normalized.startsWith('lineitem')) return true;
  if (normalized.startsWith('bankaccount')) return true;
  return false;
}

function extractedFieldLabel(key: string): string {
  const normalized = normalizeExtractedKey(key);
  if (
    normalized === 'vendor' ||
    normalized === 'vendorname' ||
    normalized === 'contactname' ||
    normalized === 'suppliername' ||
    normalized === 'payee'
  ) {
    return 'Vendor';
  }
  if (
    normalized === 'categoryname' ||
    normalized === 'accountname' ||
    normalized === 'accountcategoryname'
  ) {
    return 'Category';
  }
  if (normalized.startsWith('lineitems') || normalized.startsWith('lineitem')) return 'Description';
  if (normalized.startsWith('bankaccount')) return 'Bank account';
  if (normalized === 'accountcode' || normalized === 'accountcategory') return 'Category';
  if (normalized === 'tax') return 'Tax';
  if (normalized === 'taxcode') return 'Tax code';
  if (normalized === 'vatnumber' || normalized === 'vatno' || normalized === 'taxnumber') return 'VAT number';
  if (normalized === 'invoicenumber' || normalized === 'docnumber' || normalized === 'invoiceid') return 'Invoice number';
  if (normalized === 'invoicedate' || normalized === 'datedon') return 'Date';
  if (normalized === 'dueon' || normalized === 'duedate') return 'Due on';
  if (normalized === 'privatenote') return 'Memo';
  return String(key || '')
    .replace(/[_-]+/g, ' ')
    .trim()
    .replace(/\s+/g, ' ')
    .replace(/^\w/, (c) => c.toUpperCase());
}

function extractedFieldDisplayValue(
  key: string,
  value: unknown,
  options?: { categoryDisplayName?: string | null },
): string {
  const normalized = normalizeExtractedKey(key);
  if (
    (normalized === 'category' || normalized === 'accountcode' || normalized === 'accountcategory')
    && options?.categoryDisplayName
  ) {
    return options.categoryDisplayName;
  }
  if (normalized.startsWith('lineitems') || normalized.startsWith('lineitem')) {
    const descriptions = collectLineItemDescriptions(value);
    if (descriptions.length > 0) return descriptions.join(' | ');
  }
  return formatFieldValue(value);
}

function shouldHideExtractedFieldForFinance(
  key: string,
  allEntries: Array<[string, unknown]>,
): boolean {
  const normalized = normalizeExtractedKey(key);
  // Always keep tax/VAT-related fields visible when present.
  if (
    normalized === 'tax' ||
    normalized === 'taxamount' ||
    normalized === 'taxcode' ||
    normalized === 'taxtype' ||
    normalized === 'salestaxname' ||
    normalized === 'vatnumber' ||
    normalized === 'vatno' ||
    normalized === 'taxnumber'
  ) {
    return false;
  }

  const hasNonEmptyValueForKey = (target: string): boolean =>
    allEntries.some(([entryKey, entryValue]) => {
      if (normalizeExtractedKey(entryKey) !== target) return false;
      return String(entryValue ?? '').trim().length > 0;
    });
  const firstNonEmptyKey = (candidates: string[]): string | null => {
    for (const candidate of candidates) {
      if (hasNonEmptyValueForKey(candidate)) return candidate;
    }
    return null;
  };

  const vendorAliasKeys = ['contactname', 'vendorname', 'vendor', 'suppliername', 'payee'];
  if (vendorAliasKeys.includes(normalized)) {
    const canonicalVendorKey = firstNonEmptyKey(vendorAliasKeys);
    return canonicalVendorKey ? normalized !== canonicalVendorKey : false;
  }

  const categoryAliasKeys = [
    'category',
    'categoryname',
    'accountname',
    'accountcategoryname',
    'accountcode',
    'accountcategory',
  ];
  if (categoryAliasKeys.includes(normalized)) {
    const canonicalCategoryKey = firstNonEmptyKey(categoryAliasKeys);
    return canonicalCategoryKey ? normalized !== canonicalCategoryKey : false;
  }

  if (normalized.startsWith('lineitems') || normalized.startsWith('lineitem')) {
    const hasDescription = allEntries.some(([entryKey, entryValue]) => {
      const candidate = normalizeExtractedKey(entryKey);
      if (candidate !== 'description') return false;
      return String(entryValue ?? '').trim().length > 0;
    });
    return hasDescription;
  }
  return false;
}

function extractedFieldIcon(key: string): IconName {
  const normalized = normalizeExtractedKey(key);
  if (
    normalized === 'category' ||
    normalized === 'accountcode' ||
    normalized === 'accountcategory' ||
    normalized === 'tax' ||
    normalized === 'taxcode' ||
    normalized === 'taxamount' ||
    normalized === 'vatnumber' ||
    normalized === 'vatno' ||
    normalized === 'taxnumber'
  ) {
    return 'tag';
  }
  if (normalized === 'date' || normalized === 'invoicedate' || normalized === 'datedon' || normalized === 'dueon' || normalized === 'duedate') {
    return 'calendar';
  }
  return 'file-text';
}

function buildExtractedRows(task: Task, workspace: TaskDetailsWorkspace): DetailFieldRow[] {
  const ed = (task.extracted_data || {}) as Record<string, unknown>;
  const extracted = ed as Record<string, any>;
  const invoiceDetailCandidates = getInvoiceDetailCandidates(extracted);
  const accountNameLookup = buildAccountNameLookup(extracted, invoiceDetailCandidates);
  const allEntries = Object.entries(ed);
  const visibleEntries = workspace === 'finance'
    ? allEntries
        .filter(([key]) => isAccountingSyncedExtractedField(String(key)))
        .filter(([key]) => !shouldHideExtractedFieldForFinance(String(key), allEntries))
    : allEntries;
  const rows: DetailFieldRow[] = [];
  for (const [key, value] of visibleEntries) {
    const categoryDisplayName = resolveCategoryDisplayName({
      key: String(key),
      value,
      extracted,
      invoiceDetailCandidates,
      accountNameLookup,
    });
    const displayValue = extractedFieldDisplayValue(String(key), value, { categoryDisplayName });
    if (!displayValue) continue;
    rows.push({
      key,
      label: extractedFieldLabel(String(key)),
      value: displayValue,
      icon: extractedFieldIcon(String(key)),
    });
  }

  if (rows.length > 0) return rows;

  const fallback = [
    { key: 'summary', label: 'Summary', value: String(task.summary || '') },
    { key: 'task_type', label: 'Task Type', value: titleCaseFromSnake(String(task.task_type || 'task')) },
  ].filter((row) => row.value);
  return fallback;
}

function buildEngineeringIssueRows(task: Task): DetailFieldRow[] {
  const extracted = (task.extracted_data || {}) as Record<string, unknown>;
  const linear = (extracted.linear && typeof extracted.linear === 'object'
    ? extracted.linear
    : {}) as Record<string, unknown>;
  const rows: DetailFieldRow[] = [];

  const identifier = String(linear.identifier || extracted.vendor || '').trim();
  const state = String(linear.state || extracted.category || '').trim();
  const priorityRaw = typeof linear.priority === 'number' ? linear.priority : Number(linear.priority);
  const team = String(
    (linear.team && typeof linear.team === 'object'
      ? (linear.team as Record<string, unknown>).name
      : '') || ''
  ).trim();
  const project = String(
    (linear.project && typeof linear.project === 'object'
      ? (linear.project as Record<string, unknown>).name
      : '') || ''
  ).trim();
  const assignee = String(
    (linear.assignee && typeof linear.assignee === 'object'
      ? (linear.assignee as Record<string, unknown>).name || (linear.assignee as Record<string, unknown>).email
      : '') || ''
  ).trim();
  const updatedAt = String(linear.updated_at || extracted.date || '').trim();
  const createdAt = String(linear.created_at || '').trim();

  if (identifier) rows.push({ key: 'identifier', icon: 'tag', label: 'Identifier', value: identifier });
  if (state) rows.push({ key: 'state', icon: 'tag', label: 'State', value: state });

  if (Number.isFinite(priorityRaw)) {
    const p = Math.round(priorityRaw);
    if (p === 1) rows.push({ key: 'priority', icon: 'minus', label: 'Priority', value: 'Urgent', valueTone: 'urgent' });
    else if (p === 2) rows.push({ key: 'priority', icon: 'minus', label: 'Priority', value: 'High', valueTone: 'high' });
    else if (p === 3) rows.push({ key: 'priority', icon: 'minus', label: 'Priority', value: 'Normal', valueTone: 'normal' });
    else if (p === 4) rows.push({ key: 'priority', icon: 'minus', label: 'Priority', value: 'Low', valueTone: 'low' });
    else rows.push({ key: 'priority', icon: 'minus', label: 'Priority', value: 'None', valueTone: 'muted' });
  }

  if (team) rows.push({ key: 'team', icon: 'building-2', label: 'Team', value: team });
  if (project) rows.push({ key: 'project', icon: 'layers', label: 'Project', value: project });
  if (assignee) rows.push({ key: 'assignee', icon: 'tag', label: 'Assignee', value: assignee });
  if (updatedAt) rows.push({ key: 'updated', icon: 'calendar', label: 'Updated', value: formatDateTime(updatedAt) || updatedAt });
  if (createdAt) rows.push({ key: 'created', icon: 'calendar', label: 'Created', value: formatDateTime(createdAt) || createdAt });

  return rows;
}

type AttachmentRef =
  | { kind: 'document_id'; value: string }
  | { kind: 'url'; value: string };

const UUID_LIKE_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const UUID_HEX_RE = /^[0-9a-f]{32}$/i;

function isLikelyFileUrl(urlValue: string): boolean {
  const value = String(urlValue || '').trim();
  if (!value) return false;
  try {
    const parsed = new URL(value);
    const path = String(parsed.pathname || '').toLowerCase();
    if (path.includes('/storage/v1/object/')) return true;
    return /\.(pdf|png|jpe?g|webp|heic|csv|json|zip|txt)$/i.test(path);
  } catch {
    return false;
  }
}

function toAttachmentRef(value: unknown): AttachmentRef | null {
  const raw = String(value || '').trim();
  if (!raw) return null;
  if (/^https?:\/\//i.test(raw)) {
    return isLikelyFileUrl(raw) ? { kind: 'url', value: raw } : null;
  }
  if (UUID_LIKE_RE.test(raw) || UUID_HEX_RE.test(raw)) return { kind: 'document_id', value: raw };
  return null;
}

function collectAttachmentRefs(extracted: Record<string, unknown>): AttachmentRef[] {
  const refs: AttachmentRef[] = [];
  const seen = new Set<string>();
  const pushIfPresent = (value: unknown) => {
    const ref = toAttachmentRef(value);
    if (!ref) return;
    const key = `${ref.kind}:${ref.value}`;
    if (seen.has(key)) return;
    seen.add(key);
    refs.push(ref);
  };

  for (const key of ['input_document_id', 'output_csv_document_id', 'output_json_document_id']) {
    pushIfPresent(extracted?.[key]);
  }

  for (const key of ['attachment_url', 'input_file_url', 'output_csv_url', 'output_json_url', 'document_url', 'file_url', 'url']) {
    pushIfPresent(extracted?.[key]);
  }

  const evidence = extracted?.evidence_doc_ids;
  if (Array.isArray(evidence)) {
    evidence.forEach((value) => pushIfPresent(value));
  }

  for (const key of ['matched_invoice', 'invoice_details']) {
    const value = extracted?.[key];
    if (value && typeof value === 'object') {
      const maybeDoc = value as Record<string, unknown>;
      pushIfPresent(maybeDoc.document_id);
      pushIfPresent(maybeDoc.doc_id);
      pushIfPresent(maybeDoc.url);
      pushIfPresent(maybeDoc.attachment_url);
      pushIfPresent(maybeDoc.file_url);
      pushIfPresent(maybeDoc.document_url);
    }
  }

  return refs;
}

function extractStorageKeyFromUrl(urlValue: string): string {
  const value = String(urlValue || '').trim();
  if (!value) return '';
  try {
    const parsed = new URL(value);
    const path = decodeURIComponent(parsed.pathname || '');
    const markers = [
      '/storage/v1/object/public/',
      '/storage/v1/object/sign/',
      '/storage/v1/object/authenticated/',
    ];
    for (const marker of markers) {
      if (!path.includes(marker)) continue;
      const suffix = path.split(marker, 1)[1];
      const bucketSlash = suffix.indexOf('/');
      if (bucketSlash === -1) return '';
      return suffix.slice(bucketSlash + 1);
    }
    const leaf = (path.split('/').pop() || '').trim();
    return leaf;
  } catch {
    return '';
  }
}

function inferContentTypeFromStorageKey(storageKey: string): string {
  const key = String(storageKey || '').toLowerCase();
  if (key.endsWith('.pdf')) return 'application/pdf';
  if (key.endsWith('.png')) return 'image/png';
  if (key.endsWith('.jpg') || key.endsWith('.jpeg')) return 'image/jpeg';
  if (key.endsWith('.webp')) return 'image/webp';
  if (key.endsWith('.heic')) return 'image/heic';
  return 'application/octet-stream';
}

function directUrlToAttachmentDoc(url: string, index: number): DocumentAccessUrlResponse {
  const storageKey = extractStorageKeyFromUrl(url);
  const fallbackLeaf = (() => {
    try {
      const parsed = new URL(url);
      return decodeURIComponent((parsed.pathname.split('/').pop() || '').trim());
    } catch {
      return '';
    }
  })();
  const effectiveKey = storageKey || fallbackLeaf || `document-${index + 1}`;
  const suffix = Math.abs(
    Array.from(url).reduce((acc, ch) => ((acc * 31) ^ ch.charCodeAt(0)) >>> 0, 0)
  ).toString(36);
  return {
    document_id: `direct-url-${suffix}`,
    access_url: url,
    expires_at: '',
    bucket: '',
    storage_key: effectiveKey,
    document_kind: 'document',
    content_type: inferContentTypeFromStorageKey(effectiveKey),
    size_bytes: 0,
    source: 'direct_url',
  };
}

function dedupeAttachments(items: DocumentAccessUrlResponse[]): DocumentAccessUrlResponse[] {
  const out: DocumentAccessUrlResponse[] = [];
  const seen = new Set<string>();
  for (const item of items) {
    const key = `${String(item.access_url || '').trim()}|${String(item.document_id || '').trim()}`;
    if (!key || seen.has(key)) continue;
    seen.add(key);
    out.push(item);
  }
  return out;
}

function attachmentDisplayName(doc: DocumentAccessUrlResponse): string {
  const key = String(doc.storage_key || '').trim();
  if (!key) return `Document ${String(doc.document_id || '').slice(0, 8)}`;
  const base = key.split('/').pop() || key;
  try {
    return decodeURIComponent(base);
  } catch {
    return base;
  }
}

function isImageAttachment(doc: DocumentAccessUrlResponse): boolean {
  return String(doc.content_type || '').toLowerCase().startsWith('image/');
}

function isPdfAttachment(doc: DocumentAccessUrlResponse): boolean {
  const contentType = String(doc.content_type || '').toLowerCase();
  const key = String(doc.storage_key || '').toLowerCase();
  return contentType.includes('pdf') || key.endsWith('.pdf');
}

function getTaskDetailsWorkspace(task: Task): TaskDetailsWorkspace {
  const extracted = (task.extracted_data || {}) as Record<string, any>;
  const rawDomain = String(extracted.ops_domain || extracted.domain || '').toLowerCase().trim();
  const taskType = String(task.task_type || '').toLowerCase().trim();
  const taskId = String(task.id || '').trim().toLowerCase();
  const idPrefix = taskId.includes(':') ? taskId.slice(0, taskId.indexOf(':')) : '';
  const growthEntityType = String(extracted.growth_entity_type || '').toLowerCase().trim();

  if (
    growthEntityType === 'lead' ||
    taskType === 'growth_lead' ||
    idPrefix === 'growth-lead' ||
    idPrefix === 'growth_lead'
  ) return 'growth-lead';
  if (
    growthEntityType === 'signal' ||
    taskType === 'growth_signal' ||
    idPrefix === 'growth-signal' ||
    idPrefix === 'growth_signal'
  ) return 'growth-signal';
  if (rawDomain === 'growth_ops' || taskType.startsWith('growth_')) return 'growth-other';
  if (rawDomain === 'engineering_ops' || taskType.startsWith('engineering_') || taskType === 'developer_task') {
    return 'engineering';
  }
  if (rawDomain === 'legal_ops' || rawDomain === 'legal' || taskType === 'companies_house_filing' || taskType.startsWith('legal_')) {
    return 'legal';
  }
  return 'finance';
}

function getGrowthLeadRaw(task: Task): Record<string, any> | null {
  const extracted = (task.extracted_data || {}) as Record<string, any>;
  const entityType = String(extracted.growth_entity_type || '').toLowerCase().trim();
  const taskType = String(task.task_type || '').toLowerCase().trim();
  const taskId = String(task.id || '').trim().toLowerCase();
  const idPrefix = taskId.includes(':') ? taskId.slice(0, taskId.indexOf(':')) : '';
  if (entityType !== 'lead' && taskType !== 'growth_lead' && idPrefix !== 'growth-lead' && idPrefix !== 'growth_lead') {
    return null;
  }
  const raw = extracted.raw;
  if (!raw || typeof raw !== 'object') return null;
  return raw as Record<string, any>;
}

function buildEditFormFromTask(task: Task): TaskEditFormState {
  const extracted = (task.extracted_data || {}) as Record<string, any>;
  const invoiceDetailCandidates = getInvoiceDetailCandidates(extracted);
  const candidateLineItemDescription = invoiceDetailCandidates
    .map((candidate) => firstLineItemDescriptionFromRecord(candidate))
    .find((value) => value.length > 0) || '';
  const extractedLineItemDescription = firstLineItemDescription(
    extracted.line_items ?? extracted.lineItems ?? extracted.LineItems,
  );
  const workspace = getTaskDetailsWorkspace(task);
  const rawLead = workspace === 'growth-lead' ? getGrowthLeadRaw(task) : null;
  const leadName = typeof rawLead?.name === 'string' ? rawLead.name : '';
  const leadCompany = typeof rawLead?.company_name === 'string' ? rawLead.company_name : '';
  const leadTitle = typeof rawLead?.title === 'string'
    ? rawLead.title
    : typeof rawLead?.job_title === 'string'
      ? rawLead.job_title
      : '';
  const leadEmail = typeof rawLead?.email === 'string' ? rawLead.email : '';
  const leadLinkedinUrl = typeof rawLead?.linkedin_url === 'string' ? rawLead.linkedin_url : '';
  const leadStage = typeof rawLead?.stage === 'string'
    ? rawLead.stage
    : (typeof extracted.growth_stage === 'string' ? extracted.growth_stage : '');
  const leadNotes = typeof rawLead?.notes === 'string' ? rawLead.notes : '';

  const summary = workspace === 'growth-lead'
    ? (leadName || task.summary || '')
    : (task.summary || '');
  const vendorFromExtracted = (
    (typeof extracted.vendor === 'string' && extracted.vendor)
    || (typeof extracted.vendor_name === 'string' && extracted.vendor_name)
    || (typeof extracted.contact_name === 'string' && extracted.contact_name)
    || (typeof extracted.supplier_name === 'string' && extracted.supplier_name)
    || (typeof extracted.payee === 'string' && extracted.payee)
    || ''
  );
  const vendorFromInvoiceDetails = firstTextValueFromCandidates(
    invoiceDetailCandidates,
    ['vendor_name', 'contact_name', 'supplier_name', 'payee'],
  );
  const vendor = workspace === 'growth-lead'
    ? (leadCompany || vendorFromExtracted)
    : (vendorFromExtracted || vendorFromInvoiceDetails);
  const descriptionFromExtracted = typeof extracted.description === 'string' ? extracted.description : '';
  const descriptionFromInvoiceDetails = firstTextValueFromCandidates(invoiceDetailCandidates, ['description']);
  const effectiveDescription = (
    descriptionFromExtracted
    || descriptionFromInvoiceDetails
    || extractedLineItemDescription
    || candidateLineItemDescription
  );
  const description = workspace === 'growth-lead'
    ? (leadNotes || effectiveDescription)
    : effectiveDescription;
  const category = workspace === 'growth-lead'
    ? (leadStage || (typeof extracted.category === 'string' ? extracted.category : ''))
    : (
      (typeof extracted.category === 'string' && extracted.category)
      || (typeof extracted.category_name === 'string' ? extracted.category_name : '')
      || (typeof extracted.account_name === 'string' ? extracted.account_name : '')
      || (typeof extracted.account_category_name === 'string' ? extracted.account_category_name : '')
      || firstTextValueFromCandidates(
        invoiceDetailCandidates,
        [
          'category',
          'category_name',
          'account_name',
          'accountName',
          'account_category_name',
          'general_ledger_name',
          'ledger_account_name',
        ],
      )
      || (typeof extracted.account_code === 'string' ? extracted.account_code : '')
      || (typeof extracted.account_category === 'string' ? extracted.account_category : '')
      || firstTextValueFromCandidates(invoiceDetailCandidates, ['account_code', 'account_category'])
    );

  const amountRaw = extracted.amount ?? extracted.total_amount ?? extracted.transaction_amount ?? null;
  const amount = typeof amountRaw === 'number' ? amountRaw : Number(amountRaw);
  const amountString = Number.isFinite(amount) ? String(amount) : '';

  const currency = typeof extracted.currency === 'string'
    ? extracted.currency
    : typeof extracted.currency_code === 'string'
      ? extracted.currency_code
      : '';
  const invoiceNumber = typeof extracted.invoice_number === 'string'
    ? extracted.invoice_number
    : (
      (typeof extracted.invoice_id === 'string' && extracted.invoice_id)
      || firstTextValueFromCandidates(invoiceDetailCandidates, ['invoice_number', 'invoice_id', 'reference'])
    );
  const dueOn = typeof extracted.due_on === 'string'
    ? extracted.due_on
    : (
      (typeof extracted.due_date === 'string' && extracted.due_date)
      || firstTextValueFromCandidates(invoiceDetailCandidates, ['due_on', 'due_date'])
    );
  const taxValue = extracted.tax ?? firstValueFromCandidates(invoiceDetailCandidates, ['tax']);
  const tax = taxValue !== null && taxValue !== undefined ? String(taxValue) : '';
  const taxCode = typeof extracted.tax_code === 'string'
    ? extracted.tax_code
    : (
      (typeof extracted.tax_type === 'string' && extracted.tax_type)
      || firstTextValueFromCandidates(invoiceDetailCandidates, ['tax_code', 'tax_type', 'sales_tax_name'])
    );
  const vatNumber = typeof extracted.vat_number === 'string'
    ? extracted.vat_number
    : (
      (typeof extracted.vat_no === 'string' && extracted.vat_no)
      || (typeof extracted.tax_number === 'string' ? extracted.tax_number : '')
      || firstTextValueFromCandidates(
        invoiceDetailCandidates,
        ['vat_number', 'vat_no', 'tax_number', 'sales_tax_registration_number'],
      )
    );

  return {
    summary,
    amount: amountString,
    currency,
    vendor,
    category,
    date: typeof extracted.date === 'string' ? extracted.date : '',
    description,
    invoiceNumber,
    dueOn,
    tax,
    taxCode,
    vatNumber,
    leadName,
    leadCompany,
    leadTitle,
    leadEmail,
    leadLinkedinUrl,
    leadStage,
    leadNotes,
  };
}

function normalizeOptionalText(value: string): string | null {
  const trimmed = String(value || '').trim();
  return trimmed ? trimmed : null;
}

function normalizeSignalSource(value: string): string | null {
  const trimmed = String(value || '').trim().toLowerCase();
  if (!trimmed) return null;
  const normalized = trimmed.replace(/[\s-]+/g, '_');
  const aliases: Record<string, string> = {
    x: 'twitter_x',
    twitter: 'twitter_x',
    hn: 'hackernews',
    product_hunt: 'producthunt',
  };
  const resolved = aliases[normalized] || normalized;
  const allowed = new Set([
    'reddit',
    'hackernews',
    'twitter_x',
    'linkedin',
    'web_search',
    'people',
    'company',
    'instagram',
    'producthunt',
    'substack',
    'g2',
    'manual',
  ]);
  return allowed.has(resolved) ? resolved : null;
}

function isInsightMissingError(error: unknown): boolean {
  const message =
    error && typeof error === 'object' && 'message' in error
      ? String((error as any).message || '')
      : String(error || '');
  const lower = message.toLowerCase();
  return lower.includes('404') || lower.includes('no insight found');
}

function formatInsightAction(action: string): string {
  const normalized = String(action || '').trim().toLowerCase();
  if (!normalized) return 'Monitor';
  return normalized.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

function insightActionColors(action: string): { bg: string; border: string; text: string } {
  const normalized = String(action || '').trim().toLowerCase();
  if (normalized === 'respond') return { bg: colors.successSoft, border: colors.successBorder, text: colors.success };
  if (normalized === 'qualify') return { bg: '#dbeafe', border: '#bfdbfe', text: '#1d4ed8' };
  if (normalized === 'ignore') return { bg: colors.secondary, border: colors.border, text: colors.mutedForeground };
  return { bg: colors.warningSoft, border: colors.warningBorder, text: colors.warning };
}

function insightSeverityColor(severity: string | undefined): string {
  const normalized = String(severity || '').trim().toLowerCase();
  if (normalized === 'critical') return colors.reject;
  if (normalized === 'high') return '#ea580c';
  if (normalized === 'low') return colors.success;
  return '#d97706';
}

function buildToolItems(domain: OpsDomain, query: string): ToolItem[] {
  const tools: ToolItem[] = [
    {
      id: 'developer',
      name: 'Developer Worker',
      handle: '@developer',
      desc: 'Attach terminal/files runtime tools',
      icon: 'terminal',
    },
    {
      id: 'notion',
      name: 'Notion',
      handle: '@notion',
      desc: 'Docs and databases',
      icon: 'link',
    },
    {
      id: 'google-workspace',
      name: 'Google Workspace',
      handle: '@google',
      desc: 'Gmail, Calendar, Sheets and Docs',
      icon: 'link',
    },
  ];

  if (domain === 'finance') {
    tools.push({
      id: 'accounting',
      name: 'Accounting',
      handle: '@accounting',
      desc: 'Use connected accounting integration context',
      icon: 'file-text',
    });
  }

  if (domain === 'engineering') {
    tools.push(
      {
        id: 'github',
        name: 'GitHub',
        handle: '@github',
        desc: 'Repositories and pull requests',
        icon: 'link',
      },
      {
        id: 'linear',
        name: 'Linear',
        handle: '@linear',
        desc: 'Issues and project workflows',
        icon: 'link',
      }
    );
  }

  if (domain === 'growth') {
    tools.push(
      {
        id: 'radar',
        name: 'Demand Radar',
        handle: '@radar',
        desc: 'Scan for fresh demand signals',
        icon: 'zap',
      },
      {
        id: 'lead',
        name: 'Lead',
        handle: '@lead',
        desc: 'Apply context to a qualified lead',
        icon: 'tag',
      }
    );
  }

  if (domain === 'legal') {
    tools.push({
      id: 'companies-house',
      name: 'Companies House',
      handle: '@companies-house',
      desc: 'Prepare statutory filings and register checks',
      icon: 'file-text',
    });
  }

  const needle = query.trim().toLowerCase();
  if (!needle) return tools;
  return tools.filter((tool) => `${tool.name} ${tool.handle} ${tool.desc}`.toLowerCase().includes(needle));
}

function formatStepTime(value?: string | null): string {
  if (!value) return '';
  const dt = new Date(value);
  if (!Number.isFinite(+dt)) return '';
  return dt.toLocaleTimeString('en-GB', {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  });
}

function formatVideoDuration(seconds?: number | null): string {
  if (typeof seconds !== 'number' || !Number.isFinite(seconds) || seconds < 0) return '';
  const total = Math.round(seconds);
  const mins = Math.floor(total / 60);
  const secs = total % 60;
  return `${mins}:${String(secs).padStart(2, '0')}`;
}

function executionWorkerLabel(task: Task | null, execution: TaskExecutionDetail | null): string {
  if (String(execution?.audit_domain || '').toLowerCase() === 'growth') {
    return 'Growth Worker';
  }
  const leasedBy = String(execution?.leased_by || '').toLowerCase();
  const forkCreatedBy = String(execution?.fork_created_by || '').toLowerCase();
  const taskType = String(task?.task_type || '').toLowerCase();
  if (taskType === 'bookkeeping' || leasedBy.includes('bookkeeper') || forkCreatedBy.includes('bookkeeper')) {
    return 'Bookkeeper Worker';
  }
  return 'Research Worker';
}

function executionSourceLabel(workerLabel: string, source?: string | null): string | null {
  const s = String(source || '').toLowerCase();
  if (s === 'durable_events') return `Source: ${workerLabel} (durable trace)`;
  if (s === 'execution_timeline') return `Source: ${workerLabel} (execution timeline)`;
  if (s === 'browser_execution') return `Source: ${workerLabel} (browser execution)`;
  if (s === 'ingestion') return `Source: ${workerLabel} (ingestion pipeline)`;
  return null;
}

function flowStepsToRows(flowSteps: TaskExecutionFlowStep[], keyPrefix: string): ExecutionStepRow[] {
  if (!Array.isArray(flowSteps) || flowSteps.length === 0) return [];
  if (flowSteps.length > 0) {
    return [...flowSteps]
      .sort((a, b) => Number(a.step_number || 0) - Number(b.step_number || 0))
      .map((step, idx) => ({
        key: `${keyPrefix}-${step.step_number}-${idx}`,
        stepNumber: Number(step.step_number || idx + 1),
        label: String(step.label || `Step ${idx + 1}`),
        summary: String(step.task || ''),
        outcome: String(step.outcome || ''),
        timestamp: step.timestamp || null,
      }));
  }
  return [];
}

function executionRows(execution: TaskExecutionDetail | null): ExecutionStepRow[] {
  if (!execution) return [];

  const flowSteps = Array.isArray(execution.flow_steps) ? execution.flow_steps : [];
  if (flowSteps.length > 0) {
    return flowStepsToRows(flowSteps, 'flow');
  }

  const timelineSteps = Array.isArray(execution.execution_timeline) ? execution.execution_timeline : [];
  if (timelineSteps.length > 0) {
    return [...timelineSteps]
      .sort((a, b) => Number(a.step_number || 0) - Number(b.step_number || 0))
      .map((step, idx) => {
        const duration = typeof step.duration_ms === 'number' ? `${Math.round(step.duration_ms)}ms` : '';
        const summary = step.error ? String(step.error) : duration;
        return {
          key: `timeline-${step.step_number}-${idx}`,
          stepNumber: Number(step.step_number || idx + 1),
          label: String(step.action || `Step ${idx + 1}`),
          summary,
          outcome: step.success === false ? 'error' : step.success === true ? 'success' : '',
          timestamp: step.timestamp || null,
        };
      });
  }

  const customerSteps = Array.isArray(execution.customer_flow_steps) ? execution.customer_flow_steps : [];
  if (customerSteps.length > 0) {
    return [...customerSteps]
      .sort((a, b) => Number(a.step_number || 0) - Number(b.step_number || 0))
      .map((step, idx) => {
        const details = step.details && typeof step.details === 'object' ? (step.details as Record<string, unknown>) : null;
        const summary = typeof details?.summary === 'string' ? details.summary : '';
        return {
          key: `customer-${step.step_number}-${idx}`,
          stepNumber: Number(step.step_number || idx + 1),
          label: String(step.label || `Step ${idx + 1}`),
          summary,
          outcome: String(step.outcome || ''),
          timestamp: step.timestamp || null,
        };
      });
  }

  return [];
}

function executionWorkerSections(task: Task | null, execution: TaskExecutionDetail | null): ExecutionWorkerSectionRow[] {
  if (!execution) return [];

  const configuredSections = Array.isArray(execution.worker_flows)
    ? execution.worker_flows.filter((section) => {
        const sectionSteps = Array.isArray(section?.flow_steps) ? section.flow_steps : [];
        const sectionVideos = Array.isArray(section?.videos) ? section.videos : [];
        return sectionSteps.length > 0 || sectionVideos.length > 0;
      })
    : [];

  if (configuredSections.length > 0) {
    return configuredSections.map((section: WorkerFlowSection, sectionIndex: number) => {
      const workerLabel = String(section.worker_label || section.worker || 'Worker');
      const sectionSteps = Array.isArray(section.flow_steps) ? section.flow_steps : [];
      const rows = flowStepsToRows(sectionSteps, `worker-${section.worker}-${sectionIndex}`);
      const videos = Array.isArray(section.videos)
        ? section.videos.filter(
            (video) => Boolean(video?.available && typeof video.url === 'string' && video.url.trim().length > 0)
          )
        : [];
      return {
        key: `${section.worker}-${sectionIndex}`,
        workerLabel,
        sourceLabel: executionSourceLabel(workerLabel, section.source || null),
        rows,
        videos,
      };
    });
  }

  const fallbackWorkerLabel = executionWorkerLabel(task, execution);
  const fallbackVideos = Array.isArray(execution.audit_videos)
    ? execution.audit_videos.filter(
        (video) => Boolean(video?.available && typeof video.url === 'string' && video.url.trim().length > 0)
      )
    : [];
  const fallbackRows = executionRows(execution);
  return [
    {
      key: 'fallback',
      workerLabel: fallbackWorkerLabel,
      sourceLabel: executionSourceLabel(fallbackWorkerLabel, execution.timeline_source),
      rows: fallbackRows,
      videos: fallbackVideos,
    },
  ];
}

export function TaskDetailScreen() {
  const route = useRoute<R>();
  const navigation = useNavigation<Nav>();
  const { opsWorkspace: selectedOpsWorkspace } = useOpsWorkspace();
  const { profiles, selectedProfileId } = useProfiles();
  const { width, height } = useWindowDimensions();

  const compactUi = width <= 440 || height <= 760;

  const { taskId, opsWorkspace: routeOpsWorkspace, opsDomain: routeOpsDomain, focusAsk } = route.params;
  const entity = useMemo(() => parseMobileEntityId(taskId), [taskId]);
  const activeDomain: OpsDomain = routeOpsWorkspace || routeOpsDomain || selectedOpsWorkspace;
  const activeProfile = useMemo(
    () => profiles.find((profile) => profile.id === selectedProfileId) || null,
    [profiles, selectedProfileId]
  );
  const governModeEnabled = useMemo(() => isGovernModeEnabled(activeProfile), [activeProfile]);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [task, setTask] = useState<Task | null>(null);
  const [executionDetail, setExecutionDetail] = useState<TaskExecutionDetail | null>(null);
  const [loadingExecution, setLoadingExecution] = useState(false);
  const [executionFlowCollapsed, setExecutionFlowCollapsed] = useState(false);
  const [mutating, setMutating] = useState(false);

  const [askText, setAskText] = useState('');
  const [toolsOpen, setToolsOpen] = useState(false);
  const [toolQuery, setToolQuery] = useState('');
  const [editOpen, setEditOpen] = useState(false);
  const [editSaving, setEditSaving] = useState(false);
  const [editError, setEditError] = useState<string | null>(null);
  const [editForm, setEditForm] = useState<TaskEditFormState | null>(null);
  const [takeoverLoading, setTakeoverLoading] = useState(false);
  const [takeoverMessage, setTakeoverMessage] = useState<string | null>(null);
  const [takeoverError, setTakeoverError] = useState<string | null>(null);
  const [attachmentsLoading, setAttachmentsLoading] = useState(false);
  const [attachmentsError, setAttachmentsError] = useState<string | null>(null);
  const [attachments, setAttachments] = useState<DocumentAccessUrlResponse[]>([]);
  const [growthInsight, setGrowthInsight] = useState<GrowthSignalInsight | null>(null);
  const [growthInsightLoading, setGrowthInsightLoading] = useState(false);
  const [growthInsightAnalyzing, setGrowthInsightAnalyzing] = useState(false);
  const [growthInsightError, setGrowthInsightError] = useState<string | null>(null);
  const [growthInsightExpanded, setGrowthInsightExpanded] = useState(false);
  const [growthPostExpanded, setGrowthPostExpanded] = useState(false);
  const [growthLeadArtifacts, setGrowthLeadArtifacts] = useState<GrowthArtifact[]>([]);
  const [growthLeadArtifactsLoading, setGrowthLeadArtifactsLoading] = useState(false);
  const [growthLeadArtifactsError, setGrowthLeadArtifactsError] = useState<string | null>(null);
  const askInputRef = useRef<TextInput | null>(null);

  const toolItems = useMemo(() => buildToolItems(activeDomain, toolQuery), [activeDomain, toolQuery]);

  const load = useCallback(async () => {
    setError(null);
    try {
      if (fixturesEnabled) {
        const seeded = getFixtureTaskById(taskId, activeDomain);
        setTask(seeded);
        setExecutionDetail(null);
        setLoadingExecution(false);
        if (!seeded) setError('Task not found');
        return;
      }

      if (!entity.id) {
        setTask(null);
        setExecutionDetail(null);
        setLoadingExecution(false);
        setError('Task not found');
        return;
      }

      if (entity.kind === 'growth-signal') {
        const signal = await getGrowthSignal(entity.id);
        setTask(mapGrowthBoardCardToTask(mapSignalToGrowthBoardCard(signal)));
        setExecutionDetail(null);
        setLoadingExecution(false);
        return;
      }

      if (entity.kind === 'growth-lead') {
        const lead = await getGrowthLead(entity.id);
        setTask(mapGrowthBoardCardToTask(mapLeadToGrowthBoardCard(lead)));
        setExecutionDetail(null);
        setLoadingExecution(false);
        return;
      }

      const found = await fetchTaskById(entity.id);
      setTask(found);
      setExecutionFlowCollapsed(false);
      setLoadingExecution(true);
      try {
        const detail = await fetchTaskExecutionDetail(entity.id);
        setExecutionDetail(detail);
      } catch {
        setExecutionDetail(null);
      } finally {
        setLoadingExecution(false);
      }
    } catch (err: any) {
      setError(err?.message || 'Failed to load task');
      setTask(null);
      setExecutionDetail(null);
      setLoadingExecution(false);
    }
  }, [activeDomain, entity.id, entity.kind, taskId]);

  useEffect(() => {
    (async () => {
      setLoading(true);
      await load();
      setLoading(false);
    })();
  }, [load]);

  useEffect(() => {
    if (!focusAsk || loading || !task) return;
    const t = setTimeout(() => askInputRef.current?.focus(), 150);
    return () => clearTimeout(t);
  }, [focusAsk, loading, task]);

  useEffect(() => {
    setTakeoverLoading(false);
    setTakeoverMessage(null);
    setTakeoverError(null);
    setGrowthPostExpanded(false);
    setGrowthLeadArtifacts([]);
    setGrowthLeadArtifactsError(null);
    setGrowthLeadArtifactsLoading(false);
  }, [entity.id]);

  const taskWorkspace: TaskDetailsWorkspace = task ? getTaskDetailsWorkspace(task) : 'finance';
  const growthSignalId = useMemo(() => {
    if (!task) return null;
    if (entity.kind === 'growth-signal' && entity.id) return entity.id;

    const extracted = (task.extracted_data || {}) as Record<string, any>;
    const fromGrowthEntity =
      String(extracted.growth_entity_type || '').toLowerCase().trim() === 'signal'
        ? extracted.growth_entity_id
        : null;
    const candidates = [fromGrowthEntity, extracted.signal_id, extracted.raw?.id];
    for (const candidate of candidates) {
      const value = String(candidate || '').trim();
      if (value) return value;
    }

    const taskId = String(task.id || '').trim();
    const signalPrefix = 'growth-signal:';
    if (taskId.toLowerCase().startsWith(signalPrefix)) {
      const value = taskId.slice(signalPrefix.length).trim();
      if (value) return value;
    }
    if (String(task.task_type || '').toLowerCase().trim() === 'growth_signal' && taskId && !taskId.includes(':')) {
      return taskId;
    }
    return null;
  }, [entity.id, entity.kind, task]);

  const fetchGrowthInsight = useCallback(
    async ({ silent = false }: { silent?: boolean } = {}): Promise<GrowthSignalInsight | null> => {
      if (!growthSignalId) {
        setGrowthInsight(null);
        setGrowthInsightError(null);
        if (!silent) setGrowthInsightLoading(false);
        return null;
      }

      if (!silent) setGrowthInsightLoading(true);
      setGrowthInsightError(null);
      try {
        const insight = await getGrowthSignalInsight(growthSignalId);
        setGrowthInsight(insight);
        setGrowthInsightExpanded(true);
        return insight;
      } catch (err) {
        if (isInsightMissingError(err)) {
          setGrowthInsight(null);
          return null;
        }
        const message =
          err && typeof err === 'object' && 'message' in err
            ? String((err as any).message)
            : 'Failed to load AI analysis.';
        setGrowthInsightError(message);
        return null;
      } finally {
        if (!silent) setGrowthInsightLoading(false);
      }
    },
    [growthSignalId]
  );

  const handleAnalyzeGrowthSignal = useCallback(async () => {
    if (!growthSignalId || growthInsightAnalyzing) return;
    setGrowthInsightAnalyzing(true);
    setGrowthInsightError(null);
    try {
      await analyzeGrowthSignals([growthSignalId]);
      let resolved: GrowthSignalInsight | null = null;
      for (let attempt = 0; attempt < 6; attempt += 1) {
        // eslint-disable-next-line no-await-in-loop
        await new Promise((resolve) => setTimeout(resolve, attempt === 0 ? 1200 : 1800));
        // eslint-disable-next-line no-await-in-loop
        resolved = await fetchGrowthInsight({ silent: true });
        if (resolved) break;
      }
      if (!resolved) {
        setGrowthInsightError('Analysis queued. It may take a few seconds to appear.');
      }
    } catch (err) {
      const message =
        err && typeof err === 'object' && 'message' in err
          ? String((err as any).message)
          : 'Failed to trigger analysis.';
      setGrowthInsightError(message);
    } finally {
      setGrowthInsightAnalyzing(false);
    }
  }, [fetchGrowthInsight, growthInsightAnalyzing, growthSignalId]);

  useEffect(() => {
    const shouldLoad = taskWorkspace === 'growth-signal' && !!growthSignalId;
    if (!shouldLoad) {
      setGrowthInsight(null);
      setGrowthInsightError(null);
      setGrowthInsightLoading(false);
      setGrowthInsightAnalyzing(false);
      return;
    }
    void fetchGrowthInsight();
  }, [fetchGrowthInsight, growthSignalId, taskWorkspace]);

  const handleEditFieldChange = useCallback((field: keyof TaskEditFormState, value: string) => {
    setEditForm((prev) => (prev ? { ...prev, [field]: value } : prev));
  }, []);

  const openEditDetails = useCallback(() => {
    if (!task) return;
    setEditForm(buildEditFormFromTask(task));
    setEditError(null);
    setEditOpen(true);
  }, [task]);

  const closeEditDetails = useCallback(() => {
    if (editSaving) return;
    setEditOpen(false);
    setEditError(null);
  }, [editSaving]);

  const saveEditDetails = useCallback(async () => {
    if (!task || !editForm || editSaving || !entity.id) return;

    setEditSaving(true);
    setEditError(null);
    try {
      if (fixturesEnabled) {
        const patchedExtracted: Record<string, any> = {
          ...(task.extracted_data || {}),
          vendor: editForm.vendor,
          category: editForm.category,
          date: editForm.date,
          description: editForm.description,
        };
        if (taskWorkspace === 'finance') {
          patchedExtracted.currency = editForm.currency;
          patchedExtracted.invoice_number = editForm.invoiceNumber;
          patchedExtracted.due_on = editForm.dueOn;
          patchedExtracted.tax_code = editForm.taxCode;
          patchedExtracted.vat_number = editForm.vatNumber;
          const rawTax = String(editForm.tax || '').trim();
          if (!rawTax) {
            patchedExtracted.tax = null;
          } else {
            const taxNum = Number(rawTax);
            patchedExtracted.tax = Number.isFinite(taxNum) ? taxNum : rawTax;
          }
          if (editForm.amount.trim()) {
            const amountNum = Number(editForm.amount);
            if (Number.isFinite(amountNum)) patchedExtracted.amount = amountNum;
          } else {
            patchedExtracted.amount = null;
          }
        }
        setTask({ ...task, summary: editForm.summary, extracted_data: patchedExtracted });
        setEditOpen(false);
        return;
      }

      if (entity.kind === 'task') {
        const payload: Parameters<typeof updateTaskDetails>[0] = {
          taskId: entity.id,
          summary: normalizeOptionalText(editForm.summary),
          vendor: normalizeOptionalText(editForm.vendor),
          category: normalizeOptionalText(editForm.category),
          date: normalizeOptionalText(editForm.date),
          description: normalizeOptionalText(editForm.description),
        };
        if (taskWorkspace === 'finance') {
          const rawAmount = editForm.amount.trim();
          if (rawAmount === '') {
            payload.amount = null;
          } else {
            const parsed = Number(rawAmount);
            if (!Number.isFinite(parsed)) {
              throw new Error('Amount must be a valid number.');
            }
            payload.amount = parsed;
          }
          payload.currency = normalizeOptionalText(editForm.currency)?.toUpperCase() || null;
          payload.invoice_number = normalizeOptionalText(editForm.invoiceNumber);
          payload.due_on = normalizeOptionalText(editForm.dueOn);
          const rawTax = editForm.tax.trim();
          if (rawTax === '') {
            payload.tax = null;
          } else {
            const parsedTax = Number(rawTax);
            if (!Number.isFinite(parsedTax)) {
              throw new Error('Tax must be a valid number.');
            }
            payload.tax = parsedTax;
          }
          payload.tax_code = normalizeOptionalText(editForm.taxCode);
          payload.vat_number = normalizeOptionalText(editForm.vatNumber);
        }

        const updated = await updateTaskDetails({
          ...payload,
          businessProfileId: task.business_profile_id || null,
          opsDomain:
            activeDomain === 'growth'
              ? 'growth_ops'
              : activeDomain === 'engineering'
                ? 'engineering_ops'
                : activeDomain === 'legal'
                  ? 'legal_ops'
                  : 'finance_ops',
        });
        setTask(updated);
        setEditOpen(false);
        return;
      }

      if (entity.kind === 'growth-signal') {
        const source = normalizeSignalSource(editForm.vendor);
        const signalPayload: Parameters<typeof updateGrowthSignal>[0] = {
          id: entity.id,
          businessProfileId: task.business_profile_id || null,
          title: normalizeOptionalText(editForm.summary),
          content: normalizeOptionalText(editForm.description),
        };
        if (source) signalPayload.source = source;
        const updatedSignal = await updateGrowthSignal(signalPayload);
        setTask(mapGrowthBoardCardToTask(mapSignalToGrowthBoardCard(updatedSignal)));
        setEditOpen(false);
        return;
      }

      if (entity.kind === 'growth-lead') {
        await updateGrowthLead({
          id: entity.id,
          businessProfileId: task.business_profile_id || null,
          name: normalizeOptionalText(editForm.leadName || editForm.summary),
          company_name: normalizeOptionalText(editForm.leadCompany || editForm.vendor),
          job_title: normalizeOptionalText(editForm.leadTitle),
          email: normalizeOptionalText(editForm.leadEmail),
          linkedin_url: normalizeOptionalText(editForm.leadLinkedinUrl),
          notes: normalizeOptionalText(editForm.leadNotes || editForm.description),
        });

        const nextStage = String(editForm.leadStage || '').trim().toLowerCase();
        const currentStage = String(((task.extracted_data || {}) as Record<string, any>).growth_stage || '')
          .trim()
          .toLowerCase();
        if (nextStage && GROWTH_LEAD_STAGE_OPTIONS.includes(nextStage as (typeof GROWTH_LEAD_STAGE_OPTIONS)[number]) && nextStage !== currentStage) {
          await updateGrowthLeadStage({ id: entity.id, stage: nextStage, businessProfileId: task.business_profile_id || null });
        }

        const updatedLead = await getGrowthLead(entity.id);
        setTask(mapGrowthBoardCardToTask(mapLeadToGrowthBoardCard(updatedLead)));
        setEditOpen(false);
        return;
      }

      await load();
      setEditOpen(false);
    } catch (err: any) {
      setEditError(err?.message || 'Failed to save task details');
    } finally {
      setEditSaving(false);
    }
  }, [editForm, editSaving, entity.id, entity.kind, load, task, taskWorkspace]);

  const mutateStatus = useCallback(
    async (status: string) => {
      if (!task || mutating) return;
      setMutating(true);
      const prev = task;
      setTask({ ...task, status });
      try {
        if (!fixturesEnabled) {
          if (entity.kind === 'growth-signal') {
            if (status === 'approved') {
              await qualifyGrowthSignal(entity.id, task.business_profile_id || null);
              navigation.goBack();
              return;
            }
            if (status === 'rejected') {
              await dismissGrowthSignal(entity.id, undefined, task.business_profile_id || null);
              navigation.goBack();
              return;
            }
            await load();
            return;
          }

          if (entity.kind === 'growth-lead') {
            if (status === 'approved') {
              await updateGrowthLeadStage({ id: entity.id, stage: 'converted', businessProfileId: task.business_profile_id || null });
              navigation.goBack();
              return;
            }
            if (status === 'rejected') {
              await unqualifyGrowthLead(entity.id, task.business_profile_id || null);
              navigation.goBack();
              return;
            }
            if (status === 'needs_context') {
              await updateGrowthLeadStage({ id: entity.id, stage: 'engaged', businessProfileId: task.business_profile_id || null });
              await load();
              return;
            }
            await load();
            return;
          }

          if (status === 'approved' || status === 'rejected' || status === 'pending' || status === 'needs_context') {
            const key =
              status === 'approved'
                ? 'approve_task'
                : status === 'rejected'
                  ? 'reject_task'
                  : status === 'pending'
                    ? 'requeue_task'
                    : 'request_context';
            const response = await executeCapability({
              key,
              scope: buildGovernCapabilityScope({
                businessProfileId: task.business_profile_id || null,
                opsWorkspace: activeDomain,
                opsDomain: activeDomain,
                taskId: entity.id,
                modeContext: 'task',
              }),
              args:
                status === 'needs_context'
                  ? {
                      taskId: entity.id,
                      message:
                        activeDomain === 'engineering'
                          ? 'Human review or missing implementation context is required before the agent can continue.'
                          : 'Additional context is required before the agent can continue.',
                    }
                  : { taskId: entity.id },
              confirmed: true,
            });
            const updatedTask = response.result?.data?.task as Task | undefined;
            if (updatedTask) {
              setTask(updatedTask);
              return;
            }
          }

          const verifiedAt = ['approved', 'rejected'].includes(status) ? new Date().toISOString() : undefined;
          const updated = await updateTaskStatus({ taskId: entity.id, status, verifiedAt });
          setTask(updated);
        }
      } catch {
        setTask(prev);
      } finally {
        setMutating(false);
      }
    },
    [activeDomain, entity.id, entity.kind, load, mutating, navigation, task]
  );

  const openAskThread = useCallback(() => {
    if (!task) return;
    const prompt = askText.trim();
    setAskText('');
    navigation.navigate('ChatThreadNew', {
      opsWorkspace: activeDomain,
      opsDomain: activeDomain,
      taskId: task.id,
      prompt: prompt || undefined,
      title: task.summary || 'Task chat',
      source: 'task',
    });
  }, [activeDomain, askText, navigation, task]);

  const handleNavigateTab = useCallback(
    (next: BottomTabKey) => {
      if (next === 'home') {
        navigation.navigate('Main', { screen: 'Home', params: { opsWorkspace: activeDomain, opsDomain: activeDomain } });
        return;
      }
      if (next === 'inbox') {
        navigation.navigate('Main', { screen: 'Inbox', params: { opsWorkspace: activeDomain, opsDomain: activeDomain } });
        return;
      }
      if (next === 'live') {
        navigation.navigate('Main', { screen: 'Live', params: { opsWorkspace: activeDomain, opsDomain: activeDomain } });
        return;
      }
      navigation.navigate('Main', {
        screen: 'More',
        params: { screen: 'MoreHome', params: { opsWorkspace: activeDomain, opsDomain: activeDomain } },
      });
    },
    [activeDomain, navigation]
  );

  const bottomReserved = compactUi ? 248 : 270;
  const confidence = clamp(task?.confidence_score);
  const isHighConf = confidence >= 70;
  const showFinanceAmount = taskWorkspace === 'finance';
  const showAuthStateCardBase = taskWorkspace === 'finance' || taskWorkspace === 'engineering';
  const showExtractedData = taskWorkspace !== 'engineering' && taskWorkspace !== 'growth-lead';
  const amount = task ? amountLabel(task) : '';
  const statusColors = statusPillColors(task?.status || 'pending');
  const eventTime = formatDateTime(task?.created_at || task?.verified_at || null);
  const extractedRows = task ? buildExtractedRows(task, taskWorkspace) : [];
  const engineeringIssueRows = taskWorkspace === 'engineering' && task ? buildEngineeringIssueRows(task) : [];
  const extracted = (task?.extracted_data || {}) as Record<string, unknown>;
  const linearUrl =
    extracted.linear && typeof extracted.linear === 'object'
      ? String((extracted.linear as Record<string, unknown>).url || '').trim()
      : '';
  const engineeringDescription =
    taskWorkspace === 'engineering'
      ? String(extracted.description || '').trim()
      : '';
  const engineeringExternalUrl =
    taskWorkspace === 'engineering'
      ? String(extracted.external_url || linearUrl || '').trim()
      : '';
  const extractedRaw = extracted.raw && typeof extracted.raw === 'object' ? (extracted.raw as Record<string, unknown>) : null;
  const extractedRawEngagement =
    extractedRaw?.engagement && typeof extractedRaw.engagement === 'object'
      ? (extractedRaw.engagement as Record<string, unknown>)
      : null;
  const growthPostUrl = String(extracted.original_post_url || extractedRaw?.source_url || '').trim();
  const growthPostContent = String(extracted.post_content || extractedRaw?.content || extractedRaw?.title || '').trim();
  const growthPostCanExpand = growthPostContent.length > 320;
  const growthCommentsRaw = Array.isArray(extracted.post_comments)
    ? extracted.post_comments
    : Array.isArray(extractedRaw?.comments)
      ? extractedRaw.comments
      : [];
  const growthComments = growthCommentsRaw
    .map((item) => {
      if (!item || typeof item !== 'object') return null;
      const row = item as Record<string, unknown>;
      const text = String(row.text || '').trim();
      if (!text) return null;
      return {
        author: String(row.author || 'Unknown author').trim(),
        postedAgo: String(row.posted_ago || '').trim(),
        text,
      };
    })
    .filter((value): value is { author: string; postedAgo: string; text: string } => Boolean(value));
  const growthImpressions =
    extracted.impressions ??
    extractedRawEngagement?.impressions ??
    extractedRaw?.impressions ??
    extractedRaw?.views ??
    null;
  const growthReactions =
    extracted.reactions ??
    extractedRawEngagement?.likes ??
    extractedRaw?.score ??
    null;
  const growthCommentsCount =
    extracted.comments_count ??
    extractedRaw?.num_comments ??
    (growthComments.length > 0 ? growthComments.length : null);
  const growthLeadId = (() => {
    if (taskWorkspace !== 'growth-lead') return null;
    if (entity.kind === 'growth-lead' && entity.id) return entity.id;
    const fromGrowthEntity =
      String(extracted.growth_entity_type || '').toLowerCase().trim() === 'lead'
        ? extracted.growth_entity_id
        : null;
    const candidates = [
      fromGrowthEntity,
      extracted.lead_id,
      extractedRaw?.lead_id,
      (extractedRaw && typeof extractedRaw.id !== 'undefined') ? extractedRaw.id : null,
    ];
    for (const candidate of candidates) {
      const value = String(candidate || '').trim();
      if (value) return value;
    }
    const rawTaskId = String(task?.id || '').trim();
    const leadPrefixes = ['growth-lead:', 'growth_lead:'];
    const normalizedTaskId = rawTaskId.toLowerCase();
    for (const prefix of leadPrefixes) {
      if (normalizedTaskId.startsWith(prefix)) {
        const value = rawTaskId.slice(prefix.length).trim();
        if (value) return value;
      }
    }
    if (String(task?.task_type || '').toLowerCase().trim() === 'growth_lead' && rawTaskId && !rawTaskId.includes(':')) {
      return rawTaskId;
    }
    return null;
  })();
  const growthLeadRaw = taskWorkspace === 'growth-lead' && extractedRaw ? extractedRaw : null;
  const growthLeadEnrichment = (() => {
    if (taskWorkspace !== 'growth-lead') return null;
    const fromRaw = growthLeadRaw?.enrichment_data;
    if (fromRaw && typeof fromRaw === 'object' && !Array.isArray(fromRaw)) {
      return fromRaw as Record<string, unknown>;
    }
    const fromExtracted = extracted.enrichment_data;
    if (fromExtracted && typeof fromExtracted === 'object' && !Array.isArray(fromExtracted)) {
      return fromExtracted as Record<string, unknown>;
    }
    return null;
  })();
  const growthLeadSourceSignalSnapshot = toGrowthSourceSignalSnapshot(
    growthLeadEnrichment?.source_signal ??
      growthLeadRaw?.source_signal ??
      extracted.source_signal
  );
  const growthLeadEnrichmentEntries = growthLeadEnrichment
    ? Object.entries(growthLeadEnrichment).filter(([key]) => String(key).toLowerCase() !== 'source_signal')
    : [];
  const sortedGrowthLeadArtifacts = [...growthLeadArtifacts].sort((a, b) => {
    const aTime = new Date(a.created_at || 0).getTime();
    const bTime = new Date(b.created_at || 0).getTime();
    return bTime - aTime;
  });
  useEffect(() => {
    let cancelled = false;

    if (taskWorkspace !== 'growth-lead' || !growthLeadId) {
      setGrowthLeadArtifacts([]);
      setGrowthLeadArtifactsError(null);
      setGrowthLeadArtifactsLoading(false);
      return;
    }

    setGrowthLeadArtifactsLoading(true);
    setGrowthLeadArtifactsError(null);
    void fetchGrowthArtifacts({ leadId: growthLeadId })
      .then((rows) => {
        if (cancelled) return;
        setGrowthLeadArtifacts(Array.isArray(rows) ? rows : []);
      })
      .catch((error) => {
        if (cancelled) return;
        const message =
          error && typeof error === 'object' && 'message' in error
            ? String((error as any).message)
            : 'Failed to load lead artifacts.';
        setGrowthLeadArtifacts([]);
        setGrowthLeadArtifactsError(message);
      })
      .finally(() => {
        if (!cancelled) setGrowthLeadArtifactsLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [growthLeadId, task?.id, taskWorkspace]);
  const insightActionTone = insightActionColors(growthInsight?.recommended_action || '');
  const insightIntentScore = Math.max(
    0,
    Math.min(100, Math.round(Number(growthInsight?.intent_score || 0)))
  );
  const attachmentRefs = collectAttachmentRefs(extracted);
  const attachmentSignature = attachmentRefs.map((ref) => `${ref.kind}:${ref.value}`).join('|');
  const doccliJobId = String(extracted.doccli_job_id || '').trim();
  const authState = String(executionDetail?.auth_state || extracted.auth_state || 'unknown')
    .trim()
    .toLowerCase();
  const authStateLabel = authState.replace(/_/g, ' ');
  const authProfileState = String(
    executionDetail?.auth_profile_state ||
      extracted.auth_profile_state ||
      extracted.auth_profile ||
      extracted.profile ||
      'unknown'
  )
    .trim()
    .toLowerCase();
  const authPolicy = String(executionDetail?.auth_policy || extracted.auth_policy || extracted.policy || 'session_only')
    .trim()
    .toLowerCase();
  const blockedReason = String(executionDetail?.blocked_reason || extracted.blocked_reason || '').trim();
  const reauthRequired = Boolean(executionDetail?.reauth_handoff_required || extracted.reauth_handoff_required);
  const graduationReason = String(executionDetail?.graduation_reason || extracted.graduation_reason || '').trim();
  const graduationConfidenceRaw = executionDetail?.graduation_confidence ?? extracted.graduation_confidence;
  const graduationThresholdRaw = executionDetail?.graduation_threshold ?? extracted.graduation_threshold;
  const graduationConfidence =
    typeof graduationConfidenceRaw === 'number'
      ? graduationConfidenceRaw
      : Number.isFinite(Number(graduationConfidenceRaw))
        ? Number(graduationConfidenceRaw)
        : null;
  const graduationThreshold =
    typeof graduationThresholdRaw === 'number'
      ? graduationThresholdRaw
      : Number.isFinite(Number(graduationThresholdRaw))
        ? Number(graduationThresholdRaw)
        : null;
  const contextQualityRaw = executionDetail?.context_quality_score ?? extracted.context_quality_score;
  const contextQualityScore =
    typeof contextQualityRaw === 'number'
      ? contextQualityRaw
      : Number.isFinite(Number(contextQualityRaw))
        ? Number(contextQualityRaw)
        : null;
  const reauthRequestedAt = String(executionDetail?.reauth_requested_at || extracted.reauth_requested_at || '').trim();
  const authProbeFinalUrl = String(executionDetail?.auth_probe_final_url || extracted.auth_probe_final_url || '').trim();
  const needsContextReasonRaw = String(extracted.needs_context_reason || '').trim();
  const managedAuthProvider = inferManagedAuthProvider({
    explicitProvider: executionDetail?.managed_auth_provider || extracted.managed_auth_provider,
    authProbeFinalUrl,
    needsContextReason: needsContextReasonRaw,
    taskType: task?.task_type,
  });
  const managedAuthProviderName = providerDisplayName(managedAuthProvider);
  const managedAuthSessionLabel =
    managedAuthProvider === 'unknown' ? 'your session' : `your ${managedAuthProviderName} session`;
  const hasAuthHandoffSignal =
    reauthRequired ||
    authState === 'unauthenticated' ||
    authProfileState === 'blocked' ||
    authProfileState === 'stale' ||
    isAuthBlockedReason(blockedReason) ||
    Boolean(reauthRequestedAt || executionDetail?.browser_context_request_id);
  const showAuthStateCard = showAuthStateCardBase && hasAuthHandoffSignal;
  const needsContextReasonText = reauthRequired
    ? blockedReason === 'waf_block'
      ? `Session refresh is required, but ${managedAuthProviderName} is blocking the cloud browser. Start takeover from desktop/mobile managed auth and retry.`
      : `Session refresh is required to continue automation. Start takeover to refresh ${managedAuthSessionLabel}.`
    : graduationReason === 'below_threshold'
      ? 'Graduation score is below the configured threshold.'
      : graduationReason === 'invoice_found'
        ? 'Invoice evidence found but additional review is still required.'
      : graduationReason
          ? 'Graduation score policy requested human context.'
          : needsContextReasonRaw || 'Additional context is required to proceed.';
  const workerSections = executionWorkerSections(task, executionDetail);
  const flowRows = workerSections.flatMap((section) => section.rows);
  const auditModePreference = executionDetail?.audit_mode_preference || 'timeline';
  const auditModeEffective = executionDetail?.audit_mode_effective || 'timeline';
  const auditVideos = workerSections.flatMap((section) => section.videos);
  const hasRetroAuditVideo = auditVideos.length > 0;
  const showVideoFirstAudit = auditModeEffective === 'retro_video' && hasRetroAuditVideo;
  const showAuditFallbackBadge = Boolean(executionDetail?.audit_fallback_applied);
  const hasExecutionTimeline =
    workerSections.some((section) => section.rows.length > 0 || section.videos.length > 0) ||
    (executionDetail?.timeline_event_count || 0) > 0 ||
    (Array.isArray(executionDetail?.execution_timeline) && (executionDetail?.execution_timeline?.length || 0) > 0);
  const isWaitingForFirstStep = String(executionDetail?.timeline_state || '') === 'waiting_for_first_step';
  const workerLabel =
    workerSections.length > 1
      ? 'Multi Worker'
      : workerSections.length === 1
        ? workerSections[0].workerLabel
        : executionWorkerLabel(task, executionDetail);
  const timelineSource = workerSections.length > 1 ? null : workerSections[0]?.sourceLabel || null;
  const openExternalUrl = useCallback(async (url: string, title: string) => {
    const target = String(url || '').trim();
    if (!target) return;
    try {
      const supported = await Linking.canOpenURL(target);
      if (!supported) {
        Alert.alert(title, target);
        return;
      }
      await Linking.openURL(target);
    } catch {
      Alert.alert(title, 'Please try again.');
    }
  }, []);
  const openInAppDocumentViaDeepLink = useCallback(
    async (url: string): Promise<boolean> => {
      const target = String(url || '').trim();
      if (!target) return false;

      const deepLink = `stimulir://webapp?url=${encodeURIComponent(target)}`;
      try {
        await Linking.openURL(deepLink);
        return true;
      } catch {
        // Fall through to direct in-app navigation.
      }

      try {
        navigation.navigate('WebApp', { url: target });
        return true;
      } catch {
        return false;
      }
    },
    [navigation]
  );
  const resolveAttachmentAccessUrl = useCallback(
    async (doc: DocumentAccessUrlResponse): Promise<string> => {
      const fallback = String(doc.access_url || '').trim();
      const documentId = String(doc.document_id || '').trim();
      const source = String(doc.source || '').trim().toLowerCase();
      if (!documentId || documentId.startsWith('direct-url-') || source === 'direct_url') {
        return fallback;
      }

      try {
        const refreshed = await createDocumentAccessUrl(documentId, { download: false });
        const nextUrl = String(refreshed?.access_url || '').trim();
        if (!nextUrl) return fallback;
        return nextUrl;
      } catch {
        return fallback;
      }
    },
    []
  );
  const openManagedAuthNativeRoute = useCallback(
    async (url: string, requestId?: string): Promise<boolean> => {
      const normalizedRequestId = String(requestId || '').trim();
      const normalizeTargetUrl = (value: string): string => {
        let target = String(value || '').trim();
        if (!target) return '';
        try {
          const parsed = new URL(target);
          const isLocalHost = parsed.hostname === 'localhost' || parsed.hostname === '127.0.0.1';
          if (parsed.protocol === 'http:' && !isLocalHost) {
            parsed.protocol = 'https:';
          }
          target = parsed.toString();
        } catch {
          // Keep original URL when parsing fails.
        }
        return target;
      };
      const target = normalizeTargetUrl(url);
      if (!target) return false;
      try {
        navigation.navigate('ManagedAuth', {
          url: target,
          title: `${managedAuthProviderName} Managed Auth`,
          ...(normalizedRequestId ? { requestId: normalizedRequestId } : {}),
        });
        return true;
      } catch {
        try {
          const requestQuery = normalizedRequestId ? `&request_id=${encodeURIComponent(normalizedRequestId)}` : '';
          const deepLink = `stimulir://managed-auth?url=${encodeURIComponent(target)}${requestQuery}`;
          await Linking.openURL(deepLink);
          return true;
        } catch {
          return false;
        }
      }
    },
    [managedAuthProviderName, navigation]
  );
  const fetchExecutionDetail = useCallback(async (): Promise<TaskExecutionDetail | null> => {
    if (fixturesEnabled || entity.kind !== 'task' || !entity.id) return null;
    try {
      const detail = await fetchTaskExecutionDetail(entity.id);
      setExecutionDetail(detail);
      return detail;
    } catch {
      return null;
    }
  }, [entity.id, entity.kind]);

  const runTakeoverAction = useCallback(
    async (action: 'start' | 'complete') => {
      if (fixturesEnabled || entity.kind !== 'task' || !entity.id) return;

      let current = executionDetail;
      for (let i = 0; i < 3; i += 1) {
        const reqId = String(current?.browser_context_request_id || '').trim();
        if (reqId) break;
        // Worker may set reauth flags before creating BrowserContextRequest row.
        // Retry a couple times so mobile does not dead-end on missing request id.
        // eslint-disable-next-line no-await-in-loop
        current = await fetchExecutionDetail();
        if (String(current?.browser_context_request_id || '').trim()) break;
        // eslint-disable-next-line no-await-in-loop
        await new Promise((resolve) => setTimeout(resolve, 400));
      }

      const requestId = String(current?.browser_context_request_id || '').trim();
      if (!requestId) {
        setTakeoverError('No takeover request id available yet. Please wait a moment and retry.');
        setTakeoverMessage(null);
        return;
      }

      setTakeoverLoading(true);
      setTakeoverError(null);
      setTakeoverMessage(action === 'start' ? 'Starting takeover...' : 'Resuming automation...');

      try {
        if (action === 'start') {
          const response = await startBrowserContextTakeover(requestId);
          const viewerUrl = String(response?.viewer_url_mobile || response?.viewer_url || '').trim();
          if (viewerUrl) {
            const openedInApp = await openManagedAuthNativeRoute(viewerUrl, requestId);
            if (openedInApp) {
              setTakeoverMessage(`Takeover started in native ${managedAuthProviderName} managed auth. Complete login, then tap Snapshot + Resume.`);
            } else {
              setTakeoverMessage('Takeover started. Unable to open the native managed auth screen automatically; complete login, then tap Resume Automation.');
            }
          } else {
            setTakeoverMessage('Takeover started. Open the managed auth session, then tap Resume Automation.');
          }
        } else {
          await completeBrowserContextTakeover(requestId, {});
          setTakeoverMessage('Resume requested. If session is refreshed, automation will re-queue shortly.');
        }
        await fetchExecutionDetail();
      } catch (error) {
        const message =
          error && typeof error === 'object' && 'message' in error
            ? String((error as any).message)
            : 'Takeover request failed';
        setTakeoverError(message);
        setTakeoverMessage(null);
      } finally {
        setTakeoverLoading(false);
      }
    },
    [entity.id, entity.kind, executionDetail, fetchExecutionDetail, managedAuthProviderName, openManagedAuthNativeRoute]
  );

  useEffect(() => {
    let cancelled = false;
    const refs = attachmentRefs;

    const run = async () => {
      if (!task || (refs.length === 0 && !doccliJobId)) {
        setAttachments([]);
        setAttachmentsError(null);
        setAttachmentsLoading(false);
        return;
      }

      setAttachmentsLoading(true);
      setAttachmentsError(null);
      try {
        const resolved = refs.length > 0
          ? await Promise.all(
              refs.map(async (ref, index) => {
                if (ref.kind === 'url') {
                  return directUrlToAttachmentDoc(ref.value, index);
                }
                try {
                  return await createDocumentAccessUrl(ref.value, { download: false });
                } catch {
                  return null;
                }
              })
            )
          : [];

        if (cancelled) return;
        let available = resolved.filter(
          (item): item is DocumentAccessUrlResponse => Boolean(item && item.access_url)
        );

        if (available.length === 0 && doccliJobId) {
          try {
            const job = await getBankStatementJob(doccliJobId);
            const fallbackUrls = [job?.output_csv_url, job?.output_json_url]
              .map((value) => String(value || '').trim())
              .filter((value) => isLikelyFileUrl(value));
            available = fallbackUrls.map((url, index) => directUrlToAttachmentDoc(url, index));
          } catch {
            // Ignore fallback errors and keep default warning.
          }
        }

        available = dedupeAttachments(available);
        setAttachments(available);
        if (available.length === 0) {
          setAttachmentsError('Attachment references were found, but no accessible files could be loaded.');
        }
      } catch {
        if (cancelled) return;
        setAttachments([]);
        setAttachmentsError('Failed to load attachments.');
      } finally {
        if (!cancelled) setAttachmentsLoading(false);
      }
    };

    void run();
    return () => {
      cancelled = true;
    };
  }, [attachmentSignature, doccliJobId, task?.id]);

  const showExecutionFlowSection =
    entity.kind === 'task' &&
    (loadingExecution ||
      hasExecutionTimeline ||
      isWaitingForFirstStep ||
      String(executionDetail?.timeline_source || '') === 'durable_events' ||
      showVideoFirstAudit ||
      showAuditFallbackBadge);

  return (
    <SafeAreaView style={styles.safe}>
      <View style={styles.navBar}>
        <TouchableOpacity style={styles.backBtn} onPress={() => navigation.goBack()}>
          <Icon name="arrow-left" size={16} color={colors.foreground} />
          <Text style={styles.backText}>Back</Text>
        </TouchableOpacity>

        <View style={styles.navCenter}>
          <Text style={styles.navTitle}>Task Detail</Text>
          <Text style={styles.navSubtitle} numberOfLines={1}>
            {task?.summary || String(taskId || '')}
          </Text>
        </View>

        <TouchableOpacity
          style={[styles.editBtn, (!task || mutating) && styles.editBtnDisabled]}
          onPress={openEditDetails}
          disabled={!task || mutating}
        >
          <Text style={styles.editBtnText}>Edit Details</Text>
        </TouchableOpacity>
      </View>

      {loading ? (
        <View style={styles.center}>
          <ActivityIndicator size="large" color={colors.primary} />
        </View>
      ) : !task ? (
        <View style={styles.center}>
          <Text style={styles.errorText}>{error || 'Task not found'}</Text>
        </View>
      ) : (
        <ScrollView style={styles.scroll} contentContainerStyle={[styles.scrollContent, { paddingBottom: bottomReserved }]}>
          <Text style={styles.taskTitle}>{task.summary || task.task_type}</Text>

          <View style={styles.taskMetaRow}>
            <View style={[styles.statusChip, { backgroundColor: statusColors.bg }]}>
              <Text style={[styles.statusChipText, { color: statusColors.text }]}>{statusLabel(task.status)}</Text>
            </View>
            {eventTime ? (
              <View style={styles.timeRow}>
                <Icon name="clock" size={17} color={colors.mutedForeground} />
                <Text style={styles.timeText}>{eventTime}</Text>
              </View>
            ) : null}
          </View>

          {showFinanceAmount ? (
            <View style={styles.amountCard}>
              <Text style={styles.amountLabel}>Amount</Text>
              <Text style={styles.amountValue}>{amount || '—'}</Text>
            </View>
          ) : null}

          <View style={styles.confCard}>
            <View style={styles.confHeader}>
              <Text style={styles.confTitle}>AI Confidence</Text>
              <View style={styles.confRight}>
                <Icon name={isHighConf ? 'trending-up' : 'trending-down'} size={22} color={isHighConf ? colors.success : colors.reject} />
                <Text style={[styles.confPercent, { color: isHighConf ? colors.success : colors.reject }]}>{confidence}%</Text>
              </View>
            </View>
            <View style={styles.confTrack}>
              <View style={[styles.confFill, { width: `${confidence}%`, backgroundColor: isHighConf ? colors.successStrong : colors.reject }]} />
            </View>
          </View>

          {task.status === 'needs_context' ? (
            <View style={styles.needsContextCard}>
              <Text style={styles.needsContextTitle}>NEEDS CONTEXT REASON</Text>
              <Text style={styles.needsContextBody}>{needsContextReasonText}</Text>
              {!reauthRequired && graduationReason ? (
                <Text style={styles.needsContextMeta}>
                  Graduation score:{' '}
                  {typeof graduationConfidence === 'number' ? `${(graduationConfidence * 100).toFixed(0)}%` : 'N/A'}
                  {typeof graduationThreshold === 'number' ? `, threshold: ${(graduationThreshold * 100).toFixed(0)}%` : ''}
                </Text>
              ) : null}
            </View>
          ) : null}

          {showAuthStateCard ? (
          <View style={styles.authCard}>
            <Text style={styles.sectionLabel}>AUTH STATE</Text>
            <View style={styles.authStateRow}>
              <View
                style={[
                  styles.authPill,
                  authState === 'authenticated'
                    ? styles.authPillSuccess
                    : authState === 'unauthenticated'
                      ? styles.authPillWarning
                      : styles.authPillNeutral,
                ]}
              >
                <Text
                  style={[
                    styles.authPillText,
                    authState === 'authenticated'
                      ? styles.authPillTextSuccess
                      : authState === 'unauthenticated'
                        ? styles.authPillTextWarning
                        : styles.authPillTextNeutral,
                  ]}
                >
                  {authStateLabel}
                </Text>
              </View>
              {blockedReason ? <Text style={styles.authMetaInline}>blocked: {blockedReason}</Text> : null}
            </View>
            <View style={styles.authMetaWrap}>
              <Text style={styles.authMetaInline}>profile: {authProfileState}</Text>
              <Text style={styles.authMetaInline}>policy: {authPolicy}</Text>
              <Text style={styles.authMetaInline}>provider: {managedAuthProviderName}</Text>
              {typeof contextQualityScore === 'number' ? (
                <Text style={styles.authMetaInline}>quality: {contextQualityScore}</Text>
              ) : null}
            </View>

            {reauthRequired ? (
              <View style={styles.takeoverWrap}>
                <Text style={styles.takeoverNotice}>
                  Session refresh required for {managedAuthSessionLabel}. Automation is paused until takeover is completed.
                </Text>

                <View style={styles.takeoverButtonRow}>
                  <TouchableOpacity
                    style={[styles.takeoverButton, styles.takeoverStartButton, takeoverLoading && styles.takeoverButtonDisabled]}
                    disabled={takeoverLoading}
                    onPress={() => void runTakeoverAction('start')}
                  >
                    <Text style={[styles.takeoverButtonText, styles.takeoverStartButtonText]}>Start Takeover</Text>
                  </TouchableOpacity>
                  <TouchableOpacity
                    style={[styles.takeoverButton, styles.takeoverResumeButton, takeoverLoading && styles.takeoverButtonDisabled]}
                    disabled={takeoverLoading}
                    onPress={() => void runTakeoverAction('complete')}
                  >
                    <Text style={[styles.takeoverButtonText, styles.takeoverResumeButtonText]}>Resume Automation</Text>
                  </TouchableOpacity>
                </View>

                {takeoverMessage || takeoverError ? (
                  <Text
                    style={[
                      styles.takeoverFeedback,
                      takeoverError ? styles.takeoverFeedbackError : styles.takeoverFeedbackInfo,
                    ]}
                  >
                    {takeoverError || takeoverMessage}
                  </Text>
                ) : null}

                {reauthRequestedAt || authProbeFinalUrl ? (
                  <View style={styles.takeoverMetaWrap}>
                    <Text style={styles.takeoverMetaText}>
                      {reauthRequestedAt ? `Requested: ${formatDateTime(reauthRequestedAt)}` : 'Requested: -'}
                    </Text>
                    {authProbeFinalUrl ? (
                      <TouchableOpacity
                        style={styles.takeoverProbeLink}
                        onPress={() => void openExternalUrl(authProbeFinalUrl, 'Cannot open probe URL')}
                      >
                        <Icon name="link" size={12} color={colors.mutedForeground} />
                        <Text style={styles.takeoverProbeLinkText} numberOfLines={1}>
                          Probe URL: {authProbeFinalUrl}
                        </Text>
                      </TouchableOpacity>
                    ) : null}
                  </View>
                ) : null}
              </View>
            ) : null}
          </View>
          ) : null}

          {taskWorkspace === 'growth-signal' ? (
            <View style={styles.growthInsightCard}>
              <Text style={styles.sectionLabel}>AI ANALYSIS</Text>

              {!growthInsight ? (
                <View style={styles.growthInsightEmptyRow}>
                  <View style={styles.growthInsightEmptyLeft}>
                    {growthInsightLoading || growthInsightAnalyzing ? (
                      <ActivityIndicator size="small" color={colors.mutedForeground} />
                    ) : (
                      <Icon name="zap" size={14} color={colors.mutedForeground} />
                    )}
                    <Text style={styles.growthInsightEmptyText}>
                      {growthInsightLoading ? 'Loading AI analysis...' : 'No AI analysis yet'}
                    </Text>
                  </View>
                  <TouchableOpacity
                    style={[styles.growthAnalyzeBtn, (growthInsightLoading || growthInsightAnalyzing) && styles.growthAnalyzeBtnDisabled]}
                    onPress={() => void handleAnalyzeGrowthSignal()}
                    disabled={growthInsightLoading || growthInsightAnalyzing || !growthSignalId}
                  >
                    {growthInsightAnalyzing ? (
                      <ActivityIndicator size="small" color={colors.primaryForeground} />
                    ) : (
                      <Icon name="zap" size={12} color={colors.primaryForeground} />
                    )}
                    <Text style={styles.growthAnalyzeBtnText}>
                      {growthInsightAnalyzing ? 'Analyzing...' : 'Analyze'}
                    </Text>
                  </TouchableOpacity>
                </View>
              ) : null}

              {growthInsightError ? (
                <Text style={styles.growthInsightErrorText}>{growthInsightError}</Text>
              ) : null}

              {growthInsight ? (
                <View style={styles.growthInsightResultWrap}>
                  <View style={styles.growthInsightHeader}>
                    <Text style={styles.growthInsightHeaderLabel}>Latest Analysis</Text>
                    <TouchableOpacity
                      style={[styles.growthAnalyzeBtn, styles.growthAnalyzeBtnSmall, growthInsightAnalyzing && styles.growthAnalyzeBtnDisabled]}
                      onPress={() => void handleAnalyzeGrowthSignal()}
                      disabled={growthInsightAnalyzing || !growthSignalId}
                    >
                      {growthInsightAnalyzing ? (
                        <ActivityIndicator size="small" color={colors.primaryForeground} />
                      ) : (
                        <Icon name="refresh-cw" size={12} color={colors.primaryForeground} />
                      )}
                      <Text style={styles.growthAnalyzeBtnText}>Re-analyze</Text>
                    </TouchableOpacity>
                  </View>

                  <View style={styles.growthInsightPanel}>
                    <TouchableOpacity
                      style={styles.growthInsightSummaryRow}
                      activeOpacity={0.85}
                      onPress={() => setGrowthInsightExpanded((prev) => !prev)}
                    >
                      <View style={styles.growthInsightSummaryLeft}>
                        <Icon name="zap" size={15} color={insightIntentScore >= 70 ? colors.success : colors.warning} />
                        <Text style={styles.growthInsightIntentText}>Intent {insightIntentScore}</Text>
                        <View
                          style={[
                            styles.growthInsightActionPill,
                            {
                              backgroundColor: insightActionTone.bg,
                              borderColor: insightActionTone.border,
                            },
                          ]}
                        >
                          <Text style={[styles.growthInsightActionText, { color: insightActionTone.text }]}>
                            {formatInsightAction(growthInsight.recommended_action)}
                          </Text>
                        </View>
                        {Array.isArray(growthInsight.pain_points) && growthInsight.pain_points.length > 0 ? (
                          <Text style={styles.growthInsightMetaText}>
                            {growthInsight.pain_points.length} pain point{growthInsight.pain_points.length > 1 ? 's' : ''}
                          </Text>
                        ) : null}
                      </View>
                      <Icon name={growthInsightExpanded ? 'chevron-down' : 'chevron-right'} size={16} color={colors.mutedForeground} />
                    </TouchableOpacity>

                    {growthInsightExpanded ? (
                      <View style={styles.growthInsightBody}>
                        {growthInsight.action_rationale ? (
                          <Text style={styles.growthInsightRationaleText}>
                            Why {formatInsightAction(growthInsight.recommended_action)}: {growthInsight.action_rationale}
                          </Text>
                        ) : null}

                        {Array.isArray(growthInsight.pain_points) && growthInsight.pain_points.length > 0 ? (
                          <View style={styles.growthInsightSection}>
                            <Text style={styles.growthInsightSectionTitle}>Pain Points</Text>
                            {growthInsight.pain_points.slice(0, 5).map((point, idx) => (
                              <View key={`${growthInsight.id}-pain-${idx}`} style={styles.growthInsightPainRow}>
                                <View
                                  style={[
                                    styles.growthInsightPainDot,
                                    { backgroundColor: insightSeverityColor(point?.severity) },
                                  ]}
                                />
                                <View style={styles.growthInsightPainBody}>
                                  <Text style={styles.growthInsightPainText}>{String(point?.pain || '')}</Text>
                                  {point?.matched_trigger ? (
                                    <Text style={styles.growthInsightPainMatch}>
                                      Matches: {String(point.matched_trigger)}
                                    </Text>
                                  ) : null}
                                </View>
                              </View>
                            ))}
                          </View>
                        ) : null}

                        {growthInsight.suggested_response ? (
                          <View style={styles.growthInsightSection}>
                            <Text style={styles.growthInsightSectionTitle}>Draft Response</Text>
                            <Text style={styles.growthInsightResponseText}>{String(growthInsight.suggested_response)}</Text>
                            {growthInsight.response_rationale ? (
                              <Text style={styles.growthInsightSubtleText}>{String(growthInsight.response_rationale)}</Text>
                            ) : null}
                          </View>
                        ) : null}

                        {Array.isArray(growthInsight.content_opportunities) && growthInsight.content_opportunities.length > 0 ? (
                          <View style={styles.growthInsightSection}>
                            <Text style={styles.growthInsightSectionTitle}>Content Opportunities</Text>
                            {growthInsight.content_opportunities.slice(0, 4).map((opportunity, idx) => (
                              <Text key={`${growthInsight.id}-op-${idx}`} style={styles.growthInsightOpportunityText}>
                                {String(opportunity?.format || 'item').replace(/_/g, ' ').toUpperCase()} · {String(opportunity?.topic || '')}
                              </Text>
                            ))}
                          </View>
                        ) : null}

                        {Array.isArray(growthInsight.trend_tags) && growthInsight.trend_tags.length > 0 ? (
                          <View style={styles.growthTagWrap}>
                            {growthInsight.trend_tags.slice(0, 8).map((tag, idx) => (
                              <View key={`${growthInsight.id}-tag-${idx}`} style={styles.growthTagChip}>
                                <Text style={styles.growthTagText}>#{String(tag || '')}</Text>
                              </View>
                            ))}
                          </View>
                        ) : null}

                        <Text style={styles.growthInsightSubtleText}>
                          Analyzed {formatDateTime(growthInsight.created_at)}
                          {typeof growthInsight.analysis_duration_ms === 'number'
                            ? ` (${(growthInsight.analysis_duration_ms / 1000).toFixed(1)}s)`
                            : ''}
                        </Text>
                      </View>
                    ) : null}
                  </View>
                </View>
              ) : null}
            </View>
          ) : null}

          {taskWorkspace === 'growth-signal' ? (
            <View style={styles.growthSignalContextCard}>
              <Text style={styles.sectionLabel}>GROWTH SIGNAL CONTEXT</Text>
              {growthPostUrl ? (
                <TouchableOpacity
                  style={styles.growthPostLink}
                  onPress={() => void openExternalUrl(growthPostUrl, 'Cannot open original post')}
                >
                  <Icon name="link" size={14} color={colors.primary} />
                  <Text style={styles.growthPostLinkText} numberOfLines={1}>Open Original Post</Text>
                </TouchableOpacity>
              ) : null}

              {growthPostContent ? (
                <View style={styles.growthPostBodyCard}>
                  <Text style={styles.growthPostBodyTitle}>Post</Text>
                  <Text
                    style={styles.growthPostBodyText}
                    numberOfLines={!growthPostExpanded && growthPostCanExpand ? 8 : undefined}
                  >
                    {growthPostContent}
                  </Text>
                  {growthPostCanExpand ? (
                    <TouchableOpacity
                      style={styles.growthPostExpandBtn}
                      onPress={() => setGrowthPostExpanded((prev) => !prev)}
                      activeOpacity={0.8}
                    >
                      <Text style={growthPostExpanded ? styles.growthPostCollapseText : styles.growthPostExpandText}>
                        {growthPostExpanded ? 'Show less' : '...'}
                      </Text>
                    </TouchableOpacity>
                  ) : null}
                </View>
              ) : null}

              <View style={styles.growthMetricRow}>
                <View style={styles.growthMetricCard}>
                  <Text style={styles.growthMetricLabel}>Impressions</Text>
                  <Text style={styles.growthMetricValue}>{String(growthImpressions ?? 'N/A')}</Text>
                </View>
                <View style={styles.growthMetricCard}>
                  <Text style={styles.growthMetricLabel}>Reactions</Text>
                  <Text style={styles.growthMetricValue}>{String(growthReactions ?? 'N/A')}</Text>
                </View>
                <View style={styles.growthMetricCard}>
                  <Text style={styles.growthMetricLabel}>Comments</Text>
                  <Text style={styles.growthMetricValue}>{String(growthCommentsCount ?? 'N/A')}</Text>
                </View>
              </View>

              {growthComments.length > 0 ? (
                <View style={styles.growthCommentsWrap}>
                  <Text style={styles.growthCommentsTitle}>Top Comments</Text>
                  {growthComments.slice(0, 5).map((comment, idx) => (
                    <View key={`growth-comment-${idx}`} style={styles.growthCommentRow}>
                      <View style={styles.growthCommentMeta}>
                        <Text style={styles.growthCommentAuthor} numberOfLines={1}>{comment.author || 'Unknown author'}</Text>
                        {comment.postedAgo ? <Text style={styles.growthCommentAgo}>{comment.postedAgo}</Text> : null}
                      </View>
                      <Text style={styles.growthCommentText}>{comment.text}</Text>
                    </View>
                  ))}
                </View>
              ) : null}
            </View>
          ) : null}

          {taskWorkspace === 'growth-lead' && growthLeadSourceSignalSnapshot ? (
            <View style={styles.growthSignalContextCard}>
              <Text style={styles.sectionLabel}>SOURCE SIGNAL</Text>
              <View style={styles.growthLeadSignalMetaRow}>
                {growthLeadSourceSignalSnapshot.platform ? (
                  <View style={styles.growthLeadSignalPlatformPill}>
                    <Text style={styles.growthLeadSignalPlatformText}>
                      {growthLeadSourceSignalSnapshot.platform.replace(/_/g, ' ')}
                    </Text>
                  </View>
                ) : null}
                {growthLeadSourceSignalSnapshot.author ? (
                  <Text style={styles.growthLeadSignalAuthorText}>by {growthLeadSourceSignalSnapshot.author}</Text>
                ) : null}
              </View>

              {growthLeadSourceSignalSnapshot.title ? (
                <Text style={styles.growthLeadSignalTitleText}>{growthLeadSourceSignalSnapshot.title}</Text>
              ) : null}

              {growthLeadSourceSignalSnapshot.content ? (
                <Text style={styles.growthLeadSignalBodyText} numberOfLines={4}>
                  {growthLeadSourceSignalSnapshot.content}
                </Text>
              ) : null}

              {(growthLeadSourceSignalSnapshot.authorTitle || growthLeadSourceSignalSnapshot.authorCompany) ? (
                <View style={styles.growthLeadSignalChipRow}>
                  {growthLeadSourceSignalSnapshot.authorTitle ? (
                    <View style={styles.growthLeadSignalInfoChip}>
                      <Text style={styles.growthLeadSignalInfoChipText}>{growthLeadSourceSignalSnapshot.authorTitle}</Text>
                    </View>
                  ) : null}
                  {growthLeadSourceSignalSnapshot.authorCompany ? (
                    <View style={styles.growthLeadSignalInfoChip}>
                      <Text style={styles.growthLeadSignalInfoChipText}>{growthLeadSourceSignalSnapshot.authorCompany}</Text>
                    </View>
                  ) : null}
                </View>
              ) : null}

              {growthLeadSourceSignalSnapshot.painPoints && growthLeadSourceSignalSnapshot.painPoints.length > 0 ? (
                <View style={styles.growthLeadSignalChipRow}>
                  {growthLeadSourceSignalSnapshot.painPoints.slice(0, 4).map((point, index) => (
                    <View key={`lead-signal-pain-${index}`} style={styles.growthLeadSignalPainChip}>
                      <Text style={styles.growthLeadSignalPainChipText}>{point}</Text>
                    </View>
                  ))}
                </View>
              ) : null}

              {growthLeadSourceSignalSnapshot.sourceUrl ? (
                <TouchableOpacity
                  style={styles.growthPostLink}
                  onPress={() => void openExternalUrl(growthLeadSourceSignalSnapshot.sourceUrl || '', 'Cannot open source signal URL')}
                >
                  <Icon name="link" size={14} color={colors.primary} />
                  <Text style={styles.growthPostLinkText} numberOfLines={1}>View original post</Text>
                </TouchableOpacity>
              ) : null}

              {growthLeadSourceSignalSnapshot.authorProfileUrl ? (
                <TouchableOpacity
                  style={styles.growthPostLink}
                  onPress={() =>
                    void openExternalUrl(growthLeadSourceSignalSnapshot.authorProfileUrl || '', 'Cannot open author profile URL')
                  }
                >
                  <Icon name="building-2" size={14} color={colors.primary} />
                  <Text style={styles.growthPostLinkText} numberOfLines={1}>View author profile</Text>
                </TouchableOpacity>
              ) : null}
            </View>
          ) : null}

          {taskWorkspace === 'growth-lead' && growthLeadEnrichmentEntries.length > 0 ? (
            <View style={styles.growthLeadEnrichmentCard}>
              <Text style={styles.sectionLabel}>ENRICHED DATA</Text>
              <View style={styles.growthLeadEnrichmentList}>
                {growthLeadEnrichmentEntries.map(([key, value]) => (
                  <View key={key} style={styles.growthLeadEnrichmentItem}>
                    <Text style={styles.growthLeadEnrichmentKey}>
                      {String(key).replace(/[_-]+/g, ' ').toUpperCase()}
                    </Text>
                    <Text style={styles.growthLeadEnrichmentValue}>
                      {formatGrowthEnrichmentValue(value)}
                    </Text>
                  </View>
                ))}
              </View>
            </View>
          ) : null}

          {taskWorkspace === 'growth-lead' && growthLeadId ? (
            <View style={styles.growthLeadArtifactsCard}>
              <View style={styles.growthLeadArtifactsHeader}>
                <Text style={styles.sectionLabel}>ARTIFACTS</Text>
                <Text style={styles.growthLeadArtifactsCountText}>
                  {growthLeadArtifactsLoading
                    ? 'Loading...'
                    : `${sortedGrowthLeadArtifacts.length} item${sortedGrowthLeadArtifacts.length === 1 ? '' : 's'}`}
                </Text>
              </View>
              {growthLeadArtifactsError ? (
                <Text style={styles.growthLeadArtifactsErrorText}>{growthLeadArtifactsError}</Text>
              ) : null}
              {!growthLeadArtifactsLoading && !growthLeadArtifactsError && sortedGrowthLeadArtifacts.length === 0 ? (
                <Text style={styles.growthLeadArtifactsEmptyText}>No artifacts generated for this lead yet.</Text>
              ) : null}
              {sortedGrowthLeadArtifacts.length > 0 ? (
                <View style={styles.growthLeadArtifactsList}>
                  {sortedGrowthLeadArtifacts.map((artifact) => {
                    const preview = growthArtifactPreviewFromContent(artifact.content, artifact.artifact_type);
                    const createdAt = artifact.created_at ? formatDateTime(artifact.created_at) : '';
                    return (
                      <View key={artifact.id} style={styles.growthLeadArtifactItem}>
                        <View style={styles.growthLeadArtifactTopRow}>
                          <Text style={styles.growthLeadArtifactName} numberOfLines={1}>
                            {String(artifact.name || 'Untitled artifact')}
                          </Text>
                          <View style={styles.growthLeadArtifactStatusPill}>
                            <Text style={styles.growthLeadArtifactStatusText}>
                              {formatGrowthArtifactStatusLabel(artifact.status)}
                            </Text>
                          </View>
                        </View>
                        <Text style={styles.growthLeadArtifactMetaText}>
                          {formatGrowthArtifactTypeLabel(artifact.artifact_type)}
                          {createdAt ? ` · ${createdAt}` : ''}
                        </Text>
                        {preview ? (
                          <Text style={styles.growthLeadArtifactPreviewText} numberOfLines={2}>
                            {preview}
                          </Text>
                        ) : null}
                      </View>
                    );
                  })}
                </View>
              ) : null}
            </View>
          ) : null}

          {taskWorkspace === 'engineering' ? (
            <>
              <Text style={styles.sectionLabel}>LINEAR ISSUE</Text>
              <View style={styles.dataCard}>
                {engineeringIssueRows.map((row, index) => (
                  <View key={`${row.key}-${index}`} style={[styles.dataRow, index === engineeringIssueRows.length - 1 && styles.dataRowLast]}>
                    <View style={styles.dataRowLeft}>
                      <Icon name={row.icon || 'file-text'} size={16} color={colors.mutedForeground} />
                      <Text style={styles.dataRowLabel}>{row.label}</Text>
                    </View>
                    <Text
                      style={[
                        styles.dataRowValue,
                        row.valueTone === 'urgent'
                          ? styles.dataRowValueUrgent
                          : row.valueTone === 'high'
                            ? styles.dataRowValueHigh
                            : row.valueTone === 'normal'
                              ? styles.dataRowValueNormal
                              : row.valueTone === 'low'
                                ? styles.dataRowValueLow
                                : row.valueTone === 'muted'
                                  ? styles.dataRowValueMutedTone
                                  : null,
                      ]}
                      numberOfLines={2}
                    >
                      {row.value}
                    </Text>
                  </View>
                ))}
              </View>

              {engineeringDescription ? (
                <View style={styles.engineeringDescriptionCard}>
                  <Text style={styles.engineeringDescriptionLabel}>DESCRIPTION</Text>
                  <Text style={styles.engineeringDescriptionText}>{engineeringDescription}</Text>
                </View>
              ) : null}

              {engineeringExternalUrl ? (
                <TouchableOpacity
                  style={styles.engineeringExternalLink}
                  onPress={() => void openExternalUrl(engineeringExternalUrl, 'Cannot open issue link')}
                >
                  <Icon name="link" size={14} color={colors.foreground} />
                  <Text style={styles.engineeringExternalLinkText} numberOfLines={1}>
                    Open in Linear
                  </Text>
                </TouchableOpacity>
              ) : null}
            </>
          ) : null}

          {showExtractedData ? (
            <>
              <Text style={styles.sectionLabel}>EXTRACTED DATA</Text>
              <View style={styles.dataCard}>
                {extractedRows.map((row, index) => (
                  <View key={`${row.key}-${index}`} style={[styles.dataRow, index === extractedRows.length - 1 && styles.dataRowLast]}>
                    <View style={styles.dataRowLeft}>
                      <Icon name={row.icon || 'file-text'} size={16} color={colors.mutedForeground} />
                      <Text style={styles.dataRowLabel}>{row.label}</Text>
                    </View>
                    <Text style={styles.dataRowValue} numberOfLines={2}>{row.value}</Text>
                  </View>
                ))}
              </View>
            </>
          ) : null}

          {(attachmentRefs.length > 0 || !!doccliJobId) ? (
            <>
              <Text style={styles.sectionLabel}>ATTACHMENTS</Text>
              <View style={styles.attachmentsCard}>
                {attachmentsLoading ? (
                  <View style={styles.attachmentsLoadingRow}>
                    <ActivityIndicator size="small" color={colors.primary} />
                    <Text style={styles.attachmentsLoadingText}>Loading attachments...</Text>
                  </View>
                ) : null}

                {!attachmentsLoading && attachmentsError ? (
                  <View style={styles.attachmentsWarningCard}>
                    <Text style={styles.attachmentsWarningText}>{attachmentsError}</Text>
                  </View>
                ) : null}

                {!attachmentsLoading &&
                  !attachmentsError &&
                  attachments.map((doc) => {
                    const image = isImageAttachment(doc);
                    const pdf = isPdfAttachment(doc);
                    const name = attachmentDisplayName(doc);
                    return (
                      <View key={doc.document_id} style={styles.attachmentItem}>
                        <View style={styles.attachmentHeader}>
                          <View style={styles.attachmentMeta}>
                            <Icon
                              name={image ? 'image' : 'file-text'}
                              size={16}
                              color={colors.mutedForeground}
                            />
                            <View style={styles.attachmentTextWrap}>
                              <Text style={styles.attachmentName} numberOfLines={1}>
                                {name}
                              </Text>
                              <Text style={styles.attachmentType} numberOfLines={1}>
                                {doc.content_type || doc.document_kind || 'document'}
                              </Text>
                            </View>
                          </View>
                          <TouchableOpacity
                            style={styles.attachmentOpenBtn}
                            onPress={() => {
                              void (async () => {
                                const freshUrl = await resolveAttachmentAccessUrl(doc);
                                const opened = await openInAppDocumentViaDeepLink(freshUrl);
                                if (!opened) {
                                  Alert.alert('Cannot open attachment', 'Unable to open this file in-app right now.');
                                }
                              })();
                            }}
                          >
                            <Text style={styles.attachmentOpenBtnText}>{pdf ? 'View PDF' : 'Open'}</Text>
                          </TouchableOpacity>
                        </View>

                        {image ? (
                          <Image
                            source={{ uri: doc.access_url }}
                            style={styles.attachmentImage}
                            resizeMode="contain"
                          />
                        ) : null}
                      </View>
                    );
                  })}
              </View>
            </>
          ) : null}

          {showExecutionFlowSection ? (
            <View style={styles.executionSection}>
              <TouchableOpacity
                style={styles.executionHeader}
                activeOpacity={0.85}
                onPress={() => setExecutionFlowCollapsed((prev) => !prev)}
              >
                <View style={styles.executionHeaderLeft}>
                  <Text style={styles.sectionLabel}>EXECUTION FLOW</Text>
                  <View style={styles.executionWorkerBadge}>
                    <Text style={styles.executionWorkerBadgeText}>{workerLabel}</Text>
                  </View>
                </View>
                <Icon
                  name={executionFlowCollapsed ? 'chevron-right' : 'chevron-down'}
                  size={16}
                  color={colors.mutedForeground}
                />
              </TouchableOpacity>

              {timelineSource ? <Text style={styles.executionSourceText}>{timelineSource}</Text> : null}

              {!executionFlowCollapsed ? (
                loadingExecution ? (
                  <View style={styles.executionLoadingRow}>
                    <ActivityIndicator size="small" color={colors.primary} />
                  </View>
                ) : (
                  <View style={styles.executionRowsWrap}>
                    {showAuditFallbackBadge ? (
                      <View style={styles.executionFallbackCard}>
                        <Text style={styles.executionFallbackText}>
                          Retro video unavailable, showing timeline.
                          {executionDetail?.audit_fallback_reason ? ` ${executionDetail.audit_fallback_reason}` : ''}
                        </Text>
                      </View>
                    ) : null}

                    {isWaitingForFirstStep ? (
                      <View style={styles.executionWaitingCard}>
                        <Text style={styles.executionWaitingText}>
                          Research started. First execution step will appear once browser actions are persisted.
                        </Text>
                      </View>
                    ) : null}

                    {workerSections.map((section) => (
                      <View key={section.key} style={styles.executionWorkerSectionCard}>
                        <View style={styles.executionWorkerSectionHeader}>
                          <Text style={styles.executionWorkerSectionTitle}>{section.workerLabel}</Text>
                          {section.sourceLabel ? (
                            <Text style={styles.executionWorkerSectionSource} numberOfLines={1}>
                              {section.sourceLabel}
                            </Text>
                          ) : null}
                        </View>

                        {showVideoFirstAudit && section.videos.length > 0 ? (
                          <View style={styles.executionVideoCard}>
                            <View style={styles.executionVideoHeader}>
                              <Text style={styles.executionVideoTitle}>RETRO AUDIT VIDEOS</Text>
                              <Text style={styles.executionVideoMeta}>
                                Preferred: {auditModePreference === 'retro_video' ? 'retro video' : 'timeline'}
                              </Text>
                            </View>
                            <View style={styles.executionVideoList}>
                              {section.videos.map((video, index) => (
                                <TouchableOpacity
                                  key={`${section.key}-${video.worker}-${video.stage}-${index}`}
                                  style={styles.executionVideoRow}
                                  onPress={() => void openExternalUrl(String(video.url || ''), 'Cannot open video link')}
                                >
                                  <View style={styles.executionVideoRowBody}>
                                    <Text style={styles.executionVideoRowTitle} numberOfLines={1}>
                                      {`${String(video.worker || 'worker').replace(/_/g, ' ')} · ${String(video.stage || 'session').replace(/_/g, ' ')}`}
                                    </Text>
                                    {typeof video.duration_seconds === 'number' ? (
                                      <Text style={styles.executionVideoRowMeta}>
                                        {formatVideoDuration(video.duration_seconds)}
                                      </Text>
                                    ) : null}
                                  </View>
                                  <Icon name="chevron-right" size={14} color={colors.mutedForeground} />
                                </TouchableOpacity>
                              ))}
                            </View>
                          </View>
                        ) : null}

                        {section.rows.map((step) => {
                          const isError = step.outcome === 'error';
                          const isStart = step.outcome === 'start';
                          return (
                            <View
                              key={step.key}
                              style={[
                                styles.executionRow,
                                isError ? styles.executionRowError : isStart ? styles.executionRowStart : styles.executionRowNeutral,
                              ]}
                            >
                              <View style={styles.executionStepCircle}>
                                <Text style={styles.executionStepCircleText}>{step.stepNumber}</Text>
                              </View>
                              <View style={styles.executionStepBody}>
                                <Text style={styles.executionStepLabel} numberOfLines={1}>
                                  {step.label}
                                </Text>
                                {step.summary ? (
                                  <Text style={styles.executionStepSummary} numberOfLines={1}>
                                    {step.summary}
                                  </Text>
                                ) : null}
                              </View>
                              {step.timestamp ? (
                                <Text style={styles.executionStepTime}>{formatStepTime(step.timestamp)}</Text>
                              ) : null}
                            </View>
                          );
                        })}
                      </View>
                    ))}

                    {!isWaitingForFirstStep && flowRows.length === 0 ? (
                      <View style={styles.executionEmptyCard}>
                        <Text style={styles.executionEmptyText}>Execution details are not available for this task yet.</Text>
                      </View>
                    ) : null}
                  </View>
                )
              ) : null}
            </View>
          ) : null}
        </ScrollView>
      )}

      <KeyboardAvoidingView
        style={styles.bottomDock}
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
        keyboardVerticalOffset={0}
      >
        {task ? (
          <>
            <View style={styles.askDock}>
              <View style={styles.askInputShell}>
                <TouchableOpacity style={styles.askPlus} onPress={() => setToolsOpen(true)}>
                  <Icon name="plus" size={20} color={colors.foreground} />
                </TouchableOpacity>
                <TextInput
                  ref={askInputRef}
                  style={styles.askInput}
                  value={askText}
                  onChangeText={setAskText}
                  placeholder="Ask AI about this task"
                  placeholderTextColor={colors.mutedForeground}
                  returnKeyType="send"
                  onSubmitEditing={openAskThread}
                />
                <TouchableOpacity
                  style={[styles.askButton, !askText.trim() && styles.askButtonDisabled]}
                  onPress={openAskThread}
                >
                  <Text style={[styles.askButtonText, !askText.trim() && styles.askButtonTextDisabled]}>Ask</Text>
                </TouchableOpacity>
              </View>
            </View>

            <MobileActionBar
              compact={compactUi}
              disabled={mutating}
              onReject={() => void mutateStatus('rejected')}
              onSkip={() => navigation.goBack()}
              onContext={() => askInputRef.current?.focus()}
              onApprove={() => void mutateStatus('approved')}
            />
          </>
        ) : null}
        <MobileBottomTabs active={governModeEnabled ? 'home' : 'inbox'} onNavigate={handleNavigateTab} showHome={governModeEnabled} />
      </KeyboardAvoidingView>

      <Modal visible={editOpen} transparent animationType="fade" onRequestClose={closeEditDetails}>
        <Pressable style={styles.editBackdrop} onPress={closeEditDetails}>
          <Pressable style={styles.editSheet} onPress={() => undefined}>
            <View style={styles.editHeader}>
              <View style={styles.editHeaderTextWrap}>
                <Text style={styles.editTitle}>Edit Details</Text>
                <Text style={styles.editSubtitle}>
                  {taskWorkspace === 'growth-lead'
                    ? 'Update lead details'
                    : taskWorkspace === 'growth-signal'
                      ? 'Update signal details'
                      : 'Update task details'}
                </Text>
              </View>
              <TouchableOpacity style={styles.editClose} onPress={closeEditDetails} disabled={editSaving}>
                <Icon name="x" size={16} color={colors.foreground} />
              </TouchableOpacity>
            </View>

            <ScrollView style={styles.editBody} contentContainerStyle={styles.editBodyContent}>
              {editError ? <Text style={styles.editError}>{editError}</Text> : null}

              {taskWorkspace === 'growth-lead' ? (
                <>
                  <EditField
                    label="Lead Name"
                    value={editForm?.leadName || ''}
                    onChangeText={(value) => handleEditFieldChange('leadName', value)}
                    placeholder="Lead name"
                  />
                  <EditField
                    label="Company"
                    value={editForm?.leadCompany || ''}
                    onChangeText={(value) => handleEditFieldChange('leadCompany', value)}
                    placeholder="Company"
                  />
                  <EditField
                    label="Title"
                    value={editForm?.leadTitle || ''}
                    onChangeText={(value) => handleEditFieldChange('leadTitle', value)}
                    placeholder="Role/title"
                  />
                  <EditField
                    label="Email"
                    value={editForm?.leadEmail || ''}
                    onChangeText={(value) => handleEditFieldChange('leadEmail', value)}
                    placeholder="name@company.com"
                    keyboardType="email-address"
                    autoCapitalize="none"
                  />
                  <EditField
                    label="LinkedIn URL"
                    value={editForm?.leadLinkedinUrl || ''}
                    onChangeText={(value) => handleEditFieldChange('leadLinkedinUrl', value)}
                    placeholder="https://linkedin.com/in/..."
                    autoCapitalize="none"
                  />

                  <View style={styles.editField}>
                    <Text style={styles.editFieldLabel}>Stage</Text>
                    <View style={styles.stageChips}>
                      {GROWTH_LEAD_STAGE_OPTIONS.map((stage) => {
                        const active = String(editForm?.leadStage || '').toLowerCase() === stage;
                        return (
                          <TouchableOpacity
                            key={stage}
                            style={[styles.stageChip, active && styles.stageChipActive]}
                            onPress={() => handleEditFieldChange('leadStage', stage)}
                          >
                            <Text style={[styles.stageChipText, active && styles.stageChipTextActive]}>
                              {stage.replace('_', ' ')}
                            </Text>
                          </TouchableOpacity>
                        );
                      })}
                    </View>
                  </View>

                  <EditField
                    label="Notes"
                    value={editForm?.leadNotes || ''}
                    onChangeText={(value) => handleEditFieldChange('leadNotes', value)}
                    placeholder="Notes"
                    multiline
                  />
                </>
              ) : (
                <>
                  <EditField
                    label={taskWorkspace === 'growth-signal' ? 'Title' : 'Summary'}
                    value={editForm?.summary || ''}
                    onChangeText={(value) => handleEditFieldChange('summary', value)}
                    placeholder="Summary"
                  />
                  <EditField
                    label={taskWorkspace === 'growth-signal' ? 'Source' : 'Vendor'}
                    value={editForm?.vendor || ''}
                    onChangeText={(value) => handleEditFieldChange('vendor', value)}
                    placeholder={taskWorkspace === 'growth-signal' ? 'manual / reddit / linkedin' : 'Vendor'}
                    autoCapitalize={taskWorkspace === 'growth-signal' ? 'none' : 'sentences'}
                  />
                  {taskWorkspace !== 'growth-signal' ? (
                    <>
                      <EditField
                        label="Category"
                        value={editForm?.category || ''}
                        onChangeText={(value) => handleEditFieldChange('category', value)}
                        placeholder="Category"
                      />
                      <EditField
                        label="Date"
                        value={editForm?.date || ''}
                        onChangeText={(value) => handleEditFieldChange('date', value)}
                        placeholder="YYYY-MM-DD or ISO timestamp"
                        autoCapitalize="none"
                      />
                      {showFinanceAmount ? (
                        <>
                          <View style={styles.editRow}>
                            <View style={styles.editCol}>
                              <EditField
                                label="Invoice number"
                                value={editForm?.invoiceNumber || ''}
                                onChangeText={(value) => handleEditFieldChange('invoiceNumber', value)}
                                placeholder="Invoice number"
                                autoCapitalize="none"
                              />
                            </View>
                            <View style={styles.editCol}>
                              <EditField
                                label="Due on"
                                value={editForm?.dueOn || ''}
                                onChangeText={(value) => handleEditFieldChange('dueOn', value)}
                                placeholder="YYYY-MM-DD or ISO timestamp"
                                autoCapitalize="none"
                              />
                            </View>
                          </View>
                          <View style={styles.editRow}>
                            <View style={styles.editCol}>
                              <EditField
                                label="Tax"
                                value={editForm?.tax || ''}
                                onChangeText={(value) => handleEditFieldChange('tax', value)}
                                placeholder="0.00"
                                keyboardType="decimal-pad"
                              />
                            </View>
                            <View style={styles.editCol}>
                              <EditField
                                label="Tax code"
                                value={editForm?.taxCode || ''}
                                onChangeText={(value) => handleEditFieldChange('taxCode', value)}
                                placeholder="Tax code"
                                autoCapitalize="none"
                              />
                            </View>
                          </View>
                          <EditField
                            label="VAT number"
                            value={editForm?.vatNumber || ''}
                            onChangeText={(value) => handleEditFieldChange('vatNumber', value)}
                            placeholder="VAT number"
                            autoCapitalize="characters"
                          />
                          <View style={styles.editRow}>
                            <View style={styles.editCol}>
                              <EditField
                                label="Amount"
                                value={editForm?.amount || ''}
                                onChangeText={(value) => handleEditFieldChange('amount', value)}
                                placeholder="0.00"
                                keyboardType="decimal-pad"
                              />
                            </View>
                            <View style={styles.editCol}>
                              <EditField
                                label="Currency"
                                value={editForm?.currency || ''}
                                onChangeText={(value) => handleEditFieldChange('currency', value.toUpperCase())}
                                placeholder="GBP"
                                autoCapitalize="characters"
                              />
                            </View>
                          </View>
                        </>
                      ) : null}
                    </>
                  ) : null}
                  <EditField
                    label={taskWorkspace === 'growth-signal' ? 'Content' : 'Description'}
                    value={editForm?.description || ''}
                    onChangeText={(value) => handleEditFieldChange('description', value)}
                    placeholder="Description"
                    multiline
                  />
                </>
              )}
            </ScrollView>

            <View style={styles.editFooter}>
              <TouchableOpacity style={styles.editCancelBtn} onPress={closeEditDetails} disabled={editSaving}>
                <Text style={styles.editCancelText}>Cancel</Text>
              </TouchableOpacity>
              <TouchableOpacity
                style={[styles.editSaveBtn, editSaving && styles.editSaveBtnDisabled]}
                onPress={saveEditDetails}
                disabled={editSaving}
              >
                <Text style={styles.editSaveText}>{editSaving ? 'Saving...' : 'Save Changes'}</Text>
              </TouchableOpacity>
            </View>
          </Pressable>
        </Pressable>
      </Modal>

      <Modal visible={toolsOpen} transparent animationType="slide" onRequestClose={() => setToolsOpen(false)}>
        <Pressable style={styles.sheetBackdrop} onPress={() => setToolsOpen(false)}>
          <Pressable style={styles.sheet} onPress={() => undefined}>
            <View style={styles.sheetHeader}>
              <View>
                <Text style={styles.sheetTitle}>Tools</Text>
                <Text style={styles.sheetSubTitle}>Tap to add into your message</Text>
              </View>
              <TouchableOpacity style={styles.sheetClose} onPress={() => setToolsOpen(false)}>
                <Icon name="x" size={16} color={colors.foreground} />
              </TouchableOpacity>
            </View>

            <TextInput
              style={styles.sheetSearch}
              value={toolQuery}
              onChangeText={setToolQuery}
              placeholder="Search tools or context (e.g. google, notion, developer)"
              placeholderTextColor={colors.mutedForeground}
            />

            <View style={styles.quickRow}>
              <QuickAttachButton icon="camera" label="Camera" disabled />
              <QuickAttachButton icon="image" label="Photos" />
              <QuickAttachButton icon="file-text" label="Files" />
            </View>

            <ScrollView contentContainerStyle={styles.toolList}>
              {toolItems.map((tool) => (
                <TouchableOpacity
                  key={tool.id}
                  style={styles.toolRow}
                  onPress={() => {
                    setAskText((prev) => {
                      if (!prev.trim()) return `${tool.handle} `;
                      return prev.endsWith(' ') ? `${prev}${tool.handle} ` : `${prev} ${tool.handle} `;
                    });
                    setToolsOpen(false);
                    setTimeout(() => askInputRef.current?.focus(), 60);
                  }}
                >
                  <View style={styles.toolIconWrap}>
                    <Icon name={tool.icon} size={16} color={colors.mutedForeground} />
                  </View>
                  <View style={styles.toolTextWrap}>
                    <View style={styles.toolTitleRow}>
                      <Text style={styles.toolName}>{tool.name}</Text>
                      <Text style={styles.toolHandle}>{tool.handle}</Text>
                    </View>
                    <Text style={styles.toolDesc}>{tool.desc}</Text>
                  </View>
                </TouchableOpacity>
              ))}
            </ScrollView>
          </Pressable>
        </Pressable>
      </Modal>
    </SafeAreaView>
  );
}

function QuickAttachButton({ icon, label, disabled }: { icon: IconName; label: string; disabled?: boolean }) {
  return (
    <TouchableOpacity style={[styles.quickBtn, disabled && styles.quickBtnDisabled]} disabled={disabled}>
      <Icon name={icon} size={14} color={disabled ? colors.mutedForeground : colors.foreground} />
      <Text style={[styles.quickBtnText, disabled && styles.quickBtnTextDisabled]}>{label}</Text>
    </TouchableOpacity>
  );
}

function EditField({
  label,
  value,
  onChangeText,
  placeholder,
  multiline = false,
  keyboardType = 'default',
  autoCapitalize = 'sentences',
}: {
  label: string;
  value: string;
  onChangeText: (value: string) => void;
  placeholder: string;
  multiline?: boolean;
  keyboardType?: 'default' | 'decimal-pad' | 'email-address';
  autoCapitalize?: 'none' | 'sentences' | 'words' | 'characters';
}) {
  return (
    <View style={styles.editField}>
      <Text style={styles.editFieldLabel}>{label}</Text>
      <TextInput
        value={value}
        onChangeText={onChangeText}
        placeholder={placeholder}
        placeholderTextColor={colors.mutedForeground}
        multiline={multiline}
        keyboardType={keyboardType}
        autoCapitalize={autoCapitalize}
        autoCorrect={false}
        textAlignVertical={multiline ? 'top' : 'center'}
        style={[styles.editInput, multiline && styles.editInputMultiline]}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  errorText: { ...typography.bodyStrong, color: colors.destructive },

  navBar: {
    minHeight: 58,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.xs,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  backBtn: {
    minWidth: 88,
    height: 36,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.xs,
  },
  backText: { ...typography.bodyStrong, color: colors.foreground, fontWeight: '600' },
  navCenter: { flex: 1, minWidth: 0, alignItems: 'center' },
  navTitle: { ...typography.h3, color: colors.foreground, fontWeight: '700', lineHeight: 30 },
  navSubtitle: { ...typography.caption, color: colors.mutedForeground, width: '100%', textAlign: 'center' },
  editBtn: {
    minWidth: 88,
    height: 36,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  editBtnDisabled: { opacity: 0.6 },
  editBtnText: { ...typography.caption, color: colors.foreground, fontWeight: '700' },

  editBackdrop: { flex: 1, backgroundColor: colors.overlaySoft, justifyContent: 'center', paddingHorizontal: spacing.md },
  editSheet: {
    maxHeight: '84%',
    borderRadius: radii.xl,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    overflow: 'hidden',
  },
  editHeader: {
    minHeight: 72,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    paddingHorizontal: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  editHeaderTextWrap: { flex: 1, minWidth: 0 },
  editTitle: { ...typography.h3, color: colors.foreground, fontWeight: '700' },
  editSubtitle: { ...typography.body, color: colors.mutedForeground, marginTop: 2 },
  editClose: {
    width: 38,
    height: 38,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    alignItems: 'center',
    justifyContent: 'center',
  },
  editBody: { maxHeight: 520 },
  editBodyContent: {
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.md,
    gap: spacing.sm,
  },
  editError: { ...typography.caption, color: colors.destructive, marginBottom: spacing.xs },
  editField: { gap: spacing.xs },
  editFieldLabel: { ...typography.caption, color: colors.foreground, fontWeight: '600' },
  editInput: {
    minHeight: 44,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    paddingHorizontal: spacing.sm,
    color: colors.foreground,
    ...typography.body,
  },
  editInputMultiline: {
    minHeight: 88,
    paddingTop: spacing.sm,
    paddingBottom: spacing.sm,
  },
  editRow: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: spacing.sm,
  },
  editCol: { flex: 1 },
  stageChips: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.xs,
  },
  stageChip: {
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    minHeight: 30,
    paddingHorizontal: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  stageChipActive: {
    borderColor: colors.primary,
    backgroundColor: colors.warningSoft,
  },
  stageChipText: { ...typography.caption, color: colors.mutedForeground, fontWeight: '700', textTransform: 'capitalize' },
  stageChipTextActive: { color: colors.foreground },
  editFooter: {
    borderTopWidth: 1,
    borderTopColor: colors.border,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'flex-end',
    gap: spacing.sm,
  },
  editCancelBtn: {
    minWidth: 88,
    height: 38,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
  },
  editCancelText: { ...typography.body, color: colors.mutedForeground, fontWeight: '600' },
  editSaveBtn: {
    minWidth: 132,
    height: 38,
    borderRadius: radii.sm,
    backgroundColor: colors.primary,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
  },
  editSaveBtnDisabled: { opacity: 0.7 },
  editSaveText: { ...typography.bodyStrong, color: colors.primaryForeground, fontWeight: '700' },

  scroll: { flex: 1 },
  scrollContent: {
    paddingHorizontal: spacing.md,
    paddingTop: spacing.md,
    gap: spacing.md,
  },

  taskTitle: { ...typography.h2, color: colors.foreground, lineHeight: 46 },
  taskMetaRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.md, marginTop: spacing.xs },
  statusChip: { borderRadius: radii.pill, paddingHorizontal: spacing.sm, minHeight: 34, alignItems: 'center', justifyContent: 'center' },
  statusChipText: { ...typography.bodyStrong, fontWeight: '600' },
  timeRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  timeText: { ...typography.body, color: colors.mutedForeground, fontSize: 15, lineHeight: 22 },

  amountCard: {
    borderRadius: radii.lg,
    backgroundColor: colors.secondary,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.md,
    minHeight: 108,
    justifyContent: 'space-between',
  },
  amountLabel: { ...typography.body, color: colors.mutedForeground, fontSize: 18, lineHeight: 26 },
  amountValue: { ...typography.h1, color: colors.foreground, fontSize: 52, lineHeight: 60, fontWeight: '700' },

  confCard: {
    borderRadius: radii.lg,
    backgroundColor: colors.successHighlight,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.md,
    gap: spacing.sm,
  },
  confHeader: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  confTitle: { ...typography.h3, color: colors.foreground, fontSize: 20, lineHeight: 28, fontWeight: '500' },
  confRight: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  confPercent: { ...typography.h1, fontSize: 50, lineHeight: 58, fontWeight: '700' },
  confTrack: {
    height: 12,
    borderRadius: radii.pill,
    overflow: 'hidden',
    backgroundColor: 'rgba(255,255,255,0.65)',
  },
  confFill: { height: '100%', borderRadius: radii.pill },

  authCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.md,
    gap: spacing.sm,
  },
  needsContextCard: {
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.warningBorder,
    backgroundColor: colors.warningSoft,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    gap: spacing.xs,
  },
  needsContextTitle: {
    ...typography.caption,
    color: colors.warning,
    fontWeight: '700',
    letterSpacing: 0.6,
  },
  needsContextBody: {
    ...typography.body,
    color: colors.warning,
    fontWeight: '500',
  },
  needsContextMeta: {
    ...typography.caption,
    color: colors.warning,
  },
  sectionLabel: {
    ...typography.caption,
    color: colors.mutedForeground,
    letterSpacing: 0.6,
    fontWeight: '700',
  },
  authStateRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, flexWrap: 'wrap' },
  authPill: {
    borderRadius: radii.pill,
    borderWidth: 1,
    paddingHorizontal: spacing.sm,
    minHeight: 30,
    alignItems: 'center',
    justifyContent: 'center',
  },
  authPillSuccess: { borderColor: colors.successBorder, backgroundColor: colors.successSoft },
  authPillWarning: { borderColor: colors.warningBorder, backgroundColor: colors.warningSoft },
  authPillNeutral: { borderColor: colors.border, backgroundColor: colors.secondary },
  authPillText: { ...typography.caption, fontWeight: '700', textTransform: 'capitalize' },
  authPillTextSuccess: { color: colors.success },
  authPillTextWarning: { color: colors.warning },
  authPillTextNeutral: { color: colors.mutedForeground },
  authMetaWrap: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, flexWrap: 'wrap' },
  authMetaInline: { ...typography.caption, color: colors.mutedForeground, fontSize: 12, lineHeight: 16 },
  takeoverWrap: { gap: spacing.xs },
  takeoverNotice: {
    ...typography.caption,
    color: colors.warning,
    borderRadius: radii.xs,
    borderWidth: 1,
    borderColor: colors.warningBorder,
    backgroundColor: colors.warningSoft,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
  },
  takeoverButtonRow: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  takeoverButton: {
    minHeight: 28,
    borderRadius: radii.xs,
    paddingHorizontal: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  takeoverButtonDisabled: { opacity: 0.6 },
  takeoverStartButton: {
    backgroundColor: colors.warningSoft,
    borderWidth: 1,
    borderColor: colors.warningBorder,
  },
  takeoverResumeButton: {
    backgroundColor: colors.successSoft,
    borderWidth: 1,
    borderColor: colors.successBorder,
  },
  takeoverButtonText: { ...typography.caption, fontWeight: '700' },
  takeoverStartButtonText: { color: colors.warning },
  takeoverResumeButtonText: { color: colors.success },
  takeoverFeedback: {
    ...typography.caption,
    borderRadius: radii.xs,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
    borderWidth: 1,
  },
  takeoverFeedbackInfo: { color: colors.mutedForeground, backgroundColor: colors.secondary, borderColor: colors.border },
  takeoverFeedbackError: { color: colors.reject, backgroundColor: colors.rejectSoft, borderColor: colors.rejectBorder },
  takeoverMetaWrap: { gap: 2 },
  takeoverMetaText: { ...typography.caption, color: colors.mutedForeground, fontSize: 11, lineHeight: 14 },
  takeoverProbeLink: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs, minWidth: 0 },
  takeoverProbeLinkText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 11,
    lineHeight: 14,
    textDecorationLine: 'underline',
    flex: 1,
  },

  growthInsightCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.md,
    gap: spacing.sm,
  },
  growthInsightHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  growthInsightHeaderLabel: { ...typography.caption, color: colors.mutedForeground, fontWeight: '700' },
  growthInsightResultWrap: { gap: spacing.sm },
  growthInsightEmptyRow: {
    minHeight: 44,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderStyle: 'dashed',
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  growthInsightEmptyLeft: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs, flex: 1, minWidth: 0 },
  growthAnalyzeBtn: {
    minHeight: 32,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.foreground,
    backgroundColor: colors.foreground,
    paddingHorizontal: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.xs,
  },
  growthAnalyzeBtnSmall: {
    minHeight: 28,
    paddingHorizontal: spacing.xs,
  },
  growthAnalyzeBtnDisabled: { opacity: 0.7 },
  growthAnalyzeBtnText: { ...typography.caption, color: colors.primaryForeground, fontWeight: '700' },
  growthInsightLoadingRow: {
    minHeight: 40,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  growthInsightLoadingText: { ...typography.caption, color: colors.mutedForeground },
  growthInsightEmptyText: { ...typography.body, color: colors.mutedForeground, flexShrink: 1 },
  growthInsightErrorText: { ...typography.caption, color: colors.reject },
  growthInsightPanel: {
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    overflow: 'hidden',
  },
  growthInsightSummaryRow: {
    minHeight: 42,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  growthInsightSummaryLeft: {
    flex: 1,
    minWidth: 0,
    flexDirection: 'row',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: spacing.xs,
  },
  growthInsightIntentText: { ...typography.bodyStrong, color: colors.foreground, fontSize: 13, lineHeight: 18 },
  growthInsightActionPill: {
    borderRadius: radii.pill,
    borderWidth: 1,
    minHeight: 22,
    paddingHorizontal: spacing.xs,
    alignItems: 'center',
    justifyContent: 'center',
  },
  growthInsightActionText: { ...typography.caption, fontSize: 11, lineHeight: 14, fontWeight: '700' },
  growthInsightMetaText: { ...typography.caption, color: colors.mutedForeground, fontSize: 11, lineHeight: 14 },
  growthInsightBody: {
    borderTopWidth: 1,
    borderTopColor: colors.border,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.sm,
    gap: spacing.sm,
  },
  growthInsightRationaleText: { ...typography.body, color: colors.mutedForeground },
  growthInsightSection: { gap: spacing.xs },
  growthInsightSectionTitle: { ...typography.caption, color: colors.foreground, fontWeight: '700', letterSpacing: 0.4 },
  growthInsightPainRow: { flexDirection: 'row', alignItems: 'flex-start', gap: spacing.xs },
  growthInsightPainDot: { width: 8, height: 8, borderRadius: radii.pill, marginTop: 6 },
  growthInsightPainBody: { flex: 1, minWidth: 0, gap: 2 },
  growthInsightPainText: { ...typography.bodyStrong, color: colors.foreground, fontSize: 13, lineHeight: 18 },
  growthInsightPainMatch: { ...typography.caption, color: colors.primary, fontSize: 11, lineHeight: 14 },
  growthInsightResponseText: { ...typography.body, color: colors.foreground },
  growthInsightSubtleText: { ...typography.caption, color: colors.mutedForeground, fontSize: 11, lineHeight: 15 },
  growthInsightOpportunityText: { ...typography.caption, color: colors.foreground, fontSize: 12, lineHeight: 16 },
  growthTagWrap: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.xs },
  growthTagChip: {
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.primary,
    backgroundColor: colors.warningSoft,
    minHeight: 20,
    paddingHorizontal: spacing.xs,
    alignItems: 'center',
    justifyContent: 'center',
  },
  growthTagText: { ...typography.caption, color: colors.foreground, fontSize: 11, lineHeight: 14 },

  growthSignalContextCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.md,
    gap: spacing.sm,
  },
  growthLeadSignalMetaRow: {
    flexDirection: 'row',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: spacing.xs,
  },
  growthLeadSignalPlatformPill: {
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.primary,
    backgroundColor: colors.warningSoft,
    minHeight: 22,
    paddingHorizontal: spacing.xs,
    alignItems: 'center',
    justifyContent: 'center',
  },
  growthLeadSignalPlatformText: {
    ...typography.caption,
    color: colors.primary,
    fontWeight: '700',
    fontSize: 11,
    lineHeight: 14,
    textTransform: 'capitalize',
  },
  growthLeadSignalAuthorText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 12,
    lineHeight: 16,
  },
  growthLeadSignalTitleText: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 14,
    lineHeight: 20,
  },
  growthLeadSignalBodyText: {
    ...typography.body,
    color: colors.mutedForeground,
    fontSize: 13,
    lineHeight: 19,
  },
  growthLeadSignalChipRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.xs,
  },
  growthLeadSignalInfoChip: {
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    minHeight: 22,
    paddingHorizontal: spacing.xs,
    alignItems: 'center',
    justifyContent: 'center',
  },
  growthLeadSignalInfoChipText: {
    ...typography.caption,
    color: colors.foreground,
    fontSize: 11,
    lineHeight: 14,
  },
  growthLeadSignalPainChip: {
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.warningBorder,
    backgroundColor: colors.warningSoft,
    minHeight: 20,
    paddingHorizontal: spacing.xs,
    alignItems: 'center',
    justifyContent: 'center',
  },
  growthLeadSignalPainChipText: {
    ...typography.caption,
    color: colors.warning,
    fontSize: 11,
    lineHeight: 14,
  },
  growthLeadEnrichmentCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.md,
    gap: spacing.sm,
  },
  growthLeadEnrichmentList: {
    gap: spacing.xs,
  },
  growthLeadEnrichmentItem: {
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
    gap: 4,
  },
  growthLeadEnrichmentKey: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 11,
    lineHeight: 14,
    fontWeight: '700',
    letterSpacing: 0.5,
  },
  growthLeadEnrichmentValue: {
    ...typography.caption,
    color: colors.foreground,
    fontSize: 12,
    lineHeight: 16,
  },
  growthLeadArtifactsCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.md,
    gap: spacing.sm,
  },
  growthLeadArtifactsHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  growthLeadArtifactsCountText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 11,
    lineHeight: 14,
  },
  growthLeadArtifactsErrorText: {
    ...typography.caption,
    color: colors.reject,
    fontSize: 12,
    lineHeight: 16,
  },
  growthLeadArtifactsEmptyText: {
    ...typography.body,
    color: colors.mutedForeground,
    fontSize: 13,
    lineHeight: 18,
  },
  growthLeadArtifactsList: {
    gap: spacing.xs,
  },
  growthLeadArtifactItem: {
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
    gap: 4,
  },
  growthLeadArtifactTopRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.xs,
  },
  growthLeadArtifactName: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 14,
    lineHeight: 18,
    flex: 1,
  },
  growthLeadArtifactStatusPill: {
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    minHeight: 20,
    paddingHorizontal: spacing.xs,
    alignItems: 'center',
    justifyContent: 'center',
  },
  growthLeadArtifactStatusText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 11,
    lineHeight: 14,
    fontWeight: '700',
  },
  growthLeadArtifactMetaText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 11,
    lineHeight: 14,
  },
  growthLeadArtifactPreviewText: {
    ...typography.caption,
    color: colors.foreground,
    fontSize: 12,
    lineHeight: 16,
  },
  growthPostLink: {
    minHeight: 30,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    paddingHorizontal: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  growthPostLinkText: { ...typography.caption, color: colors.primary, fontWeight: '700', flex: 1 },
  growthPostBodyCard: {
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.sm,
    gap: spacing.xs,
  },
  growthPostBodyTitle: { ...typography.caption, color: colors.mutedForeground, fontWeight: '700' },
  growthPostBodyText: { ...typography.body, color: colors.foreground },
  growthPostExpandBtn: {
    marginTop: spacing.xs,
    alignSelf: 'flex-start',
    paddingHorizontal: spacing.xs,
    paddingVertical: 2,
  },
  growthPostExpandText: { ...typography.bodyStrong, color: colors.primary, fontSize: 16, lineHeight: 18 },
  growthPostCollapseText: { ...typography.caption, color: colors.primary, fontWeight: '700' },
  growthMetricRow: { flexDirection: 'row', gap: spacing.xs },
  growthMetricCard: {
    flex: 1,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.sm,
    gap: 2,
  },
  growthMetricLabel: { ...typography.caption, color: colors.mutedForeground, fontSize: 11, lineHeight: 14 },
  growthMetricValue: { ...typography.bodyStrong, color: colors.foreground, fontSize: 16, lineHeight: 22 },
  growthCommentsWrap: { gap: spacing.xs },
  growthCommentsTitle: { ...typography.caption, color: colors.mutedForeground, fontWeight: '700' },
  growthCommentRow: {
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
    gap: spacing.xs,
  },
  growthCommentMeta: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: spacing.xs },
  growthCommentAuthor: { ...typography.caption, color: colors.mutedForeground, flex: 1, fontSize: 11, lineHeight: 14 },
  growthCommentAgo: { ...typography.caption, color: colors.mutedForeground, fontSize: 11, lineHeight: 14 },
  growthCommentText: { ...typography.body, color: colors.foreground, fontSize: 13, lineHeight: 18 },

  dataCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    overflow: 'hidden',
  },
  dataRow: {
    minHeight: 58,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  dataRowLast: { borderBottomWidth: 0 },
  dataRowLeft: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, flex: 1, minWidth: 0 },
  dataRowLabel: { ...typography.body, color: colors.mutedForeground, fontSize: 17, lineHeight: 24, flexShrink: 1 },
  dataRowValue: { ...typography.bodyStrong, color: colors.foreground, fontSize: 17, lineHeight: 24, textAlign: 'right', maxWidth: '55%' },
  dataRowValueUrgent: { color: colors.reject },
  dataRowValueHigh: { color: '#c2410c' },
  dataRowValueNormal: { color: '#1d4ed8' },
  dataRowValueLow: { color: colors.success },
  dataRowValueMutedTone: { color: colors.mutedForeground },
  engineeringDescriptionCard: {
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.sm,
    gap: spacing.xs,
  },
  engineeringDescriptionLabel: { ...typography.caption, color: colors.mutedForeground, fontWeight: '700', letterSpacing: 0.4 },
  engineeringDescriptionText: { ...typography.body, color: colors.foreground },
  engineeringExternalLink: {
    minHeight: 30,
    borderRadius: radii.sm,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
    alignSelf: 'flex-start',
    paddingHorizontal: spacing.xs,
  },
  engineeringExternalLinkText: { ...typography.bodyStrong, color: colors.foreground, fontSize: 13, lineHeight: 18 },

  attachmentsCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.sm,
    gap: spacing.sm,
  },
  attachmentsLoadingRow: {
    minHeight: 44,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    paddingHorizontal: spacing.xs,
  },
  attachmentsLoadingText: { ...typography.caption, color: colors.mutedForeground },
  attachmentsWarningCard: {
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.warningBorder,
    backgroundColor: colors.warningSoft,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.sm,
  },
  attachmentsWarningText: { ...typography.caption, color: colors.warning },
  attachmentItem: {
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    overflow: 'hidden',
  },
  attachmentHeader: {
    minHeight: 44,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
  },
  attachmentMeta: {
    flex: 1,
    minWidth: 0,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  attachmentTextWrap: { flex: 1, minWidth: 0 },
  attachmentName: {
    ...typography.caption,
    color: colors.foreground,
    fontWeight: '700',
    fontSize: 12,
    lineHeight: 16,
  },
  attachmentType: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 11,
    lineHeight: 14,
  },
  attachmentOpenBtn: {
    minHeight: 28,
    borderRadius: radii.xs,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  attachmentOpenBtnText: { ...typography.caption, color: colors.foreground, fontWeight: '700' },
  attachmentImage: {
    width: '100%',
    height: 220,
    borderTopWidth: 1,
    borderTopColor: colors.border,
    backgroundColor: colors.card,
  },

  executionSection: { gap: spacing.xs },
  executionHeader: {
    minHeight: 28,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  executionHeaderLeft: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  executionWorkerBadge: {
    borderRadius: radii.xs,
    backgroundColor: '#e0e7ff',
    paddingHorizontal: spacing.xs,
    minHeight: 18,
    alignItems: 'center',
    justifyContent: 'center',
  },
  executionWorkerBadgeText: { ...typography.caption, color: '#4338ca', fontWeight: '700', fontSize: 11, lineHeight: 14 },
  executionSourceText: {
    ...typography.caption,
    color: colors.mutedForeground,
    marginTop: -2,
    marginBottom: spacing.xs,
  },
  executionLoadingRow: {
    minHeight: 52,
    alignItems: 'center',
    justifyContent: 'center',
  },
  executionRowsWrap: {
    gap: spacing.xs,
  },
  executionWorkerSectionCard: {
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.cardSoft,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.sm,
    gap: spacing.xs,
  },
  executionWorkerSectionHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  executionWorkerSectionTitle: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '700',
    letterSpacing: 0.6,
  },
  executionWorkerSectionSource: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 10,
    lineHeight: 14,
    flex: 1,
    textAlign: 'right',
  },
  executionFallbackCard: {
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.warningBorder,
    backgroundColor: colors.warningSoft,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.sm,
  },
  executionFallbackText: {
    ...typography.caption,
    color: colors.warning,
  },
  executionVideoCard: {
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.cardSoft,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.sm,
    gap: spacing.xs,
  },
  executionVideoHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  executionVideoTitle: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '700',
    letterSpacing: 0.6,
  },
  executionVideoMeta: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 11,
    lineHeight: 14,
  },
  executionVideoList: {
    gap: spacing.xs,
  },
  executionVideoRow: {
    minHeight: 42,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  executionVideoRowBody: {
    flex: 1,
    minWidth: 0,
    gap: 2,
  },
  executionVideoRowTitle: {
    ...typography.caption,
    color: colors.foreground,
    fontWeight: '700',
    fontSize: 12,
    lineHeight: 16,
  },
  executionVideoRowMeta: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 11,
    lineHeight: 14,
  },
  executionWaitingCard: {
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: '#bfdbfe',
    backgroundColor: '#eff6ff',
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.sm,
  },
  executionWaitingText: { ...typography.caption, color: '#1d4ed8' },
  executionRow: {
    borderRadius: radii.sm,
    borderWidth: 1,
    minHeight: 52,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  executionRowNeutral: {
    borderColor: colors.border,
    backgroundColor: colors.secondary,
  },
  executionRowStart: {
    borderColor: '#bfdbfe',
    backgroundColor: '#eff6ff',
  },
  executionRowError: {
    borderColor: '#fecaca',
    backgroundColor: '#fef2f2',
  },
  executionStepCircle: {
    width: 22,
    height: 22,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
    flexShrink: 0,
  },
  executionStepCircleText: { ...typography.caption, color: colors.foreground, fontSize: 10, lineHeight: 12, fontWeight: '600' },
  executionStepBody: { flex: 1, minWidth: 0, gap: 2 },
  executionStepLabel: { ...typography.caption, color: colors.foreground, fontWeight: '700', fontSize: 13, lineHeight: 16 },
  executionStepSummary: { ...typography.caption, color: colors.mutedForeground, fontSize: 11, lineHeight: 14 },
  executionStepTime: { ...typography.caption, color: colors.mutedForeground, fontSize: 10, lineHeight: 14, flexShrink: 0 },
  executionEmptyCard: {
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.sm,
  },
  executionEmptyText: { ...typography.caption, color: colors.mutedForeground },

  bottomDock: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: 'transparent',
  },
  askDock: {
    borderTopWidth: 1,
    borderTopColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
  },
  askInputShell: {
    borderRadius: 22,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    minHeight: 58,
    paddingHorizontal: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  askPlus: {
    width: 40,
    height: 40,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
  },
  askInput: {
    flex: 1,
    color: colors.foreground,
    ...typography.bodyStrong,
    fontSize: 17,
    lineHeight: 24,
    paddingVertical: 0,
  },
  askButton: {
    minWidth: 58,
    height: 40,
    borderRadius: radii.lg,
    backgroundColor: colors.foreground,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
  },
  askButtonDisabled: {
    backgroundColor: '#dbe1ea',
  },
  askButtonText: { ...typography.bodyStrong, color: colors.primaryForeground, fontWeight: '700' },
  askButtonTextDisabled: { color: colors.mutedForeground },

  sheetBackdrop: { flex: 1, backgroundColor: colors.overlaySoft, justifyContent: 'flex-end' },
  sheet: {
    maxHeight: '72%',
    borderTopLeftRadius: radii.xl,
    borderTopRightRadius: radii.xl,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    overflow: 'hidden',
  },
  sheetHeader: {
    minHeight: 74,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    paddingHorizontal: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  sheetTitle: { ...typography.h3, color: colors.foreground, fontWeight: '700' },
  sheetSubTitle: { ...typography.body, color: colors.mutedForeground, marginTop: 2 },
  sheetClose: {
    width: 40,
    height: 40,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    alignItems: 'center',
    justifyContent: 'center',
  },
  sheetSearch: {
    margin: spacing.md,
    height: 44,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    paddingHorizontal: spacing.md,
    color: colors.foreground,
    ...typography.body,
  },
  quickRow: {
    flexDirection: 'row',
    gap: spacing.sm,
    paddingHorizontal: spacing.md,
    paddingBottom: spacing.sm,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
  },
  quickBtn: {
    flex: 1,
    minHeight: 40,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.xs,
  },
  quickBtnDisabled: { opacity: 0.6 },
  quickBtnText: { ...typography.caption, color: colors.foreground, fontWeight: '600' },
  quickBtnTextDisabled: { color: colors.mutedForeground },

  toolList: { paddingVertical: spacing.xs },
  toolRow: {
    minHeight: 64,
    paddingHorizontal: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  toolIconWrap: {
    width: 38,
    height: 38,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    alignItems: 'center',
    justifyContent: 'center',
  },
  toolTextWrap: { flex: 1 },
  toolTitleRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  toolName: { ...typography.bodyStrong, color: colors.foreground },
  toolHandle: { ...typography.caption, color: colors.mutedForeground },
  toolDesc: { ...typography.caption, color: colors.mutedForeground, marginTop: 2 },
});
