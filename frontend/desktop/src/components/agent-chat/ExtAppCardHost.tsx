import { useEffect, useMemo, useRef, useState, type ChangeEvent } from 'react';
import {
  BarChart3,
  Building2,
  Check,
  CheckCircle2,
  CheckSquare,
  Cloud,
  Cpu,
  Eye,
  ExternalLink,
  FileEdit,
  FileText,
  KeyRound,
  Layers,
  Link2,
  ChevronDown,
  ChevronRight,
  LineChart as LineChartIcon,
  Loader2,
  Radar,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Table2,
  Workflow,
  X,
} from 'lucide-react';
import { AnimatePresence, motion } from 'framer-motion';
import { useNavigate } from 'react-router-dom';
import {
  capabilitiesApi,
  mergeRuntimeExtAppCards,
  toRuntimeExtAppCards,
  type CapabilityExecuteResponse,
  type ExtAppAction,
  type ExtAppFieldDefinition,
  type ExtAppSection,
  type RuntimeExtAppCard,
} from '@/lib/api/capabilities';
import type { ParsedArtifactPayload } from '@/lib/types/artifacts';
import { useChoreoPlan } from '@/lib/hooks/useChoreoPlan';
import { storeReturnTo } from '@/lib/navigation/continuity';
import { useToast } from '@/components/ui/toaster';
import { cn } from '@/lib/utils';
import { getProviderIcon } from '@/lib/types/integration';
import {
  OAUTH_EVENT_KEY,
  isFreshOAuthEvent,
  markOAuthEventHandled,
  readLatestOAuthEvent,
  readLastHandledOAuthEventId,
  readOAuthEvent,
  type OAuthEventPayload,
} from '@/lib/integrations/oauth-events';
import { CAPABILITY_REFRESH_EVENT } from '@/lib/business-context';
import {
  AccessKeysTable,
  AccessKeyRevealOnce,
  ApiKeyCreateForm,
  BYOKGrid,
  BYOKAddForm,
  DeploymentModesOverview,
  UsageChart,
  UsageTable,
  type AccessKeysTableProps,
  type AccessKeyRevealOnceProps,
  type ApiKeyCreateFormProps,
  type ApiKeyMintedMarker,
  type BYOKGridProps,
  type BYOKAddFormProps,
  type BYOKStoredMarker,
  type UsageChartProps,
  type UsageTableProps,
} from '@/components/ext-apps/engineering-compute';

function readPersistedMinted(payload: Record<string, unknown> | undefined | null): ApiKeyMintedMarker | undefined {
  if (!payload || typeof payload !== 'object') return undefined;
  const draftValues = (payload as Record<string, unknown>).draftValues;
  if (!draftValues || typeof draftValues !== 'object') return undefined;
  const minted = (draftValues as Record<string, unknown>).minted;
  if (!minted || typeof minted !== 'object') return undefined;
  const m = minted as Record<string, unknown>;
  // Defensive validation — only accept the marker if it has the required
  // shape. Anything else falls back to the form view.
  if (typeof m.id !== 'string' || typeof m.name !== 'string' || typeof m.prefix !== 'string') {
    return undefined;
  }
  const env = m.env;
  if (env !== 'prod' && env !== 'staging' && env !== 'dev') return undefined;
  return {
    id: m.id,
    name: m.name,
    env,
    prefix: m.prefix,
    created_at: typeof m.created_at === 'string' ? m.created_at : '',
  };
}

function readPersistedStored(payload: Record<string, unknown> | undefined | null): BYOKStoredMarker | undefined {
  if (!payload || typeof payload !== 'object') return undefined;
  const draftValues = (payload as Record<string, unknown>).draftValues;
  if (!draftValues || typeof draftValues !== 'object') return undefined;
  const stored = (draftValues as Record<string, unknown>).stored;
  if (!stored || typeof stored !== 'object') return undefined;
  const s = stored as Record<string, unknown>;
  if (
    typeof s.id !== 'string' ||
    typeof s.provider !== 'string' ||
    typeof s.label !== 'string' ||
    typeof s.status !== 'string'
  ) {
    return undefined;
  }
  return {
    id: s.id,
    provider: s.provider,
    label: s.label,
    status: s.status,
    created_at: typeof s.created_at === 'string' ? s.created_at : '',
  };
}

function runtimeCardKey(card: RuntimeExtAppCard): string {
  return `${card.invocationId}:${card.cardId}`;
}

function mergeLocalCardsWithIncoming(current: RuntimeExtAppCard[], incoming: RuntimeExtAppCard[]): RuntimeExtAppCard[] {
  const merged = new Map<string, RuntimeExtAppCard>();
  for (const card of current) merged.set(runtimeCardKey(card), card);
  for (const card of incoming) {
    const key = runtimeCardKey(card);
    const existing = merged.get(key);
    if (existing && isTerminalStatus(existing.status) && !isTerminalStatus(card.status)) continue;
    merged.set(key, card);
  }
  return Array.from(merged.values());
}

function statusBadgeClass(status: RuntimeExtAppCard['status']): string {
  if (status === 'complete') return 'bg-emerald-100 text-emerald-700';
  if (status === 'failed') return 'bg-rose-100 text-rose-700';
  if (status === 'dismissed') return 'bg-slate-100 text-slate-600';
  if (status === 'awaiting_external') return 'bg-sky-100 text-sky-700';
  if (status === 'in_progress' || status === 'active') return 'bg-amber-100 text-amber-700';
  return 'bg-secondary text-muted-foreground';
}

function cardIcon(card: RuntimeExtAppCard) {
  if (card.type === 'pending_confirmation') return ShieldCheck;
  if (card.type === 'business_profile_confirm') return Building2;
  if (card.type === 'integration_connect') return Link2;
  if (card.type === 'integration_disconnect') return ShieldCheck;
  if (card.type === 'onboarding_goal_select') return Sparkles;
  if (card.type === 'first_task_launcher') return CheckSquare;
  if (card.type === 'subscription_nudge' || card.type === 'usage_limit_notice' || card.type === 'free_tier_active') return Sparkles;
  if (card.type === 'plan_selection') return Sparkles;
  if (card.type === 'domain_preferences') return Workflow;
  if (card.type === 'task_detail_edit') return FileEdit;
  if (card.type === 'batch_approval_summary') return CheckSquare;
  if (card.type === 'sync_status') return RefreshCw;
  if (card.type === 'worker_dispatch_progress') return Cpu;
  if (card.type === 'choreo_orchestrate_plan') return Workflow;
  if (card.type === 'growth_overview') return BarChart3;
  if (card.type === 'growth_content_chain') return FileText;
  if (card.type === 'growth_research') return Building2;
  if (card.type === 'growth_radar_results') return Radar;
  if (card.type === 'growth_segment_compare') return BarChart3;
  if (card.type === 'growth_experiment_summary') return Sparkles;
  if (card.type === 'growth_analysis_report') return Workflow;
  if (card.type === 'growth_signal_grid') return FileText;
  if (card.type === 'api_keys_table') return KeyRound;
  if (card.type === 'api_key_created') return Eye;
  if (card.type === 'api_key_create_form') return KeyRound;
  if (card.type === 'byok_grid') return Layers;
  if (card.type === 'byok_add_form') return KeyRound;
  if (card.type === 'deployment_modes_overview') return Cloud;
  if (card.type === 'usage_chart') return LineChartIcon;
  if (card.type === 'usage_table') return Table2;
  return CheckCircle2;
}

function isTerminalStatus(status: RuntimeExtAppCard['status']): boolean {
  return status === 'complete' || status === 'failed' || status === 'dismissed';
}

function stepNumber(card: RuntimeExtAppCard): number {
  const raw = card.payload?.step_number;
  if (typeof raw === 'number' && Number.isFinite(raw)) return raw;
  return 0;
}

function cardDescription(card: RuntimeExtAppCard): string {
  return String(card.description || card.subtitle || card.payload?.message || '').trim();
}

function resolvedSyncProgress(card: RuntimeExtAppCard): number {
  const rawProgress = card.payload?.progress;
  if (typeof rawProgress === 'number' && Number.isFinite(rawProgress)) {
    return Math.min(100, Math.max(0, rawProgress));
  }
  if (card.status === 'complete') {
    return 100;
  }
  return 0;
}

function artifactPayloadFromRecord(raw: unknown): ParsedArtifactPayload | null {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
  const record = raw as Record<string, unknown>;
  const content = String(record.content || '').trim();
  const identifier = String(record.identifier || record.id || '').trim();
  const rawTitle = String(record.title || '').trim();
  const title = String(rawTitle || identifier || 'Generated artifact').trim();
  const type = String(record.type || 'text/markdown').trim();
  if (!content && !identifier && !rawTitle) return null;
  return {
    id: String(record.id || identifier || '').trim() || undefined,
    identifier: identifier || undefined,
    title,
    type,
    content,
  };
}

function artifactPayloadsFromCard(card: RuntimeExtAppCard): ParsedArtifactPayload[] {
  const payloads = [
    artifactPayloadFromRecord(card.payload?.markdownArtifact),
    artifactPayloadFromRecord(card.payload?.gridArtifact),
    artifactPayloadFromRecord(card.payload?.artifactPayload),
  ].filter((payload): payload is ParsedArtifactPayload => Boolean(payload));
  const seen = new Set<string>();
  return payloads.filter((payload) => {
    const key = `${payload.identifier || payload.id || payload.title}:${payload.type}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

function queuedArtifactPayloadFromCard(card: RuntimeExtAppCard): ParsedArtifactPayload | null {
  const workerType = String(card.payload?.workerType || '').trim().toLowerCase();
  if (card.type === 'worker_dispatch_progress' && workerType === 'financial model workbook') {
    return {
      identifier: String(card.payload?.taskId || card.cardId || 'financial-model-workbook-pending').trim(),
      title: 'Financial model workbook',
      type: 'application/vnd.stimulir.workbook+json',
      content: '',
    };
  }
  if (card.type !== 'worker_dispatch_progress') return null;
  const artifactTitle = String(card.payload?.artifactTitle || '').trim();
  const artifactType = String(card.payload?.artifactType || '').trim();
  if (artifactTitle || artifactType) {
    return {
      identifier: String(card.payload?.taskId || card.cardId || 'queued-artifact').trim(),
      title: artifactTitle || 'Generated artifact',
      type: artifactType || 'text/markdown',
      content: '',
    };
  }
  if (workerType !== 'content skill graph') return null;
  const topic = Array.isArray(card.payload?.keywords)
    ? String((card.payload.keywords as unknown[])[0] || '').trim()
    : '';
  return {
    identifier: String(card.payload?.taskId || card.cardId || 'growth-content-chain-pending').trim(),
    title: topic ? `${topic} - Content Chain` : 'Content chain artifact',
    type: 'text/markdown',
    content: '',
  };
}

function growthWorkerTaskIdFromCard(card: RuntimeExtAppCard): string {
  return String(card.payload?.taskId || card.payload?.task_id || '').trim();
}

function removeSupersededGrowthWorkerDispatchCards(cards: RuntimeExtAppCard[]): RuntimeExtAppCard[] {
  const completedWorkerTaskIds = new Set<string>();
  for (const card of cards) {
    const taskId = growthWorkerTaskIdFromCard(card);
    if (taskId && card.type !== 'worker_dispatch_progress' && isTerminalStatus(card.status)) {
      completedWorkerTaskIds.add(taskId);
    }
  }
  if (completedWorkerTaskIds.size === 0) return cards;
  return cards.filter((card) => {
    if (card.type !== 'worker_dispatch_progress') return true;
    const taskId = growthWorkerTaskIdFromCard(card);
    return !taskId || !completedWorkerTaskIds.has(taskId);
  });
}

function growthWorkerCardsFromChoreoHandoffs(
  handoffsByTask: Record<string, Array<{ evidence?: Record<string, unknown> }>>,
  parentCard: RuntimeExtAppCard,
): RuntimeExtAppCard[] {
  const cards: RuntimeExtAppCard[] = [];
  for (const handoffs of Object.values(handoffsByTask)) {
    for (const handoff of handoffs || []) {
      const evidence = handoff?.evidence;
      if (!evidence || typeof evidence !== 'object') continue;
      const rawCards = Array.isArray(evidence.cards) ? evidence.cards : [];
      for (const rawCard of rawCards) {
        const invocationId = String(parentCard.invocationId || '').trim();
        const runtimeCards = toRuntimeExtAppCards({
          invocationId,
          chainId: parentCard.chainId ?? null,
          result: { success: true, cards: [rawCard as any] },
        } as CapabilityExecuteResponse, parentCard.scope);
        for (const runtimeCard of runtimeCards) {
          if (runtimeCard.scope?.opsDomain !== 'growth_ops') {
            runtimeCard.scope = {
              ...(runtimeCard.scope || parentCard.scope),
              opsDomain: 'growth_ops',
              opsWorkspace: 'growth_ops',
            };
          }
          cards.push({
            ...runtimeCard,
            invocationId: runtimeCard.invocationId || parentCard.invocationId,
            scope: runtimeCard.scope || parentCard.scope,
          });
        }
      }
    }
  }
  return mergeLocalCardsWithIncoming([], cards);
}

function fallbackActions(card: RuntimeExtAppCard): ExtAppAction[] {
  if (Array.isArray(card.actions) && card.actions.length > 0) return card.actions;
  if (card.type === 'pending_confirmation') {
    return [{ id: 'confirm', label: 'Confirm', kind: 'primary', eventType: 'submit' }];
  }
  if (card.type === 'business_profile_confirm') {
    return [{ id: 'save_profile', label: 'Save profile', kind: 'primary', eventType: 'submit' }];
  }
  if (card.type === 'integration_disconnect') {
    return [
      { id: 'confirm', label: 'Confirm', kind: 'primary', eventType: 'submit' },
      { id: 'dismiss', label: 'Cancel', kind: 'secondary', eventType: 'dismiss' },
    ];
  }
  if (card.type === 'first_task_launcher' || card.type === 'subscription_nudge' || card.type === 'usage_limit_notice' || card.type === 'onboarding_goal_select' || card.type === 'free_tier_active') {
    return [];
  }
  if (card.type === 'integration_connect') {
    const authUrl = String(card.payload?.authUrl || '').trim();
    return [
      ...(authUrl
        ? [{ id: 'launch_oauth', label: 'Continue OAuth', kind: 'external', eventType: 'resume', externalUrl: authUrl } satisfies ExtAppAction]
        : []),
      { id: 'refresh_status', label: 'Refresh status', kind: 'secondary', eventType: 'retry' },
    ];
  }
  if (card.type === 'plan_selection') {
    const url = String(card.payload?.url || '').trim();
    return url ? [{ id: 'open_checkout', label: 'Open checkout', kind: 'external', eventType: 'resume', externalUrl: url }] : [];
  }
  if (card.type === 'task_detail_edit') {
    return [{ id: 'save_task', label: 'Save changes', kind: 'primary', eventType: 'submit' }];
  }
  if (card.type === 'sync_status') {
    return [{ id: 'refresh_sync', label: 'Refresh', kind: 'secondary', eventType: 'retry' }];
  }
  return [];
}

function actionButtonClass(kind: ExtAppAction['kind']): string {
  if (kind === 'primary') return 'bg-primary text-primary-foreground hover:opacity-90';
  if (kind === 'destructive') return 'bg-red-600 text-white hover:bg-red-700';
  return 'border border-border bg-background text-foreground hover:bg-secondary';
}

function readDraftValues(card: RuntimeExtAppCard): Record<string, unknown> {
  const payloadDraft = card.payload?.draftValues;
  const serverDraft = card.serverState?.draftValues;
  if (payloadDraft && typeof payloadDraft === 'object') return payloadDraft as Record<string, unknown>;
  if (serverDraft && typeof serverDraft === 'object') return serverDraft as Record<string, unknown>;
  return {};
}

function withDraftValue(card: RuntimeExtAppCard, fieldId: string, value: string): RuntimeExtAppCard {
  const draftValues = { ...readDraftValues(card), [fieldId]: value };
  const nextSections = Array.isArray(card.sections)
    ? card.sections.map((section) => ({
        ...section,
        fields: Array.isArray(section.fields)
          ? section.fields.map((field) => (field.id === fieldId ? { ...field, value } : field))
          : section.fields,
      }))
    : card.sections;
  return {
    ...card,
    payload: {
      ...card.payload,
      draftValues,
    },
    serverState: {
      ...card.serverState,
      draftValues,
    },
    sections: nextSections,
  };
}

function CollapsibleSection({ section, children }: { section: ExtAppSection; children: React.ReactNode }) {
  const [expanded, setExpanded] = useState(!section.collapsed);
  if (!section.collapsed) return <>{children}</>;
  return (
    <div className="rounded-xl border border-border/60 bg-card">
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        className="flex w-full items-center gap-2 px-4 py-2.5 text-left text-xs font-semibold text-muted-foreground hover:text-foreground transition-colors"
      >
        {expanded ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
        <span>{section.title}</span>
      </button>
      {expanded && children}
    </div>
  );
}

function ArtifactPreviewCard({
  artifact,
  status,
  onOpenArtifact,
}: {
  artifact: ParsedArtifactPayload;
  status: RuntimeExtAppCard['status'];
  onOpenArtifact?: (artifact: ParsedArtifactPayload) => void;
}) {
  const hasContent = Boolean(String(artifact.content || '').trim());
  const isLoading = !hasContent && !isTerminalStatus(status);
  const label = hasContent ? 'Open artifact' : isLoading ? 'Artifact queued' : 'Artifact pending';
  const visibleType = hasContent ? String(artifact.type || '').trim() : '';
  return (
    <button
      type="button"
      onClick={() => onOpenArtifact?.(artifact)}
      disabled={!onOpenArtifact}
      className="group/artifact flex w-full items-center gap-3 rounded-2xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-4 py-3 text-left shadow-[var(--chat-shadow-sm)] transition-all hover:border-[hsl(var(--chat-accent,27_55%_63%))]/30 hover:shadow-[var(--chat-shadow-md)] disabled:cursor-default"
    >
      <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))]">
        {isLoading ? <Loader2 className="h-[18px] w-[18px] animate-spin" /> : <FileText className="h-[18px] w-[18px]" />}
      </div>
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-semibold text-foreground">{artifact.title || artifact.identifier || 'Generated artifact'}</p>
        {visibleType ? <p className="truncate text-xs text-muted-foreground">{visibleType}</p> : null}
      </div>
      <span className="rounded-full bg-secondary px-2 py-1 text-[11px] font-medium text-muted-foreground">
        {label}
      </span>
      {hasContent ? <ExternalLink className="h-4 w-4 text-muted-foreground opacity-0 transition-opacity group-hover/artifact:opacity-100" /> : null}
    </button>
  );
}

function shouldExpandCollapsibleFields(fields: ExtAppFieldDefinition[]): boolean {
  const hasValues = fields.some((f) => f.value && String(f.value).trim());
  const allCollapsedByDefault = fields.every((f) => f.collapsedByDefault !== false);
  return hasValues || !allCollapsedByDefault;
}

/** Inline toggle for collapsible fields within a form section (e.g., CC/BCC under To). */
function CollapsibleFieldGroup({
  fields,
  label,
  children,
}: {
  fields: ExtAppFieldDefinition[];
  label: string;
  children: (expanded: boolean) => React.ReactNode;
}) {
  const desiredExpanded = shouldExpandCollapsibleFields(fields);
  const [expanded, setExpanded] = useState(desiredExpanded);

  useEffect(() => {
    setExpanded(desiredExpanded);
  }, [desiredExpanded]);

  const hideLabel = label.replace(/^Add\s+/i, '');

  return (
    <>
      {expanded ? (
        <>
          {children(true)}
          <button
            type="button"
            onClick={() => setExpanded(false)}
            className="mt-1 flex items-center gap-1 text-[11px] text-muted-foreground hover:text-foreground transition-colors"
          >
            <ChevronDown className="h-3 w-3" />
            <span>Hide {hideLabel}</span>
          </button>
        </>
      ) : (
        <button
          type="button"
          onClick={() => setExpanded(true)}
          className="mt-1 flex items-center gap-1 text-[11px] text-muted-foreground hover:text-foreground transition-colors"
        >
          <ChevronRight className="h-3 w-3" />
          <span>{label}</span>
        </button>
      )}
    </>
  );
}

function SummarySection({ section }: { section: ExtAppSection }) {
  const items = Array.isArray(section.items) ? section.items : [];
  if (items.length === 0) return null;
  return (
    <div className="rounded-xl border border-border bg-background p-3">
      {section.title ? <div className="mb-2 text-sm font-semibold text-foreground">{section.title}</div> : null}
      {section.description ? <p className="mb-3 text-xs text-muted-foreground">{section.description}</p> : null}
      <div className="grid gap-2 sm:grid-cols-2">
        {items.map((item, index) => (
          <div key={`${section.id}:${index}`} className="rounded-lg bg-secondary/50 px-3 py-2">
            <div className="text-[11px] uppercase tracking-wide text-muted-foreground">{item.label}</div>
            <div className="text-sm font-medium text-foreground">{item.value}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

function renderFieldControl(
  field: ExtAppFieldDefinition,
  value: string,
  onChange: (value: string) => void,
  onBlur: () => void,
) {
  const baseClassName = cn(
    'w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground outline-none transition-colors focus:border-primary',
    field.type === 'textarea' && field.resize === 'vertical' ? 'min-h-[220px] resize-y overflow-y-auto' : '',
    field.type === 'textarea' && field.resize !== 'vertical' ? 'resize-none' : '',
  );
  const common = {
    value,
    onChange: (event: ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) => onChange(event.target.value),
    onBlur,
    disabled: field.disabled,
    placeholder: field.placeholder,
    className: baseClassName,
  };
  if (field.type === 'hidden') return null;
  if (field.type === 'textarea') return <textarea rows={Math.max(3, Number(field.rows || 3))} {...common} />;
  if (field.type === 'select' || field.type === 'radio') {
    return (
      <select {...common}>
        <option value="">Select...</option>
        {(field.options || []).map((option) => (
          <option key={option.value} value={option.value}>{option.label}</option>
        ))}
      </select>
    );
  }
  return (
    <input
      {...common}
      type={field.type === 'number' ? 'number' : field.type === 'password' ? 'password' : 'text'}
      autoComplete={field.type === 'password' ? 'off' : undefined}
    />
  );
}

function FormSection({
  card,
  section,
  onDraftChange,
  onPersistField,
}: {
  card: RuntimeExtAppCard;
  section: ExtAppSection;
  onDraftChange: (card: RuntimeExtAppCard, fieldId: string, value: string) => void;
  onPersistField: (card: RuntimeExtAppCard, fieldId: string, value: string) => void;
}) {
  const draftValues = readDraftValues(card);
  const fields = Array.isArray(section.fields) ? section.fields : [];
  if (fields.length === 0) return null;

  const regularFields = fields.filter((f) => !(f as any).collapsible);
  const collapsibleFields = fields.filter((f) => (f as any).collapsible);

  const renderField = (field: ExtAppFieldDefinition) => {
    const rawValue = draftValues[field.id] ?? field.value ?? '';
    const value = rawValue == null ? '' : String(rawValue);
    return (
      <label key={`${section.id}:${field.id}`} className={cn('block', field.type === 'hidden' && 'hidden')}>
        {field.type !== 'hidden' ? (
          <div className="mb-1 flex items-center justify-between gap-2">
            <span className="text-xs font-medium text-foreground">{field.label}</span>
            {field.required ? <span className="text-[11px] uppercase tracking-wide text-muted-foreground">Required</span> : null}
          </div>
        ) : null}
        {field.description && field.type !== 'hidden' ? <p className="mb-2 text-xs text-muted-foreground">{field.description}</p> : null}
        {renderFieldControl(field, value, (nextValue) => onDraftChange(card, field.id, nextValue), () => onPersistField(card, field.id, value))}
      </label>
    );
  };

  return (
    <div className="rounded-xl border border-border bg-background p-3">
      {section.title ? <div className="mb-1 text-sm font-semibold text-foreground">{section.title}</div> : null}
      {section.description ? <p className="mb-3 text-xs text-muted-foreground">{section.description}</p> : null}
      <div className="space-y-3">
        {regularFields.map(renderField)}
        {collapsibleFields.length > 0 && (
          <CollapsibleFieldGroup
            fields={collapsibleFields}
            label="Add CC / BCC"
          >
            {(expanded) => expanded ? (
              <div className="space-y-3">{collapsibleFields.map(renderField)}</div>
            ) : null}
          </CollapsibleFieldGroup>
        )}
      </div>
    </div>
  );
}

function TaskDetailEditBody({ card }: { card: RuntimeExtAppCard }) {
  const fields = Array.isArray(card.payload?.fields) ? (card.payload.fields as { key: string; label: string; value: unknown }[]) : [];
  const taskType = String(card.payload?.taskType || '').trim();
  const taskId = String(card.payload?.taskId || '').trim();
  return (
    <div className="space-y-3">
      {(taskType || taskId) ? (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
          {taskType ? <span>Type: <span className="font-medium text-foreground">{taskType}</span></span> : null}
          {taskId ? <span>ID: <span className="font-mono text-foreground">{taskId}</span></span> : null}
        </div>
      ) : null}
      {fields.length > 0 ? (
        <div className="rounded-xl border border-border bg-background p-3">
          <table className="w-full text-sm">
            <tbody>
              {fields.map((field) => (
                <tr key={field.key} className="border-b border-border last:border-0">
                  <td className="py-1.5 pr-3 text-muted-foreground">{field.label}</td>
                  <td className="py-1.5 font-medium text-foreground">{String(field.value ?? '--')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </div>
  );
}

function BatchApprovalSummaryBody({ card }: { card: RuntimeExtAppCard }) {
  const approved = Array.isArray(card.payload?.approved) ? (card.payload.approved as string[]) : [];
  const rejected = Array.isArray(card.payload?.rejected) ? (card.payload.rejected as string[]) : [];
  const total = approved.length + rejected.length;
  return (
    <div className="flex flex-wrap items-center gap-3 text-sm">
      <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-100 px-2.5 py-0.5 text-emerald-700">
        <CheckCircle2 className="h-3.5 w-3.5" />
        {approved.length} approved
      </span>
      <span className="inline-flex items-center gap-1.5 rounded-full bg-rose-100 px-2.5 py-0.5 text-rose-700">
        <X className="h-3.5 w-3.5" />
        {rejected.length} rejected
      </span>
      <span className="text-xs text-muted-foreground">{total} total</span>
    </div>
  );
}

function SyncStatusBody({ card }: { card: RuntimeExtAppCard }) {
  const provider = String(card.payload?.provider || '').trim();
  const syncType = String(card.payload?.syncType || '').trim();
  const progress = resolvedSyncProgress(card);
  const statusText = String(card.payload?.statusText || '').trim();
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
        {provider ? <span>Provider: <span className="font-medium text-foreground">{provider}</span></span> : null}
        {syncType ? <span>Sync: <span className="font-medium text-foreground">{syncType}</span></span> : null}
      </div>
      <div className="space-y-1">
        <div className="h-2 w-full overflow-hidden rounded-full bg-secondary">
          <div className="h-full rounded-full bg-primary transition-all duration-300" style={{ width: `${progress}%` }} />
        </div>
        <div className="flex items-center justify-between text-xs text-muted-foreground">
          {statusText ? <span>{statusText}</span> : <span />}
          <span>{progress}%</span>
        </div>
      </div>
    </div>
  );
}

interface GrowthScorecardPayload {
  headline?: {
    pipelineValue?: number;
    totalLeads?: number;
    conversionRate?: number;
    activeExperiments?: number;
  };
  activity?: {
    signalsCaptured7d?: number;
    signalsCaptured30d?: number;
    signalsCapturedToday?: number;
    qualifiedSignals?: number;
    leadsQualified7d?: number;
    leadsQualified30d?: number;
    leadsContacted7d?: number;
  };
  leadsByStage?: Record<string, number>;
  bottlenecks?: Array<{ id: string; stage: string; severity: string; title: string; description: string; recommendation?: string; funnelStage?: string }>;
  recommendations?: Array<{ priority: string; action: string; impact: string }>;
  generatedAt?: string;
}

function _formatGrowthCurrency(value: number): string {
  if (!Number.isFinite(value)) return '—';
  if (Math.abs(value) >= 1_000_000) return `£${(value / 1_000_000).toFixed(1)}M`;
  if (Math.abs(value) >= 1_000) return `£${(value / 1_000).toFixed(1)}k`;
  return `£${value.toFixed(0)}`;
}

function _formatGrowthPercent(value: number): string {
  if (!Number.isFinite(value)) return '—';
  return `${(value * 100).toFixed(1)}%`;
}

function GrowthOverviewBody({ card }: { card: RuntimeExtAppCard }) {
  // Renders the scorecard from card.payload.scorecard — same pattern
  // as GrowthRadarResultsBody / GrowthResearchBody (data in payload,
  // no live component mount). Backend handler aggregates from the
  // growth metrics + pipeline + bottlenecks + experiments tables.
  const scorecard = (card.payload?.scorecard as GrowthScorecardPayload | undefined) || {};
  const headline = scorecard.headline || {};
  const activity = scorecard.activity || {};
  const leadsByStage = scorecard.leadsByStage || {};
  const bottlenecks = Array.isArray(scorecard.bottlenecks) ? scorecard.bottlenecks : [];
  const recommendations = Array.isArray(scorecard.recommendations) ? scorecard.recommendations : [];
  const generatedAt = scorecard.generatedAt;

  const tile = (label: string, value: string, hint?: string) => (
    <div className="rounded-lg border border-border bg-background p-2">
      <div className="text-[10px] uppercase tracking-wide text-muted-foreground">{label}</div>
      <div className="mt-0.5 text-base font-semibold text-foreground">{value}</div>
      {hint ? <div className="text-[10px] text-muted-foreground">{hint}</div> : null}
    </div>
  );

  return (
    <div className="space-y-3">
      {generatedAt ? (
        <p className="text-[11px] text-muted-foreground">
          Snapshot {new Date(generatedAt).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
        </p>
      ) : null}

      <div className="grid grid-cols-2 gap-2">
        {tile('Pipeline value', _formatGrowthCurrency(Number(headline.pipelineValue || 0)))}
        {tile('Total leads', String(headline.totalLeads ?? 0))}
        {tile('Conversion rate', _formatGrowthPercent(Number(headline.conversionRate || 0)), 'Qualified ÷ signals (30d)')}
        {tile('Active experiments', String(headline.activeExperiments ?? 0))}
      </div>

      <div className="rounded-xl border border-border bg-background p-3">
        <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Activity (7d / 30d)</div>
        <div className="grid grid-cols-3 gap-2 text-xs">
          <div>
            <div className="text-muted-foreground">Signals</div>
            <div className="font-semibold text-foreground">{activity.signalsCaptured7d ?? 0} / {activity.signalsCaptured30d ?? 0}</div>
          </div>
          <div>
            <div className="text-muted-foreground">Qualified leads</div>
            <div className="font-semibold text-foreground">{activity.leadsQualified7d ?? 0} / {activity.leadsQualified30d ?? 0}</div>
          </div>
          <div>
            <div className="text-muted-foreground">Today</div>
            <div className="font-semibold text-foreground">{activity.signalsCapturedToday ?? 0}</div>
          </div>
        </div>
      </div>

      {Object.keys(leadsByStage).length > 0 ? (
        <div className="rounded-xl border border-border bg-background p-3">
          <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Pipeline by stage</div>
          <div className="grid grid-cols-2 gap-1.5 text-xs">
            {Object.entries(leadsByStage).map(([stage, count]) => (
              <div key={stage} className="flex items-center justify-between rounded-md bg-secondary/40 px-2 py-1">
                <span className="text-muted-foreground">{stage.replace(/_/g, ' ')}</span>
                <span className="font-semibold text-foreground">{count}</span>
              </div>
            ))}
          </div>
        </div>
      ) : null}

      {bottlenecks.length > 0 ? (
        <div className="rounded-xl border border-border bg-background p-3">
          <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Open bottlenecks</div>
          <ul className="space-y-1.5">
            {bottlenecks.map((b) => (
              <li key={b.id} className="rounded-md border border-border/60 bg-card px-2.5 py-1.5">
                <div className="flex items-center gap-2 text-xs">
                  <span className={cn(
                    'rounded-full px-1.5 py-0.5 text-[10px] font-medium',
                    b.severity === 'critical' || b.severity === 'high'
                      ? 'bg-rose-100 text-rose-700'
                      : b.severity === 'medium'
                        ? 'bg-amber-100 text-amber-700'
                        : 'bg-secondary text-muted-foreground',
                  )}>{b.severity || 'low'}</span>
                  <span className="font-medium text-foreground">{b.title || b.stage || 'Bottleneck'}</span>
                </div>
                {b.description ? (
                  <p className="mt-1 text-[11px] text-muted-foreground">{b.description}</p>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {recommendations.length > 0 ? (
        <div className="rounded-xl border border-border bg-background p-3">
          <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Next recommended moves</div>
          <ul className="space-y-2">
            {recommendations.map((r, i) => (
              <li key={i} className="flex items-start gap-2 text-xs">
                <span className={cn(
                  'mt-0.5 shrink-0 rounded-full px-1.5 py-0.5 text-[10px] font-medium',
                  r.priority === 'high' ? 'bg-rose-100 text-rose-700' : 'bg-amber-100 text-amber-700',
                )}>{r.priority}</span>
                <div>
                  <p className="font-medium text-foreground">{r.action}</p>
                  {r.impact ? <p className="text-[11px] text-muted-foreground">{r.impact}</p> : null}
                </div>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}


function ChoreoOrchestratePlanBody({
  card,
  onOpenArtifact,
  onEffectiveStatusChange,
}: {
  card: RuntimeExtAppCard;
  onOpenArtifact?: (artifact: ParsedArtifactPayload) => void;
  onEffectiveStatusChange?: (status: RuntimeExtAppCard['status']) => void;
}) {
  const planId = String(card.payload?.planId || '').trim();
  const { plan, handoffsByTask, statuses, quiescent, andon, error } = useChoreoPlan(planId || null);
  const tasks = plan?.plan.tasks || [];
  const total = tasks.length;
  const terminalCount = tasks.filter((t) => {
    const s = statuses[t.name];
    return s && s !== 'pending' && s !== 'running';
  }).length;
  // TaskRunStatus.ERROR is the real hard failure; 'failure'/'failed' remain as
  // defensive strings for any legacy emitter. BLOCKED is intentionally NOT an
  // error — it's a legitimate terminal state (verifier-blocked, awaiting input,
  // dependency-not-ready) and treating it as error caused the whole card to
  // flip to red 'failed' on otherwise successful runs.
  const isErrorStatus = (status: string | null | undefined) =>
    status === 'error' || status === 'failure' || status === 'failed';
  const errorCount = tasks.filter((t) => isErrorStatus(statuses[t.name])).length;
  const progressPct = total > 0 ? Math.round((terminalCount / total) * 100) : 0;
  const effectiveCardStatus: RuntimeExtAppCard['status'] =
    plan && quiescent
      ? errorCount > 0 ? 'failed' : 'complete'
      : card.status;
  const handoffWorkerCards = useMemo(
    () => growthWorkerCardsFromChoreoHandoffs(handoffsByTask, card),
    [card, handoffsByTask],
  );
  const [polledWorkerCards, setPolledWorkerCards] = useState<RuntimeExtAppCard[]>([]);
  const visibleWorkerCards = useMemo(
    () => removeSupersededGrowthWorkerDispatchCards(
      mergeLocalCardsWithIncoming(handoffWorkerCards, polledWorkerCards),
    ),
    [handoffWorkerCards, polledWorkerCards],
  );

  useEffect(() => {
    if (effectiveCardStatus !== card.status) {
      onEffectiveStatusChange?.(effectiveCardStatus);
    }
  }, [card.status, effectiveCardStatus, onEffectiveStatusChange]);

  useEffect(() => {
    const pollableCards = removeSupersededGrowthWorkerDispatchCards(handoffWorkerCards).filter((workerCard) => {
      const taskId = growthWorkerTaskIdFromCard(workerCard);
      return workerCard.scope?.opsDomain === 'growth_ops'
        && Boolean(taskId)
        && !isTerminalStatus(workerCard.status);
    });
    if (pollableCards.length === 0) return;

    let cancelled = false;
    let timerId: number | null = null;

    const poll = async () => {
      try {
        const updates = (
          await Promise.all(
            pollableCards.map(async (workerCard) => {
              const taskId = growthWorkerTaskIdFromCard(workerCard);
              if (!taskId) return null;
              const response = await capabilitiesApi.getGrowthWorkerTaskCard(taskId);
              if (!response?.success || !response.card) return null;
              return {
                ...response.card,
                invocationId: workerCard.invocationId,
                scope: workerCard.scope,
                chainId: workerCard.chainId ?? null,
              } as RuntimeExtAppCard;
            }),
          )
        ).filter((workerCard): workerCard is RuntimeExtAppCard => Boolean(workerCard));

        if (!cancelled && updates.length > 0) {
          setPolledWorkerCards((current) => mergeLocalCardsWithIncoming(current, updates));
        }
      } catch {
        // Best-effort nested worker polling. The Choreo plan remains authoritative.
      } finally {
        if (!cancelled) {
          timerId = window.setTimeout(poll, 4000);
        }
      }
    };

    void poll();

    return () => {
      cancelled = true;
      if (timerId != null) window.clearTimeout(timerId);
    };
  }, [handoffWorkerCards]);

  if (!planId) {
    return <p className="text-xs text-rose-700">Choreo card missing planId.</p>;
  }
  if (error && !plan) {
    return <p className="text-xs text-rose-700">Failed to load plan: {error}</p>;
  }
  if (!plan) {
    return (
      <div className="flex items-center gap-2 text-xs text-muted-foreground">
        <Loader2 className="h-3.5 w-3.5 animate-spin" />
        <span>Loading plan…</span>
      </div>
    );
  }

  // Pull artifact-shaped evidence from any handoff (esp. build-workbook).
  const handoffArtifacts: ParsedArtifactPayload[] = [];
  for (const taskName of Object.keys(handoffsByTask)) {
    for (const h of handoffsByTask[taskName] || []) {
      for (const a of h.artifacts || []) {
        const parsed = artifactPayloadFromRecord(a);
        if (parsed) handoffArtifacts.push(parsed);
      }
    }
  }
  const expectedArtifact =
    handoffArtifacts.length === 0
      ? artifactPayloadFromRecord(card.payload?.expectedArtifact)
      : null;

  const phaseLabel = quiescent
    ? errorCount > 0 ? 'Completed with errors' : 'Complete'
    : andon
      ? 'Andon raised'
      : 'Running';
  const phaseColor = quiescent
    ? errorCount > 0 ? 'text-rose-600' : 'text-emerald-600'
    : andon
      ? 'text-rose-600'
      : 'text-amber-600';

  return (
    <div className="space-y-3">
      <div className="space-y-1.5">
        <div className="flex items-center justify-between gap-2 text-sm">
          <span className={cn('font-semibold', phaseColor)}>{phaseLabel}</span>
          <span className="text-xs text-muted-foreground">
            {terminalCount}/{total} tasks · {progressPct}%
          </span>
        </div>
        <div className="h-1.5 w-full overflow-hidden rounded-full bg-secondary">
          <div
            className={cn(
              'h-full rounded-full transition-all duration-300',
              quiescent && errorCount === 0
                ? 'bg-emerald-500'
                : quiescent
                  ? 'bg-rose-500'
                  : 'bg-amber-500',
            )}
            style={{ width: `${progressPct}%` }}
          />
        </div>
      </div>
      <ul className="space-y-1">
        {tasks.map((task) => {
          const taskStatus = statuses[task.name] || 'pending';
          const attempts = handoffsByTask[task.name] || [];
          const lastHandoff = attempts.length > 0 ? attempts[attempts.length - 1] : null;
          const verdict = lastHandoff?.verdict;
          const failureMode = lastHandoff?.failure_mode;
          const statusClass =
            taskStatus === 'success' ? 'bg-emerald-100 text-emerald-700'
              : isErrorStatus(taskStatus) ? 'bg-rose-100 text-rose-700'
              : taskStatus === 'partial' ? 'bg-yellow-100 text-yellow-800'
              : taskStatus === 'running' ? 'bg-amber-100 text-amber-700'
              : 'bg-secondary text-muted-foreground';
          return (
            <li key={task.name} className="flex flex-wrap items-center gap-2 rounded-lg border border-border bg-background px-2.5 py-1.5 text-xs">
              <span className="font-mono text-[11px] text-muted-foreground">{task.type}</span>
              <span className="font-medium text-foreground">{task.name}</span>
              <span className={cn('rounded-full px-2 py-0.5 text-[10px] font-medium', statusClass)}>{taskStatus}</span>
              {verdict ? <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] text-emerald-700">{verdict}</span> : null}
              {failureMode ? <span className="rounded-full bg-rose-50 px-2 py-0.5 text-[10px] text-rose-700">{failureMode}</span> : null}
              {lastHandoff?.summary ? (
                <span className="ml-auto truncate max-w-[200px] text-muted-foreground" title={lastHandoff.summary}>
                  {lastHandoff.summary}
                </span>
              ) : null}
            </li>
          );
        })}
      </ul>
      {handoffArtifacts.map((artifact) => (
        <ArtifactPreviewCard
          key={`${artifact.identifier || artifact.id || artifact.title}:${artifact.type}`}
          artifact={artifact}
          status={effectiveCardStatus}
          onOpenArtifact={onOpenArtifact}
        />
      ))}
      {expectedArtifact ? (
        <ArtifactPreviewCard
          artifact={expectedArtifact}
          status={effectiveCardStatus}
          onOpenArtifact={onOpenArtifact}
        />
      ) : null}
      {visibleWorkerCards.length > 0 ? (
        <div className="space-y-2 rounded-2xl border border-border bg-background/70 p-3">
          <div className="text-xs font-medium uppercase tracking-[0.18em] text-muted-foreground">
            Growth worker
          </div>
          {visibleWorkerCards.map((workerCard) => (
            <div key={`${workerCard.cardId}:${growthWorkerTaskIdFromCard(workerCard) || workerCard.status}`}>
              {workerCard.type === 'growth_content_chain' ? (
                <GrowthContentChainBody card={workerCard} onOpenArtifact={onOpenArtifact} />
              ) : workerCard.type === 'growth_research' ? (
                <GrowthResearchBody card={workerCard} onOpenArtifact={onOpenArtifact} />
              ) : (
                <WorkerDispatchProgressBody card={workerCard} onOpenArtifact={onOpenArtifact} />
              )}
            </div>
          ))}
        </div>
      ) : null}
    </div>
  );
}


function WorkerDispatchProgressBody({
  card,
  onOpenArtifact,
}: {
  card: RuntimeExtAppCard;
  onOpenArtifact?: (artifact: ParsedArtifactPayload) => void;
}) {
  const workerType = String(card.payload?.workerType || '').trim();
  const taskId = String(card.payload?.taskId || '').trim();
  const output = String(card.payload?.output || '').trim();
  const statusText = String(card.payload?.statusText || '').trim();
  const phase = String(card.payload?.phase || '').trim().toLowerCase();
  const platform = String(card.payload?.platform || '').trim();
  const lookbackLabel = String(card.payload?.lookbackLabel || '').trim();
  const keywords = Array.isArray(card.payload?.keywords)
    ? (card.payload?.keywords as unknown[]).map((item) => String(item || '').trim()).filter(Boolean)
    : [];
  const resultCount = Number(card.payload?.resultCount || 0);
  const signalCount = Number(card.payload?.signalCount || 0);
  const phaseLabel =
    phase
      ? phase.replace(/_/g, ' ').replace(/\b\w/g, (m) => m.toUpperCase())
      : card.status === 'complete'
        ? 'Completed'
        : card.status === 'failed'
          ? 'Failed'
          : card.status === 'in_progress'
            ? 'Running'
            : 'Dispatched';
  const phaseColor =
    card.status === 'complete'
      ? 'text-emerald-600'
      : card.status === 'failed'
        ? 'text-rose-600'
        : card.status === 'in_progress'
          ? 'text-amber-600'
        : 'text-slate-500';
  const artifactPayloads = artifactPayloadsFromCard(card);
  const queuedArtifact = artifactPayloads.length === 0 ? queuedArtifactPayloadFromCard(card) : null;
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
        {workerType ? <span>Worker: <span className="font-medium text-foreground">{workerType}</span></span> : null}
        {taskId ? <span>Task: <span className="font-mono text-foreground">{taskId}</span></span> : null}
        {platform ? <span>Platform: <span className="font-medium text-foreground">{platform}</span></span> : null}
      </div>
      <div className="flex items-center gap-2 text-sm">
        <span className={cn('font-semibold', phaseColor)}>{phaseLabel}</span>
        {card.status === 'in_progress' ? <Loader2 className="h-3.5 w-3.5 animate-spin text-amber-600" /> : null}
      </div>
      {statusText ? <p className="text-xs text-muted-foreground">{statusText}</p> : null}
      {artifactPayloads.map((artifact) => (
        <ArtifactPreviewCard
          key={`${artifact.identifier || artifact.id || artifact.title}:${artifact.type}`}
          artifact={artifact}
          status={card.status}
          onOpenArtifact={onOpenArtifact}
        />
      ))}
      {queuedArtifact ? (
        <ArtifactPreviewCard artifact={queuedArtifact} status={card.status} onOpenArtifact={onOpenArtifact} />
      ) : null}
      {(keywords.length > 0 || lookbackLabel || resultCount > 0 || signalCount > 0) ? (
        <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          {keywords.length > 0 ? <span className="rounded-full bg-secondary px-2 py-1 text-foreground">{keywords.join(', ')}</span> : null}
          {lookbackLabel ? <span className="rounded-full bg-secondary px-2 py-1">{lookbackLabel}</span> : null}
          {resultCount > 0 ? <span>{resultCount} result(s) seen</span> : null}
          {signalCount > 0 ? <span>{signalCount} signal(s) stored</span> : null}
        </div>
      ) : null}
      {output && (card.status === 'complete' || card.status === 'failed') ? (
        <div className="rounded-xl border border-border bg-background p-3">
          <pre className="whitespace-pre-wrap text-xs text-muted-foreground">{output}</pre>
        </div>
      ) : null}
    </div>
  );
}

function GrowthRadarResultsBody({
  card,
  onOpenArtifact,
}: {
  card: RuntimeExtAppCard;
  onOpenArtifact?: (artifact: ParsedArtifactPayload) => void;
}) {
  const platform = String(card.payload?.platform || '').trim();
  const lookbackLabel = String(card.payload?.lookbackLabel || '').trim();
  const signalCount = Number(card.payload?.signalCount || 0);
  const keywords = Array.isArray(card.payload?.keywords)
    ? (card.payload?.keywords as unknown[]).map((item) => String(item || '').trim()).filter(Boolean)
    : [];
  const signalHighlights = Array.isArray(card.payload?.signalHighlights)
    ? (card.payload?.signalHighlights as Array<Record<string, unknown>>)
    : [];
  const artifactPayloads = artifactPayloadsFromCard(card);

  return (
    <div className="space-y-3">
      {artifactPayloads.map((artifact) => (
        <ArtifactPreviewCard
          key={`${artifact.identifier || artifact.id || artifact.title}:${artifact.type}`}
          artifact={artifact}
          status={card.status}
          onOpenArtifact={onOpenArtifact}
        />
      ))}
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        {platform ? <span className="rounded-full bg-secondary px-2 py-1 text-foreground">{platform}</span> : null}
        {lookbackLabel ? <span className="rounded-full bg-secondary px-2 py-1">{lookbackLabel}</span> : null}
        <span>{signalCount} signal(s) captured</span>
      </div>
      {keywords.length > 0 ? (
        <div className="rounded-xl border border-border bg-background p-3">
          <div className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Search brief</div>
          <p className="text-sm text-foreground">{keywords.join(', ')}</p>
        </div>
      ) : null}
      {signalCount === 0 ? (
        <div className="rounded-xl border border-dashed border-border bg-background p-3">
          <div className="text-sm font-semibold text-foreground">No qualifying signals found</div>
          <p className="mt-1 text-xs text-muted-foreground">
            Demand Radar completed the sweep but did not capture any matching signals in this window.
            Try broader keywords, a longer lookback, or additional communities.
          </p>
        </div>
      ) : null}
      {signalHighlights.length > 0 ? (
        <div className="space-y-2">
          <div className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Top signals</div>
          <div className="grid grid-cols-1 gap-2">
            {signalHighlights.slice(0, 3).map((item, index) => {
              const title = String(item.title || `Signal ${index + 1}`).trim();
              const source = String(item.source || '').trim();
              const stage = String(item.stage || '').trim();
              const urgencyLabel = String(item.urgencyLabel || '').trim();
              const painPoints = Array.isArray(item.painPoints)
                ? (item.painPoints as unknown[]).map((value) => String(value || '').trim()).filter(Boolean)
                : [];
              const sourceUrl = String(item.sourceUrl || '').trim();
              return (
                <div key={`${title}:${index}`} className="min-w-0 rounded-xl border border-border bg-background p-3">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0 flex-1 space-y-1">
                      <div className="break-words text-sm font-semibold text-foreground">{title}</div>
                      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                        {source ? <span className="break-words">{source}</span> : null}
                        {stage ? <span className="rounded-full bg-secondary px-2 py-0.5">{stage}</span> : null}
                        {urgencyLabel && urgencyLabel !== 'N/A' ? <span>Urgency {urgencyLabel}</span> : null}
                      </div>
                    </div>
                    {sourceUrl ? (
                      <a href={sourceUrl} target="_blank" rel="noreferrer" className="shrink-0 text-muted-foreground hover:text-foreground">
                        <ExternalLink className="h-4 w-4" />
                      </a>
                    ) : null}
                  </div>
                  {painPoints.length > 0 ? (
                    <div className="mt-2 flex flex-wrap gap-2">
                      {painPoints.map((pain) => (
                        <span key={pain} className="rounded-full bg-secondary px-2 py-1 text-[11px] text-foreground">
                          {pain}
                        </span>
                      ))}
                    </div>
                  ) : null}
                </div>
              );
            })}
          </div>
        </div>
      ) : null}
    </div>
  );
}

function GrowthResearchBody({
  card,
  onOpenArtifact,
}: {
  card: RuntimeExtAppCard;
  onOpenArtifact?: (artifact: ParsedArtifactPayload) => void;
}) {
  const query = String(card.payload?.query || '').trim();
  const rowCount = Number(card.payload?.rowCount || 0);
  const topCompanies = Array.isArray(card.payload?.topCompanies)
    ? (card.payload.topCompanies as Array<Record<string, unknown>>)
    : [];
  const artifactPayloads = artifactPayloadsFromCard(card);

  return (
    <div className="space-y-3">
      {artifactPayloads.map((artifact) => (
        <ArtifactPreviewCard
          key={`${artifact.identifier || artifact.id || artifact.title}:${artifact.type}`}
          artifact={artifact}
          status={card.status}
          onOpenArtifact={onOpenArtifact}
        />
      ))}
      <div className="min-w-0 rounded-xl border border-border bg-background p-3">
        <div className="flex items-center justify-between gap-3">
          <div className="min-w-0 flex-1">
            <div className="text-sm font-semibold text-foreground">Signal Research</div>
            <p className="mt-1 text-xs text-muted-foreground">{rowCount} companie(s) researched</p>
          </div>
          <span className="shrink-0 rounded-full bg-secondary px-2 py-1 text-xs text-foreground">Research</span>
        </div>
        {query ? <p className="mt-2 break-words text-sm text-foreground">{query}</p> : null}
      </div>
      {topCompanies.length > 0 ? (
        <div className="grid grid-cols-1 gap-2">
          {topCompanies.slice(0, 4).map((item, index) => {
            const name = String(item.companyName || `Company ${index + 1}`).trim();
            const score = item.icpFitScore != null ? String(item.icpFitScore) : '';
            const reasoning = String(item.fitReasoning || '').trim();
            const website = String(item.website || '').trim();
            return (
              <div key={`${name}:${index}`} className="min-w-0 rounded-xl border border-border bg-background p-3">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0 flex-1">
                    <div className="break-words text-sm font-semibold text-foreground">{name}</div>
                    {website ? <div className="truncate text-xs text-muted-foreground">{website}</div> : null}
                  </div>
                  {score ? <span className="shrink-0 rounded-full bg-secondary px-2 py-1 text-xs text-foreground">ICP {score}</span> : null}
                </div>
                {reasoning ? <p className="mt-2 break-words text-xs text-muted-foreground">{reasoning}</p> : null}
              </div>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}

function GrowthExperimentSummaryBody({ card }: { card: RuntimeExtAppCard }) {
  const experimentName = String(card.payload?.experimentName || '').trim();
  const hypothesis = String(card.payload?.hypothesis || '').trim();
  const insights = Array.isArray(card.payload?.insights)
    ? (card.payload?.insights as unknown[]).map((item) => String(item || '').trim()).filter(Boolean)
    : [];
  const summaryMetrics: Array<{ label: string; value: string }> = [
    { label: 'Conversion score', value: card.payload?.conversionScore != null ? String(card.payload.conversionScore) : '' },
    { label: 'Open rate', value: card.payload?.openRate != null ? `${Math.round(Number(card.payload.openRate) * 100)}%` : '' },
    { label: 'Click rate', value: card.payload?.clickRate != null ? `${Math.round(Number(card.payload.clickRate) * 100)}%` : '' },
    { label: 'Reply rate', value: card.payload?.replyRate != null ? `${Math.round(Number(card.payload.replyRate) * 100)}%` : '' },
    { label: 'Best platform', value: String(card.payload?.topPlatform || '').trim() },
    { label: 'Best persona', value: String(card.payload?.topPersona || '').trim() },
    { label: 'Best region', value: String(card.payload?.topRegion || '').trim() },
  ].filter((metric) => metric.value.trim() !== '');

  return (
    <div className="space-y-3">
      {experimentName || hypothesis ? (
        <div className="rounded-xl border border-border bg-background p-3">
          {experimentName ? <div className="text-sm font-semibold text-foreground">{experimentName}</div> : null}
          {hypothesis ? <p className="mt-1 text-xs text-muted-foreground">{hypothesis}</p> : null}
        </div>
      ) : null}
      {summaryMetrics.length > 0 ? (
        <div className="grid gap-2 sm:grid-cols-2">
          {summaryMetrics.map((metric) => (
            <div key={metric.label} className="rounded-xl border border-border bg-background px-3 py-2">
              <div className="text-[11px] uppercase tracking-wide text-muted-foreground">{metric.label}</div>
              <div className="text-sm font-medium text-foreground">{metric.value}</div>
            </div>
          ))}
        </div>
      ) : null}
      {insights.length > 0 ? (
        <div className="rounded-xl border border-border bg-background p-3">
          <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Top insights</div>
          <div className="space-y-2">
            {insights.map((insight, index) => (
              <div key={`${index}:${insight.slice(0, 24)}`} className="flex items-start gap-2 text-sm text-foreground">
                <Sparkles className="mt-0.5 h-3.5 w-3.5 text-amber-600" />
                <span>{insight}</span>
              </div>
            ))}
          </div>
        </div>
      ) : null}
    </div>
  );
}

function GrowthContentChainBody({
  card,
  onOpenArtifact,
}: {
  card: RuntimeExtAppCard;
  onOpenArtifact?: (artifact: ParsedArtifactPayload) => void;
}) {
  const topic = String(card.payload?.topic || '').trim();
  const artifactName = String(card.payload?.artifactName || '').trim();
  const artifactId = String(card.payload?.artifactId || '').trim();
  const summary = String(card.payload?.summary || card.description || '').trim();
  const markdownArtifact = card.payload?.markdownArtifact && typeof card.payload.markdownArtifact === 'object'
    ? card.payload.markdownArtifact as Record<string, unknown>
    : null;
  const markdownTitle = String(markdownArtifact?.title || '').trim();
  const platforms = Array.isArray(card.payload?.platforms)
    ? (card.payload.platforms as unknown[]).map((item) => String(item || '').trim()).filter(Boolean)
    : [];
  const platformOutputs = Array.isArray(card.payload?.platformOutputs)
    ? (card.payload.platformOutputs as Array<Record<string, unknown>>)
    : [];
  const artifactPayloads = artifactPayloadsFromCard(card);

  return (
    <div className="space-y-3">
      {artifactPayloads.map((artifact) => (
        <ArtifactPreviewCard
          key={`${artifact.identifier || artifact.id || artifact.title}:${artifact.type}`}
          artifact={artifact}
          status={card.status}
          onOpenArtifact={onOpenArtifact}
        />
      ))}
      {(topic || artifactName || artifactId) ? (
        <div className="rounded-xl border border-border bg-background p-3">
          {topic ? <div className="text-sm font-semibold text-foreground">{topic}</div> : null}
          {artifactName ? <p className="mt-1 text-xs text-muted-foreground">{artifactName}</p> : null}
          {markdownArtifact ? (
            <p className="mt-2 text-xs font-medium text-foreground">
              Markdown artifact ready{markdownTitle ? `: ${markdownTitle}` : ''}
            </p>
          ) : null}
          {artifactId ? <p className="mt-2 font-mono text-[11px] text-muted-foreground">{artifactId}</p> : null}
        </div>
      ) : null}
      {summary ? (
        <div className="rounded-xl border border-border bg-background p-3">
          <p className="text-sm text-foreground">{summary}</p>
        </div>
      ) : null}
      {platforms.length > 0 ? (
        <div className="flex flex-wrap gap-2 text-xs">
          {platforms.map((platform) => (
            <span key={platform} className="rounded-full bg-secondary px-2 py-1 text-foreground">
              {platform.replace(/_/g, ' ')}
            </span>
          ))}
        </div>
      ) : null}
      {platformOutputs.length > 0 ? (
        <div className="grid gap-2 sm:grid-cols-2">
          {platformOutputs.map((item, index) => {
            const platform = String(item.platform || `Platform ${index + 1}`).replace(/_/g, ' ').trim();
            const title = String(item.title || '').trim();
            const format = String(item.format || '').trim();
            return (
              <div key={`${platform}:${index}`} className="rounded-xl border border-border bg-background p-3">
                <div className="text-[11px] uppercase tracking-wide text-muted-foreground">{platform}</div>
                {title ? <div className="mt-1 text-sm font-medium text-foreground">{title}</div> : null}
                {format ? <div className="mt-1 text-xs text-muted-foreground">{format}</div> : null}
              </div>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}

function GrowthSegmentCompareBody({ card }: { card: RuntimeExtAppCard }) {
  const segments = Array.isArray(card.payload?.segments)
    ? (card.payload?.segments as Array<Record<string, unknown>>)
    : [];
  if (segments.length === 0) return null;
  return (
    <div className="grid gap-2 sm:grid-cols-2">
      {segments.map((segment, index) => (
        <div key={`${String(segment.label || 'segment')}:${index}`} className="rounded-xl border border-border bg-background p-3">
          <div className="text-sm font-semibold text-foreground">{String(segment.label || `Segment ${index + 1}`)}</div>
          <div className="mt-1 text-xs text-muted-foreground">{String(segment.summary || '').trim()}</div>
        </div>
      ))}
    </div>
  );
}

function GrowthAnalysisReportBody({ card }: { card: RuntimeExtAppCard }) {
  const summary = String(card.payload?.summary || card.description || '').trim();
  const recommendations = Array.isArray(card.payload?.recommendations)
    ? (card.payload?.recommendations as unknown[]).map((item) => String(item || '').trim()).filter(Boolean)
    : [];
  return (
    <div className="space-y-3">
      {summary ? (
        <div className="rounded-xl border border-border bg-background p-3">
          <div className="text-sm text-foreground">{summary}</div>
        </div>
      ) : null}
      {recommendations.length > 0 ? (
        <div className="rounded-xl border border-border bg-background p-3">
          <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Recommended next moves</div>
          <div className="space-y-2">
            {recommendations.map((item) => (
              <div key={item} className="flex items-start gap-2 text-sm text-foreground">
                <Check className="mt-0.5 h-3.5 w-3.5 text-emerald-600" />
                <span>{item}</span>
              </div>
            ))}
          </div>
        </div>
      ) : null}
    </div>
  );
}

function FirstTaskLauncherBody({ card, onSendPrompt }: { card: RuntimeExtAppCard; onSendPrompt?: (prompt: string) => void }) {
  const suggestions = Array.isArray(card.payload?.suggestions) ? (card.payload.suggestions as Array<{ label: string; prompt: string; description?: string }>) : [];
  if (suggestions.length === 0) return null;
  return (
    <div className="space-y-3">
      <div className="rounded-xl border border-border bg-background p-3">
        <div className="mb-1 text-sm font-semibold text-foreground">Choose your first task</div>
        <p className="mb-3 text-xs text-muted-foreground">Pick the first thing you want Stimulir to do for you.</p>
        <div className="grid gap-2 md:grid-cols-3">
          {suggestions.map((item) => (
            <button
              key={item.label}
              type="button"
              onClick={() => onSendPrompt?.(item.prompt)}
              disabled={!onSendPrompt}
              className="rounded-2xl border border-border bg-card p-4 text-left transition-colors hover:border-primary/35 hover:bg-secondary/30 disabled:cursor-not-allowed disabled:opacity-60"
            >
              <p className="text-sm font-semibold text-foreground">{item.label}</p>
              {item.description ? <p className="mt-1 text-xs text-muted-foreground">{item.description}</p> : null}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

function EmbeddedCardBody({
  card,
  onDraftChange,
  onPersistField,
  onSendPrompt,
  onOpenArtifact,
  onStatusChange,
}: {
  card: RuntimeExtAppCard;
  onDraftChange: (card: RuntimeExtAppCard, fieldId: string, value: string) => void;
  onPersistField: (card: RuntimeExtAppCard, fieldId: string, value: string) => void;
  onSendPrompt?: (prompt: string) => void;
  onOpenArtifact?: (artifact: ParsedArtifactPayload) => void;
  onStatusChange?: (card: RuntimeExtAppCard, status: RuntimeExtAppCard['status']) => void;
}) {
  const sections = Array.isArray(card.sections) ? card.sections : [];
  return (
    <div className="space-y-3">
      {card.type === 'task_detail_edit' ? <TaskDetailEditBody card={card} /> : null}
      {card.type === 'batch_approval_summary' ? <BatchApprovalSummaryBody card={card} /> : null}
      {card.type === 'sync_status' ? <SyncStatusBody card={card} /> : null}
      {card.type === 'worker_dispatch_progress' ? <WorkerDispatchProgressBody card={card} onOpenArtifact={onOpenArtifact} /> : null}
      {card.type === 'choreo_orchestrate_plan' ? (
        <ChoreoOrchestratePlanBody
          card={card}
          onOpenArtifact={onOpenArtifact}
          onEffectiveStatusChange={(status) => onStatusChange?.(card, status)}
        />
      ) : null}
      {card.type === 'growth_content_chain' ? <GrowthContentChainBody card={card} onOpenArtifact={onOpenArtifact} /> : null}
      {card.type === 'growth_research' ? <GrowthResearchBody card={card} onOpenArtifact={onOpenArtifact} /> : null}
      {card.type === 'growth_overview' ? <GrowthOverviewBody card={card} /> : null}
      {card.type === 'growth_radar_results' ? <GrowthRadarResultsBody card={card} onOpenArtifact={onOpenArtifact} /> : null}
      {card.type === 'growth_signal_grid' ? (
        <div className="space-y-3">
          {artifactPayloadsFromCard(card).map((artifact) => (
            <ArtifactPreviewCard
              key={`${artifact.identifier || artifact.id || artifact.title}:${artifact.type}`}
              artifact={artifact}
              status={card.status}
              onOpenArtifact={onOpenArtifact}
            />
          ))}
        </div>
      ) : null}
      {card.type === 'growth_experiment_summary' ? <GrowthExperimentSummaryBody card={card} /> : null}
      {card.type === 'growth_segment_compare' ? <GrowthSegmentCompareBody card={card} /> : null}
      {card.type === 'growth_analysis_report' ? <GrowthAnalysisReportBody card={card} /> : null}
      {card.type === 'api_keys_table' ? (
        <AccessKeysTable {...(card.payload as unknown as AccessKeysTableProps)} />
      ) : null}
      {card.type === 'api_key_created' ? (
        <AccessKeyRevealOnce {...(card.payload as unknown as AccessKeyRevealOnceProps)} />
      ) : null}
      {card.type === 'api_key_create_form' ? (
        <ApiKeyCreateForm
          {...(card.payload as unknown as ApiKeyCreateFormProps)}
          invocationId={card.invocationId}
          cardId={card.cardId}
          scope={card.scope}
          minted={readPersistedMinted(card.payload)}
        />
      ) : null}
      {card.type === 'byok_grid' ? (
        <BYOKGrid {...(card.payload as unknown as BYOKGridProps)} />
      ) : null}
      {card.type === 'byok_add_form' ? (
        <BYOKAddForm
          {...(card.payload as unknown as BYOKAddFormProps)}
          invocationId={card.invocationId}
          cardId={card.cardId}
          scope={card.scope}
          stored={readPersistedStored(card.payload)}
        />
      ) : null}
      {card.type === 'deployment_modes_overview' ? (
        <DeploymentModesOverview compact />
      ) : null}
      {card.type === 'usage_chart' ? (
        <UsageChart {...(card.payload as unknown as UsageChartProps)} />
      ) : null}
      {card.type === 'usage_table' ? (
        <UsageTable {...(card.payload as unknown as UsageTableProps)} />
      ) : null}
      {card.type === 'first_task_launcher' ? <FirstTaskLauncherBody card={card} onSendPrompt={onSendPrompt} /> : null}
      {sections.map((section) => (
        <CollapsibleSection key={section.id} section={section}>
          {section.kind === 'form'
            ? <FormSection card={card} section={section} onDraftChange={onDraftChange} onPersistField={onPersistField} />
            : <SummarySection section={section} />
          }
        </CollapsibleSection>
      ))}
    </div>
  );
}

interface SingleCardProps {
  card: RuntimeExtAppCard;
  busy: boolean;
  suppressActions?: boolean;
  onDismiss: (card: RuntimeExtAppCard) => void;
  onDraftChange: (card: RuntimeExtAppCard, fieldId: string, value: string) => void;
  onPersistField: (card: RuntimeExtAppCard, fieldId: string, value: string) => void;
  onAction: (card: RuntimeExtAppCard, action: ExtAppAction) => void;
  onSendPrompt?: (prompt: string) => void;
  onOpenArtifact?: (artifact: ParsedArtifactPayload) => void;
  onStatusChange?: (card: RuntimeExtAppCard, status: RuntimeExtAppCard['status']) => void;
}

function SingleCard({ card, busy, suppressActions = false, onDismiss, onDraftChange, onPersistField, onAction, onSendPrompt, onOpenArtifact, onStatusChange }: SingleCardProps) {
  const Icon = cardIcon(card);
  const actions = fallbackActions(card);
  const description = cardDescription(card);
  const canDismiss = !suppressActions;
  const showActions = !suppressActions && !isTerminalStatus(card.status) && actions.length > 0;
  const provider = String(card.payload?.provider || '').trim();
  const providerLabel = provider ? provider.replace(/[_-]/g, ' ').replace(/\b\w/g, (m) => m.toUpperCase()) : '';
  const providerIcon = getProviderIcon(provider);
  const [providerIconFailed, setProviderIconFailed] = useState(false);
  const operation = String(card.payload?.operation || '').trim();
  const toneClass = card.type === 'integration_disconnect'
    ? 'bg-[hsl(var(--chat-warn-soft,30_70%_95%))] border-[hsl(var(--chat-warn,28_70%_55%))]/25'
    : 'bg-[hsl(var(--chat-bg,30_25%_98%))]';

  useEffect(() => {
    setProviderIconFailed(false);
  }, [providerIcon]);

  return (
    <div className={cn('rounded-2xl border border-[hsl(var(--chat-border,30_15%_90%))] p-4 shadow-[var(--chat-shadow-sm)]', toneClass)}>
      <div className="flex items-start justify-between gap-3">
        <div className="flex min-w-0 items-start gap-3">
          <div className="mt-0.5 flex h-10 w-10 items-center justify-center overflow-hidden rounded-xl bg-primary/10 text-primary">
            {card.type === 'integration_connect' && providerIcon && !providerIconFailed ? (
              <img
                src={providerIcon}
                alt={provider}
                className="h-6 w-6 object-contain"
                onError={() => setProviderIconFailed(true)}
              />
            ) : null}
            {!(card.type === 'integration_connect' && providerIcon && !providerIconFailed) ? <Icon className="h-5 w-5" /> : null}
          </div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-sm font-semibold text-foreground">{card.title}</h3>
              <span className={cn('rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide', statusBadgeClass(card.status))}>
                {card.status.replace('_', ' ')}
              </span>
              {card.version ? <span className="text-[10px] uppercase tracking-wide text-muted-foreground">v{card.version}</span> : null}
            </div>
            {description ? <p className="mt-1 text-sm text-muted-foreground">{description}</p> : null}
            {card.type === 'integration_disconnect' && providerLabel ? (
              <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                <span className="rounded-full bg-background/70 px-2 py-1">Provider: {providerLabel}</span>
                <span className="rounded-full bg-background/70 px-2 py-1">{operation === 'cancel_pending_connect' ? 'Cancel pending connect' : 'Disconnect active integration'}</span>
              </div>
            ) : null}
          </div>
        </div>
        {canDismiss ? (
          <button
            type="button"
            onClick={() => onDismiss(card)}
            disabled={busy}
            className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-border bg-background text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground disabled:cursor-not-allowed disabled:opacity-60"
            aria-label={`Dismiss ${card.title}`}
          >
            <X className="h-4 w-4" />
          </button>
        ) : null}
      </div>

      <div className="mt-4">
        <EmbeddedCardBody
          card={card}
          onDraftChange={onDraftChange}
          onPersistField={onPersistField}
          onSendPrompt={onSendPrompt}
          onOpenArtifact={onOpenArtifact}
          onStatusChange={onStatusChange}
        />
      </div>

      {showActions ? (
        <div className="mt-4 flex flex-wrap items-center gap-2">
          {actions.map((action) => (
            <button
              key={action.id}
              type="button"
              onClick={() => onAction(card, action)}
              disabled={busy || action.disabled}
              className={cn(
                'inline-flex items-center gap-2 rounded-xl px-3 py-2 text-sm font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-60',
                actionButtonClass(action.kind),
              )}
            >
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : action.kind === 'external' ? <ExternalLink className="h-4 w-4" /> : action.kind === 'primary' ? <Check className="h-4 w-4" /> : <RefreshCw className="h-4 w-4" />}
              {action.label}
            </button>
          ))}
          {card.resumeToken ? <span className="text-xs text-muted-foreground">Resume token: {card.resumeToken}</span> : null}
        </div>
      ) : null}
    </div>
  );
}

interface CardChainGroupProps {
  cards: RuntimeExtAppCard[];
  chainId: string;
  busyKeys: Record<string, boolean>;
  onDismiss: (card: RuntimeExtAppCard) => void;
  onDraftChange: (card: RuntimeExtAppCard, fieldId: string, value: string) => void;
  onPersistField: (card: RuntimeExtAppCard, fieldId: string, value: string) => void;
  onAction: (card: RuntimeExtAppCard, action: ExtAppAction) => void;
  onSendPrompt?: (prompt: string) => void;
  onOpenArtifact?: (artifact: ParsedArtifactPayload) => void;
  onStatusChange?: (card: RuntimeExtAppCard, status: RuntimeExtAppCard['status']) => void;
}

function CardChainGroup({ cards, chainId, busyKeys, onDismiss, onDraftChange, onPersistField, onAction, onSendPrompt, onOpenArtifact, onStatusChange }: CardChainGroupProps) {
  const sortedCards = useMemo(() => [...cards].sort((a, b) => stepNumber(a) - stepNumber(b) || a.cardId.localeCompare(b.cardId)), [cards]);
  const activeIndex = useMemo(() => {
    const idx = sortedCards.findIndex((card) => !isTerminalStatus(card.status));
    return idx >= 0 ? idx : sortedCards.length - 1;
  }, [sortedCards]);

  return (
    <div className="rounded-2xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-bg,30_25%_98%))] p-4 shadow-[var(--chat-shadow-sm)]">
      <div className="mb-3 flex items-center gap-2">
        <div className="flex h-5 w-5 items-center justify-center rounded-md bg-primary/10 text-primary">
          <Workflow className="h-3.5 w-3.5" />
        </div>
        <span className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Multi-step flow</span>
        <span className="text-xs text-muted-foreground/60">{sortedCards.filter((card) => isTerminalStatus(card.status)).length}/{sortedCards.length} complete</span>
      </div>
      <div className="flex flex-col">
        <AnimatePresence initial={false}>
          {sortedCards.map((card, index) => {
            const key = runtimeCardKey(card);
            const busy = Boolean(busyKeys[key]);
            const isCompleted = isTerminalStatus(card.status);
            const isActive = index === activeIndex;
            const isLast = index === sortedCards.length - 1;
            return (
              <motion.div key={key} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -8 }} transition={{ duration: 0.2, ease: 'easeOut' }} className="flex gap-3">
                <div className="flex flex-col items-center">
                  <div
                    className={cn(
                      'flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold transition-colors',
                      isCompleted && card.status === 'complete'
                        ? 'bg-emerald-500 text-white'
                        : isCompleted && card.status === 'failed'
                          ? 'bg-rose-500 text-white'
                          : isCompleted
                            ? 'bg-slate-400 text-white'
                            : isActive
                              ? 'bg-primary text-primary-foreground ring-2 ring-primary'
                              : 'bg-secondary text-muted-foreground',
                    )}
                  >
                    {isCompleted && card.status === 'complete' ? <Check className="h-3.5 w-3.5" /> : isCompleted && card.status === 'failed' ? <X className="h-3.5 w-3.5" /> : index + 1}
                  </div>
                  {!isLast ? <div className={cn('mt-1 w-0 grow border-l-2', isCompleted ? 'border-primary/30' : 'border-border')} style={{ minHeight: 16 }} /> : null}
                </div>
                <div className={cn('mb-3 min-w-0 flex-1 transition-opacity', isCompleted && !isActive ? 'opacity-60' : 'opacity-100')}>
                  <SingleCard
                    card={card}
                    busy={busy}
                    suppressActions={!isActive}
                    onDismiss={onDismiss}
                    onDraftChange={onDraftChange}
                    onPersistField={onPersistField}
                    onAction={onAction}
                    onSendPrompt={onSendPrompt}
                    onOpenArtifact={onOpenArtifact}
                    onStatusChange={onStatusChange}
                  />
                </div>
              </motion.div>
            );
          })}
        </AnimatePresence>
      </div>
    </div>
  );
}

interface CardGroup {
  type: 'single' | 'chain';
  chainId: string | null;
  cards: RuntimeExtAppCard[];
  sortKey: string;
}

function groupCardsByChain(cards: RuntimeExtAppCard[]): CardGroup[] {
  const chainMap = new Map<string, RuntimeExtAppCard[]>();
  const singles: RuntimeExtAppCard[] = [];
  for (const card of cards) {
    if (card.chainId) {
      const group = chainMap.get(card.chainId) || [];
      group.push(card);
      chainMap.set(card.chainId, group);
    } else {
      singles.push(card);
    }
  }
  const groups: CardGroup[] = [];
  for (const [chainId, chainCards] of chainMap.entries()) {
    groups.push({ type: 'chain', chainId, cards: chainCards, sortKey: chainCards[0]?.title || chainId });
  }
  for (const card of singles) {
    groups.push({ type: 'single', chainId: null, cards: [card], sortKey: card.title });
  }
  groups.sort((a, b) => a.sortKey.localeCompare(b.sortKey));
  return groups;
}

export function ExtAppCardHost({
  cards,
  className,
  onSendPrompt,
  onCardsChange,
  onOpenArtifact,
}: {
  cards: RuntimeExtAppCard[];
  className?: string;
  onSendPrompt?: (prompt: string) => void;
  onCardsChange?: (cards: RuntimeExtAppCard[]) => void;
  onOpenArtifact?: (artifact: ParsedArtifactPayload) => void;
}) {
  const navigate = useNavigate();
  const { addToast } = useToast();
  const [localCards, setLocalCards] = useState<RuntimeExtAppCard[]>(cards);
  const [busyKeys, setBusyKeys] = useState<Record<string, boolean>>({});
  const [cardLocks, setCardLocks] = useState<Record<string, RuntimeExtAppCard | null>>({});
  const processedOauthEventIdsRef = useRef<Set<string>>(new Set());

  const applyCardLocks = (nextCards: RuntimeExtAppCard[], locks: Record<string, RuntimeExtAppCard | null>): RuntimeExtAppCard[] => {
    const mapped = new Map(nextCards.map((card) => [runtimeCardKey(card), card]));
    for (const [key, value] of Object.entries(locks)) {
      if (value === null) {
        mapped.delete(key);
      } else {
        mapped.set(key, value);
      }
    }
    return Array.from(mapped.values());
  };

  const commitLocalCards = (
    updater: (prev: RuntimeExtAppCard[]) => RuntimeExtAppCard[],
  ): void => {
    setLocalCards((prev) => {
      const nextCards = updater(prev);
      onCardsChange?.(nextCards);
      return nextCards;
    });
  };

  useEffect(() => {
    if (cards.length === 0) {
      setLocalCards(applyCardLocks([], cardLocks));
      return;
    }
    setLocalCards((prev) => applyCardLocks(mergeLocalCardsWithIncoming(prev, cards), cardLocks));
  }, [cards, cardLocks]);

  const applyUiActions = (response: CapabilityExecuteResponse) => {
    for (const action of response.result.uiActions || []) {
      if (action.type === 'toast' && action.message) addToast(action.message, action.tone || 'info');
      if (action.type === 'navigate' && action.path) navigate(action.path);
      if (action.type === 'refresh' && Array.isArray(action.targets) && action.targets.length > 0) {
        window.dispatchEvent(new CustomEvent(CAPABILITY_REFRESH_EVENT, { detail: { targets: action.targets } }));
      }
    }
  };

  const updateBusy = (card: RuntimeExtAppCard, busy: boolean) => {
    const key = runtimeCardKey(card);
    setBusyKeys((prev) => ({ ...prev, [key]: busy }));
  };

  const replaceFromResponse = (card: RuntimeExtAppCard, response: CapabilityExecuteResponse) => {
    const nextCards = toRuntimeExtAppCards(response, card.scope);
    const key = runtimeCardKey(card);
    commitLocalCards((prev) => {
      const remaining = prev.filter((item) => runtimeCardKey(item) !== runtimeCardKey(card));
      const merged = nextCards.length > 0 ? mergeRuntimeExtAppCards(remaining, nextCards) : remaining;
      return applyCardLocks(merged, cardLocks);
    });
    if (nextCards.length === 0) {
      setCardLocks((prev) => ({ ...prev, [key]: null }));
    } else if (nextCards.some((item) => runtimeCardKey(item) === key && isTerminalStatus(item.status))) {
      const locked = nextCards.find((item) => runtimeCardKey(item) === key) || null;
      setCardLocks((prev) => ({ ...prev, [key]: locked }));
    }
  };

  const emitUiEvent = async (card: RuntimeExtAppCard, action: ExtAppAction, payload?: Record<string, unknown>) => {
    const response = await capabilitiesApi.uiEvent({
      invocationId: card.invocationId,
      scope: card.scope,
      eventType: action.eventType,
      cardId: card.cardId,
      actionId: action.id,
      instanceId: card.instanceId || undefined,
      payload: payload || action.payload || {},
    });
    applyUiActions(response);
    replaceFromResponse(card, response);
    return response;
  };

  useEffect(() => {
    const matchesIntegrationCard = (card: RuntimeExtAppCard, payload: OAuthEventPayload) => {
      if (card.type !== 'integration_connect') return false;
      const provider = String(card.payload?.provider || '').trim().toLowerCase();
      const eventProvider = String(payload.provider || '').trim().toLowerCase();
      if (provider && eventProvider && provider !== eventProvider) return false;
      const cardBusinessProfileId = String(card.payload?.businessProfileId || '').trim();
      const eventBusinessProfileId = String(payload.business_profile_id || '').trim();
      if (cardBusinessProfileId && eventBusinessProfileId && cardBusinessProfileId !== eventBusinessProfileId) return false;
      return true;
    };

    const processOAuthEvent = async (payload: OAuthEventPayload | null) => {
      if (!payload || !isFreshOAuthEvent(payload)) return;
      if (payload.event_id && readLastHandledOAuthEventId() === payload.event_id) return;
      if (payload.event_id && processedOauthEventIdsRef.current.has(payload.event_id)) return;
      const matchingCards = localCards.filter((card) => matchesIntegrationCard(card, payload));
      if (matchingCards.length === 0) return;
      if (payload.event_id) processedOauthEventIdsRef.current.add(payload.event_id);
      for (const card of matchingCards) {
        updateBusy(card, true);
        try {
          const response = await capabilitiesApi.uiEvent({
            invocationId: card.invocationId,
            scope: card.scope,
            eventType: 'oauth_callback',
            cardId: card.cardId,
            instanceId: card.instanceId || undefined,
            payload: {
              status: payload.type === 'OAUTH_SUCCESS' || payload.type === 'MCP_OAUTH_SUCCESS' ? 'success' : 'error',
              provider: payload.provider,
              source: payload.source,
              businessProfileId: payload.business_profile_id,
              connectionId: payload.connection_id,
              eventId: payload.event_id,
              error: payload.error,
            },
          });
          applyUiActions(response);
          replaceFromResponse(card, response);
        } catch (error: any) {
          addToast(error?.response?.data?.detail || error?.message || 'Failed to resume OAuth flow.', 'error');
        } finally {
          updateBusy(card, false);
        }
      }
      if (payload.event_id) markOAuthEventHandled(payload.event_id);
    };

    void processOAuthEvent(readLatestOAuthEvent());
    const onStorage = (event: StorageEvent) => {
      if (event.key !== OAUTH_EVENT_KEY) return;
      void processOAuthEvent(readOAuthEvent(event.newValue));
    };
    const onMessage = (event: MessageEvent) => {
      if (event.origin !== window.location.origin) return;
      const data = event.data || {};
      const type = String(data.type || '').trim();
      if (type !== 'OAUTH_SUCCESS' && type !== 'OAUTH_ERROR' && type !== 'MCP_OAUTH_SUCCESS' && type !== 'MCP_OAUTH_ERROR') return;
      void processOAuthEvent({
        type: type as OAuthEventPayload['type'],
        event_id: String(data.event_id || `ext-app-${Date.now()}`),
        emitted_at: new Date().toISOString(),
        source: data.source,
        provider: data.provider,
        connection_id: data.connectionId || data.connection_id,
        business_profile_id: data.businessProfileId || data.business_profile_id,
        error: data.error,
      });
    };
    window.addEventListener('storage', onStorage);
    window.addEventListener('message', onMessage);
    return () => {
      window.removeEventListener('storage', onStorage);
      window.removeEventListener('message', onMessage);
    };
  }, [addToast, localCards, navigate]);

  const handleDismiss = async (card: RuntimeExtAppCard) => {
    updateBusy(card, true);
    try {
      const response = await capabilitiesApi.uiEvent({
        invocationId: card.invocationId,
        scope: card.scope,
        eventType: 'dismiss',
        cardId: card.cardId,
        instanceId: card.instanceId || undefined,
      });
      applyUiActions(response);
      const key = runtimeCardKey(card);
      setCardLocks((prev) => ({ ...prev, [key]: null }));
      commitLocalCards((prev) => prev.filter((item) => runtimeCardKey(item) !== key));
    } catch (error: any) {
      addToast(error?.response?.data?.detail || error?.message || 'Failed to dismiss card.', 'error');
    } finally {
      updateBusy(card, false);
    }
  };

  const handlePersistField = async (card: RuntimeExtAppCard, fieldId: string, value: string) => {
    try {
      await emitUiEvent(card, { id: `field:${fieldId}`, label: 'Persist field', kind: 'secondary', eventType: 'change' }, { fieldId, value });
    } catch (error: any) {
      addToast(error?.response?.data?.detail || error?.message || 'Failed to save draft state.', 'error');
    }
  };

  const handleAction = async (card: RuntimeExtAppCard, action: ExtAppAction) => {
    const nextPayload = {
      ...(action.payload || {}),
      values: readDraftValues(card),
    };
    const capabilityKey = String((action.payload as Record<string, unknown> | undefined)?.capabilityKey || '').trim();
    updateBusy(card, true);
    try {
      if (action.confirmText && !window.confirm(action.confirmText)) return;
      if (card.type === 'business_profile_confirm' && action.eventType === 'submit') {
        const draftValues = readDraftValues(card);
        const profileId = String(card.payload?.profileId || card.payload?.id || card.scope.businessProfileId || '').trim();
        const name = String(draftValues.name ?? card.payload?.name ?? '').trim();
        const industry = String(draftValues.industry ?? card.payload?.industry ?? '').trim();
        const metadata = {
          ...(typeof card.payload?.metadata === 'object' && card.payload?.metadata ? (card.payload.metadata as Record<string, unknown>) : {}),
          setup_draft: false,
          onboarding_status: 'confirmed',
        };
        const capabilityKey = profileId ? 'update_business_profile' : 'create_business_profile';
        const response = await capabilitiesApi.execute({
          key: capabilityKey,
          scope: card.scope,
          args: {
            ...(profileId ? { profileId } : {}),
            name,
            industry: industry || undefined,
            metadata,
            returnCard: true,
            returnCardInvocationId: card.invocationId,
          },
          confirmed: true,
        });
        applyUiActions(response);
        const originalKey = runtimeCardKey(card);
        setCardLocks((prev) => ({ ...prev, [originalKey]: null }));
        replaceFromResponse(card, response);
        return;
      }
      if ((card.type === 'pending_confirmation' || card.type === 'integration_disconnect' || card.requiresConfirmation) && action.eventType === 'submit') {
        const response = await capabilitiesApi.confirm({
          invocationId: card.invocationId,
          scope: card.scope,
        });
        applyUiActions(response);
        if (response.result.success && (!response.result.cards || response.result.cards.length === 0)) {
          const providerLabel = String(card.payload?.provider || '').trim().replace(/_/g, ' ').replace(/\b\w/g, (m) => m.toUpperCase());
          const completedCard: RuntimeExtAppCard = {
            ...card,
            status: 'complete',
            description: String(response.result.data?.message || `${card.title} completed.`),
            payload: {
              ...card.payload,
              message: String(response.result.data?.message || `${card.title} completed.`),
            },
            actions: [],
            sections: [
              ...(card.type === 'integration_disconnect'
                ? [
                    {
                      id: 'disconnect-summary',
                      title: 'Connection state',
                      kind: 'summary' as const,
                      items: [
                        { label: 'Provider', value: providerLabel || 'Integration' },
                        {
                          label: 'Operation',
                          value: String(card.payload?.operation || '') === 'cancel_pending_connect' ? 'Pending connection cancelled' : 'Disconnected',
                          tone: 'success' as const,
                        },
                      ],
                    },
                  ]
                : []),
              {
                id: 'confirmation-result',
                title: 'Completed',
                kind: 'summary',
                items: [
                  {
                    label: 'Result',
                    value: String(response.result.data?.message || `${card.title} completed.`),
                    tone: 'success',
                  },
                ],
              },
            ],
          };
          const key = runtimeCardKey(card);
          setCardLocks((prev) => ({ ...prev, [key]: completedCard }));
          commitLocalCards((prev) =>
            applyCardLocks(
              prev.map((item) => (runtimeCardKey(item) === key ? completedCard : item)),
              { ...cardLocks, [key]: completedCard },
            )
          );
          addToast(response.result.data?.message || `${card.title} confirmed.`, 'success');
          return;
        }
        // Lock the original pending card as removed so it doesn't reappear from props
        const originalKey = runtimeCardKey(card);
        setCardLocks((prev) => ({ ...prev, [originalKey]: null }));
        replaceFromResponse(card, response);
        return;
      }
      if (action.kind === 'external' && action.externalUrl) {
        await emitUiEvent(card, action, nextPayload);
        const currentPath = `${window.location.pathname}${window.location.search}${window.location.hash}`;
        storeReturnTo(currentPath);
        const popup = window.open(action.externalUrl, '_blank', 'popup=yes,width=640,height=840');
        if (!popup) window.location.assign(action.externalUrl);
        return;
      }
      if (capabilityKey) {
        const draftArgs =
          nextPayload.values && typeof nextPayload.values === 'object'
            ? (nextPayload.values as Record<string, unknown>)
            : {};
        const capabilityArgs = {
          ...draftArgs,
          ...nextPayload,
        };
        delete (capabilityArgs as Record<string, unknown>).capabilityKey;
        delete (capabilityArgs as Record<string, unknown>).values;
        const response = await capabilitiesApi.execute({
          key: capabilityKey,
          scope: card.scope,
          args: capabilityArgs,
          confirmed: true,
        });
        applyUiActions(response);
        const originalKey = runtimeCardKey(card);
        setCardLocks((prev) => ({ ...prev, [originalKey]: null }));
        replaceFromResponse(card, response);
        if (response.result.success && (!response.result.cards || response.result.cards.length === 0)) {
          addToast(response.result.data?.message || `${card.title} updated.`, 'success');
        }
        return;
      }
      const response = await emitUiEvent(card, action, nextPayload);
      if (response.result.success && (!response.result.cards || response.result.cards.length === 0)) {
        addToast(response.result.data?.message || `${card.title} updated.`, 'success');
      }
    } catch (error: any) {
      addToast(error?.response?.data?.detail || error?.message || `Failed to process ${card.title}.`, 'error');
    } finally {
      updateBusy(card, false);
    }
  };

  const handleDraftChange = (card: RuntimeExtAppCard, fieldId: string, value: string) => {
    setLocalCards((prev) => prev.map((item) => (runtimeCardKey(item) === runtimeCardKey(card) ? withDraftValue(item, fieldId, value) : item)));
  };

  const handleStatusChange = (card: RuntimeExtAppCard, status: RuntimeExtAppCard['status']) => {
    const key = runtimeCardKey(card);
    commitLocalCards((prev) =>
      prev.map((item) =>
        runtimeCardKey(item) === key && item.status !== status
          ? { ...item, status, actions: isTerminalStatus(status) ? [] : item.actions }
          : item,
      ),
    );
  };

  const cardGroups = useMemo(() => groupCardsByChain(localCards), [localCards]);
  if (cardGroups.length === 0) return null;

  return (
    <div className={cn('border-t border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-4 pt-4', className)}>
      <div className="mx-auto flex w-full max-w-3xl flex-col gap-3">
        {cardGroups.map((group) => {
          if (group.type === 'chain' && group.chainId) {
            return (
              <CardChainGroup
                key={`chain:${group.chainId}`}
                cards={group.cards}
                chainId={group.chainId}
                busyKeys={busyKeys}
                onDismiss={handleDismiss}
                onDraftChange={handleDraftChange}
                onPersistField={handlePersistField}
                onAction={handleAction}
                onSendPrompt={onSendPrompt}
                onOpenArtifact={onOpenArtifact}
                onStatusChange={handleStatusChange}
              />
            );
          }
          const card = group.cards[0];
          const key = runtimeCardKey(card);
          return (
            <SingleCard
              key={key}
              card={card}
              busy={Boolean(busyKeys[key])}
              onDismiss={handleDismiss}
              onDraftChange={handleDraftChange}
              onPersistField={handlePersistField}
              onAction={handleAction}
              onSendPrompt={onSendPrompt}
              onOpenArtifact={onOpenArtifact}
              onStatusChange={handleStatusChange}
            />
          );
        })}
      </div>
    </div>
  );
}
