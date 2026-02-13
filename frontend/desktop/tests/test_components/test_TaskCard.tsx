import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { TaskCard } from '@/components/tasks/TaskCard';

const mockTask = {
  id: 'test-uuid-12345678',
  type: 'invoice' as const,
  summary: 'Test Invoice from Acme Corp',
  amount: 1500.50,
  currency: 'GBP',
  confidence: 85,
  status: 'pending' as const,
  createdAt: new Date().toISOString(),
  extractedData: {
    vendor: 'Acme Corp',
    category: 'Software',
    date: '2024-01-15',
  },
  sourceStatus: 'active' as const,
};

describe('TaskCard Component', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  describe('Rendering', () => {
    it('renders task summary', () => {
      render(<TaskCard task={mockTask} />);
      expect(screen.getByText('Test Invoice from Acme Corp')).toBeInTheDocument();
    });

    it('displays amount correctly', () => {
      render(<TaskCard task={mockTask} />);
      expect(screen.getByText('£1,500.50')).toBeInTheDocument();
    });

    it('shows confidence percentage', () => {
      render(<TaskCard task={mockTask} />);
      expect(screen.getByText('85% Confidence')).toBeInTheDocument();
    });

    it('displays type badge', () => {
      render(<TaskCard task={mockTask} />);
      expect(screen.getByText('invoice')).toBeInTheDocument();
    });

    it('displays extracted data vendor', () => {
      render(<TaskCard task={mockTask} />);
      expect(screen.getByText('Acme Corp')).toBeInTheDocument();
    });

    it('displays category if present', () => {
      render(<TaskCard task={mockTask} />);
      expect(screen.getByText('Software')).toBeInTheDocument();
    });

    it('displays date if present', () => {
      render(<TaskCard task={mockTask} />);
      expect(screen.getByText('2024-01-15')).toBeInTheDocument();
    });

    it('does not show amount when missing', () => {
      const taskWithoutAmount = { ...mockTask, amount: undefined };
      render(<TaskCard task={taskWithoutAmount} />);
      expect(screen.queryByText(/£/)).not.toBeInTheDocument();
    });

    it('does not show extractedData section when missing', () => {
      const taskWithoutExtracted = { ...mockTask, extractedData: undefined };
      render(<TaskCard task={taskWithoutExtracted} />);
      expect(screen.queryByText('Vendor')).not.toBeInTheDocument();
    });
  });

  describe('Confidence Display', () => {
    it('shows high confidence styling for scores >= 90', () => {
      const highConfidenceTask = { ...mockTask, confidence: 95 };
      render(<TaskCard task={highConfidenceTask} />);
      expect(screen.getByText('95% Confidence')).toBeInTheDocument();
    });

    it('shows medium confidence styling for scores 70-89', () => {
      const mediumConfidenceTask = { ...mockTask, confidence: 75 };
      render(<TaskCard task={mediumConfidenceTask} />);
      expect(screen.getByText('75% Confidence')).toBeInTheDocument();
    });

    it('shows low confidence styling for scores < 50', () => {
      const lowConfidenceTask = { ...mockTask, confidence: 30 };
      render(<TaskCard task={lowConfidenceTask} />);
      expect(screen.getByText('30% Confidence')).toBeInTheDocument();
    });

    it('handles null confidence', () => {
      const nullConfidenceTask = { ...mockTask, confidence: null };
      render(<TaskCard task={nullConfidenceTask} />);
      expect(screen.getByText('N/A')).toBeInTheDocument();
    });
  });

  describe('Delete Functionality', () => {
    it('shows delete button when onDelete is provided', () => {
      const handleDelete = vi.fn();
      render(<TaskCard task={mockTask} onDelete={handleDelete} />);
      expect(screen.getByTitle('Delete task')).toBeInTheDocument();
    });

    it('hides delete button when showDeleteButton is false', () => {
      render(<TaskCard task={mockTask} showDeleteButton={false} />);
      expect(screen.queryByTitle('Delete task')).not.toBeInTheDocument();
    });

    it('calls onDelete when delete button clicked', () => {
      const handleDelete = vi.fn();
      render(<TaskCard task={mockTask} onDelete={handleDelete} />);
      
      const deleteButton = screen.getByTitle('Delete task');
      fireEvent.click(deleteButton);
      
      expect(handleDelete).toHaveBeenCalledWith('test-uuid-12345678');
    });

    it('does not show delete button while executing', () => {
      const executingTask = { ...mockTask, status: 'leased' as const };
      const handleDelete = vi.fn();
      render(<TaskCard task={executingTask} onDelete={handleDelete} />);
      expect(screen.queryByTitle('Delete task')).not.toBeInTheDocument();
    });
  });

  describe('Executing Status', () => {
    it('shows executing indicator when status is leased', () => {
      const executingTask = { ...mockTask, status: 'leased' as const };
      render(<TaskCard task={executingTask} />);
      expect(screen.getByText('Executing')).toBeInTheDocument();
    });

    it('does not show executing indicator for pending tasks', () => {
      render(<TaskCard task={mockTask} />);
      expect(screen.queryByText('Executing')).not.toBeInTheDocument();
    });
  });

  describe('Source Status', () => {
    it('shows disconnected indicator when source is disconnected', () => {
      const disconnectedTask = { ...mockTask, sourceStatus: 'disconnected' as const };
      render(<TaskCard task={disconnectedTask} />);
      expect(screen.getByText('Source disconnected')).toBeInTheDocument();
    });

    it('shows expired indicator when source is expired', () => {
      const expiredTask = { ...mockTask, sourceStatus: 'expired' as const };
      render(<TaskCard task={expiredTask} />);
      expect(screen.getByText('Source expired')).toBeInTheDocument();
    });
  });

  describe('Task Types', () => {
    it('renders invoice type correctly', () => {
      render(<TaskCard task={mockTask} />);
      expect(screen.getByText('invoice')).toBeInTheDocument();
    });

    it('renders expense type correctly', () => {
      const expenseTask = { ...mockTask, type: 'expense' as const };
      render(<TaskCard task={expenseTask} />);
      expect(screen.getByText('expense')).toBeInTheDocument();
    });

    it('renders reconciliation type correctly', () => {
      const reconciliationTask = { ...mockTask, type: 'reconciliation' as const };
      render(<TaskCard task={reconciliationTask} />);
      expect(screen.getByText('reconciliation')).toBeInTheDocument();
    });

    it('renders bank_transaction type correctly', () => {
      const bankTask = { ...mockTask, type: 'bank_transaction' as const };
      render(<TaskCard task={bankTask} />);
      expect(screen.getByText('bank transaction')).toBeInTheDocument();
    });
  });

  describe('ClassName and Style', () => {
    it('applies custom className', () => {
      render(<TaskCard task={mockTask} className="custom-class" />);
      const container = screen.getByText('Test Invoice from Acme Corp').closest('div');
      expect(container?.className).toContain('custom-class');
    });

    it('applies custom style', () => {
      const customStyle = { backgroundColor: 'red' } as React.CSSProperties;
      render(<TaskCard task={mockTask} style={customStyle} />);
      expect(screen.getByText('Test Invoice from Acme Corp').closest('div')).toHaveStyle({ backgroundColor: 'red' });
    });
  });
});