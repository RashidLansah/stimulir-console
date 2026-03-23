import fs from "node:fs/promises";
import path from "node:path";
import { randomUUID } from "node:crypto";

import {
  DisconnectReason,
  downloadMediaMessage,
  fetchLatestBaileysVersion,
  makeCacheableSignalKeyStore,
  makeWASocket,
  normalizeMessageContent,
  useMultiFileAuthState,
} from "@whiskeysockets/baileys";
import pino from "pino";
import QRCode from "qrcode";

const LINK_TIMEOUT_MS = Number(process.env.WHATSAPP_LINK_TIMEOUT_MS || "30000");
const RECONNECT_DELAY_MS = Number(process.env.WHATSAPP_RECONNECT_DELAY_MS || "2500");
const STATE_SYNC_DEBOUNCE_MS = Number(process.env.WHATSAPP_STATE_SYNC_DEBOUNCE_MS || "800");
const STATE_SYNC_INTERVAL_MS = Number(process.env.WHATSAPP_STATE_SYNC_INTERVAL_MS || "10000");
const AGENT_PING_INTERNAL_BASE_URL =
  process.env.AGENT_PING_INTERNAL_BASE_URL || "http://127.0.0.1:8091";
const AGENT_PING_TOKEN = process.env.AGENT_PING_TOKEN || "";
const STIMULIR_BACKEND_INTERNAL_BASE_URL =
  process.env.STIMULIR_BACKEND_INTERNAL_BASE_URL || "http://backend:8000";
const WHATSAPP_PROVIDER_MODE = (process.env.WHATSAPP_PROVIDER_MODE || "").trim().toLowerCase();
const WHATSAPP_DEFAULT_ACCOUNT = (process.env.WHATSAPP_DEFAULT_ACCOUNT || "stimulir").trim();
const WHATSAPP_AUTH_DIR =
  (process.env.WHATSAPP_AUTH_DIR || "/tmp/embedded-tools/whatsapp/stimulir").trim();
const WHATSAPP_BUSINESS_NUMBER = normalizePhone(process.env.WHATSAPP_BUSINESS_NUMBER || "");
const WHATSAPP_DM_POLICY = (process.env.WHATSAPP_DM_POLICY || "allowlist").trim().toLowerCase();
const WHATSAPP_GROUP_POLICY =
  (process.env.WHATSAPP_GROUP_POLICY || "allowlist").trim().toLowerCase();
const WHATSAPP_AUTO_ALLOW_ON_INBOUND = parseBool(
  process.env.WHATSAPP_AUTO_ALLOW_ON_INBOUND,
  true
);

function parseBool(value, fallback) {
  if (typeof value !== "string") {
    return fallback;
  }
  const normalized = value.trim().toLowerCase();
  if (!normalized) {
    return fallback;
  }
  if (["1", "true", "yes", "on"].includes(normalized)) {
    return true;
  }
  if (["0", "false", "no", "off"].includes(normalized)) {
    return false;
  }
  return fallback;
}

function parseList(value) {
  const raw = typeof value === "string" ? value.trim() : "";
  if (!raw) {
    return [];
  }
  if (raw.startsWith("[")) {
    try {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) {
        return parsed.map((item) => String(item || "").trim()).filter(Boolean);
      }
    } catch {
      return [];
    }
  }
  return raw
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

function normalizePhone(value) {
  const raw = String(value || "").trim();
  if (!raw) {
    return null;
  }
  const base = raw.split(":")[0].split("@")[0];
  const digits = base.replace(/[^\d]/g, "");
  if (!digits) {
    return null;
  }
  return `+${digits}`;
}

function normalizeJid(value) {
  return String(value || "").trim().toLowerCase();
}

function communicationStateUrl(provider, accountKey) {
  return `${STIMULIR_BACKEND_INTERNAL_BASE_URL}/api/v1/agent-ping/internal/communication/channel-state/${encodeURIComponent(
    provider
  )}/${encodeURIComponent(accountKey)}`;
}

function backendHeaders() {
  return {
    "content-type": "application/json",
    ...(AGENT_PING_TOKEN ? { "X-Agent-Ping-Token": AGENT_PING_TOKEN } : {}),
  };
}

async function fetchChannelState(provider, accountKey) {
  const response = await fetch(communicationStateUrl(provider, accountKey), {
    method: "GET",
    headers: backendHeaders(),
  });
  if (!response.ok) {
    const detail = await response.text().catch(() => "");
    throw new Error(`channel state fetch failed: ${response.status} ${detail}`);
  }
  return response.json();
}

async function putChannelState(provider, accountKey, payload) {
  const response = await fetch(communicationStateUrl(provider, accountKey), {
    method: "PUT",
    headers: backendHeaders(),
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    const detail = await response.text().catch(() => "");
    throw new Error(`channel state write failed: ${response.status} ${detail}`);
  }
  return response.json();
}

async function deleteChannelState(provider, accountKey) {
  const response = await fetch(communicationStateUrl(provider, accountKey), {
    method: "DELETE",
    headers: backendHeaders(),
  });
  if (!response.ok) {
    const detail = await response.text().catch(() => "");
    throw new Error(`channel state delete failed: ${response.status} ${detail}`);
  }
  return response.json();
}

async function snapshotDirectory(rootDir) {
  const files = {};

  async function walk(currentDir) {
    let entries = [];
    try {
      entries = await fs.readdir(currentDir, { withFileTypes: true });
    } catch {
      return;
    }
    for (const entry of entries) {
      const fullPath = path.join(currentDir, entry.name);
      if (entry.isDirectory()) {
        await walk(fullPath);
        continue;
      }
      if (!entry.isFile()) {
        continue;
      }
      const relPath = path.relative(rootDir, fullPath);
      const data = await fs.readFile(fullPath);
      files[relPath] = data.toString("base64");
    }
  }

  await walk(rootDir);
  return files;
}

async function restoreDirectory(rootDir, files) {
  await fs.rm(rootDir, { recursive: true, force: true });
  await fs.mkdir(rootDir, { recursive: true });
  for (const [relPath, encoded] of Object.entries(files || {})) {
    const fullPath = path.join(rootDir, relPath);
    await fs.mkdir(path.dirname(fullPath), { recursive: true });
    await fs.writeFile(fullPath, Buffer.from(String(encoded || ""), "base64"));
  }
}

function isGroupJid(jid) {
  return normalizeJid(jid).endsWith("@g.us");
}

function jidToPeerId(jid) {
  const normalized = normalizeJid(jid);
  if (!normalized) {
    return null;
  }
  if (isGroupJid(normalized)) {
    return normalized;
  }
  return normalizePhone(normalized) || normalized;
}

function peerIdToJid(peerId) {
  const raw = String(peerId || "").trim();
  if (!raw) {
    return null;
  }
  if (raw.includes("@")) {
    return raw;
  }
  const digits = raw.replace(/[^\d]/g, "");
  if (!digits) {
    return null;
  }
  return `${digits}@s.whatsapp.net`;
}

function mimeFromContent(content) {
  if (content.imageMessage) return content.imageMessage.mimetype || "image/jpeg";
  if (content.videoMessage) return content.videoMessage.mimetype || "video/mp4";
  if (content.audioMessage) return content.audioMessage.mimetype || "audio/ogg";
  if (content.documentMessage) {
    return content.documentMessage.mimetype || "application/octet-stream";
  }
  if (content.stickerMessage) return "image/webp";
  return "application/octet-stream";
}

function fileNameFromContent(content) {
  if (content.documentMessage?.fileName) {
    return content.documentMessage.fileName;
  }
  if (content.imageMessage) return "image";
  if (content.videoMessage) return "video";
  if (content.audioMessage) return "audio";
  if (content.stickerMessage) return "sticker.webp";
  return "file";
}

function extractTextAndContent(message) {
  const content = normalizeMessageContent(message);
  if (!content) {
    return { content: null, text: null };
  }

  const text =
    content.conversation ||
    content.extendedTextMessage?.text ||
    content.imageMessage?.caption ||
    content.videoMessage?.caption ||
    content.documentMessage?.caption ||
    content.buttonsResponseMessage?.selectedDisplayText ||
    content.listResponseMessage?.title ||
    content.templateButtonReplyMessage?.selectedDisplayText ||
    null;

  if (text) {
    return { content, text };
  }

  if (content.imageMessage) return { content, text: "<media:image>" };
  if (content.videoMessage) return { content, text: "<media:video>" };
  if (content.audioMessage) return { content, text: "<media:audio>" };
  if (content.documentMessage) return { content, text: "<media:document>" };
  if (content.stickerMessage) return { content, text: "<media:sticker>" };
  if (content.locationMessage) return { content, text: "<location>" };
  if (content.contactMessage) return { content, text: "<contact>" };

  return { content, text: null };
}

async function readJson(filePath, fallback) {
  try {
    const raw = await fs.readFile(filePath, "utf8");
    return JSON.parse(raw);
  } catch {
    return fallback;
  }
}

async function writeJson(filePath, value) {
  await fs.mkdir(path.dirname(filePath), { recursive: true });
  await fs.writeFile(filePath, JSON.stringify(value, null, 2), "utf8");
}

export function createWhatsAppBaileysRuntime({ storeMedia }) {
  const logger = pino({ level: process.env.WHATSAPP_BAILEYS_LOG_LEVEL || "silent" });
  const state = {
    socket: null,
    connecting: null,
    connected: false,
    qr: null,
    qrDataUrl: null,
    lastError: null,
    selfJid: null,
    selfE164: null,
    lastDisconnectCode: null,
    reconnectTimer: null,
    lastLinkedAt: null,
    persistTimer: null,
    syncInterval: null,
  };
  const allowStorePath = path.join(WHATSAPP_AUTH_DIR, "allow-store.json");
  const configuredAllowFrom = new Set(
    parseList(process.env.WHATSAPP_ALLOW_FROM).map((value) => normalizePhone(value) || value)
  );
  const configuredGroupAllowFrom = new Set(
    parseList(process.env.WHATSAPP_GROUP_ALLOW_FROM).map(
      (value) => normalizePhone(value) || value
    )
  );

  async function loadAllowStore() {
    return readJson(allowStorePath, { allowed: [], groups: [] });
  }

  async function saveAllowStore(store) {
    await writeJson(allowStorePath, store);
    queuePersistState();
  }

  async function listAllowedSenders() {
    const store = await loadAllowStore();
    const merged = new Set([
      ...configuredAllowFrom.values(),
      ...store.allowed.map((value) => normalizePhone(value) || value),
    ]);
    if (state.selfE164) {
      merged.add(state.selfE164);
    }
    return Array.from(merged);
  }

  async function listAllowedGroupSenders() {
    const store = await loadAllowStore();
    const merged = new Set([
      ...configuredGroupAllowFrom.values(),
      ...configuredAllowFrom.values(),
      ...store.groups.map((value) => normalizePhone(value) || value),
    ]);
    if (state.selfE164) {
      merged.add(state.selfE164);
    }
    return Array.from(merged);
  }

  async function addAllowedSender(peerId, { isGroup = false } = {}) {
    const normalized = normalizePhone(peerId) || normalizeJid(peerId);
    if (!normalized) {
      return;
    }
    const store = await loadAllowStore();
    const key = isGroup ? "groups" : "allowed";
    const existing = new Set(store[key].map((value) => normalizePhone(value) || normalizeJid(value)));
    if (existing.has(normalized)) {
      return;
    }
    store[key].push(normalized);
    await saveAllowStore(store);
  }

  function clearPersistTimer() {
    if (state.persistTimer) {
      clearTimeout(state.persistTimer);
      state.persistTimer = null;
    }
  }

  function clearSyncInterval() {
    if (state.syncInterval) {
      clearInterval(state.syncInterval);
      state.syncInterval = null;
    }
  }

  async function restorePersistedState() {
    try {
      const payload = await fetchChannelState("whatsapp", WHATSAPP_DEFAULT_ACCOUNT);
      const files = payload?.state?.files;
      if (files && typeof files === "object") {
        await restoreDirectory(WHATSAPP_AUTH_DIR, files);
      } else {
        await fs.mkdir(WHATSAPP_AUTH_DIR, { recursive: true });
      }
      state.lastLinkedAt = payload?.linked_at || null;
      state.lastError = payload?.last_error || null;
      state.selfE164 =
        normalizePhone(payload?.connected_identity) ||
        normalizePhone(payload?.metadata?.self_e164) ||
        null;
      state.selfJid = normalizeJid(payload?.metadata?.self_jid || "");
    } catch (error) {
      state.lastError = error instanceof Error ? error.message : String(error);
      await fs.mkdir(WHATSAPP_AUTH_DIR, { recursive: true });
    }
  }

  async function persistStateSnapshot() {
    const files = await snapshotDirectory(WHATSAPP_AUTH_DIR);
    const metadata = {
      auth_dir: WHATSAPP_AUTH_DIR,
      business_number: WHATSAPP_BUSINESS_NUMBER,
      default_account: WHATSAPP_DEFAULT_ACCOUNT,
      provider: "baileys",
      self_e164: state.selfE164,
      self_jid: state.selfJid,
    };
    const status = state.connected ? "connected" : state.qrDataUrl ? "pairing" : "disconnected";
    await putChannelState("whatsapp", WHATSAPP_DEFAULT_ACCOUNT, {
      state: { files },
      metadata,
      status,
      connected_identity: state.selfE164 || state.selfJid || null,
      linked_at: state.lastLinkedAt || null,
      disconnected_at: status === "disconnected" ? new Date().toISOString() : null,
      last_error: state.lastError || null,
    });
  }

  function queuePersistState() {
    clearPersistTimer();
    state.persistTimer = setTimeout(() => {
      void persistStateSnapshot().catch((error) => {
        state.lastError = error instanceof Error ? error.message : String(error);
      });
    }, STATE_SYNC_DEBOUNCE_MS);
  }

  async function isSenderAllowed(peerId, { isGroup = false } = {}) {
    if (!peerId) {
      return false;
    }

    const allowed = isGroup ? await listAllowedGroupSenders() : await listAllowedSenders();
    if (allowed.includes("*")) {
      return true;
    }
    return allowed.includes(peerId);
  }

  function getStatus(message = null) {
    const expectedNumber = WHATSAPP_BUSINESS_NUMBER || null;
    return {
      account_id: WHATSAPP_DEFAULT_ACCOUNT,
      auth_dir: WHATSAPP_AUTH_DIR,
      auto_allow_on_inbound: WHATSAPP_AUTO_ALLOW_ON_INBOUND,
      business_number: expectedNumber,
      configured: isConfigured(),
      connected: state.connected,
      dm_policy: WHATSAPP_DM_POLICY,
      group_policy: WHATSAPP_GROUP_POLICY,
      last_disconnect_code: state.lastDisconnectCode,
      last_error: state.lastError,
      last_linked_at: state.lastLinkedAt,
      message,
      needs_pairing: !state.connected,
      provider: "baileys",
      qr_data_url: state.qrDataUrl,
      self_e164: state.selfE164,
      self_jid: state.selfJid,
    };
  }

  async function postInbound(inbound) {
    const response = await fetch(`${AGENT_PING_INTERNAL_BASE_URL}/v1/runtime/inbound`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        ...(AGENT_PING_TOKEN ? { "X-Agent-Ping-Token": AGENT_PING_TOKEN } : {}),
      },
      body: JSON.stringify(inbound),
    });

    if (!response.ok) {
      const detail = await response.text().catch(() => "");
      throw new Error(`agent-ping runtime inbound failed: ${response.status} ${detail}`);
    }
  }

  async function captureAttachments(message, content) {
    const mediaTypes = [
      content.imageMessage,
      content.videoMessage,
      content.audioMessage,
      content.documentMessage,
      content.stickerMessage,
    ].filter(Boolean);
    if (mediaTypes.length === 0 || typeof storeMedia !== "function" || !state.socket) {
      return [];
    }

    try {
      const buffer = await downloadMediaMessage(
        message,
        "buffer",
        {},
        {
          logger,
          reuploadRequest: state.socket.updateMediaMessage,
        }
      );
      if (!buffer) {
        return [];
      }
      const attachment = storeMedia({
        data: buffer,
        mimeType: mimeFromContent(content),
        name: fileNameFromContent(content),
        size: buffer.length,
      });
      return attachment ? [attachment] : [];
    } catch (error) {
      state.lastError = error instanceof Error ? error.message : String(error);
      return [];
    }
  }

  async function handleMessageUpsert(event) {
    const messages = Array.isArray(event?.messages) ? event.messages : [];
    for (const message of messages) {
      if (!message?.message || message.key?.fromMe) {
        continue;
      }

      const remoteJid = normalizeJid(message.key?.remoteJid || "");
      if (!remoteJid || remoteJid === "status@broadcast" || remoteJid.endsWith("@broadcast")) {
        continue;
      }

      const isGroup = isGroupJid(remoteJid);
      if (isGroup && WHATSAPP_GROUP_POLICY === "disabled") {
        continue;
      }
      if (!isGroup && WHATSAPP_DM_POLICY === "disabled") {
        continue;
      }

      const senderJid = isGroup
        ? normalizeJid(message.key?.participant || "")
        : remoteJid;
      const peerId = isGroup ? remoteJid : jidToPeerId(senderJid);
      if (!peerId) {
        continue;
      }

      if (isGroup) {
        if (WHATSAPP_GROUP_POLICY !== "open" && !(await isSenderAllowed(jidToPeerId(senderJid), { isGroup: true }))) {
          continue;
        }
      } else if (WHATSAPP_DM_POLICY !== "open") {
        const allowed = await isSenderAllowed(peerId);
        if (!allowed) {
          if (WHATSAPP_AUTO_ALLOW_ON_INBOUND) {
            await addAllowedSender(peerId);
          } else {
            continue;
          }
        }
      }

      const { content, text } = extractTextAndContent(message.message);
      const attachments = content ? await captureAttachments(message, content) : [];
      const messageId = String(message.key?.id || randomUUID());
      const senderName =
        (typeof message.pushName === "string" && message.pushName.trim()) ||
        jidToPeerId(senderJid) ||
        null;

      await postInbound({
        inbound_id: messageId,
        channel: "whatsapp",
        account_id: WHATSAPP_DEFAULT_ACCOUNT || null,
        peer_id: peerId,
        peer_kind: isGroup ? "group" : "dm",
        thread_id: remoteJid,
        message_id: messageId,
        sender_name: senderName,
        text,
        attachments,
        timestamp: new Date().toISOString(),
      });
    }
  }

  function clearReconnectTimer() {
    if (state.reconnectTimer) {
      clearTimeout(state.reconnectTimer);
      state.reconnectTimer = null;
    }
  }

  async function ensureSocket({ force = false } = {}) {
    if (!isConfigured()) {
      throw new Error("WhatsApp Baileys runtime is not configured");
    }

    if (force) {
      await logout({ dropAuth: true, notifyRemote: false });
    }

    if (state.connected && state.socket) {
      return state.socket;
    }
    if (state.connecting) {
      return state.connecting;
    }

    state.connecting = (async () => {
      clearReconnectTimer();
      await restorePersistedState();
      const { state: authState, saveCreds } = await useMultiFileAuthState(WHATSAPP_AUTH_DIR);
      const persistCreds = async () => {
        await saveCreds();
        queuePersistState();
      };
      const { version } = await fetchLatestBaileysVersion();
      const socket = makeWASocket({
        auth: {
          creds: authState.creds,
          keys: makeCacheableSignalKeyStore(authState.keys, logger),
        },
        version,
        logger,
        browser: ["stimulir", "execution-engine", "1.0"],
        markOnlineOnConnect: false,
        printQRInTerminal: false,
        syncFullHistory: false,
      });

      state.socket = socket;
      socket.ev.on("creds.update", persistCreds);
      socket.ev.on("messages.upsert", (event) => {
        void handleMessageUpsert(event);
      });
      socket.ev.on("connection.update", async (update) => {
        if (update.qr) {
          state.qr = update.qr;
          state.qrDataUrl = await QRCode.toDataURL(update.qr, { margin: 1, width: 320 });
          state.lastError = null;
        }

        if (update.connection === "open") {
          clearReconnectTimer();
          state.connected = true;
          state.qr = null;
          state.qrDataUrl = null;
          state.lastError = null;
          state.lastLinkedAt = new Date().toISOString();
          state.selfJid = normalizeJid(socket.user?.id || "");
          state.selfE164 = jidToPeerId(socket.user?.id || "");
          if (state.selfE164) {
            await addAllowedSender(state.selfE164);
          }
          clearSyncInterval();
          state.syncInterval = setInterval(() => {
            void persistStateSnapshot().catch((error) => {
              state.lastError = error instanceof Error ? error.message : String(error);
            });
          }, STATE_SYNC_INTERVAL_MS);
          queuePersistState();
        } else if (update.connection === "close") {
          state.connected = false;
          state.lastDisconnectCode =
            update.lastDisconnect?.error?.output?.statusCode ||
            update.lastDisconnect?.error?.data?.statusCode ||
            null;
          state.lastError =
            update.lastDisconnect?.error?.message || state.lastError || "WhatsApp socket closed";

          const shouldReconnect =
            state.lastDisconnectCode !== DisconnectReason.loggedOut &&
            state.lastDisconnectCode !== DisconnectReason.badSession;
          clearSyncInterval();
          queuePersistState();
          if (shouldReconnect) {
            clearReconnectTimer();
            state.reconnectTimer = setTimeout(() => {
              state.connecting = null;
              void ensureSocket();
            }, RECONNECT_DELAY_MS);
          }
        }
      });

      return socket;
    })();

    try {
      return await state.connecting;
    } finally {
      state.connecting = null;
    }
  }

  async function waitForLinkResult() {
    const startedAt = Date.now();
    while (Date.now() - startedAt < LINK_TIMEOUT_MS) {
      if (state.connected || state.qrDataUrl || state.lastError) {
        return getStatus();
      }
      await new Promise((resolve) => setTimeout(resolve, 400));
    }
    return getStatus("Timed out waiting for QR");
  }

  async function startLink({ force = false } = {}) {
    await ensureSocket({ force });
    return waitForLinkResult();
  }

  async function logout({ dropAuth = true, notifyRemote = true } = {}) {
    clearReconnectTimer();
    clearPersistTimer();
    clearSyncInterval();
    const socket = state.socket;
    state.socket = null;
    state.connected = false;
    state.qr = null;
    state.qrDataUrl = null;
    state.selfJid = null;
    state.selfE164 = null;
    state.lastLinkedAt = null;
    if (socket) {
      try {
        if (notifyRemote && typeof socket.logout === "function") {
          await socket.logout();
        }
      } catch {
        // ignore
      }
      try {
        socket.ws?.close();
      } catch {
        // ignore
      }
    }
    if (dropAuth) {
      await fs.rm(WHATSAPP_AUTH_DIR, { recursive: true, force: true });
    }
    await deleteChannelState("whatsapp", WHATSAPP_DEFAULT_ACCOUNT).catch((error) => {
      state.lastError = error instanceof Error ? error.message : String(error);
    });
    return getStatus("WhatsApp session cleared");
  }

  async function send(payload) {
    const socket = await ensureSocket();
    if (!state.connected) {
      throw new Error("WhatsApp is not linked");
    }

    const threadId = String(payload.thread_id || "").trim();
    const peerId = String(payload.peer_id || "").trim();
    const jid = normalizeJid(threadId) || peerIdToJid(peerId);
    if (!jid) {
      throw new Error("Unable to resolve WhatsApp target");
    }

    const caption = typeof payload.text === "string" ? payload.text.trim() : "";
    const firstAttachment = Array.isArray(payload.attachments) ? payload.attachments[0] : null;
    if (firstAttachment?.url) {
      const response = await fetch(firstAttachment.url);
      if (!response.ok) {
        throw new Error(`Failed to fetch outbound media: ${response.status}`);
      }
      const buffer = Buffer.from(await response.arrayBuffer());
      const mimeType =
        String(firstAttachment.mime_type || "").trim() || "application/octet-stream";
      let content;
      if (mimeType.startsWith("image/")) {
        content = { image: buffer, caption: caption || undefined };
      } else if (mimeType.startsWith("video/")) {
        content = { video: buffer, caption: caption || undefined };
      } else if (mimeType.startsWith("audio/")) {
        content = { audio: buffer, mimetype: mimeType, ptt: false };
      } else {
        content = {
          document: buffer,
          fileName: firstAttachment.filename || "file",
          mimetype: mimeType,
          caption: caption || undefined,
        };
      }
      const sent = await socket.sendMessage(jid, content);
      return { message_id: sent?.key?.id || null };
    }

    const sent = await socket.sendMessage(jid, { text: caption || " " });
    return { message_id: sent?.key?.id || null };
  }

  function isConfigured() {
    return WHATSAPP_PROVIDER_MODE === "baileys";
  }

  return {
    isConfigured,
    initialize: () => ensureSocket().catch((error) => {
      state.lastError = error instanceof Error ? error.message : String(error);
    }),
    getStatus,
    startLink,
    logout,
    send,
  };
}
