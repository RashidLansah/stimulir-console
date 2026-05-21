/**
 * Tests for CopyableInline — the masked-by-default click-to-copy affordance
 * shared across the engineering-compute ext-app cards.
 *
 * The component pins three contracts:
 *  1. The `mask()` helper produces a deterministic shape for the canonical
 *     `hyb_*` identifiers used across AccessKeysTable + AccessKeyRevealOnce.
 *  2. Click anywhere on the value copies the plaintext to the clipboard via
 *     `navigator.clipboard.writeText`.
 *  3. The eye toggle reveals the plaintext without triggering a copy.
 */
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';

import { CopyableInline, mask } from './CopyableInline';

vi.mock('@/components/ui/toaster', () => ({
  useToast: () => ({ addToast: vi.fn() }),
}));

const writeTextMock = vi.fn(async () => undefined);

beforeEach(() => {
  writeTextMock.mockClear();
  Object.defineProperty(navigator, 'clipboard', {
    configurable: true,
    value: { writeText: writeTextMock },
  });
});

describe('mask()', () => {
  it('formats a typical 16-char prefixed identifier as first4 + 8X + last4', () => {
    // Canonical engineering-compute key shape: "hyb_a1b2c3def4wxyz" (16 chars).
    expect(mask('hyb_a1b2c3def4wxyz')).toBe('hyb_XXXXXXXXwxyz');
  });

  it('masks an exactly-12-char value (boundary)', () => {
    // 12 chars hits the `>= 12` branch: "abcdXXXXXXXXijkl" (16 chars out).
    expect(mask('abcdefghijkl')).toBe('abcdXXXXXXXXijkl');
  });

  it('masks shorter values with 4X + last 4 chars', () => {
    // < 12 chars takes the short-form mask.
    expect(mask('short')).toBe('XXXXhort');
  });

  it('handles empty string gracefully', () => {
    expect(mask('')).toBe('');
  });

  it('handles undefined defensively', () => {
    expect(mask(undefined)).toBe('');
  });

  it('handles null defensively', () => {
    expect(mask(null)).toBe('');
  });
});

describe('CopyableInline', () => {
  it('renders the masked value by default when toggleable + no revealed prop', () => {
    render(<CopyableInline value="hyb_a1b2c3def4wxyz" />);
    expect(screen.getByText('hyb_XXXXXXXXwxyz')).toBeTruthy();
    expect(screen.queryByText('hyb_a1b2c3def4wxyz')).toBeNull();
  });

  it('renders plaintext when `revealed={true}` is passed (controlled)', () => {
    render(<CopyableInline value="hyb_a1b2c3def4wxyz" revealed={true} />);
    expect(screen.getByText('hyb_a1b2c3def4wxyz')).toBeTruthy();
  });

  it('shows a custom maskedDisplay when supplied', () => {
    render(
      <CopyableInline value="hyb_a1b2c3def4wxyz" maskedDisplay="hyb_••••••••wxyz" />,
    );
    expect(screen.getByText('hyb_••••••••wxyz')).toBeTruthy();
  });

  it('copies the plaintext value to the clipboard when the value is clicked', async () => {
    render(<CopyableInline value="hyb_a1b2c3def4wxyz" />);
    fireEvent.click(screen.getByRole('button', { name: /copy hyb_XXXXXXXXwxyz/i }));
    await waitFor(() => expect(writeTextMock).toHaveBeenCalledTimes(1));
    expect(writeTextMock).toHaveBeenCalledWith('hyb_a1b2c3def4wxyz');
  });

  it('copies on Enter keypress for keyboard users', async () => {
    render(<CopyableInline value="hyb_a1b2c3def4wxyz" />);
    const copyButton = screen.getByRole('button', { name: /copy hyb_XXXXXXXXwxyz/i });
    fireEvent.keyDown(copyButton, { key: 'Enter' });
    await waitFor(() => expect(writeTextMock).toHaveBeenCalledTimes(1));
  });

  it('toggles reveal via the eye button without firing copy', async () => {
    render(<CopyableInline value="hyb_a1b2c3def4wxyz" />);
    // Starts masked.
    expect(screen.getByText('hyb_XXXXXXXXwxyz')).toBeTruthy();

    const eye = screen.getByRole('button', { name: /reveal value/i });
    fireEvent.click(eye);

    // After toggle, plaintext is visible AND clipboard was NOT written to.
    expect(screen.getByText('hyb_a1b2c3def4wxyz')).toBeTruthy();
    expect(writeTextMock).not.toHaveBeenCalled();

    // Eye now shows "Hide value".
    fireEvent.click(screen.getByRole('button', { name: /hide value/i }));
    expect(screen.getByText('hyb_XXXXXXXXwxyz')).toBeTruthy();
  });

  it('omits the eye toggle when `toggleable={false}`', () => {
    render(<CopyableInline value="hyb_a1b2c3def4wxyz" toggleable={false} />);
    expect(screen.queryByRole('button', { name: /reveal value/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /hide value/i })).toBeNull();
  });

  it('shows the success check icon briefly after copy', async () => {
    const { container } = render(<CopyableInline value="hyb_a1b2c3def4wxyz" />);
    fireEvent.click(screen.getByRole('button', { name: /copy hyb_XXXXXXXXwxyz/i }));
    await waitFor(() => expect(writeTextMock).toHaveBeenCalled());
    // After copy, the check icon (rendered via lucide-react with class
    // `text-primary`) replaces the Copy icon.
    await waitFor(() => {
      expect(container.querySelector('.text-primary')).not.toBeNull();
    });
  });

  it('uses the supplied ariaLabel override', () => {
    render(<CopyableInline value="hyb_a1b2c3def4wxyz" ariaLabel="Copy API prefix" />);
    expect(screen.getByRole('button', { name: 'Copy API prefix' })).toBeTruthy();
  });
});
