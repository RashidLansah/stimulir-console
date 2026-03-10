/**
 * WorkerStatusBar - Status indicator for browser workers and analysis worker
 * 
 * Shows in a single compact line:
 * - Browser workers: Number active/idle
 * - Analysis worker: Current step and progress
 */
import { Bot, Brain, Circle, Loader2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useThumbnailStream } from '@/lib/hooks';
import { useEffect, useState } from 'react';
import apiClient from '@/lib/api/client';

const ACTIVE_POLL_MS = 5_000;
const IDLE_POLL_MS = 15_000;

interface AnalysisWorkerStatus {
  is_running: boolean;
  current_step: string | null;
  step_message: string | null;
  queued_count: number;
  processing_count: number;
  completed_count: number;
  failed_count: number;
}

// Map step names to human-readable labels
const STEP_LABELS: Record<string, string> = {
  queued: 'Queued',
  loading_context: 'Loading context...',
  loading_playbook: 'Loading playbook...',
  analyzing: 'Analyzing with AI...',
  generating_response: 'Generating response...',
  storing: 'Saving insights...',
  completed: 'Done',
  failed: 'Failed',
};

interface WorkerStatusBarProps {
  isRunning: boolean;
}

export function WorkerStatusBar({ isRunning }: WorkerStatusBarProps) {
  const { thumbnails, connected } = useThumbnailStream({
    autoConnect: true,
  });
  
  // Fetch analysis worker status
  const [analysisStatus, setAnalysisStatus] = useState<AnalysisWorkerStatus | null>(null);
  
  useEffect(() => {
    const fetchStatus = async () => {
      try {
        const response = await apiClient.get('/api/v1/growth/analysis/status');
        setAnalysisStatus(response.data);
      } catch (error) {
        // Silently fail - analysis worker might not be active
      }
    };

    let interval: ReturnType<typeof setInterval> | null = null;

    const startPolling = (pollMs: number) => {
      if (interval) {
        clearInterval(interval);
      }
      interval = setInterval(fetchStatus, pollMs);
    };

    const stopPolling = () => {
      if (interval) {
        clearInterval(interval);
        interval = null;
      }
    };

    const hasActiveAnalysis = Boolean(analysisStatus?.is_running || (analysisStatus?.queued_count ?? 0) > 0);
    const pollMs = hasActiveAnalysis ? ACTIVE_POLL_MS : IDLE_POLL_MS;

    const handleVisibility = () => {
      if (document.visibilityState === 'visible') {
        void fetchStatus();
        startPolling(pollMs);
      } else {
        stopPolling();
      }
    };

    handleVisibility();
    document.addEventListener('visibilitychange', handleVisibility);
    return () => {
      stopPolling();
      document.removeEventListener('visibilitychange', handleVisibility);
    };
  }, [analysisStatus?.is_running, analysisStatus?.queued_count]);
  
  const busyWorkers = thumbnails.filter(w => w.status === 'busy');
  const totalWorkers = thumbnails.length;
  
  // Don't show if no workers and no analysis activity
  const hasActivity = connected || totalWorkers > 0 || analysisStatus?.is_running || (analysisStatus?.queued_count ?? 0) > 0;
  if (!hasActivity) {
    return null;
  }

  return (
    <div className="flex items-center gap-4 px-4 py-2 bg-card border border-border rounded-lg">
      {/* Browser Workers Status */}
      <div className="flex items-center gap-2">
        <Bot className="w-4 h-4 text-muted-foreground" />
        <div className="flex items-center gap-1">
          {busyWorkers.length > 0 ? (
            <>
              <Loader2 className="w-3 h-3 animate-spin text-primary" />
              <span className="text-sm font-medium text-primary">
                {busyWorkers.length} working
              </span>
            </>
          ) : totalWorkers > 0 ? (
            <>
              <Circle className="w-2 h-2 fill-green-500 text-green-500" />
              <span className="text-sm text-muted-foreground">
                {totalWorkers} ready
              </span>
            </>
          ) : (
            <span className="text-sm text-muted-foreground">
              No workers
            </span>
          )}
        </div>
        
        {/* Worker Dots */}
        {thumbnails.length > 0 && (
          <div className="flex items-center gap-1">
            {thumbnails.map((worker) => (
              <div
                key={worker.id}
                className={cn(
                  "w-2 h-2 rounded-full transition-colors",
                  worker.status === 'busy' 
                    ? "bg-primary animate-pulse" 
                    : "bg-green-500"
                )}
                title={`${worker.id}: ${worker.status}`}
              />
            ))}
          </div>
        )}
      </div>

      {/* Separator */}
      {(analysisStatus?.is_running || (analysisStatus?.queued_count ?? 0) > 0) && (
        <div className="w-px h-4 bg-border" />
      )}

      {/* Analysis Worker Status */}
      {analysisStatus && (analysisStatus.is_running || (analysisStatus.queued_count ?? 0) > 0) && (
        <div className="flex items-center gap-2">
          <Brain className="w-4 h-4 text-muted-foreground" />
          <div className="flex items-center gap-1.5">
            {analysisStatus.is_running ? (
              <>
                <Loader2 className="w-3 h-3 animate-spin text-amber-500" />
                <span className="text-sm text-amber-600 dark:text-amber-400">
                  {analysisStatus.step_message || STEP_LABELS[analysisStatus.current_step || ''] || 'Analyzing...'}
                </span>
              </>
            ) : analysisStatus.queued_count > 0 ? (
              <>
                <Circle className="w-2 h-2 fill-amber-500 text-amber-500" />
                <span className="text-sm text-muted-foreground">
                  {analysisStatus.queued_count} queued
                </span>
              </>
            ) : null}
          </div>
          
          {/* Progress counts */}
          {(analysisStatus.completed_count > 0 || analysisStatus.failed_count > 0) && (
            <div className="flex items-center gap-2 text-xs text-muted-foreground">
              {analysisStatus.completed_count > 0 && (
                <span className="text-green-600 dark:text-green-400">
                  {analysisStatus.completed_count} done
                </span>
              )}
              {analysisStatus.failed_count > 0 && (
                <span className="text-red-600 dark:text-red-400">
                  {analysisStatus.failed_count} failed
                </span>
              )}
            </div>
          )}
        </div>
      )}

      {/* Extraction indicator */}
      {isRunning && busyWorkers.length > 0 && (
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground ml-auto">
          <div className="w-2 h-2 bg-primary rounded-full animate-pulse" />
          <span>Extracting signals...</span>
        </div>
      )}
    </div>
  );
}

export default WorkerStatusBar;
