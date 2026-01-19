/**
 * Hook for receiving thumbnail stream of all browser workers.
 * 
 * Connects to the browser-service WebSocket endpoint and receives
 * periodic updates with thumbnails of all active workers.
 * 
 * Features auto-reconnection to handle transient disconnections.
 */
import { useEffect, useRef, useState, useCallback } from 'react';
import { workersApi } from '../api/growth';
import type { WorkerThumbnail, ThumbnailsMessage } from '../types/growth';

interface UseThumbnailStreamOptions {
  /** Whether to automatically connect on mount */
  autoConnect?: boolean;
  /** Enable auto-reconnection on disconnect (default: true) */
  autoReconnect?: boolean;
  /** Max reconnection attempts (default: 5) */
  maxReconnectAttempts?: number;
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
  const { 
    autoConnect = true, 
    autoReconnect = true,
    maxReconnectAttempts = 5,
    onConnectionChange, 
    onThumbnails 
  } = options;
  
  const wsRef = useRef<WebSocket | null>(null);
  const [thumbnails, setThumbnails] = useState<WorkerThumbnail[]>([]);
  const [connected, setConnected] = useState(false);
  const [error, setError] = useState<string | null>(null);
  
  // Reconnection state
  const reconnectAttemptsRef = useRef(0);
  const reconnectTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const isMountedRef = useRef(true);
  const isIntentionalCloseRef = useRef(false);
  
  // Store callbacks in refs to avoid re-creating functions
  const onConnectionChangeRef = useRef(onConnectionChange);
  const onThumbnailsRef = useRef(onThumbnails);
  
  useEffect(() => {
    onConnectionChangeRef.current = onConnectionChange;
  }, [onConnectionChange]);
  
  useEffect(() => {
    onThumbnailsRef.current = onThumbnails;
  }, [onThumbnails]);

  const clearReconnectTimeout = useCallback(() => {
    if (reconnectTimeoutRef.current) {
      clearTimeout(reconnectTimeoutRef.current);
      reconnectTimeoutRef.current = null;
    }
  }, []);

  const disconnect = useCallback(() => {
    isIntentionalCloseRef.current = true;
    clearReconnectTimeout();
    if (wsRef.current) {
      wsRef.current.close(1000, 'Client disconnect');
      wsRef.current = null;
    }
    setConnected(false);
  }, [clearReconnectTimeout]);

  const connect = useCallback(() => {
    // Don't reconnect if already connected or connecting
    if (wsRef.current?.readyState === WebSocket.OPEN || 
        wsRef.current?.readyState === WebSocket.CONNECTING) {
      return;
    }
    
    // Close existing connection if in closing state
    if (wsRef.current) {
      wsRef.current.close();
      wsRef.current = null;
    }
    
    isIntentionalCloseRef.current = false;
    setError(null);
    
    try {
      const wsUrl = workersApi.getThumbnailsUrl();
      const ws = new WebSocket(wsUrl);
      wsRef.current = ws;
      
      ws.onopen = () => {
        console.log('[ThumbnailStream] Connected');
        reconnectAttemptsRef.current = 0; // Reset on successful connection
        setConnected(true);
        onConnectionChangeRef.current?.(true);
      };
      
      ws.onclose = (event) => {
        console.log('[ThumbnailStream] Disconnected:', event.code, event.reason);
        wsRef.current = null;
        setConnected(false);
        onConnectionChangeRef.current?.(false);
        
        // Auto-reconnect if not intentionally closed and still mounted
        if (!isIntentionalCloseRef.current && 
            autoReconnect && 
            isMountedRef.current && 
            reconnectAttemptsRef.current < maxReconnectAttempts) {
          reconnectAttemptsRef.current++;
          const delay = Math.min(1000 * Math.pow(2, reconnectAttemptsRef.current - 1), 10000);
          console.log(`[ThumbnailStream] Reconnecting in ${delay}ms (attempt ${reconnectAttemptsRef.current}/${maxReconnectAttempts})`);
          
          reconnectTimeoutRef.current = setTimeout(() => {
            if (isMountedRef.current && !isIntentionalCloseRef.current) {
              connect();
            }
          }, delay);
        } else if (reconnectAttemptsRef.current >= maxReconnectAttempts) {
          setError('Max reconnection attempts reached');
        }
      };
      
      ws.onerror = () => {
        // Error will be followed by close event, don't set error here
        console.error('[ThumbnailStream] WebSocket error');
      };
      
      ws.onmessage = (event) => {
        if (event.data === 'ping') {
          ws.send('pong');
          return;
        }
        
        try {
          const message: ThumbnailsMessage = JSON.parse(event.data);
          if (message.workers) {
            setThumbnails(message.workers);
            onThumbnailsRef.current?.(message.workers);
          }
        } catch (err) {
          console.error('[ThumbnailStream] Parse error:', err);
        }
      };
    } catch (err) {
      console.error('[ThumbnailStream] Failed to create WebSocket:', err);
      setError(`Failed to connect: ${err instanceof Error ? err.message : String(err)}`);
    }
  }, [autoReconnect, maxReconnectAttempts]);

  // Auto-connect on mount, disconnect on unmount
  useEffect(() => {
    isMountedRef.current = true;
    
    if (autoConnect) {
      // Small delay to allow component to fully mount
      const timeoutId = setTimeout(() => {
        if (isMountedRef.current) {
          connect();
        }
      }, 50);
      
      return () => {
        clearTimeout(timeoutId);
        isMountedRef.current = false;
        isIntentionalCloseRef.current = true;
        clearReconnectTimeout();
        if (wsRef.current) {
          wsRef.current.close(1000, 'Component unmount');
          wsRef.current = null;
        }
      };
    }
    
    return () => {
      isMountedRef.current = false;
      isIntentionalCloseRef.current = true;
      clearReconnectTimeout();
      if (wsRef.current) {
        wsRef.current.close(1000, 'Component unmount');
        wsRef.current = null;
      }
    };
  }, [autoConnect, connect, clearReconnectTimeout]);

  return {
    thumbnails,
    connected,
    error,
    connect,
    disconnect,
  };
}

export default useThumbnailStream;
