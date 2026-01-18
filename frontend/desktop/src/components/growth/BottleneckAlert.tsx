import React from 'react';
import { cn } from '@/lib/utils';
import { 
  AlertTriangle, 
  TrendingDown, 
  Clock, 
  Users,
  ArrowRight,
  Lightbulb,
  X
} from 'lucide-react';

interface BottleneckAlertProps {
  id: string;
  title: string;
  description: string;
  severity: 'critical' | 'warning' | 'info';
  metric?: {
    label: string;
    value: string | number;
    change?: number;
  };
  recommendation?: string;
  affectedStage?: string;
  detectedAt: string;
  onDismiss?: (id: string) => void;
  onAction?: (id: string) => void;
  actionLabel?: string;
  className?: string;
}

export function BottleneckAlert({
  id,
  title,
  description,
  severity,
  metric,
  recommendation,
  affectedStage,
  detectedAt,
  onDismiss,
  onAction,
  actionLabel = 'View Details',
  className,
}: BottleneckAlertProps) {
  const severityConfig = {
    critical: {
      bg: 'bg-red-50 dark:bg-red-950/30',
      border: 'border-red-200 dark:border-red-800',
      iconBg: 'bg-red-100 dark:bg-red-900/50',
      iconColor: 'text-red-600 dark:text-red-400',
      badge: 'bg-red-100 text-red-800 dark:bg-red-900/50 dark:text-red-300',
    },
    warning: {
      bg: 'bg-yellow-50 dark:bg-yellow-950/30',
      border: 'border-yellow-200 dark:border-yellow-800',
      iconBg: 'bg-yellow-100 dark:bg-yellow-900/50',
      iconColor: 'text-yellow-600 dark:text-yellow-400',
      badge: 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900/50 dark:text-yellow-300',
    },
    info: {
      bg: 'bg-blue-50 dark:bg-blue-950/30',
      border: 'border-blue-200 dark:border-blue-800',
      iconBg: 'bg-blue-100 dark:bg-blue-900/50',
      iconColor: 'text-blue-600 dark:text-blue-400',
      badge: 'bg-blue-100 text-blue-800 dark:bg-blue-900/50 dark:text-blue-300',
    },
  };

  const config = severityConfig[severity];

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
    <div className={cn(
      "rounded-xl border p-4 transition-all",
      config.bg,
      config.border,
      className
    )}>
      {/* Header */}
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <div className={cn("p-2 rounded-lg", config.iconBg)}>
            {severity === 'critical' ? (
              <AlertTriangle className={cn("w-5 h-5", config.iconColor)} />
            ) : severity === 'warning' ? (
              <TrendingDown className={cn("w-5 h-5", config.iconColor)} />
            ) : (
              <Clock className={cn("w-5 h-5", config.iconColor)} />
            )}
          </div>
          
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2 mb-1">
              <h4 className="font-semibold text-foreground">{title}</h4>
              <span className={cn(
                "px-2 py-0.5 rounded-full text-xs font-medium uppercase",
                config.badge
              )}>
                {severity}
              </span>
            </div>
            <p className="text-sm text-muted-foreground">{description}</p>
          </div>
        </div>

        {onDismiss && (
          <button
            onClick={() => onDismiss(id)}
            className="p-1 hover:bg-black/5 dark:hover:bg-white/5 rounded transition-colors"
          >
            <X className="w-4 h-4 text-muted-foreground" />
          </button>
        )}
      </div>

      {/* Metric */}
      {metric && (
        <div className="mt-4 p-3 bg-background/50 rounded-lg">
          <div className="flex items-center justify-between">
            <span className="text-sm text-muted-foreground">{metric.label}</span>
            <div className="flex items-center gap-2">
              <span className="font-semibold">{metric.value}</span>
              {metric.change !== undefined && (
                <span className={cn(
                  "text-xs font-medium",
                  metric.change < 0 ? "text-red-600" : "text-green-600"
                )}>
                  {metric.change > 0 ? '+' : ''}{metric.change}%
                </span>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Affected Stage */}
      {affectedStage && (
        <div className="mt-3 flex items-center gap-2 text-sm">
          <Users className="w-4 h-4 text-muted-foreground" />
          <span className="text-muted-foreground">Affecting:</span>
          <span className="font-medium">{affectedStage}</span>
        </div>
      )}

      {/* Recommendation */}
      {recommendation && (
        <div className="mt-4 flex items-start gap-2 p-3 bg-background/50 rounded-lg border border-border">
          <Lightbulb className="w-4 h-4 text-yellow-500 mt-0.5 flex-shrink-0" />
          <div>
            <span className="text-xs font-medium text-muted-foreground uppercase tracking-wider">
              Recommendation
            </span>
            <p className="text-sm mt-1">{recommendation}</p>
          </div>
        </div>
      )}

      {/* Footer */}
      <div className="mt-4 flex items-center justify-between pt-3 border-t border-border/50">
        <span className="text-xs text-muted-foreground">
          Detected {formatTimeAgo(detectedAt)}
        </span>
        
        {onAction && (
          <button
            onClick={() => onAction(id)}
            className="flex items-center gap-1 text-sm font-medium text-primary hover:text-primary/80 transition-colors"
          >
            {actionLabel}
            <ArrowRight className="w-4 h-4" />
          </button>
        )}
      </div>
    </div>
  );
}
