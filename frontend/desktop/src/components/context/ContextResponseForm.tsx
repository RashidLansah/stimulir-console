import React, { useState } from 'react';
import { motion } from 'framer-motion';
import { 
  Mail, 
  Calendar, 
  FileText, 
  Image, 
  MessageSquare, 
  Link2,
  Plus,
  Send,
  Loader2,
  X
} from 'lucide-react';
import { cn } from '@/lib/utils';
import apiClient from '@/lib/api/client';

interface ContextRequest {
  id: string;
  task_id: string;
  request_type: string;
  message: string;
  status: string;
  created_at: string;
}

interface ContextResponseFormProps {
  request: ContextRequest;
  onResponseAdded: () => void;
  onCancel: () => void;
}

const CONTEXT_TYPE_ICONS: Record<string, any> = {
  email: Mail,
  calendar: Calendar,
  document: FileText,
  screenshot: Image,
  note: MessageSquare,
  link: Link2,
};

export function ContextResponseForm({ request, onResponseAdded, onCancel }: ContextResponseFormProps) {
  const [responseType, setResponseType] = useState(request.request_type);
  const [title, setTitle] = useState('');
  const [content, setContent] = useState('');
  const [url, setUrl] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    
    if (!title.trim()) {
      setError('Please provide a title');
      return;
    }

    setIsSubmitting(true);
    setError(null);

    try {
      await apiClient.post('/api/v1/context/responses/', {
        request_id: request.id,
        context_type: responseType,
        title: title.trim(),
        content: content.trim() || null,
        url: url.trim() || null,
        metadata: {},
        source: 'manual'
      });

      onResponseAdded();
      setTitle('');
      setContent('');
      setUrl('');
    } catch (err: any) {
      console.error('Failed to add context:', err);
      setError(err.response?.data?.detail || 'Failed to add context');
    } finally {
      setIsSubmitting(false);
    }
  };

  const Icon = CONTEXT_TYPE_ICONS[responseType] || MessageSquare;

  return (
    <motion.div
      initial={{ opacity: 0, height: 0 }}
      animate={{ opacity: 1, height: 'auto' }}
      exit={{ opacity: 0, height: 0 }}
      className="bg-secondary/50 rounded-xl p-4 border border-border"
    >
      <div className="flex items-center justify-between mb-4">
        <div className="flex items-center gap-2">
          <Plus className="w-4 h-4 text-primary" />
          <span className="text-sm font-medium text-foreground">Add Context</span>
        </div>
        <button
          onClick={onCancel}
          className="p-1 hover:bg-secondary rounded transition-colors"
        >
          <X className="w-4 h-4 text-muted-foreground" />
        </button>
      </div>

      <form onSubmit={handleSubmit} className="space-y-4">
        {/* Type Selection */}
        <div className="flex gap-2 flex-wrap">
          {Object.entries(CONTEXT_TYPE_ICONS).map(([type, TypeIcon]) => (
            <button
              key={type}
              type="button"
              onClick={() => setResponseType(type)}
              className={cn(
                "flex items-center gap-2 px-3 py-1.5 rounded-lg text-xs font-medium transition-all",
                responseType === type
                  ? "bg-primary text-primary-foreground"
                  : "bg-secondary hover:bg-secondary/80 text-muted-foreground"
              )}
            >
              <TypeIcon className="w-3.5 h-3.5" />
              {type.charAt(0).toUpperCase() + type.slice(1)}
            </button>
          ))}
        </div>

        {/* Title */}
        <input
          type="text"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder="Title (e.g., 'Confirmation email from vendor')"
          className={cn(
            "w-full px-3 py-2 rounded-lg border bg-background text-sm",
            "focus:outline-none focus:ring-2 focus:ring-primary/50 focus:border-primary",
            error ? "border-red-300" : "border-border"
          )}
        />

        {/* Content or URL based on type */}
        {responseType === 'link' ? (
          <input
            type="url"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="https://..."
            className="w-full px-3 py-2 rounded-lg border border-border bg-background text-sm focus:outline-none focus:ring-2 focus:ring-primary/50 focus:border-primary"
          />
        ) : (
          <textarea
            value={content}
            onChange={(e) => setContent(e.target.value)}
            placeholder="Add details, notes, or paste content..."
            rows={3}
            className="w-full px-3 py-2 rounded-lg border border-border bg-background text-sm resize-none focus:outline-none focus:ring-2 focus:ring-primary/50 focus:border-primary"
          />
        )}

        {error && (
          <p className="text-sm text-red-500">{error}</p>
        )}

        {/* Submit */}
        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={onCancel}
            className="px-4 py-2 text-sm bg-secondary hover:bg-secondary/80 text-foreground rounded-lg transition-colors"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={isSubmitting || !title.trim()}
            className={cn(
              "flex items-center gap-2 px-4 py-2 text-sm rounded-lg font-medium transition-all",
              isSubmitting || !title.trim()
                ? "bg-primary/50 text-primary-foreground/50 cursor-not-allowed"
                : "bg-primary hover:bg-primary/90 text-primary-foreground"
            )}
          >
            {isSubmitting ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <Send className="w-4 h-4" />
            )}
            Add Context
          </button>
        </div>
      </form>
    </motion.div>
  );
}

