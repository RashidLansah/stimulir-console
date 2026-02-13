import React, { useState, useEffect } from 'react';
import { cn } from '@/lib/utils';
import { formatCurrencyCompact } from '@/lib/utils/currency';
import { useCurrency } from '@/lib/stores/currency-store';
import { CurrencySelector } from '@/components/ui/CurrencySelector';
import { 
  TrendingUp, 
  TrendingDown,
  Users, 
  Target, 
  Zap, 
  Package,
  AlertTriangle,
  RefreshCw,
  ArrowRight,
  BarChart3,
  PieChart,
  Activity,
  Database
} from 'lucide-react';
import { MetricCard } from './MetricCard';
import { BottleneckAlert } from './BottleneckAlert';
import { metricsApi, bottlenecksApi, recommendationsApi, pipelineApi, experimentsApi } from '@/lib/api/growth';
import type { GrowthMetric, GrowthBottleneck, GrowthRecommendation, PipelineStats } from '@/lib/types/growth';

interface DashboardMetrics {
  signals_captured: number;
  signals_qualified: number;
  leads_total: number;
  leads_by_stage: Record<string, number>;
  pipeline_value: number;
  conversion_rate: number;
  artifacts_generated: number;
  experiments_running: number;
}

interface GrowthOverviewProps {
  compact?: boolean;
}

export function GrowthOverview({ compact = false }: GrowthOverviewProps) {
  const [metrics, setMetrics] = useState<DashboardMetrics | null>(null);
  const [bottlenecks, setBottlenecks] = useState<GrowthBottleneck[]>([]);
  const [recommendations, setRecommendations] = useState<GrowthRecommendation[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const currency = useCurrency();

  useEffect(() => {
    fetchData();
  }, []);

  const fetchData = async () => {
    setLoading(true);
    setError(null);
    try {
      const [metricsData, pipelineStats, bottlenecksData, recommendationsData, experimentsData] = await Promise.all([
        metricsApi.getCurrent().catch(() => null),
        pipelineApi.getStats().catch(() => null),
        bottlenecksApi.list().catch(() => []),
        recommendationsApi.list().catch(() => []),
        experimentsApi.list('running').catch(() => []),
      ]);
      
      // Combine data into dashboard metrics
      const dashboardMetrics: DashboardMetrics = {
        signals_captured: metricsData?.signals_captured || 0,
        signals_qualified: metricsData?.signals_qualified || 0,
        leads_total: pipelineStats?.total_leads || 0,
        leads_by_stage: pipelineStats?.by_stage 
          ? Object.fromEntries(Object.entries(pipelineStats.by_stage).map(([k, v]) => [k, v.count]))
          : {},
        pipeline_value: pipelineStats?.total_value || 0,
        conversion_rate: metricsData?.conversions && metricsData?.leads_created 
          ? (metricsData.conversions / metricsData.leads_created) * 100 
          : 0,
        artifacts_generated: metricsData?.artifacts_generated || 0,
        experiments_running: experimentsData?.length || 0,
      };
      
      setMetrics(dashboardMetrics);
      setBottlenecks(bottlenecksData || []);
      setRecommendations(recommendationsData || []);
    } catch (err: any) {
      console.error('Failed to fetch growth data:', err);
      setError(err.message || 'Failed to load growth data');
    } finally {
      setLoading(false);
    }
  };

  const handleDismissBottleneck = async (id: string) => {
    setBottlenecks(prev => prev.filter(b => b.id !== id));
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center py-20">
        <RefreshCw className="w-8 h-8 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (error && !metrics) {
    return (
      <div className={cn("flex flex-col items-center justify-center text-center", compact ? "py-10" : "py-20")}>
        <Database className="w-16 h-16 text-muted-foreground/30 mb-4" />
        <h3 className={cn("font-semibold mb-2", compact ? "text-base" : "text-lg")}>No Data Available</h3>
        <p className={cn("text-muted-foreground mb-4", compact ? "max-w-xs text-sm" : "max-w-md")}>
          Growth Engine data will appear here once you start capturing signals and creating leads.
        </p>
        <button
          onClick={fetchData}
          className="flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg font-medium hover:bg-primary/90 transition-colors"
        >
          <RefreshCw className="w-4 h-4" />
          Retry
        </button>
      </div>
    );
  }

  return (
    <div className={cn("space-y-8", compact && "space-y-5")}>
      {/* Header */}
      <div className={cn("flex items-center justify-between gap-3", compact && "flex-wrap items-start")}>
        <div className="min-w-0">
          <h2 className={cn("font-bold", compact ? "text-xl" : "text-2xl")}>Growth Scorecard</h2>
          <p className="text-muted-foreground mt-1">
            Real-time health metrics for your growth engine
          </p>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <CurrencySelector compact />
          <button
            onClick={fetchData}
            className="p-2 hover:bg-secondary rounded-lg transition-colors text-muted-foreground hover:text-foreground"
            title="Refresh data"
          >
            <RefreshCw className="w-5 h-5" />
          </button>
        </div>
      </div>

      {/* Primary Metrics */}
      <div className={cn("grid gap-3", compact ? "grid-cols-2" : "grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4")}>
        <MetricCard
          label="Pipeline Value"
          value={formatCurrencyCompact(metrics?.pipeline_value || 0, currency)}
          change={12}
          icon={<TrendingUp className="w-5 h-5 text-green-600" />}
          size={compact ? "sm" : "lg"}
          className="min-w-0"
        />
        <MetricCard
          label="Total Leads"
          value={metrics?.leads_total || 0}
          change={8}
          icon={<Users className="w-5 h-5 text-blue-600" />}
          size={compact ? "sm" : "lg"}
          className="min-w-0"
        />
        <MetricCard
          label="Conversion Rate"
          value={`${metrics?.conversion_rate || 0}%`}
          change={-2}
          icon={<Target className="w-5 h-5 text-purple-600" />}
          size={compact ? "sm" : "lg"}
          className="min-w-0"
        />
        <MetricCard
          label="Active Experiments"
          value={metrics?.experiments_running || 0}
          icon={<Activity className="w-5 h-5 text-orange-600" />}
          size={compact ? "sm" : "lg"}
          className="min-w-0"
        />
      </div>

      {/* Bottlenecks Section */}
      {bottlenecks.length > 0 && (
        <div>
          <div className="flex items-center justify-between mb-4">
            <div className="flex items-center gap-2">
              <AlertTriangle className="w-5 h-5 text-yellow-500" />
              <h3 className="text-lg font-semibold">What's Broken</h3>
              <span className="px-2 py-0.5 bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-300 rounded-full text-xs font-medium">
                {bottlenecks.length} issues
              </span>
            </div>
          </div>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {bottlenecks.map((bottleneck) => (
              <BottleneckAlert
                key={bottleneck.id}
                id={bottleneck.id}
                title={bottleneck.title}
                description={bottleneck.description}
                severity={bottleneck.severity}
                metric={bottleneck.metric_name && bottleneck.metric_value !== undefined ? {
                  label: bottleneck.metric_name,
                  value: bottleneck.metric_value,
                  change: bottleneck.metric_change,
                } : undefined}
                recommendation={bottleneck.recommended_actions?.[0]}
                affectedStage={bottleneck.funnel_stage}
                detectedAt={bottleneck.detected_at}
                onDismiss={handleDismissBottleneck}
              />
            ))}
          </div>
        </div>
      )}

      {/* Secondary Metrics Grid */}
      <div>
        <h3 className={cn("font-semibold mb-4", compact ? "text-base" : "text-lg")}>Activity Metrics</h3>
        <div className={cn("grid gap-3", compact ? "grid-cols-3" : "grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-4")}>
          <MetricCard
            label="Signals Captured"
            value={metrics?.signals_captured || 0}
            icon={<Zap className="w-4 h-4 text-yellow-500" />}
            size="sm"
            className="min-w-0"
          />
          <MetricCard
            label="Qualified Signals"
            value={metrics?.signals_qualified || 0}
            icon={<Target className="w-4 h-4 text-green-500" />}
            size="sm"
            className="min-w-0"
          />
          <MetricCard
            label="In Discovery"
            value={metrics?.leads_by_stage?.discovery || 0}
            size="sm"
            className="min-w-0"
          />
          <MetricCard
            label="In Demo"
            value={metrics?.leads_by_stage?.demo || 0}
            size="sm"
            className="min-w-0"
          />
          <MetricCard
            label="Artifacts Created"
            value={metrics?.artifacts_generated || 0}
            icon={<Package className="w-4 h-4 text-purple-500" />}
            size="sm"
            className="min-w-0"
          />
          <MetricCard
            label="In Proposal"
            value={metrics?.leads_by_stage?.proposal || 0}
            size="sm"
            className="min-w-0"
          />
        </div>
      </div>

      {/* Pipeline Funnel Visualization */}
      <div className={cn("bg-card border border-border rounded-xl", compact ? "p-4" : "p-6")}>
        <h3 className={cn("font-semibold mb-4", compact ? "text-base" : "text-lg")}>Pipeline Funnel</h3>
        <div className={cn(compact ? "overflow-x-auto" : "")}>
          <div className={cn("flex items-end justify-between gap-4", compact ? "h-40 min-w-[420px]" : "h-48")}>
          {[
            { label: 'Discovery', count: metrics?.leads_by_stage?.discovery || 0, color: 'bg-blue-500' },
            { label: 'Qualified', count: metrics?.leads_by_stage?.qualified || 0, color: 'bg-cyan-500' },
            { label: 'Engaged', count: metrics?.leads_by_stage?.engaged || 0, color: 'bg-green-500' },
            { label: 'Demo', count: metrics?.leads_by_stage?.demo || 0, color: 'bg-yellow-500' },
            { label: 'Proposal', count: metrics?.leads_by_stage?.proposal || 0, color: 'bg-orange-500' },
          ].map((stage, index) => {
            const stageValues = Object.values(metrics?.leads_by_stage || {}).filter((v): v is number => typeof v === 'number');
            const maxCount = stageValues.length > 0 ? Math.max(...stageValues) : 1;
            const height = maxCount > 0 ? (stage.count / maxCount) * 100 : 0;
            return (
              <div key={stage.label} className="flex-1 flex flex-col items-center gap-2">
                <div className="text-sm font-semibold">{stage.count}</div>
                <div 
                  className={cn("w-full rounded-t-lg transition-all", stage.color)}
                  style={{ height: `${Math.max(height, 10)}%` }}
                />
                <div className="text-xs text-muted-foreground text-center">{stage.label}</div>
              </div>
            );
          })}
          </div>
        </div>
      </div>

      {/* AI Recommendations */}
      {recommendations.length > 0 && (
        <div className="bg-gradient-to-br from-primary/5 to-primary/10 border border-primary/20 rounded-xl p-6">
          <div className="flex items-center gap-2 mb-4">
            <div className="p-2 bg-primary/10 rounded-lg">
              <Zap className="w-5 h-5 text-primary" />
            </div>
            <h3 className="text-lg font-semibold">AI Recommendations</h3>
          </div>
          <div className="space-y-3">
            {recommendations.slice(0, 3).map((rec) => (
              <div 
                key={rec.id}
                className="flex items-center justify-between p-3 bg-background/50 rounded-lg border border-border"
              >
                <div>
                  <div className="flex items-center gap-2">
                    <span className={cn(
                      "px-1.5 py-0.5 rounded text-[10px] font-bold uppercase",
                      rec.priority === 'high' && "bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400",
                      rec.priority === 'medium' && "bg-yellow-100 text-yellow-700 dark:bg-yellow-900/30 dark:text-yellow-400",
                      rec.priority === 'low' && "bg-gray-100 text-gray-700 dark:bg-gray-900/30 dark:text-gray-400"
                    )}>
                      {rec.priority}
                    </span>
                    <h4 className="font-medium">{rec.title}</h4>
                  </div>
                  <p className="text-sm text-muted-foreground mt-1">{rec.description}</p>
                </div>
                <button className="flex items-center gap-1 text-sm text-primary hover:text-primary/80 transition-colors">
                  Take Action
                  <ArrowRight className="w-4 h-4" />
                </button>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
