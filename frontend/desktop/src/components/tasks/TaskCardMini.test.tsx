import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { TaskCardMini } from './TaskCardMini';

describe('TaskCardMini', () => {
  it('renders type badge and short id', () => {
    const { container } = render(
      <TaskCardMini
        task={{
          id: 'abcd1234-efgh-5678',
          type: 'bank_transaction',
          status: 'pending',
          summary: 'Review bank transaction: GBP 18.56',
          amount: 18.56,
          currency: 'GBP',
          confidence: 92,
        }}
      />
    );

    const typeBadge = container.querySelector('span.capitalize');
    expect(typeBadge?.textContent).toMatch(/bank transaction/i);
    expect(screen.getByText(/ID: abcd1234/i)).toBeTruthy();
    expect(screen.getByText(/Review bank transaction/i)).toBeTruthy();
    expect(screen.getByText(/£\s*18\.56/)).toBeTruthy();
  });
});
