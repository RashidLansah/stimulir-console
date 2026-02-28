import { useEffect, useMemo, useRef, useState } from 'react';
import DOMPurify from 'dompurify';
import ReactMarkdown from 'react-markdown';
import type { Components } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import mermaid from 'mermaid';
import { Check, ChevronDown, Copy, Download, Expand, Minimize2, PanelRightClose, Upload } from 'lucide-react';
import type { ArtifactRecord, ArtifactVersionSnapshot } from '@/lib/types/artifacts';
import { ReactArtifactSandbox } from './ReactArtifactSandbox';

interface ArtifactPaneProps {
  artifact: ArtifactRecord;
  onClose: () => void;
  onExpand: () => void;
  onPublish?: (artifact: ArtifactRecord) => void | Promise<void>;
}

function HtmlArtifactFrame({ content, title }: { content: string; title: string }) {
  return (
    <iframe
      srcDoc={content}
      sandbox="allow-same-origin allow-popups"
      className="h-full min-h-[420px] w-full rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))]"
      style={{ display: 'block' }}
      scrolling="auto"
      title={title}
    />
  );
}

export function ArtifactContent({ artifact, showSource = false }: { artifact: ArtifactRecord; showSource?: boolean }) {
  const rendersHtmlIframe =
    !showSource &&
    artifact.status !== 'streaming' &&
    artifact.type === 'text/html' &&
    !looksLikeMarkdownInHtml(artifact.content);
  const sanitizedSvg = useMemo(
    () => DOMPurify.sanitize(artifact.content, { USE_PROFILES: { svg: true, svgFilters: true } }),
    [artifact.content]
  );

  if (showSource) {
    return (
      <div className="min-h-full min-w-0 bg-[hsl(var(--chat-bg,30_25%_98%))] p-4">
        <div className="mb-3 rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-4 py-3">
          <p className="text-xs font-semibold tracking-tight text-foreground">Source code</p>
          <p className="mt-1 text-[11px] text-[hsl(var(--chat-muted,30_10%_55%))]">
            Raw artifact payload{artifact.status === 'streaming' ? ' (live)' : ''}.
          </p>
        </div>
        <pre className="overflow-x-auto whitespace-pre-wrap break-words rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] p-4 text-xs text-foreground">
          {artifact.content || (artifact.status === 'streaming' ? '' : '// No source content')}
        </pre>
      </div>
    );
  }

  if (artifact.status === 'streaming') {
    if (!artifact.content.trim()) {
      return (
        <div className="min-h-full min-w-0 bg-[hsl(var(--chat-bg,30_25%_98%))] p-4">
          <div className="rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] p-4">
            <p className="text-sm font-medium text-foreground">Generating artifact...</p>
            <p className="mt-1 text-xs text-[hsl(var(--chat-muted,30_10%_55%))]">
              Live updates will appear here as content streams in.
            </p>
          </div>
        </div>
      );
    }

    // While streaming, prefer a raw live preview so partial HTML/markdown is always visible.
    return (
      <div className="min-h-full min-w-0 bg-[hsl(var(--chat-bg,30_25%_98%))] p-4">
        <div className="mb-3 rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-4 py-3">
          <p className="text-xs font-semibold tracking-tight text-foreground">Streaming preview</p>
          <p className="mt-1 text-[11px] text-[hsl(var(--chat-muted,30_10%_55%))]">
            Rendering final artifact when stream completes.
          </p>
        </div>
        <pre className="overflow-x-auto whitespace-pre-wrap break-words rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] p-4 text-xs text-foreground">
          {artifact.content}
        </pre>
      </div>
    );
  }

  return (
    <div
      className={
        rendersHtmlIframe
          ? "h-full min-w-0 bg-[hsl(var(--chat-bg,30_25%_98%))] p-3"
          : "min-h-full min-w-0 bg-[hsl(var(--chat-bg,30_25%_98%))] p-4"
      }
    >
      {artifact.type === 'text/markdown' && (
        <div className="prose prose-sm max-w-none min-w-0 break-words chat-prose">
          <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>
            {artifact.content}
          </ReactMarkdown>
        </div>
      )}

      {artifact.type === 'text/html' && (
        looksLikeMarkdownInHtml(artifact.content) ? (
          <div className="prose prose-sm max-w-none min-w-0 break-words chat-prose">
            <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>
              {artifact.content}
            </ReactMarkdown>
          </div>
        ) : (
          <HtmlArtifactFrame content={artifact.content} title={artifact.title} />
        )
      )}

      {artifact.type === 'image/svg+xml' && (
        <div
          className="min-w-0 overflow-x-auto rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-white p-4 [&_svg]:h-auto [&_svg]:max-w-full"
          dangerouslySetInnerHTML={{ __html: sanitizedSvg }}
        />
      )}

      {artifact.type === 'application/vnd.ant.mermaid' && <MermaidArtifact content={artifact.content} />}

      {artifact.type === 'application/vnd.ant.react' && (
        <div className="h-full min-h-0 min-w-0">
          <ReactArtifactSandbox code={artifact.content} title={artifact.title} />
        </div>
      )}

      {!['text/markdown', 'text/html', 'image/svg+xml', 'application/vnd.ant.mermaid', 'application/vnd.ant.react'].includes(
        artifact.type
      ) && (
        <pre className="overflow-x-auto rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-bg,30_25%_98%))] p-4 text-xs text-foreground">
          {artifact.content}
        </pre>
      )}
    </div>
  );
}

function getHumanReadableType(type: string): string {
  switch (type) {
    case 'text/markdown':
      return 'Document';
    case 'text/html':
      return 'Rich content';
    case 'image/svg+xml':
      return 'SVG graphic';
    case 'application/vnd.ant.mermaid':
      return 'Diagram';
    case 'application/vnd.ant.react':
      return 'Interactive';
    default:
      return type;
  }
}

function artifactFileExtension(type: string): string {
  switch (type) {
    case 'text/markdown':
      return 'md';
    case 'text/html':
      return 'html';
    case 'image/svg+xml':
      return 'svg';
    case 'application/vnd.ant.mermaid':
      return 'mmd';
    case 'application/vnd.ant.react':
      return 'tsx';
    default:
      return 'txt';
  }
}

function artifactMimeType(type: string): string {
  switch (type) {
    case 'application/vnd.ant.mermaid':
      return 'text/plain;charset=utf-8';
    case 'application/vnd.ant.react':
      return 'text/plain;charset=utf-8';
    default:
      return `${type};charset=utf-8`;
  }
}

function slugifyArtifactTitle(title: string): string {
  const slug = (title || 'artifact')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/(^-|-$)/g, '');
  return slug || 'artifact';
}

function renderArtifactTextForClipboard(artifact: ArtifactRecord): string {
  if (artifact.type !== 'text/html') {
    return artifact.content || '';
  }

  try {
    const parser = new DOMParser();
    const doc = parser.parseFromString(artifact.content || '', 'text/html');
    return (doc.body?.textContent || '').trim() || artifact.content || '';
  } catch {
    return artifact.content || '';
  }
}

function looksLikeMarkdownInHtml(html: string): boolean {
  const hasMarkdownPatterns = /```|^\s*#{1,6}\s|^\s*[-*]\s+|\*\*[^*]+\*\*|^\s*\|.*\|\s*$/m.test(html);
  if (!hasMarkdownPatterns) return false;

  const hasHtmlTags = /<[a-z][^>]*>/i.test(html);
  if (!hasHtmlTags) return true;

  // Common failure mode: markdown-ish content wrapped inside a plain HTML container (<p> / <div>)
  // which would otherwise render raw markdown tokens in the HTML artifact view.
  if (/white-space:\s*pre-wrap/i.test(html)) return true;

  const richHtmlSignals = /<(table|ul|ol|style|svg|canvas)\b/i.test(html);
  return !richHtmlSignals;
}

const markdownComponents: Components = {
  table({ children, ...props }) {
    return (
      <div className="my-3 w-full overflow-x-auto">
        <table className="min-w-[560px] border-collapse border border-[hsl(var(--chat-border,30_15%_90%))] text-sm" {...props}>
          {children}
        </table>
      </div>
    );
  },
  th({ children, ...props }) {
    return (
      <th className="border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-accent-soft,27_40%_94%))]/50 px-3 py-2 text-left font-medium" {...props}>
        {children}
      </th>
    );
  },
  td({ children, ...props }) {
    return (
      <td className="border border-[hsl(var(--chat-border,30_15%_90%))] px-3 py-2 align-top" {...props}>
        {children}
      </td>
    );
  },
  pre({ children, ...props }) {
    return (
      <pre className="my-3 max-w-full overflow-x-auto rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-bg,30_25%_98%))] p-3 text-xs" {...props}>
        {children}
      </pre>
    );
  },
  code({ children, className, ...props }) {
    const language = /language-(\w+)/.exec(className || '')?.[1]?.toLowerCase();
    if (language === 'mermaid') {
      return <MermaidArtifact content={String(children)} />;
    }

    const isInline = !className;
    if (isInline) {
      return (
        <code className="break-words rounded-md bg-[hsl(var(--chat-accent-soft,27_40%_94%))] px-1.5 py-0.5" {...props}>
          {children}
        </code>
      );
    }

    return (
      <code className="whitespace-pre" {...props}>
        {children}
      </code>
    );
  },
  img({ ...props }) {
    return <img className="h-auto max-w-full rounded-lg" {...props} alt={props.alt || 'Artifact image'} />;
  },
};

function MermaidArtifact({ content }: { content: string }) {
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    let cancelled = false;

    const render = async () => {
      if (!ref.current) return;
      mermaid.initialize({ startOnLoad: false, securityLevel: 'strict', theme: 'default' });
      const id = `mermaid-${Date.now()}`;
      try {
        const { svg } = await mermaid.render(id, content);
        if (!cancelled && ref.current) {
          ref.current.innerHTML = svg;
        }
      } catch (error) {
        if (!cancelled && ref.current) {
          ref.current.innerHTML = `<pre class="text-xs text-red-600">${String(error)}</pre>`;
        }
      }
    };

    render();
    return () => {
      cancelled = true;
    };
  }, [content]);

  return <div ref={ref} className="h-full w-full overflow-x-auto rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-white p-4" />;
}

export function ArtifactPane({ artifact, onClose, onExpand, onPublish }: ArtifactPaneProps) {
  const revisions = useMemo<ArtifactVersionSnapshot[]>(() => {
    const fromHistory = Array.isArray(artifact.history) ? artifact.history : [];
    const current: ArtifactVersionSnapshot = {
      version: artifact.version,
      title: artifact.title,
      type: artifact.type,
      content: artifact.content,
      updatedAt: artifact.updatedAt,
    };

    const deduped = new Map<number, ArtifactVersionSnapshot>();
    for (const revision of [...fromHistory, current]) {
      deduped.set(revision.version, revision);
    }
    return Array.from(deduped.values()).sort((a, b) => a.version - b.version);
  }, [artifact.content, artifact.history, artifact.title, artifact.type, artifact.updatedAt, artifact.version]);

  const [selectedVersion, setSelectedVersion] = useState<number>(artifact.version);
  const [showSource, setShowSource] = useState<boolean>(false);
  const [copyMenuOpen, setCopyMenuOpen] = useState<boolean>(false);
  const [downloadMenuOpen, setDownloadMenuOpen] = useState<boolean>(false);
  const [copyStatus, setCopyStatus] = useState<'idle' | 'done' | 'error'>('idle');
  const [downloadStatus, setDownloadStatus] = useState<'idle' | 'done' | 'error'>('idle');
  const [publishStatus, setPublishStatus] = useState<'idle' | 'working' | 'done' | 'error'>('idle');
  const copyMenuRef = useRef<HTMLDivElement | null>(null);
  const downloadMenuRef = useRef<HTMLDivElement | null>(null);
  const copyResetTimer = useRef<number | null>(null);
  const downloadResetTimer = useRef<number | null>(null);
  const publishResetTimer = useRef<number | null>(null);

  useEffect(() => {
    setSelectedVersion(artifact.version);
    setShowSource(false);
    setCopyMenuOpen(false);
    setDownloadMenuOpen(false);
    setCopyStatus('idle');
    setDownloadStatus('idle');
    setPublishStatus('idle');
  }, [artifact.id, artifact.version]);

  useEffect(() => {
    const onDocumentClick = (event: MouseEvent) => {
      const target = event.target as Node | null;
      if (!target) return;
      if (copyMenuOpen && copyMenuRef.current && !copyMenuRef.current.contains(target)) {
        setCopyMenuOpen(false);
      }
      if (downloadMenuOpen && downloadMenuRef.current && !downloadMenuRef.current.contains(target)) {
        setDownloadMenuOpen(false);
      }
    };

    document.addEventListener('mousedown', onDocumentClick);
    return () => {
      document.removeEventListener('mousedown', onDocumentClick);
    };
  }, [copyMenuOpen, downloadMenuOpen]);

  useEffect(
    () => () => {
      if (copyResetTimer.current) window.clearTimeout(copyResetTimer.current);
      if (downloadResetTimer.current) window.clearTimeout(downloadResetTimer.current);
      if (publishResetTimer.current) window.clearTimeout(publishResetTimer.current);
    },
    []
  );

  const selectedRevision =
    revisions.find((revision) => revision.version === selectedVersion) || revisions[revisions.length - 1];

  const displayedArtifact: ArtifactRecord = {
    ...artifact,
    version: selectedRevision?.version ?? artifact.version,
    title: selectedRevision?.title ?? artifact.title,
    type: selectedRevision?.type ?? artifact.type,
    content: selectedRevision?.content ?? artifact.content,
    updatedAt: selectedRevision?.updatedAt ?? artifact.updatedAt,
  };
  const usesIframeScroll =
    !showSource &&
    displayedArtifact.status !== 'streaming' &&
    displayedArtifact.type === 'text/html' &&
    !looksLikeMarkdownInHtml(displayedArtifact.content || '');

  const revisionOptions = [...revisions].sort((a, b) => b.version - a.version);
  const copyButtonLabel = copyStatus === 'done' ? 'Copied' : copyStatus === 'error' ? 'Copy failed' : 'Copy';
  const downloadButtonLabel =
    downloadStatus === 'done' ? 'Downloaded' : downloadStatus === 'error' ? 'Download failed' : 'Download';
  const publishButtonLabel =
    publishStatus === 'working'
      ? 'Publishing...'
      : publishStatus === 'done'
        ? 'Published'
        : publishStatus === 'error'
          ? 'Publish failed'
          : 'Publish';

  const scheduleReset = (kind: 'copy' | 'download' | 'publish') => {
    if (kind === 'copy') {
      if (copyResetTimer.current) window.clearTimeout(copyResetTimer.current);
      copyResetTimer.current = window.setTimeout(() => setCopyStatus('idle'), 1500);
      return;
    }
    if (kind === 'download') {
      if (downloadResetTimer.current) window.clearTimeout(downloadResetTimer.current);
      downloadResetTimer.current = window.setTimeout(() => setDownloadStatus('idle'), 1500);
      return;
    }
    if (publishResetTimer.current) window.clearTimeout(publishResetTimer.current);
    publishResetTimer.current = window.setTimeout(() => setPublishStatus('idle'), 1800);
  };

  const handleCopySource = async () => {
    try {
      await navigator.clipboard.writeText(displayedArtifact.content || '');
      setCopyStatus('done');
      setCopyMenuOpen(false);
    } catch {
      setCopyStatus('error');
    } finally {
      scheduleReset('copy');
    }
  };

  const handleCopyRendered = async () => {
    try {
      await navigator.clipboard.writeText(renderArtifactTextForClipboard(displayedArtifact));
      setCopyStatus('done');
      setCopyMenuOpen(false);
    } catch {
      setCopyStatus('error');
    } finally {
      scheduleReset('copy');
    }
  };

  const handleDownload = () => {
    try {
      const extension = artifactFileExtension(displayedArtifact.type);
      const filename = `${slugifyArtifactTitle(displayedArtifact.title)}-v${displayedArtifact.version}.${extension}`;
      const mimeType = artifactMimeType(displayedArtifact.type);
      const blob = new Blob([displayedArtifact.content || ''], { type: mimeType });
      const objectUrl = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = objectUrl;
      anchor.download = filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(objectUrl);
      setDownloadStatus('done');
      setDownloadMenuOpen(false);
    } catch {
      setDownloadStatus('error');
    } finally {
      scheduleReset('download');
    }
  };

  const handlePublish = async () => {
    if (!onPublish) return;
    try {
      setPublishStatus('working');
      await onPublish(displayedArtifact);
      setPublishStatus('done');
    } catch {
      setPublishStatus('error');
    } finally {
      scheduleReset('publish');
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden bg-[hsl(var(--chat-surface,0_0%_100%))]">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-4 py-3">
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-semibold tracking-tight text-foreground">{displayedArtifact.title}</p>
          <p className="truncate text-[11px] font-medium text-[hsl(var(--chat-muted,30_10%_55%))]/60">
            {getHumanReadableType(displayedArtifact.type)} · Version {displayedArtifact.version}
            {artifact.status === 'streaming' ? ' · Streaming' : ''}
          </p>
        </div>
        <div className="ml-3 flex items-center gap-1">
          {revisionOptions.length > 1 ? (
            <select
              className="h-8 rounded-lg border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-2 text-xs font-medium text-foreground"
              value={displayedArtifact.version}
              onChange={(event) => setSelectedVersion(Number(event.target.value))}
              aria-label="Artifact version"
            >
              {revisionOptions.map((revision) => (
                <option key={revision.version} value={revision.version}>
                  Version {revision.version}
                </option>
              ))}
            </select>
          ) : null}
          <div ref={copyMenuRef} className="relative">
            <button
              type="button"
              onClick={() => {
                setCopyMenuOpen((prev) => !prev);
                setDownloadMenuOpen(false);
              }}
              className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-2.5 text-xs font-medium text-foreground hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]"
              title="Copy artifact content"
              aria-label="Copy artifact content"
            >
              {copyStatus === 'done' ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
              {copyButtonLabel}
              <ChevronDown className="h-3.5 w-3.5" />
            </button>
            {copyMenuOpen ? (
              <div className="absolute right-0 z-20 mt-1 min-w-[170px] rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] p-1 shadow-[var(--chat-shadow-md)]">
                <button
                  type="button"
                  onClick={handleCopySource}
                  className="flex w-full items-center rounded-lg px-2 py-1.5 text-left text-xs font-medium text-foreground hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]"
                >
                  Copy source
                </button>
                <button
                  type="button"
                  onClick={handleCopyRendered}
                  className="flex w-full items-center rounded-lg px-2 py-1.5 text-left text-xs font-medium text-foreground hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]"
                >
                  Copy rendered text
                </button>
              </div>
            ) : null}
          </div>
          <div ref={downloadMenuRef} className="relative">
            <button
              type="button"
              onClick={() => {
                setDownloadMenuOpen((prev) => !prev);
                setCopyMenuOpen(false);
              }}
              className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-2.5 text-xs font-medium text-foreground hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]"
              title="Download artifact"
              aria-label="Download artifact"
            >
              <Download className="h-3.5 w-3.5" />
              {downloadButtonLabel}
              <ChevronDown className="h-3.5 w-3.5" />
            </button>
            {downloadMenuOpen ? (
              <div className="absolute right-0 z-20 mt-1 min-w-[170px] rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] p-1 shadow-[var(--chat-shadow-md)]">
                <button
                  type="button"
                  onClick={handleDownload}
                  className="flex w-full items-center rounded-lg px-2 py-1.5 text-left text-xs font-medium text-foreground hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]"
                >
                  Download as .{artifactFileExtension(displayedArtifact.type)}
                </button>
              </div>
            ) : null}
          </div>
          <button
            type="button"
            onClick={handlePublish}
            disabled={!onPublish || publishStatus === 'working'}
            className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-2.5 text-xs font-medium text-foreground hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] disabled:cursor-not-allowed disabled:opacity-60"
            title={onPublish ? 'Publish artifact to project context' : 'Publish is not configured for this workspace yet'}
            aria-label="Publish artifact"
          >
            <Upload className="h-3.5 w-3.5" />
            {publishButtonLabel}
          </button>
          <button
            type="button"
            onClick={() => setShowSource((prev) => !prev)}
            className={`inline-flex h-8 items-center rounded-lg border px-2.5 transition-colors ${
              showSource
                ? 'border-[hsl(var(--chat-accent,27_55%_63%))]/40 bg-[hsl(var(--chat-accent-soft,27_40%_94%))] text-[hsl(var(--chat-accent,27_55%_63%))]'
                : 'border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] text-[hsl(var(--chat-muted,30_10%_55%))] hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] hover:text-foreground'
            }`}
            title={showSource ? 'Show rendered artifact' : 'Show source code'}
            aria-pressed={showSource}
            aria-label={showSource ? 'Show rendered artifact' : 'Show source code'}
          >
            <span className="font-mono text-xs font-semibold">&lt;&gt;</span>
          </button>
          <button
            type="button"
            onClick={onExpand}
            className="rounded-lg p-2 text-[hsl(var(--chat-muted,30_10%_55%))] hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] hover:text-foreground transition-colors"
            title="Expand"
          >
            <Expand className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-2 text-[hsl(var(--chat-muted,30_10%_55%))] hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] hover:text-foreground transition-colors"
            title="Close artifact"
          >
            <PanelRightClose className="h-4 w-4" />
          </button>
        </div>
      </div>

      {/* Content */}
      <div
        className={
          usesIframeScroll
            ? "min-h-0 flex-1 overflow-x-hidden overflow-y-hidden bg-[hsl(var(--chat-bg,30_25%_98%))]"
            : "min-h-0 flex-1 overflow-y-auto overflow-x-hidden bg-[hsl(var(--chat-bg,30_25%_98%))]"
        }
      >
        <ArtifactContent artifact={displayedArtifact} showSource={showSource} />
      </div>
    </div>
  );
}

interface ArtifactFullscreenProps {
  artifact: ArtifactRecord;
  onExit: () => void;
  onClose: () => void;
  onPublish?: (artifact: ArtifactRecord) => void | Promise<void>;
}

export function ArtifactFullscreen({ artifact, onExit, onClose, onPublish }: ArtifactFullscreenProps) {
  return (
    <div className="fixed inset-0 z-50 bg-[hsl(var(--chat-bg,30_25%_98%))]">
      <div className="flex h-full flex-col">
        <div className="flex items-center justify-between border-b border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-5 py-3 shadow-[var(--chat-shadow-sm)]">
          <div>
            <p className="text-sm font-semibold tracking-tight text-foreground">{artifact.title}</p>
            <p className="text-[11px] font-medium text-[hsl(var(--chat-muted,30_10%_55%))]/60">
              {getHumanReadableType(artifact.type)} · Version {artifact.version}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onExit}
              className="inline-flex items-center gap-1.5 rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] px-3 py-1.5 text-xs font-medium text-foreground hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] transition-colors"
            >
              <Minimize2 className="h-3.5 w-3.5" />
              Exit fullscreen
            </button>
            <button
              type="button"
              onClick={onClose}
              className="inline-flex items-center gap-1.5 rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] px-3 py-1.5 text-xs font-medium text-foreground hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] transition-colors"
            >
              <PanelRightClose className="h-3.5 w-3.5" />
              Back to chat
            </button>
          </div>
        </div>
        <div className="min-h-0 flex-1">
          <ArtifactPane artifact={artifact} onClose={onClose} onExpand={onExit} onPublish={onPublish} />
        </div>
      </div>
    </div>
  );
}
