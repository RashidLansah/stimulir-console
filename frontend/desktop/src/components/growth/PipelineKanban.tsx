import React, { useState, useEffect, useCallback } from 'react';
import { pipelineApi, leadsApi } from '@/lib/api/growth';
import type { GrowthLead, PipelineStats, PipelineStage } from '@/lib/types/growth';
import { cn } from '@/lib/utils';
import { formatCurrencyCompact } from '@/lib/utils/currency';
import { useCurrency } from '@/lib/stores/currency-store';
import { CurrencySelector } from '@/components/ui/CurrencySelector';
import { 
  RefreshCw,
  Search,
  MoreHorizontal,
  Users,
} from 'lucide-react';
import { LeadCard } from './LeadCard';
import { useToast } from '@/components/ui/toaster';

// Pipeline stages for leads - signals are handled separately in Demand Radar
const PIPELINE_STAGES: { id: PipelineStage; label: string; color: string }[] = [
  { id: 'qualified', label: 'Qualified', color: 'bg-cyan-500' },
  { id: 'contacted', label: 'Contacted', color: 'bg-indigo-500' },
  { id: 'engaged', label: 'Engaged', color: 'bg-green-500' },
  { id: 'demo', label: 'Demo', color: 'bg-yellow-500' },
  { id: 'converted', label: 'Converted', color: 'bg-emerald-500' },
  { id: 'lost', label: 'Lost', color: 'bg-red-500' },
];

export function PipelineKanban() {
  const [leads, setLeads] = useState<GrowthLead[]>([]);
  const [stats, setStats] = useState<PipelineStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [searchQuery, setSearchQuery] = useState('');
  const [draggedLead, setDraggedLead] = useState<GrowthLead | null>(null);
  const [dragOverStage, setDragOverStage] = useState<string | null>(null);
  const { addToast } = useToast();

  useEffect(() => {
    fetchPipelineData();
  }, []);

  const fetchPipelineData = async () => {
    setLoading(true);
    try {
      const [kanbanData, statsData] = await Promise.all([
        pipelineApi.getKanban(),
        pipelineApi.getStats(),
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
    } catch (err: any) {
      console.error('Failed to fetch pipeline data:', err);
      addToast('Failed to load pipeline', 'error');
      setLeads([]);
      setStats(null);
    } finally {
      setLoading(false);
    }
  };

  const handleDragStart = useCallback((e: React.DragEvent, lead: GrowthLead) => {
    setDraggedLead(lead);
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

  const handleDrop = useCallback(async (e: React.DragEvent, targetStage: PipelineStage) => {
    e.preventDefault();
    setDragOverStage(null);

    if (!draggedLead || draggedLead.stage === targetStage) {
      setDraggedLead(null);
      return;
    }

    const leadId = draggedLead.id;
    const previousStage = draggedLead.stage;

    // Optimistic update
    setLeads(prev => prev.map(lead => 
      lead.id === leadId ? { ...lead, stage: targetStage } : lead
    ));

    try {
      await leadsApi.updateStage(leadId, { stage: targetStage });
      addToast(`Moved to ${targetStage.replace('_', ' ')}`, 'success');
    } catch (err: any) {
      // Revert on error
      setLeads(prev => prev.map(lead => 
        lead.id === leadId ? { ...lead, stage: previousStage } : lead
      ));
      addToast(err.response?.data?.detail || 'Failed to move lead', 'error');
    }

    setDraggedLead(null);
  }, [draggedLead, addToast]);

  const currency = useCurrency();

  const handleUnqualifyLead = async (leadId: string) => {
    try {
      await leadsApi.unqualify(leadId);
      addToast('Lead unqualified and reverted to signal', 'success');
      fetchPipelineData();
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to unqualify lead', 'error');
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
                <span className="font-medium">{formatCurrencyCompact(stats.total_value, currency)}</span>
                <span className="text-muted-foreground">pipeline</span>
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
            const stageLeads = getLeadsByStage(stage.id);
            const stageStats = stats?.by_stage?.[stage.id];
            const isDropTarget = dragOverStage === stage.id;
            
            return (
              <div
                key={stage.id}
                className={cn(
                  "w-80 flex-shrink-0 bg-secondary/30 rounded-xl border-2 border-transparent transition-all",
                  isDropTarget && "border-primary bg-primary/5"
                )}
                onDragOver={(e) => handleDragOver(e, stage.id)}
                onDragLeave={handleDragLeave}
                onDrop={(e) => handleDrop(e, stage.id)}
              >
                {/* Stage Header */}
                <div className="p-3 border-b border-border">
                  <div className="flex items-center justify-between mb-1">
                    <div className="flex items-center gap-2">
                      <div className={cn("w-2 h-2 rounded-full", stage.color)} />
                      <h3 className="font-semibold text-sm">{stage.label}</h3>
                      <span className="px-1.5 py-0.5 bg-secondary rounded text-xs font-medium">
                        {stageLeads.length}
                      </span>
                    </div>
                    <button className="p-1 hover:bg-secondary rounded transition-colors">
                      <MoreHorizontal className="w-4 h-4 text-muted-foreground" />
                    </button>
                  </div>
                  {stageStats && stageStats.value > 0 && (
                    <div className="text-xs text-muted-foreground">
                      {formatCurrencyCompact(stageStats.value, currency)}
                    </div>
                  )}
                </div>

                {/* Leads List */}
                <div className="p-2 space-y-2 min-h-[200px] max-h-[calc(100vh-350px)] overflow-y-auto">
                  {stageLeads.map((lead) => (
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
                      />
                      {lead.deal_value && (
                        <div className="mt-1 px-3 py-1 bg-card border border-border rounded-b-lg text-xs text-muted-foreground">
                          {formatCurrencyCompact(lead.deal_value, currency)}
                        </div>
                      )}
                    </div>
                  ))}
                  
                  {stageLeads.length === 0 && (
                    <div className="flex flex-col items-center justify-center py-8 text-center">
                      <div className={cn(
                        "w-8 h-8 rounded-full flex items-center justify-center mb-2",
                        stage.color.replace('bg-', 'bg-opacity-20 ')
                      )}>
                        <div className={cn("w-3 h-3 rounded-full", stage.color)} />
                      </div>
                      <p className="text-xs text-muted-foreground">
                        No leads in {stage.label.toLowerCase()}
                      </p>
                    </div>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
