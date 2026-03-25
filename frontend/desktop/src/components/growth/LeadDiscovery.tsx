import React, { useState, useEffect } from 'react';
import { icpsApi, leadsApi, artifactsApi } from '@/lib/api/growth';
import type { GrowthICP, GrowthLead, LeadCreate, ICPCreate, GrowthArtifact } from '@/lib/types/growth';
import { cn } from '@/lib/utils';
import {
  Users,
  Plus,
  Search,
  Filter,
  RefreshCw,
  Target,
  Sparkles,
  X,
  Wand2,
  Pencil,
  Trash2,
  Save,
  Upload,
} from 'lucide-react';
import { LeadCard } from './LeadCard';
import { LeadSidePanel } from './LeadSidePanel';
import { BulkUploadDialog } from './BulkUploadDialog';
import { useToast } from '@/components/ui/toaster';
import { useAppDialog } from '@/components/ui/app-dialog';
import { useBusiness } from '@/lib/business-context';
import { useAuth } from '@/lib/auth/auth-context';

interface LeadDiscoveryProps {
  onSelectLead?: (lead: GrowthLead) => void;
  compact?: boolean;
}

export function LeadDiscovery({ onSelectLead, compact = false }: LeadDiscoveryProps) {
  const { activeProfile, loading: businessLoading } = useBusiness();
  const { session, loading: authLoading } = useAuth();
  const [icps, setICPs] = useState<GrowthICP[]>([]);
  const [leads, setLeads] = useState<GrowthLead[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadingLeads, setLoadingLeads] = useState(false);

  const isInitializing = authLoading || businessLoading;
  const [selectedICP, setSelectedICP] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [stageFilter, setStageFilter] = useState<string>('all');
  const [showICPForm, setShowICPForm] = useState(false);
  const [showLeadForm, setShowLeadForm] = useState(false);
  const [showAIGenerateModal, setShowAIGenerateModal] = useState(false);
  const [generatingICP, setGeneratingICP] = useState(false);
  const [selectedLeadId, setSelectedLeadId] = useState<string | null>(null);
  const [openArtifactsTab, setOpenArtifactsTab] = useState(false);
  const [leadArtifactCounts, setLeadArtifactCounts] = useState<Record<string, number>>({});
  const [editingICP, setEditingICP] = useState<GrowthICP | null>(null);
  const [savingICP, setSavingICP] = useState(false);
  const [showBulkUpload, setShowBulkUpload] = useState(false);
  const { addToast } = useToast();
  const { confirm } = useAppDialog();

  // New ICP form state
  const [newICP, setNewICP] = useState({
    name: '',
    description: '',
    company_size: [] as string[],
    industries: '',
    job_titles: '',
  });

  // AI Generate ICP form state
  const [aiGenerateForm, setAIGenerateForm] = useState({
    description: '',
    product_context: '',
    industry_focus: '',
  });

  // New Lead form state
  const [newLead, setNewLead] = useState({
    name: '',
    title: '',
    company_name: '',
    email: '',
    linkedin_url: '',
  });

  // Edit ICP form state (derived from editingICP)
  const [editICPForm, setEditICPForm] = useState({
    name: '',
    description: '',
    industries: '',
    titles: '',
    company_sizes: [] as string[],
    regions: '',
    tech_stack: '',
    pain_points: '',
  });

  // Populate edit form when editingICP changes
  useEffect(() => {
    if (editingICP) {
      setEditICPForm({
        name: editingICP.name || '',
        description: editingICP.description || '',
        industries: editingICP.industries?.join(', ') || '',
        titles: editingICP.titles?.join(', ') || '',
        company_sizes: editingICP.company_sizes || [],
        regions: editingICP.regions?.join(', ') || '',
        tech_stack: editingICP.tech_stack?.join(', ') || '',
        pain_points: editingICP.trigger_signals?.join(', ') || '',
      });
    }
  }, [editingICP]);

  useEffect(() => {
    if (isInitializing) {
      setLoading(true);
      return;
    }
    if (!activeProfile?.id || !session?.access_token) {
      setICPs([]);
      setLeads([]);
      setLeadArtifactCounts({});
      setSelectedLeadId(null);
      setSelectedICP(null);
      setLoading(false);
      return;
    }
    fetchICPs();
    fetchLeads();
    fetchAllArtifactCounts();
  }, [isInitializing, activeProfile?.id, session?.access_token]);

  useEffect(() => {
    if (isInitializing) {
      return;
    }
    if (!activeProfile?.id || !session?.access_token) {
      setLeads([]);
      return;
    }
    fetchLeads();
  }, [selectedICP, stageFilter, isInitializing, activeProfile?.id, session?.access_token]);

  const fetchICPs = async () => {
    if (!activeProfile?.id || !session?.access_token) {
      setICPs([]);
      setLoading(false);
      return;
    }
    try {
      const data = await icpsApi.list();
      setICPs(data || []);
    } catch (err: any) {
      console.error('Failed to fetch ICPs:', err);
      addToast('Failed to load ICPs', 'error');
      setICPs([]);
    } finally {
      setLoading(false);
    }
  };

  const fetchLeads = async () => {
    if (!activeProfile?.id || !session?.access_token) {
      setLeads([]);
      setLoadingLeads(false);
      return;
    }
    setLoadingLeads(true);
    try {
      const params: { icp_id?: string; stage?: any } = {};
      if (selectedICP) params.icp_id = selectedICP;
      if (stageFilter !== 'all') params.stage = stageFilter;

      const data = await leadsApi.list(params);
      setLeads(data || []);
    } catch (err: any) {
      console.error('Failed to fetch leads:', err);
      addToast('Failed to load leads', 'error');
      setLeads([]);
    } finally {
      setLoadingLeads(false);
    }
  };

  // Fetch artifact counts for all leads to show badges
  const fetchAllArtifactCounts = async () => {
    if (!activeProfile?.id || !session?.access_token) {
      setLeadArtifactCounts({});
      return;
    }
    try {
      // Get all artifacts and count by lead_id
      const artifacts = await artifactsApi.list({});
      const counts: Record<string, number> = {};
      artifacts.forEach((artifact: GrowthArtifact) => {
        if (artifact.lead_id) {
          counts[artifact.lead_id] = (counts[artifact.lead_id] || 0) + 1;
        }
      });
      setLeadArtifactCounts(counts);
    } catch (err) {
      console.error('Failed to fetch artifact counts:', err);
    }
  };

  // Callback when user clicks "Generate Artifact" on a lead card
  const handleGenerateArtifact = (leadId: string) => {
    setSelectedLeadId(leadId);
    setOpenArtifactsTab(true);
  };

  // Callback when user clicks artifact count badge to view artifacts
  const handleViewArtifacts = (leadId: string) => {
    setSelectedLeadId(leadId);
    setOpenArtifactsTab(true);
  };

  const handleCreateICP = async () => {
    if (!newICP.name) {
      addToast('Please provide an ICP name', 'warning');
      return;
    }

    try {
      const icpData: ICPCreate = {
        name: newICP.name,
        description: newICP.description || undefined,
        company_sizes: newICP.company_size.length > 0 ? newICP.company_size : undefined,
        industries: newICP.industries ? newICP.industries.split(',').map(i => i.trim()).filter(Boolean) : undefined,
        titles: newICP.job_titles ? newICP.job_titles.split(',').map(j => j.trim()).filter(Boolean) : undefined,
      };
      await icpsApi.create(icpData);
      addToast('ICP created successfully', 'success');
      setShowICPForm(false);
      setNewICP({ name: '', description: '', company_size: [], industries: '', job_titles: '' });
      fetchICPs();
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to create ICP', 'error');
    }
  };

  const handleGenerateICP = async () => {
    if (!aiGenerateForm.description.trim()) {
      addToast('Please describe your ideal customer', 'warning');
      return;
    }

    setGeneratingICP(true);
    try {
      const icp = await icpsApi.generate({
        description: aiGenerateForm.description,
        product_context: aiGenerateForm.product_context || undefined,
        industry_focus: aiGenerateForm.industry_focus || undefined,
      });
      addToast('ICP generated successfully!', 'success');
      setShowAIGenerateModal(false);
      setAIGenerateForm({ description: '', product_context: '', industry_focus: '' });
      fetchICPs();
      // Select the newly created ICP
      setSelectedICP(icp.id);
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to generate ICP', 'error');
    } finally {
      setGeneratingICP(false);
    }
  };

  const handleUpdateICP = async () => {
    if (!editingICP) return;
    if (!editICPForm.name.trim()) {
      addToast('ICP name is required', 'warning');
      return;
    }

    setSavingICP(true);
    try {
      await icpsApi.update(editingICP.id, {
        name: editICPForm.name,
        description: editICPForm.description || undefined,
        industries: editICPForm.industries ? editICPForm.industries.split(',').map(i => i.trim()).filter(Boolean) : undefined,
        titles: editICPForm.titles ? editICPForm.titles.split(',').map(t => t.trim()).filter(Boolean) : undefined,
        company_sizes: editICPForm.company_sizes.length > 0 ? editICPForm.company_sizes : undefined,
        regions: editICPForm.regions ? editICPForm.regions.split(',').map(r => r.trim()).filter(Boolean) : undefined,
        tech_stack: editICPForm.tech_stack ? editICPForm.tech_stack.split(',').map(t => t.trim()).filter(Boolean) : undefined,
        trigger_signals: editICPForm.pain_points ? editICPForm.pain_points.split(',').map(p => p.trim()).filter(Boolean) : undefined,
      });
      addToast('ICP updated successfully', 'success');
      setEditingICP(null);
      fetchICPs();
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to update ICP', 'error');
    } finally {
      setSavingICP(false);
    }
  };

  const handleDeleteICP = async (icpId: string) => {
    const shouldDelete = await confirm({
      title: 'Delete ICP',
      message: 'Delete this ICP? This will not delete associated leads.',
      confirmText: 'Delete',
      cancelText: 'Cancel',
      destructive: true,
    });
    if (!shouldDelete) return;

    try {
      await icpsApi.delete(icpId);
      addToast('ICP deleted', 'success');
      setEditingICP(null);
      if (selectedICP === icpId) {
        setSelectedICP(null);
      }
      fetchICPs();
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to delete ICP', 'error');
    }
  };

  const handleCreateLead = async () => {
    if (!newLead.name) {
      addToast('Please provide a lead name', 'warning');
      return;
    }

    try {
      const leadData: LeadCreate = {
        name: newLead.name,
        title: newLead.title || undefined,
        company_name: newLead.company_name || undefined,
        email: newLead.email || undefined,
        linkedin_url: newLead.linkedin_url || undefined,
        icp_id: selectedICP || undefined,
      };
      await leadsApi.create(leadData);
      addToast('Lead created successfully', 'success');
      setShowLeadForm(false);
      setNewLead({ name: '', title: '', company_name: '', email: '', linkedin_url: '' });
      fetchLeads();
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to create lead', 'error');
    }
  };

  const handleEnrichLead = async (leadId: string) => {
    try {
      addToast('Starting lead enrichment...', 'info');
      await leadsApi.enrich(leadId);
      addToast('Lead enrichment started', 'success');
      // Refresh after a delay
      setTimeout(fetchLeads, 3000);
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to enrich lead', 'error');
    }
  };

  const handleUnqualifyLead = async (leadId: string) => {
    try {
      await leadsApi.unqualify(leadId);
      addToast('Lead unqualified and reverted to signal', 'success');
      setSelectedLeadId(null);
      fetchLeads();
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

  const filteredLeads = leads.filter(lead => {
    if (searchQuery) {
      const query = searchQuery.toLowerCase();
      return (
        lead.name.toLowerCase().includes(query) ||
        lead.company_name?.toLowerCase().includes(query) ||
        lead.email?.toLowerCase().includes(query)
      );
    }
    return true;
  });

  const stages = ['discovery', 'qualified', 'engaged', 'demo', 'proposal', 'negotiation', 'closed_won', 'closed_lost'];

  if (loading || isInitializing) {
    return (
      <div className={cn("flex items-center justify-center", compact ? "py-10" : "py-20")}>
        <RefreshCw className="w-8 h-8 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (!activeProfile?.id) {
    return (
      <div className={cn("flex flex-col items-center justify-center text-center", compact ? "py-10" : "py-20")}>
        <Users className="w-12 h-12 text-muted-foreground mb-4" />
        <p className="text-muted-foreground">Select a business profile to view leads</p>
      </div>
    );
  }

  return (
    <div className={cn("space-y-6", compact && "space-y-4")}>
      {/* Header */}
      <div className={cn("flex flex-col justify-between gap-4", !compact && "sm:flex-row sm:items-center")}>
        <div className="min-w-0">
          <h2 className={cn("font-bold", compact ? "text-xl" : "text-2xl")}>Lead Discovery</h2>
          <p className="text-muted-foreground mt-1">
            Manage ICPs and discover qualified leads
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => setShowBulkUpload(true)}
            className={cn(
              "flex items-center gap-2 border border-border rounded-lg font-medium hover:bg-secondary transition-colors",
              compact ? "px-3 py-1.5 text-sm" : "px-4 py-2"
            )}
          >
            <Upload className="w-4 h-4" />
            Upload CSV
          </button>
          <button
            onClick={() => setShowLeadForm(true)}
            className={cn(
              "flex items-center gap-2 bg-primary text-primary-foreground rounded-lg font-medium hover:bg-primary/90 transition-colors",
              compact ? "px-3 py-1.5 text-sm" : "px-4 py-2"
            )}
          >
            <Plus className="w-4 h-4" />
            Add Lead
          </button>
        </div>
      </div>

      {/* ICP Section */}
      <div className="bg-card border border-border rounded-xl p-4">
        <div className="flex items-center justify-between mb-4">
          <div className="flex items-center gap-2">
            <Target className="w-5 h-5 text-primary" />
            <h3 className="font-semibold">Ideal Customer Profiles</h3>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={() => setShowAIGenerateModal(true)}
              className={cn(
                "flex items-center gap-1.5 bg-gradient-to-r from-purple-500 to-pink-500 text-white rounded-lg font-medium hover:from-purple-600 hover:to-pink-600 transition-colors",
                compact ? "px-2.5 py-1 text-xs" : "px-3 py-1.5 text-sm"
              )}
            >
              <Sparkles className="w-4 h-4" />
              Generate
            </button>
            <button
              onClick={() => setShowICPForm(!showICPForm)}
              className={cn(
                "flex items-center gap-1 text-primary hover:text-primary/80 transition-colors",
                compact ? "text-xs" : "text-sm"
              )}
            >
              <Plus className="w-4 h-4" />
              Manual
            </button>
          </div>
        </div>

        {/* ICP Form */}
        {showICPForm && (
          <div className="mb-4 p-4 bg-card border border-border rounded-lg space-y-3">
            <input
              type="text"
              placeholder="ICP Name (e.g., Enterprise CFO)"
              value={newICP.name}
              onChange={(e) => setNewICP({ ...newICP, name: e.target.value })}
              className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
            />
            <textarea
              placeholder="Description"
              value={newICP.description}
              onChange={(e) => setNewICP({ ...newICP, description: e.target.value })}
              className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50 resize-none"
              rows={2}
            />
            <div className={cn("grid gap-3", compact ? "grid-cols-1" : "grid-cols-2")}>
              <input
                type="text"
                placeholder="Industries (comma-separated)"
                value={newICP.industries}
                onChange={(e) => setNewICP({ ...newICP, industries: e.target.value })}
                className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
              />
              <input
                type="text"
                placeholder="Job Titles (comma-separated)"
                value={newICP.job_titles}
                onChange={(e) => setNewICP({ ...newICP, job_titles: e.target.value })}
                className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
              />
            </div>
            <div className="flex flex-wrap gap-2">
              {['1-50', '51-200', '201-500', '500-1000', '1000+'].map((size) => (
                <label key={size} className="flex items-center gap-1.5 text-sm">
                  <input
                    type="checkbox"
                    checked={newICP.company_size.includes(size)}
                    onChange={(e) => {
                      if (e.target.checked) {
                        setNewICP({ ...newICP, company_size: [...newICP.company_size, size] });
                      } else {
                        setNewICP({ ...newICP, company_size: newICP.company_size.filter(s => s !== size) });
                      }
                    }}
                    className="rounded border-border"
                  />
                  <span>{size}</span>
                </label>
              ))}
            </div>
            <div className="flex justify-end gap-2">
              <button
                onClick={() => setShowICPForm(false)}
                className="px-3 py-1.5 text-sm hover:bg-secondary rounded-lg transition-colors"
              >
                Cancel
              </button>
              <button
                onClick={handleCreateICP}
                className="px-3 py-1.5 text-sm bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 transition-colors"
              >
                Create ICP
              </button>
            </div>
          </div>
        )}

        {/* ICP Cards */}
        <div className={cn("grid gap-3", compact ? "grid-cols-2" : "grid-cols-1 sm:grid-cols-2 lg:grid-cols-4")}>
          <button
            onClick={() => setSelectedICP(null)}
            className={cn(
              "p-4 rounded-lg border text-left transition-all",
              selectedICP === null
                ? "border-primary bg-primary/5"
                : "border-border hover:border-primary/50"
            )}
          >
            <div className="flex items-center justify-between mb-2">
              <Users className="w-5 h-5 text-muted-foreground" />
              <span className="text-lg font-bold">{leads.length}</span>
            </div>
            <div className="font-medium">All Leads</div>
          </button>

          {icps.map((icp) => (
            <div
              key={icp.id}
              className={cn(
                "p-4 rounded-lg border text-left transition-all relative group",
                selectedICP === icp.id
                  ? "border-primary bg-primary/5"
                  : "border-border hover:border-primary/50"
              )}
            >
              {/* Edit button */}
              <button
                onClick={(e) => {
                  e.stopPropagation();
                  setEditingICP(icp);
                }}
                className="absolute top-2 right-2 p-1.5 rounded-lg opacity-0 group-hover:opacity-100 hover:bg-secondary transition-all"
                title="Edit ICP"
              >
                <Pencil className="w-3.5 h-3.5 text-muted-foreground" />
              </button>

              {/* Clickable area to select ICP */}
              <button
                onClick={() => setSelectedICP(icp.id)}
                className="w-full text-left"
              >
                <div className="flex items-center justify-between mb-2">
                  <Target className="w-5 h-5 text-primary" />
                  <span className="text-lg font-bold">0</span>
                </div>
                <div className="font-medium truncate pr-6">{icp.name}</div>
              </button>
            </div>
          ))}
        </div>
      </div>

      {/* Lead Form Modal */}
      {showLeadForm && (
        <div className="fixed inset-0 z-50 bg-transparent flex items-center justify-center p-4">
          <div className="bg-card border border-border rounded-xl p-6 w-full max-w-md">
            <h3 className="text-lg font-semibold mb-4">Add New Lead</h3>
            <div className="space-y-3">
              <input
                type="text"
                placeholder="Full Name *"
                value={newLead.name}
                onChange={(e) => setNewLead({ ...newLead, name: e.target.value })}
                className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
              />
              <input
                type="text"
                placeholder="Job Title"
                value={newLead.title}
                onChange={(e) => setNewLead({ ...newLead, title: e.target.value })}
                className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
              />
              <input
                type="text"
                placeholder="Company Name"
                value={newLead.company_name}
                onChange={(e) => setNewLead({ ...newLead, company_name: e.target.value })}
                className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
              />
              <input
                type="email"
                placeholder="Email"
                value={newLead.email}
                onChange={(e) => setNewLead({ ...newLead, email: e.target.value })}
                className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
              />
              <input
                type="url"
                placeholder="LinkedIn URL"
                value={newLead.linkedin_url}
                onChange={(e) => setNewLead({ ...newLead, linkedin_url: e.target.value })}
                className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
              />
            </div>
            <div className="flex justify-end gap-2 mt-6">
              <button
                onClick={() => setShowLeadForm(false)}
                className="px-4 py-2 text-sm hover:bg-secondary rounded-lg transition-colors"
              >
                Cancel
              </button>
              <button
                onClick={handleCreateLead}
                className="px-4 py-2 text-sm bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 transition-colors"
              >
                Add Lead
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Leads Section */}
      <div className="space-y-4">
        {/* Filters */}
        <div className="flex flex-col sm:flex-row gap-3">
          <div className="relative flex-1">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
            <input
              type="text"
              placeholder="Search leads..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="w-full pl-10 pr-4 py-2 bg-card border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
            />
          </div>
          <div className="flex items-center gap-2">
            <Filter className="w-4 h-4 text-muted-foreground" />
            <select
              value={stageFilter}
              onChange={(e) => setStageFilter(e.target.value)}
              className="px-3 py-2 bg-card border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
            >
              <option value="all">All Stages</option>
              {stages.map(stage => (
                <option key={stage} value={stage}>
                  {stage.replace('_', ' ').replace(/\b\w/g, l => l.toUpperCase())}
                </option>
              ))}
            </select>
          </div>
        </div>

        {/* Leads Grid */}
        {loadingLeads ? (
          <div className="flex items-center justify-center py-12">
            <RefreshCw className="w-6 h-6 animate-spin text-muted-foreground" />
          </div>
        ) : filteredLeads.length > 0 ? (
          <div className={cn("grid gap-4", compact ? "grid-cols-1 sm:grid-cols-2" : "grid-cols-1 sm:grid-cols-2 lg:grid-cols-3")}>
            {filteredLeads.map((lead) => (
              <LeadCard
                key={lead.id}
                id={lead.id}
                name={lead.name}
                title={lead.title}
                company={lead.company_name}
                email={lead.email}
                linkedinUrl={lead.linkedin_url}
                twitterHandle={lead.twitter_handle}
                score={lead.icp_score}
                icpMatch={lead.icp_name}
                stage={lead.stage}
                assignees={lead.assignees || []}
                enrichedData={lead.enrichment_data}
                createdAt={lead.created_at}
                artifactCount={leadArtifactCounts[lead.id] || 0}
                onEnrich={handleEnrichLead}
                onUnqualify={handleUnqualifyLead}
                onGenerateArtifact={handleGenerateArtifact}
                onViewArtifacts={handleViewArtifacts}
                onClick={() => {
                  setSelectedLeadId(lead.id);
                  setOpenArtifactsTab(false);
                  onSelectLead?.(lead);
                }}
              />
            ))}
          </div>
        ) : (
          <div className="flex flex-col items-center justify-center py-12 text-center">
            <Users className="w-12 h-12 text-muted-foreground/30 mb-4" />
            <h3 className="font-semibold mb-1">No leads found</h3>
            <p className="text-sm text-muted-foreground">
              Add leads manually or convert signals from the Demand Radar
            </p>
          </div>
        )}
      </div>

      {/* Lead Side Panel */}
      <LeadSidePanel
        leadId={selectedLeadId}
        isOpen={!!selectedLeadId}
        onClose={() => { setSelectedLeadId(null); setOpenArtifactsTab(false); }}
        onLeadUpdated={handleLeadUpdated}
        onLeadDeleted={handleLeadDeleted}
        onUnqualify={handleUnqualifyLead}
        initialTab={openArtifactsTab ? 'artifacts' : 'details'}
        onArtifactCreated={() => fetchAllArtifactCounts()}
      />

      {/* AI Generate ICP Modal */}
      {showAIGenerateModal && (
        <>
          <div
            className="fixed inset-0 bg-transparent z-50"
            onClick={() => setShowAIGenerateModal(false)}
          />
          <div className="fixed top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-full max-w-lg bg-card border border-border rounded-xl shadow-2xl z-50 p-6">
            <div className="flex items-center justify-between mb-4">
              <div className="flex items-center gap-2">
                <div className="p-2 bg-gradient-to-r from-purple-500 to-pink-500 rounded-lg">
                  <Wand2 className="w-5 h-5 text-white" />
                </div>
                <div>
                  <h3 className="text-lg font-semibold">Generate ICP with AI</h3>
                  <p className="text-sm text-muted-foreground">Describe your ideal customer and let AI fill in the details</p>
                </div>
              </div>
              <button
                onClick={() => setShowAIGenerateModal(false)}
                className="p-1 hover:bg-secondary rounded-lg transition-colors"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="space-y-4">
              {/* Description - Main input */}
              <div>
                <label className="block text-sm font-medium mb-2">
                  Describe your ideal customer <span className="text-red-500">*</span>
                </label>
                <textarea
                  value={aiGenerateForm.description}
                  onChange={(e) => setAIGenerateForm({ ...aiGenerateForm, description: e.target.value })}
                  placeholder="E.g., Finance leaders at mid-market B2B SaaS companies who are struggling with manual revenue recognition and compliance reporting. They need to close books faster and reduce audit risk."
                  rows={4}
                  className="w-full px-3 py-2 bg-secondary rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50 resize-none"
                  autoFocus
                />
                <p className="text-xs text-muted-foreground mt-1">
                  Be specific about role, company type, pain points, and goals
                </p>
              </div>

              {/* Product Context */}
              <div>
                <label className="block text-sm font-medium mb-2">
                  What does your product/service do? (optional)
                </label>
                <textarea
                  value={aiGenerateForm.product_context}
                  onChange={(e) => setAIGenerateForm({ ...aiGenerateForm, product_context: e.target.value })}
                  placeholder="E.g., AI-powered accounting automation platform that automates revenue recognition, intercompany transactions, and financial close processes."
                  rows={2}
                  className="w-full px-3 py-2 bg-secondary rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50 resize-none"
                />
              </div>

              {/* Industry Focus */}
              <div>
                <label className="block text-sm font-medium mb-2">
                  Industry focus (optional)
                </label>
                <input
                  type="text"
                  value={aiGenerateForm.industry_focus}
                  onChange={(e) => setAIGenerateForm({ ...aiGenerateForm, industry_focus: e.target.value })}
                  placeholder="E.g., SaaS, FinTech, Healthcare Tech"
                  className="w-full px-3 py-2 bg-secondary rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                />
              </div>

              {/* What AI will generate */}
              <div className="p-3 bg-secondary/50 rounded-lg">
                <p className="text-xs font-medium text-muted-foreground mb-2">AI will generate:</p>
                <div className="flex flex-wrap gap-2">
                  {['ICP Name', 'Industries', 'Company Sizes', 'Job Titles', 'Regions', 'Pain Points', 'Tech Stack'].map((item) => (
                    <span
                      key={item}
                      className="px-2 py-0.5 bg-primary/10 text-primary rounded text-xs font-medium"
                    >
                      {item}
                    </span>
                  ))}
                </div>
              </div>

              {/* Generate button */}
              <button
                onClick={handleGenerateICP}
                disabled={generatingICP || !aiGenerateForm.description.trim()}
                className={cn(
                  "w-full flex items-center justify-center gap-2 bg-gradient-to-r from-purple-500 to-pink-500 text-white rounded-lg font-medium hover:from-purple-600 hover:to-pink-600 transition-colors disabled:opacity-50 disabled:cursor-not-allowed",
                  compact ? "px-3 py-2 text-sm" : "px-4 py-2.5"
                )}
              >
                {generatingICP ? (
                  <>
                    <RefreshCw className="w-4 h-4 animate-spin" />
                    Generating...
                  </>
                ) : (
                  <>
                    <Sparkles className="w-4 h-4" />
                    Generate
                  </>
                )}
              </button>
            </div>
          </div>
        </>
      )}

      {/* Edit ICP Modal */}
      {editingICP && (
        <>
          <div
            className="fixed inset-0 bg-transparent z-50"
            onClick={() => setEditingICP(null)}
          />
          <div className="fixed top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-full max-w-lg bg-card border border-border rounded-xl shadow-2xl z-50 p-6 max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between mb-4">
              <div className="flex items-center gap-2">
                <div className="p-2 bg-primary/10 rounded-lg">
                  <Target className="w-5 h-5 text-primary" />
                </div>
                <div>
                  <h3 className="text-lg font-semibold">Edit ICP</h3>
                  <p className="text-sm text-muted-foreground">Update ideal customer profile details</p>
                </div>
              </div>
              <button
                onClick={() => setEditingICP(null)}
                className="p-1 hover:bg-secondary rounded-lg transition-colors"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="space-y-4">
              {/* Name */}
              <div>
                <label className="block text-sm font-medium mb-2">
                  ICP Name <span className="text-red-500">*</span>
                </label>
                <input
                  type="text"
                  value={editICPForm.name}
                  onChange={(e) => setEditICPForm({ ...editICPForm, name: e.target.value })}
                  placeholder="E.g., Enterprise CFO"
                  className="w-full px-3 py-2 bg-secondary rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                />
              </div>

              {/* Description */}
              <div>
                <label className="block text-sm font-medium mb-2">Description</label>
                <textarea
                  value={editICPForm.description}
                  onChange={(e) => setEditICPForm({ ...editICPForm, description: e.target.value })}
                  placeholder="Brief description of this ideal customer..."
                  rows={2}
                  className="w-full px-3 py-2 bg-secondary rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50 resize-none"
                />
              </div>

              {/* Industries */}
              <div>
                <label className="block text-sm font-medium mb-2">Industries</label>
                <input
                  type="text"
                  value={editICPForm.industries}
                  onChange={(e) => setEditICPForm({ ...editICPForm, industries: e.target.value })}
                  placeholder="SaaS, FinTech, Healthcare (comma-separated)"
                  className="w-full px-3 py-2 bg-secondary rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                />
              </div>

              {/* Job Titles */}
              <div>
                <label className="block text-sm font-medium mb-2">Job Titles</label>
                <input
                  type="text"
                  value={editICPForm.titles}
                  onChange={(e) => setEditICPForm({ ...editICPForm, titles: e.target.value })}
                  placeholder="CFO, VP Finance, Controller (comma-separated)"
                  className="w-full px-3 py-2 bg-secondary rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                />
              </div>

              {/* Company Sizes */}
              <div>
                <label className="block text-sm font-medium mb-2">Company Sizes</label>
                <div className="flex flex-wrap gap-2">
                  {['1-50', '51-200', '201-500', '501-1000', '1000+'].map((size) => (
                    <label key={size} className="flex items-center gap-1.5 text-sm">
                      <input
                        type="checkbox"
                        checked={editICPForm.company_sizes.includes(size)}
                        onChange={(e) => {
                          if (e.target.checked) {
                            setEditICPForm({ ...editICPForm, company_sizes: [...editICPForm.company_sizes, size] });
                          } else {
                            setEditICPForm({ ...editICPForm, company_sizes: editICPForm.company_sizes.filter(s => s !== size) });
                          }
                        }}
                        className="rounded border-border"
                      />
                      <span>{size}</span>
                    </label>
                  ))}
                </div>
              </div>

              {/* Regions */}
              <div>
                <label className="block text-sm font-medium mb-2">Regions</label>
                <input
                  type="text"
                  value={editICPForm.regions}
                  onChange={(e) => setEditICPForm({ ...editICPForm, regions: e.target.value })}
                  placeholder="US, Europe, APAC (comma-separated)"
                  className="w-full px-3 py-2 bg-secondary rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                />
              </div>

              {/* Tech Stack */}
              <div>
                <label className="block text-sm font-medium mb-2">Tech Stack</label>
                <input
                  type="text"
                  value={editICPForm.tech_stack}
                  onChange={(e) => setEditICPForm({ ...editICPForm, tech_stack: e.target.value })}
                  placeholder="Salesforce, NetSuite, QuickBooks (comma-separated)"
                  className="w-full px-3 py-2 bg-secondary rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                />
              </div>

              {/* Pain Points */}
              <div>
                <label className="block text-sm font-medium mb-2">Pain Points / Trigger Signals</label>
                <input
                  type="text"
                  value={editICPForm.pain_points}
                  onChange={(e) => setEditICPForm({ ...editICPForm, pain_points: e.target.value })}
                  placeholder="Manual processes, Slow close times (comma-separated)"
                  className="w-full px-3 py-2 bg-secondary rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                />
              </div>

              {/* Actions */}
              <div className="flex items-center justify-between pt-4 border-t border-border">
                <button
                  onClick={() => handleDeleteICP(editingICP.id)}
                  className="flex items-center gap-1.5 px-3 py-2 text-red-500 hover:bg-red-100 dark:hover:bg-red-900/30 rounded-lg text-sm transition-colors"
                >
                  <Trash2 className="w-4 h-4" />
                  Delete ICP
                </button>
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => setEditingICP(null)}
                    className="px-4 py-2 text-sm hover:bg-secondary rounded-lg transition-colors"
                  >
                    Cancel
                  </button>
                  <button
                    onClick={handleUpdateICP}
                    disabled={savingICP || !editICPForm.name.trim()}
                    className="flex items-center gap-2 px-4 py-2 text-sm bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 transition-colors disabled:opacity-50"
                  >
                    {savingICP ? (
                      <>
                        <RefreshCw className="w-4 h-4 animate-spin" />
                        Saving...
                      </>
                    ) : (
                      <>
                        <Save className="w-4 h-4" />
                        Save Changes
                      </>
                    )}
                  </button>
                </div>
              </div>
            </div>
          </div>
        </>
      )}

      {/* Bulk Upload Dialog */}
      <BulkUploadDialog
        isOpen={showBulkUpload}
        onClose={() => setShowBulkUpload(false)}
        onSuccess={() => fetchLeads()}
        icps={icps}
      />
    </div>
  );
}
