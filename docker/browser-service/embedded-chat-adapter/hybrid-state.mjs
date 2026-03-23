import { createMemoryState } from "@chat-adapter/state-memory";

const SLACK_INSTALL_PREFIX = "slack:installation:";

function normalizeAccountKey(key) {
  return String(key || "").trim().toLowerCase();
}

function createHeaders(token) {
  const headers = {
    "content-type": "application/json",
  };
  if (token) {
    headers["X-Agent-Ping-Token"] = token;
  }
  return headers;
}

export function createHybridState({
  backendBaseUrl,
  token,
  logger = console,
}) {
  const memory = createMemoryState();
  const baseUrl = String(backendBaseUrl || "").replace(/\/$/, "");

  async function fetchSlackInstallation(teamId) {
    const accountKey = normalizeAccountKey(teamId);
    if (!accountKey || !baseUrl) {
      return null;
    }
    const response = await fetch(
      `${baseUrl}/api/v1/agent-ping/internal/communication/channel-state/slack/${encodeURIComponent(accountKey)}`,
      {
        method: "GET",
        headers: token ? { "X-Agent-Ping-Token": token } : {},
      }
    );
    if (!response.ok) {
      logger.warn?.("Failed to fetch Slack installation state", {
        teamId: accountKey,
        status: response.status,
      });
      return null;
    }
    const payload = await response.json();
    return payload?.state || null;
  }

  async function saveSlackInstallation(teamId, installation) {
    const accountKey = normalizeAccountKey(teamId);
    if (!accountKey || !baseUrl) {
      return;
    }
    const metadata = {
      team_id: accountKey,
      team_name: installation?.teamName || null,
    };
    const response = await fetch(
      `${baseUrl}/api/v1/agent-ping/internal/communication/channel-state/slack/${encodeURIComponent(accountKey)}`,
      {
        method: "PUT",
        headers: createHeaders(token),
        body: JSON.stringify({
          state: installation || null,
          metadata,
          status: installation?.botToken ? "connected" : "disconnected",
          connected_identity: installation?.botUserId || null,
          linked_at: installation?.botToken ? new Date().toISOString() : null,
          disconnected_at: installation?.botToken ? null : new Date().toISOString(),
          last_error: null,
        }),
      }
    );
    if (!response.ok) {
      throw new Error(`Failed to persist Slack installation (${response.status})`);
    }
  }

  async function deleteSlackInstallation(teamId) {
    const accountKey = normalizeAccountKey(teamId);
    if (!accountKey || !baseUrl) {
      return;
    }
    const response = await fetch(
      `${baseUrl}/api/v1/agent-ping/internal/communication/channel-state/slack/${encodeURIComponent(accountKey)}`,
      {
        method: "DELETE",
        headers: token ? { "X-Agent-Ping-Token": token } : {},
      }
    );
    if (!response.ok) {
      throw new Error(`Failed to delete Slack installation (${response.status})`);
    }
  }

  function slackInstallTeamId(key) {
    if (!String(key || "").startsWith(SLACK_INSTALL_PREFIX)) {
      return null;
    }
    return normalizeAccountKey(String(key).slice(SLACK_INSTALL_PREFIX.length));
  }

  return {
    async connect() {
      await memory.connect();
    },
    async disconnect() {
      await memory.disconnect();
    },
    async acquireLock(threadId, ttlMs) {
      return memory.acquireLock(threadId, ttlMs);
    },
    async appendToList(key, value, options) {
      return memory.appendToList(key, value, options);
    },
    async delete(key) {
      const teamId = slackInstallTeamId(key);
      if (teamId) {
        return deleteSlackInstallation(teamId);
      }
      return memory.delete(key);
    },
    async extendLock(lock, ttlMs) {
      return memory.extendLock(lock, ttlMs);
    },
    async forceReleaseLock(threadId) {
      return memory.forceReleaseLock(threadId);
    },
    async get(key) {
      const teamId = slackInstallTeamId(key);
      if (teamId) {
        return fetchSlackInstallation(teamId);
      }
      return memory.get(key);
    },
    async getList(key) {
      return memory.getList(key);
    },
    async isSubscribed(threadId) {
      return memory.isSubscribed(threadId);
    },
    async releaseLock(lock) {
      return memory.releaseLock(lock);
    },
    async set(key, value, ttlMs) {
      const teamId = slackInstallTeamId(key);
      if (teamId) {
        return saveSlackInstallation(teamId, value);
      }
      return memory.set(key, value, ttlMs);
    },
    async setIfNotExists(key, value, ttlMs) {
      const teamId = slackInstallTeamId(key);
      if (teamId) {
        const existing = await fetchSlackInstallation(teamId);
        if (existing) {
          return false;
        }
        await saveSlackInstallation(teamId, value);
        return true;
      }
      return memory.setIfNotExists(key, value, ttlMs);
    },
    async subscribe(threadId) {
      return memory.subscribe(threadId);
    },
    async unsubscribe(threadId) {
      return memory.unsubscribe(threadId);
    },
  };
}
