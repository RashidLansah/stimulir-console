/**
 * Tests for the InferenceSettings body component used inside the
 * Business Profiles "Adaptive Inference" tab. Focused on:
 *
 *  1. The API Keys subtab renders by default with the underlying table.
 *  2. Subtab switching swaps the rendered section.
 *  3. "+ New key" opens the inline form with all five fields.
 *  4. Submitting the form POSTs to /api/v1/workspace/api-keys with the
 *     expected body shape (name, env, credit/expiration fields).
 *  5. Optional fields are omitted from the payload when left at defaults.
 *
 * The underlying ext-app components (AccessKeysTable, BYOKGrid, etc.) are
 * mocked — their behavior is covered by their own tests. No MemoryRouter
 * is needed because the body is router-free.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';

// ---- Mock the heavy ext-app components ----
vi.mock('@/components/ext-apps/engineering-compute', () => ({
  AccessKeysTable: ({ rows }: { rows: unknown[] }) => (
    <div data-testid="mock-access-keys-table" data-rows={rows.length} />
  ),
  AccessKeyRevealOnce: () => <div data-testid="mock-access-key-reveal" />,
  BYOKGrid: () => <div data-testid="mock-byok-grid" />,
  BYOKAddForm: () => <div data-testid="mock-byok-add-form" />,
  UsageChart: () => <div data-testid="mock-usage-chart" />,
  UsageTable: () => <div data-testid="mock-usage-table" />,
}));

vi.mock('@/lib/api/client', () => ({
  default: {
    get: vi.fn(),
    post: vi.fn(),
  },
}));

const addToastMock = vi.fn();
vi.mock('@/components/ui/toaster', () => ({
  useToast: () => ({ addToast: addToastMock }),
}));

// useAppDialog requires AppDialogProvider in the tree — easier to stub
// the hook directly for these focused render tests.
const confirmDialogMock = vi.fn(async () => true);
vi.mock('@/components/ui/app-dialog', () => ({
  useAppDialog: () => ({
    confirm: confirmDialogMock,
    alert: vi.fn(),
    prompt: vi.fn(),
    select: vi.fn(),
  }),
}));

const useBusinessMock = vi.fn();
vi.mock('@/lib/business-context', () => ({
  useBusiness: () => useBusinessMock(),
}));

import apiClient from '@/lib/api/client';
import { InferenceSettings } from './InferenceSettings';

const mockedGet = vi.mocked(apiClient.get);
const mockedPost = vi.mocked(apiClient.post);

function renderInferenceSettings(props: { businessProfileId?: string } = {}) {
  const { businessProfileId = 'bp-1' } = props;
  return render(<InferenceSettings businessProfileId={businessProfileId} />);
}

describe('InferenceSettings', () => {
  beforeEach(() => {
    mockedGet.mockReset();
    mockedPost.mockReset();
    addToastMock.mockReset();
    useBusinessMock.mockReturnValue({ activeProfile: { id: 'bp-1', name: 'Acme' } });
    // Default: an empty list of keys.
    mockedGet.mockResolvedValue({ data: { api_keys: [] } });
  });

  it('renders the API Keys subtab by default', async () => {
    renderInferenceSettings();

    expect(screen.getByTestId('inference-settings')).toBeTruthy();
    // API Keys panel header + the underlying table mock.
    expect(await screen.findByText(/Workspace API keys/i)).toBeTruthy();
    expect(screen.getByTestId('mock-access-keys-table')).toBeTruthy();
    expect(screen.getByTestId('inference-section-api-keys')).toBeTruthy();
  });

  it('switches subtabs when each tab is clicked', async () => {
    renderInferenceSettings();

    // API Keys panel is up first.
    expect(screen.getByTestId('inference-section-api-keys')).toBeTruthy();

    // Switch to BYOK.
    fireEvent.click(screen.getByTestId('inference-subtab-byok'));
    expect(await screen.findByTestId('inference-section-byok')).toBeTruthy();
    expect(screen.getByText(/Bring-your-own-key credentials/i)).toBeTruthy();
    expect(screen.getByTestId('mock-byok-grid')).toBeTruthy();

    // Switch to Usage.
    fireEvent.click(screen.getByTestId('inference-subtab-usage'));
    expect(await screen.findByTestId('inference-section-usage')).toBeTruthy();
    const usageSection = screen.getByTestId('inference-section-usage');
    expect(within(usageSection).getByRole('heading', { name: 'Usage' })).toBeTruthy();
    expect(screen.getByTestId('mock-usage-chart')).toBeTruthy();
    expect(screen.getByTestId('mock-usage-table')).toBeTruthy();
  });

  it('opens the "+ New key" form when the button is clicked', async () => {
    renderInferenceSettings();

    expect(screen.queryByTestId('inference-new-key-form')).toBeNull();

    fireEvent.click(screen.getByTestId('inference-new-key-button'));

    const form = await screen.findByTestId('inference-new-key-form');
    expect(form).toBeTruthy();
    // The five field labels are present in the inline form.
    expect(within(form).getByLabelText(/Name/i)).toBeTruthy();
    expect(within(form).getByLabelText(/Environment/i)).toBeTruthy();
    expect(within(form).getByLabelText(/Credit limit/i)).toBeTruthy();
    expect(within(form).getByLabelText(/Reset limit every/i)).toBeTruthy();
    expect(within(form).getByLabelText(/Expiration/i)).toBeTruthy();
  });

  it('submits the new key form with the expected body shape', async () => {
    mockedPost.mockResolvedValueOnce({
      data: { id: 'key-123', key: 'sk-stim-fake-secret', prefix: 'sk-stim-abc', name: 'prod-default', env: 'prod' },
    });

    renderInferenceSettings();

    fireEvent.click(screen.getByTestId('inference-new-key-button'));
    const form = await screen.findByTestId('inference-new-key-form');

    fireEvent.change(within(form).getByLabelText(/Name/i), { target: { value: 'prod-default' } });
    fireEvent.change(within(form).getByLabelText(/Environment/i), { target: { value: 'staging' } });
    fireEvent.change(within(form).getByLabelText(/Credit limit/i), { target: { value: '500' } });
    fireEvent.change(within(form).getByLabelText(/Reset limit every/i), { target: { value: 'monthly' } });
    fireEvent.change(within(form).getByLabelText(/Expiration/i), { target: { value: '30' } });

    fireEvent.click(within(form).getByRole('button', { name: /Create key/i }));

    await waitFor(() => expect(mockedPost).toHaveBeenCalledTimes(1));
    const [endpoint, body] = mockedPost.mock.calls[0];
    expect(endpoint).toBe('/api/v1/workspace/api-keys');
    expect(body).toMatchObject({
      name: 'prod-default',
      env: 'staging',
      credit_limit_pence: 500,
      credit_limit_reset_period: 'monthly',
      expires_in_days: 30,
    });
  });

  it('omits optional fields from the payload when left at defaults', async () => {
    mockedPost.mockResolvedValueOnce({
      data: { id: 'key-456', key: 'sk-stim-x', prefix: 'sk-stim-xyz', name: 'bare', env: 'prod' },
    });

    renderInferenceSettings();

    fireEvent.click(screen.getByTestId('inference-new-key-button'));
    const form = await screen.findByTestId('inference-new-key-form');

    fireEvent.change(within(form).getByLabelText(/Name/i), { target: { value: 'bare' } });
    fireEvent.click(within(form).getByRole('button', { name: /Create key/i }));

    await waitFor(() => expect(mockedPost).toHaveBeenCalledTimes(1));
    const [endpoint, body] = mockedPost.mock.calls[0];
    expect(endpoint).toBe('/api/v1/workspace/api-keys');
    expect(body).toEqual({ name: 'bare', env: 'prod' });
  });
});
