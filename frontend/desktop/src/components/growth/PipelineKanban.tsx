import React, { useState, useEffect, useCallback } from 'react';
import { pipelineApi, leadsApi, signalsApi } from '@/lib/api/growth';
import type { GrowthLead, DemandSignal, PipelineStats, PipelineStage } from '@/lib/types/growth';
import { cn } from '@/lib/utils';
import { formatCurrencyCompact } from '@/lib/utils/currency';
import { useCurrency } from '@/lib/stores/currency-store';
import { CurrencySelector } from '@/components/ui/CurrencySelector';
import {
  RefreshCw,
  Search,
  MoreHorizontal,
  Users,
  Radar,
} from 'lucide-react';
import { LeadCard } from './LeadCard';
import { SignalCard } from './SignalCard';
import { LeadSidePanel } from './LeadSidePanel';
import { useToast } from '@/components/ui/toaster';
import { useBusiness } from '@/lib/business-context';

// Pipeline stages for leads - now includes signal column at start
const PIPELINE_STAGES: { id: PipelineStage | 'signal'; label: string; color: string; isSignalColumn?: boolean }[] = [
  { id: 'signal', label: 'Signals', color: 'bg-blue-500', isSignalColumn: true },
  { id: 'qualified', label: 'Qualified', color: 'bg-cyan-500' },
  { id: 'contacted', label: 'Contacted', color: 'bg-indigo-500' },
  { id: 'engaged', label: 'Engaged', color: 'bg-green-500' },
  { id: 'demo', label: 'Demo', color: 'bg-yellow-500' },
  { id: 'converted', label: 'Converted', color: 'bg-emerald-500' },
  { id: 'lost', label: 'Lost', color: 'bg-red-500' },
];

interface PipelineKanbanProps {
  onSelectLead?: (lead: GrowthLead) => void;
}

export function PipelineKanban({ onSelectLead }: PipelineKanbanProps) {
  const { activeProfile } = useBusiness();
  const [leads, setLeads] = useState<GrowthLead[]>([]);
  const [signals, setSignals] = useState<DemandSignal[]>([]);
  const [stats, setStats] = useState<PipelineStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [searchQuery, setSearchQuery] = useState('');
  const [draggedLead, setDraggedLead] = useState<GrowthLead | null>(null);
  const [draggedSignal, setDraggedSignal] = useState<DemandSignal | null>(null);
  const [dragOverStage, setDragOverStage] = useState<string | null>(null);
  const [selectedLeadId, setSelectedLeadId] = useState<string | null>(null);
  const { addToast } = useToast();

  useEffect(() => {
    setSelectedLeadId(null);
    setLeads([]);
    setSignals([]);
    setStats(null);
    if (!activeProfile?.id) {
      setLoading(false);
      return;
    }
    fetchPipelineData();
  }, [activeProfile?.id]);

  const fetchPipelineData = async () => {
    if (!activeProfile?.id) {
      setLeads([]);
      setSignals([]);
      setStats(null);
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const [kanbanData, statsData, signalsData] = await Promise.all([
        pipelineApi.getKanban(),
        pipelineApi.getStats(),
        // Fetch unqualified signals (stage='signal', not dismissed, no lead_id)
        signalsApi.list({ stage: 'signal' as any }),
      ]);

      // Flatten kanban data into leads array
      const allLeads: GrowthLead[] = [];
      for (const stage of Object.keys(kanbanData)) {
        const stageLeads = kanbanData[stage];
        if (Array.isArray(stageLeads)) {
          allLeads.push(...stageLeads);
        }
      }
      setLeads(allLeads);
      setStats(statsData);
      // Filter to only show non-dismissed signals without leads
      setSignals((signalsData || []).filter(s => !s.dismissed && !s.lead_id));
    } catch (err: any) {
      console.error('Failed to fetch pipeline data:', err);
      addToast('Failed to load pipeline', 'error');
      setLeads([]);
      setSignals([]);
      setStats(null);
    } finally {
      setLoading(false);
    }
  };

  const handleDragStart = useCallback((e: React.DragEvent, lead: GrowthLead) => {
    setDraggedLead(lead);
    setDraggedSignal(null);
    e.dataTransfer.effectAllowed = 'move';
  }, []);

  const handleSignalDragStart = useCallback((e: React.DragEvent, signal: DemandSignal) => {
    setDraggedSignal(signal);
    setDraggedLead(null);
    e.dataTransfer.effectAllowed = 'move';
  }, []);

  const handleDragOver = useCallback((e: React.DragEvent, stageId: string) => {
    e.preventDefault();
    e.dataTransfer.dropEffect = 'move';
    setDragOverStage(stageId);
  }, []);

  const handleDragLeave = useCallback(() => {
    setDragOverStage(null);
  }, []);

  const handleDrop = useCallback(async (e: React.DragEvent, targetStage: PipelineStage | 'signal') => {
    e.preventDefault();
    setDragOverStage(null);

    // Handle signal being dragged to a lead stage (qualifies the signal)
    if (draggedSignal && targetStage !== 'signal') {
      try {
        // Qualify signal - this creates a lead
        await signalsApi.qualify(draggedSignal.id);
        addToast('Signal qualified and lead created', 'success');
        // Refresh to get the new lead
        fetchPipelineData();
      } catch (err: any) {
        addToast(err.response?.data?.detail || 'Failed to qualify signal', 'error');
      }
      setDraggedSignal(null);
      return;
    }

    // Handle lead being dragged
    if (!draggedLead || draggedLead.stage === targetStage || targetStage === 'signal') {
      setDraggedLead(null);
      setDraggedSignal(null);
      return;
    }

    const leadId = draggedLead.id;
    const previousStage = draggedLead.stage;

    // Optimistic update
    setLeads(prev => prev.map(lead =>
      lead.id === leadId ? { ...lead, stage: targetStage as PipelineStage } : lead
    ));

    try {
      await leadsApi.updateStage(leadId, { stage: targetStage as PipelineStage });
      addToast(`Moved to ${targetStage.replace('_', ' ')}`, 'success');
    } catch (err: any) {
      // Revert on error
      setLeads(prev => prev.map(lead =>
        lead.id === leadId ? { ...lead, stage: previousStage } : lead
      ));
      addToast(err.response?.data?.detail || 'Failed to move lead', 'error');
    }

    setDraggedLead(null);
  }, [draggedLead, draggedSignal, addToast]);

  const currency = useCurrency();

  const handleUnqualifyLead = async (leadId: string) => {
    try {
      await leadsApi.unqualify(leadId);
      addToast('Lead unqualified and reverted to signal', 'success');
      setSelectedLeadId(null);
      fetchPipelineData();
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to unqualify lead', 'error');
    }
  };

  const handleLeadUpdated = (updatedLead: GrowthLead) => {
    setLeads(prev => prev.map(l => l.id === updatedLead.id ? updatedLead : l));
  };

  const handleLeadDeleted = (leadId: string) => {
    setLeads(prev => prev.filter(l => l.id !== leadId));
  };

  const handleQualifySignal = async (signalId: string) => {
    try {
      await signalsApi.qualify(signalId);
      addToast('Signal qualified and lead created', 'success');
      fetchPipelineData(); // Refresh to show new lead
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to qualify signal', 'error');
    }
  };

  const handleDismissSignal = async (signalId: string) => {
    try {
      await signalsApi.dismiss(signalId);
      setSignals(prev => prev.filter(s => s.id !== signalId));
      addToast('Signal dismissed', 'success');
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to dismiss signal', 'error');
    }
  };

  const getLeadsByStage = useCallback((stageId: PipelineStage) => {
    return leads.filter(lead => {
      if (lead.stage !== stageId) return false;
      if (searchQuery) {
        const query = searchQuery.toLowerCase();
        return (
          lead.name.toLowerCase().includes(query) ||
          lead.company_name?.toLowerCase().includes(query)
        );
      }
      return true;
    });
  }, [leads, searchQuery]);

  const getFilteredSignals = useCallback(() => {
    if (!searchQuery) return signals;
    const query = searchQuery.toLowerCase();
    return signals.filter(signal =>
      signal.title?.toLowerCase().includes(query) ||
      signal.content?.toLowerCase().includes(query) ||
      signal.author?.toLowerCase().includes(query)
    );
  }, [signals, searchQuery]);

  if (loading) {
    return (
      <div className="flex items-center justify-center py-20">
        <RefreshCw className="w-8 h-8 animate-spin text-muted-foreground" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold">Pipeline</h2>
          <p className="text-muted-foreground mt-1">
            Drag and drop leads through your sales pipeline
          </p>
        </div>
        <div className="flex items-center gap-4">
          {stats && (
            <div className="flex items-center gap-4 text-sm">
              <div className="flex items-center gap-1">
                <Users className="w-4 h-4 text-muted-foreground" />
                <span className="font-medium">{stats.total_leads}</span>
                <span className="text-muted-foreground">leads</span>
              </div>
              <div className="flex items-center gap-1">
                <span className="font-medium">{stats.total_leads}</span>
                <span className="text-muted-foreground">total</span>
              </div>
              <CurrencySelector compact />
            </div>
          )}
        </div>
      </div>

      {/* Search */}
      <div className="relative max-w-md">
        <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
        <input
          type="text"
          placeholder="Search leads..."
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          className="w-full pl-10 pr-4 py-2 bg-card border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
        />
      </div>

      {/* Kanban Board */}
      <div className="overflow-x-auto pb-4">
        <div className="flex gap-4 min-w-max">
          {PIPELINE_STAGES.map((stage) => {
            const isSignalColumn = stage.isSignalColumn;
            const stageLeads = isSignalColumn ? [] : getLeadsByStage(stage.id as PipelineStage);
            const stageSignals = isSignalColumn ? getFilteredSignals() : [];
            const stageStats = stats?.by_stage?.[stage.id];
            const isDropTarget = dragOverStage === stage.id;
            const itemCount = isSignalColumn ? stageSignals.length : stageLeads.length;

            return (
              <div
                key={stage.id}
                className={cn(
                  "w-80 flex-shrink-0 bg-secondary/30 rounded-xl border-2 border-transparent transition-all",
                  isDropTarget && !isSignalColumn && "border-primary bg-primary/5",
                  isSignalColumn && "bg-blue-50/50 dark:bg-blue-950/20"
                )}
                onDragOver={(e) => handleDragOver(e, stage.id)}
                onDragLeave={handleDragLeave}
                onDrop={(e) => handleDrop(e, stage.id as PipelineStage)}
              >
                {/* Stage Header */}
                <div className="p-3 border-b border-border">
                  <div className="flex items-center justify-between mb-1">
                    <div className="flex items-center gap-2">
                      {isSignalColumn ? (
                        <Radar className="w-4 h-4 text-blue-500" />
                      ) : (
                        <div className={cn("w-2 h-2 rounded-full", stage.color)} />
                      )}
                      <h3 className="font-semibold text-sm">{stage.label}</h3>
                      <span className="px-1.5 py-0.5 bg-secondary rounded text-xs font-medium">
                        {itemCount}
                      </span>
                    </div>
                    <button className="p-1 hover:bg-secondary rounded transition-colors">
                      <MoreHorizontal className="w-4 h-4 text-muted-foreground" />
                    </button>
                  </div>
                  {!isSignalColumn && stageStats && stageStats > 0 && (
                    <div className="text-xs text-muted-foreground">
                      {stageStats} leads
                    </div>
                  )}
                  {isSignalColumn && (
                    <div className="text-xs text-muted-foreground">
                      Drag to Qualified to convert
                    </div>
                  )}
                </div>

                {/* Items List */}
                <div className="p-2 space-y-2 min-h-[200px] max-h-[calc(100vh-350px)] overflow-y-auto">
                  {/* Signal Column */}
                  {isSignalColumn && stageSignals.map((signal) => (
                    <div
                      key={signal.id}
                      draggable
                      onDragStart={(e) => handleSignalDragStart(e, signal)}
                      className={cn(
                        "transition-opacity cursor-grab active:cursor-grabbing",
                        draggedSignal?.id === signal.id && "opacity-50"
                      )}
                    >
                      <SignalCard
                        id={signal.id}
                        source={signal.source || 'manual'}
                        sourceId={signal.source_id}
                        sourceUrl={signal.source_url}
                        title={signal.title || 'Untitled Signal'}
                        content={signal.content || ''}
                        author={signal.author}
                        score={signal.score}
                        numComments={signal.num_comments}
                        intentScore={signal.urgency_score !== undefined ? Math.round(signal.urgency_score * 100) : undefined}
                        capturedAt={signal.captured_at || signal.created_at}
                        status="new"
                        onQualify={handleQualifySignal}
                        onDismiss={handleDismissSignal}
                        className="text-sm"
                      />
                    </div>
                  ))}

                  {/* Lead Columns */}
                  {!isSignalColumn && stageLeads.map((lead) => (
                    <div
                      key={lead.id}
                      draggable
                      onDragStart={(e) => handleDragStart(e, lead)}
                      className={cn(
                        "transition-opacity",
                        draggedLead?.id === lead.id && "opacity-50"
                      )}
                    >
                      <LeadCard
                        id={lead.id}
                        name={lead.name}
                        title={lead.title}
                        company={lead.company_name}
                        email={lead.email}
                        linkedinUrl={lead.linkedin_url}
                        score={lead.icp_score}
                        icpMatch={lead.icp_name}
                        stage={lead.stage}
                        assignees={lead.assignees || []}
                        createdAt={lead.created_at}
                        draggable={false}
                        onUnqualify={handleUnqualifyLead}
                        onClick={() => {
                          setSelectedLeadId(lead.id);
                          onSelectLead?.(lead);
                        }}
                      />
                      {lead.deal_value && (
                        <div className="mt-1 px-3 py-1 bg-card border border-border rounded-b-lg text-xs text-muted-foreground">
                          {formatCurrencyCompact(lead.deal_value, currency)}
                        </div>
                      )}
                    </div>
                  ))}

                  {/* Empty state */}
                  {itemCount === 0 && (
                    <div className="flex flex-col items-center justify-center py-8 text-center">
                      <div className={cn(
                        "w-8 h-8 rounded-full flex items-center justify-center mb-2",
                        isSignalColumn ? "bg-blue-100 dark:bg-blue-900/30" : stage.color.replace('bg-', 'bg-opacity-20 ')
                      )}>
                        {isSignalColumn ? (
                          <Radar className="w-4 h-4 text-blue-500" />
                        ) : (
                          <div className={cn("w-3 h-3 rounded-full", stage.color)} />
                        )}
                      </div>
                      <p className="text-xs text-muted-foreground">
                        {isSignalColumn
                          ? 'No signals - run radar to capture'
                          : `No leads in ${stage.label.toLowerCase()}`
                        }
                      </p>
                    </div>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Lead Side Panel */}
      <LeadSidePanel
        leadId={selectedLeadId}
        isOpen={!!selectedLeadId}
        onClose={() => setSelectedLeadId(null)}
        onLeadUpdated={handleLeadUpdated}
        onLeadDeleted={handleLeadDeleted}
        onUnqualify={handleUnqualifyLead}
      />
    </div>
  );
}
