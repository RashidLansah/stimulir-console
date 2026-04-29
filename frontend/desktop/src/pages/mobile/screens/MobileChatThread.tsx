import { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { ArrowLeft, Menu, MessageSquareText, SlidersHorizontal } from 'lucide-react';
import type { OpsDomain } from '../MobileOpsShell';
import { useMobileBasePath } from '../MobileNavContext';
import { MobileSegmentedControl } from '../components/MobileSegmentedControl';
import { useBusiness } from '@/lib/business-context';
import { useScopeStore } from '@/lib/stores/scope-store';
import { ContextStudio } from '@/components/context-studio/ContextStudio';
import type { ChatAttachment } from '@/lib/types/agent-chat';
import apiClient from '@/lib/api/client';
import type { ContextStudioPinnedItem } from '@/components/context-studio/ContextStudio';
import { growthOpsApi, growthResearchApi, experimentsApi, leadsApi, signalsApi } from '@/lib/api/growth';
import { useToast } from '@/components/ui/toaster';
import { useAuth } from '@/lib/auth/auth-context';
import { parseMobileEntityId, type MobileEntityRef } from '../lib/entity-id';
import { mapGrowthBoardCardToTask, mapLeadToGrowthBoardCard, mapSignalToGrowthBoardCard } from '@/lib/growth/board-mapper';
import { getToolsIntendedForOpsDomain } from '@/lib/context-studio/intended-tools';
import { useContextStudioStore } from '@/lib/stores/context-studio-store';
import { useBusinessAiAccess } from '@/lib/hooks/useBusinessAiAccess';
import { isGovernModeEnabled } from '@/lib/govern-mode';

type Mode = 'new' | 'session';
type MobilePrimaryMode = 'chat' | 'govern';

function domainTag(opsDomain: OpsDomain): string {
  return opsDomain === 'engineering'
    ? 'engineering_ops'
    : opsDomain === 'growth'
      ? 'growth_ops'
      : opsDomain === 'legal'
        ? 'legal_ops'
        : 'finance_ops';
}

function transportTag(opsDomain: OpsDomain): 'finance' | 'engineering' | 'growth' | 'legal' {
  return opsDomain === 'growth' ? 'growth' : opsDomain === 'engineering' ? 'engineering' : opsDomain === 'legal' ? 'legal' : 'finance';
}

async function fetchThreadTaskForEntity(parsed: MobileEntityRef, opsDomain: OpsDomain): Promise<any | null> {
  if (!parsed.id) return null;

  if (parsed.kind === 'growth-signal') {
    const signal = await signalsApi.get(parsed.id);
    const card = mapSignalToGrowthBoardCard(signal);
    return mapGrowthBoardCardToTask(card);
  }

  if (parsed.kind === 'growth-lead') {
    const lead = await leadsApi.get(parsed.id);
    const card = mapLeadToGrowthBoardCard(lead);
    return mapGrowthBoardCardToTask(card);
  }

  try {
    const response = await apiClient.get(`/api/v1/tasks/${parsed.id}`);
    return response.data;
  } catch (taskError) {
    // Growth task links can arrive as plain signal/lead ids (without growth-signal:/growth-lead: prefixes).
    if (opsDomain !== 'growth') throw taskError;

    try {
      const signal = await signalsApi.get(parsed.id);
      const card = mapSignalToGrowthBoardCard(signal);
      return mapGrowthBoardCardToTask(card);
    } catch {
      const lead = await leadsApi.get(parsed.id);
      const card = mapLeadToGrowthBoardCard(lead);
      return mapGrowthBoardCardToTask(card);
    }
  }
}

export function MobileChatThread({ opsDomain, mode }: { opsDomain: OpsDomain; mode: Mode }) {
  const navigate = useNavigate();
  const basePath = useMobileBasePath();
  const { sessionId = '' } = useParams();
  const [searchParams] = useSearchParams();
  const { activeProfile } = useBusiness();
  const { session } = useAuth();
  const monthScope = useScopeStore((s) => s.monthScope);
  const monthKey = `${monthScope.year}-${String(monthScope.month).padStart(2, '0')}`;
  const { addToast } = useToast();
  const { isWorkerActionable } = useBusinessAiAccess();
  const governModeEnabled = isGovernModeEnabled(activeProfile);

  const threadType = (searchParams.get('thread') || 'workspace') as 'task' | 'workspace';
  const taskId = searchParams.get('taskId') || '';
  const taskIdsParam = searchParams.get('taskIds') || '';
  const taskIds = useMemo(
    () => taskIdsParam.split(',').map((v) => v.trim()).filter(Boolean),
    [taskIdsParam]
  );
  const prompt = searchParams.get('prompt') || '';
  const isWorkspaceThread = threadType === 'workspace';
  const handleBack = useCallback(() => {
    if (isWorkspaceThread) {
      navigate(`${basePath}/inbox`);
      return;
    }
    navigate(-1);
  }, [basePath, isWorkspaceThread, navigate]);

  const entity = useMemo(() => parseMobileEntityId(taskId), [taskId]);

  const [taskAttachment, setTaskAttachment] = useState<ChatAttachment | null>(null);
  const [taskAttachments, setTaskAttachments] = useState<ChatAttachment[]>([]);
  const [pinnedItems, setPinnedItems] = useState<ContextStudioPinnedItem[]>([]);

  useEffect(() => {
    let cancelled = false;
    const run = async () => {
      if (threadType !== 'task' || (!taskId && taskIds.length === 0)) {
        setTaskAttachment(null);
        setTaskAttachments([]);
        setPinnedItems([]);
        return;
      }
      try {
        const idsToLoad = taskIds.length > 0 ? taskIds : [taskId];
        const loaded: any[] = [];

        for (const rawId of idsToLoad) {
          const parsed = parseMobileEntityId(rawId);
          // eslint-disable-next-line no-await-in-loop
          const t = await fetchThreadTaskForEntity(parsed, opsDomain);
          if (t) loaded.push(t);
        }

        if (cancelled) return;
        if (loaded.length === 0) throw new Error('Task not found');

        const pinned = loaded.map((t) => ({
          id: String(t.id),
          title: String(t.summary || 'Task'),
          subtitle: `${String(t.status || 'unknown')}${t.task_type || t.type ? ` · ${String(t.task_type || t.type).replaceAll('_', ' ')}` : ''}`,
          json: t,
        })) as ContextStudioPinnedItem[];

        const attachments: ChatAttachment[] = loaded.map((t) => ({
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
        }));

        setPinnedItems(pinned);
        setTaskAttachments(attachments);
        setTaskAttachment(attachments[0] || null);
      } catch {
        if (cancelled) return;
        setTaskAttachment(null);
        setTaskAttachments([]);
        setPinnedItems([]);
      }
    };
    run();
    return () => {
      cancelled = true;
    };
  }, [entity.id, entity.kind, opsDomain, taskId, taskIds, threadType]);

  const handleRemovePinned = useCallback((removeId: string) => {
    setPinnedItems((prev) => prev.filter((p) => p.id !== removeId));
    setTaskAttachments((prev) => prev.filter((a) => String(a.id) !== String(removeId)));
    if (String(removeId) === String(taskId) && taskIds.length === 0) {
      setTaskAttachment(null);
    }
  }, [taskId, taskIds.length]);

  const handleInvokeGrowthTool = useCallback(
    async (tool: 'growth_radar' | 'growth_research' | 'growth_experiment' | 'growth_apply_lead', payload?: { pinnedItems?: ContextStudioPinnedItem[] }) => {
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
        if (!activeProfile?.id) {
          addToast('Select a business profile before running Demand Radar', 'warning');
          return;
        }
        await growthOpsApi.runRadar({ business_profile_id: activeProfile.id });
        addToast('Demand Radar triggered', 'success');
        return;
      }
      if (tool === 'growth_research') {
        if (!activeProfile?.id) {
          addToast('Select a business profile before running Research', 'warning');
          return;
        }
        const companies = (payload?.pinnedItems || [])
          .map((item) => String(item.json?.company_name || item.json?.company || item.title || '').trim())
          .filter(Boolean);
        if (companies.length === 0) {
          addToast('Describe the research brief in chat, or pin company/lead context before using @research.', 'info');
          return;
        }
        await growthResearchApi.run(
          {
            companies,
            maxResults: 10,
            artifactName: 'Signal Research',
          },
          { businessProfileId: activeProfile.id }
        );
        addToast('Research triggered', 'success');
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
    [activeProfile?.id, addToast, opsDomain, session?.user?.email, session?.user?.id]
  );

  const scopedTitle = useMemo(() => {
    const biz = activeProfile?.name || 'Business';
    return `${biz}`;
  }, [activeProfile?.name]);

  const topicId =
    threadType === 'task' && (taskId || taskIds.length > 0)
      ? taskIds.length > 0
        ? `task-list:${taskIds.join(',')}`
        : taskId
      : `workspace:${domainTag(opsDomain)}:${activeProfile?.id || 'global'}:${monthKey}`;
  const scopeKey =
    threadType === 'task' && (taskId || taskIds.length > 0)
      ? taskIds.length > 0
        ? `mobile:task-list:${taskIds.join(',')}:${monthKey}`
        : `mobile:task:${taskId}:${monthKey}`
      : `mobile:workspace:${domainTag(opsDomain)}:${activeProfile?.id || 'global'}:${monthKey}`;
  const artifactCount = useContextStudioStore(
    useCallback((s) => s.getArtifactsForScope(scopeKey).length, [scopeKey])
  );
  const latestArtifactId = useContextStudioStore(
    useCallback((s) => s.getArtifactsForScope(scopeKey)[0]?.id || null, [scopeKey])
  );
  const openArtifact = useContextStudioStore((s) => s.openArtifact);
  const openLatestArtifact = useCallback(() => {
    if (!latestArtifactId) return;
    openArtifact(latestArtifactId);
  }, [latestArtifactId, openArtifact]);
  const growthAvailableTools = useMemo(() => {
    if (opsDomain !== 'growth') return undefined;
    const tools: Array<'growth_radar' | 'growth_research' | 'growth_experiment' | 'growth_apply_lead'> = [];
    if (isWorkerActionable('growth_radar')) tools.push('growth_radar');
    if (isWorkerActionable('growth_worker')) tools.push('growth_research');
    if (isWorkerActionable('market_simulation')) tools.push('growth_experiment');
    if (isWorkerActionable('growth_worker')) tools.push('growth_apply_lead');
    return tools;
  }, [isWorkerActionable, opsDomain]);


  return (
    <div className="flex h-full flex-col overflow-hidden bg-background pb-[calc(var(--mobile-tabs-h,4rem)+env(safe-area-inset-bottom))]">
      <header className="flex-shrink-0 border-b border-border bg-card px-3 py-3">
        <div className="flex items-center justify-between gap-2">
          {isWorkspaceThread ? (
            <button
              type="button"
              onClick={handleBack}
              className="inline-flex h-10 w-10 items-center justify-center rounded-2xl border border-border bg-card text-foreground hover:bg-secondary/60"
              aria-label="Open chat and notification history"
              title="Open chat and notification history"
            >
              <Menu className="h-5 w-5" />
            </button>
          ) : (
            <button
              type="button"
              onClick={handleBack}
              className="inline-flex items-center gap-2 rounded-xl border border-border bg-card px-3 py-2 text-sm font-semibold hover:bg-secondary/60"
            >
              <ArrowLeft className="h-4 w-4" />
              Back
            </button>
          )}
          {governModeEnabled ? (
            <MobileSegmentedControl<MobilePrimaryMode>
              value="chat"
              onChange={(next) => {
                if (next === 'govern') {
                  navigate(`${basePath}/govern`);
                }
              }}
              items={[
                { value: 'chat', label: 'Chat', icon: <MessageSquareText className="h-4 w-4" /> },
                { value: 'govern', label: 'Govern', icon: <SlidersHorizontal className="h-4 w-4" /> },
              ]}
            />
          ) : null}
        </div>
        {artifactCount > 0 ? (
          <div className="mt-2 flex justify-end">
            <button
              type="button"
              onClick={openLatestArtifact}
              className="rounded-xl border border-border bg-background px-3 py-2 text-xs font-semibold text-foreground shadow-sm hover:bg-secondary/60"
            >
              Artifacts ({artifactCount})
            </button>
          </div>
        ) : null}
      </header>

      <div className="flex-1 min-h-0 overflow-hidden">
        <ContextStudio
          workspace={{
            scopeKey,
            title: threadType === 'task' ? 'Task chat' : 'Workspace chat',
            subtitle: `${scopedTitle} · ${monthKey}`,
            chromeVariant: 'ops',
          }}
          chat={{
            transport: transportTag(opsDomain),
            sessionTopicId: topicId,
            sessionMetadata: {
              domain: domainTag(opsDomain),
               threadType: threadType === 'task' ? (taskIds.length > 0 ? 'task_list_thread' : 'task_thread') : 'month_workspace',
              modeContext: 'swipe',
              toolsIntended: getToolsIntendedForOpsDomain(opsDomain),
              monthKey,
              scopeKey,
              topicId: topicId,
               taskCount: threadType === 'task' ? (taskIds.length > 0 ? taskIds.length : 1) : 0,
              businessProfileId: activeProfile?.id,
            },
            autoResume: mode !== 'new',
            sessionId: mode === 'session' ? sessionId : undefined,
            pinnedAttachments: taskAttachments.length > 0 ? taskAttachments : (taskAttachment ? [taskAttachment] : []),
            initialPrompt: prompt || undefined,
            availableTools:
              opsDomain === 'growth' ? (growthAvailableTools || []) : undefined,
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
          layout={{ variant: 'dock', defaultMode: 'chat_only', showHeader: false }}
        />
      </div>
    </div>
  );
}
