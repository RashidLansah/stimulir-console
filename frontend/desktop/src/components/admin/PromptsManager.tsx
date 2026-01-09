import React, { useState, useEffect } from 'react';
import apiClient from '@/lib/api/client';
import { useToast } from '@/components/ui/toaster';
import { motion, AnimatePresence } from 'framer-motion';
import { cn } from '@/lib/utils';
import {
  FileText,
  Search,
  RefreshCw,
  Plus,
  ChevronDown,
  ChevronRight,
  Tag,
  Clock,
  GitBranch,
  Edit3,
  Trash2,
  Save,
  X,
  Check,
  AlertCircle,
  Copy,
  Loader2
} from 'lucide-react';

interface Prompt {
  id: string;
  key: string;
  name: string;
  content: string;
  prompt_type: string | null;
  variables: Record<string, any>;
  version: number;
  label: string | null;
  active: boolean;
  change_notes: string | null;
  seed_file: string | null;
  created_at: string;
  updated_at: string;
}

interface PromptVersion extends Prompt {}

interface SyncResult {
  synced: number;
  skipped: number;
  failed: number;
  prompts: Array<{ key: string; action: string; version: number }>;
  errors: Array<{ key: string; error: string }>;
  synced_at: string;
}

export function PromptsManager() {
  const [prompts, setPrompts] = useState<Prompt[]>([]);
  const [loading, setLoading] = useState(true);
  const [searchQuery, setSearchQuery] = useState('');
  const [typeFilter, setTypeFilter] = useState<string>('all');
  const [syncing, setSyncing] = useState(false);
  const [expandedPrompt, setExpandedPrompt] = useState<string | null>(null);
  const [versions, setVersions] = useState<Record<string, PromptVersion[]>>({});
  const [loadingVersions, setLoadingVersions] = useState<string | null>(null);
  const [editingPrompt, setEditingPrompt] = useState<Prompt | null>(null);
  const [editContent, setEditContent] = useState('');
  const [editChangeNotes, setEditChangeNotes] = useState('');
  const [saving, setSaving] = useState(false);
  const [showNewPrompt, setShowNewPrompt] = useState(false);
  const [newPrompt, setNewPrompt] = useState({
    key: '',
    name: '',
    content: '',
    prompt_type: 'utility',
    change_notes: ''
  });
  const [applyingLabel, setApplyingLabel] = useState<{ key: string; version: number } | null>(null);
  const { addToast } = useToast();

  useEffect(() => {
    fetchPrompts();
  }, []);

  const fetchPrompts = async () => {
    setLoading(true);
    try {
      const res = await apiClient.get('/api/v1/admin/prompts');
      setPrompts(res.data);
    } catch (error) {
      console.error('Failed to fetch prompts:', error);
      addToast('Failed to load prompts', 'error');
    } finally {
      setLoading(false);
    }
  };

  const handleSync = async () => {
    setSyncing(true);
    try {
      const res = await apiClient.post<SyncResult>('/api/v1/admin/prompts/sync');
      const result = res.data;

      if (result.failed > 0) {
        addToast(
          `Sync completed with ${result.failed} errors. ${result.synced} synced, ${result.skipped} skipped.`,
          'warning'
        );
      } else {
        addToast(
          `Sync complete: ${result.synced} synced, ${result.skipped} unchanged`,
          'success'
        );
      }
      await fetchPrompts();
    } catch (error: any) {
      addToast(error.response?.data?.detail || 'Failed to sync prompts', 'error');
    } finally {
      setSyncing(false);
    }
  };

  const fetchVersions = async (key: string) => {
    if (versions[key]) return;

    setLoadingVersions(key);
    try {
      const res = await apiClient.get(`/api/v1/admin/prompts/${key}/versions`);
      setVersions((prev) => ({ ...prev, [key]: res.data }));
    } catch (error) {
      console.error('Failed to fetch versions:', error);
      addToast('Failed to load versions', 'error');
    } finally {
      setLoadingVersions(null);
    }
  };

  const handleToggleExpand = async (key: string) => {
    if (expandedPrompt === key) {
      setExpandedPrompt(null);
    } else {
      setExpandedPrompt(key);
      await fetchVersions(key);
    }
  };

  const handleEdit = (prompt: Prompt) => {
    setEditingPrompt(prompt);
    setEditContent(prompt.content);
    setEditChangeNotes('');
  };

  const handleSaveEdit = async () => {
    if (!editingPrompt) return;

    setSaving(true);
    try {
      await apiClient.post('/api/v1/admin/prompts', {
        key: editingPrompt.key,
        content: editContent,
        name: editingPrompt.name,
        prompt_type: editingPrompt.prompt_type,
        variables: editingPrompt.variables,
        change_notes: editChangeNotes || 'Updated via admin dashboard'
      });

      addToast(`Created new version of ${editingPrompt.key}`, 'success');
      setEditingPrompt(null);
      setEditContent('');
      setEditChangeNotes('');

      // Clear cached versions and refetch
      setVersions((prev) => {
        const updated = { ...prev };
        delete updated[editingPrompt.key];
        return updated;
      });
      await fetchPrompts();
    } catch (error: any) {
      addToast(error.response?.data?.detail || 'Failed to save prompt', 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleCreatePrompt = async () => {
    if (!newPrompt.key || !newPrompt.content) {
      addToast('Key and content are required', 'warning');
      return;
    }

    setSaving(true);
    try {
      await apiClient.post('/api/v1/admin/prompts', {
        key: newPrompt.key,
        content: newPrompt.content,
        name: newPrompt.name || newPrompt.key.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase()),
        prompt_type: newPrompt.prompt_type,
        change_notes: newPrompt.change_notes || 'Created via admin dashboard'
      });

      addToast(`Created prompt ${newPrompt.key}`, 'success');
      setShowNewPrompt(false);
      setNewPrompt({ key: '', name: '', content: '', prompt_type: 'utility', change_notes: '' });
      await fetchPrompts();
    } catch (error: any) {
      addToast(error.response?.data?.detail || 'Failed to create prompt', 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleApplyLabel = async (key: string, version: number, label: string) => {
    setApplyingLabel({ key, version });
    try {
      await apiClient.put(`/api/v1/admin/prompts/${key}/${version}/label`, null, {
        params: { label }
      });
      addToast(`Applied "${label}" label to ${key} v${version}`, 'success');

      // Clear cached versions and refetch
      setVersions((prev) => {
        const updated = { ...prev };
        delete updated[key];
        return updated;
      });
      await fetchPrompts();
      await fetchVersions(key);
    } catch (error: any) {
      addToast(error.response?.data?.detail || 'Failed to apply label', 'error');
    } finally {
      setApplyingLabel(null);
    }
  };

  const handleDeactivate = async (key: string, version: number) => {
    if (!confirm(`Deactivate ${key} v${version}? This will soft-delete this version.`)) return;

    try {
      await apiClient.delete(`/api/v1/admin/prompts/${key}/${version}`);
      addToast(`Deactivated ${key} v${version}`, 'success');

      // Clear cached versions and refetch
      setVersions((prev) => {
        const updated = { ...prev };
        delete updated[key];
        return updated;
      });
      await fetchPrompts();
    } catch (error: any) {
      addToast(error.response?.data?.detail || 'Failed to deactivate prompt', 'error');
    }
  };

  const handleCopyContent = (content: string) => {
    navigator.clipboard.writeText(content);
    addToast('Copied to clipboard', 'success');
  };

  const filteredPrompts = prompts.filter((prompt) => {
    const matchesSearch =
      prompt.key.toLowerCase().includes(searchQuery.toLowerCase()) ||
      prompt.name.toLowerCase().includes(searchQuery.toLowerCase()) ||
      prompt.content.toLowerCase().includes(searchQuery.toLowerCase());

    const matchesType = typeFilter === 'all' || prompt.prompt_type === typeFilter;

    return matchesSearch && matchesType;
  });

  const promptTypes = ['all', 'system', 'utility', 'task'];

  if (loading) {
    return (
      <div className="flex items-center justify-center py-20">
        <Loader2 className="w-8 h-8 animate-spin text-primary" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-xl font-semibold">Prompt Management</h2>
          <p className="text-sm text-muted-foreground mt-1">
            Version-controlled prompts with seed file integration
          </p>
        </div>
        <div className="flex items-center gap-3">
          <button
            onClick={handleSync}
            disabled={syncing}
            className={cn(
              "flex items-center gap-2 px-4 py-2 bg-secondary hover:bg-secondary/80 rounded-lg transition-colors",
              syncing && "opacity-50 cursor-not-allowed"
            )}
          >
            <RefreshCw className={cn("w-4 h-4", syncing && "animate-spin")} />
            <span>Sync</span>
          </button>
          <button
            onClick={() => setShowNewPrompt(true)}
            className="flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 transition-colors"
          >
            <Plus className="w-4 h-4" />
            <span>New Prompt</span>
          </button>
        </div>
      </div>

      {/* Filters */}
      <div className="flex items-center gap-4">
        <div className="relative flex-1 max-w-md">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
          <input
            type="text"
            placeholder="Search prompts..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full pl-10 pr-4 py-2 bg-secondary rounded-lg focus:outline-none focus:ring-2 focus:ring-primary"
          />
        </div>
        <div className="flex items-center gap-2">
          {promptTypes.map((type) => (
            <button
              key={type}
              onClick={() => setTypeFilter(type)}
              className={cn(
                "px-3 py-1.5 text-sm rounded-lg transition-colors capitalize",
                typeFilter === type
                  ? "bg-primary text-primary-foreground"
                  : "bg-secondary hover:bg-secondary/80 text-muted-foreground"
              )}
            >
              {type}
            </button>
          ))}
        </div>
      </div>

      {/* Stats */}
      <div className="grid grid-cols-4 gap-4">
        <div className="bg-card rounded-lg p-4 border border-border">
          <div className="text-2xl font-bold">{prompts.length}</div>
          <div className="text-sm text-muted-foreground">Total Prompts</div>
        </div>
        <div className="bg-card rounded-lg p-4 border border-border">
          <div className="text-2xl font-bold">
            {prompts.filter((p) => p.prompt_type === 'system').length}
          </div>
          <div className="text-sm text-muted-foreground">System Prompts</div>
        </div>
        <div className="bg-card rounded-lg p-4 border border-border">
          <div className="text-2xl font-bold">
            {prompts.filter((p) => p.prompt_type === 'utility').length}
          </div>
          <div className="text-sm text-muted-foreground">Utility Prompts</div>
        </div>
        <div className="bg-card rounded-lg p-4 border border-border">
          <div className="text-2xl font-bold">
            {prompts.filter((p) => p.label === 'production').length}
          </div>
          <div className="text-sm text-muted-foreground">In Production</div>
        </div>
      </div>

      {/* Prompts List */}
      <div className="space-y-3">
        {filteredPrompts.length === 0 ? (
          <div className="text-center py-12 text-muted-foreground">
            <FileText className="w-12 h-12 mx-auto mb-4 opacity-50" />
            <p>No prompts found</p>
          </div>
        ) : (
          filteredPrompts.map((prompt) => (
            <div
              key={prompt.id}
              className="bg-card rounded-lg border border-border overflow-hidden"
            >
              {/* Prompt Header */}
              <div
                className="flex items-center justify-between p-4 cursor-pointer hover:bg-secondary/50 transition-colors"
                onClick={() => handleToggleExpand(prompt.key)}
              >
                <div className="flex items-center gap-3">
                  {expandedPrompt === prompt.key ? (
                    <ChevronDown className="w-4 h-4 text-muted-foreground" />
                  ) : (
                    <ChevronRight className="w-4 h-4 text-muted-foreground" />
                  )}
                  <FileText className="w-5 h-5 text-primary" />
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-medium">{prompt.name}</span>
                      <code className="text-xs bg-secondary px-2 py-0.5 rounded">
                        {prompt.key}
                      </code>
                    </div>
                    <div className="flex items-center gap-2 text-xs text-muted-foreground mt-0.5">
                      <span className="capitalize">{prompt.prompt_type || 'untyped'}</span>
                      <span>•</span>
                      <span>v{prompt.version}</span>
                      {prompt.seed_file && (
                        <>
                          <span>•</span>
                          <span className="text-blue-400">{prompt.seed_file}</span>
                        </>
                      )}
                    </div>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  {prompt.label && (
                    <span
                      className={cn(
                        "px-2 py-0.5 text-xs rounded-full font-medium",
                        prompt.label === 'production'
                          ? "bg-green-500/20 text-green-400"
                          : prompt.label === 'staging'
                          ? "bg-yellow-500/20 text-yellow-400"
                          : "bg-blue-500/20 text-blue-400"
                      )}
                    >
                      {prompt.label}
                    </span>
                  )}
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      handleEdit(prompt);
                    }}
                    className="p-1.5 hover:bg-secondary rounded transition-colors"
                    title="Edit"
                  >
                    <Edit3 className="w-4 h-4" />
                  </button>
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      handleCopyContent(prompt.content);
                    }}
                    className="p-1.5 hover:bg-secondary rounded transition-colors"
                    title="Copy content"
                  >
                    <Copy className="w-4 h-4" />
                  </button>
                </div>
              </div>

              {/* Expanded Content */}
              <AnimatePresence>
                {expandedPrompt === prompt.key && (
                  <motion.div
                    initial={{ height: 0, opacity: 0 }}
                    animate={{ height: 'auto', opacity: 1 }}
                    exit={{ height: 0, opacity: 0 }}
                    transition={{ duration: 0.2 }}
                    className="overflow-hidden"
                  >
                    <div className="border-t border-border p-4 space-y-4">
                      {/* Current Content Preview */}
                      <div>
                        <h4 className="text-sm font-medium mb-2">Content Preview</h4>
                        <pre className="bg-secondary/50 p-3 rounded-lg text-xs overflow-x-auto max-h-48">
                          {prompt.content.substring(0, 500)}
                          {prompt.content.length > 500 && '...'}
                        </pre>
                      </div>

                      {/* Version History */}
                      <div>
                        <h4 className="text-sm font-medium mb-2 flex items-center gap-2">
                          <GitBranch className="w-4 h-4" />
                          Version History
                        </h4>
                        {loadingVersions === prompt.key ? (
                          <div className="flex items-center gap-2 text-sm text-muted-foreground">
                            <Loader2 className="w-4 h-4 animate-spin" />
                            Loading versions...
                          </div>
                        ) : versions[prompt.key] ? (
                          <div className="space-y-2">
                            {versions[prompt.key].map((ver) => (
                              <div
                                key={ver.id}
                                className={cn(
                                  "flex items-center justify-between p-2 rounded-lg",
                                  ver.version === prompt.version
                                    ? "bg-primary/10 border border-primary/20"
                                    : "bg-secondary/50"
                                )}
                              >
                                <div className="flex items-center gap-3">
                                  <span className="text-sm font-mono">v{ver.version}</span>
                                  {ver.label && (
                                    <span
                                      className={cn(
                                        "px-1.5 py-0.5 text-[10px] rounded font-medium",
                                        ver.label === 'production'
                                          ? "bg-green-500/20 text-green-400"
                                          : "bg-yellow-500/20 text-yellow-400"
                                      )}
                                    >
                                      {ver.label}
                                    </span>
                                  )}
                                  <span className="text-xs text-muted-foreground">
                                    {ver.change_notes || 'No notes'}
                                  </span>
                                </div>
                                <div className="flex items-center gap-2">
                                  <span className="text-xs text-muted-foreground">
                                    {new Date(ver.created_at).toLocaleDateString()}
                                  </span>
                                  <div className="flex items-center gap-1">
                                    <button
                                      onClick={() => handleApplyLabel(prompt.key, ver.version, 'production')}
                                      disabled={applyingLabel?.key === prompt.key && applyingLabel?.version === ver.version}
                                      className={cn(
                                        "px-2 py-0.5 text-xs rounded transition-colors",
                                        ver.label === 'production'
                                          ? "bg-green-500/20 text-green-400"
                                          : "hover:bg-secondary text-muted-foreground"
                                      )}
                                      title="Set as production"
                                    >
                                      prod
                                    </button>
                                    <button
                                      onClick={() => handleApplyLabel(prompt.key, ver.version, 'staging')}
                                      disabled={applyingLabel?.key === prompt.key && applyingLabel?.version === ver.version}
                                      className={cn(
                                        "px-2 py-0.5 text-xs rounded transition-colors",
                                        ver.label === 'staging'
                                          ? "bg-yellow-500/20 text-yellow-400"
                                          : "hover:bg-secondary text-muted-foreground"
                                      )}
                                      title="Set as staging"
                                    >
                                      staging
                                    </button>
                                    {ver.active && ver.version !== prompt.version && (
                                      <button
                                        onClick={() => handleDeactivate(prompt.key, ver.version)}
                                        className="p-1 hover:bg-red-500/20 hover:text-red-400 rounded transition-colors"
                                        title="Deactivate"
                                      >
                                        <Trash2 className="w-3 h-3" />
                                      </button>
                                    )}
                                  </div>
                                </div>
                              </div>
                            ))}
                          </div>
                        ) : null}
                      </div>

                      {/* Variables */}
                      {Object.keys(prompt.variables).length > 0 && (
                        <div>
                          <h4 className="text-sm font-medium mb-2">Template Variables</h4>
                          <div className="flex flex-wrap gap-2">
                            {Object.keys(prompt.variables).map((varName) => (
                              <code
                                key={varName}
                                className="text-xs bg-secondary px-2 py-1 rounded"
                              >
                                {`{{${varName}}}`}
                              </code>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>
            </div>
          ))
        )}
      </div>

      {/* Edit Modal */}
      <AnimatePresence>
        {editingPrompt && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 p-4"
            onClick={() => setEditingPrompt(null)}
          >
            <motion.div
              initial={{ scale: 0.95 }}
              animate={{ scale: 1 }}
              exit={{ scale: 0.95 }}
              className="bg-card rounded-xl border border-border w-full max-w-3xl max-h-[80vh] overflow-hidden"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="flex items-center justify-between p-4 border-b border-border">
                <div>
                  <h3 className="font-semibold">Edit Prompt</h3>
                  <p className="text-sm text-muted-foreground">
                    {editingPrompt.key} (Creates v{editingPrompt.version + 1})
                  </p>
                </div>
                <button
                  onClick={() => setEditingPrompt(null)}
                  className="p-2 hover:bg-secondary rounded-lg transition-colors"
                >
                  <X className="w-5 h-5" />
                </button>
              </div>

              <div className="p-4 space-y-4 max-h-[60vh] overflow-y-auto">
                <div>
                  <label className="block text-sm font-medium mb-2">Content</label>
                  <textarea
                    value={editContent}
                    onChange={(e) => setEditContent(e.target.value)}
                    rows={15}
                    className="w-full p-3 bg-secondary rounded-lg focus:outline-none focus:ring-2 focus:ring-primary font-mono text-sm"
                  />
                </div>
                <div>
                  <label className="block text-sm font-medium mb-2">Change Notes</label>
                  <input
                    type="text"
                    value={editChangeNotes}
                    onChange={(e) => setEditChangeNotes(e.target.value)}
                    placeholder="Describe what changed..."
                    className="w-full p-3 bg-secondary rounded-lg focus:outline-none focus:ring-2 focus:ring-primary"
                  />
                </div>
              </div>

              <div className="flex items-center justify-end gap-3 p-4 border-t border-border">
                <button
                  onClick={() => setEditingPrompt(null)}
                  className="px-4 py-2 text-muted-foreground hover:text-foreground transition-colors"
                >
                  Cancel
                </button>
                <button
                  onClick={handleSaveEdit}
                  disabled={saving || editContent === editingPrompt.content}
                  className={cn(
                    "flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg transition-colors",
                    (saving || editContent === editingPrompt.content) && "opacity-50 cursor-not-allowed"
                  )}
                >
                  {saving ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <Save className="w-4 h-4" />
                  )}
                  <span>Save New Version</span>
                </button>
              </div>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>

      {/* New Prompt Modal */}
      <AnimatePresence>
        {showNewPrompt && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 p-4"
            onClick={() => setShowNewPrompt(false)}
          >
            <motion.div
              initial={{ scale: 0.95 }}
              animate={{ scale: 1 }}
              exit={{ scale: 0.95 }}
              className="bg-card rounded-xl border border-border w-full max-w-3xl max-h-[80vh] overflow-hidden"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="flex items-center justify-between p-4 border-b border-border">
                <h3 className="font-semibold">Create New Prompt</h3>
                <button
                  onClick={() => setShowNewPrompt(false)}
                  className="p-2 hover:bg-secondary rounded-lg transition-colors"
                >
                  <X className="w-5 h-5" />
                </button>
              </div>

              <div className="p-4 space-y-4 max-h-[60vh] overflow-y-auto">
                <div className="grid grid-cols-2 gap-4">
                  <div>
                    <label className="block text-sm font-medium mb-2">Key *</label>
                    <input
                      type="text"
                      value={newPrompt.key}
                      onChange={(e) => setNewPrompt((p) => ({ ...p, key: e.target.value }))}
                      placeholder="e.g., my_custom_prompt"
                      className="w-full p-3 bg-secondary rounded-lg focus:outline-none focus:ring-2 focus:ring-primary font-mono"
                    />
                  </div>
                  <div>
                    <label className="block text-sm font-medium mb-2">Name</label>
                    <input
                      type="text"
                      value={newPrompt.name}
                      onChange={(e) => setNewPrompt((p) => ({ ...p, name: e.target.value }))}
                      placeholder="Human readable name"
                      className="w-full p-3 bg-secondary rounded-lg focus:outline-none focus:ring-2 focus:ring-primary"
                    />
                  </div>
                </div>
                <div>
                  <label className="block text-sm font-medium mb-2">Type</label>
                  <select
                    value={newPrompt.prompt_type}
                    onChange={(e) => setNewPrompt((p) => ({ ...p, prompt_type: e.target.value }))}
                    className="w-full p-3 bg-secondary rounded-lg focus:outline-none focus:ring-2 focus:ring-primary"
                  >
                    <option value="system">System</option>
                    <option value="utility">Utility</option>
                    <option value="task">Task</option>
                  </select>
                </div>
                <div>
                  <label className="block text-sm font-medium mb-2">Content *</label>
                  <textarea
                    value={newPrompt.content}
                    onChange={(e) => setNewPrompt((p) => ({ ...p, content: e.target.value }))}
                    rows={12}
                    placeholder="Enter prompt content... Use {{variable_name}} for template variables."
                    className="w-full p-3 bg-secondary rounded-lg focus:outline-none focus:ring-2 focus:ring-primary font-mono text-sm"
                  />
                </div>
                <div>
                  <label className="block text-sm font-medium mb-2">Change Notes</label>
                  <input
                    type="text"
                    value={newPrompt.change_notes}
                    onChange={(e) => setNewPrompt((p) => ({ ...p, change_notes: e.target.value }))}
                    placeholder="Initial creation notes..."
                    className="w-full p-3 bg-secondary rounded-lg focus:outline-none focus:ring-2 focus:ring-primary"
                  />
                </div>
              </div>

              <div className="flex items-center justify-end gap-3 p-4 border-t border-border">
                <button
                  onClick={() => setShowNewPrompt(false)}
                  className="px-4 py-2 text-muted-foreground hover:text-foreground transition-colors"
                >
                  Cancel
                </button>
                <button
                  onClick={handleCreatePrompt}
                  disabled={saving || !newPrompt.key || !newPrompt.content}
                  className={cn(
                    "flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg transition-colors",
                    (saving || !newPrompt.key || !newPrompt.content) && "opacity-50 cursor-not-allowed"
                  )}
                >
                  {saving ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <Plus className="w-4 h-4" />
                  )}
                  <span>Create Prompt</span>
                </button>
              </div>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
