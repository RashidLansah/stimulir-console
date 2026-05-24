import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Bell,
  Check,
  MessageCircle,
  Plus,
  RefreshCw,
  Search,
  Trash2,
  X,
  AlertCircle,
  CheckCircle,
  Zap,
  Cpu,
  Link2,
  Link2Off,
  Loader2,
} from 'lucide-react';
import { AnimatePresence, motion } from 'framer-motion';
import { useLocation, useNavigate } from 'react-router-dom';
import { cn } from '@/lib/utils';
import apiClient from '@/lib/api/client';
import { agentPingChatApi, type CommunicationSessionSummary } from '@/lib/api/agent-ping-chat';
import {
  clearNotificationsViaCapability,
  deleteNotificationViaCapability,
  getUnreadNotificationCountViaCapability,
  listNotificationsViaCapability,
  markAllNotificationsReadViaCapability,
  openNotificationViaCapability,
} from '@/lib/api/notifications';
import { useBusiness } from '@/lib/business-context';
import { useToast } from '@/components/ui/toaster';
import { useAppDialog } from '@/components/ui/app-dialog';
import { AgentInputForm } from '@/components/context/AgentInputForm';
import {
  deleteLocalChatHistorySession,
  getAllowedChatDomains,
  getHistoryTagClass,
  getHistoryTags,
  getLocalChatHistorySessions,
  LOCAL_CHAT_HISTORY_CHANGED_EVENT,
  type LocalChatHistorySession,
} from '@/lib/agent-chat/history';
import { readLastOpsChatPath } from '@/lib/ops/routing';
import { formatPeerAdmissionNotificationMessage, getPeerAdmissionNotificationPayload } from '@/lib/notifications/peer-admission';
import { readOverlayState, writeOverlayState } from '@/lib/ui/popover-continuity';
import { useBusinessAiAccess } from '@/lib/hooks/useBusinessAiAccess';
import type { DesktopHeaderDensity } from '@/lib/hooks/useDesktopHeaderLayout';

const VISIBILITY_RESUME_REFRESH_MS = 60_000;
const HISTORY_PAGE_SIZE = 30;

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

const NOTIFICATION_ICONS: Record<string, React.ReactNode> = {
  task_needs_review: <RefreshCw className="h-4 w-4 text-blue-600" />,
  task_high_value: <Zap className="h-4 w-4 text-purple-600" />,
  context_requested: <MessageCircle className="h-4 w-4 text-amber-700" />,
  context_provided: <CheckCircle className="h-4 w-4 text-green-700" />,
  agent_needs_input: <AlertCircle className="h-4 w-4 text-orange-700" />,
  task_approved: <Check className="h-4 w-4 text-green-700" />,
  task_rejected: <X className="h-4 w-4 text-red-600" />,
  research_completed: <CheckCircle className="h-4 w-4 text-blue-600" />,
  research_failed: <AlertCircle className="h-4 w-4 text-red-600" />,
  integration_connected: <Link2 className="h-4 w-4 text-green-700" />,
  integration_disconnected: <Link2Off className="h-4 w-4 text-red-600" />,
  peer_admission_requested: <Cpu className="h-4 w-4 text-amber-700" />,
};

const PRIORITY_COLORS: Record<string, string> = {
  urgent: 'ring-2 ring-red-500/50',
  high: 'ring-2 ring-orange-400/50',
  normal: '',
  low: 'opacity-90',
};

const CHAT_SEEN_KEY = 'stimulir_inbox_chat_seen_v1';

type SeenMap = Record<string, string>; // sessionId -> ISO timestamp

function readSeenMap(): SeenMap {
  try {
    const raw = localStorage.getItem(CHAT_SEEN_KEY);
    return raw ? (JSON.parse(raw) as SeenMap) : {};
  } catch {
    return {};
  }
}

function writeSeenMap(map: SeenMap) {
  localStorage.setItem(CHAT_SEEN_KEY, JSON.stringify(map));
}

type HistoryDomainFilter = 'finance_ops' | 'engineering_ops' | 'growth_ops' | 'legal_ops';

function getDefaultHistoryDomainFilter(
  domain: 'finance' | 'engineering' | 'growth' | 'legal'
): HistoryDomainFilter {
  if (domain === 'engineering') return 'engineering_ops';
  if (domain === 'growth') return 'growth_ops';
  if (domain === 'legal') return 'legal_ops';
  return 'finance_ops';
}

function markHistorySessionSeen(
  sessionId: string,
  seenMap: SeenMap,
  setSeenMap: React.Dispatch<React.SetStateAction<SeenMap>>,
) {
  if (!sessionId) return;
  const nextSeen = { ...seenMap, [sessionId]: new Date().toISOString() };
  setSeenMap(nextSeen);
  writeSeenMap(nextSeen);
}

export function InboxPopover({
  fallbackTaskId,
  currentMonthKey,
  currentOpsDomain,
  onOpenTask,
  density = 'roomy',
}: {
  fallbackTaskId: string | null;
  currentMonthKey: string;
  currentOpsDomain: 'finance' | 'engineering' | 'growth' | 'legal';
  onOpenTask: (taskId: string) => void;
  density?: DesktopHeaderDensity;
}) {
  const navigate = useNavigate();
  const location = useLocation();
  const { addToast } = useToast();
  const { alert } = useAppDialog();
  const { activeProfile } = useBusiness();
  const { availableWorkspaceDomains } = useBusinessAiAccess();
  const allowedDomains = useMemo(
    () => getAllowedChatDomains(availableWorkspaceDomains),
    [availableWorkspaceDomains]
  );

  const [isOpen, setIsOpen] = useState(false);
  const [activeTab, setActiveTab] = useState<'chats' | 'notifications'>('chats');
  const dropdownRef = useRef<HTMLDivElement>(null);
  const continuityKey = useMemo(
    () => `stimulir:popover:inbox:v1:${activeProfile?.id || 'none'}:${location.pathname}`,
    [activeProfile?.id, location.pathname]
  );
  const hasRestoredContinuityRef = useRef(false);

  // Chats — local and backend slices live in separate state so refreshes
  // don't collapse the list to local-only between the local read and the
  // backend response (which caused the 85↔55↔86 badge flicker).
  const [localSessions, setLocalSessions] = useState<LocalChatHistorySession[]>([]);
  const [backendSessions, setBackendSessions] = useState<LocalChatHistorySession[]>([]);
  // Filter is derived from the workspace the user is in — no manual override.
  const historyDomainFilter = useMemo<HistoryDomainFilter>(
    () => getDefaultHistoryDomainFilter(currentOpsDomain),
    [currentOpsDomain]
  );
  const [historySearchQuery, setHistorySearchQuery] = useState('');
  const [notificationSearchQuery, setNotificationSearchQuery] = useState('');
  const [seenMap, setSeenMap] = useState<SeenMap>(() => readSeenMap());
  const [backendOffset, setBackendOffset] = useState(0);
  const [hasMoreBackend, setHasMoreBackend] = useState(false);
  const [isLoadingMore, setIsLoadingMore] = useState(false);

  useEffect(() => {
    const persisted = readOverlayState<{
      is_open?: boolean;
      active_tab?: 'chats' | 'notifications';
    }>(continuityKey);

    if (persisted) {
      setIsOpen(Boolean(persisted.is_open));
      if (persisted.active_tab === 'chats' || persisted.active_tab === 'notifications') {
        setActiveTab(persisted.active_tab);
      }
    }

    hasRestoredContinuityRef.current = true;
  }, [continuityKey]);

  useEffect(() => {
    if (!hasRestoredContinuityRef.current) return;
    writeOverlayState(continuityKey, {
      is_open: isOpen,
      active_tab: activeTab,
    });
  }, [activeTab, continuityKey, isOpen]);

  const historySessions = useMemo(() => {
    const byId = new Map<string, LocalChatHistorySession>();
    for (const item of [...localSessions, ...backendSessions]) {
      if (!item.id) continue;
      const existing = byId.get(item.id);
      if (!existing || new Date(item.updatedAt).getTime() > new Date(existing.updatedAt).getTime()) {
        byId.set(item.id, item);
      }
    }
    return [...byId.values()].sort(
      (a, b) => new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime()
    );
  }, [localSessions, backendSessions]);

  const filteredHistorySessions = useMemo(() => {
    // Scope to the active workspace. An untagged session is never shown — that
    // was the legacy escape hatch that surfaced other tenants' chats in the
    // inbox. Storage is also partitioned per (user, impersonation-target), so
    // we should never see untagged sessions here from the current namespace.
    const workspaceScoped = activeProfile?.id
      ? historySessions.filter((s) => {
          const sessionProfileId = String(s.metadata?.businessProfileId || '').trim();
          return sessionProfileId === activeProfile.id;
        })
      : [];

    const domainScoped = workspaceScoped.filter(
      (s) => s.metadata?.domain === historyDomainFilter
    );

    const query = historySearchQuery.trim().toLowerCase();
    if (!query) return domainScoped;

    return domainScoped.filter((session) => {
      const haystack = [
        session.title,
        session.metadata?.summary,
        ...getHistoryTags(session),
      ]
        .filter(Boolean)
        .join(' ')
        .toLowerCase();
      return haystack.includes(query);
    });
  }, [activeProfile?.id, historyDomainFilter, historySearchQuery, historySessions]);

  const currentMode = useMemo<'chat' | 'govern'>(() => {
    if (location.pathname.includes('/setup/chat')) return 'chat';
    if (location.pathname.includes('/ops/') && (location.pathname.includes('/chat') || location.pathname.includes('/context/'))) {
      return 'chat';
    }
    return 'govern';
  }, [location.pathname]);

  const resolveOpsBasePath = useCallback(
    (domain?: string) => {
      if (domain === 'engineering_ops') return '/ops/engineering';
      if (domain === 'growth_ops') return '/ops/growth';
      if (domain === 'legal_ops') return '/ops/legal';
      if (domain === 'finance_ops') return '/ops/finance';
      return currentOpsDomain === 'engineering'
        ? '/ops/engineering'
        : currentOpsDomain === 'growth'
          ? '/ops/growth'
          : currentOpsDomain === 'legal'
            ? '/ops/legal'
            : '/ops/finance';
    },
    [currentOpsDomain]
  );

  const currentChatPath = useMemo(() => {
    const routePath = `${location.pathname}${location.search}${location.hash}`;
    const currentBasePath = resolveOpsBasePath();
    const isCurrentChatRoute =
      routePath.startsWith(`${currentBasePath}/chat`) ||
      routePath.startsWith(`${currentBasePath}/context/`);

    if (currentMode === 'chat' && isCurrentChatRoute) {
      return routePath;
    }

    return readLastOpsChatPath(currentOpsDomain, activeProfile?.id, currentMonthKey);
  }, [
    activeProfile?.id,
    currentMode,
    currentMonthKey,
    currentOpsDomain,
    location.hash,
    location.pathname,
    location.search,
    resolveOpsBasePath,
  ]);

  const currentChatDescriptor = useMemo(() => {
    if (!currentChatPath) return null;

    const [pathname, queryString = ''] = currentChatPath.split('?');
    const [search = ''] = queryString.split('#');
    const params = new URLSearchParams(search);
    const sessionId = String(params.get('session') || '').trim();
    const monthKey = String(params.get('month') || currentMonthKey).trim();
    const matchedSession = sessionId
      ? historySessions.find((session) => session.id === sessionId) || null
      : null;
    const isWorkspaceThread = pathname.includes('/chat');

    return {
      path: currentChatPath,
      session: matchedSession,
      sessionId,
      monthKey,
      title: matchedSession?.title || (currentMode === 'chat' ? 'Current chat' : 'Recent chat'),
      summary:
        matchedSession?.metadata?.summary?.trim() ||
        (isWorkspaceThread ? 'Workspace chat' : 'Task chat'),
      tags: matchedSession
        ? getHistoryTags(matchedSession)
        : [currentMode === 'chat' ? 'Current chat' : 'Recent chat', monthKey].filter(Boolean),
    };
  }, [currentChatPath, currentMode, currentMonthKey, historySessions]);

  const prioritizedHistorySessions = useMemo(() => {
    const currentSessionId = currentChatDescriptor?.session?.id;
    if (!currentSessionId) return filteredHistorySessions;
    const match = filteredHistorySessions.find((session) => session.id === currentSessionId);
    if (!match) return filteredHistorySessions;
    return [match, ...filteredHistorySessions.filter((session) => session.id !== currentSessionId)];
  }, [currentChatDescriptor?.session?.id, filteredHistorySessions]);

  // Count unseen chats only over the freshest page-sized window so the count
  // doesn't grow each time the user clicks "Load more chats". The counter is
  // a freshness indicator, not a backlog total.
  const unseenChatCount = useMemo(() => {
    return filteredHistorySessions.slice(0, HISTORY_PAGE_SIZE).filter((session) => {
      const seenAt = seenMap[session.id];
      if (!seenAt) return true;
      return new Date(session.updatedAt).getTime() > new Date(seenAt).getTime();
    }).length;
  }, [filteredHistorySessions, seenMap]);

  // Notifications
  const [notifications, setNotifications] = useState<Notification[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [loading, setLoading] = useState(false);
  const lastVisibleFetchAtRef = useRef(0);

  const filteredNotifications = useMemo(() => {
    const query = notificationSearchQuery.trim().toLowerCase();
    if (!query) return notifications;

    return notifications.filter((notification) => {
      const haystack = [
        notification.title,
        notification.message,
        notification.type,
      ]
        .filter(Boolean)
        .join(' ')
        .toLowerCase();
      return haystack.includes(query);
    });
  }, [notificationSearchQuery, notifications]);

  // Agent Input Modal state
  const [showAgentInputModal, setShowAgentInputModal] = useState(false);
  const [selectedContextRequest, setSelectedContextRequest] = useState<ContextRequest | null>(null);
  const [loadingContextRequest, setLoadingContextRequest] = useState(false);

  // The icon badge surfaces only unread notifications — the urgent interrupt.
  // Chat unseen counts are surfaced on the in-popover "Chats" tab so the two
  // signals stay cleanly separated and the icon stops flickering as paginated
  // chat fetches resolve.
  const badgeCount = unreadCount;

  const mapBackendSession = useCallback(
    (session: CommunicationSessionSummary): LocalChatHistorySession | null => {
      const domain = String(session.domain || '').trim();
      if (!domain || !allowedDomains.includes(domain)) return null;
      const createdAt = session.created_at || new Date().toISOString();
      const updatedAt = session.updated_at || session.completed_at || createdAt;
      const provider = String(session.provider || 'chat').trim();
      return {
        id: String(session.id || ''),
        mode: 'chat',
        title: session.title || `${provider.toUpperCase()} conversation`,
        createdAt,
        updatedAt,
        messageCount: Number(session.message_count || (session.has_messages ? 1 : 0)),
        metadata: {
          domain,
          threadType: 'month_workspace',
          operationType: provider === 'slack' ? 'slack' : 'communication',
          summary: provider === 'slack' ? 'Slack channel conversation' : 'Communication channel conversation',
          businessProfileId: activeProfile?.id,
          topicId: `communication:${session.id}`,
        },
      } satisfies LocalChatHistorySession;
    },
    [activeProfile?.id, allowedDomains]
  );

  const refreshHistorySessions = useCallback(() => {
    // Local sessions update immediately. Backend slice is only replaced
    // once the network call resolves to avoid an empty/short-list flash.
    setLocalSessions(getLocalChatHistorySessions({ allowedDomains }));

    if (!activeProfile?.id) {
      setBackendSessions([]);
      setBackendOffset(0);
      setHasMoreBackend(false);
      return;
    }
    void agentPingChatApi
      .listCommunicationSessions(activeProfile.id, {
        domain: historyDomainFilter,
        limit: HISTORY_PAGE_SIZE,
        offset: 0,
      })
      .then((response) => {
        const next: LocalChatHistorySession[] = (response.sessions || [])
          .map(mapBackendSession)
          .filter(Boolean) as LocalChatHistorySession[];
        setBackendSessions(next);
        setBackendOffset(next.length);
        setHasMoreBackend(Boolean(response.has_more));
      })
      .catch((error) => {
        console.debug('Failed to load communication chat history:', error);
      });
  }, [activeProfile?.id, allowedDomains, historyDomainFilter, mapBackendSession]);

  const loadMoreHistory = useCallback(async () => {
    if (isLoadingMore || !hasMoreBackend || !activeProfile?.id) return;
    setIsLoadingMore(true);
    try {
      const response = await agentPingChatApi.listCommunicationSessions(activeProfile.id, {
        domain: historyDomainFilter,
        limit: HISTORY_PAGE_SIZE,
        offset: backendOffset,
      });
      const nextSessions: LocalChatHistorySession[] = (response.sessions || [])
        .map(mapBackendSession)
        .filter(Boolean) as LocalChatHistorySession[];

      setBackendSessions((prev) => {
        const byId = new Map<string, LocalChatHistorySession>();
        for (const item of prev) if (item.id) byId.set(item.id, item);
        for (const item of nextSessions) if (item.id) byId.set(item.id, item);
        return [...byId.values()];
      });
      setBackendOffset((prev) => prev + nextSessions.length);
      setHasMoreBackend(Boolean(response.has_more));
    } catch (error) {
      console.debug('Failed to load more communication chat history:', error);
    } finally {
      setIsLoadingMore(false);
    }
  }, [
    activeProfile?.id,
    backendOffset,
    hasMoreBackend,
    historyDomainFilter,
    isLoadingMore,
    mapBackendSession,
  ]);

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

  const fetchUnreadCount = async () => {
    try {
      if (activeProfile?.id) {
        const count = await getUnreadNotificationCountViaCapability({
          businessProfileId: activeProfile.id,
          opsDomain: currentOpsDomain,
        });
        setUnreadCount(count);
      } else {
        const response = await apiClient.get('/api/v1/notifications/unread-count');
        setUnreadCount(response.data.count);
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

  const openNotification = async (notification: Notification) => {
    try {
      const result = await openNotificationViaCapability({
        notificationId: notification.id,
        businessProfileId: activeProfile?.id,
        opsDomain: currentOpsDomain,
      });
      const deepLinkPath: string | undefined = result?.deep_link_path;

      // Keep local inbox state consistent (open marks read server-side).
      const wasUnread = !notification.is_read;
      setNotifications((prev) => prev.map((n) => (n.id === notification.id ? { ...n, is_read: true } : n)));
      if (wasUnread) {
        setUnreadCount((prev) => Math.max(0, prev - 1));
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
      setNotifications((prev) => prev.map((n) => ({ ...n, is_read: true })));
      setUnreadCount(0);
    } catch (error) {
      console.error('Failed to mark all as read:', error);
    }
  };

  const deleteNotification = async (notificationId: string, e: React.MouseEvent) => {
    e.stopPropagation();
    try {
      await deleteNotificationViaCapability({
        notificationId,
        businessProfileId: activeProfile?.id,
        opsDomain: currentOpsDomain,
      });
      const wasUnread = notifications.find((n) => n.id === notificationId)?.is_read === false;
      setNotifications((prev) => prev.filter((n) => n.id !== notificationId));
      if (wasUnread) {
        setUnreadCount((prev) => Math.max(0, prev - 1));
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
    // Prefer the server canonical open flow for cross-device continuation.
    // (It also marks the notification read.)
    const deepLinkPath = await openNotification(notification);

    // Handle agent_needs_input notifications - open the Agent Input Form
    if (notification.type === 'agent_needs_input') {
      setLoadingContextRequest(true);
      setIsOpen(false);

      try {
        let contextRequest: ContextRequest | null = null;

        // Try to fetch by context_request_id first
        if (notification.context_request_id) {
          const response = await apiClient.get(`/api/v1/context/requests/${notification.context_request_id}`);
          contextRequest = response.data;
        } else if (notification.task_id) {
          // Fallback: find pending context request for this task (for old notifications)
          const response = await apiClient.get(`/api/v1/context/requests/task/${notification.task_id}`);
          if (response.data && response.data.length > 0) {
            const pendingRequest = response.data.find((r: ContextRequest) => r.status === 'pending');
            contextRequest = pendingRequest || response.data[0];
          }
        }

        if (contextRequest) {
          setSelectedContextRequest(contextRequest);
          setShowAgentInputModal(true);
        } else {
          addToast('This notification is from an older version. Please check the task directly.', 'info');
        }
      } catch (error) {
        console.error('Failed to fetch context request:', error);
        addToast('Failed to load context request. Please try again.', 'error');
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
    } else if (notification.task_id) {
      onOpenTask(notification.task_id);
    }

    setIsOpen(false);
  };

  const handleAgentInputSubmitted = () => {
    setShowAgentInputModal(false);
    setSelectedContextRequest(null);
    fetchNotifications();
  };

  // Poll unread notifications in the background.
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
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeProfile?.id]);

  useEffect(() => {
    refreshHistorySessions();
  }, [refreshHistorySessions]);

  useEffect(() => {
    const handleHistoryChanged = () => refreshHistorySessions();
    const handleStorage = (event: StorageEvent) => {
      const key = event.key || '';
      if (
        key === 'stimulir_chat_sessions' ||
        key.startsWith('stimulir_chat_sessions:') ||
        key.startsWith('stimulir_chat_messages_') ||
        key.startsWith('stimulir_chat_messages:')
      ) {
        refreshHistorySessions();
      }
    };

    window.addEventListener(LOCAL_CHAT_HISTORY_CHANGED_EVENT, handleHistoryChanged);
    window.addEventListener('storage', handleStorage);
    return () => {
      window.removeEventListener(LOCAL_CHAT_HISTORY_CHANGED_EVENT, handleHistoryChanged);
      window.removeEventListener('storage', handleStorage);
    };
  }, [refreshHistorySessions]);

  // When opening the inbox, refresh notifications from the API.
  useEffect(() => {
    if (!isOpen) return;
    refreshHistorySessions();
    fetchNotifications();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOpen, activeProfile?.id, refreshHistorySessions]);

  const openChatSession = (sessionItem: LocalChatHistorySession) => {
    const basePath = resolveOpsBasePath(sessionItem.metadata?.domain);
    const isWorkspaceThread =
      sessionItem.metadata?.threadType === 'month_workspace' ||
      String(sessionItem.metadata?.topicId || '').startsWith('workspace:');
    const monthKey = sessionItem.metadata?.monthKey || currentMonthKey;

    if (isWorkspaceThread) {
      navigate(`${basePath}/chat?thread=workspace&month=${monthKey}&session=${sessionItem.id}`);
      markHistorySessionSeen(sessionItem.id, seenMap, setSeenMap);
      setIsOpen(false);
      return;
    }

    const taskIdFromHistory = sessionItem.metadata?.topicId || fallbackTaskId;
    if (!taskIdFromHistory) {
      addToast('This conversation has no linked task in the current scope.', 'error');
      return;
    }

    navigate(`${basePath}/context/${taskIdFromHistory}?month=${monthKey}&session=${sessionItem.id}`);
    markHistorySessionSeen(sessionItem.id, seenMap, setSeenMap);
    setIsOpen(false);
  };

  const openCurrentChat = useCallback(() => {
    if (!currentChatDescriptor?.path) return;
    navigate(currentChatDescriptor.path);
    if (currentChatDescriptor.sessionId) {
      markHistorySessionSeen(currentChatDescriptor.sessionId, seenMap, setSeenMap);
    }
    setIsOpen(false);
  }, [currentChatDescriptor?.path, currentChatDescriptor?.sessionId, navigate, seenMap]);

  const triggerNewChat = () => {
    if (!activeProfile?.id) {
      addToast('Select a business profile before starting a workspace chat.', 'info');
      return;
    }
    const basePath = resolveOpsBasePath();
    navigate(`${basePath}/chat?thread=workspace&month=${currentMonthKey}&fresh=${Date.now()}`);
    setIsOpen(false);
  };

  const deleteChatSession = async (sessionItem: LocalChatHistorySession) => {
    const sessionId = sessionItem.id;
    const isCommunication =
      sessionItem.metadata?.operationType === 'slack' ||
      sessionItem.metadata?.operationType === 'communication';

    // Optimistic local removal — backend chats live in backendSessions,
    // localStorage chats live in localSessions; delete-from-both is safe.
    setLocalSessions((prev) => prev.filter((s) => s.id !== sessionId));
    setBackendSessions((prev) => prev.filter((s) => s.id !== sessionId));
    const nextSeen = { ...seenMap };
    delete nextSeen[sessionId];
    setSeenMap(nextSeen);
    writeSeenMap(nextSeen);

    if (isCommunication) {
      if (!activeProfile?.id) {
        addToast('Cannot delete: no active workspace selected.', 'error');
        refreshHistorySessions();
        return;
      }
      try {
        await agentPingChatApi.deleteCommunicationSession(sessionId, activeProfile.id);
      } catch (error) {
        addToast('Failed to delete conversation — restoring.', 'error');
        console.debug('Failed to delete communication session:', error);
        // Refetch so the row reappears if the server-side delete failed.
        refreshHistorySessions();
      }
      return;
    }

    deleteLocalChatHistorySession(sessionId);
  };

  return (
    <div className="relative" ref={dropdownRef}>
      <button
        onClick={() => setIsOpen((prev) => !prev)}
        className={cn(
          'relative border border-border bg-card transition-colors hover:bg-secondary/60',
          density === 'dense'
            ? 'rounded-lg p-1.5'
            : density === 'compact'
              ? 'rounded-xl p-1.75'
              : 'rounded-xl p-2',
          isOpen && 'bg-accent text-foreground ring-1 ring-primary/25'
        )}
        title="Inbox"
        aria-label="Inbox"
      >
        <MessageCircle
          className={cn(
            density === 'dense' ? 'h-3.5 w-3.5' : 'h-4 w-4',
            'text-muted-foreground'
          )}
        />
        {badgeCount > 0 ? (
          <span
            className="absolute -right-0.5 -top-0.5 inline-flex min-w-[16px] items-center justify-center rounded-full bg-red-500 px-1 text-[10px] font-semibold text-white"
            title={`${badgeCount} unread notification${badgeCount === 1 ? '' : 's'}`}
          >
            {badgeCount > 99 ? '99+' : badgeCount}
          </span>
        ) : unseenChatCount > 0 ? (
          <span
            className="absolute -right-0.5 -top-0.5 h-2 w-2 rounded-full bg-primary ring-2 ring-card"
            title="New chat activity"
            aria-label="New chat activity"
          />
        ) : null}
      </button>

      <AnimatePresence>
        {isOpen && (
          <motion.div
            initial={{ opacity: 0, y: 10, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 10, scale: 0.98 }}
            transition={{ duration: 0.12 }}
            className="absolute right-0 z-50 mt-2 w-[420px] max-w-[calc(100vw-24px)] overflow-hidden rounded-xl border border-border bg-card shadow-xl"
          >
            <div className="flex items-center justify-between border-b border-border bg-secondary/30 px-4 py-3">
              <div className="text-sm font-semibold text-foreground">Inbox</div>
              <div className="flex items-center gap-3">
                {activeTab === 'notifications' && unreadCount > 0 && (
                  <button
                    onClick={markAllAsRead}
                    className="text-xs font-medium text-primary hover:text-primary/80"
                  >
                    Mark all read
                  </button>
                )}
                {activeTab === 'notifications' && notifications.length > 0 && (
                  <button
                    onClick={clearAllNotifications}
                    className="text-xs font-medium text-muted-foreground hover:text-destructive transition-colors"
                    title="Delete all notifications"
                  >
                    Clear
                  </button>
                )}

                {activeTab === 'chats' && (
                  <button
                    type="button"
                    onClick={triggerNewChat}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-2.5 py-1.5 text-[11px] font-semibold text-primary-foreground transition-colors hover:bg-primary/90"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    New chat
                  </button>
                )}
              </div>
            </div>

            <div className="grid grid-cols-2 gap-2 border-b border-border bg-card px-3 py-2">
              <button
                type="button"
                onClick={() => setActiveTab('chats')}
                className={cn(
                  'rounded-lg px-3 py-2 text-left text-xs font-medium transition-colors',
                  activeTab === 'chats'
                    ? 'bg-accent text-foreground ring-1 ring-primary/25'
                    : 'text-muted-foreground hover:bg-secondary/50 hover:text-foreground'
                )}
              >
                Chats{' '}
                <span
                  className="text-[10px] text-muted-foreground/70"
                  title={
                    unseenChatCount > 0
                      ? `${filteredHistorySessions.length} loaded${hasMoreBackend ? '+' : ''} · ${unseenChatCount} unseen`
                      : `${filteredHistorySessions.length} loaded${hasMoreBackend ? '+' : ''}`
                  }
                >
                  ({Math.min(filteredHistorySessions.length, 999)}{hasMoreBackend ? '+' : ''})
                </span>
                {unseenChatCount > 0 ? (
                  <span
                    className="ml-1 inline-flex h-1.5 w-1.5 rounded-full bg-primary align-middle"
                    aria-label={`${unseenChatCount} unseen`}
                  />
                ) : null}
              </button>
              <button
                type="button"
                onClick={() => setActiveTab('notifications')}
                className={cn(
                  'rounded-lg px-3 py-2 text-left text-xs font-medium transition-colors',
                  activeTab === 'notifications'
                    ? 'bg-accent text-foreground ring-1 ring-primary/25'
                    : 'text-muted-foreground hover:bg-secondary/50 hover:text-foreground'
                )}
              >
                Notifications{' '}
                <span className="text-[10px] text-muted-foreground/70">
                  ({Math.min(unreadCount, 99)})
                </span>
              </button>
            </div>

            <div className="border-b border-border bg-card px-3 py-2">
              <label className="relative block">
                <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                <input
                  type="search"
                  value={activeTab === 'chats' ? historySearchQuery : notificationSearchQuery}
                  onChange={(event) => {
                    if (activeTab === 'chats') {
                      setHistorySearchQuery(event.target.value);
                    } else {
                      setNotificationSearchQuery(event.target.value);
                    }
                  }}
                  placeholder={activeTab === 'chats' ? 'Search chats' : 'Search notifications'}
                  aria-label={activeTab === 'chats' ? 'Search chats' : 'Search notifications'}
                  className="h-9 w-full rounded-lg border border-border bg-background pl-9 pr-3 text-sm text-foreground outline-none transition-colors placeholder:text-muted-foreground/70 focus:border-primary/40"
                />
              </label>
            </div>

            <div className="max-h-[420px] overflow-y-auto">
              {activeTab === 'chats' ? (
                filteredHistorySessions.length === 0 ? (
                  <div className="px-4 py-10 text-center text-sm text-muted-foreground">
                    {historySearchQuery.trim() ? `No chats match "${historySearchQuery.trim()}".` : 'No chat history yet'}
                  </div>
                ) : (
                  <div className="p-2">
                    {currentChatDescriptor && !currentChatDescriptor.session ? (
                      <div className="mb-2 rounded-lg border border-primary/25 bg-primary/5">
                        <button
                          onClick={openCurrentChat}
                          className="w-full rounded-lg px-2 py-2 text-left"
                        >
                          <div className="flex items-start justify-between gap-2">
                            <p className="truncate text-sm font-medium text-foreground">
                              {currentChatDescriptor.title}
                            </p>
                            <span className="mt-1 h-2 w-2 shrink-0 rounded-full bg-primary" />
                          </div>
                          {currentChatDescriptor.summary ? (
                            <p className="truncate text-[11px] text-muted-foreground">
                              {currentChatDescriptor.summary}
                            </p>
                          ) : null}
                          <div className="mt-1 flex flex-wrap gap-1">
                            {currentChatDescriptor.tags.map((tag) => (
                              <span
                                key={tag}
                                className={cn('rounded-full border px-2 py-0.5 text-[10px]', getHistoryTagClass(tag))}
                              >
                                {tag}
                              </span>
                            ))}
                          </div>
                        </button>
                      </div>
                    ) : null}
                    {prioritizedHistorySessions.map((sessionItem) => {
                      const tags = getHistoryTags(sessionItem);
                      const isCurrent = currentChatDescriptor?.session?.id === sessionItem.id;
                      const sessionSummary = sessionItem.metadata?.summary?.trim();
                      const isCommunicationSession =
                        sessionItem.metadata?.operationType === 'slack' ||
                        sessionItem.metadata?.operationType === 'communication';
                      const isUnseen = (() => {
                        const seenAt = seenMap[sessionItem.id];
                        if (!seenAt) return true;
                        return new Date(sessionItem.updatedAt).getTime() > new Date(seenAt).getTime();
                      })();

                      return (
                        <div
                          key={sessionItem.id}
                          className={cn(
                            'group relative rounded-lg hover:bg-secondary/50',
                            isCurrent && 'bg-primary/5 ring-1 ring-primary/25'
                          )}
                        >
                          <button
                            onClick={() => openChatSession(sessionItem)}
                            className="w-full rounded-lg px-2 py-2 pr-9 text-left"
                          >
                            <div className="flex items-start justify-between gap-2">
                              <p className="truncate text-sm font-medium text-foreground">
                                {sessionItem.title || 'Conversation'}
                              </p>
                              {isUnseen ? <span className="mt-1 h-2 w-2 shrink-0 rounded-full bg-primary" /> : null}
                            </div>
                            {sessionSummary ? (
                              <p className="truncate text-[11px] text-muted-foreground">{sessionSummary}</p>
                            ) : null}
                            <p className="text-[10px] text-muted-foreground/80">
                              {new Date(sessionItem.updatedAt).toLocaleString()}
                            </p>
                            <div className="mt-1 flex flex-wrap gap-1">
                              {isCurrent ? (
                                <span className={cn('rounded-full border px-2 py-0.5 text-[10px]', getHistoryTagClass('Current chat'))}>
                                  {currentMode === 'chat' ? 'Current chat' : 'Recent chat'}
                                </span>
                              ) : null}
                              {tags.map((tag) => (
                                <span
                                  key={tag}
                                  className={cn('rounded-full border px-2 py-0.5 text-[10px]', getHistoryTagClass(tag))}
                                >
                                  {tag}
                                </span>
                              ))}
                            </div>
                          </button>

                          <button
                            type="button"
                            onClick={(event) => {
                              event.stopPropagation();
                              void deleteChatSession(sessionItem);
                            }}
                            className="absolute right-1.5 top-1.5 rounded-md p-1 text-muted-foreground opacity-0 transition-opacity hover:bg-destructive/10 hover:text-destructive group-hover:opacity-100"
                            aria-label={`Delete ${sessionItem.title || 'conversation'}`}
                            title={
                              isCommunicationSession
                                ? 'Delete conversation (also removes from server)'
                                : 'Delete conversation'
                            }
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      );
                    })}
                    {hasMoreBackend ? (
                      <button
                        type="button"
                        onClick={loadMoreHistory}
                        disabled={isLoadingMore}
                        className="mt-1 flex w-full items-center justify-center gap-2 rounded-lg border border-border bg-card px-2 py-2 text-[11px] font-medium text-muted-foreground transition-colors hover:bg-secondary/50 hover:text-foreground disabled:cursor-wait disabled:opacity-60"
                      >
                        {isLoadingMore ? (
                          <>
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            Loading…
                          </>
                        ) : (
                          'Load more chats'
                        )}
                      </button>
                    ) : null}
                  </div>
                )
              ) : loading ? (
                <div className="p-10 text-center text-muted-foreground">
                  <RefreshCw className="mx-auto mb-2 h-6 w-6 animate-spin" />
                  <p className="text-sm">Loading...</p>
                </div>
              ) : filteredNotifications.length === 0 ? (
                <div className="p-10 text-center text-muted-foreground">
                  <Bell className="mx-auto mb-2 h-8 w-8 opacity-50" />
                  <p className="text-sm">
                    {notificationSearchQuery.trim() ? `No notifications match "${notificationSearchQuery.trim()}".` : 'No notifications yet'}
                  </p>
                </div>
              ) : (
                <div className="divide-y divide-border">
                  {filteredNotifications.map((notification) => (
                    <div
                      key={notification.id}
                      className={cn(
                        'relative group w-full p-3 text-left transition-colors hover:bg-secondary/50 cursor-pointer',
                        !notification.is_read && 'bg-primary/5',
                        PRIORITY_COLORS[notification.priority]
                      )}
                      onClick={() => handleNotificationClick(notification)}
                    >
                      <button
                        onClick={(e) => deleteNotification(notification.id, e)}
                        className="absolute top-2 right-2 p-1 rounded-md opacity-0 group-hover:opacity-100 hover:bg-secondary transition-all text-muted-foreground hover:text-destructive"
                        title="Dismiss notification"
                        aria-label="Dismiss notification"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>

                      <div className="flex items-start gap-3 pr-6">
                        <div className="mt-0.5 flex h-8 w-8 items-center justify-center rounded-lg border border-border bg-secondary/40 shrink-0">
                          {NOTIFICATION_ICONS[notification.type] || <Bell className="h-4 w-4 text-muted-foreground" />}
                        </div>
                        <div className="flex-1 min-w-0">
                          <div className="flex items-center gap-2">
                            <p
                              className={cn(
                                'text-sm truncate',
                                !notification.is_read ? 'font-semibold text-foreground' : 'font-medium text-foreground'
                              )}
                            >
                              {notification.title}
                            </p>
                            {!notification.is_read && <span className="h-2 w-2 rounded-full bg-primary shrink-0" />}
                          </div>
                          {notification.message ? (
                            <p className="mt-0.5 line-clamp-2 text-xs text-muted-foreground">{notification.message}</p>
                          ) : null}
                          <p className="mt-1 text-[10px] text-muted-foreground">
                            {formatRelativeTime(notification.created_at)}
                          </p>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Agent Input Modal (notification-driven) */}
      <AnimatePresence>
        {showAgentInputModal && selectedContextRequest && (
          <>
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

            <motion.div
              initial={{ opacity: 0, scale: 0.95, y: 20 }}
              animate={{ opacity: 1, scale: 1, y: 0 }}
              exit={{ opacity: 0, scale: 0.95, y: 20 }}
              className="fixed inset-0 z-50 flex items-center justify-center p-4"
            >
              <div className="bg-card rounded-2xl shadow-2xl border border-border w-full max-w-lg overflow-hidden max-h-[90vh] overflow-y-auto">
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
