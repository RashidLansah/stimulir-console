import React, { useState, useEffect, useRef } from 'react';
import { createPortal } from 'react-dom';
import { Task } from './TaskCard';
import { cn } from '@/lib/utils';
import { ManagedAuthPopover } from './ManagedAuthPopover';
import {
  ArrowLeft,
  X,
  FileText,
  Image as ImageIcon,
  Receipt,
  RefreshCw,
  Clock,
  TrendingUp,
  TrendingDown,
  Minus,
  Calendar,
  Link2,
  User,
  Building2,
  Tag,
  ChevronRight,
  ChevronDown,
  Check,
  RotateCcw,
  Trash2,
  Video,
  AlertCircle,
  Layers,
  Maximize2,
  Brain,
} from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { useAuth } from '@/lib/auth/auth-context';
import { useBusiness } from '@/lib/business-context';
import { artifactsApi } from '@/lib/api/growth';
import { VideoReplayViewer } from '../replay/VideoReplayViewer';
import { EvidencePathDrawer } from './EvidencePathDrawer';
import { BookkeeperFlowDiagram } from './BookkeeperFlowDiagram';
import { ExecutionTimeline } from './ExecutionTimeline';
import { InsightsPanel } from '../growth/InsightsPanel';
import type { GrowthArtifact } from '@/lib/types/growth';
import {
  completeBrowserContextTakeover,
  pushBrowserContextCookiesDirect,
  startBrowserContextTakeover,
} from '@/lib/api/browser-context';
import { createDocumentAccessUrl, type DocumentAccessUrlResponse } from '@/lib/api/documents';
import { getBankStatementJob } from '@/lib/api/bank-statements';

const formatExtractedValue = (value: any) => {
  if (value === null || value === undefined) return '';
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  try {
    const json = JSON.stringify(value);
    if (!json) return String(value);
    return json.length > 160 ? `${json.slice(0, 157)}…` : json;
  } catch {
    return String(value);
  }
};

interface GrowthSourceSignalSnapshot {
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
}

const asNonEmptyString = (value: unknown): string | null => {
  if (typeof value !== 'string') return null;
  const trimmed = value.trim();
  return trimmed.length > 0 ? trimmed : null;
};

const toGrowthSourceSignalSnapshot = (value: unknown): GrowthSourceSignalSnapshot | null => {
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
  const record = payload as Record<string, unknown>;
  const painPoints = Array.isArray(record.pain_points)
    ? record.pain_points
        .map((item) => (typeof item === 'string' ? item.trim() : ''))
        .filter(Boolean)
    : undefined;
  const snapshot: GrowthSourceSignalSnapshot = {
    id: asNonEmptyString(record.id) || undefined,
    author: asNonEmptyString(record.author) || undefined,
    platform: asNonEmptyString(record.platform) || asNonEmptyString(record.source) || undefined,
    title: asNonEmptyString(record.title) || undefined,
    content: asNonEmptyString(record.content) || undefined,
    sourceUrl: asNonEmptyString(record.source_url) || asNonEmptyString(record.url) || undefined,
    authorProfileUrl: asNonEmptyString(record.author_profile_url) || undefined,
    authorTitle: asNonEmptyString(record.author_title) || undefined,
    authorCompany: asNonEmptyString(record.author_company) || undefined,
    painPoints,
  };
  const hasAnyContent = Object.values(snapshot).some((entry) => {
    if (Array.isArray(entry)) return entry.length > 0;
    return typeof entry === 'string' && entry.length > 0;
  });
  return hasAnyContent ? snapshot : null;
};

const formatGrowthEnrichmentValue = (value: unknown): string => {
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
    const primitiveItems = value.every(
      (item) => item === null || ['string', 'number', 'boolean'].includes(typeof item)
    );
    if (primitiveItems) {
      return value.map((item) => (item === null ? 'null' : String(item))).join(', ');
    }
  }

  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return formatExtractedValue(value);
  }
};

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

const formatGrowthArtifactTypeLabel = (type: unknown): string => {
  const normalized = String(type || '').trim().toLowerCase();
  if (!normalized) return 'Artifact';
  const label = GROWTH_ARTIFACT_TYPE_LABELS[normalized];
  if (label) return label;
  return normalized.replace(/[_-]+/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase());
};

const formatGrowthArtifactStatusLabel = (status: unknown): string => {
  const normalized = String(status || '').trim().toLowerCase();
  if (!normalized) return 'Draft';
  return normalized.replace(/[_-]+/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase());
};

const growthArtifactStatusTone = (status: unknown): string => {
  const normalized = String(status || '').trim().toLowerCase();
  if (normalized === 'published') return 'bg-green-500/10 text-green-700';
  if (normalized === 'review') return 'bg-amber-500/10 text-amber-700';
  if (normalized === 'archived') return 'bg-secondary text-muted-foreground';
  return 'bg-secondary text-muted-foreground';
};

const growthArtifactPreviewFromContent = (content: unknown, artifactType: unknown): string => {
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
};

const ACCOUNTING_SYNC_EXTRACTED_FIELDS = new Set<string>([
  // Shared/base sync fields
  'date',
  'duedate',
  'status',
  'memo',
  // Human-readable merchant/context fields that research fills and users expect in read mode
  'vendor',
  'vendorname',
  'contactname',
  'suppliername',
  'payee',
  'description',
  // Provider sync identity fields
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
  // Currency/exchange fields
  'currencycode',
  'currency',
  'exchangerate',
  // Payment/bank fields
  'paymentsource',
  'paymentsourcetype',
  'paymentsourceplatformid',
  'platformpaymentid',
  'datepaymentdue',
  'bankaccount',
  // VAT flags
  'vatexclusive',
  'vatregistered',
  'vatnumber',
  'vatno',
  'taxnumber',
  // Line item container + common flattened line-item keys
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

function firstTextValueFromCandidates(
  candidates: Array<Record<string, any>>,
  keys: string[],
): string {
  for (const candidate of candidates) {
    for (const key of keys) {
      const value = candidate[key];
      if (typeof value === 'string' && value.trim()) return value.trim();
    }
  }
  return '';
}

function firstValueFromCandidates(
  candidates: Array<Record<string, any>>,
  keys: string[],
): unknown {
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
  // Preserve flattened line-item and bank-account aliases.
  if (normalized.startsWith('lineitems') || normalized.startsWith('lineitem')) return true;
  if (normalized.startsWith('bankaccount')) return true;
  return false;
}

function extractedFieldLabel(key: string): string {
  const normalized = normalizeExtractedKey(key);
  if (
    normalized === 'vendor'
    || normalized === 'vendorname'
    || normalized === 'contactname'
    || normalized === 'suppliername'
    || normalized === 'payee'
  ) {
    return 'Vendor';
  }
  if (
    normalized === 'categoryname'
    || normalized === 'accountname'
    || normalized === 'accountcategoryname'
  ) {
    return 'Category';
  }
  if (normalized.startsWith('lineitems') || normalized.startsWith('lineitem')) return 'Description';
  if (normalized.startsWith('bankaccount')) return 'Bank account';
  if (normalized === 'accountcode' || normalized === 'accountcategory') return 'Category';
  if (normalized === 'tax') return 'Tax';
  if (normalized === 'taxcode') return 'Tax code';
  if (normalized === 'vatnumber' || normalized === 'vatno' || normalized === 'taxnumber') return 'VAT number';
  if (normalized === 'invoicenumber' || normalized === 'docnumber') return 'Invoice number';
  if (normalized === 'invoiceid') return 'Invoice number';
  if (normalized === 'invoicedate' || normalized === 'datedon') return 'Date';
  if (normalized === 'dueon') return 'Due on';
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
  return formatExtractedValue(value);
}

function shouldHideExtractedFieldForFinance(
  key: string,
  allEntries: Array<[string, unknown]>,
): boolean {
  const normalized = normalizeExtractedKey(key);
  // Tax fields are always shown when present; never hide them via alias collapsing.
  if (
    normalized === 'tax'
    || normalized === 'taxamount'
    || normalized === 'taxcode'
    || normalized === 'taxtype'
    || normalized === 'salestaxname'
    || normalized === 'vatnumber'
    || normalized === 'vatno'
    || normalized === 'taxnumber'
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

function collectAttachmentRefs(extracted: Record<string, any>): AttachmentRef[] {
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
  if (!key) return `Document ${doc.document_id.slice(0, 8)}`;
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
  if (
    probeUrl.includes('accounts.google.com') ||
    probeUrl.includes('mail.google.com') ||
    probeUrl.includes('calendar.google.com') ||
    probeUrl.includes('myaccount.google.com') ||
    probeUrl.includes('youtube.com/accounts/setsid') ||
    probeUrl.includes('youtube.com/accounts/setosid') ||
    probeUrl.includes('youtube.com/accounts/checkcookie')
  ) {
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

function canUseDesktopLocalManagedAuth(provider: ManagedAuthProvider): provider is 'xero' | 'google' {
  if (provider === 'unknown') return false;
  return Boolean(
    window.electron?.managedAuth?.openLocalSession &&
      window.electron?.managedAuth?.snapshotLocalSession
  );
}

function isAuthBlockedReason(value: unknown): boolean {
  const reason = String(value || '').trim().toLowerCase();
  return reason === 'login_wall' || reason === 'waf_block' || reason === 'policy_login_blocked';
}

type ManagedAuthDesktopEvent = {
  type?: 'window_opened' | 'navigation' | 'window_closed';
  provider?: 'xero' | 'google';
  status?: 'authenticated' | 'navigated';
  currentUrl?: string;
  at?: string;
};

type ManagedAuthLocalStatus = {
  provider: 'xero' | 'google';
  windowOpen: boolean;
  status: 'authenticated' | 'navigated' | 'unknown';
  currentUrl?: string | null;
};

export interface TaskEditableDraft {
  summary: string;
  amount: number | null;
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
}

export type TaskEditableField = keyof TaskEditableDraft;

export interface TaskEditFieldCapability {
  editable: boolean;
  reason?: string;
}

export interface TaskEditCapabilities {
  summary?: TaskEditFieldCapability;
  amount?: TaskEditFieldCapability;
  currency?: TaskEditFieldCapability;
  vendor?: TaskEditFieldCapability;
  category?: TaskEditFieldCapability;
  date?: TaskEditFieldCapability;
  description?: TaskEditFieldCapability;
  invoiceNumber?: TaskEditFieldCapability;
  dueOn?: TaskEditFieldCapability;
  tax?: TaskEditFieldCapability;
  taxCode?: TaskEditFieldCapability;
  vatNumber?: TaskEditFieldCapability;
  leadName?: TaskEditFieldCapability;
  leadCompany?: TaskEditFieldCapability;
  leadTitle?: TaskEditFieldCapability;
  leadEmail?: TaskEditFieldCapability;
  leadLinkedinUrl?: TaskEditFieldCapability;
  leadStage?: TaskEditFieldCapability;
  leadNotes?: TaskEditFieldCapability;
  reason?: string;
}

const EDITABLE_DETAIL_FIELDS: TaskEditableField[] = [
  'summary',
  'amount',
  'currency',
  'vendor',
  'category',
  'date',
  'description',
  'invoiceNumber',
  'dueOn',
  'tax',
  'taxCode',
  'vatNumber',
  'leadName',
  'leadCompany',
  'leadTitle',
  'leadEmail',
  'leadLinkedinUrl',
  'leadStage',
  'leadNotes',
];

const GROWTH_LEAD_STAGE_OPTIONS = ['qualified', 'contacted', 'engaged', 'demo', 'converted', 'lost'] as const;

type TaskDetailsWorkspace = 'finance' | 'engineering' | 'growth-lead' | 'growth-signal' | 'growth-other';

function getTaskDetailsWorkspace(task: Task): TaskDetailsWorkspace {
  const extracted = (task.extractedData || {}) as Record<string, any>;
  const rawDomain = String(extracted.ops_domain || extracted.domain || '').toLowerCase().trim();
  const taskType = String(task.type || '').toLowerCase().trim();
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
  return 'finance';
}

function getGrowthLeadRaw(task: Task): Record<string, any> | null {
  const extracted = (task.extractedData || {}) as Record<string, any>;
  const entityType = String(extracted.growth_entity_type || '').toLowerCase().trim();
  const taskType = String(task.type || '').toLowerCase().trim();
  const taskId = String(task.id || '').trim().toLowerCase();
  const idPrefix = taskId.includes(':') ? taskId.slice(0, taskId.indexOf(':')) : '';
  if (entityType !== 'lead' && taskType !== 'growth_lead' && idPrefix !== 'growth-lead' && idPrefix !== 'growth_lead') {
    return null;
  }
  const raw = extracted.raw;
  if (!raw || typeof raw !== 'object') return null;
  return raw as Record<string, any>;
}

function getGrowthLeadId(task: Task): string | null {
  const extracted = (task.extractedData || {}) as Record<string, any>;
  const entityType = String(extracted.growth_entity_type || '').toLowerCase().trim();
  const taskType = String(task.type || '').toLowerCase().trim();
  const rawTaskId = String(task.id || '').trim();

  const fromGrowthEntity = entityType === 'lead' ? extracted.growth_entity_id : null;
  const rawLead = getGrowthLeadRaw(task);
  const candidates = [
    fromGrowthEntity,
    extracted.lead_id,
    rawLead?.id,
    extracted.raw?.lead_id,
  ];

  for (const candidate of candidates) {
    const value = String(candidate || '').trim();
    if (value) return value;
  }

  const normalizedTaskId = rawTaskId.toLowerCase();
  const leadPrefixes = ['growth-lead:', 'growth_lead:'];
  for (const prefix of leadPrefixes) {
    if (normalizedTaskId.startsWith(prefix)) {
      const value = rawTaskId.slice(prefix.length).trim();
      if (value) return value;
    }
  }

  if (taskType === 'growth_lead' && rawTaskId && !rawTaskId.includes(':')) {
    return rawTaskId;
  }

  return null;
}

function buildDraftFromTask(task: Task): TaskEditableDraft {
  const extracted = (task.extractedData || {}) as Record<string, any>;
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
  const leadTitle = typeof rawLead?.title === 'string' ? rawLead.title : '';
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
  const resolvedVendor = workspace === 'growth-lead'
    ? vendor
    : (
      vendor
      || vendorFromExtracted
      || vendorFromInvoiceDetails
    );

  return {
    summary,
    amount: typeof task.amount === 'number' && Number.isFinite(task.amount) ? task.amount : null,
    currency: typeof task.currency === 'string' ? task.currency : (typeof extracted.currency === 'string' ? extracted.currency : ''),
    vendor: resolvedVendor,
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

function getFieldCapability(
  capabilities: TaskEditCapabilities | undefined,
  field: TaskEditableField,
): TaskEditFieldCapability {
  return capabilities?.[field] ?? { editable: true };
}

interface TaskEditFormState {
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
}

function buildFormFromTask(task: Task): TaskEditFormState {
  const draft = buildDraftFromTask(task);
  return {
    ...draft,
    amount: draft.amount === null ? '' : String(draft.amount),
  };
}

function buildDraftFromForm(form: TaskEditFormState): { draft: TaskEditableDraft | null; error?: string } {
  const rawAmount = form.amount.trim();
  let amount: number | null = null;
  if (rawAmount !== '') {
    const parsed = Number(rawAmount);
    if (!Number.isFinite(parsed)) {
      return { draft: null, error: 'Amount must be a valid number.' };
    }
    amount = parsed;
  }
  return {
    draft: {
      summary: form.summary,
      amount,
      currency: form.currency,
      vendor: form.vendor,
      category: form.category,
      date: form.date,
      description: form.description,
      invoiceNumber: form.invoiceNumber,
      dueOn: form.dueOn,
      tax: form.tax,
      taxCode: form.taxCode,
      vatNumber: form.vatNumber,
      leadName: form.leadName,
      leadCompany: form.leadCompany,
      leadTitle: form.leadTitle,
      leadEmail: form.leadEmail,
      leadLinkedinUrl: form.leadLinkedinUrl,
      leadStage: form.leadStage,
      leadNotes: form.leadNotes,
    },
  };
}

interface TaskDetailPanelProps {
  task: Task | null;
  onClose: () => void;
  onStatusChange?: (taskId: string, newStatus: string) => void;
  onSaveDetails?: (task: Task, draft: TaskEditableDraft) => Promise<Task | void>;
  editCapabilities?: TaskEditCapabilities;
  onRequestContext?: (task: Task) => void;
  onDelete?: (taskId: string) => void;
  onCancelContextRequest?: (taskId: string) => void;
  onOpenGrowthLeadPanel?: (
    leadId: string,
    initialTab?: 'details' | 'activity' | 'notes' | 'artifacts'
  ) => void;
  variant?: 'panel' | 'screen';
  headerActions?: React.ReactNode;
}

const getConfidenceColor = (score: number | null) => {
  if (score === null) return { bg: "bg-gray-100", text: "text-gray-500", border: "border-gray-300" };
  if (score >= 90) return { bg: "bg-green-100", text: "text-green-700", border: "border-green-300" };
  if (score >= 70) return { bg: "bg-yellow-100", text: "text-yellow-700", border: "border-yellow-300" };
  if (score >= 50) return { bg: "bg-orange-100", text: "text-orange-700", border: "border-orange-300" };
  return { bg: "bg-red-100", text: "text-red-700", border: "border-red-300" };
};

const getTypeIcon = (type: Task['type']) => {
  switch (type) {
    case 'invoice': return <FileText className="w-5 h-5" />;
    case 'expense': return <Receipt className="w-5 h-5" />;
    case 'reconciliation': return <RefreshCw className="w-5 h-5" />;
    default: return <FileText className="w-5 h-5" />;
  }
};

const formatCurrency = (amount: number, currency: string = 'GBP') => {
  const symbols: Record<string, string> = { GBP: '£', USD: '$', EUR: '€' };
  return `${symbols[currency] || currency} ${amount.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
};

interface ExecutionDetailResponse {
  leased_by?: string | null;
  confidence_score?: number | null;
  timeline: Array<{
    type: string;
    timestamp?: string;
    description: string;
    url?: string;
    element?: string;
    result?: string;
    worker_id?: string;
  }>;
  execution_timeline?: Array<{
    step_number: number;
    action: string;
    success: boolean;
    duration_ms: number;
    url?: string;
    error?: string;
    data?: Record<string, unknown>;
  }> | null;
  executor_type?: string | null;
  graduation_confidence?: number | null;
  graduation_threshold?: number | null;
  graduation_reason?: string | null;
  timeline_state?: string;
  timeline_source?: 'browser_execution' | 'execution_timeline' | 'durable_events' | 'none';
  timeline_event_count?: number;
  timeline_missing_reason?: string | null;
  flow_steps?: Array<{
    step_number: number;
    task: string;
    label: string;
    outcome: string;
    source: string;
    timestamp?: string | null;
    details?: Record<string, unknown>;
  }>;
  customer_flow_steps?: Array<{
    step_number: number;
    label: string;
    outcome: string;
    timestamp?: string | null;
    details?: Record<string, unknown>;
  }>;
  customer_flow_source?: 'browser_execution' | 'execution_timeline' | 'durable_events' | 'none';
  auth_state?: 'authenticated' | 'unauthenticated' | 'unknown';
  reauth_handoff_required?: boolean;
  blocked_reason?: string | null;
  context_freshness_seconds?: number | null;
  context_quality_score?: number | null;
  auth_policy?: string;
  auth_probe_final_url?: string | null;
  auth_probe_at?: string | null;
  auth_profile_state?: 'healthy' | 'stale' | 'blocked' | 'unknown' | string;
  reauth_requested_at?: string | null;
  managed_auth_provider?: 'xero' | 'google' | 'unknown' | string;
  browser_context_request_id?: string | null;
  bookkeeper_evidence?: Record<string, unknown> | null;
  completion_gate?: 'browser_verification' | 'json' | 'evidence' | 'none';
  completion_gate_reason?: string | null;
  fork_created_by?: string | null;
  audit_mode_preference?: 'timeline' | 'retro_video';
  audit_mode_effective?: 'timeline' | 'retro_video';
  audit_fallback_applied?: boolean;
  audit_fallback_reason?: string | null;
  audit_domain?: 'finance' | 'growth' | 'engineering' | 'unknown';
  audit_videos?: Array<{
    worker: string;
    stage: string;
    url?: string | null;
    duration_seconds?: number | null;
    available: boolean;
  }>;
  worker_flows?: Array<{
    worker: string;
    worker_label: string;
    source?: string;
    flow_steps?: Array<{
      step_number: number;
      task: string;
      label: string;
      outcome: string;
      source: string;
      timestamp?: string | null;
      details?: Record<string, unknown>;
    }>;
    videos?: Array<{
      worker: string;
      stage: string;
      url?: string | null;
      duration_seconds?: number | null;
      available: boolean;
    }>;
  }>;
}

export function TaskDetailPanel({
  task,
  onClose,
  onStatusChange,
  onSaveDetails,
  editCapabilities,
  onDelete,
  onOpenGrowthLeadPanel,
  variant = 'panel',
  headerActions,
}: TaskDetailPanelProps) {
  const { session } = useAuth();
  const { activeProfile } = useBusiness();
  const [showEvidenceDrawer, setShowEvidenceDrawer] = useState(false);
  const [showVideoReplay, setShowVideoReplay] = useState(false);
  const [executionDetail, setExecutionDetail] = useState<ExecutionDetailResponse | null>(null);
  const [loadingExecution, setLoadingExecution] = useState(false);
  const [executionFlowCollapsed, setExecutionFlowCollapsed] = useState(false);
  const [takeoverLoading, setTakeoverLoading] = useState(false);
  const [takeoverStarted, setTakeoverStarted] = useState(false);
  const [takeoverMessage, setTakeoverMessage] = useState<string | null>(null);
  const [takeoverError, setTakeoverError] = useState<string | null>(null);
  const [managedAuthOpen, setManagedAuthOpen] = useState(false);
  const [managedAuthUrl, setManagedAuthUrl] = useState<string | null>(null);
  const [managedAuthLocalStatus, setManagedAuthLocalStatus] = useState<ManagedAuthLocalStatus | null>(null);
  const [isEditingDetails, setIsEditingDetails] = useState(false);
  const [isSavingDetails, setIsSavingDetails] = useState(false);
  const [detailsError, setDetailsError] = useState<string | null>(null);
  const [detailForm, setDetailForm] = useState<TaskEditFormState | null>(task ? buildFormFromTask(task) : null);
  const [attachmentsLoading, setAttachmentsLoading] = useState(false);
  const [attachmentsError, setAttachmentsError] = useState<string | null>(null);
  const [attachments, setAttachments] = useState<DocumentAccessUrlResponse[]>([]);
  const [pdfPreviewUrls, setPdfPreviewUrls] = useState<Record<string, string>>({});
  const [expandedAttachmentId, setExpandedAttachmentId] = useState<string | null>(null);
  const [growthPostExpanded, setGrowthPostExpanded] = useState(false);
  const [isGrowthLeadExpanded, setIsGrowthLeadExpanded] = useState(false);
  const [growthLeadArtifacts, setGrowthLeadArtifacts] = useState<GrowthArtifact[]>([]);
  const [growthLeadArtifactsLoading, setGrowthLeadArtifactsLoading] = useState(false);
  const [growthLeadArtifactsError, setGrowthLeadArtifactsError] = useState<string | null>(null);
  const autoResumeInFlightRef = useRef(false);

  useEffect(() => {
    // Reset managed-auth UI when switching tasks.
    setManagedAuthOpen(false);
    setManagedAuthUrl(null);
    setManagedAuthLocalStatus(null);
    setTakeoverStarted(false);
    autoResumeInFlightRef.current = false;
  }, [task?.id]);

  useEffect(() => {
    setGrowthPostExpanded(false);
    setIsGrowthLeadExpanded(false);
    setGrowthLeadArtifacts([]);
    setGrowthLeadArtifactsError(null);
    setGrowthLeadArtifactsLoading(false);
  }, [task?.id]);
  useEffect(() => {
    setExpandedAttachmentId(null);
  }, [task?.id]);

  useEffect(() => {
    if (!task) {
      setDetailForm(null);
      setIsEditingDetails(false);
      setDetailsError(null);
      return;
    }
    setDetailForm(buildFormFromTask(task));
    setIsEditingDetails(false);
    setDetailsError(null);
  }, [task?.id]);

  useEffect(() => {
    if (!task || isEditingDetails) return;
    setDetailForm(buildFormFromTask(task));
  }, [isEditingDetails, task]);
  const confidenceValue = typeof task?.confidence === 'number' && Number.isFinite(task.confidence)
    ? task.confidence
    : null;
  const confidenceColor = getConfidenceColor(confidenceValue);
  const extracted = (task?.extractedData || {}) as Record<string, any>;
  const attachmentRefs = collectAttachmentRefs(extracted);
  const attachmentSignature = attachmentRefs.map((ref) => `${ref.kind}:${ref.value}`).join('|');
  const doccliJobId = String(extracted?.doccli_job_id || '').trim();
  const detailsWorkspace = task ? getTaskDetailsWorkspace(task) : 'finance';
  const isGrowthTask =
    detailsWorkspace === 'growth-lead' ||
    detailsWorkspace === 'growth-signal' ||
    detailsWorkspace === 'growth-other';
  const isGrowthLeadTask = detailsWorkspace === 'growth-lead';
  const isEngineeringTask = detailsWorkspace === 'engineering';
  const extractedInvoiceDetailCandidates = getInvoiceDetailCandidates(extracted);
  const accountNameLookup = buildAccountNameLookup(extracted, extractedInvoiceDetailCandidates);
  const extractedDataEntries = Object.entries(task?.extractedData || {});
  const visibleExtractedDataEntries = detailsWorkspace === 'finance'
    ? extractedDataEntries
        .filter(([key]) => isAccountingSyncedExtractedField(String(key)))
        .filter(([key]) => !shouldHideExtractedFieldForFinance(String(key), extractedDataEntries))
    : extractedDataEntries;
  const showExtractedDataSection =
    !isEngineeringTask &&
    !isGrowthLeadTask &&
    (visibleExtractedDataEntries.length > 0 || (isEditingDetails && detailForm));
  const growthPostUrl = extracted.original_post_url || extracted.raw?.source_url || null;
  const growthPostContent = extracted.post_content || extracted.raw?.content || null;
  const growthPostText = String(growthPostContent || '').trim();
  const growthPostCanExpand = growthPostText.length > 320;
  const growthComments: Array<{ author?: string; text?: string; score?: number; posted_ago?: string }> = Array.isArray(extracted.post_comments)
    ? extracted.post_comments
    : Array.isArray(extracted.raw?.comments)
    ? extracted.raw.comments
    : [];
  const growthImpressions =
    extracted.impressions ??
    extracted.raw?.engagement?.impressions ??
    extracted.raw?.impressions ??
    extracted.raw?.views ??
    null;
  const growthReactions =
    extracted.reactions ??
    extracted.raw?.engagement?.likes ??
    extracted.raw?.score ??
    null;
  const growthCommentsCount =
    extracted.comments_count ??
    extracted.raw?.num_comments ??
    (growthComments.length > 0 ? growthComments.length : null);
  const growthSignalId = (() => {
    const fromGrowthEntity =
      String(extracted.growth_entity_type || '').toLowerCase().trim() === 'signal'
        ? extracted.growth_entity_id
        : null;
    const candidates = [
      fromGrowthEntity,
      extracted.signal_id,
      extracted.raw?.id,
    ];
    for (const candidate of candidates) {
      const value = String(candidate || '').trim();
      if (value) return value;
    }
    const rawTaskId = String(task?.id || '').trim();
    const signalPrefix = 'growth-signal:';
    if (rawTaskId.toLowerCase().startsWith(signalPrefix)) {
      const value = rawTaskId.slice(signalPrefix.length).trim();
      if (value) return value;
    }
    if (String(task?.type || '').toLowerCase().trim() === 'growth_signal' && rawTaskId && !rawTaskId.includes(':')) {
      return rawTaskId;
    }
    return null;
  })();
  const growthLeadId = task ? getGrowthLeadId(task) : null;
  const growthLeadRaw = isGrowthLeadTask && task ? getGrowthLeadRaw(task) : null;
  const growthLeadEnrichment = (() => {
    if (!isGrowthLeadTask) return null;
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
    ? Object.entries(growthLeadEnrichment).filter(([key]) => key.toLowerCase() !== 'source_signal')
    : [];
  const sortedGrowthLeadArtifacts = [...growthLeadArtifacts].sort((a, b) => {
    const aTime = new Date(a.created_at || 0).getTime();
    const bTime = new Date(b.created_at || 0).getTime();
    return bTime - aTime;
  });
  const shouldFetchExecutionDetail =
    Boolean(task) && !String(task?.id || '').includes(':');

  useEffect(() => {
    let cancelled = false;

    if (!session?.access_token || !isGrowthLeadTask || !growthLeadId) {
      setGrowthLeadArtifacts([]);
      setGrowthLeadArtifactsError(null);
      setGrowthLeadArtifactsLoading(false);
      return;
    }
    if (!isGrowthLeadExpanded) {
      return;
    }

    setGrowthLeadArtifactsLoading(true);
    setGrowthLeadArtifactsError(null);
    void artifactsApi
      .listForLead(growthLeadId)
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
  }, [growthLeadId, isGrowthLeadExpanded, isGrowthLeadTask, session?.access_token, task?.id]);

  useEffect(() => {
    let cancelled = false;
    const refs = attachmentRefs;

    const run = async () => {
      if (!task) {
        setAttachments([]);
        setAttachmentsError(null);
        setAttachmentsLoading(false);
        return;
      }
      if (refs.length === 0 && !doccliJobId) {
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

  useEffect(() => {
    let cancelled = false;
    let nextUrls: string[] = [];

    const run = async () => {
      const pdfDocs = attachments.filter((doc) => isPdfAttachment(doc) && String(doc.access_url || '').trim().length > 0);
      if (pdfDocs.length === 0) {
        setPdfPreviewUrls((prev) => {
          Object.values(prev).forEach((url) => URL.revokeObjectURL(url));
          return {};
        });
        return;
      }

      const resolved = await Promise.all(
        pdfDocs.map(async (doc) => {
          try {
            const response = await fetch(doc.access_url);
            if (!response.ok) return null;
            const buffer = await response.arrayBuffer();
            const blob = new Blob([buffer], { type: 'application/pdf' });
            const objectUrl = URL.createObjectURL(blob);
            nextUrls.push(objectUrl);
            return [doc.document_id, objectUrl] as const;
          } catch {
            return null;
          }
        })
      );

      if (cancelled) {
        nextUrls.forEach((url) => URL.revokeObjectURL(url));
        nextUrls = [];
        return;
      }

      setPdfPreviewUrls((prev) => {
        Object.values(prev).forEach((url) => URL.revokeObjectURL(url));
        const next: Record<string, string> = {};
        for (const item of resolved) {
          if (!item) continue;
          next[item[0]] = item[1];
        }
        return next;
      });
      nextUrls = [];
    };

    void run();
    return () => {
      cancelled = true;
      nextUrls.forEach((url) => URL.revokeObjectURL(url));
    };
  }, [attachments]);

  // Fetch execution details when task changes
  useEffect(() => {
    if (task && shouldFetchExecutionDetail) {
      fetchExecutionDetail();
      setExecutionFlowCollapsed(false);
      setTakeoverMessage(null);
      setTakeoverError(null);
      return;
    }
    setExecutionDetail(null);
    setLoadingExecution(false);
  }, [shouldFetchExecutionDetail, task?.id]);

  const fetchExecutionDetail = async (): Promise<ExecutionDetailResponse | null> => {
    if (!task || !session?.access_token || !shouldFetchExecutionDetail) return null;
    setLoadingExecution(true);
    try {
      const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';
      const response = await fetch(
        `${API_URL}/api/v1/worker/execution/${task.id}`,
        {
          headers: {
            'Authorization': `Bearer ${session.access_token}`,
            'Content-Type': 'application/json',
          },
        }
      );
      if (response.ok) {
        const data = await response.json();
        setExecutionDetail(data);
        return data;
      }
    } catch (error) {
      console.log('No execution detail found or error fetching:', error);
    } finally {
      setLoadingExecution(false);
    }
    return null;
  };

  const sourceLabelForWorker = (workerLabel: string, source?: string | null): string | null => {
    const normalized = String(source || '').toLowerCase();
    if (normalized === 'durable_events') return `Source: ${workerLabel} (durable trace)`;
    if (normalized === 'execution_timeline') return `Source: ${workerLabel} (execution timeline)`;
    if (normalized === 'browser_execution') return `Source: ${workerLabel} (browser execution)`;
    if (normalized === 'ingestion') return `Source: ${workerLabel} (ingestion pipeline)`;
    return null;
  };
  const workerFlowSections = (executionDetail?.worker_flows || []).filter((section) => {
    const sectionSteps = section?.flow_steps || [];
    const sectionVideos = section?.videos || [];
    return sectionSteps.length > 0 || sectionVideos.length > 0;
  });
  const hasExecutionTimeline =
    !!(executionDetail?.timeline && executionDetail.timeline.length > 0) ||
    !!(executionDetail?.execution_timeline && executionDetail.execution_timeline.length > 0) ||
    !!(executionDetail?.customer_flow_steps && executionDetail.customer_flow_steps.length > 0) ||
    !!(executionDetail?.flow_steps && executionDetail.flow_steps.length > 0) ||
    workerFlowSections.length > 0 ||
    !!((executionDetail?.timeline_event_count || 0) > 0);
  const auditModeEffective = executionDetail?.audit_mode_effective || 'timeline';
  const auditModePreference = executionDetail?.audit_mode_preference || 'timeline';
  const auditVideos = (executionDetail?.audit_videos || []).filter((video) => video.available && !!video.url);
  const hasRetroAuditVideo = auditVideos.length > 0;
  const showVideoFirstAudit = auditModeEffective === 'retro_video' && hasRetroAuditVideo;
  const showAuditFallbackBadge = !!executionDetail?.audit_fallback_applied;
  const isWaitingForFirstStep = executionDetail?.timeline_state === 'waiting_for_first_step';
  const showExecutionFlowSection =
    loadingExecution ||
    hasExecutionTimeline ||
    isWaitingForFirstStep ||
    executionDetail?.timeline_source === 'durable_events' ||
    showVideoFirstAudit ||
    showAuditFallbackBadge;
  const executionFlowWorkerLabel =
    workerFlowSections.length > 1
      ? 'Multi Worker'
      : workerFlowSections.length === 1
        ? (workerFlowSections[0].worker_label || 'Worker')
        : executionDetail?.audit_domain === 'growth'
          ? 'Growth Worker'
          : task?.type === 'bookkeeping' ||
        (executionDetail?.leased_by || '').toLowerCase().includes('bookkeeper') ||
        (executionDetail?.fork_created_by || '').toLowerCase().includes('bookkeeper')
          ? 'Bookkeeper Worker'
          : 'Research Worker';
  const timelineSourceLabel =
    workerFlowSections.length > 0
      ? null
      : sourceLabelForWorker(executionFlowWorkerLabel, executionDetail?.timeline_source);
  const authState = executionDetail?.auth_state || 'unknown';
  const blockedReason = String(executionDetail?.blocked_reason || '').trim();
  const reauthRequired = !!executionDetail?.reauth_handoff_required;
  const authPolicy = executionDetail?.auth_policy || 'session_only';
  const authProfileState = executionDetail?.auth_profile_state || 'unknown';
  const authProbeFinalUrl = executionDetail?.auth_probe_final_url;
  const reauthRequestedAt = executionDetail?.reauth_requested_at;
  const needsContextReasonRaw = String((task?.extractedData as any)?.needs_context_reason || '');
  const managedAuthProvider = inferManagedAuthProvider({
    explicitProvider: executionDetail?.managed_auth_provider || (task?.extractedData as any)?.managed_auth_provider,
    authProbeFinalUrl,
    needsContextReason: needsContextReasonRaw,
    taskType: task?.type,
  });
  const managedAuthProviderName = providerDisplayName(managedAuthProvider);
  const useDesktopLocalManagedAuth = canUseDesktopLocalManagedAuth(managedAuthProvider);
  const managedAuthSessionLabel =
    managedAuthProvider === 'unknown' ? 'your session' : `your ${managedAuthProviderName} session`;
  const hasAuthHandoffSignal =
    reauthRequired ||
    authState === 'unauthenticated' ||
    authProfileState === 'blocked' ||
    authProfileState === 'stale' ||
    isAuthBlockedReason(blockedReason) ||
    Boolean(reauthRequestedAt || executionDetail?.browser_context_request_id);
  const showAuthStateCard = !!executionDetail && hasAuthHandoffSignal;
  const isBookkeeperFinalized =
    task?.status === 'approved' &&
    Boolean((task?.extractedData as Record<string, unknown> | undefined)?.bookkeeper_success);
  const detailsFieldCapabilities = EDITABLE_DETAIL_FIELDS.reduce((acc, field) => {
    acc[field] = getFieldCapability(editCapabilities, field);
    return acc;
  }, {} as Record<TaskEditableField, TaskEditFieldCapability>);
  const hasEditableDetailsField = EDITABLE_DETAIL_FIELDS.some((field) => detailsFieldCapabilities[field].editable);
  const detailsReadOnlyReason =
    editCapabilities?.reason ||
    EDITABLE_DETAIL_FIELDS.map((field) => detailsFieldCapabilities[field].reason).find((reason) => !!reason) ||
    null;
  const showAmountSection =
    detailsWorkspace === 'finance' &&
    (typeof task?.amount === 'number' || (isEditingDetails && detailForm));

  const handleDetailsFieldChange = (field: keyof TaskEditFormState, value: string) => {
    setDetailForm((prev) => (prev ? { ...prev, [field]: value } : prev));
  };

  const startEditDetails = () => {
    if (!task || !onSaveDetails || !hasEditableDetailsField) return;
    setDetailForm(buildFormFromTask(task));
    setDetailsError(null);
    setIsEditingDetails(true);
  };

  const cancelEditDetails = () => {
    if (!task) return;
    setDetailForm(buildFormFromTask(task));
    setDetailsError(null);
    setIsEditingDetails(false);
  };

  const saveDetails = async () => {
    if (!task || !onSaveDetails || !detailForm) return;
    const parsed = buildDraftFromForm(detailForm);
    if (!parsed.draft) {
      setDetailsError(parsed.error || 'Invalid detail values');
      return;
    }

    setIsSavingDetails(true);
    setDetailsError(null);
    try {
      const maybeUpdated = await onSaveDetails(task, parsed.draft);
      if (maybeUpdated) {
        setDetailForm(buildFormFromTask(maybeUpdated));
      }
      setIsEditingDetails(false);
    } catch (error) {
      const message =
        error && typeof error === 'object' && 'message' in error
          ? String((error as any).message)
          : 'Failed to save task details.';
      setDetailsError(message);
    } finally {
      setIsSavingDetails(false);
    }
  };

  const refreshManagedAuthLocalStatus = async () => {
    if (!useDesktopLocalManagedAuth) return;
    try {
      const statusResult = await window.electron?.managedAuth?.getLocalSessionStatus?.({
        provider: managedAuthProvider,
      });
      if (!statusResult?.success) {
        throw new Error(statusResult?.error || 'Unable to refresh managed auth status.');
      }
      setManagedAuthLocalStatus({
        provider: managedAuthProvider,
        windowOpen: Boolean(statusResult.windowOpen),
        status: (statusResult.status || 'unknown') as ManagedAuthLocalStatus['status'],
        currentUrl: statusResult.currentUrl || null,
      });
      if (statusResult.status === 'authenticated') {
        setTakeoverMessage('Authenticated session detected. Capturing snapshot and resuming…');
        if (takeoverStarted && !takeoverLoading && !autoResumeInFlightRef.current) {
          autoResumeInFlightRef.current = true;
          void runTakeoverAction('complete');
        }
      } else if (!statusResult.windowOpen) {
        setTakeoverMessage('Managed auth window is closed. Re-open takeover or click Snapshot + Resume.');
      } else {
        setTakeoverMessage('Managed auth session is open. Complete login, then snapshot and resume.');
      }
      return statusResult;
    } catch (error) {
      const message =
        error && typeof error === 'object' && 'message' in error
          ? String((error as any).message)
          : 'Unable to refresh managed auth status.';
      setTakeoverError(message);
      return null;
    }
  };

  const bringManagedAuthWindowToFront = async () => {
    if (!useDesktopLocalManagedAuth) return;
    try {
      const statusResult = await window.electron?.managedAuth?.getLocalSessionStatus?.({
        provider: managedAuthProvider,
      });
      if (statusResult?.success && statusResult.windowOpen) {
        const focusResult = await window.electron?.managedAuth?.focusLocalSession?.({
          provider: managedAuthProvider,
        });
        if (!focusResult?.success) {
          throw new Error(focusResult?.error || 'Unable to open managed auth window.');
        }
      } else {
        const reopenResult = await window.electron?.managedAuth?.openLocalSession?.({
          provider: managedAuthProvider,
          forceReload: false,
          navigate: true,
          resetSession: false,
        });
        if (!reopenResult?.success) {
          throw new Error(reopenResult?.error || 'Unable to reopen managed auth window.');
        }
        setManagedAuthLocalStatus({
          provider: managedAuthProvider,
          windowOpen: true,
          status: 'navigated',
          currentUrl: reopenResult.currentUrl || reopenResult.targetUrl || null,
        });
        setTakeoverMessage(`Desktop ${managedAuthProviderName} window reopened. Complete login there, then snapshot and resume.`);
      }
      await refreshManagedAuthLocalStatus();
    } catch (error) {
      const message =
        error && typeof error === 'object' && 'message' in error
          ? String((error as any).message)
          : 'Unable to open managed auth window.';
      setTakeoverError(message);
    }
  };

  const focusConsoleWindow = async () => {
    try {
      await window.electron?.focusMainWindow?.();
    } catch (_error) {
      // Best effort; no-op in web/non-electron contexts.
    }
  };

  const runTakeoverAction = async (action: 'start' | 'complete') => {
    // The worker may set reauth flags before the BrowserContextRequest row is created.
    // Retry a couple times to avoid "no request id" dead-ends in the UI.
    let current = executionDetail;
    for (let i = 0; i < 3; i++) {
      if (current?.browser_context_request_id) break;
      current = await fetchExecutionDetail();
      if (current?.browser_context_request_id) break;
      await new Promise((r) => setTimeout(r, 400));
    }
    const requestId = current?.browser_context_request_id;
    if (!requestId) {
      setTakeoverError('No takeover request id available yet. Please wait a moment and retry.');
      return;
    }
    setTakeoverLoading(true);
    setTakeoverError(null);
    setTakeoverMessage(action === 'start' ? 'Starting takeover…' : 'Resuming automation…');
    try {
      if (action === 'start') {
        autoResumeInFlightRef.current = false;
        const resp = await startBrowserContextTakeover(requestId);
        const viewerUrl: string | undefined =
          (resp as any)?.data?.viewer_url_desktop ||
          (resp as any)?.data?.viewer_url || (resp as any)?.data?.viewerUrl || (resp as any)?.data?.viewer_url;
        if (useDesktopLocalManagedAuth) {
          const localResult = await window.electron!.managedAuth!.openLocalSession({
            provider: managedAuthProvider,
            forceReload: true,
            navigate: true,
            resetSession: managedAuthProvider === 'xero',
          });
          if (!localResult?.success) {
            throw new Error(localResult?.error || 'Unable to open desktop managed auth window.');
          }
          setManagedAuthOpen(false);
          setManagedAuthUrl(null);
          setManagedAuthLocalStatus({
            provider: managedAuthProvider,
            windowOpen: true,
            status: 'navigated',
            currentUrl: localResult.currentUrl || localResult.targetUrl || null,
          });
          setTakeoverMessage(
            `Takeover started in desktop ${managedAuthProviderName}. Complete login there; we auto-run Snapshot + Resume on success.`
          );
        } else if (viewerUrl) {
          // Web fallback: keep user in-app with embedded takeover.
          setManagedAuthUrl(viewerUrl);
          setManagedAuthOpen(true);
          setTakeoverMessage('Takeover started. Complete login in the embedded session, then click Resume Automation.');
        } else {
          setTakeoverMessage('Takeover started. Open the managed auth session from the task timeline, then click Resume Automation.');
        }
      } else {
        const metadata: Record<string, unknown> = {};
        if (canUseDesktopLocalManagedAuth(managedAuthProvider)) {
          const snapshotResult = await window.electron!.managedAuth!.snapshotLocalSession({
            provider: managedAuthProvider,
            closeWindow: false,
          });
          if (!snapshotResult?.success) {
            throw new Error(snapshotResult?.error || 'Unable to capture desktop managed auth session.');
          }
          const cookies = Array.isArray(snapshotResult.cookies) ? snapshotResult.cookies : [];
          if (cookies.length === 0) {
            throw new Error(
              `No ${managedAuthProviderName} cookies were captured from desktop session. Complete login and retry Resume Automation.`
            );
          }
          await pushBrowserContextCookiesDirect({
            cookies,
            domains: Array.isArray(snapshotResult.domains) ? snapshotResult.domains : [],
            provider: managedAuthProvider,
            user_agent: snapshotResult.userAgent,
          });
          metadata.context_refreshed = true;
          metadata.managed_auth_provider = managedAuthProvider;
          metadata.auth_handoff_source = 'desktop_local_session';
          metadata.desktop_local_snapshot_cookie_count = Number(snapshotResult.cookieCount || cookies.length);
          metadata.desktop_local_snapshot_at = new Date().toISOString();
          if (snapshotResult.currentUrl) {
            metadata.auth_probe_final_url = snapshotResult.currentUrl;
          }
        }
        await completeBrowserContextTakeover(requestId, metadata);
        if (canUseDesktopLocalManagedAuth(managedAuthProvider)) {
          void window.electron?.managedAuth?.closeLocalSession?.({ provider: managedAuthProvider });
          await focusConsoleWindow();
        }
        setTakeoverMessage('Resume requested. If session is refreshed, automation will re-queue shortly.');
        setTakeoverStarted(false);
        autoResumeInFlightRef.current = false;
        setManagedAuthLocalStatus((prev) =>
          prev
            ? {
                ...prev,
                windowOpen: false,
              }
            : prev
        );
        setManagedAuthOpen(false);
      }
      if (action === 'start') {
        setTakeoverStarted(true);
      }
      await fetchExecutionDetail();
    } catch (error) {
      console.error(error);
      const responseDetail =
        error && typeof error === 'object'
          ? (error as any)?.response?.data?.detail || (error as any)?.response?.data?.message
          : null;
      const message =
        (responseDetail ? String(responseDetail) : null) ||
        (error && typeof error === 'object' && 'message' in error
          ? String((error as any).message)
          : 'Takeover request failed');
      setTakeoverError(message);
      setTakeoverMessage(null);
    } finally {
      setTakeoverLoading(false);
    }
  };

  useEffect(() => {
    if (!task?.id) return;
    if (!takeoverStarted || takeoverLoading) return;
    if (!useDesktopLocalManagedAuth) return;
    const subscribe = window.electron?.managedAuth?.onEvent;
    if (!subscribe) return;
    const unsubscribe = subscribe((event: ManagedAuthDesktopEvent) => {
      if (!event || typeof event !== 'object') return;
      if (event.provider !== managedAuthProvider) return;
      if (event.type === 'window_closed') {
        setManagedAuthLocalStatus((prev) =>
          prev
            ? { ...prev, windowOpen: false, status: prev.status || 'unknown' }
            : {
                provider: managedAuthProvider,
                windowOpen: false,
                status: 'unknown',
                currentUrl: null,
              }
        );
        return;
      }
      if (event.type === 'window_opened' || event.type === 'navigation') {
        setManagedAuthLocalStatus({
          provider: managedAuthProvider,
          windowOpen: true,
          status: event.status || 'navigated',
          currentUrl: event.currentUrl || null,
        });
      }
      if (event.type !== 'navigation') return;
      if (event.status !== 'authenticated') return;
      if (autoResumeInFlightRef.current) return;
      autoResumeInFlightRef.current = true;
      setTakeoverMessage('Login detected. Capturing session and resuming automation…');
      void runTakeoverAction('complete');
    });
    return () => {
      if (typeof unsubscribe === 'function') unsubscribe();
    };
  }, [managedAuthProvider, takeoverLoading, takeoverStarted, task?.id, useDesktopLocalManagedAuth]);

  useEffect(() => {
    if (!task?.id) return;
    if (!takeoverStarted || takeoverLoading) return;
    if (!useDesktopLocalManagedAuth) return;
    let cancelled = false;

    const poll = async () => {
      if (cancelled) return;
      await refreshManagedAuthLocalStatus();
    };

    void poll();
    const intervalId = window.setInterval(() => {
      void poll();
    }, 2500);

    return () => {
      cancelled = true;
      window.clearInterval(intervalId);
    };
  }, [managedAuthProvider, task?.id, takeoverLoading, takeoverStarted, useDesktopLocalManagedAuth]);

  const expandedAttachment = expandedAttachmentId
    ? (attachments.find((item) => item.document_id === expandedAttachmentId) || null)
    : null;
  const expandedAttachmentIsPdf = expandedAttachment ? isPdfAttachment(expandedAttachment) : false;
  const expandedAttachmentIsImage = expandedAttachment ? isImageAttachment(expandedAttachment) : false;
  const expandedAttachmentUrl = expandedAttachment
    ? (expandedAttachmentIsPdf
      ? String(pdfPreviewUrls[expandedAttachment.document_id] || '')
      : String(expandedAttachment.access_url || ''))
    : '';
  useEffect(() => {
    if (!expandedAttachmentId) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        setExpandedAttachmentId(null);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [expandedAttachmentId]);

  return (
    <>
    <AnimatePresence>
      {task && (
        <motion.div
          initial={{ opacity: 0, x: 20 }}
          animate={{ opacity: 1, x: 0 }}
          exit={{ opacity: 0, x: 20 }}
          transition={{ type: 'spring', stiffness: 300, damping: 30 }}
          className={cn(
            'bg-card h-full flex flex-col overflow-hidden',
            variant === 'panel' ? 'border-l border-border' : 'border-0'
          )}
        >
          {/* Header */}
          <div className={cn('border-b border-border flex items-center justify-between', variant === 'panel' ? 'px-6 py-4' : 'px-3 py-3')}>
            {variant === 'screen' ? (
              <button
                type="button"
                onClick={onClose}
                className="inline-flex items-center gap-2 rounded-xl border border-border bg-card px-3 py-2 text-sm font-semibold hover:bg-secondary/60"
              >
                <ArrowLeft className="w-4 h-4" />
                Back
              </button>
            ) : (
              <div className="flex items-center gap-3">
                <div className={cn('p-2 rounded-lg', getTypeColor(task.type))}>{getTypeIcon(task.type)}</div>
                <div>
                  <h2 className="text-lg font-semibold text-foreground">Task Details</h2>
                  <p className="text-xs text-muted-foreground">ID: {task.id.slice(0, 8)}</p>
                </div>
              </div>
            )}

            {variant === 'screen' ? (
              <div className="min-w-0 flex-1 text-center">
                <div className="text-sm font-bold text-foreground">Task Detail</div>
                <div className="truncate text-xs text-muted-foreground">{task.summary}</div>
              </div>
            ) : null}

            <div className="flex items-center gap-2">
              {/* Delete Button */}
              {onDelete && (
                <button
                  onClick={() => onDelete(task.id)}
                  className="p-2 hover:bg-red-50 hover:text-red-600 rounded-lg transition-colors text-muted-foreground"
                  title="Delete task"
                >
                  <Trash2 className="w-5 h-5" />
                </button>
              )}
              {onSaveDetails && isEditingDetails && (
                <>
                  <button
                    type="button"
                    onClick={saveDetails}
                    disabled={isSavingDetails}
                    className={cn(
                      "rounded-lg px-3 py-2 text-xs font-semibold border border-green-300 bg-green-100 text-green-800 hover:bg-green-200",
                      isSavingDetails && "opacity-60 cursor-not-allowed"
                    )}
                  >
                    {isSavingDetails ? 'Saving...' : 'Save'}
                  </button>
                  <button
                    type="button"
                    onClick={cancelEditDetails}
                    disabled={isSavingDetails}
                    className={cn(
                      "rounded-lg px-3 py-2 text-xs font-semibold border border-border bg-secondary/40 text-foreground hover:bg-secondary/60",
                      isSavingDetails && "opacity-60 cursor-not-allowed"
                    )}
                  >
                    Cancel
                  </button>
                </>
              )}
              {onSaveDetails && !isEditingDetails && (
                <button
                  type="button"
                  onClick={startEditDetails}
                  disabled={isSavingDetails || !hasEditableDetailsField}
                  title={!hasEditableDetailsField ? detailsReadOnlyReason || 'Editing is not supported for this task.' : 'Edit details'}
                  className={cn(
                    "rounded-lg px-3 py-2 text-xs font-semibold border transition-colors border-border bg-secondary/40 text-foreground hover:bg-secondary/60",
                    (isSavingDetails || !hasEditableDetailsField) && "opacity-60 cursor-not-allowed hover:bg-inherit"
                  )}
                >
                  Edit Details
                </button>
              )}
              {headerActions}

              {variant === 'panel' ? (
                <button onClick={onClose} className="p-2 hover:bg-secondary rounded-lg transition-colors">
                  <X className="w-5 h-5 text-muted-foreground" />
                </button>
              ) : null}
            </div>
          </div>

          {/* Content */}
          <div
            className={cn(
              'flex-1 overflow-y-auto space-y-6',
              variant === 'panel' ? 'p-6' : 'px-3 py-3',
              // In mobile "screen" mode, reserve room for fixed bottom chrome.
              variant === 'screen' &&
                'pb-[calc(var(--mobile-tabs-h,4rem)+env(safe-area-inset-bottom)+var(--mobile-action-h,88px)+var(--mobile-ask-h,0px)+24px)]'
            )}
          >
            {/* Summary */}
            <div>
              {!isEditingDetails && (
                <h3 className="text-xl font-semibold text-foreground mb-2">{task.summary}</h3>
              )}
              {isEditingDetails && detailForm && (
                <label className="mb-2 block space-y-1">
                  <span className="text-xs text-muted-foreground">
                    {isGrowthLeadTask ? 'Lead Name' : 'Summary'}
                  </span>
                  <input
                    type="text"
                    aria-label={isGrowthLeadTask ? 'Lead Name' : 'Summary'}
                    value={isGrowthLeadTask ? detailForm.leadName : detailForm.summary}
                    onChange={(event) =>
                      handleDetailsFieldChange(isGrowthLeadTask ? 'leadName' : 'summary', event.target.value)
                    }
                    disabled={isSavingDetails || !(isGrowthLeadTask ? detailsFieldCapabilities.leadName.editable : detailsFieldCapabilities.summary.editable)}
                    title={isGrowthLeadTask ? detailsFieldCapabilities.leadName.reason : detailsFieldCapabilities.summary.reason}
                    className={cn(
                      "w-full rounded-md border border-border bg-card px-3 py-2 text-base text-foreground outline-none",
                      (isSavingDetails || !(isGrowthLeadTask ? detailsFieldCapabilities.leadName.editable : detailsFieldCapabilities.summary.editable)) && "opacity-70 cursor-not-allowed"
                    )}
                  />
                </label>
              )}
              <div className="flex items-center gap-3 text-sm text-muted-foreground">
                <span className={cn("px-2 py-1 rounded-full text-xs font-medium capitalize", getStatusColor(task.status))}>
                  {task.status.replace('_', ' ')}
                </span>
                <span className="flex items-center gap-1">
                  <Clock className="w-4 h-4" />
                  {formatDate(task.createdAt)}
                </span>
              </div>
            </div>
            {detailsError && (
              <div className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
                {detailsError}
              </div>
            )}
            {onSaveDetails && !isEditingDetails && !hasEditableDetailsField && (
              <div className="text-xs text-muted-foreground">
                {detailsReadOnlyReason || 'This task is read-only.'}
              </div>
            )}

            {/* Amount */}
            {showAmountSection && (
              <div className="bg-secondary/50 rounded-xl p-4">
                <p className="text-sm text-muted-foreground mb-1">Amount</p>
                {!isEditingDetails && typeof task.amount === 'number' ? (
                  <p className="text-3xl font-bold text-foreground">
                    {formatCurrency(task.amount, task.currency)}
                  </p>
                ) : (
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    <label className="space-y-1">
                      <span className="text-xs text-muted-foreground">Amount</span>
                      <input
                        type="text"
                        inputMode="decimal"
                        aria-label="Amount"
                        value={detailForm?.amount ?? ''}
                        onChange={(event) => handleDetailsFieldChange('amount', event.target.value)}
                        disabled={isSavingDetails || !detailsFieldCapabilities.amount.editable}
                        title={detailsFieldCapabilities.amount.reason}
                        className={cn(
                          "w-full rounded-md border border-border bg-card px-3 py-2 text-sm text-foreground outline-none",
                          (isSavingDetails || !detailsFieldCapabilities.amount.editable) && "opacity-70 cursor-not-allowed"
                        )}
                      />
                    </label>
                    <label className="space-y-1">
                      <span className="text-xs text-muted-foreground">Currency</span>
                      <input
                        type="text"
                        aria-label="Currency"
                        value={detailForm?.currency ?? ''}
                        onChange={(event) => handleDetailsFieldChange('currency', event.target.value)}
                        disabled={isSavingDetails || !detailsFieldCapabilities.currency.editable}
                        title={detailsFieldCapabilities.currency.reason}
                        className={cn(
                          "w-full rounded-md border border-border bg-card px-3 py-2 text-sm text-foreground outline-none",
                          (isSavingDetails || !detailsFieldCapabilities.currency.editable) && "opacity-70 cursor-not-allowed"
                        )}
                      />
                    </label>
                  </div>
                )}
              </div>
            )}

            {/* Confidence Score */}
            <div className={cn("rounded-xl p-4", confidenceColor.bg)}>
              <div className="flex items-center justify-between mb-2">
                <p className="text-sm font-medium">AI Confidence</p>
                <div className="flex items-center gap-2">
                  {confidenceValue === null ? (
                    <Minus className={cn("w-5 h-5", confidenceColor.text)} />
                  ) : confidenceValue >= 70 ? (
                    <TrendingUp className={cn("w-5 h-5", confidenceColor.text)} />
                  ) : confidenceValue >= 50 ? (
                    <Minus className={cn("w-5 h-5", confidenceColor.text)} />
                  ) : (
                    <TrendingDown className={cn("w-5 h-5", confidenceColor.text)} />
                  )}
                  <span className={cn("text-2xl font-bold", confidenceColor.text)}>
                    {confidenceValue === null ? 'N/A' : `${parseFloat(confidenceValue.toFixed(2))}%`}
                  </span>
                </div>
              </div>
              {confidenceValue !== null && (
                <div className="h-3 bg-white/50 rounded-full overflow-hidden">
                  <div
                    className={cn(
                      "h-full rounded-full transition-all",
                      confidenceValue >= 90 ? "bg-green-500" :
                      confidenceValue >= 70 ? "bg-yellow-500" :
                      confidenceValue >= 50 ? "bg-orange-500" : "bg-red-500"
                    )}
                    style={{ width: `${confidenceValue}%` }}
                  />
                </div>
              )}
              {activeProfile?.id && (
                <button
                  onClick={() => setShowEvidenceDrawer(true)}
                  className="mt-2 w-full flex items-center justify-center gap-1.5 py-1.5 rounded-lg text-xs font-medium text-primary/80 hover:text-primary hover:bg-white/40 transition-colors"
                >
                  <Brain className="w-3 h-3" />
                  Why this recommendation?
                </button>
              )}
            </div>

            {task.status === 'needs_context' && (
              <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3">
                <p className="text-xs font-semibold uppercase tracking-wide text-amber-800">
                  Needs Context Reason
                </p>
                <p className="mt-1 text-sm text-amber-900">
                  {reauthRequired
                    ? blockedReason === 'waf_block'
                      ? `Session refresh is required, but ${managedAuthProviderName} is blocking the cloud browser. Start takeover from desktop/mobile managed auth and retry.`
                      : `Session refresh is required to continue automation. Start takeover to refresh ${managedAuthSessionLabel}.`
                    : executionDetail?.graduation_reason === 'below_threshold'
                      ? 'Graduation score is below the configured threshold.'
                      : executionDetail?.graduation_reason === 'invoice_found'
                        ? 'Invoice evidence found but additional review is still required.'
                        : executionDetail?.graduation_reason === 'threshold_met'
                          ? (String((task.extractedData as any)?.needs_context_reason || '') || 'Additional context is required to proceed.')
                        : executionDetail?.graduation_reason
                          ? 'Graduation score policy requested human context.'
                          : (String((task.extractedData as any)?.needs_context_reason || '') || 'Additional context is required to proceed.')}
                </p>
                {!reauthRequired && executionDetail?.graduation_reason && (
                  <p className="mt-1 text-xs text-amber-800/90">
                    Graduation score: {typeof executionDetail.graduation_confidence === 'number'
                      ? `${(executionDetail.graduation_confidence * 100).toFixed(0)}%`
                      : 'N/A'}
                    {typeof executionDetail.graduation_threshold === 'number'
                      ? `, threshold: ${(executionDetail.graduation_threshold * 100).toFixed(0)}%`
                      : ''}
                  </p>
                )}
              </div>
            )}

            {showAuthStateCard && (
              <div className="rounded-xl border border-border bg-secondary/20 px-4 py-3 space-y-2">
                <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  Auth State
                </p>
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
                  <span className={cn(
                    "px-2 py-0.5 rounded-full text-xs font-medium capitalize",
                    authState === 'authenticated'
                      ? 'bg-green-100 text-green-700'
                      : authState === 'unauthenticated'
                        ? 'bg-amber-100 text-amber-800'
                        : 'bg-gray-100 text-gray-700'
                  )}>
                    {authState}
                  </span>
                  {executionDetail.blocked_reason && (
                    <span className="text-xs text-muted-foreground">
                      blocked: {executionDetail.blocked_reason}
                    </span>
                  )}
                  <span className="text-xs text-muted-foreground">
                    profile: {authProfileState}
                  </span>
                  <span className="text-xs text-muted-foreground">
                    policy: {authPolicy}
                  </span>
                  <span className="text-xs text-muted-foreground">
                    provider: {managedAuthProviderName}
                  </span>
                  {typeof executionDetail.context_quality_score === 'number' && (
                    <span className="text-xs text-muted-foreground">
                      quality: {executionDetail.context_quality_score}
                    </span>
                  )}
                </div>
                {reauthRequired && (
                  <div className="space-y-2">
                    <p className="text-xs text-amber-800 bg-amber-50 border border-amber-200 rounded-md px-2 py-1.5">
                      Session refresh required. Automation is paused until takeover is completed.
                    </p>
                    {!(useDesktopLocalManagedAuth && takeoverStarted) && (
                      <div className="flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          disabled={takeoverLoading}
                          onClick={() => runTakeoverAction('start')}
                          title={executionDetail.browser_context_request_id ? 'Start manual takeover' : 'Will refresh execution details to resolve takeover request id'}
                          className="px-2.5 py-1 rounded-md text-xs font-medium bg-amber-100 text-amber-800 hover:bg-amber-200 disabled:opacity-60"
                        >
                          Start Takeover
                        </button>
                        <button
                          type="button"
                          disabled={takeoverLoading}
                          onClick={() => runTakeoverAction('complete')}
                          title={executionDetail.browser_context_request_id ? 'Capture session and resume automation' : 'Will refresh execution details to resolve takeover request id'}
                          className="px-2.5 py-1 rounded-md text-xs font-medium bg-green-100 text-green-800 hover:bg-green-200 disabled:opacity-60"
                        >
                          {useDesktopLocalManagedAuth ? 'Snapshot + Resume' : 'Resume Automation'}
                        </button>
                      </div>
                    )}
                    {useDesktopLocalManagedAuth && takeoverStarted && (
                      <div className="relative z-10 pointer-events-auto rounded-md border border-amber-200 bg-amber-50/60 px-2 py-2 space-y-2">
                        <p className="text-[11px] font-semibold uppercase tracking-wide text-amber-800">
                          Managed Auth Controls
                        </p>
                        <div className="relative z-10 flex flex-wrap items-center gap-2 pointer-events-auto">
                          <button
                            type="button"
                            disabled={false}
                            onClick={() => void refreshManagedAuthLocalStatus()}
                            className="pointer-events-auto px-2.5 py-1 rounded-md text-xs font-medium bg-card border border-border text-foreground hover:bg-secondary/60 disabled:opacity-60 inline-flex items-center gap-1"
                          >
                            <RefreshCw className="h-3.5 w-3.5" />
                            Refresh status
                          </button>
                          <button
                            type="button"
                            disabled={takeoverLoading}
                            onClick={() => runTakeoverAction('complete')}
                            className="pointer-events-auto px-2.5 py-1 rounded-md text-xs font-medium bg-green-100 text-green-800 hover:bg-green-200 disabled:opacity-60"
                          >
                            Snapshot + Resume
                          </button>
                          <button
                            type="button"
                            disabled={false}
                            onClick={() => void focusConsoleWindow()}
                            className="pointer-events-auto px-2.5 py-1 rounded-md text-xs font-medium bg-secondary text-foreground hover:bg-secondary/70 disabled:opacity-60"
                          >
                            Back to Console
                          </button>
                          <button
                            type="button"
                            disabled={false}
                            onClick={() => void bringManagedAuthWindowToFront()}
                            className="pointer-events-auto px-2.5 py-1 rounded-md text-xs font-medium bg-secondary text-foreground hover:bg-secondary/70 disabled:opacity-60"
                          >
                            {managedAuthLocalStatus?.windowOpen ? 'Open Takeover' : 'Re-open Takeover'}
                          </button>
                        </div>
                        <p className="text-[11px] text-muted-foreground">
                          Status: {managedAuthLocalStatus?.status || 'unknown'}
                          {' • '}
                          Window: {managedAuthLocalStatus?.windowOpen ? 'open' : 'closed'}
                        </p>
                        {managedAuthLocalStatus?.currentUrl && (
                          <p className="text-[11px] text-muted-foreground truncate" title={managedAuthLocalStatus.currentUrl}>
                            URL: {managedAuthLocalStatus.currentUrl}
                          </p>
                        )}
                      </div>
                    )}
                    {(takeoverMessage || takeoverError) && (
                      <p className={cn(
                        "text-[11px] rounded-md px-2 py-1",
                        takeoverError ? "bg-red-50 text-red-700 border border-red-200" : "bg-secondary/50 text-muted-foreground border border-border"
                      )}>
                        {takeoverError || takeoverMessage}
                      </p>
                    )}
                    {(reauthRequestedAt || authProbeFinalUrl) && (
                      <p className="text-[11px] text-muted-foreground flex min-w-0 flex-col gap-y-0.5 sm:flex-row sm:items-center sm:gap-1">
                        <span className="shrink-0">
                          {reauthRequestedAt ? `Requested: ${formatDate(reauthRequestedAt)}` : 'Requested: -'}
                        </span>
                        {authProbeFinalUrl && (
                          <span className="flex min-w-0 items-center gap-1">
                            <span className="shrink-0">• Probe URL:</span>
                            <a
                              href={authProbeFinalUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              title={authProbeFinalUrl}
                              className="min-w-0 flex-1 truncate underline underline-offset-2 hover:text-foreground"
                            >
                              {authProbeFinalUrl}
                            </a>
                          </span>
                        )}
                      </p>
                    )}
                  </div>
                )}
              </div>
            )}

            {isGrowthTask && !isGrowthLeadTask && (
              <div className="space-y-3 rounded-xl border border-border bg-secondary/20 p-4">
                <h4 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground">
                  Growth Signal Context
                </h4>
                {growthSignalId && (
                  <div className="space-y-2">
                    <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">AI Analysis</p>
                    <InsightsPanel signalId={growthSignalId} />
                  </div>
                )}
                {growthPostUrl && (
                  <a
                    href={String(growthPostUrl)}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-sm font-medium text-primary hover:underline"
                  >
                    <Link2 className="h-4 w-4" />
                    Open Original Post
                  </a>
                )}
                {growthPostText && (
                  <div className="rounded-lg border border-border bg-card p-3">
                    <p className="text-xs font-medium text-muted-foreground">Post</p>
                    <p
                      className={cn(
                        "mt-1 text-sm text-foreground whitespace-pre-wrap",
                        !growthPostExpanded && growthPostCanExpand && "line-clamp-6"
                      )}
                    >
                      {growthPostText}
                    </p>
                    {growthPostCanExpand && !growthPostExpanded ? (
                      <button
                        type="button"
                        onClick={() => setGrowthPostExpanded(true)}
                        className="mt-2 text-xs font-semibold text-primary hover:underline"
                        aria-label="Expand post content"
                      >
                        ...
                      </button>
                    ) : null}
                  </div>
                )}
                <div className="grid grid-cols-3 gap-2">
                  <div className="rounded-lg border border-border bg-card p-2">
                    <p className="text-[11px] text-muted-foreground">Impressions</p>
                    <p className="text-lg font-semibold">{growthImpressions ?? 'N/A'}</p>
                  </div>
                  <div className="rounded-lg border border-border bg-card p-2">
                    <p className="text-[11px] text-muted-foreground">Reactions</p>
                    <p className="text-lg font-semibold">{growthReactions ?? 'N/A'}</p>
                  </div>
                  <div className="rounded-lg border border-border bg-card p-2">
                    <p className="text-[11px] text-muted-foreground">Comments</p>
                    <p className="text-lg font-semibold">{growthCommentsCount ?? 'N/A'}</p>
                  </div>
                </div>
                {growthComments.length > 0 && (
                  <div className="space-y-2">
                    <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">Top Comments</p>
                    <div className="max-h-56 space-y-2 overflow-y-auto pr-1">
                      {growthComments.slice(0, 6).map((comment, index) => (
                        <div key={`growth-comment-${index}`} className="rounded-lg border border-border bg-card p-2">
                          <div className="flex items-center justify-between text-xs text-muted-foreground">
                            <span>{comment.author || 'Unknown author'}</span>
                            <span>{comment.posted_ago || ''}</span>
                          </div>
                          <p className="mt-1 text-sm text-foreground whitespace-pre-wrap">{comment.text || ''}</p>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}

            {isGrowthLeadTask && detailForm && (
              <div className="space-y-3 rounded-xl border border-border bg-secondary/20 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h4 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground">
                    Lead Details
                  </h4>
                  <div className="flex items-center gap-2">
                    {growthLeadId && onOpenGrowthLeadPanel ? (
                      <button
                        type="button"
                        onClick={() => onOpenGrowthLeadPanel(growthLeadId, 'details')}
                        className="rounded-md border border-border bg-card px-2.5 py-1 text-xs font-medium text-foreground transition-colors hover:bg-secondary/70"
                      >
                        Open Full Lead Pane
                      </button>
                    ) : null}
                    <button
                      type="button"
                      onClick={() => setIsGrowthLeadExpanded((prev) => !prev)}
                      className="rounded-md border border-border bg-card px-2.5 py-1 text-xs font-medium text-foreground transition-colors hover:bg-secondary/70"
                    >
                      {isGrowthLeadExpanded ? 'Collapse Lead' : 'Expand Lead'}
                    </button>
                  </div>
                </div>
                {isEditingDetails ? (
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    <label className="space-y-1">
                      <span className="text-xs text-muted-foreground">Company</span>
                      <input
                        type="text"
                        aria-label="Company"
                        value={detailForm.leadCompany}
                        onChange={(event) => handleDetailsFieldChange('leadCompany', event.target.value)}
                        disabled={isSavingDetails || !detailsFieldCapabilities.leadCompany.editable}
                        title={detailsFieldCapabilities.leadCompany.reason}
                        className={cn(
                          "w-full rounded-md border border-border bg-card px-3 py-2 text-sm text-foreground outline-none",
                          (isSavingDetails || !detailsFieldCapabilities.leadCompany.editable) && "opacity-70 cursor-not-allowed"
                        )}
                      />
                    </label>
                    <label className="space-y-1">
                      <span className="text-xs text-muted-foreground">Title</span>
                      <input
                        type="text"
                        aria-label="Lead Title"
                        value={detailForm.leadTitle}
                        onChange={(event) => handleDetailsFieldChange('leadTitle', event.target.value)}
                        disabled={isSavingDetails || !detailsFieldCapabilities.leadTitle.editable}
                        title={detailsFieldCapabilities.leadTitle.reason}
                        className={cn(
                          "w-full rounded-md border border-border bg-card px-3 py-2 text-sm text-foreground outline-none",
                          (isSavingDetails || !detailsFieldCapabilities.leadTitle.editable) && "opacity-70 cursor-not-allowed"
                        )}
                      />
                    </label>
                    <label className="space-y-1">
                      <span className="text-xs text-muted-foreground">Email</span>
                      <input
                        type="email"
                        aria-label="Lead Email"
                        value={detailForm.leadEmail}
                        onChange={(event) => handleDetailsFieldChange('leadEmail', event.target.value)}
                        disabled={isSavingDetails || !detailsFieldCapabilities.leadEmail.editable}
                        title={detailsFieldCapabilities.leadEmail.reason}
                        className={cn(
                          "w-full rounded-md border border-border bg-card px-3 py-2 text-sm text-foreground outline-none",
                          (isSavingDetails || !detailsFieldCapabilities.leadEmail.editable) && "opacity-70 cursor-not-allowed"
                        )}
                      />
                    </label>
                    <label className="space-y-1">
                      <span className="text-xs text-muted-foreground">Stage</span>
                      <select
                        aria-label="Lead Stage"
                        value={detailForm.leadStage || 'qualified'}
                        onChange={(event) => handleDetailsFieldChange('leadStage', event.target.value)}
                        disabled={isSavingDetails || !detailsFieldCapabilities.leadStage.editable}
                        title={detailsFieldCapabilities.leadStage.reason}
                        className={cn(
                          "w-full rounded-md border border-border bg-card px-3 py-2 text-sm text-foreground outline-none",
                          (isSavingDetails || !detailsFieldCapabilities.leadStage.editable) && "opacity-70 cursor-not-allowed"
                        )}
                      >
                        {GROWTH_LEAD_STAGE_OPTIONS.map((stage) => (
                          <option key={stage} value={stage}>
                            {stage.charAt(0).toUpperCase() + stage.slice(1)}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="space-y-1 sm:col-span-2">
                      <span className="text-xs text-muted-foreground">LinkedIn URL</span>
                      <input
                        type="url"
                        aria-label="Lead LinkedIn URL"
                        value={detailForm.leadLinkedinUrl}
                        onChange={(event) => handleDetailsFieldChange('leadLinkedinUrl', event.target.value)}
                        disabled={isSavingDetails || !detailsFieldCapabilities.leadLinkedinUrl.editable}
                        title={detailsFieldCapabilities.leadLinkedinUrl.reason}
                        className={cn(
                          "w-full rounded-md border border-border bg-card px-3 py-2 text-sm text-foreground outline-none",
                          (isSavingDetails || !detailsFieldCapabilities.leadLinkedinUrl.editable) && "opacity-70 cursor-not-allowed"
                        )}
                      />
                    </label>
                    <label className="space-y-1 sm:col-span-2">
                      <span className="text-xs text-muted-foreground">Notes</span>
                      <textarea
                        aria-label="Lead Notes"
                        value={detailForm.leadNotes}
                        onChange={(event) => handleDetailsFieldChange('leadNotes', event.target.value)}
                        disabled={isSavingDetails || !detailsFieldCapabilities.leadNotes.editable}
                        title={detailsFieldCapabilities.leadNotes.reason}
                        rows={4}
                        className={cn(
                          "w-full rounded-md border border-border bg-card px-3 py-2 text-sm text-foreground outline-none resize-y",
                          (isSavingDetails || !detailsFieldCapabilities.leadNotes.editable) && "opacity-70 cursor-not-allowed"
                        )}
                      />
                    </label>
                  </div>
                ) : (
                  <div className="bg-secondary/30 rounded-xl overflow-hidden">
                    <div className="flex items-center justify-between px-4 py-3">
                      <span className="text-sm text-muted-foreground">Company</span>
                      <span className="text-sm font-medium text-foreground text-right max-w-[60%] truncate">
                        {detailForm.leadCompany || '—'}
                      </span>
                    </div>
                    <div className="flex items-center justify-between px-4 py-3 border-t border-border/50">
                      <span className="text-sm text-muted-foreground">Title</span>
                      <span className="text-sm font-medium text-foreground text-right max-w-[60%] truncate">
                        {detailForm.leadTitle || '—'}
                      </span>
                    </div>
                    <div className="flex items-center justify-between px-4 py-3 border-t border-border/50">
                      <span className="text-sm text-muted-foreground">Email</span>
                      <span className="text-sm font-medium text-foreground text-right max-w-[60%] truncate">
                        {detailForm.leadEmail || '—'}
                      </span>
                    </div>
                    <div className="flex items-center justify-between px-4 py-3 border-t border-border/50">
                      <span className="text-sm text-muted-foreground">Stage</span>
                      <span className="text-sm font-medium text-foreground text-right max-w-[60%] truncate">
                        {detailForm.leadStage || '—'}
                      </span>
                    </div>
                    <div className="flex items-center justify-between px-4 py-3 border-t border-border/50">
                      <span className="text-sm text-muted-foreground">LinkedIn URL</span>
                      <span className="text-sm font-medium text-foreground text-right max-w-[60%] truncate">
                        {detailForm.leadLinkedinUrl || '—'}
                      </span>
                    </div>
                    <div className="flex items-start justify-between px-4 py-3 border-t border-border/50">
                      <span className="text-sm text-muted-foreground">Notes</span>
                      <span className="text-sm font-medium text-foreground text-right max-w-[60%] whitespace-pre-wrap">
                        {detailForm.leadNotes || '—'}
                      </span>
                    </div>
                  </div>
                )}
                {isGrowthLeadExpanded && growthLeadSourceSignalSnapshot && (
                  <div className="rounded-lg border border-border bg-card p-3 space-y-2">
                    <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">Source Signal</p>
                    <div className="flex flex-wrap items-center gap-2">
                      {growthLeadSourceSignalSnapshot.platform ? (
                        <span className="px-2 py-0.5 bg-primary/10 text-primary rounded text-xs font-medium capitalize">
                          {growthLeadSourceSignalSnapshot.platform}
                        </span>
                      ) : null}
                      {growthLeadSourceSignalSnapshot.author ? (
                        <span className="text-sm text-muted-foreground">
                          by {growthLeadSourceSignalSnapshot.author}
                        </span>
                      ) : null}
                    </div>
                    {growthLeadSourceSignalSnapshot.title ? (
                      <p className="text-sm font-medium text-foreground">{growthLeadSourceSignalSnapshot.title}</p>
                    ) : null}
                    {growthLeadSourceSignalSnapshot.content ? (
                      <p className="text-sm text-muted-foreground whitespace-pre-wrap line-clamp-4">
                        {growthLeadSourceSignalSnapshot.content}
                      </p>
                    ) : null}
                    <div className="flex flex-wrap items-center gap-2">
                      {growthLeadSourceSignalSnapshot.authorTitle ? (
                        <span className="px-2 py-0.5 bg-blue-500/10 text-blue-600 rounded text-xs">
                          {growthLeadSourceSignalSnapshot.authorTitle}
                        </span>
                      ) : null}
                      {growthLeadSourceSignalSnapshot.authorCompany ? (
                        <span className="px-2 py-0.5 bg-purple-500/10 text-purple-600 rounded text-xs">
                          {growthLeadSourceSignalSnapshot.authorCompany}
                        </span>
                      ) : null}
                    </div>
                    {growthLeadSourceSignalSnapshot.painPoints && growthLeadSourceSignalSnapshot.painPoints.length > 0 ? (
                      <div className="flex flex-wrap gap-1">
                        {growthLeadSourceSignalSnapshot.painPoints.slice(0, 4).map((point, index) => (
                          <span
                            key={`lead-signal-pain-${index}`}
                            className="px-1.5 py-0.5 bg-amber-500/10 text-amber-600 rounded text-xs"
                          >
                            {point}
                          </span>
                        ))}
                      </div>
                    ) : null}
                    <div className="flex flex-wrap items-center gap-3">
                      {growthLeadSourceSignalSnapshot.sourceUrl ? (
                        <a
                          href={growthLeadSourceSignalSnapshot.sourceUrl}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 text-xs text-primary hover:underline"
                        >
                          <Link2 className="h-3.5 w-3.5" />
                          View original post
                        </a>
                      ) : null}
                      {growthLeadSourceSignalSnapshot.authorProfileUrl ? (
                        <a
                          href={growthLeadSourceSignalSnapshot.authorProfileUrl}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 text-xs text-primary hover:underline"
                        >
                          <User className="h-3.5 w-3.5" />
                          View author profile
                        </a>
                      ) : null}
                    </div>
                  </div>
                )}
                {isGrowthLeadExpanded && growthLeadEnrichmentEntries.length > 0 && (
                  <div className="rounded-lg border border-border bg-card p-3 space-y-2">
                    <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">Enriched Data</p>
                    <div className="max-h-72 space-y-2 overflow-y-auto pr-1">
                      {growthLeadEnrichmentEntries.map(([key, value]) => (
                        <div key={key} className="rounded-md border border-border/50 bg-secondary/20 p-2">
                          <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                            {String(key).replace(/[_-]+/g, ' ')}
                          </p>
                          <pre className="mt-1 whitespace-pre-wrap break-words font-sans text-sm text-foreground">
                            {formatGrowthEnrichmentValue(value)}
                          </pre>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
                {isGrowthLeadExpanded && growthLeadId && (
                  <div className="rounded-lg border border-border bg-card p-3 space-y-2">
                    <div className="flex items-center justify-between">
                      <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">Artifacts</p>
                      <span className="text-[11px] text-muted-foreground">
                        {growthLeadArtifactsLoading
                          ? 'Loading...'
                          : `${sortedGrowthLeadArtifacts.length} item${sortedGrowthLeadArtifacts.length === 1 ? '' : 's'}`}
                      </span>
                    </div>
                    {growthLeadArtifactsError ? (
                      <p className="text-xs text-red-600">{growthLeadArtifactsError}</p>
                    ) : null}
                    {!growthLeadArtifactsLoading && !growthLeadArtifactsError && sortedGrowthLeadArtifacts.length === 0 ? (
                      <p className="text-sm text-muted-foreground">No artifacts generated for this lead yet.</p>
                    ) : null}
                    {sortedGrowthLeadArtifacts.length > 0 ? (
                      <div className="max-h-72 space-y-2 overflow-y-auto pr-1">
                        {sortedGrowthLeadArtifacts.map((artifact) => {
                          const preview = growthArtifactPreviewFromContent(artifact.content, artifact.artifact_type);
                          const createdAt = artifact.created_at
                            ? new Date(artifact.created_at).toLocaleDateString()
                            : '';
                          return (
                            <div key={artifact.id} className="rounded-md border border-border/50 bg-secondary/20 p-2">
                              <div className="flex items-start justify-between gap-2">
                                <p className="min-w-0 truncate text-sm font-medium text-foreground">
                                  {artifact.name || 'Untitled artifact'}
                                </p>
                                <span
                                  className={cn(
                                    'shrink-0 rounded-full px-2 py-0.5 text-[11px] font-medium capitalize',
                                    growthArtifactStatusTone(artifact.status)
                                  )}
                                >
                                  {formatGrowthArtifactStatusLabel(artifact.status)}
                                </span>
                              </div>
                              <p className="mt-0.5 text-xs text-muted-foreground">
                                {formatGrowthArtifactTypeLabel(artifact.artifact_type)}
                                {createdAt ? ` · ${createdAt}` : ''}
                              </p>
                              {preview ? (
                                <p className="mt-1 line-clamp-2 text-xs text-muted-foreground">{preview}</p>
                              ) : null}
                            </div>
                          );
                        })}
                      </div>
                    ) : null}
                  </div>
                )}
                {isGrowthLeadExpanded && !growthLeadId && (
                  <p className="text-xs text-muted-foreground">
                    Artifact list is unavailable because no lead ID was found on this task.
                  </p>
                )}
              </div>
            )}

            {/* Engineering Ops — structured Linear issue details */}
            {isEngineeringTask && (() => {
              const linear = (typeof extracted.linear === 'object' && extracted.linear
                ? extracted.linear
                : {}) as Record<string, any>;
              const identifier = linear.identifier || extracted.vendor || null;
              const state = linear.state || extracted.category || null;
              const priority: number | null = typeof linear.priority === 'number' ? linear.priority : null;
              const priorityLabel =
                priority === 1 ? 'Urgent' :
                priority === 2 ? 'High' :
                priority === 3 ? 'Normal' :
                priority === 4 ? 'Low' :
                priority === 0 ? 'None' : null;
              const priorityColor =
                priority === 1 ? 'text-red-600' :
                priority === 2 ? 'text-orange-500' :
                priority === 3 ? 'text-blue-500' : 'text-muted-foreground';
              const team = (linear.team as any)?.name || null;
              const project = (linear.project as any)?.name || null;
              const assignee = (linear.assignee as any)?.name || null;
              const pm = (linear.pm as any)?.name || null;
              const labels: Array<{ id?: string; name: string }> =
                Array.isArray(linear.labels) ? linear.labels : [];
              const updatedAt = linear.updated_at || extracted.date || null;
              const createdAt = linear.created_at || null;
              const description = extracted.description || null;
              const externalUrl = extracted.external_url || linear.url || null;

              const fmtDate = (iso: string | null) => {
                if (!iso) return null;
                try {
                  return new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
                } catch { return iso; }
              };

              type Row = { icon: React.ReactNode; label: string; value: React.ReactNode };
              const rows: Row[] = [];
              if (identifier) rows.push({ icon: <Tag className="w-4 h-4" />, label: 'Identifier', value: identifier });
              if (state) rows.push({ icon: <Tag className="w-4 h-4" />, label: 'State', value: state });
              if (priorityLabel) rows.push({
                icon: <AlertCircle className={cn('w-4 h-4', priorityColor)} />,
                label: 'Priority',
                value: <span className={cn('font-medium', priorityColor)}>{priorityLabel}</span>,
              });
              if (team) rows.push({ icon: <Building2 className="w-4 h-4" />, label: 'Team', value: team });
              if (project) rows.push({ icon: <Layers className="w-4 h-4" />, label: 'Project', value: project });
              if (assignee) rows.push({ icon: <User className="w-4 h-4" />, label: 'Assignee', value: assignee });
              if (pm && pm !== assignee) rows.push({ icon: <User className="w-4 h-4" />, label: 'PM / Lead', value: pm });
              if (updatedAt) rows.push({ icon: <Calendar className="w-4 h-4" />, label: 'Updated', value: fmtDate(updatedAt) });
              if (createdAt) rows.push({ icon: <Calendar className="w-4 h-4" />, label: 'Created', value: fmtDate(createdAt) });

              return (
                <div className="space-y-4">
                  <h4 className="text-sm font-medium text-muted-foreground uppercase tracking-wider">
                    Linear Issue
                  </h4>
                  <div className="bg-secondary/30 rounded-xl overflow-hidden">
                    {rows.map((row, i) => (
                      <div
                        key={row.label}
                        className={cn('flex items-center justify-between px-4 py-3', i > 0 && 'border-t border-border/50')}
                      >
                        <div className="flex items-center gap-3 text-muted-foreground">
                          {row.icon}
                          <span className="text-sm">{row.label}</span>
                        </div>
                        <span className="text-sm font-medium text-foreground text-right max-w-[55%] truncate">
                          {row.value}
                        </span>
                      </div>
                    ))}
                    {labels.length > 0 && (
                      <div className={cn('flex items-start justify-between px-4 py-3', rows.length > 0 && 'border-t border-border/50')}>
                        <div className="flex items-center gap-3 text-muted-foreground">
                          <Tag className="w-4 h-4" />
                          <span className="text-sm">Labels</span>
                        </div>
                        <div className="flex flex-wrap justify-end gap-1 max-w-[55%]">
                          {labels.map((l) => (
                            <span
                              key={l.id || l.name}
                              className="px-2 py-0.5 rounded-full bg-secondary text-xs font-medium"
                            >
                              {l.name}
                            </span>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                  {isEditingDetails && detailForm && (
                    <div className="rounded-xl border border-border bg-secondary/20 p-4">
                      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                        <label className="space-y-1">
                          <span className="text-xs text-muted-foreground">Issue</span>
                          <input
                            type="text"
                            aria-label="Issue"
                            value={detailForm.vendor}
                            onChange={(event) => handleDetailsFieldChange('vendor', event.target.value)}
                            disabled={isSavingDetails || !detailsFieldCapabilities.vendor.editable}
                            title={detailsFieldCapabilities.vendor.reason}
                            className={cn(
                              "w-full rounded-md border border-border bg-card px-3 py-2 text-sm text-foreground outline-none",
                              (isSavingDetails || !detailsFieldCapabilities.vendor.editable) && "opacity-70 cursor-not-allowed"
                            )}
                          />
                        </label>
                        <label className="space-y-1">
                          <span className="text-xs text-muted-foreground">State</span>
                          <input
                            type="text"
                            aria-label="State"
                            value={detailForm.category}
                            onChange={(event) => handleDetailsFieldChange('category', event.target.value)}
                            disabled={isSavingDetails || !detailsFieldCapabilities.category.editable}
                            title={detailsFieldCapabilities.category.reason}
                            className={cn(
                              "w-full rounded-md border border-border bg-card px-3 py-2 text-sm text-foreground outline-none",
                              (isSavingDetails || !detailsFieldCapabilities.category.editable) && "opacity-70 cursor-not-allowed"
                            )}
                          />
                        </label>
                        <label className="space-y-1 sm:col-span-2">
                          <span className="text-xs text-muted-foreground">Updated</span>
                          <input
                            type="text"
                            aria-label="Updated"
                            value={detailForm.date}
                            onChange={(event) => handleDetailsFieldChange('date', event.target.value)}
                            disabled={isSavingDetails || !detailsFieldCapabilities.date.editable}
                            title={detailsFieldCapabilities.date.reason}
                            className={cn(
                              "w-full rounded-md border border-border bg-card px-3 py-2 text-sm text-foreground outline-none",
                              (isSavingDetails || !detailsFieldCapabilities.date.editable) && "opacity-70 cursor-not-allowed"
                            )}
                          />
                        </label>
                        <label className="space-y-1 sm:col-span-2">
                          <span className="text-xs text-muted-foreground">Description</span>
                          <textarea
                            aria-label="Description"
                            value={detailForm.description}
                            onChange={(event) => handleDetailsFieldChange('description', event.target.value)}
                            disabled={isSavingDetails || !detailsFieldCapabilities.description.editable}
                            title={detailsFieldCapabilities.description.reason}
                            rows={3}
                            className={cn(
                              "w-full rounded-md border border-border bg-card px-3 py-2 text-sm text-foreground outline-none resize-y",
                              (isSavingDetails || !detailsFieldCapabilities.description.editable) && "opacity-70 cursor-not-allowed"
                            )}
                          />
                        </label>
                      </div>
                    </div>
                  )}
                  {description && !isEditingDetails && (
                    <div className="rounded-xl border border-border bg-secondary/20 p-4">
                      <p className="text-xs font-medium text-muted-foreground uppercase tracking-wider mb-2">Description</p>
                      <p className="text-sm text-foreground whitespace-pre-wrap line-clamp-8">{description}</p>
                    </div>
                  )}
                  {externalUrl && (
                    <a
                      href={String(externalUrl)}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-2 text-sm font-medium text-primary hover:underline"
                    >
                      <Link2 className="w-4 h-4" />
                      Open in Linear
                    </a>
                  )}
                </div>
              );
            })()}

            {/* Extracted Data — generic flat list for non-engineering tasks */}
            {showExtractedDataSection && (() => {
              const extractedEntries = visibleExtractedDataEntries;
              const coreFields = isGrowthTask
                ? new Set(['vendor', 'description'])
                : new Set([
                    'vendor',
                    'vendorname',
                    'contactname',
                    'suppliername',
                    'payee',
                    'category',
                    'accountcode',
                    'accountcategory',
                    'date',
                    'invoicedate',
                    'datedon',
                    'description',
                    'lineitems',
                    'lineitem',
                    'invoicenumber',
                    'invoiceid',
                    'docnumber',
                    'dueon',
                    'duedate',
                    'tax',
                    'taxamount',
                    'taxcode',
                    'taxtype',
                    'salestaxname',
                    'vatnumber',
                    'vatno',
                    'taxnumber',
                  ]);
              const nonCoreEntries = extractedEntries.filter(([key]) => {
                const normalized = normalizeExtractedKey(String(key));
                if (coreFields.has(normalized)) return false;
                if (normalized.startsWith('lineitems') || normalized.startsWith('lineitem')) return false;
                return true;
              });

              return (
                <div>
                  <h4 className="text-sm font-medium text-muted-foreground uppercase tracking-wider mb-3">
                    Extracted Data
                  </h4>
                  <div className="bg-secondary/30 rounded-xl overflow-hidden">
                    {isEditingDetails && detailForm ? (
                      <>
                        {isGrowthTask ? (
                          <>
                            <div className="flex items-center justify-between px-4 py-3">
                              <div className="flex items-center gap-3">
                                {getFieldIcon('vendor')}
                                <span className="text-sm text-muted-foreground">Source</span>
                              </div>
                              <input
                                type="text"
                                aria-label="Source"
                                value={detailForm.vendor}
                                onChange={(event) => handleDetailsFieldChange('vendor', event.target.value)}
                                disabled={isSavingDetails || !detailsFieldCapabilities.vendor.editable}
                                title={detailsFieldCapabilities.vendor.reason}
                                className={cn(
                                  "w-64 max-w-[60%] rounded-md border border-border bg-card px-2 py-1.5 text-sm text-foreground outline-none",
                                  (isSavingDetails || !detailsFieldCapabilities.vendor.editable) && "opacity-70 cursor-not-allowed"
                                )}
                              />
                            </div>
                            <div className="flex items-start justify-between px-4 py-3 border-t border-border/50">
                              <div className="flex items-center gap-3 pt-1.5">
                                {getFieldIcon('description')}
                                <span className="text-sm text-muted-foreground">
                                  {detailsWorkspace === 'growth-signal' ? 'Post Context' : 'Description'}
                                </span>
                              </div>
                              <textarea
                                aria-label={detailsWorkspace === 'growth-signal' ? 'Post Context' : 'Description'}
                                value={detailForm.description}
                                onChange={(event) => handleDetailsFieldChange('description', event.target.value)}
                                disabled={isSavingDetails || !detailsFieldCapabilities.description.editable}
                                title={detailsFieldCapabilities.description.reason}
                                rows={3}
                                className={cn(
                                  "w-64 max-w-[60%] rounded-md border border-border bg-card px-2 py-1.5 text-sm text-foreground outline-none resize-y",
                                  (isSavingDetails || !detailsFieldCapabilities.description.editable) && "opacity-70 cursor-not-allowed"
                                )}
                              />
                            </div>
                          </>
                        ) : (
                          <>
                            <div className="flex items-center justify-between px-4 py-3">
                              <div className="flex items-center gap-3">
                                {getFieldIcon('vendor')}
                                <span className="text-sm text-muted-foreground">Vendor</span>
                              </div>
                              <input
                                type="text"
                                aria-label="Vendor"
                                value={detailForm.vendor}
                                onChange={(event) => handleDetailsFieldChange('vendor', event.target.value)}
                                disabled={isSavingDetails || !detailsFieldCapabilities.vendor.editable}
                                title={detailsFieldCapabilities.vendor.reason}
                                className={cn(
                                  "w-64 max-w-[60%] rounded-md border border-border bg-card px-2 py-1.5 text-sm text-foreground outline-none",
                                  (isSavingDetails || !detailsFieldCapabilities.vendor.editable) && "opacity-70 cursor-not-allowed"
                                )}
                              />
                            </div>
                            <div className="flex items-center justify-between px-4 py-3 border-t border-border/50">
                              <div className="flex items-center gap-3">
                                {getFieldIcon('category')}
                                <span className="text-sm text-muted-foreground">Category</span>
                              </div>
                              <input
                                type="text"
                                aria-label="Category"
                                value={detailForm.category}
                                onChange={(event) => handleDetailsFieldChange('category', event.target.value)}
                                disabled={isSavingDetails || !detailsFieldCapabilities.category.editable}
                                title={detailsFieldCapabilities.category.reason}
                                className={cn(
                                  "w-64 max-w-[60%] rounded-md border border-border bg-card px-2 py-1.5 text-sm text-foreground outline-none",
                                  (isSavingDetails || !detailsFieldCapabilities.category.editable) && "opacity-70 cursor-not-allowed"
                                )}
                              />
                            </div>
                            <div className="flex items-center justify-between px-4 py-3 border-t border-border/50">
                              <div className="flex items-center gap-3">
                                {getFieldIcon('date')}
                                <span className="text-sm text-muted-foreground">Date</span>
                              </div>
                              <input
                                type="text"
                                aria-label="Date"
                                value={detailForm.date}
                                onChange={(event) => handleDetailsFieldChange('date', event.target.value)}
                                disabled={isSavingDetails || !detailsFieldCapabilities.date.editable}
                                title={detailsFieldCapabilities.date.reason}
                                className={cn(
                                  "w-64 max-w-[60%] rounded-md border border-border bg-card px-2 py-1.5 text-sm text-foreground outline-none",
                                  (isSavingDetails || !detailsFieldCapabilities.date.editable) && "opacity-70 cursor-not-allowed"
                                )}
                              />
                            </div>
                            <div className="flex items-center justify-between px-4 py-3 border-t border-border/50">
                              <div className="flex items-center gap-3">
                                {getFieldIcon('invoiceNumber')}
                                <span className="text-sm text-muted-foreground">Invoice number</span>
                              </div>
                              <input
                                type="text"
                                aria-label="Invoice number"
                                value={detailForm.invoiceNumber}
                                onChange={(event) => handleDetailsFieldChange('invoiceNumber', event.target.value)}
                                disabled={isSavingDetails || !detailsFieldCapabilities.invoiceNumber.editable}
                                title={detailsFieldCapabilities.invoiceNumber.reason}
                                className={cn(
                                  "w-64 max-w-[60%] rounded-md border border-border bg-card px-2 py-1.5 text-sm text-foreground outline-none",
                                  (isSavingDetails || !detailsFieldCapabilities.invoiceNumber.editable) && "opacity-70 cursor-not-allowed"
                                )}
                              />
                            </div>
                            <div className="flex items-center justify-between px-4 py-3 border-t border-border/50">
                              <div className="flex items-center gap-3">
                                {getFieldIcon('dueOn')}
                                <span className="text-sm text-muted-foreground">Due on</span>
                              </div>
                              <input
                                type="text"
                                aria-label="Due on"
                                value={detailForm.dueOn}
                                onChange={(event) => handleDetailsFieldChange('dueOn', event.target.value)}
                                disabled={isSavingDetails || !detailsFieldCapabilities.dueOn.editable}
                                title={detailsFieldCapabilities.dueOn.reason}
                                className={cn(
                                  "w-64 max-w-[60%] rounded-md border border-border bg-card px-2 py-1.5 text-sm text-foreground outline-none",
                                  (isSavingDetails || !detailsFieldCapabilities.dueOn.editable) && "opacity-70 cursor-not-allowed"
                                )}
                              />
                            </div>
                            <div className="flex items-center justify-between px-4 py-3 border-t border-border/50">
                              <div className="flex items-center gap-3">
                                {getFieldIcon('tax')}
                                <span className="text-sm text-muted-foreground">Tax</span>
                              </div>
                              <input
                                type="text"
                                aria-label="Tax"
                                value={detailForm.tax}
                                onChange={(event) => handleDetailsFieldChange('tax', event.target.value)}
                                disabled={isSavingDetails || !detailsFieldCapabilities.tax.editable}
                                title={detailsFieldCapabilities.tax.reason}
                                className={cn(
                                  "w-64 max-w-[60%] rounded-md border border-border bg-card px-2 py-1.5 text-sm text-foreground outline-none",
                                  (isSavingDetails || !detailsFieldCapabilities.tax.editable) && "opacity-70 cursor-not-allowed"
                                )}
                              />
                            </div>
                            <div className="flex items-center justify-between px-4 py-3 border-t border-border/50">
                              <div className="flex items-center gap-3">
                                {getFieldIcon('taxCode')}
                                <span className="text-sm text-muted-foreground">Tax code</span>
                              </div>
                              <input
                                type="text"
                                aria-label="Tax code"
                                value={detailForm.taxCode}
                                onChange={(event) => handleDetailsFieldChange('taxCode', event.target.value)}
                                disabled={isSavingDetails || !detailsFieldCapabilities.taxCode.editable}
                                title={detailsFieldCapabilities.taxCode.reason}
                                className={cn(
                                  "w-64 max-w-[60%] rounded-md border border-border bg-card px-2 py-1.5 text-sm text-foreground outline-none",
                                  (isSavingDetails || !detailsFieldCapabilities.taxCode.editable) && "opacity-70 cursor-not-allowed"
                                )}
                              />
                            </div>
                            <div className="flex items-center justify-between px-4 py-3 border-t border-border/50">
                              <div className="flex items-center gap-3">
                                {getFieldIcon('vatNumber')}
                                <span className="text-sm text-muted-foreground">VAT number</span>
                              </div>
                              <input
                                type="text"
                                aria-label="VAT number"
                                value={detailForm.vatNumber}
                                onChange={(event) => handleDetailsFieldChange('vatNumber', event.target.value)}
                                disabled={isSavingDetails || !detailsFieldCapabilities.vatNumber.editable}
                                title={detailsFieldCapabilities.vatNumber.reason}
                                className={cn(
                                  "w-64 max-w-[60%] rounded-md border border-border bg-card px-2 py-1.5 text-sm text-foreground outline-none",
                                  (isSavingDetails || !detailsFieldCapabilities.vatNumber.editable) && "opacity-70 cursor-not-allowed"
                                )}
                              />
                            </div>
                            <div className="flex items-start justify-between px-4 py-3 border-t border-border/50">
                              <div className="flex items-center gap-3 pt-1.5">
                                {getFieldIcon('description')}
                                <span className="text-sm text-muted-foreground">Description</span>
                              </div>
                              <textarea
                                aria-label="Description"
                                value={detailForm.description}
                                onChange={(event) => handleDetailsFieldChange('description', event.target.value)}
                                disabled={isSavingDetails || !detailsFieldCapabilities.description.editable}
                                title={detailsFieldCapabilities.description.reason}
                                rows={3}
                                className={cn(
                                  "w-64 max-w-[60%] rounded-md border border-border bg-card px-2 py-1.5 text-sm text-foreground outline-none resize-y",
                                  (isSavingDetails || !detailsFieldCapabilities.description.editable) && "opacity-70 cursor-not-allowed"
                                )}
                              />
                            </div>
                          </>
                        )}
                      </>
                    ) : null}
                    {(isEditingDetails ? nonCoreEntries : extractedEntries).map(([key, value], index) => {
                      const categoryDisplayName = resolveCategoryDisplayName({
                        key,
                        value,
                        extracted,
                        invoiceDetailCandidates: extractedInvoiceDetailCandidates,
                        accountNameLookup,
                      });
                      const displayValue = extractedFieldDisplayValue(key, value, { categoryDisplayName });
                      return (
                        <div
                          key={key}
                          className={cn(
                            "flex items-center justify-between px-4 py-3",
                            (isEditingDetails || index > 0) && "border-t border-border/50"
                          )}
                        >
                          <div className="flex items-center gap-3">
                            {getFieldIcon(key)}
                            <span className="text-sm text-muted-foreground">{extractedFieldLabel(key)}</span>
                          </div>
                          <span
                            className={cn(
                              "text-sm font-medium text-foreground text-right max-w-[60%] truncate",
                              typeof value === 'object' && value !== null && "font-mono text-xs"
                            )}
                            title={(() => {
                              try {
                                return typeof value === 'object' ? JSON.stringify(value, null, 2) : displayValue;
                              } catch {
                                return displayValue;
                              }
                            })()}
                          >
                            {displayValue}
                          </span>
                        </div>
                      );
                    })}
                  </div>
                </div>
              );
            })()}

            {/* Attachments */}
            {!isEngineeringTask && (attachmentRefs.length > 0 || !!doccliJobId) && (
              <div>
                <h4 className="text-sm font-medium text-muted-foreground uppercase tracking-wider mb-3">
                  Attachments
                </h4>
                <div className="space-y-3">
                  {attachmentsLoading && (
                    <div className="rounded-xl border border-border bg-secondary/20 px-4 py-4 flex items-center gap-2 text-sm text-muted-foreground">
                      <div className="animate-spin rounded-full h-4 w-4 border-b-2 border-primary" />
                      Loading attachments...
                    </div>
                  )}

                  {!attachmentsLoading && attachmentsError && (
                    <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
                      {attachmentsError}
                    </div>
                  )}

                  {!attachmentsLoading &&
                    !attachmentsError &&
                    attachments.map((doc) => {
                      const image = isImageAttachment(doc);
                      const pdf = isPdfAttachment(doc);
                      const canExpand = image || pdf;
                      const pdfPreviewUrl = pdf ? String(pdfPreviewUrls[doc.document_id] || '') : '';
                      return (
                        <div
                          key={doc.document_id}
                          className="rounded-xl border border-border bg-card p-3 space-y-3"
                        >
                          <div className="flex items-center justify-between gap-3">
                            <div className="min-w-0 flex items-center gap-2">
                              {image ? (
                                <ImageIcon className="h-4 w-4 text-muted-foreground" />
                              ) : (
                                <FileText className="h-4 w-4 text-muted-foreground" />
                              )}
                              <div className="min-w-0">
                                <p className="text-sm font-semibold text-foreground truncate">
                                  {attachmentDisplayName(doc)}
                                </p>
                                <p className="text-xs text-muted-foreground truncate">
                                  {doc.content_type || doc.document_kind || 'document'}
                                </p>
                              </div>
                            </div>
                            {canExpand && (
                              <div className="flex items-center gap-1">
                                <button
                                  type="button"
                                  onClick={() => setExpandedAttachmentId(doc.document_id)}
                                  aria-label="Expand attachment preview"
                                  title="Expand"
                                  className="inline-flex items-center justify-center rounded-md border border-border bg-secondary/40 p-1.5 text-foreground hover:bg-secondary/70"
                                >
                                  <Maximize2 className="h-3.5 w-3.5" />
                                </button>
                              </div>
                            )}
                          </div>

                          {image && (
                            <a href={doc.access_url} target="_blank" rel="noreferrer" className="block">
                              <img
                                src={doc.access_url}
                                alt={attachmentDisplayName(doc)}
                                className="w-full max-h-72 object-contain rounded-md border border-border bg-secondary/20"
                                loading="lazy"
                              />
                            </a>
                          )}

                          {!image && pdf && (
                            pdfPreviewUrl ? (
                              <object
                                data={pdfPreviewUrl}
                                type="application/pdf"
                                className="w-full h-64 rounded-md border border-border bg-secondary/20"
                              >
                                <a
                                  href={pdfPreviewUrl}
                                  target="_blank"
                                  rel="noreferrer"
                                  className="text-sm text-primary underline"
                                >
                                  Open PDF
                                </a>
                              </object>
                            ) : (
                              <div className="w-full h-64 rounded-md border border-border bg-secondary/20 flex items-center justify-center text-xs text-muted-foreground">
                                Preparing preview...
                              </div>
                            )
                          )}
                        </div>
                      );
                    })}
                </div>
              </div>
            )}

            {/* Execution Timeline - For research and bookkeeping workers */}
            {showExecutionFlowSection ? (
              <div className="space-y-3">
                <button
                  type="button"
                  onClick={() => setExecutionFlowCollapsed(prev => !prev)}
                  className="w-full flex items-center justify-between"
                >
                  <div className="flex items-center gap-2">
                    <h4 className="text-sm font-medium text-muted-foreground uppercase tracking-wider">
                      Execution Flow
                    </h4>
                    <span className="px-2 py-0.5 rounded-md bg-indigo-100 text-indigo-700 text-[11px] font-semibold">
                      {executionFlowWorkerLabel}
                    </span>
                  </div>
                  {executionFlowCollapsed ? (
                    <ChevronRight className="w-4 h-4 text-muted-foreground" />
                  ) : (
                    <ChevronDown className="w-4 h-4 text-muted-foreground" />
                  )}
                </button>
                {timelineSourceLabel && (
                  <div className="text-[11px] text-muted-foreground -mt-2">
                    {timelineSourceLabel}
                  </div>
                )}

                {!executionFlowCollapsed && (
                  <>
                    {loadingExecution ? (
                      <div className="flex items-center justify-center py-8">
                        <div className="animate-spin rounded-full h-6 w-6 border-b-2 border-primary"></div>
                      </div>
                    ) : (
                      <>
                        {showAuditFallbackBadge && (
                          <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-700">
                            Retro video unavailable, showing timeline.
                            {executionDetail?.audit_fallback_reason ? ` (${executionDetail.audit_fallback_reason})` : ''}
                          </div>
                        )}

                        {isWaitingForFirstStep && (
                          <div className="rounded-lg border border-blue-200 bg-blue-50 px-3 py-2 text-xs text-blue-700">
                            Research started. First execution step will appear once browser actions are persisted.
                          </div>
                        )}

                        {workerFlowSections.length > 0 ? (
                          <div className="space-y-3">
                            {workerFlowSections.map((section, sectionIndex) => {
                              const sectionSteps = section.flow_steps || [];
                              const sectionVideos = (section.videos || []).filter((video) => video.available && !!video.url);
                              const sectionSourceLabel = sourceLabelForWorker(
                                section.worker_label || executionFlowWorkerLabel,
                                section.source
                              );
                              return (
                                <div key={`${section.worker}-${sectionIndex}`} className="space-y-2 rounded-lg border border-border bg-secondary/20 p-3">
                                  <div className="flex items-center justify-between gap-2">
                                    <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                                      {section.worker_label || section.worker.replace(/_/g, ' ')}
                                    </p>
                                    {sectionSourceLabel && (
                                      <span className="text-[10px] text-muted-foreground">{sectionSourceLabel}</span>
                                    )}
                                  </div>

                                  {showVideoFirstAudit && sectionVideos.length > 0 && (
                                    <div className="space-y-2">
                                      <div className="flex items-center justify-between">
                                        <p className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                                          Retro Audit Videos
                                        </p>
                                        <span className="text-[11px] text-muted-foreground">
                                          Preferred mode: {auditModePreference.replace('_', ' ')}
                                        </span>
                                      </div>
                                      <div className="space-y-2">
                                        {sectionVideos.map((video, index) => (
                                          <a
                                            key={`${video.stage}-${index}`}
                                            href={video.url || '#'}
                                            target="_blank"
                                            rel="noreferrer"
                                            className="flex items-center justify-between rounded-md border border-border bg-card px-3 py-2 text-xs hover:bg-secondary/40"
                                          >
                                            <div className="min-w-0">
                                              <p className="font-medium text-foreground truncate">
                                                {video.worker.replace(/_/g, ' ')} · {video.stage.replace(/_/g, ' ')}
                                              </p>
                                              {typeof video.duration_seconds === 'number' && (
                                                <p className="text-[11px] text-muted-foreground">
                                                  {Math.floor(video.duration_seconds / 60)}:
                                                  {Math.floor(video.duration_seconds % 60).toString().padStart(2, '0')}
                                                </p>
                                              )}
                                            </div>
                                            <ChevronRight className="h-4 w-4 text-muted-foreground" />
                                          </a>
                                        ))}
                                      </div>
                                    </div>
                                  )}

                                  {sectionSteps.length > 0 && (
                                    <div className="space-y-2 max-h-80 overflow-y-auto">
                                      {sectionSteps.map((step, index) => (
                                        <div
                                          key={`${section.worker}-${step.step_number}-${index}-flow`}
                                          className={cn(
                                            "flex gap-3 p-2 rounded-lg text-xs border",
                                            step.outcome === 'error'
                                              ? "bg-red-50 border-red-200"
                                              : step.outcome === 'start'
                                                ? "bg-blue-50 border-blue-200"
                                                : "bg-secondary/30 border-border"
                                          )}
                                        >
                                          <div className="flex-shrink-0 w-5 h-5 rounded-full bg-card border border-border flex items-center justify-center text-[10px]">
                                            {step.step_number}
                                          </div>
                                          <div className="flex-1 min-w-0">
                                            <p className="font-medium text-foreground truncate">{step.label}</p>
                                            <p className="text-[10px] text-muted-foreground">{step.task}</p>
                                          </div>
                                          {step.timestamp && (
                                            <span className="text-[10px] text-muted-foreground flex-shrink-0">
                                              {new Date(step.timestamp).toLocaleTimeString()}
                                            </span>
                                          )}
                                        </div>
                                      ))}
                                    </div>
                                  )}
                                </div>
                              );
                            })}
                          </div>
                        ) : (
                          <>
                            {showVideoFirstAudit && (
                              <div className="space-y-2 rounded-lg border border-border bg-secondary/30 p-3">
                                <div className="flex items-center justify-between">
                                  <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                                    Retro Audit Videos
                                  </p>
                                  <span className="text-[11px] text-muted-foreground">
                                    Preferred mode: {auditModePreference.replace('_', ' ')}
                                  </span>
                                </div>
                                <div className="space-y-2">
                                  {auditVideos.map((video, index) => (
                                    <a
                                      key={`${video.stage}-${index}`}
                                      href={video.url || '#'}
                                      target="_blank"
                                      rel="noreferrer"
                                      className="flex items-center justify-between rounded-md border border-border bg-card px-3 py-2 text-xs hover:bg-secondary/40"
                                    >
                                      <div className="min-w-0">
                                        <p className="font-medium text-foreground truncate">
                                          {video.worker.replace('_', ' ')} · {video.stage.replace('_', ' ')}
                                        </p>
                                        {typeof video.duration_seconds === 'number' && (
                                          <p className="text-[11px] text-muted-foreground">
                                            {Math.floor(video.duration_seconds / 60)}:
                                            {Math.floor(video.duration_seconds % 60).toString().padStart(2, '0')}
                                          </p>
                                        )}
                                      </div>
                                      <ChevronRight className="h-4 w-4 text-muted-foreground" />
                                    </a>
                                  ))}
                                </div>
                              </div>
                            )}

                            {/* Agent action steps (primary timeline view) */}
                            {executionDetail?.flow_steps && executionDetail.flow_steps.length > 0 && (
                              <div className="space-y-2 max-h-80 overflow-y-auto">
                                {executionDetail.flow_steps.map((step, index) => (
                                  <div
                                    key={`${step.step_number}-${index}-flow`}
                                    className={cn(
                                      "flex gap-3 p-2 rounded-lg text-xs border",
                                      step.outcome === 'error'
                                        ? "bg-red-50 border-red-200"
                                        : step.outcome === 'start'
                                          ? "bg-blue-50 border-blue-200"
                                          : "bg-secondary/30 border-border"
                                    )}
                                  >
                                    <div className="flex-shrink-0 w-5 h-5 rounded-full bg-card border border-border flex items-center justify-center text-[10px]">
                                      {step.step_number}
                                    </div>
                                    <div className="flex-1 min-w-0">
                                      <p className="font-medium text-foreground truncate">{step.label}</p>
                                      <p className="text-[10px] text-muted-foreground">{step.task}</p>
                                    </div>
                                    {step.timestamp && (
                                      <span className="text-[10px] text-muted-foreground flex-shrink-0">
                                        {new Date(step.timestamp).toLocaleTimeString()}
                                      </span>
                                    )}
                                  </div>
                                ))}
                              </div>
                            )}
                          </>
                        )}

                        {/* Business milestones (secondary summary timeline) */}
                        {executionDetail?.customer_flow_steps && executionDetail.customer_flow_steps.length > 0 && (
                          <div className="space-y-2 rounded-lg border border-border bg-secondary/20 p-2">
                            <p className="px-1 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">
                              Business Milestones
                            </p>
                            <div className="space-y-2 max-h-64 overflow-y-auto">
                              {executionDetail.customer_flow_steps.map((step, index) => (
                                <div
                                  key={`${step.step_number}-${index}-customer`}
                                  className={cn(
                                    "flex gap-3 p-2 rounded-lg text-xs border",
                                    step.outcome === 'error'
                                      ? "bg-red-50 border-red-200"
                                      : step.outcome === 'start'
                                        ? "bg-blue-50 border-blue-200"
                                        : "bg-secondary/30 border-border"
                                  )}
                                >
                                  <div className="flex-shrink-0 w-5 h-5 rounded-full bg-card border border-border flex items-center justify-center text-[10px]">
                                    {step.step_number}
                                  </div>
                                  <div className="flex-1 min-w-0">
                                    <p className="font-medium text-foreground truncate">{step.label}</p>
                                    {step.details && typeof step.details.summary === 'string' && (
                                      <p className="text-[10px] text-muted-foreground truncate">{step.details.summary}</p>
                                    )}
                                  </div>
                                  {step.timestamp && (
                                    <span className="text-[10px] text-muted-foreground flex-shrink-0">
                                      {new Date(step.timestamp).toLocaleTimeString()}
                                    </span>
                                  )}
                                </div>
                              ))}
                            </div>
                          </div>
                        )}

                        {/* Visual Flow Diagram for Bookkeeping - uses execution_timeline (bookkeeper steps) */}
                        {task.type === 'bookkeeping' && executionDetail?.execution_timeline && executionDetail.execution_timeline.length > 0 && (
                          <BookkeeperFlowDiagram
                            phase={task.status === 'booked' || isBookkeeperFinalized ? 'complete' : executionDetail.execution_timeline.length > 7 ? 'reconciliation' : 'login'}
                            stepResults={executionDetail.execution_timeline.reduce((acc: any, step: any) => ({
                              ...acc,
                              [step.step_number]: { success: step.success, duration_ms: step.duration_ms, error: step.error }
                            }), {})}
                          />
                        )}

                        {/* Detailed Timeline List - uses execution_timeline (bookkeeper steps) */}
                        {executionDetail?.execution_timeline && executionDetail.execution_timeline.length > 0 && (
                          <ExecutionTimeline
                            timeline={executionDetail.execution_timeline as any}
                            className="mt-4"
                          />
                        )}

                        {/* Browser Events Timeline - for browser execution history */}
                        {executionDetail?.timeline && executionDetail.timeline.length > 0 && !executionDetail?.execution_timeline?.length && !(executionDetail?.customer_flow_steps && executionDetail.customer_flow_steps.length > 0) && !(executionDetail?.flow_steps && executionDetail.flow_steps.length > 0) && (
                          <div className="space-y-2 max-h-80 overflow-y-auto">
                            {executionDetail.timeline.map((event, index) => (
                              <div
                                key={index}
                                className={cn(
                                  "flex gap-3 p-2 rounded-lg text-xs",
                                  event.type === 'complete'
                                    ? "bg-green-50 border border-green-200"
                                    : event.type === 'error'
                                      ? "bg-red-50 border border-red-200"
                                      : event.type === 'start'
                                        ? "bg-blue-50 border border-blue-200"
                                        : "bg-secondary/30 border border-border"
                                )}
                              >
                                <div className="flex-shrink-0 w-5 h-5 rounded-full bg-card border border-border flex items-center justify-center text-[10px]">
                                  {event.type === 'navigate' ? '🧭' : event.type === 'click' ? '👆' : event.type === 'fill' ? '⌨️' : event.type === 'get_dom' ? '📄' : event.type === 'done' ? '✅' : '•'}
                                </div>
                                <div className="flex-1 min-w-0">
                                  <p className="font-medium text-foreground truncate">{event.description}</p>
                                  {event.url && (
                                    <p className="text-[10px] text-blue-500 truncate">{event.url}</p>
                                  )}
                                </div>
                                {event.timestamp && (
                                  <span className="text-[10px] text-muted-foreground flex-shrink-0">
                                    {new Date(event.timestamp).toLocaleTimeString()}
                                  </span>
                                )}
                              </div>
                            ))}
                          </div>
                        )}
                      </>
                    )}
                  </>
                )}
              </div>
            ) : null}

            {/* Session Replay Button - Legacy video recording */}
            {task.sessionRecordingUrl && (
              <button
                onClick={() => setShowVideoReplay(true)}
                className="w-full flex items-center justify-between px-4 py-3 bg-gradient-to-r from-primary/10 to-accent/10 rounded-xl border border-primary/20 hover:border-primary/40 transition-colors group"
              >
                <div className="flex items-center gap-3">
                  <div className="p-2 bg-primary/10 rounded-lg">
                    <Video className="w-5 h-5 text-primary" />
                  </div>
                  <div className="text-left">
                    <p className="font-medium text-foreground">View Session Recording</p>
                    <p className="text-xs text-muted-foreground">
                      {task.sessionRecordingDuration
                        ? `${Math.floor(task.sessionRecordingDuration / 60)}:${Math.floor(task.sessionRecordingDuration % 60).toString().padStart(2, '0')} recording`
                        : 'Watch the browser agent in action'}
                    </p>
                  </div>
                </div>
                <ChevronRight className="w-5 h-5 text-muted-foreground group-hover:text-foreground transition-colors" />
              </button>
            )}

            {/* Video Replay Modal - Legacy */}
            {showVideoReplay && task.sessionRecordingUrl && (
              <VideoReplayViewer
                videoUrl={task.sessionRecordingUrl}
                duration={task.sessionRecordingDuration}
                taskSummary={task.summary}
                onClose={() => setShowVideoReplay(false)}
              />
            )}

            {/* Action Buttons - for changing task status */}
            {variant !== 'screen' && onStatusChange && !isBookkeeperFinalized && task.status !== 'pending' && task.status !== 'leased' && task.status !== 'failed' && (
              <div className="space-y-3">
                <h4 className="text-sm font-medium text-muted-foreground uppercase tracking-wider">
                  Actions
                </h4>
                <div className="flex gap-2">
                  {task.status !== 'approved' && (
                    <button
                      onClick={() => onStatusChange(task.id, 'approved')}
                      disabled={isSavingDetails}
                      className={cn(
                        "flex-1 flex items-center justify-center gap-2 px-4 py-3 bg-green-100 hover:bg-green-200 text-green-700 rounded-xl font-medium transition-colors",
                        isSavingDetails && "opacity-60 cursor-not-allowed hover:bg-green-100"
                      )}
                    >
                      <Check className="w-5 h-5" />
                      Approve
                    </button>
                  )}
                  {task.status !== 'rejected' && (
                    <button
                      onClick={() => onStatusChange(task.id, 'rejected')}
                      disabled={isSavingDetails}
                      className={cn(
                        "flex-1 flex items-center justify-center gap-2 px-4 py-3 bg-red-100 hover:bg-red-200 text-red-700 rounded-xl font-medium transition-colors",
                        isSavingDetails && "opacity-60 cursor-not-allowed hover:bg-red-100"
                      )}
                    >
                      <X className="w-5 h-5" />
                      Reject
                    </button>
                  )}
                </div>
                <button
                  onClick={() => onStatusChange(task.id, 'pending')}
                  disabled={isSavingDetails}
                  className={cn(
                    "w-full flex items-center justify-center gap-2 px-4 py-2 bg-secondary hover:bg-secondary/80 text-foreground rounded-lg text-sm font-medium transition-colors",
                    isSavingDetails && "opacity-60 cursor-not-allowed hover:bg-secondary"
                  )}
                >
                  <RotateCcw className="w-4 h-4" />
                  Re-queue for Review
                </button>
              </div>
            )}

            {/* Pending task actions */}
            {variant !== 'screen' && onStatusChange && !isBookkeeperFinalized && task.status === 'pending' && (
              <div className="space-y-3">
                <h4 className="text-sm font-medium text-muted-foreground uppercase tracking-wider">
                  Quick Actions
                </h4>
                <div className="flex gap-2">
                  <button
                    onClick={() => onStatusChange(task.id, 'approved')}
                    disabled={isSavingDetails}
                    className={cn(
                      "flex-1 flex items-center justify-center gap-2 px-4 py-3 bg-green-500 hover:bg-green-600 text-white rounded-xl font-medium transition-colors",
                      isSavingDetails && "opacity-60 cursor-not-allowed hover:bg-green-500"
                    )}
                  >
                    <Check className="w-5 h-5" />
                    Approve
                  </button>
                  <button
                    onClick={() => onStatusChange(task.id, 'rejected')}
                    disabled={isSavingDetails}
                    className={cn(
                      "flex-1 flex items-center justify-center gap-2 px-4 py-3 bg-red-500 hover:bg-red-600 text-white rounded-xl font-medium transition-colors",
                      isSavingDetails && "opacity-60 cursor-not-allowed hover:bg-red-500"
                    )}
                  >
                    <X className="w-5 h-5" />
                    Reject
                  </button>
                </div>
              </div>
            )}

            {expandedAttachment && createPortal(
              <div className="fixed inset-0 z-[1188] grid place-items-center p-2 sm:p-4" role="dialog" aria-modal="true">
                <button
                  type="button"
                  aria-label="Close attachment preview"
                  className="absolute inset-0 bg-black/40 backdrop-blur-sm"
                  onClick={() => setExpandedAttachmentId(null)}
                />
                <div className="relative z-10 flex h-[calc(100dvh-1rem)] w-full max-w-[72rem] flex-col overflow-hidden rounded-xl border border-border bg-card shadow-lg sm:h-[min(90dvh,52rem)] sm:rounded-2xl">
                  <div className="flex items-center justify-between gap-2 border-b border-border px-3 py-2 sm:px-4 sm:py-3">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-semibold text-foreground">
                        {attachmentDisplayName(expandedAttachment)}
                      </p>
                      <p className="truncate text-xs text-muted-foreground">
                        {expandedAttachment.content_type || expandedAttachment.document_kind || 'document'}
                      </p>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => setExpandedAttachmentId(null)}
                        className="inline-flex items-center rounded-md border border-border bg-secondary/40 p-1.5 text-foreground hover:bg-secondary/70"
                        aria-label="Close preview"
                      >
                        <X className="h-4 w-4" />
                      </button>
                    </div>
                  </div>

                  <div className="flex-1 bg-secondary/10">
                    {expandedAttachmentIsImage ? (
                      <img
                        src={expandedAttachmentUrl}
                        alt={attachmentDisplayName(expandedAttachment)}
                        className="h-full w-full object-contain"
                      />
                    ) : expandedAttachmentIsPdf ? (
                      expandedAttachmentUrl ? (
                        <object
                          data={expandedAttachmentUrl}
                          type="application/pdf"
                          className="h-full w-full"
                        >
                          <a
                            href={expandedAttachmentUrl}
                            target="_blank"
                            rel="noreferrer"
                            className="text-sm text-primary underline"
                          >
                            Open PDF
                          </a>
                        </object>
                      ) : (
                        <div className="h-full w-full flex items-center justify-center text-sm text-muted-foreground">
                          Preparing preview...
                        </div>
                      )
                    ) : (
                      <iframe
                        src={expandedAttachmentUrl}
                        className="h-full w-full"
                        title={attachmentDisplayName(expandedAttachment)}
                      />
                    )}
                  </div>
                </div>
              </div>,
              document.body
            )}
          </div>

          <ManagedAuthPopover
            isOpen={managedAuthOpen}
            viewerUrl={managedAuthUrl}
            onClose={() => setManagedAuthOpen(false)}
            title="Stimulir Managed Auth"
          />
        </motion.div>
      )}
    </AnimatePresence>
    {activeProfile?.id && (
      <EvidencePathDrawer
        isOpen={showEvidenceDrawer}
        onClose={() => setShowEvidenceDrawer(false)}
        businessProfileId={activeProfile.id}
        entityId={task?.id}
        entityType={task?.type}
      />
    )}
    </>
  );
}

function getTypeColor(type: Task['type']) {
  switch (type) {
    case 'invoice': return 'bg-blue-100 text-blue-700';
    case 'expense': return 'bg-purple-100 text-purple-700';
    case 'reconciliation': return 'bg-orange-100 text-orange-700';
    default: return 'bg-gray-100 text-gray-700';
  }
}

function getStatusColor(status: string) {
  switch (status) {
    case 'pending': return 'bg-yellow-100 text-yellow-800';
    case 'approved': return 'bg-green-100 text-green-800';
    case 'rejected': return 'bg-red-100 text-red-800';
    case 'needs_context': return 'bg-blue-100 text-blue-800';
    case 'leased': return 'bg-indigo-100 text-indigo-700';
    case 'failed': return 'bg-rose-100 text-rose-700';
    case 'completed': return 'bg-emerald-100 text-emerald-700';
    default: return 'bg-gray-100 text-gray-800';
  }
}

function formatDate(dateString: string) {
  return new Date(dateString).toLocaleDateString('en-GB', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit'
  });
}

function getFieldIcon(key: string) {
  const iconMap: Record<string, React.ReactNode> = {
    vendor: <Building2 className="w-4 h-4 text-muted-foreground" />,
    category: <Tag className="w-4 h-4 text-muted-foreground" />,
    date: <Calendar className="w-4 h-4 text-muted-foreground" />,
    invoicenumber: <FileText className="w-4 h-4 text-muted-foreground" />,
    dueon: <Calendar className="w-4 h-4 text-muted-foreground" />,
    tax: <Tag className="w-4 h-4 text-muted-foreground" />,
    taxcode: <Tag className="w-4 h-4 text-muted-foreground" />,
    vatnumber: <Tag className="w-4 h-4 text-muted-foreground" />,
    description: <FileText className="w-4 h-4 text-muted-foreground" />,
    user: <User className="w-4 h-4 text-muted-foreground" />,
    link: <Link2 className="w-4 h-4 text-muted-foreground" />,
  };
  return iconMap[key.toLowerCase()] || <FileText className="w-4 h-4 text-muted-foreground" />;
}
