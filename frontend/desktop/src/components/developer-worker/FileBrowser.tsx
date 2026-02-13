/**
 * FileBrowser Component
 * File explorer for the developer worker container
 */

import React, { useState, useCallback } from 'react';
import { cn } from '@/lib/utils';
import { useAppDialog } from '@/components/ui/app-dialog';
import {
  Folder,
  FolderOpen,
  File,
  FileCode,
  FileJson,
  FileText,
  Image,
  ChevronRight,
  ChevronDown,
  RefreshCw,
  Home,
  ArrowUp,
  Plus,
  Trash2,
  Search,
  MoreVertical,
} from 'lucide-react';
import type { FileInfo, FileType } from '@/lib/types/developer-worker';

interface FileBrowserProps {
  files: FileInfo[];
  currentPath: string;
  onNavigate: (path: string) => void;
  onFileSelect: (file: FileInfo) => void;
  onFileCreate?: (path: string, type: FileType) => void;
  onFileDelete?: (path: string) => void;
  onRefresh?: () => void;
  isLoading?: boolean;
  className?: string;
}

// Get icon for file type
function getFileIcon(file: FileInfo) {
  if (file.type === 'directory') {
    return <Folder className="w-4 h-4 text-amber-500" />;
  }

  const ext = file.name.split('.').pop()?.toLowerCase();
  
  switch (ext) {
    case 'js':
    case 'jsx':
    case 'ts':
    case 'tsx':
    case 'py':
    case 'rb':
    case 'go':
    case 'rs':
    case 'java':
    case 'c':
    case 'cpp':
    case 'h':
      return <FileCode className="w-4 h-4 text-blue-500" />;
    case 'json':
    case 'yaml':
    case 'yml':
    case 'toml':
      return <FileJson className="w-4 h-4 text-yellow-500" />;
    case 'md':
    case 'txt':
    case 'rst':
      return <FileText className="w-4 h-4 text-gray-500" />;
    case 'png':
    case 'jpg':
    case 'jpeg':
    case 'gif':
    case 'svg':
    case 'webp':
      return <Image className="w-4 h-4 text-purple-500" />;
    default:
      return <File className="w-4 h-4 text-gray-400" />;
  }
}

// Format file size
function formatSize(bytes?: number): string {
  if (bytes === undefined) return '';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function FileBrowser({
  files,
  currentPath,
  onNavigate,
  onFileSelect,
  onFileCreate,
  onFileDelete,
  onRefresh,
  isLoading = false,
  className,
}: FileBrowserProps) {
  const [selectedFile, setSelectedFile] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [showNewMenu, setShowNewMenu] = useState(false);
  const [contextMenu, setContextMenu] = useState<{ file: FileInfo; x: number; y: number } | null>(null);
  const { prompt, confirm } = useAppDialog();

  // Parse current path into segments
  const pathSegments = currentPath.split('/').filter(Boolean);

  // Navigate to parent directory
  const navigateUp = useCallback(() => {
    const parentPath = pathSegments.slice(0, -1).join('/') || '/';
    onNavigate(parentPath);
  }, [pathSegments, onNavigate]);

  // Navigate to root
  const navigateHome = useCallback(() => {
    onNavigate('/');
  }, [onNavigate]);

  // Handle file click
  const handleFileClick = useCallback((file: FileInfo) => {
    if (file.type === 'directory') {
      onNavigate(file.path);
    } else {
      setSelectedFile(file.path);
      onFileSelect(file);
    }
  }, [onNavigate, onFileSelect]);

  // Handle file double-click
  const handleFileDoubleClick = useCallback((file: FileInfo) => {
    if (file.type !== 'directory') {
      onFileSelect(file);
    }
  }, [onFileSelect]);

  // Filter files by search
  const filteredFiles = files.filter(file =>
    file.name.toLowerCase().includes(searchQuery.toLowerCase())
  );

  // Sort files: directories first, then alphabetically
  const sortedFiles = [...filteredFiles].sort((a, b) => {
    if (a.type === 'directory' && b.type !== 'directory') return -1;
    if (a.type !== 'directory' && b.type === 'directory') return 1;
    return a.name.localeCompare(b.name);
  });

  // Handle context menu
  const handleContextMenu = useCallback((e: React.MouseEvent, file: FileInfo) => {
    e.preventDefault();
    setContextMenu({ file, x: e.clientX, y: e.clientY });
  }, []);

  // Close context menu
  const closeContextMenu = useCallback(() => {
    setContextMenu(null);
  }, []);

  return (
    <div className={cn("flex flex-col bg-card border border-border rounded-lg overflow-hidden", className)}>
      {/* Header */}
      <div className="flex items-center gap-2 px-3 py-2 bg-secondary/50 border-b border-border">
        <button
          onClick={navigateHome}
          className="p-1.5 hover:bg-secondary rounded transition-colors"
          title="Home"
        >
          <Home className="w-4 h-4" />
        </button>
        <button
          onClick={navigateUp}
          disabled={currentPath === '/'}
          className="p-1.5 hover:bg-secondary rounded transition-colors disabled:opacity-50"
          title="Up"
        >
          <ArrowUp className="w-4 h-4" />
        </button>
        <button
          onClick={onRefresh}
          disabled={isLoading}
          className="p-1.5 hover:bg-secondary rounded transition-colors disabled:opacity-50"
          title="Refresh"
        >
          <RefreshCw className={cn("w-4 h-4", isLoading && "animate-spin")} />
        </button>
        
        {/* Breadcrumb */}
        <div className="flex-1 flex items-center gap-1 text-sm overflow-x-auto">
          <button
            onClick={navigateHome}
            className="text-muted-foreground hover:text-foreground"
          >
            /
          </button>
          {pathSegments.map((segment, idx) => (
            <React.Fragment key={idx}>
              <ChevronRight className="w-3 h-3 text-muted-foreground flex-shrink-0" />
              <button
                onClick={() => onNavigate('/' + pathSegments.slice(0, idx + 1).join('/'))}
                className="text-muted-foreground hover:text-foreground truncate max-w-32"
              >
                {segment}
              </button>
            </React.Fragment>
          ))}
        </div>

        {/* New file/folder */}
        {onFileCreate && (
          <div className="relative">
            <button
              onClick={() => setShowNewMenu(!showNewMenu)}
              className="p-1.5 hover:bg-secondary rounded transition-colors"
              title="New"
            >
              <Plus className="w-4 h-4" />
            </button>
            {showNewMenu && (
              <>
                <div className="fixed inset-0 z-10" onClick={() => setShowNewMenu(false)} />
                <div className="absolute right-0 top-full mt-1 bg-card border border-border rounded-lg shadow-lg overflow-hidden z-20 min-w-32">
                  <button
                    onClick={async () => {
                      const name = await prompt({
                        title: 'Create file',
                        message: 'Enter a file name.',
                        inputLabel: 'File name',
                        confirmText: 'Create',
                        cancelText: 'Cancel',
                        defaultValue: '',
                      });
                      if (name) onFileCreate(currentPath + '/' + name, 'file');
                      setShowNewMenu(false);
                    }}
                    className="w-full flex items-center gap-2 px-3 py-2 text-sm hover:bg-secondary transition-colors"
                  >
                    <File className="w-4 h-4" />
                    New File
                  </button>
                  <button
                    onClick={async () => {
                      const name = await prompt({
                        title: 'Create folder',
                        message: 'Enter a folder name.',
                        inputLabel: 'Folder name',
                        confirmText: 'Create',
                        cancelText: 'Cancel',
                        defaultValue: '',
                      });
                      if (name) onFileCreate(currentPath + '/' + name, 'directory');
                      setShowNewMenu(false);
                    }}
                    className="w-full flex items-center gap-2 px-3 py-2 text-sm hover:bg-secondary transition-colors"
                  >
                    <Folder className="w-4 h-4" />
                    New Folder
                  </button>
                </div>
              </>
            )}
          </div>
        )}
      </div>

      {/* Search */}
      <div className="px-3 py-2 border-b border-border">
        <div className="relative">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search files..."
            className="w-full pl-8 pr-3 py-1.5 bg-secondary rounded text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
          />
        </div>
      </div>

      {/* File list */}
      <div className="flex-1 overflow-y-auto">
        {isLoading ? (
          <div className="flex items-center justify-center py-8">
            <RefreshCw className="w-6 h-6 animate-spin text-muted-foreground" />
          </div>
        ) : sortedFiles.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-8 text-muted-foreground">
            <Folder className="w-8 h-8 mb-2 opacity-30" />
            <p className="text-sm">
              {searchQuery ? 'No matching files' : 'Empty directory'}
            </p>
          </div>
        ) : (
          <div className="divide-y divide-border">
            {sortedFiles.map((file) => (
              <div
                key={file.path}
                onClick={() => handleFileClick(file)}
                onDoubleClick={() => handleFileDoubleClick(file)}
                onContextMenu={(e) => handleContextMenu(e, file)}
                className={cn(
                  "flex items-center gap-3 px-3 py-2 cursor-pointer transition-colors",
                  "hover:bg-secondary/50",
                  selectedFile === file.path && "bg-primary/10"
                )}
              >
                {getFileIcon(file)}
                <div className="flex-1 min-w-0">
                  <div className={cn(
                    "text-sm truncate",
                    file.isHidden && "text-muted-foreground"
                  )}>
                    {file.name}
                  </div>
                </div>
                <div className="text-xs text-muted-foreground">
                  {file.type !== 'directory' && formatSize(file.size)}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Status bar */}
      <div className="px-3 py-1.5 bg-secondary/30 border-t border-border text-xs text-muted-foreground">
        {sortedFiles.length} items
        {searchQuery && ` (filtered from ${files.length})`}
      </div>

      {/* Context menu */}
      {contextMenu && (
        <>
          <div className="fixed inset-0 z-40" onClick={closeContextMenu} />
          <div
            className="fixed bg-card border border-border rounded-lg shadow-lg overflow-hidden z-50 min-w-36"
            style={{ left: contextMenu.x, top: contextMenu.y }}
          >
            <button
              onClick={() => {
                onFileSelect(contextMenu.file);
                closeContextMenu();
              }}
              className="w-full flex items-center gap-2 px-3 py-2 text-sm hover:bg-secondary transition-colors"
            >
              Open
            </button>
            {onFileDelete && (
              <button
                onClick={async () => {
                  const shouldDelete = await confirm({
                    title: 'Delete file',
                    message: `Delete ${contextMenu.file.name}?`,
                    confirmText: 'Delete',
                    cancelText: 'Cancel',
                    destructive: true,
                  });
                  if (shouldDelete) {
                    onFileDelete(contextMenu.file.path);
                  }
                  closeContextMenu();
                }}
                className="w-full flex items-center gap-2 px-3 py-2 text-sm text-red-500 hover:bg-red-100 dark:hover:bg-red-900/30 transition-colors"
              >
                <Trash2 className="w-4 h-4" />
                Delete
              </button>
            )}
          </div>
        </>
      )}
    </div>
  );
}

export default FileBrowser;
