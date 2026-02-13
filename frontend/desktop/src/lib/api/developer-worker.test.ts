import { afterEach, describe, expect, it, vi } from 'vitest';

import { createDevStream } from './developer-worker';

class MockWebSocket {
  static instances: MockWebSocket[] = [];
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSING = 2;
  static CLOSED = 3;

  url: string;
  readyState = MockWebSocket.CONNECTING;
  onopen: ((event: Event) => void) | null = null;
  onmessage: ((event: MessageEvent) => void) | null = null;
  onerror: ((event: Event) => void) | null = null;
  onclose: ((event: CloseEvent) => void) | null = null;
  send = vi.fn();

  constructor(url: string) {
    this.url = url;
    MockWebSocket.instances.push(this);
  }

  close() {
    this.readyState = MockWebSocket.CLOSED;
    this.onclose?.({} as CloseEvent);
  }
}

describe('developer worker stream api', () => {
  const originalWebSocket = globalThis.WebSocket;

  afterEach(() => {
    MockWebSocket.instances = [];
    // @ts-ignore test override
    globalThis.WebSocket = originalWebSocket;
  });

  it('includes auth token on websocket stream URL', () => {
    // @ts-ignore test override
    globalThis.WebSocket = MockWebSocket;

    const stream = createDevStream({
      sessionId: 'dev-session-1',
      authToken: 'jwt-token-123',
      onEvent: () => undefined,
    });

    stream.connect();

    expect(MockWebSocket.instances).toHaveLength(1);
    expect(MockWebSocket.instances[0].url).toContain('/api/v1/developer-worker/sessions/dev-session-1/stream');
    expect(MockWebSocket.instances[0].url).toContain('token=jwt-token-123');
  });
});
