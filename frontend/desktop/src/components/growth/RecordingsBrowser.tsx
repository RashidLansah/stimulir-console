/**
 * Recordings Browser Component
 * 
 * Lists all growth task recordings with playback and deletion controls.
 * Recordings include both video (WebM) and Playwright trace files.
 */
import { useState, useEffect, useCallback } from 'react';
import { 
  Trash2, 
  Download, 
  Play, 
  FileArchive, 
  RefreshCw, 
  AlertCircle,
  Loader2,
  Video,
  Clock,
  HardDrive
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { recordingsApi } from '@/lib/api/growth';
import type { GrowthRecording } from '@/lib/types/growth';

interface RecordingsBrowserProps {
  /** Optional class name */
  className?: string;
}

export function RecordingsBrowser({ className }: RecordingsBrowserProps) {
  const [recordings, setRecordings] = useState<GrowthRecording[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedVideoUrl, setSelectedVideoUrl] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [deletingAll, setDeletingAll] = useState(false);

  const loadRecordings = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await recordingsApi.list();
      setRecordings(data);
    } catch (err) {
      console.error('Failed to load recordings:', err);
      setError('Failed to load recordings');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadRecordings();
  }, [loadRecordings]);

  const handleDelete = async (taskId: string) => {
    if (!confirm(`Delete recording for task ${taskId.slice(0, 8)}...?`)) return;
    
    setDeletingId(taskId);
    try {
      await recordingsApi.delete(taskId);
      setRecordings(prev => prev.filter(r => r.task_id !== taskId));
    } catch (err) {
      console.error('Failed to delete recording:', err);
      setError('Failed to delete recording');
    } finally {
      setDeletingId(null);
    }
  };

  const handleDeleteAll = async () => {
    if (!confirm('Delete ALL recordings? This cannot be undone.')) return;
    if (!confirm('Are you sure? This will permanently delete all video and trace files.')) return;
    
    setDeletingAll(true);
    try {
      const result = await recordingsApi.deleteAll();
      console.log('Delete all result:', result);
      setRecordings([]);
    } catch (err) {
      console.error('Failed to delete all recordings:', err);
      setError('Failed to delete all recordings');
    } finally {
      setDeletingAll(false);
    }
  };

  const formatDate = (dateStr: string) => {
    try {
      return new Date(dateStr).toLocaleString();
    } catch {
      return dateStr;
    }
  };

  const totalSize = recordings.reduce(
    (sum, r) => sum + r.video_size_bytes + r.trace_size_bytes, 
    0
  );

  return (
    <div className={cn("bg-card border border-border rounded-xl p-4", className)}>
      {/* Header */}
      <div className="flex items-center justify-between mb-4">
        <div className="flex items-center gap-3">
          <h3 className="font-semibold flex items-center gap-2">
            <Video className="w-5 h-5 text-muted-foreground" />
            Session Recordings
          </h3>
          {recordings.length > 0 && (
            <span className="text-xs text-muted-foreground bg-secondary px-2 py-0.5 rounded-full">
              {recordings.length} recording{recordings.length !== 1 ? 's' : ''}
            </span>
          )}
        </div>
        <div className="flex items-center gap-2">
          {recordings.length > 0 && (
            <span className="text-xs text-muted-foreground flex items-center gap-1">
              <HardDrive className="w-3 h-3" />
              {recordingsApi.formatSize(totalSize)} total
            </span>
          )}
          <button
            onClick={loadRecordings}
            disabled={loading}
            className="p-1.5 hover:bg-secondary rounded-lg transition-colors text-muted-foreground hover:text-foreground disabled:opacity-50"
            title="Refresh"
          >
            <RefreshCw className={cn("w-4 h-4", loading && "animate-spin")} />
          </button>
          <button 
            onClick={handleDeleteAll}
            disabled={recordings.length === 0 || deletingAll}
            className="flex items-center gap-1.5 px-3 py-1.5 text-sm text-red-400 hover:text-red-300 hover:bg-red-500/10 rounded-lg transition-colors disabled:opacity-50"
          >
            {deletingAll ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <Trash2 className="w-4 h-4" />
            )}
            Delete All
          </button>
        </div>
      </div>

      {/* Error state */}
      {error && (
        <div className="flex items-center gap-2 p-3 mb-4 bg-red-500/10 border border-red-500/20 rounded-lg text-red-400 text-sm">
          <AlertCircle className="w-4 h-4 flex-shrink-0" />
          {error}
        </div>
      )}

      {/* Loading state */}
      {loading && recordings.length === 0 && (
        <div className="text-center py-12 text-muted-foreground">
          <Loader2 className="w-8 h-8 animate-spin mx-auto mb-2 opacity-50" />
          <p className="text-sm">Loading recordings...</p>
        </div>
      )}

      {/* Empty state */}
      {!loading && recordings.length === 0 && (
        <div className="text-center py-12 text-muted-foreground">
          <Video className="w-12 h-12 mx-auto mb-3 opacity-30" />
          <p className="text-sm">No recordings yet</p>
          <p className="text-xs mt-1 opacity-70">Run a radar scan to capture session recordings</p>
        </div>
      )}

      {/* Recordings list */}
      {recordings.length > 0 && (
        <div className="space-y-2 max-h-[400px] overflow-y-auto">
          {recordings.map((rec) => (
            <RecordingItem
              key={rec.task_id}
              recording={rec}
              deleting={deletingId === rec.task_id}
              onPlay={() => setSelectedVideoUrl(rec.video_url)}
              onDelete={() => handleDelete(rec.task_id)}
              formatDate={formatDate}
            />
          ))}
        </div>
      )}

      {/* Video Player Modal */}
      {selectedVideoUrl && (
        <div 
          className="fixed inset-0 z-50 bg-black/90 flex items-center justify-center p-8"
          onClick={() => setSelectedVideoUrl(null)}
        >
          <div 
            className="max-w-5xl w-full"
            onClick={(e) => e.stopPropagation()}
          >
            <video 
              src={selectedVideoUrl}
              controls
              autoPlay
              className="w-full rounded-lg shadow-2xl"
            />
            <p className="text-center text-gray-400 text-sm mt-4">
              Click outside or press Escape to close
            </p>
          </div>
        </div>
      )}
    </div>
  );
}

interface RecordingItemProps {
  recording: GrowthRecording;
  deleting: boolean;
  onPlay: () => void;
  onDelete: () => void;
  formatDate: (date: string) => string;
}

function RecordingItem({ recording, deleting, onPlay, onDelete, formatDate }: RecordingItemProps) {
  const { task_id, video_url, trace_url, video_size_bytes, trace_size_bytes, created_at } = recording;
  
  return (
    <div className="flex items-center justify-between p-3 rounded-lg border border-border hover:bg-secondary/30 transition-colors group">
      <div className="flex-1 min-w-0">
        <p className="text-sm font-mono truncate" title={task_id}>
          {task_id.slice(0, 8)}...{task_id.slice(-8)}
        </p>
        <div className="flex items-center gap-3 mt-1 text-xs text-muted-foreground">
          <span className="flex items-center gap-1">
            <Clock className="w-3 h-3" />
            {formatDate(created_at)}
          </span>
          {video_size_bytes > 0 && (
            <span className="flex items-center gap-1">
              <Video className="w-3 h-3" />
              {recordingsApi.formatSize(video_size_bytes)}
            </span>
          )}
          {trace_size_bytes > 0 && (
            <span className="flex items-center gap-1">
              <FileArchive className="w-3 h-3" />
              {recordingsApi.formatSize(trace_size_bytes)}
            </span>
          )}
        </div>
      </div>
      
      <div className="flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
        {/* Play video */}
        {video_url && (
          <button
            onClick={onPlay}
            className="p-1.5 hover:bg-secondary rounded-lg transition-colors text-muted-foreground hover:text-foreground"
            title="Play video"
          >
            <Play className="w-4 h-4" />
          </button>
        )}
        
        {/* Download video */}
        {video_url && (
          <a
            href={video_url}
            download={`${task_id}_video.webm`}
            className="p-1.5 hover:bg-secondary rounded-lg transition-colors text-muted-foreground hover:text-foreground"
            title="Download video"
          >
            <Download className="w-4 h-4" />
          </a>
        )}
        
        {/* Download trace */}
        {trace_url && (
          <a
            href={trace_url}
            download={`${task_id}_trace.zip`}
            className="p-1.5 hover:bg-secondary rounded-lg transition-colors text-muted-foreground hover:text-foreground"
            title="Download Playwright trace"
          >
            <FileArchive className="w-4 h-4" />
          </a>
        )}
        
        {/* Delete */}
        <button
          onClick={onDelete}
          disabled={deleting}
          className="p-1.5 hover:bg-red-500/10 rounded-lg transition-colors text-muted-foreground hover:text-red-400 disabled:opacity-50"
          title="Delete recording"
        >
          {deleting ? (
            <Loader2 className="w-4 h-4 animate-spin" />
          ) : (
            <Trash2 className="w-4 h-4" />
          )}
        </button>
      </div>
    </div>
  );
}

export default RecordingsBrowser;
