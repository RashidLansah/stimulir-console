import { describe, expect, it, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { ThinkingBlock } from './ThinkingBlock';

describe('ThinkingBlock', () => {
  describe('rendering', () => {
    it('returns null when no content and not executing', () => {
      const { container } = render(<ThinkingBlock />);
      expect(container.firstChild).toBeNull();
    });

    it('renders when executing', () => {
      render(<ThinkingBlock isExecuting />);
      expect(screen.getByText('Reasoning...')).toBeTruthy();
    });

    it('renders when thinking is provided', () => {
      render(<ThinkingBlock thinking="Let me analyze..." />);
      expect(screen.getByText('Reasoning')).toBeTruthy();
    });

    it('renders when steps are provided', () => {
      render(
        <ThinkingBlock
          steps={[{ action: 'navigate', description: 'Go to page', success: true }]}
        />
      );
      expect(screen.getByText(/Navigated/)).toBeTruthy();
    });

    it('prefers Reasoning label when reasoning and steps are both present', () => {
      render(
        <ThinkingBlock
          thinking="Reasoning text"
          steps={[{ action: 'navigate', description: 'Go to page', success: true }]}
        />
      );
      expect(screen.getByText('Reasoning')).toBeTruthy();
      expect(screen.queryByText(/Navigated/)).toBeNull();
    });
  });

  describe('collapsed state', () => {
    it('shows duration when provided', () => {
      render(<ThinkingBlock thinking="test" thinkingDurationMs={3500} />);
      expect(screen.getByText(/4 seconds/)).toBeTruthy();
    });

    it('formats sub-second durations in ms', () => {
      render(<ThinkingBlock thinking="test" thinkingDurationMs={450} />);
      expect(screen.getByText(/450ms/)).toBeTruthy();
    });

    it('shows step count', () => {
      render(
        <ThinkingBlock
          steps={[
            { action: 'navigate', description: 'Step 1', success: true },
            { action: 'click', description: 'Step 2', success: true },
          ]}
        />
      );
      expect(screen.getByText(/2 steps/)).toBeTruthy();
    });

    it('shows singular step for single step', () => {
      render(
        <ThinkingBlock
          steps={[{ action: 'navigate', description: 'Step 1', success: true }]}
        />
      );
      expect(screen.getByText(/1 step(?!s)/)).toBeTruthy();
    });

    it('shows Complete badge when all steps succeed', () => {
      render(
        <ThinkingBlock
          steps={[{ action: 'navigate', description: 'Done', success: true }]}
        />
      );
      expect(screen.getByText('Complete')).toBeTruthy();
    });

    it('shows partial count when some steps fail', () => {
      render(
        <ThinkingBlock
          steps={[
            { action: 'navigate', description: 'OK', success: true },
            { action: 'click', description: 'Failed', success: false },
          ]}
        />
      );
      expect(screen.getByText('1/2')).toBeTruthy();
    });
  });

  describe('expanded state', () => {
    it('does not expose thinking content when clicked', () => {
      render(<ThinkingBlock thinking="Deep analysis here" />);
      fireEvent.click(screen.getByText('Reasoning'));
      expect(screen.getByText(/Reasoning stream captured/)).toBeTruthy();
      expect(screen.queryByText('Deep analysis here')).toBeNull();
    });

    it('does not render a second Reasoning section for hidden content', () => {
      render(<ThinkingBlock thinking="Test" traceId="trace-abc" />);
      fireEvent.click(screen.getByText('Reasoning'));
      expect(screen.getAllByText('Reasoning')).toHaveLength(1);
      expect(screen.queryByText('Test')).toBeNull();
    });

    it('shows Steps label without uppercase', () => {
      render(
        <ThinkingBlock
          steps={[{ action: 'navigate', description: 'Go', success: true }]}
        />
      );
      fireEvent.click(screen.getByText(/Navigated/));
      const label = screen.getByText('Steps');
      expect(label.className).not.toContain('uppercase');
    });

    it('shows step actions with icons', () => {
      render(
        <ThinkingBlock
          steps={[{ action: 'navigate', description: 'Go to xero.com', success: true, url: 'https://xero.com' }]}
        />
      );
      fireEvent.click(screen.getByText(/Navigated/));
      expect(screen.getByText('navigate')).toBeTruthy();
      expect(screen.getByText('Go to xero.com')).toBeTruthy();
      expect(screen.getByText('https://xero.com')).toBeTruthy();
    });

    it('shows step duration', () => {
      render(
        <ThinkingBlock
          steps={[{ action: 'click', description: 'Click button', success: true, duration_ms: 250 }]}
        />
      );
      fireEvent.click(screen.getByText(/Navigated/));
      expect(screen.getByText('250ms')).toBeTruthy();
    });

    it('shows error for failed steps', () => {
      render(
        <ThinkingBlock
          steps={[{ action: 'click', description: 'Click', success: false, error: 'Element not found' }]}
        />
      );
      fireEvent.click(screen.getByText(/Navigated/));
      expect(screen.getByText('Element not found')).toBeTruthy();
    });

    it('shows trace link when traceId is provided', () => {
      render(<ThinkingBlock thinking="test" traceId="trace-abc" />);
      fireEvent.click(screen.getByText('Reasoning'));
      expect(screen.getByText(/Reasoning stream captured/)).toBeTruthy();
      const link = screen.getByText('View full trace');
      expect(link.closest('a')?.getAttribute('href')).toBe('/admin/traces?id=trace-abc');
    });
  });

  describe('warm styling', () => {
    it('uses accent-soft background on collapsed header', () => {
      const { container } = render(<ThinkingBlock thinking="test" />);
      const button = container.querySelector('button');
      expect(button?.className).toContain('chat-accent-soft');
    });

    it('uses accent border on expanded content', () => {
      const { container } = render(
        <ThinkingBlock
          steps={[{ action: 'navigate', description: 'Go', success: true }]}
        />
      );
      fireEvent.click(screen.getByText(/Navigated/));
      const expandedContent = container.querySelector('[class*="border-l-2"]');
      expect(expandedContent?.className).toContain('chat-accent');
    });

    it('uses rounded-xl on header button', () => {
      const { container } = render(<ThinkingBlock thinking="test" />);
      const button = container.querySelector('button');
      expect(button?.className).toContain('rounded-xl');
    });
  });

  describe('toggle behavior', () => {
    it('toggles expansion on click', () => {
      render(
        <ThinkingBlock
          steps={[{ action: 'navigate', description: 'Toggle me', success: true }]}
        />
      );
      const button = screen.getByText(/Navigated/);

      fireEvent.click(button);
      expect(screen.getByText('Toggle me')).toBeTruthy();

      fireEvent.click(button);
      expect(screen.queryByText('Toggle me')).toBeNull();
    });
  });
});
