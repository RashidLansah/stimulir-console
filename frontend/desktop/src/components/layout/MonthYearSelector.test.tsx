import { beforeEach, describe, expect, it } from 'vitest';
import { render } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MonthYearSelector } from './MonthYearSelector';
import { useScopeStore } from '@/lib/stores/scope-store';

describe('MonthYearSelector', () => {
  beforeEach(() => {
    useScopeStore.setState({ monthScope: { year: 2026, month: 2 } });
  });

  it('renders current month label', () => {
    const view = render(<MonthYearSelector />);
    expect(view.getByText('Feb 2026')).toBeTruthy();
  });

  it('moves month with previous and next buttons', async () => {
    const user = userEvent.setup();
    const view = render(<MonthYearSelector />);

    await user.click(view.getByLabelText('Previous month'));
    expect(useScopeStore.getState().monthScope).toEqual({ year: 2026, month: 1 });

    await user.click(view.getByLabelText('Next month'));
    expect(useScopeStore.getState().monthScope).toEqual({ year: 2026, month: 2 });
  });

  it('allows direct month and year selection', async () => {
    const user = userEvent.setup();
    const view = render(<MonthYearSelector />);

    await user.click(view.getByLabelText('Open month and year picker'));
    await user.selectOptions(view.getByLabelText('Month'), '12');
    await user.selectOptions(view.getByLabelText('Year'), '2025');
    await user.click(view.getByText('Apply'));

    expect(useScopeStore.getState().monthScope).toEqual({ year: 2025, month: 12 });
  });

  it('supports controlled month state without mutating the global scope store', async () => {
    const user = userEvent.setup();
    let controlledValue = { year: 2026, month: 2 };
    const changes: Array<{ year: number; month: number }> = [];
    const view = render(
      <MonthYearSelector
        value={controlledValue}
        onChange={(next) => {
          changes.push(next);
          controlledValue = next;
        }}
      />
    );

    await user.click(view.getByLabelText('Previous month'));

    expect(changes).toEqual([{ year: 2026, month: 1 }]);
    expect(useScopeStore.getState().monthScope).toEqual({ year: 2026, month: 2 });
  });

  it('closes picker when clicking outside', async () => {
    const user = userEvent.setup();
    const view = render(
      <div>
        <MonthYearSelector />
        <button type="button">Outside</button>
      </div>
    );

    await user.click(view.getByLabelText('Open month and year picker'));
    expect(view.getByLabelText('Month')).toBeTruthy();

    await user.click(view.getByText('Outside'));
    expect(view.queryByLabelText('Month')).toBeNull();
  });
});
