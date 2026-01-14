import React, { useEffect, useState, useCallback } from 'react';
import { SwipeArea } from '@/components/tasks/SwipeArea';
import { Task, TaskCard } from '@/components/tasks/TaskCard';
import { TaskDetailPanel } from '@/components/tasks/TaskDetailPanel';
import { TaskFilters, TaskFiltersState } from '@/components/tasks/TaskFilters';
import { SessionReplayViewer, BrowserSession } from '@/components/replay/SessionReplayViewer';
import { ContextRequestModal } from '@/components/context/ContextRequestModal';
import { LiveButton, WorkerStatusPopover } from '@/components/tasks/WorkerStatusPanel';
import { UserProfile } from '@/components/auth/UserProfile';
import { NotificationBell } from '@/components/notifications/NotificationBell';
import { BusinessSwitcher } from '@/components/profile/BusinessSwitcher';
import { useToast } from '@/components/ui/toaster';
import apiClient from '@/lib/api/client';
import { useAuth } from '@/lib/auth/auth-context';
import { useBusiness } from '@/lib/business-context';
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
  Filter
} from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { Link } from 'react-router-dom';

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

type ViewMode = 'swipe' | 'list';

const mapTask = (task: any): Task => ({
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
  tags: task.tags || [],
});

export function DesktopSplitView() {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [allTasks, setAllTasks] = useState<Task[]>([]);
  const [loading, setLoading] = useState(true);
  const [stats, setStats] = useState({ approved: 0, rejected: 0, needsContext: 0 });
  const [selectedTask, setSelectedTask] = useState<Task | null>(null);
  const [isPanelOpen, setIsPanelOpen] = useState(false);
  const [isFiltersOpen, setIsFiltersOpen] = useState(false);
  const [showReplay, setShowReplay] = useState(false);
  const [showContextModal, setShowContextModal] = useState(false);
  const [contextRequestTask, setContextRequestTask] = useState<Task | null>(null);
  const [viewMode, setViewMode] = useState<ViewMode>('swipe');
  const [showLivePopover, setShowLivePopover] = useState(false);
  const [focusedTaskId, setFocusedTaskId] = useState<string | null>(null);
  const [filters, setFilters] = useState<TaskFiltersState>({
    status: [],
    type: [],
    confidenceRange: [0, 100],
  });
  const [isResettingTask, setIsResettingTask] = useState(false);
  const [isRefreshing, setIsRefreshing] = useState(false);

  const { session } = useAuth();
  const { activeProfile } = useBusiness();
  const { addToast } = useToast();

  useEffect(() => {
    fetchTasks();

    // Poll every 30 seconds to pick up researched tasks
    const interval = setInterval(fetchTasks, 30000);
    return () => clearInterval(interval);
  }, [session, activeProfile]);

  // Apply filters
  useEffect(() => {
    let filtered = [...allTasks];
    
    // If no status filter is set, default to showing only pending tasks (for swipe mode)
    if (filters.status.length > 0) {
      filtered = filtered.filter(t => filters.status.includes(t.status));
    } else {
      // Default: only show pending tasks when no filter is active
      filtered = filtered.filter(t => t.status === 'pending');
    }
    
    if (filters.type.length > 0) {
      filtered = filtered.filter(t => filters.type.includes(t.type));
    }
    
    filtered = filtered.filter(t => 
      t.confidence >= filters.confidenceRange[0] && 
      t.confidence <= filters.confidenceRange[1]
    );
    
    setTasks(filtered);
  }, [filters, allTasks]);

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
        case 'c':
        case 'C':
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
  }, [tasks, viewMode]);

  const fetchTasks = async (isManualRefresh = false) => {
    if (isManualRefresh) setIsRefreshing(true);
    try {
      const url = activeProfile
        ? `/api/v1/tasks/?business_profile_id=${activeProfile.id}`
        : '/api/v1/tasks/';
      const response = await apiClient.get(url);
      const mappedTasks = response.data
        .map(mapTask)
        .sort((a: Task, b: Task) => b.confidence - a.confidence); // Sort high to low confidence
      setAllTasks(mappedTasks);
      const pendingTasks = mappedTasks.filter((t: Task) => t.status === 'pending');
      setTasks(pendingTasks);

      // Update stats from database
      setStats({
        approved: mappedTasks.filter((t: Task) => t.status === 'approved').length,
        rejected: mappedTasks.filter((t: Task) => t.status === 'rejected').length,
        needsContext: mappedTasks.filter((t: Task) => t.status === 'needs_context').length,
      });
    } catch (error) {
      console.error("Failed to fetch tasks:", error);
      addToast("Failed to fetch tasks", "error");
    } finally {
      setLoading(false);
      setIsRefreshing(false);
    }
  };

  const focusTaskInFeed = useCallback((task: Task) => {
    if (task.status === 'pending') {
      setFocusedTaskId(task.id);
      setFilters({ status: ['pending'], type: [], confidenceRange: [0, 100] });
      return;
    }
    setFocusedTaskId(null);
    setFilters({ status: [task.status], type: [], confidenceRange: [0, 100] });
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
        return next.sort((a, b) => b.confidence - a.confidence);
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

    // For "down" (Context), open the context request modal instead of directly setting status
    if (direction === "down") {
      setContextRequestTask(task);
      setShowContextModal(true);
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
      
      // Revert stats
      if (direction === "right") {
        setStats(prev => ({ ...prev, approved: Math.max(0, prev.approved - 1) }));
      } else if (direction === "left") {
        setStats(prev => ({ ...prev, rejected: Math.max(0, prev.rejected - 1) }));
      }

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

    // Show toast with undo option and update stats
    if (direction === "right") {
      addToast(`Approved: ${task.summary.slice(0, 40)}...`, "approve", 5000, handleUndo);
      setStats(prev => ({ ...prev, approved: prev.approved + 1 }));
    } else if (direction === "left") {
      addToast(`Rejected: ${task.summary.slice(0, 40)}...`, "reject", 5000, handleUndo);
      setStats(prev => ({ ...prev, rejected: prev.rejected + 1 }));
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
      if (direction === "right") setStats(prev => ({ ...prev, approved: prev.approved - 1 }));
      if (direction === "left") setStats(prev => ({ ...prev, rejected: prev.rejected - 1 }));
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

    // Update stats
    const updateStats = (oldStat: string, newStat: string) => {
      setStats(prev => {
        const updated = { ...prev };
        if (oldStat === 'approved') updated.approved = Math.max(0, updated.approved - 1);
        if (oldStat === 'rejected') updated.rejected = Math.max(0, updated.rejected - 1);
        if (oldStat === 'needs_context') updated.needsContext = Math.max(0, updated.needsContext - 1);
        if (newStat === 'approved') updated.approved += 1;
        if (newStat === 'rejected') updated.rejected += 1;
        if (newStat === 'needs_context') updated.needsContext += 1;
        return updated;
      });
    };
    updateStats(oldStatus, newStatus);

    // Show toast
    const statusLabels: Record<string, string> = {
      approved: 'Approved',
      rejected: 'Rejected',
      pending: 'Re-queued',
      needs_context: 'Marked for context'
    };
    addToast(`${statusLabels[newStatus]}: ${task.summary.slice(0, 40)}...`, 
      newStatus === 'approved' ? 'approve' : 
      newStatus === 'rejected' ? 'reject' : 
      newStatus === 'needs_context' ? 'context' : 'info', 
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
      updateStats(newStatus, oldStatus);
    }
  }, [allTasks, selectedTask, addToast]);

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

    // Update stats
    if (task.status === 'approved') setStats(prev => ({ ...prev, approved: Math.max(0, prev.approved - 1) }));
    if (task.status === 'rejected') setStats(prev => ({ ...prev, rejected: Math.max(0, prev.rejected - 1) }));
    if (task.status === 'needs_context') setStats(prev => ({ ...prev, needsContext: Math.max(0, prev.needsContext - 1) }));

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
      if (task.status === 'approved') setStats(prev => ({ ...prev, approved: prev.approved + 1 }));
      if (task.status === 'rejected') setStats(prev => ({ ...prev, rejected: prev.rejected + 1 }));
      if (task.status === 'needs_context') setStats(prev => ({ ...prev, needsContext: prev.needsContext + 1 }));
    }
  }, [allTasks, selectedTask, addToast]);

  // Handle reset for research (re-queue task with low confidence to trigger re-research)
  const handleResetForResearch = useCallback(async (taskId: string, resetAttempts: boolean = false) => {
    const task = allTasks.find(t => t.id === taskId);
    if (!task || !session?.access_token) return;

    setIsResettingTask(true);

    try {
      const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';
      const response = await fetch(
        `${API_URL}/api/v1/worker/reset-task/${taskId}`,
        {
          method: 'POST',
          headers: {
            'Authorization': `Bearer ${session.access_token}`,
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({
            reset_attempts: resetAttempts,
            reset_confidence: true, // Always reset confidence to trigger re-research
          }),
        }
      );

      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to reset task');
      }

      // Update local state - task goes back to pending with low confidence
      const updatedTask = { ...task, status: 'pending' as const, confidence: 30 };
      setAllTasks(prev => prev.map(t => t.id === taskId ? updatedTask : t));

      // If filters include pending, add to displayed tasks
      if (filters.status.length === 0 || filters.status.includes('pending')) {
        setTasks(prev => {
          // Remove if exists, then add back
          const withoutCurrent = prev.filter(t => t.id !== taskId);
          return [...withoutCurrent, updatedTask];
        });
      }

      // Update selected task if it's the one being reset
      if (selectedTask?.id === taskId) {
        setSelectedTask(updatedTask);
      }

      addToast(
        `Re-queued for research: ${task.summary.slice(0, 40)}...`,
        "info",
        3000
      );

      // Refresh tasks to get updated data
      fetchTasks();

    } catch (err) {
      console.error('Failed to reset task for research:', err);
      addToast(err instanceof Error ? err.message : 'Failed to reset task', "error");
    } finally {
      setIsResettingTask(false);
    }
  }, [allTasks, selectedTask, session, filters.status, addToast]);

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
  
  // Auto-switch to list view if filtering non-pending tasks
  const isFilteringNonPending = filters.status.length > 0 && !filters.status.includes('pending');

  if (!activeProfile && !loading) {
    return (
      <div className="h-screen flex flex-col bg-background">
        <header className="bg-card border-b border-border px-6 py-4 flex-shrink-0">
          <div className="flex justify-between items-center">
            <div className="flex items-center gap-3">
              <img src="/icon-48.png" alt="Stimulir" className="w-10 h-10" />
              <h1 className="text-xl font-bold text-foreground whitespace-nowrap">Stimulir Console</h1>
            </div>
            <div className="flex items-center gap-2">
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
      <header className="bg-card border-b border-border px-4 lg:px-6 py-3 lg:py-4 flex-shrink-0">
        <div className="flex justify-between items-center gap-2">
          <div className="flex items-center gap-2 lg:gap-3 flex-shrink-0">
            <img
              src="/icon-48.png"
              alt="Stimulir"
              className="w-8 h-8 lg:w-10 lg:h-10"
            />
            <h1 className="text-lg lg:text-xl font-bold text-foreground whitespace-nowrap">Stimulir Console</h1>
          </div>

          <div className="flex items-center gap-2 lg:gap-3 min-w-0">
            <BusinessSwitcher />

            <div className="h-6 w-px bg-border hidden lg:block" />

            {/* View Mode Toggle */}
            <div className="flex items-center bg-secondary rounded-lg p-1">
              <button
                onClick={() => setViewMode('swipe')}
                className={cn(
                  "flex items-center gap-1 lg:gap-2 px-2 lg:px-3 py-1.5 rounded-md text-sm font-medium transition-all",
                  viewMode === 'swipe' ? "bg-card shadow-sm text-foreground" : "text-muted-foreground hover:text-foreground"
                )}
                title="Swipe view"
              >
                <Layers className="w-4 h-4" />
                <span className="hidden xl:inline">Swipe</span>
              </button>
              <button
                onClick={() => setViewMode('list')}
                className={cn(
                  "flex items-center gap-1 lg:gap-2 px-2 lg:px-3 py-1.5 rounded-md text-sm font-medium transition-all",
                  viewMode === 'list' ? "bg-card shadow-sm text-foreground" : "text-muted-foreground hover:text-foreground"
                )}
                title="List view"
              >
                <LayoutGrid className="w-4 h-4" />
                <span className="hidden xl:inline">List</span>
              </button>
            </div>

            {/* Live Button */}
            <LiveButton
              onClick={() => setShowLivePopover(!showLivePopover)}
              isActive={showLivePopover}
            />

            <div className="h-6 w-px bg-border hidden lg:block" />

            <div className="hidden lg:flex items-center gap-2 text-sm">
              <button
                onClick={() => setQuickFilter('pending')}
                className={cn(
                  "px-2 xl:px-3 py-1 rounded-full font-medium transition-all",
                  filters.status.includes('pending')
                    ? "bg-yellow-500 text-white ring-2 ring-yellow-300"
                    : "bg-yellow-100 text-yellow-800 hover:bg-yellow-200"
                )}
              >
                {allTasks.filter(t => t.status === 'pending').length} <span className="hidden xl:inline">pending</span>
              </button>
              <button
                onClick={() => setQuickFilter('approved')}
                className={cn(
                  "px-2 xl:px-3 py-1 rounded-full font-medium transition-all",
                  filters.status.includes('approved')
                    ? "bg-green-500 text-white ring-2 ring-green-300"
                    : "bg-green-100 text-green-800 hover:bg-green-200"
                )}
              >
                {stats.approved} <span className="hidden xl:inline">approved</span>
              </button>
              <button
                onClick={() => setQuickFilter('rejected')}
                className={cn(
                  "px-2 xl:px-3 py-1 rounded-full font-medium transition-all",
                  filters.status.includes('rejected')
                    ? "bg-red-500 text-white ring-2 ring-red-300"
                    : "bg-red-100 text-red-800 hover:bg-red-200"
                )}
              >
                {stats.rejected} <span className="hidden xl:inline">rejected</span>
              </button>
              {stats.needsContext > 0 && (
                <button
                  onClick={() => setQuickFilter('needs_context')}
                  className={cn(
                    "px-2 xl:px-3 py-1 rounded-full font-medium transition-all",
                    filters.status.includes('needs_context')
                      ? "bg-blue-500 text-white ring-2 ring-blue-300"
                      : "bg-blue-100 text-blue-800 hover:bg-blue-200"
                  )}
                >
                  {stats.needsContext} <span className="hidden xl:inline">needs context</span>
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
              className="p-2 hover:bg-secondary rounded-lg transition-colors disabled:opacity-50"
              title="Refresh tasks"
            >
              <RefreshCw className={cn("w-5 h-5 text-muted-foreground", isRefreshing && "animate-spin")} />
            </button>

            <button
              onClick={() => setIsPanelOpen(!isPanelOpen)}
              className={cn(
                "p-2 rounded-lg transition-colors hidden lg:block",
                isPanelOpen ? "bg-primary text-primary-foreground" : "hover:bg-secondary"
              )}
              title="Toggle detail panel"
            >
              {isPanelOpen ? (
                <PanelRightClose className="w-5 h-5" />
              ) : (
                <PanelRightOpen className="w-5 h-5 text-muted-foreground" />
              )}
            </button>

            <div className="h-6 w-px bg-border hidden lg:block" />

            <NotificationBell onOpenTask={openTaskFromNotification} />

            <UserProfile />
          </div>
        </div>
      </header>

      {/* Main Content */}
      <div className="flex-1 flex overflow-hidden">
        {/* Left Panel - Task Feed */}
        <div className={cn(
          "flex-1 flex flex-col transition-all duration-300",
          isPanelOpen ? "mr-0" : "mr-0"
        )}>
          {viewMode === 'swipe' && !isFilteringNonPending ? (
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
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4 max-w-6xl mx-auto">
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
                        onClick={() => handleTaskSelect(task)}
                        className={cn(
                          "cursor-pointer transition-all hover:scale-[1.02]",
                          selectedTask?.id === task.id && "ring-2 ring-primary ring-offset-2"
                        )}
                      >
                        <TaskCard task={task} showDeleteButton={false} />
                        
                        {/* Quick action buttons */}
                        {task.status === 'pending' && (
                          <div className="flex justify-center gap-2 mt-2">
                            <button
                              onClick={(e) => { e.stopPropagation(); handleSwipe(task.id, 'left'); }}
                              className="p-2 bg-red-100 hover:bg-red-200 text-red-600 rounded-lg transition-colors"
                              title="Reject"
                            >
                              <X className="w-4 h-4" />
                            </button>
                            <button
                              onClick={(e) => { e.stopPropagation(); handleSwipe(task.id, 'down'); }}
                              className="p-2 bg-blue-100 hover:bg-blue-200 text-blue-600 rounded-lg transition-colors"
                              title="Request Context"
                            >
                              <MessageSquare className="w-4 h-4" />
                            </button>
                            <button
                              onClick={(e) => { e.stopPropagation(); handleSwipe(task.id, 'right'); }}
                              className="p-2 bg-green-100 hover:bg-green-200 text-green-600 rounded-lg transition-colors"
                              title="Approve"
                            >
                              <Check className="w-4 h-4" />
                            </button>
                          </div>
                        )}
                      </div>
                    </motion.div>
                  ))}
                </AnimatePresence>
              </div>
              )}
            </div>
          )}

          {/* Bottom Action Bar (Swipe mode only) */}
          {viewMode === 'swipe' && orderedPendingTasks.length > 0 && (
            <div className="bg-card border-t border-border px-6 py-4 flex-shrink-0">
              <div className="flex justify-center gap-4 max-w-md mx-auto">
                <ActionButton 
                  icon={<X className="w-6 h-6" />} 
                  label="Reject" 
                  color="red"
                  onClick={() => currentTask && handleSwipe(currentTask.id, 'left')}
                  shortcut="← or X"
                />
                <ActionButton 
                  icon={<SkipForward className="w-6 h-6" />} 
                  label="Skip" 
                  color="gray"
                  onClick={() => currentTask && handleSwipe(currentTask.id, 'up')}
                  shortcut="↑"
                />
                <ActionButton 
                  icon={<MessageSquare className="w-6 h-6" />} 
                  label="Context" 
                  color="blue"
                  onClick={() => currentTask && handleSwipe(currentTask.id, 'down')}
                  shortcut="↓ or C"
                />
                <ActionButton 
                  icon={<Check className="w-6 h-6" />} 
                  label="Approve" 
                  color="green"
                  onClick={() => currentTask && handleSwipe(currentTask.id, 'right')}
                  shortcut="→ or Space"
                />
              </div>
            </div>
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
                  setContextRequestTask(task);
                  setShowContextModal(true);
                }}
                onDelete={handleDeleteTask}
                onResetForResearch={handleResetForResearch}
                isResetting={isResettingTask}
              />
            </motion.div>
          )}
        </AnimatePresence>
      </div>

      {/* Bottom Stats Bar */}
      <div className="bg-secondary/50 px-6 py-2 text-center text-sm text-muted-foreground border-t border-border flex-shrink-0">
        <span className="text-green-600 font-medium">{stats.approved}</span> approved today · 
        <span className="text-red-600 font-medium ml-1">{stats.rejected}</span> rejected · 
        <span className="text-muted-foreground ml-1">Keyboard: ← → ↑ ↓ Space X C D(etails)</span>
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

      {/* Context Request Modal */}
      {contextRequestTask && (
        <ContextRequestModal
          isOpen={showContextModal}
          onClose={() => {
            setShowContextModal(false);
            setContextRequestTask(null);
          }}
          task={contextRequestTask}
          onRequestCreated={() => {
            const taskId = contextRequestTask.id;
            const taskSummary = contextRequestTask.summary;
            
            // Remove task from pending swipe view
            setTasks(prev => prev.filter(t => t.id !== taskId));
            
            // Update task status locally (backend already updates via context endpoint)
            setAllTasks(prev => prev.map(t => 
              t.id === taskId ? { ...t, status: 'needs_context' as const } : t
            ));
            
            // Update stats
            setStats(prev => ({ ...prev, needsContext: prev.needsContext + 1 }));
            
            // Show toast
            addToast(`Context requested: ${taskSummary.slice(0, 40)}...`, "context", 3000);
            
            // Close modal
            setShowContextModal(false);
            setContextRequestTask(null);
          }}
        />
      )}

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
  shortcut 
}: { 
  icon: React.ReactNode; 
  label: string; 
  color: 'red' | 'green' | 'blue' | 'gray';
  onClick: () => void;
  shortcut: string;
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
      className={`flex flex-col items-center gap-1 p-3 rounded-xl border transition-all hover:scale-105 ${colors[color]}`}
      title={`${label} (${shortcut})`}
    >
      {icon}
      <span className="text-xs font-medium">{label}</span>
    </button>
  );
}
