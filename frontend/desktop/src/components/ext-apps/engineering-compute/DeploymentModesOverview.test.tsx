import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render as rtlRender, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import type { ReactElement } from 'react';

import { DeploymentModesOverview } from './DeploymentModesOverview';

const alertSpy = vi.hoisted(() => vi.fn(async (_options: { title?: string }) => undefined));

vi.mock('@/components/ui/app-dialog', () => ({
  useAppDialog: vi.fn(() => ({
    alert: alertSpy,
  })),
}));

// `useNavigate()` requires a router context. Wrap every render in a
// MemoryRouter so the navigate hook resolves without exploding.
function renderWithRouter(ui: ReactElement) {
  return rtlRender(<MemoryRouter>{ui}</MemoryRouter>);
}

describe('DeploymentModesOverview', () => {
  beforeEach(() => {
    alertSpy.mockClear();
  });

  it('renders all three deployment modes with their pricing', () => {
    renderWithRouter(<DeploymentModesOverview />);

    expect(screen.getByText('BYOK')).toBeTruthy();
    expect(screen.getByText('MI')).toBeTruthy();
    expect(screen.getByText('BYOC')).toBeTruthy();

    // BYOK and MI share the £50 / month tier; BYOC carries the elevated tier
    expect(screen.getAllByText('£50 / month').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText('£200 / month')).toBeTruthy();
    expect(screen.getByText('+ £2,500 one-time setup')).toBeTruthy();
  });

  it('marks the BYOC card as coming soon with a visible badge and reduced opacity', () => {
    const { container } = renderWithRouter(<DeploymentModesOverview />);

    // The "Coming soon" badge surfaces the disabled-but-visible affordance.
    expect(screen.getByText(/Coming soon/i)).toBeTruthy();

    // BYOC card carries `opacity-60` and `aria-disabled` to communicate the
    // disabled state without hiding the card.
    const byocCard = container.querySelector('[data-mode-id="byoc"]');
    expect(byocCard).toBeTruthy();
    expect(byocCard?.className).toContain('opacity-60');
    expect(byocCard?.getAttribute('aria-disabled')).toBe('true');
  });

  it('shows the BYOC bullet points describing dedicated cloud isolation', () => {
    renderWithRouter(<DeploymentModesOverview />);
    expect(
      screen.getByText(/Dedicated cloud isolation in customer-owned AWS\/GCP\/Azure/i),
    ).toBeTruthy();
    expect(
      screen.getByText(/Adaptive routing across customer.s reserved capacity/i),
    ).toBeTruthy();
    expect(screen.getByText(/Custom SLA \+ dedicated support/i)).toBeTruthy();
    expect(
      screen.getByText(/Setup fee covers IaC provisioning \+ onboarding/i),
    ).toBeTruthy();
  });

  it('opens the waitlist dialog when the BYOC CTA is clicked', async () => {
    const user = userEvent.setup();
    renderWithRouter(<DeploymentModesOverview />);

    const joinWaitlist = screen.getByRole('button', { name: /Join waitlist/i });
    await user.click(joinWaitlist);

    expect(alertSpy).toHaveBeenCalledTimes(1);
    const call = alertSpy.mock.calls[0]?.[0];
    expect(call?.title).toMatch(/BYOC is coming soon/i);
  });

  it('does not call the dialog when interactive BYOK/MI CTAs are clicked', async () => {
    const user = userEvent.setup();
    renderWithRouter(<DeploymentModesOverview />);

    const manageProviders = screen.getByRole('button', { name: /Manage providers/i });
    const viewUsage = screen.getByRole('button', { name: /View usage/i });

    await user.click(manageProviders);
    await user.click(viewUsage);

    expect(alertSpy).not.toHaveBeenCalled();
  });
});
