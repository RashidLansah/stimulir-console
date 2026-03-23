import { describe, expect, it, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { ChatMessage } from './ChatMessage';
import type { ChatMessage as ChatMessageType } from '@/lib/types/agent-chat';

vi.mock('./ThinkingBlock', () => ({
  ThinkingBlock: () => <div data-testid="thinking-block" />,
}));

function makeMessage(overrides: Partial<ChatMessageType> = {}): ChatMessageType {
  return {
    id: 'msg-1',
    sessionId: 'session-1',
    role: 'assistant',
    content: 'Hello, I can help with that.',
    status: 'complete',
    createdAt: '2026-02-10T12:00:00Z',
    ...overrides,
  };
}

describe('ChatMessage', () => {
  describe('layout and structure', () => {
    it('renders assistant message with Stimulir label', () => {
      render(<ChatMessage message={makeMessage()} />);
      expect(screen.getByText('Stimulir')).toBeTruthy();
    });

    it('renders user message with You label', () => {
      render(<ChatMessage message={makeMessage({ role: 'user' })} />);
      expect(screen.getByText('You')).toBeTruthy();
    });

    it('renders avatar with S for assistant', () => {
      render(<ChatMessage message={makeMessage()} />);
      const logo = screen.getByAltText('Stimulir');
      expect(logo).toBeTruthy();
    });

    it('renders avatar with initials for user (fallback U)', () => {
      const { container } = render(<ChatMessage message={makeMessage({ role: 'user' })} />);
      const avatar = container.querySelector('.rounded-lg');
      expect(avatar?.textContent).toBe('U');
    });

    it('renders avatar with provided userInitials', () => {
      const { container } = render(
        <ChatMessage message={makeMessage({ role: 'user' })} userInitials="TN" />
      );
      const avatar = container.querySelector('.rounded-lg');
      expect(avatar?.textContent).toBe('TN');
    });

    it('applies warm background for assistant messages', () => {
      const { container } = render(<ChatMessage message={makeMessage()} />);
      const outer = container.firstChild as HTMLElement;
      expect(outer.className).toContain('chat-bg-assistant');
    });

    it('applies white background for user messages', () => {
      const { container } = render(<ChatMessage message={makeMessage({ role: 'user' })} />);
      const outer = container.firstChild as HTMLElement;
      expect(outer.className).toContain('chat-bg-user');
    });

    it('applies centered max-width container', () => {
      const { container } = render(<ChatMessage message={makeMessage()} />);
      const inner = container.querySelector('.max-w-3xl');
      expect(inner).toBeTruthy();
    });

    it('renders thinking block before message content when both are present', () => {
      const { container } = render(
        <ChatMessage
          message={makeMessage({ content: 'Body text', thinking: 'Analyzing context' })}
        />
      );
      const thinking = screen.getByTestId('thinking-block');
      const prose = container.querySelector('.chat-prose');
      expect(prose).toBeTruthy();
      expect(
        Boolean(thinking.compareDocumentPosition(prose as Node) & Node.DOCUMENT_POSITION_FOLLOWING)
      ).toBe(true);
    });
  });

  describe('streaming state', () => {
    it('does not show hardcoded Thinking indicator when streaming', () => {
      render(<ChatMessage message={makeMessage({ status: 'streaming' })} isStreaming />);
      expect(screen.queryByText('Thinking')).toBeNull();
    });

    it('does not render fallback ellipsis placeholder', () => {
      render(<ChatMessage message={makeMessage({ status: 'streaming', content: '' })} isStreaming />);
      expect(screen.queryByText('...')).toBeNull();
    });

    it('still does not render ellipsis when thinking content exists', () => {
      render(<ChatMessage message={makeMessage({ status: 'streaming', content: '', thinking: 'Analyzing' })} isStreaming />);
      expect(screen.queryByText('...')).toBeNull();
    });

    it('does not render legacy inline cursor or icon while streaming', () => {
      const { container } = render(
        <ChatMessage message={makeMessage({ content: 'partial', status: 'streaming' })} isStreaming />
      );
      // Ensure legacy pulse cursor is gone.
      const cursor = container.querySelector('span.animate-pulse.rounded-full');
      expect(cursor).toBeNull();
      // Inline stream activity icon was removed; progress is shown by the activity row.
      expect(screen.queryByTestId('stream-activity-icon')).toBeNull();
    });

    it('keeps reasoning anchored above content and shows activity below content', () => {
      const { container } = render(
        <ChatMessage
          message={makeMessage({
            status: 'streaming',
            content: 'Partial response',
            thinking: 'Reasoning...',
            activity: 'Retrieving Data',
          })}
          isStreaming
        />
      );
      const thinking = screen.getByTestId('thinking-block');
      const prose = container.querySelector('.chat-prose');
      const activity = screen.getByText('Retrieving Data...');
      expect(prose).toBeTruthy();
      expect(Boolean(thinking.compareDocumentPosition(prose as Node) & Node.DOCUMENT_POSITION_FOLLOWING)).toBe(true);
      expect(Boolean((prose as Node).compareDocumentPosition(activity) & Node.DOCUMENT_POSITION_FOLLOWING)).toBe(true);
    });

    it('does not duplicate reasoning row when thinking block is already active', () => {
      render(
        <ChatMessage
          message={makeMessage({
            status: 'streaming',
            content: '',
            thinkingStartedAt: new Date().toISOString(),
            activity: 'Reasoning',
          })}
          isStreaming
        />
      );
      expect(screen.getByTestId('thinking-block')).toBeTruthy();
      expect(screen.queryByText('Reasoning...')).toBeNull();
    });
  });

  describe('error state', () => {
    it('shows error indicator for error messages', () => {
      render(<ChatMessage message={makeMessage({ status: 'error' })} />);
      expect(screen.getByText('Error')).toBeTruthy();
    });

    it('applies red background tint for errors', () => {
      const { container } = render(<ChatMessage message={makeMessage({ status: 'error' })} />);
      const outer = container.firstChild as HTMLElement;
      expect(outer.className).toContain('bg-red-50');
    });

    it('shows retry button for error messages with onRetry', () => {
      const onRetry = vi.fn();
      render(<ChatMessage message={makeMessage({ status: 'error' })} onRetry={onRetry} />);
      expect(screen.getByText('Retry')).toBeTruthy();
    });
  });

  describe('actions', () => {
    it('renders copy button for assistant messages (hidden by default via opacity)', () => {
      render(<ChatMessage message={makeMessage()} />);
      expect(screen.getByText('Copy')).toBeTruthy();
    });

    it('renders copy button for user messages', () => {
      render(<ChatMessage message={makeMessage({ role: 'user', content: 'User note' })} />);
      expect(screen.getByText('Copy')).toBeTruthy();
    });

    it('does not render actions while streaming', () => {
      render(<ChatMessage message={makeMessage({ status: 'streaming' })} isStreaming />);
      expect(screen.queryByText('Copy')).toBeNull();
    });

    it('handles copy button click', async () => {
      const writeText = vi.fn().mockResolvedValue(undefined);
      Object.assign(navigator, { clipboard: { writeText } });
      render(<ChatMessage message={makeMessage({ content: 'Copy me' })} />);
      fireEvent.click(screen.getByText('Copy'));
      expect(writeText).toHaveBeenCalledWith('Copy me');
    });

    it('handles copy button click for user messages', async () => {
      const writeText = vi.fn().mockResolvedValue(undefined);
      Object.assign(navigator, { clipboard: { writeText } });
      render(<ChatMessage message={makeMessage({ role: 'user', content: 'Copy user text' })} />);
      fireEvent.click(screen.getByText('Copy'));
      expect(writeText).toHaveBeenCalledWith('Copy user text');
    });
  });

  describe('token display', () => {
    it('shows token count when present', () => {
      render(
        <ChatMessage
          message={makeMessage({ tokens: { total: 1234, input: 500, output: 734 } })}
        />
      );
      expect(screen.getByText('1,234 tokens')).toBeTruthy();
    });

    it('does not show tokens while streaming', () => {
      render(
        <ChatMessage
          message={makeMessage({ tokens: { total: 100, input: 50, output: 50 }, status: 'streaming' })}
          isStreaming
        />
      );
      expect(screen.queryByText('100 tokens')).toBeNull();
    });
  });

  describe('timestamp format', () => {
    it('formats timestamp as HH:MM without seconds', () => {
      render(<ChatMessage message={makeMessage({ createdAt: '2026-02-10T14:30:45Z' })} />);
      // Should show only hours and minutes
      const timeElements = screen.getAllByText(/\d{1,2}:\d{2}/);
      expect(timeElements.length).toBeGreaterThan(0);
      // Should NOT contain seconds pattern like "14:30:45"
      expect(screen.queryByText(/\d{1,2}:\d{2}:\d{2}/)).toBeNull();
    });
  });

  describe('markdown content', () => {
    it('renders markdown content through MarkdownContent', () => {
      render(<ChatMessage message={makeMessage({ content: 'Hello **world**' })} />);
      expect(screen.getByText('world')).toBeTruthy();
    });

    it('applies chat-prose class to content area', () => {
      const { container } = render(<ChatMessage message={makeMessage()} />);
      const prose = container.querySelector('.chat-prose');
      expect(prose).toBeTruthy();
    });

    it('repairs collapsed table rows before rendering markdown', () => {
      const content =
        '| Task | Amount | Status | Type | ------|------|------|------|Apple | £49.99 | pending | reconciliation |Supabase | £18.56 | needs_context | bookkeeping |';
      const { container } = render(<ChatMessage message={makeMessage({ content })} />);
      const table = container.querySelector('table');
      expect(table).toBeTruthy();
      expect(screen.getByText('Apple')).toBeTruthy();
      expect(screen.getByText('Supabase')).toBeTruthy();
    });

    it('repairs collapsed pseudo-pipe tables that use standalone I separators', () => {
      const content =
        'Pending (5)\nI Vendor I Amount I Date I ---I---I---I Apple (LinkedIn Premium) I GBP 49.99 I 18 Mar 2026 I Supabase I GBP 18.56 I 18 Mar 2026 I';
      const { container } = render(<ChatMessage message={makeMessage({ content })} />);
      const table = container.querySelector('table');
      expect(table).toBeTruthy();
      expect(screen.getByText('Vendor')).toBeTruthy();
      expect(screen.getByText('Apple (LinkedIn Premium)')).toBeTruthy();
      expect(screen.getByText('Supabase')).toBeTruthy();
    });
  });

  describe('artifact cards', () => {
    it('renders artifact cards for messages with artifacts', () => {
      const content = `Some text\n<antArtifact identifier="report" title="Monthly Report" type="text/markdown"># Report</antArtifact>\nMore text`;
      render(<ChatMessage message={makeMessage({ content })} />);
      expect(screen.getByText('Monthly Report')).toBeTruthy();
    });

    it('calls onOpenArtifact when artifact card is clicked', () => {
      const onOpen = vi.fn();
      const content = `<antArtifact identifier="report" title="Test Report" type="text/markdown"># R</antArtifact>`;
      render(<ChatMessage message={makeMessage({ content })} onOpenArtifact={onOpen} />);
      fireEvent.click(screen.getByText('Test Report'));
      expect(onOpen).toHaveBeenCalledTimes(1);
      expect(onOpen).toHaveBeenCalledWith(
        expect.objectContaining({ identifier: 'report', title: 'Test Report' })
      );
    });

    it('applies rounded-2xl styling to artifact cards', () => {
      const content = `<antArtifact identifier="a" title="Art" type="text/markdown">x</antArtifact>`;
      const { container } = render(<ChatMessage message={makeMessage({ content })} onOpenArtifact={vi.fn()} />);
      const card = container.querySelector('.rounded-2xl');
      expect(card).toBeTruthy();
    });

    it('renders visible assistant summary when artifact is present', () => {
      const content = `- Summary line\n<antArtifact identifier="a" title="Art" type="text/markdown">x</antArtifact>`;
      render(<ChatMessage message={makeMessage({ content })} onOpenArtifact={vi.fn()} />);
      // Markdown list renders without the literal "-" prefix.
      expect(screen.getByText('Summary line')).toBeTruthy();
      expect(screen.queryByText('Artifact ready. Open from the card below.')).toBeNull();
    });

    it('renders neutral artifact-only notice when no visible text exists', () => {
      const content = `<antArtifact identifier="a" title="Art" type="text/markdown">x</antArtifact>`;
      render(<ChatMessage message={makeMessage({ content })} onOpenArtifact={vi.fn()} />);
      expect(screen.getByText('Artifact ready. Open from the card below.')).toBeTruthy();
    });

    it('renders artifact card while artifact is still streaming', () => {
      const content = `<antArtifact identifier="generated-artifact" title="Generated artifact" type="text/html"></antArtifact>`;
      render(
        <ChatMessage
          message={makeMessage({ content, status: 'streaming', activity: 'Generating Artifact' })}
          isStreaming
          onOpenArtifact={vi.fn()}
        />
      );
      expect(screen.getByText('Generated artifact')).toBeTruthy();
    });

    it('renders streaming fallback artifact card even before artifact markup arrives', () => {
      render(
        <ChatMessage
          message={makeMessage({ content: 'Working on it…', status: 'streaming', activity: 'Generating Artifact' })}
          isStreaming
          onOpenArtifact={vi.fn()}
        />
      );
      expect(screen.getByText('Generated artifact')).toBeTruthy();
    });
  });

  describe('tool calls', () => {
    it('renders tool calls when present', () => {
      render(
        <ChatMessage
          message={makeMessage({
            toolCalls: [
              { id: 'tool-1', name: 'search_docs', arguments: { q: 'test' }, status: 'completed' },
            ],
          })}
        />
      );
      expect(screen.getByText('search_docs')).toBeTruthy();
    });

    it('shows expanded tool call content when toggled', () => {
      render(
        <ChatMessage
          message={makeMessage({
            toolCalls: [
              { id: 'tool-1', name: 'search', arguments: { query: 'hello' }, status: 'completed', output: 'result' },
            ],
          })}
        />
      );
      fireEvent.click(screen.getByText('search'));
      expect(screen.getByText('Arguments')).toBeTruthy();
      expect(screen.getByText('Output')).toBeTruthy();
    });
  });

  describe('attachments', () => {
    it('renders attachment badges when present', () => {
      render(
        <ChatMessage
          message={makeMessage({
            role: 'user',
            attachments: [
              { id: 'a1', type: 'file', name: 'report.pdf' },
            ],
          })}
        />
      );
      expect(screen.getByText('report.pdf')).toBeTruthy();
    });
  });

  describe('browser mode', () => {
    it('shows browser view toggle when in browser mode', () => {
      render(
        <ChatMessage
          message={makeMessage()}
          isBrowserMode
          onToggleBrowserView={vi.fn()}
        />
      );
      expect(screen.getByTitle('Show browser view')).toBeTruthy();
    });
  });

  describe('thinking block', () => {
    it('renders ThinkingBlock when thinking is present', () => {
      render(
        <ChatMessage message={makeMessage({ thinking: 'Let me analyze...' })} />
      );
      expect(screen.getByTestId('thinking-block')).toBeTruthy();
    });

    it('renders ThinkingBlock when browser steps are present', () => {
      render(
        <ChatMessage
          message={makeMessage({
            browserSteps: [{ action: 'navigate', description: 'Go to page', success: true }],
          })}
        />
      );
      expect(screen.getByTestId('thinking-block')).toBeTruthy();
    });
  });
});
