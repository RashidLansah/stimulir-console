import React, { useState, useEffect, memo } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { cn } from '@/lib/utils';
import {
  X,
  Building2,
  Mail,
  Phone,
  Linkedin,
  Twitter,
  Globe,
  Star,
  UserPlus,
  Edit2,
  Trash2,
  ChevronRight,
  ExternalLink,
  Clock,
  MessageSquare,
  FileText,
  Tag,
  MoreVertical,
  Check,
  AlertTriangle,
  ArrowLeftCircle,
  Send,
  Sparkles,
  RefreshCw,
  Plus,
  Save,
  Copy,
  Archive,
  Eye,
  ChevronDown,
} from 'lucide-react';
import { leadsApi, artifactsApi, signalsApi } from '@/lib/api/growth';
import type {
  GrowthLead,
  PipelineStage,
  LeadUpdate,
  GrowthArtifact,
  ArtifactType,
  ArtifactStatus,
  ArtifactGenerateRequest,
  DemandSignal,
} from '@/lib/types/growth';
import { useToast } from '@/components/ui/toaster';
import { useAuth } from '@/lib/auth/auth-context';
import { ArtifactContentEditor } from './ArtifactContentEditor';
import { useAppDialog } from '@/components/ui/app-dialog';

interface LeadSidePanelProps {
  leadId: string | null;
  isOpen: boolean;
  onClose: () => void;
  onLeadUpdated?: (lead: GrowthLead) => void;
  onLeadDeleted?: (leadId: string) => void;
  onUnqualify?: (leadId: string) => void;
  /** Initial tab to open (defaults to 'details') */
  initialTab?: 'details' | 'activity' | 'notes' | 'artifacts';
  /** Callback when an artifact is created (for updating counts) */
  onArtifactCreated?: () => void;
}

// Pipeline stages for dropdown
const PIPELINE_STAGES: { value: PipelineStage; label: string; color: string }[] = [
  { value: 'qualified', label: 'Qualified', color: 'bg-blue-500' },
  { value: 'contacted', label: 'Contacted', color: 'bg-cyan-500' },
  { value: 'engaged', label: 'Engaged', color: 'bg-purple-500' },
  { value: 'demo', label: 'Demo', color: 'bg-amber-500' },
  { value: 'converted', label: 'Converted', color: 'bg-green-500' },
  { value: 'lost', label: 'Lost', color: 'bg-gray-500' },
];

// Artifact types for generation
const ARTIFACT_TYPES: { value: ArtifactType; label: string; description: string }[] = [
  { value: 'cold_email', label: 'Cold Email', description: 'Personalized outreach email' },
  { value: 'linkedin_message', label: 'LinkedIn Message', description: 'Connection request or InMail' },
  { value: 'email_sequence', label: 'Email Sequence', description: 'Multi-touch email campaign' },
  { value: 'demo_script', label: 'Discovery Call Script', description: 'Question flow for discovery and qualification' },
  { value: 'one_pager', label: 'One Pager', description: 'Tailored value proposition summary' },
  { value: 'battlecard', label: 'Battlecard', description: 'Competitive positioning for this lead' },
  { value: 'objection_handler', label: 'Objection Handler', description: 'Responses to likely objections' },
  { value: 'case_study', label: 'Case Study', description: 'Relevant success story' },
  { value: 'onboarding_guide', label: 'Onboarding Guide', description: 'Customer onboarding plan and checklist' },
];

// Artifact status workflow
const ARTIFACT_STATUS_CONFIG: { value: ArtifactStatus; label: string; color: string; icon: React.ReactNode }[] = [
  { value: 'draft', label: 'Draft', color: 'bg-gray-500', icon: <Edit2 className="w-3 h-3" /> },
  { value: 'review', label: 'In Review', color: 'bg-amber-500', icon: <Eye className="w-3 h-3" /> },
  { value: 'published', label: 'Published', color: 'bg-green-500', icon: <Check className="w-3 h-3" /> },
  { value: 'archived', label: 'Archived', color: 'bg-gray-400', icon: <Archive className="w-3 h-3" /> },
];

interface SourceSignalSnapshot {
  id?: string;
  author?: string;
  platform?: string;
  title?: string;
  content?: string;
  source_url?: string;
  author_profile_url?: string;
  author_title?: string;
  author_company?: string;
  pain_points?: string[];
}

interface LeadActivityEntry {
  action: string;
  timestamp: string;
  by?: string;
  user_id?: string;
  notes?: string;
  details?: Record<string, unknown> | unknown;
  from?: string;
  to?: string;
}

const formatActivityActionLabel = (action: unknown): string => {
  const normalized = String(action || '').trim().toLowerCase();
  if (!normalized) return 'Activity';
  const labels: Record<string, string> = {
    auto_created: 'Lead Auto-Created',
    lead_created: 'Lead Created',
    lead_updated: 'Lead Updated',
    stage_change: 'Stage Changed',
    stage_changed: 'Stage Changed',
    assignees_updated: 'Assignees Updated',
    enrichment_started: 'Enrichment Started',
    enrichment_completed: 'Enrichment Completed',
    enrichment_failed: 'Enrichment Failed',
    artifact_generated: 'Artifact Generated',
    artifact_updated: 'Artifact Updated',
    artifact_published: 'Artifact Published',
    artifact_deleted: 'Artifact Deleted',
  };
  return labels[normalized] || normalized.replace(/[_-]+/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase());
};

const toActivityTimestamp = (value: unknown): number => {
  const raw = String(value || '').trim();
  if (!raw) return 0;
  const parsed = Date.parse(raw);
  return Number.isFinite(parsed) ? parsed : 0;
};

const formatActivityTimestamp = (value: unknown): string => {
  const ts = toActivityTimestamp(value);
  if (!ts) return 'Unknown time';
  return new Date(ts).toLocaleString();
};

const formatActivityLines = (entry: LeadActivityEntry): string[] => {
  const lines: string[] = [];

  const fromStage = String(entry.from || '').trim();
  const toStage = String(entry.to || '').trim();
  if (fromStage || toStage) {
    lines.push(`Stage: ${fromStage || 'unknown'} -> ${toStage || 'unknown'}`);
  }

  const details = entry.details;
  if (details && typeof details === 'object' && !Array.isArray(details)) {
    const detailsRecord = details as Record<string, unknown>;
    const changedFields = Array.isArray(detailsRecord.changed_fields)
      ? detailsRecord.changed_fields.map((field) => String(field)).filter(Boolean)
      : [];
    if (changedFields.length > 0) {
      lines.push(`Changed: ${changedFields.join(', ')}`);
    }
    const assignedTo = Array.isArray(detailsRecord.assigned_to)
      ? detailsRecord.assigned_to.map((assignee) => String(assignee)).filter(Boolean)
      : [];
    if (assignedTo.length > 0) {
      lines.push(`Assigned: ${assignedTo.join(', ')}`);
    }
    const artifactName = String(detailsRecord.artifact_name || '').trim();
    const artifactType = String(detailsRecord.artifact_type || '').trim();
    if (artifactName || artifactType) {
      lines.push(`Artifact: ${artifactName || artifactType}`);
    }
  }

  const notes = String(entry.notes || '').trim();
  if (notes) lines.push(notes);

  return lines;
};

const asNonEmptyString = (value: unknown): string | null => {
  if (typeof value !== 'string') return null;
  const trimmed = value.trim();
  return trimmed.length > 0 ? trimmed : null;
};

const toSourceSignalSnapshot = (value: unknown): SourceSignalSnapshot | null => {
  let payload: unknown = value;
  if (typeof payload === 'string') {
    const trimmed = payload.trim();
    if (!trimmed) return null;
    try {
      payload = JSON.parse(trimmed);
    } catch {
      return null;
    }
  }
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) return null;
  const record = payload as Record<string, unknown>;
  const painPoints = Array.isArray(record.pain_points)
    ? record.pain_points
        .map((item) => (typeof item === 'string' ? item.trim() : ''))
        .filter(Boolean)
    : undefined;
  const snapshot: SourceSignalSnapshot = {
    id: asNonEmptyString(record.id) || undefined,
    author: asNonEmptyString(record.author) || undefined,
    platform: asNonEmptyString(record.platform) || asNonEmptyString(record.source) || undefined,
    title: asNonEmptyString(record.title) || undefined,
    content: asNonEmptyString(record.content) || undefined,
    source_url: asNonEmptyString(record.source_url) || asNonEmptyString(record.url) || undefined,
    author_profile_url: asNonEmptyString(record.author_profile_url) || undefined,
    author_title: asNonEmptyString(record.author_title) || undefined,
    author_company: asNonEmptyString(record.author_company) || undefined,
    pain_points: painPoints,
  };
  const hasContent = Object.values(snapshot).some((entry) => {
    if (Array.isArray(entry)) return entry.length > 0;
    return typeof entry === 'string' && entry.length > 0;
  });
  return hasContent ? snapshot : null;
};

export function LeadSidePanel({
  leadId,
  isOpen,
  onClose,
  onLeadUpdated,
  onLeadDeleted,
  onUnqualify,
  initialTab = 'details',
  onArtifactCreated,
}: LeadSidePanelProps) {
  const [lead, setLead] = useState<GrowthLead | null>(null);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [editMode, setEditMode] = useState(false);
  const [showStageDropdown, setShowStageDropdown] = useState(false);
  const [activeTab, setActiveTab] = useState<'details' | 'activity' | 'notes' | 'artifacts'>(initialTab);
  const [newNote, setNewNote] = useState('');
  const [newTag, setNewTag] = useState('');
  const [showTagInput, setShowTagInput] = useState(false);
  const [showAssignModal, setShowAssignModal] = useState(false);
  const [assignEmail, setAssignEmail] = useState('');
  const [savingNotes, setSavingNotes] = useState(false);
  const { addToast } = useToast();
  const { user } = useAuth();
  const { confirm } = useAppDialog();

  // Artifacts state
  const [artifacts, setArtifacts] = useState<GrowthArtifact[]>([]);
  const [loadingArtifacts, setLoadingArtifacts] = useState(false);
  const [showGenerateModal, setShowGenerateModal] = useState(false);
  const [generatingArtifact, setGeneratingArtifact] = useState(false);
  const [selectedArtifact, setSelectedArtifact] = useState<GrowthArtifact | null>(null);
  const [showStatusDropdown, setShowStatusDropdown] = useState<string | null>(null);
  const [isEditingArtifact, setIsEditingArtifact] = useState(false);

  // Source signal state
  const [sourceSignal, setSourceSignal] = useState<DemandSignal | null>(null);
  const [loadingSourceSignal, setLoadingSourceSignal] = useState(false);
  const sourceSignalSnapshot = toSourceSignalSnapshot(lead?.enrichment_data?.source_signal);
  const sourceSignalId = (() => {
    const leadSignalId = asNonEmptyString(lead?.source_signal_id);
    if (leadSignalId) return leadSignalId;
    return sourceSignalSnapshot?.id || null;
  })();

  // Generate artifact form
  const [generateForm, setGenerateForm] = useState({
    artifact_type: 'cold_email' as ArtifactType,
    tone: 'professional' as 'formal' | 'casual' | 'friendly' | 'professional',
    length: 'medium' as 'short' | 'medium' | 'long',
    context: '',
    includeNotes: true,
  });

  // Edit form state
  const [editForm, setEditForm] = useState({
    name: '',
    title: '',
    company_name: '',
    company_url: '',
    email: '',
    phone: '',
    linkedin_url: '',
    twitter_handle: '',
    deal_value: '',
    notes: '',
    tags: [] as string[],
  });
  const [notesEditMode, setNotesEditMode] = useState(false);

  // Fetch lead details when leadId changes
  useEffect(() => {
    if (leadId && isOpen) {
      fetchLead(leadId);
      fetchArtifacts(leadId);
    }
  }, [leadId, isOpen]);

  // Fetch source signal when lead has one.
  useEffect(() => {
    if (sourceSignalId && isOpen) {
      fetchSourceSignal(sourceSignalId);
    } else {
      setSourceSignal(null);
    }
  }, [sourceSignalId, isOpen]);

  // Update active tab when initialTab prop changes
  useEffect(() => {
    if (isOpen) {
      setActiveTab(initialTab);
    }
  }, [initialTab, isOpen, leadId]);

  // Fetch source signal for the lead
  const fetchSourceSignal = async (signalId: string) => {
    setLoadingSourceSignal(true);
    try {
      const signal = await signalsApi.get(signalId);
      setSourceSignal(signal);
    } catch (err: any) {
      console.error('Failed to fetch source signal:', err);
      setSourceSignal(null);
    } finally {
      setLoadingSourceSignal(false);
    }
  };

  // Fetch artifacts for the lead
  const fetchArtifacts = async (id: string) => {
    setLoadingArtifacts(true);
    try {
      const data = await artifactsApi.listForLead(id);
      setArtifacts(data);
    } catch (err: any) {
      console.error('Failed to fetch artifacts:', err);
      // Don't show error toast, just set empty
      setArtifacts([]);
    } finally {
      setLoadingArtifacts(false);
    }
  };

  const fetchLead = async (id: string) => {
    setLoading(true);
    try {
      const data = await leadsApi.get(id);
      setLead(data);
      setEditForm({
        name: data.name || '',
        title: data.title || '',
        company_name: data.company_name || '',
        company_url: data.company_url || '',
        email: data.email || '',
        phone: data.phone || '',
        linkedin_url: data.linkedin_url || '',
        twitter_handle: data.twitter_handle || '',
        deal_value: data.deal_value?.toString() || '',
        notes: data.notes || '',
        tags: data.tags || [],
      });
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to load lead details', 'error');
    } finally {
      setLoading(false);
    }
  };

  const handleSave = async () => {
    if (!lead) return;
    setSaving(true);
    try {
      const updateData: LeadUpdate = {
        name: editForm.name,
        title: editForm.title || undefined,
        company_name: editForm.company_name || undefined,
        company_url: editForm.company_url || undefined,
        email: editForm.email || undefined,
        phone: editForm.phone || undefined,
        linkedin_url: editForm.linkedin_url || undefined,
        twitter_handle: editForm.twitter_handle || undefined,
        deal_value: editForm.deal_value ? parseFloat(editForm.deal_value) : undefined,
      };
      const updated = await leadsApi.update(lead.id, updateData);
      setLead(updated);
      setEditMode(false);
      onLeadUpdated?.(updated);
      addToast('Lead updated successfully', 'success');
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to update lead', 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleStageChange = async (newStage: PipelineStage) => {
    if (!lead) return;
    try {
      const updated = await leadsApi.updateStage(lead.id, { stage: newStage });
      setLead(updated);
      onLeadUpdated?.(updated);
      setShowStageDropdown(false);
      addToast(`Lead moved to ${newStage}`, 'success');
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to update stage', 'error');
    }
  };

  const handleDelete = async () => {
    if (!lead) return;
    const shouldDelete = await confirm({
      title: 'Delete lead',
      message: 'Delete this lead? This action cannot be undone.',
      confirmText: 'Delete',
      cancelText: 'Cancel',
      destructive: true,
    });
    if (!shouldDelete) return;
    try {
      await leadsApi.delete(lead.id);
      onLeadDeleted?.(lead.id);
      onClose();
      addToast('Lead deleted', 'success');
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to delete lead', 'error');
    }
  };

  const handleUnqualify = async () => {
    if (!lead) return;
    try {
      await leadsApi.unqualify(lead.id);
      onUnqualify?.(lead.id);
      onClose();
      addToast('Lead unqualified and reverted to signal', 'success');
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to unqualify lead', 'error');
    }
  };

  const handleEnrich = async () => {
    if (!lead) return;
    try {
      await leadsApi.enrich(lead.id);
      addToast('Lead enrichment started', 'success');
      // Refresh after a delay
      setTimeout(() => fetchLead(lead.id), 3000);
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to start enrichment', 'error');
    }
  };

  // Save notes - updates the lead's notes field
  const handleSaveNotes = async () => {
    if (!lead) return;
    setSavingNotes(true);
    try {
      const updated = await leadsApi.update(lead.id, { notes: editForm.notes });
      setLead(updated);
      onLeadUpdated?.(updated);
      addToast('Notes saved', 'success');
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to save notes', 'error');
    } finally {
      setSavingNotes(false);
    }
  };

  // Add a new tag
  const handleAddTag = async () => {
    if (!lead || !newTag.trim()) return;
    const tag = newTag.trim().toLowerCase();
    if (editForm.tags.includes(tag)) {
      addToast('Tag already exists', 'warning');
      return;
    }
    const newTags = [...editForm.tags, tag];
    try {
      const updated = await leadsApi.update(lead.id, { tags: newTags });
      setLead(updated);
      setEditForm(prev => ({ ...prev, tags: newTags }));
      onLeadUpdated?.(updated);
      setNewTag('');
      setShowTagInput(false);
      addToast('Tag added', 'success');
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to add tag', 'error');
    }
  };

  // Remove a tag
  const handleRemoveTag = async (tagToRemove: string) => {
    if (!lead) return;
    const newTags = editForm.tags.filter(t => t !== tagToRemove);
    try {
      const updated = await leadsApi.update(lead.id, { tags: newTags });
      setLead(updated);
      setEditForm(prev => ({ ...prev, tags: newTags }));
      onLeadUpdated?.(updated);
      addToast('Tag removed', 'success');
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to remove tag', 'error');
    }
  };

  // Assign user to lead
  const handleAssign = async () => {
    if (!lead || !assignEmail.trim()) return;
    const email = assignEmail.trim();
    const currentAssigned = lead.assigned_to || [];
    if (currentAssigned.includes(email)) {
      addToast('User already assigned', 'warning');
      return;
    }
    try {
      const updated = await leadsApi.assign(lead.id, {
        assigned_to: [...currentAssigned, email],
        assigned_by: user?.email || 'unknown'
      });
      setLead(updated);
      onLeadUpdated?.(updated);
      setAssignEmail('');
      setShowAssignModal(false);
      addToast('User assigned', 'success');
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to assign user', 'error');
    }
  };

  // Remove assigned user
  const handleUnassign = async (emailToRemove: string) => {
    if (!lead) return;
    const newAssigned = (lead.assigned_to || []).filter(e => e !== emailToRemove);
    try {
      const updated = await leadsApi.assign(lead.id, {
        assigned_to: newAssigned,
        assigned_by: user?.email || 'unknown'
      });
      setLead(updated);
      onLeadUpdated?.(updated);
      addToast('User unassigned', 'success');
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to unassign user', 'error');
    }
  };

  // Get score color based on ICP score
  const getScoreColor = (score?: number) => {
    if (score === undefined) return '';
    if (score >= 80) return 'text-green-600 bg-green-100 dark:bg-green-900/30';
    if (score >= 50) return 'text-yellow-600 bg-yellow-100 dark:bg-yellow-900/30';
    return 'text-gray-600 bg-gray-100 dark:bg-gray-900/30';
  };

  // Render enrichment values without collapsing objects to "[object Object]".
  const formatEnrichmentValue = (value: unknown): string => {
    if (value === null || value === undefined) return '—';
    if (typeof value === 'string') {
      const trimmed = value.trim();
      if ((trimmed.startsWith('{') && trimmed.endsWith('}')) || (trimmed.startsWith('[') && trimmed.endsWith(']'))) {
        try {
          return JSON.stringify(JSON.parse(trimmed), null, 2);
        } catch {
          return value;
        }
      }
      return value;
    }
    if (typeof value === 'number' || typeof value === 'boolean') return String(value);

    if (typeof value === 'object' && value !== null && 'raw_output' in (value as Record<string, unknown>)) {
      const raw = (value as Record<string, unknown>).raw_output;
      if (typeof raw === 'string') {
        const trimmed = raw.trim();
        if ((trimmed.startsWith('{') && trimmed.endsWith('}')) || (trimmed.startsWith('[') && trimmed.endsWith(']'))) {
          try {
            return JSON.stringify(JSON.parse(trimmed), null, 2);
          } catch {
            return raw;
          }
        }
        return raw;
      }
    }

    if (Array.isArray(value)) {
      if (!value.length) return '[]';
      const primitiveItems = value.every(
        (item) => item === null || ['string', 'number', 'boolean'].includes(typeof item)
      );
      if (primitiveItems) {
        return value.map((item) => (item === null ? 'null' : String(item))).join(', ');
      }
    }

    try {
      return JSON.stringify(value, null, 2);
    } catch {
      return String(value);
    }
  };

  // Generate artifact for this lead
  const handleGenerateArtifact = async () => {
    if (!lead?.id || !lead?.name) return;
    setGeneratingArtifact(true);
    try {
      const notesContent = generateForm.includeNotes ? String(lead.notes || '').trim() : '';
      const contextParts = [
        generateForm.context || '',
        notesContent ? `\n\nLead Notes:\n${notesContent}` : '',
      ].filter(Boolean).join('');
      const request: ArtifactGenerateRequest = {
        artifact_type: generateForm.artifact_type,
        lead_id: lead.id,
        context: contextParts || undefined,
        lead_context: {
          name: lead.name,
          title: lead.title,
          company: lead.company_name,
          notes: generateForm.includeNotes ? lead.notes : undefined,
        },
      };
      const artifact = await artifactsApi.generate(request);
      setArtifacts(prev => [artifact, ...prev]);
      setShowGenerateModal(false);
      setGenerateForm({
        artifact_type: 'cold_email',
        tone: 'professional',
        length: 'medium',
        context: '',
        includeNotes: true,
      });
      addToast('Artifact generated successfully', 'success');
      // Show the artifact detail
      setSelectedArtifact(artifact);
      // Notify parent to refresh artifact counts
      onArtifactCreated?.();
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to generate artifact', 'error');
    } finally {
      setGeneratingArtifact(false);
    }
  };

  // Update artifact status
  const handleUpdateArtifactStatus = async (artifactId: string, newStatus: ArtifactStatus) => {
    try {
      const updated = await artifactsApi.update(artifactId, { status: newStatus });
      setArtifacts(prev => prev.map(a => a.id === artifactId ? updated : a));
      if (selectedArtifact?.id === artifactId) {
        setSelectedArtifact(updated);
      }
      setShowStatusDropdown(null);
      addToast(`Status updated to ${newStatus}`, 'success');
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to update status', 'error');
    }
  };

  // Delete artifact
  const handleDeleteArtifact = async (artifactId: string) => {
    const shouldDeleteArtifact = await confirm({
      title: 'Delete artifact',
      message: 'Delete this artifact?',
      confirmText: 'Delete',
      cancelText: 'Cancel',
      destructive: true,
    });
    if (!shouldDeleteArtifact) return;
    try {
      await artifactsApi.delete(artifactId);
      setArtifacts(prev => prev.filter(a => a.id !== artifactId));
      if (selectedArtifact?.id === artifactId) {
        setSelectedArtifact(null);
      }
      addToast('Artifact deleted', 'success');
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to delete artifact', 'error');
    }
  };

  // Update artifact content
  const handleUpdateArtifactContent = async (artifactId: string, content: any) => {
    try {
      const updated = await artifactsApi.update(artifactId, { content });
      setArtifacts(prev => prev.map(a => a.id === artifactId ? updated : a));
      setSelectedArtifact(updated);
      setIsEditingArtifact(false);
      addToast('Artifact updated', 'success');
    } catch (err: any) {
      addToast(err.response?.data?.detail || 'Failed to update artifact', 'error');
    }
  };

  // Copy artifact content to clipboard (without internal metadata)
  const handleCopyArtifact = (artifact: GrowthArtifact) => {
    // Strip internal metadata fields before copying
    const stripMetadata = (obj: any): any => {
      if (!obj || typeof obj !== 'object') return obj;
      if (Array.isArray(obj)) return obj.map(stripMetadata);

      const metadataFields = ['model', 'generated_by', 'artifact_type', '_model', 'llm_model', 'provider', 'usage', 'tokens'];
      const cleaned: Record<string, any> = {};
      for (const [key, value] of Object.entries(obj)) {
        if (metadataFields.includes(key)) continue;
        if (key === 'generated_by' && (value === 'llm' || value === 'template')) continue;
        cleaned[key] = typeof value === 'object' ? stripMetadata(value) : value;
      }
      return cleaned;
    };

    // Extract actual content (skip wrapper)
    let contentToCopy: any = artifact.content;
    if (contentToCopy && typeof contentToCopy === 'object' && 'content' in contentToCopy && typeof contentToCopy.content === 'object') {
      contentToCopy = contentToCopy.content;
    }
    contentToCopy = stripMetadata(contentToCopy);

    const content = typeof contentToCopy === 'string'
      ? contentToCopy
      : JSON.stringify(contentToCopy, null, 2);
    navigator.clipboard.writeText(content);
    addToast('Copied to clipboard', 'success');
  };

  // Get artifact type label
  const getArtifactTypeLabel = (type: ArtifactType) => {
    return ARTIFACT_TYPES.find(t => t.value === type)?.label || type;
  };

  // Get status config
  const getStatusConfig = (status: ArtifactStatus) => {
    return ARTIFACT_STATUS_CONFIG.find(s => s.value === status) || ARTIFACT_STATUS_CONFIG[0];
  };

  // Get a human-readable preview of artifact content
  const getContentPreview = (content: any, artifactType: string): string => {
    if (!content) return '';

    // Handle nested content structure
    const innerContent = content?.content || content;

    // For email sequences
    if ((artifactType === 'cold_email' || artifactType === 'email_sequence') && innerContent?.emails?.length) {
      const count = innerContent.emails.length;
      const firstSubject = innerContent.emails[0]?.subject || '';
      return `${count} email${count > 1 ? 's' : ''} - "${firstSubject.substring(0, 40)}${firstSubject.length > 40 ? '...' : ''}"`;
    }

    // For LinkedIn sequences
    if ((artifactType === 'linkedin_message' || artifactType === 'linkedin_sequence') && innerContent?.messages?.length) {
      const count = innerContent.messages.length;
      return `${count} message${count > 1 ? 's' : ''}`;
    }
    if (artifactType === 'linkedin_message' || artifactType === 'linkedin_sequence') {
      const followupCount = Array.isArray(innerContent?.followups) ? innerContent.followups.length : 0;
      if (innerContent?.connection_request?.message || followupCount > 0) {
        const total = (innerContent?.connection_request?.message ? 1 : 0) + followupCount;
        return `${total} message${total === 1 ? '' : 's'}`;
      }
    }

    if (artifactType === 'demo_script' || artifactType === 'discovery_call') {
      if (Array.isArray(innerContent?.sections) && innerContent.sections.length > 0) {
        return `${innerContent.sections.length} call section${innerContent.sections.length === 1 ? '' : 's'}`;
      }
      if (Array.isArray(innerContent?.discovery) && innerContent.discovery.length > 0) {
        return `${innerContent.discovery.length} discovery question${innerContent.discovery.length === 1 ? '' : 's'}`;
      }
      if (innerContent?.title) {
        return String(innerContent.title);
      }
    }

    if (artifactType === 'one_pager') {
      if (innerContent?.headline) return String(innerContent.headline);
      if (innerContent?.problem_statement) return String(innerContent.problem_statement).substring(0, 80);
    }

    if (artifactType === 'case_study') {
      if (innerContent?.title) return String(innerContent.title);
      if (innerContent?.customer?.company) return `Customer: ${String(innerContent.customer.company)}`;
    }

    if (artifactType === 'battlecard' || artifactType === 'objection_handler') {
      if (innerContent?.quick_summary) return String(innerContent.quick_summary).substring(0, 80);
      if (Array.isArray(innerContent?.objection_handling)) {
        return `${innerContent.objection_handling.length} objection response${innerContent.objection_handling.length === 1 ? '' : 's'}`;
      }
    }

    if (artifactType === 'blog_post') {
      if (innerContent?.title) return String(innerContent.title);
      if (innerContent?.meta_description) return String(innerContent.meta_description).substring(0, 80);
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

    return '';
  };

  // Get current stage config
  const currentStage = PIPELINE_STAGES.find(s => s.value === lead?.stage) || PIPELINE_STAGES[0];

  // Close dropdown when clicking outside
  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (showStageDropdown && !(e.target as Element).closest('[data-stage-dropdown]')) {
        setShowStageDropdown(false);
      }
      if (showStatusDropdown && !(e.target as Element).closest('[data-status-dropdown]')) {
        setShowStatusDropdown(null);
      }
    };
    document.addEventListener('click', handleClickOutside);
    return () => document.removeEventListener('click', handleClickOutside);
  }, [showStageDropdown, showStatusDropdown]);

  if (!isOpen) return null;

  const enrichmentEntries = lead?.enrichment_data
    ? Object.entries(lead.enrichment_data).filter(([key]) => key.toLowerCase() !== 'source_signal')
    : [];
  const shouldShowSourceSignal = Boolean(sourceSignalId || sourceSignalSnapshot || sourceSignal);
  const sourceSignalPreview = sourceSignal
    ? {
        platform: sourceSignal.source,
        author: sourceSignal.author,
        title: sourceSignal.title,
        content: sourceSignal.content,
        authorTitle: sourceSignal.author_title,
        authorCompany: sourceSignal.author_company,
        painPoints: sourceSignal.pain_points,
        sourceUrl: sourceSignal.source_url,
        authorProfileUrl: sourceSignal.author_profile_url,
      }
    : sourceSignalSnapshot
    ? {
        platform: sourceSignalSnapshot.platform,
        author: sourceSignalSnapshot.author,
        title: sourceSignalSnapshot.title,
        content: sourceSignalSnapshot.content,
        authorTitle: sourceSignalSnapshot.author_title,
        authorCompany: sourceSignalSnapshot.author_company,
        painPoints: sourceSignalSnapshot.pain_points,
        sourceUrl: sourceSignalSnapshot.source_url,
        authorProfileUrl: sourceSignalSnapshot.author_profile_url,
      }
    : null;
  const activityItems: LeadActivityEntry[] = Array.isArray(lead?.activity_log)
    ? [...(lead?.activity_log || [])]
        .filter((item): item is LeadActivityEntry => Boolean(item && typeof item === 'object'))
        .sort((a, b) => toActivityTimestamp(b.timestamp) - toActivityTimestamp(a.timestamp))
    : [];

  return (
    <>
      {/* Backdrop */}
      <div
        className="fixed inset-0 bg-transparent z-40 transition-opacity"
        onClick={onClose}
      />

      {/* Panel - slides from RIGHT */}
      <div
        className={cn(
          "fixed top-0 right-0 h-full w-full max-w-lg bg-card border-l border-border shadow-2xl z-50",
          "transform transition-transform duration-300 ease-out",
          isOpen ? "translate-x-0" : "translate-x-full"
        )}
      >
        {loading ? (
          <div className="flex items-center justify-center h-full">
            <RefreshCw className="w-8 h-8 animate-spin text-muted-foreground" />
          </div>
        ) : lead ? (
          <div className="flex flex-col h-full">
            {/* Header */}
            <div className="flex items-center justify-between p-4 border-b border-border">
              <div className="flex items-center gap-3">
                <button
                  onClick={onClose}
                  className="p-2 hover:bg-secondary rounded-lg transition-colors"
                >
                  <X className="w-5 h-5" />
                </button>
                <h2 className="text-lg font-semibold">Lead Details</h2>
              </div>
              <div className="flex items-center gap-2">
                {editMode ? (
                  <>
                    <button
                      onClick={() => setEditMode(false)}
                      className="px-3 py-1.5 text-sm hover:bg-secondary rounded-lg transition-colors"
                    >
                      Cancel
                    </button>
                    <button
                      onClick={handleSave}
                      disabled={saving}
                      className="px-3 py-1.5 text-sm bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 transition-colors disabled:opacity-50"
                    >
                      {saving ? 'Saving...' : 'Save'}
                    </button>
                  </>
                ) : (
                  <>
                    <button
                      onClick={() => setEditMode(true)}
                      className="p-2 hover:bg-secondary rounded-lg transition-colors"
                      title="Edit lead"
                    >
                      <Edit2 className="w-4 h-4" />
                    </button>
                    <button
                      onClick={handleDelete}
                      className="p-2 hover:bg-red-100 dark:hover:bg-red-900/30 text-red-500 rounded-lg transition-colors"
                      title="Delete lead"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </>
                )}
              </div>
            </div>

            {/* Lead Header - Name, Title, Company */}
            <div className="p-4 border-b border-border">
              {editMode ? (
                <div className="space-y-3">
                  <input
                    type="text"
                    value={editForm.name}
                    onChange={(e) => setEditForm({ ...editForm, name: e.target.value })}
                    placeholder="Full Name *"
                    className="w-full px-3 py-2 bg-secondary rounded-lg text-lg font-semibold focus:outline-none focus:ring-2 focus:ring-primary/50"
                  />
                  <input
                    type="text"
                    value={editForm.title}
                    onChange={(e) => setEditForm({ ...editForm, title: e.target.value })}
                    placeholder="Job Title"
                    className="w-full px-3 py-2 bg-secondary rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                  />
                  <input
                    type="text"
                    value={editForm.company_name}
                    onChange={(e) => setEditForm({ ...editForm, company_name: e.target.value })}
                    placeholder="Company Name"
                    className="w-full px-3 py-2 bg-secondary rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                  />
                </div>
              ) : (
                <>
                  <h3 className="text-xl font-bold">{lead.name}</h3>
                  {lead.title && (
                    <p className="text-muted-foreground">{lead.title}</p>
                  )}
                  {lead.company_name && (
                    <div className="flex items-center gap-2 mt-1 text-sm text-muted-foreground">
                      <Building2 className="w-4 h-4" />
                      <span>{lead.company_name}</span>
                      {lead.company_url && (
                        <a
                          href={lead.company_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="hover:text-primary"
                        >
                          <ExternalLink className="w-3.5 h-3.5" />
                        </a>
                      )}
                    </div>
                  )}
                </>
              )}

              {/* Stage + Score badges */}
              <div className="flex items-center gap-2 mt-3">
                {/* Stage dropdown */}
                <div className="relative" data-stage-dropdown>
                  <button
                    onClick={() => setShowStageDropdown(!showStageDropdown)}
                    className={cn(
                      "flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium text-white",
                      currentStage.color
                    )}
                  >
                    <span>{currentStage.label}</span>
                    <ChevronRight className={cn("w-3 h-3 transition-transform", showStageDropdown && "rotate-90")} />
                  </button>
                  {showStageDropdown && (
                    <div className="absolute z-10 top-full left-0 mt-1 bg-card border border-border rounded-lg shadow-lg overflow-hidden min-w-32">
                      {PIPELINE_STAGES.map((stage) => (
                        <button
                          key={stage.value}
                          onClick={() => handleStageChange(stage.value)}
                          className={cn(
                            "w-full flex items-center gap-2 px-3 py-2 text-sm hover:bg-secondary/50 transition-colors text-left",
                            lead.stage === stage.value && "bg-secondary"
                          )}
                        >
                          <div className={cn("w-2 h-2 rounded-full", stage.color)} />
                          <span>{stage.label}</span>
                          {lead.stage === stage.value && <Check className="w-3 h-3 ml-auto text-green-500" />}
                        </button>
                      ))}
                    </div>
                  )}
                </div>

                {/* ICP Score */}
                {lead.icp_score !== undefined && (
                  <div className={cn(
                    "flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium",
                    getScoreColor(lead.icp_score)
                  )}>
                    <Star className="w-3 h-3" />
                    <span>{lead.icp_score}</span>
                  </div>
                )}

                {/* ICP Name badge */}
                {lead.icp_name && (
                  <span className="px-2 py-0.5 bg-primary/10 text-primary rounded-full text-xs font-medium">
                    {lead.icp_name}
                  </span>
                )}
              </div>
            </div>

            {/* Tabs */}
            <div className="flex border-b border-border">
              {(['details', 'activity', 'notes', 'artifacts'] as const).map((tab) => (
                <button
                  key={tab}
                  onClick={() => setActiveTab(tab)}
                  className={cn(
                    "flex-1 px-4 py-2.5 text-sm font-medium transition-colors",
                    activeTab === tab
                      ? "text-primary border-b-2 border-primary"
                      : "text-muted-foreground hover:text-foreground"
                  )}
                >
                  {tab.charAt(0).toUpperCase() + tab.slice(1)}
                </button>
              ))}
            </div>

            {/* Tab Content */}
            <div className="flex-1 overflow-y-auto">
              {activeTab === 'details' && (
                <div className="p-4 space-y-4">
                  {/* Contact Info */}
                  <div className="space-y-3">
                    <h4 className="text-sm font-semibold text-muted-foreground uppercase tracking-wide">Contact</h4>

                    {editMode ? (
                      <div className="space-y-2">
                        <div className="flex items-center gap-2">
                          <Mail className="w-4 h-4 text-muted-foreground" />
                          <input
                            type="email"
                            value={editForm.email}
                            onChange={(e) => setEditForm({ ...editForm, email: e.target.value })}
                            placeholder="Email"
                            className="flex-1 px-3 py-1.5 bg-secondary rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                          />
                        </div>
                        <div className="flex items-center gap-2">
                          <Phone className="w-4 h-4 text-muted-foreground" />
                          <input
                            type="tel"
                            value={editForm.phone}
                            onChange={(e) => setEditForm({ ...editForm, phone: e.target.value })}
                            placeholder="Phone"
                            className="flex-1 px-3 py-1.5 bg-secondary rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                          />
                        </div>
                        <div className="flex items-center gap-2">
                          <Linkedin className="w-4 h-4 text-muted-foreground" />
                          <input
                            type="url"
                            value={editForm.linkedin_url}
                            onChange={(e) => setEditForm({ ...editForm, linkedin_url: e.target.value })}
                            placeholder="LinkedIn URL"
                            className="flex-1 px-3 py-1.5 bg-secondary rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                          />
                        </div>
                        <div className="flex items-center gap-2">
                          <Twitter className="w-4 h-4 text-muted-foreground" />
                          <input
                            type="text"
                            value={editForm.twitter_handle}
                            onChange={(e) => setEditForm({ ...editForm, twitter_handle: e.target.value })}
                            placeholder="Twitter handle"
                            className="flex-1 px-3 py-1.5 bg-secondary rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                          />
                        </div>
                        <div className="flex items-center gap-2">
                          <Globe className="w-4 h-4 text-muted-foreground" />
                          <input
                            type="url"
                            value={editForm.company_url}
                            onChange={(e) => setEditForm({ ...editForm, company_url: e.target.value })}
                            placeholder="Company website"
                            className="flex-1 px-3 py-1.5 bg-secondary rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                          />
                        </div>
                      </div>
                    ) : (
                      <div className="space-y-2">
                        {lead.email && (
                          <a
                            href={`mailto:${lead.email}`}
                            className="flex items-center gap-2 text-sm hover:text-primary transition-colors"
                          >
                            <Mail className="w-4 h-4 text-muted-foreground" />
                            <span>{lead.email}</span>
                          </a>
                        )}
                        {lead.phone && (
                          <a
                            href={`tel:${lead.phone}`}
                            className="flex items-center gap-2 text-sm hover:text-primary transition-colors"
                          >
                            <Phone className="w-4 h-4 text-muted-foreground" />
                            <span>{lead.phone}</span>
                          </a>
                        )}
                        {lead.linkedin_url && (
                          <a
                            href={lead.linkedin_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="flex items-center gap-2 text-sm text-blue-600 hover:text-blue-700 transition-colors"
                          >
                            <Linkedin className="w-4 h-4" />
                            <span>LinkedIn Profile</span>
                            <ExternalLink className="w-3 h-3" />
                          </a>
                        )}
                        {lead.twitter_handle && (
                          <a
                            href={`https://twitter.com/${lead.twitter_handle}`}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="flex items-center gap-2 text-sm text-sky-500 hover:text-sky-600 transition-colors"
                          >
                            <Twitter className="w-4 h-4" />
                            <span>@{lead.twitter_handle}</span>
                            <ExternalLink className="w-3 h-3" />
                          </a>
                        )}
                        {!lead.email && !lead.phone && !lead.linkedin_url && !lead.twitter_handle && (
                          <p className="text-sm text-muted-foreground">No contact info available</p>
                        )}
                      </div>
                    )}
                  </div>

                  {/* Deal Value */}
                  <div className="space-y-2">
                    <h4 className="text-sm font-semibold text-muted-foreground uppercase tracking-wide">Deal Value</h4>
                    {editMode ? (
                      <input
                        type="number"
                        value={editForm.deal_value}
                        onChange={(e) => setEditForm({ ...editForm, deal_value: e.target.value })}
                        placeholder="Deal value ($)"
                        className="w-full px-3 py-2 bg-secondary rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                      />
                    ) : (
                      <p className="text-lg font-semibold">
                        {lead.deal_value ? `$${lead.deal_value.toLocaleString()}` : '-'}
                      </p>
                    )}
                  </div>

                  {/* Enrichment Data */}
                  {enrichmentEntries.length > 0 && (
                    <div className="space-y-2">
                      <h4 className="text-sm font-semibold text-muted-foreground uppercase tracking-wide">
                        Enriched Data
                      </h4>
                      <div className="p-3 bg-secondary/50 rounded-lg text-sm space-y-2">
                        {enrichmentEntries.map(([key, value]) => (
                          <div key={key} className="rounded-md border border-border/50 bg-background/60 p-2">
                            <div className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                              {key}
                            </div>
                            <pre className="mt-1 whitespace-pre-wrap break-words font-sans text-sm text-foreground">
                              {formatEnrichmentValue(value)}
                            </pre>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Source Signal - Shows the original signal this lead came from */}
                  {shouldShowSourceSignal && (
                    <div className="space-y-2">
                      <h4 className="text-sm font-semibold text-muted-foreground uppercase tracking-wide">
                        Source Signal
                      </h4>
                      {loadingSourceSignal ? (
                        <div className="p-3 bg-card border border-border rounded-lg flex items-center gap-2 text-sm text-muted-foreground">
                          <RefreshCw className="w-4 h-4 animate-spin" />
                          Loading signal...
                        </div>
                      ) : sourceSignalPreview ? (
                        <div className="p-3 bg-card border border-border rounded-lg space-y-2">
                          {/* Platform & Author */}
                          <div className="flex items-center gap-2">
                            <span className="px-2 py-0.5 bg-primary/10 text-primary rounded text-xs font-medium capitalize">
                              {sourceSignalPreview.platform}
                            </span>
                            {sourceSignalPreview.author && (
                              <span className="text-sm text-muted-foreground">
                                by {sourceSignalPreview.author}
                              </span>
                            )}
                          </div>

                          {/* Title */}
                          {sourceSignalPreview.title && (
                            <p className="text-sm font-medium line-clamp-2">{sourceSignalPreview.title}</p>
                          )}

                          {/* Content snippet */}
                          {sourceSignalPreview.content && (
                            <p className="text-xs text-muted-foreground line-clamp-3">
                              {sourceSignalPreview.content}
                            </p>
                          )}

                          {/* Author profile info if available */}
                          {(sourceSignalPreview.authorTitle || sourceSignalPreview.authorCompany) && (
                            <div className="flex flex-wrap gap-2 text-xs">
                              {sourceSignalPreview.authorTitle && (
                                <span className="px-2 py-0.5 bg-blue-500/10 text-blue-600 dark:text-blue-400 rounded">
                                  {sourceSignalPreview.authorTitle}
                                </span>
                              )}
                              {sourceSignalPreview.authorCompany && (
                                <span className="px-2 py-0.5 bg-purple-500/10 text-purple-600 dark:text-purple-400 rounded">
                                  {sourceSignalPreview.authorCompany}
                                </span>
                              )}
                            </div>
                          )}

                          {/* Pain points if captured */}
                          {sourceSignalPreview.painPoints && sourceSignalPreview.painPoints.length > 0 && (
                            <div className="flex flex-wrap gap-1">
                              {sourceSignalPreview.painPoints.slice(0, 3).map((point, i) => (
                                <span key={i} className="px-1.5 py-0.5 bg-amber-500/10 text-amber-600 dark:text-amber-400 rounded text-xs">
                                  {point}
                                </span>
                              ))}
                            </div>
                          )}

                          {/* Link to source */}
                          {sourceSignalPreview.sourceUrl && (
                            <a
                              href={sourceSignalPreview.sourceUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="flex items-center gap-1 text-xs text-primary hover:underline"
                            >
                              <ExternalLink className="w-3 h-3" />
                              View original post
                            </a>
                          )}

                          {sourceSignalPreview.authorProfileUrl && (
                            <a
                              href={sourceSignalPreview.authorProfileUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="flex items-center gap-1 text-xs text-primary hover:underline"
                            >
                              <ExternalLink className="w-3 h-3" />
                              View author profile
                            </a>
                          )}
                        </div>
                      ) : (
                        <p className="text-sm text-muted-foreground">Signal not found</p>
                      )}
                    </div>
                  )}

                  {/* Assignees */}
                  <div className="space-y-2">
                    <div className="flex items-center justify-between">
                      <h4 className="text-sm font-semibold text-muted-foreground uppercase tracking-wide">Assigned To</h4>
                      <button
                        onClick={() => setShowAssignModal(true)}
                        className="flex items-center gap-1 text-sm text-primary hover:text-primary/80"
                      >
                        <UserPlus className="w-3.5 h-3.5" />
                        Assign
                      </button>
                    </div>

                    {/* Assign Modal */}
                    {showAssignModal && (
                      <div className="p-3 bg-secondary/50 rounded-lg space-y-2">
                        <input
                          type="email"
                          value={assignEmail}
                          onChange={(e) => setAssignEmail(e.target.value)}
                          placeholder="Enter email to assign..."
                          className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                          onKeyDown={(e) => e.key === 'Enter' && handleAssign()}
                          autoFocus
                        />
                        <div className="flex gap-2">
                          <button
                            onClick={handleAssign}
                            className="flex-1 px-3 py-1.5 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90"
                          >
                            Assign
                          </button>
                          <button
                            onClick={() => { setShowAssignModal(false); setAssignEmail(''); }}
                            className="px-3 py-1.5 bg-secondary text-muted-foreground rounded-lg text-sm hover:bg-secondary/80"
                          >
                            Cancel
                          </button>
                        </div>
                      </div>
                    )}

                    {/* Display assignees from assigned_to array or assignees object */}
                    {(lead.assigned_to && lead.assigned_to.length > 0) || (lead.assignees && lead.assignees.length > 0) ? (
                      <div className="flex flex-wrap gap-2">
                        {/* Show from assigned_to (emails) */}
                        {lead.assigned_to?.map((email) => (
                          <div
                            key={email}
                            className="group flex items-center gap-2 px-2 py-1 bg-secondary rounded-full text-sm"
                          >
                            <div className="w-6 h-6 rounded-full bg-primary/20 flex items-center justify-center text-xs font-medium">
                              {email.charAt(0).toUpperCase()}
                            </div>
                            <span className="max-w-32 truncate">{email}</span>
                            <button
                              onClick={() => handleUnassign(email)}
                              className="opacity-0 group-hover:opacity-100 hover:text-red-500 transition-all"
                            >
                              <X className="w-3 h-3" />
                            </button>
                          </div>
                        ))}
                        {/* Show from assignees (rich objects) if assigned_to is empty */}
                        {(!lead.assigned_to || lead.assigned_to.length === 0) && lead.assignees?.map((assignee) => (
                          <div
                            key={assignee.id}
                            className="group flex items-center gap-2 px-2 py-1 bg-secondary rounded-full text-sm"
                          >
                            <div className="w-6 h-6 rounded-full bg-primary/20 flex items-center justify-center text-xs font-medium">
                              {assignee.avatar ? (
                                <img src={assignee.avatar} alt={assignee.name} className="w-full h-full rounded-full object-cover" />
                              ) : (
                                assignee.name.charAt(0).toUpperCase()
                              )}
                            </div>
                            <span>{assignee.name}</span>
                            <button
                              onClick={() => handleUnassign(assignee.email || assignee.id)}
                              className="opacity-0 group-hover:opacity-100 hover:text-red-500 transition-all"
                            >
                              <X className="w-3 h-3" />
                            </button>
                          </div>
                        ))}
                      </div>
                    ) : (
                      <p className="text-sm text-muted-foreground">Not assigned</p>
                    )}
                  </div>

                  {/* Quick Actions */}
                  <div className="space-y-2 pt-4 border-t border-border">
                    <h4 className="text-sm font-semibold text-muted-foreground uppercase tracking-wide">Actions</h4>
                    <div className="flex flex-wrap gap-2">
                      <button
                        onClick={handleEnrich}
                        className="flex items-center gap-1.5 px-3 py-1.5 bg-secondary hover:bg-secondary/80 rounded-lg text-sm transition-colors"
                      >
                        <Sparkles className="w-4 h-4" />
                        Enrich
                      </button>
                      <button
                        onClick={handleUnqualify}
                        className="flex items-center gap-1.5 px-3 py-1.5 text-amber-600 hover:bg-amber-100 dark:hover:bg-amber-900/30 rounded-lg text-sm transition-colors"
                      >
                        <ArrowLeftCircle className="w-4 h-4" />
                        Unqualify
                      </button>
                    </div>
                  </div>

                  {/* Timestamps */}
                  <div className="space-y-1 pt-4 border-t border-border text-xs text-muted-foreground">
                    <div className="flex items-center gap-2">
                      <Clock className="w-3 h-3" />
                      <span>Created {new Date(lead.created_at).toLocaleDateString()}</span>
                    </div>
                    {lead.last_activity_at && (
                      <div className="flex items-center gap-2">
                        <Clock className="w-3 h-3" />
                        <span>Last activity {new Date(lead.last_activity_at).toLocaleDateString()}</span>
                      </div>
                    )}
                  </div>
                </div>
              )}

              {activeTab === 'activity' && (
                <div className="p-4">
                  {activityItems.length > 0 ? (
                    <div className="space-y-4">
                      {activityItems.map((activity, index) => {
                        const lines = formatActivityLines(activity);
                        const actor = String(activity.by || activity.user_id || '').trim();
                        return (
                        <div key={index} className="flex gap-3">
                          <div className="w-8 h-8 rounded-full bg-secondary flex items-center justify-center flex-shrink-0">
                            <Clock className="w-4 h-4 text-muted-foreground" />
                          </div>
                          <div className="flex-1">
                            <p className="text-sm font-medium">{formatActivityActionLabel(activity.action)}</p>
                            <p className="text-xs text-muted-foreground">{formatActivityTimestamp(activity.timestamp)}</p>
                            {actor ? (
                              <p className="text-xs text-muted-foreground mt-1">By {actor}</p>
                            ) : null}
                            {lines.map((line, lineIndex) => (
                              <p key={`${index}-line-${lineIndex}`} className="text-sm text-muted-foreground mt-1">
                                {line}
                              </p>
                            ))}
                          </div>
                        </div>
                        );
                      })}
                    </div>
                  ) : (
                    <div className="text-center py-8 text-muted-foreground">
                      <Clock className="w-8 h-8 mx-auto mb-2 opacity-50" />
                      <p className="text-sm">No activity recorded yet</p>
                    </div>
                  )}
                </div>
              )}

              {activeTab === 'notes' && (
                <div className="p-4 space-y-4">
                  {/* Notes with markdown rendering */}
                  <div className="space-y-2">
                    <div className="flex items-center justify-between">
                      <h4 className="text-sm font-semibold text-muted-foreground uppercase tracking-wide">Notes</h4>
                      <div className="flex items-center gap-2">
                        <button
                          onClick={() => setNotesEditMode(!notesEditMode)}
                          className={cn(
                            "flex items-center gap-1 px-2 py-1 rounded-md text-xs font-medium transition-colors",
                            notesEditMode
                              ? "bg-primary/10 text-primary"
                              : "text-muted-foreground hover:text-foreground hover:bg-secondary"
                          )}
                        >
                          {notesEditMode ? <Eye className="w-3 h-3" /> : <Edit2 className="w-3 h-3" />}
                          {notesEditMode ? 'Preview' : 'Edit'}
                        </button>
                        {notesEditMode && (
                          <button
                            onClick={handleSaveNotes}
                            disabled={savingNotes || editForm.notes === lead.notes}
                            className={cn(
                              "flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-medium transition-colors",
                              editForm.notes !== lead.notes
                                ? "bg-primary text-primary-foreground hover:bg-primary/90"
                                : "bg-secondary text-muted-foreground cursor-not-allowed"
                            )}
                          >
                            {savingNotes ? (
                              <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                            ) : (
                              <Save className="w-3.5 h-3.5" />
                            )}
                            {savingNotes ? 'Saving...' : 'Save'}
                          </button>
                        )}
                      </div>
                    </div>
                    {notesEditMode ? (
                      <textarea
                        value={editForm.notes}
                        onChange={(e) => setEditForm(prev => ({ ...prev, notes: e.target.value }))}
                        placeholder="Add notes about this lead... supports **markdown** formatting."
                        rows={12}
                        className="w-full px-3 py-2 bg-secondary rounded-lg text-sm font-mono focus:outline-none focus:ring-2 focus:ring-primary/50 resize-none"
                      />
                    ) : editForm.notes?.trim() ? (
                      <div
                        className="px-3 py-2 bg-secondary/50 rounded-lg text-sm prose prose-sm prose-neutral max-w-none break-words cursor-pointer
                          prose-headings:mb-2 prose-headings:mt-4 prose-headings:font-semibold
                          prose-p:my-2 prose-p:leading-relaxed
                          prose-ul:my-2 prose-ol:my-2 prose-li:my-0.5
                          prose-a:text-primary prose-a:no-underline hover:prose-a:underline
                          prose-strong:font-semibold
                          prose-code:rounded prose-code:bg-secondary prose-code:px-1 prose-code:py-0.5 prose-code:text-xs"
                        onClick={() => setNotesEditMode(true)}
                      >
                        <ReactMarkdown remarkPlugins={[remarkGfm]}>{editForm.notes}</ReactMarkdown>
                      </div>
                    ) : (
                      <button
                        onClick={() => setNotesEditMode(true)}
                        className="w-full px-3 py-6 bg-secondary/50 rounded-lg text-sm text-muted-foreground hover:bg-secondary transition-colors text-center"
                      >
                        Click to add notes...
                      </button>
                    )}
                  </div>

                  {/* Tags Section */}
                  <div className="space-y-2 pt-4 border-t border-border">
                    <div className="flex items-center justify-between">
                      <h4 className="text-sm font-semibold text-muted-foreground uppercase tracking-wide">Tags</h4>
                      <button
                        onClick={() => setShowTagInput(!showTagInput)}
                        className="flex items-center gap-1 text-sm text-primary hover:text-primary/80"
                      >
                        <Plus className="w-3.5 h-3.5" />
                        Add Tag
                      </button>
                    </div>

                    {showTagInput && (
                      <div className="flex gap-2">
                        <input
                          type="text"
                          value={newTag}
                          onChange={(e) => setNewTag(e.target.value)}
                          placeholder="Enter tag..."
                          className="flex-1 px-3 py-1.5 bg-secondary rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                          onKeyDown={(e) => e.key === 'Enter' && handleAddTag()}
                          autoFocus
                        />
                        <button
                          onClick={handleAddTag}
                          className="px-3 py-1.5 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90"
                        >
                          Add
                        </button>
                        <button
                          onClick={() => { setShowTagInput(false); setNewTag(''); }}
                          className="px-3 py-1.5 bg-secondary text-muted-foreground rounded-lg text-sm hover:bg-secondary/80"
                        >
                          Cancel
                        </button>
                      </div>
                    )}

                    <div className="flex flex-wrap gap-2">
                      {editForm.tags.length > 0 ? (
                        editForm.tags.map((tag) => (
                          <span
                            key={tag}
                            className="group flex items-center gap-1.5 px-2.5 py-1 bg-secondary rounded-full text-sm"
                          >
                            <Tag className="w-3 h-3 text-muted-foreground" />
                            <span>{tag}</span>
                            <button
                              onClick={() => handleRemoveTag(tag)}
                              className="opacity-0 group-hover:opacity-100 hover:text-red-500 transition-all"
                            >
                              <X className="w-3 h-3" />
                            </button>
                          </span>
                        ))
                      ) : (
                        <p className="text-sm text-muted-foreground">No tags yet</p>
                      )}
                    </div>
                  </div>
                </div>
              )}

              {activeTab === 'artifacts' && (
                <div className="p-4 space-y-4">
                  {/* Header with Generate button */}
                  <div className="flex items-center justify-between">
                    <h4 className="text-sm font-semibold text-muted-foreground uppercase tracking-wide">
                      Artifacts ({artifacts.length})
                    </h4>
                    <button
                      onClick={() => setShowGenerateModal(true)}
                      disabled={!lead?.id || !lead?.name}
                      className="flex items-center gap-1.5 px-3 py-1.5 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                    >
                      <Sparkles className="w-4 h-4" />
                      Generate
                    </button>
                  </div>

                  {/* Artifact Detail View */}
                  {selectedArtifact ? (
                    <div className="space-y-3">
                      {/* Back button */}
                      <button
                        onClick={() => {
                          setSelectedArtifact(null);
                          setIsEditingArtifact(false);
                        }}
                        className="flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground transition-colors"
                      >
                        <ArrowLeftCircle className="w-4 h-4" />
                        Back to list
                      </button>

                      {/* Artifact header */}
                      <div className="flex items-start justify-between">
                        <div>
                          <h5 className="font-semibold">{selectedArtifact.name}</h5>
                          <p className="text-sm text-muted-foreground">
                            {getArtifactTypeLabel(selectedArtifact.artifact_type)}
                          </p>
                        </div>
                        <div className="flex items-center gap-2">
                          {/* Edit button */}
                          {!isEditingArtifact && (
                            <button
                              onClick={() => setIsEditingArtifact(true)}
                              className="p-1.5 hover:bg-secondary rounded-lg transition-colors"
                              title="Edit artifact"
                            >
                              <Edit2 className="w-4 h-4" />
                            </button>
                          )}
                          {/* Status dropdown */}
                          <div className="relative" data-status-dropdown>
                            <button
                              onClick={() => setShowStatusDropdown(
                                showStatusDropdown === selectedArtifact.id ? null : selectedArtifact.id
                              )}
                              className={cn(
                                "flex items-center gap-1.5 px-2 py-1 rounded-full text-xs font-medium text-white",
                                getStatusConfig(selectedArtifact.status).color
                              )}
                            >
                              {getStatusConfig(selectedArtifact.status).icon}
                              <span>{getStatusConfig(selectedArtifact.status).label}</span>
                              <ChevronDown className="w-3 h-3" />
                            </button>
                            {showStatusDropdown === selectedArtifact.id && (
                              <div className="absolute z-10 top-full right-0 mt-1 bg-card border border-border rounded-lg shadow-lg overflow-hidden min-w-32">
                                {ARTIFACT_STATUS_CONFIG.map((status) => (
                                  <button
                                    key={status.value}
                                    onClick={() => handleUpdateArtifactStatus(selectedArtifact.id, status.value)}
                                    className={cn(
                                      "w-full flex items-center gap-2 px-3 py-2 text-sm hover:bg-secondary/50 transition-colors text-left",
                                      selectedArtifact.status === status.value && "bg-secondary"
                                    )}
                                  >
                                    <div className={cn("w-2 h-2 rounded-full", status.color)} />
                                    <span>{status.label}</span>
                                    {selectedArtifact.status === status.value && (
                                      <Check className="w-3 h-3 ml-auto text-green-500" />
                                    )}
                                  </button>
                                ))}
                              </div>
                            )}
                          </div>
                        </div>
                      </div>

                      {/* Content - using ArtifactContentEditor */}
                      <div className="max-h-[400px] overflow-y-auto">
                        <ArtifactContentEditor
                          content={selectedArtifact.content}
                          artifactType={selectedArtifact.artifact_type}
                          isEditing={isEditingArtifact}
                          onSave={(content) => handleUpdateArtifactContent(selectedArtifact.id, content)}
                          onCancel={() => setIsEditingArtifact(false)}
                        />
                      </div>

                      {/* Actions - only show when not editing */}
                      {!isEditingArtifact && (
                        <div className="flex gap-2">
                          <button
                            onClick={() => handleCopyArtifact(selectedArtifact)}
                            className="flex items-center gap-1.5 px-3 py-1.5 bg-secondary hover:bg-secondary/80 rounded-lg text-sm transition-colors"
                          >
                            <Copy className="w-4 h-4" />
                            Copy
                          </button>
                          <button
                            onClick={() => handleDeleteArtifact(selectedArtifact.id)}
                            className="flex items-center gap-1.5 px-3 py-1.5 text-red-500 hover:bg-red-100 dark:hover:bg-red-900/30 rounded-lg text-sm transition-colors"
                          >
                            <Trash2 className="w-4 h-4" />
                            Delete
                          </button>
                        </div>
                      )}

                      {/* Metadata */}
                      <div className="text-xs text-muted-foreground pt-2 border-t border-border">
                        Created {new Date(selectedArtifact.created_at).toLocaleString()}
                        {selectedArtifact.published_at && (
                          <span> | Published {new Date(selectedArtifact.published_at).toLocaleString()}</span>
                        )}
                      </div>
                    </div>
                  ) : loadingArtifacts ? (
                    <div className="flex items-center justify-center py-8">
                      <RefreshCw className="w-6 h-6 animate-spin text-muted-foreground" />
                    </div>
                  ) : artifacts.length === 0 ? (
                    <div className="text-center py-8 text-muted-foreground">
                      <FileText className="w-8 h-8 mx-auto mb-2 opacity-50" />
                      <p className="text-sm">No artifacts generated yet</p>
                      <p className="text-xs mt-1">Generate personalized outreach content for this lead</p>
                    </div>
                  ) : (
                    /* Artifact List */
                    <div className="space-y-2">
                      {artifacts.map((artifact) => {
                        const statusConfig = getStatusConfig(artifact.status);
                        const preview = getContentPreview(artifact.content, artifact.artifact_type);
                        return (
                          <div
                            key={artifact.id}
                            onClick={() => setSelectedArtifact(artifact)}
                            className="p-3 bg-card border border-border hover:bg-secondary/60 rounded-lg cursor-pointer transition-colors group"
                          >
                            <div className="flex items-start justify-between">
                              <div className="flex-1 min-w-0">
                                <div className="flex items-center gap-2">
                                  <span className="font-medium truncate">{artifact.name}</span>
                                  <span className={cn(
                                    "flex items-center gap-1 px-1.5 py-0.5 rounded text-xs text-white",
                                    statusConfig.color
                                  )}>
                                    {statusConfig.icon}
                                  </span>
                                </div>
                                <p className="text-xs text-muted-foreground mt-0.5">
                                  {getArtifactTypeLabel(artifact.artifact_type)} | {new Date(artifact.created_at).toLocaleDateString()}
                                </p>
                                {preview && (
                                  <p className="text-xs text-muted-foreground mt-1 truncate">
                                    {preview}
                                  </p>
                                )}
                              </div>
                              <div className="flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
                                <button
                                  onClick={(e) => { e.stopPropagation(); handleCopyArtifact(artifact); }}
                                  className="p-1 hover:bg-secondary rounded"
                                  title="Copy"
                                >
                                  <Copy className="w-3.5 h-3.5" />
                                </button>
                                <button
                                  onClick={(e) => { e.stopPropagation(); handleDeleteArtifact(artifact.id); }}
                                  className="p-1 hover:bg-red-100 dark:hover:bg-red-900/30 text-red-500 rounded"
                                  title="Delete"
                                >
                                  <Trash2 className="w-3.5 h-3.5" />
                                </button>
                              </div>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        ) : (
          <div className="flex items-center justify-center h-full text-muted-foreground">
            <p>Select a lead to view details</p>
          </div>
        )}
      </div>

      {/* Generate Artifact Modal */}
      {showGenerateModal && lead && lead.id && lead.name && (
        <>
          <div
            className="fixed inset-0 bg-transparent z-50"
            onClick={() => setShowGenerateModal(false)}
          />
          <div className="fixed top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-full max-w-md bg-card border border-border rounded-xl shadow-2xl z-50 p-6">
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-lg font-semibold">Generate Artifact</h3>
              <button
                onClick={() => setShowGenerateModal(false)}
                className="p-1 hover:bg-secondary rounded-lg transition-colors"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="space-y-4">
              {/* Lead context */}
              <div className="p-3 bg-secondary/50 rounded-lg">
                <p className="text-xs text-muted-foreground uppercase tracking-wide mb-1">Generating for</p>
                <p className="font-medium">{lead.name}</p>
                {lead.company_name && (
                  <p className="text-sm text-muted-foreground">{lead.title} at {lead.company_name}</p>
                )}
              </div>

              {/* Include notes toggle */}
              {lead.notes?.trim() && (
                <label className="flex items-center gap-2.5 p-3 bg-secondary/50 rounded-lg cursor-pointer">
                  <input
                    type="checkbox"
                    checked={generateForm.includeNotes}
                    onChange={(e) => setGenerateForm({ ...generateForm, includeNotes: e.target.checked })}
                    className="rounded border-border text-primary focus:ring-primary/50"
                  />
                  <div className="flex-1 min-w-0">
                    <span className="text-sm font-medium">Include notes as context</span>
                    <p className="text-xs text-muted-foreground truncate">{lead.notes.slice(0, 80)}{lead.notes.length > 80 ? '...' : ''}</p>
                  </div>
                </label>
              )}

              {/* Artifact type */}
              <div>
                <label className="block text-sm font-medium mb-2">Artifact Type</label>
                <select
                  value={generateForm.artifact_type}
                  onChange={(e) => setGenerateForm({ ...generateForm, artifact_type: e.target.value as ArtifactType })}
                  className="w-full px-3 py-2 bg-secondary rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                >
                  {ARTIFACT_TYPES.map((type) => (
                    <option key={type.value} value={type.value}>
                      {type.label} - {type.description}
                    </option>
                  ))}
                </select>
              </div>

              {/* Tone */}
              <div>
                <label className="block text-sm font-medium mb-2">Tone</label>
                <div className="flex gap-2">
                  {(['professional', 'formal', 'friendly', 'casual'] as const).map((tone) => (
                    <button
                      key={tone}
                      onClick={() => setGenerateForm({ ...generateForm, tone })}
                      className={cn(
                        "flex-1 px-3 py-2 rounded-lg text-sm capitalize transition-colors",
                        generateForm.tone === tone
                          ? "bg-primary text-primary-foreground"
                          : "bg-secondary hover:bg-secondary/80"
                      )}
                    >
                      {tone}
                    </button>
                  ))}
                </div>
              </div>

              {/* Length */}
              <div>
                <label className="block text-sm font-medium mb-2">Length</label>
                <div className="flex gap-2">
                  {(['short', 'medium', 'long'] as const).map((length) => (
                    <button
                      key={length}
                      onClick={() => setGenerateForm({ ...generateForm, length })}
                      className={cn(
                        "flex-1 px-3 py-2 rounded-lg text-sm capitalize transition-colors",
                        generateForm.length === length
                          ? "bg-primary text-primary-foreground"
                          : "bg-secondary hover:bg-secondary/80"
                      )}
                    >
                      {length}
                    </button>
                  ))}
                </div>
              </div>

              {/* Additional context */}
              <div>
                <label className="block text-sm font-medium mb-2">Additional Context (optional)</label>
                <textarea
                  value={generateForm.context}
                  onChange={(e) => setGenerateForm({ ...generateForm, context: e.target.value })}
                  placeholder="Add any specific details or instructions..."
                  rows={3}
                  className="w-full px-3 py-2 bg-secondary rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50 resize-none"
                />
              </div>

              {/* Generate button */}
              <button
                onClick={handleGenerateArtifact}
                disabled={generatingArtifact}
                className="w-full flex items-center justify-center gap-2 px-4 py-2.5 bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 transition-colors disabled:opacity-50"
              >
                {generatingArtifact ? (
                  <>
                    <RefreshCw className="w-4 h-4 animate-spin" />
                    Generating...
                  </>
                ) : (
                  <>
                    <Sparkles className="w-4 h-4" />
                    Generate Artifact
                  </>
                )}
              </button>
            </div>
          </div>
        </>
      )}
    </>
  );
}
