import React, { useState, useEffect } from 'react';
import { playbooksApi, icpsApi, promptTemplatesApi, PlaybookGenerateRequest, PromptTemplate } from '@/lib/api/growth';
import type { GrowthPlaybook, GrowthICP, PlaybookCreate } from '@/lib/types/growth';
import { cn } from '@/lib/utils';
import {
  BookOpen,
  Plus,
  Edit,
  Copy,
  Trash2,
  RefreshCw,
  ChevronRight,
  CheckCircle2,
  Archive,
  ArchiveRestore,
  Sparkles,
  FileText,
  X,
  MessageSquare,
  Target,
  HelpCircle,
  Loader2,
  Wand2,
  ExternalLink,
  ScrollText,
} from 'lucide-react';
import { useToast } from '@/components/ui/toaster';
import { Link } from 'react-router-dom';
import { useAppDialog } from '@/components/ui/app-dialog';
import { useAuth } from '@/lib/auth/auth-context';

// Fallback prompt templates (used if no templates exist in Overlord)
const FALLBACK_PROMPT_TEMPLATES = [
  {
    key: 'playbook_cold_outbound',
    name: 'Cold Outbound Playbook',
    content: 'Create a cold outbound playbook focused on multi-touch sequences. Include initial outreach messaging, follow-up cadence, and break-up email. Focus on value-first approach and personalization.',
  },
  {
    key: 'playbook_inbound_nurture',
    name: 'Inbound Nurture Playbook',
    content: 'Create an inbound lead nurture playbook. Include welcome messaging, educational content suggestions, case study positioning, and demo invitation sequences. Focus on building trust and demonstrating value.',
  },
  {
    key: 'playbook_enterprise_sale',
    name: 'Enterprise Sale Playbook',
    content: 'Create a comprehensive enterprise sales playbook covering discovery, technical review, business case development, negotiation tactics, and closing strategies. Include stakeholder mapping and champion building.',
  },
];

interface PlaybookBuilderProps {
  onSelectPlaybook?: (playbook: GrowthPlaybook) => void;
  compact?: boolean;
}

export function PlaybookBuilder({ onSelectPlaybook, compact = false }: PlaybookBuilderProps) {
  const [playbooks, setPlaybooks] = useState<GrowthPlaybook[]>([]);
  const [icps, setICPs] = useState<GrowthICP[]>([]);
  const [promptTemplates, setPromptTemplates] = useState<PromptTemplate[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedPlaybook, setSelectedPlaybook] = useState<GrowthPlaybook | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [showGenerateModal, setShowGenerateModal] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [regeneratingSection, setRegeneratingSection] = useState<string | null>(null);
  const [viewMode, setViewMode] = useState<'active' | 'archived'>('active');
  const { addToast } = useToast();
  const { confirm } = useAppDialog();
  const { user } = useAuth();
  const isOverlord = Boolean((user as any)?.is_superadmin);

  // New playbook form state
  const [newPlaybook, setNewPlaybook] = useState({
    name: '',
    description: '',
    stages: ['Stage 1'],
    icp_id: '',
  });

  // Generate playbook form state
  const [generateForm, setGenerateForm] = useState({
    icp_id: '',
    name: '',
    competitors: '',
    selectedTemplateKey: '',
    additionalContext: '',
  });

  useEffect(() => {
    fetchPlaybooks();
    fetchICPs();
    fetchPromptTemplates();
  }, []);

  const fetchPlaybooks = async () => {
    setLoading(true);
    try {
      const data = await playbooksApi.list();
      setPlaybooks(data || []);
    } catch (err: any) {
      console.error('Failed to fetch playbooks:', err);
      addToast('Failed to load playbooks', 'error');
      setPlaybooks([]);
    } finally {
      setLoading(false);
    }
  };

  const fetchICPs = async () => {
    try {
      const data = await icpsApi.list();
      setICPs(data || []);
    } catch (err: any) {
      console.error('Failed to fetch ICPs:', err);
    }
  };

  const fetchPromptTemplates = async () => {
    try {
      const data = await promptTemplatesApi.listPlaybookTemplates();
      setPromptTemplates(data || []);
    } catch (err: any) {
      console.error('Failed to fetch prompt templates:', err);
      // Will use fallback templates
    }
  };

  // Generate playbook with LLM
  const handleGeneratePlaybook = async () => {
    if (!generateForm.icp_id) {
      addToast('Please select an ICP', 'warning');
      return;
    }

    setGenerating(true);
    try {
      // Build context from selected template + additional context
      let context = '';
      if (generateForm.selectedTemplateKey) {
        const template = promptTemplates.find(t => t.key === generateForm.selectedTemplateKey);
        if (template) {
          context = template.content;
        } else {
          // Check fallback templates
          const fallback = FALLBACK_PROMPT_TEMPLATES.find(t => t.key === generateForm.selectedTemplateKey);
          if (fallback) {
            context = fallback.content;
          }
        }
      }
      if (generateForm.additionalContext) {
        context = context ? `${context}\n\nAdditional context:\n${generateForm.additionalContext}` : generateForm.additionalContext;
      }

      const request: PlaybookGenerateRequest = {
        icp_id: generateForm.icp_id,
        name: generateForm.name || undefined,
        competitors: generateForm.competitors
          ? generateForm.competitors.split(',').map(c => c.trim()).filter(Boolean)
          : undefined,
        context: context || undefined,
        prompt_template_key: generateForm.selectedTemplateKey || undefined,
      };

      const playbook = await playbooksApi.generate(request);
      addToast('Playbook generated successfully!', 'success');
      setShowGenerateModal(false);
      setGenerateForm({ icp_id: '', name: '', competitors: '', selectedTemplateKey: '', additionalContext: '' });
      setSelectedPlaybook(playbook);
      onSelectPlaybook?.(playbook);
      fetchPlaybooks();
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to generate playbook', 'error');
    } finally {
      setGenerating(false);
    }
  };

  // Regenerate a section of the playbook
  const handleRegenerateSection = async (playbookId: string, section: 'value_props' | 'objection_handlers' | 'discovery_questions' | 'competitive_positioning') => {
    setRegeneratingSection(section);
    try {
      await playbooksApi.regenerateSection(playbookId, section);
      addToast(`${section.replace('_', ' ')} regenerated`, 'success');
      // Refresh the playbook
      const updated = await playbooksApi.get(playbookId);
      setSelectedPlaybook(updated);
      fetchPlaybooks();
    } catch (err: any) {
      addToast(err.response?.data?.detail || `Failed to regenerate ${section}`, 'error');
    } finally {
      setRegeneratingSection(null);
    }
  };

  const handleCreatePlaybook = async () => {
    const playbookData: PlaybookCreate = {
      name: newPlaybook.name,
      description: newPlaybook.description || undefined,
      stages: newPlaybook.stages,
      icp_id: newPlaybook.icp_id || undefined,
    };

    if (!playbookData.name) {
      addToast('Please provide a playbook name', 'warning');
      return;
    }

    try {
      await playbooksApi.create(playbookData);
      addToast('Playbook created successfully', 'success');
      setShowForm(false);
      setNewPlaybook({ name: '', description: '', stages: ['Stage 1'], icp_id: '' });
      fetchPlaybooks();
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to create playbook', 'error');
    }
  };

  const handleDuplicatePlaybook = async (playbook: GrowthPlaybook) => {
    try {
      const playbookData: PlaybookCreate = {
        name: `${playbook.name} (Copy)`,
        description: playbook.description,
        stages: playbook.stages || [],
        icp_id: playbook.icp_id,
      };
      await playbooksApi.create(playbookData);
      addToast('Playbook duplicated', 'success');
      fetchPlaybooks();
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to duplicate playbook', 'error');
    }
  };

  const handleArchivePlaybook = async (playbookId: string) => {
    try {
      await playbooksApi.update(playbookId, { status: 'archived' });
      addToast('Playbook archived', 'success');
      fetchPlaybooks();
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to archive playbook', 'error');
    }
  };

  const handleUnarchivePlaybook = async (playbookId: string) => {
    try {
      await playbooksApi.update(playbookId, { status: 'active' });
      addToast('Playbook restored', 'success');
      fetchPlaybooks();
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to restore playbook', 'error');
    }
  };

  const handleDeletePlaybook = async (playbookId: string) => {
    const shouldDelete = await confirm({
      title: 'Delete playbook',
      message: 'Permanently delete this playbook? This cannot be undone.',
      confirmText: 'Delete',
      cancelText: 'Cancel',
      destructive: true,
    });
    if (!shouldDelete) {
      return;
    }
    try {
      await playbooksApi.delete(playbookId);
      addToast('Playbook deleted permanently', 'success');
      fetchPlaybooks();
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to delete playbook', 'error');
    }
  };

  const addStage = () => {
    setNewPlaybook({
      ...newPlaybook,
      stages: [...newPlaybook.stages, `Stage ${newPlaybook.stages.length + 1}`],
    });
  };

  const updateStage = (index: number, value: string) => {
    const stages = [...newPlaybook.stages];
    stages[index] = value;
    setNewPlaybook({ ...newPlaybook, stages });
  };

  const removeStage = (index: number) => {
    if (newPlaybook.stages.length > 1) {
      const stages = newPlaybook.stages.filter((_, i) => i !== index);
      setNewPlaybook({ ...newPlaybook, stages });
    }
  };

  const statusColors = {
    draft: 'bg-white border border-slate-300 text-slate-600 dark:bg-card dark:border-slate-700 dark:text-slate-300',
    active: 'bg-white border border-green-300 text-green-700 dark:bg-card dark:border-green-700 dark:text-green-300',
    archived: 'bg-white border border-amber-300 text-amber-700 dark:bg-card dark:border-amber-700 dark:text-amber-300',
  };

  if (loading) {
    return (
      <div className={cn("flex items-center justify-center", compact ? "py-10" : "py-20")}>
        <RefreshCw className="w-8 h-8 animate-spin text-muted-foreground" />
      </div>
    );
  }

  return (
    <div className={cn("w-full space-y-6", compact && "space-y-4")}>
      {/* Header */}
      <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <h2 className={cn("font-bold", compact ? "text-xl" : "text-2xl")}>Playbook Builder</h2>
          <p className="text-muted-foreground mt-1">
            Create and manage messaging playbooks for each ICP
          </p>
        </div>
        <div className="flex w-full flex-col gap-2 sm:flex-row sm:justify-end lg:w-auto">
          <button
            onClick={() => setShowGenerateModal(true)}
            className={cn(
              "flex w-full items-center justify-center gap-2 rounded-lg bg-gradient-to-r from-purple-500 to-blue-500 font-medium text-white transition-colors hover:from-purple-600 hover:to-blue-600 sm:w-auto",
              compact ? "px-3 py-1.5 text-sm" : "px-4 py-2"
            )}
          >
            <Wand2 className="w-4 h-4" />
            Generate with AI
          </button>
          <button
            onClick={() => setShowForm(true)}
            className={cn(
              "flex w-full items-center justify-center gap-2 rounded-lg bg-primary font-medium text-primary-foreground transition-colors hover:bg-primary/90 sm:w-auto",
              compact ? "px-3 py-1.5 text-sm" : "px-4 py-2"
            )}
          >
            <Plus className="w-4 h-4" />
            New Playbook
          </button>
        </div>
      </div>

      {/* View Toggle */}
      <div className="flex flex-wrap items-center gap-2">
        <button
          onClick={() => setViewMode('active')}
          className={cn(
            "flex items-center gap-2 rounded-lg px-3 py-1.5 text-sm font-medium transition-colors",
            viewMode === 'active'
              ? "bg-primary text-primary-foreground"
              : "bg-secondary text-muted-foreground hover:text-foreground"
          )}
        >
          <BookOpen className="w-4 h-4" />
          Active ({playbooks.filter(p => p.status !== 'archived').length})
        </button>
        <button
          onClick={() => setViewMode('archived')}
          className={cn(
            "flex items-center gap-2 px-3 py-1.5 rounded-lg text-sm font-medium transition-colors",
            viewMode === 'archived'
              ? "bg-amber-500 text-white"
              : "bg-secondary text-muted-foreground hover:text-foreground"
          )}
        >
          <Archive className="w-4 h-4" />
          Archived ({playbooks.filter(p => p.status === 'archived').length})
        </button>
      </div>

      {/* Generate with AI Modal */}
      {showGenerateModal && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-card border border-border rounded-xl p-5 sm:p-6 w-full max-w-lg max-h-[90vh] overflow-y-auto">
            <div className="flex items-center gap-3 mb-4">
              <div className="p-2 bg-gradient-to-r from-purple-500/20 to-blue-500/20 rounded-lg">
                <Wand2 className="w-5 h-5 text-purple-500" />
              </div>
              <div>
                <h3 className="text-lg font-semibold">Generate Playbook with AI</h3>
                <p className="text-sm text-muted-foreground">Create value props, objection handlers & more</p>
              </div>
            </div>
            <div className="space-y-4">
              {/* ICP Selector */}
              <div>
                <label className="text-sm font-medium mb-1.5 block">Select ICP *</label>
                <select
                  value={generateForm.icp_id}
                  onChange={(e) => setGenerateForm({ ...generateForm, icp_id: e.target.value })}
                  className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                >
                  <option value="">Choose an ICP...</option>
                  {icps.map((icp) => (
                    <option key={icp.id} value={icp.id}>{icp.name}</option>
                  ))}
                </select>
                {icps.length === 0 && (
                  <p className="text-xs text-amber-600 mt-1">
                    Create an ICP first in Lead Discovery
                  </p>
                )}
              </div>

              {/* Prompt Template Selector */}
              <div>
                <div className="flex items-center justify-between mb-1.5">
                  <label className="text-sm font-medium">Prompt Template (optional)</label>
                  {isOverlord ? (
                    <Link
                      to="/admin?tab=prompts"
                      className="flex items-center gap-1 text-xs text-primary hover:underline"
                    >
                      <ScrollText className="w-3 h-3" />
                      Manage Templates
                      <ExternalLink className="w-3 h-3" />
                    </Link>
                  ) : null}
                </div>
                <select
                  value={generateForm.selectedTemplateKey}
                  onChange={(e) => setGenerateForm({ ...generateForm, selectedTemplateKey: e.target.value })}
                  className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                >
                  <option value="">No template (use defaults)</option>
                  {/* Show Overlord templates first */}
                  {promptTemplates.length > 0 && (
                    <optgroup label="From Overlord">
                      {promptTemplates.map((template) => (
                        <option key={template.key} value={template.key}>{template.name}</option>
                      ))}
                    </optgroup>
                  )}
                  {/* Fallback templates */}
                  <optgroup label="Quick Start Templates">
                    {FALLBACK_PROMPT_TEMPLATES.map((template) => (
                      <option key={template.key} value={template.key}>{template.name}</option>
                    ))}
                  </optgroup>
                </select>
                <p className="text-xs text-muted-foreground mt-1">
                  Tag prompts with "playbook-template" in Overlord to show here
                </p>
              </div>

              {/* Playbook Name */}
              <div>
                <label className="text-sm font-medium mb-1.5 block">Playbook Name (optional)</label>
                <input
                  type="text"
                  placeholder="Auto-generated if empty"
                  value={generateForm.name}
                  onChange={(e) => setGenerateForm({ ...generateForm, name: e.target.value })}
                  className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                />
              </div>

              {/* Competitors */}
              <div>
                <label className="text-sm font-medium mb-1.5 block">Competitors (optional)</label>
                <input
                  type="text"
                  placeholder="e.g., Competitor A, Competitor B"
                  value={generateForm.competitors}
                  onChange={(e) => setGenerateForm({ ...generateForm, competitors: e.target.value })}
                  className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                />
                <p className="text-xs text-muted-foreground mt-1">
                  Comma-separated list for competitive positioning
                </p>
              </div>

              {/* Additional Context */}
              <div>
                <label className="text-sm font-medium mb-1.5 block">Additional Context (optional)</label>
                <textarea
                  placeholder="Add any extra context, specific requirements, or instructions for the AI..."
                  value={generateForm.additionalContext}
                  onChange={(e) => setGenerateForm({ ...generateForm, additionalContext: e.target.value })}
                  rows={3}
                  className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50 resize-none"
                />
              </div>
            </div>
            <div className="mt-6 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
              <button
                onClick={() => setShowGenerateModal(false)}
                className="rounded-lg px-4 py-2 text-sm transition-colors hover:bg-secondary"
              >
                Cancel
              </button>
              <button
                onClick={handleGeneratePlaybook}
                disabled={generating || !generateForm.icp_id}
                className={cn(
                  "flex items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm text-white transition-colors",
                  generating || !generateForm.icp_id
                    ? "bg-gray-400 cursor-not-allowed"
                    : "bg-gradient-to-r from-purple-500 to-blue-500 hover:from-purple-600 hover:to-blue-600"
                )}
              >
                {generating ? (
                  <>
                    <Loader2 className="w-4 h-4 animate-spin" />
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
        </div>
      )}

      {/* Playbook Detail Panel */}
      {selectedPlaybook && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-card border border-border rounded-xl w-full max-w-4xl max-h-[90vh] overflow-hidden flex flex-col">
            {/* Header */}
            <div className="flex items-start justify-between gap-3 p-4 border-b border-border">
              <div className="flex min-w-0 items-center gap-3">
                <div className="p-2 bg-primary/10 rounded-lg">
                  <BookOpen className="w-5 h-5 text-primary" />
                </div>
                <div className="min-w-0">
                  <h3 className="text-lg font-semibold truncate">{selectedPlaybook.name}</h3>
                  {selectedPlaybook.icp_name && (
                    <span className="text-sm text-muted-foreground">For: {selectedPlaybook.icp_name}</span>
                  )}
                </div>
              </div>
              <button
                onClick={() => setSelectedPlaybook(null)}
                className="p-2 hover:bg-secondary rounded-lg transition-colors"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Content */}
            <div className="flex-1 overflow-y-auto p-4 space-y-6">
              {/* Value Props */}
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <Target className="w-4 h-4 text-green-500" />
                    <h4 className="font-semibold">Value Propositions</h4>
                  </div>
                  <button
                    onClick={() => handleRegenerateSection(selectedPlaybook.id, 'value_props')}
                    disabled={regeneratingSection === 'value_props'}
                    className="flex items-center gap-1 text-sm text-primary hover:text-primary/80"
                  >
                    {regeneratingSection === 'value_props' ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    ) : (
                      <RefreshCw className="w-3.5 h-3.5" />
                    )}
                    Regenerate
                  </button>
                </div>
                {selectedPlaybook.value_props && selectedPlaybook.value_props.length > 0 ? (
                  <div className="space-y-2">
                    {selectedPlaybook.value_props.map((vp: any, i: number) => (
                      <div key={i} className="p-3 bg-secondary border border-green-500/30 rounded-lg">
                        <p className="font-medium text-foreground">{vp.headline || vp}</p>
                        {vp.description && (
                          <p className="text-sm text-muted-foreground mt-1">{vp.description}</p>
                        )}
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="text-sm text-muted-foreground">No value props yet. Generate with AI to create them.</p>
                )}
              </div>

              {/* Objection Handlers */}
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <MessageSquare className="w-4 h-4 text-blue-500" />
                    <h4 className="font-semibold">Objection Handlers</h4>
                  </div>
                  <button
                    onClick={() => handleRegenerateSection(selectedPlaybook.id, 'objection_handlers')}
                    disabled={regeneratingSection === 'objection_handlers'}
                    className="flex items-center gap-1 text-sm text-primary hover:text-primary/80"
                  >
                    {regeneratingSection === 'objection_handlers' ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    ) : (
                      <RefreshCw className="w-3.5 h-3.5" />
                    )}
                    Regenerate
                  </button>
                </div>
                {selectedPlaybook.objection_handlers && Object.keys(selectedPlaybook.objection_handlers).length > 0 ? (
                  <div className="space-y-2">
                    {Object.entries(selectedPlaybook.objection_handlers).map(([objection, response], i) => (
                      <div key={i} className="p-3 bg-secondary border border-blue-500/30 rounded-lg">
                        <p className="font-medium text-foreground">"{objection}"</p>
                        <p className="text-sm text-muted-foreground mt-1">{response as string}</p>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="text-sm text-muted-foreground">No objection handlers yet.</p>
                )}
              </div>

              {/* Discovery Questions */}
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <HelpCircle className="w-4 h-4 text-purple-500" />
                    <h4 className="font-semibold">Discovery Questions</h4>
                  </div>
                  <button
                    onClick={() => handleRegenerateSection(selectedPlaybook.id, 'discovery_questions')}
                    disabled={regeneratingSection === 'discovery_questions'}
                    className="flex items-center gap-1 text-sm text-primary hover:text-primary/80"
                  >
                    {regeneratingSection === 'discovery_questions' ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    ) : (
                      <RefreshCw className="w-3.5 h-3.5" />
                    )}
                    Regenerate
                  </button>
                </div>
                {selectedPlaybook.discovery_questions && selectedPlaybook.discovery_questions.length > 0 ? (
                  <div className="space-y-2">
                    {selectedPlaybook.discovery_questions.map((q: string, i: number) => (
                      <div key={i} className="p-3 bg-secondary border border-purple-500/30 rounded-lg">
                        <p className="text-foreground">{i + 1}. {q}</p>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="text-sm text-muted-foreground">No discovery questions yet.</p>
                )}
              </div>

              {/* Proof Points */}
              {selectedPlaybook.proof_points && selectedPlaybook.proof_points.length > 0 && (
                <div className="space-y-3">
                  <div className="flex items-center gap-2">
                    <CheckCircle2 className="w-4 h-4 text-amber-500" />
                    <h4 className="font-semibold">Proof Points</h4>
                  </div>
                  <div className="space-y-2">
                    {selectedPlaybook.proof_points.map((pp: any, i: number) => (
                      <div key={i} className="p-3 bg-secondary border border-amber-500/30 rounded-lg">
                        <span className="text-xs text-amber-600 dark:text-amber-400 uppercase font-medium">{pp.type || 'fact'}</span>
                        <p className="text-foreground mt-1">{pp.content || pp}</p>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>

            {/* Footer */}
            <div className="flex flex-col gap-3 p-4 border-t border-border sm:flex-row sm:items-center sm:justify-between">
              <span className="text-xs text-muted-foreground">
                Last updated: {new Date(selectedPlaybook.updated_at).toLocaleString()}
              </span>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  onClick={() => handleDuplicatePlaybook(selectedPlaybook)}
                  className="flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm transition-colors hover:bg-secondary"
                >
                  <Copy className="w-4 h-4" />
                  Duplicate
                </button>
                {selectedPlaybook.status === 'archived' ? (
                  <>
                    <button
                      onClick={() => {
                        handleUnarchivePlaybook(selectedPlaybook.id);
                        setSelectedPlaybook(null);
                      }}
                      className="flex items-center gap-1.5 px-3 py-1.5 text-sm text-green-600 hover:bg-green-100 dark:hover:bg-green-900/30 rounded-lg transition-colors"
                    >
                      <ArchiveRestore className="w-4 h-4" />
                      Restore
                    </button>
                    <button
                      onClick={() => {
                        handleDeletePlaybook(selectedPlaybook.id);
                        setSelectedPlaybook(null);
                      }}
                      className="flex items-center gap-1.5 px-3 py-1.5 text-sm text-red-600 hover:bg-red-100 dark:hover:bg-red-900/30 rounded-lg transition-colors"
                    >
                      <Trash2 className="w-4 h-4" />
                      Delete
                    </button>
                  </>
                ) : (
                  <button
                    onClick={() => {
                      handleArchivePlaybook(selectedPlaybook.id);
                      setSelectedPlaybook(null);
                    }}
                    className="flex items-center gap-1.5 px-3 py-1.5 text-sm text-amber-600 hover:bg-amber-100 dark:hover:bg-amber-900/30 rounded-lg transition-colors"
                  >
                    <Archive className="w-4 h-4" />
                    Archive
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* New Playbook Form Modal */}
      {showForm && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-card border border-border rounded-xl p-5 sm:p-6 w-full max-w-md max-h-[90vh] overflow-y-auto">
            <h3 className="text-lg font-semibold mb-4">Create New Playbook</h3>
            <div className="space-y-4">
              <input
                type="text"
                placeholder="Playbook Name *"
                value={newPlaybook.name}
                onChange={(e) => setNewPlaybook({ ...newPlaybook, name: e.target.value })}
                className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
              />
              <textarea
                placeholder="Description"
                value={newPlaybook.description}
                onChange={(e) => setNewPlaybook({ ...newPlaybook, description: e.target.value })}
                className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50 resize-none"
                rows={2}
              />

              <div>
                <label className="text-sm font-medium mb-2 block">Stages</label>
                <div className="space-y-2">
                  {newPlaybook.stages.map((stage, index) => (
                    <div key={index} className="flex items-center gap-2">
                      <span className="text-xs text-muted-foreground w-6">{index + 1}.</span>
                      <input
                        type="text"
                        value={stage}
                        onChange={(e) => updateStage(index, e.target.value)}
                        className="flex-1 px-3 py-1.5 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                      />
                      {newPlaybook.stages.length > 1 && (
                        <button
                          onClick={() => removeStage(index)}
                          className="p-1.5 hover:bg-secondary rounded transition-colors text-muted-foreground hover:text-red-600"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      )}
                    </div>
                  ))}
                  <button
                    onClick={addStage}
                    className="flex items-center gap-1 text-sm text-primary hover:text-primary/80 transition-colors"
                  >
                    <Plus className="w-4 h-4" />
                    Add Stage
                  </button>
                </div>
              </div>
            </div>
            <div className="mt-6 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
              <button
                onClick={() => setShowForm(false)}
                className="rounded-lg px-4 py-2 text-sm transition-colors hover:bg-secondary"
              >
                Cancel
              </button>
              <button
                onClick={() => handleCreatePlaybook()}
                className="rounded-lg bg-primary px-4 py-2 text-sm text-primary-foreground transition-colors hover:bg-primary/90"
              >
                Create Playbook
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Playbooks Grid */}
      {(() => {
        const filteredPlaybooks = playbooks.filter(p =>
          viewMode === 'archived' ? p.status === 'archived' : p.status !== 'archived'
        );
        return filteredPlaybooks.length > 0 ? (
        <div className={cn("grid gap-4", compact ? "grid-cols-1" : "grid-cols-[repeat(auto-fit,minmax(280px,1fr))]")}>
          {filteredPlaybooks.map((playbook) => (
            <div
              key={playbook.id}
              className="bg-card border border-border rounded-xl p-5 hover:shadow-md transition-all flex h-full flex-col"
            >
              {/* Header */}
              <div className="flex items-start justify-between mb-3">
                <div className="flex min-w-0 items-center gap-2">
                  <div className="p-2 bg-primary/10 rounded-lg">
                    <BookOpen className="w-5 h-5 text-primary" />
                  </div>
                  <div className="min-w-0">
                    <h3 className="font-semibold truncate">{playbook.name}</h3>
                    <span className="text-xs text-muted-foreground">
                      {playbook.icp_name || <span className="italic text-muted-foreground/50">No ICP assigned</span>}
                    </span>
                  </div>
                </div>
                <span className={cn(
                  "px-2 py-0.5 rounded-full text-xs font-medium capitalize flex-shrink-0",
                  statusColors[playbook.status]
                )}>
                  {playbook.status}
                </span>
              </div>

              {/* Description - always show for consistent height */}
              <p className="text-sm text-muted-foreground mb-3 line-clamp-2 min-h-[40px]">
                {playbook.description || <span className="italic text-muted-foreground/50">No description</span>}
              </p>

              {/* Stages */}
              <div className="mb-4">
                <div className="flex items-center gap-1 text-xs text-muted-foreground mb-2">
                  <span>{(playbook.stages || []).length} stages</span>
                </div>
                <div className="flex flex-wrap items-center gap-1 pb-1">
                  {(playbook.stages || []).map((stage, index) => (
                    <React.Fragment key={index}>
                      <span className="px-2 py-1 bg-secondary rounded text-xs whitespace-nowrap">
                        {stage}
                      </span>
                      {index < (playbook.stages || []).length - 1 && (
                        <ChevronRight className="w-3 h-3 text-muted-foreground flex-shrink-0" />
                      )}
                    </React.Fragment>
                  ))}
                </div>
              </div>

              {/* Stats - always show both for consistency */}
              <div className="flex items-center gap-4 mb-4 text-sm">
                <div className="flex items-center gap-1 text-muted-foreground">
                  <FileText className="w-4 h-4" />
                  <span>{playbook.artifacts_count || 0} artifacts</span>
                </div>
                <div className={cn(
                  "flex items-center gap-1",
                  playbook.conversion_rate ? "text-green-600" : "text-muted-foreground/50"
                )}>
                  <CheckCircle2 className="w-4 h-4" />
                  <span>{playbook.conversion_rate ? `${playbook.conversion_rate}%` : '-'} conversion</span>
                </div>
              </div>

              {/* Actions */}
              <div className="mt-auto flex flex-col gap-2 pt-3 border-t border-border sm:flex-row sm:items-center sm:justify-between">
                <div className="flex items-center gap-1">
                  <button
                    onClick={() => {
                      setSelectedPlaybook(playbook);
                      onSelectPlaybook?.(playbook);
                    }}
                    className="p-1.5 hover:bg-secondary rounded transition-colors text-muted-foreground hover:text-foreground"
                    title="Edit"
                  >
                    <Edit className="w-4 h-4" />
                  </button>
                  <button
                    onClick={() => handleDuplicatePlaybook(playbook)}
                    className="p-1.5 hover:bg-secondary rounded transition-colors text-muted-foreground hover:text-foreground"
                    title="Duplicate"
                  >
                    <Copy className="w-4 h-4" />
                  </button>
                  {playbook.status === 'archived' ? (
                    <>
                      <button
                        onClick={() => handleUnarchivePlaybook(playbook.id)}
                        className="p-1.5 hover:bg-secondary rounded transition-colors text-muted-foreground hover:text-green-600"
                        title="Restore"
                      >
                        <ArchiveRestore className="w-4 h-4" />
                      </button>
                      <button
                        onClick={() => handleDeletePlaybook(playbook.id)}
                        className="p-1.5 hover:bg-red-100 dark:hover:bg-red-900/30 rounded transition-colors text-muted-foreground hover:text-red-600"
                        title="Delete permanently"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </>
                  ) : (
                    <button
                      onClick={() => handleArchivePlaybook(playbook.id)}
                      className="p-1.5 hover:bg-secondary rounded transition-colors text-muted-foreground hover:text-yellow-600"
                      title="Archive"
                    >
                      <Archive className="w-4 h-4" />
                    </button>
                  )}
                </div>
                <button
                  onClick={() => {
                    setSelectedPlaybook(playbook);
                    onSelectPlaybook?.(playbook);
                  }}
                  className="self-start text-sm font-medium text-primary transition-colors hover:text-primary/80 sm:self-auto"
                >
                  View Details
                </button>
              </div>
            </div>
          ))}
        </div>
      ) : (
        <div className="flex flex-col items-center justify-center py-20 text-center">
          <BookOpen className="w-16 h-16 text-muted-foreground/30 mb-4" />
          <h3 className="text-lg font-semibold mb-2">
            {viewMode === 'archived' ? 'No archived playbooks' : 'No playbooks yet'}
          </h3>
          <p className="text-muted-foreground mb-6 max-w-md">
            {viewMode === 'archived'
              ? 'Archived playbooks will appear here'
              : 'Create your first playbook to define messaging sequences for your ICPs'
            }
          </p>
          {viewMode !== 'archived' && (
            <button
              onClick={() => setShowGenerateModal(true)}
              className={cn(
                "flex items-center gap-2 bg-gradient-to-r from-purple-500 to-blue-500 text-white rounded-lg font-medium hover:from-purple-600 hover:to-blue-600 transition-colors",
                compact ? "px-3 py-1.5 text-sm" : "px-4 py-2"
              )}
            >
              <Wand2 className="w-4 h-4" />
              Generate with AI
            </button>
          )}
        </div>
      );
      })()}
    </div>
  );
}
