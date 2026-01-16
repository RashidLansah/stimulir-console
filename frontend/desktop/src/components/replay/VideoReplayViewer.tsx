import React, { useState, useRef, useEffect } from 'react';
import { cn } from '@/lib/utils';
import {
  X,
  Maximize2,
  Minimize2,
  Clock,
  Globe,
  Download,
  ExternalLink
} from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { PlyrVideoPlayer } from './PlyrVideoPlayer';

interface VideoReplayViewerProps {
  videoUrl: string;
  duration?: number;
  taskSummary?: string;
  onClose: () => void;
  defaultPlaybackSpeed?: number;
}

const DEFAULT_PLAYBACK_SPEED = 1.5;

export function VideoReplayViewer({
  videoUrl,
  duration,
  taskSummary = 'Session Recording',
  onClose,
  defaultPlaybackSpeed = DEFAULT_PLAYBACK_SPEED
}: VideoReplayViewerProps) {
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  const formatDuration = (seconds?: number) => {
    if (!seconds) return '--:--';
    const mins = Math.floor(seconds / 60);
    const secs = Math.floor(seconds % 60);
    return `${mins}:${secs.toString().padStart(2, '0')}`;
  };

  const toggleFullscreen = async () => {
    if (!containerRef.current) return;

    try {
      if (!document.fullscreenElement) {
        await containerRef.current.requestFullscreen();
        setIsFullscreen(true);
      } else {
        await document.exitFullscreen();
        setIsFullscreen(false);
      }
    } catch (err) {
      console.error('Fullscreen error:', err);
    }
  };

  const handleDownload = () => {
    const link = document.createElement('a');
    link.href = videoUrl;
    link.download = `session-recording.webm`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  // Note: playback rate is handled by Plyr (with a built-in speed menu).

  return (
    <AnimatePresence>
      <motion.div
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        exit={{ opacity: 0 }}
        className="fixed inset-0 z-50 bg-black/90 backdrop-blur-sm flex items-center justify-center"
      >
        <div
          ref={containerRef}
          className={cn(
            "bg-card rounded-2xl shadow-2xl border border-border overflow-hidden flex flex-col",
            isFullscreen ? "w-full h-full rounded-none" : "w-full max-w-4xl max-h-[90vh]"
          )}
        >
          {/* Header */}
          <div className="flex items-center justify-between px-4 py-3 border-b border-border bg-secondary/30">
            <div className="flex items-center gap-3">
              <div className="flex items-center gap-2">
                <Globe className="w-4 h-4 text-primary" />
                <span className="font-semibold text-foreground">Session Recording</span>
              </div>
              {duration && (
                <div className="flex items-center gap-1.5 px-2.5 py-1 bg-secondary rounded-lg">
                  <Clock className="w-3.5 h-3.5 text-muted-foreground" />
                  <span className="text-xs font-mono text-muted-foreground">
                    {formatDuration(duration)}
                  </span>
                </div>
              )}
            </div>

            <div className="flex items-center gap-2">
              <button
                onClick={handleDownload}
                className="p-2 hover:bg-secondary rounded-lg transition-colors"
                title="Download recording"
              >
                <Download className="w-4 h-4 text-muted-foreground" />
              </button>
              <button
                onClick={() => window.open(videoUrl, '_blank')}
                className="p-2 hover:bg-secondary rounded-lg transition-colors"
                title="Open in new tab"
              >
                <ExternalLink className="w-4 h-4 text-muted-foreground" />
              </button>
              <button
                onClick={toggleFullscreen}
                className="p-2 hover:bg-secondary rounded-lg transition-colors"
                title={isFullscreen ? 'Exit fullscreen' : 'Fullscreen'}
              >
                {isFullscreen ? (
                  <Minimize2 className="w-4 h-4 text-muted-foreground" />
                ) : (
                  <Maximize2 className="w-4 h-4 text-muted-foreground" />
                )}
              </button>
              <button
                onClick={onClose}
                className="p-2 hover:bg-secondary rounded-lg transition-colors"
              >
                <X className="w-4 h-4 text-muted-foreground" />
              </button>
            </div>
          </div>

          {/* Task Summary */}
          {taskSummary && (
            <div className="px-4 py-2 bg-secondary/20 border-b border-border">
              <p className="text-sm text-foreground truncate">{taskSummary}</p>
            </div>
          )}

          {/* Video Player */}
          <div className="flex-1 bg-black flex items-center justify-center min-h-[400px]">
            {error ? (
              <div className="text-center text-red-400 p-8">
                <p className="mb-2">Failed to load recording</p>
                <p className="text-sm text-muted-foreground">{error}</p>
              </div>
            ) : (
              <PlyrVideoPlayer
                src={videoUrl}
                defaultPlaybackSpeed={defaultPlaybackSpeed}
                className="w-full h-full max-h-[70vh] object-contain"
                onLoadError={() => {
                  // If Plyr fails to load (offline), we still show native <video> controls as fallback.
                  // Keep error null so playback remains possible.
                }}
              />
            )}
          </div>

          {/* Footer */}
          <div className="px-4 py-2 border-t border-border bg-secondary/30 flex items-center justify-between">
            <span className="text-xs text-muted-foreground">
              Browser agent session recording
            </span>
            <span className="text-xs text-muted-foreground">
              WebM format
            </span>
          </div>
        </div>
      </motion.div>
    </AnimatePresence>
  );
}
