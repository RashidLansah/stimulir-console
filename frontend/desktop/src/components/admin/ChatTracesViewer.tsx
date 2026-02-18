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
  Settings,
  Radar,
  Target,
  UserPlus,
  Sparkles,
  FlaskConical,
  BookOpen,
  Building2,
  ShieldCheck,
  Terminal,
} from 'lucide-react';

interface Trace {
  id: string;
  task_id: string | null;
  durable_session_id?: string | null;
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

interface DurableFork {
  id: string;
  session_id: string;
  parent_fork_id: string | null;
  created_at: string;
  created_by: string | null;
  reason: string | null;
  metadata: Record<string, any> | null;
  last_seq: number;
}

interface DurableEvent {
  id: string;
  session_id: string;
  fork_id: string;
  seq: number;
  event_type: string;
  actor_type: string | null;
  actor_id: string | null;
  idempotency_key: string | null;
  txid: string | null;
  payload: Record<string, any> | null;
  created_at: string;
}

export function TracesViewer() {
  const [traces, setTraces] = useState<Trace[]>([]);
  const [loading, setLoading] = useState(true);
  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [expandedTrace, setExpandedTrace] = useState<string | null>(null);
  const [traceDetails, setTraceDetails] = useState<Record<string, TraceDetail>>({});
  const [loadingDetail, setLoadingDetail] = useState<string | null>(null);
  const [durableForksBySession, setDurableForksBySession] = useState<Record<string, DurableFork[]>>({});
  const [durableEventsByFork, setDurableEventsByFork] = useState<Record<string, DurableEvent[]>>({});
  const [durableLoadingBySession, setDurableLoadingBySession] = useState<Record<string, boolean>>({});
  const [selectedForkBySession, setSelectedForkBySession] = useState<Record<string, string>>({});
  const [resolvedSessionIdByTaskId, setResolvedSessionIdByTaskId] = useState<Record<string, string>>({});
  const [limit, setLimit] = useState(50);
  const [showFilters, setShowFilters] = useState(false);
  const [dateFilter, setDateFilter] = useState<{ start: string; end: string }>({
    start: '',
    end: ''
  });
  const [expandedMessages, setExpandedMessages] = useState<Set<string>>(new Set());
  const [categoryFilter, setCategoryFilter] = useState<string>('all');
  const [showFinanceDropdown, setShowFinanceDropdown] = useState(false);
  const [showEngineeringDropdown, setShowEngineeringDropdown] = useState(false);
  const [showGrowthDropdown, setShowGrowthDropdown] = useState(false);
  const { addToast } = useToast();

  // Main trace categories (top-level)
  const MAIN_CATEGORIES = [
    { id: 'all', label: 'All Traces', icon: MessageSquare, description: 'All activity traces', badge: null },
    { id: 'worker', label: 'Worker Tasks', icon: Cpu, description: 'Business customer task execution', badge: { icon: Building2, color: 'text-blue-500', label: 'Business' } },
  ] as const;

  // Finance worker traces (DurableSessionEvent)
  const FINANCE_CATEGORIES = [
    { id: 'finance_all', label: 'All Finance', icon: Building2, description: 'All finance worker traces' },
    { id: 'finance_research', label: 'Finance: Research', icon: Search, description: 'Research worker durable traces' },
    { id: 'finance_bookkeeper', label: 'Finance: Bookkeeper', icon: BookOpen, description: 'Bookkeeper worker durable traces' },
  ] as const;

  const ENGINEERING_CATEGORIES = [
    { id: 'engineering_all', label: 'All Engineering', icon: Cpu, description: 'All EngineeringOps traces' },
    { id: 'engineering_chat', label: 'Engineering: Chat', icon: MessageSquare, description: 'EngineeringOps Context Studio chats' },
    { id: 'engineering_devworker', label: 'Engineering: Dev Worker', icon: Terminal, description: 'Developer Worker task handoffs' },
  ] as const;

  // Growth Engine trace categories (grouped under dropdown)
  const GROWTH_CATEGORIES = [
    { id: 'growth_all', label: 'All Growth', icon: TrendingUp, description: 'All Growth Engine traces' },
    { id: 'growth_radar', label: 'Demand Radar', icon: Radar, description: 'Signal capture from platforms' },
    { id: 'growth_signal', label: 'Signal Processing', icon: Target, description: 'Signal qualification & enrichment' },
    { id: 'growth_lead', label: 'Lead Discovery', icon: UserPlus, description: 'Lead creation & enrichment' },
    { id: 'growth_agent', label: 'Agent Actions', icon: Bot, description: 'AI agent proposed actions' },
    { id: 'growth_playbook', label: 'Playbooks', icon: BookOpen, description: 'Playbook generation' },
    { id: 'growth_experiment', label: 'Experiments', icon: FlaskConical, description: 'OASIS simulations' },
    { id: 'growth_llm', label: 'LLM Calls', icon: Sparkles, description: 'Kimi K2 API calls' },
  ] as const;

  // Badge for Growth Engine (Admin)
  const GROWTH_BADGE = { icon: ShieldCheck, color: 'text-orange-500', label: 'Admin' };

  // Check if current filter is a growth filter
  const isGrowthFilter = categoryFilter.startsWith('growth_');
  const isFinanceFilter = categoryFilter.startsWith('finance_');
  const isEngineeringFilter = categoryFilter.startsWith('engineering_');
  const currentGrowthCategory = GROWTH_CATEGORIES.find(c => c.id === categoryFilter) || GROWTH_CATEGORIES[0];
  const currentFinanceCategory = FINANCE_CATEGORIES.find(c => c.id === categoryFilter) || FINANCE_CATEGORIES[0];
  const currentEngineeringCategory = ENGINEERING_CATEGORIES.find(c => c.id === categoryFilter) || ENGINEERING_CATEGORIES[0];

  // Close dropdown when clicking outside
  useEffect(() => {
    const handleClickOutside = () => setShowGrowthDropdown(false);
    if (showGrowthDropdown) {
      document.addEventListener('click', handleClickOutside);
      return () => document.removeEventListener('click', handleClickOutside);
    }
  }, [showGrowthDropdown]);

  useEffect(() => {
    const handleClickOutside = () => setShowFinanceDropdown(false);
    if (showFinanceDropdown) {
      document.addEventListener('click', handleClickOutside);
      return () => document.removeEventListener('click', handleClickOutside);
    }
  }, [showFinanceDropdown]);

  useEffect(() => {
    const handleClickOutside = () => setShowEngineeringDropdown(false);
    if (showEngineeringDropdown) {
      document.addEventListener('click', handleClickOutside);
      return () => document.removeEventListener('click', handleClickOutside);
    }
  }, [showEngineeringDropdown]);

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
  }, [statusFilter, limit, categoryFilter]);

  const fetchTraces = async () => {
    setLoading(true);
    try {
      const params: Record<string, any> = { limit };
      if (statusFilter !== 'all') {
        params.status = statusFilter;
      }
      // Add category/context_type filter
      if (categoryFilter !== 'all') {
        if (categoryFilter === 'worker') {
          // Worker tasks - exclude growth context types (business task traces)
          params.exclude_context_types = 'growth_radar,growth_signal,growth_lead,growth_agent,growth_playbook,growth_experiment,growth_llm';
        } else if (categoryFilter === 'finance_all') {
          params.exclude_context_types = 'growth_radar,growth_signal,growth_lead,growth_agent,growth_playbook,growth_experiment,growth_llm';
        } else if (categoryFilter === 'growth_all') {
          // All Growth traces - include all growth context types
          params.context_type_prefix = 'growth_';
        } else if (categoryFilter.startsWith('growth_')) {
          // Specific growth category
          params.context_type = categoryFilter;
        } else if (categoryFilter === 'finance_research') {
          params.exclude_context_types = 'growth_radar,growth_signal,growth_lead,growth_agent,growth_playbook,growth_experiment,growth_llm';
          params.model_provider = 'research_worker';
        } else if (categoryFilter === 'finance_bookkeeper') {
          params.exclude_context_types = 'growth_radar,growth_signal,growth_lead,growth_agent,growth_playbook,growth_experiment,growth_llm';
          params.model_provider = 'bookkeeper_worker';
        } else if (categoryFilter === 'engineering_all') {
          params.exclude_context_types = 'growth_radar,growth_signal,growth_lead,growth_agent,growth_playbook,growth_experiment,growth_llm';
          params.context_type_prefix = 'engineering_ops_';
        } else if (categoryFilter === 'engineering_chat') {
          params.exclude_context_types = 'growth_radar,growth_signal,growth_lead,growth_agent,growth_playbook,growth_experiment,growth_llm';
          params.context_type = 'engineering_ops_chat';
        } else if (categoryFilter === 'engineering_devworker') {
          params.exclude_context_types = 'growth_radar,growth_signal,growth_lead,growth_agent,growth_playbook,growth_experiment,growth_llm';
          params.context_type = 'engineering_ops_devworker';
        }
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

  const fetchDurableForSession = async (sessionId: string) => {
    if (!sessionId) return;
    if (durableForksBySession[sessionId]) return;

    setDurableLoadingBySession((prev) => ({ ...prev, [sessionId]: true }));
    try {
      const forksRes = await apiClient.get(`/api/v1/admin/durable-sessions/${sessionId}/forks`);
      const forks: DurableFork[] = forksRes.data || [];
      setDurableForksBySession((prev) => ({ ...prev, [sessionId]: forks }));

      if (forks.length > 0) {
        // Default to most recent fork (API returns desc created_at)
        setSelectedForkBySession((prev) => ({ ...prev, [sessionId]: forks[0].id }));
      }
    } catch (error) {
      console.warn('Failed to fetch durable session forks:', error);
      setDurableForksBySession((prev) => ({ ...prev, [sessionId]: [] }));
    } finally {
      setDurableLoadingBySession((prev) => ({ ...prev, [sessionId]: false }));
    }
  };

  const resolveSessionIdForTask = async (taskId: string): Promise<string> => {
    if (!taskId) return taskId;
    if (resolvedSessionIdByTaskId[taskId]) return resolvedSessionIdByTaskId[taskId];

    // Default: treat taskId as sessionId (works for root bank_transaction tasks).
    let resolved = taskId;
    try {
      const taskRes = await apiClient.get(`/api/v1/tasks/${taskId}`);
      const t = taskRes.data || {};
      const extracted = t.extracted_data ?? t.extractedData ?? {};
      const dsMeta = extracted?.durable_session ?? extracted?.durableSession ?? null;

      if (dsMeta?.session_id) {
        resolved = String(dsMeta.session_id);
      } else if (t.source_task_id) {
        resolved = String(t.source_task_id);
      } else if (t.sourceTaskId) {
        resolved = String(t.sourceTaskId);
      }
    } catch {
      // ignore; fall back to taskId
    }

    setResolvedSessionIdByTaskId((prev) => ({ ...prev, [taskId]: resolved }));
    return resolved;
  };

  const fetchDurableEvents = async (sessionId: string, forkId: string) => {
    if (!sessionId || !forkId) return;
    const key = `${sessionId}:${forkId}`;
    if (durableEventsByFork[key]) return;

    try {
      const eventsRes = await apiClient.get(`/api/v1/admin/durable-sessions/${sessionId}/events`, {
        params: { fork_id: forkId, limit: 1000 }
      });
      const events: DurableEvent[] = eventsRes.data || [];
      // API returns desc created_at; display ascending seq
      const ordered = [...events].sort((a, b) => (a.seq ?? 0) - (b.seq ?? 0));
      setDurableEventsByFork((prev) => ({ ...prev, [key]: ordered }));
    } catch (error) {
      console.warn('Failed to fetch durable session events:', error);
      setDurableEventsByFork((prev) => ({ ...prev, [key]: [] }));
    }
  };

  const handleToggleExpand = async (trace: Trace) => {
    const chatId = trace.id;
    if (expandedTrace === chatId) {
      setExpandedTrace(null);
    } else {
      setExpandedTrace(chatId);
      await fetchTraceDetail(chatId);
      if (trace.task_id) {
        const sessionId = trace.durable_session_id || (await resolveSessionIdForTask(trace.task_id));
        await fetchDurableForSession(sessionId);
      }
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
      'MODE_SELECTED': { icon: <Settings className="w-4 h-4" />, color: 'text-blue-300', label: 'Mode Selected' },
      'PLAN_CREATED': { icon: <FileText className="w-4 h-4" />, color: 'text-purple-400', label: 'Plan' },
      'STEP_STARTED': { icon: <ArrowRight className="w-4 h-4" />, color: 'text-blue-300', label: 'Step Start' },
      'STEP_COMPLETED': { icon: <CheckCircle2 className="w-4 h-4" />, color: 'text-green-300', label: 'Step Done' },
      'STEP_FAILED': { icon: <XCircle className="w-4 h-4" />, color: 'text-red-300', label: 'Step Failed' },
      'SUBSTEP_STARTED': { icon: <ArrowRight className="w-4 h-4" />, color: 'text-blue-200', label: 'Substep Start' },
      'SUBSTEP_COMPLETED': { icon: <CheckCircle2 className="w-4 h-4" />, color: 'text-green-200', label: 'Substep Done' },
      'SUBSTEP_FAILED': { icon: <XCircle className="w-4 h-4" />, color: 'text-red-200', label: 'Substep Failed' },
      'CHECKPOINT_CREATED': { icon: <Database className="w-4 h-4" />, color: 'text-cyan-300', label: 'Checkpoint' },
      'CONTEXT_REQUESTED': { icon: <Key className="w-4 h-4" />, color: 'text-yellow-400', label: 'Context Requested' },
      'CONTEXT_PROVIDED': { icon: <Database className="w-4 h-4" />, color: 'text-cyan-400', label: 'Context Provided' },
      'CONTEXT_DECLINED': { icon: <XCircle className="w-4 h-4" />, color: 'text-red-400', label: 'Context Declined' },
      'CONTEXT_EXPIRED': { icon: <AlertTriangle className="w-4 h-4" />, color: 'text-yellow-400', label: 'Context Expired' },
      'CONTEXT_NEEDS_REAUTH': { icon: <Key className="w-4 h-4" />, color: 'text-red-400', label: 'Needs Reauth' },
      'PROMPT_LOADED': { icon: <FileText className="w-4 h-4" />, color: 'text-purple-400', label: 'Prompt Loaded' },
      'PROMPT_RENDERED': { icon: <Settings className="w-4 h-4" />, color: 'text-purple-300', label: 'Prompt Rendered' },
      'COOKIES_LOADED': { icon: <Cookie className="w-4 h-4" />, color: 'text-orange-400', label: 'Cookies Loaded' },
      'BROWSER_STARTED': { icon: <Globe className="w-4 h-4" />, color: 'text-blue-400', label: 'Browser Started' },
      'BROWSER_STEP': { icon: <ArrowRight className="w-4 h-4" />, color: 'text-blue-300', label: 'Browser Step' },
      'BROWSER_COMPLETED': { icon: <Globe className="w-4 h-4" />, color: 'text-green-400', label: 'Browser Done' },
      'BROWSER_EXECUTION_STARTED': { icon: <Globe className="w-4 h-4" />, color: 'text-blue-400', label: 'Browser Start' },
      'BROWSER_EXECUTION_COMPLETED': { icon: <Globe className="w-4 h-4" />, color: 'text-green-400', label: 'Browser End' },
      'LLM_REQUEST': { icon: <Zap className="w-4 h-4" />, color: 'text-yellow-400', label: 'LLM Request' },
      'LLM_RESPONSE': { icon: <Zap className="w-4 h-4" />, color: 'text-yellow-300', label: 'LLM Response' },
      'RESULT_PROCESSED': { icon: <CheckCircle2 className="w-4 h-4" />, color: 'text-green-400', label: 'Result' },
      'CONFIDENCE_UPDATED': { icon: <TrendingUp className="w-4 h-4" />, color: 'text-cyan-400', label: 'Confidence' },
      'CONFIDENCE_COMPUTED': { icon: <TrendingUp className="w-4 h-4" />, color: 'text-cyan-400', label: 'Confidence' },
      'RAW_OUTPUT_CAPTURED': { icon: <FileText className="w-4 h-4" />, color: 'text-purple-300', label: 'Raw Output' },
      'EXTRACTION_COMPUTED': { icon: <CheckCircle2 className="w-4 h-4" />, color: 'text-green-300', label: 'Extraction' },
      'GRADUATION_ATTEMPTED': { icon: <ArrowRight className="w-4 h-4" />, color: 'text-yellow-300', label: 'Graduation' },
      'GRADUATION_COMPLETED': { icon: <CheckCircle2 className="w-4 h-4" />, color: 'text-green-400', label: 'Graduated' },
      'HUMAN_ACTION': { icon: <Wrench className="w-4 h-4" />, color: 'text-orange-400', label: 'Human Action' },
      'TASK_STATUS_CHANGED': { icon: <Settings className="w-4 h-4" />, color: 'text-blue-400', label: 'Status Changed' },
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

  const estimateTokensFromText = (text: string) => {
    // Very rough heuristic: ~4 chars/token for English-ish text.
    // Useful for budgeting when provider/model doesn't report usage.
    return Math.max(1, Math.ceil(text.length / 4));
  };

  const estimateTraceTokens = (detail: TraceDetail | undefined) => {
    if (!detail) return null;
    let chars = 0;
    for (const m of detail.messages || []) {
      if (m.content) chars += m.content.length;
      if (m.json_response) chars += JSON.stringify(m.json_response).length;
    }
    return chars > 0 ? Math.max(1, Math.ceil(chars / 4)) : null;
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

      {/* Category Filter with Growth Dropdown */}
      <div className="flex items-center gap-3 flex-wrap">
        <div className="flex items-center gap-2">
          <Filter className="w-4 h-4 text-muted-foreground" />
          <span className="text-sm text-muted-foreground">Category:</span>
        </div>
        
        {/* Main categories (All Traces, Worker Tasks) */}
        <div className="flex items-center gap-1">
          {MAIN_CATEGORIES.map((cat) => {
            const Icon = cat.icon;
            const BadgeIcon = cat.badge?.icon;
            const isActive = categoryFilter === cat.id;
            return (
              <button
                key={cat.id}
                onClick={() => {
                  setCategoryFilter(cat.id);
                  setShowGrowthDropdown(false);
                }}
                title={cat.description}
                className={cn(
                  "relative flex items-center gap-1.5 px-3 py-1.5 text-sm rounded-lg transition-colors",
                  isActive
                    ? "bg-primary text-primary-foreground"
                    : "bg-secondary hover:bg-secondary/80 text-muted-foreground"
                )}
              >
                <Icon className="w-3.5 h-3.5" />
                <span>{cat.label}</span>
                {/* Floating badge for category type */}
                {BadgeIcon && (
                  <span 
                    className={cn(
                      "absolute -top-1.5 -right-1.5 p-0.5 rounded-full bg-card border border-border shadow-sm",
                      cat.badge?.color
                    )}
                    title={cat.badge?.label}
                  >
                    <BadgeIcon className="w-2.5 h-2.5" />
                  </span>
                )}
              </button>
            );
          })}
        </div>

        {/* Growth Engine Dropdown */}
        {/* Finance Dropdown */}
        <div className="relative">
          <button
            onClick={(e) => {
              e.stopPropagation();
              setShowFinanceDropdown(!showFinanceDropdown);
            }}
            className={cn(
              "relative flex items-center gap-2 px-3 py-1.5 text-sm rounded-lg transition-colors",
              isFinanceFilter
                ? "bg-gradient-to-r from-sky-500 to-blue-600 text-white"
                : "bg-secondary hover:bg-secondary/80 text-muted-foreground"
            )}
          >
            <Building2 className="w-3.5 h-3.5" />
            <span>{isFinanceFilter ? currentFinanceCategory.label : 'Finance'}</span>
            <ChevronDown
              className={cn(
                "w-3.5 h-3.5 transition-transform",
                showFinanceDropdown && "rotate-180"
              )}
            />
          </button>

          <AnimatePresence>
            {showFinanceDropdown && (
              <motion.div
                initial={{ opacity: 0, y: -10 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -10 }}
                className="absolute top-full left-0 mt-2 w-56 bg-card border border-border rounded-xl shadow-lg z-50 overflow-hidden"
              >
                <div className="p-1">
                  {FINANCE_CATEGORIES.map((cat) => {
                    const Icon = cat.icon;
                    const isActive = categoryFilter === cat.id;
                    return (
                      <button
                        key={cat.id}
                        onClick={() => {
                          setCategoryFilter(cat.id);
                          setShowFinanceDropdown(false);
                          setShowGrowthDropdown(false);
                        }}
                        className={cn(
                          "w-full flex items-center gap-3 px-3 py-2 text-left rounded-lg transition-colors",
                          isActive ? "bg-primary/10 text-primary" : "hover:bg-secondary"
                        )}
                      >
                        <Icon className="w-4 h-4" />
                        <div className="flex-1">
                          <div className="text-sm font-medium">{cat.label}</div>
                          <div className="text-xs text-muted-foreground">{cat.description}</div>
                        </div>
                        {isActive && <CheckCircle2 className="w-4 h-4" />}
                      </button>
                    );
                  })}
                </div>
              </motion.div>
            )}
          </AnimatePresence>
        </div>

        {/* Engineering Dropdown */}
        <div className="relative">
          <button
            onClick={(e) => {
              e.stopPropagation();
              setShowEngineeringDropdown(!showEngineeringDropdown);
            }}
            className={cn(
              "relative flex items-center gap-2 px-3 py-1.5 text-sm rounded-lg transition-colors",
              isEngineeringFilter
                ? "bg-gradient-to-r from-slate-700 to-slate-900 text-white"
                : "bg-secondary hover:bg-secondary/80 text-muted-foreground"
            )}
          >
            <Cpu className="w-3.5 h-3.5" />
            <span>{isEngineeringFilter ? currentEngineeringCategory.label : 'Engineering'}</span>
            <ChevronDown
              className={cn(
                "w-3.5 h-3.5 transition-transform",
                showEngineeringDropdown && "rotate-180"
              )}
            />
          </button>

          <AnimatePresence>
            {showEngineeringDropdown && (
              <motion.div
                initial={{ opacity: 0, y: -10 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -10 }}
                className="absolute top-full left-0 mt-2 w-64 bg-card border border-border rounded-xl shadow-lg z-50 overflow-hidden"
              >
                <div className="p-1">
                  {ENGINEERING_CATEGORIES.map((cat) => {
                    const Icon = cat.icon;
                    const isActive = categoryFilter === cat.id;
                    return (
                      <button
                        key={cat.id}
                        onClick={() => {
                          setCategoryFilter(cat.id);
                          setShowEngineeringDropdown(false);
                          setShowFinanceDropdown(false);
                          setShowGrowthDropdown(false);
                        }}
                        className={cn(
                          "w-full flex items-center gap-3 px-3 py-2 text-left rounded-lg transition-colors",
                          isActive ? "bg-primary/10 text-primary" : "hover:bg-secondary"
                        )}
                      >
                        <Icon className="w-4 h-4" />
                        <div className="flex-1">
                          <div className="text-sm font-medium">{cat.label}</div>
                          <div className="text-xs text-muted-foreground">{cat.description}</div>
                        </div>
                        {isActive && <CheckCircle2 className="w-4 h-4" />}
                      </button>
                    );
                  })}
                </div>
              </motion.div>
            )}
          </AnimatePresence>
        </div>

        <div className="relative">
          <button
            onClick={(e) => {
              e.stopPropagation();
              setShowGrowthDropdown(!showGrowthDropdown);
            }}
            className={cn(
              "relative flex items-center gap-2 px-3 py-1.5 text-sm rounded-lg transition-colors",
              isGrowthFilter
                ? "bg-gradient-to-r from-orange-500 to-amber-500 text-white"
                : "bg-secondary hover:bg-secondary/80 text-muted-foreground"
            )}
          >
            <TrendingUp className="w-3.5 h-3.5" />
            <span>{isGrowthFilter ? currentGrowthCategory.label : 'Growth Engine'}</span>
            <ChevronDown className={cn(
              "w-3.5 h-3.5 transition-transform",
              showGrowthDropdown && "rotate-180"
            )} />
            {/* Floating Admin badge for Growth Engine */}
            <span 
              className="absolute -top-1.5 -right-1.5 p-0.5 rounded-full bg-card border border-border shadow-sm text-orange-500"
              title="Admin"
            >
              <ShieldCheck className="w-2.5 h-2.5" />
            </span>
          </button>
          
          <AnimatePresence>
            {showGrowthDropdown && (
              <motion.div
                initial={{ opacity: 0, y: -10 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -10 }}
                className="absolute top-full left-0 mt-2 w-56 bg-card border border-border rounded-xl shadow-lg z-50 overflow-hidden"
              >
                <div className="p-1">
                  {GROWTH_CATEGORIES.map((cat) => {
                    const Icon = cat.icon;
                    const isActive = categoryFilter === cat.id;
                    return (
                      <button
                        key={cat.id}
                        onClick={() => {
                          setCategoryFilter(cat.id);
                          setShowGrowthDropdown(false);
                        }}
                        className={cn(
                          "w-full flex items-center gap-3 px-3 py-2 text-left rounded-lg transition-colors",
                          isActive
                            ? "bg-primary/10 text-primary"
                            : "hover:bg-secondary"
                        )}
                      >
                        <Icon className="w-4 h-4" />
                        <div className="flex-1">
                          <div className="text-sm font-medium">{cat.label}</div>
                          <div className="text-xs text-muted-foreground">{cat.description}</div>
                        </div>
                        {isActive && <CheckCircle2 className="w-4 h-4" />}
                      </button>
                    );
                  })}
                </div>
              </motion.div>
            )}
          </AnimatePresence>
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
                onClick={() => handleToggleExpand(trace)}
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
                        <div className="px-4 py-3 border-b border-border bg-secondary/20">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="inline-flex items-center gap-1 rounded-full border border-blue-300 bg-blue-50 px-2 py-0.5 text-[11px] font-medium text-blue-700">
                              <Database className="w-3 h-3" />
                              Raw Durable Trace (Admin)
                            </span>
                            <span className="inline-flex items-center gap-1 rounded-full border border-emerald-300 bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700">
                              <CheckCircle2 className="w-3 h-3" />
                              Customer Milestones (Task Details / Live)
                            </span>
                          </div>
                        </div>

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

                        {/* Durable Session Timeline */}
                        {trace.task_id && (
                          <div className="p-4 border-t border-border space-y-4">
                            <h4 className="text-sm font-medium flex items-center gap-2">
                              <Database className="w-4 h-4" />
                              Durable Session
                              <span className="inline-flex items-center rounded-full border border-blue-300 bg-blue-50 px-2 py-0.5 text-[10px] font-medium text-blue-700">
                                Raw trace
                              </span>
                            </h4>

                            {(() => {
                              const sid = resolvedSessionIdByTaskId[trace.task_id as string] || trace.task_id;
                              const forks = durableForksBySession[sid] || [];
                              const selectedFork = selectedForkBySession[sid] || '';

                              return durableLoadingBySession[sid] ? (
                              <div className="flex items-center gap-2 text-xs text-muted-foreground">
                                <Loader2 className="w-4 h-4 animate-spin" />
                                Loading session forks…
                              </div>
                            ) : (
                              <>
                                <div className="text-[11px] text-muted-foreground">
                                  Session: <span className="font-mono">{sid}</span>
                                  {sid !== trace.task_id ? (
                                    <span className="ml-2">(resolved from task lineage)</span>
                                  ) : null}
                                </div>

                                {forks.length === 0 ? (
                                  <div className="text-xs text-muted-foreground">
                                    No durable session forks found for this task yet.
                                  </div>
                                ) : (
                                  <>
                                    <div className="flex items-center gap-2">
                                      <span className="text-xs text-muted-foreground">Fork:</span>
                                      <select
                                        value={selectedFork}
                                        onChange={(e) => {
                                          const forkId = e.target.value;
                                          setSelectedForkBySession((prev) => ({ ...prev, [sid]: forkId }));
                                          fetchDurableEvents(sid, forkId);
                                        }}
                                        className="h-8 rounded-lg border border-border bg-background px-2 text-xs"
                                      >
                                        {forks.map((f) => (
                                          <option key={f.id} value={f.id}>
                                            {f.id.slice(0, 8)} • {new Date(f.created_at).toLocaleString()}
                                          </option>
                                        ))}
                                      </select>
                                      <button
                                        onClick={(e) => {
                                          e.stopPropagation();
                                          fetchDurableForSession(sid);
                                          const forkId = selectedFork || (forks[0]?.id ?? '');
                                          if (forkId) fetchDurableEvents(sid, forkId);
                                        }}
                                        className="p-2 hover:bg-secondary rounded-lg transition-colors text-muted-foreground"
                                        title="Refresh durable session"
                                      >
                                        <RefreshCw className="w-4 h-4" />
                                      </button>
                                    </div>

                                    {(() => {
                                      const forkId = selectedFork || forks[0]?.id;
                                      if (!forkId) return null;
                                      const key = `${sid}:${forkId}`;
                                      const events = durableEventsByFork[key];
                                      if (!events) {
                                        // kick initial fetch
                                        fetchDurableEvents(sid, forkId);
                                        return (
                                          <div className="flex items-center gap-2 text-xs text-muted-foreground">
                                            <Loader2 className="w-4 h-4 animate-spin" />
                                            Loading events…
                                          </div>
                                        );
                                      }
                                      if (events.length === 0) {
                                        return (
                                          <div className="text-xs text-muted-foreground">
                                            No events recorded for this fork yet.
                                          </div>
                                        );
                                      }
                                      return (
                                        <div className="space-y-1 max-h-64 overflow-y-auto">
                                          {events.map((ev, idx) => {
                                            const eventInfo = getEventTypeInfo(ev.event_type);
                                            return (
                                              <div
                                                key={ev.id}
                                                className="flex items-start gap-3 p-2 rounded text-sm bg-secondary/30"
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
                                                      #{ev.seq} • {new Date(ev.created_at).toLocaleTimeString()}
                                                    </span>
                                                  </div>
                                                  {(ev.actor_type || ev.actor_id) && (
                                                    <p className="text-xs mt-0.5 text-muted-foreground">
                                                      {(ev.actor_type || 'actor')}{ev.actor_id ? ` • ${ev.actor_id}` : ''}
                                                    </p>
                                                  )}
                                                  {ev.payload && Object.keys(ev.payload).length > 0 && (
                                                    <details className="mt-1">
                                                      <summary className="text-xs text-muted-foreground cursor-pointer hover:text-foreground">
                                                        View payload
                                                      </summary>
                                                      <pre className="text-xs mt-1 bg-black/20 p-2 rounded overflow-x-auto max-h-32">
                                                        {JSON.stringify(ev.payload, null, 2)}
                                                      </pre>
                                                    </details>
                                                  )}
                                                </div>
                                              </div>
                                            );
                                          })}
                                        </div>
                                      );
                                    })()}
                                  </>
                                )}
                              </>
                            );
                            })()}
                          </div>
                        )}

                        {/* Token / budget info */}
                        <div className="p-4 border-t border-border">
                          <h4 className="text-sm font-medium flex items-center gap-2">
                            <TrendingUp className="w-4 h-4" />
                            Tokens
                          </h4>
                          <div className="mt-2 text-xs text-muted-foreground">
                            {trace.total_tokens ? (
                              <span>{trace.input_tokens || 0} in / {trace.output_tokens || 0} out • {trace.total_tokens} total</span>
                            ) : (
                              <span>
                                {(() => {
                                  const est = estimateTraceTokens(traceDetails[trace.id]);
                                  return est ? `~${formatTokens(est)} est tokens (no provider usage reported)` : 'No token data available';
                                })()}
                              </span>
                            )}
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
                                {trace.total_tokens
                                  ? `${trace.total_tokens} total`
                                  : `~${estimateTraceTokens(traceDetails[trace.id]) || 0} est total`}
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
