import React, { useState, useRef, useEffect } from 'react';
import { cn } from '@/lib/utils';
import { 
  Play, 
  Pause, 
  SkipBack, 
  SkipForward, 
  Maximize2, 
  Minimize2,
  Clock,
  MousePointer,
  Keyboard,
  Globe,
  ExternalLink,
  X,
  ChevronLeft,
  ChevronRight,
  ZoomIn,
  ZoomOut,
  Volume2,
  VolumeX
} from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';

// Types for session replay data
export interface SessionAction {
  id: string;
  type: 'click' | 'type' | 'navigate' | 'scroll' | 'form_fill' | 'screenshot';
  timestamp: number; // seconds from start
  description: string;
  element?: string;
  value?: string;
  url?: string;
  screenshot?: string;
  coordinates?: { x: number; y: number };
}

export interface BrowserSession {
  id: string;
  taskId: string;
  startTime: string;
  endTime: string;
  duration: number; // in seconds
  url: string;
  title: string;
  actions: SessionAction[];
  screenshots: { timestamp: number; url: string }[];
  networkRequests: NetworkRequest[];
}

interface NetworkRequest {
  id: string;
  timestamp: number;
  method: string;
  url: string;
  status: number;
  duration: number;
  size: number;
}

interface SessionReplayViewerProps {
  session: BrowserSession;
  onClose: () => void;
  defaultPlaybackSpeed?: number;
}

const DEFAULT_PLAYBACK_SPEED = 1.5;
const SPEED_OPTIONS = [0.5, 1, 1.5, 2];

export function SessionReplayViewer({ session, onClose, defaultPlaybackSpeed = DEFAULT_PLAYBACK_SPEED }: SessionReplayViewerProps) {
  const [isPlaying, setIsPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [playbackSpeed, setPlaybackSpeed] = useState(defaultPlaybackSpeed);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [selectedTab, setSelectedTab] = useState<'actions' | 'network' | 'screenshots'>('actions');
  const [selectedScreenshot, setSelectedScreenshot] = useState<number>(0);
  
  const timelineRef = useRef<HTMLDivElement>(null);
  const intervalRef = useRef<NodeJS.Timeout | null>(null);

  // Playback control
  useEffect(() => {
    if (isPlaying) {
      intervalRef.current = setInterval(() => {
        setCurrentTime(prev => {
          if (prev >= session.duration) {
            setIsPlaying(false);
            return session.duration;
          }
          return prev + 0.1 * playbackSpeed;
        });
      }, 100);
    } else if (intervalRef.current) {
      clearInterval(intervalRef.current);
    }
    
    return () => {
      if (intervalRef.current) clearInterval(intervalRef.current);
    };
  }, [isPlaying, playbackSpeed, session.duration]);

  // Get current screenshot based on time
  const getCurrentScreenshot = () => {
    const screenshots = session.screenshots.sort((a, b) => b.timestamp - a.timestamp);
    for (const ss of screenshots) {
      if (ss.timestamp <= currentTime) return ss;
    }
    return session.screenshots[0];
  };

  // Get visible actions at current time
  const getVisibleActions = () => {
    return session.actions.filter(a => a.timestamp <= currentTime);
  };

  // Format time display
  const formatTime = (seconds: number) => {
    const mins = Math.floor(seconds / 60);
    const secs = Math.floor(seconds % 60);
    return `${mins}:${secs.toString().padStart(2, '0')}`;
  };

  const handleTimelineClick = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!timelineRef.current) return;
    const rect = timelineRef.current.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const percent = x / rect.width;
    setCurrentTime(percent * session.duration);
  };

  const handleSeek = (delta: number) => {
    setCurrentTime(prev => Math.max(0, Math.min(session.duration, prev + delta)));
  };

  const currentScreenshot = getCurrentScreenshot();
  const visibleActions = getVisibleActions();

  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      className={cn(
        "fixed inset-0 z-50 bg-black/90 backdrop-blur-sm flex flex-col",
        isFullscreen && "bg-black"
      )}
    >
      {/* Header */}
      <div className="flex items-center justify-between px-6 py-4 bg-gradient-to-b from-black/50 to-transparent">
        <div className="flex items-center gap-4">
          <button
            onClick={onClose}
            className="p-2 bg-white/10 hover:bg-white/20 rounded-lg transition-colors"
          >
            <X className="w-5 h-5 text-white" />
          </button>
          <div>
            <h2 className="text-lg font-semibold text-white">Session Replay</h2>
            <p className="text-sm text-gray-400">{session.title}</p>
          </div>
        </div>
        
        <div className="flex items-center gap-2">
          <a
            href={session.url}
            target="_blank"
            rel="noopener noreferrer"
            className="flex items-center gap-2 px-3 py-1.5 bg-white/10 hover:bg-white/20 rounded-lg text-sm text-white transition-colors"
          >
            <Globe className="w-4 h-4" />
            View Original
            <ExternalLink className="w-3 h-3" />
          </a>
          <button
            onClick={() => setIsFullscreen(!isFullscreen)}
            className="p-2 bg-white/10 hover:bg-white/20 rounded-lg transition-colors"
          >
            {isFullscreen ? (
              <Minimize2 className="w-5 h-5 text-white" />
            ) : (
              <Maximize2 className="w-5 h-5 text-white" />
            )}
          </button>
        </div>
      </div>

      {/* Main Content */}
      <div className="flex-1 flex overflow-hidden">
        {/* Screenshot/Video Area */}
        <div className="flex-1 relative flex items-center justify-center bg-gray-900 p-8">
          {currentScreenshot ? (
            <div className="relative max-w-full max-h-full">
              <img
                src={currentScreenshot.url}
                alt={`Screenshot at ${formatTime(currentScreenshot.timestamp)}`}
                className="max-w-full max-h-[calc(100vh-300px)] rounded-lg shadow-2xl border border-white/10"
              />
              
              {/* Action overlay indicators */}
              <AnimatePresence>
                {session.actions
                  .filter(a => Math.abs(a.timestamp - currentTime) < 0.5 && a.coordinates)
                  .map(action => (
                    <motion.div
                      key={action.id}
                      initial={{ scale: 0, opacity: 0 }}
                      animate={{ scale: 1, opacity: 1 }}
                      exit={{ scale: 0, opacity: 0 }}
                      className="absolute w-8 h-8 -translate-x-1/2 -translate-y-1/2 pointer-events-none"
                      style={{
                        left: `${action.coordinates!.x}%`,
                        top: `${action.coordinates!.y}%`,
                      }}
                    >
                      <div className="w-full h-full rounded-full bg-red-500/50 animate-ping" />
                      <div className="absolute inset-0 w-full h-full rounded-full bg-red-500 flex items-center justify-center">
                        <MousePointer className="w-4 h-4 text-white" />
                      </div>
                    </motion.div>
                  ))}
              </AnimatePresence>
            </div>
          ) : (
            <div className="text-gray-500 text-center">
              <Globe className="w-16 h-16 mx-auto mb-4 opacity-50" />
              <p>No screenshot available</p>
            </div>
          )}
          
          {/* Current action toast */}
          <AnimatePresence>
            {session.actions.find(a => Math.abs(a.timestamp - currentTime) < 0.5) && (
              <motion.div
                initial={{ y: 20, opacity: 0 }}
                animate={{ y: 0, opacity: 1 }}
                exit={{ y: -20, opacity: 0 }}
                className="absolute bottom-4 left-1/2 -translate-x-1/2 bg-black/80 backdrop-blur-sm text-white px-4 py-2 rounded-lg shadow-lg"
              >
                <div className="flex items-center gap-2">
                  {getActionIcon(session.actions.find(a => Math.abs(a.timestamp - currentTime) < 0.5)!.type)}
                  <span className="text-sm">
                    {session.actions.find(a => Math.abs(a.timestamp - currentTime) < 0.5)!.description}
                  </span>
                </div>
              </motion.div>
            )}
          </AnimatePresence>
        </div>

        {/* Sidebar */}
        <div className="w-96 bg-gray-950 border-l border-white/10 flex flex-col">
          {/* Tab Navigation */}
          <div className="flex border-b border-white/10">
            {(['actions', 'network', 'screenshots'] as const).map(tab => (
              <button
                key={tab}
                onClick={() => setSelectedTab(tab)}
                className={cn(
                  "flex-1 px-4 py-3 text-sm font-medium transition-colors capitalize",
                  selectedTab === tab 
                    ? "text-white border-b-2 border-primary bg-white/5" 
                    : "text-gray-500 hover:text-gray-300"
                )}
              >
                {tab}
                <span className="ml-1 text-xs opacity-60">
                  ({tab === 'actions' ? session.actions.length : 
                    tab === 'network' ? session.networkRequests.length :
                    session.screenshots.length})
                </span>
              </button>
            ))}
          </div>

          {/* Tab Content */}
          <div className="flex-1 overflow-y-auto p-4">
            {selectedTab === 'actions' && (
              <ActionsList 
                actions={session.actions} 
                currentTime={currentTime}
                onActionClick={(timestamp) => setCurrentTime(timestamp)}
              />
            )}
            {selectedTab === 'network' && (
              <NetworkList requests={session.networkRequests} currentTime={currentTime} />
            )}
            {selectedTab === 'screenshots' && (
              <ScreenshotGallery 
                screenshots={session.screenshots}
                currentTime={currentTime}
                onSelect={(timestamp) => setCurrentTime(timestamp)}
              />
            )}
          </div>
        </div>
      </div>

      {/* Controls */}
      <div className="bg-gradient-to-t from-black to-transparent px-6 py-4">
        {/* Timeline */}
        <div 
          ref={timelineRef}
          className="relative h-2 bg-white/20 rounded-full cursor-pointer mb-4 group"
          onClick={handleTimelineClick}
        >
          {/* Progress */}
          <div 
            className="absolute h-full bg-primary rounded-full transition-all"
            style={{ width: `${(currentTime / session.duration) * 100}%` }}
          />
          
          {/* Action markers */}
          {session.actions.map(action => (
            <div
              key={action.id}
              className="absolute w-1 h-full bg-white/50 rounded-full"
              style={{ left: `${(action.timestamp / session.duration) * 100}%` }}
              title={action.description}
            />
          ))}
          
          {/* Scrubber handle */}
          <div
            className="absolute top-1/2 -translate-y-1/2 w-4 h-4 bg-white rounded-full shadow-lg opacity-0 group-hover:opacity-100 transition-opacity"
            style={{ left: `calc(${(currentTime / session.duration) * 100}% - 8px)` }}
          />
        </div>

        {/* Control buttons */}
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 text-white">
            <span className="text-sm font-mono w-16">{formatTime(currentTime)}</span>
            <span className="text-gray-500">/</span>
            <span className="text-sm text-gray-400 font-mono">{formatTime(session.duration)}</span>
          </div>

          <div className="flex items-center gap-3">
            <button
              onClick={() => handleSeek(-10)}
              className="p-2 hover:bg-white/10 rounded-lg transition-colors"
              title="Back 10s"
            >
              <SkipBack className="w-5 h-5 text-white" />
            </button>
            
            <button
              onClick={() => setIsPlaying(!isPlaying)}
              className="p-3 bg-primary hover:bg-primary/90 rounded-full transition-colors"
            >
              {isPlaying ? (
                <Pause className="w-6 h-6 text-white" />
              ) : (
                <Play className="w-6 h-6 text-white ml-0.5" />
              )}
            </button>
            
            <button
              onClick={() => handleSeek(10)}
              className="p-2 hover:bg-white/10 rounded-lg transition-colors"
              title="Forward 10s"
            >
              <SkipForward className="w-5 h-5 text-white" />
            </button>
          </div>

          <div className="flex items-center gap-3">
            {/* Speed control */}
            <div className="flex items-center gap-2">
              <span className="text-xs text-gray-400">Speed</span>
              <div className="flex items-center gap-1">
                {SPEED_OPTIONS.map(speed => (
                  <button
                    key={speed}
                    onClick={() => setPlaybackSpeed(speed)}
                    className={cn(
                      "px-2 py-1 text-xs rounded transition-colors",
                      playbackSpeed === speed 
                        ? "bg-primary text-white" 
                        : "text-gray-400 hover:text-white"
                    )}
                  >
                    {speed}x
                  </button>
                ))}
              </div>
            </div>
          </div>
        </div>
      </div>
    </motion.div>
  );
}

// Sub-components
function ActionsList({ 
  actions, 
  currentTime,
  onActionClick 
}: { 
  actions: SessionAction[]; 
  currentTime: number;
  onActionClick: (timestamp: number) => void;
}) {
  return (
    <div className="space-y-1">
      {actions.map((action, index) => {
        const isPast = action.timestamp <= currentTime;
        const isCurrent = Math.abs(action.timestamp - currentTime) < 0.5;
        
        return (
          <button
            key={action.id}
            onClick={() => onActionClick(action.timestamp)}
            className={cn(
              "w-full flex items-start gap-3 p-3 rounded-lg text-left transition-all",
              isCurrent && "bg-primary/20 ring-1 ring-primary",
              isPast && !isCurrent && "opacity-60",
              !isPast && "opacity-40",
              "hover:bg-white/5"
            )}
          >
            <div className={cn(
              "p-1.5 rounded-lg mt-0.5",
              isCurrent ? "bg-primary text-white" : "bg-white/10 text-gray-400"
            )}>
              {getActionIcon(action.type)}
            </div>
            <div className="flex-1 min-w-0">
              <p className="text-sm text-white truncate">{action.description}</p>
              {action.element && (
                <p className="text-xs text-gray-500 truncate">{action.element}</p>
              )}
            </div>
            <span className="text-xs text-gray-500 font-mono">
              {formatTimeShort(action.timestamp)}
            </span>
          </button>
        );
      })}
    </div>
  );
}

function NetworkList({ requests, currentTime }: { requests: NetworkRequest[]; currentTime: number }) {
  return (
    <div className="space-y-1">
      {requests.map(req => {
        const isPast = req.timestamp <= currentTime;
        
        return (
          <div
            key={req.id}
            className={cn(
              "p-3 rounded-lg",
              isPast ? "opacity-100" : "opacity-40",
              "hover:bg-white/5"
            )}
          >
            <div className="flex items-center gap-2 mb-1">
              <span className={cn(
                "px-1.5 py-0.5 text-xs font-mono rounded",
                req.status >= 200 && req.status < 300 ? "bg-green-500/20 text-green-400" :
                req.status >= 400 ? "bg-red-500/20 text-red-400" : "bg-yellow-500/20 text-yellow-400"
              )}>
                {req.status}
              </span>
              <span className="text-xs text-gray-500 font-mono">{req.method}</span>
              <span className="text-xs text-gray-500 ml-auto font-mono">{req.duration}ms</span>
            </div>
            <p className="text-xs text-gray-300 truncate">{req.url}</p>
          </div>
        );
      })}
    </div>
  );
}

function ScreenshotGallery({ 
  screenshots, 
  currentTime,
  onSelect 
}: { 
  screenshots: { timestamp: number; url: string }[];
  currentTime: number;
  onSelect: (timestamp: number) => void;
}) {
  return (
    <div className="grid grid-cols-2 gap-2">
      {screenshots.map((ss, index) => {
        const isCurrent = screenshots.findIndex(s => s.timestamp <= currentTime && 
          (index === screenshots.length - 1 || screenshots[index + 1].timestamp > currentTime)) === index;
        
        return (
          <button
            key={index}
            onClick={() => onSelect(ss.timestamp)}
            className={cn(
              "relative rounded-lg overflow-hidden border-2 transition-all aspect-video",
              isCurrent ? "border-primary ring-2 ring-primary/30" : "border-transparent hover:border-white/20"
            )}
          >
            <img 
              src={ss.url} 
              alt={`Screenshot ${index + 1}`}
              className="w-full h-full object-cover"
            />
            <div className="absolute bottom-0 left-0 right-0 bg-black/60 px-2 py-1 text-xs text-white font-mono">
              {formatTimeShort(ss.timestamp)}
            </div>
          </button>
        );
      })}
    </div>
  );
}

// Helper functions
function getActionIcon(type: SessionAction['type']) {
  const icons = {
    click: <MousePointer className="w-3.5 h-3.5" />,
    type: <Keyboard className="w-3.5 h-3.5" />,
    navigate: <Globe className="w-3.5 h-3.5" />,
    scroll: <ChevronRight className="w-3.5 h-3.5" />,
    form_fill: <Keyboard className="w-3.5 h-3.5" />,
    screenshot: <Maximize2 className="w-3.5 h-3.5" />,
  };
  return icons[type] || <MousePointer className="w-3.5 h-3.5" />;
}

function formatTimeShort(seconds: number) {
  const mins = Math.floor(seconds / 60);
  const secs = Math.floor(seconds % 60);
  return `${mins}:${secs.toString().padStart(2, '0')}`;
}
