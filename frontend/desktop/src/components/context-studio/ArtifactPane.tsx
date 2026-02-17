import { useEffect, useMemo, useRef } from 'react';
import DOMPurify from 'dompurify';
import ReactMarkdown from 'react-markdown';
import type { Components } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import mermaid from 'mermaid';
import { Expand, Minimize2, PanelRightClose } from 'lucide-react';
import type { ArtifactRecord } from '@/lib/types/artifacts';
import { ReactArtifactSandbox } from './ReactArtifactSandbox';

interface ArtifactPaneProps {
  artifact: ArtifactRecord;
  onClose: () => void;
  onExpand: () => void;
}

function HtmlArtifactFrame({ content, title }: { content: string; title: string }) {
  const ref = useRef<HTMLIFrameElement>(null);

  const handleLoad = () => {
    const frame = ref.current;
    if (!frame?.contentDocument?.body) return;
    const height = frame.contentDocument.documentElement.scrollHeight;
    frame.style.height = `${Math.max(height, 200)}px`;
  };

  return (
    <iframe
      ref={ref}
      srcDoc={content}
      sandbox="allow-same-origin allow-popups"
      className="w-full rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))]"
      style={{ minHeight: 200, display: 'block' }}
      onLoad={handleLoad}
      title={title}
    />
  );
}

export function ArtifactContent({ artifact }: { artifact: ArtifactRecord }) {
  const sanitizedSvg = useMemo(
    () => DOMPurify.sanitize(artifact.content, { USE_PROFILES: { svg: true, svgFilters: true } }),
    [artifact.content]
  );

  return (
    <div className="min-h-0 min-w-0 flex-1 overflow-auto bg-[hsl(var(--chat-bg,30_25%_98%))] p-4">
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
          className="min-w-0 overflow-auto rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-white p-4 [&_svg]:h-auto [&_svg]:max-w-full"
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
        <pre className="overflow-auto rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-bg,30_25%_98%))] p-4 text-xs text-foreground">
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

  return <div ref={ref} className="h-full w-full overflow-auto rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-white p-4" />;
}

export function ArtifactPane({ artifact, onClose, onExpand }: ArtifactPaneProps) {
  return (
    <div className="flex h-full min-h-0 flex-col bg-[hsl(var(--chat-surface,0_0%_100%))]">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-4 py-3">
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-semibold tracking-tight text-foreground">{artifact.title}</p>
          <p className="truncate text-[11px] font-medium text-[hsl(var(--chat-muted,30_10%_55%))]/60">
            {getHumanReadableType(artifact.type)} · Version {artifact.version}
          </p>
        </div>
        <div className="flex items-center gap-1 ml-3">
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
      <ArtifactContent artifact={artifact} />
    </div>
  );
}

interface ArtifactFullscreenProps {
  artifact: ArtifactRecord;
  onExit: () => void;
  onClose: () => void;
}

export function ArtifactFullscreen({ artifact, onExit, onClose }: ArtifactFullscreenProps) {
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
          <ArtifactPane artifact={artifact} onClose={onClose} onExpand={onExit} />
        </div>
      </div>
    </div>
  );
}
