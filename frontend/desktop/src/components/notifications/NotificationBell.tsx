import React, { useState, useEffect, useRef, useMemo } from 'react';
import { Bell, Check, X, MessageSquare, AlertCircle, CheckCircle, RefreshCw, Zap, Link2, Loader2, Cpu } from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { useLocation, useNavigate } from 'react-router-dom';
import { cn } from '@/lib/utils';
import { useBusiness } from '@/lib/business-context';
import apiClient from '@/lib/api/client';
import {
  clearNotificationsViaCapability,
  deleteNotificationViaCapability,
  getUnreadNotificationCountViaCapability,
  listNotificationsViaCapability,
  markAllNotificationsReadViaCapability,
  markNotificationReadViaCapability,
  openNotificationViaCapability,
} from '@/lib/api/notifications';
import { formatPeerAdmissionNotificationMessage, getPeerAdmissionNotificationPayload } from '@/lib/notifications/peer-admission';
import { AgentInputForm } from '../context/AgentInputForm';
import { useAppDialog } from '@/components/ui/app-dialog';
import { readOverlayState, writeOverlayState } from '@/lib/ui/popover-continuity';

const VISIBILITY_RESUME_REFRESH_MS = 60_000;

// Simple relative time formatter (avoids date-fns dependency)
function formatRelativeTime(dateString: string): string {
  const date = new Date(dateString);
  const now = new Date();
  const diffMs = now.getTime() - date.getTime();
  const diffSecs = Math.floor(diffMs / 1000);
  const diffMins = Math.floor(diffSecs / 60);
  const diffHours = Math.floor(diffMins / 60);
  const diffDays = Math.floor(diffHours / 24);

  if (diffSecs < 60) return 'just now';
  if (diffMins < 60) return `${diffMins}m ago`;
  if (diffHours < 24) return `${diffHours}h ago`;
  if (diffDays < 7) return `${diffDays}d ago`;
  return date.toLocaleDateString();
}

interface Notification {
  id: string;
  type: string;
  title: string;
  message?: string;
  priority: string;
  task_id?: string;
  context_request_id?: string;
  business_profile_id?: string;
  data: Record<string, any>;
  is_read: boolean;
  created_at: string;
}

const NOTIFICATION_ICONS: Record<string, React.ReactNode> = {
  task_needs_review: <RefreshCw className="w-4 h-4 text-blue-600" />,
  task_high_value: <Zap className="w-4 h-4 text-purple-600" />,
  context_requested: <MessageSquare className="w-4 h-4 text-amber-600" />,
  context_provided: <CheckCircle className="w-4 h-4 text-green-600" />,
  agent_needs_input: <AlertCircle className="w-4 h-4 text-orange-600" />,
  task_approved: <Check className="w-4 h-4 text-green-600" />,
  task_rejected: <X className="w-4 h-4 text-red-600" />,
  research_completed: <CheckCircle className="w-4 h-4 text-blue-600" />,
  research_failed: <AlertCircle className="w-4 h-4 text-red-600" />,
  integration_connected: <Link2 className="w-4 h-4 text-green-600" />,
  integration_disconnected: <Link2 className="w-4 h-4 text-red-600" />,
  peer_admission_requested: <Cpu className="w-4 h-4 text-amber-700" />,
};

const NOTIFICATION_COLORS: Record<string, string> = {
  task_needs_review: 'bg-blue-50 border-blue-200',
  task_high_value: 'bg-purple-50 border-purple-200',
  context_requested: 'bg-amber-50 border-amber-200',
  context_provided: 'bg-green-50 border-green-200',
  agent_needs_input: 'bg-orange-50 border-orange-200',
  task_approved: 'bg-green-50 border-green-200',
  task_rejected: 'bg-red-50 border-red-200',
  research_completed: 'bg-blue-50 border-blue-200',
  research_failed: 'bg-red-50 border-red-200',
  integration_connected: 'bg-green-50 border-green-200',
  integration_disconnected: 'bg-red-50 border-red-200',
  peer_admission_requested: 'bg-amber-50 border-amber-200',
};

const PRIORITY_COLORS: Record<string, string> = {
  urgent: 'ring-2 ring-red-500',
  high: 'ring-2 ring-orange-400',
  normal: '',
  low: 'opacity-90',
};

// Context request interface for Agent GUI Protocol
interface ContextRequest {
  id: string;
  task_id: string;
  request_type: string;
  message: string;
  status: string;
  created_at: string;
  input_schema?: Record<string, any>;
  requested_by_agent?: boolean;
  agent_context?: Record<string, any>;
}

interface NotificationBellProps {
  onOpenTask?: (taskId: string) => void;
}

export function NotificationBell({ onOpenTask }: NotificationBellProps) {
  const navigate = useNavigate();
  const location = useLocation();
  const [isOpen, setIsOpen] = useState(false);
  const [notifications, setNotifications] = useState<Notification[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [loading, setLoading] = useState(false);
  const dropdownRef = useRef<HTMLDivElement>(null);
  const lastVisibleFetchAtRef = useRef(0);
  const lastUnreadCountRef = useRef<number | null>(null);
  const lastNotifiedIdRef = useRef<string | null>(null);
  const { activeProfile } = useBusiness();
  const currentOpsDomain = useMemo<'finance' | 'engineering' | 'growth' | 'legal'>(() => {
    if (location.pathname.includes('/ops/engineering')) return 'engineering';
    if (location.pathname.includes('/ops/growth')) return 'growth';
    if (location.pathname.includes('/ops/legal')) return 'legal';
    return 'finance';
  }, [location.pathname]);
  const continuityKey = useMemo(
    () => `stimulir:popover:notification_bell:v1:${activeProfile?.id || 'none'}:${location.pathname}`,
    [activeProfile?.id, location.pathname]
  );
  const hasRestoredContinuityRef = useRef(false);

  const isElectron = typeof window !== 'undefined' && Boolean((window as any).electron?.ipcRenderer?.send);

  // Agent Input Modal state
  const [showAgentInputModal, setShowAgentInputModal] = useState(false);
  const [selectedContextRequest, setSelectedContextRequest] = useState<ContextRequest | null>(null);
  const [loadingContextRequest, setLoadingContextRequest] = useState(false);
  const { alert } = useAppDialog();

  useEffect(() => {
    const persisted = readOverlayState<{ is_open?: boolean }>(continuityKey);
    if (persisted) {
      setIsOpen(Boolean(persisted.is_open));
    }
    hasRestoredContinuityRef.current = true;
  }, [continuityKey]);

  useEffect(() => {
    if (!hasRestoredContinuityRef.current) return;
    writeOverlayState(continuityKey, {
      is_open: isOpen,
    });
  }, [continuityKey, isOpen]);

  // Close on click outside
  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target as Node)) {
        setIsOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  // Fetch unread count periodically
  useEffect(() => {
    const handleVisibility = () => {
      if (document.visibilityState === 'visible') {
        const now = Date.now();
        if (now - lastVisibleFetchAtRef.current > VISIBILITY_RESUME_REFRESH_MS) {
          lastVisibleFetchAtRef.current = now;
          fetchUnreadCount();
        }
      }
    };

    if (lastVisibleFetchAtRef.current === 0) {
      lastVisibleFetchAtRef.current = Date.now();
    }

    if (document.visibilityState === 'visible') {
      fetchUnreadCount();
    }

    const interval = setInterval(() => {
      if (document.visibilityState === 'visible') {
        fetchUnreadCount();
      }
    }, 30000);
    document.addEventListener('visibilitychange', handleVisibility);
    return () => {
      clearInterval(interval);
      document.removeEventListener('visibilitychange', handleVisibility);
    };
  }, [activeProfile?.id]);

  // Fetch notifications when dropdown opens
  useEffect(() => {
    if (isOpen) {
      fetchNotifications();
    }
  }, [isOpen, activeProfile?.id]);

  const fetchUnreadCount = async () => {
    try {
      const nextCount = activeProfile?.id
        ? await getUnreadNotificationCountViaCapability({
            businessProfileId: activeProfile.id,
            opsDomain: currentOpsDomain,
          })
        : Number((await apiClient.get('/api/v1/notifications/unread-count')).data.count || 0);
      const prevCount = lastUnreadCountRef.current;
      lastUnreadCountRef.current = nextCount;
      setUnreadCount(nextCount);

      // Desktop (Electron): show OS notification when unread increases and app is not visible.
      if (isElectron && prevCount !== null && nextCount > prevCount && document.visibilityState !== 'visible') {
        try {
          const newest = activeProfile?.id
            ? (await listNotificationsViaCapability({
                businessProfileId: activeProfile.id,
                opsDomain: currentOpsDomain,
                limit: 1,
              })).notifications?.[0]
            : (await apiClient.get('/api/v1/notifications/', { params: { limit: 1 } }))?.data?.notifications?.[0];
          const newestId = newest?.id ? String(newest.id) : null;
          if (newestId && newestId !== lastNotifiedIdRef.current) {
            lastNotifiedIdRef.current = newestId;
            const deepLinkPath: string | undefined =
              newest?.data?.deep_link_path ||
              newest?.data?.continuation_context?.deep_link_path ||
              undefined;
            (window as any).electron.ipcRenderer.send('stimulir:os-notify', {
              title: String(newest?.title || 'Stimulir'),
              body: String(newest?.message || ''),
              deepLinkPath: deepLinkPath || '',
              notificationId: newestId,
            });
          }
        } catch {
          // ignore
        }
      }
    } catch (error) {
      console.log('Failed to fetch unread count:', error);
    }
  };

  const fetchNotifications = async () => {
    setLoading(true);
    try {
      if (activeProfile?.id) {
        const response = await listNotificationsViaCapability({
          businessProfileId: activeProfile.id,
          opsDomain: currentOpsDomain,
          limit: 20,
        });
        setNotifications(response.notifications as unknown as Notification[]);
        setUnreadCount(response.unreadCount);
      } else {
        const response = await apiClient.get('/api/v1/notifications/', { params: { limit: 20 } });
        setNotifications(response.data.notifications);
        setUnreadCount(response.data.unread_count);
      }
    } catch (error) {
      console.log('Failed to fetch notifications:', error);
    } finally {
      setLoading(false);
    }
  };

  const markAsRead = async (notificationId: string) => {
    try {
      await markNotificationReadViaCapability({
        notificationId,
        businessProfileId: activeProfile?.id,
        opsDomain: currentOpsDomain,
      });
      setNotifications(prev =>
        prev.map(n => n.id === notificationId ? { ...n, is_read: true } : n)
      );
      setUnreadCount(prev => Math.max(0, prev - 1));
    } catch (error) {
      console.error('Failed to mark notification as read:', error);
    }
  };

  const openNotification = async (notification: Notification) => {
    try {
      const result = await openNotificationViaCapability({
        notificationId: notification.id,
        businessProfileId: activeProfile?.id,
        opsDomain: currentOpsDomain,
      });
      const deepLinkPath: string | undefined = result?.deep_link_path;

      const wasUnread = !notification.is_read;
      setNotifications(prev => prev.map(n => n.id === notification.id ? { ...n, is_read: true } : n));
      if (wasUnread) {
        setUnreadCount(prev => Math.max(0, prev - 1));
      }
      return deepLinkPath;
    } catch (error) {
      console.error('Failed to open notification:', error);
      return undefined;
    }
  };

  const markAllAsRead = async () => {
    try {
      await markAllNotificationsReadViaCapability({
        businessProfileId: activeProfile?.id,
        opsDomain: currentOpsDomain,
      });
      setNotifications(prev => prev.map(n => ({ ...n, is_read: true })));
      setUnreadCount(0);
    } catch (error) {
      console.error('Failed to mark all as read:', error);
    }
  };

  const deleteNotification = async (notificationId: string, e: React.MouseEvent) => {
    e.stopPropagation(); // Prevent triggering the notification click
    try {
      await deleteNotificationViaCapability({
        notificationId,
        businessProfileId: activeProfile?.id,
        opsDomain: currentOpsDomain,
      });
      // Check if notification was unread before removing from state
      const wasUnread = notifications.find(n => n.id === notificationId)?.is_read === false;
      setNotifications(prev => prev.filter(n => n.id !== notificationId));
      if (wasUnread) {
        setUnreadCount(prev => Math.max(0, prev - 1));
      }
    } catch (error) {
      console.error('Failed to delete notification:', error);
    }
  };

  const clearAllNotifications = async () => {
    try {
      await clearNotificationsViaCapability({
        businessProfileId: activeProfile?.id,
        opsDomain: currentOpsDomain,
      });
      setNotifications([]);
      setUnreadCount(0);
    } catch (error) {
      console.error('Failed to clear all notifications:', error);
    }
  };

  const handleNotificationClick = async (notification: Notification) => {
    const deepLinkPath = await openNotification(notification);

    // Handle agent_needs_input notifications - open the Agent Input Form
    if (notification.type === 'agent_needs_input') {
      setLoadingContextRequest(true);
      setIsOpen(false);

      try {
        let contextRequest = null;

        // Try to fetch by context_request_id first
        if (notification.context_request_id) {
          const response = await apiClient.get(`/api/v1/context/requests/${notification.context_request_id}`);
          contextRequest = response.data;
        }
        // Fallback: find pending context request for this task (for old notifications)
        else if (notification.task_id) {
          console.log('No context_request_id, trying to find by task_id:', notification.task_id);
          const response = await apiClient.get(`/api/v1/context/requests/task/${notification.task_id}`);
          if (response.data && response.data.length > 0) {
            // Find the most recent pending request, or use the most recent if none pending
            const pendingRequest = response.data.find((r: ContextRequest) => r.status === 'pending');
            contextRequest = pendingRequest || response.data[0];
          }
        }

        if (contextRequest) {
          setSelectedContextRequest(contextRequest);
          setShowAgentInputModal(true);
        } else {
          console.warn('No context request found for notification:', notification.id);
          // Show a message to the user
          void alert({
            title: 'Context request unavailable',
            message: 'This notification is from an older version. Please check the task directly.',
          });
        }
      } catch (error) {
        console.error('Failed to fetch context request:', error);
        void alert({
          title: 'Context request unavailable',
          message: 'Failed to load context request. Please try again.',
        });
      } finally {
        setLoadingContextRequest(false);
      }
      return;
    }

    if (notification.type === 'peer_admission_requested') {
      setIsOpen(false);
      const payload = getPeerAdmissionNotificationPayload(notification.data);
      await alert({
        title: notification.title || 'Peer admission requested',
        message: formatPeerAdmissionNotificationMessage(payload),
      });
      if (deepLinkPath && deepLinkPath !== '/') {
        navigate(deepLinkPath);
      }
      return;
    }

    if (deepLinkPath && deepLinkPath !== '/') {
      navigate(deepLinkPath);
    } else if (notification.task_id && onOpenTask) {
      onOpenTask(notification.task_id);
    }

    // For other notification types, just close the dropdown
    setIsOpen(false);
  };

  const handleAgentInputSubmitted = () => {
    setShowAgentInputModal(false);
    setSelectedContextRequest(null);
    // Refresh notifications to show updated status
    fetchNotifications();
  };

  return (
    <div className="relative" ref={dropdownRef}>
      {/* Bell Button */}
      <button
        onClick={() => setIsOpen(!isOpen)}
        className={cn(
          "relative p-2 rounded-lg transition-colors",
          isOpen ? "bg-secondary" : "hover:bg-secondary",
          unreadCount > 0 && "text-primary"
        )}
        title={unreadCount > 0 ? `${unreadCount} unread notifications` : 'Notifications'}
      >
        <Bell className={cn(
          "w-5 h-5",
          unreadCount > 0 ? "text-primary" : "text-muted-foreground"
        )} />

        {/* Unread Badge */}
        {unreadCount > 0 && (
          <span className="absolute -top-0.5 -right-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-red-500 text-[10px] font-bold text-white px-1">
            {unreadCount > 99 ? '99+' : unreadCount}
          </span>
        )}
      </button>

      {/* Dropdown */}
      <AnimatePresence>
        {isOpen && (
          <motion.div
            initial={{ opacity: 0, y: 10, scale: 0.95 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 10, scale: 0.95 }}
            transition={{ duration: 0.1 }}
            className="absolute right-0 mt-2 w-80 bg-card border border-border rounded-xl shadow-lg z-50 overflow-hidden"
          >
            {/* Header */}
            <div className="px-4 py-3 border-b border-border flex items-center justify-between bg-secondary/30">
              <h3 className="font-semibold text-foreground">Notifications</h3>
              <div className="flex items-center gap-3">
                {unreadCount > 0 && (
                  <button
                    onClick={markAllAsRead}
                    className="text-xs text-primary hover:text-primary/80 font-medium"
                  >
                    Mark all read
                  </button>
                )}
                {notifications.length > 0 && (
                  <button
                    onClick={clearAllNotifications}
                    className="text-xs text-muted-foreground hover:text-red-500 font-medium transition-colors"
                    title="Delete all notifications"
                  >
                    Clear all
                  </button>
                )}
              </div>
            </div>

            {/* Notification List */}
            <div className="max-h-96 overflow-y-auto">
              {loading ? (
                <div className="p-8 text-center text-muted-foreground">
                  <RefreshCw className="w-6 h-6 animate-spin mx-auto mb-2" />
                  <p className="text-sm">Loading...</p>
                </div>
              ) : notifications.length === 0 ? (
                <div className="p-8 text-center text-muted-foreground">
                  <Bell className="w-8 h-8 mx-auto mb-2 opacity-50" />
                  <p className="text-sm">No notifications yet</p>
                </div>
              ) : (
                <div className="divide-y divide-border">
                  {notifications.map(notification => (
                    <div
                      key={notification.id}
                      className={cn(
                        "relative group w-full p-3 text-left transition-colors hover:bg-secondary/50 cursor-pointer",
                        !notification.is_read && "bg-primary/5",
                        PRIORITY_COLORS[notification.priority]
                      )}
                      onClick={() => handleNotificationClick(notification)}
                    >
                      {/* Dismiss X button */}
                      <button
                        onClick={(e) => deleteNotification(notification.id, e)}
                        className="absolute top-2 right-2 p-1 rounded-md opacity-0 group-hover:opacity-100 hover:bg-secondary transition-all text-muted-foreground hover:text-red-500"
                        title="Dismiss notification"
                      >
                        <X className="w-3.5 h-3.5" />
                      </button>

                      <div className="flex items-start gap-3 pr-6">
                        <div className={cn(
                          "p-1.5 rounded-lg border shrink-0",
                          NOTIFICATION_COLORS[notification.type] || 'bg-gray-50 border-gray-200'
                        )}>
                          {NOTIFICATION_ICONS[notification.type] || <Bell className="w-4 h-4 text-gray-600" />}
                        </div>
                        <div className="flex-1 min-w-0">
                          <div className="flex items-center gap-2">
                            <p className={cn(
                              "text-sm truncate",
                              !notification.is_read ? "font-semibold text-foreground" : "font-medium text-foreground"
                            )}>
                              {notification.title}
                            </p>
                            {!notification.is_read && (
                              <span className="w-2 h-2 rounded-full bg-primary shrink-0" />
                            )}
                          </div>
                          {notification.message && (
                            <p className="text-xs text-muted-foreground mt-0.5 line-clamp-2">
                              {notification.message}
                            </p>
                          )}
                          <p className="text-[10px] text-muted-foreground mt-1">
                            {formatRelativeTime(notification.created_at)}
                          </p>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* Footer */}
            {notifications.length > 0 && (
              <div className="px-4 py-2 border-t border-border bg-secondary/30">
                <button
                  onClick={() => {
                    setIsOpen(false);
                    // TODO: Navigate to notifications page
                  }}
                  className="w-full text-xs text-center text-primary hover:text-primary/80 font-medium"
                >
                  View all notifications
                </button>
              </div>
            )}
          </motion.div>
        )}
      </AnimatePresence>

      {/* Agent Input Modal */}
      <AnimatePresence>
        {showAgentInputModal && selectedContextRequest && (
          <>
            {/* Backdrop */}
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              onClick={() => {
                setShowAgentInputModal(false);
                setSelectedContextRequest(null);
              }}
              className="fixed inset-0 bg-black/50 backdrop-blur-sm z-50"
            />

            {/* Modal */}
            <motion.div
              initial={{ opacity: 0, scale: 0.95, y: 20 }}
              animate={{ opacity: 1, scale: 1, y: 0 }}
              exit={{ opacity: 0, scale: 0.95, y: 20 }}
              className="fixed inset-0 z-50 flex items-center justify-center p-4"
            >
              <div className="bg-card rounded-2xl shadow-2xl border border-border w-full max-w-lg overflow-hidden max-h-[90vh] overflow-y-auto">
                {/* Header with close button */}
                <div className="sticky top-0 px-5 py-3 bg-card border-b border-border flex items-center justify-between">
                  <span className="text-sm text-muted-foreground">Agent Input Request</span>
                  <button
                    onClick={() => {
                      setShowAgentInputModal(false);
                      setSelectedContextRequest(null);
                    }}
                    className="p-1.5 hover:bg-secondary rounded-lg transition-colors"
                  >
                    <X className="w-4 h-4 text-muted-foreground" />
                  </button>
                </div>

                {/* Agent Input Form */}
                <div className="p-4">
                  <AgentInputForm
                    request={selectedContextRequest}
                    onResponseAdded={handleAgentInputSubmitted}
                    onCancel={() => {
                      setShowAgentInputModal(false);
                      setSelectedContextRequest(null);
                    }}
                  />
                </div>
              </div>
            </motion.div>
          </>
        )}
      </AnimatePresence>

      {/* Loading overlay when fetching context request */}
      {loadingContextRequest && (
        <div className="fixed inset-0 bg-black/30 backdrop-blur-sm z-50 flex items-center justify-center">
          <div className="bg-card p-6 rounded-xl shadow-lg flex items-center gap-3">
            <Loader2 className="w-5 h-5 animate-spin text-primary" />
            <span className="text-sm text-foreground">Loading...</span>
          </div>
        </div>
      )}
    </div>
  );
}

export default NotificationBell;
