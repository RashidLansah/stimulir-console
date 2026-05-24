import {
  getChatMessagesKey,
  getChatSessionsKey,
  purgeLegacyChatStorage,
} from './chat-storage';

export interface ChatHistoryMeta {
  domain?: 'finance_ops' | 'engineering_ops' | 'growth_ops' | 'legal_ops' | 'setup' | string;
  threadType?: 'task_thread' | 'month_workspace' | 'setup_thread';
  modeContext?: 'swipe' | 'list' | 'kanban';
  monthKey?: string;
  taskCount?: number;
  operationType?: 'month_end_close' | 'reporting' | 'forecasting' | 'board_updates' | string;
  summary?: string;
  topicId?: string;
  businessProfileId?: string;
  scopeKey?: string;
  platformModelMode?: string;
}

export interface LocalChatHistorySession {
  id: string;
  mode: string;
  title: string;
  createdAt: string;
  updatedAt: string;
  messageCount: number;
  metadata?: ChatHistoryMeta;
}
const FINANCE_DOMAIN = 'finance_ops';
const ENGINEERING_DOMAIN = 'engineering_ops';
const GROWTH_DOMAIN = 'growth_ops';
const LEGAL_DOMAIN = 'legal_ops';
const ALL_CHAT_DOMAINS = [FINANCE_DOMAIN, ENGINEERING_DOMAIN, GROWTH_DOMAIN, LEGAL_DOMAIN] as const;
export const LOCAL_CHAT_HISTORY_CHANGED_EVENT = 'stimulir:chat-history-changed';

export function emitLocalChatHistoryChanged(): void {
  if (typeof window === 'undefined') return;
  window.dispatchEvent(new CustomEvent(LOCAL_CHAT_HISTORY_CHANGED_EVENT));
}

export function getAllowedChatDomains(input?: boolean | Array<'finance' | 'engineering' | 'growth' | 'legal'>): string[] {
  if (typeof input === 'undefined') {
    return [...ALL_CHAT_DOMAINS];
  }

  if (Array.isArray(input)) {
    const keys = new Set(input.map((value) => String(value).trim().toLowerCase()));
    if (keys.size === 0) {
      return [...ALL_CHAT_DOMAINS];
    }
    const domains: string[] = [];
    if (keys.has('finance')) domains.push(FINANCE_DOMAIN);
    if (keys.has('engineering')) domains.push(ENGINEERING_DOMAIN);
    if (keys.has('growth')) domains.push(GROWTH_DOMAIN);
    if (keys.has('legal')) domains.push(LEGAL_DOMAIN);
    return domains.length > 0 ? domains : [...ALL_CHAT_DOMAINS];
  }

  const isOverlord = Boolean(input);
  return isOverlord ? [FINANCE_DOMAIN, ENGINEERING_DOMAIN, GROWTH_DOMAIN, LEGAL_DOMAIN] : [FINANCE_DOMAIN];
}

export function getLocalChatHistorySessions(options?: { allowedDomains?: string[] }): LocalChatHistorySession[] {
  purgeLegacyChatStorage();
  try {
    const raw = localStorage.getItem(getChatSessionsKey());
    const parsed = raw ? (JSON.parse(raw) as LocalChatHistorySession[]) : [];
    const allowed = new Set(options?.allowedDomains?.length ? options.allowedDomains : [...ALL_CHAT_DOMAINS]);

    // History is restricted to explicitly allowed domains only.
    const scoped = parsed.filter((session) => allowed.has(session.metadata?.domain || ''));

    return [...scoped].sort(
      (a, b) => new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime()
    );
  } catch {
    return [];
  }
}

export function getLocalChatHistorySession(sessionId: string): LocalChatHistorySession | null {
  const targetSessionId = String(sessionId || '').trim();
  if (!targetSessionId) return null;
  return getLocalChatHistorySessions().find((session) => session.id === targetSessionId) || null;
}

export function getScopedLocalChatHistorySessions(options: {
  domain: string;
  topicId?: string;
  monthKey?: string;
  businessProfileId?: string | null;
  limit?: number;
}): LocalChatHistorySession[] {
  const targetDomain = String(options.domain || '').trim();
  const targetTopicId = String(options.topicId || '').trim();
  const targetMonthKey = String(options.monthKey || '').trim();
  const targetBusinessProfileId = String(options.businessProfileId || '').trim();

  const scoped = getLocalChatHistorySessions({
    allowedDomains: targetDomain ? [targetDomain] : undefined,
  }).filter((session) => {
    const metadata = session.metadata || {};
    if (targetDomain && metadata.domain !== targetDomain) return false;
    if (targetTopicId && metadata.topicId !== targetTopicId) return false;
    if (targetMonthKey && metadata.monthKey && metadata.monthKey !== targetMonthKey) return false;
    const sessionBusinessProfileId = String(metadata.businessProfileId || '').trim();
    if (targetBusinessProfileId && sessionBusinessProfileId && sessionBusinessProfileId !== targetBusinessProfileId) {
      return false;
    }
    return true;
  });

  if (typeof options.limit === 'number' && options.limit >= 0) {
    return scoped.slice(0, options.limit);
  }

  return scoped;
}

export function getLatestScopedLocalChatHistorySession(options: {
  domain: string;
  topicId?: string;
  monthKey?: string;
  businessProfileId?: string | null;
  platformModelMode?: string | null;
  scopeKey?: string;
}): LocalChatHistorySession | null {
  const targetPlatformModelMode = String(options.platformModelMode || '').trim();
  const targetScopeKey = String(options.scopeKey || '').trim();

  const sessions = getScopedLocalChatHistorySessions({
    domain: options.domain,
    topicId: options.topicId,
    monthKey: options.monthKey,
    businessProfileId: options.businessProfileId,
  }).filter((session) => {
    const metadata = session.metadata || {};
    const sessionPlatformModelMode = String(metadata.platformModelMode || 'llm_direct').trim();
    if (targetPlatformModelMode && sessionPlatformModelMode !== targetPlatformModelMode) {
      return false;
    }
    if (targetScopeKey && metadata.scopeKey && metadata.scopeKey !== targetScopeKey) {
      return false;
    }
    return true;
  });

  return sessions[0] || null;
}

export function getHistoryTags(session: LocalChatHistorySession): string[] {
  const tags: string[] = [];
  if (session.metadata?.threadType === 'task_thread') tags.push('Task Thread');
  if (session.metadata?.threadType === 'month_workspace') tags.push('Month Workspace');
  if (session.metadata?.threadType === 'setup_thread') tags.push('Setup Thread');
  if (session.metadata?.operationType) {
    const operationType = session.metadata.operationType;
    tags.push(operationType === 'slack' ? 'Slack' : operationType.replaceAll('_', ' '));
  }
  if (session.metadata?.modeContext) tags.push(session.metadata.modeContext);
  if (session.metadata?.monthKey) tags.push(session.metadata.monthKey);
  if (typeof session.metadata?.taskCount === 'number') tags.push(`${session.metadata.taskCount} tasks`);
  return tags;
}

export function getHistoryTagClass(tag: string): string {
  const normalized = tag.toLowerCase();

  if (normalized === 'task thread') return 'bg-blue-100 text-blue-700 border-blue-200';
  if (normalized === 'month workspace') return 'bg-emerald-100 text-emerald-700 border-emerald-200';
  if (normalized === 'setup thread') return 'bg-amber-100 text-amber-700 border-amber-200';
  if (normalized === 'swipe') return 'bg-indigo-100 text-indigo-700 border-indigo-200';
  if (normalized === 'list') return 'bg-violet-100 text-violet-700 border-violet-200';
  if (normalized === 'kanban') return 'bg-cyan-100 text-cyan-700 border-cyan-200';
  if (normalized === 'slack') return 'bg-emerald-100 text-emerald-700 border-emerald-200';
  if (normalized === 'month end close') return 'bg-amber-100 text-amber-700 border-amber-200';
  if (normalized === 'reporting') return 'bg-sky-100 text-sky-700 border-sky-200';
  if (normalized === 'forecasting') return 'bg-purple-100 text-purple-700 border-purple-200';
  if (normalized === 'board updates') return 'bg-rose-100 text-rose-700 border-rose-200';
  if (/^\d{4}-\d{2}$/.test(normalized)) return 'bg-slate-100 text-slate-700 border-slate-200';
  if (/\d+\s+tasks/.test(normalized)) return 'bg-orange-100 text-orange-700 border-orange-200';

  return 'bg-secondary text-muted-foreground border-border';
}

export function deleteLocalChatHistorySession(sessionId: string): void {
  try {
    const sessionsKey = getChatSessionsKey();
    const raw = localStorage.getItem(sessionsKey);
    const sessions = raw ? (JSON.parse(raw) as LocalChatHistorySession[]) : [];
    const nextSessions = sessions.filter((session) => session.id !== sessionId);
    localStorage.setItem(sessionsKey, JSON.stringify(nextSessions));
    const messagesKey = getChatMessagesKey(sessionId);
    localStorage.removeItem(messagesKey);
    try {
      sessionStorage.removeItem(messagesKey);
    } catch {
      // noop
    }
    emitLocalChatHistoryChanged();
  } catch {
    // noop
  }
}
