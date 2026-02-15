import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { Plus } from 'lucide-react';
import { AnimatePresence, motion } from 'framer-motion';
import { Beaker, Radar, Terminal, UserPlus, X } from 'lucide-react';
import apiClient from '@/lib/api/client';
import { cn } from '@/lib/utils';
import type { OpsDomain } from '../MobileOpsShell';
import type { Task } from '@/components/tasks/TaskCard';
import { TaskDetailPanel } from '@/components/tasks/TaskDetailPanel';
import { MobileActionBar } from '../components/MobileActionBar';
import { useToast } from '@/components/ui/toaster';
import { useMobileBasePath } from '../MobileNavContext';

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

export function MobileTaskDetail({ opsDomain }: { opsDomain: OpsDomain }) {
  const { taskId = '' } = useParams();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const basePath = useMobileBasePath();
  const { addToast } = useToast();

  const [task, setTask] = useState<Task | null>(null);
  const [loading, setLoading] = useState(true);
  const askRef = useRef<HTMLInputElement | null>(null);

  const shouldFocusAsk = searchParams.get('ask') === '1';

  useEffect(() => {
    let cancelled = false;
    const run = async () => {
      setLoading(true);
      try {
        const resp = await apiClient.get(`/api/v1/tasks/${taskId}`);
        if (cancelled) return;
        setTask(mapTask(resp.data));
      } catch {
        if (cancelled) return;
        setTask(null);
      } finally {
        if (cancelled) return;
        setLoading(false);
      }
    };
    if (taskId) run();
    return () => {
      cancelled = true;
    };
  }, [taskId]);

  useEffect(() => {
    if (!shouldFocusAsk) return;
    const t = setTimeout(() => askRef.current?.focus(), 80);
    return () => clearTimeout(t);
  }, [shouldFocusAsk]);

  const canAct = Boolean(task);

  const updateStatus = async (status: Task['status']) => {
    if (!task) return;
    const old = task.status;
    setTask({ ...task, status });
    try {
      const payload: any = { status };
      if (status === 'approved' || status === 'rejected') payload.verified_at = new Date().toISOString();
      if (status === 'pending') payload.verified_at = null;
      await apiClient.put(`/api/v1/tasks/${task.id}`, payload);
    } catch {
      setTask((prev) => (prev ? { ...prev, status: old } : prev));
      addToast('Failed to update task', 'error');
    }
  };

  const [askText, setAskText] = useState('');
  const [toolsOpen, setToolsOpen] = useState(false);
  const [toolQuery, setToolQuery] = useState('');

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
            onDelete={undefined}
          />
        )}
      </div>

      {/* Ask AI entry point (matches M5 blue bar) */}
      {task ? (
        <div className="flex-shrink-0 border-t border-border bg-card px-3 pt-3">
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
              className="w-full bg-transparent text-sm font-medium text-foreground outline-none placeholder:text-primary/50"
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
              className="fixed inset-0 z-40 bg-black/20"
              onClick={() => setToolsOpen(false)}
            />
            <motion.div
              key="tools-sheet"
              initial={{ y: 40, opacity: 0 }}
              animate={{ y: 0, opacity: 1 }}
              exit={{ y: 40, opacity: 0 }}
              transition={{ type: 'spring', stiffness: 320, damping: 32 }}
              className="fixed inset-x-0 bottom-0 z-50 overflow-hidden rounded-t-3xl border border-border bg-card shadow-2xl pb-[calc(env(safe-area-inset-bottom)+12px)]"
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
                  className="w-full rounded-xl border border-border bg-secondary/20 px-3 py-2 text-sm outline-none"
                />
              </div>

              <div className="max-h-[60dvh] overflow-y-auto">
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
