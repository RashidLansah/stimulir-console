import React from 'react';
import { cn } from '@/lib/utils';
import { 
  X, 
  ExternalLink, 
  Clock, 
  User, 
  Zap,
  MessageSquare,
  ThumbsUp,
  AlertCircle,
  Target,
  TrendingUp,
  Sparkles,
  Loader2,
  CheckCircle2,
  XCircle,
  UserPlus,
  FileText,
  RefreshCw,
  RotateCcw,
} from 'lucide-react';
import { signalsApi, SignalFetchContentResponse } from '@/lib/api/growth';
import { InsightsPanel } from './InsightsPanel';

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
function PlatformIcon({ source, size = 'md' }: { source: string; size?: 'sm' | 'md' }) {
  const [imgError, setImgError] = React.useState(false);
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
    <div className={cn(sizeClass, 'rounded-lg flex items-center justify-center text-white font-bold', bgClass, textSize)}>
      {source.charAt(0).toUpperCase()}
    </div>
  );
}

interface Comment {
  author: string;
  text: string;
  score?: number;
  posted_ago?: string;
}

interface SignalDetailModalProps {
  signal: {
    id: string;
    source: string;
    source_id?: string;
    source_url?: string;
    title: string;
    content?: string;
    author?: string;
    author_profile_url?: string;
    comments?: Comment[];
    score?: number;
    num_comments?: number;
    posted_ago?: string;  // Original post time like "22h ago"
    pain_points?: string[];
    buying_triggers?: string[];
    sentiment?: string;
    urgency_score?: number;
    stage?: string;
    lead_id?: string;
    captured_at: string;
    created_at?: string;
  };
  isOpen: boolean;
  onClose: () => void;
  onQualify?: (id: string) => void;
  onUnqualify?: (id: string) => void;
  onDismiss?: (id: string) => void;
  onAutoConvert?: (id: string) => Promise<{ success: boolean; lead_id?: string; error?: string }>;
}

export function SignalDetailModal({
  signal,
  isOpen,
  onClose,
  onQualify,
  onUnqualify,
  onDismiss,
  onAutoConvert,
}: SignalDetailModalProps) {
  const [isAutoConverting, setIsAutoConverting] = React.useState(false);
  const [autoConvertError, setAutoConvertError] = React.useState<string | null>(null);
  
  // Content loading state
  const [isLoadingContent, setIsLoadingContent] = React.useState(false);
  const [loadedContent, setLoadedContent] = React.useState<string | null>(null);
  const [loadedAuthor, setLoadedAuthor] = React.useState<string | null>(null);
  const [fetchedData, setFetchedData] = React.useState<SignalFetchContentResponse['fetched_data'] | null>(null);
  const [contentError, setContentError] = React.useState<string | null>(null);

  // Reset content state when signal changes
  React.useEffect(() => {
    setLoadedContent(null);
    setLoadedAuthor(null);
    setFetchedData(null);
    setContentError(null);
  }, [signal.id]);

  if (!isOpen) return null;
  
  const handleLoadContent = async () => {
    setIsLoadingContent(true);
    setContentError(null);
    
    try {
      const result = await signalsApi.fetchContent(signal.id);
      if (result.success) {
        setLoadedContent(result.content || null);
        setLoadedAuthor(result.author || null);
        setFetchedData(result.fetched_data || null);
      } else {
        setContentError('Failed to load content');
      }
    } catch (err: any) {
      setContentError(err.response?.data?.detail || err.message || 'Failed to load content');
    } finally {
      setIsLoadingContent(false);
    }
  };

  const formatDate = (dateString: string) => {
    const date = new Date(dateString);
    return date.toLocaleDateString('en-US', {
      weekday: 'short',
      year: 'numeric',
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    });
  };

  const sentimentColors: Record<string, string> = {
    positive: 'text-green-600 bg-green-100 dark:bg-green-900/30',
    neutral: 'text-gray-600 bg-gray-100 dark:bg-gray-900/30',
    negative: 'text-red-600 bg-red-100 dark:bg-red-900/30',
    question: 'text-blue-600 bg-blue-100 dark:bg-blue-900/30',
  };

  const handleAutoConvert = async () => {
    if (!onAutoConvert) return;
    
    setIsAutoConverting(true);
    setAutoConvertError(null);
    
    try {
      const result = await onAutoConvert(signal.id);
      if (!result.success) {
        setAutoConvertError(result.error || 'Conversion failed');
      } else {
        // Close modal on success
        onClose();
      }
    } catch (err: any) {
      setAutoConvertError(err.message || 'Conversion failed');
    } finally {
      setIsAutoConverting(false);
    }
  };

  const canAutoConvert = !!(signal.author || signal.author_profile_url) && !signal.lead_id;
  
  // Build source URL from source_id if not provided
  const getSourceUrl = () => {
    if (signal.source_url) return signal.source_url;
    if (!signal.source_id) return null;
    
    if (signal.source === 'reddit') {
      // Strip t3_ prefix if present (Reddit fullname format)
      const postId = signal.source_id.replace('t3_', '');
      return `https://www.reddit.com/comments/${postId}`;
    } else if (signal.source === 'hackernews') {
      return `https://news.ycombinator.com/item?id=${signal.source_id}`;
    }
    return null;
  };
  
  const sourceUrl = getSourceUrl();

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      {/* Backdrop */}
      <div 
        className="absolute inset-0 bg-black/60 backdrop-blur-sm"
        onClick={onClose}
      />
      
      {/* Modal */}
      <div className="relative bg-card border border-border rounded-2xl shadow-2xl w-full max-w-2xl max-h-[85vh] overflow-hidden mx-4">
        {/* Header */}
        <div className="flex items-start justify-between p-6 border-b border-border">
          <div className="flex items-center gap-3">
            <PlatformIcon source={signal.source} size="md" />
            <div>
              {sourceUrl ? (
                <a 
                  href={sourceUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-sm font-medium text-primary hover:underline capitalize flex items-center gap-1"
                >
                  {signal.source}
                  <ExternalLink className="w-3 h-3" />
                </a>
              ) : (
                <span className="text-sm font-medium text-muted-foreground capitalize">{signal.source}</span>
              )}
              {signal.source_id && (
                <span className="text-xs text-muted-foreground ml-2">#{signal.source_id}</span>
              )}
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-2 hover:bg-secondary rounded-lg transition-colors text-muted-foreground"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Content */}
        <div className="p-6 overflow-y-auto max-h-[calc(85vh-180px)]">
          {/* Title */}
          <h2 className="text-xl font-semibold text-foreground mb-4">
            {signal.title}
          </h2>

          {/* Meta info row */}
          <div className="flex flex-wrap items-center gap-3 mb-6">
            {signal.author && (
              <div className="flex items-center gap-1.5 text-sm text-muted-foreground">
                <User className="w-4 h-4" />
                {signal.author_profile_url ? (
                  <a 
                    href={signal.author_profile_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="hover:text-primary transition-colors"
                  >
                    @{signal.author}
                  </a>
                ) : (
                  <span>@{signal.author}</span>
                )}
              </div>
            )}
            <div className="flex items-center gap-1.5 text-sm text-muted-foreground" title={signal.captured_at ? `Captured: ${formatDate(signal.captured_at)}` : ''}>
              <Clock className="w-4 h-4" />
              <span>Posted {signal.posted_ago || formatDate(signal.captured_at)}</span>
            </div>
            {/* Only show sentiment if it's not neutral */}
            {signal.sentiment && signal.sentiment !== 'neutral' && (
              <span className={cn(
                "px-2.5 py-1 rounded-full text-xs font-medium capitalize",
                sentimentColors[signal.sentiment] || sentimentColors.neutral
              )}>
                {signal.sentiment}
              </span>
            )}
            {signal.urgency_score !== undefined && signal.urgency_score > 0 && (
              <div className={cn(
                "flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-medium",
                signal.urgency_score >= 70 ? "bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400" :
                signal.urgency_score >= 40 ? "bg-yellow-100 text-yellow-700 dark:bg-yellow-900/30 dark:text-yellow-400" :
                "bg-gray-100 text-gray-700 dark:bg-gray-900/30 dark:text-gray-400"
              )}>
                <Zap className="w-3 h-3" />
                Intent: {signal.urgency_score}
              </div>
            )}
            {/* Only show stage if it's meaningful (not default 'signal') */}
            {signal.stage && signal.stage !== 'signal' && (
              <span className="px-2.5 py-1 rounded-full text-xs font-medium bg-purple-100 text-purple-700 dark:bg-purple-900/30 dark:text-purple-400 capitalize">
                {signal.stage}
              </span>
            )}
          </div>

          {/* Content Section */}
          <div className="mb-6">
            <div className="flex items-center justify-between mb-2">
              <h3 className="text-sm font-medium text-muted-foreground flex items-center gap-2">
                <FileText className="w-4 h-4" />
                Content
              </h3>
              {!signal.content && !loadedContent && (signal.source_id || signal.source_url) && (
                <button
                  onClick={handleLoadContent}
                  disabled={isLoadingContent}
                  className={cn(
                    "flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors",
                    isLoadingContent
                      ? "bg-secondary text-muted-foreground"
                      : "bg-primary/10 text-primary hover:bg-primary/20"
                  )}
                >
                  {isLoadingContent ? (
                    <>
                      <Loader2 className="w-3 h-3 animate-spin" />
                      Fetching (30-60s)...
                    </>
                  ) : (
                    <>
                      <RefreshCw className="w-3 h-3" />
                      Load Full Content
                    </>
                  )}
                </button>
              )}
            </div>
            
            {/* Show content error */}
            {contentError && (
              <div className="mb-3 p-3 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg">
                <p className="text-sm text-red-600 dark:text-red-400 flex items-center gap-2">
                  <AlertCircle className="w-4 h-4" />
                  {contentError}
                </p>
              </div>
            )}
            
            {/* Show loaded/existing content */}
            {(signal.content || loadedContent) ? (
              <div className="bg-secondary/50 rounded-lg p-4 text-sm text-foreground whitespace-pre-wrap">
                {loadedContent || signal.content}
              </div>
            ) : (
              <div className="bg-secondary/30 rounded-lg p-6 text-center">
                {isLoadingContent ? (
                  <div className="space-y-2">
                    <Loader2 className="w-6 h-6 animate-spin mx-auto text-primary" />
                    <p className="text-sm text-muted-foreground">
                      Fetching content from {signal.source}...
                    </p>
                    <p className="text-xs text-muted-foreground">
                      This uses browser automation and takes 30-60 seconds
                    </p>
                  </div>
                ) : (
                  <p className="text-sm text-muted-foreground">
                    No content available. Click "Load Full Content" to fetch from the source.
                  </p>
                )}
              </div>
            )}
            
            {/* Show engagement metrics */}
            {(signal.score !== undefined || signal.num_comments !== undefined) && (
              <div className="mt-4 flex items-center gap-4 text-sm text-muted-foreground">
                {signal.score !== undefined && (
                  <span className="flex items-center gap-1.5 px-2 py-1 bg-secondary rounded-lg">
                    <ThumbsUp className="w-4 h-4" />
                    {signal.score} points
                  </span>
                )}
                {signal.num_comments !== undefined && (
                  <span className="flex items-center gap-1.5 px-2 py-1 bg-secondary rounded-lg">
                    <MessageSquare className="w-4 h-4" />
                    {signal.num_comments} comments
                  </span>
                )}
              </div>
            )}
          </div>

          {/* Comments Section - Stored comments */}
          {signal.comments && signal.comments.length > 0 && (
            <div className="mb-6">
              <h3 className="text-sm font-medium text-muted-foreground mb-3 flex items-center gap-2">
                <MessageSquare className="w-4 h-4" />
                Comments ({signal.comments.length})
              </h3>
              <div className="space-y-3">
                {signal.comments.map((comment, idx) => (
                  <div key={idx} className="bg-secondary/40 border border-border/50 rounded-xl p-4">
                    <div className="flex items-center justify-between mb-2">
                      <div className="flex items-center gap-2">
                        <div className="w-7 h-7 rounded-full bg-primary/10 flex items-center justify-center">
                          <User className="w-4 h-4 text-primary" />
                        </div>
                        <span className="font-medium text-foreground text-sm">@{comment.author}</span>
                      </div>
                      <div className="flex items-center gap-2">
                        {comment.score !== undefined && comment.score !== null && (
                          <span className="text-xs text-muted-foreground flex items-center gap-1 px-2 py-0.5 bg-secondary rounded">
                            <ThumbsUp className="w-3 h-3" />
                            {comment.score}
                          </span>
                        )}
                        {comment.posted_ago && (
                          <span className="text-xs text-muted-foreground">
                            {comment.posted_ago}
                          </span>
                        )}
                      </div>
                    </div>
                    <p className="text-sm text-foreground/90 whitespace-pre-wrap leading-relaxed pl-9">
                      {comment.text}
                    </p>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Fallback: Show fetched comments if no stored comments */}
          {(!signal.comments || signal.comments.length === 0) && fetchedData?.top_comments && fetchedData.top_comments.length > 0 && (
            <div className="mb-6">
              <h3 className="text-sm font-medium text-muted-foreground mb-3 flex items-center gap-2">
                <MessageSquare className="w-4 h-4" />
                Comments ({fetchedData.top_comments.length})
              </h3>
              <div className="space-y-3">
                {fetchedData.top_comments.map((comment, idx) => (
                  <div key={idx} className="bg-secondary/40 border border-border/50 rounded-xl p-4">
                    <div className="flex items-center justify-between mb-2">
                      <div className="flex items-center gap-2">
                        <div className="w-7 h-7 rounded-full bg-primary/10 flex items-center justify-center">
                          <User className="w-4 h-4 text-primary" />
                        </div>
                        <span className="font-medium text-foreground text-sm">@{comment.author}</span>
                      </div>
                      {comment.score !== undefined && (
                        <span className="text-xs text-muted-foreground flex items-center gap-1 px-2 py-0.5 bg-secondary rounded">
                          <ThumbsUp className="w-3 h-3" />
                          {comment.score}
                        </span>
                      )}
                    </div>
                    <p className="text-sm text-foreground/90 whitespace-pre-wrap leading-relaxed pl-9">
                      {comment.text}
                    </p>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Pain Points */}
          {signal.pain_points && signal.pain_points.length > 0 && (
            <div className="mb-6">
              <h3 className="text-sm font-medium text-muted-foreground mb-2 flex items-center gap-2">
                <AlertCircle className="w-4 h-4 text-red-500" />
                Pain Points
              </h3>
              <div className="flex flex-wrap gap-2">
                {signal.pain_points.map((point, idx) => (
                  <span 
                    key={idx}
                    className="px-3 py-1.5 bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400 rounded-lg text-sm"
                  >
                    {point}
                  </span>
                ))}
              </div>
            </div>
          )}

          {/* Buying Triggers */}
          {signal.buying_triggers && signal.buying_triggers.length > 0 && (
            <div className="mb-6">
              <h3 className="text-sm font-medium text-muted-foreground mb-2 flex items-center gap-2">
                <TrendingUp className="w-4 h-4 text-green-500" />
                Buying Triggers
              </h3>
              <div className="flex flex-wrap gap-2">
                {signal.buying_triggers.map((trigger, idx) => (
                  <span 
                    key={idx}
                    className="px-3 py-1.5 bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400 rounded-lg text-sm"
                  >
                    {trigger}
                  </span>
                ))}
              </div>
            </div>
          )}

          {/* AI Analysis Insights */}
          <div className="mb-6">
            <InsightsPanel signalId={signal.id} />
          </div>

          {/* Lead status */}
          {signal.lead_id && (
            <div className="mb-6 p-4 bg-green-50 dark:bg-green-900/20 border border-green-200 dark:border-green-800 rounded-lg">
              <div className="flex items-center gap-2 text-green-700 dark:text-green-400">
                <UserPlus className="w-5 h-5" />
                <span className="font-medium">Converted to Lead</span>
              </div>
              <p className="text-sm text-green-600 dark:text-green-500 mt-1">
                This signal has been converted to a lead for follow-up.
              </p>
            </div>
          )}

          {/* Auto-convert error */}
          {autoConvertError && (
            <div className="mb-6 p-4 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg">
              <div className="flex items-center gap-2 text-red-700 dark:text-red-400">
                <AlertCircle className="w-5 h-5" />
                <span className="font-medium">Conversion Failed</span>
              </div>
              <p className="text-sm text-red-600 dark:text-red-500 mt-1">
                {autoConvertError}
              </p>
            </div>
          )}
        </div>

        {/* Footer Actions */}
        <div className="flex items-center justify-between p-6 border-t border-border bg-secondary/30">
          <div className="flex items-center gap-2">
            {sourceUrl && (
              <a
                href={sourceUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="flex items-center gap-2 px-4 py-2 bg-secondary hover:bg-secondary/80 rounded-lg text-sm font-medium transition-colors"
              >
                <ExternalLink className="w-4 h-4" />
                View Original Post
              </a>
            )}
          </div>
          
          <div className="flex items-center gap-2">
            {!signal.lead_id && (
              <>
                {onDismiss && (
                  <button
                    onClick={() => {
                      onDismiss(signal.id);
                      onClose();
                    }}
                    className="flex items-center gap-2 px-4 py-2 hover:bg-red-100 dark:hover:bg-red-900/30 text-red-600 rounded-lg text-sm font-medium transition-colors"
                  >
                    <XCircle className="w-4 h-4" />
                    Dismiss
                  </button>
                )}
                {onQualify && signal.stage !== 'qualified' && (
                  <button
                    onClick={() => {
                      onQualify(signal.id);
                      onClose();
                    }}
                    className="flex items-center gap-2 px-4 py-2 hover:bg-green-100 dark:hover:bg-green-900/30 text-green-600 rounded-lg text-sm font-medium transition-colors"
                  >
                    <CheckCircle2 className="w-4 h-4" />
                    Qualify
                  </button>
                )}
                {onUnqualify && signal.stage === 'qualified' && (
                  <button
                    onClick={() => {
                      onUnqualify(signal.id);
                      onClose();
                    }}
                    className="flex items-center gap-2 px-4 py-2 hover:bg-amber-100 dark:hover:bg-amber-900/30 text-amber-600 rounded-lg text-sm font-medium transition-colors"
                  >
                    <RotateCcw className="w-4 h-4" />
                    Unqualify
                  </button>
                )}
                {canAutoConvert && onAutoConvert && (
                  <button
                    onClick={handleAutoConvert}
                    disabled={isAutoConverting}
                    className={cn(
                      "flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition-colors",
                      isAutoConverting
                        ? "bg-blue-100 text-blue-600 dark:bg-blue-900/30"
                        : "bg-gradient-to-r from-blue-500 to-cyan-500 text-white hover:from-blue-600 hover:to-cyan-600"
                    )}
                  >
                    {isAutoConverting ? (
                      <Loader2 className="w-4 h-4 animate-spin" />
                    ) : (
                      <Sparkles className="w-4 h-4" />
                    )}
                    {isAutoConverting ? 'Converting...' : 'Auto-Convert to Lead'}
                  </button>
                )}
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
