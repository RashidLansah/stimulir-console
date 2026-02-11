import React, { createContext, useContext, useState, useCallback, ReactNode, useRef } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { Check, X, AlertCircle, Info, MessageSquare, SkipForward, Undo2 } from 'lucide-react';
import { cn } from '@/lib/utils';

type ToastType = 'success' | 'error' | 'info' | 'warning' | 'approve' | 'reject' | 'context' | 'skip';

interface Toast {
  id: string;
  message: string;
  type: ToastType;
  duration?: number;
  onUndo?: () => void;
}

interface ToastOptions {
  dedupeKey?: string;
  dedupeMs?: number;
}

interface ToastContextValue {
  toasts: Toast[];
  addToast: (
    message: string,
    type?: ToastType,
    duration?: number,
    onUndo?: () => void,
    options?: ToastOptions,
  ) => void;
  removeToast: (id: string) => void;
}

const ToastContext = createContext<ToastContextValue | undefined>(undefined);

export function useToast() {
  const context = useContext(ToastContext);
  if (!context) {
    throw new Error('useToast must be used within a ToastProvider');
  }
  return context;
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const dedupeRef = useRef<Map<string, number>>(new Map());

  const addToast = useCallback((
    message: string,
    type: ToastType = 'info',
    duration = 3000,
    onUndo?: () => void,
    options?: ToastOptions,
  ) => {
    const dedupeKey = options?.dedupeKey;
    if (dedupeKey) {
      const now = Date.now();
      const dedupeMs = options?.dedupeMs ?? 60000;
      const previous = dedupeRef.current.get(dedupeKey) ?? 0;
      if (now - previous < dedupeMs) {
        return;
      }
      dedupeRef.current.set(dedupeKey, now);
    }
    const id = Math.random().toString(36).slice(2);
    setToasts(prev => [...prev, { id, message, type, duration, onUndo }]);
    
    if (duration > 0) {
      setTimeout(() => {
        removeToast(id);
      }, duration);
    }
  }, []);

  const removeToast = useCallback((id: string) => {
    setToasts(prev => prev.filter(t => t.id !== id));
  }, []);

  return (
    <ToastContext.Provider value={{ toasts, addToast, removeToast }}>
      {children}
      <ToastContainer />
    </ToastContext.Provider>
  );
}

function ToastContainer() {
  const { toasts, removeToast } = useToast();

  return (
    <div className="fixed bottom-4 right-4 z-50 flex flex-col gap-2 max-w-sm">
      <AnimatePresence mode="popLayout">
        {toasts.map(toast => (
          <ToastItem key={toast.id} toast={toast} onClose={() => removeToast(toast.id)} />
        ))}
      </AnimatePresence>
    </div>
  );
}

function ToastItem({ toast, onClose }: { toast: Toast; onClose: () => void }) {
  const config = getToastConfig(toast.type);
  
  const handleUndo = () => {
    if (toast.onUndo) {
      toast.onUndo();
    }
    onClose();
  };
  
  return (
    <motion.div
      layout
      initial={{ opacity: 0, y: 50, scale: 0.9 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      exit={{ opacity: 0, x: 100, scale: 0.9 }}
      transition={{ type: 'spring', stiffness: 400, damping: 30 }}
      className={cn(
        "flex items-center gap-3 px-4 py-3 rounded-lg shadow-lg border backdrop-blur-sm",
        config.bgColor,
        config.borderColor
      )}
    >
      <div className={cn("p-1 rounded-full", config.iconBg)}>
        {config.icon}
      </div>
      <p className={cn("text-sm font-medium flex-1", config.textColor)}>{toast.message}</p>
      
      {/* Undo Button */}
      {toast.onUndo && (
        <button
          onClick={handleUndo}
          className={cn(
            "flex items-center gap-1 px-2 py-1 rounded text-xs font-bold transition-colors",
            toast.type === 'approve' || toast.type === 'reject' || toast.type === 'context' || toast.type === 'skip'
              ? "bg-white/20 hover:bg-white/30 text-white"
              : "bg-black/10 hover:bg-black/20 text-gray-700"
          )}
        >
          <Undo2 className="w-3 h-3" />
          Undo
        </button>
      )}
      
      <button
        onClick={onClose}
        className={cn(
          "p-1 rounded transition-colors",
          toast.type === 'approve' || toast.type === 'reject' || toast.type === 'context' || toast.type === 'skip'
            ? "hover:bg-white/20"
            : "hover:bg-black/10"
        )}
      >
        <X className={cn("w-4 h-4", 
          toast.type === 'approve' || toast.type === 'reject' || toast.type === 'context' || toast.type === 'skip'
            ? "text-white/70"
            : "text-gray-500"
        )} />
      </button>
    </motion.div>
  );
}

function getToastConfig(type: ToastType) {
  const configs = {
    success: {
      icon: <Check className="w-4 h-4 text-green-600" />,
      bgColor: 'bg-green-50',
      borderColor: 'border-green-200',
      textColor: 'text-green-800',
      iconBg: 'bg-green-100'
    },
    error: {
      icon: <X className="w-4 h-4 text-red-600" />,
      bgColor: 'bg-red-50',
      borderColor: 'border-red-200',
      textColor: 'text-red-800',
      iconBg: 'bg-red-100'
    },
    info: {
      icon: <Info className="w-4 h-4 text-blue-600" />,
      bgColor: 'bg-blue-50',
      borderColor: 'border-blue-200',
      textColor: 'text-blue-800',
      iconBg: 'bg-blue-100'
    },
    warning: {
      icon: <AlertCircle className="w-4 h-4 text-yellow-600" />,
      bgColor: 'bg-yellow-50',
      borderColor: 'border-yellow-200',
      textColor: 'text-yellow-800',
      iconBg: 'bg-yellow-100'
    },
    approve: {
      icon: <Check className="w-4 h-4 text-white" />,
      bgColor: 'bg-green-500',
      borderColor: 'border-green-600',
      textColor: 'text-white',
      iconBg: 'bg-green-600'
    },
    reject: {
      icon: <X className="w-4 h-4 text-white" />,
      bgColor: 'bg-red-500',
      borderColor: 'border-red-600',
      textColor: 'text-white',
      iconBg: 'bg-red-600'
    },
    context: {
      icon: <MessageSquare className="w-4 h-4 text-white" />,
      bgColor: 'bg-blue-500',
      borderColor: 'border-blue-600',
      textColor: 'text-white',
      iconBg: 'bg-blue-600'
    },
    skip: {
      icon: <SkipForward className="w-4 h-4 text-white" />,
      bgColor: 'bg-gray-500',
      borderColor: 'border-gray-600',
      textColor: 'text-white',
      iconBg: 'bg-gray-600'
    }
  };
  
  return configs[type] || configs.info;
}
