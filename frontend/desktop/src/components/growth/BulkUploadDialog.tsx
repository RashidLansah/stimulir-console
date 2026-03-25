import React, { useState, useRef, useCallback } from 'react';
import { cn } from '@/lib/utils';
import {
  Upload,
  X,
  FileSpreadsheet,
  Download,
  RefreshCw,
  CheckCircle2,
  AlertTriangle,
} from 'lucide-react';
import { leadsApi } from '@/lib/api/growth';
import type { GrowthICP, PipelineStage } from '@/lib/types/growth';
import { useToast } from '@/components/ui/toaster';

interface BulkUploadDialogProps {
  isOpen: boolean;
  onClose: () => void;
  onSuccess: () => void;
  icps: GrowthICP[];
  className?: string;
}

interface ParsedPreview {
  headers: string[];
  rows: string[][];
  totalRows: number;
}

interface UploadResult {
  created: number;
  skipped: number;
  duplicates: number;
  errors?: Array<{ row?: number; error: string }>;
}

const STAGE_OPTIONS: { value: PipelineStage; label: string }[] = [
  { value: 'signal', label: 'Signal' },
  { value: 'qualified', label: 'Qualified' },
  { value: 'contacted', label: 'Contacted' },
  { value: 'engaged', label: 'Engaged' },
  { value: 'demo', label: 'Demo' },
  { value: 'converted', label: 'Converted' },
];

function parseCSVLine(line: string): string[] {
  const result: string[] = [];
  let current = '';
  let inQuotes = false;

  for (let i = 0; i < line.length; i++) {
    const char = line[i];
    if (inQuotes) {
      if (char === '"' && line[i + 1] === '"') {
        current += '"';
        i++;
      } else if (char === '"') {
        inQuotes = false;
      } else {
        current += char;
      }
    } else {
      if (char === '"') {
        inQuotes = true;
      } else if (char === ',') {
        result.push(current.trim());
        current = '';
      } else {
        current += char;
      }
    }
  }
  result.push(current.trim());
  return result;
}

function parseCSVContent(text: string): ParsedPreview {
  const lines = text.split(/\r?\n/).filter((line) => line.trim().length > 0);
  if (lines.length === 0) {
    return { headers: [], rows: [], totalRows: 0 };
  }

  const headers = parseCSVLine(lines[0]);
  const dataLines = lines.slice(1);
  const previewRows = dataLines.slice(0, 5).map(parseCSVLine);

  return {
    headers,
    rows: previewRows,
    totalRows: dataLines.length,
  };
}

export function BulkUploadDialog({
  isOpen,
  onClose,
  onSuccess,
  icps,
  className,
}: BulkUploadDialogProps) {
  const { addToast } = useToast();
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<ParsedPreview | null>(null);
  const [selectedICP, setSelectedICP] = useState<string>('');
  const [selectedStage, setSelectedStage] = useState<PipelineStage>('qualified');
  const [uploading, setUploading] = useState(false);
  const [result, setResult] = useState<UploadResult | null>(null);
  const [downloadingTemplate, setDownloadingTemplate] = useState(false);

  const resetState = useCallback(() => {
    setSelectedFile(null);
    setPreview(null);
    setSelectedICP('');
    setSelectedStage('qualified');
    setUploading(false);
    setResult(null);
    if (fileInputRef.current) {
      fileInputRef.current.value = '';
    }
  }, []);

  const handleClose = useCallback(() => {
    resetState();
    onClose();
  }, [resetState, onClose]);

  const handleFileSelect = useCallback(
    (e: React.ChangeEvent<HTMLInputElement>) => {
      const file = e.target.files?.[0];
      if (!file) return;

      const isCSV = file.name.endsWith('.csv');
      const isXLSX = file.name.endsWith('.xlsx') || file.name.endsWith('.xls');

      if (!isCSV && !isXLSX) {
        addToast('Please select a CSV or XLSX file', 'warning');
        return;
      }

      setSelectedFile(file);
      setResult(null);

      // Only parse preview for CSV files. XLSX is sent to server directly.
      if (isCSV) {
        const reader = new FileReader();
        reader.onload = (event) => {
          const text = event.target?.result as string;
          const parsed = parseCSVContent(text);
          setPreview(parsed);
        };
        reader.onerror = () => {
          addToast('Failed to read file', 'error');
          setSelectedFile(null);
        };
        reader.readAsText(file);
      } else {
        // For XLSX, show basic file info without row preview
        setPreview({
          headers: [],
          rows: [],
          totalRows: 0,
        });
      }
    },
    [addToast]
  );

  const handleUpload = useCallback(async () => {
    if (!selectedFile) return;

    setUploading(true);
    try {
      const uploadResult = await leadsApi.bulkUpload(selectedFile, {
        icp_id: selectedICP || undefined,
        default_stage: selectedStage,
      });
      setResult(uploadResult);
      addToast(
        `Created ${uploadResult.created} leads${uploadResult.duplicates > 0 ? `, ${uploadResult.duplicates} duplicates skipped` : ''}`,
        uploadResult.created > 0 ? 'success' : 'info'
      );
      onSuccess();
    } catch (err: any) {
      const message =
        err.response?.data?.detail || err.message || 'Failed to upload leads';
      addToast(message, 'error');
    } finally {
      setUploading(false);
    }
  }, [selectedFile, selectedICP, selectedStage, addToast, onSuccess]);

  const handleDownloadTemplate = useCallback(async () => {
    setDownloadingTemplate(true);
    try {
      await leadsApi.downloadTemplate();
    } catch {
      addToast('Failed to download template', 'error');
    } finally {
      setDownloadingTemplate(false);
    }
  }, [addToast]);

  if (!isOpen) return null;

  const isXLSX =
    selectedFile?.name.endsWith('.xlsx') ||
    selectedFile?.name.endsWith('.xls');

  return (
    <>
      {/* Backdrop */}
      <div
        className="fixed inset-0 bg-transparent z-50"
        onClick={handleClose}
      />

      {/* Dialog */}
      <div
        className={cn(
          'fixed top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-full max-w-2xl bg-card border border-border rounded-xl shadow-2xl z-50 p-6 max-h-[90vh] overflow-y-auto',
          className
        )}
      >
        {/* Header */}
        <div className="flex items-center justify-between mb-6">
          <div className="flex items-center gap-3">
            <div className="p-2 bg-secondary rounded-lg">
              <Upload className="w-5 h-5 text-foreground" />
            </div>
            <div>
              <h3 className="text-lg font-semibold">Bulk Upload Leads</h3>
              <p className="text-sm text-muted-foreground">
                Import leads from a CSV or XLSX file
              </p>
            </div>
          </div>
          <button
            onClick={handleClose}
            className="p-1 hover:bg-secondary rounded-lg transition-colors"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Result State */}
        {result ? (
          <div className="space-y-4">
            <div className="flex items-center gap-3 p-4 bg-secondary/50 rounded-lg">
              <CheckCircle2 className="w-6 h-6 text-green-600 flex-shrink-0" />
              <div>
                <p className="font-medium">Upload Complete</p>
                <p className="text-sm text-muted-foreground mt-1">
                  Created {result.created} lead{result.created !== 1 ? 's' : ''}
                  {result.skipped > 0 &&
                    `, Skipped ${result.skipped}`}
                  {result.duplicates > 0 &&
                    `, ${result.duplicates} duplicate${result.duplicates !== 1 ? 's' : ''}`}
                </p>
                {result.errors && result.errors.length > 0 && (
                  <div className="mt-2 space-y-1">
                    {result.errors.slice(0, 5).map((err, idx) => (
                      <p
                        key={idx}
                        className="text-xs text-amber-600 flex items-center gap-1"
                      >
                        <AlertTriangle className="w-3 h-3 flex-shrink-0" />
                        {err.row ? `Row ${err.row}: ` : ''}{err.error}
                      </p>
                    ))}
                    {result.errors.length > 5 && (
                      <p className="text-xs text-muted-foreground">
                        ...and {result.errors.length - 5} more
                      </p>
                    )}
                  </div>
                )}
              </div>
            </div>

            <div className="flex justify-end gap-2">
              <button
                onClick={() => {
                  resetState();
                }}
                className="px-4 py-2 text-sm hover:bg-secondary rounded-lg transition-colors"
              >
                Upload More
              </button>
              <button
                onClick={handleClose}
                className="px-4 py-2 text-sm bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 transition-colors"
              >
                Done
              </button>
            </div>
          </div>
        ) : (
          <div className="space-y-5">
            {/* File Selection */}
            {!selectedFile ? (
              <div className="space-y-3">
                <div
                  onClick={() => fileInputRef.current?.click()}
                  className="border-2 border-dashed border-border rounded-lg p-8 text-center cursor-pointer hover:border-primary/50 hover:bg-secondary/30 transition-all"
                >
                  <FileSpreadsheet className="w-10 h-10 text-muted-foreground mx-auto mb-3" />
                  <p className="font-medium">Click to select a file</p>
                  <p className="text-sm text-muted-foreground mt-1">
                    Supports CSV and XLSX formats
                  </p>
                </div>

                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".csv,.xlsx,.xls"
                  onChange={handleFileSelect}
                  className="hidden"
                />

                {/* Download Template */}
                <button
                  onClick={handleDownloadTemplate}
                  disabled={downloadingTemplate}
                  className="flex items-center gap-2 text-sm text-primary hover:text-primary/80 transition-colors disabled:opacity-50"
                >
                  {downloadingTemplate ? (
                    <RefreshCw className="w-4 h-4 animate-spin" />
                  ) : (
                    <Download className="w-4 h-4" />
                  )}
                  Download CSV template
                </button>
              </div>
            ) : (
              <>
                {/* File Info */}
                <div className="flex items-center justify-between p-3 bg-secondary/50 rounded-lg">
                  <div className="flex items-center gap-3 min-w-0">
                    <FileSpreadsheet className="w-5 h-5 text-muted-foreground flex-shrink-0" />
                    <div className="min-w-0">
                      <p className="font-medium text-sm truncate">
                        {selectedFile.name}
                      </p>
                      <p className="text-xs text-muted-foreground">
                        {isXLSX
                          ? 'XLSX file - preview not available, rows will be parsed server-side'
                          : `${preview?.totalRows ?? 0} row${(preview?.totalRows ?? 0) !== 1 ? 's' : ''} detected`}
                      </p>
                    </div>
                  </div>
                  <button
                    onClick={resetState}
                    className="p-1.5 hover:bg-secondary rounded-lg transition-colors text-muted-foreground hover:text-foreground flex-shrink-0"
                    title="Remove file"
                  >
                    <X className="w-4 h-4" />
                  </button>
                </div>

                {/* CSV Preview Table */}
                {!isXLSX &&
                  preview &&
                  preview.headers.length > 0 &&
                  preview.rows.length > 0 && (
                    <div className="space-y-2">
                      <p className="text-sm font-medium">
                        Preview{' '}
                        <span className="text-muted-foreground font-normal">
                          (first {Math.min(preview.rows.length, 5)} of{' '}
                          {preview.totalRows} rows)
                        </span>
                      </p>
                      <div className="border border-border rounded-lg overflow-hidden max-h-48 overflow-y-auto">
                        <table className="w-full text-xs">
                          <thead>
                            <tr className="bg-secondary/50">
                              {preview.headers.map((header, idx) => (
                                <th
                                  key={idx}
                                  className="px-3 py-2 text-left font-medium text-muted-foreground whitespace-nowrap"
                                >
                                  {header}
                                </th>
                              ))}
                            </tr>
                          </thead>
                          <tbody>
                            {preview.rows.map((row, rowIdx) => (
                              <tr
                                key={rowIdx}
                                className={cn(
                                  'border-t border-border',
                                  rowIdx % 2 === 1 && 'bg-secondary/20'
                                )}
                              >
                                {row.map((cell, cellIdx) => (
                                  <td
                                    key={cellIdx}
                                    className="px-3 py-1.5 text-foreground whitespace-nowrap max-w-[200px] truncate"
                                    title={cell}
                                  >
                                    {cell || (
                                      <span className="text-muted-foreground/50 italic">
                                        empty
                                      </span>
                                    )}
                                  </td>
                                ))}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}

                {/* Options */}
                <div className="grid grid-cols-2 gap-4">
                  {/* ICP Selector */}
                  <div>
                    <label className="block text-sm font-medium mb-1.5">
                      Assign to ICP{' '}
                      <span className="text-muted-foreground font-normal">
                        (optional)
                      </span>
                    </label>
                    <select
                      value={selectedICP}
                      onChange={(e) => setSelectedICP(e.target.value)}
                      className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                    >
                      <option value="">None</option>
                      {icps.map((icp) => (
                        <option key={icp.id} value={icp.id}>
                          {icp.name}
                        </option>
                      ))}
                    </select>
                  </div>

                  {/* Stage Selector */}
                  <div>
                    <label className="block text-sm font-medium mb-1.5">
                      Default Stage
                    </label>
                    <select
                      value={selectedStage}
                      onChange={(e) =>
                        setSelectedStage(e.target.value as PipelineStage)
                      }
                      className="w-full px-3 py-2 bg-background border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                    >
                      {STAGE_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                {/* Actions */}
                <div className="flex items-center justify-between pt-2">
                  <button
                    onClick={handleDownloadTemplate}
                    disabled={downloadingTemplate}
                    className="flex items-center gap-2 text-sm text-primary hover:text-primary/80 transition-colors disabled:opacity-50"
                  >
                    {downloadingTemplate ? (
                      <RefreshCw className="w-4 h-4 animate-spin" />
                    ) : (
                      <Download className="w-4 h-4" />
                    )}
                    Download template
                  </button>

                  <div className="flex items-center gap-2">
                    <button
                      onClick={handleClose}
                      className="px-4 py-2 text-sm hover:bg-secondary rounded-lg transition-colors"
                    >
                      Cancel
                    </button>
                    <button
                      onClick={handleUpload}
                      disabled={uploading}
                      className={cn(
                        'flex items-center gap-2 px-4 py-2 text-sm bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 transition-colors',
                        'disabled:opacity-50 disabled:cursor-not-allowed'
                      )}
                    >
                      {uploading ? (
                        <>
                          <RefreshCw className="w-4 h-4 animate-spin" />
                          Uploading...
                        </>
                      ) : (
                        <>
                          <Upload className="w-4 h-4" />
                          Upload
                        </>
                      )}
                    </button>
                  </div>
                </div>
              </>
            )}
          </div>
        )}
      </div>
    </>
  );
}
