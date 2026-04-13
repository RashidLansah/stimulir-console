import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { MobileBottomTabs } from './MobileBottomTabs';

describe('MobileBottomTabs', () => {
  beforeEach(() => {
    Object.defineProperty(window, 'ResizeObserver', {
      configurable: true,
      writable: true,
      value: class {
        observe() {}
        disconnect() {}
      },
    });
  });

  it('shows the task tab by default', () => {
    render(<MobileBottomTabs active="home" onNavigate={vi.fn()} variant="inline" />);

    const labels = screen.getAllByRole('button').map((button) => button.textContent);
    expect(labels).toEqual(['Inbox', 'Task', 'Workers', 'More']);
  });

  it('hides the task tab when showHome is false', () => {
    render(<MobileBottomTabs active="inbox" onNavigate={vi.fn()} showHome={false} variant="inline" />);

    expect(screen.queryByRole('button', { name: 'Task' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Inbox' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Workers' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'More' })).toBeTruthy();
    const labels = screen.getAllByRole('button').map((button) => button.textContent);
    expect(labels).toEqual(['Inbox', 'Workers', 'More']);
  });
});
