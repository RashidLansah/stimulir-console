import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { SuggestedPrompts } from '@/components/agent-chat/SuggestedPrompts';

describe('SuggestedPrompts', () => {
  it('renders every prompt provided for empty chat state', () => {
    const onSelectPrompt = vi.fn();

    render(
      <SuggestedPrompts
        prompts={[
          { key: 'one', label: 'Import bank statement', prompt: 'Prompt 1', variant: 'default' },
          { key: 'two', label: 'Task status', prompt: 'Prompt 2', variant: 'default' },
          { key: 'three', label: 'Revenue dashboard', prompt: 'Prompt 3', variant: 'default' },
          { key: 'four', label: 'Financial model', prompt: 'Prompt 4', variant: 'default' },
          { key: 'five', label: 'Missing receipts', prompt: 'Prompt 5', variant: 'accent' },
          { key: 'six', label: 'Cash position', prompt: 'Prompt 6', variant: 'default' },
          { key: 'seven', label: 'Bank reconciliation', prompt: 'Prompt 7', variant: 'default' },
        ]}
        hasMessages={false}
        onSelectPrompt={onSelectPrompt}
      />
    );

    expect(screen.getByText('Import bank statement')).toBeTruthy();
    expect(screen.getByText('Task status')).toBeTruthy();
    expect(screen.getByText('Revenue dashboard')).toBeTruthy();
    expect(screen.queryByText('Outstanding items')).toBeNull();
    expect(screen.queryByText('Unpaid invoices')).toBeNull();
    expect(screen.getByText('Missing receipts')).toBeTruthy();
    expect(screen.getByText('Cash position')).toBeTruthy();
    expect(screen.getByText('Bank reconciliation')).toBeTruthy();
    expect(screen.getByText('Financial model')).toBeTruthy();
    expect(screen.queryByText('Fix model items')).toBeNull();
    expect(screen.getAllByTestId('suggested-prompts-row').map((row) => row.childElementCount)).toEqual([4, 3]);

    fireEvent.click(screen.getByText('Missing receipts'));
    expect(onSelectPrompt).toHaveBeenCalledWith(
      expect.objectContaining({ key: 'five', label: 'Missing receipts', prompt: 'Prompt 5' })
    );
  });
});
