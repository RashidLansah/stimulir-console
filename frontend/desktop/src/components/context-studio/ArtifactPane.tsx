import { useEffect, useMemo, useRef } from 'react';
import DOMPurify from 'dompurify';
import ReactMarkdown from 'react-markdown';
import type { Components } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import mermaid from 'mermaid';
import { Expand, Minimize2, X } from 'lucide-react';
import type { ArtifactRecord } from '@/lib/types/artifacts';
import { ReactArtifactSandbox } from './ReactArtifactSandbox';

interface ArtifactPaneProps {
  artifact: ArtifactRecord;
  onClose: () => void;
  onExpand: () => void;
}

const markdownComponents: Components = {
  table({ children, ...props }) {
    return (
      <div className="my-3 w-full overflow-x-auto">
        <table className="min-w-[560px] border-collapse border border-border text-sm" {...props}>
          {children}
        </table>
      </div>
    );
  },
  th({ children, ...props }) {
    return (
      <th className="border border-border bg-secondary px-3 py-2 text-left font-medium" {...props}>
        {children}
      </th>
    );
  },
  td({ children, ...props }) {
    return (
      <td className="border border-border px-3 py-2 align-top" {...props}>
        {children}
      </td>
    );
  },
  pre({ children, ...props }) {
    return (
      <pre className="my-3 max-w-full overflow-x-auto rounded-lg border border-border bg-secondary/30 p-3 text-xs" {...props}>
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
        <code className="break-words rounded bg-secondary px-1 py-0.5" {...props}>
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
    return <img className="h-auto max-w-full" {...props} alt={props.alt || 'Artifact image'} />;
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
          ref.current.innerHTML = `<pre class=\"text-xs text-red-600\">${String(error)}</pre>`;
        }
      }
    };

    render();
    return () => {
      cancelled = true;
    };
  }, [content]);

  return <div ref={ref} className="h-full w-full overflow-auto rounded-lg border border-border bg-white p-3" />;
}

export function ArtifactPane({ artifact, onClose, onExpand }: ArtifactPaneProps) {
  const sanitizedHtml = useMemo(
    () => DOMPurify.sanitize(artifact.content, { USE_PROFILES: { html: true } }),
    [artifact.content]
  );
  const sanitizedSvg = useMemo(
    () => DOMPurify.sanitize(artifact.content, { USE_PROFILES: { svg: true, svgFilters: true } }),
    [artifact.content]
  );

  return (
    <div className="flex h-full min-h-0 flex-col bg-card">
      <div className="flex items-center justify-between border-b border-border px-3 py-2">
        <div className="min-w-0">
          <p className="truncate text-sm font-semibold text-foreground">{artifact.title}</p>
          <p className="text-xs text-muted-foreground">
            {artifact.type} · v{artifact.version}
          </p>
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={onExpand}
            className="rounded-md p-1.5 text-muted-foreground hover:bg-secondary hover:text-foreground"
            title="Expand artifact"
          >
            <Expand className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={onClose}
            className="rounded-md p-1.5 text-muted-foreground hover:bg-secondary hover:text-foreground"
            title="Close artifact"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      </div>

      <div className="min-h-0 min-w-0 flex-1 overflow-auto p-3">
        {artifact.type === 'text/markdown' && (
          <div className="prose prose-sm max-w-none min-w-0 break-words">
            <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>
              {artifact.content}
            </ReactMarkdown>
          </div>
        )}

        {artifact.type === 'text/html' && (
          <div
            className="min-w-0 break-words overflow-x-auto rounded-lg border border-border bg-white p-4 text-[15px] leading-6 text-foreground [&_img]:h-auto [&_img]:max-w-full [&_pre]:max-w-full [&_pre]:overflow-x-auto [&_table]:w-full [&_table]:border-collapse [&_th]:whitespace-nowrap"
            dangerouslySetInnerHTML={{ __html: sanitizedHtml }}
          />
        )}

        {artifact.type === 'image/svg+xml' && (
          <div
            className="min-w-0 overflow-auto rounded-lg border border-border bg-white p-4 [&_svg]:h-auto [&_svg]:max-w-full"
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
          <pre className="overflow-auto rounded-lg border border-border bg-secondary/30 p-3 text-xs text-foreground">
            {artifact.content}
          </pre>
        )}
      </div>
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
    <div className="fixed inset-0 z-50 bg-background">
      <div className="flex h-full flex-col">
        <div className="flex items-center justify-between border-b border-border px-4 py-3">
          <div>
            <p className="text-sm font-semibold text-foreground">{artifact.title}</p>
            <p className="text-xs text-muted-foreground">
              {artifact.type} · v{artifact.version}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onExit}
              className="inline-flex items-center gap-1 rounded-md border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-secondary"
            >
              <Minimize2 className="h-3.5 w-3.5" />
              Exit fullscreen
            </button>
            <button
              type="button"
              onClick={onClose}
              className="inline-flex items-center gap-1 rounded-md border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-secondary"
            >
              <X className="h-3.5 w-3.5" />
              Close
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
