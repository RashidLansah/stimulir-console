/**
 * TerminalOutput Component
 * Displays command output with ANSI color support
 */

import React, { useEffect, useRef } from 'react';
import { cn } from '@/lib/utils';
import {
  Terminal,
  Trash2,
  Copy,
  Check,
  StopCircle,
  Loader2,
} from 'lucide-react';

interface TerminalOutputProps {
  output: string;
  isRunning?: boolean;
  onClear?: () => void;
  onCancel?: () => void;
  maxHeight?: number | string;
  className?: string;
}

// Simple ANSI to HTML converter
function ansiToHtml(text: string): string {
  // Map ANSI codes to Tailwind classes
  const ansiMap: Record<string, string> = {
    '30': 'text-gray-900 dark:text-gray-100',
    '31': 'text-red-500',
    '32': 'text-green-500',
    '33': 'text-yellow-500',
    '34': 'text-blue-500',
    '35': 'text-purple-500',
    '36': 'text-cyan-500',
    '37': 'text-gray-300',
    '90': 'text-gray-500',
    '91': 'text-red-400',
    '92': 'text-green-400',
    '93': 'text-yellow-400',
    '94': 'text-blue-400',
    '95': 'text-purple-400',
    '96': 'text-cyan-400',
    '1': 'font-bold',
    '3': 'italic',
    '4': 'underline',
  };

  // Escape HTML
  let html = text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');

  // Replace ANSI codes with spans
  html = html.replace(/\x1b\[([0-9;]+)m/g, (_, codes) => {
    const codeList = codes.split(';');
    const classes = codeList
      .map((code: string) => ansiMap[code])
      .filter(Boolean)
      .join(' ');
    
    if (codes === '0' || codes === '') {
      return '</span>';
    }
    return classes ? `<span class="${classes}">` : '';
  });

  // Handle reset codes
  html = html.replace(/\x1b\[0m/g, '</span>');

  return html;
}

export function TerminalOutput({
  output,
  isRunning = false,
  onClear,
  onCancel,
  maxHeight = 400,
  className,
}: TerminalOutputProps) {
  const [copied, setCopied] = React.useState(false);
  const outputRef = useRef<HTMLDivElement>(null);

  // Auto-scroll to bottom on new output
  useEffect(() => {
    if (outputRef.current) {
      outputRef.current.scrollTop = outputRef.current.scrollHeight;
    }
  }, [output]);

  const handleCopy = () => {
    // Strip ANSI codes for clipboard
    const cleanText = output.replace(/\x1b\[[0-9;]*m/g, '');
    navigator.clipboard.writeText(cleanText);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const lines = output.split('\n');

  return (
    <div className={cn("flex flex-col bg-gray-900 rounded-lg overflow-hidden", className)}>
      {/* Header */}
      <div className="flex items-center justify-between px-3 py-2 bg-gray-800 border-b border-gray-700">
        <div className="flex items-center gap-2">
          <Terminal className="w-4 h-4 text-gray-400" />
          <span className="text-sm text-gray-300">Terminal Output</span>
          {isRunning && (
            <div className="flex items-center gap-1.5 text-xs text-amber-400">
              <Loader2 className="w-3 h-3 animate-spin" />
              Running...
            </div>
          )}
        </div>
        <div className="flex items-center gap-1">
          {isRunning && onCancel && (
            <button
              onClick={onCancel}
              className="p-1.5 hover:bg-gray-700 rounded text-red-400 hover:text-red-300 transition-colors"
              title="Cancel"
            >
              <StopCircle className="w-4 h-4" />
            </button>
          )}
          <button
            onClick={handleCopy}
            disabled={!output}
            className="p-1.5 hover:bg-gray-700 rounded text-gray-400 hover:text-gray-200 transition-colors disabled:opacity-50"
            title="Copy"
          >
            {copied ? (
              <Check className="w-4 h-4 text-green-400" />
            ) : (
              <Copy className="w-4 h-4" />
            )}
          </button>
          {onClear && (
            <button
              onClick={onClear}
              disabled={!output}
              className="p-1.5 hover:bg-gray-700 rounded text-gray-400 hover:text-gray-200 transition-colors disabled:opacity-50"
              title="Clear"
            >
              <Trash2 className="w-4 h-4" />
            </button>
          )}
        </div>
      </div>

      {/* Output area */}
      <div
        ref={outputRef}
        className="overflow-auto p-3 font-mono text-sm"
        style={{ maxHeight }}
      >
        {output ? (
          <div className="space-y-0">
            {lines.map((line, idx) => (
              <div
                key={idx}
                className="text-gray-200 whitespace-pre-wrap break-all"
                dangerouslySetInnerHTML={{ __html: ansiToHtml(line) || '&nbsp;' }}
              />
            ))}
            {isRunning && (
              <span className="inline-block w-2 h-4 bg-gray-400 animate-pulse ml-0.5" />
            )}
          </div>
        ) : (
          <div className="text-gray-500 italic">
            No output yet. Run a command to see results.
          </div>
        )}
      </div>
    </div>
  );
}

export default TerminalOutput;
