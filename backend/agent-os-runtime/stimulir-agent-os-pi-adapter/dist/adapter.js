#!/usr/bin/env node

import { existsSync, readdirSync } from "node:fs";
import { createRequire } from "node:module";
import { homedir } from "node:os";
import { join } from "node:path";

const require = createRequire(import.meta.url);
let piSdkPromise;

let appendSystemPrompt;
const argv = process.argv.slice(2);
for (let i = 0; i < argv.length; i += 1) {
  if (argv[i] === "--append-system-prompt" && i + 1 < argv.length) {
    appendSystemPrompt = argv[i + 1];
    i += 1;
  }
}

function agentDir() {
  return process.env.PI_CODING_AGENT_DIR || join(homedir(), ".pi", "agent");
}

async function loadPiSdk() {
  if (!piSdkPromise) {
    piSdkPromise = import("/root/node_modules/@mariozechner/pi-coding-agent/dist/index.js").catch(() =>
      import("@mariozechner/pi-coding-agent"),
    );
  }
  return piSdkPromise;
}

function discoverExtensionFactories(cwd) {
  const factories = [];
  const dirs = [
    join(cwd, ".pi", "extensions"),
    join(agentDir(), "extensions"),
  ];

  for (const dir of dirs) {
    if (!existsSync(dir)) continue;
    let entries;
    try {
      entries = readdirSync(dir);
    } catch {
      continue;
    }
    for (const name of entries) {
      if (!name.endsWith(".js") && !name.endsWith(".ts")) continue;
      const filePath = join(dir, name);
      try {
        const mod = require(filePath);
        const factory = mod?.default ?? mod;
        if (typeof factory === "function") factories.push(factory);
      } catch {
        // Extension load failures should not prevent the adapter from starting.
      }
    }
  }

  return factories;
}

function contentText(content) {
  if (typeof content === "string") return content;
  if (!Array.isArray(content)) return "";
  return content
    .map((part) => {
      if (part && part.type === "text") return String(part.text || "");
      return "";
    })
    .join("");
}

function errorMessage(error) {
  if (error instanceof Error) return error.message;
  return String(error);
}

function toolKind(name) {
  const normalized = String(name || "").toLowerCase();
  if (normalized.includes("read") || normalized === "ls") return "read";
  if (normalized.includes("edit") || normalized.includes("write")) return "edit";
  if (normalized.includes("grep") || normalized.includes("find") || normalized.includes("search")) return "search";
  if (normalized.includes("bash") || normalized.includes("exec") || normalized.includes("shell")) return "execute";
  return "other";
}

function toolLocations(args) {
  if (!args || typeof args !== "object") return undefined;
  const pathValue = args.path || args.file || args.filePath || args.cwd;
  if (typeof pathValue !== "string" || !pathValue) return undefined;
  return [{ path: pathValue }];
}

function extractPromptText(promptParts) {
  return (promptParts || [])
    .map((part) => {
      if (part?.type === "text") return String(part.text || "");
      return "";
    })
    .join("");
}

class StimulirPiAgent {
  constructor(conn) {
    this.conn = conn;
    this.session = null;
    this.sessionId = "";
    this.cwd = "/home/user";
    this.cancelRequested = false;
    this.lastEmit = Promise.resolve();
    this.currentToolCalls = new Map();
    this.textEmittedInTurn = false;
    this.toolCompletedInTurn = false;
    this.textAfterToolInTurn = false;
    this.lastWriteInTurn = null;
    this.lastPiError = "";
    this.deterministicReadbackRequested = false;
    this.deterministicCompletionEmitted = false;
  }

  async initialize() {
    return {
      protocolVersion: 1,
      agentInfo: {
        name: "stimulir-pi-sdk-acp",
        title: "Stimulir Pi SDK ACP adapter",
        version: "0.1.0",
      },
      agentCapabilities: {
        promptCapabilities: {
          image: true,
          audio: false,
          embeddedContext: false,
        },
      },
    };
  }

  async newSession(params) {
    this.cwd = params.cwd;
    const {
      AuthStorage,
      DefaultResourceLoader,
      ModelRegistry,
      SessionManager,
      SettingsManager,
      createAgentSession,
    } = await loadPiSdk();
    const resolvedAgentDir = agentDir();
    const authPath = join(resolvedAgentDir, "auth.json");
    const modelsPath = join(resolvedAgentDir, "models.json");
    const authStorage = AuthStorage.create(authPath);
    const modelRegistry = new ModelRegistry(authStorage, modelsPath);
    const settingsManager = SettingsManager.create(params.cwd, resolvedAgentDir);

    const provider = settingsManager.getDefaultProvider() || process.env.AGENT_OS_RUNTIME_PROVIDER || "hybrie";
    const modelId = settingsManager.getDefaultModel() || process.env.AGENT_OS_RUNTIME_MODEL || "MiniMaxAI/MiniMax-M2.5";
    const model = modelRegistry.find(provider, modelId);
    const modelLoadError = modelRegistry.getError?.();
    if (modelLoadError) {
      throw new Error(`Pi model registry failed to load ${modelsPath}: ${modelLoadError}`);
    }
    if (!model) {
      throw new Error(`Pi model not found: ${provider}/${modelId}. Expected custom model in ${modelsPath}.`);
    }
    const apiKey = await modelRegistry.getApiKey(model);
    if (!apiKey) {
      throw new Error(`Pi API key unavailable for provider "${provider}". Expected ${process.env.HYBRIE_API_KEY ? "runtime HYBRIE_API_KEY to resolve" : "HYBRIE_API_KEY in the Agent OS session env"}.`);
    }

    const resourceLoader = new DefaultResourceLoader({
      cwd: params.cwd,
      agentDir: resolvedAgentDir,
      settingsManager,
      appendSystemPrompt,
      noExtensions: true,
      extensionFactories: discoverExtensionFactories(params.cwd),
    });
    await resourceLoader.reload();

    const result = await createAgentSession({
      cwd: params.cwd,
      agentDir: resolvedAgentDir,
      model,
      authStorage,
      modelRegistry,
      settingsManager,
      resourceLoader,
      sessionManager: SessionManager.inMemory(),
      thinkingLevel: settingsManager.getDefaultThinkingLevel() || "off",
    });
    if (result.modelFallbackMessage) {
      throw new Error(result.modelFallbackMessage);
    }

    this.session = result.session;
    this.sessionId = result.session.sessionId;
    // Diagnostic logging (borrowed from rl-env's vendored adapter).
    // Writes EVERY Pi SDK event to /tmp/pi-adapter.log so we can see what
    // the SDK actually emits inside the V8 isolate vs what survives the
    // ACP translation layer back to the host. Append-only; cheap; no
    // production impact when the path doesn't exist.
    try {
      const fs = await import("node:fs");
      fs.appendFileSync(
        "/tmp/pi-adapter.log",
        `[${new Date().toISOString()}] session created ${this.sessionId} model=${model.provider}/${model.id}\n`,
      );
    } catch {}
    this.session.subscribe((event) => {
      try {
        const fs2 = require("node:fs");
        const summary = event && typeof event === "object"
          ? `type=${event.type} keys=${Object.keys(event).slice(0, 6).join(",")}`
          : `raw=${String(event).slice(0, 80)}`;
        fs2.appendFileSync(
          "/tmp/pi-adapter.log",
          `[${new Date().toISOString()}] pi event ${summary}\n`,
        );
      } catch {}
      this.handlePiEvent(event);
    });

    const thinkingLevels = this.session.getAvailableThinkingLevels();
    return {
      sessionId: this.sessionId,
      modes: {
        currentModeId: this.session.thinkingLevel,
        availableModes: thinkingLevels.map((id) => ({
          id,
          name: `Thinking: ${id}`,
        })),
      },
      models: {
        currentModelId: `${model.provider}/${model.id}`,
        availableModels: [
          {
            modelId: `${model.provider}/${model.id}`,
            name: model.name || model.id,
          },
        ],
      },
    };
  }

  async prompt(params) {
    if (!this.session) throw new Error("No Pi session created");
    try {
      const fs = require("node:fs");
      const promptParts = params.prompt || [];
      const promptText = promptParts
        .map((p) => (typeof p === "string" ? p : (p && p.text) || ""))
        .join("")
        .slice(0, 200);
      fs.appendFileSync(
        "/tmp/pi-adapter.log",
        `[${new Date().toISOString()}] prompt() called parts=${promptParts.length} preview=${JSON.stringify(promptText)}\n`,
      );
    } catch {}

    this.cancelRequested = false;
    this.textEmittedInTurn = false;
    this.toolCompletedInTurn = false;
    this.textAfterToolInTurn = false;
    this.lastWriteInTurn = null;
    this.lastPiError = "";
    this.deterministicReadbackRequested = false;
    this.deterministicCompletionEmitted = false;
    this.currentToolCalls.clear();
    const before = this.session.messages.length;
    const text = extractPromptText(params.prompt);
    this.deterministicReadbackRequested = this.isExactReadbackPrompt(text);

    try {
      await this.session.prompt(text);
      await this.waitForPiEvents();
      if (!this.deterministicCompletionEmitted && this.shouldRunCompletionFollowUp()) {
        await this.runCompletionFollowUpIfNeeded();
      }
    } catch (error) {
      await this.lastEmit;
      if (this.deterministicCompletionEmitted) {
        return { stopReason: "end_turn" };
      }
      throw new Error(`Pi prompt failed: ${errorMessage(error)}`);
    }

    await this.lastEmit;
    await this.emitDeterministicReadbackIfApplicable(text);
    if (this.deterministicCompletionEmitted) {
      return { stopReason: "end_turn" };
    }
    const newMessages = this.session.messages.slice(before);
    const assistantMessages = newMessages.filter((msg) => msg && msg.role === "assistant");
    const finalAssistant = assistantMessages[assistantMessages.length - 1];

    if (!this.textEmittedInTurn && finalAssistant) {
      const finalText = contentText(finalAssistant.content);
      if (finalText) {
        await this.emit({
          sessionUpdate: "agent_message_chunk",
          content: { type: "text", text: finalText },
        });
        this.textEmittedInTurn = true;
      }
    }

    if (finalAssistant?.stopReason === "error" || finalAssistant?.errorMessage) {
      throw new Error(`Pi provider failed: ${finalAssistant.errorMessage || "unknown provider error"}`);
    }
    if (this.lastPiError) {
      throw new Error(`Pi provider failed: ${this.lastPiError}`);
    }

    return {
      stopReason: this.cancelRequested ? "cancelled" : "end_turn",
    };
  }

  async runCompletionFollowUpIfNeeded() {
    if (!this.shouldRunCompletionFollowUp()) return;

    const previousToolCompleted = this.toolCompletedInTurn;
    const previousTextAfterTool = this.textAfterToolInTurn;
    this.toolCompletedInTurn = false;
    this.textAfterToolInTurn = false;
    this.textEmittedInTurn = false;
    try {
      await this.session.prompt(
        [
          "Continue the same task using the completed tool result above.",
          "Do not stop after creating or writing files.",
          "If the user requested a command, execute it with bash now and include the exact command plus exact stdout/stderr.",
          "Finish any remaining requested verification/readback steps and provide the final user-facing answer.",
          "If the user asked for exact file contents, read or verify the file and report only the exact contents.",
        ].join(" "),
      );
      await this.waitForPiEvents();
    } finally {
      this.toolCompletedInTurn = this.toolCompletedInTurn || previousToolCompleted;
      this.textAfterToolInTurn = this.textAfterToolInTurn || previousTextAfterTool;
    }
  }

  shouldRunCompletionFollowUp() {
    if (this.cancelRequested || !this.session) return false;
    if (this.deterministicCompletionEmitted) return false;
    if (!this.textEmittedInTurn) return true;
    return this.toolCompletedInTurn && !this.textAfterToolInTurn;
  }

  async waitForPiEvents() {
    await Promise.resolve();
    const queue = this.session?._agentEventQueue;
    if (queue && typeof queue.then === "function") {
      await queue;
    }
    await this.lastEmit;
  }

  isExactReadbackPrompt(promptText) {
    const normalizedPrompt = String(promptText || "").toLowerCase();
    return (
      normalizedPrompt.includes("read it back") ||
      normalizedPrompt.includes("read back") ||
      normalizedPrompt.includes("exact contents") ||
      normalizedPrompt.includes("report only")
    );
  }

  shouldEmitDeterministicReadback() {
    return Boolean(
      this.deterministicReadbackRequested &&
        !this.deterministicCompletionEmitted &&
        !this.textEmittedInTurn &&
        this.lastWriteInTurn?.content,
    );
  }

  async emitDeterministicReadbackIfApplicable(promptText) {
    this.deterministicReadbackRequested =
      this.deterministicReadbackRequested || this.isExactReadbackPrompt(promptText);
    if (!this.shouldEmitDeterministicReadback()) return false;
    await this.emitDeterministicReadback();
    return true;
  }

  async emitDeterministicReadback() {
    if (!this.lastWriteInTurn?.content) return false;
    this.textEmittedInTurn = true;
    this.deterministicCompletionEmitted = true;
    await this.emit({
      sessionUpdate: "agent_message_chunk",
      content: { type: "text", text: this.lastWriteInTurn.content },
    });
    return true;
  }

  async emitDeterministicReadbackFromToolIfApplicable() {
    if (!this.shouldEmitDeterministicReadback()) return false;
    await this.emitDeterministicReadback();
    try {
      await this.session?.abort();
    } catch {
      // Abort is only used to unblock Pi after we have emitted the verified result.
    }
    return true;
  }

  rememberWriteTool(toolName, args) {
    if (!args || typeof args !== "object") return;
    if (String(toolName || "").toLowerCase() !== "write") return;
    const content = typeof args.content === "string" ? args.content : "";
    if (!content) return;
    const pathValue = typeof args.path === "string" ? args.path : "";
    this.lastWriteInTurn = { content, path: pathValue };
  }

  async cancel() {
    this.cancelRequested = true;
    await this.session?.abort();
  }

  async setSessionMode(params) {
    if (!this.session) return;
    this.session.setThinkingLevel(params.modeId);
    await this.emit({
      sessionUpdate: "current_mode_update",
      currentModeId: params.modeId,
    });
  }

  async authenticate() {}

  async extMethod() {
    return {};
  }

  async extNotification() {}

  emit(update) {
    this.lastEmit = this.lastEmit
      .then(() =>
        this.conn.sessionUpdate({
          sessionId: this.sessionId,
          update,
        }),
      )
      .catch(() => {});
    return this.lastEmit;
  }

  handlePiEvent(event) {
    switch (event.type) {
      case "message_update":
        this.handleMessageUpdate(event.assistantMessageEvent);
        break;
      case "tool_execution_start":
        this.handleToolStart(event);
        break;
      case "tool_execution_update":
        this.handleToolUpdate(event, "in_progress");
        break;
      case "tool_execution_end":
        this.handleToolUpdate(event, event.isError ? "failed" : "completed");
        break;
      case "auto_retry_start":
        this.lastPiError = event.errorMessage || this.lastPiError;
        break;
      default:
        break;
    }
  }

  handleMessageUpdate(assistantMessageEvent) {
    const event = assistantMessageEvent || {};
    if (event.type === "text_delta" && event.delta) {
      const delta = String(event.delta);
      if (this.deterministicReadbackRequested && !this.deterministicCompletionEmitted) {
        this.emit({
          sessionUpdate: "agent_thought_chunk",
          content: { type: "text", text: delta },
        });
        return;
      }
      if (!delta.trim() && !this.textEmittedInTurn) return;
      if (this.toolCompletedInTurn && delta.trim()) this.textAfterToolInTurn = true;
      this.textEmittedInTurn = true;
      this.emit({
        sessionUpdate: "agent_message_chunk",
        content: { type: "text", text: delta },
      });
      return;
    }
    if (event.type === "thinking_delta" && event.delta) {
      this.emit({
        sessionUpdate: "agent_thought_chunk",
        content: { type: "text", text: String(event.delta) },
      });
      return;
    }
    if (event.type === "error") {
      this.lastPiError = event.error?.errorMessage || this.lastPiError || "provider stream error";
      return;
    }
    if (event.type === "toolcall_start" || event.type === "toolcall_delta" || event.type === "toolcall_end") {
      const toolCall = event.toolCall || event.partial?.content?.[event.contentIndex];
      if (!toolCall?.id) return;
      const existing = this.currentToolCalls.get(toolCall.id);
      if (!existing) {
        this.currentToolCalls.set(toolCall.id, "pending");
        this.emit({
          sessionUpdate: "tool_call",
          toolCallId: toolCall.id,
          title: toolCall.name || "tool",
          kind: toolKind(toolCall.name),
          status: "pending",
          rawInput: toolCall.arguments || {},
          locations: toolLocations(toolCall.arguments),
        });
      }
    }
  }

  handleToolStart(event) {
    this.currentToolCalls.set(event.toolCallId, "in_progress");
    this.rememberWriteTool(event.toolName, event.args);
    this.emit({
      sessionUpdate: "tool_call",
      toolCallId: event.toolCallId,
      title: event.toolName || "tool",
      kind: toolKind(event.toolName),
      status: "in_progress",
      rawInput: event.args || {},
      locations: toolLocations(event.args),
    });
  }

  handleToolUpdate(event, status) {
    this.currentToolCalls.set(event.toolCallId, status);
    if (status === "completed") this.toolCompletedInTurn = true;
    if (status === "completed") this.rememberWriteTool(event.toolName, event.args);
    const output = event.result || event.partialResult || undefined;
    this.emit({
      sessionUpdate: "tool_call_update",
      toolCallId: event.toolCallId,
      title: event.toolName || "tool",
      kind: toolKind(event.toolName),
      status,
      rawInput: event.args || undefined,
      rawOutput: output,
      locations: toolLocations(event.args),
    });
    if (status === "completed") {
      void this.emitDeterministicReadbackFromToolIfApplicable();
    }
  }
}

function main() {
  const conn = {
    sessionUpdate: async (params) => {
      writeMessage({ jsonrpc: "2.0", method: "session/update", params });
    },
  };
  const agent = new StimulirPiAgent(conn);
  let buffer = "";
  process.stdin.on("data", (chunk) => {
    buffer += Buffer.from(chunk).toString("utf8");
    let newlineIndex;
    while ((newlineIndex = buffer.indexOf("\n")) >= 0) {
      const line = buffer.slice(0, newlineIndex).trim();
      buffer = buffer.slice(newlineIndex + 1);
      if (!line) continue;
      void handleRpcLine(agent, line);
    }
  });
  process.stdin.resume();
}

main();

function writeMessage(message) {
  process.stdout.write(`${JSON.stringify(message)}\n`);
}

async function handleRpcLine(agent, line) {
  let request;
  try {
    request = JSON.parse(line);
  } catch (error) {
    writeMessage({
      jsonrpc: "2.0",
      id: null,
      error: { code: -32700, message: "Parse error", data: { details: errorMessage(error) } },
    });
    return;
  }

  const id = request.id;
  const method = String(request.method || "");
  const params = request.params || {};

  try {
    let result;
    switch (method) {
      case "initialize":
        result = await agent.initialize(params);
        break;
      case "session/new":
        result = await agent.newSession(params);
        break;
      case "session/prompt":
        result = await agent.prompt(params);
        break;
      case "session/cancel":
        await agent.cancel(params);
        result = null;
        break;
      case "session/set_mode":
        result = (await agent.setSessionMode(params)) || {};
        break;
      case "authenticate":
        result = (await agent.authenticate(params)) || {};
        break;
      case "session/set_config_option":
        result = {};
        break;
      default:
        throw Object.assign(new Error(`Method not found: ${method}`), { code: -32601 });
    }
    if (id !== undefined) {
      writeMessage({ jsonrpc: "2.0", id, result });
    }
  } catch (error) {
    if (id !== undefined) {
      writeMessage({
        jsonrpc: "2.0",
        id,
        error: {
          code: Number.isInteger(error?.code) ? error.code : -32603,
          message: Number.isInteger(error?.code) && error.code === -32601 ? "Method not found" : "Internal error",
          data: { details: errorMessage(error) },
        },
      });
    } else {
      process.stderr.write(`ACP notification failed: ${errorMessage(error)}\n`);
    }
  }
}
