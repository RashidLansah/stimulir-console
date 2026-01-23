import React from 'react';
import { cn } from '@/lib/utils';
import { 
  Building2, 
  Mail, 
  Linkedin, 
  Twitter,
  Globe,
  MoreVertical,
  Star,
  UserPlus,
  ArrowRight,
  FileText,
  Sparkles,
} from 'lucide-react';

interface LeadCardProps {
  id: string;
  name: string;
  title?: string;
  company?: string;
  email?: string;
  linkedinUrl?: string;
  twitterHandle?: string;
  website?: string;
  score?: number;
  icpMatch?: string;
  stage: string;
  assignees?: Array<{ id: string; name: string; avatar?: string }>;
  enrichedData?: Record<string, any>;
  createdAt: string;
  /** Number of artifacts associated with this lead */
  artifactCount?: number;
  onStageChange?: (id: string, newStage: string) => void;
  onAssign?: (id: string) => void;
  onEnrich?: (id: string) => void;
  onUnqualify?: (id: string) => void;
  /** Callback to generate artifact for this lead */
  onGenerateArtifact?: (id: string) => void;
  /** Callback to view artifacts for this lead */
  onViewArtifacts?: (id: string) => void;
  onClick?: (id: string) => void;
  className?: string;
  draggable?: boolean;
}

export function LeadCard({
  id,
  name,
  title,
  company,
  email,
  linkedinUrl,
  twitterHandle,
  website,
  score,
  icpMatch,
  stage,
  assignees = [],
  enrichedData,
  createdAt,
  artifactCount = 0,
  onStageChange,
  onAssign,
  onEnrich,
  onUnqualify,
  onGenerateArtifact,
  onViewArtifacts,
  onClick,
  className,
  draggable = false,
}: LeadCardProps) {
  const scoreColor = score !== undefined
    ? score >= 80 ? 'text-green-600 bg-green-100 dark:bg-green-900/30'
    : score >= 50 ? 'text-yellow-600 bg-yellow-100 dark:bg-yellow-900/30'
    : 'text-gray-600 bg-gray-100 dark:bg-gray-900/30'
    : '';

  const handleDragStart = (e: React.DragEvent) => {
    e.dataTransfer.setData('lead_id', id);
    e.dataTransfer.setData('lead_stage', stage);
    e.dataTransfer.effectAllowed = 'move';
  };

  return (
    <div
      className={cn(
        "bg-card border border-border rounded-lg p-3 transition-all hover:shadow-md cursor-pointer group flex flex-col",
        draggable && "cursor-grab active:cursor-grabbing",
        className
      )}
      onClick={() => onClick?.(id)}
      draggable={draggable}
      onDragStart={handleDragStart}
    >
      {/* Header with name and score */}
      <div className="flex items-start justify-between gap-2 mb-2">
        <div className="min-w-0 flex-1">
          <h4 className="font-semibold text-foreground truncate">
            {name || <span className="text-muted-foreground italic">Unnamed Lead</span>}
          </h4>
          {title && (
            <p className="text-xs text-muted-foreground truncate">{title}</p>
          )}
        </div>
        
        <div className="flex items-center gap-1 flex-shrink-0">
          {/* Artifact count badge - always show slot for consistency */}
          {artifactCount > 0 ? (
            <button
              onClick={(e) => {
                e.stopPropagation();
                onViewArtifacts?.(id);
              }}
              className={cn(
                "flex items-center gap-0.5 px-1.5 py-0.5 rounded text-xs font-medium",
                "text-purple-600 bg-purple-100 dark:bg-purple-900/30 hover:bg-purple-200 dark:hover:bg-purple-900/50 transition-colors"
              )}
              title={`${artifactCount} artifact${artifactCount > 1 ? 's' : ''}`}
            >
              <FileText className="w-3 h-3" />
              {artifactCount}
            </button>
          ) : null}
          {/* Score badge - always show for consistency */}
          <div className={cn(
            "flex items-center gap-0.5 px-1.5 py-0.5 rounded text-xs font-medium",
            score !== undefined ? scoreColor : "text-gray-400 bg-gray-100 dark:bg-gray-900/30"
          )}>
            <Star className="w-3 h-3" />
            {score ?? 0}
          </div>
        </div>
      </div>

      {/* Company - always show row for consistency */}
      <div className="flex items-center gap-1.5 text-sm text-muted-foreground mb-2 min-h-[20px]">
        <Building2 className="w-3.5 h-3.5 flex-shrink-0" />
        <span className="truncate">{company || <span className="italic text-muted-foreground/50">No company</span>}</span>
      </div>

      {/* ICP Match Badge */}
      {icpMatch && (
        <div className="mb-2">
          <span className="inline-flex items-center gap-1 px-2 py-0.5 bg-primary/10 text-primary rounded-full text-xs font-medium">
            {icpMatch}
          </span>
        </div>
      )}

      {/* Contact Links - always show for consistent height */}
      <div className="flex items-center gap-1 mb-3 min-h-[28px]">
        {/* Email */}
        {email ? (
          <a
            href={`mailto:${email}`}
            onClick={(e) => e.stopPropagation()}
            className="p-1.5 hover:bg-secondary rounded transition-colors text-muted-foreground hover:text-foreground"
            title={email}
          >
            <Mail className="w-3.5 h-3.5" />
          </a>
        ) : (
          <span className="p-1.5 text-muted-foreground/30">
            <Mail className="w-3.5 h-3.5" />
          </span>
        )}
        {/* LinkedIn */}
        {linkedinUrl ? (
          <a
            href={linkedinUrl}
            target="_blank"
            rel="noopener noreferrer"
            onClick={(e) => e.stopPropagation()}
            className="p-1.5 hover:bg-secondary rounded transition-colors text-muted-foreground hover:text-blue-600"
            title="LinkedIn"
          >
            <Linkedin className="w-3.5 h-3.5" />
          </a>
        ) : (
          <span className="p-1.5 text-muted-foreground/30">
            <Linkedin className="w-3.5 h-3.5" />
          </span>
        )}
        {/* Twitter - only show if present */}
        {twitterHandle && (
          <a
            href={`https://twitter.com/${twitterHandle}`}
            target="_blank"
            rel="noopener noreferrer"
            onClick={(e) => e.stopPropagation()}
            className="p-1.5 hover:bg-secondary rounded transition-colors text-muted-foreground hover:text-sky-500"
            title={`@${twitterHandle}`}
          >
            <Twitter className="w-3.5 h-3.5" />
          </a>
        )}
        {/* Website - only show if present */}
        {website && (
          <a
            href={website}
            target="_blank"
            rel="noopener noreferrer"
            onClick={(e) => e.stopPropagation()}
            className="p-1.5 hover:bg-secondary rounded transition-colors text-muted-foreground hover:text-foreground"
            title={website}
          >
            <Globe className="w-3.5 h-3.5" />
          </a>
        )}
      </div>

      {/* Assignees */}
      {assignees.length > 0 && (
        <div className="flex items-center gap-1 mb-3">
          <div className="flex -space-x-2">
            {assignees.slice(0, 3).map((assignee) => (
              <div
                key={assignee.id}
                className="w-6 h-6 rounded-full bg-secondary border-2 border-card flex items-center justify-center text-[10px] font-medium"
                title={assignee.name}
              >
                {assignee.avatar ? (
                  <img src={assignee.avatar} alt={assignee.name} className="w-full h-full rounded-full object-cover" />
                ) : (
                  assignee.name.charAt(0).toUpperCase()
                )}
              </div>
            ))}
            {assignees.length > 3 && (
              <div className="w-6 h-6 rounded-full bg-secondary border-2 border-card flex items-center justify-center text-[10px] font-medium">
                +{assignees.length - 3}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Actions */}
      <div className="flex items-center justify-between pt-2 border-t border-border">
        <div className="flex items-center gap-1">
          {onAssign && (
            <button
              onClick={(e) => {
                e.stopPropagation();
                onAssign(id);
              }}
              className="p-1.5 hover:bg-secondary rounded transition-colors text-muted-foreground hover:text-foreground text-xs flex items-center gap-1"
              title="Assign"
            >
              <UserPlus className="w-3.5 h-3.5" />
            </button>
          )}
          {onGenerateArtifact && (
            <button
              onClick={(e) => {
                e.stopPropagation();
                onGenerateArtifact(id);
              }}
              className="p-1.5 hover:bg-purple-100 dark:hover:bg-purple-900/30 rounded transition-colors text-muted-foreground hover:text-purple-600 text-xs flex items-center gap-1"
              title="Generate artifact"
            >
              <Sparkles className="w-3.5 h-3.5" />
            </button>
          )}
          {onEnrich && !enrichedData && (
            <button
              onClick={(e) => {
                e.stopPropagation();
                onEnrich(id);
              }}
              className="px-2 py-1 text-xs bg-secondary hover:bg-secondary/80 rounded transition-colors"
            >
              Enrich
            </button>
          )}
          {onUnqualify && (
            <button
              onClick={(e) => {
                e.stopPropagation();
                onUnqualify(id);
              }}
              className="px-2 py-1 text-xs text-amber-600 hover:bg-amber-100 dark:hover:bg-amber-900/30 rounded transition-colors"
              title="Revert to signal"
            >
              Unqualify
            </button>
          )}
        </div>
        
        {onStageChange && (
          <button
            onClick={(e) => {
              e.stopPropagation();
              // Show stage selector
            }}
            className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground transition-colors"
          >
            Move
            <ArrowRight className="w-3 h-3" />
          </button>
        )}
      </div>
    </div>
  );
}
