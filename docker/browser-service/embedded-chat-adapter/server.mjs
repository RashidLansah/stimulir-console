import { AsyncLocalStorage } from "node:async_hooks";
import { Buffer } from "node:buffer";
import { createServer } from "node:http";
import { randomUUID } from "node:crypto";

import { createSlackAdapter } from "@chat-adapter/slack";
import { createTeamsAdapter } from "@chat-adapter/teams";
import { createTelegramAdapter } from "@chat-adapter/telegram";
import { createWhatsAppAdapter } from "@chat-adapter/whatsapp";
import { Chat, Card, CardText, Section, Fields, Field, Divider } from "chat";
import { createWhatsAppBaileysRuntime } from "./whatsapp-baileys.mjs";
import { createHybridState } from "./hybrid-state.mjs";

const HOST = process.env.CHAT_ADAPTER_HOST || "127.0.0.1";
const PORT = Number(process.env.CHAT_ADAPTER_PORT || "8092");
const PUBLIC_BASE_URL = `http://${HOST}:${PORT}`;
const BOT_NAME = process.env.CHAT_ADAPTER_BOT_NAME || "agent-ping";
const MEDIA_TTL_MS = Number(process.env.CHAT_ADAPTER_MEDIA_TTL_MS || "900000");
const WHATSAPP_PROVIDER_MODE = (process.env.WHATSAPP_PROVIDER_MODE || "").trim().toLowerCase();

const requestContext = new AsyncLocalStorage();
const mediaCache = new Map();

function hasSlackConfig() {
  const hasSigningSecret = Boolean(process.env.SLACK_SIGNING_SECRET);
  const hasSingleWorkspaceToken = Boolean(process.env.SLACK_BOT_TOKEN);
  const hasOAuthClient =
    Boolean(process.env.SLACK_CLIENT_ID) &&
    Boolean(process.env.SLACK_CLIENT_SECRET);
  return hasSigningSecret && (hasSingleWorkspaceToken || hasOAuthClient);
}

function hasTelegramConfig() {
  return Boolean(process.env.TELEGRAM_BOT_TOKEN);
}

function hasWhatsAppConfig() {
  if (WHATSAPP_PROVIDER_MODE === "baileys") {
    return true;
  }
  return Boolean(
    process.env.WHATSAPP_ACCESS_TOKEN &&
      process.env.WHATSAPP_APP_SECRET &&
      process.env.WHATSAPP_PHONE_NUMBER_ID &&
      process.env.WHATSAPP_VERIFY_TOKEN
  );
}

function storeEphemeralMedia({ data, mimeType, name, size }) {
  const mediaId = randomUUID();
  mediaCache.set(mediaId, {
    data: data ?? null,
    expiresAt: Date.now() + MEDIA_TTL_MS,
    fetchData: null,
    mimeType: mimeType || "application/octet-stream",
    name: name || "file",
    size: size ?? null,
  });
  return {
    id: mediaId,
    url: `${PUBLIC_BASE_URL}/internal/media/${mediaId}`,
    mime_type: mimeType || null,
    filename: name || null,
    size: size ?? null,
  };
}

function hasTeamsConfig() {
  const hasIdentity = Boolean(process.env.TEAMS_APP_ID);
  const hasAuth =
    Boolean(process.env.TEAMS_APP_PASSWORD) ||
    Boolean(process.env.TEAMS_CERTIFICATE_PRIVATE_KEY) ||
    Boolean(process.env.TEAMS_FEDERATED_CLIENT_ID);
  return hasIdentity && hasAuth;
}

function normalizeTelegramUsername(value) {
  const trimmed = String(value || "").trim();
  if (!trimmed) {
    return null;
  }
  return trimmed.startsWith("@") ? trimmed : `@${trimmed}`;
}

function buildChannelIdentities() {
  const whatsappStatus = whatsappBaileys?.isConfigured() ? whatsappBaileys.getStatus() : null;
  const whatsappNumber =
    String(whatsappStatus?.business_number || "").trim() ||
    String(process.env.WHATSAPP_BUSINESS_NUMBER || "").trim() ||
    null;
  const whatsappLinkedValue =
    String(whatsappStatus?.self_e164 || whatsappStatus?.self_jid || "").trim() || null;
  const teamsAppId = String(process.env.TEAMS_APP_ID || "").trim() || null;
  const teamsTenantId = String(process.env.TEAMS_APP_TENANT_ID || "").trim() || null;
  const teamsInstallUrl = teamsAppId
    ? `https://teams.microsoft.com/l/app/${encodeURIComponent(teamsAppId)}${
        teamsTenantId ? `?tenantId=${encodeURIComponent(teamsTenantId)}` : ""
      }`
    : null;

  return {
    slack: {
      provider: "slack",
      label: "Slack username",
      value: String(process.env.SLACK_BOT_DISPLAY_NAME || "stimulir").trim() || null,
      configured: hasSlackConfig(),
    },
    teams: {
      provider: "teams",
      label: "Teams app",
      value: String(process.env.TEAMS_BOT_DISPLAY_NAME || "stimulir").trim() || null,
      configured: teamsAppId ? true : undefined,
      app_id: teamsAppId,
      tenant_id: teamsTenantId,
      install_url: teamsInstallUrl,
    },
    telegram: {
      provider: "telegram",
      label: "Stimulir username",
      value: normalizeTelegramUsername(process.env.TELEGRAM_BOT_USERNAME || "stimulirbot"),
      configured: hasTelegramConfig(),
    },
    whatsapp: {
      provider: "whatsapp",
      label: "Stimulir number",
      value: whatsappNumber,
      linked_label: "Linked device",
      linked_value: whatsappLinkedValue,
      configured: hasWhatsAppConfig(),
    },
  };
}

const configuredAdapters = {};

let slackAdapter;
if (hasSlackConfig()) {
  const slackOAuthEnabled =
    Boolean(process.env.SLACK_CLIENT_ID) &&
    Boolean(process.env.SLACK_CLIENT_SECRET);
  slackAdapter = slackOAuthEnabled
    ? createSlackAdapter({
        signingSecret: process.env.SLACK_SIGNING_SECRET,
        clientId: process.env.SLACK_CLIENT_ID,
        clientSecret: process.env.SLACK_CLIENT_SECRET,
        userName: BOT_NAME,
      })
    : createSlackAdapter();
  configuredAdapters.slack = slackAdapter;
}

let telegramAdapter;
if (hasTelegramConfig()) {
  telegramAdapter = createTelegramAdapter({
    mode: process.env.TELEGRAM_ADAPTER_MODE || "webhook",
  });
  configuredAdapters.telegram = telegramAdapter;
}

let whatsappAdapter;
let whatsappBaileys;
if (WHATSAPP_PROVIDER_MODE === "baileys") {
  whatsappBaileys = createWhatsAppBaileysRuntime({
    storeMedia: storeEphemeralMedia,
  });
} else if (hasWhatsAppConfig()) {
  whatsappAdapter = createWhatsAppAdapter();
  configuredAdapters.whatsapp = whatsappAdapter;
}

let teamsAdapter;
if (hasTeamsConfig()) {
  const appType = process.env.TEAMS_APP_TYPE;
  teamsAdapter = createTeamsAdapter(
    appType ? { appType } : undefined
  );
  configuredAdapters.teams = teamsAdapter;
}

const bot = new Chat({
  userName: BOT_NAME,
  adapters: configuredAdapters,
  state: createHybridState({
    backendBaseUrl: process.env.STIMULIR_BACKEND_INTERNAL_BASE_URL,
    token: process.env.AGENT_PING_TOKEN,
    logger: console,
  }),
});

function currentCaptureStore() {
  return requestContext.getStore();
}

function cleanupMediaCache() {
  const now = Date.now();
  for (const [id, entry] of mediaCache.entries()) {
    if (entry.expiresAt <= now) {
      mediaCache.delete(id);
    }
  }
}

function inferAttachmentType(mimeType) {
  if (typeof mimeType !== "string") {
    return "file";
  }
  if (mimeType.startsWith("image/")) {
    return "image";
  }
  if (mimeType.startsWith("video/")) {
    return "video";
  }
  if (mimeType.startsWith("audio/")) {
    return "audio";
  }
  return "file";
}

function extractSlackTeamId(rawPayload) {
  try {
    const parsed =
      typeof rawPayload?.body === "string" && rawPayload.body.trim()
        ? JSON.parse(rawPayload.body)
        : null;
    return (
      parsed?.team_id ||
      parsed?.authorizations?.[0]?.team_id ||
      parsed?.event?.team ||
      null
    );
  } catch {
    return null;
  }
}

/**
 * Convert a Slack-style blocks array into a Chat SDK Card element.
 * The Card renders as Block Kit on Slack, Adaptive Cards on Teams, etc.
 */
function blocksToCard(blocks, fallbackText) {
  let title = "";
  const children = [];

  for (const block of blocks) {
    switch (block.type) {
      case "header":
        title = block.text?.text || "";
        break;
      case "section":
        if (block.fields) {
          children.push(
            Fields(
              block.fields
                .filter((f) => f.type === "mrkdwn" || f.type === "plain_text")
                .map((f) => {
                  const raw = f.text || "";
                  const match = raw.match(/^\*(.+?):\*\n(.+)$/s);
                  if (match) return Field({ label: match[1], value: match[2] });
                  return Field({ label: "", value: raw });
                })
            )
          );
        } else if (block.text) {
          children.push(
            Section([CardText(block.text.text || "", { style: "plain" })])
          );
        }
        break;
      case "divider":
        children.push(Divider());
        break;
      case "context":
        if (Array.isArray(block.elements)) {
          const contextText = block.elements
            .map((el) => el.text || "")
            .filter(Boolean)
            .join(" · ");
          if (contextText) {
            children.push(
              Section([CardText(contextText, { style: "muted" })])
            );
          }
        }
        break;
    }
  }

  return Card({
    title: title || undefined,
    children,
    fallbackText: fallbackText || title || "Card message",
  });
}

function buildMessagePayload(text, attachments) {
  if (attachments.length === 0) {
    return text ?? "";
  }
  return {
    raw: text ?? "",
    attachments: attachments.map((attachment) => ({
      type: inferAttachmentType(attachment.mime_type),
      url: attachment.url,
      name: attachment.filename ?? undefined,
      mimeType: attachment.mime_type ?? undefined,
      size: attachment.size ?? undefined,
    })),
  };
}

function normalizeThreadRoute(channel, thread) {
  switch (channel) {
    case "slack": {
      const decoded = slackAdapter.decodeThreadId(thread.id);
      return {
        accountId: null,
        peerId: decoded.channel,
        peerKind: thread.isDM ? "dm" : "channel",
        threadId: thread.isDM ? null : thread.id,
      };
    }
    case "telegram": {
      const decoded = telegramAdapter.decodeThreadId(thread.id);
      return {
        accountId: null,
        peerId: decoded.chatId,
        peerKind: thread.isDM ? "dm" : "channel",
        threadId: thread.id,
      };
    }
    case "whatsapp": {
      const decoded = whatsappAdapter.decodeThreadId(thread.id);
      return {
        accountId: decoded.phoneNumberId,
        peerId: decoded.userWaId,
        peerKind: "dm",
        threadId: thread.id,
      };
    }
    case "teams": {
      const decoded = teamsAdapter.decodeThreadId(thread.id);
      return {
        accountId: decoded.serviceUrl,
        peerId: decoded.conversationId,
        peerKind: thread.isDM ? "dm" : "channel",
        threadId: thread.id,
      };
    }
    default:
      return {
        accountId: null,
        peerId: thread.channelId,
        peerKind: thread.isDM ? "dm" : "channel",
        threadId: thread.id,
      };
  }
}

async function serializeAttachment(attachment) {
  if (attachment.fetchData || attachment.data) {
    const mediaId = randomUUID();
    mediaCache.set(mediaId, {
      data: attachment.data ?? null,
      expiresAt: Date.now() + MEDIA_TTL_MS,
      fetchData: attachment.fetchData ?? null,
      mimeType: attachment.mimeType ?? "application/octet-stream",
      name: attachment.name ?? "file",
      size: attachment.size ?? null,
    });
    return {
      id: mediaId,
      url: `${PUBLIC_BASE_URL}/internal/media/${mediaId}`,
      mime_type: attachment.mimeType ?? null,
      filename: attachment.name ?? null,
      size: attachment.size ?? null,
    };
  }

  if (!attachment.url) {
    return null;
  }

  return {
    id: null,
    url: attachment.url,
    mime_type: attachment.mimeType ?? null,
    filename: attachment.name ?? null,
    size: attachment.size ?? null,
  };
}

async function captureInboundMessage(thread, message) {
  if (message.author?.isMe) {
    return;
  }

  const store = currentCaptureStore();
  if (!store) {
    return;
  }

  const channel = thread.adapter.name;
  const dedupeKey = `${channel}:${message.id}`;
  if (store.ids.has(dedupeKey)) {
    return;
  }
  store.ids.add(dedupeKey);

  const route = normalizeThreadRoute(channel, thread);
  if (channel === "slack" && !route.accountId) {
    route.accountId = extractSlackTeamId(store.rawPayload);
  }
  const attachments = [];
  for (const attachment of message.attachments || []) {
    const normalized = await serializeAttachment(attachment);
    if (normalized) {
      attachments.push(normalized);
    }
  }

  store.messages.push({
    inbound_id: message.id || randomUUID(),
    channel,
    account_id: route.accountId,
    peer_id: route.peerId,
    peer_kind: route.peerKind,
    thread_id: route.threadId,
    message_id: message.id || null,
    sender_name:
      message.author?.fullName ||
      message.author?.userName ||
      null,
    text: message.text ?? null,
    attachments,
    timestamp: message.metadata?.dateSent
      ? message.metadata.dateSent.toISOString()
      : null,
  });
}

bot.onDirectMessage(async (thread, message) => {
  await captureInboundMessage(thread, message);
});

bot.onNewMention(async (thread, message) => {
  await captureInboundMessage(thread, message);
});

bot.onNewMessage(/^[\s\S]*$/, async (thread, message) => {
  await captureInboundMessage(thread, message);
});

bot.onSubscribedMessage(async (thread, message) => {
  await captureInboundMessage(thread, message);
});

await bot.initialize();
if (whatsappBaileys?.isConfigured()) {
  void whatsappBaileys.initialize();
}

function jsonResponse(response, status = 200) {
  const body = JSON.stringify(response);
  return new Response(body, {
    status,
    headers: {
      "content-type": "application/json",
    },
  });
}

async function readBody(req) {
  const chunks = [];
  for await (const chunk of req) {
    chunks.push(chunk);
  }
  return Buffer.concat(chunks).toString("utf-8");
}

function buildRequestUrl(pathname, rawQuery) {
  if (rawQuery) {
    return `${PUBLIC_BASE_URL}${pathname}?${rawQuery}`;
  }
  return `${PUBLIC_BASE_URL}${pathname}`;
}

async function handleAdapterIngest(channel, payload) {
  if (channel === "whatsapp" && whatsappBaileys?.isConfigured()) {
    return jsonResponse({
      body: JSON.stringify({ provider: "baileys", status: "ignored" }),
      content_type: "application/json",
      messages: [],
      status: 202,
    });
  }

  const adapter = configuredAdapters[channel];
  if (!adapter) {
    return jsonResponse({ error: `adapter not configured for ${channel}` }, 404);
  }

  const headers = new Headers();
  for (const header of payload.headers || []) {
    headers.append(header.name, header.value);
  }

  const request = new Request(buildRequestUrl(payload.path, payload.query), {
    method: payload.method,
    headers,
    body:
      payload.method === "GET" || payload.method === "HEAD"
        ? undefined
        : payload.body || "",
  });

  const store = { ids: new Set(), messages: [], rawPayload: payload };
  const response = await requestContext.run(store, async () => {
    if (channel === "whatsapp") {
      return whatsappAdapter.handleWebhook(request);
    }

    const handler = bot.webhooks[channel];
    if (typeof handler !== "function") {
      return new Response("Not Found", { status: 404 });
    }
    return handler(request);
  });

  const body = await response.text();
  return jsonResponse({
    body,
    content_type: response.headers.get("content-type"),
    messages: store.messages,
    status: response.status,
  });
}

async function deriveThreadId(channel, payload) {
  switch (channel) {
    case "slack":
      if (!payload.peer_id) {
        return null;
      }
      if (payload.reply_to) {
        return slackAdapter.encodeThreadId({
          channel: payload.peer_id,
          threadTs: payload.reply_to,
        });
      }
      return `slack:${payload.peer_id}`;
    case "telegram":
      if (!payload.peer_id) {
        return null;
      }
      return telegramAdapter.encodeThreadId({
        chatId: payload.peer_id,
      });
    case "whatsapp": {
      if (!whatsappAdapter) {
        return payload.thread_id || null;
      }
      const phoneNumberId =
        payload.account_id || process.env.WHATSAPP_PHONE_NUMBER_ID || null;
      if (!(phoneNumberId && payload.peer_id)) {
        return null;
      }
      return whatsappAdapter.encodeThreadId({
        phoneNumberId,
        userWaId: payload.peer_id,
      });
    }
    case "teams":
      if (payload.account_id && payload.peer_id) {
        return teamsAdapter.encodeThreadId({
          conversationId: payload.peer_id,
          serviceUrl: payload.account_id,
        });
      }
      if (payload.peer_id && typeof teamsAdapter.openDM === "function") {
        return teamsAdapter.openDM(payload.peer_id);
      }
      return null;
    default:
      return null;
  }
}

async function handleAdapterSend(channel, payload) {
  if (channel === "whatsapp" && whatsappBaileys?.isConfigured()) {
    return jsonResponse(await whatsappBaileys.send(payload));
  }

  const adapter = configuredAdapters[channel];
  if (!adapter) {
    return jsonResponse({ error: `adapter not configured for ${channel}` }, 404);
  }

  const threadId = payload.thread_id || (await deriveThreadId(channel, payload));
  if (!threadId) {
    return jsonResponse({ error: `unable to resolve thread for ${channel}` }, 400);
  }

  // Rich card messages: convert blocks payload to Chat SDK Card for cross-platform rendering
  if (Array.isArray(payload.blocks) && payload.blocks.length > 0) {
    const card = blocksToCard(payload.blocks, payload.text);
    let sent;
    if (channel === "slack" && payload.account_id) {
      const installation = await slackAdapter.getInstallation(payload.account_id);
      if (installation?.botToken) {
        sent = await slackAdapter.withBotToken(installation.botToken, () =>
          adapter.postMessage(threadId, card)
        );
      } else if (!process.env.SLACK_BOT_TOKEN) {
        return jsonResponse(
          { error: `no slack installation token found for team ${payload.account_id}` },
          400
        );
      } else {
        sent = await adapter.postMessage(threadId, card);
      }
    } else {
      sent = await adapter.postMessage(threadId, card);
    }
    return jsonResponse({ message_id: sent.id || null });
  }

  const message = buildMessagePayload(payload.text ?? null, payload.attachments || []);
  let sent;
  if (channel === "slack" && payload.account_id) {
    const installation = await slackAdapter.getInstallation(payload.account_id);
    if (installation?.botToken) {
      sent = await slackAdapter.withBotToken(installation.botToken, () =>
        adapter.postMessage(threadId, message)
      );
    } else if (!process.env.SLACK_BOT_TOKEN) {
      return jsonResponse(
        { error: `no slack installation token found for team ${payload.account_id}` },
        400
      );
    } else {
      sent = await adapter.postMessage(threadId, message);
    }
  } else {
    sent = await adapter.postMessage(threadId, message);
  }
  return jsonResponse({ message_id: sent.id || null });
}

async function handleMediaRequest(mediaId) {
  cleanupMediaCache();
  const entry = mediaCache.get(mediaId);
  if (!entry) {
    return new Response("Not Found", { status: 404 });
  }

  try {
    let data = entry.data;
    if (!data && entry.fetchData) {
      data = await entry.fetchData();
    }

    if (!data) {
      return new Response("Not Found", { status: 404 });
    }

    const body =
      data instanceof Blob
        ? Buffer.from(await data.arrayBuffer())
        : Buffer.isBuffer(data)
          ? data
          : Buffer.from(data);

    return new Response(body, {
      status: 200,
      headers: {
        "content-type": entry.mimeType || "application/octet-stream",
        "content-disposition": `inline; filename="${entry.name || "file"}"`,
      },
    });
  } finally {
    mediaCache.delete(mediaId);
  }
}

const server = createServer(async (req, res) => {
  cleanupMediaCache();

  try {
    const url = new URL(req.url || "/", PUBLIC_BASE_URL);

    if (req.method === "GET" && url.pathname === "/health") {
      const body = JSON.stringify({
        adapters: Object.keys(configuredAdapters),
        whatsapp_baileys: whatsappBaileys?.isConfigured()
          ? whatsappBaileys.getStatus()
          : null,
        whatsapp_provider_mode: WHATSAPP_PROVIDER_MODE || "cloud",
        status: "ok",
      });
      res.writeHead(200, { "content-type": "application/json" });
      res.end(body);
      return;
    }

    if (req.method === "GET" && url.pathname === "/internal/whatsapp/status") {
      if (!whatsappBaileys?.isConfigured()) {
        res.writeHead(404, { "content-type": "application/json" });
        res.end(JSON.stringify({ error: "whatsapp baileys runtime not configured" }));
        return;
      }
      res.writeHead(200, { "content-type": "application/json" });
      res.end(JSON.stringify(whatsappBaileys.getStatus()));
      return;
    }

    if (req.method === "GET" && url.pathname === "/internal/identities") {
      res.writeHead(200, { "content-type": "application/json" });
      res.end(JSON.stringify(buildChannelIdentities()));
      return;
    }

    if (req.method === "GET" && url.pathname.startsWith("/internal/media/")) {
      const mediaId = url.pathname.split("/").pop();
      const response = await handleMediaRequest(mediaId);
      res.writeHead(response.status, Object.fromEntries(response.headers.entries()));
      const body = Buffer.from(await response.arrayBuffer());
      res.end(body);
      return;
    }

    if (req.method !== "POST") {
      res.writeHead(404, { "content-type": "application/json" });
      res.end(JSON.stringify({ error: "not found" }));
      return;
    }

    const body = await readBody(req);
    const payload = body ? JSON.parse(body) : {};
    let response;

    const ingestMatch = url.pathname.match(/^\/internal\/adapters\/([^/]+)\/ingest$/);
    if (ingestMatch) {
      response = await handleAdapterIngest(ingestMatch[1], payload);
    } else if (url.pathname === "/internal/whatsapp/link") {
      if (!whatsappBaileys?.isConfigured()) {
        response = jsonResponse({ error: "whatsapp baileys runtime not configured" }, 404);
      } else {
        response = jsonResponse(
          await whatsappBaileys.startLink({ force: Boolean(payload.force) })
        );
      }
    } else if (url.pathname === "/internal/whatsapp/logout") {
      if (!whatsappBaileys?.isConfigured()) {
        response = jsonResponse({ error: "whatsapp baileys runtime not configured" }, 404);
      } else {
        response = jsonResponse(await whatsappBaileys.logout());
      }
    } else {
      const sendMatch = url.pathname.match(/^\/internal\/adapters\/([^/]+)\/send$/);
      if (sendMatch) {
        response = await handleAdapterSend(sendMatch[1], payload);
      } else {
        response = jsonResponse({ error: "not found" }, 404);
      }
    }

    res.writeHead(response.status, Object.fromEntries(response.headers.entries()));
    const responseBody = Buffer.from(await response.arrayBuffer());
    res.end(responseBody);
  } catch (error) {
    res.writeHead(500, { "content-type": "application/json" });
    res.end(
      JSON.stringify({
        error: error instanceof Error ? error.message : String(error),
      })
    );
  }
});

server.listen(PORT, HOST, () => {
  console.log(`embedded-chat-adapter listening on ${HOST}:${PORT}`);
});
