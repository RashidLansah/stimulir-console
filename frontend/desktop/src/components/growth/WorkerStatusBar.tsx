/**
 * WorkerStatusBar - Simple status indicator for parallel browser workers
 * 
 * Shows:
 * - Number of active/idle workers
 * - Current task progress
 */
import { Bot, Circle, Loader2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useThumbnailStream } from '@/lib/hooks';

interface WorkerStatusBarProps {
  isRunning: boolean;
}

export function WorkerStatusBar({ isRunning }: WorkerStatusBarProps) {
  const { thumbnails, connected } = useThumbnailStream({
    autoConnect: true,
  });
  
  const busyWorkers = thumbnails.filter(w => w.status === 'busy');
  const totalWorkers = thumbnails.length;
  
  // Don't show if no workers
  if (!connected && totalWorkers === 0) {
    return null;
  }

  return (
    <div className="flex items-center gap-4 px-4 py-2 bg-secondary/30 border border-border rounded-lg">
      {/* Worker Status */}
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
          ) : (
            <>
              <Circle className="w-2 h-2 fill-green-500 text-green-500" />
              <span className="text-sm text-muted-foreground">
                {totalWorkers} ready
              </span>
            </>
          )}
        </div>
      </div>

      {/* Worker Dots */}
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

      {/* Processing indicator when running */}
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
