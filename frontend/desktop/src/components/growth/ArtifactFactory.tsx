import React, { useState, useEffect } from 'react';
import { artifactsApi, notionApi, leadsApi, playbooksApi } from '@/lib/api/growth';
import type { GrowthArtifact, ArtifactCreate, ArtifactGenerateRequest, ArtifactType, ArtifactStatus, GrowthLead, GrowthPlaybook } from '@/lib/types/growth';
import { cn } from '@/lib/utils';
import {
  Package,
  Plus,
  Sparkles,
  RefreshCw,
  Search,
  Filter,
  Edit,
  Edit2,
  Copy,
  ExternalLink,
  Send,
  FileText,
  Mail,
  MessageSquare,
  Calculator,
  Presentation,
  CheckCircle2,
  User,
  X,
  BookOpen,
  Trash2,
} from 'lucide-react';
import { useToast } from '@/components/ui/toaster';
import { ArtifactContentEditor } from './ArtifactContentEditor';

const ARTIFACT_TYPES: { value: ArtifactType; label: string; icon: React.ComponentType<{ className?: string }> }[] = [
  { value: 'cold_email', label: 'Cold Email', icon: Mail },
  { value: 'linkedin_message', label: 'LinkedIn Message', icon: MessageSquare },
  { value: 'blog_post', label: 'Blog Post', icon: FileText },
  { value: 'case_study', label: 'Case Study', icon: FileText },
  { value: 'one_pager', label: 'One-Pager', icon: FileText },
  { value: 'battlecard', label: 'Battlecard', icon: Presentation },
  { value: 'roi_calculator', label: 'ROI Calculator', icon: Calculator },
  { value: 'demo_script', label: 'Discovery Call Script', icon: BookOpen },
  { value: 'onboarding_guide', label: 'Onboarding Guide', icon: FileText },
  { value: 'content_chain', label: 'Content Chain', icon: Sparkles },
  { value: 'research_company', label: 'Company Research', icon: Search },
];

export function ArtifactFactory() {
  const [artifacts, setArtifacts] = useState<GrowthArtifact[]>([]);
  const [leads, setLeads] = useState<GrowthLead[]>([]);
  const [playbooks, setPlaybooks] = useState<GrowthPlaybook[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedArtifact, setSelectedArtifact] = useState<GrowthArtifact | null>(null);
  const [isEditingArtifact, setIsEditingArtifact] = useState(false);
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [typeFilter, setTypeFilter] = useState<string>('all');
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [leadFilter, setLeadFilter] = useState<string>('all');
  const [showGenerateModal, setShowGenerateModal] = useState(false);
  const [isGenerating, setIsGenerating] = useState(false);
  const [selectedLead, setSelectedLead] = useState<GrowthLead | null>(null);
  const [selectedPlaybook, setSelectedPlaybook] = useState<GrowthPlaybook | null>(null);
  const { addToast } = useToast();

  // Generate form state
  const [generateForm, setGenerateForm] = useState<ArtifactGenerateRequest>({
    artifact_type: 'cold_email',
    icp_id: undefined,
    playbook_id: undefined,
    lead_id: undefined,
    context: undefined,
  });

  useEffect(() => {
    fetchArtifacts();
    fetchLeads();
    fetchPlaybooks();
  }, [typeFilter, statusFilter, leadFilter]);

  const fetchArtifacts = async () => {
    setLoading(true);
    try {
      const params: { artifact_type?: ArtifactType; status?: ArtifactStatus; lead_id?: string } = {};
      if (typeFilter !== 'all') params.artifact_type = typeFilter as ArtifactType;
      if (statusFilter !== 'all') params.status = statusFilter as ArtifactStatus;
      if (leadFilter !== 'all') params.lead_id = leadFilter;

      const data = await artifactsApi.list(params);
      setArtifacts(data || []);
    } catch (err: any) {
      console.error('Failed to fetch artifacts:', err);
      addToast('Failed to load artifacts', 'error');
      setArtifacts([]);
    } finally {
      setLoading(false);
    }
  };

  const fetchLeads = async () => {
    try {
      const data = await leadsApi.list({ limit: 100 });
      setLeads(data || []);
    } catch (err: any) {
      console.error('Failed to fetch leads:', err);
      setLeads([]);
    }
  };

  const fetchPlaybooks = async () => {
    try {
      const data = await playbooksApi.list();
      // Only show active playbooks
      setPlaybooks((data || []).filter(p => p.status !== 'archived'));
    } catch (err: any) {
      console.error('Failed to fetch playbooks:', err);
      setPlaybooks([]);
    }
  };

  const handleGenerateArtifact = async () => {
    setIsGenerating(true);
    try {
      // Build request with lead context if a lead is selected
      const request: ArtifactGenerateRequest = {
        ...generateForm,
      };

      if (selectedLead) {
        request.lead_id = selectedLead.id;
        request.lead_context = {
          name: selectedLead.name,
          company: selectedLead.company_name,
          title: selectedLead.title,
          email: selectedLead.email,
          linkedin_url: selectedLead.linkedin_url,
          notes: selectedLead.notes,
        };
      }

      if (selectedPlaybook) {
        request.playbook_id = selectedPlaybook.id;
      }

      const artifact = await artifactsApi.generate(request);
      addToast('Artifact generated successfully', 'success');
      setShowGenerateModal(false);
      setGenerateForm({ artifact_type: 'cold_email', icp_id: undefined, playbook_id: undefined, lead_id: undefined, context: undefined });
      setSelectedLead(null);
      setSelectedPlaybook(null);
      fetchArtifacts();
      // Open the generated artifact
      setSelectedArtifact(artifact);
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to generate artifact', 'error');
    } finally {
      setIsGenerating(false);
    }
  };

  const handlePublishArtifact = async (artifactId: string) => {
    try {
      await artifactsApi.publish(artifactId);
      addToast('Artifact published', 'success');
      fetchArtifacts();
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to publish artifact', 'error');
    }
  };

  const handlePublishToNotion = async (artifactId: string) => {
    try {
      // This uses the notion sync functionality
      await notionApi.sync({ sync_artifacts: true });
      addToast('Published to Notion', 'success');
      fetchArtifacts();
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to publish to Notion', 'error');
    }
  };

  const handleDuplicateArtifact = async (artifact: GrowthArtifact) => {
    try {
      const artifactData: ArtifactCreate = {
        name: `${artifact.name} (Copy)`,
        artifact_type: artifact.artifact_type,
        content: artifact.content,
        icp_id: artifact.icp_id,
        playbook_id: artifact.playbook_id,
        lead_id: artifact.lead_id,
      };
      await artifactsApi.create(artifactData);
      addToast('Artifact duplicated', 'success');
      fetchArtifacts();
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to duplicate artifact', 'error');
    }
  };

  const handleUpdateArtifactContent = async (artifactId: string, content: any) => {
    try {
      await artifactsApi.update(artifactId, { content });
      addToast('Artifact updated', 'success');
      setIsEditingArtifact(false);
      // Refresh the artifact
      const updated = await artifactsApi.get(artifactId);
      setSelectedArtifact(updated);
      fetchArtifacts();
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to update artifact', 'error');
    }
  };

  const handleDeleteArtifact = async (artifactId: string) => {
    try {
      await artifactsApi.delete(artifactId);
      addToast('Artifact deleted', 'success');
      setSelectedArtifact(null);
      setShowDeleteConfirm(false);
      fetchArtifacts();
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to delete artifact', 'error');
    }
  };

  const getTypeIcon = (type: string) => {
    const typeConfig = ARTIFACT_TYPES.find(t => t.value === type);
    return typeConfig?.icon || FileText;
  };

  const statusColors: Record<ArtifactStatus, string> = {
    draft: 'bg-white border border-slate-300 text-slate-600 dark:bg-card dark:border-slate-700 dark:text-slate-300',
    review: 'bg-white border border-amber-300 text-amber-700 dark:bg-card dark:border-amber-700 dark:text-amber-300',
    published: 'bg-white border border-green-300 text-green-700 dark:bg-card dark:border-green-700 dark:text-green-300',
    archived: 'bg-white border border-red-300 text-red-700 dark:bg-card dark:border-red-700 dark:text-red-300',
  };

  // Get a human-readable preview of artifact content
  const getContentPreview = (content: any, artifactType: string): string => {
    if (!content) return 'No content';

    // Handle nested content structure
    const innerContent = content?.content || content;

    // For email sequences, show first email subject
    if ((artifactType === 'cold_email' || artifactType === 'email_sequence') && innerContent?.emails?.length) {
      const firstEmail = innerContent.emails[0];
      return `${innerContent.emails.length} email${innerContent.emails.length > 1 ? 's' : ''} - "${firstEmail.subject}"`;
    }

    // For LinkedIn sequences
    if ((artifactType === 'linkedin_message' || artifactType === 'linkedin_sequence') && innerContent?.messages?.length) {
      const firstMsg = innerContent.messages[0];
      const preview = firstMsg.message?.substring(0, 80) || '';
      return `${innerContent.messages.length} message${innerContent.messages.length > 1 ? 's' : ''} - ${preview}...`;
    }
    if (artifactType === 'linkedin_message' || artifactType === 'linkedin_sequence') {
      const followupCount = Array.isArray(innerContent?.followups) ? innerContent.followups.length : 0;
      if (innerContent?.connection_request?.message || followupCount > 0) {
        const total = (innerContent?.connection_request?.message ? 1 : 0) + followupCount;
        const preview = innerContent?.connection_request?.message || innerContent?.followups?.[0]?.message || '';
        return `${total} message${total === 1 ? '' : 's'} - ${String(preview).substring(0, 80)}...`;
      }
    }

    if (artifactType === 'demo_script' || artifactType === 'discovery_call') {
      if (Array.isArray(innerContent?.sections) && innerContent.sections.length > 0) {
        return `${innerContent.sections.length} call section${innerContent.sections.length === 1 ? '' : 's'}`;
      }
      if (Array.isArray(innerContent?.discovery) && innerContent.discovery.length > 0) {
        return `${innerContent.discovery.length} discovery question${innerContent.discovery.length === 1 ? '' : 's'}`;
      }
      if (innerContent?.title) return String(innerContent.title);
    }

    if (artifactType === 'one_pager') {
      if (innerContent?.headline) return String(innerContent.headline);
      if (innerContent?.problem_statement) return String(innerContent.problem_statement).substring(0, 120);
    }

    if (artifactType === 'case_study') {
      if (innerContent?.title) return String(innerContent.title);
      if (innerContent?.customer?.company) return `Customer: ${String(innerContent.customer.company)}`;
    }

    if (artifactType === 'battlecard' || artifactType === 'objection_handler') {
      if (innerContent?.quick_summary) return String(innerContent.quick_summary).substring(0, 120);
      if (Array.isArray(innerContent?.objection_handling)) {
        return `${innerContent.objection_handling.length} objection response${innerContent.objection_handling.length === 1 ? '' : 's'}`;
      }
    }

    if (artifactType === 'blog_post') {
      if (innerContent?.title) return String(innerContent.title);
      if (innerContent?.meta_description) return String(innerContent.meta_description).substring(0, 120);
    }

    if (artifactType === 'roi_calculator') {
      if (innerContent?.calculator_name) return String(innerContent.calculator_name);
      if (Array.isArray(innerContent?.input_variables)) {
        return `${innerContent.input_variables.length} input variable${innerContent.input_variables.length === 1 ? '' : 's'}`;
      }
    }

    if (artifactType === 'landing_page') {
      if (innerContent?.headline) return String(innerContent.headline);
      if (innerContent?.title) return String(innerContent.title);
    }

    if (artifactType === 'content_chain') {
      const outputs = Array.isArray(innerContent?.platform_outputs) ? innerContent.platform_outputs : [];
      const summary = String(innerContent?.summary || '').trim();
      if (outputs.length > 0) {
        return `${outputs.length} platform draft${outputs.length === 1 ? '' : 's'}${summary ? ` - ${summary.substring(0, 90)}` : ''}`;
      }
      if (summary) return summary.substring(0, 120);
    }

    // For string content
    if (typeof content === 'string') {
      return content.substring(0, 150);
    }

    // Fallback - try to get any meaningful text
    if (innerContent?.sequence_name) {
      return innerContent.sequence_name;
    }

    return 'Click to view content';
  };

  const filteredArtifacts = artifacts.filter(artifact => {
    if (searchQuery) {
      const query = searchQuery.toLowerCase();
      const contentStr = typeof artifact.content === 'string' ? artifact.content : JSON.stringify(artifact.content || '');
      return (
        artifact.name.toLowerCase().includes(query) ||
        contentStr.toLowerCase().includes(query) ||
        artifact.icp_name?.toLowerCase().includes(query) ||
        artifact.lead_name?.toLowerCase().includes(query)
      );
    }
    return true;
  });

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
          <h2 className="text-2xl font-bold">Artifact Factory</h2>
          <p className="text-muted-foreground mt-1">
            Generate and manage GTM content assets
          </p>
        </div>
        <button
          onClick={() => setShowGenerateModal(true)}
          className="flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg font-medium hover:bg-primary/90 transition-colors"
        >
          <Sparkles className="w-4 h-4" />
          Generate Artifact
        </button>
      </div>

      {/* Generate Modal */}
      {showGenerateModal && (
        <div className="fixed inset-0 z-50 bg-transparent flex items-center justify-center p-4">
          <div className="bg-card border border-border rounded-xl p-6 w-full max-w-lg">
            <h3 className="text-lg font-semibold mb-4">Generate New Artifact</h3>
            <div className="space-y-4">
              {/* Artifact Type */}
              <div>
                <label className="text-sm font-medium mb-2 block">Artifact Type</label>
                <select
                  value={generateForm.artifact_type}
                  onChange={(e) => setGenerateForm({ ...generateForm, artifact_type: e.target.value as ArtifactType })}
                  className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                >
                  {ARTIFACT_TYPES.map((type) => (
                    <option key={type.value} value={type.value}>{type.label}</option>
                  ))}
                </select>
              </div>

              {/* Lead Selection (Optional) */}
              <div>
                <label className="text-sm font-medium mb-2 block">
                  Personalize for Lead <span className="text-muted-foreground font-normal">(optional)</span>
                </label>
                {selectedLead ? (
                  <div className="flex items-center justify-between p-3 bg-secondary/50 rounded-lg">
                    <div className="flex items-center gap-3">
                      <div className="p-2 bg-primary/10 rounded-full">
                        <User className="w-4 h-4 text-primary" />
                      </div>
                      <div>
                        <p className="font-medium">{selectedLead.name}</p>
                        <p className="text-xs text-muted-foreground">
                          {selectedLead.title} {selectedLead.company_name ? `at ${selectedLead.company_name}` : ''}
                        </p>
                      </div>
                    </div>
                    <button
                      onClick={() => setSelectedLead(null)}
                      className="p-1 hover:bg-secondary rounded transition-colors"
                    >
                      <X className="w-4 h-4 text-muted-foreground" />
                    </button>
                  </div>
                ) : (
                  <select
                    value=""
                    onChange={(e) => {
                      const lead = leads.find(l => l.id === e.target.value);
                      if (lead) {
                        setSelectedLead(lead);
                        setGenerateForm(prev => ({ ...prev, lead_id: lead.id }));
                      }
                    }}
                    className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                  >
                    <option value="">Select a lead for personalization...</option>
                    {leads.map((lead) => (
                      <option key={lead.id} value={lead.id}>
                        {lead.name} {lead.company_name ? `- ${lead.company_name}` : ''}
                      </option>
                    ))}
                  </select>
                )}
                <p className="text-xs text-muted-foreground mt-1">
                  Selecting a lead will personalize the content with their name, company, and context
                </p>
              </div>

              {/* Lead context preview */}
              {selectedLead && (
                <div className="p-3 bg-primary/5 border border-primary/20 rounded-lg">
                  <p className="text-xs font-medium text-primary mb-2">Will include in personalization:</p>
                  <div className="text-xs text-muted-foreground space-y-1">
                    <p>Name: {selectedLead.name}</p>
                    {selectedLead.company_name && <p>Company: {selectedLead.company_name}</p>}
                    {selectedLead.title && <p>Title: {selectedLead.title}</p>}
                    {selectedLead.notes && <p>Notes: {selectedLead.notes.substring(0, 100)}...</p>}
                  </div>
                </div>
              )}

              {/* Playbook Selection (Optional) */}
              <div>
                <label className="text-sm font-medium mb-2 block">
                  Use Playbook <span className="text-muted-foreground font-normal">(optional)</span>
                </label>
                {selectedPlaybook ? (
                  <div className="flex items-center justify-between p-3 bg-secondary/50 rounded-lg">
                    <div className="flex items-center gap-3">
                      <div className="p-2 bg-purple-500/10 rounded-full">
                        <BookOpen className="w-4 h-4 text-purple-500" />
                      </div>
                      <div>
                        <p className="font-medium">{selectedPlaybook.name}</p>
                        {selectedPlaybook.icp_name && (
                          <p className="text-xs text-muted-foreground">
                            ICP: {selectedPlaybook.icp_name}
                          </p>
                        )}
                      </div>
                    </div>
                    <button
                      onClick={() => {
                        setSelectedPlaybook(null);
                        setGenerateForm(prev => ({ ...prev, playbook_id: undefined }));
                      }}
                      className="p-1 hover:bg-secondary rounded transition-colors"
                    >
                      <X className="w-4 h-4 text-muted-foreground" />
                    </button>
                  </div>
                ) : (
                  <select
                    value=""
                    onChange={(e) => {
                      const playbook = playbooks.find(p => p.id === e.target.value);
                      if (playbook) {
                        setSelectedPlaybook(playbook);
                        setGenerateForm(prev => ({ ...prev, playbook_id: playbook.id }));
                      }
                    }}
                    className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                  >
                    <option value="">Select a playbook for messaging guidance...</option>
                    {playbooks.map((playbook) => (
                      <option key={playbook.id} value={playbook.id}>
                        {playbook.name} {playbook.icp_name ? `(${playbook.icp_name})` : ''}
                      </option>
                    ))}
                  </select>
                )}
                <p className="text-xs text-muted-foreground mt-1">
                  Selecting a playbook will use its value props and messaging for the artifact
                </p>
              </div>

              {/* Context / Instructions */}
              <div>
                <label className="text-sm font-medium mb-2 block">Additional Context / Instructions</label>
                <textarea
                  value={generateForm.context || ''}
                  onChange={(e) => setGenerateForm({ ...generateForm, context: e.target.value || undefined })}
                  placeholder="Provide additional context for the AI to generate relevant content..."
                  className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50 resize-none"
                  rows={3}
                />
              </div>
            </div>
            <div className="flex justify-end gap-2 mt-6">
              <button
                onClick={() => {
                  setShowGenerateModal(false);
                  setSelectedLead(null);
                  setSelectedPlaybook(null);
                }}
                className="px-4 py-2 text-sm hover:bg-secondary rounded-lg transition-colors"
              >
                Cancel
              </button>
              <button
                onClick={handleGenerateArtifact}
                disabled={isGenerating}
                className="flex items-center gap-2 px-4 py-2 text-sm bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 transition-colors disabled:opacity-50"
              >
                {isGenerating ? (
                  <RefreshCw className="w-4 h-4 animate-spin" />
                ) : (
                  <Sparkles className="w-4 h-4" />
                )}
                {isGenerating ? 'Generating...' : 'Generate'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Filters */}
      <div className="flex flex-col sm:flex-row gap-3">
        <div className="relative flex-1">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
          <input
            type="text"
            placeholder="Search artifacts..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full pl-10 pr-4 py-2 bg-card border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
          />
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <Filter className="w-4 h-4 text-muted-foreground" />
          <select
            value={typeFilter}
            onChange={(e) => setTypeFilter(e.target.value)}
            className="px-3 py-2 bg-card border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
          >
            <option value="all">All Types</option>
            {ARTIFACT_TYPES.map((type) => (
              <option key={type.value} value={type.value}>{type.label}</option>
            ))}
          </select>
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="px-3 py-2 bg-card border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
          >
            <option value="all">All Status</option>
            <option value="draft">Draft</option>
            <option value="review">Review</option>
            <option value="published">Published</option>
            <option value="archived">Archived</option>
          </select>
          <select
            value={leadFilter}
            onChange={(e) => setLeadFilter(e.target.value)}
            className="px-3 py-2 bg-card border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
          >
            <option value="all">All Leads</option>
            {leads.map((lead) => (
              <option key={lead.id} value={lead.id}>
                {lead.name}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Artifacts Grid */}
      {filteredArtifacts.length > 0 ? (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {filteredArtifacts.map((artifact) => {
            const TypeIcon = getTypeIcon(artifact.artifact_type);
            const contentPreview = getContentPreview(artifact.content, artifact.artifact_type);
            return (
              <div
                key={artifact.id}
                className="bg-card border border-border rounded-xl p-4 hover:shadow-md transition-all cursor-pointer flex flex-col"
                onClick={() => setSelectedArtifact(artifact)}
              >
                {/* Header */}
                <div className="flex items-start justify-between gap-3 mb-3">
                  <div className="flex items-center gap-2">
                    <div className="p-2 bg-secondary rounded-lg">
                      <TypeIcon className="w-4 h-4" />
                    </div>
                    <div className="min-w-0">
                      <h4 className="font-semibold truncate">{artifact.name}</h4>
                      <span className="text-xs text-muted-foreground capitalize">
                        {artifact.artifact_type.replace('_', ' ')}
                      </span>
                    </div>
                  </div>
                  <span className={cn(
                    "px-2 py-0.5 rounded-full text-xs font-medium capitalize flex-shrink-0",
                    statusColors[artifact.status]
                  )}>
                    {artifact.status}
                  </span>
                </div>

                {/* Content Preview */}
                <p className="text-sm text-muted-foreground line-clamp-2 mb-3">
                  {contentPreview}
                </p>

                {/* Meta - always show for consistent height */}
                <div className="flex flex-wrap gap-2 mb-3 min-h-[24px]">
                  <span className={cn(
                    "px-2 py-0.5 rounded text-xs flex items-center gap-1",
                    artifact.lead_name
                      ? "bg-purple-100 text-purple-700 dark:bg-purple-900/30 dark:text-purple-400"
                      : "bg-secondary/30 text-muted-foreground/50"
                  )}>
                    <User className="w-3 h-3" />
                    {artifact.lead_name || 'No lead'}
                  </span>
                  {artifact.icp_name && (
                    <span className="px-2 py-0.5 bg-primary/10 text-primary rounded text-xs">
                      {artifact.icp_name}
                    </span>
                  )}
                  {artifact.playbook_name && (
                    <span className="px-2 py-0.5 bg-secondary rounded text-xs">
                      {artifact.playbook_name}
                    </span>
                  )}
                </div>

                {/* Performance */}
                {artifact.metrics?.response_rate && (
                  <div className="flex items-center gap-1 text-sm text-green-600 mb-3">
                    <CheckCircle2 className="w-4 h-4" />
                    <span>{artifact.metrics.response_rate}% response rate</span>
                  </div>
                )}

                {/* Actions */}
                <div className="flex items-center justify-between pt-3 border-t border-border">
                  <div className="flex items-center gap-1">
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        setSelectedArtifact(artifact);
                      }}
                      className="p-1.5 hover:bg-secondary rounded transition-colors text-muted-foreground hover:text-foreground"
                      title="Edit"
                    >
                      <Edit className="w-4 h-4" />
                    </button>
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        handleDuplicateArtifact(artifact);
                      }}
                      className="p-1.5 hover:bg-secondary rounded transition-colors text-muted-foreground hover:text-foreground"
                      title="Duplicate"
                    >
                      <Copy className="w-4 h-4" />
                    </button>
                    {artifact.notion_page_id && (
                      <a
                        href={`https://notion.so/${artifact.notion_page_id}`}
                        target="_blank"
                        rel="noopener noreferrer"
                        onClick={(e) => e.stopPropagation()}
                        className="p-1.5 hover:bg-secondary rounded transition-colors text-muted-foreground hover:text-foreground"
                        title="View in Notion"
                      >
                        <ExternalLink className="w-4 h-4" />
                      </a>
                    )}
                  </div>
                  {artifact.status === 'draft' && (
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        handlePublishArtifact(artifact.id);
                      }}
                      className="flex items-center gap-1 text-sm text-primary hover:text-primary/80 transition-colors font-medium"
                    >
                      <Send className="w-3 h-3" />
                      Publish
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        <div className="flex flex-col items-center justify-center py-20 text-center">
          <Package className="w-16 h-16 text-muted-foreground/30 mb-4" />
          <h3 className="text-lg font-semibold mb-2">No artifacts yet</h3>
          <p className="text-muted-foreground mb-6 max-w-md">
            Generate your first artifact to start building your content library
          </p>
          <button
            onClick={() => setShowGenerateModal(true)}
            className="flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg font-medium hover:bg-primary/90 transition-colors"
          >
            <Sparkles className="w-4 h-4" />
            Generate Artifact
          </button>
        </div>
      )}

      {/* Artifact Detail Modal */}
      {selectedArtifact && (
        <div className="fixed inset-0 z-50 bg-transparent flex items-center justify-center p-4">
          <div className="bg-card border border-border rounded-xl w-full max-w-3xl max-h-[85vh] overflow-hidden flex flex-col">
            {/* Header */}
            <div className="px-6 py-4 border-b border-border flex items-center justify-between">
              <div>
                <h3 className="text-lg font-semibold">{selectedArtifact.name}</h3>
                <span className="text-sm text-muted-foreground capitalize">
                  {selectedArtifact.artifact_type.replace('_', ' ')}
                </span>
              </div>
              <div className="flex items-center gap-2">
                {!isEditingArtifact && (
                  <button
                    onClick={() => setIsEditingArtifact(true)}
                    className="p-2 hover:bg-secondary rounded-lg transition-colors"
                    title="Edit artifact"
                  >
                    <Edit2 className="w-4 h-4" />
                  </button>
                )}
                <button
                  onClick={() => setShowDeleteConfirm(true)}
                  className="p-2 hover:bg-destructive/10 hover:text-destructive rounded-lg transition-colors"
                  title="Delete artifact"
                >
                  <Trash2 className="w-4 h-4" />
                </button>
                <button
                  onClick={() => {
                    setSelectedArtifact(null);
                    setIsEditingArtifact(false);
                  }}
                  className="p-2 hover:bg-secondary rounded-lg transition-colors"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            </div>

            {/* Content */}
            <div className="flex-1 overflow-y-auto p-6">
              <ArtifactContentEditor
                content={selectedArtifact.content}
                artifactType={selectedArtifact.artifact_type}
                isEditing={isEditingArtifact}
                onSave={(content) => handleUpdateArtifactContent(selectedArtifact.id, content)}
                onCancel={() => setIsEditingArtifact(false)}
              />
            </div>

            {/* Footer */}
            {!isEditingArtifact && (
              <div className="px-6 py-4 border-t border-border flex items-center justify-between">
                <div className="flex items-center gap-2 flex-wrap">
                  {selectedArtifact.lead_name && (
                    <span className="px-2 py-0.5 bg-purple-100 text-purple-700 dark:bg-purple-900/30 dark:text-purple-400 rounded text-xs flex items-center gap-1">
                      <User className="w-3 h-3" />
                      {selectedArtifact.lead_name}
                    </span>
                  )}
                  {selectedArtifact.icp_name && (
                    <span className="px-2 py-0.5 bg-primary/10 text-primary rounded text-xs">
                      {selectedArtifact.icp_name}
                    </span>
                  )}
                  <span className={cn(
                    "px-2 py-0.5 rounded-full text-xs font-medium capitalize",
                    statusColors[selectedArtifact.status]
                  )}>
                    {selectedArtifact.status}
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => handleDuplicateArtifact(selectedArtifact)}
                    className="px-3 py-1.5 text-sm border border-border rounded-lg hover:bg-secondary transition-colors flex items-center gap-1.5"
                  >
                    <Copy className="w-4 h-4" />
                    Duplicate
                  </button>
                  <button
                    onClick={() => handlePublishToNotion(selectedArtifact.id)}
                    className="px-3 py-1.5 text-sm border border-border rounded-lg hover:bg-secondary transition-colors"
                  >
                    Publish to Notion
                  </button>
                  {selectedArtifact.status !== 'published' && (
                    <button
                      onClick={() => {
                        handlePublishArtifact(selectedArtifact.id);
                        setSelectedArtifact(null);
                      }}
                      className="px-3 py-1.5 text-sm bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 transition-colors"
                    >
                      Publish
                    </button>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Delete Confirmation Modal */}
      {showDeleteConfirm && selectedArtifact && (
        <div className="fixed inset-0 z-[60] bg-transparent flex items-center justify-center p-4">
          <div className="bg-card border border-border rounded-xl p-6 max-w-md w-full">
            <h3 className="text-lg font-semibold mb-2">Delete Artifact</h3>
            <p className="text-muted-foreground mb-4">
              Are you sure you want to delete "{selectedArtifact.name}"? This action cannot be undone.
            </p>
            <div className="flex items-center justify-end gap-2">
              <button
                onClick={() => setShowDeleteConfirm(false)}
                className="px-4 py-2 text-sm border border-border rounded-lg hover:bg-secondary transition-colors"
              >
                Cancel
              </button>
              <button
                onClick={() => handleDeleteArtifact(selectedArtifact.id)}
                className="px-4 py-2 text-sm bg-destructive text-destructive-foreground rounded-lg hover:bg-destructive/90 transition-colors"
              >
                Delete
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
