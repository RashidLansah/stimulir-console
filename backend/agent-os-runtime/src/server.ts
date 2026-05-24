import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import { mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";

import { AgentOs, defineSoftware, hostTool, toolKit, type AgentOsOptions, type ToolKit } from "@rivet-dev/agent-os-core";
import common from "@rivet-dev/agent-os-common";
import { createS3Backend } from "@rivet-dev/agent-os-s3";
import { z } from "zod";

const SERVICE = "stimulir-agent-os-runtime";
const VERSION = "0.1.0";
const WORKSPACE_MOUNT = "/workspace";
const DEFAULT_BUCKET = "stimulir-agent-os-231127565109-eu-west-2";
const DEFAULT_MODEL = "MiniMaxAI/MiniMax-M2.5";
const DEFAULT_PROVIDER = "hybrie";
const PI_WORKSPACE_AGENT_DIR = `${WORKSPACE_MOUNT}/.stimulir/pi-agent`;
const STIMULIR_CONTEXT_DIR = `${WORKSPACE_MOUNT}/.stimulir`;
const HYBRIE_API_KEY_ENV = "HYBRIE_API_KEY";
const STIMULIR_PI_ADAPTER_PACKAGE = "@stimulir/agent-os-pi";
const RUNTIME_PACKAGE_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const AGENT_OS_DESCRIPTION_MAX = 200;

const stimulirPi = defineSoftware({
  name: "stimulir-pi",
  type: "agent" as const,
  packageDir: path.join(RUNTIME_PACKAGE_DIR, "stimulir-agent-os-pi-adapter"),
  requires: [
    STIMULIR_PI_ADAPTER_PACKAGE,
    "@mariozechner/pi-coding-agent",
    "@mariozechner/pi-ai",
    "@mariozechner/pi-agent-core",
  ],
  agent: {
    id: "pi",
    acpAdapter: STIMULIR_PI_ADAPTER_PACKAGE,
    agentPackage: "@mariozechner/pi-coding-agent",
    prepareInstructions: async (
      kernel: { readFile(filePath: string): Promise<Uint8Array> },
      _cwd: string,
      additionalInstructions?: string,
      opts?: { toolReference?: string; skipBase?: boolean },
    ) => {
      const parts: string[] = [];
      if (!opts?.skipBase) {
        const data = await kernel.readFile("/etc/agentos/instructions.md");
        parts.push(new TextDecoder().decode(data));
      }
      if (additionalInstructions) parts.push(additionalInstructions);
      if (opts?.toolReference) parts.push(opts.toolReference);
      parts.push("---");
      return { args: ["--append-system-prompt", parts.join("\n\n")] };
    },
  },
});

type JsonObject = Record<string, unknown>;

type RuntimeEvent = {
  type: string;
  data: JsonObject;
  sequence: number;
  timestamp: string;
};

type RuntimeTurnToolCall = {
  type: "start" | "result" | "error" | "killed";
  toolCallId: string;
  toolName: string;
  arguments?: unknown;
  output?: unknown;
  error?: unknown;
};

/**
 * Per-tool-call inflight registry — borrowed from rl-env's pattern.
 *
 * Tracks tool calls between `tool_call_start` and `tool_call_result/error`
 * (or our synthetic `tool_call_killed`). A periodic watchdog kicked off in
 * handlePrompt walks this map; any entry past the budget gets a synthetic
 * killed event emitted so the chat shows WHY a tool died instead of the
 * generic "Pi completed without visible output" failure.
 *
 * Note: we can't actually SIGTERM the underlying subprocess from outside the
 * V8 AgentOs sandbox — the sandbox owns its tool process tree. The synthetic
 * event is purely diagnostic. That's still high-value: the trajectory shows
 * a clean "killed" terminator, the next turn's context includes the reason,
 * and the chat surfaces "tool X stalled" instead of a silent stall.
 */
type InflightToolCall = {
  toolCallId: string;
  toolName: string;
  startedAtMs: number;
};

type RuntimeSession = {
  externalId: string;
  agentSessionId: string;
  vm: AgentOs;
  metadata: {
    chatMode: string;
    opsDomain: string;
    cwd: string;
    userId: string;
    businessProfileId: string;
    permissionMode: string;
    codingIntent?: string;
    s3Prefix: string;
    modelProvider: string;
    model: string;
    hybrieBaseUrl: string;
    piAgentDir: string;
    workspaceContext: JsonObject;
    lastPrompt?: JsonObject;
  };
  events: RuntimeEvent[];
  nextSequence: number;
  active: boolean;
  promptRunning: boolean;
  textEmitted: boolean;
  textEmittedAfterToolResult: boolean;
  turnToolCalls: RuntimeTurnToolCall[];
  inflightToolCalls: Map<string, InflightToolCall>;
  createdAt: string;
  subscribers: Set<ServerResponse>;
};

/**
 * Maximum wall-clock per single tool call before the watchdog emits a
 * synthetic `tool_call_killed` event. Read once at module load. Default
 * 90s matches rl-env's `maxToolCallMs` for shell tools.
 *
 * Configurable via the env var ``AGENT_OS_RUNTIME_TOOL_CALL_TIMEOUT_MS``.
 * Set to 0 to disable the watchdog (legacy behaviour).
 */
const TOOL_CALL_TIMEOUT_MS = (() => {
  const raw = process.env.AGENT_OS_RUNTIME_TOOL_CALL_TIMEOUT_MS;
  if (raw === undefined || raw === "") return 90_000;
  const parsed = Number.parseInt(raw, 10);
  return Number.isFinite(parsed) && parsed >= 0 ? parsed : 90_000;
})();

/**
 * Polling interval for the per-tool watchdog. 2s = same as rl-env; fine-
 * grained enough to surface stalls quickly without burning CPU on idle
 * sessions.
 */
const TOOL_CALL_WATCHDOG_TICK_MS = 2000;

type PiRuntimeConfig = {
  provider: string;
  model: string;
  baseUrl: string;
  apiKey: string;
  apiKeyEnv: string;
  thinkingLevel: string;
  piWorkspaceAgentDir: string;
  headers: Record<string, string>;
};

type CommandResult = {
  stdout: string;
  stderr: string;
};

const sessions = new Map<string, RuntimeSession>();
let openAiWebhooksPatchPromise: Promise<void> | null = null;

function env(name: string, fallback = ""): string {
  return (process.env[name] ?? fallback).trim();
}

function agentOsDescription(description: string): string {
  if (description.length > AGENT_OS_DESCRIPTION_MAX) {
    throw new Error(
      `Agent OS tool description is ${description.length} characters; max is ${AGENT_OS_DESCRIPTION_MAX}`,
    );
  }
  return description;
}

function backendInternalApiBaseUrl(): string {
  const raw =
    env("CODE_RUNTIME_INTERNAL_API_BASE_URL") ||
    env("STIMULIR_BACKEND_INTERNAL_API_URL") ||
    env("BACKEND_INTERNAL_API_URL") ||
    env("STIMULIR_BACKEND_INTERNAL_URL") ||
    env("BACKEND_PUBLIC_ORIGIN") ||
    "http://127.0.0.1:8000";
  const base = raw.replace(/\/+$/g, "");
  return base.endsWith("/api/v1/internal/coding-runtime")
    ? base
    : `${base}/api/v1/internal/coding-runtime`;
}

function bucketName(): string {
  return (
    env("STIMULIR_AGENT_OS_S3_BUCKET") ||
    env("AGENT_OS_S3_BUCKET") ||
    env("CODE_RUNTIME_AGENTOS_S3_BUCKET") ||
    env("S3_BUCKET") ||
    DEFAULT_BUCKET
  );
}

function s3PrefixBase(): string {
  return env("STIMULIR_AGENT_OS_S3_PREFIX", "agent-os");
}

function s3Region(): string {
  return env("STIMULIR_AGENT_OS_S3_REGION") || env("AWS_REGION", "eu-west-2");
}

function normalizeOpenAiBaseUrl(value: string): string {
  const raw = String(value || "").trim().replace(/\/+$/g, "");
  if (!raw) return "http://localhost:8011/v1";
  return raw.endsWith("/v1") ? raw : `${raw}/v1`;
}

function hybrieBaseUrl(): string {
  return normalizeOpenAiBaseUrl(
    env("AGENT_OS_RUNTIME_HYBRIE_BASE_URL") ||
      env("HYBRIE_API_URL") ||
      env("HYBRIE_ENDPOINT") ||
      env("OPENAI_BASE_URL") ||
      "http://localhost:8011",
  );
}

function hybrieApiKey(): string {
  return (
    env("AGENT_OS_RUNTIME_HYBRIE_API_KEY") ||
    env("HYBRIE_API_KEY") ||
    env("OPENAI_API_KEY") ||
    "hybrie"
  );
}

function normalizeHybrieModelId(value: string): string {
  const raw = String(value || "").trim() || DEFAULT_MODEL;
  return raw.replace(/^hybrie-token-factory\//, "");
}

function stimulirModelAlias(model: string): string {
  return model.startsWith("hybrie-token-factory/") ? model : `hybrie-token-factory/${model}`;
}

function runtimeProvider(): string {
  return env("AGENT_OS_RUNTIME_PROVIDER", DEFAULT_PROVIDER) || DEFAULT_PROVIDER;
}

function runtimeModel(value?: unknown): string {
  const raw =
    (typeof value === "string" ? value.trim() : "") ||
    env("AGENT_OS_RUNTIME_MODEL") ||
    env("CODE_RUNTIME_DEFAULT_MODEL") ||
    env("DEFAULT_AGENT_MODEL") ||
    DEFAULT_MODEL;
  return normalizeHybrieModelId(raw);
}

function runtimeThinkingLevel(): string {
  return env("AGENT_OS_RUNTIME_THINKING_LEVEL", "off") || "off";
}

async function ensureOpenAiWebhooksExportPatch(): Promise<void> {
  openAiWebhooksPatchPromise ??= (async () => {
    const webhooksPath = path.join(RUNTIME_PACKAGE_DIR, "node_modules", "openai", "resources", "webhooks.mjs");
    const exportLine = 'export { Webhooks } from "./webhooks/webhooks.mjs";';
    try {
      const existing = await readFile(webhooksPath, "utf8");
      if (existing.includes(exportLine)) return;
      // secure-exec's ESM resolver can touch this OpenAI SDK barrel file while Pi streams
      // OpenAI-compatible providers. The published file is empty in this package version.
      await writeFile(webhooksPath, `${exportLine}\n//# sourceMappingURL=webhooks.mjs.map\n`, "utf8");
    } catch {
      // If the dependency layout changes, keep startup non-fatal; Pi will surface provider errors.
    }
  })();
  return openAiWebhooksPatchPromise;
}

function loopbackExemptPortsFor(baseUrl: string): number[] {
  try {
    const parsed = new URL(baseUrl);
    const hostname = parsed.hostname.toLowerCase();
    const isLoopback =
      hostname === "localhost" ||
      hostname === "127.0.0.1" ||
      hostname === "::1" ||
      hostname === "[::1]";
    if (!isLoopback) return [];
    const port = Number(parsed.port || (parsed.protocol === "https:" ? "443" : "80"));
    return Number.isInteger(port) && port > 0 ? [port] : [];
  } catch {
    return [];
  }
}

function sanitizeSegment(value: string): string {
  const sanitized = value
    .trim()
    .replace(/[^a-zA-Z0-9_-]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return sanitized || "unknown";
}

function sanitizeForAgent(value: unknown, depth = 0): unknown {
  if (depth > 5) return "[truncated]";
  if (value == null) return value;
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") return value;
  if (Array.isArray(value)) return value.slice(0, 20).map((item) => sanitizeForAgent(item, depth + 1));
  if (typeof value !== "object") return String(value);

  const redacted: JsonObject = {};
  for (const [key, raw] of Object.entries(value as JsonObject)) {
    const lower = key.toLowerCase();
    if (
      lower.includes("token") ||
      lower.includes("secret") ||
      lower.includes("password") ||
      lower.includes("authorization") ||
      lower === "apikey" ||
      lower === "api_key"
    ) {
      redacted[key] = "[redacted]";
      continue;
    }
    redacted[key] = sanitizeForAgent(raw, depth + 1) as JsonObject[string];
  }
  return redacted;
}

async function postInternalRuntimeJson(pathname: string, payload: JsonObject): Promise<JsonObject> {
  const apiKey = env("CODE_RUNTIME_API_KEY");
  if (!apiKey) {
    return { ok: false, error: "CODE_RUNTIME_API_KEY_NOT_CONFIGURED" };
  }
  const response = await fetch(`${backendInternalApiBaseUrl()}${pathname}`, {
    method: "POST",
    headers: {
      "content-type": "application/json",
      "x-internal-api-key": apiKey,
    },
    body: JSON.stringify(payload),
  });
  const text = await response.text();
  let parsed: unknown = {};
  if (text.trim()) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = { raw: text };
    }
  }
  if (!response.ok) {
    return {
      ok: false,
      status: response.status,
      error: typeof parsed === "object" && parsed && "detail" in parsed ? (parsed as JsonObject).detail : parsed,
    };
  }
  return (parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed : { result: parsed }) as JsonObject;
}

function capabilityOpsDomain(value: string): string {
  const raw = String(value || "").trim();
  if (raw.endsWith("_ops")) return raw;
  if (raw === "finance") return "finance_ops";
  if (raw === "growth") return "growth_ops";
  if (raw === "legal") return "legal_ops";
  return "engineering_ops";
}

function runtimeToolPayload(
  session: RuntimeSession,
  extra: JsonObject = {},
  opsDomain?: unknown,
): JsonObject {
  const explicitOpsDomain = typeof opsDomain === "string" && opsDomain.trim() ? opsDomain.trim() : "";
  return {
    user_id: session.metadata.userId,
    business_profile_id: session.metadata.businessProfileId,
    ops_domain: explicitOpsDomain || capabilityOpsDomain(session.metadata.opsDomain),
    scope: {
      chatSessionId: session.externalId,
      sessionId: session.externalId,
      codeRuntimeSessionId: session.externalId,
      modeContext: session.metadata.chatMode || "workspace",
      surfaceMode: "chat",
    },
    ...extra,
  };
}

function jsonObject(value: unknown): JsonObject {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as JsonObject) : {};
}

function joinPrefix(...parts: string[]): string {
  return parts
    .flatMap((part) => part.split("/"))
    .map((part) => part.trim())
    .filter(Boolean)
    .join("/");
}

function normalizeWorkspacePath(value: string): string {
  const raw = String(value || "").trim();
  if (!raw) throw httpError(400, "invalid_request", "path is required");
  if (/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(raw)) {
    throw httpError(400, "invalid_request", `URI-style workspace path is not supported: ${raw}`);
  }
  const absolute = raw.startsWith("/") ? raw : `${WORKSPACE_MOUNT}/${raw}`;
  const normalized = path.posix.normalize(absolute);
  if (normalized !== WORKSPACE_MOUNT && !normalized.startsWith(`${WORKSPACE_MOUNT}/`)) {
    throw httpError(403, "workspace_path_denied", `path ${normalized} is outside ${WORKSPACE_MOUNT}`);
  }
  return normalized;
}

function sessionPrefix(businessProfileId: string, sessionId: string): string {
  return joinPrefix(
    s3PrefixBase(),
    sanitizeSegment(businessProfileId),
    sanitizeSegment(sessionId),
    "files",
  );
}

function nowIso(): string {
  return new Date().toISOString();
}

function emit(session: RuntimeSession, type: string, data: JsonObject = {}): RuntimeEvent {
  const event: RuntimeEvent = {
    type,
    data,
    sequence: session.nextSequence++,
    timestamp: nowIso(),
  };
  session.events.push(event);
  const payload = `data: ${JSON.stringify(event)}\n\n`;
  for (const subscriber of session.subscribers) {
    subscriber.write(payload);
  }
  return event;
}

function shellQuote(value: string): string {
  if (/^[A-Za-z0-9_./:-]+$/.test(value)) return value;
  return `'${value.replace(/'/g, "'\"'\"'")}'`;
}

function toolName(value: unknown): string {
  return String(value || "").trim().toLowerCase();
}

function toolCallArguments(call: RuntimeTurnToolCall | undefined): JsonObject {
  return jsonObject(call?.arguments);
}

function completedToolStarts(session: RuntimeSession, names: Set<string>): RuntimeTurnToolCall[] {
  const starts = new Map<string, RuntimeTurnToolCall>();
  const completed = new Set<string>();
  const failed = new Set<string>();

  for (const call of session.turnToolCalls) {
    if (!call.toolCallId) continue;
    if (call.type === "start") {
      if (!names.size || names.has(toolName(call.toolName))) {
        starts.set(call.toolCallId, call);
      }
    } else if (call.type === "result") {
      completed.add(call.toolCallId);
    } else if (call.type === "error") {
      failed.add(call.toolCallId);
    }
  }

  return [...starts.entries()]
    .filter(([id]) => completed.has(id) && !failed.has(id))
    .map(([, call]) => call);
}

function latestPromptText(session: RuntimeSession): string {
  const lastPrompt = jsonObject(session.metadata.lastPrompt);
  return String(lastPrompt.message || "");
}

function requestedProgramRun(session: RuntimeSession): boolean {
  const text = latestPromptText(session).toLowerCase();
  return (
    /\brun (it|the file|this|the script)\b/.test(text) ||
    text.includes("command plus exact output") ||
    text.includes("report the command") ||
    text.includes("exact output")
  );
}

function lastCompletedPythonWrite(session: RuntimeSession): { path: string; content: string } | null {
  const completedWrites = completedToolStarts(session, new Set(["write"]));
  for (const call of completedWrites.reverse()) {
    const args = toolCallArguments(call);
    const rawPath = String(args.path || args.filePath || args.file_path || "").trim();
    if (!rawPath.toLowerCase().endsWith(".py")) continue;
    const rawContent = args.content;
    return {
      path: normalizeWorkspacePath(rawPath),
      content: typeof rawContent === "string" ? rawContent : "",
    };
  }
  return null;
}

function renderCommandCompletion(command: string, result: { exitCode: number; stdout: string; stderr: string }): string {
  const output = [result.stdout, result.stderr]
    .filter((value) => typeof value === "string" && value.length > 0)
    .join("")
    .replace(/\n$/g, "");
  const visibleOutput = output || `(no output; exit code ${result.exitCode})`;
  const exitLine = result.exitCode === 0 ? "" : `\n\nExit code: ${result.exitCode}`;
  return `Command: \`${command}\`\n\nOutput:\n\`\`\`text\n${visibleOutput}\n\`\`\`${exitLine}`;
}

function stripAnsi(value: string): string {
  return value.replace(/\u001b\[[0-9;]*m/g, "");
}

function sanitizeExecResult(result: { exitCode: number; stdout: string; stderr: string }): {
  exitCode: number;
  stdout: string;
  stderr: string;
} {
  const stderrLines = String(result.stderr || "")
    .split(/\r?\n/)
    .filter((line) => !stripAnsi(line).includes("could not retrieve pid for child process"));
  return {
    exitCode: result.exitCode,
    stdout: result.stdout,
    stderr: stderrLines.join("\n").replace(/\n$/g, ""),
  };
}

async function completePythonRunFromToolEvidence(session: RuntimeSession): Promise<boolean> {
  if (!requestedProgramRun(session)) return false;
  const write = lastCompletedPythonWrite(session);
  if (!write) return false;

  const cwd = session.metadata.cwd || WORKSPACE_MOUNT;
  // Agent OS exec can ignore cwd for relative file lookup, so use the verified
  // workspace-absolute path reported by the completed write tool.
  const commandTarget = write.path;
  let command = `python ${shellQuote(commandTarget)}`;
  let result = await session.vm.exec(command, { cwd, timeout: 30000 });

  const missingPython =
    result.exitCode === 127 ||
    `${result.stdout}\n${result.stderr}`.toLowerCase().includes("python: not found");
  if (missingPython) {
    command = `python3 ${shellQuote(commandTarget)}`;
    result = await session.vm.exec(command, { cwd, timeout: 30000 });
  }
  const sanitizedResult = sanitizeExecResult(result);

  const toolCallId = `stimulir-runtime-verify:${Date.now()}`;
  const toolOutput = {
    exitCode: sanitizedResult.exitCode,
    stdout: sanitizedResult.stdout,
    stderr: sanitizedResult.stderr,
  };
  const args = { command, cwd };
  session.turnToolCalls.push({ type: "start", toolCallId, toolName: "bash", arguments: args });
  emit(session, "tool_call_start", {
    tool_call_id: toolCallId,
    tool_name: "bash",
    arguments: args,
  });
  session.turnToolCalls.push({ type: "result", toolCallId, toolName: "bash", output: toolOutput });
  emit(session, "tool_call_result", {
    tool_call_id: toolCallId,
    tool_name: "bash",
    output: toolOutput,
  });
  emit(session, "item.delta", {
    item_id: `assistant-${session.externalId}`,
    delta: renderCommandCompletion(command, sanitizedResult),
    content_type: "text",
  });
  session.textEmitted = true;
  return true;
}

async function completeTurnFromToolEvidence(session: RuntimeSession): Promise<boolean> {
  return completePythonRunFromToolEvidence(session);
}

function httpError(status: number, code: string, message: string): Error & {
  status: number;
  code: string;
} {
  const error = new Error(message) as Error & { status: number; code: string };
  error.status = status;
  error.code = code;
  return error;
}

async function readJson(req: IncomingMessage): Promise<JsonObject> {
  const chunks: Buffer[] = [];
  for await (const chunk of req) {
    chunks.push(Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk));
  }
  const raw = Buffer.concat(chunks).toString("utf8").trim();
  if (!raw) return {};
  const parsed = JSON.parse(raw);
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    throw httpError(400, "invalid_request", "request body must be a JSON object");
  }
  return parsed as JsonObject;
}

async function readBytes(req: IncomingMessage): Promise<Uint8Array> {
  const chunks: Buffer[] = [];
  for await (const chunk of req) {
    chunks.push(Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk));
  }
  return Buffer.concat(chunks);
}

function sendJson(res: ServerResponse, status: number, payload: JsonObject): void {
  res.writeHead(status, { "content-type": "application/json" });
  res.end(JSON.stringify(payload));
}

function sendEmpty(res: ServerResponse, status: number): void {
  res.writeHead(status);
  res.end();
}

function requireAuth(req: IncomingMessage): void {
  const apiKey = env("CODE_RUNTIME_API_KEY");
  if (!apiKey) return;
  const authorization = String(req.headers.authorization || "");
  if (authorization !== `Bearer ${apiKey}`) {
    throw httpError(401, "unauthorized", "invalid runtime API key");
  }
}

function requireSession(sessionId: string): RuntimeSession {
  const session = sessions.get(sessionId);
  if (!session) throw httpError(404, "session_not_found", `session ${sessionId} was not found`);
  return session;
}

function createPiRuntimeConfig(body: JsonObject, businessProfileId: string, sessionId: string): PiRuntimeConfig {
  const provider = runtimeProvider();
  const model = runtimeModel(body.model);
  const executionMode =
    env("AGENT_OS_RUNTIME_HYBRIE_EXECUTION_MODE") || env("HYBRIE_EXECUTION_MODE");
  const headers: Record<string, string> = {
    "x-stimulir-agent-runtime": "agent-os-pi",
  };
  const profileId = String(businessProfileId || "").trim();
  if (profileId) headers["x-stimulir-business-profile-id"] = profileId;
  if (executionMode) headers["x-hybrie-execution-mode"] = executionMode;

  return {
    provider,
    model,
    baseUrl: hybrieBaseUrl(),
    apiKey: hybrieApiKey(),
    apiKeyEnv: HYBRIE_API_KEY_ENV,
    thinkingLevel: runtimeThinkingLevel(),
    piWorkspaceAgentDir: PI_WORKSPACE_AGENT_DIR,
    headers,
  };
}

function agentEnv(bodyEnv: unknown, runtime: PiRuntimeConfig): Record<string, string> {
  const critical = runtimeProcessEnv(runtime);
  const merged: Record<string, string> = {};
  for (const key of [
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "HYBRIE_API_KEY",
    "HYBRIE_API_URL",
    "HYBRIE_ENDPOINT",
    "AWS_REGION",
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
  ]) {
    if (process.env[key]) merged[key] = String(process.env[key]);
  }
  if (bodyEnv && typeof bodyEnv === "object" && !Array.isArray(bodyEnv)) {
    for (const [key, value] of Object.entries(bodyEnv as JsonObject)) {
      if (typeof value === "string") merged[key] = value;
    }
  }
  Object.assign(merged, critical);
  return merged;
}

function runtimeProcessEnv(runtime: PiRuntimeConfig): Record<string, string> {
  return {
    [HYBRIE_API_KEY_ENV]: runtime.apiKey,
    HYBRIE_API_URL: runtime.baseUrl.replace(/\/v1$/g, ""),
    HYBRIE_ENDPOINT: runtime.baseUrl.replace(/\/v1$/g, ""),
    OPENAI_API_KEY: runtime.apiKey,
    OPENAI_BASE_URL: runtime.baseUrl,
    AGENT_OS_RUNTIME_PROVIDER: runtime.provider,
    AGENT_OS_RUNTIME_MODEL: runtime.model,
    AGENT_OS_RUNTIME_THINKING_LEVEL: runtime.thinkingLevel,
    CODE_RUNTIME_DEFAULT_MODEL: stimulirModelAlias(runtime.model),
    DEFAULT_AGENT_MODEL: runtime.model,
    PI_CODING_AGENT_DIR: runtime.piWorkspaceAgentDir,
  };
}

function applyRuntimeProcessEnv(runtime: PiRuntimeConfig): void {
  for (const [key, value] of Object.entries(runtimeProcessEnv(runtime))) {
    process.env[key] = value;
  }
}

function piRuntimeConfigFiles(runtime: PiRuntimeConfig): { models: string; settings: string } {
  const modelsJson = {
    providers: {
      [runtime.provider]: {
        baseUrl: runtime.baseUrl,
        api: "openai-completions",
        apiKey: runtime.apiKeyEnv,
        authHeader: true,
        headers: runtime.headers,
        compat: {
          supportsDeveloperRole: false,
          supportsReasoningEffort: false,
          supportsUsageInStreaming: true,
          supportsStrictMode: false,
        },
        models: [
          {
            id: runtime.model,
            name: `HybrIE ${runtime.model}`,
            reasoning: false,
            input: ["text"],
            contextWindow: 131072,
            maxTokens: 8192,
            cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
          },
        ],
      },
    },
  };
  const settingsJson = {
    defaultProvider: runtime.provider,
    defaultModel: runtime.model,
    defaultThinkingLevel: runtime.thinkingLevel,
    hideThinkingBlock: false,
    transport: "sse",
    retry: {
      enabled: true,
      maxRetries: 3,
      baseDelayMs: 2000,
      maxDelayMs: 60000,
    },
  };
  return {
    models: `${JSON.stringify(modelsJson, null, 2)}\n`,
    settings: `${JSON.stringify(settingsJson, null, 2)}\n`,
  };
}

async function writePiWorkspaceRuntimeConfig(vm: AgentOs, runtime: PiRuntimeConfig): Promise<void> {
  const files = piRuntimeConfigFiles(runtime);
  await vm.mkdir(runtime.piWorkspaceAgentDir, { recursive: true });
  await vm.writeFile(
    path.posix.join(runtime.piWorkspaceAgentDir, "models.json"),
    Buffer.from(files.models, "utf8"),
  );
  await vm.writeFile(
    path.posix.join(runtime.piWorkspaceAgentDir, "settings.json"),
    Buffer.from(files.settings, "utf8"),
  );
}

async function writeJsonFile(vm: AgentOs, filePath: string, payload: JsonObject): Promise<void> {
  await vm.mkdir(path.posix.dirname(filePath), { recursive: true });
  await vm.writeFile(filePath, Buffer.from(`${JSON.stringify(payload, null, 2)}\n`, "utf8"));
}

async function writeWorkspaceContextFiles(
  vm: AgentOs,
  cwd: string,
  context: JsonObject,
): Promise<void> {
  await writeJsonFile(vm, path.posix.join(STIMULIR_CONTEXT_DIR, "context.json"), context);
  if (cwd !== WORKSPACE_MOUNT) {
    await writeJsonFile(vm, path.posix.join(cwd, ".stimulir", "context.json"), context);
  }
}

function createStimulirToolKit(sessionId: string): ToolKit {
  const toolkitSession = (): RuntimeSession | null => sessions.get(sessionId) || null;
  return toolKit({
    name: "stimulir",
    description: agentOsDescription("Stimulir workspace context, capability gateway, Choreo, research, and browser tools"),
    tools: {
      context: hostTool({
        description: agentOsDescription("Return sanitized workspace, GitHub, and Linear context for this session."),
        inputSchema: z.object({}),
        execute: () => {
          const session = sessions.get(sessionId);
          if (!session) return { ok: false, error: "SESSION_NOT_FOUND" };
          return {
            ok: true,
            result: {
              sessionId: session.externalId,
              cwd: session.metadata.cwd,
              businessProfileId: session.metadata.businessProfileId,
              opsDomain: session.metadata.opsDomain,
              workspaceContext: session.metadata.workspaceContext,
              lastPrompt: session.metadata.lastPrompt || null,
            },
          };
        },
        timeout: 5000,
      }),
      repo: hostTool({
        description: agentOsDescription("Return sanitized GitHub repo context for this workspace, if one is attached."),
        inputSchema: z.object({}),
        execute: () => {
          const session = sessions.get(sessionId);
          const context = jsonObject(session?.metadata.workspaceContext);
          return {
            ok: Boolean(context.repo),
            result: context.repo || null,
          };
        },
        timeout: 5000,
      }),
      linear: hostTool({
        description: agentOsDescription("Return sanitized Linear issue identifiers and pinned task context."),
        inputSchema: z.object({}),
        execute: () => {
          const session = sessions.get(sessionId);
          const context = jsonObject(session?.metadata.workspaceContext);
          return {
            ok: Boolean(context.linear || context.linearIdentifiers || context.pinnedTasks),
            result: {
              linear: context.linear || null,
              linearIdentifiers: context.linearIdentifiers || [],
              pinnedTasks: context.pinnedTasks || [],
            },
          };
        },
        timeout: 5000,
      }),
      capabilities: hostTool({
        description: agentOsDescription(
          "List scoped Stimulir capability-gateway tools for this code-runtime session before live integration, ext-app, widget, search, research, or connector actions.",
        ),
        inputSchema: z.object({
          opsDomain: z.string().optional(),
        }),
        execute: async ({ opsDomain }) => {
          const session = toolkitSession();
          if (!session) return { ok: false, error: "SESSION_NOT_FOUND" };
          const result = await postInternalRuntimeJson(
            "/capabilities/list",
            runtimeToolPayload(session, {}, opsDomain),
          );
          return { ok: Boolean(result.capabilities), result: sanitizeForAgent(result) };
        },
        timeout: 15000,
      }),
      capability: hostTool({
        description: agentOsDescription(
          "Execute one scoped Stimulir capability-gateway tool. Returns cards, artifacts, Choreo plan ids, reconnect/confirmation cards, or data.",
        ),
        inputSchema: z.object({
          key: z.string(),
          args: z.record(z.string(), z.unknown()).optional(),
          opsDomain: z.string().optional(),
        }),
        execute: async ({ key, args, opsDomain }) => {
          const session = toolkitSession();
          if (!session) return { ok: false, error: "SESSION_NOT_FOUND" };
          const result = await postInternalRuntimeJson(
            "/capabilities/execute",
            runtimeToolPayload(
              session,
              {
                key,
                args: args || {},
              },
              opsDomain,
            ),
          );
          return { ok: result.ok !== false, result: sanitizeForAgent(result) };
        },
        timeout: 120000,
      }),
      quick_search: hostTool({
        description: agentOsDescription(
          "Search Stimulir growth signals or queue a fresh Choreo radar search for quick evidence before analysis or content work.",
        ),
        inputSchema: z.object({
          query: z.string(),
          source: z.string().optional(),
          stage: z.string().optional(),
          limit: z.number().int().min(1).max(100).optional(),
          fresh: z.boolean().optional(),
          platform: z.string().optional(),
          keywords: z.array(z.string()).optional(),
          lookbackWindow: z.string().optional(),
          useAuth: z.boolean().optional(),
          maxResults: z.number().int().min(1).max(100).optional(),
          exaMaxResults: z.number().int().min(1).max(100).optional(),
        }),
        execute: async (input) => {
          const session = toolkitSession();
          if (!session) return { ok: false, error: "SESSION_NOT_FOUND" };
          const result = await postInternalRuntimeJson(
            "/growth/search/quick",
            runtimeToolPayload(session, { ...input }, "growth_ops"),
          );
          return { ok: result.ok !== false, result: sanitizeForAgent(result) };
        },
        timeout: 120000,
      }),
      deep_research: hostTool({
        description: agentOsDescription(
          "Queue Stimulir's Choreo-backed Growth Research worker for company, prospect, or source discovery with search, browser enrichment, artifacts, and cards.",
        ),
        inputSchema: z.object({
          query: z.string().optional(),
          companies: z.array(z.string()).optional(),
          targetUrls: z.array(z.string()).optional(),
          icpContext: z.string().optional(),
          maxResults: z.number().int().min(1).max(250).optional(),
          artifactName: z.string().optional(),
          useBrowser: z.boolean().optional(),
          browserEnrichmentLimit: z.number().int().min(0).max(25).optional(),
          browserTimeoutSeconds: z.number().int().min(15).max(600).optional(),
        }),
        execute: async (input) => {
          const session = toolkitSession();
          if (!session) return { ok: false, error: "SESSION_NOT_FOUND" };
          const result = await postInternalRuntimeJson(
            "/growth/research",
            runtimeToolPayload(session, { ...input }, "growth_ops"),
          );
          return { ok: result.ok !== false, result: sanitizeForAgent(result) };
        },
        timeout: 120000,
      }),
      browser_use: hostTool({
        description: agentOsDescription(
          "Run a bounded Stimulir browser-use task through the backend worker. Prefer Choreo/research when they fit; use for explicit browser automation.",
        ),
        inputSchema: z.object({
          task: z.string(),
          cookies: z.array(z.record(z.string(), z.unknown())).optional(),
          localStorage: z.array(z.record(z.string(), z.unknown())).optional(),
          extensionContext: z.record(z.string(), z.unknown()).optional(),
          userProvidedInput: z.record(z.string(), z.unknown()).optional(),
          taskId: z.string().optional(),
          recordSession: z.boolean().optional(),
          attemptCount: z.number().int().min(1).optional(),
          browserServiceUrl: z.string().optional(),
          opsDomain: z.string().optional(),
        }),
        execute: async ({ opsDomain, ...input }) => {
          const session = toolkitSession();
          if (!session) return { ok: false, error: "SESSION_NOT_FOUND" };
          const result = await postInternalRuntimeJson(
            "/browser/task",
            runtimeToolPayload(session, { ...input }, opsDomain),
          );
          return { ok: result.ok !== false && result.success !== false, result: sanitizeForAgent(result) };
        },
        timeout: 600000,
      }),
      ai_pricing_analysis: hostTool({
        description: agentOsDescription(
          "Run Stimulir's generic AI Pricing Analysis skill harness for a workload object; returns markdown/xlsx artifact paths and computed rail costs.",
        ),
        inputSchema: z.object({
          workload: z.record(z.string(), z.unknown()),
          outputDir: z.string().optional(),
          noHybrie: z.boolean().optional(),
          opsDomain: z.string().optional(),
        }),
        execute: async ({ opsDomain, ...input }) => {
          const session = toolkitSession();
          if (!session) return { ok: false, error: "SESSION_NOT_FOUND" };
          const result = await postInternalRuntimeJson(
            "/skills/ai-pricing-analysis/run",
            runtimeToolPayload(session, { ...input }, opsDomain || "engineering_ops"),
          );
          return { ok: result.ok !== false && result.success !== false, result: sanitizeForAgent(result) };
        },
        timeout: 300000,
      }),
    },
  });
}

function createVmOptions(businessProfileId: string, sessionId: string, runtime: PiRuntimeConfig): AgentOsOptions {
  const prefix = sessionPrefix(businessProfileId, sessionId);
  return {
    software: [common, stimulirPi],
    toolKits: [createStimulirToolKit(sessionId)],
    loopbackExemptPorts: loopbackExemptPortsFor(runtime.baseUrl),
    mounts: [
      {
        path: WORKSPACE_MOUNT,
        driver: createS3Backend({
          bucket: bucketName(),
          prefix,
          region: s3Region(),
          endpoint: env("STIMULIR_AGENT_OS_S3_ENDPOINT") || undefined,
        }),
        readOnly: false,
      },
    ],
    additionalInstructions:
      [
        "You are running inside Stimulir Agent OS. Keep all project work under /workspace. Use concise checkpointed replies.",
        "Use `agentos-stimulir context`, `agentos-stimulir repo`, and `agentos-stimulir linear` for Stimulir workspace context. These tools never expose credentials.",
        "For live workspace data, integrations, provider status, widgets, ext-app cards, artifacts, search, or connector actions, use Stimulir host tools before shell/repo probes:",
        "- `agentos-stimulir capabilities` lists scoped capability-gateway tools.",
        "- `agentos-stimulir capability --key <capability> --args '{...}'` executes a Stimulir capability and returns cards/artifacts/status.",
        "- `agentos-stimulir quick_search --query <query>` searches existing signals; pass `--fresh true` for a Choreo-backed fresh radar search.",
        "- `agentos-stimulir deep_research` queues Choreo Growth Research with search/browser-use/artifacts.",
        "- `agentos-stimulir browser_use` runs a bounded browser-use task only when a browser flow is explicitly needed.",
        "- `agentos-stimulir ai_pricing_analysis` runs the generic AI pricing/cost-model harness for any AI workload; NAARS is only a fixture unless the user asks for it.",
      ].join("\n"),
  };
}

async function createRuntimeSession(sessionId: string, body: JsonObject): Promise<RuntimeSession> {
  const existing = sessions.get(sessionId);
  if (existing) return existing;

  const businessProfileId = String(body.businessProfileId || body.business_profile_id || "default");
  const cwd = normalizeWorkspacePath(String(body.cwd || WORKSPACE_MOUNT));
  const runtime = createPiRuntimeConfig(body, businessProfileId, sessionId);
  const requestMetadata = jsonObject(body.metadata);
  const workspaceContext = sanitizeForAgent({
    sessionId,
    chatMode: String(body.chatMode || "workspace"),
    opsDomain: String(body.opsDomain || "engineering"),
    cwd,
    userId: String(body.userId || ""),
    businessProfileId,
    permissionMode: String(body.permissionMode || "bypass"),
    runtime: {
      agent: "pi",
      provider: runtime.provider,
      model: runtime.model,
      s3Bucket: bucketName(),
      s3Prefix: sessionPrefix(businessProfileId, sessionId),
    },
    ...requestMetadata,
  }) as JsonObject;
  applyRuntimeProcessEnv(runtime);
  await ensureOpenAiWebhooksExportPatch();
  const vm = await AgentOs.create(createVmOptions(businessProfileId, sessionId, runtime));
  await vm.mkdir(cwd, { recursive: true });
  await writePiWorkspaceRuntimeConfig(vm, runtime);
  await writeWorkspaceContextFiles(vm, cwd, workspaceContext);

  const created = await vm.createSession("pi", {
    cwd,
    env: agentEnv(body.env, runtime),
    additionalInstructions: [
      `Use Stimulir HybrIE provider "${runtime.provider}" with model "${runtime.model}". Do not request direct Anthropic or OpenAI credentials.`,
      String(body.systemPrompt || ""),
    ]
      .filter(Boolean)
      .join("\n\n"),
  });

  const session: RuntimeSession = {
    externalId: sessionId,
    agentSessionId: created.sessionId,
    vm,
    metadata: {
      chatMode: String(body.chatMode || "workspace"),
      opsDomain: String(body.opsDomain || "engineering"),
      cwd,
      userId: String(body.userId || ""),
      businessProfileId,
      permissionMode: String(body.permissionMode || "bypass"),
      codingIntent:
        body.metadata && typeof body.metadata === "object"
          ? String((body.metadata as JsonObject).codingIntent || "")
          : undefined,
      s3Prefix: sessionPrefix(businessProfileId, sessionId),
      modelProvider: runtime.provider,
      model: runtime.model,
      hybrieBaseUrl: runtime.baseUrl,
      piAgentDir: runtime.piWorkspaceAgentDir,
      workspaceContext,
    },
    events: [],
    nextSequence: 1,
    active: true,
    promptRunning: false,
    textEmitted: false,
    textEmittedAfterToolResult: false,
    turnToolCalls: [],
    inflightToolCalls: new Map(),
    createdAt: nowIso(),
    subscribers: new Set(),
  };

  sessions.set(sessionId, session);
  vm.onSessionEvent(created.sessionId, (notification) =>
    handleAgentOsEvent(session, notification as unknown as JsonObject),
  );
  vm.onPermissionRequest(created.sessionId, (request) => {
    emit(session, "permission.requested", {
      permission_id: request.permissionId,
      action: request.description || "agent permission",
      metadata: request.params || {},
    });
  });
  emit(session, "session.started", { sessionId });
  return session;
}

function handleAgentOsEvent(session: RuntimeSession, notification: JsonObject): void {
  const params = (notification.params && typeof notification.params === "object"
    ? notification.params
    : {}) as JsonObject;
  const update = (params.update && typeof params.update === "object" ? params.update : {}) as JsonObject;
  const kind = String(update.sessionUpdate || update.type || "");
  // Diagnostic: every sessionUpdate notification we receive from the Pi
  // adapter via ACP. If `kind` is empty here, the notification didn't
  // carry a session update — the V8 sandbox or ACP transport stripped
  // the payload. Writing to stderr so it lands in `docker-compose logs`
  // alongside the request log.
  try {
    const keysSample = Object.keys(update).slice(0, 8).join(",");
    console.error(
      `[agent-os-event] session=${session.externalId} kind=${kind || "<empty>"} updateKeys=[${keysSample}]`,
    );
  } catch {}

  if (kind === "agent_message_chunk") {
    const content = (update.content && typeof update.content === "object" ? update.content : {}) as JsonObject;
    const delta = String(content.text || "");
    if (delta) {
      session.textEmitted = true;
      if (session.turnToolCalls.some((call) => call.type === "result")) {
        session.textEmittedAfterToolResult = true;
      }
      emit(session, "item.delta", {
        item_id: `assistant-${session.externalId}`,
        delta,
        content_type: "text",
      });
    }
    return;
  }

  if (kind === "agent_thought_chunk") {
    const content = (update.content && typeof update.content === "object" ? update.content : {}) as JsonObject;
    const delta = String(content.text || "");
    if (delta) {
      emit(session, "item.delta", {
        item_id: `reasoning-${session.externalId}`,
        delta,
        content_type: "reasoning",
      });
    }
    return;
  }

  if (kind === "tool_call") {
    const toolCallId = String(update.toolCallId || "");
    const name = String(update.title || "tool");
    const args = update.rawInput || {};
    session.turnToolCalls.push({
      type: "start",
      toolCallId,
      toolName: name,
      arguments: args,
    });
    // Track for the per-tool watchdog. Don't track if a kill event has
    // already fired for this id (the model retried; we want the new
    // attempt to get its own budget).
    if (toolCallId) {
      session.inflightToolCalls.set(toolCallId, {
        toolCallId,
        toolName: name,
        startedAtMs: Date.now(),
      });
    }
    emit(session, "tool_call_start", {
      tool_call_id: toolCallId,
      tool_name: name,
      arguments: args,
    });
    return;
  }

  if (kind === "tool_call_update") {
    const status = String(update.status || "");
    const toolCallId = String(update.toolCallId || "");
    const name = String(update.title || "tool");
    if (status === "completed") {
      const output = update.rawOutput || update.content || "";
      session.turnToolCalls.push({
        type: "result",
        toolCallId,
        toolName: name,
        output,
      });
      // Watchdog: clear the inflight entry — the tool returned cleanly.
      if (toolCallId) session.inflightToolCalls.delete(toolCallId);
      emit(session, "tool_call_result", {
        tool_call_id: toolCallId,
        tool_name: name,
        output,
      });
    } else if (status === "failed") {
      const error = update.rawOutput || update.content || "tool failed";
      session.turnToolCalls.push({
        type: "error",
        toolCallId,
        toolName: name,
        error,
      });
      // Watchdog: tool errored organically — drop the inflight entry so
      // the watchdog doesn't double-emit a synthetic kill on top.
      if (toolCallId) session.inflightToolCalls.delete(toolCallId);
      emit(session, "tool_call_error", {
        tool_call_id: toolCallId,
        tool_name: name,
        error,
      });
    }
  }
}

async function handlePrompt(session: RuntimeSession, body: JsonObject): Promise<void> {
  if (session.promptRunning) throw httpError(409, "turn_in_progress", "a prompt is already running");
  const systemPrompt = String(body.systemPrompt || "").trim();
  const message = [systemPrompt, String(body.message || "")]
    .filter(Boolean)
    .join("\n\n");
  if (!message.trim()) throw httpError(400, "invalid_request", "message is required");

  session.metadata.lastPrompt = sanitizeForAgent({
    message: String(body.message || ""),
    metadata: jsonObject(body.metadata),
    receivedAt: nowIso(),
  }) as JsonObject;
  await writeJsonFile(
    session.vm,
    path.posix.join(session.metadata.cwd, ".stimulir", "latest-request.json"),
    session.metadata.lastPrompt,
  );
  session.promptRunning = true;
  session.textEmitted = false;
  session.textEmittedAfterToolResult = false;
  session.turnToolCalls = [];
  // Reset the inflight registry at turn start. Any leftover entries from
  // a previous turn would otherwise be tracked against the new budget.
  session.inflightToolCalls.clear();
  emit(session, "turn.started", { sessionId: session.externalId });
  emit(session, "status_update", {
    label: "code-runtime",
    detail: `Running Pi through Agent OS via HybrIE (${session.metadata.model})`,
  });

  // Per-tool watchdog (borrowed from rl-env's pattern).
  //
  // Polls every TOOL_CALL_WATCHDOG_TICK_MS. For each inflight entry past
  // TOOL_CALL_TIMEOUT_MS, emits a synthetic `tool_call_killed` event with
  // `elapsed_ms` + `reason` and removes it from the inflight set so we
  // don't spam multiple kill events for the same call.
  //
  // We cannot actually SIGTERM the underlying subprocess (the V8 AgentOs
  // sandbox owns its tool process tree), so the emitted event is purely
  // diagnostic. That's still valuable: the chat surfaces "tool X stalled"
  // instead of a silent "Pi completed without visible output", and the
  // next turn's context includes the kill reason.
  let watchdogTimer: NodeJS.Timeout | null = null;
  if (TOOL_CALL_TIMEOUT_MS > 0) {
    watchdogTimer = setInterval(() => {
      const now = Date.now();
      for (const call of Array.from(session.inflightToolCalls.values())) {
        const elapsed = now - call.startedAtMs;
        if (elapsed <= TOOL_CALL_TIMEOUT_MS) continue;
        session.inflightToolCalls.delete(call.toolCallId);
        session.turnToolCalls.push({
          type: "killed",
          toolCallId: call.toolCallId,
          toolName: call.toolName,
          error: `tool call exceeded ${TOOL_CALL_TIMEOUT_MS}ms wall time`,
        });
        emit(session, "tool_call_killed", {
          tool_call_id: call.toolCallId,
          tool_name: call.toolName,
          elapsed_ms: elapsed,
          timeout_ms: TOOL_CALL_TIMEOUT_MS,
          reason:
            `Tool call \`${call.toolName}\` exceeded ${TOOL_CALL_TIMEOUT_MS}ms wall time. ` +
            "The V8 sandbox still owns the subprocess; this is a diagnostic event " +
            "so the chat shows the stall instead of a silent 'no visible output' failure.",
        });
      }
    }, TOOL_CALL_WATCHDOG_TICK_MS);
  }

  void (async () => {
    try {
      console.error(
        `[agent-os-prompt] starting session=${session.externalId} agentSession=${session.agentSessionId} model=${session.metadata.model} msgLen=${message.length}`,
      );
      const result = await session.vm.prompt(session.agentSessionId, message);
      console.error(
        `[agent-os-prompt] returned session=${session.externalId} textEmitted=${session.textEmitted} ` +
        `resultTextLen=${(result?.text || "").length} ` +
        `toolCallCount=${session.turnToolCalls.length} ` +
        `resultKeys=${Object.keys(result || {}).join(",")}`,
      );
      if (!session.textEmitted && result.text) {
        emit(session, "item.delta", {
          item_id: `assistant-${session.externalId}`,
          delta: result.text,
          content_type: "text",
        });
        session.textEmitted = true;
        if (session.turnToolCalls.some((call) => call.type === "result")) {
          session.textEmittedAfterToolResult = true;
        }
      }
      if (session.textEmitted && !session.textEmittedAfterToolResult) {
        await completeTurnFromToolEvidence(session);
      }
      if (!session.textEmitted) {
        const completedFromToolEvidence = await completeTurnFromToolEvidence(session);
        if (completedFromToolEvidence) {
          emit(session, "turn.ended", { sessionId: session.externalId, stopReason: "end_turn" });
          return;
        }
        emit(session, "error", {
          code: "agent_os_pi_no_visible_output",
          message:
            "Pi completed the Agent OS turn without visible output. Direct HybrIE fallback is disabled.",
        });
        emit(session, "turn.ended", { sessionId: session.externalId, stopReason: "error" });
        return;
      }
      emit(session, "turn.ended", { sessionId: session.externalId, stopReason: "end_turn" });
    } catch (error) {
      emit(session, "error", {
        code: "agent_os_prompt_failed",
        message: error instanceof Error ? error.message : String(error),
      });
      emit(session, "turn.ended", { sessionId: session.externalId, stopReason: "error" });
    } finally {
      // Watchdog MUST be cleared before promptRunning flips false. Otherwise
      // a late-firing tick could write a kill event after the turn already
      // ended, which the UI would treat as a stray tool failure on a
      // dormant session.
      if (watchdogTimer) {
        clearInterval(watchdogTimer);
        watchdogTimer = null;
      }
      session.inflightToolCalls.clear();
      session.promptRunning = false;
    }
  })();
}

async function cloneRepoIntoWorkspace(session: RuntimeSession, body: JsonObject): Promise<JsonObject> {
  const repoUrl = String(body.repoUrl || body.repo_url || "").trim();
  const clonePath = normalizeWorkspacePath(String(body.clonePath || body.clone_path || ""));
  if (!repoUrl || !clonePath) {
    throw httpError(400, "invalid_request", "repoUrl and clonePath are required");
  }

  const tempRoot = await mkdtemp(path.join(tmpdir(), "stimulir-agent-os-git-"));
  const target = path.join(tempRoot, "repo");
  const accessToken = typeof body.accessToken === "string" ? body.accessToken : "";
  const remote = accessToken
    ? repoUrl.replace(/^https:\/\/github\.com\//, `https://x-access-token:${encodeURIComponent(accessToken)}@github.com/`)
    : repoUrl;
  const requestedRef = normalizeGitRef(body.ref || body.gitRef || body.branch || "");
  const defaultBranch = normalizeGitRef(body.defaultBranch || body.default_branch || body.baseBranch || body.base_branch || "");
  const includeGitMetadata = body.includeGitMetadata !== false && body.include_git_metadata !== false;
  const clonePlan = buildClonePlan(requestedRef, defaultBranch);

  try {
    const cloneResult = await cloneWithFallback(remote, target, clonePlan);
    const imported = await importDirectory(session, target, clonePath, {
      includeGitMetadata,
    });
    const repoContext = {
      provider: "github",
      repoUrl,
      clonePath,
      requestedRef: requestedRef || null,
      clonedRef: cloneResult.branch || "remote-head",
      fallbackReason: cloneResult.fallbackReason || null,
      gitMetadataImported: includeGitMetadata,
      importedFileCount: imported,
    };
    session.metadata.workspaceContext = {
      ...session.metadata.workspaceContext,
      repo: {
        ...jsonObject(session.metadata.workspaceContext.repo),
        ...repoContext,
      },
    };
    await writeWorkspaceContextFiles(session.vm, session.metadata.cwd, session.metadata.workspaceContext);
    return {
      ok: true,
      repoUrl,
      clonePath,
      requestedRef: requestedRef || null,
      clonedRef: cloneResult.branch || "remote-head",
      fallbackReason: cloneResult.fallbackReason || null,
      importedToWorkspaceFs: true,
      importedFileCount: imported,
      importedGitMetadata: includeGitMetadata,
      s3Bucket: bucketName(),
      s3Prefix: session.metadata.s3Prefix,
    };
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    throw httpError(409, "git_clone_failed", message);
  } finally {
    await rm(tempRoot, { recursive: true, force: true });
  }
}

function normalizeGitRef(value: unknown): string {
  const raw = String(value || "").trim();
  if (!raw || raw.toUpperCase() === "HEAD") return "";
  const branch = raw.replace(/^refs\/heads\//, "");
  if (!branch || branch.startsWith("-") || branch.includes("..") || branch.includes("@{") || /[\s~^:?*\[\]\\\0]/.test(branch)) {
    return "";
  }
  return branch;
}

function buildClonePlan(requestedRef: string, defaultBranch: string): string[] {
  const candidates = [requestedRef, defaultBranch, "main", "master", "develop"].filter(Boolean);
  return [...new Set(candidates)];
}

function isMissingRemoteRefError(error: unknown): boolean {
  const text = (error instanceof Error ? error.message : String(error)).toLowerCase();
  return (
    text.includes("no such ref was fetched") ||
    text.includes("couldn't find remote ref") ||
    text.includes("could not find remote ref") ||
    text.includes("remote branch") && text.includes("not found") ||
    text.includes("remote head refers to nonexistent ref") ||
    text.includes("needed a single revision")
  );
}

async function cloneWithFallback(
  remote: string,
  target: string,
  branchCandidates: string[],
): Promise<{ branch?: string; fallbackReason?: string }> {
  const attempted: string[] = [];
  let initialError: unknown = null;

  if (branchCandidates[0]) {
    try {
      await cloneBranch(remote, target, branchCandidates[0]);
      return { branch: branchCandidates[0] };
    } catch (error) {
      initialError = error;
      attempted.push(branchCandidates[0]);
      await rm(target, { recursive: true, force: true });
      if (!isMissingRemoteRefError(error)) throw error;
    }
  } else {
    try {
      await cloneDefault(remote, target);
      return {};
    } catch (error) {
      initialError = error;
      await rm(target, { recursive: true, force: true });
      if (!isMissingRemoteRefError(error)) throw error;
    }
  }

  for (const branch of branchCandidates.slice(1)) {
    if (attempted.includes(branch)) continue;
    attempted.push(branch);
    try {
      await assertRemoteBranchExists(remote, branch);
      await cloneBranch(remote, target, branch);
      return {
        branch,
        fallbackReason: initialError instanceof Error ? initialError.message : String(initialError || ""),
      };
    } catch (error) {
      await rm(target, { recursive: true, force: true });
      if (!isMissingRemoteRefError(error)) {
        initialError = error;
      }
    }
  }

  try {
    await cloneDefault(remote, target);
    return {
      fallbackReason: initialError instanceof Error ? initialError.message : String(initialError || ""),
    };
  } catch (error) {
    throw initialError || error;
  }
}

async function cloneDefault(remote: string, target: string): Promise<void> {
  await run("git", ["clone", "--depth", "1", remote, target]);
  await run("git", ["-C", target, "rev-parse", "--verify", "HEAD"]);
}

async function cloneBranch(remote: string, target: string, branch: string): Promise<void> {
  await run("git", ["clone", "--depth", "1", "--single-branch", "--branch", branch, remote, target]);
  await run("git", ["-C", target, "rev-parse", "--verify", "HEAD"]);
}

async function assertRemoteBranchExists(remote: string, branch: string): Promise<void> {
  await run("git", ["ls-remote", "--exit-code", "--heads", remote, branch]);
}

async function importDirectory(
  session: RuntimeSession,
  sourceRoot: string,
  virtualRoot: string,
  options: { includeGitMetadata: boolean },
): Promise<number> {
  let imported = 0;
  async function walk(current: string): Promise<void> {
    for (const entry of await readdir(current, { withFileTypes: true })) {
      if (entry.name === ".git" && !options.includeGitMetadata) continue;
      const localPath = path.join(current, entry.name);
      const rel = path.relative(sourceRoot, localPath).split(path.sep).join("/");
      const virtualPath = path.posix.join(virtualRoot, rel);
      if (entry.isDirectory()) {
        await session.vm.mkdir(virtualPath, { recursive: true });
        await walk(localPath);
      } else if (entry.isFile()) {
        await session.vm.writeFile(virtualPath, await readFile(localPath));
        imported += 1;
      }
    }
  }
  await walk(sourceRoot);
  return imported;
}

function run(command: string, args: string[]): Promise<CommandResult> {
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, {
      stdio: ["ignore", "pipe", "pipe"],
      env: {
        ...process.env,
        GIT_TERMINAL_PROMPT: "0",
      },
    });
    let stdout = "";
    let stderr = "";
    child.stdout.on("data", (chunk) => {
      stdout += String(chunk);
    });
    child.stderr.on("data", (chunk) => {
      stderr += String(chunk);
    });
    child.on("error", reject);
    child.on("exit", (code) => {
      if (code === 0) resolve({ stdout, stderr });
      else reject(new Error(`${command} exited with ${code}: ${(stderr || stdout).trim()}`));
    });
  });
}

async function route(req: IncomingMessage, res: ServerResponse): Promise<void> {
  requireAuth(req);
  const url = new URL(req.url || "/", `http://${req.headers.host || "localhost"}`);
  const method = req.method || "GET";
  const pathname = url.pathname;

  if (method === "GET" && pathname === "/health") {
    sendJson(res, 200, {
      ok: true,
      service: SERVICE,
      version: VERSION,
      runtime: "agent-os-ts",
      agent: "pi",
      modelProvider: runtimeProvider(),
      model: runtimeModel(),
      hybrieBaseUrl: hybrieBaseUrl(),
      s3Bucket: bucketName(),
      s3Region: s3Region(),
      features: {
        agentOS: true,
        pi: true,
        hybrie: true,
        s3Workspace: true,
        externalCodeRuntime: false,
      },
    });
    return;
  }

  if (method === "GET" && pathname === "/v1/agents") {
    const credentialsAvailable = Boolean(hybrieApiKey());
    sendJson(res, 200, {
      agents: [
        {
          id: "pi",
          name: "Pi",
          installed: true,
          credentialsAvailable,
          runtime: "agent-os-ts",
          modelProvider: runtimeProvider(),
          model: runtimeModel(),
          hybrieBaseUrl: hybrieBaseUrl(),
        },
      ],
    });
    return;
  }

  if (method === "POST" && pathname === "/v1/credentials/refresh") {
    sendJson(res, 200, {
      ok: true,
      agent: "pi",
      runtime: "agent-os-ts",
      modelProvider: runtimeProvider(),
      model: runtimeModel(),
    });
    return;
  }

  if (method === "POST" && pathname === "/v1/sessions") {
    const body = await readJson(req);
    const sessionId = String(body.sessionId || "");
    if (!sessionId) throw httpError(400, "invalid_request", "sessionId is required");
    const session = await createRuntimeSession(sessionId, body);
    sendJson(res, 201, {
      sessionId: session.externalId,
      status: "active",
      createdAt: session.createdAt,
      agent: "pi",
      runtime: "agent-os-ts",
      modelProvider: session.metadata.modelProvider,
      model: session.metadata.model,
    });
    return;
  }

  const sessionPath = pathname.match(/^\/v1\/sessions\/([^/]+)$/);
  if (sessionPath && method === "POST") {
    const sessionId = decodeURIComponent(sessionPath[1]);
    const body = await readJson(req);
    const session = await createRuntimeSession(sessionId, {
      ...body,
      sessionId,
      chatMode: "workspace",
      opsDomain: "engineering",
      businessProfileId: String(body.businessProfileId || body.business_profile_id || "default"),
      userId: String(body.userId || ""),
    });
    sendJson(res, 201, {
      sessionId: session.externalId,
      agent: "pi",
      modelProvider: session.metadata.modelProvider,
      model: session.metadata.model,
      result: { sessionId },
    });
    return;
  }

  if (sessionPath && method === "GET") {
    const session = requireSession(decodeURIComponent(sessionPath[1]));
    sendJson(res, 200, {
      sessionId: session.externalId,
      status: session.active ? "active" : "idle",
      eventCount: session.events.length,
      metadata: session.metadata,
    });
    return;
  }

  if (sessionPath && method === "DELETE") {
    const sessionId = decodeURIComponent(sessionPath[1]);
    const session = requireSession(sessionId);
    await session.vm.dispose();
    sessions.delete(sessionId);
    sendEmpty(res, 204);
    return;
  }

  const interruptPath = pathname.match(/^\/v1\/sessions\/([^/]+)\/interrupt$/);
  if (interruptPath && method === "POST") {
    const session = requireSession(decodeURIComponent(interruptPath[1]));
    await session.vm.cancelSession(session.agentSessionId);
    session.promptRunning = false;
    emit(session, "turn.ended", { sessionId: session.externalId, stopReason: "interrupted" });
    sendJson(res, 202, { ok: true, interrupted: true });
    return;
  }

  const permissionReplyPath = pathname.match(/^\/v1\/sessions\/([^/]+)\/permissions\/([^/]+)\/reply$/);
  if (permissionReplyPath && method === "POST") {
    const session = requireSession(decodeURIComponent(permissionReplyPath[1]));
    const permissionId = decodeURIComponent(permissionReplyPath[2]);
    const body = await readJson(req);
    const decision = String(body.decision || "").toLowerCase() === "deny" ? "reject" : "once";
    await session.vm.respondPermission(session.agentSessionId, permissionId, decision);
    sendJson(res, 202, { ok: true, permissionId, decision });
    return;
  }

  const messagePath = pathname.match(/^\/v1\/sessions\/([^/]+)\/messages$/);
  if (messagePath && method === "POST") {
    const session = requireSession(decodeURIComponent(messagePath[1]));
    await handlePrompt(session, await readJson(req));
    sendJson(res, 202, { ok: true });
    return;
  }

  const streamPath = pathname.match(/^\/v1\/sessions\/([^/]+)\/events\/sse$/);
  if (streamPath && method === "GET") {
    const session = requireSession(decodeURIComponent(streamPath[1]));
    const offset = Number(url.searchParams.get("offset") || 0);
    res.writeHead(200, {
      "content-type": "text/event-stream",
      "cache-control": "no-cache",
      connection: "keep-alive",
    });
    for (const event of session.events.filter((item) => item.sequence > offset)) {
      res.write(`data: ${JSON.stringify(event)}\n\n`);
    }
    session.subscribers.add(res);
    req.on("close", () => session.subscribers.delete(res));
    return;
  }

  if (method === "POST" && pathname === "/v1/fs/mkdir") {
    const session = requireSession(String(url.searchParams.get("sessionId") || ""));
    await session.vm.mkdir(normalizeWorkspacePath(String(url.searchParams.get("path") || "")), {
      recursive: true,
    });
    sendEmpty(res, 204);
    return;
  }

  if (method === "PUT" && pathname === "/v1/fs/file") {
    const session = requireSession(String(url.searchParams.get("sessionId") || ""));
    await session.vm.writeFile(
      normalizeWorkspacePath(String(url.searchParams.get("path") || "")),
      await readBytes(req),
    );
    sendEmpty(res, 204);
    return;
  }

  if (method === "GET" && pathname === "/v1/fs/file") {
    const session = requireSession(String(url.searchParams.get("sessionId") || ""));
    const content = await session.vm.readFile(normalizeWorkspacePath(String(url.searchParams.get("path") || "")));
    res.writeHead(200, { "content-type": "application/octet-stream" });
    res.end(Buffer.from(content));
    return;
  }

  if (method === "POST" && pathname === "/v1/git/clone") {
    const body = await readJson(req);
    const session = requireSession(String(body.sessionId || body.session_id || ""));
    sendJson(res, 200, await cloneRepoIntoWorkspace(session, body));
    return;
  }

  throw httpError(404, "not_found", `${method} ${pathname} not found`);
}

function handleError(res: ServerResponse, error: unknown): void {
  const err = error as Partial<Error> & { status?: number; code?: string };
  const status = err.status || 500;
  sendJson(res, status, {
    error: {
      code: err.code || "internal_error",
      message: err.message || String(error),
    },
  });
}

async function main(): Promise<void> {
  const host = env("AGENT_OS_RUNTIME_HOST", "127.0.0.1");
  const port = Number(env("AGENT_OS_RUNTIME_PORT", "2478"));

  const server = createServer((req, res) => {
    route(req, res).catch((error) => handleError(res, error));
  });

  server.listen(port, host, () => {
    console.log(`${SERVICE} listening on http://${host}:${port}`);
  });
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
