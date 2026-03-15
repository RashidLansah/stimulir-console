import { useCallback, useEffect, useMemo, useRef, useState, type ChangeEvent } from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { Camera, FileText, Image, Plus } from 'lucide-react';
import { AnimatePresence, motion } from 'framer-motion';
import { Beaker, Link2, Radar, Terminal, UserPlus, X } from 'lucide-react';
import apiClient from '@/lib/api/client';
import { capabilitiesApi } from '@/lib/api/capabilities';
import type { OpsDomain } from '../MobileOpsShell';
import type { Task } from '@/components/tasks/TaskCard';
import { TaskDetailPanel, type TaskEditCapabilities, type TaskEditableDraft } from '@/components/tasks/TaskDetailPanel';
import { MobileActionBar } from '../components/MobileActionBar';
import { useToast } from '@/components/ui/toaster';
import { useMobileBasePath } from '../MobileNavContext';
import { parseMobileEntityId, type MobileEntityRef } from '../lib/entity-id';
import { buildGovernCapabilityScope } from '@/lib/capabilities/scope';
import { leadsApi, signalsApi } from '@/lib/api/growth';
import { mapGrowthBoardCardToTask, mapLeadToGrowthBoardCard, mapSignalToGrowthBoardCard } from '@/lib/growth/board-mapper';
import {
  createBankStatementJob,
  ingestBankStatementJob,
  pollUntilTerminal,
  uploadBankStatement,
} from '@/lib/api/bank-statements';
import { useBusiness } from '@/lib/business-context';

function mapTask(raw: any): Task {
  const tags = Array.isArray(raw.tags) ? [...raw.tags] : [];
  return {
    id: raw.id,
    type: raw.task_type,
    summary: raw.summary,
    amount: raw.extracted_data?.amount,
    currency: raw.extracted_data?.currency,
    confidence: raw.confidence_score,
    status: raw.status,
    createdAt: raw.created_at,
    extractedData: raw.extracted_data,
    sourceStatus: raw.source_status || 'active',
    executionMode: raw.execution_mode,
    sessionRecordingUrl: raw.session_recording_url,
    sessionRecordingDuration: raw.session_recording_duration,
    sourceTaskId: raw.source_task_id,
    tags,
    leaseExpiresAt: raw.lease_expires_at,
    leasedBy: raw.leased_by,
  };
}

async function fetchTaskForMobileEntity(entity: MobileEntityRef, opsDomain: OpsDomain): Promise<Task | null> {
  if (!entity.id) return null;

  if (entity.kind === 'growth-signal') {
    const signal = await signalsApi.get(entity.id);
    const card = mapSignalToGrowthBoardCard(signal);
    return mapGrowthBoardCardToTask(card);
  }

  if (entity.kind === 'growth-lead') {
    const lead = await leadsApi.get(entity.id);
    const card = mapLeadToGrowthBoardCard(lead);
    return mapGrowthBoardCardToTask(card);
  }

  try {
    const response = await apiClient.get(`/api/v1/tasks/${entity.id}`);
    return mapTask(response.data);
  } catch (taskError) {
    // Growth task links can arrive as plain signal/lead ids (without growth-signal:/growth-lead: prefixes).
    if (opsDomain !== 'growth') throw taskError;

    try {
      const signal = await signalsApi.get(entity.id);
      const card = mapSignalToGrowthBoardCard(signal);
      return mapGrowthBoardCardToTask(card);
    } catch {
      const lead = await leadsApi.get(entity.id);
      const card = mapLeadToGrowthBoardCard(lead);
      return mapGrowthBoardCardToTask(card);
    }
  }
}

function buildMobileEditCapabilities(
  kind: 'task' | 'growth-signal' | 'growth-lead',
  opsDomain: OpsDomain,
): TaskEditCapabilities {
  if (kind === 'task') {
    if (opsDomain === 'engineering') {
      const engineeringReason = 'Amount and currency are not editable for engineering tasks.';
      return {
        amount: { editable: false, reason: engineeringReason },
        currency: { editable: false, reason: engineeringReason },
      };
    }
    return {};
  }
  if (kind === 'growth-lead') {
    const leadSpecificReason = 'Growth lead edits use lead-specific fields.';
    const financeFieldReason = 'This field is not used for growth leads.';
    return {
      summary: { editable: false, reason: leadSpecificReason },
      vendor: { editable: false, reason: leadSpecificReason },
      description: { editable: false, reason: leadSpecificReason },
      amount: { editable: false, reason: financeFieldReason },
      currency: { editable: false, reason: financeFieldReason },
      category: { editable: false, reason: financeFieldReason },
      date: { editable: false, reason: financeFieldReason },
      invoiceNumber: { editable: false, reason: financeFieldReason },
      dueOn: { editable: false, reason: financeFieldReason },
      tax: { editable: false, reason: financeFieldReason },
      taxCode: { editable: false, reason: financeFieldReason },
      vatNumber: { editable: false, reason: financeFieldReason },
      leadName: { editable: true },
      leadCompany: { editable: true },
      leadTitle: { editable: true },
      leadEmail: { editable: true },
      leadLinkedinUrl: { editable: true },
      leadStage: { editable: true },
      leadNotes: { editable: true },
      reason: leadSpecificReason,
    };
  }
  const signalEditReason = 'Growth signal edits support summary, source, and post context.';
  const readOnlyReason = 'This field is not editable for growth signals.';
  return {
    summary: { editable: true },
    vendor: { editable: true },
    description: { editable: true },
    amount: { editable: false, reason: readOnlyReason },
    currency: { editable: false, reason: readOnlyReason },
    category: { editable: false, reason: readOnlyReason },
    date: { editable: false, reason: readOnlyReason },
    invoiceNumber: { editable: false, reason: readOnlyReason },
    dueOn: { editable: false, reason: readOnlyReason },
    tax: { editable: false, reason: readOnlyReason },
    taxCode: { editable: false, reason: readOnlyReason },
    vatNumber: { editable: false, reason: readOnlyReason },
    leadName: { editable: false, reason: readOnlyReason },
    leadCompany: { editable: false, reason: readOnlyReason },
    leadTitle: { editable: false, reason: readOnlyReason },
    leadEmail: { editable: false, reason: readOnlyReason },
    leadLinkedinUrl: { editable: false, reason: readOnlyReason },
    leadStage: { editable: false, reason: readOnlyReason },
    leadNotes: { editable: false, reason: readOnlyReason },
    reason: signalEditReason,
  };
}

export function MobileTaskDetail({ opsDomain }: { opsDomain: OpsDomain }) {
  const { taskId = '' } = useParams();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const basePath = useMobileBasePath();
  const { addToast } = useToast();
  const { activeProfile } = useBusiness();

  const [task, setTask] = useState<Task | null>(null);
  const [loading, setLoading] = useState(true);
  const askRef = useRef<HTMLInputElement | null>(null);
  const askBarRef = useRef<HTMLDivElement | null>(null);
  const filePickerRef = useRef<HTMLInputElement | null>(null);
  const imagePickerRef = useRef<HTMLInputElement | null>(null);
  const cameraPickerRef = useRef<HTMLInputElement | null>(null);

  const shouldFocusAsk = searchParams.get('ask') === '1';

  const entity = useMemo(() => parseMobileEntityId(taskId), [taskId]);

  useEffect(() => {
    let cancelled = false;
    const run = async () => {
      setLoading(true);
      try {
        const resolved = await fetchTaskForMobileEntity(entity, opsDomain);
        if (cancelled) return;
        setTask(resolved);
      } catch {
        if (cancelled) return;
        setTask(null);
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    if (entity.id) run();
    return () => {
      cancelled = true;
    };
  }, [entity.id, entity.kind, opsDomain]);

  useEffect(() => {
    if (!shouldFocusAsk) return;
    const t = setTimeout(() => askRef.current?.focus(), 80);
    return () => clearTimeout(t);
  }, [shouldFocusAsk]);

  useEffect(() => {
    const el = askBarRef.current;
    if (!el) return;

    const setVar = () => {
      const h = el.getBoundingClientRect().height;
      document.documentElement.style.setProperty('--mobile-ask-h', `${Math.round(h)}px`);
    };
    setVar();

    const ro = new ResizeObserver(() => setVar());
    ro.observe(el);
    window.addEventListener('resize', setVar);
    return () => {
      ro.disconnect();
      window.removeEventListener('resize', setVar);
    };
  }, [task]);

  const canAct = Boolean(task);

  const updateStatus = async (status: Task['status']) => {
    if (!task) return;
    const old = task.status;
    setTask({ ...task, status });
    try {
      if (entity.kind === 'task') {
        if (status === 'approved' || status === 'rejected' || status === 'pending' || status === 'needs_context') {
          const key =
            status === 'approved'
              ? 'approve_task'
              : status === 'rejected'
                ? 'reject_task'
                : status === 'pending'
                  ? 'requeue_task'
                  : 'request_context';
          const response = await capabilitiesApi.execute({
            key,
            scope: buildGovernCapabilityScope({
              businessProfileId: activeProfile?.id || null,
              opsDomain,
              taskId: task.id,
              modeContext: 'task',
            }),
            args:
              status === 'needs_context'
                ? {
                    taskId: task.id,
                    message:
                      opsDomain === 'engineering'
                        ? 'Human review or missing implementation context is required before the agent can continue.'
                        : 'Additional context is required before the agent can continue.',
                  }
                : { taskId: task.id },
            confirmed: true,
          });
          const nextTask = response.result.data?.task;
          if (nextTask) {
            setTask(mapTask(nextTask));
            return;
          }
        }

        const payload: any = { status };
        if (status === 'approved' || status === 'rejected') payload.verified_at = new Date().toISOString();
        if (status === 'pending') payload.verified_at = null;
        await apiClient.put(`/api/v1/tasks/${task.id}`, payload);
        return;
      }

      if (entity.kind === 'growth-signal') {
        if (status === 'approved') {
          await signalsApi.qualify(entity.id);
          addToast('Qualified signal', 'success');
          navigate(-1);
          return;
        }
        if (status === 'rejected') {
          await signalsApi.dismiss(entity.id);
          addToast('Dismissed signal', 'success');
          navigate(-1);
          return;
        }
        // pending/no-op
        return;
      }

      if (entity.kind === 'growth-lead') {
        if (status === 'rejected') {
          await leadsApi.unqualify(entity.id);
          addToast('Unqualified lead', 'success');
          navigate(-1);
          return;
        }
        addToast('Lead status actions not supported here yet', 'info', 1500);
        return;
      }
    } catch {
      setTask((prev) => (prev ? { ...prev, status: old } : prev));
      addToast('Failed to update task', 'error');
    }
  };

  const saveDetails = async (_sourceTask: Task, draft: TaskEditableDraft): Promise<Task | void> => {
    if (!task) return;
    const asNullable = (value: string): string | null => {
      const trimmed = value.trim();
      return trimmed ? trimmed : null;
    };
    const normalizeSignalSource = (value: string): string | null => {
      const trimmed = value.trim().toLowerCase();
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
    };

    if (entity.kind === 'task') {
      const payload: Record<string, unknown> = {
        summary: draft.summary,
        vendor: draft.vendor,
        category: draft.category,
        date: draft.date,
        description: draft.description,
      };
      if (opsDomain !== 'engineering') {
        payload.amount = draft.amount;
        payload.currency = draft.currency;
        payload.invoice_number = draft.invoiceNumber;
        payload.due_on = draft.dueOn;
        payload.tax = draft.tax;
        payload.tax_code = draft.taxCode;
        payload.vat_number = draft.vatNumber;
      }
      const response = await capabilitiesApi.execute({
        key: 'update_task_details',
        scope: buildGovernCapabilityScope({
          businessProfileId: activeProfile?.id || null,
          opsDomain,
          taskId: task.id,
          modeContext: 'task',
        }),
        args: {
          taskId: task.id,
          details: payload,
        },
        confirmed: true,
      });
      const updated = mapTask(response.result.data?.task);
      setTask(updated);
      addToast('Task details saved', 'success', 1800);
      return updated;
    }

    if (entity.kind === 'growth-lead') {
      await leadsApi.update(entity.id, {
        name: asNullable(draft.leadName || draft.summary),
        company_name: asNullable(draft.leadCompany || draft.vendor),
        job_title: asNullable(draft.leadTitle),
        email: asNullable(draft.leadEmail),
        linkedin_url: asNullable(draft.leadLinkedinUrl),
        notes: asNullable(draft.leadNotes || draft.description),
      } as any);
      const nextStage = String(draft.leadStage || '').trim().toLowerCase();
      const currentStage = String(
        ((task.extractedData || {}) as Record<string, any>).raw?.stage ||
          ((task.extractedData || {}) as Record<string, any>).growth_stage ||
          ''
      )
        .trim()
        .toLowerCase();
      const allowedStages = new Set(['qualified', 'contacted', 'engaged', 'demo', 'converted', 'lost']);
      if (nextStage && allowedStages.has(nextStage) && nextStage !== currentStage) {
        await leadsApi.updateStage(entity.id, { stage: nextStage as any });
      }
      const lead = await leadsApi.get(entity.id);
      const card = mapLeadToGrowthBoardCard(lead);
      const updated = mapGrowthBoardCardToTask(card);
      setTask(updated);
      addToast('Lead details saved', 'success', 1800);
      return updated;
    }

    if (entity.kind === 'growth-signal') {
      const normalizedSource = normalizeSignalSource(draft.vendor || '');
      if ((draft.vendor || '').trim() && !normalizedSource) {
        throw new Error('Unsupported signal source. Use values like reddit, linkedin, web_search, or manual.');
      }
      const updatePayload: Record<string, unknown> = {
        title: asNullable(draft.summary),
        content: asNullable(draft.description),
      };
      if (normalizedSource) {
        updatePayload.source = normalizedSource;
      }
      const signal = await signalsApi.update(entity.id, updatePayload as any);
      const card = mapSignalToGrowthBoardCard(signal);
      const updated = mapGrowthBoardCardToTask(card);
      setTask(updated);
      addToast('Signal details saved', 'success', 1800);
      return updated;
    }

    throw new Error('Unsupported growth card for detail editing.');
  };

  const [askText, setAskText] = useState('');
  const [toolsOpen, setToolsOpen] = useState(false);
  const [toolQuery, setToolQuery] = useState('');
  const [statementUploadBusy, setStatementUploadBusy] = useState(false);

  const chatSeedQuery = useMemo(() => {
    if (!task) return '';
    const extracted = (task.extractedData || {}) as Record<string, any>;
    const vendor = extracted.vendor ? `Vendor: ${extracted.vendor}` : '';
    const category = extracted.category ? `Category: ${extracted.category}` : '';
    const amount = typeof task.amount === 'number' ? `Amount: ${task.amount} ${task.currency || ''}` : '';
    return [task.summary, vendor, category, amount].filter(Boolean).join('\n');
  }, [task]);

  const openNewChat = (initialPrompt?: string) => {
    if (!task) return;
    const params = new URLSearchParams();
    params.set('thread', 'task');
    params.set('taskId', task.id);
    if (initialPrompt) params.set('prompt', initialPrompt);
    navigate(`${basePath}/inbox/new?${params.toString()}`);
  };

  const ingestStatementFile = useCallback(async (file: File) => {
    if (opsDomain !== 'finance') {
      addToast('Bank statement ingestion is available in Finance only.', 'info');
      return;
    }
    if (!activeProfile?.id) {
      addToast('Select a business profile before uploading a bank statement.', 'warning');
      return;
    }

    setStatementUploadBusy(true);
    try {
      addToast(`Uploading ${file.name}...`, 'info', 1500);
      const upload = await uploadBankStatement(file, activeProfile.id);
      const job = await createBankStatementJob({
        business_profile_id: activeProfile.id,
        input_file_url: upload.input_file_url,
      });
      const finished = await pollUntilTerminal(job.job_id, {
        timeoutMs: 300_000,
        intervalMs: 2_000,
      });
      if (finished.status !== 'completed') {
        throw new Error(finished.error || 'Bank statement extraction failed');
      }
      const ingest = await ingestBankStatementJob(job.job_id, activeProfile.id);
      if (ingest.tasks_created > 0) {
        addToast(
          `Created ${ingest.tasks_created} bank transaction task${ingest.tasks_created === 1 ? '' : 's'}.`,
          'success',
          3200
        );
      } else {
        addToast(`No new tasks created (${ingest.tasks_deduped} duplicates skipped).`, 'info', 3200);
      }
      setToolsOpen(false);
    } catch (err: any) {
      addToast(err?.message || 'Failed to ingest bank statement', 'error');
    } finally {
      setStatementUploadBusy(false);
    }
  }, [activeProfile?.id, addToast, opsDomain]);

  const openStatementPicker = useCallback((kind: 'camera' | 'photos' | 'files') => {
    if (statementUploadBusy) return;
    if (kind === 'camera') {
      // Camera capture disabled for now.
      return;
    }
    if (kind === 'photos') {
      imagePickerRef.current?.click();
      return;
    }
    filePickerRef.current?.click();
  }, [statementUploadBusy]);

  const onStatementInputChange = useCallback(async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    await ingestStatementFile(file);
  }, [ingestStatementFile]);

  const tools = useMemo(() => {
    const items: Array<{ key: string; label: string; command: string; description: string; icon: React.ReactNode }> = [
      {
        key: 'developer',
        label: 'Developer Worker',
        command: '@developer',
        description: 'Attach terminal/files runtime tools',
        icon: <Terminal className="h-4 w-4" />,
      },
    ];

    // OAuth-connected tools (shown as mentions for coordination; they don't trigger a special client-side invoke).
    if (opsDomain === 'engineering') {
      items.push(
        {
          key: 'github',
          label: 'GitHub',
          command: '@github',
          description: 'Repos and pull requests',
          icon: <Link2 className="h-4 w-4" />,
        },
        {
          key: 'linear',
          label: 'Linear',
          command: '@linear',
          description: 'Issues and workflow',
          icon: <Link2 className="h-4 w-4" />,
        },
        {
          key: 'notion',
          label: 'Notion',
          command: '@notion',
          description: 'Docs and databases',
          icon: <Link2 className="h-4 w-4" />,
        }
      );
    } else if (opsDomain === 'finance') {
      items.push(
        {
          key: 'accounting',
          label: 'Accounting',
          command: '@accounting',
          description: 'Use connected accounting integration context',
          icon: <FileText className="h-4 w-4" />,
        },
        {
          key: 'notion',
          label: 'Notion',
          command: '@notion',
          description: 'Docs and databases',
          icon: <Link2 className="h-4 w-4" />,
        }
      );
    } else if (opsDomain === 'growth') {
      items.push({
        key: 'notion',
        label: 'Notion',
        command: '@notion',
        description: 'Docs and databases',
        icon: <Link2 className="h-4 w-4" />,
      });
    }

    if (opsDomain === 'growth') {
      items.push(
        {
          key: 'radar',
          label: 'Demand Radar',
          command: '@radar',
          description: 'Scan for fresh demand signals',
          icon: <Radar className="h-4 w-4" />,
        },
        {
          key: 'experiment',
          label: 'Experiment Lab',
          command: '@experiment',
          description: 'Run a growth experiment',
          icon: <Beaker className="h-4 w-4" />,
        },
        {
          key: 'lead',
          label: 'Lead',
          command: '@lead',
          description: 'Apply current context to a pinned lead',
          icon: <UserPlus className="h-4 w-4" />,
        }
      );
    }
    const needle = toolQuery.trim().toLowerCase();
    if (!needle) return items;
    return items.filter((t) =>
      [t.label, t.command, t.description].some((v) => v.toLowerCase().includes(needle))
    );
  }, [opsDomain, toolQuery]);

  return (
    <div className="flex h-full flex-col overflow-hidden bg-background">
      <div className="flex-1 min-h-0 overflow-hidden">
        {loading ? (
          <div className="flex h-full items-center justify-center text-sm text-muted-foreground">Loading…</div>
        ) : !task ? (
          <div className="flex h-full items-center justify-center text-sm text-muted-foreground">Task not found.</div>
        ) : (
          <TaskDetailPanel
            task={task}
            variant="screen"
            onClose={() => navigate(-1)}
            onStatusChange={async (id, status) => {
              if (!task || id !== task.id) return;
              await updateStatus(status as Task['status']);
            }}
            onSaveDetails={saveDetails}
            editCapabilities={buildMobileEditCapabilities(entity.kind, opsDomain)}
            onDelete={undefined}
          />
        )}
      </div>

      {/* Ask AI entry point (fixed, sits above action bar) */}
      {task ? (
        <div
          ref={askBarRef}
          className="fixed inset-x-0 z-30 border-t border-border bg-card px-3 pt-3"
          style={{
            bottom: 'calc(var(--mobile-tabs-h,4rem) + env(safe-area-inset-bottom) + var(--mobile-action-h,88px))',
          }}
        >
          <div className="mx-auto flex max-w-[520px] items-center gap-2 rounded-2xl border border-primary/20 bg-[hsl(var(--accent,28_30%_95%))] px-3 py-2">
            <button
              type="button"
              onClick={() => {
                setToolQuery('');
                setToolsOpen(true);
              }}
              className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-primary/15 bg-card text-primary"
              aria-label="Open tools"
              title="Tools"
            >
              <Plus className="h-4 w-4" />
            </button>
            <input
              ref={askRef}
              value={askText}
              onChange={(e) => setAskText(e.target.value)}
              placeholder="Ask AI about this task"
              className="w-full bg-transparent text-[16px] font-medium text-foreground outline-none placeholder:text-primary/50"
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault();
                  openNewChat(askText.trim() || chatSeedQuery);
                }
              }}
            />
            <button
              type="button"
              onClick={() => openNewChat(askText.trim() || chatSeedQuery)}
              className="rounded-xl bg-primary px-3 py-2 text-xs font-bold text-primary-foreground"
            >
              Ask
            </button>
          </div>
          <div className="h-3" />
        </div>
      ) : null}

      <AnimatePresence>
        {toolsOpen ? (
          <>
            <motion.div
              key="tools-backdrop"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              className="fixed inset-0 z-[70] bg-black/20"
              onClick={() => setToolsOpen(false)}
            />
            <motion.div
              key="tools-sheet"
              initial={{ y: 40, opacity: 0 }}
              animate={{ y: 0, opacity: 1 }}
              exit={{ y: 40, opacity: 0 }}
              transition={{ type: 'spring', stiffness: 320, damping: 32 }}
              className="fixed inset-x-0 bottom-0 z-[80] flex h-[min(52svh,460px)] flex-col overflow-hidden rounded-t-3xl border border-border bg-card shadow-2xl pb-[calc(env(safe-area-inset-bottom)+12px)]"
            >
              <div className="flex items-center justify-between px-4 py-4 border-b border-border">
                <div>
                  <div className="text-sm font-bold">Tools</div>
                  <div className="text-xs text-muted-foreground">Tap to add into your message</div>
                </div>
                <button
                  type="button"
                  onClick={() => setToolsOpen(false)}
                  className="rounded-xl border border-border bg-card p-2 hover:bg-secondary/60"
                  aria-label="Close"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              <div className="px-4 py-3">
                <input
                  value={toolQuery}
                  onChange={(e) => setToolQuery(e.target.value)}
                  placeholder="Search tools"
                  className="w-full rounded-xl border border-border bg-secondary/20 px-3 py-2 text-[16px] outline-none"
                />
              </div>

              <div className="px-4 pb-2 border-b border-border">
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => openStatementPicker('camera')}
                    disabled
                    className="flex-1 rounded-xl border border-border bg-secondary/20 px-3 py-2 text-[12px] font-semibold text-foreground disabled:cursor-not-allowed disabled:text-muted-foreground/70"
                    title="Camera currently unavailable"
                  >
                    <span className="inline-flex items-center justify-center gap-1.5">
                      <Camera className="h-3.5 w-3.5" />
                      Camera
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() => openStatementPicker('photos')}
                    disabled={statementUploadBusy}
                    className="flex-1 rounded-xl border border-border bg-secondary/20 px-3 py-2 text-[12px] font-semibold text-foreground disabled:cursor-not-allowed disabled:text-muted-foreground/70"
                    title="Select statement photo"
                  >
                    <span className="inline-flex items-center justify-center gap-1.5">
                      <Image className="h-3.5 w-3.5" />
                      Photos
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() => openStatementPicker('files')}
                    disabled={statementUploadBusy}
                    className="flex-1 rounded-xl border border-border bg-secondary/20 px-3 py-2 text-[12px] font-semibold text-foreground disabled:cursor-not-allowed disabled:text-muted-foreground/70"
                    title="Select statement file (PDF or image)"
                  >
                    <span className="inline-flex items-center justify-center gap-1.5">
                      <FileText className="h-3.5 w-3.5" />
                      {statementUploadBusy ? 'Processing...' : 'Files'}
                    </span>
                  </button>
                </div>
              </div>

              <div className="min-h-0 flex-1 overflow-y-auto">
                {tools.map((t) => (
                  <button
                    key={t.key}
                    type="button"
                    onClick={() => {
                      setAskText((prev) => {
                        const next = prev.trim().length === 0 ? `${t.command} ` : prev.endsWith(' ') ? `${prev}${t.command} ` : `${prev} ${t.command} `;
                        return next;
                      });
                      setToolsOpen(false);
                      setTimeout(() => askRef.current?.focus(), 60);
                    }}
                    className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-secondary/40"
                  >
                    <span className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-border bg-card text-primary">
                      {t.icon}
                    </span>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2">
                        <div className="text-sm font-semibold">{t.label}</div>
                        <div className="font-mono text-xs text-muted-foreground">{t.command}</div>
                      </div>
                      <div className="mt-0.5 text-xs text-muted-foreground">{t.description}</div>
                    </div>
                  </button>
                ))}
              </div>
            </motion.div>
          </>
        ) : null}
      </AnimatePresence>

      <input
        ref={cameraPickerRef}
        type="file"
        accept="image/*"
        capture="environment"
        className="hidden"
        onChange={onStatementInputChange}
      />
      <input
        ref={imagePickerRef}
        type="file"
        accept="image/*,.heic,.heif"
        className="hidden"
        onChange={onStatementInputChange}
      />
        <input
          ref={filePickerRef}
          type="file"
          accept=".pdf,application/pdf"
          className="hidden"
          onChange={onStatementInputChange}
        />

      <MobileActionBar
        disabled={!canAct}
        onReject={() => updateStatus('rejected')}
        onSkip={() => {
          // Skip is a queue operation in swipe mode; on detail we keep it as a no-op toast for now.
          addToast('Skipped (no status change)', 'info', 1500);
        }}
        onContext={() => navigate(`${basePath}/task/${taskId}?ask=1`, { replace: true })}
        onApprove={() => updateStatus('approved')}
      />
    </div>
  );
}
