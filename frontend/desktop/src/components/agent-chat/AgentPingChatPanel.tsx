import { useEffect, useState } from 'react';
import {
  agentPingChatApi,
  type AgentPingMessage,
  type AgentPingSession,
} from '@/lib/api/agent-ping-chat';

export function AgentPingChatPanel() {
  const [sessions, setSessions] = useState<AgentPingSession[]>([]);
  const [activeSession, setActiveSession] = useState<AgentPingSession | null>(null);
  const [messages, setMessages] = useState<AgentPingMessage[]>([]);
  const [input, setInput] = useState('');

  useEffect(() => {
    const load = async () => {
      const list = await agentPingChatApi.listSessions();
      setSessions(list);
      if (!activeSession && list.length) {
        setActiveSession(list[0]);
      }
    };
    load();
  }, [activeSession]);

  useEffect(() => {
    if (!activeSession) return;
    const load = async () => {
      const list = await agentPingChatApi.getMessages(activeSession.session_key);
      setMessages(list);
    };
    load();
  }, [activeSession]);

  const onSend = async () => {
    if (!activeSession || !input.trim()) return;
    await agentPingChatApi.sendMessage(activeSession.session_key, input.trim());
    setInput('');
    const list = await agentPingChatApi.getMessages(activeSession.session_key);
    setMessages(list);
  };

  const sessionLabel = (session: AgentPingSession) => {
    const route = session.last_route || {};
    const channel = route.channel || 'channel';
    const peer = route.peer_id || session.session_key;
    return `${channel}: ${peer}`;
  };

  return (
    <div className="flex h-full w-full gap-4">
      <div className="w-64 border border-border rounded-md p-3 overflow-auto">
        <div className="text-sm font-semibold mb-2">Channels</div>
        <div className="space-y-2">
          {sessions.map((session) => (
            <button
              key={session.session_key}
              className={`w-full text-left text-sm px-2 py-1 rounded ${
                activeSession?.session_key === session.session_key ? 'bg-muted' : 'hover:bg-muted/50'
              }`}
              onClick={() => setActiveSession(session)}
            >
              {sessionLabel(session)}
            </button>
          ))}
        </div>
      </div>
      <div className="flex-1 flex flex-col border border-border rounded-md p-3">
        <div className="flex-1 overflow-auto space-y-3">
          {messages
            .slice()
            .reverse()
            .map((msg) => (
              <div key={msg.id} className={`text-sm ${msg.direction === 'outbound' ? 'text-right' : ''}`}>
                <div className="text-xs text-muted-foreground">{msg.direction}</div>
                <div>{msg.content}</div>
              </div>
            ))}
        </div>
        <div className="pt-2 flex gap-2">
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Reply..."
            className="flex-1 rounded-md border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary/30"
          />
          <button
            onClick={onSend}
            className="rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:bg-primary/90"
          >
            Send
          </button>
        </div>
      </div>
    </div>
  );
}
