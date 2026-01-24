/**
 * BrowserViewPopover Component
 *
 * A popover that shows the live browser agent view when clicking the eye icon.
 * Positioned relative to the trigger button with smooth animations.
 */

import { useState, useEffect, useRef } from 'react';
import { Eye, Maximize2, X, RefreshCw, Globe, ExternalLink, Code, Terminal, Sparkles } from 'lucide-react';
import { cn } from '@/lib/utils';
import { browserModeApi, type BrowserVncUrlResponse } from '@/lib/api/agent-chat';
import type { AgentMode } from '@/lib/types/agent-chat';

interface BrowserViewPopoverProps {
  /** Whether the popover is open */
  isOpen: boolean;
  /** Close the popover */
  onClose: () => void;
  /** Whether a browser task is currently executing */
  isExecuting?: boolean;
  /** Current execution ID */
  executionId?: string;
  /** Position anchor element ref */
  anchorRef?: React.RefObject<HTMLElement | null>;
  /** Current agent mode (browser or code) - affects label and styling */
  mode?: AgentMode;
}

export function BrowserViewPopover({
  isOpen,
  onClose,
  isExecuting = false,
  executionId,
  anchorRef,
  mode = 'browser',
}: BrowserViewPopoverProps) {
  const [vncInfo, setVncInfo] = useState<BrowserVncUrlResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const popoverRef = useRef<HTMLDivElement>(null);

  // Close on click outside
  useEffect(() => {
    if (!isOpen) return;

    const handleClickOutside = (e: MouseEvent) => {
      if (
        popoverRef.current &&
        !popoverRef.current.contains(e.target as Node) &&
        anchorRef?.current &&
        !anchorRef.current.contains(e.target as Node)
      ) {
        onClose();
      }
    };

    const handleEscape = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (isFullscreen) {
          setIsFullscreen(false);
        } else {
          onClose();
        }
      }
    };

    document.addEventListener('mousedown', handleClickOutside);
    document.addEventListener('keydown', handleEscape);

    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
      document.removeEventListener('keydown', handleEscape);
    };
  }, [isOpen, onClose, anchorRef, isFullscreen]);

  // Fetch VNC URL when popover opens
  useEffect(() => {
    if (!isOpen) return;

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
  }, [isOpen, executionId]);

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

  if (!isOpen) return null;

  const hasLiveView = vncInfo?.live_view_enabled && vncInfo?.vnc_url;

  // Fullscreen modal
  if (isFullscreen) {
    return (
      <div className="fixed inset-0 z-[100] flex items-center justify-center backdrop-blur-sm bg-black/60 animate-in fade-in duration-200">
        <div className="relative w-full max-w-5xl mx-4 bg-card rounded-2xl shadow-2xl border border-border overflow-hidden animate-in zoom-in-95 duration-200">
          {/* Header */}
          <div className={cn(
            "flex items-center justify-between px-4 py-3 border-b border-border bg-gradient-to-r to-transparent",
            mode === 'auto' ? "from-amber-500/10" : mode === 'code' ? "from-green-500/10" : "from-blue-500/10"
          )}>
            <div className="flex items-center gap-3">
              <div className="flex items-center gap-2">
                <div className={cn(
                  "w-2.5 h-2.5 rounded-full",
                  isExecuting
                    ? mode === 'auto' ? "bg-amber-500 animate-pulse" : "bg-green-500 animate-pulse"
                    : "bg-gray-400"
                )} />
                <span className={cn(
                  "text-xs font-semibold uppercase tracking-wide",
                  isExecuting
                    ? mode === 'auto' ? "text-amber-500" : "text-green-500"
                    : "text-muted-foreground"
                )}>
                  {isExecuting ? 'Live' : 'Idle'}
                </span>
              </div>
              <span className={cn(
                "text-xs font-medium px-2 py-0.5 rounded-full",
                mode === 'auto'
                  ? "bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400"
                  : mode === 'code'
                  ? "bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400"
                  : "bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400"
              )}>
                {mode === 'auto' ? (
                  <>
                    <Sparkles className="w-3 h-3 inline mr-1" />
                    Auto: Browser + Terminal
                  </>
                ) : mode === 'code' ? (
                  <>
                    <Terminal className="w-3 h-3 inline mr-1" />
                    Code Terminal
                  </>
                ) : (
                  <>
                    <Globe className="w-3 h-3 inline mr-1" />
                    Browser + Terminal
                  </>
                )}
              </span>
            </div>
            <div className="flex items-center gap-1">
              <button
                onClick={handleRefresh}
                disabled={loading}
                className="p-1.5 rounded-lg hover:bg-secondary/60 text-muted-foreground hover:text-foreground transition-colors"
                title="Refresh"
              >
                <RefreshCw className={cn("w-4 h-4", loading && "animate-spin")} />
              </button>
              <button
                onClick={() => setIsFullscreen(false)}
                className="p-1.5 rounded-lg hover:bg-secondary/60 text-muted-foreground hover:text-foreground transition-colors"
                title="Exit fullscreen (Esc)"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          </div>

          {/* Content */}
          <div className="p-4">
            {loading ? (
              <div className="flex flex-col items-center justify-center h-[500px] text-muted-foreground">
                <RefreshCw className="w-8 h-8 animate-spin mb-3" />
                <p className="text-sm">Connecting to browser view...</p>
              </div>
            ) : error ? (
              <div className="flex flex-col items-center justify-center h-[500px] text-red-500">
                <p className="text-sm">{error}</p>
                <button
                  onClick={handleRefresh}
                  className="mt-4 px-4 py-2 bg-secondary hover:bg-secondary/80 rounded-lg text-sm text-foreground"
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
              <div className="flex flex-col items-center justify-center h-[500px] text-muted-foreground bg-secondary/20 rounded-xl">
                {mode === 'code' ? (
                  <Terminal className="w-12 h-12 mb-4 opacity-40" />
                ) : (
                  <Eye className="w-12 h-12 mb-4 opacity-40" />
                )}
                <p className="text-lg font-medium">
                  {mode === 'code' ? 'Terminal view not available' : 'Browser view not available'}
                </p>
                <p className="text-sm mt-1">
                  {!vncInfo?.browser_service_available
                    ? 'Agent container service is not running'
                    : mode === 'code' ? 'No active code session' : 'No active browser session'}
                </p>
              </div>
            )}
          </div>
        </div>
      </div>
    );
  }

  // Popover
  return (
    <>
      {/* Backdrop */}
      <div
        className="fixed inset-0 z-40"
        onClick={onClose}
      />

      {/* Popover */}
      <div
        ref={popoverRef}
        className={cn(
          "fixed z-50 bg-card rounded-xl shadow-2xl border border-border overflow-hidden",
          "animate-in fade-in slide-in-from-top-2 duration-200",
          "w-[400px]"
        )}
        style={{
          top: anchorRef?.current
            ? anchorRef.current.getBoundingClientRect().bottom + 8
            : 60,
          // Position popover so its right edge aligns with the Eye button's right edge
          right: anchorRef?.current
            ? window.innerWidth - anchorRef.current.getBoundingClientRect().right
            : 16,
        }}
      >
        {/* Header */}
        <div className="flex items-center justify-between px-3 py-2 border-b border-border bg-secondary/30">
          <div className="flex items-center gap-2">
            <div className={cn(
              "w-2 h-2 rounded-full",
              isExecuting
                ? mode === 'auto' ? "bg-amber-500 animate-pulse" : "bg-green-500 animate-pulse"
                : "bg-gray-400"
            )} />
            {mode === 'auto' ? (
              <Sparkles className="w-3 h-3 text-amber-500" />
            ) : mode === 'code' ? (
              <Terminal className="w-3 h-3 text-green-500" />
            ) : (
              <Globe className="w-3 h-3 text-blue-500" />
            )}
            <span className="text-xs font-medium text-foreground">
              {mode === 'auto' ? 'Auto: Browser + Terminal' : mode === 'code' ? 'Code Terminal' : 'Browser + Terminal'}
            </span>
            {isExecuting && (
              <span className={cn(
                "text-[10px] px-1.5 py-0.5 rounded animate-pulse",
                mode === 'auto'
                  ? "bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400"
                  : mode === 'code'
                  ? "bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400"
                  : "bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400"
              )}>
                Executing
              </span>
            )}
          </div>
          <div className="flex items-center gap-0.5">
            <button
              onClick={handleRefresh}
              disabled={loading}
              className="p-1.5 rounded hover:bg-secondary text-muted-foreground hover:text-foreground transition-colors"
              title="Refresh"
            >
              <RefreshCw className={cn("w-3.5 h-3.5", loading && "animate-spin")} />
            </button>
            <button
              onClick={() => setIsFullscreen(true)}
              className="p-1.5 rounded hover:bg-secondary text-muted-foreground hover:text-foreground transition-colors"
              title="Fullscreen"
            >
              <Maximize2 className="w-3.5 h-3.5" />
            </button>
            <button
              onClick={onClose}
              className="p-1.5 rounded hover:bg-secondary text-muted-foreground hover:text-foreground transition-colors"
              title="Close"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>

        {/* Content */}
        {loading ? (
          <div className="flex items-center justify-center h-56 text-muted-foreground">
            <div className="flex flex-col items-center gap-2">
              <RefreshCw className="w-5 h-5 animate-spin" />
              <span className="text-xs">Connecting...</span>
            </div>
          </div>
        ) : error ? (
          <div className="flex flex-col items-center justify-center h-56 text-red-500 p-4">
            <p className="text-xs text-center">{error}</p>
            <button
              onClick={handleRefresh}
              className="mt-3 px-3 py-1.5 bg-secondary hover:bg-secondary/80 rounded text-xs text-foreground"
            >
              Retry
            </button>
          </div>
        ) : hasLiveView && vncInfo?.vnc_url ? (
          <div className="bg-black">
            <iframe
              title="Live browser view"
              src={vncInfo.vnc_url}
              className="w-full h-56"
              loading="lazy"
            />
          </div>
        ) : (
          <div className="flex flex-col items-center justify-center h-56 text-muted-foreground bg-secondary/10">
            {mode === 'auto' ? (
              <Sparkles className="w-8 h-8 mb-2 opacity-40" />
            ) : mode === 'code' ? (
              <Terminal className="w-8 h-8 mb-2 opacity-40" />
            ) : (
              <Eye className="w-8 h-8 mb-2 opacity-40" />
            )}
            <p className="text-xs font-medium">
              {mode === 'auto' ? 'No auto view' : mode === 'code' ? 'No terminal view' : 'No browser view'}
            </p>
            <p className="text-[10px] text-muted-foreground/60 mt-1 text-center px-4">
              {!vncInfo?.browser_service_available
                ? 'Agent container service is not running'
                : mode === 'auto' ? 'Send a message to start auto mode' : mode === 'code' ? 'Run code to see terminal output' : 'Start a browser task to see live view'}
            </p>
          </div>
        )}

        {/* Footer hint */}
        <div className="px-3 py-1.5 border-t border-border bg-secondary/20 text-[10px] text-muted-foreground flex items-center justify-between">
          <span>Click outside to close</span>
          {hasLiveView && (
            <button
              onClick={() => window.open(vncInfo?.vnc_url, '_blank')}
              className="flex items-center gap-1 hover:text-foreground transition-colors"
            >
              <ExternalLink className="w-3 h-3" />
              Open in new tab
            </button>
          )}
        </div>
      </div>
    </>
  );
}

export default BrowserViewPopover;
