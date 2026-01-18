/**
 * Hook for receiving thumbnail stream of all browser workers.
 * 
 * Connects to the browser-service WebSocket endpoint and receives
 * periodic updates with thumbnails of all active workers.
 */
import { useEffect, useRef, useState, useCallback } from 'react';
import { workersApi } from '../api/growth';
import type { WorkerThumbnail, ThumbnailsMessage } from '../types/growth';

interface UseThumbnailStreamOptions {
  /** Whether to automatically connect on mount */
  autoConnect?: boolean;
  /** Callback when connection status changes */
  onConnectionChange?: (connected: boolean) => void;
  /** Callback when thumbnails are received */
  onThumbnails?: (thumbnails: WorkerThumbnail[]) => void;
}

interface UseThumbnailStreamReturn {
  /** Array of worker thumbnails */
  thumbnails: WorkerThumbnail[];
  /** Whether currently connected to the stream */
  connected: boolean;
  /** Last error message, if any */
  error: string | null;
  /** Manually connect to the stream */
  connect: () => void;
  /** Manually disconnect from the stream */
  disconnect: () => void;
}

export function useThumbnailStream(
  options: UseThumbnailStreamOptions = {}
): UseThumbnailStreamReturn {
  const { autoConnect = true, onConnectionChange, onThumbnails } = options;
  
  const wsRef = useRef<WebSocket | null>(null);
  const [thumbnails, setThumbnails] = useState<WorkerThumbnail[]>([]);
  const [connected, setConnected] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleConnectionChange = useCallback((isConnected: boolean) => {
    setConnected(isConnected);
    onConnectionChange?.(isConnected);
  }, [onConnectionChange]);

  const disconnect = useCallback(() => {
    if (wsRef.current) {
      wsRef.current.close();
      wsRef.current = null;
    }
    handleConnectionChange(false);
  }, [handleConnectionChange]);

  const connect = useCallback(() => {
    // Disconnect existing connection
    disconnect();
    
    setError(null);
    
    try {
      const wsUrl = workersApi.getThumbnailsUrl();
      const ws = new WebSocket(wsUrl);
      wsRef.current = ws;
      
      ws.onopen = () => {
        console.log('[ThumbnailStream] Connected');
        handleConnectionChange(true);
      };
      
      ws.onclose = (event) => {
        console.log('[ThumbnailStream] Disconnected:', event.code, event.reason);
        handleConnectionChange(false);
        
        if (event.code !== 1000) {
          setError(`Connection closed: ${event.reason || 'Unknown reason'}`);
        }
      };
      
      ws.onerror = (event) => {
        console.error('[ThumbnailStream] Error:', event);
        setError('WebSocket connection error');
      };
      
      ws.onmessage = (event) => {
        // Handle ping messages
        if (event.data === 'ping') {
          ws.send('pong');
          return;
        }
        
        try {
          const message: ThumbnailsMessage = JSON.parse(event.data);
          
          if (message.workers) {
            setThumbnails(message.workers);
            onThumbnails?.(message.workers);
          }
        } catch (err) {
          console.error('[ThumbnailStream] Parse error:', err);
        }
      };
    } catch (err) {
      console.error('[ThumbnailStream] Failed to create WebSocket:', err);
      setError(`Failed to connect: ${err instanceof Error ? err.message : String(err)}`);
    }
  }, [disconnect, handleConnectionChange, onThumbnails]);

  // Auto-connect on mount
  useEffect(() => {
    if (autoConnect) {
      connect();
    }
    
    return () => {
      disconnect();
    };
  }, [autoConnect, connect, disconnect]);

  return {
    thumbnails,
    connected,
    error,
    connect,
    disconnect,
  };
}

export default useThumbnailStream;
