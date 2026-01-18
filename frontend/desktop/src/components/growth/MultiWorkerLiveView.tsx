/**
 * Multi-Worker Live View Component
 * 
 * Displays a main worker stream with a thumbnail strip of all active workers.
 * Uses MJPEG streaming over WebSocket instead of noVNC iframe.
 */
import { useState, useEffect, useRef } from 'react';
import { X, Maximize2, Minimize2, MonitorPlay, AlertCircle, Loader2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useWorkerStream } from '@/lib/hooks/useWorkerStream';
import { useThumbnailStream } from '@/lib/hooks/useThumbnailStream';
import type { WorkerThumbnail, WorkerStatus } from '@/lib/types/growth';

interface MultiWorkerLiveViewProps {
  /** Whether the radar is currently running */
  isRunning: boolean;
  /** Whether the view is expanded */
  expanded: boolean;
  /** Callback to toggle expanded state */
  onExpandedChange: (expanded: boolean) => void;
  /** Callback to close the view */
  onClose: () => void;
  /** Fallback noVNC URL for single-worker mode */
  fallbackNoVncUrl?: string | null;
}

function getStatusColor(status: WorkerStatus): string {
  switch (status) {
    case 'busy':
      return 'bg-green-500 animate-pulse';
    case 'idle':
      return 'bg-gray-400';
    case 'starting':
    case 'streaming':
      return 'bg-blue-500 animate-pulse';
    case 'error':
      return 'bg-red-500';
    case 'stopping':
    case 'stopped':
      return 'bg-gray-600';
    default:
      return 'bg-gray-400';
  }
}

function getStatusLabel(status: WorkerStatus): string {
  switch (status) {
    case 'busy':
      return 'Working';
    case 'idle':
      return 'Idle';
    case 'starting':
      return 'Starting';
    case 'streaming':
      return 'Streaming';
    case 'error':
      return 'Error';
    case 'stopping':
      return 'Stopping';
    case 'stopped':
      return 'Stopped';
    default:
      return status;
  }
}

export function MultiWorkerLiveView({
  isRunning,
  expanded,
  onExpandedChange,
  onClose,
  fallbackNoVncUrl,
}: MultiWorkerLiveViewProps) {
  const [selectedWorkerId, setSelectedWorkerId] = useState<string | null>(null);
  const [useMultiWorkerMode, setUseMultiWorkerMode] = useState(true);
  
  // Connect to thumbnail stream
  const { thumbnails, connected: thumbnailsConnected, error: thumbnailsError } = useThumbnailStream({
    autoConnect: true,
    onThumbnails: (workers) => {
      // Auto-select first busy worker if none selected
      if (!selectedWorkerId && workers.length > 0) {
        const busyWorker = workers.find(w => w.status === 'busy');
        if (busyWorker) {
          setSelectedWorkerId(busyWorker.id);
        } else if (workers[0]) {
          setSelectedWorkerId(workers[0].id);
        }
      }
    },
  });
  
  // Connect to selected worker stream
  const { canvasRef, connected: streamConnected, error: streamError } = useWorkerStream(
    selectedWorkerId,
    { autoConnect: true }
  );
  
  // If thumbnails connection fails persistently, fall back to single-worker mode
  // Use a ref to track consecutive errors before falling back
  const errorCountRef = useRef(0);
  useEffect(() => {
    if (thumbnailsError) {
      errorCountRef.current += 1;
      console.log(`[MultiWorkerLiveView] Connection error (${errorCountRef.current}):`, thumbnailsError);
      // Only fall back after 3 consecutive errors
      if (errorCountRef.current >= 3 && fallbackNoVncUrl) {
        console.log('[MultiWorkerLiveView] Falling back to single-worker mode after repeated errors');
        setUseMultiWorkerMode(false);
      }
    } else if (thumbnailsConnected) {
      // Reset error count on successful connection
      errorCountRef.current = 0;
    }
  }, [thumbnailsError, thumbnailsConnected, fallbackNoVncUrl]);
  
  // Auto-select busy worker when radar starts
  useEffect(() => {
    if (isRunning && thumbnails.length > 0) {
      const busyWorker = thumbnails.find(w => w.status === 'busy');
      if (busyWorker && busyWorker.id !== selectedWorkerId) {
        setSelectedWorkerId(busyWorker.id);
      }
    }
  }, [isRunning, thumbnails, selectedWorkerId]);
  
  const busyWorkerCount = thumbnails.filter(w => w.status === 'busy').length;
  
  // Fallback to noVNC iframe for single-worker mode
  if (!useMultiWorkerMode && fallbackNoVncUrl) {
    return (
      <>
        {expanded && (
          <div 
            className="fixed inset-0 z-40 bg-black/50 backdrop-blur-sm"
            onClick={() => onExpandedChange(false)}
          />
        )}
        <div className={cn(
          "bg-card border border-border rounded-xl overflow-hidden transition-all",
          expanded ? "fixed inset-4 z-50" : ""
        )}>
          <div className="flex items-center justify-between px-4 py-3 bg-secondary/30 border-b border-border">
            <div className="flex items-center gap-2">
              <div className={cn("w-2 h-2 rounded-full", isRunning ? "bg-green-500 animate-pulse" : "bg-amber-500")} />
              <span className="font-medium text-sm">{isRunning ? 'Agent Active' : 'Agent Idle'}</span>
              <span className="text-xs text-muted-foreground">(Single-worker mode)</span>
            </div>
            <div className="flex items-center gap-2">
              <button
                onClick={() => onExpandedChange(!expanded)}
                className="p-1.5 hover:bg-secondary rounded-lg transition-colors text-muted-foreground hover:text-foreground"
              >
                {expanded ? <Minimize2 className="w-4 h-4" /> : <Maximize2 className="w-4 h-4" />}
              </button>
              <button
                onClick={onClose}
                className="p-1.5 hover:bg-secondary rounded-lg transition-colors text-muted-foreground hover:text-foreground"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          </div>
          <div className={cn("bg-black", expanded ? "h-[calc(100%-48px)]" : "h-80")}>
            <iframe
              title="Growth Agent Live View"
              src={fallbackNoVncUrl}
              className="w-full h-full"
              loading="lazy"
              allow="fullscreen"
            />
          </div>
        </div>
      </>
    );
  }
  
  return (
    <>
      {/* Backdrop when expanded */}
      {expanded && (
        <div 
          className="fixed inset-0 z-40 bg-black/50 backdrop-blur-sm"
          onClick={() => onExpandedChange(false)}
        />
      )}
      
      <div className={cn(
        "bg-card border border-border rounded-xl overflow-hidden transition-all flex flex-col",
        expanded ? "fixed inset-4 z-50" : ""
      )}>
        {/* Header */}
        <div className="flex items-center justify-between px-4 py-3 bg-secondary/30 border-b border-border">
          <div className="flex items-center gap-3">
            <div className="flex items-center gap-2">
              <div className={cn(
                "w-2 h-2 rounded-full",
                isRunning ? "bg-green-500 animate-pulse" : "bg-gray-400"
              )} />
              <span className="font-medium text-sm">
                {selectedWorkerId ? `Worker: ${selectedWorkerId}` : 'No worker selected'}
              </span>
            </div>
            {thumbnailsConnected && (
              <span className="text-xs text-muted-foreground">
                {busyWorkerCount > 0 
                  ? `${busyWorkerCount} worker${busyWorkerCount > 1 ? 's' : ''} active`
                  : `${thumbnails.length} worker${thumbnails.length !== 1 ? 's' : ''} available`}
              </span>
            )}
            {!thumbnailsConnected && !thumbnailsError && (
              <span className="text-xs text-muted-foreground flex items-center gap-1">
                <Loader2 className="w-3 h-3 animate-spin" />
                Connecting...
              </span>
            )}
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={() => onExpandedChange(!expanded)}
              className="p-1.5 hover:bg-secondary rounded-lg transition-colors text-muted-foreground hover:text-foreground"
              title={expanded ? 'Minimize' : 'Expand'}
            >
              {expanded ? <Minimize2 className="w-4 h-4" /> : <Maximize2 className="w-4 h-4" />}
            </button>
            <button
              onClick={onClose}
              className="p-1.5 hover:bg-secondary rounded-lg transition-colors text-muted-foreground hover:text-foreground"
              title="Close"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>
        
        {/* Main View */}
        <div className={cn(
          "flex-1 bg-black relative min-h-0",
          expanded ? "" : "h-64"
        )}>
          <canvas 
            ref={canvasRef}
            className="w-full h-full object-contain"
            style={{ imageRendering: 'auto' }}
          />
          
          {/* Overlay states */}
          {!streamConnected && selectedWorkerId && (
            <div className="absolute inset-0 flex items-center justify-center bg-gray-900/80">
              <div className="text-center">
                <Loader2 className="w-8 h-8 animate-spin text-gray-400 mx-auto mb-2" />
                <p className="text-gray-400 text-sm">Connecting to {selectedWorkerId}...</p>
              </div>
            </div>
          )}
          
          {!selectedWorkerId && (
            <div className="absolute inset-0 flex items-center justify-center bg-gray-900/80">
              <div className="text-center">
                <MonitorPlay className="w-12 h-12 text-gray-500 mx-auto mb-3" />
                <p className="text-gray-400 text-sm">
                  {thumbnails.length > 0 
                    ? 'Select a worker below to view'
                    : 'No workers active'}
                </p>
              </div>
            </div>
          )}
          
          {streamError && (
            <div className="absolute inset-0 flex items-center justify-center bg-gray-900/80">
              <div className="text-center">
                <AlertCircle className="w-8 h-8 text-red-500 mx-auto mb-2" />
                <p className="text-red-400 text-sm">{streamError}</p>
              </div>
            </div>
          )}
        </div>
        
        {/* Thumbnail Strip */}
        <div className="p-2 border-t border-border bg-muted/50 overflow-x-auto">
          <div className="flex gap-2 min-h-[5rem]">
            {thumbnails.map((worker) => (
              <WorkerThumbnailButton
                key={worker.id}
                worker={worker}
                selected={selectedWorkerId === worker.id}
                onClick={() => setSelectedWorkerId(worker.id)}
              />
            ))}
            
            {thumbnails.length === 0 && thumbnailsConnected && (
              <div className="flex items-center justify-center w-full text-xs text-muted-foreground py-4">
                No workers active - start a radar scan
              </div>
            )}
            
            {!thumbnailsConnected && thumbnailsError && (
              <div className="flex items-center justify-center w-full text-xs text-red-400 py-4 gap-2">
                <AlertCircle className="w-4 h-4" />
                Failed to connect to worker pool
              </div>
            )}
          </div>
        </div>
      </div>
    </>
  );
}

interface WorkerThumbnailButtonProps {
  worker: WorkerThumbnail;
  selected: boolean;
  onClick: () => void;
}

function WorkerThumbnailButton({ worker, selected, onClick }: WorkerThumbnailButtonProps) {
  return (
    <button
      onClick={onClick}
      className={cn(
        "flex-shrink-0 w-32 rounded-lg border-2 overflow-hidden relative transition-all",
        selected 
          ? "border-primary ring-2 ring-primary/30" 
          : "border-transparent hover:border-gray-500"
      )}
    >
      {worker.thumbnail ? (
        <img 
          src={`data:image/jpeg;base64,${worker.thumbnail}`}
          alt={worker.id}
          className="w-full h-20 object-cover bg-gray-800"
        />
      ) : (
        <div className="w-full h-20 bg-gray-800 flex items-center justify-center">
          <MonitorPlay className="w-6 h-6 text-gray-600" />
        </div>
      )}
      
      {/* Status indicator */}
      <div className={cn(
        "absolute top-1 right-1 w-2 h-2 rounded-full",
        getStatusColor(worker.status)
      )} />
      
      {/* Worker ID and status */}
      <div className="absolute bottom-0 left-0 right-0 bg-black/70 px-1.5 py-0.5">
        <p className="text-[10px] text-white truncate">{worker.id}</p>
        <p className="text-[9px] text-gray-400">{getStatusLabel(worker.status)}</p>
      </div>
    </button>
  );
}

export default MultiWorkerLiveView;
