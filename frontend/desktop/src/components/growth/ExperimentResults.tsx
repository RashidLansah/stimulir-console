import React, { useState } from 'react';
import { cn } from '@/lib/utils';
import {
  X,
  BarChart3,
  Users,
  Globe,
  MessageSquare,
  ThumbsUp,
  ThumbsDown,
  TrendingUp,
  TrendingDown,
  Lightbulb,
  ChevronDown,
  ChevronRight,
  Sparkles,
  Target,
  AlertTriangle,
} from 'lucide-react';
import type { GrowthExperiment, ExperimentResults as ExperimentResultsType } from '@/lib/types/growth';

interface ExperimentResultsProps {
  experiment: GrowthExperiment;
  onClose: () => void;
}

interface AggregateResults {
  total_reactions?: number;
  total_simulations?: number;
  engagement_rate?: number;
  click_rate?: number;
  like_rate?: number;
  dislike_rate?: number;
  comment_rate?: number;
  ignore_rate?: number;
  reply_rate?: number;
  open_rate?: number;
  net_sentiment?: number;
  average_score?: number;
  top_objections?: Array<{ text: string; count: number }>;
  resonant_elements?: Array<{ text: string; count: number }>;
}

interface PlatformResults {
  [platform: string]: {
    engagement_rate?: number;
    click_rate?: number;
    average_score?: number;
    count?: number;
    total?: number;
  };
}

interface RegionResults {
  [region: string]: {
    engagement_rate?: number;
    average_score?: number;
    count?: number;
  };
}

interface PersonaTypeResults {
  [personaType: string]: {
    engagement_rate?: number;
    average_score?: number;
    count?: number;
    top_objections?: Array<{ text: string; count: number }>;
  };
}

interface InterviewResponse {
  persona_type?: string;
  persona_name?: string;
  region?: string;
  platform?: string;
  response?: string;
}

export function ExperimentResults({ experiment, onClose }: ExperimentResultsProps) {
  const [activeTab, setActiveTab] = useState<'overview' | 'platforms' | 'regions' | 'personas' | 'interviews'>('overview');
  const [expandedInsights, setExpandedInsights] = useState(true);
  
  // Get results from experiment - cast to any to access dynamic properties
  const results = (experiment.results || {}) as Record<string, any>;
  const rawResults = ((experiment as any).raw_results || {}) as Record<string, any>;
  
  const aggregate: AggregateResults = rawResults.aggregate || results.aggregate || results || {};
  const byPlatform: PlatformResults = rawResults.by_platform || results.by_platform || {};
  const byRegion: RegionResults = rawResults.by_region || results.by_region || {};
  const byPersonaType: PersonaTypeResults = rawResults.by_persona_type || results.by_persona_type || {};
  const insights: string[] = rawResults.insights || results.insights || results.key_insights || [];
  const interviews: InterviewResponse[] = rawResults.interview_responses || [];
  
  // Format percentage
  const formatPercent = (value?: number) => {
    if (value === undefined || value === null) return '—';
    return `${(value * 100).toFixed(1)}%`;
  };
  
  // Format score
  const formatScore = (value?: number) => {
    if (value === undefined || value === null) return '—';
    return value.toFixed(1);
  };
  
  // Get sentiment color
  const getSentimentColor = (sentiment?: number) => {
    if (sentiment === undefined || sentiment === null) return 'text-muted-foreground';
    if (sentiment > 0.3) return 'text-green-600 dark:text-green-400';
    if (sentiment < -0.2) return 'text-red-600 dark:text-red-400';
    return 'text-amber-600 dark:text-amber-400';
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="bg-card border border-border rounded-xl w-full max-w-4xl max-h-[90vh] overflow-hidden flex flex-col">
        {/* Header */}
        <div className="flex items-center justify-between p-6 border-b border-border">
          <div>
            <h2 className="text-xl font-bold">{experiment.name}</h2>
            <p className="text-sm text-muted-foreground mt-1">
              {experiment.hypothesis}
            </p>
          </div>
          <button
            onClick={onClose}
            className="p-2 hover:bg-secondary rounded-lg transition-colors"
          >
            <X className="w-5 h-5" />
          </button>
        </div>
        
        {/* Tabs */}
        <div className="flex border-b border-border px-6">
          {[
            { id: 'overview', label: 'Overview', icon: BarChart3 },
            { id: 'platforms', label: 'Platforms', icon: Globe },
            { id: 'regions', label: 'Regions', icon: Target },
            { id: 'personas', label: 'Personas', icon: Users },
            { id: 'interviews', label: 'Interviews', icon: MessageSquare },
          ].map((tab) => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id as any)}
              className={cn(
                "flex items-center gap-2 px-4 py-3 text-sm font-medium border-b-2 -mb-px transition-colors",
                activeTab === tab.id
                  ? "border-primary text-primary"
                  : "border-transparent text-muted-foreground hover:text-foreground"
              )}
            >
              <tab.icon className="w-4 h-4" />
              {tab.label}
              {tab.id === 'interviews' && interviews.length > 0 && (
                <span className="px-1.5 py-0.5 bg-primary/10 rounded text-xs">
                  {interviews.length}
                </span>
              )}
            </button>
          ))}
        </div>
        
        {/* Content */}
        <div className="flex-1 overflow-y-auto p-6">
          {/* Overview Tab */}
          {activeTab === 'overview' && (
            <div className="space-y-6">
              {/* Key Metrics */}
              <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
                <MetricCard
                  label="Engagement Rate"
                  value={formatPercent(aggregate.engagement_rate)}
                  icon={<ThumbsUp className="w-5 h-5" />}
                  trend={aggregate.engagement_rate && aggregate.engagement_rate > 0.2 ? 'up' : 'down'}
                />
                <MetricCard
                  label="Like Rate"
                  value={formatPercent(aggregate.like_rate || aggregate.open_rate)}
                  icon={<ThumbsUp className="w-5 h-5 text-green-500" />}
                />
                <MetricCard
                  label="Dislike/Ignore Rate"
                  value={formatPercent(aggregate.dislike_rate || aggregate.ignore_rate)}
                  icon={<ThumbsDown className="w-5 h-5 text-red-500" />}
                />
                <MetricCard
                  label="Net Sentiment"
                  value={formatScore(aggregate.net_sentiment || aggregate.average_score)}
                  icon={<BarChart3 className="w-5 h-5" />}
                  className={getSentimentColor(aggregate.net_sentiment)}
                />
              </div>
              
              {/* Additional Metrics */}
              <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
                <MetricCard
                  label="Total Simulations"
                  value={aggregate.total_reactions?.toString() || aggregate.total_simulations?.toString() || '—'}
                  icon={<Users className="w-5 h-5" />}
                />
                <MetricCard
                  label="Comment/Reply Rate"
                  value={formatPercent(aggregate.comment_rate || aggregate.reply_rate)}
                  icon={<MessageSquare className="w-5 h-5" />}
                />
                <MetricCard
                  label="Click Rate"
                  value={formatPercent(aggregate.click_rate)}
                  icon={<Target className="w-5 h-5" />}
                />
                <MetricCard
                  label="Avg Score"
                  value={formatScore(aggregate.average_score)}
                  icon={<Sparkles className="w-5 h-5" />}
                />
              </div>
              
              {/* Insights */}
              {insights.length > 0 && (
                <div className="bg-secondary/30 rounded-xl p-4">
                  <button
                    onClick={() => setExpandedInsights(!expandedInsights)}
                    className="flex items-center justify-between w-full"
                  >
                    <div className="flex items-center gap-2">
                      <Lightbulb className="w-5 h-5 text-amber-500" />
                      <h3 className="font-semibold">Key Insights</h3>
                      <span className="text-xs text-muted-foreground">({insights.length})</span>
                    </div>
                    {expandedInsights ? (
                      <ChevronDown className="w-4 h-4" />
                    ) : (
                      <ChevronRight className="w-4 h-4" />
                    )}
                  </button>
                  {expandedInsights && (
                    <ul className="mt-4 space-y-3">
                      {insights.map((insight, i) => (
                        <li key={i} className="flex items-start gap-3 text-sm">
                          <div className="p-1 bg-amber-100 dark:bg-amber-900/30 rounded mt-0.5">
                            <Sparkles className="w-3 h-3 text-amber-600 dark:text-amber-400" />
                          </div>
                          <span>{insight}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
              
              {/* Top Objections */}
              {aggregate.top_objections && aggregate.top_objections.length > 0 && (
                <div className="bg-red-50 dark:bg-red-950/20 rounded-xl p-4">
                  <div className="flex items-center gap-2 mb-3">
                    <AlertTriangle className="w-5 h-5 text-red-500" />
                    <h3 className="font-semibold">Top Objections</h3>
                  </div>
                  <div className="space-y-2">
                    {aggregate.top_objections.slice(0, 5).map((obj, i) => (
                      <div key={i} className="flex items-center justify-between text-sm">
                        <span className="text-red-700 dark:text-red-300">"{obj.text}"</span>
                        <span className="text-muted-foreground">{obj.count}x</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
              
              {/* Resonant Elements */}
              {aggregate.resonant_elements && aggregate.resonant_elements.length > 0 && (
                <div className="bg-green-50 dark:bg-green-950/20 rounded-xl p-4">
                  <div className="flex items-center gap-2 mb-3">
                    <ThumbsUp className="w-5 h-5 text-green-500" />
                    <h3 className="font-semibold">What Resonated</h3>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {aggregate.resonant_elements.slice(0, 8).map((el, i) => (
                      <span
                        key={i}
                        className="px-3 py-1.5 bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-300 rounded-full text-sm"
                      >
                        {el.text} ({el.count})
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
          
          {/* Platforms Tab */}
          {activeTab === 'platforms' && (
            <div className="space-y-4">
              {Object.keys(byPlatform).length > 0 ? (
                Object.entries(byPlatform).map(([platform, data]) => (
                  <div key={platform} className="bg-secondary/30 rounded-xl p-4">
                    <div className="flex items-center justify-between mb-4">
                      <h3 className="font-semibold capitalize">{platform}</h3>
                      <span className="text-sm text-muted-foreground">
                        {data.count || data.total} simulations
                      </span>
                    </div>
                    <div className="grid grid-cols-3 gap-4">
                      <div className="text-center">
                        <div className="text-2xl font-bold">{formatPercent(data.engagement_rate)}</div>
                        <div className="text-xs text-muted-foreground">Engagement</div>
                      </div>
                      <div className="text-center">
                        <div className="text-2xl font-bold">{formatPercent(data.click_rate)}</div>
                        <div className="text-xs text-muted-foreground">Clicks</div>
                      </div>
                      <div className="text-center">
                        <div className="text-2xl font-bold">{formatScore(data.average_score)}</div>
                        <div className="text-xs text-muted-foreground">Avg Score</div>
                      </div>
                    </div>
                  </div>
                ))
              ) : (
                <div className="text-center py-12 text-muted-foreground">
                  No platform breakdown available
                </div>
              )}
            </div>
          )}
          
          {/* Regions Tab */}
          {activeTab === 'regions' && (
            <div className="space-y-4">
              {Object.keys(byRegion).length > 0 ? (
                Object.entries(byRegion).map(([region, data]) => (
                  <div key={region} className="bg-secondary/30 rounded-xl p-4">
                    <div className="flex items-center justify-between mb-4">
                      <h3 className="font-semibold capitalize">{region.replace('_', ' ')}</h3>
                      <span className="text-sm text-muted-foreground">
                        {data.count} simulations
                      </span>
                    </div>
                    <div className="grid grid-cols-2 gap-4">
                      <div className="text-center">
                        <div className="text-2xl font-bold">{formatPercent(data.engagement_rate)}</div>
                        <div className="text-xs text-muted-foreground">Engagement Rate</div>
                      </div>
                      <div className="text-center">
                        <div className="text-2xl font-bold">{formatScore(data.average_score)}</div>
                        <div className="text-xs text-muted-foreground">Avg Score</div>
                      </div>
                    </div>
                  </div>
                ))
              ) : (
                <div className="text-center py-12 text-muted-foreground">
                  No regional breakdown available
                </div>
              )}
            </div>
          )}
          
          {/* Personas Tab */}
          {activeTab === 'personas' && (
            <div className="space-y-4">
              {Object.keys(byPersonaType).length > 0 ? (
                Object.entries(byPersonaType).map(([personaType, data]) => (
                  <div key={personaType} className="bg-secondary/30 rounded-xl p-4">
                    <div className="flex items-center justify-between mb-4">
                      <h3 className="font-semibold uppercase">{personaType}</h3>
                      <span className="text-sm text-muted-foreground">
                        {data.count} simulations
                      </span>
                    </div>
                    <div className="grid grid-cols-2 gap-4 mb-4">
                      <div className="text-center">
                        <div className="text-2xl font-bold">{formatPercent(data.engagement_rate)}</div>
                        <div className="text-xs text-muted-foreground">Engagement Rate</div>
                      </div>
                      <div className="text-center">
                        <div className="text-2xl font-bold">{formatScore(data.average_score)}</div>
                        <div className="text-xs text-muted-foreground">Avg Score</div>
                      </div>
                    </div>
                    {data.top_objections && data.top_objections.length > 0 && (
                      <div className="pt-3 border-t border-border">
                        <div className="text-xs text-muted-foreground mb-2">Top Objections:</div>
                        <div className="flex flex-wrap gap-2">
                          {data.top_objections.slice(0, 3).map((obj, i) => (
                            <span key={i} className="text-xs px-2 py-1 bg-red-100 dark:bg-red-900/30 text-red-700 dark:text-red-300 rounded">
                              {obj.text}
                            </span>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                ))
              ) : (
                <div className="text-center py-12 text-muted-foreground">
                  No persona breakdown available
                </div>
              )}
            </div>
          )}
          
          {/* Interviews Tab */}
          {activeTab === 'interviews' && (
            <div className="space-y-4">
              {interviews.length > 0 ? (
                interviews.map((interview, i) => (
                  <div key={i} className="bg-secondary/30 rounded-xl p-4">
                    <div className="flex items-center gap-3 mb-3">
                      <div className="p-2 bg-primary/10 rounded-full">
                        <Users className="w-4 h-4 text-primary" />
                      </div>
                      <div>
                        <div className="font-medium">{interview.persona_name || 'Anonymous'}</div>
                        <div className="text-xs text-muted-foreground">
                          {interview.persona_type?.toUpperCase()} • {interview.region?.replace('_', ' ')} • {interview.platform}
                        </div>
                      </div>
                    </div>
                    <blockquote className="text-sm italic border-l-2 border-primary/30 pl-4 py-2 bg-background/50 rounded-r-lg">
                      "{interview.response || 'No response recorded'}"
                    </blockquote>
                  </div>
                ))
              ) : (
                <div className="text-center py-12 text-muted-foreground">
                  <MessageSquare className="w-12 h-12 mx-auto mb-3 opacity-30" />
                  <p>No interview responses available</p>
                  <p className="text-xs mt-1">Interviews are collected during the final simulation round</p>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

// Metric Card Component
interface MetricCardProps {
  label: string;
  value: string;
  icon: React.ReactNode;
  trend?: 'up' | 'down';
  className?: string;
}

function MetricCard({ label, value, icon, trend, className }: MetricCardProps) {
  return (
    <div className="bg-secondary/30 rounded-xl p-4">
      <div className="flex items-center justify-between mb-2">
        <span className="text-muted-foreground">{icon}</span>
        {trend && (
          trend === 'up' ? (
            <TrendingUp className="w-4 h-4 text-green-500" />
          ) : (
            <TrendingDown className="w-4 h-4 text-red-500" />
          )
        )}
      </div>
      <div className={cn("text-2xl font-bold", className)}>{value}</div>
      <div className="text-xs text-muted-foreground">{label}</div>
    </div>
  );
}
