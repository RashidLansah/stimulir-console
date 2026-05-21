/**
 * Tests for BYOKAddForm — the masked secret-collection card.
 *
 * The component is the ONLY place a BYOK plaintext secret exists
 * outside the encrypted store; the tests pin three behaviours:
 *
 * 1. The provider is rendered as non-editable (the LLM's intent is
 *    locked).
 * 2. Submitting POSTs the secret straight to /api/v1/workspace/byok
 *    with the right body shape, including the business-profile header.
 * 3. On both success AND failure, the secret is dropped from React
 *    state immediately after submit so it can't linger in the DOM
 *    or in memory beyond the request.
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
});
