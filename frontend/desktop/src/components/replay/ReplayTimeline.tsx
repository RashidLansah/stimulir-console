import React, { useRef, useState, useEffect } from 'react';
import { cn } from '@/lib/utils';
import { motion } from 'framer-motion';
import { 
  MousePointer, 
  Keyboard, 
  Globe, 
  AlertCircle, 
  Check,
  FileText
} from 'lucide-react';

interface TimelineEvent {
  id: string;
  timestamp: number;
  type: 'action' | 'navigation' | 'input' | 'verification' | 'error';
  label: string;
  details?: string;
}

interface ReplayTimelineProps {
  events: TimelineEvent[];
  duration: number;
  currentTime: number;
  onSeek: (time: number) => void;
  isPlaying: boolean;
}

export function ReplayTimeline({ 
  events, 
  duration, 
  currentTime, 
  onSeek, 
  isPlaying 
}: ReplayTimelineProps) {
  const timelineRef = useRef<HTMLDivElement>(null);
  const [hoveredEvent, setHoveredEvent] = useState<TimelineEvent | null>(null);
  const [tooltipPosition, setTooltipPosition] = useState({ x: 0, y: 0 });

  const handleTimelineClick = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!timelineRef.current) return;
    const rect = timelineRef.current.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const percent = x / rect.width;
    onSeek(percent * duration);
  };

  const handleEventHover = (event: TimelineEvent, e: React.MouseEvent) => {
    setHoveredEvent(event);
    const rect = (e.target as HTMLElement).getBoundingClientRect();
    setTooltipPosition({ 
      x: rect.left + rect.width / 2, 
      y: rect.top - 10 
    });
  };

  // Group events by type for color coding
  const getEventColor = (type: TimelineEvent['type']) => {
    switch (type) {
      case 'action': return 'bg-blue-500';
      case 'navigation': return 'bg-purple-500';
      case 'input': return 'bg-green-500';
      case 'verification': return 'bg-yellow-500';
      case 'error': return 'bg-red-500';
      default: return 'bg-gray-500';
    }
  };

  const getEventIcon = (type: TimelineEvent['type']) => {
    switch (type) {
      case 'action': return <MousePointer className="w-3 h-3" />;
      case 'navigation': return <Globe className="w-3 h-3" />;
      case 'input': return <Keyboard className="w-3 h-3" />;
      case 'verification': return <Check className="w-3 h-3" />;
      case 'error': return <AlertCircle className="w-3 h-3" />;
      default: return <FileText className="w-3 h-3" />;
    }
  };

  return (
    <div className="relative">
      {/* Timeline track */}
      <div
        ref={timelineRef}
        className="relative h-12 bg-gray-800/50 rounded-xl cursor-pointer group overflow-hidden"
        onClick={handleTimelineClick}
      >
        {/* Progress fill */}
        <motion.div
          className="absolute inset-y-0 left-0 bg-gradient-to-r from-primary/30 to-primary/50"
          style={{ width: `${(currentTime / duration) * 100}%` }}
          initial={false}
          animate={{ width: `${(currentTime / duration) * 100}%` }}
          transition={{ type: 'spring', stiffness: 300, damping: 30 }}
        />

        {/* Event markers */}
        <div className="absolute inset-0 px-2 flex items-center">
          {events.map(event => {
            const leftPosition = (event.timestamp / duration) * 100;
            const isPast = event.timestamp <= currentTime;
            const isCurrent = Math.abs(event.timestamp - currentTime) < (duration * 0.02);
            
            return (
              <div
                key={event.id}
                className="absolute transform -translate-x-1/2"
                style={{ left: `${leftPosition}%` }}
                onMouseEnter={(e) => handleEventHover(event, e)}
                onMouseLeave={() => setHoveredEvent(null)}
              >
                <motion.div
                  className={cn(
                    "w-5 h-5 rounded-full flex items-center justify-center transition-all cursor-pointer",
                    getEventColor(event.type),
                    isPast ? "opacity-100" : "opacity-40",
                    isCurrent && "ring-2 ring-white ring-offset-2 ring-offset-gray-900 scale-125"
                  )}
                  whileHover={{ scale: 1.3 }}
                  whileTap={{ scale: 0.9 }}
                >
                  <span className="text-white">{getEventIcon(event.type)}</span>
                </motion.div>
              </div>
            );
          })}
        </div>

        {/* Playhead */}
        <motion.div
          className="absolute top-0 bottom-0 w-0.5 bg-white shadow-lg"
          style={{ left: `${(currentTime / duration) * 100}%` }}
          initial={false}
          animate={{ left: `${(currentTime / duration) * 100}%` }}
          transition={{ type: 'spring', stiffness: 300, damping: 30 }}
        >
          <div className="absolute -top-1 left-1/2 -translate-x-1/2 w-3 h-3 bg-white rounded-full shadow-lg" />
          <div className="absolute -bottom-1 left-1/2 -translate-x-1/2 w-3 h-3 bg-white rounded-full shadow-lg" />
        </motion.div>

        {/* Time ruler */}
        <div className="absolute bottom-0 left-0 right-0 h-4 flex items-end justify-between px-2 text-[10px] text-gray-500 font-mono">
          {Array.from({ length: 11 }).map((_, i) => (
            <span key={i}>{formatTime((duration / 10) * i)}</span>
          ))}
        </div>
      </div>

      {/* Event tooltip */}
      {hoveredEvent && (
        <div
          className="fixed z-50 pointer-events-none"
          style={{
            left: tooltipPosition.x,
            top: tooltipPosition.y,
            transform: 'translate(-50%, -100%)'
          }}
        >
          <motion.div
            initial={{ opacity: 0, y: 5 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 5 }}
            className="bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 shadow-xl max-w-xs"
          >
            <div className="flex items-center gap-2 mb-1">
              <div className={cn("p-1 rounded", getEventColor(hoveredEvent.type))}>
                {getEventIcon(hoveredEvent.type)}
              </div>
              <span className="text-sm font-medium text-white">{hoveredEvent.label}</span>
            </div>
            {hoveredEvent.details && (
              <p className="text-xs text-gray-400">{hoveredEvent.details}</p>
            )}
            <p className="text-xs text-gray-500 mt-1 font-mono">
              {formatTime(hoveredEvent.timestamp)}
            </p>
          </motion.div>
        </div>
      )}

      {/* Legend */}
      <div className="flex items-center gap-4 mt-3 px-2">
        {[
          { type: 'action' as const, label: 'Click' },
          { type: 'navigation' as const, label: 'Navigation' },
          { type: 'input' as const, label: 'Input' },
          { type: 'verification' as const, label: 'Verification' },
          { type: 'error' as const, label: 'Error' },
        ].map(item => (
          <div key={item.type} className="flex items-center gap-1.5">
            <div className={cn("w-2 h-2 rounded-full", getEventColor(item.type))} />
            <span className="text-xs text-gray-500">{item.label}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

function formatTime(seconds: number) {
  const mins = Math.floor(seconds / 60);
  const secs = Math.floor(seconds % 60);
  return `${mins}:${secs.toString().padStart(2, '0')}`;
}

