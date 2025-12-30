import React, { useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { 
  X, 
  Mail, 
  Calendar, 
  FileText, 
  Image, 
  MessageSquare, 
  Link2,
  Send,
  Loader2
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { Task } from '../tasks/TaskCard';
import apiClient from '@/lib/api/client';

interface ContextRequestModalProps {
  isOpen: boolean;
  onClose: () => void;
  task: Task;
  onRequestCreated: () => void;
}

const CONTEXT_TYPES = [
  { value: 'email', label: 'Email Correspondence', icon: Mail, color: 'bg-purple-100 text-purple-600' },
  { value: 'calendar', label: 'Calendar Event', icon: Calendar, color: 'bg-blue-100 text-blue-600' },
  { value: 'document', label: 'Document/Receipt', icon: FileText, color: 'bg-orange-100 text-orange-600' },
  { value: 'screenshot', label: 'Screenshot', icon: Image, color: 'bg-green-100 text-green-600' },
  { value: 'note', label: 'Additional Notes', icon: MessageSquare, color: 'bg-gray-100 text-gray-600' },
  { value: 'link', label: 'URL/Link', icon: Link2, color: 'bg-cyan-100 text-cyan-600' },
];

export function ContextRequestModal({ isOpen, onClose, task, onRequestCreated }: ContextRequestModalProps) {
  const [selectedType, setSelectedType] = useState('note');
  const [message, setMessage] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    
    if (!message.trim()) {
      setError('Please describe what context is needed');
      return;
    }

    setIsSubmitting(true);
    setError(null);

    try {
      await apiClient.post('/api/v1/context/requests/', {
        task_id: task.id,
        request_type: selectedType,
        message: message.trim(),
        requested_fields: []
      });

      onRequestCreated();
      onClose();
      setMessage('');
      setSelectedType('note');
    } catch (err: any) {
      console.error('Failed to create context request:', err);
      setError(err.response?.data?.detail || 'Failed to create context request');
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <AnimatePresence>
      {isOpen && (
        <>
          {/* Backdrop */}
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={onClose}
            className="fixed inset-0 bg-black/50 backdrop-blur-sm z-50"
          />

          {/* Modal */}
          <motion.div
            initial={{ opacity: 0, scale: 0.95, y: 20 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.95, y: 20 }}
            className="fixed inset-0 z-50 flex items-center justify-center p-4"
          >
            <div className="bg-card rounded-2xl shadow-2xl border border-border w-full max-w-lg overflow-hidden">
              {/* Header */}
              <div className="px-6 py-4 border-b border-border flex items-center justify-between">
                <div>
                  <h2 className="text-lg font-semibold text-foreground">Request Context</h2>
                  <p className="text-sm text-muted-foreground">
                    Specify what additional information is needed
                  </p>
                </div>
                <button
                  onClick={onClose}
                  className="p-2 hover:bg-secondary rounded-lg transition-colors"
                >
                  <X className="w-5 h-5 text-muted-foreground" />
                </button>
              </div>

              {/* Task Summary */}
              <div className="px-6 py-3 bg-secondary/30 border-b border-border">
                <p className="text-xs text-muted-foreground uppercase tracking-wider mb-1">Task</p>
                <p className="text-sm font-medium text-foreground truncate">{task.summary}</p>
              </div>

              {/* Form */}
              <form onSubmit={handleSubmit} className="p-6 space-y-5">
                {/* Context Type Selection */}
                <div>
                  <label className="block text-sm font-medium text-foreground mb-3">
                    What type of context is needed?
                  </label>
                  <div className="grid grid-cols-2 gap-2">
                    {CONTEXT_TYPES.map(type => {
                      const Icon = type.icon;
                      const isSelected = selectedType === type.value;
                      return (
                        <button
                          key={type.value}
                          type="button"
                          onClick={() => setSelectedType(type.value)}
                          className={cn(
                            "flex items-center gap-3 px-4 py-3 rounded-xl border-2 transition-all text-left",
                            isSelected 
                              ? "border-primary bg-primary/5" 
                              : "border-transparent bg-secondary/50 hover:bg-secondary"
                          )}
                        >
                          <div className={cn("p-2 rounded-lg", type.color)}>
                            <Icon className="w-4 h-4" />
                          </div>
                          <span className={cn(
                            "text-sm font-medium",
                            isSelected ? "text-primary" : "text-foreground"
                          )}>
                            {type.label}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </div>

                {/* Message */}
                <div>
                  <label className="block text-sm font-medium text-foreground mb-2">
                    Describe what's needed
                  </label>
                  <textarea
                    value={message}
                    onChange={(e) => setMessage(e.target.value)}
                    placeholder="e.g., 'Please provide the original email from the vendor confirming this purchase' or 'Need the calendar event that corresponds to this expense'"
                    rows={4}
                    className={cn(
                      "w-full px-4 py-3 rounded-xl border bg-background text-foreground placeholder:text-muted-foreground resize-none",
                      "focus:outline-none focus:ring-2 focus:ring-primary/50 focus:border-primary",
                      error ? "border-red-300" : "border-border"
                    )}
                  />
                  {error && (
                    <p className="mt-2 text-sm text-red-500">{error}</p>
                  )}
                </div>

                {/* Quick Suggestions */}
                <div>
                  <p className="text-xs text-muted-foreground mb-2">Quick suggestions:</p>
                  <div className="flex flex-wrap gap-2">
                    {[
                      "Need vendor confirmation email",
                      "Missing receipt/invoice",
                      "Which project is this for?",
                      "Need approval from manager"
                    ].map(suggestion => (
                      <button
                        key={suggestion}
                        type="button"
                        onClick={() => setMessage(suggestion)}
                        className="px-3 py-1.5 text-xs bg-secondary hover:bg-secondary/80 text-muted-foreground rounded-full transition-colors"
                      >
                        {suggestion}
                      </button>
                    ))}
                  </div>
                </div>

                {/* Actions */}
                <div className="flex gap-3 pt-2">
                  <button
                    type="button"
                    onClick={onClose}
                    className="flex-1 px-4 py-3 bg-secondary hover:bg-secondary/80 text-foreground rounded-xl font-medium transition-colors"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={isSubmitting || !message.trim()}
                    className={cn(
                      "flex-1 flex items-center justify-center gap-2 px-4 py-3 rounded-xl font-medium transition-all",
                      isSubmitting || !message.trim()
                        ? "bg-primary/50 text-primary-foreground/50 cursor-not-allowed"
                        : "bg-primary hover:bg-primary/90 text-primary-foreground"
                    )}
                  >
                    {isSubmitting ? (
                      <>
                        <Loader2 className="w-5 h-5 animate-spin" />
                        Sending...
                      </>
                    ) : (
                      <>
                        <Send className="w-5 h-5" />
                        Send Request
                      </>
                    )}
                  </button>
                </div>
              </form>
            </div>
          </motion.div>
        </>
      )}
    </AnimatePresence>
  );
}

