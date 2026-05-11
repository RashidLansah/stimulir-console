import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { ChatMessage } from './ChatMessage';
import type { ChatMessage as ChatMessageType } from '@/lib/types/agent-chat';

const mockUseChoreoPlan = vi.hoisted(() => vi.fn());

vi.mock('./ThinkingBlock', () => ({
  ThinkingBlock: () => <div data-testid="thinking-block" />,
}));

vi.mock('./ExtAppCardHost', () => ({
  ExtAppCardHost: ({
    cards,
  }: {
    cards: Array<{ title: string; invocationId: string }>;
  }) => (
    <div data-testid="ext-app-host">
      {cards.map((card) => `${card.title}:${card.invocationId}`).join(', ')}
    </div>
  ),
}));

vi.mock('@/lib/hooks/useChoreoPlan', () => ({
  useChoreoPlan: (planId: string | null | undefined) => mockUseChoreoPlan(planId),
}));

function defaultChoreoPlanState(overrides: Record<string, unknown> = {}) {
  return {
    plan: null,
    handoffsByTask: {},
    statuses: {},
    quiescent: false,
    andon: false,
    lastEvent: null,
    loading: false,
    error: null,
    refresh: vi.fn(),
    ...overrides,
  };
}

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
  beforeEach(() => {
    mockUseChoreoPlan.mockReset();
    mockUseChoreoPlan.mockReturnValue(defaultChoreoPlanState());
  });

  afterEach(() => {
    vi.useRealTimers();
  });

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

    it('renders the canonical reasoning block before message content when both are present', () => {
      const { container } = render(
        <ChatMessage
          message={makeMessage({ content: 'Body text', thinking: 'Analyzing context' })}
        />
      );
      const thinking = screen.getByText('Reasoning');
      const prose = container.querySelector('.chat-prose');
      expect(prose).toBeTruthy();
      expect(
        Boolean(thinking.compareDocumentPosition(prose as Node) & Node.DOCUMENT_POSITION_FOLLOWING)
      ).toBe(true);
    });

    it('does not render a skill badge when skillName is present', () => {
      render(<ChatMessage message={makeMessage({ skillName: 'Finance Close Tracker' })} />);
      expect(screen.queryByText('Finance Close Tracker')).toBeNull();
    });

    it('keeps the runtime badge without rendering the skill badge', () => {
      render(
        <ChatMessage
          message={makeMessage({
            skillName: 'Root Cause Analysis',
            runtimeLabel: 'code-runtime',
            runtimeLane: 'code-runtime',
          })}
        />
      );
      expect(screen.queryByText('Root Cause Analysis')).toBeNull();
      expect(screen.getByText('code-runtime')).toBeTruthy();
    });

    it('renders a runtime badge when runtimeLabel is present', () => {
      render(<ChatMessage message={makeMessage({ runtimeLabel: 'code-runtime', runtimeLane: 'code-runtime' })} />);
      expect(screen.getByText('code-runtime')).toBeTruthy();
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
      const blockCursor = container.querySelector('span.inline-block.h-3.w-1.animate-pulse');
      expect(blockCursor).toBeNull();
      // Inline stream activity icon was removed; progress is shown by the activity row.
      expect(screen.queryByTestId('stream-activity-icon')).toBeNull();
    });

    it('does not render a standalone cursor after streaming content parts', () => {
      const { container } = render(
        <ChatMessage
          message={makeMessage({
            status: 'streaming',
            content: 'Your April close has 49 tasks.',
            contentParts: [
              {
                type: 'text',
                text: 'Your April close has 49 tasks.',
                streaming: true,
              },
            ],
          })}
          isStreaming
        />
      );

      expect(container.querySelector('span.inline-block.h-3.w-1.animate-pulse')).toBeNull();
      expect(screen.getByText(/Your April close has 49 tasks/)).toBeTruthy();
    });

    it('keeps active skill-matched activity rows labeled with the skill', () => {
      render(
        <ChatMessage
          message={makeMessage({
            status: 'streaming',
            content: 'Checking status.',
            skillName: 'Finance Task Status',
            activity: 'Finance Task Status',
          })}
          isStreaming
        />
      );

      expect(screen.getByText('Finance Task Status...')).toBeTruthy();
      expect(screen.queryByText('Calling ext-apps...')).toBeNull();
    });

    it('shows a long-running handoff hint after 30 seconds without an app card', () => {
      vi.useFakeTimers();
      vi.setSystemTime(new Date('2026-02-10T12:01:00.000Z'));

      render(
        <ChatMessage
          message={makeMessage({
            status: 'streaming',
            content: 'Preparing the model.',
            skillName: 'Financial Modeling',
            activity: 'Writing Response',
            activityStartedAt: '2026-02-10T12:00:20.000Z',
          })}
          isStreaming
          extAppCards={[]}
        />
      );

      expect(screen.getByText(/Still preparing the skill handoff/)).toBeTruthy();
      expect(screen.getByText(/Live → Choreo/)).toBeTruthy();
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
      const thinking = screen.getByText('Reasoning');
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

    it('preserves literal line breaks and indentation in user queries', () => {
      const content = [
        'Use existing baseline for the Stimulir financial model.',
        '',
        'Pull connected data:',
        '  - Stripe revenue',
        '  - Accounting transactions',
      ].join('\n');
      const { container } = render(<ChatMessage message={makeMessage({ role: 'user', content })} />);
      const preserved = container.querySelector('.whitespace-pre-wrap');

      expect(preserved?.textContent).toBe(content);
      expect(container.querySelector('.chat-prose')).toBeNull();
      expect(screen.queryByRole('button', { name: 'Show more' })).toBeNull();
    });

    it('collapses long user queries behind a show more control', () => {
      const content = Array.from(
        { length: 12 },
        (_, index) => `Line ${index + 1}: preserve this exact financial-model prompt detail.`
      ).join('\n');
      const { container } = render(<ChatMessage message={makeMessage({ role: 'user', content })} />);
      const preserved = container.querySelector('.whitespace-pre-wrap');

      expect(preserved?.textContent).toBe(content);
      expect(container.querySelector('.max-h-32')).toBeTruthy();

      fireEvent.click(screen.getByRole('button', { name: 'Show more' }));

      expect(screen.getByRole('button', { name: 'Show less' })).toBeTruthy();
      expect(container.querySelector('.max-h-32')).toBeNull();
    });

    it('applies chat-prose class to content area', () => {
      const { container } = render(<ChatMessage message={makeMessage()} />);
      const prose = container.querySelector('.chat-prose');
      expect(prose).toBeTruthy();
      expect(prose?.className).toContain('break-words');
      expect(prose?.className).toContain('min-w-0');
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

    it('renders inline widgets embedded in contentParts text', () => {
      const widgetHtml = '<div style="font-family:system-ui,-apple-system,sans-serif;max-width:100%;padding:12px 14px;background:#fffaf5;border:1px solid #e5d4c7;border-radius:12px;"><div style="display:flex;align-items:center;justify-content:space-between;gap:12px;"><div style="font-size:18px;font-weight:700;color:#0f172a;">Month Close</div><button onclick="sendPrompt(\'Review pending tasks\')" style="padding:8px 12px;border-radius:8px;border:1px solid #c9a07a;background:#fdf5ee;color:#8b5e34;font-size:12px;font-weight:600;cursor:pointer;">Review pending tasks</button></div><div style="margin-top:10px;font-size:13px;color:#475569;">6 pending · 1 approved · 9 need context</div></div>';
      render(
        <ChatMessage
          message={makeMessage({
            content: `Here is the current close view.\n\n${widgetHtml}\n\nReview the flagged queue next.`,
            contentParts: [
              {
                type: 'text',
                text: `Here is the current close view.\n\n${widgetHtml}\n\nReview the flagged queue next.`,
              },
            ],
          })}
        />
      );
      expect(screen.getByTitle('Interactive widget')).toBeTruthy();
      expect(screen.getByText('Here is the current close view.')).toBeTruthy();
      expect(screen.getByText('Review the flagged queue next.')).toBeTruthy();
    });

    it('labels streaming widget placeholders with the active skill', () => {
      render(
        <ChatMessage
          message={makeMessage({
            status: 'streaming',
            skillName: 'Financial Modeling',
            contentParts: [
              {
                type: 'widget',
                html: '',
                streaming: true,
                widgetId: 'financial-model-baseline',
              },
            ],
          })}
          isStreaming
        />
      );

      expect(screen.getByText('Preparing Financial Modeling widget...')).toBeTruthy();
      expect(screen.queryByText('Rendering interactive widget...')).toBeNull();
    });

    it('normalizes financial-model baseline widgets into card CTA layout', () => {
      const baselineWidgetHtml = `
        <div style="max-width:100%;padding:14px;border:1px solid #dbe2ea;border-radius:12px;background:#f8fafc;">
          <h3>Choose your baseline</h3>
          <button onclick="sendPrompt('Use existing baseline — pull Stripe revenue and workspace data')" style="display:block;width:100%;margin-top:8px;">Use existing baseline — pull Stripe revenue and workspace data</button>
          <button onclick="sendPrompt('Start fresh — enter assumptions without using connected data')" style="display:block;width:100%;margin-top:8px;">Start fresh — enter assumptions without using connected data</button>
          <p>Use actual Stripe revenue and accounting data as the baseline for this financial model.</p>
        </div>
      `;

      render(
        <ChatMessage
          message={makeMessage({
            content: baselineWidgetHtml,
            contentParts: [
              {
                type: 'text',
                text: baselineWidgetHtml,
              },
            ],
          })}
        />
      );

      const iframe = screen.getByTitle('Interactive widget');
      const srcDoc = iframe.getAttribute('srcdoc') || '';
      expect(srcDoc).toContain('data-stimulir-widget="financial-model-baseline-choice"');
      expect(srcDoc).toContain('stimulir-choice-card-primary');
      expect(srcDoc).toContain('How should I seed the model?');
      expect(srcDoc).toContain('Use existing baseline — pull Stripe revenue and workspace data');
      expect(srcDoc).toContain('Start fresh — enter assumptions without using connected data');
    });

    it('renders fenced interactive html as a widget instead of a code block', () => {
      const widgetHtml = `
        <div data-stimulir-widget="choice-panel">
          <h3>Choose source</h3>
          <button onclick="sendPrompt('Start fresh')">Start fresh</button>
        </div>
      `;

      const { container } = render(
        <ChatMessage
          message={makeMessage({
            content: `Pick one:\n\n\`\`\`html\n${widgetHtml}\n\`\`\``,
            contentParts: [
              {
                type: 'text',
                text: `Pick one:\n\n\`\`\`html\n${widgetHtml}\n\`\`\``,
              },
            ],
          })}
        />
      );

      const iframe = screen.getByTitle('Interactive widget');
      expect(iframe).toBeTruthy();
      expect(iframe.getAttribute('srcdoc') || '').toContain('data-stimulir-widget="choice-panel"');
      expect(container.textContent).not.toContain('```html');
      expect(container.textContent).not.toContain('onclick=');
    });

    it('renders visible prose when legacy content exists but contentParts only contains an empty reasoning placeholder', () => {
      render(
        <ChatMessage
          message={makeMessage({
            content: 'Inspecting the repo now.',
            status: 'streaming',
            contentParts: [
              {
                type: 'reasoning',
                text: '',
                streaming: true,
              },
            ],
          })}
          isStreaming
        />
      );

      expect(screen.getByText('Inspecting the repo now.')).toBeTruthy();
      expect(screen.queryByText('Thinking')).toBeNull();
    });
  });

  describe('artifact cards', () => {
    const widgetHtml = '<div style="font-family:system-ui,-apple-system,sans-serif;max-width:100%;padding:12px 14px;background:#fffaf5;border:1px solid #e5d4c7;border-radius:12px;"><div style="display:flex;align-items:center;justify-content:space-between;gap:12px;"><div style="font-size:18px;font-weight:700;color:#0f172a;">Month Close</div><button onclick="sendPrompt(\'Review pending tasks\')" style="padding:8px 12px;border-radius:8px;border:1px solid #c9a07a;background:#fdf5ee;color:#8b5e34;font-size:12px;font-weight:600;cursor:pointer;">Review pending tasks</button></div><div style="margin-top:10px;font-size:13px;color:#475569;">6 pending · 1 approved · 9 need context</div></div>';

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
      expect(screen.queryByText('text/html')).toBeNull();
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
      expect(screen.queryByText('text/markdown')).toBeNull();
    });

    it('shows the final artifact type after artifact content is available', () => {
      const content = `<antArtifact identifier="grid" title="Financial model" type="application/vnd.stimulir.grid+json">{"type":"application/vnd.stimulir.grid+json"}</antArtifact>`;
      render(<ChatMessage message={makeMessage({ content })} onOpenArtifact={vi.fn()} />);
      expect(screen.getByText('Financial model')).toBeTruthy();
      expect(screen.getByText('application/vnd.stimulir.grid+json')).toBeTruthy();
    });

    it('renders interactive widget artifacts inline without artifact cards or artifact-only notices', () => {
      const onOpen = vi.fn();
      const content = `<antArtifact identifier="close-widget" title="Close Status Widget" type="application/vnd.stimulir.widget+html">${widgetHtml}</antArtifact>`;

      render(<ChatMessage message={makeMessage({ content })} onOpenArtifact={onOpen} />);

      expect(screen.getByTitle('Interactive widget')).toBeTruthy();
      expect(screen.queryByText('Close Status Widget')).toBeNull();
      expect(screen.queryByText('Artifact ready. Open from the card below.')).toBeNull();
      expect(onOpen).not.toHaveBeenCalled();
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

    it('uses the active skill label for running tool calls', () => {
      render(
        <ChatMessage
          message={makeMessage({
            status: 'streaming',
            skillName: 'Financial Modeling',
            toolCalls: [
              {
                id: 'generate_financial_model_workbook:inv-1',
                name: 'generate_financial_model_workbook',
                arguments: { sourcePromptRef: 'latest_user_message' },
                status: 'running',
              },
            ],
          })}
          isStreaming
        />
      );

      expect(screen.getByText('Financial Modeling...')).toBeTruthy();
      expect(screen.queryByText('Calling ext-apps...')).toBeNull();
      expect(screen.queryByText('generate_financial_model_workbook')).toBeNull();
      expect(screen.queryByText('Running...')).toBeNull();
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
      expect(screen.getByText('Result')).toBeTruthy();
    });

    it('renders ext-app cards inline for tool calls in content parts', () => {
      render(
        <ChatMessage
          message={makeMessage({
            contentParts: [
              { type: 'text', text: 'Pulling the current engineering state.' },
              {
                type: 'tool_call',
                toolCallId: 'list_linear_issues:inv-123',
                name: 'list_linear_issues',
                args: { sort: 'updated_desc' },
                status: 'completed',
                result: {
                  _invocationId: 'inv-123',
                  _extAppCards: [
                    {
                      cardId: 'linear-connect',
                      type: 'integration_connect',
                      status: 'awaiting_external',
                      title: 'Connect Linear',
                      payload: { provider: 'linear' },
                    },
                  ],
                },
              },
            ],
          })}
          extAppCards={[
            {
              cardId: 'linear-connect',
              type: 'integration_connect',
              status: 'awaiting_external',
              title: 'Connect Linear',
              payload: { provider: 'linear' },
              invocationId: 'inv-123',
              scope: {
                businessProfileId: 'bp-1',
                opsDomain: 'engineering_ops',
                mode: 'chat',
              },
            },
          ]}
        />
      );

      expect(screen.getByTestId('ext-app-host').textContent).toContain('Connect Linear:inv-123');
      expect(screen.queryByTitle('Interactive widget')).toBeNull();
      expect(screen.queryByText('Result')).toBeNull();
    });

    it('renders persisted ext-app cards from tool call results without external card state', () => {
      render(
        <ChatMessage
          message={makeMessage({
            contentParts: [
              {
                type: 'tool_call',
                toolCallId: 'generate_growth_content_chain',
                name: 'generate_growth_content_chain',
                args: {},
                status: 'completed',
                result: {
                  _invocationId: 'inv-growth',
                  _extAppCards: [
                    {
                      cardId: 'growth-content-chain',
                      type: 'growth_content_chain',
                      status: 'complete',
                      title: 'Content chain ready',
                      payload: { artifactId: 'artifact-1' },
                    },
                  ],
                },
              },
            ],
          })}
        />
      );

      expect(screen.getByTestId('ext-app-host').textContent).toContain('Content chain ready:inv-growth');
      expect(screen.queryByText('Result')).toBeNull();
    });

    it('keeps choreo supervisor ext-app cards collapsed until manually expanded', () => {
      render(
        <ChatMessage
          message={makeMessage({
            contentParts: [
              {
                type: 'tool_call',
                toolCallId: 'choreo_supervisor:inv-choreo',
                name: 'choreo_supervisor',
                args: {},
                status: 'completed',
                result: {
                  _invocationId: 'inv-choreo',
                  _extAppCards: [
                    {
                      cardId: 'choreo-plan:plan-1',
                      type: 'choreo_orchestrate_plan',
                      status: 'complete',
                      title: 'Engineering code-runtime task',
                      payload: { planId: 'plan-1' },
                    },
                  ],
                },
              },
            ],
          })}
        />
      );

      expect(screen.getByLabelText('Choreo status: Complete')).toBeTruthy();
      expect(screen.queryByTestId('ext-app-host')).toBeNull();

      fireEvent.click(screen.getByText('choreo_supervisor'));

      expect(screen.getByTestId('ext-app-host').textContent).toContain('Engineering code-runtime task:inv-choreo');
    });

    it('uses the Choreo card status for the collapsed supervisor row', () => {
      render(
        <ChatMessage
          message={makeMessage({
            contentParts: [
              {
                type: 'tool_call',
                toolCallId: 'choreo_supervisor:inv-choreo',
                name: 'choreo_supervisor',
                args: {},
                status: 'completed',
                result: {
                  _invocationId: 'inv-choreo',
                  _extAppCards: [
                    {
                      cardId: 'choreo-plan:plan-1',
                      type: 'choreo_orchestrate_plan',
                      status: 'in_progress',
                      title: 'Engineering code-runtime task',
                      payload: { planId: 'plan-1' },
                    },
                  ],
                },
              },
            ],
          })}
        />
      );

      expect(screen.getByLabelText('Choreo status: Running')).toBeTruthy();
      expect(screen.queryByLabelText('Choreo status: Complete')).toBeNull();
    });

    it('updates the collapsed Choreo supervisor row from live plan status without expansion', () => {
      mockUseChoreoPlan.mockReturnValue(defaultChoreoPlanState({
        plan: {
          plan_id: 'plan-1',
          session_id: 'session-1',
          root_slug: 'engineering',
          goal: 'Verify Choreo row status',
          summary: 'Engineering code-runtime task',
          andon: false,
          handoffs: [],
          statuses: {
            'prepare-runtime': 'success',
            'implement-with-pi': 'success',
          },
          plan: {
            session_id: 'session-1',
            root_slug: 'engineering',
            goal: 'Verify Choreo row status',
            summary: 'Engineering code-runtime task',
            tasks: [
              {
                name: 'prepare-runtime',
                type: 'worker',
                scoped_goal: 'Prepare runtime',
                depends_on: [],
                acceptance: [],
                args: {},
                max_attempts: 1,
                timeout_seconds: 60,
              },
              {
                name: 'implement-with-pi',
                type: 'worker',
                scoped_goal: 'Implement with Pi',
                depends_on: ['prepare-runtime'],
                acceptance: [],
                args: {},
                max_attempts: 1,
                timeout_seconds: 60,
              },
            ],
          },
        },
        statuses: {
          'prepare-runtime': 'success',
          'implement-with-pi': 'success',
        },
        quiescent: true,
      }));

      render(
        <ChatMessage
          message={makeMessage({
            contentParts: [
              {
                type: 'tool_call',
                toolCallId: 'choreo_supervisor:inv-choreo',
                name: 'choreo_supervisor',
                args: {},
                status: 'completed',
                result: {
                  _invocationId: 'inv-choreo',
                  _extAppCards: [
                    {
                      cardId: 'choreo-plan:plan-1',
                      type: 'choreo_orchestrate_plan',
                      status: 'in_progress',
                      title: 'Engineering code-runtime task',
                      payload: { planId: 'plan-1' },
                    },
                  ],
                },
              },
            ],
          })}
        />
      );

      expect(mockUseChoreoPlan).toHaveBeenCalledWith('plan-1');
      expect(screen.getByLabelText('Choreo status: Complete')).toBeTruthy();
      expect(screen.queryByLabelText('Choreo status: Running')).toBeNull();
      expect(screen.queryByTestId('ext-app-host')).toBeNull();
    });

    it('hoists reasoning above Choreo and status parts even when reasoning arrives later', () => {
      render(
        <ChatMessage
          message={makeMessage({
            contentParts: [
              {
                type: 'tool_call',
                toolCallId: 'choreo_supervisor:inv-choreo',
                name: 'choreo_supervisor',
                args: {},
                status: 'completed',
                result: {},
              },
              {
                type: 'status',
                label: 'Workspace FS Ready',
                phase: 'completed',
                detail: 'Agent OS workspace import completed',
              },
              {
                type: 'reasoning',
                text: 'I need to inspect the provider state.',
                streaming: false,
              },
              {
                type: 'text',
                text: 'Final answer.',
                streaming: false,
              },
            ],
          })}
        />
      );

      const reasoning = screen.getByText('Reasoning');
      const choreo = screen.getByText('choreo_supervisor');
      const status = screen.getByText('Workspace FS Ready');

      expect(Boolean(reasoning.compareDocumentPosition(choreo) & Node.DOCUMENT_POSITION_FOLLOWING)).toBe(true);
      expect(Boolean(reasoning.compareDocumentPosition(status) & Node.DOCUMENT_POSITION_FOLLOWING)).toBe(true);
    });

    it('does not render the same tool call twice when content parts already include it', () => {
      render(
        <ChatMessage
          message={makeMessage({
            contentParts: [
              {
                type: 'tool_call',
                toolCallId: 'list_linear_issues:inv-123',
                name: 'list_linear_issues',
                args: { sort: 'updated_desc' },
                status: 'completed',
                result: {
                  _invocationId: 'inv-123',
                  _extAppCards: [
                    {
                      cardId: 'linear-connect',
                      type: 'integration_connect',
                      status: 'awaiting_external',
                      title: 'Connect Linear',
                      payload: { provider: 'linear' },
                    },
                  ],
                },
              },
            ],
            toolCalls: [
              {
                id: 'list_linear_issues:inv-123',
                name: 'list_linear_issues',
                arguments: { sort: 'updated_desc' },
                status: 'completed',
                output: {
                  _invocationId: 'inv-123',
                  _extAppCards: [
                    {
                      cardId: 'linear-connect',
                      type: 'integration_connect',
                      status: 'awaiting_external',
                      title: 'Connect Linear',
                      payload: { provider: 'linear' },
                    },
                  ],
                },
              },
            ],
          })}
          extAppCards={[
            {
              cardId: 'linear-connect',
              type: 'integration_connect',
              status: 'awaiting_external',
              title: 'Connect Linear',
              payload: { provider: 'linear' },
              invocationId: 'inv-123',
              scope: {
                businessProfileId: 'bp-1',
                opsDomain: 'engineering_ops',
                mode: 'chat',
              },
            },
          ]}
        />
      );

      expect(screen.getAllByText('list_linear_issues')).toHaveLength(1);
      expect(screen.getAllByTestId('ext-app-host')).toHaveLength(1);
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
    it('renders the canonical reasoning block when thinking is present', () => {
      render(
        <ChatMessage message={makeMessage({ thinking: 'Let me analyze...' })} />
      );
      expect(screen.queryByTestId('thinking-block')).toBeNull();
      expect(screen.getByText('Reasoning')).toBeTruthy();
    });

    it('suppresses ThinkingBlock when canonical reasoning parts already exist', () => {
      render(
        <ChatMessage
          message={makeMessage({
            thinking: 'Legacy thinking text',
            contentParts: [
              {
                type: 'reasoning',
                text: 'Canonical reasoning text',
                streaming: false,
              },
            ],
          })}
        />
      );
      expect(screen.queryByTestId('thinking-block')).toBeNull();
      expect(screen.getByText('Reasoning')).toBeTruthy();
    });

    it('shows the live elapsed seconds on the visible reasoning block while streaming', () => {
      vi.useFakeTimers();
      vi.setSystemTime(new Date('2026-02-10T12:00:07Z'));

      render(
        <ChatMessage
          message={makeMessage({
            thinkingStartedAt: '2026-02-10T12:00:00Z',
            contentParts: [
              {
                type: 'reasoning',
                text: 'Inspecting the request.',
                streaming: true,
              },
            ],
          })}
          isStreaming
        />
      );

      expect(screen.getByText('Reasoning')).toBeTruthy();
      expect(screen.getByText(/7s/)).toBeTruthy();
      expect(screen.queryByTestId('thinking-block')).toBeNull();
    });

    it('keeps the elapsed seconds visible on the reasoning block after completion', () => {
      render(
        <ChatMessage
          message={makeMessage({
            thinkingDurationMs: 7000,
            contentParts: [
              {
                type: 'reasoning',
                text: 'Inspecting the request.',
                streaming: false,
              },
            ],
          })}
        />
      );

      expect(screen.getByText('Reasoning')).toBeTruthy();
      expect(screen.getByText(/7s/)).toBeTruthy();
      expect(screen.queryByTestId('thinking-block')).toBeNull();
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
