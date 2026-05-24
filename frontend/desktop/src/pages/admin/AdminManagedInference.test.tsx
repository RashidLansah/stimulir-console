/**
 * Tests for the Managed Inference (MI) overlord tab.
 *
 * These pins document the security/UX contract the admin tab must hold:
 *
 *   1. Active provider hero card renders from the GET response.
 *   2. "Verify now" fires the POST /verify endpoint and surfaces a toast.
 *   3. "Rotate credential" opens a form, posts the secret in the right body
 *      shape, and the literal plaintext never appears in the rendered DOM
 *      (only `masked_secret` from the server response).
 *   4. KPI strip converts cost_pence -> GBP with 2dp formatting.
 *   5. Period selector triggers re-fetch with the right `period` query param.
 */
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';

// Hoist the toast mock so we can assert on it from inside the test body
// (recreating `vi.fn()` per call inside the mock factory would lose calls).
const { addToastMock } = vi.hoisted(() => ({ addToastMock: vi.fn() }));

vi.mock('@/components/ui/toaster', () => ({
  useToast: () => ({ addToast: addToastMock }),
}));

const { confirmMock } = vi.hoisted(() => ({ confirmMock: vi.fn() }));
vi.mock('@/components/ui/app-dialog', () => ({
  useAppDialog: () => ({
    confirm: confirmMock,
    alert: vi.fn(),
    prompt: vi.fn(),
    select: vi.fn(),
  }),
}));

vi.mock('@/lib/api/client', () => ({
  default: {
    get: vi.fn(),
    post: vi.fn(),
    patch: vi.fn(),
    delete: vi.fn(),
  },
}));

import apiClient from '@/lib/api/client';
import { AdminManagedInference } from './AdminManagedInference';

const mockedGet = vi.mocked(apiClient.get);
const mockedPost = vi.mocked(apiClient.post);

const FIXTURE_ROW = {
  id: 'mi-1',
  provider: 'nebius',
  display_name: 'nebius-prod',
  status: 'active',
  masked_secret: 'nebius_••••••••wxyz',
  upstream_base_url: 'https://api.studio.nebius.ai',
  last_verified_at: '2026-05-24T08:30:00Z',
  last_error: null,
  updated_at: '2026-05-24T08:30:00Z',
  updated_by_email: 'overlord@stimulir.dev',
};

const FIXTURE_USAGE_THIS_MONTH = {
  period_start: '2026-05-01T00:00:00Z',
  period_end: '2026-05-31T23:59:59Z',
  total_cost_pence: 12345, // -> £123.45
  total_cost_gbp: 123.45,
  requests: 1500,
  by_workspace: [
    { business_profile_id: 'bp-1', name: 'Acme Books', requests: 1000, cost_pence: 9000 },
    { business_profile_id: 'bp-2', name: 'Beta Co', requests: 500, cost_pence: 3345 },
  ],
  by_provider: [
    { provider: 'nebius', requests: 1500, cost_pence: 12345 },
  ],
};

const FIXTURE_USAGE_LAST_MONTH = {
  ...FIXTURE_USAGE_THIS_MONTH,
  total_cost_pence: 999,
  total_cost_gbp: 9.99,
  requests: 100,
  by_workspace: [
    { business_profile_id: 'bp-1', name: 'Acme Books', requests: 100, cost_pence: 999 },
  ],
};

function primeInitialGets() {
  mockedGet.mockImplementation(async (url: string, config?: { params?: Record<string, unknown> }) => {
    if (url === '/api/v1/admin/managed-inference') {
      // Real backend response shape — pinned by:
      //   GET /api/v1/admin/managed-inference returns {configs: [...]}
      // See backend agent's admin_managed_inference.py ManagedInferenceListOut.
      // (The frontend also accepts {items}/bare-array for forward compatibility.)
      return { data: { configs: [FIXTURE_ROW] } } as never;
    }
    if (url === '/api/v1/admin/managed-inference/usage-rollup') {
      const period = config?.params?.period;
      if (period === 'last_month') {
        return { data: FIXTURE_USAGE_LAST_MONTH } as never;
      }
      return { data: FIXTURE_USAGE_THIS_MONTH } as never;
    }
    return { data: {} } as never;
  });
}

describe('AdminManagedInference', () => {
  beforeEach(() => {
    mockedGet.mockReset();
    mockedPost.mockReset();
    vi.mocked(apiClient.patch).mockReset();
    vi.mocked(apiClient.delete).mockReset();
    addToastMock.mockReset();
    confirmMock.mockReset();
  });

  it('renders the active provider hero card from the GET response', async () => {
    primeInitialGets();

    render(<AdminManagedInference />);

    await waitFor(() =>
      expect(mockedGet).toHaveBeenCalledWith(
        '/api/v1/admin/managed-inference',
      ),
    );

    // Provider label + masked secret + status badge all surface in the hero.
    expect((await screen.findAllByText('Nebius')).length).toBeGreaterThan(0);
    expect(screen.getAllByText('nebius_••••••••wxyz').length).toBeGreaterThan(0);
    const statusBadge = screen.getByTestId('active-provider-status');
    expect(within(statusBadge).queryByText(/active/i)).not.toBeNull();
  });

  it('fires the verify POST and surfaces a success toast when "Verify now" is clicked', async () => {
    primeInitialGets();
    mockedPost.mockResolvedValueOnce({ data: { ok: true } } as never);

    render(<AdminManagedInference />);

    const verifyButton = await screen.findByRole('button', { name: /verify upstream credential/i });
    fireEvent.click(verifyButton);

    await waitFor(() =>
      expect(mockedPost).toHaveBeenCalledWith(
        '/api/v1/admin/managed-inference/mi-1/verify',
      ),
    );
    await waitFor(() => expect(addToastMock).toHaveBeenCalled());
    const toastArgs = addToastMock.mock.calls[0];
    expect(String(toastArgs[0])).toMatch(/Verified Nebius/i);
    expect(toastArgs[1]).toBe('success');
  });

  it('opens the rotate form, posts the right body shape, and never leaks the plaintext secret', async () => {
    primeInitialGets();
    // POST /managed-inference (the rotate) resolves with the masked tail
    // — the server NEVER returns the plaintext.
    mockedPost.mockResolvedValueOnce({
      data: {
        id: 'mi-2',
        provider: 'nebius',
        masked_secret: 'nebius_••••••••wxyz',
        status: 'active',
      },
    } as never);

    render(<AdminManagedInference />);

    // Wait for the initial fetch so the hero renders.
    await screen.findAllByText('Nebius');

    // Click "Rotate credential" on the hero card to open the form.
    fireEvent.click(screen.getByRole('button', { name: /rotate credential/i }));

    const plaintext = 'nebius-secret-plaintext-1234wxyz';
    const secretInput = await screen.findByLabelText(/^secret$/i);
    fireEvent.change(secretInput, { target: { value: plaintext } });

    const displayNameInput = screen.getByLabelText(/display name/i);
    fireEvent.change(displayNameInput, { target: { value: 'nebius-prod-eu' } });

    const baseUrlInput = screen.getByLabelText(/upstream base url/i);
    fireEvent.change(baseUrlInput, { target: { value: 'https://api.studio.nebius.ai/v1' } });

    // Submit the rotate form — the hero card and the form both render
    // a "Rotate credential" button, so select the form's submit button
    // by walking up from the secret input to its enclosing <form> and
    // querying for type="submit".
    const formElement = secretInput.closest('form') as HTMLFormElement;
    const submitButton = within(formElement).getByRole('button', { name: /rotate credential/i });
    fireEvent.click(submitButton);

    await waitFor(() => expect(mockedPost).toHaveBeenCalledTimes(1));
    const [endpoint, body] = mockedPost.mock.calls[0];
    expect(endpoint).toBe('/api/v1/admin/managed-inference');
    expect(body).toEqual({
      provider: 'nebius',
      secret: plaintext,
      display_name: 'nebius-prod-eu',
      upstream_base_url: 'https://api.studio.nebius.ai/v1',
    });

    // Toast success surfaces with the friendly provider label.
    await waitFor(() => expect(addToastMock).toHaveBeenCalled());
    expect(String(addToastMock.mock.calls[0][0])).toMatch(/Credential rotated for Nebius/i);

    // After the rotate POST resolves, the form unmounts and the list refetches.
    await waitFor(() => {
      expect(screen.queryByLabelText(/^secret$/i)).toBeNull();
    });

    // The literal plaintext must NEVER appear anywhere in the DOM —
    // the table & hero only ever display server-returned `masked_secret`.
    expect(document.body.textContent ?? '').not.toContain(plaintext);
  });

  it('converts cost_pence -> GBP with 2dp formatting on the KPI strip', async () => {
    primeInitialGets();

    render(<AdminManagedInference />);

    // 12345 pence -> £123.45
    const costKpi = await screen.findByTestId('kpi-cost');
    expect(costKpi.textContent).toBe('£123.45');

    const requestsKpi = screen.getByTestId('kpi-requests');
    expect(requestsKpi.textContent).toBe('1,500');

    // Distinct business_profile_ids in by_workspace -> active workspaces.
    const workspacesKpi = screen.getByTestId('kpi-workspaces');
    expect(workspacesKpi.textContent).toBe('2');
  });

  it('triggers a re-fetch with the right period query param when the selector changes', async () => {
    primeInitialGets();

    render(<AdminManagedInference />);

    // Initial fetch uses period=this_month.
    await waitFor(() =>
      expect(mockedGet).toHaveBeenCalledWith(
        '/api/v1/admin/managed-inference/usage-rollup',
        { params: { period: 'this_month' } },
      ),
    );

    // Click "Last month" — re-fetch with period=last_month.
    fireEvent.click(screen.getByRole('button', { name: /last month/i }));

    await waitFor(() =>
      expect(mockedGet).toHaveBeenCalledWith(
        '/api/v1/admin/managed-inference/usage-rollup',
        { params: { period: 'last_month' } },
      ),
    );

    // KPI re-renders with the new payload (£9.99).
    await waitFor(() => {
      expect(screen.getByTestId('kpi-cost').textContent).toBe('£9.99');
    });
  });
});
