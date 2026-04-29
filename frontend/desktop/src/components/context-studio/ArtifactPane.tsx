import { useEffect, useMemo, useRef, useState, type RefObject } from 'react';
import DOMPurify from 'dompurify';
import ReactMarkdown from 'react-markdown';
import type { Components } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { marked } from 'marked';
import { Check, ChevronDown, Copy, Download, Expand, Minimize2, PanelRightClose, Upload } from 'lucide-react';
import type { ArtifactRecord, ArtifactVersionSnapshot } from '@/lib/types/artifacts';
import { normalizeArtifactContentForType, normalizeMarkdownForDisplay } from '@/lib/artifacts/parser';
import { ReactArtifactSandbox } from './ReactArtifactSandbox';
import { FinanceArtifactPanel } from './finance-artifacts/FinanceArtifactPanel';
import { GridArtifactPanel } from './grid-artifacts/GridArtifactPanel';
import { parseFinanceArtifactContent } from '@/lib/types/finance-artifacts';
import { WORKBOOK_ARTIFACT_MIME } from '@/lib/types/workbook-artifacts';
import { InlineArtifactWidget, isInlineWidgetArtifact } from '@/components/agent-chat/InlineArtifactWidget';
import { PreviewIndicator } from '@/components/ui/preview-indicator';

async function writeTextToClipboard(text: string): Promise<void> {
  if (typeof window !== 'undefined' && (window as any).electron?.writeClipboardText) {
    await (window as any).electron.writeClipboardText(text);
    return;
  }
  if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }
  throw new Error('Clipboard is unavailable');
}

type MermaidModule = typeof import('mermaid')['default'];

let mermaidModulePromise: Promise<MermaidModule> | null = null;

function loadMermaidModule(): Promise<MermaidModule> {
  if (!mermaidModulePromise) {
    mermaidModulePromise = import('mermaid').then((module) => module.default);
  }
  return mermaidModulePromise;
}

type ArtifactActionControl =
  | boolean
  | {
      visible?: boolean;
      enabled?: boolean;
      preview?: boolean;
      disabledReason?: string;
    };

export interface ArtifactDownloadActions {
  docx?: ArtifactActionControl;
  pdf?: ArtifactActionControl;
}

export interface ArtifactPublishAction {
  id: string;
  label: string;
  description?: string;
  visible?: boolean;
  enabled?: boolean;
  preview?: boolean;
  disabledReason?: string;
  supportsArtifact?: (artifact: ArtifactRecord) => boolean;
}

interface ArtifactPaneProps {
  artifact: ArtifactRecord;
  onClose: () => void;
  onExpand: () => void;
  downloadActions?: ArtifactDownloadActions;
  onRepairArtifact?: (artifact: ArtifactRecord) => void | Promise<void>;
  onSaveArtifact?: (artifact: ArtifactRecord, content: string) => void | Promise<void>;
  onPublish?: (artifact: ArtifactRecord) => void | Promise<void>;
  publishActions?: ArtifactPublishAction[];
  onPublishAction?: (
    artifact: ArtifactRecord,
    actionId: string,
    renderSnapshot?: ArtifactRenderSnapshot
  ) => void | boolean | Promise<void | boolean>;
}

export interface ArtifactRenderSnapshot {
  html: string;
  text: string;
}

interface NormalizedArtifactActionControl {
  visible: boolean;
  enabled: boolean;
  preview: boolean;
  disabledReason: string | null;
}

function normalizeArtifactActionControl(
  input: ArtifactActionControl | undefined,
  fallback: { visible?: boolean; enabled?: boolean } = { visible: true, enabled: true }
): NormalizedArtifactActionControl {
  if (typeof input === 'boolean') {
    return {
      visible: input,
      enabled: input,
      preview: false,
      disabledReason: input ? null : null,
    };
  }

  const visible = input?.visible ?? input?.enabled ?? fallback.visible ?? true;
  const preview = Boolean(input?.preview);
  const enabled = Boolean(input?.enabled ?? fallback.enabled ?? visible) && visible;
  const disabledReason = enabled
    ? null
    : input?.disabledReason || null;

  return {
    visible,
    enabled,
    preview,
    disabledReason,
  };
}

function HtmlArtifactFrame({ content, title }: { content: string; title: string }) {
  const iframeRef = useRef<HTMLIFrameElement | null>(null);
  const [frameHeight, setFrameHeight] = useState(420);

  useEffect(() => {
    const iframe = iframeRef.current;
    if (!iframe) return;

    let resizeTimer: number | null = null;
    let resizeObserver: ResizeObserver | null = null;
    let animationFrame: number | null = null;

    const updateHeight = () => {
      try {
        const doc = iframe.contentDocument;
        if (!doc) return;
        const bodyHeight = doc.body ? doc.body.scrollHeight : 0;
        const rootHeight = doc.documentElement ? doc.documentElement.scrollHeight : 0;
        const nextHeight = Math.ceil(Math.max(420, bodyHeight, rootHeight)) + 2;
        setFrameHeight(nextHeight);
      } catch {
        setFrameHeight(420);
      }
    };

    const scheduleHeightUpdate = () => {
      if (animationFrame) {
        window.cancelAnimationFrame(animationFrame);
      }
      animationFrame = window.requestAnimationFrame(updateHeight);
    };

    const attachResizeObserver = () => {
      resizeObserver?.disconnect();
      resizeObserver = null;
      try {
        const doc = iframe.contentDocument;
        const targets: Element[] = [];
        if (doc?.documentElement) targets.push(doc.documentElement);
        if (doc?.body) targets.push(doc.body);
        if (!targets.length || typeof ResizeObserver === 'undefined') return;
        resizeObserver = new ResizeObserver(scheduleHeightUpdate);
        targets.forEach((target) => resizeObserver?.observe(target));
      } catch {
        // Cross-document access can fail for malformed artifacts; keep the fixed fallback height.
      }
    };

    const handleLoad = () => {
      attachResizeObserver();
      updateHeight();
      if (resizeTimer) {
        window.clearTimeout(resizeTimer);
      }
      resizeTimer = window.setTimeout(updateHeight, 120);
    };

    iframe.addEventListener('load', handleLoad);
    handleLoad();

    return () => {
      iframe.removeEventListener('load', handleLoad);
      resizeObserver?.disconnect();
      if (animationFrame) {
        window.cancelAnimationFrame(animationFrame);
      }
      if (resizeTimer) {
        window.clearTimeout(resizeTimer);
      }
    };
  }, [content]);

  return (
    <iframe
      ref={iframeRef}
      srcDoc={content}
      sandbox="allow-same-origin allow-popups"
      className="w-full rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))]"
      style={{ display: 'block', height: `${frameHeight}px`, overflow: 'hidden' }}
      scrolling="no"
      title={title}
    />
  );
}

function artifactSupportsSourceEditing(type: string): boolean {
  return (
    type === 'text/markdown' ||
    type === 'text/html' ||
    type === 'application/vnd.stimulir.widget+html' ||
    type === 'application/vnd.stimulir.widget+svg' ||
    type === 'application/vnd.stimulir.finance+json' ||
    type === 'application/vnd.stimulir.growth+json' ||
    type === 'application/vnd.stimulir.engineering+json'
  );
}

function artifactSupportsOfficeExport(type: string): boolean {
  return type === 'text/markdown' || type === 'text/html';
}

function validateEditableArtifactDraft(type: string, content: string): { valid: boolean; message: string | null } {
  if (type === 'application/vnd.stimulir.finance+json') {
    return parseFinanceArtifactContent(String(content || '').trim())
      ? { valid: true, message: null }
      : { valid: false, message: 'Fix the finance JSON shape before auto-save can continue.' };
  }

  if (type === 'application/vnd.stimulir.growth+json' || type === 'application/vnd.stimulir.engineering+json') {
    try {
      JSON.parse(String(content || '').trim());
      return { valid: true, message: null };
    } catch {
      return { valid: false, message: 'Fix the structured artifact JSON before auto-save can continue.' };
    }
  }

  return { valid: true, message: null };
}

export function ArtifactContent({
  artifact,
  showSource = false,
  onRepairArtifact,
  onSaveArtifact,
  exportContentRef,
}: {
  artifact: ArtifactRecord;
  showSource?: boolean;
  onRepairArtifact?: (artifact: ArtifactRecord) => void | Promise<void>;
  onSaveArtifact?: (artifact: ArtifactRecord, content: string) => void | Promise<void>;
  exportContentRef?: RefObject<HTMLDivElement | null>;
}) {
  const saveTimerRef = useRef<number | null>(null);
  const [draftContent, setDraftContent] = useState(artifact.content || '');
  const [saveState, setSaveState] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle');
  const [saveError, setSaveError] = useState<string | null>(null);
  const [lastSavedDraftContent, setLastSavedDraftContent] = useState<string | null>(null);
  const [isEditingSource, setIsEditingSource] = useState(false);
  const supportsSourceEditing = !showSource && Boolean(onSaveArtifact && artifactSupportsSourceEditing(artifact.type));
  const previewArtifact = supportsSourceEditing ? { ...artifact, content: draftContent } : artifact;
  const draftValidation = useMemo(
    () => validateEditableArtifactDraft(artifact.type, draftContent),
    [artifact.type, draftContent]
  );
  const previewValidationErrorHidden =
    supportsSourceEditing &&
    !isEditingSource &&
    saveState === 'error' &&
    saveError === draftValidation.message;
  const effectiveSaveState = previewValidationErrorHidden ? 'idle' : saveState;
  const effectiveSaveError = previewValidationErrorHidden ? null : saveError;
  const normalizedMarkdownContent = useMemo(
    () => normalizeMarkdownForDisplay(normalizeArtifactContentForType('text/markdown', previewArtifact.content || '')),
    [previewArtifact.content]
  );
  const rendersHtmlIframe =
    !showSource &&
    previewArtifact.status !== 'streaming' &&
    (previewArtifact.type === 'text/html' || previewArtifact.type === 'application/vnd.stimulir.widget+html') &&
    !looksLikeMarkdownInHtml(previewArtifact.content);
  const rendersFinanceArtifact = !showSource && previewArtifact.type === 'application/vnd.stimulir.finance+json';
  const rendersStructuredJsonArtifact =
    !showSource &&
    (previewArtifact.type === 'application/vnd.stimulir.growth+json' ||
      previewArtifact.type === 'application/vnd.stimulir.engineering+json');
  const rendersGridArtifact = !showSource && previewArtifact.type === 'application/vnd.stimulir.grid+json';
  const rendersWorkbookArtifact = !showSource && previewArtifact.type === WORKBOOK_ARTIFACT_MIME;
  const sanitizedSvg = useMemo(
    () => DOMPurify.sanitize(previewArtifact.content, { USE_PROFILES: { svg: true, svgFilters: true } }),
    [previewArtifact.content]
  );

  useEffect(() => {
    setDraftContent(artifact.content || '');
    setSaveState('idle');
    setSaveError(null);
    setLastSavedDraftContent(null);
    setIsEditingSource(false);
  }, [artifact.id, artifact.version, artifact.content]);

  useEffect(
    () => () => {
      if (saveTimerRef.current) {
        window.clearTimeout(saveTimerRef.current);
      }
    },
    []
  );

  useEffect(() => {
    if (!supportsSourceEditing || !onSaveArtifact) return;

    if (draftContent === artifact.content || draftContent === lastSavedDraftContent) {
      if (saveState === 'saved') {
        const resetTimer = window.setTimeout(() => setSaveState('idle'), 1200);
        return () => window.clearTimeout(resetTimer);
      }
      return;
    }

    if (!draftValidation.valid) {
      if (isEditingSource) {
        setSaveState('error');
        setSaveError(draftValidation.message);
      }
      return;
    }

    if (saveTimerRef.current) {
      window.clearTimeout(saveTimerRef.current);
    }

    saveTimerRef.current = window.setTimeout(() => {
      const nextContent = draftContent;
      setSaveState('saving');
      setSaveError(null);

      void Promise.resolve(onSaveArtifact(artifact, nextContent))
        .then(() => {
          setLastSavedDraftContent(nextContent);
          setSaveState('saved');
        })
        .catch((error: unknown) => {
          setSaveState('error');
          setSaveError(String((error as { message?: string } | null)?.message || 'Failed to auto-save artifact.'));
        });
    }, 700);

    return () => {
      if (saveTimerRef.current) {
        window.clearTimeout(saveTimerRef.current);
      }
    };
  }, [artifact, draftContent, draftValidation, isEditingSource, lastSavedDraftContent, onSaveArtifact, saveState, supportsSourceEditing]);

  useEffect(() => {
    if (!supportsSourceEditing) return;
    if (!isEditingSource && draftValidation.valid && saveState === 'error' && saveError === draftValidation.message) {
      setSaveState('idle');
      setSaveError(null);
    }
  }, [draftValidation, isEditingSource, saveError, saveState, supportsSourceEditing]);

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
          ? "min-h-full h-full min-w-0 bg-[hsl(var(--chat-bg,30_25%_98%))] p-3"
          : "min-h-full min-w-0 bg-[hsl(var(--chat-bg,30_25%_98%))] p-4"
      }
    >
      {supportsSourceEditing && (
        <div className="mb-4 rounded-2xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-4 py-3 shadow-[var(--chat-shadow-sm)]">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-[hsl(var(--chat-muted,30_10%_55%))]">
                Editable artifact
              </p>
              <p className="mt-1 text-sm text-foreground">
                {isEditingSource ? 'Edit mode is active inside this artifact.' : 'Preview mode. Switch to edit source in place.'}
              </p>
            </div>
            <div className="flex items-center gap-3">
              <p
                className={
                  effectiveSaveState === 'error'
                    ? 'text-xs text-red-600'
                    : 'text-xs text-[hsl(var(--chat-muted,30_10%_55%))]'
                }
              >
                {effectiveSaveState === 'saving'
                  ? 'Auto-saving changes...'
                  : effectiveSaveState === 'saved'
                  ? 'Changes auto-saved.'
                  : effectiveSaveState === 'error'
                  ? effectiveSaveError || 'Failed to auto-save artifact.'
                  : 'Ready to edit.'}
              </p>
              <button
                type="button"
                onClick={() => setIsEditingSource((previous) => !previous)}
                className="rounded-lg border border-[hsl(var(--chat-border,30_15%_90%))] bg-white px-3 py-2 text-xs font-medium text-foreground transition hover:bg-[hsl(var(--chat-bg,30_25%_98%))]"
              >
                {isEditingSource ? 'Show preview' : 'Edit source'}
              </button>
            </div>
          </div>
        </div>
      )}

      {supportsSourceEditing && isEditingSource ? (
        <div className="rounded-2xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] p-4 shadow-[var(--chat-shadow-sm)]">
          <label className="block space-y-2">
            <span className="text-[11px] font-semibold uppercase tracking-[0.16em] text-[hsl(var(--chat-muted,30_10%_55%))]">
              Edit artifact source
            </span>
            <textarea
              aria-label="Edit artifact source"
              value={draftContent}
              onChange={(event) => setDraftContent(event.target.value)}
              spellCheck={artifact.type === 'text/markdown'}
              className="min-h-[36rem] w-full resize-y rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-bg,30_25%_98%))] px-3 py-3 font-mono text-sm text-foreground outline-none focus:border-[hsl(var(--chat-accent,28_41%_63%))]"
            />
          </label>
          {!draftValidation.valid && (
            <p className="mt-2 text-xs text-red-600">{draftValidation.message}</p>
          )}
        </div>
      ) : (
        <div ref={exportContentRef} data-artifact-export-body className="min-w-0">
          {previewArtifact.type === 'text/markdown' && (
            <div className="prose prose-sm max-w-none min-w-0 break-words chat-prose">
              <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>
                {normalizedMarkdownContent}
              </ReactMarkdown>
            </div>
          )}

          {previewArtifact.type === 'text/html' && (
            looksLikeMarkdownInHtml(previewArtifact.content) ? (
              <div className="prose prose-sm max-w-none min-w-0 break-words chat-prose">
                <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>
                  {normalizedMarkdownContent}
                </ReactMarkdown>
              </div>
            ) : (
              <HtmlArtifactFrame content={previewArtifact.content} title={previewArtifact.title} />
            )
          )}

          {(previewArtifact.type === 'application/vnd.stimulir.widget+html' || previewArtifact.type === 'application/vnd.stimulir.widget+svg') && (
            <InlineArtifactWidget
              artifact={{
                id: previewArtifact.id,
                identifier: previewArtifact.id,
                title: previewArtifact.title,
                type: previewArtifact.type,
                content: previewArtifact.content,
              }}
            />
          )}

          {previewArtifact.type === 'image/svg+xml' && !isInlineWidgetArtifact({ type: previewArtifact.type, content: previewArtifact.content }) && (
            <div
              className="min-w-0 overflow-x-auto rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-white p-4 [&_svg]:h-auto [&_svg]:max-w-full"
              dangerouslySetInnerHTML={{ __html: sanitizedSvg }}
            />
          )}

          {previewArtifact.type === 'application/vnd.ant.mermaid' && <MermaidArtifact content={previewArtifact.content} />}

          {previewArtifact.type === 'application/vnd.ant.react' && (
            <div className="h-full min-h-0 min-w-0">
              <ReactArtifactSandbox code={previewArtifact.content} title={previewArtifact.title} />
            </div>
          )}

          {rendersFinanceArtifact && <FinanceArtifactPanel artifact={previewArtifact} />}

          {rendersStructuredJsonArtifact && (
            <div className="rounded-2xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] p-4 shadow-[var(--chat-shadow-sm)]">
              <div className="mb-3">
                <div className="text-sm font-semibold text-foreground">{previewArtifact.title}</div>
                <div className="mt-1 text-[11px] font-semibold uppercase tracking-[0.16em] text-[hsl(var(--chat-muted,30_10%_55%))]">
                  {previewArtifact.type === 'application/vnd.stimulir.growth+json' ? 'Growth widget' : 'Engineering widget'}
                </div>
              </div>
              <pre className="overflow-x-auto whitespace-pre-wrap break-words rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-bg,30_25%_98%))] p-4 text-xs text-foreground">
                {(() => {
                  try {
                    return JSON.stringify(JSON.parse(previewArtifact.content || '{}'), null, 2);
                  } catch {
                    return previewArtifact.content || '';
                  }
                })()}
              </pre>
            </div>
          )}

          {(rendersGridArtifact || rendersWorkbookArtifact) && (
            <GridArtifactPanel
              artifact={previewArtifact}
              artifactKind={rendersWorkbookArtifact ? 'workbook' : 'grid'}
              onRepairArtifact={onRepairArtifact}
              onSaveArtifact={onSaveArtifact}
            />
          )}

          {![
            'text/markdown',
            'text/html',
            'image/svg+xml',
            'application/vnd.ant.mermaid',
            'application/vnd.ant.react',
            'application/vnd.stimulir.finance+json',
            'application/vnd.stimulir.growth+json',
            'application/vnd.stimulir.engineering+json',
            'application/vnd.stimulir.grid+json',
            WORKBOOK_ARTIFACT_MIME,
          ].includes(
            previewArtifact.type
          ) && (
            <pre className="overflow-x-auto rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-bg,30_25%_98%))] p-4 text-xs text-foreground">
              {previewArtifact.content}
            </pre>
          )}
        </div>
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
    case 'application/vnd.stimulir.widget+html':
      return 'Interactive widget';
    case 'application/vnd.stimulir.widget+svg':
      return 'Interactive SVG';
    case 'application/vnd.ant.mermaid':
      return 'Diagram';
    case 'application/vnd.ant.react':
      return 'Interactive';
    case 'application/vnd.stimulir.finance+json':
      return 'Finance widget';
    case 'application/vnd.stimulir.growth+json':
      return 'Growth widget';
    case 'application/vnd.stimulir.engineering+json':
      return 'Engineering widget';
    case 'application/vnd.stimulir.grid+json':
      return 'Grid workbook';
    case WORKBOOK_ARTIFACT_MIME:
      return 'Spreadsheet workbook';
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
    case 'application/vnd.stimulir.widget+html':
      return 'html';
    case 'application/vnd.stimulir.widget+svg':
      return 'svg';
    case 'application/vnd.ant.mermaid':
      return 'mmd';
    case 'application/vnd.ant.react':
      return 'tsx';
    case 'application/vnd.stimulir.finance+json':
    case 'application/vnd.stimulir.growth+json':
    case 'application/vnd.stimulir.engineering+json':
      return 'json';
    case 'application/vnd.stimulir.grid+json':
    case WORKBOOK_ARTIFACT_MIME:
      return 'json';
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
    case 'application/vnd.stimulir.widget+html':
      return 'text/html;charset=utf-8';
    case 'application/vnd.stimulir.widget+svg':
      return 'image/svg+xml;charset=utf-8';
    case 'application/vnd.stimulir.finance+json':
    case 'application/vnd.stimulir.growth+json':
    case 'application/vnd.stimulir.engineering+json':
      return 'application/json;charset=utf-8';
    case 'application/vnd.stimulir.grid+json':
    case WORKBOOK_ARTIFACT_MIME:
      return 'application/json;charset=utf-8';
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

function parseGridForDownload(content: string): { headers: string[]; rows: unknown[][] } | null {
  try {
    const parsed = JSON.parse(content);
    const model = parsed?.model;
    if (!model) return null;
    const modelKind = model.kind === 'workbook' ? 'sheet' : model.kind;
    const cellValue = (value: unknown): unknown => {
      if (!value || typeof value !== 'object' || Array.isArray(value)) return value;
      const obj = value as Record<string, unknown>;
      if ('value' in obj) return obj.value;
      if ('v' in obj) return obj.v;
      return value;
    };
    if (modelKind === 'record' && Array.isArray(model.columns) && Array.isArray(model.rows)) {
      const cols = model.columns as Array<Record<string, string>>;
      const headers = cols.map((c: Record<string, string>) => c.header || c.label || c.headerName || c.key || c.field || '');
      const fields = cols.map((c: Record<string, string>) => c.key || c.field || c.id || '');
      const rows = (model.rows as Array<Record<string, unknown>>).map((row: Record<string, unknown>) => fields.map((f: string) => row[f] ?? ''));
      return { headers, rows };
    }
    if (modelKind === 'sheet') {
      const sheet = (model.sheets || model.tabs || [])[0];
      if (!sheet) return null;
      const cols = (sheet.columns || model.columns || []) as Array<Record<string, string>>;
      const headers = cols.map((c: Record<string, string>) => c.header || c.label || c.key || '');
      if (Array.isArray(sheet.values)) {
        return { headers, rows: sheet.values };
      }
      if (Array.isArray(sheet.rows)) {
        const fields = cols.map((c: Record<string, string>) => c.key || c.field || c.id || '');
        const rows = (sheet.rows as Array<Record<string, unknown>>).map((row: Record<string, unknown>) =>
          Array.isArray(row)
            ? row.map(cellValue)
            : fields.map((f: string) => {
                const cells = (row as Record<string, unknown>).cells;
                const cellMap = cells && typeof cells === 'object' && !Array.isArray(cells) ? cells as Record<string, unknown> : null;
                const cellArray = Array.isArray(cells) ? cells : null;
                const fieldIndex = fields.indexOf(f);
                return cellValue(cellMap?.[f] ?? cellArray?.[fieldIndex] ?? (row as Record<string, unknown>)[f] ?? '');
              })
        );
        return { headers, rows };
      }
    }
  } catch { /* ignore parse errors */ }
  return null;
}

function renderArtifactTextForClipboard(artifact: ArtifactRecord): string {
  if (artifact.type === 'text/markdown') {
    return normalizeArtifactContentForType('text/markdown', artifact.content || '');
  }

  if (artifact.type === 'application/vnd.stimulir.finance+json') {
    return (() => {
      try {
        return JSON.stringify(JSON.parse(artifact.content || '{}'), null, 2);
      } catch {
        return artifact.content || '';
      }
    })();
  }

  if (artifact.type === 'application/vnd.stimulir.growth+json' || artifact.type === 'application/vnd.stimulir.engineering+json') {
    return (() => {
      try {
        return JSON.stringify(JSON.parse(artifact.content || '{}'), null, 2);
      } catch {
        return artifact.content || '';
      }
    })();
  }

  if (artifact.type === 'application/vnd.stimulir.grid+json' || artifact.type === WORKBOOK_ARTIFACT_MIME) {
    return (() => {
      try {
        return JSON.stringify(JSON.parse(artifact.content || '{}'), null, 2);
      } catch {
        return artifact.content || '';
      }
    })();
  }

  if (artifact.type !== 'text/html' && artifact.type !== 'application/vnd.stimulir.widget+html') {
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

async function renderMarkdownToHtml(markdown: string): Promise<string> {
  const rendered = await marked.parse(markdown, { gfm: true, breaks: false });
  return typeof rendered === 'string' ? rendered : String(rendered || '');
}

function htmlToPlainText(content: string): string {
  const source = String(content || '').trim();
  if (!source) return '';

  try {
    const parser = new DOMParser();
    const doc = parser.parseFromString(source, 'text/html');
    const body = doc.body;
    if (!body) return '';

    body.querySelectorAll('br').forEach((node) => node.replaceWith('\n'));
    body
      .querySelectorAll('p,div,section,article,li,tr,h1,h2,h3,h4,h5,h6,pre,blockquote')
      .forEach((node) => {
        if (!node.textContent?.endsWith('\n')) {
          node.append('\n');
        }
      });

    return (body.textContent || '')
      .replace(/\u00A0/g, ' ')
      .replace(/\n{3,}/g, '\n\n')
      .trim();
  } catch {
    return '';
  }
}

async function buildArtifactRenderSnapshot(artifact: ArtifactRecord): Promise<ArtifactRenderSnapshot> {
  const normalizedType = String(artifact.type || '').trim().toLowerCase();
  const rawContent = String(artifact.content || '');
  const normalizedMarkdown = normalizeMarkdownForDisplay(
    normalizeArtifactContentForType('text/markdown', rawContent)
  );

  let renderedHtml = '';
  if (normalizedType === 'text/markdown') {
    renderedHtml = await renderMarkdownToHtml(normalizedMarkdown);
  } else if (normalizedType === 'text/html' || normalizedType === 'application/vnd.stimulir.widget+html') {
    renderedHtml = looksLikeMarkdownInHtml(rawContent)
      ? await renderMarkdownToHtml(normalizedMarkdown)
      : rawContent;
  } else if (normalizedType === 'application/vnd.stimulir.widget+svg' || normalizedType === 'image/svg+xml') {
    renderedHtml = rawContent;
  } else if (normalizedType === 'application/vnd.stimulir.finance+json') {
    const renderedText = renderArtifactTextForClipboard(artifact);
    renderedHtml = `<pre>${escapeHtml(renderedText)}</pre>`;
  } else if (
    normalizedType === 'application/vnd.stimulir.growth+json' ||
    normalizedType === 'application/vnd.stimulir.engineering+json'
  ) {
    const renderedText = renderArtifactTextForClipboard(artifact);
    renderedHtml = `<pre>${escapeHtml(renderedText)}</pre>`;
  } else {
    renderedHtml = `<pre>${escapeHtml(rawContent)}</pre>`;
  }

  const renderedText =
    htmlToPlainText(renderedHtml) ||
    renderArtifactTextForClipboard(artifact).trim() ||
    rawContent.trim();

  return {
    html: renderedHtml || `<pre>${escapeHtml(renderedText)}</pre>`,
    text: renderedText,
  };
}

function escapeHtml(value: string): string {
  return String(value || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

function buildWordDocumentHtml(title: string, bodyHtml: string): string {
  const safeTitle = escapeHtml(title || 'Artifact');
  return `<!DOCTYPE html>
<html xmlns:o="urn:schemas-microsoft-com:office:office" xmlns:w="urn:schemas-microsoft-com:office:word">
<head>
  <meta charset="utf-8" />
  <title>${safeTitle}</title>
  <style>
    body { font-family: Georgia, 'Times New Roman', serif; color: #111827; margin: 28px; line-height: 1.45; }
    h1,h2,h3,h4,h5,h6 { margin: 0 0 10px; }
    p { margin: 0 0 10px; }
    table { border-collapse: collapse; width: 100%; margin: 12px 0; }
    th, td { border: 1px solid #d1d5db; padding: 6px 8px; text-align: left; vertical-align: top; }
    code, pre { font-family: 'IBM Plex Mono', 'SFMono-Regular', Menlo, monospace; }
    pre { white-space: pre-wrap; border: 1px solid #e5e7eb; padding: 10px; border-radius: 8px; }
  </style>
</head>
<body>
  ${bodyHtml}
</body>
</html>`;
}

function buildPdfDocumentHtml(title: string, bodyHtml: string): string {
  const safeTitle = escapeHtml(title || 'Artifact');
  return `<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8" />
  <title>${safeTitle}</title>
  <style>
    html { background: #ffffff !important; color: #111827 !important; color-scheme: light !important; }
    *, *::before, *::after { box-sizing: border-box; }
    body {
      margin: 0;
      padding: 28px;
      background: #ffffff !important;
      color: #111827 !important;
      font-family: Arial, 'Helvetica Neue', Helvetica, sans-serif;
      font-size: 11pt;
      line-height: 1.45;
      -webkit-print-color-adjust: exact;
      print-color-adjust: exact;
    }
    h1, h2, h3, h4, h5, h6 {
      margin: 0 0 10px;
      color: #111827 !important;
      line-height: 1.2;
      page-break-after: avoid;
    }
    h1 { font-size: 20pt; }
    h2 { font-size: 15pt; margin-top: 18px; }
    h3 { font-size: 12.5pt; margin-top: 16px; }
    p, li, div, span, strong, em, b, i, small {
      color: #111827 !important;
      background: transparent !important;
    }
    p, ul, ol, blockquote, pre, table { margin: 0 0 12px; }
    ul, ol { padding-left: 20px; }
    table {
      width: 100%;
      border-collapse: collapse;
      table-layout: fixed;
      background: #ffffff !important;
    }
    tr { background: #ffffff !important; }
    th, td {
      border: 1px solid #d1d5db !important;
      padding: 6px 8px;
      text-align: left;
      vertical-align: top;
      background: #ffffff !important;
      color: #111827 !important;
      font-size: 10.5pt;
      overflow-wrap: anywhere;
      word-break: break-word;
    }
    th {
      background: #f9f5f0 !important;
      font-weight: 700;
    }
    code, pre {
      font-family: 'IBM Plex Mono', 'SFMono-Regular', Menlo, monospace;
      color: #111827 !important;
    }
    code {
      background: #f3f0eb !important;
      padding: 1px 4px;
      border-radius: 4px;
    }
    pre {
      white-space: pre-wrap;
      border: 1px solid #e5e7eb;
      padding: 10px;
      border-radius: 8px;
      background: #f8fafc !important;
      font-size: 9.5pt;
    }
    hr {
      border: 0;
      border-top: 1px solid #d1d5db;
      margin: 16px 0;
    }
    a { color: #1d4ed8 !important; text-decoration: underline; }
    img, svg { max-width: 100%; height: auto; }
  </style>
</head>
<body data-pdf-render-root="true">
  ${bodyHtml}
</body>
</html>`;
}

async function buildRenderedPdfBlob(documentHtml: string): Promise<Blob> {
  const html2pdfModule = await import('html2pdf.js');
  const html2pdfFactory = (html2pdfModule.default || html2pdfModule) as any;
  if (typeof html2pdfFactory !== 'function') {
    throw new Error('html2pdf.js is unavailable');
  }
  const parsed = new DOMParser().parseFromString(documentHtml, 'text/html');
  const mount = document.createElement('div');
  mount.setAttribute('aria-hidden', 'true');
  mount.style.cssText = [
    'position:fixed',
    'left:-20000px',
    'top:0',
    'width:794px',
    'pointer-events:none',
    'opacity:0',
    'z-index:-1',
    'background:#ffffff',
  ].join(';');

  let renderRoot: HTMLElement | null = null;
  const isJsdom = /jsdom/i.test(String(window.navigator.userAgent || ''));

  if (isJsdom) {
    const surface = document.createElement('div');
    surface.setAttribute('data-pdf-render-root', 'true');
    surface.style.cssText = [
      'width:794px',
      'min-height:1123px',
      'box-sizing:border-box',
      'background:#ffffff',
      'color:#111827',
      'color-scheme:light',
      'overflow:hidden',
    ].join(';');
    parsed.head.querySelectorAll('style').forEach((styleNode) => {
      surface.appendChild(styleNode.cloneNode(true));
    });
    while (parsed.body.firstChild) {
      surface.appendChild(parsed.body.firstChild);
    }
    mount.appendChild(surface);
    renderRoot = surface;
  } else {
    const frame = document.createElement('iframe');
    frame.setAttribute('data-pdf-render-frame', 'true');
    frame.style.cssText = [
      'width:794px',
      'height:1123px',
      'border:0',
      'background:#ffffff',
      'color-scheme:light',
    ].join(';');
    mount.appendChild(frame);
    document.body.appendChild(mount);

    const frameDoc = frame.contentDocument;
    if (!frameDoc) {
      mount.remove();
      throw new Error('Unable to create isolated PDF document');
    }
    frameDoc.documentElement.innerHTML = parsed.documentElement.innerHTML;
    renderRoot = frameDoc.querySelector('[data-pdf-render-root="true"]') as HTMLElement | null;
  }
  if (!mount.isConnected) {
    document.body.appendChild(mount);
  }

  try {
    if (!renderRoot) {
      throw new Error('Unable to prepare PDF render root');
    }
    await new Promise((resolve) => window.requestAnimationFrame(() => resolve(null)));
    const worker = html2pdfFactory()
      .set({
        margin: [18, 18, 18, 18],
        pagebreak: { mode: ['css', 'legacy'] },
        html2canvas: {
          scale: 2,
          useCORS: true,
          backgroundColor: '#ffffff',
          logging: false,
          windowWidth: 794,
        },
        jsPDF: {
          unit: 'pt',
          format: 'a4',
          orientation: 'portrait',
        },
      })
      .from(renderRoot)
      .toPdf();
    const result = await worker.outputPdf('blob');
    if (result instanceof Blob) {
      return result;
    }
    return new Blob([result], { type: 'application/pdf' });
  } finally {
    mount.remove();
  }
}

function normalizeForPdf(value: string): string {
  return String(value || '').replace(/\r\n/g, '\n').replace(/\r/g, '\n');
}

function wrapTextLines(text: string, maxChars = 95): string[] {
  const out: string[] = [];
  for (const rawLine of normalizeForPdf(text).split('\n')) {
    const line = rawLine.trimEnd();
    if (!line) {
      out.push('');
      continue;
    }
    const words = line.split(/\s+/).filter(Boolean);
    if (!words.length) {
      out.push('');
      continue;
    }
    let current = '';
    for (const word of words) {
      if (!current) {
        current = word;
        continue;
      }
      if (current.length + 1 + word.length <= maxChars) {
        current = `${current} ${word}`;
      } else {
        out.push(current);
        current = word;
      }
    }
    out.push(current);
  }
  return out;
}

function pdfLiteralString(value: string): string {
  let out = '';
  for (const ch of value) {
    const code = ch.charCodeAt(0);
    if (ch === '\\') {
      out += '\\\\';
    } else if (ch === '(') {
      out += '\\(';
    } else if (ch === ')') {
      out += '\\)';
    } else if (code >= 32 && code <= 126) {
      out += ch;
    } else if (code <= 255) {
      out += `\\${code.toString(8).padStart(3, '0')}`;
    } else {
      out += '?';
    }
  }
  return out;
}

function buildSimplePdfBlob(contentText: string): Blob {
  const lines = wrapTextLines(contentText, 95);
  const linesPerPage = 48;
  const pages: string[][] = [];
  for (let i = 0; i < lines.length; i += linesPerPage) {
    pages.push(lines.slice(i, i + linesPerPage));
  }
  if (!pages.length) {
    pages.push(['']);
  }

  const pageCount = pages.length;
  const fontObjId = 3 + pageCount * 2;
  const objects: Array<{ id: number; content: string }> = [];

  objects.push({ id: 1, content: `<< /Type /Catalog /Pages 2 0 R >>` });
  const pageObjIds = pages.map((_, idx) => 3 + idx * 2);
  objects.push({
    id: 2,
    content: `<< /Type /Pages /Count ${pageCount} /Kids [${pageObjIds.map((id) => `${id} 0 R`).join(' ')}] >>`,
  });

  pages.forEach((pageLines, idx) => {
    const pageObjId = 3 + idx * 2;
    const contentObjId = pageObjId + 1;
    const streamLines = [
      'BT',
      '/F1 11 Tf',
      '14 TL',
      '50 742 Td',
      ...pageLines.flatMap((line, lineIdx) => {
        const literal = pdfLiteralString(line);
        return lineIdx === 0
          ? [`(${literal}) Tj`]
          : ['T*', `(${literal}) Tj`];
      }),
      'ET',
    ];
    const stream = streamLines.join('\n');
    objects.push({
      id: pageObjId,
      content: `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 ${fontObjId} 0 R >> >> /Contents ${contentObjId} 0 R >>`,
    });
    objects.push({
      id: contentObjId,
      content: `<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`,
    });
  });

  objects.push({
    id: fontObjId,
    content: `<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>`,
  });

  const sorted = objects.sort((a, b) => a.id - b.id);
  let pdf = '%PDF-1.4\n';
  const offsets: number[] = [0];
  for (const obj of sorted) {
    offsets[obj.id] = pdf.length;
    pdf += `${obj.id} 0 obj\n${obj.content}\nendobj\n`;
  }
  const xrefOffset = pdf.length;
  pdf += `xref\n0 ${fontObjId + 1}\n`;
  pdf += '0000000000 65535 f \n';
  for (let id = 1; id <= fontObjId; id += 1) {
    const offset = offsets[id] || 0;
    pdf += `${String(offset).padStart(10, '0')} 00000 n \n`;
  }
  pdf += `trailer\n<< /Size ${fontObjId + 1} /Root 1 0 R >>\nstartxref\n${xrefOffset}\n%%EOF`;
  return new Blob([pdf], { type: 'application/pdf' });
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
      const mermaid = await loadMermaidModule();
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

export function ArtifactPane({
  artifact,
  onClose,
  onExpand,
  downloadActions,
  onRepairArtifact,
  onSaveArtifact,
  onPublish,
  publishActions,
  onPublishAction,
}: ArtifactPaneProps) {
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
  const publishMenuRef = useRef<HTMLDivElement | null>(null);
  const artifactExportRef = useRef<HTMLDivElement | null>(null);
  const [publishMenuOpen, setPublishMenuOpen] = useState<boolean>(false);
  const copyResetTimer = useRef<number | null>(null);
  const downloadResetTimer = useRef<number | null>(null);
  const publishResetTimer = useRef<number | null>(null);

  useEffect(() => {
    setSelectedVersion(artifact.version);
    setShowSource(false);
    setCopyMenuOpen(false);
    setDownloadMenuOpen(false);
    setPublishMenuOpen(false);
    setCopyStatus('idle');
    setDownloadStatus('idle');
    setPublishStatus('idle');
  }, [artifact.id, artifact.status, artifact.version]);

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
      if (publishMenuOpen && publishMenuRef.current && !publishMenuRef.current.contains(target)) {
        setPublishMenuOpen(false);
      }
    };

    document.addEventListener('mousedown', onDocumentClick);
    return () => {
      document.removeEventListener('mousedown', onDocumentClick);
    };
  }, [copyMenuOpen, downloadMenuOpen, publishMenuOpen]);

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
  const normalizedPublishActions = useMemo(
    () =>
      (publishActions || [])
        .filter((action) => (action.supportsArtifact ? action.supportsArtifact(displayedArtifact) : true))
        .map((action) => {
          const visible = action.visible ?? true;
          const preview = Boolean(action.preview);
          const enabled = Boolean(action.enabled ?? true);
          return {
            ...action,
            visible,
            preview,
            enabled,
            disabledReason: enabled ? null : action.disabledReason || null,
          };
        })
        .filter((action) => action.visible),
    [displayedArtifact, publishActions]
  );
  const hasPublishMenu = Boolean(onPublishAction && normalizedPublishActions.length > 0);
  const sourceExtension = artifactFileExtension(displayedArtifact.type);
  const isGridArtifact = displayedArtifact.type === 'application/vnd.stimulir.grid+json' || displayedArtifact.type === WORKBOOK_ARTIFACT_MIME;
  const supportsOfficeExport = artifactSupportsOfficeExport(displayedArtifact.type);
  const docxAction = supportsOfficeExport
    ? normalizeArtifactActionControl(downloadActions?.docx, { visible: true, enabled: true })
    : normalizeArtifactActionControl(false);
  const pdfAction = supportsOfficeExport
    ? normalizeArtifactActionControl(downloadActions?.pdf, { visible: true, enabled: true })
    : normalizeArtifactActionControl(false);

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
      await writeTextToClipboard(displayedArtifact.content || '');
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
      const snapshot = await buildArtifactRenderSnapshot(displayedArtifact);
      await writeTextToClipboard(snapshot.text);
      setCopyStatus('done');
      setCopyMenuOpen(false);
    } catch {
      setCopyStatus('error');
    } finally {
      scheduleReset('copy');
    }
  };

  const triggerBlobDownload = (blob: Blob, filename: string) => {
    const objectUrl = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = objectUrl;
    anchor.download = filename;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(objectUrl);
  };

  /**
   * Capture the rendered artifact from the live DOM, then strip Tailwind/CSS
   * variable classes and bake in portable inline styles so the HTML is
   * self-contained for DOCX, PDF, Notion, and email export.
   */
  const captureDomSnapshot = (): ArtifactRenderSnapshot | null => {
    const container = artifactExportRef.current;
    if (!container) return null;
    if (container.querySelector('iframe')) return null;
    const rawHtml = container.innerHTML?.trim();
    if (!rawHtml) return null;

    // Parse into a temporary DOM so we can inline computed styles for key elements.
    const doc = new DOMParser().parseFromString(rawHtml, 'text/html');
    // Remove class attributes (they reference Tailwind/CSS variables not available
    // in the exported document). We add portable inline styles below.
    doc.querySelectorAll('[class]').forEach((el) => el.removeAttribute('class'));
    // Style tables.
    doc.querySelectorAll('table').forEach((table) => {
      (table as HTMLElement).setAttribute('style', 'border-collapse:collapse;width:100%;margin:12px 0;');
    });
    doc.querySelectorAll('th').forEach((th) => {
      (th as HTMLElement).setAttribute(
        'style',
        'border:1px solid #d1d5db;padding:6px 8px;text-align:left;font-weight:600;background:#f9f5f0;',
      );
    });
    doc.querySelectorAll('td').forEach((td) => {
      (td as HTMLElement).setAttribute(
        'style',
        'border:1px solid #d1d5db;padding:6px 8px;text-align:left;vertical-align:top;',
      );
    });
    doc.querySelectorAll('pre').forEach((pre) => {
      (pre as HTMLElement).setAttribute(
        'style',
        'white-space:pre-wrap;border:1px solid #e5e7eb;padding:10px;border-radius:8px;margin:10px 0;font-family:monospace;font-size:12px;',
      );
    });
    doc.querySelectorAll('code').forEach((code) => {
      if (!(code as HTMLElement).closest('pre')) {
        (code as HTMLElement).setAttribute(
          'style',
          'background:#f3f0eb;padding:1px 4px;border-radius:4px;font-family:monospace;font-size:0.9em;',
        );
      }
    });

    const html = doc.body.innerHTML.trim();
    const text = (container.textContent || '').replace(/\u00A0/g, ' ').replace(/\n{3,}/g, '\n\n').trim();
    return { html, text };
  };

  const getExportSnapshot = async (): Promise<ArtifactRenderSnapshot> => {
    // Prefer the live DOM rendering — it uses ReactMarkdown + remarkGfm
    // which produces higher-quality HTML than re-parsing with marked.
    const domSnap = captureDomSnapshot();
    if (domSnap && domSnap.html.length > 20) return domSnap;
    // Fallback to the standalone renderer (e.g. if the pane is not mounted).
    return buildArtifactRenderSnapshot(displayedArtifact);
  };

  const handleDownloadSource = () => {
    try {
      const filename = `${slugifyArtifactTitle(displayedArtifact.title)}-v${displayedArtifact.version}.${sourceExtension}`;
      const mimeType = artifactMimeType(displayedArtifact.type);
      const blob = new Blob([displayedArtifact.content || ''], { type: mimeType });
      triggerBlobDownload(blob, filename);
      setDownloadStatus('done');
      setDownloadMenuOpen(false);
    } catch {
      setDownloadStatus('error');
    } finally {
      scheduleReset('download');
    }
  };

  const handleDownloadGridCsv = () => {
    try {
      const parsed = parseGridForDownload(displayedArtifact.content || '');
      if (!parsed) return;
      const csv = [parsed.headers.join(','), ...parsed.rows.map(r => r.map(v => `"${String(v ?? '').replace(/"/g, '""')}"`).join(','))].join('\n');
      const blob = new Blob(['\ufeff', csv], { type: 'text/csv;charset=utf-8' });
      triggerBlobDownload(blob, `${slugifyArtifactTitle(displayedArtifact.title)}-v${displayedArtifact.version}.csv`);
      setDownloadStatus('done');
      setDownloadMenuOpen(false);
    } catch { setDownloadStatus('error'); } finally { scheduleReset('download'); }
  };

  const handleDownloadGridXlsx = async () => {
    try {
      const parsed = parseGridForDownload(displayedArtifact.content || '');
      if (!parsed) return;
      const XLSX = await import('xlsx');
      const ws = XLSX.utils.aoa_to_sheet([parsed.headers, ...parsed.rows]);
      const wb = XLSX.utils.book_new();
      XLSX.utils.book_append_sheet(wb, ws, 'Sheet1');
      XLSX.writeFile(wb, `${slugifyArtifactTitle(displayedArtifact.title)}-v${displayedArtifact.version}.xlsx`);
      setDownloadStatus('done');
      setDownloadMenuOpen(false);
    } catch { setDownloadStatus('error'); } finally { scheduleReset('download'); }
  };

  const handleDownloadDoc = async () => {
    try {
      const renderSnapshot = await buildArtifactRenderSnapshot(displayedArtifact);
      const docHtml = buildWordDocumentHtml(displayedArtifact.title, renderSnapshot.html);
      const blob = new Blob(['\ufeff', docHtml], { type: 'application/msword' });
      const filename = `${slugifyArtifactTitle(displayedArtifact.title)}-v${displayedArtifact.version}.doc`;
      triggerBlobDownload(blob, filename);
      setDownloadStatus('done');
      setDownloadMenuOpen(false);
    } catch {
      setDownloadStatus('error');
    } finally {
      scheduleReset('download');
    }
  };

  const handleDownloadPdf = async () => {
    try {
      const renderSnapshot = await buildArtifactRenderSnapshot(displayedArtifact);
      const filename = `${slugifyArtifactTitle(displayedArtifact.title)}-v${displayedArtifact.version}.pdf`;
      const docHtml = buildPdfDocumentHtml(displayedArtifact.title, renderSnapshot.html);
      let pdfBlob: Blob;
      try {
        pdfBlob = await buildRenderedPdfBlob(docHtml);
      } catch {
        pdfBlob = buildSimplePdfBlob(renderSnapshot.text);
      }
      triggerBlobDownload(pdfBlob, filename);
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

  const handlePublishAction = async (actionId: string) => {
    if (!onPublishAction) return;
    const action = normalizedPublishActions.find((item) => item.id === actionId);
    if (action && !action.enabled) {
      setPublishMenuOpen(false);
      return;
    }
    try {
      setPublishStatus('working');
      const renderSnapshot = await getExportSnapshot();
      const applied = await onPublishAction(displayedArtifact, actionId, renderSnapshot);
      if (applied === false) {
        setPublishStatus('idle');
        setPublishMenuOpen(false);
        return;
      }
      setPublishStatus('done');
      setPublishMenuOpen(false);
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
                  onClick={handleDownloadSource}
                  className="flex w-full items-center rounded-lg px-2 py-1.5 text-left text-xs font-medium text-foreground hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]"
                >
                  Download source (.{sourceExtension})
                </button>
                {isGridArtifact ? (
                  <>
                    <button
                      type="button"
                      onClick={handleDownloadGridCsv}
                      className="flex w-full items-center rounded-lg px-2 py-1.5 text-left text-xs font-medium text-foreground hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]"
                    >
                      Download as .csv
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleDownloadGridXlsx()}
                      className="flex w-full items-center rounded-lg px-2 py-1.5 text-left text-xs font-medium text-foreground hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))]"
                    >
                      Download as .xlsx
                    </button>
                  </>
                ) : null}
                {supportsOfficeExport ? (
                  <>
                    {docxAction.visible ? (
                      <button
                        type="button"
                        onClick={handleDownloadDoc}
                        disabled={!docxAction.enabled}
                        aria-label={docxAction.preview ? 'Download as .doc Preview' : 'Download as .doc'}
                        className="flex w-full items-center gap-1.5 rounded-lg px-2 py-1.5 text-left text-xs font-medium text-foreground hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        <span>Download as .doc</span>
                        {docxAction.preview ? <PreviewIndicator responsive className="rounded-full" /> : null}
                        {!docxAction.enabled && !docxAction.preview && docxAction.disabledReason
                          ? ` (${docxAction.disabledReason})`
                          : ''}
                      </button>
                    ) : null}
                    {pdfAction.visible ? (
                      <button
                        type="button"
                        onClick={handleDownloadPdf}
                        disabled={!pdfAction.enabled}
                        aria-label={pdfAction.preview ? 'Download as .pdf Preview' : 'Download as .pdf'}
                        className="flex w-full items-center gap-1.5 rounded-lg px-2 py-1.5 text-left text-xs font-medium text-foreground hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        <span>Download as .pdf</span>
                        {pdfAction.preview ? <PreviewIndicator responsive className="rounded-full" /> : null}
                        {!pdfAction.enabled && !pdfAction.preview && pdfAction.disabledReason
                          ? ` (${pdfAction.disabledReason})`
                          : ''}
                      </button>
                    ) : null}
                  </>
                ) : null}
              </div>
            ) : null}
          </div>
          <div ref={publishMenuRef} className="relative">
            <button
              type="button"
              onClick={() => {
                if (hasPublishMenu) {
                  setPublishMenuOpen((prev) => !prev);
                  setCopyMenuOpen(false);
                  setDownloadMenuOpen(false);
                  return;
                }
                handlePublish();
              }}
              disabled={(!hasPublishMenu && !onPublish) || publishStatus === 'working'}
              className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-2.5 text-xs font-medium text-foreground hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] disabled:cursor-not-allowed disabled:opacity-60"
              title={
                hasPublishMenu
                  ? 'Publish artifact'
                  : onPublish
                    ? 'Publish artifact to project context'
                    : 'Publish is not configured for this workspace yet'
              }
              aria-label="Publish artifact"
            >
              <Upload className="h-3.5 w-3.5" />
              {publishButtonLabel}
              {hasPublishMenu ? <ChevronDown className="h-3.5 w-3.5" /> : null}
            </button>
            {hasPublishMenu && publishMenuOpen ? (
              <div className="absolute right-0 z-20 mt-1 min-w-[220px] rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] p-1 shadow-[var(--chat-shadow-md)]">
                {normalizedPublishActions.map((action) => (
                  <button
                    key={action.id}
                    type="button"
                    onClick={() => handlePublishAction(action.id)}
                    disabled={!action.enabled}
                    aria-label={action.preview ? `${action.label} Preview` : action.label}
                    className="flex w-full flex-col items-start rounded-lg px-2 py-1.5 text-left hover:bg-[hsl(var(--chat-accent-soft,27_40%_94%))] disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    <span className="inline-flex items-center gap-1.5 text-xs font-medium text-foreground">
                      <span>{action.label}</span>
                      {action.preview ? <PreviewIndicator responsive className="rounded-full" /> : null}
                    </span>
                    {action.description ? (
                      <span className="text-[11px] text-[hsl(var(--chat-muted,30_10%_55%))]/80">{action.description}</span>
                    ) : null}
                    {!action.enabled && action.disabledReason ? (
                      <span className="text-[11px] text-[hsl(var(--chat-muted,30_10%_55%))]/80">{action.disabledReason}</span>
                    ) : null}
                  </button>
                ))}
              </div>
            ) : null}
          </div>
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
        className="min-h-0 flex-1 overflow-y-auto overflow-x-hidden bg-[hsl(var(--chat-bg,30_25%_98%))]"
      >
        <ArtifactContent
          artifact={displayedArtifact}
          showSource={showSource}
          onRepairArtifact={onRepairArtifact}
          onSaveArtifact={onSaveArtifact}
          exportContentRef={artifactExportRef}
        />
      </div>
    </div>
  );
}

interface ArtifactFullscreenProps {
  artifact: ArtifactRecord;
  onExit: () => void;
  onClose: () => void;
  downloadActions?: ArtifactDownloadActions;
  onRepairArtifact?: (artifact: ArtifactRecord) => void | Promise<void>;
  onSaveArtifact?: (artifact: ArtifactRecord, content: string) => void | Promise<void>;
  onPublish?: (artifact: ArtifactRecord) => void | Promise<void>;
  publishActions?: ArtifactPublishAction[];
  onPublishAction?: (
    artifact: ArtifactRecord,
    actionId: string,
    renderSnapshot?: ArtifactRenderSnapshot
  ) => void | boolean | Promise<void | boolean>;
}

export function ArtifactFullscreen({
  artifact,
  onExit,
  onClose,
  downloadActions,
  onRepairArtifact,
  onSaveArtifact,
  onPublish,
  publishActions,
  onPublishAction,
}: ArtifactFullscreenProps) {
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
          <ArtifactPane
            artifact={artifact}
            onClose={onClose}
            onExpand={onExit}
            downloadActions={downloadActions}
            onRepairArtifact={onRepairArtifact}
            onSaveArtifact={onSaveArtifact}
            onPublish={onPublish}
            publishActions={publishActions}
            onPublishAction={onPublishAction}
          />
        </div>
      </div>
    </div>
  );
}
