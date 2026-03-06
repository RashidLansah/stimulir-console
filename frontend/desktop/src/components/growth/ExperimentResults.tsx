import React, { useEffect, useRef, useState } from 'react';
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
import type { GrowthExperiment } from '@/lib/types/growth';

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
    aggregate?: {
      engagement_rate?: number;
      click_rate?: number;
      average_score?: number;
    };
    engagement_rate?: number;
    click_rate?: number;
    average_score?: number;
    count?: number;
    total?: number;
    agent_count?: number;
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

const DETAILS_HYPOTHESIS_PREVIEW_CHARS = 240;

function getHypothesisPreview(text: string, limit = DETAILS_HYPOTHESIS_PREVIEW_CHARS): { text: string; truncated: boolean } {
  const normalized = String(text || '').replace(/\s+/g, ' ').trim();
  if (!normalized) {
    return { text: '', truncated: false };
  }
  if (normalized.length <= limit) {
    return { text: normalized, truncated: false };
  }
  return { text: `${normalized.slice(0, limit).trimEnd()}…`, truncated: true };
}

export function ExperimentResults({ experiment, onClose }: ExperimentResultsProps) {
  const [activeTab, setActiveTab] = useState<'overview' | 'platforms' | 'regions' | 'personas' | 'interviews' | 'performance' | 'society'>('overview');
  const [expandedInsights, setExpandedInsights] = useState(true);
  const [expandedHypothesis, setExpandedHypothesis] = useState(false);
  const [viewBox, setViewBox] = useState({ x: 0, y: 0, w: 100, h: 100 });
  const [hoveredNode, setHoveredNode] = useState<any>(null);
  const [hoverPos, setHoverPos] = useState({ x: 0, y: 0 });
  const dragRef = useRef({ active: false, startX: 0, startY: 0, originX: 0, originY: 0 });
  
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

  const handleZoom = (event: React.WheelEvent<HTMLDivElement>) => {
    event.preventDefault();
    const rect = event.currentTarget.getBoundingClientRect();
    const offsetX = event.clientX - rect.left;
    const offsetY = event.clientY - rect.top;
    const scale = event.deltaY > 0 ? 1.1 : 0.9;

    setViewBox((prev) => {
      const nextW = Math.min(160, Math.max(40, prev.w * scale));
      const nextH = Math.min(160, Math.max(40, prev.h * scale));
      const mx = prev.x + (offsetX / rect.width) * prev.w;
      const my = prev.y + (offsetY / rect.height) * prev.h;
      return {
        x: mx - (offsetX / rect.width) * nextW,
        y: my - (offsetY / rect.height) * nextH,
        w: nextW,
        h: nextH,
      };
    });
  };

  const handlePanStart = (event: React.MouseEvent<HTMLDivElement>) => {
    dragRef.current = {
      active: true,
      startX: event.clientX,
      startY: event.clientY,
      originX: viewBox.x,
      originY: viewBox.y,
    };
  };

  const handlePanMove = (event: React.MouseEvent<HTMLDivElement>) => {
    if (!dragRef.current.active) return;
    const dx = ((event.clientX - dragRef.current.startX) / event.currentTarget.clientWidth) * viewBox.w;
    const dy = ((event.clientY - dragRef.current.startY) / event.currentTarget.clientHeight) * viewBox.h;
    setViewBox((prev) => ({
      ...prev,
      x: dragRef.current.originX - dx,
      y: dragRef.current.originY - dy,
    }));
  };

  const handlePanEnd = () => {
    dragRef.current.active = false;
  };

  const handleHoverMove = (event: React.MouseEvent<HTMLDivElement>) => {
    const rect = event.currentTarget.getBoundingClientRect();
    setHoverPos({ x: event.clientX - rect.left, y: event.clientY - rect.top });
  };

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' || event.key === 'Esc') {
        onClose();
      }
    };
    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [onClose]);

  useEffect(() => {
    setExpandedHypothesis(false);
  }, [experiment.id]);

  const hypothesisSource = experiment.hypothesis || experiment.description || 'No hypothesis provided';
  const hypothesisPreview = getHypothesisPreview(hypothesisSource);
  const displayedHypothesis = expandedHypothesis ? hypothesisSource : hypothesisPreview.text;

  return (
    <div
      data-sim-results-overlay="true"
      className="fixed inset-0 z-50 bg-transparent flex items-center justify-center p-4"
      onMouseDown={(event) => {
        event.stopPropagation();
        if (event.target === event.currentTarget) {
          onClose();
        }
      }}
    >
      <div
        className="bg-card border border-border rounded-xl shadow-2xl w-full max-w-4xl max-h-[90vh] overflow-hidden flex flex-col"
        onMouseDown={(event) => event.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between p-6 border-b border-border">
          <div className="min-w-0 flex-1 pr-3">
            <h2 className="text-xl font-bold">{experiment.name}</h2>
            <div
              className={cn(
                "text-sm text-muted-foreground mt-1 whitespace-pre-wrap break-words",
                expandedHypothesis && "max-h-28 overflow-y-auto pr-1"
              )}
            >
              {displayedHypothesis}
            </div>
            {hypothesisPreview.truncated && (
              <button
                type="button"
                onClick={() => setExpandedHypothesis((current) => !current)}
                className="mt-1 text-xs font-medium text-primary hover:text-primary/80 transition-colors"
              >
                {expandedHypothesis ? 'Collapse' : 'Expand'}
              </button>
            )}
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
            { id: 'performance', label: 'Performance', icon: TrendingUp },
            { id: 'society', label: 'Society', icon: Sparkles },
            { id: 'interviews', label: 'Interviews', icon: MessageSquare },
          ].map((tab) => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id as any)}
              className={cn(
                "flex items-center gap-2 px-4 py-3 text-sm font-medium border-b-2 -mb-px transition-colors",
                activeTab === tab.id
                  ? "border-primary text-primary"
                  : "border-transparent text-foreground/75 hover:text-foreground"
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
        <div className="flex-1 overflow-y-auto p-6 [overscroll-behavior:contain]">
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
                <div className="bg-card border border-border rounded-xl p-4">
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
                          <div className="p-1 bg-card border border-amber-300/70 dark:border-amber-700/70 rounded mt-0.5">
                            <Sparkles className="w-3 h-3 text-amber-700 dark:text-amber-300" />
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
                <div className="bg-card border border-red-200 dark:border-red-900/50 rounded-xl p-4">
                  <div className="flex items-center gap-2 mb-3">
                    <AlertTriangle className="w-5 h-5 text-red-500" />
                    <h3 className="font-semibold">Top Objections</h3>
                  </div>
                  <div className="space-y-2">
                    {aggregate.top_objections.slice(0, 5).map((obj, i) => (
                      <div key={i} className="flex items-center justify-between text-sm">
                        <span className="text-foreground">"{obj.text}"</span>
                        <span className="text-foreground/80 font-medium">{obj.count}x</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
              
              {/* Resonant Elements */}
              {aggregate.resonant_elements && aggregate.resonant_elements.length > 0 && (
                <div className="bg-card border border-green-200 dark:border-green-900/50 rounded-xl p-4">
                  <div className="flex items-center gap-2 mb-3">
                    <ThumbsUp className="w-5 h-5 text-green-500" />
                    <h3 className="font-semibold">What Resonated</h3>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {aggregate.resonant_elements.slice(0, 8).map((el, i) => (
                      <span
                        key={i}
                        className="px-3 py-1.5 bg-card border border-green-300/70 dark:border-green-800/70 text-foreground rounded-full text-sm"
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
                  (() => {
                    const metrics = data.aggregate || data;
                    const simulationCount = data.count || data.total || data.agent_count;
                    return (
                      <div key={platform} className="bg-card border border-border rounded-xl p-4">
                        <div className="flex items-center justify-between mb-4">
                          <h3 className="font-semibold capitalize">{platform}</h3>
                          <span className="text-sm text-muted-foreground">
                            {simulationCount || 0} simulations
                          </span>
                        </div>
                        <div className="grid grid-cols-3 gap-4">
                          <div className="text-center">
                            <div className="text-2xl font-bold">{formatPercent(metrics.engagement_rate)}</div>
                            <div className="text-xs text-muted-foreground">Engagement</div>
                          </div>
                          <div className="text-center">
                            <div className="text-2xl font-bold">{formatPercent(metrics.click_rate)}</div>
                            <div className="text-xs text-muted-foreground">Clicks</div>
                          </div>
                          <div className="text-center">
                            <div className="text-2xl font-bold">{formatScore(metrics.average_score)}</div>
                            <div className="text-xs text-muted-foreground">Avg Score</div>
                          </div>
                        </div>
                      </div>
                    );
                  })()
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
                  <div key={region} className="bg-card border border-border rounded-xl p-4">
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
                  <div key={personaType} className="bg-card border border-border rounded-xl p-4">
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
                            <span key={i} className="text-xs px-2 py-1 bg-card text-foreground border border-red-300/70 dark:border-red-800/70 rounded">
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
          {activeTab === 'performance' && (
            <div className="space-y-6">
              {(() => {
                const artifactScores = rawResults.artifact_scores || {};
                const playbookScores = rawResults.playbook_scores || {};
                const artifactList = Object.values(artifactScores) as Array<any>;
                const playbookList = Object.values(playbookScores) as Array<any>;

                return (
                  <>
                    <div>
                      <h3 className="text-sm font-semibold mb-3">Artifact Performance</h3>
                      {artifactList.length > 0 ? (
                        <div className="space-y-3">
                          {artifactList.map((item) => (
                            <div key={item.artifact_id} className="flex items-center gap-4">
                              <div className="flex-1">
                                <div className="text-sm font-medium">{item.artifact_name || 'Untitled artifact'}</div>
                                <div className="text-xs text-muted-foreground">{item.artifact_type}</div>
                              </div>
                              <div className="w-32">
                                <div className="h-2 rounded-full bg-secondary">
                                  <div
                                    className="h-2 rounded-full bg-primary"
                                    style={{ width: `${Math.min(item.score || 0, 100)}%` }}
                                  />
                                </div>
                              </div>
                              <div className="text-sm font-semibold w-12 text-right">{item.score ?? '—'}</div>
                            </div>
                          ))}
                        </div>
                      ) : (
                        <div className="text-sm text-muted-foreground">No artifact scores yet.</div>
                      )}
                    </div>

                    <div>
                      <h3 className="text-sm font-semibold mb-3">Playbook Performance</h3>
                      {playbookList.length > 0 ? (
                        <div className="space-y-3">
                          {playbookList.map((item) => (
                            <div key={item.playbook_id} className="flex items-center gap-4">
                              <div className="flex-1">
                                <div className="text-sm font-medium">{item.playbook_name || item.playbook_id}</div>
                                <div className="text-xs text-muted-foreground">{item.count || 0} artifacts</div>
                              </div>
                              <div className="w-32">
                                <div className="h-2 rounded-full bg-secondary">
                                  <div
                                    className="h-2 rounded-full bg-amber-500"
                                    style={{ width: `${Math.min(item.score || 0, 100)}%` }}
                                  />
                                </div>
                              </div>
                              <div className="text-sm font-semibold w-12 text-right">{item.score ?? '—'}</div>
                            </div>
                          ))}
                        </div>
                      ) : (
                        <div className="text-sm text-muted-foreground">No playbook scores yet.</div>
                      )}
                    </div>
                  </>
                );
              })()}
            </div>
          )}

          {activeTab === 'society' && (
            <div className="grid gap-6 lg:grid-cols-[2fr_1fr]">
              {(() => {
                const society = rawResults.society_snapshot || results.society_snapshot || {};
                const nodes = society.nodes || [];
                const edges = society.edges || [];
                const attention = society.attention || {};
                const leadOutcomes = rawResults.lead_outcomes || results.lead_outcomes || [];
                const impact = society.impact_score ?? '—';

                return (
                  <>
                    <div className="bg-card rounded-xl p-4 border border-border">
                      <div className="flex items-center justify-between mb-4">
                        <div>
                          <div className="text-sm font-semibold">Society Graph</div>
                          <div className="text-xs text-muted-foreground">{nodes.length} personas • {edges.length} links</div>
                        </div>
                        <div className="text-sm font-semibold">Impact {impact}</div>
                      </div>
                      <div
                        className="relative w-full aspect-[16/9] bg-card border border-border rounded-lg overflow-hidden"
                        onWheel={handleZoom}
                        onMouseDown={handlePanStart}
                        onMouseMove={(event) => {
                          handlePanMove(event);
                          if (hoveredNode) {
                            handleHoverMove(event);
                          }
                        }}
                        onMouseUp={handlePanEnd}
                        onMouseLeave={() => {
                          handlePanEnd();
                          setHoveredNode(null);
                        }}
                      >
                        <svg viewBox={`${viewBox.x} ${viewBox.y} ${viewBox.w} ${viewBox.h}`} className="absolute inset-0 w-full h-full">
                          <g stroke="rgba(148,163,184,0.25)" strokeWidth="0.2">
                            {edges.slice(0, 500).map((edge: any, idx: number) => {
                              const source = nodes.find((node: any) => node.id === edge.source);
                              const target = nodes.find((node: any) => node.id === edge.target);
                              if (!source || !target) return null;
                              return (
                                <line
                                  key={`${edge.source}-${edge.target}-${idx}`}
                                  x1={source.x}
                                  y1={source.y}
                                  x2={target.x}
                                  y2={target.y}
                                />
                              );
                            })}
                          </g>
                          <g>
                            {nodes.map((node: any) => {
                              const color = node.attention_state === 'full'
                                ? '#22c55e'
                                : node.attention_state === 'partial'
                                  ? '#f59e0b'
                                  : '#94a3b8';
                              return (
                                <circle
                                  key={node.id}
                                  cx={node.x}
                                  cy={node.y}
                                  r={node.size || 2}
                                  fill={color}
                                  opacity={0.9}
                                  onMouseEnter={(event) => {
                                    setHoveredNode(node);
                                    const rect = (event.currentTarget.ownerSVGElement as SVGSVGElement).getBoundingClientRect();
                                    setHoverPos({ x: event.clientX - rect.left, y: event.clientY - rect.top });
                                  }}
                                  onMouseLeave={() => setHoveredNode(null)}
                                >
                                  <title>{`${node.persona_type || 'persona'} • ${node.attention_state}`}</title>
                                </circle>
                              );
                            })}
                          </g>
                        </svg>
                        {hoveredNode && (
                          <div
                            className="absolute bg-card text-foreground text-xs rounded-md px-3 py-2 border border-border shadow-lg"
                            style={{
                              left: Math.min(hoverPos.x + 12, 260),
                              top: Math.max(hoverPos.y - 8, 8),
                            }}
                          >
                            <div className="font-semibold capitalize">{(hoveredNode.persona_type || 'persona').replace('_', ' ')}</div>
                            <div className="text-muted-foreground">Attention: {hoveredNode.attention_state}</div>
                          </div>
                        )}
                      </div>
                    </div>

                    <div className="space-y-4">
                      <div className="bg-card border border-border rounded-xl p-4">
                        <div className="text-sm font-semibold mb-3">Attention Mix</div>
                        {['full', 'partial', 'ignore'].map((key) => (
                          <div key={key} className="flex items-center gap-3 mb-2">
                            <div className="w-16 text-xs uppercase text-muted-foreground">{key}</div>
                            <div className="flex-1 h-2 bg-secondary rounded-full">
                              <div
                                className={cn(
                                  "h-2 rounded-full",
                                  key === 'full' ? 'bg-green-500' : key === 'partial' ? 'bg-amber-500' : 'bg-slate-400'
                                )}
                                style={{ width: `${Math.round((attention[key] || 0) * 100)}%` }}
                              />
                            </div>
                            <div className="text-xs w-10 text-right">{Math.round((attention[key] || 0) * 100)}%</div>
                          </div>
                        ))}
                      </div>

                      <div className="bg-card border border-border rounded-xl p-4">
                        <div className="text-sm font-semibold mb-3">Lead Outcomes</div>
                        {leadOutcomes.length > 0 ? (
                          <div className="space-y-3">
                            {leadOutcomes.slice(0, 6).map((lead: any) => (
                              <div key={lead.lead_id} className="text-xs">
                                <div className="font-medium text-sm">{lead.lead_name}</div>
                                <div className="text-muted-foreground">{lead.company}</div>
                                <div className="flex items-center gap-2 mt-1">
                                  <span className="text-green-500">Reply {Math.round(lead.reply_probability * 100)}%</span>
                                  <span className="text-blue-500">Convert {Math.round(lead.conversion_probability * 100)}%</span>
                                </div>
                              </div>
                            ))}
                          </div>
                        ) : (
                          <div className="text-sm text-muted-foreground">No lead outcomes yet.</div>
                        )}
                      </div>

                      <div className="bg-card border border-border rounded-xl p-4">
                        <div className="text-sm font-semibold mb-3">Persona Mix</div>
                        {society.persona_distribution ? (
                          <div className="space-y-2">
                            {Object.entries(society.persona_distribution).map(([key, value]) => (
                              <div key={key} className="flex items-center gap-2 text-xs">
                                <div className="w-24 text-muted-foreground">{key.replace('_', ' ')}</div>
                                <div className="flex-1 h-2 bg-secondary rounded-full">
                                  <div
                                    className="h-2 rounded-full bg-indigo-500"
                                    style={{ width: `${Math.round((value as number) * 100)}%` }}
                                  />
                                </div>
                                <div className="w-10 text-right">{Math.round((value as number) * 100)}%</div>
                              </div>
                            ))}
                          </div>
                        ) : (
                          <div className="text-sm text-muted-foreground">No persona distribution yet.</div>
                        )}
                      </div>

                      <div className="bg-card border border-border rounded-xl p-4">
                        <div className="text-sm font-semibold mb-3">Platform Scan</div>
                        {society.platform_scan_snapshot ? (
                          <div className="space-y-2 text-xs text-muted-foreground">
                            <div>Source: {society.platform_scan_snapshot.source || 'unknown'}</div>
                            {society.platform_scan_snapshot.weights && (
                              <div className="space-y-2">
                                {Object.entries(society.platform_scan_snapshot.weights).map(([key, value]) => (
                                  <div key={key} className="flex items-center gap-2">
                                    <div className="w-20">{key}</div>
                                    <div className="flex-1 h-2 bg-secondary rounded-full">
                                      <div
                                        className="h-2 rounded-full bg-sky-500"
                                        style={{ width: `${Math.round((value as number) * 100)}%` }}
                                      />
                                    </div>
                                    <div className="w-10 text-right">{Math.round((value as number) * 100)}%</div>
                                  </div>
                                ))}
                              </div>
                            )}
                            {society.platform_scan_snapshot.summary && (
                              <div className="text-xs text-muted-foreground whitespace-pre-wrap">
                                {JSON.stringify(society.platform_scan_snapshot.summary).slice(0, 220)}
                              </div>
                            )}
                          </div>
                        ) : (
                          <div className="text-sm text-muted-foreground">No platform scan snapshot yet.</div>
                        )}
                      </div>
                    </div>
                  </>
                );
              })()}
            </div>
          )}

          {activeTab === 'interviews' && (
            <div className="space-y-4">
              {interviews.length > 0 ? (
                interviews.map((interview, i) => (
                  <div key={i} className="border border-border rounded-lg p-4">
                    <div className="flex flex-wrap gap-2 mb-2 text-xs text-muted-foreground">
                      <span>{interview.persona_type}</span>
                      {interview.platform && <span>• {interview.platform}</span>}
                      {interview.region && <span>• {interview.region}</span>}
                      {interview.persona_name && <span>• {interview.persona_name}</span>}
                    </div>
                    <p className="text-sm whitespace-pre-wrap">{interview.response}</p>
                  </div>
                ))
              ) : (
                <div className="text-center py-12 text-muted-foreground">
                  No interview responses available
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
    <div className="bg-card border border-border rounded-xl p-4">
      <div className="flex items-center justify-between mb-2">
        <span className="text-foreground/75">{icon}</span>
        {trend && (
          trend === 'up' ? (
            <TrendingUp className="w-4 h-4 text-green-500" />
          ) : (
            <TrendingDown className="w-4 h-4 text-red-500" />
          )
        )}
      </div>
      <div className={cn("text-2xl font-bold", className)}>{value}</div>
      <div className="text-xs text-foreground/75">{label}</div>
    </div>
  );
}
