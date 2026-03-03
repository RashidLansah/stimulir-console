import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { ArtifactPane, ArtifactFullscreen } from './ArtifactPane';
import type { ArtifactRecord } from '@/lib/types/artifacts';

vi.mock('mermaid', () => ({
  default: {
    initialize: vi.fn(),
    render: vi.fn().mockResolvedValue({ svg: '<svg>mock</svg>' }),
  },
}));

vi.mock('./ReactArtifactSandbox', () => ({
  ReactArtifactSandbox: ({ title }: { title: string }) => <div data-testid="react-sandbox">{title}</div>,
}));

function makeArtifact(overrides: Partial<ArtifactRecord> = {}): ArtifactRecord {
  return {
    id: 'art-1',
    taskId: 'task-1',
    monthKey: '2026-02',
    title: 'Monthly Summary',
    type: 'text/markdown',
    version: 1,
    content: '# Summary\n\nThis is the summary.',
    status: 'complete',
    createdAt: '2026-02-10T00:00:00Z',
    updatedAt: '2026-02-10T00:00:00Z',
    ...overrides,
  };
}

describe('ArtifactPane', () => {
  const defaultProps = {
    onClose: vi.fn(),
    onExpand: vi.fn(),
  };

  describe('header', () => {
    it('renders artifact title', () => {
      render(<ArtifactPane artifact={makeArtifact()} {...defaultProps} />);
      expect(screen.getByText('Monthly Summary')).toBeTruthy();
    });

    it('displays human-readable type for markdown', () => {
      render(<ArtifactPane artifact={makeArtifact({ type: 'text/markdown' })} {...defaultProps} />);
      expect(screen.getByText(/Document/)).toBeTruthy();
    });

    it('displays human-readable type for HTML', () => {
      render(<ArtifactPane artifact={makeArtifact({ type: 'text/html', content: '<p>Hello</p>' })} {...defaultProps} />);
      expect(screen.getByText(/Rich content/)).toBeTruthy();
    });

    it('displays human-readable type for SVG', () => {
      render(<ArtifactPane artifact={makeArtifact({ type: 'image/svg+xml', content: '<svg></svg>' })} {...defaultProps} />);
      expect(screen.getByText(/SVG graphic/)).toBeTruthy();
    });

    it('displays human-readable type for mermaid', () => {
      render(<ArtifactPane artifact={makeArtifact({ type: 'application/vnd.ant.mermaid', content: 'graph TD; A-->B' })} {...defaultProps} />);
      expect(screen.getByText(/Diagram/)).toBeTruthy();
    });

    it('displays human-readable type for react', () => {
      render(<ArtifactPane artifact={makeArtifact({ type: 'application/vnd.ant.react', content: 'export default () => <div/>' })} {...defaultProps} />);
      expect(screen.getByText(/Interactive/)).toBeTruthy();
    });

    it('displays version number', () => {
      render(<ArtifactPane artifact={makeArtifact({ version: 3 })} {...defaultProps} />);
      expect(screen.getByText(/Version 3/)).toBeTruthy();
    });
  });

  describe('content rendering', () => {
    it('renders markdown content through ReactMarkdown', () => {
      render(<ArtifactPane artifact={makeArtifact({ content: '# Hello World' })} {...defaultProps} />);
      expect(screen.getByText('Hello World')).toBeTruthy();
    });

    it('applies chat-prose class to markdown content', () => {
      const { container } = render(<ArtifactPane artifact={makeArtifact()} {...defaultProps} />);
      const prose = container.querySelector('.chat-prose');
      expect(prose).toBeTruthy();
    });

    it('renders actual HTML artifacts in an iframe', () => {
      const { container } = render(
        <ArtifactPane
          artifact={makeArtifact({
            type: 'text/html',
            content: '<div><p>Rendered HTML</p></div>',
          })}
          {...defaultProps}
        />
      );
      const iframe = container.querySelector('iframe');
      expect(iframe).toBeTruthy();
      const srcdoc = iframe?.getAttribute('srcdoc') || '';
      expect(srcdoc).toContain('Rendered HTML');
    });

    it('falls back to markdown rendering for markdown-in-HTML artifacts', () => {
      const { container } = render(
        <ArtifactPane
          artifact={makeArtifact({
            type: 'text/html',
            content: '**Bold text**\n\n## Heading\n\n- List item',
          })}
          {...defaultProps}
        />
      );
      // Should render through ReactMarkdown, so should have chat-prose
      const prose = container.querySelector('.chat-prose');
      expect(prose).toBeTruthy();
      expect(container.textContent).toContain('Bold text');
    });

    it('renders react artifacts through sandbox', () => {
      render(
        <ArtifactPane
          artifact={makeArtifact({ type: 'application/vnd.ant.react', content: 'export default () => <div/>' })}
          {...defaultProps}
        />
      );
      expect(screen.getByTestId('react-sandbox')).toBeTruthy();
    });

    it('renders unknown types as preformatted text', () => {
      const { container } = render(
        <ArtifactPane
          artifact={makeArtifact({ type: 'text/plain' as any, content: 'plain text here' })}
          {...defaultProps}
        />
      );
      const pre = container.querySelector('pre');
      expect(pre).toBeTruthy();
      expect(pre?.textContent).toBe('plain text here');
    });
  });

  describe('warm styling', () => {
    it('uses warm background on content area', () => {
      const { container } = render(<ArtifactPane artifact={makeArtifact()} {...defaultProps} />);
      const contentArea = container.querySelector('[class*="chat-bg"]');
      expect(contentArea).toBeTruthy();
    });

    it('uses warm surface color on header', () => {
      const { container } = render(<ArtifactPane artifact={makeArtifact()} {...defaultProps} />);
      const header = container.querySelector('[class*="chat-surface"]');
      expect(header).toBeTruthy();
    });
  });

  describe('artifact actions', () => {
    it('copies source content from copy menu', async () => {
      const writeText = vi.fn().mockResolvedValue(undefined);
      Object.defineProperty(navigator, 'clipboard', {
        value: { writeText },
        configurable: true,
      });

      render(<ArtifactPane artifact={makeArtifact({ content: '# Export me' })} {...defaultProps} />);
      fireEvent.click(screen.getByRole('button', { name: 'Copy artifact content' }));
      fireEvent.click(screen.getByText('Copy source'));

      await waitFor(() => {
        expect(writeText).toHaveBeenCalledWith('# Export me');
      });
    });

    it('downloads artifact content from download menu', () => {
      const createObjectURL = vi.fn().mockReturnValue('blob:artifact');
      const revokeObjectURL = vi.fn();
      const originalCreateObjectURL = URL.createObjectURL;
      const originalRevokeObjectURL = URL.revokeObjectURL;
      (URL as any).createObjectURL = createObjectURL;
      (URL as any).revokeObjectURL = revokeObjectURL;

      try {
        render(<ArtifactPane artifact={makeArtifact({ content: '# Download me' })} {...defaultProps} />);
        fireEvent.click(screen.getByRole('button', { name: 'Download artifact' }));
        fireEvent.click(screen.getByText('Download source (.md)'));
        expect(createObjectURL).toHaveBeenCalled();
        expect(revokeObjectURL).toHaveBeenCalledWith('blob:artifact');
      } finally {
        (URL as any).createObjectURL = originalCreateObjectURL;
        (URL as any).revokeObjectURL = originalRevokeObjectURL;
      }
    });

    it('publishes artifact through callback', async () => {
      const onPublish = vi.fn().mockResolvedValue(undefined);
      render(<ArtifactPane artifact={makeArtifact()} {...defaultProps} onPublish={onPublish} />);
      fireEvent.click(screen.getByRole('button', { name: 'Publish artifact' }));
      await waitFor(() => {
        expect(onPublish).toHaveBeenCalledTimes(1);
      });
    });

    it('passes rendered snapshot to publish action callbacks', async () => {
      const onPublishAction = vi.fn().mockResolvedValue(true);
      render(
        <ArtifactPane
          artifact={makeArtifact({ content: '# Snapshot Title\n\nExport body text.' })}
          {...defaultProps}
          publishActions={[{ id: 'email', label: 'Send via Email' }]}
          onPublishAction={onPublishAction}
        />
      );

      fireEvent.click(screen.getByRole('button', { name: 'Publish artifact' }));
      fireEvent.click(screen.getByText('Send via Email'));

      await waitFor(() => {
        expect(onPublishAction).toHaveBeenCalledTimes(1);
      });

      const [, , renderSnapshot] = onPublishAction.mock.calls[0];
      expect(renderSnapshot?.html).toContain('Snapshot Title');
      expect(renderSnapshot?.text).toContain('Export body text.');
    });
  });
});

describe('ArtifactFullscreen', () => {
  const defaultProps = {
    onExit: vi.fn(),
    onClose: vi.fn(),
  };

  it('renders artifact title', () => {
    render(<ArtifactFullscreen artifact={makeArtifact()} {...defaultProps} />);
    // Title appears in both fullscreen header and nested ArtifactPane
    const titles = screen.getAllByText('Monthly Summary');
    expect(titles.length).toBeGreaterThanOrEqual(1);
  });

  it('renders human-readable type in fullscreen header', () => {
    render(<ArtifactFullscreen artifact={makeArtifact()} {...defaultProps} />);
    const typeLabels = screen.getAllByText(/Document/);
    expect(typeLabels.length).toBeGreaterThanOrEqual(1);
  });

  it('shows exit fullscreen button', () => {
    render(<ArtifactFullscreen artifact={makeArtifact()} {...defaultProps} />);
    expect(screen.getByText('Exit fullscreen')).toBeTruthy();
  });

  it('shows close button', () => {
    render(<ArtifactFullscreen artifact={makeArtifact()} {...defaultProps} />);
    expect(screen.getByText('Back to chat')).toBeTruthy();
  });

  it('uses warm background for fullscreen overlay', () => {
    const { container } = render(<ArtifactFullscreen artifact={makeArtifact()} {...defaultProps} />);
    const overlay = container.querySelector('[class*="chat-bg"]');
    expect(overlay).toBeTruthy();
  });
});
