/**
 * Tests for BYOKAddForm — the masked secret-collection card.
 *
 * The component is the ONLY place a BYOK plaintext secret exists
 * outside the encrypted store. The tests pin these behaviours:
 *
 * 1. The provider is rendered as non-editable (the LLM's intent is
 *    locked).
 * 2. Submitting POSTs the secret straight to /api/v1/workspace/byok
 *    with the right body shape, including the business-profile header.
 * 3. On both success AND failure, the secret is dropped from React
 *    state immediately after submit so it can't linger in the DOM
 *    or in memory beyond the request.
 * 4. When `invocationId` + `cardId` + `scope` are present, a follow-up
 *    POST persists the stored marker to /capabilities/ui-events with
 *    NO plaintext secret in the payload.
 * 5. When the parent passes a persisted `stored` prop on mount, the
 *    form skips the fill-in view and renders the "credential stored"
 *    summary directly.
 */
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';

import { BYOKAddForm } from './BYOKAddForm';

// Mock the API client + toaster — both are heavy dependencies for a
// pure component test.
vi.mock('@/lib/api/client', () => ({
  default: {
    post: vi.fn(),
  },
}));

vi.mock('@/components/ui/toaster', () => ({
  useToast: () => ({ addToast: vi.fn() }),
}));

import apiClient from '@/lib/api/client';

const mockedPost = vi.mocked(apiClient.post);

import type { CapabilityScope } from '@/lib/api/capabilities';

const SCOPE: CapabilityScope = {
  businessProfileId: 'bp-1',
  opsWorkspace: 'engineering_ops',
  opsDomain: 'engineering_ops',
  mode: 'chat',
};

describe('BYOKAddForm', () => {
  beforeEach(() => {
    mockedPost.mockReset();
  });

  it('renders the provider as non-editable (LLM intent locked)', () => {
    render(<BYOKAddForm provider="openai" default_label="team" />);

    const providerInput = screen.getByLabelText(/provider/i) as HTMLInputElement;
    expect(providerInput.value).toBe('OpenAI');
    expect(providerInput.hasAttribute('readonly')).toBe(true);
    expect(providerInput.getAttribute('aria-readonly')).toBe('true');
  });

  it('starts with secret hidden (password input) and toggles to text on reveal', () => {
    render(<BYOKAddForm provider="openai" />);

    const secretInput = screen.getByPlaceholderText(/^sk-/i) as HTMLInputElement;
    expect(secretInput.type).toBe('password');

    const revealButton = screen.getByLabelText(/reveal api key/i);
    fireEvent.click(revealButton);
    expect(secretInput.type).toBe('text');

    fireEvent.click(screen.getByLabelText(/hide api key/i));
    expect(secretInput.type).toBe('password');
  });

  it('POSTs the secret straight to /workspace/byok with the business profile header', async () => {
    mockedPost.mockResolvedValueOnce({
      data: { id: 'cred-123', provider: 'openai', label: 'team', status: 'active' },
    });

    const onStored = vi.fn();
    render(
      <BYOKAddForm
        provider="openai"
        default_label="team"
        business_profile_id="bp-1"
        scopes={['inference']}
        metadata={{ source: 'chat' }}
        onStored={onStored}
      />,
    );

    const secretInput = screen.getByPlaceholderText(/^sk-/i) as HTMLInputElement;
    fireEvent.change(secretInput, { target: { value: 'sk-xxx-real' } });
    fireEvent.click(screen.getByRole('button', { name: /store key/i }));

    await waitFor(() => expect(mockedPost).toHaveBeenCalledTimes(1));

    const [endpoint, body, options] = mockedPost.mock.calls[0];
    expect(endpoint).toBe('/api/v1/workspace/byok');
    expect(body).toMatchObject({
      provider: 'openai',
      label: 'team',
      secret: 'sk-xxx-real',
      scopes: ['inference'],
      metadata: { source: 'chat' },
    });
    expect(options?.headers).toMatchObject({ 'x-business-profile-id': 'bp-1' });

    await waitFor(() => expect(onStored).toHaveBeenCalled());
    expect(onStored).toHaveBeenCalledWith({
      id: 'cred-123',
      provider: 'openai',
      label: 'team',
      status: 'active',
    });
  });

  it('drops the secret from the input immediately after a successful submit', async () => {
    mockedPost.mockResolvedValueOnce({
      data: { id: 'cred-123', provider: 'openai', label: 'team', status: 'active' },
    });

    render(<BYOKAddForm provider="openai" default_label="team" />);

    const secretInput = screen.getByPlaceholderText(/^sk-/i) as HTMLInputElement;
    fireEvent.change(secretInput, { target: { value: 'sk-xxx-real' } });
    fireEvent.click(screen.getByRole('button', { name: /store key/i }));

    // On success the component swaps to the "stored" confirmation view —
    // the secret input is no longer in the DOM at all.
    await waitFor(() => {
      expect(screen.queryByPlaceholderText(/^sk-/i)).toBeNull();
    });
    expect(screen.queryByText(/OpenAI key stored/i)).not.toBeNull();
  });

  it('drops the secret on error so it never lingers in the browser if the request fails', async () => {
    mockedPost.mockRejectedValueOnce({
      response: { data: { detail: 'Invalid key' } },
    });

    render(<BYOKAddForm provider="openai" default_label="team" />);

    const secretInput = screen.getByPlaceholderText(/^sk-/i) as HTMLInputElement;
    fireEvent.change(secretInput, { target: { value: 'sk-xxx-real' } });
    fireEvent.click(screen.getByRole('button', { name: /store key/i }));

    await waitFor(() => expect(mockedPost).toHaveBeenCalled());
    // Even on error, the form stays open BUT the secret input is
    // cleared — the user has to re-enter it.
    await waitFor(() => {
      expect(secretInput.value).toBe('');
    });
  });

  it('disables submit until the secret has at least one character', () => {
    render(<BYOKAddForm provider="openai" default_label="team" />);
    const submit = screen.getByRole('button', { name: /store key/i }) as HTMLButtonElement;
    expect(submit.disabled).toBe(true);

    fireEvent.change(screen.getByPlaceholderText(/^sk-/i), { target: { value: 'x' } });
    expect(submit.disabled).toBe(false);
  });

  it('persists the stored marker via /capabilities/ui-events WITHOUT the plaintext', async () => {
    // First call = /workspace/byok (returns id + status).
    // Second call = /capabilities/ui-events (persists metadata only).
    mockedPost.mockResolvedValueOnce({
      data: { id: 'cred-9', provider: 'openai', label: 'team', status: 'active', created_at: '2026-05-21T10:00:00Z' },
    });
    mockedPost.mockResolvedValueOnce({
      data: { invocationId: 'inv-2', result: { success: true } },
    });

    render(
      <BYOKAddForm
        provider="openai"
        default_label="team"
        business_profile_id="bp-1"
        invocationId="inv-2"
        cardId="byok-card-2"
        scope={SCOPE}
      />,
    );

    const secretInput = screen.getByPlaceholderText(/^sk-/i) as HTMLInputElement;
    fireEvent.change(secretInput, { target: { value: 'sk-the-real-secret-xyz' } });
    fireEvent.click(screen.getByRole('button', { name: /store key/i }));

    // Both POSTs should fire — the store, then the persistence.
    await waitFor(() => expect(mockedPost).toHaveBeenCalledTimes(2));

    const [storeEndpoint] = mockedPost.mock.calls[0];
    expect(storeEndpoint).toBe('/api/v1/workspace/byok');

    const [persistEndpoint, persistBody] = mockedPost.mock.calls[1];
    expect(persistEndpoint).toBe('/api/v1/capabilities/ui-events');
    const body = persistBody as Record<string, unknown>;
    expect(body.invocationId).toBe('inv-2');
    expect(body.cardId).toBe('byok-card-2');
    expect(body.eventType).toBe('submit');

    // Walk the persisted body and assert the plaintext key never appears.
    const serialized = JSON.stringify(persistBody);
    expect(serialized).not.toContain('sk-the-real-secret-xyz');
    expect(serialized).not.toContain('"secret"');

    // The marker itself should carry only metadata.
    const persistedValues = ((body.payload as Record<string, unknown>)?.values as Record<string, unknown>)?.stored as Record<string, unknown>;
    expect(persistedValues).toMatchObject({
      id: 'cred-9',
      provider: 'openai',
      label: 'team',
      status: 'active',
      created_at: '2026-05-21T10:00:00Z',
    });
    expect('secret' in persistedValues).toBe(false);
  });

  it('skips the persistence POST when invocationId/cardId/scope are missing', async () => {
    mockedPost.mockResolvedValueOnce({
      data: { id: 'cred-1', provider: 'openai', label: 'team', status: 'active' },
    });

    render(<BYOKAddForm provider="openai" default_label="team" />);
    fireEvent.change(screen.getByPlaceholderText(/^sk-/i), { target: { value: 'sk-x' } });
    fireEvent.click(screen.getByRole('button', { name: /store key/i }));

    await waitFor(() => expect(mockedPost).toHaveBeenCalled());
    // Only one POST: no invocation/card context = no persistence call.
    expect(mockedPost).toHaveBeenCalledTimes(1);
    expect(mockedPost.mock.calls[0][0]).toBe('/api/v1/workspace/byok');
  });

  it('still shows the stored view to the user when the persistence POST fails', async () => {
    mockedPost.mockResolvedValueOnce({
      data: { id: 'cred-fail', provider: 'openai', label: 'persist-fail', status: 'active' },
    });
    mockedPost.mockRejectedValueOnce(new Error('ui-events transient failure'));

    // Swallow the expected console.warn so test output stays clean.
    const warnSpy = vi.spyOn(console, 'warn').mockImplementation(() => undefined);

    render(
      <BYOKAddForm
        provider="openai"
        default_label="persist-fail"
        invocationId="inv-3"
        cardId="byok-card-3"
        scope={SCOPE}
      />,
    );

    fireEvent.change(screen.getByPlaceholderText(/^sk-/i), { target: { value: 'sk-trail' } });
    fireEvent.click(screen.getByRole('button', { name: /store key/i }));

    // Stored view still renders even though the persistence call rejected.
    await waitFor(() => {
      expect(screen.queryByText(/OpenAI key stored/i)).not.toBeNull();
    });
    warnSpy.mockRestore();
  });

  it('renders the "credential stored" summary directly when a persisted `stored` prop is provided', () => {
    render(
      <BYOKAddForm
        provider="openai"
        default_label="persisted-default"
        stored={{
          id: 'cred-persist',
          provider: 'openai',
          label: 'persisted-default',
          status: 'active',
          created_at: '2026-05-20T08:30:00Z',
        }}
      />,
    );

    // The stored-view title is rendered without any input or click.
    expect(screen.queryByText(/OpenAI key stored/i)).not.toBeNull();
    // No "Store key" button — we're past the form.
    expect(screen.queryByRole('button', { name: /^store key$/i })).toBeNull();
    // No password input — the form is replaced.
    expect(screen.queryByPlaceholderText(/^sk-/i)).toBeNull();
  });
});
