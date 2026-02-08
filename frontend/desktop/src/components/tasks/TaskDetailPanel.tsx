import React, { useState, useEffect } from 'react';
import { Task } from './TaskCard';
import { cn } from '@/lib/utils';
import {
  X,
  FileText,
  Receipt,
  RefreshCw,
  Clock,
  TrendingUp,
  TrendingDown,
  Minus,
  ExternalLink,
  Calendar,
  Mail,
  Link2,
  User,
  Building2,
  Tag,
  ChevronRight,
  Check,
  RotateCcw,
  MessageSquare,
  Plus,
  Image,
  AlertCircle,
  CheckCircle,
  Trash2,
  Unplug,
  Video
} from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { ContextResponseForm } from '../context/ContextResponseForm';
import { AgentInputForm } from '../context/AgentInputForm';
import { VideoReplayViewer } from '../replay/VideoReplayViewer';
import apiClient from '@/lib/api/client';

const formatExtractedValue = (value: any) => {
  if (value === null || value === undefined) return '';
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  try {
    const json = JSON.stringify(value);
    if (!json) return String(value);
    return json.length > 160 ? `${json.slice(0, 157)}…` : json;
  } catch {
    return String(value);
  }
};

interface ContextResponse {
  id: string;
  context_type: string;
  title: string;
  content?: string;
  url?: string;
  source: string;
  created_at: string;
}

interface ContextRequest {
  id: string;
  task_id: string;
  request_type: string;
  message: string;
  status: string;
  created_at: string;
  responses: ContextResponse[];
  // Agent GUI Protocol fields
  input_schema?: Record<string, any>;
  requested_by_agent?: boolean;
  agent_context?: {
    reason?: string;
    step?: string;
    attempts?: number;
    url?: string;
    [key: string]: any;
  };
}

interface TaskDetailPanelProps {
  task: Task | null;
  onClose: () => void;
  onStatusChange?: (taskId: string, newStatus: string) => void;
  onRequestContext?: (task: Task) => void;
  onDelete?: (taskId: string) => void;
  onCancelContextRequest?: (taskId: string) => void;
}

const getConfidenceColor = (score: number | null) => {
  if (score === null) return { bg: "bg-gray-100", text: "text-gray-500", border: "border-gray-300" };
  if (score >= 90) return { bg: "bg-green-100", text: "text-green-700", border: "border-green-300" };
  if (score >= 70) return { bg: "bg-yellow-100", text: "text-yellow-700", border: "border-yellow-300" };
  if (score >= 50) return { bg: "bg-orange-100", text: "text-orange-700", border: "border-orange-300" };
  return { bg: "bg-red-100", text: "text-red-700", border: "border-red-300" };
};

const getTypeIcon = (type: Task['type']) => {
  switch (type) {
    case 'invoice': return <FileText className="w-5 h-5" />;
    case 'expense': return <Receipt className="w-5 h-5" />;
    case 'reconciliation': return <RefreshCw className="w-5 h-5" />;
    default: return <FileText className="w-5 h-5" />;
  }
};

const formatCurrency = (amount: number, currency: string = 'GBP') => {
  const symbols: Record<string, string> = { GBP: '£', USD: '$', EUR: '€' };
  return `${symbols[currency] || currency} ${amount.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
};

const CONTEXT_TYPE_ICONS: Record<string, React.ReactNode> = {
  email: <Mail className="w-4 h-4" />,
  calendar: <Calendar className="w-4 h-4" />,
  document: <FileText className="w-4 h-4" />,
  screenshot: <Image className="w-4 h-4" />,
  note: <MessageSquare className="w-4 h-4" />,
  link: <Link2 className="w-4 h-4" />,
};

const CONTEXT_TYPE_COLORS: Record<string, string> = {
  email: "bg-purple-100 text-purple-600",
  calendar: "bg-blue-100 text-blue-600",
  document: "bg-orange-100 text-orange-600",
  screenshot: "bg-green-100 text-green-600",
  note: "bg-gray-100 text-gray-600",
  link: "bg-cyan-100 text-cyan-600",
};

export function TaskDetailPanel({ task, onClose, onStatusChange, onRequestContext, onDelete, onCancelContextRequest }: TaskDetailPanelProps) {
  const [contextRequests, setContextRequests] = useState<ContextRequest[]>([]);
  const [loadingContext, setLoadingContext] = useState(false);
  const [showAddContext, setShowAddContext] = useState<string | null>(null);
  const [showVideoReplay, setShowVideoReplay] = useState(false);
  const [cancellingRequest, setCancellingRequest] = useState(false);

  // Fetch context requests when task changes
  useEffect(() => {
    if (task) {
      fetchContextRequests();
    }
  }, [task?.id]);

  const fetchContextRequests = async () => {
    if (!task) return;
    setLoadingContext(true);
    try {
      const response = await apiClient.get(`/api/v1/context/requests/task/${task.id}`);
      // Filter out cancelled requests
      const activeRequests = (response.data || []).filter(
        (r: ContextRequest) => r.status !== 'cancelled'
      );
      setContextRequests(activeRequests);
    } catch (error) {
      console.log('No context requests found or error fetching:', error);
      setContextRequests([]);
    } finally {
      setLoadingContext(false);
    }
  };

  const handleContextAdded = () => {
    fetchContextRequests();
    setShowAddContext(null);
  };

  const handleCancelContextRequest = async (requestId: string) => {
    if (!task) return;
    setCancellingRequest(true);
    try {
      await apiClient.delete(`/api/v1/context/requests/${requestId}`);
      // Immediately remove the cancelled request from local state for instant UI feedback
      setContextRequests(prev => prev.filter(r => r.id !== requestId));
      // Notify parent to update task status
      if (onCancelContextRequest) {
        onCancelContextRequest(task.id);
      }
    } catch (error) {
      console.error('Failed to cancel context request:', error);
    } finally {
      setCancellingRequest(false);
    }
  };

  return (
    <AnimatePresence>
      {task && (
        <motion.div
          initial={{ opacity: 0, x: 20 }}
          animate={{ opacity: 1, x: 0 }}
          exit={{ opacity: 0, x: 20 }}
          transition={{ type: 'spring', stiffness: 300, damping: 30 }}
          className="bg-card border-l border-border h-full flex flex-col overflow-hidden"
        >
          {/* Header */}
          <div className="px-6 py-4 border-b border-border flex items-center justify-between">
            <div className="flex items-center gap-3">
              <div className={cn("p-2 rounded-lg", getTypeColor(task.type))}>
                {getTypeIcon(task.type)}
              </div>
              <div>
                <h2 className="text-lg font-semibold text-foreground">Task Details</h2>
                <p className="text-xs text-muted-foreground">ID: {task.id.slice(0, 8)}</p>
              </div>
            </div>
            <div className="flex items-center gap-2">
              {/* Source Disconnected Indicator */}
              {(task.sourceStatus === 'disconnected' || task.sourceStatus === 'expired') && (
                <div className="flex items-center gap-1 px-2 py-1 bg-amber-100 text-amber-700 rounded-full text-xs font-medium">
                  <Unplug className="w-3 h-3" />
                  <span>Source {task.sourceStatus}</span>
                </div>
              )}
              {/* Delete Button */}
              {onDelete && (
                <button
                  onClick={() => onDelete(task.id)}
                  className="p-2 hover:bg-red-50 hover:text-red-600 rounded-lg transition-colors text-muted-foreground"
                  title="Delete task"
                >
                  <Trash2 className="w-5 h-5" />
                </button>
              )}
              <button
                onClick={onClose}
                className="p-2 hover:bg-secondary rounded-lg transition-colors"
              >
                <X className="w-5 h-5 text-muted-foreground" />
              </button>
            </div>
          </div>

          {/* Content */}
          <div className="flex-1 overflow-y-auto p-6 space-y-6">
            {/* Summary */}
            <div>
              <h3 className="text-xl font-semibold text-foreground mb-2">{task.summary}</h3>
              <div className="flex items-center gap-3 text-sm text-muted-foreground">
                <span className={cn("px-2 py-1 rounded-full text-xs font-medium capitalize", getStatusColor(task.status))}>
                  {task.status.replace('_', ' ')}
                </span>
                <span className="flex items-center gap-1">
                  <Clock className="w-4 h-4" />
                  {formatDate(task.createdAt)}
                </span>
              </div>
            </div>

            {/* Amount */}
            {task.amount && (
              <div className="bg-secondary/50 rounded-xl p-4">
                <p className="text-sm text-muted-foreground mb-1">Amount</p>
                <p className="text-3xl font-bold text-foreground">
                  {formatCurrency(task.amount, task.currency)}
                </p>
              </div>
            )}

            {/* Confidence Score */}
            <div className={cn("rounded-xl p-4", getConfidenceColor(task.confidence).bg)}>
              <div className="flex items-center justify-between mb-2">
                <p className="text-sm font-medium">AI Confidence</p>
                <div className="flex items-center gap-2">
                  {task.confidence === null ? (
                    <Minus className={cn("w-5 h-5", getConfidenceColor(task.confidence).text)} />
                  ) : task.confidence >= 70 ? (
                    <TrendingUp className={cn("w-5 h-5", getConfidenceColor(task.confidence).text)} />
                  ) : task.confidence >= 50 ? (
                    <Minus className={cn("w-5 h-5", getConfidenceColor(task.confidence).text)} />
                  ) : (
                    <TrendingDown className={cn("w-5 h-5", getConfidenceColor(task.confidence).text)} />
                  )}
                  <span className={cn("text-2xl font-bold", getConfidenceColor(task.confidence).text)}>
                    {task.confidence === null ? 'N/A' : `${parseFloat(task.confidence.toFixed(2))}%`}
                  </span>
                </div>
              </div>
              {task.confidence !== null && (
                <div className="h-3 bg-white/50 rounded-full overflow-hidden">
                  <div 
                    className={cn(
                      "h-full rounded-full transition-all",
                      task.confidence >= 90 ? "bg-green-500" :
                      task.confidence >= 70 ? "bg-yellow-500" :
                      task.confidence >= 50 ? "bg-orange-500" : "bg-red-500"
                    )}
                    style={{ width: `${task.confidence}%` }}
                  />
                </div>
              )}
            </div>

            {/* Extracted Data */}
            {task.extractedData && Object.keys(task.extractedData).length > 0 && (
              <div>
                <h4 className="text-sm font-medium text-muted-foreground uppercase tracking-wider mb-3">
                  Extracted Data
                </h4>
                <div className="bg-secondary/30 rounded-xl overflow-hidden">
                  {Object.entries(task.extractedData).map(([key, value], index) => (
                    <div 
                      key={key}
                      className={cn(
                        "flex items-center justify-between px-4 py-3",
                        index > 0 && "border-t border-border/50"
                      )}
                    >
                      <div className="flex items-center gap-3">
                        {getFieldIcon(key)}
                        <span className="text-sm text-muted-foreground capitalize">{key.replace('_', ' ')}</span>
                      </div>
                      <span
                        className={cn(
                          "text-sm font-medium text-foreground text-right max-w-[60%] truncate",
                          typeof value === 'object' && value !== null && "font-mono text-xs"
                        )}
                        title={(() => {
                          try {
                            return typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value);
                          } catch {
                            return String(value);
                          }
                        })()}
                      >
                        {formatExtractedValue(value)}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Related Context - Now shows context requests and responses */}
            <div>
              <h4 className="text-sm font-medium text-muted-foreground uppercase tracking-wider mb-3">
                Related Context
              </h4>
              <div className="space-y-3">
                {/* Context Requests */}
                {contextRequests.map(request => (
                  <div key={request.id} className="space-y-2">
                    {/* Request */}
                    <div className={cn(
                      "rounded-xl p-4 border",
                      request.status === 'fulfilled' 
                        ? "bg-green-50 border-green-200" 
                        : "bg-blue-50 border-blue-200"
                    )}>
                      <div className="flex items-start gap-3">
                        <div className={cn(
                          "p-2 rounded-lg",
                          request.status === 'fulfilled' ? "bg-green-100" : "bg-blue-100"
                        )}>
                          {request.status === 'fulfilled' ? (
                            <CheckCircle className="w-4 h-4 text-green-600" />
                          ) : (
                            <AlertCircle className="w-4 h-4 text-blue-600" />
                          )}
                        </div>
                        <div className="flex-1 min-w-0">
                          <div className="flex items-center gap-2 mb-1">
                            <span className={cn(
                              "text-xs font-medium px-2 py-0.5 rounded-full",
                              request.status === 'fulfilled' 
                                ? "bg-green-100 text-green-700" 
                                : "bg-blue-100 text-blue-700"
                            )}>
                              {request.status === 'fulfilled' ? 'Resolved' : 'Pending'}
                            </span>
                            <span className="text-xs text-muted-foreground">
                              {new Date(request.created_at).toLocaleDateString()}
                            </span>
                          </div>
                          <p className="text-sm font-medium text-foreground">{request.message}</p>
                        </div>
                      </div>

                      {/* Responses */}
                      {request.responses.length > 0 && (
                        <div className="mt-3 pt-3 border-t border-green-200 space-y-2">
                          {request.responses.map(response => (
                            <div 
                              key={response.id}
                              className="flex items-center gap-3 px-3 py-2 bg-white/50 rounded-lg"
                            >
                              <div className={cn("p-1.5 rounded-lg", CONTEXT_TYPE_COLORS[response.context_type] || "bg-gray-100")}>
                                {CONTEXT_TYPE_ICONS[response.context_type] || <FileText className="w-4 h-4" />}
                              </div>
                              <div className="flex-1 min-w-0">
                                <p className="text-sm font-medium text-foreground truncate">{response.title}</p>
                                {response.content && (
                                  <p className="text-xs text-muted-foreground truncate">{response.content}</p>
                                )}
                              </div>
                              {response.url && (
                                <a 
                                  href={response.url} 
                                  target="_blank" 
                                  rel="noopener noreferrer"
                                  className="p-1 hover:bg-secondary rounded"
                                >
                                  <ExternalLink className="w-4 h-4 text-muted-foreground" />
                                </a>
                              )}
                            </div>
                          ))}
                        </div>
                      )}

                      {/* Add context button for pending requests */}
                      {request.status !== 'fulfilled' && (
                        <>
                          {/* Agent Input Form - for structured agent requests */}
                          {request.request_type === 'agent_input' && request.input_schema ? (
                            <div className="mt-3">
                              <AgentInputForm
                                request={request}
                                onResponseAdded={handleContextAdded}
                                onCancel={() => handleCancelContextRequest(request.id)}
                              />
                            </div>
                          ) : showAddContext === request.id ? (
                            <div className="mt-3">
                              <ContextResponseForm
                                request={request}
                                onResponseAdded={handleContextAdded}
                                onCancel={() => setShowAddContext(null)}
                              />
                            </div>
                          ) : (
                            <div className="mt-3 flex gap-2">
                              <button
                                onClick={() => setShowAddContext(request.id)}
                                className="flex-1 flex items-center justify-center gap-2 px-3 py-2 bg-white/50 hover:bg-white/80 text-blue-700 rounded-lg text-sm font-medium transition-colors"
                              >
                                <Plus className="w-4 h-4" />
                                Add Context
                              </button>
                              <button
                                onClick={() => handleCancelContextRequest(request.id)}
                                disabled={cancellingRequest}
                                className="flex items-center justify-center gap-2 px-3 py-2 bg-white/50 hover:bg-red-50 text-gray-600 hover:text-red-600 rounded-lg text-sm font-medium transition-colors disabled:opacity-50"
                                title="Cancel this context request"
                              >
                                <X className="w-4 h-4" />
                                Cancel
                              </button>
                            </div>
                          )}
                        </>
                      )}
                    </div>
                  </div>
                ))}

                {/* Default context from extracted data (if no requests) */}
                {contextRequests.length === 0 && (
                  <>
                    {task.extractedData?.vendor && (
                      <ContextItem 
                        icon={<Mail className="w-4 h-4" />}
                        title={`Email from ${task.extractedData.vendor}`}
                        subtitle={task.extractedData.description || `Confirmation for ${task.extractedData.category || 'purchase'}`}
                        type="email"
                      />
                    )}
                    {task.extractedData?.date && (
                      <ContextItem 
                        icon={<Calendar className="w-4 h-4" />}
                        title="Related Calendar Event"
                        subtitle={`${task.extractedData.date}${task.extractedData.category === 'Travel' ? ' - Business Trip' : ''}`}
                        type="calendar"
                      />
                    )}
                    {!task.extractedData?.vendor && !task.extractedData?.date && (
                      <div className="text-center py-6 text-muted-foreground">
                        <Link2 className="w-8 h-8 mx-auto mb-2 opacity-50" />
                        <p className="text-sm">No related context found</p>
                        <p className="text-xs mt-1">Request context or wait for HybrIE-Memory enrichment</p>
                      </div>
                    )}
                  </>
                )}
              </div>
            </div>

            {/* Session Replay Button - Only show if recording exists */}
            {task.sessionRecordingUrl && (
              <button
                onClick={() => setShowVideoReplay(true)}
                className="w-full flex items-center justify-between px-4 py-3 bg-gradient-to-r from-primary/10 to-accent/10 rounded-xl border border-primary/20 hover:border-primary/40 transition-colors group"
              >
                <div className="flex items-center gap-3">
                  <div className="p-2 bg-primary/10 rounded-lg">
                    <Video className="w-5 h-5 text-primary" />
                  </div>
                  <div className="text-left">
                    <p className="font-medium text-foreground">View Session Recording</p>
                    <p className="text-xs text-muted-foreground">
                      {task.sessionRecordingDuration
                        ? `${Math.floor(task.sessionRecordingDuration / 60)}:${Math.floor(task.sessionRecordingDuration % 60).toString().padStart(2, '0')} recording`
                        : 'Watch the browser agent in action'}
                    </p>
                  </div>
                </div>
                <ChevronRight className="w-5 h-5 text-muted-foreground group-hover:text-foreground transition-colors" />
              </button>
            )}

            {/* Video Replay Modal */}
            {showVideoReplay && task.sessionRecordingUrl && (
              <VideoReplayViewer
                videoUrl={task.sessionRecordingUrl}
                duration={task.sessionRecordingDuration}
                taskSummary={task.summary}
                onClose={() => setShowVideoReplay(false)}
              />
            )}

            {/* Action Buttons - for changing task status */}
            {onStatusChange && task.status !== 'pending' && task.status !== 'leased' && task.status !== 'failed' && (
              <div className="space-y-3">
                <h4 className="text-sm font-medium text-muted-foreground uppercase tracking-wider">
                  Actions
                </h4>
                <div className="flex gap-2">
                  {task.status !== 'approved' && (
                    <button
                      onClick={() => onStatusChange(task.id, 'approved')}
                      className="flex-1 flex items-center justify-center gap-2 px-4 py-3 bg-green-100 hover:bg-green-200 text-green-700 rounded-xl font-medium transition-colors"
                    >
                      <Check className="w-5 h-5" />
                      Approve
                    </button>
                  )}
                  {task.status !== 'rejected' && (
                    <button
                      onClick={() => onStatusChange(task.id, 'rejected')}
                      className="flex-1 flex items-center justify-center gap-2 px-4 py-3 bg-red-100 hover:bg-red-200 text-red-700 rounded-xl font-medium transition-colors"
                    >
                      <X className="w-5 h-5" />
                      Reject
                    </button>
                  )}
                </div>
                <button
                  onClick={() => onStatusChange(task.id, 'pending')}
                  className="w-full flex items-center justify-center gap-2 px-4 py-2 bg-secondary hover:bg-secondary/80 text-foreground rounded-lg text-sm font-medium transition-colors"
                >
                  <RotateCcw className="w-4 h-4" />
                  Re-queue for Review
                </button>
              </div>
            )}

            {/* Pending task actions */}
            {onStatusChange && task.status === 'pending' && (
              <div className="space-y-3">
                <h4 className="text-sm font-medium text-muted-foreground uppercase tracking-wider">
                  Quick Actions
                </h4>
                <div className="flex gap-2">
                  <button
                    onClick={() => onStatusChange(task.id, 'approved')}
                    className="flex-1 flex items-center justify-center gap-2 px-4 py-3 bg-green-500 hover:bg-green-600 text-white rounded-xl font-medium transition-colors"
                  >
                    <Check className="w-5 h-5" />
                    Approve
                  </button>
                  <button
                    onClick={() => onStatusChange(task.id, 'rejected')}
                    className="flex-1 flex items-center justify-center gap-2 px-4 py-3 bg-red-500 hover:bg-red-600 text-white rounded-xl font-medium transition-colors"
                  >
                    <X className="w-5 h-5" />
                    Reject
                  </button>
                </div>
                <button
                  onClick={() => onRequestContext?.(task)}
                  className="w-full flex items-center justify-center gap-2 px-4 py-2 bg-blue-100 hover:bg-blue-200 text-blue-700 rounded-lg text-sm font-medium transition-colors"
                >
                  <MessageSquare className="w-4 h-4" />
                  Request Context
                </button>

              </div>
            )}
          </div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

function ContextItem({ icon, title, subtitle, type }: { icon: React.ReactNode; title: string; subtitle: string; type: string }) {
  return (
    <div className="flex items-center gap-3 px-4 py-3 bg-secondary/50 rounded-lg hover:bg-secondary transition-colors cursor-pointer group">
      <div className={cn(
        "p-2 rounded-lg",
        type === 'email' ? "bg-purple-100 text-purple-600" :
        type === 'calendar' ? "bg-blue-100 text-blue-600" : "bg-gray-100 text-gray-600"
      )}>
        {icon}
      </div>
      <div className="flex-1 min-w-0">
        <p className="text-sm font-medium text-foreground truncate">{title}</p>
        <p className="text-xs text-muted-foreground truncate">{subtitle}</p>
      </div>
      <ExternalLink className="w-4 h-4 text-muted-foreground opacity-0 group-hover:opacity-100 transition-opacity" />
    </div>
  );
}

function getTypeColor(type: Task['type']) {
  switch (type) {
    case 'invoice': return 'bg-blue-100 text-blue-700';
    case 'expense': return 'bg-purple-100 text-purple-700';
    case 'reconciliation': return 'bg-orange-100 text-orange-700';
    default: return 'bg-gray-100 text-gray-700';
  }
}

function getStatusColor(status: string) {
  switch (status) {
    case 'pending': return 'bg-yellow-100 text-yellow-800';
    case 'approved': return 'bg-green-100 text-green-800';
    case 'rejected': return 'bg-red-100 text-red-800';
    case 'needs_context': return 'bg-blue-100 text-blue-800';
    case 'needs_human': return 'bg-orange-100 text-orange-800';
    case 'leased': return 'bg-indigo-100 text-indigo-700';
    case 'failed': return 'bg-rose-100 text-rose-700';
    case 'completed': return 'bg-emerald-100 text-emerald-700';
    default: return 'bg-gray-100 text-gray-800';
  }
}

function formatDate(dateString: string) {
  return new Date(dateString).toLocaleDateString('en-GB', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit'
  });
}

function getFieldIcon(key: string) {
  const iconMap: Record<string, React.ReactNode> = {
    vendor: <Building2 className="w-4 h-4 text-muted-foreground" />,
    category: <Tag className="w-4 h-4 text-muted-foreground" />,
    date: <Calendar className="w-4 h-4 text-muted-foreground" />,
    description: <FileText className="w-4 h-4 text-muted-foreground" />,
    user: <User className="w-4 h-4 text-muted-foreground" />,
    link: <Link2 className="w-4 h-4 text-muted-foreground" />,
  };
  return iconMap[key.toLowerCase()] || <FileText className="w-4 h-4 text-muted-foreground" />;
}
