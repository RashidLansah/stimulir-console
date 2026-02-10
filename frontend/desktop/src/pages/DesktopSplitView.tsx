import React, { useEffect, useState, useCallback, useRef, useMemo } from 'react';
import { SwipeArea } from '@/components/tasks/SwipeArea';
import { Task, TaskCard } from '@/components/tasks/TaskCard';
import { TaskDetailPanel } from '@/components/tasks/TaskDetailPanel';
import { TaskValidationChatBar } from '@/components/tasks/TaskValidationChatBar';
import { TaskFilters, TaskFiltersState } from '@/components/tasks/TaskFilters';
import { SessionReplayViewer, BrowserSession } from '@/components/replay/SessionReplayViewer';
import { LiveButton, WorkerStatusPopover } from '@/components/tasks/WorkerStatusPanel';
import { UserProfile } from '@/components/auth/UserProfile';
import { NotificationBell } from '@/components/notifications/NotificationBell';
import { BusinessSwitcher } from '@/components/profile/BusinessSwitcher';
import { MonthYearSelector } from '@/components/layout/MonthYearSelector';
import { useToast } from '@/components/ui/toaster';
import apiClient from '@/lib/api/client';
import { useAuth } from '@/lib/auth/auth-context';
import { useBusiness } from '@/lib/business-context';
import { useScopeStore } from '@/lib/stores/scope-store';
import { cn } from '@/lib/utils';
import {
  Check,
  X,
  MessageSquare,
  SkipForward,
  PanelRightOpen,
  PanelRightClose,
  RefreshCw,
  LayoutGrid,
  Layers,
  Building2,
  Filter,
  MessageCircle,
  Trash2
} from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { Link, useNavigate } from 'react-router-dom';
import { filterTasksByMonth } from '@/lib/tasks/month-filter';
import { computeNextSelection } from '@/lib/tasks/selection';
import { isSelectAllShortcut } from '@/lib/tasks/keyboard-shortcuts';
import { buildContextPack, saveContextPack } from '@/lib/agent-chat/context-pack';
import {
  deleteLocalChatHistorySession,
  getHistoryTagClass,
  getHistoryTags,
  getLocalChatHistorySessions,
  type LocalChatHistorySession,
} from '@/lib/agent-chat/history';

// Mock session data for demo
const MOCK_SESSION: BrowserSession = {
  id: 'session-1',
  taskId: 'task-1',
  startTime: '2024-01-15T10:00:00Z',
  endTime: '2024-01-15T10:02:30Z',
  duration: 150,
  url: 'https://app.booking.com/invoice/12345',
  title: 'Booking.com Invoice Processing',
  actions: [
    { id: 'a1', type: 'navigate', timestamp: 0, description: 'Navigated to Booking.com', url: 'https://booking.com' },
    { id: 'a2', type: 'click', timestamp: 5, description: 'Clicked Login button', element: '#login-btn', coordinates: { x: 80, y: 10 } },
    { id: 'a3', type: 'type', timestamp: 12, description: 'Entered email address', element: '#email-input', value: 'user@company.com' },
    { id: 'a4', type: 'click', timestamp: 18, description: 'Clicked password field', element: '#password-input', coordinates: { x: 50, y: 40 } },
    { id: 'a5', type: 'type', timestamp: 22, description: 'Entered password', element: '#password-input' },
    { id: 'a6', type: 'click', timestamp: 28, description: 'Submitted login form', element: '#submit-btn', coordinates: { x: 50, y: 60 } },
    { id: 'a7', type: 'navigate', timestamp: 35, description: 'Navigated to invoices page', url: 'https://booking.com/invoices' },
    { id: 'a8', type: 'click', timestamp: 45, description: 'Clicked invoice #12345', element: '.invoice-row', coordinates: { x: 30, y: 45 } },
    { id: 'a9', type: 'click', timestamp: 55, description: 'Downloaded PDF invoice', element: '#download-pdf', coordinates: { x: 70, y: 20 } },
    { id: 'a10', type: 'screenshot', timestamp: 60, description: 'Captured invoice screenshot' },
  ],
  screenshots: [
    { timestamp: 0, url: 'https://images.unsplash.com/photo-1460925895917-afdab827c52f?w=800&q=80' },
    { timestamp: 35, url: 'https://images.unsplash.com/photo-1551288049-bebda4e38f71?w=800&q=80' },
    { timestamp: 55, url: 'https://images.unsplash.com/photo-1554224155-6726b3ff858f?w=800&q=80' },
    { timestamp: 60, url: 'https://images.unsplash.com/photo-1586281380349-632531db7ed4?w=800&q=80' },
  ],
  networkRequests: [
    { id: 'n1', timestamp: 0, method: 'GET', url: 'https://booking.com/', status: 200, duration: 245, size: 52400 },
    { id: 'n2', timestamp: 28, method: 'POST', url: 'https://booking.com/api/auth/login', status: 200, duration: 890, size: 1024 },
    { id: 'n3', timestamp: 35, method: 'GET', url: 'https://booking.com/api/invoices', status: 200, duration: 340, size: 8500 },
    { id: 'n4', timestamp: 55, method: 'GET', url: 'https://booking.com/api/invoices/12345/pdf', status: 200, duration: 1200, size: 254000 },
  ],
};

type ViewMode = 'swipe' | 'list' | 'kanban';
type KanbanStatus = 'pending' | 'needs_context' | 'approved' | 'rejected' | 'leased' | 'failed';

const KANBAN_LANES: Array<{
  id: KanbanStatus;
  label: string;
  description: string;
  empty: string;
  dot: string;
  dropHint: string;
}> = [
  {
    id: 'leased',
    label: 'Leased',
    description: 'Agent executing (manual add only)',
    empty: 'No agents running tasks',
    dot: 'bg-indigo-500',
    dropHint: 'Drop to assign an agent',
  },
  {
    id: 'pending',
    label: 'Pending',
    description: 'Human review needed',
    empty: 'No tasks waiting for review',
    dot: 'bg-yellow-500',
    dropHint: 'Drop to queue for review',
  },
  {
    id: 'needs_context',
    label: 'Needs Context',
    description: 'Waiting on missing info',
    empty: 'No context requests right now',
    dot: 'bg-blue-500',
    dropHint: 'Drop to flag missing context',
  },
  {
    id: 'failed',
    label: 'Failed',
    description: 'Agent failed or gave up',
    empty: 'No failed tasks',
    dot: 'bg-rose-500',
    dropHint: 'Agent-only status',
  },
  {
    id: 'approved',
    label: 'Approved',
    description: 'Ready to be filed',
    empty: 'No approvals yet',
    dot: 'bg-green-500',
    dropHint: 'Drop to approve',
  },
  {
    id: 'rejected',
    label: 'Rejected',
    description: 'Marked as not valid',
    empty: 'No rejections yet',
    dot: 'bg-red-500',
    dropHint: 'Drop to reject',
  },
];

const mapTask = (task: any): Task => {
  const tags = Array.isArray(task.tags) ? [...task.tags] : [];
  return ({
  id: task.id,
  type: task.task_type,
  summary: task.summary,
  amount: task.extracted_data?.amount,
  currency: task.extracted_data?.currency,
  confidence: task.confidence_score,
  status: task.status,
  createdAt: task.created_at,
  extractedData: task.extracted_data,
  sourceStatus: task.source_status || 'active',
  executionMode: task.execution_mode,
  sessionRecordingUrl: task.session_recording_url,
  sessionRecordingDuration: task.session_recording_duration,
  sourceTaskId: task.source_task_id,
  tags,
  leaseExpiresAt: task.lease_expires_at,
  });
};

// Check if a leased task's lease has expired
function isLeaseExpired(task: Task): boolean {
  if (task.status !== 'leased' || !task.leaseExpiresAt) return false;
  return new Date(task.leaseExpiresAt) < new Date();
}

// Fetch a single task by ID (for stale lease detection)
async function fetchTaskById(taskId: string, accessToken: string, activeProfileId?: string): Promise<Task | null> {
  try {
    const url = activeProfileId
      ? `/api/v1/tasks/${taskId}?business_profile_id=${activeProfileId}`
      : `/api/v1/tasks/${taskId}`;
    const response = await apiClient.get(url, {
      headers: { Authorization: `Bearer ${accessToken}` },
    });
    return mapTask(response.data);
  } catch (error) {
    console.error(`Failed to refetch task ${taskId}:`, error);
    return null;
  }
}

const getKanbanStatus = (task: Task): KanbanStatus | null => {
  if (task.status === 'failed') return 'failed';
  if (task.status === 'leased') return 'leased';

  const needsContextTag = task.tags?.includes('needs_context');
  if (task.status === 'needs_context' || needsContextTag) return 'needs_context';

  if (task.status === 'approved') return 'approved';
  if (task.status === 'rejected') return 'rejected';

  // Map needs_human to pending (requires human review)
  if (task.status === 'pending' || task.status === 'needs_human') {
    return 'pending';
  }

  return null;
};

const getFilterStatus = (task: Task): string => {
  const lane = getKanbanStatus(task);
  if (lane === 'pending' || lane === 'needs_context' || lane === 'approved' || lane === 'rejected') {
    return lane;
  }
  return task.status;
};

const KanbanIcon = ({ className }: { className?: string }) => (
  <span className={cn("inline-grid grid-cols-3 items-end gap-0.5", className)}>
    <span className="h-3 w-1 rounded-sm bg-current" />
    <span className="h-3 w-1 rounded-sm bg-current" />
    <span className="h-3 w-1 rounded-sm bg-current" />
  </span>
);

export function DesktopSplitView() {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [allTasks, setAllTasks] = useState<Task[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedTask, setSelectedTask] = useState<Task | null>(null);
  const [isPanelOpen, setIsPanelOpen] = useState(false);
  const [isFiltersOpen, setIsFiltersOpen] = useState(false);
  const [showReplay, setShowReplay] = useState(false);
  const [isValidationChatOpen, setIsValidationChatOpen] = useState(false);
  const [selectedTaskIds, setSelectedTaskIds] = useState<Set<string>>(new Set());
  const [lastSelectedTaskId, setLastSelectedTaskId] = useState<string | null>(null);
  const [showChatHistory, setShowChatHistory] = useState(false);
  const [historySessions, setHistorySessions] = useState<LocalChatHistorySession[]>([]);
  const [historyOperationFilter, setHistoryOperationFilter] = useState<'all' | 'month_end_close' | 'reporting' | 'forecasting' | 'board_updates'>('all');
  const [viewMode, setViewMode] = useState<ViewMode>('swipe');
  const [showLivePopover, setShowLivePopover] = useState(false);
  const [focusedTaskId, setFocusedTaskId] = useState<string | null>(null);
  const [draggedTaskId, setDraggedTaskId] = useState<string | null>(null);
  const [dragOverLane, setDragOverLane] = useState<KanbanStatus | null>(null);
  const [isKanbanPanning, setIsKanbanPanning] = useState(false);
  const [filters, setFilters] = useState<TaskFiltersState>({
    status: [],
    type: [],
    confidenceRange: [0, 100],
  });
  const [isRefreshing, setIsRefreshing] = useState(false);
  const lastVisibleFetchAtRef = useRef(0);
  const kanbanScrollRef = useRef<HTMLDivElement | null>(null);
  const kanbanPanRef = useRef({ startX: 0, startScrollLeft: 0 });
  const chatHistoryRef = useRef<HTMLDivElement | null>(null);

  const { session } = useAuth();
  const { activeProfile } = useBusiness();
  const { addToast } = useToast();
  const navigate = useNavigate();
  const monthScope = useScopeStore((state) => state.monthScope);

  const laneCounts = useMemo(() => {
    const counts: Record<KanbanStatus, number> = {
      pending: 0,
      needs_context: 0,
      approved: 0,
      rejected: 0,
      leased: 0,
      failed: 0,
    };
    for (const task of allTasks) {
      const lane = getKanbanStatus(task);
      if (lane) counts[lane] += 1;
    }
    return counts;
  }, [allTasks]);

  const toggleTaskSelection = useCallback((taskId: string) => {
    setSelectedTaskIds((prev) => {
      const next = new Set(prev);
      if (next.has(taskId)) next.delete(taskId);
      else next.add(taskId);
      return next;
    });
    setLastSelectedTaskId(taskId);
  }, []);

  const handleListTaskSelect = useCallback(
    (task: Task, modifiers: { shiftKey: boolean; ctrlOrMetaKey: boolean }) => {
      const result = computeNextSelection({
        orderedIds: tasks.map((t) => t.id),
        selectedIds: selectedTaskIds,
        lastSelectedId: lastSelectedTaskId,
        clickedId: task.id,
        shiftKey: modifiers.shiftKey,
        ctrlOrMetaKey: modifiers.ctrlOrMetaKey,
      });

      setSelectedTaskIds(result.selectedIds);
      setLastSelectedTaskId(result.lastSelectedId);
      setSelectedTask(result.selectedIds.size === 0 ? null : task);
    },
    [tasks, selectedTaskIds, lastSelectedTaskId]
  );

  useEffect(() => {
    setSelectedTaskIds((prev) => {
      if (prev.size === 0) return prev;
      const idSet = new Set(allTasks.map((t) => t.id));
      const next = new Set(Array.from(prev).filter((id) => idSet.has(id)));
      return next;
    });
  }, [allTasks]);

  useEffect(() => {
    if (viewMode !== 'list' && selectedTaskIds.size > 0) {
      setSelectedTaskIds(new Set());
      setLastSelectedTaskId(null);
    }
  }, [viewMode, selectedTaskIds.size]);

  const openContextStudio = useCallback(
    (taskId: string, seed?: string, prompt?: string, contextTasks: Task[] = []) => {
      const monthKey = `${monthScope.year}-${String(monthScope.month).padStart(2, '0')}`;
      const params = new URLSearchParams();
      params.set('month', monthKey);
      if (seed) params.set('seed', seed);
      if (prompt) params.set('prompt', prompt);
      const contextPack = buildContextPack({
        mode: viewMode,
        monthKey,
        taskId,
        tasks: contextTasks,
        seed,
      });
      const ctxRef = saveContextPack(contextPack);
      params.set('ctxRef', ctxRef);
      navigate(`/context/${taskId}?${params.toString()}`);
    },
    [monthScope.month, monthScope.year, navigate, viewMode]
  );

  useEffect(() => {
    if (!showChatHistory) return;
    setHistorySessions(getLocalChatHistorySessions().slice(0, 30));
  }, [showChatHistory]);

  const filteredHistorySessions = useMemo(() => {
    if (historyOperationFilter === 'all') return historySessions;
    return historySessions.filter(
      (sessionItem) => sessionItem.metadata?.operationType === historyOperationFilter
    );
  }, [historySessions, historyOperationFilter]);

  useEffect(() => {
    if (!showChatHistory) return;

    const onPointerDown = (event: MouseEvent) => {
      const target = event.target as Node | null;
      if (!target) return;
      if (chatHistoryRef.current && !chatHistoryRef.current.contains(target)) {
        setShowChatHistory(false);
      }
    };

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setShowChatHistory(false);
      }
    };

    document.addEventListener('mousedown', onPointerDown);
    window.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [showChatHistory]);

  const fetchTasks = useCallback(async (isManualRefresh = false) => {
    if (isManualRefresh) setIsRefreshing(true);
    try {
      const url = activeProfile
        ? `/api/v1/tasks/?business_profile_id=${activeProfile.id}`
        : '/api/v1/tasks/';
      const response = await apiClient.get(url);
      const mappedTasks = filterTasksByMonth(
        response.data
        .map(mapTask)
        .sort((a: Task, b: Task) => (b.confidence ?? 0) - (a.confidence ?? 0)),
        monthScope
      ); // Sort high to low confidence
      setAllTasks(mappedTasks);
    } catch (error) {
      console.error("Failed to fetch tasks:", error);
      addToast("Failed to fetch tasks", "error");
    } finally {
      setLoading(false);
      setIsRefreshing(false);
    }
  }, [activeProfile, addToast, monthScope]);



  // Apply filters
  useEffect(() => {
    let filtered = [...allTasks];

    if (filters.status.length > 0) {
      filtered = filtered.filter(t => filters.status.includes(getFilterStatus(t)));
    } else if (viewMode === 'swipe') {
      // Default: only show pending tasks when no filter is active (swipe mode)
      filtered = filtered.filter(t => t.status === 'pending');
    }
    // List view with no status filter shows all tasks

    if (filters.type.length > 0) {
      filtered = filtered.filter(t => filters.type.includes(t.type));
    }

    filtered = filtered.filter(t => {
      const confidence = t.confidence ?? 0;
      return confidence >= filters.confidenceRange[0] && 
             confidence <= filters.confidenceRange[1];
    });

    setTasks(filtered);
  }, [filters, allTasks, viewMode]);

  const kanbanTasks = useMemo(() => {
    let filtered = [...allTasks];

    if (filters.status.length > 0) {
      filtered = filtered.filter(t => filters.status.includes(getFilterStatus(t)));
    }

    if (filters.type.length > 0) {
      filtered = filtered.filter(t => filters.type.includes(t.type));
    }

    filtered = filtered.filter(t => {
      const confidence = t.confidence ?? 0;
      return confidence >= filters.confidenceRange[0] && 
             confidence <= filters.confidenceRange[1];
    });

    return filtered;
  }, [allTasks, filters]);

  const kanbanGroups = useMemo(() => {
    const groups: Record<KanbanStatus, Task[]> = {
      pending: [],
      needs_context: [],
      approved: [],
      rejected: [],
      leased: [],
      failed: [],
    };

    for (const task of kanbanTasks) {
      const lane = getKanbanStatus(task);
      if (lane) groups[lane].push(task);
    }

    return groups;
  }, [kanbanTasks]);

  // Quick filter function for clicking stat badges
  const setQuickFilter = (status: string) => {
    if (filters.status.includes(status)) {
      // Remove filter if already active
      setFilters(prev => ({ ...prev, status: prev.status.filter(s => s !== status) }));
    } else {
      // Set as only filter
      setFilters(prev => ({ ...prev, status: [status] }));
    }
  };

  // Keyboard shortcuts
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const isTypingTarget = !!target && (
        target.tagName === 'INPUT' ||
        target.tagName === 'TEXTAREA' ||
        target.tagName === 'SELECT' ||
        target.isContentEditable
      );

      if (isTypingTarget) return;

      if (isValidationChatOpen && e.key === 'Escape') {
        e.preventDefault();
        setIsValidationChatOpen(false);
        return;
      }

      if (viewMode === 'list' && isSelectAllShortcut({ key: e.key, ctrlKey: e.ctrlKey, metaKey: e.metaKey })) {
        e.preventDefault();
        const allIds = tasks.map((task) => task.id);
        setSelectedTaskIds(new Set(allIds));
        setLastSelectedTaskId(allIds[allIds.length - 1] || null);
        setSelectedTask(tasks[0] || null);
        return;
      }

      if ((e.key === 'c' || e.key === 'C') && allTasks.length > 0) {
        e.preventDefault();
        if (!selectedTask && tasks[0]) {
          setSelectedTask(tasks[0]);
        }
        setIsValidationChatOpen(true);
        return;
      }

      if (viewMode !== 'swipe' || tasks.length === 0) return;
      const currentTask = tasks[0];
      
      switch (e.key) {
        case 'ArrowRight':
        case ' ':
          e.preventDefault();
          handleSwipe(currentTask.id, 'right');
          break;
        case 'ArrowLeft':
        case 'x':
        case 'X':
          e.preventDefault();
          handleSwipe(currentTask.id, 'left');
          break;
        case 'ArrowUp':
          e.preventDefault();
          handleSwipe(currentTask.id, 'up');
          break;
        case 'ArrowDown':
          e.preventDefault();
          handleSwipe(currentTask.id, 'down');
          break;
        case 'd':
        case 'D':
          e.preventDefault();
          setSelectedTask(currentTask);
          setIsPanelOpen(true);
          break;
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [tasks, allTasks.length, viewMode, isValidationChatOpen, selectedTask]);

  useEffect(() => {
    if (!session) return;

    let interval: ReturnType<typeof setInterval> | null = null;

    const startPolling = () => {
      if (interval) return;
      interval = setInterval(() => {
        fetchTasks();
      }, 30000);
    };

    const stopPolling = () => {
      if (interval) {
        clearInterval(interval);
        interval = null;
      }
    };

    const handleVisibility = () => {
      if (document.visibilityState === 'visible') {
        // Avoid "reload" feeling when window focus toggles rapidly (Electron/browser).
        const now = Date.now();
        if (now - lastVisibleFetchAtRef.current > 5000) {
          lastVisibleFetchAtRef.current = now;
          fetchTasks();
        }
        startPolling();
      } else {
        stopPolling();
      }
    };

    handleVisibility();
    document.addEventListener('visibilitychange', handleVisibility);
    return () => {
      stopPolling();
      document.removeEventListener('visibilitychange', handleVisibility);
    };
  }, [session, activeProfile?.id, fetchTasks]);

  useEffect(() => {
    fetchTasks(true);
  }, [monthScope.month, monthScope.year, fetchTasks]);

  // Stale lease detection: check for expired leases and refetch individually
  useEffect(() => {
    if (!session?.access_token) return;

    const checkStaleLeases = async () => {
      const staleTaskIds: string[] = [];

      // Identify stale leased tasks
      for (const task of allTasks) {
        if (isLeaseExpired(task)) {
          staleTaskIds.push(task.id);
        }
      }

      if (staleTaskIds.length === 0) return;

      // Refetch each stale task
      const updates: Task[] = [];
      for (const taskId of staleTaskIds) {
        const refetched = await fetchTaskById(taskId, session.access_token, activeProfile?.id);
        if (refetched) {
          updates.push(refetched);
        }
      }

      // Batch update state if any tasks changed
      if (updates.length > 0) {
        setAllTasks(prev => {
          const next = [...prev];
          for (const updated of updates) {
            const idx = next.findIndex(t => t.id === updated.id);
            if (idx >= 0) {
              next[idx] = updated;
            } else {
              next.push(updated);
            }
          }
          return next.sort((a, b) => (b.confidence ?? 0) - (a.confidence ?? 0));
        });
      }
    };

    // Check for stale leases every 2 seconds (faster than full poll)
    const staleCheckInterval = setInterval(checkStaleLeases, 2000);

    return () => clearInterval(staleCheckInterval);
  }, [session?.access_token, allTasks, activeProfile?.id]);

  const focusTaskInFeed = useCallback((task: Task) => {
    const lane = getKanbanStatus(task);
    if (lane === 'pending') {
      setFocusedTaskId(task.id);
      setFilters({ status: ['pending'], type: [], confidenceRange: [0, 100] });
      return;
    }
    setFocusedTaskId(null);
    if (lane) {
      setFilters({ status: [lane], type: [], confidenceRange: [0, 100] });
    } else {
      setFilters({ status: [], type: [], confidenceRange: [0, 100] });
    }
    setViewMode('list');
  }, []);

  const openTaskFromNotification = useCallback(async (taskId: string) => {
    const existingTask = allTasks.find((task) => task.id === taskId);
    if (existingTask) {
      setSelectedTask(existingTask);
      setIsPanelOpen(true);
      focusTaskInFeed(existingTask);
      return;
    }

    try {
      const response = await apiClient.get(`/api/v1/tasks/${taskId}`);
      const fetchedTask = mapTask(response.data);
      setAllTasks(prev => {
        const next = [...prev.filter(t => t.id !== fetchedTask.id), fetchedTask];
        return next.sort((a, b) => (b.confidence ?? 0) - (a.confidence ?? 0));
      });
      setSelectedTask(fetchedTask);
      setIsPanelOpen(true);
      focusTaskInFeed(fetchedTask);
    } catch (error) {
      console.error("Failed to open task from notification:", error);
      addToast("Failed to open task from notification", "error");
    }
  }, [allTasks, addToast, focusTaskInFeed]);

  const handleSwipe = useCallback(async (taskId: string, direction: "left" | "right" | "up" | "down") => {
    const task = tasks.find(t => t.id === taskId);
    if (!task) return;

    // For "down" (Context), open inline validation chat in this workspace.
    if (direction === "down") {
      setSelectedTask(task);
      setIsValidationChatOpen(true);
      return;
    }

    // For "up" (Skip), just move task to end of queue - no status change, no API call
    if (direction === "up") {
      setTasks(prev => {
        const withoutCurrent = prev.filter(t => t.id !== taskId);
        return [...withoutCurrent, task]; // Move to end
      });
      addToast(`Skipped: ${task.summary.slice(0, 40)}...`, "skip", 2000);
      return;
    }

    // For approve/reject - update status
    const originalStatus = task.status;
    const newStatus = direction === "right" ? 'approved' : 'rejected';

    // Undo function to revert the action
    const handleUndo = async () => {
      // Revert UI state - put task back at beginning of queue
      setTasks(prev => [{ ...task, status: originalStatus }, ...prev]);
      setAllTasks(prev => prev.map(t => 
        t.id === taskId ? { ...t, status: originalStatus } : t
      ));
      
      // Revert in database
      try {
        await apiClient.put(`/api/v1/tasks/${taskId}`, { status: originalStatus, verified_at: null });
        addToast("Action undone", "info", 2000);
      } catch (error) {
        console.error("Failed to undo:", error);
        addToast("Failed to undo action", "error");
      }
    };

    // Optimistic UI update - remove from swipe queue
    setTasks(prev => prev.filter(t => t.id !== taskId));
    
    // Update status in allTasks
    setAllTasks(prev => prev.map(t => 
      t.id === taskId ? { ...t, status: newStatus } : t
    ));

    // Show toast with undo option
    if (direction === "right") {
      addToast(`Approved: ${task.summary.slice(0, 40)}...`, "approve", 5000, handleUndo);
    } else if (direction === "left") {
      addToast(`Rejected: ${task.summary.slice(0, 40)}...`, "reject", 5000, handleUndo);
    }

    // API call to persist status change
    try {
      await apiClient.put(`/api/v1/tasks/${taskId}`, { 
        status: newStatus, 
        verified_at: new Date().toISOString() 
      });
    } catch (error) {
      console.error("Failed to update task:", error);
      addToast("Failed to update task", "error");
      // Revert on error
      setTasks(prev => [task, ...prev]);
      setAllTasks(prev => prev.map(t => 
        t.id === taskId ? { ...t, status: originalStatus } : t
      ));
    }
  }, [tasks, addToast]);

  const handleTaskSelect = (task: Task) => {
    setSelectedTask(task);
    setIsPanelOpen(true);
  };

  // Handle status change from detail panel
  const handleStatusChange = useCallback(async (taskId: string, newStatus: string) => {
    const task = allTasks.find(t => t.id === taskId);
    if (!task) return;

    const oldStatus = task.status;

    // Optimistic UI update
    setAllTasks(prev => prev.map(t => 
      t.id === taskId ? { ...t, status: newStatus as Task['status'] } : t
    ));
    setTasks(prev => prev.map(t => 
      t.id === taskId ? { ...t, status: newStatus as Task['status'] } : t
    ));
    
    // Update selected task if it's the one being changed
    if (selectedTask?.id === taskId) {
      setSelectedTask(prev => prev ? { ...prev, status: newStatus as Task['status'] } : null);
    }

    // Show toast
    const statusLabels: Record<string, string> = {
      approved: 'Approved',
      rejected: 'Rejected',
      pending: 'Re-queued',
      needs_context: 'Marked for context',
      leased: 'Assigned to agent',
      failed: 'Marked failed'
    };
    addToast(`${statusLabels[newStatus]}: ${task.summary.slice(0, 40)}...`, 
      newStatus === 'approved' ? 'approve' : 
      newStatus === 'rejected' ? 'reject' : 
      newStatus === 'needs_context' ? 'context' :
      newStatus === 'failed' ? 'error' : 'info', 
      3000
    );

    // API call
    try {
      const payload: any = { status: newStatus };
      if (newStatus === 'approved' || newStatus === 'rejected') {
        payload.verified_at = new Date().toISOString();
      } else if (newStatus === 'pending') {
        payload.verified_at = null;
      }
      await apiClient.put(`/api/v1/tasks/${taskId}`, payload);
    } catch (error) {
      console.error("Failed to update task status:", error);
      addToast("Failed to update task", "error");
      // Revert on error
      setAllTasks(prev => prev.map(t => 
        t.id === taskId ? { ...t, status: oldStatus as Task['status'] } : t
      ));
      setTasks(prev => prev.map(t => 
        t.id === taskId ? { ...t, status: oldStatus as Task['status'] } : t
      ));
      if (selectedTask?.id === taskId) {
        setSelectedTask(prev => prev ? { ...prev, status: oldStatus as Task['status'] } : null);
      }
    }
  }, [allTasks, selectedTask, addToast]);

  const canDropInLane = useCallback((task: Task, targetLane: KanbanStatus) => {
    const currentLane = getKanbanStatus(task);
    if (!currentLane || currentLane === targetLane) return false;
    if (currentLane === 'failed') return false;
    if (targetLane === 'failed') return false;
    if (targetLane === 'pending') return false;

    if (targetLane === 'leased') {
      // Allow dragging from needs_context back to leased (cancels context request)
      return currentLane === 'pending' || currentLane === 'needs_context';
    }

    if (targetLane === 'needs_context') {
      return currentLane === 'pending';
    }

    if (targetLane === 'approved' || targetLane === 'rejected') {
      return currentLane === 'pending' || currentLane === 'needs_context';
    }

    return false;
  }, []);

  const handleLaneDrop = useCallback(async (task: Task, targetLane: KanbanStatus) => {
    if (!canDropInLane(task, targetLane)) return;
    
    const currentLane = getKanbanStatus(task);
    
    // If moving from needs_context to leased, cancel context requests first
    if (currentLane === 'needs_context' && targetLane === 'leased') {
      try {
        // Cancel all pending context requests for this task
        const response = await apiClient.get(`/api/v1/context/requests/task/${task.id}`);
        const contextRequests = response.data || [];
        
        for (const request of contextRequests) {
          if (request.status === 'pending') {
            await apiClient.delete(`/api/v1/context/requests/${request.id}`);
          }
        }
        
        // Remove needs_context tag from task
        const updatedTags = (task.tags || []).filter(tag => tag !== 'needs_context');
        await apiClient.put(`/api/v1/tasks/${task.id}`, { 
          status: 'leased',
          tags: updatedTags
        });
        
        // Update local state
        setAllTasks(prev => prev.map(t => 
          t.id === task.id ? { ...t, status: 'leased' as const, tags: updatedTags } : t
        ));
        setTasks(prev => prev.map(t => 
          t.id === task.id ? { ...t, status: 'leased' as const, tags: updatedTags } : t
        ));
        if (selectedTask?.id === task.id) {
          setSelectedTask(prev => prev ? { ...prev, status: 'leased' as const, tags: updatedTags } : null);
        }
        
        addToast('Context request cancelled, task moved to agent', 'info', 3000);
        return;
      } catch (error) {
        console.error('Failed to cancel context request:', error);
        addToast('Failed to cancel context request', 'error');
        return;
      }
    }
    
    handleStatusChange(task.id, targetLane);
  }, [canDropInLane, handleStatusChange, selectedTask, addToast]);

  const handleKanbanWheel = useCallback((event: WheelEvent) => {
    const container = kanbanScrollRef.current;
    if (!container) return;

    const target = event.target as HTMLElement;
    const isVerticalScrollArea = Boolean(target.closest('[data-kanban-scroll]'));

    if (isVerticalScrollArea && !event.shiftKey) {
      return;
    }

    if (event.deltaX !== 0) {
      return;
    }

    if (event.deltaY === 0) {
      return;
    }

    if (event.cancelable) {
      event.preventDefault();
    }
    container.scrollLeft += event.deltaY;
  }, []);

  useEffect(() => {
    if (viewMode !== 'kanban') {
      return;
    }
    const container = kanbanScrollRef.current;
    if (!container) return;

    container.addEventListener('wheel', handleKanbanWheel, { passive: false });
    return () => {
      container.removeEventListener('wheel', handleKanbanWheel);
    };
  }, [handleKanbanWheel, viewMode]);

  const handleKanbanPointerDown = useCallback((event: React.PointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    const target = event.target as HTMLElement;
    if (target.closest('[data-kanban-card]')) return;
    const container = kanbanScrollRef.current;
    if (!container) return;

    kanbanPanRef.current = {
      startX: event.clientX,
      startScrollLeft: container.scrollLeft,
    };
    setIsKanbanPanning(true);
    container.setPointerCapture(event.pointerId);
  }, []);

  const handleKanbanPointerMove = useCallback((event: React.PointerEvent<HTMLDivElement>) => {
    if (!isKanbanPanning) return;
    const container = kanbanScrollRef.current;
    if (!container) return;
    const deltaX = event.clientX - kanbanPanRef.current.startX;
    container.scrollLeft = kanbanPanRef.current.startScrollLeft - deltaX;
  }, [isKanbanPanning]);

  const handleKanbanPointerUp = useCallback((event: React.PointerEvent<HTMLDivElement>) => {
    if (!isKanbanPanning) return;
    setIsKanbanPanning(false);
    kanbanScrollRef.current?.releasePointerCapture(event.pointerId);
  }, [isKanbanPanning]);

  // Handle task deletion
  const handleDeleteTask = useCallback(async (taskId: string) => {
    const task = allTasks.find(t => t.id === taskId);
    if (!task) return;

    // Optimistic UI update - remove from lists
    setAllTasks(prev => prev.filter(t => t.id !== taskId));
    setTasks(prev => prev.filter(t => t.id !== taskId));

    // Clear selection if deleted task was selected
    if (selectedTask?.id === taskId) {
      setSelectedTask(null);
    }

    addToast(`Deleted: ${task.summary.slice(0, 40)}...`, "info", 3000);

    // API call
    try {
      await apiClient.delete(`/api/v1/tasks/${taskId}`);
    } catch (error) {
      console.error("Failed to delete task:", error);
      addToast("Failed to delete task", "error");
      // Revert on error
      setAllTasks(prev => [...prev, task]);
      setTasks(prev => [...prev, task]);
    }
  }, [allTasks, selectedTask, addToast]);

  if (loading) {
    return (
      <div className="flex items-center justify-center h-screen bg-background">
        <div className="flex flex-col items-center gap-4">
          <div className="w-12 h-12 border-4 border-primary border-t-transparent rounded-full animate-spin" />
          <p className="text-muted-foreground">Loading tasks...</p>
        </div>
      </div>
    );
  }

  // pendingTasks for swipe mode (only show tasks that can be actioned)
  const pendingTasks = tasks.filter(t => t.status === 'pending');
  const orderedPendingTasks = focusedTaskId
    ? [
        ...pendingTasks.filter(task => task.id === focusedTaskId),
        ...pendingTasks.filter(task => task.id !== focusedTaskId),
      ]
    : pendingTasks;
  const currentTask = orderedPendingTasks[0];
  const selectedTasksForBulk = allTasks.filter((task) => selectedTaskIds.has(task.id));
  const actionTasks =
    viewMode === 'swipe'
      ? currentTask
        ? [currentTask]
        : []
      : selectedTasksForBulk.length > 0
      ? selectedTasksForBulk
      : selectedTask
      ? [selectedTask]
      : tasks[0]
      ? [tasks[0]]
      : [];
  const actionTaskCount = actionTasks.length;
  const canAct = actionTaskCount > 0;

  const handleApproveFromBar = async () => {
    if (!canAct) return;
    if (viewMode === 'swipe' && currentTask) {
      await handleSwipe(currentTask.id, 'right');
      return;
    }
    for (const task of actionTasks) {
      await handleStatusChange(task.id, 'approved');
    }
    if (selectedTaskIds.size > 0) {
      setSelectedTaskIds(new Set());
    }
  };

  const handleRejectFromBar = async () => {
    if (!canAct) return;
    if (viewMode === 'swipe' && currentTask) {
      await handleSwipe(currentTask.id, 'left');
      return;
    }
    for (const task of actionTasks) {
      await handleStatusChange(task.id, 'rejected');
    }
    if (selectedTaskIds.size > 0) {
      setSelectedTaskIds(new Set());
    }
  };

  const handleSkipFromBar = async () => {
    if (!canAct) return;
    if (viewMode === 'swipe' && currentTask) {
      await handleSwipe(currentTask.id, 'up');
      return;
    }
    const cleared = selectedTaskIds.size;
    setSelectedTaskIds(new Set());
    if (cleared > 0) {
      addToast(`Skipped ${cleared} selected tasks`, 'skip', 2000);
    }
  };

  const handleContextFromBar = () => {
    if (!canAct) return;
    if (!selectedTask && actionTasks[0]) {
      setSelectedTask(actionTasks[0]);
    }
    setIsValidationChatOpen(true);
  };
  
  // Auto-switch to list view if filtering non-pending tasks
  const isFilteringNonPending = filters.status.length > 0 && !filters.status.includes('pending');
  const shouldShowSwipe = viewMode === 'swipe' && !isFilteringNonPending;

  if (!activeProfile && !loading) {
    return (
      <div className="h-screen flex flex-col bg-background">
        <header className="bg-card border-b border-border px-3 sm:px-6 py-3 sm:py-4 flex-shrink-0">
          <div className="flex justify-between items-center">
            <div className="flex items-center gap-2 sm:gap-3">
              <img src="/icon-48.png" alt="Stimulir" className="w-8 h-8 sm:w-10 sm:h-10 flex-shrink-0" />
              <h1 className="text-lg sm:text-xl font-bold text-foreground whitespace-nowrap">Stimulir Console</h1>
            </div>
            <div className="flex items-center gap-1.5 sm:gap-2">
              <NotificationBell onOpenTask={openTaskFromNotification} />
              <UserProfile />
            </div>
          </div>
        </header>
        <div className="flex-1 flex flex-col items-center justify-center p-6 text-center">
          <Building2 className="w-24 h-24 text-muted-foreground/20 mb-6" />
          <h2 className="text-2xl font-bold text-foreground mb-2">Welcome to Stimulir</h2>
          <p className="text-muted-foreground max-w-md mb-8">
            To get started, create a business profile to manage your tasks, 
            or ask an owner to invite you to an existing business.
          </p>
          <Link
            to="/profiles"
            className="px-8 py-3 bg-primary text-primary-foreground rounded-xl font-bold hover:opacity-90 transition-opacity"
          >
            Create Business Profile
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="h-screen flex flex-col bg-background overflow-hidden">
      {/* Header */}
      <header className="bg-card border-b border-border px-3 sm:px-4 lg:px-6 py-2 sm:py-3 lg:py-4 flex-shrink-0 relative z-40">
        <div className="flex justify-between items-center gap-2">
          <div className="flex items-center gap-2 lg:gap-3 flex-shrink-0 min-w-0">
            <img
              src="/icon-48.png"
              alt="Stimulir"
              className="w-7 h-7 sm:w-8 sm:h-8 lg:w-10 lg:h-10 flex-shrink-0"
            />
            <h1 className="text-base sm:text-lg lg:text-xl font-bold text-foreground whitespace-nowrap hidden sm:block">Stimulir Console</h1>
          </div>

          <div className="flex items-center gap-1.5 sm:gap-2 lg:gap-3 min-w-0">
            <BusinessSwitcher />
            <MonthYearSelector />

            <div className="h-6 w-px bg-border hidden xl:block" />

            {/* View Mode Toggle */}
            <div className="flex items-center bg-secondary rounded-lg p-0.5 sm:p-1 flex-shrink-0">
              <button
                onClick={() => setViewMode('swipe')}
                className={cn(
                  "flex items-center gap-1 lg:gap-2 px-1.5 sm:px-2 lg:px-3 py-1 sm:py-1.5 rounded-md text-xs sm:text-sm font-medium transition-all",
                  viewMode === 'swipe' ? "bg-card shadow-sm text-foreground" : "text-muted-foreground hover:text-foreground"
                )}
                title="Swipe view"
              >
                <Layers className="w-3.5 h-3.5 sm:w-4 sm:h-4" />
                <span className="hidden xl:inline">Swipe</span>
              </button>
              <button
                onClick={() => setViewMode('list')}
                className={cn(
                  "flex items-center gap-1 lg:gap-2 px-1.5 sm:px-2 lg:px-3 py-1 sm:py-1.5 rounded-md text-xs sm:text-sm font-medium transition-all",
                  viewMode === 'list' ? "bg-card shadow-sm text-foreground" : "text-muted-foreground hover:text-foreground"
                )}
                title="List view"
              >
                <LayoutGrid className="w-3.5 h-3.5 sm:w-4 sm:h-4" />
                <span className="hidden xl:inline">List</span>
              </button>
              <button
                onClick={() => setViewMode('kanban')}
                className={cn(
                  "flex items-center gap-1 lg:gap-2 px-1.5 sm:px-2 lg:px-3 py-1 sm:py-1.5 rounded-md text-xs sm:text-sm font-medium transition-all",
                  viewMode === 'kanban' ? "bg-card shadow-sm text-foreground" : "text-muted-foreground hover:text-foreground"
                )}
                title="Kanban view"
              >
                <KanbanIcon className="w-3.5 h-3.5 sm:w-4 sm:h-4" />
                <span className="hidden xl:inline">Kanban</span>
              </button>
            </div>

            {/* Live Button */}
            <LiveButton
              onClick={() => setShowLivePopover(!showLivePopover)}
              isActive={showLivePopover}
            />

            <div className="h-6 w-px bg-border hidden xl:block" />

            <div className="hidden xl:flex items-center gap-1 text-xs min-w-0 shrink">
              <button
                onClick={() => setQuickFilter('pending')}
                title="Filter: pending"
                className={cn(
                  "px-2 py-1 rounded-full font-medium transition-all whitespace-nowrap",
                  filters.status.includes('pending')
                    ? "bg-yellow-500 text-white ring-2 ring-yellow-300"
                    : "bg-yellow-100 text-yellow-800 hover:bg-yellow-200"
                )}
              >
                {laneCounts.pending} <span className="hidden 2xl:inline ml-0.5">pending</span>
              </button>
              <button
                onClick={() => setQuickFilter('approved')}
                title="Filter: approved"
                className={cn(
                  "px-2 py-1 rounded-full font-medium transition-all whitespace-nowrap",
                  filters.status.includes('approved')
                    ? "bg-green-500 text-white ring-2 ring-green-300"
                    : "bg-green-100 text-green-800 hover:bg-green-200"
                )}
              >
                {laneCounts.approved} <span className="hidden 2xl:inline ml-0.5">approved</span>
              </button>
              <button
                onClick={() => setQuickFilter('rejected')}
                title="Filter: rejected"
                className={cn(
                  "px-2 py-1 rounded-full font-medium transition-all whitespace-nowrap",
                  filters.status.includes('rejected')
                    ? "bg-red-500 text-white ring-2 ring-red-300"
                    : "bg-red-100 text-red-800 hover:bg-red-200"
                )}
              >
                {laneCounts.rejected} <span className="hidden 2xl:inline ml-0.5">rejected</span>
              </button>
              {laneCounts.needs_context > 0 && (
                <button
                  onClick={() => setQuickFilter('needs_context')}
                  title="Filter: needs context"
                  className={cn(
                    "px-2 py-1 rounded-full font-medium transition-all whitespace-nowrap",
                    filters.status.includes('needs_context')
                      ? "bg-blue-500 text-white ring-2 ring-blue-300"
                      : "bg-blue-100 text-blue-800 hover:bg-blue-200"
                  )}
                >
                  {laneCounts.needs_context} <span className="hidden 2xl:inline ml-0.5">context</span>
                </button>
              )}
            </div>

            <TaskFilters
              filters={filters}
              onChange={setFilters}
              isOpen={isFiltersOpen}
              onToggle={() => setIsFiltersOpen(!isFiltersOpen)}
            />

            <button
              onClick={() => fetchTasks(true)}
              disabled={isRefreshing}
              className="p-1.5 sm:p-2 hover:bg-secondary rounded-lg transition-colors disabled:opacity-50 flex-shrink-0"
              title="Refresh tasks"
            >
              <RefreshCw className={cn("w-4 h-4 sm:w-5 sm:h-5 text-muted-foreground", isRefreshing && "animate-spin")} />
            </button>

            <button
              onClick={() => setIsPanelOpen(!isPanelOpen)}
              className={cn(
                "p-1.5 sm:p-2 rounded-lg transition-colors hidden lg:block flex-shrink-0",
                isPanelOpen ? "bg-primary text-primary-foreground" : "hover:bg-secondary"
              )}
              title="Toggle detail panel"
            >
              {isPanelOpen ? (
                <PanelRightClose className="w-4 h-4 sm:w-5 sm:h-5" />
              ) : (
                <PanelRightOpen className="w-4 h-4 sm:w-5 sm:h-5 text-muted-foreground" />
              )}
            </button>

            <div className="h-6 w-px bg-border hidden xl:block" />

            <div ref={chatHistoryRef} className="relative">
              <button
                onClick={() => setShowChatHistory((prev) => !prev)}
                className="relative p-1.5 sm:p-2 hover:bg-secondary rounded-lg transition-colors"
                title="Chat history"
              >
                <MessageCircle className="w-4 h-4 sm:w-5 sm:h-5 text-muted-foreground" />
                {historySessions.length > 0 && (
                  <span className="absolute -right-0.5 -top-0.5 inline-flex min-w-[16px] items-center justify-center rounded-full bg-primary px-1 text-[10px] font-semibold text-primary-foreground">
                    {Math.min(filteredHistorySessions.length, 9)}
                  </span>
                )}
              </button>

              {showChatHistory && (
                <div className="absolute right-0 z-50 mt-2 w-80 rounded-xl border border-border bg-card p-2 shadow-xl">
                  <div className="flex items-center justify-between px-2 py-1">
                    <div className="text-xs font-medium text-muted-foreground">Finance Chat History</div>
                    <select
                      value={historyOperationFilter}
                      onChange={(e) => setHistoryOperationFilter(e.target.value as 'all' | 'month_end_close' | 'reporting' | 'forecasting' | 'board_updates')}
                      className="rounded border border-border bg-background px-1.5 py-0.5 text-[10px] text-foreground"
                      aria-label="Filter history by business operation"
                    >
                      <option value="all">All ops</option>
                      <option value="month_end_close">Month-end close</option>
                      <option value="reporting">Reporting</option>
                      <option value="forecasting">Forecasting</option>
                      <option value="board_updates">Board updates</option>
                    </select>
                  </div>
                  <div className="max-h-80 overflow-y-auto">
                    {filteredHistorySessions.length === 0 ? (
                      <div className="px-2 py-4 text-center text-xs text-muted-foreground">No chat history yet</div>
                    ) : (
                      filteredHistorySessions.map((sessionItem) => {
                        const tags = getHistoryTags(sessionItem);
                        const sessionSummary = sessionItem.metadata?.summary?.trim();
                        return (
                          <div key={sessionItem.id} className="group relative rounded-lg hover:bg-secondary">
                            <button
                              onClick={() => {
                                const taskIdFromHistory =
                                  sessionItem.metadata?.topicId || selectedTask?.id || tasks[0]?.id;
                                if (!taskIdFromHistory) {
                                  addToast('This conversation has no linked task in the current scope.', 'error');
                                  return;
                                }
                                const monthKey = sessionItem.metadata?.monthKey || `${monthScope.year}-${String(monthScope.month).padStart(2, '0')}`;
                                navigate(`/context/${taskIdFromHistory}?month=${monthKey}&session=${sessionItem.id}`);
                                setShowChatHistory(false);
                              }}
                              className="w-full rounded-lg px-2 py-2 pr-8 text-left"
                            >
                              <p className="truncate text-sm font-medium text-foreground">{sessionItem.title || 'Conversation'}</p>
                              {sessionSummary ? <p className="truncate text-[11px] text-muted-foreground">{sessionSummary}</p> : null}
                              <p className="text-[10px] text-muted-foreground/80">{new Date(sessionItem.updatedAt).toLocaleString()}</p>
                              <div className="mt-1 flex flex-wrap gap-1">
                                {tags.map((tag) => (
                                  <span key={tag} className={cn('rounded-full border px-2 py-0.5 text-[10px]', getHistoryTagClass(tag))}>
                                    {tag}
                                  </span>
                                ))}
                              </div>
                            </button>

                            <button
                              type="button"
                              onClick={(event) => {
                                event.stopPropagation();
                                deleteLocalChatHistorySession(sessionItem.id);
                                setHistorySessions((prev) => prev.filter((session) => session.id !== sessionItem.id));
                              }}
                              className="absolute right-1.5 top-1.5 rounded-md p-1 text-muted-foreground opacity-0 transition-opacity hover:bg-destructive/10 hover:text-destructive group-hover:opacity-100"
                              aria-label={`Delete ${sessionItem.title || 'conversation'}`}
                              title="Delete conversation"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        );
                      })
                    )}
                  </div>
                </div>
              )}
            </div>

            <NotificationBell onOpenTask={openTaskFromNotification} />

            <UserProfile />
          </div>
        </div>
      </header>

      {/* Main Content */}
      <div className="flex-1 flex overflow-hidden">
        {/* Left Panel - Task Feed */}
        <div className={cn(
          "flex-1 min-w-0 flex flex-col transition-all duration-300",
          isPanelOpen ? "mr-0" : "mr-0"
        )}>
          {shouldShowSwipe ? (
            // Swipe View - only for pending tasks
            <div className="flex-1 flex items-center justify-center relative px-4 py-6">
              {orderedPendingTasks.length === 0 ? (
                <div className="flex flex-col items-center justify-center text-muted-foreground">
                  <div className="w-24 h-24 rounded-full bg-green-100 flex items-center justify-center mb-6">
                    <Check className="w-12 h-12 text-green-600" />
                  </div>
                  <p className="text-2xl font-semibold text-foreground">All caught up!</p>
                  <p className="text-sm mt-2">No pending tasks to verify.</p>
                  <button
                    onClick={() => fetchTasks(true)}
                    disabled={isRefreshing}
                    className="mt-6 px-6 py-2 bg-primary text-primary-foreground rounded-lg hover:opacity-90 transition-opacity disabled:opacity-50 flex items-center gap-2"
                  >
                    {isRefreshing && <RefreshCw className="w-4 h-4 animate-spin" />}
                    Refresh Tasks
                  </button>
                </div>
              ) : (
                <>
                  {/* Stack effect - background cards */}
                  {orderedPendingTasks.length > 2 && (
                    <div className="absolute w-full max-w-md bg-card rounded-xl shadow-sm border border-border h-[420px] scale-90 translate-y-8 opacity-40" />
                  )}
                  {orderedPendingTasks.length > 1 && (
                    <div className="absolute w-full max-w-md bg-card rounded-xl shadow-md border border-border h-[420px] scale-95 translate-y-4 opacity-70" />
                  )}
                  
                  <SwipeArea 
                    key={currentTask.id} 
                    task={currentTask} 
                    onSwipe={(dir) => handleSwipe(currentTask.id, dir)} 
                    onClick={() => handleTaskSelect(currentTask)}
                  />
                </>
              )}
            </div>
          ) : viewMode === 'kanban' ? (
            // Kanban View
            <div className="flex-1 overflow-hidden">
              <div
                ref={kanbanScrollRef}
                onPointerDown={handleKanbanPointerDown}
                onPointerMove={handleKanbanPointerMove}
                onPointerUp={handleKanbanPointerUp}
                onPointerLeave={handleKanbanPointerUp}
                className={cn(
                  "h-full overflow-x-auto overflow-y-hidden",
                  isKanbanPanning ? "cursor-grabbing" : "cursor-grab"
                )}
              >
                <div className="inline-flex h-full w-max gap-4 px-4 py-6">
                  {KANBAN_LANES.map((lane) => {
                    const laneTasks = kanbanGroups[lane.id];
                    const isDragTarget = dragOverLane === lane.id;
                    const draggedTask = draggedTaskId
                      ? allTasks.find(task => task.id === draggedTaskId) || null
                      : null;
                    const canDrop =
                      draggedTask && canDropInLane(draggedTask, lane.id);

                    return (
                      <div
                        key={lane.id}
                        onDragOver={(event) => {
                          if (!draggedTask) return;
                          if (!canDropInLane(draggedTask, lane.id)) return;
                          event.preventDefault();
                          event.dataTransfer.dropEffect = 'move';
                          setDragOverLane(lane.id);
                        }}
                        onDragLeave={() => {
                          if (dragOverLane === lane.id) setDragOverLane(null);
                        }}
                        onDrop={(event) => {
                          event.preventDefault();
                          setDragOverLane(null);
                          const droppedTaskId = event.dataTransfer.getData('text/plain');
                          if (!droppedTaskId) return;
                          const task = allTasks.find(t => t.id === droppedTaskId);
                          if (!task) return;
                          if (!canDropInLane(task, lane.id)) return;
                          handleLaneDrop(task, lane.id);
                        }}
                        className={cn(
                          "flex h-full w-72 min-w-[18rem] shrink-0 flex-col rounded-xl border border-border/70 bg-secondary/30 p-3",
                          isDragTarget && canDrop && "ring-2 ring-primary/40 bg-primary/5"
                        )}
                      >
                        <div className="flex items-center justify-between">
                          <div className="flex items-center gap-2">
                            <span className={cn("h-2 w-2 rounded-full", lane.dot)} />
                            <h3 className="text-sm font-semibold text-foreground">{lane.label}</h3>
                            <span className="rounded-full bg-secondary px-2 py-0.5 text-xs text-muted-foreground">
                              {laneTasks.length}
                            </span>
                          </div>
                        </div>
                        <p className="mt-1 text-xs text-muted-foreground">{lane.description}</p>
                        {isDragTarget && canDrop && (
                          <div className="mt-2 rounded-lg border border-dashed border-primary/40 bg-primary/10 px-2 py-1 text-xs text-primary">
                            {lane.dropHint}
                          </div>
                        )}
                        <div
                          className="mt-3 flex-1 space-y-3 overflow-y-auto pb-2 pr-1"
                          data-kanban-scroll
                        >
                          {laneTasks.length === 0 ? (
                            <div className="rounded-lg border border-dashed border-border/80 bg-background/60 px-3 py-4 text-center text-xs text-muted-foreground">
                              {lane.empty}
                            </div>
                          ) : (
                            laneTasks.map((task) => {
                              const taskLane = getKanbanStatus(task);
                              const isLocked = taskLane === 'leased' || taskLane === 'failed';
                              return (
                                <div
                                  key={task.id}
                                  draggable={!isLocked}
                                  onDragStart={(event) => {
                                    if (isLocked) return;
                                    event.dataTransfer.setData('text/plain', task.id);
                                    event.dataTransfer.effectAllowed = 'move';
                                    setDraggedTaskId(task.id);
                                  }}
                                  onDragEnd={() => {
                                    setDraggedTaskId(null);
                                    setDragOverLane(null);
                                  }}
                                  onClick={() => handleTaskSelect(task)}
                                  data-kanban-card
                                  className={cn(
                                    "cursor-pointer transition-all",
                                    selectedTask?.id === task.id && "ring-2 ring-primary ring-offset-2",
                                    isLocked && "cursor-not-allowed opacity-80"
                                  )}
                                >
                                  <TaskCard task={task} showDeleteButton={false} className="max-w-none" />
                                </div>
                              );
                            })
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
          ) : (
            // List View (or when filtering non-pending tasks)
            <div className="flex-1 overflow-y-auto p-6">
              {tasks.length === 0 ? (
                <div className="flex flex-col items-center justify-center h-full text-muted-foreground">
                  <Filter className="w-16 h-16 mb-4 opacity-30" />
                  <p className="text-xl font-semibold text-foreground">No tasks match filters</p>
                  <p className="text-sm mt-2">Try adjusting your filter settings</p>
                  <button 
                    onClick={() => setFilters({ status: [], type: [], confidenceRange: [0, 100] })}
                    className="mt-4 px-4 py-2 text-sm bg-secondary hover:bg-secondary/80 rounded-lg transition-colors"
                  >
                    Clear Filters
                  </button>
                </div>
              ) : (
              <div className="mx-auto grid w-full max-w-[1400px] grid-cols-[repeat(auto-fit,minmax(320px,1fr))] gap-4">
                <AnimatePresence mode="popLayout">
                  {tasks.map((task, index) => (
                    <motion.div
                      key={task.id}
                      layout
                      initial={{ opacity: 0, scale: 0.9 }}
                      animate={{ opacity: 1, scale: 1 }}
                      exit={{ opacity: 0, scale: 0.9 }}
                      transition={{ delay: index * 0.05 }}
                    >
                      <div 
                        onClick={(event) =>
                          handleListTaskSelect(task, {
                            shiftKey: event.shiftKey,
                            ctrlOrMetaKey: event.ctrlKey || event.metaKey,
                          })
                        }
                        className={cn(
                          "relative cursor-pointer transition-all hover:scale-[1.02]",
                          selectedTask?.id === task.id && "ring-2 ring-primary ring-offset-2",
                          selectedTaskIds.has(task.id) && "ring-2 ring-primary ring-offset-2"
                        )}
                      >
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            handleListTaskSelect(task, {
                              shiftKey: e.shiftKey,
                              ctrlOrMetaKey: e.ctrlKey || e.metaKey,
                            });
                          }}
                          className={cn(
                            "absolute -right-2 -top-2 z-10 inline-flex h-6 w-6 items-center justify-center rounded-full border text-xs shadow-sm",
                            selectedTaskIds.has(task.id)
                              ? "border-primary bg-primary text-primary-foreground"
                              : "border-border bg-card text-muted-foreground"
                          )}
                          aria-label={selectedTaskIds.has(task.id) ? 'Deselect task' : 'Select task'}
                        >
                          {selectedTaskIds.has(task.id) ? '✓' : ''}
                        </button>
                        <TaskCard task={task} showDeleteButton={false} className="max-w-none h-full" />
                      </div>
                    </motion.div>
                  ))}
                </AnimatePresence>
              </div>
              )}
            </div>
          )}

          {/* Global Action Bar (all modes) */}
          {!isValidationChatOpen && (
            <div className="bg-card border-t border-border px-6 py-4 flex-shrink-0">
              <div className="mb-2 text-center text-xs text-muted-foreground">
                {viewMode === 'swipe'
                  ? (currentTask ? `Active task: ${currentTask.summary}` : 'No active task')
                  : selectedTaskIds.size > 0
                  ? `${selectedTaskIds.size} selected`
                  : selectedTask
                  ? `Focused: ${selectedTask.summary}`
                  : tasks[0]
                  ? 'No selection, using first visible task'
                  : 'No tasks in current scope'}
              </div>
              <div className="flex justify-center gap-4 max-w-md mx-auto">
                <ActionButton 
                  icon={<X className="w-6 h-6" />} 
                  label="Reject" 
                  color="red"
                  onClick={handleRejectFromBar}
                  shortcut="← or X"
                  disabled={!canAct}
                />
                <ActionButton 
                  icon={<SkipForward className="w-6 h-6" />} 
                  label="Skip" 
                  color="gray"
                  onClick={handleSkipFromBar}
                  shortcut="↑"
                  disabled={!canAct}
                />
                <ActionButton 
                  icon={<MessageSquare className="w-6 h-6" />} 
                  label="Context" 
                  color="blue"
                  onClick={handleContextFromBar}
                  shortcut="C"
                  disabled={!canAct}
                />
                <ActionButton 
                  icon={<Check className="w-6 h-6" />} 
                  label="Approve" 
                  color="green"
                  onClick={handleApproveFromBar}
                  shortcut="→ or Space"
                  disabled={!canAct}
                />
              </div>
            </div>
          )}

          {/* Validation Chat Bar (replaces swipe actions after Context click) */}
          {isValidationChatOpen && (
            <TaskValidationChatBar
              viewMode={viewMode}
              currentTask={currentTask || null}
              selectedTask={selectedTask}
              visibleTasks={tasks}
              laneCounts={laneCounts}
              onApprove={async (taskId) => {
                await handleSwipe(taskId, 'right');
              }}
              onReject={async (taskId) => {
                await handleSwipe(taskId, 'left');
              }}
              onSkip={async (taskId) => {
                await handleSwipe(taskId, 'up');
              }}
              onContext={async (taskId) => {
                const contextTasks = actionTasks.filter((t) => t.id === taskId);
                openContextStudio(taskId, undefined, undefined, contextTasks);
              }}
              onAsk={async (seed, query, taskId) => {
                if (!taskId) {
                  addToast('Select a task first to start agent conversation', 'info');
                  return;
                }
                openContextStudio(taskId, seed, query, actionTasks);
              }}
              onError={(message) => addToast(message, 'error')}
            />
          )}
        </div>

        {/* Right Panel - Details */}
        <AnimatePresence>
          {isPanelOpen && (
            <motion.div
              initial={{ width: 0, opacity: 0 }}
              animate={{ width: 400, opacity: 1 }}
              exit={{ width: 0, opacity: 0 }}
              transition={{ type: 'spring', stiffness: 300, damping: 30 }}
              className="overflow-hidden flex-shrink-0"
            >
              <TaskDetailPanel
                task={selectedTask || currentTask || null}
                onClose={() => setIsPanelOpen(false)}
                onStatusChange={handleStatusChange}
                onRequestContext={(task) => {
                  setSelectedTask(task);
                  setIsValidationChatOpen(true);
                }}
                onDelete={handleDeleteTask}
                onCancelContextRequest={async (taskId) => {
                  // Move task back to leased status when context request is cancelled
                  const task = allTasks.find(t => t.id === taskId);
                  if (task) {
                    const updatedTags = (task.tags || []).filter(tag => tag !== 'needs_context');
                    try {
                      await apiClient.put(`/api/v1/tasks/${taskId}`, { 
                        status: 'leased',
                        tags: updatedTags
                      });
                      // Update local state
                      setAllTasks(prev => prev.map(t => 
                        t.id === taskId ? { ...t, status: 'leased' as const, tags: updatedTags } : t
                      ));
                      setTasks(prev => prev.map(t => 
                        t.id === taskId ? { ...t, status: 'leased' as const, tags: updatedTags } : t
                      ));
                      if (selectedTask?.id === taskId) {
                        setSelectedTask(prev => prev ? { ...prev, status: 'leased' as const, tags: updatedTags } : null);
                      }
                      addToast('Context request cancelled, task returned to agent', 'info', 3000);
                    } catch (error) {
                      console.error('Failed to update task status:', error);
                      addToast('Failed to update task status', 'error');
                    }
                  }
                }}
              />
            </motion.div>
          )}
        </AnimatePresence>
      </div>

      {/* Bottom Stats Bar */}
      <div className="bg-secondary/50 px-6 py-2 text-center text-sm text-muted-foreground border-t border-border flex-shrink-0">
        <span className="text-green-600 font-medium">{laneCounts.approved}</span> approved today · 
        <span className="text-red-600 font-medium ml-1">{laneCounts.rejected}</span> rejected · 
        <span className="text-muted-foreground ml-1">Keyboard: ← → ↑ ↓ Space X C D(etails) Esc(exit chat)</span>
      </div>

      {/* Session Replay Modal */}
      <AnimatePresence>
        {showReplay && (
          <SessionReplayViewer
            session={MOCK_SESSION}
            onClose={() => setShowReplay(false)}
          />
        )}
      </AnimatePresence>

      {/* Worker Status Popover */}
      <WorkerStatusPopover
        isOpen={showLivePopover}
        onClose={() => setShowLivePopover(false)}
      />


    </div>
  );
}

function ActionButton({ 
  icon, 
  label, 
  color, 
  onClick,
  shortcut,
  disabled = false,
}: { 
  icon: React.ReactNode; 
  label: string; 
  color: 'red' | 'green' | 'blue' | 'gray';
  onClick: () => void | Promise<void>;
  shortcut: string;
  disabled?: boolean;
}) {
  const colors = {
    red: 'bg-red-100 text-red-600 hover:bg-red-200 border-red-200',
    green: 'bg-green-100 text-green-600 hover:bg-green-200 border-green-200',
    blue: 'bg-blue-100 text-blue-600 hover:bg-blue-200 border-blue-200',
    gray: 'bg-gray-100 text-gray-600 hover:bg-gray-200 border-gray-200',
  };

  return (
    <button 
      onClick={onClick}
      disabled={disabled}
      className={`flex flex-col items-center justify-center gap-1 w-16 h-16 p-2 rounded-xl border transition-all ${disabled ? 'opacity-40 cursor-not-allowed' : 'hover:scale-105'} ${colors[color]}`}
      title={`${label} (${shortcut})`}
    >
      {icon}
      <span className="text-xs font-medium">{label}</span>
    </button>
  );
}
