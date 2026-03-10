import React, { useEffect, useState, useCallback, useRef } from 'react';
import { SwipeArea } from '@/components/tasks/SwipeArea';
import { Task } from '@/components/tasks/TaskCard';
import apiClient from '@/lib/api/client';
import { useAuth } from '@/lib/auth/auth-context';
import { useBusiness } from '@/lib/business-context';
import { useBusinessAiAccess } from '@/lib/hooks/useBusinessAiAccess';
import { publicAssetPath } from '@/lib/public-assets';
import { Check, X, MessageSquare, SkipForward, Filter } from 'lucide-react';

const VISIBILITY_RESUME_REFRESH_MS = 60_000;

export function TaskFeed() {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [loading, setLoading] = useState(true);
  const lastVisibleFetchAtRef = useRef(0);
  const { session } = useAuth();
  const { activeProfile } = useBusiness();
  const { getFeature } = useBusinessAiAccess({ businessProfileId: activeProfile?.id ?? null });
  const quickValidationFeature = getFeature('quick_validation');
  const quickValidationEnabled = Boolean(quickValidationFeature?.accessible);



  // Keyboard shortcuts
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (tasks.length === 0) return;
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
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [tasks]);

  const fetchTasks = useCallback(async () => {
    try {
      const url = activeProfile
        ? `/api/v1/tasks/?business_profile_id=${activeProfile.id}`
        : '/api/v1/tasks/';
      const response = await apiClient.get(url);
      const mappedTasks = response.data.map((t: any) => ({
        id: t.id,
        type: t.task_type,
        summary: t.summary,
        amount: t.extracted_data?.amount,
        currency: t.extracted_data?.currency,
        confidence: t.confidence_score,
        status: t.status,
        createdAt: t.created_at,
        extractedData: t.extracted_data,
        sourceStatus: t.source_status || 'active',
        sourceTaskId: t.source_task_id,
        tags: t.tags || [],
      })).sort((a: any, b: any) => (b.confidence ?? 0) - (a.confidence ?? 0)); // Sort high to low confidence

      // Filter out internal bank_transaction tasks - humans only see reconciliation tasks
      // bank_transaction tasks are processed by the Research Worker and graduate to reconciliation
      const pendingTasks = mappedTasks.filter((t: Task) =>
        t.status === 'pending' && t.type !== 'bank_transaction'
      );
      setTasks(pendingTasks);
    } catch (error) {
      console.error("Failed to fetch tasks:", error);
    } finally {
      setLoading(false);
    }
  }, [activeProfile]);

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
        const now = Date.now();
        if (now - lastVisibleFetchAtRef.current > VISIBILITY_RESUME_REFRESH_MS) {
          lastVisibleFetchAtRef.current = now;
          fetchTasks();
        }
        startPolling();
      } else {
        stopPolling();
      }
    };

    if (lastVisibleFetchAtRef.current === 0) {
      lastVisibleFetchAtRef.current = Date.now();
    }
    handleVisibility();
    document.addEventListener('visibilitychange', handleVisibility);
    return () => {
      stopPolling();
      document.removeEventListener('visibilitychange', handleVisibility);
    };
  }, [session, activeProfile?.id, fetchTasks]);

  const handleSwipe = useCallback(async (taskId: string, direction: "left" | "right" | "up" | "down") => {
    console.log(`Swiped ${direction} on task ${taskId}`);

    const task = tasks.find(t => t.id === taskId);
    if (!task) return;

    // Optimistic UI update
    setTasks(prev => prev.filter(t => t.id !== taskId));

    try {
      if (direction === "right") {
        await apiClient.put(`/api/v1/tasks/${taskId}`, { status: "approved", verified_at: new Date().toISOString() });
      } else if (direction === "left") {
        await apiClient.put(`/api/v1/tasks/${taskId}`, { status: "rejected", verified_at: new Date().toISOString() });
      } else if (direction === "down") {
        await apiClient.put(`/api/v1/tasks/${taskId}`, { status: "needs_context" });
      }
      // "up" (skip) just moves to end of queue locally
      if (direction === "up") {
        setTasks(prev => [...prev, task]);
      }
    } catch (error) {
      console.error("Failed to update task:", error);
      setTasks(prev => [task, ...prev]);
    }
  }, [tasks]);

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

  if (tasks.length === 0) {
    return (
      <div className="flex flex-col h-screen bg-background">
        <Header pendingCount={0} />
        <div className="flex-1 flex flex-col items-center justify-center text-muted-foreground">
          <div className="w-24 h-24 rounded-full bg-green-100 flex items-center justify-center mb-6">
            <Check className="w-12 h-12 text-green-600" />
          </div>
          <p className="text-2xl font-semibold text-foreground">All caught up!</p>
          <p className="text-sm mt-2">No pending tasks to verify.</p>
          <button
            onClick={fetchTasks}
            className="mt-6 px-6 py-2 bg-primary text-primary-foreground rounded-lg hover:opacity-90 transition-opacity"
          >
            Refresh Tasks
          </button>
        </div>
        <BottomStats />
      </div>
    );
  }

  const currentTask = tasks[0];

  return (
    <div className="flex flex-col h-screen bg-background">
      <Header pendingCount={tasks.length} />

      <div className="flex-1 flex items-center justify-center relative px-4 py-6">
        {/* Stack effect - background cards */}
        {tasks.length > 2 && (
          <div className="absolute w-full max-w-md bg-card rounded-xl shadow-sm border border-border h-[420px] scale-90 translate-y-8 opacity-40" />
        )}
        {tasks.length > 1 && (
          <div className="absolute w-full max-w-md bg-card rounded-xl shadow-md border border-border h-[420px] scale-95 translate-y-4 opacity-70" />
        )}

        <SwipeArea
          key={currentTask.id}
          task={currentTask}
          onSwipe={(dir) => handleSwipe(currentTask.id, dir)}
          allowHorizontalSwipe={quickValidationEnabled}
        />
      </div>

      {/* Bottom Action Bar */}
      <div className="bg-card border-t border-border px-6 py-4">
        <div className="flex justify-center gap-4 max-w-md mx-auto">
          <ActionButton
            icon={<X className="w-6 h-6" />}
            label="Reject"
            color="red"
            onClick={() => handleSwipe(currentTask.id, 'left')}
            shortcut="← or X"
          />
          <ActionButton
            icon={<SkipForward className="w-6 h-6" />}
            label="Skip"
            color="gray"
            onClick={() => handleSwipe(currentTask.id, 'up')}
            shortcut="↑"
          />
          <ActionButton
            icon={<MessageSquare className="w-6 h-6" />}
            label="Context"
            color="blue"
            onClick={() => handleSwipe(currentTask.id, 'down')}
            shortcut="↓ or C"
          />
          <ActionButton
            icon={<Check className="w-6 h-6" />}
            label="Approve"
            color="green"
            onClick={() => handleSwipe(currentTask.id, 'right')}
            shortcut="→ or Space"
          />
        </div>
      </div>

      <BottomStats />
    </div>
  );
}

function Header({ pendingCount }: { pendingCount: number }) {
  return (
    <header className="bg-card border-b border-border px-6 py-4">
      <div className="flex justify-between items-center max-w-4xl mx-auto">
        <div className="flex items-center gap-3">
          <img
            src={publicAssetPath('icon-48.png')}
            alt="Stimulir"
            className="w-10 h-10"
          />
          <h1 className="text-xl font-bold text-foreground">Stimulir Console</h1>
        </div>

        <div className="flex items-center gap-4">
          <div className="flex items-center gap-2 text-sm">
            <span className="px-3 py-1 bg-yellow-100 text-yellow-800 rounded-full font-medium">
              {pendingCount} pending
            </span>
          </div>
          <button className="p-2 hover:bg-secondary rounded-lg transition-colors">
            <Filter className="w-5 h-5 text-muted-foreground" />
          </button>
        </div>
      </div>
    </header>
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

function BottomStats() {
  const [hintPhase, setHintPhase] = useState<'show' | 'fade' | 'hidden'>('show');

  useEffect(() => {
    const fadeT = window.setTimeout(() => setHintPhase('fade'), 2200);
    const hideT = window.setTimeout(() => setHintPhase('hidden'), 3200);
    return () => {
      window.clearTimeout(fadeT);
      window.clearTimeout(hideT);
    };
  }, []);

  if (hintPhase === 'hidden') return null;

  return (
    <div className="bg-secondary/50 px-6 py-2 text-center text-sm text-muted-foreground border-t border-border">
      <span
        className={
          'select-none pointer-events-none transition-opacity duration-500' + (hintPhase === 'fade' ? ' opacity-0' : '')
        }
      >
        Keyboard: ← → ↑ ↓ Space X C
      </span>
    </div>
  );
}
