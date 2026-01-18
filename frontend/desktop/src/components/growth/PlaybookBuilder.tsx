import React, { useState, useEffect } from 'react';
import { playbooksApi } from '@/lib/api/growth';
import type { GrowthPlaybook, PlaybookCreate } from '@/lib/types/growth';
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
  Sparkles,
  FileText
} from 'lucide-react';
import { useToast } from '@/components/ui/toaster';

interface PlaybookTemplate {
  id: string;
  name: string;
  description: string;
  stages: string[];
  artifact_types: string[];
}

const DEFAULT_TEMPLATES: PlaybookTemplate[] = [
  {
    id: 'outbound-cold',
    name: 'Cold Outbound',
    description: 'Multi-touch sequence for cold prospects',
    stages: ['Initial Outreach', 'Follow-up 1', 'Follow-up 2', 'Break-up'],
    artifact_types: ['cold_email', 'linkedin_message'],
  },
  {
    id: 'inbound-nurture',
    name: 'Inbound Nurture',
    description: 'Nurture sequence for inbound leads',
    stages: ['Welcome', 'Education', 'Case Study', 'Demo Invite'],
    artifact_types: ['email', 'blog_post', 'case_study'],
  },
  {
    id: 'enterprise-sale',
    name: 'Enterprise Sale',
    description: 'Full-cycle enterprise playbook',
    stages: ['Discovery', 'Technical Review', 'Business Case', 'Negotiation', 'Close'],
    artifact_types: ['one_pager', 'battlecard', 'roi_calculator', 'proposal'],
  },
];

export function PlaybookBuilder() {
  const [playbooks, setPlaybooks] = useState<GrowthPlaybook[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedPlaybook, setSelectedPlaybook] = useState<GrowthPlaybook | null>(null);
  const [showTemplates, setShowTemplates] = useState(false);
  const [showForm, setShowForm] = useState(false);
  const { addToast } = useToast();

  // New playbook form state
  const [newPlaybook, setNewPlaybook] = useState({
    name: '',
    description: '',
    stages: ['Stage 1'],
    icp_id: '',
  });

  useEffect(() => {
    fetchPlaybooks();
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

  const handleCreatePlaybook = async (template?: PlaybookTemplate) => {
    const playbookData: PlaybookCreate = template ? {
      name: template.name,
      description: template.description,
      stages: template.stages,
    } : {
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
      setShowTemplates(false);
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
        stages: playbook.stages,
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
    draft: 'bg-gray-100 text-gray-700 dark:bg-gray-900/30 dark:text-gray-400',
    active: 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400',
    archived: 'bg-yellow-100 text-yellow-700 dark:bg-yellow-900/30 dark:text-yellow-400',
  };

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
          <h2 className="text-2xl font-bold">Playbook Builder</h2>
          <p className="text-muted-foreground mt-1">
            Create and manage messaging playbooks for each ICP
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => setShowTemplates(true)}
            className="flex items-center gap-2 px-4 py-2 border border-border rounded-lg font-medium hover:bg-secondary transition-colors"
          >
            <Sparkles className="w-4 h-4" />
            Use Template
          </button>
          <button
            onClick={() => setShowForm(true)}
            className="flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg font-medium hover:bg-primary/90 transition-colors"
          >
            <Plus className="w-4 h-4" />
            New Playbook
          </button>
        </div>
      </div>

      {/* Templates Modal */}
      {showTemplates && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-card border border-border rounded-xl p-6 w-full max-w-2xl max-h-[80vh] overflow-y-auto">
            <h3 className="text-lg font-semibold mb-4">Choose a Template</h3>
            <div className="grid gap-4">
              {DEFAULT_TEMPLATES.map((template) => (
                <button
                  key={template.id}
                  onClick={() => handleCreatePlaybook(template)}
                  className="p-4 border border-border rounded-lg text-left hover:border-primary/50 hover:bg-primary/5 transition-all"
                >
                  <div className="flex items-start justify-between">
                    <div>
                      <h4 className="font-semibold">{template.name}</h4>
                      <p className="text-sm text-muted-foreground mt-1">{template.description}</p>
                    </div>
                    <ChevronRight className="w-5 h-5 text-muted-foreground" />
                  </div>
                  <div className="flex flex-wrap gap-2 mt-3">
                    {template.stages.map((stage, i) => (
                      <span key={i} className="px-2 py-0.5 bg-secondary rounded text-xs">
                        {stage}
                      </span>
                    ))}
                  </div>
                </button>
              ))}
            </div>
            <div className="flex justify-end mt-6">
              <button
                onClick={() => setShowTemplates(false)}
                className="px-4 py-2 text-sm hover:bg-secondary rounded-lg transition-colors"
              >
                Cancel
              </button>
            </div>
          </div>
        </div>
      )}

      {/* New Playbook Form Modal */}
      {showForm && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-card border border-border rounded-xl p-6 w-full max-w-md">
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
            <div className="flex justify-end gap-2 mt-6">
              <button
                onClick={() => setShowForm(false)}
                className="px-4 py-2 text-sm hover:bg-secondary rounded-lg transition-colors"
              >
                Cancel
              </button>
              <button
                onClick={() => handleCreatePlaybook()}
                className="px-4 py-2 text-sm bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 transition-colors"
              >
                Create Playbook
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Playbooks Grid */}
      {playbooks.length > 0 ? (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {playbooks.map((playbook) => (
            <div
              key={playbook.id}
              className="bg-card border border-border rounded-xl p-5 hover:shadow-md transition-all"
            >
              {/* Header */}
              <div className="flex items-start justify-between mb-3">
                <div className="flex items-center gap-2">
                  <div className="p-2 bg-primary/10 rounded-lg">
                    <BookOpen className="w-5 h-5 text-primary" />
                  </div>
                  <div>
                    <h3 className="font-semibold">{playbook.name}</h3>
                    {playbook.icp_name && (
                      <span className="text-xs text-muted-foreground">{playbook.icp_name}</span>
                    )}
                  </div>
                </div>
                <span className={cn(
                  "px-2 py-0.5 rounded-full text-xs font-medium capitalize",
                  statusColors[playbook.status]
                )}>
                  {playbook.status}
                </span>
              </div>

              {/* Description */}
              {playbook.description && (
                <p className="text-sm text-muted-foreground mb-3 line-clamp-2">
                  {playbook.description}
                </p>
              )}

              {/* Stages */}
              <div className="mb-4">
                <div className="flex items-center gap-1 text-xs text-muted-foreground mb-2">
                  <span>{playbook.stages.length} stages</span>
                </div>
                <div className="flex items-center gap-1 overflow-x-auto pb-1">
                  {playbook.stages.map((stage, index) => (
                    <React.Fragment key={index}>
                      <span className="px-2 py-1 bg-secondary rounded text-xs whitespace-nowrap">
                        {stage}
                      </span>
                      {index < playbook.stages.length - 1 && (
                        <ChevronRight className="w-3 h-3 text-muted-foreground flex-shrink-0" />
                      )}
                    </React.Fragment>
                  ))}
                </div>
              </div>

              {/* Stats */}
              <div className="flex items-center gap-4 mb-4 text-sm">
                <div className="flex items-center gap-1 text-muted-foreground">
                  <FileText className="w-4 h-4" />
                  <span>{playbook.artifacts_count || 0} artifacts</span>
                </div>
                {playbook.conversion_rate && (
                  <div className="flex items-center gap-1 text-green-600">
                    <CheckCircle2 className="w-4 h-4" />
                    <span>{playbook.conversion_rate}% conversion</span>
                  </div>
                )}
              </div>

              {/* Actions */}
              <div className="flex items-center justify-between pt-3 border-t border-border">
                <div className="flex items-center gap-1">
                  <button
                    onClick={() => setSelectedPlaybook(playbook)}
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
                  {playbook.status !== 'archived' && (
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
                  onClick={() => setSelectedPlaybook(playbook)}
                  className="text-sm text-primary hover:text-primary/80 transition-colors font-medium"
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
          <h3 className="text-lg font-semibold mb-2">No playbooks yet</h3>
          <p className="text-muted-foreground mb-6 max-w-md">
            Create your first playbook to define messaging sequences for your ICPs
          </p>
          <button
            onClick={() => setShowTemplates(true)}
            className="flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg font-medium hover:bg-primary/90 transition-colors"
          >
            <Sparkles className="w-4 h-4" />
            Start with a Template
          </button>
        </div>
      )}
    </div>
  );
}
