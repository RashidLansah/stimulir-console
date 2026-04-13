import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { DesktopNavbarActionStrip } from './DesktopNavbar';

vi.mock('@/components/profile/BusinessSwitcher', () => ({
  BusinessSwitcher: () => <div data-testid="business-switcher" />,
}));

vi.mock('@/components/inbox/InboxPopover', () => ({
  InboxPopover: () => <div data-testid="inbox-popover" />,
}));

vi.mock('@/components/auth/UserProfile', () => ({
  UserProfile: () => <div data-testid="user-profile" />,
}));

vi.mock('@/components/tasks/WorkerStatusPanel', () => ({
  LiveButton: ({ onClick }: { onClick: () => void }) => (
    <button type="button" onClick={onClick}>
      Open worker status
    </button>
  ),
}));

vi.mock('@/components/tasks/TaskFilters', () => ({
  TaskFilters: () => <div data-testid="task-filters">Task filters</div>,
}));

vi.mock('@/components/brand/StimulirLogo', () => ({
  StimulirLogo: () => null,
}));

describe('DesktopNavbarActionStrip', () => {
  const baseProps = {
    density: 'compact' as const,
    workersOpen: false,
    onToggleWorkers: vi.fn(),
    pills: [
      {
        id: 'pending',
        label: 'pending',
        count: 4,
        active: false,
        onClick: vi.fn(),
        activeClassName: 'active-pill',
        idleClassName: 'idle-pill',
      },
    ],
    filters: {
      status: [],
      type: [],
      confidenceRange: [0, 100] as [number, number],
    },
    onChangeFilters: vi.fn(),
    filtersOpen: false,
    onToggleFilters: vi.fn(),
    onRefresh: vi.fn(),
    refreshing: false,
  };

  it('renders filter and refresh controls by default', () => {
    render(<DesktopNavbarActionStrip {...baseProps} />);

    expect(screen.getByTestId('task-filters')).toBeTruthy();
    expect(screen.getByTitle('Refresh task counts')).toBeTruthy();
    expect(screen.getByText('4 pending')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Open worker status' })).toBeTruthy();
  });

  it('can hide worker, pill, filter, and refresh controls for chat mode', () => {
    render(
      <DesktopNavbarActionStrip
        {...baseProps}
        showWorkerButton={false}
        showPills={false}
        showFilters={false}
        showRefresh={false}
      />
    );

    expect(screen.queryByTestId('task-filters')).toBeNull();
    expect(screen.queryByTitle('Refresh task counts')).toBeNull();
    expect(screen.queryByText('4 pending')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Open worker status' })).toBeNull();
  });

  it('can place the worker button beside the panel toggle for govern mode', () => {
    render(
      <DesktopNavbarActionStrip
        {...baseProps}
        workerButtonPlacement="before-panel-toggle"
        panelToggle={{ isOpen: true, onToggle: vi.fn() }}
      />
    );

    const refresh = screen.getByTitle('Refresh task counts');
    const worker = screen.getByRole('button', { name: 'Open worker status' });
    const panelToggle = screen.getByTitle('Toggle detail panel');

    expect(refresh.compareDocumentPosition(worker) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(worker.compareDocumentPosition(panelToggle) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
});
