/**
 * Hook for MJPEG streaming from a browser worker.
 * 
 * Connects to the browser-service WebSocket endpoint for a specific worker
 * and renders frames to a canvas element.
 */
import { useEffect, useRef, useState, useCallback } from 'react';
import { workersApi } from '../api/growth';

interface UseWorkerStreamOptions {
  /** Whether to automatically connect when workerId is set */
  autoConnect?: boolean;
  /** Callback when connection status changes */
  onConnectionChange?: (connected: boolean) => void;
}

interface UseWorkerStreamReturn {
  /** Ref to attach to canvas element */
  canvasRef: React.RefObject<HTMLCanvasElement | null>;
  /** Whether currently connected to the stream */
  connected: boolean;
  /** Last error message, if any */
  error: string | null;
  /** Manually connect to the stream */
  connect: () => void;
  /** Manually disconnect from the stream */
  disconnect: () => void;
  /** Number of frames received */
  frameCount: number;
}

export function useWorkerStream(
  workerId: string | null,
  options: UseWorkerStreamOptions = {}
): UseWorkerStreamReturn {
  const { autoConnect = true, onConnectionChange } = options;
  
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const [connected, setConnected] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [frameCount, setFrameCount] = useState(0);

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
    if (!workerId) return;
    
    // Disconnect existing connection
    disconnect();
    
    setError(null);
    
    try {
      const wsUrl = workersApi.getStreamUrl(workerId);
      const ws = new WebSocket(wsUrl);
      wsRef.current = ws;
      
      ws.onopen = () => {
        console.log(`[WorkerStream] Connected to ${workerId}`);
        handleConnectionChange(true);
      };
      
      ws.onclose = (event) => {
        console.log(`[WorkerStream] Disconnected from ${workerId}:`, event.code, event.reason);
        handleConnectionChange(false);
        
        if (event.code !== 1000) {
          setError(`Connection closed: ${event.reason || 'Unknown reason'}`);
        }
      };
      
      ws.onerror = (event) => {
        console.error(`[WorkerStream] Error for ${workerId}:`, event);
        setError('WebSocket connection error');
      };
      
      ws.onmessage = async (event) => {
        // Handle ping messages
        if (typeof event.data === 'string') {
          if (event.data === 'ping') {
            ws.send('pong');
          }
          return;
        }
        
        // Handle binary frame data (JPEG)
        if (!canvasRef.current) return;
        
        try {
          const blob = event.data;
          const bitmap = await createImageBitmap(blob);
          
          const canvas = canvasRef.current;
          const ctx = canvas.getContext('2d');
          
          if (ctx) {
            // Resize canvas if needed
            if (canvas.width !== bitmap.width || canvas.height !== bitmap.height) {
              canvas.width = bitmap.width;
              canvas.height = bitmap.height;
            }
            
            ctx.drawImage(bitmap, 0, 0);
            setFrameCount(prev => prev + 1);
          }
          
          bitmap.close();
        } catch (err) {
          console.error('[WorkerStream] Frame decode error:', err);
        }
      };
    } catch (err) {
      console.error('[WorkerStream] Failed to create WebSocket:', err);
      setError(`Failed to connect: ${err instanceof Error ? err.message : String(err)}`);
    }
  }, [workerId, disconnect, handleConnectionChange]);

  // Auto-connect when workerId changes
  useEffect(() => {
    if (autoConnect && workerId) {
      connect();
    }
    
    return () => {
      disconnect();
    };
  }, [workerId, autoConnect, connect, disconnect]);

  return {
    canvasRef,
    connected,
    error,
    connect,
    disconnect,
    frameCount,
  };
}

export default useWorkerStream;
