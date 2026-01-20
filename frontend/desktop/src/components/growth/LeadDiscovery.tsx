import React, { useState, useEffect } from 'react';
import { icpsApi, leadsApi } from '@/lib/api/growth';
import type { GrowthICP, GrowthLead, LeadCreate, ICPCreate } from '@/lib/types/growth';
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
} from 'lucide-react';
import { LeadCard } from './LeadCard';
import { LeadSidePanel } from './LeadSidePanel';
import { useToast } from '@/components/ui/toaster';

export function LeadDiscovery() {
  const [icps, setICPs] = useState<GrowthICP[]>([]);
  const [leads, setLeads] = useState<GrowthLead[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadingLeads, setLoadingLeads] = useState(false);
  const [selectedICP, setSelectedICP] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [stageFilter, setStageFilter] = useState<string>('all');
  const [showICPForm, setShowICPForm] = useState(false);
  const [showLeadForm, setShowLeadForm] = useState(false);
  const [showAIGenerateModal, setShowAIGenerateModal] = useState(false);
  const [generatingICP, setGeneratingICP] = useState(false);
  const [selectedLeadId, setSelectedLeadId] = useState<string | null>(null);
  const { addToast } = useToast();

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

  useEffect(() => {
    fetchICPs();
    fetchLeads();
  }, []);

  useEffect(() => {
    fetchLeads();
  }, [selectedICP, stageFilter]);

  const fetchICPs = async () => {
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
          <h2 className="text-2xl font-bold">Lead Discovery</h2>
          <p className="text-muted-foreground mt-1">
            Manage ICPs and discover qualified leads
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => setShowLeadForm(true)}
            className="flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg font-medium hover:bg-primary/90 transition-colors"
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
              className="flex items-center gap-1.5 px-3 py-1.5 bg-gradient-to-r from-purple-500 to-pink-500 text-white rounded-lg text-sm font-medium hover:from-purple-600 hover:to-pink-600 transition-colors"
            >
              <Sparkles className="w-4 h-4" />
              Generate with AI
            </button>
            <button
              onClick={() => setShowICPForm(!showICPForm)}
              className="flex items-center gap-1 text-sm text-primary hover:text-primary/80 transition-colors"
            >
              <Plus className="w-4 h-4" />
              Manual
            </button>
          </div>
        </div>

        {/* ICP Form */}
        {showICPForm && (
          <div className="mb-4 p-4 bg-secondary/30 rounded-lg space-y-3">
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
            <div className="grid grid-cols-2 gap-3">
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
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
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
            <button
              key={icp.id}
              onClick={() => setSelectedICP(icp.id)}
              className={cn(
                "p-4 rounded-lg border text-left transition-all",
                selectedICP === icp.id
                  ? "border-primary bg-primary/5"
                  : "border-border hover:border-primary/50"
              )}
            >
              <div className="flex items-center justify-between mb-2">
                <Target className="w-5 h-5 text-primary" />
                <span className="text-lg font-bold">{icp.lead_count || 0}</span>
              </div>
              <div className="font-medium truncate">{icp.name}</div>
              {icp.conversion_rate && (
                <div className="text-xs text-muted-foreground mt-1">
                  {icp.conversion_rate}% conversion
                </div>
              )}
            </button>
          ))}
        </div>
      </div>

      {/* Lead Form Modal */}
      {showLeadForm && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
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
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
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
                onEnrich={handleEnrichLead}
                onUnqualify={handleUnqualifyLead}
                onClick={(id) => setSelectedLeadId(id)}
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
        onClose={() => setSelectedLeadId(null)}
        onLeadUpdated={handleLeadUpdated}
        onLeadDeleted={handleLeadDeleted}
        onUnqualify={handleUnqualifyLead}
      />

      {/* AI Generate ICP Modal */}
      {showAIGenerateModal && (
        <>
          <div
            className="fixed inset-0 bg-black/50 z-50"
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
                className="w-full flex items-center justify-center gap-2 px-4 py-2.5 bg-gradient-to-r from-purple-500 to-pink-500 text-white rounded-lg font-medium hover:from-purple-600 hover:to-pink-600 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {generatingICP ? (
                  <>
                    <RefreshCw className="w-4 h-4 animate-spin" />
                    Generating ICP...
                  </>
                ) : (
                  <>
                    <Sparkles className="w-4 h-4" />
                    Generate ICP
                  </>
                )}
              </button>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
