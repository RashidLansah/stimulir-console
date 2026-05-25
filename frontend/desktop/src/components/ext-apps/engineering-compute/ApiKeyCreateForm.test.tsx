/**
 * Tests for ApiKeyCreateForm — the LLM-prefilled minting form card.
 *
 * Pins the behaviours that matter:
 * 1. Form pre-fills with the props the LLM extracted (name, env, credit
 *    limit, reset period, expires_in_days).
 * 2. Submit POSTs to /api/v1/workspace/api-keys with the right body
 *    shape and the business-profile header.
 * 3. On success the card flips to a "minted" reveal-once view with
 *    Copy and Hide controls.
 * 4. When `invocationId` + `cardId` + `scope` are present, a follow-up
 *    POST persists the minted marker to /capabilities/ui-events with
 *    NO plaintext secret in the payload.
 * 5. When the parent passes a persisted `minted` prop on mount, the
 *    form skips the fill-in view and renders a "key issued" summary
 *    WITHOUT the Copy / Reveal controls (the plaintext is gone).
 */
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';

import { ApiKeyCreateForm } from './ApiKeyCreateForm';

vi.mock('@/lib/api/client', () => ({
  default: { post: vi.fn() },
}));

vi.mock('@/components/ui/toaster', () => ({
  useToast: () => ({ addToast: vi.fn() }),
}));

// jsdom doesn't ship navigator.clipboard.writeText — stub it so the
// Copy button doesn't blow up the test.
Object.assign(navigator, {
  clipboard: { writeText: vi.fn().mockResolvedValue(undefined) },
});

import apiClient from '@/lib/api/client';

const mockedPost = vi.mocked(apiClient.post);

import type { CapabilityScope } from '@/lib/api/capabilities';

const SCOPE: CapabilityScope = {
  businessProfileId: 'bp-1',
  opsWorkspace: 'engineering_ops',
  opsDomain: 'engineering_ops',
  mode: 'chat',
};

describe('ApiKeyCreateForm', () => {
  beforeEach(() => {
    mockedPost.mockReset();
  });

  it('pre-fills the form from the LLM-extracted props', () => {
    render(
      <ApiKeyCreateForm
        name="chatbot-team"
        env="staging"
        credit_limit_pence={5000}
        credit_limit_reset_period="monthly"
        expires_in_days={90}
      />,
    );

    const nameInput = screen.getByLabelText(/^name/i) as HTMLInputElement;
    expect(nameInput.value).toBe('chatbot-team');

    const envSelect = screen.getByLabelText(/environment/i) as HTMLSelectElement;
    expect(envSelect.value).toBe('staging');

    const creditInput = screen.getByLabelText(/credit limit/i) as HTMLInputElement;
    expect(creditInput.value).toBe('5000');

    const resetSelect = screen.getByLabelText(/reset limit/i) as HTMLSelectElement;
    expect(resetSelect.value).toBe('monthly');

    const expiresSelect = screen.getByLabelText(/expires after/i) as HTMLSelectElement;
    expect(expiresSelect.value).toBe('90');
  });

  it('POSTs the full body to /workspace/api-keys with the business profile header', async () => {
    mockedPost.mockResolvedValueOnce({
      data: {
        id: 'key-1',
        name: 'production-default',
        env: 'prod',
        prefix: 'hyb_abcdef',
        key: 'hyb_abcdefghijklmnop',
      },
    });

    const onMinted = vi.fn();
    render(
      <ApiKeyCreateForm
        name="production-default"
        env="prod"
        credit_limit_pence={1000}
        credit_limit_reset_period="monthly"
        expires_in_days={30}
        business_profile_id="bp-1"
        onMinted={onMinted}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: /mint key/i }));

    await waitFor(() => expect(mockedPost).toHaveBeenCalledTimes(1));
    const [endpoint, body, options] = mockedPost.mock.calls[0];
    expect(endpoint).toBe('/api/v1/workspace/api-keys');
    expect(body).toMatchObject({
      name: 'production-default',
      env: 'prod',
      credit_limit_pence: 1000,
      credit_limit_reset_period: 'monthly',
      expires_in_days: 30,
    });
    expect(options?.headers).toMatchObject({ 'x-business-profile-id': 'bp-1' });

    await waitFor(() => expect(onMinted).toHaveBeenCalled());
    expect(onMinted).toHaveBeenCalledWith({
      id: 'key-1',
      name: 'production-default',
      env: 'prod',
      prefix: 'hyb_abcdef',
      secret: 'hyb_abcdefghijklmnop',
    });
  });

  it('omits optional fields from the body when left blank in the form', async () => {
    mockedPost.mockResolvedValueOnce({
      data: { id: 'k', name: 'default-key', env: 'prod', prefix: 'hyb_a', key: 'hyb_apqrs' },
    });

    render(<ApiKeyCreateForm name="default-key" env="prod" />);
    fireEvent.click(screen.getByRole('button', { name: /mint key/i }));

    await waitFor(() => expect(mockedPost).toHaveBeenCalled());
    const [, body] = mockedPost.mock.calls[0];
    const bodyObj = body as Record<string, unknown>;
    expect('credit_limit_pence' in bodyObj).toBe(false);
    expect('credit_limit_reset_period' in bodyObj).toBe(false);
    expect('expires_in_days' in bodyObj).toBe(false);
  });

  it('flips to the minted view and HIDES the plaintext by default after mint', async () => {
    mockedPost.mockResolvedValueOnce({
      data: { id: 'k', name: 'default-key', env: 'prod', prefix: 'hyb_def123', key: 'hyb_def1234567secret' },
    });

    render(<ApiKeyCreateForm name="default-key" env="prod" />);
    fireEvent.click(screen.getByRole('button', { name: /mint key/i }));

    await waitFor(() => {
      expect(screen.queryByText(/API key "default-key" issued/i)).not.toBeNull();
    });

    // The plaintext is hidden by default — the user clicks "Reveal" to see it.
    expect(screen.queryByText('hyb_def1234567secret')).toBeNull();

    // The Reveal control is present (Hide is shown only when revealed).
    expect(screen.getByLabelText(/reveal secret/i)).not.toBeNull();

    // Clicking Reveal shows the plaintext.
    fireEvent.click(screen.getByLabelText(/reveal secret/i));
    expect(screen.queryByText('hyb_def1234567secret')).not.toBeNull();

    // The "Mint key" button is gone now that we're past the form view.
    expect(screen.queryByRole('button', { name: /^mint key$/i })).toBeNull();
  });

  it('disables submit while in flight', async () => {
    let resolvePost: (value: unknown) => void = () => {
      throw new Error('api key post resolver was not initialized');
    };
    mockedPost.mockReturnValueOnce(
      new Promise((resolve) => {
        resolvePost = resolve;
      }) as unknown as ReturnType<typeof apiClient.post>,
    );

    render(<ApiKeyCreateForm name="default-key" env="prod" />);
    const submit = screen.getByRole('button', { name: /mint key/i }) as HTMLButtonElement;
    fireEvent.click(submit);

    await waitFor(() => {
      expect((screen.getByRole('button', { name: /minting/i }) as HTMLButtonElement).disabled).toBe(true);
    });

    resolvePost({
      data: { id: 'k', name: 'default-key', env: 'prod', prefix: 'hyb_a', key: 'hyb_apqrs' },
    });
  });

  it('persists the minted marker via /capabilities/ui-events WITHOUT the plaintext', async () => {
    // First call = /workspace/api-keys (returns key + secret).
    // Second call = /capabilities/ui-events (persists metadata only).
    mockedPost.mockResolvedValueOnce({
      data: {
        id: 'key-9',
        name: 'production-default',
        env: 'prod',
        prefix: 'hyb_abcdef',
        key: 'hyb_abcdefthe_real_secret',
        created_at: '2026-05-21T10:00:00Z',
      },
    });
    mockedPost.mockResolvedValueOnce({
      data: { invocationId: 'inv-1', result: { success: true } },
    });

    render(
      <ApiKeyCreateForm
        name="production-default"
        env="prod"
        business_profile_id="bp-1"
        invocationId="inv-1"
        cardId="api-key-card-1"
        scope={SCOPE}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: /mint key/i }));

    // Both POSTs should fire — the mint, then the persistence.
    await waitFor(() => expect(mockedPost).toHaveBeenCalledTimes(2));

    const [mintEndpoint] = mockedPost.mock.calls[0];
    expect(mintEndpoint).toBe('/api/v1/workspace/api-keys');

    const [persistEndpoint, persistBody] = mockedPost.mock.calls[1];
    expect(persistEndpoint).toBe('/api/v1/capabilities/ui-events');
    const body = persistBody as Record<string, unknown>;
    expect(body.invocationId).toBe('inv-1');
    expect(body.cardId).toBe('api-key-card-1');
    expect(body.eventType).toBe('submit');

    // Walk the persisted body and assert the plaintext key never appears.
    const serialized = JSON.stringify(persistBody);
    expect(serialized).not.toContain('hyb_abcdefthe_real_secret');
    expect(serialized).not.toContain('"secret"');
    expect(serialized).not.toContain('"key"');

    // The marker itself should carry only metadata.
    const persistedValues = ((body.payload as Record<string, unknown>)?.values as Record<string, unknown>)?.minted as Record<string, unknown>;
    expect(persistedValues).toMatchObject({
      id: 'key-9',
      name: 'production-default',
      env: 'prod',
      prefix: 'hyb_abcdef',
      created_at: '2026-05-21T10:00:00Z',
    });
    expect('secret' in persistedValues).toBe(false);
    expect('key' in persistedValues).toBe(false);
  });

  it('skips the persistence POST when invocationId/cardId/scope are missing', async () => {
    mockedPost.mockResolvedValueOnce({
      data: { id: 'k', name: 'default-key', env: 'prod', prefix: 'hyb_a', key: 'hyb_apqrs' },
    });

    render(<ApiKeyCreateForm name="default-key" env="prod" />);
    fireEvent.click(screen.getByRole('button', { name: /mint key/i }));

    await waitFor(() => expect(mockedPost).toHaveBeenCalled());
    // Only one POST: no invocation/card context = no persistence call.
    expect(mockedPost).toHaveBeenCalledTimes(1);
    expect(mockedPost.mock.calls[0][0]).toBe('/api/v1/workspace/api-keys');
  });

  it('still shows the minted view to the user when the persistence POST fails', async () => {
    mockedPost.mockResolvedValueOnce({
      data: { id: 'k', name: 'persisted-fail', env: 'prod', prefix: 'hyb_a', key: 'hyb_aplaintext' },
    });
    mockedPost.mockRejectedValueOnce(new Error('ui-events transient failure'));

    // Swallow the expected console.warn so test output stays clean.
    const warnSpy = vi.spyOn(console, 'warn').mockImplementation(() => undefined);

    render(
      <ApiKeyCreateForm
        name="persisted-fail"
        env="prod"
        invocationId="inv-1"
        cardId="api-key-card-1"
        scope={SCOPE}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: /mint key/i }));

    await waitFor(() => {
      expect(screen.queryByText(/API key "persisted-fail" issued/i)).not.toBeNull();
    });
    // Reveal control is present — same-session minted view, secret still
    // available locally for one-time copy.
    expect(screen.queryByLabelText(/reveal secret/i)).not.toBeNull();
    warnSpy.mockRestore();
  });

  it('renders the "key issued" summary directly when a persisted `minted` prop is provided', () => {
    render(
      <ApiKeyCreateForm
        name="persisted-default"
        env="prod"
        minted={{
          id: 'key-stored',
          name: 'persisted-default',
          env: 'prod',
          prefix: 'hyb_persist',
          created_at: '2026-05-20T08:30:00Z',
        }}
      />,
    );

    // The minted-view title is rendered without the user clicking submit.
    expect(screen.queryByText(/API key "persisted-default" issued/i)).not.toBeNull();
    // No "Mint key" button — we're past the form.
    expect(screen.queryByRole('button', { name: /^mint key$/i })).toBeNull();
    // No Reveal control — the plaintext is gone after the one-time reveal.
    expect(screen.queryByLabelText(/reveal secret/i)).toBeNull();
    expect(screen.queryByRole('button', { name: /copy api key/i })).toBeNull();
    // The prefix is shown as metadata.
    expect(screen.queryAllByText('hyb_persist').length).toBeGreaterThan(0);
  });
});
