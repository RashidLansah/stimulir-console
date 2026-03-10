/**
 * InsightsPanel - Display AI analysis insights for demand signals
 *
 * Shows:
 * - Intent score with visual indicator
 * - Recommended action (respond, qualify, monitor, ignore)
 * - Pain points matched to ICP
 * - Draft response (if generated)
 * - Competitor mentions
 * - Content opportunities
 */
import { useState, useEffect } from 'react';
import { cn } from '@/lib/utils';
import {
  Brain,
  Zap,
  MessageSquare,
  Target,
  AlertTriangle,
  Lightbulb,
  Copy,
  Check,
  ChevronDown,
  ChevronUp,
  Loader2,
  RefreshCw,
} from 'lucide-react';
import apiClient from '@/lib/api/client';

interface PainPoint {
  pain: string;
  matched_trigger: string | null;
  severity: string;
  icp_match: boolean;
}

interface CompetitorMention {
  competitor: string;
  sentiment: string;
  context: string | null;
  positioning_advice: string | null;
}

interface ContentOpportunity {
  topic: string;
  format: string;
  urgency: string;
  seed_content?: string;
  target_keywords?: string[];
}

interface Insight {
  id: string;
  signal_id: string;
  intent_score: number;
  recommended_action: string;
  action_rationale: string | null;
  pain_points: PainPoint[];
  suggested_response: string | null;
  response_platform: string | null;
  response_rationale: string | null;
  competitor_mentions: CompetitorMention[];
  content_opportunities: ContentOpportunity[];
  trend_tags: string[];
  playbook_used: boolean;
  model_used: string | null;
  analysis_duration_ms: number | null;
  status: string;
  created_at: string;
}

interface InsightsPanelProps {
  signalId: string;
  className?: string;
  onTriggerAnalysis?: () => void;
}

const ACTION_COLORS: Record<string, { bg: string; text: string; label: string }> = {
  respond: { bg: 'bg-green-100 dark:bg-green-900/30', text: 'text-green-700 dark:text-green-400', label: 'Respond' },
  qualify: { bg: 'bg-blue-100 dark:bg-blue-900/30', text: 'text-blue-700 dark:text-blue-400', label: 'Qualify' },
  monitor: { bg: 'bg-yellow-100 dark:bg-yellow-900/30', text: 'text-yellow-700 dark:text-yellow-400', label: 'Monitor' },
  ignore: { bg: 'bg-gray-100 dark:bg-gray-900/30', text: 'text-gray-700 dark:text-gray-400', label: 'Ignore' },
};

const SEVERITY_COLORS: Record<string, string> = {
  critical: 'bg-red-500',
  high: 'bg-orange-500',
  medium: 'bg-yellow-500',
  low: 'bg-green-500',
};

export function InsightsPanel({ signalId, className, onTriggerAnalysis }: InsightsPanelProps) {
  const [insight, setInsight] = useState<Insight | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);

  useEffect(() => {
    fetchInsight();
  }, [signalId]);

  const fetchInsight = async () => {
    setLoading(true);
    setError(null);
    try {
      const response = await apiClient.get(`/api/v1/growth/signals/${signalId}/insight`);
      setInsight(response.data);
    } catch (err: any) {
      if (err.response?.status === 404) {
        setInsight(null); // No insight yet
      } else {
        setError('Failed to load insight');
      }
    } finally {
      setLoading(false);
    }
  };

  const handleTriggerAnalysis = async () => {
    setAnalyzing(true);
    try {
      const response = await apiClient.post('/api/v1/growth/insights/analyze', {
        signal_ids: [signalId],
        mode: 'inline',
      });
      if (response?.data?.success === false) {
        throw new Error(response?.data?.message || 'Failed to analyze signal');
      }
      // Poll for result
      setTimeout(fetchInsight, 3000);
      onTriggerAnalysis?.();
    } catch (err) {
      setError('Failed to trigger analysis');
    } finally {
      setAnalyzing(false);
    }
  };

  const copyResponse = async () => {
    if (insight?.suggested_response) {
      await navigator.clipboard.writeText(insight.suggested_response);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  };

  if (loading) {
    return (
      <div className={cn("flex items-center justify-center p-4", className)}>
        <Loader2 className="w-5 h-5 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (!insight) {
    return (
      <div className={cn("border border-dashed border-border rounded-lg p-4", className)}>
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 text-muted-foreground">
            <Brain className="w-4 h-4" />
            <span className="text-sm">No AI analysis yet</span>
          </div>
          <button
            onClick={handleTriggerAnalysis}
            disabled={analyzing}
            className="flex items-center gap-1.5 px-3 py-1.5 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:bg-primary/90 disabled:opacity-50"
          >
            {analyzing ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <Brain className="w-4 h-4" />
            )}
            {analyzing ? 'Analyzing...' : 'Analyze'}
          </button>
        </div>
      </div>
    );
  }

  const actionConfig = ACTION_COLORS[insight.recommended_action] || ACTION_COLORS.monitor;

  return (
    <div className={cn("border border-border rounded-lg overflow-hidden", className)}>
      {/* Header - Always visible */}
      <div
        className="flex items-center justify-between p-3 bg-card border border-border rounded-lg cursor-pointer hover:bg-secondary/60 transition-colors"
        onClick={() => setExpanded(!expanded)}
      >
        <div className="flex items-center gap-3">
          <Brain className="w-4 h-4 text-amber-500" />

          {/* Intent Score */}
          <div className="flex items-center gap-1.5">
            <Zap className={cn(
              "w-4 h-4",
              insight.intent_score >= 70 ? "text-green-500" :
              insight.intent_score >= 40 ? "text-yellow-500" : "text-gray-400"
            )} />
            <span className="text-sm font-semibold">{insight.intent_score}</span>
          </div>

          {/* Recommended Action */}
          <span className={cn(
            "px-2 py-0.5 rounded text-xs font-medium",
            actionConfig.bg, actionConfig.text
          )}>
            {actionConfig.label}
          </span>

          {/* Pain points count */}
          {insight.pain_points.length > 0 && (
            <span className="text-xs text-muted-foreground">
              {insight.pain_points.length} pain point{insight.pain_points.length !== 1 ? 's' : ''}
            </span>
          )}
        </div>

        <div className="flex items-center gap-2">
          {insight.playbook_used && (
            <span className="text-xs text-muted-foreground">Playbook-enhanced</span>
          )}
          {expanded ? (
            <ChevronUp className="w-4 h-4 text-muted-foreground" />
          ) : (
            <ChevronDown className="w-4 h-4 text-muted-foreground" />
          )}
        </div>
      </div>

      {/* Expanded Content */}
      {expanded && (
        <div className="p-4 space-y-4 border-t border-border">
          {/* Action Rationale */}
          {insight.action_rationale && (
            <div className="text-sm text-muted-foreground">
              <strong>Why {actionConfig.label}:</strong> {insight.action_rationale}
            </div>
          )}

          {/* Pain Points */}
          {insight.pain_points.length > 0 && (
            <div>
              <h4 className="flex items-center gap-1.5 text-sm font-medium mb-2">
                <Target className="w-4 h-4 text-red-500" />
                Pain Points
              </h4>
              <div className="space-y-2">
                {insight.pain_points.map((pp, idx) => (
                  <div key={idx} className="flex items-start gap-2 text-sm">
                    <div className={cn(
                      "w-2 h-2 rounded-full mt-1.5 flex-shrink-0",
                      SEVERITY_COLORS[pp.severity] || SEVERITY_COLORS.medium
                    )} />
                    <div>
                      <span>{pp.pain}</span>
                      {pp.matched_trigger && (
                        <span className="ml-2 px-1.5 py-0.5 bg-primary/10 text-primary rounded text-xs">
                          Matches: {pp.matched_trigger}
                        </span>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Draft Response */}
          {insight.suggested_response && (
            <div>
              <div className="flex items-center justify-between mb-2">
                <h4 className="flex items-center gap-1.5 text-sm font-medium">
                  <MessageSquare className="w-4 h-4 text-blue-500" />
                  Draft Response
                </h4>
                <button
                  onClick={copyResponse}
                  className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
                >
                  {copied ? (
                    <>
                      <Check className="w-3 h-3 text-green-500" />
                      Copied!
                    </>
                  ) : (
                    <>
                      <Copy className="w-3 h-3" />
                      Copy
                    </>
                  )}
                </button>
              </div>
              <div className="p-3 bg-secondary/50 rounded-lg text-sm whitespace-pre-wrap">
                {insight.suggested_response}
              </div>
              {insight.response_rationale && (
                <p className="mt-2 text-xs text-muted-foreground italic">
                  {insight.response_rationale}
                </p>
              )}
            </div>
          )}

          {/* Competitor Mentions */}
          {insight.competitor_mentions.length > 0 && (
            <div>
              <h4 className="flex items-center gap-1.5 text-sm font-medium mb-2">
                <AlertTriangle className="w-4 h-4 text-orange-500" />
                Competitor Mentions
              </h4>
              <div className="space-y-2">
                {insight.competitor_mentions.map((cm, idx) => (
                  <div key={idx} className="p-2 bg-card border border-border rounded text-sm">
                    <div className="flex items-center gap-2 mb-1">
                      <span className="font-medium">{cm.competitor}</span>
                      <span className={cn(
                        "px-1.5 py-0.5 rounded text-xs border bg-white dark:bg-card",
                        cm.sentiment === 'positive' ? "bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400" :
                        cm.sentiment === 'negative' ? "bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400" :
                        "text-slate-700 border-slate-300 dark:text-slate-300 dark:border-slate-700"
                      )}>
                        {cm.sentiment}
                      </span>
                    </div>
                    {cm.positioning_advice && (
                      <p className="text-muted-foreground text-xs">
                        <strong>Positioning:</strong> {cm.positioning_advice}
                      </p>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Content Opportunities */}
          {insight.content_opportunities.length > 0 && (
            <div>
              <h4 className="flex items-center gap-1.5 text-sm font-medium mb-2">
                <Lightbulb className="w-4 h-4 text-yellow-500" />
                Content Opportunities
              </h4>
              <div className="space-y-2">
                {insight.content_opportunities.map((co, idx) => (
                  <div key={idx} className="flex items-center gap-2 text-sm">
                    <span className="px-1.5 py-0.5 bg-secondary rounded text-xs uppercase">
                      {co.format.replace('_', ' ')}
                    </span>
                    <span>{co.topic}</span>
                    <span className={cn(
                      "px-1.5 py-0.5 rounded text-xs border bg-white dark:bg-card",
                      co.urgency === 'high' ? "text-red-700 border-red-300 dark:text-red-300 dark:border-red-700" :
                      co.urgency === 'medium' ? "text-amber-700 border-amber-300 dark:text-amber-300 dark:border-amber-700" :
                      "text-slate-700 border-slate-300 dark:text-slate-300 dark:border-slate-700"
                    )}>
                      {co.urgency}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Trend Tags */}
          {insight.trend_tags.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {insight.trend_tags.map((tag, idx) => (
                <span
                  key={idx}
                  className="px-2 py-0.5 bg-primary/10 text-primary rounded-full text-xs"
                >
                  #{tag}
                </span>
              ))}
            </div>
          )}

          {/* Metadata */}
          <div className="flex items-center justify-between text-xs text-muted-foreground pt-2 border-t border-border">
            <span>
              Analyzed {new Date(insight.created_at).toLocaleString()}
              {insight.analysis_duration_ms && ` (${(insight.analysis_duration_ms / 1000).toFixed(1)}s)`}
            </span>
            <button
              onClick={(e) => { e.stopPropagation(); handleTriggerAnalysis(); }}
              disabled={analyzing}
              className="flex items-center gap-1 hover:text-foreground"
            >
              <RefreshCw className={cn("w-3 h-3", analyzing && "animate-spin")} />
              Re-analyze
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

export default InsightsPanel;
