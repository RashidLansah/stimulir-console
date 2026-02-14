import React from 'react';
import { Banknote, FileText, Receipt, RefreshCw, Radar, UserRound, Wrench } from 'lucide-react';

export type TaskType =
  | 'invoice'
  | 'expense'
  | 'reconciliation'
  | 'bank_transaction'
  | 'bookkeeping'
  | 'growth_signal'
  | 'growth_lead'
  | 'growth_task'
  | 'engineering_linear_issue'
  | 'developer_task';

export type ConfidenceColor = { bg: string; text: string; border: string };

export function getConfidenceColor(score: number | null): ConfidenceColor {
  if (score === null) return { bg: 'bg-gray-100', text: 'text-gray-500', border: 'border-gray-300' };
  if (score >= 90) return { bg: 'bg-green-100', text: 'text-green-700', border: 'border-green-300' };
  if (score >= 70) return { bg: 'bg-yellow-100', text: 'text-yellow-700', border: 'border-yellow-300' };
  if (score >= 50) return { bg: 'bg-orange-100', text: 'text-orange-700', border: 'border-orange-300' };
  return { bg: 'bg-red-100', text: 'text-red-700', border: 'border-red-300' };
}

export function getTypeIcon(type: TaskType, className: string = 'w-5 h-5') {
  switch (type) {
    case 'invoice':
      return <FileText className={className} />;
    case 'expense':
      return <Receipt className={className} />;
    case 'reconciliation':
      return <RefreshCw className={className} />;
    case 'bank_transaction':
      return <Banknote className={className} />;
    case 'growth_signal':
      return <Radar className={className} />;
    case 'growth_lead':
      return <UserRound className={className} />;
    case 'growth_task':
      return <RefreshCw className={className} />;
    case 'engineering_linear_issue':
    case 'developer_task':
      return <Wrench className={className} />;
    default:
      return <FileText className={className} />;
  }
}

export function getTypeColor(type: TaskType): string {
  switch (type) {
    case 'invoice':
      return 'bg-blue-100 text-blue-700';
    case 'expense':
      return 'bg-purple-100 text-purple-700';
    case 'reconciliation':
      return 'bg-orange-100 text-orange-700';
    case 'bank_transaction':
      return 'bg-emerald-100 text-emerald-700';
    case 'growth_signal':
      return 'bg-blue-100 text-blue-700';
    case 'growth_lead':
      return 'bg-cyan-100 text-cyan-700';
    case 'growth_task':
      return 'bg-indigo-100 text-indigo-700';
    case 'engineering_linear_issue':
    case 'developer_task':
      return 'bg-slate-100 text-slate-700';
    default:
      return 'bg-gray-100 text-gray-700';
  }
}

export function formatCurrency(amount: number, currency: string = 'GBP'): string {
  const symbols: Record<string, string> = { GBP: '£', USD: '$', EUR: '€' };
  return `${symbols[currency] || currency} ${amount.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}
