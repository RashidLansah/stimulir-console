/**
 * AttachmentSelector Component
 * Allows searching and selecting leads, signals, and playbooks to attach to chat
 */

import React, { useState, useEffect, useRef } from 'react';
import { cn } from '@/lib/utils';
import {
  X,
  Search,
  Users,
  Target,
  BookOpen,
  Building2,
  Linkedin,
  Mail,
  FileText,
  Loader2,
  ChevronRight,
  Zap,
  MessageSquare,
  Clock,
} from 'lucide-react';
import { leadsApi, signalsApi, playbooksApi, artifactsApi } from '@/lib/api/growth';
import type { GrowthLead, DemandSignal, GrowthPlaybook, GrowthArtifact } from '@/lib/types/growth';
import type { ChatAttachment, AttachmentType } from '@/lib/types/agent-chat';

interface AttachmentSelectorProps {
  type: 'lead' | 'signal' | 'playbook' | 'artifact';
  isOpen: boolean;
  onClose: () => void;
  onSelect: (attachment: ChatAttachment) => void;
}

export function AttachmentSelector({
  type,
  isOpen,
  onClose,
  onSelect,
}: AttachmentSelectorProps) {
  const [searchQuery, setSearchQuery] = useState('');
  const [loading, setLoading] = useState(false);
  const [leads, setLeads] = useState<GrowthLead[]>([]);
  const [signals, setSignals] = useState<DemandSignal[]>([]);
  const [playbooks, setPlaybooks] = useState<GrowthPlaybook[]>([]);
  const [artifacts, setArtifacts] = useState<GrowthArtifact[]>([]);
  const searchInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (isOpen) {
      fetchData();
      // Focus search input when opened
      setTimeout(() => searchInputRef.current?.focus(), 100);
    }
  }, [isOpen, type]);

  const fetchData = async () => {
    setLoading(true);
    try {
      if (type === 'lead') {
        const data = await leadsApi.list({ limit: 50 });
        setLeads(data || []);
      } else if (type === 'signal') {
        const data = await signalsApi.list({ limit: 50 });
        setSignals(data || []);
      } else if (type === 'playbook') {
        const data = await playbooksApi.list();
        setPlaybooks((data || []).filter(p => p.status !== 'archived'));
      } else if (type === 'artifact') {
        const data = await artifactsApi.list({ limit: 50 });
        setArtifacts(data || []);
      }
    } catch (err) {
      console.error(`Failed to fetch ${type}s:`, err);
    } finally {
      setLoading(false);
    }
  };

  const handleSelectLead = (lead: GrowthLead) => {
    const attachment: ChatAttachment = {
      id: lead.id,
      type: 'lead',
      name: lead.name,
      content: JSON.stringify({
        name: lead.name,
        title: lead.title,
        company: lead.company_name,
        email: lead.email,
        linkedin_url: lead.linkedin_url,
        stage: lead.stage,
        icp_name: lead.icp_name,
        icp_score: lead.icp_score,
        notes: lead.notes,
      }),
      metadata: {
        company: lead.company_name,
        title: lead.title,
        stage: lead.stage,
      },
    };
    onSelect(attachment);
    onClose();
  };

  const handleSelectSignal = (signal: DemandSignal) => {
    const attachment: ChatAttachment = {
      id: signal.id,
      type: 'signal',
      name: signal.title || signal.author || 'Signal',
      url: signal.source_url,
      content: JSON.stringify({
        title: signal.title,
        content: signal.content,
        source: signal.source,
        author: signal.author,
        author_profile_url: signal.author_profile_url,
        urgency_score: signal.urgency_score,
        sentiment: signal.sentiment,
        pain_points: signal.pain_points,
        buying_triggers: signal.buying_triggers,
      }),
      metadata: {
        source: signal.source,
        author: signal.author,
        score: signal.score,
      },
    };
    onSelect(attachment);
    onClose();
  };

  const handleSelectPlaybook = (playbook: GrowthPlaybook) => {
    const attachment: ChatAttachment = {
      id: playbook.id,
      type: 'playbook',
      name: playbook.name,
      content: JSON.stringify({
        name: playbook.name,
        description: playbook.description,
        stages: playbook.stages,
        icp_name: playbook.icp_name,
        value_props: playbook.value_props,
        objection_handlers: playbook.objection_handlers,
        discovery_questions: playbook.discovery_questions,
      }),
      metadata: {
        stages: playbook.stages?.length || 0,
        icp: playbook.icp_name,
      },
    };
    onSelect(attachment);
    onClose();
  };

  const handleSelectArtifact = (artifact: GrowthArtifact) => {
    // Extract the actual content, handling nested structure
    let artifactContent = artifact.content;
    if (typeof artifactContent === 'object' && artifactContent !== null) {
      // If it has a nested 'content' field (from LLM generation), use that
      if ('content' in artifactContent && typeof artifactContent.content === 'object') {
        artifactContent = artifactContent.content;
      }
      // Remove metadata fields
      const { model, generated_by, artifact_type, ...cleanContent } = artifactContent as any;
      artifactContent = cleanContent;
    }

    const attachment: ChatAttachment = {
      id: artifact.id,
      type: 'artifact',
      name: artifact.name,
      content: JSON.stringify({
        name: artifact.name,
        artifact_type: artifact.artifact_type,
        lead_name: artifact.lead_name,
        icp_name: artifact.icp_name,
        playbook_name: artifact.playbook_name,
        content: artifactContent,
        status: artifact.status,
      }),
      metadata: {
        artifact_type: artifact.artifact_type,
        lead: artifact.lead_name,
        status: artifact.status,
      },
    };
    onSelect(attachment);
    onClose();
  };

  // Filter items based on search
  const filteredLeads = leads.filter(lead =>
    !searchQuery ||
    lead.name?.toLowerCase().includes(searchQuery.toLowerCase()) ||
    lead.company_name?.toLowerCase().includes(searchQuery.toLowerCase()) ||
    lead.email?.toLowerCase().includes(searchQuery.toLowerCase())
  );

  const filteredSignals = signals.filter(signal =>
    !searchQuery ||
    signal.title?.toLowerCase().includes(searchQuery.toLowerCase()) ||
    signal.content?.toLowerCase().includes(searchQuery.toLowerCase()) ||
    signal.author?.toLowerCase().includes(searchQuery.toLowerCase())
  );

  const filteredPlaybooks = playbooks.filter(playbook =>
    !searchQuery ||
    playbook.name?.toLowerCase().includes(searchQuery.toLowerCase()) ||
    playbook.description?.toLowerCase().includes(searchQuery.toLowerCase())
  );

  const filteredArtifacts = artifacts.filter(artifact =>
    !searchQuery ||
    artifact.name?.toLowerCase().includes(searchQuery.toLowerCase()) ||
    artifact.lead_name?.toLowerCase().includes(searchQuery.toLowerCase()) ||
    artifact.artifact_type?.toLowerCase().includes(searchQuery.toLowerCase())
  );

  const getTitle = () => {
    switch (type) {
      case 'lead': return 'Select Lead';
      case 'signal': return 'Select Signal';
      case 'playbook': return 'Select Playbook';
      case 'artifact': return 'Select Artifact';
    }
  };

  const getIcon = () => {
    switch (type) {
      case 'lead': return Users;
      case 'signal': return Target;
      case 'playbook': return BookOpen;
      case 'artifact': return FileText;
    }
  };

  const Icon = getIcon();

  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
      <div className="bg-card border border-border rounded-xl w-full max-w-lg max-h-[70vh] overflow-hidden flex flex-col">
        {/* Header */}
        <div className="px-4 py-3 border-b border-border flex items-center justify-between">
          <div className="flex items-center gap-2">
            <div className="p-1.5 bg-primary/10 rounded-lg">
              <Icon className="w-4 h-4 text-primary" />
            </div>
            <h3 className="font-semibold">{getTitle()}</h3>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 hover:bg-secondary rounded-lg transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Search */}
        <div className="px-4 py-3 border-b border-border">
          <div className="relative">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
            <input
              ref={searchInputRef}
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder={`Search ${type}s...`}
              className="w-full pl-9 pr-4 py-2 bg-secondary/50 border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/20"
            />
          </div>
        </div>

        {/* Content */}
        <div className="flex-1 overflow-y-auto p-2">
          {loading ? (
            <div className="flex items-center justify-center py-8">
              <Loader2 className="w-6 h-6 animate-spin text-muted-foreground" />
            </div>
          ) : type === 'lead' ? (
            filteredLeads.length > 0 ? (
              <div className="space-y-1">
                {filteredLeads.map((lead) => (
                  <button
                    key={lead.id}
                    onClick={() => handleSelectLead(lead)}
                    className="w-full p-3 text-left hover:bg-secondary/50 rounded-lg transition-colors group"
                  >
                    <div className="flex items-start justify-between">
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="font-medium truncate">{lead.name}</span>
                          {lead.icp_score && (
                            <span className={cn(
                              "px-1.5 py-0.5 rounded text-xs font-medium",
                              lead.icp_score >= 70 ? "bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400" :
                              lead.icp_score >= 40 ? "bg-yellow-100 text-yellow-700 dark:bg-yellow-900/30 dark:text-yellow-400" :
                              "bg-gray-100 text-gray-700 dark:bg-gray-900/30"
                            )}>
                              {lead.icp_score}
                            </span>
                          )}
                        </div>
                        <div className="flex items-center gap-3 mt-1 text-xs text-muted-foreground">
                          {lead.company_name && (
                            <span className="flex items-center gap-1">
                              <Building2 className="w-3 h-3" />
                              {lead.company_name}
                            </span>
                          )}
                          {lead.title && (
                            <span className="truncate">{lead.title}</span>
                          )}
                        </div>
                        <div className="flex items-center gap-2 mt-1">
                          {lead.email && <Mail className="w-3 h-3 text-muted-foreground" />}
                          {lead.linkedin_url && <Linkedin className="w-3 h-3 text-blue-500" />}
                          {lead.stage && (
                            <span className="px-1.5 py-0.5 bg-secondary rounded text-xs capitalize">
                              {lead.stage.replace('_', ' ')}
                            </span>
                          )}
                        </div>
                      </div>
                      <ChevronRight className="w-4 h-4 text-muted-foreground opacity-0 group-hover:opacity-100 transition-opacity" />
                    </div>
                  </button>
                ))}
              </div>
            ) : (
              <div className="text-center py-8 text-muted-foreground">
                <Users className="w-8 h-8 mx-auto mb-2 opacity-50" />
                <p className="text-sm">No leads found</p>
              </div>
            )
          ) : type === 'signal' ? (
            filteredSignals.length > 0 ? (
              <div className="space-y-1">
                {filteredSignals.map((signal) => (
                  <button
                    key={signal.id}
                    onClick={() => handleSelectSignal(signal)}
                    className="w-full p-3 text-left hover:bg-secondary/50 rounded-lg transition-colors group"
                  >
                    <div className="flex items-start justify-between">
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="px-1.5 py-0.5 bg-secondary rounded text-xs capitalize">
                            {signal.source}
                          </span>
                          {signal.urgency_score && (
                            <span className={cn(
                              "flex items-center gap-1 px-1.5 py-0.5 rounded text-xs font-medium",
                              signal.urgency_score >= 70 ? "bg-green-100 text-green-700 dark:bg-green-900/30" :
                              signal.urgency_score >= 40 ? "bg-yellow-100 text-yellow-700 dark:bg-yellow-900/30" :
                              "bg-gray-100 text-gray-700 dark:bg-gray-900/30"
                            )}>
                              <Zap className="w-3 h-3" />
                              {signal.urgency_score}
                            </span>
                          )}
                        </div>
                        <p className="font-medium mt-1 line-clamp-1">
                          {signal.title || signal.content?.substring(0, 60)}
                        </p>
                        <div className="flex items-center gap-3 mt-1 text-xs text-muted-foreground">
                          {signal.author && (
                            <span>@{signal.author}</span>
                          )}
                          {signal.score !== undefined && (
                            <span className="flex items-center gap-1">
                              <MessageSquare className="w-3 h-3" />
                              {signal.score}
                            </span>
                          )}
                          {signal.captured_at && (
                            <span className="flex items-center gap-1">
                              <Clock className="w-3 h-3" />
                              {new Date(signal.captured_at).toLocaleDateString()}
                            </span>
                          )}
                        </div>
                      </div>
                      <ChevronRight className="w-4 h-4 text-muted-foreground opacity-0 group-hover:opacity-100 transition-opacity" />
                    </div>
                  </button>
                ))}
              </div>
            ) : (
              <div className="text-center py-8 text-muted-foreground">
                <Target className="w-8 h-8 mx-auto mb-2 opacity-50" />
                <p className="text-sm">No signals found</p>
              </div>
            )
          ) : type === 'playbook' ? (
            filteredPlaybooks.length > 0 ? (
              <div className="space-y-1">
                {filteredPlaybooks.map((playbook) => (
                  <button
                    key={playbook.id}
                    onClick={() => handleSelectPlaybook(playbook)}
                    className="w-full p-3 text-left hover:bg-secondary/50 rounded-lg transition-colors group"
                  >
                    <div className="flex items-start justify-between">
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="font-medium">{playbook.name}</span>
                          <span className={cn(
                            "px-1.5 py-0.5 rounded text-xs capitalize",
                            playbook.status === 'active' ? "bg-green-100 text-green-700 dark:bg-green-900/30" :
                            "bg-gray-100 text-gray-700 dark:bg-gray-900/30"
                          )}>
                            {playbook.status}
                          </span>
                        </div>
                        {playbook.description && (
                          <p className="text-sm text-muted-foreground mt-1 line-clamp-1">
                            {playbook.description}
                          </p>
                        )}
                        <div className="flex items-center gap-3 mt-1 text-xs text-muted-foreground">
                          {playbook.icp_name && (
                            <span className="px-1.5 py-0.5 bg-primary/10 text-primary rounded">
                              {playbook.icp_name}
                            </span>
                          )}
                          <span className="flex items-center gap-1">
                            <FileText className="w-3 h-3" />
                            {playbook.stages?.length || 0} stages
                          </span>
                        </div>
                      </div>
                      <ChevronRight className="w-4 h-4 text-muted-foreground opacity-0 group-hover:opacity-100 transition-opacity" />
                    </div>
                  </button>
                ))}
              </div>
            ) : (
              <div className="text-center py-8 text-muted-foreground">
                <BookOpen className="w-8 h-8 mx-auto mb-2 opacity-50" />
                <p className="text-sm">No playbooks found</p>
              </div>
            )
          ) : type === 'artifact' ? (
            filteredArtifacts.length > 0 ? (
              <div className="space-y-1">
                {filteredArtifacts.map((artifact) => (
                  <button
                    key={artifact.id}
                    onClick={() => handleSelectArtifact(artifact)}
                    className="w-full p-3 text-left hover:bg-secondary/50 rounded-lg transition-colors group"
                  >
                    <div className="flex items-start justify-between">
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="font-medium truncate">{artifact.name}</span>
                          <span className={cn(
                            "px-1.5 py-0.5 rounded text-xs capitalize",
                            artifact.status === 'published' ? "bg-green-100 text-green-700 dark:bg-green-900/30" :
                            artifact.status === 'draft' ? "bg-gray-100 text-gray-700 dark:bg-gray-900/30" :
                            "bg-yellow-100 text-yellow-700 dark:bg-yellow-900/30"
                          )}>
                            {artifact.status}
                          </span>
                        </div>
                        <p className="text-xs text-muted-foreground mt-1 capitalize">
                          {artifact.artifact_type?.replace('_', ' ')}
                        </p>
                        <div className="flex items-center gap-3 mt-1 text-xs text-muted-foreground">
                          {artifact.lead_name && (
                            <span className="flex items-center gap-1">
                              <Users className="w-3 h-3" />
                              {artifact.lead_name}
                            </span>
                          )}
                          {artifact.icp_name && (
                            <span className="px-1.5 py-0.5 bg-primary/10 text-primary rounded">
                              {artifact.icp_name}
                            </span>
                          )}
                        </div>
                      </div>
                      <ChevronRight className="w-4 h-4 text-muted-foreground opacity-0 group-hover:opacity-100 transition-opacity" />
                    </div>
                  </button>
                ))}
              </div>
            ) : (
              <div className="text-center py-8 text-muted-foreground">
                <FileText className="w-8 h-8 mx-auto mb-2 opacity-50" />
                <p className="text-sm">No artifacts found</p>
              </div>
            )
          ) : null}
        </div>
      </div>
    </div>
  );
}

// Attachment chip component for displaying selected attachments
interface AttachmentChipProps {
  attachment: ChatAttachment;
  onRemove: () => void;
}

export function AttachmentChip({ attachment, onRemove }: AttachmentChipProps) {
  const getIcon = () => {
    switch (attachment.type) {
      case 'tool': return Zap;
      case 'lead': return Users;
      case 'signal': return Target;
      case 'playbook': return BookOpen;
      case 'artifact': return FileText;
      default: return FileText;
    }
  };

  const getColor = () => {
    switch (attachment.type) {
      case 'tool': return 'bg-amber-100 text-amber-800 dark:bg-amber-900/30 dark:text-amber-300';
      case 'lead': return 'bg-purple-100 text-purple-700 dark:bg-purple-900/30 dark:text-purple-400';
      case 'signal': return 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400';
      case 'playbook': return 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400';
      case 'artifact': return 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400';
      default: return 'bg-gray-100 text-gray-700 dark:bg-gray-900/30';
    }
  };

  const Icon = getIcon();

  return (
    <div className={cn(
      "inline-flex items-center gap-1.5 px-2 py-1 rounded-lg text-sm",
      getColor()
    )}>
      <Icon className="w-3.5 h-3.5" />
      <span className="max-w-[150px] truncate">{attachment.name}</span>
      <button
        onClick={onRemove}
        className="p-0.5 hover:bg-black/10 rounded transition-colors"
      >
        <X className="w-3 h-3" />
      </button>
    </div>
  );
}
