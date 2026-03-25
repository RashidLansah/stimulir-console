import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

import { TaskDetailPanel, type TaskEditCapabilities } from './TaskDetailPanel';
import type { Task } from './TaskCard';

vi.mock('@/lib/auth/auth-context', () => ({
  useAuth: () => ({ session: null }),
}));

vi.mock('@/lib/business-context', () => ({
  useBusiness: () => ({
    activeProfile: null,
    profiles: [],
    emptyStatePrompts: [],
    loading: false,
    setActiveProfile: vi.fn(),
    refreshProfiles: vi.fn(),
  }),
}));

vi.mock('../growth/InsightsPanel', () => ({
  InsightsPanel: () => <div data-testid="growth-insights-panel" />,
}));

function makeTask(overrides: Partial<Task> = {}): Task {
  return {
    id: 'task-1234-5678',
    type: 'reconciliation',
    summary: 'Review: Supabase - GBP 18.56',
    confidence: 82,
    status: 'approved',
    createdAt: '2026-02-11T01:20:00Z',
    extractedData: {},
    ...overrides,
  };
}

describe('TaskDetailPanel bookkeeper finalized actions', () => {
  it('hides review actions for approved tasks auto-finalized by bookkeeper', () => {
    render(
      <TaskDetailPanel
        task={makeTask({
          status: 'approved',
          extractedData: { bookkeeper_success: true },
        })}
        onClose={() => {}}
        onStatusChange={vi.fn()}
      />
    );

    expect(screen.queryByText(/Finalized \(/i)).toBeNull();
    expect(screen.queryByText('Actions')).toBeNull();
    expect(screen.queryByText('Re-queue for Review')).toBeNull();
  });

  it('keeps review actions for approved tasks not finalized by bookkeeper', () => {
    render(
      <TaskDetailPanel
        task={makeTask({
          status: 'approved',
          extractedData: {},
        })}
        onClose={() => {}}
        onStatusChange={vi.fn()}
      />
    );

    expect(screen.queryByText('Finalized (JSON)')).toBeNull();
    expect(screen.queryByText('Finalized (Evidence)')).toBeNull();
    expect(screen.getByText('Actions')).toBeTruthy();
    expect(screen.getByText('Re-queue for Review')).toBeTruthy();
  });
});

describe('TaskDetailPanel detail editing', () => {
  it('shows general ledger account name in extracted Category when code is present', () => {
    render(
      <TaskDetailPanel
        task={makeTask({
          amount: 18.56,
          currency: 'GBP',
          extractedData: {
            account_code: '400',
            category: '400',
            date: '2026-02-11',
            bank_account: 'Test Bank Account',
            accounting_context: {
              account_code_catalog: [
                { code: '400', name: 'Software subscriptions' },
              ],
            },
          },
        })}
        onClose={() => {}}
        onStatusChange={vi.fn()}
      />
    );

    expect(screen.getByText('Category')).toBeTruthy();
    expect(screen.getByText('Software subscriptions')).toBeTruthy();
  });

  it('deduplicates vendor/category aliases in read mode and prefers contact/category keys', () => {
    render(
      <TaskDetailPanel
        task={makeTask({
          amount: 49.99,
          currency: 'GBP',
          extractedData: {
            contact_name: 'Apple (LinkedIn Premium)',
            vendor_name: 'Apple (LinkedIn Premium)',
            contact_id: 'APPLE-LINKEDIN001',
            category: 'Software',
            category_name: 'Software',
            account_name: 'Software',
            account_category_name: 'Software',
            invoice_number: 'TEST-REF-3',
          },
        })}
        onClose={() => {}}
        onStatusChange={vi.fn()}
      />
    );

    expect(screen.queryByText('Contact name')).toBeNull();
    expect(screen.queryByText('Vendor name')).toBeNull();
    expect(screen.queryByText('Category name')).toBeNull();
    expect(screen.queryByText('Account name')).toBeNull();
    expect(screen.queryByText('Account category name')).toBeNull();
    expect(screen.getAllByText('Vendor').length).toBe(1);
    expect(screen.getAllByText('Category').length).toBe(1);
    expect(screen.getByText('Apple (LinkedIn Premium)')).toBeTruthy();
    expect(screen.getByText('Software')).toBeTruthy();
  });

  it('keeps tax and tax code visible in read mode', () => {
    render(
      <TaskDetailPanel
        task={makeTask({
          amount: 49.99,
          currency: 'GBP',
          extractedData: {
            contact_name: 'Apple (LinkedIn Premium)',
            category: 'Software',
            tax: '8.33',
            tax_code: '20% (VAT on Expenses)',
            invoice_number: 'TEST-REF-3',
          },
        })}
        onClose={() => {}}
        onStatusChange={vi.fn()}
      />
    );

    expect(screen.getByText('Tax')).toBeTruthy();
    expect(screen.getByText('8.33')).toBeTruthy();
    expect(screen.getByText('Tax code')).toBeTruthy();
    expect(screen.getByText('20% (VAT on Expenses)')).toBeTruthy();
  });

  it('toggles edit mode and saves editable details', async () => {
    const onSaveDetails = vi.fn().mockResolvedValue(undefined);
    render(
      <TaskDetailPanel
        task={makeTask({
          amount: 18.56,
          currency: 'GBP',
          extractedData: {
            vendor: 'Supabase',
            category: 'Software',
            date: '2026-02-11',
            description: 'Monthly tooling',
          },
        })}
        onClose={() => {}}
        onStatusChange={vi.fn()}
        onSaveDetails={onSaveDetails}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /edit details/i }));
    const amountInput = screen.getByLabelText('Amount') as HTMLInputElement;
    const vendorInput = screen.getByLabelText('Vendor') as HTMLInputElement;
    expect(amountInput.disabled).toBe(false);
    expect(vendorInput.disabled).toBe(false);

    fireEvent.change(amountInput, { target: { value: '123.45' } });
    fireEvent.change(vendorInput, { target: { value: 'Acme Ltd' } });
    fireEvent.click(screen.getByRole('button', { name: /^Save$/i }));

    await waitFor(() => {
      expect(onSaveDetails).toHaveBeenCalledTimes(1);
    });
    expect(onSaveDetails.mock.calls[0]?.[1]).toMatchObject({
      amount: 123.45,
      vendor: 'Acme Ltd',
    });
  });

  it('prefills Description from line items when extracted description is missing', () => {
    render(
      <TaskDetailPanel
        task={makeTask({
          amount: 18.56,
          currency: 'GBP',
          extractedData: {
            vendor: 'Anthropic',
            category: 'Software',
            date: '2026-02-11',
            line_items: [{ description: 'Claude.ai Max plan subscription' }],
            contact_id: 'ANTHROPIC001',
          },
        })}
        onClose={() => {}}
        onStatusChange={vi.fn()}
        onSaveDetails={vi.fn().mockResolvedValue(undefined)}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /edit details/i }));
    const descriptionInput = screen.getByLabelText('Description') as HTMLTextAreaElement;
    expect(descriptionInput.value).toBe('Claude.ai Max plan subscription');
    expect(screen.getAllByLabelText('Description')).toHaveLength(1);
  });

  it('applies growth lead capability matrix', () => {
    const leadCapabilities: TaskEditCapabilities = {
      summary: { editable: false, reason: 'Growth lead edits use lead-specific fields.' },
      vendor: { editable: false, reason: 'Growth lead edits use lead-specific fields.' },
      description: { editable: false, reason: 'Growth lead edits use lead-specific fields.' },
      amount: { editable: false, reason: 'Not used for growth leads' },
      currency: { editable: false, reason: 'Not used for growth leads' },
      category: { editable: false, reason: 'Not used for growth leads' },
      date: { editable: false, reason: 'Not used for growth leads' },
      leadName: { editable: true },
      leadCompany: { editable: true },
      leadTitle: { editable: true },
      leadEmail: { editable: true },
      leadLinkedinUrl: { editable: true },
      leadStage: { editable: true },
      leadNotes: { editable: true },
      reason: 'Growth lead edits use lead-specific fields.',
    };

    render(
      <TaskDetailPanel
        task={makeTask({
          type: 'growth_lead',
          extractedData: {
            domain: 'growth_ops',
            growth_entity_type: 'lead',
            growth_entity_id: 'lead-123',
            raw: {
              name: 'Ada Lovelace',
              company_name: 'Analytical Engines',
              title: 'CTO',
              email: 'ada@example.com',
              linkedin_url: 'https://linkedin.com/in/ada',
              stage: 'qualified',
              notes: 'Interested in automating reconciliations',
            },
          },
        })}
        onClose={() => {}}
        onSaveDetails={vi.fn().mockResolvedValue(undefined)}
        editCapabilities={leadCapabilities}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /edit details/i }));

    expect((screen.getByLabelText('Lead Name') as HTMLInputElement).disabled).toBe(false);
    expect((screen.getByLabelText('Company') as HTMLInputElement).disabled).toBe(false);
    expect((screen.getByLabelText('Lead Title') as HTMLInputElement).disabled).toBe(false);
    expect((screen.getByLabelText('Lead Email') as HTMLInputElement).disabled).toBe(false);
    expect((screen.getByLabelText('Lead LinkedIn URL') as HTMLInputElement).disabled).toBe(false);
    expect((screen.getByLabelText('Lead Stage') as HTMLSelectElement).disabled).toBe(false);
    expect((screen.getByLabelText('Lead Notes') as HTMLTextAreaElement).disabled).toBe(false);
    expect(screen.queryByLabelText('Amount')).toBeNull();
    expect(screen.queryByLabelText('Currency')).toBeNull();
  });

  it('shows inline expand lead action for growth lead tasks', () => {
    render(
      <TaskDetailPanel
        task={makeTask({
          id: 'growth-lead:lead-123',
          type: 'growth_lead',
          extractedData: {
            domain: 'growth_ops',
            growth_entity_type: 'lead',
            growth_entity_id: 'lead-123',
            raw: {
              name: 'Ada Lovelace',
              company_name: 'Analytical Engines',
              title: 'CTO',
            },
          },
        })}
        onClose={() => {}}
      />
    );

    const expandLeadButton = screen.getByRole('button', { name: /expand lead/i });
    expect(expandLeadButton).toBeTruthy();
    fireEvent.click(expandLeadButton);
    expect(screen.getByRole('button', { name: /collapse lead/i })).toBeTruthy();
  });

  it('opens full lead side pane from growth lead details', () => {
    const handleOpenLeadPane = vi.fn();

    render(
      <TaskDetailPanel
        task={makeTask({
          id: 'growth-lead:lead-123',
          type: 'growth_lead',
          extractedData: {
            domain: 'growth_ops',
            growth_entity_type: 'lead',
            growth_entity_id: 'lead-123',
            raw: {
              name: 'Ada Lovelace',
              company_name: 'Analytical Engines',
              title: 'CTO',
            },
          },
        })}
        onClose={() => {}}
        onOpenGrowthLeadPanel={handleOpenLeadPane}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /open full lead pane/i }));
    expect(handleOpenLeadPane).toHaveBeenCalledWith('lead-123', 'details');
  });

  it('hides finance amount/currency fields for engineering edits', () => {
    const engineeringCapabilities: TaskEditCapabilities = {
      amount: { editable: false, reason: 'Not used for engineering tasks.' },
      currency: { editable: false, reason: 'Not used for engineering tasks.' },
    };

    render(
      <TaskDetailPanel
        task={makeTask({
          type: 'engineering_linear_issue' as any,
          extractedData: {
            ops_domain: 'engineering_ops',
            vendor: 'ENG-42',
            category: 'In Progress',
            date: '2026-02-20T10:00:00Z',
            description: 'Fix regression in approvals flow',
            linear: { identifier: 'ENG-42', state: 'In Progress' },
          },
        })}
        onClose={() => {}}
        onSaveDetails={vi.fn().mockResolvedValue(undefined)}
        editCapabilities={engineeringCapabilities}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /edit details/i }));

    expect(screen.queryByLabelText('Amount')).toBeNull();
    expect(screen.queryByLabelText('Currency')).toBeNull();
    expect((screen.getByLabelText('Issue') as HTMLInputElement).disabled).toBe(false);
    expect((screen.getByLabelText('State') as HTMLInputElement).disabled).toBe(false);
    expect((screen.getByLabelText('Updated') as HTMLInputElement).disabled).toBe(false);
  });

  it('allows growth signal editing for supported fields', () => {
    const signalCapabilities: TaskEditCapabilities = {
      summary: { editable: true },
      vendor: { editable: true },
      description: { editable: true },
      amount: { editable: false, reason: 'Not editable for growth signals.' },
      currency: { editable: false, reason: 'Not editable for growth signals.' },
      category: { editable: false, reason: 'Not editable for growth signals.' },
      date: { editable: false, reason: 'Not editable for growth signals.' },
      leadName: { editable: false, reason: 'Not editable for growth signals.' },
      leadCompany: { editable: false, reason: 'Not editable for growth signals.' },
      leadTitle: { editable: false, reason: 'Not editable for growth signals.' },
      leadEmail: { editable: false, reason: 'Not editable for growth signals.' },
      leadLinkedinUrl: { editable: false, reason: 'Not editable for growth signals.' },
      leadStage: { editable: false, reason: 'Not editable for growth signals.' },
      leadNotes: { editable: false, reason: 'Not editable for growth signals.' },
      reason: 'Growth signal edits support summary, source, and post context.',
    };

    render(
      <TaskDetailPanel
        task={makeTask({
          type: 'growth_signal',
          extractedData: {
            domain: 'growth_ops',
            growth_entity_type: 'signal',
            growth_entity_id: 'signal-123',
            vendor: 'REDDIT',
            category: 'Signal/signals',
            date: '2026-02-05T12:22:59Z',
            description: 'Original post context',
          },
        })}
        onClose={() => {}}
        onSaveDetails={vi.fn().mockResolvedValue(undefined)}
        editCapabilities={signalCapabilities}
      />
    );

    const editButton = screen.getByRole('button', { name: /edit details/i });
    expect(editButton.hasAttribute('disabled')).toBe(false);
    fireEvent.click(editButton);

    expect((screen.getByLabelText('Summary') as HTMLInputElement).disabled).toBe(false);
    expect((screen.getByLabelText('Source') as HTMLInputElement).disabled).toBe(false);
    expect((screen.getByLabelText('Post Context') as HTMLTextAreaElement).disabled).toBe(false);
    expect(screen.queryByLabelText('Vendor')).toBeNull();
    expect(screen.queryByLabelText('Category')).toBeNull();
    expect(screen.queryByLabelText('Date')).toBeNull();
    expect(screen.queryByLabelText('Description')).toBeNull();
    expect(screen.queryByLabelText('Amount')).toBeNull();
    expect(screen.queryByLabelText('Currency')).toBeNull();
  });
});
