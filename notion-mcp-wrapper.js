#!/usr/bin/env node
/**
 * Minimal MCP stdio server that forwards Notion tool calls to Notion's hosted MCP JSON-RPC endpoint.
 *
 * This exists because the Console writes an MCP config referencing `node notion-mcp-wrapper.js`.
 * The agent runtime expects a stdio MCP server with `tools/list` + `tools/call`.
 */

const https = require('https');

const NOTION_TOKEN = (process.env.NOTION_TOKEN || '').trim();
const NOTION_MCP_URL = (process.env.NOTION_MCP_URL || 'https://mcp.notion.com').trim().replace(/\/+$/, '');

function sendHttpJson(url, body, headers) {
  return new Promise((resolve, reject) => {
    const u = new URL(url);
    const req = https.request(
      {
        method: 'POST',
        hostname: u.hostname,
        port: u.port || 443,
        path: u.pathname + u.search,
        headers: {
          'Content-Type': 'application/json',
          ...headers,
        },
      },
      (res) => {
        let data = '';
        res.setEncoding('utf8');
        res.on('data', (chunk) => (data += chunk));
        res.on('end', () => {
          if (res.statusCode >= 400) {
            reject(new Error(`HTTP ${res.statusCode}: ${data.slice(0, 500)}`));
            return;
          }
          try {
            resolve(JSON.parse(data));
          } catch (e) {
            reject(new Error(`Non-JSON response: ${data.slice(0, 500)}`));
          }
        });
      },
    );
    req.on('error', reject);
    req.write(JSON.stringify(body));
    req.end();
  });
}

function writeMessage(obj) {
  const json = Buffer.from(JSON.stringify(obj), 'utf8');
  process.stdout.write(`Content-Length: ${json.length}\r\n\r\n`);
  process.stdout.write(json);
}

// LSP-style framing parser.
let buffer = Buffer.alloc(0);
function tryParseMessages() {
  while (true) {
    const headerEnd = buffer.indexOf('\r\n\r\n');
    if (headerEnd === -1) return;
    const headerText = buffer.slice(0, headerEnd).toString('utf8');
    const match = /content-length:\s*(\d+)/i.exec(headerText);
    if (!match) {
      // Drop invalid header block.
      buffer = buffer.slice(headerEnd + 4);
      continue;
    }
    const length = parseInt(match[1], 10);
    const bodyStart = headerEnd + 4;
    if (buffer.length < bodyStart + length) return;
    const body = buffer.slice(bodyStart, bodyStart + length).toString('utf8');
    buffer = buffer.slice(bodyStart + length);
    let msg = null;
    try {
      msg = JSON.parse(body);
    } catch {
      continue;
    }
    void handleMessage(msg);
  }
}

const NOTION_TOOLS = [
  'notion.search',
  'notion.pages.retrieve',
  'notion.pages.create',
  'notion.pages.update',
  'notion.blocks.children.append',
  'notion.databases.create',
  'notion.databases.retrieve',
  'notion.databases.query',
];

function toolDescriptors() {
  return NOTION_TOOLS.map((name) => ({
    name,
    description: `Forwarded Notion MCP call: ${name}`,
    inputSchema: {
      type: 'object',
      additionalProperties: true,
    },
  }));
}

async function forwardNotionRpc(method, params) {
  if (!NOTION_TOKEN) {
    throw new Error('NOTION_TOKEN is not configured');
  }
  const rpcUrl = `${NOTION_MCP_URL}/v1/rpc`;
  const payload = {
    jsonrpc: '2.0',
    id: `wrap-${Date.now()}`,
    method,
    params: params || {},
  };
  const result = await sendHttpJson(rpcUrl, payload, {
    Authorization: `Bearer ${NOTION_TOKEN}`,
    'Notion-Version': '2022-06-28',
  });
  if (result && result.error) {
    throw new Error(`Notion MCP error: ${JSON.stringify(result.error).slice(0, 500)}`);
  }
  return result ? result.result : null;
}

async function handleMessage(msg) {
  if (!msg || msg.jsonrpc !== '2.0') return;
  const id = msg.id;
  const method = String(msg.method || '');
  const params = msg.params || {};

  try {
    if (method === 'initialize') {
      writeMessage({
        jsonrpc: '2.0',
        id,
        result: {
          protocolVersion: '2024-11-05',
          serverInfo: { name: 'stimulir-notion-mcp-wrapper', version: '0.1.0' },
          capabilities: { tools: { listChanged: false } },
        },
      });
      return;
    }

    if (method === 'tools/list') {
      writeMessage({ jsonrpc: '2.0', id, result: { tools: toolDescriptors() } });
      return;
    }

    if (method === 'tools/call') {
      const name = String(params.name || '');
      const args = params.arguments || {};
      if (!NOTION_TOOLS.includes(name)) {
        throw new Error(`Unknown tool: ${name}`);
      }
      const forwarded = await forwardNotionRpc(name, args);
      writeMessage({
        jsonrpc: '2.0',
        id,
        result: {
          content: [
            {
              type: 'text',
              text: JSON.stringify(forwarded ?? {}, null, 2),
            },
          ],
        },
      });
      return;
    }

    if (method === 'shutdown' || method === 'exit') {
      writeMessage({ jsonrpc: '2.0', id, result: {} });
      if (method === 'exit') process.exit(0);
      return;
    }

    // Safe defaults for other MCP surfaces.
    if (method === 'resources/list') {
      writeMessage({ jsonrpc: '2.0', id, result: { resources: [] } });
      return;
    }
    if (method === 'prompts/list') {
      writeMessage({ jsonrpc: '2.0', id, result: { prompts: [] } });
      return;
    }

    writeMessage({ jsonrpc: '2.0', id, error: { code: -32601, message: `Method not found: ${method}` } });
  } catch (err) {
    writeMessage({
      jsonrpc: '2.0',
      id,
      error: { code: -32000, message: String(err && err.message ? err.message : err) },
    });
  }
}

process.stdin.on('data', (chunk) => {
  buffer = Buffer.concat([buffer, chunk]);
  tryParseMessages();
});

process.stdin.on('end', () => process.exit(0));

