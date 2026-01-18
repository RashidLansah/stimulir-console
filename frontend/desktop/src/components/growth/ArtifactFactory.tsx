import React, { useState, useEffect } from 'react';
import { artifactsApi, notionApi } from '@/lib/api/growth';
import type { GrowthArtifact, ArtifactCreate, ArtifactGenerateRequest, ArtifactType, ArtifactStatus } from '@/lib/types/growth';
import { cn } from '@/lib/utils';
import { 
  Package, 
  Plus, 
  Sparkles,
  RefreshCw,
  Search,
  Filter,
  Edit,
  Copy,
  ExternalLink,
  Send,
  FileText,
  Mail,
  MessageSquare,
  Calculator,
  Presentation,
  CheckCircle2
} from 'lucide-react';
import { useToast } from '@/components/ui/toaster';

const ARTIFACT_TYPES: { value: ArtifactType; label: string; icon: React.ComponentType<{ className?: string }> }[] = [
  { value: 'cold_email', label: 'Cold Email', icon: Mail },
  { value: 'linkedin_message', label: 'LinkedIn Message', icon: MessageSquare },
  { value: 'blog_post', label: 'Blog Post', icon: FileText },
  { value: 'case_study', label: 'Case Study', icon: FileText },
  { value: 'one_pager', label: 'One-Pager', icon: FileText },
  { value: 'battlecard', label: 'Battlecard', icon: Presentation },
  { value: 'roi_calculator', label: 'ROI Calculator', icon: Calculator },
  { value: 'demo_script', label: 'Demo Script', icon: Presentation },
];

export function ArtifactFactory() {
  const [artifacts, setArtifacts] = useState<GrowthArtifact[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedArtifact, setSelectedArtifact] = useState<GrowthArtifact | null>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [typeFilter, setTypeFilter] = useState<string>('all');
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [showGenerateModal, setShowGenerateModal] = useState(false);
  const [isGenerating, setIsGenerating] = useState(false);
  const { addToast } = useToast();

  // Generate form state
  const [generateForm, setGenerateForm] = useState<ArtifactGenerateRequest>({
    artifact_type: 'cold_email',
    icp_id: undefined,
    playbook_id: undefined,
    context: undefined,
  });

  useEffect(() => {
    fetchArtifacts();
  }, [typeFilter, statusFilter]);

  const fetchArtifacts = async () => {
    setLoading(true);
    try {
      const params: { artifact_type?: ArtifactType; status?: ArtifactStatus } = {};
      if (typeFilter !== 'all') params.artifact_type = typeFilter as ArtifactType;
      if (statusFilter !== 'all') params.status = statusFilter as ArtifactStatus;
      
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

  const handleGenerateArtifact = async () => {
    setIsGenerating(true);
    try {
      const artifact = await artifactsApi.generate(generateForm);
      addToast('Artifact generated successfully', 'success');
      setShowGenerateModal(false);
      setGenerateForm({ artifact_type: 'cold_email', icp_id: undefined, playbook_id: undefined, context: undefined });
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
        title: `${artifact.title} (Copy)`,
        artifact_type: artifact.artifact_type,
        content: artifact.content,
        icp_id: artifact.icp_id,
        playbook_id: artifact.playbook_id,
      };
      await artifactsApi.create(artifactData);
      addToast('Artifact duplicated', 'success');
      fetchArtifacts();
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to duplicate artifact', 'error');
    }
  };

  const getTypeIcon = (type: string) => {
    const typeConfig = ARTIFACT_TYPES.find(t => t.value === type);
    return typeConfig?.icon || FileText;
  };

  const statusColors: Record<ArtifactStatus, string> = {
    draft: 'bg-gray-100 text-gray-700 dark:bg-gray-900/30 dark:text-gray-400',
    review: 'bg-yellow-100 text-yellow-700 dark:bg-yellow-900/30 dark:text-yellow-400',
    published: 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400',
    archived: 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400',
  };

  const filteredArtifacts = artifacts.filter(artifact => {
    if (searchQuery) {
      const query = searchQuery.toLowerCase();
      const contentStr = typeof artifact.content === 'string' ? artifact.content : JSON.stringify(artifact.content || '');
      return (
        artifact.title.toLowerCase().includes(query) ||
        contentStr.toLowerCase().includes(query) ||
        artifact.icp_name?.toLowerCase().includes(query)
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
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-card border border-border rounded-xl p-6 w-full max-w-md">
            <h3 className="text-lg font-semibold mb-4">Generate New Artifact</h3>
            <div className="space-y-4">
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
              <div>
                <label className="text-sm font-medium mb-2 block">Context / Instructions</label>
                <textarea
                  value={generateForm.context || ''}
                  onChange={(e) => setGenerateForm({ ...generateForm, context: e.target.value || undefined })}
                  placeholder="Provide context for the AI to generate relevant content..."
                  className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50 resize-none"
                  rows={4}
                />
              </div>
            </div>
            <div className="flex justify-end gap-2 mt-6">
              <button
                onClick={() => setShowGenerateModal(false)}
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
        <div className="flex items-center gap-2">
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
        </div>
      </div>

      {/* Artifacts Grid */}
      {filteredArtifacts.length > 0 ? (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {filteredArtifacts.map((artifact) => {
            const TypeIcon = getTypeIcon(artifact.artifact_type);
            const contentStr = typeof artifact.content === 'string' ? artifact.content : JSON.stringify(artifact.content || '');
            return (
              <div
                key={artifact.id}
                className="bg-card border border-border rounded-xl p-4 hover:shadow-md transition-all cursor-pointer"
                onClick={() => setSelectedArtifact(artifact)}
              >
                {/* Header */}
                <div className="flex items-start justify-between gap-3 mb-3">
                  <div className="flex items-center gap-2">
                    <div className="p-2 bg-secondary rounded-lg">
                      <TypeIcon className="w-4 h-4" />
                    </div>
                    <div className="min-w-0">
                      <h4 className="font-semibold truncate">{artifact.title}</h4>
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
                {contentStr && (
                  <p className="text-sm text-muted-foreground line-clamp-2 mb-3">
                    {contentStr.substring(0, 150)}...
                  </p>
                )}

                {/* Meta */}
                <div className="flex flex-wrap gap-2 mb-3">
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
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-card border border-border rounded-xl w-full max-w-2xl max-h-[80vh] overflow-hidden flex flex-col">
            <div className="px-6 py-4 border-b border-border flex items-center justify-between">
              <div>
                <h3 className="text-lg font-semibold">{selectedArtifact.title}</h3>
                <span className="text-sm text-muted-foreground capitalize">
                  {selectedArtifact.artifact_type.replace('_', ' ')}
                </span>
              </div>
              <button
                onClick={() => setSelectedArtifact(null)}
                className="p-2 hover:bg-secondary rounded-lg transition-colors"
              >
                <span className="sr-only">Close</span>
                &times;
              </button>
            </div>
            <div className="flex-1 overflow-y-auto p-6">
              <div className="prose prose-sm dark:prose-invert max-w-none">
                <pre className="whitespace-pre-wrap bg-secondary/30 rounded-lg p-4 text-sm">
                  {typeof selectedArtifact.content === 'string' 
                    ? selectedArtifact.content 
                    : JSON.stringify(selectedArtifact.content, null, 2) || 'No content yet'}
                </pre>
              </div>
            </div>
            <div className="px-6 py-4 border-t border-border flex items-center justify-between">
              <div className="flex items-center gap-2">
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
          </div>
        </div>
      )}
    </div>
  );
}
