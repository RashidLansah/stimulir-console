import React, { useState, useEffect } from 'react';
import apiClient from '@/lib/api/client';
import { useToast } from '@/components/ui/toaster';
import { motion, AnimatePresence } from 'framer-motion';
import { cn } from '@/lib/utils';
import {
  MessageSquare,
  Search,
  RefreshCw,
  ChevronDown,
  ChevronRight,
  Clock,
  Cpu,
  AlertCircle,
  CheckCircle2,
  XCircle,
  Loader2,
  User,
  Bot,
  Wrench,
  Bug,
  Info,
  AlertTriangle,
  Calendar,
  Filter,
  X,
  ArrowRight,
  Database,
  FileText,
  Cookie,
  Globe,
  Zap,
  TrendingUp,
  Play,
  Square,
  Key,
  Settings
} from 'lucide-react';

interface Trace {
  id: string;
  task_id: string | null;
  business_profile_id: string | null;
  model_name: string | null;
  model_provider: string | null;
  title: string | null;
  context_type: string | null;
  prompt_key: string | null;
  prompt_version: number | null;
  status: string;
  error_message: string | null;
  started_at: string;
  completed_at: string | null;
  duration_ms: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  total_tokens: number | null;
  created_at: string;
}

interface TraceMessage {
  id: string;
  chat_id: string;
  role: string;
  content: string | null;
  json_response: Record<string, any> | null;
  tool_call_id: string | null;
  sequence_number: number;
  created_at: string;
}

interface ToolCall {
  id: string;
  message_id: string;
  tool_call_id: string | null;
  name: string;
  arguments: Record<string, any> | null;
  output_data: Record<string, any> | null;
  status: string;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
  duration_ms: number | null;
  created_at: string;
}

interface DebugLog {
  id: string;
  chat_id: string;
  message_id: string | null;
  event_type: string;
  severity: string;
  message: string | null;
  data: Record<string, any> | null;
  created_at: string;
}

interface TraceDetail {
  trace: Trace;
  messages: TraceMessage[];
  tool_calls: ToolCall[];
  debug_logs: DebugLog[];
}

export function TracesViewer() {
  const [traces, setTraces] = useState<Trace[]>([]);
  const [loading, setLoading] = useState(true);
  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [expandedTrace, setExpandedTrace] = useState<string | null>(null);
  const [traceDetails, setTraceDetails] = useState<Record<string, TraceDetail>>({});
  const [loadingDetail, setLoadingDetail] = useState<string | null>(null);
  const [limit, setLimit] = useState(50);
  const [showFilters, setShowFilters] = useState(false);
  const [dateFilter, setDateFilter] = useState<{ start: string; end: string }>({
    start: '',
    end: ''
  });
  const [expandedMessages, setExpandedMessages] = useState<Set<string>>(new Set());
  const { addToast } = useToast();

  const toggleMessageExpansion = (messageId: string) => {
    setExpandedMessages(prev => {
      const next = new Set(prev);
      if (next.has(messageId)) {
        next.delete(messageId);
      } else {
        next.add(messageId);
      }
      return next;
    });
  };

  useEffect(() => {
    fetchTraces();
  }, [statusFilter, limit]);

  const fetchTraces = async () => {
    setLoading(true);
    try {
      const params: Record<string, any> = { limit };
      if (statusFilter !== 'all') {
        params.status = statusFilter;
      }
      const res = await apiClient.get('/api/v1/admin/traces', { params });
      setTraces(res.data);
    } catch (error) {
      console.error('Failed to fetch traces:', error);
      addToast('Failed to load traces', 'error');
    } finally {
      setLoading(false);
    }
  };

  const fetchTraceDetail = async (chatId: string) => {
    if (traceDetails[chatId]) return;

    setLoadingDetail(chatId);
    try {
      const res = await apiClient.get(`/api/v1/admin/traces/${chatId}`);
      setTraceDetails((prev) => ({ ...prev, [chatId]: res.data }));
    } catch (error) {
      console.error('Failed to fetch trace detail:', error);
      addToast('Failed to load trace details', 'error');
    } finally {
      setLoadingDetail(null);
    }
  };

  const handleToggleExpand = async (chatId: string) => {
    if (expandedTrace === chatId) {
      setExpandedTrace(null);
    } else {
      setExpandedTrace(chatId);
      await fetchTraceDetail(chatId);
    }
  };

  const getStatusIcon = (status: string) => {
    switch (status) {
      case 'completed':
        return <CheckCircle2 className="w-4 h-4 text-green-400" />;
      case 'failed':
      case 'error':
        return <XCircle className="w-4 h-4 text-red-400" />;
      case 'running':
      case 'in_progress':
        return <Loader2 className="w-4 h-4 text-blue-400 animate-spin" />;
      default:
        return <Clock className="w-4 h-4 text-muted-foreground" />;
    }
  };

  const getRoleIcon = (role: string) => {
    switch (role) {
      case 'user':
        return <User className="w-4 h-4" />;
      case 'assistant':
        return <Bot className="w-4 h-4" />;
      case 'tool':
        return <Wrench className="w-4 h-4" />;
      case 'system':
        return <Cpu className="w-4 h-4" />;
      default:
        return <MessageSquare className="w-4 h-4" />;
    }
  };

  const getSeverityIcon = (severity: string) => {
    switch (severity) {
      case 'error':
        return <XCircle className="w-4 h-4 text-red-400" />;
      case 'warning':
        return <AlertTriangle className="w-4 h-4 text-yellow-400" />;
      case 'info':
        return <Info className="w-4 h-4 text-blue-400" />;
      default:
        return <Bug className="w-4 h-4 text-muted-foreground" />;
    }
  };

  const getEventTypeInfo = (eventType: string): { icon: React.ReactNode; color: string; label: string } => {
    const eventMap: Record<string, { icon: React.ReactNode; color: string; label: string }> = {
      // Core events
      'RECORDING_START': { icon: <Play className="w-4 h-4" />, color: 'text-green-400', label: 'Started' },
      'RECORDING_END': { icon: <Square className="w-4 h-4" />, color: 'text-gray-400', label: 'Ended' },
      'SYSTEM_PROMPT': { icon: <FileText className="w-4 h-4" />, color: 'text-purple-400', label: 'System Prompt' },
      'CONTEXT_LOADED': { icon: <Database className="w-4 h-4" />, color: 'text-cyan-400', label: 'Context' },

      // Worker pipeline events
      'TASK_LEASED': { icon: <Key className="w-4 h-4" />, color: 'text-blue-400', label: 'Task Leased' },
      'TASK_RELEASED': { icon: <ArrowRight className="w-4 h-4" />, color: 'text-yellow-400', label: 'Task Released' },
      'PROMPT_LOADED': { icon: <FileText className="w-4 h-4" />, color: 'text-purple-400', label: 'Prompt Loaded' },
      'PROMPT_RENDERED': { icon: <Settings className="w-4 h-4" />, color: 'text-purple-300', label: 'Prompt Rendered' },
      'COOKIES_LOADED': { icon: <Cookie className="w-4 h-4" />, color: 'text-orange-400', label: 'Cookies Loaded' },
      'BROWSER_STARTED': { icon: <Globe className="w-4 h-4" />, color: 'text-blue-400', label: 'Browser Started' },
      'BROWSER_STEP': { icon: <ArrowRight className="w-4 h-4" />, color: 'text-blue-300', label: 'Browser Step' },
      'BROWSER_COMPLETED': { icon: <Globe className="w-4 h-4" />, color: 'text-green-400', label: 'Browser Done' },
      'LLM_REQUEST': { icon: <Zap className="w-4 h-4" />, color: 'text-yellow-400', label: 'LLM Request' },
      'LLM_RESPONSE': { icon: <Zap className="w-4 h-4" />, color: 'text-yellow-300', label: 'LLM Response' },
      'RESULT_PROCESSED': { icon: <CheckCircle2 className="w-4 h-4" />, color: 'text-green-400', label: 'Result' },
      'CONFIDENCE_UPDATED': { icon: <TrendingUp className="w-4 h-4" />, color: 'text-cyan-400', label: 'Confidence' },
      'TASK_COMPLETED': { icon: <CheckCircle2 className="w-4 h-4" />, color: 'text-green-400', label: 'Completed' },
      'TASK_FAILED': { icon: <XCircle className="w-4 h-4" />, color: 'text-red-400', label: 'Failed' },
      'REAUTH_NEEDED': { icon: <Key className="w-4 h-4" />, color: 'text-red-400', label: 'Reauth Needed' },

      // Tool events
      'TOOL_CALL': { icon: <Wrench className="w-4 h-4" />, color: 'text-orange-400', label: 'Tool Call' },
      'TOOL_RESULT': { icon: <Wrench className="w-4 h-4" />, color: 'text-orange-300', label: 'Tool Result' },

      // Status events
      'ERROR': { icon: <XCircle className="w-4 h-4" />, color: 'text-red-400', label: 'Error' },
      'WARNING': { icon: <AlertTriangle className="w-4 h-4" />, color: 'text-yellow-400', label: 'Warning' },
      'INFO': { icon: <Info className="w-4 h-4" />, color: 'text-blue-400', label: 'Info' },
    };

    return eventMap[eventType] || { icon: <Bug className="w-4 h-4" />, color: 'text-muted-foreground', label: eventType };
  };

  const formatDuration = (ms: number | null) => {
    if (!ms) return '-';
    if (ms < 1000) return `${ms}ms`;
    return `${(ms / 1000).toFixed(2)}s`;
  };

  const formatTokens = (tokens: number | null) => {
    if (!tokens) return '-';
    if (tokens >= 1000) return `${(tokens / 1000).toFixed(1)}k`;
    return tokens.toString();
  };

  const filteredTraces = traces.filter((trace) => {
    const matchesSearch =
      !searchQuery ||
      trace.title?.toLowerCase().includes(searchQuery.toLowerCase()) ||
      trace.prompt_key?.toLowerCase().includes(searchQuery.toLowerCase()) ||
      trace.task_id?.toLowerCase().includes(searchQuery.toLowerCase()) ||
      trace.id.toLowerCase().includes(searchQuery.toLowerCase());

    return matchesSearch;
  });

  // Calculate stats
  const stats = {
    total: traces.length,
    completed: traces.filter((t) => t.status === 'completed').length,
    failed: traces.filter((t) => t.status === 'failed' || t.status === 'error').length,
    totalTokens: traces.reduce((sum, t) => sum + (t.total_tokens || 0), 0),
    avgDuration: traces.length > 0
      ? traces.reduce((sum, t) => sum + (t.duration_ms || 0), 0) / traces.length
      : 0
  };

  const statusOptions = ['all', 'completed', 'failed', 'running', 'pending'];

  if (loading && traces.length === 0) {
    return (
      <div className="flex items-center justify-center py-20">
        <Loader2 className="w-8 h-8 animate-spin text-primary" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-xl font-semibold">Traces</h2>
          <p className="text-sm text-muted-foreground mt-1">
            Audit worker execution: task acquisition, prompt loading, browser context, LLM calls, and results
          </p>
        </div>
        <button
          onClick={fetchTraces}
          disabled={loading}
          className={cn(
            "flex items-center gap-2 px-4 py-2 bg-secondary hover:bg-secondary/80 rounded-lg transition-colors",
            loading && "opacity-50 cursor-not-allowed"
          )}
        >
          <RefreshCw className={cn("w-4 h-4", loading && "animate-spin")} />
          <span>Refresh</span>
        </button>
      </div>

      {/* Stats */}
      <div className="grid grid-cols-5 gap-4">
        <div className="bg-card rounded-lg p-4 border border-border">
          <div className="text-2xl font-bold">{stats.total}</div>
          <div className="text-sm text-muted-foreground">Total Traces</div>
        </div>
        <div className="bg-card rounded-lg p-4 border border-border">
          <div className="text-2xl font-bold text-green-400">{stats.completed}</div>
          <div className="text-sm text-muted-foreground">Completed</div>
        </div>
        <div className="bg-card rounded-lg p-4 border border-border">
          <div className="text-2xl font-bold text-red-400">{stats.failed}</div>
          <div className="text-sm text-muted-foreground">Failed</div>
        </div>
        <div className="bg-card rounded-lg p-4 border border-border">
          <div className="text-2xl font-bold">{formatTokens(stats.totalTokens)}</div>
          <div className="text-sm text-muted-foreground">Total Tokens</div>
        </div>
        <div className="bg-card rounded-lg p-4 border border-border">
          <div className="text-2xl font-bold">{formatDuration(stats.avgDuration)}</div>
          <div className="text-sm text-muted-foreground">Avg Duration</div>
        </div>
      </div>

      {/* Filters */}
      <div className="flex items-center gap-4">
        <div className="relative flex-1 max-w-md">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
          <input
            type="text"
            placeholder="Search by title, prompt key, or task ID..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full pl-10 pr-4 py-2 bg-secondary rounded-lg focus:outline-none focus:ring-2 focus:ring-primary"
          />
        </div>
        <div className="flex items-center gap-2">
          {statusOptions.map((status) => (
            <button
              key={status}
              onClick={() => setStatusFilter(status)}
              className={cn(
                "px-3 py-1.5 text-sm rounded-lg transition-colors capitalize",
                statusFilter === status
                  ? "bg-primary text-primary-foreground"
                  : "bg-secondary hover:bg-secondary/80 text-muted-foreground"
              )}
            >
              {status}
            </button>
          ))}
        </div>
        <select
          value={limit}
          onChange={(e) => setLimit(Number(e.target.value))}
          className="px-3 py-2 bg-secondary rounded-lg focus:outline-none focus:ring-2 focus:ring-primary"
        >
          <option value={25}>25 traces</option>
          <option value={50}>50 traces</option>
          <option value={100}>100 traces</option>
          <option value={200}>200 traces</option>
        </select>
      </div>

      {/* Traces List */}
      <div className="space-y-3">
        {filteredTraces.length === 0 ? (
          <div className="text-center py-12 text-muted-foreground">
            <MessageSquare className="w-12 h-12 mx-auto mb-4 opacity-50" />
            <p>No traces found</p>
          </div>
        ) : (
          filteredTraces.map((trace) => (
            <div
              key={trace.id}
              className="bg-card rounded-lg border border-border overflow-hidden"
            >
              {/* Trace Header */}
              <div
                className="flex items-center justify-between p-4 cursor-pointer hover:bg-secondary/50 transition-colors"
                onClick={() => handleToggleExpand(trace.id)}
              >
                <div className="flex items-center gap-3">
                  {expandedTrace === trace.id ? (
                    <ChevronDown className="w-4 h-4 text-muted-foreground" />
                  ) : (
                    <ChevronRight className="w-4 h-4 text-muted-foreground" />
                  )}
                  {getStatusIcon(trace.status)}
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-medium">
                        {trace.title || trace.prompt_key || 'Untitled'}
                      </span>
                      {trace.prompt_key && (
                        <code className="text-xs bg-secondary px-2 py-0.5 rounded">
                          {trace.prompt_key}
                          {trace.prompt_version && ` v${trace.prompt_version}`}
                        </code>
                      )}
                    </div>
                    <div className="flex items-center gap-2 text-xs text-muted-foreground mt-0.5">
                      {trace.model_name && (
                        <>
                          <span>{trace.model_name}</span>
                          <span>•</span>
                        </>
                      )}
                      {trace.context_type && (
                        <>
                          <span className="capitalize">{trace.context_type}</span>
                          <span>•</span>
                        </>
                      )}
                      <span>{new Date(trace.started_at).toLocaleString()}</span>
                    </div>
                  </div>
                </div>
                <div className="flex items-center gap-4 text-sm">
                  {trace.duration_ms && (
                    <div className="flex items-center gap-1 text-muted-foreground">
                      <Clock className="w-3 h-3" />
                      <span>{formatDuration(trace.duration_ms)}</span>
                    </div>
                  )}
                  {trace.total_tokens && (
                    <div className="flex items-center gap-1 text-muted-foreground">
                      <Database className="w-3 h-3" />
                      <span>{formatTokens(trace.total_tokens)} tokens</span>
                    </div>
                  )}
                  <span
                    className={cn(
                      "px-2 py-0.5 text-xs rounded-full font-medium capitalize",
                      trace.status === 'completed'
                        ? "bg-green-500/20 text-green-400"
                        : trace.status === 'failed' || trace.status === 'error'
                        ? "bg-red-500/20 text-red-400"
                        : trace.status === 'running'
                        ? "bg-blue-500/20 text-blue-400"
                        : "bg-gray-500/20 text-gray-400"
                    )}
                  >
                    {trace.status}
                  </span>
                </div>
              </div>

              {/* Expanded Content */}
              <AnimatePresence>
                {expandedTrace === trace.id && (
                  <motion.div
                    initial={{ height: 0, opacity: 0 }}
                    animate={{ height: 'auto', opacity: 1 }}
                    exit={{ height: 0, opacity: 0 }}
                    transition={{ duration: 0.2 }}
                    className="overflow-hidden"
                  >
                    {loadingDetail === trace.id ? (
                      <div className="flex items-center justify-center py-8 border-t border-border">
                        <Loader2 className="w-6 h-6 animate-spin text-primary" />
                      </div>
                    ) : traceDetails[trace.id] ? (
                      <div className="border-t border-border">
                        {/* Error Message */}
                        {trace.error_message && (
                          <div className="p-4 bg-red-500/10 border-b border-red-500/20">
                            <div className="flex items-center gap-2 text-red-400 text-sm">
                              <AlertCircle className="w-4 h-4" />
                              <span className="font-medium">Error:</span>
                              <span>{trace.error_message}</span>
                            </div>
                          </div>
                        )}

                        {/* Messages */}
                        <div className="p-4 space-y-4">
                          <h4 className="text-sm font-medium flex items-center gap-2">
                            <MessageSquare className="w-4 h-4" />
                            Messages ({traceDetails[trace.id].messages.length})
                          </h4>
                          <div className="space-y-2 max-h-96 overflow-y-auto">
                            {traceDetails[trace.id].messages.map((msg) => (
                              <div
                                key={msg.id}
                                className={cn(
                                  "p-3 rounded-lg",
                                  msg.role === 'user'
                                    ? "bg-blue-500/10 border border-blue-500/20"
                                    : msg.role === 'assistant'
                                    ? "bg-green-500/10 border border-green-500/20"
                                    : msg.role === 'tool'
                                    ? "bg-yellow-500/10 border border-yellow-500/20"
                                    : "bg-secondary"
                                )}
                              >
                                <div className="flex items-center gap-2 text-xs text-muted-foreground mb-1">
                                  {getRoleIcon(msg.role)}
                                  <span className="font-medium capitalize">{msg.role}</span>
                                  <span>•</span>
                                  <span>#{msg.sequence_number}</span>
                                  {msg.tool_call_id && (
                                    <>
                                      <span>•</span>
                                      <span className="font-mono">{msg.tool_call_id}</span>
                                    </>
                                  )}
                                </div>
                                {msg.content && (
                                  <div className="relative">
                                    <pre className="text-sm whitespace-pre-wrap break-words mt-1">
                                      {expandedMessages.has(msg.id)
                                        ? msg.content
                                        : msg.content.substring(0, 500)}
                                      {!expandedMessages.has(msg.id) && msg.content.length > 500 && (
                                        <span className="text-muted-foreground">...</span>
                                      )}
                                    </pre>
                                    {msg.content.length > 500 && (
                                      <button
                                        onClick={(e) => {
                                          e.stopPropagation();
                                          toggleMessageExpansion(msg.id);
                                        }}
                                        className="mt-1 text-xs text-primary hover:text-primary/80 font-medium"
                                      >
                                        {expandedMessages.has(msg.id) ? '← Collapse' : 'Expand full message →'}
                                      </button>
                                    )}
                                  </div>
                                )}
                                {msg.json_response && (
                                  <div className="relative">
                                    <pre className="text-xs mt-1 bg-black/20 p-2 rounded overflow-x-auto">
                                      {expandedMessages.has(`${msg.id}-json`)
                                        ? JSON.stringify(msg.json_response, null, 2)
                                        : JSON.stringify(msg.json_response, null, 2).substring(0, 300)}
                                      {!expandedMessages.has(`${msg.id}-json`) && JSON.stringify(msg.json_response).length > 300 && (
                                        <span className="text-muted-foreground">...</span>
                                      )}
                                    </pre>
                                    {JSON.stringify(msg.json_response).length > 300 && (
                                      <button
                                        onClick={(e) => {
                                          e.stopPropagation();
                                          toggleMessageExpansion(`${msg.id}-json`);
                                        }}
                                        className="mt-1 text-xs text-primary hover:text-primary/80 font-medium"
                                      >
                                        {expandedMessages.has(`${msg.id}-json`) ? '← Collapse JSON' : 'Expand JSON →'}
                                      </button>
                                    )}
                                  </div>
                                )}
                              </div>
                            ))}
                          </div>
                        </div>

                        {/* Tool Calls */}
                        {traceDetails[trace.id].tool_calls.length > 0 && (
                          <div className="p-4 border-t border-border space-y-4">
                            <h4 className="text-sm font-medium flex items-center gap-2">
                              <Wrench className="w-4 h-4" />
                              Tool Calls ({traceDetails[trace.id].tool_calls.length})
                            </h4>
                            <div className="space-y-2">
                              {traceDetails[trace.id].tool_calls.map((tc) => (
                                <div
                                  key={tc.id}
                                  className={cn(
                                    "p-3 rounded-lg",
                                    tc.status === 'completed'
                                      ? "bg-green-500/10 border border-green-500/20"
                                      : tc.status === 'failed'
                                      ? "bg-red-500/10 border border-red-500/20"
                                      : "bg-secondary"
                                  )}
                                >
                                  <div className="flex items-center justify-between">
                                    <div className="flex items-center gap-2">
                                      {tc.status === 'completed' ? (
                                        <CheckCircle2 className="w-4 h-4 text-green-400" />
                                      ) : tc.status === 'failed' ? (
                                        <XCircle className="w-4 h-4 text-red-400" />
                                      ) : (
                                        <Loader2 className="w-4 h-4 animate-spin" />
                                      )}
                                      <span className="font-medium text-sm">{tc.name}</span>
                                    </div>
                                    {tc.duration_ms && (
                                      <span className="text-xs text-muted-foreground">
                                        {formatDuration(tc.duration_ms)}
                                      </span>
                                    )}
                                  </div>
                                  {tc.arguments && Object.keys(tc.arguments).length > 0 && (
                                    <div className="mt-2">
                                      <span className="text-xs text-muted-foreground">Arguments:</span>
                                      <pre className="text-xs mt-1 bg-black/20 p-2 rounded overflow-x-auto">
                                        {JSON.stringify(tc.arguments, null, 2).substring(0, 200)}
                                      </pre>
                                    </div>
                                  )}
                                  {tc.error_message && (
                                    <div className="mt-2 text-xs text-red-400">
                                      Error: {tc.error_message}
                                    </div>
                                  )}
                                </div>
                              ))}
                            </div>
                          </div>
                        )}

                        {/* Execution Steps */}
                        {traceDetails[trace.id].debug_logs.length > 0 && (
                          <div className="p-4 border-t border-border space-y-4">
                            <h4 className="text-sm font-medium flex items-center gap-2">
                              <ArrowRight className="w-4 h-4" />
                              Execution Steps ({traceDetails[trace.id].debug_logs.length})
                            </h4>
                            <div className="space-y-1 max-h-64 overflow-y-auto">
                              {traceDetails[trace.id].debug_logs.map((log, idx) => {
                                const eventInfo = getEventTypeInfo(log.event_type);
                                return (
                                  <div
                                    key={log.id}
                                    className={cn(
                                      "flex items-start gap-3 p-2 rounded text-sm border-l-2",
                                      log.severity === 'error'
                                        ? "bg-red-500/10 border-red-500"
                                        : log.severity === 'warning'
                                        ? "bg-yellow-500/10 border-yellow-500"
                                        : "bg-secondary/30 border-transparent"
                                    )}
                                  >
                                    <div className="flex items-center gap-2 shrink-0">
                                      <span className="text-xs text-muted-foreground w-5">{idx + 1}</span>
                                      <span className={eventInfo.color}>{eventInfo.icon}</span>
                                    </div>
                                    <div className="flex-1 min-w-0">
                                      <div className="flex items-center gap-2">
                                        <span className={cn("text-xs font-medium", eventInfo.color)}>
                                          {eventInfo.label}
                                        </span>
                                        <span className="text-xs text-muted-foreground">
                                          {new Date(log.created_at).toLocaleTimeString()}
                                        </span>
                                      </div>
                                      {log.message && (
                                        <p className="text-xs mt-0.5 text-muted-foreground break-words">
                                          {log.message}
                                        </p>
                                      )}
                                      {log.data && Object.keys(log.data).length > 0 && (
                                        <details className="mt-1">
                                          <summary className="text-xs text-muted-foreground cursor-pointer hover:text-foreground">
                                            View data
                                          </summary>
                                          <pre className="text-xs mt-1 bg-black/20 p-2 rounded overflow-x-auto max-h-24">
                                            {JSON.stringify(log.data, null, 2)}
                                          </pre>
                                        </details>
                                      )}
                                    </div>
                                  </div>
                                );
                              })}
                            </div>
                          </div>
                        )}

                        {/* Metadata */}
                        <div className="p-4 border-t border-border bg-secondary/30">
                          <div className="grid grid-cols-4 gap-4 text-xs">
                            <div>
                              <span className="text-muted-foreground">Trace ID:</span>
                              <p className="font-mono truncate">{trace.id}</p>
                            </div>
                            {trace.task_id && (
                              <div>
                                <span className="text-muted-foreground">Task ID:</span>
                                <p className="font-mono truncate">{trace.task_id}</p>
                              </div>
                            )}
                            {trace.business_profile_id && (
                              <div>
                                <span className="text-muted-foreground">Business ID:</span>
                                <p className="font-mono truncate">{trace.business_profile_id}</p>
                              </div>
                            )}
                            <div>
                              <span className="text-muted-foreground">Tokens:</span>
                              <p>
                                {trace.input_tokens || 0} in / {trace.output_tokens || 0} out
                              </p>
                            </div>
                          </div>
                        </div>
                      </div>
                    ) : null}
                  </motion.div>
                )}
              </AnimatePresence>
            </div>
          ))
        )}
      </div>

      {/* Load More */}
      {filteredTraces.length >= limit && (
        <div className="text-center">
          <button
            onClick={() => setLimit((l) => l + 50)}
            className="px-4 py-2 text-sm text-muted-foreground hover:text-foreground transition-colors"
          >
            Load more traces...
          </button>
        </div>
      )}
    </div>
  );
}
