import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { LicensesListPage } from './LicensesListPage';
import { LicenseDetailPage } from './LicenseDetailPage';
import { NewLicenseWizardPage } from './NewLicenseWizardPage';
import { ToastProvider } from '@/components/ui/toaster';
import { AppDialogProvider } from '@/components/ui/app-dialog';

// Stub the pricing endpoint so the wizard's PricingExplainer doesn't try a
// real XHR (jsdom's undici dispatcher emits a noisy unhandled rejection).
vi.mock('@/lib/api/hybrie-pricing', async () => {
  const actual = await vi.importActual<typeof import('@/lib/api/hybrie-pricing')>(
    '@/lib/api/hybrie-pricing'
  );
  return {
    ...actual,
    fetchHybriePricing: vi.fn(async () => actual.DEFAULT_HYBRIE_PRICING),
  };
});

const noopLoader = () => Promise.resolve([]);

function Harness({ initialEntry }: { initialEntry: string }) {
  return (
    <ToastProvider>
      <AppDialogProvider>
        <MemoryRouter initialEntries={[initialEntry]}>
          <Routes>
            {/* Order mirrors src/main.tsx — specific paths registered before the wildcard. */}
            <Route
              path="/ops/engineering/licenses"
              element={<LicensesListPage loader={noopLoader} />}
            />
            <Route path="/ops/engineering/licenses/new" element={<NewLicenseWizardPage />} />
            <Route path="/ops/engineering/licenses/:id" element={<LicenseDetailPage />} />
            <Route
              path="/ops/engineering/*"
              element={<div data-testid="engineering-wildcard">wildcard</div>}
            />
          </Routes>
        </MemoryRouter>
      </AppDialogProvider>
    </ToastProvider>
  );
}

describe('engineering licenses routes', () => {
  it('matches /ops/engineering/licenses to the list page (more specific than the wildcard)', async () => {
    render(<Harness initialEntry="/ops/engineering/licenses" />);
    await waitFor(() => {
      expect(screen.getByTestId('licenses-list-empty')).toBeTruthy();
    });
    expect(screen.queryByTestId('engineering-wildcard')).toBeNull();
  });

  it('matches /ops/engineering/licenses/new to the wizard page', async () => {
    render(<Harness initialEntry="/ops/engineering/licenses/new" />);
    await waitFor(() => {
      expect(screen.getByText(/Issue Hybrie license/i)).toBeTruthy();
    });
  });

  it('does not steal /ops/engineering/something-else from the wildcard', () => {
    render(<Harness initialEntry="/ops/engineering/anything" />);
    expect(screen.getByTestId('engineering-wildcard')).toBeTruthy();
  });
});
