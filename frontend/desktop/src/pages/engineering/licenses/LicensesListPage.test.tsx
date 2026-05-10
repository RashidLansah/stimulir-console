import { describe, expect, it } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { LicensesListPage } from './LicensesListPage';
import type { License } from '@/lib/api/licenses';

function buildLicense(overrides: Partial<License> = {}): License {
  return {
    id: 'lic_acme_001',
    business_profile_id: 'bp_1',
    customer_label: 'acme-prod',
    inference_mode: 'hybrie_cloud',
    tier: 'growth',
    max_qps: 50,
    monthly_request_quota: 1_000_000,
    allowed_providers: [],
    capabilities: ['llm', 'vision'],
    status: 'active',
    jwt: 'eyJfake.jwt.token',
    api_key: null,
    cloud_endpoint: 'https://cloud.hybrie.dev',
    routing_token: 'rt_acme',
    byo_cloud_base_url: null,
    stripe_customer_id: 'cus_xxxx',
    use_case: 'Internal chat agent',
    notes: null,
    created_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
    expires_at: new Date(Date.now() + 90 * 24 * 60 * 60 * 1000).toISOString(),
    last_used_at: new Date(Date.now() - 60 * 60 * 1000).toISOString(),
    revoked_at: null,
    image_digest: null,
    image_tag: null,
    ...overrides,
  };
}

describe('LicensesListPage', () => {
  it('renders the empty state with the integrate Hybrie CTA', async () => {
    render(
      <MemoryRouter>
        <LicensesListPage initialLicenses={[]} />
      </MemoryRouter>
    );
    await waitFor(() => {
      expect(screen.getByTestId('licenses-list-empty')).toBeTruthy();
    });
    expect(screen.getByText(/No licenses yet/i)).toBeTruthy();
    expect(screen.getByText(/Integrate Hybrie/i)).toBeTruthy();
    expect(screen.queryByTestId('licenses-list-rows')).toBeNull();
  });

  it('renders rows with status badges and expiry countdown when populated', async () => {
    const rows: License[] = [
      buildLicense({
        id: 'lic_a',
        customer_label: 'acme',
        status: 'active',
        inference_mode: 'byo_keys',
        allowed_providers: ['openai', 'anthropic'],
      }),
      buildLicense({
        id: 'lic_b',
        customer_label: 'beta',
        status: 'pending',
        inference_mode: 'byo_cloud',
      }),
      buildLicense({
        id: 'lic_c',
        customer_label: 'gamma',
        status: 'revoked',
        expires_at: null,
      }),
    ];

    render(
      <MemoryRouter>
        <LicensesListPage initialLicenses={rows} />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByTestId('licenses-list-rows')).toBeTruthy();
    });
    expect(screen.getByTestId('licenses-list-row-lic_a')).toBeTruthy();
    expect(screen.getByTestId('licenses-list-row-lic_b')).toBeTruthy();
    expect(screen.getByTestId('licenses-list-row-lic_c')).toBeTruthy();

    // Status labels
    expect(screen.getAllByText(/Active|Pending review|Revoked/i).length).toBeGreaterThanOrEqual(3);

    // Inference mode labels
    expect(screen.getByText(/BYO provider keys/i)).toBeTruthy();
    expect(screen.getByText(/BYO private cloud/i)).toBeTruthy();
    expect(screen.getByText(/Hybrie managed cloud/i)).toBeTruthy();

    // No expiry copy for the revoked row
    expect(screen.getByText(/No expiry/i)).toBeTruthy();
  });

  it('renders a header CTA for issuing a new license', () => {
    render(
      <MemoryRouter>
        <LicensesListPage initialLicenses={[]} />
      </MemoryRouter>
    );
    expect(screen.getByTestId('licenses-list-new-license')).toBeTruthy();
  });
});
