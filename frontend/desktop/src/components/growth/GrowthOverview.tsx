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
import { useBusiness } from '@/lib/business-context';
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
  const { activeProfile, loading: businessLoading } = useBusiness();
  const isInitializing = businessLoading;

  useEffect(() => {
    if (isInitializing) {
      setLoading(true);
      return;
    }
    if (!activeProfile?.id) {
      setMetrics(null);
      setBottlenecks([]);
      setRecommendations([]);
      setError(null);
      setLoading(false);
      return;
    }
    fetchData();
  }, [activeProfile?.id, isInitializing]);

  const fetchData = async () => {
    if (isInitializing) {
      setLoading(true);
      return;
    }
    if (!activeProfile?.id) {
      setMetrics(null);
      setBottlenecks([]);
      setRecommendations([]);
      setLoading(false);
      return;
    }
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
        signals_qualified: metricsData?.leads_qualified || 0,
        leads_total: pipelineStats?.total_leads || 0,
        leads_by_stage: pipelineStats?.by_stage || {},
        pipeline_value: 0,
        conversion_rate: metricsData?.conversions && metricsData?.leads_qualified
          ? (metricsData.conversions / metricsData.leads_qualified) * 100
          : 0,
        artifacts_generated: metricsData?.demos_booked || 0,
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

  if (loading || isInitializing) {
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
    <div className={cn("space-y-6", compact && "space-y-3")}>
      {/* Header */}
      <div className={cn("flex flex-col justify-between gap-4", compact && "gap-2", !compact && "sm:flex-row sm:items-center")}>
        <div className="min-w-0">
          <h2 className={cn("font-bold", compact ? "text-lg" : "text-2xl")}>Growth Scorecard</h2>
          <p className={cn("text-muted-foreground mt-1", compact && "mt-0.5 text-sm")}>
            Real-time health metrics for your growth engine
          </p>
        </div>
        <div className={cn("flex items-center gap-2", compact ? "self-start" : "shrink-0")}>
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
      <div className={cn("grid gap-3", compact ? "grid-cols-2 gap-2" : "grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4")}>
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
      {!compact && bottlenecks.length > 0 && (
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
                title={bottleneck.title || 'Unknown issue'}
                description={bottleneck.description || ''}
                severity={bottleneck.severity as 'critical' | 'warning' | 'info'}
                recommendation={bottleneck.recommendation || bottleneck.recommended_actions?.[0]}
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
        <h3 className={cn("font-semibold mb-4", compact ? "mb-2 text-sm" : "text-lg")}>Activity Metrics</h3>
        <div className={cn("grid gap-3", compact ? "grid-cols-3 gap-2" : "grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-4")}>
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
            label="Contacted"
            value={metrics?.leads_by_stage?.contacted || 0}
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
            label="Demos Booked"
            value={metrics?.artifacts_generated || 0}
            icon={<Package className="w-4 h-4 text-purple-500" />}
            size="sm"
            className="min-w-0"
          />
          <MetricCard
            label="Converted"
            value={metrics?.leads_by_stage?.converted || 0}
            size="sm"
            className="min-w-0"
          />
        </div>
      </div>

      {/* Pipeline Funnel Visualization */}
      <div className={cn("bg-card border border-border rounded-xl", compact ? "p-3" : "p-6")}>
        <h3 className={cn("font-semibold mb-4", compact ? "mb-2 text-sm" : "text-lg")}>Pipeline Funnel</h3>
        <div className={cn(compact ? "overflow-x-auto" : "")}>
          <div className={cn("flex items-end justify-between gap-4", compact ? "h-28 min-w-[360px] gap-2" : "h-48")}>
          {[
            { label: 'Signal', count: metrics?.leads_by_stage?.signal || 0, color: 'bg-blue-500' },
            { label: 'Qualified', count: metrics?.leads_by_stage?.qualified || 0, color: 'bg-cyan-500' },
            { label: 'Contacted', count: metrics?.leads_by_stage?.contacted || 0, color: 'bg-teal-500' },
            { label: 'Engaged', count: metrics?.leads_by_stage?.engaged || 0, color: 'bg-green-500' },
            { label: 'Demo', count: metrics?.leads_by_stage?.demo || 0, color: 'bg-yellow-500' },
            { label: 'Converted', count: metrics?.leads_by_stage?.converted || 0, color: 'bg-orange-500' },
          ].map((stage, index) => {
            const stageValues = Object.values(metrics?.leads_by_stage || {}).filter((v): v is number => typeof v === 'number');
            const maxCount = stageValues.length > 0 ? Math.max(...stageValues) : 1;
            const height = maxCount > 0 ? (stage.count / maxCount) * 100 : 0;
            return (
              <div key={stage.label} className={cn("flex-1 flex flex-col items-center gap-2", compact && "gap-1")}>
                <div className={cn("font-semibold", compact ? "text-xs" : "text-sm")}>{stage.count}</div>
                <div
                  className={cn("w-full rounded-t-lg transition-all", stage.color)}
                  style={{ height: `${Math.max(height, 10)}%` }}
                />
                <div className={cn("text-muted-foreground text-center", compact ? "text-[10px]" : "text-xs")}>{stage.label}</div>
              </div>
            );
          })}
          </div>
        </div>
      </div>

      {/* AI Recommendations */}
      {!compact && recommendations.length > 0 && (
        <div className="bg-gradient-to-br from-primary/5 to-primary/10 border border-primary/20 rounded-xl p-6">
          <div className="flex items-center gap-2 mb-4">
            <div className="p-2 bg-primary/10 rounded-lg">
              <Zap className="w-5 h-5 text-primary" />
            </div>
            <h3 className="text-lg font-semibold">AI Recommendations</h3>
          </div>
          <div className="space-y-3">
            {recommendations.slice(0, 3).map((rec, idx) => (
              <div
                key={rec.bottleneck_id || idx}
                className="flex items-center justify-between p-3 bg-background/50 rounded-lg border border-border"
              >
                <div>
                  <div className="flex items-center gap-2">
                    <span className={cn(
                      "px-1.5 py-0.5 rounded text-[10px] font-bold uppercase border bg-white dark:bg-card",
                      rec.priority === 'high' && "text-red-700 border-red-300 dark:text-red-300 dark:border-red-700",
                      rec.priority === 'medium' && "text-amber-700 border-amber-300 dark:text-amber-300 dark:border-amber-700",
                      rec.priority === 'low' && "text-slate-700 border-slate-300 dark:text-slate-300 dark:border-slate-700"
                    )}>
                      {rec.priority}
                    </span>
                    <h4 className="font-medium">{rec.action || 'Review growth metrics'}</h4>
                  </div>
                  <p className="text-sm text-muted-foreground mt-1">{rec.impact}</p>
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
