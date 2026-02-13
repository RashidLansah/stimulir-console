/**
 * BrowserViewPanel Component
 *
 * Displays a live noVNC view of the browser agent execution.
 * Modeled after the WorkerStatusPanel's live view implementation.
 *
 * Features:
 * - Collapsible panel that fits within the chat interface
 * - Auto-connects when browser task is executing
 * - Shows execution status and progress
 * - Expand to fullscreen modal
 */

import { useState, useEffect } from 'react';
import { Eye, Maximize2, Minimize2, X, RefreshCw, Globe } from 'lucide-react';
import { cn } from '@/lib/utils';
import { browserModeApi, type BrowserVncUrlResponse } from '@/lib/api/agent-chat';

interface BrowserViewPanelProps {
  /** Whether a browser task is currently executing */
  isExecuting?: boolean;
  /** Current execution ID */
  executionId?: string;
  /** Callback when panel is closed */
  onClose?: () => void;
  /** Embedded mode (smaller, fits in chat area) */
  embedded?: boolean;
}

export function BrowserViewPanel({
  isExecuting = false,
  executionId,
  onClose,
  embedded = true,
}: BrowserViewPanelProps) {
  const [isExpanded, setIsExpanded] = useState(false);
  const [vncInfo, setVncInfo] = useState<BrowserVncUrlResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Fetch VNC URL when component mounts or when execution starts
  useEffect(() => {
    const fetchVncUrl = async () => {
      setLoading(true);
      setError(null);
      try {
        const info = await browserModeApi.getVncUrl();
        setVncInfo(info);
      } catch (err: any) {
        setError(err.message || 'Failed to get browser view URL');
      } finally {
        setLoading(false);
      }
    };

    fetchVncUrl();
  }, [executionId]);

  const handleRefresh = async () => {
    setLoading(true);
    setError(null);
    try {
      const info = await browserModeApi.getVncUrl();
      setVncInfo(info);
    } catch (err: any) {
      setError(err.message || 'Failed to refresh');
    } finally {
      setLoading(false);
    }
  };

  const hasLiveView = vncInfo?.live_view_enabled && vncInfo?.vnc_url;

  // Expanded fullscreen modal
  if (isExpanded) {
    return (
      <div className="fixed inset-0 z-50 flex items-center justify-center backdrop-blur-sm bg-black/60">
        <div className="relative w-full max-w-5xl mx-4 bg-card rounded-2xl shadow-2xl border border-border overflow-hidden">
          {/* Header */}
          <div className="flex items-center justify-between px-6 py-4 border-b border-border bg-gradient-to-r from-blue-500/10 to-transparent">
            <div className="flex items-center gap-3">
              <div className="flex items-center gap-2">
                <div className={cn(
                  "w-3 h-3 rounded-full",
                  isExecuting ? "bg-green-500 animate-pulse" : "bg-gray-400"
                )} />
                <span className={cn(
                  "text-sm font-semibold uppercase tracking-wide",
                  isExecuting ? "text-green-500" : "text-muted-foreground"
                )}>
                  {isExecuting ? 'Live' : 'Idle'}
                </span>
              </div>
              <span className="text-sm font-medium px-2 py-0.5 rounded-full bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400">
                <Globe className="w-3 h-3 inline mr-1" />
                Browser Agent
              </span>
            </div>
            <div className="flex items-center gap-2">
              <button
                onClick={handleRefresh}
                disabled={loading}
                className="p-2 rounded-lg hover:bg-secondary/60 text-muted-foreground hover:text-foreground transition-colors"
                title="Refresh"
              >
                <RefreshCw className={cn("w-4 h-4", loading && "animate-spin")} />
              </button>
              <button
                onClick={() => setIsExpanded(false)}
                className="p-2 rounded-lg hover:bg-secondary/60 text-muted-foreground hover:text-foreground transition-colors"
                title="Exit fullscreen"
              >
                <Minimize2 className="w-4 h-4" />
              </button>
              <button
                onClick={() => { setIsExpanded(false); onClose?.(); }}
                className="p-2 rounded-lg hover:bg-secondary/60 text-muted-foreground hover:text-foreground transition-colors"
                title="Close"
              >
                <X className="w-5 h-5" />
              </button>
            </div>
          </div>

          {/* Content */}
          <div className="p-6">
            {loading ? (
              <div className="flex flex-col items-center justify-center h-96 text-muted-foreground">
                <RefreshCw className="w-8 h-8 animate-spin mb-3" />
                <p className="text-sm">Connecting to browser view...</p>
              </div>
            ) : error ? (
              <div className="flex flex-col items-center justify-center h-96 text-red-500">
                <p className="text-sm">{error}</p>
                <button
                  onClick={handleRefresh}
                  className="mt-4 px-4 py-2 bg-secondary hover:bg-secondary/80 rounded-lg text-sm"
                >
                  Retry
                </button>
              </div>
            ) : hasLiveView && vncInfo?.vnc_url ? (
              <div className="rounded-xl border border-border overflow-hidden bg-black">
                <iframe
                  title="Live browser view"
                  src={vncInfo.vnc_url}
                  className="w-full h-[500px]"
                  loading="lazy"
                  allow="fullscreen"
                />
              </div>
            ) : (
              <div className="flex flex-col items-center justify-center h-96 text-muted-foreground bg-secondary/20 rounded-xl">
                <Eye className="w-12 h-12 mb-4 opacity-40" />
                <p className="text-lg font-medium">Browser view not available</p>
                <p className="text-sm mt-1">
                  {!vncInfo?.browser_service_available
                    ? 'Browser service is not running'
                    : 'No active browser session'}
                </p>
              </div>
            )}
          </div>

          {/* Footer */}
          <div className="px-6 py-3 border-t border-border bg-secondary/20 flex items-center justify-between">
            <div className="text-xs text-muted-foreground">
              {executionId && <span>Execution: {executionId}</span>}
            </div>
            <div className="text-xs text-muted-foreground">
              Press <kbd className="px-1.5 py-0.5 bg-secondary rounded text-foreground font-mono">Esc</kbd> to minimize
            </div>
          </div>
        </div>
      </div>
    );
  }

  // Embedded panel (within chat)
  return (
    <div className={cn(
      "overflow-hidden bg-card transition-all",
      embedded ? "" : "border border-border rounded-xl shadow-lg"
    )}>
      {/* Mini header */}
      <div className="flex items-center justify-between px-3 py-2 border-b border-border bg-secondary/30">
        <div className="flex items-center gap-2">
          <div className={cn(
            "w-2 h-2 rounded-full",
            isExecuting ? "bg-green-500 animate-pulse" : "bg-gray-400"
          )} />
          <span className="text-xs font-medium text-foreground">
            Browser View
          </span>
          {isExecuting && (
            <span className="text-[10px] px-1.5 py-0.5 bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400 rounded">
              Executing
            </span>
          )}
        </div>
        <div className="flex items-center gap-1">
          <button
            onClick={handleRefresh}
            disabled={loading}
            className="p-1 rounded hover:bg-secondary text-muted-foreground hover:text-foreground transition-colors"
            title="Refresh"
          >
            <RefreshCw className={cn("w-3 h-3", loading && "animate-spin")} />
          </button>
          <button
            onClick={() => setIsExpanded(true)}
            className="p-1 rounded hover:bg-secondary text-muted-foreground hover:text-foreground transition-colors"
            title="Expand"
          >
            <Maximize2 className="w-3 h-3" />
          </button>
          {onClose && (
            <button
              onClick={onClose}
              className="p-1 rounded hover:bg-secondary text-muted-foreground hover:text-foreground transition-colors"
              title="Close"
            >
              <X className="w-3 h-3" />
            </button>
          )}
        </div>
      </div>

      {/* Content */}
      {loading ? (
        <div className="flex items-center justify-center h-48 text-muted-foreground">
          <RefreshCw className="w-5 h-5 animate-spin" />
        </div>
      ) : error ? (
        <div className="flex flex-col items-center justify-center h-48 text-red-500 p-4">
          <p className="text-xs text-center">{error}</p>
          <button
            onClick={handleRefresh}
            className="mt-2 px-3 py-1 bg-secondary hover:bg-secondary/80 rounded text-xs text-foreground"
          >
            Retry
          </button>
        </div>
      ) : hasLiveView && vncInfo?.vnc_url ? (
        <div className="bg-black">
          <iframe
            title="Live browser view"
            src={vncInfo.vnc_url}
            className="w-full h-48"
            loading="lazy"
          />
        </div>
      ) : (
        <div className="flex flex-col items-center justify-center h-48 text-muted-foreground bg-secondary/10">
          <Eye className="w-8 h-8 mb-2 opacity-40" />
          <p className="text-xs">No browser view available</p>
          <p className="text-[10px] text-muted-foreground/60 mt-1">
            {!vncInfo?.browser_service_available
              ? 'Browser service is not running'
              : 'Start a browser task to see live view'}
          </p>
        </div>
      )}
    </div>
  );
}

export default BrowserViewPanel;
