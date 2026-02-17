import { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import type { OpsDomain } from '../MobileOpsShell';
import { useBusiness } from '@/lib/business-context';
import { useScopeStore } from '@/lib/stores/scope-store';
import { ContextStudio } from '@/components/context-studio/ContextStudio';
import type { ChatAttachment } from '@/lib/types/agent-chat';
import apiClient from '@/lib/api/client';
import type { ContextStudioPinnedItem } from '@/components/context-studio/ContextStudio';
import { growthOpsApi, experimentsApi, leadsApi, signalsApi } from '@/lib/api/growth';
import { useToast } from '@/components/ui/toaster';
import { useAuth } from '@/lib/auth/auth-context';
import { parseMobileEntityId } from '../lib/entity-id';
import { mapGrowthBoardCardToTask, mapLeadToGrowthBoardCard, mapSignalToGrowthBoardCard } from '@/lib/growth/board-mapper';
import { getToolsIntendedForOpsDomain } from '@/lib/context-studio/intended-tools';

type Mode = 'new' | 'session';

function domainTag(opsDomain: OpsDomain): string {
  return opsDomain === 'engineering' ? 'engineering_ops' : opsDomain === 'growth' ? 'growth_ops' : 'finance_ops';
}

function transportTag(opsDomain: OpsDomain): 'finance' | 'growth' {
  return opsDomain === 'growth' ? 'growth' : 'finance';
}

export function MobileChatThread({ opsDomain, mode }: { opsDomain: OpsDomain; mode: Mode }) {
  const navigate = useNavigate();
  const { sessionId = '' } = useParams();
  const [searchParams] = useSearchParams();
  const { activeProfile } = useBusiness();
  const { session } = useAuth();
  const monthScope = useScopeStore((s) => s.monthScope);
  const monthKey = `${monthScope.year}-${String(monthScope.month).padStart(2, '0')}`;
  const { addToast } = useToast();

  const threadType = (searchParams.get('thread') || 'workspace') as 'task' | 'workspace';
  const taskId = searchParams.get('taskId') || '';
  const prompt = searchParams.get('prompt') || '';

  const entity = useMemo(() => parseMobileEntityId(taskId), [taskId]);

  const [taskAttachment, setTaskAttachment] = useState<ChatAttachment | null>(null);
  const [pinnedItems, setPinnedItems] = useState<ContextStudioPinnedItem[]>([]);

  useEffect(() => {
    let cancelled = false;
    const run = async () => {
      if (threadType !== 'task' || !taskId) {
        setTaskAttachment(null);
        setPinnedItems([]);
        return;
      }
      try {
        let t: any = null;
        if (entity.kind === 'task') {
          const resp = await apiClient.get(`/api/v1/tasks/${entity.id}`);
          t = resp.data;
        } else if (entity.kind === 'growth-signal') {
          const signal = await signalsApi.get(entity.id);
          const card = mapSignalToGrowthBoardCard(signal);
          t = mapGrowthBoardCardToTask(card);
        } else if (entity.kind === 'growth-lead') {
          const lead = await leadsApi.get(entity.id);
          const card = mapLeadToGrowthBoardCard(lead);
          t = mapGrowthBoardCardToTask(card);
        }

        if (cancelled) return;
        if (!t) throw new Error('Task not found');

        const pinned: ContextStudioPinnedItem = {
          id: String(t.id),
          title: String(t.summary || 'Task'),
          subtitle: `${String(t.status || 'unknown')}${t.task_type || t.type ? ` · ${String(t.task_type || t.type).replaceAll('_', ' ')}` : ''}`,
          json: t,
        };
        setPinnedItems([pinned]);
        setTaskAttachment({
          id: String(t.id),
          type: 'task',
          name: String(t.summary || 'Task'),
          content: JSON.stringify({
            id: t.id,
            summary: t.summary,
            status: t.status,
            type: t.task_type || t.type,
            extractedData: t.extracted_data || t.extractedData,
            confidence: t.confidence_score || t.confidence,
            createdAt: t.created_at || t.createdAt,
          }),
          metadata: {
            status: t.status,
            taskType: t.task_type || t.type,
          },
        });
      } catch {
        if (cancelled) return;
        setTaskAttachment(null);
        setPinnedItems([]);
      }
    };
    run();
    return () => {
      cancelled = true;
    };
  }, [entity.id, entity.kind, taskId, threadType]);

  const handleRemovePinned = useCallback((removeId: string) => {
    setPinnedItems((prev) => prev.filter((p) => p.id !== removeId));
    if (String(removeId) === String(taskId)) {
      setTaskAttachment(null);
    }
  }, [taskId]);

  const handleInvokeGrowthTool = useCallback(
    async (tool: 'growth_radar' | 'growth_experiment' | 'growth_apply_lead', payload?: { pinnedItems?: ContextStudioPinnedItem[] }) => {
      if (opsDomain !== 'growth') return;
      if (tool === 'growth_apply_lead') {
        const leadFromPins = (payload?.pinnedItems || []).find(
          (item) => item.json?.entityType === 'lead' || item.json?.extractedData?.growth_entity_type === 'lead'
        );
        const leadId =
          leadFromPins?.json?.entityId ||
          leadFromPins?.json?.extractedData?.growth_entity_id ||
          null;
        if (!leadId) {
          addToast('Pin a lead first before using @lead.', 'info');
          return;
        }
        await leadsApi.assign(String(leadId), {
          assigned_to: ['growth_ops_context'],
          assigned_by: session?.user?.email || session?.user?.id || 'console',
        });
        addToast('Applied current context to lead assignment', 'success');
        return;
      }
      if (tool === 'growth_radar') {
        await growthOpsApi.runRadar();
        addToast('Demand Radar triggered', 'success');
        return;
      }
      const drafts = await experimentsApi.list('draft');
      if (!drafts || drafts.length === 0) {
        addToast('No draft experiment found', 'warning');
        return;
      }
      await experimentsApi.run(drafts[0].id);
      addToast(`Experiment triggered: ${drafts[0].name}`, 'success');
    },
    [addToast, opsDomain, session?.user?.email, session?.user?.id]
  );

  const scopedTitle = useMemo(() => {
    const biz = activeProfile?.name || 'Business';
    return `${biz}`;
  }, [activeProfile?.name]);

  const topicId = threadType === 'task' && taskId ? taskId : `workspace:${domainTag(opsDomain)}:${activeProfile?.id || 'global'}:${monthKey}`;
  const scopeKey = threadType === 'task' && taskId ? `mobile:task:${taskId}:${monthKey}` : `mobile:workspace:${domainTag(opsDomain)}:${activeProfile?.id || 'global'}:${monthKey}`;


  return (
    <div className="flex h-full flex-col overflow-hidden bg-background pb-[calc(var(--mobile-tabs-h,4rem)+env(safe-area-inset-bottom))]">
      <header className="flex-shrink-0 border-b border-border bg-card px-3 py-3">
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={() => navigate(-1)}
            className="inline-flex items-center gap-2 rounded-xl border border-border bg-card px-3 py-2 text-sm font-semibold hover:bg-secondary/60"
          >
            <ArrowLeft className="h-4 w-4" />
            Back
          </button>
          <div className="min-w-0 flex-1 text-center">
            <div className="text-sm font-bold text-foreground">{threadType === 'task' ? 'AI Chat' : 'AI Chat'}</div>
            <div className="truncate text-xs text-muted-foreground">{scopedTitle} · {monthKey}</div>
          </div>
          <div className="w-[88px]" />
        </div>
      </header>

      <div className="flex-1 min-h-0 overflow-hidden">
        <ContextStudio
          workspace={{
            scopeKey,
            title: threadType === 'task' ? 'Task chat' : 'Workspace chat',
            subtitle: `${scopedTitle} · ${monthKey}`,
            onExit: () => navigate(-1),
          }}
          chat={{
            transport: transportTag(opsDomain),
            sessionTopicId: topicId,
            sessionMetadata: {
              domain: domainTag(opsDomain),
              threadType: threadType === 'task' ? 'task_thread' : 'month_workspace',
              modeContext: 'swipe',
              toolsIntended: getToolsIntendedForOpsDomain(opsDomain),
              monthKey,
              scopeKey,
              topicId: topicId,
              taskCount: threadType === 'task' ? 1 : 0,
              businessProfileId: activeProfile?.id,
            },
            autoResume: mode !== 'new',
            sessionId: mode === 'session' ? sessionId : undefined,
            pinnedAttachments: taskAttachment ? [taskAttachment] : [],
            initialPrompt: prompt || undefined,
            availableTools:
              opsDomain === 'growth' ? (['growth_radar', 'growth_experiment', 'growth_apply_lead'] as const) : undefined,
            onInvokeTool:
              opsDomain === 'growth'
                ? async (tool, payload) => {
                    await handleInvokeGrowthTool(tool, { pinnedItems: payload.pinnedItems });
                  }
                : undefined,
          }}
          pinnedContext={
            pinnedItems.length
              ? {
                  items: pinnedItems,
                  onRemoveItem: handleRemovePinned,
                  onClear: () => {
                    setPinnedItems([]);
                    setTaskAttachment(null);
                  },
                }
              : undefined
          }
          layout={{ variant: 'dock', defaultMode: 'chat_only' }}
        />
      </div>
    </div>
  );
}
