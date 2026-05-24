import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Bell, Plus, Search, Trash2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import type { OpsDomain } from '../MobileOpsShell';
import { MobileSegmentedControl } from '../components/MobileSegmentedControl';
import {
  deleteLocalChatHistorySession,
  getAllowedChatDomains,
  getHistoryTagClass,
  getHistoryTags,
  getLocalChatHistorySessions,
  LOCAL_CHAT_HISTORY_CHANGED_EVENT,
  type LocalChatHistorySession,
} from '@/lib/agent-chat/history';
import { listNotificationsViaCapability } from '@/lib/api/notifications';
import { useBusiness } from '@/lib/business-context';
import { useMobileBasePath } from '../MobileNavContext';
import { useBusinessAiAccess } from '@/lib/hooks/useBusinessAiAccess';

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

type Tab = 'chats' | 'notifications';

interface Notification {
  id: string;
  type: string;
  title: string;
  message?: string;
  priority: string;
  task_id?: string;
  is_read: boolean;
  created_at: string;
}

type MobileInboxPersistedState = {
  tab?: Tab;
  domainFilter?: 'all' | 'finance_ops' | 'engineering_ops' | 'growth_ops' | 'legal_ops';
  search?: string;
};

type HistoryDomainFilter = 'all' | 'finance_ops' | 'engineering_ops' | 'growth_ops' | 'legal_ops';

const HISTORY_DOMAIN_OPTIONS: Array<{
  value: HistoryDomainFilter;
  label: string;
  domainKey?: 'finance_ops' | 'engineering_ops' | 'growth_ops' | 'legal_ops';
}> = [
  { value: 'all', label: 'All ops' },
  { value: 'finance_ops', label: 'Finance', domainKey: 'finance_ops' },
  { value: 'engineering_ops', label: 'Engineering', domainKey: 'engineering_ops' },
  { value: 'growth_ops', label: 'Growth', domainKey: 'growth_ops' },
  { value: 'legal_ops', label: 'Legal', domainKey: 'legal_ops' },
];

export function MobileInbox({ opsDomain }: { opsDomain: OpsDomain }) {
  const navigate = useNavigate();
  const basePath = useMobileBasePath();
  const { activeProfile } = useBusiness();
  const { availableWorkspaceDomains } = useBusinessAiAccess();
  const allowedDomains = useMemo(
    () => getAllowedChatDomains(availableWorkspaceDomains),
    [availableWorkspaceDomains]
  );

  const [tab, setTab] = useState<Tab>('chats');
  const [domainFilter, setDomainFilter] = useState<HistoryDomainFilter>('all');
  const [sessions, setSessions] = useState<LocalChatHistorySession[]>([]);
  const [search, setSearch] = useState('');

  const filteredSessions = useMemo(() => {
    const byDomain = domainFilter === 'all'
      ? sessions
      : sessions.filter((s) => s.metadata?.domain === domainFilter);
    const needle = search.trim().toLowerCase();
    if (!needle) return byDomain;
    return byDomain.filter((s) => (s.title || '').toLowerCase().includes(needle));
  }, [domainFilter, search, sessions]);

  // Notifications
  const [notifications, setNotifications] = useState<Notification[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [loadingNotifications, setLoadingNotifications] = useState(false);
  const inboxStateStorageKey = useMemo(
    () => `stimulir:mobile_inbox_state:v1:${opsDomain}:${activeProfile?.id || 'none'}`,
    [activeProfile?.id, opsDomain]
  );

  useEffect(() => {
    try {
      const raw = localStorage.getItem(inboxStateStorageKey);
      if (!raw) return;
      const parsed = JSON.parse(raw) as MobileInboxPersistedState;
      if (parsed.tab === 'chats' || parsed.tab === 'notifications') {
        setTab(parsed.tab);
      }
      if (
        parsed.domainFilter === 'all' ||
        parsed.domainFilter === 'finance_ops' ||
        parsed.domainFilter === 'engineering_ops' ||
        parsed.domainFilter === 'growth_ops' ||
        parsed.domainFilter === 'legal_ops'
      ) {
        setDomainFilter(parsed.domainFilter);
      }
      if (typeof parsed.search === 'string') {
        setSearch(parsed.search);
      }
    } catch {
      // ignore
    }
  }, [inboxStateStorageKey]);

  useEffect(() => {
    const next: MobileInboxPersistedState = { tab, domainFilter, search };
    try {
      localStorage.setItem(inboxStateStorageKey, JSON.stringify(next));
    } catch {
      // ignore
    }
  }, [domainFilter, inboxStateStorageKey, search, tab]);

  const fetchNotifications = useCallback(async () => {
    setLoadingNotifications(true);
    try {
      const response = await listNotificationsViaCapability({
        businessProfileId: activeProfile?.id,
        opsDomain,
        limit: 30,
      });
      setNotifications((response.notifications || []) as unknown as Notification[]);
      setUnreadCount(response.unreadCount || 0);
    } finally {
      setLoadingNotifications(false);
    }
  }, [activeProfile?.id, opsDomain]);

  // Reset filter if selected domain is no longer allowed
  useEffect(() => {
    if (domainFilter !== 'all' && !allowedDomains.includes(domainFilter)) {
      setDomainFilter('all');
    }
  }, [allowedDomains, domainFilter]);

  const refreshSessions = useCallback(() => {
    setSessions(getLocalChatHistorySessions({ allowedDomains }).slice(0, 80));
  }, [allowedDomains]);

  useEffect(() => {
    refreshSessions();
  }, [refreshSessions]);

  useEffect(() => {
    const handleHistoryChanged = () => refreshSessions();
    const handleStorage = (event: StorageEvent) => {
      const key = event.key || '';
      if (
        key === 'stimulir_chat_sessions' ||
        key.startsWith('stimulir_chat_sessions:') ||
        key.startsWith('stimulir_chat_messages_') ||
        key.startsWith('stimulir_chat_messages:')
      ) {
        refreshSessions();
      }
    };

    window.addEventListener(LOCAL_CHAT_HISTORY_CHANGED_EVENT, handleHistoryChanged);
    window.addEventListener('storage', handleStorage);
    return () => {
      window.removeEventListener(LOCAL_CHAT_HISTORY_CHANGED_EVENT, handleHistoryChanged);
      window.removeEventListener('storage', handleStorage);
    };
  }, [refreshSessions]);

  useEffect(() => {
    if (tab !== 'notifications') return;
    fetchNotifications().catch(() => undefined);
  }, [fetchNotifications, tab]);

  const listRef = useRef<HTMLDivElement | null>(null);

  const triggerNewChat = () => {
    navigate(`${basePath}/inbox/new?thread=workspace`);
  };

  return (
    <div className="flex h-full flex-col overflow-hidden pb-[calc(4rem+env(safe-area-inset-bottom))]">
      <header className="flex-shrink-0 border-b border-border bg-card px-3 pt-3 pb-2">
        <div className="flex items-center justify-between">
          <div>
            <div className="text-sm font-bold text-foreground">Inbox</div>
            <div className="text-xs text-muted-foreground">History and notifications</div>
          </div>
          <button
            type="button"
            onClick={triggerNewChat}
            className="inline-flex items-center gap-2 rounded-xl bg-primary px-3 py-2 text-sm font-bold text-primary-foreground"
          >
            <Plus className="h-4 w-4" />
            New chat
          </button>
        </div>

        <div className="mt-2 flex items-center gap-2">
          <MobileSegmentedControl<Tab>
            value={tab}
            onChange={setTab}
            items={[
              { value: 'chats', label: `Chats (${sessions.length})` },
              { value: 'notifications', label: `Notifications (${unreadCount})` },
            ]}
          />
        </div>

        {tab === 'chats' ? (
          <div className="mt-2 flex items-center gap-2">
            <div className="flex-1 flex items-center gap-2 rounded-xl border border-border bg-card px-3 py-2">
              <Search className="h-4 w-4 text-muted-foreground" />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search chats"
                className="w-full bg-transparent text-sm outline-none placeholder:text-muted-foreground"
              />
            </div>
            <select
              value={domainFilter}
              onChange={(e) => setDomainFilter(e.target.value as HistoryDomainFilter)}
              className="rounded-xl border border-border bg-card px-3 py-2 text-sm font-semibold"
            >
              {HISTORY_DOMAIN_OPTIONS.filter((option) =>
                !option.domainKey || allowedDomains.includes(option.domainKey)
              ).map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
              ))}
            </select>
          </div>
        ) : null}
      </header>

      <main
        ref={listRef}
        className="flex-1 min-h-0 overflow-y-auto px-3 py-3"
      >
        {tab === 'chats' ? (
          <div className="space-y-3">
            {filteredSessions.length === 0 ? (
              <div className="rounded-2xl border border-border bg-card p-4 text-sm text-muted-foreground">
                No chats yet.
              </div>
            ) : (
              filteredSessions.map((s) => {
                const tags = getHistoryTags(s);
                return (
                  <div key={s.id} className="rounded-2xl border border-border bg-card p-3 shadow-sm">
                    <div className="flex items-start justify-between gap-2">
                      <button
                        type="button"
                        onClick={() => navigate(`${basePath}/inbox/${s.id}`)}
                        className="min-w-0 flex-1 text-left"
                      >
                        <div className="min-w-0">
                          <div className="text-sm font-semibold text-foreground line-clamp-2">{s.title}</div>
                          <div className="mt-1 text-xs text-muted-foreground">
                            {formatRelativeTime(s.updatedAt)} · {s.messageCount} messages
                          </div>
                        </div>
                        {tags.length > 0 ? (
                          <div className="mt-2 flex flex-wrap gap-2">
                            {tags.slice(0, 5).map((t) => (
                              <span
                                key={t}
                                className={cn('rounded-full border px-2 py-0.5 text-[11px] font-semibold', getHistoryTagClass(t))}
                              >
                                {t}
                              </span>
                            ))}
                          </div>
                        ) : null}
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          deleteLocalChatHistorySession(s.id);
                          setSessions((prev) => prev.filter((x) => x.id !== s.id));
                        }}
                        className="rounded-xl border border-border bg-card p-2 text-muted-foreground hover:bg-secondary/60"
                        aria-label="Delete chat"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        ) : (
          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <div className="text-sm font-bold">Notifications</div>
              <button
                type="button"
                onClick={fetchNotifications}
                className="inline-flex items-center gap-2 rounded-xl border border-border bg-card px-3 py-2 text-sm font-semibold"
              >
                <Bell className="h-4 w-4" />
                Refresh
              </button>
            </div>
            {loadingNotifications ? (
              <div className="text-sm text-muted-foreground">Loading…</div>
            ) : notifications.length === 0 ? (
              <div className="rounded-2xl border border-border bg-card p-4 text-sm text-muted-foreground">No notifications.</div>
            ) : (
              notifications.map((n) => (
                <div key={n.id} className={cn('rounded-2xl border border-border bg-card p-3 shadow-sm', !n.is_read && 'ring-1 ring-primary/20')}>
                  <div className="flex items-start gap-3">
                    <div className={cn('mt-0.5 h-2 w-2 rounded-full', !n.is_read ? 'bg-primary' : 'bg-muted-foreground/40')} />
                    <div className="min-w-0 flex-1">
                      <div className="text-sm font-semibold text-foreground">{n.title}</div>
                      {n.message ? <div className="mt-1 text-xs text-muted-foreground">{n.message}</div> : null}
                      <div className="mt-2 text-[11px] text-muted-foreground">{formatRelativeTime(n.created_at)}</div>
                      {n.task_id ? (
                        <button
                          type="button"
                          onClick={() => navigate(`${basePath}/task/${n.task_id}`)}
                          className="mt-2 inline-flex rounded-xl border border-border bg-card px-3 py-1.5 text-xs font-semibold hover:bg-secondary/60"
                        >
                          Open task
                        </button>
                      ) : null}
                    </div>
                  </div>
                </div>
              ))
            )}
          </div>
        )}
      </main>
    </div>
  );
}
