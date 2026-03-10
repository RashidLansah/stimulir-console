import React, { useState } from 'react';
import { cn } from '@/lib/utils';
import {
  ExternalLink,
  MessageSquare,
  ThumbsUp,
  Clock,
  Zap,
  CheckCircle2,
  XCircle,
  AlertCircle,
  UserPlus,
  Loader2,
  Sparkles,
  Trash2,
  Brain,
  RotateCcw,
} from 'lucide-react';
import apiClient from '@/lib/api/client';

// Platform icons mapping with colors for fallback
const PLATFORM_CONFIG: Record<string, { icon: string; color: string; bg: string }> = {
  reddit: { icon: '/icons/reddit.svg', color: '#FF4500', bg: 'bg-[#FF4500]' },
  twitter: { icon: '/icons/twitter.svg', color: '#000000', bg: 'bg-black' },
  linkedin: { icon: '/icons/linkedin.svg', color: '#0A66C2', bg: 'bg-[#0A66C2]' },
  hackernews: { icon: '/icons/hackernews.svg', color: '#FF6600', bg: 'bg-[#FF6600]' },
  instagram: { icon: '/icons/instagram.svg', color: '#E1306C', bg: 'bg-gradient-to-br from-[#FFDC80] via-[#E1306C] to-[#5851DB]' },
  producthunt: { icon: '/icons/producthunt.svg', color: '#DA552F', bg: 'bg-[#DA552F]' },
  g2: { icon: '/icons/g2.svg', color: '#FF492C', bg: 'bg-[#FF492C]' },
};

// Platform icon component with fallback
function PlatformIcon({ source, size = 'sm' }: { source: string; size?: 'sm' | 'md' }) {
  const [imgError, setImgError] = useState(false);
  const config = PLATFORM_CONFIG[source.toLowerCase()];
  const sizeClass = size === 'sm' ? 'w-5 h-5' : 'w-8 h-8';
  const textSize = size === 'sm' ? 'text-[10px]' : 'text-sm';

  if (config && !imgError) {
    return (
      <img
        src={config.icon}
        alt={source}
        className={sizeClass}
        onError={() => setImgError(true)}
      />
    );
  }

  // Fallback: colored circle with letter
  const bgClass = config?.bg || 'bg-secondary';
  return (
    <div className={cn(sizeClass, 'rounded flex items-center justify-center text-white font-bold', bgClass, textSize)}>
      {source.charAt(0).toUpperCase()}
    </div>
  );
}

interface SignalCardProps {
  id: string;
  source: string;
  sourceId?: string;
  sourceUrl?: string;
  title: string;
  content: string;
  url?: string;
  author?: string;
  authorProfileUrl?: string;
  commentsCount?: number;
  score?: number;
  numComments?: number;
  painPoints?: string[];
  buyingTriggers?: string[];
  engagement?: {
    likes?: number;
    comments?: number;
    shares?: number;
  };
  intentScore?: number;
  sentiment?: 'positive' | 'neutral' | 'negative' | 'question';
  capturedAt: string;
  status?: 'new' | 'qualified' | 'converted' | 'dismissed';
  leadId?: string;
  onQualify?: (id: string) => void;
  onUnqualify?: (id: string) => void;
  onDismiss?: (id: string) => void;
  onConvert?: (id: string) => void;
  onDelete?: (id: string) => void;
  onAutoConvert?: (id: string) => Promise<{ success: boolean; lead_id?: string; error?: string }>;
  onAnalyze?: (id: string) => void;
  hasInsight?: boolean;
  onClick?: () => void;
  compact?: boolean;
  className?: string;
}

export function SignalCard({
  id,
  source,
  sourceId,
  sourceUrl,
  title,
  content,
  url,
  author,
  authorProfileUrl,
  commentsCount,
  score,
  numComments,
  painPoints,
  buyingTriggers,
  engagement,
  intentScore,
  sentiment,
  capturedAt,
  status = 'new',
  leadId,
  onQualify,
  onUnqualify,
  onDismiss,
  onConvert,
  onDelete,
  onAutoConvert,
  onAnalyze,
  hasInsight,
  onClick,
  compact = false,
  className,
}: SignalCardProps) {
  const [isAutoConverting, setIsAutoConverting] = useState(false);
  const [autoConvertError, setAutoConvertError] = useState<string | null>(null);
  const [isAnalyzing, setIsAnalyzing] = useState(false);

  const handleAutoConvert = async () => {
    if (!onAutoConvert) return;

    setIsAutoConverting(true);
    setAutoConvertError(null);

    try {
      const result = await onAutoConvert(id);
      if (!result.success) {
        setAutoConvertError(result.error || 'Conversion failed');
      }
    } catch (err: any) {
      setAutoConvertError(err.message || 'Conversion failed');
    } finally {
      setIsAutoConverting(false);
    }
  };

  // Check if signal has author info for auto-conversion
  const canAutoConvert = !!(author || authorProfileUrl) && !leadId && status !== 'dismissed';

  const handleAnalyze = async () => {
    setIsAnalyzing(true);
    try {
      const response = await apiClient.post('/api/v1/growth/insights/analyze', {
        signal_ids: [id],
        mode: 'inline',
      });
      if (response?.data?.success === false) {
        throw new Error(response?.data?.message || 'Analysis failed');
      }
      onAnalyze?.(id);
    } catch (err) {
      console.error('Analysis trigger failed:', err);
    } finally {
      setIsAnalyzing(false);
    }
  };

  // Build source URL from sourceId if url not provided
  const getSourceUrl = () => {
    if (url) return url;
    if (sourceUrl) return sourceUrl;
    if (!sourceId) return null;

    if (source.toLowerCase() === 'reddit') {
      const postId = sourceId.replace('t3_', '');
      return `https://www.reddit.com/comments/${postId}`;
    } else if (source.toLowerCase() === 'hackernews') {
      return `https://news.ycombinator.com/item?id=${sourceId}`;
    }
    return null;
  };

  const sourceLink = getSourceUrl();

  const sentimentColors = {
    positive: 'text-green-600 bg-green-100 dark:bg-green-900/30',
    neutral: 'text-gray-600 bg-gray-100 dark:bg-gray-900/30',
    negative: 'text-red-600 bg-red-100 dark:bg-red-900/30',
    question: 'text-blue-600 bg-blue-100 dark:bg-blue-900/30',
  };

  const statusColors = {
    new: 'border-l-blue-500',
    qualified: 'border-l-green-500',
    converted: 'border-l-purple-500',
    dismissed: 'border-l-gray-400 opacity-60',
  };

  const formatTimeAgo = (dateString: string) => {
    const date = new Date(dateString);
    const now = new Date();
    const diffMs = now.getTime() - date.getTime();
    const diffHours = Math.floor(diffMs / (1000 * 60 * 60));
    const diffDays = Math.floor(diffHours / 24);

    if (diffHours < 1) return 'Just now';
    if (diffHours < 24) return `${diffHours}h ago`;
    if (diffDays < 7) return `${diffDays}d ago`;
    return date.toLocaleDateString();
  };

  return (
    <div
      className={cn(
        "bg-card border border-border rounded-xl border-l-4 transition-all hover:shadow-md flex flex-col",
        compact ? "p-3" : "p-4",
        onClick && "cursor-pointer",
        statusColors[status],
        className
      )}
      onClick={onClick}
    >
      {/* Header */}
      <div className="flex items-start justify-between gap-3 mb-3">
        <div className="flex items-center gap-2 min-w-0 flex-1">
          <PlatformIcon source={source} size="sm" />
          <span className="text-xs text-muted-foreground capitalize">{source}</span>
          <span className="text-muted-foreground">·</span>
          <span className="text-xs text-muted-foreground truncate">
            {author ? `@${author}` : <span className="italic text-muted-foreground/50">Unknown author</span>}
          </span>
        </div>

        <div className="flex items-center gap-2 flex-shrink-0">
          {/* Intent score - always show for consistency */}
          <div className={cn(
            "flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-semibold border bg-white dark:bg-card",
            intentScore !== undefined && intentScore >= 70
              ? "text-green-700 border-green-300 dark:text-green-300 dark:border-green-700"
              : intentScore !== undefined && intentScore >= 40
                ? "text-amber-700 border-amber-300 dark:text-amber-300 dark:border-amber-700"
                : "text-slate-600 border-slate-300 dark:text-slate-300 dark:border-slate-700"
          )}>
            <Zap className="w-3 h-3" />
            {intentScore ?? '-'}
          </div>
          {/* Sentiment - show if analyzed */}
          {sentiment && sentiment !== 'neutral' && (
            <span className={cn(
              "px-2 py-0.5 rounded-full text-xs font-medium capitalize",
              sentimentColors[sentiment]
            )}>
              {sentiment}
            </span>
          )}
        </div>
      </div>

      {/* Title */}
      <h4 className={cn("font-semibold text-foreground mb-2 line-clamp-2", compact && "text-base")}>
        {title}
      </h4>

      {/* Content preview */}
      <p className={cn("text-sm text-muted-foreground line-clamp-3 mb-3", compact && "text-xs mb-2")}>
        {content}
      </p>

      {/* Engagement metrics - always show for consistent height */}
      <div className={cn("flex items-center gap-3 mb-3 text-xs text-muted-foreground min-h-[24px]", compact && "mb-2 gap-2")}>
        <span className={cn(
          "flex items-center gap-1 px-2 py-0.5 rounded",
          (score !== undefined || engagement?.likes !== undefined) ? "bg-secondary/50" : "bg-secondary/20 text-muted-foreground/50"
        )}>
          <ThumbsUp className="w-3 h-3" />
          {score ?? engagement?.likes ?? 0}
        </span>
        <span className={cn(
          "flex items-center gap-1 px-2 py-0.5 rounded",
          (numComments !== undefined || commentsCount !== undefined || engagement?.comments !== undefined) ? "bg-secondary/50" : "bg-secondary/20 text-muted-foreground/50"
        )}>
          <MessageSquare className="w-3 h-3" />
          {numComments ?? commentsCount ?? engagement?.comments ?? 0}
        </span>
      </div>

      {/* Footer */}
      <div className={cn("pt-3 border-t border-border", compact && "pt-2")}>
        <div className={cn("flex items-center justify-between gap-2", compact && "flex-col items-start")}>
        <div className="flex items-center gap-1 text-xs text-muted-foreground" title={`Posted: ${new Date(capturedAt).toLocaleString()}`}>
          <Clock className="w-3 h-3" />
          <span>Posted {formatTimeAgo(capturedAt)}</span>
        </div>

        <div className={cn("flex items-center gap-2", compact && "w-full flex-wrap gap-1.5")}>
          {status === 'new' && (
            <>
              {onDelete && (
                <button
                  onClick={(e) => { e.stopPropagation(); onDelete(id); }}
                  className={cn(
                    "hover:bg-secondary rounded-lg transition-colors text-muted-foreground hover:text-red-600",
                    compact ? "p-1" : "p-1.5"
                  )}
                  title="Delete permanently"
                >
                  <Trash2 className="w-4 h-4" />
                </button>
              )}
              {onDismiss && (
                <button
                  onClick={(e) => { e.stopPropagation(); onDismiss(id); }}
                  className={cn(
                    "hover:bg-secondary rounded-lg transition-colors text-muted-foreground hover:text-orange-600",
                    compact ? "p-1" : "p-1.5"
                  )}
                  title="Dismiss"
                >
                  <XCircle className="w-4 h-4" />
                </button>
              )}
              {onQualify && (status as string) !== 'qualified' && (
                <button
                  onClick={(e) => { e.stopPropagation(); onQualify(id); }}
                  className={cn(
                    "hover:bg-secondary rounded-lg transition-colors text-muted-foreground hover:text-green-600",
                    compact ? "p-1" : "p-1.5"
                  )}
                  title="Qualify"
                >
                  <CheckCircle2 className="w-4 h-4" />
                </button>
              )}
              {onUnqualify && (status as string) === 'qualified' && (
                <button
                  onClick={(e) => { e.stopPropagation(); onUnqualify(id); }}
                  className={cn(
                    "hover:bg-secondary rounded-lg transition-colors text-muted-foreground hover:text-amber-600",
                    compact ? "p-1" : "p-1.5"
                  )}
                  title="Unqualify (revert to signal)"
                >
                  <RotateCcw className="w-4 h-4" />
                </button>
              )}
              {/* Analyze button - trigger AI analysis */}
              {!hasInsight && (
                <button
                  onClick={(e) => { e.stopPropagation(); handleAnalyze(); }}
                  disabled={isAnalyzing}
                  className={cn(
                    compact ? "p-1 rounded-lg transition-colors" : "p-1.5 rounded-lg transition-colors",
                    isAnalyzing
                      ? "bg-amber-100 text-amber-600 dark:bg-amber-900/30"
                      : "hover:bg-secondary text-muted-foreground hover:text-amber-600"
                  )}
                  title="Analyze with AI"
                >
                  {isAnalyzing ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <Brain className="w-4 h-4" />
                  )}
                </button>
              )}
              {hasInsight && (
                <span className="p-1.5 text-amber-500" title="AI analysis available">
                  <Brain className="w-4 h-4" />
                </span>
              )}
              {/* Auto-convert button - searches LinkedIn and creates enriched lead */}
              {canAutoConvert && onAutoConvert && (
                <button
                  onClick={(e) => { e.stopPropagation(); handleAutoConvert(); }}
                  disabled={isAutoConverting}
                  className={cn(
                    "flex items-center gap-1 rounded text-xs font-medium transition-colors",
                    compact ? "px-1.5 py-1" : "px-2 py-1",
                    isAutoConverting
                      ? "bg-blue-100 text-blue-600 dark:bg-blue-900/30"
                      : "bg-gradient-to-r from-blue-500 to-cyan-500 text-white hover:from-blue-600 hover:to-cyan-600"
                  )}
                  title="Auto-convert: Search LinkedIn for author and create enriched lead"
                >
                  {isAutoConverting ? (
                    <Loader2 className="w-3 h-3 animate-spin" />
                  ) : (
                    <Sparkles className="w-3 h-3" />
                  )}
                  <span>{isAutoConverting ? (compact ? 'Converting' : 'Converting...') : (compact ? 'Auto' : 'Auto-Convert')}</span>
                </button>
              )}
            </>
          )}
          {status === 'qualified' && onConvert && (
            <button
              onClick={() => onConvert(id)}
              className="px-2 py-1 bg-primary/10 text-primary rounded text-xs font-medium hover:bg-primary/20 transition-colors"
            >
              Convert to Lead
            </button>
          )}
          {/* Show linked lead indicator */}
          {leadId && (
            <span className="flex items-center gap-1 px-2 py-1 rounded text-xs font-semibold border bg-white text-emerald-700 border-emerald-300 dark:bg-card dark:text-emerald-300 dark:border-emerald-700">
              <UserPlus className="w-3 h-3" />
              Lead Created
            </span>
          )}
          {sourceLink && (
            <a
              href={sourceLink}
              target="_blank"
              rel="noopener noreferrer"
              onClick={(e) => e.stopPropagation()}
                  className={cn(
                    "hover:bg-secondary rounded-lg transition-colors text-muted-foreground hover:text-foreground",
                    compact ? "p-1" : "p-1.5"
                  )}
              title="View original"
            >
              <ExternalLink className="w-4 h-4" />
            </a>
          )}
        </div>
        </div>
        {/* Auto-convert error message */}
        {autoConvertError && (
          <div className="mt-2 text-xs text-red-600 dark:text-red-400 flex items-center gap-1">
            <AlertCircle className="w-3 h-3" />
            {autoConvertError}
          </div>
        )}
      </div>
    </div>
  );
}
