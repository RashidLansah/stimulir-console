/**
 * BrowserPreview Component
 * Live preview of the browser session with URL bar and controls
 */

import React, { useState, useCallback } from 'react';
import { cn } from '@/lib/utils';
import {
  Globe,
  RefreshCw,
  ArrowLeft,
  ArrowRight,
  Lock,
  Unlock,
  Maximize2,
  Minimize2,
  Camera,
  Loader2,
  ExternalLink,
  X,
} from 'lucide-react';
import type { BrowserSession, BrowserContext } from '@/lib/types/browser-worker';

interface BrowserPreviewProps {
  session: BrowserSession | null;
  screenshot?: string | null;
  isLoading?: boolean;
  isExecuting?: boolean;
  onNavigate?: (url: string) => void;
  onRefresh?: () => void;
  onBack?: () => void;
  onForward?: () => void;
  onScreenshot?: () => void;
  showUrlBar?: boolean;
  showControls?: boolean;
  maxHeight?: number | string;
}

export function BrowserPreview({
  session,
  screenshot,
  isLoading = false,
  isExecuting = false,
  onNavigate,
  onRefresh,
  onBack,
  onForward,
  onScreenshot,
  showUrlBar = true,
  showControls = true,
  maxHeight = 500,
}: BrowserPreviewProps) {
  const [urlInput, setUrlInput] = useState('');
  const [isFullscreen, setIsFullscreen] = useState(false);

  const currentUrl = session?.context?.currentUrl || '';
  const pageTitle = session?.context?.pageTitle || 'New Tab';
  const isSecure = currentUrl.startsWith('https://');
  const isReady = session?.status === 'ready';

  // Handle URL input
  const handleUrlSubmit = useCallback((e: React.FormEvent) => {
    e.preventDefault();
    if (urlInput.trim() && onNavigate) {
      let url = urlInput.trim();
      if (!url.startsWith('http://') && !url.startsWith('https://')) {
        url = 'https://' + url;
      }
      onNavigate(url);
      setUrlInput('');
    }
  }, [urlInput, onNavigate]);

  // Sync URL input with current URL
  React.useEffect(() => {
    if (currentUrl && !urlInput) {
      setUrlInput(currentUrl);
    }
  }, [currentUrl]);

  const content = (
    <div className={cn(
      "flex flex-col bg-card border border-border rounded-lg overflow-hidden",
      isFullscreen && "fixed inset-4 z-50"
    )}>
      {/* Browser Chrome */}
      {showControls && (
        <div className="flex items-center gap-2 px-3 py-2 bg-secondary/50 border-b border-border">
          {/* Window controls (decorative) */}
          <div className="flex items-center gap-1.5 mr-2">
            <div className="w-3 h-3 rounded-full bg-red-500/80" />
            <div className="w-3 h-3 rounded-full bg-yellow-500/80" />
            <div className="w-3 h-3 rounded-full bg-green-500/80" />
          </div>

          {/* Navigation buttons */}
          <button
            onClick={onBack}
            disabled={!isReady}
            className="p-1.5 hover:bg-secondary rounded transition-colors disabled:opacity-50"
            title="Back"
          >
            <ArrowLeft className="w-4 h-4" />
          </button>
          <button
            onClick={onForward}
            disabled={!isReady}
            className="p-1.5 hover:bg-secondary rounded transition-colors disabled:opacity-50"
            title="Forward"
          >
            <ArrowRight className="w-4 h-4" />
          </button>
          <button
            onClick={onRefresh}
            disabled={!isReady || isExecuting}
            className="p-1.5 hover:bg-secondary rounded transition-colors disabled:opacity-50"
            title="Refresh"
          >
            <RefreshCw className={cn("w-4 h-4", isExecuting && "animate-spin")} />
          </button>

          {/* URL Bar */}
          {showUrlBar && (
            <form onSubmit={handleUrlSubmit} className="flex-1 mx-2">
              <div className="relative">
                <div className="absolute left-3 top-1/2 -translate-y-1/2">
                  {isSecure ? (
                    <Lock className="w-3.5 h-3.5 text-green-500" />
                  ) : currentUrl ? (
                    <Unlock className="w-3.5 h-3.5 text-muted-foreground" />
                  ) : (
                    <Globe className="w-3.5 h-3.5 text-muted-foreground" />
                  )}
                </div>
                <input
                  type="text"
                  value={urlInput}
                  onChange={(e) => setUrlInput(e.target.value)}
                  placeholder="Enter URL or search..."
                  className="w-full pl-9 pr-4 py-1.5 bg-background border border-border rounded-full text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                  disabled={!isReady}
                />
              </div>
            </form>
          )}

          {/* Actions */}
          <button
            onClick={onScreenshot}
            disabled={!isReady}
            className="p-1.5 hover:bg-secondary rounded transition-colors disabled:opacity-50"
            title="Take Screenshot"
          >
            <Camera className="w-4 h-4" />
          </button>
          <button
            onClick={() => setIsFullscreen(!isFullscreen)}
            className="p-1.5 hover:bg-secondary rounded transition-colors"
            title={isFullscreen ? "Exit Fullscreen" : "Fullscreen"}
          >
            {isFullscreen ? (
              <Minimize2 className="w-4 h-4" />
            ) : (
              <Maximize2 className="w-4 h-4" />
            )}
          </button>
          {currentUrl && (
            <a
              href={currentUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="p-1.5 hover:bg-secondary rounded transition-colors"
              title="Open in New Tab"
            >
              <ExternalLink className="w-4 h-4" />
            </a>
          )}
        </div>
      )}

      {/* Tab bar (simplified) */}
      <div className="flex items-center px-2 py-1 bg-secondary/30 border-b border-border">
        <div className="flex items-center gap-2 px-3 py-1 bg-background rounded-t border-x border-t border-border max-w-48">
          <Globe className="w-3.5 h-3.5 text-muted-foreground flex-shrink-0" />
          <span className="text-xs truncate">{pageTitle}</span>
        </div>
      </div>

      {/* Browser Content */}
      <div 
        className="relative bg-white dark:bg-gray-900 overflow-hidden"
        style={{ maxHeight: isFullscreen ? 'calc(100vh - 120px)' : maxHeight }}
      >
        {!session ? (
          <div className="flex flex-col items-center justify-center h-64 text-muted-foreground">
            <Globe className="w-12 h-12 mb-4 opacity-30" />
            <p className="text-sm">No browser session active</p>
            <p className="text-xs mt-1">Start a session to preview web content</p>
          </div>
        ) : isLoading ? (
          <div className="flex flex-col items-center justify-center h-64">
            <Loader2 className="w-8 h-8 animate-spin text-primary mb-4" />
            <p className="text-sm text-muted-foreground">Starting browser session...</p>
          </div>
        ) : screenshot ? (
          <img
            src={`data:image/jpeg;base64,${screenshot}`}
            alt="Browser Screenshot"
            className="w-full h-auto object-contain"
          />
        ) : (
          <div className="flex flex-col items-center justify-center h-64 text-muted-foreground">
            <Globe className="w-12 h-12 mb-4 opacity-30" />
            <p className="text-sm">Navigate to a URL to see preview</p>
          </div>
        )}

        {/* Executing overlay */}
        {isExecuting && (
          <div className="absolute inset-0 bg-black/20 flex items-center justify-center">
            <div className="bg-card px-4 py-2 rounded-lg shadow-lg flex items-center gap-2">
              <Loader2 className="w-4 h-4 animate-spin" />
              <span className="text-sm">
                {session?.currentAction?.type === 'navigate' && 'Navigating...'}
                {session?.currentAction?.type === 'click' && 'Clicking...'}
                {session?.currentAction?.type === 'type' && 'Typing...'}
                {session?.currentAction?.type === 'extract' && 'Extracting...'}
                {!session?.currentAction?.type && 'Executing...'}
              </span>
            </div>
          </div>
        )}
      </div>

      {/* Status bar */}
      <div className="flex items-center justify-between px-3 py-1 bg-secondary/30 border-t border-border text-xs text-muted-foreground">
        <div className="flex items-center gap-2">
          <span className={cn(
            "w-2 h-2 rounded-full",
            session?.status === 'ready' && "bg-green-500",
            session?.status === 'executing' && "bg-amber-500 animate-pulse",
            session?.status === 'error' && "bg-red-500",
            !session && "bg-gray-400"
          )} />
          <span>
            {session?.status === 'ready' && 'Ready'}
            {session?.status === 'executing' && 'Executing'}
            {session?.status === 'error' && 'Error'}
            {session?.status === 'navigating' && 'Navigating'}
            {!session && 'Disconnected'}
          </span>
        </div>
        {session?.context?.authenticatedDomains && session.context.authenticatedDomains.length > 0 && (
          <div className="flex items-center gap-1">
            <Lock className="w-3 h-3" />
            <span>{session.context.authenticatedDomains.length} authenticated</span>
          </div>
        )}
      </div>

      {/* Fullscreen close button */}
      {isFullscreen && (
        <button
          onClick={() => setIsFullscreen(false)}
          className="absolute top-4 right-4 p-2 bg-card rounded-full shadow-lg hover:bg-secondary transition-colors"
        >
          <X className="w-5 h-5" />
        </button>
      )}
    </div>
  );

  // Fullscreen backdrop
  if (isFullscreen) {
    return (
      <>
        <div className="fixed inset-0 bg-black/50 z-40" onClick={() => setIsFullscreen(false)} />
        {content}
      </>
    );
  }

  return content;
}

export default BrowserPreview;
