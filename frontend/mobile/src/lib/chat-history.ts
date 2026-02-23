import AsyncStorage from '@react-native-async-storage/async-storage';

import type { OpsDomain } from './ops-domain';
import type { ParsedArtifact } from './artifacts';

const STORAGE_KEY = 'stimulir:mobile_chat_history_v1';

export type ChatRole = 'user' | 'assistant' | 'system';

export type ChatMessage = {
  id: string;
  role: ChatRole;
  content: string;
  createdAt: string;
  artifacts?: ParsedArtifact[];
};

export type LocalChatSession = {
  id: string;
  opsDomain: OpsDomain;
  title: string;
  businessProfileId?: string | null;
  businessProfileName?: string | null;
  monthKey?: string;
  createdAt: string;
  updatedAt: string;
  messageCount: number;
  preview: string;
  messages: ChatMessage[];
};

type Persisted = { sessions: LocalChatSession[] };

function defaultState(): Persisted {
  return { sessions: [] };
}

async function readStore(): Promise<Persisted> {
  try {
    const raw = await AsyncStorage.getItem(STORAGE_KEY);
    if (!raw) return defaultState();
    const parsed = JSON.parse(raw) as Persisted;
    if (!Array.isArray(parsed.sessions)) return defaultState();
    return parsed;
  } catch {
    return defaultState();
  }
}

async function writeStore(next: Persisted): Promise<void> {
  try {
    await AsyncStorage.setItem(STORAGE_KEY, JSON.stringify(next));
  } catch {
    // ignore
  }
}

export async function listLocalChatSessions(
  domain?: OpsDomain,
  businessProfileId?: string | null,
  monthKey?: string
): Promise<LocalChatSession[]> {
  const store = await readStore();
  let base = domain ? store.sessions.filter((s) => s.opsDomain === domain) : store.sessions;
  if (businessProfileId) {
    const exactBusiness = base.filter((s) => s.businessProfileId === businessProfileId);
    base = exactBusiness.length > 0 ? exactBusiness : base.filter((s) => !s.businessProfileId);
  }
  if (monthKey) {
    const exactMonth = base.filter((s) => s.monthKey === monthKey);
    base = exactMonth.length > 0 ? exactMonth : base.filter((s) => !s.monthKey);
  }
  return [...base].sort((a, b) => +new Date(b.updatedAt) - +new Date(a.updatedAt));
}

export async function getLocalChatSession(id: string): Promise<LocalChatSession | null> {
  const store = await readStore();
  return store.sessions.find((s) => s.id === id) || null;
}

export async function upsertLocalChatSession(session: LocalChatSession): Promise<void> {
  const store = await readStore();
  const next = store.sessions.filter((s) => s.id !== session.id);
  next.push(session);
  await writeStore({ sessions: next });
}

export async function deleteLocalChatSession(id: string): Promise<void> {
  const store = await readStore();
  await writeStore({ sessions: store.sessions.filter((s) => s.id !== id) });
}

export function createEmptyChatSession(params: {
  id: string;
  opsDomain: OpsDomain;
  title: string;
  businessProfileId?: string | null;
  businessProfileName?: string | null;
  monthKey?: string;
}): LocalChatSession {
  const now = new Date().toISOString();
  return {
    id: params.id,
    opsDomain: params.opsDomain,
    title: params.title,
    businessProfileId: params.businessProfileId || null,
    businessProfileName: params.businessProfileName || null,
    monthKey: params.monthKey,
    createdAt: now,
    updatedAt: now,
    messageCount: 0,
    preview: '',
    messages: [],
  };
}

export function summarizeChatSession(session: LocalChatSession): LocalChatSession {
  const preview = session.messages
    .filter((m) => m.role !== 'system')
    .slice(-1)[0]?.content || '';
  return {
    ...session,
    messageCount: session.messages.filter((m) => m.role !== 'system').length,
    preview: preview.slice(0, 220),
    updatedAt: new Date().toISOString(),
  };
}
